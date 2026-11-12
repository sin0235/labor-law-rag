"""Gộp external v2 (BKAI + TVPL) với ứng viên Codex 12/11 thành external v3 cho train P1 (chỉ train, nhãn yếu).

Quyết định 12/11/2026 (Trần Phúc Toàn giao Claude quyết theo báo cáo docs/reports/external_real_qa_acquisition_review_2026-11-12.md):
- DRiLL 72 và Zalo 17: nhận (khớp nội dung chặt toàn bộ positive).
- ViLQA 932: nhận (đáp án nhắc đúng văn bản và Điều kèm độ phủ trích dẫn); nguồn ghi dùng cho nghiên cứu, chỉ train nội bộ.
- ViLegalExperts: nhận câu có `source_coverage` >= 0,5 (số hiệu–Điều từ metadata nguồn cộng trích dẫn trong answer); context gốc
  không tải được nên bằng chứng yếu ngang TVPL; card chưa có license đầy đủ, chỉ train nội bộ, không tái phân phối.
Không đổi dev, gold hay panel đánh giá. Chống trùng với câu bảo vệ đã do bước kiểm của Codex làm; build_candidates kiểm lại.
"""

import argparse
import hashlib
import json
from collections import Counter
from pathlib import Path

MIN_VLE_COVERAGE = 0.5


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--v2", type=Path, required=True)
    parser.add_argument("--codex", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args()
    if args.output_dir.exists():
        raise FileExistsError(args.output_dir)
    old = [json.loads(line) for line in args.v2.open(encoding="utf-8")]
    seen = {r["query_id"] for r in old}
    texts = {r["query"].strip().casefold() for r in old}
    kept, dropped = [], Counter()
    for line in args.codex.open(encoding="utf-8"):
        r = json.loads(line)
        if r["origin"] != "EXTERNAL_QA" or r["label_strength"] != "WEAK_TRAIN_LABEL":
            raise ValueError(f"ứng viên sai loại: {r['query_id']}")
        if r["dataset"] == "vle":
            cover = [e.get("source_coverage") or 0 for e in r["source_evidence"]]
            if max(cover) < MIN_VLE_COVERAGE:
                dropped["vle_low_coverage"] += 1
                continue
        if r["query_id"] in seen or r["query"].strip().casefold() in texts:
            dropped["duplicate"] += 1
            continue
        seen.add(r["query_id"])
        texts.add(r["query"].strip().casefold())
        kept.append(
            {
                "query_id": r["query_id"],
                "query": r["query"],
                "query_time": None,
                "split": "train",
                "family_id": r["query_id"],
                "origin": "EXTERNAL_QA",
                "positives": r["positives"],
                "label_strength": "WEAK_TRAIN_LABEL",
                "dataset": r["dataset"],
                "source_evidence": r["source_evidence"],
            }
        )
    args.output_dir.mkdir(parents=True)
    out = args.output_dir / "external_pairs.jsonl"
    with out.open("w", encoding="utf-8") as sink:
        for r in old + kept:
            sink.write(json.dumps(r, ensure_ascii=False, sort_keys=True) + "\n")
    manifest = {
        "artifact_kind": "EXTERNAL_TRAIN_PAIRS",
        "label_strength": "WEAK_TRAIN_LABEL",
        "split": "train",
        "counts": {
            "v2": len(old),
            "added_by_dataset": dict(Counter(r["dataset"] for r in kept)),
            "dropped": dict(dropped),
        },
        "min_vle_source_coverage": MIN_VLE_COVERAGE,
        "inputs_sha256": {"v2": sha(args.v2), "codex_validated": sha(args.codex)},
        "script_sha256": sha(__file__),
        "output_sha256": sha(out),
        "rights": "nội dung gốc TVPL/VLE/ViLQA chưa xác minh quyền tái phân phối; chỉ train nội bộ",
        "decided_by": "Trần Phúc Toàn",
        "decided_at": "2026-11-12",
        "responsible_person": "Trần Phúc Toàn",
    }
    (args.output_dir / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n"
    )
    print(json.dumps(manifest["counts"], ensure_ascii=False))


if __name__ == "__main__":
    main()
