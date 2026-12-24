"""Dựng BM25 sparse index từ retrieval_text bằng bm25s."""

from __future__ import annotations

import argparse
import tempfile
from pathlib import Path

import bm25s
from bm25s.tokenization import Tokenized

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

_TOKENIZER = {
    "implementation_revision": 2,
    "name": "bm25s.tokenize",
    "lower": True,
    "token_pattern": r"(?u)\b\w+\b",
    "stopwords": None,
    "stemmer": None,
}
_BM25 = {
    "method": "lucene",
    "k1": 1.5,
    "b": 0.75,
    "delta": 0.5,
    "dtype": "float32",
    "int_dtype": "int32",
    "backend": "numpy",
}


class SparseIndexError(MetadataIndexError):
    """Lỗi input, lineage hoặc artifact khi dựng sparse index."""


def build_sparse_index(
    units_path: str | Path,
    metadata_dir: str | Path,
    output_dir: str | Path,
    namespace: str,
) -> dict:
    """Dựng và lưu BM25 sparse index cho một namespace."""
    units_path = Path(units_path)
    metadata_dir = Path(metadata_dir)
    output_dir = Path(output_dir)
    try:
        _validate_namespace(
            ((units_path, "logical units"), (metadata_dir, "metadata"), (output_dir, "output")),
            namespace,
        )
        _validate_output_directory(
            output_dir, (units_path, units_path.parent / "run.json", metadata_dir)
        )
    except MetadataIndexError as error:
        raise SparseIndexError(str(error)) from error
    try:
        _, snapshot_cutoff, units_sha256 = _load_verified_run(units_path)
        units, _ = _load_units(units_path, snapshot_cutoff)
    except MetadataIndexError as error:
        raise SparseIndexError(str(error)) from error
    try:
        metadata_manifest, metadata_rows = _load_index_metadata(
            units_path,
            metadata_dir,
            namespace,
            [unit["unit_id"] for unit in units],
            units_sha256,
        )
    except MetadataIndexError as error:
        raise SparseIndexError(str(error)) from error
    if [row["row_id"] for row in metadata_rows] != list(range(len(units))):
        raise SparseIndexError("metadata row_id không khớp sparse index")
    output_dir.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=f".{output_dir.name}-", dir=output_dir.parent) as name:
        stage = Path(name)
        native_dir = stage / "bm25"
        native_dir.mkdir()
        corpus = [unit["retrieval_text"] for unit in units]
        tokenized = bm25s.tokenize(
            corpus,
            lower=_TOKENIZER["lower"],
            token_pattern=_TOKENIZER["token_pattern"],
            stopwords=_TOKENIZER["stopwords"],
            show_progress=False,
        )
        assert isinstance(tokenized, Tokenized)
        retriever = bm25s.BM25(**_BM25)
        retriever.index(tokenized, show_progress=False)
        retriever.save(native_dir, show_progress=False)
        _atomic_write(
            stage / "row_id_to_unit_id.json",
            _json(
                {
                    "schema_version": 1,
                    "row_ids": list(range(len(units))),
                    "unit_ids": [unit["unit_id"] for unit in units],
                }
            ),
        )
        _atomic_write(stage / "tokenizer.json", _json({"schema_version": 1, **_TOKENIZER}))
        document_lengths = [len(document) for document in tokenized.ids]
        total_tokens = sum(document_lengths)
        document_count = len(units)
        output_sha256 = _file_hashes(stage)
        manifest = {
            "schema_version": 1,
            "status": "SUCCEEDED",
            "index_type": "SPARSE_BM25",
            "namespace": namespace,
            "snapshot_cutoff": snapshot_cutoff,
            "catalog_sha256": metadata_manifest.get("catalog_sha256"),
            "library": {
                "name": "bm25s",
                "version": getattr(bm25s, "__version__", "UNKNOWN"),
            },
            "bm25": _BM25,
            "tokenizer": _TOKENIZER,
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
            "document_statistics": {
                "documents": document_count,
                "non_empty_documents": sum(bool(length) for length in document_lengths),
                "total_tokens": total_tokens,
                "average_document_length": total_tokens / document_count,
                "vocabulary_size": len(tokenized.vocab),
            },
            "counts": {
                "documents": document_count,
                "native_index_files": sum(path.startswith("bm25/") for path in output_sha256),
            },
            "output_sha256": output_sha256,
        }
        _atomic_write(stage / "sparse_manifest.json", _json(manifest))
        _publish_index(stage, output_dir)
    return manifest


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("units_path")
    parser.add_argument("metadata_dir")
    parser.add_argument("output_dir")
    parser.add_argument("--namespace", required=True, choices=("expand",))
    args = parser.parse_args(argv)
    try:
        build_sparse_index(args.units_path, args.metadata_dir, args.output_dir, args.namespace)
    except MetadataIndexError as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
