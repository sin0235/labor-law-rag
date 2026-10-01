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
_B0_INDEX = "artifacts/indexes/expand/{snapshot}/b0"
_B0_ARTICLES = "data/interim/expand/b0_articles/{snapshot}"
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


def _manifest_input_sha(manifest: dict, name: str) -> str:
    value = (manifest.get("inputs") or {}).get(name)
    checksum = value.get("sha256") if isinstance(value, dict) else None
    if (
        not isinstance(checksum, str)
        or len(checksum) != 64
        or any(char not in "0123456789abcdef" for char in checksum)
    ):
        raise OfflineStateIntegrityError(f"index manifest thiếu checksum input {name}")
    return checksum


def _verified_index_outputs(directory: Path, manifest: dict, required: set[str]) -> None:
    outputs = manifest.get("output_sha256")
    if not isinstance(outputs, dict) or not required <= outputs.keys():
        raise OfflineStateIntegrityError(f"index manifest thiếu output checksums: {directory}")
    root = directory.resolve()
    for name, checksum in outputs.items():
        relative = Path(name)
        path = (directory / relative).resolve()
        if (
            relative.is_absolute()
            or ".." in relative.parts
            or not path.is_relative_to(root)
            or not isinstance(checksum, str)
            or not path.is_file()
            or _sha256(path) != checksum
        ):
            raise OfflineStateIntegrityError(f"checksum output index sai: {directory / name}")


def _jsonl_count(path: Path, label: str) -> int:
    count = 0
    try:
        with path.open(encoding="utf-8") as handle:
            for line_number, line in enumerate(handle, 1):
                if line.strip():
                    json.loads(line)
                    count += 1
    except (OSError, json.JSONDecodeError) as error:
        raise OfflineStateIntegrityError(f"không đọc được {label}: {path}") from error
    if not count:
        raise OfflineStateIntegrityError(f"{label} rỗng: {path}")
    return count


def _index_manifest(
    directory: Path,
    filename: str,
    index_type: str,
    namespace: str,
    snapshot_cutoff: str,
    catalog_sha256: str | None,
) -> dict:
    manifest = _read_json(directory / filename, f"{index_type} manifest")
    if (
        manifest.get("schema_version") != 1
        or manifest.get("status") != "SUCCEEDED"
        or manifest.get("index_type") != index_type
        or manifest.get("namespace") != namespace
        or manifest.get("snapshot_cutoff") != snapshot_cutoff
        or (catalog_sha256 is not None and manifest.get("catalog_sha256") != catalog_sha256)
    ):
        raise OfflineStateIntegrityError(f"{index_type} manifest khác active snapshot")
    return manifest


def _b0_index_state(root: Path, snapshot_cutoff: str, catalog_sha256: str) -> dict:
    """Xác minh B0 cùng metadata/exact, BM25 và dense như một bundle."""
    index_root = root / _B0_INDEX.format(snapshot=snapshot_cutoff)
    directories = {
        "metadata": (index_root / "metadata", "index_manifest.json", "METADATA_EXACT"),
        "sparse": (index_root / "sparse", "sparse_manifest.json", "SPARSE_BM25"),
        "dense": (index_root / "dense", "dense_manifest.json", "DENSE_BGE_M3"),
    }
    manifest_paths = [directory / filename for directory, filename, _ in directories.values()]
    if not all(path.is_file() for path in manifest_paths):
        return {
            "status": "NOT_BUILT",
            "artifact": index_root,
            "reason_code": "INCOMPLETE_B0_INDEX_BUNDLE",
        }

    b0_directory = root / _B0_ARTICLES.format(snapshot=snapshot_cutoff)
    run_path = b0_directory / "run.json"
    if not run_path.is_file():
        return {
            "status": "NOT_BUILT",
            "artifact": index_root,
            "reason_code": "B0_CORPUS_NOT_BUILT",
        }
    b0_run = _read_json(run_path, "B0 run")
    if b0_run.get("status") != "SUCCEEDED":
        return {
            "status": "BLOCKED",
            "artifact": run_path,
            "reason_code": "B0_CORPUS_NOT_SUCCEEDED",
        }
    if (
        b0_run.get("snapshot_cutoff") != snapshot_cutoff
        or b0_run.get("catalog_sha256") != catalog_sha256
    ):
        raise OfflineStateIntegrityError("B0 corpus khác active snapshot")

    b0_outputs = b0_run.get("output_sha256")
    units_path = b0_directory / "logical_retrieval_units.jsonl"
    coverage_path = b0_directory / "coverage_report.json"
    if not isinstance(b0_outputs, dict) or any(
        not path.is_file() or _sha256(path) != b0_outputs.get(path.name)
        for path in (units_path, coverage_path)
    ):
        raise OfflineStateIntegrityError("B0 window hoặc coverage checksum sai")
    coverage = _read_json(coverage_path, "B0 coverage report")
    counts = b0_run.get("counts")
    coverage_counts = coverage.get("counts")
    if not isinstance(counts, dict):
        raise OfflineStateIntegrityError("B0 run thiếu counts")
    windows = counts.get("retrieval_windows")
    if (
        coverage.get("status") != "SUCCEEDED"
        or coverage.get("snapshot_cutoff") != snapshot_cutoff
        or counts.get("blocker_count") != 0
        or not isinstance(coverage_counts, dict)
        or coverage_counts.get("blocker_count") != 0
        or coverage_counts.get("retrieval_windows") != windows
        or type(windows) is not int
        or windows < 1
        or _jsonl_count(units_path, "B0 logical retrieval units") != windows
    ):
        raise OfflineStateIntegrityError("B0 coverage hoặc số retrieval windows không hợp lệ")

    metadata_dir, _, _ = directories["metadata"]
    sparse_dir, _, _ = directories["sparse"]
    dense_dir, _, _ = directories["dense"]
    metadata = _index_manifest(
        metadata_dir,
        "index_manifest.json",
        "METADATA_EXACT",
        _NAMESPACE,
        snapshot_cutoff,
        catalog_sha256,
    )
    sparse = _index_manifest(
        sparse_dir,
        "sparse_manifest.json",
        "SPARSE_BM25",
        _NAMESPACE,
        snapshot_cutoff,
        catalog_sha256,
    )
    dense = _index_manifest(
        dense_dir, "dense_manifest.json", "DENSE_BGE_M3", _NAMESPACE, snapshot_cutoff, None
    )
    units_sha = _sha256(units_path)
    coverage_sha = _sha256(coverage_path)
    run_sha = _sha256(run_path)
    if (
        _manifest_input_sha(metadata, "logical_retrieval_units.jsonl") != units_sha
        or _manifest_input_sha(metadata, "run.json") != run_sha
        or _manifest_input_sha(metadata, "catalog.json") != catalog_sha256
        or metadata.get("source_run_id") != b0_run.get("logical_units_run_id")
        or _manifest_input_sha(sparse, "logical_retrieval_units.jsonl") != units_sha
        or _manifest_input_sha(sparse, "metadata_index_manifest.json")
        != _sha256(metadata_dir / "index_manifest.json")
        or _manifest_input_sha(dense, "logical_retrieval_units.jsonl") != units_sha
        or _manifest_input_sha(dense, "run.json") != run_sha
        or _manifest_input_sha(dense, "coverage_report.json") != coverage_sha
    ):
        raise OfflineStateIntegrityError("ba index không cùng B0 corpus/run/coverage")

    _verified_index_outputs(
        metadata_dir, metadata, {"metadata.jsonl", "exact_reference_lookup.json"}
    )
    metadata_rows = (metadata.get("counts") or {}).get("metadata_rows")
    if (
        metadata_rows != windows
        or _jsonl_count(metadata_dir / "metadata.jsonl", "metadata index") != windows
    ):
        raise OfflineStateIntegrityError("metadata row count không khớp B0 windows")

    _verified_index_outputs(sparse_dir, sparse, {"row_id_to_unit_id.json", "tokenizer.json"})
    sparse_native_files = [
        name for name in (sparse.get("output_sha256") or {}) if name.startswith("bm25/")
    ]
    sparse_counts = sparse.get("counts") or {}
    statistics = sparse.get("document_statistics") or {}
    sparse_mapping = _read_json(sparse_dir / "row_id_to_unit_id.json", "BM25 unit mapping")
    sparse_ids = sparse_mapping.get("unit_ids")
    row_ids = sparse_mapping.get("row_ids")
    if (
        not sparse_native_files
        or sparse_counts.get("native_index_files") != len(sparse_native_files)
        or sparse_counts.get("documents") != windows
        or statistics.get("documents") != windows
        or not isinstance(sparse_ids, list)
        or any(not isinstance(value, str) for value in sparse_ids)
        or len(sparse_ids) != windows
        or len(set(sparse_ids)) != windows
        or row_ids != list(range(windows))
    ):
        raise OfflineStateIntegrityError("BM25 mapping/count không khớp B0 windows")

    _verified_index_outputs(dense_dir, dense, {"embeddings.npy", "row_id_to_unit_id.jsonl"})
    model = dense.get("model") or {}
    dense_counts = dense.get("counts") or {}
    if (
        model.get("name") != "BAAI/bge-m3"
        or model.get("embedding_dimension") != 1024
        or dense_counts.get("windows") != windows
        or dense_counts.get("article_versions") != counts.get("article_versions")
        or _jsonl_count(dense_dir / "row_id_to_unit_id.jsonl", "dense unit mapping") != windows
    ):
        raise OfflineStateIntegrityError("dense counts/model/mapping không khớp B0 windows")
    _manifest_input_sha(dense, "input_manifest.json")
    dense_coverage = dense.get("coverage") or {}
    if dense_coverage.get("status") != "SUCCEEDED" or dense_coverage.get("blocker_count") != 0:
        raise OfflineStateIntegrityError("dense index không dùng B0 coverage đã đạt gate")

    return {
        "status": "READY",
        "artifact": index_root,
        "reason_code": None,
        "windows": windows,
        "article_versions": counts.get("article_versions"),
        "metadata_rows": metadata_rows,
        "sparse_documents": sparse_counts["documents"],
        "dense_revision": model.get("revision"),
    }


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
        index_state = _b0_index_state(root, snapshot_cutoff, catalog_sha256)
        report["stages"]["graph"] = _stage(
            status="READY" if graph_run.is_file() else "NOT_BUILT",
            owner="graph.materialize",
            artifact=graph_run if graph_run.is_file() else certificate_path,
            reason_code=None if graph_run.is_file() else "NORMATIVE_CERTIFICATE_REQUIRED",
            blocking_scope="graph",
            root=root,
        )
        report["stages"]["index"] = _stage(
            status=index_state["status"],
            owner="indexing.metadata/indexing.sparse/indexing.dense",
            artifact=index_state["artifact"],
            reason_code=index_state["reason_code"],
            blocking_scope="index",
            root=root,
        ) | {
            key: value
            for key, value in index_state.items()
            if key not in {"status", "artifact", "reason_code"}
        }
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
