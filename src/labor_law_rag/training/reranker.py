"""Fine-tune cross-encoder reranker trên dữ liệu official_v2 (train theo Điều, chọn checkpoint theo dev).

Mỗi mẫu là một nhóm: câu hỏi, một positive (một unit của Điều gold, chọn lại mỗi epoch) và `group_size - 1` negative.
Loss listwise: softmax cross-entropy trên điểm cả nhóm, nhãn là vị trí positive. Negative lấy từ `negatives` của dòng
train (N_LEX, N_STRUCT, thêm N_DENSE nếu file được đào bằng dense), tùy chọn thêm từ file negative ngoài. Dev là các
pool ứng viên có sẵn (`dev_pools.jsonl`, dựng bằng `scripts/official_v2/rerank/prepare_reranker_pools.py`); checkpoint chọn
theo Recall@10 cấp Điều SAU rerank của chính reranker trên pool dev, không theo pipeline.

Mô hình, revision và siêu tham số đến từ tham số dòng lệnh; mô-đun này không mặc định revision nào.
"""

from __future__ import annotations

import json
import math
import random
from collections.abc import Callable, Sequence
from pathlib import Path


def article_of(unit_id: str) -> str:
    """`doc:article:label#part` -> `doc:label` (cùng khóa với `gold` của dataset)."""
    doc, rest = unit_id.split(":", 1)
    return f"{doc}:{rest.split(':', 1)[1].split('#')[0]}"


def read_jsonl(path: Path) -> list[dict]:
    with Path(path).open(encoding="utf-8") as handle:
        return [json.loads(line) for line in handle if line.strip()]


def load_train_rows(paths: Sequence[Path], extra_negatives: Path | None = None) -> list[dict]:
    """Gộp các file train; dòng thiếu positive hoặc negative bị bỏ. `extra_negatives`: jsonl {query_id, unit_ids}."""
    extra: dict[str, list[str]] = {}
    if extra_negatives:
        for row in read_jsonl(extra_negatives):
            extra.setdefault(row["query_id"], []).extend(row["unit_ids"])
    rows = []
    for path in paths:
        for row in read_jsonl(path):
            gold = {article_of(u) for u in row["positives"]}
            negatives = [n["unit_id"] for n in row.get("negatives", [])] + extra.get(
                row["query_id"], []
            )
            negatives = list(dict.fromkeys(u for u in negatives if article_of(u) not in gold))
            if row["positives"] and negatives:
                rows.append(
                    {"query": row["query"], "positives": row["positives"], "negatives": negatives}
                )
    return rows


def make_group(row: dict, rng: random.Random, group_size: int) -> tuple[list[str], int]:
    """(unit_id của nhóm, vị trí positive). Positive đứng ở vị trí ngẫu nhiên; đủ negative thì lấy mẫu không lặp."""
    pool = row["negatives"]
    need = group_size - 1
    negatives = (
        rng.sample(pool, need) if len(pool) >= need else [rng.choice(pool) for _ in range(need)]
    )
    units = negatives
    index = rng.randrange(group_size)
    units = units[:index] + [rng.choice(row["positives"])] + units[index:]
    return units, index


def listwise_loss(scores, targets):
    """Cross-entropy softmax theo nhóm; `scores` (B, G), `targets` (B,)."""
    import torch

    return torch.nn.functional.cross_entropy(scores, targets)


def evaluate_pools(
    pools: Sequence[dict], score_fn: Callable[[str, list[str]], list[float]], k: int = 10
) -> dict:
    """Recall@k và MRR cấp Điều sau rerank trên pool; `score_fn(query, unit_ids)` trả điểm từng unit.

    Câu mà pool không chứa Điều gold vẫn tính (đóng góp 0) và được đếm ở `pool_ceiling`."""
    hits, rr, ceiling = 0, 0.0, 0
    for pool in pools:
        gold = {article_of(u) for u in pool["positives"]}
        candidates = pool["candidates"]
        if not any(article_of(u) in gold for u in candidates):
            continue
        ceiling += 1
        scores = score_fn(pool["query"], candidates)
        order = sorted(range(len(candidates)), key=lambda i: -scores[i])
        seen, rank = set(), 0
        for i in order:
            art = article_of(candidates[i])
            if art in seen:
                continue
            seen.add(art)
            rank += 1
            if art in gold:
                hits += rank <= k
                rr += 1.0 / rank
                break
    n = max(len(pools), 1)
    return {f"recall@{k}": hits / n, "mrr": rr / n, "pool_ceiling": ceiling / n, "n": len(pools)}


def train(args) -> dict:
    """Vòng huấn luyện. Cần torch và transformers; chạy trên GPU (Colab hoặc Kaggle)."""
    import torch
    from transformers import (
        AutoModelForSequenceClassification,
        AutoTokenizer,
        get_linear_schedule_with_warmup,
    )

    unit_text = {}
    with Path(args.units).open(encoding="utf-8") as handle:
        for line in handle:
            u = json.loads(line)
            unit_text[u["unit_id"]] = u["retrieval_text"]
    rows = load_train_rows([Path(p) for p in args.train], args.extra_negatives)
    pools = read_jsonl(args.dev_pools)
    needed = {u for r in rows for u in r["positives"] + r["negatives"]} | {
        u for p in pools for u in p["candidates"]
    }
    missing = needed - unit_text.keys()
    if missing:
        raise SystemExit(
            f"{len(missing)} unit_id không có trong units (ví dụ {sorted(missing)[:3]})"
        )
    device = "cuda" if torch.cuda.is_available() else "cpu"
    tokenizer = AutoTokenizer.from_pretrained(args.model, revision=args.revision)
    model = AutoModelForSequenceClassification.from_pretrained(
        args.model, revision=args.revision, num_labels=1
    ).to(device)
    if args.gradient_checkpointing:
        model.gradient_checkpointing_enable()
    use_bf16 = device == "cuda" and torch.cuda.is_bf16_supported()
    scaler = torch.amp.GradScaler(enabled=device == "cuda" and not use_bf16)

    def score(query: str, unit_ids: list[str]) -> torch.Tensor:
        batch = tokenizer(
            [query] * len(unit_ids),
            [unit_text[u] for u in unit_ids],
            truncation="only_second",
            max_length=args.max_length,
            padding=True,
            return_tensors="pt",
        ).to(device)
        with torch.autocast(
            device, dtype=torch.bfloat16 if use_bf16 else torch.float16, enabled=device == "cuda"
        ):
            return model(**batch).logits.squeeze(-1).float()

    @torch.no_grad()
    def dev_score(query: str, unit_ids: list[str]) -> list[float]:
        model.eval()
        out = []
        for i in range(0, len(unit_ids), args.eval_batch):
            out += score(query, unit_ids[i : i + args.eval_batch]).tolist()
        return out

    rng = random.Random(args.seed)
    torch.manual_seed(args.seed)
    steps_per_epoch = math.ceil(len(rows) / args.queries_per_step)
    total = steps_per_epoch * args.epochs
    optimizer = torch.optim.AdamW(model.parameters(), lr=args.lr, weight_decay=0.01)
    scheduler = get_linear_schedule_with_warmup(optimizer, int(0.1 * total), total)
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    log, best, stale, step = [], -1.0, 0, 0
    baseline = evaluate_pools(pools, dev_score)
    log.append({"step": 0, **baseline})
    print("dev bước 0 (chưa train):", baseline, flush=True)
    for epoch in range(args.epochs):
        order = list(range(len(rows)))
        rng.shuffle(order)
        for start in range(0, len(order), args.queries_per_step):
            model.train()
            batch_rows = [rows[i] for i in order[start : start + args.queries_per_step]]
            logits, targets = [], []
            for row in batch_rows:
                units, index = make_group(row, rng, args.group_size)
                logits.append(score(row["query"], units))
                targets.append(index)
            loss = listwise_loss(torch.stack(logits), torch.tensor(targets, device=device))
            optimizer.zero_grad(set_to_none=True)
            scaler.scale(loss).backward()
            scaler.unscale_(optimizer)
            torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
            scaler.step(optimizer)
            scaler.update()
            scheduler.step()
            step += 1
            if step % args.eval_every == 0 or step == total:
                metrics = evaluate_pools(pools, dev_score)
                log.append({"step": step, "loss": float(loss), **metrics})
                print(f"bước {step}/{total} loss {float(loss):.4f} dev {metrics}", flush=True)
                key = metrics["recall@10"] + 1e-3 * metrics["mrr"]
                if key > best:
                    best, stale = key, 0
                    model.save_pretrained(out_dir / "best")
                    tokenizer.save_pretrained(out_dir / "best")
                    (out_dir / "best" / "selected.json").write_text(
                        json.dumps({"step": step, **metrics}), encoding="utf-8"
                    )
                else:
                    stale += 1
                    if stale >= args.patience:
                        print("dừng sớm", flush=True)
                        (out_dir / "log.json").write_text(json.dumps(log), encoding="utf-8")
                        return {"best": best, "steps": step}
    (out_dir / "log.json").write_text(json.dumps(log), encoding="utf-8")
    return {"best": best, "steps": step}
