"""Gắn lại văn bản cho các lần nhắc Điều mà nhãn `AUTO_SOURCE_DERIVED` bỏ sót; ghi artifact mới, không sửa nhãn gốc.

Nhãn gốc (`labor_law_rag.evaluation.source_evidence`) chỉ gắn một lần nhắc "Điều N" với văn bản khi tên văn bản có
số hiệu hoặc có năm đứng ngay sau, trước lần nhắc Điều kế tiếp. Hai hệ quả đã đo ngày 11/11/2026: liệt kê kiểu
"Điều 85; Điều 86 Luật BHXH năm 2014" chỉ giữ Điều cuối, và "Điều 39 Luật BHXH" (không ghi năm) không được gắn.

Script này chỉ THÊM khóa Điều, mỗi khóa mang tên luật suy ra và tầng tin cậy:
- `ANTECEDENT` (tầng TEXTUAL): tên gọi không ghi năm, cùng câu trả lời có đúng một văn bản cùng tên đã gắn kèm năm.
- `ENUMERATION` (kế thừa tầng của lần nhắc đứng sau): giữa hai lần nhắc Điều chỉ có dấu ngắt liệt kê và Khoản/Điểm.
- `PUBLICATION_DATE` (tầng DATE): tên gọi không ghi năm, chọn văn bản cùng tên có ngày bắt đầu hiệu lực gần nhất trước
  ngày đăng; bỏ qua khi ngày đăng cách mốc chuyển tiếp dưới `GUARD_DAYS`. Ngày đăng là proxy, không phải `legal_as_of`.
Tầng TEXTUAL chỉ dựa vào văn bản câu trả lời; tầng DATE dùng ngày hiệu lực trong metadata corpus nên là nhãn yếu.
Khóa thêm là nhãn tự động, chưa qua review thủ công.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter, defaultdict
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(1, str(ROOT / "src"))
from labor_law_rag.evaluation.cohort_sources import normalized
from labor_law_rag.evaluation.source_evidence import _ARTICLES
from scripts.audit_eval_labels import METADATA, SOURCE, article_key, rows, sha

OUT = ROOT / "data/processed/expand/evaluation/label_rebinding_2026-11-11_v1"
GUARD_DAYS = 183
_NAMES = {
    "bộ luật lao động": "bộ luật lao động",
    "bllđ": "bộ luật lao động",
    "luật bhxh": "luật bảo hiểm xã hội",
    "luật bảo hiểm xã hội": "luật bảo hiểm xã hội",
    "luật việc làm": "luật việc làm",
    "luật an toàn, vệ sinh lao động": "luật an toàn, vệ sinh lao động",
    "luật an toàn vệ sinh lao động": "luật an toàn, vệ sinh lao động",
}
_YEAR = r"\s+(?:năm\s+)?(?:19|20)\d{2}"
# Tên gọi đứng ngay sau lần nhắc Điều và không kèm năm (kèm năm thì nhãn gốc đã xử lý).
_ALIAS = re.compile(
    r"\s*(?:của\s+|,\s*)?(Bộ\s+luật\s+lao\s+động|BLLĐ|Luật\s+(?:bảo\s+hiểm\s+xã\s+hội|BHXH|việc\s+làm|"
    rf"an\s+toàn,?\s+vệ\s+sinh\s+lao\s+động))(?!\w)(?!{_YEAR})",
    re.IGNORECASE,
)
_ENUM_GAP = re.compile(
    r"(?:\s|,|;|và|khoản|điểm|tiết|các|\d+(?:\.\d+)*[a-zđ]?|[a-zđ])*", re.IGNORECASE
)
_PUBLISHED = re.compile(r"(\d{1,2})/(\d{1,2})/((?:19|20)\d{2})")


def law_catalog(metadata_rows: list[dict]) -> dict[str, list[tuple[str, str]]]:
    """Tên luật chuẩn hóa -> [(ngày bắt đầu sớm nhất, số hiệu)] tăng dần; bỏ luật sửa đổi, bổ sung."""
    starts: dict[str, str] = {}
    titles: dict[str, str] = {}
    for row in metadata_rows:
        document = row.get("document") or {}
        number = document.get("number")
        start = ((row.get("temporal") or {}).get("legal_interval") or {}).get("valid_from")
        if not isinstance(number, str) or not number or not isinstance(start, str) or not start:
            continue
        titles[number] = normalized(document.get("title", ""))
        prev = starts.get(number)
        starts[number] = start if prev is None else min(start, prev)
    catalog = defaultdict(list)
    for number, title in titles.items():
        if not number.split("/")[-1].startswith("QH") or "sửa đổi" in title:
            continue
        for name in set(_NAMES.values()):
            if title == name or title.startswith(name + " "):
                catalog[name].append((starts[number], number))
    return {name: sorted(items) for name, items in catalog.items()}


def publication_date(text: str | None) -> str | None:
    match = _PUBLISHED.search(text or "")
    if not match:
        return None
    try:
        return date(int(match[3]), int(match[2]), int(match[1])).isoformat()
    except ValueError:
        return None


def resolve_by_date(candidates: list[tuple[str, str]], published: str | None) -> str | None:
    """Văn bản bắt đầu gần nhất trước ngày đăng; không đoán trong `GUARD_DAYS` quanh mốc chuyển tiếp."""
    if not published:
        return None
    day = date.fromisoformat(published)
    before = [item for item in candidates if item[0] <= published]
    after = [item for item in candidates if item[0] > published]
    if not before or (day - date.fromisoformat(before[-1][0])).days < GUARD_DAYS:
        return None
    if after and (date.fromisoformat(after[0][0]) - day).days < GUARD_DAYS:
        return None
    return before[-1][1]


def rebind(answer: str, label: dict, published: str | None, catalog: dict) -> list[dict]:
    """Trả các khóa Điều THÊM so với nhãn gốc, kèm luật suy ra, tầng và vị trí trong câu trả lời."""
    dated = defaultdict(set)
    for mention in label["document_mentions"]:
        if mention["binding_status"] == "UNIQUE_SOURCE_CATALOG_ALIAS":
            name = normalized(re.sub(rf"{_YEAR}$", "", mention["text"], flags=re.IGNORECASE))
            dated[_NAMES.get(name, name)].add(mention["instrument_id"])
    matches = list(_ARTICLES.finditer(answer))
    bound: list[tuple[str, str, str] | None] = []
    for match in matches:
        original = {
            m["instrument_id"]
            for m in label["article_mentions"]
            if match.start(1) <= m["start"] < match.end(1)
        }
        instrument = next(iter(original)) if len(original) == 1 else None
        if instrument:
            bound.append((instrument, "ORIGINAL", "TEXTUAL"))
            continue
        alias = _ALIAS.match(answer, match.end())
        name = _NAMES.get(normalized(alias.group(1))) if alias else None
        if name and len(dated[name]) == 1:
            bound.append((next(iter(dated[name])), "ANTECEDENT", "TEXTUAL"))
        elif name and (number := resolve_by_date(catalog.get(name, []), published)):
            bound.append((number, "PUBLICATION_DATE", "DATE"))
        else:
            # Có tên gọi mà không giải được thì không cho kế thừa từ lần nhắc sau.
            bound.append(("", "UNRESOLVED_ALIAS", "") if alias else None)
    for i in range(len(matches) - 2, -1, -1):
        nxt = bound[i + 1]
        gap = answer[matches[i].end() : matches[i + 1].start()]
        if bound[i] is None and nxt and nxt[0] and len(gap) <= 60 and _ENUM_GAP.fullmatch(gap):
            bound[i] = (nxt[0], "ENUMERATION", nxt[2])
    added, seen = [], set(label["source_article_keys"])
    for match, item in zip(matches, bound, strict=True):
        if not item or not item[0] or item[1] == "ORIGINAL":
            continue
        for number in re.finditer(r"\d+[a-zđ]?", match[1], re.IGNORECASE):
            key = f"{item[0]}::article:{number.group().casefold()}"
            if key not in seen:
                seen.add(key)
                added.append(
                    {
                        "article_key": key,
                        "rule": item[1],
                        "tier": item[2],
                        "start": match.start(1) + number.start(),
                        "end": match.start(1) + number.end(),
                    }
                )
    return added


def date_rule_check(records: dict, labels: list[dict], catalog: dict) -> dict:
    """Đo luật theo ngày đăng trên các lần nhắc CÓ ghi năm (đáp án đã biết); mẫu này không ngẫu nhiên."""
    result = Counter()
    for label in labels:
        published = publication_date(records[label["query_id"]].get("publication_text"))
        for mention in label["document_mentions"]:
            if mention["binding_status"] != "UNIQUE_SOURCE_CATALOG_ALIAS":
                continue
            name = _NAMES.get(
                normalized(re.sub(rf"{_YEAR}$", "", mention["text"], flags=re.IGNORECASE))
            )
            if name:
                guess = resolve_by_date(catalog.get(name, []), published)
                result[
                    "skipped"
                    if guess is None
                    else "correct"
                    if guess == mention["instrument_id"]
                    else "wrong"
                ] += 1
    return dict(result)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, default=OUT)
    args = parser.parse_args()
    if args.out.exists():
        raise SystemExit(f"{args.out} đã tồn tại; không ghi đè artifact")
    metadata = rows(METADATA)
    catalog = law_catalog(metadata)
    corpus = {key for row in metadata if (key := article_key(row))}
    records = {r["query_id"]: r for r in rows(SOURCE / "records.jsonl")}
    labels = rows(SOURCE / "labels.jsonl")
    out_rows, rules, tiers = [], Counter(), Counter()
    for label in labels:
        record = records[label["query_id"]]
        published = publication_date(record.get("publication_text"))
        added = rebind(record["reference_answer"], label, published, catalog)
        for item in added:
            item["in_corpus"] = item["article_key"] in corpus
            rules[item["rule"]] += item["in_corpus"]
            tiers[item["tier"]] += item["in_corpus"]
        out_rows.append(
            {
                "query_id": label["query_id"],
                "case_checksum": label["case_checksum"],
                "publication_date": published,
                "original_article_keys": label["source_article_keys"],
                "added": added,
            }
        )
    args.out.mkdir(parents=True)
    target = args.out / "rebound_labels.jsonl"
    target.write_text(
        "".join(json.dumps(r, ensure_ascii=False, sort_keys=True) + "\n" for r in out_rows),
        encoding="utf-8",
    )
    manifest = {
        "schema_version": 1,
        "namespace": "expand",
        "artifact_kind": "SOURCE_LABEL_REBINDING",
        "status": "AUTO_DERIVED_NOT_MANUALLY_REVIEWED",
        "label_strength": {"TEXTUAL": "AUTO_SOURCE_DERIVED", "DATE": "WEAK_DATE_PROXY"},
        "guard_days": GUARD_DAYS,
        "law_catalog": catalog,
        "counts": {
            "queries": len(out_rows),
            "queries_with_added_in_corpus": sum(
                any(a["in_corpus"] for a in r["added"]) for r in out_rows
            ),
            "added_in_corpus_by_rule": dict(rules),
            "added_in_corpus_by_tier": dict(tiers),
        },
        "date_rule_check_on_dated_mentions": date_rule_check(records, labels, catalog),
        "inputs_sha256": {
            "records.jsonl": sha(SOURCE / "records.jsonl"),
            "labels.jsonl": sha(SOURCE / "labels.jsonl"),
            "metadata.jsonl": sha(METADATA),
        },
        "code_sha256": sha(Path(__file__)),
        "outputs_sha256": {"rebound_labels.jsonl": sha(target)},
        "decided_by": "Trần Phúc Toàn",
        "decided_at": "2026-11-11",
    }
    (args.out / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    print(json.dumps({k: manifest[k] for k in ("counts", "date_rule_check_on_dated_mentions")}))


if __name__ == "__main__":
    main()
