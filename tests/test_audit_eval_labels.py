"""Kiểm hàm trạng thái theo ngày và khung đánh giá v3 của scripts/evaluation/audit_eval_labels.py."""

from scripts.evaluation.audit_eval_labels import (
    audit,
    frame,
    publication_day,
    status_on,
    versions_by_article,
)


def test_status_on_boundaries():
    versions = [("2015-01-01", "2020-07-01"), ("2020-07-01", None)]
    assert status_on(versions, "2020-06-30") == "COVERS"
    assert status_on(versions, "2020-07-01") == "COVERS"  # version cũ kết thúc, version mới bắt đầu
    assert status_on([("2015-01-01", "2020-07-01")], "2020-07-01") == "ENDED"  # valid_to loại trừ
    assert status_on([("2030-01-01", None)], "2026-09-04") == "NOT_YET"
    assert status_on([(None, "2020-01-01")], "2019-01-01") == "UNKNOWN_START"
    assert status_on(None, "2026-09-04") == "NO_VERSION"


def test_publication_day_parses_vietnamese_format():
    assert publication_day("08:59 11/08/2021") == "2021-08-11"
    assert publication_day(None) is None
    assert publication_day("không có ngày") is None


def test_frame_separates_stale_from_label_problem():
    assert frame(["COVERS"], ["COVERS"]) == "SNAPSHOT_VALID"
    assert frame(["ENDED", "ENDED"], ["COVERS", "COVERS"]) == "REPLAY_AT_PUBLICATION"
    assert frame(["ENDED", "COVERS"], ["COVERS", "COVERS"]) == "REPLAY_AT_PUBLICATION"
    assert frame(["ENDED"], ["ENDED"]) == "LABEL_REVIEW_NEEDED"
    assert frame(["ENDED"], ["NO_PUBLICATION_DATE"]) == "LABEL_REVIEW_NEEDED"


def test_versions_ignore_legislative_action_rows():
    rows = [
        {
            "unit_type": "LEGISLATIVE_ACTION",
            "document": {"number": "1/2020/QH14"},
            "structure": {"path": ["ARTICLE:1"]},
            "temporal": {"legal_interval": {"valid_from": "2020-01-01", "valid_to": None}},
        },
        {
            "unit_type": "PROVISION_VERSION",
            "document": {"number": "1/2020/QH14"},
            "structure": {"path": ["ARTICLE:1", "CLAUSE:2"]},
            "temporal": {"legal_interval": {"valid_from": "2020-01-01", "valid_to": "2021-01-01"}},
        },
    ]
    assert versions_by_article(rows) == {"1/2020/QH14::article:1": [("2020-01-01", "2021-01-01")]}


def test_gate_rejects_gold_that_interval_only_calls_valid():
    freeze = [
        {
            "query_id": "q",
            "gold_epoch": "STALE",
            "current_detail": None,
            "source_article_keys": ["1/2020/QH14::article:1"],
        }
    ]
    labels = {"q": {"question_time_mentions": [{"date": "2021-06-01"}]}}
    records = {"q": {"publication_text": "08:59 11/05/2021", "publication_is_legal_as_of": False}}
    versions = {"1/2020/QH14::article:1": [("2020-01-01", None)]}
    # Điều có valid_to rỗng: interval thô là COVERS tại ngày đăng, nhưng snapshot cũng COVERS nên là SNAPSHOT_VALID.
    assert audit(freeze, labels, records, versions)[0]["frame_v3"] == "SNAPSHOT_VALID"
    versions = {"1/2020/QH14::article:1": [("2020-01-01", "2022-01-01")]}
    open_gate = audit(freeze, labels, records, versions, lambda day: {"1/2020/QH14::article:1"})[0]
    assert open_gate["frame_v3"] == "REPLAY_AT_PUBLICATION"
    assert open_gate["event_after_publication"] is True
    closed = audit(freeze, labels, records, versions, lambda day: set())[0]
    assert closed["frame_v3"] == "LABEL_REVIEW_NEEDED"
    assert closed["gold"][0]["gate_valid_at_publication"] is False
