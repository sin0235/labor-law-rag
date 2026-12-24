"""Dựng pool ứng viên dev cho train reranker: BM25 top-K unit của corpus v2 cho từng câu dev (CPU, không cần GPU).

Pool BM25 chỉ là mốc đầu; khi có dense (P1 hoặc C1) nên dựng lại pool từ ứng viên của C1 để cùng phân phối với lúc chạy thật
(`--candidates-from` chưa hỗ trợ, cần thêm khi có dense). Chạy từ gốc repo: `PYTHONPATH=src python3 scripts/official_v2/rerank/prepare_reranker_pools.py`.
"""

import argparse
import json
from pathlib import Path

from labor_law_rag.official.retrieval.ranking import live_units
from labor_law_rag.official.retrieval.sparse import load, query_tokens

ROOT = Path("data/processed/official_v2/2026-11-18")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT)
    parser.add_argument("--split", default="dev")
    parser.add_argument(
        "--k", type=int, default=100, help="số Điều phân biệt của pool (không phải số unit)"
    )
    parser.add_argument("--unit-depth", type=int, default=2000)
    args = parser.parse_args()
    retriever, ids = load(args.root)
    # luật mặc định chung (`official.ranking`, 23/11/2026): bỏ unit hết hiệu lực tại ngày hỏi, bỏ Điều bị mask, k đếm theo Điều
    article_of, validity_of = {}, {}
    with (args.root / "units.jsonl").open(encoding="utf-8") as handle:
        for line in handle:
            u = json.loads(line)
            article_of[u["unit_id"]] = f"{u['doc_id']}:{u['provision_id'].split(':', 2)[2]}"
            validity_of[u["unit_id"]] = {k: u[k] for k in ("valid_from", "valid_to")}
    rows = [
        json.loads(x)
        for x in (args.root / "datasets" / f"{args.split}.jsonl").read_text("utf-8").splitlines()
    ]
    out = args.root / "datasets" / f"{args.split}_pools_bm25.jsonl"
    with out.open("w", encoding="utf-8") as sink:
        for r in rows:
            res, _ = retriever.retrieve(
                query_tokens(retriever, [r["query"]]), k=args.unit_depth, show_progress=False
            )
            candidates = live_units(
                [ids[int(i)] for i in res[0]],
                article_of,
                validity_of,
                r.get("query_time"),
                r.get("mask", ()),
                k_articles=args.k,
            )
            sink.write(
                json.dumps(
                    {
                        "query_id": r["query_id"],
                        "query": r["query"],
                        "positives": r["positives"],
                        "candidates": candidates,
                    },
                    ensure_ascii=False,
                )
                + "\n"
            )
    print(f"{len(rows)} câu -> {out}")


if __name__ == "__main__":
    main()
