"""Dựng mẫu rà tay cho gold mở rộng (25/11/2026). Mù: không lộ nhãn gold lẫn phán quyết của mô hình khi hiển thị.

Chọn `--questions` câu của test_b có ít nhất một Điều không gold được mô hình chấm "can_cu". Với mỗi câu lấy tối đa: `--can-cu` Điều không gold "can_cu",
1 Điều gold, 1 Điều không gold "lien_quan", 1 Điều không gold "khong" (nếu có). Mục đích: đo (1) tỉ lệ "can_cu" của mô hình mà người đồng ý (độ chính xác của
phần gold mở rộng), (2) mô hình có bỏ sót căn cứ ở nhóm "lien_quan" và "khong" không, (3) mô hình chấm gold ra sao. Mẫu KHÔNG đại diện cho toàn bộ ứng viên: nó
chọn câu có căn cứ mở rộng, nên chỉ dùng để ước lượng sai số của bộ chấm theo từng nhóm phán quyết, không dùng để ước lượng tần suất gold thiếu.
Ghi `sample.json` (có nhãn mô hình, dùng để chấm) và `items_blind.json` (không nhãn, đưa lên trang rà).
"""

from __future__ import annotations

import argparse
import json
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import gold_ext_llm as ge


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root", type=Path, required=True)
    p.add_argument("--ext-dir", type=Path, required=True)
    p.add_argument("--model", default="ag/gemini-4-hydrogen-high")
    p.add_argument("--questions", type=int, default=45)
    p.add_argument("--can-cu", type=int, default=2)
    p.add_argument("--seed", type=int, default=7)
    p.add_argument("--out", type=Path, required=True)
    args = p.parse_args()
    rng = random.Random(args.seed)
    verdict = ge.verdicts_of(args.ext_dir / f"results_{args.model.replace('/', '_')}.jsonl")
    cands = {
        r["query_id"]: r
        for r in map(
            json.loads, (args.ext_dir / "candidates.jsonl").read_text("utf-8").splitlines()
        )
    }
    qa = {
        r["query_id"]: r
        for r in map(
            json.loads,
            (args.root / "qa.jsonl").read_text("utf-8").splitlines()
            if (args.root / "qa.jsonl").exists()
            else [],
        )
    }
    docs = {
        d["id"]: d
        for d in map(json.loads, (args.root / "documents.jsonl").read_text("utf-8").splitlines())
    }
    eligible = []
    for q, r in cands.items():
        gold = set(r["gold"])
        by = {"can_cu": [], "lien_quan": [], "khong": [], "gold": []}
        for a in r["candidates"]:
            v = verdict.get((q, a))
            if a in gold:
                by["gold"].append(a)
            elif v in by:
                by[v].append(a)
        if by["can_cu"] and q in qa and (qa[q].get("answer") or "").strip():
            eligible.append((q, by))
    chosen = rng.sample(eligible, min(args.questions, len(eligible)))
    need = set()
    picks = []
    for q, by in chosen:
        items = []
        for g, k in (("can_cu", args.can_cu), ("gold", 1), ("lien_quan", 1), ("khong", 1)):
            for a in rng.sample(by[g], min(k, len(by[g]))):
                items.append((a, g))
        rng.shuffle(items)
        picks.append((q, items))
        need |= {tuple(a.split(":", 1)) for a, _ in items}
    text = {}
    with (args.root / "provisions.jsonl").open(encoding="utf-8") as handle:
        for line in handle:
            pr = json.loads(line)
            key = (pr["doc_id"], pr["label"])
            if key in need and (key not in text or pr["kind"] == "article"):
                text[key] = " ".join(pr["text"].split())
    sample, blind = [], []
    for qi, (q, items) in enumerate(picks, 1):
        row = qa[q]
        blind_items = []
        for ii, (a, g) in enumerate(items, 1):
            doc_id, label = a.split(":", 1)
            d = docs.get(doc_id, {})
            iid = f"c{qi:02d}-{ii}"
            sample.append(
                {
                    "id": iid,
                    "query_id": q,
                    "article": a,
                    "group": g,
                    "model_verdict": verdict[(q, a)] if g != "gold" else verdict.get((q, a)),
                    "is_gold": g == "gold",
                }
            )
            blind_items.append(
                {
                    "id": iid,
                    "doc": f"{d.get('number', '?')}",
                    "title": (d.get("title") or "")[:200],
                    "label": label,
                    "valid": f"{d.get('valid_from') or '?'} đến {d.get('valid_to') or 'nay'}",
                    "text": text.get((doc_id, label), "")[:3500],
                }
            )
        blind.append(
            {
                "no": qi,
                "question": " ".join((row.get("question") or "").split()),
                "date": cands[q]["query_time"],
                "answer": " ".join((row.get("answer") or "").split())[:5000],
                "items": blind_items,
            }
        )
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "sample.json").write_text(json.dumps(sample, ensure_ascii=False, indent=1), "utf-8")
    (args.out / "items_blind.json").write_text(json.dumps(blind, ensure_ascii=False), "utf-8")
    from collections import Counter

    print(
        json.dumps(
            {
                "questions": len(blind),
                "items": len(sample),
                "groups": dict(Counter(s["group"] for s in sample)),
                "eligible_questions": len(eligible),
            },
            ensure_ascii=False,
        )
    )


if __name__ == "__main__":
    main()
