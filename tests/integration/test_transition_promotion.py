import hashlib
import inspect
import json
from copy import deepcopy
from pathlib import Path

import pytest

from labor_law_rag.temporal.promotion import (
    TransitionPromotionError,
    _materialize,
    _review_transition,
    promote_transitions,
)


def test_promotion_stage_accepts_review_resolution_path():
    assert "review_resolution_path" in inspect.signature(promote_transitions).parameters


def _fixture():
    transition = {
        "transition_candidate_id": "transition-1",
        "provision_id": "provision-1",
        "source_action_candidate_id": "action-candidate-1",
        "source_adjudication_id": "adjudication-1",
        "action_id": "action-1",
        "action_type": "AMEND",
        "effective_date": "2025-08-03",
        "target_resolution_status": "EXACT_UNIQUE",
        "content_status": "FULL_REPLACEMENT_EXTRACTED",
        "chain_status": "CHAIN_READY_REPLACEMENT",
        "predecessor_version_id": "version-old",
        "successor_version_id": "version-new",
        "artifact_id": "artifact-1",
        "artifact_locator": "$.elements[10]",
    }
    action = {
        "subject_id": "action-candidate-1",
        "selection_reason": "required_seed",
        "selection_basis": "REQUIRED_SEED",
        "asserting_document": {"document_id": "document-1"},
        "artifact_id": "artifact-1",
        "artifact_locator": "$.elements[10]",
    }
    adjudication = {
        "adjudication_id": "adjudication-1",
        "subject_id": "action-candidate-1",
        "decision": "VERIFIED",
        "review_evidence": {
            "artifact_id": "artifact-1",
            "artifact_locator": "$.elements[10]",
        },
    }
    effectivity = {
        "document_id": "document-1",
        "reconciliation_status": "VERIFIED_UNIQUE_SOURCE_DATE",
        "verified_dates": ["2025-08-03"],
        "evidence": [
            {
                "adjudication_id": "effectivity-adjudication-1",
                "artifact_id": "artifact-1",
                "artifact_locator": "$.elements[20]",
            }
        ],
    }
    adjustments = [
        {
            "transition_candidate_id": "transition-1",
            "version_id": "version-old",
            "adjustment_type": "END_AT",
            "valid_from": None,
            "valid_to": "2025-08-03",
            "start_bound_state": "UNCHANGED",
            "end_bound_state": "KNOWN",
        },
        {
            "transition_candidate_id": "transition-1",
            "version_id": "version-new",
            "adjustment_type": "START_AT",
            "valid_from": "2025-08-03",
            "valid_to": None,
            "start_bound_state": "KNOWN",
            "end_bound_state": "UNKNOWN",
        },
    ]
    return transition, action, adjudication, effectivity, adjustments


def _successor(version_id="version-new", provision_id="provision-1", text="Nội dung mới"):
    content_hash = hashlib.sha256(text.encode()).hexdigest()
    return {
        "version_id": version_id,
        "provision_id": provision_id,
        "text_normalized": text,
        "content_hash": content_hash,
        "evidence": [{"source_action_candidate_id": "action-candidate-1"}],
    }


def test_addition_promotes_start_without_ending_parent_or_open_ended_interval():
    transition, action, adjudication, effectivity, adjustments = _fixture()
    transition.update(
        action_type="ADD",
        chain_status="CHAIN_READY_ADDITION",
        target_resolution_status="EXACT_ANCHOR_MATCH",
        content_status="FULL_ADDITION_EXTRACTED",
        predecessor_version_id=None,
        predecessor_effectivity_status="NOT_APPLICABLE_ADDITION",
    )
    decision = _review_transition(transition, action, adjudication, effectivity, adjustments[1:])
    assert decision["legal_transition_decision"] == "VERIFIED"
    versions, intervals, actions = _materialize(
        [decision], [transition], [_successor()], adjustments[1:], [], [{"action_id": "action-1"}]
    )
    assert len(versions) == len(intervals) == 1
    assert intervals[0]["valid_from"] == "2025-08-03"
    assert intervals[0]["valid_to"] is None
    assert intervals[0]["end_bound_state"] == "UNKNOWN"
    assert actions[0]["ends_version_id"] is None
    assert (
        _review_transition(transition, action, adjudication, effectivity, adjustments)[
            "legal_transition_decision"
        ]
        != "VERIFIED"
    )


def test_review_ignores_bootstrap_scope_but_rejects_effectivity_mismatch():
    transition, action, adjudication, effectivity, adjustments = _fixture()

    verified = _review_transition(transition, action, adjudication, effectivity, adjustments)
    assert verified["legal_transition_decision"] == "VERIFIED"
    assert verified["labor_domain_status"] == "REQUIRES_SEPARATE_SOURCE_REVIEW"
    assert verified["normative_transition_eligible"] is True
    assert "normative_gold_eligible" not in verified

    bootstrap_action = deepcopy(action)
    bootstrap_action["selection_reason"] = "relation_candidate"
    bootstrap_action["selection_basis"] = "BOOTSTRAP_RELATION_CLOSURE_CANDIDATE"
    assert (
        _review_transition(transition, bootstrap_action, adjudication, effectivity, adjustments)[
            "legal_transition_decision"
        ]
        == "VERIFIED"
    )

    mismatched_effectivity = deepcopy(effectivity)
    mismatched_effectivity["verified_dates"] = ["2025-08-04"]
    rejected = _review_transition(
        transition, action, adjudication, mismatched_effectivity, adjustments
    )
    assert rejected["legal_transition_decision"] == "NEEDS_REVIEW"
    assert rejected["reason_codes"] == ["ACTION_EFFECTIVE_DATE_MISMATCH"]
    assert rejected["normative_transition_eligible"] is False


def test_review_accepts_unique_action_date_when_other_effectivity_candidate_needs_source():
    transition, action, adjudication, effectivity, adjustments = _fixture()
    effectivity["reconciliation_status"] = "PARTIAL_VERIFIED_SOURCE_DATE"
    decision = _review_transition(transition, action, adjudication, effectivity, adjustments)
    assert decision["legal_transition_decision"] == "VERIFIED"


def test_materialize_preserves_unknown_end_bound():
    transition, action, adjudication, effectivity, adjustments = _fixture()
    decision = _review_transition(transition, action, adjudication, effectivity, adjustments)
    versions, intervals, actions = _materialize(
        [decision],
        [transition],
        [
            _successor()
            | {
                "version_id": "version-new",
                "evidence": [
                    {"source_action_candidate_id": "action-candidate-1"},
                    {"source_action_candidate_id": "no-content-change-action"},
                ],
            }
        ],
        adjustments,
        [
            {
                "version_id": "version-old",
                "valid_from": "2020-01-01",
                "valid_to": None,
                "start_bound_state": "KNOWN",
                "end_bound_state": "UNKNOWN",
                "legal_basis_provision_id": "basis-1",
            }
        ],
        [{"action_id": "action-1", "normative_gold_eligible": False}],
    )

    assert versions[0]["verification_status"] == "VERIFIED_LEGISLATIVE_TRANSITION"
    assert versions[0]["evidence"] == [{"source_action_candidate_id": "action-candidate-1"}]
    assert [(row["version_id"], row["valid_from"], row["valid_to"]) for row in intervals] == [
        ("version-new", "2025-08-03", None),
        ("version-old", "2020-01-01", "2025-08-03"),
    ]
    assert intervals[0]["end_bound_state"] == "UNKNOWN"
    assert actions[0]["creates_version_id"] == "version-new"
    assert actions[0]["ends_version_id"] == "version-old"
    assert all("normative_gold_eligible" not in row for row in versions + intervals + actions)


def test_reviewed_out_transition_is_retained_as_decision_but_not_materialized():
    transition, action, adjudication, effectivity, adjustments = _fixture()
    decision = _review_transition(transition, action, adjudication, effectivity, adjustments)
    decision.update(
        review_case_id="TRANSITION_PROMOTION:transition-1",
        review_status="REVIEWED_OUT",
        review_resolution={"final_decision": "REVIEWED_OUT"},
        normative_transition_eligible=False,
    )

    versions, intervals, actions = _materialize(
        [decision],
        [transition],
        [_successor()],
        adjustments,
        [
            {
                "version_id": "version-old",
                "valid_from": "2020-01-01",
                "valid_to": None,
                "start_bound_state": "KNOWN",
                "end_bound_state": "UNKNOWN",
            }
        ],
        [{"action_id": "action-1"}],
    )

    assert decision["review_status"] == "REVIEWED_OUT"
    assert decision["review_resolution"]["final_decision"] == "REVIEWED_OUT"
    assert versions == []
    assert intervals == []
    assert actions == []


@pytest.mark.parametrize("mutation", ["provision", "hash", "version_id"])
def test_materialize_rejects_tampered_successor(tmp_path, mutation):
    transition, action, adjudication, effectivity, adjustments = _fixture()
    decision = _review_transition(transition, action, adjudication, effectivity, adjustments)
    candidate = _successor()
    if mutation == "provision":
        candidate["provision_id"] = "provision-other"
    elif mutation == "hash":
        candidate["content_hash"] = "0" * 64
    else:
        candidate["version_id"] = "provision-version:tampered"
    with pytest.raises(TransitionPromotionError, match="successor"):
        _materialize(
            [decision],
            [transition],
            [candidate],
            adjustments,
            [
                {
                    "version_id": "version-old",
                    "valid_from": "2020-01-01",
                    "valid_to": None,
                    "start_bound_state": "KNOWN",
                    "end_bound_state": "UNKNOWN",
                }
            ],
            [{"action_id": "action-1"}],
        )


def test_materialize_rejects_transition_after_known_base_end():
    transition, action, adjudication, effectivity, adjustments = _fixture()
    decision = _review_transition(transition, action, adjudication, effectivity, adjustments)
    with pytest.raises(TransitionPromotionError, match="base end"):
        _materialize(
            [decision],
            [transition],
            [_successor()],
            adjustments,
            [
                {
                    "version_id": "version-old",
                    "valid_from": "2020-01-01",
                    "valid_to": "2025-01-01",
                    "start_bound_state": "KNOWN",
                    "end_bound_state": "KNOWN",
                }
            ],
            [{"action_id": "action-1"}],
        )


def test_never_effective_predecessor_does_not_create_an_empty_interval():
    transition, action, adjudication, effectivity, adjustments = _fixture()
    transition["predecessor_effectivity_status"] = "NEVER_EFFECTIVE"
    adjustments = [row for row in adjustments if row["adjustment_type"] == "START_AT"]
    decision = _review_transition(transition, action, adjudication, effectivity, adjustments)

    _versions, intervals, actions = _materialize(
        [decision],
        [transition],
        [_successor() | {"version_id": "version-new"}],
        adjustments,
        [
            {
                "version_id": "version-old",
                "valid_from": "2025-08-03",
                "start_bound_state": "KNOWN",
            }
        ],
        [{"action_id": "action-1"}],
    )

    assert decision["legal_transition_decision"] == "VERIFIED"
    assert [row["version_id"] for row in intervals] == ["version-new"]
    assert actions[0]["ends_version_id"] == "version-old"


def test_reinstated_content_keeps_disjoint_intervals():
    transitions = [
        {
            "transition_candidate_id": "transition-1",
            "provision_id": "provision-1",
            "action_id": "action-1",
            "source_action_candidate_id": "action-1",
            "effective_date": "2017-03-30",
            "predecessor_version_id": "version-a",
            "successor_version_id": "version-b",
            "predecessor_effectivity_status": "ACTIVE_BEFORE_ACTION",
        },
        {
            "transition_candidate_id": "transition-2",
            "provision_id": "provision-1",
            "action_id": "action-2",
            "source_action_candidate_id": "action-2",
            "effective_date": "2023-02-15",
            "predecessor_version_id": "version-b",
            "successor_version_id": "version-a",
            "predecessor_effectivity_status": "ACTIVE_BEFORE_ACTION",
        },
    ]
    decisions = [
        {
            "transition_candidate_id": row["transition_candidate_id"],
            "legal_transition_decision": "VERIFIED",
        }
        for row in transitions
    ]
    adjustments = [
        {
            "transition_candidate_id": transition["transition_candidate_id"],
            "version_id": version_id,
            "adjustment_type": adjustment_type,
            "valid_from": transition["effective_date"] if adjustment_type == "START_AT" else None,
            "valid_to": transition["effective_date"] if adjustment_type == "END_AT" else None,
            "start_bound_state": "KNOWN" if adjustment_type == "START_AT" else "UNCHANGED",
            "end_bound_state": "UNKNOWN" if adjustment_type == "START_AT" else "KNOWN",
            "legal_basis_action_id": transition["action_id"],
        }
        for transition in transitions
        for version_id, adjustment_type in (
            (transition["predecessor_version_id"], "END_AT"),
            (transition["successor_version_id"], "START_AT"),
        )
    ]

    _, intervals, _ = _materialize(
        decisions,
        transitions,
        [
            {
                "version_id": "version-a",
                "provision_id": "provision-1",
                "text_normalized": "A",
                "content_hash": hashlib.sha256(b"A").hexdigest(),
                "evidence": [{"source_action_candidate_id": "action-2"}],
            },
            {
                "version_id": "version-b",
                "provision_id": "provision-1",
                "text_normalized": "B",
                "content_hash": hashlib.sha256(b"B").hexdigest(),
                "evidence": [{"source_action_candidate_id": "action-1"}],
            },
        ],
        adjustments,
        [
            {
                "version_id": "version-a",
                "valid_from": "2013-12-26",
                "start_bound_state": "KNOWN",
                "legal_basis_provision_id": "basis-a",
            }
        ],
        [{"action_id": "action-1"}, {"action_id": "action-2"}],
    )

    assert [(row["version_id"], row["valid_from"], row["valid_to"]) for row in intervals] == [
        ("version-a", "2013-12-26", "2017-03-30"),
        ("version-a", "2023-02-15", None),
        ("version-b", "2017-03-30", "2023-02-15"),
    ]


def _write_jsonl(path: Path, rows: list[dict]) -> str:
    content = "".join(
        json.dumps(row, ensure_ascii=False, separators=(",", ":")) + "\n" for row in rows
    )
    path.write_text(content, encoding="utf-8")
    return hashlib.sha256(content.encode()).hexdigest()


def test_runner_writes_checksum_bound_outputs(tmp_path):
    transition, action, adjudication, effectivity, adjustments = _fixture()
    adjudication_dir = tmp_path / "adjudication"
    reconstruction_dir = tmp_path / "reconstruction"
    transitions_dir = tmp_path / "transitions"
    output_dir = tmp_path / "promotion"
    for directory in (adjudication_dir, reconstruction_dir, transitions_dir):
        directory.mkdir()

    queue_sha = _write_jsonl(adjudication_dir / "priority_review_queue.jsonl", [action])
    adjudications_sha = _write_jsonl(adjudication_dir / "adjudications.jsonl", [adjudication])
    (adjudication_dir / "run.json").write_text(
        json.dumps(
            {
                "status": "SUCCEEDED",
                "catalog_sha256": "catalog-sha",
                "scope_config_sha256": "a" * 64,
                "output_sha256": {"priority_review_queue.jsonl": queue_sha},
            }
        )
    )
    (adjudication_dir / "decision_run.json").write_text(
        json.dumps(
            {
                "status": "SUCCEEDED",
                "queue_sha256": queue_sha,
                "output_sha256": {"adjudications.jsonl": adjudications_sha},
            }
        )
    )

    reconstruction_rows = {
        "provision_identities.jsonl": [{"provision_id": "provision-1"}],
        "provision_versions.jsonl": [_successor("version-old", "provision-1", "Nội dung cũ")],
        "document_effectivity.jsonl": [effectivity],
        "effectivity_intervals.jsonl": [
            {
                "version_id": "version-old",
                "valid_from": "2020-01-01",
                "valid_to": None,
                "start_bound_state": "KNOWN",
                "end_bound_state": "UNKNOWN",
                "legal_basis_provision_id": "basis-1",
            }
        ],
        "legislative_actions.jsonl": [{"action_id": "action-1", "normative_gold_eligible": False}],
    }
    reconstruction_sha = {
        name: _write_jsonl(reconstruction_dir / name, rows)
        for name, rows in reconstruction_rows.items()
    }
    (reconstruction_dir / "run.json").write_text(
        json.dumps(
            {
                "status": "SUCCEEDED",
                "catalog_sha256": "catalog-sha",
                "scope_config_sha256": "a" * 64,
                "output_sha256": reconstruction_sha,
            }
        )
    )

    transition_rows = {
        "provision_transition_candidates.jsonl": [transition],
        "successor_version_candidates.jsonl": [_successor()],
        "interval_adjustment_candidates.jsonl": adjustments,
    }
    transition_sha = {
        name: _write_jsonl(transitions_dir / name, rows) for name, rows in transition_rows.items()
    }
    (transitions_dir / "run.json").write_text(
        json.dumps(
            {
                "status": "SUCCEEDED",
                "catalog_sha256": "catalog-sha",
                "snapshot_cutoff": "2026-08-04",
                "inputs": {
                    "adjudication_queue": queue_sha,
                    "adjudication_adjudications.jsonl": adjudications_sha,
                    **{
                        f"reconstruction_{name}": checksum
                        for name, checksum in reconstruction_sha.items()
                    },
                },
                "output_sha256": transition_sha,
            }
        )
    )

    run = promote_transitions(adjudication_dir, reconstruction_dir, transitions_dir, output_dir)

    assert run["counts"] == {
        "legal_transition_decision:VERIFIED": 1,
        "normative_effectivity_intervals": 2,
        "normative_legislative_actions": 1,
        "normative_provision_versions": 1,
        "transition_promotion_decisions": 1,
    }
    assert run["scope_config_sha256"] == "a" * 64
    for name, expected in run["output_sha256"].items():
        assert hashlib.sha256((output_dir / name).read_bytes()).hexdigest() == expected
