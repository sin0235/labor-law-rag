import csv
import hashlib
import inspect
import json
from pathlib import Path

import pytest

from labor_law_rag.cross_document.adjudication import (
    AdjudicationError,
    _relative_anchor_evidence,
    _resolve_relative_effectivity,
    _review_item,
    _rule_assisted_decision,
    _target_chain_complete,
    build_review_queue,
    export_review,
    finalize_adjudications,
    review_queue,
    validate_adjudications,
)
from labor_law_rag.temporal.review_resolution import (
    ResolutionBundle,
    ReviewResolutionError,
    apply_owned_resolutions,
)
from tests.integration.catalog_fixture import catalog_v2


def test_adjudication_finalize_accepts_review_resolution_path():
    assert "review_resolution_path" in inspect.signature(finalize_adjudications).parameters


def _resolution_bundle(case_type: str, decision: str) -> ResolutionBundle:
    return ResolutionBundle(
        Path("review_resolution.jsonl"),
        "a" * 64,
        (
            {
                "review_case_id": f"{case_type}:review-1",
                "case_type": case_type,
                "case_checksum": "b" * 64,
                "final_decision": decision,
                "decision_basis": "Bằng chứng đã được đối soát.",
                "decided_at": "2026-09-25T10:00:00+00:00",
                "reviewers": ["Trần Phúc Toàn"],
                "requires_upstream_validation": True,
            },
        ),
    )


def test_adjudication_resolution_marks_fail_closed_row():
    rows = [{"review_item_id": "review-1", "decision": "CONFLICT"}]
    apply_owned_resolutions(
        rows,
        _resolution_bundle("ADJUDICATION_CONFLICT", "REVIEWED_OUT"),
        "adjudication",
        case_fields={"ADJUDICATION_CONFLICT": ("review_item_id",)},
        case_types={"ADJUDICATION_CONFLICT"},
    )
    assert rows[0]["review_status"] == "REVIEWED_OUT"
    assert rows[0]["normative_graph_eligible"] is False
    assert rows[0]["review_case_id"] == "ADJUDICATION_CONFLICT:review-1"


def test_adjudication_positive_resolution_requires_existing_verified_evidence():
    with pytest.raises(ReviewResolutionError, match="STRUCTURED_PAYLOAD_REQUIRED"):
        apply_owned_resolutions(
            [{"review_item_id": "review-1", "decision": "CONFLICT"}],
            _resolution_bundle("ADJUDICATION_CONFLICT", "ACQUIRE_DIRECT_OFFICIAL_EVIDENCE"),
            "adjudication",
            case_fields={"ADJUDICATION_CONFLICT": ("review_item_id",)},
            positive_predicates={
                "ADJUDICATION_CONFLICT": lambda row: row["decision"] == "VERIFIED"
            },
            case_types={"ADJUDICATION_CONFLICT"},
        )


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


def _structure_evidence(directory, catalog_sha256, rows):
    structure = directory / "source-structure"
    structure.mkdir(exist_ok=True)
    nodes = {}
    for row in rows:
        nodes[row["asserting_node_candidate_id"]] = {
            "node_candidate_id": row["asserting_node_candidate_id"],
            "artifact_id": row["artifact_id"],
            "source_locator": row["artifact_locator"],
            "direct_content": row["source_context"],
            "direct_content_sha256": row["source_content_sha256"],
        }
    checksum = _write_jsonl(structure / "structure_candidates.jsonl", list(nodes.values()))
    raw = structure / "raw.json"
    raw.write_text(json.dumps(list(nodes.values())), encoding="utf-8")
    manifest = structure / "manifest.json"
    manifest.write_text(
        json.dumps(
            {
                "artifacts": [
                    {
                        "artifact_id": artifact_id,
                        "quality_status": "PASSED",
                        "storage_path": str(raw),
                        "sha256": hashlib.sha256(raw.read_bytes()).hexdigest(),
                    }
                    for artifact_id in {node["artifact_id"] for node in nodes.values()}
                ]
            }
        ),
        encoding="utf-8",
    )
    _run(
        structure,
        catalog_sha256,
        {"structure_candidates.jsonl": checksum},
        manifest_path=str(manifest),
        manifest_sha256=hashlib.sha256(manifest.read_bytes()).hexdigest(),
    )
    return structure, checksum


def _seal_queue(queue_path, catalog, rows):
    catalog_sha = hashlib.sha256(catalog.read_bytes()).hexdigest()
    structure, checksum = _structure_evidence(queue_path.parent, catalog_sha, rows)
    _run(
        queue_path.parent,
        catalog_sha,
        {queue_path.name: _write_jsonl(queue_path, rows)},
        structure_dir=str(structure),
        structure_candidates_sha256=checksum,
    )


def _fixture(
    tmp_path: Path, related_selection_reason: str = "candidate_seed"
) -> tuple[Path, Path, Path, Path]:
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
                "selection_reason": related_selection_reason,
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
        "source_content_sha256": hashlib.sha256("Bãi bỏ văn bản số 2.".encode()).hexdigest(),
        "source_span_start": 0,
        "source_span_end": len("Bãi bỏ"),
        "source_span_text": "Bãi bỏ",
        "source_context_start": 0,
        "source_context_end": len("Bãi bỏ văn bản số 2."),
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
        "date_normalized_candidate": "2026-01-01",
        "date_resolution_status": "DATE_PARSED",
        "effectivity_subject_scope": "ASSERTING_DOCUMENT",
        "effectivity_subject_raw": "Nghị định này",
        "effectivity_subject_kind": "DOCUMENT",
    }
    effectivity_sha = _write_jsonl(legal_dir / "effectivity_candidates.jsonl", [effectivity])
    structure, structure_hash = _structure_evidence(tmp_path, catalog_sha256, [action, effectivity])
    _run(
        legal_dir,
        catalog_sha256,
        {
            "legislative_action_candidates.jsonl": action_sha,
            "effectivity_candidates.jsonl": effectivity_sha,
        },
        structure_dir=str(structure),
        input_structure_candidates_sha256=structure_hash,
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


def test_review_rejects_queue_changed_since_build(tmp_path):
    catalog, identity, legal, targets = _fixture(tmp_path)
    output = tmp_path / "queue"
    build_review_queue(catalog, identity, legal, targets, output)
    queue = output / "priority_review_queue.jsonl"
    rows = list(map(json.loads, queue.read_text().splitlines()))
    rows[0]["source_content_sha256"] = "0" * 64
    _write_jsonl(queue, rows)
    with pytest.raises(AdjudicationError, match="queue.*checksum"):
        review_queue(queue, tmp_path / "review", "reviewer@example.test")


@pytest.mark.parametrize(
    "field,value", [("source_content_sha256", "0" * 64), ("source_span_text", "sai span")]
)
def test_review_checks_source_even_if_queue_hash_is_updated(tmp_path, field, value):
    catalog, identity, legal, targets = _fixture(tmp_path)
    output = tmp_path / "queue"
    build_review_queue(catalog, identity, legal, targets, output)
    path = output / "priority_review_queue.jsonl"
    rows = list(map(json.loads, path.read_text().splitlines()))
    rows[0][field] = value
    checksum = _write_jsonl(path, rows)
    run = json.loads((output / "run.json").read_text())
    run["output_sha256"][path.name] = checksum
    (output / "run.json").write_text(json.dumps(run), encoding="utf-8")
    with pytest.raises(AdjudicationError, match="source"):
        review_queue(path, tmp_path / "review", "reviewer@example.test")


def test_review_checks_raw_artifact_checksum(tmp_path):
    catalog, identity, legal, targets = _fixture(tmp_path)
    output = tmp_path / "queue"
    build_review_queue(catalog, identity, legal, targets, output)
    structure = tmp_path / "source-structure"
    manifest = tmp_path / "manifest.json"
    raw = tmp_path / "raw.json"
    raw.write_text("changed raw", encoding="utf-8")
    manifest.write_text(
        json.dumps(
            {
                "artifacts": [
                    {
                        "artifact_id": "artifact:1",
                        "quality_status": "PASSED",
                        "storage_path": str(raw),
                        "sha256": hashlib.sha256(b"original raw").hexdigest(),
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    run_path = structure / "run.json"
    run = json.loads(run_path.read_text())
    run.update(
        manifest_path=str(manifest),
        manifest_sha256=hashlib.sha256(manifest.read_bytes()).hexdigest(),
    )
    run_path.write_text(json.dumps(run), encoding="utf-8")
    with pytest.raises(AdjudicationError, match="source artifact checksum"):
        review_queue(
            output / "priority_review_queue.jsonl", tmp_path / "review", "reviewer@example.test"
        )


def test_build_queue_includes_static_seed_without_promoting_it(tmp_path):
    catalog, identity, legal, targets = _fixture(tmp_path, "static_seed")
    output = tmp_path / "queue"
    build_review_queue(catalog, identity, legal, targets, output)
    rows = list(map(json.loads, (output / "priority_review_queue.jsonl").read_text().splitlines()))
    assert len(rows) == 2
    assert rows[1]["selection_reason"] == "static_seed"
    assert rows[1]["verification_status"] == "CANDIDATE"


def test_validate_rebuilds_evidence_from_queue_not_decision(tmp_path):
    catalog, identity, legal, targets = _fixture(tmp_path)
    output = tmp_path / "queue"
    build_review_queue(catalog, identity, legal, targets, output)
    queue = output / "priority_review_queue.jsonl"
    rows = list(map(json.loads, queue.read_text().splitlines()))
    decisions = [
        _rule_assisted_decision(row, "reviewer@example.test", "2026-08-07T12:00:00+07:00")
        for row in rows
    ]
    decisions[0]["review_evidence"]["artifact_id"] = "wrong-artifact"
    path = tmp_path / "decisions.jsonl"
    _write_jsonl(path, decisions)
    validate_adjudications(queue, path, tmp_path / "validated.jsonl")
    validated = list(map(json.loads, (tmp_path / "validated.jsonl").read_text().splitlines()))
    assert validated[0]["review_evidence"]["artifact_id"] == rows[0]["artifact_id"]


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
    assert [item["review_priority"] for item in queue] == ["P0", "P1"]
    assert [item["selection_basis"] for item in queue] == [
        "CURATED_REQUIRED_SEED",
        "CURATED_CANDIDATE_SEED",
    ]
    assert result["counts"]["pilot_items"] == 2
    assert all(item["verification_status"] == "CANDIDATE" for item in pilot)
    assert all(item["decision"] is None and item["review_status"] == "PENDING" for item in template)
    with (output / "pilot_review.csv").open(encoding="utf-8", newline="") as file:
        review_csv = list(csv.DictReader(file))
    assert review_csv[0]["asserting_url"] == "https://vbpl.example.test/1"
    assert review_csv[0]["target_urls"] == "https://vbpl.example.test/2"
    assert (
        review_csv[0]["target_portal_urls"]
        == "https://vbpl.vn/van-ban/chi-tiet/van-ban-lien-quan--2"
    )

    for decision in review_csv:
        decision.update(
            decision="VERIFIED",
            legal_basis="official:1, Điều 1",
            reviewer="reviewer@example.test",
            decided_at="2026-08-06T12:00:00+07:00",
        )
    decisions_path = tmp_path / "decisions.csv"
    with decisions_path.open("w", encoding="utf-8-sig", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=review_csv[0])
        writer.writeheader()
        writer.writerows(review_csv)
    summary = validate_adjudications(
        output / "pilot_review_sample.jsonl", decisions_path, tmp_path / "verified.jsonl"
    )
    assert summary["counts"] == {"VERIFIED": 2}
    assert summary["precision_proxy"] == 1.0
    verified = [json.loads(line) for line in (tmp_path / "verified.jsonl").read_text().splitlines()]
    assert all("normative_gold_eligible" not in item for item in verified)


def test_build_queue_can_disable_stratified_sample(tmp_path):
    catalog, identity, legal, targets = _fixture(tmp_path)
    output = tmp_path / "adjudication-no-sample"

    result = build_review_queue(catalog, identity, legal, targets, output, 0)

    assert result["counts"]["pilot_items"] == 0
    assert (output / "priority_review_queue.jsonl").read_text(encoding="utf-8").strip()
    assert not (output / "adjudication_template.jsonl").read_text(encoding="utf-8").strip()


@pytest.mark.parametrize("selection_reason", ["relation_candidate"])
def test_build_queue_excludes_unpromoted_closure_candidates(tmp_path, selection_reason):
    catalog, identity, legal, targets = _fixture(tmp_path, selection_reason)
    output = tmp_path / selection_reason

    result = build_review_queue(catalog, identity, legal, targets, output, 1)

    queue = [
        json.loads(line)
        for line in (output / "priority_review_queue.jsonl").read_text().splitlines()
    ]
    assert [row["subject_id"] for row in queue] == ["action:1"]
    assert result["counts"]["excluded_selection_reasons"] == {selection_reason: 1}


def test_export_review_seeds_by_id_and_candidate_hash(tmp_path):
    catalog, identity, legal, targets = _fixture(tmp_path)
    source = tmp_path / "adjudication"
    build_review_queue(catalog, identity, legal, targets, source, 1)
    with (source / "pilot_review.csv").open(encoding="utf-8", newline="") as file:
        seed_rows = list(csv.DictReader(file))
    seed_rows[0].update(
        decision="REJECTED",
        legal_basis="official:1, Điều 1",
        reviewer="reviewer@example.test",
        decided_at="2026-08-06T12:00:00+07:00",
    )
    seed_path = tmp_path / "seed.csv"
    with seed_path.open("w", encoding="utf-8-sig", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=seed_rows[0])
        writer.writeheader()
        writer.writerows(reversed(seed_rows))

    output_path = tmp_path / "full-review.csv"
    summary = export_review(source / "priority_review_queue.jsonl", output_path, seed_path)

    assert summary["counts"] == {"carried": 1, "pending": 1, "stale": 0, "queue_items": 2}
    with output_path.open(encoding="utf-8", newline="") as file:
        rows = {row["review_item_id"]: row for row in csv.DictReader(file)}
    assert rows[seed_rows[0]["review_item_id"]]["decision"] == "REJECTED"
    assert rows[seed_rows[1]["review_item_id"]]["decision"] == ""


def test_finalize_downgrades_human_verified_without_machine_evidence(tmp_path):
    catalog, identity, legal, targets = _fixture(tmp_path)
    source = tmp_path / "adjudication"
    build_review_queue(catalog, identity, legal, targets, source, 1)
    queue_path = source / "priority_review_queue.jsonl"
    queue_rows = [json.loads(line) for line in queue_path.read_text().splitlines()]
    queue_rows[0] |= {
        "target_resolution_status": "CANDIDATE_UNIQUE_OFFICIAL_MODIFICATION_RELATION",
        "target_resolution_basis": "VBPL_REFERENCE_TYPE_10_UNIQUE_TARGET",
        "relation_assertion_ids": ["relation:metadata"],
    }
    queue_checksum = _write_jsonl(queue_path, queue_rows)
    queue_run = json.loads((source / "run.json").read_text())
    queue_run["output_sha256"][queue_path.name] = queue_checksum
    (source / "run.json").write_text(json.dumps(queue_run), encoding="utf-8")
    with (source / "pilot_review.csv").open(encoding="utf-8", newline="") as file:
        rows = list(csv.DictReader(file))
    for row in rows:
        row.update(
            decision="VERIFIED",
            legal_basis="official:1, Điều 1",
            reviewer="reviewer@example.test",
            decided_at="2026-08-06T12:00:00+07:00",
        )
    human_path = tmp_path / "human.csv"
    with human_path.open("w", encoding="utf-8-sig", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=rows[0])
        writer.writeheader()
        writer.writerows(rows)
    baseline = source / "rule_assisted_decisions.jsonl"
    baseline.write_text(
        "\n".join(json.dumps({"candidate_sha256": row["candidate_sha256"]}) for row in rows) + "\n"
    )

    output_dir = tmp_path / "final"
    summary = finalize_adjudications(
        source / "priority_review_queue.jsonl", human_path, baseline, output_dir
    )

    assert summary["human_counts"] == {"VERIFIED": 2}
    assert summary["counts"] == {"NEEDS_SOURCE": 1, "VERIFIED": 1}
    decisions = [
        json.loads(line) for line in (output_dir / "adjudications.jsonl").read_text().splitlines()
    ]
    assert {row["reviewer_decision"] for row in decisions} == {"VERIFIED"}
    assert {row["decision"] for row in decisions} == {"NEEDS_SOURCE", "VERIFIED"}
    assert all("normative_gold_eligible" not in row for row in decisions)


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
    _seal_queue(queue_path, catalog, [item])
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


def test_validate_accepts_verified_asserting_title_target(tmp_path):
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
    item["asserting_document"] |= {"title": "Văn bản nguồn sửa đổi Nghị định số 2/2026/NĐ-CP"}
    item |= {
        "target_resolution_status": "CANDIDATE_UNIQUE_EXACT_NUMBER",
        "target_resolution_basis": "ASSERTING_DOCUMENT_TITLE_EXACT_NUMBER",
        "number_matches": [{"number_normalized": "2/2026/NĐ-CP"}],
        "target_resolution_evidence": {
            "kind": "ASSERTING_DOCUMENT_TITLE",
            "document_id": item["asserting_document"]["document_id"],
            "artifact_id": item["artifact_id"],
            "artifact_locator": "$.data",
            "text": "Văn bản nguồn sửa đổi Nghị định số 2/2026/NĐ-CP",
        },
    }
    queue_path = tmp_path / "title-queue.jsonl"
    _seal_queue(queue_path, catalog, [item])
    decision_path = tmp_path / "title-decisions.jsonl"
    _write_jsonl(
        decision_path,
        [
            {
                "review_item_id": item["review_item_id"],
                "subject_type": item["subject_type"],
                "subject_id": item["subject_id"],
                "assertion_ids": [item["subject_id"]],
                "candidate_sha256": item["candidate_sha256"],
                "decision": "VERIFIED",
                "legal_basis": "official title",
                "reviewer": "reviewer@example.test",
                "decided_at": "2026-08-07T12:00:00+07:00",
            }
        ],
    )

    summary = validate_adjudications(queue_path, decision_path, tmp_path / "verified.jsonl")

    assert summary["counts"] == {"VERIFIED": 1}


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
    assert effectivity[1]["review_priority"] == "P2"
    assert effectivity[2]["relative_offset_days"] == 15


def test_build_queue_matches_manifest_to_catalog_file_hash(tmp_path):
    catalog, identity, legal, targets = _fixture(tmp_path)
    manifest = tmp_path / "manifest.json"
    manifest_data = {
        "snapshot_cutoff": "2026-08-04",
        "catalog_sha256": hashlib.sha256(catalog.read_bytes()).hexdigest(),
        "artifacts": [],
    }
    manifest.write_text(json.dumps(manifest_data), encoding="utf-8")

    result = build_review_queue(
        catalog,
        identity,
        legal,
        targets,
        tmp_path / "with-manifest",
        1,
        manifest_path=manifest,
    )

    assert result["status"] == "SUCCEEDED"
    manifest.write_text(json.dumps(manifest_data | {"catalog_sha256": "0" * 64}), encoding="utf-8")
    with pytest.raises(AdjudicationError, match="relative anchor manifest"):
        build_review_queue(
            catalog,
            identity,
            legal,
            targets,
            tmp_path / "stale-manifest",
            1,
            manifest_path=manifest,
        )


@pytest.mark.parametrize(
    ("status", "anchor_raw", "expected_status", "expected_basis"),
    [
        (
            "RELATIVE_OFFSET_PUBLICATION_DATE_UNRESOLVED",
            "đăng Công báo",
            "DATE_RESOLVED_FROM_OFFICIAL_PUBLICATION_ANCHOR",
            "OFFICIAL_PUBLICATION_ANCHOR",
        ),
        (
            "RELATIVE_OFFSET_UNRESOLVED",
            "ký",
            "DATE_RESOLVED_FROM_SIGNED_ISSUE_ANCHOR",
            "SIGNED_ISSUE_ANCHOR",
        ),
    ],
)
def test_relative_effectivity_adds_anchor_offset(
    status, anchor_raw, expected_status, expected_basis
):
    candidate = {
        "date_resolution_status": status,
        "date_resolution_basis": None,
        "date_normalized_candidate": None,
        "relative_offset_days": 15,
        "relative_anchor_raw": anchor_raw,
        "relative_anchor_date_candidate": "2026-01-02",
        "relative_anchor_assertion_id": "assertion:anchor",
        "relative_anchor_artifact_id": "artifact:anchor",
        "relative_anchor_artifact_locator": "$.data.anchor",
        "relative_anchor_source_content_sha256": "1" * 64,
        "relative_anchor_source_span_start": 0,
        "relative_anchor_source_span_end": 10,
        "relative_anchor_source_span_text": "02/01/2026",
    }

    assert _resolve_relative_effectivity(candidate) == (
        "2026-01-17",
        expected_status,
        expected_basis,
    )


def test_relative_anchor_evidence_reads_official_chinhphu_html(tmp_path):
    source = tmp_path / "chinhphu-17-2009.html"
    content = """
    <html><head><title>Không dùng</title></head><body>
      <h1>Thông tư số 17/2009/TT-BLĐTBXH, thay thế ngày 01/01/2005</h1>
      <div>Ngày ban hành 26-05-2009</div>
    </body></html>
    """
    source.write_text(content, encoding="utf-8")
    source_sha256 = hashlib.sha256(source.read_bytes()).hexdigest()
    artifact_key = "chinhphu-17-2009-tt-bldtbxh-detail"
    source_url = "https://vanban.chinhphu.vn/default.aspx?docid=87586&pageid=27160"
    catalog = {
        "snapshot_cutoff": "2026-09-04",
        "artifacts": [
            {
                "artifact_key": artifact_key,
                "source": "chinhphu",
                "document_key": "17/2009/TT-BLĐTBXH",
                "role": "official_fallback_detail",
                "url": source_url,
            }
        ],
    }
    catalog_sha256 = "a" * 64
    manifest = tmp_path / "manifest.json"
    manifest.write_text(
        json.dumps(
            {
                "snapshot_cutoff": "2026-09-04",
                "catalog_sha256": catalog_sha256,
                "artifacts": [
                    {
                        "artifact_id": "artifact:chinhphu-17-2009",
                        "artifact_key": artifact_key,
                        "source_url": source_url,
                        "locator": source_url,
                        "storage_path": str(source),
                        "sha256": source_sha256,
                        "quality_status": "PASSED",
                    }
                ],
            }
        ),
        encoding="utf-8",
    )

    evidence = _relative_anchor_evidence(
        catalog,
        manifest,
        catalog_sha256,
        {"doc": {"number": "17/2009/TT-BLĐTBXH", "issue_date": "2009-05-26"}},
    )
    anchor = evidence[("17/2009/TT-BLĐTBXH", "SIGNED_ISSUE_ANCHOR")]

    assert anchor["relative_anchor_date_candidate"] == "2009-05-26"
    assert anchor["relative_anchor_artifact_id"] == "artifact:chinhphu-17-2009"
    assert anchor["relative_anchor_source_span_text"] == "26-05-2009"
    assert anchor["relative_anchor_source_span_start"] < anchor["relative_anchor_source_span_end"]


def test_build_queue_does_not_resolve_metadata_relative_effectivity_anchor(tmp_path):
    catalog, identity, legal, targets = _fixture(tmp_path)
    effectivity_path = legal / "effectivity_candidates.jsonl"
    effectivity = [json.loads(line) for line in effectivity_path.read_text().splitlines()]
    anchored = effectivity[0] | {
        "effectivity_candidate_id": "effectivity:official-anchor",
        "expression_raw": "có hiệu lực sau 45 ngày kể từ ngày ký",
        "date_raw": "ký",
        "date_normalized_candidate": None,
        "date_resolution_status": "RELATIVE_OFFSET_UNRESOLVED",
        "date_resolution_basis": None,
        "relative_offset_days": 45,
        "relative_anchor_raw": "ký",
        "relative_anchor_date_candidate": "2026-01-02",
        "relative_anchor_assertion_id": "assertion:issue-date",
        "relative_anchor_artifact_id": effectivity[0]["artifact_id"],
        "relative_anchor_artifact_locator": "$.data.issueDate",
        "relative_anchor_source_content_sha256": effectivity[0]["source_content_sha256"],
        "relative_anchor_source_span_start": 0,
        "relative_anchor_source_span_end": 10,
        "relative_anchor_source_span_text": "2026-01-02",
    }
    effectivity.append(anchored)
    effectivity_path.write_text(
        "".join(json.dumps(item) + "\n" for item in effectivity), encoding="utf-8"
    )
    run = json.loads((legal / "run.json").read_text())
    run["output_sha256"][effectivity_path.name] = hashlib.sha256(
        effectivity_path.read_bytes()
    ).hexdigest()
    (legal / "run.json").write_text(json.dumps(run), encoding="utf-8")

    output = tmp_path / "official-relative-date"
    build_review_queue(catalog, identity, legal, targets, output, 10)
    row = next(
        json.loads(line)
        for line in (output / "priority_review_queue.jsonl").read_text().splitlines()
        if json.loads(line)["subject_id"] == "effectivity:official-anchor"
    )

    assert row["date_normalized_candidate"] is None
    assert row["date_resolution_status"] == "RELATIVE_OFFSET_UNRESOLVED"
    assert row["date_resolution_basis"] is None


def test_rule_review_marks_relative_effectivity_mismatch_as_conflict():
    item = {
        "review_item_id": "review-item:effectivity-conflict",
        "subject_type": "EFFECTIVITY_CANDIDATE",
        "subject_id": "effectivity:conflict",
        "candidate_sha256": "0" * 64,
        "identity_status": "UNIQUE_NUMBER",
        "effectivity_subject_scope": "ASSERTING_DOCUMENT",
        "effectivity_subject_kind": "DOCUMENT",
        "date_normalized_candidate": "2026-01-01",
        "date_resolution_status": "DATE_RESOLVED_FROM_SIGNED_ISSUE_ANCHOR",
        "date_resolution_basis": "SIGNED_ISSUE_ANCHOR",
        "relative_offset_days": 45,
        "relative_anchor_raw": "ký",
        "relative_anchor_date_candidate": "2026-01-02",
        "relative_anchor_assertion_id": "assertion:issue-date",
        "relative_anchor_artifact_id": "artifact:issue-date",
        "relative_anchor_artifact_locator": "https://congbao.example.test/signed-anchor.pdf",
        "relative_anchor_source_content_sha256": "1" * 64,
        "relative_anchor_source_span_start": 0,
        "relative_anchor_source_span_end": 10,
        "relative_anchor_source_span_text": "2026-01-02",
        "asserting_document": {
            "document_id": "document:source",
            "official_source_url": "https://vbpl.example.test/1",
            "effective_from_asserted": "2026-02-16",
        },
        "artifact_id": "artifact:source",
        "artifact_locator": "$.data",
        "source_content_sha256": "2" * 64,
        "source_span_start": 0,
        "source_span_end": 5,
        "source_span_text": "hiệu lực",
        "expression_raw": "có hiệu lực",
    }

    decision = _rule_assisted_decision(item, "reviewer@example.test", "2026-08-07T12:00:00+00:00")

    assert decision["decision"] == "CONFLICT"
    assert decision["review_rule"] == "CONFLICT_RELATIVE_EFFECTIVITY_DATE"


def test_rule_review_marks_anchor_assertion_mismatch_as_conflict():
    item = {
        "review_item_id": "review-item:effectivity-assertion-conflict",
        "subject_type": "EFFECTIVITY_CANDIDATE",
        "subject_id": "effectivity:assertion-conflict",
        "candidate_sha256": "0" * 64,
        "identity_status": "UNIQUE_NUMBER",
        "effectivity_subject_scope": "ASSERTING_DOCUMENT",
        "effectivity_subject_kind": "DOCUMENT",
        "date_normalized_candidate": "2026-02-16",
        "date_resolution_status": "DATE_RESOLVED_FROM_SIGNED_ISSUE_ANCHOR",
        "date_resolution_basis": "SIGNED_ISSUE_ANCHOR",
        "relative_offset_days": 45,
        "relative_anchor_raw": "ký",
        "relative_anchor_date_candidate": "2026-01-02",
        "relative_anchor_assertion_id": "assertion:issue-date",
        "relative_anchor_artifact_id": "artifact:issue-date",
        "relative_anchor_artifact_locator": "https://congbao.example.test/signed-anchor.pdf",
        "relative_anchor_source_content_sha256": "1" * 64,
        "relative_anchor_source_span_start": 0,
        "relative_anchor_source_span_end": 10,
        "relative_anchor_source_span_text": "2026-01-02",
        "asserting_document": {
            "document_id": "document:source",
            "official_source_url": "https://vbpl.example.test/1",
            "effective_from_asserted": "2026-02-17",
        },
        "artifact_id": "artifact:source",
        "artifact_locator": "$.data",
        "source_content_sha256": "2" * 64,
        "source_span_start": 0,
        "source_span_end": 5,
        "source_span_text": "hiệu lực",
        "expression_raw": "có hiệu lực sau 45 ngày kể từ ngày ký",
    }
    decision = _rule_assisted_decision(item, "RULE_ASSISTED_BASELINE", "2026-08-07T12:00:00+00:00")
    assert decision["decision"] == "CONFLICT"
    assert decision["review_rule"] == "CONFLICT_RELATIVE_EFFECTIVITY_DATE"


def test_rule_review_accepts_official_issue_date_metadata_with_explicit_provenance():
    item = {
        "review_item_id": "review-item:official-metadata-date",
        "subject_type": "EFFECTIVITY_CANDIDATE",
        "subject_id": "effectivity:official-metadata-date",
        "candidate_sha256": "0" * 64,
        "identity_status": "UNIQUE_NUMBER",
        "selection_basis": "CURATED_STATIC_SEED",
        "effectivity_subject_scope": "ASSERTING_DOCUMENT",
        "effectivity_subject_kind": "DOCUMENT",
        "date_normalized_candidate": "2026-01-01",
        "date_resolution_status": "DATE_RESOLVED_FROM_ISSUE_DATE",
        "date_resolution_basis": "ASSERTING_DOCUMENT_ISSUE_DATE",
        "asserting_document": {
            "document_id": "document:source",
            "official_source_url": (
                "https://vbpl-bientap-gateway.moj.gov.vn/api/qtdc/public/doc/123"
            ),
            "issue_date": "2026-01-01",
            "effective_from_asserted": "2026-01-01",
        },
        "artifact_id": "artifact:source",
        "artifact_locator": "$.data.documentContent.content.html_elements[1]",
        "source_content_sha256": "1" * 64,
        "source_span_start": 0,
        "source_span_end": 12,
        "source_span_text": "có hiệu lực",
        "source_context": "Văn bản này có hiệu lực kể từ ngày ban hành.",
        "expression_raw": "có hiệu lực kể từ ngày ban hành",
    }

    decision = _rule_assisted_decision(item, "reviewer@example.test", "2026-08-07T12:00:00+00:00")

    assert decision["decision"] == "VERIFIED"
    assert decision["review_rule"] == "VERIFY_OFFICIAL_METADATA_ISSUE_DATE"
    assert "normative_gold_eligible" not in decision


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
    for row in rows:
        row["asserting_node_candidate_id"] = "node:" + row["subject_id"]
        row["source_content_sha256"] = hashlib.sha256(row["source_context"].encode()).hexdigest()
        row["source_context_start"] = 0
        row["source_context_end"] = len(row["source_context"])
        row["source_span_start"] = 0
        row["source_span_end"] = len(row["source_span_text"])
        row["source_span_text"] = row["source_context"][: row["source_span_end"]]
    _seal_queue(queue_path, catalog, rows)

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
    assert result["needs_source_count"] == 4
    assert result["unresolved_review_items"] == 7
    assert (
        len(list(map(json.loads, (output / "needs_source_review.jsonl").read_text().splitlines())))
        == 4
    )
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
    assert all("normative_gold_eligible" not in row for row in adjudications)


def test_rule_assisted_decision_rejects_false_positives():
    """Kiểm tra quy tắc rà soát tự động loại bỏ các candidate giả (lead-in, boilerplate, biểu mẫu, tòa án)."""
    from labor_law_rag.cross_document.adjudication import _rule_assisted_decision

    base_action = {
        "review_item_id": "review:1",
        "subject_type": "LEGISLATIVE_ACTION_CANDIDATE",
        "subject_id": "action:1",
        "candidate_sha256": "dummy",
        "asserting_document": {"title": "Nghị định số 01/2020/NĐ-CP", "document_type": "Nghị định"},
        "ancestor_context": [],
        "candidate_target_documents": [],
    }

    # 1. Lead-in header
    item_header = base_action | {
        "source_context": "2. Sửa đổi, bãi bỏ các quy định sau đây:",
    }
    decision = _rule_assisted_decision(item_header, "reviewer", "2026-09-10T12:00:00+07:00")
    assert decision["decision"] == "REJECTED"
    assert decision["review_rule"] == "REJECT_LEAD_IN_HEADER"

    # 2. Generic boilerplate repeal without target documents
    item_boilerplate = base_action | {
        "source_context": "Bãi bỏ những quy định trước đây trái với Nghị định này.",
    }
    decision = _rule_assisted_decision(item_boilerplate, "reviewer", "2026-09-10T12:00:00+07:00")
    assert decision["decision"] == "REJECTED"
    assert decision["review_rule"] == "REJECT_GENERIC_CONFLICT_REPEAL"

    # 3. Operational template or CV
    item_template = base_action | {
        "source_context": "Bỏ các mẫu chứng từ: (1) Bảng kê quỹ BHYT để lại cho y tế cơ sở",
    }
    decision = _rule_assisted_decision(item_template, "reviewer", "2026-09-10T12:00:00+07:00")
    assert decision["decision"] == "REJECTED"
    assert decision["review_rule"] == "REJECT_OPERATIONAL_TEMPLATE_OR_INTERNAL_DISPATCH"

    # 4. Court decision effectivity
    item_court = {
        "review_item_id": "review:2",
        "subject_type": "EFFECTIVITY_CANDIDATE",
        "subject_id": "effectivity:1",
        "candidate_sha256": "dummy",
        "identity_status": "UNIQUE_NUMBER",
        "asserting_document": {"title": "Luật", "document_type": "Luật"},
        "source_context": "Quyết định của Toà án quy định tại khoản 1 Điều này có hiệu lực thi hành ngay.",
    }
    decision = _rule_assisted_decision(item_court, "reviewer", "2026-09-10T12:00:00+07:00")
    assert decision["decision"] == "REJECTED"
    assert decision["review_rule"] == "REJECT_EMBEDDED_EFFECTIVITY_SUBJECT_TYPE_MISMATCH"

    # 5. Provision-specific postponed effectivity
    item_provision = {
        "review_item_id": "review:3",
        "subject_type": "EFFECTIVITY_CANDIDATE",
        "subject_id": "effectivity:2",
        "candidate_sha256": "dummy",
        "identity_status": "UNIQUE_NUMBER",
        "asserting_document": {"title": "Nghị định", "document_type": "Nghị định"},
        "source_context": (
            "Các chế độ quy định tại Điều 9 và Điều 10 của Nghị định này có hiệu lực thi hành "
            "từ ngày 01 tháng 01 năm 2022."
        ),
    }
    decision = _rule_assisted_decision(item_provision, "reviewer", "2026-09-10T12:00:00+07:00")
    assert decision["decision"] == "REJECTED"
    assert decision["review_rule"] == "REJECT_EMBEDDED_EFFECTIVITY_SUBJECT_TYPE_MISMATCH"


def test_target_chain_accepts_official_source_typo_correction():
    item = {
        "target_resolution_status": "CANDIDATE_UNIQUE_EXACT_NUMBER",
        "target_resolution_basis": "OFFICIAL_SOURCE_NUMBER_TYPO_CORRECTION",
        "candidate_target_document_ids": ["document:2"],
        "candidate_target_documents": [
            {
                "document_id": "document:2",
                "identity_status": "UNIQUE_NUMBER",
                "official_source_url": "https://vbpl.vn/example",
            }
        ],
        "number_matches": [
            {
                "candidate_document_ids": ["document:2"],
                "match_status": "CANDIDATE_UNIQUE_EXACT_NUMBER",
            }
        ],
    }
    assert _target_chain_complete(item)


@pytest.mark.parametrize("tamper", [False, True])
def test_named_target_source_binding_is_checked_after_queue_sealing(tmp_path, tamper):
    from labor_law_rag.cross_document.action_targets import resolve_action_targets

    catalog, identity, legal, _ = _fixture(tmp_path)
    catalog_hash = hashlib.sha256(catalog.read_bytes()).hexdigest()
    documents = [
        json.loads(line) for line in (identity / "documents.jsonl").read_text().splitlines()
    ]
    documents[0] |= {"artifact_id": "artifact:1", "artifact_locator": "$.data"}
    documents[1] |= {"title": "Luật Kiểm thử số 2/2026/NĐ-CP", "type_raw": "Luật"}
    _run(
        identity,
        catalog_hash,
        {"documents.jsonl": _write_jsonl(identity / "documents.jsonl", documents)},
    )
    structure = tmp_path / "source-structure"
    raw = structure / "raw.json"
    raw.write_text(
        json.dumps(
            {
                "data": {
                    "id": "1",
                    "documentContent": {
                        "content": "<p>Luật này bãi bỏ Luật Kiểm thử số 2/2026/NĐ-CP.</p><p>Điều 1. Bãi bỏ văn bản số 2.</p>"
                    },
                }
            }
        )
    )
    manifest = structure / "manifest.json"
    payload = json.loads(manifest.read_text())
    for record in payload["artifacts"]:
        record["sha256"] = hashlib.sha256(raw.read_bytes()).hexdigest()
    manifest.write_text(json.dumps(payload))
    run = json.loads((structure / "run.json").read_text())
    run["manifest_sha256"] = hashlib.sha256(manifest.read_bytes()).hexdigest()
    (structure / "run.json").write_text(json.dumps(run))
    targets = tmp_path / "named-targets"
    resolve_action_targets(catalog, legal, identity, targets)
    target = json.loads((targets / "action_target_candidates.jsonl").read_text())
    assert target["target_resolution_status"] == "CANDIDATE_UNIQUE_NAMED_SOURCE"
    queue_dir = tmp_path / "named-queue"
    build_review_queue(catalog, identity, legal, targets, queue_dir)
    queue_path = queue_dir / "priority_review_queue.jsonl"
    if tamper:
        rows = [json.loads(line) for line in queue_path.read_text().splitlines()]
        row = next(r for r in rows if r["subject_type"] == "LEGISLATIVE_ACTION_CANDIDATE")
        row["target_resolution_evidence"]["text"] = "Luật này bãi bỏ luật khác."
        queue_run = json.loads((queue_dir / "run.json").read_text())
        queue_run["output_sha256"][queue_path.name] = _write_jsonl(queue_path, rows)
        (queue_dir / "run.json").write_text(json.dumps(queue_run))
        with pytest.raises(AdjudicationError, match="named target source binding mismatch"):
            review_queue(queue_path, tmp_path / "review", "Trần Phúc Toàn")
    else:
        review_queue(queue_path, tmp_path / "review", "Trần Phúc Toàn")
        rows = [
            json.loads(line)
            for line in (tmp_path / "review/adjudications.jsonl").read_text().splitlines()
        ]
        assert (
            next(r for r in rows if r["subject_type"] == "LEGISLATIVE_ACTION_CANDIDATE")["decision"]
            == "VERIFIED"
        )


def test_source_fields_preserves_legacy_schema_and_forwards_only_list_proof():
    from labor_law_rag.cross_document.adjudication import _source_fields

    legacy = _source_fields({"artifact_id": "artifact"})
    assert "document_list_operation" not in legacy
    item = _source_fields({"document_list_operation": True, "source_list_item_locator": "child"})
    assert item["source_list_item_locator"] == "child"
    assert set(item) - set(legacy) == {
        "document_list_operation",
        "source_list_item_locator",
        "source_list_item_node_candidate_id",
    }


@pytest.mark.parametrize("change", ["consumer", "priority", "source"])
def test_queue_compatibility_keeps_core_producer_logic_locked(tmp_path, monkeypatch, change):
    import ast

    from labor_law_rag.cross_document import adjudication

    source = Path(adjudication.__file__).read_text()
    tree = ast.parse(source)
    for node in tree.body:
        if isinstance(node, ast.FunctionDef):
            if change == "consumer" and node.name == "_verify_review_queue":
                node.body = [ast.Pass()]
            if change == "priority" and node.name == "_priority":
                node.body = [ast.Return(value=ast.Constant(value="P9"))]
            if change == "source" and node.name == "_source_fields":
                node.body = [ast.Return(value=ast.Dict(keys=[], values=[]))]
    producer = tmp_path / "producer.py"
    producer.write_text(ast.unparse(tree))
    run = {
        "schema_version": 2,
        "provision_scope_dir": str(tmp_path),
        "domain_processing_code_sha256": hashlib.sha256(producer.read_bytes()).hexdigest(),
        "catalog_sha256": "catalog",
    }

    def reached_scope(*args, **kwargs):
        raise RuntimeError("scope validation reached")

    monkeypatch.setattr(adjudication, "load_provision_domain_scope", reached_scope)
    if change == "consumer":
        with pytest.raises(RuntimeError, match="scope validation reached"):
            adjudication.verify_domain_processing_partition(
                tmp_path, run, queue_producer_code_path=producer
            )
    else:
        with pytest.raises(AdjudicationError, match="producer logic mismatch"):
            adjudication.verify_domain_processing_partition(
                tmp_path, run, queue_producer_code_path=producer
            )
