"""Chấm reranker Yuanbao cho các cặp (câu hỏi, unit đại diện) của `build_rerank_pairs.py` (24/11/2026, chạy trên Kaggle).

Một lệnh chạy một shard (`--shard K --shards N`, chia theo câu) trên mọi GPU của `--devices`: mỗi GPU một tiến trình con nạp một bản
model và chấm các cặp xen kẽ, ghi `scores_w<i>.jsonl` ({query_id, article, unit_id, score}) theo từng lô, có heartbeat và tự bỏ qua cặp
đã chấm khi chạy lại sau khi bị ngắt. Điểm là xác suất "yes" của `training.mine_rerank.yuanbao_scorer` (cùng prompt, cắt 1.024 token văn bản).

  python rerank_pairs.py --pairs pairs.jsonl.gz --queries queries.jsonl --units logical_retrieval_units.jsonl \
      --model Yuanbao-Search/Yuanbao-Reranker-4B --revision <SHA> --devices cuda:0 cuda:1 --out out/
"""

from __future__ import annotations

import argparse
import gzip
import json
import math
import subprocess
import sys
import time
from collections.abc import Callable, Iterable
from pathlib import Path


def read_pairs(path: Path) -> list[dict]:
    opener = gzip.open if path.suffix == ".gz" else open
    with opener(path, "rt", encoding="utf-8") as handle:
        return [json.loads(line) for line in handle]


def select_shard(pairs: list[dict], shard: int, shards: int) -> list[dict]:
    """Cặp của shard: câu thứ i (theo thứ tự xuất hiện đầu tiên) thuộc shard i mod shards; mọi cặp của một câu cùng shard."""
    if not 0 <= shard < shards:
        raise ValueError("shard phải nằm trong [0, shards)")
    order: dict[str, int] = {}
    for pair in pairs:
        order.setdefault(pair["query_id"], len(order))
    return [p for p in pairs if order[p["query_id"]] % shards == shard]


def worker_slice(pairs: list[dict], worker: int, workers: int) -> list[dict]:
    """Xen kẽ để độ dài văn bản cân bằng giữa các GPU."""
    return pairs[worker::workers]


def done_keys(path: Path) -> set[tuple[str, str]]:
    if not path.exists():
        return set()
    keys = set()
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            row = json.loads(line)
            keys.add((row["query_id"], row["article"]))
    return keys


def score_pairs(
    pairs: Iterable[dict],
    score: Callable[[list[tuple[str, str]]], list[float]],
    query_text: dict[str, str],
    unit_text: dict[str, str],
    out: Path,
    chunk: int,
    log: Callable[..., None] = lambda **_: None,
) -> int:
    """Chấm các cặp chưa có trong `out`, ghi nối tiếp từng lô; trả số cặp đã chấm lần này."""
    done = done_keys(out)
    todo = [p for p in pairs if (p["query_id"], p["article"]) not in done]
    started, written = time.monotonic(), 0
    with out.open("a", encoding="utf-8") as sink:
        for i in range(0, len(todo), chunk):
            batch = todo[i : i + chunk]
            values = score([(query_text[p["query_id"]], unit_text[p["unit_id"]]) for p in batch])
            if len(values) != len(batch) or any(math.isnan(v) for v in values):
                raise RuntimeError("reranker trả sai số điểm hoặc NaN")
            for p, v in zip(batch, values, strict=True):
                sink.write(json.dumps({**p, "score": v}, ensure_ascii=False) + "\n")
            sink.flush()
            written += len(batch)
            elapsed = time.monotonic() - started
            log(
                done=len(done) + written,
                todo=len(todo) - written,
                pairs_per_s=round(written / elapsed, 2),
            )
    return written


def load_texts(queries: Path, units: Path, needed_units: set[str]) -> tuple[dict, dict]:
    query_text = {}
    for line in queries.read_text(encoding="utf-8").splitlines():
        row = json.loads(line)
        query_text[row["query_id"]] = row["query"]
    unit_text = {}
    with units.open(encoding="utf-8") as handle:
        for line in handle:
            row = json.loads(line)
            if row["unit_id"] in needed_units:
                unit_text[row["unit_id"]] = row["retrieval_text"]
    return query_text, unit_text


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pairs", type=Path, required=True)
    parser.add_argument("--queries", type=Path, required=True)
    parser.add_argument("--units", type=Path, required=True)
    parser.add_argument("--model", required=True)
    parser.add_argument("--revision", required=True)
    parser.add_argument("--devices", nargs="+", default=["cuda:0", "cuda:1"])
    parser.add_argument("--shard", type=int, default=0)
    parser.add_argument("--shards", type=int, default=1)
    parser.add_argument("--limit", type=int, help="chỉ chấm N cặp đầu của shard (kiểm nhanh)")
    parser.add_argument("--chunk", type=int, default=512)
    parser.add_argument("--token-budget", type=int, default=16384)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--worker", type=int, help="nội bộ: chỉ số tiến trình con")
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    pairs = select_shard(read_pairs(args.pairs), args.shard, args.shards)
    if args.limit:
        pairs = pairs[: args.limit]
    workers = len(args.devices)

    if args.worker is None:  # tiến trình điều phối
        procs = [
            subprocess.Popen([sys.executable, *sys.argv, "--worker", str(i)])
            for i in range(workers)
        ]
        while any(p.poll() is None for p in procs):
            time.sleep(60)
            counts = [len(done_keys(args.out / f"scores_w{i}.jsonl")) for i in range(workers)]
            print(
                json.dumps({"stage": "heartbeat", "done": counts, "total": len(pairs)}), flush=True
            )
        if any(p.returncode for p in procs):
            raise SystemExit(f"tiến trình con lỗi: {[p.returncode for p in procs]}")
        total = sum(len(done_keys(args.out / f"scores_w{i}.jsonl")) for i in range(workers))
        print(json.dumps({"stage": "done", "scored": total, "expected": len(pairs)}), flush=True)
        if total != len(pairs):
            raise SystemExit(f"thiếu điểm: {total} trên {len(pairs)}")
        return

    from labor_law_rag.training.mine_rerank import yuanbao_scorer

    mine = worker_slice(pairs, args.worker, workers)
    query_text, unit_text = load_texts(args.queries, args.units, {p["unit_id"] for p in mine})
    scorer = yuanbao_scorer(
        args.model, args.revision, args.devices[args.worker], token_budget=args.token_budget
    )

    def log(**fields) -> None:
        print(json.dumps({"stage": "worker", "worker": args.worker, **fields}), flush=True)

    log(pairs=len(mine), model=args.model, revision=args.revision)
    score_pairs(
        mine,
        scorer,
        query_text,
        unit_text,
        args.out / f"scores_w{args.worker}.jsonl",
        args.chunk,
        log,
    )


if __name__ == "__main__":
    main()
