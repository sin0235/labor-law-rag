import hashlib
import json
from pathlib import Path

import pytest

from scripts.corpus_tools import reparse_selected_structure as reparse
from tests.integration.catalog_fixture import catalog_v2

_CORE_OUTPUTS = ("document_parse_status.jsonl", "structure_candidates.jsonl")


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _line(row: dict, *, spaced: bool = False) -> bytes:
    separators = (", ", ": ") if spaced else (",", ":")
    return json.dumps(row, ensure_ascii=False, separators=separators).encode() + b"\n"


def _write_json(path: Path, value: dict) -> bytes:
    data = (json.dumps(value, ensure_ascii=False, indent=2) + "\n").encode()
    path.write_bytes(data)
    return data


def _fixture(tmp_path: Path) -> dict:
    catalog = catalog_v2(
        {
            "snapshot_cutoff": "2026-08-04",
            "sources": {
                "vbpl": {
                    "source_url": "https://vbpl.example.test/",
                    "access": "public_ungated",
                    "license": "not_declared",
                    "revision": None,
                    "limitations": ["Fixture source."],
                    "allowed_hosts": ["vbpl.example.test"],
                }
            },
            "artifacts": [
                {
                    "artifact_key": "vbpl-1",
                    "source": "vbpl",
                    "source_id": "1",
                    "document_key": "01/2026/QH14",
                    "url": "https://vbpl.example.test/1",
                }
            ],
        }
    )
    catalog_path = tmp_path / "catalog.json"
    catalog_sha256 = _sha(_write_json(catalog_path, catalog))
    manifest_path = tmp_path / "manifest.json"
    manifest_sha256 = _sha(
        _write_json(
            manifest_path,
            {"snapshot_cutoff": "2026-08-04", "artifacts": []},
        )
    )

    identity_dir = tmp_path / "identity"
    identity_dir.mkdir()
    identity_rows = [
        {
            "document_id": "document:selected",
            "document_candidate_id": "candidate:selected-alias",
            "artifact_id": "artifact:selected-alias",
            "has_embedded_fulltext": True,
            "is_canonical": False,
            "identity_status": "EXACT_DUPLICATE",
        },
        {
            "document_id": "document:selected",
            "document_candidate_id": "candidate:selected",
            "artifact_id": "artifact:selected",
            "has_embedded_fulltext": True,
            "is_canonical": True,
            "identity_status": "UNIQUE_NUMBER",
        },
        {
            "document_id": "document:keep",
            "document_candidate_id": "candidate:keep",
            "artifact_id": "artifact:keep",
            "has_embedded_fulltext": True,
            "is_canonical": True,
            "identity_status": "UNIQUE_NUMBER",
        },
    ]
    identity_documents = b"".join(_line(row) for row in identity_rows)
    (identity_dir / "documents.jsonl").write_bytes(identity_documents)
    identity_run = {
        "schema_version": 1,
        "identity_run_id": "identity-full",
        "snapshot_cutoff": "2026-08-04",
        "catalog_sha256": catalog_sha256,
        "status": "SUCCEEDED",
        "output_sha256": {"documents.jsonl": _sha(identity_documents)},
    }
    identity_run_bytes = _write_json(identity_dir / "run.json", identity_run)

    parent_dir = tmp_path / "parent"
    parent_dir.mkdir()
    parent_status = [
        {
            "document_id": "document:selected",
            "document_candidate_id": "candidate:selected-alias",
            "artifact_id": "artifact:selected-alias",
            "parse_status": "DUPLICATE_DOCUMENT_SKIPPED",
        },
        {
            "document_id": "document:selected",
            "document_candidate_id": "candidate:selected",
            "artifact_id": "artifact:selected",
            "parse_status": "PARSED_CLASSIFIED",
        },
        {
            "document_id": "document:keep",
            "document_candidate_id": "candidate:keep",
            "artifact_id": "artifact:keep",
            "parse_status": "PARSED_CLASSIFIED",
            "source_artifact_id": "artifact:keep-companion",
        },
    ]
    keep_status_line = _line(parent_status[2], spaced=True)
    status_bytes = b"".join(_line(row) for row in parent_status[:2]) + keep_status_line
    parent_nodes = [
        {
            "node_candidate_id": "old-selected-node",
            "document_id": "document:selected",
            "document_candidate_id": "candidate:selected",
            "artifact_id": "artifact:selected",
        },
        {
            "node_candidate_id": "old-keep-node",
            "document_id": "document:keep",
            "document_candidate_id": "candidate:keep",
            "artifact_id": "artifact:keep-companion",
        },
    ]
    keep_node_line = _line(parent_nodes[1], spaced=True)
    node_bytes = _line(parent_nodes[0]) + keep_node_line
    (parent_dir / _CORE_OUTPUTS[0]).write_bytes(status_bytes)
    (parent_dir / _CORE_OUTPUTS[1]).write_bytes(node_bytes)

    parent_run = {
        "schema_version": 1,
        "structure_run_id": "structure-parent",
        "snapshot_cutoff": "2026-08-04",
        "catalog_sha256": catalog_sha256,
        "manifest_sha256": manifest_sha256,
        "input_identity_run_id": "identity-full",
        "input_identity_documents_sha256": _sha(identity_documents),
        "status": "SUCCEEDED",
        "counts": {"documents": len(identity_rows)},
        "output_sha256": {
            _CORE_OUTPUTS[0]: _sha(status_bytes),
            _CORE_OUTPUTS[1]: _sha(node_bytes),
        },
    }
    parent_run_bytes = _write_json(parent_dir / "run.json", parent_run)
    return {
        "catalog_path": catalog_path,
        "catalog_sha256": catalog_sha256,
        "manifest_path": manifest_path,
        "manifest_sha256": manifest_sha256,
        "identity_dir": identity_dir,
        "identity_run": identity_run,
        "identity_run_sha256": _sha(identity_run_bytes),
        "identity_documents": identity_documents,
        "identity_rows": identity_rows,
        "parent_dir": parent_dir,
        "parent_run": parent_run,
        "parent_run_sha256": _sha(parent_run_bytes),
        "parent_status": parent_status,
        "parent_status_bytes": status_bytes,
        "keep_status_line": keep_status_line,
        "keep_node_line": keep_node_line,
    }


def _fake_parse_factory(source: dict, monkeypatch):
    selected_status = [
        source["parent_status"][0],
        {
            **source["parent_status"][1],
            "parse_status": "PARSED_PDF_FALLBACK",
            "source_artifact_id": "artifact:selected-companion",
            "requires_structure_review": True,
            "structure_issues": ["TEST_REVIEW_REASON"],
        },
    ]
    selected_nodes = [
        {
            "node_candidate_id": "new-selected-node",
            "document_id": "document:selected",
            "document_candidate_id": "candidate:selected",
            "artifact_id": "artifact:selected-companion",
        }
    ]

    def fake_parse_structure(catalog_path, manifest_path, identity_dir, output_dir):
        assert Path(identity_dir) == Path(output_dir).parent / "selected_identity"
        output_dir = Path(output_dir)
        output_dir.mkdir(parents=True)
        status_bytes = b"".join(_line(row) for row in selected_status)
        node_bytes = b"".join(_line(row) for row in selected_nodes)
        (output_dir / _CORE_OUTPUTS[0]).write_bytes(status_bytes)
        (output_dir / _CORE_OUTPUTS[1]).write_bytes(node_bytes)
        subset_identity = Path(identity_dir)
        selected_run = {
            "schema_version": 1,
            "structure_run_id": "structure-selected",
            "snapshot_cutoff": "2026-08-04",
            "catalog_sha256": source["catalog_sha256"],
            "manifest_sha256": source["manifest_sha256"],
            "input_identity_run_id": json.loads(
                (subset_identity / "run.json").read_text(encoding="utf-8")
            )["identity_run_id"],
            "input_identity_documents_sha256": _sha(
                (subset_identity / "documents.jsonl").read_bytes()
            ),
            "status": "SUCCEEDED",
            "output_sha256": {
                _CORE_OUTPUTS[0]: _sha(status_bytes),
                _CORE_OUTPUTS[1]: _sha(node_bytes),
            },
        }
        _write_json(output_dir / "run.json", selected_run)
        return selected_run

    monkeypatch.setattr(reparse, "parse_structure", fake_parse_structure)
    return selected_status, selected_nodes


def test_reparse_selected_preserves_unselected_bytes_and_replaces_selected(tmp_path, monkeypatch):
    source = _fixture(tmp_path)
    selected_status, selected_nodes = _fake_parse_factory(source, monkeypatch)
    output_dir = tmp_path / "result"

    run = reparse.reparse_selected(
        source["catalog_path"],
        source["manifest_path"],
        source["identity_dir"],
        source["parent_dir"],
        output_dir,
        {"document:selected"},
    )

    status_bytes = (output_dir / _CORE_OUTPUTS[0]).read_bytes()
    node_bytes = (output_dir / _CORE_OUTPUTS[1]).read_bytes()
    assert source["keep_status_line"] in status_bytes
    assert source["keep_node_line"] in node_bytes
    assert b"DUPLICATE_DOCUMENT_SKIPPED" in status_bytes
    assert b"PARSED_PDF_FALLBACK" in status_bytes
    assert b"old-selected-node" not in node_bytes
    assert b"new-selected-node" in node_bytes
    selected_identity = output_dir / "selected_identity"
    assert (selected_identity / "documents.jsonl").read_bytes() == b"".join(
        _line(row) for row in source["identity_rows"][:2]
    )
    selected_identity_run = json.loads((selected_identity / "run.json").read_text(encoding="utf-8"))
    assert selected_identity_run["output_sha256"]["documents.jsonl"] == _sha(
        (selected_identity / "documents.jsonl").read_bytes()
    )
    assert len(selected_status) == 2
    assert len(selected_nodes) == 1
    assert run["status"] == "SUCCEEDED"
    assert run["input_identity_documents_sha256"] == _sha(source["identity_documents"])
    assert run["input_source_manifest_sha256"] == source["manifest_sha256"]
    assert run["counts"] == {
        "documents": 3,
        "documents_with_embedded_fulltext": 2,
        "documents_parsed": 2,
        "documents_parsed_from_companion_pdf": 1,
        "documents_without_structure": 0,
        "documents_without_embedded_fulltext": 0,
        "structure_candidates": 2,
        "documents_requiring_structure_review": 1,
    }
    lineage = run["incremental_reparse"]
    assert lineage["parent_run_sha256"] == source["parent_run_sha256"]
    assert lineage["selected_document_ids"] == ["document:selected"]
    assert lineage["selected_identity_run_sha256"] == _sha(
        (selected_identity / "run.json").read_bytes()
    )
    assert lineage["selected_structure_run_sha256"] == _sha(
        (output_dir / "selected_structure/run.json").read_bytes()
    )
    assert run["output_sha256"] == {
        name: _sha((output_dir / name).read_bytes()) for name in _CORE_OUTPUTS
    }


@pytest.mark.parametrize("mismatch", ["parent_output", "catalog", "identity", "manifest"])
def test_reparse_selected_rejects_hash_mismatches(tmp_path, monkeypatch, mismatch):
    source = _fixture(tmp_path)
    _fake_parse_factory(source, monkeypatch)
    if mismatch == "parent_output":
        (source["parent_dir"] / _CORE_OUTPUTS[1]).write_bytes(b"changed\n")
    elif mismatch == "catalog":
        with source["catalog_path"].open("ab") as file:
            file.write(b" ")
    elif mismatch == "identity":
        with (source["identity_dir"] / "documents.jsonl").open("ab") as file:
            file.write(b"\n")
    else:
        with source["manifest_path"].open("ab") as file:
            file.write(b" ")

    with pytest.raises(ValueError):
        reparse.reparse_selected(
            source["catalog_path"],
            source["manifest_path"],
            source["identity_dir"],
            source["parent_dir"],
            tmp_path / "result",
            {"document:selected"},
        )

    assert not (tmp_path / "result").exists()


def test_reparse_selected_rejects_unknown_document_ids(tmp_path, monkeypatch):
    source = _fixture(tmp_path)
    _fake_parse_factory(source, monkeypatch)

    with pytest.raises(ValueError, match="unknown"):
        reparse.reparse_selected(
            source["catalog_path"],
            source["manifest_path"],
            source["identity_dir"],
            source["parent_dir"],
            tmp_path / "result",
            {"document:unknown"},
        )


def test_selected_official_html_uses_verified_subset_parent(tmp_path, monkeypatch):
    source = _fixture(tmp_path)
    _fake_parse_factory(source, monkeypatch)
    parse = reparse.parse_structure

    def selected_parse(catalog, manifest, identity, output, **options):
        assert options["official_html_document_ids"] == {"document:selected"}
        parent = options["parent_structure_dir"]
        run = json.loads((parent / "run.json").read_bytes())
        subset = json.loads((Path(identity) / "run.json").read_bytes())
        assert run["input_identity_run_id"] == subset["identity_run_id"]
        assert run["input_identity_documents_sha256"] == subset["output_sha256"]["documents.jsonl"]
        assert run["derived_view"]["parent_run_sha256"] == source["parent_run_sha256"]
        assert b"old-selected-node" in (parent / _CORE_OUTPUTS[1]).read_bytes()
        assert b"old-keep-node" not in (parent / _CORE_OUTPUTS[1]).read_bytes()
        for name, expected in run["output_sha256"].items():
            assert _sha((parent / name).read_bytes()) == expected
        return parse(catalog, manifest, identity, output)

    monkeypatch.setattr(reparse, "parse_structure", selected_parse)
    result = reparse.reparse_selected(
        source["catalog_path"],
        source["manifest_path"],
        source["identity_dir"],
        source["parent_dir"],
        tmp_path / "result",
        {"document:selected"},
        official_html_document_ids={"document:selected"},
    )
    assert result["incremental_reparse"]["official_html_document_ids"] == ["document:selected"]
