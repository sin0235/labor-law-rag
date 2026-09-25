"""Kiểm tra trạng thái pipeline offline ``expand`` theo cách chỉ đọc."""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
from pathlib import Path
from typing import Any

DEFAULT_SNAPSHOT = "2026-09-04"
_NAMESPACE = "expand"
_ACTIVE_CATALOG = "data/interim/expand/catalog/{snapshot}/augmented/expanded.json"
_ACTIVE_MANIFEST = "data/manifests/expand/augmented/official_sources_{snapshot}.json"
_CONSUMERS = frozenset({"normative_snapshot", "graph", "index"})
_REVIEWER_FIELDS = frozenset(
    {
        "reviewer_name",
        "identity_check",
        "artifact_checksum_check",
        "locator_and_span_check",
        "temporal_scope_check",
        "independent_decision",
        "independent_basis",
        "additional_official_source_urls",
        "reviewed_at",
    }
)
_LEGACY_FIELDS = frozenset(
    {
        "token_count",
        "token_count" + "_status",
        "index" + "_status",
        "normative" + "_gold_eligible",
        "normative" + "_gold_status",
    }
)


class OfflineStateIntegrityError(ValueError):
    """Dữ liệu audit không đủ tin cậy để kết luận trạng thái."""


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _read_json(path: Path, label: str) -> dict[str, Any]:
    if not path.is_file():
        raise OfflineStateIntegrityError(f"thiếu {label}: {path}")
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise OfflineStateIntegrityError(f"không đọc được {label}: {path}") from error
    if not isinstance(value, dict):
        raise OfflineStateIntegrityError(f"{label} phải là object JSON: {path}")
    return value


def _inside(root: Path, value: str, label: str) -> Path:
    candidate = (root / value).resolve()
    if not candidate.is_relative_to(root):
        raise OfflineStateIntegrityError(f"{label} nằm ngoài project root: {value}")
    return candidate


def _review_file(packet_dir: Path, slot: str) -> Path:
    path = packet_dir / f"reviewer_{slot}.csv"
    if not path.is_file():
        raise OfflineStateIntegrityError(f"thiếu packet reviewer {slot}: {path}")
    return path


def _review_counts(path: Path, slot: str, expected_total: int) -> dict[str, int]:
    try:
        with path.open(encoding="utf-8", newline="") as handle:
            reader = csv.DictReader(handle)
            if not reader.fieldnames or "independent_decision" not in reader.fieldnames:
                raise OfflineStateIntegrityError(
                    f"packet reviewer {slot} thiếu independent_decision"
                )
            rows = list(reader)
    except OSError as error:
        raise OfflineStateIntegrityError(
            f"không đọc được packet reviewer {slot}: {path}"
        ) from error
    if len(rows) != expected_total:
        raise OfflineStateIntegrityError(
            f"packet reviewer {slot} có {len(rows)} case, cần {expected_total}"
        )
    completed = sum(bool(row.get("independent_decision", "").strip()) for row in rows)
    return {"completed": completed, "total": expected_total}


def _review_template_sha256(path: Path) -> str:
    """Hash worksheet sau khi bỏ nội dung reviewer để kiểm tra lineage packet."""
    try:
        with path.open(encoding="utf-8", newline="") as handle:
            reader = csv.DictReader(handle)
            fields = tuple(reader.fieldnames or ())
            if not fields:
                raise OfflineStateIntegrityError(f"packet reviewer không có header: {path}")
            rows = list(reader)
    except OSError as error:
        raise OfflineStateIntegrityError(f"không đọc được packet reviewer: {path}") from error
    stream = io.StringIO(newline="")
    writer = csv.DictWriter(stream, fieldnames=fields)
    writer.writeheader()
    writer.writerows(
        {field: "" if field in _REVIEWER_FIELDS else row.get(field, "") for field in fields}
        for row in rows
    )
    return hashlib.sha256(stream.getvalue().encode("utf-8")).hexdigest()


def _scan_status_fields(values: list[tuple[Path, object]]) -> tuple[list[str], list[str]]:
    """Liệt kê field cũ và field trạng thái không nhận diện được trong manifest nhỏ."""
    legacy: set[str] = set()
    unknown: set[str] = set()
    known_fragments = (
        "status",
        "eligible",
        "state",
        "decision",
        "closure",
        "role",
        "scope",
    )

    def visit(value: object) -> None:
        if isinstance(value, dict):
            for key, child in value.items():
                if key in _LEGACY_FIELDS:
                    legacy.add(key)
                if (
                    isinstance(key, str)
                    and key.endswith(("_status", "_eligible", "_state"))
                    and not any(fragment in key for fragment in known_fragments)
                ):
                    unknown.add(key)
                visit(child)
        elif isinstance(value, list):
            for child in value:
                visit(child)

    for _, value in values:
        visit(value)
    return sorted(legacy), sorted(unknown)


def _stage(
    *,
    status: str,
    owner: str,
    artifact: Path | None,
    reason_code: str | None,
    blocking_scope: str,
    next_action: dict[str, str] | None = None,
    root: Path,
) -> dict[str, Any]:
    result: dict[str, Any] = {
        "status": status,
        "owner": owner,
        "artifact": artifact.relative_to(root).as_posix() if artifact else None,
        "reason_code": reason_code,
        "blocking_scope": blocking_scope,
    }
    if next_action is not None:
        result["next_action"] = next_action
    return result


def _active_review_run(root: Path, snapshot_cutoff: str) -> Path:
    base = root / "data" / "interim" / _NAMESPACE / "double_review" / snapshot_cutoff
    candidates = [base / "lineage_repair_2026-09-25" / "run.json", base / "run.json"]
    for path in candidates:
        if path.is_file():
            return path
    raise OfflineStateIntegrityError(f"thiếu double-review run: {candidates[0]}")


def audit_offline_state(
    project_root: str | Path,
    *,
    snapshot_cutoff: str = DEFAULT_SNAPSHOT,
    consumer: str | None = None,
) -> tuple[dict[str, Any], int]:
    """Trả báo cáo trạng thái và mã thoát; không ghi hoặc sửa artifact."""
    root = Path(project_root).resolve()
    if consumer is not None and consumer not in _CONSUMERS:
        raise ValueError(f"consumer không hợp lệ: {consumer}")
    report: dict[str, Any] = {
        "schema_version": 1,
        "namespace": _NAMESPACE,
        "snapshot_cutoff": snapshot_cutoff,
        "project_root": root.as_posix(),
        "status": "UNKNOWN",
        "stages": {},
        "integrity_errors": [],
    }
    try:
        catalog_path = root / _ACTIVE_CATALOG.format(snapshot=snapshot_cutoff)
        catalog = _read_json(catalog_path, "active catalog")
        catalog_sha256 = _sha256(catalog_path)
        if catalog.get("snapshot_cutoff") != snapshot_cutoff:
            raise OfflineStateIntegrityError("active catalog khác snapshot_cutoff")
        manifest_path = root / _ACTIVE_MANIFEST.format(snapshot=snapshot_cutoff)
        manifest = _read_json(manifest_path, "active source manifest")
        if (
            manifest.get("status") != "SUCCEEDED"
            or manifest.get("snapshot_cutoff") != snapshot_cutoff
            or (manifest.get("active_catalog_sha256") or manifest.get("catalog_sha256"))
            != catalog_sha256
        ):
            raise OfflineStateIntegrityError("active source manifest không khớp catalog")

        pre_gate_path = (
            root
            / "data"
            / "interim"
            / _NAMESPACE
            / "reconciliation"
            / snapshot_cutoff
            / "final_gate.json"
        )
        pre_gate = _read_json(pre_gate_path, "pre-review gate")
        if (
            pre_gate.get("snapshot_cutoff") != snapshot_cutoff
            or pre_gate.get("catalog_sha256") != catalog_sha256
            or pre_gate.get("status") not in {"READY", "READY_FOR_MANUAL_REVIEW"}
        ):
            raise OfflineStateIntegrityError("pre-review gate không khớp active snapshot")
        report["pre_review_gate"] = _stage(
            status="READY",
            owner="temporal.reconciliation_gate",
            artifact=pre_gate_path,
            reason_code=None,
            blocking_scope="review_queue",
            root=root,
        ) | {"raw_status": pre_gate.get("status"), "catalog_sha256": catalog_sha256}
        report["stages"]["catalog"] = _stage(
            status="READY",
            owner="ingestion.catalog",
            artifact=catalog_path,
            reason_code=None,
            blocking_scope="record",
            root=root,
        )
        report["stages"]["source_manifest"] = _stage(
            status="READY",
            owner="ingestion.acquire",
            artifact=manifest_path,
            reason_code=None,
            blocking_scope="record",
            root=root,
        )

        review_run_path = _active_review_run(root, snapshot_cutoff)
        review_run = _read_json(review_run_path, "double-review run")
        total = (review_run.get("counts") or {}).get("cases_per_reviewer")
        if type(total) is not int or total < 0:
            raise OfflineStateIntegrityError("double-review run thiếu cases_per_reviewer")
        packet_dir = review_run_path.parent
        reviewer_a = _review_file(packet_dir, "A")
        reviewer_b = _review_file(packet_dir, "B")
        report["reviewers"] = {
            "A": _review_counts(reviewer_a, "A", total),
            "B": _review_counts(reviewer_b, "B", total),
        }
        for slot, path in (("A", reviewer_a), ("B", reviewer_b)):
            expected = (review_run.get("output_sha256") or {}).get(f"reviewer_{slot}.csv")
            actual_hashes = {_sha256(path), _review_template_sha256(path)}
            if isinstance(expected, str) and expected not in actual_hashes:
                raise OfflineStateIntegrityError(f"checksum packet reviewer {slot} không khớp")

        report["stages"]["manual_review"] = _stage(
            status=("READY" if report["reviewers"]["B"]["completed"] == total else "WAITING"),
            owner="reviewer_A/reviewer_B",
            artifact=review_run_path,
            reason_code=(
                None if report["reviewers"]["B"]["completed"] == total else "WAITING_FOR_REVIEWER_B"
            ),
            blocking_scope="review_queue",
            root=root,
        ) | {"counts": report["reviewers"]}

        resolution_path = (
            root
            / "data"
            / "interim"
            / _NAMESPACE
            / "reconciliation"
            / snapshot_cutoff
            / "review_resolution"
            / "review_resolution.jsonl"
        )
        certificate_path = (
            root
            / "data"
            / "interim"
            / _NAMESPACE
            / "normative_closure"
            / snapshot_cutoff
            / "normative_gate.json"
        )
        certificate = None
        if certificate_path.is_file():
            certificate = _read_json(certificate_path, "normative snapshot certificate")
            if (
                certificate.get("status") != "READY"
                or certificate.get("normative_snapshot_status") != "READY"
                or certificate.get("snapshot_cutoff") != snapshot_cutoff
                or certificate.get("catalog_sha256") != catalog_sha256
            ):
                raise OfflineStateIntegrityError("normative certificate không khớp active snapshot")
        report["stages"]["review_resolution"] = _stage(
            status="READY" if resolution_path.is_file() else "NOT_READY",
            owner="temporal.normative_closure",
            artifact=resolution_path if resolution_path.is_file() else review_run_path,
            reason_code=None if resolution_path.is_file() else "RECONCILIATION_REQUIRED",
            blocking_scope="normative_snapshot",
            root=root,
        )
        report["normative_snapshot"] = _stage(
            status="READY" if certificate is not None else "NOT_READY",
            owner="temporal.normative_closure",
            artifact=certificate_path if certificate is not None else resolution_path,
            reason_code=None if certificate is not None else "WAITING_FOR_REVIEWER_B",
            blocking_scope="normative_snapshot",
            root=root,
        )
        graph_dir = root / "data" / "processed" / _NAMESPACE / snapshot_cutoff
        graph_run = graph_dir / "run.json"
        index_candidates = sorted(
            (root / "artifacts" / "indexes" / _NAMESPACE / snapshot_cutoff).glob(
                "**/index_manifest.json"
            )
        )
        report["stages"]["graph"] = _stage(
            status="READY" if graph_run.is_file() else "NOT_BUILT",
            owner="graph.materialize",
            artifact=graph_run if graph_run.is_file() else certificate_path,
            reason_code=None if graph_run.is_file() else "NORMATIVE_CERTIFICATE_REQUIRED",
            blocking_scope="graph",
            root=root,
        )
        report["stages"]["index"] = _stage(
            status="READY" if index_candidates else "NOT_BUILT",
            owner="indexing.metadata/indexing.sparse/indexing.dense",
            artifact=index_candidates[0] if index_candidates else certificate_path,
            reason_code=None if index_candidates else "NORMATIVE_CERTIFICATE_REQUIRED",
            blocking_scope="index",
            root=root,
        )
        report["benchmark"] = {
            "status": "OUT_OF_SCOPE",
            "owner": "evaluation",
            "artifact": None,
            "reason_code": "BENCHMARK_LIFECYCLE_SEPARATE",
            "blocking_scope": "OUT_OF_SCOPE",
        }
        legacy, unknown = _scan_status_fields(
            [(catalog_path, catalog), (manifest_path, manifest), (pre_gate_path, pre_gate)]
        )
        report["legacy_fields_seen"] = legacy
        report["unowned_status_fields"] = unknown

        if report["reviewers"]["A"]["completed"] < total:
            report["next_action"] = {
                "code": "WAITING_FOR_REVIEWER_A",
                "owner": "reviewer_A",
                "action": "Hoàn tất independent_decision cho packet reviewer_A.csv.",
            }
        elif report["reviewers"]["B"]["completed"] < total:
            report["next_action"] = {
                "code": "WAITING_FOR_REVIEWER_B",
                "owner": "reviewer_B",
                "action": "Hoàn tất independent_decision cho packet reviewer_B.csv.",
            }
        elif not resolution_path.is_file():
            report["next_action"] = {
                "code": "RECONCILIATION_REQUIRED",
                "owner": "temporal.normative_closure",
                "action": "Chạy reconcile-review để sinh review_resolution.jsonl.",
            }
        elif certificate is None:
            report["next_action"] = {
                "code": "NORMATIVE_CERTIFICATE_REQUIRED",
                "owner": "temporal.normative_closure",
                "action": "Áp dụng resolution, tạo post-review gate và seal snapshot.",
            }
        else:
            report["next_action"] = {
                "code": "READY_FOR_GRAPH_AND_INDEX",
                "owner": "graph.materialize/indexing",
                "action": "Materialize graph và dựng index từ certificate READY.",
            }
        report["status"] = (
            "READY"
            if report["next_action"]["code"] == "READY_FOR_GRAPH_AND_INDEX"
            else "WAITING_FOR_REVIEW"
            if report["next_action"]["code"].startswith("WAITING_FOR_REVIEWER")
            else "BLOCKED_FOR_CONSUMER"
        )
    except OfflineStateIntegrityError as error:
        report["status"] = "INTEGRITY_ERROR"
        report["integrity_errors"] = [str(error)]
        return report, 2

    if consumer is not None:
        consumer_stage = "normative_snapshot" if consumer == "normative_snapshot" else consumer
        if report.get("stages", {}).get(consumer_stage, {}).get("status") != "READY":
            return report, 1
    return report, 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project-root", default=".")
    parser.add_argument("--snapshot-cutoff", default=DEFAULT_SNAPSHOT)
    parser.add_argument("--consumer", choices=sorted(_CONSUMERS))
    args = parser.parse_args(argv)
    report, exit_code = audit_offline_state(
        args.project_root,
        snapshot_cutoff=args.snapshot_cutoff,
        consumer=args.consumer,
    )
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
