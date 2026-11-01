import csv
import hashlib
import json
from pathlib import Path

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


def active_review_fixture(tmp_path: Path, *, reviewer_a_done: int, reviewer_b_done: int) -> Path:
    root = tmp_path
    catalog = root / "data/processed/expand/2026-09-04/offline/catalog/expanded.json"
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
        root / "data/processed/expand/2026-09-04/offline/reconciliation/final_gate.json",
        {
            "status": "READY_FOR_MANUAL_REVIEW",
            "snapshot_cutoff": SNAPSHOT,
            "catalog_sha256": catalog_sha,
        },
    )
    packet_dir = root / "data/processed/expand/2026-09-04/offline/double_review"
    _write_reviewer(packet_dir / "reviewer_A.csv", "A", 791, reviewer_a_done)
    _write_reviewer(packet_dir / "reviewer_B.csv", "B", 791, reviewer_b_done)
    _write_json(
        packet_dir / "run.json",
        {
            "status": "READY_FOR_INDEPENDENT_REVIEW",
            "master_csv": "data/processed/expand/2026-09-04/offline/manual_review/lineage_repair_2026-09-25/manual_review_master.csv",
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

    report, exit_code = audit_offline_state(root, legacy_review_audit=True)

    assert exit_code == 0
    assert report["pre_review_gate"]["status"] == "READY"
    assert report["reviewers"]["A"] == {"completed": 791, "total": 791}
    assert report["reviewers"]["B"] == {"completed": 0, "total": 791}
    assert report["next_action"]["code"] == "SOURCE_GROUNDED_CERTIFICATE_REQUIRED"
    assert report["benchmark"]["blocking_scope"] == "OUT_OF_SCOPE"


def test_audit_prefers_canonical_packet_over_legacy_packet(tmp_path):
    root = active_review_fixture(tmp_path, reviewer_a_done=791, reviewer_b_done=0)
    current = root / "data/processed/expand/2026-09-04/offline/double_review"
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

    report, exit_code = audit_offline_state(root, legacy_review_audit=True)

    assert exit_code == 0
    assert report["reviewers"]["B"]["completed"] == 0
    assert report["stages"]["manual_review"]["status"] == "HISTORICAL"


def test_audit_exit_code_is_nonzero_only_for_integrity_or_requested_consumer(tmp_path):
    root = active_review_fixture(tmp_path, reviewer_a_done=791, reviewer_b_done=0)
    assert audit_offline_state(root, legacy_review_audit=True)[1] == 0
    assert (
        audit_offline_state(root, legacy_review_audit=True, consumer="normative_snapshot")[1] == 1
    )

    manifest = root / "data/manifests/expand/augmented/official_sources_2026-09-04.json"
    data = json.loads(manifest.read_text(encoding="utf-8"))
    data["active_catalog_sha256"] = "0" * 64
    manifest.write_text(json.dumps(data) + "\n", encoding="utf-8")
    assert audit_offline_state(root, legacy_review_audit=True)[1] == 2


def test_audit_does_not_wait_for_either_corpus_reviewer(tmp_path):
    root = active_review_fixture(tmp_path, reviewer_a_done=790, reviewer_b_done=791)

    report, exit_code = audit_offline_state(root, legacy_review_audit=True)

    assert exit_code == 0
    assert report["stages"]["manual_review"]["status"] == "HISTORICAL"
    assert report["stages"]["manual_review"]["blocking_scope"] == "OUT_OF_SCOPE"
    assert report["normative_snapshot"]["reason_code"] == "SOURCE_GROUNDED_CERTIFICATE_REQUIRED"
    assert report["next_action"]["code"] == "SOURCE_GROUNDED_CERTIFICATE_REQUIRED"


def test_audit_corpus_does_not_require_packet_files(tmp_path):
    root = active_review_fixture(tmp_path, reviewer_a_done=0, reviewer_b_done=0)
    packet = root / "data/processed/expand/2026-09-04/offline/double_review"
    for path in packet.iterdir():
        path.unlink()
    report, code = audit_offline_state(root, legacy_review_audit=True)
    assert code == 0
    assert report["reviewers"] == {}
    assert report["next_action"]["code"] == "SOURCE_GROUNDED_CERTIFICATE_REQUIRED"


def test_audit_rejects_ready_certificate_with_incomplete_review(tmp_path):
    root = active_review_fixture(tmp_path, reviewer_a_done=790, reviewer_b_done=791)
    catalog = root / "data/processed/expand/2026-09-04/offline/catalog/expanded.json"
    _write_json(
        root / "data/processed/expand/2026-09-04/offline/normative_closure/normative_gate.json",
        {
            "status": "READY",
            "snapshot_cutoff": SNAPSHOT,
            "catalog_sha256": hashlib.sha256(catalog.read_bytes()).hexdigest(),
        },
    )

    report, exit_code = audit_offline_state(
        root, legacy_review_audit=True, consumer="normative_snapshot"
    )

    assert exit_code == 2
    assert report["status"] == "INTEGRITY_ERROR"


def test_audit_does_not_mark_index_ready_from_one_metadata_manifest(tmp_path):
    root = active_review_fixture(tmp_path, reviewer_a_done=791, reviewer_b_done=0)
    _write_json(
        root / "data/processed/expand/2026-09-04/indexes/b0/metadata/index_manifest.json",
        {"status": "SUCCEEDED"},
    )

    report, exit_code = audit_offline_state(root, legacy_review_audit=True, consumer="index")

    assert exit_code == 1
    assert report["stages"]["index"]["status"] == "NOT_BUILT"
    assert report["stages"]["index"]["reason_code"] == "B0_INDEX_BUNDLE_INCOMPLETE"


def test_audit_uses_materializer_graph_path(tmp_path):
    root = active_review_fixture(tmp_path, reviewer_a_done=791, reviewer_b_done=791)
    catalog = root / "data/processed/expand/2026-09-04/offline/catalog/expanded.json"
    manifest = root / "data/manifests/expand/augmented/official_sources_2026-09-04.json"
    pre_gate = root / "data/processed/expand/2026-09-04/offline/reconciliation/final_gate.json"
    resolution = (
        root
        / "data/processed/expand/2026-09-04/offline/reconciliation/review_resolution/review_resolution.jsonl"
    )
    resolution.parent.mkdir(parents=True, exist_ok=True)
    resolution.write_text("{}\n", encoding="utf-8")
    packet = root / "data/processed/expand/2026-09-04/offline/double_review"
    inputs = (
        pre_gate,
        resolution,
        packet / "run.json",
        packet / "reviewer_A.csv",
        packet / "reviewer_B.csv",
    )
    certificate_sha = _write_json(
        root / "data/processed/expand/2026-09-04/offline/normative_closure/normative_gate.json",
        {
            "status": "READY",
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
    graph_dir = root / "data/processed/expand/2026-09-04/graph"
    output_sha = _write_json(graph_dir / "graph_nodes.jsonl", {"node": "example"})
    _write_json(
        graph_dir / "run.json",
        {
            "status": "SUCCEEDED",
            "graph_role": "NORMATIVE",
            "snapshot_cutoff": SNAPSHOT,
            "input_hashes": {
                manifest.relative_to(root).as_posix(): hashlib.sha256(
                    manifest.read_bytes()
                ).hexdigest(),
                "data/processed/expand/2026-09-04/offline/normative_closure/normative_gate.json": certificate_sha,
            },
            "output_sha256": {"graph_nodes.jsonl": output_sha},
        },
    )

    report, exit_code = audit_offline_state(root, legacy_review_audit=True, consumer="graph")

    assert exit_code == 0
    assert report["stages"]["graph"]["status"] == "READY"
    assert (
        audit_offline_state(root, legacy_review_audit=True, consumer="normative_snapshot")[1] == 0
    )
