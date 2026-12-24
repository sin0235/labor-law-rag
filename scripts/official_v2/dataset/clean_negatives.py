"""Làm sạch negative của các tệp train v2: bỏ negative mà luật của trainer coi là không hợp lệ (cùng Điều, trùng văn bản chuẩn
hóa, bản sao VBHN-văn bản gốc) hoặc gần trùng positive (Jaccard 3-gram từ >= 0,8). Ghi `datasets/final/<tên>.jsonl`.

Cần `train_view/` (xuất bởi `python -m labor_law_rag.official.train_view`, nên kèm `--cache`); nếu có `near_duplicates.jsonl`
thì unit gần trùng positive (Jaccard 3-gram từ >= 0,8, cả nhóm liên thông) cũng bị coi là không hợp lệ.
Chạy từ gốc repo: PYTHONPATH=src python3 scripts/official_v2/dataset/clean_negatives.py --root data/processed/official_v2/<ngày>
"""

import argparse
import collections
import json
import pickle
from pathlib import Path

from labor_law_rag.evaluation.train_mining import build_view, in_batch_masked
from labor_law_rag.official.dataset.split import shingles
from labor_law_rag.training.dense import add_near_duplicates

NAMES = ("train", "train_external", "train_syn")
NEAR_DUP = 0.8


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    args = parser.parse_args()
    view_dir = args.root / "train_view"
    cached = view_dir / "view.pkl"
    if cached.exists():  # do chính `train_view.py --cache` ghi ra
        with cached.open("rb") as handle:
            view = pickle.load(handle)
    else:
        units = [json.loads(x) for x in (view_dir / "units.jsonl").read_text("utf-8").splitlines()]
        meta = [
            json.loads(x) for x in (view_dir / "metadata.jsonl").read_text("utf-8").splitlines()
        ]
        view = build_view(units, meta, [])
    near = args.root / "near_duplicates.jsonl"
    if (
        near.exists()
    ):  # nhóm gần trùng văn bản: coi như trùng, giống luật của trainer khi gói có near_duplicates
        rows = [json.loads(x) for x in near.read_text("utf-8").splitlines()]
        print(json.dumps({"near_duplicate_links_added": add_near_duplicates(view, rows)}))
    shingle_cache: dict[str, set] = {}

    def sh(uid: str) -> set:
        if uid not in shingle_cache:
            shingle_cache[uid] = shingles(view.units[uid]["text_raw"])
        return shingle_cache[uid]

    out_dir = args.root / "datasets" / "final"
    out_dir.mkdir(parents=True, exist_ok=True)
    summary = {}
    for name in NAMES:
        stats = collections.Counter()
        with (out_dir / f"{name}.jsonl").open("w", encoding="utf-8") as sink:
            for line in (args.root / "datasets" / f"{name}.jsonl").read_text("utf-8").splitlines():
                row = json.loads(line)
                positives = [p for p in row["positives"] if p in view.units]
                kept = []
                for neg in row.get("negatives", []):
                    uid = neg["unit_id"]
                    stats["negatives_in"] += 1
                    if uid not in view.units:
                        stats["dropped_missing_unit"] += 1
                    elif in_batch_masked(view, positives, uid):
                        stats["dropped_trainer_rule"] += 1
                    elif any(
                        len(sh(uid) & sh(p)) / max(len(sh(uid) | sh(p)), 1) >= NEAR_DUP
                        for p in positives
                    ):
                        stats["dropped_near_duplicate"] += 1
                    else:
                        kept.append(neg)
                row["negatives"] = kept
                stats["rows"] += 1
                stats["rows_without_hard_negative"] += not kept
                sink.write(json.dumps(row, ensure_ascii=False) + "\n")
        summary[name] = dict(stats)
    (out_dir / "clean_negatives.summary.json").write_text(
        json.dumps(summary, indent=2) + "\n", encoding="utf-8"
    )
    print(json.dumps(summary))


if __name__ == "__main__":
    main()
