from datetime import date

import pytest

from labor_law_rag.temporal.interval_coverage import merge_intervals, uncovered_segments


def test_merge_and_uncovered_segments_clamp_half_open_ranges():
    target = (date(2020, 1, 1), date(2020, 1, 11))
    intervals = [
        (date(2019, 12, 31), date(2020, 1, 4)),
        (date(2020, 1, 4), date(2020, 1, 6)),
        (date(2020, 1, 8), date(2020, 1, 12)),
    ]

    assert merge_intervals(intervals) == [
        (date(2019, 12, 31), date(2020, 1, 6)),
        (date(2020, 1, 8), date(2020, 1, 12)),
    ]
    assert uncovered_segments(target, intervals) == [(date(2020, 1, 6), date(2020, 1, 8))]


def test_interval_coverage_rejects_empty_or_invalid_ranges():
    with pytest.raises(ValueError):
        merge_intervals([(date(2020, 1, 2), date(2020, 1, 2))])
    with pytest.raises(ValueError):
        uncovered_segments((date(2020, 1, 2), date(2020, 1, 2)), [])
