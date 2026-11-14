"""Pairs cho ô mixall_ance: mix13 v3 cộng mọi câu SYNTHETIC còn lại của synall v3, giữ nguyên câu thật.

Lý do (14/11/2026, Trần Phúc Toàn): chọn tỉ lệ synthetic so với câu thật (EXTERNAL_QA + OFFICIAL_QA) trên dev,
không dùng ô chỉ có synthetic làm ứng viên P1. Lưới tỉ lệ giữ nguyên toàn bộ câu thật và chỉ đổi lượng synthetic:
real (0), mix13 (4.818 câu, khoảng 1/3 số câu train), mixall (10.619 câu, khoảng 1/2, toàn bộ synthetic có).
Lọc false negative làm theo từng câu với cùng model nên dòng của một câu không phụ thuộc file chứa nó: mixall lấy
nguyên từng dòng của mix13 (tập cha đúng của mix13) và thêm các dòng SYNTHETIC của synall chưa có trong mix13.
Không sửa dòng nào; dòng chung mix13/synall lệch do dao động ngưỡng (8/5.922) giữ theo mix13.
"""

import argparse
import hashlib
import json
from collections import Counter
from pathlib import Path

MIX13_SHA256 = "3b34006def0ea2ba5d54e9e76e9cef08cde7f03b0aa466a603647479ebe907f9"
SYNALL_SHA256 = "1886c56b2b58ca18dcfe654360180b09be4c39125d000cfcc29334e54d6550bc"


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--mix13", type=Path, required=True)
    parser.add_argument("--synall", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    if sha(args.mix13) != MIX13_SHA256 or sha(args.synall) != SYNALL_SHA256:
        raise ValueError("pairs mix13 hoặc synall khác bản đã khóa")
    lines = args.mix13.read_text(encoding="utf-8").splitlines()
    seen = {json.loads(line)["query_id"] for line in lines}
    added = Counter()
    for line in args.synall.read_text(encoding="utf-8").splitlines():
        row = json.loads(line)
        if row["query_id"] in seen:
            continue
        if row["origin"] != "SYNTHETIC":
            raise ValueError(f"câu không phải SYNTHETIC chỉ có ở synall: {row['query_id']}")
        lines.append(line)
        seen.add(row["query_id"])
        added[f"{row['split']}/{row['origin']}"] += 1
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text("\n".join(lines) + "\n", encoding="utf-8")
    counts = Counter()
    for line in lines:
        row = json.loads(line)
        counts[f"{row['split']}/{row['origin']}"] += 1
    train_real = counts["train/EXTERNAL_QA"] + counts["train/OFFICIAL_QA"]
    receipt = {
        "schema_version": 1,
        "namespace": "expand",
        "artifact_kind": "TRAIN_PAIRS",
        "recipe": "MIX13_V3_PLUS_REMAINING_SYNTHETIC_FROM_SYNALL_V3",
        "synthetic_round_trip_filter": "CHƯA LỌC",
        "counts": dict(sorted(counts.items())),
        "added_from_synall": dict(sorted(added.items())),
        "synthetic_share_of_train_questions": round(
            counts["train/SYNTHETIC"] / (counts["train/SYNTHETIC"] + train_real), 4
        ),
        "inputs_sha256": {"mix13": MIX13_SHA256, "synall": SYNALL_SHA256},
        "sha256": sha(args.out),
        "code_sha256": sha(Path(__file__)),
        "responsible_person": "Trần Phúc Toàn",
    }
    args.out.with_name(args.out.stem + ".receipt.json").write_text(
        json.dumps(receipt, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(json.dumps(receipt, ensure_ascii=False))


if __name__ == "__main__":
    main()
