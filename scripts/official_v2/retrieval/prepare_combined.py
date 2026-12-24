"""Chuẩn bị đầu vào chấm test gộp (23/11/2026): danh sách câu duy nhất giữa các tập và xếp hạng BM25 dùng chung cho mọi model.

BM25 không phụ thuộc model nên tính một lần cho mỗi corpus. Ghi:
- `queries.jsonl`: {query_id, query, query_time} của các câu khác nhau trong `--sets` (kernel GPU `rank_dense.py` đọc tệp này);
- `bm25_rankings.jsonl.gz`: {query_id, articles}: Điều theo thứ tự xuất hiện đầu tiên trong top `UNIT_DEPTH` unit BM25, đã bỏ
  unit hết hiệu lực tại ngày hỏi, CHƯA bỏ mask (mask khác nhau giữa các tập, áp ở `score_rankings.py`);
- `bm25_meta.json`: dấu vân tay tập unit của chỉ mục BM25 (`unit_set_sha256`) và `filter_validity`; `score_rankings.py` đối chiếu
  với meta của dense và dừng khi lệch. `--no-validity-filter` chỉ cho hệ không có bộ lọc thời gian (B0).

  PYTHONPATH=src python scripts/official_v2/retrieval/prepare_combined.py --root data/processed/official_v2/2026-11-18_r9 \
      --out artifacts/runs/expand/eval_combined_2026-11-23/inputs_r9
"""

import argparse
import contextlib
import gzip
import json
from pathlib import Path

from labor_law_rag.official.retrieval.combined import (
    UNIT_DEPTH,
    article_key,
    rank_articles,
    unit_set_sha256,
)
from labor_law_rag.official.retrieval.sparse import load, query_tokens


def unique_queries(root: Path, sets: list[str]) -> list[dict]:
    seen: dict[str, dict] = {}
    for name in sets:
        with (root / "datasets" / f"{name}.jsonl").open(encoding="utf-8") as handle:
            for line in handle:
                r = json.loads(line)
                row = {
                    "query_id": r["query_id"],
                    "query": r["query"],
                    "query_time": r["query_time"],
                }
                if seen.setdefault(r["query_id"], row) != row:
                    raise SystemExit(
                        f"câu {r['query_id']} khác nhau giữa các tập (văn bản hoặc ngày hỏi)"
                    )
    return list(seen.values())


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--sets", nargs="+", default=["dev_b", "test_b", "eval_full"])
    parser.add_argument(
        "--no-validity-filter",
        action="store_true",
        help="không bỏ unit hết hiệu lực (B0); ghi vào bm25_meta.json",
    )
    parser.add_argument(
        "--emit-unfiltered",
        action="store_true",
        help="ghi thêm bm25_rankings_nofilter.jsonl.gz (không lọc hiệu lực) cho B0 của Q1",
    )
    args = parser.parse_args()
    filter_validity = not args.no_validity_filter
    args.out.mkdir(parents=True, exist_ok=True)
    queries = unique_queries(args.root, args.sets)
    with (args.out / "queries.jsonl").open("w", encoding="utf-8") as sink:
        for row in queries:
            sink.write(json.dumps(row, ensure_ascii=False) + "\n")
    retriever, ids = load(args.root)
    article_of, validity_of = {}, {}
    with (args.root / "units.jsonl").open(encoding="utf-8") as handle:
        for line in handle:
            u = json.loads(line)
            article_of[u["unit_id"]] = article_key(u["unit_id"])
            validity_of[u["unit_id"]] = {k: u[k] for k in ("valid_from", "valid_to")}
    with contextlib.ExitStack() as stack:
        sink = stack.enter_context(
            gzip.open(args.out / "bm25_rankings.jsonl.gz", "wt", encoding="utf-8")
        )
        plain = (
            stack.enter_context(
                gzip.open(args.out / "bm25_rankings_nofilter.jsonl.gz", "wt", encoding="utf-8")
            )
            if args.emit_unfiltered
            else None
        )
        for i, row in enumerate(queries, 1):
            res, _ = retriever.retrieve(
                query_tokens(retriever, [row["query"]]), k=UNIT_DEPTH, show_progress=False
            )
            unit_ids = [ids[int(j)] for j in res[0]]
            articles = rank_articles(
                unit_ids, article_of, validity_of, row["query_time"], filter_validity
            )
            sink.write(json.dumps({"query_id": row["query_id"], "articles": articles}) + "\n")
            if plain:
                every = rank_articles(unit_ids, article_of, validity_of, row["query_time"], False)
                plain.write(json.dumps({"query_id": row["query_id"], "articles": every}) + "\n")
            if i % 500 == 0:
                print(f"bm25 {i}/{len(queries)}", flush=True)
    meta = {
        "units": len(ids),
        "unit_set_sha256": unit_set_sha256(ids),
        "filter_validity": filter_validity,
        "unit_depth": UNIT_DEPTH,
        "queries": len(queries),
    }
    (args.out / "bm25_meta.json").write_text(
        json.dumps(meta, ensure_ascii=False, indent=1), "utf-8"
    )
    if args.emit_unfiltered:
        (args.out / "bm25_meta_nofilter.json").write_text(
            json.dumps(meta | {"filter_validity": False}, ensure_ascii=False, indent=1), "utf-8"
        )
    print(json.dumps({**meta, "out": str(args.out)}))


if __name__ == "__main__":
    main()
