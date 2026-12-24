"""Fine-tune reranker cross-encoder trên train official_v2 (GPU; chạy trên Colab hoặc Kaggle, không chạy local).

Ví dụ:
  PYTHONPATH=src python3 scripts/official_v2/rerank/train_reranker.py \\
    --model BAAI/bge-reranker-v2-m3 --revision <SHA đã kiểm> \\
    --train data/processed/official_v2/2026-11-18/datasets/train.jsonl data/processed/official_v2/2026-11-18/datasets/train_external.jsonl \\
    --dev-pools data/processed/official_v2/2026-11-18/datasets/dev_pools_bm25.jsonl \\
    --units data/processed/official_v2/2026-11-18/units.jsonl --out-dir artifacts/models/expand/reranker_v2
Chọn checkpoint theo Recall@10 cấp Điều của chính reranker trên pool dev (không theo pipeline).
"""

import argparse
import json

from labor_law_rag.training.reranker import train


def main() -> None:
    p = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    p.add_argument("--model", required=True)
    p.add_argument(
        "--revision", required=True, help="SHA commit của model (bắt buộc, không mặc định)"
    )
    p.add_argument("--train", nargs="+", required=True)
    p.add_argument(
        "--extra-negatives", help="jsonl {query_id, unit_ids}: negative đào thêm (ví dụ N_DENSE)"
    )
    p.add_argument("--dev-pools", required=True)
    p.add_argument("--units", required=True)
    p.add_argument("--out-dir", required=True)
    p.add_argument("--lr", type=float, default=1e-5)
    p.add_argument("--epochs", type=int, default=2)
    p.add_argument("--group-size", type=int, default=8)
    p.add_argument("--queries-per-step", type=int, default=4)
    p.add_argument("--max-length", type=int, default=512)
    p.add_argument("--eval-batch", type=int, default=16)
    p.add_argument("--eval-every", type=int, default=100)
    p.add_argument("--patience", type=int, default=4)
    p.add_argument("--gradient-checkpointing", action="store_true")
    p.add_argument("--seed", type=int, default=11)
    print(json.dumps(train(p.parse_args())))


if __name__ == "__main__":
    main()
