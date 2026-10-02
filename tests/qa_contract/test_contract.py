"""Contract checks that catch plausible QA integration failures."""

from __future__ import annotations

import copy

from contracts.qa.v1.loader import cases
from contracts.qa.v1.validate import check_semantics, validate_input, validate_response


def _case(case_id: str) -> dict:
    return next(item for item in cases() if item["case_id"] == case_id)


def test_source_fields_cannot_be_forged():
    item = _case("direct_answer")
    response = copy.deepcopy(item["expected"]["qa_response"])
    response["evidence"][0]["provenance"]["source_locator"] = "$.fabricated"
    assert "EVIDENCE_METADATA_MISMATCH" in validate_response(item, response)


def test_half_open_interval_and_future_action():
    item = _case("direct_answer")
    item["request"]["legal_as_of"] = "2026-01-01"
    assert "TEMPORAL_MISMATCH" in validate_response(item, item["expected"]["qa_response"])
    future = _case("future_action")
    assert "TEMPORAL_MISMATCH" in validate_response(future, future["candidate_response"])


def test_unknown_unit_does_not_block_valid_path():
    item = _case("mixed_candidates")
    assert validate_response(item, item["expected"]["qa_response"]) == []


def test_cross_source_citation_and_unlinked_action_fail():
    for case_id, code in (
        ("cross_source_citation", "SOURCE_MISMATCH"),
        ("wrong_support_link", "SUPPORT_LINK_MISMATCH"),
    ):
        item = _case(case_id)
        assert code in validate_response(item, item["candidate_response"])


def test_shape_pass_is_not_semantic_support():
    item = _case("unsupported_semantics")
    candidate = item["candidate_response"]
    assert validate_response(item, candidate) == []
    assert check_semantics(candidate, item["expected"]["semantic_assertions"])["verdict"] == "FAIL"


def test_answer_requires_all_claims_to_have_paths():
    item = _case("direct_answer")
    response = copy.deepcopy(item["expected"]["qa_response"])
    response["answer"] += ". Quyền bổ sung không có nguồn"
    assert "UNSUPPORTED_CLAIM" in validate_response(item, response)


def test_malformed_untrusted_values_return_errors_instead_of_crashing():
    item = _case("direct_answer")
    item["retrieved_units"][0]["unit_id"] = ["bad"]
    assert "INPUT_SHAPE" in validate_input(item)
    item = _case("direct_answer")
    response = copy.deepcopy(item["expected"]["qa_response"])
    response["citations"][0]["marker"] = ["bad"]
    assert "CITATION_MISMATCH" in validate_response(item, response)
