"""Dựng embedding index dense bằng BAAI/bge-m3."""

from __future__ import annotations

import argparse
import hashlib
import re
import tempfile
from collections import defaultdict, deque
from pathlib import Path

import numpy as np

from labor_law_rag.indexing.metadata import (
    MetadataIndexError,
    _atomic_write,
    _file_hashes,
    _json,
    _load_index_metadata,
    _load_units,
    _load_verified_run,
    _publish_index,
    _read_json,
    _sha256,
    _validate_namespace,
)

_MODEL_NAME = "BAAI/bge-m3"
_WINDOW_OVERLAP = 256
_MAX_BATCH_SIZE = 128
_ATTENTION_BUDGET = 16 * 4096**2
_REVISION = re.compile(r"^[0-9a-f]{40}$")


class DenseIndexError(MetadataIndexError):
    """Lỗi input, lineage hoặc artifact khi dựng dense index."""


def _resolve_model_revision() -> str:
    from huggingface_hub import model_info

    revision = model_info(_MODEL_NAME).sha
    if not isinstance(revision, str) or not _REVISION.fullmatch(revision):
        raise DenseIndexError("không xác định được commit SHA của BAAI/bge-m3")
    return revision


def _load_model(revision: str):
    from sentence_transformers import SentenceTransformer

    return SentenceTransformer(_MODEL_NAME, revision=revision)


def _token_count(tokenizer, text: str) -> int:
    return len(tokenizer.encode(text, add_special_tokens=True))


def _length_sorted_batches(token_lengths: list[int]) -> list[list[int]]:
    """Gom chuỗi gần độ dài để giảm padding và giới hạn attention mỗi batch."""
    order = sorted(range(len(token_lengths)), key=lambda index: (token_lengths[index], index))
    batches: list[list[int]] = []
    batch: list[int] = []
    batch_max_length = 0
    for index in order:
        next_max_length = max(batch_max_length, token_lengths[index])
        max_batch_size = max(
            1,
            min(_MAX_BATCH_SIZE, _ATTENTION_BUDGET // (next_max_length**2)),
        )
        if batch and len(batch) >= max_batch_size:
            batches.append(batch)
            batch = []
            batch_max_length = 0
        batch.append(index)
        batch_max_length = max(batch_max_length, token_lengths[index])
    if batch:
        batches.append(batch)
    return batches


def _unit_windows(unit: dict, tokenizer, max_seq_length: int) -> list[str]:
    text = unit["retrieval_text"]
    prefix = f"{unit['context_header']}\n[TEXT] "
    if not text.startswith(prefix):
        raise DenseIndexError(f"retrieval_text không khớp context_header: {unit['unit_id']}")
    if _token_count(tokenizer, text) <= max_seq_length:
        return [text]

    body_ids = tokenizer.encode(text[len(prefix) :], add_special_tokens=False)
    prefix_ids = tokenizer.encode(prefix, add_special_tokens=False)
    capacity = max_seq_length - tokenizer.num_special_tokens_to_add(pair=False) - len(prefix_ids)
    if capacity <= _WINDOW_OVERLAP:
        raise DenseIndexError(f"context_header quá dài để chia cửa sổ: {unit['unit_id']}")

    windows = []
    start = 0
    while start < len(body_ids):
        end = min(start + capacity, len(body_ids))
        while end > start:
            body = tokenizer.decode(
                body_ids[start:end], skip_special_tokens=True, clean_up_tokenization_spaces=False
            )
            window = prefix + body
            if _token_count(tokenizer, window) <= max_seq_length:
                break
            end -= max(1, _token_count(tokenizer, window) - max_seq_length)
        if end <= start:
            raise DenseIndexError(f"không thể tạo cửa sổ dense hợp lệ: {unit['unit_id']}")
        windows.append(window)
        if end == len(body_ids):
            break
        start = end - _WINDOW_OVERLAP
    return windows


def _encode_texts(model, texts: list[str]) -> tuple[np.ndarray | None, set[int]]:
    """Mã hóa các cửa sổ theo giới hạn batch và chuẩn hóa từng vector L2."""
    token_lengths = [_token_count(model.tokenizer, text) for text in texts]
    batches = deque(_length_sorted_batches(token_lengths))
    vectors: np.ndarray | None = None
    encoded_count = 0
    batch_sizes_used: set[int] = set()
    while batches:
        batch = batches.popleft()
        try:
            batch_vectors = np.asarray(
                model.encode(
                    [texts[index] for index in batch],
                    batch_size=len(batch),
                    show_progress_bar=False,
                    convert_to_numpy=True,
                    normalize_embeddings=True,
                ),
                dtype=np.float32,
            )
        except RuntimeError as error:
            if "out of memory" not in str(error).lower() or len(batch) == 1:
                raise
            import torch

            torch.cuda.empty_cache()
            midpoint = len(batch) // 2
            batches.appendleft(batch[midpoint:])
            batches.appendleft(batch[:midpoint])
            continue
        if (
            batch_vectors.ndim != 2
            or batch_vectors.shape[0] != len(batch)
            or batch_vectors.shape[1] == 0
            or not np.isfinite(batch_vectors).all()
        ):
            raise DenseIndexError("BGE-M3 trả embedding sai shape hoặc chứa giá trị không hữu hạn")
        norms = np.linalg.norm(batch_vectors, axis=1)
        if np.any(norms == 0):
            raise DenseIndexError("BGE-M3 trả embedding vector 0")
        batch_vectors /= norms[:, None]
        if vectors is None:
            vectors = np.empty((len(texts), batch_vectors.shape[1]), dtype=np.float32)
        elif vectors.shape[1] != batch_vectors.shape[1]:
            raise DenseIndexError("BGE-M3 thay đổi embedding dimension giữa các batch")
        vectors[batch] = batch_vectors
        batch_sizes_used.add(len(batch))
        encoded_count += len(batch)
        if encoded_count % 1000 < len(batch) or encoded_count == len(texts):
            print(f"Đã mã hóa {encoded_count}/{len(texts)} cửa sổ", flush=True)
    return vectors, batch_sizes_used


def _write_dense_artifact(
    units: list[dict],
    units_path: Path,
    metadata_dir: Path,
    output_dir: Path,
    namespace: str,
    snapshot_cutoff: str,
    units_sha256: str,
    metadata_manifest: dict,
    vectors: np.ndarray,
    vector_row_ids: list[int],
    model_revision: str,
    max_seq_length: int,
    batch_sizes_used: set[int],
    *,
    reuse_proof: dict | None = None,
) -> dict:
    """Ghi embedding, mapping và manifest dense theo cùng schema index."""
    output_dir.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=f".{output_dir.name}-", dir=output_dir.parent) as name:
        stage = Path(name)
        np.save(stage / "embeddings.npy", vectors, allow_pickle=False)
        _atomic_write(
            stage / "row_id_to_unit_id.json",
            _json(
                {
                    "schema_version": 1,
                    "row_ids": list(range(len(units))),
                    "unit_ids": [unit["unit_id"] for unit in units],
                    "vector_row_ids": vector_row_ids,
                }
            ),
        )
        output_sha256 = _file_hashes(stage)
        manifest = {
            "schema_version": 1,
            "status": "SUCCEEDED",
            "index_type": "DENSE_BGE_M3",
            "namespace": namespace,
            "snapshot_cutoff": snapshot_cutoff,
            "catalog_sha256": metadata_manifest.get("catalog_sha256"),
            "model": {"name": _MODEL_NAME, "revision": model_revision},
            "encoding": {
                "library": "sentence-transformers",
                "batch_size_policy": "length-sorted-attention-budget",
                "max_batch_size": _MAX_BATCH_SIZE,
                "attention_budget": _ATTENTION_BUDGET,
                "batch_sizes_used": sorted(batch_sizes_used),
                "normalize_embeddings": True,
                "embedding_dtype": str(vectors.dtype),
                "max_seq_length": max_seq_length,
                "window_overlap_tokens": _WINDOW_OVERLAP,
                "dimension": int(vectors.shape[1]),
            },
            "inputs": {
                "logical_retrieval_units.jsonl": {
                    "path": units_path.resolve().as_posix(),
                    "sha256": units_sha256,
                },
                "metadata_index_manifest.json": {
                    "path": (metadata_dir / "index_manifest.json").resolve().as_posix(),
                    "sha256": _sha256(metadata_dir / "index_manifest.json"),
                },
            },
            "counts": {
                "documents": len(units),
                "vectors": len(vector_row_ids),
                "windowed_documents": sum(
                    count > 1
                    for count in np.bincount(vector_row_ids, minlength=len(units)).tolist()
                ),
            },
            "output_sha256": output_sha256,
        }
        if reuse_proof is not None:
            manifest["reuse_proof"] = reuse_proof
        _atomic_write(stage / "dense_manifest.json", _json(manifest))
        _publish_index(stage, output_dir)
    return manifest


def build_dense_index(
    units_path: str | Path,
    metadata_dir: str | Path,
    output_dir: str | Path,
    namespace: str,
    *,
    model_revision: str | None = None,
) -> dict:
    """Mã hóa mọi logical unit thành một hoặc nhiều vector và lưu lineage."""
    units_path = Path(units_path)
    metadata_dir = Path(metadata_dir)
    output_dir = Path(output_dir)
    try:
        _validate_namespace(
            ((units_path, "logical units"), (metadata_dir, "metadata"), (output_dir, "output")),
            namespace,
        )
        _, snapshot_cutoff, units_sha256 = _load_verified_run(units_path)
        units, _ = _load_units(units_path, snapshot_cutoff)
        metadata_manifest, metadata_rows = _load_index_metadata(
            units_path,
            metadata_dir,
            namespace,
            [unit["unit_id"] for unit in units],
            units_sha256,
        )
    except MetadataIndexError as error:
        raise DenseIndexError(str(error)) from error
    if [row["row_id"] for row in metadata_rows] != list(range(len(units))):
        raise DenseIndexError("metadata row_id không khớp dense index")

    if model_revision is None:
        model_revision = _resolve_model_revision()
    if not isinstance(model_revision, str) or not _REVISION.fullmatch(model_revision):
        raise DenseIndexError("model_revision phải là commit SHA 40 ký tự hex")
    model = _load_model(model_revision)
    tokenizer = model.tokenizer
    max_seq_length = model.max_seq_length
    if type(max_seq_length) is not int or max_seq_length <= _WINDOW_OVERLAP:
        raise DenseIndexError("BGE-M3 max_seq_length không hợp lệ")

    texts: list[str] = []
    vector_row_ids: list[int] = []
    for row_id, unit in enumerate(units):
        windows = _unit_windows(unit, tokenizer, max_seq_length)
        texts.extend(windows)
        vector_row_ids.extend([row_id] * len(windows))
    vectors, batch_sizes_used = _encode_texts(model, texts)
    if vectors is None:
        raise DenseIndexError("không có logical unit để mã hóa")
    return _write_dense_artifact(
        units,
        units_path,
        metadata_dir,
        output_dir,
        namespace,
        snapshot_cutoff,
        units_sha256,
        metadata_manifest,
        vectors,
        vector_row_ids,
        model_revision,
        max_seq_length,
        batch_sizes_used,
    )


def refresh_dense_index(
    units_path: str | Path,
    metadata_dir: str | Path,
    output_dir: str | Path,
    namespace: str,
    *,
    source_units_path: str | Path,
    source_metadata_dir: str | Path,
    source_dense_dir: str | Path,
    model_revision: str,
) -> dict:
    """Giữ vector của cửa sổ giống hệt trong cùng unit, chỉ mã hóa phần thay đổi."""
    units_path = Path(units_path)
    metadata_dir = Path(metadata_dir)
    output_dir = Path(output_dir)
    source_units_path = Path(source_units_path)
    source_metadata_dir = Path(source_metadata_dir)
    source_dense_dir = Path(source_dense_dir)
    try:
        _validate_namespace(
            (
                (units_path, "logical units"),
                (metadata_dir, "metadata"),
                (output_dir, "output"),
                (source_units_path, "source logical units"),
                (source_metadata_dir, "source metadata"),
                (source_dense_dir, "source dense"),
            ),
            namespace,
        )
        run, snapshot_cutoff, units_sha256 = _load_verified_run(units_path)
        units, _ = _load_units(units_path, snapshot_cutoff)
        metadata_manifest, metadata_rows = _load_index_metadata(
            units_path,
            metadata_dir,
            namespace,
            [unit["unit_id"] for unit in units],
            units_sha256,
        )
        source_run, source_snapshot, source_units_sha256 = _load_verified_run(source_units_path)
        source_units, _ = _load_units(source_units_path, source_snapshot)
        source_metadata_manifest, source_metadata_rows = _load_index_metadata(
            source_units_path,
            source_metadata_dir,
            namespace,
            [unit["unit_id"] for unit in source_units],
            source_units_sha256,
        )
    except MetadataIndexError as error:
        raise DenseIndexError(str(error)) from error
    if (
        snapshot_cutoff != source_snapshot
        or run.get("catalog_sha256") != source_run.get("catalog_sha256")
        or metadata_manifest.get("catalog_sha256") != source_metadata_manifest.get("catalog_sha256")
        or [row["row_id"] for row in metadata_rows] != list(range(len(units)))
        or [row["row_id"] for row in source_metadata_rows] != list(range(len(source_units)))
    ):
        raise DenseIndexError("snapshot, catalog hoặc metadata row space khác source bundle")
    source_units_by_id = {unit["unit_id"]: unit for unit in source_units}
    identity_fields = ("source_entity_id", "unit_type")
    if any(
        any(unit[field] != source_units_by_id[unit["unit_id"]][field] for field in identity_fields)
        for unit in units
        if unit["unit_id"] in source_units_by_id
    ):
        raise DenseIndexError("stable unit identity khác source bundle")
    if not isinstance(model_revision, str) or not _REVISION.fullmatch(model_revision):
        raise DenseIndexError("model_revision phải là commit SHA 40 ký tự hex")

    dense_manifest_path = source_dense_dir / "dense_manifest.json"
    source_manifest = _read_json(dense_manifest_path, "source dense manifest")
    if (
        source_manifest.get("schema_version") != 1
        or source_manifest.get("status") != "SUCCEEDED"
        or source_manifest.get("index_type") != "DENSE_BGE_M3"
        or source_manifest.get("namespace") != namespace
        or source_manifest.get("snapshot_cutoff") != snapshot_cutoff
        or source_manifest.get("catalog_sha256") != metadata_manifest.get("catalog_sha256")
        or (source_manifest.get("model") or {}).get("name") != _MODEL_NAME
        or (source_manifest.get("model") or {}).get("revision") != model_revision
    ):
        raise DenseIndexError("source dense manifest khác namespace, snapshot hoặc model pin")
    source_inputs = source_manifest.get("inputs") or {}
    source_units_input = source_inputs.get("logical_retrieval_units.jsonl")
    source_metadata_input = source_inputs.get("metadata_index_manifest.json")
    source_metadata_manifest_path = source_metadata_dir / "index_manifest.json"
    if (
        not isinstance(source_units_input, dict)
        or Path(str(source_units_input.get("path"))).resolve() != source_units_path.resolve()
        or source_units_input.get("sha256") != source_units_sha256
        or not isinstance(source_metadata_input, dict)
        or Path(str(source_metadata_input.get("path"))).resolve()
        != source_metadata_manifest_path.resolve()
        or source_metadata_input.get("sha256") != _sha256(source_metadata_manifest_path)
    ):
        raise DenseIndexError("source dense manifest không khớp input checksums")

    source_outputs = source_manifest.get("output_sha256")
    required_outputs = {"embeddings.npy", "row_id_to_unit_id.json"}
    if not isinstance(source_outputs, dict) or not required_outputs.issubset(source_outputs):
        raise DenseIndexError("source dense manifest thiếu checksum embeddings hoặc mapping")
    for relative_name, expected_sha256 in source_outputs.items():
        path = source_dense_dir / relative_name
        if (
            Path(relative_name).is_absolute()
            or ".." in Path(relative_name).parts
            or path.is_symlink()
            or not path.is_file()
            or _sha256(path) != expected_sha256
        ):
            raise DenseIndexError(f"source dense output sai checksum: {relative_name}")

    source_mapping = _read_json(source_dense_dir / "row_id_to_unit_id.json", "source dense mapping")
    source_vector_row_ids = source_mapping.get("vector_row_ids")
    source_unit_ids = [unit["unit_id"] for unit in source_units]
    if (
        source_mapping.get("schema_version") != 1
        or source_mapping.get("row_ids") != list(range(len(source_units)))
        or source_mapping.get("unit_ids") != source_unit_ids
        or not isinstance(source_vector_row_ids, list)
        or not source_vector_row_ids
        or any(
            type(row_id) is not int or row_id < 0 or row_id >= len(source_units)
            for row_id in source_vector_row_ids
        )
        or set(source_vector_row_ids) != set(range(len(source_units)))
    ):
        raise DenseIndexError("source dense row/vector mapping không hợp lệ")
    try:
        source_vectors = np.load(
            source_dense_dir / "embeddings.npy", mmap_mode="r", allow_pickle=False
        )
    except (OSError, ValueError) as error:
        raise DenseIndexError("không nạp được source dense embeddings") from error
    if (
        source_vectors.ndim != 2
        or source_vectors.dtype != np.float32
        or source_vectors.shape != (len(source_vector_row_ids), 1024)
        or not np.isfinite(source_vectors).all()
    ):
        raise DenseIndexError("source dense embeddings shape/dtype không hợp lệ")
    source_norms = np.linalg.norm(source_vectors, axis=1)
    if np.any(source_norms == 0) or not np.allclose(source_norms, 1.0, rtol=1e-4, atol=1e-4):
        raise DenseIndexError("source dense embeddings không chuẩn hóa L2")

    model = _load_model(model_revision)
    max_seq_length = model.max_seq_length
    encoding = source_manifest.get("encoding") or {}
    if (
        type(max_seq_length) is not int
        or max_seq_length <= _WINDOW_OVERLAP
        or encoding.get("library") != "sentence-transformers"
        or encoding.get("batch_size_policy") != "length-sorted-attention-budget"
        or encoding.get("max_batch_size") != _MAX_BATCH_SIZE
        or encoding.get("attention_budget") != _ATTENTION_BUDGET
        or encoding.get("normalize_embeddings") is not True
        or encoding.get("embedding_dtype") != "float32"
        or encoding.get("max_seq_length") != max_seq_length
        or encoding.get("window_overlap_tokens") != _WINDOW_OVERLAP
        or encoding.get("dimension") != 1024
    ):
        raise DenseIndexError("source encoding config không khớp model/tokenizer đang dùng")

    source_windows = [_unit_windows(unit, model.tokenizer, max_seq_length) for unit in source_units]
    vector_ids_by_row: list[list[int]] = [[] for _ in source_units]
    for vector_id, row_id in enumerate(source_vector_row_ids):
        vector_ids_by_row[row_id].append(vector_id)
    expected_source_rows = [
        row_id for row_id, windows in enumerate(source_windows) for _ in windows
    ]
    if source_vector_row_ids != expected_source_rows or any(
        len(windows) != len(vector_ids_by_row[row_id])
        for row_id, windows in enumerate(source_windows)
    ):
        raise DenseIndexError("source window/vector mapping không khớp tokenizer inputs")

    vectors_by_unit: dict[str, dict[str, deque[int]]] = {}
    for row_id, (windows, vector_ids) in enumerate(
        zip(source_windows, vector_ids_by_row, strict=True)
    ):
        available: dict[str, deque[int]] = defaultdict(deque)
        for window, vector_id in zip(windows, vector_ids, strict=True):
            available[window].append(vector_id)
        vectors_by_unit[source_units[row_id]["unit_id"]] = available

    new_vector_row_ids: list[int] = []
    new_vector_sources: list[int | None] = []
    changed_texts: list[str] = []
    reused_digest = hashlib.sha256()
    reused_windows = 0
    for row_id, unit in enumerate(units):
        windows = _unit_windows(unit, model.tokenizer, max_seq_length)
        available = vectors_by_unit.get(unit["unit_id"], {})
        for window in windows:
            target_vector_id = len(new_vector_row_ids)
            new_vector_row_ids.append(row_id)
            matching_vector_ids = available.get(window)
            if matching_vector_ids:
                source_vector_id = matching_vector_ids.popleft()
                new_vector_sources.append(source_vector_id)
                reused_windows += 1
                pair = {
                    "unit_id": unit["unit_id"],
                    "window_sha256": hashlib.sha256(window.encode("utf-8")).hexdigest(),
                    "source_vector_id": source_vector_id,
                    "target_vector_id": target_vector_id,
                }
                reused_digest.update(_json(pair).encode("utf-8"))
            else:
                new_vector_sources.append(None)
                changed_texts.append(window)

    changed_vectors, batch_sizes_used = _encode_texts(model, changed_texts)
    if changed_texts and (
        changed_vectors is None or changed_vectors.shape != (len(changed_texts), 1024)
    ):
        raise DenseIndexError("BGE-M3 trả sai số vector cho các cửa sổ thay đổi")
    vectors = np.empty((len(new_vector_row_ids), 1024), dtype=np.float32)
    changed_row = 0
    for target_vector_id, source_vector_id in enumerate(new_vector_sources):
        if source_vector_id is None:
            vectors[target_vector_id] = changed_vectors[changed_row]
            changed_row += 1
        else:
            vectors[target_vector_id] = source_vectors[source_vector_id]

    reuse_proof = {
        "source_units_sha256": source_units_sha256,
        "target_units_sha256": units_sha256,
        "source_dense_manifest_path": dense_manifest_path.resolve().as_posix(),
        "source_dense_manifest_sha256": _sha256(dense_manifest_path),
        "reused_windows": reused_windows,
        "reencoded_windows": len(changed_texts),
        "reused_pairs_sha256": reused_digest.hexdigest(),
    }
    return _write_dense_artifact(
        units,
        units_path,
        metadata_dir,
        output_dir,
        namespace,
        snapshot_cutoff,
        units_sha256,
        metadata_manifest,
        vectors,
        new_vector_row_ids,
        model_revision,
        max_seq_length,
        batch_sizes_used,
        reuse_proof=reuse_proof,
    )


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("units_path")
    parser.add_argument("metadata_dir")
    parser.add_argument("output_dir")
    parser.add_argument("--namespace", required=True, choices=("expand",))
    args = parser.parse_args(argv)
    try:
        build_dense_index(args.units_path, args.metadata_dir, args.output_dir, args.namespace)
    except MetadataIndexError as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
