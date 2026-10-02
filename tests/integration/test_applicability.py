import hashlib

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


def _unknown_end_window_candidate(unit):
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


def _official_status(
    unit,
    *,
    status="Còn hiệu lực",
    source_updated_at="2024-01-01T21:39:56",
    observed_at="2024-02-01T00:00:00+00:00",
    source_role="NORMATIVE_DOCUMENT",
    blocked=False,
    cross_artifact=False,
    assertion_document_id="document-1",
):
    provenance = unit["provenance"]
    unit["temporal"].update(
        document_id="document-1",
        source_role="NORMATIVE_DOCUMENT",
        ordinary_metadata_blocked=blocked,
    )
    unit["temporal"]["legal_interval"]["bound_scope"] = "DOCUMENT"
    unit["temporal"]["official_status_assertion"] = {
        "status_raw": status,
        "assertion_id": "assertion:official-status",
        "artifact_id": "status-artifact" if cross_artifact else provenance["artifact_id"],
        "artifact_sha256": "d" * 64 if cross_artifact else provenance["artifact_sha256"],
        "artifact_locator": "$.data.effStatus.name",
        "bound_scope": "DOCUMENT",
        "observed_at": observed_at,
        "source_role": source_role,
        "source_updated_at": source_updated_at,
        "source_updated_at_locator": "$.data.updatedDate",
        "document_id": assertion_document_id,
    }
    return unit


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


def test_candidate_transition_rule_needs_its_own_source_content_proof():
    plan = _plan(["2024-06-01"], [_fact("event-1", "EVENT", True)])
    target = _unit("version-old", "2020-01-01", "2023-01-01")
    rule = _source_content_verified(
        _unit(
            "version-rule",
            "2020-01-01",
            "2022-01-01",
            status="CANDIDATE_TRANSITION_UNRESOLVED",
        )
    )
    policy = _policy(
        target,
        transitions=[
            _branch(
                rule,
                "APPLY",
                start="2024-01-01",
                end="2024-12-31",
                conditions=[_predicate("EVENT", "BOOLEAN", "EQ", True)],
            )
        ],
        proofs=[_proof(target), _proof(rule)],
    )

    result = _run(plan, [target, rule], _rules([policy]))
    rule.pop("source_content_verification")
    blocked = _run(plan, [target, rule], _rules([policy]))

    assert result["receipt"]["decisions"][0]["status"] == "TRUE"
    assert result["receipt"]["decisions"][0]["basis"] == "TRANSITION"
    assert blocked["receipt"]["decisions"][0]["reason_code"] == "UNVERIFIED_RULE"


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


def test_candidate_content_proof_supports_ordinary_query_without_policy():
    plan = _plan(["2024-01-01"], [_fact("event-1", "EVENT", True)])
    target = _source_content_verified(
        _unit("version-1", "2020-01-01", "2025-01-01", status="CANDIDATE_TRANSITION_UNRESOLVED")
    )
    policy = _policy(target)

    with_policy = _run(plan, [target], _rules([policy]))
    without_policy = _run(plan, [target], None)

    assert with_policy["receipt"]["decisions"][0]["status"] == "TRUE"
    assert with_policy["receipt"]["decisions"][0]["source_spans"] == [_proof(target)]
    assert without_policy["receipt"]["decisions"][0]["status"] == "TRUE"
    assert without_policy["receipt"]["decisions"][0]["reason_code"] == "ELIGIBLE_ORDINARY"
    assert without_policy["receipt"]["decisions"][0]["source_spans"] == [_proof(target)]
    assert without_policy["receipt"]["decisions"][0]["case_fact_ids"] == []
    unresolved = _policy(target, status="UNKNOWN")
    unresolved_row = _run(plan, [target], _rules([unresolved]))["receipt"]["decisions"][0]
    assert (unresolved_row["status"], unresolved_row["reason_code"]) == (
        "UNKNOWN",
        "POLICY_NOT_VERIFIED",
    )


@pytest.mark.parametrize(
    ("legal_as_of", "expected_status", "expected_reason"),
    [
        ("2019-12-31", "FALSE", "OUTSIDE_EFFECTIVITY"),
        ("2020-01-01", "TRUE", "ELIGIBLE_ORDINARY"),
        ("2025-01-01", "FALSE", "OUTSIDE_EFFECTIVITY"),
    ],
)
def test_missing_policy_uses_verified_interval_for_ordinary_applicability(
    legal_as_of, expected_status, expected_reason
):
    plan = _plan([legal_as_of])
    target = _unit("version-1", "2020-01-01", "2025-01-01")

    row = _run(plan, [target], None)["receipt"]["decisions"][0]

    assert (row["status"], row["reason_code"]) == (expected_status, expected_reason)
    assert row["source_spans"] == [_proof(target)]


def test_official_document_status_allows_only_its_confirmed_unknown_end_point():
    plan = _plan(["2024-01-15"])
    target = _source_content_verified(
        _official_status(
            _unknown_end_window_candidate(
                _unit("version-1", "2020-01-01", None, status="CANDIDATE_TRANSITION_UNRESOLVED")
            )
        )
    )
    target["temporal"]["legal_interval"].pop("bound_scope")

    row = _run(plan, [target], None)["receipt"]["decisions"][0]

    assert (row["status"], row["reason_code"]) == ("TRUE", "ELIGIBLE_OFFICIAL_METADATA")
    assert row["source_spans"] == [_proof(target)]
    assert target["temporal"]["legal_interval"]["valid_to"] is None
    assert target["temporal"]["legal_interval"]["end_bound_state"] == "UNKNOWN"

    cross_artifact = _source_content_verified(
        _official_status(
            _unknown_end_window_candidate(
                _unit("version-2", "2020-01-01", None, status="CANDIDATE_TRANSITION_UNRESOLVED")
            ),
            cross_artifact=True,
        )
    )
    cross_row = _run(_plan(["2024-01-15"]), [cross_artifact], None)["receipt"]["decisions"][0]
    assert (cross_row["status"], cross_row["reason_code"]) == (
        "TRUE",
        "ELIGIBLE_OFFICIAL_METADATA",
    )
    assertion = target["temporal"]["official_status_assertion"]
    assertion["artifact_sha256"] = "e" * 64
    bad_sha_row = _run(_plan(["2024-01-15"]), [target], None)["receipt"]["decisions"][0]
    assert (bad_sha_row["status"], bad_sha_row["reason_code"]) == (
        "UNKNOWN",
        "UNKNOWN_METADATA_TIME",
    )
    cross_artifact["temporal"]["official_status_assertion"]["document_id"] = "other-document"
    mismatched_row = _run(_plan(["2024-01-15"]), [cross_artifact], None)["receipt"]["decisions"][0]
    assert (mismatched_row["status"], mismatched_row["reason_code"]) == (
        "UNKNOWN",
        "UNKNOWN_METADATA_TIME",
    )


@pytest.mark.parametrize(
    ("legal_as_of", "source_updated_at", "observed_at", "blocked", "source_role", "status"),
    [
        (
            "2023-12-31",
            "2024-01-01",
            "2024-02-01T00:00:00+00:00",
            False,
            "NORMATIVE_DOCUMENT",
            "Còn hiệu lực",
        ),
        (
            "2024-02-02",
            "2024-01-01",
            "2024-02-01T00:00:00+00:00",
            False,
            "NORMATIVE_DOCUMENT",
            "Còn hiệu lực",
        ),
        (
            "2024-01-15",
            "2024-01-01",
            "2024-02-01T00:00:00+00:00",
            True,
            "NORMATIVE_DOCUMENT",
            "Còn hiệu lực",
        ),
        (
            "2024-01-15",
            "2024-01-01",
            "2024-02-01T00:00:00+00:00",
            False,
            "CONSOLIDATED_TEXT",
            "Còn hiệu lực",
        ),
        (
            "2024-01-15",
            "not-a-date",
            "2024-02-01T00:00:00+00:00",
            False,
            "NORMATIVE_DOCUMENT",
            "Còn hiệu lực",
        ),
        (
            "2024-01-15",
            "2024-01-01",
            "2024-02-01T00:00:00+00:00",
            False,
            "NORMATIVE_DOCUMENT",
            "Hết hiệu lực một phần",
        ),
    ],
)
def test_official_document_status_keeps_unknown_outside_valid_point_scope(
    legal_as_of, source_updated_at, observed_at, blocked, source_role, status
):
    plan = _plan([legal_as_of])
    target = _source_content_verified(
        _official_status(
            _unknown_end_window_candidate(
                _unit("version-1", "2020-01-01", None, status="CANDIDATE_TRANSITION_UNRESOLVED")
            ),
            status=status,
            source_updated_at=source_updated_at,
            observed_at=observed_at,
            blocked=blocked,
            source_role=source_role,
        )
    )

    row = _run(plan, [target], None)["receipt"]["decisions"][0]

    expected_reason = "OFFICIAL_METADATA_BLOCKED" if blocked else "UNKNOWN_METADATA_TIME"
    assert (row["status"], row["reason_code"]) == ("UNKNOWN", expected_reason)


def test_full_expiry_status_is_a_dated_ordinary_false_not_an_open_end():
    plan = _plan(["2024-01-15"])
    target = _source_content_verified(
        _official_status(
            _unknown_end_window_candidate(
                _unit("version-1", "2020-01-01", None, status="CANDIDATE_TRANSITION_UNRESOLVED")
            ),
            status="Hết hiệu lực toàn bộ",
        )
    )

    row = _run(plan, [target], None)["receipt"]["decisions"][0]

    assert (row["status"], row["reason_code"]) == ("FALSE", "OFFICIAL_METADATA_NOT_IN_FORCE")
    assert target["temporal"]["legal_interval"]["valid_to"] is None
    assert target["temporal"]["legal_interval"]["end_bound_state"] == "UNKNOWN"
    policy = _policy(target)
    policy["coverage"].update(end=SNAPSHOT, effectivity_review="VERIFIED_QUERY_WINDOW")
    conflict_row = _run(plan, [target], _rules([policy]))["receipt"]["decisions"][0]

    assert (conflict_row["status"], conflict_row["reason_code"]) == (
        "UNKNOWN",
        "OFFICIAL_METADATA_CONFLICT",
    )


def test_nonordinary_bases_keep_their_own_temporal_semantics():
    plan = _plan(["2024-06-01"], [_fact("event-1", "EVENT", True)])
    target = _official_status(
        _unit("version-old", "2020-01-01", "2023-01-01"), status="Hết hiệu lực toàn bộ"
    )
    rule = _unit(
        "version-rule", "2020-01-01", "2022-01-01", status="VERIFIED_LEGISLATIVE_TRANSITION"
    )
    policy = _policy(
        target,
        transitions=[_branch(rule, "APPLY", start="2024-01-01", end="2024-12-31", conditions=[])],
        proofs=[_proof(target), _proof(rule)],
    )

    row = _run(plan, [target, rule], _rules([policy]))["receipt"]["decisions"][0]

    assert (row["status"], row["basis"], row["reason_code"]) == (
        "TRUE",
        "TRANSITION",
        "ELIGIBLE_TRANSITION",
    )
    plan = _history_plan("2024-01-01", "2024-01-20")
    history_target = _source_content_verified(
        _official_status(
            _unknown_end_window_candidate(
                _unit(
                    "version-history", "2020-01-01", None, status="CANDIDATE_TRANSITION_UNRESOLVED"
                )
            )
        )
    )
    history_row = _run(plan, [history_target], None)["receipt"]["decisions"][0]
    assert (history_row["status"], history_row["reason_code"]) == (
        "UNKNOWN",
        "UNKNOWN_EFFECTIVITY_BOUND",
    )


def test_reviewed_effectivity_window_is_copied_only_for_true_ordinary_decision():
    plan = _plan(["2021-01-01"], [_fact("eligible", "ELIGIBLE", True)])
    target = _source_content_verified(
        _unknown_end_window_candidate(
            _unit(
                "version-1",
                "2020-01-01",
                None,
                status="CANDIDATE_TRANSITION_UNRESOLVED",
            )
        )
    )
    condition = _predicate("ELIGIBLE", "BOOLEAN", "EQ", True)
    policy = _policy(target, conditions=[condition])
    policy["coverage"].update(end="2022-01-01", effectivity_review="VERIFIED_QUERY_WINDOW")

    result = _run(plan, [target], _rules([policy]))

    row = result["receipt"]["decisions"][0]
    assert row["status"] == "TRUE"
    assert row["reviewed_coverage"] == {
        "policy_id": policy["policy_id"],
        "reviewer": policy["reviewer"],
        "decided_at": policy["decided_at"],
        **policy["coverage"],
    }
    assert target["temporal"]["legal_interval"]["end_bound_state"] == "UNKNOWN"
    assert target["temporal"]["legal_interval"]["valid_to"] is None


@pytest.mark.parametrize(
    ("facts", "conditions", "expected_status", "expected_reason"),
    [
        ([], [_predicate("MISSING", "BOOLEAN", "EQ", True)], "UNKNOWN", "MISSING_CASE_FACT"),
        (
            [_fact("no", "ELIGIBLE", False)],
            [_predicate("ELIGIBLE", "BOOLEAN", "EQ", True)],
            "FALSE",
            "PREDICATE_FALSE",
        ),
        (
            [_fact("yes", "ELIGIBLE", True), _fact("no", "ELIGIBLE", False)],
            [_predicate("ELIGIBLE", "BOOLEAN", "EQ", True)],
            "UNKNOWN",
            "AMBIGUOUS_CASE_FACT",
        ),
    ],
)
def test_reviewed_effectivity_window_does_not_override_ordinary_conditions(
    facts, conditions, expected_status, expected_reason
):
    plan = _plan(["2021-01-01"], facts)
    target = _source_content_verified(
        _unknown_end_window_candidate(
            _unit("version-1", "2020-01-01", None, status="CANDIDATE_TRANSITION_UNRESOLVED")
        )
    )
    policy = _policy(target, conditions=conditions)
    policy["coverage"].update(end="2022-01-01", effectivity_review="VERIFIED_QUERY_WINDOW")

    row = _run(plan, [target], _rules([policy]))["receipt"]["decisions"][0]

    assert (row["status"], row["reason_code"]) == (expected_status, expected_reason)
    assert "reviewed_coverage" not in row


def test_reviewed_effectivity_claim_cannot_extend_before_known_start_or_cross_conflict():
    plan = _plan(["2021-01-01"])
    target = _source_content_verified(
        _unknown_end_window_candidate(
            _unit("version-1", "2020-01-01", None, status="CANDIDATE_TRANSITION_UNRESOLVED")
        )
    )
    before_start = _policy(target)
    before_start["coverage"].update(start="2019-01-01", effectivity_review="VERIFIED_QUERY_WINDOW")
    with pytest.raises(ApplicabilityError, match="before target valid_from"):
        _run(plan, [target], _rules([before_start]))

    target["temporal"]["legal_interval"]["verification_status"] = "CONFLICT"
    conflicted = _policy(target)
    conflicted["coverage"]["effectivity_review"] = "VERIFIED_QUERY_WINDOW"
    with pytest.raises(ApplicabilityError, match="conflicts with target interval"):
        _run(plan, [target], _rules([conflicted]))


def test_transition_decision_with_unknown_end_stays_unknown():
    plan = _plan(["2024-06-01"], [_fact("event", "EVENT", True)])
    target = _source_content_verified(
        _unknown_end_window_candidate(
            _unit("version-old", "2020-01-01", None, status="CANDIDATE_TRANSITION_UNRESOLVED")
        )
    )
    rule = _unit(
        "version-rule", "2020-01-01", "2025-01-01", status="VERIFIED_LEGISLATIVE_TRANSITION"
    )
    policy = _policy(
        target,
        transitions=[
            _branch(
                rule,
                "APPLY",
                start="2024-01-01",
                end="2024-12-31",
                conditions=[_predicate("EVENT", "BOOLEAN", "EQ", True)],
            )
        ],
        proofs=[_proof(target), _proof(rule)],
    )
    policy["coverage"]["effectivity_review"] = "VERIFIED_QUERY_WINDOW"

    row = _run(plan, [target, rule], _rules([policy]))["receipt"]["decisions"][0]

    assert (row["status"], row["basis"], row["reason_code"]) == (
        "UNKNOWN",
        "TRANSITION",
        "UNKNOWN_EFFECTIVITY_BOUND",
    )
    assert "reviewed_coverage" not in row


def test_candidate_content_proof_history_requires_complete_policy_coverage():
    plan = _history_plan("2023-12-01", "2024-02-01")
    target = _source_content_verified(
        _unit("version-1", "2020-01-01", "2024-01-15", status="CANDIDATE_TRANSITION_UNRESOLVED")
    )
    policy = _policy(target)

    reviewed = _run(plan, [target], _rules([policy]))
    policy["coverage"]["start"] = "2024-01-01"
    short_window = _run(plan, [target], _rules([policy]))

    assert reviewed["receipt"]["decisions"][0]["status"] == "TRUE"
    assert reviewed["receipt"]["decisions"][0]["basis"] == "HISTORY"
    assert short_window["receipt"]["decisions"][0]["reason_code"] == (
        "POLICY_OUTSIDE_REVIEWED_WINDOW"
    )


@pytest.mark.parametrize(
    ("change", "reason"),
    [
        ("missing_proof", "UNVERIFIED_TARGET"),
        ("generic_candidate", "UNVERIFIED_TARGET"),
        ("wrong_primary_basis", "UNVERIFIED_TARGET"),
        ("unknown_primary", "UNVERIFIED_TARGET"),
        ("conflict_primary", "UNVERIFIED_TARGET"),
        ("rejected_primary", "UNVERIFIED_TARGET"),
        ("tampered_content_hash", "UNVERIFIED_TARGET"),
        ("tampered_proof_status", "UNVERIFIED_TARGET"),
        ("explicit_false", "NORMATIVE_RETRIEVAL_DISABLED"),
        ("unknown_coverage", "POLICY_COVERAGE_INCOMPLETE"),
        ("conflict_coverage", "POLICY_COVERAGE_CONFLICT"),
    ],
)
def test_candidate_content_proof_does_not_override_other_fail_closed_gates(change, reason):
    plan = _plan(["2024-01-01"])
    target = _source_content_verified(
        _unit("version-1", "2020-01-01", "2025-01-01", status="CANDIDATE")
    )
    policy = _policy(target)
    if change == "missing_proof":
        target.pop("source_content_verification")
    elif change == "generic_candidate":
        target["verification_status"] = "CANDIDATE"
    elif change == "wrong_primary_basis":
        target["verification_status"] = "CANDIDATE_IDENTITY_UNRESOLVED"
    elif change == "unknown_primary":
        target["verification_status"] = "UNKNOWN"
    elif change == "conflict_primary":
        target["verification_status"] = "CONFLICT"
    elif change == "rejected_primary":
        target["verification_status"] = "REJECTED"
    elif change == "tampered_content_hash":
        target["text_raw"] += " khác"
    elif change == "tampered_proof_status":
        target["source_content_verification"]["status"] = "CONFLICT"
    elif change == "explicit_false":
        target["normative_retrieval_eligible"] = False
    elif change == "unknown_coverage":
        policy["coverage"]["transition_review"] = "UNKNOWN"
    else:
        policy["coverage"]["transition_review"] = "CONFLICT"

    row = _run(plan, [target], _rules([policy]))["receipt"]["decisions"][0]

    assert row["status"] == "UNKNOWN"
    assert row["reason_code"] == reason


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


def test_missing_policy_uses_interval_but_unsupported_entities_remain_unknown():
    plan = _plan(["2024-01-01"])
    version = _unit("version-1", "2020-01-01", "2025-01-01")
    action = _unit("action-1", "2020-01-01", "2025-01-01", unit_type="LEGISLATIVE_ACTION")

    result = _run(plan, [version, action], _rules([]))

    assert [(row["status"], row["reason_code"]) for row in result["receipt"]["decisions"]] == [
        ("TRUE", "ELIGIBLE_ORDINARY"),
        ("UNKNOWN", "UNSUPPORTED_ENTITY_TYPE"),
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
