"""Dựng cặp để kiểm ảnh hưởng của "unit đại diện" lên rerank (25/11/2026).

Lượt rerank chính chỉ chấm một unit đại diện (BM25 cao nhất) mỗi Điều. Phép kiểm này chấm mọi unit còn hiệu lực của mọi Điều trong pool
của hai hệ A và B cho một tập câu, rồi lấy điểm lớn nhất theo Điều (như proposal). Tập câu gồm: (1) nhóm khó: câu có Điều gold nằm trong pool A,
không nằm trong pool B và sau rerank (một unit) của A xếp ngoài top-10; (2) nhóm đối chứng cùng cỡ lấy ngẫu nhiên (seed 7) từ các câu còn lại, để
tách tác dụng của max-pool khỏi hồi quy về trung bình của nhóm chọn theo kết quả. Chỉ ghi các cặp chưa có điểm (không lặp unit đại diện).
Ghi `pairs.jsonl` và `selection.json`.
"""

from __future__ import annotations

import argparse
import json
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import score_rerank as rr

from labor_law_rag.official.corpus.validity import in_force
from labor_law_rag.official.retrieval.exact_reference import ExactReference


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--pools", type=Path, required=True)
    parser.add_argument(
        "--rep-pairs", type=Path, required=True, help="pairs.jsonl của lượt một unit đại diện"
    )
    parser.add_argument("--scores", nargs="+", type=Path, required=True)
    parser.add_argument("--set", default="test_b")
    parser.add_argument("--system-a", required=True)
    parser.add_argument("--system-b", required=True)
    parser.add_argument("--seed", type=int, default=7)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    pools = json.loads(args.pools.read_text("utf-8"))
    scores = rr.load_scores(args.scores)
    rep = {}
    for line in args.rep_pairs.read_text("utf-8").splitlines():
        d = json.loads(line)
        rep[(d["query_id"], d["article"])] = d["unit_id"]
    rows = [
        json.loads(x)
        for x in (args.root / "datasets" / f"{args.set}.jsonl").read_text("utf-8").splitlines()
    ]
    hard = []
    for r in rows:
        q = r["query_id"]
        pa, pb = pools[q][args.system_a], set(pools[q][args.system_b])
        post = rr.rerank(pa, q, scores)
        if any(g in pa and g not in pb and post.index(g) >= 10 for g in r["gold"]):
            hard.append(q)
    rest = [r["query_id"] for r in rows if r["query_id"] not in set(hard)]
    control = random.Random(args.seed).sample(rest, len(hard))
    exact = ExactReference(args.root)
    qtime = {r["query_id"]: r["query_time"] for r in rows}
    args.out.mkdir(parents=True, exist_ok=True)
    n = 0
    with (args.out / "pairs.jsonl").open("w", encoding="utf-8") as sink:
        for q in hard + control:
            arts = list(dict.fromkeys(pools[q][args.system_a] + pools[q][args.system_b]))
            for art in arts:
                units = exact.units_of.get(art, [])
                live = [u for u in units if in_force(exact.validity_of[u], qtime[q])] or units
                for u in live:
                    if u != rep.get((q, art)):
                        sink.write(json.dumps({"query_id": q, "article": art, "unit_id": u}) + "\n")
                        n += 1
    (args.out / "selection.json").write_text(
        json.dumps({"hard": hard, "control": control, "seed": args.seed, "pairs": n}), "utf-8"
    )
    print(json.dumps({"hard": len(hard), "control": len(control), "pairs": n}))


if __name__ == "__main__":
    main()
