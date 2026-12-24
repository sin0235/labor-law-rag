"""Truy vấn dense từ embedding index đã dựng (encoder theo dense manifest)."""

from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path
from typing import Any

import numpy as np

from labor_law_rag.indexing import b0_dense
from labor_law_rag.indexing.dense import _load_model as _load_encoder
from labor_law_rag.indexing.dense import dense_index_type
from labor_law_rag.indexing.metadata import (
    MetadataIndexError,
    _load_index_metadata,
    _load_verified_run,
    _read_json,
    _sha256,
)
from labor_law_rag.retrieval._ranking import eligible_rows, rank_channel_hits, validate_limit
from labor_law_rag.retrieval.b0 import resolve_b0_units_path

_REVISION = re.compile(r"^[0-9a-f]{40}$")


@lru_cache(maxsize=1)
def _load_model(revision: str, model_name: str):
    """Dùng chung encoder cùng revision cho các index, giữ riêng vector và metadata."""
    return _load_encoder(revision, model_name)


class DenseRetrievalError(ValueError):
    """Lỗi truy vấn hoặc artifact dense không hợp lệ."""


class DenseRetriever:
    """Nạp một dense index và tái sử dụng model cho nhiều câu hỏi."""

    def __init__(
        self,
        index_dir: str | Path,
        metadata_dir: str | Path,
        *,
        namespace: str = "expand",
    ):
        index_dir = Path(index_dir)
        metadata_dir = Path(metadata_dir)
        try:
            manifest = _read_json(index_dir / "dense_manifest.json", "dense index manifest")
        except MetadataIndexError as error:
            raise DenseRetrievalError(str(error)) from error
        if (
            namespace != "expand"
            or manifest.get("schema_version") != 1
            or manifest.get("status") != "SUCCEEDED"
            or manifest.get("index_type") not in {"DENSE_BGE_M3", "DENSE_SENTENCE_TRANSFORMER"}
            or manifest.get("namespace") != namespace
        ):
            raise DenseRetrievalError("dense index manifest chưa hợp lệ")

        outputs = manifest.get("output_sha256")
        if not isinstance(outputs, dict) or not outputs:
            raise DenseRetrievalError("dense index manifest thiếu output checksums")
        mapping_name = (
            "row_id_to_unit_id.jsonl"
            if (index_dir / "row_id_to_unit_id.jsonl").is_file()
            else "row_id_to_unit_id.json"
        )
        if not {"embeddings.npy", mapping_name}.issubset(outputs):
            raise DenseRetrievalError("dense index thiếu checksum embedding hoặc row mapping")
        for name, expected in outputs.items():
            relative_path = Path(name)
            path = index_dir / relative_path
            if relative_path.is_absolute() or ".." in relative_path.parts:
                raise DenseRetrievalError("dense index manifest có đường dẫn output không hợp lệ")
            if not path.is_file() or _sha256(path) != expected:
                raise DenseRetrievalError(f"checksum {name} không khớp dense index manifest")

        inputs = manifest.get("inputs") or {}
        if not isinstance(inputs, dict):
            raise DenseRetrievalError("dense index manifest có inputs sai schema")
        metadata_input = inputs.get("metadata_index_manifest.json")
        units_input = inputs.get("logical_retrieval_units.jsonl")
        if not isinstance(units_input, dict) or not isinstance(units_input.get("sha256"), str):
            raise DenseRetrievalError("dense index manifest thiếu logical units lineage")
        metadata_manifest_path = metadata_dir / "index_manifest.json"
        try:
            metadata_manifest = _read_json(metadata_manifest_path, "metadata index manifest")
        except MetadataIndexError as error:
            raise DenseRetrievalError(str(error)) from error
        metadata_units = (metadata_manifest.get("inputs") or {}).get(
            "logical_retrieval_units.jsonl"
        )
        if not isinstance(metadata_units, dict) or metadata_units.get("sha256") != units_input.get(
            "sha256"
        ):
            raise DenseRetrievalError("dense index khác logical units của metadata")
        units_path = Path(str(metadata_units.get("path")))

        mapping_path = index_dir / "row_id_to_unit_id.json"
        legacy_mapping_path = index_dir / "row_id_to_unit_id.jsonl"
        legacy_mapping = legacy_mapping_path.is_file() and not mapping_path.exists()
        mapping: dict[str, Any] = {}
        mapping_rows: list[dict[str, Any]] = []
        if legacy_mapping:
            bundle_names = set(inputs).difference(
                {
                    "metadata_index_manifest.json",
                    "run.json",
                    "coverage_report.json",
                    Path(str(units_input.get("path"))).name,
                }
            )
            if metadata_input is not None or len(bundle_names) != 1:
                raise DenseRetrievalError("dense index có nhiều schema lineage/mapping")
            bundle_name = next(iter(bundle_names))
            bundle_input = inputs.get(bundle_name)
            if (
                not isinstance(bundle_input, dict)
                or not isinstance(bundle_input.get("path"), str)
                or not isinstance(bundle_input.get("sha256"), str)
                or not re.fullmatch(r"[0-9a-f]{64}", bundle_input["sha256"])
            ):
                raise DenseRetrievalError("dense index thiếu checksum B0 input bundle")
            bundle_path = Path(bundle_input["path"])
            # Khóa input giữ tên lịch sử sau relocation; path và checksum bind bytes hiện hành.
            try:
                corpus_units_path = resolve_b0_units_path(metadata_dir, metadata_manifest)
            except (FileNotFoundError, ValueError) as error:
                raise DenseRetrievalError(str(error)) from error
            for name in ("run.json", "coverage_report.json"):
                input_file = inputs.get(name)
                local_file = corpus_units_path.parent / name
                if (
                    not isinstance(input_file, dict)
                    or not local_file.is_file()
                    or input_file.get("sha256") != _sha256(local_file)
                ):
                    raise DenseRetrievalError(f"dense index khác input B0 {name}")
            bundle = None
            if bundle_path.is_file():
                if _sha256(bundle_path) != bundle_input["sha256"]:
                    raise DenseRetrievalError("dense index khác checksum B0 input bundle")
                try:
                    _, b0_run, _, bundle = b0_dense._load_units(
                        corpus_units_path,
                        corpus_units_path.parent / "run.json",
                        corpus_units_path.parent / "coverage_report.json",
                        bundle_path,
                        namespace,
                    )
                except (b0_dense.DenseIndexError, OSError, json.JSONDecodeError) as error:
                    raise DenseRetrievalError(str(error)) from error
                run_snapshot = b0_run.get("snapshot_cutoff")
                run_units_sha = _sha256(corpus_units_path)
            else:
                try:
                    _, run_snapshot, run_units_sha = _load_verified_run(corpus_units_path)
                    coverage = _read_json(
                        corpus_units_path.parent / "coverage_report.json", "coverage report"
                    )
                except (MetadataIndexError, OSError, json.JSONDecodeError) as error:
                    raise DenseRetrievalError(str(error)) from error
                coverage_counts = coverage.get("counts") or {}
                if (
                    coverage.get("status") != "SUCCEEDED"
                    or coverage_counts.get("blocker_count") != 0
                ):
                    raise DenseRetrievalError("dense index input coverage chưa đạt gate")
            if run_snapshot != manifest.get("snapshot_cutoff") or run_units_sha != units_input.get(
                "sha256"
            ):
                raise DenseRetrievalError("dense index khác snapshot hoặc run B0")
            runtime = manifest.get("runtime") or {}
            if not isinstance(runtime.get("git_sha"), str) or not _REVISION.fullmatch(
                runtime["git_sha"]
            ):
                raise DenseRetrievalError("dense index manifest thiếu Git commit SHA")
            if bundle is not None and bundle.get("expected_git_sha") != runtime["git_sha"]:
                raise DenseRetrievalError("dense index khác Git SHA của B0 input bundle")
            try:
                mapping_rows = [
                    json.loads(line)
                    for line in legacy_mapping_path.read_text(encoding="utf-8").splitlines()
                ]
            except (OSError, json.JSONDecodeError) as error:
                raise DenseRetrievalError("không đọc được dense row mapping JSONL") from error
            if any(
                not isinstance(row, dict)
                or type(row.get("row_id")) is not int
                or row["row_id"] != row_id
                or not isinstance(row.get("unit_id"), str)
                or not row["unit_id"]
                or not isinstance(row.get("source_entity_id"), str)
                or not row["source_entity_id"]
                for row_id, row in enumerate(mapping_rows)
            ):
                raise DenseRetrievalError("dense row mapping JSONL sai schema hoặc thứ tự")
            unit_ids = [row["unit_id"] for row in mapping_rows]
            if len(unit_ids) != len(set(unit_ids)):
                raise DenseRetrievalError("dense row mapping JSONL trùng unit_id")
            expected_unit_ids = sorted(unit_ids)
        elif mapping_path.is_file() and not legacy_mapping_path.exists():
            if (
                not isinstance(metadata_input, dict)
                or Path(str(metadata_input.get("path"))).resolve()
                != metadata_manifest_path.resolve()
                or metadata_input.get("sha256") != _sha256(metadata_manifest_path)
            ):
                raise DenseRetrievalError("dense index khác metadata index manifest")
            try:
                mapping = _read_json(mapping_path, "dense row ID mapping")
            except MetadataIndexError as error:
                raise DenseRetrievalError(str(error)) from error
            if mapping.get("schema_version") != 1 or not isinstance(
                mapping.get("vector_row_ids"), list
            ):
                raise DenseRetrievalError("dense row mapping chưa hợp lệ")
            raw_unit_ids = mapping.get("unit_ids")
            if not isinstance(raw_unit_ids, list):
                raise DenseRetrievalError("dense row mapping chưa hợp lệ")
            expected_unit_ids = raw_unit_ids
        else:
            raise DenseRetrievalError("dense index thiếu hoặc trùng schema row mapping")

        try:
            metadata_manifest, self.metadata = _load_index_metadata(
                units_path,
                metadata_dir,
                namespace,
                expected_unit_ids,
                str(units_input.get("sha256")),
            )
        except (MetadataIndexError, OSError, json.JSONDecodeError, TypeError) as error:
            raise DenseRetrievalError(str(error)) from error
        if (
            (
                not legacy_mapping
                and Path(str(units_input.get("path"))).resolve() != units_path.resolve()
            )
            or units_input.get("sha256")
            != (metadata_manifest.get("inputs") or {})
            .get("logical_retrieval_units.jsonl", {})
            .get("sha256")
            or manifest.get("snapshot_cutoff") != metadata_manifest.get("snapshot_cutoff")
            or (not legacy_mapping and mapping.get("row_ids") != list(range(len(self.metadata))))
            or (legacy_mapping and len(mapping_rows) != len(self.metadata))
            or (
                not legacy_mapping
                and mapping.get("unit_ids") != [row["unit_id"] for row in self.metadata]
            )
        ):
            raise DenseRetrievalError("dense index mapping hoặc lineage không khớp metadata")
        if legacy_mapping:
            rows_by_unit = {row["unit_id"]: row for row in self.metadata}
            if any(
                row["unit_id"] not in rows_by_unit
                or row["source_entity_id"] != rows_by_unit[row["unit_id"]]["source_entity_id"]
                for row in mapping_rows
            ):
                raise DenseRetrievalError("dense row mapping không khớp metadata Điều-version")
            vector_row_ids = [rows_by_unit[row["unit_id"]]["row_id"] for row in mapping_rows]
        else:
            vector_row_ids = mapping["vector_row_ids"]
        if (
            not vector_row_ids
            or any(type(row_id) is not int for row_id in vector_row_ids)
            or any(row_id < 0 or row_id >= len(self.metadata) for row_id in vector_row_ids)
            or set(vector_row_ids) != set(range(len(self.metadata)))
        ):
            raise DenseRetrievalError("dense vector mapping thiếu hoặc có row_id ngoài metadata")

        model_spec = manifest.get("model") or {}
        revision = model_spec.get("revision")
        encoding = manifest.get("encoding")
        if legacy_mapping:
            encoding = {
                "dimension": model_spec.get("embedding_dimension"),
                "max_seq_length": model_spec.get("max_length"),
                "normalize_embeddings": model_spec.get("normalization") == "L2",
            }
        model_name = model_spec.get("name")
        if (
            not isinstance(model_name, str)
            or manifest.get("index_type") != dense_index_type(model_name)
            or (legacy_mapping and model_name != "BAAI/bge-m3")
            or not isinstance(revision, str)
            or not _REVISION.fullmatch(revision)
            or not isinstance(encoding, dict)
            or encoding.get("normalize_embeddings") is not True
        ):
            raise DenseRetrievalError("dense index thiếu model revision hoặc encoding config")
        self.encoding: dict[str, Any] = encoding
        self.vector_row_ids = np.asarray(vector_row_ids, dtype=np.int64)
        try:
            self.embeddings = np.load(
                index_dir / "embeddings.npy", mmap_mode="r", allow_pickle=False
            )
        except (OSError, ValueError) as error:
            raise DenseRetrievalError("không đọc được embeddings.npy") from error
        if (
            self.embeddings.ndim != 2
            or self.embeddings.shape[0] != len(self.vector_row_ids)
            or self.embeddings.shape[1] != self.encoding.get("dimension")
            or self.embeddings.dtype != np.float32
        ):
            raise DenseRetrievalError("embedding matrix không khớp dense manifest")
        self.model_name = model_name
        self.model = _load_model(revision, model_name)
        if self.model.max_seq_length != self.encoding.get("max_seq_length"):
            raise DenseRetrievalError(f"{model_name} max_seq_length khác dense manifest")

    def retrieve(
        self,
        query: str,
        *,
        eligible_row_ids: set[int] | None = None,
        limit: int = 100,
    ) -> list[dict]:
        """Trả dense seed sau mask eligibility và gộp cửa sổ cùng source entity."""
        validate_limit(limit, DenseRetrievalError)
        return rank_channel_hits(
            "dense", self.score_rows(query, eligible_row_ids=eligible_row_ids), self.metadata, limit
        )

    def score_rows(
        self, query: str, *, eligible_row_ids: set[int] | None = None
    ) -> dict[int, float]:
        """Chấm một lần trên mask nguồn để seed và graph dùng cùng thang điểm toàn cục."""
        if not isinstance(query, str):
            raise DenseRetrievalError("query phải là chuỗi")
        allowed = eligible_rows(eligible_row_ids, len(self.metadata), DenseRetrievalError)
        if not allowed or not query.strip():
            return {}
        if (
            len(self.model.tokenizer(query, add_special_tokens=True, truncation=False)["input_ids"])
            > self.encoding["max_seq_length"]
        ):
            raise DenseRetrievalError(f"query vượt quá max_seq_length của {self.model_name}")
        query_vector = np.asarray(
            self.model.encode(
                [query],
                show_progress_bar=False,
                convert_to_numpy=True,
                normalize_embeddings=True,
            ),
            dtype=np.float32,
        )
        if (
            query_vector.shape != (1, self.embeddings.shape[1])
            or not np.isfinite(query_vector).all()
        ):
            raise DenseRetrievalError("encoder trả query embedding sai shape hoặc không hữu hạn")
        norm = np.linalg.norm(query_vector[0])
        if norm == 0:
            raise DenseRetrievalError("encoder trả query embedding vector 0")
        query_vector[0] /= norm

        allowed_vector_mask = np.isin(self.vector_row_ids, np.fromiter(allowed, dtype=np.int64))
        vector_indices = np.flatnonzero(allowed_vector_mask)
        if not len(vector_indices):
            return {}
        window_scores = self.embeddings[vector_indices] @ query_vector[0]
        scores_by_row: dict[int, float] = {}
        for vector_index, score in zip(vector_indices, window_scores, strict=True):
            row_id = int(self.vector_row_ids[vector_index])
            value = float(score)
            if np.isfinite(value):
                scores_by_row[row_id] = max(scores_by_row.get(row_id, -np.inf), value)
        return scores_by_row


class LocalDenseRetriever:
    """Nạp dense index đã mã hóa bằng checkpoint fine-tune cục bộ (P1 BGE-M3)."""

    def __init__(
        self,
        index_dir: str | Path,
        metadata_dir: str | Path,
        checkpoint_dir: str | Path,
        *,
        device: str | None = None,
        namespace: str = "expand",
    ):
        from sentence_transformers import SentenceTransformer

        index_dir = Path(index_dir)
        metadata_dir = Path(metadata_dir)
        checkpoint_dir = Path(checkpoint_dir)
        manifest = _read_json(index_dir / "p1_manifest.json", "P1 dense manifest")
        mapping = _read_json(index_dir / "row_id_to_unit_id.json", "P1 row mapping")
        metadata_manifest = _read_json(
            metadata_dir / "index_manifest.json", "metadata index manifest"
        )
        units_input = (metadata_manifest.get("inputs") or {}).get("logical_retrieval_units.jsonl")
        if not isinstance(units_input, dict) or not isinstance(units_input.get("sha256"), str):
            raise DenseRetrievalError("metadata manifest thiếu logical_retrieval_units lineage")
        if manifest.get("units_sha256") != units_input["sha256"]:
            raise DenseRetrievalError("P1 dense index khác logical_retrieval_units của metadata")
        _, self.metadata = _load_index_metadata(
            Path(str(units_input["path"])),
            metadata_dir,
            namespace,
            mapping["unit_ids"],
            units_input["sha256"],
        )
        if mapping.get("unit_ids") != [row["unit_id"] for row in self.metadata]:
            raise DenseRetrievalError("P1 unit_ids không khớp metadata")
        self.vector_row_ids = np.asarray(mapping["vector_row_ids"], dtype=np.int64)
        self.embeddings = np.load(index_dir / "embeddings.npy", mmap_mode="r", allow_pickle=False)
        if self.embeddings.ndim != 2 or self.embeddings.shape[0] != len(self.vector_row_ids):
            raise DenseRetrievalError("P1 embeddings.npy không khớp số vector")
        self.model = SentenceTransformer(str(checkpoint_dir), device=device)
        self.model_name = str(manifest.get("model_name") or "P1-BGE-M3-finetuned")
        self.encoding = {
            "dimension": int(self.embeddings.shape[1]),
            "max_seq_length": int(getattr(self.model, "max_seq_length", 8192) or 8192),
            "normalize_embeddings": True,
        }
        self.p1_info = dict(manifest)

    def retrieve(
        self,
        query: str,
        *,
        eligible_row_ids: set[int] | None = None,
        limit: int = 100,
    ) -> list[dict]:
        validate_limit(limit, DenseRetrievalError)
        return rank_channel_hits(
            "dense", self.score_rows(query, eligible_row_ids=eligible_row_ids), self.metadata, limit
        )

    def score_rows(
        self, query: str, *, eligible_row_ids: set[int] | None = None
    ) -> dict[int, float]:
        if not isinstance(query, str):
            raise DenseRetrievalError("query phải là chuỗi")
        allowed = eligible_rows(eligible_row_ids, len(self.metadata), DenseRetrievalError)
        if not allowed or not query.strip():
            return {}
        query_vector = np.asarray(
            self.model.encode(
                [query],
                show_progress_bar=False,
                convert_to_numpy=True,
                normalize_embeddings=True,
            ),
            dtype=np.float32,
        )
        norm = float(np.linalg.norm(query_vector[0]))
        if not np.isfinite(norm) or norm == 0.0:
            raise DenseRetrievalError("P1 encoder trả vector 0")
        query_vector[0] /= norm
        allowed_vector_mask = np.isin(self.vector_row_ids, np.fromiter(allowed, dtype=np.int64))
        vector_indices = np.flatnonzero(allowed_vector_mask)
        if not len(vector_indices):
            return {}
        window_scores = self.embeddings[vector_indices] @ query_vector[0]
        scores_by_row: dict[int, float] = {}
        for vector_index, score in zip(vector_indices, window_scores, strict=True):
            row_id = int(self.vector_row_ids[vector_index])
            value = float(score)
            if np.isfinite(value):
                scores_by_row[row_id] = max(scores_by_row.get(row_id, -np.inf), value)
        return scores_by_row
