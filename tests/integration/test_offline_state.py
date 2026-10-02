import csv
import hashlib
import json
from pathlib import Path

import numpy as np

from labor_law_rag.temporal.offline_state import audit_offline_state

SNAPSHOT = "2026-09-04"


def _write_json(path: Path, value: dict) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False) + "\n", encoding="utf-8")
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _write_reviewer(path: Path, slot: str, total: int, completed: int) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=["reviewer_slot", "independent_decision"])
        writer.writeheader()
        for index in range(total):
            writer.writerow(
                {
                    "reviewer_slot": slot,
                    "independent_decision": "KEEP_UNKNOWN" if index < completed else "",
                }
            )


def _write_jsonl(path: Path, rows: list[dict]) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    content = "".join(json.dumps(row, separators=(",", ":")) + "\n" for row in rows)
    path.write_text(content, encoding="utf-8")
    return hashlib.sha256(content.encode()).hexdigest()


def _write_complete_b0_index_bundle(root: Path) -> tuple[Path, Path]:
    catalog_path = root / "data/interim/expand/catalog/2026-09-04/augmented/expanded.json"
    catalog_sha = hashlib.sha256(catalog_path.read_bytes()).hexdigest()
    b0_dir = root / "data/interim/expand/b0_articles/2026-09-04/binary-scope-2026-10-01"
    units_path = b0_dir / "logical_retrieval_units.jsonl"
    units_sha = _write_jsonl(units_path, [{"unit_id": "window-1"}])
    coverage_path = b0_dir / "coverage_report.json"
    coverage_sha = _write_json(
        coverage_path,
        {
            "status": "SUCCEEDED",
            "counts": {"blocker_count": 0, "retrieval_windows": 1, "article_versions": 1},
        },
    )
    run_path = b0_dir / "run.json"
    run_sha = _write_json(
        run_path,
        {
            "status": "SUCCEEDED",
            "snapshot_cutoff": SNAPSHOT,
            "catalog_sha256": catalog_sha,
            "counts": {"blocker_count": 0, "retrieval_windows": 1, "article_versions": 1},
            "output_sha256": {"logical_retrieval_units.jsonl": units_sha},
        },
    )
    index_root = root / "artifacts/indexes/expand/2026-09-04/b0/binary-scope-2026-10-01"
    metadata_dir = index_root / "metadata"
    metadata_sha = _write_jsonl(metadata_dir / "metadata.jsonl", [{"unit_id": "window-1"}])
    lookup_sha = _write_json(
        metadata_dir / "exact_reference_lookup.json", {"schema_version": 1, "references": {}}
    )
    metadata_manifest_path = metadata_dir / "index_manifest.json"
    metadata_manifest_sha = _write_json(
        metadata_manifest_path,
        {
            "status": "SUCCEEDED",
            "index_type": "METADATA_EXACT",
            "namespace": "expand",
            "snapshot_cutoff": SNAPSHOT,
            "catalog_sha256": catalog_sha,
            "inputs": {
                "logical_retrieval_units.jsonl": {"sha256": units_sha},
                "run.json": {"sha256": run_sha},
            },
            "counts": {"metadata_rows": 1},
            "output_sha256": {
                "metadata.jsonl": metadata_sha,
                "exact_reference_lookup.json": lookup_sha,
            },
        },
    )

    sparse_dir = index_root / "sparse"
    sparse_content = b'{"unit_ids":["window-1"]}\n'
    sparse_dir.mkdir(parents=True)
    (sparse_dir / "row_id_to_unit_id.json").write_bytes(sparse_content)
    sparse_native = sparse_dir / "bm25/data.bin"
    sparse_native.parent.mkdir(parents=True)
    sparse_native.write_bytes(b"bm25-index")
    sparse_manifest_sha = _write_json(
        sparse_dir / "sparse_manifest.json",
        {
            "status": "SUCCEEDED",
            "index_type": "SPARSE_BM25",
            "namespace": "expand",
            "snapshot_cutoff": SNAPSHOT,
            "catalog_sha256": catalog_sha,
            "inputs": {
                "logical_retrieval_units.jsonl": {"sha256": units_sha},
                "metadata_index_manifest.json": {"sha256": metadata_manifest_sha},
            },
            "counts": {"documents": 1},
            "output_sha256": {
                "row_id_to_unit_id.json": hashlib.sha256(sparse_content).hexdigest(),
                "bm25/data.bin": hashlib.sha256(b"bm25-index").hexdigest(),
            },
        },
    )
    del sparse_manifest_sha

    dense_dir = index_root / "dense"
    dense_dir.mkdir(parents=True)
    embeddings_path = dense_dir / "embeddings.npy"
    np.save(embeddings_path, np.zeros((1, 1024), dtype=np.float32))
    dense_mapping = b'{"row_id":0,"unit_id":"window-1"}\n'
    (dense_dir / "row_id_to_unit_id.jsonl").write_bytes(dense_mapping)
    _write_json(
        dense_dir / "dense_manifest.json",
        {
            "status": "SUCCEEDED",
            "index_type": "DENSE_BGE_M3",
            "namespace": "expand",
            "snapshot_cutoff": SNAPSHOT,
            "catalog_sha256": catalog_sha,
            "model": {"name": "BAAI/bge-m3", "embedding_dimension": 1024},
            "inputs": {
                "logical_retrieval_units.jsonl": {"sha256": units_sha},
                "run.json": {"sha256": run_sha},
                "coverage_report.json": {"sha256": coverage_sha},
            },
            "counts": {"windows": 1},
            "output_sha256": {
                "embeddings.npy": hashlib.sha256(embeddings_path.read_bytes()).hexdigest(),
                "row_id_to_unit_id.jsonl": hashlib.sha256(dense_mapping).hexdigest(),
            },
        },
    )
    return index_root, embeddings_path


def active_review_fixture(tmp_path: Path, *, reviewer_a_done: int, reviewer_b_done: int) -> Path:
    root = tmp_path
    catalog = root / "data/interim/expand/catalog/2026-09-04/augmented/expanded.json"
    catalog_sha = _write_json(
        catalog,
        {"schema_version": 2, "snapshot_cutoff": SNAPSHOT, "artifacts": []},
    )
    _write_json(
        root / "data/manifests/expand/augmented/official_sources_2026-09-04.json",
        {
            "schema_version": 3,
            "status": "SUCCEEDED",
            "snapshot_cutoff": SNAPSHOT,
            "active_catalog_sha256": catalog_sha,
            "catalog_sha256": catalog_sha,
            "artifacts": [],
        },
    )
    _write_json(
        root / "data/interim/expand/reconciliation/2026-09-04/final_gate.json",
        {
            "status": "READY_FOR_MANUAL_REVIEW",
            "snapshot_cutoff": SNAPSHOT,
            "catalog_sha256": catalog_sha,
        },
    )
    packet_dir = root / "data/interim/expand/double_review/2026-09-04"
    _write_reviewer(packet_dir / "reviewer_A.csv", "A", 791, reviewer_a_done)
    _write_reviewer(packet_dir / "reviewer_B.csv", "B", 791, reviewer_b_done)
    _write_json(
        packet_dir / "run.json",
        {
            "status": "READY_FOR_INDEPENDENT_REVIEW",
            "master_csv": "data/interim/expand/manual_review/2026-09-04/lineage_repair_2026-09-25/manual_review_master.csv",
            "counts": {"cases_per_reviewer": 791},
            "output_sha256": {
                "reviewer_A.csv": hashlib.sha256(
                    (packet_dir / "reviewer_A.csv").read_bytes()
                ).hexdigest(),
                "reviewer_B.csv": hashlib.sha256(
                    (packet_dir / "reviewer_B.csv").read_bytes()
                ).hexdigest(),
            },
        },
    )
    return root


def test_audit_reports_review_wait_without_failing_integrity(tmp_path):
    root = active_review_fixture(tmp_path, reviewer_a_done=791, reviewer_b_done=0)

    report, exit_code = audit_offline_state(root)

    assert exit_code == 0
    assert report["pre_review_gate"]["status"] == "READY"
    assert report["reviewers"]["A"] == {"completed": 791, "total": 791}
    assert report["reviewers"]["B"] == {"completed": 0, "total": 791}
    assert report["next_action"]["code"] == "WAITING_FOR_REVIEWER_B"
    assert report["benchmark"]["blocking_scope"] == "OUT_OF_SCOPE"


def test_audit_prefers_canonical_packet_over_legacy_packet(tmp_path):
    root = active_review_fixture(tmp_path, reviewer_a_done=791, reviewer_b_done=0)
    current = root / "data/interim/expand/double_review/2026-09-04"
    legacy = current / "lineage_repair_2026-09-25"
    legacy.mkdir()
    for name in ("reviewer_A.csv", "reviewer_B.csv", "run.json"):
        (legacy / name).write_bytes((current / name).read_bytes())
    _write_reviewer(legacy / "reviewer_B.csv", "B", 791, 791)
    run = json.loads((legacy / "run.json").read_text(encoding="utf-8"))
    run["output_sha256"]["reviewer_B.csv"] = hashlib.sha256(
        (legacy / "reviewer_B.csv").read_bytes()
    ).hexdigest()
    _write_json(legacy / "run.json", run)

    report, exit_code = audit_offline_state(root)

    assert exit_code == 0
    assert report["reviewers"]["B"]["completed"] == 0
    assert report["stages"]["manual_review"]["status"] == "WAITING"


def test_audit_exit_code_is_nonzero_only_for_integrity_or_requested_consumer(tmp_path):
    root = active_review_fixture(tmp_path, reviewer_a_done=791, reviewer_b_done=0)
    assert audit_offline_state(root)[1] == 0
    assert audit_offline_state(root, consumer="normative_snapshot")[1] == 1

    manifest = root / "data/manifests/expand/augmented/official_sources_2026-09-04.json"
    data = json.loads(manifest.read_text(encoding="utf-8"))
    data["active_catalog_sha256"] = "0" * 64
    manifest.write_text(json.dumps(data) + "\n", encoding="utf-8")
    assert audit_offline_state(root)[1] == 2


def test_audit_requires_both_reviewers_before_manual_review_ready(tmp_path):
    root = active_review_fixture(tmp_path, reviewer_a_done=790, reviewer_b_done=791)

    report, exit_code = audit_offline_state(root)

    assert exit_code == 0
    assert report["stages"]["manual_review"]["status"] == "WAITING"
    assert report["stages"]["manual_review"]["reason_code"] == "WAITING_FOR_REVIEWER_A"
    assert report["normative_snapshot"]["reason_code"] == "WAITING_FOR_REVIEWER_A"
    assert report["next_action"]["code"] == "WAITING_FOR_REVIEWER_A"


def test_audit_rejects_ready_certificate_with_incomplete_review(tmp_path):
    root = active_review_fixture(tmp_path, reviewer_a_done=790, reviewer_b_done=791)
    catalog = root / "data/interim/expand/catalog/2026-09-04/augmented/expanded.json"
    _write_json(
        root / "data/interim/expand/normative_closure/2026-09-04/normative_gate.json",
        {
            "status": "READY",
            "normative_snapshot_status": "READY",
            "snapshot_cutoff": SNAPSHOT,
            "catalog_sha256": hashlib.sha256(catalog.read_bytes()).hexdigest(),
        },
    )

    report, exit_code = audit_offline_state(root, consumer="normative_snapshot")

    assert exit_code == 2
    assert report["status"] == "INTEGRITY_ERROR"


def test_audit_does_not_mark_index_ready_from_one_metadata_manifest(tmp_path):
    root = active_review_fixture(tmp_path, reviewer_a_done=791, reviewer_b_done=0)
    _write_json(
        root / "artifacts/indexes/expand/2026-09-04/b0/metadata/index_manifest.json",
        {"status": "SUCCEEDED"},
    )

    report, exit_code = audit_offline_state(root, consumer="index")

    assert exit_code == 1
    assert report["stages"]["index"]["status"] == "NOT_BUILT"
    assert report["stages"]["index"]["reason_code"] == "B0_INDEX_BUNDLE_INCOMPLETE"


def test_audit_verifies_named_three_channel_b0_bundle(tmp_path):
    root = active_review_fixture(tmp_path, reviewer_a_done=791, reviewer_b_done=0)
    index_root, embeddings_path = _write_complete_b0_index_bundle(root)

    report, exit_code = audit_offline_state(root, consumer="index")

    assert exit_code == 0, report["integrity_errors"]
    assert report["stages"]["index"]["status"] == "READY"
    assert report["stages"]["index"]["artifact"] == (
        "artifacts/indexes/expand/2026-09-04/b0/binary-scope-2026-10-01/metadata/index_manifest.json"
    )

    embeddings_path.write_bytes(b"tampered")
    report, exit_code = audit_offline_state(root, consumer="index")

    assert exit_code == 2
    assert report["status"] == "INTEGRITY_ERROR"
    assert (index_root / "dense/dense_manifest.json").is_file()


def test_audit_uses_materializer_graph_path(tmp_path):
    root = active_review_fixture(tmp_path, reviewer_a_done=791, reviewer_b_done=791)
    catalog = root / "data/interim/expand/catalog/2026-09-04/augmented/expanded.json"
    manifest = root / "data/manifests/expand/augmented/official_sources_2026-09-04.json"
    pre_gate = root / "data/interim/expand/reconciliation/2026-09-04/final_gate.json"
    resolution = (
        root
        / "data/interim/expand/reconciliation/2026-09-04/review_resolution/review_resolution.jsonl"
    )
    resolution.parent.mkdir(parents=True, exist_ok=True)
    resolution.write_text("{}\n", encoding="utf-8")
    packet = root / "data/interim/expand/double_review/2026-09-04"
    inputs = (
        pre_gate,
        resolution,
        packet / "run.json",
        packet / "reviewer_A.csv",
        packet / "reviewer_B.csv",
    )
    certificate_sha = _write_json(
        root / "data/interim/expand/normative_closure/2026-09-04/normative_gate.json",
        {
            "status": "READY",
            "normative_snapshot_status": "READY",
            "snapshot_cutoff": SNAPSHOT,
            "catalog_sha256": hashlib.sha256(catalog.read_bytes()).hexdigest(),
            "pre_review_gate_sha256": hashlib.sha256(pre_gate.read_bytes()).hexdigest(),
            "review_resolution_sha256": hashlib.sha256(resolution.read_bytes()).hexdigest(),
            "input_hashes": {
                path.relative_to(root).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
                for path in inputs
            },
        },
    )
    graph_dir = root / "data/processed/graph/expand/2026-09-04"
    output_sha = _write_json(graph_dir / "graph_nodes.jsonl", {"node": "example"})
    _write_json(
        graph_dir / "run.json",
        {
            "status": "SUCCEEDED",
            "normative_graph_status": "READY",
            "graph_role": "NORMATIVE",
            "snapshot_cutoff": SNAPSHOT,
            "input_hashes": {
                manifest.relative_to(root).as_posix(): hashlib.sha256(
                    manifest.read_bytes()
                ).hexdigest(),
                "data/interim/expand/normative_closure/2026-09-04/normative_gate.json": certificate_sha,
            },
            "output_sha256": {"graph_nodes.jsonl": output_sha},
        },
    )

    report, exit_code = audit_offline_state(root, consumer="graph")

    assert exit_code == 0
    assert report["stages"]["graph"]["status"] == "READY"
    assert audit_offline_state(root, consumer="normative_snapshot")[1] == 0
