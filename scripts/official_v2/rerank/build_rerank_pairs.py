"""Dựng danh sách cặp (câu hỏi, Điều) để reranker chấm cho Q1 và Q2 (24/11/2026).

Với mỗi câu của tập `--set`, lấy pool top `--depth` Điều của từng hệ trong `--systems` (cùng xếp hạng như `score_rankings.py`,
qua `make_runs`), gộp thành hợp các Điều và chọn cho mỗi (câu, Điều) một unit đại diện: unit còn hiệu lực tại ngày hỏi (nếu Điều không
có unit nào còn hiệu lực thì mọi unit của nó) có điểm BM25 cao nhất với câu hỏi. Một unit đại diện dùng chung cho mọi hệ nên điểm
reranker của một Điều như nhau giữa các hệ. Corpus v2 chia Điều dài thành nhiều unit; chọn theo BM25 để không mặc định lấy phần
đầu của Điều dài, nhưng là xấp xỉ, không phải max trên mọi cửa sổ như proposal.

Ghi `pairs.jsonl` ({query_id, article, unit_id}), `pools.json` ({query_id: {hệ: [Điều...]}}) và `summary.json`.
"""

from __future__ import annotations

import argparse
import collections
import json
import sys
from pathlib import Path
from typing import cast

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.append(str(Path(__file__).resolve().parents[1] / "retrieval"))
import score_rankings as sr

from labor_law_rag.official.corpus.validity import in_force
from labor_law_rag.official.retrieval.exact_reference import ExactReference
from labor_law_rag.official.retrieval.sparse import query_tokens


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--bm25", type=Path, required=True)
    parser.add_argument("--bm25-nofilter", type=Path, required=True)
    parser.add_argument(
        "--dense", nargs="+", required=True, help="tag=đường_dẫn (có cả <tag>_nofilter cho B0)"
    )
    parser.add_argument("--b0", required=True, help="tag dense của B0")
    parser.add_argument("--q2", nargs="+", default=[], help="khe dense của c1x[...]")
    parser.add_argument(
        "--systems", nargs="+", required=True, help="tên hệ lấy pool, ví dụ b0+x[3:2:1] c1x[base]"
    )
    parser.add_argument(
        "--q2-tuned",
        nargs="*",
        default=[],
        metavar="TAG=E:D:B",
        help="độ nhạy: trọng số fusion riêng cho khe dense TAG (hệ c1xt[TAG]), như score_rankings.py",
    )
    parser.add_argument("--set", default="test_b")
    parser.add_argument("--depth", type=int, default=100)
    parser.add_argument(
        "--all-units",
        action="store_true",
        help="ghi mọi unit còn hiệu lực của mỗi Điều (max-pool như proposal) thay vì một unit đại diện",
    )
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()

    dense_paths = dict(e.partition("=")[::2] for e in args.dense)
    dense = {t: sr.read_rankings(Path(p)) for t, p in dense_paths.items()}
    graph = sr.GraphContext(args.root)
    exact = ExactReference(args.root)
    q1 = sr.Q1(
        b0=args.b0,
        bm25_nofilter=sr.read_rankings(args.bm25_nofilter),
        graph=graph,
        exact=exact,
        fusions={"3:2:1": (3, 2, 1)},
        q2=tuple(args.q2),
        q2_tuned={t: sr.parse_fusion(w) for t, _, w in (e.partition("=") for e in args.q2_tuned)},
    )
    bm25 = sr.read_rankings(args.bm25)
    index_of = {uid: i for i, uid in enumerate(graph.ids)}
    rows = [
        json.loads(x)
        for x in (args.root / "datasets" / f"{args.set}.jsonl").read_text("utf-8").splitlines()
    ]
    args.out.mkdir(parents=True, exist_ok=True)
    stats = collections.Counter()
    pools: dict[str, dict[str, list[str]]] = {}
    with (args.out / "pairs.jsonl").open("w", encoding="utf-8") as sink:
        for r in rows:
            runs = sr.make_runs(r, bm25, dense, q1)
            missing = [s for s in args.systems if s not in runs]
            if missing:
                raise SystemExit(f"thiếu hệ {missing}; có {sorted(runs)}")
            pools[r["query_id"]] = {s: runs[s][: args.depth] for s in args.systems}
            union = list(dict.fromkeys(a for s in args.systems for a in pools[r["query_id"]][s]))
            tokens = cast(list[str], query_tokens(graph.retriever, [r["query"]])[0])
            scores = graph.retriever.get_scores(tokens)
            for art in union:
                units = exact.units_of.get(art, [])
                if not units:
                    stats["article_without_unit"] += 1
                    continue
                live = [
                    u for u in units if in_force(exact.validity_of[u], r["query_time"])
                ] or units
                best = max(live, key=lambda u: scores[index_of[u]])
                stats["multi_unit_articles"] += len(units) > 1
                stats["not_first_unit"] += best != units[0]
                for unit in live if args.all_units else [best]:
                    stats["pairs"] += 1
                    sink.write(
                        json.dumps(
                            {"query_id": r["query_id"], "article": art, "unit_id": unit},
                            ensure_ascii=False,
                        )
                        + "\n"
                    )
            stats["queries"] += 1
    (args.out / "pools.json").write_text(json.dumps(pools, ensure_ascii=False), "utf-8")
    summary = {"set": args.set, "depth": args.depth, "systems": args.systems, **stats}
    (args.out / "summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=1), "utf-8"
    )
    print(json.dumps(summary, ensure_ascii=False))


if __name__ == "__main__":
    main()
