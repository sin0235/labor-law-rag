import hashlib
from copy import deepcopy

import pytest

from labor_law_rag.temporal.eligibility import (
    QueryEligibilityError,
    materialize_eligibility,
    query_applicable_segments,
    query_plan_sha256,
)

SNAPSHOT = "2026-09-04"
UNITS_SHA256 = "a" * 64


def _plan(*dates, case_fact_ids=()):
    issues = []
    for index, value in enumerate(dates, start=1):
        issue = {
            "issue_id": f"issue-{index}",
            "time_basis": f"LEGAL_AS_OF:{value} (request)",
            "legal_as_of": value,
            "legal_interval": None,
            "case_fact_ids": list(case_fact_ids),
            "time_basis_fact_ids": [],
        }
        issues.append(issue)
    facts = [{"case_fact_id": value, "type": "EVENT", "value": "x"} for value in case_fact_ids]
    return {"issues": issues, "case_facts": facts}


def _unit(
    entity_id,
    start,
    end,
    *,
    status="VERIFIED",
    eligible=True,
    source_type="PROVISION_VERSION",
    end_state="KNOWN",
    interval_status="VERIFIED_BOUNDED",
):
    return {
        "unit_id": f"unit:{entity_id}",
        "snapshot_cutoff": SNAPSHOT,
        "unit_type": source_type,
        "source_entity_type": source_type,
        "source_entity_id": entity_id,
        "verification_status": status,
        "normative_retrieval_eligible": eligible,
        "provenance": {
            "artifact_id": f"artifact:{entity_id}",
            "artifact_sha256": "b" * 64,
            "source_locator": f"$.provisions.{entity_id}",
            "source_content_hash": "c" * 64,
            "source_span": {"start": 10, "end": 14, "text": "luật"},
        },
        "temporal": {
            "legal_interval": {
                "valid_from": start,
                "valid_to": end,
                "start_bound_state": "KNOWN",
                "end_bound_state": end_state,
                "verification_status": interval_status,
            },
            "closure_verified_through": SNAPSHOT if end_state == "OPEN_ENDED_VERIFIED" else None,
            "closure_basis": "OFFICIAL_ACTION_COVERAGE_THROUGH_SNAPSHOT"
            if end_state == "OPEN_ENDED_VERIFIED"
            else None,
            "closure_certificate_id": "coverage:test"
            if end_state == "OPEN_ENDED_VERIFIED"
            else None,
        },
    }


def _proof(unit, *, source_span=False):
    provenance = unit["provenance"]
    proof = {
        "source_entity_id": unit["source_entity_id"],
        "artifact_id": provenance["artifact_id"],
        "artifact_sha256": provenance["artifact_sha256"],
        "source_locator": provenance["source_locator"],
        "source_content_hash": provenance["source_content_hash"],
    }
    if source_span:
        proof["source_span"] = {
            key: provenance["source_span"][key] for key in ("start", "end", "text")
        }
    return proof


def _source_content_verified(unit):
    text = "Nội dung version đã kiểm chứng."
    provenance = unit["provenance"]
    unit["text_raw"] = text
    unit["source_content_verification"] = {
        "status": "SOURCE_CONTENT_VERIFIED",
        "artifact_id": provenance["artifact_id"],
        "artifact_sha256": provenance["artifact_sha256"],
        "source_content_sha256": provenance["source_content_hash"],
        "version_content_sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(),
        "source_locator": provenance["source_locator"],
        "source_element_indexes": [1, 2],
        "verification_basis": "VALIDATED_STRUCTURE_STAGE_BINDING",
    }
    return unit


def _reviewed_window_candidate(unit):
    interval = unit["temporal"]["legal_interval"]
    interval.update(
        valid_to=None,
        end_bound_state="UNKNOWN",
        verification_status="VERIFIED_START_END_UNKNOWN",
    )
    unit["normative_retrieval_eligible"] = False
    unit["temporal"].update(
        normative_temporal_query_eligible=False,
        reviewed_window_candidate=True,
        source_role="NORMATIVE_DOCUMENT",
        upstream_temporal_disabled=False,
    )
    return unit


def _reviewed_coverage(*, start="2020-01-01", end="2025-01-01"):
    return {
        "policy_id": "policy:version-1",
        "reviewer": "Trần Phúc Toàn",
        "decided_at": "2026-10-01T12:00:00+07:00",
        "start": start,
        "end": end,
        "transition_review": "COMPLETE",
        "effectivity_review": "VERIFIED_QUERY_WINDOW",
    }


def _decision(plan, unit, *, status="TRUE", basis="ORDINARY", **changes):
    row = {
        "issue_id": plan["issues"][0]["issue_id"],
        "source_entity_id": unit["source_entity_id"],
        "status": status,
        "basis": basis,
        "time_basis": plan["issues"][0]["time_basis"],
        "case_fact_ids": [],
        "rule_version_ids": [],
        "source_spans": [_proof(unit)],
        "reason_code": "REVIEWED_APPLICABILITY",
    }
    return row | changes


def _receipt(plan, units, decisions):
    return {
        "schema_version": 1,
        "namespace": "expand",
        "snapshot_cutoff": SNAPSHOT,
        "query_plan_sha256": query_plan_sha256(plan),
        "logical_units_sha256": UNITS_SHA256,
        "decisions": decisions,
    }


def _run(plan, units, decisions=None):
    return materialize_eligibility(
        plan,
        units,
        None if decisions is None else _receipt(plan, units, decisions),
        snapshot_cutoff=SNAPSHOT,
        units_sha256=UNITS_SHA256,
    )


def test_issue_specific_dates_produce_union_mask_and_preserve_issue_mapping():
    plan = _plan("2023-12-31", "2024-06-01")
    old = _unit("version-old", "2020-01-01", "2024-01-01")
    new = _unit("version-new", "2024-01-01", "2025-01-01")
    decisions = [
        _decision(plan, old),
        _decision(plan, new, issue_id="issue-2", time_basis=plan["issues"][1]["time_basis"]),
    ]

    result = _run(plan, [old, new], decisions)

    assert result["eligible_row_ids"] == [0, 1]
    assert result["issue_ids_by_row_id"] == {"0": ["issue-1"], "1": ["issue-2"]}
    assert [row["status"] for row in result["decisions"]] == ["TRUE", "UNKNOWN", "UNKNOWN", "TRUE"]


def test_missing_decisions_do_not_infer_applicability_from_offline_flags():
    plan = _plan("2024-02-01")
    unit = _unit("version-1", "2020-01-01", "2025-01-01")

    result = _run(plan, [unit])

    assert result["eligible_row_ids"] == []
    assert result["decisions"][0]["status"] == "UNKNOWN"
    assert result["decisions"][0]["reason_code"] == "MISSING_APPLICABILITY_DECISION"


def test_candidate_content_proof_needs_a_true_reviewed_decision():
    plan = _plan("2024-02-01")
    unit = _source_content_verified(
        _unit("version-1", "2020-01-01", "2025-01-01", status="CANDIDATE_TRANSITION_UNRESOLVED")
    )

    without_decision = _run(plan, [unit])
    reviewed = _run(plan, [unit], [_decision(plan, unit)])

    assert without_decision["eligible_row_ids"] == []
    assert without_decision["decisions"][0]["reason_code"] == "MISSING_APPLICABILITY_DECISION"
    assert reviewed["eligible_row_ids"] == [0]


def test_candidate_content_proof_supports_history_only_with_a_reviewed_receipt():
    plan = _plan("2024-02-01")
    plan["issues"][0]["legal_as_of"] = None
    plan["issues"][0]["legal_interval"] = {"start": "2023-12-01", "end": "2024-02-01"}
    plan["issues"][0]["time_basis"] = "LEGAL_INTERVAL:2023-12-01/2024-02-01 (request)"
    unit = _source_content_verified(
        _unit("version-1", "2020-01-01", "2025-01-01", status="CANDIDATE_TRANSITION_UNRESOLVED")
    )
    decision = _decision(
        plan,
        unit,
        basis="HISTORY",
        time_basis=plan["issues"][0]["time_basis"],
    )

    result = _run(plan, [unit], [decision])

    assert result["eligible_row_ids"] == [0]
    assert result["decisions"][0]["reason_code"] == "HISTORY_INTERVAL_OVERLAP"


def test_history_segments_are_half_open_intersections_of_verified_effectivity():
    plan = _plan("2024-02-01")
    plan["issues"][0].update(
        legal_as_of=None,
        legal_interval={"start": "2023-12-01", "end": "2024-02-01"},
        time_basis="LEGAL_INTERVAL:2023-12-01..2024-02-01 (request)",
    )
    unit = _unit("version-1", "2020-01-01", "2024-01-01")
    decision = _decision(
        plan,
        unit,
        basis="HISTORY",
        time_basis=plan["issues"][0]["time_basis"],
    )

    assert _run(plan, [unit], [decision])["decisions"][0]["status"] == "TRUE"
    assert query_applicable_segments(
        unit,
        plan["issues"][0],
        decision,
        snapshot_cutoff=SNAPSHOT,
    ) == [{"start_inclusive": "2023-12-01", "end_exclusive": "2024-01-01"}]


def test_history_segment_projection_refuses_unknown_end_without_reviewed_window():
    plan = _plan("2024-02-01")
    plan["issues"][0].update(
        legal_as_of=None,
        legal_interval={"start": "2023-12-01", "end": "2024-02-01"},
        time_basis="LEGAL_INTERVAL:2023-12-01..2024-02-01 (request)",
    )
    unit = _reviewed_window_candidate(_unit("version-1", "2020-01-01", None))
    decision = _decision(
        plan,
        unit,
        basis="HISTORY",
        time_basis=plan["issues"][0]["time_basis"],
    )

    assert (
        query_applicable_segments(
            unit,
            plan["issues"][0],
            decision,
            snapshot_cutoff=SNAPSHOT,
        )
        == []
    )


def test_reviewed_window_receipt_allows_only_exact_scoped_unknown_end_candidate():
    plan = _plan("2024-02-01")
    unit = _source_content_verified(
        _reviewed_window_candidate(
            _unit("version-1", "2020-01-01", None, status="CANDIDATE_TRANSITION_UNRESOLVED")
        )
    )
    decision = _decision(plan, unit) | {"reviewed_coverage": _reviewed_coverage()}

    result = _run(plan, [unit], [decision])

    assert result["eligible_row_ids"] == [0]
    assert result["decisions"][0]["reason_code"] == "ELIGIBLE_REVIEWED_WINDOW"
    assert unit["temporal"]["legal_interval"]["valid_to"] is None
    assert unit["temporal"]["legal_interval"]["end_bound_state"] == "UNKNOWN"


@pytest.mark.parametrize(
    ("change", "expected_reason"),
    [
        ("upstream_disabled", "NORMATIVE_RETRIEVAL_DISABLED"),
        ("conflict_interval", "NORMATIVE_RETRIEVAL_DISABLED"),
        ("unknown_start", "NORMATIVE_RETRIEVAL_DISABLED"),
        ("version_conflict", "UNVERIFIED_VERSION"),
        ("non_normative_role", "NORMATIVE_RETRIEVAL_DISABLED"),
        ("window_starts_before_valid_from", "DECISION_CONTRADICTS_EFFECTIVITY"),
    ],
)
def test_reviewed_window_cannot_lift_disabled_or_conflicted_version(change, expected_reason):
    plan = _plan("2024-02-01")
    unit = _source_content_verified(
        _reviewed_window_candidate(
            _unit("version-1", "2020-01-01", None, status="CANDIDATE_TRANSITION_UNRESOLVED")
        )
    )
    interval = unit["temporal"]["legal_interval"]
    if change == "upstream_disabled":
        unit["temporal"]["upstream_temporal_disabled"] = True
    elif change == "conflict_interval":
        interval["verification_status"] = "CONFLICT"
    elif change == "unknown_start":
        interval["valid_from"] = None
        interval["start_bound_state"] = "UNKNOWN"
    elif change == "version_conflict":
        unit["verification_status"] = "CONFLICT"
    elif change == "non_normative_role":
        unit["temporal"]["source_role"] = "CONSOLIDATED_TEXT"
    else:
        interval.update(
            valid_to="2023-01-01",
            end_bound_state="KNOWN",
            verification_status="VERIFIED_BOUNDED",
        )
        unit["normative_retrieval_eligible"] = True
        unit["temporal"].update(
            normative_temporal_query_eligible=True,
            reviewed_window_candidate=False,
        )
    decision = _decision(plan, unit) | {"reviewed_coverage": _reviewed_coverage()}

    result = _run(plan, [unit], [decision])

    assert result["eligible_row_ids"] == []
    assert result["decisions"][0]["status"] == "UNKNOWN"
    assert result["decisions"][0]["reason_code"] == expected_reason


def test_reviewed_history_window_requires_full_query_interval_containment():
    plan = _plan("2024-02-01")
    plan["issues"][0].update(
        legal_as_of=None,
        legal_interval={"start": "2023-12-01", "end": "2024-02-01"},
        time_basis="LEGAL_INTERVAL:2023-12-01/2024-02-01 (request)",
    )
    unit = _source_content_verified(
        _reviewed_window_candidate(
            _unit("version-1", "2020-01-01", None, status="CANDIDATE_TRANSITION_UNRESOLVED")
        )
    )
    decision = _decision(
        plan,
        unit,
        basis="HISTORY",
        time_basis=plan["issues"][0]["time_basis"],
    ) | {"reviewed_coverage": _reviewed_coverage(start="2024-01-01")}

    result = _run(plan, [unit], [decision])

    assert result["eligible_row_ids"] == []
    assert result["decisions"][0]["status"] == "UNKNOWN"
    assert result["decisions"][0]["reason_code"] == "UNKNOWN_EFFECTIVITY_BOUND"


@pytest.mark.parametrize(
    "change",
    [
        "missing_proof",
        "bad_proof_status",
        "bad_verification_basis",
        "bad_artifact",
        "bad_source_hash",
        "bad_locator",
        "bad_content_hash",
        "empty_indexes",
        "non_integer_indexes",
        "generic_candidate",
        "wrong_primary_basis",
        "unknown_primary_status",
        "conflict_primary_status",
        "rejected_primary_status",
    ],
)
def test_invalid_content_proof_or_blocked_status_cannot_lift_candidate(change):
    plan = _plan("2024-02-01")
    unit = _source_content_verified(
        _unit("version-1", "2020-01-01", "2025-01-01", status="CANDIDATE")
    )
    proof = unit["source_content_verification"]
    if change == "missing_proof":
        unit.pop("source_content_verification")
    elif change == "bad_proof_status":
        proof["status"] = "CONFLICT"
    elif change == "bad_verification_basis":
        proof["verification_basis"] = "UNVALIDATED"
    elif change == "bad_artifact":
        proof["artifact_id"] = "other-artifact"
    elif change == "bad_source_hash":
        proof["source_content_sha256"] = "d" * 64
    elif change == "bad_locator":
        proof["source_locator"] = "$.other"
    elif change == "bad_content_hash":
        unit["text_raw"] += " khác"
    elif change == "empty_indexes":
        proof["source_element_indexes"] = []
    elif change == "non_integer_indexes":
        proof["source_element_indexes"] = [True]
    elif change == "generic_candidate":
        unit["verification_status"] = "CANDIDATE"
    elif change == "wrong_primary_basis":
        unit["verification_status"] = "CANDIDATE_IDENTITY_UNRESOLVED"
    else:
        unit["verification_status"] = change.removesuffix("_primary_status").upper()

    result = _run(plan, [unit], [_decision(plan, unit)])

    assert result["eligible_row_ids"] == []
    assert result["decisions"][0]["status"] == "UNKNOWN"
    assert result["decisions"][0]["reason_code"] == "UNVERIFIED_VERSION"


@pytest.mark.parametrize("disabled_field", ["normative_retrieval_eligible", "temporal"])
def test_valid_candidate_content_proof_does_not_override_explicit_false(disabled_field):
    plan = _plan("2024-02-01")
    unit = _source_content_verified(
        _unit("version-1", "2020-01-01", "2025-01-01", status="CANDIDATE")
    )
    if disabled_field == "normative_retrieval_eligible":
        unit["normative_retrieval_eligible"] = False
    else:
        unit["temporal"]["normative_temporal_query_eligible"] = False

    result = _run(plan, [unit], [_decision(plan, unit)])

    assert result["eligible_row_ids"] == []
    assert result["decisions"][0]["reason_code"] == "NORMATIVE_RETRIEVAL_DISABLED"


@pytest.mark.parametrize(
    ("end_state", "interval_status"),
    [("UNKNOWN", "VERIFIED_START_END_UNKNOWN"), ("CONFLICT", "CONFLICT")],
)
def test_unknown_or_conflicting_end_bound_is_not_open_ended(end_state, interval_status):
    plan = _plan("2024-02-01")
    unit = _unit(
        "version-1",
        "2020-01-01",
        None,
        end_state=end_state,
        interval_status=interval_status,
    )

    result = _run(plan, [unit], [_decision(plan, unit)])

    assert result["eligible_row_ids"] == []
    assert result["decisions"][0]["status"] == "UNKNOWN"
    assert result["decisions"][0]["reason_code"] == "UNKNOWN_EFFECTIVITY_BOUND"


def test_ordinary_interval_uses_half_open_boundaries():
    plan = _plan("2024-01-01", "2025-01-01")
    unit = _unit("version-1", "2024-01-01", "2025-01-01")
    decisions = [
        _decision(plan, unit),
        _decision(plan, unit, issue_id="issue-2", time_basis=plan["issues"][1]["time_basis"]),
    ]

    result = _run(plan, [unit], decisions)

    assert result["eligible_row_ids"] == [0]
    assert [row["status"] for row in result["decisions"]] == ["TRUE", "UNKNOWN"]
    assert result["decisions"][1]["reason_code"] == "DECISION_CONTRADICTS_EFFECTIVITY"


def test_future_query_time_is_unknown_beyond_snapshot():
    plan = _plan("2026-09-05")
    unit = _unit("version-1", "2020-01-01", "2027-01-01")

    result = _run(plan, [unit], [_decision(plan, unit)])

    assert result["eligible_row_ids"] == []
    assert result["decisions"][0]["reason_code"] == "SNAPSHOT_CUTOFF_IN_FUTURE"


def test_open_ended_interval_requires_closure_through_the_bound_snapshot():
    plan = _plan("2024-02-01")
    unit = _unit(
        "version-1",
        "2020-01-01",
        None,
        end_state="OPEN_ENDED_VERIFIED",
        interval_status="OPEN_ENDED_VERIFIED",
    )

    closed = _run(plan, [unit], [_decision(plan, unit)])
    unit["temporal"]["closure_verified_through"] = "2026-09-03"
    stale_closure = _run(plan, [unit], [_decision(plan, unit)])
    unit["temporal"]["closure_verified_through"] = SNAPSHOT
    unit["temporal"]["closure_certificate_id"] = None
    missing_certificate = _run(plan, [unit], [_decision(plan, unit)])

    assert closed["eligible_row_ids"] == [0]
    assert stale_closure["eligible_row_ids"] == []
    assert stale_closure["decisions"][0]["reason_code"] == "UNKNOWN_EFFECTIVITY_BOUND"
    assert missing_certificate["eligible_row_ids"] == []
    assert missing_certificate["decisions"][0]["reason_code"] == "UNKNOWN_EFFECTIVITY_BOUND"


def test_history_interval_includes_overlap_with_expired_version():
    plan = _plan("2024-01-01")
    plan["issues"][0]["legal_as_of"] = None
    plan["issues"][0]["legal_interval"] = {"start": "2023-12-01", "end": "2024-02-01"}
    plan["issues"][0]["time_basis"] = "LEGAL_INTERVAL:2023-12-01/2024-02-01 (request)"
    unit = _unit("version-1", "2020-01-01", "2024-01-15")
    decision = _decision(
        plan,
        unit,
        basis="HISTORY",
        time_basis=plan["issues"][0]["time_basis"],
    )

    result = _run(plan, [unit], [decision])

    assert result["eligible_row_ids"] == [0]
    assert result["decisions"][0]["reason_code"] == "HISTORY_INTERVAL_OVERLAP"


def test_transition_proof_allows_known_expired_version_without_rewriting_interval():
    plan = _plan("2024-06-01", case_fact_ids=["fact-1"])
    target = _unit("version-old", "2020-01-01", "2023-01-01")
    rule = _unit(
        "version-rule",
        "2022-01-01",
        "2025-01-01",
        status="VERIFIED_LEGISLATIVE_TRANSITION",
        eligible=True,
    )
    decision = _decision(
        plan,
        target,
        basis="TRANSITION",
        case_fact_ids=["fact-1"],
        rule_version_ids=["version-rule"],
        source_spans=[_proof(target), _proof(rule)],
    )

    result = _run(plan, [target, rule], [decision])

    assert result["eligible_row_ids"] == [0]
    assert result["decisions"][0]["reason_code"] == "ELIGIBLE_TRANSITION"
    assert target["temporal"]["legal_interval"]["valid_to"] == "2023-01-01"


@pytest.mark.parametrize(
    ("case", "expected_reason"),
    [
        ("candidate", "UNVERIFIED_VERSION"),
        ("disabled", "NORMATIVE_RETRIEVAL_DISABLED"),
        ("temporal_disabled", "NORMATIVE_RETRIEVAL_DISABLED"),
    ],
)
def test_transition_rule_must_be_verified_and_active_for_the_issue(case, expected_reason):
    plan = _plan("2024-06-01", case_fact_ids=["fact-1"])
    target = _unit("version-old", "2020-01-01", "2023-01-01")
    rule = _unit(
        "version-rule",
        "2022-01-01",
        "2025-01-01",
        status="VERIFIED_LEGISLATIVE_TRANSITION",
        eligible=True,
    )
    if case == "candidate":
        rule["verification_status"] = "CANDIDATE"
    elif case == "disabled":
        rule["normative_retrieval_eligible"] = False
    else:
        rule["temporal"]["normative_temporal_query_eligible"] = False
    decision = _decision(
        plan,
        target,
        basis="TRANSITION",
        case_fact_ids=["fact-1"],
        rule_version_ids=["version-rule"],
        source_spans=[_proof(target), _proof(rule)],
    )

    result = _run(plan, [target, rule], [decision])

    assert result["eligible_row_ids"] == []
    assert result["decisions"][0]["status"] == "UNKNOWN"
    assert result["decisions"][0]["reason_code"] == expected_reason


@pytest.mark.parametrize(
    ("unit_changes", "reason"),
    [
        ({"verification_status": "CANDIDATE"}, "UNVERIFIED_VERSION"),
        ({"normative_retrieval_eligible": False}, "NORMATIVE_RETRIEVAL_DISABLED"),
    ],
)
def test_unverified_or_explicitly_disabled_unit_cannot_be_lifted_by_true_receipt(
    unit_changes, reason
):
    plan = _plan("2024-02-01")
    unit = _unit("version-1", "2020-01-01", "2025-01-01") | unit_changes

    result = _run(plan, [unit], [_decision(plan, unit)])

    assert result["eligible_row_ids"] == []
    assert result["decisions"][0]["status"] == "UNKNOWN"
    assert result["decisions"][0]["reason_code"] == reason


@pytest.mark.parametrize(
    ("status", "reason"),
    [("FALSE", "REVIEWED_OUTSIDE_SCOPE"), ("UNKNOWN", "REVIEW_NEEDS_FACT")],
)
def test_false_and_unknown_receipts_keep_the_reviewed_reason(status, reason):
    plan = _plan("2024-02-01")
    unit = _unit("version-1", "2020-01-01", "2025-01-01")
    decision = _decision(plan, unit, status=status, reason_code=reason)

    result = _run(plan, [unit], [decision])

    assert result["eligible_row_ids"] == []
    assert result["decisions"][0]["status"] == status
    assert result["decisions"][0]["reason_code"] == reason


def test_action_and_relation_units_remain_unsupported_even_with_true_receipts():
    plan = _plan("2024-02-01")
    unit = _unit(
        "action-1",
        "2020-01-01",
        "2025-01-01",
        source_type="LEGISLATIVE_ACTION",
    )

    result = _run(plan, [unit], [_decision(plan, unit)])

    assert result["eligible_row_ids"] == []
    assert result["decisions"][0]["status"] == "UNKNOWN"
    assert result["decisions"][0]["reason_code"] == "UNSUPPORTED_ENTITY_TYPE"


@pytest.mark.parametrize("bad_receipt", ["wrong_query_hash", "wrong_unit_hash", "unknown_issue"])
def test_mismatched_receipt_bindings_and_unrecognized_ids_are_rejected(bad_receipt):
    plan = _plan("2024-02-01")
    unit = _unit("version-1", "2020-01-01", "2025-01-01")
    receipt = _receipt(plan, [unit], [_decision(plan, unit)])
    if bad_receipt == "wrong_query_hash":
        receipt["query_plan_sha256"] = "d" * 64
    elif bad_receipt == "wrong_unit_hash":
        receipt["logical_units_sha256"] = "d" * 64
    else:
        receipt["decisions"][0]["issue_id"] = "issue-unknown"

    with pytest.raises(QueryEligibilityError):
        materialize_eligibility(
            plan,
            [unit],
            receipt,
            snapshot_cutoff=SNAPSHOT,
            units_sha256=UNITS_SHA256,
        )


@pytest.mark.parametrize(("field", "value"), [("status", []), ("basis", {})])
def test_non_string_status_or_basis_raise_query_eligibility_error(field, value):
    plan = _plan("2024-02-01")
    unit = _unit("version-1", "2020-01-01", "2025-01-01")
    decision = _decision(plan, unit) | {field: value}

    with pytest.raises(QueryEligibilityError):
        _run(plan, [unit], [decision])


def test_duplicate_decisions_broken_fact_links_and_bad_spans_are_rejected():
    plan = _plan("2024-02-01", case_fact_ids=["fact-1"])
    unit = _unit("version-1", "2020-01-01", "2025-01-01")
    decision = _decision(plan, unit)

    for decisions in (
        [decision, deepcopy(decision)],
        [decision | {"case_fact_ids": ["unknown-fact"]}],
        [decision | {"source_spans": [_proof(unit) | {"artifact_sha256": "d" * 64}]}],
        [
            decision
            | {
                "source_spans": [
                    _proof(unit, source_span=True)
                    | {"source_span": {"start": 0, "end": 1, "text": "x"}}
                ]
            }
        ],
    ):
        with pytest.raises(QueryEligibilityError):
            _run(plan, [unit], decisions)


def test_time_basis_fact_must_be_bound_to_the_reviewed_decision():
    plan = _plan("2024-02-01", case_fact_ids=["fact-1"])
    plan["issues"][0]["time_basis_fact_ids"] = ["fact-1"]
    unit = _unit("version-1", "2020-01-01", "2025-01-01")
    missing_link = _decision(plan, unit)

    with pytest.raises(QueryEligibilityError):
        _run(plan, [unit], [missing_link])


def test_unresolved_time_and_missing_ordinary_witness_are_fail_closed():
    plan = _plan("2024-02-01")
    plan["issues"][0]["legal_as_of"] = None
    plan["issues"][0]["time_basis"] = "UNRESOLVED"
    unit = _unit("version-1", "2020-01-01", "2025-01-01")
    unresolved_decision = _decision(plan, unit, time_basis="UNRESOLVED")
    known_plan = _plan("2024-02-01")
    no_witness = _decision(known_plan, unit, source_spans=[])

    unresolved = _run(plan, [unit], [unresolved_decision])
    unwitnessed = _run(known_plan, [unit], [no_witness])

    assert unresolved["eligible_row_ids"] == []
    assert unresolved["decisions"][0]["reason_code"] == "MISSING_LEGAL_TIME"
    assert unwitnessed["eligible_row_ids"] == []
    assert unwitnessed["decisions"][0]["reason_code"] == "UNVERIFIED_VERSION"


def test_query_plan_hash_is_canonical_and_rejects_nonfinite_values():
    assert query_plan_sha256({"b": 2, "a": "đ"}) == query_plan_sha256({"a": "đ", "b": 2})
    with pytest.raises(QueryEligibilityError):
        query_plan_sha256({"not_json": float("nan")})
