from copy import deepcopy

import pytest

from labor_law_rag.temporal.applicability import ApplicabilityError, produce_applicability

SNAPSHOT = "2026-09-04"
UNITS_SHA256 = "a" * 64


def _fact(fact_id, fact_type, value):
    return {"case_fact_id": fact_id, "type": fact_type, "value": value, "source": "request"}


def _plan(dates, facts=(), *, fact_ids=None, time_fact_ids=None):
    facts = list(facts)
    issues = []
    for index, value in enumerate(dates, start=1):
        issue_fact_ids = (
            list(fact_ids[index - 1])
            if fact_ids is not None
            else [fact["case_fact_id"] for fact in facts]
        )
        issue_time_fact_ids = list(time_fact_ids[index - 1]) if time_fact_ids is not None else []
        issues.append(
            {
                "issue_id": f"issue-{index}",
                "time_basis": f"LEGAL_AS_OF:{value} (request)",
                "legal_as_of": value,
                "legal_interval": None,
                "case_fact_ids": issue_fact_ids,
                "time_basis_fact_ids": issue_time_fact_ids,
            }
        )
    return {"issues": issues, "case_facts": facts}


def _history_plan(start, end):
    return {
        "issues": [
            {
                "issue_id": "issue-1",
                "time_basis": f"LEGAL_INTERVAL:{start}/{end} (request)",
                "legal_as_of": None,
                "legal_interval": {"start": start, "end": end},
                "case_fact_ids": [],
                "time_basis_fact_ids": [],
            }
        ],
        "case_facts": [],
    }


def _unit(entity_id, start, end, *, status="VERIFIED", unit_type="PROVISION_VERSION"):
    return {
        "unit_id": f"unit:{entity_id}",
        "snapshot_cutoff": SNAPSHOT,
        "unit_type": unit_type,
        "source_entity_type": unit_type,
        "source_entity_id": entity_id,
        "verification_status": status,
        "normative_retrieval_eligible": True,
        "provenance": {
            "artifact_id": f"artifact:{entity_id}",
            "artifact_sha256": "b" * 64,
            "source_locator": f"$.provisions.{entity_id}",
            "source_content_hash": "c" * 64,
            "source_span": {"start": 0, "end": 5, "text": "proof"},
        },
        "temporal": {
            "legal_interval": {
                "valid_from": start,
                "valid_to": end,
                "start_bound_state": "KNOWN",
                "end_bound_state": "KNOWN",
                "verification_status": "VERIFIED_BOUNDED",
            }
        },
    }


def _official_document_status(unit, status_raw="Còn hiệu lực"):
    unit["temporal"].update(
        source_role="NORMATIVE_DOCUMENT",
        ordinary_metadata_blocked=False,
        upstream_temporal_disabled=False,
    )
    unit["temporal"]["legal_interval"].update(
        valid_to=None,
        end_bound_state="UNKNOWN",
        verification_status="VERIFIED_START_END_UNKNOWN",
    )
    unit["temporal"]["official_status_assertion"] = {
        "assertion_id": "assertion:1",
        "bound_scope": "DOCUMENT",
        "artifact_locator": "$.data.effStatus.name",
        "source_updated_at_locator": "$.data.updatedDate",
        "source_role": "NORMATIVE_DOCUMENT",
        "artifact_id": unit["provenance"]["artifact_id"],
        "artifact_sha256": unit["provenance"]["artifact_sha256"],
        "source_updated_at": "2023-12-31",
        "observed_at": "2024-01-02T12:00:00+07:00",
        "status_raw": status_raw,
    }


def _proof(unit):
    provenance = unit["provenance"]
    return {
        "source_entity_id": unit["source_entity_id"],
        "artifact_id": provenance["artifact_id"],
        "artifact_sha256": provenance["artifact_sha256"],
        "source_locator": provenance["source_locator"],
        "source_content_hash": provenance["source_content_hash"],
    }


def _policy(target, *, conditions=(), transitions=(), status="VERIFIED", proofs=None):
    return {
        "policy_id": f"policy:{target['source_entity_id']}",
        "source_entity_id": target["source_entity_id"],
        "verification_status": status,
        "reviewer": "Trần Phúc Toàn",
        "decided_at": "2026-10-01T12:00:00+07:00",
        "coverage": {
            "start": "2020-01-01",
            "end": SNAPSHOT,
            "transition_review": "COMPLETE",
        },
        "ordinary_conditions": list(conditions),
        "transitions": list(transitions),
        "source_spans": [_proof(target)] if proofs is None else proofs,
    }


def _rules(policies):
    return {
        "schema_version": 1,
        "namespace": "expand",
        "snapshot_cutoff": SNAPSHOT,
        "logical_units_sha256": UNITS_SHA256,
        "policies": policies,
    }


def _run(plan, units, rules):
    return produce_applicability(
        plan,
        units,
        rules,
        snapshot_cutoff=SNAPSHOT,
        units_sha256=UNITS_SHA256,
    )


def _predicate(fact_type, value_type, operator, value):
    return {
        "fact_type": fact_type,
        "value_type": value_type,
        "operator": operator,
        "value": value,
    }


def _branch(rule, outcome, *, start="2023-01-01", end="2024-12-31", conditions=()):
    return {
        "rule_version_id": rule["source_entity_id"],
        "outcome": outcome,
        "legal_interval": {"start": start, "end": end},
        "conditions": list(conditions),
    }


def test_ordinary_predicates_are_issue_scoped_three_valued_and_keep_used_fact_ids():
    amount = _predicate("AMOUNT", "NUMBER", "GE", 10)
    facts = [
        _fact("time-1", "DATE", "2024-01-01"),
        _fact("amount-1", "AMOUNT", 10),
        _fact("amount-1-copy", "AMOUNT", 10.0),
        _fact("other-issue", "AMOUNT", 12),
    ]
    plan = _plan(
        ["2024-01-01", "2024-01-01"],
        facts,
        fact_ids=[["time-1", "amount-1", "amount-1-copy"], ["time-1"]],
        time_fact_ids=[["time-1"], ["time-1"]],
    )
    unit = _unit("version-1", "2020-01-01", "2025-01-01")
    policy = _policy(unit, conditions=[amount])

    result = _run(plan, [unit], _rules([policy]))

    rows = result["receipt"]["decisions"]
    assert [(row["status"], row["reason_code"]) for row in rows] == [
        ("TRUE", "ELIGIBLE_ORDINARY"),
        ("UNKNOWN", "MISSING_CASE_FACT"),
    ]
    assert rows[0]["case_fact_ids"] == ["time-1", "amount-1", "amount-1-copy"]
    assert result["evaluations"][1]["transition_branches"] == []


def test_false_condition_dominates_an_unknown_condition():
    facts = [_fact("no", "ELIGIBLE", True)]
    plan = _plan(["2024-01-01"], facts)
    unit = _unit("version-1", "2020-01-01", "2025-01-01")
    policy = _policy(
        unit,
        conditions=[
            _predicate("ELIGIBLE", "BOOLEAN", "EQ", False),
            _predicate("MISSING", "STRING", "EQ", "present"),
        ],
    )

    result = _run(plan, [unit], _rules([policy]))

    row = result["receipt"]["decisions"][0]
    assert row["status"] == "FALSE"
    assert row["reason_code"] == "PREDICATE_FALSE"
    assert result["evaluations"][0]["predicates"] == [
        {"fact_type": "ELIGIBLE", "status": "FALSE", "case_fact_ids": ["no"]},
        {"fact_type": "MISSING", "status": "UNKNOWN", "case_fact_ids": []},
    ]


def test_conflicting_typed_facts_are_unknown():
    facts = [_fact("yes", "ELIGIBLE", True), _fact("no", "ELIGIBLE", False)]
    plan = _plan(["2024-01-01"], facts)
    unit = _unit("version-1", "2020-01-01", "2025-01-01")
    policy = _policy(unit, conditions=[_predicate("ELIGIBLE", "BOOLEAN", "EQ", True)])

    row = _run(plan, [unit], _rules([policy]))["receipt"]["decisions"][0]

    assert (row["status"], row["reason_code"]) == ("UNKNOWN", "AMBIGUOUS_CASE_FACT")


@pytest.mark.parametrize("outcome, expected", [("APPLY", "TRUE"), ("EXCLUDE", "FALSE")])
def test_reviewed_transition_applies_to_expired_version_without_changing_interval(
    outcome, expected
):
    plan = _plan(["2024-06-01"], [_fact("event-1", "EVENT", True)])
    target = _unit("version-old", "2020-01-01", "2023-01-01")
    rule = _unit(
        "version-rule", "2020-01-01", "2022-01-01", status="VERIFIED_LEGISLATIVE_TRANSITION"
    )
    policy = _policy(
        target,
        transitions=[
            _branch(
                rule,
                outcome,
                start="2024-01-01",
                end="2024-12-31",
                conditions=[_predicate("EVENT", "BOOLEAN", "EQ", True)],
            )
        ],
        proofs=[_proof(target), _proof(rule)],
    )

    result = _run(plan, [target, rule], _rules([policy]))

    row = result["receipt"]["decisions"][0]
    expected_status = "TRUE" if expected == "TRUE" else "FALSE"
    assert row["status"] == expected_status
    assert row["basis"] == "TRANSITION"
    assert row["rule_version_ids"] == ["version-rule"]
    assert target["temporal"]["legal_interval"]["valid_to"] == "2023-01-01"
    assert result["evaluations"][0]["transition_branches"][0]["status"] == "TRUE"


def test_transition_conflict_and_unknown_branch_fail_closed_with_trace_reason():
    facts = [_fact("event-1", "EVENT", True)]
    plan = _plan(["2024-06-01"], facts)
    target = _unit("version-old", "2020-01-01", "2023-01-01")
    apply_rule = _unit(
        "rule-apply", "2020-01-01", "2022-01-01", status="VERIFIED_LEGISLATIVE_TRANSITION"
    )
    exclude_rule = _unit(
        "rule-exclude", "2020-01-01", "2022-01-01", status="VERIFIED_LEGISLATIVE_TRANSITION"
    )
    apply = _branch(
        apply_rule,
        "APPLY",
        conditions=[_predicate("EVENT", "BOOLEAN", "EQ", True)],
    )
    exclude = _branch(
        exclude_rule,
        "EXCLUDE",
        conditions=[_predicate("EVENT", "BOOLEAN", "EQ", True)],
    )
    proofs = [_proof(target), _proof(apply_rule), _proof(exclude_rule)]
    conflict_policy = _policy(target, transitions=[apply, exclude], proofs=proofs)
    conflict = _run(plan, [target, apply_rule, exclude_rule], _rules([conflict_policy]))
    conflict_row = conflict["receipt"]["decisions"][0]
    assert (conflict_row["status"], conflict_row["reason_code"]) == (
        "UNKNOWN",
        "TRANSITION_CONFLICT",
    )

    unknown_exclude = _branch(
        exclude_rule,
        "EXCLUDE",
        conditions=[_predicate("MISSING", "BOOLEAN", "EQ", True)],
    )
    unknown_policy = _policy(target, transitions=[apply, unknown_exclude], proofs=proofs)
    unknown = _run(plan, [target, apply_rule, exclude_rule], _rules([unknown_policy]))
    unknown_row = unknown["receipt"]["decisions"][0]
    assert (unknown_row["status"], unknown_row["reason_code"]) == (
        "UNKNOWN",
        "TRANSITION_CONDITIONS_UNKNOWN",
    )
    assert unknown["evaluations"][0]["transition_branches"][1]["reason_code"] == (
        "MISSING_CASE_FACT"
    )


def test_transition_window_is_issue_specific_and_out_of_window_skips_fact_read():
    plan = _plan(
        ["2022-06-01", "2024-06-01"],
        [_fact("event-1", "EVENT", True)],
    )
    target = _unit("version-1", "2020-01-01", "2025-01-01")
    rule = _unit(
        "version-rule", "2020-01-01", "2022-01-01", status="VERIFIED_LEGISLATIVE_TRANSITION"
    )
    policy = _policy(
        target,
        transitions=[
            _branch(
                rule,
                "EXCLUDE",
                start="2023-01-01",
                end="2024-12-31",
                conditions=[_predicate("EVENT", "BOOLEAN", "EQ", True)],
            )
        ],
        proofs=[_proof(target), _proof(rule)],
    )

    result = _run(plan, [target, rule], _rules([policy]))

    target_rows = [
        row
        for row in result["receipt"]["decisions"]
        if row["source_entity_id"] == target["source_entity_id"]
    ]
    assert [row["status"] for row in target_rows] == ["TRUE", "FALSE"]
    assert result["evaluations"][0]["transition_branches"][0]["reason_code"] == (
        "NOT_IN_TRANSITION_WINDOW"
    )
    assert result["evaluations"][0]["transition_branches"][0]["predicates"] == []


def test_history_uses_interval_overlap_without_ordinary_fact_predicates():
    plan = _history_plan("2023-12-01", "2024-02-01")
    target = _unit("version-old", "2020-01-01", "2024-01-15")
    impossible = _predicate("MISSING", "BOOLEAN", "EQ", True)
    policy = _policy(target, conditions=[impossible])

    result = _run(plan, [target], _rules([policy]))

    row = result["receipt"]["decisions"][0]
    assert (row["status"], row["basis"], row["reason_code"]) == (
        "TRUE",
        "HISTORY",
        "HISTORY_INTERVAL_OVERLAP",
    )
    assert result["evaluations"][0]["predicates"] == []


@pytest.mark.parametrize(
    ("change", "reason"),
    [
        ("candidate_policy", "POLICY_NOT_VERIFIED"),
        ("candidate_target", "UNVERIFIED_TARGET"),
        ("disabled_target", "NORMATIVE_RETRIEVAL_DISABLED"),
        ("incomplete_coverage", "POLICY_COVERAGE_INCOMPLETE"),
        ("conflict_coverage", "POLICY_COVERAGE_CONFLICT"),
        ("missing_target_proof", "MISSING_SOURCE_PROOF"),
        ("unknown_end", "UNKNOWN_EFFECTIVITY_BOUND"),
    ],
)
def test_policy_and_provenance_gates_return_unknown(change, reason):
    plan = _plan(["2024-01-01"])
    unit = _unit("version-1", "2020-01-01", "2025-01-01")
    policy = _policy(unit)
    if change == "candidate_policy":
        policy["verification_status"] = "CANDIDATE"
    elif change == "candidate_target":
        unit["verification_status"] = "CANDIDATE"
    elif change == "disabled_target":
        unit["normative_retrieval_eligible"] = False
    elif change == "incomplete_coverage":
        policy["coverage"]["transition_review"] = "UNKNOWN"
    elif change == "conflict_coverage":
        policy["coverage"]["transition_review"] = "CONFLICT"
    elif change == "missing_target_proof":
        policy["source_spans"] = []
    else:
        unit["temporal"]["legal_interval"]["end_bound_state"] = "UNKNOWN"

    row = _run(plan, [unit], _rules([policy]))["receipt"]["decisions"][0]
    assert (row["status"], row["reason_code"]) == ("UNKNOWN", reason)


@pytest.mark.parametrize(
    ("change", "reason"),
    [("candidate_rule", "UNVERIFIED_RULE"), ("missing_rule_proof", "MISSING_RULE_SOURCE_PROOF")],
)
def test_every_transition_branch_needs_verified_rule_proof_even_outside_its_window(change, reason):
    plan = _plan(["2024-06-01"])
    target = _unit("version-1", "2020-01-01", "2025-01-01")
    rule = _unit(
        "version-rule",
        "2020-01-01",
        "2022-01-01",
        status="CANDIDATE" if change == "candidate_rule" else "VERIFIED_LEGISLATIVE_TRANSITION",
    )
    proofs = [_proof(target)] if change == "missing_rule_proof" else [_proof(target), _proof(rule)]
    policy = _policy(
        target,
        transitions=[_branch(rule, "APPLY", start="2025-01-01", end="2025-12-31")],
        proofs=proofs,
    )

    row = _run(plan, [target, rule], _rules([policy]))["receipt"]["decisions"][0]

    assert (row["status"], row["reason_code"]) == ("UNKNOWN", reason)


@pytest.mark.parametrize("binding", ["snapshot", "unit_hash", "unknown_target", "tampered_proof"])
def test_invalid_policy_bindings_and_proofs_raise_applicability_error(binding):
    plan = _plan(["2024-01-01"])
    unit = _unit("version-1", "2020-01-01", "2025-01-01")
    policy = _policy(unit)
    rules = _rules([policy])
    if binding == "snapshot":
        rules["snapshot_cutoff"] = "2026-09-03"
    elif binding == "unit_hash":
        rules["logical_units_sha256"] = "d" * 64
    elif binding == "unknown_target":
        policy["source_entity_id"] = "missing-version"
    else:
        policy["source_spans"][0]["artifact_sha256"] = "e" * 64

    with pytest.raises(ApplicabilityError):
        _run(plan, [unit], rules)


def test_verified_ordinary_interval_needs_no_manual_query_policy():
    plan = _plan(["2024-01-01"])
    version = _unit("version-1", "2020-01-01", "2025-01-01")
    action = _unit("action-1", "2020-01-01", "2025-01-01", unit_type="LEGISLATIVE_ACTION")

    result = _run(plan, [version, action], _rules([]))

    assert [(row["status"], row["reason_code"]) for row in result["receipt"]["decisions"]] == [
        ("TRUE", "ELIGIBLE_ORDINARY"),
        ("UNKNOWN", "UNVERIFIED_SUPPORT_SOURCE"),
    ]


def test_ordinary_policy_rejects_malformed_typed_fact_as_unknown():
    plan = _plan(["2024-01-01"], [_fact("fact-1", "AMOUNT", "ten")])
    unit = _unit("version-1", "2020-01-01", "2025-01-01")
    policy = _policy(unit, conditions=[_predicate("AMOUNT", "NUMBER", "GE", 10)])

    result = _run(plan, [unit], _rules([policy]))

    row = result["receipt"]["decisions"][0]
    assert (row["status"], row["reason_code"]) == ("UNKNOWN", "CASE_FACT_TYPE_MISMATCH")


def test_rules_hash_is_present_for_reviewed_envelope_and_none_when_absent():
    plan = _plan(["2024-01-01"])
    unit = _unit("version-1", "2020-01-01", "2025-01-01")
    reviewed = _run(plan, [unit], _rules([_policy(unit)]))
    absent = _run(plan, [unit], None)

    assert len(reviewed["rules_sha256"]) == 64
    assert absent["rules_sha256"] is None
    assert absent["receipt"]["decisions"][0]["reason_code"] == "ELIGIBLE_ORDINARY"


def test_automatic_ordinary_never_opens_unknown_end_bound():
    plan = _plan(["2024-01-01"])
    unit = _unit("version-1", "2020-01-01", "2025-01-01")
    interval = unit["temporal"]["legal_interval"]
    interval.update(valid_to=None, end_bound_state="UNKNOWN")
    before = deepcopy(unit)
    result = _run(plan, [unit], None)
    assert result["receipt"]["decisions"][0]["status"] == "UNKNOWN"
    assert interval["valid_to"] is None and interval["end_bound_state"] == "UNKNOWN"
    assert unit == before


def test_official_document_status_cannot_promote_unknown_end_or_disabled_version():
    plan = _plan(["2024-01-01"])
    unit = _unit("version-1", "2020-01-01", "2025-01-01")
    _official_document_status(unit)

    for eligible, policy_reason in (
        (True, "UNKNOWN_EFFECTIVITY_BOUND"),
        (False, "NORMATIVE_RETRIEVAL_DISABLED"),
    ):
        unit["normative_retrieval_eligible"] = eligible
        before = deepcopy(unit)
        automatic = _run(plan, [unit], None)["receipt"]["decisions"][0]
        reviewed = _run(plan, [unit], _rules([_policy(unit)]))["receipt"]["decisions"][0]

        assert (automatic["status"], automatic["reason_code"]) == (
            "UNKNOWN",
            "UNKNOWN_EFFECTIVITY_BOUND",
        )
        assert (reviewed["status"], reviewed["reason_code"]) == ("UNKNOWN", policy_reason)
        assert unit == before

    unit["normative_retrieval_eligible"] = True
    unit["temporal"]["official_status_assertion"]["status_raw"] = "Hết hiệu lực toàn bộ"
    automatic = _run(plan, [unit], None)["receipt"]["decisions"][0]
    reviewed = _run(plan, [unit], _rules([_policy(unit)]))["receipt"]["decisions"][0]
    assert (automatic["status"], automatic["reason_code"]) == (
        "FALSE",
        "OFFICIAL_METADATA_NOT_IN_FORCE",
    )
    assert (reviewed["status"], reviewed["reason_code"]) == (
        "UNKNOWN",
        "OFFICIAL_METADATA_CONFLICT",
    )


@pytest.mark.parametrize(
    ("query_date", "transition_review", "interval_status", "expected"),
    [
        ("2024-06-01", "COMPLETE", "VERIFIED_START_END_UNKNOWN", "TRUE"),
        ("2025-01-01", "COMPLETE", "VERIFIED_START_END_UNKNOWN", "UNKNOWN"),
        ("2024-06-01", "UNKNOWN", "VERIFIED_START_END_UNKNOWN", "UNKNOWN"),
        ("2024-06-01", "CONFLICT", "VERIFIED_START_END_UNKNOWN", "UNKNOWN"),
        ("2024-06-01", "COMPLETE", "CONFLICT", "ERROR"),
    ],
)
def test_reviewed_window_is_finite_and_preserves_unknown_interval(
    query_date, transition_review, interval_status, expected
):
    unit = _unit("version-1", "2020-01-01", None)
    unit["normative_retrieval_eligible"] = False
    unit["temporal"].update(
        reviewed_window_candidate=True,
        source_role="NORMATIVE_DOCUMENT",
        upstream_temporal_disabled=False,
    )
    unit["temporal"]["legal_interval"].update(
        end_bound_state="UNKNOWN", verification_status=interval_status
    )
    policy = _policy(unit)
    policy["coverage"].update(
        start="2024-01-01",
        end="2024-12-31",
        transition_review=transition_review,
        effectivity_review="VERIFIED_QUERY_WINDOW",
    )
    before = deepcopy(unit)
    if expected == "ERROR":
        with pytest.raises(ApplicabilityError, match="conflicts with target interval"):
            _run(_plan([query_date]), [unit], _rules([policy]))
    else:
        result = _run(_plan([query_date]), [unit], _rules([policy]))
        assert result["receipt"]["decisions"][0]["status"] == expected
    assert unit == before


@pytest.mark.parametrize(
    "mutate",
    [
        lambda policy: policy.update(verification_status=[]),
        lambda policy: policy["coverage"].update(transition_review={}),
        lambda policy: policy["ordinary_conditions"].append(
            {"fact_type": "X", "value_type": [], "operator": "EQ", "value": 1}
        ),
    ],
)
def test_malformed_enums_raise_applicability_error(mutate):
    plan = _plan(["2024-01-01"])
    unit = _unit("version-1", "2020-01-01", "2025-01-01")
    policy = _policy(unit)
    mutate(policy)

    with pytest.raises(ApplicabilityError):
        _run(plan, [unit], _rules([policy]))
