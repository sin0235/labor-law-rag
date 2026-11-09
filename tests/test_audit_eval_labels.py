"""Kiểm hàm trạng thái theo ngày và khung đánh giá v3 của scripts/audit_eval_labels.py."""

from scripts.audit_eval_labels import frame, publication_day, status_on, versions_by_article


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
        {"unit_type": "LEGISLATIVE_ACTION", "document": {"number": "1/2020/QH14"},
         "structure": {"path": ["ARTICLE:1"]}, "temporal": {"legal_interval": {"valid_from": "2020-01-01", "valid_to": None}}},
        {"unit_type": "PROVISION_VERSION", "document": {"number": "1/2020/QH14"},
         "structure": {"path": ["ARTICLE:1", "CLAUSE:2"]}, "temporal": {"legal_interval": {"valid_from": "2020-01-01", "valid_to": "2021-01-01"}}},
    ]
    assert versions_by_article(rows) == {"1/2020/QH14::article:1": [("2020-01-01", "2021-01-01")]}
