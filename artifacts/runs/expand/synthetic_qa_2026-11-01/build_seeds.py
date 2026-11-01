"""Dựng seed sinh câu hỏi tổng hợp từ unit corpus C1 v49 (chỉ unit ngoài Điều eval/dev được bảo vệ).

Mỗi văn bản unit duy nhất (chuẩn hóa NFC + casefold + whitespace, >= MIN_TOKENS âm tiết) sinh một câu;
mọi unit cùng văn bản là positive của câu đó. Không chứa query, gold hay câu eval. Mẫu nhỏ chọn phân tầng
theo độ dài, seed cố định.
"""

import argparse
import hashlib
import json
import random
import re
import unicodedata
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
INPUTS = ROOT / "data/processed/expand/training/official_qa_train_inputs_2026-11-01_v2"
UNITS_SHA = "03e73f258fbc2f534cf4f402f0d0c092935ad87cddc5f763ae4550a34571bbed"
OUT = Path(__file__).resolve().parent / "seeds"
MIN_TOKENS, SAMPLE_PER_BUCKET = 20, 15
BUCKETS = ((20, 40), (40, 80), (80, 160), (160, 10**9))


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def rows(path):
    return [json.loads(line) for line in open(path, encoding="utf-8") if line.strip()]


def norm(text):
    return re.sub(r"\s+", " ", unicodedata.normalize("NFC", text).casefold()).strip()


def dump(path, items):
    payload = "".join(json.dumps(x, ensure_ascii=False, sort_keys=True) + "\n" for x in items)
    path.write_text(payload, encoding="utf-8")
    return hashlib.sha256(payload.encode()).hexdigest()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--units", type=Path, required=True)
    args = parser.parse_args()
    if sha(args.units) != UNITS_SHA:
        raise ValueError("Units không khớp snapshot C1 v49")
    units = {r["unit_id"]: r for r in rows(args.units)}
    groups = defaultdict(list)
    for seed in rows(INPUTS / "synthetic_seed_units.jsonl"):
        groups[norm(units[seed["unit_id"]]["text_raw"])].append(seed)
    items = []
    for text, members in groups.items():
        if len(text.split()) < MIN_TOKENS:
            continue
        first = units[min(m["unit_id"] for m in members)]
        items.append(
            {
                "seed_id": "seed:" + hashlib.sha256(text.encode()).hexdigest()[:24],
                "unit_ids": sorted(m["unit_id"] for m in members),
                "article_keys": sorted({m["article_key"] for m in members}),
                "context_header": first["context_header"],
                "text": first["text_raw"],
                "tokens": len(text.split()),
            }
        )
    items.sort(key=lambda x: x["seed_id"])
    rnd = random.Random(20261101)
    sample = []
    for low, high in BUCKETS:
        bucket = [x["seed_id"] for x in items if low <= x["tokens"] < high]
        sample += sorted(rnd.sample(bucket, SAMPLE_PER_BUCKET))
    OUT.mkdir(parents=True, exist_ok=False)
    files = {
        "seeds.jsonl": dump(OUT / "seeds.jsonl", items),
        "sample_ids.json": None,
    }
    payload = json.dumps(sample, indent=0) + "\n"
    (OUT / "sample_ids.json").write_text(payload, encoding="utf-8")
    files["sample_ids.json"] = hashlib.sha256(payload.encode()).hexdigest()
    manifest = {
        "schema_version": 1,
        "namespace": "expand",
        "artifact_kind": "SYNTHETIC_QA_SEEDS",
        "contains_eval_queries_or_gold": False,
        "min_tokens": MIN_TOKENS,
        "counts": {
            "seeds": len(items),
            "seed_units": sum(len(x["unit_ids"]) for x in items),
            "sample": len(sample),
        },
        "inputs_sha256": {
            "c1_v49_units": UNITS_SHA,
            "train_inputs_manifest": sha(INPUTS / "manifest.json"),
        },
        "code_sha256": sha(__file__),
        "files_sha256": files,
        "responsible_person": "Trần Phúc Toàn",
    }
    (OUT / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(json.dumps(manifest["counts"]))


if __name__ == "__main__":
    main()
