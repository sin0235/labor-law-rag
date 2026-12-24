"""Đánh giá truy hồi trên corpus v2: BM25, dense, lai (RRF), kèm lọc hiệu lực và mở rộng theo đồ thị văn bản.

Chỉ đo cấp truy hồi (Recall@k theo Điều). Đầu vào: thư mục corpus v2, thư mục embedding (tùy chọn), tên tập đánh giá.
"""

import argparse
import collections
import json
import random
import sys
from pathlib import Path
from typing import cast

import numpy as np

# Tìm src trong repo hoặc gói Colab có bố cục code/scripts/.
for _parent in Path(__file__).resolve().parents:
    if (_parent / "src" / "labor_law_rag").is_dir():
        sys.path.insert(0, str(_parent / "src"))
        break
from labor_law_rag.official.evaluation.evaluate import bootstrap_ci, rrf
from labor_law_rag.official.retrieval.graph import DocGraph
from labor_law_rag.official.retrieval.ranking import live_articles
from labor_law_rag.official.retrieval.sparse import load, query_tokens

# độ sâu unit lấy trước khi lọc hiệu lực, mask và gộp Điều (23/11/2026: trước đây 500; đo trên pool dense P1 dev_b, 43%
# slot top-100 là unit hết hiệu lực tại ngày hỏi, nên 500 unit có thể còn dưới 100 Điều sau lọc)
UNIT_DEPTH = 2000


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--emb", type=Path)
    parser.add_argument("--model")
    parser.add_argument("--revision")
    parser.add_argument(
        "--query-prefix", default="", help="tiền tố câu hỏi (e5: 'query: ', Qwen3/harrier: chỉ dẫn)"
    )
    parser.add_argument("--device", default="cuda")
    parser.add_argument("--sets", nargs="+", default=["dev", "test", "test_indist"])
    parser.add_argument(
        "--graph-docs", type=int, default=0, help="số văn bản láng giềng thêm vào ứng viên"
    )
    args = parser.parse_args()
    retriever, ids = load(args.root)
    meta = {}
    doc_rows = collections.defaultdict(list)
    index_of = {uid: i for i, uid in enumerate(ids)}
    with (args.root / "units.jsonl").open(encoding="utf-8") as handle:
        for line in handle:
            u = json.loads(line)
            label = u["provision_id"].split(":", 1)[1].split(":", 1)[1]
            doc_rows[u["doc_id"]].append(index_of[u["unit_id"]])
            meta[u["unit_id"]] = (
                u["doc_id"],
                f"{u['doc_id']}:{label}",
                {k: u[k] for k in ("valid_from", "valid_to", "end_known")},
            )
    neighbors = collections.defaultdict(
        set
    )  # Điều gần trùng văn bản (cặp trực tiếp, `article_equivalence.py`)
    equiv_path = args.root / "article_equiv.jsonl"
    if equiv_path.exists():
        for line in equiv_path.open(encoding="utf-8"):
            pair = json.loads(line)
            neighbors[pair["a"]].add(pair["b"])
            neighbors[pair["b"]].add(pair["a"])
    article_of = {uid: m[1] for uid, m in meta.items()}
    validity_of = {uid: m[2] for uid, m in meta.items()}
    graph = DocGraph.load(args.root, {m[0] for m in meta.values()}) if args.graph_docs else None
    dense = None
    if args.emb:
        from sentence_transformers import SentenceTransformer

        order = json.loads((args.emb / "order.json").read_text(encoding="utf-8"))
        matrix = np.concatenate([np.load(p) for p in sorted(args.emb.glob("shard_*.npy"))])
        dense = (
            order,
            matrix,
            SentenceTransformer(args.model, revision=args.revision, device=args.device),
        )
    scores, scores_for = None, None
    for name in args.sets:
        rows = [
            json.loads(line)
            for line in (args.root / "datasets" / f"{name}.jsonl").open(encoding="utf-8")
        ]
        agg = collections.defaultdict(list)
        strata = collections.defaultdict(lambda: collections.defaultdict(list))
        for r in rows:
            gold, pub = set(r["gold"]), r["query_time"]
            mask = set(
                r.get("mask", ())
            )  # Điều gold đã thấy (dev_b, test_b): bỏ khỏi xếp hạng, không tính vào gold

            def articles(unit_ids, pub=pub, mask=mask):
                # luật mặc định chung (`official.ranking`): bỏ unit hết hiệu lực tại ngày hỏi và Điều bị mask
                return live_articles(unit_ids, article_of, validity_of, pub, mask)

            res, _ = retriever.retrieve(
                query_tokens(retriever, [r["query"]]), k=UNIT_DEPTH, show_progress=False
            )
            bm25 = articles([ids[int(i)] for i in res[0]])
            runs = {"bm25": bm25}
            if dense:
                order, matrix, model = dense
                q = model.encode([args.query_prefix + r["query"]], normalize_embeddings=True)[
                    0
                ].astype(np.float16)
                top = np.argsort(-(matrix @ q))[:UNIT_DEPTH]
                runs["dense"] = articles([order[int(i)] for i in top])
                runs["hybrid"] = rrf([runs["bm25"], runs["dense"]])
            for label, ranked in list(runs.items()):
                if graph:
                    seeds = {}
                    for art in ranked[:20]:
                        seeds[art.split(":")[0]] = max(
                            seeds.get(art.split(":")[0], 0), 1.0 / (1 + len(seeds))
                        )
                    near = list(graph.expand(seeds, limit=args.graph_docs))
                    if (
                        scores is None or scores_for != r["query_id"]
                    ):  # điểm BM25 của mọi unit, tính một lần mỗi câu
                        tokens = cast(list[str], query_tokens(retriever, [r["query"]])[0])
                        scores = retriever.get_scores(tokens)
                        scores_for = r["query_id"]
                    cur_scores = scores
                    assert cur_scores is not None
                    cand = sorted(
                        (i for d in near for i in doc_rows.get(d, [])), key=lambda i: -cur_scores[i]
                    )
                    taken = set(ranked[:100])
                    extra = [a for a in articles([ids[i] for i in cand]) if a not in taken]
                    runs[label + "+graph"] = ranked[:100] + extra[:50]
            for label, ranked in runs.items():
                for k in (10, 100, 150):
                    top = set(ranked[:k])
                    value = len(gold & top) / len(gold)
                    # có ghi nhận bản sao: truy hồi Điều gần trùng văn bản với Điều gold tính là đúng
                    credited = sum(
                        1 for g in gold if g in top or neighbors.get(g, set()) & top
                    ) / len(gold)
                    for suffix, v in (("", value), (" credited", credited)):
                        agg[f"{label} R@{k}{suffix}"].append(v)
                        if r.get("stratum"):
                            strata[r["stratum"]][f"{label} R@{k}{suffix}"].append(v)
        print(f"== {name} n={len(rows)}")
        rng = random.Random(7)
        for key, vals in agg.items():
            mean, lo, hi = bootstrap_ci(vals, rng)
            print(f"   {key}: {mean:.3f} [{lo:.3f}; {hi:.3f}]")
        for stratum, items in sorted(strata.items()):
            print(f"   -- tầng {stratum} (n={len(next(iter(items.values())))})")
            for key, vals in items.items():
                mean, lo, hi = bootstrap_ci(vals, random.Random(7))
                print(f"      {key}: {mean:.3f} [{lo:.3f}; {hi:.3f}]")
        if "bm25+graph R@150" in agg and "bm25 R@150" in agg:  # chênh lệch ghép cặp theo câu
            diff = [a - b for a, b in zip(agg["bm25+graph R@150"], agg["bm25 R@150"])]
            boots = sorted(sum(rng.choices(diff, k=len(diff))) / len(diff) for _ in range(2000))
            print(
                f"   (graph - bm25) R@150: {sum(diff) / len(diff):+.3f} [{boots[50]:+.3f}; {boots[1949]:+.3f}]"
            )


if __name__ == "__main__":
    main()
