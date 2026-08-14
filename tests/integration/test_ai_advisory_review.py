import csv
import hashlib
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from labor_law_rag.temporal.ai_advisory_review import (
    _classify,
    build_blind_requests,
    collect_advisory_batch,
    compare_reviews,
    load_blind_cases,
    submit_advisory_batch,
    validate_advisory_output,
)
from labor_law_rag.temporal.manual_double_review import _REVIEW_FIELDS, _case_checksum


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _write_csv(path: Path, rows: list[dict]) -> None:
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=_REVIEW_FIELDS)
        writer.writeheader()
        writer.writerows(rows)


def _packet_fixture(tmp_path: Path) -> Path:
    raw_dir = tmp_path / "data" / "raw"
    raw_dir.mkdir(parents=True)
    artifact_path = raw_dir / "artifact.json"
    artifact_path.write_text(
        json.dumps({"data": {"references": [{"text": "Nguồn trực tiếp"}]}}),
        encoding="utf-8",
    )
    master_path = tmp_path / "master.csv"

    base = {field: "" for field in _REVIEW_FIELDS}
    base |= {
        "review_batch_id": "double-review:test",
        "audit_scope": "CRITICAL_DECISION",
        "selection_stratum": "CRITICAL",
        "master_sha256": "",
        "snapshot_cutoff": "2026-08-04",
        "review_case_id": "case-1",
        "case_type": "ADJUDICATION_CONFLICT",
        "priority": "CRITICAL",
        "reason_code": "AMBIGUOUS_EXACT_NUMBER",
        "workflow_action": "CHOOSE_EXACT_TARGET_OR_KEEP_CONFLICT",
        "source_document_number": "01/2025/TT-X",
        "source_document_title": "Văn bản nguồn",
        "target_document_number": "02/2025/TT-X",
        "target_document_title": "Văn bản đích",
        "subject_id": "action-1",
        "legal_object_type": "AMEND",
        "allowed_decisions": "VERIFIED_TARGET | REVIEWED_OUT | NEEDS_SOURCE",
        "artifact_key": "vbpl-test-record",
        "artifact_sha256": _sha256(artifact_path),
        "official_source_url": "https://vbpl.vn/test",
        "storage_path": artifact_path.relative_to(tmp_path).as_posix(),
        "artifact_locator": "$.data.references[0]",
        "source_span_text": "Nguồn trực tiếp",
        "target_identity_candidates_json": "[]",
        "temporal_context_json": "{}",
        "counter_evidence_actions_json": "[]",
        "base_rule_context_json": "{}",
        "normative_graph_eligible": "false",
        "normative_gold_eligible": "false",
    }
    master_fields = [
        field
        for field in _REVIEW_FIELDS
        if field
        not in {
            "review_batch_id",
            "reviewer_slot",
            "review_order",
            "audit_scope",
            "selection_stratum",
            "case_checksum",
            "master_sha256",
            "target_identity_candidates_json",
            "temporal_context_json",
            "counter_evidence_actions_json",
            "base_rule_context_json",
            "reviewer_name",
            "identity_check",
            "artifact_checksum_check",
            "locator_and_span_check",
            "temporal_scope_check",
            "independent_decision",
            "independent_basis",
            "additional_official_source_urls",
            "reviewed_at",
        }
    ]
    with master_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=master_fields)
        writer.writeheader()
        writer.writerow({field: base.get(field, "") for field in master_fields})
    base["master_sha256"] = _sha256(master_path)
    base["case_checksum"] = _case_checksum(base)

    packet_dir = tmp_path / "packet"
    packet_dir.mkdir()
    rows = {}
    for slot in ("A", "B"):
        row = base | {"reviewer_slot": slot, "review_order": "1"}
        rows[slot] = [row]
        _write_csv(packet_dir / f"reviewer_{slot}.csv", rows[slot])
    protocol_path = packet_dir / "REVIEW_PROTOCOL.md"
    protocol_path.write_text("Kiểm tra nguồn chính thức trước khi quyết định.\n", encoding="utf-8")
    run = {
        "schema_version": 1,
        "status": "READY_FOR_INDEPENDENT_REVIEW",
        "review_batch_id": "double-review:test",
        "master_csv": master_path.relative_to(tmp_path).as_posix(),
        "master_sha256": _sha256(master_path),
        "case_set_sha256": hashlib.sha256(b"case-1").hexdigest(),
        "counts": {"cases_per_reviewer": 1},
        "output_sha256": {
            "reviewer_A.csv": _sha256(packet_dir / "reviewer_A.csv"),
            "reviewer_B.csv": _sha256(packet_dir / "reviewer_B.csv"),
            "REVIEW_PROTOCOL.md": _sha256(protocol_path),
        },
    }
    (packet_dir / "run.json").write_text(json.dumps(run, ensure_ascii=False), encoding="utf-8")
    return packet_dir


def _read_rows(path: Path) -> list[dict]:
    with path.open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def _refresh_packet_hash(packet_dir: Path, name: str) -> None:
    run_path = packet_dir / "run.json"
    run = json.loads(run_path.read_text(encoding="utf-8"))
    run["output_sha256"][name] = _sha256(packet_dir / name)
    run_path.write_text(json.dumps(run, ensure_ascii=False), encoding="utf-8")


def test_load_blind_cases_verifies_packet_and_extracts_locator_evidence(tmp_path):
    packet_dir = _packet_fixture(tmp_path)

    run, cases = load_blind_cases(packet_dir, tmp_path)

    assert run["review_batch_id"] == "double-review:test"
    assert len(cases) == 1
    assert cases[0]["source_evidence"] == {"text": "Nguồn trực tiếp"}
    assert cases[0]["normative_graph_eligible"] is False
    assert cases[0]["normative_gold_eligible"] is False


def test_load_blind_cases_reconstructs_base_rule_checksum_from_json_source(tmp_path):
    packet_dir = _packet_fixture(tmp_path)
    source = _read_rows(packet_dir / "reviewer_A.csv")[0]
    source["target_document_number"] = None
    source["target_document_title"] = None
    expected_checksum = _case_checksum(source)

    for slot in ("A", "B"):
        path = packet_dir / f"reviewer_{slot}.csv"
        rows = _read_rows(path)
        rows[0]["case_checksum"] = expected_checksum
        _write_csv(path, rows)
        _refresh_packet_hash(packet_dir, path.name)

    base_rule_dir = tmp_path / "base-rule"
    base_rule_dir.mkdir()
    (base_rule_dir / "base_rule_review_cases.jsonl").write_text(
        json.dumps(source, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    run_path = packet_dir / "run.json"
    run = json.loads(run_path.read_text(encoding="utf-8"))
    run["base_rule_review"] = {"path": base_rule_dir.relative_to(tmp_path).as_posix()}
    run_path.write_text(json.dumps(run, ensure_ascii=False), encoding="utf-8")

    _, cases = load_blind_cases(packet_dir, tmp_path)

    assert cases[0]["case_checksum"] == expected_checksum


def test_load_blind_cases_rejects_immutable_mismatch(tmp_path):
    packet_dir = _packet_fixture(tmp_path)
    path = packet_dir / "reviewer_B.csv"
    rows = _read_rows(path)
    rows[0]["allowed_decisions"] = "REVIEWED_OUT"
    rows[0]["case_checksum"] = _case_checksum(rows[0])
    _write_csv(path, rows)
    _refresh_packet_hash(packet_dir, path.name)

    with pytest.raises(ValueError, match="immutable"):
        load_blind_cases(packet_dir, tmp_path)


def test_load_blind_cases_rejects_artifact_path_outside_project(tmp_path):
    packet_dir = _packet_fixture(tmp_path)
    for slot in ("A", "B"):
        path = packet_dir / f"reviewer_{slot}.csv"
        rows = _read_rows(path)
        rows[0]["storage_path"] = "../outside.json"
        _write_csv(path, rows)
        _refresh_packet_hash(packet_dir, path.name)

    with pytest.raises(ValueError, match="ngoài project root"):
        load_blind_cases(packet_dir, tmp_path)


def test_build_blind_requests_excludes_human_and_upstream_decisions(tmp_path):
    packet_dir = _packet_fixture(tmp_path)
    for slot in ("A", "B"):
        path = packet_dir / f"reviewer_{slot}.csv"
        rows = _read_rows(path)
        rows[0]["reviewer_name"] = f"Reviewer {slot}"
        rows[0]["independent_decision"] = "REVIEWED_OUT"
        rows[0]["independent_basis"] = "Không thuộc phạm vi."
        _write_csv(path, rows)
        _refresh_packet_hash(packet_dir, path.name)

    run, cases = load_blind_cases(packet_dir, tmp_path)
    requests = build_blind_requests(run, cases, "claude-opus-5")
    serialized = json.dumps(requests, ensure_ascii=False)

    assert len(requests) == 1
    assert requests[0]["custom_id"].startswith("ai-review-")
    for forbidden in (
        "reviewer_name",
        "independent_decision",
        "independent_basis",
        "existing_decision",
        "existing_basis",
        "review_order",
        str(tmp_path.resolve()),
    ):
        assert forbidden not in serialized
    assert requests[0]["params"]["model"] == "claude-opus-5"
    assert requests[0]["params"]["thinking"] == {"type": "adaptive"}
    assert requests[0]["params"]["output_config"]["format"]["type"] == "json_schema"


def _advisory(case: dict) -> dict:
    return {
        "review_case_id": case["review_case_id"],
        "case_checksum": case["case_checksum"],
        "review_role": "ADVISORY",
        "identity_check": "PASS",
        "artifact_checksum_check": "PASS",
        "locator_and_span_check": "PASS",
        "temporal_scope_check": "NOT_APPLICABLE",
        "advisory_decision": "NEEDS_SOURCE",
        "advisory_basis": "Nguồn hiện có chưa phân biệt được target.",
        "evidence_locators": [case["artifact_locator"]],
        "additional_official_source_urls": [],
        "confidence": "MEDIUM",
        "requires_human_adjudication": True,
    }


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("review_role", "HUMAN"),
        ("confidence", "CERTAIN"),
        ("identity_check", "UNKNOWN"),
        ("advisory_decision", "VERIFIED"),
        ("review_case_id", "other-case"),
    ],
)
def test_validate_advisory_output_rejects_invalid_contract(tmp_path, field, value):
    _, cases = load_blind_cases(_packet_fixture(tmp_path), tmp_path)
    advisory = _advisory(cases[0])
    advisory[field] = value

    with pytest.raises(ValueError):
        validate_advisory_output(cases[0], advisory)


def test_validate_advisory_output_forces_fail_closed_checks(tmp_path):
    _, cases = load_blind_cases(_packet_fixture(tmp_path), tmp_path)
    advisory = _advisory(cases[0])
    advisory["locator_and_span_check"] = "INSUFFICIENT"
    advisory["requires_human_adjudication"] = False

    with pytest.raises(ValueError, match="human adjudication"):
        validate_advisory_output(cases[0], advisory)


def test_classify_covers_three_review_states():
    assert _classify("X", "X", "X") == "THREE_WAY_AGREEMENT"
    assert _classify("X", "X", "Y") == "HUMAN_AGREEMENT_AI_DIFFERS"
    assert _classify("X", "Y", "X") == "REVIEWER_A_AI_AGREE"
    assert _classify("X", "Y", "Y") == "REVIEWER_B_AI_AGREE"
    assert _classify("X", "Y", "Z") == "THREE_WAY_DISAGREEMENT"
    assert _classify("", "Y", "Y") == "MISSING_OR_INVALID_REVIEW"


def test_compare_reviews_keeps_empty_human_reviews_fail_closed(tmp_path):
    _, cases = load_blind_cases(_packet_fixture(tmp_path), tmp_path)
    valid = validate_advisory_output(cases[0], _advisory(cases[0]))

    rows = compare_reviews(cases, {cases[0]["review_case_id"]: valid})

    assert rows[0]["comparison_class"] == "MISSING_OR_INVALID_REVIEW"
    assert rows[0]["requires_human_adjudication"] is True
    assert rows[0]["normative_graph_eligible"] is False
    assert rows[0]["normative_gold_eligible"] is False


class _FakeBatches:
    def __init__(self, results=()):
        self.create_calls = 0
        self._results = list(results)

    def create(self, requests):
        self.create_calls += 1
        self.requests = requests
        return SimpleNamespace(id="msgbatch_test", processing_status="in_progress")

    def retrieve(self, batch_id):
        return SimpleNamespace(
            id=batch_id,
            processing_status="ended",
            request_counts=SimpleNamespace(
                processing=0, succeeded=len(self._results), errored=0, canceled=0, expired=0
            ),
        )

    def results(self, batch_id):
        return iter(self._results)


class _FakeClient:
    def __init__(self, batches):
        self.messages = SimpleNamespace(batches=batches)


def _succeeded_result(custom_id: str, advisory: dict):
    message = SimpleNamespace(
        stop_reason="end_turn",
        content=[SimpleNamespace(type="text", text=json.dumps(advisory, ensure_ascii=False))],
        usage=SimpleNamespace(input_tokens=100, output_tokens=50),
    )
    return SimpleNamespace(
        custom_id=custom_id,
        result=SimpleNamespace(type="succeeded", message=message),
    )


def test_submit_advisory_batch_resumes_without_duplicate_submit(tmp_path):
    packet_dir = _packet_fixture(tmp_path)
    output_dir = tmp_path / "output"
    batches = _FakeBatches()
    client = _FakeClient(batches)

    first = submit_advisory_batch(packet_dir, output_dir, tmp_path, client=client)
    second = submit_advisory_batch(packet_dir, output_dir, tmp_path, client=client)

    assert first["provider_batch_id"] == second["provider_batch_id"] == "msgbatch_test"
    assert batches.create_calls == 1
    assert first["status"] == "SUBMITTED"
    assert first["normative_graph_eligible"] is False
    assert first["normative_gold_eligible"] is False


def test_collect_advisory_batch_writes_valid_decisions_and_missing_errors(tmp_path):
    packet_dir = _packet_fixture(tmp_path)
    output_dir = tmp_path / "output"
    run, cases = load_blind_cases(packet_dir, tmp_path)
    requests = build_blind_requests(run, cases, "claude-opus-5")
    advisory = _advisory(cases[0])
    batches = _FakeBatches([_succeeded_result(requests[0]["custom_id"], advisory)])
    client = _FakeClient(batches)
    submit_advisory_batch(packet_dir, output_dir, tmp_path, client=client)

    result = collect_advisory_batch(packet_dir, output_dir, tmp_path, client=client)

    assert result["status"] == "SUCCEEDED_ADVISORY"
    assert result["counts"]["succeeded"] == 1
    assert result["counts"]["errors"] == 0
    decisions = [
        json.loads(line)
        for line in (output_dir / "advisory_decisions.jsonl")
        .read_text(encoding="utf-8")
        .splitlines()
    ]
    assert decisions[0]["review_role"] == "ADVISORY"
    assert decisions[0]["normative_graph_eligible"] is False
    assert decisions[0]["normative_gold_eligible"] is False


def test_collect_advisory_batch_fails_closed_on_refusal(tmp_path):
    packet_dir = _packet_fixture(tmp_path)
    output_dir = tmp_path / "output"
    run, cases = load_blind_cases(packet_dir, tmp_path)
    request = build_blind_requests(run, cases, "claude-opus-5")[0]
    message = SimpleNamespace(stop_reason="refusal", content=[], usage=None)
    result_row = SimpleNamespace(
        custom_id=request["custom_id"],
        result=SimpleNamespace(type="succeeded", message=message),
    )
    batches = _FakeBatches([result_row])
    client = _FakeClient(batches)
    submit_advisory_batch(packet_dir, output_dir, tmp_path, client=client)

    result = collect_advisory_batch(packet_dir, output_dir, tmp_path, client=client)

    assert result["status"] == "PARTIAL_FAILED_CLOSED"
    assert result["counts"]["refusal"] == 1
    assert result["counts"]["errors"] == 1
