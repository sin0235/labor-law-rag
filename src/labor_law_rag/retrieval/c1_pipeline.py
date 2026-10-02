"""Chạy seed retrieval C1 sau temporal eligibility và dừng ở reranker."""

from __future__ import annotations

import argparse
import json
import math
from collections import defaultdict
from pathlib import Path

from labor_law_rag.indexing.metadata import (
    MetadataIndexError,
    _parse_header,
    _read_json,
    _sha256,
)
from labor_law_rag.indexing.provision import (
    ProvisionIndexError,
    _load_prepared_bundle,
    _validate_dense_artifact,
)
from labor_law_rag.retrieval._ranking import weighted_rrf
from labor_law_rag.retrieval.bm25 import BM25RetrievalError, BM25Retriever
from labor_law_rag.retrieval.dense import DenseRetrievalError, DenseRetriever
from labor_law_rag.retrieval.exact_reference import (
    ExactReferenceError,
    _load_exact_reference_index,
    retrieve_exact_reference_seeds,
)
from labor_law_rag.retrieval.query_compiler import QueryCompilationError, compile_query
from labor_law_rag.retrieval.reranker import B0Reranker, B0RerankerError
from labor_law_rag.temporal.applicability import produce_applicability
from labor_law_rag.temporal.eligibility import QueryEligibilityError, materialize_eligibility

_SNAPSHOT = "2026-09-04"
_DEFAULT_INDEX_DIR = Path("artifacts/indexes/expand/2026-09-04/c1/binary-scope-2026-10-01")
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
        return "NEED_CASE_FACT_CLARIFICATION", "UNSUPPORTED_ISSUE_DECOMPOSITION"

    for item in unresolved:
        if item.get("reason") == "ISSUE_DECOMPOSITION_UNRESOLVED":
            return "NEED_CASE_FACT_CLARIFICATION", "ISSUE_DECOMPOSITION_UNRESOLVED"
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
        reason = next(
            (
                item["reason"]
                for item in unresolved
                if item.get("issue_id") in issue_ids
                and item.get("field") in {"legal_as_of", "legal_interval", "legal_time"}
            ),
            "MISSING_LEGAL_TIME",
        )
        return "NEED_TIME_CLARIFICATION", reason
    return None


class C1Pipeline:
    """Nạp một bundle C1 và xếp hạng provision đã qua applicability filter."""

    def __init__(
        self,
        index_dir: str | Path,
        *,
        device: str | None = None,
        reranker_max_length: int = 1024,
        reranker_batch_size: int = 4,
    ):
        if type(reranker_max_length) is not int or reranker_max_length <= 0:
            raise C1PipelineError("reranker_max_length phải là số nguyên dương")
        if type(reranker_batch_size) is not int or reranker_batch_size <= 0:
            raise C1PipelineError("reranker_batch_size phải là số nguyên dương")
        if device is not None and (not isinstance(device, str) or not device.strip()):
            raise C1PipelineError("device phải là chuỗi không rỗng hoặc None")

        self.index_dir = Path(index_dir)
        self.metadata_dir = self.index_dir / "metadata"
        self.device = device
        self.reranker_max_length = reranker_max_length
        self.reranker_batch_size = reranker_batch_size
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
                units_path, catalog_path, self.index_dir, _DENSE_REVISION
            )
            if bundle.get("status") != "SUCCEEDED":
                raise C1PipelineError("C1 cần bundle SUCCEEDED có đủ ba channel")
            model = bundle.get("model") or {}
            if model != {"name": _DENSE_NAME, "revision": _DENSE_REVISION}:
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
                _DENSE_REVISION,
                verify_output_hashes=True,
            )
            dense_counts = dense_manifest.get("counts") or {}
            bundle_counts = bundle.get("counts") or {}
            if (
                bundle_counts.get("dense_vectors") != dense_counts.get("vectors")
                or bundle_counts.get("windowed_units") != dense_counts.get("windowed_documents")
                or dense_manifest.get("model") != {"name": _DENSE_NAME, "revision": _DENSE_REVISION}
            ):
                raise C1PipelineError("bundle dense count hoặc model khác dense manifest")
            if state.get("snapshot_cutoff") != _SNAPSHOT:
                raise C1PipelineError(f"C1 chỉ hỗ trợ snapshot {_SNAPSHOT}")

            metadata_rows, _ = _load_exact_reference_index(self.metadata_dir, "expand")
            if len(metadata_rows) != len(units):
                raise C1PipelineError("metadata row count khác logical units")
            self.units_by_id = {unit["unit_id"]: unit for unit in units}
            self.metadata_by_row_id = {}
            self.provision_row_by_entity = {}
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
                if unit.get("unit_type") == "PROVISION_VERSION":
                    if unit.get("source_entity_type") != "PROVISION_VERSION":
                        raise C1PipelineError("provision unit có source_entity_type sai")
                    self.provision_row_by_entity[unit["source_entity_id"]] = expected_row_id
                    primary_document = row.get("document")
                    number = (
                        primary_document.get("number")
                        if isinstance(primary_document, dict)
                        else None
                    )
                    title = (
                        primary_document.get("title")
                        if isinstance(primary_document, dict)
                        else None
                    )
                    if number and title:
                        aliases[number].add(title)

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
                "name": _RERANKER_NAME,
                "revision": _RERANKER_REVISION,
                "max_length": self.reranker_max_length,
                "batch_size": self.reranker_batch_size,
                "device": self.device,
            }
        )
        return {
            "dense": {
                "name": _DENSE_NAME,
                "revision": _DENSE_REVISION,
                "encoding": self.dense_manifest.get("encoding"),
            },
            "reranker": reranker,
        }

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
    ) -> dict:
        result = {
            "system": "C1",
            "snapshot_cutoff": self.snapshot_cutoff,
            "normative_snapshot_status": "NOT_CERTIFIED",
            "scope": "SEED_RETRIEVAL",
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
        return result

    def _validate_hits(
        self, channel: str, hits: list[dict], eligible_row_ids: set[int], issue_ids_by_row_id: dict
    ) -> list[dict]:
        if not isinstance(hits, list) or len(hits) > 100:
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
                or row.get("unit_type") != "PROVISION_VERSION"
                or hit.get("unit_id") != row["unit_id"]
                or hit.get("source_entity_id") != row["source_entity_id"]
                or row.get("source_entity_type") != "PROVISION_VERSION"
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

    def _eligible_source(self, source_entity_id: str, issue_ids_by_row_id: dict) -> dict:
        row_id = self.provision_row_by_entity.get(source_entity_id)
        if row_id is None:
            raise C1PipelineError("fused candidate không trỏ tới provision version")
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
                "source_entity_type": "PROVISION_VERSION",
                "source_entity_id": source_entity_id,
                "unit_id": unit["unit_id"],
                "content_hash": unit["content_hash"],
                "provenance": unit["provenance"],
            },
        }

    def retrieve(
        self,
        question: str,
        *,
        legal_as_of: str | None = None,
        legal_interval: dict | None = None,
        case_facts: list[dict] | None = None,
        applicability_decisions: dict | None = None,
        applicability_rules: dict | None = None,
    ) -> dict:
        if not isinstance(question, str) or not question.strip():
            raise C1PipelineError("question phải là chuỗi không rỗng")
        if applicability_decisions is not None and applicability_rules is not None:
            raise C1PipelineError(
                "applicability_decisions and applicability_rules are mutually exclusive"
            )
        query_plan = compile_query(
            question,
            legal_as_of=legal_as_of,
            legal_interval=legal_interval,
            case_facts=case_facts,
            document_aliases=self.document_aliases,
        )
        if not query_plan.get("issues"):
            clarification = _query_clarification(query_plan)
            return self._response(
                query_plan,
                None,
                status=clarification[0],
                reason_code=clarification[1],
                end_stage="QUERY_COMPILER",
                applicability={
                    "source": (
                        "REVIEWED_DECISIONS" if applicability_decisions is not None else "RULES"
                    ),
                    "rules_sha256": None,
                    "evaluations": [],
                },
            )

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
        eligibility = materialize_eligibility(
            query_plan,
            self.units,
            applicability_decisions,
            snapshot_cutoff=self.snapshot_cutoff,
            units_sha256=self.index_input_hashes["logical_retrieval_units_sha256"],
        )
        clarification = _query_clarification(query_plan)
        if clarification is not None:
            return self._response(
                query_plan,
                eligibility,
                status=clarification[0],
                reason_code=clarification[1],
                end_stage="QUERY_COMPILER",
                applicability=applicability,
            )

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
            return self._response(
                query_plan,
                eligibility,
                status="INSUFFICIENT_EVIDENCE",
                reason_code=reason,
                end_stage="ELIGIBILITY",
                applicability=applicability,
            )

        try:
            exact_hits = retrieve_exact_reference_seeds(
                query_plan,
                self.metadata_dir,
                namespace="expand",
                eligible_row_ids=set(eligible_row_ids),
                limit=100,
            )
            bm25_hits = self.bm25.retrieve(
                question, eligible_row_ids=set(eligible_row_ids), limit=100
            )
            if self.dense is None:
                self.dense = DenseRetriever(self.index_dir / "dense", self.metadata_dir)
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
        try:
            fused = weighted_rrf(
                channels["exact_reference"],
                channels["dense"],
                channels["bm25"],
                limit=100,
            )
        except (TypeError, ValueError) as error:
            raise C1PipelineError(str(error)) from error
        fused_by_source = {}
        for candidate in fused:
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
            fused_by_source[source_id] = candidate

        if not fused:
            return self._response(
                query_plan,
                eligibility,
                status="INSUFFICIENT_EVIDENCE",
                reason_code="NO_RETRIEVAL_CANDIDATES",
                end_stage="CHANNELS",
                applicability=applicability,
                channels=channels,
            )

        windows = [
            {
                "unit_id": candidate["unit_id"],
                "source_entity_id": source_id,
                "text": self.units_by_id[candidate["unit_id"]]["retrieval_text"],
            }
            for source_id, candidate in fused_by_source.items()
        ]
        if len({row["source_entity_id"] for row in windows}) > 100:
            raise C1PipelineError("RRF vượt giới hạn 100 source_entity_id")
        if self.reranker is None:
            try:
                self.reranker = B0Reranker(
                    device=self.device,
                    max_length=self.reranker_max_length,
                    batch_size=self.reranker_batch_size,
                )
            except (B0RerankerError, ImportError, OSError, RuntimeError) as error:
                raise C1PipelineError(str(error)) from error
        model_info = getattr(self.reranker, "model_info", None)
        if (
            not isinstance(model_info, dict)
            or model_info.get("name") != _RERANKER_NAME
            or model_info.get("revision") != _RERANKER_REVISION
            or model_info.get("max_length") != self.reranker_max_length
            or model_info.get("batch_size") != self.reranker_batch_size
            or "device" not in model_info
        ):
            raise C1PipelineError("reranker không khớp model pin hoặc tham số truy vấn")
        reranked = self.reranker.rerank(question, [dict(row) for row in windows])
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
            fused_candidate = fused_by_source[row["source_entity_id"]]
            ranked.append(
                {
                    "source_entity_id": row["source_entity_id"],
                    "row_id": fused_candidate["row_id"],
                    "unit_id": row["unit_id"],
                    "unit_type": "PROVISION_VERSION",
                    "retrieval_text": row["text"],
                    "fusion_rank": fused_candidate["rank"],
                    "fusion_score": fused_candidate["score"],
                    "reranker_score": score,
                    "eligible_issue_ids": fused_candidate["eligible_issue_ids"],
                    "source_provenance": fused_candidate["source_provenance"],
                    "channel_hits": fused_candidate["channel_hits"],
                }
            )
        if seen_ids != set(expected_by_id):
            raise C1PipelineError("reranker thiếu hoặc thêm C1 logical unit")
        ranked.sort(
            key=lambda row: (
                -row["reranker_score"],
                row["source_entity_id"],
                row["unit_id"],
            )
        )
        ranked = [dict(rank=index, **row) for index, row in enumerate(ranked, start=1)]
        return self._response(
            query_plan,
            eligibility,
            status="RETRIEVAL_COMPLETE",
            end_stage="RERANKER",
            applicability=applicability,
            channels=channels,
            fused_candidates=fused,
            reranked_candidates=ranked,
        )


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("question")
    parser.add_argument("--index-dir", default=str(_DEFAULT_INDEX_DIR))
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
        ).retrieve(
            args.question,
            legal_as_of=args.legal_as_of,
            legal_interval=legal_interval,
            case_facts=case_facts,
            applicability_decisions=decisions,
            applicability_rules=rules,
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
