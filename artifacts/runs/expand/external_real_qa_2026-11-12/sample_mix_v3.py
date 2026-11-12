"""Lấy mẫu câu SYNTHETIC train để synthetic chiếm đúng một phần ba số câu train (ô đối chứng mix 1/3, 12/11/2026).

Input là candidates mix v3 (câu thật v3 cộng synthetic Luna, cùng lệnh dựng với bản real v3). Câu thật và mọi câu dev
giữ nguyên; chỉ câu SYNTHETIC split train được lấy mẫu ngẫu nhiên có seed. Script dừng nếu phần câu thật không trùng
từng dòng với candidates real v3, để hai ô chỉ khác nhau ở phần synthetic.
"""

import argparse
import hashlib
import json
import random
from pathlib import Path


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--mix", type=Path, required=True, help="candidates.jsonl của bản mix v3")
    parser.add_argument("--real", type=Path, required=True, help="candidates.jsonl của bản real v3")
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--seed", type=int, default=11)
    args = parser.parse_args()
    if args.output_dir.exists():
        raise FileExistsError(args.output_dir)

    mix_lines = args.mix.read_text(encoding="utf-8").splitlines()
    real_lines = args.real.read_text(encoding="utf-8").splitlines()
    rows = [json.loads(line) for line in mix_lines]
    synthetic_train = [
        i for i, r in enumerate(rows) if r["origin"] == "SYNTHETIC" and r["split"] == "train"
    ]
    kept_real = [
        line for line, r in zip(mix_lines, rows, strict=True) if r["origin"] != "SYNTHETIC"
    ]
    if kept_real != real_lines:
        raise ValueError("Phần câu thật của bản mix không trùng từng dòng với bản real v3")
    real_train = sum(1 for r in rows if r["origin"] != "SYNTHETIC" and r["split"] == "train")
    target = real_train // 2  # synthetic / (thật + synthetic) = 1/3
    if target > len(synthetic_train):
        raise ValueError("Không đủ câu synthetic train")
    picked = set(random.Random(args.seed).sample(synthetic_train, target))
    out_lines = [
        line
        for i, (line, r) in enumerate(zip(mix_lines, rows, strict=True))
        if not (r["origin"] == "SYNTHETIC" and r["split"] == "train") or i in picked
    ]

    args.output_dir.mkdir(parents=True)
    out = args.output_dir / "candidates.jsonl"
    out.write_text("".join(line + "\n" for line in out_lines), encoding="utf-8")
    counts = {}
    for line in out_lines:
        r = json.loads(line)
        key = f"{r['split']}/{r['origin']}"
        counts[key] = counts.get(key, 0) + 1
    manifest = {
        "schema_version": 1,
        "namespace": "expand",
        "artifact_kind": "TRAIN_NEGATIVE_CANDIDATES",
        "label_strength": "WEAK_TRAIN_LABEL",
        "recipe": "REAL_V3_PLUS_SYNTHETIC_ONE_THIRD",
        "synthetic_share_of_train_queries": "1/3 theo số câu hỏi duy nhất, trước khi lặp OFFICIAL_QA",
        "synthetic_round_trip_filter": "CHƯA LỌC",
        "false_negative_filter": "PENDING_KAGGLE_BGE_M3",
        "seed": args.seed,
        "counts": counts,
        "synthetic_train_available": len(synthetic_train),
        "inputs_sha256": {"mix_candidates": sha(args.mix), "real_v3_candidates": sha(args.real)},
        "code_sha256": sha(__file__),
        "files_sha256": {"candidates.jsonl": sha(out)},
        "decided_by": "Trần Phúc Toàn",
        "decided_at": "2026-11-12",
        "responsible_person": "Trần Phúc Toàn",
    }
    (args.output_dir / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(json.dumps(manifest["counts"], ensure_ascii=False))


if __name__ == "__main__":
    main()
