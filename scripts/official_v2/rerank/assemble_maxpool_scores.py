"""Ghép điểm reranker theo Điều bằng max-pool trên mọi unit còn hiệu lực (proposal mục 2.2.3) (26/11/2026).

Đầu ra cùng dạng `scores.jsonl` của `assemble_rerank_scores.py` ({query_id, article, unit_id, score}), với `unit_id`
là unit đạt điểm cao nhất (hòa giữ thứ tự trong `units.jsonl`). Điều không còn unit hiệu lực tại ngày hỏi thì xét mọi
unit, như `build_rerank_pairs.py`. Thiếu điểm của bất kỳ cặp nào thì dừng, không ghi đầu ra một phần.
"""

from __future__ import annotations

import argparse
import collections
import json
from pathlib import Path

from labor_law_rag.official.corpus.validity import in_force


def _rows(path: Path):
    with path.open(encoding="utf-8") as handle:
        for line in handle:
            if line.strip():
                yield json.loads(line)


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--pools", type=Path, required=True)
    parser.add_argument("--scores", type=Path, nargs="+", required=True)
    parser.add_argument("--set", required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)

    questions = list(_rows(args.root / "datasets" / f"{args.set}.jsonl"))
    pools = json.loads(args.pools.read_text("utf-8"))
    articles = {a for q in questions for pool in pools[q["query_id"]].values() for a in pool}
    units: dict[str, list[dict]] = collections.defaultdict(list)
    for u in _rows(args.root / "units.jsonl"):
        article = f"{u['doc_id']}:{u['provision_id'].split(':', 2)[2]}"
        if article in articles:
            units[article].append(
                {k: u[k] for k in ("unit_id", "valid_from", "valid_to", "end_known")}
            )
    wanted = {q["query_id"] for q in questions}
    scores: dict[tuple[str, str], float] = {}
    for path in args.scores:
        for row in _rows(path):
            if row["query_id"] in wanted:
                scores.setdefault((row["query_id"], row["unit_id"]), row["score"])

    out, missing = [], 0
    for q in questions:
        qid, date = q["query_id"], q["query_time"]
        for article in dict.fromkeys(a for pool in pools[qid].values() for a in pool):
            live = [u for u in units[article] if in_force(u, date)] or units[article]
            found = [
                (u["unit_id"], scores[qid, u["unit_id"]])
                for u in live
                if (qid, u["unit_id"]) in scores
            ]
            if not live or len(found) < len(live):
                missing += max(len(live) - len(found), 1)
                continue
            unit, score = max(found, key=lambda item: item[1])
            out.append({"query_id": qid, "article": article, "unit_id": unit, "score": score})
    if missing:
        raise SystemExit(f"thiếu {missing} điểm (câu, unit), chưa ghép được max-pool")
    args.out.mkdir(parents=True, exist_ok=True)
    with (args.out / "scores.jsonl").open("w", encoding="utf-8") as sink:
        for row in out:
            sink.write(json.dumps(row, ensure_ascii=False) + "\n")
    print(f"{args.set}: {len(out)} cặp (câu, Điều) đã max-pool")


if __name__ == "__main__":
    main()
