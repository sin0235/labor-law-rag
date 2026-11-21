"""Chạy C1: seed dừng ở reranker; full nối graph, evidence set và context."""

from __future__ import annotations

import argparse
import copy
import hashlib
import json
import math
import re
from collections import defaultdict
from collections.abc import Mapping
from datetime import date, timedelta
from pathlib import Path
from time import perf_counter

from labor_law_rag.indexing.metadata import (
    MetadataIndexError,
    _parse_header,
    _read_json,
    _sha256,
    normalize_reference_key,
)
from labor_law_rag.indexing.provision import (
    ProvisionIndexError,
    _load_prepared_bundle,
    _validate_dense_artifact,
)
from labor_law_rag.retrieval._ranking import article_rrf, rank_channel_hits, weighted_rrf
from labor_law_rag.retrieval.bm25 import BM25RetrievalError, BM25Retriever
from labor_law_rag.retrieval.c1_evidence import (
    C1EvidenceError,
    _reference_requirements,
    build_source_role_assignments,
    select_c1_evidence,
)
from labor_law_rag.retrieval.dense import DenseRetrievalError, DenseRetriever
from labor_law_rag.retrieval.evidence import build_packet, validate_packet
from labor_law_rag.retrieval.exact_reference import (
    ExactReferenceError,
    _load_exact_reference_index,
    retrieve_exact_reference_seeds,
)
from labor_law_rag.retrieval.graph import (
    GraphInputError,
    GraphStore,
    GraphTraversalBudget,
    _content_unit_reason,
    expand_from_seeds,
    prepare_query_eligibility_context,
)
from labor_law_rag.retrieval.llm_reranker import RERANKER_SPECS, make_llm_reranker
from labor_law_rag.retrieval.query_compiler import (
    QueryCompilationError,
    compile_query,
    document_aliases_sha256,
)
from labor_law_rag.retrieval.reranker import B0Reranker, B0RerankerError
from labor_law_rag.temporal.applicability import produce_applicability
from labor_law_rag.temporal.eligibility import (
    QueryEligibilityError,
    materialize_eligibility,
    query_plan_sha256,
    resolve_alias_by_legal_time,
)
from labor_law_rag.temporal.interval_coverage import merge_intervals, uncovered_segments
from labor_law_rag.temporal.support_evidence import SUPPORT_TYPES

_SNAPSHOT = "2026-09-04"
_DENSE_NAME = "BAAI/bge-m3"
_DENSE_REVISION = "5617a9f61b028005a4858fdac845db406aefb181"
_RERANKER_NAME = "BAAI/bge-reranker-v2-m3"
_RERANKER_REVISION = "953dc6f6f85a1b2dbfca4c34a2796e7dde08d41e"
_EVENT_FACT_REASONS = {
    "AMBIGUOUS_EVENT_TIME_FACT",
    "AMBIGUOUS_EVENT_TIME_SELECTOR",
    "INVALID_EVENT_TIME_FACT",
    "MISSING_EVENT_TIME_FACT",
}
_CONTEXT_TOKENIZER_NAME = "Qwen/Qwen3-8B-AWQ"
_CONTEXT_TOKENIZER_REVISION = "4da05a8edb55c6046cce958586c33b61da07bb79"
_PRE_RERANK_BUDGET = 200
_SEED_FUSIONS = {"unit", "article", "hybrid"}
# Số seed đưa vào graph giữ 100 (giới hạn `candidate_budget` của graph và packet).
_SEED_FUSION_LIMIT = 100
_MAX_CHANNEL_DEPTH = 5000


def _hybrid_extension(
    seed_sources: list[str],
    ranked: list[dict],
    item_of_source: dict[str, str],
    limit: int,
    *,
    start_rank: int,
) -> list[dict]:
    """Các Điều của RRF cấp Điều chưa được seed cấp unit phủ, theo thứ tự RRF cấp Điều, đánh hạng tiếp sau seed."""
    covered = {item_of_source[source_id] for source_id in seed_sources}
    extension = []
    for candidate in ranked:
        item = candidate["article_item"]
        if item in covered:
            continue
        covered.add(item)
        extension.append({**candidate, "rank": start_rank + len(extension)})
        if len(extension) == limit:
            break
    return extension


def _article_items(metadata_rows: list[dict]) -> dict[str, str]:
    """Khóa gộp cấp Điều cho mỗi source entity, cùng luật với scorer (`source_binding._lookup`).

    Provision version thuộc đúng một Điều của văn bản (không trong phụ lục/biểu mẫu) gộp theo `số hiệu::article:n`;
    unit còn lại (Điều của phụ lục, unit hỗ trợ, unit không xác định Điều) giữ khóa riêng theo source entity.
    """
    items = {}
    for row in metadata_rows:
        source_id = row["source_entity_id"]
        path = (row.get("structure") or {}).get("path") or []
        number = (row.get("document") or {}).get("number")
        articles = [
            p.split(":", 1)[1] for p in path if isinstance(p, str) and p.startswith("ARTICLE:")
        ]
        if (
            row.get("unit_type") == "PROVISION_VERSION"
            and number
            and len(articles) == 1
            and not any(isinstance(p, str) and p.startswith("APPENDIX:") for p in path)
        ):
            key = normalize_reference_key(number) + "::article:" + articles[0].strip().casefold()
        else:
            key = "source:" + source_id
        if items.get(source_id, key) != key:
            raise C1PipelineError(f"source entity thuộc nhiều Điều: {source_id}")
        items[source_id] = key
    return items


class C1PipelineError(ValueError):
    """Lỗi input, bundle hoặc row mapping khi khởi tạo/chạy C1."""


def _number(value: object, label: str) -> float:
    if isinstance(value, (bool, str, bytes)):
        raise C1PipelineError(f"{label} phải là số hữu hạn")
    try:
        score = float(value)
    except (TypeError, ValueError, OverflowError) as error:
        raise C1PipelineError(f"{label} phải là số hữu hạn") from error
    if not math.isfinite(score):
        raise C1PipelineError(f"{label} phải là số hữu hạn")
    return score


def _query_clarification(query_plan: dict) -> tuple[str, str] | None:
    issues = query_plan.get("issues")
    unresolved = query_plan.get("unresolved_fields", [])
    if not isinstance(issues, list) or not issues:
        return "INSUFFICIENT_EVIDENCE", "UNSUPPORTED_ISSUE_DECOMPOSITION"

    for item in unresolved:
        if item.get("reason") == "ISSUE_DECOMPOSITION_UNRESOLVED":
            return "INSUFFICIENT_EVIDENCE", "ISSUE_DECOMPOSITION_UNRESOLVED"
    for item in unresolved:
        issue = next(
            (issue for issue in issues if issue.get("issue_id") == item.get("issue_id")), None
        )
        if (
            item.get("reason") in _EVENT_FACT_REASONS
            and issue is not None
            and issue.get("time_basis") == "UNRESOLVED"
        ):
            return "NEED_CASE_FACT_CLARIFICATION", item["reason"]

    unresolved_times = [issue for issue in issues if issue.get("time_basis") == "UNRESOLVED"]
    if unresolved_times:
        issue_ids = {issue["issue_id"] for issue in unresolved_times}
        reasons = [
            item["reason"]
            for item in unresolved
            if item.get("issue_id") in issue_ids
            and item.get("field") in {"legal_as_of", "legal_interval", "legal_time"}
        ]
        reason = next(
            (reason for reason in reasons if reason != "UNRESOLVED_LEGAL_TIME_BASIS"),
            reasons[0] if reasons else "MISSING_LEGAL_TIME",
        )
        if reason == "UNRESOLVED_LEGAL_TIME_BASIS":
            return "INSUFFICIENT_EVIDENCE", reason
        return "NEED_TIME_CLARIFICATION", reason
    for item in unresolved:
        if item.get("reason") == "AMBIGUOUS_DOCUMENT_ALIAS":
            return "INSUFFICIENT_EVIDENCE", "AMBIGUOUS_DOCUMENT_ALIAS"
    return None


def _non_temporal_clarification(query_plan: dict) -> tuple[str, str] | None:
    """Blocker còn lại khi bỏ qua thời gian (ablation tắt gate): phân rã ý và bí danh văn bản mơ hồ.

    Đánh dấu ý chưa rõ thời gian là đã xử lý để dùng chung thứ tự ưu tiên của `_query_clarification`.
    """
    issues = query_plan.get("issues")
    if isinstance(issues, list):
        issues = [
            {**issue, "time_basis": "IGNORED"} if issue.get("time_basis") == "UNRESOLVED" else issue
            for issue in issues
        ]
    return _query_clarification({**query_plan, "issues": issues})


def _issue_clarifications(query_plan: dict) -> dict[str, tuple[str, str]]:
    """Giữ blocker ở ý có lỗi; unresolved không định vị được chặn toàn query."""
    result = {}
    for issue in query_plan.get("issues", []):
        issue_id = issue["issue_id"]
        fields = []
        for item in query_plan.get("unresolved_fields", []):
            if item.get("issue_id") is not None:
                applies = item["issue_id"] == issue_id
            elif isinstance(item.get("source_span"), dict):
                span = item["source_span"]
                owners = {
                    candidate["issue_id"]
                    for candidate in query_plan["issues"]
                    if span["start"] < candidate["source_span"]["end"]
                    and candidate["source_span"]["start"] < span["end"]
                }
                applies = not owners or issue_id in owners
            else:
                applies = True
            if applies:
                fields.append(item)
        reason = _query_clarification(
            {**query_plan, "issues": [issue], "unresolved_fields": fields}
        )
        if reason is not None:
            result[issue_id] = reason
    return result


class C1Pipeline:
    """Nạp một bundle C1 và xếp hạng provision đã qua applicability filter."""

    def __init__(
        self,
        index_dir: str | Path,
        *,
        device: str | None = None,
        reranker_max_length: int = 1024,
        reranker_batch_size: int = 4,
        reranker_model: str = _RERANKER_NAME,
        reranker_placement: dict | None = None,
        graph_dir: str | Path | None = None,
        graph_config: dict | None = None,
        graph_config_path: str | Path | None = None,
        context_token_budget: int | None = None,
        context_tokenizer=None,
        dense_enabled: bool = True,
        dense_model: dict | None = None,
        temporal_gate: bool = True,
        seed_fusion: str = "unit",
        channel_depth: int = 100,
    ):
        if seed_fusion not in _SEED_FUSIONS:
            raise C1PipelineError(f"seed_fusion phải là một trong {sorted(_SEED_FUSIONS)}")
        if type(channel_depth) is not int or not (
            channel_depth == 100
            if seed_fusion == "unit"
            else _SEED_FUSION_LIMIT <= channel_depth <= _MAX_CHANNEL_DEPTH
        ):
            raise C1PipelineError(
                "channel_depth phải là 100 với seed_fusion=unit, "
                f"hoặc {_SEED_FUSION_LIMIT}..{_MAX_CHANNEL_DEPTH} với seed_fusion=article/hybrid"
            )
        if type(dense_enabled) is not bool:
            raise C1PipelineError("dense_enabled phải là bool")
        if type(temporal_gate) is not bool:
            raise C1PipelineError("temporal_gate phải là bool")
        # Khe dense của các mốc Q2; bundle và dense manifest phải khớp đúng spec người gọi khóa.
        if dense_model is None:
            dense_model = {"name": _DENSE_NAME, "revision": _DENSE_REVISION}
        if (
            not isinstance(dense_model, dict)
            or set(dense_model) != {"name", "revision"}
            or not isinstance(dense_model["name"], str)
            or not re.fullmatch(r"[\w.-]+/[\w.-]+", dense_model["name"])
            or not isinstance(dense_model["revision"], str)
            or not re.fullmatch(r"[0-9a-f]{40}", dense_model["revision"])
        ):
            raise C1PipelineError(
                "dense_model phải là {name: owner/name, revision: commit SHA 40 hex}"
            )
        if type(reranker_max_length) is not int or reranker_max_length <= 0:
            raise C1PipelineError("reranker_max_length phải là số nguyên dương")
        if type(reranker_batch_size) is not int or reranker_batch_size <= 0:
            raise C1PipelineError("reranker_batch_size phải là số nguyên dương")
        # Mặc định giữ bge-reranker-v2-m3 của mọi lượt đã đóng băng; reranker LLM chỉ khi người gọi chọn rõ.
        if reranker_model != _RERANKER_NAME and reranker_model not in RERANKER_SPECS:
            raise C1PipelineError(f"reranker_model không được hỗ trợ: {reranker_model}")
        # Chỗ đặt từng model thành viên của reranker gộp ({tên: {device, max_memory}}), vd chia Qwen3-8B qua 2 GPU.
        if reranker_placement is not None and not isinstance(reranker_placement, dict):
            raise C1PipelineError("reranker_placement phải là object hoặc None")
        if device is not None and (not isinstance(device, str) or not device.strip()):
            raise C1PipelineError("device phải là chuỗi không rỗng hoặc None")
        if graph_dir is not None and not isinstance(graph_dir, (str, Path)):
            raise C1PipelineError("graph_dir phải là đường dẫn hoặc None")
        if graph_config is not None and not isinstance(graph_config, dict):
            raise C1PipelineError("graph_config phải là object hoặc None")
        if graph_config_path is not None and not isinstance(graph_config_path, (str, Path)):
            raise C1PipelineError("graph_config_path phải là đường dẫn hoặc None")
        if context_token_budget is not None and (
            type(context_token_budget) is not int or context_token_budget <= 0
        ):
            raise C1PipelineError("context_token_budget phải là số nguyên dương hoặc None")

        self.index_dir = Path(index_dir)
        self.metadata_dir = self.index_dir / "metadata"
        self.device = device
        self.reranker_max_length = reranker_max_length
        self.reranker_batch_size = reranker_batch_size
        self.reranker_model = reranker_model
        self.reranker_placement = copy.deepcopy(reranker_placement)
        self.graph_dir = None if graph_dir is None else Path(graph_dir)
        self.graph_config = copy.deepcopy(graph_config)
        self.graph_config_path = None if graph_config_path is None else Path(graph_config_path)
        self.graph_binding = None
        self.graph_store = None
        self.context_token_budget = context_token_budget
        self._context_tokenizer_supplied = context_tokenizer is not None
        self.context_tokenizer = context_tokenizer
        # False = mốc C1-BM25 (khe dense rỗng); index dense vẫn được kiểm để giữ cùng bundle.
        self.dense_enabled = dense_enabled
        # False chỉ dành cho ablation N_TEMP (retrieval tầng seed); mặc định giữ hành vi C1.
        self.temporal_gate = temporal_gate
        # "unit": RRF cấp unit, mỗi kênh 100, seed 100 (hành vi các lượt đã đóng băng). "article": RRF cấp Điều trên
        # kênh sâu `channel_depth`, 100 Điều đầu làm seed graph, 100 Điều kế tiếp bổ sung pool trước reranker.
        self.seed_fusion = seed_fusion
        self.channel_depth = channel_depth
        self._article_item_by_source: dict[str, str] | None = None
        self.dense_model = dict(dense_model)
        self.dense = None
        self.reranker = None

        try:
            manifest_path = self.index_dir / "provision_manifest.json"
            declared_bundle = _read_json(manifest_path, "provision bundle manifest")
            source = declared_bundle.get("source") if isinstance(declared_bundle, dict) else None
            if not isinstance(source, dict):
                raise C1PipelineError("bundle source phải là object")
            units_input = source.get("logical_retrieval_units.jsonl")
            catalog_input = source.get("catalog.json")
            if (
                not isinstance(units_input, dict)
                or not isinstance(catalog_input, dict)
                or not isinstance(units_input.get("path"), str)
                or not isinstance(units_input.get("sha256"), str)
                or not isinstance(catalog_input.get("path"), str)
                or not isinstance(catalog_input.get("sha256"), str)
            ):
                raise C1PipelineError("bundle thiếu logical units hoặc catalog input binding")
            units_path = Path(units_input["path"])
            catalog_path = Path(catalog_input["path"])
            bundle, units, state, channels = _load_prepared_bundle(
                units_path,
                catalog_path,
                self.index_dir,
                self.dense_model["revision"],
                self.dense_model["name"],
            )
            if bundle.get("status") != "SUCCEEDED":
                raise C1PipelineError("C1 cần bundle SUCCEEDED có đủ ba channel")
            model = bundle.get("model") or {}
            if model != self.dense_model:
                raise C1PipelineError("bundle không dùng đúng model dense đã khóa")
            run_source = (bundle.get("source") or {}).get("run.json") or {}
            if run_source.get("closure_status") != state.get("closure_status"):
                raise C1PipelineError("bundle khác closure_status của run hiện tại")

            dense_manifest = _validate_dense_artifact(
                self.index_dir,
                units_path,
                units,
                state,
                channels,
                self.dense_model["revision"],
                verify_output_hashes=True,
                model_name=self.dense_model["name"],
            )
            dense_counts = dense_manifest.get("counts") or {}
            bundle_counts = bundle.get("counts") or {}
            if (
                bundle_counts.get("dense_vectors") != dense_counts.get("vectors")
                or bundle_counts.get("windowed_units") != dense_counts.get("windowed_documents")
                or dense_manifest.get("model") != self.dense_model
            ):
                raise C1PipelineError("bundle dense count hoặc model khác dense manifest")

            if state.get("snapshot_cutoff") != _SNAPSHOT:
                raise C1PipelineError(f"C1 chỉ hỗ trợ snapshot {_SNAPSHOT}")

            metadata_rows, _ = _load_exact_reference_index(self.metadata_dir, "expand")
            if len(metadata_rows) != len(units):
                raise C1PipelineError("metadata row count khác logical units")
            self.units_by_id = {unit["unit_id"]: unit for unit in units}
            self.units_by_entity = {unit["source_entity_id"]: unit for unit in units}
            self.metadata_by_row_id = {}
            self.metadata_by_unit_id = {}
            self.row_by_entity = {}
            self.units_by_document: dict[str, list[dict]] = defaultdict(list)
            aliases: dict[str, set[str]] = defaultdict(set)
            seen_entities: set[str] = set()
            for expected_row_id, row in enumerate(metadata_rows):
                unit = self.units_by_id.get(row.get("unit_id"))
                if (
                    row.get("row_id") != expected_row_id
                    or units[expected_row_id].get("unit_id") != row.get("unit_id")
                    or unit is None
                    or row.get("source_entity_id") != unit.get("source_entity_id")
                    or row.get("source_entity_type") != unit.get("source_entity_type")
                    or row.get("unit_type") != unit.get("unit_type")
                    or row.get("snapshot_cutoff") != state["snapshot_cutoff"]
                    or row.get("content_hash") != unit.get("content_hash")
                    or row.get("provenance") != unit.get("provenance")
                    or row.get("temporal") != unit.get("temporal")
                ):
                    raise C1PipelineError("metadata row mapping không khớp logical units")
                if unit["source_entity_id"] in seen_entities:
                    raise C1PipelineError("logical units có source_entity_id trùng")
                seen_entities.add(unit["source_entity_id"])
                header = unit.get("context_header")
                if not isinstance(header, str):
                    raise C1PipelineError("logical unit thiếu context_header")
                document, references, structure = _parse_header(header)
                if (
                    document != row.get("document")
                    or references != row.get("document_references")
                    or structure != row.get("structure")
                ):
                    raise C1PipelineError("metadata header không khớp logical unit")
                self.metadata_by_row_id[expected_row_id] = row
                self.metadata_by_unit_id[row["unit_id"]] = row
                if unit.get("unit_type") in {"PROVISION_VERSION", *SUPPORT_TYPES}:
                    self.row_by_entity[unit["source_entity_id"]] = expected_row_id
                if unit.get("unit_type") == "PROVISION_VERSION":
                    if unit.get("source_entity_type") != "PROVISION_VERSION":
                        raise C1PipelineError("provision unit có source_entity_type sai")
                    primary_document = row.get("document")
                    number = (
                        primary_document.get("number")
                        if isinstance(primary_document, dict)
                        else None
                    )
                    if number:
                        self.units_by_document[number].append(unit)
                    title = (
                        primary_document.get("title")
                        if isinstance(primary_document, dict)
                        else None
                    )
                    if number and title:
                        aliases[number].add(title)
                        name = re.sub(
                            rf"(?:\s+số)?\s*{re.escape(number)}\s*$",
                            "",
                            title,
                            flags=re.IGNORECASE,
                        ).strip()
                        if name:
                            aliases[number].add(name)
                            year = re.search(r"/((?:19|20)\d{2})/", number)
                            if year:
                                aliases[number].add(f"{name} {year.group(1)}")

            self.units = units
            self.snapshot_cutoff = state["snapshot_cutoff"]
            self.units_path = units_path
            self.catalog_path = catalog_path
            self.document_aliases = {
                number: sorted(titles) for number, titles in sorted(aliases.items())
            }
            self.dense_manifest = dense_manifest
            self.index_input_hashes = self._input_hashes(bundle, state, channels, dense_manifest)
            self.bm25 = BM25Retriever(self.index_dir / "sparse", self.metadata_dir)
        except C1PipelineError:
            raise
        except (
            BM25RetrievalError,
            ExactReferenceError,
            MetadataIndexError,
            ProvisionIndexError,
            OSError,
            TypeError,
            KeyError,
            AttributeError,
            ValueError,
        ) as error:
            raise C1PipelineError(str(error)) from error

    def _alias_resolution(self, query_plan: dict) -> dict[tuple[str, ...], str]:
        """Giải alias mơ hồ theo văn bản duy nhất còn hiệu lực tại `legal_as_of`; thiếu căn cứ thì bỏ trống.

        Chỉ áp dụng khi mọi ý dùng chung một `legal_as_of` đã xác định; mốc khác nhau hoặc khoảng thời gian
        giữ nguyên trạng thái mơ hồ.
        """
        candidate_sets = {
            tuple(sorted(item["candidates"]))
            for item in query_plan.get("unresolved_fields", [])
            if item.get("reason") == "AMBIGUOUS_DOCUMENT_ALIAS"
        }
        issues = query_plan.get("issues", [])
        times = {issue.get("legal_as_of") for issue in issues}
        if (
            not candidate_sets
            or not issues
            or len(times) != 1
            or None in times
            or any(
                issue.get("legal_interval") is not None or issue.get("time_basis") == "UNRESOLVED"
                for issue in issues
            )
        ):
            return {}
        resolution = {}
        for candidates in sorted(candidate_sets):
            number = resolve_alias_by_legal_time(
                self.units_by_document,
                list(candidates),
                issues[0],
                snapshot_cutoff=self.snapshot_cutoff,
            )
            if number is not None:
                resolution[candidates] = number
        return resolution

    def _input_hashes(
        self, bundle: dict, state: dict, channels: dict, dense_manifest: dict
    ) -> dict:
        manifests = {}
        for name, record in channels.items():
            manifest = (
                dense_manifest
                if name == "dense"
                else _read_json(
                    self.index_dir / record["path"] / record["manifest"],
                    f"{name} index manifest",
                )
            )
            manifests[name] = {
                "manifest_sha256": record["manifest_sha256"],
                "output_sha256": record["output_sha256"],
                "input_sha256": {
                    input_name: input_record.get("sha256")
                    for input_name, input_record in (manifest.get("inputs") or {}).items()
                    if isinstance(input_record, dict)
                },
            }
        return {
            "provision_manifest_sha256": _sha256(self.index_dir / "provision_manifest.json"),
            "logical_retrieval_units_sha256": state["units_sha256"],
            "catalog_sha256": state["catalog_sha256"],
            "run_json_sha256": state["run_sha256"],
            "source_inputs": bundle.get("source", {}),
            "channel_manifests": manifests,
        }

    def _models(self) -> dict:
        reranker = (
            dict(self.reranker.model_info)
            if self.reranker is not None
            else {
                "name": self.reranker_model,
                "revision": RERANKER_SPECS[self.reranker_model]["revision"]
                if self.reranker_model in RERANKER_SPECS
                else _RERANKER_REVISION,
                "max_length": self.reranker_max_length,
                "batch_size": self.reranker_batch_size,
                "device": self.device,
            }
        )
        dense = {
            **self.dense_model,
            "encoding": self.dense_manifest.get("encoding"),
        }
        if not self.dense_enabled:
            dense["enabled"] = False
        return {"dense": dense, "reranker": reranker}

    def _context_tokenizer_info(self) -> dict:
        if not self._context_tokenizer_supplied:
            return {
                "name": _CONTEXT_TOKENIZER_NAME,
                "revision": _CONTEXT_TOKENIZER_REVISION,
            }
        return {
            "name": type(self.context_tokenizer).__name__,
            "revision": "caller_supplied",
        }

    def _ensure_context_tokenizer(self):
        if self.context_tokenizer is None:
            try:
                from labor_law_rag.retrieval.b0_pipeline import _load_context_tokenizer

                self.context_tokenizer = _load_context_tokenizer()
            except (ImportError, OSError, RuntimeError, ValueError) as error:
                raise C1PipelineError(
                    f"không nạp được tokenizer context đã khóa: {error}"
                ) from error
        return self.context_tokenizer

    def _response(
        self,
        query_plan: dict,
        eligibility: dict | None,
        *,
        status: str,
        end_stage: str,
        reason_code: str | None = None,
        applicability: dict | None = None,
        channels: dict | None = None,
        fused_candidates: list[dict] | None = None,
        reranked_candidates: list[dict] | None = None,
        query_compiler_hash: str | None = None,
        stage_mode: str = "seed",
        stages: list[str] | None = None,
    ) -> dict:
        result = {
            "system": "C1",
            "snapshot_cutoff": self.snapshot_cutoff,
            "scope": "FULL_C1_RETRIEVAL" if stage_mode == "full" else "SEED_RETRIEVAL",
            "status": status,
            "end_stage": end_stage,
            "query_plan": query_plan,
            "eligibility": eligibility,
            "applicability": applicability
            or {"source": "RULES", "rules_sha256": None, "evaluations": []},
            "channels": channels or {"exact_reference": [], "dense": [], "bm25": []},
            "fused_candidates": fused_candidates or [],
            "reranked_candidates": reranked_candidates or [],
            "models": self._models(),
            "index_input_hashes": self.index_input_hashes,
        }
        if reason_code is not None:
            result["reason_code"] = reason_code
        if query_compiler_hash is not None:
            result["query_compiler"] = {"document_aliases_sha256": query_compiler_hash}
        if not self.temporal_gate:
            result["ablation"] = {"temporal_gate": False}
        if stage_mode == "full":
            result["models"]["context_tokenizer"] = self._context_tokenizer_info()
            result["models"]["context_token_budget"] = self.context_token_budget
            result["graph_binding"] = copy.deepcopy(self.graph_binding)
            result["stages"] = list(stages or [])
        return result

    def _validate_hits(
        self,
        channel: str,
        hits: list[dict],
        eligible_row_ids: set[int],
        issue_ids_by_row_id: dict,
        *,
        limit: int = 100,
    ) -> list[dict]:
        if not isinstance(hits, list) or len(hits) > limit:
            raise C1PipelineError(f"{channel} trả hit list ngoài giới hạn")
        result = []
        for hit in hits:
            if not isinstance(hit, dict):
                raise C1PipelineError(f"{channel} trả hit không phải object")
            row_id = hit.get("row_id")
            if type(row_id) is not int or row_id not in eligible_row_ids:
                raise C1PipelineError(f"{channel} trả row ngoài eligibility mask")
            row = self.metadata_by_row_id.get(row_id)
            if (
                row is None
                or row.get("unit_type") not in {"PROVISION_VERSION", *SUPPORT_TYPES}
                or hit.get("unit_id") != row["unit_id"]
                or hit.get("source_entity_id") != row["source_entity_id"]
                or row.get("source_entity_type")
                != (
                    "PROVISION_VERSION"
                    if row.get("unit_type") == "PROVISION_VERSION"
                    else SUPPORT_TYPES.get(row.get("unit_type"))
                )
            ):
                raise C1PipelineError(f"{channel} trả hit sai row/unit/source mapping")
            score = _number(hit.get("score"), f"{channel}.score")
            row_issue_ids = issue_ids_by_row_id.get(str(row_id))
            if not isinstance(row_issue_ids, list) or not row_issue_ids:
                raise C1PipelineError(f"{channel} trả hit không có issue eligibility")
            result.append(
                {
                    **hit,
                    "score": score,
                    "eligible_issue_ids": list(row_issue_ids),
                }
            )
        return result

    def _ungated_eligibility(self, query_plan: dict, eligibility: dict) -> dict:
        """Ablation tắt temporal gate: mọi PROVISION_VERSION đủ điều kiện cho mọi issue.

        Giữ `decisions` của gate để trace cho thấy phán quyết đã bị bỏ qua; loại unit hỗ trợ vì
        chúng cần kiểm tra graph (thuộc gate).
        """
        issue_ids = [issue["issue_id"] for issue in query_plan["issues"]]
        row_ids = sorted(
            row_id
            for row_id, row in self.metadata_by_row_id.items()
            if row.get("unit_type") == "PROVISION_VERSION"
        )
        return {
            **eligibility,
            "eligible_row_ids": row_ids,
            "issue_ids_by_row_id": {str(row_id): list(issue_ids) for row_id in row_ids},
        }

    def _eligible_source(self, source_entity_id: str, issue_ids_by_row_id: dict) -> dict:
        row_id = self.row_by_entity.get(source_entity_id)
        if row_id is None:
            raise C1PipelineError("fused candidate không trỏ tới evidence unit đã nạp")
        unit = self.units_by_id[self.metadata_by_row_id[row_id]["unit_id"]]
        issue_ids = issue_ids_by_row_id.get(str(row_id))
        if not isinstance(issue_ids, list) or not issue_ids:
            raise C1PipelineError("fused candidate không có issue eligibility")
        return {
            "row_id": row_id,
            "unit": unit,
            "eligible_issue_ids": list(issue_ids),
            "source_provenance": {
                "snapshot_cutoff": self.snapshot_cutoff,
                "logical_retrieval_units_sha256": self.index_input_hashes[
                    "logical_retrieval_units_sha256"
                ],
                "metadata_index_manifest_sha256": self.index_input_hashes["channel_manifests"][
                    "metadata"
                ]["manifest_sha256"],
                "source_entity_type": unit["source_entity_type"],
                "source_entity_id": source_entity_id,
                "unit_id": unit["unit_id"],
                "content_hash": unit["content_hash"],
                "provenance": unit["provenance"],
            },
        }

    def _load_content_graph(self) -> GraphStore:
        if self.graph_store is not None:
            return self.graph_store
        if self.graph_dir is None:
            raise C1PipelineError("full mode cần graph_dir")
        project_root = next(
            (
                path
                for path in (self.index_dir.resolve(), *self.index_dir.resolve().parents)
                if (path / "pyproject.toml").is_file()
            ),
            None,
        )
        try:
            graph = GraphStore.load(self.graph_dir, project_root=project_root)
        except GraphInputError as error:
            raise C1PipelineError(str(error)) from error
        if graph.manifest.get("graph_role") != "CONTENT_QUERY_SCOPED":
            raise C1PipelineError("C1 full mode cần graph CONTENT_QUERY_SCOPED đã bind nguồn")
        if (
            graph.manifest.get("snapshot_cutoff") != self.snapshot_cutoff
            or graph.manifest.get("logical_units_sha256")
            != self.index_input_hashes["logical_retrieval_units_sha256"]
        ):
            raise C1PipelineError("graph không cùng snapshot hoặc logical units của C1 index")
        manifest_path = self.graph_dir / "manifest.json"
        if not manifest_path.is_file():
            manifest_path = self.graph_dir / "run.json"
        if not manifest_path.is_file():
            raise C1PipelineError("graph thiếu manifest để tạo binding")
        config_sha256 = self._graph_config_sha256()
        self.graph_binding = {
            "graph_role": graph.manifest.get("graph_role"),
            "logical_units_sha256": graph.manifest.get("logical_units_sha256"),
            "manifest_sha256": _sha256(manifest_path),
            "config_sha256": config_sha256,
        }
        self.graph_store = graph
        return graph

    def _graph_config_sha256(self) -> str:
        if not isinstance(self.graph_config, dict):
            raise C1PipelineError("full mode cần graph_config object")
        canonical = json.dumps(
            self.graph_config,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
            allow_nan=False,
        ).encode("utf-8")
        if self.graph_config_path is not None:
            try:
                loaded = json.loads(self.graph_config_path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError) as error:
                raise C1PipelineError(f"không đọc được graph config đã bind: {error}") from error
            if loaded != self.graph_config:
                raise C1PipelineError("graph config object khác file config đã bind")
        return hashlib.sha256(canonical).hexdigest()

    @staticmethod
    def _applicability_input(
        applicability_decisions: dict | None, applicability_rules: dict | None
    ) -> dict:
        if applicability_decisions is not None:
            return {"source": "REVIEWED_DECISIONS", "rules_sha256": None, "evaluations": []}
        if applicability_rules is None:
            return {"source": "AUTO_ORDINARY", "rules_sha256": None, "evaluations": []}
        try:
            rules_sha256 = query_plan_sha256(applicability_rules)
        except QueryEligibilityError as error:
            raise C1PipelineError(f"applicability rules không phải JSON chuẩn: {error}") from error
        return {"source": "RULES", "rules_sha256": rules_sha256, "evaluations": []}

    def _build_issue_packets(
        self,
        query_plan: dict,
        applicability_decisions: dict,
        eligibility: dict,
        fused_by_source: dict,
        graph: GraphStore,
        issue_clarifications: dict[str, tuple[str, str]] | None = None,
    ) -> tuple[object, list[dict], dict[str, dict[str, list[str]]], dict[str, list[dict]]]:
        units_sha256 = self.index_input_hashes["logical_retrieval_units_sha256"]
        try:
            context = prepare_query_eligibility_context(
                query_plan,
                self.units,
                applicability_decisions,
                snapshot_cutoff=self.snapshot_cutoff,
                units_sha256=units_sha256,
            )
        except GraphInputError as error:
            raise C1PipelineError(str(error)) from error
        eligibility_digest = hashlib.sha256(
            json.dumps(
                eligibility,
                sort_keys=True,
                ensure_ascii=False,
                separators=(",", ":"),
                allow_nan=False,
            ).encode("utf-8")
        ).hexdigest()
        if (
            context.query_plan_sha256 != eligibility.get("query_plan_sha256")
            or context.logical_units_sha256 != units_sha256
            or context.receipt_sha256 != eligibility_digest
        ):
            raise C1PipelineError("eligibility context không khớp receipt đã dùng để lọc kênh")

        issue_order = [issue["issue_id"] for issue in query_plan["issues"]]
        seed_ids_by_issue = {
            issue_id: {
                source_id
                for source_id, candidate in fused_by_source.items()
                if issue_id in candidate["eligible_issue_ids"]
                and (self.units_by_id[candidate["unit_id"]]["source_entity_type"], source_id)
                in graph.nodes
            }
            for issue_id in issue_order
        }
        role_assignments_by_issue, proofs_by_issue = build_source_role_assignments(
            query_plan,
            self.units,
            context.eligible_entity_ids_by_issue,
            context.source_proof_by_entity,
            seed_ids_by_issue,
        )
        packets = []
        for issue in query_plan["issues"]:
            issue_id = issue["issue_id"]
            if issue_id in (issue_clarifications or {}):
                packets.append(
                    {
                        "issue_id": issue_id,
                        "status": "UNSUPPORTED",
                        "reason_code": issue_clarifications[issue_id][1],
                        "evidence_nodes": [],
                        "paths": [],
                        "discovery_paths": [],
                    }
                )
                continue
            seeds = [
                {
                    "source_entity_type": self.units_by_id[candidate["unit_id"]][
                        "source_entity_type"
                    ],
                    "source_entity_id": source_id,
                    "rank": candidate["rank"],
                    "unit_ids": [candidate["unit_id"]],
                }
                for source_id, candidate in fused_by_source.items()
                if source_id in seed_ids_by_issue[issue_id]
            ]
            role_assignments = role_assignments_by_issue[issue_id]
            role_proofs = proofs_by_issue[issue_id]
            # Mỗi issue có lượt duyệt riêng; issue trước không được tiêu hết lượt của issue sau.
            work_budget = GraphTraversalBudget(
                max_nodes_examined=self.graph_config.get("max_nodes_examined", 2000),
                max_edges_examined=self.graph_config.get("max_edges_examined", 10000),
            )
            try:
                expansion = expand_from_seeds(
                    graph,
                    self.units_by_id,
                    query_plan,
                    seeds,
                    self.graph_config,
                    eligibility_context=context,
                    issue_id=issue_id,
                    role_assignments=role_assignments,
                    role_assignment_proofs=role_proofs,
                    work_budget=work_budget,
                )
                packet = build_packet(
                    graph,
                    self.units_by_id,
                    query_plan,
                    expansion,
                    eligibility_context=context,
                    issue_id=issue_id,
                    role_assignments=role_assignments,
                    role_assignment_proofs=role_proofs,
                    validate=False,
                )
                validate_packet(
                    packet,
                    graph,
                    self.units_by_id,
                    eligibility_context=context,
                    role_assignments=role_assignments,
                    role_assignment_proofs=role_proofs,
                    replay_expansion=expansion,
                )
            except GraphInputError as error:
                if error.reason_code != "AFTER_SNAPSHOT" or issue_clarifications is None:
                    raise C1PipelineError(str(error)) from error
                issue_clarifications[issue_id] = ("INSUFFICIENT_EVIDENCE", error.reason_code)
                packets.append(
                    {
                        "issue_id": issue_id,
                        "status": "UNSUPPORTED",
                        "reason_code": error.reason_code,
                        "evidence_nodes": [],
                        "paths": [],
                        "discovery_paths": [],
                    }
                )
                continue
            packets.append(
                {
                    "issue_id": issue_id,
                    **packet,
                    "role_assignments": copy.deepcopy(role_assignments),
                    "role_assignment_proofs": copy.deepcopy(role_proofs),
                }
            )
        return context, packets, role_assignments_by_issue, proofs_by_issue

    def _full_candidate_pool(
        self,
        issue_packets: list[dict],
        fused_by_source: dict,
        issue_ids_by_row_id: dict,
    ) -> dict[str, dict]:
        pool = {}
        issue_index = {packet["issue_id"]: index for index, packet in enumerate(issue_packets)}
        for packet in issue_packets:
            issue_id = packet["issue_id"]
            refs = {
                row["entity_id"]: row
                for row in packet.get("candidate_refs", [])
                if row.get("entity_type") in {"PROVISION_VERSION", *SUPPORT_TYPES.values()}
            }
            for node in packet.get("evidence_nodes", []):
                source_id, unit_id = node["source_entity_id"], node["unit_id"]
                unit = self.units_by_id.get(unit_id)
                if (
                    unit is None
                    or unit.get("unit_type") not in {"PROVISION_VERSION", *SUPPORT_TYPES}
                    or unit.get("source_entity_type") != node.get("source_entity_type")
                    or unit.get("source_entity_id") != source_id
                ):
                    raise C1PipelineError("graph evidence node không ánh xạ tới logical unit C1")
                row = pool.get(source_id)
                if row is None:
                    fused = fused_by_source.get(source_id)
                    try:
                        resolved = self._eligible_source(source_id, issue_ids_by_row_id)
                    except C1PipelineError:
                        continue
                    row = {
                        "source_entity_id": source_id,
                        "row_id": resolved["row_id"],
                        "unit_id": unit_id,
                        "unit_type": unit["unit_type"],
                        "fusion_rank": fused["rank"] if fused else None,
                        "fusion_score": fused["score"] if fused else 0.0,
                        "eligible_issue_ids": resolved["eligible_issue_ids"],
                        "source_provenance": resolved["source_provenance"],
                        "channel_hits": fused["channel_hits"] if fused else {},
                        "issue_roles": {},
                        "issue_segments": {},
                        "graph_rank": {},
                        "graph_issue_order": {},
                    }
                    pool[source_id] = row
                elif row["unit_id"] != unit_id:
                    raise C1PipelineError("graph ánh xạ một provision version tới nhiều unit")
                row["issue_roles"][issue_id] = list(node.get("roles", []))
                row["issue_segments"][issue_id] = copy.deepcopy(node.get("applicable_segments", []))
                candidate_ref = refs.get(source_id, {})
                rank = candidate_ref.get("rank")
                if type(rank) is int:
                    old = row["graph_rank"].get(issue_id)
                    row["graph_rank"][issue_id] = rank if old is None else min(old, rank)
                row["graph_issue_order"][issue_id] = issue_index[issue_id]
        return pool

    def _admit_full_candidates(
        self,
        query_plan: dict,
        issue_packets: list[dict],
        pool: dict,
        eligibility_context=None,
    ) -> list[dict]:
        limit = _PRE_RERANK_BUDGET
        selected = []
        selected_ids = set()
        covered_slots = set()
        required_by_issue = {
            issue["issue_id"]: set(issue.get("required_evidence_roles", []))
            for issue in query_plan["issues"]
        }
        interval_targets = {}
        try:
            for issue in query_plan["issues"]:
                interval = issue.get("legal_interval")
                if isinstance(interval, dict):
                    interval_targets[issue["issue_id"]] = (
                        date.fromisoformat(interval["start"]),
                        date.fromisoformat(interval["end"]) + timedelta(days=1),
                    )
        except (KeyError, TypeError, ValueError, OverflowError) as error:
            raise C1PipelineError(
                f"legal_interval không hợp lệ trong candidate admission: {error}"
            ) from error
        covered_intervals = {
            (issue_id, role): []
            for issue_id, roles in required_by_issue.items()
            if issue_id in interval_targets
            for role in roles
        }
        issue_order = {issue["issue_id"]: index for index, issue in enumerate(query_plan["issues"])}

        def add_group(source_ids: list[str]) -> bool:
            new_ids = list(
                dict.fromkeys(
                    source_id for source_id in source_ids if source_id not in selected_ids
                )
            )
            if (
                any(source_id not in pool for source_id in source_ids)
                or len(selected_ids) + len(new_ids) > limit
            ):
                return False
            selected.extend(new_ids)
            selected_ids.update(new_ids)
            return True

        def source_segments(source_id: str, issue_id: str, role: str) -> list[tuple[date, date]]:
            candidate = pool.get(source_id, {})
            if role not in candidate.get("issue_roles", {}).get(issue_id, []):
                return []
            segments = []
            for segment in candidate.get("issue_segments", {}).get(issue_id, []):
                try:
                    segments.append(
                        (
                            date.fromisoformat(segment["start_inclusive"]),
                            date.fromisoformat(segment["end_exclusive"]),
                        )
                    )
                except (KeyError, TypeError, ValueError) as error:
                    raise C1PipelineError(
                        f"applicable_segments sai trong candidate admission: {error}"
                    ) from error
            return segments

        def refresh_covered_slots() -> None:
            covered_slots.clear()
            for issue_id, required in required_by_issue.items():
                for source_id in selected_ids:
                    roles = pool[source_id]["issue_roles"].get(issue_id, [])
                    for role in required.intersection(roles):
                        slot = (issue_id, role)
                        if issue_id not in interval_targets:
                            covered_slots.add(slot)
                            continue
                        spans = merge_intervals(
                            [
                                *covered_intervals[slot],
                                *source_segments(source_id, issue_id, role),
                            ]
                        )
                        covered_intervals[slot] = spans
                for role in required:
                    slot = (issue_id, role)
                    if issue_id in interval_targets and not uncovered_segments(
                        interval_targets[issue_id], covered_intervals[slot]
                    ):
                        covered_slots.add(slot)

        def group_gain(issue_id: str, source_ids: list[str]) -> float:
            gain = 0.0
            for role in required_by_issue[issue_id]:
                slot = (issue_id, role)
                matching = [
                    source_id
                    for source_id in source_ids
                    if role in pool.get(source_id, {}).get("issue_roles", {}).get(issue_id, [])
                ]
                if not matching:
                    continue
                if issue_id not in interval_targets:
                    gain += float(slot not in covered_slots)
                    continue
                target = interval_targets[issue_id]
                old_gaps = uncovered_segments(target, covered_intervals[slot])
                additions = [
                    segment
                    for source_id in matching
                    for segment in source_segments(source_id, issue_id, role)
                ]
                new_gaps = uncovered_segments(target, [*covered_intervals[slot], *additions])
                old_missing = sum((end - start).days for start, end in old_gaps)
                new_missing = sum((end - start).days for start, end in new_gaps)
                gain += (old_missing - new_missing) / (target[1] - target[0]).days
            return gain

        path_groups = []
        for packet in issue_packets:
            issue_id = packet["issue_id"]
            for path in packet.get("paths", []):
                source_ids = list(
                    dict.fromkeys(
                        ref["entity_id"]
                        for ref in [
                            *path.get("node_refs", []),
                            *path.get("support_entity_refs", []),
                        ]
                        if ref.get("entity_type") in {"PROVISION_VERSION", *SUPPORT_TYPES.values()}
                    )
                )
                if source_ids:
                    path_groups.append(
                        (issue_order[issue_id], issue_id, path.get("path_id", ""), source_ids)
                    )

        # Dùng cùng owner xác định target như selector, không để Điều được hỏi trực tiếp
        # bị lấp mất bởi các Khoản có điểm fusion cao hơn.
        nodes = {
            (packet["issue_id"], node["evidence_id"]): node
            for packet in issue_packets
            for node in packet.get("evidence_nodes", [])
        }
        for requirement in _reference_requirements(
            query_plan,
            getattr(self, "metadata_by_unit_id", {}),
            nodes,
            eligibility_context,
            target_only=True,
        ):
            sources = {
                nodes[key]["source_entity_id"]
                for key in requirement["node_keys"]
                if nodes[key]["source_entity_id"] in pool
            }
            if sources:
                best = min(sources, key=lambda sid: (pool[sid]["fusion_rank"] or math.inf, sid))
                add_group([best])
        refresh_covered_slots()

        def admit_required_groups(groups: list[tuple]) -> None:
            blocked = set()
            while len(selected_ids) < limit:
                options = []
                for order, issue_id, group_id, source_ids in groups:
                    key = (issue_id, group_id, tuple(source_ids))
                    if key in blocked:
                        continue
                    gain = group_gain(issue_id, source_ids)
                    if gain <= 0:
                        continue
                    new_count = len(set(source_ids) - selected_ids)
                    options.append(
                        (
                            -gain / max(1, new_count),
                            -gain,
                            new_count,
                            order,
                            min((pool[sid]["fusion_rank"] or math.inf) for sid in source_ids),
                            group_id,
                            tuple(source_ids),
                            key,
                            source_ids,
                        )
                    )
                if not options:
                    return
                options.sort(key=lambda row: row[:7])
                best = options[0]
                if not add_group(best[8]):
                    blocked.add(best[7])
                    continue
                refresh_covered_slots()

        admit_required_groups(path_groups)
        singleton_groups = []
        for issue_id, required in required_by_issue.items():
            for source_id, candidate in pool.items():
                if required.intersection(candidate["issue_roles"].get(issue_id, [])):
                    singleton_groups.append(
                        (
                            issue_order[issue_id],
                            issue_id,
                            f"unit:{source_id}",
                            [source_id],
                        )
                    )
        admit_required_groups(singleton_groups)

        seed_tail = sorted(
            (
                source_id
                for source_id, candidate in pool.items()
                if candidate["fusion_rank"] is not None
            ),
            key=lambda source_id: (pool[source_id]["fusion_rank"], source_id),
        )
        graph_only = [
            source_id for source_id, candidate in pool.items() if candidate["fusion_rank"] is None
        ]
        tail_order = (getattr(self, "graph_config", None) or {}).get(
            "graph_tail_order", "graph_rank"
        )
        if tail_order in {"bm25", "dense", "rrf"}:
            # Ứng viên chỉ đến từ graph không có hạng fusion; xếp theo độ liên quan với câu hỏi
            # (BM25, dense hoặc RRF của hai hạng) thay cho thứ tự hash của source_id.
            row_ids = {pool[source_id]["row_id"] for source_id in graph_only}
            channel_scores = []
            if tail_order in {"bm25", "rrf"}:
                channel_scores.append(
                    self.bm25.score_rows(query_plan["question"], eligible_row_ids=row_ids)
                )
            if tail_order in {"dense", "rrf"}:
                if self.dense is None:
                    raise C1PipelineError(f"graph_tail_order={tail_order} cần dense retriever")
                channel_scores.append(
                    self.dense.score_rows(query_plan["question"], eligible_row_ids=row_ids)
                )
            relevance = {source_id: 0.0 for source_id in graph_only}
            for scores in channel_scores:
                ordered = sorted(
                    graph_only,
                    key=lambda source_id, scores=scores: (
                        -scores.get(pool[source_id]["row_id"], -math.inf),
                        source_id,
                    ),
                )
                for position, source_id in enumerate(ordered, start=1):
                    relevance[source_id] += 1.0 / (60 + position)
            graph_tail = sorted(
                graph_only, key=lambda source_id: (-relevance[source_id], source_id)
            )
        elif tail_order == "graph_rank":
            graph_tail = sorted(
                graph_only,
                key=lambda source_id: (
                    min(candidate_rank for candidate_rank in pool[source_id]["graph_rank"].values())
                    if pool[source_id]["graph_rank"]
                    else 10**9,
                    source_id,
                ),
            )
        else:
            raise C1PipelineError(f"graph_tail_order không hợp lệ: {tail_order}")
        for source_id in [*seed_tail, *graph_tail]:
            add_group([source_id])
        return [pool[source_id] for source_id in selected]

    def _full_result(
        self,
        query_plan: dict,
        eligibility: dict,
        applicability: dict,
        channels: dict,
        fused: list[dict],
        ranked: list[dict],
        issue_packets: list[dict],
        eligibility_context,
        aliases_hash: str,
        stage_timings: dict,
        stages: list[str],
        issue_clarifications: dict[str, tuple[str, str]] | None = None,
    ) -> dict:
        tokenizer = self._ensure_context_tokenizer()
        from labor_law_rag.generation.context import (
            count_evidence_body_tokens,
            render_evidence_body,
        )

        try:
            selected = select_c1_evidence(
                query_plan,
                issue_packets,
                ranked,
                self.metadata_by_unit_id,
                self.units_by_id,
                token_budget=self.context_token_budget,
                render_evidence_body=render_evidence_body,
                count_evidence_body_tokens=lambda rows: count_evidence_body_tokens(rows, tokenizer),
                eligibility_context=eligibility_context,
            )
        except C1EvidenceError as error:
            raise C1PipelineError(str(error)) from error
        status = "RETRIEVAL_COMPLETE" if selected["status"] == "READY" else "INSUFFICIENT_EVIDENCE"
        reason_code = selected.get("reason_code")
        if issue_clarifications:
            clarification = _query_clarification(query_plan)
            status, reason_code = clarification or next(iter(issue_clarifications.values()))
        result = self._response(
            query_plan,
            eligibility,
            status=status,
            reason_code=reason_code,
            end_stage="EVIDENCE_SET",
            applicability=applicability,
            channels=channels,
            fused_candidates=fused,
            reranked_candidates=ranked,
            query_compiler_hash=aliases_hash,
            stage_mode="full",
            stages=stages,
        )
        result["scope"] = "FULL_C1_RETRIEVAL"
        result["end_stage"] = "CONTEXT_PROJECTION"
        result["selection"] = {
            key: selected[key]
            for key in (
                "status",
                "reason_code",
                "token_count",
                "token_budget",
                "covered_issue_roles",
                "missing_issue_roles",
                "diagnostics",
            )
        }
        result["generator_context"] = selected["generator_context"]
        result["issue_clarifications"] = [
            {"issue_id": issue_id, "status": status, "reason_code": reason}
            for issue_id, (status, reason) in (issue_clarifications or {}).items()
        ]
        result["stage_timings_seconds"] = dict(stage_timings)
        result["evidence_packet"] = {
            "schema_version": 1,
            "system": "C1",
            "status": selected["status"],
            "query_plan": copy.deepcopy(query_plan),
            "eligibility_receipt": copy.deepcopy(eligibility),
            "query_eligibility_context": {
                "query_plan_sha256": eligibility_context.query_plan_sha256,
                "logical_units_sha256": eligibility_context.logical_units_sha256,
                "snapshot_cutoff": eligibility_context.snapshot_cutoff,
                "receipt_sha256": eligibility_context.receipt_sha256,
            },
            "issue_packets": copy.deepcopy(issue_packets),
            "selected_evidence": copy.deepcopy(selected["selected_evidence"]),
            "selected_paths": copy.deepcopy(selected["selected_paths"]),
            "selection": copy.deepcopy(result["selection"]),
            "generator_context": copy.deepcopy(selected["generator_context"]),
        }
        return result

    def _prepare_retrieval_inputs(
        self,
        question: str,
        *,
        mode: str,
        legal_as_of: str | None,
        legal_interval: dict | None,
        case_facts: list[dict] | None,
        applicability_decisions: dict | None,
        applicability_rules: dict | None,
        document_aliases: dict[str, list[str]] | None,
        query_time_context: dict | None,
    ) -> dict:
        if mode not in {"seed", "full"}:
            raise C1PipelineError("mode phải là seed hoặc full")
        if mode == "full" and not self.temporal_gate:
            # Graph và evidence selection lọc lại hiệu lực nên sẽ che tác dụng của N_TEMP.
            raise C1PipelineError("temporal_gate=False chỉ áp dụng cho mode seed")
        if not isinstance(question, str) or not question.strip():
            raise C1PipelineError("question phải là chuỗi không rỗng")
        if applicability_decisions is not None and applicability_rules is not None:
            raise C1PipelineError(
                "applicability_decisions and applicability_rules are mutually exclusive"
            )
        if mode == "full" and (
            self.graph_dir is None
            or not isinstance(self.graph_config, dict)
            or type(self.context_token_budget) is not int
            or self.context_token_budget <= 0
        ):
            raise C1PipelineError(
                "full mode cần graph_dir, graph_config và context_token_budget tường minh"
            )
        full_started = perf_counter() if mode == "full" else None
        stage_timings = {}
        graph = None
        stages = []
        aliases = self.document_aliases if document_aliases is None else document_aliases
        aliases_hash = document_aliases_sha256(aliases)
        query_plan = compile_query(
            question,
            legal_as_of=legal_as_of,
            legal_interval=legal_interval,
            case_facts=case_facts,
            document_aliases=aliases,
        )
        from .query_time_context import apply_query_time_context

        query_plan = apply_query_time_context(query_plan, query_time_context)
        resolution = self._alias_resolution(query_plan)
        if resolution:
            query_plan = apply_query_time_context(
                compile_query(
                    question,
                    legal_as_of=legal_as_of,
                    legal_interval=legal_interval,
                    case_facts=case_facts,
                    document_aliases=aliases,
                    alias_resolution=resolution,
                ),
                query_time_context,
            )
            query_plan["alias_resolutions"] = [
                {
                    "candidates": list(candidates),
                    "resolved_number": number,
                    "basis": "DOCUMENT_IN_FORCE_AT_LEGAL_AS_OF",
                    "legal_as_of": query_plan["legal_as_of"],
                }
                for candidates, number in sorted(resolution.items())
            ]
        if mode == "full":
            stages.append("QUERY_COMPILER")
        if not query_plan.get("issues"):
            clarification = _query_clarification(query_plan)
            return {
                "early_response": self._response(
                    query_plan,
                    None,
                    status=clarification[0],
                    reason_code=clarification[1],
                    end_stage="QUERY_COMPILER",
                    applicability=self._applicability_input(
                        applicability_decisions, applicability_rules
                    ),
                    query_compiler_hash=aliases_hash,
                    stage_mode=mode,
                    stages=stages,
                )
            }

        clarification = _query_clarification(query_plan)
        issue_clarifications = _issue_clarifications(query_plan) if mode == "full" else {}
        if mode == "full" and len(issue_clarifications) == len(query_plan["issues"]):
            return {
                "early_response": self._response(
                    query_plan,
                    None,
                    status=clarification[0],
                    reason_code=clarification[1],
                    end_stage="QUERY_COMPILER",
                    applicability=self._applicability_input(
                        applicability_decisions, applicability_rules
                    ),
                    query_compiler_hash=aliases_hash,
                    stage_mode=mode,
                    stages=stages,
                )
            }

        if mode == "full":
            graph_load_started = perf_counter()
            graph = self._load_content_graph()
            stage_timings["graph_load_seconds"] = perf_counter() - graph_load_started

        if applicability_decisions is None:
            produced = produce_applicability(
                query_plan,
                self.units,
                applicability_rules,
                snapshot_cutoff=self.snapshot_cutoff,
                units_sha256=self.index_input_hashes["logical_retrieval_units_sha256"],
            )
            applicability_decisions = produced["receipt"]
            applicability = {
                "source": "AUTO_ORDINARY" if applicability_rules is None else "RULES",
                "rules_sha256": produced["rules_sha256"],
                "evaluations": produced["evaluations"],
            }
        else:
            applicability = {
                "source": "REVIEWED_DECISIONS",
                "rules_sha256": None,
                "evaluations": [],
            }
        if issue_clarifications:
            applicability_decisions = copy.deepcopy(applicability_decisions)
            for row in applicability_decisions["decisions"]:
                if row["issue_id"] in issue_clarifications and row["status"] == "TRUE":
                    row.update(
                        status="UNKNOWN",
                        reason_code=issue_clarifications[row["issue_id"]][1],
                    )
        eligibility = materialize_eligibility(
            query_plan,
            self.units,
            applicability_decisions,
            snapshot_cutoff=self.snapshot_cutoff,
            units_sha256=self.index_input_hashes["logical_retrieval_units_sha256"],
        )
        support_rows = [
            row
            for row in applicability_decisions["decisions"]
            if row["status"] == "TRUE"
            and self.units_by_entity[row["source_entity_id"]].get("unit_type") in SUPPORT_TYPES
        ]
        if support_rows:
            context = prepare_query_eligibility_context(
                query_plan,
                self.units,
                applicability_decisions,
                snapshot_cutoff=self.snapshot_cutoff,
                units_sha256=self.index_input_hashes["logical_retrieval_units_sha256"],
            )
            applicability_decisions = copy.deepcopy(applicability_decisions)
            for row in applicability_decisions["decisions"]:
                unit = self.units_by_entity[row["source_entity_id"]]
                if row["status"] == "TRUE" and unit.get("unit_type") in SUPPORT_TYPES:
                    reason = (
                        _content_unit_reason(unit, graph, context, row["issue_id"])
                        if graph is not None
                        else "SUPPORT_GRAPH_REQUIRED"
                    )
                    if reason:
                        row.update(status="UNKNOWN", reason_code=reason)
            eligibility = materialize_eligibility(
                query_plan,
                self.units,
                applicability_decisions,
                snapshot_cutoff=self.snapshot_cutoff,
                units_sha256=self.index_input_hashes["logical_retrieval_units_sha256"],
            )
        if not self.temporal_gate:
            eligibility = self._ungated_eligibility(query_plan, eligibility)
        if mode == "full":
            stages.append("ELIGIBILITY")

        # Gate tắt thì chỉ làm rõ thời gian thôi chặn truy xuất, giống B0; blocker khác vẫn giữ nguyên.
        blocker = clarification if self.temporal_gate else _non_temporal_clarification(query_plan)
        if blocker is not None and mode != "full":
            return {
                "early_response": self._response(
                    query_plan,
                    eligibility,
                    status=blocker[0],
                    reason_code=blocker[1],
                    end_stage="ELIGIBILITY",
                    applicability=applicability,
                    query_compiler_hash=aliases_hash,
                    stage_mode=mode,
                    stages=stages,
                )
            }

        eligible_row_ids = set(eligibility["eligible_row_ids"])
        if not eligible_row_ids:
            provisions = [
                row
                for row in eligibility["decisions"]
                if self.metadata_by_row_id[row["row_id"]]["unit_type"] == "PROVISION_VERSION"
            ]
            reasons = {row["reason_code"] for row in provisions}
            if "MISSING_APPLICABILITY_POLICY" in reasons:
                reason = "MISSING_APPLICABILITY_POLICY"
            elif "MISSING_APPLICABILITY_DECISION" in reasons:
                reason = "MISSING_APPLICABILITY_DECISION"
            elif provisions and all(row["status"] == "FALSE" for row in provisions):
                reason = "NO_APPLICABLE_PROVISIONS"
            else:
                reason = "UNKNOWN_APPLICABILITY"
            return {
                "early_response": self._response(
                    query_plan,
                    eligibility,
                    status="INSUFFICIENT_EVIDENCE",
                    reason_code=reason,
                    end_stage="ELIGIBILITY",
                    applicability=applicability,
                    query_compiler_hash=aliases_hash,
                    stage_mode=mode,
                    stages=stages,
                )
            }

        return {
            "early_response": None,
            "query_plan": query_plan,
            "eligibility": eligibility,
            "applicability_decisions": applicability_decisions,
            "applicability": applicability,
            "graph": graph,
            "issue_clarifications": issue_clarifications,
            "aliases_hash": aliases_hash,
            "stage_timings": stage_timings,
            "stages": stages,
            "full_started": full_started,
            "eligible_row_ids": eligible_row_ids,
        }

    def _run_channels_and_fusion(
        self,
        question: str,
        prep: dict,
        *,
        mode: str,
    ) -> tuple[dict, list[dict], dict[str, dict]]:
        query_plan = prep["query_plan"]
        eligibility = prep["eligibility"]
        eligible_row_ids = prep["eligible_row_ids"]
        article_mode = self.seed_fusion in ("article", "hybrid")
        bm25_deep, dense_deep = [], []
        try:
            exact_hits = retrieve_exact_reference_seeds(
                query_plan,
                self.metadata_dir,
                namespace="expand",
                eligible_row_ids=set(eligible_row_ids),
                limit=100,
            )
            if article_mode:
                # Chấm một lần; 100 hit đầu trùng đúng `retrieve(limit=100)` vì cùng `rank_channel_hits`.
                bm25_deep = rank_channel_hits(
                    "bm25",
                    self.bm25.score_rows(question, eligible_row_ids=set(eligible_row_ids)),
                    self.bm25.metadata,
                    self.channel_depth,
                )
                bm25_hits = bm25_deep[:100]
            else:
                bm25_hits = self.bm25.retrieve(
                    question, eligible_row_ids=set(eligible_row_ids), limit=100
                )
            dense_hits = []
            if self.dense_enabled:
                if self.dense is None:
                    self.dense = DenseRetriever(self.index_dir / "dense", self.metadata_dir)
                if article_mode:
                    dense_deep = rank_channel_hits(
                        "dense",
                        self.dense.score_rows(question, eligible_row_ids=set(eligible_row_ids)),
                        self.dense.metadata,
                        self.channel_depth,
                    )
                    dense_hits = dense_deep[:100]
                else:
                    dense_hits = self.dense.retrieve(
                        question, eligible_row_ids=set(eligible_row_ids), limit=100
                    )
        except (BM25RetrievalError, DenseRetrievalError, ExactReferenceError) as error:
            raise C1PipelineError(str(error)) from error

        issue_ids_by_row_id = eligibility["issue_ids_by_row_id"]
        channels = {
            "exact_reference": self._validate_hits(
                "exact_reference", exact_hits, eligible_row_ids, issue_ids_by_row_id
            ),
            "dense": self._validate_hits(
                "dense", dense_hits, eligible_row_ids, issue_ids_by_row_id
            ),
            "bm25": self._validate_hits("bm25", bm25_hits, eligible_row_ids, issue_ids_by_row_id),
        }
        if mode == "full":
            prep["stages"].append("CHANNELS")
        extension = []
        try:
            if article_mode:
                deep = {
                    name: self._validate_hits(
                        name, hits, eligible_row_ids, issue_ids_by_row_id, limit=self.channel_depth
                    )
                    for name, hits in (("dense", dense_deep), ("bm25", bm25_deep))
                }
                if self._article_item_by_source is None:
                    self._article_item_by_source = _article_items(
                        list(self.metadata_by_row_id.values())
                    )
                ranked = article_rrf(
                    (channels["exact_reference"], deep["dense"], deep["bm25"]),
                    self._article_item_by_source,
                )
                if self.seed_fusion == "hybrid":
                    # 100 seed đầu đúng RRF cấp unit của lượt native (top-10 không đổi); phần mở rộng là các Điều
                    # chưa có trong seed, xếp theo RRF cấp Điều trên kênh sâu.
                    fused = weighted_rrf(
                        channels["exact_reference"],
                        channels["dense"],
                        channels["bm25"],
                        limit=_SEED_FUSION_LIMIT,
                    )
                    extension = _hybrid_extension(
                        [c["source_entity_id"] for c in fused],
                        ranked,
                        self._article_item_by_source,
                        _PRE_RERANK_BUDGET - _SEED_FUSION_LIMIT,
                        start_rank=len(fused) + 1,
                    )
                else:
                    fused = ranked[:_SEED_FUSION_LIMIT]
                    extension = ranked[_SEED_FUSION_LIMIT:_PRE_RERANK_BUDGET]
            else:
                fused = weighted_rrf(
                    channels["exact_reference"],
                    channels["dense"],
                    channels["bm25"],
                    limit=100,
                )
        except (TypeError, ValueError) as error:
            raise C1PipelineError(str(error)) from error

        def resolve(candidates: list[dict]) -> dict[str, dict]:
            by_source = {}
            for candidate in candidates:
                source_id = candidate["source_entity_id"]
                resolved = self._eligible_source(source_id, issue_ids_by_row_id)
                hits = [hit for hit in candidate["channel_hits"].values() if hit is not None]
                if not hits or any(hit["row_id"] != resolved["row_id"] for hit in hits):
                    raise C1PipelineError("RRF gộp hit không cùng row mapping")
                candidate.update(
                    row_id=resolved["row_id"],
                    unit_id=resolved["unit"]["unit_id"],
                    eligible_issue_ids=resolved["eligible_issue_ids"],
                    source_provenance=resolved["source_provenance"],
                )
                by_source[source_id] = candidate
            return by_source

        fused_by_source = resolve(fused)
        # Điều hạng 101..200 của RRF cấp Điều: không làm seed graph (giới hạn 100) nhưng vào pool trước reranker.
        prep["seed_extension"] = resolve(extension)
        return channels, fused, fused_by_source

    def _reconstruct_fused_candidates(
        self,
        fused_top: list[dict],
        prep: dict,
        *,
        mode: str,
    ) -> tuple[dict, list[dict], dict[str, dict]]:
        if not isinstance(fused_top, list):
            raise C1PipelineError("fused_top phải là list")
        eligible_row_ids = prep["eligible_row_ids"]
        issue_ids_by_row_id = prep["eligibility"]["issue_ids_by_row_id"]
        if mode == "full":
            prep["stages"].append("CHANNELS")
        fused = []
        fused_by_source = {}
        seen_units = set()
        for index, item in enumerate(fused_top, start=1):
            if not isinstance(item, dict):
                raise C1PipelineError("phần tử fused_top phải là object")
            unit_id = item.get("unit_id")
            source_id = item.get("source_entity_id")
            row_id = item.get("row_id")
            rank = item.get("rank", index)
            if (
                not isinstance(unit_id, str)
                or not unit_id
                or not isinstance(source_id, str)
                or not source_id
                or type(row_id) is not int
                or type(rank) is not int
                or rank <= 0
            ):
                raise C1PipelineError("phần tử fused_top thiếu định danh hoặc thứ hạng hợp lệ")
            if row_id not in eligible_row_ids:
                raise C1PipelineError(f"fused_top chứa row_id={row_id} ngoài eligibility mask")
            if source_id in fused_by_source or unit_id in seen_units:
                raise C1PipelineError("fused_top trùng source_entity_id hoặc unit_id")
            score = _number(item.get("score"), "fused_top.score")
            resolved = self._eligible_source(source_id, issue_ids_by_row_id)
            if resolved["row_id"] != row_id or resolved["unit"]["unit_id"] != unit_id:
                raise C1PipelineError("fused_top không khớp metadata row_id/unit_id")
            candidate = {
                "source_entity_id": source_id,
                "score": score,
                "rank": rank,
                "channel_hits": copy.deepcopy(item.get("channel_hits") or {}),
                "row_id": resolved["row_id"],
                "unit_id": resolved["unit"]["unit_id"],
                "eligible_issue_ids": resolved["eligible_issue_ids"],
                "source_provenance": resolved["source_provenance"],
            }
            seen_units.add(unit_id)
            fused.append(candidate)
            fused_by_source[source_id] = candidate
        return {"exact_reference": [], "dense": [], "bm25": []}, fused, fused_by_source

    def _prepare_post_rrf_stage(
        self,
        prep: dict,
        channels: dict,
        fused: list[dict],
        fused_by_source: dict[str, dict],
        *,
        mode: str,
    ) -> dict:
        query_plan = prep["query_plan"]
        eligibility = prep["eligibility"]
        applicability = prep["applicability"]
        applicability_decisions = prep["applicability_decisions"]
        aliases_hash = prep["aliases_hash"]
        stage_timings = prep["stage_timings"]
        stages = prep["stages"]
        issue_clarifications = prep["issue_clarifications"]

        if not fused:
            return {
                "early_response": self._response(
                    query_plan,
                    eligibility,
                    status="INSUFFICIENT_EVIDENCE",
                    reason_code="NO_RETRIEVAL_CANDIDATES",
                    end_stage="CHANNELS",
                    applicability=applicability,
                    channels=channels,
                    query_compiler_hash=aliases_hash,
                    stage_mode=mode,
                    stages=stages,
                )
            }

        issue_packets = []
        eligibility_context = None
        if mode == "full":
            stages.append("RRF")
            graph_started = perf_counter()
            try:
                eligibility_context, issue_packets, _, _ = self._build_issue_packets(
                    query_plan,
                    applicability_decisions,
                    eligibility,
                    fused_by_source,
                    prep["graph"],
                    issue_clarifications,
                )
            except (
                GraphInputError,
                QueryEligibilityError,
                TypeError,
                KeyError,
                ValueError,
            ) as error:
                raise C1PipelineError(str(error)) from error
            stage_timings["graph_expansion_and_replay_seconds"] = perf_counter() - graph_started
            stages.append("GRAPH_EXPANSION")
            full_pool = self._full_candidate_pool(
                issue_packets, fused_by_source, eligibility["issue_ids_by_row_id"]
            )
            for source_id, candidate in prep.get("seed_extension", {}).items():
                if source_id in full_pool:
                    continue
                # Không có vai trò graph: chỉ vào qua seed_tail theo hạng RRF cấp Điều (sau 100 seed graph).
                full_pool[source_id] = {
                    "source_entity_id": source_id,
                    "row_id": candidate["row_id"],
                    "unit_id": candidate["unit_id"],
                    "unit_type": self.units_by_id[candidate["unit_id"]]["unit_type"],
                    "fusion_rank": candidate["rank"],
                    "fusion_score": candidate["score"],
                    "eligible_issue_ids": candidate["eligible_issue_ids"],
                    "source_provenance": candidate["source_provenance"],
                    "channel_hits": candidate["channel_hits"],
                    "issue_roles": {},
                    "issue_segments": {},
                    "graph_rank": {},
                    "graph_issue_order": {},
                }
            admitted = self._admit_full_candidates(
                query_plan, issue_packets, full_pool, eligibility_context
            )
            candidate_pool_by_source = {
                candidate["source_entity_id"]: candidate for candidate in admitted
            }
            if len(candidate_pool_by_source) > _PRE_RERANK_BUDGET:
                raise C1PipelineError(f"C1 full vượt B_pre={_PRE_RERANK_BUDGET} provision version")
        else:
            candidate_pool_by_source = {**fused_by_source, **prep.get("seed_extension", {})}
            admitted = list(candidate_pool_by_source.values())

        windows = [
            {
                "unit_id": candidate["unit_id"],
                "source_entity_id": source_id,
                "text": self.units_by_id[candidate["unit_id"]]["retrieval_text"],
            }
            for source_id, candidate in candidate_pool_by_source.items()
        ]
        if len({row["source_entity_id"] for row in windows}) > _PRE_RERANK_BUDGET:
            raise C1PipelineError(
                f"candidate pool vượt giới hạn {_PRE_RERANK_BUDGET} source_entity_id"
            )
        return {
            "early_response": None,
            "fused": fused,
            "issue_packets": issue_packets,
            "eligibility_context": eligibility_context,
            "admitted": admitted,
            "candidate_pool_by_source": candidate_pool_by_source,
            "windows": windows,
        }

    def _score_and_finalize(
        self,
        question: str,
        prep: dict,
        channels: dict,
        post_rrf: dict,
        *,
        mode: str,
        reranked_scores_by_unit_id: Mapping[str, float] | None = None,
    ) -> dict:
        if post_rrf["early_response"] is not None:
            return post_rrf["early_response"]

        query_plan = prep["query_plan"]
        eligibility = prep["eligibility"]
        applicability = prep["applicability"]
        aliases_hash = prep["aliases_hash"]
        stage_timings = prep["stage_timings"]
        stages = prep["stages"]
        full_started = prep["full_started"]
        issue_clarifications = prep["issue_clarifications"]
        fused = post_rrf["fused"]
        issue_packets = post_rrf["issue_packets"]
        eligibility_context = post_rrf["eligibility_context"]
        candidate_pool_by_source = post_rrf["candidate_pool_by_source"]
        windows = post_rrf["windows"]

        if not candidate_pool_by_source:
            if mode == "full":
                stage_timings["total_seconds"] = perf_counter() - full_started
                return self._full_result(
                    query_plan,
                    eligibility,
                    applicability,
                    channels,
                    fused,
                    [],
                    issue_packets,
                    eligibility_context,
                    aliases_hash,
                    stage_timings,
                    [*stages, "RERANKER", "EVIDENCE_SELECTION", "CONTEXT_PROJECTION"],
                    issue_clarifications,
                )
            return self._response(
                query_plan,
                eligibility,
                status="INSUFFICIENT_EVIDENCE",
                reason_code="NO_RETRIEVAL_CANDIDATES",
                end_stage="GRAPH_EXPANSION",
                applicability=applicability,
                channels=channels,
                fused_candidates=fused,
                query_compiler_hash=aliases_hash,
            )

        if reranked_scores_by_unit_id is not None:
            if not isinstance(reranked_scores_by_unit_id, Mapping):
                raise C1PipelineError("reranked_scores_by_unit_id phải là mapping")
            reranker_started = perf_counter()
            reranked = []
            for row in windows:
                unit_id = row["unit_id"]
                if unit_id not in reranked_scores_by_unit_id:
                    raise C1PipelineError(f"rerank thiếu điểm cho unit_id={unit_id}")
                reranked.append(
                    {
                        **row,
                        "reranker_score": _number(
                            reranked_scores_by_unit_id[unit_id], "reranker_score"
                        ),
                    }
                )
            if mode == "full":
                stage_timings["reranker_seconds"] = perf_counter() - reranker_started
        else:
            llm_spec = RERANKER_SPECS.get(self.reranker_model)
            if self.reranker is None:
                try:
                    if llm_spec is None:
                        self.reranker = B0Reranker(
                            device=self.device,
                            max_length=self.reranker_max_length,
                            batch_size=self.reranker_batch_size,
                        )
                    else:
                        self.reranker = make_llm_reranker(
                            self.reranker_model,
                            device=self.device,
                            max_length=self.reranker_max_length,
                            placement=self.reranker_placement,
                        )
                except (B0RerankerError, ImportError, OSError, RuntimeError) as error:
                    raise C1PipelineError(str(error)) from error
            model_info = getattr(self.reranker, "model_info", None)
            if (
                not isinstance(model_info, dict)
                or model_info.get("name") != self.reranker_model
                or model_info.get("revision")
                != (_RERANKER_REVISION if llm_spec is None else llm_spec["revision"])
                or model_info.get("max_length") != self.reranker_max_length
                or (llm_spec is None and model_info.get("batch_size") != self.reranker_batch_size)
                or "device" not in model_info
            ):
                raise C1PipelineError("reranker không khớp model pin hoặc tham số truy vấn")
            reranker_started = perf_counter()
            reranked = self.reranker.rerank(
                question, [dict(row) for row in windows], source_budget=_PRE_RERANK_BUDGET
            )
            if mode == "full":
                stage_timings["reranker_seconds"] = perf_counter() - reranker_started

        expected_by_id = {row["unit_id"]: row for row in windows}
        if not isinstance(reranked, list) or len(reranked) != len(windows):
            raise C1PipelineError("reranker thiếu hoặc thêm C1 logical unit")
        seen_ids = set()
        ranked = []
        for row in reranked:
            if (
                not isinstance(row, dict)
                or set(row) != {"unit_id", "source_entity_id", "text", "reranker_score"}
                or row.get("unit_id") not in expected_by_id
                or row["unit_id"] in seen_ids
                or row.get("source_entity_id") != expected_by_id[row["unit_id"]]["source_entity_id"]
                or row.get("text") != expected_by_id[row["unit_id"]]["text"]
            ):
                raise C1PipelineError("reranker trả candidate sai row mapping hoặc đổi nội dung")
            score = _number(row.get("reranker_score"), "reranker_score")
            seen_ids.add(row["unit_id"])
            fused_candidate = candidate_pool_by_source[row["source_entity_id"]]
            ranked.append(
                {
                    "source_entity_id": row["source_entity_id"],
                    "row_id": fused_candidate["row_id"],
                    "unit_id": row["unit_id"],
                    "unit_type": self.units_by_id[row["unit_id"]]["unit_type"],
                    "retrieval_text": row["text"],
                    "fusion_rank": fused_candidate.get("rank", fused_candidate.get("fusion_rank")),
                    "fusion_score": fused_candidate.get(
                        "score", fused_candidate.get("fusion_score", 0.0)
                    ),
                    "reranker_score": score,
                    "eligible_issue_ids": fused_candidate["eligible_issue_ids"],
                    "source_provenance": fused_candidate["source_provenance"],
                    "channel_hits": fused_candidate["channel_hits"],
                }
            )
        if seen_ids != set(expected_by_id):
            raise C1PipelineError("reranker thiếu hoặc thêm C1 logical unit")
        graph_config = getattr(self, "graph_config", None) or {}
        rank_policy = graph_config.get("graph_rank_policy", "score")
        if rank_policy in {"seed_articles_first", "seed_top_k"}:
            if self._article_item_by_source is None:
                self._article_item_by_source = _article_items(
                    list(self.metadata_by_row_id.values())
                )
            items = self._article_item_by_source
        if rank_policy == "seed_articles_first":
            # Điều chỉ graph đưa vào (không seed nào thuộc Điều đó) xếp sau mọi Điều của seed: graph mở rộng
            # đuôi danh sách (recall@100, complete@50) mà không tranh top-k với seed trước reranker.
            seed_items = {
                items.get(row["source_entity_id"], "source:" + row["source_entity_id"])
                for row in ranked
                if row["fusion_rank"] is not None
            }

            def graph_new(row: dict) -> bool:
                item = items.get(row["source_entity_id"], "source:" + row["source_entity_id"])
                return row["fusion_rank"] is None and item not in seed_items

        elif rank_policy in {"score", "seed_top_k"}:

            def graph_new(row: dict) -> bool:
                return False

        else:
            raise C1PipelineError(f"graph_rank_policy không hợp lệ: {rank_policy}")
        ranked.sort(
            key=lambda row: (
                graph_new(row),
                -row["reranker_score"],
                row["source_entity_id"],
                row["unit_id"],
            )
        )
        if rank_policy == "seed_top_k":
            # k Điều đầu lấy riêng từ seed (row có fusion_rank) theo điểm reranker, nên top-k giống hệt khi không
            # có graph; từ vị trí k+1 seed và ứng viên graph xếp chung theo điểm reranker.
            top_k = graph_config.get("graph_seed_top_k", 10)
            if type(top_k) is not int or top_k < 1:
                raise C1PipelineError("graph_seed_top_k phải là số nguyên dương")
            head, head_items = [], set()
            for row in ranked:
                if row["fusion_rank"] is None:
                    continue
                item = items.get(row["source_entity_id"], "source:" + row["source_entity_id"])
                if item not in head_items:
                    if len(head_items) == top_k:
                        break
                    head_items.add(item)
                head.append(row)
            head_ids = {row["unit_id"] for row in head}
            ranked = head + [row for row in ranked if row["unit_id"] not in head_ids]
        ranked = [dict(rank=index, **row) for index, row in enumerate(ranked, start=1)]
        if mode == "full":
            selection_started = perf_counter()
            result = self._full_result(
                query_plan,
                eligibility,
                applicability,
                channels,
                fused,
                ranked,
                issue_packets,
                eligibility_context,
                aliases_hash,
                stage_timings,
                [*stages, "RERANKER", "EVIDENCE_SELECTION", "CONTEXT_PROJECTION"],
                issue_clarifications,
            )
            stage_timings["selection_seconds"] = perf_counter() - selection_started
            stage_timings["total_seconds"] = perf_counter() - full_started
            result["stage_timings_seconds"] = stage_timings
            result["evidence_packet"]["stage_timings_seconds"] = copy.deepcopy(stage_timings)
            return result
        return self._response(
            query_plan,
            eligibility,
            status="RETRIEVAL_COMPLETE",
            end_stage="RERANKER",
            applicability=applicability,
            channels=channels,
            fused_candidates=fused,
            reranked_candidates=ranked,
            query_compiler_hash=aliases_hash,
        )

    def prepare_post_rrf(
        self,
        question: str,
        fused_top: list[dict],
        *,
        mode: str = "full",
        legal_as_of: str | None = None,
        legal_interval: dict | None = None,
        case_facts: list[dict] | None = None,
        applicability_decisions: dict | None = None,
        applicability_rules: dict | None = None,
        document_aliases: dict[str, list[str]] | None = None,
        query_time_context: dict | None = None,
    ) -> dict:
        """Khôi phục ngữ cảnh truy vấn và chạy hậu RRF đến trước bước reranker để tách pha CPU/GPU."""
        if self.seed_fusion != "unit":
            # `fused_top` chỉ giữ 100 seed; phần Điều 101..200 cần điểm kênh sâu nên phải chạy native.
            raise C1PipelineError("post-RRF replay chỉ hỗ trợ seed_fusion=unit")
        prep = self._prepare_retrieval_inputs(
            question,
            mode=mode,
            legal_as_of=legal_as_of,
            legal_interval=legal_interval,
            case_facts=case_facts,
            applicability_decisions=applicability_decisions,
            applicability_rules=applicability_rules,
            document_aliases=document_aliases,
            query_time_context=query_time_context,
        )
        if prep["early_response"] is not None:
            return {
                "early_response": prep["early_response"],
                "prep": prep,
                "channels": {"exact_reference": [], "dense": [], "bm25": []},
                "post_rrf": {"early_response": prep["early_response"]},
                "windows": [],
                "admitted": [],
            }
        channels, fused, fused_by_source = self._reconstruct_fused_candidates(
            fused_top, prep, mode=mode
        )
        post_rrf = self._prepare_post_rrf_stage(prep, channels, fused, fused_by_source, mode=mode)
        return {
            "early_response": post_rrf["early_response"],
            "prep": prep,
            "channels": channels,
            "post_rrf": post_rrf,
            "windows": list(post_rrf.get("windows", [])),
            "admitted": list(post_rrf.get("admitted", [])),
        }

    def finish_post_rrf(
        self,
        question: str,
        prepared: dict,
        *,
        mode: str = "full",
        reranked_scores_by_unit_id: Mapping[str, float] | None = None,
    ) -> dict:
        """Hoàn tất reranker (hoặc nạp điểm đã chấm) và chọn bằng chứng từ trạng thái `prepare_post_rrf`."""
        if prepared["early_response"] is not None:
            return prepared["early_response"]
        return self._score_and_finalize(
            question,
            prepared["prep"],
            prepared["channels"],
            prepared["post_rrf"],
            mode=mode,
            reranked_scores_by_unit_id=reranked_scores_by_unit_id,
        )

    def replay_post_rrf(
        self,
        question: str,
        fused_top: list[dict],
        *,
        mode: str = "full",
        legal_as_of: str | None = None,
        legal_interval: dict | None = None,
        case_facts: list[dict] | None = None,
        applicability_decisions: dict | None = None,
        applicability_rules: dict | None = None,
        document_aliases: dict[str, list[str]] | None = None,
        query_time_context: dict | None = None,
        reranked_scores_by_unit_id: Mapping[str, float] | None = None,
    ) -> dict:
        """Chạy lại chuỗi hậu RRF (graph expansion, candidate admission, rerank, evidence selection)."""
        prepared = self.prepare_post_rrf(
            question,
            fused_top,
            mode=mode,
            legal_as_of=legal_as_of,
            legal_interval=legal_interval,
            case_facts=case_facts,
            applicability_decisions=applicability_decisions,
            applicability_rules=applicability_rules,
            document_aliases=document_aliases,
            query_time_context=query_time_context,
        )
        return self.finish_post_rrf(
            question,
            prepared,
            mode=mode,
            reranked_scores_by_unit_id=reranked_scores_by_unit_id,
        )

    def retrieve(
        self,
        question: str,
        *,
        mode: str = "seed",
        legal_as_of: str | None = None,
        legal_interval: dict | None = None,
        case_facts: list[dict] | None = None,
        applicability_decisions: dict | None = None,
        applicability_rules: dict | None = None,
        document_aliases: dict[str, list[str]] | None = None,
        query_time_context: dict | None = None,
    ) -> dict:
        prep = self._prepare_retrieval_inputs(
            question,
            mode=mode,
            legal_as_of=legal_as_of,
            legal_interval=legal_interval,
            case_facts=case_facts,
            applicability_decisions=applicability_decisions,
            applicability_rules=applicability_rules,
            document_aliases=document_aliases,
            query_time_context=query_time_context,
        )
        if prep["early_response"] is None:
            channels, fused, fused_by_source = self._run_channels_and_fusion(
                question, prep, mode=mode
            )
            post_rrf = self._prepare_post_rrf_stage(
                prep, channels, fused, fused_by_source, mode=mode
            )
            result = self._score_and_finalize(question, prep, channels, post_rrf, mode=mode)
        else:
            result = prep["early_response"]
        if self.seed_fusion != "unit":
            # Lineage của chế độ gộp; chế độ unit giữ nguyên shape output của các lượt đã đóng băng.
            result["seed_fusion"] = {
                "mode": self.seed_fusion,
                "channel_depth": self.channel_depth,
                "seed_limit": _SEED_FUSION_LIMIT,
                "pool_budget": _PRE_RERANK_BUDGET,
                "rrf_weights": [3.0, 2.0, 1.0],
                "extension": [
                    {
                        "source_entity_id": source_id,
                        "rank": candidate["rank"],
                        "article_item": candidate["article_item"],
                    }
                    for source_id, candidate in prep.get("seed_extension", {}).items()
                ],
            }
        return result


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("question")
    parser.add_argument("--index-dir", required=True, help="Bundle C1 đã kiểm checksum")
    parser.add_argument("--mode", choices=("seed", "full"), default="seed")
    parser.add_argument("--graph-dir", type=Path)
    parser.add_argument("--graph-config", type=Path)
    parser.add_argument("--context-token-budget", type=int, default=4096)
    parser.add_argument("--document-aliases", type=Path)
    parser.add_argument("--device")
    parser.add_argument("--reranker-max-length", type=int, default=1024)
    parser.add_argument("--reranker-batch-size", type=int, default=4)
    parser.add_argument("--legal-as-of")
    parser.add_argument("--legal-interval", nargs=2, metavar=("START", "END"))
    parser.add_argument("--case-facts", type=Path)
    applicability_group = parser.add_mutually_exclusive_group()
    applicability_group.add_argument("--applicability-decisions", type=Path)
    applicability_group.add_argument("--applicability-rules", type=Path)
    args = parser.parse_args(argv)

    def read_json(path: Path, label: str):
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as error:
            parser.error(f"không đọc được --{label} JSON: {error}")

    case_facts = None if args.case_facts is None else read_json(args.case_facts, "case-facts")
    graph_config = (
        None if args.graph_config is None else read_json(args.graph_config, "graph-config")
    )
    document_aliases = (
        None
        if args.document_aliases is None
        else read_json(args.document_aliases, "document-aliases")
    )
    decisions = (
        None
        if args.applicability_decisions is None
        else read_json(args.applicability_decisions, "applicability-decisions")
    )
    rules = (
        None
        if args.applicability_rules is None
        else read_json(args.applicability_rules, "applicability-rules")
    )
    if case_facts is not None and (
        not isinstance(case_facts, list) or any(not isinstance(row, dict) for row in case_facts)
    ):
        parser.error("--case-facts phải là danh sách object JSON")
    if decisions is not None and not isinstance(decisions, dict):
        parser.error("--applicability-decisions phải là object JSON")
    if rules is not None and not isinstance(rules, dict):
        parser.error("--applicability-rules phải là object JSON")
    if graph_config is not None and not isinstance(graph_config, dict):
        parser.error("--graph-config phải là object JSON")
    if document_aliases is not None and (
        not isinstance(document_aliases, dict)
        or any(
            not isinstance(number, str)
            or not isinstance(titles, list)
            or any(not isinstance(title, str) for title in titles)
            for number, titles in document_aliases.items()
        )
    ):
        parser.error("--document-aliases phải là object số hiệu: danh sách tiêu đề")
    if args.context_token_budget <= 0:
        parser.error("--context-token-budget phải là số nguyên dương")
    if args.mode == "full" and (args.graph_dir is None or graph_config is None):
        parser.error("full mode cần --graph-dir và --graph-config")
    legal_interval = (
        {"start": args.legal_interval[0], "end": args.legal_interval[1]}
        if args.legal_interval
        else None
    )
    try:
        result = C1Pipeline(
            args.index_dir,
            device=args.device,
            reranker_max_length=args.reranker_max_length,
            reranker_batch_size=args.reranker_batch_size,
            graph_dir=args.graph_dir,
            graph_config=graph_config,
            graph_config_path=args.graph_config,
            context_token_budget=args.context_token_budget if args.mode == "full" else None,
        ).retrieve(
            args.question,
            mode=args.mode,
            legal_as_of=args.legal_as_of,
            legal_interval=legal_interval,
            case_facts=case_facts,
            applicability_decisions=decisions,
            applicability_rules=rules,
            document_aliases=document_aliases,
        )
    except (
        C1PipelineError,
        QueryCompilationError,
        QueryEligibilityError,
        ExactReferenceError,
        BM25RetrievalError,
        DenseRetrievalError,
        B0RerankerError,
        ImportError,
        OSError,
        RuntimeError,
    ) as error:
        parser.error(str(error))
    print(json.dumps(result, ensure_ascii=False, sort_keys=True, allow_nan=False))


if __name__ == "__main__":
    main()
