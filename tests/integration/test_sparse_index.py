import json
from typing import Any, cast

import bm25s
import pytest
from bm25s.tokenization import Tokenized

from labor_law_rag.indexing.metadata import build_metadata_index
from labor_law_rag.indexing.sparse import SparseIndexError, build_sparse_index
from tests.integration.test_metadata_index import _fixture, _write_json


def test_build_sparse_index_persists_bm25_and_unit_mapping(tmp_path):
    units_path, catalog_path, metadata_dir, _ = _fixture(tmp_path)
    build_metadata_index(units_path, catalog_path, metadata_dir, "expand")
    output_dir = tmp_path / "artifacts" / "indexes" / "expand" / "2026-09-04" / "sparse"

    result = build_sparse_index(units_path, metadata_dir, output_dir, "expand")

    mapping = json.loads((output_dir / "row_id_to_unit_id.json").read_text(encoding="utf-8"))
    assert mapping == {
        "schema_version": 1,
        "row_ids": [0, 1],
        "unit_ids": ["unit-a", "unit-b"],
    }
    assert result["counts"]["documents"] == 2
    native_files = [path for path in result["output_sha256"] if path.startswith("bm25/")]
    assert result["counts"]["native_index_files"] == len(native_files)
    corpus = [
        json.loads(line)["retrieval_text"]
        for line in units_path.read_text(encoding="utf-8").splitlines()
    ]
    tokenized = bm25s.tokenize(
        corpus,
        lower=True,
        token_pattern=r"(?u)\b\w+\b",
        # Stub bm25s thiếu Optional cho stopwords dù runtime chấp nhận None.
        stopwords=cast(Any, None),
        show_progress=False,
    )
    assert isinstance(tokenized, Tokenized)
    assert result["document_statistics"]["total_tokens"] == sum(
        len(document) for document in tokenized.ids
    )
    assert result["document_statistics"]["non_empty_documents"] == 2
    for relative_path in result["output_sha256"]:
        assert (output_dir / relative_path).is_file()

    retriever = bm25s.BM25.load(output_dir / "bm25", show_progress=False)
    query_tokens = bm25s.tokenize(["Thông tư"], lower=True, show_progress=False)
    document_ids, scores = retriever.retrieve(query_tokens, k=1, show_progress=False)
    assert int(document_ids[0][0]) == 0
    assert float(scores[0][0]) > 0


def test_build_sparse_index_rejects_changed_metadata_manifest(tmp_path):
    units_path, catalog_path, metadata_dir, _ = _fixture(tmp_path)
    build_metadata_index(units_path, catalog_path, metadata_dir, "expand")
    manifest_path = metadata_dir / "index_manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["output_sha256"]["metadata.jsonl"] = "0" * 64
    _write_json(manifest_path, manifest)

    with pytest.raises(SparseIndexError, match="metadata"):
        build_sparse_index(
            units_path,
            metadata_dir,
            tmp_path / "artifacts" / "indexes" / "expand" / "2026-09-04" / "sparse",
            "expand",
        )


@pytest.mark.parametrize("mutation", ("schema_version", "status", "output_sha256"))
def test_build_sparse_index_rejects_invalid_logical_units_run(tmp_path, mutation):
    units_path, catalog_path, metadata_dir, _ = _fixture(tmp_path)
    build_metadata_index(units_path, catalog_path, metadata_dir, "expand")
    run_path = units_path.parent / "run.json"
    run = json.loads(run_path.read_text(encoding="utf-8"))
    if mutation == "schema_version":
        run["schema_version"] = 1
    elif mutation == "status":
        run["status"] = "PARTIAL"
    else:
        run["output_sha256"]["logical_retrieval_units.jsonl"] = "0" * 64
    _write_json(run_path, run)
    output_dir = tmp_path / "artifacts" / "indexes" / "expand" / "2026-09-04" / "sparse"

    with pytest.raises(SparseIndexError, match="run.json"):
        build_sparse_index(units_path, metadata_dir, output_dir, "expand")
    assert not (output_dir / "sparse_manifest.json").exists()


@pytest.mark.parametrize("target", ["corpus", "metadata", "metadata_child", "symlink"])
def test_sparse_publisher_preserves_input_on_invalid_output(tmp_path, target):
    units_path, catalog_path, metadata_dir, _ = _fixture(tmp_path)
    build_metadata_index(units_path, catalog_path, metadata_dir, "expand")
    protected = [units_path, units_path.parent / "run.json", metadata_dir / "index_manifest.json"]
    before = {path: path.read_bytes() for path in protected}
    output = {
        "corpus": units_path.parent,
        "metadata": metadata_dir,
        "metadata_child": metadata_dir / "sparse",
    }.get(target)
    if target == "symlink":
        output = metadata_dir.parent / "linked"
        output.symlink_to(metadata_dir, target_is_directory=True)
    assert output is not None
    with pytest.raises(SparseIndexError, match="input|symlink"):
        build_sparse_index(units_path, metadata_dir, output, "expand")
    assert all(path.read_bytes() == value for path, value in before.items())


def test_build_sparse_index_removes_stale_output_files(tmp_path):
    units_path, catalog_path, metadata_dir, _ = _fixture(tmp_path)
    build_metadata_index(units_path, catalog_path, metadata_dir, "expand")
    output_dir = tmp_path / "artifacts" / "indexes" / "expand" / "2026-09-04" / "sparse"
    build_sparse_index(units_path, metadata_dir, output_dir, "expand")
    stale_path = output_dir / "stale.bin"
    stale_path.write_bytes(b"stale")

    build_sparse_index(units_path, metadata_dir, output_dir, "expand")

    assert not stale_path.exists()


def test_build_sparse_index_rejects_non_expand_namespace(tmp_path):
    units_path, catalog_path, metadata_dir, _ = _fixture(tmp_path)
    build_metadata_index(units_path, catalog_path, metadata_dir, "expand")
    output_dir = tmp_path / "artifacts" / "indexes" / "expand" / "2026-09-04" / "sparse"

    with pytest.raises(SparseIndexError, match="namespace không hợp lệ"):
        build_sparse_index(units_path, metadata_dir, output_dir, "baseline")
