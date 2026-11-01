"""Kiểm tra trạng thái pipeline offline ``expand`` theo cách chỉ đọc."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
from datetime import date
from pathlib import Path
from typing import Any

DEFAULT_SNAPSHOT = "2026-09-04"
_NAMESPACE = "expand"
_ACTIVE_CATALOG = "data/processed/expand/{snapshot}/offline/catalog/expanded.json"
_ACTIVE_MANIFEST = "data/manifests/expand/augmented/official_sources_{snapshot}.json"
_CONSUMERS = frozenset({"normative_snapshot", "graph", "index"})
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


def _verified_index_manifest(path: Path, index_type: str, snapshot: str) -> dict:
    manifest = _read_json(path, f"{index_type} manifest")
    if (
        manifest.get("status") != "SUCCEEDED"
        or manifest.get("namespace") != _NAMESPACE
        or manifest.get("snapshot_cutoff") != snapshot
        or manifest.get("index_type") != index_type
        or not isinstance(manifest.get("output_sha256"), dict)
        or not manifest["output_sha256"]
    ):
        raise OfflineStateIntegrityError(f"{index_type} manifest không hợp lệ")
    for name, expected in manifest["output_sha256"].items():
        relative = Path(name)
        if relative.is_absolute() or ".." in relative.parts:
            raise OfflineStateIntegrityError(f"{index_type} output path không hợp lệ")
        output = path.parent / relative
        if not output.is_file() or _sha256(output) != expected:
            raise OfflineStateIntegrityError(f"{index_type} output SHA không khớp: {name}")
    return manifest


def _b0_index_ready(root: Path, snapshot: str, catalog_sha256: str) -> tuple[bool, Path]:
    """Chỉ báo READY khi ba kênh cùng trỏ một corpus B0 đã khóa hash."""
    base = root / "data/processed/expand" / snapshot / "indexes/b0"
    paths = {
        "metadata": base / "metadata" / "index_manifest.json",
        "sparse": base / "sparse" / "sparse_manifest.json",
        "dense": base / "dense" / "dense_manifest.json",
    }
    if not all(path.is_file() for path in paths.values()):
        return False, base
    b0_dir = root / "data/processed/expand" / snapshot / "offline/b0_articles"
    run_path = b0_dir / "run.json"
    units_path = b0_dir / "logical_retrieval_units.jsonl"
    coverage_path = b0_dir / "coverage_report.json"
    run = _read_json(run_path, "B0 run")
    coverage = _read_json(coverage_path, "B0 coverage")
    units_sha = _sha256(units_path) if units_path.is_file() else None
    if (
        run.get("status") != "SUCCEEDED"
        or run.get("catalog_sha256") != catalog_sha256
        or run.get("snapshot_cutoff") != snapshot
        or run.get("output_sha256", {}).get("logical_retrieval_units.jsonl") != units_sha
        or run.get("counts", {}).get("blocker_count") != 0
        or coverage.get("status") != "SUCCEEDED"
        or coverage.get("counts", {}).get("blocker_count") != 0
    ):
        raise OfflineStateIntegrityError("B0 corpus hoặc coverage không hợp lệ")
    manifests = {
        "metadata": _verified_index_manifest(paths["metadata"], "METADATA_EXACT", snapshot),
        "sparse": _verified_index_manifest(paths["sparse"], "SPARSE_BM25", snapshot),
        "dense": _verified_index_manifest(paths["dense"], "DENSE_BGE_M3", snapshot),
    }
    metadata, sparse, dense = (manifests[name] for name in paths)
    metadata_sha = _sha256(paths["metadata"])
    expected_count = run["counts"]["retrieval_windows"]
    if (
        any(
            manifest.get("catalog_sha256", catalog_sha256) != catalog_sha256
            for manifest in manifests.values()
        )
        or metadata.get("inputs", {}).get("logical_retrieval_units.jsonl", {}).get("sha256")
        != units_sha
        or metadata.get("inputs", {}).get("run.json", {}).get("sha256") != _sha256(run_path)
        or sparse.get("inputs", {}).get("logical_retrieval_units.jsonl", {}).get("sha256")
        != units_sha
        or sparse.get("inputs", {}).get("metadata_index_manifest.json", {}).get("sha256")
        != metadata_sha
        or dense.get("inputs", {}).get("logical_retrieval_units.jsonl", {}).get("sha256")
        != units_sha
        or metadata.get("counts", {}).get("metadata_rows") != expected_count
        or sparse.get("counts", {}).get("documents") != expected_count
        or dense.get("counts", {}).get("windows", dense.get("counts", {}).get("documents"))
        != expected_count
    ):
        raise OfflineStateIntegrityError("ba index B0 không cùng lineage hoặc row count")
    dense_inputs = dense["inputs"]
    if "run.json" in dense_inputs:
        if dense_inputs["run.json"].get("sha256") != _sha256(run_path) or dense_inputs.get(
            "coverage_report.json", {}
        ).get("sha256") != _sha256(coverage_path):
            raise OfflineStateIntegrityError("dense index khác B0 run hoặc coverage")
    elif dense_inputs.get("metadata_index_manifest.json", {}).get("sha256") != metadata_sha:
        raise OfflineStateIntegrityError("dense index khác metadata index")
    receipt_path = paths["dense"].parent / "kaggle_run_receipt.json"
    if receipt_path.is_file():
        receipt = _read_json(receipt_path, "dense receipt")
        if (
            receipt.get("status") != "VERIFIED"
            or receipt.get("artifact", {}).get("manifest_sha256") != _sha256(paths["dense"])
            or receipt.get("dataset", {}).get("b0_windows_sha256") != units_sha
        ):
            raise OfflineStateIntegrityError("dense receipt không khớp bundle B0")
    try:
        import numpy as np

        metadata_rows = [
            json.loads(line)
            for line in (paths["metadata"].parent / "metadata.jsonl").read_text().splitlines()
        ]
        unit_ids = [row["unit_id"] for row in metadata_rows]
        sparse_ids = _read_json(
            paths["sparse"].parent / "row_id_to_unit_id.json", "sparse row mapping"
        )["unit_ids"]
        dense_json = paths["dense"].parent / "row_id_to_unit_id.json"
        if dense_json.is_file():
            dense_ids = _read_json(dense_json, "dense row mapping")["unit_ids"]
        else:
            dense_ids = [
                json.loads(line)["unit_id"]
                for line in (paths["dense"].parent / "row_id_to_unit_id.jsonl")
                .read_text()
                .splitlines()
            ]
        embeddings = np.load(
            paths["dense"].parent / "embeddings.npy", mmap_mode="r", allow_pickle=False
        )
        if (
            len(unit_ids) != expected_count
            or len(set(unit_ids)) != expected_count
            or unit_ids != sparse_ids
            or len(dense_ids) != expected_count
            or set(dense_ids) != set(unit_ids)
            or embeddings.shape != (expected_count, 1024)
            or embeddings.dtype != np.float32
            or not np.isfinite(embeddings).all()
        ):
            raise OfflineStateIntegrityError("B0 row mapping hoặc dense matrix không hợp lệ")
    except (OSError, ValueError, KeyError, TypeError, json.JSONDecodeError) as error:
        if isinstance(error, OfflineStateIntegrityError):
            raise
        raise OfflineStateIntegrityError(
            "không đọc được B0 row mapping hoặc dense matrix"
        ) from error
    return True, base


def _audit_legacy_review_state(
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
            / "data/processed/expand"
            / snapshot_cutoff
            / "offline/reconciliation"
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
            blocking_scope="corpus_integrity",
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

        # Packet cũ chỉ là lịch sử audit; corpus không phụ thuộc sự tồn tại hay tiến độ A/B.
        review_run_path = (
            root / "data/processed/expand" / snapshot_cutoff / "offline/double_review" / "run.json"
        )
        review_run = None
        pending_reviewer = None
        report["reviewers"] = {}
        if review_run_path.is_file():
            try:
                review_run = _read_json(review_run_path, "packet lịch sử")
                total = (review_run.get("counts") or {}).get("cases_per_reviewer")
                if type(total) is not int or total < 0:
                    raise OfflineStateIntegrityError("packet lịch sử thiếu cases_per_reviewer")
                packet_dir = review_run_path.parent
                for slot in ("A", "B"):
                    path = _review_file(packet_dir, slot)
                    report["reviewers"][slot] = _review_counts(path, slot, total)
                pending_reviewer = next(
                    (slot for slot in ("A", "B") if report["reviewers"][slot]["completed"] < total),
                    None,
                )
            except OfflineStateIntegrityError as error:
                report["historical_review_diagnostics"] = [str(error)]
        report["stages"]["manual_review"] = _stage(
            status="HISTORICAL",
            owner="temporal.normative_closure",
            artifact=review_run_path if review_run is not None else None,
            reason_code="CORPUS_DOUBLE_REVIEW_NOT_REQUIRED",
            blocking_scope="OUT_OF_SCOPE",
            root=root,
        ) | {"counts": report["reviewers"]}

        resolution_path = (
            root
            / "data/processed/expand"
            / snapshot_cutoff
            / "offline/reconciliation"
            / "review_resolution"
            / "review_resolution.jsonl"
        )
        certificate_path = (
            root
            / "data/processed/expand"
            / snapshot_cutoff
            / "offline/normative_closure"
            / "normative_gate.json"
        )
        certificate = None
        if certificate_path.is_file():
            certificate = _read_json(certificate_path, "normative snapshot certificate")
            input_hashes = certificate.get("input_hashes")
            legacy_review = certificate.get("double_review_required", True)
            if (
                certificate.get("status") != "READY"
                or type(legacy_review) is not bool
                or certificate.get("snapshot_cutoff") != snapshot_cutoff
                or certificate.get("catalog_sha256") != catalog_sha256
                or certificate.get("pre_review_gate_sha256") != _sha256(pre_gate_path)
                or not isinstance(input_hashes, dict)
                or not input_hashes
            ):
                raise OfflineStateIntegrityError("normative certificate không khớp active snapshot")
            if legacy_review and (
                review_run is None
                or pending_reviewer is not None
                or not resolution_path.is_file()
                or certificate.get("review_resolution_sha256") != _sha256(resolution_path)
                or any(
                    input_hashes.get(path.relative_to(root).as_posix()) != _sha256(path)
                    for path in (
                        review_run_path,
                        _review_file(review_run_path.parent, "A"),
                        _review_file(review_run_path.parent, "B"),
                    )
                )
            ):
                raise OfflineStateIntegrityError("certificate lịch sử không khớp double review")
            if not legacy_review and (
                certificate.get("corpus_policy_revision") != "SOURCE_GROUNDED_CORPUS_V1"
                or certificate.get("benchmark_gold_authorized") is not False
                or certificate.get("review_resolution_sha256") is not None
            ):
                raise OfflineStateIntegrityError("corpus certificate có policy không hợp lệ")
            for relative, expected in input_hashes.items():
                if not isinstance(relative, str) or not isinstance(expected, str):
                    raise OfflineStateIntegrityError(
                        "normative certificate có input hash không hợp lệ"
                    )
                path = _inside(root, relative, "normative certificate input")
                if not path.is_file() or _sha256(path) != expected:
                    raise OfflineStateIntegrityError(
                        "normative certificate có input SHA không khớp"
                    )
        report["stages"]["review_resolution"] = _stage(
            status="HISTORICAL",
            owner="temporal.normative_closure",
            artifact=resolution_path if resolution_path.is_file() else None,
            reason_code="CORPUS_DOUBLE_REVIEW_NOT_REQUIRED",
            blocking_scope="OUT_OF_SCOPE",
            root=root,
        )
        report["normative_snapshot"] = _stage(
            status="READY" if certificate is not None else "NOT_READY",
            owner="temporal.normative_closure",
            artifact=certificate_path if certificate is not None else pre_gate_path,
            reason_code=None if certificate is not None else "SOURCE_GROUNDED_CERTIFICATE_REQUIRED",
            blocking_scope="normative_snapshot",
            root=root,
        )
        graph_dir = root / "data/processed/expand" / snapshot_cutoff / "graph"
        graph_run = graph_dir / "run.json"
        if graph_run.is_file():
            graph = _read_json(graph_run, "normative graph run")
            if (
                certificate is None
                or graph.get("status") != "SUCCEEDED"
                or graph.get("graph_role") != "NORMATIVE"
                or graph.get("snapshot_cutoff") != snapshot_cutoff
                or not isinstance(graph.get("output_sha256"), dict)
                or not graph["output_sha256"]
                or (graph.get("input_hashes") or {}).get(
                    certificate_path.relative_to(root).as_posix()
                )
                != _sha256(certificate_path)
                or (graph.get("input_hashes") or {}).get(manifest_path.relative_to(root).as_posix())
                != _sha256(manifest_path)
            ):
                raise OfflineStateIntegrityError("graph chuẩn không khớp active snapshot")
            for name, expected in (graph.get("output_sha256") or {}).items():
                relative = Path(name)
                path = graph_dir / relative
                if (
                    relative.is_absolute()
                    or ".." in relative.parts
                    or not isinstance(expected, str)
                    or not path.is_file()
                    or _sha256(path) != expected
                ):
                    raise OfflineStateIntegrityError("graph chuẩn có output SHA không khớp")
        index_ready, b0_index_dir = _b0_index_ready(root, snapshot_cutoff, catalog_sha256)
        report["stages"]["graph"] = _stage(
            status="READY" if graph_run.is_file() else "NOT_BUILT",
            owner="graph.materialize",
            artifact=graph_run if graph_run.is_file() else certificate_path,
            reason_code=None if graph_run.is_file() else "NORMATIVE_CERTIFICATE_REQUIRED",
            blocking_scope="graph",
            root=root,
        )
        report["stages"]["index"] = _stage(
            status="READY" if index_ready else "NOT_BUILT",
            owner="indexing.metadata/indexing.sparse/indexing.dense",
            artifact=b0_index_dir / "metadata" / "index_manifest.json"
            if index_ready
            else b0_index_dir,
            reason_code=None if index_ready else "B0_INDEX_BUNDLE_INCOMPLETE",
            blocking_scope="b0_index",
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

        if certificate is None:
            report["next_action"] = {
                "code": "SOURCE_GROUNDED_CERTIFICATE_REQUIRED",
                "owner": "temporal.normative_closure",
                "action": "Kiểm tra nguồn và exclusions, khóa acceptance rồi chạy seal-corpus; không chờ A/B.",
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
            else "BLOCKED_FOR_CONSUMER"
        )
    except OfflineStateIntegrityError as error:
        report["status"] = "INTEGRITY_ERROR"
        report["integrity_errors"] = [str(error)]
        return report, 2

    if consumer is not None:
        stage = (
            report.get("normative_snapshot")
            if consumer == "normative_snapshot"
            else report["stages"].get(consumer)
        )
        if not stage or stage.get("status") != "READY":
            return report, 1
    return report, 0


def audit_offline_state(
    project_root: str | Path,
    *,
    snapshot_cutoff: str = DEFAULT_SNAPSHOT,
    consumer: str | None = None,
    legacy_review_audit: bool = False,
) -> tuple[dict[str, Any], int]:
    """Audit corpus active theo bằng chứng kỹ thuật; A/B chỉ thuộc chế độ lịch sử."""
    if legacy_review_audit:
        return _audit_legacy_review_state(
            project_root, snapshot_cutoff=snapshot_cutoff, consumer=consumer
        )
    if consumer is not None and consumer not in _CONSUMERS:
        raise ValueError(f"consumer không hợp lệ: {consumer}")
    root = Path(project_root).resolve()
    report = {
        "schema_version": 2,
        "namespace": _NAMESPACE,
        "snapshot_cutoff": snapshot_cutoff,
        "project_root": str(root),
        "status": "UNKNOWN",
        "stages": {},
        "corpus_manual_review_required": False,
        "benchmark_gold_authorized": False,
        "integrity_errors": [],
    }
    try:
        if date.fromisoformat(snapshot_cutoff).isoformat() != snapshot_cutoff:
            raise ValueError("invalid snapshot")
        from labor_law_rag.corpus.export import _fingerprint

        catalog_path = root / _ACTIVE_CATALOG.format(snapshot=snapshot_cutoff)
        catalog = _read_json(catalog_path, "active catalog")
        catalog_hash = _fingerprint(catalog_path)["sha256"]
        manifest = _read_json(
            root / _ACTIVE_MANIFEST.format(snapshot=snapshot_cutoff), "active source manifest"
        )
        if (
            catalog.get("snapshot_cutoff") != snapshot_cutoff
            or manifest.get("status") != "SUCCEEDED"
            or manifest.get("snapshot_cutoff") != snapshot_cutoff
            or (manifest.get("active_catalog_sha256") or manifest.get("catalog_sha256"))
            != catalog_hash
        ):
            raise OfflineStateIntegrityError("active catalog/source manifest binding mismatch")
        gate_path = (
            root / f"data/processed/expand/{snapshot_cutoff}/offline/reconciliation/final_gate.json"
        )
        gate = _read_json(gate_path, "corpus integrity gate")
        if (
            gate.get("snapshot_cutoff") != snapshot_cutoff
            or gate.get("catalog_sha256") != catalog_hash
        ):
            raise OfflineStateIntegrityError("corpus gate snapshot/catalog mismatch")
        if gate.get("status") not in {
            "CONTENT_VALIDATED",
            "READY",
            "READY_FOR_MANUAL_REVIEW",
            "BLOCKED_FOR_RECONCILIATION",
        }:
            raise OfflineStateIntegrityError("unsupported corpus gate status")
        hard_blockers = gate.get("hard_blockers", gate.get("blockers", []))
        if not isinstance(hard_blockers, list):
            raise OfflineStateIntegrityError("invalid corpus gate blockers")
        report["hard_blockers"] = hard_blockers
        report["source_findings"] = (
            [] if gate.get("findings_binding") == "HISTORICAL" else gate.get("source_findings", [])
        )
        report["historical_review_findings_used"] = False
        report["corpus_gate"] = {
            "status": "BLOCKED_FOR_RECONCILIATION" if hard_blockers else "CONTENT_VALIDATED",
            "closure_status": "HARD_BLOCKED" if hard_blockers else "CONTENT_CLOSED",
            "artifact": str(gate_path),
        }
        report["normative_snapshot"] = {
            "status": "UNKNOWN",
            "reason_code": "QUERY_SCOPED_LEGAL_EVIDENCE_REQUIRED",
            "blocking_scope": "query",
            "manual_review_required": False,
        }
        report["benchmark"] = {"status": "OUT_OF_SCOPE", "benchmark_gold_authorized": False}
        from labor_law_rag.corpus.completed import verify_completed

        release = root / f"data/processed/expand/{snapshot_cutoff}/manifest.json"
        if release.exists():
            published = verify_completed(root, snapshot_cutoff)
            report["stages"]["index"] = {"status": "READY", "artifact": published["index_paths"]}
            report["stages"]["graph"] = {
                "status": "READY",
                "artifact": published["graph_path"],
            }
        else:
            for stage in ("index", "graph"):
                report["stages"][stage] = {
                    "status": "UNKNOWN",
                    "reason_code": "NO_VERIFIED_RELEASE_RECEIPT",
                }
        report["status"] = "BLOCKED_FOR_RECONCILIATION" if hard_blockers else "CONTENT_VALIDATED"
        report["next_action"] = {
            "code": "RESOLVE_SOURCE_INTEGRITY_BLOCKERS" if hard_blockers else "NONE",
            "manual_review_required": False,
        }
    except (ValueError, OSError, KeyError, TypeError) as error:
        report["status"] = "INTEGRITY_ERROR"
        report["integrity_errors"].append(str(error))
        return report, 2
    if consumer is not None:
        stage = (
            report["normative_snapshot"]
            if consumer == "normative_snapshot"
            else report["stages"].get(consumer)
        )
        if not stage or stage["status"] != "READY":
            return report, 1
    return report, 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project-root", default=".")
    parser.add_argument("--snapshot-cutoff", default=DEFAULT_SNAPSHOT)
    parser.add_argument("--consumer", choices=sorted(_CONSUMERS))
    parser.add_argument("--legacy-review-audit", action="store_true", help="Đọc packet A/B lịch sử")
    args = parser.parse_args(argv)
    report, exit_code = audit_offline_state(
        args.project_root,
        snapshot_cutoff=args.snapshot_cutoff,
        consumer=args.consumer,
        legacy_review_audit=args.legacy_review_audit,
    )
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
