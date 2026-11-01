import json

from labor_law_rag.chunking.logical_units import _unit
from labor_law_rag.graph.materialize import _edge

DEAD_FIELDS = {
    "token_count",
    "token_count_status",
    "index_status",
    "normative_gold_eligible",
    "normative_gold_status",
    "normative_snapshot_status",
    "normative_graph_status",
}


def test_logical_unit_writer_does_not_emit_dead_fields():
    row = _unit(
        source_type="PROVISION_VERSION",
        source_id="version-1",
        unit_type="PROVISION_VERSION",
        header_lines=["[DOCUMENT] 01/2025/TT-X"],
        text_raw="Nội dung",
        provenance={"artifact_id": "artifact-1"},
        temporal={},
        snapshot_cutoff="2026-09-04",
        verification_status="VERIFIED",
        normative_retrieval_eligible=True,
    )
    assert DEAD_FIELDS.isdisjoint(row)


def test_graph_edge_writer_does_not_emit_benchmark_flag():
    edge = _edge(
        "REFERENCES",
        "PROVISION_VERSION",
        "version-1",
        "PROVISION_VERSION",
        "version-2",
        snapshot_id="snapshot_2026-09-04",
        raw={"relation_id": "relation-1", "source_span_start": 0, "source_span_end": 8},
    )
    assert edge is not None
    assert DEAD_FIELDS.isdisjoint(edge)


def test_legacy_logical_unit_fields_are_not_copied_to_metadata_index(tmp_path):
    from labor_law_rag.indexing.metadata import build_metadata_index
    from tests.integration.test_metadata_index import _fixture

    units_path, catalog_path, output_dir, rows = _fixture(tmp_path)
    rows[0]["token_count_status"] = "PENDING_MODEL_TOKENIZER"
    rows[0]["normative_gold_eligible"] = False
    units_path.write_text(
        "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows), encoding="utf-8"
    )
    # run.json được cập nhật để fixture migration vẫn có lineage hợp lệ.
    run_path = units_path.parent / "run.json"
    run = json.loads(run_path.read_text(encoding="utf-8"))
    run["output_sha256"]["logical_retrieval_units.jsonl"] = (
        __import__("hashlib").sha256(units_path.read_bytes()).hexdigest()
    )
    run_path.write_text(json.dumps(run) + "\n", encoding="utf-8")

    build_metadata_index(units_path, catalog_path, output_dir, "expand")
    metadata_rows = [
        json.loads(line)
        for line in (output_dir / "metadata.jsonl").read_text(encoding="utf-8").splitlines()
    ]
    assert all(DEAD_FIELDS.isdisjoint(row) for row in metadata_rows)
