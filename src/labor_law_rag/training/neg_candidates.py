"""Đào ứng viên negative cho câu train để LLM rà false negative (19/11/2026).

Với mỗi câu `split=train` của gói (`train/pairs.jsonl`): lấy top `dense_k` unit theo BGE-M3 gốc (chưa fine-tune, cùng
revision với C1) trên toàn corpus, chia window đúng như trainer (`build_corpus`, `encode_corpus`); gộp với negative
tĩnh của câu (N_LEX, N_STRUCT). BGE-M3 gốc được chọn thay checkpoint P1 để ứng viên không phụ thuộc mô hình đang so sánh
ở Q2. Chấm reranker và LLM là bước sau, trên file này.

Ghi `candidates.jsonl` (mỗi câu một dòng) vào `out_dir`. Không đổi dữ liệu train.
"""

from __future__ import annotations

import json
from pathlib import Path

import torch

from labor_law_rag.indexing.dense import _token_count
from labor_law_rag.training.config import ModelSpec
from labor_law_rag.training.dense import (
    _load_model,
    build_corpus,
    encode_corpus,
    unit_score_chunks,
)

ENCODER = ModelSpec(
    name="BAAI/bge-m3",
    revision="5617a9f61b028005a4858fdac845db406aefb181",
    pooling="cls",
    max_seq_length=8192,
    attn_implementation="sdpa",
)


def _device() -> tuple[torch.device, torch.dtype | None]:
    """GPU fp16 trên Kaggle; CPU fp32 chỉ để smoke test cục bộ trên corpus nhỏ."""
    if torch.cuda.is_available():
        return torch.device("cuda"), torch.float16
    return torch.device("cpu"), None


def _rows(path: Path) -> list[dict]:
    with path.open(encoding="utf-8") as handle:
        return [json.loads(line) for line in handle if line.strip()]


def dense_candidates(data_root: Path, dense_k: int, budget: int, log) -> dict[str, dict]:
    """Top `dense_k` unit (không tính positive) của BGE-M3 gốc cho từng câu train, kèm điểm positive tốt nhất."""
    units = _rows(data_root / "corpus" / "logical_retrieval_units.jsonl")
    queries = [r for r in _rows(data_root / "train" / "pairs.jsonl") if r["split"] == "train"]
    device, amp = _device()
    model = _load_model(ENCODER, device.type)
    model.max_seq_length = ENCODER.max_seq_length
    model.eval()
    tokenizer = model.tokenizer
    corpus = build_corpus(units, tokenizer, ENCODER.max_seq_length)
    log("corpus", units=len(corpus.unit_ids), windows=len(corpus.window_texts))
    encoded = encode_corpus(model, corpus, device, amp, budget)
    log("corpus_encoded")
    texts = [q["query"] for q in queries]
    lengths = [_token_count(tokenizer, t) for t in texts]
    out = {}
    for start, scores in unit_score_chunks(
        model, corpus, encoded, texts, lengths, device, amp, budget
    ):
        values, indices = scores.topk(min(dense_k + 32, scores.shape[1]), dim=1)
        for row, (vals, idx) in enumerate(zip(values.tolist(), indices.tolist(), strict=True)):
            q = queries[start + row]
            pos = set(q["positives"])
            best = max(float(scores[row, corpus.column[u]]) for u in pos)
            ranked = [
                (corpus.unit_ids[j], v)
                for v, j in zip(vals, idx, strict=True)
                if corpus.unit_ids[j] not in pos
            ][:dense_k]
            out[q["query_id"]] = {
                "best_positive_dense": best,
                "dense": [{"unit_id": u, "rank": r, "score": s} for r, (u, s) in enumerate(ranked)],
            }
        if start % 1024 == 0:
            log("dense_progress", done=start + len(values), total=len(queries))
    del model, encoded
    if device.type == "cuda":
        torch.cuda.empty_cache()
    return out


def mine(data_root: Path, out_dir: Path, dense_k: int, budget: int, log) -> dict:
    """Ghi `candidates.jsonl`: mỗi câu train một dòng gồm positive và ứng viên (dense top-k cộng negative tĩnh)."""
    out_dir.mkdir(parents=True, exist_ok=True)
    rows = [r for r in _rows(data_root / "train" / "pairs.jsonl") if r["split"] == "train"]
    log("start", train=len(rows))
    dense = dense_candidates(data_root, dense_k, budget, log)
    n_cands = 0
    with (out_dir / "candidates.jsonl").open("w", encoding="utf-8") as sink:
        for r in rows:
            cands: dict[str, dict] = {}
            for d in dense[r["query_id"]]["dense"]:
                cands[d["unit_id"]] = {
                    "src": ["DENSE"],
                    "dense_rank": d["rank"],
                    "dense_score": d["score"],
                }
            for n in r["negatives"]:
                cands.setdefault(n["unit_id"], {"src": []})["src"].append(n["type"])
            n_cands += len(cands)
            sink.write(
                json.dumps(
                    {
                        "query_id": r["query_id"],
                        "origin": r["origin"],
                        "positives": r["positives"],
                        "best_positive_dense": dense[r["query_id"]]["best_positive_dense"],
                        "candidates": [{"unit_id": u, **c} for u, c in cands.items()],
                    },
                    ensure_ascii=False,
                )
                + "\n"
            )
    log("written", queries=len(rows), candidates=n_cands)
    return {"queries": len(rows), "candidates": n_cands, "dense_k": dense_k}
