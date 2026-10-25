"""Dựng và kiểm chứng bộ dữ liệu đánh giá ALQAC 2022."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
import tempfile
import unicodedata
from collections import defaultdict
from datetime import datetime
from pathlib import Path
from typing import Any

_REVISION = "699e0d080b010672c2231546a2f4b57bb97b308d"
_DATASET_PATH = "additional_data/ALQAC_2022_training_data"
_LAW_ID = "45/2019/QH14"
_FILTER_TERMS = (
    "hợp đồng lao động",
    "chấm dứt hợp đồng",
    "thử việc",
    "sa thải",
    "đơn phương",
    "trợ cấp thôi việc",
    "trợ cấp mất việc",
    "trợ cấp thất nghiệp",
    "bảo hiểm thất nghiệp",
)
_NEAR_DUPLICATE_THRESHOLD = 0.90
_OUTPUT_FILES = (
    "articles.jsonl",
    "units.jsonl",
    "edges.jsonl",
    "reference_ledger.jsonl",
    "queries.jsonl",
    "labels.jsonl",
    "training_candidates.jsonl",
    "dev_queries.jsonl",
    "split_manifest.json",
    "mapping.json",
)
_INSTRUMENT = re.compile(
    r"\b(?:Bộ\s+luật|Luật|Nghị\s+định|Thông\s+tư|Nghị\s+quyết|"
    r"Pháp\s+lệnh|Quyết\s+định)\b",
    re.IGNORECASE,
)
_LAW_NUMBER = re.compile(
    r"(?<![\w/])(?:\d{1,4}/\d{4}/[A-Z][A-Z0-9-]*(?:/[A-Z0-9-]+)?|"
    r"\d{1,4}/[A-Z][A-Z0-9-]+)(?![\w/])",
    re.IGNORECASE,
)
_CITATION = re.compile(r"\bĐiều\s+(\d+[a-zđ]?)\b", re.IGNORECASE)
_CLAUSE_MARKER = re.compile(r"(?m)^[ \t]*(\d+)\.[ \t]+")
_POINT_MARKER = re.compile(r"(?m)^[ \t]*([a-zđ])\)[ \t]+", re.IGNORECASE)
_POINT_ORDER = "abcdđeghiklmnopqrstuvxy"


def _sha256(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def _json_bytes(value: Any) -> bytes:
    return (
        json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n"
    ).encode("utf-8")


def _read_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"Không đọc được JSON nguồn {path.name}: {exc}") from exc


def _write_json(path: Path, value: Any) -> None:
    path.write_bytes(_json_bytes(value))


def _write_jsonl(path: Path, rows: list[dict[str, Any]]) -> None:
    path.write_bytes(b"".join(_json_bytes(row) for row in rows))


def _protocol_path() -> Path:
    return Path(__file__).resolve().parents[3] / "docs/reports/expand/evaluation_protocol.md"


def _source_url(locator: str) -> str:
    return (
        "https://huggingface.co/datasets/nguyenlab/ALQAC/resolve/"
        f"{_REVISION}/{_DATASET_PATH}/{locator}"
    )


def _checked_receipt(source_dir: Path) -> tuple[dict[str, dict[str, Any]], str]:
    receipt_path = source_dir / "receipt.json"
    receipt_bytes = receipt_path.read_bytes()
    receipt = _read_json(receipt_path)
    entries = receipt.get("files") if isinstance(receipt, dict) else None
    if not isinstance(entries, list):
        raise TypeError("receipt.json thiếu danh sách files dạng list.")

    verified: dict[str, dict[str, Any]] = {}
    for locator in ("law.json", "question.json"):
        matches = [
            entry
            for entry in entries
            if isinstance(entry, dict) and entry.get("locator") == locator
        ]
        if len(matches) != 1:
            raise ValueError(f"receipt.json phải có đúng một mục {locator}.")
        entry = matches[0]
        if entry.get("source_url") != _source_url(locator) or entry.get("revision") != _REVISION:
            raise ValueError(f"URL hoặc revision receipt không khớp cho {locator}.")
        if entry.get("http") != 200 or entry.get("status") != "DOWNLOADED_VERIFIED_JSON":
            raise ValueError(f"Receipt {locator} không xác nhận tải JSON thành công.")
        try:
            checked_at = datetime.fromisoformat(str(entry.get("checked_at", "")))
        except ValueError as exc:
            raise ValueError(f"Thời điểm kiểm tra receipt không hợp lệ cho {locator}.") from exc
        if checked_at.tzinfo is None or checked_at.utcoffset() is None:
            raise ValueError(f"Thời điểm receipt {locator} phải có múi giờ.")

        try:
            payload = (source_dir / locator).read_bytes()
        except OSError as exc:
            raise ValueError(f"Thiếu tệp nguồn {locator}: {exc}") from exc
        digest = _sha256(payload)
        if entry.get("bytes") != len(payload):
            raise ValueError(f"Số bytes nguồn {locator} khác receipt.")
        if entry.get("sha256") != digest:
            raise ValueError(f"Checksum SHA-256 nguồn {locator} khác receipt.")
        verified[locator] = {
            "path": locator,
            "locator": locator,
            "source_url": entry["source_url"],
            "revision": entry["revision"],
            "checked_at": entry["checked_at"],
            "bytes": len(payload),
            "sha256": digest,
        }
    return verified, _sha256(receipt_bytes)


def _validate_sources(
    source_dir: Path,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], dict[str, dict[str, Any]], str]:
    sources, receipt_sha256 = _checked_receipt(source_dir)
    laws = _read_json(source_dir / "law.json")
    questions = _read_json(source_dir / "question.json")
    if not isinstance(laws, list) or not isinstance(questions, list):
        raise TypeError("law.json và question.json phải là danh sách.")
    if not laws or not questions:
        raise ValueError("law.json và question.json không được rỗng.")

    law_ids: set[str] = set()
    article_map: dict[tuple[str, str], dict[str, Any]] = {}
    for law_index, law in enumerate(laws):
        if not isinstance(law, dict) or not isinstance(law.get("id"), (str, int)):
            raise TypeError(f"Văn bản tại vị trí {law_index} thiếu id dạng chuỗi hoặc số nguyên.")
        law_id = str(law["id"])
        if law_id in law_ids:
            raise ValueError(f"duplicate law ID / trùng id văn bản: {law_id}.")
        law_ids.add(law_id)
        articles = law.get("articles")
        if not isinstance(articles, list):
            raise TypeError(f"Danh sách Điều của văn bản {law_id} phải là list.")
        local_ids: set[str] = set()
        for article_index, article in enumerate(articles):
            if (
                not isinstance(article, dict)
                or not isinstance(article.get("id"), (str, int))
                or not isinstance(article.get("text"), str)
            ):
                raise TypeError(f"Điều tại {law_id}[{article_index}] thiếu id hoặc text đúng kiểu.")
            article_id = str(article["id"])
            if article_id in local_ids:
                raise ValueError(f"duplicate article ID / trùng Điều: {law_id}::{article_id}.")
            local_ids.add(article_id)
            article_map[(law_id, article_id)] = {
                "law_id": law_id,
                "article_id": article_id,
                "text": article["text"],
                "locator": f"#/{law_index}/articles/{article_index}",
            }

    question_ids: set[str] = set()
    for question_index, question in enumerate(questions):
        if not isinstance(question, dict) or not isinstance(question.get("id"), (str, int)):
            raise TypeError(
                f"Câu hỏi tại vị trí {question_index} thiếu id dạng chuỗi hoặc số nguyên."
            )
        query_id = str(question["id"])
        if query_id in question_ids:
            raise ValueError(f"duplicate question ID / trùng id câu hỏi: {query_id}.")
        question_ids.add(query_id)
        if not isinstance(question.get("text"), str) or not isinstance(question.get("answer"), str):
            raise TypeError(f"Câu hỏi {query_id} thiếu text hoặc answer dạng chuỗi.")
        refs = question.get("relevant_articles")
        if not isinstance(refs, list):
            raise TypeError(f"Nhãn relevant_articles của {query_id} phải là list.")
        seen_refs: set[tuple[str, str]] = set()
        for ref in refs:
            if not isinstance(ref, dict) or "law_id" not in ref or "article_id" not in ref:
                raise ValueError(f"Nhãn Điều tham chiếu của {query_id} không hợp lệ.")
            pair = (str(ref["law_id"]), str(ref["article_id"]))
            if pair in seen_refs:
                raise ValueError(f"duplicate reference / trùng nhãn Điều ở {query_id}: {pair}.")
            seen_refs.add(pair)
            if pair not in article_map:
                raise ValueError(
                    f"Dangling reference / Điều được gán nhãn không tồn tại: {query_id} -> {pair}."
                )
    return laws, questions, sources, receipt_sha256


def _normalise_question(value: str) -> str:
    return " ".join(unicodedata.normalize("NFC", value).casefold().split())


def _char_ngrams(value: str, size: int = 3) -> frozenset[str]:
    compact = " ".join(value.split())
    if len(compact) < size:
        return frozenset({compact}) if compact else frozenset()
    return frozenset(compact[index : index + size] for index in range(len(compact) - size + 1))


def _near_duplicate(
    left: str, right: str, left_grams: frozenset[str], right_grams: frozenset[str]
) -> bool:
    if left == right:
        return True
    shorter, longer = sorted((left, right), key=len)
    if (
        len(shorter) >= 24
        and shorter in longer
        and len(shorter) / len(longer) >= _NEAR_DUPLICATE_THRESHOLD
    ):
        return True
    union = left_grams | right_grams
    return bool(union) and len(left_grams & right_grams) / len(union) >= _NEAR_DUPLICATE_THRESHOLD


class _DisjointSet:
    def __init__(self, values: list[str]) -> None:
        self.parent = {value: value for value in values}

    def find(self, value: str) -> str:
        parent = self.parent[value]
        if parent != value:
            self.parent[value] = self.find(parent)
        return self.parent[value]

    def union(self, left: str, right: str) -> None:
        left_root = self.find(left)
        right_root = self.find(right)
        if left_root != right_root:
            first, second = sorted((left_root, right_root))
            self.parent[second] = first


def _question_components(rows: list[dict[str, Any]]) -> list[list[dict[str, Any]]]:
    ids = [row["query_id"] for row in rows]
    disjoint = _DisjointSet(ids)
    by_article: dict[str, list[str]] = defaultdict(list)
    normalized = {row["query_id"]: row["normalized_question"] for row in rows}
    grams = {query_id: _char_ngrams(text) for query_id, text in normalized.items()}
    for row in rows:
        query_id = row["query_id"]
        for article_key in row["positive_article_keys"]:
            by_article[article_key].append(query_id)
    for members in by_article.values():
        for query_id in members[1:]:
            disjoint.union(members[0], query_id)
    for left_index, left in enumerate(ids):
        for right in ids[left_index + 1 :]:
            if _near_duplicate(normalized[left], normalized[right], grams[left], grams[right]):
                disjoint.union(left, right)
    grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        grouped[disjoint.find(row["query_id"])].append(row)
    return sorted(
        (sorted(group, key=lambda row: row["query_id"]) for group in grouped.values()),
        key=lambda group: group[0]["query_id"],
    )


def _selected_test(question: dict[str, Any]) -> bool:
    normalized = _normalise_question(question["text"])
    has_positive_labor_article = any(
        str(ref.get("law_id")) == _LAW_ID for ref in question["relevant_articles"]
    )
    return has_positive_labor_article and any(term in normalized for term in _FILTER_TERMS)


def _split_questions(
    questions: list[dict[str, Any]], article_key_by_ref: dict[tuple[str, str], str]
) -> dict[str, Any]:
    index_rows: list[dict[str, Any]] = []
    test_ids: set[str] = set()
    for position, question in enumerate(questions):
        query_id = str(question["id"])
        positive_keys = sorted(
            {
                article_key_by_ref[(str(ref["law_id"]), str(ref["article_id"]))]
                for ref in question["relevant_articles"]
            }
        )
        selected = _selected_test(question)
        if selected:
            test_ids.add(query_id)
        index_rows.append(
            {
                "query_id": query_id,
                "normalized_question": _normalise_question(question["text"]),
                "positive_article_keys": positive_keys,
                "assignment": "",
                "family_id": "",
                "selected_test": selected,
                "source_locator": f"#/{position}",
            }
        )
    selected_rows = [row for row in index_rows if row["selected_test"]]
    if len(selected_rows) != 19:
        raise ValueError(
            f"Bộ lọc protocol phải chọn đúng 19 câu hỏi, hiện có {len(selected_rows)}."
        )
    test_articles = sorted({key for row in selected_rows for key in row["positive_article_keys"]})
    if len(test_articles) != 14:
        raise ValueError(f"Protocol phải có đúng 14 Điều dương tính, hiện có {len(test_articles)}.")

    components = _question_components(index_rows)
    families: list[dict[str, Any]] = []
    for component in components:
        query_ids = [row["query_id"] for row in component]
        family_seed = "\n".join(query_ids).encode("utf-8")
        family_id = f"family:{_sha256(family_seed)[:16]}"
        selected_family = any(row["selected_test"] for row in component)
        assignment = (
            "TEST"
            if selected_family
            else ("DEV" if int(_sha256(family_seed)[:8], 16) % 5 == 0 else "TRAIN")
        )
        positive_keys = sorted({key for row in component for key in row["positive_article_keys"]})
        for row in component:
            row["family_id"] = family_id
            row["assignment"] = assignment
        families.append(
            {
                "family_id": family_id,
                "assignment": assignment,
                "query_ids": query_ids,
                "positive_article_keys": positive_keys,
                "contains_test_query": selected_family,
                "affected_source_ids": {"query_ids": query_ids, "article_keys": positive_keys},
            }
        )

    eligible = [family for family in families if family["assignment"] != "TEST"]
    if len(eligible) >= 2:
        if all(family["assignment"] != "DEV" for family in eligible):
            eligible[0]["assignment"] = "DEV"
        if all(family["assignment"] != "TRAIN" for family in eligible):
            eligible[-1]["assignment"] = "TRAIN"
        family_assignments = {family["family_id"]: family["assignment"] for family in families}
        for row in index_rows:
            row["assignment"] = family_assignments[row["family_id"]]

    test_family_ids = sorted(
        family["family_id"] for family in families if family["assignment"] == "TEST"
    )
    excluded = sorted(
        row["query_id"]
        for row in index_rows
        if row["assignment"] == "TEST" and row["query_id"] not in test_ids
    )
    train_families = {family["family_id"] for family in families if family["assignment"] == "TRAIN"}
    dev_families = {family["family_id"] for family in families if family["assignment"] == "DEV"}
    train_articles = {
        key
        for row in index_rows
        if row["assignment"] == "TRAIN"
        for key in row["positive_article_keys"]
    }
    dev_articles = {
        key
        for row in index_rows
        if row["assignment"] == "DEV"
        for key in row["positive_article_keys"]
    }
    proof = {
        "test_family_precedence": True,
        "near_duplicate_components_single_split": True,
        "train_dev_family_disjoint": train_families.isdisjoint(dev_families),
        "train_dev_positive_articles_disjoint": train_articles.isdisjoint(dev_articles),
        "test_families_excluded_from_training": all(
            family["assignment"] != "TEST"
            for family in families
            if family["family_id"] in train_families | dev_families
        ),
        "near_duplicate_char_ngram_size": 3,
        "near_duplicate_jaccard_threshold": _NEAR_DUPLICATE_THRESHOLD,
        "containment_min_chars": 24,
        "containment_ratio_threshold": _NEAR_DUPLICATE_THRESHOLD,
    }
    if not proof["train_dev_positive_articles_disjoint"]:
        raise ValueError(
            "Connected-component split vẫn giao nhau ở Điều dương tính giữa train và dev."
        )
    return {
        "schema_version": 1,
        "question_index": sorted(index_rows, key=lambda row: row["query_id"]),
        "families": sorted(families, key=lambda family: family["family_id"]),
        "test_protection": {
            "query_ids": sorted(test_ids),
            "article_keys": test_articles,
            "families": test_family_ids,
            "excluded_query_ids": excluded,
            "affected_source_ids": {
                "query_ids": sorted(test_ids | set(excluded)),
                "article_keys": test_articles,
            },
        },
        "leakage_proof": proof,
    }


def _article_key(law_id: str, article_id: str) -> str:
    return f"{law_id}::article:{article_id}"


def _unit_id(article_key: str, kind: str, start: int, end: int) -> str:
    return f"{article_key}::unit:{kind.lower()}:{start}:{end}"


def _heading_for_article(text: str, article_id: str) -> str:
    for line in text.splitlines():
        heading = line.strip()
        if heading:
            if _CLAUSE_MARKER.match(line) or _POINT_MARKER.match(line):
                return f"Điều {article_id}"
            return heading
    return f"Điều {article_id}"


def _append_unit(
    units: list[dict[str, Any]],
    article_key: str,
    article_text: str,
    kind: str,
    start: int,
    end: int,
    parent_unit_id: str | None,
    heading: str,
) -> str:
    unit_id = _unit_id(article_key, kind, start, end)
    units.append(
        {
            "unit_id": unit_id,
            "article_key": article_key,
            "kind": kind,
            "parent_unit_id": parent_unit_id,
            "text": article_text[start:end],
            "start": start,
            "end": end,
            "heading": heading,
        }
    )
    return unit_id


def _point_markers_are_clear(matches: list[re.Match[str]]) -> bool:
    labels = [match.group(1).casefold() for match in matches]
    return bool(labels) and labels == list(_POINT_ORDER[: len(labels)])


def _build_units(
    article_rows: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    units: list[dict[str, Any]] = []
    edges: list[dict[str, Any]] = []
    for article in article_rows:
        article_key = article["article_key"]
        text = article["text"]
        article_id = article["article_id"]
        root_id = _append_unit(
            units,
            article_key,
            text,
            "ARTICLE",
            0,
            len(text),
            None,
            _heading_for_article(text, article_id),
        )
        clauses = list(_CLAUSE_MARKER.finditer(text))
        if [int(match.group(1)) for match in clauses] != list(range(1, len(clauses) + 1)):
            continue
        for clause_index, clause_match in enumerate(clauses):
            clause_start = clause_match.start()
            clause_end = (
                clauses[clause_index + 1].start() if clause_index + 1 < len(clauses) else len(text)
            )
            clause_id = _append_unit(
                units,
                article_key,
                text,
                "CLAUSE",
                clause_start,
                clause_end,
                root_id,
                f"Khoản {clause_match.group(1)}",
            )
            points = [match for match in _POINT_MARKER.finditer(text, clause_start, clause_end)]
            if not _point_markers_are_clear(points):
                continue
            for point_index, point_match in enumerate(points):
                point_start = point_match.start()
                point_end = (
                    points[point_index + 1].start() if point_index + 1 < len(points) else clause_end
                )
                _append_unit(
                    units,
                    article_key,
                    text,
                    "POINT",
                    point_start,
                    point_end,
                    clause_id,
                    f"Điểm {point_match.group(1).casefold()}",
                )

    for unit in units:
        parent_id = unit["parent_unit_id"]
        if parent_id is None:
            continue
        edge_id = f"structural:{_sha256((parent_id + '>' + unit['unit_id']).encode())[:20]}"
        edges.append(
            {
                "edge_id": edge_id,
                "edge_type": "STRUCTURAL_PARENT",
                "source_unit_id": parent_id,
                "target_unit_id": unit["unit_id"],
                "source_span": {
                    "start": unit["start"],
                    "end": unit["end"],
                    "text": unit["text"],
                },
                "article_key": unit["article_key"],
            }
        )
    return units, edges


def _normalise_title(value: str) -> str:
    return " ".join(unicodedata.normalize("NFC", value).casefold().split()).strip(" .,:;")


def _known_title_aliases(article_rows: list[dict[str, Any]]) -> dict[str, set[str]]:
    title_number = re.compile(
        r"\b(?P<title>(?:Bộ\s+luật|Luật|Nghị\s+định|Thông\s+tư|Nghị\s+quyết|"
        r"Pháp\s+lệnh|Quyết\s+định)\s+[^\n,.;:]{1,100}?)\s+số\s+"
        r"(?P<number>\d{1,4}/(?:\d{4}/)?[A-Z][A-Z0-9/-]+)",
        re.IGNORECASE,
    )
    aliases: dict[str, set[str]] = defaultdict(set)
    known_law_ids = {row["law_id"] for row in article_rows}
    for article in article_rows:
        for match in title_number.finditer(article["text"]):
            title = _normalise_title(match.group("title"))
            number = match.group("number")
            # Tên chỉ được gắn với văn bản khi số hiệu xuất hiện trong chính corpus.
            if number in known_law_ids:
                aliases[title].add(number)
    return aliases


def _context_span(text: str, start: int, end: int) -> tuple[int, int, str]:
    left_delimiters = [text.rfind(mark, 0, start) for mark in (".", "!", "?", ";")]
    left = max(left_delimiters) + 1
    right_candidates = [
        position for mark in (".", "!", "?", ";") if (position := text.find(mark, end)) >= 0
    ]
    right = min(right_candidates) if right_candidates else len(text)
    while left < right and text[left].isspace():
        left += 1
    while right > left and text[right - 1].isspace():
        right -= 1
    if right < end:
        left, right = start, end
    return left, right, text[left:right]


def _resolve_reference_law(
    context: str,
    current_law_id: str,
    known_law_ids: set[str],
    aliases: dict[str, set[str]],
) -> tuple[str | None, str | None, list[str], bool]:
    number_lookup = {law_id.casefold(): law_id for law_id in known_law_ids}
    explicit_numbers = list(dict.fromkeys(_LAW_NUMBER.findall(context)))
    number_candidates = [
        number_lookup[number.casefold()]
        for number in explicit_numbers
        if number.casefold() in number_lookup
    ]
    unknown_numbers = [
        number for number in explicit_numbers if number.casefold() not in number_lookup
    ]

    mentions: list[re.Match[str]] = list(_INSTRUMENT.finditer(context))
    external_mentions = [
        match
        for match in mentions
        if not re.match(r"\s+này\b", context[match.end() :], re.IGNORECASE)
    ]
    title_candidates: set[str] = set()
    normalized_context = _normalise_title(context)
    for title, candidates in aliases.items():
        if title and title in normalized_context:
            title_candidates.update(candidates)

    if len(number_candidates) > 1:
        return None, "AMBIGUOUS", sorted(set(number_candidates)), True
    if unknown_numbers:
        return (
            None,
            "UNRESOLVED",
            sorted(set(number_candidates)),
            bool(external_mentions or explicit_numbers),
        )
    if number_candidates:
        if title_candidates and number_candidates[0] not in title_candidates:
            return None, "AMBIGUOUS", sorted(title_candidates | set(number_candidates)), True
        if len(title_candidates) > 1:
            return None, "AMBIGUOUS", sorted(title_candidates), True
        return number_candidates[0], None, [number_candidates[0]], bool(external_mentions)
    if external_mentions:
        if len(title_candidates) == 1:
            candidate = next(iter(title_candidates))
            return candidate, None, [candidate], True
        if len(title_candidates) > 1:
            return None, "AMBIGUOUS", sorted(title_candidates), True
        return None, "UNRESOLVED", [], True
    return current_law_id, None, [current_law_id], False


def _smallest_source_unit(
    units: list[dict[str, Any]], article_key: str, start: int, end: int
) -> str:
    containing = [
        unit
        for unit in units
        if unit["article_key"] == article_key and unit["start"] <= start and end <= unit["end"]
    ]
    if not containing:
        raise ValueError(f"Không tìm được unit chứa span nguồn {article_key}[{start}:{end}].")
    return min(containing, key=lambda unit: (unit["end"] - unit["start"], unit["unit_id"]))[
        "unit_id"
    ]


def _build_references(
    article_rows: list[dict[str, Any]],
    units: list[dict[str, Any]],
    edges: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    known_law_ids = {article["law_id"] for article in article_rows}
    article_by_pair = {(row["law_id"], row["article_id"]): row for row in article_rows}
    aliases = _known_title_aliases(article_rows)
    units_by_article: dict[str, list[dict[str, Any]]] = defaultdict(list)
    roots_by_article: dict[str, dict[str, Any]] = {}
    for unit in units:
        units_by_article[unit["article_key"]].append(unit)
        if unit["kind"] == "ARTICLE":
            roots_by_article[unit["article_key"]] = unit
    ledger: list[dict[str, Any]] = []
    for article in article_rows:
        text = article["text"]
        article_key = article["article_key"]
        for match in _CITATION.finditer(text):
            cited_article_id = match.group(1)
            context_start, context_end, context = _context_span(text, match.start(), match.end())
            target_law_id, status, candidates, explicit_basis = _resolve_reference_law(
                context, article["law_id"], known_law_ids, aliases
            )
            span_start, span_end = (
                (context_start, context_end) if explicit_basis else (match.start(), match.end())
            )
            span_text = text[span_start:span_end]
            source_unit_id = _smallest_source_unit(
                units_by_article[article_key], article_key, span_start, span_end
            )
            target = (
                article_by_pair.get((target_law_id, cited_article_id)) if target_law_id else None
            )
            if target is not None and status is None:
                target_root = roots_by_article[target["article_key"]]
                edge_id = f"reference:{_sha256((article_key + ':' + str(span_start) + ':' + target_root['unit_id']).encode())[:20]}"
                edges.append(
                    {
                        "edge_id": edge_id,
                        "edge_type": "REFERENCES",
                        "source_unit_id": source_unit_id,
                        "target_unit_id": target_root["unit_id"],
                        "source_span": {"start": span_start, "end": span_end, "text": span_text},
                        "article_key": article_key,
                    }
                )
            else:
                if status is None:
                    status = "UNRESOLVED"
                reference_id = (
                    f"reference:{_sha256((article_key + ':' + str(match.start())).encode())[:20]}"
                )
                ledger.append(
                    {
                        "reference_id": reference_id,
                        "article_key": article_key,
                        "source_unit_id": source_unit_id,
                        "source_span": {"start": span_start, "end": span_end, "text": span_text},
                        "cited_article_id": cited_article_id,
                        "candidate_law_ids": candidates,
                        "status": status,
                        "reason": (
                            "Không xác định duy nhất văn bản đích từ tên/số hiệu trong văn bản nguồn."
                            if target_law_id is None
                            else "Điều đích không tồn tại trong văn bản được dẫn chiếu."
                        ),
                    }
                )
    return ledger


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    try:
        return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"Không đọc được JSONL {path.name}: {exc}") from exc


def _verify_split(output_dir: Path, manifest: dict[str, Any]) -> None:
    split = _read_json(output_dir / "split_manifest.json")
    index_rows = split.get("question_index")
    families = split.get("families")
    protection = split.get("test_protection")
    if (
        not isinstance(index_rows, list)
        or not isinstance(families, list)
        or not isinstance(protection, dict)
    ):
        raise TypeError(
            "split_manifest.json thiếu question_index, families hoặc test_protection đúng kiểu."
        )
    if len({row["query_id"] for row in index_rows}) != len(index_rows):
        raise ValueError("split_manifest.json có query_id trùng.")
    if any(
        set(row)
        != {
            "query_id",
            "normalized_question",
            "positive_article_keys",
            "assignment",
            "family_id",
            "selected_test",
            "source_locator",
        }
        for row in index_rows
    ):
        raise ValueError("question_index sai schema.")
    for row in index_rows:
        expected_selected = any(
            key.startswith(f"{_LAW_ID}::article:") for key in row["positive_article_keys"]
        ) and any(term in row["normalized_question"] for term in _FILTER_TERMS)
        if row["selected_test"] is not expected_selected:
            raise ValueError(f"Cờ selected_test sai với protocol ở {row['query_id']}.")

    components = _question_components(index_rows)
    for component in components:
        assignments = {row["assignment"] for row in component}
        family_ids = {row["family_id"] for row in component}
        if len(assignments) != 1 or len(family_ids) != 1:
            raise ValueError("Một connected component bị tách qua nhiều split hoặc family.")
        if any(row["selected_test"] for row in component) and assignments != {"TEST"}:
            raise ValueError("Family chứa test query không được ưu tiên TEST.")

    rows_by_family: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in index_rows:
        rows_by_family[row["family_id"]].append(row)
    families_by_id = {family.get("family_id"): family for family in families}
    if set(families_by_id) != set(rows_by_family):
        raise ValueError("Danh sách family không khớp question_index.")
    for family_id, members in rows_by_family.items():
        family = families_by_id[family_id]
        query_ids = sorted(row["query_id"] for row in members)
        article_keys = sorted({key for row in members for key in row["positive_article_keys"]})
        assignments = {row["assignment"] for row in members}
        family_seed = "\n".join(query_ids).encode("utf-8")
        expected_family_id = f"family:{_sha256(family_seed)[:16]}"
        if (
            len(assignments) != 1
            or family_id != expected_family_id
            or family.get("query_ids") != query_ids
            or family.get("positive_article_keys") != article_keys
            or family.get("assignment") not in assignments
            or family.get("contains_test_query") is not any(row["selected_test"] for row in members)
        ):
            raise ValueError(f"Thông tin family không khớp thành viên: {family_id}.")
        affected = family.get("affected_source_ids", {})
        if affected != {"query_ids": query_ids, "article_keys": article_keys}:
            raise ValueError(f"Family thiếu affected_source_ids đầy đủ: {family_id}.")

    expected_test_ids = sorted(row["query_id"] for row in index_rows if row["selected_test"])
    expected_test_articles = sorted(
        {key for row in index_rows if row["selected_test"] for key in row["positive_article_keys"]}
    )
    if (
        protection.get("query_ids") != expected_test_ids
        or protection.get("article_keys") != expected_test_articles
    ):
        raise ValueError("Danh sách test protection không khớp các source ID được chọn.")
    if len(expected_test_ids) != 19 or len(expected_test_articles) != 14:
        raise ValueError("Split không khớp số lượng protocol 19 query / 14 Điều.")

    expected_excluded = sorted(
        row["query_id"]
        for row in index_rows
        if row["assignment"] == "TEST" and not row["selected_test"]
    )
    if protection.get("excluded_query_ids") != expected_excluded:
        raise ValueError("Split manifest thiếu ID bị loại theo family của test.")
    expected_test_families = sorted(
        {row["family_id"] for row in index_rows if row["assignment"] == "TEST"}
    )
    if protection.get("families") != expected_test_families:
        raise ValueError("Test protection thiếu family ID bị loại khỏi train/dev.")
    if protection.get("affected_source_ids") != {
        "query_ids": sorted(set(expected_test_ids) | set(expected_excluded)),
        "article_keys": expected_test_articles,
    }:
        raise ValueError("Test protection thiếu affected source IDs.")

    train_rows = _read_jsonl(output_dir / "training_candidates.jsonl")
    dev_rows = _read_jsonl(output_dir / "dev_queries.jsonl")
    test_rows = _read_jsonl(output_dir / "queries.jsonl")
    train_ids = {row["query_id"] for row in train_rows}
    dev_ids = {row["query_id"] for row in dev_rows}
    test_ids = {row["query_id"] for row in test_rows}
    expected_train = {row["query_id"] for row in index_rows if row["assignment"] == "TRAIN"}
    expected_dev = {row["query_id"] for row in index_rows if row["assignment"] == "DEV"}
    if train_ids != expected_train or dev_ids != expected_dev or test_ids != set(expected_test_ids):
        raise ValueError("Các file train/dev/test không khớp split_manifest.json.")
    if train_ids & dev_ids or test_ids & (train_ids | dev_ids):
        raise ValueError("Query bị trùng giữa train, dev và test.")

    rows_by_id = {row["query_id"]: row for row in index_rows}
    for query in test_rows:
        if (
            _normalise_question(query["question"])
            != rows_by_id[query["query_id"]]["normalized_question"]
        ):
            raise ValueError(f"Question test khác split manifest: {query['query_id']}.")
    for row in train_rows + dev_rows:
        index_row = rows_by_id[row["query_id"]]
        if (
            row.get("family_id") != index_row["family_id"]
            or row.get("relevant_articles") != index_row["positive_article_keys"]
            or not isinstance(row.get("source_record"), dict)
            or str(row["source_record"].get("id")) != row["query_id"]
            or row.get("references") != [row.get("answer")]
        ):
            raise ValueError(f"Train/dev source record hoặc nhãn sai: {row['query_id']}.")

    family_for = {row["query_id"]: row["family_id"] for row in index_rows}
    if {family_for[query_id] for query_id in train_ids} & {
        family_for[query_id] for query_id in dev_ids
    }:
        raise ValueError("Train và dev dùng chung family.")
    train_articles = {
        key
        for row in index_rows
        if row["query_id"] in train_ids
        for key in row["positive_article_keys"]
    }
    dev_articles = {
        key
        for row in index_rows
        if row["query_id"] in dev_ids
        for key in row["positive_article_keys"]
    }
    if train_articles & dev_articles:
        raise ValueError("Train và dev dùng chung Điều positive.")
    if not isinstance(manifest.get("benchmark_executed"), bool) or manifest["benchmark_executed"]:
        raise ValueError("Manifest phải ghi benchmark_executed=false.")


def verify_dataset(output_dir: Path) -> dict[str, Any]:
    """Kiểm tra hash, span, đồ thị, cô lập nhãn, mapping và split của artifact."""
    output_dir = Path(output_dir)
    manifest = _read_json(output_dir / "manifest.json")
    if manifest.get("schema_version") != 1 or manifest.get("namespace") != "expand":
        raise ValueError("Manifest sai schema_version hoặc namespace.")
    if (
        manifest.get("task_mode") != "SNAPSHOT_QA"
        or manifest.get("status") != "FROZEN_DATASET_VERIFIED"
    ):
        raise ValueError("Manifest sai task_mode hoặc trạng thái dataset.")
    if manifest.get("benchmark_executed") is not False:
        raise ValueError("Artifact này không được tuyên bố đã chạy benchmark.")
    if manifest.get("responsible") != "Trần Phúc Toàn":
        raise ValueError("Manifest phải ghi đúng người chịu trách nhiệm.")
    protocol_path = _protocol_path()
    if manifest.get("protocol_sha256") != _sha256(protocol_path.read_bytes()):
        raise ValueError("Protocol hiện tại khác hash đã khóa trong manifest.")
    if manifest.get("code_sha256") != _sha256(Path(__file__).read_bytes()):
        raise ValueError("Code builder hiện tại khác hash trong manifest.")

    output_hashes = manifest.get("output_sha256")
    if not isinstance(output_hashes, dict) or set(output_hashes) != set(_OUTPUT_FILES):
        raise ValueError("Manifest thiếu hash của một hoặc nhiều output.")
    for name, digest in output_hashes.items():
        if _sha256((output_dir / name).read_bytes()) != digest:
            raise ValueError(f"Output bị thay đổi sau build: {name}.")
    runtime_inputs = manifest.get("runtime_inputs")
    if not isinstance(runtime_inputs, dict) or set(runtime_inputs) != {
        "articles.jsonl",
        "units.jsonl",
        "edges.jsonl",
        "queries.jsonl",
        "source_sha256",
    }:
        raise ValueError("runtime_inputs không đúng subset mà runtime tiêu thụ.")
    for name in ("articles.jsonl", "units.jsonl", "edges.jsonl", "queries.jsonl"):
        if runtime_inputs[name] != output_hashes[name]:
            raise ValueError(f"runtime_inputs hash không khớp {name}.")
    sources = manifest.get("sources", {})
    for locator in ("law.json", "question.json"):
        source = sources.get(locator, {})
        if (
            source.get("path") != locator
            or source.get("locator") != locator
            or source.get("source_url") != _source_url(locator)
            or source.get("revision") != _REVISION
            or not re.fullmatch(r"[0-9a-f]{64}", str(source.get("sha256", "")))
        ):
            raise ValueError(
                f"Manifest thiếu provenance URL/revision/hash/locator hợp lệ cho {locator}."
            )
        try:
            checked_at = datetime.fromisoformat(str(source.get("checked_at", "")))
        except ValueError as exc:
            raise ValueError(f"Manifest có checked_at không hợp lệ cho {locator}.") from exc
        if checked_at.tzinfo is None or checked_at.utcoffset() is None:
            raise ValueError(f"Manifest checked_at thiếu timezone cho {locator}.")
    if not re.fullmatch(r"[0-9a-f]{64}", str(sources.get("receipt_sha256", ""))):
        raise ValueError("Manifest thiếu hash receipt hợp lệ.")
    if manifest.get("corpus_snapshot_id") != f"expand:alqac-2022:{sources['law.json']['sha256']}":
        raise ValueError("corpus_snapshot_id không gắn với hash law.json.")
    if runtime_inputs["source_sha256"] != {
        name: sources.get(name, {}).get("sha256") for name in ("law.json", "question.json")
    }:
        raise ValueError("runtime_inputs source hashes không khớp manifest.sources.")

    articles = _read_jsonl(output_dir / "articles.jsonl")
    units = _read_jsonl(output_dir / "units.jsonl")
    edges = _read_jsonl(output_dir / "edges.jsonl")
    reference_ledger = _read_jsonl(output_dir / "reference_ledger.jsonl")
    labels = _read_jsonl(output_dir / "labels.jsonl")
    queries = _read_jsonl(output_dir / "queries.jsonl")
    article_by_key = {row["article_key"]: row for row in articles}
    unit_by_id = {row["unit_id"]: row for row in units}
    unit_ids_by_article: dict[str, set[str]] = defaultdict(set)
    for unit in units:
        unit_ids_by_article[unit["article_key"]].add(unit["unit_id"])
    if len(article_by_key) != len(articles) or len(unit_by_id) != len(units):
        raise ValueError("Có article_key hoặc unit_id trùng.")
    for article in articles:
        if set(article) != {"article_key", "law_id", "article_id", "text", "text_sha256", "source"}:
            raise ValueError("Schema articles.jsonl không đúng.")
        if article["article_key"] != _article_key(article["law_id"], article["article_id"]):
            raise ValueError("article_key không khớp law_id/article_id.")
        if article["text_sha256"] != _sha256(article["text"].encode("utf-8")):
            raise ValueError(f"Hash văn bản Điều sai: {article['article_key']}.")
        source = article["source"]
        if (
            set(source) != {"path", "sha256", "locator"}
            or source["path"] != "law.json"
            or source["sha256"] != sources["law.json"]["sha256"]
            or not re.fullmatch(r"#/\d+/articles/\d+", source["locator"])
        ):
            raise ValueError(
                f"Provenance Article sai hoặc không portable: {article['article_key']}."
            )
    for unit in units:
        article = article_by_key.get(unit["article_key"])
        if article is None or set(unit) != {
            "unit_id",
            "article_key",
            "kind",
            "parent_unit_id",
            "text",
            "start",
            "end",
            "heading",
        }:
            raise ValueError("Unit trỏ Article không tồn tại hoặc sai schema.")
        if not (0 <= unit["start"] <= unit["end"] <= len(article["text"])):
            raise ValueError(f"Span unit vượt ngoài Article: {unit['unit_id']}.")
        if article["text"][unit["start"] : unit["end"]] != unit["text"]:
            raise ValueError(f"Text unit không khớp substring nguồn: {unit['unit_id']}.")
        if unit["kind"] not in {"ARTICLE", "CLAUSE", "POINT"}:
            raise ValueError(f"Kind unit không hợp lệ: {unit['kind']}.")
        if unit["kind"] == "ARTICLE":
            if (
                unit["parent_unit_id"] is not None
                or unit["start"] != 0
                or unit["end"] != len(article["text"])
            ):
                raise ValueError(f"Unit ARTICLE không bao phủ đúng root span: {unit['unit_id']}.")
        else:
            parent = unit_by_id.get(unit["parent_unit_id"])
            expected_parent_kind = "ARTICLE" if unit["kind"] == "CLAUSE" else "CLAUSE"
            if parent is None or parent["kind"] != expected_parent_kind:
                raise ValueError(f"Loại parent không hợp lệ cho unit {unit['unit_id']}.")

    structural_children: set[str] = set()
    edge_ids: set[str] = set()
    for edge in edges:
        if set(edge) != {
            "edge_id",
            "edge_type",
            "source_unit_id",
            "target_unit_id",
            "source_span",
            "article_key",
        }:
            raise ValueError("edges.jsonl sai schema.")
        if edge["edge_id"] in edge_ids:
            raise ValueError(f"edge_id trùng: {edge['edge_id']}.")
        edge_ids.add(edge["edge_id"])
        source = unit_by_id.get(edge["source_unit_id"])
        target = unit_by_id.get(edge["target_unit_id"])
        span = edge["source_span"]
        article = article_by_key.get(edge["article_key"])
        if source is None or target is None or article is None:
            raise ValueError("Edge trỏ tới unit hoặc Article không tồn tại.")
        if not (0 <= span["start"] <= span["end"] <= len(article["text"])):
            raise ValueError("source_span của edge vượt ngoài Article.")
        if article["text"][span["start"] : span["end"]] != span["text"]:
            raise ValueError("source_span của edge không khớp text nguồn.")
        if edge["edge_type"] == "STRUCTURAL_PARENT":
            if (
                source["article_key"] != target["article_key"]
                or target["parent_unit_id"] != source["unit_id"]
            ):
                raise ValueError("Structural edge không chứng minh parent-child containment.")
            if not (source["start"] <= target["start"] <= target["end"] <= source["end"]):
                raise ValueError("Structural edge không chứng minh span containment.")
            if (span["start"], span["end"], span["text"]) != (
                target["start"],
                target["end"],
                target["text"],
            ):
                raise ValueError("Structural edge span không trùng unit con.")
            structural_children.add(target["unit_id"])
        elif edge["edge_type"] == "REFERENCES":
            if (
                source["article_key"] != edge["article_key"]
                or target["kind"] != "ARTICLE"
                or target["parent_unit_id"] is not None
            ):
                raise ValueError("REFERENCES phải trỏ từ source unit tới Article root.")
            if not (source["start"] <= span["start"] <= span["end"] <= source["end"]):
                raise ValueError("REFERENCES source_span không nằm trong source unit.")
        else:
            raise ValueError(f"edge_type không hợp lệ: {edge['edge_type']}.")
    roots_by_article: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for unit in units:
        if unit["kind"] == "ARTICLE":
            roots_by_article[unit["article_key"]].append(unit)
        elif unit["unit_id"] not in structural_children:
            raise ValueError(f"Unit không có structural parent edge: {unit['unit_id']}.")
    if any(len(roots_by_article[key]) != 1 for key in article_by_key):
        raise ValueError("Mỗi Article phải có đúng một unit ARTICLE gốc.")

    for row in reference_ledger:
        if set(row) != {
            "reference_id",
            "article_key",
            "source_unit_id",
            "source_span",
            "cited_article_id",
            "candidate_law_ids",
            "status",
            "reason",
        }:
            raise ValueError("reference_ledger.jsonl sai schema.")
        article = article_by_key.get(row["article_key"])
        unit = unit_by_id.get(row["source_unit_id"])
        span = row["source_span"]
        if article is None or unit is None or unit["article_key"] != row["article_key"]:
            raise ValueError("Reference ledger trỏ Article hoặc source unit không tồn tại.")
        if row["status"] not in {"UNRESOLVED", "AMBIGUOUS"}:
            raise ValueError("Reference ledger có trạng thái không hỗ trợ.")
        if not (0 <= span["start"] <= span["end"] <= len(article["text"])):
            raise ValueError("Reference ledger span vượt ngoài Article.")
        if article["text"][span["start"] : span["end"]] != span["text"]:
            raise ValueError("Reference ledger span không khớp text nguồn.")
        if not (unit["start"] <= span["start"] <= span["end"] <= unit["end"]):
            raise ValueError("Reference ledger span không nằm trong source unit.")

    if queries and any(
        set(row) != {"query_id", "question", "task_mode"} or row["task_mode"] != "SNAPSHOT_QA"
        for row in queries
    ):
        raise ValueError("queries.jsonl lẫn nhãn hoặc sai schema.")
    query_ids = {row["query_id"] for row in queries}
    if len(query_ids) != len(queries) or any(
        "answer" in row or "relevant_articles" in row for row in queries
    ):
        raise ValueError("Query ID trùng hoặc gold label bị đưa vào queries.jsonl.")
    if any(set(row) != {"query_id", "references", "relevant_articles"} for row in labels):
        raise ValueError("labels.jsonl sai schema.")
    if (
        len({row["query_id"] for row in labels}) != len(labels)
        or {row["query_id"] for row in labels} != query_ids
    ):
        raise ValueError("Labels phải ghép một-một với test queries.")
    for label in labels:
        if not isinstance(label["references"], list) or not isinstance(
            label["relevant_articles"], list
        ):
            raise TypeError("Label references/relevant_articles phải là danh sách.")
        if any(key not in article_by_key for key in label["relevant_articles"]):
            raise ValueError(f"Dangling label reference trong {label['query_id']}.")

    mapping = _read_json(output_dir / "mapping.json")
    if mapping.get("source_sha256") != runtime_inputs["source_sha256"]:
        raise ValueError("Mapping source hashes không khớp manifest.")
    mapped = mapping.get("articles", {})
    if set(mapped) != set(article_by_key):
        raise ValueError("Mapping không bao phủ đúng tập source article key.")
    for article_key, value in mapped.items():
        if (
            set(value) != {"article_key", "root_unit_id", "unit_ids"}
            or value["article_key"] != article_key
        ):
            raise ValueError(f"Mapping rich object sai schema: {article_key}.")
        expected_units = unit_ids_by_article[article_key]
        if set(value["unit_ids"]) != expected_units or value["root_unit_id"] not in expected_units:
            raise ValueError(f"Mapping unit IDs không khớp Article: {article_key}.")
        if unit_by_id[value["root_unit_id"]]["kind"] != "ARTICLE":
            raise ValueError(f"Mapping root không phải ARTICLE: {article_key}.")

    _verify_split(output_dir, manifest)
    counts = manifest.get("counts", {})
    actual_counts = {
        "articles": len(articles),
        "units": len(units),
        "edges": len(edges),
        "reference_ledger": len(_read_jsonl(output_dir / "reference_ledger.jsonl")),
        "queries": len(queries),
        "labels": len(labels),
        "training_candidates": len(_read_jsonl(output_dir / "training_candidates.jsonl")),
        "dev_queries": len(_read_jsonl(output_dir / "dev_queries.jsonl")),
    }
    if any(counts.get(key) != value for key, value in actual_counts.items()):
        raise ValueError("Counts trong manifest không khớp output.")
    return {"valid": True, "counts": actual_counts, "output_sha256": output_hashes}


def build_dataset(source_dir: Path, output_dir: Path) -> dict[str, Any]:
    """Tạo bộ corpus, query, nhãn và split đã kiểm tra từ snapshot ALQAC cục bộ."""
    source_dir = Path(source_dir)
    output_dir = Path(output_dir)
    if output_dir.exists() or output_dir.is_symlink():
        raise FileExistsError(f"Không ghi đè output đã tồn tại: {output_dir}")
    protocol_path = _protocol_path()
    if not protocol_path.is_file():
        raise FileNotFoundError(f"Thiếu protocol nguồn: {protocol_path}")

    laws, questions, sources, receipt_sha256 = _validate_sources(source_dir)
    law_sha256 = sources["law.json"]["sha256"]
    question_sha256 = sources["question.json"]["sha256"]
    article_rows: list[dict[str, Any]] = []
    article_key_by_ref: dict[tuple[str, str], str] = {}
    article_source_by_ref = {
        (entry["law_id"], entry["article_id"]): entry["locator"]
        for entry in _article_source_rows(laws)
    }
    for law in laws:
        law_id = str(law["id"])
        for article in law["articles"]:
            article_id = str(article["id"])
            key = _article_key(law_id, article_id)
            article_key_by_ref[(law_id, article_id)] = key
            article_rows.append(
                {
                    "article_key": key,
                    "law_id": law_id,
                    "article_id": article_id,
                    "text": article["text"],
                    "text_sha256": _sha256(article["text"].encode("utf-8")),
                    "source": {
                        "path": "law.json",
                        "sha256": law_sha256,
                        "locator": article_source_by_ref[(law_id, article_id)],
                    },
                }
            )

    units, edges = _build_units(article_rows)
    reference_ledger = _build_references(article_rows, units, edges)
    split = _split_questions(questions, article_key_by_ref)
    index_by_id = {row["query_id"]: row for row in split["question_index"]}
    questions_out: list[dict[str, Any]] = []
    labels_out: list[dict[str, Any]] = []
    training_out: list[dict[str, Any]] = []
    dev_out: list[dict[str, Any]] = []
    for position, question in enumerate(questions):
        query_id = str(question["id"])
        split_row = index_by_id[query_id]
        positive_keys = split_row["positive_article_keys"]
        if split_row["assignment"] == "TEST":
            if split_row["selected_test"]:
                questions_out.append(
                    {"query_id": query_id, "question": question["text"], "task_mode": "SNAPSHOT_QA"}
                )
                labels_out.append(
                    {
                        "query_id": query_id,
                        "references": [question["answer"]],
                        "relevant_articles": positive_keys,
                    }
                )
            continue
        row = {
            "query_id": query_id,
            "question": question["text"],
            "answer": question["answer"],
            "references": [question["answer"]],
            "relevant_articles": positive_keys,
            "source_record": question,
            "source": {
                "path": "question.json",
                "sha256": question_sha256,
                "locator": f"#/{position}",
            },
            "family_id": split_row["family_id"],
        }
        if split_row["assignment"] == "TRAIN":
            training_out.append(row)
        else:
            dev_out.append(row)

    mapping_articles: dict[str, dict[str, Any]] = {}
    units_by_article: dict[str, list[str]] = defaultdict(list)
    roots_by_article: dict[str, str] = {}
    for unit in units:
        units_by_article[unit["article_key"]].append(unit["unit_id"])
        if unit["kind"] == "ARTICLE":
            roots_by_article[unit["article_key"]] = unit["unit_id"]
    for article in article_rows:
        key = article["article_key"]
        mapping_articles[key] = {
            "article_key": key,
            "root_unit_id": roots_by_article[key],
            "unit_ids": units_by_article[key],
        }

    payloads: dict[str, bytes] = {
        "articles.jsonl": b"".join(_json_bytes(row) for row in article_rows),
        "units.jsonl": b"".join(_json_bytes(row) for row in units),
        "edges.jsonl": b"".join(_json_bytes(row) for row in edges),
        "reference_ledger.jsonl": b"".join(_json_bytes(row) for row in reference_ledger),
        "queries.jsonl": b"".join(_json_bytes(row) for row in questions_out),
        "labels.jsonl": b"".join(_json_bytes(row) for row in labels_out),
        "training_candidates.jsonl": b"".join(_json_bytes(row) for row in training_out),
        "dev_queries.jsonl": b"".join(_json_bytes(row) for row in dev_out),
        "split_manifest.json": _json_bytes(split),
        "mapping.json": _json_bytes(
            {
                "schema_version": 1,
                "source_sha256": {"law.json": law_sha256, "question.json": question_sha256},
                "articles": mapping_articles,
            }
        ),
    }
    output_hashes = {name: _sha256(payload) for name, payload in payloads.items()}
    counts = {
        "articles": len(article_rows),
        "units": len(units),
        "edges": len(edges),
        "reference_ledger": len(reference_ledger),
        "queries": len(questions_out),
        "labels": len(labels_out),
        "training_candidates": len(training_out),
        "dev_queries": len(dev_out),
        "families": len(split["families"]),
    }
    manifest = {
        "schema_version": 1,
        "namespace": "expand",
        "task_mode": "SNAPSHOT_QA",
        "status": "FROZEN_DATASET_VERIFIED",
        "corpus_snapshot_id": f"expand:alqac-2022:{law_sha256}",
        "sources": {
            "law.json": sources["law.json"],
            "question.json": sources["question.json"],
            "receipt_sha256": receipt_sha256,
        },
        "code_sha256": _sha256(Path(__file__).read_bytes()),
        "protocol_sha256": _sha256(protocol_path.read_bytes()),
        "counts": counts,
        "output_sha256": output_hashes,
        "runtime_inputs": {
            "articles.jsonl": output_hashes["articles.jsonl"],
            "units.jsonl": output_hashes["units.jsonl"],
            "edges.jsonl": output_hashes["edges.jsonl"],
            "queries.jsonl": output_hashes["queries.jsonl"],
            "source_sha256": {"law.json": law_sha256, "question.json": question_sha256},
        },
        "benchmark_executed": False,
        "responsible": "Trần Phúc Toàn",
    }

    parent = output_dir.parent
    parent.mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(prefix=f".{output_dir.name}.", dir=parent))
    try:
        for name, payload in payloads.items():
            (staging / name).write_bytes(payload)
        (staging / "manifest.json").write_bytes(_json_bytes(manifest))
        verify_dataset(staging)
        if output_dir.exists() or output_dir.is_symlink():
            raise FileExistsError(f"Không ghi đè output đã tồn tại: {output_dir}")
        staging.rename(output_dir)
    except BaseException:
        shutil.rmtree(staging, ignore_errors=True)
        raise
    return manifest


def _article_source_rows(laws: list[dict[str, Any]]) -> list[dict[str, str]]:
    rows: list[dict[str, str]] = []
    for law_index, law in enumerate(laws):
        for article_index, article in enumerate(law["articles"]):
            rows.append(
                {
                    "law_id": str(law["id"]),
                    "article_id": str(article["id"]),
                    "locator": f"#/{law_index}/articles/{article_index}",
                }
            )
    return rows


def main() -> None:
    """Chạy builder từ command line."""
    parser = argparse.ArgumentParser(
        description="Dựng bộ đánh giá ALQAC 2022 cho namespace expand."
    )
    parser.add_argument("--source-dir", required=True, type=Path)
    parser.add_argument("--output-dir", required=True, type=Path)
    args = parser.parse_args()
    manifest = build_dataset(args.source_dir, args.output_dir)
    print(
        json.dumps({"status": manifest["status"], "counts": manifest["counts"]}, ensure_ascii=False)
    )


if __name__ == "__main__":
    main()
