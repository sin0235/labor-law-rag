"""Hàm dùng chung để đối soát độ phủ các khoảng ngày nửa mở."""

from __future__ import annotations

from datetime import date


def unresolved_transition_ids(interval: dict, transitions: list[dict]) -> list[str]:
    """Chỉ chặn interval giao mốc Action chưa phân giải của cùng provision."""
    start, end = interval.get("valid_from"), interval.get("valid_to")
    result = []
    for transition in transitions:
        if not transition.get("chain_status", "").startswith("BLOCKED_"):
            continue
        event = transition.get("effective_date")
        if event is None or start is None or (start <= event and (end is None or event < end)):
            result.append(transition["transition_candidate_id"])
    return sorted(set(result))


def _validated_interval(value: object, name: str) -> tuple[date, date]:
    if (
        not isinstance(value, (list, tuple))
        or len(value) != 2
        or type(value[0]) is not date
        or type(value[1]) is not date
        or value[0] >= value[1]
    ):
        raise ValueError(f"{name} phải là cặp ngày nửa mở có đầu nhỏ hơn cuối")
    return value[0], value[1]


def merge_intervals(intervals: list[tuple[date, date]]) -> list[tuple[date, date]]:
    """Gộp các khoảng chồng lấn hoặc tiếp giáp thành dãy ngày nửa mở."""
    if not isinstance(intervals, list):
        raise TypeError("intervals phải là list")
    ordered = sorted(
        _validated_interval(interval, f"intervals[{index}]")
        for index, interval in enumerate(intervals)
    )
    merged: list[tuple[date, date]] = []
    for start, end in ordered:
        if merged and start <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], end))
        else:
            merged.append((start, end))
    return merged


def uncovered_segments(
    target: tuple[date, date], intervals: list[tuple[date, date]]
) -> list[tuple[date, date]]:
    """Trả các khoảng trống trong target sau khi kẹp evidence vào target."""
    start, end = _validated_interval(target, "target")
    gaps = []
    cursor = start
    for interval_start, interval_end in merge_intervals(intervals):
        if interval_end <= start or interval_start >= end:
            continue
        interval_start = max(interval_start, start)
        interval_end = min(interval_end, end)
        if interval_start > cursor:
            gaps.append((cursor, interval_start))
        cursor = max(cursor, interval_end)
        if cursor >= end:
            break
    if cursor < end:
        gaps.append((cursor, end))
    return gaps
