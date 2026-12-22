"""Bootstrap ghép cặp theo câu từ scored_queries.jsonl; không phụ thuộc cấu trúc family."""

from __future__ import annotations

import argparse
import json
import random
from pathlib import Path
from statistics import mean

_STAGES = ("pre_rerank", "post_rerank")
_METRICS = ("article_recall_at_10", "mrr_at_10")


def paired_bootstrap(a, b, *, seed=42, draws=5000):
    """Resample câu có hoàn lại; CI 95% theo phân vị như scorer family."""
    if a.keys() != b.keys():
        raise ValueError("Hai hệ thống phải có cùng tập query")
    if not a:
        raise ValueError("Tập query rỗng")
    if draws < 40:
        raise ValueError("draws phải >= 40 để có phân vị 2,5%/97,5%")
    diffs = [a[qid] - b[qid] for qid in sorted(a)]
    rng = random.Random(seed)
    samples = sorted(mean(rng.choices(diffs, k=len(diffs))) for _ in range(draws))
    return {
        "n": len(diffs),
        "mean_diff": mean(diffs),
        "ci95": [samples[int(draws * 0.025) - 1], samples[int(draws * 0.975) - 1]],
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scored", type=Path, required=True)
    parser.add_argument("--pairs", required=True, help="Ví dụ C1:B0,C1:C1_NOGRAPH")
    parser.add_argument(
        "--group",
        help="chỉ ghép cặp câu có gold_epoch hoặc current_detail bằng giá trị này, ví dụ CURRENT",
    )
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    rows = [json.loads(line) for line in args.scored.read_text(encoding="utf-8").splitlines()]
    values = {}
    for row in rows:
        if args.group and args.group not in (row.get("gold_epoch"), row.get("current_detail")):
            continue
        key = (row["system"], row["query_id"])
        if key in values:
            raise ValueError(f"Dòng chấm trùng {key}")
        values[key] = row
    summary = {"unit": "query", "group": args.group or "ALL", "pairs": {}}
    for item in args.pairs.split(","):
        left, right = item.split(":")
        summary["pairs"][f"{left.lower()}_minus_{right.lower()}"] = {
            stage: {
                metric: paired_bootstrap(
                    {q: r[stage][metric] for (s, q), r in values.items() if s == left},
                    {q: r[stage][metric] for (s, q), r in values.items() if s == right},
                )
                for metric in _METRICS
            }
            for stage in _STAGES
        }
    args.output.mkdir(parents=True, exist_ok=False)
    (args.output / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2))
    return summary


if __name__ == "__main__":
    main()
