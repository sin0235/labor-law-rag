"""Đánh giá applicability theo issue từ căn cứ nguồn/metadata và policy tùy chọn."""

from __future__ import annotations

import math
import re
from datetime import datetime
from typing import NoReturn

from labor_law_rag.temporal import eligibility as _eligibility

_SHA256 = re.compile(r"^[0-9a-f]{64}$")
_RULE_ENVELOPE_FIELDS = {
    "schema_version",
    "namespace",
    "snapshot_cutoff",
    "logical_units_sha256",
    "policies",
}
_POLICY_FIELDS = {
    "policy_id",
    "source_entity_id",
    "verification_status",
    "reviewer",
    "decided_at",
    "coverage",
    "ordinary_conditions",
    "transitions",
    "source_spans",
}
_COVERAGE_FIELDS = {"start", "end", "transition_review"}
_COVERAGE_OPTIONAL_FIELDS = {"effectivity_review"}
_PREDICATE_FIELDS = {"fact_type", "value_type", "operator", "value"}
_BRANCH_FIELDS = {"rule_version_id", "outcome", "legal_interval", "conditions"}
_POLICY_STATUSES = {"VERIFIED", "CANDIDATE", "UNKNOWN", "CONFLICT", "REJECTED"}
_VALUE_TYPES = {"DATE", "NUMBER", "STRING", "BOOLEAN"}
_OPERATORS = {"EQ", "IN", "LT", "LE", "GT", "GE"}


class ApplicabilityError(_eligibility.QueryEligibilityError):
    """Lỗi schema hoặc liên kết hash/provenance của policy Applicability."""


def _fail(message: str) -> NoReturn:
    raise ApplicabilityError(message)


def _string(value: object, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        _fail(f"{field} must be a non-empty string")
    return value


def _date(value: object, field: str) -> str:
    try:
        return _eligibility._iso_date(value, field)
    except _eligibility.QueryEligibilityError as error:
        raise ApplicabilityError(str(error)) from error


def _fact_value(value: object, value_type: str, field: str) -> object:
    if value_type == "DATE":
        return _date(value, field)
    if value_type == "NUMBER":
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            _fail(f"{field} must be a finite NUMBER")
        if isinstance(value, float) and not math.isfinite(value):
            _fail(f"{field} must be a finite NUMBER")
        return value
    if value_type == "STRING":
        return _string(value, field)
    if type(value) is not bool:
        _fail(f"{field} must be a BOOLEAN")
    return value


def _predicates(value: object, field: str) -> list[dict]:
    if not isinstance(value, list):
        _fail(f"{field} must be a list")
    result = []
    for index, raw in enumerate(value):
        name = f"{field}[{index}]"
        if not isinstance(raw, dict) or set(raw) != _PREDICATE_FIELDS:
            _fail(f"{name} has an invalid schema")
        fact_type = _string(raw.get("fact_type"), f"{name}.fact_type")
        value_type = raw.get("value_type")
        operator = raw.get("operator")
        if (
            not isinstance(value_type, str)
            or value_type not in _VALUE_TYPES
            or not isinstance(operator, str)
            or operator not in _OPERATORS
        ):
            _fail(f"{name} has an unsupported value_type or operator")
        if value_type in {"STRING", "BOOLEAN"} and operator not in {"EQ", "IN"}:
            _fail(f"{name} uses an unsupported operator for {value_type}")
        expected = raw["value"]
        if operator == "IN":
            if not isinstance(expected, list) or not expected:
                _fail(f"{name}.value must be a non-empty list for IN")
            expected = [
                _fact_value(item, value_type, f"{name}.value[{item_index}]")
                for item_index, item in enumerate(expected)
            ]
        else:
            expected = _fact_value(expected, value_type, f"{name}.value")
        result.append(
            {
                "fact_type": fact_type,
                "value_type": value_type,
                "operator": operator,
                "value": expected,
            }
        )
    return result


def _timestamp(value: object, field: str) -> str:
    value = _string(value, field)
    if not re.search(r"(?:Z|[+-]\d{2}:\d{2})$", value):
        _fail(f"{field} must include an ISO timezone")
    try:
        parsed = datetime.fromisoformat(value[:-1] + "+00:00" if value.endswith("Z") else value)
    except ValueError as error:
        raise ApplicabilityError(f"{field} is not a valid ISO timestamp") from error
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        _fail(f"{field} must include an ISO timezone")
    return value


def _rules(
    value: dict | None,
    *,
    snapshot_cutoff: str,
    units_sha256: str,
    units_by_entity: dict[str, dict],
) -> tuple[dict[str, dict], str | None]:
    if value is None:
        return {}, None
    if not isinstance(value, dict) or set(value) != _RULE_ENVELOPE_FIELDS:
        _fail("applicability_rules has an invalid envelope schema")
    if (
        type(value.get("schema_version")) is not int
        or value["schema_version"] != 1
        or value.get("namespace") != "expand"
        or value.get("snapshot_cutoff") != snapshot_cutoff
        or value.get("logical_units_sha256") != units_sha256
    ):
        _fail("applicability_rules do not match namespace, snapshot, or logical unit hash")
    policies = value.get("policies")
    if not isinstance(policies, list):
        _fail("applicability_rules.policies must be a list")

    index: dict[str, dict] = {}
    policy_ids = set()
    for policy_index, raw in enumerate(policies):
        name = f"applicability_rules.policies[{policy_index}]"
        if not isinstance(raw, dict) or set(raw) != _POLICY_FIELDS:
            _fail(f"{name} has an invalid schema")
        policy_id = _string(raw.get("policy_id"), f"{name}.policy_id")
        entity_id = _string(raw.get("source_entity_id"), f"{name}.source_entity_id")
        if policy_id in policy_ids or entity_id in index:
            _fail("applicability_rules contain duplicate policy_id or target")
        if entity_id not in units_by_entity:
            _fail(f"applicability policy references an unknown target: {entity_id}")
        policy_ids.add(policy_id)

        status = raw.get("verification_status")
        if not isinstance(status, str) or status not in _POLICY_STATUSES:
            _fail(f"{name}.verification_status is unsupported")
        reviewer = _string(raw.get("reviewer"), f"{name}.reviewer")
        decided_at = _timestamp(raw.get("decided_at"), f"{name}.decided_at")

        coverage = raw.get("coverage")
        if (
            not isinstance(coverage, dict)
            or not _COVERAGE_FIELDS <= set(coverage)
            or set(coverage) - _COVERAGE_FIELDS not in (set(), _COVERAGE_OPTIONAL_FIELDS)
        ):
            _fail(f"{name}.coverage has an invalid schema")
        start = _date(coverage.get("start"), f"{name}.coverage.start")
        end = _date(coverage.get("end"), f"{name}.coverage.end")
        transition_review = coverage.get("transition_review")
        effectivity_review = coverage.get("effectivity_review")
        if (
            not isinstance(transition_review, str)
            or transition_review not in {"COMPLETE", "UNKNOWN", "CONFLICT"}
            or "effectivity_review" in coverage
            and effectivity_review != "VERIFIED_QUERY_WINDOW"
            or start > end
        ):
            _fail(f"{name}.coverage has an invalid window or transition_review")
        if end > snapshot_cutoff:
            _fail(f"{name}.coverage ends after snapshot_cutoff")

        if effectivity_review == "VERIFIED_QUERY_WINDOW":
            temporal = units_by_entity[entity_id].get("temporal")
            interval = temporal.get("legal_interval") if isinstance(temporal, dict) else None
            if (
                not isinstance(interval, dict)
                or interval.get("start_bound_state") != "KNOWN"
                or interval.get("verification_status") == "CONFLICT"
                or interval.get("end_bound_state") == "CONFLICT"
            ):
                _fail(f"{name}.coverage effectivity claim conflicts with target interval")
            valid_from = _date(interval.get("valid_from"), f"{name}.target.valid_from")
            if start < valid_from:
                _fail(f"{name}.coverage effectivity window starts before target valid_from")

        ordinary = _predicates(raw.get("ordinary_conditions"), f"{name}.ordinary_conditions")
        transitions = raw.get("transitions")
        if not isinstance(transitions, list):
            _fail(f"{name}.transitions must be a list")
        branches = []
        for branch_index, branch in enumerate(transitions):
            branch_name = f"{name}.transitions[{branch_index}]"
            if not isinstance(branch, dict) or set(branch) != _BRANCH_FIELDS:
                _fail(f"{branch_name} has an invalid schema")
            rule_id = _string(branch.get("rule_version_id"), f"{branch_name}.rule_version_id")
            if rule_id not in units_by_entity:
                _fail(f"{branch_name} references an unknown rule version: {rule_id}")
            outcome = branch.get("outcome")
            if not isinstance(outcome, str) or outcome not in {"APPLY", "EXCLUDE"}:
                _fail(f"{branch_name}.outcome is unsupported")
            interval = branch.get("legal_interval")
            if not isinstance(interval, dict) or set(interval) != {"start", "end"}:
                _fail(f"{branch_name}.legal_interval has an invalid schema")
            branch_start = _date(interval.get("start"), f"{branch_name}.legal_interval.start")
            branch_end = _date(interval.get("end"), f"{branch_name}.legal_interval.end")
            if (
                branch_start > branch_end
                or branch_start < start
                or branch_end > end
                or branch_end > snapshot_cutoff
            ):
                _fail(f"{branch_name}.legal_interval is outside reviewed coverage")
            branches.append(
                {
                    "rule_version_id": rule_id,
                    "outcome": outcome,
                    "legal_interval": {"start": branch_start, "end": branch_end},
                    "conditions": _predicates(
                        branch.get("conditions"), f"{branch_name}.conditions"
                    ),
                }
            )

        try:
            proofs = _eligibility._proofs(raw.get("source_spans"), units_by_entity)
        except _eligibility.QueryEligibilityError as error:
            raise ApplicabilityError(str(error)) from error
        proof_entities = {proof["source_entity_id"] for proof in proofs}
        index[entity_id] = {
            "policy_id": policy_id,
            "source_entity_id": entity_id,
            "verification_status": status,
            "reviewer": reviewer,
            "decided_at": decided_at,
            "coverage": {
                "start": start,
                "end": end,
                "transition_review": transition_review,
                **(
                    {"effectivity_review": effectivity_review}
                    if effectivity_review is not None
                    else {}
                ),
            },
            "ordinary_conditions": ordinary,
            "transitions": branches,
            "source_spans": proofs,
            "proof_entities": proof_entities,
        }

    try:
        rules_hash = _eligibility.query_plan_sha256(value)
    except _eligibility.QueryEligibilityError as error:
        raise ApplicabilityError(str(error)) from error
    return index, rules_hash


def _and(statuses: list[str]) -> str:
    if "FALSE" in statuses:
        return "FALSE"
    if "UNKNOWN" in statuses:
        return "UNKNOWN"
    return "TRUE"


def _predicate(
    predicate: dict,
    issue: dict,
    facts_by_id: dict[str, dict],
) -> tuple[str, str | None, list[str]]:
    scoped_facts = [facts_by_id[fact_id] for fact_id in issue.get("case_fact_ids", [])]
    expected_type = predicate["fact_type"].casefold()
    matching = [
        fact
        for fact in scoped_facts
        if isinstance(fact.get("type"), str) and fact["type"].casefold() == expected_type
    ]
    if not matching:
        return "UNKNOWN", "MISSING_CASE_FACT", []

    ids = [fact["case_fact_id"] for fact in matching]
    values = []
    for fact in matching:
        try:
            values.append(
                _fact_value(fact.get("value"), predicate["value_type"], "case_fact.value")
            )
        except ApplicabilityError:
            return "UNKNOWN", "CASE_FACT_TYPE_MISMATCH", ids
    if any(
        value != values[0]
        or predicate["value_type"] != "NUMBER"
        and type(value) is not type(values[0])
        for value in values[1:]
    ):
        return "UNKNOWN", "AMBIGUOUS_CASE_FACT", ids

    actual = values[0]
    expected = predicate["value"]
    operator = predicate["operator"]
    if operator == "EQ":
        matched = actual == expected
    elif operator == "IN":
        matched = actual in expected
    elif operator == "LT":
        matched = actual < expected
    elif operator == "LE":
        matched = actual <= expected
    elif operator == "GT":
        matched = actual > expected
    else:
        matched = actual >= expected
    return ("TRUE" if matched else "FALSE"), None if matched else "PREDICATE_FALSE", ids


def _condition(
    predicates: list[dict],
    issue: dict,
    facts_by_id: dict[str, dict],
) -> tuple[str, str | None, list[str], list[dict]]:
    statuses = []
    reasons = []
    used_ids = []
    trace = []
    for predicate in predicates:
        status, reason, fact_ids = _predicate(predicate, issue, facts_by_id)
        statuses.append(status)
        if reason:
            reasons.append(reason)
        used_ids.extend(fact_ids)
        trace.append(
            {"fact_type": predicate["fact_type"], "status": status, "case_fact_ids": fact_ids}
        )
    status = _and(statuses)
    if status == "FALSE":
        reason = "PREDICATE_FALSE"
    elif status == "UNKNOWN":
        reason = next((item for item in reasons if item != "PREDICATE_FALSE"), "CONDITION_UNKNOWN")
    else:
        reason = None
    return status, reason, list(dict.fromkeys(used_ids)), trace


def _within_coverage(issue: dict, coverage: dict) -> tuple[bool, str | None]:
    if issue.get("legal_interval") is not None:
        start = issue["legal_interval"]["start"]
        end = issue["legal_interval"]["end"]
    elif issue.get("legal_as_of") is not None:
        start = end = issue["legal_as_of"]
    else:
        return False, "MISSING_LEGAL_TIME"
    if end > coverage["end"] or start < coverage["start"]:
        return False, "POLICY_OUTSIDE_REVIEWED_WINDOW"
    return True, None


def _target_reason(
    unit: dict,
    policy: dict,
    snapshot_cutoff: str,
    issue: dict,
) -> str | None:
    reviewed_window_candidate = _eligibility._reviewed_window_candidate(unit)
    temporal = unit.get("temporal")
    if isinstance(temporal, dict) and temporal.get("upstream_temporal_disabled") is True:
        return "NORMATIVE_RETRIEVAL_DISABLED"
    metadata_status = (
        _eligibility._official_status_at(unit, issue["legal_as_of"], snapshot_cutoff)[0]
        if issue.get("legal_interval") is None and isinstance(issue.get("legal_as_of"), str)
        else None
    )
    metadata_negative = metadata_status == "FALSE"
    if (
        (
            unit.get("normative_retrieval_eligible") is False
            or isinstance(unit.get("temporal"), dict)
            and unit["temporal"].get("normative_temporal_query_eligible") is False
        )
        and not reviewed_window_candidate
        and not metadata_negative
    ):
        return "NORMATIVE_RETRIEVAL_DISABLED"
    if (
        unit.get("unit_type") != "PROVISION_VERSION"
        or unit.get("source_entity_type") != "PROVISION_VERSION"
        or not _eligibility._verified_version_content(unit)
        or unit.get("normative_retrieval_eligible") is not True
        and not reviewed_window_candidate
        and not metadata_negative
        or not _eligibility._verified_provenance(unit)
    ):
        return "UNVERIFIED_TARGET"
    if unit["source_entity_id"] not in policy["proof_entities"]:
        return "MISSING_SOURCE_PROOF"
    _, bound_or_reason = _eligibility._effectivity(unit, snapshot_cutoff)
    if bound_or_reason == "UNKNOWN_EFFECTIVITY_BOUND" and metadata_negative:
        return None
    if (
        bound_or_reason == "UNKNOWN_EFFECTIVITY_BOUND"
        and reviewed_window_candidate
        and policy["coverage"].get("effectivity_review") == "VERIFIED_QUERY_WINDOW"
    ):
        return None
    if bound_or_reason == "UNKNOWN_EFFECTIVITY_BOUND":
        return "UNKNOWN_EFFECTIVITY_BOUND"
    return None


def _rule_ready(rule: dict, policy: dict) -> bool:
    return bool(
        rule.get("unit_type") == "PROVISION_VERSION"
        and rule.get("source_entity_type") == "PROVISION_VERSION"
        and _eligibility._verified_version_content(rule)
        and rule.get("normative_retrieval_eligible") is not False
        and not (
            isinstance(rule.get("temporal"), dict)
            and rule["temporal"].get("normative_temporal_query_eligible") is False
        )
        and _eligibility._verified_provenance(rule)
        and rule["source_entity_id"] in policy["proof_entities"]
    )


def _unknown(issue: dict, unit: dict, reason: str, *, basis: str) -> dict:
    return {
        "issue_id": issue["issue_id"],
        "source_entity_id": unit["source_entity_id"],
        "status": "UNKNOWN",
        "basis": basis,
        "time_basis": issue["time_basis"],
        "case_fact_ids": list(issue.get("time_basis_fact_ids", [])),
        "rule_version_ids": [],
        "source_spans": [],
        "reason_code": reason,
    }


def _evaluate_policy(
    issue: dict,
    target: dict,
    policy: dict,
    units_by_entity: dict[str, dict],
    facts_by_id: dict[str, dict],
    snapshot_cutoff: str,
) -> tuple[dict, dict]:
    basis = "HISTORY" if issue.get("legal_interval") is not None else "ORDINARY"
    used_ids = list(issue.get("time_basis_fact_ids", []))
    traces = []
    branch_traces = []
    reason = None
    status = "UNKNOWN"
    rule_ids = []

    def decision(decision_status: str, decision_basis: str, decision_reason: str) -> dict:
        row = {
            "issue_id": issue["issue_id"],
            "source_entity_id": target["source_entity_id"],
            "status": decision_status,
            "basis": decision_basis,
            "time_basis": issue["time_basis"],
            "case_fact_ids": list(dict.fromkeys(used_ids)),
            "rule_version_ids": rule_ids if decision_basis == "TRANSITION" else [],
            "source_spans": policy["source_spans"],
            "reason_code": decision_reason,
        }
        coverage = policy["coverage"]
        if (
            decision_status == "TRUE"
            and decision_basis in {"ORDINARY", "HISTORY"}
            and policy["verification_status"] == "VERIFIED"
            and coverage["transition_review"] == "COMPLETE"
            and coverage.get("effectivity_review") == "VERIFIED_QUERY_WINDOW"
            and target["source_entity_id"] in policy["proof_entities"]
            and _eligibility._reviewed_window_applies(target, issue, coverage)
        ):
            row["reviewed_coverage"] = {
                "policy_id": policy["policy_id"],
                "reviewer": policy["reviewer"],
                "decided_at": policy["decided_at"],
                **coverage,
            }
        return row

    if issue["time_basis"] == "UNRESOLVED":
        reason = "MISSING_LEGAL_TIME"
    else:
        covered, coverage_reason = _within_coverage(issue, policy["coverage"])
        if coverage_reason:
            reason = coverage_reason
        elif not covered:
            reason = "POLICY_OUTSIDE_REVIEWED_WINDOW"
        elif policy["coverage"]["transition_review"] == "CONFLICT":
            reason = "POLICY_COVERAGE_CONFLICT"
        elif policy["coverage"]["transition_review"] != "COMPLETE":
            reason = "POLICY_COVERAGE_INCOMPLETE"
        elif policy["verification_status"] != "VERIFIED":
            reason = "POLICY_NOT_VERIFIED"
        else:
            reason = _target_reason(target, policy, snapshot_cutoff, issue)
            if reason is None and any(
                branch["rule_version_id"] not in policy["proof_entities"]
                for branch in policy["transitions"]
            ):
                reason = "MISSING_RULE_SOURCE_PROOF"
            if reason is None and any(
                not _rule_ready(units_by_entity[branch["rule_version_id"]], policy)
                for branch in policy["transitions"]
            ):
                reason = "UNVERIFIED_RULE"
            if reason is None and basis != "HISTORY":
                for branch in policy["transitions"]:
                    branch_start = branch["legal_interval"]["start"]
                    branch_end = branch["legal_interval"]["end"]
                    if issue.get("legal_as_of") is None or not (
                        branch_start <= issue["legal_as_of"] <= branch_end
                    ):
                        branch_traces.append(
                            {
                                "rule_version_id": branch["rule_version_id"],
                                "outcome": branch["outcome"],
                                "status": "FALSE",
                                "reason_code": "NOT_IN_TRANSITION_WINDOW",
                                "case_fact_ids": [],
                                "predicates": [],
                            }
                        )
                        continue
                    branch_status, branch_reason, branch_ids, predicate_trace = _condition(
                        branch["conditions"], issue, facts_by_id
                    )
                    used_ids.extend(branch_ids)
                    branch_traces.append(
                        {
                            "rule_version_id": branch["rule_version_id"],
                            "outcome": branch["outcome"],
                            "status": branch_status,
                            "reason_code": branch_reason,
                            "case_fact_ids": branch_ids,
                            "predicates": predicate_trace,
                        }
                    )

                branch_statuses = [item["status"] for item in branch_traces]
                if "UNKNOWN" in branch_statuses:
                    reason = "TRANSITION_CONDITIONS_UNKNOWN"
                    basis = "TRANSITION"
                    rule_ids = list(
                        dict.fromkeys(
                            item["rule_version_id"]
                            for item in branch_traces
                            if item["status"] in {"UNKNOWN", "TRUE"}
                        )
                    )
                else:
                    active_branches = [
                        (branch, trace)
                        for branch, trace in zip(policy["transitions"], branch_traces)
                        if trace["status"] == "TRUE"
                    ]
                    outcomes = {branch["outcome"] for branch, _ in active_branches}
                    if len(outcomes) > 1:
                        reason = "TRANSITION_CONFLICT"
                        basis = "TRANSITION"
                        rule_ids = list(
                            dict.fromkeys(
                                branch["rule_version_id"] for branch, _ in active_branches
                            )
                        )
                    elif outcomes:
                        outcome = next(iter(outcomes))
                        status = "TRUE" if outcome == "APPLY" else "FALSE"
                        basis = "TRANSITION"
                        reason = "TRANSITION_APPLY" if outcome == "APPLY" else "TRANSITION_EXCLUDE"
                        rule_ids = list(
                            dict.fromkeys(
                                branch["rule_version_id"] for branch, _ in active_branches
                            )
                        )
                    else:
                        condition_status, condition_reason, condition_ids, traces = _condition(
                            policy["ordinary_conditions"], issue, facts_by_id
                        )
                        used_ids.extend(condition_ids)
                        valid_from, valid_to_or_reason = _eligibility._effectivity(
                            target, snapshot_cutoff
                        )
                        if valid_from is None:
                            metadata_status, metadata_reason = (
                                _eligibility._official_status_at(
                                    target, issue["legal_as_of"], snapshot_cutoff
                                )
                                if basis == "ORDINARY"
                                else (None, "UNKNOWN_EFFECTIVITY_BOUND")
                            )
                            if condition_status == "FALSE":
                                status = "FALSE"
                                reason = condition_reason or "PREDICATE_FALSE"
                            elif condition_status == "UNKNOWN":
                                reason = condition_reason or "CONDITION_UNKNOWN"
                            elif (
                                metadata_status == "FALSE"
                                and metadata_reason == "OFFICIAL_METADATA_NOT_IN_FORCE"
                            ):
                                reason = "OFFICIAL_METADATA_CONFLICT"
                            elif metadata_status == "FALSE":
                                status = "FALSE"
                                reason = metadata_reason
                            elif _eligibility._reviewed_window_applies(
                                target, issue, policy["coverage"]
                            ):
                                status = "TRUE"
                                basis = "ORDINARY"
                                reason = "ELIGIBLE_REVIEWED_WINDOW"
                            elif metadata_status == "TRUE":
                                reason = valid_to_or_reason or "UNKNOWN_EFFECTIVITY_BOUND"
                            else:
                                reason = (
                                    metadata_reason
                                    or valid_to_or_reason
                                    or "UNKNOWN_EFFECTIVITY_BOUND"
                                )
                        else:
                            active = valid_from <= issue["legal_as_of"] and (
                                valid_to_or_reason is None
                                or issue["legal_as_of"] < valid_to_or_reason
                            )
                            if not active:
                                status = "FALSE"
                                reason = "OUTSIDE_EFFECTIVITY"
                            elif condition_status == "FALSE":
                                status = "FALSE"
                                reason = condition_reason or "PREDICATE_FALSE"
                            elif condition_status == "UNKNOWN":
                                reason = condition_reason or "CONDITION_UNKNOWN"
                            else:
                                status = "TRUE"
                                basis = "ORDINARY"
                                reason = "ELIGIBLE_ORDINARY"
    if basis == "HISTORY" and reason is None:
        valid_from, valid_to_or_reason = _eligibility._effectivity(target, snapshot_cutoff)
        if valid_from is None:
            if _eligibility._reviewed_window_applies(target, issue, policy["coverage"]):
                status = "TRUE"
                reason = "HISTORY_REVIEWED_WINDOW"
            else:
                reason = valid_to_or_reason or "UNKNOWN_EFFECTIVITY_BOUND"
        else:
            interval = issue.get("legal_interval")
            if isinstance(interval, dict):
                overlaps = valid_from <= interval["end"] and (
                    valid_to_or_reason is None or valid_to_or_reason > interval["start"]
                )
                status = "TRUE" if overlaps else "FALSE"
                reason = "HISTORY_INTERVAL_OVERLAP" if overlaps else "NO_HISTORICAL_OVERLAP"

    if basis == "TRANSITION" and status == "TRUE":
        valid_from, bound_or_reason = _eligibility._effectivity(target, snapshot_cutoff)
        if valid_from is None:
            status = "UNKNOWN"
            reason = bound_or_reason or "UNKNOWN_EFFECTIVITY_BOUND"
            rule_ids = []

    if (
        basis in {"ORDINARY", "HISTORY"}
        and status == "TRUE"
        and _eligibility._document_interval_blocked(target)
    ):
        status = "UNKNOWN"
        reason = "OFFICIAL_METADATA_BLOCKED"

    row = decision(status, basis, reason or "CONDITION_UNKNOWN")
    audit = {
        "policy_id": policy["policy_id"],
        "issue_id": issue["issue_id"],
        "source_entity_id": target["source_entity_id"],
        "status": status,
        "basis": basis,
        "reason_code": reason or "CONDITION_UNKNOWN",
        "used_case_fact_ids": list(dict.fromkeys(used_ids)),
        "predicates": traces,
        "transition_branches": branch_traces,
    }
    return row, audit


def _automatic_decision(
    issue: dict,
    unit: dict,
    units_by_entity: dict[str, dict],
    snapshot_cutoff: str,
) -> dict:
    """Tạo receipt ordinary từ interval hoặc trạng thái chính thức đã bind."""
    basis = "HISTORY" if issue.get("legal_interval") is not None else "ORDINARY"

    def result(status: str, reason: str, proofs: list[dict]) -> dict:
        return {
            "issue_id": issue["issue_id"],
            "source_entity_id": unit["source_entity_id"],
            "status": status,
            "basis": basis,
            "time_basis": issue["time_basis"],
            "case_fact_ids": list(issue.get("time_basis_fact_ids", [])),
            "rule_version_ids": [],
            "source_spans": proofs,
            "reason_code": reason,
        }

    query_start = ""
    query_end = ""
    if issue.get("time_basis") == "UNRESOLVED":
        return _unknown(issue, unit, "MISSING_LEGAL_TIME", basis=basis)
    if basis == "ORDINARY":
        legal_as_of = issue.get("legal_as_of")
        if not isinstance(legal_as_of, str):
            return _unknown(issue, unit, "MISSING_LEGAL_TIME", basis=basis)
        if legal_as_of > snapshot_cutoff:
            return _unknown(issue, unit, "SNAPSHOT_CUTOFF_IN_FUTURE", basis=basis)
        roles = issue.get("required_evidence_roles", [])
        if issue.get("evidence_role") == "TRANSITION" or (
            isinstance(roles, list) and "TRANSITION" in roles
        ):
            return _unknown(issue, unit, "MISSING_TRANSITION_POLICY", basis=basis)
    else:
        query_start = issue["legal_interval"]["start"]
        query_end = issue["legal_interval"]["end"]
        if query_end > snapshot_cutoff:
            return _unknown(issue, unit, "SNAPSHOT_CUTOFF_IN_FUTURE", basis=basis)

    temporal = unit.get("temporal")
    if isinstance(temporal, dict) and temporal.get("upstream_temporal_disabled") is True:
        return _unknown(issue, unit, "NORMATIVE_RETRIEVAL_DISABLED", basis=basis)
    if (
        unit.get("unit_type") != "PROVISION_VERSION"
        or unit.get("source_entity_type") != "PROVISION_VERSION"
        or not _eligibility._verified_version_content(unit)
        or not _eligibility._verified_provenance(unit)
    ):
        return _unknown(issue, unit, "UNVERIFIED_TARGET", basis=basis)
    provenance = unit["provenance"]
    try:
        proofs = _eligibility._proofs(
            [
                {
                    "source_entity_id": unit["source_entity_id"],
                    "artifact_id": provenance["artifact_id"],
                    "artifact_sha256": provenance["artifact_sha256"],
                    "source_locator": provenance["source_locator"],
                    "source_content_hash": provenance["source_content_hash"],
                }
            ],
            units_by_entity,
        )
    except _eligibility.QueryEligibilityError:
        return _unknown(issue, unit, "UNVERIFIED_TARGET", basis=basis)

    if _eligibility._document_interval_blocked(unit):
        return _unknown(issue, unit, "OFFICIAL_METADATA_BLOCKED", basis=basis)
    metadata_status, metadata_reason = (
        _eligibility._official_status_at(unit, issue["legal_as_of"], snapshot_cutoff)
        if basis == "ORDINARY"
        else (None, "UNKNOWN_EFFECTIVITY_BOUND")
    )
    valid_from, valid_to_or_reason = _eligibility._effectivity(unit, snapshot_cutoff)
    if valid_from is None:
        if metadata_status == "FALSE":
            return result(metadata_status, metadata_reason, proofs)
        if metadata_status == "TRUE":
            return _unknown(
                issue,
                unit,
                valid_to_or_reason or "UNKNOWN_EFFECTIVITY_BOUND",
                basis=basis,
            )
        return _unknown(
            issue,
            unit,
            metadata_reason
            if basis == "ORDINARY"
            else (valid_to_or_reason or "UNKNOWN_EFFECTIVITY_BOUND"),
            basis=basis,
        )
    if unit.get("normative_retrieval_eligible") is False:
        return _unknown(issue, unit, "NORMATIVE_RETRIEVAL_DISABLED", basis=basis)
    if basis == "HISTORY":
        overlaps = valid_from <= query_end and (
            valid_to_or_reason is None or valid_to_or_reason > query_start
        )
        return result(
            "TRUE" if overlaps else "FALSE",
            "HISTORY_INTERVAL_OVERLAP" if overlaps else "NO_HISTORICAL_OVERLAP",
            proofs,
        )
    legal_as_of = issue["legal_as_of"]
    active = valid_from <= legal_as_of and (
        valid_to_or_reason is None or legal_as_of < valid_to_or_reason
    )
    return result(
        "TRUE" if active else "FALSE",
        "ELIGIBLE_ORDINARY" if active else "OUTSIDE_EFFECTIVITY",
        proofs,
    )


def produce_applicability(
    query_plan: dict,
    units: list[dict],
    applicability_rules: dict | None,
    *,
    snapshot_cutoff: str,
    units_sha256: str,
) -> dict:
    """Tạo receipt theo issue và version từ policy hoặc căn cứ temporal đã bind."""
    try:
        plan_hash = _eligibility.query_plan_sha256(query_plan)
        snapshot_cutoff = _date(snapshot_cutoff, "snapshot_cutoff")
        if not isinstance(units_sha256, str) or not _SHA256.fullmatch(units_sha256):
            _fail("units_sha256 must be a lowercase SHA-256 hex digest")
        issues, _ = _eligibility._plan_issues(query_plan)
        units_by_entity, _ = _eligibility._units_by_entity(units, snapshot_cutoff)
        policies, rules_hash = _rules(
            applicability_rules,
            snapshot_cutoff=snapshot_cutoff,
            units_sha256=units_sha256,
            units_by_entity=units_by_entity,
        )
        facts_by_id = {fact["case_fact_id"]: fact for fact in query_plan.get("case_facts", [])}

        receipt = {
            "schema_version": 1,
            "namespace": "expand",
            "snapshot_cutoff": snapshot_cutoff,
            "query_plan_sha256": plan_hash,
            "logical_units_sha256": units_sha256,
            "decisions": [],
        }
        evaluations = []
        from .support_evidence import SUPPORT_TYPES, support_decision

        for issue in issues:
            for unit in units:
                policy = policies.get(unit["source_entity_id"])
                if unit.get("unit_type") in SUPPORT_TYPES:
                    row = support_decision(unit, issue, snapshot_cutoff)
                elif (
                    unit.get("unit_type") != "PROVISION_VERSION"
                    or unit.get("source_entity_type") != "PROVISION_VERSION"
                ):
                    row = _unknown(
                        issue,
                        unit,
                        "UNSUPPORTED_ENTITY_TYPE",
                        basis="HISTORY" if issue.get("legal_interval") is not None else "ORDINARY",
                    )
                elif policy is None:
                    row = _automatic_decision(issue, unit, units_by_entity, snapshot_cutoff)
                else:
                    row, audit = _evaluate_policy(
                        issue,
                        unit,
                        policy,
                        units_by_entity,
                        facts_by_id,
                        snapshot_cutoff,
                    )
                    evaluations.append(audit)
                receipt["decisions"].append(row)

        materialized = _eligibility.materialize_eligibility(
            query_plan,
            units,
            receipt,
            snapshot_cutoff=snapshot_cutoff,
            units_sha256=units_sha256,
        )
        for row, result in zip(receipt["decisions"], materialized["decisions"]):
            row["status"] = result["status"]
            row["reason_code"] = result["reason_code"]
        evaluated = {(row["issue_id"], row["source_entity_id"]): row for row in evaluations}
        for row in materialized["decisions"]:
            audit = evaluated.get((row["issue_id"], row["source_entity_id"]))
            if audit is not None:
                audit["status"] = row["status"]
                audit["reason_code"] = row["reason_code"]

        return {"receipt": receipt, "rules_sha256": rules_hash, "evaluations": evaluations}
    except _eligibility.QueryEligibilityError as error:
        if isinstance(error, ApplicabilityError):
            raise
        raise ApplicabilityError(str(error)) from error
