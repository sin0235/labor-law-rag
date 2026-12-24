"""Ghép câu syn đã lọc thành `datasets/train_syn.jsonl` của corpus v2, cùng định dạng với `train_external.jsonl`.

Mỗi câu có gold là Điều của hạt giống, positive là mọi unit của Điều đó, negative N_LEX (BM25, loại cùng văn bản gold)
và N_STRUCT (Điều khác cùng văn bản gold, điểm BM25 cao nhất). Câu có `query_time` chỉ nhận negative còn hiệu lực tại
ngày đó, như câu chính thức (`train_pairs.py`; sửa 22/11/2026, bản trước để 49,7% N_LEX của syn hết hiệu lực). Chỉ nhận câu mà mọi positive còn trong `units.jsonl` của `--root` và Điều
không thuộc A_dev hoặc A_test. Chạy lại được khi có thêm lô syn: truyền mọi tệp `synthetic_queries.jsonl` một lượt.
"""

from __future__ import annotations

import argparse
import collections
import json
from pathlib import Path

from labor_law_rag.official.corpus.validity import in_force
from labor_law_rag.official.retrieval.sparse import load, query_tokens, rank_by_query


def build(root: Path, inputs: list[Path]) -> dict:
    split = json.loads((root / "split_articles.json").read_text(encoding="utf-8"))
    blocked = set(split["a_dev"]) | set(split["a_test"])
    unit_art, by_doc, valid = {}, collections.defaultdict(list), {}
    with (root / "units.jsonl").open(encoding="utf-8") as handle:
        for line in handle:
            u = json.loads(line)
            label = u["provision_id"].split(":", 1)[1].split(":", 1)[1]
            key = f"{u['doc_id']}:{label}"
            unit_art[u["unit_id"]] = key
            valid[u["unit_id"]] = {k: u[k] for k in ("valid_from", "valid_to", "end_known")}
            by_doc[u["doc_id"]].append((u["unit_id"], key))
    retriever, ids = load(root)
    row_of = {uid: i for i, uid in enumerate(ids)}
    stats = collections.Counter()
    seen = set()
    with (root / "datasets" / "train_syn.jsonl").open("w", encoding="utf-8") as sink:
        for path in inputs:
            for line in path.read_text(encoding="utf-8").splitlines():
                r = json.loads(line)
                stats["in"] += 1
                raw_arts = {unit_art.get(u) for u in r["positives"]}
                if None in raw_arts or not raw_arts:
                    stats["out_of_scope"] += 1
                    continue
                arts = {a for a in raw_arts if a is not None}
                if arts & blocked:
                    stats["touches_dev_test_articles"] += 1
                    continue
                if r["query_id"] in seen:
                    stats["duplicate_query_id"] += 1
                    continue
                seen.add(r["query_id"])
                gold_docs = {a.split(":")[0] for a in arts}
                when = r.get("query_time")

                def live(uid, when=when):
                    return not when or in_force(valid[uid], when)

                res, _ = retriever.retrieve(
                    query_tokens(retriever, [r["query"]]), k=100, show_progress=False
                )
                lex = []
                for i in res[0]:
                    uid = ids[int(i)]
                    if uid.split(":", 1)[0] in gold_docs or not live(uid):
                        continue
                    lex.append(uid)
                    if len(lex) == 8:
                        break
                struct = [
                    u for d in gold_docs for u, a in by_doc.get(d, []) if a not in arts and live(u)
                ]
                struct = rank_by_query(retriever, row_of, r["query"], struct)  # khó nhất trước
                sink.write(
                    json.dumps(
                        {
                            "query_id": r["query_id"],
                            "query": r["query"],
                            "query_time": r.get("query_time"),
                            "origin": "SYNTHETIC",
                            "split": "train",
                            "gold": sorted(arts),
                            "positives": r["positives"],
                            "negatives": [{"type": "N_LEX", "unit_id": u} for u in lex]
                            + [{"type": "N_STRUCT", "unit_id": u} for u in struct[:4]],
                            "form": r.get("form"),
                            "seed_id": r.get("seed_id"),
                        },
                        ensure_ascii=False,
                    )
                    + "\n"
                )
                stats["kept"] += 1
    return dict(stats)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--input", type=Path, nargs="+", required=True)
    args = parser.parse_args()
    print(json.dumps(build(args.root, args.input)))


if __name__ == "__main__":
    main()
