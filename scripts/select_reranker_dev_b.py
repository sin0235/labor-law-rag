"""Chọn reranker cho pipeline trên dev_b của corpus r4 (không phải tập test).

Bối cảnh (docs/06 mục 17): Toàn chốt Yuanbao-Reranker-4B ngày 19/11/2026 theo bài thi 627 cặp negative của câu
train; đợt rà graph chọn zerank-2 trên 143 câu (cũng là tập test). Hai bằng chứng không phủ nhau, và cả hai đều
không chọn trên dev. Script này so các reranker trên cùng một pool của 400 câu dev_b (`split=dev`, OFFICIAL_QA)
trong gói `phctontrn/tlcn-train-v2-20261118` (FREEZE b484b70f…).

Các bước (mỗi bước một lệnh con, ghi vào `--out`):
- `pool`: BM25 (đúng tokenizer và tham số của `indexing/sparse.py`) và BGE-M3 gốc (đúng revision và cách chia
  window của trainer) trên toàn corpus; gộp RRF k=60 hai kênh trọng số bằng nhau; bỏ `mask_units` của câu (chấm
  kiểu lọc như `training/dense.py evaluate_dev`); giữ `--depth` unit đầu. Không lọc hiệu lực theo thời gian
  (giới hạn: pool có thể chứa phiên bản không hiệu lực; mọi reranker nhận cùng pool).
- `rerank`: chấm lại pool bằng một reranker (`bge`, hoặc tên trong `LLM_RERANKERS`), ghi từng câu, chạy tiếp được.
- `score`: recall@10 và MRR@10 cấp Điều kiểu lọc (đổi alias `credit_units` sang unit gold, gom Điều theo thứ tự
  như `article_ranking`), CI bootstrap ghép cặp theo câu (10.000 lần, seed 7) và số câu thắng/thua.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import random
import sys
import time
from pathlib import Path

FREEZE_SHA256 = "b484b70f08e699d4ad671f3bdc85b8f3e6d1efe2763f2785f4cf7f3d384d0d9b"
REQUIRED = (
    "train/pairs.jsonl",
    "corpus/logical_retrieval_units.jsonl",
    "corpus/metadata.jsonl",
    "corpus/graph_edges.jsonl",
)
CHANNEL_DEPTH = 300
RRF_K = 60
BOOTSTRAP = 10_000
SEED = 7
CUTOFF = 10


def log(stage: str, **fields) -> None:
    print(
        json.dumps({"stage": stage, "t": round(time.time(), 1), **fields}, ensure_ascii=False),
        flush=True,
    )


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def read_jsonl(path: Path) -> list[dict]:
    with path.open(encoding="utf-8") as handle:
        return [json.loads(line) for line in handle if line.strip()]


def check_package(root: Path) -> dict:
    """Dừng nếu FREEZE hoặc file đầu vào lệch sha; trả sha đã kiểm."""
    got = sha256(root / "FREEZE.json")
    if got != FREEZE_SHA256:
        raise SystemExit(f"FREEZE.json lệch: {got}")
    files = json.loads((root / "FREEZE.json").read_text(encoding="utf-8"))["files"]
    checked = {"FREEZE.json": got}
    for rel in REQUIRED:
        value = sha256(root / rel)
        if value != files[rel]["sha256"]:
            raise SystemExit(f"lệch sha256 so với FREEZE.json: {rel}")
        checked[rel] = value
    return checked


def dev_rows(root: Path) -> list[dict]:
    rows = [r for r in read_jsonl(root / "train/pairs.jsonl") if r["split"] == "dev"]
    if not rows or any(r["origin"] != "OFFICIAL_QA" for r in rows):
        raise SystemExit("dev_b phải gồm toàn câu OFFICIAL_QA")
    return sorted(rows, key=lambda r: r["query_id"])


def rrf(channels: list[list[str]], k: int = RRF_K) -> list[str]:
    """Gộp RRF trọng số bằng nhau; hòa điểm thì theo unit_id để thứ tự xác định."""
    score: dict[str, float] = {}
    for ranking in channels:
        for rank, uid in enumerate(ranking, 1):
            score[uid] = score.get(uid, 0.0) + 1.0 / (k + rank)
    return sorted(score, key=lambda uid: (-score[uid], uid))


# ---------------------------------------------------------------------------------------------
# pool


def bm25_rankings(units: list[dict], queries: list[str], depth: int) -> list[list[str]]:
    import bm25s
    import numpy as np

    from labor_law_rag.indexing.sparse import _BM25, _TOKENIZER

    tokenized = bm25s.tokenize(
        [u["retrieval_text"] for u in units],
        lower=_TOKENIZER["lower"],
        token_pattern=_TOKENIZER["token_pattern"],
        stopwords=_TOKENIZER["stopwords"],
        show_progress=False,
    )
    retriever = bm25s.BM25(**_BM25)
    retriever.index(tokenized, show_progress=False)
    out = []
    for query in queries:
        terms = bm25s.tokenize(
            [query],
            lower=_TOKENIZER["lower"],
            token_pattern=_TOKENIZER["token_pattern"],
            stopwords=_TOKENIZER["stopwords"],
            show_progress=False,
            return_ids=False,
        )[0]
        if not terms:
            out.append([])
            continue
        scores = retriever.get_scores(terms)
        top = np.argsort(-scores, kind="stable")[:depth]
        out.append([units[i]["unit_id"] for i in top if scores[i] > 0])
    return out


def dense_rankings(
    units: list[dict], queries: list[str], depth: int, budget: int
) -> list[list[str]]:
    import torch

    from labor_law_rag.indexing.dense import _token_count
    from labor_law_rag.training.config import ModelSpec
    from labor_law_rag.training.dense import (
        _load_model,
        build_corpus,
        encode_corpus,
        unit_score_chunks,
    )

    spec = ModelSpec(
        name="BAAI/bge-m3",
        revision="5617a9f61b028005a4858fdac845db406aefb181",
        pooling="cls",
        max_seq_length=8192,
        attn_implementation="sdpa",
    )
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    amp = torch.float16 if device.type == "cuda" else None

    def gpu_memory(stage: str) -> None:
        """Ghi bộ nhớ GPU (lượt 1 tràn bộ nhớ khi encode: 14,5 GB dùng nhưng PyTorch chỉ cấp 3,3 GB)."""
        if device.type == "cuda":
            free, total = torch.cuda.mem_get_info()
            log(
                stage,
                free_gb=round(free / 2**30, 2),
                total_gb=round(total / 2**30, 2),
                allocated_gb=round(torch.cuda.memory_allocated() / 2**30, 2),
                reserved_gb=round(torch.cuda.memory_reserved() / 2**30, 2),
                budget=budget,
            )

    gpu_memory("gpu_before_model")
    model = _load_model(spec, device.type)
    model.max_seq_length = spec.max_seq_length
    model.eval()
    gpu_memory("gpu_after_model")
    corpus = build_corpus(units, model.tokenizer, spec.max_seq_length)
    log("dense_corpus", units=len(corpus.unit_ids), windows=len(corpus.window_texts))
    gpu_memory("gpu_before_encode")
    encoded = encode_corpus(model, corpus, device, amp, budget)
    gpu_memory("gpu_after_encode")
    log("dense_encoded")
    lengths = [_token_count(model.tokenizer, q) for q in queries]
    out: list[list[str]] = []
    for _, scores in unit_score_chunks(
        model, corpus, encoded, queries, lengths, device, amp, budget
    ):
        _, idx = scores.topk(min(depth, scores.shape[1]), dim=1)
        out.extend([corpus.unit_ids[j] for j in row] for row in idx.tolist())
    del model, encoded
    return out


def cmd_pool(args) -> None:
    root, out = Path(args.data_root), Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    checked = check_package(root)
    rows = dev_rows(root)
    units = read_jsonl(root / "corpus/logical_retrieval_units.jsonl")
    log("loaded", dev=len(rows), units=len(units))
    queries = [r["query"] for r in rows]
    t0 = time.time()
    bm25 = bm25_rankings(units, queries, CHANNEL_DEPTH)
    log("bm25_done", seconds=round(time.time() - t0, 1))
    t0 = time.time()
    dense = dense_rankings(units, queries, CHANNEL_DEPTH, args.budget)
    log("dense_done", seconds=round(time.time() - t0, 1))
    with (out / "pools.jsonl").open("w", encoding="utf-8") as sink:
        for row, b, d in zip(rows, bm25, dense, strict=True):
            mask = set(row.get("mask_units") or ())
            fused = [u for u in rrf([b, d]) if u not in mask][: args.depth]
            sink.write(
                json.dumps(
                    {
                        "query_id": row["query_id"],
                        "units": fused,
                        "bm25": [u for u in b if u not in mask][: args.depth],
                        "dense": [u for u in d if u not in mask][: args.depth],
                    },
                    ensure_ascii=False,
                )
                + "\n"
            )
    receipt = {
        "status": "COMPLETED",
        "inputs_sha256": checked,
        "dev_queries": len(rows),
        "depth": args.depth,
        "channel_depth": CHANNEL_DEPTH,
        "rrf_k": RRF_K,
        "pools_sha256": sha256(out / "pools.jsonl"),
    }
    (out / "pool_receipt.json").write_text(json.dumps(receipt, indent=2), encoding="utf-8")
    log("pool_done", **{k: v for k, v in receipt.items() if k != "inputs_sha256"})


# ---------------------------------------------------------------------------------------------
# rerank


def load_reranker(name: str, device: str):
    if name == "bge":
        from labor_law_rag.retrieval.reranker import B0Reranker

        return B0Reranker(device=device)
    from labor_law_rag.retrieval.llm_reranker import LlmYesReranker

    return LlmYesReranker(name, device=device)


def cmd_rerank(args) -> None:
    root, out = Path(args.data_root), Path(args.out)
    pools = read_jsonl(out / "pools.jsonl")
    if args.limit:
        pools = pools[: args.limit]
    rows = {r["query_id"]: r for r in dev_rows(root)}
    need = {u for p in pools for u in p["units"]}
    text, source = {}, {}
    with (root / "corpus/logical_retrieval_units.jsonl").open(encoding="utf-8") as handle:
        for line in handle:
            unit = json.loads(line)
            if unit["unit_id"] in need:
                text[unit["unit_id"]] = unit["retrieval_text"]
    with (root / "corpus/metadata.jsonl").open(encoding="utf-8") as handle:
        for line in handle:
            meta = json.loads(line)
            if meta["unit_id"] in need:
                source[meta["unit_id"]] = meta["source_entity_id"]
    target = out / f"rerank_{args.tag}.jsonl"
    done = {r["query_id"] for r in read_jsonl(target)} if target.exists() else set()
    reranker = load_reranker(args.model, args.device)
    log(
        "rerank_start",
        model=args.model,
        info=getattr(reranker, "model_info", {}),
        todo=len(pools) - len(done),
    )
    started = time.time()
    with target.open("a", encoding="utf-8") as sink:
        for n, pool in enumerate(pools):
            if pool["query_id"] in done:
                continue
            if args.deadline and time.time() > args.deadline:
                log("rerank_deadline", model=args.model, done=n)
                break
            windows = [
                {"unit_id": u, "source_entity_id": source[u], "text": text[u]}
                for u in pool["units"]
            ]
            t0 = time.time()
            ranked = reranker.rerank(rows[pool["query_id"]]["query"], windows)
            sink.write(
                json.dumps(
                    {
                        "query_id": pool["query_id"],
                        "units": [r["unit_id"] for r in ranked],
                        "scores": [r["reranker_score"] for r in ranked],
                        "seconds": round(time.time() - t0, 3),
                    },
                    ensure_ascii=False,
                )
                + "\n"
            )
            sink.flush()
            if n % 20 == 0:
                log(
                    "rerank_progress",
                    model=args.model,
                    done=n + 1,
                    total=len(pools),
                    elapsed=round(time.time() - started, 1),
                )
    info = dict(getattr(reranker, "model_info", {}))
    (out / f"rerank_{args.tag}_receipt.json").write_text(
        json.dumps(
            {
                "model": args.model,
                "model_info": info,
                "rows": len(read_jsonl(target)),
                "sha256": sha256(target),
            },
            indent=2,
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    log("rerank_done", model=args.model, rows=len(read_jsonl(target)))


# ---------------------------------------------------------------------------------------------
# score


def article_metrics(units: list[str], row: dict, article_of: dict) -> dict | None:
    alias = dict(row.get("credit_units") or {})
    ranked = list(dict.fromkeys(alias.get(u, u) for u in units))
    articles = list(dict.fromkeys(a for u in ranked if (a := article_of.get(u))))
    gold = {a for u in row["positives"] if (a := article_of.get(u))}
    if not gold:
        return None
    top = articles[:CUTOFF]
    rank = next((i for i, a in enumerate(top, 1) if a in gold), None)
    return {
        "article_recall@10": len(gold & set(top)) / len(gold),
        "article_mrr@10": 1.0 / rank if rank else 0.0,
        "article_recall@100": len(gold & set(articles[:100])) / len(gold),
    }


def paired(a: list[float], b: list[float]) -> dict:
    diff = [x - y for x, y in zip(a, b, strict=True)]
    rng = random.Random(SEED)
    n = len(diff)
    means = sorted(sum(diff[rng.randrange(n)] for _ in range(n)) / n for _ in range(BOOTSTRAP))
    return {
        "delta": sum(diff) / n,
        "ci95": [means[int(0.025 * BOOTSTRAP)], means[int(0.975 * BOOTSTRAP) - 1]],
        "wins": sum(d > 0 for d in diff),
        "losses": sum(d < 0 for d in diff),
        "n": n,
    }


def cmd_score(args) -> None:
    # Cùng hàm gán Điều mà `build_view` dùng cho `view.article` (trainer chấm dev bằng view.article).
    from labor_law_rag.evaluation.train_mining import article_key

    root, out = Path(args.data_root), Path(args.out)
    rows = {r["query_id"]: r for r in dev_rows(root)}
    pools = {p["query_id"]: p for p in read_jsonl(out / "pools.jsonl")}
    need = {u for p in pools.values() for u in p["units"]} | {
        u for r in rows.values() for u in r["positives"]
    }
    need |= {u for r in rows.values() for u in (r.get("credit_units") or {})}
    article_of = {
        m["unit_id"]: article_key(m)
        for m in read_jsonl(root / "corpus/metadata.jsonl")
        if m["unit_id"] in need
    }
    systems = {"RRF": {q: p["units"] for q, p in pools.items()}}
    for path in sorted(out.glob("rerank_*.jsonl")):
        systems[path.stem.removeprefix("rerank_")] = {
            r["query_id"]: r["units"] for r in read_jsonl(path)
        }
    common = sorted(set.intersection(*(set(v) for v in systems.values())))
    per = {name: {} for name in systems}
    for name, ranked in systems.items():
        for q in common:
            value = article_metrics(ranked[q], rows[q], article_of)
            if value is not None:
                per[name][q] = value
    scored = sorted(set.intersection(*(set(v) for v in per.values())))
    report = {
        "queries_common": len(common),
        "queries_scored": len(scored),
        "systems": {},
        "paired": {},
    }
    for name, values in per.items():
        report["systems"][name] = {
            m: sum(values[q][m] for q in scored) / len(scored)
            for m in ("article_recall@10", "article_mrr@10", "article_recall@100")
        }
    names = list(systems)
    for i, a in enumerate(names):
        for b in names[i + 1 :]:
            report["paired"][f"{a} - {b}"] = {
                m: paired([per[a][q][m] for q in scored], [per[b][q][m] for q in scored])
                for m in ("article_recall@10", "article_mrr@10")
            }
    (out / "score.json").write_text(
        json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    log(
        "score_done",
        **{k: report[k] for k in ("queries_common", "queries_scored")},
        systems=report["systems"],
    )


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="cmd", required=True)
    for name in ("pool", "rerank", "score"):
        p = sub.add_parser(name)
        p.add_argument("--data-root", required=True)
        p.add_argument("--out", required=True)
        if name == "pool":
            p.add_argument("--depth", type=int, default=100)
            p.add_argument("--budget", type=int, default=16384)
        if name == "rerank":
            p.add_argument("--model", required=True)
            p.add_argument("--tag", required=True)
            p.add_argument("--device", default="cuda:0")
            p.add_argument("--limit", type=int, default=0)
            p.add_argument(
                "--deadline", type=float, default=0.0, help="epoch giây; quá hạn thì dừng sạch"
            )
    args = parser.parse_args(argv)
    {"pool": cmd_pool, "rerank": cmd_rerank, "score": cmd_score}[args.cmd](args)


if __name__ == "__main__":
    sys.exit(main())
