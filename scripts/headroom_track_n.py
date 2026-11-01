"""Headroom của pool và sức phát hiện (MDE) cho các phép so Track N; chỉ đọc output đã có."""

from __future__ import annotations

import argparse
import gzip
import json
import math
from pathlib import Path
from statistics import mean, pstdev

from labor_law_rag.evaluation.source_runtime import _retrieval_keys


def _norm(key):
    number, article = key.split("::article:", 1)
    return f"{number.upper()}::article:{article}"


def _first_rank(keys, gold):
    seen = []
    for key in keys:
        if key is not None and key not in seen:
            seen.append(key)
    return next((i for i, key in enumerate(seen, 1) if key in gold), None)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runs", type=Path, nargs="+", required=True)
    parser.add_argument("--labels", type=Path, required=True)
    parser.add_argument("--b0-metadata", type=Path, required=True)
    parser.add_argument("--gate-diagnosis", type=Path, required=True)
    parser.add_argument("--scored", type=Path, required=True)
    args = parser.parse_args(argv)
    classes = json.loads(args.gate_diagnosis.read_text(encoding="utf-8"))["per_article"]
    labels = {
        r["query_id"]: [_norm(k) for k in r["source_article_keys"]]
        for r in map(json.loads, args.labels.open(encoding="utf-8"))
    }
    reachable = {
        q for q, keys in labels.items() if any(classes[k]["class"] == "REACHABLE" for k in keys)
    }
    b0 = [json.loads(line) for line in args.b0_metadata.open(encoding="utf-8")]
    stats = {}
    for run in args.runs:
        with gzip.open(run / "metadata.jsonl.gz", "rt", encoding="utf-8") as stream:
            projection = {"C1": [json.loads(line) for line in stream], "B0": b0, "B0_FILTER": b0}
        with gzip.open(
            run / "normative/retrieval_traces.jsonl.gz", "rt", encoding="utf-8"
        ) as stream:
            for line in stream:
                trace = json.loads(line)
                result = trace["result"] or {}
                keys = _retrieval_keys(
                    [
                        {"stage": s, "candidates": result.get(f, [])}
                        for s, f in (
                            ("RRF", "fused_candidates"),
                            ("RERANKER", "reranked_candidates"),
                        )
                    ],
                    projection[trace["system"]],
                )
                gold = set(labels[trace["query_id"]])
                stats[(trace["system"], trace["query_id"])] = (
                    _first_rank(keys["pre_rerank"], gold),
                    _first_rank(keys["post_rerank"], gold),
                )
    for system in ("C1", "B0_FILTER", "B0"):
        for name, queries in (("all", set(labels)), ("reachable", reachable)):
            rows = [stats[(system, q)] for q in queries]
            no_pool = sum(r[0] is None for r in rows)
            no_top10 = sum(r[1] is None or r[1] > 10 for r in rows)
            print(
                f"{system:10s} {name:9s} n={len(rows)} khong_co_gold_trong_pool100={no_pool} "
                f"khong_co_gold_top10_sau_rerank={no_top10} co_trong_pool_nhung_ngoai_top10={no_top10 - no_pool}"
            )
    scored = [json.loads(line) for line in args.scored.open(encoding="utf-8")]
    for name, queries in (("all", set(labels)), ("reachable", reachable)):
        for metric in ("article_recall_at_10", "mrr_at_10"):
            a = {
                r["query_id"]: r["post_rerank"][metric]
                for r in scored
                if r["system"] == "C1" and r["query_id"] in queries
            }
            b = {
                r["query_id"]: r["post_rerank"][metric]
                for r in scored
                if r["system"] == "B0_FILTER" and r["query_id"] in queries
            }
            diffs = [a[q] - b[q] for q in queries]
            print(
                f"C1-B0_FILTER {name} {metric} n={len(diffs)} mean={mean(diffs):+.3f} "
                f"sd={pstdev(diffs):.3f} MDE80%={2.8 * pstdev(diffs) / math.sqrt(len(diffs)):.3f}"
            )


if __name__ == "__main__":
    main()
