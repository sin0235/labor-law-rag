import csv
import hashlib
import json
from pathlib import Path

import pytest

from labor_law_rag.cross_document.adjudication import (
    AdjudicationError,
    _review_item,
    build_review_queue,
    review_queue,
    validate_adjudications,
)
from tests.integration.catalog_fixture import catalog_v2


def _write_jsonl(path: Path, rows: list[dict]) -> str:
    path.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _run(directory: Path, catalog_sha256: str, outputs: dict[str, str], **extra) -> None:
    (directory / "run.json").write_text(
        json.dumps(
            {
                "status": "SUCCEEDED",
                "catalog_sha256": catalog_sha256,
                "output_sha256": outputs,
                **extra,
            }
        ),
        encoding="utf-8",
    )


def _fixture(tmp_path: Path) -> tuple[Path, Path, Path, Path]:
    catalog_path = tmp_path / "catalog.json"
    catalog = {
        "schema_version": 1,
        "snapshot_cutoff": "2026-08-04",
        "sources": {
            "vbpl": {
                "source_url": "https://vbpl.example.test/",
                "access": "public_ungated",
                "license": "not_declared",
                "revision": None,
                "limitations": ["Test source."],
                "allowed_hosts": ["vbpl.example.test"],
            }
        },
        "artifacts": [
            {
                "artifact_key": "vbpl-1-record",
                "source": "vbpl",
                "url": "https://vbpl.example.test/1",
                "selection_reason": "required_seed",
            },
            {
                "artifact_key": "vbpl-uuid-with-hyphens-record",
                "source": "vbpl",
                "url": "https://vbpl.example.test/2",
                "selection_reason": "relation_candidate",
            },
        ],
    }
    catalog_path.write_text(json.dumps(catalog_v2(catalog)), encoding="utf-8")
    catalog_sha256 = hashlib.sha256(catalog_path.read_bytes()).hexdigest()
    identity_dir = tmp_path / "identity"
    identity_dir.mkdir()
    documents = [
        {
            "document_id": "document:1",
            "document_candidate_id": "vbpl:1",
            "external_id": "1",
            "number_normalized": "1/2026/QH",
            "title": "Văn bản lõi",
            "type_raw": "Luật",
            "issue_date": "2026-01-01",
            "identity_status": "UNIQUE_NUMBER",
        },
        {
            "document_id": "document:2",
            "document_candidate_id": "vbpl:uuid-with-hyphens",
            "external_id": "uuid-with-hyphens",
            "number_normalized": "2/2026/NĐ-CP",
            "title": "Văn bản liên quan",
            "type_raw": "Nghị định",
            "issue_date": "2026-01-02",
            "identity_status": "UNIQUE_NUMBER",
        },
    ]
    document_sha = _write_jsonl(identity_dir / "documents.jsonl", documents)
    _run(identity_dir, catalog_sha256, {"documents.jsonl": document_sha})

    source = {
        "asserting_node_candidate_id": "node:1",
        "asserting_document_id": "document:1",
        "asserting_document_candidate_id": "vbpl:1",
        "identity_status": "UNIQUE_NUMBER",
        "artifact_id": "artifact:1",
        "artifact_locator": "$.data",
        "source_content_sha256": "a" * 64,
        "source_span_start": 0,
        "source_span_end": 7,
        "source_span_text": "Bãi bỏ",
        "source_context_start": 0,
        "source_context_end": 20,
        "source_context": "Bãi bỏ văn bản số 2.",
        "candidate_basis": "TEST",
        "verification_status": "CANDIDATE",
    }
    legal_dir = tmp_path / "legal"
    legal_dir.mkdir()
    action = source | {
        "action_candidate_id": "action:1",
        "action_type": "REPEAL",
        "action_verb_raw": "Bãi bỏ",
        "target_references_raw": [],
    }
    action_sha = _write_jsonl(legal_dir / "legislative_action_candidates.jsonl", [action])
    effectivity = source | {
        "effectivity_candidate_id": "effectivity:1",
        "asserting_node_candidate_id": "node:2",
        "asserting_document_id": "document:2",
        "asserting_document_candidate_id": "vbpl:uuid-with-hyphens",
        "expression_raw": "có hiệu lực ngày 01/02/2026",
        "date_raw": "01/02/2026",
        "date_normalized_candidate": "2026-02-01",
        "date_resolution_status": "DATE_PARSED",
        "effectivity_subject_scope": "ASSERTING_DOCUMENT",
        "effectivity_subject_raw": "Nghị định này",
        "effectivity_subject_kind": "DOCUMENT",
    }
    effectivity_sha = _write_jsonl(legal_dir / "effectivity_candidates.jsonl", [effectivity])
    _run(
        legal_dir,
        catalog_sha256,
        {
            "legislative_action_candidates.jsonl": action_sha,
            "effectivity_candidates.jsonl": effectivity_sha,
        },
    )

    target_dir = tmp_path / "targets"
    target_dir.mkdir()
    target = {
        "action_target_candidate_id": "target:1",
        "action_candidate_id": "action:1",
        "target_resolution_status": "CANDIDATE_UNIQUE_EXACT_NUMBER",
        "target_resolution_basis": "SOURCE_OR_ANCESTOR_EXACT_NUMBER",
        "candidate_document_ids": ["document:2"],
        "number_matches": [
            {
                "number_raw": "2/2026/NĐ-CP",
                "number_normalized": "2/2026/NĐ-CP",
                "candidate_document_ids": ["document:2"],
                "match_status": "CANDIDATE_UNIQUE_EXACT_NUMBER",
            }
        ],
    }
    target_sha = _write_jsonl(target_dir / "action_target_candidates.jsonl", [target])
    _run(
        target_dir,
        catalog_sha256,
        {"action_target_candidates.jsonl": target_sha},
        input_action_candidates_sha256=action_sha,
    )
    return catalog_path, identity_dir, legal_dir, target_dir


def test_review_item_uses_string_key_for_missing_document_id():
    class StringKeyDocuments(dict):
        def get(self, key, default=None):
            assert isinstance(key, str)
            return super().get(key, default)

    item = _review_item(
        {"effectivity_candidate_id": "effectivity:missing-document", "asserting_document_id": None},
        None,
        StringKeyDocuments(),
        {},
        {},
    )

    assert item["asserting_document"] == {"document_id": None}


def test_build_queue_and_validate_complete_pilot(tmp_path):
    catalog, identity, legal, targets = _fixture(tmp_path)
    output = tmp_path / "adjudication"

    result = build_review_queue(catalog, identity, legal, targets, output, 1)

    queue = [
        json.loads(line)
        for line in (output / "priority_review_queue.jsonl").read_text().splitlines()
    ]
    pilot = [
        json.loads(line) for line in (output / "pilot_review_sample.jsonl").read_text().splitlines()
    ]
    template = [
        json.loads(line)
        for line in (output / "adjudication_template.jsonl").read_text().splitlines()
    ]
    assert [item["review_priority"] for item in queue] == ["P0", "P3"]
    assert [item["selection_basis"] for item in queue] == [
        "CURATED_REQUIRED_SEED",
        "BOOTSTRAP_RELATION_CLOSURE_CANDIDATE",
    ]
    assert result["counts"]["pilot_items"] == 2
    assert all(item["verification_status"] == "CANDIDATE" for item in pilot)
    assert all(item["decision"] is None and item["review_status"] == "PENDING" for item in template)
    with (output / "pilot_review.csv").open(encoding="utf-8", newline="") as file:
        review_csv = list(csv.DictReader(file))
    assert review_csv[0]["asserting_url"] == "https://vbpl.example.test/1"
    assert review_csv[0]["target_urls"] == "https://vbpl.example.test/2"

    for decision in review_csv:
        decision.update(
            decision="VERIFIED",
            legal_basis="official:1, Điều 1",
            reviewer="reviewer@example.test",
            decided_at="2026-08-06T12:00:00+07:00",
        )
    decisions_path = tmp_path / "decisions.csv"
    with decisions_path.open("w", encoding="utf-8", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=review_csv[0])
        writer.writeheader()
        writer.writerows(review_csv)
    summary = validate_adjudications(
        output / "pilot_review_sample.jsonl", decisions_path, tmp_path / "verified.jsonl"
    )
    assert summary["counts"] == {"VERIFIED": 2}
    assert summary["precision_proxy"] == 1.0
    verified = [json.loads(line) for line in (tmp_path / "verified.jsonl").read_text().splitlines()]
    assert all(item["normative_gold_eligible"] is False for item in verified)


def test_validate_keeps_previous_output_when_a_decision_is_missing(tmp_path):
    catalog, identity, legal, targets = _fixture(tmp_path)
    queue_dir = tmp_path / "adjudication"
    build_review_queue(catalog, identity, legal, targets, queue_dir, 1)
    decisions = [
        json.loads(line)
        for line in (queue_dir / "adjudication_template.jsonl").read_text().splitlines()
    ]
    decisions[0].update(
        decision="REJECTED",
        legal_basis="official:1, Điều 1",
        reviewer="reviewer@example.test",
        decided_at="2026-08-06T12:00:00+07:00",
    )
    decisions_path = tmp_path / "incomplete.jsonl"
    _write_jsonl(decisions_path, decisions[:1])
    output_path = tmp_path / "verified.jsonl"
    output_path.write_text("previous output\n", encoding="utf-8")

    with pytest.raises(AdjudicationError, match="1 review items have no decision"):
        validate_adjudications(queue_dir / "pilot_review_sample.jsonl", decisions_path, output_path)

    assert output_path.read_text(encoding="utf-8") == "previous output\n"


def test_validate_rejects_stale_candidate_hash(tmp_path):
    catalog, identity, legal, targets = _fixture(tmp_path)
    output = tmp_path / "adjudication"
    build_review_queue(catalog, identity, legal, targets, output, 1)
    decisions = [
        json.loads(line)
        for line in (output / "adjudication_template.jsonl").read_text().splitlines()
    ]
    decisions[0]["candidate_sha256"] = "0" * 64
    decisions_path = tmp_path / "decisions.jsonl"
    _write_jsonl(decisions_path, decisions)

    with pytest.raises(AdjudicationError, match="stale or altered"):
        validate_adjudications(
            output / "pilot_review_sample.jsonl", decisions_path, tmp_path / "verified.jsonl"
        )


def test_validate_rejects_verified_relation_only_target(tmp_path):
    catalog, identity, legal, targets = _fixture(tmp_path)
    output = tmp_path / "adjudication"
    build_review_queue(catalog, identity, legal, targets, output, 1)
    item = next(
        row
        for row in map(
            json.loads,
            (output / "priority_review_queue.jsonl").read_text().splitlines(),
        )
        if row["subject_type"] == "LEGISLATIVE_ACTION_CANDIDATE"
    )
    item |= {
        "target_resolution_status": "CANDIDATE_UNIQUE_OFFICIAL_MODIFICATION_RELATION",
        "target_resolution_basis": "VBPL_REFERENCE_TYPE_10_UNIQUE_TARGET",
        "relation_assertion_ids": ["relation:metadata-candidate"],
        "number_matches": [],
    }
    queue_path = tmp_path / "relation-only-queue.jsonl"
    _write_jsonl(queue_path, [item])
    decision = {
        "review_item_id": item["review_item_id"],
        "subject_type": item["subject_type"],
        "subject_id": item["subject_id"],
        "assertion_ids": [item["subject_id"]],
        "candidate_sha256": item["candidate_sha256"],
        "decision": "VERIFIED",
        "legal_basis": "metadata relation only",
        "reviewer": "reviewer@example.test",
        "decided_at": "2026-08-07T12:00:00+07:00",
    }
    decisions_path = tmp_path / "relation-only-decisions.jsonl"
    _write_jsonl(decisions_path, [decision])

    with pytest.raises(AdjudicationError, match="VERIFIED lacks direct official evidence"):
        validate_adjudications(queue_path, decisions_path, tmp_path / "verified.jsonl")


def test_build_queue_resolves_only_self_relative_date_from_issue_date(tmp_path):
    catalog, identity, legal, targets = _fixture(tmp_path)
    effectivity_path = legal / "effectivity_candidates.jsonl"
    self_effectivity = json.loads(effectivity_path.read_text(encoding="utf-8")) | {
        "expression_raw": "có hiệu lực kể từ ngày ban hành",
        "date_raw": "ban hành",
        "date_normalized_candidate": None,
        "date_resolution_status": "RELATIVE_DATE_UNRESOLVED",
        "effectivity_subject_scope": "ASSERTING_DOCUMENT",
    }
    referenced_effectivity = self_effectivity | {
        "effectivity_candidate_id": "effectivity:referenced",
        "effectivity_subject_scope": "REFERENCED_DOCUMENT",
        "date_normalized_candidate": "1955-11-11",
        "date_resolution_status": "DATE_PARSED_FROM_CONTEXT",
        "date_resolution_basis": "INLINE_PARENTHETICAL_DATE",
    }
    offset_effectivity = self_effectivity | {
        "effectivity_candidate_id": "effectivity:offset",
        "expression_raw": "có hiệu lực sau 15 ngày kể từ ngày ký",
        "date_raw": "ký",
        "relative_offset_days": 15,
        "relative_anchor_raw": "ký",
        "date_resolution_status": "RELATIVE_OFFSET_UNRESOLVED",
    }
    effectivity_sha = _write_jsonl(
        effectivity_path, [self_effectivity, referenced_effectivity, offset_effectivity]
    )
    run = json.loads((legal / "run.json").read_text(encoding="utf-8"))
    run["output_sha256"][effectivity_path.name] = effectivity_sha
    (legal / "run.json").write_text(json.dumps(run), encoding="utf-8")

    output = tmp_path / "relative-date"
    build_review_queue(catalog, identity, legal, targets, output, 10)

    effectivity = [
        json.loads(line)
        for line in (output / "priority_review_queue.jsonl").read_text().splitlines()
        if json.loads(line)["subject_type"] == "EFFECTIVITY_CANDIDATE"
    ]
    assert [
        (
            row["date_normalized_candidate"],
            row["date_resolution_status"],
            row["date_resolution_basis"],
        )
        for row in effectivity
    ] == [
        ("2026-01-02", "DATE_RESOLVED_FROM_ISSUE_DATE", "ASSERTING_DOCUMENT_ISSUE_DATE"),
        ("1955-11-11", "DATE_PARSED_FROM_CONTEXT", "INLINE_PARENTHETICAL_DATE"),
        (None, "RELATIVE_OFFSET_UNRESOLVED", None),
    ]
    assert effectivity[1]["review_priority"] == "P4"
    assert effectivity[2]["relative_offset_days"] == 15


def test_review_queue_decides_all_items_and_isolates_conflicts(tmp_path):
    catalog, identity, legal, targets = _fixture(tmp_path)
    queue_dir = tmp_path / "queue"
    build_review_queue(catalog, identity, legal, targets, queue_dir, 1)
    base_action, base_effectivity = [
        json.loads(line)
        for line in (queue_dir / "priority_review_queue.jsonl").read_text().splitlines()
    ]

    def clone(item: dict, suffix: str, **changes) -> dict:
        row = json.loads(json.dumps(item)) | changes
        row["review_item_id"] = f"review:{suffix}"
        row["subject_id"] = f"subject:{suffix}"
        row["candidate_sha256"] = suffix.encode().hex().ljust(64, "0")[:64]
        return row

    policy = clone(base_action, "policy")
    policy["asserting_document"]["title"] = (
        "Nghị quyết số 68/NQ-CP Về việc đơn giản hóa thủ tục hành chính"
    )
    target_conflict = clone(base_action, "target-conflict")
    target_conflict["candidate_target_documents"][0]["identity_status"] = "CONFLICT_UNRESOLVED"
    ambiguous = clone(
        base_action,
        "ambiguous",
        target_resolution_status="AMBIGUOUS_EXACT_NUMBER",
    )
    no_source = clone(
        base_action,
        "no-source",
        target_resolution_status="NO_EXACT_DOCUMENT_NUMBER",
        target_resolution_basis=None,
        candidate_target_document_ids=[],
        candidate_target_documents=[],
        number_matches=[],
    )
    referenced_date = clone(
        base_effectivity,
        "referenced-date",
        effectivity_subject_scope="REFERENCED_DOCUMENT",
    )
    identity_conflict = clone(base_effectivity, "identity-conflict")
    identity_conflict["identity_status"] = "CONFLICT_UNRESOLVED"
    embedded_decision = clone(
        base_effectivity,
        "embedded-decision",
        source_context="Quyết định này có hiệu lực kể từ ngày ký.",
    )
    embedded_form = clone(
        base_effectivity,
        "embedded-form",
        source_context="Văn bản này có hiệu lực kể từ ngày ký.",
        ancestor_context=[{"node_type": "APPENDIX", "heading_text": "Phụ lục II"}],
    )
    embedded_correction = clone(
        base_effectivity,
        "embedded-correction",
        source_context='Đã in là: "Nghị định này có hiệu lực ngày 01/02/2026".',
    )
    embedded_correction["asserting_document"]["title"] = "Nghị định về việc đính chính"
    embedded_amendment = clone(
        base_effectivity,
        "embedded-amendment",
        asserting_node_type="ARTICLE",
        asserting_heading_text="1. Sửa đổi Điều 2 như sau:",
    )
    merged_execution_section = clone(
        base_effectivity,
        "merged-execution-section",
        asserting_node_type="CLAUSE",
        asserting_heading_text="1. Sửa đổi Điều 2 như sau:",
        source_context="HIỆU LỰC THI HÀNH Nghị định này có hiệu lực từ ngày 01/02/2026.",
    )
    after_closed_replacement = clone(
        base_effectivity,
        "after-closed-replacement",
        asserting_node_type="CLAUSE",
        asserting_heading_text='1. Sửa đổi Điều 2 như sau: "Nội dung thay thế”.',
        source_context="Nghị định này có hiệu lực từ ngày 01/02/2026.",
    )
    embedded_joint_resolution = clone(
        base_effectivity,
        "embedded-joint-resolution",
        source_context="Nghị quyết liên tịch này có hiệu lực từ ngày 01/02/2026.",
    )
    coarse_joint_circular = clone(
        base_effectivity,
        "coarse-joint-circular",
        source_context="Thông tư liên tịch này có hiệu lực từ ngày 01/02/2026.",
    )
    coarse_joint_circular["asserting_document"]["document_type"] = "Thông tư"
    effectivity_source_conflict = clone(base_effectivity, "effectivity-source-conflict")
    effectivity_source_conflict["asserting_document"]["effective_from_asserted"] = "2026-03-01"
    relation_only_target = clone(
        base_action,
        "relation-only-target",
        target_resolution_status="CANDIDATE_UNIQUE_OFFICIAL_MODIFICATION_RELATION",
        target_resolution_basis="VBPL_REFERENCE_TYPE_10_UNIQUE_TARGET",
        relation_assertion_ids=["relation:metadata-candidate"],
        number_matches=[],
    )
    issue_date_only = clone(
        base_effectivity,
        "issue-date-only",
        date_resolution_status="DATE_RESOLVED_FROM_ISSUE_DATE",
        date_resolution_basis="ASSERTING_DOCUMENT_ISSUE_DATE",
    )
    rows = [
        clone(base_action, "verified-action"),
        policy,
        target_conflict,
        ambiguous,
        no_source,
        clone(base_effectivity, "verified-date"),
        referenced_date,
        identity_conflict,
        embedded_decision,
        embedded_form,
        embedded_correction,
        embedded_amendment,
        merged_execution_section,
        after_closed_replacement,
        embedded_joint_resolution,
        coarse_joint_circular,
        effectivity_source_conflict,
        relation_only_target,
        issue_date_only,
    ]
    queue_path = tmp_path / "complete-queue.jsonl"
    _write_jsonl(queue_path, rows)

    output = tmp_path / "reviewed"
    result = review_queue(
        queue_path,
        output,
        "codex-rule-assisted-test",
        "2026-08-07T12:00:00+07:00",
    )

    assert result["counts"] == {
        "CONFLICT": 3,
        "NEEDS_SOURCE": 4,
        "REJECTED": 6,
        "VERIFIED": 6,
    }
    assert result["manual_review_required"] == 3
    assert result["validation"]["counts"] == result["counts"]
    severe = [
        json.loads(line)
        for line in (output / "manual_review_required.jsonl").read_text().splitlines()
    ]
    assert len(severe) == 3
    assert {row["adjudication"]["decision"] for row in severe} == {"CONFLICT"}
    severe_summary = json.loads((output / "manual_review_summary.json").read_text())
    assert severe_summary["causes"] == {
        "AMBIGUOUS_TARGET": 1,
        "ASSERTING_ONLY": 1,
        "TARGET_ONLY": 1,
    }
    assert severe_summary["conflict_documents"] == 1
    assert severe_summary["identity_clusters"] == 1
    adjudications = [
        json.loads(line) for line in (output / "adjudications.jsonl").read_text().splitlines()
    ]
    source_override = next(
        row for row in adjudications if row["subject_id"] == "subject:effectivity-source-conflict"
    )
    assert source_override["decision"] == "VERIFIED"
    assert source_override["review_rule"] == "VERIFY_DIRECT_EFFECTIVITY_SOURCE_OVERRIDES_METADATA"
    assert all(row["review_rule"] and row["review_evidence"] for row in adjudications)
    assert all(row["normative_gold_eligible"] is False for row in adjudications)
