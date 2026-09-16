"""Chuyển decision review sang catalog superset khi toàn bộ input liên quan giữ nguyên."""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
from datetime import UTC, datetime
from pathlib import Path


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def artifacts(path: Path) -> dict[str, dict]:
    return {row["artifact_key"]: row for row in load(path)["artifacts"]}


def queue_ids(path: Path) -> set[str]:
    return {
        json.loads(line)["relation_candidate_id"]
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("old_decisions", type=Path)
    parser.add_argument("old_catalog", type=Path)
    parser.add_argument("new_catalog", type=Path)
    parser.add_argument("old_manifest", type=Path)
    parser.add_argument("new_manifest", type=Path)
    parser.add_argument("old_queue", type=Path)
    parser.add_argument("new_queue", type=Path)
    parser.add_argument("old_domain_run", type=Path)
    parser.add_argument("new_domain_run", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()

    old_decisions = load(args.old_decisions)
    old_catalog = artifacts(args.old_catalog)
    new_catalog = artifacts(args.new_catalog)
    old_manifest = artifacts(args.old_manifest)
    new_manifest = artifacts(args.new_manifest)
    old_queue_sha = sha256(args.old_queue)
    new_queue_sha = sha256(args.new_queue)
    old_run = load(args.old_domain_run)
    new_run = load(args.new_domain_run)

    if old_queue_sha != new_queue_sha:
        raise SystemExit("queue review không byte-for-byte giống nhau")
    if set(old_catalog) - set(new_catalog):
        raise SystemExit("catalog mới làm mất artifact cũ")
    if any(old_catalog[key] != new_catalog[key] for key in old_catalog):
        raise SystemExit("catalog chung có artifact bị thay đổi")
    common_manifest = set(old_manifest) & set(new_manifest)
    fields = ("source_url", "source_id", "document_key", "sha256", "storage_path", "quality_status")
    if any(
        old_manifest[key].get(field) != new_manifest[key].get(field)
        for key in common_manifest
        for field in fields
    ):
        raise SystemExit("manifest chung có record bị thay đổi")

    old_inputs = old_run.get("inputs", {})
    new_inputs = new_run.get("inputs", {})
    ignored = {
        "domain_relation_review_decisions.json",
        "source_manifest.json",
        "review_source_queue.jsonl",
    }
    if any(
        old_inputs.get(key) != new_inputs.get(key)
        for key in set(old_inputs) | set(new_inputs)
        if key not in ignored
    ):
        raise SystemExit("input domain-relations liên quan bị thay đổi")

    decision_ids = {row.get("relation_candidate_id") for row in old_decisions.get("decisions", [])}
    new_ids = queue_ids(args.new_queue)
    if decision_ids != new_ids or len(decision_ids) != 302:
        raise SystemExit("decision IDs không khớp queue 302 case")
    if old_decisions.get("review_source_queue_sha256") != new_queue_sha:
        raise SystemExit("decision không khóa đúng queue mới")
    if old_decisions.get("review_source_queue_count") != 302:
        raise SystemExit("decision count không phải 302")
    if (
        old_decisions.get("normative_graph_eligible") is not False
        or old_decisions.get("normative_gold_eligible") is not False
    ):
        raise SystemExit("decision review đã mở normative eligibility")

    migrated = dict(old_decisions)
    migrated["catalog_sha256"] = sha256(args.new_catalog)
    queue_path = args.output.parent / "review_queue" / "priority_relation_review_queue.jsonl"
    queue_path.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(args.new_queue, queue_path)
    queue_run = {
        "schema_version": 1,
        "status": "SUCCEEDED",
        "snapshot_cutoff": load(args.new_catalog)["snapshot_cutoff"],
        "catalog_sha256": migrated["catalog_sha256"],
        "counts": {"priority_relation_review_queue": 302},
        "output_sha256": {"priority_relation_review_queue.jsonl": sha256(queue_path)},
    }
    (queue_path.parent / "run.json").write_text(
        json.dumps(queue_run, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    migrated["review_source_queue_path"] = "review_queue/priority_relation_review_queue.jsonl"
    migrated["migration"] = {
        "type": "PROVENANCE_PRESERVING_CATALOG_SUPERSET",
        "previous_catalog_sha256": old_decisions["catalog_sha256"],
        "previous_decisions_sha256": sha256(args.old_decisions),
        "old_queue_sha256": old_queue_sha,
        "new_queue_sha256": new_queue_sha,
        "common_catalog_artifacts": len(old_catalog),
        "added_catalog_artifacts": len(set(new_catalog) - set(old_catalog)),
        "common_manifest_records_verified": len(common_manifest),
        "input_equivalence_verified": True,
        "migrated_at": datetime.now(UTC).isoformat(),
        "reviewer": "Trần Phúc Toàn",
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(migrated, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(json.dumps(migrated["migration"], ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
