"""Parse câu hỏi đáp của Chính sách Online từ thư mục crawl thành `qa.jsonl`, giữ mọi câu (không lọc chủ đề).

`query_id` dùng cùng cách sinh với lớp cũ (`official-qa:` + sha256(URL)[:20]) để đối chiếu với nhãn cũ.
Câu không bóc được ghi `parse_status` kèm lý do, không bỏ.
"""

from __future__ import annotations

import argparse
import collections
import gzip
import hashlib
import json
import re
from pathlib import Path

from labor_law_rag.evaluation.source_qa import extract_official_qa


def publication_date(text: str | None) -> str | None:
    match = re.search(r"(\d{2})/(\d{2})/(\d{4})", text or "")
    return f"{match[3]}-{match[2]}-{match[1]}" if match else None


def build(crawl_dir: Path, out: Path) -> dict:
    out.mkdir(parents=True, exist_ok=True)
    last: dict[str, dict] = {}
    for line in (crawl_dir / "ledger.jsonl").read_text(encoding="utf-8").splitlines():
        row = json.loads(line)
        if row["role"] != "QA":
            continue
        old = last.get(row["source_url"])
        if old is None or row["status"] == "DOWNLOADED":
            last[row["source_url"]] = row
    stats = collections.Counter()
    with (out / "qa.jsonl").open("w", encoding="utf-8") as sink:
        for url, row in sorted(last.items()):
            query_id = "official-qa:" + hashlib.sha256(url.encode()).hexdigest()[:20]
            item = {
                "query_id": query_id,
                "source_url": url,
                "title": row.get("title"),
                "publication_date": publication_date(row.get("publication_text")),
                "field_ids": row.get("field_ids"),
                "sha256": row.get("sha256"),
            }
            if row["status"] != "DOWNLOADED":
                item["parse_status"] = "NOT_DOWNLOADED"
            else:
                raw = (
                    crawl_dir / "qa" / f"{hashlib.sha256(url.encode()).hexdigest()[:20]}.html.gz"
                ).read_bytes()
                try:
                    extracted = extract_official_qa(gzip.decompress(raw), url)
                    item |= {
                        "question": extracted["question"],
                        "answer": extracted["reference_answer"],
                        "parse_status": "OK",
                    }
                except (ValueError, UnicodeError, KeyError) as error:
                    # Trang chưa có phần trả lời (không có .detail__reply) là câu chưa được trả lời, không phải lỗi bóc.
                    no_answer = ".detail__reply" in str(error)
                    item["parse_status"] = (
                        "NO_ANSWER" if no_answer else f"PARSE_FAILED: {error}"[:120]
                    )
            stats[item["parse_status"].split(":")[0]] += 1
            sink.write(json.dumps(item, ensure_ascii=False) + "\n")
    return dict(stats)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--crawl-dir", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(build(args.crawl_dir, args.out), ensure_ascii=False))


if __name__ == "__main__":
    main()
