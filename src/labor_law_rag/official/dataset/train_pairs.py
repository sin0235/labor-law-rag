"""Dựng cặp huấn luyện (train) và tệp đánh giá (dev, test, test_indist) từ `split.jsonl`.

Positive là mọi unit của Điều gold. Negative: N_LEX là unit BM25 đầu bảng không thuộc Điều gold và không cùng văn bản
với Điều gold; N_STRUCT là unit của Điều khác trong cùng văn bản với một Điều gold, chọn các unit có điểm BM25
với câu hỏi cao nhất (khó nhất; trước 18/11/2026 lấy ngẫu nhiên). Mọi negative chỉ lấy unit còn hiệu lực
tại ngày đăng, để không dạy mô hình đẩy Điều đúng thời điểm xuống.
"""

from __future__ import annotations

import argparse
import collections
import json
from pathlib import Path

from labor_law_rag.official.corpus.validity import in_force
from labor_law_rag.official.retrieval.sparse import load, query_tokens, rank_by_query

from .gold_review import excluded

N_LEX = 8
N_STRUCT = 4
POOL = 200


def build(root: Path) -> dict:
    retriever, ids = load(root)
    row_of = {uid: i for i, uid in enumerate(ids)}
    by_article = collections.defaultdict(list)
    by_doc = collections.defaultdict(list)
    valid = {}
    with (root / "units.jsonl").open(encoding="utf-8") as handle:
        for line in handle:
            u = json.loads(line)
            label = u["provision_id"].split(":", 1)[1].split(":", 1)[1]
            by_article[f"{u['doc_id']}:{label}"].append(u["unit_id"])
            by_doc[u["doc_id"]].append((u["unit_id"], f"{u['doc_id']}:{label}"))
            valid[u["unit_id"]] = {k: u[k] for k in ("valid_from", "valid_to", "end_known")}
    qa = {}
    for line in (root / "qa.jsonl").open(encoding="utf-8"):
        r = json.loads(line)
        qa[r["query_id"]] = r
    out = root / "datasets"
    out.mkdir(exist_ok=True)
    files = {
        s: (out / f"{s}.jsonl").open("w", encoding="utf-8")
        for s in ("train", "dev", "test", "test_indist")
    }
    stats = collections.Counter()
    review_train, review_eval = excluded(root, train=True), excluded(root)
    try:
        for line in (root / "split.jsonl").open(encoding="utf-8"):
            r = json.loads(line)
            if r["split"] not in files:
                continue
            # câu gold chưa đầy đủ (còn trích dẫn không giải được) không vào bất kỳ tập nào; train sạch như dev/test
            if not r["complete"]:
                stats[f"{r['split']}_dropped_incomplete"] += 1
                continue
            if r["query_id"] in (review_train if r["split"] == "train" else review_eval):
                stats[f"{r['split']}_dropped_llm_review"] += 1
                continue
            q = qa[r["query_id"]]
            pub = q["publication_date"]
            positives = [u for a in r["gold"] for u in by_article.get(a, [])]
            row = {
                "query_id": r["query_id"],
                "query": q["question"],
                "query_time": pub,
                "origin": "OFFICIAL_QA",
                "split": r["split"],
                "gold": r["gold"],
                "gold_keys": r["gold_keys"],
                "positives": positives,
            }
            if r["split"] == "train":
                gold_arts, gold_docs = set(r["gold"]), {a.split(":")[0] for a in r["gold"]}
                res, _ = retriever.retrieve(
                    query_tokens(retriever, [q["question"]]), k=POOL, show_progress=False
                )
                lex = []
                for i in res[0]:
                    uid = ids[int(i)]
                    doc, rest = uid.split(":", 1)
                    art = f"{doc}:{rest.split(':', 1)[1].split('#')[0]}"
                    if art in gold_arts or doc in gold_docs or not in_force(valid[uid], pub):
                        continue
                    lex.append(uid)
                    if len(lex) == N_LEX:
                        break
                struct = [
                    uid
                    for d in gold_docs
                    for uid, art in by_doc.get(d, [])
                    if art not in gold_arts and in_force(valid[uid], pub)
                ]
                struct = rank_by_query(retriever, row_of, q["question"], struct)
                row["negatives"] = [{"type": "N_LEX", "unit_id": u} for u in lex] + [
                    {"type": "N_STRUCT", "unit_id": u} for u in struct[:N_STRUCT]
                ]
                stats["train_without_positive"] += not positives
            stats[r["split"]] += 1
            files[r["split"]].write(json.dumps(row, ensure_ascii=False) + "\n")
    finally:
        for f in files.values():
            f.close()
    return dict(stats)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(build(args.root)))


if __name__ == "__main__":
    main()
