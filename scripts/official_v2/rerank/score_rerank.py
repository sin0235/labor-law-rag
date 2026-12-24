"""Chấm sau rerank (24/11/2026): xếp lại pool top-100 của từng hệ theo điểm reranker rồi tính Recall@k, MRR@10 và CI ghép cặp.

Đầu vào: `pools.json` ({query_id: {hệ: [Điều...]}} của `build_rerank_pairs.py`) và các tệp `scores_w*.jsonl` ({query_id, article, score}) của
`rerank_pairs.py`. Mỗi Điều của pool có đúng một điểm (unit đại diện); thiếu điểm hoặc trùng điểm thì dừng. Xếp lại: điểm giảm dần, hòa giữ thứ tự
pool. Rerank chỉ đổi thứ tự trong pool nên R@100 không đổi (độ phủ của pool). Chỉ số "credited" như `score_rankings.py`.
"""

from __future__ import annotations

import argparse
import collections
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.append(str(Path(__file__).resolve().parents[1] / "retrieval"))
import score_rankings as sr

from labor_law_rag.official.retrieval.combined import paired_diff, score_ranking, summarize

KS = (5, 10, 20, 50, 100)


def load_scores(paths: list[Path]) -> dict[tuple[str, str], float]:
    scores: dict[tuple[str, str], float] = {}
    for path in paths:
        for line in path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            row = json.loads(line)
            key = (row["query_id"], row["article"])
            if key in scores:
                raise SystemExit(f"điểm trùng cho {key}")
            scores[key] = row["score"]
    return scores


def rerank(pool: list[str], query_id: str, scores: dict[tuple[str, str], float]) -> list[str]:
    missing = [a for a in pool if (query_id, a) not in scores]
    if missing:
        raise SystemExit(f"{query_id}: thiếu điểm cho {len(missing)} Điều, ví dụ {missing[:2]}")
    order = sorted(range(len(pool)), key=lambda i: (-scores[(query_id, pool[i])], i))
    return [pool[i] for i in order]


def mrr10(ranked: list[str], gold: set[str], neighbors) -> float:
    for i, art in enumerate(ranked[:10]):
        if art in gold or neighbors.get(art, set()) & gold:
            return 1.0 / (i + 1)
    return 0.0


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--pools", type=Path, required=True)
    parser.add_argument("--scores", nargs="+", type=Path, required=True)
    parser.add_argument("--set", default="test_b")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    pools = json.loads(args.pools.read_text("utf-8"))
    scores = load_scores(args.scores)
    neighbors = sr.read_neighbors(args.root)
    rows = [
        json.loads(x)
        for x in (args.root / "datasets" / f"{args.set}.jsonl").read_text("utf-8").splitlines()
    ]
    systems = sorted(next(iter(pools.values())))
    agg = collections.defaultdict(list)
    strata = collections.defaultdict(lambda: collections.defaultdict(list))
    for r in rows:
        gold = set(r["gold"])
        for system in systems:
            pool = pools[r["query_id"]][system]
            for stage, ranked in (("pre", pool), ("post", rerank(pool, r["query_id"], scores))):
                values = score_ranking(ranked, gold, neighbors, ks=KS)
                values["MRR@10"] = mrr10(ranked, gold, neighbors)
                for key in [f"R@{k} credited" for k in KS] + ["MRR@10"]:
                    agg[f"{system} {stage} {key}"].append(values[key])
                    strata[r["stratum"]][f"{system} {stage} {key}"].append(values[key])
    out = {"n": len(rows), "set": args.set, "overall": summarize(agg), "pairs": {}, "strata": {}}
    metrics = [f"R@{k} credited" for k in (10, 20, 50)] + ["MRR@10"]
    for system in systems:  # tác dụng của rerank trong từng hệ
        out["pairs"][f"{system} post:pre"] = {
            m: paired_diff(agg[f"{system} post {m}"], agg[f"{system} pre {m}"]) for m in metrics
        }
    for a in systems:  # so sánh giữa các hệ ở hai giai đoạn
        for b in systems:
            if a < b:
                for stage in ("pre", "post"):
                    out["pairs"][f"{a}:{b} {stage}"] = {
                        m: paired_diff(agg[f"{a} {stage} {m}"], agg[f"{b} {stage} {m}"])
                        for m in metrics
                    }
    for stratum, items in sorted(strata.items()):
        out["strata"][stratum] = {
            "n": len(next(iter(items.values()))),
            **{k: sum(v) / len(v) for k, v in items.items()},
        }
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "results.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), "utf-8")
    print(f"n={len(rows)} scores={len(scores)}")
    for system in systems:
        for stage in ("pre", "post"):
            cells = " | ".join(
                f"{m.replace(' credited', '')} {out['overall'][f'{system} {stage} {m}']['mean']:.3f}"
                for m in ("R@10 credited", "R@50 credited", "R@100 credited", "MRR@10")
            )
            print(f"{system:22s} {stage:4s} {cells}")


if __name__ == "__main__":
    main()
