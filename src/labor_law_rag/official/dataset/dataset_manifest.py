"""Kiểm và lập `datasets/final/MANIFEST.json` cho bộ dữ liệu v2: số câu, sha256, và các kiểm rò rỉ bắt buộc.

Kiểm: Điều gold của train, train_external, train_syn không chạm A_dev hoặc A_test; dev, test chỉ có gold trong A_dev, A_test; mọi positive và
negative có trong `units.jsonl`; negative không trùng Điều gold của chính câu; không trùng `query_id` trong bộ train; không câu train
trùng gần (Jaccard 3-gram từ >= 0,8) với câu dev, test hoặc test_indist. Dừng với mã lỗi nếu có vi phạm.
"""

from __future__ import annotations

import argparse
import collections
import hashlib
import json
import sys
from pathlib import Path

from .split import NEAR_DUP, shingles

TRAIN = ("train", "train_external", "train_syn")
EVAL = ("dev", "test", "test_indist")
EVAL_B = ("dev_b", "test_b", "eval_full")  # phương án B và toàn pool (`eval_b.py`)


def _rows(path: Path) -> list[dict]:
    return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x.strip()]


def build(root: Path) -> dict:
    final = root / "datasets" / "final"
    split = json.loads((root / "split_articles.json").read_text(encoding="utf-8"))
    a_dev, a_test = set(split["a_dev"]), set(split["a_test"])
    unit_article = {}
    with (root / "units.jsonl").open(encoding="utf-8") as handle:
        for line in handle:
            u = json.loads(line)
            unit_article[u["unit_id"]] = f"{u['doc_id']}:{u['provision_id'].split(':', 2)[2]}"
    train = {n: _rows(final / f"{n}.jsonl") for n in TRAIN}
    evals = {n: _rows(root / "datasets" / f"{n}.jsonl") for n in EVAL}
    problems = collections.Counter()
    for name, rows in train.items():
        for r in rows:
            gold = set(r["gold"])
            if gold & (a_dev | a_test):
                problems[f"{name}: gold chạm A_dev hoặc A_test"] += 1
            if any(p not in unit_article for p in r["positives"]):
                problems[f"{name}: positive không có trong units"] += 1
            for n in r.get("negatives", []):
                art = unit_article.get(n["unit_id"])
                if art is None:
                    problems[f"{name}: negative không có trong units"] += 1
                elif art in gold:
                    problems[f"{name}: negative trùng Điều gold"] += 1
    ids = collections.Counter(r["query_id"] for rows in train.values() for r in rows)
    problems["query_id trùng trong bộ train"] += sum(1 for v in ids.values() if v > 1)
    for name, allowed in (("dev", a_dev), ("test", a_test)):
        for r in evals[name]:
            if not set(r["gold"]) <= allowed:
                problems[f"{name}: gold ngoài tập Điều của nó"] += 1
    eval_b = {n: _rows(root / "datasets" / f"{n}.jsonl") for n in EVAL_B}
    for name, allowed in (("dev_b", a_dev), ("test_b", a_test)):
        for r in eval_b[name]:
            if not set(r["gold"]) <= allowed:
                problems[f"{name}: gold ngoài tập Điều của nó"] += 1
            if set(r["gold"]) & set(r["mask"]):
                problems[f"{name}: gold trùng mask"] += 1
            if name == "dev_b" and (set(r["gold"]) | set(r["mask"])) & a_test:
                problems["dev_b: câu chạm A_test"] += 1
    eval_sh = [shingles(r["query"]) for rows in evals.values() for r in rows]
    inv = collections.defaultdict(list)
    for i, s in enumerate(eval_sh):
        for g in s:
            inv[g].append(i)
    for name, rows in train.items():
        for r in rows:
            s = shingles(r["query"])
            cand = collections.Counter(i for g in s for i in inv.get(g, ()))
            if any(
                c >= 3 and len(s & eval_sh[i]) / len(s | eval_sh[i]) >= NEAR_DUP
                for i, c in cand.items()
            ):
                problems[f"{name}: câu trùng gần câu dev, test hoặc test_indist"] += 1
    files = {}
    for name in TRAIN:
        path = final / f"{name}.jsonl"
        files[f"final/{name}.jsonl"] = {
            "rows": len(train[name]),
            "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
        }
    for name in EVAL:
        path = root / "datasets" / f"{name}.jsonl"
        files[f"{name}.jsonl"] = {
            "rows": len(evals[name]),
            "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
        }
    for name in EVAL_B:
        path = root / "datasets" / f"{name}.jsonl"
        files[f"{name}.jsonl"] = {
            "rows": len(eval_b[name]),
            "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
        }
    manifest = {
        "corpus_root": str(root),
        "split_sha256": hashlib.sha256((root / "split.jsonl").read_bytes()).hexdigest(),
        "scope_sha256": hashlib.sha256((root / "scope_s3.json").read_bytes()).hexdigest(),
        "units_sha256": hashlib.sha256((root / "units.jsonl").read_bytes()).hexdigest(),
        "files": files,
        "train_total": sum(len(v) for v in train.values()),
        "negative_cleaning": json.loads(
            (final / "clean_negatives.summary.json").read_text(encoding="utf-8")
        ),
        "violations": {k: v for k, v in problems.items() if v},
        "responsible_person": "Trần Phúc Toàn",
    }
    (final / "MANIFEST.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    manifest = build(parser.parse_args().root)
    print(json.dumps({k: manifest[k] for k in ("train_total", "violations")}, ensure_ascii=False))
    sys.exit(1 if manifest["violations"] else 0)


if __name__ == "__main__":
    main()
