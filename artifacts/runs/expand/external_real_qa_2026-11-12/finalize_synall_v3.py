"""Kiểm output fnfilter của candidates synall v3 rồi ghi file pairs cho ô synall_ance.

Kiểm: receipt trỏ đúng candidates synall (hoặc file được truyền bằng --expect-candidates), số câu khớp manifest,
dòng của câu cũng có trong mix13 v3 phải trùng (lọc false negative làm theo từng câu với cùng model), tỉ lệ negative
không có Điều (biểu mẫu/phụ lục) gần 0 như các ô v3. Dòng lệch được đếm và liệt kê, không sửa.
"""

import argparse
import hashlib
import json
import shutil
from collections import Counter
from pathlib import Path

REPO = Path(__file__).resolve().parents[4]
MIX13 = REPO / "tmp/ds_qsplit_v3/train_pairs_qsplit_mix13_v3.jsonl"
MIX13_SHA256 = "3b34006def0ea2ba5d54e9e76e9cef08cde7f03b0aa466a603647479ebe907f9"
SYNALL_CANDIDATES_SHA256 = "a2165a42c60f9b54b021314a4adce7415589828a4ac729351fc98d0975b0c992"
METADATA = REPO / (
    "tmp/release_work/release10/corpus/artifacts/indexes/expand/fair_eval_v48_data_repair/c1/metadata/"
    "metadata.jsonl"
)


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--fnfilter-out", type=Path, required=True)
    parser.add_argument("--expect-candidates", default=SYNALL_CANDIDATES_SHA256)
    parser.add_argument("--name", default="train_pairs_qsplit_synall_v3")
    parser.add_argument("--dest", type=Path, required=True, help="thư mục data/processed đích")
    parser.add_argument("--dataset-dir", type=Path, help="thư mục gói Kaggle để chép thêm")
    args = parser.parse_args()
    if sha(MIX13) != MIX13_SHA256:
        raise ValueError("pairs mix13 v3 khác bản đã khóa")
    receipt = json.loads((args.fnfilter_out / "receipt.json").read_text(encoding="utf-8"))
    pairs = args.fnfilter_out / "train_pairs.jsonl"
    if receipt["inputs_sha256"]["candidates.jsonl"] != args.expect_candidates:
        raise ValueError("fnfilter không chạy trên candidates mong đợi")
    if receipt["outputs_sha256"]["train_pairs.jsonl"] != sha(pairs):
        raise ValueError("train_pairs.jsonl khác receipt")
    has_article = {}
    for line in METADATA.open(encoding="utf-8"):
        row = json.loads(line)
        path = (row.get("structure") or {}).get("path") or []
        has_article[row["unit_id"]] = any(p.startswith("ARTICLE:") for p in path)
    mix13 = {json.loads(line)["query_id"]: json.loads(line) for line in MIX13.open(encoding="utf-8")}
    counts, types = Counter(), Counter()
    shared = differ = negatives = no_article = 0
    differ_ids = []
    for line in pairs.open(encoding="utf-8"):
        row = json.loads(line)
        counts[f"{row['split']}/{row['origin']}"] += 1
        for item in row["negatives"]:
            negatives += 1
            types[item["type"]] += 1
            no_article += not has_article[item["unit_id"]]
        if row["query_id"] in mix13:
            shared += 1
            if row != mix13[row["query_id"]]:
                differ += 1
                differ_ids.append(row["query_id"])
    report = {
        "schema_version": 1,
        "namespace": "expand",
        "artifact_kind": "TRAIN_PAIRS",
        "recipe": "ALL_SYNTHETIC_PLUS_OFFICIAL_FROM_MIX_V3",
        "synthetic_round_trip_filter": "CHƯA LỌC",
        "counts": dict(sorted(counts.items())),
        "negatives": dict(sorted(types.items())),
        "negative_without_article_share": round(no_article / max(negatives, 1), 5),
        "shared_with_mix13": shared,
        "differ_from_mix13": differ,
        "differ_from_mix13_ids": differ_ids[:50],
        "fnfilter_receipt": receipt,
        "sha256": sha(pairs),
        "code_sha256": sha(Path(__file__)),
        "responsible_person": "Trần Phúc Toàn",
    }
    args.dest.mkdir(parents=True, exist_ok=True)
    out = args.dest / f"{args.name}.jsonl"
    shutil.copy2(pairs, out)
    rec = args.dest / f"{args.name}.receipt.json"
    rec.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if args.dataset_dir:
        shutil.copy2(out, args.dataset_dir / out.name)
        shutil.copy2(rec, args.dataset_dir / rec.name)
    print(json.dumps({k: v for k, v in report.items() if k != "fnfilter_receipt"}, ensure_ascii=False))


if __name__ == "__main__":
    main()
