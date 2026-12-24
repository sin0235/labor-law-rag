"""Bộ đánh giá ngoài độc lập từ ALQAC (2023, 2024, 2025): corpus riêng từng năm, câu hỏi và gold theo (luật, Điều).

Không dùng để huấn luyện hay chọn checkpoint. Báo cáo kèm kiểm trùng gần với mọi câu train, dev, test của corpus v2 và một
baseline BM25 để kiểm tra đường ống. ALQAC không có ngày áp dụng nên phần hiệu lực và graph của hệ thống không phát huy.
"""

from __future__ import annotations

import argparse
import collections
import json
from pathlib import Path

import bm25s

from labor_law_rag.official.retrieval.sparse import TOKENIZER

from .split import NEAR_DUP, shingles

SETS = {
    "alqac2023_public": ("ALQAC_2023", "public_test_GOLD.json"),
    "alqac2023_private": ("ALQAC_2023", "private_test_GOLD.json"),
    "alqac2024_public": ("ALQAC_2024", "public_test_GOLD.json"),
    "alqac2024_private": ("ALQAC_2024", "private_test_GOLD.json"),
    "alqac2025_private": ("ALQAC_2025", "private_test_GOLD.json"),
    "alqac2025_train": ("ALQAC_2025", "train.json"),
}


def build(external: Path, v2: Path, out: Path) -> dict:
    out.mkdir(parents=True, exist_ok=True)
    mine = []
    for name in ("train", "train_external", "dev", "test", "test_indist"):
        for line in (v2 / "datasets" / f"{name}.jsonl").open(encoding="utf-8"):
            mine.append(shingles(json.loads(line)["query"]))
    inv = collections.defaultdict(list)
    for i, s in enumerate(mine):
        for g in s:
            inv[g].append(i)
    corpora, report = {}, {}
    for year in sorted({y for y, _ in SETS.values()}):
        units = []
        for law in json.loads((external / year / "law.json").read_text(encoding="utf-8")):
            for art in law["articles"]:
                units.append(
                    {
                        "unit_id": f"{year}:{law['id']}:{art['id']}",
                        "key": f"{law['id']}:{art['id']}",
                        "text": f"[DOCUMENT] {law['id']}\nĐiều {art['id']}. {art['text']}",
                    }
                )
        corpora[year] = units
        (out / f"corpus_{year}.jsonl").write_text(
            "".join(json.dumps(u, ensure_ascii=False) + "\n" for u in units), encoding="utf-8"
        )
    for name, (year, fname) in SETS.items():
        units = corpora[year]
        keys = {u["key"] for u in units}
        queries, missing = [], 0
        for q in json.loads((external / year / fname).read_text(encoding="utf-8")):
            gold = sorted(
                {f"{a['law_id']}:{a['article_id']}" for a in q.get("relevant_articles", [])}
            )
            if not gold or not set(gold) <= keys:
                missing += 1
                continue
            queries.append(
                {"query_id": f"{name}:{q['question_id']}", "query": q["text"], "gold": gold}
            )
        (out / f"queries_{name}.jsonl").write_text(
            "".join(json.dumps(q, ensure_ascii=False) + "\n" for q in queries), encoding="utf-8"
        )
        tokens = bm25s.tokenize([u["text"] for u in units], show_progress=False, **TOKENIZER)
        retriever = bm25s.BM25(method="lucene")
        retriever.index(tokens, show_progress=False)
        hit = {10: 0.0, 100: 0.0}
        near = 0
        for q in queries:
            qt = bm25s.tokenize([q["query"]], show_progress=False, return_ids=False, **TOKENIZER)
            res, _ = retriever.retrieve(qt, k=min(100, len(units)), show_progress=False)
            ranked = [units[int(i)]["key"] for i in res[0]]
            for k in hit:
                hit[k] += len(set(q["gold"]) & set(ranked[:k])) / len(q["gold"])
            s = shingles(q["query"])
            cand = collections.Counter(i for g in s for i in inv.get(g, []))
            near += any(
                c >= 3 and len(s & mine[i]) / len(s | mine[i]) >= NEAR_DUP for i, c in cand.items()
            )
        n = max(1, len(queries))
        report[name] = {
            "queries": len(queries),
            "skipped_gold_not_in_corpus": missing,
            "corpus_articles": len(units),
            "bm25_recall@10": round(hit[10] / n, 3),
            "bm25_recall@100": round(hit[100] / n, 3),
            "near_duplicate_of_our_questions": near,
        }
    (out / "manifest.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--external", type=Path, default=Path("data/external/alqac"))
    parser.add_argument("--v2", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(build(args.external, args.v2, args.out), ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
