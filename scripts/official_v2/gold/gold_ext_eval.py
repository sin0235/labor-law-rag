"""Chấm B0, C1, P1 trên gold mở rộng bằng LLM (25/11/2026). Gold mở rộng = gold trích dẫn cộng Điều được bộ chấm kết luận là "can_cu".

Chỉ là phân tích độ nhạy, không thay bảng chính: gold mở rộng do mô hình chấm (không phải rà soát thủ công) và được dựng sau khi xem kết quả. Báo
R@10 theo gold mở rộng (tỉ lệ Điều gold mở rộng nằm trong top-10) và Success@10 (có ít nhất một Điều gold mở rộng trong top-10), trước và sau rerank,
kèm hiệu ghép cặp giữa các hệ. Chỉ tính các câu có đủ phán quyết cho mọi Điều ứng viên.
"""

from __future__ import annotations

import argparse
import collections
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.append(str(Path(__file__).resolve().parents[1] / "rerank"))
import gold_ext_llm as ge
import score_rerank as rr

from labor_law_rag.official.retrieval.combined import paired_diff, summarize


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--ext-dir", type=Path, required=True)
    p.add_argument("--model", default="ag/gemini-4-hydrogen-high")
    p.add_argument("--pools", type=Path, required=True)
    p.add_argument("--scores", nargs="+", type=Path, required=True)
    p.add_argument("--out", type=Path, required=True)
    args = p.parse_args()
    verdict = ge.verdicts_of(args.ext_dir / f"results_{args.model.replace('/', '_')}.jsonl")
    cands = {
        r["query_id"]: r
        for r in map(
            json.loads, (args.ext_dir / "candidates.jsonl").read_text("utf-8").splitlines()
        )
    }
    pools = json.loads(args.pools.read_text("utf-8"))
    scores = rr.load_scores(args.scores)
    complete = [q for q, r in cands.items() if all((q, a) in verdict for a in r["candidates"])]
    systems = sorted(next(iter(pools.values())))
    stat = collections.Counter()
    agg = collections.defaultdict(list)
    for q in complete:
        r = cands[q]
        gold = set(r["gold"])
        ext = gold | {a for a in r["candidates"] if verdict[(q, a)] == "can_cu"}
        stat["queries"] += 1
        stat["gold"] += len(gold)
        stat["gold_can_cu"] += sum(verdict[(q, g)] == "can_cu" for g in gold)
        stat["non_gold_candidates"] += len(r["candidates"]) - len(gold & set(r["candidates"]))
        stat["added_gold"] += len(ext - gold)
        stat["queries_with_added"] += bool(ext - gold)
        for s in systems:
            pool = pools[q][s]
            for stage, ranked in (("pre", pool), ("post", rr.rerank(pool, q, scores))):
                top = set(ranked[:10])
                for name, g in (("strict", gold), ("ext", ext)):
                    agg[f"{s} {stage} {name} R@10"].append(len(g & top) / len(g))
                    agg[f"{s} {stage} {name} S@10"].append(float(bool(g & top)))
    out = {"stat": dict(stat), "overall": summarize(agg), "pairs": {}}
    for a in systems:
        for b in systems:
            if a < b:
                for stage in ("pre", "post"):
                    out["pairs"][f"{a}:{b} {stage}"] = {
                        f"{n} {m}": paired_diff(
                            agg[f"{a} {stage} {n} {m}"], agg[f"{b} {stage} {n} {m}"]
                        )
                        for n in ("strict", "ext")
                        for m in ("R@10", "S@10")
                    }
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "results.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), "utf-8")
    print(json.dumps(out["stat"], ensure_ascii=False))
    for s in systems:
        row = " | ".join(
            f"{stage} {n} R@10 {out['overall'][f'{s} {stage} {n} R@10']['mean']:.3f} S@10 {out['overall'][f'{s} {stage} {n} S@10']['mean']:.3f}"
            for stage in ("pre", "post")
            for n in ("strict", "ext")
        )
        print(f"{s:22s} {row}")


if __name__ == "__main__":
    main()
