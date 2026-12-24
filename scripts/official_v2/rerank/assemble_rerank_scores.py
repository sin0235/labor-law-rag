"""Ghép điểm reranker cho một bộ pool từ nhiều lượt chạy (26/11/2026).

Điểm chỉ được dùng khi trùng cả (query_id, article, unit_id) với cặp của bộ pool (`--pairs`): unit đại diện của cùng một Điều có thể khác giữa
các bộ câu hỏi, nên không ghép theo (query_id, article). Đầu ra: `scores.jsonl` (đúng một điểm mỗi cặp có điểm), `pools_covered.json`
(chỉ giữ các hệ đủ điểm cho mọi câu) và `assemble.json` (số cặp thiếu theo hệ, độ lệch lớn nhất giữa các điểm trùng khóa).
"""

from __future__ import annotations

import argparse
import collections
import json
from pathlib import Path


def rows(path: Path):
    with path.open(encoding="utf-8") as handle:
        for line in handle:
            if line.strip():
                yield json.loads(line)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pairs", type=Path, required=True)
    parser.add_argument("--pools", type=Path, required=True)
    parser.add_argument("--scores", nargs="+", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    wanted = {(r["query_id"], r["article"]): r["unit_id"] for r in rows(args.pairs)}
    found: dict[tuple[str, str], float] = {}
    repeated, max_gap = 0, 0.0
    for path in args.scores:
        for r in rows(path):
            key = (r["query_id"], r["article"])
            if wanted.get(key) != r["unit_id"]:
                continue
            if key in found:
                repeated += 1
                max_gap = max(max_gap, abs(found[key] - r["score"]))
            else:
                found[key] = r["score"]
    pools = json.loads(args.pools.read_text("utf-8"))
    missing: collections.Counter = collections.Counter()
    systems = sorted(next(iter(pools.values())))
    for query_id, by_system in pools.items():
        for system in systems:
            missing[system] += sum((query_id, a) not in found for a in by_system[system])
    covered = [s for s in systems if not missing[s]]
    args.out.mkdir(parents=True, exist_ok=True)
    with (args.out / "scores.jsonl").open("w", encoding="utf-8") as sink:
        for (query_id, article), score in found.items():
            record = {
                "query_id": query_id,
                "article": article,
                "unit_id": wanted[(query_id, article)],
                "score": score,
            }
            sink.write(json.dumps(record, ensure_ascii=False) + "\n")
    kept = {q: {s: v[s] for s in covered} for q, v in pools.items()}
    (args.out / "pools_covered.json").write_text(json.dumps(kept, ensure_ascii=False), "utf-8")
    summary = {
        "pairs_wanted": len(wanted),
        "pairs_scored": len(found),
        "covered_systems": covered,
        "missing_by_system": dict(missing),
        "repeated_keys": repeated,
        "max_score_gap_repeated": max_gap,
        "score_files": [str(p) for p in args.scores],
    }
    (args.out / "assemble.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=1), "utf-8"
    )
    print(json.dumps({k: v for k, v in summary.items() if k != "score_files"}, ensure_ascii=False))


if __name__ == "__main__":
    main()
