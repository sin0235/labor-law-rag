"""Hiệu ghép cặp giữa các hệ trên bộ ngoài ALQAC (25/11/2026), từ `per_query.json` của `eval_external.py`.

Mỗi cặp A:B: hiệu trung bình A trừ B theo câu và khoảng tin cậy 95% bootstrap ghép cặp (cùng hàm `official.combined.paired_diff`), cho từng tập
và cho tất cả câu gộp lại (các tập là câu khác nhau; tập `alqac2025_train` chiếm 55% số câu nên số gộp bị chi phối bởi tập đó).
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from labor_law_rag.official.retrieval.combined import paired_diff

METRICS = ("R@1", "R@5", "R@10", "MRR@10")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--per-query", type=Path, required=True)
    parser.add_argument(
        "--pairs",
        nargs="+",
        required=True,
        help="A:B, tên hệ như trong per_query.json (ví dụ p1_r9_step360:bge-m3)",
    )
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    data = json.loads(args.per_query.read_text("utf-8"))
    out: dict[str, dict] = {}
    for pair in args.pairs:
        a, _, b = pair.partition(":")
        pooled = {m: ([], []) for m in METRICS}
        out[pair] = {}
        for set_name, systems in data.items():
            if systems[a]["query_id"] != systems[b]["query_id"]:
                raise SystemExit(f"{set_name}: thứ tự câu của {a} và {b} khác nhau")
            out[pair][set_name] = {"n": len(systems[a]["query_id"])}
            for m in METRICS:
                x, y = systems[a][m], systems[b][m]
                pooled[m][0].extend(x)
                pooled[m][1].extend(y)
                out[pair][set_name][m] = paired_diff(x, y)
        out[pair]["gop"] = {"n": len(pooled["R@1"][0])} | {
            m: paired_diff(*pooled[m]) for m in METRICS
        }
    args.out.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    for pair, sets in out.items():
        print(f"== {pair}")
        for set_name, row in sets.items():
            d = row["R@1"]
            e = row["R@10"]
            print(
                f"  {set_name:20s} n={row['n']:4d} R@1 {d['diff']:+.3f} [{d['lo']:+.3f};{d['hi']:+.3f}] | R@10 {e['diff']:+.3f} [{e['lo']:+.3f};{e['hi']:+.3f}]"
            )


if __name__ == "__main__":
    main()
