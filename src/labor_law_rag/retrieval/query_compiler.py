"""Biên dịch câu hỏi thành QueryPlan bằng các quy tắc xác định."""

from __future__ import annotations

import hashlib
import json
import math
import re
import unicodedata
from calendar import monthrange
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import date, timedelta

from labor_law_rag.indexing.metadata import normalize_reference_key

_PROGRESS_EMITTER: ContextVar[Callable[[dict], None] | None] = ContextVar(
    "qa_progress_emitter", default=None
)


@contextmanager
def progress_scope(callback: Callable[[dict], None] | None) -> Iterator[None]:
    """Gắn callback phát tiến trình theo ngữ cảnh gọi; không làm đổi chữ ký hay đầu ra retrieval."""
    if callback is None:
        yield
        return
    token = _PROGRESS_EMITTER.set(callback)
    try:
        yield
    finally:
        _PROGRESS_EMITTER.reset(token)


def emit_progress(event: dict) -> None:
    """Phát sự kiện tiến trình nếu phiên hiện tại có đăng ký callback."""
    emitter = _PROGRESS_EMITTER.get()
    if emitter is None:
        return
    try:
        emitter(event)
    except (OSError, RuntimeError, TypeError, ValueError):
        return


_DATE = (
    r"(?:\d{4}-\d{2}-\d{2}|\d{1,2}[/-]\d{1,2}[/-]\d{4}|"
    r"\d{1,2}\s+tháng\s+\d{1,2}\s+năm\s+\d{4})"
)
_CASE_APPLICATION_RE = re.compile(
    r"\b(?:tôi|chúng tôi)\s+(?:có\s+)?(?:được|phải|cần|bị)\b"
    r"|\btrường hợp\s+(?:hồ\s+sơ\s+)?(?:của\s+)?(?:tôi|chúng tôi)\b",
    re.IGNORECASE,
)
_HSPACE = r"[^\S\r\n]+"
_DOCUMENT_RE = re.compile(
    r"(?<![\w/])\d{1,4}/\d{4}/[A-ZĐ0-9]+(?:-[A-ZĐ0-9]+)*(?![\w/])",
    re.IGNORECASE,
)
_POINT_FIRST_RE = re.compile(
    rf"\bđiểm{_HSPACE}(?P<point>[A-Za-zĐđ]){_HSPACE}khoản{_HSPACE}"
    rf"(?P<clause>\d+){_HSPACE}điều{_HSPACE}(?P<article>\d+[A-Za-zĐđ]?)\b",
    re.IGNORECASE,
)
_CLAUSE_FIRST_RE = re.compile(
    rf"\bkhoản{_HSPACE}(?P<clause>\d+){_HSPACE}điều{_HSPACE}"
    rf"(?P<article>\d+[A-Za-zĐđ]?)(?:{_HSPACE}điểm{_HSPACE}"
    rf"(?P<point>[A-Za-zĐđ]))?\b",
    re.IGNORECASE,
)
_ARTICLE_FIRST_RE = re.compile(
    rf"\bđiều{_HSPACE}(?P<article>\d+[A-Za-zĐđ]?)"
    rf"(?:{_HSPACE}khoản{_HSPACE}(?P<clause>\d+))?"
    rf"(?:{_HSPACE}điểm{_HSPACE}(?P<point>[A-Za-zĐđ]))?\b",
    re.IGNORECASE,
)
_ARTICLE_LIST_RE = re.compile(
    rf"\b(?:các{_HSPACE})?điều{_HSPACE}(?P<articles>\d+[A-Za-zĐđ]?"
    rf"(?:[^\S\r\n]*,[^\S\r\n]*\d+[A-Za-zĐđ]?|{_HSPACE}(?:và|hoặc)"
    rf"{_HSPACE}\d+[A-Za-zĐđ]?)+)",
    re.IGNORECASE,
)
_RANGE_RE = re.compile(
    rf"\btừ\s+ngày\s+(?P<start>{_DATE})\s+đến\s+ngày\s+(?P<end>{_DATE})\b",
    re.IGNORECASE,
)
_AS_OF_RE = re.compile(
    rf"\b(?:tại\s+ngày|tính\s+đến\s+ngày|pháp\s+luật\s+(?:áp\s+dụng\s+)?"
    rf"(?:tại\s+)?ngày)\s+(?P<date>{_DATE})\b",
    re.IGNORECASE,
)
_HISTORY_RE = re.compile(
    r"\b(?:lịch sử\s+(?:thay đổi|sửa đổi|thay thế|ban hành)|"
    r"(?:lịch sử|diễn biến|quá trình)\s+(?:của\s+)?"
    r"(?:điều\s+\d+[a-zđ]?|quy định|văn bản|luật|nghị định|thông tư)|"
    r"(?:thay đổi|sửa đổi|thay thế|ban hành)\s+"
    r"(?:điều\s+\d+[a-zđ]?|quy định|văn bản|luật|nghị định|thông tư))\b",
    re.IGNORECASE,
)
_INTERDOCUMENT_RE = re.compile(
    r"\b(?:hướng dẫn|quy định\s+chi\s+tiết|liên\s+văn\s+bản)\b",
    re.IGNORECASE,
)
_EVENT_ACTIONS = (
    (
        "CONTRACT_SIGNED",
        r"ký\s+(?:hợp\s+đồng(?:\s+lao\s+động|\s+HĐLĐ)?|HĐLĐ)",
    ),
    (
        "EMPLOYER_TERMINATION_NOTICE",
        (
            r"thông\s+báo\s+(?:cho\s+(?:tôi|người\s+lao\s+động)\s+)?"
            r"(?:thôi\s+việc|nghỉ\s+việc|chấm\s+dứt\s+hợp\s+đồng)"
        ),
    ),
    (
        "EMPLOYMENT_TERMINATED",
        r"(?:(?:chấm\s+dứt|kết\s+thúc)(?:\s+hợp\s+đồng(?:\s+lao\s+động|\s+HĐLĐ)?)?|thôi\s+việc|nghỉ\s+việc)",
    ),
    (
        "APPLICATION_SUBMITTED",
        (
            r"(?:nộp(?:\s+lại)?\s+(?:hồ\s+sơ|đơn(?!\s+xin\s+nghỉ))|gửi(?:\s+lại)?\s+(?:bộ\s+)?hồ\s+sơ)"
        ),
    ),
    ("ILLNESS_ONSET", r"(?:mắc|bị\s+(?:mắc|bệnh))\s*(?:COVID\s*-?\s*19|F0|bệnh)?"),
    ("ISOLATION_COMPLETED", r"(?:hoàn\s+thành|kết\s+thúc|hết)\s+(?:thời\s+gian\s+)?cách\s+ly"),
    ("CERTIFICATE_SIGNED", r"(?:ngày\s+ký|ký\s+(?:giấy\s+)?chứng\s+nhận)(?:\s+là)?"),
    (
        "CERTIFICATE_ISSUED",
        r"(?:cấp(?:\s+lại)?\s+(?:giấy\s+)?chứng\s+nhận|ngày\s+cấp(?:\s+giấy)?)(?:\s+là)?",
    ),
    ("APPLICATION_RECEIVED", r"(?:nhận\s+đủ|tiếp\s+nhận)\s+hồ\s+sơ"),
    ("APPLICATION_RETURNED", r"(?:trả\s+(?:lại|về)\s+hồ\s+sơ|hồ\s+sơ\s+bị\s+trả\s+về)"),
    (
        "EMPLOYMENT_RESUMED",
        r"(?:trở\s+lại\s+làm\s+việc|quay\s+lại\s+làm\s+việc|(?:bắt\s+đầu\s+)?đi\s+làm\s+lại|vào\s+làm\s+chính\s+thức)",
    ),
    (
        "INSURANCE_CONTRIBUTION",
        r"(?:đóng|nộp)\s+(?:BHXH|BHTN|BHYT|bảo\s+hiểm(?:\s+xã\s+hội|\s+thất\s+nghiệp|\s+y\s+tế)?)",
    ),
    ("CHILDBIRTH", r"sinh\s+con"),
    ("MATERNITY_LEAVE", r"nghỉ\s+thai\s+sản"),
    ("EMPLOYMENT_STARTED", r"(?:vào\s+làm|bắt\s+đầu\s+làm\s+việc)"),
    ("EMPLOYER_REGISTERED", r"thành\s+lập\s+(?:doanh\s+nghiệp|công\s+ty)"),
    ("EMPLOYMENT_REPORTED", r"báo\s+tăng(?:\s+lại)?(?:\s+lao\s+động)?"),
    ("RETIREMENT", r"(?:nghỉ\s+hưu|hết\s+tuổi\s+lao\s+động)"),
    ("SICK_LEAVE", r"nghỉ\s+ốm"),
    ("TERMINATION_NOTICE", r"nộp\s+đơn\s+xin\s+nghỉ\s+việc"),
)
_EVENT_PATTERNS = tuple(
    (
        fact_type,
        re.compile(
            rf"\b{action}\s+(?:(?:vào|tại)\s+)?ngày\s+(?P<date>{_DATE})\b",
            re.IGNORECASE,
        ),
    )
    for fact_type, action in _EVENT_ACTIONS
) + tuple(
    (
        fact_type,
        re.compile(
            rf"\bngày\s+(?P<date>{_DATE})\s*,?\s*"
            rf"(?:(?:tôi|chúng\s+tôi|công\s+ty(?:\s+tôi)?|người\s+lao\s+động(?:\s+nêu\s+trên)?)\s+)?"
            rf"(?:(?:đã|vừa|mới)\s+)?{action}\b",
            re.IGNORECASE,
        ),
    )
    for fact_type, action in _EVENT_ACTIONS
)
_EVENT_ACTION_RE = re.compile(
    "|".join(rf"(?P<E{index}>\b{action}\b)" for index, (_, action) in enumerate(_EVENT_ACTIONS)),
    re.IGNORECASE,
)
_DATE_MENTION_RE = re.compile(
    rf"(?<![\w/])(?:{_DATE}\s*[-–]\s*{_DATE}|"
    r"(?:tháng\s+)?\d{1,2}/\d{4}\s*[-–]\s*\d{1,2}/\d{4}|"
    r"tháng\s+\d{1,2}\s*[-–]\s*\d{1,2}/\d{4}|"
    r"từ\s+tháng\s+\d{1,2}\s+đến\s+(?:hết\s+)?tháng\s+\d{1,2}/\d{4}|"
    rf"\d{{1,2}}\s*[-–]\s*\d{{1,2}}/\d{{1,2}}/\d{{4}}|{_DATE}|"
    r"(?:tháng\s+)?\d{1,2}/\d{4}|tháng\s+\d{1,2}\s+năm\s+\d{4}|"
    r"năm\s+\d{4}|(?:ngày\s+)?\d{1,2}/\d{1,2})(?![\w/])",
    re.IGNORECASE,
)
_PROCEDURE_AS_OF_RE = re.compile(
    r"\b(?:thủ\s+tục|điều\s+kiện|mức\s+hưởng|quyền\s+lợi)\b", re.IGNORECASE
)
_CONDITIONAL_EVENT_RE = re.compile(r"\b(?:nếu|giả\s+sử|trường\s+hợp)\b", re.IGNORECASE)
_NEGATED_EVENT_RE = re.compile(r"\b(?:chưa|không|chưa\s+từng|không\s+còn)\b", re.IGNORECASE)
_EVENT_ACTOR_PREFIX_RE = re.compile(
    r"\b(?:tôi|người\s+lao\s+động|người\s+sử\s+dụng\s+lao\s+động)\s+"
    r"(?:(?:đã|vừa|mới|đang)\s+)?$",
    re.IGNORECASE,
)
_CLAUSE_BREAK_RE = re.compile(r"[;!?\n]+|\.+(?=\s|$)")
_ISSUE_CONNECTOR_RE = re.compile(r"\s+(?:và|hoặc)\s+|,\s*", re.IGNORECASE)
_QUESTION_FORM_RE = re.compile(
    r"\b(?:là\s+gì|như\s+thế\s+nào|thế\s+nào|ra\s+sao|bao\s+nhiêu|bao\s+lâu|"
    r"có\s+được|có\s+phải|được\s+không|(?:đúng|sai|hợp\s+lệ)\s+không|"
    r"(?:cần|nên)\s+làm\s+gì|nào|ai|gì)\b",
    re.IGNORECASE,
)
_LEGAL_ASK_RE = re.compile(
    r"\b(?:quy\s+định|pháp\s+luật|điều|khoản|văn\s+bản|hợp\s+đồng|HĐLĐ|"
    r"lao\s+động|nghỉ\s+việc|thôi\s+việc|sa\s+thải|thời\s+hạn\s+báo\s+trước|"
    r"bảo\s+hiểm|thất\s+nghiệp|(?:tiền|mức|trả)\s+lương|"
    r"BHTN|BHXH|trợ\s+cấp|chế\s+độ|nghĩa\s+vụ|quyền\s+lợi|thủ\s+tục|"
    r"hồ\s+sơ|điều\s+kiện|ngoại\s+lệ|chuyển\s+tiếp|hướng\s+dẫn|hiệu\s+lực)\b",
    re.IGNORECASE,
)
_EXPLICIT_REQUEST_RE = re.compile(
    r"\b(?:tóm\s+tắt|giải\s+thích|so\s+sánh|đối\s+chiếu|cho\s+biết|liệt\s+kê|"
    r"(?:đề\s+nghị|yêu\s+cầu).{0,100}(?:hướng\s+dẫn|xem\s+xét|giải\s+quyết|kiểm\s+tra|xử\s+lý|hỗ\s+trợ)|"
    r"áp\s+dụng.{0,80}\bđể\s+xác\s+định)\b",
    re.IGNORECASE,
)
_ASSERTION_CONTEXT_RE = re.compile(
    r"\b(?:tôi\s+đã|đã\s+(?:đáp\s+ứng|nộp|ký|chấm\s+dứt)|"
    r"người\s+lao\s+động\s+đã\s+(?:đáp\s+ứng|nộp|ký|chấm\s+dứt))\b",
    re.IGNORECASE,
)
_ISSUE_TOPIC_PATTERNS = {
    "DEFINITION_SCOPE": re.compile(
        r"\b(?:định\s+nghĩa|khái\s+niệm|phạm\s+vi)\b|"
        r"\b(?:được\s+hiểu|thế\s+nào)\s+là\b",
        re.IGNORECASE,
    ),
    "CONDITION_EXCEPTION": re.compile(
        r"\b(?:điều\s+kiện|ngoại\s+lệ|trừ\s+trường\s+hợp|trường\s+hợp\s+nào\s+được\s+miễn)\b",
        re.IGNORECASE,
    ),
    "TRANSITION": re.compile(r"\b(?:chuyển\s+tiếp|điều\s+khoản\s+chuyển\s+tiếp)\b", re.IGNORECASE),
    "DETAIL_GUIDANCE": re.compile(
        r"\b(?:hướng\s+dẫn|quy\s+định\s+chi\s+tiết|hướng\s+dẫn\s+thực\s+hiện)\b",
        re.IGNORECASE,
    ),
    "PROCEDURE_BENEFIT": re.compile(
        r"\b(?:thủ\s+tục|hồ\s+sơ\s+(?:cần|gồm|nộp|bao\s+gồm)|được\s+hưởng|"
        r"hưởng|trợ\s+cấp|chế\s+độ\s+hưởng|mức\s+hưởng|thời\s+hạn\s+hưởng|"
        r"quyền\s+lợi)\b",
        re.IGNORECASE,
    ),
}
_EVENT_TIME_SELECTORS = (
    (
        "CONTRACT_SIGNED",
        re.compile(
            r"\b(?:pháp\s+luật\s+áp\s+dụng|áp\s+dụng(?:\s+pháp\s+luật)?)\s+"
            r"(?:tại|ở|vào)\s+thời\s+điểm\s+"
            r"ký\s+(?:hợp\s+đồng(?:\s+lao\s+động|\s+HĐLĐ)?|HĐLĐ)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "EMPLOYMENT_TERMINATED",
        re.compile(
            r"\b(?:pháp\s+luật\s+áp\s+dụng|áp\s+dụng(?:\s+pháp\s+luật)?)\s+"
            r"(?:tại|ở|vào)\s+thời\s+điểm\s+"
            r"chấm\s+dứt(?:\s+hợp\s+đồng(?:\s+lao\s+động|\s+HĐLĐ)?)?\b",
            re.IGNORECASE,
        ),
    ),
    (
        "APPLICATION_SUBMITTED",
        re.compile(
            r"\b(?:pháp\s+luật\s+áp\s+dụng|áp\s+dụng(?:\s+pháp\s+luật)?)\s+"
            r"(?:tại|ở|vào)\s+thời\s+điểm\s+"
            r"nộp(?:\s+(?:hồ\s+sơ|đơn))?\b",
            re.IGNORECASE,
        ),
    ),
)


class QueryCompilationError(ValueError):
    """Lỗi dữ liệu đầu vào khi tạo QueryPlan."""


def _span(text: str, start: int, end: int) -> dict[str, int | str]:
    return {"start": start, "end": end, "text": text[start:end]}


def _strict_iso_date(value: object, field: str) -> str:
    if not isinstance(value, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        raise QueryCompilationError(f"{field} phải là ngày ISO YYYY-MM-DD")
    try:
        parsed = date.fromisoformat(value)
    except ValueError as error:
        raise QueryCompilationError(f"{field} không phải ngày hợp lệ") from error
    if parsed.isoformat() != value:
        raise QueryCompilationError(f"{field} phải là ngày ISO YYYY-MM-DD")
    return value


def _question_date(value: str) -> str | None:
    try:
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
            return date.fromisoformat(value).isoformat()
        words = re.fullmatch(r"(\d{1,2})\s+tháng\s+(\d{1,2})\s+năm\s+(\d{4})", value, re.IGNORECASE)
        day, month, year = words.groups() if words else re.split(r"[/-]", value)
        return date(int(year), int(month), int(day)).isoformat()
    except ValueError:
        return None


def _validate_interval(value: object, field: str) -> dict[str, str] | None:
    if value is None:
        return None
    if not isinstance(value, dict) or set(value) != {"start", "end"}:
        raise QueryCompilationError(f"{field} phải có đúng hai trường start và end")
    start = _strict_iso_date(value["start"], f"{field}.start")
    end = _strict_iso_date(value["end"], f"{field}.end")
    if start > end:
        raise QueryCompilationError(f"{field} có start sau end")
    return {"start": start, "end": end}


def _validate_case_facts(values: object) -> list[dict]:
    if values is None:
        return []
    if not isinstance(values, list):
        raise QueryCompilationError("case_facts phải là list")
    facts: list[dict] = []
    seen: set[str] = set()
    for fact in values:
        if not isinstance(fact, dict):
            raise QueryCompilationError("mỗi case_fact phải là object")
        fact_id = fact.get("case_fact_id")
        if not isinstance(fact_id, str) or not fact_id.strip() or fact_id in seen:
            raise QueryCompilationError("case_fact_id phải là chuỗi không rỗng và duy nhất")
        seen.add(fact_id)
        if "type" in fact and (not isinstance(fact["type"], str) or not fact["type"].strip()):
            raise QueryCompilationError("case_fact.type phải là chuỗi không rỗng")
        value = fact.get("value")
        if (
            not isinstance(value, (str, int, float, bool))
            or isinstance(value, str)
            and not value.strip()
            or isinstance(value, float)
            and not math.isfinite(value)
        ):
            raise QueryCompilationError("case_fact.value phải là primitive hữu hạn, không rỗng")
        if fact.get("type", "").casefold() in {"date", "legal_date", "event_date"}:
            _strict_iso_date(value, "case_fact.value")
        copied = {key: item for key, item in fact.items() if key not in {"source", "source_span"}}
        copied["source"] = "request"
        facts.append(copied)
    return facts


def _clause_bounds(text: str) -> list[tuple[int, int]]:
    bounds: list[tuple[int, int]] = []
    start = 0
    for match in _CLAUSE_BREAK_RE.finditer(text):
        bounds.append((start, match.start()))
        start = match.end()
    bounds.append((start, len(text)))
    return bounds


def _sentence_parts(question: str) -> list[tuple[int, int, str]]:
    parts: list[tuple[int, int, str]] = []
    start = 0
    for match in _CLAUSE_BREAK_RE.finditer(question):
        parts.append((start, match.start(), match.group()))
        start = match.end()
    parts.append((start, len(question), ""))
    return parts


def _trim_bounds(question: str, start: int, end: int) -> tuple[int, int]:
    while start < end and question[start].isspace():
        start += 1
    while end > start and question[end - 1].isspace():
        end -= 1
    return start, end


def _issue_roles(text: str) -> list[str]:
    content = text
    if _ASSERTION_CONTEXT_RE.search(text):
        boundary = max(text.rfind(","), text.rfind(";"))
        if boundary >= 0:
            content = text[boundary + 1 :]
    return [role for role, pattern in _ISSUE_TOPIC_PATTERNS.items() if pattern.search(content)]


def _is_legal_ask(text: str, ends_with_question: bool) -> bool:
    has_role = bool(_issue_roles(text))
    has_history_or_relation = bool(_HISTORY_RE.search(text) or _INTERDOCUMENT_RE.search(text))
    has_reference = bool(_DOCUMENT_RE.search(text) or _ARTICLE_FIRST_RE.search(text))
    question_content = re.sub(r"không\s+ghi[^.!?]*nào", "", text, flags=re.IGNORECASE)
    has_question_form = bool(_QUESTION_FORM_RE.search(question_content))
    if has_question_form and (
        has_role or has_history_or_relation or has_reference or _LEGAL_ASK_RE.search(text)
    ):
        return True
    if _EXPLICIT_REQUEST_RE.search(text) and _LEGAL_ASK_RE.search(text):
        return True
    return ends_with_question and bool(
        has_role or has_history_or_relation or has_reference or _LEGAL_ASK_RE.search(text)
    )


def _is_legal_topic(text: str) -> bool:
    """Nhận tiêu đề tra cứu, không chuyển lời kể cá nhân thành câu hỏi."""
    text = unicodedata.normalize("NFC", text)
    return bool(
        _LEGAL_ASK_RE.search(text)
        and not re.search(r":\s*(?:tôi|chúng\s+tôi|người\s+lao\s+động)\b", text, re.IGNORECASE)
        and re.match(
            r"(?:điều\s+kiện|tiền\s+lương|quyền\b|thủ\s+tục|hồ\s+sơ|"
            r"phụ\s+lục|mức\s+hưởng|thời\s+hạn|bảo\s+hiểm|trợ\s+cấp)\b",
            text,
            re.IGNORECASE,
        )
    )


def _can_split_asks(left: str, right: str, right_ends_with_question: bool) -> bool:
    if re.search(r"\d\s*$", left) and re.match(r"\s*\d", right):
        return False
    if re.search(r"\b(?:BHXH|BHYT|BHTN)\s*$", left, re.IGNORECASE) and re.match(
        r"\s*(?:BHXH|BHYT|BHTN)\b", right, re.IGNORECASE
    ):
        return False
    if re.fullmatch(r"\d{4}(?:\s+không)?", right, re.IGNORECASE):
        return False
    if _ASSERTION_CONTEXT_RE.search(left) or _ASSERTION_CONTEXT_RE.search(right):
        return False
    benefit_topics = (r"\bchế\s+độ\s+thai\s+sản\b", r"\btrợ\s+cấp\s+thất\s+nghiệp\b")
    left_benefits = {
        pattern for pattern in benefit_topics if re.search(pattern, left, re.IGNORECASE)
    }
    right_benefits = {
        pattern for pattern in benefit_topics if re.search(pattern, right, re.IGNORECASE)
    }
    if left_benefits and right_benefits and left_benefits.isdisjoint(right_benefits):
        return right_ends_with_question or bool(_QUESTION_FORM_RE.search(left))
    condition_procedure = re.compile(r"\b(?:thủ\s+tục|hồ\s+sơ)\b", re.IGNORECASE)
    if _ISSUE_TOPIC_PATTERNS["CONDITION_EXCEPTION"].search(left) and condition_procedure.search(
        right
    ):
        return True
    if condition_procedure.search(left) and _ISSUE_TOPIC_PATTERNS["CONDITION_EXCEPTION"].search(
        right
    ):
        return True
    left_asks = bool(_QUESTION_FORM_RE.search(left))
    right_asks = bool(_QUESTION_FORM_RE.search(right)) or right_ends_with_question
    return left_asks and right_asks


def _has_uncertain_issue_split(question: str, start: int, end: int, is_question: bool) -> bool:
    protected = [match.span() for match in _ARTICLE_LIST_RE.finditer(question, start, end)]
    for connector in _ISSUE_CONNECTOR_RE.finditer(question, start, end):
        if any(connector.start() < stop and begin < connector.end() for begin, stop in protected):
            continue
        left_start, left_end = _trim_bounds(question, start, connector.start())
        right_start, right_end = _trim_bounds(question, connector.end(), end)
        left_roles = set(_issue_roles(question[left_start:left_end]))
        right_roles = set(_issue_roles(question[right_start:right_end]))
        if left_roles and right_roles and left_roles.isdisjoint(right_roles) and is_question:
            return True
    return False


def _is_bare_provision_lookup(question: str) -> bool:
    documents = list(_DOCUMENT_RE.finditer(question))
    provisions = list(_ARTICLE_FIRST_RE.finditer(question))
    if not documents or not provisions:
        return False
    remainder = question
    for match in sorted([*documents, *provisions], key=lambda item: item.start(), reverse=True):
        remainder = remainder[: match.start()] + " " + remainder[match.end() :]
    remainder = re.sub(
        r"\b(?:theo|của|trong|điều|khoản|điểm)\b", "", remainder, flags=re.IGNORECASE
    )
    remainder = re.sub(r"[\s\d.,;:/?()\-]+", "", remainder)
    return not remainder


def _issue_segments(question: str) -> tuple[list[dict], list[tuple[int, int]]]:
    segments: list[dict] = []
    context_parts: list[tuple[int, int]] = []
    for group_id, (part_start, part_end, delimiter) in enumerate(_sentence_parts(question)):
        start, end = _trim_bounds(question, part_start, part_end)
        if start == end:
            continue
        text = question[start:end]
        is_question = "?" in delimiter
        inherited_legal_context = any(
            _LEGAL_ASK_RE.search(question[begin:stop]) for begin, stop in context_parts
        )
        chunks: list[tuple[int, int]] = []
        cursor = start
        protected = [match.span() for match in _ARTICLE_LIST_RE.finditer(question, start, end)]
        for connector in _ISSUE_CONNECTOR_RE.finditer(question, start, end):
            if any(
                connector.start() < stop and begin < connector.end() for begin, stop in protected
            ):
                continue
            left_start, left_end = _trim_bounds(question, cursor, connector.start())
            right_start, right_end = _trim_bounds(question, connector.end(), end)
            if (
                left_start < left_end
                and right_start < right_end
                and (_is_legal_ask(text, is_question) or inherited_legal_context)
                and _can_split_asks(
                    question[left_start:left_end],
                    question[right_start:right_end],
                    is_question,
                )
            ):
                chunks.append((left_start, left_end))
                cursor = connector.end()
        if chunks:
            final_start, final_end = _trim_bounds(question, cursor, end)
            if final_start < final_end:
                chunks.append((final_start, final_end))
            if len(chunks) > 1:
                for chunk_start, chunk_end in chunks:
                    segments.append(
                        {
                            "start": chunk_start,
                            "end": chunk_end,
                            "group_id": group_id,
                            "group_start": start,
                            "group_end": end,
                            "group_issue_count": len(chunks),
                            "ends_with_question": is_question and chunk_end == end,
                        }
                    )
                continue
        # Câu hỏi cuối có thể dùng chủ đề đã kể ở các câu trước, không cần lặp tên luật.
        if (
            _is_legal_ask(text, is_question)
            or (
                inherited_legal_context
                and (is_question or (not segments and _EXPLICIT_REQUEST_RE.search(text)))
            )
            or _is_legal_topic(text)
        ):
            segments.append(
                {
                    "start": start,
                    "end": end,
                    "group_id": group_id,
                    "group_start": start,
                    "group_end": end,
                    "group_issue_count": 1,
                    "ends_with_question": is_question,
                    "decomposition_unresolved": _has_uncertain_issue_split(
                        question, start, end, is_question
                    ),
                }
            )
        else:
            context_parts.append((start, end))
    if not segments and (
        _is_bare_provision_lookup(question)
        or (
            _LEGAL_ASK_RE.search(question)
            and not re.match(
                r"(?:tôi|chúng\s+tôi|người\s+lao\s+động|công\s+ty\s+tôi)\b", question, re.IGNORECASE
            )
        )
        or re.search(r"\bthử\s+việc\b", question, re.IGNORECASE)
    ):
        # Tiêu đề/chủ đề pháp lý vẫn là một yêu cầu tra cứu ứng viên hợp lệ.
        start, end = _trim_bounds(question, 0, len(question))
        segments.append(
            {
                "start": start,
                "end": end,
                "group_id": 0,
                "group_start": start,
                "group_end": end,
                "group_issue_count": 1,
                "ends_with_question": question.rstrip().endswith("?"),
                "decomposition_unresolved": False,
            }
        )
        context_parts = []
    return segments, context_parts


def _canonical_document_aliases(aliases: dict[str, list[str]]) -> dict[str, list[str]]:
    """Tên catalog và tên đã rút gọn phải có cùng nghĩa ở cả B0 lẫn C1."""
    if not isinstance(aliases, dict):
        raise QueryCompilationError("document_aliases phải là mapping số hiệu tới danh sách tên")
    canonical = {}
    for number, titles in aliases.items():
        if not isinstance(number, str) or not number.strip() or not isinstance(titles, list):
            raise QueryCompilationError("document_aliases có mục sai schema")
        names = set()
        for title in titles:
            if not isinstance(title, str) or not title.strip():
                raise QueryCompilationError("document alias phải là chuỗi không rỗng")
            names.add(normalize_reference_key(title))
            name = re.sub(
                rf"(?:\s+số)?\s*{re.escape(number)}\s*$", "", title, flags=re.IGNORECASE
            ).strip()
            if name:
                names.add(normalize_reference_key(name))
                year = re.search(r"/((?:19|20)\d{2})/", number)
                if year and not re.search(rf"\b{year.group(1)}\s*$", name):
                    names.add(normalize_reference_key(f"{name} {year.group(1)}"))
        canonical[number] = sorted(names)
    return canonical


def _matching_aliases(
    question: str,
    aliases: dict[str, list[str]] | None,
    alias_resolution: dict[tuple[str, ...], str] | None = None,
) -> tuple[list[dict], list[dict]]:
    if aliases is None:
        return [], []
    tokens = list(re.finditer(r"\S+", question))
    hits: dict[tuple[int, int], set[str]] = {}
    for number, titles in _canonical_document_aliases(aliases).items():
        for title in titles:
            normalized = normalize_reference_key(title)
            token_count = len(normalized.split())
            for index in range(len(tokens) - token_count + 1):
                first = tokens[index]
                last = tokens[index + token_count - 1]
                starts = [first.start()]
                while starts[-1] < first.end() and question[starts[-1]] in "([{\"'“‘«":
                    starts.append(starts[-1] + 1)
                ends = [last.end()]
                while ends[-1] > last.start() and question[ends[-1] - 1] in ")]},.;:!?\"'”’»":
                    ends.append(ends[-1] - 1)
                for start in starts:
                    for end in ends:
                        if (
                            start < end
                            and normalize_reference_key(question[start:end]) == normalized
                        ):
                            hits.setdefault((start, end), set()).add(number)

    refs: list[dict] = []
    unresolved: list[dict] = []
    for (start, end), numbers in sorted(hits.items()):
        if any(
            outer_start <= start and end <= outer_end and (outer_start, outer_end) != (start, end)
            for outer_start, outer_end in hits
        ):
            continue
        suffix = re.match(r"\s+(?:số\s+)?", question[end:], re.IGNORECASE)
        explicit = _DOCUMENT_RE.match(question, end + suffix.end()) if suffix else None
        if explicit is not None:
            matched = {
                number
                for number in numbers
                if normalize_reference_key(number) == normalize_reference_key(explicit.group())
            }
            if matched:
                numbers = matched
                end = explicit.end()
        span = _span(question, start, end)
        chosen = (alias_resolution or {}).get(tuple(sorted(numbers)))
        if len(numbers) == 1:
            refs.append({"number": next(iter(numbers)), "source_span": span})
        elif chosen in numbers:
            refs.append({"number": chosen, "source_span": span})
        else:
            unresolved.append(
                {
                    "field": "document_number",
                    "reason": "AMBIGUOUS_DOCUMENT_ALIAS",
                    "candidates": sorted(numbers),
                    "source_span": span,
                }
            )
    return refs, unresolved


def document_aliases_sha256(aliases: dict[str, list[str]]) -> str:
    """Bind cấu hình alias chung, độc lập với coverage của từng retriever."""
    canonical = _canonical_document_aliases(aliases)
    encoded = json.dumps(
        canonical, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _document_refs(
    question: str,
    aliases: dict[str, list[str]] | None,
    alias_resolution: dict[tuple[str, ...], str] | None = None,
) -> tuple[list[dict], list[dict]]:
    refs = [
        {"number": match.group(), "source_span": _span(question, match.start(), match.end())}
        for match in _DOCUMENT_RE.finditer(question)
    ]
    alias_refs, unresolved = _matching_aliases(question, aliases, alias_resolution)
    seen = {(ref["number"], ref["source_span"]["start"]) for ref in refs}
    refs.extend(
        ref for ref in alias_refs if (ref["number"], ref["source_span"]["start"]) not in seen
    )
    return sorted(refs, key=lambda ref: ref["source_span"]["start"]), unresolved


def _document_binds_provision(
    question: str,
    document: dict,
    provision: tuple[int, int, list[str], int, int],
    clause_start: int,
) -> bool:
    _, _, _, bind_start, bind_end = provision
    span = document["source_span"]
    if bind_end <= span["start"]:
        before = question[bind_end : span["start"]]
        if re.search(r"\b(?:điều|khoản|điểm)\b", before, re.IGNORECASE):
            return False
        if re.fullmatch(
            r"\s*(?:(?:bộ\s+)?luật|nghị\s+định|thông\s+tư|nghị\s+quyết|quyết\s+định)?"
            r"\s*(?:số\s*)?",
            before,
            re.IGNORECASE,
        ):
            return True
        return (
            re.search(
                r"\b(?:của|trong|theo)(?:\s+[\wÀ-ỹĐđ-]+){0,6}\s*$",
                before,
                re.IGNORECASE,
            )
            is not None
        )
    if span["end"] <= bind_start:
        lead = question[clause_start : span["start"]]
        gap = question[span["end"] : bind_start]
        follows_theo = re.search(r"\btheo(?:\s+[\wÀ-ỹĐđ-]+){0,6}\s*$", lead, re.IGNORECASE)
        return follows_theo is not None and re.fullmatch(r"[\s,;:–—-]*", gap) is not None
    return False


def _provision_refs(
    question: str,
    document_refs: list[dict],
    alias_unresolved: list[dict],
) -> tuple[list[dict], list[dict]]:
    candidates: list[tuple[int, int, list[str], int, int]] = []
    occupied: list[tuple[int, int]] = []
    for match in _ARTICLE_LIST_RE.finditer(question):
        occupied.append((match.start(), match.end()))
        for article in re.finditer(r"\d+[A-Za-zĐđ]?", match.group("articles")):
            start = match.start("articles") + article.start()
            end = match.start("articles") + article.end()
            candidates.append(
                (start, end, [f"ARTICLE:{article.group()}"], match.start(), match.end())
            )

    for pattern in (_POINT_FIRST_RE, _CLAUSE_FIRST_RE, _ARTICLE_FIRST_RE):
        for match in pattern.finditer(question):
            if any(match.start() < end and start < match.end() for start, end in occupied):
                continue
            if any(match.start() < end and start < match.end() for start, end, *_ in candidates):
                continue
            path = [f"ARTICLE:{match.group('article')}"]
            if match.groupdict().get("clause"):
                path.append(f"CLAUSE:{match.group('clause')}")
            if match.groupdict().get("point"):
                path.append(f"POINT:{match.group('point').casefold()}")
            candidates.append((match.start(), match.end(), path, match.start(), match.end()))
    candidates.sort(key=lambda item: item[0])

    clauses = _clause_bounds(question)
    refs: list[dict] = []
    unresolved: list[dict] = []
    scoped: list[tuple[int, int, list[dict]]] = []
    for candidate_index, candidate in enumerate(candidates):
        start, end, path = candidate[:3]
        bounds = next(
            ((left, right) for left, right in clauses if left <= start < right and end <= right),
            None,
        )
        if bounds is None:
            ref = {
                "document_number": None,
                "path": path,
                "source_span": _span(question, start, end),
            }
            refs.append(ref)
            unresolved.append(
                {
                    "field": "explicit_provision_ref",
                    "reason": "REFERENCE_CROSSES_CLAUSE_BOUNDARY",
                    "source_span": ref["source_span"],
                }
            )
            continue
        local_start, local_end = bounds
        local_documents = [
            item
            for item in document_refs
            if local_start <= item["source_span"]["start"] < local_end
        ]
        local_aliases = [
            item
            for item in alias_unresolved
            if local_start <= item["source_span"]["start"] < local_end
        ]
        # Danh sách Điều liên tiếp dùng chung qualifier văn bản ở hai đầu nhóm.
        group_start, group_end = candidate[3:5]
        for other in reversed(candidates[:candidate_index]):
            if other[4] <= group_start and re.fullmatch(
                r"\s*,?\s*(?:(?:và|hoặc)\s+)?",
                question[other[4] : group_start],
                re.IGNORECASE,
            ):
                group_start = other[3]
            elif other[4] < group_start:
                break
        for other in candidates[candidate_index + 1 :]:
            if group_end <= other[3] and re.fullmatch(
                r"\s*,?\s*(?:(?:và|hoặc)\s+)?",
                question[group_end : other[3]],
                re.IGNORECASE,
            ):
                group_end = other[4]
            elif group_end < other[3]:
                break
        group = (*candidate[:3], group_start, group_end)
        bound_documents = [
            item
            for item in local_documents
            if _document_binds_provision(question, item, group, local_start)
        ]
        bound_aliases = [
            item
            for item in local_aliases
            if _document_binds_provision(question, item, group, local_start)
        ]
        bound_numbers = {item["number"] for item in bound_documents}
        document_number = None
        if len(bound_numbers) == 1 and not bound_aliases:
            document_number = next(iter(bound_numbers))
        elif (
            not bound_numbers
            and not local_aliases
            and len({item["number"] for item in local_documents}) == 1
        ):
            document_number = local_documents[0]["number"]
        ref = {
            "document_number": document_number,
            "path": path,
            "source_span": _span(question, start, end),
        }
        refs.append(ref)
        scoped.append((local_start, local_end, local_documents))
        if (
            (document_number is None and local_aliases)
            or len(bound_numbers) > 1
            or (document_number is None and len({item["number"] for item in local_documents}) > 1)
        ):
            unresolved.append(
                {
                    "field": "document_number",
                    "reason": "AMBIGUOUS_PROVISION_SCOPE",
                    "candidates": sorted(
                        {item["number"] for item in local_documents}
                        | {number for item in local_aliases for number in item["candidates"]}
                    ),
                    "source_span": ref["source_span"],
                }
            )

    covered = [(ref["source_span"]["start"], ref["source_span"]["end"]) for ref in refs]
    for match in re.finditer(r"\bkhoản\s+\d+\b", question, re.IGNORECASE):
        if not any(start <= match.start() and match.end() <= end for start, end in covered):
            unresolved.append(
                {
                    "field": "explicit_provision_ref",
                    "reason": "MISSING_ARTICLE_REFERENCE",
                    "source_span": _span(question, match.start(), match.end()),
                }
            )

    for left, right, local_documents in scoped:
        local_refs = [ref for ref in refs if left <= ref["source_span"]["start"] < right]
        clause = question[left:right]
        assigned = {ref["document_number"] for ref in local_refs if ref["document_number"]}
        if (
            len(local_documents) > 1
            and len(local_refs) == 1
            and len(assigned) == 1
            and re.search(r"\b(?:so\s+sánh|đối\s+chiếu|so\s+với)\b", clause, re.IGNORECASE)
            and any(item["number"] not in assigned for item in local_documents)
        ):
            local_refs[0]["document_number"] = None
            unresolved.append(
                {
                    "field": "explicit_provision_ref",
                    "reason": "AMBIGUOUS_SHARED_PROVISION_REFERENCE",
                    "candidates": sorted({item["number"] for item in local_documents}),
                    "source_span": local_refs[0]["source_span"],
                }
            )
    return refs, unresolved


def _question_date_mentions(question: str) -> list[dict]:
    """Phân biệt mốc văn bản, kỳ lịch và sự kiện; biên kỳ không phải ngày xảy ra."""
    mentions = []
    documents = list(_DOCUMENT_RE.finditer(question))
    for match in _DATE_MENTION_RE.finditer(question):
        if any(match.start() < d.end() and d.start() < match.end() for d in documents):
            continue
        literal = match.group()
        parsed = _question_date(literal)
        precision, interval = "DAY", None
        numbers = [int(n) for n in re.findall(r"\d+", literal)]
        pair = re.fullmatch(rf"(?P<a>{_DATE})\s*[-–]\s*(?P<b>{_DATE})", literal, re.IGNORECASE)
        try:
            if pair:
                precision = "RANGE"
                a, b = _question_date(pair["a"]), _question_date(pair["b"])
                if a is not None and b is not None and a <= b:
                    interval = {"start": a, "end": b}
            elif re.fullmatch(
                r"(?:tháng\s+)?\d{1,2}/\d{4}\s*[-–]\s*\d{1,2}/\d{4}", literal, re.IGNORECASE
            ):
                precision = "MONTH_RANGE"
                m1, y1, m2, y2 = numbers
                interval = {
                    "start": date(y1, m1, 1).isoformat(),
                    "end": date(y2, m2, monthrange(y2, m2)[1]).isoformat(),
                }
            elif re.fullmatch(
                r"tháng\s+\d{1,2}\s*[-–]\s*\d{1,2}/\d{4}|từ\s+tháng\s+\d{1,2}\s+đến\s+(?:hết\s+)?tháng\s+\d{1,2}/\d{4}",
                literal,
                re.IGNORECASE,
            ):
                precision = "MONTH_RANGE"
                m1, m2, year = numbers
                interval = {
                    "start": date(year, m1, 1).isoformat(),
                    "end": date(year, m2, monthrange(year, m2)[1]).isoformat(),
                }
            elif re.fullmatch(r"\d{1,2}\s*[-–]\s*\d{1,2}/\d{1,2}/\d{4}", literal):
                precision = "RANGE"
                d1, d2, month, year = numbers
                interval = {
                    "start": date(year, month, d1).isoformat(),
                    "end": date(year, month, d2).isoformat(),
                }
            elif re.fullmatch(
                r"(?:tháng\s+)?\d{1,2}/\d{4}|tháng\s+\d{1,2}\s+năm\s+\d{4}", literal, re.IGNORECASE
            ):
                precision = "MONTH"
                month, year = numbers
                interval = {
                    "start": date(year, month, 1).isoformat(),
                    "end": date(year, month, monthrange(year, month)[1]).isoformat(),
                }
            elif re.fullmatch(r"năm\s+\d{4}", literal, re.IGNORECASE):
                precision = "YEAR"
                year = numbers[0]
                interval = {
                    "start": date(year, 1, 1).isoformat(),
                    "end": date(year, 12, 31).isoformat(),
                }
            elif parsed is None and re.fullmatch(
                r"(?:ngày\s+)?\d{1,2}/\d{1,2}", literal, re.IGNORECASE
            ):
                precision = "DAY_MONTH"
        except ValueError:
            interval = None
        if interval is not None and interval["start"] > interval["end"]:
            interval = None
        left = max((b for _, b, _ in _sentence_parts(question) if b < match.start()), default=0)
        prefix = question[max(left, match.start() - 140) : match.start()]
        qualifier = re.search(r"\b(đầu|giữa|cuối)\s*$", prefix, re.IGNORECASE)
        role = "PERIOD_SCOPE" if precision != "DAY" else "UNRESOLVED_DATE_ROLE"
        if re.search(r"\bsinh\s*$", prefix, re.IGNORECASE):
            role = "BIRTH_DATE"
        elif re.search(r"\b(?:có\s+)?hiệu\s+lực(?:\s+từ)?\s+(?:ngày\s+)?$", prefix, re.IGNORECASE):
            role = "DOCUMENT_EFFECTIVE_DATE"
        elif re.search(
            r"\b(?:luật|nghị\s+định|thông\s+tư|nghị\s+quyết|quyết\s+định)\b[^.;]{0,100}$",
            prefix,
            re.IGNORECASE,
        ) and not _EVENT_ACTION_RE.search(prefix):
            role = "DOCUMENT_REFERENCE" if precision == "YEAR" else "DOCUMENT_DATE"
        elif re.search(r"\b(?:trước|chậm\s+nhất|hạn)\s+(?:ngày\s+)?$", prefix, re.IGNORECASE):
            role = "DEADLINE"
        elif _AS_OF_RE.search(question[max(0, match.start() - 50) : match.end()]):
            role = "LEGAL_TIME_REQUEST"
        mentions.append(
            {
                "source": "question",
                "source_span": _span(question, *match.span()),
                "precision": precision,
                "value": parsed if precision == "DAY" else None,
                "role": role,
                "calendar_interval": interval,
                **(
                    {
                        "period_qualifier": qualifier[1].casefold(),
                        "qualifier_source_span": _span(
                            question, match.start() - len(prefix) + qualifier.start(), match.start()
                        ),
                    }
                    if qualifier and precision in {"YEAR", "MONTH"}
                    else {}
                ),
                "status": (
                    "INVALID_DATE"
                    if parsed is None and interval is None and precision != "DAY_MONTH"
                    else "CANDIDATE"
                ),
            }
        )
    years = {
        (m["value"] or (m["calendar_interval"] or {}).get("start", ""))[:4]
        for m in mentions
        if not m["role"].startswith("DOCUMENT_")
        and m["role"] != "BIRTH_DATE"
        and (m["value"] or m["calendar_interval"])
    }
    if len(years) == 1:
        year = int(next(iter(years)))
        proof = [
            m["source_span"]
            for m in mentions
            if m["precision"] != "DAY_MONTH"
            and not m["role"].startswith("DOCUMENT_")
            and m["role"] != "BIRTH_DATE"
        ]
        for mention in mentions:
            if mention["precision"] == "DAY_MONTH":
                day, month = map(int, re.findall(r"\d+", mention["source_span"]["text"]))
                try:
                    mention.update(
                        value=date(year, month, day).isoformat(),
                        precision="DAY",
                        status="CANDIDATE",
                        derivation={"rule": "UNIQUE_EXPLICIT_TIMELINE_YEAR", "source_spans": proof},
                    )
                except ValueError:
                    mention["status"] = "INVALID_DATE"
    return mentions


def _question_facts(question: str) -> tuple[list[dict], set[tuple[int, int]], list[dict]]:
    facts: list[dict] = []
    event_date_spans: set[tuple[int, int]] = set()
    unresolved: list[dict] = []
    parts = _sentence_parts(question)
    as_of_spans = {match.span("date") for match in _AS_OF_RE.finditer(question)}
    candidates = [
        (fact_type, match.start(), match.end(), match.span("date"))
        for fact_type, pattern in _EVENT_PATTERNS
        for match in pattern.finditer(question)
    ]
    suffix_dates = {span for _, _, end, span in candidates if end == span[1]}
    candidates = [
        item for item in candidates if not (item[2] > item[3][1] and item[3] in suffix_dates)
    ]
    covered = {item[3] for item in candidates}
    mentions = _question_date_mentions(question)
    by_span = {(m["source_span"]["start"], m["source_span"]["end"]): m for m in mentions}
    candidates = [
        item
        for item in candidates
        if item[3] in by_span
        and not by_span[item[3]]["role"].startswith("DOCUMENT_")
        and by_span[item[3]]["role"] != "DEADLINE"
        and not (
            item[2] > item[3][1]
            and re.match(rf"\s+(?:vào\s+)?ngày\s+{_DATE}", question[item[2] :], re.IGNORECASE)
        )
    ]
    covered = {item[3] for item in candidates}
    # Ghép trong cùng câu, không vượt qua một ngày hay hành động khác.
    for mention in mentions:
        ds = mention["source_span"]
        date_match = (ds["start"], ds["end"])
        if (
            date_match in covered
            or date_match in as_of_spans
            or mention["role"].startswith("DOCUMENT_")
            or mention["role"] in {"DEADLINE", "BIRTH_DATE"}
            or (mention["value"] is None and mention["calendar_interval"] is None)
        ):
            continue
        left, right = next((a, b) for a, b, _ in parts if a <= ds["start"] < b)
        actions = list(_EVENT_ACTION_RE.finditer(question, left, right))
        before = [m for m in actions if m.end() <= ds["start"]]
        after = [m for m in actions if ds["end"] <= m.start()]
        action = None
        if before:
            candidate = before[-1]
            gap = question[candidate.end() : ds["start"]]
            if (
                len(gap) <= 120
                and not re.search(r"[,;]|\bvà\b|\bnhưng\b", gap, re.IGNORECASE)
                and not any(
                    candidate.end() <= m["source_span"]["start"] < ds["start"] for m in mentions
                )
            ):
                action = candidate
        if action is None and after:
            candidate = after[0]
            gap = question[ds["end"] : candidate.start()]
            if (
                len(gap) <= 60
                and (
                    not re.search(r"[,;]", gap)
                    or re.fullmatch(
                        r"\s*,\s*(?:tôi|công\s+ty(?:\s+tôi)?|đơn\s+vị(?:\s+tôi)?)\s+(?:đã\s+)?",
                        gap,
                        re.IGNORECASE,
                    )
                )
                and not any(
                    ds["end"] <= m["source_span"]["start"] < candidate.start() for m in mentions
                )
            ):
                action = candidate
        if action is not None and action.lastgroup is not None:
            kind = _EVENT_ACTIONS[int(action.lastgroup[1:])][0]
            candidates.append(
                (kind, min(action.start(), ds["start"]), max(action.end(), ds["end"]), date_match)
            )
            covered.add(date_match)
    seen = set()
    for fact_type, event_start, event_end, date_match in candidates:
        key = (fact_type, date_match)
        if key in seen:
            continue
        seen.add(key)
        if (
            date_match in as_of_spans
            and question[event_start : date_match[0]].strip().casefold() == "ngày"
        ):
            continue
        clause_start = next(
            (start for start, end, _ in parts if start <= event_start < end),
            0,
        )
        preceding = question[clause_start:event_start]
        event_span = _span(question, event_start, event_end)
        date_span = _span(question, *date_match)
        assertion_prefix = question[clause_start:event_end]
        conditional = bool(
            re.search(
                r"\b(?:nếu|giả\s+sử|dự\s+kiến|dự\s+định|sẽ|muốn)\b", assertion_prefix, re.IGNORECASE
            )
        )
        action_pattern = next(pattern for kind, pattern in _EVENT_ACTIONS if kind == fact_type)
        action = re.search(action_pattern, question[event_start:event_end], re.IGNORECASE)
        action_start = event_start + action.start() if action else event_start
        negation_prefix = question[max(clause_start, action_start - 30) : action_start]
        if (
            re.search(
                r"\b(?:chưa|không)(?:\s+(?:được|phải|còn|từng))?\s*$",
                negation_prefix,
                re.IGNORECASE,
            )
            and not conditional
        ):
            event_date_spans.add(date_match)
            unresolved.append(
                {
                    "field": "case_fact",
                    "type": fact_type,
                    "reason": "NEGATED_EVENT_DATE",
                    "source_span": event_span,
                    "date_source_span": date_span,
                }
            )
            continue
        before_date = question[max(0, date_match[0] - 15) : date_match[0]]
        if (
            re.search(r"\btại\s+ngày\s+$", before_date, re.IGNORECASE)
            and _PROCEDURE_AS_OF_RE.search(preceding)
            and not _EVENT_ACTOR_PREFIX_RE.search(preceding)
        ):
            continue
        event_date_spans.add(date_match)
        mention = by_span[date_match]
        parsed = mention["value"]
        if parsed is None and mention["calendar_interval"] is None:
            unresolved.append(
                {
                    "field": "case_fact",
                    "type": fact_type,
                    "reason": "INVALID_EVENT_DATE",
                    "source_span": event_span,
                    "date_source_span": date_span,
                }
            )
            continue
        facts.append(
            {
                "case_fact_id": f"question_fact_{len(facts) + 1}",
                "type": f"SCENARIO_{fact_type}" if conditional else fact_type,
                "value": parsed or date_span["text"],
                "source": "question",
                "source_span": event_span,
                "date_source_span": date_span,
                **(
                    {
                        "date_precision": mention["precision"],
                        "date_interval": mention["calendar_interval"],
                    }
                    if mention["calendar_interval"] is not None
                    else {}
                ),
                **({"derivation": mention["derivation"]} if "derivation" in mention else {}),
                **({"assertion_status": "HYPOTHETICAL"} if conditional else {}),
            }
        )
    return facts, event_date_spans, unresolved


def _history_intervals(question: str) -> tuple[list[dict], list[dict]]:
    intervals: list[dict] = []
    unresolved: list[dict] = []
    clauses = _clause_bounds(question)
    for match in _RANGE_RE.finditer(question):
        clause = next(
            question[left:right] for left, right in clauses if left <= match.start() <= right
        )
        if not _HISTORY_RE.search(clause):
            continue
        start_span = _span(question, *match.span("start"))
        end_span = _span(question, *match.span("end"))
        start = _question_date(match.group("start"))
        end = _question_date(match.group("end"))
        if start is None or end is None:
            unresolved.append(
                {
                    "field": "legal_interval",
                    "reason": "INVALID_DATE",
                    "source_spans": [start_span, end_span],
                }
            )
        elif start > end:
            unresolved.append(
                {
                    "field": "legal_interval",
                    "reason": "START_AFTER_END",
                    "source_spans": [start_span, end_span],
                }
            )
        else:
            intervals.append(
                {
                    "start": start,
                    "end": end,
                    "source": "question",
                    "start_source_span": start_span,
                    "end_source_span": end_span,
                }
            )
    return intervals, unresolved


def _question_as_of(
    question: str, event_date_spans: set[tuple[int, int]]
) -> tuple[list[dict], list[dict]]:
    dates: list[dict] = []
    unresolved: list[dict] = []
    for match in _AS_OF_RE.finditer(question):
        span = match.span("date")
        if span in event_date_spans:
            continue
        source_span = _span(question, *span)
        parsed = _question_date(match.group("date"))
        if parsed is None:
            unresolved.append(
                {
                    "field": "legal_as_of",
                    "reason": "INVALID_DATE",
                    "source_span": source_span,
                }
            )
        else:
            dates.append({"value": parsed, "source_span": source_span, "source": "question"})
    return dates, unresolved


def _time_basis(legal_as_of: str | None, interval: dict | None, source: str | None) -> str:
    if legal_as_of is not None:
        return f"LEGAL_AS_OF:{legal_as_of} ({source})"
    if interval is not None:
        return f"LEGAL_INTERVAL:{interval['start']}..{interval['end']} ({source})"
    return "UNRESOLVED"


def _time_records(
    as_of_dates: list[dict],
    as_of_unresolved: list[dict],
    intervals: list[dict],
    interval_unresolved: list[dict],
) -> list[dict]:
    records = [
        {"kind": "as_of", "value": item["value"], "source_spans": [item["source_span"]]}
        for item in as_of_dates
    ]
    records.extend(
        {
            "kind": "invalid_as_of",
            "reason": item["reason"],
            "source_spans": [item["source_span"]],
        }
        for item in as_of_unresolved
    )
    records.extend(
        {
            "kind": "interval",
            "value": {key: item[key] for key in ("start", "end")},
            "source_spans": [item["start_source_span"], item["end_source_span"]],
        }
        for item in intervals
    )
    records.extend(
        {
            "kind": "invalid_interval",
            "reason": item["reason"],
            "source_spans": item["source_spans"],
        }
        for item in interval_unresolved
    )
    return records


def _record_in_bounds(record: dict, start: int, end: int) -> bool:
    return all(start <= span["start"] and span["end"] <= end for span in record["source_spans"])


def _event_selectors(question: str) -> list[dict]:
    return [
        {"event_type": event_type, "source_span": _span(question, *match.span())}
        for event_type, pattern in _EVENT_TIME_SELECTORS
        for match in pattern.finditer(question)
    ]


def _implicit_issue_time(
    question: str, segment: dict, facts: list[dict], mentions: list[dict], previous: dict | None
) -> dict:
    """Gắn mốc theo ý hỏi; lịch sử cá nhân không tự thành ngày tra cứu thủ tục."""
    start, end = segment["start"], segment["end"]
    text = question[start:end]
    local = [
        m for m in mentions if start <= m["source_span"]["start"] and m["source_span"]["end"] <= end
    ]
    meaningful = [
        m for m in mentions if not m["role"].startswith("DOCUMENT_") and m["role"] != "BIRTH_DATE"
    ]
    local = [m for m in local if m in meaningful]
    procedure = bool(
        re.search(
            r"\b(?:kiểm\s+tra,?\s*xử\s+lý|xem\s+xét,?\s*giải\s+quyết|"
            r"cách\s+đăng\s+ký|đăng\s+ký.{0,40}lần\s+đầu|thẩm\s+quyền|"
            r"cần\s+đến\s+đâu|thủ\s+tục|hướng\s+dẫn.{0,30}hồ\s+sơ|"
            r"(?:chốt|gộp|nối\s+lại)\s+(?:sổ|thời\s+gian|BHXH))\b",
            text,
            re.IGNORECASE,
        )
    )
    # Ý tiếp nối cùng yêu cầu giữ mốc đã nêu, không lấy mốc của chủ đề mới.
    if (
        not local
        and previous
        and previous.get("time_basis") != "UNRESOLVED"
        and re.match(
            r"(?:thủ\s+tục\s+cần|căn\s+cứ\s+văn\s+bản|nếu\s+(?:sai|có)\b)", text, re.IGNORECASE
        )
    ):
        return {
            key: previous[key]
            for key in (
                "legal_as_of",
                "legal_interval",
                "time_basis_source",
                "time_basis_source_spans",
                "time_basis_fact_ids",
                "legal_time_scope",
            )
        }
    if procedure and (
        not local
        or re.search(r"(?:chốt|gộp|nối\s+lại)\s+(?:sổ|thời\s+gian|BHXH)", text, re.IGNORECASE)
    ):
        return {"legal_time_scope": "CURRENT_PROCEDURE"}

    kinds: set[str] = set()
    if re.search(
        r"ngày.{0,35}ký|ký.{0,35}(?:trùng|giấy|chứng\s+nhận)|cấp\s+lại.{0,35}giấy",
        text,
        re.IGNORECASE,
    ):
        kinds = {"CERTIFICATE_SIGNED", "CERTIFICATE_ISSUED"}
    elif re.search(
        r"hồ\s+sơ.{0,80}(?:quá|vượt).{0,15}tháng|hạn.{0,30}(?:nộp|giải\s+quyết)",
        text,
        re.IGNORECASE,
    ):
        kinds = {"APPLICATION_SUBMITTED", "APPLICATION_RECEIVED"}
    elif re.search(r"thai\s+sản", text, re.IGNORECASE):
        kinds = (
            {"CHILDBIRTH"}
            if any(f.get("type", "").removeprefix("SCENARIO_") == "CHILDBIRTH" for f in facts)
            else {"MATERNITY_LEAVE"}
        )
    elif re.search(r"lương\s+hưu|nghỉ\s+hưu", text, re.IGNORECASE):
        kinds = {"RETIREMENT"}
    elif re.search(
        r"trợ\s+cấp\s+(?:thôi|mất)\s+việc|thất\s+nghiệp|\b(?:BHTN|TCTN)\b", text, re.IGNORECASE
    ):
        kinds = {"EMPLOYMENT_TERMINATED"}
        # Việc đã nghỉ ở chỗ cũ không xác định ngày nghỉ dự kiến ở chỗ mới.
        if (
            re.search(
                r"\bnay\b.{0,30}(?:muốn|dự\s+định).{0,35}(?:chấm\s+dứt|nghỉ\s+việc)",
                text,
                re.IGNORECASE,
            )
            and not local
        ):
            kinds = set()
    elif re.search(r"lãi|báo\s+chậm", text, re.IGNORECASE):
        kinds = {"EMPLOYMENT_REPORTED"}
    elif re.search(r"BHXH|bảo\s+hiểm", text, re.IGNORECASE) and re.search(
        r"bắt\s+buộc|cần\s+tham\s+gia", text, re.IGNORECASE
    ):
        kinds = {"EMPLOYER_REGISTERED"}
    elif re.search(
        r"nghỉ\s+ốm|trừ\s+lương|làm\s+như\s+vậy.{0,30}(?:đúng|sai)", text, re.IGNORECASE
    ) and any(f.get("type") == "SICK_LEAVE" for f in facts):
        kinds = {"SICK_LEAVE"}
    relevant = [f for f in facts if f.get("type", "").removeprefix("SCENARIO_") in kinds]
    if relevant:
        signatures = {}
        for fact in relevant:
            interval = fact.get("date_interval")
            key = (None, interval["start"], interval["end"]) if interval else (fact["value"],)
            signatures.setdefault(key, []).append(fact)
        scenarios = []
        for key, members in signatures.items():
            interval = members[0].get("date_interval")
            scenarios.append(
                {
                    "legal_as_of": key[0],
                    "legal_interval": (
                        {
                            **interval,
                            "precision": members[0]["date_precision"],
                            "source": "question_event_period",
                        }
                        if interval
                        else None
                    ),
                    "time_basis_source": (
                        "question_event_scenario"
                        if any(f.get("assertion_status") == "HYPOTHETICAL" for f in members)
                        else "question_event"
                    ),
                    "time_basis_source_spans": [f["date_source_span"] for f in members],
                    "time_basis_fact_ids": [f["case_fact_id"] for f in members],
                    "legal_time_scope": "EVENT_SCENARIO",
                }
            )
        return scenarios[0] if len(scenarios) == 1 else {"scenarios": scenarios}

    direct_until = re.search(
        rf"(?:còn\s+hiệu\s+lực|áp\s+dụng)\s+đến\s+(?:ngày\s+)?(?P<date>{_DATE})",
        text,
        re.IGNORECASE,
    )
    if direct_until and _question_date(direct_until["date"]) is not None:
        a, b = direct_until.span("date")
        return {
            "legal_as_of": _question_date(direct_until["date"]),
            "legal_interval": None,
            "time_basis_source": "question_legal_validity_date",
            "time_basis_source_spans": [_span(question, start + a, start + b)],
            "time_basis_fact_ids": [],
            "legal_time_scope": "EXPLICIT_LEGAL_TIME",
        }
    if re.search(r"đóng\s+bù.{0,40}(?:tháng|trước)", text, re.IGNORECASE):
        months = [
            m
            for m in meaningful
            if m["precision"] == "MONTH" and m["calendar_interval"] is not None
        ]
        if len(months) >= 2:
            beginning = min(m["calendar_interval"]["start"] for m in months)
            paid_from = max(m["calendar_interval"]["start"] for m in months)
            prior_end = (date.fromisoformat(paid_from) - timedelta(days=1)).isoformat()
            if beginning <= prior_end:
                return {
                    "legal_as_of": None,
                    "legal_interval": {"start": beginning, "end": prior_end},
                    "time_basis_source": "question_prior_contribution_period",
                    "time_basis_source_spans": [m["source_span"] for m in months],
                    "time_basis_fact_ids": [],
                    "legal_time_scope": "PERIOD_APPLICABILITY",
                }

    # Kỳ hỏi rõ ràng được tra cả kỳ; biên lịch không phải ngày sự kiện.
    event_spans = [fact.get("date_source_span") for fact in facts]
    background_bounds = [
        (a, b)
        for a, b, _ in _sentence_parts(question)
        if b <= start
        and any(
            fact.get("source") == "question"
            and a <= fact.get("source_span", {}).get("start", -1)
            and fact.get("source_span", {}).get("end", -1) <= b
            for fact in facts
        )
    ]
    background_periods = [
        m
        for m in meaningful
        if m["calendar_interval"] is not None
        and m not in local
        and (
            (
                m["source_span"] not in event_spans
                and any(
                    a <= m["source_span"]["start"] and m["source_span"]["end"] <= b
                    for a, b in background_bounds
                )
            )
            or any(
                fact.get("type") == "USER_CONTEXT"
                and (fact_span := fact.get("source_span")) is not None
                and (m_span := m.get("source_span")) is not None
                and fact_span["start"] <= m_span["start"]
                and m_span["end"] <= fact_span["end"]
                for fact in facts
            )
        )
    ]
    periods = [m for m in local if m["calendar_interval"] is not None]
    if not periods and not procedure:
        # Chỉ kế thừa kỳ duy nhất của chủ đề; không chọn đầu/cuối một timeline nhiều kỳ.
        periods = [
            m
            for m in meaningful
            if m["calendar_interval"] is not None
            and m["source_span"] not in event_spans
            and m not in background_periods
        ]
        if (
            len(
                {
                    (ci["start"], ci["end"])
                    for m in periods
                    if (ci := m["calendar_interval"]) is not None
                }
            )
            != 1
        ):
            periods = []
    if periods:
        unique = {
            (ci["start"], ci["end"]) for m in periods if (ci := m["calendar_interval"]) is not None
        }
        if len(unique) == 1:
            mention = periods[0]
            interval = mention["calendar_interval"]
            span = mention["source_span"]
            latest = bool(
                re.search(
                    r"mới\s+nhất\s*$",
                    question[max(start, span["start"] - 25) : span["start"]],
                    re.IGNORECASE,
                )
            )
            pending = bool(
                re.search(
                    r"\btừ\s*$", question[max(0, span["start"] - 8) : span["start"]], re.IGNORECASE
                )
                and re.match(r"\s+đến\s+nay\b", question[span["end"] :], re.IGNORECASE)
            )
            if pending:
                return {
                    "legal_time_scope": "OPEN_PERIOD",
                    "legal_period_start": interval["start"],
                    "time_precision": mention["precision"],
                    "pending_legal_period": {
                        "start": interval["start"],
                        "end": None,
                        "precision": mention["precision"],
                        "source": "question_period",
                        "source_spans": [span],
                    },
                }
            return {
                "legal_as_of": interval["end"] if latest else None,
                "legal_interval": None
                if latest
                else {**interval, "precision": mention["precision"], "source": "question_period"},
                "time_basis_source": "question_period_latest" if latest else "question_period",
                "time_basis_source_spans": [m["source_span"] for m in periods],
                "time_basis_fact_ids": [],
                "legal_time_scope": "PERIOD_APPLICABILITY",
                **(
                    {
                        "legal_period_qualifier": mention["period_qualifier"],
                        "legal_period_assertion": "HYPOTHETICAL"
                        if re.search(
                            r"\b(?:nếu|giả\s+sử|dự\s+kiến|dự\s+định|sẽ)\b", text, re.IGNORECASE
                        )
                        else "ASSERTED",
                    }
                    if mention.get("period_qualifier")
                    else {}
                ),
                "time_precision": mention["precision"],
            }
    # Ngày trong giấy tờ/lịch sử vẫn ở date_mentions và case_facts. Nó chỉ chặn
    # ý hỏi nếu chính ý đó cần mốc này mà chưa xác định được vai trò hoặc độ chính xác.
    unbound_benefit = bool(re.search(r"hưởng\s+trợ\s+cấp", text, re.IGNORECASE))
    asserted_date_spans = [
        f["date_source_span"]
        for f in facts
        if f.get("date_source_span")
        and f.get("value") is not None
        and not f.get("type", "").startswith("SCENARIO_")
    ]
    prior_dates = [
        m
        for m in meaningful
        if m["source_span"]["end"] <= end and m["source_span"] in asserted_date_spans
    ]
    unresolved = [
        m
        for m in (prior_dates if unbound_benefit else local)
        if m["role"] not in {"DEADLINE", "LEGAL_TIME_REQUEST"}
    ]
    if not unresolved:
        unresolved = background_periods
    return {
        "legal_time_scope": "UNRESOLVED_EVENT" if unresolved else "CURRENT_RULE_LOOKUP",
        **({"unresolved_date_mentions": unresolved} if unresolved else {}),
    }


def _compile_issue_plans(
    question: str,
    segments: list[dict],
    context_parts: list[tuple[int, int]],
    as_of_dates: list[dict],
    as_of_unresolved: list[dict],
    intervals: list[dict],
    interval_unresolved: list[dict],
    event_unresolved: list[dict],
    facts: list[dict],
    provision_refs: list[dict],
    document_refs: list[dict],
    request_as_of: str | None,
    request_interval: dict | None,
) -> tuple[list[dict], list[dict], str | None, dict | None, str | None, list[dict]]:
    first_start = segments[0]["start"]
    records = _time_records(as_of_dates, as_of_unresolved, intervals, interval_unresolved)
    shared_prefix = [
        record
        for record in records
        if any(
            end <= first_start and _record_in_bounds(record, start, end)
            for start, end in context_parts
        )
    ]
    group_shared: dict[int, list[dict]] = {}
    group_topic_starts: dict[int, int] = {}
    for group_id in {segment["group_id"] for segment in segments}:
        members = [segment for segment in segments if segment["group_id"] == group_id]
        if len(members) < 2:
            continue
        group_start = members[0]["group_start"]
        group_end = members[0]["group_end"]
        topics = [
            group_start + match.start()
            for pattern in _ISSUE_TOPIC_PATTERNS.values()
            for match in pattern.finditer(question[group_start:group_end])
        ]
        topic_start = min(topics, default=members[0]["start"])
        group_topic_starts[group_id] = topic_start
        group_records = [
            record for record in records if _record_in_bounds(record, group_start, group_end)
        ]
        leading_records = [
            record
            for record in group_records
            if max(span["start"] for span in record["source_spans"]) < topic_start
        ]
        if len(group_records) == 1 and leading_records:
            group_shared[group_id] = leading_records

    def shared_reference_keys(
        refs: list[dict], bounds: list[tuple[int, int]]
    ) -> set[tuple[int, int]]:
        return {
            (ref["source_span"]["start"], ref["source_span"]["end"])
            for ref in refs
            if any(
                end <= first_start
                and start <= ref["source_span"]["start"]
                and ref["source_span"]["end"] <= end
                for start, end in bounds
            )
        }

    prefix_document_keys = shared_reference_keys(document_refs, context_parts)
    prefix_provision_keys = shared_reference_keys(provision_refs, context_parts)
    group_document_keys: dict[int, set[tuple[int, int]]] = {}
    group_provision_keys: dict[int, set[tuple[int, int]]] = {}
    for group_id, topic_start in group_topic_starts.items():
        group_start, group_end = next(
            (segment["group_start"], segment["group_end"])
            for segment in segments
            if segment["group_id"] == group_id
        )
        for refs, scoped in (
            (document_refs, group_document_keys),
            (provision_refs, group_provision_keys),
        ):
            scoped[group_id] = {
                (ref["source_span"]["start"], ref["source_span"]["end"])
                for ref in refs
                if group_start <= ref["source_span"]["start"]
                and ref["source_span"]["end"] <= min(group_end, topic_start)
            }

    selectors = _event_selectors(question)
    date_mentions = _question_date_mentions(question)
    prefix_fact_ids = {
        fact["case_fact_id"]
        for fact in facts
        if fact.get("source") == "question"
        and (
            any(
                end <= first_start
                and start <= fact.get("source_span", {}).get("start", -1)
                and fact.get("source_span", {}).get("end", -1) <= end
                for start, end in context_parts
            )
            or (fact.get("type") == "USER_CONTEXT" and fact["source_span"]["end"] <= first_start)
        )
    }
    between_fact_ids: dict[int, set[str]] = {}
    between_event_ids: dict[int, set[int]] = {}
    between_time_records: dict[int, list[dict]] = {}
    for segment_index, segment in enumerate(segments[1:], start=1):
        lower, upper = segments[segment_index - 1]["end"], segment["start"]
        context_bounds = [
            (start, end) for start, end in context_parts if lower <= start and end <= upper
        ]
        between_fact_ids[segment_index] = {
            fact["case_fact_id"]
            for fact in facts
            if fact.get("source") == "question"
            and any(
                _record_in_bounds({"source_spans": [fact["source_span"]]}, start, end)
                for start, end in context_bounds
            )
        }
        between_event_ids[segment_index] = {
            event_index
            for event_index, item in enumerate(event_unresolved)
            if any(
                _record_in_bounds({"source_spans": [item["source_span"]]}, start, end)
                for start, end in context_bounds
            )
        }
        between_time_records[segment_index] = [
            record
            for record in records
            if any(_record_in_bounds(record, start, end) for start, end in context_bounds)
        ]
    request_fact_ids = [fact["case_fact_id"] for fact in facts if fact.get("source") == "request"]
    issues: list[dict] = []
    unresolved: list[dict] = []
    shared_selector_ids: dict[int, set[int]] = {}
    shared_fact_ids: dict[int, set[str]] = {}
    shared_event_ids: dict[int, set[int]] = {}
    for group_id, topic_start in group_topic_starts.items():
        members = [segment for segment in segments if segment["group_id"] == group_id]
        group_start, group_end = members[0]["group_start"], members[0]["group_end"]
        shared_selector_ids[group_id] = {
            index
            for index, selector in enumerate(selectors)
            if group_start <= selector["source_span"]["start"]
            and selector["source_span"]["end"] <= topic_start
        }
        shared_fact_ids[group_id] = {
            fact["case_fact_id"]
            for fact in facts
            if fact.get("source") == "question"
            and fact.get("source_span", {}).get("start", group_end) >= group_start
            and fact.get("source_span", {}).get("end", group_start) <= topic_start
        }
        shared_event_ids[group_id] = {
            index
            for index, item in enumerate(event_unresolved)
            if group_start <= item["source_span"]["start"]
            and item["source_span"]["end"] <= topic_start
        }

    for index, segment in enumerate(segments, start=1):
        start, end = segment["start"], segment["end"]
        local_records = [record for record in records if _record_in_bounds(record, start, end)]
        time_records = (
            local_records
            or between_time_records.get(index - 1, [])
            or group_shared.get(segment["group_id"], [])
            or shared_prefix
        )
        unique_records = {
            (
                record["kind"],
                tuple((span["start"], span["end"]) for span in record["source_spans"]),
            ): record
            for record in time_records
        }
        time_records = list(unique_records.values())
        local_as_of = [record for record in time_records if record["kind"] == "as_of"]
        local_intervals = [record for record in time_records if record["kind"] == "interval"]
        invalid = [
            record
            for record in time_records
            if record["kind"] in {"invalid_as_of", "invalid_interval"}
        ]
        issue_id = f"issue-{index}"
        facts_for_issue = [
            fact
            for fact in facts
            if fact.get("source") == "request"
            or fact["case_fact_id"] in prefix_fact_ids
            or fact["case_fact_id"] in shared_fact_ids.get(segment["group_id"], set())
            or fact["case_fact_id"] in between_fact_ids.get(index - 1, set())
            or _record_in_bounds({"source_spans": [fact.get("source_span", {})]}, start, end)
        ]
        case_fact_ids = list(
            dict.fromkeys([*request_fact_ids, *(fact["case_fact_id"] for fact in facts_for_issue)])
        )
        local_selectors = [
            selector
            for selector_index, selector in enumerate(selectors)
            if start <= selector["source_span"]["start"]
            and selector["source_span"]["end"] <= end
            or selector_index in shared_selector_ids.get(segment["group_id"], set())
            or selector["source_span"]["end"] <= first_start
        ]

        issue_unresolved: list[dict] = []
        if segment.get("decomposition_unresolved"):
            issue_unresolved.append(
                {
                    "issue_id": issue_id,
                    "field": "issues",
                    "reason": "ISSUE_DECOMPOSITION_UNRESOLVED",
                    "source_span": _span(question, start, end),
                }
            )
        legal_as_of = None
        legal_interval = None
        time_source = None
        implicit_time: dict = {}
        time_basis_fact_ids: list[str] = []
        time_spans = [span for record in time_records for span in record["source_spans"]]
        if invalid:
            for record in invalid:
                issue_unresolved.append(
                    {
                        "issue_id": issue_id,
                        "field": "legal_interval"
                        if record["kind"] == "invalid_interval"
                        else "legal_as_of",
                        "reason": record["reason"],
                        "source_spans": record["source_spans"],
                        **(
                            {"source_span": record["source_spans"][0]}
                            if len(record["source_spans"]) == 1
                            else {}
                        ),
                    }
                )
        elif len({record["value"] for record in local_as_of}) > 1:
            issue_unresolved.append(
                {
                    "issue_id": issue_id,
                    "field": "legal_as_of",
                    "reason": "CONFLICTING_QUESTION_DATES",
                    "source_spans": [
                        span for record in local_as_of for span in record["source_spans"]
                    ],
                }
            )
        elif len(local_intervals) > 1:
            issue_unresolved.append(
                {
                    "issue_id": issue_id,
                    "field": "legal_interval",
                    "reason": "MULTIPLE_QUESTION_INTERVALS",
                    "source_spans": [
                        span for record in local_intervals for span in record["source_spans"]
                    ],
                }
            )
        elif local_as_of and local_intervals:
            issue_unresolved.append(
                {
                    "issue_id": issue_id,
                    "field": "legal_time",
                    "reason": "QUESTION_CONTAINS_AS_OF_AND_INTERVAL",
                    "source_spans": [
                        span
                        for record in [*local_as_of, *local_intervals]
                        for span in record["source_spans"]
                    ],
                }
            )
        elif local_selectors and (local_as_of or local_intervals):
            issue_unresolved.append(
                {
                    "issue_id": issue_id,
                    "field": "legal_time",
                    "reason": "CONFLICTING_TIME_BASIS_CUES",
                    "source_spans": [
                        *(selector["source_span"] for selector in local_selectors),
                        *(
                            span
                            for record in [*local_as_of, *local_intervals]
                            for span in record["source_spans"]
                        ),
                    ],
                }
            )
        elif local_selectors:
            selector_types = {selector["event_type"] for selector in local_selectors}
            invalid_events = [
                item
                for event_index, item in enumerate(event_unresolved)
                if item.get("type") in selector_types
                and (
                    start <= item["source_span"]["start"]
                    and item["source_span"]["end"] <= end
                    or item["source_span"]["end"] <= first_start
                    or event_index in shared_event_ids.get(segment["group_id"], set())
                    or event_index in between_event_ids.get(index - 1, set())
                )
            ]
            candidates = [
                fact
                for fact in facts_for_issue
                if fact.get("type", "").upper() in selector_types
                and isinstance(fact.get("value"), str)
                and _question_date(fact["value"]) == fact["value"]
            ]
            reason = None
            if invalid_events:
                reason = "INVALID_EVENT_TIME_FACT"
            elif len(selector_types) > 1:
                reason = "AMBIGUOUS_EVENT_TIME_SELECTOR"
            elif not candidates:
                reason = "MISSING_EVENT_TIME_FACT"
            elif len(candidates) > 1:
                reason = "AMBIGUOUS_EVENT_TIME_FACT"
            else:
                fact = candidates[0]
                legal_as_of = fact["value"]
                time_source = (
                    "question_event" if fact.get("source") == "question" else "request_event"
                )
                time_basis_fact_ids = [fact["case_fact_id"]]
                time_spans = [selector["source_span"] for selector in local_selectors]
                if fact.get("date_source_span"):
                    time_spans.append(fact["date_source_span"])
                if request_as_of is not None and request_as_of != legal_as_of:
                    raise QueryCompilationError(
                        "conflict giữa legal_as_of caller và mốc sự kiện trong question"
                    )
                if request_interval is not None:
                    raise QueryCompilationError(
                        "conflict giữa legal_interval caller và mốc sự kiện trong question"
                    )
            if reason is not None:
                issue_unresolved.append(
                    {
                        "issue_id": issue_id,
                        "field": "legal_as_of",
                        "reason": reason,
                        "source_spans": [
                            *(selector["source_span"] for selector in local_selectors),
                            *(item["date_source_span"] for item in invalid_events),
                        ],
                    }
                )
        elif local_as_of:
            legal_as_of = local_as_of[0]["value"]
            time_source = "request" if request_as_of is not None else "question"
            if request_as_of is not None and request_as_of != legal_as_of:
                raise QueryCompilationError(
                    "conflict giữa legal_as_of caller và thời gian trong question"
                )
            if request_interval is not None:
                raise QueryCompilationError(
                    "conflict giữa legal_interval caller và thời gian trong question"
                )
        elif local_intervals:
            interval_value = local_intervals[0]["value"]
            legal_interval = {
                **interval_value,
                "source": "request" if request_interval is not None else "question",
                "start_source_span": local_intervals[0]["source_spans"][0],
                "end_source_span": local_intervals[0]["source_spans"][1],
            }
            time_source = legal_interval["source"]
            if request_as_of is not None:
                raise QueryCompilationError(
                    "conflict giữa legal_as_of caller và thời gian trong question"
                )
            if request_interval is not None and (
                request_interval["start"],
                request_interval["end"],
            ) != (legal_interval["start"], legal_interval["end"]):
                raise QueryCompilationError(
                    "conflict giữa legal_interval caller và thời gian trong question"
                )
        elif request_as_of is not None:
            legal_as_of, time_source = request_as_of, "request"
        elif request_interval is not None:
            legal_interval = {**request_interval, "source": "request"}
            time_source = "request"
        else:
            implicit_time = _implicit_issue_time(
                question, segment, facts, date_mentions, issues[-1] if issues else None
            )
            scenarios = implicit_time.get("scenarios", [])
            resolved_time = scenarios[0] if scenarios else implicit_time
            legal_as_of = resolved_time.get("legal_as_of")
            legal_interval = resolved_time.get("legal_interval")
            time_source = resolved_time.get("time_basis_source")
            time_spans = resolved_time.get("time_basis_source_spans", [])
            time_basis_fact_ids = resolved_time.get("time_basis_fact_ids", [])
            case_fact_ids = list(dict.fromkeys([*case_fact_ids, *time_basis_fact_ids]))
            if time_source is None:
                remaining_mentions = implicit_time.get("unresolved_date_mentions", [])
                issue_unresolved.append(
                    {
                        "issue_id": issue_id,
                        "field": "legal_as_of",
                        "reason": (
                            "OPEN_LEGAL_PERIOD_END"
                            if implicit_time.get("legal_time_scope") == "OPEN_PERIOD"
                            else "UNRESOLVED_LEGAL_TIME_BASIS"
                            if remaining_mentions
                            else "MISSING_LEGAL_TIME"
                        ),
                        **(
                            {"source_spans": implicit_time["pending_legal_period"]["source_spans"]}
                            if "pending_legal_period" in implicit_time
                            else {}
                        ),
                        **(
                            {
                                "date_mentions": remaining_mentions,
                                "case_fact_ids": list(case_fact_ids),
                                "source_spans": [m["source_span"] for m in remaining_mentions],
                            }
                            if remaining_mentions
                            else {}
                        ),
                    }
                )
        roles = _issue_roles(question[start:end])
        required_roles = ["DIRECT_RULE", *roles]
        issue = {
            "issue_id": issue_id,
            "text": question[start:end],
            "source_span": _span(question, start, end),
            "evidence_role": roles[0] if roles else "DIRECT_RULE",
            "required_evidence_roles": required_roles,
            "time_basis": _time_basis(legal_as_of, legal_interval, time_source),
            "time_basis_source": time_source,
            "legal_as_of": legal_as_of,
            "legal_interval": legal_interval,
            "time_basis_source_spans": time_spans,
            "time_basis_fact_ids": time_basis_fact_ids,
            "case_fact_ids": case_fact_ids,
            "legal_time_scope": implicit_time.get("legal_time_scope", "EXPLICIT_LEGAL_TIME"),
            **(
                {
                    key: implicit_time[key]
                    for key in (
                        "pending_legal_period",
                        "legal_period_start",
                        "time_precision",
                        "legal_period_qualifier",
                        "legal_period_assertion",
                    )
                    if key in implicit_time
                }
            ),
            **(
                {"temporal_query_mode": "PERIOD_APPLICABILITY"}
                if legal_interval is not None
                and time_source in {"question_period", "question_event", "question_event_scenario"}
                else {}
            ),
            "explicit_document_refs": [
                ref
                for ref in document_refs
                if (start <= ref["source_span"]["start"] and ref["source_span"]["end"] <= end)
                or (ref["source_span"]["start"], ref["source_span"]["end"])
                in prefix_document_keys | group_document_keys.get(segment["group_id"], set())
            ],
            "explicit_provision_refs": [
                ref
                for ref in provision_refs
                if (start <= ref["source_span"]["start"] and ref["source_span"]["end"] <= end)
                or (ref["source_span"]["start"], ref["source_span"]["end"])
                in prefix_provision_keys | group_provision_keys.get(segment["group_id"], set())
            ],
        }
        # Nhiều mốc liên quan tạo các scenario riêng, không chọn tùy tiện
        # một ngày hoặc khẳng định người hỏi đã đủ điều kiện hưởng.
        scenarios = implicit_time.get("scenarios", [])
        if scenarios:
            for scenario_index, scenario in enumerate(scenarios, start=1):
                scenario_id = f"{issue_id}-scenario-{scenario_index}"
                issues.append(
                    {
                        **issue,
                        **scenario,
                        "issue_id": scenario_id,
                        "case_fact_ids": list(
                            dict.fromkeys([*case_fact_ids, *scenario["time_basis_fact_ids"]])
                        ),
                        "time_basis": _time_basis(
                            scenario["legal_as_of"],
                            scenario["legal_interval"],
                            scenario["time_basis_source"],
                        ),
                        "scenario_status": "CONDITIONAL_LEGAL_TIME",
                    }
                )
                unresolved.extend({**item, "issue_id": scenario_id} for item in issue_unresolved)
        else:
            issues.append(issue)
            unresolved.extend(issue_unresolved)

    all_times_resolved = all(issue["time_basis"] != "UNRESOLVED" for issue in issues)
    top_as_of = None
    top_interval = None
    top_source = None
    if request_as_of is not None:
        top_as_of, top_source = request_as_of, "request"
    elif request_interval is not None:
        top_interval, top_source = {**request_interval, "source": "request"}, "request"
    elif len(issues) == 1 and all_times_resolved:
        top_as_of = issues[0]["legal_as_of"]
        top_interval = issues[0]["legal_interval"]
        top_source = issues[0]["time_basis_source"]
    elif len(issues) > 1 and all_times_resolved:
        shared = shared_prefix or [
            record for group_records in group_shared.values() for record in group_records
        ]
        if len(shared) == 1:
            record = shared[0]
            signature = (
                ("as_of", record["value"])
                if record["kind"] == "as_of"
                else (
                    "interval",
                    record["value"]["start"],
                    record["value"]["end"],
                )
            )
            issue_signatures = [
                ("as_of", issue["legal_as_of"])
                if issue["legal_as_of"] is not None
                else ("interval", issue["legal_interval"]["start"], issue["legal_interval"]["end"])
                for issue in issues
            ]
            if all(item == signature for item in issue_signatures):
                top_source = "question"
                if signature[0] == "as_of":
                    top_as_of = signature[1]
                else:
                    top_interval = {
                        **record["value"],
                        "source": "question",
                        "start_source_span": record["source_spans"][0],
                        "end_source_span": record["source_spans"][1],
                    }
    return issues, unresolved, top_as_of, top_interval, top_source, records


def compile_query(
    question: str,
    *,
    legal_as_of: str | None = None,
    legal_interval: dict | None = None,
    case_facts: list[dict] | None = None,
    document_aliases: dict[str, list[str]] | None = None,
    alias_resolution: dict[tuple[str, ...], str] | None = None,
) -> dict:
    """Tạo QueryPlan giữ nguyên span của câu hỏi và provenance của input caller.

    `alias_resolution` ánh xạ bộ số hiệu ứng viên (đã sắp xếp) tới số hiệu được chọn; chỉ caller có
    dữ liệu hiệu lực (temporal) mới dựng bảng này, compiler không tự đoán.
    """
    if not isinstance(question, str) or not question.strip():
        raise QueryCompilationError("question phải là chuỗi không rỗng")
    request_as_of = (
        _strict_iso_date(legal_as_of, "legal_as_of") if legal_as_of is not None else None
    )
    request_interval = _validate_interval(legal_interval, "legal_interval")
    if request_as_of is not None and request_interval is not None:
        raise QueryCompilationError("legal_as_of và legal_interval loại trừ nhau")

    caller_facts = _validate_case_facts(case_facts)
    document_refs, alias_unresolved = _document_refs(question, document_aliases, alias_resolution)
    provision_refs, provision_unresolved = _provision_refs(
        question, document_refs, alias_unresolved
    )
    inferred_facts, event_date_spans, event_unresolved = _question_facts(question)
    intervals, interval_unresolved = _history_intervals(question)
    as_of_dates, as_of_unresolved = _question_as_of(question, event_date_spans)
    all_facts = caller_facts.copy()
    used_ids = {fact["case_fact_id"] for fact in caller_facts}
    for fact in inferred_facts:
        base_id = fact["case_fact_id"]
        candidate = base_id
        suffix = 2
        while candidate in used_ids:
            candidate = f"{base_id}_{suffix}"
            suffix += 1
        fact["case_fact_id"] = candidate
        used_ids.add(candidate)
        all_facts.append(fact)

    segments, context_parts = _issue_segments(question)
    if segments and not caller_facts and not event_unresolved:
        start, end = _trim_bounds(question, 0, segments[0]["start"])
        context = question[start:end]
        # Giữ lời kể nguyên văn làm premise do người hỏi cung cấp, không diễn
        # giải thành sự kiện có ngày hoặc quy phạm đã xác minh của corpus.
        if re.match(
            r"(?:tôi|chúng\s+tôi|công\s+ty\s+tôi|mẹ\s+tôi|bố\s+tôi)\s+"
            r"(?:đã|vừa|đang|làm|hay|nghỉ|bị|đóng|nhận|mắc|có|là)\b",
            context,
            re.IGNORECASE,
        ):
            context_id = "question_context_1"
            while context_id in used_ids:
                context_id += "_context"
            all_facts.append(
                {
                    "case_fact_id": context_id,
                    "type": "USER_CONTEXT",
                    "value": context,
                    "source": "question",
                    "source_span": _span(question, start, end),
                }
            )
    unresolved = [*alias_unresolved, *provision_unresolved, *event_unresolved]
    if segments:
        (
            issues,
            issue_time_unresolved,
            final_as_of,
            final_interval,
            time_source,
            time_records,
        ) = _compile_issue_plans(
            question,
            segments,
            context_parts,
            as_of_dates,
            as_of_unresolved,
            intervals,
            interval_unresolved,
            event_unresolved,
            all_facts,
            provision_refs,
            document_refs,
            request_as_of,
            request_interval,
        )
        unresolved.extend(issue_time_unresolved)
        if time_source == "question":
            if final_as_of is not None:
                legal_as_of_spans = [
                    span
                    for record in time_records
                    if record["kind"] == "as_of" and record["value"] == final_as_of
                    for span in record["source_spans"]
                ]
            elif final_interval is not None:
                legal_as_of_spans = []
            else:
                legal_as_of_spans = []
        elif time_source in {"question_event", "request_event"}:
            legal_as_of_spans = next(
                (
                    issue["time_basis_source_spans"]
                    for issue in issues
                    if issue["legal_as_of"] == final_as_of
                ),
                [],
            )
        else:
            legal_as_of_spans = []
    else:
        issues = []
        unresolved.extend([*interval_unresolved, *as_of_unresolved])
        unique_as_of = {item["value"] for item in as_of_dates}
        inferred_as_of = next(iter(unique_as_of)) if len(unique_as_of) == 1 else None
        inferred_interval = intervals[0] if len(intervals) == 1 else None
        if len(unique_as_of) > 1:
            unresolved.append(
                {
                    "field": "legal_as_of",
                    "reason": "CONFLICTING_QUESTION_DATES",
                    "source_spans": [item["source_span"] for item in as_of_dates],
                }
            )
        if len(intervals) > 1:
            unresolved.append(
                {
                    "field": "legal_interval",
                    "reason": "MULTIPLE_QUESTION_INTERVALS",
                    "source_spans": [
                        item[key]
                        for item in intervals
                        for key in ("start_source_span", "end_source_span")
                    ],
                }
            )
        if inferred_as_of is not None and inferred_interval is not None:
            unresolved.append(
                {
                    "field": "legal_time",
                    "reason": "QUESTION_CONTAINS_AS_OF_AND_INTERVAL",
                    "source_spans": [
                        *(item["source_span"] for item in as_of_dates),
                        inferred_interval["start_source_span"],
                        inferred_interval["end_source_span"],
                    ],
                }
            )
            inferred_as_of = None
            inferred_interval = None
        if request_as_of is not None:
            if inferred_interval is not None or inferred_as_of not in {None, request_as_of}:
                raise QueryCompilationError(
                    "conflict giữa legal_as_of caller và thời gian trong question"
                )
            final_as_of, final_interval, time_source = request_as_of, None, "request"
        elif request_interval is not None:
            if inferred_as_of is not None or (
                inferred_interval is not None
                and (inferred_interval["start"], inferred_interval["end"])
                != (request_interval["start"], request_interval["end"])
            ):
                raise QueryCompilationError(
                    "conflict giữa legal_interval caller và thời gian trong question"
                )
            final_as_of = None
            final_interval = {**request_interval, "source": "request"}
            if inferred_interval is not None:
                final_interval["start_source_span"] = inferred_interval["start_source_span"]
                final_interval["end_source_span"] = inferred_interval["end_source_span"]
            time_source = "request"
        else:
            final_as_of = inferred_as_of
            final_interval = inferred_interval
            time_source = (
                "question" if final_as_of is not None or final_interval is not None else None
            )
        if (
            final_as_of is None
            and final_interval is None
            and not any(
                item.get("field") in {"legal_as_of", "legal_interval", "legal_time"}
                for item in unresolved
            )
        ):
            date_mentions = [
                m
                for m in _question_date_mentions(question)
                if not m["role"].startswith("DOCUMENT_")
                and m["role"] not in {"BIRTH_DATE", "DEADLINE"}
            ]
            unresolved.append(
                {
                    "field": "legal_interval" if _HISTORY_RE.search(question) else "legal_as_of",
                    "reason": (
                        "UNRESOLVED_LEGAL_TIME_BASIS"
                        if date_mentions and not _HISTORY_RE.search(question)
                        else "MISSING_LEGAL_TIME"
                    ),
                    **({"date_mentions": date_mentions} if date_mentions else {}),
                }
            )
        legal_as_of_spans = [item["source_span"] for item in as_of_dates]

    if (
        final_interval is not None
        and time_source not in {"question_period", "question_event", "question_event_scenario"}
    ) or _HISTORY_RE.search(question):
        intent = "CHANGE_HISTORY"
    elif _INTERDOCUMENT_RE.search(question):
        intent = "INTERDOCUMENT_APPLICATION"
    elif all_facts:
        intent = "APPLICABILITY_WITH_FACTS"
    else:
        intent = "LEGAL_STATE"

    plan = {
        "question": question,
        "intent": intent,
        # Nhận diện yêu cầu áp dụng, không biến câu hỏi thành tình tiết đã xác minh.
        "requires_case_application": any(
            issue["case_fact_ids"] or _CASE_APPLICATION_RE.search(issue["text"]) for issue in issues
        ),
        "legal_as_of": final_as_of,
        "legal_as_of_source": time_source if final_as_of is not None else None,
        "legal_as_of_source_spans": legal_as_of_spans,
        "legal_interval": final_interval,
        "case_facts": all_facts,
        "date_mentions": _question_date_mentions(question),
        "issues": issues,
        "explicit_document_refs": document_refs,
        "explicit_provision_refs": provision_refs,
        "legal_concepts": [],
        "required_evidence_roles": list(
            dict.fromkeys(
                [
                    "DIRECT_RULE",
                    *(role for issue in issues for role in issue["required_evidence_roles"][1:]),
                ]
                if issues
                else []
            )
        ),
        "unresolved_fields": unresolved,
    }
    return plan
