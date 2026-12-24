"""Lấy mẫu mù có phân tầng từ các quyết định base-rule để hai người kiểm tra độc lập."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import tempfile
from collections import Counter, defaultdict
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

from labor_law_rag.cross_document.adjudication import _disk_jsonl_index
from labor_law_rag.temporal.manual_review_master import (
    _load_json,
    _load_jsonl,
    _resolve,
    _sha256,
    _verified_output,
)

_AUTO_RELATION_INTERVAL_DECISIONS = {
    "ACTION_PATH_ONLY",
    "NON_OPERATIVE_PROVENANCE_RELATION",
    "VERIFIED_SOURCE_VERSION_INTERVAL",
}


def _utc_now() -> str:
    return datetime.now(UTC).isoformat()


def _canonical(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _opaque_stratum(layer: str, stratum: tuple[object, ...]) -> str:
    digest = hashlib.sha256(f"{layer}\0{_canonical(stratum)}".encode()).hexdigest()[:16]
    return f"BASE_RULE::{layer}::{digest}"


def _sample_jsonl(
    path: Path,
    *,
    layer: str,
    per_stratum: int,
    include: Callable[[dict], bool],
    stratum: Callable[[dict], tuple[object, ...]],
    record_id: Callable[[dict], str],
    salt: str,
) -> tuple[list[tuple[dict, str]], int, int]:
    """Giữ tối đa N record có hạng hash nhỏ nhất cho mỗi stratum mà không tải cả file."""

    buckets: dict[str, list[tuple[str, dict]]] = defaultdict(list)
    population = 0
    with path.open(encoding="utf-8") as handle:
        for line_number, line in enumerate(handle, 1):
            try:
                row = json.loads(line)
            except json.JSONDecodeError as error:
                raise ValueError(f"JSON base-rule lỗi tại {path}:{line_number}") from error
            if not isinstance(row, dict) or not include(row):
                continue
            item_id = record_id(row)
            if not isinstance(item_id, str) or not item_id:
                raise ValueError(f"base-rule record thiếu ID tại {path}:{line_number}")
            population += 1
            opaque = _opaque_stratum(layer, stratum(row))
            rank = hashlib.sha256(f"{salt}\0{item_id}".encode()).hexdigest()
            bucket = buckets[opaque]
            bucket.append((rank, row))
            bucket.sort(key=lambda item: item[0])
            del bucket[per_stratum:]
    selected = [
        (row, opaque)
        for opaque, values in sorted(buckets.items())
        for _, row in sorted(values, key=lambda item: item[0])
    ]
    return selected, population, len(buckets)


def _artifact(artifacts: dict[str, dict], artifact_id: str | None) -> dict:
    item = artifacts.get(artifact_id) if artifact_id is not None else None
    if item is None:
        raise ValueError(f"artifact không thuộc manifest: {artifact_id}")
    return {
        "artifact_key": item.get("artifact_key"),
        "artifact_sha256": item.get("sha256"),
        "official_source_url": item.get("source_url"),
        "storage_path": item.get("storage_path"),
    }


def _document(documents: dict[str, list[dict]], document_id: str | None) -> dict:
    candidates = documents.get(document_id or "", [])
    if not candidates:
        return {}
    return min(
        candidates,
        key=lambda item: (
            item.get("number_normalized") or item.get("number_raw") or "",
            item.get("title") or "",
            item.get("document_candidate_id") or "",
        ),
    )


def _document_from_header(context_header: str | None) -> dict:
    first_line = (context_header or "").splitlines()[0] if context_header else ""
    label = first_line.removeprefix("[DOCUMENT] ")
    number, separator, title = label.partition(" — ")
    return {"number": number, "title": title if separator else ""}


def _base_case(
    *,
    case_id: str,
    layer: str,
    opaque_stratum: str,
    subject_id: str,
    subject_type: str,
    source_document: dict,
    target_document: dict,
    legal_object_type: str,
    artifact_fields: dict,
    artifact_locator: str | None,
    source_span_start: object,
    source_span_end: object,
    source_span_text: str | None,
    context: object,
    target_candidates: object,
) -> dict:
    row = {
        "review_case_id": case_id,
        "case_type": "BASE_RULE_AUDIT",
        "priority": "NORMAL",
        "reason_code": "BASE_RULE_BLINDED_REEVALUATION",
        "workflow_action": "INDEPENDENT_BASE_RULE_REVIEW",
        "source_document_number": source_document.get("number_normalized")
        or source_document.get("number")
        or source_document.get("number_raw"),
        "source_document_title": source_document.get("title"),
        "target_document_number": target_document.get("number_normalized")
        or target_document.get("number")
        or target_document.get("number_raw"),
        "target_document_title": target_document.get("title"),
        "subject_id": subject_id,
        "base_rule_subject_type": subject_type,
        "legal_object_type": legal_object_type,
        "allowed_decisions": "VERIFIED | REJECTED | NEEDS_SOURCE | CONFLICT",
        "artifact_locator": artifact_locator,
        "source_span_start": source_span_start,
        "source_span_end": source_span_end,
        "source_span_text": source_span_text,
        "target_identity_candidates_json": _canonical(target_candidates),
        "temporal_context_json": "{}",
        "counter_evidence_actions_json": "[]",
        "base_rule_layer": layer,
        "base_rule_context_json": _canonical(context),
        "audit_scope": "BASE_RULE_AUDIT_SAMPLE",
        "selection_stratum": opaque_stratum,
        "normative_graph_eligible": "false",
    }
    row.update(artifact_fields)
    return row


def _adjudication_cases(
    selected: list[tuple[dict, str]],
    queue_path: Path,
    artifacts: dict[str, dict],
) -> list[dict]:
    cases = []
    with _disk_jsonl_index(queue_path, "adjudication queue", "review_item_id", ValueError) as (
        index,
        _,
    ):
        for decision, opaque in selected:
            found = index.execute(
                "SELECT payload FROM records WHERE key = ?", (decision["review_item_id"],)
            ).fetchone()
            if found is None:
                raise ValueError(f"thiếu queue item: {decision['review_item_id']}")
            queue = json.loads(found[0])
            targets = queue.get("candidate_target_documents") or []
            cases.append(
                _base_case(
                    case_id=f"BASE_RULE:{decision['review_item_id']}",
                    layer="ADJUDICATION",
                    opaque_stratum=opaque,
                    subject_id=decision["subject_id"],
                    subject_type=decision["subject_type"],
                    source_document=queue.get("asserting_document") or {},
                    target_document=targets[0] if len(targets) == 1 else {},
                    legal_object_type=queue.get("action_type") or decision["subject_type"],
                    artifact_fields=_artifact(artifacts, queue.get("artifact_id")),
                    artifact_locator=queue.get("artifact_locator"),
                    source_span_start=queue.get("source_span_start"),
                    source_span_end=queue.get("source_span_end"),
                    source_span_text=queue.get("source_span_text"),
                    target_candidates=targets,
                    context={
                        "target_references_raw": queue.get("target_references_raw"),
                        "source_context": queue.get("source_context"),
                        "effectivity_expression_raw": queue.get("effectivity_expression_raw"),
                        "effective_date_candidate": queue.get("effective_date_candidate"),
                    },
                )
            )
    return cases


def _domain_relation_cases(
    selected: list[tuple[dict, str]],
    documents: dict[str, list[dict]],
    artifacts: dict[str, dict],
) -> list[dict]:
    cases = []
    for decision, opaque in selected:
        evidence = decision.get("selected_source_evidence") or {}
        source = _document(documents, decision.get("source_document_id"))
        target = _document(documents, decision.get("target_document_id"))
        cases.append(
            _base_case(
                case_id=f"BASE_RULE_DOMAIN_RELATION:{decision['relation_candidate_id']}",
                layer="DOMAIN_RELATION",
                opaque_stratum=opaque,
                subject_id=decision["relation_candidate_id"],
                subject_type="RELATION_CANDIDATE",
                source_document=source,
                target_document=target,
                legal_object_type=decision.get("relation_type_candidate") or "",
                artifact_fields=_artifact(
                    artifacts, evidence.get("artifact_id") or decision.get("artifact_id")
                ),
                artifact_locator=evidence.get("artifact_locator")
                or decision.get("artifact_locator"),
                source_span_start=evidence.get("normalized_text_span_start"),
                source_span_end=evidence.get("normalized_text_span_end"),
                source_span_text=evidence.get("source_span_text"),
                target_candidates=[target] if target else [],
                context={
                    "relation_type_raw": decision.get("relation_type_raw"),
                    "relation_type_candidate": decision.get("relation_type_candidate"),
                    "source_evidence_kind": evidence.get("source_evidence_kind"),
                },
            )
        )
    return cases


def _domain_temporal_cases(
    selected: list[tuple[dict, str]],
    logical_units: dict[str, dict],
) -> list[dict]:
    cases = []
    for interval, opaque in selected:
        unit = logical_units.get(interval["version_id"])
        if unit is None:
            raise ValueError(f"thiếu logical unit cho interval: {interval['version_id']}")
        provenance = unit.get("provenance") or {}
        cases.append(
            _base_case(
                case_id=f"BASE_RULE_DOMAIN_TEMPORAL:{interval['version_id']}",
                layer="DOMAIN_TEMPORAL",
                opaque_stratum=opaque,
                subject_id=interval["version_id"],
                subject_type="PROVISION_VERSION",
                source_document=_document_from_header(unit.get("context_header")),
                target_document={},
                legal_object_type="PROVISION_VERSION",
                artifact_fields={
                    "artifact_key": provenance.get("artifact_key"),
                    "artifact_sha256": provenance.get("artifact_sha256"),
                    "official_source_url": provenance.get("official_source_url"),
                    "storage_path": provenance.get("storage_path"),
                },
                artifact_locator=provenance.get("artifact_locator"),
                source_span_start=None,
                source_span_end=None,
                # Đơn vị dài không phải một source span tại locator đơn lẻ.
                source_span_text=None,
                target_candidates=[],
                context={
                    "domain_origin": interval.get("domain_origin"),
                    "valid_from": interval.get("valid_from"),
                    "valid_to": interval.get("valid_to"),
                    "start_bound_state": interval.get("start_bound_state"),
                    "end_bound_state": interval.get("end_bound_state"),
                    "end_bound_source": interval.get("end_bound_source"),
                    "legal_basis_start_action_id": interval.get("legal_basis_start_action_id"),
                    "legal_basis_end_action_id": interval.get("legal_basis_end_action_id"),
                },
            )
        )
    return cases


def _relation_interval_cases(
    selected: list[tuple[dict, str]],
    documents: dict[str, list[dict]],
    artifacts: dict[str, dict],
) -> list[dict]:
    cases = []
    for decision, opaque in selected:
        source = _document(documents, decision.get("source_entity_id"))
        target = _document(documents, decision.get("target_entity_id"))
        cases.append(
            _base_case(
                case_id=f"BASE_RULE_RELATION_INTERVAL:{decision['relation_id']}",
                layer="RELATION_INTERVAL",
                opaque_stratum=opaque,
                subject_id=decision["relation_id"],
                subject_type="RELATION",
                source_document=source,
                target_document=target,
                legal_object_type=decision.get("relation_type") or "",
                artifact_fields=_artifact(artifacts, decision.get("artifact_id")),
                artifact_locator=decision.get("artifact_locator"),
                source_span_start=decision.get("normalized_text_span_start")
                or decision.get("source_span_start"),
                source_span_end=decision.get("normalized_text_span_end")
                or decision.get("source_span_end"),
                source_span_text=decision.get("source_span_text"),
                target_candidates=[target] if target else [],
                context={
                    "relation_type": decision.get("relation_type"),
                    "verified_action_id": decision.get("verified_action_id"),
                    "valid_from": decision.get("valid_from"),
                    "valid_to": decision.get("valid_to"),
                    "start_bound_state": decision.get("start_bound_state"),
                    "end_bound_state": decision.get("end_bound_state"),
                    "source_version_id": decision.get("source_version_id"),
                    "source_interval_ids": decision.get("source_interval_ids"),
                },
            )
        )
    return cases


def _write_jsonl(path: Path, rows: list[dict]) -> str:
    temporary_path = None
    try:
        with tempfile.NamedTemporaryFile(
            "w", encoding="utf-8", dir=path.parent, delete=False
        ) as handle:
            temporary_path = Path(handle.name)
            for row in rows:
                handle.write(_canonical(row) + "\n")
            handle.flush()
            os.fsync(handle.fileno())
        temporary_path.replace(path)
    finally:
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)
    return _sha256(path)


def build_base_rule_review_cases(
    reconciliation_report: str | Path,
    logical_units_dir: str | Path,
    output_dir: str | Path,
    project_root: str | Path = ".",
    per_stratum: int = 5,
) -> dict:
    """Tạo mẫu audit mù; không ghi quyết định base-rule gốc vào packet người review."""

    if per_stratum < 1:
        raise ValueError("per_stratum phải dương")
    root = Path(project_root).resolve()
    report_path = _resolve(root, str(reconciliation_report))
    logical_dir = _resolve(root, str(logical_units_dir))
    output_dir = _resolve(root, str(output_dir))
    output_dir.mkdir(parents=True, exist_ok=True)
    report = _load_json(report_path)
    if report.get("status") not in {"BLOCKED_FOR_RECONCILIATION", "READY_FOR_MANUAL_REVIEW"}:
        raise ValueError("reconciliation report không ở trạng thái review")
    report_sha256 = _sha256(report_path)
    inputs = report.get("inputs", {})
    required = {
        "identity",
        "adjudication",
        "domain_relations",
        "domain_boundary",
        "relation_intervals",
        "source_manifest",
    }
    if not required <= inputs.keys():
        raise ValueError("reconciliation report thiếu input base-rule")

    identity_dir = _resolve(root, inputs["identity"]["path"])
    adjudication_dir = _resolve(root, inputs["adjudication"]["path"])
    relation_dir = _resolve(root, inputs["domain_relations"]["path"])
    boundary_dir = _resolve(root, inputs["domain_boundary"]["path"])
    interval_dir = _resolve(root, inputs["relation_intervals"]["path"])
    manifest_path = _resolve(root, inputs["source_manifest"]["path"])
    if _sha256(manifest_path) != inputs["source_manifest"]["sha256"]:
        raise ValueError("source manifest đã thay đổi")

    documents_path, documents_sha = _verified_output(identity_dir, "documents.jsonl")
    queue_path, queue_sha = _verified_output(adjudication_dir, "priority_review_queue.jsonl")
    rules_path, rules_sha = _verified_output(
        adjudication_dir, "rule_assisted_decisions.jsonl", "decision_run.json"
    )
    relation_path, relation_sha = _verified_output(relation_dir, "domain_relation_decisions.jsonl")
    temporal_path, temporal_sha = _verified_output(
        boundary_dir, "domain_temporal_effectivity_intervals.jsonl"
    )
    relation_interval_path, relation_interval_sha = _verified_output(
        interval_dir, "relation_interval_decisions.jsonl"
    )
    logical_run = _load_json(logical_dir / "run.json")
    logical_path = logical_dir / "logical_retrieval_units.jsonl"
    logical_sha = logical_run.get("output_sha256", {}).get(logical_path.name)
    if (
        logical_run.get("status") != "SUCCEEDED"
        or not isinstance(logical_sha, str)
        or _sha256(logical_path) != logical_sha
    ):
        raise ValueError("logical units chưa được xác minh")

    manifest = _load_json(manifest_path)
    artifacts = {row["artifact_id"]: row for row in manifest["artifacts"]}
    documents: dict[str, list[dict]] = defaultdict(list)
    for row in _load_jsonl(documents_path):
        documents[row["document_id"]].append(row)
    logical_units = {
        row["source_entity_id"]: row
        for row in _load_jsonl(logical_path)
        if row.get("source_entity_type") == "PROVISION_VERSION"
    }

    # Chỉ đổi mẫu khi dữ liệu lấy mẫu đổi, không khi gate đổi run ID hoặc thời điểm tạo.
    salt = hashlib.sha256(
        _canonical([rules_sha, relation_sha, temporal_sha, relation_interval_sha]).encode()
    ).hexdigest()
    adjudication_selected, adjudication_population, adjudication_strata = _sample_jsonl(
        rules_path,
        layer="ADJUDICATION",
        per_stratum=per_stratum,
        include=lambda row: row.get("decision") != "CONFLICT",
        stratum=lambda row: (
            row.get("subject_type"),
            row.get("decision"),
            row.get("review_rule"),
            row.get("selection_basis"),
        ),
        record_id=lambda row: row["review_item_id"],
        salt=salt,
    )
    domain_relation_selected, domain_relation_population, domain_relation_strata = _sample_jsonl(
        relation_path,
        layer="DOMAIN_RELATION",
        per_stratum=per_stratum,
        include=lambda row: row.get("review_status") == "AUTO_VERIFIED",
        stratum=lambda row: (
            row.get("relation_review_decision"),
            row.get("domain_slice"),
        ),
        record_id=lambda row: row["relation_candidate_id"],
        salt=salt,
    )
    domain_temporal_selected, domain_temporal_population, domain_temporal_strata = _sample_jsonl(
        temporal_path,
        layer="DOMAIN_TEMPORAL",
        per_stratum=per_stratum,
        include=lambda row: (
            row.get("normative_temporal_query_eligible") is True
            and row.get("verification_status") != "VERIFIED_BOUNDED_REVIEWED_SOURCE_REPLACEMENT"
        ),
        stratum=lambda row: (row.get("domain_origin"), row.get("verification_status")),
        record_id=lambda row: row["version_id"],
        salt=salt,
    )
    relation_interval_selected, relation_interval_population, relation_interval_strata = (
        _sample_jsonl(
            relation_interval_path,
            layer="RELATION_INTERVAL",
            per_stratum=per_stratum,
            include=lambda row: (
                row.get("relation_temporal_decision") in _AUTO_RELATION_INTERVAL_DECISIONS
            ),
            stratum=lambda row: (
                row.get("relation_temporal_decision"),
                row.get("relation_type"),
            ),
            record_id=lambda row: row["relation_id"],
            salt=salt,
        )
    )

    cases = (
        _adjudication_cases(adjudication_selected, queue_path, artifacts)
        + _domain_relation_cases(domain_relation_selected, documents, artifacts)
        + _domain_temporal_cases(domain_temporal_selected, logical_units)
        + _relation_interval_cases(relation_interval_selected, documents, artifacts)
    )
    cases.sort(key=lambda row: row["review_case_id"])
    if len({row["review_case_id"] for row in cases}) != len(cases):
        raise ValueError("base-rule review case ID trùng")
    output_name = "base_rule_review_cases.jsonl"
    output_sha = _write_jsonl(output_dir / output_name, cases)
    layer_counts = Counter(row["base_rule_layer"] for row in cases)
    run = {
        "schema_version": 1,
        "status": "READY_FOR_DOUBLE_REVIEW",
        "reconciliation_report": report_path.relative_to(root).as_posix(),
        "reconciliation_sha256": report_sha256,
        "per_stratum": per_stratum,
        "inputs": {
            "identity_documents.jsonl": documents_sha,
            "priority_review_queue.jsonl": queue_sha,
            "rule_assisted_decisions.jsonl": rules_sha,
            "domain_relation_decisions.jsonl": relation_sha,
            "domain_temporal_effectivity_intervals.jsonl": temporal_sha,
            "relation_interval_decisions.jsonl": relation_interval_sha,
            "logical_retrieval_units.jsonl": logical_sha,
            "source_manifest.json": inputs["source_manifest"]["sha256"],
        },
        "counts": {
            "base_rule_review_cases": len(cases),
            "population:ADJUDICATION": adjudication_population,
            "population:DOMAIN_RELATION": domain_relation_population,
            "population:DOMAIN_TEMPORAL": domain_temporal_population,
            "population:RELATION_INTERVAL": relation_interval_population,
            "strata:ADJUDICATION": adjudication_strata,
            "strata:DOMAIN_RELATION": domain_relation_strata,
            "strata:DOMAIN_TEMPORAL": domain_temporal_strata,
            "strata:RELATION_INTERVAL": relation_interval_strata,
            **{f"sample:{key}": value for key, value in sorted(layer_counts.items())},
        },
        "selection_policy": "HASH_MIN_PER_OPAQUE_STRATUM_FAIL_CLOSED_EXPAND_ON_ERROR",
        "source_decisions_blinded": True,
        "output_sha256": {output_name: output_sha},
        "normative_use_status": "BLOCKED_PENDING_DOUBLE_REVIEW_RECONCILIATION",
        "generated_at": _utc_now(),
    }
    temporary_path = None
    try:
        with tempfile.NamedTemporaryFile(
            "w", encoding="utf-8", dir=output_dir, delete=False
        ) as handle:
            temporary_path = Path(handle.name)
            json.dump(run, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        temporary_path.replace(output_dir / "run.json")
    finally:
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)
    return run


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("reconciliation_report")
    parser.add_argument("logical_units_dir")
    parser.add_argument("output_dir")
    parser.add_argument("--project-root", default=".")
    parser.add_argument("--per-stratum", type=int, default=5)
    args = parser.parse_args(argv)
    try:
        result = build_base_rule_review_cases(
            args.reconciliation_report,
            args.logical_units_dir,
            args.output_dir,
            args.project_root,
            args.per_stratum,
        )
    except (OSError, TypeError, ValueError) as error:
        parser.exit(1, f"error: {error}\n")
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
