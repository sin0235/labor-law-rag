"""Hiệu lực cấp văn bản theo khai báo của cơ quan (`effFrom`, `effTo`, `effStatus` của vbpl).

Quy ước giống lớp cũ: `valid_to` là ngày đầu tiên KHÔNG còn hiệu lực (cận phải loại trừ). Không có lớp
CANDIDATE hay UNRESOLVED: văn bản hết hiệu lực có ngày thì dùng ngày đó; còn hiệu lực hoặc hết hiệu lực
một phần thì mở tới hiện tại. Trạng thái hết hiệu lực mà thiếu ngày kết thúc (`end_known=False`, Toàn xác nhận
18/11/2026) coi là mở và giữ cờ để phân tích, không loại.
"""

from __future__ import annotations

ENDED = "HHL"
CLOSED_STATUSES = {ENDED, "TNHL", "KCPH"}


def _day(value: object) -> str | None:
    return value[:10] if isinstance(value, str) and len(value) >= 10 else None


def document_validity(record: dict) -> dict:
    """`record` là `payload["data"]` của gateway vbpl."""
    status = (record.get("effStatus") or {}).get("code")
    valid_from, valid_to = _day(record.get("effFrom")), _day(record.get("effTo"))
    return {
        "valid_from": valid_from,
        "valid_to": valid_to,
        "status": status,
        "end_known": valid_to is not None or status not in CLOSED_STATUSES,
    }


def in_force(validity: dict, as_of: str) -> bool:
    """True/False theo khoảng [valid_from, valid_to); thiếu `valid_to` thì mở."""
    start, end = validity["valid_from"], validity["valid_to"]
    if start is not None and as_of < start:
        return False
    if end is not None:
        return as_of < end
    return True
