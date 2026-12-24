"""Dựng embedding index dense bằng encoder sentence-transformers của khe dense (mặc định BAAI/bge-m3)."""

from __future__ import annotations

import argparse
import re
import tempfile
from collections import deque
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
    _sha256,
    _validate_namespace,
    _validate_output_directory,
)

_MODEL_NAME = "BAAI/bge-m3"
_WINDOW_OVERLAP = 256
_MAX_BATCH_SIZE = 128
_ATTENTION_BUDGET = 16 * 4096**2
_REVISION = re.compile(r"^[0-9a-f]{40}$")


class DenseIndexError(MetadataIndexError):
    """Lỗi input, lineage hoặc artifact khi dựng dense index."""


def dense_index_type(model_name: str) -> str:
    """Giữ tên loại index lịch sử cho BGE-M3; encoder khác dùng loại chung."""
    return "DENSE_BGE_M3" if model_name == _MODEL_NAME else "DENSE_SENTENCE_TRANSFORMER"


def _validate_model_name(model_name: object) -> str:
    # shortcut: chỉ nhận repo Hugging Face + commit SHA; checkpoint fine-tune phải push lên hub
    # (private) trước khi dựng index. Nâng cấp nếu cần nạp thư mục local kèm sha256 nội dung.
    if not isinstance(model_name, str) or not re.fullmatch(r"[\w.-]+/[\w.-]+", model_name):
        raise DenseIndexError("model_name phải là Hugging Face repo id dạng owner/name")
    return model_name


def _resolve_model_revision(model_name: str) -> str:
    from huggingface_hub import model_info

    revision = model_info(model_name).sha
    if not isinstance(revision, str) or not _REVISION.fullmatch(revision):
        raise DenseIndexError(f"không xác định được commit SHA của {model_name}")
    return revision


def _load_model(revision: str, model_name: str):
    from sentence_transformers import SentenceTransformer

    return SentenceTransformer(model_name, revision=revision)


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


def _unit_windows(
    unit: dict, tokenizer, max_seq_length: int, window_overlap: int = _WINDOW_OVERLAP
) -> list[str]:
    text = unit["retrieval_text"]
    prefix = f"{unit['context_header']}\n[TEXT] "
    if not text.startswith(prefix):
        raise DenseIndexError(f"retrieval_text không khớp context_header: {unit['unit_id']}")
    if _token_count(tokenizer, text) <= max_seq_length:
        return [text]

    body_ids = tokenizer.encode(text[len(prefix) :], add_special_tokens=False)
    prefix_ids = tokenizer.encode(prefix, add_special_tokens=False)
    capacity = max_seq_length - tokenizer.num_special_tokens_to_add(pair=False) - len(prefix_ids)
    if capacity <= window_overlap:
        raise DenseIndexError(f"context_header quá dài để chia cửa sổ: {unit['unit_id']}")

    windows = []
    start = 0
    while start < len(body_ids):
        end = min(start + capacity, len(body_ids))
        window = ""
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
        if end - start <= window_overlap:
            raise DenseIndexError(f"cửa sổ dense không tiến qua overlap: {unit['unit_id']}")
        start = end - window_overlap
    return windows


def build_dense_index(
    units_path: str | Path,
    metadata_dir: str | Path,
    output_dir: str | Path,
    namespace: str,
    *,
    model_revision: str | None = None,
    model_name: str = _MODEL_NAME,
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
        _validate_output_directory(output_dir, (units_path, units_path.parent, metadata_dir))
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

    model_name = _validate_model_name(model_name)
    if model_revision is None:
        model_revision = _resolve_model_revision(model_name)
    if not isinstance(model_revision, str) or not _REVISION.fullmatch(model_revision):
        raise DenseIndexError("model_revision phải là commit SHA 40 ký tự hex")
    model = _load_model(model_revision, model_name)
    tokenizer = model.tokenizer
    max_seq_length = model.max_seq_length
    # Overlap 256 giữ nguyên cho BGE-M3 (8192); encoder ngắn như PhoBERT (256) dùng 1/4 độ dài.
    window_overlap = min(_WINDOW_OVERLAP, max_seq_length // 4) if type(max_seq_length) is int else 0
    if type(max_seq_length) is not int or window_overlap < 1:
        raise DenseIndexError(f"{model_name} max_seq_length không hợp lệ")

    texts: list[str] = []
    vector_row_ids: list[int] = []
    for row_id, unit in enumerate(units):
        windows = _unit_windows(unit, tokenizer, max_seq_length, window_overlap)
        texts.extend(windows)
        vector_row_ids.extend([row_id] * len(windows))
    token_lengths = [_token_count(tokenizer, text) for text in texts]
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
            raise DenseIndexError("encoder trả embedding sai shape hoặc chứa giá trị không hữu hạn")
        norms = np.linalg.norm(batch_vectors, axis=1)
        if np.any(norms == 0):
            raise DenseIndexError("encoder trả embedding vector 0")
        batch_vectors /= norms[:, None]
        if vectors is None:
            vectors = np.empty((len(texts), batch_vectors.shape[1]), dtype=np.float32)
        elif vectors.shape[1] != batch_vectors.shape[1]:
            raise DenseIndexError("encoder thay đổi embedding dimension giữa các batch")
        vectors[batch] = batch_vectors
        batch_sizes_used.add(len(batch))
        encoded_count += len(batch)
        if encoded_count % 1000 < len(batch) or encoded_count == len(texts):
            print(f"Đã mã hóa {encoded_count}/{len(texts)} cửa sổ", flush=True)
    if vectors is None:
        raise DenseIndexError("không có logical unit để mã hóa")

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
            "index_type": dense_index_type(model_name),
            "namespace": namespace,
            "snapshot_cutoff": snapshot_cutoff,
            "catalog_sha256": metadata_manifest.get("catalog_sha256"),
            "model": {"name": model_name, "revision": model_revision},
            "encoding": {
                "library": "sentence-transformers",
                "batch_size_policy": "length-sorted-attention-budget",
                "max_batch_size": _MAX_BATCH_SIZE,
                "attention_budget": _ATTENTION_BUDGET,
                "batch_sizes_used": sorted(batch_sizes_used),
                "normalize_embeddings": True,
                "embedding_dtype": str(vectors.dtype),
                "max_seq_length": max_seq_length,
                "window_overlap_tokens": window_overlap,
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
        _atomic_write(stage / "dense_manifest.json", _json(manifest))
        _publish_index(stage, output_dir)
    return manifest


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("units_path")
    parser.add_argument("metadata_dir")
    parser.add_argument("output_dir")
    parser.add_argument("--namespace", required=True, choices=("expand",))
    parser.add_argument("--model-name", default=_MODEL_NAME)
    parser.add_argument("--model-revision")
    args = parser.parse_args(argv)
    try:
        build_dense_index(
            args.units_path,
            args.metadata_dir,
            args.output_dir,
            args.namespace,
            model_revision=args.model_revision,
            model_name=args.model_name,
        )
    except MetadataIndexError as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
