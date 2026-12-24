"""Chọn bằng chứng trong ngân sách token từ đầu ra rerank của corpus v2 và chấm mức đủ gold (26/11/2026).

Đầu vào: `pools_covered.json` ({query_id: {hệ: [Điều...]}}) và `scores.jsonl` ({query_id, article, unit_id, score})
của `assemble_rerank_scores.py`. Số token đếm trên `retrieval_text` của unit đại diện. Policy: `prefix` (baseline),
`greedy`, `greedy_dedupe`, `official_full<N>` (N Điều đầu đưa mọi phần) (bỏ Điều tương đương theo `article_equiv.jsonl`), `greedy_dedupe_ref<N>` (thêm Điều cùng
văn bản được N Điều đầu viện dẫn) và `official` (cấu hình khóa trong `official/evidence.py`). Chạy trên tập test phải có `--allow-test` và chỉ chấm
`prefix`, `official` và `answering`.
Chỉ số đo việc đưa căn cứ vào context, không đo chất lượng câu trả lời.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from collections.abc import Callable
from dataclasses import replace
from functools import partial
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.append(str(Path(__file__).resolve().parents[1] / "retrieval"))
import score_rankings as sr

from labor_law_rag.official.evaluation.context_eval import evaluate_contexts, score_context
from labor_law_rag.official.evidence_selection.context_expand import ArticleIndex
from labor_law_rag.official.evidence_selection.evidence import (
    ANSWERING,
    OFFICIAL,
    SelectorConfig,
    select_evidence,
)
from labor_law_rag.official.evidence_selection.selection import (
    equivalence_map,
    pack_greedy,
    pack_prefix,
    rank_candidates,
)

BASELINE = "prefix"
REFERENCE_ANCHORS = (1, 3, 5, 10, 15, 20, 30, 50)
# số Điều đầu được đưa mọi phần, thử trên nền cấu hình chính thức
FULL_ARTICLES = (1, 2, 3, 5, 10, 20, 100)  # số Điều đầu xếp hạng được lấy viện dẫn


def _rows(path: Path):
    with path.open(encoding="utf-8") as handle:
        for line in handle:
            if line.strip():
                yield json.loads(line)


def _sha256(path: Path) -> str:
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def _tokenizer_counter(name: str) -> Callable[[str], int]:
    from transformers import AutoTokenizer

    tokenizer = AutoTokenizer.from_pretrained(name, local_files_only=True)
    return lambda text: len(tokenizer.encode(text, add_special_tokens=False, verbose=False))


def main(argv: list[str] | None = None, count_tokens: Callable[[str], int] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--pools", type=Path, required=True)
    parser.add_argument("--scores", type=Path, required=True)
    parser.add_argument("--set", default="dev_b")
    parser.add_argument("--system", required=True)
    limit = parser.add_mutually_exclusive_group()
    limit.add_argument("--budget", type=int, default=4096)
    limit.add_argument("--no-budget", action="store_true")
    parser.add_argument("--max-articles", type=int)
    parser.add_argument("--tokenizer", default="BAAI/bge-m3")
    parser.add_argument("--allow-test", action="store_true")
    # mask chỉ phục vụ chấm điểm; context dùng để trả lời phải giữ các Điều đó
    parser.add_argument("--ignore-mask", action="store_true")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    if not re.fullmatch(r"[a-z0-9_]+", args.set):
        raise SystemExit(f"tên tập không hợp lệ: {args.set}")
    if args.set.startswith("test") and not args.allow_test:
        raise SystemExit(
            f"{args.set} là tập test: cần --allow-test, chỉ chạy sau khi khóa cấu hình"
        )
    budget = None if args.no_budget else args.budget

    inputs = {
        "pools": args.pools,
        "scores": args.scores,
        "dataset": args.root / "datasets" / f"{args.set}.jsonl",
        "units": args.root / "units.jsonl",
        "article_equiv": args.root / "article_equiv.jsonl",
    }
    questions = list(_rows(inputs["dataset"]))
    if args.ignore_mask:
        questions = [{**q, "mask": []} for q in questions]
    pools = json.loads(args.pools.read_text("utf-8"))
    for q in questions:
        if args.system not in pools.get(q["query_id"], {}):
            raise SystemExit(f"{q['query_id']}: không có pool của hệ {args.system}")

    wanted = {q["query_id"] for q in questions}
    scores: dict[str, dict[str, float]] = {qid: {} for qid in wanted}
    unit_of: dict[str, dict[str, str]] = {qid: {} for qid in wanted}
    for row in _rows(args.scores):
        qid, article = row["query_id"], row["article"]
        if qid not in wanted:
            continue
        if article in scores[qid]:
            raise SystemExit(f"điểm trùng cho ({qid}, {article})")
        scores[qid][article] = row["score"]
        unit_of[qid][article] = row["unit_id"]

    rankings = {
        q["query_id"]: [a for a in pools[q["query_id"]][args.system] if a not in set(q["mask"])]
        for q in questions
    }
    # Điều đầu theo điểm rerank, để chỉ nạp văn bản cần cho viện dẫn
    depth = max(
        *REFERENCE_ANCHORS,
        *FULL_ARTICLES,
        OFFICIAL.reference_anchors,
        ANSWERING.reference_anchors,
        ANSWERING.full_articles,
    )
    anchors = {
        qid: sorted(pool, key=lambda a: -scores[qid].get(a, float("-inf")))[:depth]
        for qid, pool in rankings.items()
    }
    index = ArticleIndex.from_units(
        _rows(inputs["units"]), {a.split(":", 1)[0] for v in anchors.values() for a in v}
    )
    references = {
        q["query_id"]: {
            anchor: index.live_references(anchor, q.get("query_time"), q["mask"])
            for anchor in anchors[q["query_id"]]
        }
        for q in questions
    }
    needed = {unit_of[qid][a] for qid, pool in rankings.items() for a in pool if a in unit_of[qid]}
    needed |= {unit for refs in references.values() for items in refs.values() for _, unit in items}
    needed |= {
        unit
        for q in questions
        for anchor in anchors[q["query_id"]][: max(*FULL_ARTICLES, ANSWERING.full_articles)]
        for unit in index.live_units(anchor, q.get("query_time"))
    }
    texts = {
        u["unit_id"]: u["retrieval_text"] for u in _rows(inputs["units"]) if u["unit_id"] in needed
    }
    if needed - texts.keys():
        missing = sorted(needed - texts.keys())
        raise SystemExit(f"thiếu {len(missing)} unit trong units.jsonl, ví dụ {missing[:3]}")
    count = count_tokens or _tokenizer_counter(args.tokenizer)
    tokens_of = {uid: count(text) for uid, text in texts.items()}

    equivalents = equivalence_map(_rows(inputs["article_equiv"]))
    neighbors = sr.read_neighbors(args.root)
    per_query, selected = [], []
    for q in questions:
        qid = q["query_id"]
        try:
            candidates = rank_candidates(
                pools[qid][args.system], scores[qid], unit_of[qid], tokens_of, q["mask"]
            )
        except ValueError as error:
            raise SystemExit(f"{qid}: {error}") from error
        select = partial(
            select_evidence,
            candidates,
            index,
            tokens_of,
            equivalents,
            q.get("query_time"),
            q["mask"],
            max_articles=args.max_articles,
        )
        # cấu hình khóa; chỉ ngân sách theo tham số dòng lệnh
        policies = {
            "prefix": pack_prefix(candidates, budget, args.max_articles),
            "official": select(config=replace(OFFICIAL, budget=budget)),
            "answering": select(config=ANSWERING),  # ngân sách cố định theo cấu hình khóa
        }
        # các biến thể chỉ để chọn cấu hình trên tập phát triển
        if not args.set.startswith("test"):
            policies["greedy"] = pack_greedy(candidates, budget, args.max_articles)
            policies["greedy_dedupe"] = pack_greedy(
                candidates, budget, args.max_articles, equivalents
            )
            for n in REFERENCE_ANCHORS:
                policies[f"greedy_dedupe_ref{n}"] = select(config=SelectorConfig(budget, n))
            for n in FULL_ARTICLES:
                policies[f"official_full{n}"] = select(
                    config=replace(OFFICIAL, budget=budget, full_articles=n)
                )
        metrics = {}
        for name, selection in policies.items():
            articles = [c.article for c in selection.items]
            metrics[name] = {
                **score_context(articles, q["gold"], neighbors),
                "token_count": float(selection.token_count),
            }
            selected.append(
                {
                    "query_id": qid,
                    "policy": name,
                    "articles": articles,
                    "unit_ids": [u for c in selection.items for u in c.units],
                    "token_count": selection.token_count,
                    "referenced": [c.article for c in selection.items if c.source == "reference"],
                    "skipped": [list(item) for item in selection.skipped],
                }
            )
        per_query.append({"query_id": qid, "stratum": q["stratum"], "policies": metrics})

    results = evaluate_contexts(per_query, BASELINE)
    results["config"] = {
        "set": args.set,
        "system": args.system,
        "budget": budget,
        "max_articles": args.max_articles,
        "ignore_mask": args.ignore_mask,
        "tokenizer": args.tokenizer if count_tokens is None else "injected",
        "paths": {name: str(path) for name, path in inputs.items()},
        "sha256": {name: _sha256(path) for name, path in inputs.items()},
    }
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "results.json").write_text(
        json.dumps(results, ensure_ascii=False, indent=1), "utf-8"
    )
    with (args.out / "selected.jsonl").open("w", encoding="utf-8") as sink:
        for row in selected:
            sink.write(json.dumps(row, ensure_ascii=False) + "\n")
    for name, values in results["overall"].items():
        cells = " | ".join(
            f"{m} {values[m]['mean']:.4f}"
            for m in ("complete", "recall", "complete credited", "n_articles", "token_count")
        )
        print(f"{args.set} {args.system} {name:14s} {cells}")


if __name__ == "__main__":
    main()
