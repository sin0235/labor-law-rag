"""Biên dịch câu hỏi thành QueryPlan bằng các quy tắc xác định."""

from __future__ import annotations

import hashlib
import json
import math
import re
from datetime import date

from labor_law_rag.indexing.metadata import normalize_reference_key

_DATE = r"(?:\d{4}-\d{2}-\d{2}|\d{1,2}[/-]\d{1,2}[/-]\d{4})"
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
    r"\b(?:lịch sử|diễn biến|quá trình|các lần\s+(?:thay đổi|sửa đổi)|"
    r"(?:thay đổi|sửa đổi|thay thế)\s+(?:điều|quy định|văn bản|luật|nghị định|thông tư))\b",
    re.IGNORECASE,
)
_INTERDOCUMENT_RE = re.compile(
    r"\b(?:hướng dẫn|quy định\s+chi\s+tiết|liên\s+văn\s+bản)\b",
    re.IGNORECASE,
)
_EVENT_PATTERNS = (
    (
        "CONTRACT_SIGNED",
        re.compile(
            rf"\bký\s+(?:hợp\s+đồng(?:\s+lao\s+động|\s+HĐLĐ)?|HĐLĐ)\s+"
            rf"(?:(?:vào|tại)\s+)?ngày\s+(?P<date>{_DATE})\b",
            re.IGNORECASE,
        ),
    ),
    (
        "EMPLOYMENT_TERMINATED",
        re.compile(
            rf"\bchấm\s+dứt(?:\s+hợp\s+đồng(?:\s+lao\s+động|\s+HĐLĐ)?)?\s+"
            rf"(?:(?:vào|tại)\s+)?ngày\s+(?P<date>{_DATE})\b",
            re.IGNORECASE,
        ),
    ),
    (
        "APPLICATION_SUBMITTED",
        re.compile(
            rf"\bnộp(?:\s+(?:hồ\s+sơ|đơn))?(?:\s+(?:BHXH|BHTN|"
            rf"bảo\s+hiểm\s+xã\s+hội|bảo\s+hiểm\s+thất\s+nghiệp))?\s+"
            rf"(?:(?:vào|tại)\s+)?ngày\s+(?P<date>{_DATE})\b",
            re.IGNORECASE,
        ),
    ),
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
_CLAUSE_BREAK_RE = re.compile(r"[;.!?\n]+")
_ISSUE_CONNECTOR_RE = re.compile(r"\s+(?:và|hoặc)\s+|,\s*", re.IGNORECASE)
_QUESTION_FORM_RE = re.compile(
    r"\b(?:là\s+gì|như\s+thế\s+nào|thế\s+nào|ra\s+sao|bao\s+nhiêu|bao\s+lâu|"
    r"có\s+được|được\s+không|cần\s+làm\s+gì|nào|ai)\b",
    re.IGNORECASE,
)
_LEGAL_ASK_RE = re.compile(
    r"\b(?:quy\s+định|pháp\s+luật|điều|khoản|văn\s+bản|hợp\s+đồng|HĐLĐ|"
    r"BHTN|BHXH|trợ\s+cấp|chế\s+độ|nghĩa\s+vụ|quyền\s+lợi|thủ\s+tục|"
    r"hồ\s+sơ|điều\s+kiện|ngoại\s+lệ|chuyển\s+tiếp|hướng\s+dẫn|hiệu\s+lực)\b",
    re.IGNORECASE,
)
_EXPLICIT_REQUEST_RE = re.compile(
    r"\b(?:tóm\s+tắt|giải\s+thích|so\s+sánh|đối\s+chiếu|cho\s+biết|liệt\s+kê|"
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
        day, month, year = re.split(r"[/-]", value)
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
    has_question_form = bool(_QUESTION_FORM_RE.search(text))
    if has_question_form and (has_role or has_history_or_relation or has_reference):
        return True
    if _EXPLICIT_REQUEST_RE.search(text) and _LEGAL_ASK_RE.search(text):
        return True
    return ends_with_question and bool(
        has_role or has_history_or_relation or has_reference or _LEGAL_ASK_RE.search(text)
    )


def _can_split_asks(left: str, right: str, right_ends_with_question: bool) -> bool:
    if _ASSERTION_CONTEXT_RE.search(left) or _ASSERTION_CONTEXT_RE.search(right):
        return False
    left_roles = _issue_roles(left)
    right_roles = _issue_roles(right)
    if not left_roles or not right_roles:
        return False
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
        if _is_legal_ask(text, is_question):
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
    if not segments and _is_bare_provision_lookup(question):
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
    return segments, context_parts


def _matching_aliases(
    question: str, aliases: dict[str, list[str]] | None
) -> tuple[list[dict], list[dict]]:
    if aliases is None:
        return [], []
    if not isinstance(aliases, dict):
        raise QueryCompilationError("document_aliases phải là mapping số hiệu tới danh sách tên")

    tokens = list(re.finditer(r"\S+", question))
    hits: dict[tuple[int, int], set[str]] = {}
    for number, titles in aliases.items():
        if not isinstance(number, str) or not number.strip() or not isinstance(titles, list):
            raise QueryCompilationError("document_aliases có mục sai schema")
        for title in titles:
            if not isinstance(title, str) or not title.strip():
                raise QueryCompilationError("document alias phải là chuỗi không rỗng")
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
        span = _span(question, start, end)
        if len(numbers) == 1:
            refs.append({"number": next(iter(numbers)), "source_span": span})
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
    if not isinstance(aliases, dict):
        raise QueryCompilationError("document_aliases phải là mapping số hiệu tới danh sách tên")
    _matching_aliases("", aliases)
    canonical = {number: sorted(set(titles)) for number, titles in aliases.items()}
    encoded = json.dumps(
        canonical, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _document_refs(
    question: str, aliases: dict[str, list[str]] | None
) -> tuple[list[dict], list[dict]]:
    refs = [
        {"number": match.group(), "source_span": _span(question, match.start(), match.end())}
        for match in _DOCUMENT_RE.finditer(question)
    ]
    alias_refs, unresolved = _matching_aliases(question, aliases)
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


def _provision_refs(question: str, document_refs: list[dict]) -> tuple[list[dict], list[dict]]:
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
    for candidate in candidates:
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
        bound_documents = [
            item
            for item in local_documents
            if _document_binds_provision(question, item, candidate, local_start)
        ]
        bound_numbers = {item["number"] for item in bound_documents}
        document_number = None
        if len(bound_numbers) == 1:
            document_number = next(iter(bound_numbers))
        elif not bound_numbers and len({item["number"] for item in local_documents}) == 1:
            document_number = local_documents[0]["number"]
        ref = {
            "document_number": document_number,
            "path": path,
            "source_span": _span(question, start, end),
        }
        refs.append(ref)
        scoped.append((local_start, local_end, local_documents))
        if len(bound_numbers) > 1 or (
            document_number is None and len({item["number"] for item in local_documents}) > 1
        ):
            unresolved.append(
                {
                    "field": "document_number",
                    "reason": "AMBIGUOUS_PROVISION_SCOPE",
                    "candidates": sorted({item["number"] for item in local_documents}),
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


def _question_facts(question: str) -> tuple[list[dict], set[tuple[int, int]], list[dict]]:
    facts: list[dict] = []
    event_date_spans: set[tuple[int, int]] = set()
    unresolved: list[dict] = []
    parts = _sentence_parts(question)
    for fact_type, pattern in _EVENT_PATTERNS:
        for match in pattern.finditer(question):
            date_match = match.span("date")
            clause_start = next(
                (start for start, end, _ in parts if start <= match.start() < end),
                0,
            )
            preceding = question[clause_start : match.start()]
            event_span = _span(question, match.start(), match.end())
            date_span = _span(question, *date_match)
            if _CONDITIONAL_EVENT_RE.search(preceding) or _NEGATED_EVENT_RE.search(preceding):
                event_date_spans.add(date_match)
                unresolved.append(
                    {
                        "field": "case_fact",
                        "type": fact_type,
                        "reason": (
                            "CONDITIONAL_EVENT_DATE"
                            if _CONDITIONAL_EVENT_RE.search(preceding)
                            else "NEGATED_EVENT_DATE"
                        ),
                        "source_span": event_span,
                        "date_source_span": date_span,
                    }
                )
                continue
            before_date = question[match.start("date") - 15 : match.start("date")]
            if (
                re.search(r"\btại\s+ngày\s+$", before_date, re.IGNORECASE)
                and _PROCEDURE_AS_OF_RE.search(preceding)
                and not _EVENT_ACTOR_PREFIX_RE.search(preceding)
            ):
                continue
            event_date_spans.add(date_match)
            parsed = _question_date(match.group("date"))
            if parsed is None:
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
                    "type": fact_type,
                    "value": parsed,
                    "source": "question",
                    "source_span": event_span,
                    "date_source_span": date_span,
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
    prefix_fact_ids = {
        fact["case_fact_id"]
        for fact in facts
        if fact.get("source") == "question"
        and any(
            end <= first_start
            and start <= fact.get("source_span", {}).get("start", -1)
            and fact.get("source_span", {}).get("end", -1) <= end
            for start, end in context_parts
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
            issue_unresolved.append(
                {"issue_id": issue_id, "field": "legal_as_of", "reason": "MISSING_LEGAL_TIME"}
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
) -> dict:
    """Tạo QueryPlan giữ nguyên span của câu hỏi và provenance của input caller."""
    if not isinstance(question, str) or not question.strip():
        raise QueryCompilationError("question phải là chuỗi không rỗng")
    request_as_of = (
        _strict_iso_date(legal_as_of, "legal_as_of") if legal_as_of is not None else None
    )
    request_interval = _validate_interval(legal_interval, "legal_interval")
    if request_as_of is not None and request_interval is not None:
        raise QueryCompilationError("legal_as_of và legal_interval loại trừ nhau")

    caller_facts = _validate_case_facts(case_facts)
    document_refs, alias_unresolved = _document_refs(question, document_aliases)
    provision_refs, provision_unresolved = _provision_refs(question, document_refs)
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
            unresolved.append(
                {
                    "field": "legal_interval" if _HISTORY_RE.search(question) else "legal_as_of",
                    "reason": "MISSING_LEGAL_TIME",
                }
            )
        legal_as_of_spans = [item["source_span"] for item in as_of_dates]

    if final_interval is not None or _HISTORY_RE.search(question):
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
        "legal_as_of": final_as_of,
        "legal_as_of_source": time_source if final_as_of is not None else None,
        "legal_as_of_source_spans": legal_as_of_spans,
        "legal_interval": final_interval,
        "case_facts": all_facts,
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
    from labor_law_rag.generation.support import REQUIREMENT_POLICY, requirement_specs

    plan["answer_requirement_policy"] = REQUIREMENT_POLICY
    plan["answer_requirements"] = requirement_specs(plan)
    return plan
