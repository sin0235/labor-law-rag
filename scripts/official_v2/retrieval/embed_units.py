"""Mã hóa `retrieval_text` của units.jsonl bằng một mô hình embedding, lưu theo từng shard để chạy lại được.

Dùng: python scripts/embed_units.py --units units.jsonl --out emb/ --model BAAI/bge-m3 [--revision SHA] [--max-len 512]
Mô hình đã fine-tune bằng `p1_bge_m3_v2.yaml` phải mã hóa units của gói train (`train_package/corpus/logical_retrieval_units.jsonl`, có `[TEXT] `
như lúc train); mô hình chưa huấn luyện dùng `units.jsonl` của corpus cũng được.
Kết quả: emb/shard_00000.npy (float16, đã chuẩn hóa L2), emb/order.json (unit_id theo thứ tự ghép các shard).
"""

import argparse
import json
from pathlib import Path

import numpy as np


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--units", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--model", required=True)
    parser.add_argument("--revision")
    parser.add_argument("--max-len", type=int, default=512)
    parser.add_argument("--batch", type=int, default=64)
    parser.add_argument("--shard", type=int, default=20000)
    parser.add_argument("--query-prefix", default="")
    parser.add_argument("--doc-prefix", default="")
    args = parser.parse_args()
    from sentence_transformers import SentenceTransformer

    args.out.mkdir(parents=True, exist_ok=True)
    ids, texts = [], []
    with args.units.open(encoding="utf-8") as handle:
        for line in handle:
            unit = json.loads(line)
            ids.append(unit["unit_id"])
            texts.append(args.doc_prefix + unit["retrieval_text"])
    order = sorted(range(len(ids)), key=lambda i: len(texts[i]))  # cùng độ dài thì ít đệm
    (args.out / "order.json").write_text(json.dumps([ids[i] for i in order]), encoding="utf-8")
    model = SentenceTransformer(args.model, revision=args.revision, device="cuda")
    model.max_seq_length = args.max_len
    model.half()
    for start in range(0, len(order), args.shard):
        path = args.out / f"shard_{start // args.shard:05d}.npy"
        if path.exists():
            continue
        chunk = [texts[i] for i in order[start : start + args.shard]]
        vectors = model.encode(
            chunk, batch_size=args.batch, normalize_embeddings=True, show_progress_bar=False
        )
        np.save(path, vectors.astype(np.float16))
        print(f"[embed] {min(start + args.shard, len(order))}/{len(order)}", flush=True)


if __name__ == "__main__":
    main()
