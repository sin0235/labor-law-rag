"""MDE (power 80%, alpha 0,05 hai phía) cho chênh Article Recall@10 ghép cặp, từ phương sai của lượt chạy cũ.

Đây là ước lượng proxy: độ lệch chuẩn lấy từ scored_queries B0 vs C1 trên panel cũ, không phải từ bộ đóng băng.
MDE = (z_alpha/2 + z_beta) * sd / sqrt(n); các mốc Q2 gần nhau thường có chênh nhỏ hơn B0 vs C1.
"""

import argparse
import json
import math
from collections import defaultdict
from pathlib import Path
from statistics import stdev

Z = 1.959964 + 0.841621


def paired_sd(path, group):
    by = defaultdict(dict)
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        row = json.loads(line)
        by[row["query_id"]][row["system"]] = row
    diffs = [
        pair["C1"]["post_rerank"]["article_recall_at_10"]
        - pair["B0"]["post_rerank"]["article_recall_at_10"]
        for pair in by.values()
        if "B0" in pair and "C1" in pair and group in ("ALL", pair["C1"]["gold_epoch"])
    ]
    return stdev(diffs), len(diffs)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--scored", type=Path, nargs="+", required=True)
    parser.add_argument("--sizes", type=int, nargs="+", required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    out = {
        "basis": "proxy từ scored_queries cũ, post_rerank article_recall_at_10, C1 trừ B0",
        "runs": [],
    }
    for path in args.scored:
        entry = {"scored": str(path), "groups": {}}
        for group in ("CURRENT", "ALL"):
            sd, n = paired_sd(path, group)
            entry["groups"][group] = {
                "sd_paired": round(sd, 3),
                "n_source": n,
                "mde_by_n": {str(size): round(Z * sd / math.sqrt(size), 3) for size in args.sizes},
            }
        out["runs"].append(entry)
    args.output.write_text(json.dumps(out, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(out, ensure_ascii=False))


if __name__ == "__main__":
    main()
