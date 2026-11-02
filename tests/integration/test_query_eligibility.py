import hashlib
from copy import deepcopy

import pytest

from labor_law_rag.temporal.applicability import produce_applicability
from labor_law_rag.temporal.eligibility import (
    QueryEligibilityError,
    materialize_eligibility,
    query_plan_sha256,
    resolve_alias_by_legal_time,
    temporal_validity,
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


def _support_unit(entity_id, unit_type):
    source_type = "LEGISLATIVE_ACTION" if unit_type == "LEGISLATIVE_ACTION" else "RELATION"
    status = (
        "VERIFIED_LEGISLATIVE_TRANSITION"
        if unit_type == "LEGISLATIVE_ACTION"
        else "VERIFIED_RELATION"
    )
    unit = _unit(entity_id, "2020-01-01", "2025-01-01", status=status, source_type=source_type)
    unit["unit_type"] = unit_type
    unit["text_raw"] = "proof text"
    unit["retrieval_text"] = "proof text"
    unit["content_hash"] = hashlib.sha256(unit["retrieval_text"].encode()).hexdigest()
    unit["provenance"]["source_span"] = {"start": 0, "end": 5, "text": "proof"}
    if unit_type == "LEGISLATIVE_ACTION":
        unit.update(
            action_type="AMEND",
            target_entity_type="DOCUMENT",
            target_entity_id="document-1",
        )
        unit["temporal"].update(
            effective_date="2024-01-02",
            effective_date_bound_state="KNOWN",
        )
    return unit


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


def _structured_provision(unit, path, text):
    unit["context_header"] = f"[STRUCTURE] {path}"
    unit["text_raw"] = text
    return unit


@pytest.mark.parametrize(
    ("query", "expected"),
    [
        ("2019-12-31", "FALSE"),
        ("2020-01-01", "TRUE"),
        ("2024-12-31", "TRUE"),
        ("2025-01-01", "FALSE"),
    ],
)
def test_temporal_observation_keeps_half_open_effectivity(query, expected):
    unit = _unit("v", "2020-01-01", "2025-01-01")
    assert (
        temporal_validity(unit, _plan(query)["issues"][0], snapshot_cutoff=SNAPSHOT)["status"]
        == expected
    )


@pytest.mark.parametrize(
    ("start", "end", "expected"),
    [
        ("2024-12-01", "2024-12-31", "TRUE"),
        ("2025-01-01", "2025-01-31", "FALSE"),
        ("2024-12-31", "2025-01-01", "UNKNOWN"),
    ],
)
def test_temporal_observation_requires_entire_inclusive_query_interval(start, end, expected):
    unit = _unit("v", "2020-01-01", "2025-01-01")
    issue = _plan("2024-12-01")["issues"][0]
    issue.update(legal_as_of=None, legal_interval={"start": start, "end": end})
    assert temporal_validity(unit, issue, snapshot_cutoff=SNAPSHOT)["status"] == expected


@pytest.mark.parametrize(
    "mutation", ["unknown_end", "conflict", "disabled", "future", "unverified", "transition"]
)
def test_temporal_observation_preserves_uncertainty(mutation):
    unit = _unit("v", "2020-01-01", "2025-01-01")
    issue = _plan("2024-01-01")["issues"][0]
    if mutation == "unknown_end":
        unit["temporal"]["legal_interval"].update(valid_to=None, end_bound_state="UNKNOWN")
    elif mutation == "conflict":
        unit["temporal"]["legal_interval"]["verification_status"] = "CONFLICT"
    elif mutation == "disabled":
        unit["normative_retrieval_eligible"] = False
    elif mutation == "future":
        issue["legal_as_of"] = "2026-09-05"
    elif mutation == "unverified":
        unit["verification_status"] = "CANDIDATE"
    elif mutation == "transition":
        unit["temporal"]["blocking_transition_candidate_ids"] = ["candidate"]
    assert temporal_validity(unit, issue, snapshot_cutoff=SNAPSHOT)["status"] == "UNKNOWN"


def test_temporal_observation_does_not_promote_case_or_retrieval_mask():
    unit = _unit("v", "2020-01-01", "2025-01-01")
    plan = _plan("2024-01-01")
    result = _run(plan, [unit], [_decision(plan, unit, status="UNKNOWN")])
    assert result["eligible_row_ids"] == []
    assert result["decisions"][0]["status"] == "UNKNOWN"
    assert result["decisions"][0]["temporal_validity"] == {
        "status": "TRUE",
        "reason_code": "WITHIN_VERIFIED_EFFECTIVITY",
    }


@pytest.mark.parametrize(
    ("variant", "blocked"),
    [
        ("contained", True),
        ("candidate_chain", True),
        ("sibling", False),
        ("same_level", False),
        ("different_artifact", False),
        ("different_source_hash", False),
        ("different_text", False),
        ("expired_child", False),
        ("case_unknown", False),
    ],
)
def test_whole_provision_cannot_hide_temporally_unresolved_contained_text(variant, blocked):
    plan = _plan("2024-01-01")
    parent = _structured_provision(
        _unit("parent", "2020-01-01", "2025-01-01"),
        "ARTICLE:14",
        "Quy định chung. Khoản chưa rõ thời điểm kết thúc. Phần khác.",
    )
    child = _structured_provision(
        _unit(
            "child",
            "2020-01-01",
            None,
            eligible=False,
            end_state="UNKNOWN",
            interval_status="PARTIAL_START_VERIFIED_END_UNKNOWN",
        ),
        "ARTICLE:14 > CLAUSE:5",
        "Khoản chưa rõ thời điểm kết thúc.",
    )
    child["provenance"]["artifact_id"] = parent["provenance"]["artifact_id"]
    if variant == "sibling":
        child["context_header"] = child["context_header"].replace("ARTICLE:14", "ARTICLE:15")
    elif variant == "same_level":
        child["context_header"] = "[STRUCTURE] ARTICLE:14"
    elif variant == "different_artifact":
        child["provenance"]["artifact_id"] = "another-source"
    elif variant == "different_source_hash":
        child["provenance"]["source_content_hash"] = "d" * 64
    elif variant == "different_text":
        child["text_raw"] = "Nội dung lịch sử khác không nằm trong parent."
    elif variant == "case_unknown":
        child["temporal"] = deepcopy(parent["temporal"])
    elif variant == "candidate_chain":
        child["temporal"] = deepcopy(parent["temporal"])
        child["temporal"]["blocking_transition_candidate_ids"] = ["transition:pending"]
    decisions = [_decision(plan, parent), _decision(plan, child)]
    if variant in {"expired_child", "case_unknown"}:
        decisions[1].update(
            status="FALSE" if variant == "expired_child" else "UNKNOWN",
            reason_code="CASE_CONTEXT_UNRESOLVED",
        )
    result = _run(plan, [parent, child], decisions)
    assert result["decisions"][0]["status"] == ("UNKNOWN" if blocked else "TRUE")
    assert (0 in result["eligible_row_ids"]) is not blocked
    if blocked:
        assert result["decisions"][0]["reason_code"] == "UNRESOLVED_CONTAINED_PROVISION"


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


@pytest.mark.parametrize("unit_type", ["LEGISLATIVE_ACTION", "RELATION_SUMMARY"])
def test_unresolved_issue_cannot_eligibilize_history_support_in_mixed_plan(unit_type):
    plan = _plan("2024-01-01", "2024-01-01")
    for issue in plan["issues"]:
        issue.update(
            time_basis="LEGAL_INTERVAL:2024-01-01/2024-01-03 (request)",
            legal_as_of=None,
            legal_interval={"start": "2024-01-01", "end": "2024-01-03"},
        )
    plan["issues"][1].update(issue_id="issue-unresolved", time_basis="UNRESOLVED")
    unit = _support_unit(f"support:{unit_type}", unit_type)

    produced = produce_applicability(
        plan,
        [unit],
        None,
        snapshot_cutoff=SNAPSHOT,
        units_sha256=UNITS_SHA256,
    )
    result = materialize_eligibility(
        plan,
        [unit],
        produced["receipt"],
        snapshot_cutoff=SNAPSHOT,
        units_sha256=UNITS_SHA256,
    )

    rows = {row["issue_id"]: row for row in result["decisions"]}
    assert (rows["issue-1"]["status"], rows["issue-1"]["reason_code"]) == (
        "TRUE",
        "VERIFIED_HISTORY_SUPPORT",
    )
    assert (rows["issue-unresolved"]["status"], rows["issue-unresolved"]["reason_code"]) == (
        "UNKNOWN",
        "MISSING_LEGAL_TIME",
    )
    assert result["eligible_row_ids"] == [0]
    assert result["issue_ids_by_row_id"] == {"0": ["issue-1"]}


def test_missing_decisions_do_not_infer_applicability_from_offline_flags():
    plan = _plan("2024-02-01")
    unit = _unit("version-1", "2020-01-01", "2025-01-01")

    result = _run(plan, [unit])

    assert result["eligible_row_ids"] == []
    assert result["decisions"][0]["status"] == "UNKNOWN"
    assert result["decisions"][0]["reason_code"] == "MISSING_APPLICABILITY_DECISION"


def test_official_metadata_cannot_promote_unknown_end_or_override_normative_gates():
    plan = _plan("2026-09-04")
    unit = _unit(
        "version-1",
        "2020-01-01",
        None,
        eligible=False,
        end_state="UNKNOWN",
        interval_status="PARTIAL_START_VERIFIED_END_UNKNOWN",
    )
    unit["temporal"].update(
        source_role="NORMATIVE_DOCUMENT",
        ordinary_metadata_blocked=False,
        upstream_temporal_disabled=False,
        official_status_assertion={
            "assertion_id": "assertion:1",
            "bound_scope": "DOCUMENT",
            "artifact_locator": "$.data.effStatus.name",
            "source_updated_at_locator": "$.data.updatedDate",
            "source_role": "NORMATIVE_DOCUMENT",
            "artifact_id": unit["provenance"]["artifact_id"],
            "artifact_sha256": unit["provenance"]["artifact_sha256"],
            "source_updated_at": "2026-09-01",
            "observed_at": "2026-09-04T12:00:00+07:00",
            "status_raw": "Còn hiệu lực",
        },
    )
    result = _run(plan, [unit], [_decision(plan, unit)])
    assert result["eligible_row_ids"] == []
    assert (result["decisions"][0]["status"], result["decisions"][0]["reason_code"]) == (
        "UNKNOWN",
        "NORMATIVE_RETRIEVAL_DISABLED",
    )

    unit["normative_retrieval_eligible"] = True
    result = _run(plan, [unit], [_decision(plan, unit)])
    assert result["eligible_row_ids"] == []
    assert result["decisions"][0]["reason_code"] == "UNKNOWN_EFFECTIVITY_BOUND"

    unit["temporal"]["official_status_assertion"]["status_raw"] = "Hết hiệu lực toàn bộ"
    result = _run(plan, [unit], [_decision(plan, unit)])
    assert result["eligible_row_ids"] == []
    assert result["decisions"][0]["reason_code"] == "OFFICIAL_METADATA_CONFLICT"

    unit["normative_retrieval_eligible"] = False
    unit["temporal"]["official_status_assertion"]["status_raw"] = "Còn hiệu lực"
    unit["temporal"]["blocking_transition_candidate_ids"] = ["transition:blocked"]
    result = _run(plan, [unit], [_decision(plan, unit)])
    assert result["eligible_row_ids"] == []
    assert result["decisions"][0]["reason_code"] == "UPSTREAM_TRANSITION_CHAIN_UNRESOLVED"
    assert result["decisions"][0]["status"] == "UNKNOWN"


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


def test_action_without_source_and_time_proof_cannot_use_true_receipt():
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
    assert result["decisions"][0]["reason_code"] == "UNVERIFIED_SUPPORT_SOURCE"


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


def _alias_units():
    return {
        "OLD": [
            _unit("old-1", "2012-05-01", "2021-01-01"),
            _unit(
                "old-2",
                "2012-05-01",
                None,
                end_state="UNKNOWN",
                interval_status="PARTIAL_START_VERIFIED_END_UNKNOWN",
            ),
        ],
        "NEW": [
            _unit(
                "new-1",
                "2021-01-01",
                None,
                end_state="OPEN_ENDED_VERIFIED",
                interval_status="OPEN_ENDED_VERIFIED",
            )
        ],
    }


def test_alias_resolves_to_the_only_document_in_force_at_legal_time():
    issue = _plan("2026-09-04")["issues"][0]
    resolved = resolve_alias_by_legal_time(
        _alias_units(), ["OLD", "NEW"], issue, snapshot_cutoff=SNAPSHOT
    )
    assert resolved == "NEW"
    earlier = _plan("2019-06-01")["issues"][0]
    assert (
        resolve_alias_by_legal_time(
            {"OLD": [_unit("old-1", "2012-05-01", "2021-01-01")], "NEW": _alias_units()["NEW"]},
            ["OLD", "NEW"],
            earlier,
            snapshot_cutoff=SNAPSHOT,
        )
        == "OLD"
    )


@pytest.mark.parametrize(
    "case", ["both_true", "none_true", "candidate_without_units", "unresolved_time"]
)
def test_alias_stays_unresolved_without_a_unique_verified_candidate(case):
    units = _alias_units()
    issue = _plan("2026-09-04")["issues"][0]
    if case == "both_true":
        units["OLD"] = [
            _unit(
                "old-1",
                "2012-05-01",
                None,
                end_state="OPEN_ENDED_VERIFIED",
                interval_status="OPEN_ENDED_VERIFIED",
            )
        ]
    elif case == "none_true":
        units["NEW"] = [_unit("new-1", "2021-01-01", "2022-01-01")]
    elif case == "candidate_without_units":
        units.pop("OLD")
    else:
        issue["time_basis"] = "UNRESOLVED"
    assert (
        resolve_alias_by_legal_time(units, ["OLD", "NEW"], issue, snapshot_cutoff=SNAPSHOT) is None
    )
