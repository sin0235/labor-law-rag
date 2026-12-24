"""Chuyển `vmteb-alqac-retrieval` (data/external) về cùng dạng với bộ ngoài ALQAC để dùng chung `eval_external.py` và `kaggle_cpu_shards.py`.

Đầu vào: ba bảng parquet (corpus 62.643 Điều, queries 620, data_ir 620 cặp, mỗi câu đúng một Điều). Cần pyarrow, không nằm trong dependency của
dự án, nên chạy bằng môi trường tạm:
  uv run --no-project --with pyarrow python scripts/official_v2/external/prepare_vmteb.py --src data/external/vmteb-alqac-retrieval --out DIR
Đầu ra: `corpus_VMTEB_all.jsonl` ({unit_id, key, text}), `queries_vmteb.jsonl` ({query_id, query, gold, dup_alqac}), `manifest.json`.
Văn bản Điều = tiêu đề + nội dung (không có tên luật vì nguồn không cung cấp). `dup_alqac` đánh dấu câu hỏi trùng nguyên văn (sau chuẩn hóa
khoảng trắng và chữ hoa) với một câu trong các tập ALQAC đã dùng (`--alqac`), để báo riêng tập con không trùng.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
from pathlib import Path

import pyarrow.parquet as pq


def norm(text: str) -> str:
    return re.sub(r"\s+", " ", text.strip().lower())


def table(src: Path, name: str) -> list[dict]:
    return pq.read_table(src / name / "train-00000-of-00001.parquet").to_pylist()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--src", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument(
        "--alqac", type=Path, default=Path("data/processed/official_v2/external_alqac_2026-11-18")
    )
    args = parser.parse_args()
    corpus, queries, rel = (
        table(args.src, "corpus"),
        table(args.src, "queries"),
        table(args.src, "data_ir"),
    )
    keys = {row["id"] for row in corpus}
    gold: dict[str, list[str]] = {}
    for row in rel:
        if row["score"] > 0 and row["corpus_id"] in keys:
            gold.setdefault(row["query_id"], []).append(row["corpus_id"])
    alqac = set()
    for path in sorted(args.alqac.glob("queries_*.jsonl")):
        alqac |= {
            norm(json.loads(line)["query"]) for line in path.read_text("utf-8").splitlines() if line
        }
    args.out.mkdir(parents=True, exist_ok=True)
    with (args.out / "corpus_VMTEB_all.jsonl").open("w", encoding="utf-8") as sink:
        for row in corpus:
            text = f"{row['title']}\n{row['text']}".strip()
            sink.write(
                json.dumps(
                    {"unit_id": f"VMTEB:{row['id']}", "key": row["id"], "text": text},
                    ensure_ascii=False,
                )
                + "\n"
            )
    kept = skipped = dup = 0
    with (args.out / "queries_vmteb.jsonl").open("w", encoding="utf-8") as sink:
        for row in queries:
            if row["query_id"] not in gold:
                skipped += 1
                continue
            is_dup = norm(row["question"]) in alqac
            dup += is_dup
            kept += 1
            record = {
                "query_id": f"vmteb:{row['query_id']}",
                "query": row["question"],
                "gold": gold[row["query_id"]],
                "dup_alqac": is_dup,
            }
            sink.write(json.dumps(record, ensure_ascii=False) + "\n")
    sha = {
        p.relative_to(args.src).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in sorted(args.src.rglob("*.parquet"))
    }
    manifest = {
        "source": "data/external/vmteb-alqac-retrieval (Hugging Face, bản đã tải sẵn trong repo)",
        "corpus_articles": len(corpus),
        "queries": kept,
        "queries_without_gold_skipped": skipped,
        "queries_duplicate_of_alqac_sets": dup,
        "parquet_sha256": sha,
    }
    (args.out / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=1), "utf-8"
    )
    print(json.dumps(manifest, ensure_ascii=False))


if __name__ == "__main__":
    main()
