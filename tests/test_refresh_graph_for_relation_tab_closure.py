"""Graph v50 phải khai báo lineage khớp units/run.json v50, giữ sha v49 trong receipt."""

import hashlib
import json

import pytest

from scripts.corpus_tools.refresh_graph_for_relation_tab_closure import refresh


def _sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _build(tmp_path, input_hash_override=None):
    old, new, graph = tmp_path / "old", tmp_path / "new", tmp_path / "graph"
    for folder in (old, new, graph):
        folder.mkdir()
    unit = {
        "unit_id": "u1",
        "unit_type": "PROVISION_VERSION",
        "source_entity_id": "e1",
        "temporal": {"a": 1},
        "content_hash": "h1",
    }
    (old / "logical_retrieval_units.jsonl").write_text(json.dumps(unit) + "\n")
    patched = unit | {"temporal": {"a": 2}, "content_hash": "h2"}
    (new / "logical_retrieval_units.jsonl").write_text(json.dumps(patched) + "\n")
    (old / "run.json").write_text('{"v": 49}')
    (new / "run.json").write_text('{"v": 50}')
    node = {
        "entity_type": "PROVISION_VERSION",
        "entity_id": "e1",
        "source_temporal": {"a": 1},
        "retrieval_content_hash": "h1",
    }
    (graph / "graph_nodes.jsonl").write_text(json.dumps(node) + "\n")
    for name in (
        "graph_edges.jsonl",
        "adjacency_by_source.jsonl",
        "adjacency_by_target.jsonl",
        "rejected_and_unresolved_ledger.jsonl",
    ):
        (graph / name).write_text("")
    prefix = "/project/data/logical_units/"
    manifest = {
        "logical_units_sha256": _sha(old / "logical_retrieval_units.jsonl"),
        "input_hashes": input_hash_override
        or {
            prefix + "logical_retrieval_units.jsonl": _sha(old / "logical_retrieval_units.jsonl"),
            prefix + "run.json": _sha(old / "run.json"),
        },
        "output_sha256": {
            name: _sha(graph / name) for name in ("graph_nodes.jsonl", "graph_edges.jsonl")
        },
    }
    (graph / "manifest.json").write_text(json.dumps(manifest))
    return old, new, graph, prefix


def test_input_hashes_follow_v50_units_and_run(tmp_path):
    old, new, graph, prefix = _build(tmp_path)
    receipt = refresh(
        graph,
        old / "logical_retrieval_units.jsonl",
        new / "logical_retrieval_units.jsonl",
        tmp_path / "out",
    )
    manifest = json.loads((tmp_path / "out/manifest.json").read_text())
    assert manifest["input_hashes"][prefix + "logical_retrieval_units.jsonl"] == _sha(
        new / "logical_retrieval_units.jsonl"
    )
    assert manifest["input_hashes"][prefix + "run.json"] == _sha(new / "run.json")
    assert receipt["replaced_input_hashes_v49"][prefix + "run.json"] == _sha(old / "run.json")


def test_stops_when_input_hashes_do_not_hold_the_v49_entry(tmp_path):
    prefix = "/project/data/logical_units/"
    old, new, graph, _ = _build(
        tmp_path,
        {prefix + "logical_retrieval_units.jsonl": "0" * 64, prefix + "run.json": "0" * 64},
    )
    with pytest.raises(ValueError, match="input_hashes"):
        refresh(
            graph,
            old / "logical_retrieval_units.jsonl",
            new / "logical_retrieval_units.jsonl",
            tmp_path / "out",
        )
