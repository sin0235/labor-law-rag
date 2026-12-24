"""Tạo hai worksheet review độc lập và một protocol đối chiếu thủ công."""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import os
import tempfile
from collections import Counter, defaultdict
from datetime import UTC, datetime
from pathlib import Path

from labor_law_rag.temporal.manual_review_master import (
    _load_json,
    _load_jsonl,
    _resolve,
    _sha256,
    _verified_output,
)

_REVIEW_FIELDS = (
    "review_batch_id",
    "reviewer_slot",
    "review_order",
    "audit_scope",
    "selection_stratum",
    "case_checksum",
    "master_sha256",
    "snapshot_cutoff",
    "review_case_id",
    "case_type",
    "priority",
    "reason_code",
    "workflow_action",
    "source_document_number",
    "source_document_title",
    "target_document_number",
    "target_document_title",
    "subject_id",
    "legal_object_type",
    "base_rule_layer",
    "base_rule_subject_type",
    "source_version_id",
    "source_version_content_hash",
    "allowed_decisions",
    "artifact_key",
    "artifact_sha256",
    "official_source_url",
    "storage_path",
    "artifact_locator",
    "source_span_start",
    "source_span_end",
    "source_span_text",
    "target_identity_candidates_json",
    "temporal_context_json",
    "counter_evidence_actions_json",
    "base_rule_context_json",
    "normative_graph_eligible",
    "reviewer_name",
    "identity_check",
    "artifact_checksum_check",
    "locator_and_span_check",
    "temporal_scope_check",
    "independent_decision",
    "independent_basis",
    "additional_official_source_urls",
    "reviewed_at",
)

_REVIEWER_FIELDS = {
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
_CHECKSUM_EXCLUDED_FIELDS = {
    "review_batch_id",
    "reviewer_slot",
    "review_order",
    "audit_scope",
    "selection_stratum",
    "case_checksum",
    "master_sha256",
    "target_identity_candidates_json",
    "temporal_context_json",
    "counter_evidence_actions_json",
    "base_rule_context_json",
    *_REVIEWER_FIELDS,
}


def _review_template_sha256(rows: list[dict[str, str]]) -> str:
    """Hash packet sau khi bỏ các cột reviewer có thể thay đổi."""
    fields = tuple(rows[0]) if rows else _REVIEW_FIELDS
    stream = io.StringIO(newline="")
    writer = csv.DictWriter(stream, fieldnames=fields)
    writer.writeheader()
    writer.writerows(
        {field: "" if field in _REVIEWER_FIELDS else row.get(field, "") for field in fields}
        for row in rows
    )
    return hashlib.sha256(stream.getvalue().encode("utf-8")).hexdigest()


def _unique_action_rows(rows: list[dict]) -> dict[str, dict]:
    """Gom một action tác động nhiều version; giữ một provenance chung ổn định."""

    actions: dict[str, dict] = {}
    common_fields = (
        "action_type",
        "artifact_id",
        "artifact_locator",
        "source_span_start",
        "source_span_end",
        "asserted_by_provision_id",
        "target_entity_id",
    )
    for row in rows:
        action_id = row.get("action_id")
        if not isinstance(action_id, str) or not action_id:
            raise ValueError("action thiếu action_id")
        previous = actions.get(action_id)
        if previous is None:
            actions[action_id] = row
            continue
        if any(previous.get(field) != row.get(field) for field in common_fields):
            raise ValueError(f"action ID trùng nhưng provenance không nhất quán: {action_id}")
    return actions


def _utc_now() -> str:
    return datetime.now(UTC).isoformat()


def _stable_rank(salt: str, case_id: str) -> str:
    return hashlib.sha256(f"{salt}\0{case_id}".encode()).hexdigest()


def _select_cases(rows: list[dict], master_sha256: str) -> list[tuple[dict, str, str]]:
    """Chọn toàn bộ critical và một case ổn định cho mỗi stratum audit rủi ro."""

    selected: dict[str, tuple[dict, str, str]] = {}
    for row in rows:
        case_id = row.get("review_case_id")
        if not isinstance(case_id, str) or not case_id:
            raise ValueError("master review có review_case_id không hợp lệ")
        if row.get("requires_user_decision") == "true":
            selected[case_id] = (row, "CRITICAL_DECISION", "CRITICAL")

    strata: dict[str, list[dict]] = defaultdict(list)
    for row in rows:
        if row.get("requires_user_decision") == "true":
            continue
        case_type = row.get("case_type")
        if case_type in {"BOUNDARY_END_BOUND", "DOMAIN_SCOPE_END_BOUND"}:
            stratum = f"END_BOUND::{case_type}::{row.get('reason_code') or 'UNCLASSIFIED'}"
        elif case_type == "DOMAIN_RELATION_SOURCE":
            stratum = f"RELATION_SOURCE::{row.get('legal_object_type') or 'UNCLASSIFIED'}"
        elif case_type == "RELATION_TEMPORAL":
            stratum = (
                f"RELATION_TEMPORAL::{row.get('reason_code') or 'UNCLASSIFIED'}::"
                f"{row.get('legal_object_type') or 'UNCLASSIFIED'}"
            )
        else:
            continue
        strata[stratum].append(row)

    for stratum, candidates in sorted(strata.items()):
        row = min(
            candidates,
            key=lambda item: _stable_rank(master_sha256, item["review_case_id"]),
        )
        selected.setdefault(row["review_case_id"], (row, "QUALITY_CONTROL_SAMPLE", stratum))
    return sorted(selected.values(), key=lambda item: item[0]["review_case_id"])


def _canonical_json(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _case_checksum(row: dict) -> str:
    checksum_row = dict(row)
    if checksum_row.get("case_type") == "BASE_RULE_AUDIT":
        # CSV biến None thành chuỗi rỗng và số thành chuỗi; khôi phục kiểu của JSON nguồn.
        for field in ("target_document_number", "target_document_title", "source_span_text"):
            if checksum_row.get(field) == "":
                checksum_row[field] = None
        for field in ("source_span_start", "source_span_end"):
            value = checksum_row.get(field, "")
            if value == "":
                checksum_row[field] = None
            elif isinstance(value, str):
                checksum_row[field] = int(value)
    immutable = {
        field: checksum_row.get(field, "")
        for field in _REVIEW_FIELDS
        if field not in _CHECKSUM_EXCLUDED_FIELDS
    }
    immutable |= {
        field: checksum_row.get(field, "")
        for field in (
            "target_identity_candidates_json",
            "temporal_context_json",
            "counter_evidence_actions_json",
        )
    }
    if checksum_row.get("base_rule_context_json"):
        immutable["base_rule_context_json"] = checksum_row["base_rule_context_json"]
    return hashlib.sha256(_canonical_json(immutable).encode()).hexdigest()


def _artifact_context(artifact: dict | None) -> dict:
    if artifact is None:
        return {}
    return {
        "artifact_id": artifact.get("artifact_id"),
        "artifact_key": artifact.get("artifact_key"),
        "artifact_sha256": artifact.get("sha256"),
        "official_source_url": artifact.get("source_url"),
        "storage_path": artifact.get("storage_path"),
        "document_key": artifact.get("document_key"),
    }


def _evidence_context(
    selected: list[tuple[dict, str, str]],
    documents: dict[str, list[dict]],
    artifacts: dict[str, dict],
    temporal_queue: dict[str, dict],
    actions: dict[str, dict],
) -> dict[str, dict]:
    context = {}
    for row, _, _ in selected:
        source_version_id = row.get("source_version_id")
        temporal = (
            temporal_queue.get(source_version_id, {}) if isinstance(source_version_id, str) else {}
        )
        target_document_ids = [
            value for value in row.get("target_document_id", "").split(" | ") if value
        ]
        if temporal.get("target_document_id") not in target_document_ids:
            target_document_ids.append(temporal.get("target_document_id"))
        target_candidates = []
        for document_id in (value for value in target_document_ids if isinstance(value, str)):
            for document in documents.get(document_id, []):
                doc_artifact_id = document.get("artifact_id")
                target_candidates.append(
                    {
                        "document_id": document_id,
                        "document_candidate_id": document.get("document_candidate_id"),
                        "external_id": document.get("external_id"),
                        "number": document.get("number_normalized") or document.get("number_raw"),
                        "title": document.get("title"),
                        "issuer": document.get("issuer_raw"),
                        "issue_date": document.get("issue_date"),
                        "effective_from": document.get("effective_from"),
                        "effective_to": document.get("effective_to"),
                        "effectivity_status": document.get("effectivity_status_raw"),
                        "artifact": _artifact_context(
                            artifacts.get(doc_artifact_id)
                            if isinstance(doc_artifact_id, str)
                            else None
                        ),
                    }
                )
        target_candidates.sort(key=_canonical_json)

        temporal_context = (
            {
                "version_id": temporal.get("version_id"),
                "provision_path": temporal.get("provision_path"),
                "valid_from": temporal.get("valid_from"),
                "valid_to": temporal.get("valid_to"),
                "start_bound_state": temporal.get("start_bound_state"),
                "end_bound_state": temporal.get("end_bound_state"),
                "target_document_effectivity_status": temporal.get(
                    "target_document_effectivity_status"
                ),
            }
            if temporal
            else {}
        )
        action_context = []
        for action_id in temporal.get("domain_action_ids", []):
            action = actions.get(action_id)
            if action is None:
                raise ValueError(f"không tìm thấy counter-evidence action: {action_id}")
            action_artifact_id = action.get("artifact_id")
            action_context.append(
                {
                    "action_id": action_id,
                    "action_type": action.get("action_type"),
                    "effective_date": action.get("effective_date"),
                    "target_entity_id": action.get("target_entity_id"),
                    "affected_span": action.get("affected_span"),
                    "artifact_locator": action.get("artifact_locator"),
                    "source_span_start": action.get("source_span_start"),
                    "source_span_end": action.get("source_span_end"),
                    "artifact": _artifact_context(
                        artifacts.get(action_artifact_id)
                        if isinstance(action_artifact_id, str)
                        else None
                    ),
                }
            )
        action_context.sort(key=lambda item: item["action_id"])
        context[row["review_case_id"]] = {
            "target_identity_candidates_json": _canonical_json(target_candidates),
            "temporal_context_json": _canonical_json(temporal_context),
            "counter_evidence_actions_json": _canonical_json(action_context),
        }
    return context


def _packet_rows(
    selected: list[tuple[dict, str, str]],
    evidence: dict[str, dict],
    master_sha256: str,
    batch_id: str,
    reviewer_slot: str,
) -> list[dict]:
    rows = []
    for master_row, audit_scope, stratum in selected:
        case_id = master_row["review_case_id"]
        immutable = {
            field: master_row.get(field, "")
            for field in _REVIEW_FIELDS
            if field not in _CHECKSUM_EXCLUDED_FIELDS
        }
        immutable |= evidence[case_id]
        case_checksum = _case_checksum(immutable)
        rows.append(
            {field: "" for field in _REVIEW_FIELDS}
            | immutable
            | {
                "review_batch_id": batch_id,
                "reviewer_slot": reviewer_slot,
                "audit_scope": audit_scope,
                "selection_stratum": stratum,
                "case_checksum": case_checksum,
                "master_sha256": master_sha256,
                "normative_graph_eligible": "false",
            }
        )
    rows.sort(key=lambda row: _stable_rank(reviewer_slot, row["review_case_id"]))
    for index, row in enumerate(rows, 1):
        row["review_order"] = str(index)
    return rows


def _write_csv(path: Path, rows: list[dict]) -> str:
    temporary_path = None
    try:
        with tempfile.NamedTemporaryFile(
            "w", encoding="utf-8", newline="", dir=path.parent, delete=False
        ) as handle:
            temporary_path = Path(handle.name)
            writer = csv.DictWriter(handle, fieldnames=_REVIEW_FIELDS)
            writer.writeheader()
            writer.writerows(rows)
            handle.flush()
            os.fsync(handle.fileno())
        temporary_path.replace(path)
    finally:
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)
    return _review_template_sha256(rows)


def _write_json(path: Path, value: dict) -> None:
    temporary_path = None
    try:
        with tempfile.NamedTemporaryFile(
            "w", encoding="utf-8", dir=path.parent, delete=False
        ) as handle:
            temporary_path = Path(handle.name)
            json.dump(value, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        temporary_path.replace(path)
    finally:
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)


def _protocol(
    batch_id: str,
    case_count: int,
    critical_count: int,
    base_rule_count: int,
) -> str:
    return f"""# Protocol review độc lập hai thành viên

Batch: `{batch_id}`. Mỗi reviewer xử lý độc lập đúng {case_count} case, gồm {critical_count}
case cần quyết định, {base_rule_count} case audit base-rule mù và phần còn lại là mẫu kiểm soát
chất lượng có phân tầng.

## Thứ tự kiểm tra bắt buộc

1. Mở `storage_path`, kiểm tra SHA-256 bằng `artifact_sha256`, rồi đối chiếu
   `official_source_url`. Không bắt đầu từ nhãn candidate hoặc bootstrap.
2. Xác minh identity bằng số hiệu, cơ quan ban hành và ngày ban hành. Với
   `target_identity_candidates_json`, chọn identity chỉ khi nguồn trực tiếp phân biệt được.
3. Kiểm tra `artifact_locator` và `source_span_text`. Span trống nghĩa là phải đọc toàn bộ vùng
   nguồn liên quan, không được suy rằng quan hệ không tồn tại.
4. Với end-bound, đối chiếu `temporal_context_json` và mọi action trong
   `counter_evidence_actions_json`; kiểm tra cả ngày hiệu lực lẫn phạm vi Điều/Khoản/Điểm.
5. Điền bốn cột check bằng `PASS`, `FAIL`, `INSUFFICIENT` hoặc `NOT_APPLICABLE`; sau đó mới điền
   `independent_decision`, `independent_basis`, `reviewed_at`.

Hai reviewer không trao đổi hoặc xem worksheet của nhau trước khi hoàn tất. Không sửa các cột trước
`reviewer_name`; `case_checksum` phải giữ nguyên. Mọi case bất đồng, thiếu căn cứ, hoặc có check
`FAIL/INSUFFICIENT` vẫn fail-closed và chuyển sang đối soát chung. Nếu một mẫu
`QUALITY_CONTROL_SAMPLE` hoặc `BASE_RULE_AUDIT_SAMPLE` cho thấy bất thường, xác định nguyên nhân
và phạm vi consumer chịu ảnh hưởng theo `docs/QC_BOUNDED_REVIEW_POLICY.md`; không tự mở rộng
100% stratum. Nhãn chưa VERIFIED hoặc một check FAIL/INSUFFICIENT chưa tự chứng minh upstream
sai. Giữ record thiếu căn cứ ngoài normative path, dùng lại verdict hợp lệ và sửa lỗi chung
tại producer. Chỉ sau khi hai file hoàn tất mới join theo `review_case_id` và `case_checksum`
để tính agreement. Hoàn tất review không tự mở normative/benchmark gate.
"""


def _load_base_rule_selection(
    root: Path,
    directory: str | Path,
    reconciliation_sha256: str,
) -> tuple[list[tuple[dict, str, str]], dict[str, dict], str]:
    base_dir = _resolve(root, str(directory))
    run_path = base_dir / "run.json"
    run = _load_json(run_path)
    output_name = "base_rule_review_cases.jsonl"
    output_path = base_dir / output_name
    expected = run.get("output_sha256", {}).get(output_name)
    if (
        run.get("status") != "READY_FOR_DOUBLE_REVIEW"
        or run.get("reconciliation_sha256") != reconciliation_sha256
        or not isinstance(expected, str)
        or _sha256(output_path) != expected
        or run.get("source_decisions_blinded") is not True
    ):
        raise ValueError("base-rule review không khớp reconciliation hoặc checksum")
    rows = _load_jsonl(output_path)
    case_ids = [row.get("review_case_id") for row in rows]
    if (
        len(set(case_ids)) != len(rows)
        or len(rows) != run.get("counts", {}).get("base_rule_review_cases")
        or any(
            not isinstance(case_id, str)
            or row.get("audit_scope") != "BASE_RULE_AUDIT_SAMPLE"
            or row.get("normative_graph_eligible") != "false"
            for case_id, row in zip(case_ids, rows, strict=True)
        )
    ):
        raise ValueError("base-rule review cases không hợp lệ")
    selected = [(row, "BASE_RULE_AUDIT_SAMPLE", row["selection_stratum"]) for row in rows]
    evidence = {
        row["review_case_id"]: {
            "target_identity_candidates_json": row.get("target_identity_candidates_json", "[]"),
            "temporal_context_json": row.get("temporal_context_json", "{}"),
            "counter_evidence_actions_json": row.get("counter_evidence_actions_json", "[]"),
            "base_rule_context_json": row.get("base_rule_context_json", "{}"),
        }
        for row in rows
    }
    return selected, evidence, _sha256(run_path)


def build_double_review_packets(
    master_csv: str | Path,
    reconciliation_report: str | Path,
    output_dir: str | Path,
    project_root: str | Path = ".",
    base_rule_review_dir: str | Path | None = None,
) -> dict:
    """Dựng hai packet có cùng case set, khác thứ tự và không lộ quyết định upstream."""

    root = Path(project_root).resolve()
    master_path = _resolve(root, str(master_csv))
    report_path = _resolve(root, str(reconciliation_report))
    output_dir = _resolve(root, str(output_dir))
    output_dir.mkdir(parents=True, exist_ok=True)
    protected = ("reviewer_A.csv", "reviewer_B.csv", "REVIEW_PROTOCOL.md", "run.json")
    existing = [name for name in protected if (output_dir / name).exists()]
    if existing:
        raise ValueError(f"packet review đã tồn tại, không ghi đè: {', '.join(existing)}")
    report = _load_json(report_path)
    if report.get("status") not in {"BLOCKED_FOR_RECONCILIATION", "READY_FOR_MANUAL_REVIEW"}:
        raise ValueError("reconciliation report không ở trạng thái review")
    report_sha256 = _sha256(report_path)
    master_sha256 = _sha256(master_path)
    with master_path.open(encoding="utf-8", newline="") as handle:
        master_rows = list(csv.DictReader(handle))
    if not master_rows or any(
        row.get("reconciliation_sha256") != report_sha256
        or row.get("normative_graph_eligible") != "false"
        for row in master_rows
    ):
        raise ValueError("master review không khớp reconciliation hoặc làm rò eligibility")

    inputs = report.get("inputs", {})
    required = {"identity", "domain_scope", "domain_boundary", "source_manifest"}
    if not required <= inputs.keys():
        raise ValueError("reconciliation report thiếu input cho double review")
    identity_dir = _resolve(root, inputs["identity"]["path"])
    scope_dir = _resolve(root, inputs["domain_scope"]["path"])
    boundary_dir = _resolve(root, inputs["domain_boundary"]["path"])
    manifest_path = _resolve(root, inputs["source_manifest"]["path"])
    if _sha256(manifest_path) != inputs["source_manifest"]["sha256"]:
        raise ValueError("source manifest đã thay đổi")
    documents_path, _ = _verified_output(identity_dir, "documents.jsonl")
    scope_actions_path, _ = _verified_output(
        scope_dir, "domain_normative_legislative_actions.jsonl"
    )
    boundary_actions_path, _ = _verified_output(
        boundary_dir, "boundary_normative_legislative_actions.jsonl"
    )
    temporal_queue_path, _ = _verified_output(boundary_dir, "domain_temporal_review_queue.jsonl")

    documents: dict[str, list[dict]] = defaultdict(list)
    for row in _load_jsonl(documents_path):
        documents[row["document_id"]].append(row)
    manifest = _load_json(manifest_path)
    artifacts = {row["artifact_id"]: row for row in manifest["artifacts"]}
    action_rows = _load_jsonl(scope_actions_path) + _load_jsonl(boundary_actions_path)
    actions = _unique_action_rows(action_rows)
    queue_rows = _load_jsonl(temporal_queue_path)
    temporal_queue = {row["version_id"]: row for row in queue_rows}
    if len(temporal_queue) != len(queue_rows):
        raise ValueError("temporal queue có version ID trùng")

    selected = _select_cases(master_rows, master_sha256)
    evidence = _evidence_context(selected, documents, artifacts, temporal_queue, actions)
    base_rule_run_sha256 = None
    if base_rule_review_dir is not None:
        base_selected, base_evidence, base_rule_run_sha256 = _load_base_rule_selection(
            root, base_rule_review_dir, report_sha256
        )
        selected.extend(base_selected)
        evidence.update(base_evidence)
    selected.sort(key=lambda item: item[0]["review_case_id"])
    case_ids = sorted(row[0]["review_case_id"] for row in selected)
    if len(set(case_ids)) != len(case_ids):
        raise ValueError("review_case_id trùng giữa master và base-rule review")
    batch_id = (
        "double-review:"
        + hashlib.sha256(
            f"{master_sha256}\0{base_rule_run_sha256 or ''}\0{'|'.join(case_ids)}".encode()
        ).hexdigest()
    )
    packets = {
        "reviewer_A.csv": _packet_rows(selected, evidence, master_sha256, batch_id, "A"),
        "reviewer_B.csv": _packet_rows(selected, evidence, master_sha256, batch_id, "B"),
    }
    output_sha256 = {name: _write_csv(output_dir / name, rows) for name, rows in packets.items()}
    protocol_path = output_dir / "REVIEW_PROTOCOL.md"
    protocol_path.write_text(
        _protocol(
            batch_id,
            len(selected),
            sum(audit_scope == "CRITICAL_DECISION" for _, audit_scope, _ in selected),
            sum(audit_scope == "BASE_RULE_AUDIT_SAMPLE" for _, audit_scope, _ in selected),
        ),
        encoding="utf-8",
    )
    output_sha256[protocol_path.name] = _sha256(protocol_path)
    counts = Counter(audit_scope for _, audit_scope, _ in selected)
    strata = Counter(stratum for _, _, stratum in selected)
    run = {
        "schema_version": 1,
        "status": "READY_FOR_INDEPENDENT_REVIEW",
        "review_batch_id": batch_id,
        "master_csv": master_path.relative_to(root).as_posix(),
        "master_sha256": master_sha256,
        "reconciliation_report": report_path.relative_to(root).as_posix(),
        "reconciliation_sha256": report_sha256,
        "case_set_sha256": hashlib.sha256("\n".join(case_ids).encode()).hexdigest(),
        "counts": {
            "cases_per_reviewer": len(selected),
            "critical_decisions": counts["CRITICAL_DECISION"],
            "quality_control_samples": counts["QUALITY_CONTROL_SAMPLE"],
            "base_rule_audit_samples": counts["BASE_RULE_AUDIT_SAMPLE"],
            "strata": len(strata),
        },
        "base_rule_review": (
            {
                "path": _resolve(root, str(base_rule_review_dir)).relative_to(root).as_posix(),
                "run_sha256": base_rule_run_sha256,
            }
            if base_rule_review_dir is not None
            else None
        ),
        "selection_strata": dict(sorted(strata.items())),
        "output_sha256": output_sha256,
        "normative_use_status": "BLOCKED_PENDING_DOUBLE_REVIEW_RECONCILIATION",
        "generated_at": _utc_now(),
    }
    _write_json(output_dir / "run.json", run)
    return run


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("master_csv")
    parser.add_argument("reconciliation_report")
    parser.add_argument("output_dir")
    parser.add_argument("--project-root", default=".")
    parser.add_argument("--base-rule-review-dir")
    args = parser.parse_args(argv)
    try:
        result = build_double_review_packets(
            args.master_csv,
            args.reconciliation_report,
            args.output_dir,
            args.project_root,
            args.base_rule_review_dir,
        )
    except (OSError, TypeError, ValueError) as error:
        parser.exit(1, f"error: {error}\n")
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
