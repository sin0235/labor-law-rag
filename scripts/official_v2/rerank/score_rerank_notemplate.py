"""Chấm sau rerank có lọc Điều biểu mẫu khỏi pool (25/11/2026): phép chấm độ nhạy, không thay luật chấm mặc định.

Lý do: bộ bóc tách giữ mọi "Điều" lặp nhãn trong phụ lục thành mục `~n` (xem `provisions.py`), và `units.build` đưa chúng vào kho truy hồi
với tiêu đề "Điều N" như Điều thật. Một phần là biểu mẫu điền trống (mẫu quyết định, đơn) chứ không phải quy phạm.

Nhận diện biểu mẫu: `kind == article`, nhãn có `~` và văn bản có dòng chấm điền (`…` từ 3 lần trở lên hoặc `.` từ 6 lần trở lên). Đây là heuristic:
mục `~` không có chuỗi chấm điền (ví dụ quy chế đính kèm có Điều thật) không bị lọc. Pool sau lọc có thể ngắn hơn 100 Điều; thứ tự còn lại giữ nguyên.
Điểm reranker dùng lại nguyên, vì rerank chấm từng cặp độc lập (Điều bị lọc chỉ làm pool ngắn đi).

Dùng: giống `score_rerank.py` (cùng đối số `--root --pools --scores --set --out`); thêm `--keep-template-list` để ghi danh sách Điều bị lọc.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import score_rerank

FILL = re.compile(r"(…{3,}|\.{6,})")


def template_articles(root: Path) -> set[str]:
    """Khóa Điều (`doc:nhãn`, cùng dạng với pool) của các mục `~` có chuỗi chấm điền."""
    found: set[str] = set()
    with (root / "provisions.jsonl").open(encoding="utf-8") as handle:
        for line in handle:
            row = json.loads(line)
            if row["kind"] == "article" and "~" in row["label"] and FILL.search(row["text"]):
                found.add(f"{row['doc_id']}:{row['label']}")
    return found


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--pools", type=Path, required=True)
    parser.add_argument("--scores", nargs="+", type=Path, required=True)
    parser.add_argument("--set", default="test_b")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    drop = template_articles(args.root)
    pools = json.loads(args.pools.read_text("utf-8"))
    removed = total = 0
    filtered: dict = {}
    for query_id, systems in pools.items():
        filtered[query_id] = {}
        for system, pool in systems.items():
            kept = [a for a in pool if a not in drop]
            removed += len(pool) - len(kept)
            total += len(pool)
            filtered[query_id][system] = kept
    args.out.mkdir(parents=True, exist_ok=True)
    pools_path = args.out / "pools_notemplate.json"
    pools_path.write_text(json.dumps(filtered, ensure_ascii=False), "utf-8")
    (args.out / "template_filter.json").write_text(
        json.dumps(
            {
                "template_articles": len(drop),
                "pool_slots": total,
                "removed_slots": removed,
                "removed_share": removed / total,
            },
            ensure_ascii=False,
            indent=1,
        ),
        "utf-8",
    )
    print(
        f"Điều biểu mẫu nhận diện: {len(drop)}; bỏ {removed}/{total} chỗ trong pool ({removed / total:.3%})"
    )
    sys.argv = [
        "score_rerank.py",
        "--root", str(args.root),
        "--pools", str(pools_path),
        "--scores", *map(str, args.scores),
        "--set", args.set,
        "--out", str(args.out),
    ]  # fmt: skip
    score_rerank.main()


if __name__ == "__main__":
    main()
