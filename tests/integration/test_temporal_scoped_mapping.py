"""Kiểm scope mới qua consumer temporal, không mở thêm nguồn."""

import hashlib
import json
from collections import Counter
from io import StringIO

import pytest

from labor_law_rag.temporal import processing_scope, transitions
from labor_law_rag.temporal.action_coverage import _covered_row
from labor_law_rag.temporal.reconstruct import _provision_id, _write_structure_snapshot
from labor_law_rag.temporal.transitions import _addition_lifecycle_blockers


def _write(path, rows):
    path.write_text("".join(json.dumps(row) + "\n" for row in rows))
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _ledger(tmp_path, monkeypatch):
    rows = [
        {
            "provision_id": _provision_id(nid),
            "parent_id": _provision_id(parent) if parent else None,
            "document_id": doc,
            "source_node_candidate_id": nid,
        }
        for nid, parent, doc in [
            ("parent", None, "core"),
            ("child", "parent", "core"),
            ("outside", None, "outside"),
        ]
    ]
    inputs = {}
    for name, payload in {
        "provision_domain_decisions.jsonl": rows,
        "priority_review_queue.jsonl": [{"subject_id": "action"}],
        "action_provision_targets.jsonl": [
            {
                "source_action_candidate_id": "action",
                "target_document_id": doc,
                "candidate_provision_ids": [_provision_id(nid)],
            }
            for doc, nid in [("core", "child"), ("outside", "outside")]
        ],
    }.items():
        path = tmp_path / name
        inputs[name] = {"path": str(path), "sha256": _write(path, payload)}
    outputs = {}
    for name, payload in {
        "source_dependency_decisions.jsonl": [],
        "action_processing_decisions.jsonl": [
            {
                "source_action_candidate_id": "action",
                "processing_required": True,
                "consumers": ["C1"],
                "action_source_decision": "VERIFIED",
            }
        ],
    }.items():
        outputs[name] = _write(tmp_path / name, payload)
    (tmp_path / "run.json").write_text(
        json.dumps(
            {
                "stage": "SOURCE_DEPENDENCY_VERIFICATION",
                "status": "SUCCEEDED",
                "catalog_sha256": "catalog",
                "inputs": inputs,
                "output_sha256": outputs,
            }
        )
    )
    monkeypatch.setattr(processing_scope, "load_provision_domain_scope", lambda *args, **kwargs: {})
    monkeypatch.setattr(
        processing_scope,
        "scope_processing_documents",
        lambda *args: {
            "core": {"source_node_processing": {"parent": False, "child": True}},
            "outside": {"source_node_processing": {"outside": False}},
        },
    )
    return inputs


def test_scope_keeps_parent_and_incoming_action_but_stops_outside_target(tmp_path, monkeypatch):
    inputs = _ledger(tmp_path, monkeypatch)
    scope = processing_scope.load_processing_scope(
        tmp_path, "catalog", {"adjudication_queue": inputs["priority_review_queue.jsonl"]["sha256"]}
    )
    assert scope["node_ids"] == {"parent", "child"}
    assert scope["document_ids"] == {"core"}
    assert scope["action_pairs"] == {("action", "core")}
    with pytest.raises(ValueError, match="lineage"):
        processing_scope.load_processing_scope(tmp_path, "catalog", {"adjudication_queue": "stale"})


def test_scope_rejects_changed_ledger_output(tmp_path, monkeypatch):
    _ledger(tmp_path, monkeypatch)
    (tmp_path / "action_processing_decisions.jsonl").write_text("[]")
    with pytest.raises(ValueError, match="checksum"):
        processing_scope.load_processing_scope(tmp_path, "catalog", {})


@pytest.mark.parametrize(
    ("decision", "required", "expected"),
    [
        ("VERIFIED", True, {("action", "outside")}),
        ("NEEDS_SOURCE", True, set()),
        ("VERIFIED", False, set()),
        ("REJECTED", True, set()),
    ],
)
def test_source_evidence_does_not_expand_target_versions(
    tmp_path, monkeypatch, decision, required, expected
):
    _ledger(tmp_path, monkeypatch)
    path = tmp_path / "action_processing_decisions.jsonl"
    row = json.loads(path.read_text()) | {
        "source_node_candidate_id": "child",
        "action_source_decision": decision,
        "processing_required": required,
    }
    run = json.loads((tmp_path / "run.json").read_text())
    run["output_sha256"][path.name] = _write(path, [row])
    (tmp_path / "run.json").write_text(json.dumps(run))
    scope = processing_scope.load_processing_scope(tmp_path, "catalog", {})
    assert scope["source_evidence_pairs"] == expected
    assert scope["document_ids"] == {"core"}
    assert "outside" not in scope["node_ids"]
    assert ("action", "outside") not in scope["action_pairs"]


def test_incoming_source_anchor_does_not_reopen_outside_target_branch(tmp_path, monkeypatch):
    _ledger(tmp_path, monkeypatch)
    path = tmp_path / "action_processing_decisions.jsonl"
    row = json.loads(path.read_text()) | {"source_node_candidate_id": "outside"}
    digest = _write(path, [row])
    run = json.loads((tmp_path / "run.json").read_text())
    run["output_sha256"][path.name] = digest
    (tmp_path / "run.json").write_text(json.dumps(run))
    scope = processing_scope.load_processing_scope(tmp_path, "catalog", {})
    assert scope["node_ids"] == {"parent", "child", "outside"}
    assert scope["context_only_node_ids"] == {"outside"}
    assert scope["document_ids"] == {"core"}
    assert scope["action_pairs"] == {("action", "core")}


def test_context_identity_is_retained_without_creating_outside_version(tmp_path):
    nodes = [
        {
            "node_candidate_id": node_id,
            "document_id": document_id,
            "parent_node_candidate_id": None,
            "node_type": "ARTICLE",
            "node_order": index,
            "structure_path": [f"ARTICLE:{index}"],
            "direct_content": text,
            "direct_content_sha256": hashlib.sha256(text.encode()).hexdigest(),
            "direct_content_element_indexes": [index],
            "source_element_indexes": [index],
            "artifact_id": "raw",
            "source_locator": f"element:{index}",
            "source_content_sha256": "bound",
        }
        for index, (node_id, document_id, text) in enumerate(
            [
                ("source", "outside", "Sửa đổi Điều trong lõi."),
                ("target", "core", "Nội dung hợp đồng lao động."),
            ],
            1,
        )
    ]
    path = tmp_path / "structure.jsonl"
    _write(path, nodes)
    files = {
        name: StringIO()
        for name in [
            "provision_identities.jsonl",
            "provision_versions.jsonl",
            "effectivity_intervals.jsonl",
        ]
    }
    counts = Counter()
    _write_structure_snapshot(
        files,
        counts,
        {},
        path,
        selected_node_ids={"source", "target"},
        context_only_node_ids={"source"},
    )
    identities = [
        json.loads(line) for line in files["provision_identities.jsonl"].getvalue().splitlines()
    ]
    versions = [
        json.loads(line) for line in files["provision_versions.jsonl"].getvalue().splitlines()
    ]
    assert len(identities) == 2
    assert identities[0]["temporal_evidence_role"] == "ACTION_SOURCE_CONTEXT"
    assert {row["provision_id"] for row in versions} == {_provision_id("target")}
    assert counts["action_source_context_identities"] == 1
    assert counts["provision_identities_without_direct_content"] == 0


def test_pending_source_is_retained_only_for_affected_snapshot_document(tmp_path, monkeypatch):
    _ledger(tmp_path, monkeypatch)
    path = tmp_path / "action_processing_decisions.jsonl"
    digest = _write(
        path,
        [
            {
                "source_action_candidate_id": "action",
                "processing_required": True,
                "consumers": ["C1"],
                "action_source_decision": "NEEDS_SOURCE",
                "consumer_resolution_status": "UNKNOWN",
                "candidate_target_document_ids": ["core", "outside", "missing"],
            }
        ],
    )
    run = json.loads((tmp_path / "run.json").read_text())
    run["output_sha256"][path.name] = digest
    (tmp_path / "run.json").write_text(json.dumps(run))
    assert processing_scope.load_processing_scope(tmp_path, "catalog", {})[
        "pending_by_document"
    ] == {"core": {"action"}}


@pytest.mark.parametrize("operation", ["REPEAL", "REPLACE", "GLOBAL_TEXT_EDIT", "AFTER_KNOWN_END"])
def test_document_scope_emits_end_only_and_aggregate_is_not_applied_twice(
    tmp_path, monkeypatch, operation
):
    monkeypatch.setattr(
        transitions,
        "reconciliation_gate",
        lambda *args: {
            "snapshot_cutoff": "2026-09-04",
            "catalog_sha256": "test",
            "output_sha256": {},
        },
    )
    monkeypatch.setattr(
        transitions,
        "_load_adjudicated_candidates",
        lambda *args: (
            {},
            [({"subject_id": "action", "asserting_node_candidate_id": "source"}, {})],
        ),
    )
    action_type = (
        "AMEND"
        if operation == "GLOBAL_TEXT_EDIT"
        else "REPEAL"
        if operation == "AFTER_KNOWN_END"
        else operation
    )
    row = {
        "source_action_candidate_id": "action",
        "source_adjudication_id": "review",
        "target_document_id": "core",
        "action_type": action_type,
        "resolution_status": "EXACT_DOCUMENT_SCOPE",
        "reference_scope_complete": True,
        "target_scope_kind": "DOCUMENT",
        "document_scope_operation": "REPEAL" if operation == "AFTER_KNOWN_END" else operation,
        "scope_node_candidate_ids": ["target"],
        "candidate_provision_ids": [_provision_id("target")],
        "parsed_references": [],
        "artifact_id": "artifact",
        "artifact_locator": "source",
    }
    payloads = {
        "structure_candidates.jsonl": [
            {
                "node_candidate_id": "source",
                "direct_content": "Bãi bỏ toàn văn bản.",
                "parent_node_candidate_id": None,
            },
            {
                "node_candidate_id": "target",
                "structure_path": ["ARTICLE:1"],
                "parent_node_candidate_id": None,
            },
        ],
        "action_provision_targets.jsonl": [
            row,
            row
            | {
                "target_scope_kind": "AGGREGATE_CONTEXT",
                "resolution_status": "AGGREGATE_CHILD_ACTIONS",
                "aggregate_child_action_candidate_ids": ["child"],
                "candidate_provision_ids": [],
            },
        ],
        "legislative_actions.jsonl": [
            {
                "source_action_candidate_id": "action",
                "target_entity_id": "core",
                "action_id": "event",
                "effective_date": "2025-01-01",
            }
        ],
        "provision_versions.jsonl": [
            {"provision_id": _provision_id("target"), "version_id": "v-old"}
        ],
        "effectivity_intervals.jsonl": [
            {"version_id": "v-old", "start_bound_state": "KNOWN", "valid_from": "2020-01-01"}
        ],
    }
    for name, rows in payloads.items():
        if operation == "AFTER_KNOWN_END" and name == "effectivity_intervals.jsonl":
            rows[0].update(end_bound_state="KNOWN", valid_to="2024-01-01")
        _write(tmp_path / name, rows)
    output = tmp_path / "output"
    run = transitions.build_transition_candidates(
        tmp_path,
        tmp_path,
        tmp_path,
        tmp_path,
        tmp_path,
        tmp_path,
        tmp_path,
        tmp_path,
        tmp_path,
        output,
    )
    events = [
        json.loads(line)
        for line in (output / "provision_transition_candidates.jsonl").read_text().splitlines()
    ]
    assert len(events) == 1
    assert run["counts"]["aggregate_context_rows"] == 1
    assert events[0]["successor_version_id"] is None
    expected = (
        "BLOCKED_ACTION_AFTER_KNOWN_END"
        if operation == "AFTER_KNOWN_END"
        else (
            "BLOCKED_UNSUPPORTED_EVENT" if operation == "GLOBAL_TEXT_EDIT" else "CHAIN_READY_REPEAL"
        )
    )
    assert events[0]["chain_status"] == expected
    assert not events[0]["normative_transition_eligible"]


def test_document_repeal_after_addition_blocks_added_provision_lifecycle():
    addition = {
        "source_action_candidate_id": "add",
        "target_document_id": "core",
        "structure_key": ["ARTICLE:3"],
        "effective_date": "2024-01-01",
    }
    row = {
        "source_action_candidate_id": "repeal",
        "target_document_id": "core",
        "target_scope_kind": "DOCUMENT",
        "resolution_status": "EXACT_DOCUMENT_SCOPE",
        "reference_scope_complete": True,
        "scope_node_candidate_ids": ["old"],
        "parsed_references": [],
    }
    assert _addition_lifecycle_blockers(addition, [row], {("repeal", "core"): "2025-01-01"})
    assert not _addition_lifecycle_blockers(addition, [row], {("repeal", "core"): "2023-01-01"})


def test_coverage_accepts_document_anchor_without_closing_parent():
    row = {
        "action_type": "ADD",
        "resolution_status": "EXACT_DOCUMENT_ANCHOR",
        "reference_scope_complete": True,
        "addition_anchor_status": "EXACT_DOCUMENT_ANCHOR",
        "addition_anchors": [
            {"resolution_status": "EXACT_DOCUMENT_ANCHOR", "anchor_kind": "DOCUMENT"}
        ],
    }
    assert _covered_row(row)
    assert not _covered_row(row | {"reference_scope_complete": False})


def test_document_anchor_builds_new_article_without_predecessor_or_end_interval(
    tmp_path, monkeypatch
):
    monkeypatch.setattr(
        transitions,
        "reconciliation_gate",
        lambda *args: {
            "snapshot_cutoff": "2026-09-04",
            "catalog_sha256": "test",
            "output_sha256": {},
        },
    )
    monkeypatch.setattr(
        transitions,
        "_load_adjudicated_candidates",
        lambda *args: (
            {},
            [
                (
                    {"subject_id": "add", "asserting_node_candidate_id": "source"},
                    {"review_evidence": {"artifact_id": "raw", "artifact_locator": "source"}},
                )
            ],
        ),
    )
    text = "Bổ sung Điều 3 như sau: “Điều 3. Nội dung Điều mới.”"
    row = {
        "source_action_candidate_id": "add",
        "source_adjudication_id": "review",
        "target_document_id": "core",
        "action_type": "ADD",
        "target_scope_kind": "PROVISION",
        "resolution_status": "EXACT_DOCUMENT_ANCHOR",
        "reference_scope_complete": True,
        "candidate_provision_ids": [],
        "parsed_references": [],
        "addition_anchors": [
            {
                "new_structure_key": ["ARTICLE:3"],
                "resolution_status": "EXACT_DOCUMENT_ANCHOR",
                "anchor_kind": "DOCUMENT",
                "source_node_candidate_ids": [],
            }
        ],
    }
    for name, rows in {
        "structure_candidates.jsonl": [
            {
                "node_candidate_id": "source",
                "parent_node_candidate_id": None,
                "direct_content": text,
                "artifact_id": "raw",
                "source_locator": "source",
            }
        ],
        "action_provision_targets.jsonl": [row],
        "legislative_actions.jsonl": [
            {
                "source_action_candidate_id": "add",
                "target_entity_id": "core",
                "action_id": "event",
                "effective_date": "2025-01-01",
            }
        ],
        "provision_versions.jsonl": [],
        "effectivity_intervals.jsonl": [],
        "document_effectivity.jsonl": [
            {
                "document_id": "core",
                "reconciliation_status": "VERIFIED_UNIQUE_SOURCE_DATE",
                "verified_dates": ["2020-01-01"],
            }
        ],
    }.items():
        _write(tmp_path / name, rows)
    output = tmp_path / "output"
    transitions.build_transition_candidates(
        tmp_path,
        tmp_path,
        tmp_path,
        tmp_path,
        tmp_path,
        tmp_path,
        tmp_path,
        tmp_path,
        tmp_path,
        output,
    )
    event = json.loads((output / "provision_transition_candidates.jsonl").read_text())
    assert event["chain_status"] == "CHAIN_READY_ADDITION"
    assert event["target_resolution_status"] == "EXACT_DOCUMENT_ANCHOR"
    assert event["predecessor_version_id"] is None
    interval = json.loads((output / "interval_adjustment_candidates.jsonl").read_text())
    assert interval["adjustment_type"] == "START_AT"
    assert interval["end_bound_state"] == "UNKNOWN"
