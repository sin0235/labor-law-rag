"""Tập đánh giá cho câu nhiều Điều (phương án B và toàn pool), không đổi split và không đổi train.

`dev_b`, `test_b`: câu có ít nhất một Điều gold trong A_dev (A_test); chỉ chấm các Điều gold chưa thấy (`gold`, thuộc tập đó và còn
hiệu lực tại ngày đăng); các Điều gold còn lại (`mask`) đã thấy ở train hoặc ở tập giữ ra khác nên khi chấm phải bỏ khỏi danh
sách xếp hạng (chấm kiểu lọc). `dev_b` loại câu chạm A_test để chọn checkpoint độc lập với test. Câu trùng gần (Jaccard 3-gram từ
0,8) với câu train bị loại. `eval_full`: mọi câu gold đầy đủ, gold là mọi Điều gold còn hiệu lực, dùng cho hệ không huấn luyện trên
Q&A (so B0 và C1); trường `in_train` đánh dấu câu thuộc train để hệ đã fine-tune không dùng. `stratum`: `single` nếu câu có một
Điều gold, `multi` nếu nhiều (tính trên toàn bộ gold, không chỉ phần chưa thấy).
"""

from __future__ import annotations

import argparse
import collections
import json
from pathlib import Path

from labor_law_rag.official.corpus.validity import in_force

from .gold_review import excluded
from .split import NEAR_DUP, shingles


def classify(gold: set[str], live: set[str], a_dev: set[str], a_test: set[str]) -> dict[str, dict]:
    """Phần của một câu trong dev_b và test_b: {tên tập: {"gold": chưa thấy và còn hiệu lực, "mask": phần còn lại}}."""
    result = {}
    if gold & a_test:
        unseen = gold & a_test & live
        if unseen:
            result["test_b"] = {"gold": unseen, "mask": gold - unseen}
    if gold & a_dev and not gold & a_test:
        unseen = gold & a_dev & live
        if unseen:
            result["dev_b"] = {"gold": unseen, "mask": gold - unseen}
    return result


def build(root: Path) -> dict:
    split = json.loads((root / "split_articles.json").read_text(encoding="utf-8"))
    a_dev, a_test = set(split["a_dev"]), set(split["a_test"])
    docs = {}
    for line in (root / "documents.jsonl").open(encoding="utf-8"):
        d = json.loads(line)
        docs[d["id"]] = {k: d[k] for k in ("valid_from", "valid_to", "end_known")}
    qa = {}
    for line in (root / "qa.jsonl").open(encoding="utf-8"):
        r = json.loads(line)
        if r.get("question"):
            qa[r["query_id"]] = r["question"]
    by_article = collections.defaultdict(list)
    for line in (root / "units.jsonl").open(encoding="utf-8"):
        u = json.loads(line)
        by_article[f"{u['doc_id']}:{u['provision_id'].split(':', 2)[2]}"].append(u["unit_id"])
    train_sh = []
    for name in ("train", "train_external", "train_syn"):
        for line in (root / "datasets" / "final" / f"{name}.jsonl").open(encoding="utf-8"):
            train_sh.append(shingles(json.loads(line)["query"]))
    inv = collections.defaultdict(list)
    for i, s in enumerate(train_sh):
        for g in s:
            inv[g].append(i)

    def near_train(text: str) -> bool:
        s = shingles(text)
        cand = collections.Counter(i for g in s for i in inv.get(g, ()))
        return any(
            c >= 3 and len(s & train_sh[i]) / len(s | train_sh[i]) >= NEAR_DUP
            for i, c in cand.items()
        )

    rows = {"dev_b": [], "test_b": [], "eval_full": []}
    stats = collections.Counter()
    review_excluded = excluded(root)
    for line in (root / "split.jsonl").open(encoding="utf-8"):
        q = json.loads(line)
        if not q["complete"] or q["query_id"] in review_excluded:
            continue
        gold = set(q["gold"])
        date = q["publication_date"]
        live = {
            g for g in gold if in_force(docs[g.split(":", 1)[0]], date)
        }  # Điều gold còn hiệu lực tại ngày đăng
        text = qa.get(q["query_id"])
        if not text:
            stats["no_question_text"] += 1
            continue
        base = {
            "query_id": q["query_id"],
            "query": text,
            "query_time": date,
            "origin": "OFFICIAL_QA",
            "n_gold_total": len(gold),
            "stratum": "single" if len(gold) == 1 else "multi",
        }

        def positives(arts):
            return [u for a in sorted(arts) for u in by_article.get(a, [])]

        if live:
            rows["eval_full"].append(
                base
                | {
                    "set": "eval_full",
                    "gold": sorted(live),
                    "mask": sorted(gold - live),
                    "positives": positives(live),
                    "in_train": q["split"] == "train",
                }
            )
            stats["eval_full"] += 1
        parts = classify(gold, live, a_dev, a_test)
        if parts and near_train(text):
            stats["dropped_near_duplicate_of_train"] += 1
            continue
        for name, part in parts.items():
            rows[name].append(
                base
                | {
                    "set": name,
                    "gold": sorted(part["gold"]),
                    "mask": sorted(part["mask"]),
                    "positives": positives(part["gold"]),
                }
            )
            stats[name] += 1
    for name, items in rows.items():
        (root / "datasets" / f"{name}.jsonl").write_text(
            "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in items), encoding="utf-8"
        )
    for name, items in rows.items():
        stats[f"{name}_multi"] = sum(r["stratum"] == "multi" for r in items)
        stats[f"{name}_gold_mean_x100"] = round(
            100 * sum(len(r["gold"]) for r in items) / max(len(items), 1)
        )
    return dict(stats)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    print(json.dumps(build(parser.parse_args().root)))


if __name__ == "__main__":
    main()
