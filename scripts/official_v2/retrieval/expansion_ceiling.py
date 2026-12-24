"""Trần của nguồn bổ sung cùng văn bản cho context đã chọn (26/11/2026).

Đầu vào là `selected.jsonl` của `eval_context.py`. Với `--anchors` Điều đầu của context, lấy ứng viên theo từng nguồn
(`context_expand.py`), bỏ Điều đã chọn, Điều bị mask và Điều không còn unit hiệu lực tại ngày hỏi, rồi đếm số cặp gold
còn thiếu mà ứng viên chứa. Đây là trần: giả sử mọi ứng viên đều vào được context, không tính ngân sách.
`same_document` (mọi Điều cùng văn bản) chỉ để đối chiếu.
"""

from __future__ import annotations

import argparse
import collections
import json
import re
import statistics
from pathlib import Path

from labor_law_rag.official.evidence_selection.context_expand import (
    SOURCES,
    ArticleIndex,
    expansion_candidates,
)


def _rows(path: Path):
    with path.open(encoding="utf-8") as handle:
        for line in handle:
            if line.strip():
                yield json.loads(line)


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--selected", type=Path, required=True)
    parser.add_argument("--policy", required=True)
    parser.add_argument("--set", default="dev_b")
    parser.add_argument("--anchors", type=int, default=5)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    if not re.fullmatch(r"[a-z0-9_]+", args.set):
        raise SystemExit(f"tên tập không hợp lệ: {args.set}")
    if args.anchors <= 0:
        raise SystemExit("anchors phải lớn hơn 0")
    if args.set.startswith("test"):
        raise SystemExit("đo trần chỉ dùng để thiết kế, không chạy trên tập test")

    questions = {r["query_id"]: r for r in _rows(args.root / "datasets" / f"{args.set}.jsonl")}
    selected = {
        r["query_id"]: r["articles"] for r in _rows(args.selected) if r["policy"] == args.policy
    }
    if questions.keys() - selected.keys():
        raise SystemExit(f"thiếu context của policy {args.policy} cho một số câu")
    docs = {a.split(":", 1)[0] for q in questions for a in selected[q][: args.anchors]}

    index = ArticleIndex.from_units(_rows(args.root / "units.jsonl"), docs)
    labels = index.articles_of_doc

    names = [*SOURCES, "all", "same_document"]
    recovered = collections.Counter()
    completed = collections.Counter()
    added: dict[str, list[int]] = collections.defaultdict(list)
    missed_pairs = missed_questions = 0
    for qid, q in questions.items():
        context = selected[qid]
        anchors = context[: args.anchors]
        missed = set(q["gold"]) - set(context)
        missed_pairs += len(missed)
        missed_questions += bool(missed)
        blocked = set(context) | set(q["mask"])

        for name in names:
            if name == "same_document":
                found = {
                    f"{a.split(':')[0]}:{x}"
                    for a in anchors
                    for x in labels.get(a.split(":")[0], [])
                }
            else:
                sources = SOURCES if name == "all" else (name,)
                found = {
                    c[0]
                    for c in expansion_candidates(
                        anchors, index.text_of, index.heading_of, labels, sources
                    )
                }
            found = {
                a for a in found - blocked if index.live_unit(a, q.get("query_time")) is not None
            }
            recovered[name] += len(missed & found)
            completed[name] += bool(missed) and missed <= found
            added[name].append(len(found))

    out = {
        "set": args.set,
        "policy": args.policy,
        "anchors": args.anchors,
        "n": len(questions),
        "missed_pairs": missed_pairs,
        "missed_questions": missed_questions,
        "sources": {
            name: {
                "recovered": recovered[name],
                "median_added": statistics.median(added[name]),
                "questions_completed": completed[name],
            }
            for name in names
        },
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(out, ensure_ascii=False, indent=1), "utf-8")
    print(json.dumps(out, ensure_ascii=False))


if __name__ == "__main__":
    main()
