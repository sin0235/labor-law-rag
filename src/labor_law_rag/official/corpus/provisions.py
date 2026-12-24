"""Bóc Điều của mọi văn bản có nội dung trong `documents.jsonl` thành `provisions.jsonl` (không lọc phạm vi).

Mỗi dòng là một Điều: khóa `số hiệu::article:nhãn` cùng dạng với nhãn gold. Nhãn Điều lặp trong cùng văn bản (phụ lục,
mẫu biểu) lấy hậu tố `~2`, `~3` để khóa duy nhất. Chạy song song theo văn bản.
"""

from __future__ import annotations

import argparse
import collections
import gzip
import json
from multiprocessing import Pool
from pathlib import Path

from .body_end import trim_doc_rows
from .structure import parse_provisions


def _work(args: tuple[dict, str]) -> tuple[dict, list[dict], str | None]:
    doc, archive = args
    try:
        data = json.loads(gzip.decompress(Path(archive).read_bytes()))["data"]
        content = (data.get("documentContent") or {}).get("content") or ""
        arts = parse_provisions(content)
    except Exception as error:  # noqa: BLE001 - ghi lại lỗi theo văn bản, không dừng cả lượt
        return doc, [], f"{type(error).__name__}: {error}"[:120]
    seen = collections.Counter()
    rows = []
    for art in arts:
        seen[art["label"]] += 1
        label = art["label"] if seen[art["label"]] == 1 else f"{art['label']}~{seen[art['label']]}"
        kind = art["kind"]
        rows.append(
            {
                "kind": kind,
                "provision_id": f"{doc['id']}:{kind}:{label}",
                "article_key": f"{doc['number']}::{'doc' if kind == 'whole' else f'{kind}:{label}'}",
                "doc_id": doc["id"],
                "doc_number": doc["number"],
                "label": label,
                "heading": art["heading"],
                "chapter": art["chapter"],
                "section": art["section"],
                "text": art["text"],
                "clauses": art["clauses"],
            }
        )
    # phần sau thân văn bản (nơi nhận, chữ ký, phụ lục) tách khỏi Điều cuối thành dòng `appendix` (23/11/2026)
    rows, _ = trim_doc_rows(rows)
    return doc, rows, None


def build(documents: Path, out: Path, processes: int = 10) -> dict:
    docs = [json.loads(line) for line in documents.read_text(encoding="utf-8").splitlines()]
    todo = [(d, d["archive"]) for d in docs if d["has_content"] and d["number"]]
    stats = collections.Counter()
    zero_by_type = collections.Counter()
    with Pool(processes) as pool, out.open("w", encoding="utf-8") as sink:
        for doc, rows, error in pool.imap_unordered(_work, todo, chunksize=64):
            stats["docs"] += 1
            if error:
                stats["errors"] += 1
            elif not rows:
                stats["docs_without_article"] += 1
                zero_by_type[doc["doc_type"]] += 1
            for row in rows:
                stats["articles"] += 1
                sink.write(json.dumps(row, ensure_ascii=False) + "\n")
    summary = dict(stats) | {
        "docs_in_ledger": len(docs),
        "docs_without_content_or_number": len(docs) - len(todo),
        "docs_without_article_by_type": dict(zero_by_type.most_common(8)),
    }
    out.with_suffix(".summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return summary


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--documents", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--processes", type=int, default=10)
    args = parser.parse_args()
    print(json.dumps(build(args.documents, args.out, args.processes), ensure_ascii=False))


if __name__ == "__main__":
    main()
