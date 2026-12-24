"""Dựng `documents.jsonl` và `relations.jsonl` từ thư mục crawl vbpl (ledger + archive), không lọc nội dung.

Mỗi id lấy dòng ledger mới nhất không lỗi (FOUND hoặc NOT_FOUND), nên chạy lại để thử mục FAILED không gây trùng.
"""

from __future__ import annotations

import argparse
import collections
import gzip
import json
import re
from pathlib import Path

from labor_law_rag.official.legal_relations.relations import document_relations

from .validity import document_validity

MIN_TEXT_CHARS = 500


def has_text(data: dict) -> bool:
    """Có nội dung dùng được: cờ `hasContent`, hoặc HTML của `documentContent` có đủ chữ (cờ sai ở 21 văn bản,
    đo 18/11/2026, ví dụ 87/2017/TT-BTC có hơn 100.000 ký tự nhưng `hasContent` là False)."""
    if data.get("hasContent"):
        return True
    html = (data.get("documentContent") or {}).get("content") or ""
    return len(re.sub(r"\s+", "", re.sub(r"<[^>]+>", " ", html))) >= MIN_TEXT_CHARS


def latest_rows(crawl_dirs: list[Path]) -> dict[str, tuple[dict, Path]]:
    """id -> (dòng ledger tốt nhất, thư mục shard). FOUND/NOT_FOUND thắng FAILED; trong cùng loại lấy dòng sau."""
    best: dict[str, tuple[dict, Path]] = {}
    for folder in crawl_dirs:
        ledger = folder / "ledger.jsonl"
        if not ledger.exists():
            continue
        for line in ledger.read_text(encoding="utf-8").splitlines():
            if not line:
                continue
            row = json.loads(line)
            old = best.get(row["id"])
            if old is None or row["status"] != "FAILED" or old[0]["status"] == "FAILED":
                best[row["id"]] = (row, folder)
    return best


def build(crawl_dirs: list[Path], out: Path, expected_ids: list[str] | None = None) -> dict:
    out.mkdir(parents=True, exist_ok=True)
    rows = latest_rows(crawl_dirs)
    stats = {
        "status": collections.Counter(),
        "eff_status": collections.Counter(),
        "major": collections.Counter(),
        "relation_type": collections.Counter(),
        "end_unknown": 0,
        "no_valid_from": 0,
        "no_content": 0,
    }
    with (
        (out / "documents.jsonl").open("w", encoding="utf-8") as docs,
        (out / "relations.jsonl").open("w", encoding="utf-8") as rels,
    ):
        for doc_id, (row, folder) in sorted(rows.items()):
            stats["status"][row["status"]] += 1
            if row["status"] != "FOUND":
                continue
            archive = folder / "archive" / f"{doc_id}.json.gz"
            data = json.loads(gzip.decompress(archive.read_bytes()))["data"]
            validity = document_validity(data)
            majors = [m.get("name") for m in data.get("documentMajors") or []]
            doc_type = data.get("docType") or {}
            has_content = has_text(data)
            docs.write(
                json.dumps(
                    {
                        "id": doc_id,
                        "number": data.get("docNum"),
                        "title": data.get("title"),
                        "doc_type": doc_type.get("name"),
                        "doc_type_code": doc_type.get("code"),
                        "issue_date": (data.get("issueDate") or "")[:10] or None,
                        "valid_from": validity["valid_from"],
                        "valid_to": validity["valid_to"],
                        "eff_status": validity["status"],
                        "end_known": validity["end_known"],
                        "agency": data.get("agencyName"),
                        "majors": majors,
                        "fields": [f.get("name") for f in data.get("documentFields") or []],
                        "has_content": has_content,
                        "sha256": row["sha256"],
                        "archive": str(archive),
                    },
                    ensure_ascii=False,
                )
                + "\n"
            )
            for edge in document_relations(doc_id, data):
                rels.write(json.dumps(edge, ensure_ascii=False) + "\n")
                stats["relation_type"][edge["type"]] += 1
            stats["eff_status"][validity["status"]] += 1
            stats["major"].update(majors or ["(trống)"])
            stats["end_unknown"] += not validity["end_known"]
            stats["no_valid_from"] += validity["valid_from"] is None
            stats["no_content"] += not has_content
    summary = {k: dict(v) if isinstance(v, collections.Counter) else v for k, v in stats.items()}
    summary["ids_in_ledger"] = len(rows)
    if expected_ids is not None:
        summary["expected_ids"] = len(expected_ids)
        summary["ids_without_final_row"] = sorted(set(expected_ids) - set(rows))[:20]
        summary["ids_without_final_row_count"] = len(set(expected_ids) - set(rows))
    (out / "summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return summary


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--crawl-dir", type=Path, nargs="+", required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--ids-file", type=Path, help="ids.json để kiểm đủ id")
    args = parser.parse_args()
    expected = json.loads(args.ids_file.read_text()) if args.ids_file else None
    print(json.dumps(build(args.crawl_dir, args.out, expected), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
