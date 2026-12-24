"""Đưa câu hỏi ngoài (EXTERNAL_QA của lớp cũ) vào train của corpus v2, chỉ train, theo Điều.

Positive cũ (unit v51) được đổi sang Điều `số hiệu::article:nhãn` rồi sang unit của corpus v2; số hiệu trùng nhiều văn bản
trong S3 thì bỏ cả câu. Chỉ giữ câu từ 18 từ trở lên. Loại câu có Điều thuộc A_dev hoặc A_test và câu trùng gần (Jaccard 3-gram >= 0,8) với câu dev, test
hoặc test_indist. Negative N_LEX đào bằng BM25 như train chính thức.
"""

from __future__ import annotations

import argparse
import collections
import json
import re
import sys
from pathlib import Path

from labor_law_rag.official.retrieval.sparse import load, query_tokens, rank_by_query

from .split import NEAR_DUP, shingles

MIN_WORDS = 18  # chỉ giữ câu ngoài từ 18 từ trở lên (Toàn, 18/11/2026): câu ngắn kiểu "A là gì" lệch xa câu hỏi thật


def is_trivial(query: str) -> bool:
    """Câu ngoài dưới 18 từ bị loại khỏi train (không tăng trọng số câu chính thức để bù)."""
    return len(re.findall(r"\w+", query)) < MIN_WORDS


LEGACY_PAIRS = "data/processed/expand/training/rebuild_2026-11-14_v1/v5_extfix/pairs_real_v5.jsonl"
LEGACY_META = "artifacts/indexes/expand/rebuild_2026-11-14_c1_v51layer/c1/metadata/metadata.jsonl"


def build(root: Path, repo: Path) -> dict:
    sys.path.insert(0, str(repo / "scripts"))
    import score_panel as sp

    split_arts = json.loads((root / "split_articles.json").read_text(encoding="utf-8"))
    blocked = set(split_arts["a_test"]) | set(split_arts["a_dev"])
    unit_key = {}
    with (repo / LEGACY_META).open(encoding="utf-8") as handle:
        for line in handle:
            r = json.loads(line)
            unit_key[r["unit_id"]] = sp._article_key(r)
    docs_by_number = collections.defaultdict(list)
    with (root / "documents.jsonl").open(encoding="utf-8") as handle:
        for line in handle:
            d = json.loads(line)
            if d["number"]:
                docs_by_number[d["number"]].append(d["id"])
    scope = set(json.loads((root / "scope_s3.json").read_text(encoding="utf-8"))["docs"])
    by_article = collections.defaultdict(list)
    by_doc = collections.defaultdict(list)
    with (root / "units.jsonl").open(encoding="utf-8") as handle:
        for line in handle:
            u = json.loads(line)
            label = u["provision_id"].split(":", 1)[1].split(":", 1)[1]
            by_article[f"{u['doc_id']}:{label}"].append(u["unit_id"])
            by_doc[u["doc_id"]].append((u["unit_id"], f"{u['doc_id']}:{label}"))
    eval_sh = []
    for name in ("dev", "test", "test_indist"):
        for line in (root / "datasets" / f"{name}.jsonl").open(encoding="utf-8"):
            eval_sh.append(shingles(json.loads(line)["query"]))
    inv = collections.defaultdict(list)
    for i, s in enumerate(eval_sh):
        for g in s:
            inv[g].append(i)
    retriever, ids = load(root)
    row_of = {uid: i for i, uid in enumerate(ids)}
    stats = collections.Counter()
    out = (root / "datasets" / "train_external.jsonl").open("w", encoding="utf-8")
    for line in (repo / LEGACY_PAIRS).open(encoding="utf-8"):
        r = json.loads(line)
        if r["origin"] != "EXTERNAL_QA" or r["split"] != "train":
            continue
        stats["external_in"] += 1
        if is_trivial(r["query"]):
            stats["trivial_short"] += 1
            continue
        arts = set()
        ok = True
        for uid in r["positives"]:
            key = unit_key.get(uid)
            if not key or "::article:" not in key:
                ok = False
                break
            number, label = key.split("::article:")
            cands = [d for d in docs_by_number.get(number, []) if d in scope]
            if len(cands) != 1 or f"{cands[0]}:{label}" not in by_article:
                ok = False
                break
            arts.add(f"{cands[0]}:{label}")
        if not ok or not arts:
            stats["unmapped"] += 1
            continue
        if arts & blocked:
            stats["touches_dev_test_articles"] += 1
            continue
        s = shingles(r["query"])
        cand = collections.Counter(i for g in s for i in inv.get(g, []))
        if any(
            c >= 3 and len(s & eval_sh[i]) / len(s | eval_sh[i]) >= NEAR_DUP
            for i, c in cand.items()
        ):
            stats["near_duplicate_of_eval"] += 1
            continue
        gold_docs = {a.split(":")[0] for a in arts}
        res, _ = retriever.retrieve(
            query_tokens(retriever, [r["query"]]), k=100, show_progress=False
        )
        lex = []
        for i in res[0]:
            uid = ids[int(i)]
            doc, rest = uid.split(":", 1)
            art = f"{doc}:{rest.split(':', 1)[1].split('#')[0]}"
            if art in arts or doc in gold_docs:
                continue
            lex.append(uid)
            if len(lex) == 8:
                break
        struct = [u for d in gold_docs for u, a in by_doc.get(d, []) if a not in arts]
        struct = rank_by_query(retriever, row_of, r["query"], struct)  # khó nhất trước
        out.write(
            json.dumps(
                {
                    "query_id": r["query_id"],
                    "query": r["query"],
                    "query_time": None,
                    "origin": "EXTERNAL_QA",
                    "split": "train",
                    "gold": sorted(arts),
                    "positives": [u for a in sorted(arts) for u in by_article[a]],
                    "negatives": [{"type": "N_LEX", "unit_id": u} for u in lex]
                    + [{"type": "N_STRUCT", "unit_id": u} for u in struct[:4]],
                },
                ensure_ascii=False,
            )
            + "\n"
        )
        stats["kept"] += 1
    out.close()
    return dict(stats)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--repo", type=Path, default=Path("."))
    args = parser.parse_args()
    print(json.dumps(build(args.root, args.repo.resolve())))


if __name__ == "__main__":
    main()
