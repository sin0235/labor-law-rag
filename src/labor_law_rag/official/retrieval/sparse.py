"""Chỉ mục BM25 (bm25s, cùng bộ tách từ với lớp cũ) trên `retrieval_text` của units.jsonl."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import bm25s
from bm25s.tokenization import Tokenized

TOKENIZER = {"lower": True, "token_pattern": r"(?u)\b\w+\b", "stopwords": None}


def build(root: Path) -> dict:
    out = root / "index" / "bm25"
    out.mkdir(parents=True, exist_ok=True)
    texts, ids = [], []
    with (root / "units.jsonl").open(encoding="utf-8") as handle:
        for line in handle:
            unit = json.loads(line)
            texts.append(unit["retrieval_text"])
            ids.append(unit["unit_id"])
    tokens = bm25s.tokenize(texts, show_progress=False, **TOKENIZER)
    assert isinstance(tokens, Tokenized)
    retriever = bm25s.BM25(method="lucene")
    retriever.index(tokens, show_progress=False)
    retriever.save(out, show_progress=False)
    (root / "index" / "unit_ids.json").write_text(json.dumps(ids), encoding="utf-8")
    return {"units": len(ids), "vocab": len(tokens.vocab)}


def load(root: Path):
    retriever = bm25s.BM25.load(root / "index" / "bm25", load_corpus=False)
    ids = json.loads((root / "index" / "unit_ids.json").read_text(encoding="utf-8"))
    return retriever, ids


def query_tokens(retriever, texts: list[str]):
    return bm25s.tokenize(texts, show_progress=False, return_ids=False, **TOKENIZER)


def rank_by_query(
    retriever, row_of: dict[str, int], query: str, candidates: list[str]
) -> list[str]:
    """Các unit ứng viên xếp giảm dần theo điểm BM25 của câu hỏi (chọn N_STRUCT khó nhất trong cùng văn bản gold)."""
    scores = retriever.get_scores(query_tokens(retriever, [query])[0])
    return sorted(candidates, key=lambda u: (-float(scores[row_of[u]]), u))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(build(args.root)))


if __name__ == "__main__":
    main()
