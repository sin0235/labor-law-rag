from contracts.qa.v1.loader import cases, consumer_input
from contracts.qa.v1.validate import validate_fixture, validate_input


def test_all_checked_in_cases_match_their_verdicts():
    items = cases()
    assert len(items) == 28
    assert len({item["case_id"] for item in items}) == len(items)
    assert all(validate_fixture(item) == [] for item in items)


def test_invalid_input_is_not_a_qa_abstention():
    item = next(item for item in cases() if item["case_id"] == "snapshot_mismatch")
    assert validate_input(item) == ["SNAPSHOT_MISMATCH"]
    assert "qa_response" not in item["expected"]


def test_consumer_input_does_not_leak_oracle_or_bad_candidate():
    item = next(item for item in cases() if item["case_id"] == "unsupported_semantics")
    assert set(consumer_input(item)) == {"request", "retrieved_units", "support_links"}
