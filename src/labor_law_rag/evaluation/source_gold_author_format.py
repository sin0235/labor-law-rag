"""Schema JSON và prefix decoder cho chú giải source-gold theo lô."""

from __future__ import annotations

import re
from collections.abc import Callable
from datetime import date

_ROLES = (
    "DIRECT_RULE",
    "HISTORICAL_BACKGROUND",
    "TRANSITION",
    "EXCEPTION",
    "GUIDANCE",
    "DEFINITION_SCOPE",
    "CONDITION_EXCEPTION",
    "DETAIL_GUIDANCE",
    "PROCEDURE_BENEFIT",
)
_TEMPORAL_ROLES = ("DIRECT_RULE", "HISTORICAL_BACKGROUND", "TRANSITION")
_QUESTION_SPLIT = re.compile(r"(?<!\d),|,(?!\d)|[;\n]|(?<=[.?!])(?=\s|$)")
_DATE_ANCHOR = re.compile(
    r"(?<!\d)(?:\d{1,2}/\d{1,2}/(?:19|20)\d{2}|\d{1,2}/(?:19|20)\d{2}|"
    r"ngày\s+\d{1,2}\s+tháng\s+\d{1,2}\s+năm\s+(?:19|20)\d{2}|"
    r"tháng\s+\d{1,2}(?:/|\s+năm\s+)(?:19|20)\d{2})(?!\d)",
    re.IGNORECASE,
)


def _string(minimum=1, maximum=None, *, enum=None, pattern=None):
    schema = {"type": "string", "minLength": minimum}
    if maximum is not None:
        schema["maxLength"] = maximum
    if enum is not None:
        schema["enum"] = enum
    if pattern is not None:
        schema["pattern"] = pattern
    return schema


def _object(properties):
    return {
        "type": "object",
        "properties": properties,
        "required": list(properties),
        "additionalProperties": False,
    }


def _array(items, minimum, maximum):
    return {"type": "array", "items": items, "minItems": minimum, "maxItems": maximum}


def _spans(text):
    spans = [text]
    start = 0
    for match in _QUESTION_SPLIT.finditer(text):
        spans.append(text[start : match.start()].strip())
        start = match.end()
    spans.append(text[start:].strip())
    return list(dict.fromkeys(span for span in spans if span and text.count(span) == 1))


def _date_anchors(text):
    anchors = []
    spans = _spans(text)
    for match in _DATE_ANCHOR.finditer(text):
        literal = match.group()
        if text.count(literal) == 1:
            anchors.append(literal)
        elif re.fullmatch(r"\d{1,2}/\d{1,2}/(?:19|20)\d{2}", literal):
            anchors.extend(
                span
                for span in spans
                if literal in span and len(list(_DATE_ANCHOR.finditer(span))) == 1
            )
    return list(dict.fromkeys(anchors))


def _anchor_value(text):
    """Định dạng ngày/tháng được trích nguyên văn; không suy thời điểm pháp lý."""
    match = re.search(r"(?<!\d)(\d{1,2})/(\d{1,2})/((?:19|20)\d{2})(?!\d)", text)
    if not match:
        match = re.search(
            r"ngày\s+(\d{1,2})\s+tháng\s+(\d{1,2})\s+năm\s+((?:19|20)\d{2})", text, re.IGNORECASE
        )
    if match:
        day, month, year = map(int, match.groups())
        return "legal_date", date(year, month, day).isoformat()
    match = re.fullmatch(r"tháng\s+(\d{1,2})(?:/|\s+năm\s+)((?:19|20)\d{2})", text, re.IGNORECASE)
    if not match:
        raise ValueError("Mốc trích không có ngày hoặc tháng được hỗ trợ")
    month, year = map(int, match.groups())
    return "legal_interval", {
        "start": date(year, month, 1).isoformat(),
        "end": date(year + (month == 12), month % 12 + 1, 1).isoformat(),
    }


def annotation_schema(question: str, clause_ids: list[str]) -> dict:
    """Giới hạn nhãn theo câu hỏi gốc và các clause_id đã cung cấp."""
    if not isinstance(question, str) or not question.strip():
        raise ValueError("question phải là chuỗi không rỗng")
    source_gap = _object(
        {
            "status": _string(enum=["SOURCE_GAP"]),
            "reason": _string(maximum=240),
        }
    )
    if not isinstance(clause_ids, list) or any(
        not isinstance(value, str) or not value for value in clause_ids
    ):
        raise ValueError("clause_ids phải là danh sách ID không rỗng")
    if not clause_ids:
        return source_gap

    quote_values = _spans(question)
    short_quotes = [value for value in quote_values if len(value) <= 180] or [question]
    clause_ref = _string(enum=clause_ids)
    basis = _array(clause_ref, 1, 8)
    reference = _object({"clause_id": clause_ref, "role": _string(enum=list(_ROLES))})
    alternative_sets = _array(_array(reference, 1, 8), 1, 3)

    fact_common = {
        "field": _string(maximum=48),
        "basis": basis,
        "rationale": _string(maximum=180),
    }
    present = _object(
        {
            **fact_common,
            "state": _string(enum=["PRESENT"]),
            "question_text": _string(enum=short_quotes),
        }
    )
    missing_branch = _object(
        {
            "value": _string(maximum=100),
            "outcome": _string(maximum=100),
            "basis": basis,
        }
    )
    missing = _object(
        {
            **fact_common,
            "state": _string(enum=["MISSING"]),
            "branches": _array(missing_branch, 2, 3),
        }
    )
    unresolved = [
        _object({**fact_common, "state": _string(enum=[state])})
        for state in ("UNKNOWN", "NOT_REQUIRED")
    ]
    facts = _array({"anyOf": [present, missing, *unresolved]}, 1, 4)

    anchors = []
    for text in _date_anchors(question):
        try:
            field, value = _anchor_value(text)
        except ValueError:
            continue
        anchors.append((text, field, value))
    temporal = {"type": "array", "minItems": 0, "maxItems": 4 if anchors else 0}
    if anchors:
        temporal_common = {
            "candidate_clause_id": clause_ref,
            "role": _string(enum=list(_TEMPORAL_ROLES)),
            "expected": _string(enum=["TRUE", "FALSE", "UNKNOWN"]),
            "basis": basis,
            "rationale": _string(maximum=180),
            "decision_scope": _string(enum=["TEMPORAL_VALIDITY", "CASE_APPLICABILITY"]),
        }
        temporal["items"] = {
            "anyOf": [
                _object(
                    {
                        **temporal_common,
                        "question_date_text": {"const": text},
                        field: {"const": value},
                    }
                )
                for text, field, value in anchors
            ]
        }

    issue = _object(
        {
            "issue_id": _string(enum=[f"i{index}" for index in range(1, 9)]),
            "question_text": _string(enum=quote_values),
            "intent": _string(enum=["RULE_LOOKUP", "CASE_APPLICATION"]),
            "evidence_scope": _string(enum=["RULE_EXPLANATION", "CASE_CONCLUSION"]),
            "alternative_evidence_sets": alternative_sets,
            "fact_requirements": facts,
            "temporal_applicability_gold": temporal,
        }
    )
    annotated = _object(
        {
            "status": _string(enum=["ANNOTATED"]),
            "issue_coverage": _string(enum=["COMPLETE", "PARTIAL"]),
            "issues": _array(issue, 1, 8),
        }
    )
    return {"anyOf": [annotated, source_gap]}


def review_schema(issues: list[dict]) -> dict:
    """Giới hạn review vào issue và MISSING facts thực tế."""
    issue_ids = list(dict.fromkeys(issue["issue_id"] for issue in issues))
    missing = [
        (issue["issue_id"], fact["field"])
        for issue in issues
        for fact in issue.get("fact_requirements", [])
        if fact.get("state") == "MISSING"
    ]
    issue_rows = {"type": "array", "minItems": len(issues), "maxItems": len(issues)}
    if issues:
        issue_rows["items"] = _object(
            {
                "issue_id": _string(enum=issue_ids),
                "supported": {"type": "boolean"},
                "rationale": _string(maximum=180),
            }
        )
    checks = {"type": "array", "minItems": len(missing), "maxItems": len(missing)}
    if missing:
        checks["items"] = _object(
            {
                "issue_id": _string(enum=issue_ids),
                "field": _string(enum=list(dict.fromkeys(field for _, field in missing))),
                "confirmed": {"type": "boolean"},
                "rationale": _string(maximum=180),
            }
        )
    return _object(
        {
            "issues": issue_rows,
            "checks": checks,
            "coverage_confirmed": {"type": "boolean"},
        }
    )


def structured_prefix(
    tokenizer_data, schemas: list[dict], prompt_length: int, eos_token_id: int
) -> Callable:
    """Tạo prefix decoder độc lập cho mỗi phần tử trong batch."""
    import llguidance
    import numpy as np

    if not schemas or not isinstance(prompt_length, int) or prompt_length < 0:
        raise ValueError("Batch schema hoặc prompt_length không hợp lệ")

    matchers = []
    for schema in schemas:
        grammar = llguidance.LLMatcher.grammar_from_json_schema(
            schema, overrides={"whitespace_flexible": False}
        )
        matcher = llguidance.LLMatcher(
            tokenizer_data,
            grammar,
            limits=llguidance.LLParserLimits(verbose_errors=False),
        )
        if matcher.is_error():
            raise ValueError("schema không được decoder hỗ trợ")
        matchers.append(matcher)

    consumed = [prompt_length] * len(matchers)
    previous_lengths = [prompt_length] * len(matchers)
    finished = [False] * len(matchers)

    def prefix(batch_id, input_ids):
        if not isinstance(batch_id, int) or not 0 <= batch_id < len(matchers):
            raise ValueError("batch_id không thuộc schemas")
        if getattr(input_ids, "ndim", None) != 1:
            raise ValueError("input_ids phải là một chuỗi token")
        length = len(input_ids)
        if length < prompt_length or length < previous_lengths[batch_id]:
            raise ValueError("độ dài input_ids bị giảm hoặc ngắn hơn prompt")
        tokens = input_ids[consumed[batch_id] :].tolist()
        matcher = matchers[batch_id]
        if finished[batch_id]:
            if any(token != eos_token_id for token in tokens):
                raise ValueError("token xuất hiện sau khi grammar đã hoàn tất")
            consumed[batch_id] = length
            previous_lengths[batch_id] = length
            return [eos_token_id]

        if not matcher.consume_tokens(tokens):
            raise ValueError("token sinh không khớp grammar")
        consumed[batch_id] = length
        previous_lengths[batch_id] = length
        if matcher.is_error():
            raise ValueError("chuyển trạng thái grammar không hợp lệ")
        if matcher.is_accepting():
            finished[batch_id] = True
            return [eos_token_id]
        allowed = np.frombuffer(matcher.compute_logit_bias(), dtype=np.uint8).nonzero()[0]
        if matcher.is_error() or not len(allowed):
            raise ValueError("decoder không còn token hợp lệ")
        return allowed.tolist()

    return prefix
