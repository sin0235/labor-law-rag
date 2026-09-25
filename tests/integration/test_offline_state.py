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
    packet_dir = root / "data/interim/expand/double_review/2026-09-04/lineage_repair_2026-09-25"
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


def test_audit_exit_code_is_nonzero_only_for_integrity_or_requested_consumer(tmp_path):
    root = active_review_fixture(tmp_path, reviewer_a_done=791, reviewer_b_done=0)
    assert audit_offline_state(root)[1] == 0
    assert audit_offline_state(root, consumer="normative_snapshot")[1] == 1

    manifest = root / "data/manifests/expand/augmented/official_sources_2026-09-04.json"
    data = json.loads(manifest.read_text(encoding="utf-8"))
    data["active_catalog_sha256"] = "0" * 64
    manifest.write_text(json.dumps(data) + "\n", encoding="utf-8")
    assert audit_offline_state(root)[1] == 2
