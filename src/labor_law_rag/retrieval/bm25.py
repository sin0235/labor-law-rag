"""Truy vấn BM25 từ sparse index đã dựng."""

from __future__ import annotations

import inspect
import json
from pathlib import Path, PurePosixPath
from typing import Any, cast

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


def _safe_output_path(index_dir: Path, name: str) -> Path:
    """Kiểm tra pathname trong manifest nằm chuẩn hóa bên trong sparse index."""
    relative_path = PurePosixPath(name) if isinstance(name, str) else PurePosixPath(".")
    if (
        not isinstance(name, str)
        or not name
        or "\\" in name
        or ":" in name
        or relative_path.is_absolute()
        or relative_path.as_posix() != name
        or any(part in {"", ".", ".."} for part in relative_path.parts)
    ):
        raise BM25RetrievalError("sparse index manifest có đường dẫn output không hợp lệ")

    path = index_dir.joinpath(*relative_path.parts)
    current = index_dir
    for part in relative_path.parts:
        current = current / part
        if current.is_symlink():
            raise BM25RetrievalError("sparse index có symlink trong đường dẫn output")
    try:
        path.resolve(strict=False).relative_to(index_dir.resolve())
    except (OSError, RuntimeError, ValueError) as error:
        raise BM25RetrievalError(
            "sparse index manifest có đường dẫn output không hợp lệ"
        ) from error
    return path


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
        if index_dir.is_symlink() or not index_dir.is_dir():
            raise BM25RetrievalError("sparse index directory không hợp lệ")
        manifest_path = index_dir / "sparse_manifest.json"
        if manifest_path.is_symlink() or not manifest_path.is_file():
            raise BM25RetrievalError("sparse index manifest không hợp lệ")
        try:
            manifest = _read_json(manifest_path, "sparse index manifest")
        except MetadataIndexError as error:
            raise BM25RetrievalError(str(error)) from error
        if (
            not isinstance(manifest, dict)
            or namespace != "expand"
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
            path = _safe_output_path(index_dir, name)
            if (
                not isinstance(expected, str)
                or len(expected) != 64
                or any(character not in "0123456789abcdef" for character in expected)
            ):
                raise BM25RetrievalError(
                    f"checksum {name} không hợp lệ trong sparse index manifest"
                )
            if not path.is_file() or _sha256(path) != expected:
                raise BM25RetrievalError(f"checksum {name} không khớp sparse index manifest")

        actual_outputs = set()
        for path in index_dir.rglob("*"):
            if path.is_symlink():
                raise BM25RetrievalError("sparse index có symlink ngoài output manifest")
            if path.is_file():
                name = path.relative_to(index_dir).as_posix()
                if name != "sparse_manifest.json":
                    actual_outputs.add(name)
            elif not path.is_dir():
                raise BM25RetrievalError("sparse index chứa output không phải file thường")
        if actual_outputs != set(outputs):
            raise BM25RetrievalError("output listing không khớp các file trong sparse index")

        try:
            load_signature = inspect.signature(bm25s.BM25.load).parameters
        except (TypeError, ValueError) as error:
            raise BM25RetrievalError("không đọc được tham số nạp native BM25") from error
        native_filename_params = (
            "data_name",
            "indices_name",
            "indptr_name",
            "vocab_name",
            "params_name",
            "nnoc_name",
            "corpus_name",
        )
        load_params: dict[str, Any] = {
            "mmap": True,
            "load_corpus": False,
            "show_progress": False,
        }
        for parameter_name in native_filename_params:
            parameter = load_signature.get(parameter_name)
            if parameter is None or not isinstance(parameter.default, str):
                raise BM25RetrievalError(f"tham số filename {parameter_name} của BM25 không hợp lệ")
            load_params[parameter_name] = parameter.default
        load_vocab_parameter = load_signature.get("load_vocab")
        if load_vocab_parameter is None or not isinstance(load_vocab_parameter.default, bool):
            raise BM25RetrievalError("tham số load_vocab của BM25 không hợp lệ")
        load_params["load_vocab"] = load_vocab_parameter.default

        params_output = f"bm25/{load_params['params_name']}"
        params_path = _safe_output_path(index_dir, params_output)
        if params_output not in outputs:
            raise BM25RetrievalError(
                f"sparse index manifest thiếu output checksum cho {params_output}"
            )
        try:
            native_params = _read_json(params_path, "BM25 native params")
        except MetadataIndexError as error:
            raise BM25RetrievalError(str(error)) from error
        if not isinstance(native_params, dict) or not isinstance(native_params.get("method"), str):
            raise BM25RetrievalError("BM25 native params thiếu method hợp lệ")
        try:
            method_probe = bm25s.BM25(method=native_params["method"])
        except (TypeError, ValueError) as error:
            raise BM25RetrievalError("BM25 native params có method không hợp lệ") from error

        consumed_native_params = ["params_name", "data_name", "indices_name", "indptr_name"]
        if load_params["load_vocab"]:
            consumed_native_params.append("vocab_name")
        if native_params["method"] in method_probe.methods_requiring_nonoccurrence:
            consumed_native_params.append("nnoc_name")
        if load_params["load_corpus"]:
            consumed_native_params.append("corpus_name")
        required_outputs = {"row_id_to_unit_id.json", "tokenizer.json"}
        for parameter_name in consumed_native_params:
            output_name = f"bm25/{load_params[parameter_name]}"
            _safe_output_path(index_dir, output_name)
            required_outputs.add(output_name)
        missing_outputs = required_outputs - set(outputs)
        if missing_outputs:
            missing_names = ", ".join(sorted(missing_outputs))
            raise BM25RetrievalError(
                f"sparse index manifest thiếu output checksum cho file được dùng: {missing_names}"
            )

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
                or Path(str(metadata_units.get("path"))).resolve()
                != Path(str(units_input.get("path"))).resolve()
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
        revision = tokenizer.get("implementation_revision", 1)
        if type(revision) is not int or revision not in {1, 2}:
            raise BM25RetrievalError("BM25 tokenizer có implementation_revision chưa hỗ trợ")
        # Index cũ thực tế dùng mặc định English dù manifest ghi null; giữ đúng vocabulary cũ.
        self.stopwords = tokenizer["stopwords"] if revision == 2 else "english"
        self.retriever = bm25s.BM25.load(index_dir / "bm25", **load_params)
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
        return rank_channel_hits(
            "bm25", self.score_rows(query, eligible_row_ids=eligible_row_ids), self.metadata, limit
        )

    def score_rows(
        self, query: str, *, eligible_row_ids: set[int] | None = None
    ) -> dict[int, float]:
        """Giữ score trước top-k; graph không phải truy xuất lại để chấm trong từng văn bản."""
        if not isinstance(query, str):
            raise BM25RetrievalError("query phải là chuỗi")
        allowed = eligible_rows(eligible_row_ids, len(self.metadata), BM25RetrievalError)
        if not allowed or not query.strip():
            return {}
        tokenized = bm25s.tokenize(
            [query],
            lower=self.tokenizer["lower"],
            token_pattern=self.tokenizer["token_pattern"],
            stopwords=self.stopwords,
            show_progress=False,
            return_ids=False,
        )
        terms = cast(list[str], tokenized[0])
        if not terms:
            return {}
        weight_mask = np.zeros(len(self.metadata), dtype=np.float32)
        weight_mask[list(allowed)] = 1.0
        scores = self.retriever.get_scores(terms, weight_mask=weight_mask)
        return {
            row_id: float(scores[row_id])
            for row_id in sorted(allowed)
            if np.isfinite(scores[row_id]) and scores[row_id] > 0
        }
