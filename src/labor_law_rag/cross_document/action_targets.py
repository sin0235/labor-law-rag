"""Phân giải đích văn bản theo hướng thận trọng cho ứng viên hành vi lập pháp."""

from __future__ import annotations

import argparse
import json
import os
import re
import tempfile
import unicodedata
import uuid
from collections import defaultdict
from datetime import UTC, date, datetime
from pathlib import Path

from labor_law_rag.ingestion.acquire import load_catalog
from labor_law_rag.parsing import source_text
from labor_law_rag.parsing.structure import _HtmlElements
from labor_law_rag.parsing.vbpl import _sha256, _stable_id, _write_line


class ActionTargetError(ValueError):
    """Ứng viên hành vi hoặc bản ghi định danh chưa phải đầu ra đã xác minh khớp danh mục."""


_DOCUMENT_NUMBER = re.compile(
    r"(?<![\w/])(?:"
    r"\d{1,4}/\d{2,4}/[A-ZĐ](?:(?:[A-ZĐ0-9/]|-[ \t]*)*[A-ZĐ0-9])?"
    r"|\d{1,4}/(?:CP|HĐBT|TTg|QĐ|QĐ-TTg|NQ-TVQH|TT-[A-ZĐ-]+|[A-ZĐ-]+-(?:TT|QĐ))"
    r"|\d{1,4}-[A-ZĐ-]+/(?:TT|QĐ)"
    r"|KHÔNG\s+SỐ"
    r")(?![\w/-])",
    re.IGNORECASE,
)
_DOCUMENT_NUMBER_ALIASES = {
    "198/CP": "198-CP",
    "06/LĐ-TBXH-TT": "06/TT-LĐTBXH",
    "12/2001/BLĐTBXH-TT": "12/2001/TT-BLĐTBXH",
    "47/2015/TT-BLĐTXH": "47/2015/TT-BLĐTBXH",
}
_OFFICIAL_SOURCE_NUMBER_TYPO_ALIASES = {
    "49/2019/QH14": "45/2019/QH14",
}
_TITLE_NUMBER_ALIASES = {
    (
        "19/2008/TT-BLĐTBXH",
        "03/2007/TT-LLĐTBXH",
    ): "03/2007/TT-BLĐTBXH",
    (
        "35/2002/QH10",
        "Bộ luật Lao động",
    ): "KHÔNG SỐ",
    (
        "44/2009/QH12",
        "Luật Giáo dục",
    ): "38/2005/QH11",
    (
        "46/2014/QH13",
        "Luật bảo hiểm y tế",
    ): "25/2008/QH12",
    (
        "48/2014/QH13",
        "Luật Giao thông đường thủy nội địa",
    ): "23/2004/QH11",
}
_PASSIVE_HISTORY = re.compile(
    r"\((?:đã\s+)?được\s+(?:sửa\s+đổi(?:,\s*bổ\s+sung)?|bổ\s+sung|thay\s+thế|bãi\s+bỏ)[^)]*\)"
    r"|(?:đã\s+)?được\s+(?:sửa\s+đổi(?:,\s*bổ\s+sung)?|bổ\s+sung|thay\s+thế|bãi\s+bỏ)\s+"
    r"[^.;:]{0,80}\b(?:theo|tại|bởi)\b[^.;:]{0,240}",
    re.IGNORECASE,
)
_NEW_CONTENT = re.compile(r"\b(?:như\s+sau|thành)\b", re.IGNORECASE)
_CONJOINED_DOCUMENT = re.compile(
    r"(?:,|\bvà)\s+(?:(?:Điều|Khoản|Điểm)\s+[^.;:]{1,80}\s+(?:của|tại)\s+)?"
    r"(?:Thông\s+tư|Nghị\s+định|Quyết\s+định|Luật|Bộ\s+luật)\s+số\s*$",
    re.IGNORECASE,
)
_ISSUE_DATE_AFTER_NUMBER = re.compile(
    r"^\s*,?\s*ngày\s+(\d{1,2})(?:\s+tháng\s+|[/.-])(\d{1,2})(?:\s+năm\s+|[/.-])(\d{4})",
    re.IGNORECASE,
)
_DOCUMENT_TYPE_MENTION = re.compile(
    r"\b(?:thông\s+tư\s+liên\s+tịch|văn\s+bản\s+hợp\s+nhất|bộ\s+luật|nghị\s+quyết|"
    r"nghị\s+định|thông\s+tư|quyết\s+định|pháp\s+lệnh|chỉ\s+thị|luật)\b"
)


def _utc_now() -> str:
    return datetime.now(UTC).isoformat()


def _normalized_number(value: object) -> str | None:
    if not isinstance(value, str):
        return None
    value = " ".join(unicodedata.normalize("NFKC", value).split())
    value = re.sub(r"\s*([/-])\s*", r"\1", value)
    return value.upper() or None


def _run(path: Path, label: str) -> dict:
    try:
        run = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as error:
        raise ActionTargetError(f"invalid {label} run: {path}") from error
    if not isinstance(run, dict):
        raise ActionTargetError(f"invalid {label} run: {path}")
    return run


def _verified_file(run: dict, path: Path, catalog_sha256: str, label: str) -> None:
    expected_sha256 = run.get("output_sha256", {}).get(path.name)
    if (
        run.get("status") != "SUCCEEDED"
        or run.get("catalog_sha256") != catalog_sha256
        or not isinstance(expected_sha256, str)
        or not path.is_file()
        or _sha256(path) != expected_sha256
    ):
        raise ActionTargetError(f"{label} is not a verified catalog-matching output")


def _normalized_text(value: object) -> str:
    if not isinstance(value, str):
        return ""
    value = unicodedata.normalize("NFKC", value).casefold()
    return " ".join(
        "".join(character if character.isalnum() else " " for character in value).split()
    )


def _document_numbers(
    path: Path,
) -> tuple[dict[str, list[str]], dict[str, str | None], dict[str, dict]]:
    numbers: dict[str, set[str]] = defaultdict(set)
    issue_dates = {}
    documents = {}
    with path.open(encoding="utf-8") as file:
        for line_number, line in enumerate(file, 1):
            try:
                document = json.loads(line)
            except json.JSONDecodeError as error:
                raise ActionTargetError(f"invalid identity JSON at {path}:{line_number}") from error
            number = _normalized_number(document.get("number_normalized"))
            document_id = document.get("document_id")
            if not isinstance(document, dict) or not isinstance(document_id, str):
                raise ActionTargetError(f"invalid identity document at {path}:{line_number}")
            if number:
                numbers[number].add(document_id)
            issue_dates[document_id] = document.get("issue_date")
            documents[document_id] = document
    return {number: sorted(ids) for number, ids in numbers.items()}, issue_dates, documents


def _modification_relations(path: Path) -> dict[str, dict[str, list[str]]]:
    relations: dict[str, dict[str, set[str]]] = defaultdict(lambda: defaultdict(set))
    with path.open(encoding="utf-8") as file:
        for line_number, line in enumerate(file, 1):
            try:
                relation = json.loads(line)
            except json.JSONDecodeError as error:
                raise ActionTargetError(
                    f"invalid relation candidate JSON at {path}:{line_number}"
                ) from error
            if not isinstance(relation, dict):
                raise ActionTargetError(f"invalid relation candidate at {path}:{line_number}")
            source_id = relation.get("source_document_id")
            target_id = relation.get("target_document_id")
            assertion_id = relation.get("assertion_id")
            if not isinstance(source_id, str):
                raise ActionTargetError(f"invalid relation candidate at {path}:{line_number}")
            if (
                relation.get("relation_type_raw") == 10
                and relation.get("endpoint_resolution_status") == "RESOLVED_EXTERNAL_ALIAS"
                and isinstance(target_id, str)
                and isinstance(assertion_id, str)
            ):
                relations[source_id][target_id].add(assertion_id)
    return {
        source_id: {
            target_id: sorted(assertion_ids) for target_id, assertion_ids in sorted(targets.items())
        }
        for source_id, targets in relations.items()
    }


def _source_issue_date(context: str, number_end: int) -> str | None:
    match = _ISSUE_DATE_AFTER_NUMBER.match(context[number_end : number_end + 80])
    if not match:
        return None
    day, month, year = map(int, match.groups())
    try:
        return date(year, month, day).isoformat()
    except ValueError:
        return None


def _identity_anchor_matches(
    context: str,
    number_start: int,
    number_end: int,
    document_ids: list[str],
    documents: dict[str, dict],
) -> tuple[list[str], str | None]:
    """Chỉ phân giải khi issuer, tiêu đề hoặc loại trong nguồn chọn đúng một định danh."""

    suffix = _normalized_text(context[number_end : number_end + 240])
    normalized_context = _normalized_text(context)
    title_matches = [
        document_id
        for document_id in document_ids
        if (title := _normalized_text(documents.get(document_id, {}).get("title")))
        and title in normalized_context
    ]
    if len(title_matches) == 1:
        return title_matches, "EXACT_NUMBER_AND_SOURCE_TITLE"

    local_suffix = re.split(
        r";|\b(?:Nghị\s+định|Thông\s+tư|Luật|Bộ\s+luật|Quyết\s+định)\s+số\b",
        context[number_end:],
        maxsplit=1,
        flags=re.IGNORECASE,
    )[0]
    title_matches = []
    for document_id in document_ids:
        document = documents.get(document_id, {})
        number = _normalized_text(document.get("number_normalized"))
        title = _normalized_text(document.get("title"))
        if not number or not title or number not in title:
            continue
        description = title.split(number, 1)[1].strip()
        if len(description) >= 30 and description in _normalized_text(local_suffix):
            title_matches.append(document_id)
    if len(title_matches) == 1:
        return title_matches, "EXACT_NUMBER_AND_SOURCE_TITLE"

    issuer_matches = [
        document_id
        for document_id in document_ids
        if (issuer := _normalized_text(documents.get(document_id, {}).get("issuer_name_raw")))
        and issuer in suffix
    ]
    if len(issuer_matches) == 1:
        return issuer_matches, "EXACT_NUMBER_AND_SOURCE_ISSUER"

    prefix = _normalized_text(context[max(0, number_start - 240) : number_start])
    mentions = list(_DOCUMENT_TYPE_MENTION.finditer(prefix))
    if not mentions:
        return document_ids, None
    source_type = mentions[-1].group()
    type_matches = [
        document_id
        for document_id in document_ids
        if _normalized_text(documents.get(document_id, {}).get("type_raw")) == source_type
    ]
    if len(type_matches) == 1:
        return type_matches, "EXACT_NUMBER_AND_SOURCE_DOCUMENT_TYPE"
    return document_ids, None


def _reference_identity_date_matches(text: str, start: int, end: int, target: dict | None) -> bool:
    """Không bind văn bản trùng số khác ngày; chỉ dung sai ngày cùng năm có toàn tiêu đề."""
    source_date = _source_issue_date(text, end)
    target_date = (target or {}).get("issue_date")
    if target is None or not source_date or not target_date or source_date == target_date:
        return True
    if source_date[:4] != target_date[:4]:
        return False
    _, basis = _identity_anchor_matches(text, start, end, ["target"], {"target": target})
    return basis == "EXACT_NUMBER_AND_SOURCE_TITLE"


def _matches(
    context: str,
    numbers: dict[str, list[str]],
    issue_dates: dict[str, str | None],
    documents: dict[str, dict],
    action_type: str,
    *,
    document_list_operation: bool = False,
) -> list[dict]:
    matches = []
    direct_context = _PASSIVE_HISTORY.sub("", context)
    if action_type in {"ADD", "AMEND"}:
        direct_context = _NEW_CONTENT.split(direct_context, maxsplit=1)[0]
    number_matches = list(_DOCUMENT_NUMBER.finditer(direct_context))
    if (
        action_type == "REPEAL"
        and not document_list_operation
        and re.search(r"\bhết\s+hiệu\s+lực\b", direct_context, re.IGNORECASE)
    ):
        from labor_law_rag.cross_document.domain_relations import _relation_context_kind

        number_matches = [
            match
            for match in number_matches
            if _relation_context_kind(direct_context, match.start(), match.end())[0] == "REPEALS"
        ]
    if action_type in {"ADD", "AMEND", "REPEAL", "REPLACE"} and number_matches:
        text_replacement = action_type == "REPLACE" and bool(
            re.match(r"thay\s+thế\s+(?:cụm\s+)?từ\b", direct_context, re.IGNORECASE)
        )
        number_matches = [number_matches[0]] + [
            match
            for match in number_matches[1:]
            if _CONJOINED_DOCUMENT.search(
                direct_context[max(0, match.start() - 80) : match.start()]
            )
            or (
                text_replacement
                and ";" in direct_context[: match.start()]
                and not _DOCUMENT_NUMBER.search(
                    direct_context[direct_context.rfind(";", 0, match.start()) + 1 : match.start()]
                )
                and re.match(
                    r"\s*(?:điểm|khoản|điều|các\s+điều)\s+[^;]{0,260}\s+của\s+"
                    + _DOCUMENT_TYPE_MENTION.pattern
                    + r"[^;]*\bsố\s*$",
                    direct_context[direct_context.rfind(";", 0, match.start()) + 1 : match.start()],
                    re.IGNORECASE,
                )
            )
            or (
                document_list_operation
                and re.search(
                    r";\s+" + _DOCUMENT_TYPE_MENTION.pattern + r"\s+số\s*$",
                    direct_context[max(0, match.start() - 80) : match.start()],
                    re.IGNORECASE,
                )
            )
        ]
    for number_match in number_matches:
        raw = number_match.group()
        if any(item["number_raw"] == raw for item in matches):
            continue
        normalized = _normalized_number(raw)
        canonical = _DOCUMENT_NUMBER_ALIASES.get(normalized or "", normalized)
        typo_corrected = False
        if (
            canonical not in numbers
            and canonical in _OFFICIAL_SOURCE_NUMBER_TYPO_ALIASES
            and "bộ luật lao động" in _normalized_text(direct_context)
            and _OFFICIAL_SOURCE_NUMBER_TYPO_ALIASES[canonical] in numbers
        ):
            canonical = _OFFICIAL_SOURCE_NUMBER_TYPO_ALIASES[canonical]
            typo_corrected = True
        document_ids = numbers.get(canonical or "", [])
        source_issue_date = _source_issue_date(direct_context, number_match.end())
        conflicting_ids = [
            document_id
            for document_id in document_ids
            if source_issue_date
            and issue_dates.get(document_id)
            and issue_dates[document_id] != source_issue_date
        ]
        date_conflicting_ids = list(conflicting_ids)
        identity_basis = None
        if conflicting_ids:
            anchored, basis = _identity_anchor_matches(
                direct_context, number_match.start(), number_match.end(), conflicting_ids, documents
            )
            anchored_date = issue_dates.get(anchored[0]) if len(anchored) == 1 else None
            if (
                basis == "EXACT_NUMBER_AND_SOURCE_TITLE"
                and anchored_date
                and source_issue_date
                and anchored_date[:4] == source_issue_date[:4]
            ):
                # Giữ mâu thuẫn ngày trích dẫn, nhưng số/năm và toàn tiêu đề xác định đúng đích.
                conflicting_ids = [
                    document_id for document_id in conflicting_ids if document_id not in anchored
                ]
                identity_basis = basis
        document_ids = [
            document_id for document_id in document_ids if document_id not in conflicting_ids
        ]
        date_matches = [
            document_id
            for document_id in document_ids
            if source_issue_date and issue_dates.get(document_id) == source_issue_date
        ]
        if len(date_matches) == 1:
            document_ids = date_matches
        if len(document_ids) > 1:
            document_ids, identity_basis = _identity_anchor_matches(
                direct_context,
                number_match.start(),
                number_match.end(),
                document_ids,
                documents,
            )
        matches.append(
            {
                "number_raw": raw,
                "number_normalized": normalized,
                "canonical_number_normalized": canonical,
                "candidate_document_ids": document_ids,
                "source_issue_date": source_issue_date,
                **(
                    {"conflicting_issue_date_document_ids": date_conflicting_ids}
                    if date_conflicting_ids
                    else {}
                ),
                "match_basis": (
                    "OFFICIAL_SOURCE_NUMBER_TYPO_CORRECTION"
                    if typo_corrected
                    else "EXACT_NUMBER_AND_SOURCE_ISSUE_DATE"
                    if len(date_matches) == 1
                    else identity_basis
                    if identity_basis is not None
                    else "EXACT_NUMBER"
                ),
                "match_status": (
                    "CANDIDATE_UNIQUE_EXACT_NUMBER"
                    if len(document_ids) == 1
                    else "AMBIGUOUS_EXACT_NUMBER"
                    if document_ids
                    else "NO_SNAPSHOT_DOCUMENT_NUMBER"
                ),
            }
        )
    return matches


def _asserting_title_matches(
    action: dict,
    numbers: dict[str, list[str]],
    issue_dates: dict[str, str | None],
    documents: dict[str, dict],
) -> tuple[list[dict], dict | None]:
    if action.get("action_type") not in {"ADD", "AMEND"}:
        return [], None
    asserting_id = action.get("asserting_document_id")
    asserting = documents.get(asserting_id, {}) if isinstance(asserting_id, str) else {}
    title = asserting.get("title")
    if not isinstance(title, str) or not re.search(
        r"\b(?:sửa\s+đổi|bổ\s+sung|thay\s+thế|bãi\s+bỏ|đính\s+chính)\b",
        title,
        re.IGNORECASE,
    ):
        return [], None
    if not asserting.get("artifact_id") or not asserting.get("artifact_locator"):
        return [], None
    context = title
    for source_number in (asserting.get("number_raw"), asserting.get("number_normalized")):
        if isinstance(source_number, str) and source_number:
            context = re.sub(re.escape(source_number), " ", context, flags=re.IGNORECASE)
    source_number = _normalized_number(asserting.get("number_normalized"))
    for (asserting_number, observed_number), canonical_number in _TITLE_NUMBER_ALIASES.items():
        if source_number == asserting_number:
            context = re.sub(
                re.escape(observed_number), canonical_number, context, flags=re.IGNORECASE
            )
    matches = [
        match
        for match in _matches(
            context, numbers, issue_dates, documents, str(action.get("action_type") or "")
        )
        if match["candidate_document_ids"]
        and match["number_normalized"] != _normalized_number(asserting.get("number_normalized"))
    ]
    if not matches:
        return [], None
    evidence = {
        "kind": "ASSERTING_DOCUMENT_TITLE",
        "document_id": asserting_id,
        "document_candidate_id": asserting.get("document_candidate_id"),
        "artifact_id": asserting.get("artifact_id"),
        "artifact_locator": asserting.get("artifact_locator"),
        "text": title,
        "normalized_text": context,
        "number_matches": matches,
    }
    return matches, evidence


def _document_name(document: dict) -> str:
    """Tên luật độc lập, không lấy tên luật sửa đổi làm tên luật gốc."""
    title = re.sub(r"\bsỹ\b", "sĩ", _normalized_text(document.get("title")))
    title = re.split(r"\s+số\s+", title, maxsplit=1)[0]
    if not re.match(r"^(?:bộ luật|luật)\s+", title) or re.search(
        r"\bsửa đổi|\bbổ sung|\bthay thế|\bbãi bỏ|\bsửađổi", title
    ):
        return ""
    return title


def _named_preamble_target(action: dict, documents: dict, preamble: list[dict]) -> dict | None:
    """Gắn tên đích cục bộ với số/ngày trong câu tuyên bố sửa đổi ở đầu nguồn."""
    names = defaultdict(list)
    for document_id, document in documents.items():
        if document_id != action.get("asserting_document_id") and (
            name := _document_name(document)
        ):
            names[name].append(document_id)
    bindings, ambiguous_names = {}, set()
    for span in preamble:
        text = " ".join(unicodedata.normalize("NFKC", span["text"]).casefold().split())
        text = re.sub(r"\bsỹ\b", "sĩ", text)
        if not re.match(r"^(?:quốc hội ban hành|luật này|bộ luật này)\b", text) or not re.search(
            r"\bsửa\s*đổi|\bbổ sung|\bthay thế|\bbãi bỏ", text
        ):
            continue
        for name, ids in names.items():
            pattern = r"[\W_]+".join(map(re.escape, name.split()))
            for mention in re.finditer(rf"(?<!\w){pattern}(?!\w)", text):
                tail = text[mention.end() :]
                # Số/ngày phải đứng cùng tham chiếu, không mượn từ luật tiếp theo.
                tail = re.split(r";|\b(?:bộ luật|luật)\s+", tail, maxsplit=1)[0][:240]
                number_match = _DOCUMENT_NUMBER.match(re.sub(r"^\s+số\s*", "", tail))
                raw_number = _normalized_number(number_match.group()) if number_match else None
                date_match = re.search(
                    r"\bngày\s*(\d{1,2})\s*tháng\s*(\d{1,2})\s*năm\s*(\d{4})\b", tail
                )
                source_date = None
                if date_match:
                    try:
                        source_date = date(
                            int(date_match[3]), int(date_match[2]), int(date_match[1])
                        ).isoformat()
                    except ValueError:
                        continue
                selected = [
                    doc_id
                    for doc_id in ids
                    if (
                        not raw_number
                        or _normalized_number(documents[doc_id].get("number_normalized"))
                        == raw_number
                    )
                    and (not source_date or documents[doc_id].get("issue_date") == source_date)
                ]
                if len(selected) != 1 or not (raw_number or source_date):
                    continue
                doc_id = selected[0]
                if name in ambiguous_names:
                    continue
                if name in bindings and bindings[name]["target_document_id"] != doc_id:
                    del bindings[name]
                    ambiguous_names.add(name)
                    continue
                bindings[name] = {
                    **span,
                    "target_document_id": doc_id,
                    "target_name": name,
                    "target_number": documents[doc_id].get("number_normalized"),
                    "target_issue_date": documents[doc_id].get("issue_date"),
                    "binding_basis": "EXACT_NAME_AND_SOURCE_NUMBER"
                    if raw_number
                    else "EXACT_NAME_AND_SOURCE_ISSUE_DATE",
                }
    if not bindings:
        return None
    contexts = [
        ("ACTION_CONTEXT", action.get("source_context") or ""),
        ("ASSERTING_HEADING", action.get("asserting_heading_text") or ""),
    ]
    contexts += [
        ("ANCESTOR_HEADING", row.get("heading_text") or "")
        for row in reversed(action.get("ancestor_context") or [])
    ]
    for kind, context in contexts:
        text = _normalized_text(_NEW_CONTENT.split(context, maxsplit=1)[0])
        text = re.sub(r"\bsỹ\b", "sĩ", text)
        mentions = list(_DOCUMENT_TYPE_MENTION.finditer(text))
        if not mentions:
            continue
        # Dẫn luật khác cục bộ không được nhận đích mặc định từ preamble.
        found = [name for name in bindings if re.search(rf"(?<!\w){re.escape(name)}(?!\w)", text)]
        if len(found) != 1:
            return None
        return bindings[found[0]] | {"scope_context_kind": kind, "scope_context": context}
    if len(bindings) == 1:
        binding = next(iter(bindings.values()))
        direct = _PASSIVE_HISTORY.sub("", binding["text"])
        if ambiguous_names or len(_DOCUMENT_NUMBER.findall(direct)) > 1:
            return None
        return binding | {
            "scope_context_kind": "DOCUMENT_AMENDMENT_DECLARATION",
            "scope_context": "",
        }
    return None


def _source_preamble(document: dict, records: dict, cache: dict) -> list[dict]:
    """Đọc câu dẫn từ raw đã khóa hash; không truy cập mạng."""
    artifact_id = document.get("artifact_id")
    if artifact_id in cache:
        return cache[artifact_id]
    record = records.get(artifact_id)
    if not record:
        return []
    path = Path(record["storage_path"])
    if record.get("quality_status") != "PASSED" or _sha256(path) != record["sha256"]:
        raise ActionTargetError("named target raw source checksum mismatch")
    if path.suffix == ".pdf":
        lines, _ = source_text.extract_pdf_lines(path, expected_sha256=record["sha256"])
        selected = []
        for line in lines:
            text = line["text"]
            if re.match(r"^\s*(?:Điều|Chương|Mục)\s+(?:\d|[IVX])", text, re.IGNORECASE):
                break
            if selected or re.match(
                r"^\s*(?:Quốc hội ban hành|Luật này|Bộ luật này)\b", text, re.IGNORECASE
            ):
                selected.append(
                    {"locator": source_text.pdf_locator(line["page"], line["line"]), "text": text}
                )
        cache[artifact_id] = (
            [
                {
                    "artifact_id": artifact_id,
                    "artifact_sha256": record["sha256"],
                    "artifact_locator": selected[0]["locator"],
                    "text": "\n".join(row["text"] for row in selected),
                    "source_segments": selected,
                }
            ]
            if selected
            else []
        )
        return cache[artifact_id]
    if path.suffix != ".json":
        return []
    data = json.loads(path.read_text(encoding="utf-8")).get("data")
    if not isinstance(data, dict) or str(data.get("id")) != document.get("external_id"):
        raise ActionTargetError("named target source identity mismatch")
    content = (data.get("documentContent") or {}).get("content")
    if not isinstance(content, str):
        return []
    parser = _HtmlElements()
    parser.feed(content)
    parser.close()
    spans = []
    for element in parser.elements:
        if re.match(
            r"^\s*(?:Điều|Chương|Mục)\s+(?:\d|[IVX])", element["text"], re.IGNORECASE
        ) or element["classes"] & {
            "prov-article",
            "prov-chapter",
            "prov-section",
            "prov-clause",
            "prov-point",
        }:
            break
        spans.append(
            {
                "artifact_id": artifact_id,
                "artifact_sha256": record["sha256"],
                "artifact_locator": f"$.data.documentContent.content.html_elements[{element['index']}]",
                "text": element["text"],
            }
        )
    cache[artifact_id] = spans
    return spans


def _action_preamble(action: dict, documents: dict, records: dict, cache: dict) -> list[dict]:
    """Khi HTML không có toàn văn, dùng bản companion của đúng Action nguồn."""
    document = documents.get(action.get("asserting_document_id"), {})
    spans = _source_preamble(document, records, cache)
    if not spans and action.get("artifact_id") != document.get("artifact_id"):
        spans = _source_preamble(
            document | {"artifact_id": action.get("artifact_id")}, records, cache
        )
    return spans


def resolve_action_targets(
    catalog_path: str | Path,
    legal_candidates_dir: str | Path,
    identity_dir: str | Path,
    output_dir: str | Path,
    relations_dir: str | Path | None = None,
) -> dict:
    """Ghi ứng viên đích bằng số hiệu, ngày và điểm neo định danh trực tiếp trong nguồn."""

    catalog, catalog_sha256 = load_catalog(catalog_path)
    legal_candidates_dir = Path(legal_candidates_dir)
    identity_dir = Path(identity_dir)
    actions_path = legal_candidates_dir / "legislative_action_candidates.jsonl"
    legal_run = _run(legal_candidates_dir / "run.json", "legal candidates")
    _verified_file(legal_run, actions_path, catalog_sha256, "action candidates")
    documents_path = identity_dir / "documents.jsonl"
    identity_run = _run(identity_dir / "run.json", "identity")
    _verified_file(identity_run, documents_path, catalog_sha256, "identity documents")
    numbers, issue_dates, documents = _document_numbers(documents_path)
    records, preamble_cache = {}, {}
    if structure_dir := legal_run.get("structure_dir"):
        structure_run = _run(Path(structure_dir) / "run.json", "structure")
        if structure_run.get("catalog_sha256") != catalog_sha256:
            raise ActionTargetError("named target structure catalog mismatch")
        manifest_path = Path(structure_run["manifest_path"])
        if _sha256(manifest_path) != structure_run["manifest_sha256"]:
            raise ActionTargetError("named target source manifest checksum mismatch")
        records = {r["artifact_id"]: r for r in json.loads(manifest_path.read_text())["artifacts"]}
    modification_relations = {}
    relations_run = None
    relations_path = None
    if relations_dir is not None:
        relations_dir = Path(relations_dir)
        relations_path = relations_dir / "document_relation_candidates.jsonl"
        relations_run = _run(relations_dir / "run.json", "relation candidates")
        _verified_file(
            relations_run,
            relations_path,
            catalog_sha256,
            "relation candidates",
        )
        modification_relations = _modification_relations(relations_path)

    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    output_path = output_dir / "action_target_candidates.jsonl"
    counts = {
        "action_candidates": 0,
        "no_exact_document_number": 0,
        "no_snapshot_document_number": 0,
        "unique_exact_number": 0,
        "unique_official_modification_relation": 0,
        "ambiguous_exact_number": 0,
        "multiple_unique_exact_numbers": 0,
    }
    started_at = _utc_now()
    action_targets_run_id = str(uuid.uuid4())
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=output_dir, delete=False) as file:
        temporary_path = Path(file.name)
        try:
            with actions_path.open(encoding="utf-8") as actions:
                for line_number, line in enumerate(actions, 1):
                    try:
                        action = json.loads(line)
                    except json.JSONDecodeError as error:
                        raise ActionTargetError(
                            f"invalid action candidate JSON at {actions_path}:{line_number}"
                        ) from error
                    action_id = action.get("action_candidate_id")
                    context = action.get("source_context")
                    ancestor_context = action.get("ancestor_context", [])
                    if (
                        not isinstance(action, dict)
                        or not isinstance(action_id, str)
                        or not isinstance(context, str)
                        or not isinstance(ancestor_context, list)
                        or not all(
                            isinstance(item, dict) and isinstance(item.get("heading_text"), str)
                            for item in ancestor_context
                        )
                    ):
                        raise ActionTargetError(
                            f"invalid action candidate at {actions_path}:{line_number}"
                        )
                    contexts = [
                        context,
                        str(action.get("asserting_heading_text") or ""),
                        *(item["heading_text"] for item in ancestor_context[::-1]),
                    ]
                    match_groups = [
                        found
                        for candidate_context in contexts
                        if candidate_context
                        and (
                            found := _matches(
                                candidate_context,
                                numbers,
                                issue_dates,
                                documents,
                                str(action.get("action_type") or ""),
                                document_list_operation=action.get("document_list_operation")
                                is True
                                and candidate_context == context,
                            )
                        )
                    ]
                    matches = match_groups[0] if match_groups else []
                    title_evidence = None
                    if not matches:
                        matches, title_evidence = _asserting_title_matches(
                            action, numbers, issue_dates, documents
                        )
                    direct_numbers = {match["number_normalized"] for match in matches}
                    if any(match["match_status"] == "AMBIGUOUS_EXACT_NUMBER" for match in matches):
                        matches = next(
                            (
                                found
                                for found in match_groups[1:]
                                if {match["number_normalized"] for match in found} == direct_numbers
                                and all(
                                    match["match_status"] != "AMBIGUOUS_EXACT_NUMBER"
                                    for match in found
                                )
                            ),
                            matches,
                        )
                    candidate_ids = sorted(
                        {
                            document_id
                            for match in matches
                            for document_id in match["candidate_document_ids"]
                        }
                    )
                    named_evidence = None
                    if not matches or any(
                        m["match_status"] == "AMBIGUOUS_EXACT_NUMBER" for m in matches
                    ):
                        named_evidence = _named_preamble_target(
                            action,
                            documents,
                            _action_preamble(action, documents, records, preamble_cache),
                        )
                        if (
                            named_evidence
                            and matches
                            and named_evidence["target_document_id"] not in candidate_ids
                        ):
                            named_evidence = None
                        if named_evidence:
                            candidate_ids = [named_evidence["target_document_id"]]
                            title_evidence = None
                    relation_assertion_ids = []
                    relation_targets = modification_relations.get(
                        str(action.get("asserting_document_id") or ""), {}
                    )
                    if (
                        not matches
                        and not named_evidence
                        and action.get("action_type") in {"ADD", "AMEND"}
                        and len(relation_targets) == 1
                    ):
                        candidate_ids = list(relation_targets)
                        relation_assertion_ids = next(iter(relation_targets.values()))
                    counts["action_candidates"] += 1
                    if named_evidence:
                        status = "CANDIDATE_UNIQUE_NAMED_SOURCE"
                        counts.setdefault("unique_named_source", 0)
                        counts["unique_named_source"] += 1
                    elif relation_assertion_ids:
                        status = "CANDIDATE_UNIQUE_OFFICIAL_MODIFICATION_RELATION"
                        counts["unique_official_modification_relation"] += 1
                    elif not matches:
                        status = "NO_EXACT_DOCUMENT_NUMBER"
                        counts["no_exact_document_number"] += 1
                    elif any(
                        match["match_status"] == "AMBIGUOUS_EXACT_NUMBER" for match in matches
                    ):
                        status = "AMBIGUOUS_EXACT_NUMBER"
                        counts["ambiguous_exact_number"] += 1
                    elif not candidate_ids:
                        status = "NO_SNAPSHOT_DOCUMENT_NUMBER"
                        counts["no_snapshot_document_number"] += 1
                    elif len(candidate_ids) > 1:
                        status = "CANDIDATE_MULTIPLE_UNIQUE_EXACT_NUMBERS"
                        counts["multiple_unique_exact_numbers"] += 1
                    elif len(candidate_ids) == 1:
                        status = "CANDIDATE_UNIQUE_EXACT_NUMBER"
                        counts["unique_exact_number"] += 1
                    else:
                        status = "AMBIGUOUS_EXACT_NUMBER"
                        counts["ambiguous_exact_number"] += 1
                    _write_line(
                        file,
                        {
                            "action_target_candidate_id": _stable_id(
                                "action-target-candidate", action_id
                            ),
                            "action_candidate_id": action_id,
                            "action_type": action.get("action_type"),
                            "asserting_document_id": action.get("asserting_document_id"),
                            "number_matches": matches,
                            "relation_assertion_ids": relation_assertion_ids,
                            "candidate_document_ids": candidate_ids,
                            "target_resolution_status": status,
                            "target_resolution_basis": (
                                "SOURCE_PREAMBLE_NAMED_TARGET"
                                if named_evidence
                                else "ASSERTING_DOCUMENT_TITLE_EXACT_NUMBER"
                                if title_evidence
                                else "OFFICIAL_SOURCE_NUMBER_TYPO_CORRECTION"
                                if any(
                                    match.get("match_basis")
                                    == "OFFICIAL_SOURCE_NUMBER_TYPO_CORRECTION"
                                    for match in matches
                                )
                                else "VBPL_REFERENCE_TYPE_10_UNIQUE_TARGET"
                                if relation_assertion_ids
                                else "SOURCE_OR_ANCESTOR_EXACT_NUMBER"
                                if matches
                                else None
                            ),
                            "target_resolution_evidence": (
                                {
                                    "kind": "SOURCE_PREAMBLE_NAMED_TARGET",
                                    "source_document_id": action["asserting_document_id"],
                                    **named_evidence,
                                }
                                if named_evidence
                                else title_evidence
                            ),
                            "verification_status": "CANDIDATE",
                        },
                    )
        except BaseException:
            temporary_path.unlink(missing_ok=True)
            raise
        file.flush()
        os.fsync(file.fileno())
    temporary_path.replace(output_path)
    run = {
        "schema_version": 1,
        "action_targets_run_id": action_targets_run_id,
        "snapshot_cutoff": catalog["snapshot_cutoff"],
        "catalog_path": Path(catalog_path).as_posix(),
        "catalog_sha256": catalog_sha256,
        "legal_candidates_dir": legal_candidates_dir.as_posix(),
        "identity_dir": identity_dir.as_posix(),
        "input_action_candidates_sha256": legal_run["output_sha256"][actions_path.name],
        "input_identity_documents_sha256": identity_run["output_sha256"][documents_path.name],
        "relations_dir": Path(relations_dir).as_posix() if relations_dir is not None else None,
        "input_relation_candidates_sha256": (
            relations_run["output_sha256"][relations_path.name]
            if relations_run is not None and relations_path is not None
            else None
        ),
        "started_at": started_at,
        "ended_at": _utc_now(),
        "status": "SUCCEEDED",
        "counts": counts,
        "output_sha256": {output_path.name: _sha256(output_path)},
    }
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=output_dir, delete=False) as file:
        json.dump(run, file, ensure_ascii=False, indent=2)
        file.write("\n")
        file.flush()
        os.fsync(file.fileno())
        temporary_run = Path(file.name)
    temporary_run.replace(output_dir / "run.json")
    return run


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("catalog")
    parser.add_argument("legal_candidates_dir")
    parser.add_argument("identity_dir")
    parser.add_argument("output_dir")
    parser.add_argument("--relations-dir")
    args = parser.parse_args(argv)
    try:
        result = resolve_action_targets(
            args.catalog,
            args.legal_candidates_dir,
            args.identity_dir,
            args.output_dir,
            args.relations_dir,
        )
    except (OSError, ValueError) as error:
        parser.exit(1, f"error: {error}\n")
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
