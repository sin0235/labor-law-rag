"""Quét corpus C1 v49 tìm điều khoản "hết hiệu lực"/"bãi bỏ" mà khoảng hiệu lực của Điều bị nhắm tới chưa phản ánh.

Bối cảnh: khoản 2 Điều 61 Luật Việc làm 38/2013/QH13 cho các quy định về bảo hiểm thất nghiệp của Luật 71/2006/QH11 hết
hiệu lực từ 01/01/2015, nhưng mọi unit của Luật 71/2006 trong corpus có `valid_to` 2016-01-01 (theo ngày hết hiệu lực của
cả văn bản). Script tìm các trường hợp cùng dạng.

Chỉ đọc; không sửa interval, không xác lập hiệu lực. Kết quả là danh sách ỨNG VIÊN để người đọc kiểm, phân loại tự động
bằng regex nên có thể sót và có thể báo nhầm:
- `WHOLE`: câu nhắc văn bản khác và không có dấu hiệu "một phần" (Điều/khoản/chương/"các quy định về").
- `PARTIAL_EXPLICIT`: nhắc số Điều cụ thể của văn bản khác; kiểm được tự động.
- `PARTIAL_TOPICAL`: bãi bỏ theo chủ đề hoặc theo chương/mục/khoản không quy được về Điều; cần người đọc.
- `CONTEXT_NEEDED`: không nêu văn bản đích trong chính unit (đích nằm ở ngữ cảnh cấu trúc); cần người đọc.
Kiểm tự động (chỉ khi văn bản đích có trong corpus), mốc là ngày có hiệu lực của văn bản nguồn hoặc ngày nêu trong câu:
- `REFLECTED`: có unit của đích kết thúc đúng mốc (lệch tối đa 1 ngày) hoặc có version mới bắt đầu tại mốc.
- `NOT_REFLECTED`: mọi unit của đích còn hiệu lực qua mốc và không có ranh giới version tại mốc.
- `TARGET_ENDS_EARLIER`: đích đã kết thúc trước mốc.
Với `PARTIAL_TOPICAL` chỉ đếm số Điều của đích còn hiệu lực qua mốc; không kết luận.

Chạy: PYTHONPATH=src python scan_partial_repeal.py --out <thư mục chưa tồn tại>
"""

import argparse
import collections
import csv
import datetime
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT / "artifacts/runs/expand/eval_luna_2026-11-09/replay_pub"))
import score_replay as sr

DOC = re.compile(r"\d+/\d{4}/[A-ZĐa-zđ]+(?:-[A-ZĐa-zđ]+)*\d*")
TRIGGER = re.compile(r"hết hiệu lực|bãi bỏ", re.IGNORECASE)
PARTIAL = re.compile(
    r"các quy định về|quy định tại|điều \d+|khoản \d+|điểm [a-zđ]\b|chương [ivxlc\d]+\b|mục [ivx\d]+\b",
    re.IGNORECASE,
)
ARTICLES = re.compile(r"điều\s+((?:\d+[a-zđ]?(?:\s*,\s*|\s+và\s+|\s*;\s*)?)+)", re.IGNORECASE)
SUBARTICLE = re.compile(r"khoản \d+|điểm [a-zđ]\b", re.IGNORECASE)
DATE = re.compile(r"(?:từ|kể từ) ngày (\d{1,2}) tháng (\d{1,2}) năm (\d{4})", re.IGNORECASE)
# Câu không phải điều khoản bãi bỏ văn bản (giấy phép, thẻ, hợp đồng hết hiệu lực...).
NOISE = re.compile(
    r"giấy phép|giấy chứng nhận|thẻ |hợp đồng|chứng chỉ|quyết định xử phạt", re.IGNORECASE
)


def near(a, b):
    try:
        da, db = datetime.date.fromisoformat(a), datetime.date.fromisoformat(b)
    except (TypeError, ValueError):
        return False
    return abs((da - db).days) <= 1


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    if args.out.exists():
        raise SystemExit(f"{args.out} đã tồn tại; không ghi đè")

    meta = {r["unit_id"]: r for r in sr.rows(sr.METADATA)}
    by_doc = collections.defaultdict(
        list
    )  # số hiệu -> [(article_key, valid_from, valid_to, end_state)]
    sources = []
    for line in sr.UNITS.open(encoding="utf-8"):
        unit = json.loads(line)
        row = meta.get(unit["unit_id"])
        number = ((row or {}).get("document") or {}).get("number")
        if not number or unit["unit_type"] != "PROVISION_VERSION":
            continue
        number = number.upper()
        interval = unit["temporal"].get("legal_interval") or {}
        key = sr._article_key(row)
        by_doc[number].append(
            (
                key,
                interval.get("valid_from"),
                interval.get("valid_to"),
                interval.get("end_bound_state"),
            )
        )
        if TRIGGER.search(unit["text_raw"]):
            sources.append((number, key, interval.get("valid_from"), unit["text_raw"]))
    effective = {
        d: collections.Counter(v[1] for v in rows if v[1]).most_common(1)[0][0]
        for d, rows in by_doc.items()
        if any(v[1] for v in rows)
    }

    seen, out = set(), []
    for number, key, _valid_from, text in sources:
        flat = re.sub(r"\s+", " ", text).strip()
        if (number, flat.casefold()) in seen:
            continue
        seen.add((number, flat.casefold()))
        targets = sorted({d.upper() for d in DOC.findall(flat)} - {number})
        if not targets and NOISE.search(flat):
            continue
        match = DATE.search(flat)
        cutoff = (
            f"{int(match.group(3)):04d}-{int(match.group(2)):02d}-{int(match.group(1)):02d}"
            if match
            else effective.get(number)
        )
        base = {
            "source_document": number,
            "source_article": key,
            "cutoff": cutoff,
            "cutoff_basis": "DATE_IN_TEXT" if match else "SOURCE_DOCUMENT_EFFECTIVE_DATE",
            "text": flat[:700],
        }
        if not targets:
            out.append(dict(base, kind="CONTEXT_NEEDED", target_document="", check="NEEDS_READING"))
            continue
        for target in targets:
            position = flat.upper().find(target)
            before = flat[:position]
            partial = bool(PARTIAL.search(before))
            numbers = []
            for group in ARTICLES.findall(before):
                numbers += re.findall(r"\d+[a-zđ]?", group)
            item = dict(base, target_document=target, target_in_corpus=target in by_doc)
            rows = by_doc.get(target, [])
            if not partial:
                item["kind"] = "WHOLE"
                scope = rows
            elif numbers and not SUBARTICLE.search(before):
                item["kind"] = "PARTIAL_EXPLICIT"
                wanted = {f"{target}::article:{n}".casefold() for n in numbers}
                scope = [r for r in rows if r[0] and r[0].casefold() in wanted]
                item["target_articles"] = sorted(numbers)
            else:
                item["kind"] = "PARTIAL_TOPICAL"
                scope = []
                item["target_articles_still_valid_after_cutoff"] = len(
                    {r[0] for r in rows if cutoff and (r[3] != "KNOWN" or (r[2] or "") > cutoff)}
                )
            if not rows:
                item["check"] = "TARGET_NOT_IN_CORPUS"
            elif item["kind"] == "PARTIAL_TOPICAL" or not cutoff:
                item["check"] = "NEEDS_READING"
            elif not scope:
                item["check"] = "TARGET_ARTICLES_NOT_FOUND"
            elif any(near(r[2], cutoff) or near(r[1], cutoff) for r in scope):
                item["check"] = "REFLECTED"
            elif all(r[3] == "KNOWN" and r[2] and r[2] < cutoff for r in scope):
                item["check"] = "TARGET_ENDS_EARLIER"
            else:
                item["check"] = "NOT_REFLECTED"
                item["target_valid_to"] = sorted({str(r[2]) for r in scope})[:4]
            out.append(item)

    summary = collections.Counter((r["kind"], r["check"]) for r in out)
    args.out.mkdir(parents=True)
    report = {
        "status": "CANDIDATES_FOR_HUMAN_CHECK_NOT_VERIFIED",
        "corpus": "C1 v49 (logical_retrieval_units, checksum theo score_replay.UNITS_SHA256)",
        "documents_in_corpus": len(by_doc),
        "candidates": len(out),
        "by_kind_and_check": {f"{k}|{c}": n for (k, c), n in sorted(summary.items())},
        "limits": [
            "Regex có thể sót câu bãi bỏ diễn đạt khác và báo nhầm câu không phải bãi bỏ.",
            "Mốc mặc định là valid_from phổ biến nhất của văn bản nguồn; văn bản có nhiều mốc hiệu lực có thể lệch.",
            "PARTIAL_EXPLICIT bỏ qua bãi bỏ ở cấp khoản/điểm (xếp vào PARTIAL_TOPICAL).",
            "Không xác lập hiệu lực; chỉ so khoảng hiệu lực ghi trong corpus với câu chữ của văn bản nguồn.",
        ],
        "items": out,
        "responsible_person": "Trần Phúc Toàn",
    }
    (args.out / "partial_repeal_scan.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=1) + "\n", encoding="utf-8"
    )
    columns = [
        "kind",
        "check",
        "source_document",
        "source_article",
        "cutoff",
        "cutoff_basis",
        "target_document",
        "target_in_corpus",
        "target_articles",
        "target_articles_still_valid_after_cutoff",
        "target_valid_to",
        "text",
    ]
    with (args.out / "partial_repeal_candidates.csv").open(
        "w", encoding="utf-8", newline=""
    ) as handle:
        writer = csv.DictWriter(handle, fieldnames=columns)
        writer.writeheader()
        for item in sorted(
            out, key=lambda r: (r["check"] != "NOT_REFLECTED", r["kind"], r["source_document"])
        ):
            writer.writerow({c: item.get(c, "") for c in columns})
    print(json.dumps(report["by_kind_and_check"], ensure_ascii=False, indent=1))
    for item in out:
        if item["check"] == "NOT_REFLECTED":
            print(
                item["kind"],
                item["source_document"],
                "->",
                item["target_document"],
                item.get("target_articles", ""),
                "mốc",
                item["cutoff"],
                "valid_to",
                item.get("target_valid_to"),
            )
    print("--- PARTIAL_TOPICAL có đích trong corpus và còn Điều hiệu lực qua mốc:")
    for item in out:
        if item["kind"] == "PARTIAL_TOPICAL" and item.get(
            "target_articles_still_valid_after_cutoff"
        ):
            print(
                item["source_document"],
                "->",
                item["target_document"],
                "mốc",
                item["cutoff"],
                "Điều còn hiệu lực:",
                item["target_articles_still_valid_after_cutoff"],
                "|",
                item["text"][:150],
            )


if __name__ == "__main__":
    main()
