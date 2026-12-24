"""Chạy retrieval B0 từ query đến evidence context có giới hạn token."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
from collections import defaultdict
from itertools import pairwise
from pathlib import Path

from labor_law_rag.indexing import b0_dense
from labor_law_rag.indexing.metadata import (
    MetadataIndexError,
    _load_units,
    _load_verified_run,
    _parse_header,
    _read_json,
    _sha256,
    _validate_namespace,
)
from labor_law_rag.retrieval._ranking import rank_fusion_candidates
from labor_law_rag.retrieval.b0 import resolve_b0_units_path
from labor_law_rag.retrieval.bm25 import BM25RetrievalError, BM25Retriever
from labor_law_rag.retrieval.dense import DenseRetrievalError, DenseRetriever
from labor_law_rag.retrieval.exact_reference import (
    ExactReferenceError,
    _load_exact_reference_index,
    retrieve_exact_reference_seeds,
)
from labor_law_rag.retrieval.query_compiler import QueryCompilationError, compile_query
from labor_law_rag.retrieval.reranker import B0Reranker, B0RerankerError, select_b0_context

_SNAPSHOT = "2026-09-04"
_CONTEXT_TOKENIZER = "Qwen/Qwen3-8B-AWQ"
_CONTEXT_TOKENIZER_REVISION = "4da05a8edb55c6046cce958586c33b61da07bb79"
_RERANKER_NAME = "BAAI/bge-reranker-v2-m3"
_RERANKER_REVISION = "953dc6f6f85a1b2dbfca4c34a2796e7dde08d41e"
_ARTICLE_LABEL = "ARTICLE:"


class B0PipelineError(ValueError):
    """Lỗi input hoặc lineage khi khởi tạo/chạy B0."""


def _sha256_bytes(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def _input(manifest: dict, name: str, label: str) -> dict:
    inputs = manifest.get("inputs")
    if not isinstance(inputs, dict):
        raise B0PipelineError(f"{label} thiếu bảng inputs")
    value = inputs.get(name)
    if not isinstance(value, dict) or not isinstance(value.get("sha256"), str):
        raise B0PipelineError(f"{label} thiếu hash input {name}")
    return value


def _validate_index_lineage(
    index_dir: Path,
    metadata_manifest: dict,
    metadata_rows: list[dict],
    declared_units_path: Path,
    units_path: Path,
    units_sha256: str,
    run: dict,
) -> dict:
    """Đối chiếu manifests của ba kênh với cùng B0 corpus và snapshot."""
    metadata_dir = index_dir / "metadata"
    sparse_dir = index_dir / "sparse"
    dense_dir = index_dir / "dense"
    sparse_manifest = _read_json(sparse_dir / "sparse_manifest.json", "sparse manifest")
    dense_manifest = _read_json(dense_dir / "dense_manifest.json", "dense manifest")
    dense_model = dense_manifest.get("model") or {}
    if (
        dense_model.get("name") != b0_dense._MODEL_NAME
        or dense_model.get("revision") != b0_dense._MODEL_REVISION
    ):
        raise B0PipelineError("dense model revision khác cấu hình B0 đã khóa")
    run_path = units_path.parent / "run.json"
    coverage_path = units_path.parent / "coverage_report.json"
    run_sha256 = _sha256(run_path)
    coverage_sha256 = _sha256(coverage_path)
    catalog_sha256 = run.get("catalog_sha256")
    snapshot_cutoff = run.get("snapshot_cutoff")

    for label, manifest, index_type in (
        ("metadata", metadata_manifest, "METADATA_EXACT"),
        ("sparse", sparse_manifest, "SPARSE_BM25"),
        ("dense", dense_manifest, "DENSE_BGE_M3"),
    ):
        if (
            manifest.get("schema_version") != 1
            or manifest.get("status") != "SUCCEEDED"
            or manifest.get("index_type") != index_type
            or manifest.get("namespace") != "expand"
            or manifest.get("snapshot_cutoff") != snapshot_cutoff
        ):
            raise B0PipelineError(f"{label} index khác schema, trạng thái, namespace hoặc snapshot")
        index_inputs = _input(manifest, "logical_retrieval_units.jsonl", label)
        if index_inputs.get("sha256") != units_sha256:
            raise B0PipelineError(f"{label} index khác hash B0 logical units")

    if metadata_manifest.get("catalog_sha256") != catalog_sha256:
        raise B0PipelineError("metadata index khác catalog_sha256 của B0 run")
    metadata_units = _input(metadata_manifest, "logical_retrieval_units.jsonl", "metadata")
    if Path(str(metadata_units.get("path"))).resolve() != declared_units_path.resolve():
        raise B0PipelineError("metadata index không trỏ tới đúng B0 logical units theo manifest")
    metadata_run = _input(metadata_manifest, "run.json", "metadata")
    if (
        Path(str(metadata_run.get("path"))).resolve()
        != (declared_units_path.parent / "run.json").resolve()
        or metadata_run.get("sha256") != run_sha256
        or metadata_manifest.get("source_run_id") != run.get("logical_units_run_id")
    ):
        raise B0PipelineError("metadata index không cùng B0 run.json")

    sparse_inputs = _input(sparse_manifest, "logical_retrieval_units.jsonl", "sparse")
    sparse_metadata = _input(sparse_manifest, "metadata_index_manifest.json", "sparse")
    if (
        Path(str(sparse_inputs.get("path"))).resolve() != declared_units_path.resolve()
        or Path(str(sparse_metadata.get("path"))).resolve()
        != (metadata_dir / "index_manifest.json").resolve()
        or sparse_metadata.get("sha256") != _sha256(metadata_dir / "index_manifest.json")
        or sparse_manifest.get("catalog_sha256") != catalog_sha256
    ):
        raise B0PipelineError("sparse index không cùng metadata/B0 lineage")

    dense_inputs = _input(dense_manifest, "logical_retrieval_units.jsonl", "dense")
    if dense_inputs.get("sha256") != units_sha256:
        raise B0PipelineError("dense index không cùng B0 logical units")
    # Dense B0 được build trên Kaggle; path thay đổi khi tải index về, hash là lineage ổn định.
    dense_run = _input(dense_manifest, "run.json", "dense")
    dense_coverage = _input(dense_manifest, "coverage_report.json", "dense")
    if dense_run.get("sha256") != run_sha256 or dense_coverage.get("sha256") != coverage_sha256:
        raise B0PipelineError("dense index không cùng run hoặc coverage report B0")
    dense_counts = dense_manifest.get("counts")
    sparse_counts = sparse_manifest.get("counts")
    if not isinstance(dense_counts, dict) or dense_counts.get("windows") != len(metadata_rows):
        raise B0PipelineError("dense index window count không khớp metadata")
    if not isinstance(sparse_counts, dict) or sparse_counts.get("documents") != len(metadata_rows):
        raise B0PipelineError("sparse index document count không khớp metadata")

    catalog_input = _input(metadata_manifest, "catalog.json", "metadata")
    catalog_path = Path(str(catalog_input.get("path")))
    if catalog_input.get("sha256") != catalog_sha256 or (
        catalog_path.is_file() and _sha256(catalog_path) != catalog_sha256
    ):
        raise B0PipelineError("metadata index khác catalog snapshot")

    return {
        "snapshot_cutoff": snapshot_cutoff,
        "catalog_sha256": catalog_sha256,
        "logical_retrieval_units_sha256": units_sha256,
        "run_json_sha256": run_sha256,
        "coverage_report_sha256": coverage_sha256,
        "declared_corpus_path": declared_units_path.resolve().as_posix(),
        "resolved_corpus_path": units_path.resolve().as_posix(),
        "metadata_index_manifest_sha256": _sha256(metadata_dir / "index_manifest.json"),
        "sparse_manifest_sha256": _sha256(sparse_dir / "sparse_manifest.json"),
        "dense_manifest_sha256": _sha256(dense_dir / "dense_manifest.json"),
        "metadata_outputs": metadata_manifest.get("output_sha256", {}),
        "sparse_outputs": sparse_manifest.get("output_sha256", {}),
        "dense_outputs": dense_manifest.get("output_sha256", {}),
        "dense_model": dense_manifest.get("model", {}),
        "dense_declared_inputs": {
            name: value.get("sha256")
            for name, value in (dense_manifest.get("inputs") or {}).items()
            if isinstance(value, dict)
        },
    }


def _validate_b0_units(
    metadata_rows: list[dict], units: list[dict], snapshot_cutoff: str, run: dict
) -> tuple[dict[str, dict], dict[str, list[str]]]:
    """Kiểm tra row mapping, header phẳng và phủ toàn bộ cửa sổ Điều-version."""
    units_by_id = {row["unit_id"]: row for row in units}
    if len(units_by_id) != len(units) or set(units_by_id) != {
        row["unit_id"] for row in metadata_rows
    }:
        raise B0PipelineError("metadata row mapping thiếu hoặc trùng B0 unit_id")
    counts = run.get("counts")
    if not isinstance(counts, dict):
        raise B0PipelineError("B0 run thiếu counts")
    if (
        type(counts.get("blocker_count")) is not int
        or counts["blocker_count"] != 0
        or counts.get("retrieval_windows") != len(units)
        or counts.get("article_versions") != len({row["source_entity_id"] for row in metadata_rows})
    ):
        raise B0PipelineError("B0 run counts không khớp metadata windows/Điều-version")

    by_source: dict[str, list[dict]] = defaultdict(list)
    aliases: dict[str, set[str]] = defaultdict(set)
    document_by_source: dict[str, tuple[object, str, str]] = {}
    for metadata in metadata_rows:
        unit = units_by_id[metadata["unit_id"]]
        source_id = metadata["source_entity_id"]
        document = metadata.get("document")
        structure = metadata.get("structure")
        path = structure.get("path") if isinstance(structure, dict) else None
        if (
            metadata.get("snapshot_cutoff") != snapshot_cutoff
            or metadata.get("source_entity_type") != "PROVISION_VERSION"
            or metadata.get("unit_type") != "PROVISION_VERSION"
            or metadata.get("verification_status") != "B0_SOURCE_BOUND_CONTENT"
            or metadata.get("normative_retrieval_eligible") is not False
            or not isinstance(document, dict)
            or (
                document.get("number") is not None
                and (not isinstance(document.get("number"), str) or not document["number"].strip())
            )
            or not isinstance(document.get("title"), str)
            or not document["title"].strip()
            or not isinstance(path, list)
            or len(path) != 1
            or not isinstance(path[0], str)
            or not path[0].startswith(_ARTICLE_LABEL)
            or not path[0][len(_ARTICLE_LABEL) :]
            or metadata.get("source_entity_id") != unit.get("source_entity_id")
            or unit.get("source_entity_type") != "PROVISION_VERSION"
            or unit.get("unit_type") != "PROVISION_VERSION"
            or unit.get("version_id") != source_id
            or unit.get("verification_status") != "B0_SOURCE_BOUND_CONTENT"
            or unit.get("normative_retrieval_eligible") is not False
            or unit.get("snapshot_cutoff") != snapshot_cutoff
            or metadata.get("content_hash") != unit.get("content_hash")
        ):
            raise B0PipelineError(f"unit {metadata['unit_id']} không thuộc corpus B0 cấp ARTICLE")

        window_index = unit.get("window_index")
        word_start, word_end, total_words = (
            unit.get("word_start"),
            unit.get("word_end"),
            unit.get("total_words"),
        )
        if (
            type(window_index) is not int
            or window_index < 0
            or type(word_start) is not int
            or type(word_end) is not int
            or type(total_words) is not int
            or word_start < 0
            or word_end <= word_start
            or total_words < word_end
            or len(unit["text_raw"].split()) != word_end - word_start
        ):
            raise B0PipelineError(f"unit {metadata['unit_id']} thiếu tọa độ cửa sổ B0 hợp lệ")

        document_number = document["number"]
        title = document["title"]
        header = unit.get("context_header")
        if not isinstance(header, str):
            raise B0PipelineError(f"unit {metadata['unit_id']} thiếu B0 context_header")
        header_lines = header.split("\n")
        parsed_document, parsed_references, parsed_structure = _parse_header(header)
        expected_text = f"{header}\n[TEXT] {unit['text_raw']}"
        if (
            len(header_lines) != 2
            or not header_lines[0].startswith("[DOCUMENT] ")
            or not header_lines[0][len("[DOCUMENT] ") :].strip()
            or header_lines[1] != f"[STRUCTURE] {path[0]}"
            or parsed_document != document
            or parsed_references != metadata.get("document_references")
            or parsed_references
            or parsed_structure != structure
            or unit.get("retrieval_text") != expected_text
        ):
            raise B0PipelineError(f"unit {metadata['unit_id']} có header/text ngoài whitelist B0")
        if _sha256_bytes(expected_text.encode("utf-8")) != unit["content_hash"]:
            raise B0PipelineError(f"unit {metadata['unit_id']} content_hash không khớp B0 text")

        by_source[source_id].append(unit)
        identity = (document_number, title, path[0])
        if source_id in document_by_source and document_by_source[source_id] != identity:
            raise B0PipelineError(f"B0 windows của {source_id} khác document/ARTICLE metadata")
        document_by_source[source_id] = identity
        if document_number is not None:
            aliases[document_number].add(title)

    for source_id, windows in by_source.items():
        windows.sort(key=lambda row: row["window_index"])
        first, last = windows[0], windows[-1]
        if (
            [row["window_index"] for row in windows] != list(range(len(windows)))
            or first["word_start"] != 0
            or last["word_end"] != last["total_words"]
            or any(row["total_words"] != first["total_words"] for row in windows)
            or any(
                current["word_start"] > previous["word_end"]
                or current["word_end"] <= previous["word_end"]
                for previous, current in pairwise(windows)
            )
        ):
            raise B0PipelineError(
                f"B0 windows thiếu, trùng hoặc không phủ hết Điều-version {source_id}"
            )

    return units_by_id, {number: sorted(titles) for number, titles in sorted(aliases.items())}


def _load_context_tokenizer():
    try:
        from transformers import AutoTokenizer
    except ImportError as error:
        raise B0PipelineError("tokenizer context B0 cần transformers") from error
    try:
        return AutoTokenizer.from_pretrained(
            _CONTEXT_TOKENIZER, revision=_CONTEXT_TOKENIZER_REVISION
        )
    except (OSError, RuntimeError, ValueError) as error:
        raise B0PipelineError("không nạp được tokenizer context đã khóa") from error


class B0Pipeline:
    """Nạp B0 một lần và truy vấn exact, BM25, dense, RRF, reranker, context."""

    def __init__(
        self,
        index_dir: str | Path,
        *,
        context_token_budget: int,
        context_tokenizer=None,
        device: str | None = None,
        reranker_max_length: int = 1024,
        reranker_batch_size: int = 4,
        candidate_budget: int = 100,
    ):
        if type(context_token_budget) is not int or context_token_budget <= 0:
            raise B0PipelineError("context_token_budget phải là số nguyên dương")
        if type(candidate_budget) is not int or not 1 <= candidate_budget <= 300:
            raise B0PipelineError("candidate_budget phải nằm trong khoảng 1..300 hit của ba kênh")
        if type(reranker_max_length) is not int or reranker_max_length <= 0:
            raise B0PipelineError("reranker_max_length phải là số nguyên dương")
        if type(reranker_batch_size) is not int or reranker_batch_size <= 0:
            raise B0PipelineError("reranker_batch_size phải là số nguyên dương")
        if device is not None and (not isinstance(device, str) or not device.strip()):
            raise B0PipelineError("device phải là chuỗi không rỗng hoặc None")

        self.index_dir = Path(index_dir)
        self.metadata_dir = self.index_dir / "metadata"
        self.context_token_budget = context_token_budget
        self.candidate_budget = candidate_budget
        try:
            _validate_namespace(
                (
                    (self.index_dir, "B0 index"),
                    (self.metadata_dir, "metadata"),
                ),
                "expand",
            )
            metadata_rows, _ = _load_exact_reference_index(self.metadata_dir, "expand")
            metadata_manifest = _read_json(
                self.metadata_dir / "index_manifest.json", "metadata index manifest"
            )
            units_input = _input(metadata_manifest, "logical_retrieval_units.jsonl", "metadata")
            declared_units_path = Path(str(units_input.get("path")))
            try:
                units_path = resolve_b0_units_path(self.metadata_dir, metadata_manifest)
            except (FileNotFoundError, ValueError) as error:
                raise B0PipelineError(str(error)) from error
            run, snapshot_cutoff, units_sha256 = _load_verified_run(units_path)
            units, actual_units_sha256 = _load_units(units_path, snapshot_cutoff)
            if units_sha256 != actual_units_sha256 or units_input.get("sha256") != units_sha256:
                raise B0PipelineError("metadata index khác checksum B0 logical units")
            coverage_path = units_path.parent / "coverage_report.json"
            coverage = _read_json(coverage_path, "B0 coverage report")
            expected_coverage_sha = (run.get("output_sha256") or {}).get("coverage_report.json")
            coverage_counts = coverage.get("counts")
            if (
                expected_coverage_sha != _sha256(coverage_path)
                or coverage.get("status") != "SUCCEEDED"
                or coverage.get("snapshot_cutoff") != snapshot_cutoff
                or not isinstance(coverage_counts, dict)
                or type(coverage_counts.get("blocker_count")) is not int
                or coverage_counts["blocker_count"] != 0
            ):
                raise B0PipelineError("B0 coverage report không khớp run hoặc còn blocker")
            if snapshot_cutoff != _SNAPSHOT:
                raise B0PipelineError(f"B0 chỉ hỗ trợ snapshot {_SNAPSHOT}")
            self.units_by_id, self.document_aliases = _validate_b0_units(
                metadata_rows, units, snapshot_cutoff, run
            )
            self.index_input_hashes = _validate_index_lineage(
                self.index_dir,
                metadata_manifest,
                metadata_rows,
                declared_units_path,
                units_path,
                units_sha256,
                run,
            )
        except (MetadataIndexError, ExactReferenceError, OSError, TypeError, KeyError) as error:
            raise B0PipelineError(str(error)) from error

        self.snapshot_cutoff = snapshot_cutoff
        self.metadata_rows = metadata_rows
        self.metadata_manifest = metadata_manifest
        self.exact_index_dir = self.metadata_dir
        try:
            self.bm25 = BM25Retriever(self.index_dir / "sparse", self.metadata_dir)
            self.dense = DenseRetriever(self.index_dir / "dense", self.metadata_dir)
        except (
            BM25RetrievalError,
            DenseRetrievalError,
            ImportError,
            OSError,
            RuntimeError,
        ) as error:
            raise B0PipelineError(str(error)) from error
        try:
            self.reranker = B0Reranker(
                device=device,
                max_length=reranker_max_length,
                batch_size=reranker_batch_size,
            )
        except (B0RerankerError, ImportError, OSError, RuntimeError) as error:
            raise B0PipelineError(str(error)) from error
        self.context_tokenizer = (
            context_tokenizer if context_tokenizer is not None else _load_context_tokenizer()
        )
        self.context_tokenizer_info = (
            {
                "name": _CONTEXT_TOKENIZER,
                "revision": _CONTEXT_TOKENIZER_REVISION,
            }
            if context_tokenizer is None
            else {"name": type(context_tokenizer).__name__, "revision": "caller_supplied"}
        )
        model_info = getattr(self.reranker, "model_info", None)
        if (
            not isinstance(model_info, dict)
            or model_info.get("name") != _RERANKER_NAME
            or model_info.get("revision") != _RERANKER_REVISION
            or model_info.get("max_length") != reranker_max_length
            or model_info.get("batch_size") != reranker_batch_size
            or "device" not in model_info
        ):
            raise B0PipelineError("reranker không khớp model pin hoặc tham số truy vấn")

    def _no_eligible_result(self, query_plan: dict) -> dict:
        """Bộ lọc loại hết Điều-version: giữ lý do thay vì giả thành lỗi chạy."""
        return {
            "system": "B0",
            "snapshot_cutoff": self.snapshot_cutoff,
            "status": "INSUFFICIENT_EVIDENCE",
            "reason_code": "NO_ELIGIBLE_CANDIDATES",
            "query_plan": query_plan,
            "channels": {"exact_reference": [], "dense": [], "bm25": []},
            "fused_candidates": [],
            "reranked_candidates": [],
            "reranked_window_count": 0,
            "context": select_b0_context(
                [],
                self.context_tokenizer,
                token_budget=self.context_token_budget,
                priority_source_ids=[],
            ),
            "index_input_hashes": self.index_input_hashes,
        }

    def retrieve(
        self,
        question: str,
        *,
        legal_as_of: str | None = None,
        legal_interval: dict | None = None,
        case_facts: list[dict] | None = None,
        eligible_source_entity_ids: set[str] | None = None,
    ) -> dict:
        if not isinstance(question, str) or not question.strip():
            raise B0PipelineError("question phải là chuỗi không rỗng")
        from labor_law_rag.retrieval.query_compiler import emit_progress

        emit_progress(
            {
                "stage": "RETRIEVAL",
                "substage": "QUERY_ANALYSIS",
                "detail": "Đang phân tích câu hỏi và xác định yêu cầu tra cứu…",
            }
        )
        query_plan = compile_query(
            question,
            legal_as_of=legal_as_of,
            legal_interval=legal_interval,
            case_facts=case_facts,
            document_aliases=self.document_aliases,
        )

        mask = {}
        if eligible_source_entity_ids is not None:
            known = {row["source_entity_id"] for row in self.metadata_rows}
            if not eligible_source_entity_ids <= known:
                raise B0PipelineError("eligible_source_entity_ids không có trong index B0")
            mask = {
                "eligible_row_ids": {
                    row["row_id"]
                    for row in self.metadata_rows
                    if row["source_entity_id"] in eligible_source_entity_ids
                }
            }
            if not mask["eligible_row_ids"]:
                return self._no_eligible_result(query_plan)
        emit_progress(
            {
                "stage": "RETRIEVAL",
                "substage": "SEARCH",
                "detail": "Đang tìm kiếm điều khoản phù hợp trên kho văn bản…",
            }
        )
        exact_hits = retrieve_exact_reference_seeds(
            query_plan, self.exact_index_dir, namespace="expand", limit=100, **mask
        )
        dense_hits = self.dense.retrieve(question, limit=100, **mask)
        bm25_hits = self.bm25.retrieve(question, limit=100, **mask)
        channels = {
            "exact_reference": exact_hits,
            "dense": dense_hits,
            "bm25": bm25_hits,
        }
        fused = rank_fusion_candidates(exact_hits, dense_hits, bm25_hits)[: self.candidate_budget]
        fusion_by_source = {row["source_entity_id"]: row for row in fused}
        source_ids = set(fusion_by_source)
        windows = [
            {
                "unit_id": row["unit_id"],
                "source_entity_id": row["source_entity_id"],
                "text": self.units_by_id[row["unit_id"]]["retrieval_text"],
            }
            for row in self.metadata_rows
            if row["source_entity_id"] in source_ids
        ]
        emit_progress(
            {
                "stage": "RETRIEVAL",
                "substage": "RERANKING",
                "detail": "Đang xếp hạng lại các điều khoản sát câu hỏi nhất…",
                "meta": {"window_count": len(windows)},
            }
        )
        reranked = self.reranker.rerank(question, windows, source_budget=self.candidate_budget)
        if len(reranked) != len(windows):
            raise B0PipelineError("reranker không trả score cho mọi B0 window")

        windows_by_source: dict[str, list[dict]] = defaultdict(list)
        expected_by_id = {row["unit_id"]: row for row in windows}
        seen_ids = set()
        for row in reranked:
            if (
                not isinstance(row, dict)
                or row.get("unit_id") not in expected_by_id
                or row["unit_id"] in seen_ids
                or row.get("source_entity_id") != expected_by_id[row["unit_id"]]["source_entity_id"]
                or row.get("text") != expected_by_id[row["unit_id"]]["text"]
            ):
                raise B0PipelineError("reranker trả window sai row mapping B0")
            score = row.get("reranker_score")
            if score is None or isinstance(score, (bool, str, bytes)):
                raise B0PipelineError("reranker_score phải là số hữu hạn")
            try:
                score = float(score)
            except (TypeError, ValueError, OverflowError) as error:
                raise B0PipelineError("reranker_score phải là số hữu hạn") from error
            if not math.isfinite(score):
                raise B0PipelineError("reranker_score phải là số hữu hạn")
            row["reranker_score"] = score
            seen_ids.add(row["unit_id"])
            windows_by_source[row["source_entity_id"]].append(row)
        if seen_ids != set(expected_by_id):
            raise B0PipelineError("reranker thiếu hoặc thêm B0 window")

        candidates = []
        for source_id, source_windows in windows_by_source.items():
            winner = min(
                source_windows,
                key=lambda row: (-float(row["reranker_score"]), row["unit_id"]),
            )
            fusion = fusion_by_source[source_id]
            candidates.append(
                {
                    "source_entity_id": source_id,
                    "fusion_rank": fusion["rank"],
                    "fusion_score": fusion["score"],
                    "reranker_score": float(winner["reranker_score"]),
                    "best_window_unit_id": winner["unit_id"],
                    "channel_hits": fusion["channel_hits"],
                }
            )
        candidates.sort(
            key=lambda row: (
                -row["reranker_score"],
                row["source_entity_id"],
                row["best_window_unit_id"],
            )
        )
        candidates = [dict(rank=index, **row) for index, row in enumerate(candidates, start=1)]

        ranked_for_context = [
            {
                "unit_id": row["unit_id"],
                "source_entity_id": row["source_entity_id"],
                "text": row["text"],
                "reranker_score": float(row["reranker_score"]),
                "word_start": self.units_by_id[row["unit_id"]]["word_start"],
                "word_end": self.units_by_id[row["unit_id"]]["word_end"],
                "total_words": self.units_by_id[row["unit_id"]]["total_words"],
            }
            for row in reranked
        ]
        # Chỉ bảo vệ dense khi reranker cũng thấy liên quan; nguồn yếu vẫn theo thứ hạng thường.
        priority_hits = list(exact_hits if query_plan["explicit_provision_refs"] else [])
        scores_by_source = {row["source_entity_id"]: row["reranker_score"] for row in candidates}
        if dense_hits and scores_by_source.get(dense_hits[0]["source_entity_id"], -math.inf) > 0:
            priority_hits.extend(dense_hits[:1])
        priority_source_ids = list(
            dict.fromkeys(
                row["source_entity_id"]
                for row in priority_hits
                if row["source_entity_id"] in source_ids
            )
        )
        context_selection = select_b0_context(
            ranked_for_context,
            self.context_tokenizer,
            token_budget=self.context_token_budget,
            priority_source_ids=priority_source_ids,
            source_budget=self.candidate_budget,
        )
        return {
            "system": "B0",
            "snapshot_cutoff": self.snapshot_cutoff,
            "status": "RETRIEVAL_COMPLETE",
            "query_plan": query_plan,
            "channels": channels,
            "fused_candidates": fused,
            "reranked_candidates": candidates,
            "reranked_window_count": len(reranked),
            "candidate_budget": self.candidate_budget,
            "context": context_selection,
            "models": {
                "dense": {
                    "name": "BAAI/bge-m3",
                    "revision": self.index_input_hashes["dense_model"].get("revision"),
                },
                "reranker": dict(self.reranker.model_info),
                "context_tokenizer": dict(self.context_tokenizer_info),
                "context_token_budget": self.context_token_budget,
            },
            "index_input_hashes": self.index_input_hashes,
        }


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("question")
    parser.add_argument("--index-dir", required=True)
    parser.add_argument("--context-token-budget", type=int, required=True)
    parser.add_argument("--device")
    parser.add_argument("--reranker-max-length", type=int, default=1024)
    parser.add_argument("--reranker-batch-size", type=int, default=4)
    parser.add_argument("--legal-as-of")
    parser.add_argument("--legal-interval", nargs=2, metavar=("START", "END"))
    parser.add_argument("--case-facts", type=Path)
    args = parser.parse_args(argv)
    case_facts = None
    if args.case_facts is not None:
        try:
            case_facts = json.loads(args.case_facts.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as error:
            parser.error(f"không đọc được --case-facts JSON: {error}")
        if not isinstance(case_facts, list) or any(not isinstance(row, dict) for row in case_facts):
            parser.error("--case-facts phải là danh sách object JSON")
    legal_interval = (
        {"start": args.legal_interval[0], "end": args.legal_interval[1]}
        if args.legal_interval
        else None
    )
    try:
        result = B0Pipeline(
            args.index_dir,
            context_token_budget=args.context_token_budget,
            device=args.device,
            reranker_max_length=args.reranker_max_length,
            reranker_batch_size=args.reranker_batch_size,
        ).retrieve(
            args.question,
            legal_as_of=args.legal_as_of,
            legal_interval=legal_interval,
            case_facts=case_facts,
        )
    except (
        B0PipelineError,
        QueryCompilationError,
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
