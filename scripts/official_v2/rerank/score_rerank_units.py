"""Chấm phép kiểm "unit đại diện" (25/11/2026): so rerank một unit đại diện với rerank max-pool trên mọi unit còn hiệu lực của Điều.

Điểm một Điều ở chế độ max-pool = max(điểm unit đại diện của lượt chính, điểm các unit chấm thêm). So hai chế độ cho hai hệ trên nhóm khó, nhóm đối chứng
và hợp của chúng, kèm hiệu ghép cặp và CI. Nhóm khó được chọn theo kết quả (gold ngoài top-10) nên hiệu trong nhóm đó chịu hồi quy về trung bình;
so với nhóm đối chứng cùng cỡ để tách tác dụng thật của max-pool.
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
import score_rerank as rr

from labor_law_rag.official.retrieval.combined import paired_diff, score_ranking, summarize

METRICS = ("R@10 credited", "R@20 credited", "R@50 credited", "MRR@10")


def read_unit_scores(paths: list[Path]) -> dict[tuple[str, str], tuple[str, float]]:
    out: dict[tuple[str, str], tuple[str, float]] = {}
    for path in paths:
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                d = json.loads(line)
                key = (d["query_id"], d["unit_id"])
                if key in out:
                    raise SystemExit(f"điểm trùng cho {key}")
                out[key] = (d["article"], d["score"])
    return out


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--pools", type=Path, required=True)
    parser.add_argument("--rep-pairs", type=Path, required=True)
    parser.add_argument("--rep-scores", nargs="+", type=Path, required=True)
    parser.add_argument("--new-scores", nargs="+", type=Path, required=True)
    parser.add_argument("--new-pairs", type=Path, required=True)
    parser.add_argument("--selection", type=Path, required=True)
    parser.add_argument("--systems", nargs="+", required=True)
    parser.add_argument("--set", default="test_b")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    pools = json.loads(args.pools.read_text("utf-8"))
    rep_scores = rr.load_scores(args.rep_scores)
    new = read_unit_scores(args.new_scores)
    expected = {
        (d["query_id"], d["unit_id"])
        for d in map(json.loads, args.new_pairs.read_text("utf-8").splitlines())
    }
    if set(new) != expected:
        raise SystemExit(f"điểm chấm thêm lệch cặp dự kiến: có {len(new)}, cần {len(expected)}")
    best = dict(rep_scores)  # (query, Điều) -> điểm lớn nhất
    for (q, _), (art, score) in new.items():
        best[(q, art)] = max(best.get((q, art), -1.0), score)
    selection = json.loads(args.selection.read_text("utf-8"))
    groups = {"hard": set(selection["hard"]), "control": set(selection["control"])}
    groups["all"] = groups["hard"] | groups["control"]
    neighbors = sr.read_neighbors(args.root)
    rows = {
        r["query_id"]: r
        for r in map(
            json.loads,
            (args.root / "datasets" / f"{args.set}.jsonl").read_text("utf-8").splitlines(),
        )
    }
    agg = {g: collections.defaultdict(list) for g in groups}
    for q in sorted(groups["all"]):
        r = rows[q]
        gold = set(r["gold"])
        for system in args.systems:
            pool = pools[q][system]
            for mode, table in (("pre", None), ("rep", rep_scores), ("max", best)):
                ranked = pool if table is None else rr.rerank(pool, q, table)
                v = score_ranking(ranked, gold, neighbors, ks=rr.KS)
                v["MRR@10"] = rr.mrr10(ranked, gold, neighbors)
                for g, members in groups.items():
                    if q in members:
                        for m in METRICS:
                            agg[g][f"{system} {mode} {m}"].append(v[m])
    out = {"groups": {g: len(m) for g, m in groups.items()}, "overall": {}, "pairs": {}}
    for g in groups:
        out["overall"][g] = summarize(agg[g])
        out["pairs"][g] = {}
        for system in args.systems:
            out["pairs"][g][f"{system} max:rep"] = {
                m: paired_diff(agg[g][f"{system} max {m}"], agg[g][f"{system} rep {m}"])
                for m in METRICS
            }
        if len(args.systems) == 2:
            a, b = args.systems
            for mode in ("rep", "max"):
                out["pairs"][g][f"{a}:{b} {mode}"] = {
                    m: paired_diff(agg[g][f"{a} {mode} {m}"], agg[g][f"{b} {mode} {m}"])
                    for m in METRICS
                }
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "results.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), "utf-8")
    for g in groups:
        print(f"== {g} n={out['groups'][g]}")
        for system in args.systems:
            row = " | ".join(
                f"{mode} R@10 {out['overall'][g][f'{system} {mode} R@10 credited']['mean']:.3f}"
                for mode in ("pre", "rep", "max")
            )
            d = out["pairs"][g][f"{system} max:rep"]["R@10 credited"]
            print(
                f"  {system:22s} {row} | max-rep {d['diff']:+.3f} [{d['lo']:+.3f};{d['hi']:+.3f}]"
            )
        if len(args.systems) == 2:
            a, b = args.systems
            for mode in ("rep", "max"):
                d = out["pairs"][g][f"{a}:{b} {mode}"]["R@10 credited"]
                print(
                    f"  {a} so {b} ({mode}) R@10 {d['diff']:+.3f} [{d['lo']:+.3f};{d['hi']:+.3f}]"
                )


if __name__ == "__main__":
    main()
