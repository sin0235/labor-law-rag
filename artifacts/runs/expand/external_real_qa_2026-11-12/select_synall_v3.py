"""Candidates cho ô synall_ance: mọi câu SYNTHETIC và OFFICIAL_QA của candidates mix_v3, bỏ EXTERNAL_QA.

Lý do (13/11/2026): trên 49 câu dev OFFICIAL chưa thấy khi train, khóa pipeline_recall@10 cho checkpoint Luna v4-754
(khoảng 10 nghìn câu synthetic) +0,077 so với BGE-M3 gốc (CI theo câu 0,002..0,160), trong khi ô synoff chỉ dùng
4.818/10.619 câu synthetic. Ô này giữ công thức synoff (synthetic + OFFICIAL, không câu ngoài) và chỉ đổi lượng
synthetic về toàn bộ. Không đổi dòng nào: positive, negative ứng viên, split giữ nguyên; lọc false negative chạy
sau bằng fnfilter.py như các ô v3.
"""

import argparse
import hashlib
import json
from collections import Counter
from pathlib import Path

SOURCE_SHA256 = "11314b38e65d209ef1b5be330a0de34d38b2605c5bf892431b554bb64e7c5774"
KEEP = {"SYNTHETIC", "OFFICIAL_QA"}


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    if sha(args.source) != SOURCE_SHA256:
        raise ValueError("candidates mix_v3 khác bản đã khóa")
    counts = Counter()
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.source.open(encoding="utf-8") as src, args.out.open("w", encoding="utf-8") as dst:
        for line in src:
            row = json.loads(line)
            if row["origin"] in KEEP:
                dst.write(line if line.endswith("\n") else line + "\n")
                counts[f"{row['split']}/{row['origin']}"] += 1
    manifest = {
        "schema_version": 1,
        "namespace": "expand",
        "artifact_kind": "TRAIN_NEGATIVE_CANDIDATES",
        "label_strength": "WEAK_TRAIN_LABEL",
        "recipe": "ALL_SYNTHETIC_PLUS_OFFICIAL_FROM_MIX_V3",
        "synthetic_round_trip_filter": "CHƯA LỌC",
        "false_negative_filter": "PENDING_KAGGLE_BGE_M3",
        "filter": "origin in {SYNTHETIC, OFFICIAL_QA}, giữ nguyên từng dòng",
        "counts": dict(sorted(counts.items())),
        "inputs_sha256": {"mix_v3_candidates": SOURCE_SHA256},
        "files_sha256": {args.out.name: sha(args.out)},
        "code_sha256": sha(Path(__file__)),
        "responsible_person": "Trần Phúc Toàn",
    }
    args.out.with_name(args.out.stem + ".manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(json.dumps(manifest, ensure_ascii=False))


if __name__ == "__main__":
    main()
