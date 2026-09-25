"""Truy vấn BM25 từ sparse index đã dựng."""

from __future__ import annotations

import json
from pathlib import Path

import bm25s
import numpy as np

from labor_law_rag.indexing.metadata import (
    MetadataIndexError,
    _load_index_metadata,
    _read_json,
    _sha256,
)
from labor_law_rag.retrieval._ranking import eligible_rows, rank_channel_hits, validate_limit


class BM25RetrievalError(ValueError):
    """Lỗi truy vấn hoặc artifact BM25 không hợp lệ."""


class BM25Retriever:
    """Nạp một sparse index và tái sử dụng cho nhiều câu hỏi."""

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
            manifest = _read_json(index_dir / "sparse_manifest.json", "sparse index manifest")
        except MetadataIndexError as error:
            raise BM25RetrievalError(str(error)) from error
        if (
            namespace != "expand"
            or manifest.get("schema_version") != 1
            or manifest.get("status") != "SUCCEEDED"
            or manifest.get("index_type") != "SPARSE_BM25"
            or manifest.get("namespace") != namespace
        ):
            raise BM25RetrievalError("sparse index manifest chưa hợp lệ")

        outputs = manifest.get("output_sha256")
        if not isinstance(outputs, dict) or not outputs:
            raise BM25RetrievalError("sparse index manifest thiếu output checksums")
        for name, expected in outputs.items():
            relative_path = Path(name)
            path = index_dir / relative_path
            if relative_path.is_absolute() or ".." in relative_path.parts:
                raise BM25RetrievalError("sparse index manifest có đường dẫn output không hợp lệ")
            if not path.is_file() or _sha256(path) != expected:
                raise BM25RetrievalError(f"checksum {name} không khớp sparse index manifest")

        inputs = manifest.get("inputs") or {}
        metadata_input = inputs.get("metadata_index_manifest.json")
        units_input = inputs.get("logical_retrieval_units.jsonl")
        if not isinstance(metadata_input, dict) or not isinstance(units_input, dict):
            raise BM25RetrievalError("sparse index manifest thiếu lineage input")
        metadata_manifest_path = metadata_dir / "index_manifest.json"
        if (
            Path(str(metadata_input.get("path"))).resolve() != metadata_manifest_path.resolve()
            or not metadata_manifest_path.is_file()
            or metadata_input.get("sha256") != _sha256(metadata_manifest_path)
        ):
            raise BM25RetrievalError("sparse index khác metadata index manifest")
        try:
            metadata_manifest = _read_json(metadata_manifest_path, "metadata index manifest")
            metadata_units = (metadata_manifest.get("inputs") or {}).get(
                "logical_retrieval_units.jsonl"
            )
            if (
                not isinstance(metadata_units, dict)
                or metadata_units.get("path") != units_input.get("path")
                or metadata_units.get("sha256") != units_input.get("sha256")
            ):
                raise BM25RetrievalError("sparse index không cùng logical units input")
            _, self.metadata = _load_index_metadata(
                Path(str(units_input.get("path"))),
                metadata_dir,
                namespace,
                json.loads((index_dir / "row_id_to_unit_id.json").read_text(encoding="utf-8"))[
                    "unit_ids"
                ],
                str(units_input.get("sha256")),
            )
        except (MetadataIndexError, OSError, json.JSONDecodeError, KeyError, TypeError) as error:
            raise BM25RetrievalError(str(error)) from error
        if manifest.get("snapshot_cutoff") != metadata_manifest.get("snapshot_cutoff"):
            raise BM25RetrievalError("sparse index khác snapshot_cutoff metadata")

        mapping = _read_json(index_dir / "row_id_to_unit_id.json", "row ID mapping")
        expected_unit_ids = [row["unit_id"] for row in self.metadata]
        if (
            mapping.get("schema_version") != 1
            or mapping.get("row_ids") != list(range(len(self.metadata)))
            or mapping.get("unit_ids") != expected_unit_ids
        ):
            raise BM25RetrievalError("sparse index row mapping không khớp metadata")
        tokenizer = _read_json(index_dir / "tokenizer.json", "BM25 tokenizer")
        if tokenizer != {"schema_version": 1, **manifest.get("tokenizer", {})}:
            raise BM25RetrievalError("BM25 tokenizer không khớp manifest")
        self.tokenizer = tokenizer
        self.retriever = bm25s.BM25.load(
            index_dir / "bm25", mmap=True, load_corpus=False, show_progress=False
        )
        if self.retriever.scores["num_docs"] != len(self.metadata):
            raise BM25RetrievalError("sparse index document count không khớp metadata")

    def retrieve(
        self,
        query: str,
        *,
        eligible_row_ids: set[int] | None = None,
        limit: int = 100,
    ) -> list[dict]:
        """Trả BM25 seed sau mask eligibility và gộp cửa sổ cùng source entity."""
        validate_limit(limit, BM25RetrievalError)
        if not isinstance(query, str):
            raise BM25RetrievalError("query phải là chuỗi")
        allowed = eligible_rows(eligible_row_ids, len(self.metadata), BM25RetrievalError)
        if not allowed or not query.strip():
            return []
        tokenized = bm25s.tokenize(
            [query],
            lower=self.tokenizer["lower"],
            token_pattern=self.tokenizer["token_pattern"],
            show_progress=False,
            return_ids=False,
        )
        terms = tokenized[0]
        if not terms:
            return []
        weight_mask = np.zeros(len(self.metadata), dtype=np.float32)
        weight_mask[list(allowed)] = 1.0
        scores = self.retriever.get_scores(terms, weight_mask=weight_mask)
        candidates = {
            row_id: float(scores[row_id])
            for row_id in sorted(allowed)
            if np.isfinite(scores[row_id]) and scores[row_id] > 0
        }
        return rank_channel_hits("bm25", candidates, self.metadata, limit)
