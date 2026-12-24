"""Ghi `near_duplicates.jsonl` (unit_id, group) cho corpus v2: nhóm unit gần trùng văn bản (Jaccard 3-gram từ >= 0,8).

Chạy từ gốc repo: PYTHONPATH=src python3 scripts/official_v2/near_duplicates.py --root data/processed/official_v2/<ngày>
Chỉ ghi unit thuộc nhóm có từ 2 unit; trainer và bộ làm sạch negative coi các unit cùng nhóm là tương đương (không làm negative).
"""

import argparse
import json
import time
from pathlib import Path

from labor_law_rag.official.retrieval.near_dup import groups, near_duplicate_pairs


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--threshold", type=float, default=0.8)
    args = parser.parse_args()
    ids, texts = [], []
    with (args.root / "units.jsonl").open(encoding="utf-8") as handle:
        for line in handle:
            u = json.loads(line)
            ids.append(u["unit_id"])
            texts.append(u["text_raw"])
    started = time.time()
    pairs = near_duplicate_pairs(texts, args.threshold)
    found = groups(len(ids), pairs)
    with (args.root / "near_duplicates.jsonl").open("w", encoding="utf-8") as sink:
        for k, members in enumerate(found):
            for i in members:
                sink.write(json.dumps({"unit_id": ids[i], "group": k}) + "\n")
    print(
        json.dumps(
            {
                "units": len(ids),
                "pairs": len(pairs),
                "groups": len(found),
                "units_in_groups": sum(len(g) for g in found),
                "largest_group": max((len(g) for g in found), default=0),
                "seconds": round(time.time() - started),
            }
        )
    )


if __name__ == "__main__":
    main()
