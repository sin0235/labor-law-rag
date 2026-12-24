"""Dựng metadata mới phải giữ nguyên vector/sparse, không ghi đè bundle cũ."""

import hashlib
import re
from typing import Any, cast

import pytest

from labor_law_rag.indexing import dense as dense_index
from labor_law_rag.indexing import metadata, provision
from labor_law_rag.retrieval import dense as dense_runtime
from labor_law_rag.retrieval.exact_reference import _load_exact_reference_index
from tests.integration.test_c1_pipeline import _rewrite_units
from tests.integration.test_provision_index import _FakeSentenceTransformer, _provision_fixture


def test_refresh_preserves_vectors_and_source_while_rebuilding_multiword_paths(
    tmp_path, monkeypatch
):
    import json

    units_path, catalog, old_index = _provision_fixture(tmp_path)
    units = [json.loads(line) for line in units_path.read_text().splitlines()]
    for unit in units:
        if unit["unit_type"] == "PROVISION_VERSION":
            unit["context_header"] = (
                "[DOCUMENT] 45/2013/NĐ-CP — Nguồn\n[STRUCTURE] APPENDIX:PHỤ LỤC A > ARTICLE:7"
            )
            unit["retrieval_text"] = unit["context_header"] + "\n[TEXT] " + unit["text_raw"]
            unit["content_hash"] = hashlib.sha256(unit["retrieval_text"].encode()).hexdigest()
    _rewrite_units(units_path, units)
    model = _FakeSentenceTransformer()
    monkeypatch.setattr(dense_index, "_load_model", lambda *args: model)
    monkeypatch.setattr(dense_runtime, "_load_model", lambda *args: model)
    native_parser = metadata._parse_header

    def legacy_parser(header):
        document, references, structure = native_parser(header)
        parts = re.findall(r"\b[A-Z][A-Z_]*:[^\s>]+", " > ".join(structure["path"]))
        return document, references, {"path": parts, "path_text": " > ".join(parts)}

    monkeypatch.setattr(metadata, "_parse_header", legacy_parser)
    provision.prepare_provision_indexes(units_path, catalog, old_index)
    provision.complete_provision_indexes(units_path, catalog, old_index)
    monkeypatch.setattr(metadata, "_parse_header", native_parser)
    before = {
        str(p.relative_to(old_index)): p.read_bytes() for p in old_index.rglob("*") if p.is_file()
    }
    units_before = units_path.read_bytes()
    monkeypatch.setattr(
        dense_runtime, "_load_model", lambda *args: pytest.fail("Refresh không được nạp model")
    )
    monkeypatch.setattr(
        dense_index, "_load_model", lambda *args: pytest.fail("Refresh không được mã hóa lại")
    )
    new_index = old_index.with_name("metadata-repaired")
    # Giữ nguyên lời gọi thuộc tính cho test xfail sau rollback C1 v48.
    result = cast(Any, provision).refresh_metadata_channel(old_index, new_index)
    rows, _ = _load_exact_reference_index(new_index / "metadata", "expand")
    assert result["status"] == "SUCCEEDED"
    assert result["metadata_refresh"]["changed_rows"] == 2
    assert all(
        row["structure"]["path"] == ["APPENDIX:PHỤ LỤC A", "ARTICLE:7"]
        for row in rows
        if row["unit_type"] == "PROVISION_VERSION"
    )
    assert units_path.read_bytes() == units_before
    assert before == {
        str(p.relative_to(old_index)): p.read_bytes() for p in old_index.rglob("*") if p.is_file()
    }
    for name, raw in before.items():
        if name.startswith(("dense/", "sparse/")) and not name.endswith("manifest.json"):
            assert (new_index / name).read_bytes() == raw
    with pytest.raises(provision.ProvisionIndexError):
        cast(Any, provision).refresh_metadata_channel(old_index, old_index)
