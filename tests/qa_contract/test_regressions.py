"""Regression checks for the contract review, including untrusted JSON values."""

import copy
import json

import pytest

from contracts.qa.v1.build_fixtures import build
from contracts.qa.v1.examples import consumer_demo as demo
from contracts.qa.v1.loader import cases, consumer_input
from contracts.qa.v1.validate import validate_fixture, validate_input, validate_response


def sample(name="direct_answer"):
    return next(c for c in cases() if c["case_id"] == name)


@pytest.mark.parametrize("value", [[], {}, True, 1, None])
def test_invalid_interval_status_is_input_error(value):
    c = sample()
    c["retrieved_units"][0]["temporal"]["legal_interval"]["verification_status"] = value
    assert validate_input(c) == ["INPUT_SHAPE"]
    assert validate_response(c, c["expected"]["qa_response"]) == ["INPUT_SHAPE"]


@pytest.mark.parametrize(
    "field,value", [("unit_id", []), ("unit_id", {}), ("normative_retrieval_eligible", 1)]
)
def test_malformed_evidence_is_shape_error(field, value):
    c = sample()
    r = c["expected"]["qa_response"]
    r["evidence"][0][field] = value
    assert validate_response(c, r) == ["RESPONSE_SHAPE"]


@pytest.mark.parametrize("value", [True, 1.0, "1", [], None])
def test_step_order_requires_integer(value):
    c = sample()
    r = c["expected"]["qa_response"]
    r["evidence_path"][0]["steps"][0]["order"] = value
    assert validate_response(c, r) == ["PATH_MISMATCH"]


def test_missing_fields_differ_from_null():
    c = sample()
    r = c["expected"]["qa_response"]
    del r["citations"][0]["official_source_url"]
    assert validate_response(c, r) == ["RESPONSE_SHAPE"]
    del c["request"]["legal_as_of"]
    assert validate_input(c) == ["INPUT_SHAPE"]


@pytest.mark.parametrize("field", ["case_id", "description", "expected"])
def test_fixture_envelope_required_fields(field):
    c = sample()
    del c[field]
    assert validate_fixture(c) == ["FIXTURE_SHAPE"]


def test_upstream_relation_status_and_open_end_remain_distinct():
    c = sample("relation_guidance")
    r = c["expected"]["qa_response"]
    assert validate_response(c, r) == []
    for status in ("VERIFIED_ACTION_BACKED_RELATION", "UNMAPPED"):
        for obj in (c["retrieved_units"][0], r["evidence"][0]):
            obj["verification_status"] = status
            obj["temporal"]["legal_interval"]["verification_status"] = status
        errors = validate_response(c, r)
        assert (errors == []) == (status == "VERIFIED_ACTION_BACKED_RELATION")
    c = sample("relation_guidance")
    r = c["expected"]["qa_response"]
    for obj in (c["retrieved_units"][0], r["evidence"][0]):
        obj["temporal"]["legal_interval"].update(
            valid_to=None, end_bound_state="OPEN_ENDED_VERIFIED"
        )
    assert "TEMPORAL_MISMATCH" in validate_response(c, r)


def test_closure_boundary_is_inclusive():
    c = sample("after_closure")
    r = c["candidate_response"]
    assert validate_response(c, r) == ["TEMPORAL_MISMATCH"]
    c["request"]["legal_as_of"] = "2025-05-31"
    assert validate_response(c, r) == []


def test_rebuild_matches_checked_in_json():
    assert {c["case_id"]: c for c in build()} == {c["case_id"]: c for c in cases()}


def test_loader_rejects_empty_and_duplicate_cases(tmp_path):
    with pytest.raises(ValueError):
        cases(tmp_path)
    for name in ("a", "b"):
        (tmp_path / f"{name}.json").write_text(json.dumps(sample()), encoding="utf-8")
    with pytest.raises(ValueError):
        cases(tmp_path)


def test_consumer_cannot_mutate_oracle_input():
    c = sample()
    before = copy.deepcopy(c)
    consumer_input(c)["retrieved_units"][0]["text_raw"] = "changed"
    assert c == before


def test_evaluator_accepts_supported_alternate_wording():
    c = sample()
    r = c["expected"]["qa_response"]
    claim = "Theo quy tắc mô phỏng, thời hạn gửi thông báo là 10 ngày kể từ ngày nhận yêu cầu"
    r["answer"] = claim + " [1]"
    r["evidence_path"][0]["claim_text"] = claim
    assert demo.evaluate(c, r)["passed"]


@pytest.mark.parametrize("fault", ["semantic", "status", "candidate", "input", "generation"])
def test_demo_cli_fails_on_regression(monkeypatch, fault):
    items = cases()
    by_id = {c["case_id"]: c for c in items}
    if fault == "semantic":
        by_id["direct_answer"]["expected"]["semantic_assertions"] = [
            {"kind": "contains", "text": "missing fact"}
        ]
    elif fault == "status":
        by_id["no_results"]["expected"]["semantic_assertions"] = [
            {"kind": "status", "text": "OUT_OF_SCOPE"}
        ]
    elif fault == "candidate":
        by_id["bad_citation"]["expected"]["candidate_response_verifier"] = {
            "verdict": "PASS",
            "error_codes": [],
        }
    elif fault == "input":
        by_id["snapshot_mismatch"]["expected"]["input_validation"] = {
            "verdict": "PASS",
            "error_codes": [],
        }
    else:
        bad = {
            "answer": None,
            "evidence": [],
            "citations": [],
            "evidence_path": [],
            "status": "OUT_OF_SCOPE",
        }
        monkeypatch.setattr(demo, "generate_direct", lambda _: bad)
    monkeypatch.setattr(demo, "cases", lambda: items)
    monkeypatch.setattr("sys.argv", ["consumer_demo.py", "--all"])
    assert demo.main() == 1


def test_demo_accepts_expected_negative_verdicts():
    reports = demo.run_all()
    assert len(reports) == 28
    assert all(r["passed"] for r in reports)
