"""Dựng index và chạy adapter B0/C1 cho benchmark SNAPSHOT_QA."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import re
import tempfile
import time
import traceback
from collections import defaultdict, deque
from pathlib import Path, PurePosixPath
from typing import Any

import bm25s
import numpy as np

from labor_law_rag.chunking.b0_units import _window_slices
from labor_law_rag.generation.context import validate_generator_context
from labor_law_rag.generation.qa import Qwen3AWQGenerator
from labor_law_rag.generation.snapshot import SnapshotGenerationError, decode_snapshot_output
from labor_law_rag.indexing.dense import _length_sorted_batches
from labor_law_rag.indexing.sparse import _BM25, _TOKENIZER
from labor_law_rag.retrieval._ranking import weighted_rrf
from labor_law_rag.retrieval.reranker import B0Reranker

_ENCODER_NAME = "BAAI/bge-m3"
_ENCODER_REVISION = "5617a9f61b028005a4858fdac845db406aefb181"
_ENCODER_DIMENSION = 1024
_ENCODER_MAX_LENGTH = 8192
_DENSE_WINDOW_OVERLAP = 256
_RERANKER_NAME = "BAAI/bge-reranker-v2-m3"
_RERANKER_REVISION = "953dc6f6f85a1b2dbfca4c34a2796e7dde08d41e"
_BM25S_VERSION = "0.3.11"
_MAX_POOL = 100
_MAX_GRAPH_EDGES = 10_000
_MAX_GRAPH_NODES = 2_000
_MAX_REFERENCE_HOPS = 2
_OUTPUT_FILES = {
    "articles.jsonl",
    "units.jsonl",
    "edges.jsonl",
    "documents.jsonl",
    "embeddings.npy",
}
_PREDICTION_FIELDS = {
    "query_id",
    "system",
    "task_mode",
    "run_status",
    "abstained",
    "answer",
    "explanation",
    "citations",
    "retrieval",
    "latency_seconds",
    "reason_code",
}
_DEFAULT_ENCODER = None
_DEFAULT_RERANKER = None
_DEFAULT_GENERATOR = None


class SnapshotRuntimeError(ValueError):
    """Dataset, index hoặc dữ liệu runtime SNAPSHOT_QA không hợp lệ."""


def _sha256_bytes(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def _canonical_json(value: Any) -> bytes:
    return json.dumps(
        value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False
    ).encode("utf-8")


def _strict_json(value: str, label: str) -> Any:
    def unique_pairs(pairs):
        result = {}
        for key, item in pairs:
            if key in result:
                raise SnapshotRuntimeError(f"{label} có khóa JSON trùng")
            result[key] = item
        return result

    def reject_nonfinite(_value):
        raise SnapshotRuntimeError(f"{label} có số JSON không hữu hạn")

    try:
        return json.loads(value, object_pairs_hook=unique_pairs, parse_constant=reject_nonfinite)
    except json.JSONDecodeError as error:
        raise SnapshotRuntimeError(f"{label} không phải JSON hợp lệ") from error


def _read_json_file(path: Path, label: str) -> Any:
    if path.is_symlink() or not path.is_file():
        raise SnapshotRuntimeError(f"{label} không phải file thường")
    try:
        with path.open("r", encoding="utf-8") as stream:
            return _strict_json(stream.read(), label)
    except (OSError, UnicodeDecodeError) as error:
        raise SnapshotRuntimeError(f"không đọc được {label}") from error


def _read_jsonl_bytes(raw: bytes, label: str) -> list[dict]:
    try:
        lines = raw.decode("utf-8").splitlines()
    except UnicodeDecodeError as error:
        raise SnapshotRuntimeError(f"{label} không phải UTF-8") from error
    rows = []
    for line_number, line in enumerate(lines, start=1):
        if not line.strip():
            raise SnapshotRuntimeError(f"{label} có dòng rỗng tại {line_number}")
        row = _strict_json(line, f"{label} dòng {line_number}")
        if not isinstance(row, dict):
            raise SnapshotRuntimeError(f"{label} dòng {line_number} không phải object")
        rows.append(row)
    return rows


def _safe_dataset_file(root: Path, relative: object, label: str) -> Path:
    if not isinstance(relative, str) or not relative or "\\" in relative or ":" in relative:
        raise SnapshotRuntimeError(f"đường dẫn {label} sai schema")
    posix = PurePosixPath(relative)
    if (
        posix.is_absolute()
        or posix.as_posix() != relative
        or any(part in {"", ".", ".."} for part in posix.parts)
    ):
        raise SnapshotRuntimeError(f"đường dẫn {label} không an toàn")
    path = root.joinpath(*posix.parts)
    current = root
    for part in posix.parts:
        current = current / part
        if current.is_symlink():
            raise SnapshotRuntimeError(f"{label} có symlink trong đường dẫn")
    try:
        path.resolve(strict=True).relative_to(root.resolve(strict=True))
    except (OSError, RuntimeError, ValueError) as error:
        raise SnapshotRuntimeError(f"{label} nằm ngoài dataset") from error
    if path.is_symlink() or not path.is_file():
        raise SnapshotRuntimeError(f"{label} không phải file thường")
    return path


def _runtime_file_record(manifest: dict, name: str) -> dict:
    declared = manifest.get("runtime_inputs")
    if not isinstance(declared, dict):
        raise SnapshotRuntimeError("manifest thiếu runtime_inputs")
    record = declared.get(name)
    if isinstance(record, str):
        record = {"path": name, "sha256": record}
    if not isinstance(record, dict):
        raise SnapshotRuntimeError(f"manifest thiếu hash runtime cho {name}")
    path = record.get("path", name)
    digest = record.get("sha256")
    if (
        not isinstance(digest, str)
        or len(digest) != 64
        or any(character not in "0123456789abcdef" for character in digest)
    ):
        raise SnapshotRuntimeError(f"manifest có SHA-256 runtime sai cho {name}")
    return {"path": path, "sha256": digest}


def _load_runtime_dataset(dataset_dir: str | Path) -> tuple[dict, dict, dict, dict]:
    root = Path(dataset_dir)
    if root.is_symlink() or not root.is_dir():
        raise SnapshotRuntimeError("dataset_dir không hợp lệ")
    manifest_path = root / "manifest.json"
    manifest = _read_json_file(manifest_path, "dataset manifest")
    if (
        not isinstance(manifest, dict)
        or manifest.get("namespace") != "expand"
        or manifest.get("status") != "FROZEN_DATASET_VERIFIED"
        or manifest.get("schema_version") not in {1, 2}
        or manifest.get("task_mode") != "SNAPSHOT_QA"
        or not isinstance(manifest.get("corpus_snapshot_id"), str)
        or not manifest["corpus_snapshot_id"].strip()
    ):
        raise SnapshotRuntimeError("dataset chưa ở trạng thái FROZEN_DATASET_VERIFIED")
    if manifest["schema_version"] == 2 and (
        manifest.get("dataset_kind") != "EVALUATION_COHORT"
        or any(
            manifest.get("run_readiness", {}).get(system)
            not in {"READY_SNAPSHOT", "READY_COVERAGE_STUDY"}
            for system in ("B0", "C1")
        )
        or set(manifest.get("runtime_inputs", {}))
        != {"articles.jsonl", "units.jsonl", "edges.jsonl", "queries.jsonl"}
    ):
        raise SnapshotRuntimeError("cohort chưa sẵn sàng hoặc runtime_inputs lẫn nhãn")

    rows_by_name = {}
    input_hashes = {}
    runtime_names = ("articles.jsonl", "units.jsonl", "edges.jsonl")
    if manifest["schema_version"] == 2:
        runtime_names += ("queries.jsonl",)
    for name in runtime_names:
        record = _runtime_file_record(manifest, name)
        path = _safe_dataset_file(root, record["path"], name)
        try:
            with path.open("rb") as stream:
                raw = stream.read()
        except OSError as error:
            raise SnapshotRuntimeError(f"không đọc được {name}") from error
        actual_hash = _sha256_bytes(raw)
        if actual_hash != record["sha256"]:
            raise SnapshotRuntimeError(f"checksum runtime không khớp {name}")
        rows_by_name[name] = _read_jsonl_bytes(raw, name)
        input_hashes[name] = {"path": record["path"], "sha256": actual_hash}
    articles, units, edges = _validate_corpus(
        rows_by_name["articles.jsonl"], rows_by_name["units.jsonl"], rows_by_name["edges.jsonl"]
    )
    return manifest, articles, units, edges | {"__input_hashes__": input_hashes}


def _validate_corpus(article_rows: list[dict], unit_rows: list[dict], edge_rows: list[dict]):
    articles = {}
    for row in article_rows:
        required = {"article_key", "law_id", "article_id", "text", "text_sha256", "source"}
        if set(row) != required:
            raise SnapshotRuntimeError("article row sai schema")
        key, law_id, article_id, text = (
            row["article_key"],
            row["law_id"],
            row["article_id"],
            row["text"],
        )
        if any(
            not isinstance(value, str) or not value.strip()
            for value in (key, law_id, article_id, text)
        ):
            raise SnapshotRuntimeError("article row có định danh hoặc text rỗng")
        if key != f"{law_id}::article:{article_id}" or key in articles:
            raise SnapshotRuntimeError("article_key sai hoặc trùng")
        if row["text_sha256"] != _sha256_bytes(text.encode("utf-8")):
            raise SnapshotRuntimeError(f"text_sha256 không khớp {key}")
        source = row["source"]
        if (
            not isinstance(source, dict)
            or set(source) != {"path", "sha256", "locator"}
            or any(
                not isinstance(source.get(field), str) or not source[field].strip()
                for field in ("path", "sha256", "locator")
            )
            or len(source["sha256"]) != 64
        ):
            raise SnapshotRuntimeError(f"source provenance sai schema ở {key}")
        articles[key] = row
    if not articles:
        raise SnapshotRuntimeError("dataset không có article")

    units = {}
    for row in unit_rows:
        required = {
            "unit_id",
            "article_key",
            "kind",
            "parent_unit_id",
            "text",
            "start",
            "end",
            "heading",
        }
        if set(row) != required:
            raise SnapshotRuntimeError("unit row sai schema")
        unit_id = row["unit_id"]
        article = articles.get(row["article_key"])
        if (
            not isinstance(unit_id, str)
            or not unit_id.strip()
            or unit_id in units
            or article is None
            or row["kind"] not in {"ARTICLE", "CLAUSE", "POINT"}
            or not isinstance(row["text"], str)
            or not row["text"].strip()
            or type(row["start"]) is not int
            or type(row["end"]) is not int
            or not 0 <= row["start"] < row["end"] <= len(article["text"])
            or row["text"] != article["text"][row["start"] : row["end"]]
            or not isinstance(row["heading"], str)
        ):
            raise SnapshotRuntimeError(f"unit sai source span hoặc schema: {unit_id}")
        units[unit_id] = row
    if not units:
        raise SnapshotRuntimeError("dataset không có unit")

    structural_pairs = set()
    edges = {}
    for row in edge_rows:
        required = {
            "edge_id",
            "edge_type",
            "source_unit_id",
            "target_unit_id",
            "source_span",
            "article_key",
        }
        if set(row) != required:
            raise SnapshotRuntimeError("edge row sai schema")
        edge_id = row["edge_id"]
        source = units.get(row["source_unit_id"])
        target = units.get(row["target_unit_id"])
        article = articles.get(row["article_key"])
        span = row["source_span"]
        if (
            not isinstance(edge_id, str)
            or not edge_id.strip()
            or edge_id in edges
            or source is None
            or target is None
            or article is None
            or row["edge_type"] not in {"STRUCTURAL_PARENT", "REFERENCES"}
            or source["article_key"] != row["article_key"]
            or not isinstance(span, dict)
            or set(span) != {"start", "end", "text"}
            or type(span.get("start")) is not int
            or type(span.get("end")) is not int
            or not 0 <= span["start"] < span["end"] <= len(article["text"])
            or not isinstance(span.get("text"), str)
            or span["text"] != article["text"][span["start"] : span["end"]]
            or not source["start"] <= span["start"] < span["end"] <= source["end"]
        ):
            raise SnapshotRuntimeError(f"edge có endpoint hoặc source_span sai: {edge_id}")
        if row["edge_type"] == "STRUCTURAL_PARENT":
            if (
                target["article_key"] != source["article_key"]
                or target["parent_unit_id"] != source["unit_id"]
            ):
                raise SnapshotRuntimeError(f"STRUCTURAL_PARENT không khớp unit parent: {edge_id}")
            structural_pairs.add((target["unit_id"], source["unit_id"]))
        edges[edge_id] = row
    expected_parents = {
        (row["unit_id"], row["parent_unit_id"])
        for row in units.values()
        if row["parent_unit_id"] is not None
    }
    if structural_pairs != expected_parents:
        raise SnapshotRuntimeError("STRUCTURAL_PARENT edges không khớp parent_unit_id")
    for row in units.values():
        parent_id = row["parent_unit_id"]
        if parent_id is None:
            if (
                row["kind"] != "ARTICLE"
                or row["start"] != 0
                or row["end"] != len(articles[row["article_key"]]["text"])
            ):
                raise SnapshotRuntimeError(f"ARTICLE unit không phủ toàn Điều: {row['unit_id']}")
            continue
        parent = units.get(parent_id)
        expected_kind = {"CLAUSE": "ARTICLE", "POINT": "CLAUSE"}.get(row["kind"])
        if (
            parent is None
            or parent["article_key"] != row["article_key"]
            or parent["kind"] != expected_kind
            or not parent["start"] <= row["start"] < row["end"] <= parent["end"]
        ):
            raise SnapshotRuntimeError(f"parent unit không hợp lệ: {row['unit_id']}")
    for unit_id in units:
        seen = set()
        current = unit_id
        while current is not None:
            if current in seen:
                raise SnapshotRuntimeError("unit hierarchy có chu trình")
            seen.add(current)
            current = units[current]["parent_unit_id"]
    return articles, units, edges


def _token_ids(tokenizer, text: str, *, special: bool) -> list[int]:
    try:
        ids = tokenizer.encode(text, add_special_tokens=special)
    except (AttributeError, TypeError, ValueError) as error:
        raise SnapshotRuntimeError("tokenizer không mã hóa được nội dung corpus") from error
    if not isinstance(ids, (list, tuple)) or any(type(token) is not int for token in ids):
        raise SnapshotRuntimeError("tokenizer trả token IDs sai schema")
    return list(ids)


def _dense_text_windows(text: str, tokenizer, max_length: int) -> list[str]:
    if len(_token_ids(tokenizer, text, special=True)) <= max_length:
        return [text]
    # Cắt trực tiếp nguồn; decode token IDs có thể đổi ký tự hoặc khoảng trắng.
    ends = [match.end() for match in re.finditer(r"\S+\s*", text)]
    windows = []
    first_word = 0
    while first_word < len(ends):
        start = ends[first_word - 1] if first_word else 0
        low, high, last_word = first_word, len(ends) - 1, None
        while low <= high:
            middle = (low + high) // 2
            if len(_token_ids(tokenizer, text[start : ends[middle]], special=True)) <= max_length:
                last_word, low = middle, middle + 1
            else:
                high = middle - 1
        if last_word is None:
            raise SnapshotRuntimeError(
                "một từ nguồn vượt token limit; không được cắt hoặc sửa nguồn"
            )
        end = ends[last_word]
        windows.append(text[start:end])
        if last_word == len(ends) - 1:
            break
        low, high, next_word = first_word + 1, last_word, last_word + 1
        while low <= high:
            middle = (low + high) // 2
            if (
                len(_token_ids(tokenizer, text[ends[middle - 1] : end], special=False))
                <= _DENSE_WINDOW_OVERLAP
            ):
                next_word, high = middle, middle - 1
            else:
                low = middle + 1
        first_word = next_word
    return windows


def _make_documents(articles: dict, units: dict, encoder) -> list[dict]:
    tokenizer = getattr(encoder, "tokenizer", None)
    max_length = getattr(encoder, "max_seq_length", None)
    if not callable(getattr(tokenizer, "encode", None)) or max_length != _ENCODER_MAX_LENGTH:
        raise SnapshotRuntimeError("BGE-M3 encoder phải có tokenizer và max_seq_length=8192")
    documents = []
    for article_key, article in articles.items():
        total_words = len(article["text"].split())
        for window in _window_slices(article["text"]):
            base_id = f"{article_key}::window:{window['word_start']}-{window['word_end']}"
            pieces = _dense_text_windows(window["text"], tokenizer, max_length)
            for part, text in enumerate(pieces):
                evidence_id = base_id if len(pieces) == 1 else f"{base_id}::part:{part}"
                documents.append(
                    {
                        "system": "B0",
                        "evidence_id": evidence_id,
                        "article_key": article_key,
                        "unit_id": None,
                        "source_entity_id": article_key,
                        "text": text,
                        "word_start": window["word_start"],
                        "word_end": window["word_end"],
                        "total_words": total_words,
                    }
                )
    for unit_id, unit in units.items():
        pieces = _dense_text_windows(unit["text"], tokenizer, max_length)
        for part, text in enumerate(pieces):
            evidence_id = unit_id if len(pieces) == 1 else f"{unit_id}::window:{part}"
            documents.append(
                {
                    "system": "C1",
                    "evidence_id": evidence_id,
                    "article_key": unit["article_key"],
                    "unit_id": unit_id,
                    "source_entity_id": unit_id,
                    "text": text,
                    "word_start": None,
                    "word_end": None,
                    "total_words": None,
                }
            )
    if not documents:
        raise SnapshotRuntimeError("không tạo được dense/BM25 document")
    seen = set()
    for row_id, row in enumerate(documents):
        key = (row["system"], row["evidence_id"])
        if key in seen:
            raise SnapshotRuntimeError("evidence ID tạo từ corpus bị trùng")
        seen.add(key)
        row["row_id"] = row_id
        row["text_sha256"] = _sha256_bytes(row["text"].encode("utf-8"))
        row["mapping_sha256"] = _sha256_bytes(
            _canonical_json(
                {
                    field: row[field]
                    for field in (
                        "row_id",
                        "system",
                        "evidence_id",
                        "article_key",
                        "unit_id",
                        "source_entity_id",
                        "word_start",
                        "word_end",
                        "total_words",
                    )
                }
            )
        )
    return documents


def _load_default_encoder():
    global _DEFAULT_ENCODER
    if _DEFAULT_ENCODER is None:
        from labor_law_rag.indexing.dense import _MODEL_NAME, _load_model

        _DEFAULT_ENCODER = _load_model(_ENCODER_REVISION, _MODEL_NAME)
    return _DEFAULT_ENCODER


def _encode_documents(documents: list[dict], encoder) -> np.ndarray:
    matrix = np.empty((len(documents), _ENCODER_DIMENSION), dtype=np.float32)
    lengths = [len(_token_ids(encoder.tokenizer, row["text"], special=True)) for row in documents]
    for indices in _length_sorted_batches(lengths):
        batch = [documents[index] for index in indices]
        try:
            encoded = encoder.encode(
                [row["text"] for row in batch],
                batch_size=len(batch),
                show_progress_bar=False,
                convert_to_numpy=True,
                normalize_embeddings=True,
            )
        except (TypeError, ValueError, RuntimeError) as error:
            raise SnapshotRuntimeError("BGE-M3 encode thất bại") from error
        vectors = np.asarray(encoded, dtype=np.float32)
        if vectors.shape != (len(batch), _ENCODER_DIMENSION) or not np.isfinite(vectors).all():
            raise SnapshotRuntimeError("BGE-M3 trả embedding sai shape hoặc không hữu hạn")
        norms = np.linalg.norm(vectors, axis=1)
        if np.any(norms <= 0):
            raise SnapshotRuntimeError("BGE-M3 trả vector rỗng")
        vectors /= norms[:, None]
        matrix[indices] = vectors
    return matrix


def _write_jsonl(path: Path, rows: list[dict]) -> None:
    with path.open("w", encoding="utf-8", newline="\n") as stream:
        for row in rows:
            stream.write(
                json.dumps(row, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
            )
            stream.write("\n")


def _hash_tree(root: Path) -> dict[str, str]:
    hashes = {}
    for path in sorted(root.rglob("*")):
        if path.is_symlink():
            raise SnapshotRuntimeError("index output không được chứa symlink")
        if path.is_file():
            if path.name == "index_manifest.json":
                continue
            with path.open("rb") as stream:
                hashes[path.relative_to(root).as_posix()] = _sha256_bytes(stream.read())
        elif not path.is_dir():
            raise SnapshotRuntimeError("index có entry không phải file thường")
    return hashes


def build_snapshot_indexes(
    dataset_dir: str | Path,
    output_dir: str | Path,
    *,
    encoder=None,
) -> dict:
    """Dựng embedding và BM25S index mới từ đúng runtime subset đã khóa."""
    dataset_path = Path(dataset_dir)
    output_path = Path(output_dir)
    if output_path.exists() or output_path.is_symlink():
        raise SnapshotRuntimeError("output_dir phải là thư mục mới")
    try:
        output_path.resolve(strict=False).relative_to(dataset_path.resolve(strict=True))
    except (OSError, RuntimeError):
        pass
    except ValueError:
        pass
    else:
        raise SnapshotRuntimeError("output_dir không được nằm trong dataset")
    if getattr(bm25s, "__version__", None) != _BM25S_VERSION:
        raise SnapshotRuntimeError(f"cần bm25s=={_BM25S_VERSION}")
    manifest, articles, units, edge_bundle = _load_runtime_dataset(dataset_path)
    input_hashes = edge_bundle.pop("__input_hashes__")
    edges = edge_bundle
    with (dataset_path / "manifest.json").open("rb") as stream:
        manifest_hash = _sha256_bytes(stream.read())
    encoder = encoder if encoder is not None else _load_default_encoder()
    if getattr(encoder, "max_seq_length", None) != _ENCODER_MAX_LENGTH:
        raise SnapshotRuntimeError("BGE-M3 max_seq_length phải bằng 8192")
    documents = _make_documents(articles, units, encoder)
    embeddings = _encode_documents(documents, encoder)
    if len(embeddings) != len(documents):
        raise SnapshotRuntimeError("embedding rows không khớp documents mapping")

    output_path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(
        prefix=f".{output_path.name}-", dir=output_path.parent
    ) as temp_name:
        stage = Path(temp_name)
        _write_jsonl(stage / "articles.jsonl", list(articles.values()))
        _write_jsonl(stage / "units.jsonl", list(units.values()))
        _write_jsonl(stage / "edges.jsonl", list(edges.values()))
        _write_jsonl(stage / "documents.jsonl", documents)
        np.save(stage / "embeddings.npy", embeddings, allow_pickle=False)
        sparse_dir = stage / "bm25"
        sparse_dir.mkdir()
        for system in ("B0", "C1"):
            view = [row["text"] for row in documents if row["system"] == system]
            tokenized = bm25s.tokenize(
                view,
                lower=_TOKENIZER["lower"],
                token_pattern=_TOKENIZER["token_pattern"],
                stopwords=_TOKENIZER["stopwords"],
                show_progress=False,
            )
            sparse = bm25s.BM25(**_BM25)
            sparse.index(tokenized, show_progress=False)
            sparse.save(sparse_dir / system, show_progress=False)
        rows_hash = _sha256_bytes(
            _canonical_json(
                [
                    {
                        "row_id": row["row_id"],
                        "text_sha256": row["text_sha256"],
                        "mapping_sha256": row["mapping_sha256"],
                    }
                    for row in documents
                ]
            )
        )
        output_hashes = _hash_tree(stage)
        index_manifest = {
            "schema_version": 1,
            "status": "SUCCEEDED",
            "index_type": "SNAPSHOT_QA",
            "namespace": "expand",
            "snapshot_id": manifest["corpus_snapshot_id"],
            "inputs": {
                "manifest.json": {"sha256": manifest_hash},
                "runtime_files": input_hashes,
            },
            "dense": {
                "model": {"name": _ENCODER_NAME, "revision": _ENCODER_REVISION},
                "dimension": _ENCODER_DIMENSION,
                "dtype": "float32",
                "normalize_embeddings": True,
                "max_seq_length": _ENCODER_MAX_LENGTH,
                "long_text_window_overlap_tokens": _DENSE_WINDOW_OVERLAP,
                "long_text_window_policy": "SOURCE_WORD_BOUNDARIES_WITH_CAPPED_TOKEN_OVERLAP",
                "batch_size_policy": "length-sorted-attention-budget",
                "b0_window_words": 512,
                "b0_window_overlap_words": 64,
                "rows_text_mapping_sha256": rows_hash,
            },
            "bm25": {
                "library": {"name": "bm25s", "version": _BM25S_VERSION},
                "configuration": _BM25,
                "tokenizer": _TOKENIZER,
                "statistics_scope": "SEPARATE_B0_AND_C1_CORPUS_VIEWS",
            },
            "retrieval": {
                "rrf_weights": [3, 2, 1],
                "b_pre": _MAX_POOL,
                "graph_max_hops": _MAX_REFERENCE_HOPS,
                "graph_edge_budget": _MAX_GRAPH_EDGES,
                "graph_node_budget": _MAX_GRAPH_NODES,
            },
            "reranker": {
                "name": _RERANKER_NAME,
                "revision": _RERANKER_REVISION,
                "max_length": 1024,
                "batch_size": 4,
            },
            "context_token_budget_default": 4096,
            "counts": {
                "articles": len(articles),
                "units": len(units),
                "edges": len(edges),
                "documents": len(documents),
                "dense_vectors": int(embeddings.shape[0]),
            },
            "output_sha256": output_hashes,
        }
        (stage / "index_manifest.json").write_text(
            json.dumps(index_manifest, ensure_ascii=False, indent=2, allow_nan=False) + "\n",
            encoding="utf-8",
        )
        if output_path.exists():
            raise SnapshotRuntimeError("output_dir vừa được tạo bởi tiến trình khác")
        os.replace(stage, output_path)
    return index_manifest


def _load_index(index_dir: str | Path):
    root = Path(index_dir)
    if root.is_symlink() or not root.is_dir():
        raise SnapshotRuntimeError("index_dir không hợp lệ")
    manifest = _read_json_file(root / "index_manifest.json", "snapshot index manifest")
    if (
        not isinstance(manifest, dict)
        or manifest.get("schema_version") != 1
        or manifest.get("status") != "SUCCEEDED"
        or manifest.get("index_type") != "SNAPSHOT_QA"
        or manifest.get("namespace") != "expand"
        or not isinstance(manifest.get("snapshot_id"), str)
    ):
        raise SnapshotRuntimeError("snapshot index manifest sai schema hoặc lineage")
    dense = manifest.get("dense")
    bm25 = manifest.get("bm25")
    reranker = manifest.get("reranker")
    if (
        not isinstance(dense, dict)
        or dense.get("model") != {"name": _ENCODER_NAME, "revision": _ENCODER_REVISION}
        or dense.get("dimension") != _ENCODER_DIMENSION
        or dense.get("dtype") != "float32"
        or dense.get("normalize_embeddings") is not True
        or dense.get("max_seq_length") != _ENCODER_MAX_LENGTH
        or dense.get("b0_window_words") != 512
        or dense.get("b0_window_overlap_words") != 64
        or not isinstance(bm25, dict)
        or bm25.get("library") != {"name": "bm25s", "version": _BM25S_VERSION}
        or bm25.get("configuration") != _BM25
        or bm25.get("tokenizer") != _TOKENIZER
        or reranker
        != {
            "name": _RERANKER_NAME,
            "revision": _RERANKER_REVISION,
            "max_length": 1024,
            "batch_size": 4,
        }
    ):
        raise SnapshotRuntimeError("snapshot index không khớp model/config đã pin")
    outputs = manifest.get("output_sha256")
    if not isinstance(outputs, dict) or not outputs:
        raise SnapshotRuntimeError("index manifest thiếu output hashes")
    actual = _hash_tree(root)
    if actual != outputs:
        raise SnapshotRuntimeError("output files hoặc hash index không khớp manifest")
    if not set(_OUTPUT_FILES) <= set(outputs) or not any(
        name.startswith("bm25/") for name in outputs
    ):
        raise SnapshotRuntimeError("snapshot index thiếu dữ liệu corpus hoặc native BM25")
    articles = _read_jsonl_bytes((root / "articles.jsonl").read_bytes(), "index articles.jsonl")
    units = _read_jsonl_bytes((root / "units.jsonl").read_bytes(), "index units.jsonl")
    edges = _read_jsonl_bytes((root / "edges.jsonl").read_bytes(), "index edges.jsonl")
    article_map, unit_map, edge_map = _validate_corpus(articles, units, edges)
    documents = _read_jsonl_bytes((root / "documents.jsonl").read_bytes(), "index documents.jsonl")
    embeddings = np.load(root / "embeddings.npy", mmap_mode="r", allow_pickle=False)
    if (
        embeddings.dtype != np.float32
        or embeddings.ndim != 2
        or embeddings.shape != (len(documents), _ENCODER_DIMENSION)
        or not np.isfinite(embeddings).all()
    ):
        raise SnapshotRuntimeError(
            "embedding matrix sai shape, dtype hoặc chứa giá trị không hữu hạn"
        )
    seen_rows = set()
    seen_ids = set()
    for row_id, row in enumerate(documents):
        key = (row.get("system"), row.get("evidence_id"))
        if (
            row.get("row_id") != row_id
            or type(row.get("row_id")) is not int
            or key in seen_ids
            or row.get("system") not in {"B0", "C1"}
            or row.get("article_key") not in article_map
            or not isinstance(row.get("text"), str)
            or not row["text"]
            or row.get("text_sha256") != _sha256_bytes(row["text"].encode("utf-8"))
        ):
            raise SnapshotRuntimeError("documents mapping sai schema hoặc hash text")
        expected_mapping = _sha256_bytes(
            _canonical_json(
                {
                    field: row.get(field)
                    for field in (
                        "row_id",
                        "system",
                        "evidence_id",
                        "article_key",
                        "unit_id",
                        "source_entity_id",
                        "word_start",
                        "word_end",
                        "total_words",
                    )
                }
            )
        )
        if row.get("mapping_sha256") != expected_mapping:
            raise SnapshotRuntimeError("documents mapping hash không khớp")
        if row["system"] == "B0":
            if row.get("source_entity_id") != row["article_key"] or row.get("unit_id") is not None:
                raise SnapshotRuntimeError("B0 document mapping sai entity")
        elif row.get("unit_id") not in unit_map or row.get("source_entity_id") != row.get(
            "unit_id"
        ):
            raise SnapshotRuntimeError("C1 document mapping sai unit")
        seen_rows.add(row_id)
        seen_ids.add(key)
    if seen_rows != set(range(len(documents))):
        raise SnapshotRuntimeError("documents có row mapping thiếu")
    expected_rows_hash = _sha256_bytes(
        _canonical_json(
            [
                {
                    "row_id": row["row_id"],
                    "text_sha256": row["text_sha256"],
                    "mapping_sha256": row["mapping_sha256"],
                }
                for row in documents
            ]
        )
    )
    if expected_rows_hash != dense.get("rows_text_mapping_sha256"):
        raise SnapshotRuntimeError("dense row text/mapping hash không khớp manifest")
    sparse = {}
    for system in ("B0", "C1"):
        sparse[system] = bm25s.BM25.load(
            root / "bm25" / system, mmap=True, load_corpus=False, show_progress=False
        )
        if sparse[system].scores["num_docs"] != sum(row["system"] == system for row in documents):
            raise SnapshotRuntimeError("BM25 document count không khớp corpus view")
    return manifest, article_map, unit_map, edge_map, documents, embeddings, sparse


def _default_reranker():
    global _DEFAULT_RERANKER
    if _DEFAULT_RERANKER is None:
        _DEFAULT_RERANKER = B0Reranker(max_length=1024, batch_size=4)
    return _DEFAULT_RERANKER


def _default_generator():
    global _DEFAULT_GENERATOR
    if _DEFAULT_GENERATOR is None:
        _DEFAULT_GENERATOR = Qwen3AWQGenerator()
    return _DEFAULT_GENERATOR


def _channel_hits(channel: str, scores: dict[int, float], documents: list[dict]) -> list[dict]:
    best_by_source = {}
    for row_id, score in scores.items():
        source_id = documents[row_id]["source_entity_id"]
        current = best_by_source.get(source_id)
        if current is None or score > current[0]:
            best_by_source[source_id] = (score, row_id)
    ordered = sorted(best_by_source.items(), key=lambda item: (-item[1][0], item[0]))[:_MAX_POOL]
    return [
        {
            "channel": channel,
            "rank": rank,
            "row_id": row_id,
            "unit_id": documents[row_id]["evidence_id"],
            "source_entity_id": source_id,
            "score": float(score),
        }
        for rank, (source_id, (score, row_id)) in enumerate(ordered, start=1)
    ]


def _exact_article_keys(question: str, articles: dict) -> list[str]:
    refs = re.findall(r"\bđiều\s+([0-9]+[a-zđ]?)\b", question.casefold())
    if not refs:
        return []
    compact_question = re.sub(r"\s+", "", question.casefold())
    selected = []
    for reference in refs:
        matches = [
            row
            for row in articles.values()
            if row["article_id"].casefold() == reference
            and re.sub(r"\s+", "", row["law_id"].casefold()) in compact_question
        ]
        if not matches:
            matches = [
                row for row in articles.values() if row["article_id"].casefold() == reference
            ]
        if len(matches) == 1:
            selected.append(matches[0]["article_key"])
    return list(dict.fromkeys(selected))


def _validate_reranked(rows: object, expected: list[dict]) -> list[dict]:
    if not isinstance(rows, list) or len(rows) != len(expected):
        raise SnapshotRuntimeError("reranker thiếu hoặc thêm window")
    expected_by_id = {row["evidence_id"]: row for row in expected}
    seen = set()
    result = []
    for row in rows:
        if not isinstance(row, dict):
            raise SnapshotRuntimeError("reranker trả row không hợp lệ")
        evidence_id = row.get("unit_id")
        source_id = row.get("source_entity_id")
        original = expected_by_id.get(evidence_id)
        if (
            original is None
            or evidence_id in seen
            or source_id != original["source_entity_id"]
            or row.get("text") != original["text"]
        ):
            raise SnapshotRuntimeError("reranker làm sai mapping window/corpus")
        score = row.get("reranker_score", 0.0)
        if (
            isinstance(score, bool)
            or not isinstance(score, (int, float))
            or not math.isfinite(score)
        ):
            raise SnapshotRuntimeError("reranker_score không hữu hạn")
        result.append({**original, "reranker_score": float(score)})
        seen.add(evidence_id)
    return result


class SnapshotPipeline:
    """Chạy retrieval/context/generation snapshot với cùng output contract B0/C1."""

    def __init__(
        self,
        index_dir: str | Path,
        system: str,
        context_token_budget: int = 4096,
        dense_encoder=None,
        reranker=None,
        generator=None,
        graph_expansion: bool = True,
        b0_priority: bool = True,
    ):
        if system not in {"B0", "C1"}:
            raise SnapshotRuntimeError("system phải là B0 hoặc C1")
        # Công tắc ablation chỉ có nghĩa với đúng hệ thống sở hữu thành phần đó.
        if type(graph_expansion) is not bool or type(b0_priority) is not bool:
            raise SnapshotRuntimeError("graph_expansion và b0_priority phải là bool")
        if system == "B0" and not graph_expansion:
            raise SnapshotRuntimeError("graph_expansion chỉ áp dụng cho C1")
        if system == "C1" and not b0_priority:
            raise SnapshotRuntimeError("b0_priority chỉ áp dụng cho B0")
        self.graph_expansion = graph_expansion
        self.b0_priority = b0_priority
        if type(context_token_budget) is not int or context_token_budget <= 0:
            raise SnapshotRuntimeError("context_token_budget phải là số nguyên dương")
        (
            self.index_manifest,
            self.articles,
            self.units,
            self.edges,
            self.documents,
            self.embeddings,
            self.bm25,
        ) = _load_index(index_dir)
        self.index_dir = Path(index_dir)
        self.system = system
        self.context_token_budget = context_token_budget
        self.encoder = dense_encoder if dense_encoder is not None else _load_default_encoder()
        if getattr(self.encoder, "max_seq_length", None) != _ENCODER_MAX_LENGTH:
            raise SnapshotRuntimeError("runtime encoder max_seq_length phải bằng 8192")
        self.reranker = reranker if reranker is not None else _default_reranker()
        self.generator = generator if generator is not None else _default_generator()
        self.documents_by_source = defaultdict(list)
        self.documents_by_row = {}
        self.references_by_source = defaultdict(list)
        self.children_by_parent = defaultdict(list)
        for unit in self.units.values():
            if unit["parent_unit_id"] is not None:
                self.children_by_parent[unit["parent_unit_id"]].append(unit)
        for row in self.documents:
            self.documents_by_source[row["source_entity_id"]].append(row)
            self.documents_by_row[row["row_id"]] = row
        for edge in self.edges.values():
            if edge["edge_type"] == "REFERENCES":
                source = self.units[edge["source_unit_id"]]
                while source is not None:
                    self.references_by_source[source["unit_id"]].append(edge)
                    source = self.units.get(source["parent_unit_id"])
        for values in self.references_by_source.values():
            values.sort(key=lambda row: row["edge_id"])
        self.last_receipt = {}
        self._context_source_by_id = {}
        self._reference_targets = defaultdict(list)
        self._current_trace = {"pre_rerank": [], "post_rerank": [], "context": []}
        self._stage_timings = {}

    def _expand_reference_pool(self, seeds, exact_hits):
        """Bổ sung target bằng cách thay đuôi pool, giữ seed và nhóm đã nhận."""
        pool = list(seeds)
        admitted = set(pool)
        protected = {row["source_entity_id"] for row in exact_hits}
        if pool:
            protected.add(pool[0])
        queue = deque((source_id, 0) for source_id in pool)
        examined_nodes = set(pool)
        visited = set()
        self._reference_targets = defaultdict(list)
        trace = {
            "edges_examined": 0,
            "nodes_visited": len(examined_nodes),
            "expanded_unit_ids": [],
            "replaced_seed_ids": [],
        }
        while queue and trace["edges_examined"] < _MAX_GRAPH_EDGES:
            source_id, depth = queue.popleft()
            if (
                source_id not in admitted
                or depth >= _MAX_REFERENCE_HOPS
                or (source_id, depth) in visited
            ):
                continue
            visited.add((source_id, depth))
            for edge in self.references_by_source.get(source_id, []):
                if trace["edges_examined"] >= _MAX_GRAPH_EDGES:
                    break
                trace["edges_examined"] += 1
                target = edge["target_unit_id"]
                if target not in examined_nodes:
                    if len(examined_nodes) >= _MAX_GRAPH_NODES:
                        continue
                    examined_nodes.add(target)
                if target == source_id or target not in self.documents_by_source:
                    continue
                if target not in admitted:
                    if len(pool) >= _MAX_POOL:
                        removable = next(
                            (
                                value
                                for value in reversed(pool)
                                if value not in protected and value != source_id
                            ),
                            None,
                        )
                        if removable is None:
                            continue
                        pool.remove(removable)
                        admitted.remove(removable)
                        trace["replaced_seed_ids"].append(removable)
                    pool.append(target)
                    admitted.add(target)
                    trace["expanded_unit_ids"].append(target)
                protected.update((source_id, target))
                if target not in self._reference_targets[source_id]:
                    self._reference_targets[source_id].append(target)
                queue.append((target, depth + 1))
        trace["nodes_visited"] = len(examined_nodes)
        return pool, trace

    def _retrieve_details(self, question: str) -> tuple[dict, list[dict], dict]:
        self._context_source_by_id = {}
        self._current_trace = {"pre_rerank": [], "post_rerank": [], "context": []}
        self._stage_timings = {}
        retrieval_started = time.perf_counter()
        if not isinstance(question, str) or not question.strip():
            raise SnapshotRuntimeError("question phải là chuỗi không rỗng")
        document_rows = [row for row in self.documents if row["system"] == self.system]
        allowed_ids = {row["row_id"] for row in document_rows}
        if not allowed_ids:
            raise SnapshotRuntimeError(f"index không có documents cho {self.system}")
        tokenizer = getattr(self.encoder, "tokenizer", None)
        if not callable(getattr(tokenizer, "encode", None)):
            raise SnapshotRuntimeError("runtime encoder thiếu tokenizer")
        if len(_token_ids(tokenizer, question, special=True)) > _ENCODER_MAX_LENGTH:
            raise SnapshotRuntimeError("question vượt max_seq_length của BGE-M3")
        try:
            query_vector = np.asarray(
                self.encoder.encode(
                    [question],
                    show_progress_bar=False,
                    convert_to_numpy=True,
                    normalize_embeddings=True,
                ),
                dtype=np.float32,
            )
        except (TypeError, ValueError, RuntimeError) as error:
            raise SnapshotRuntimeError("BGE-M3 query encode thất bại") from error
        if query_vector.shape != (1, _ENCODER_DIMENSION) or not np.isfinite(query_vector).all():
            raise SnapshotRuntimeError("BGE-M3 query embedding sai shape hoặc không hữu hạn")
        query_norm = np.linalg.norm(query_vector[0])
        if query_norm <= 0:
            raise SnapshotRuntimeError("BGE-M3 query embedding rỗng")
        query_vector[0] /= query_norm
        scores = self.embeddings[[row["row_id"] for row in document_rows]] @ query_vector[0]
        dense_scores = {
            row["row_id"]: float(score)
            for row, score in zip(document_rows, scores, strict=True)
            if math.isfinite(float(score))
        }
        dense_hits = _channel_hits("dense", dense_scores, self.documents)

        tokenized = bm25s.tokenize(
            [question],
            lower=_TOKENIZER["lower"],
            token_pattern=_TOKENIZER["token_pattern"],
            stopwords=_TOKENIZER["stopwords"],
            show_progress=False,
            return_ids=False,
        )
        terms = tokenized[0]
        bm25_scores = {}
        if terms:
            values = self.bm25[self.system].get_scores(terms)
            bm25_scores = {
                row["row_id"]: float(values[index])
                for index, row in enumerate(document_rows)
                if math.isfinite(float(values[index])) and values[index] > 0
            }
        bm25_hits = _channel_hits("bm25", bm25_scores, self.documents)

        exact_sources = _exact_article_keys(question, self.articles)
        exact_scores = {}
        for source in exact_sources:
            if self.system == "B0":
                exact_scores[source] = next(
                    row["row_id"] for row in document_rows if row["source_entity_id"] == source
                )
            else:
                root = next(
                    (
                        row
                        for row in self.units.values()
                        if row["article_key"] == source and row["kind"] == "ARTICLE"
                    ),
                    None,
                )
                if root is not None and root["unit_id"] in self.documents_by_source:
                    exact_scores[root["unit_id"]] = self.documents_by_source[root["unit_id"]][0][
                        "row_id"
                    ]
        exact_hits = []
        for rank, (source_id, row_id) in enumerate(exact_scores.items(), start=1):
            exact_hits.append(
                {
                    "channel": "exact_reference",
                    "rank": rank,
                    "row_id": row_id,
                    "unit_id": self.documents[row_id]["evidence_id"],
                    "source_entity_id": source_id
                    if self.system == "B0"
                    else self.documents[row_id]["source_entity_id"],
                    "score": float(len(exact_scores) - rank + 1),
                }
            )
        fused = weighted_rrf(exact_hits, dense_hits, bm25_hits, weights=(3, 2, 1), limit=_MAX_POOL)
        candidate_ids = [row["source_entity_id"] for row in fused]
        self._current_trace["pre_rerank"] = list(
            dict.fromkeys(
                self.documents_by_source[source_id][0]["article_key"] for source_id in candidate_ids
            )
        )
        self._stage_timings["retrieval_seconds"] = time.perf_counter() - retrieval_started
        graph_started = time.perf_counter()
        graph_trace = {
            "edges_examined": 0,
            "nodes_visited": len(set(candidate_ids)),
            "expanded_unit_ids": [],
        }
        self._reference_targets = defaultdict(list)
        if self.system == "C1" and self.graph_expansion:
            candidate_ids, graph_trace = self._expand_reference_pool(candidate_ids, exact_hits)
        graph_trace["pool_article_keys"] = list(
            dict.fromkeys(
                self.documents_by_source[source_id][0]["article_key"] for source_id in candidate_ids
            )
        )
        graph_trace["pool_is_ranked"] = False
        self._stage_timings["graph_seconds"] = time.perf_counter() - graph_started

        pool_docs = []
        for source_id in candidate_ids:
            pool_docs.extend(self.documents_by_source.get(source_id, []))
        if len({row["source_entity_id"] for row in pool_docs}) > _MAX_POOL:
            raise SnapshotRuntimeError("pre-rerank source entity budget vượt 100")
        rerank_input = [
            {
                "unit_id": row["evidence_id"],
                "source_entity_id": row["source_entity_id"],
                "text": row["text"],
            }
            for row in pool_docs
        ]
        rerank_started = time.perf_counter()
        reranked = _validate_reranked(self.reranker.rerank(question, rerank_input), pool_docs)
        self._stage_timings["rerank_seconds"] = time.perf_counter() - rerank_started
        post_article_keys = list(
            dict.fromkeys(
                row["article_key"] for row in reranked if row["article_key"] in self.articles
            )
        )
        self._current_trace["post_rerank"] = post_article_keys
        context_started = time.perf_counter()
        if self.system == "B0":
            evidence_rows, context_receipt = self._select_b0_context(
                question, reranked, exact_hits, dense_hits
            )
        else:
            evidence_rows, context_receipt = self._select_c1_context(question, reranked)
        context_article_keys = list(
            dict.fromkeys(
                self._context_source_by_id[row["evidence_id"]]["article_key"]
                for row in evidence_rows
            )
        )
        self._current_trace["context"] = context_article_keys
        trace = self._current_trace
        self._stage_timings["context_seconds"] = time.perf_counter() - context_started
        details = {
            "channels": {
                "exact_reference": exact_hits,
                "dense": dense_hits,
                "bm25": bm25_hits,
            },
            "fused_candidates": fused,
            "reranked_window_count": len(reranked),
            "graph": graph_trace,
            "context_selection": context_receipt,
            "pre_rerank_checkpoint": "RRF_SEEDS_BEFORE_GRAPH_EXPANSION",
            "variant": {"graph_expansion": self.graph_expansion, "b0_priority": self.b0_priority},
        }
        return trace, evidence_rows, details

    def _count_tokens(self, question: str, evidence: list[dict]) -> int:
        context = validate_generator_context(
            {
                "schema_version": 1,
                "system": self.system,
                "task_mode": "SNAPSHOT_QA",
                "question": question,
                "evidence": evidence,
            }
        )
        counter = getattr(self.generator, "count_evidence_tokens", None)
        if not callable(counter):
            raise SnapshotRuntimeError("generator thiếu bộ đếm rendered evidence token")
        value = counter(context)
        if type(value) is not int or value < 0:
            raise SnapshotRuntimeError("generator trả evidence token count không hợp lệ")
        return value

    def _evidence_row(self, document: dict) -> dict:
        self._context_source_by_id[document["evidence_id"]] = document
        return {"evidence_id": document["evidence_id"], "text": document["text"]}

    def _select_b0_context(self, question, ranked, exact_hits, dense_hits):
        best_score = {}
        for row in ranked:
            best_score[row["source_entity_id"]] = max(
                row["reranker_score"], best_score.get(row["source_entity_id"], -math.inf)
            )
        priority_ids = [
            row["source_entity_id"]
            for row in exact_hits
            if self.b0_priority and row["source_entity_id"] in best_score
        ]
        if self.b0_priority and dense_hits:
            dense_top = dense_hits[0]["source_entity_id"]
            if dense_top in best_score and best_score[dense_top] > 0:
                priority_ids.append(dense_top)
        priority_ids = list(dict.fromkeys(priority_ids))
        priority = {source_id: rank for rank, source_id in enumerate(priority_ids)}
        ordered = sorted(
            ranked,
            key=lambda row: (
                priority.get(row["source_entity_id"], len(priority)),
                -row["reranker_score"],
                row["source_entity_id"],
                row["evidence_id"],
            ),
        )
        selected = []
        selected_rows = []
        omissions = []
        for row in ordered:
            same_source = [
                item
                for item in selected_rows
                if item["source_entity_id"] == row["source_entity_id"]
            ]
            covered_end = row["word_start"]
            for item in sorted(same_source, key=lambda item: item["word_start"]):
                if item["word_start"] <= covered_end:
                    covered_end = max(covered_end, item["word_end"])
            if covered_end >= row["word_end"]:
                omissions.append({"evidence_id": row["evidence_id"], "reason": "DUPLICATE_SPAN"})
                continue
            candidate = [*selected, self._evidence_row(row)]
            token_count = self._count_tokens(question, candidate)
            if token_count > self.context_token_budget:
                omissions.append({"evidence_id": row["evidence_id"], "reason": "OVER_BUDGET"})
                continue
            selected = candidate
            selected_rows.append(row)
        token_count = self._count_tokens(question, selected) if selected else 0
        return selected, {
            "policy": (
                "EXACT_THEN_POSITIVE_DENSE_TOP_THEN_RERANKED_WINDOW_PACKING_V1"
                if self.b0_priority
                else "RERANKED_WINDOW_PACKING_V1"
            ),
            "priority_source_ids": priority_ids,
            "selected_window_ids": [row["evidence_id"] for row in selected_rows],
            "omitted_windows": omissions,
            "token_count": token_count,
            "token_budget": self.context_token_budget,
        }

    def _unit_ancestors(self, unit_id: str) -> list[dict]:
        chain = []
        current = self.units[unit_id]
        while current["parent_unit_id"] is not None:
            current = self.units[current["parent_unit_id"]]
            chain.append(current)
        return list(reversed(chain))

    def _reference_group(self, unit_id: str, depth: int, visited: set[str]) -> list[dict]:
        if depth >= _MAX_REFERENCE_HOPS:
            return []
        rows = []
        for target_id in self._reference_targets.get(unit_id, []):
            if target_id in visited:
                continue
            visited.add(target_id)
            target = self.units[target_id]
            rows.append(target)
            rows.extend(self._reference_group(target_id, depth + 1, visited))
        return rows

    def _unit_context_rows(self, unit):
        """Giữ phần dẫn nhập của ancestor và nguyên văn unit đang chọn."""
        documents = []
        for ancestor in self._unit_ancestors(unit["unit_id"]):
            children = self.children_by_parent[ancestor["unit_id"]]
            end = min(child["start"] for child in children)
            text = self.articles[ancestor["article_key"]]["text"][ancestor["start"] : end]
            if text.strip():
                documents.append(
                    {
                        **ancestor,
                        "end": end,
                        "text": text,
                        "evidence_id": f"{ancestor['unit_id']}::chapeau:{ancestor['start']}:{end}",
                    }
                )
        documents.append({**unit, "evidence_id": unit["unit_id"]})
        return [self._evidence_row(row) for row in documents]

    def _without_contained_spans(self, rows):
        result = {}
        for evidence_id, row in rows.items():
            source = self._context_source_by_id[evidence_id]
            covered = False
            for other_id in rows:
                if other_id == evidence_id:
                    continue
                other = self._context_source_by_id[other_id]
                if (
                    source["article_key"] == other["article_key"]
                    and other["start"] <= source["start"] < source["end"] <= other["end"]
                    and (
                        other["start"] < source["start"]
                        or source["end"] < other["end"]
                        or other_id < evidence_id
                    )
                ):
                    covered = True
                    break
            if not covered:
                result[evidence_id] = row
        return result

    def _select_c1_context(self, question, ranked):
        selected_by_id = {}
        omissions = []
        for row in ranked:
            unit = self.units[row["unit_id"]]
            group_units = [unit]
            group_units.extend(self._reference_group(unit["unit_id"], 0, {unit["unit_id"]}))
            group = {}
            for group_unit in group_units:
                for evidence in self._unit_context_rows(group_unit):
                    group[evidence["evidence_id"]] = evidence
            additions = [value for key, value in group.items() if key not in selected_by_id]
            candidate_map = self._without_contained_spans(
                {**selected_by_id, **{row["evidence_id"]: row for row in additions}}
            )
            candidate_rows = list(candidate_map.values())
            token_count = self._count_tokens(question, candidate_rows) if candidate_rows else 0
            if token_count > self.context_token_budget:
                omissions.append(
                    {"unit_id": unit["unit_id"], "reason": "MANDATORY_GROUP_OVER_BUDGET"}
                )
                continue
            selected_by_id = candidate_map
        selected = list(selected_by_id.values())
        token_count = self._count_tokens(question, selected) if selected else 0
        return selected, {
            "policy": "STRUCTURAL_ANCESTOR_AND_REFERENCED_TARGET_GROUPS_V1",
            "selected_evidence_ids": [row["evidence_id"] for row in selected],
            "omitted_groups": omissions,
            "token_count": token_count,
            "token_budget": self.context_token_budget,
        }

    def retrieve(self, question: str) -> dict:
        """Trả checkpoint article keys trước/sau rerank và nội dung context."""
        trace, _evidence, details = self._retrieve_details(question)
        self._last_retrieval_details = details
        return trace

    def _prediction(
        self,
        query_id,
        *,
        run_status,
        abstained,
        answer,
        explanation,
        citations,
        retrieval,
        latency_seconds,
        reason_code,
    ):
        result = {
            "query_id": query_id,
            "system": self.system,
            "task_mode": "SNAPSHOT_QA",
            "run_status": run_status,
            "abstained": abstained,
            "answer": answer,
            "explanation": explanation,
            "citations": citations,
            "retrieval": retrieval,
            "latency_seconds": latency_seconds,
            "reason_code": reason_code,
        }
        if set(result) != _PREDICTION_FIELDS:
            raise AssertionError("runtime prediction không khớp scorer schema")
        return result

    def run(self, queryrecord: dict) -> dict:
        """Chạy một record input-only; model/trace metadata nằm riêng trong last_receipt."""
        fields = {"query_id", "question", "task_mode"}
        if not isinstance(queryrecord, dict) or set(queryrecord) != fields:
            raise SnapshotRuntimeError("queryrecord phải có đúng query_id, question, task_mode")
        query_id = queryrecord["query_id"]
        question = queryrecord["question"]
        if (
            not isinstance(query_id, str)
            or not query_id.strip()
            or not isinstance(question, str)
            or not question.strip()
        ):
            raise SnapshotRuntimeError("query_id/question không hợp lệ")
        if queryrecord["task_mode"] != "SNAPSHOT_QA":
            raise SnapshotRuntimeError("task_mode phải là SNAPSHOT_QA")
        started = time.perf_counter()
        trace = {"pre_rerank": [], "post_rerank": [], "context": []}
        evidence = []
        details = {}
        repair_attempts = 0
        mechanical_scope = "JSON_SCHEMA_EVIDENCE_IDS_CORPUS_CITATIONS"
        try:
            trace, evidence, details = self._retrieve_details(question)
            if not evidence:
                elapsed = time.perf_counter() - started
                prediction = self._prediction(
                    query_id,
                    run_status="COMPLETED",
                    abstained=True,
                    answer="",
                    explanation="",
                    citations=[],
                    retrieval=trace,
                    latency_seconds=elapsed,
                    reason_code="NO_EVIDENCE_WITHIN_CONTEXT_BUDGET",
                )
                self.last_receipt = self._make_receipt(
                    query_id, details, repair_attempts, mechanical_scope
                )
                return prediction
            context = validate_generator_context(
                {
                    "schema_version": 1,
                    "system": self.system,
                    "task_mode": "SNAPSHOT_QA",
                    "question": question,
                    "evidence": evidence,
                }
            )
            generation_started = time.perf_counter()
            raw = self.generator.generate(context)
            self._stage_timings["generation_seconds"] = time.perf_counter() - generation_started
            try:
                parsed = decode_snapshot_output(raw, [row["evidence_id"] for row in evidence])
            except SnapshotGenerationError as error:
                if self.system != "C1":
                    raise
                repair_attempts = 1
                repair_started = time.perf_counter()
                raw = self.generator.generate(
                    context, repair_feedback={"mechanical_error": str(error)}
                )
                self._stage_timings["repair_seconds"] = time.perf_counter() - repair_started
                parsed = decode_snapshot_output(raw, [row["evidence_id"] for row in evidence])
            evidence_by_id = self._context_source_by_id
            citations = []
            for evidence_id in parsed["evidence_ids"]:
                document = evidence_by_id.get(evidence_id)
                if document is None:
                    raise SnapshotGenerationError("evidence ID không nối tới document index")
                article = self.articles[document["article_key"]]
                citation = {
                    "evidence_id": evidence_id,
                    "article_key": document["article_key"],
                    "unit_id": document["unit_id"],
                    "locator": article["source"]["locator"],
                    "source_path": article["source"]["path"],
                    "source_sha256": article["source"]["sha256"],
                }
                citations.append(citation)
            elapsed = time.perf_counter() - started
            prediction = self._prediction(
                query_id,
                run_status="COMPLETED",
                abstained=parsed["abstained"],
                answer=parsed["answer"],
                explanation=parsed["explanation"],
                citations=citations,
                retrieval=trace,
                latency_seconds=elapsed,
                reason_code=None,
            )
            self.last_receipt = self._make_receipt(
                query_id, details, repair_attempts, mechanical_scope
            )
            return prediction
        except TimeoutError as error:
            reason = "GENERATOR_TIMEOUT"
            failure = error
        except SnapshotGenerationError as error:
            reason = "INVALID_GENERATOR_OUTPUT"
            failure = error
        except (SnapshotRuntimeError, ValueError, RuntimeError, OSError, ImportError) as error:
            reason = "RUNTIME_FAILURE"
            failure = error
        except (TypeError, AttributeError, KeyError) as error:
            reason = "GENERATOR_FAILURE"
            failure = error
        elapsed = time.perf_counter() - started
        trace = self._current_trace
        self.last_receipt = self._make_receipt(query_id, details, repair_attempts, mechanical_scope)
        self.last_receipt["failure"] = {
            "exception_type": type(failure).__name__,
            "traceback": "".join(traceback.format_exception(failure)),
        }
        return self._prediction(
            query_id,
            run_status="RUN_FAILURE",
            abstained=True,
            answer="",
            explanation="",
            citations=[],
            retrieval=trace,
            latency_seconds=elapsed,
            reason_code=reason,
        )

    def _make_receipt(self, query_id, details, repair_attempts, mechanical_scope):
        return {
            "query_id": query_id,
            "system": self.system,
            "task_mode": "SNAPSHOT_QA",
            "snapshot_id": self.index_manifest["snapshot_id"],
            "index_manifest_sha256": _sha256_bytes(
                (self.index_dir / "index_manifest.json").read_bytes()
            ),
            "context_token_budget": self.context_token_budget,
            "models": {
                "dense": {"name": _ENCODER_NAME, "revision": _ENCODER_REVISION},
                "reranker": getattr(
                    self.reranker,
                    "model_info",
                    {
                        "name": _RERANKER_NAME,
                        "revision": _RERANKER_REVISION,
                        "max_length": 1024,
                        "batch_size": 4,
                    },
                ),
                "generator": {
                    **getattr(self.generator, "model_info", {"name": "injected_fixture"}),
                    "output_format": "SNAPSHOT_QA_SHORT_ANSWER_V1",
                },
            },
            "trace": details,
            "stage_timings": dict(self._stage_timings),
            "mechanical_verification": {
                "scope": mechanical_scope,
                "nli_certified": False,
                "normative_answer_verified": False,
                "repair_attempts": repair_attempts,
            },
        }


def _load_queries(path: Path, *, expected_sha256: str | None = None):
    if path.is_symlink() or not path.is_file():
        raise SnapshotRuntimeError("queries input không phải file thường")
    try:
        with path.open("rb") as stream:
            raw = stream.read()
    except OSError as error:
        raise SnapshotRuntimeError("không đọc được queries input") from error
    if expected_sha256 is not None and _sha256_bytes(raw) != expected_sha256:
        raise SnapshotRuntimeError("queries khác hash đã khóa trong index")
    manifest_path = path.parent / "manifest.json"
    if manifest_path.is_file():
        manifest = _read_json_file(manifest_path, "dataset manifest")
        if manifest.get("schema_version") == 2:
            declared = _runtime_file_record(manifest, "queries.jsonl")
            if path.name != declared["path"] or _sha256_bytes(raw) != declared["sha256"]:
                raise SnapshotRuntimeError("queries khác hash đã khóa trong cohort")
    return _read_jsonl_bytes(raw, "queries input")


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="command", required=True)
    build_parser = subparsers.add_parser("build-index", help="dựng index snapshot mới")
    build_parser.add_argument("dataset_dir", type=Path)
    build_parser.add_argument("output_dir", type=Path)
    run_parser = subparsers.add_parser("run", help="chạy input queries SNAPSHOT_QA")
    run_parser.add_argument("index_dir", type=Path)
    run_parser.add_argument("queries_jsonl", type=Path)
    run_parser.add_argument("predictions_jsonl", type=Path)
    run_parser.add_argument("--system", choices=("B0", "C1"), required=True)
    run_parser.add_argument("--receipt", type=Path)
    run_parser.add_argument("--context-token-budget", type=int, default=4096)
    args = parser.parse_args(argv)
    try:
        if args.command == "build-index":
            result = build_snapshot_indexes(args.dataset_dir, args.output_dir)
            print(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False))
            return
        receipt_path = args.receipt or args.predictions_jsonl.with_suffix(".receipt.jsonl")
        if args.predictions_jsonl.exists() or args.predictions_jsonl.is_symlink():
            raise SnapshotRuntimeError("predictions_jsonl phải là file mới")
        if receipt_path.exists() or receipt_path.is_symlink():
            raise SnapshotRuntimeError("receipt phải là file mới")
        index_manifest = _read_json_file(args.index_dir / "index_manifest.json", "index manifest")
        query_input = index_manifest.get("inputs", {}).get("runtime_files", {}).get("queries.jsonl")
        queries = _load_queries(
            args.queries_jsonl, expected_sha256=query_input["sha256"] if query_input else None
        )
        pipeline = SnapshotPipeline(
            args.index_dir, args.system, context_token_budget=args.context_token_budget
        )
        args.predictions_jsonl.parent.mkdir(parents=True, exist_ok=True)
        receipt_path.parent.mkdir(parents=True, exist_ok=True)
        with (
            args.predictions_jsonl.open("x", encoding="utf-8", newline="\n") as predictions,
            receipt_path.open("x", encoding="utf-8", newline="\n") as receipts,
        ):
            for query in queries:
                prediction = pipeline.run(query)
                predictions.write(
                    json.dumps(prediction, ensure_ascii=False, allow_nan=False) + "\n"
                )
                receipts.write(
                    json.dumps(pipeline.last_receipt, ensure_ascii=False, allow_nan=False) + "\n"
                )
    except (SnapshotRuntimeError, OSError, ValueError, ImportError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
