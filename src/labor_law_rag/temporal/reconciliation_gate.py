"""Báo cáo liệu các đầu ra tập dữ liệu chỉ chứa ứng viên đã sẵn sàng để đối soát pháp lý hay chưa."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import tempfile
import uuid
from collections import Counter, defaultdict
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

from labor_law_rag.ingestion.acquire import load_catalog
from labor_law_rag.parsing.vbpl import _sha256
from labor_law_rag.temporal.processing_scope import load_processing_scope, verify_processing_scope
from labor_law_rag.temporal.review_resolution import (
    ReviewResolutionError,
    application_marker,
    is_fail_closed_decision,
    load_resolution,
)


class ReconciliationGateError(ValueError):
    """Một đầu ra thượng nguồn bắt buộc chưa được xác minh theo danh mục hiện tại."""


_RECONSTRUCTION_OUTPUTS = (
    "provision_identities.jsonl",
    "provision_versions.jsonl",
    "document_effectivity.jsonl",
    "effectivity_intervals.jsonl",
    "legislative_actions.jsonl",
    "relations.jsonl",
)
_TRANSITION_OUTPUTS = (
    "provision_transition_candidates.jsonl",
    "successor_version_candidates.jsonl",
    "interval_adjustment_candidates.jsonl",
)
_PROMOTION_OUTPUTS = (
    "transition_promotion_decisions.jsonl",
    "normative_provision_versions.jsonl",
    "normative_effectivity_intervals.jsonl",
    "normative_legislative_actions.jsonl",
)
_DOMAIN_SCOPE_OUTPUTS = (
    "domain_documents.jsonl",
    "verified_action_domain_decisions.jsonl",
    "promoted_transition_domain_decisions.jsonl",
    "provision_domain_decisions.jsonl",
    "domain_normative_provision_versions.jsonl",
    "domain_normative_effectivity_intervals.jsonl",
    "domain_normative_legislative_actions.jsonl",
)
_DOMAIN_RELATION_OUTPUTS = (
    "domain_relation_decisions.jsonl",
    "source_verified_domain_relations.jsonl",
    "priority_relation_review_queue.jsonl",
    "deferred_transition_relation_decisions.jsonl",
)
_DOMAIN_BOUNDARY_OUTPUTS = (
    "boundary_transition_domain_decisions.jsonl",
    "boundary_domain_documents.jsonl",
    "boundary_provision_domain_decisions.jsonl",
    "boundary_normative_legislative_actions.jsonl",
    "boundary_normative_provision_versions.jsonl",
    "boundary_normative_effectivity_intervals.jsonl",
    "boundary_temporal_review_queue.jsonl",
    "domain_temporal_provision_versions.jsonl",
    "domain_temporal_effectivity_intervals.jsonl",
    "domain_temporal_review_queue.jsonl",
)
_RELATION_INTERVAL_OUTPUTS = (
    "relation_interval_decisions.jsonl",
    "normative_domain_relations.jsonl",
    "relation_temporal_review_queue.jsonl",
)
_CURRENT_DOMAIN_DECISIONS = {
    "HDLD_LIFECYCLE",
    "BHTN_TERMINATION",
    "BHXH_HDLD",
    "BOUNDARY",
    "OUT_OF_SCOPE",
    "UNKNOWN",
}
_CURRENT_DOMAIN_ELIGIBLE_DECISIONS = _CURRENT_DOMAIN_DECISIONS - {"OUT_OF_SCOPE", "UNKNOWN"}

# Thiếu căn cứ chỉ chặn record/consumer liên quan, không phải lỗi toàn vẹn toàn corpus.
_SOURCE_FINDING_CODES = frozenset(
    {
        "IDENTITY_CONFLICTS",
        "STRUCTURE_GAPS",
        "UNRESOLVED_RELATION_ENDPOINTS",
        "UNADJUDICATED_ACTION_CANDIDATES",
        "UNADJUDICATED_EFFECTIVITY_CANDIDATES",
        "ACTION_TARGETS_NEED_REVIEW",
        "ADJUDICATION_NEEDS_SOURCE",
        "ADJUDICATION_CONFLICTS",
        "ADJUDICATIONS_BLOCKED_FROM_NORMATIVE_GOLD",
        "RECONSTRUCTION_EFFECTIVITY_START_UNKNOWN",
        "RECONSTRUCTION_EFFECTIVITY_END_UNKNOWN",
        "ACTION_PROVISION_TARGETS_UNRESOLVED",
        "VERSION_TRANSITION_CANDIDATES_BLOCKED",
        "CHAIN_READY_TRANSITIONS_NOT_PROMOTED",
        "CHAIN_READY_TRANSITIONS_NEED_REVIEW",
        "PROMOTED_TRANSITIONS_DOMAIN_UNRESOLVED",
        "PROMOTED_TRANSITIONS_BLOCKED_FROM_NORMATIVE_GOLD",
        "DOMAIN_ELIGIBLE_TRANSITIONS_BLOCKED_FROM_NORMATIVE_GOLD",
        "DOMAIN_PROVISIONS_UNRESOLVED",
        "DOMAIN_RELATIONS_NOT_SOURCE_VERIFIED",
        "DOMAIN_RELATION_PRIORITY_QUEUE",
        "DOMAIN_RELATION_SOURCE_REVIEWED_UNRESOLVED",
        "DOMAIN_TEMPORAL_END_BOUNDS_UNKNOWN",
        "DOMAIN_TEMPORAL_SOURCE_CONFLICT_REQUIRES_USER_REVIEW",
        "DOMAIN_RELATION_TEMPORAL_REVIEW_PENDING",
        "DOMAIN_RELATION_TEMPORAL_REVIEW_UNRESOLVED",
        "DOMAIN_RELATION_INTERVAL_CONFLICT",
        "DOMAIN_RELATIONS_BLOCKED_FROM_NORMATIVE_GOLD",
    }
)


def normalize_source_findings(findings: list[dict]) -> list[dict]:
    """Finding active diễn tả căn cứ thiếu, không sinh nghĩa vụ review corpus."""
    aliases = {
        "ACTION_TARGETS_NEED_REVIEW": "ACTION_TARGETS_UNRESOLVED",
        "CHAIN_READY_TRANSITIONS_NEED_REVIEW": "TRANSITION_SOURCE_EVIDENCE_UNRESOLVED",
        "DOMAIN_TEMPORAL_SOURCE_CONFLICT_REQUIRES_USER_REVIEW": "DOMAIN_TEMPORAL_SOURCE_CONFLICT",
        "DOMAIN_RELATION_TEMPORAL_REVIEW_PENDING": "DOMAIN_RELATION_TEMPORAL_UNRESOLVED",
        "DOMAIN_RELATION_SOURCE_REVIEWED_UNRESOLVED": "DOMAIN_RELATION_SOURCE_UNRESOLVED",
        "DOMAIN_RELATION_PRIORITY_QUEUE": "DOMAIN_RELATION_SOURCE_EVIDENCE_UNRESOLVED",
    }
    return [
        {
            **item,
            "code": aliases.get(item["code"], item["code"]),
            "manual_review_required": False,
            "next_step": (
                "Xử lý căn cứ nguồn tại producer; giữ UNKNOWN/CONFLICT và khoanh "
                "record/query/consumer khi bằng chứng chưa đủ. Benchmark/gold xét riêng."
            ),
        }
        for item in findings
    ]


def _utc_now() -> str:
    return datetime.now(UTC).isoformat()


_ACCEPTANCE_DOMAINS = frozenset({"HDLD_LIFECYCLE", "BHTN_TERMINATION", "BHXH_HDLD"})


def _semantic_gate(report: dict) -> dict:
    """Bỏ các trường nhận dạng lần chạy khi so sánh gate đã khóa."""

    return {
        key: value
        for key, value in report.items()
        if key not in {"reconciliation_gate_run_id", "generated_at"}
    }


def _acceptance_questions_input(path: str | Path, project_root: Path) -> dict:
    """Đọc và khóa tập câu hỏi nghiệm thu offline trong project root."""

    question_path = Path(path)
    if not question_path.is_absolute():
        question_path = project_root / question_path
    question_path = question_path.resolve()
    if not question_path.is_relative_to(project_root) or not question_path.is_file():
        raise ReconciliationGateError("acceptance question set phải nằm trong project root")
    lines = [
        line for line in question_path.read_text(encoding="utf-8").splitlines() if line.strip()
    ]
    if not lines:
        raise ReconciliationGateError("acceptance question set không được rỗng")
    question_ids: set[str] = set()
    domains: set[str] = set()
    for line_number, line in enumerate(lines, 1):
        try:
            row = json.loads(line)
        except json.JSONDecodeError as error:
            raise ReconciliationGateError(
                f"acceptance question JSON sai tại dòng {line_number}"
            ) from error
        if not isinstance(row, dict):
            raise ReconciliationGateError(
                f"acceptance question không phải object tại dòng {line_number}"
            )
        question_id = row.get("question_id")
        domain = row.get("domain")
        evidence_ids = row.get("expected_evidence_ids")
        if (
            not isinstance(question_id, str)
            or not question_id.strip()
            or question_id in question_ids
            or domain not in _ACCEPTANCE_DOMAINS
            or not isinstance(row.get("question"), str)
            or not row["question"].strip()
            or not isinstance(evidence_ids, list)
            or not evidence_ids
            or any(not isinstance(value, str) or not value.strip() for value in evidence_ids)
        ):
            raise ReconciliationGateError(
                f"acceptance question schema không hợp lệ tại dòng {line_number}"
            )
        has_as_of = isinstance(row.get("legal_as_of"), str)
        has_interval = isinstance(row.get("legal_interval"), dict)
        if has_as_of == has_interval:
            raise ReconciliationGateError(
                f"acceptance question phải có đúng một mốc thời gian tại dòng {line_number}"
            )
        try:
            if has_as_of:
                date.fromisoformat(row["legal_as_of"])
            else:
                interval = row["legal_interval"]
                start = interval.get("valid_from")
                end = interval.get("valid_to")
                if not isinstance(start, str) or not isinstance(end, str):
                    raise ValueError
                if date.fromisoformat(start) >= date.fromisoformat(end):
                    raise ValueError
        except (TypeError, ValueError) as error:
            raise ReconciliationGateError(
                f"acceptance question có mốc thời gian không hợp lệ tại dòng {line_number}"
            ) from error
        question_ids.add(question_id)
        domains.add(domain)
    if domains != _ACCEPTANCE_DOMAINS:
        raise ReconciliationGateError("acceptance question set phải bao phủ đủ ba domain")
    return {"path": question_path.as_posix(), "sha256": _sha256(question_path)}


def _run(directory: Path, label: str) -> dict:
    path = directory / "run.json"
    try:
        run = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as error:
        raise ReconciliationGateError(f"invalid {label} run: {path}") from error
    if not isinstance(run, dict):
        raise ReconciliationGateError(f"invalid {label} run: {path}")
    return run


def _unresolved_domain_relation_endpoints(path: Path) -> int:
    reviewed_out = {
        "REVIEWED_OUT_RELATION_TYPE_FALSE_POSITIVE",
        "REVIEWED_OUT_UNSUPPORTED_IMPLEMENTATION_RELATION",
        "REVIEWED_OUT_ANACHRONISTIC_TARGET_IDENTITY",
    }
    count = 0
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        row = json.loads(line)
        if (
            row.get("endpoint_resolution_status") == "UNRESOLVED_EXTERNAL_ALIAS"
            and row.get("relation_review_decision") not in reviewed_out
        ):
            count += 1
    return count


def _domain_effectivity_end_unknown_count(reconstruction_dir: Path, domain_scope_dir: Path) -> int:
    domain_by_provision = {}
    for line in (
        (domain_scope_dir / "provision_domain_decisions.jsonl")
        .read_text(encoding="utf-8")
        .splitlines()
    ):
        if line.strip():
            row = json.loads(line)
            domain_by_provision[row["provision_id"]] = row.get("domain_decision")
    provision_by_version = {}
    for line in (
        (reconstruction_dir / "provision_versions.jsonl").read_text(encoding="utf-8").splitlines()
    ):
        if line.strip():
            row = json.loads(line)
            provision_by_version[row["version_id"]] = row.get("provision_id")
    return sum(
        1
        for line in (reconstruction_dir / "effectivity_intervals.jsonl")
        .read_text(encoding="utf-8")
        .splitlines()
        if line.strip()
        for row in [json.loads(line)]
        if row.get("end_bound_state") == "UNKNOWN"
        and row.get("snapshot_eligibility") != "INELIGIBLE_BY_OFFICIAL_STATUS"
        and domain_by_provision.get(provision_by_version.get(row.get("version_id")))
        in _CURRENT_DOMAIN_ELIGIBLE_DECISIONS
    )


def _verified_output(run: dict, directory: Path, name: str, catalog_sha256: str, label: str) -> str:
    path = directory / name
    expected_sha256 = run.get("output_sha256", {}).get(name)
    if (
        run.get("status") != "SUCCEEDED"
        or run.get("catalog_sha256") != catalog_sha256
        or not isinstance(expected_sha256, str)
        or not path.is_file()
        or _sha256(path) != expected_sha256
    ):
        raise ReconciliationGateError(f"{label} is not a verified catalog-matching output")
    return expected_sha256


def _verified_action_target_semantics(
    catalog_path: Path, directories: dict, run: dict, checksums: dict
) -> None:
    """Replay target trước temporal; checksum đúng không chứng minh đúng chủ thể."""
    from labor_law_rag.cross_document.action_targets import resolve_action_targets

    expected = {
        "input_action_candidates_sha256": checksums["actions"],
        "input_identity_documents_sha256": checksums["identity_documents"],
    }
    if run.get("relations_dir") is not None:
        expected["input_relation_candidates_sha256"] = checksums["relations"]
    if any(run.get(key) != digest for key, digest in expected.items()):
        raise ReconciliationGateError("Action target upstream lineage không khớp")
    with tempfile.TemporaryDirectory(prefix="expand-target-replay-") as temporary:
        replay = resolve_action_targets(
            catalog_path,
            directories["legal_candidates"],
            directories["identity"],
            Path(temporary),
            directories["relations"] if run.get("relations_dir") is not None else None,
        )
    if replay["output_sha256"]["action_target_candidates.jsonl"] != checksums["action_targets"]:
        raise ReconciliationGateError("Action target khác subject/number replay từ nguồn hiện tại")


def _adjudication_counts(
    directory: Path,
    catalog_sha256: str,
    upstream_checksums: dict[str, str],
    *,
    provision_scope_producer_code_path: str | Path | None = None,
    queue_producer_code_path: str | Path | None = None,
) -> tuple[dict, dict[str, str]]:
    queue_run = _run(directory, "adjudication queue")
    decision_path = directory / "decision_run.json"
    try:
        decision_run = json.loads(decision_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as error:
        raise ReconciliationGateError(
            f"invalid adjudication decision run: {decision_path}"
        ) from error
    expected_inputs = {
        "identity_documents_sha256": upstream_checksums["identity_documents"],
        "action_candidates_sha256": upstream_checksums["actions"],
        "effectivity_candidates_sha256": upstream_checksums["effectivity"],
        "action_targets_sha256": upstream_checksums["action_targets"],
    }
    scope_checksums = {}
    if queue_run.get("schema_version") == 2 or "provision_scope_run_sha256" in queue_run.get(
        "inputs", {}
    ):
        from labor_law_rag.cross_document.adjudication import (
            verify_domain_processing_partition,
        )
        from labor_law_rag.cross_document.domain_scope import load_provision_domain_scope

        try:
            scope_checksums = verify_domain_processing_partition(
                directory,
                queue_run,
                provision_scope_producer_code_path=provision_scope_producer_code_path,
                queue_producer_code_path=queue_producer_code_path,
            )
            scope_run = load_provision_domain_scope(
                queue_run["provision_scope_dir"],
                catalog_sha256,
                producer_code_path=provision_scope_producer_code_path,
            )
            if any(
                scope_run["inputs"][key]["sha256"] != upstream_checksums[upstream_key]
                for key, upstream_key in (
                    ("identity_documents", "identity_documents"),
                    ("structure_candidates", "structure_candidates"),
                    ("document_relation_candidates", "relations"),
                )
            ):
                raise ValueError("early scope does not match current gate sources")
        except (ValueError, KeyError, OSError) as error:
            raise ReconciliationGateError(str(error)) from error
        expected_inputs.update(scope_checksums)
    if (
        queue_run.get("status") != "SUCCEEDED"
        or queue_run.get("catalog_sha256") != catalog_sha256
        or queue_run.get("inputs") != expected_inputs
        or not isinstance(decision_run, dict)
        or decision_run.get("status") != "SUCCEEDED"
        or decision_run.get("validation", {}).get("status") != "SUCCEEDED"
    ):
        raise ReconciliationGateError("adjudication is not verified against current inputs")

    queue_sha256 = _verified_output(
        queue_run,
        directory,
        "priority_review_queue.jsonl",
        catalog_sha256,
        "adjudication queue",
    )
    if decision_run.get("queue_sha256") != queue_sha256:
        raise ReconciliationGateError("adjudication decisions do not match the current queue")

    output_checksums = {}
    for name in ("rule_assisted_decisions.jsonl", "adjudications.jsonl"):
        path = directory / name
        expected = decision_run.get("output_sha256", {}).get(name)
        if not isinstance(expected, str) or not path.is_file() or _sha256(path) != expected:
            raise ReconciliationGateError(f"adjudication output is not verified: {path}")
        output_checksums[name] = expected

    by_subject_and_decision: Counter[tuple[str, str]] = Counter()
    actual_decisions: Counter[str] = Counter()
    not_blocked = 0
    with (directory / "adjudications.jsonl").open(encoding="utf-8") as file:
        for line in file:
            item = json.loads(line)
            by_subject_and_decision[(item["subject_type"], item["decision"])] += 1
            actual_decisions[item["decision"]] += 1
            not_blocked += (
                item.get("normative_use_status")
                != "BLOCKED_PENDING_VERSION_RELATION_EFFECTIVITY_RECONCILIATION"
            )
    if dict(actual_decisions) != decision_run.get("counts") or sum(
        queue_run["counts"]["subjects"].values()
    ) != sum(actual_decisions.values()):
        raise ReconciliationGateError("adjudication counts do not match reviewed subjects")

    counts = {
        "subjects": queue_run["counts"]["subjects"],
        "decisions": decision_run["counts"],
        "by_subject_and_decision": {
            f"{subject}:{decision}": count
            for (subject, decision), count in sorted(by_subject_and_decision.items())
        },
        "normative_use_not_blocked": not_blocked,
    }
    if scope_checksums:
        counts["domain_input_subjects"] = queue_run["counts"]["domain_input_subjects"]
        counts["domain_excluded_subjects"] = queue_run["counts"]["domain_excluded_subjects"]
    return counts, {"queue": queue_sha256, **output_checksums, **scope_checksums}


def _verified_reconstruction(
    directory: Path, catalog_sha256: str, upstream_checksums: dict[str, str]
) -> tuple[dict, dict[str, str]]:
    run = _run(directory, "reconstruction")
    expected_inputs: dict[str, Any] = dict(upstream_checksums)
    metadata_binding = run.get("inputs", {}).get("official_metadata_manifest")
    if metadata_binding is not None:
        if (
            not isinstance(metadata_binding, dict)
            or _sha256(Path(metadata_binding["path"])) != metadata_binding["sha256"]
        ):
            raise ReconciliationGateError("official metadata manifest binding mismatch")
        expected_inputs["official_metadata_manifest"] = metadata_binding
    processing_binding = run.get("inputs", {}).get("temporal_processing_scope")
    if processing_binding is not None:
        if (
            not isinstance(processing_binding, dict)
            or _sha256(Path(processing_binding["path"]) / "run.json")
            != processing_binding["sha256"]
        ):
            raise ReconciliationGateError("temporal processing binding mismatch")
        verify_processing_scope(processing_binding["path"], catalog_sha256, upstream_checksums)
        expected_inputs["temporal_processing_scope"] = processing_binding
    coverage_checksum = run.get("inputs", {}).get("action_coverage.jsonl")
    if isinstance(coverage_checksum, str):
        expected_inputs["action_coverage.jsonl"] = coverage_checksum
    if (
        run.get("status") != "SUCCEEDED"
        or run.get("catalog_sha256") != catalog_sha256
        or run.get("inputs") != expected_inputs
    ):
        raise ReconciliationGateError("reconstruction is not verified against current inputs")
    checksums = {}
    for name in _RECONSTRUCTION_OUTPUTS:
        path = directory / name
        expected = run.get("output_sha256", {}).get(name)
        if not isinstance(expected, str) or not path.is_file() or _sha256(path) != expected:
            raise ReconciliationGateError(f"reconstruction output is not verified: {path}")
        checksums[name] = expected
    if isinstance(coverage_checksum, str):
        checksums["action_coverage.jsonl"] = coverage_checksum
    return run, checksums


def _verified_provision_targets(
    directory: Path,
    catalog_sha256: str,
    upstream_checksums: dict[str, str],
    structure_dir: Path | None = None,
    adjudication_dir: Path | None = None,
) -> tuple[dict, str]:
    run = _run(directory, "provision targets")
    output_name = "action_provision_targets.jsonl"
    output_path = directory / output_name
    expected = run.get("output_sha256", {}).get(output_name)
    if (
        run.get("status") != "SUCCEEDED"
        or run.get("catalog_sha256") != catalog_sha256
        or run.get("inputs") != upstream_checksums
        or not isinstance(expected, str)
        or not output_path.is_file()
        or _sha256(output_path) != expected
    ):
        raise ReconciliationGateError("provision targets are not verified against current inputs")
    from labor_law_rag.cross_document.provision_targets import (
        _attached_instrument_matches,
        _attached_target_title,
        _matches_ancestors,
        _node_key,
    )
    from labor_law_rag.temporal.reconstruct import _provision_id

    statuses = Counter()
    normative_eligible = 0
    source_items = {}
    attached_nodes = defaultdict(list)
    if structure_dir is not None and adjudication_dir is not None:
        source_items = {
            row["subject_id"]: row
            for row in _jsonl_rows(adjudication_dir / "priority_review_queue.jsonl")
        }
        documents = {
            target["document_id"]
            for item in source_items.values()
            for target in item.get("candidate_target_documents", [])
            if _attached_target_title(item, target["document_id"])
        }
        with (structure_dir / "structure_candidates.jsonl").open() as stream:
            for row in map(json.loads, stream):
                if row.get("document_id") in documents:
                    attached_nodes[row["document_id"]].append(row)
    with output_path.open(encoding="utf-8") as file:
        for line in file:
            item = json.loads(line)
            statuses[item["resolution_status"]] += 1
            normative_eligible += item.get("normative_transition_eligible") is True
            source = source_items.get(item.get("source_action_candidate_id"), {})
            title = _attached_target_title(source, item["target_document_id"]) if source else None
            if title:
                if item.get("target_instrument_title") != title:
                    raise ReconciliationGateError("Target Điều lệ thiếu tên/phạm vi nguồn")
                target = next(
                    t
                    for t in source["candidate_target_documents"]
                    if t["document_id"] == item["target_document_id"]
                )
                document_nodes = attached_nodes[item["target_document_id"]]
                for reference in item["parsed_references"]:
                    nodes = [
                        n
                        for n in document_nodes
                        if _node_key(n) == tuple(reference["structure_key"])
                        and _matches_ancestors(reference, n)
                    ]
                    selected, proof = _attached_instrument_matches(
                        nodes, title, document_nodes, target["number"]
                    )
                    selected_provision_ids = [
                        pid
                        for n in selected
                        if (pid := _provision_id(n["node_candidate_id"])) is not None
                    ]
                    if (
                        reference.get("instrument_scope_evidence") != proof
                        or reference["source_node_candidate_ids"]
                        != sorted(n["node_candidate_id"] for n in selected)
                        or len(selected_provision_ids) != len(selected)
                        or reference["candidate_provision_ids"] != sorted(selected_provision_ids)
                    ):
                        raise ReconciliationGateError("Target Điều lệ không khớp scope/span nguồn")
    expected_counts = run.get("counts", {})
    if (
        sum(statuses.values()) != expected_counts.get("action_document_targets")
        or any(
            count != expected_counts.get(f"resolution_status:{status}")
            for status, count in statuses.items()
        )
        or normative_eligible
    ):
        raise ReconciliationGateError("provision target counts or normative boundary are invalid")
    return run, expected


def _verify_text_replacement_event(
    event: dict,
    structure_dir: Path,
    reconstruction_dir: Path,
    transitions_dir: Path,
    provision_targets_dir: Path,
) -> None:
    """Tái dựng phép thay từ bằng nguồn và tiền nhiệm, không tin nhãn hay checksum tự ghi."""
    from labor_law_rag.temporal.transitions import (
        _apply_text_replacement,
        _text_replacement_instruction,
    )

    evidence = event.get("text_replacement_evidence") or {}
    with (structure_dir / "structure_candidates.jsonl").open() as stream:
        sources = [
            row
            for row in map(json.loads, stream)
            if row.get("node_candidate_id") == evidence.get("source_node_candidate_id")
        ]
    if len(sources) != 1:
        raise ReconciliationGateError("Thay cụm từ thiếu node nguồn duy nhất")
    node = sources[0]
    mappings = [
        row
        for row in _jsonl_rows(provision_targets_dir / "action_provision_targets.jsonl")
        if row.get("source_action_candidate_id") == event.get("source_action_candidate_id")
        and event.get("provision_id") in row.get("candidate_provision_ids", [])
    ]
    if len(mappings) != 1 or (
        mappings[0].get("resolution_status") != "EXACT_UNIQUE"
        or mappings[0].get("action_type") not in {"AMEND", "REPLACE"}
        or mappings[0].get("artifact_id") != node.get("artifact_id")
        or mappings[0].get("artifact_locator") != node.get("source_locator")
    ):
        raise ReconciliationGateError("Thay cụm từ thiếu scope target đã xác minh")
    instruction = _text_replacement_instruction(node.get("direct_content") or "")
    if (
        instruction is None
        or instruction != event.get("text_replacement_instruction")
        or any(
            evidence.get(field) != node.get(source_field)
            for field, source_field in (
                ("artifact_id", "artifact_id"),
                ("artifact_locator", "source_locator"),
                ("source_content_sha256", "source_content_sha256"),
            )
        )
        or (
            evidence.get("replacement_span_start") != instruction["source_span_start"]
            or evidence.get("replacement_span_end") != instruction["source_span_end"]
            or evidence.get("source_action_candidate_id") != event.get("source_action_candidate_id")
            or evidence.get("source_adjudication_id") != event.get("source_adjudication_id")
        )
    ):
        raise ReconciliationGateError("Thay cụm từ không khớp instruction/span nguồn")
    if event.get("content_status") != "FULL_TEXT_REPLACEMENT_EXTRACTED":
        return
    versions = _jsonl_rows(transitions_dir / "successor_version_candidates.jsonl")
    with (reconstruction_dir / "provision_versions.jsonl").open() as stream:
        predecessors = [
            row
            for row in map(json.loads, stream)
            if row.get("version_id") == event.get("predecessor_version_id")
        ]
    if not predecessors:
        predecessors = [
            row for row in versions if row.get("version_id") == event.get("predecessor_version_id")
        ]
    successors = [
        row for row in versions if row.get("version_id") == event.get("successor_version_id")
    ]
    if len(predecessors) != 1 or len(successors) != 1:
        raise ReconciliationGateError("Thay cụm từ thiếu tiền nhiệm/kế nhiệm duy nhất")
    previous, successor = predecessors[0], successors[0]
    from labor_law_rag.parsing.vbpl import _stable_id

    text = _apply_text_replacement(previous["text_normalized"], instruction)
    expected_evidence = evidence | {
        "text_replacement_instruction": instruction,
        "predecessor_version_id": previous["version_id"],
        "predecessor_content_hash": previous["content_hash"],
    }
    if (
        text is None
        or successor.get("text_normalized") != text
        or (
            successor.get("provision_id") != previous.get("provision_id")
            or successor.get("provision_id") != event.get("provision_id")
            or successor.get("content_hash") != hashlib.sha256(text.encode()).hexdigest()
            or previous.get("content_hash")
            != hashlib.sha256(previous["text_normalized"].encode()).hexdigest()
            or successor.get("version_id")
            != _stable_id("provision-version", event["provision_id"], successor.get("content_hash"))
            or expected_evidence not in successor.get("evidence", [])
        )
    ):
        raise ReconciliationGateError("Nội dung thay cụm từ không khớp replay tiền nhiệm/nguồn")


def _verify_addition_document_end(
    event: dict, transitions_dir: Path, reconstruction_dir: Path, provision_targets_dir: Path
) -> None:
    """Tái kiểm Action khởi tạo và lệnh chấm dứt toàn văn bản, kể cả khi rehash output."""
    from labor_law_rag.parsing.vbpl import _stable_id
    from labor_law_rag.temporal.transitions import (
        _addition_document_ending,
        _addition_lifecycle_blockers,
    )

    addition_path = transitions_dir / "addition_version_candidates.jsonl"
    receipt = _run(transitions_dir, "transition candidates")
    if receipt.get("output_sha256", {}).get(addition_path.name) != _sha256(addition_path):
        raise ReconciliationGateError("Chuỗi ADD kết thúc không khớp checksum candidate khởi tạo")
    additions = [
        r
        for r in _jsonl_rows(transitions_dir / "addition_version_candidates.jsonl")
        if r.get("version_id") == event.get("predecessor_version_id")
        and r.get("provision_id") == event.get("provision_id")
    ]
    if len(additions) != 1:
        raise ReconciliationGateError("Chuỗi ADD kết thúc thiếu candidate khởi tạo duy nhất")
    addition = additions[0]
    mappings = _jsonl_rows(provision_targets_dir / "action_provision_targets.jsonl")
    creating_mappings = [
        r
        for r in mappings
        if r["source_action_candidate_id"] == addition["source_action_candidate_id"]
        and r["target_document_id"] == addition["target_document_id"]
        and r.get("action_type") == "ADD"
        and r.get("reference_scope_complete") is True
        and any(
            a.get("new_structure_key") == addition["structure_key"]
            for a in r.get("addition_anchors", [])
        )
    ]
    if len(creating_mappings) != 1:
        raise ReconciliationGateError("Chuỗi ADD kết thúc không khớp văn bản/neo khởi tạo nguồn")
    actions = {
        (r["source_action_candidate_id"], r["target_entity_id"]): r
        for r in _jsonl_rows(reconstruction_dir / "legislative_actions.jsonl")
    }
    dates = {key: action["effective_date"] for key, action in actions.items()}
    blockers = _addition_lifecycle_blockers(addition, mappings, dates)
    ending = _addition_document_ending(addition, blockers, mappings)
    if ending is None:
        raise ReconciliationGateError("Chuỗi ADD kết thúc không có scope/ngày duy nhất")
    source_id = ending["source_action_candidate_id"]
    action = actions.get((source_id, addition["target_document_id"]), {})
    creator_id = _stable_id(
        "provision-transition-candidate",
        addition["source_action_candidate_id"],
        addition["target_document_id"],
        addition["provision_id"],
    )
    creators = [
        r
        for r in _jsonl_rows(transitions_dir / "provision_transition_candidates.jsonl")
        if r["transition_candidate_id"] == creator_id
        and r.get("chain_status") == "CHAIN_READY_ADDITION"
        and r.get("successor_version_id") == addition["version_id"]
        and r.get("effective_date") == addition["effective_date"]
    ]
    if len(creators) != 1 or (
        event.get("addition_document_end_evidence")
        != {
            "creating_transition_candidate_id": creator_id,
            "creating_source_action_candidate_id": addition["source_action_candidate_id"],
            "ending_action_provision_target_id": ending["action_provision_target_id"],
        }
        or any(
            event.get(key) != value
            for key, value in {
                "transition_candidate_id": _stable_id(
                    "provision-transition-candidate",
                    source_id,
                    addition["target_document_id"],
                    addition["provision_id"],
                ),
                "action_id": action.get("action_id"),
                "source_action_candidate_id": source_id,
                "source_adjudication_id": ending["source_adjudication_id"],
                "action_type": ending["action_type"],
                "effective_date": action.get("effective_date"),
                "artifact_id": ending["artifact_id"],
                "artifact_locator": ending["artifact_locator"],
                "chain_status": "CHAIN_READY_REPEAL",
                "content_status": "REPEAL_END_ONLY",
                "successor_version_id": None,
                "target_resolution_status": "EXACT_DOCUMENT_SCOPE",
                "target_scope_kind": "DOCUMENT",
                "document_scope_operation": ending["document_scope_operation"],
                "reference_scope_complete": True,
            }.items()
        )
    ):
        raise ReconciliationGateError("Chuỗi ADD kết thúc không khớp replay Action/phạm vi nguồn")


def _verified_transitions(
    directory: Path,
    catalog_sha256: str,
    upstream_checksums: dict[str, str],
    provision_targets_dir: Path,
    structure_dir: Path | None = None,
    reconstruction_dir: Path | None = None,
) -> tuple[dict, dict[str, str]]:
    run = _run(directory, "transition candidates")
    if (
        run.get("status") != "SUCCEEDED"
        or run.get("catalog_sha256") != catalog_sha256
        or run.get("inputs") != upstream_checksums
    ):
        raise ReconciliationGateError("transition candidates do not match current inputs")
    checksums = {}
    normative_eligible = 0
    actual_counts = Counter()
    scoped_mappings = None
    transition_groups = None
    prior_blocked_dates = defaultdict(list)
    for name in _TRANSITION_OUTPUTS:
        path = directory / name
        expected = run.get("output_sha256", {}).get(name)
        if not isinstance(expected, str) or not path.is_file() or _sha256(path) != expected:
            raise ReconciliationGateError(f"transition candidate output is not verified: {path}")
        checksums[name] = expected
        with path.open(encoding="utf-8") as file:
            for line in file:
                item = json.loads(line)
                normative_eligible += item.get("normative_transition_eligible") is True
                actual_counts[name] += 1
                if name == "provision_transition_candidates.jsonl":
                    if item.get("chain_status") == "CHAIN_READY_REPEAL":
                        from labor_law_rag.temporal.transitions import _same_date_old_version_ending

                        if transition_groups is None:
                            transition_groups = defaultdict(list)
                            for row in _jsonl_rows(path):
                                transition_groups[
                                    (row["provision_id"], row.get("effective_date"))
                                ].append(row)
                                if row.get("chain_status", "").startswith("BLOCKED_") and row.get(
                                    "effective_date"
                                ):
                                    prior_blocked_dates[row["provision_id"]].append(
                                        row["effective_date"]
                                    )
                        group = transition_groups[
                            (item["provision_id"], item.get("effective_date"))
                        ]
                        if len(group) > 1 or "same_date_end_evidence" in item:
                            ending = _same_date_old_version_ending(group)
                            other_events = [
                                r
                                for r in group
                                if r["transition_candidate_id"] != item["transition_candidate_id"]
                            ]
                            if (
                                ending is None
                                or ending["transition_candidate_id"]
                                != item["transition_candidate_id"]
                                or item.get("same_date_end_evidence")
                                != sorted(r["transition_candidate_id"] for r in other_events)
                                or any(
                                    r.get("chain_status") != "BLOCKED_SAME_DATE_MULTIPLE_ACTIONS"
                                    for r in other_events
                                )
                                or any(
                                    date < item["effective_date"]
                                    for date in prior_blocked_dates[item["provision_id"]]
                                )
                            ):
                                raise ReconciliationGateError(
                                    "Cận cuối cùng ngày không khớp nhóm Action/chuỗi trước đó"
                                )
                    if "addition_document_end_evidence" in item or (
                        item.get("chain_status") == "CHAIN_READY_REPEAL"
                        and str(item.get("provision_id", "")).startswith("added-provision:")
                    ):
                        if reconstruction_dir is None:
                            raise ReconciliationGateError("Chuỗi ADD kết thúc thiếu reconstruction")
                        _verify_addition_document_end(
                            item, directory, reconstruction_dir, provision_targets_dir
                        )
                    if (
                        "text_replacement_instruction" in item
                        or item.get("content_status") == "FULL_TEXT_REPLACEMENT_EXTRACTED"
                    ):
                        if structure_dir is None or reconstruction_dir is None:
                            raise ReconciliationGateError("Thay cụm từ thiếu input replay")
                        _verify_text_replacement_event(
                            item,
                            structure_dir,
                            reconstruction_dir,
                            directory,
                            provision_targets_dir,
                        )
                    if "target_provision_scope" in item or (
                        item.get("action_type") == "REPEAL"
                        and item.get("target_resolution_status") == "EXACT_UNIQUE"
                    ):
                        from labor_law_rag.cross_document.provision_targets import (
                            resolved_repeal_provision_scope,
                        )

                        if scoped_mappings is None:
                            scoped_mappings = _jsonl_rows(
                                provision_targets_dir / "action_provision_targets.jsonl"
                            )
                        matching = [
                            row
                            for row in scoped_mappings
                            if row["source_action_candidate_id"]
                            == item["source_action_candidate_id"]
                            and item["provision_id"] in row["candidate_provision_ids"]
                        ]
                        if len(matching) != 1:
                            raise ReconciliationGateError("Đích bãi bỏ không khớp mapping nguồn")
                        partial_scope = matching[0]["resolution_status"] != "EXACT_UNIQUE"
                        if (partial_scope or "target_provision_scope" in item) and (
                            resolved_repeal_provision_scope(matching[0], item["provision_id"])
                            != item.get("target_provision_scope")
                            or item.get("source_target_resolution_status")
                            != matching[0]["resolution_status"]
                            or item.get("source_reference_scope_complete")
                            != matching[0].get("reference_scope_complete")
                            or item.get("target_resolution_status") != "EXACT_UNIQUE"
                            or item.get("reference_scope_complete") is not True
                            or item.get("action_type") != "REPEAL"
                        ):
                            raise ReconciliationGateError(
                                "Phạm vi bãi bỏ cục bộ không khớp mapping nguồn"
                            )
                    actual_counts[f"chain_status:{item['chain_status']}"] += 1
    expected_counts = run.get("counts", {})
    if (
        normative_eligible
        or actual_counts["provision_transition_candidates.jsonl"]
        != expected_counts.get("transition_candidates")
        or actual_counts["successor_version_candidates.jsonl"]
        != expected_counts.get("successor_version_candidates")
        or actual_counts["interval_adjustment_candidates.jsonl"]
        != expected_counts.get("interval_adjustment_candidates")
        or any(
            count != expected_counts.get(status)
            for status, count in actual_counts.items()
            if status.startswith("chain_status:")
        )
    ):
        raise ReconciliationGateError("transition counts or normative boundary are invalid")
    return run, checksums


def _verified_promotion(
    directory: Path, catalog_sha256: str, upstream_checksums: dict[str, str]
) -> tuple[dict, dict[str, str]]:
    run = _run(directory, "transition promotion")
    if (
        run.get("status") != "SUCCEEDED"
        or run.get("catalog_sha256") != catalog_sha256
        or run.get("inputs") != upstream_checksums
    ):
        raise ReconciliationGateError("transition promotion does not match current inputs")
    checksums = {}
    actual = Counter()
    for name in _PROMOTION_OUTPUTS:
        path = directory / name
        expected = run.get("output_sha256", {}).get(name)
        if not isinstance(expected, str) or not path.is_file() or _sha256(path) != expected:
            raise ReconciliationGateError(f"transition promotion output is not verified: {path}")
        checksums[name] = expected
        with path.open(encoding="utf-8") as file:
            for line in file:
                item = json.loads(line)
                actual[name] += 1
                if name == "transition_promotion_decisions.jsonl":
                    decision = item.get("legal_transition_decision")
                    actual[f"legal_transition_decision:{decision}"] += 1
                    if item.get("normative_transition_eligible") is not (decision == "VERIFIED"):
                        raise ReconciliationGateError("invalid transition promotion eligibility")
                elif name == "normative_legislative_actions.jsonl":
                    if item.get("normative_graph_eligible") is not True:
                        raise ReconciliationGateError("promoted action is not graph eligible")
                elif item.get("normative_transition_eligible") is not True:
                    raise ReconciliationGateError("promoted normative row is not eligible")
    counts = run.get("counts", {})
    expected_counts = {
        "transition_promotion_decisions.jsonl": "transition_promotion_decisions",
        "normative_provision_versions.jsonl": "normative_provision_versions",
        "normative_effectivity_intervals.jsonl": "normative_effectivity_intervals",
        "normative_legislative_actions.jsonl": "normative_legislative_actions",
    }
    if any(actual[name] != counts.get(key) for name, key in expected_counts.items()) or any(
        count != counts.get(status)
        for status, count in actual.items()
        if status.startswith("legal_transition_decision:")
    ):
        raise ReconciliationGateError("transition promotion counts are invalid")
    return run, checksums


def _verified_domain_scope(
    directory: Path,
    catalog_sha256: str,
    upstream_checksums: dict[str, str],
    reconstruction_dir: Path | None = None,
) -> tuple[dict, dict[str, str]]:
    run = _run(directory, "domain scope")
    expected_inputs: dict[str, Any] = dict(upstream_checksums)
    if "provision_scope_run_sha256" in upstream_checksums:
        from labor_law_rag.cross_document.domain_scope import load_provision_domain_scope

        try:
            scope_dir = Path(run["provision_scope_dir"])
            binding = run.get("inputs", {}).get("provision_scope_producer_code")
            if binding is not None:
                if (
                    not isinstance(binding, dict)
                    or _sha256(Path(binding["path"])) != binding["sha256"]
                ):
                    raise ValueError("provision scope producer code binding mismatch")
                expected_inputs["provision_scope_producer_code"] = binding
            load_provision_domain_scope(
                scope_dir, catalog_sha256, producer_code_path=binding["path"] if binding else None
            )
            if _sha256(scope_dir / "run.json") != upstream_checksums["provision_scope_run_sha256"]:
                raise ValueError("domain scope source receipt mismatch")
        except (ValueError, KeyError, OSError) as error:
            raise ReconciliationGateError(str(error)) from error
    if (
        run.get("status") != "SUCCEEDED"
        or run.get("catalog_sha256") != catalog_sha256
        or run.get("inputs") != expected_inputs
    ):
        raise ReconciliationGateError("domain scope does not match current inputs")

    base_versions = {}
    predecessor_ids = set()
    if reconstruction_dir is not None:
        path = reconstruction_dir / "provision_versions.jsonl"
        if _sha256(path) != upstream_checksums.get("reconstruction_provision_versions.jsonl"):
            raise ReconciliationGateError("domain base-version lineage mismatch")
        base_versions = {row["version_id"]: row for row in _jsonl_rows(path)}
        action_path = directory / "domain_normative_legislative_actions.jsonl"
        _verified_output(
            run, directory, action_path.name, catalog_sha256, "domain predecessor actions"
        )
        predecessor_ids = {row.get("ends_version_id") for row in _jsonl_rows(action_path)}
    checksums = {}
    actual = Counter()
    resolution_rows = {}
    binding = run.get("inputs", {}).get("review_resolution")
    if binding is not None:
        try:
            bundle = load_resolution(
                binding["path"],
                snapshot_cutoff=run["snapshot_cutoff"],
                catalog_sha256=catalog_sha256,
            )
            if bundle.sha256 != binding["sha256"]:
                raise ReviewResolutionError("resolution checksum mismatch")
            resolution_rows = {
                row["review_case_id"]: application_marker(row) for row in bundle.rows
            }
        except (ReviewResolutionError, KeyError, TypeError) as error:
            raise ReconciliationGateError(str(error)) from error
    extra_outputs = (
        "b0_legislative_actions.jsonl",
        "b0_provision_versions.jsonl",
        "source_dependency_candidates.jsonl",
    )
    outputs = _DOMAIN_SCOPE_OUTPUTS + tuple(
        name
        for name in extra_outputs
        if run.get("schema_version") == 3 or name in run.get("output_sha256", {})
    )
    b0_endpoint_ids = set()
    b0_version_ids = set()
    for name in outputs:
        path = directory / name
        expected = run.get("output_sha256", {}).get(name)
        if not isinstance(expected, str) or not path.is_file() or _sha256(path) != expected:
            raise ReconciliationGateError(f"domain scope output is not verified: {path}")
        checksums[name] = expected
        with path.open(encoding="utf-8") as file:
            for line in file:
                item = json.loads(line)
                actual[name] += 1
                if name in extra_outputs:
                    if name == "b0_legislative_actions.jsonl":
                        if (
                            item.get("b0_content_required") is not True
                            or item.get("verification_status") != "VERIFIED_LEGISLATIVE_TRANSITION"
                            or item.get("normative_transition_eligible") is not True
                        ):
                            raise ReconciliationGateError("invalid B0 retained action")
                        b0_endpoint_ids.update(
                            item[key]
                            for key in ("creates_version_id", "ends_version_id")
                            if item.get(key)
                        )
                    elif name == "b0_provision_versions.jsonl":
                        if (
                            not isinstance(item.get("version_id"), str)
                            or item["version_id"] in b0_version_ids
                        ):
                            raise ReconciliationGateError("invalid B0 retained version")
                        b0_version_ids.add(item["version_id"])
                    elif item.get("verification_status") != "CANDIDATE" or any(
                        item.get(key) is True
                        for key in ("normative_graph_eligible", "normative_retrieval_eligible")
                    ):
                        raise ReconciliationGateError("dependency candidate was promoted")
                    continue
                if item.get("case_type") in {"DOMAIN_SCOPE", "DOMAIN_TRANSITION"}:
                    marker = resolution_rows.get(item.get("review_case_id"))
                    if marker is None or any(
                        item.get(key) != value for key, value in marker.items()
                    ):
                        raise ReconciliationGateError("domain resolution marker is not verified")
                if name == "domain_documents.jsonl":
                    if item.get("labor_domain_eligible") is not True:
                        raise ReconciliationGateError("domain document is not labor eligible")
                    continue
                decision = item.get("domain_decision")
                if name == "provision_domain_decisions.jsonl":
                    allowed = {
                        "IN_SCOPE_VERIFIED_ACTION_PATH",
                        "IN_SCOPE_WHOLE_DOCUMENT_ANCHOR",
                        "IN_SCOPE_PROVISION_TEXT_SOURCE",
                        "IN_SCOPE_STRUCTURAL_CONTEXT",
                        "OUT_OF_SCOPE_PROVISION_REVIEWED",
                    } | _CURRENT_DOMAIN_DECISIONS
                    in_scope = decision in _CURRENT_DOMAIN_ELIGIBLE_DECISIONS or decision in {
                        "IN_SCOPE_VERIFIED_ACTION_PATH",
                        "IN_SCOPE_WHOLE_DOCUMENT_ANCHOR",
                        "IN_SCOPE_PROVISION_TEXT_SOURCE",
                        "IN_SCOPE_STRUCTURAL_CONTEXT",
                    }
                    if decision not in allowed or item.get("labor_domain_eligible") is not (
                        in_scope
                    ):
                        raise ReconciliationGateError("invalid provision-domain decision")
                    actual[f"provision_domain:{decision}"] += 1
                    continue
                if name.startswith("domain_normative_"):
                    source_bound_predecessor = (
                        name == "domain_normative_provision_versions.jsonl"
                        and item.get("version_id") in predecessor_ids
                        and item == base_versions.get(item.get("version_id"))
                    )
                    valid_normative_row = (
                        (
                            item.get("normative_transition_eligible") is True
                            or source_bound_predecessor
                        )
                        if decision is None
                        else (
                            decision == "IN_SCOPE_VERIFIED_ACTION_PATH"
                            and item.get("labor_domain_eligible") is True
                        )
                        or decision
                        in _CURRENT_DOMAIN_ELIGIBLE_DECISIONS
                        | {"IN_SCOPE_SOURCE_BACKED", "IN_SCOPE_TARGET_PROVISION_SOURCE"}
                    )
                    if not valid_normative_row:
                        raise ReconciliationGateError("invalid domain normative row")
                    if name == "domain_normative_legislative_actions.jsonl":
                        if item.get("normative_graph_eligible") is not True:
                            raise ReconciliationGateError("domain action is not graph eligible")
                    elif (
                        item.get("normative_transition_eligible") is not True
                        and not source_bound_predecessor
                    ):
                        raise ReconciliationGateError(
                            "domain normative row is not transition eligible"
                        )
                    continue
                eligible_decisions = {
                    "IN_SCOPE_SOURCE_BACKED",
                    "IN_SCOPE_TARGET_PROVISION_SOURCE",
                }
                allowed_decisions = eligible_decisions | {
                    "DEFERRED_BOUNDARY_PENDING_VERIFIED_RELATION",
                    "OUT_OF_SCOPE_TARGET_PROVISION_REVIEWED",
                    "UNRESOLVED_NO_SOURCE_PATH",
                }
                if decision not in allowed_decisions:
                    raise ReconciliationGateError("invalid labor-domain decision")
                if item.get("labor_domain_eligible") is not (decision in eligible_decisions):
                    raise ReconciliationGateError("invalid labor-domain eligibility")
                if name == "promoted_transition_domain_decisions.jsonl":
                    reviewed_exclusion = (
                        item.get("case_type") == "DOMAIN_TRANSITION"
                        and item.get("review_case_id") in resolution_rows
                        and is_fail_closed_decision(item.get("final_decision"))
                        and item.get("labor_domain_eligible") is False
                        and item.get("normative_transition_eligible") is False
                    )
                    if (
                        item.get("normative_transition_eligible") is not True
                        and not reviewed_exclusion
                    ):
                        raise ReconciliationGateError("domain transition was not promoted")
                    actual[f"promoted_transition_domain:{decision}"] += 1
    counts = run.get("counts", {})
    if b0_endpoint_ids != b0_version_ids:
        raise ReconciliationGateError("B0 retained action endpoints are not closed")
    expected_counts = {
        "domain_documents.jsonl": "domain_documents",
        "verified_action_domain_decisions.jsonl": "verified_action_domain_decisions",
        "promoted_transition_domain_decisions.jsonl": ("promoted_transition_domain_decisions"),
        "provision_domain_decisions.jsonl": "provision_domain_decisions",
        "domain_normative_provision_versions.jsonl": "domain_normative_provision_versions",
        "domain_normative_effectivity_intervals.jsonl": ("domain_normative_effectivity_intervals"),
        "domain_normative_legislative_actions.jsonl": ("domain_normative_legislative_actions"),
        **{name: name.removesuffix(".jsonl") for name in outputs if name in extra_outputs},
    }
    if any(actual[name] != counts.get(key) for name, key in expected_counts.items()) or any(
        count != counts.get(status)
        for status, count in actual.items()
        if status.startswith(("promoted_transition_domain:", "provision_domain:"))
    ):
        raise ReconciliationGateError("domain scope counts are invalid")
    return run, checksums


def _verified_domain_relations(
    directory: Path, catalog_sha256: str, upstream_checksums: dict[str, str]
) -> tuple[dict, dict[str, str]]:
    run = _run(directory, "domain relation review")
    if (
        run.get("status") != "SUCCEEDED"
        or run.get("catalog_sha256") != catalog_sha256
        or run.get("inputs") != upstream_checksums
    ):
        raise ReconciliationGateError("domain relation review does not match current inputs")

    checksums = {}
    actual = Counter()
    source_actions = {}
    processing_context = None
    binding = run.get("inputs", {}).get("source_action_reconstruction")
    if binding is not None:
        directory_source = Path(binding["path"])
        if _sha256(directory_source / "run.json") != binding["sha256"]:
            raise ReconciliationGateError("source Action producer checksum không khớp")
        from labor_law_rag.cross_document.domain_relations import (
            _relation_processing_scope_proof,
            _source_action_processing_context,
            _source_action_supplement,
        )

        supplement, supplement_inputs = _source_action_supplement(
            directory_source, catalog_sha256, upstream_checksums
        )
        if any(run["inputs"].get(key) != value for key, value in supplement_inputs.items()):
            raise ReconciliationGateError("source Action lineage không khớp")
        source_actions = {row["action_id"]: row for row in supplement}
        processing_context = _source_action_processing_context(directory_source, catalog_sha256)
        if (
            run["inputs"].get("source_action_processing_decisions.jsonl")
            != processing_context["ledger_sha256"]
        ):
            raise ReconciliationGateError("source Action processing checksum không khớp")
    allowed_decisions = {
        "NEEDS_ENDPOINT",
        "VERIFIED_ACTION_BACKED",
        "VERIFIED_DIRECT_OFFICIAL_SOURCE",
        "VERIFIED_SOURCE_SPAN",
        "VERIFIED_SOURCE_SPAN_TYPE_CORRECTED",
        "CONFLICT_SOURCE_SPAN_TYPE",
        "NEEDS_ACTION_OR_TYPE_SOURCE",
        "NEEDS_SOURCE_SPAN",
        "REVIEWED_OUT_RELATION_TYPE_FALSE_POSITIVE",
        "REVIEWED_OUT_UNSUPPORTED_IMPLEMENTATION_RELATION",
        "REVIEWED_OUT_ANACHRONISTIC_TARGET_IDENTITY",
        "REVIEWED_NO_DIRECT_SOURCE_FOUND",
    }
    reviewed_out_decisions = {
        "REVIEWED_OUT_RELATION_TYPE_FALSE_POSITIVE",
        "REVIEWED_OUT_UNSUPPORTED_IMPLEMENTATION_RELATION",
        "REVIEWED_OUT_ANACHRONISTIC_TARGET_IDENTITY",
    }
    for name in _DOMAIN_RELATION_OUTPUTS:
        path = directory / name
        expected = run.get("output_sha256", {}).get(name)
        if not isinstance(expected, str) or not path.is_file() or _sha256(path) != expected:
            raise ReconciliationGateError(f"domain relation output is not verified: {path}")
        checksums[name] = expected
        with path.open(encoding="utf-8") as file:
            for line in file:
                item = json.loads(line)
                if item.get("normative_graph_eligible") is not False:
                    raise ReconciliationGateError(
                        "domain relation review crossed a normative boundary"
                    )
                actual[name] += 1
                if name == "domain_relation_decisions.jsonl":
                    decision = item.get("relation_review_decision")
                    domain_slice = item.get("domain_slice")
                    source_verified = decision in {
                        "VERIFIED_ACTION_BACKED",
                        "VERIFIED_DIRECT_OFFICIAL_SOURCE",
                        "VERIFIED_SOURCE_SPAN",
                        "VERIFIED_SOURCE_SPAN_TYPE_CORRECTED",
                    }
                    reviewed_out = decision in reviewed_out_decisions
                    reviewed_unresolved = decision == "REVIEWED_NO_DIRECT_SOURCE_FOUND"
                    auto_reviewed_out = (
                        reviewed_out and item.get("review_status") == "AUTO_REVIEWED_OUT"
                    )
                    review_status = item.get("review_status")
                    expected_review_status = (
                        "AUTO_REVIEWED_OUT"
                        if auto_reviewed_out
                        else "REVIEWED_OUT"
                        if reviewed_out
                        else "REVIEWED_UNRESOLVED"
                        if reviewed_unresolved
                        else "REVIEWED_VERIFIED"
                        if decision == "VERIFIED_DIRECT_OFFICIAL_SOURCE"
                        else "AUTO_VERIFIED"
                        if source_verified
                        else "UNREVIEWED"
                    )
                    if (
                        decision not in allowed_decisions
                        or item.get("source_relation_verified") is not source_verified
                        or review_status != expected_review_status
                        or domain_slice
                        not in {
                            "DOMAIN_INTERNAL",
                            "DOMAIN_OTHER_BOUNDARY",
                            "DOMAIN_PRIORITY_BOUNDARY",
                        }
                    ):
                        raise ReconciliationGateError("invalid domain relation decision")
                    actual[f"relation_review:{decision}"] += 1
                    actual[f"review_status:{review_status}"] += 1
                    actual[f"domain_slice:{domain_slice}"] += 1
                    if domain_slice == "DOMAIN_PRIORITY_BOUNDARY":
                        actual[
                            "priority_boundary_reviewed_out"
                            if reviewed_out
                            else "priority_boundary_source_verified"
                            if source_verified
                            else "priority_boundary_unresolved"
                        ] += 1
                elif name == "source_verified_domain_relations.jsonl":
                    if "processing_scope_evidence" in item:
                        if processing_context is None:
                            raise ReconciliationGateError(
                                "relation processing scope proof không khớp"
                            )
                        from labor_law_rag.cross_document.domain_relations import (
                            _relation_processing_scope_proof,
                        )

                        expected = _relation_processing_scope_proof(
                            item["source_entity_id"],
                            item["target_entity_id"],
                            item,
                            processing_context,
                        )
                        if expected is None or item["processing_scope_evidence"] != expected:
                            raise ReconciliationGateError(
                                "relation processing scope proof không khớp"
                            )
                    if "source_action_evidence" in item:
                        action = source_actions.get(item.get("verified_action_id"))
                        if (
                            action is None
                            or action != item["source_action_evidence"]
                            or any(
                                item.get(key) != action.get(source_key)
                                for key, source_key in (
                                    ("artifact_id", "artifact_id"),
                                    ("artifact_locator", "artifact_locator"),
                                    ("legal_basis_provision_id", "asserted_by_provision_id"),
                                    ("target_entity_id", "target_entity_id"),
                                    ("event_date", "effective_date"),
                                )
                            )
                        ):
                            raise ReconciliationGateError("source Action binding không khớp")
                    if (
                        item.get("verification_status")
                        not in {
                            "VERIFIED_ACTION_BACKED_RELATION",
                            "SOURCE_SPAN_VERIFIED_TEMPORAL_UNRESOLVED",
                        }
                        or item.get("valid_from") is not None
                        or item.get("valid_to") is not None
                        or item.get("start_bound_state") != "UNKNOWN"
                        or item.get("end_bound_state") != "UNKNOWN"
                    ):
                        raise ReconciliationGateError("domain relation temporal state is invalid")
                elif name == "priority_relation_review_queue.jsonl":
                    domain_slice = item.get("domain_slice")
                    if (
                        item.get("source_relation_verified") is not False
                        or domain_slice
                        not in {
                            "DOMAIN_INTERNAL",
                            "DOMAIN_PRIORITY_BOUNDARY",
                            "DOMAIN_OTHER_BOUNDARY",
                        }
                        or item.get("review_priority")
                        != (
                            "CRITICAL"
                            if domain_slice == "DOMAIN_PRIORITY_BOUNDARY"
                            else "HIGH"
                            if domain_slice == "DOMAIN_INTERNAL"
                            else "LOW"
                        )
                    ):
                        raise ReconciliationGateError("invalid domain relation review queue row")
                else:
                    metadata_status = item.get("relation_metadata_status")
                    if (
                        item.get("relation_path_verification_status")
                        != "VERIFIED_ACTION_BACKED_RELATION_PATH"
                        or item.get("labor_domain_relation_path_eligible") is not True
                        or item.get("effective_date_bound_state") != "KNOWN"
                        or not isinstance(item.get("effective_date"), str)
                        or metadata_status
                        not in {
                            "ACTION_AND_METADATA_RELATION_VERIFIED",
                            "ACTION_RELATION_VERIFIED_METADATA_ABSENT",
                        }
                    ):
                        raise ReconciliationGateError(
                            "invalid deferred transition relation decision"
                        )
                    actual[f"deferred_transition_relation:{metadata_status}"] += 1

    counts = run.get("counts", {})
    output_count_keys = {
        "domain_relation_decisions.jsonl": "domain_relation_decisions",
        "source_verified_domain_relations.jsonl": "source_verified_domain_relations",
        "priority_relation_review_queue.jsonl": "priority_relation_review_queue",
        "deferred_transition_relation_decisions.jsonl": ("deferred_transition_relation_decisions"),
    }
    if any(actual[name] != counts.get(key) for name, key in output_count_keys.items()) or any(
        count != counts.get(key)
        for key, count in actual.items()
        if key.startswith(
            (
                "relation_review:",
                "domain_slice:",
                "priority_boundary_",
                "deferred_transition_relation:",
                "review_status:",
            )
        )
    ):
        raise ReconciliationGateError("domain relation review counts are invalid")
    return run, checksums


def _verified_domain_boundary(
    directory: Path,
    catalog_sha256: str,
    upstream_checksums: dict[str, str],
    source_assertions_path: Path | None = None,
    structure_candidates_path: Path | None = None,
    domain_scope_versions_path: Path | None = None,
    domain_scope_intervals_path: Path | None = None,
    source_manifest_path: Path | None = None,
    catalog_path: Path | None = None,
    identity_documents_path: Path | None = None,
    temporal_decisions_path: Path | None = None,
    provision_targets_path: Path | None = None,
    provision_identities_path: Path | None = None,
) -> tuple[dict, dict[str, str]]:
    run = _run(directory, "domain boundary promotion")
    if (
        run.get("status") != "SUCCEEDED"
        or run.get("catalog_sha256") != catalog_sha256
        or run.get("inputs") != upstream_checksums
        or run.get("normative_overlay_status")
        not in {"PARTIAL_TEMPORAL_CLOSURE", "TEMPORAL_CLOSURE_VERIFIED"}
    ):
        raise ReconciliationGateError("domain boundary promotion does not match current inputs")

    checksums = {}
    rows: dict[str, list[dict]] = {}
    for name in _DOMAIN_BOUNDARY_OUTPUTS:
        path = directory / name
        expected = run.get("output_sha256", {}).get(name)
        if not isinstance(expected, str) or not path.is_file() or _sha256(path) != expected:
            raise ReconciliationGateError(f"domain boundary output is not verified: {path}")
        checksums[name] = expected
        with path.open(encoding="utf-8") as file:
            rows[name] = [json.loads(line) for line in file]

    transitions = rows["boundary_transition_domain_decisions.jsonl"]
    actions = rows["boundary_normative_legislative_actions.jsonl"]
    versions = rows["boundary_normative_provision_versions.jsonl"]
    intervals = rows["boundary_normative_effectivity_intervals.jsonl"]
    queue = rows["boundary_temporal_review_queue.jsonl"]
    domain_versions = rows["domain_temporal_provision_versions.jsonl"]
    domain_intervals = rows["domain_temporal_effectivity_intervals.jsonl"]
    domain_queue = rows["domain_temporal_review_queue.jsonl"]
    if "reconstruction_action_coverage.jsonl" in upstream_checksums:
        from labor_law_rag.temporal.reconstruct import (
            _load_action_coverage,
            _partial_document_open_ended,
        )

        coverage_path = Path(run.get("action_coverage_path", ""))
        if (
            not coverage_path.is_file()
            or _sha256(coverage_path) != upstream_checksums["reconstruction_action_coverage.jsonl"]
            or identity_documents_path is None
            or domain_scope_versions_path is None
        ):
            raise ReconciliationGateError("domain closure coverage input không khớp")
        coverage, _ = _load_action_coverage(coverage_path, run["snapshot_cutoff"])
        scope_actions_path = (
            domain_scope_versions_path.parent / "domain_normative_legislative_actions.jsonl"
        )
        if (
            _sha256(scope_actions_path)
            != upstream_checksums["domain_scope_normative_actions.jsonl"]
        ):
            raise ReconciliationGateError("domain closure creating Action checksum không khớp")
        closure_actions = [
            json.loads(line) for line in scope_actions_path.open(encoding="utf-8")
        ] + actions
        documents = {}
        for line in identity_documents_path.open(encoding="utf-8"):
            row = json.loads(line)
            if row.get("is_canonical") or row["document_id"] not in documents:
                documents[row["document_id"]] = row
        versions_by_id = {row["version_id"]: row for row in domain_versions}
        scoped = any(row.get("closure_scope_proof") for row in domain_intervals)
        coverage_targets = []
        coverage_provisions = {}
        if scoped:
            if (
                provision_targets_path is None
                or not provision_targets_path.is_file()
                or _sha256(provision_targets_path)
                != upstream_checksums["action_provision_targets.jsonl"]
                or provision_identities_path is None
                or not provision_identities_path.is_file()
                or _sha256(provision_identities_path)
                != upstream_checksums["reconstruction_provision_identities.jsonl"]
            ):
                raise ReconciliationGateError("scoped coverage input checksum không khớp")
            coverage_targets = [
                json.loads(line) for line in provision_targets_path.open(encoding="utf-8")
            ]
            coverage_provisions = {
                row["provision_id"]: row
                for row in (
                    json.loads(line) for line in provision_identities_path.open(encoding="utf-8")
                )
            }
        for interval in domain_intervals:
            if interval.get("closure_basis") != "OFFICIAL_ACTION_COVERAGE_THROUGH_SNAPSHOT":
                continue
            creating = [
                row
                for row in closure_actions
                if row.get("creates_version_id") == interval["version_id"]
            ]
            if len(creating) != 1:
                raise ReconciliationGateError("domain closure chưa có một creating Action")
            document = documents.get(creating[0]["target_entity_id"])
            certificate = coverage.get(creating[0]["target_entity_id"])
            if interval.get("closure_scope_proof"):
                from labor_law_rag.temporal.action_coverage import scoped_action_coverage

                certificate = scoped_action_coverage(
                    certificate,
                    coverage_provisions.get(
                        versions_by_id[interval["version_id"]]["provision_id"], {}
                    ),
                    coverage_targets,
                    upstream_checksums["action_provision_targets.jsonl"],
                )
            expected = _partial_document_open_ended(
                document,
                versions_by_id[interval["version_id"]],
                interval | {"end_bound_state": "UNKNOWN"},
                certificate,
                run["snapshot_cutoff"],
                creating_action=creating[0],
            )
            keys = (
                "end_bound_state",
                "verification_status",
                "closure_basis",
                "closure_verified_through",
                "closure_certificate_id",
                "closure_action_ids",
                "end_bound_artifact_id",
                "end_bound_assertion_id",
                "closure_scope_proof",
            )
            if expected is None or any(interval.get(key) != expected.get(key) for key in keys):
                raise ReconciliationGateError(
                    "domain closure certificate không khớp source/Action/version"
                )
    raw_intervals = [
        item
        for item in domain_intervals
        if item.get("end_bound_source") == "REVIEWED_OFFICIAL_DOCUMENT_CESSATION"
    ]
    if raw_intervals:
        from labor_law_rag.temporal.domain_boundary import _raw_document_cessation
        from labor_law_rag.temporal.relation_intervals import _manifest_records

        if (
            source_manifest_path is None
            or catalog_path is None
            or identity_documents_path is None
            or temporal_decisions_path is None
            or domain_scope_versions_path is None
        ):
            raise ReconciliationGateError("document cessation thiếu input nguồn để kiểm lại")
        catalog, digest = load_catalog(catalog_path)
        scope_actions_path = (
            domain_scope_versions_path.parent / "domain_normative_legislative_actions.jsonl"
        )
        if (
            digest != catalog_sha256
            or _sha256(source_manifest_path)
            != upstream_checksums.get("temporal_source_manifest.json")
            or _sha256(identity_documents_path)
            != upstream_checksums.get("identity_documents.jsonl")
            or _sha256(temporal_decisions_path)
            != upstream_checksums.get("temporal_end_bound_decisions.json")
            or _sha256(scope_actions_path)
            != upstream_checksums.get("domain_scope_normative_actions.jsonl")
        ):
            raise ReconciliationGateError("document cessation upstream checksum không khớp")
        records = {
            row["artifact_id"]: row
            for row in _manifest_records(source_manifest_path, catalog, catalog_sha256).values()
        }
        documents = {}
        for line in identity_documents_path.open(encoding="utf-8"):
            row = json.loads(line)
            if row.get("is_canonical") or row["document_id"] not in documents:
                documents[row["document_id"]] = row
        source_actions = [json.loads(line) for line in scope_actions_path.open(encoding="utf-8")]
        decisions = {
            row["version_id"]: row
            for row in json.loads(temporal_decisions_path.read_text(encoding="utf-8"))["decisions"]
        }
        version_lookup = {row["version_id"]: row for row in domain_versions}
        for interval in raw_intervals:
            decision = decisions.get(interval["version_id"])
            if not isinstance(decision, dict) or decision != interval.get(
                "end_bound_source_review"
            ):
                raise ReconciliationGateError("document cessation review không khớp input")
            try:
                verified_bound = _raw_document_cessation(
                    decision,
                    interval,
                    version_lookup[interval["version_id"]],
                    source_actions + actions,
                    documents,
                    records,
                )
            except (ValueError, KeyError, OSError) as error:
                raise ReconciliationGateError(str(error)) from error
            if any(interval.get(key) != value for key, value in verified_bound.items()):
                raise ReconciliationGateError("document cessation interval không khớp nguồn")

    scoped_ends = [
        row
        for row in domain_intervals
        if row.get("end_bound_source") == "REVIEWED_OFFICIAL_PROVISION_END_ACTION"
    ]
    if scoped_ends:
        from labor_law_rag.temporal.domain_boundary import _reviewed_end_bound

        source_actions_path = (
            provision_identities_path.parent / "legislative_actions.jsonl"
            if provision_identities_path is not None
            else None
        )
        if (
            source_actions_path is None
            or not source_actions_path.is_file()
            or _sha256(source_actions_path)
            != upstream_checksums.get("reconstruction_source_actions.jsonl")
            or provision_targets_path is None
            or not provision_targets_path.is_file()
            or _sha256(provision_targets_path)
            != upstream_checksums.get("action_provision_targets.jsonl")
            or identity_documents_path is None
            or not identity_documents_path.is_file()
            or _sha256(identity_documents_path)
            != upstream_checksums.get("identity_documents.jsonl")
            or structure_candidates_path is None
            or not structure_candidates_path.is_file()
            or _sha256(structure_candidates_path)
            != upstream_checksums.get("structure_candidates.jsonl")
            or source_assertions_path is None
            or not source_assertions_path.is_file()
            or _sha256(source_assertions_path)
            != upstream_checksums.get("vbpl_source_assertions.jsonl")
            or temporal_decisions_path is None
            or not temporal_decisions_path.is_file()
            or _sha256(temporal_decisions_path)
            != upstream_checksums.get("temporal_end_bound_decisions.json")
            or domain_scope_versions_path is None
        ):
            raise ReconciliationGateError("scoped provision end input không khớp")
        source_actions = [json.loads(line) for line in source_actions_path.open(encoding="utf-8")]
        scope_actions_path = (
            domain_scope_versions_path.parent / "domain_normative_legislative_actions.jsonl"
        )
        if (
            _sha256(scope_actions_path)
            != upstream_checksums["domain_scope_normative_actions.jsonl"]
        ):
            raise ReconciliationGateError("scoped provision creator checksum không khớp")
        source_actions += [
            json.loads(line) for line in scope_actions_path.open(encoding="utf-8")
        ] + actions
        targets = [json.loads(line) for line in provision_targets_path.open(encoding="utf-8")]
        decisions = {
            row["version_id"]: row
            for row in json.loads(temporal_decisions_path.read_text())["decisions"]
        }
        nodes = {
            row["node_candidate_id"]: row
            for row in (
                json.loads(line) for line in structure_candidates_path.open(encoding="utf-8")
            )
        }
        assertions = {
            row["assertion_id"]: row
            for row in (json.loads(line) for line in source_assertions_path.open(encoding="utf-8"))
        }
        documents = {}
        for line in identity_documents_path.open(encoding="utf-8"):
            row = json.loads(line)
            if row.get("is_canonical") or row["document_id"] not in documents:
                documents[row["document_id"]] = row
        scoped_version_lookup = {row["version_id"]: row for row in domain_versions}
        for interval in scoped_ends:
            decision = decisions.get(interval["version_id"])
            if not isinstance(decision, dict) or decision != interval.get(
                "end_bound_source_review"
            ):
                raise ReconciliationGateError("scoped provision review không khớp input")
            try:
                expected = _reviewed_end_bound(
                    decision,
                    interval,
                    scoped_version_lookup[interval["version_id"]],
                    source_actions,
                    documents,
                    nodes,
                    assertions,
                    targets,
                )
            except (KeyError, ValueError) as error:
                raise ReconciliationGateError(str(error)) from error
            if any(interval.get(key) != value for key, value in expected.items()):
                raise ReconciliationGateError("scoped provision end proof không khớp")

    def unique_ids(items: list[dict], key: str, label: str) -> set[str]:
        result: set[str] = set()
        for item in items:
            value = item.get(key)
            if not isinstance(value, str) or value in result:
                raise ReconciliationGateError(
                    f"domain boundary {label} IDs are missing or duplicated"
                )
            result.add(value)
        return result

    transition_ids = unique_ids(transitions, "action_id", "transition")
    action_ids = unique_ids(actions, "action_id", "action")
    version_ids = unique_ids(versions, "version_id", "version")
    interval_ids = unique_ids(intervals, "version_id", "interval")
    queue_ids = unique_ids(queue, "version_id", "temporal review")
    domain_version_ids = unique_ids(domain_versions, "version_id", "unified version")
    domain_interval_ids = unique_ids(domain_intervals, "version_id", "unified interval")
    domain_queue_ids = unique_ids(domain_queue, "version_id", "unified temporal review")
    unique_ids(rows["boundary_domain_documents.jsonl"], "document_id", "document")
    unique_ids(rows["boundary_provision_domain_decisions.jsonl"], "provision_id", "provision")
    if transition_ids != action_ids or version_ids != interval_ids:
        raise ReconciliationGateError("domain boundary references are not closed")

    if (domain_scope_versions_path is None) != (domain_scope_intervals_path is None):
        raise ReconciliationGateError("domain scope temporal inputs must be supplied together")
    scope_version_ids: set[str] = set()
    scope_interval_ids: set[str] = set()
    if domain_scope_versions_path is not None and domain_scope_intervals_path is not None:
        with domain_scope_versions_path.open(encoding="utf-8") as file:
            scope_version_rows = [json.loads(line) for line in file]
        with domain_scope_intervals_path.open(encoding="utf-8") as file:
            scope_interval_rows = [json.loads(line) for line in file]
        scope_version_ids = unique_ids(scope_version_rows, "version_id", "scope version")
        scope_interval_ids = unique_ids(scope_interval_rows, "version_id", "scope interval")
        if scope_version_ids != scope_interval_ids:
            raise ReconciliationGateError("domain scope temporal references are not closed")
    expected_domain_ids = version_ids | scope_version_ids
    if (
        version_ids & scope_version_ids
        or domain_version_ids != expected_domain_ids
        or domain_interval_ids != expected_domain_ids
    ):
        raise ReconciliationGateError("unified domain temporal IDs are not an exact union")

    for item in transitions:
        if (
            item.get("domain_decision") != "IN_SCOPE_VERIFIED_RELATION_PATH"
            or item.get("labor_domain_eligible") is not True
            or item.get("normative_transition_eligible") is not True
            or not isinstance(item.get("verified_relation_id"), str)
        ):
            raise ReconciliationGateError("invalid domain boundary transition")
    for item in actions:
        if (
            item.get("domain_decision") != "IN_SCOPE_VERIFIED_RELATION_PATH"
            or item.get("labor_domain_eligible") is not True
            or item.get("normative_graph_eligible") is not True
            or not isinstance(item.get("verified_relation_id"), str)
        ):
            raise ReconciliationGateError("invalid domain boundary action")
    if {(item["action_id"], item["verified_relation_id"]) for item in transitions} != {
        (item["action_id"], item["verified_relation_id"]) for item in actions
    }:
        raise ReconciliationGateError("domain boundary transition relation IDs disagree")

    for name in ("boundary_domain_documents.jsonl", "boundary_provision_domain_decisions.jsonl"):
        for item in rows[name]:
            if (
                item.get("domain_decision") != "IN_SCOPE_VERIFIED_RELATION_PATH"
                or item.get("labor_domain_eligible") is not True
                or (
                    name == "boundary_domain_documents.jsonl"
                    and item.get("whole_document_normative_eligible") is not False
                )
            ):
                raise ReconciliationGateError("invalid domain boundary entity")

    version_by_id = {item["version_id"]: item for item in versions}
    unknown_ids = set()
    official_intervals = []
    reviewed_intervals = []
    for interval in intervals:
        version = version_by_id[interval["version_id"]]
        status = interval.get("boundary_temporal_status")
        query_eligible = interval.get("normative_temporal_query_eligible")
        common_valid = (
            interval.get("domain_decision") == "IN_SCOPE_VERIFIED_RELATION_PATH"
            and interval.get("labor_domain_eligible") is True
            and interval.get("normative_transition_eligible") is True
            and version.get("boundary_temporal_status") == status
            and version.get("normative_temporal_query_eligible") is query_eligible
            and version.get("domain_action_ids") == interval.get("domain_action_ids")
            and isinstance(interval.get("domain_action_ids"), list)
            and bool(interval["domain_action_ids"])
            and set(interval["domain_action_ids"]) <= action_ids
            and isinstance(interval.get("valid_from"), str)
            and interval.get("start_bound_state") == "KNOWN"
        )
        bounded = (
            status == "VERIFIED_BOUNDED"
            and query_eligible is True
            and isinstance(interval.get("valid_to"), str)
            and interval.get("end_bound_state") == "KNOWN"
            and interval["valid_from"] < interval["valid_to"]
            and interval.get("verification_status")
            in {
                "VERIFIED_BOUNDED",
                "VERIFIED_BOUNDED_OFFICIAL_DOCUMENT_EXPIRY",
                "VERIFIED_BOUNDED_REVIEWED_SOURCE_REPLACEMENT",
            }
        )
        unknown = (
            status == "UNKNOWN_END_BOUND"
            and query_eligible is False
            and interval.get("valid_to") is None
            and interval.get("end_bound_state") == "UNKNOWN"
            and interval.get("verification_status") == "VERIFIED_START_END_UNKNOWN"
        )
        open_ended = (
            status == "OPEN_ENDED_VERIFIED"
            and query_eligible is True
            and interval.get("valid_to") is None
            and interval.get("end_bound_state") == "OPEN_ENDED_VERIFIED"
            and interval.get("verification_status") == "OPEN_ENDED_VERIFIED"
        )
        if not common_valid or not (bounded or open_ended or unknown):
            raise ReconciliationGateError("invalid domain boundary temporal state")
        if interval.get("verification_status") == "VERIFIED_BOUNDED_OFFICIAL_DOCUMENT_EXPIRY" and (
            interval.get("end_bound_source") != "VBPL_OFFICIAL_EFFECTIVE_TO_ASSERTION"
            or not isinstance(interval.get("end_bound_assertion_id"), str)
            or not isinstance(interval.get("end_bound_artifact_id"), str)
            or not isinstance(interval.get("end_bound_artifact_locator"), str)
            or not isinstance(interval.get("end_bound_status_assertion_id"), str)
            or not isinstance(interval.get("end_bound_status_artifact_locator"), str)
        ):
            raise ReconciliationGateError("official document expiry evidence is incomplete")
        if interval.get("verification_status") == "VERIFIED_BOUNDED_OFFICIAL_DOCUMENT_EXPIRY":
            official_intervals.append(interval)
        if interval.get("verification_status") == "OPEN_ENDED_VERIFIED":
            required = (
                "end_bound_assertion_id",
                "end_bound_artifact_id",
                "end_bound_artifact_locator",
                "closure_basis",
                "closure_verified_through",
                "closure_certificate_id",
            )
            basis = interval.get("closure_basis")
            action_coverage = basis == "OFFICIAL_ACTION_COVERAGE_THROUGH_SNAPSHOT"
            if (
                interval.get("end_bound_source") != "VBPL_OFFICIAL_EFFECTIVITY_STATUS_ASSERTION"
                or any(not isinstance(interval.get(key), str) for key in required)
                or basis
                not in {
                    "OFFICIAL_EFFECTIVITY_STATUS_WITHOUT_EFFECTIVE_TO",
                    "OFFICIAL_ACTION_COVERAGE_THROUGH_SNAPSHOT",
                }
                or interval.get("closure_verified_through") != run.get("snapshot_cutoff")
                or (
                    action_coverage
                    and (
                        not isinstance(interval.get("closure_action_ids"), list)
                        or not all(
                            isinstance(action_id, str)
                            for action_id in interval["closure_action_ids"]
                        )
                    )
                )
            ):
                raise ReconciliationGateError("open-ended temporal evidence is incomplete")
        if interval.get(
            "verification_status"
        ) == "VERIFIED_BOUNDED_REVIEWED_SOURCE_REPLACEMENT" and interval.get(
            "end_bound_source"
        ) not in {"REVIEWED_OFFICIAL_DOCUMENT_CESSATION", "REVIEWED_OFFICIAL_PROVISION_END_ACTION"}:
            required = (
                "end_bound_decision_id",
                "end_bound_relation_type",
                "end_bound_target_content_hash",
                "end_bound_source_document_id",
                "end_bound_source_node_candidate_id",
                "end_bound_artifact_id",
                "end_bound_artifact_locator",
                "end_bound_source_content_sha256",
                "end_bound_source_direct_content_sha256",
                "end_bound_assertion_id",
                "end_bound_assertion_artifact_locator",
            )
            if (
                interval.get("end_bound_source") != "REVIEWED_OFFICIAL_REPLACEMENT_CLAUSE"
                or interval.get("end_bound_relation_type")
                not in {"REPLACES_DOCUMENT", "CEASES_EFFECT_FOR_PROVISION_SCOPE"}
                or any(not isinstance(interval.get(key), str) for key in required)
                or interval.get("end_bound_target_content_hash") != version.get("content_hash")
                or (
                    interval.get("end_bound_relation_type") == "CEASES_EFFECT_FOR_PROVISION_SCOPE"
                    and (
                        not isinstance(interval.get("end_bound_source_scope_text"), str)
                        or not isinstance(interval.get("end_bound_target_scope_text"), str)
                        or interval["end_bound_target_scope_text"]
                        not in (version.get("text_normalized") or "")
                    )
                )
            ):
                raise ReconciliationGateError("reviewed source replacement evidence is incomplete")
            reviewed_intervals.append(interval)
        if unknown:
            unknown_ids.add(interval["version_id"])

    allowed_review_reasons = {
        "UNKNOWN_END_BOUND",
        "PARTIAL_EXPIRY_LATER_ACTION_MAPPING_UNRESOLVED",
        "PARTIAL_EXPIRY_LATER_ACTION_TRANSITION_UNRESOLVED",
        "PARTIAL_EXPIRY_NO_MAPPED_LATER_PROVISION_ACTION",
        "CURRENT_NO_LATER_END_ASSERTION",
        "CURRENT_EFFECTIVE_TO_INCONSISTENT",
        "FULL_EXPIRY_DATE_MISSING",
        "DOCUMENT_EFFECTIVITY_STATUS_ASSERTION_UNRESOLVED",
        "DOCUMENT_EFFECTIVITY_STATUS_UNRESOLVED",
        "DOCUMENT_EXPIRY_DATE_NOT_AFTER_VERSION_START",
    }
    if queue_ids != unknown_ids or any(
        item.get("review_reason") not in allowed_review_reasons
        or item.get("review_status") not in {"UNREVIEWED", "REVIEWED_UNRESOLVED"}
        or item.get("end_bound_state") != "UNKNOWN"
        or item.get("valid_to") is not None
        or item.get("normative_temporal_query_eligible") is not False
        for item in queue
    ):
        raise ReconciliationGateError("domain boundary temporal queue is not closed")

    domain_version_by_id = {item["version_id"]: item for item in domain_versions}
    domain_unknown_ids = {
        item["version_id"]
        for item in domain_intervals
        if item.get("domain_temporal_status") == "UNKNOWN_END_BOUND"
    }
    if domain_queue_ids != domain_unknown_ids or any(
        item.get("domain_origin")
        != ("DOMAIN_BOUNDARY" if item["version_id"] in version_ids else "DOMAIN_SCOPE")
        or item.get("review_status") not in {"UNREVIEWED", "REVIEWED_UNRESOLVED"}
        or item.get("normative_temporal_query_eligible") is not False
        for item in domain_queue
    ):
        raise ReconciliationGateError("unified domain temporal queue is not closed")
    for interval in domain_intervals:
        version = domain_version_by_id[interval["version_id"]]
        expected_origin = (
            "DOMAIN_BOUNDARY" if interval["version_id"] in version_ids else "DOMAIN_SCOPE"
        )
        status = interval.get("domain_temporal_status")
        eligible = interval.get("normative_temporal_query_eligible")
        bounded = (
            status == "VERIFIED_BOUNDED"
            and eligible is True
            and interval.get("start_bound_state") == "KNOWN"
            and interval.get("end_bound_state") == "KNOWN"
            and isinstance(interval.get("valid_from"), str)
            and isinstance(interval.get("valid_to"), str)
            and interval["valid_from"] < interval["valid_to"]
        )
        unknown = (
            status == "UNKNOWN_END_BOUND"
            and eligible is False
            and interval.get("start_bound_state") == "KNOWN"
            and interval.get("end_bound_state") == "UNKNOWN"
            and isinstance(interval.get("valid_from"), str)
            and interval.get("valid_to") is None
        )
        open_ended = (
            status == "OPEN_ENDED_VERIFIED"
            and eligible is True
            and interval.get("start_bound_state") == "KNOWN"
            and interval.get("end_bound_state") == "OPEN_ENDED_VERIFIED"
            and interval.get("valid_to") is None
            and interval.get("verification_status") == "OPEN_ENDED_VERIFIED"
        )
        if (
            interval.get("domain_origin") != expected_origin
            or version.get("domain_origin") != expected_origin
            or version.get("domain_temporal_status") != status
            or version.get("normative_temporal_query_eligible") is not eligible
            or not (bounded or open_ended or unknown)
        ):
            raise ReconciliationGateError("invalid unified domain temporal state")
    candidate_review_reasons = {
        "PARTIAL_EXPIRY_LATER_ACTION_MAPPING_UNRESOLVED",
        "PARTIAL_EXPIRY_LATER_ACTION_TRANSITION_UNRESOLVED",
    }
    for item in queue:
        unresolved_review = item.get("unresolved_review")
        if item["review_status"] == "REVIEWED_UNRESOLVED":
            if (
                not isinstance(unresolved_review, dict)
                or unresolved_review.get("decision_status") != "REVIEWED_NO_DIRECT_END_BOUND_FOUND"
                or unresolved_review.get("version_id") != item["version_id"]
                or unresolved_review.get("target_document_id") != item["target_document_id"]
                or unresolved_review.get("target_version_content_hash")
                != item.get("version_content_hash")
                or unresolved_review.get("review_reason") != item["review_reason"]
            ):
                raise ReconciliationGateError("reviewed unknown end-bound evidence is invalid")
        elif unresolved_review is not None:
            raise ReconciliationGateError("unreviewed end-bound contains a review decision")
        candidate_action_ids = item.get("candidate_action_ids")
        candidate_statuses = item.get("candidate_resolution_statuses")
        candidate_actions = item.get("candidate_actions")
        document_later_actions = item.get("document_later_actions")
        if (
            not isinstance(document_later_actions, list)
            or any(not isinstance(candidate, dict) for candidate in document_later_actions)
            or any(
                any(
                    not isinstance(candidate.get(key), str) or not candidate[key]
                    for key in (
                        "candidate_action_id",
                        "action_type",
                        "resolution_status",
                        "asserting_document_id",
                        "asserting_document_number",
                        "asserting_document_effective_from",
                        "official_source_url",
                        "artifact_id",
                        "artifact_locator",
                    )
                )
                or not isinstance(candidate.get("maps_current_provision"), bool)
                or not isinstance(candidate.get("target_references_raw"), list)
                or not isinstance(candidate.get("parsed_references"), list)
                for candidate in document_later_actions
            )
            or document_later_actions
            != sorted(
                document_later_actions,
                key=lambda candidate: (
                    candidate["asserting_document_effective_from"],
                    candidate["candidate_action_id"],
                ),
            )
        ):
            raise ReconciliationGateError("domain boundary later-action packet is invalid")
        mapped_later_action_ids = [
            candidate["candidate_action_id"]
            for candidate in document_later_actions
            if candidate["maps_current_provision"]
        ]
        if (
            not isinstance(candidate_action_ids, list)
            or not isinstance(candidate_statuses, list)
            or not isinstance(candidate_actions, list)
            or any(not isinstance(value, str) for value in candidate_action_ids)
            or any(not isinstance(value, str) for value in candidate_statuses)
            or candidate_action_ids != sorted(set(candidate_action_ids))
            or candidate_statuses != sorted(set(candidate_statuses))
            or any(not isinstance(candidate, dict) for candidate in candidate_actions)
            or [candidate.get("candidate_action_id") for candidate in candidate_actions]
            != candidate_action_ids
            or sorted({candidate.get("resolution_status") for candidate in candidate_actions})
            != candidate_statuses
            or any(
                any(
                    not isinstance(candidate.get(key), str) or not candidate[key]
                    for key in (
                        "candidate_action_id",
                        "resolution_status",
                        "asserting_document_id",
                        "asserting_document_number",
                        "asserting_document_effective_from",
                        "official_source_url",
                        "artifact_id",
                        "artifact_locator",
                    )
                )
                or not isinstance(candidate.get("target_references_raw"), list)
                for candidate in candidate_actions
            )
            or any(
                not isinstance(item.get(key), str) or not item[key]
                for key in (
                    "target_document_id",
                    "target_document_number",
                    "target_document_title",
                    "target_document_issue_date",
                    "target_document_effectivity_status",
                    "official_source_url",
                    "source_node_candidate_id",
                    "source_artifact_id",
                    "source_artifact_locator",
                    "source_content_sha256",
                    "version_content_hash",
                )
            )
            or not isinstance(item.get("provision_path"), list)
            or not item["provision_path"]
            or any(not isinstance(part, str) or not part for part in item["provision_path"])
            or item["version_content_hash"] != version_by_id[item["version_id"]].get("content_hash")
            or (
                item["review_reason"] in candidate_review_reasons
                and (not candidate_action_ids or not candidate_statuses)
            )
            or (
                item["review_reason"].startswith("PARTIAL_EXPIRY_")
                and sorted(mapped_later_action_ids) != candidate_action_ids
            )
            or (
                item["review_reason"] not in candidate_review_reasons
                and (candidate_action_ids or candidate_statuses)
            )
        ):
            raise ReconciliationGateError("domain boundary review candidates are invalid")

    if queue:
        if structure_candidates_path is None:
            raise ReconciliationGateError("boundary review source nodes were not supplied")
        wanted_node_ids = {item["source_node_candidate_id"] for item in queue}
        nodes = {}
        with structure_candidates_path.open(encoding="utf-8") as file:
            for line in file:
                node = json.loads(line)
                node_id = node.get("node_candidate_id")
                if node_id in wanted_node_ids:
                    if node_id in nodes:
                        raise ReconciliationGateError(
                            "boundary review source node ID is duplicated"
                        )
                    nodes[node_id] = node
        if set(nodes) != wanted_node_ids:
            raise ReconciliationGateError("boundary review source node is missing")
        for item in queue:
            node = nodes[item["source_node_candidate_id"]]
            if (
                node.get("document_id") != item["target_document_id"]
                or node.get("artifact_id") != item["source_artifact_id"]
                or node.get("source_locator") != item["source_artifact_locator"]
                or node.get("source_content_sha256") != item["source_content_sha256"]
            ):
                raise ReconciliationGateError("boundary review packet disagrees with source node")

    if official_intervals or reviewed_intervals:
        if source_assertions_path is None:
            raise ReconciliationGateError("official end-bound assertions were not supplied")
        wanted_assertion_ids = {
            interval[key]
            for interval in official_intervals
            for key in ("end_bound_assertion_id", "end_bound_status_assertion_id")
        } | {interval["end_bound_assertion_id"] for interval in reviewed_intervals}
        assertions = {}
        with source_assertions_path.open(encoding="utf-8") as file:
            for line in file:
                assertion = json.loads(line)
                assertion_id = assertion.get("assertion_id")
                if assertion_id in wanted_assertion_ids:
                    if assertion_id in assertions:
                        raise ReconciliationGateError("official expiry assertion ID is duplicated")
                    assertions[assertion_id] = assertion
        if set(assertions) != wanted_assertion_ids:
            raise ReconciliationGateError("official expiry assertion is missing")
        for interval in official_intervals:
            date_assertion = assertions[interval["end_bound_assertion_id"]]
            status_assertion = assertions[interval["end_bound_status_assertion_id"]]
            if (
                date_assertion.get("field") != "effective_to"
                or date_assertion.get("normalized_value") != interval.get("valid_to")
                or date_assertion.get("artifact_id") != interval.get("end_bound_artifact_id")
                or date_assertion.get("artifact_locator")
                != interval.get("end_bound_artifact_locator")
                or status_assertion.get("field") != "effectivity_status"
                or status_assertion.get("normalized_value") != "Hết hiệu lực toàn bộ"
                or status_assertion.get("artifact_id") != date_assertion.get("artifact_id")
                or status_assertion.get("artifact_locator")
                != interval.get("end_bound_status_artifact_locator")
                or status_assertion.get("subject_id") != date_assertion.get("subject_id")
            ):
                raise ReconciliationGateError("official expiry assertion disagrees with interval")

        if reviewed_intervals:
            if structure_candidates_path is None:
                raise ReconciliationGateError("reviewed end-bound source nodes were not supplied")
            wanted_node_ids = {
                interval["end_bound_source_node_candidate_id"] for interval in reviewed_intervals
            }
            nodes = {}
            with structure_candidates_path.open(encoding="utf-8") as file:
                for line in file:
                    node = json.loads(line)
                    node_id = node.get("node_candidate_id")
                    if node_id in wanted_node_ids:
                        if node_id in nodes:
                            raise ReconciliationGateError(
                                "reviewed end-bound node ID is duplicated"
                            )
                        nodes[node_id] = node
            if set(nodes) != wanted_node_ids:
                raise ReconciliationGateError("reviewed end-bound source node is missing")
            for interval in reviewed_intervals:
                assertion = assertions[interval["end_bound_assertion_id"]]
                node = nodes[interval["end_bound_source_node_candidate_id"]]
                if (
                    assertion.get("field") != "effective_from"
                    or assertion.get("normalized_value") != interval.get("valid_to")
                    or assertion.get("artifact_id") != interval.get("end_bound_artifact_id")
                    or assertion.get("artifact_locator")
                    != interval.get("end_bound_assertion_artifact_locator")
                    or node.get("document_id") != interval.get("end_bound_source_document_id")
                    or node.get("artifact_id") != interval.get("end_bound_artifact_id")
                    or node.get("source_locator") != interval.get("end_bound_artifact_locator")
                    or node.get("source_content_sha256")
                    != interval.get("end_bound_source_content_sha256")
                    or node.get("direct_content_sha256")
                    != interval.get("end_bound_source_direct_content_sha256")
                    or (
                        interval.get("end_bound_relation_type")
                        == "CEASES_EFFECT_FOR_PROVISION_SCOPE"
                        and interval["end_bound_source_scope_text"]
                        not in (node.get("direct_content") or "")
                    )
                ):
                    raise ReconciliationGateError(
                        "reviewed end-bound evidence disagrees with source"
                    )

    counts = run.get("counts", {})
    expected_counts = {
        "boundary_transition_domain_decisions": len(transitions),
        "boundary_domain_documents": len(rows["boundary_domain_documents.jsonl"]),
        "boundary_provision_domain_decisions": len(
            rows["boundary_provision_domain_decisions.jsonl"]
        ),
        "boundary_normative_legislative_actions": len(actions),
        "boundary_normative_provision_versions": len(versions),
        "boundary_normative_effectivity_intervals": len(intervals),
        "boundary_temporal_review_queue": len(queue),
        "boundary_temporal_review_documents": len({item["target_document_id"] for item in queue}),
        "boundary_temporal_reviewed_unknown": sum(
            item["review_status"] == "REVIEWED_UNRESOLVED" for item in queue
        ),
        "boundary_temporal_unreviewed": sum(
            item["review_status"] == "UNREVIEWED" for item in queue
        ),
        "boundary_temporal:VERIFIED_BOUNDED": sum(
            item.get("boundary_temporal_status") == "VERIFIED_BOUNDED" for item in intervals
        ),
        "boundary_temporal:OPEN_ENDED_VERIFIED": sum(
            item.get("boundary_temporal_status") == "OPEN_ENDED_VERIFIED" for item in intervals
        ),
        "boundary_temporal:UNKNOWN_END_BOUND": len(unknown_ids),
        "boundary_temporal_official_document_expiry": sum(
            interval.get("verification_status") == "VERIFIED_BOUNDED_OFFICIAL_DOCUMENT_EXPIRY"
            for interval in intervals
        ),
        "boundary_temporal_reviewed_source_replacement": len(reviewed_intervals)
        + sum(
            item.get("end_bound_source") == "REVIEWED_OFFICIAL_DOCUMENT_CESSATION"
            for item in intervals
        ),
        "domain_temporal_provision_versions": len(domain_versions),
        "domain_temporal_effectivity_intervals": len(domain_intervals),
        "domain_temporal_review_queue": len(domain_queue),
        "domain_temporal_review_documents": len(
            {item["target_document_id"] for item in domain_queue}
        ),
        "domain_temporal_query_eligible": len(domain_intervals) - len(domain_unknown_ids),
        "domain_temporal_reviewed_unknown": sum(
            item["review_status"] == "REVIEWED_UNRESOLVED" for item in domain_queue
        ),
        "domain_temporal_unreviewed": sum(
            item["review_status"] == "UNREVIEWED" for item in domain_queue
        ),
        "domain_temporal:VERIFIED_BOUNDED": sum(
            item.get("domain_temporal_status") == "VERIFIED_BOUNDED" for item in domain_intervals
        ),
        "domain_temporal:OPEN_ENDED_VERIFIED": sum(
            item.get("domain_temporal_status") == "OPEN_ENDED_VERIFIED" for item in domain_intervals
        ),
        "domain_temporal:UNKNOWN_END_BOUND": len(domain_unknown_ids),
    }
    if any(counts.get(key, 0) != value for key, value in expected_counts.items()):
        raise ReconciliationGateError("domain boundary counts are invalid")
    actual_review_counts = Counter(item["review_reason"] for item in queue)
    run_review_counts = {
        key.removeprefix("boundary_temporal_review:"): value
        for key, value in counts.items()
        if key.startswith("boundary_temporal_review:")
    }
    if dict(actual_review_counts) != run_review_counts:
        raise ReconciliationGateError("domain boundary review reason counts are invalid")
    actual_review_status_counts = Counter(item["review_status"] for item in queue)
    run_review_status_counts = {
        key.removeprefix("boundary_temporal_review_status:"): value
        for key, value in counts.items()
        if key.startswith("boundary_temporal_review_status:")
    }
    if dict(actual_review_status_counts) != run_review_status_counts:
        raise ReconciliationGateError("domain boundary review status counts are invalid")
    actual_domain_review_counts = Counter(item["review_reason"] for item in domain_queue)
    run_domain_review_counts = {
        key.removeprefix("domain_temporal_review:"): value
        for key, value in counts.items()
        if key.startswith("domain_temporal_review:")
    }
    if dict(actual_domain_review_counts) != run_domain_review_counts:
        raise ReconciliationGateError("unified domain temporal review reason counts are invalid")
    actual_domain_review_status_counts = Counter(item["review_status"] for item in domain_queue)
    run_domain_review_status_counts = {
        key.removeprefix("domain_temporal_review_status:"): value
        for key, value in counts.items()
        if key.startswith("domain_temporal_review_status:")
    }
    if dict(actual_domain_review_status_counts) != run_domain_review_status_counts:
        raise ReconciliationGateError("unified domain temporal review status counts are invalid")
    if any(
        not isinstance(counts.get(key), int) or counts[key] < 0
        for key in (
            "boundary_existing_documents_reused",
            "boundary_existing_provisions_reused",
        )
    ):
        raise ReconciliationGateError("domain boundary reuse counts are invalid")
    expected_status = (
        "PARTIAL_TEMPORAL_CLOSURE"
        if unknown_ids or domain_unknown_ids
        else "TEMPORAL_CLOSURE_VERIFIED"
    )
    if run.get("normative_overlay_status") != expected_status:
        raise ReconciliationGateError("domain boundary temporal closure status is invalid")
    return run, checksums


def _verified_relation_intervals(
    directory: Path,
    catalog_sha256: str,
    upstream_checksums: dict[str, str],
    source_relations_path: Path,
    domain_scope_provisions_path: Path | None = None,
    domain_boundary_provisions_path: Path | None = None,
) -> tuple[dict, dict[str, str]]:
    run = _run(directory, "relation intervals")
    if (
        run.get("status") != "SUCCEEDED"
        or run.get("catalog_sha256") != catalog_sha256
        or run.get("inputs") != upstream_checksums
    ):
        raise ReconciliationGateError("relation intervals do not match current inputs")

    checksums = {}
    rows = {}
    for name in _RELATION_INTERVAL_OUTPUTS:
        path = directory / name
        expected = run.get("output_sha256", {}).get(name)
        if not isinstance(expected, str) or not path.is_file() or _sha256(path) != expected:
            raise ReconciliationGateError(f"relation interval output is not verified: {path}")
        checksums[name] = expected
        with path.open(encoding="utf-8") as file:
            rows[name] = [json.loads(line) for line in file]

    def relation_ids(items: list[dict], label: str) -> set[str]:
        result: set[str] = set()
        for item in items:
            value = item.get("relation_id")
            if not isinstance(value, str) or value in result:
                raise ReconciliationGateError(f"{label} relation IDs are missing or duplicated")
            result.add(value)
        return result

    with source_relations_path.open(encoding="utf-8") as file:
        source_rows = [json.loads(line) for line in file]
    source_ids = relation_ids(source_rows, "source")
    source_by_id = {row["relation_id"]: row for row in source_rows}
    source_domains = {}
    for key, path in (
        ("domain_scope_provisions", domain_scope_provisions_path),
        ("domain_boundary_provisions", domain_boundary_provisions_path),
    ):
        if key not in upstream_checksums:
            continue
        if path is None or not path.is_file() or _sha256(path) != upstream_checksums[key]:
            raise ReconciliationGateError("relation source domain checksum không khớp")
        for line in path.open(encoding="utf-8"):
            row = json.loads(line)
            source_domains[row["provision_id"]] = row
    decisions = rows["relation_interval_decisions.jsonl"]
    normative = rows["normative_domain_relations.jsonl"]
    queue = rows["relation_temporal_review_queue.jsonl"]
    decision_ids = relation_ids(decisions, "decision")
    normative_ids = relation_ids(normative, "normative")
    queue_ids = relation_ids(queue, "review queue")
    if decision_ids != source_ids:
        raise ReconciliationGateError("relation interval decisions do not cover source relations")

    allowed = {
        "VERIFIED_SOURCE_VERSION_INTERVAL",
        "ACTION_PATH_ONLY",
        "NEEDS_VERIFIED_ACTION_BINDING",
        "SOURCE_VERSION_TRANSITION_CHAIN_UNRESOLVED",
        "SOURCE_VERSION_END_UNKNOWN",
        "SOURCE_VERSION_START_UNKNOWN",
        "SOURCE_VERSION_INTERVAL_CONFLICT",
        "NO_SOURCE_VERSION_BINDING",
        "NON_OPERATIVE_PROVENANCE_RELATION",
    }
    reviewable = {
        "NEEDS_VERIFIED_ACTION_BINDING",
        "SOURCE_VERSION_TRANSITION_CHAIN_UNRESOLVED",
        "SOURCE_VERSION_END_UNKNOWN",
        "SOURCE_VERSION_START_UNKNOWN",
        "SOURCE_VERSION_INTERVAL_CONFLICT",
        "NO_SOURCE_VERSION_BINDING",
    }
    actual = Counter()
    expected_normative_ids = set()
    expected_queue_ids = set()
    for item in decisions:
        decision = item.get("relation_temporal_decision")
        if "domain_scope_provisions" in upstream_checksums:
            domain = source_domains.get(
                source_by_id[item["relation_id"]].get("legal_basis_provision_id"), {}
            )
            if item.get("source_provision_domain_decision") != domain.get(
                "domain_decision"
            ) or item.get("source_provision_labor_domain_eligible") != domain.get(
                "labor_domain_eligible"
            ):
                raise ReconciliationGateError("relation source domain proof không khớp")
            if (
                source_by_id[item["relation_id"]].get("relation_type") == "REFERENCES"
                and domain.get("labor_domain_eligible") is False
                and domain.get("domain_decision")
                in {"OUT_OF_SCOPE", "OUT_OF_SCOPE_PROVISION_REVIEWED"}
                and decision != "NON_OPERATIVE_PROVENANCE_RELATION"
            ):
                raise ReconciliationGateError("reference ngoài domain bị xử lý như normative")
        eligible = decision == "VERIFIED_SOURCE_VERSION_INTERVAL"
        if decision not in allowed or item.get("normative_graph_eligible") is not eligible:
            raise ReconciliationGateError("invalid relation temporal decision")
        if eligible:
            bounded = (
                item.get("start_bound_state") == "KNOWN"
                and item.get("end_bound_state") == "KNOWN"
                and isinstance(item.get("valid_from"), str)
                and isinstance(item.get("valid_to"), str)
                and item["valid_from"] < item["valid_to"]
            )
            open_ended = (
                item.get("start_bound_state") == "KNOWN"
                and item.get("end_bound_state") == "OPEN_ENDED_VERIFIED"
                and isinstance(item.get("valid_from"), str)
                and item.get("valid_to") is None
            )
            if not (bounded or open_ended):
                raise ReconciliationGateError("eligible relation has an unsafe interval")
            expected_normative_ids.add(item["relation_id"])
        elif (
            item.get("valid_from") is not None
            or item.get("valid_to") is not None
            or item.get("start_bound_state") != "UNKNOWN"
            or item.get("end_bound_state") != "UNKNOWN"
        ):
            raise ReconciliationGateError("ineligible relation leaked a temporal interval")
        if decision in reviewable:
            expected_queue_ids.add(item["relation_id"])
            if item.get("review_status") not in {"UNREVIEWED", "REVIEWED_UNRESOLVED"}:
                raise ReconciliationGateError("reviewable relation has an invalid review status")
        elif eligible and item.get("review_status") in {"NOT_APPLICABLE", "REVIEWED_VERIFIED"}:
            pass
        elif item.get("review_status") != "NOT_APPLICABLE":
            raise ReconciliationGateError("non-reviewable relation has a review status")
        actual[f"relation_temporal_decision:{decision}"] += 1
        actual[f"review_status:{item.get('review_status')}"] += 1

    if normative_ids != expected_normative_ids or queue_ids != expected_queue_ids:
        raise ReconciliationGateError("relation interval outputs are not a closed partition")
    for item in normative:
        if (
            item.get("relation_temporal_decision") != "VERIFIED_SOURCE_VERSION_INTERVAL"
            or item.get("temporal_verification_status") != "VERIFIED_SOURCE_VERSION_INTERVAL"
            or item.get("normative_graph_eligible") is not True
        ):
            raise ReconciliationGateError("invalid normative relation")
    for item in queue:
        if (
            item.get("relation_temporal_decision") not in reviewable
            or item.get("normative_graph_eligible") is not False
        ):
            raise ReconciliationGateError("invalid relation temporal review queue")

    counts = run.get("counts", {})
    if (
        len(decisions) != counts.get("relation_interval_decisions")
        or len(decisions) != counts.get("source_verified_relations")
        or len(normative) != counts.get("normative_domain_relations")
        or len(queue) != counts.get("relation_temporal_review_queue")
        or any(count != counts.get(key) for key, count in actual.items())
        or counts.get("reviewed_unresolved") != actual["review_status:REVIEWED_UNRESOLVED"]
        or counts.get("unreviewed") != actual["review_status:UNREVIEWED"]
    ):
        raise ReconciliationGateError("relation interval counts are invalid")
    return run, checksums


def _promotion_report_fields(run: dict, chain_ready: int) -> tuple[dict, list[dict]]:
    counts = run["counts"]
    verified = counts.get("legal_transition_decision:VERIFIED", 0)
    needs_review = counts.get("legal_transition_decision:NEEDS_REVIEW", 0)
    if verified + needs_review != chain_ready:
        raise ReconciliationGateError("promotion decisions do not cover chain-ready transitions")
    return (
        {
            "verified_normative_versions": counts["normative_provision_versions"],
            "verified_effectivity_intervals": counts["normative_effectivity_intervals"],
            "verified_graph_edges": counts["normative_legislative_actions"],
        },
        [
            {
                "code": "CHAIN_READY_TRANSITIONS_NEED_REVIEW",
                "count": needs_review,
                "next_step": "Review only source/effectivity inconsistencies; do not infer missing evidence.",
            },
            {
                "code": "PROMOTED_TRANSITIONS_BLOCKED_FROM_NORMATIVE_GOLD",
                "count": verified,
                "next_step": (
                    "Adjudicate labor-domain relevance from source-backed relations; catalog selection "
                    "and bootstrap closure are not gold evidence."
                ),
            },
        ],
    )


def _domain_report_fields(run: dict, promoted_count: int) -> tuple[dict, list[dict]]:
    counts = run["counts"]
    eligible = counts.get("promoted_transition_domain:IN_SCOPE_SOURCE_BACKED", 0) + counts.get(
        "promoted_transition_domain:IN_SCOPE_TARGET_PROVISION_SOURCE", 0
    )
    unresolved = counts.get("promoted_transition_domain:UNRESOLVED_NO_SOURCE_PATH", 0)
    deferred = counts.get(
        "promoted_transition_domain:DEFERRED_BOUNDARY_PENDING_VERIFIED_RELATION", 0
    )
    reviewed_out = counts.get(
        "promoted_transition_domain:OUT_OF_SCOPE_TARGET_PROVISION_REVIEWED", 0
    )
    if eligible + unresolved + deferred + reviewed_out != promoted_count:
        raise ReconciliationGateError("domain decisions do not cover promoted transitions")
    provision_total = counts.get("provision_domain_decisions", 0)
    provision_unresolved = counts.get(
        "provision_domain:UNRESOLVED_PROVISION_SCOPE", 0
    ) + counts.get("provision_domain:UNKNOWN", 0)
    provision_reviewed_out = counts.get(
        "provision_domain:OUT_OF_SCOPE_PROVISION_REVIEWED", 0
    ) + counts.get("provision_domain:OUT_OF_SCOPE", 0)
    provision_status_total = sum(
        count for key, count in counts.items() if key.startswith("provision_domain:")
    )
    if (
        provision_status_total != provision_total
        or counts.get("domain_normative_legislative_actions", 0) != eligible
    ):
        raise ReconciliationGateError("domain provision coverage is invalid")
    return (
        {
            "labor_domain_eligible_transitions": eligible,
            "labor_domain_deferred_boundary_transitions": deferred,
            "labor_domain_reviewed_out_transitions": reviewed_out,
            "labor_domain_eligible_provisions": (
                provision_total - provision_unresolved - provision_reviewed_out
            ),
            "labor_domain_reviewed_out_provisions": provision_reviewed_out,
            "domain_normative_versions": counts.get("domain_normative_provision_versions", 0),
            "domain_effectivity_intervals": counts.get("domain_normative_effectivity_intervals", 0),
            "domain_graph_edges": counts.get("domain_normative_legislative_actions", 0),
        },
        [
            {
                "code": "PROMOTED_TRANSITIONS_DOMAIN_UNRESOLVED",
                "count": unresolved,
                "next_step": (
                    "Acquire or verify a source-backed path; absence of a path is not evidence "
                    "that a transition is outside the labor domain."
                ),
            },
            {
                "code": "DOMAIN_BOUNDARY_TRANSITIONS_DEFERRED",
                "count": deferred,
                "next_step": (
                    "Verify typed relations before admitting boundary provisions; direct terms in "
                    "an outside-domain target do not establish a normative domain path."
                ),
            },
            {
                "code": "DOMAIN_ELIGIBLE_TRANSITIONS_BLOCKED_FROM_NORMATIVE_GOLD",
                "count": eligible,
                "next_step": (
                    "Adjudicate benchmark evidence separately; domain eligibility never implies "
                    "normative or benchmark gold."
                ),
            },
            {
                "code": "DOMAIN_PROVISIONS_UNRESOLVED",
                "count": provision_unresolved,
                "next_step": (
                    "Review mixed-domain provisions that remain without a direct term, verified "
                    "action path, or strong structural context."
                ),
            },
        ],
    )


def _domain_relation_report_fields(run: dict) -> tuple[dict, list[dict]]:
    counts = run["counts"]
    reviewed = counts["domain_relation_decisions"]
    verified = (
        counts.get("relation_review:VERIFIED_ACTION_BACKED", 0)
        + counts.get("relation_review:VERIFIED_DIRECT_OFFICIAL_SOURCE", 0)
        + counts.get("relation_review:VERIFIED_SOURCE_SPAN", 0)
        + counts.get("relation_review:VERIFIED_SOURCE_SPAN_TYPE_CORRECTED", 0)
    )
    unresolved = reviewed - verified
    priority_verified = counts.get("priority_boundary_source_verified", 0)
    priority_unresolved = counts.get("priority_boundary_unresolved", 0)
    reviewed_out = sum(
        counts.get(f"relation_review:{decision}", 0)
        for decision in (
            "REVIEWED_OUT_RELATION_TYPE_FALSE_POSITIVE",
            "REVIEWED_OUT_UNSUPPORTED_IMPLEMENTATION_RELATION",
            "REVIEWED_OUT_ANACHRONISTIC_TARGET_IDENTITY",
        )
    )
    reviewed_unresolved = counts.get("review_status:REVIEWED_UNRESOLVED", 0)
    unreviewed = counts.get("review_status:UNREVIEWED", 0)
    priority_reviewed_out = counts.get("priority_boundary_reviewed_out", 0)
    deferred_with_metadata = counts.get(
        "deferred_transition_relation:ACTION_AND_METADATA_RELATION_VERIFIED", 0
    )
    deferred_action_only = counts.get(
        "deferred_transition_relation:ACTION_RELATION_VERIFIED_METADATA_ABSENT", 0
    )
    deferred_verified = deferred_with_metadata + deferred_action_only
    if deferred_verified != counts.get("deferred_transition_relation_decisions", 0):
        raise ReconciliationGateError("deferred transition relation coverage is invalid")
    if priority_verified + priority_unresolved + priority_reviewed_out != counts.get(
        "domain_slice:DOMAIN_PRIORITY_BOUNDARY", 0
    ):
        raise ReconciliationGateError("priority boundary relation coverage is invalid")
    return (
        {
            "domain_relation_candidates_reviewed": reviewed,
            "domain_relation_decisions_source_verified": verified,
            "domain_relation_candidates_reviewed_out": reviewed_out,
            "domain_relation_candidates_reviewed_unresolved": reviewed_unresolved,
            "domain_relation_candidates_unreviewed": unreviewed,
            "domain_source_verified_relations": counts["source_verified_domain_relations"],
            "domain_priority_boundary_relations_source_verified": priority_verified,
            "domain_priority_boundary_relations_unresolved": priority_unresolved,
            "domain_priority_boundary_relations_reviewed_out": priority_reviewed_out,
            "domain_deferred_transition_relation_paths_verified": deferred_verified,
            "domain_deferred_transition_relations_with_metadata": deferred_with_metadata,
            "domain_deferred_transition_relations_action_only": deferred_action_only,
        },
        [
            {
                "code": "DOMAIN_RELATIONS_NOT_SOURCE_VERIFIED",
                "count": unresolved - reviewed_out,
                "next_step": "Review direct official source spans; metadata relation types remain candidates.",
            },
            {
                "code": "DOMAIN_RELATION_PRIORITY_QUEUE",
                "count": counts["priority_relation_review_queue"],
                "next_step": "Review unresolved internal and priority-boundary relations first.",
            },
            {
                "code": "DOMAIN_RELATION_SOURCE_REVIEWED_UNRESOLVED",
                "count": reviewed_unresolved,
                "next_step": (
                    "Keep reviewed candidates outside the graph until a direct official source "
                    "span or verified action path is found."
                ),
            },
            {
                "code": "DOMAIN_PRIORITY_BOUNDARY_RELATIONS_UNRESOLVED",
                "count": priority_unresolved,
                "next_step": "Keep affected boundary transitions deferred until the relation path is verified.",
            },
            {
                "code": "DOMAIN_SOURCE_VERIFIED_RELATIONS_TEMPORAL_UNRESOLVED",
                "count": counts["source_verified_domain_relations"],
                "next_step": (
                    "Reconcile valid_from and valid_to before enabling graph traversal; source-span "
                    "verification alone is not temporal verification."
                ),
            },
            {
                "code": "DOMAIN_BOUNDARY_TRANSITIONS_RELATION_VERIFIED_NOT_MATERIALIZED",
                "count": deferred_verified,
                "next_step": (
                    "Apply verified action-backed relation decisions to the domain slice; "
                    "relation verification alone does not rewrite normative outputs."
                ),
            },
        ],
    )


def _relation_interval_report_fields(run: dict) -> tuple[dict, list[dict]]:
    counts = run["counts"]
    total = counts["relation_interval_decisions"]
    eligible = counts.get("relation_temporal_decision:VERIFIED_SOURCE_VERSION_INTERVAL", 0)
    action_only = counts.get("relation_temporal_decision:ACTION_PATH_ONLY", 0)
    conflict = counts.get("relation_temporal_decision:SOURCE_VERSION_INTERVAL_CONFLICT", 0)
    reviewed = counts.get("reviewed_unresolved", 0)
    unreviewed = counts.get("unreviewed", 0)
    if total != counts.get("source_verified_relations") or eligible != counts.get(
        "normative_domain_relations"
    ):
        raise ReconciliationGateError("relation temporal coverage is invalid")
    batch_total = counts.get("details_or_guides_review_batch_total", 0)
    batch_reviewed = counts.get("details_or_guides_review_batch_reviewed_or_verified", 0)
    batch_unreviewed = counts.get("details_or_guides_review_batch_unreviewed", 0)
    if batch_reviewed + batch_unreviewed != batch_total:
        raise ReconciliationGateError("DETAILS_OR_GUIDES review batch coverage is invalid")
    return (
        {
            "domain_relation_temporal_audited": total,
            "domain_relation_temporal_action_only": action_only,
            "domain_relations_with_source_version": counts.get("relations_with_source_version", 0),
            "domain_relations_without_source_version": counts.get(
                "relations_without_source_version", 0
            ),
            "domain_relation_temporal_known": eligible,
            "domain_relation_temporal_conflict": conflict,
            "domain_relation_temporal_reviewed_unknown": reviewed,
            "domain_relation_temporal_unreviewed": unreviewed,
            "domain_relation_normative_graph_eligible": eligible,
            "details_or_guides_review_batch_total": counts.get(
                "details_or_guides_review_batch_total", 0
            ),
            "details_or_guides_review_batch_reviewed_or_verified": counts.get(
                "details_or_guides_review_batch_reviewed_or_verified", 0
            ),
            "details_or_guides_review_batch_unreviewed": counts.get(
                "details_or_guides_review_batch_unreviewed", 0
            ),
        },
        [
            {
                "code": "DOMAIN_RELATION_TEMPORAL_REVIEW_UNRESOLVED",
                "count": reviewed,
                "next_step": (
                    "Keep reviewed UNKNOWN relations outside graph traversal until a direct official "
                    "action or bounded source-version interval is verified."
                ),
            },
            {
                "code": "DOMAIN_RELATION_TEMPORAL_REVIEW_PENDING",
                "count": unreviewed,
                "next_step": (
                    "Review direct official interval or action evidence; missing evidence is not an "
                    "open-ended interval."
                ),
            },
            {
                "code": "DOMAIN_RELATION_INTERVAL_CONFLICT",
                "count": conflict,
                "next_step": "Resolve conflicting or multiple source-version intervals before graph use.",
            },
            {
                "code": "DOMAIN_RELATION_ACTION_PATH_ONLY",
                "count": action_only,
                "next_step": (
                    "Traverse the verified legislative_action path; do not duplicate it as a "
                    "persistent relation edge."
                ),
            },
            {
                "code": "DOMAIN_RELATIONS_BLOCKED_FROM_NORMATIVE_GOLD",
                "count": eligible,
                "next_step": "Benchmark adjudication remains separate from temporal graph eligibility.",
            },
        ],
    )


def _blocked_transition_count(counts: dict) -> int:
    resolved = (
        counts.get("chain_status:CHAIN_READY_REPLACEMENT", 0)
        + counts.get("chain_status:CHAIN_READY_REPEAL", 0)
        + counts.get("chain_status:CHAIN_READY_ADDITION", 0)
        + counts.get("chain_status:CHAIN_NO_CONTENT_CHANGE", 0)
        + counts.get("chain_status:CHAIN_DUPLICATE_SOURCE_EVENT", 0)
    )
    return counts["transition_candidates"] - resolved


def _unresolved_provision_target_count(directory: Path, selected_pairs: set | None = None) -> int:
    """Đếm target chưa resolve, không tính anchor ADD đã khớp chính xác."""

    from labor_law_rag.cross_document.provision_targets import target_scope_resolved

    return sum(
        not target_scope_resolved(row)
        for row in _jsonl_rows(directory / "action_provision_targets.jsonl")
        if selected_pairs is None
        or (row["source_action_candidate_id"], row["target_document_id"]) in selected_pairs
    )


def _jsonl_rows(path: Path) -> list[dict]:
    if not path.is_file():
        return []
    with path.open(encoding="utf-8") as file:
        return [json.loads(line) for line in file if line.strip()]


def _domain_document_ids(domain_scope_dir: Path) -> set[str]:
    return {
        row["document_id"]
        for row in _jsonl_rows(domain_scope_dir / "domain_documents.jsonl")
        if isinstance(row.get("document_id"), str)
    }


def _domain_structure_gap_count(structure_dir: Path, domain_scope_dir: Path) -> int:
    """Chỉ tính gap cấu trúc của văn bản có quy phạm labor đã được chọn."""

    domain_ids = _domain_document_ids(domain_scope_dir)
    if not domain_ids:
        return 0
    rows = _jsonl_rows(structure_dir / "document_parse_status.jsonl")
    by_document = {}
    for row in rows:
        if row.get("parse_status") != "DUPLICATE_DOCUMENT_SKIPPED":
            by_document.setdefault(row.get("document_id"), []).append(row)
    return sum(
        1
        for document_id in domain_ids
        if (
            document_id not in by_document
            or any(
                row.get("parse_status") in {"NO_STRUCTURE", "NO_EMBEDDED_FULLTEXT"}
                or row.get("requires_structure_review")
                or row.get("structure_issues")
                for row in by_document[document_id]
            )
        )
    )


def _domain_unresolved_provision_target_count(
    provision_targets_dir: Path, domain_scope_dir: Path
) -> int:
    domain_ids = _domain_document_ids(domain_scope_dir)
    from labor_law_rag.cross_document.provision_targets import target_scope_resolved

    return sum(
        1
        for row in _jsonl_rows(provision_targets_dir / "action_provision_targets.jsonl")
        if not target_scope_resolved(row)
        and (
            row.get("asserting_document_id") in domain_ids
            or row.get("target_document_id") in domain_ids
        )
    )


def _domain_blocked_transition_count(
    transitions_dir: Path, reconstruction_dir: Path, domain_scope_dir: Path
) -> int:
    domain_ids = _domain_document_ids(domain_scope_dir)
    provision_document = {
        row["provision_id"]: row.get("document_id")
        for row in _jsonl_rows(reconstruction_dir / "provision_identities.jsonl")
        if isinstance(row.get("provision_id"), str)
    }
    resolved_statuses = {
        "CHAIN_READY_REPLACEMENT",
        "CHAIN_READY_REPEAL",
        "CHAIN_READY_ADDITION",
        "CHAIN_NO_CONTENT_CHANGE",
        "CHAIN_DUPLICATE_SOURCE_EVENT",
    }
    return sum(
        1
        for row in _jsonl_rows(transitions_dir / "provision_transition_candidates.jsonl")
        if row.get("chain_status") not in resolved_statuses
        and provision_document.get(row.get("provision_id")) in domain_ids
    )


def _domain_chain_review_count(
    promotion_dir: Path, transitions_dir: Path, reconstruction_dir: Path, domain_scope_dir: Path
) -> int:
    domain_ids = _domain_document_ids(domain_scope_dir)
    provision_document = {
        row["provision_id"]: row.get("document_id")
        for row in _jsonl_rows(reconstruction_dir / "provision_identities.jsonl")
        if isinstance(row.get("provision_id"), str)
    }
    transition_document = {
        row["transition_candidate_id"]: provision_document.get(row.get("provision_id"))
        for row in _jsonl_rows(transitions_dir / "provision_transition_candidates.jsonl")
    }
    return sum(
        1
        for row in _jsonl_rows(promotion_dir / "transition_promotion_decisions.jsonl")
        if row.get("legal_transition_decision") == "NEEDS_REVIEW"
        and transition_document.get(row.get("transition_candidate_id")) in domain_ids
    )


def _domain_promoted_unresolved_count(domain_scope_dir: Path, reconstruction_dir: Path) -> int:
    domain_ids = _domain_document_ids(domain_scope_dir)
    provision_document = {
        row["provision_id"]: row.get("document_id")
        for row in _jsonl_rows(reconstruction_dir / "provision_identities.jsonl")
        if isinstance(row.get("provision_id"), str)
    }
    return sum(
        1
        for row in _jsonl_rows(domain_scope_dir / "promoted_transition_domain_decisions.jsonl")
        if row.get("domain_decision") == "UNRESOLVED_NO_SOURCE_PATH"
        and (
            provision_document.get(row.get("asserted_by_provision_id")) in domain_ids
            or row.get("target_entity_id") in domain_ids
        )
    )


def reconciliation_gate(
    catalog_path: str | Path,
    identity_dir: str | Path,
    structure_dir: str | Path,
    relations_dir: str | Path,
    legal_candidates_dir: str | Path,
    action_targets_dir: str | Path,
    output_path: str | Path,
    adjudication_dir: str | Path | None = None,
    reconstruction_dir: str | Path | None = None,
    provision_targets_dir: str | Path | None = None,
    transitions_dir: str | Path | None = None,
    promotion_dir: str | Path | None = None,
    domain_scope_dir: str | Path | None = None,
    domain_relation_review_dir: str | Path | None = None,
    domain_boundary_dir: str | Path | None = None,
    vbpl_dir: str | Path | None = None,
    domain_boundary_temporal_decisions: str | Path | None = None,
    source_manifest_path: str | Path | None = None,
    domain_relation_decisions_path: str | Path | None = None,
    relation_intervals_dir: str | Path | None = None,
    relation_temporal_reviews_path: str | Path | None = None,
    review_resolution_path: str | Path | None = None,
    project_root: str | Path = ".",
    source_coverage_dir: str | Path | None = None,
    offline_acceptance_questions_path: str | Path | None = None,
    adjudication_producer_code_path: str | Path | None = None,
) -> dict:
    """Ghi báo cáo chặn; cổng này không bao giờ thăng hạng ứng viên thành dữ liệu pháp lý đã xác minh."""

    project_root = Path(project_root).resolve()
    acceptance_questions_input = (
        _acceptance_questions_input(offline_acceptance_questions_path, project_root)
        if offline_acceptance_questions_path is not None
        else None
    )
    catalog, catalog_sha256 = load_catalog(catalog_path)
    resolution_binding = None
    if review_resolution_path is not None:
        resolution_binding = {
            "path": Path(review_resolution_path).as_posix(),
            "sha256": _sha256(Path(review_resolution_path)),
        }
    directories = {
        "identity": Path(identity_dir),
        "structure": Path(structure_dir),
        "relations": Path(relations_dir),
        "legal_candidates": Path(legal_candidates_dir),
        "action_targets": Path(action_targets_dir),
    }
    runs = {label: _run(directory, label) for label, directory in directories.items()}
    checksums: dict[str, Any] = {
        "identity_documents": _verified_output(
            runs["identity"],
            directories["identity"],
            "documents.jsonl",
            catalog_sha256,
            "identity documents",
        ),
        "identity_conflicts": _verified_output(
            runs["identity"],
            directories["identity"],
            "identity_conflicts.jsonl",
            catalog_sha256,
            "identity conflicts",
        ),
        "structure_status": _verified_output(
            runs["structure"],
            directories["structure"],
            "document_parse_status.jsonl",
            catalog_sha256,
            "structure status",
        ),
        "structure_candidates": _verified_output(
            runs["structure"],
            directories["structure"],
            "structure_candidates.jsonl",
            catalog_sha256,
            "structure candidates",
        ),
        "relations": _verified_output(
            runs["relations"],
            directories["relations"],
            "document_relation_candidates.jsonl",
            catalog_sha256,
            "relation candidates",
        ),
        "actions": _verified_output(
            runs["legal_candidates"],
            directories["legal_candidates"],
            "legislative_action_candidates.jsonl",
            catalog_sha256,
            "action candidates",
        ),
        "effectivity": _verified_output(
            runs["legal_candidates"],
            directories["legal_candidates"],
            "effectivity_candidates.jsonl",
            catalog_sha256,
            "effectivity candidates",
        ),
        "action_targets": _verified_output(
            runs["action_targets"],
            directories["action_targets"],
            "action_target_candidates.jsonl",
            catalog_sha256,
            "action target candidates",
        ),
    }
    if "input_action_candidates_sha256" in runs["action_targets"]:
        _verified_action_target_semantics(
            Path(catalog_path), directories, runs["action_targets"], checksums
        )
    vbpl_run = None
    vbpl_source_assertions_checksum = None
    if vbpl_dir is not None:
        vbpl_directory = Path(vbpl_dir)
        vbpl_run = _run(vbpl_directory, "VBPL parsing")
        vbpl_source_assertions_checksum = _verified_output(
            vbpl_run,
            vbpl_directory,
            "source_assertions.jsonl",
            catalog_sha256,
            "VBPL source assertions",
        )
    adjudication_counts = None
    adjudication_checksums: dict[str, str] | None = None
    scope_producer: str | None = None
    if adjudication_dir is not None:
        if domain_scope_dir is not None:
            binding = (
                _run(Path(domain_scope_dir), "domain scope")
                .get("inputs", {})
                .get("provision_scope_producer_code")
            )
            if binding is not None:
                if (
                    not isinstance(binding, dict)
                    or _sha256(Path(binding["path"])) != binding["sha256"]
                ):
                    raise ReconciliationGateError("provision scope producer code binding mismatch")
                scope_producer = binding["path"]
        adjudication_counts, adjudication_checksums = _adjudication_counts(
            Path(adjudication_dir),
            catalog_sha256,
            checksums,
            provision_scope_producer_code_path=scope_producer,
            queue_producer_code_path=adjudication_producer_code_path,
        )
        checksums.update(
            {f"adjudication_{name}": checksum for name, checksum in adjudication_checksums.items()}
        )
    provision_targets_run = None
    provision_targets_checksum = None
    if provision_targets_dir is not None:
        if adjudication_counts is None or adjudication_dir is None:
            raise ReconciliationGateError("provision targets require current adjudication input")
        provision_targets_run, provision_targets_checksum = _verified_provision_targets(
            Path(provision_targets_dir),
            catalog_sha256,
            checksums,
            Path(structure_dir),
            Path(adjudication_dir),
        )
    reconstruction_run = None
    reconstruction_checksums: dict[str, str] | None = None
    if reconstruction_dir is not None:
        if adjudication_counts is None:
            raise ReconciliationGateError("reconstruction requires current adjudication input")
        reconstruction_run, reconstruction_checksums = _verified_reconstruction(
            Path(reconstruction_dir), catalog_sha256, checksums
        )
        checksums.update(
            {
                f"reconstruction_{name}": checksum
                for name, checksum in reconstruction_checksums.items()
            }
        )
        if "temporal_processing_scope" in reconstruction_run["inputs"]:
            checksums["temporal_processing_scope"] = reconstruction_run["inputs"][
                "temporal_processing_scope"
            ]
        if "official_metadata_manifest" in reconstruction_run["inputs"]:
            checksums["official_metadata_manifest"] = reconstruction_run["inputs"][
                "official_metadata_manifest"
            ]
    if provision_targets_checksum is not None:
        checksums["action_provision_targets"] = provision_targets_checksum
    transitions_run = None
    transition_checksums: dict[str, str] | None = None
    if transitions_dir is not None:
        if (
            reconstruction_run is None
            or provision_targets_run is None
            or provision_targets_dir is None
            or reconstruction_dir is None
        ):
            raise ReconciliationGateError(
                "transition candidates require reconstruction and provision targets"
            )
        transitions_run, transition_checksums = _verified_transitions(
            Path(transitions_dir),
            catalog_sha256,
            checksums,
            Path(provision_targets_dir),
            Path(structure_dir),
            Path(reconstruction_dir),
        )
        checksums.update(
            {f"transition_{name}": checksum for name, checksum in transition_checksums.items()}
        )
    promotion_run = None
    promotion_checksums: dict[str, str] | None = None
    if promotion_dir is not None:
        if (
            transitions_run is None
            or transition_checksums is None
            or adjudication_checksums is None
            or reconstruction_checksums is None
        ):
            raise ReconciliationGateError("transition promotion requires transition candidates")
        promotion_inputs = {
            "adjudication_queue": adjudication_checksums["queue"],
            "adjudication_adjudications.jsonl": adjudication_checksums["adjudications.jsonl"],
            **{
                f"reconstruction_{name}": reconstruction_checksums[name]
                for name in (
                    "provision_identities.jsonl",
                    "provision_versions.jsonl",
                    "document_effectivity.jsonl",
                    "effectivity_intervals.jsonl",
                    "legislative_actions.jsonl",
                )
            },
            **{f"transition_{name}": transition_checksums[name] for name in _TRANSITION_OUTPUTS},
        }
        if "action_coverage.jsonl" in reconstruction_checksums:
            promotion_inputs["reconstruction_action_coverage.jsonl"] = reconstruction_checksums[
                "action_coverage.jsonl"
            ]
        promotion_run, promotion_checksums = _verified_promotion(
            Path(promotion_dir), catalog_sha256, dict(sorted(promotion_inputs.items()))
        )
        checksums.update(
            {f"promotion_{name}": checksum for name, checksum in promotion_checksums.items()}
        )
    domain_scope_run = None
    domain_scope_checksums: dict[str, str] | None = None
    if domain_scope_dir is not None:
        if (
            promotion_run is None
            or promotion_checksums is None
            or adjudication_checksums is None
            or reconstruction_run is None
            or reconstruction_checksums is None
            or reconstruction_dir is None
        ):
            raise ReconciliationGateError("domain scope requires transition promotion")
        domain_inputs = {
            "identity_documents": checksums["identity_documents"],
            "adjudication_queue": adjudication_checksums["queue"],
            "reconstruction_legislative_actions.jsonl": reconstruction_checksums[
                "legislative_actions.jsonl"
            ],
            "reconstruction_provision_identities.jsonl": reconstruction_checksums[
                "provision_identities.jsonl"
            ],
            "reconstruction_provision_versions.jsonl": reconstruction_checksums[
                "provision_versions.jsonl"
            ],
            "promotion_normative_legislative_actions.jsonl": promotion_checksums[
                "normative_legislative_actions.jsonl"
            ],
            "promotion_normative_provision_versions.jsonl": promotion_checksums[
                "normative_provision_versions.jsonl"
            ],
            "promotion_normative_effectivity_intervals.jsonl": promotion_checksums[
                "normative_effectivity_intervals.jsonl"
            ],
            "promotion_transition_promotion_decisions.jsonl": promotion_checksums[
                "transition_promotion_decisions.jsonl"
            ],
        }
        if "provision_scope_run_sha256" in adjudication_checksums:
            domain_inputs["provision_scope_run_sha256"] = adjudication_checksums[
                "provision_scope_run_sha256"
            ]
        if "temporal_processing_scope" in reconstruction_run.get("inputs", {}):
            domain_inputs["temporal_processing_scope"] = reconstruction_run["inputs"][
                "temporal_processing_scope"
            ]
        if "review_resolution" in _run(Path(domain_scope_dir), "domain scope").get("inputs", {}):
            if resolution_binding is None:
                raise ReconciliationGateError("domain scope requires current review resolution")
            domain_inputs["review_resolution"] = resolution_binding
        domain_scope_run, domain_scope_checksums = _verified_domain_scope(
            Path(domain_scope_dir),
            catalog_sha256,
            dict(sorted(domain_inputs.items())),
            Path(reconstruction_dir),
        )
        checksums.update(
            {f"domain_{name}": checksum for name, checksum in domain_scope_checksums.items()}
        )
    domain_relation_run = None
    domain_relation_checksums: dict[str, str] | None = None
    if domain_relation_review_dir is not None:
        if (
            domain_scope_run is None
            or domain_scope_checksums is None
            or promotion_run is None
            or promotion_checksums is None
            or reconstruction_run is None
            or reconstruction_checksums is None
        ):
            raise ReconciliationGateError(
                "domain relation review requires reconstruction, promotion and domain scope"
            )
        domain_relation_inputs = {
            "document_relation_candidates.jsonl": checksums["relations"],
            "domain_documents.jsonl": domain_scope_checksums["domain_documents.jsonl"],
            "domain_normative_legislative_actions.jsonl": domain_scope_checksums[
                "domain_normative_legislative_actions.jsonl"
            ],
            "identity_documents.jsonl": checksums["identity_documents"],
            "promoted_transition_domain_decisions.jsonl": domain_scope_checksums[
                "promoted_transition_domain_decisions.jsonl"
            ],
            "promotion_normative_legislative_actions.jsonl": promotion_checksums[
                "normative_legislative_actions.jsonl"
            ],
            "reconstruction_provision_identities.jsonl": reconstruction_checksums[
                "provision_identities.jsonl"
            ],
            "reconstruction_provision_versions.jsonl": reconstruction_checksums[
                "provision_versions.jsonl"
            ],
            "reconstruction_legislative_actions.jsonl": reconstruction_checksums[
                "legislative_actions.jsonl"
            ],
        }
        if source_manifest_path is not None:
            domain_relation_inputs["source_manifest.json"] = _sha256(Path(source_manifest_path))
        source_action_binding = (
            _run(Path(domain_relation_review_dir), "domain relation review")
            .get("inputs", {})
            .get("source_action_reconstruction")
        )
        if source_action_binding is not None:
            from labor_law_rag.cross_document.domain_relations import _source_action_supplement

            supplement_path = Path(source_action_binding["path"])
            if _sha256(supplement_path / "run.json") != source_action_binding["sha256"]:
                raise ReconciliationGateError("source Action producer checksum không khớp")
            supplement_run = _run(supplement_path, "source Action reconstruction")
            _, supplement_inputs = _source_action_supplement(
                supplement_path, catalog_sha256, domain_relation_inputs
            )
            if (
                supplement_run.get("inputs", {}).get("structure_candidates")
                != checksums["structure_candidates"]
                and supplement_inputs.get("source_action_parent_structure_candidates")
                != checksums["structure_candidates"]
            ):
                raise ReconciliationGateError("source Action structure lineage không khớp")
            domain_relation_inputs.update(supplement_inputs)
        if "source_dependency_candidates.jsonl" in domain_scope_checksums:
            domain_relation_inputs["source_dependency_candidates.jsonl"] = domain_scope_checksums[
                "source_dependency_candidates.jsonl"
            ]
        if "review_resolution" in _run(
            Path(domain_relation_review_dir), "domain relation review"
        ).get("inputs", {}):
            if resolution_binding is None:
                raise ReconciliationGateError(
                    "domain relation review requires current review resolution"
                )
            domain_relation_inputs["review_resolution"] = resolution_binding
        if domain_relation_decisions_path is not None:
            domain_relation_decisions_path = Path(domain_relation_decisions_path)
            domain_relation_inputs["domain_relation_review_decisions.json"] = _sha256(
                domain_relation_decisions_path
            )
            relation_reviews = json.loads(
                domain_relation_decisions_path.read_text(encoding="utf-8")
            )
            if relation_reviews.get("schema_version") in {3, 4}:
                review_queue_sha256 = relation_reviews.get("review_source_queue_sha256")
                if not isinstance(review_queue_sha256, str):
                    raise ReconciliationGateError(
                        "schema v3/v4 relation review queue is not locked"
                    )
                domain_relation_inputs["review_source_queue.jsonl"] = review_queue_sha256
        domain_relation_run, domain_relation_checksums = _verified_domain_relations(
            Path(domain_relation_review_dir),
            catalog_sha256,
            dict(sorted(domain_relation_inputs.items())),
        )
        checksums.update(
            {
                f"domain_relation_{name}": checksum
                for name, checksum in domain_relation_checksums.items()
            }
        )
    domain_boundary_run = None
    domain_boundary_checksums: dict[str, str] | None = None
    if domain_boundary_dir is not None:
        if (
            domain_relation_run is None
            or domain_relation_checksums is None
            or domain_scope_run is None
            or domain_scope_checksums is None
            or promotion_run is None
            or promotion_checksums is None
            or reconstruction_run is None
            or reconstruction_checksums is None
            or domain_scope_dir is None
            or reconstruction_dir is None
        ):
            raise ReconciliationGateError(
                "domain boundary promotion requires reconstruction, promotion, domain scope "
                "and domain relation review"
            )
        domain_boundary_inputs = {
            "identity_documents.jsonl": checksums["identity_documents"],
            "reconstruction_provision_identities.jsonl": reconstruction_checksums[
                "provision_identities.jsonl"
            ],
            "reconstruction_provision_versions.jsonl": reconstruction_checksums[
                "provision_versions.jsonl"
            ],
            "promotion_normative_legislative_actions.jsonl": promotion_checksums[
                "normative_legislative_actions.jsonl"
            ],
            "promotion_normative_provision_versions.jsonl": promotion_checksums[
                "normative_provision_versions.jsonl"
            ],
            "promotion_normative_effectivity_intervals.jsonl": promotion_checksums[
                "normative_effectivity_intervals.jsonl"
            ],
            "domain_scope_transition_decisions.jsonl": domain_scope_checksums[
                "promoted_transition_domain_decisions.jsonl"
            ],
            "domain_scope_documents.jsonl": domain_scope_checksums["domain_documents.jsonl"],
            "domain_scope_provision_decisions.jsonl": domain_scope_checksums[
                "provision_domain_decisions.jsonl"
            ],
            "domain_scope_normative_actions.jsonl": domain_scope_checksums[
                "domain_normative_legislative_actions.jsonl"
            ],
            "domain_scope_normative_versions.jsonl": domain_scope_checksums[
                "domain_normative_provision_versions.jsonl"
            ],
            "domain_scope_normative_intervals.jsonl": domain_scope_checksums[
                "domain_normative_effectivity_intervals.jsonl"
            ],
            "domain_relation_decisions.jsonl": domain_relation_checksums[
                "deferred_transition_relation_decisions.jsonl"
            ],
            "domain_source_verified_relations.jsonl": domain_relation_checksums[
                "source_verified_domain_relations.jsonl"
            ],
        }
        if vbpl_run is not None:
            domain_boundary_inputs["vbpl_source_assertions.jsonl"] = vbpl_source_assertions_checksum
        if provision_targets_checksum is not None:
            domain_boundary_inputs["action_provision_targets.jsonl"] = provision_targets_checksum
        if structure_dir is not None:
            domain_boundary_inputs["structure_candidates.jsonl"] = checksums["structure_candidates"]
        if domain_boundary_temporal_decisions is not None:
            domain_boundary_inputs["temporal_end_bound_decisions.json"] = _sha256(
                Path(domain_boundary_temporal_decisions)
            )
        if "temporal_source_manifest.json" in json.loads(
            (Path(domain_boundary_dir) / "run.json").read_text(encoding="utf-8")
        ).get("inputs", {}):
            if source_manifest_path is None:
                raise ReconciliationGateError("document cessation thiếu source manifest")
            domain_boundary_inputs["temporal_source_manifest.json"] = _sha256(
                Path(source_manifest_path)
            )
        if "reconstruction_action_coverage.jsonl" in json.loads(
            (Path(domain_boundary_dir) / "run.json").read_text(encoding="utf-8")
        ).get("inputs", {}):
            if "action_coverage.jsonl" not in reconstruction_checksums:
                raise ReconciliationGateError(
                    "domain closure thiếu coverage cùng reconstruction lineage"
                )
            domain_boundary_inputs["reconstruction_action_coverage.jsonl"] = (
                reconstruction_checksums["action_coverage.jsonl"]
            )
        if transitions_run is not None and transition_checksums is not None:
            domain_boundary_inputs["transition_provision_transition_candidates.jsonl"] = (
                transition_checksums["provision_transition_candidates.jsonl"]
            )
        if "reconstruction_source_actions.jsonl" in _run(
            Path(domain_boundary_dir), "domain boundary"
        ).get("inputs", {}):
            domain_boundary_inputs["reconstruction_source_actions.jsonl"] = (
                reconstruction_checksums["legislative_actions.jsonl"]
            )
        domain_boundary_run, domain_boundary_checksums = _verified_domain_boundary(
            Path(domain_boundary_dir),
            catalog_sha256,
            dict(sorted(domain_boundary_inputs.items())),
            Path(vbpl_dir) / "source_assertions.jsonl" if vbpl_dir is not None else None,
            directories["structure"] / "structure_candidates.jsonl",
            Path(domain_scope_dir) / "domain_normative_provision_versions.jsonl",
            Path(domain_scope_dir) / "domain_normative_effectivity_intervals.jsonl",
            Path(source_manifest_path) if source_manifest_path is not None else None,
            Path(catalog_path),
            directories["identity"] / "documents.jsonl",
            Path(domain_boundary_temporal_decisions)
            if domain_boundary_temporal_decisions is not None
            else None,
            Path(provision_targets_dir) / "action_provision_targets.jsonl"
            if provision_targets_dir is not None
            else None,
            Path(reconstruction_dir) / "provision_identities.jsonl",
        )
        checksums.update(
            {
                f"domain_boundary_{name}": checksum
                for name, checksum in domain_boundary_checksums.items()
            }
        )
        if vbpl_source_assertions_checksum is not None:
            checksums["vbpl_source_assertions"] = vbpl_source_assertions_checksum
    relation_interval_run = None
    if relation_intervals_dir is not None:
        if (
            domain_boundary_run is None
            or domain_boundary_checksums is None
            or domain_relation_run is None
            or domain_relation_checksums is None
            or domain_scope_run is None
            or domain_scope_checksums is None
            or promotion_run is None
            or promotion_checksums is None
            or reconstruction_run is None
            or reconstruction_checksums is None
            or domain_relation_review_dir is None
            or domain_scope_dir is None
            or domain_boundary_dir is None
            or reconstruction_dir is None
            or promotion_dir is None
        ):
            raise ReconciliationGateError(
                "relation intervals require reconstruction, promotion, domain scope, "
                "domain relations and domain boundary"
            )
        relation_interval_inputs = {
            "source_verified_relations": domain_relation_checksums[
                "source_verified_domain_relations.jsonl"
            ],
            "reconstruction_intervals": reconstruction_checksums["effectivity_intervals.jsonl"],
            "reconstruction_versions": reconstruction_checksums["provision_versions.jsonl"],
            "promotion_intervals": promotion_checksums["normative_effectivity_intervals.jsonl"],
            "domain_scope_intervals": domain_scope_checksums[
                "domain_normative_effectivity_intervals.jsonl"
            ],
            "domain_temporal_intervals": domain_boundary_checksums[
                "domain_temporal_effectivity_intervals.jsonl"
            ],
        }
        relation_inputs = _run(Path(relation_intervals_dir), "relation intervals").get("inputs", {})
        for key, values in (
            (
                "domain_scope_provisions",
                (domain_scope_checksums, "provision_domain_decisions.jsonl"),
            ),
            (
                "domain_boundary_provisions",
                (domain_boundary_checksums, "boundary_provision_domain_decisions.jsonl"),
            ),
        ):
            if key in relation_inputs:
                relation_interval_inputs[key] = values[0][values[1]]
        if relation_temporal_reviews_path is not None:
            if source_manifest_path is None:
                raise ReconciliationGateError(
                    "relation temporal reviews require the current source manifest"
                )
            relation_interval_inputs["relation_temporal_reviews.json"] = _sha256(
                Path(relation_temporal_reviews_path)
            )
            relation_interval_inputs["source_manifest.json"] = _sha256(Path(source_manifest_path))
        if (
            "transition_provision_transition_candidates.jsonl"
            in domain_boundary_run.get("inputs", {})
            and transition_checksums is not None
        ):
            relation_interval_inputs["transition_candidates"] = transition_checksums[
                "provision_transition_candidates.jsonl"
            ]
        relation_interval_run, relation_interval_checksums = _verified_relation_intervals(
            Path(relation_intervals_dir),
            catalog_sha256,
            dict(sorted(relation_interval_inputs.items())),
            Path(domain_relation_review_dir) / "source_verified_domain_relations.jsonl",
            Path(domain_scope_dir) / "provision_domain_decisions.jsonl",
            Path(domain_boundary_dir) / "boundary_provision_domain_decisions.jsonl",
        )
        if relation_temporal_reviews_path is not None and any(
            row.get("decision_status") == "VERIFIED_DIRECT_OFFICIAL_SOURCE_INTERVAL"
            for row in json.loads(Path(relation_temporal_reviews_path).read_text(encoding="utf-8"))[
                "reviews"
            ]
        ):
            from labor_law_rag.temporal.relation_intervals import build_relation_intervals

            with tempfile.TemporaryDirectory(prefix="relation-interval-replay-") as temporary:
                replay = build_relation_intervals(
                    catalog_path,
                    domain_relation_review_dir,
                    reconstruction_dir,
                    promotion_dir,
                    domain_scope_dir,
                    domain_boundary_dir,
                    temporary,
                    review_decisions_path=relation_temporal_reviews_path,
                    source_manifest_path=source_manifest_path,
                    transitions_dir=transitions_dir,
                    review_resolution_path=review_resolution_path,
                )
            if replay["output_sha256"] != relation_interval_run["output_sha256"]:
                raise ReconciliationGateError(
                    "relation interval không khớp tái kiểm nguồn và transition"
                )
        checksums.update(
            {
                f"relation_interval_{name}": checksum
                for name, checksum in relation_interval_checksums.items()
            }
        )
    identity_counts = runs["identity"]["counts"]
    structure_counts = runs["structure"]["counts"]
    relation_counts = runs["relations"]["counts"]
    legal_counts = runs["legal_candidates"]["counts"]
    target_counts = runs["action_targets"]["counts"]
    bootstrap_scope_candidates = sum(
        1
        for artifact in catalog.get("artifacts", [])
        if artifact.get("source") == "vbpl"
        and artifact.get("selection_reason") in {"scope_metadata", "relation_candidate"}
    )
    unresolved_relation_endpoints = relation_counts["unresolved_target"]
    endpoint_source_output = {
        "path": (directories["relations"] / "document_relation_candidates.jsonl").as_posix(),
        "sha256": checksums["relations"],
    }
    if domain_relation_review_dir is not None and domain_relation_checksums is not None:
        domain_relation_output_path = (
            Path(domain_relation_review_dir) / "domain_relation_decisions.jsonl"
        )
        if not domain_relation_output_path.is_file():
            raise ReconciliationGateError("domain relation decisions output is missing")
        unresolved_relation_endpoints = _unresolved_domain_relation_endpoints(
            domain_relation_output_path
        )
        endpoint_source_output = {
            "path": domain_relation_output_path.as_posix(),
            "sha256": domain_relation_checksums["domain_relation_decisions.jsonl"],
        }
    non_blocking_diagnostics = []
    scoped_structure_gaps = (
        _domain_structure_gap_count(Path(structure_dir), Path(domain_scope_dir))
        if domain_scope_dir is not None
        else structure_counts["documents_without_structure"]
        + structure_counts["documents_without_embedded_fulltext"]
        + structure_counts.get("documents_requiring_structure_review", 0)
    )
    scoped_target_unresolved = None
    if "temporal_processing_scope" in checksums and provision_targets_dir is not None:
        processing = load_processing_scope(
            checksums["temporal_processing_scope"]["path"],
            catalog_sha256,
            checksums,
            provision_scope_producer_code_path=scope_producer,
        )
        scoped_target_unresolved = _unresolved_provision_target_count(
            Path(provision_targets_dir), processing["action_pairs"]
        )
    scoped_transition_blocked = None
    scoped_chain_review = None
    scoped_promoted_unresolved = None
    if domain_scope_dir is not None:
        if provision_targets_dir is not None:
            scoped_target_unresolved = _domain_unresolved_provision_target_count(
                Path(provision_targets_dir), Path(domain_scope_dir)
            )
        if transitions_dir is not None and reconstruction_dir is not None:
            scoped_transition_blocked = _domain_blocked_transition_count(
                Path(transitions_dir), Path(reconstruction_dir), Path(domain_scope_dir)
            )
        if (
            promotion_dir is not None
            and transitions_dir is not None
            and reconstruction_dir is not None
        ):
            scoped_chain_review = _domain_chain_review_count(
                Path(promotion_dir),
                Path(transitions_dir),
                Path(reconstruction_dir),
                Path(domain_scope_dir),
            )
        if reconstruction_dir is not None:
            scoped_promoted_unresolved = _domain_promoted_unresolved_count(
                Path(domain_scope_dir), Path(reconstruction_dir)
            )
    blockers = [
        {
            "code": "IDENTITY_CONFLICTS",
            "count": identity_counts["identity_conflicts"],
            "source_output": {
                "path": (directories["identity"] / "identity_conflicts.jsonl").as_posix(),
                "sha256": checksums["identity_conflicts"],
            },
            "next_step": "Adjudicate document aliases; never merge candidate groups automatically.",
        },
        {
            "code": "STRUCTURE_GAPS",
            "count": scoped_structure_gaps,
            "source_output": {
                "path": (directories["structure"] / "document_parse_status.jsonl").as_posix(),
                "sha256": checksums["structure_status"],
            },
            "next_step": "Review original/PDF/OCR fallback before using the document in structural gold.",
        },
        {
            "code": "UNRESOLVED_RELATION_ENDPOINTS",
            "count": unresolved_relation_endpoints,
            "source_output": endpoint_source_output,
            "next_step": "Acquire or adjudicate unresolved endpoints that touch the labor-domain snapshot.",
        },
    ]
    if adjudication_counts is None:
        blockers.extend(
            [
                {
                    "code": "UNADJUDICATED_ACTION_CANDIDATES",
                    "count": sum(legal_counts["action_candidates"].values()),
                    "next_step": "Review action type, target, affected span and legal basis source span.",
                },
                {
                    "code": "UNADJUDICATED_EFFECTIVITY_CANDIDATES",
                    "count": legal_counts["effectivity_candidates"],
                    "next_step": "Confirm legal basis and interval bounds; never use a candidate date as valid_from/valid_to.",
                },
                {
                    "code": "ACTION_TARGETS_NEED_REVIEW",
                    "count": target_counts["action_candidates"],
                    "next_step": "Resolve only with legal source spans and record an adjudication decision.",
                },
            ]
        )
    else:
        blockers.extend(
            [
                {
                    "code": "ADJUDICATION_NEEDS_SOURCE",
                    "count": adjudication_counts["decisions"].get("NEEDS_SOURCE", 0),
                    "next_step": "Acquire direct official evidence; do not promote bootstrap-derived assertions.",
                },
                {
                    "code": "ADJUDICATION_CONFLICTS",
                    "count": adjudication_counts["decisions"].get("CONFLICT", 0),
                    "next_step": "Resolve conflicts manually against official source spans.",
                },
                {
                    "code": "ADJUDICATIONS_BLOCKED_FROM_NORMATIVE_GOLD",
                    "count": sum(adjudication_counts["decisions"].values()),
                    "next_step": (
                        "Build and reconcile provision versions, effectivity intervals and graph edges; "
                        "review decisions alone are not normative or benchmark gold."
                    ),
                },
            ]
        )
    scoped_effectivity_end_unknown = None
    if reconstruction_run is not None and reconstruction_dir is not None:
        reconstruction_counts = reconstruction_run["counts"]
        effectivity_end_unknown = reconstruction_counts.get(
            "effectivity_intervals:PARTIAL_START_VERIFIED_END_UNKNOWN", 0
        )
        if domain_scope_dir is not None:
            scoped_effectivity_end_unknown = _domain_effectivity_end_unknown_count(
                Path(reconstruction_dir), Path(domain_scope_dir)
            )
        else:
            scoped_effectivity_end_unknown = effectivity_end_unknown
        blockers.extend(
            [
                {
                    "code": "RECONSTRUCTION_EFFECTIVITY_START_UNKNOWN",
                    "count": reconstruction_counts.get("effectivity_intervals:UNKNOWN", 0),
                    "next_step": "Verify a direct official start bound before temporal use.",
                },
                {
                    "code": "RECONSTRUCTION_EFFECTIVITY_END_UNKNOWN",
                    "count": scoped_effectivity_end_unknown,
                    "next_step": "Resolve direct end bounds for labor-domain provisions; UNKNOWN is not open-ended.",
                },
            ]
        )
    if provision_targets_run is not None and provision_targets_dir is not None:
        blockers.append(
            {
                "code": "ACTION_PROVISION_TARGETS_UNRESOLVED",
                "count": (
                    scoped_target_unresolved
                    if scoped_target_unresolved is not None
                    else _unresolved_provision_target_count(Path(provision_targets_dir))
                ),
                "next_step": (
                    "Review only unresolved or ambiguous structural paths; exact candidates still "
                    "require predecessor/successor content and temporal bounds before promotion."
                ),
            }
        )
    chain_ready = 0
    promotion_fields = {
        "verified_normative_versions": (
            reconstruction_run.get("verified_normative_versions", 0) if reconstruction_run else 0
        ),
        "verified_effectivity_intervals": (
            reconstruction_run.get("verified_effectivity_intervals", 0) if reconstruction_run else 0
        ),
        "verified_graph_edges": (
            reconstruction_run.get("verified_graph_edges", 0) if reconstruction_run else 0
        ),
    }
    if transitions_run is not None:
        transition_counts = transitions_run["counts"]
        chain_ready = transition_counts.get("chain_status:CHAIN_READY_REPLACEMENT", 0) + (
            transition_counts.get("chain_status:CHAIN_READY_REPEAL", 0)
            + transition_counts.get("chain_status:CHAIN_READY_ADDITION", 0)
        )
        blockers.extend(
            [
                {
                    "code": "VERSION_TRANSITION_CANDIDATES_BLOCKED",
                    "count": (
                        scoped_transition_blocked
                        if scoped_transition_blocked is not None
                        else _blocked_transition_count(transition_counts)
                    ),
                    "next_step": (
                        "Resolve missing base content/intervals, action dates, duplicate-date actions "
                        "and partial structural edits before chaining later versions."
                    ),
                },
            ]
        )
        if promotion_run is None:
            blockers.append(
                {
                    "code": "CHAIN_READY_TRANSITIONS_NOT_PROMOTED",
                    "count": chain_ready,
                    "next_step": (
                        "Review action-specific effectivity and completeness, then materialize verified "
                        "versions and half-open intervals; candidates remain non-normative."
                    ),
                }
            )
        else:
            promotion_fields, promotion_blockers = _promotion_report_fields(
                promotion_run, chain_ready
            )
            if scoped_chain_review is not None:
                for item in promotion_blockers:
                    if item["code"] == "CHAIN_READY_TRANSITIONS_NEED_REVIEW":
                        item["count"] = scoped_chain_review
            blockers.extend(promotion_blockers)
    domain_fields = {
        "labor_domain_eligible_transitions": 0,
        "labor_domain_deferred_boundary_transitions": 0,
        "labor_domain_eligible_provisions": 0,
        "domain_normative_versions": 0,
        "domain_effectivity_intervals": 0,
        "domain_graph_edges": 0,
    }
    if domain_scope_run is not None and promotion_run is not None:
        blockers = [
            item
            for item in blockers
            if item["code"] != "PROMOTED_TRANSITIONS_BLOCKED_FROM_NORMATIVE_GOLD"
        ]
        domain_fields, domain_blockers = _domain_report_fields(
            domain_scope_run,
            promotion_run["counts"]["normative_legislative_actions"],
        )
        if scoped_promoted_unresolved is not None:
            for item in domain_blockers:
                if item["code"] == "PROMOTED_TRANSITIONS_DOMAIN_UNRESOLVED":
                    item["count"] = scoped_promoted_unresolved
        blockers.extend(domain_blockers)
    domain_relation_fields = {
        "domain_relation_candidates_reviewed": 0,
        "domain_relation_decisions_source_verified": 0,
        "domain_source_verified_relations": 0,
        "domain_priority_boundary_relations_source_verified": 0,
        "domain_priority_boundary_relations_unresolved": 0,
        "domain_deferred_transition_relation_paths_verified": 0,
        "domain_deferred_transition_relations_with_metadata": 0,
        "domain_deferred_transition_relations_action_only": 0,
    }
    if domain_relation_run is not None:
        domain_relation_fields, domain_relation_blockers = _domain_relation_report_fields(
            domain_relation_run
        )
        if domain_relation_fields[
            "domain_deferred_transition_relation_paths_verified"
        ] == domain_fields.get("labor_domain_deferred_boundary_transitions"):
            blockers = [
                item for item in blockers if item["code"] != "DOMAIN_BOUNDARY_TRANSITIONS_DEFERRED"
            ]
        blockers.extend(domain_relation_blockers)
    boundary_fields = {
        "labor_domain_boundary_transitions_materialized": 0,
        "domain_boundary_new_documents": 0,
        "domain_boundary_reused_documents": 0,
        "domain_boundary_new_provisions": 0,
        "domain_boundary_reused_provisions": 0,
        "domain_boundary_temporal_query_eligible_intervals": 0,
        "domain_boundary_temporal_unresolved_intervals": 0,
        "domain_boundary_temporal_official_document_expiry_intervals": 0,
        "domain_boundary_temporal_reviewed_source_replacement_intervals": 0,
        "domain_boundary_temporal_partial_expiry_unresolved": 0,
        "domain_boundary_temporal_partial_expiry_later_action_mapping_unresolved": 0,
        "domain_boundary_temporal_partial_expiry_no_mapped_later_action": 0,
        "domain_boundary_temporal_current_without_later_end": 0,
        "domain_boundary_temporal_full_expiry_date_missing": 0,
        "domain_boundary_temporal_review_documents": 0,
        "domain_boundary_temporal_reviewed_unknown": 0,
        "domain_boundary_temporal_unreviewed": 0,
        "domain_temporal_total": 0,
        "domain_temporal_query_eligible": 0,
        "domain_temporal_unknown": 0,
        "domain_temporal_reviewed_unknown": 0,
        "domain_temporal_unreviewed": 0,
        "domain_temporal_serious_conflicts": 0,
    }
    if domain_boundary_run is not None:
        boundary_counts = domain_boundary_run["counts"]
        materialized = boundary_counts["boundary_normative_legislative_actions"]
        if materialized != domain_fields["labor_domain_deferred_boundary_transitions"] or (
            materialized
            != domain_relation_fields["domain_deferred_transition_relation_paths_verified"]
        ):
            raise ReconciliationGateError(
                "domain boundary promotion does not cover the verified deferred transitions"
            )
        bounded = boundary_counts.get("boundary_temporal:VERIFIED_BOUNDED", 0)
        temporal_unresolved = boundary_counts.get("boundary_temporal:UNKNOWN_END_BOUND", 0)
        boundary_fields = {
            "labor_domain_boundary_transitions_materialized": materialized,
            "domain_boundary_new_documents": boundary_counts["boundary_domain_documents"],
            "domain_boundary_reused_documents": boundary_counts[
                "boundary_existing_documents_reused"
            ],
            "domain_boundary_new_provisions": boundary_counts[
                "boundary_provision_domain_decisions"
            ],
            "domain_boundary_reused_provisions": boundary_counts[
                "boundary_existing_provisions_reused"
            ],
            "domain_boundary_temporal_query_eligible_intervals": bounded,
            "domain_boundary_temporal_unresolved_intervals": temporal_unresolved,
            "domain_boundary_temporal_official_document_expiry_intervals": boundary_counts.get(
                "boundary_temporal_official_document_expiry", 0
            ),
            "domain_boundary_temporal_reviewed_source_replacement_intervals": (
                boundary_counts.get("boundary_temporal_reviewed_source_replacement", 0)
            ),
            "domain_boundary_temporal_partial_expiry_unresolved": (
                boundary_counts.get(
                    "boundary_temporal_review:PARTIAL_EXPIRY_LATER_ACTION_MAPPING_UNRESOLVED",
                    0,
                )
                + boundary_counts.get(
                    "boundary_temporal_review:PARTIAL_EXPIRY_NO_MAPPED_LATER_PROVISION_ACTION",
                    0,
                )
            ),
            "domain_boundary_temporal_partial_expiry_later_action_mapping_unresolved": (
                boundary_counts.get(
                    "boundary_temporal_review:PARTIAL_EXPIRY_LATER_ACTION_MAPPING_UNRESOLVED",
                    0,
                )
            ),
            "domain_boundary_temporal_partial_expiry_no_mapped_later_action": (
                boundary_counts.get(
                    "boundary_temporal_review:PARTIAL_EXPIRY_NO_MAPPED_LATER_PROVISION_ACTION",
                    0,
                )
            ),
            "domain_boundary_temporal_current_without_later_end": boundary_counts.get(
                "boundary_temporal_review:CURRENT_NO_LATER_END_ASSERTION", 0
            ),
            "domain_boundary_temporal_full_expiry_date_missing": boundary_counts.get(
                "boundary_temporal_review:FULL_EXPIRY_DATE_MISSING", 0
            ),
            "domain_boundary_temporal_review_documents": boundary_counts[
                "boundary_temporal_review_documents"
            ],
            "domain_boundary_temporal_reviewed_unknown": boundary_counts.get(
                "boundary_temporal_reviewed_unknown", 0
            ),
            "domain_boundary_temporal_unreviewed": boundary_counts.get(
                "boundary_temporal_unreviewed", 0
            ),
            "domain_temporal_total": boundary_counts["domain_temporal_effectivity_intervals"],
            "domain_temporal_query_eligible": boundary_counts["domain_temporal_query_eligible"],
            "domain_temporal_unknown": boundary_counts.get("domain_temporal:UNKNOWN_END_BOUND", 0),
            "domain_temporal_reviewed_unknown": boundary_counts.get(
                "domain_temporal_reviewed_unknown", 0
            ),
            "domain_temporal_unreviewed": boundary_counts.get("domain_temporal_unreviewed", 0),
            "domain_temporal_serious_conflicts": boundary_counts.get(
                "domain_temporal_review:DOCUMENT_EXPIRY_DATE_NOT_AFTER_VERSION_START", 0
            ),
        }
        domain_fields |= {
            "domain_scope_labor_domain_eligible_transitions": domain_fields[
                "labor_domain_eligible_transitions"
            ],
            "domain_scope_normative_versions": domain_fields["domain_normative_versions"],
            "domain_scope_effectivity_intervals": domain_fields["domain_effectivity_intervals"],
            "domain_scope_graph_edges": domain_fields["domain_graph_edges"],
            "labor_domain_eligible_transitions": domain_fields["labor_domain_eligible_transitions"]
            + materialized,
            "labor_domain_deferred_boundary_transitions": 0,
            "labor_domain_eligible_provisions": domain_fields["labor_domain_eligible_provisions"]
            + boundary_counts["boundary_provision_domain_decisions"],
            "domain_normative_versions": domain_fields["domain_normative_versions"]
            + boundary_counts["boundary_normative_provision_versions"],
            "domain_effectivity_intervals": domain_fields["domain_effectivity_intervals"]
            + boundary_counts["boundary_normative_effectivity_intervals"],
            "domain_graph_edges": domain_fields["domain_graph_edges"] + materialized,
        }
        blockers = [
            item
            for item in blockers
            if item["code"]
            not in {
                "DOMAIN_BOUNDARY_TRANSITIONS_DEFERRED",
                "DOMAIN_BOUNDARY_TRANSITIONS_RELATION_VERIFIED_NOT_MATERIALIZED",
            }
        ]
        for item in blockers:
            if item["code"] == "DOMAIN_ELIGIBLE_TRANSITIONS_BLOCKED_FROM_NORMATIVE_GOLD":
                item["count"] = domain_fields["labor_domain_eligible_transitions"]
        blockers.append(
            {
                "code": "DOMAIN_TEMPORAL_END_BOUNDS_UNKNOWN",
                "count": boundary_counts.get("domain_temporal:UNKNOWN_END_BOUND", 0),
                "next_step": (
                    "Resolve direct repeal, replacement, suspension or resumption bounds; these "
                    "versions remain excluded from temporal retrieval and benchmark gold."
                ),
            }
        )
        blockers.append(
            {
                "code": "DOMAIN_TEMPORAL_SOURCE_CONFLICT_REQUIRES_USER_REVIEW",
                "count": boundary_fields["domain_temporal_serious_conflicts"],
                "next_step": (
                    "Review official document expiry metadata against later amending actions; "
                    "the affected versions remain UNKNOWN meanwhile."
                ),
            }
        )
    relation_interval_fields = {
        "domain_relation_temporal_audited": 0,
        "domain_relation_temporal_action_only": 0,
        "domain_relations_with_source_version": 0,
        "domain_relations_without_source_version": 0,
        "domain_relation_temporal_known": 0,
        "domain_relation_temporal_conflict": 0,
        "domain_relation_temporal_reviewed_unknown": 0,
        "domain_relation_temporal_unreviewed": 0,
        "domain_relation_normative_graph_eligible": 0,
        "details_or_guides_review_batch_total": 0,
        "details_or_guides_review_batch_reviewed_or_verified": 0,
        "details_or_guides_review_batch_unreviewed": 0,
    }
    if relation_interval_run is not None:
        relation_interval_fields, relation_interval_blockers = _relation_interval_report_fields(
            relation_interval_run
        )
        blockers = [
            item
            for item in blockers
            if item["code"] != "DOMAIN_SOURCE_VERIFIED_RELATIONS_TEMPORAL_UNRESOLVED"
        ]
        blockers.extend(relation_interval_blockers)
        relation_action_only = relation_interval_fields["domain_relation_temporal_action_only"]
        blockers = [item for item in blockers if item["code"] != "DOMAIN_RELATION_ACTION_PATH_ONLY"]
        if relation_action_only:
            non_blocking_diagnostics.append(
                {
                    "code": "DOMAIN_RELATION_ACTION_PATH_ONLY",
                    "count": relation_action_only,
                    "reason": "Đã có action path đã xác minh; không cần materialize thêm relation edge.",
                }
            )
    blockers = [item for item in blockers if item["count"] > 0]
    source_findings = [item for item in blockers if item["code"] in _SOURCE_FINDING_CODES]
    hard_blockers = [item for item in blockers if item["code"] not in _SOURCE_FINDING_CODES]
    if bootstrap_scope_candidates:
        non_blocking_diagnostics.append(
            {
                "code": "BOOTSTRAP_SCOPE_SELECTION_CANDIDATES",
                "count": bootstrap_scope_candidates,
                "reason": "Ứng viên discovery; không chặn labor snapshot và không được dùng làm normative gold.",
            }
        )
    structure_gap_total = (
        structure_counts["documents_without_structure"]
        + structure_counts["documents_without_embedded_fulltext"]
        + structure_counts.get("documents_requiring_structure_review", 0)
    )
    if structure_gap_total > scoped_structure_gaps:
        non_blocking_diagnostics.append(
            {
                "code": "OUT_OF_SCOPE_STRUCTURE_GAPS",
                "count": structure_gap_total - scoped_structure_gaps,
                "reason": "Không thuộc domain labor; không chặn labor snapshot.",
            }
        )
    if reconstruction_run is not None:
        relation_candidates = reconstruction_run["counts"].get("relations", 0)
        if relation_candidates:
            non_blocking_diagnostics.append(
                {
                    "code": "RECONSTRUCTION_RELATIONS_CANDIDATE_ONLY",
                    "count": relation_candidates,
                    "reason": "Giữ ở corpus tổng; labor graph dùng tập relation đã xác minh nguồn và temporal gate.",
                }
            )
    if reconstruction_run is not None and scoped_effectivity_end_unknown is not None:
        full_effectivity_end_unknown = reconstruction_run["counts"].get(
            "effectivity_intervals:PARTIAL_START_VERIFIED_END_UNKNOWN", 0
        )
        if full_effectivity_end_unknown > scoped_effectivity_end_unknown:
            non_blocking_diagnostics.append(
                {
                    "code": "OUT_OF_SCOPE_EFFECTIVITY_END_UNKNOWN",
                    "count": full_effectivity_end_unknown - scoped_effectivity_end_unknown,
                    "reason": "Không chặn labor snapshot; vẫn giữ UNKNOWN trong corpus tổng.",
                }
            )
    review_resolution_sha256 = None
    resolution_run: dict[str, Any] | None = None
    if review_resolution_path is not None:
        review_resolution_path = Path(review_resolution_path)
        resolution_run = _run(review_resolution_path.parent, "review resolution")
        resolution_hash = resolution_run.get("output_sha256", {}).get(review_resolution_path.name)
        resolution_counts = resolution_run.get("counts", {})
        if (
            resolution_run.get("status") != "SUCCEEDED"
            or resolution_run.get("snapshot_cutoff") != catalog["snapshot_cutoff"]
            or resolution_run.get("catalog_sha256") != catalog_sha256
            or any(
                resolution_counts.get(field) != 0
                for field in ("pending_cases", "unresolved_disagreements", "expansion_required")
            )
            or not isinstance(resolution_hash, str)
            or not review_resolution_path.is_file()
            or _sha256(review_resolution_path) != resolution_hash
        ):
            raise ReconciliationGateError(
                "review resolution chưa hoàn tất hoặc khác snapshot/catalog hiện hành"
            )
        review_resolution_sha256 = resolution_hash
    report = {
        "schema_version": 2,
        "reconciliation_gate_run_id": str(uuid.uuid4()),
        "snapshot_cutoff": catalog["snapshot_cutoff"],
        "catalog_path": Path(catalog_path).as_posix(),
        "catalog_sha256": catalog_sha256,
        "status": "CONTENT_VALIDATED" if not hard_blockers else "BLOCKED_FOR_RECONCILIATION",
        "closure_status": ("CONTENT_CLOSED" if not hard_blockers else "HARD_BLOCKED"),
        "qc_policy_revision": "CORPUS_INTEGRITY_NO_MANUAL_REVIEW_V1",
        "corpus_manual_review_required": False,
        "benchmark_gold_authorized": False,
        "automatic_full_stratum_review": False,
        **promotion_fields,
        **domain_fields,
        **domain_relation_fields,
        **boundary_fields,
        **relation_interval_fields,
        "inputs": {
            label: {
                "path": directory.as_posix(),
                "run_id": runs[label].get(
                    {
                        "identity": "identity_run_id",
                        "structure": "structure_run_id",
                        "relations": "relation_candidates_run_id",
                        "legal_candidates": "legal_candidates_run_id",
                        "action_targets": "action_targets_run_id",
                    }[label]
                ),
            }
            for label, directory in directories.items()
        },
        "output_sha256": checksums,
        "counts": {
            "bootstrap_scope_selection_candidates": bootstrap_scope_candidates,
            "identity": identity_counts,
            "structure": structure_counts,
            "relations": relation_counts,
            "legal_candidates": legal_counts,
            "action_targets": target_counts,
            "adjudication": adjudication_counts,
            "reconstruction": reconstruction_run.get("counts") if reconstruction_run else None,
            "provision_targets": (
                provision_targets_run.get("counts") if provision_targets_run else None
            ),
            "transitions": transitions_run.get("counts") if transitions_run else None,
            "promotion": promotion_run.get("counts") if promotion_run else None,
            "domain_scope": domain_scope_run.get("counts") if domain_scope_run else None,
            "domain_relations": (
                domain_relation_run.get("counts") if domain_relation_run else None
            ),
            "domain_boundary": (domain_boundary_run.get("counts") if domain_boundary_run else None),
            "relation_intervals": (
                relation_interval_run.get("counts") if relation_interval_run else None
            ),
        },
        "blockers": hard_blockers,
        "hard_blockers": hard_blockers,
        "source_findings": normalize_source_findings(source_findings),
        "non_blocking_diagnostics": non_blocking_diagnostics,
        "generated_at": _utc_now(),
    }
    if adjudication_dir is not None:
        report["inputs"]["adjudication"] = {
            "path": Path(adjudication_dir).as_posix(),
            "run_id": _run(Path(adjudication_dir), "adjudication queue").get(
                "adjudication_queue_run_id"
            ),
        }
    if reconstruction_dir is not None and reconstruction_run is not None:
        report["inputs"]["reconstruction"] = {
            "path": Path(reconstruction_dir).as_posix(),
            "run_id": reconstruction_run.get("reconstruction_run_id"),
        }
    if provision_targets_dir is not None and provision_targets_run is not None:
        report["inputs"]["provision_targets"] = {
            "path": Path(provision_targets_dir).as_posix(),
            "run_id": provision_targets_run.get("provision_targets_run_id"),
        }
    if transitions_dir is not None and transitions_run is not None:
        report["inputs"]["transitions"] = {
            "path": Path(transitions_dir).as_posix(),
            "run_id": transitions_run.get("transition_candidates_run_id"),
        }
    if promotion_dir is not None and promotion_run is not None:
        report["inputs"]["promotion"] = {
            "path": Path(promotion_dir).as_posix(),
            "run_id": promotion_run.get("transition_promotion_run_id"),
        }
    if domain_scope_dir is not None and domain_scope_run is not None:
        report["inputs"]["domain_scope"] = {
            "path": Path(domain_scope_dir).as_posix(),
            "run_id": domain_scope_run.get("domain_scope_run_id"),
        }
    if domain_relation_review_dir is not None and domain_relation_run is not None:
        report["inputs"]["domain_relations"] = {
            "path": Path(domain_relation_review_dir).as_posix(),
            "run_id": domain_relation_run.get("domain_relation_review_run_id"),
        }
    if domain_boundary_dir is not None and domain_boundary_run is not None:
        report["inputs"]["domain_boundary"] = {
            "path": Path(domain_boundary_dir).as_posix(),
            "run_id": domain_boundary_run.get("domain_boundary_promotion_run_id"),
        }
    if relation_intervals_dir is not None and relation_interval_run is not None:
        report["inputs"]["relation_intervals"] = {
            "path": Path(relation_intervals_dir).as_posix(),
            "run_id": relation_interval_run.get("relation_interval_run_id"),
        }
    if vbpl_dir is not None and vbpl_run is not None:
        report["inputs"]["vbpl"] = {
            "path": Path(vbpl_dir).as_posix(),
            "run_id": vbpl_run.get("extraction_run_id"),
        }
    if domain_boundary_temporal_decisions is not None:
        report["inputs"]["domain_boundary_temporal_decisions"] = {
            "path": Path(domain_boundary_temporal_decisions).as_posix(),
            "sha256": _sha256(Path(domain_boundary_temporal_decisions)),
        }
    if source_manifest_path is not None:
        report["inputs"]["source_manifest"] = {
            "path": Path(source_manifest_path).as_posix(),
            "sha256": _sha256(Path(source_manifest_path)),
        }
    if domain_relation_decisions_path is not None:
        report["inputs"]["domain_relation_review_decisions"] = {
            "path": Path(domain_relation_decisions_path).as_posix(),
            "sha256": _sha256(Path(domain_relation_decisions_path)),
        }
    if relation_temporal_reviews_path is not None:
        report["inputs"]["relation_temporal_reviews"] = {
            "path": Path(relation_temporal_reviews_path).as_posix(),
            "sha256": _sha256(Path(relation_temporal_reviews_path)),
        }
    if source_coverage_dir is not None:
        source_coverage_directory = Path(source_coverage_dir)
        source_coverage_run = _run(source_coverage_directory, "source coverage")
        report["inputs"]["source_coverage"] = {
            "path": source_coverage_directory.as_posix(),
            "run_id": source_coverage_run.get("source_coverage_run_id"),
        }
    if acceptance_questions_input is not None:
        report["inputs"]["offline_acceptance_questions"] = acceptance_questions_input
    if adjudication_producer_code_path is not None:
        report["inputs"]["adjudication_producer_code"] = {
            "path": str(adjudication_producer_code_path),
            "sha256": _sha256(Path(adjudication_producer_code_path)),
        }
    if review_resolution_path is not None and resolution_run is not None:
        report["inputs"]["review_resolution"] = {
            "path": review_resolution_path.as_posix(),
            "sha256": review_resolution_sha256,
        }
        # Hoàn tất packet không phải chứng nhận upstream hoặc normative snapshot.
        report["manual_review_complete"] = True
        report["qc_diagnostics"] = resolution_run.get("qc_diagnostics", [])
        try:
            from labor_law_rag.temporal.normative_closure import (
                _read_jsonl,
                _verify_resolution_evidence,
                _verify_review_resolution,
                verify_review_decisions_applied,
            )

            root = project_root
            resolution_rows = _read_jsonl(review_resolution_path, "review resolution")
            _verify_review_resolution(root, resolution_run, review_resolution_path, resolution_rows)
            manifest_input = report["inputs"].get("source_manifest")
            if not isinstance(manifest_input, dict) or not isinstance(
                manifest_input.get("path"), str
            ):
                raise ReconciliationGateError("post-review gate thiếu source manifest")
            manifest_path = Path(manifest_input["path"])
            if not manifest_path.is_absolute():
                manifest_path = root / manifest_path
            _verify_resolution_evidence(root, resolution_rows, manifest_path.resolve())
            report["review_decision_application"] = {
                "status": "APPLIED",
                **verify_review_decisions_applied(root, report, resolution_rows, None),
            }
        except (OSError, ValueError, KeyError) as error:
            blocker = {
                "code": "REVIEW_RESOLUTION_APPLICATION_BLOCKED",
                "count": 1,
                "reason": str(error),
            }
            report["review_decision_application"] = {
                "status": "BLOCKED",
                "reason": str(error),
            }
            report["status"] = "BLOCKED_FOR_RECONCILIATION"
            report["closure_status"] = "HARD_BLOCKED"
            report["hard_blockers"].append(blocker)
    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    if output_path.is_file():
        try:
            existing = json.loads(output_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as error:
            raise ReconciliationGateError(
                f"gate output đã tồn tại và không đọc được; dùng output path mới: {output_path}"
            ) from error
        if isinstance(existing, dict) and _semantic_gate(existing) == _semantic_gate(report):
            return existing
        raise ReconciliationGateError(
            f"gate output đã khóa với payload khác; dùng output path mới: {output_path}"
        )
    with tempfile.NamedTemporaryFile(
        "w", encoding="utf-8", dir=output_path.parent, delete=False
    ) as file:
        json.dump(report, file, ensure_ascii=False, indent=2)
        file.write("\n")
        file.flush()
        os.fsync(file.fileno())
        temporary_path = Path(file.name)
    temporary_path.replace(output_path)
    return report


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("catalog")
    parser.add_argument("identity_dir")
    parser.add_argument("structure_dir")
    parser.add_argument("relations_dir")
    parser.add_argument("legal_candidates_dir")
    parser.add_argument("action_targets_dir")
    parser.add_argument("output")
    parser.add_argument("--adjudication-dir")
    parser.add_argument("--reconstruction-dir")
    parser.add_argument("--provision-targets-dir")
    parser.add_argument("--transitions-dir")
    parser.add_argument("--promotion-dir")
    parser.add_argument("--domain-scope-dir")
    parser.add_argument("--domain-relation-review-dir")
    parser.add_argument("--domain-boundary-dir")
    parser.add_argument("--vbpl-dir")
    parser.add_argument("--domain-boundary-temporal-decisions")
    parser.add_argument("--source-manifest")
    parser.add_argument("--domain-relation-decisions")
    parser.add_argument("--relation-intervals-dir")
    parser.add_argument("--relation-temporal-reviews")
    parser.add_argument("--review-resolution")
    parser.add_argument("--project-root", default=".")
    parser.add_argument("--source-coverage-dir")
    parser.add_argument("--offline-acceptance-questions")
    parser.add_argument("--adjudication-producer-code")
    args = parser.parse_args(argv)
    try:
        result = reconciliation_gate(
            args.catalog,
            args.identity_dir,
            args.structure_dir,
            args.relations_dir,
            args.legal_candidates_dir,
            args.action_targets_dir,
            args.output,
            args.adjudication_dir,
            args.reconstruction_dir,
            args.provision_targets_dir,
            args.transitions_dir,
            args.promotion_dir,
            args.domain_scope_dir,
            args.domain_relation_review_dir,
            args.domain_boundary_dir,
            args.vbpl_dir,
            args.domain_boundary_temporal_decisions,
            args.source_manifest,
            args.domain_relation_decisions,
            args.relation_intervals_dir,
            args.relation_temporal_reviews,
            args.review_resolution,
            args.project_root,
            args.source_coverage_dir,
            args.offline_acceptance_questions,
            args.adjudication_producer_code,
        )
    except (OSError, ValueError) as error:
        parser.exit(1, f"error: {error}\n")
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
