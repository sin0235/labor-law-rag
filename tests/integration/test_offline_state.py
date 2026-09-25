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


def _write_jsonl(path: Path, rows: list[dict]) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    content = "".join(json.dumps(row, separators=(",", ":")) + "\n" for row in rows)
    path.write_text(content, encoding="utf-8")
    return hashlib.sha256(content.encode()).hexdigest()


def _write_complete_b0_index_bundle(root: Path) -> tuple[Path, Path]:
    catalog_path = root / "data/interim/expand/catalog/2026-09-04/augmented/expanded.json"
    catalog_sha = hashlib.sha256(catalog_path.read_bytes()).hexdigest()
    b0_dir = root / "data/interim/expand/b0_articles/2026-09-04"
    units_path = b0_dir / "logical_retrieval_units.jsonl"
    units_sha = _write_jsonl(
        units_path,
        [
            {
                "unit_id": "window-1",
                "unit_type": "PROVISION_VERSION",
                "source_entity_id": "article-version-1",
                "retrieval_text": "Điều mẫu.",
            }
        ],
    )
    coverage_path = b0_dir / "coverage_report.json"
    coverage_sha = _write_json(
        coverage_path,
        {
            "status": "SUCCEEDED",
            "snapshot_cutoff": SNAPSHOT,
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
            "logical_units_run_id": "logical-units-run-1",
            "counts": {
                "blocker_count": 0,
                "retrieval_windows": 1,
                "article_versions": 1,
            },
            "output_sha256": {
                "logical_retrieval_units.jsonl": units_sha,
                "coverage_report.json": coverage_sha,
            },
        },
    )
    index_root = root / "artifacts/indexes/expand/2026-09-04/b0"
    metadata_dir = index_root / "metadata"
    metadata_sha = _write_jsonl(
        metadata_dir / "metadata.jsonl", [{"row_id": 0, "unit_id": "window-1"}]
    )
    lookup_sha = _write_json(
        metadata_dir / "exact_reference_lookup.json", {"schema_version": 1, "references": {}}
    )
    metadata_manifest = {
        "schema_version": 1,
        "status": "SUCCEEDED",
        "index_type": "METADATA_EXACT",
        "namespace": "expand",
        "snapshot_cutoff": SNAPSHOT,
        "catalog_sha256": catalog_sha,
        "source_run_id": "logical-units-run-1",
        "inputs": {
            "catalog.json": {"sha256": catalog_sha},
            "logical_retrieval_units.jsonl": {"sha256": units_sha},
            "run.json": {"sha256": run_sha},
        },
        "counts": {"metadata_rows": 1},
        "output_sha256": {
            "metadata.jsonl": metadata_sha,
            "exact_reference_lookup.json": lookup_sha,
        },
    }
    metadata_manifest_path = metadata_dir / "index_manifest.json"
    metadata_manifest_sha = _write_json(metadata_manifest_path, metadata_manifest)

    sparse_dir = index_root / "sparse"
    sparse_outputs = {
        "bm25/data.bin": b"bm25",
        "row_id_to_unit_id.json": b'{"schema_version":1,"row_ids":[0],"unit_ids":["window-1"]}\n',
        "tokenizer.json": b'{"schema_version":1}\n',
    }
    sparse_dir.mkdir(parents=True)
    sparse_hashes = {}
    for name, content in sparse_outputs.items():
        output = sparse_dir / name
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_bytes(content)
        sparse_hashes[name] = hashlib.sha256(content).hexdigest()
    _write_json(
        sparse_dir / "sparse_manifest.json",
        {
            "schema_version": 1,
            "status": "SUCCEEDED",
            "index_type": "SPARSE_BM25",
            "namespace": "expand",
            "snapshot_cutoff": SNAPSHOT,
            "catalog_sha256": catalog_sha,
            "inputs": {
                "logical_retrieval_units.jsonl": {"sha256": units_sha},
                "metadata_index_manifest.json": {"sha256": metadata_manifest_sha},
            },
            "document_statistics": {"documents": 1},
            "counts": {"documents": 1, "native_index_files": 1},
            "output_sha256": sparse_hashes,
        },
    )

    dense_dir = index_root / "dense"
    dense_outputs = {
        "embeddings.npy": b"npy-fixture",
        "row_id_to_unit_id.jsonl": b'{"row_id":0,"unit_id":"window-1"}\n',
    }
    dense_dir.mkdir(parents=True)
    dense_hashes = {}
    for name, content in dense_outputs.items():
        output = dense_dir / name
        output.write_bytes(content)
        dense_hashes[name] = hashlib.sha256(content).hexdigest()
    _write_json(
        dense_dir / "dense_manifest.json",
        {
            "schema_version": 1,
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
                "input_manifest.json": {"sha256": "a" * 64},
            },
            "coverage": {"status": "SUCCEEDED", "blocker_count": 0},
            "counts": {"windows": 1, "article_versions": 1},
            "output_sha256": dense_hashes,
        },
    )
    return index_root, dense_dir / "embeddings.npy"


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


def test_audit_does_not_trust_a_ghost_index_manifest(tmp_path, monkeypatch):
    root = active_review_fixture(tmp_path, reviewer_a_done=791, reviewer_b_done=0)
    index_root = root / "artifacts/indexes/expand/2026-09-04"
    original_glob = Path.glob

    def ghost_manifest(directory: Path, pattern: str):
        if directory == index_root and pattern == "**/index_manifest.json":
            return iter([directory / "b0/metadata/index_manifest.json"])
        return original_glob(directory, pattern)

    monkeypatch.setattr(Path, "glob", ghost_manifest)

    report, exit_code = audit_offline_state(root)

    assert exit_code == 0
    assert report["stages"]["index"]["status"] == "NOT_BUILT"


def test_audit_requires_a_checksum_verified_three_channel_b0_bundle(tmp_path):
    root = active_review_fixture(tmp_path, reviewer_a_done=791, reviewer_b_done=0)
    index_root, dense_embeddings = _write_complete_b0_index_bundle(root)

    report, exit_code = audit_offline_state(root, consumer="index")

    assert exit_code == 0, report["integrity_errors"]
    assert report["stages"]["index"]["status"] == "READY"
    assert report["stages"]["index"]["windows"] == 1

    dense_embeddings.write_bytes(b"tampered")
    report, exit_code = audit_offline_state(root, consumer="index")

    assert exit_code == 2
    assert report["status"] == "INTEGRITY_ERROR"
    assert (index_root / "dense/dense_manifest.json").is_file()
