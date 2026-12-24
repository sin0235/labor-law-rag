"""Chia câu hỏi theo tập Điều: A_train, A_dev, A_test (câu chỉ vào dev/test khi mọi gold nằm trong tập đó).

Quy tắc (Toàn duyệt 18/11/2026): câu lẫn giữa hai tập bị bỏ khỏi dev và test, và khỏi train nếu chạm A_dev hoặc A_test;
dev và test chỉ dùng câu gold đầy đủ và mọi Điều gold hiệu lực tại ngày đăng; Điều chọn vào A_dev, A_test phân tầng theo
độ phổ biến; câu trùng gần (Jaccard 3-gram từ >= 0,8) gộp thành nhóm và nhóm chỉ vào một tập. Test phụ trong phân phối là
phần câu gold đầy đủ giữ ra ngẫu nhiên từ phần train.
"""

from __future__ import annotations

import argparse
import collections
import hashlib
import json
import random
import re
import unicodedata
from pathlib import Path

from labor_law_rag.official.corpus.validity import in_force

SEED = 20261118
FRACTION = 0.12  # tỉ lệ Điều cho A_dev trong từng tầng độ phổ biến
TEST_FRACTION = (
    0.25  # tỉ lệ Điều cho A_test (18/11: nâng dần từ 0,10 vì dev 101 và test 144 câu quá nhỏ)
)
INDIST_FRACTION = 0.10
NEAR_DUP = 0.8


def bin_of(freq: int) -> str:
    return "1" if freq == 1 else "2-4" if freq <= 4 else "5+"


def shingles(text: str) -> set[str]:
    words = re.findall(r"\w+", unicodedata.normalize("NFKC", text).casefold())
    return {" ".join(words[i : i + 3]) for i in range(max(1, len(words) - 2))}


def groups(questions: dict[str, str]) -> dict[str, str]:
    """query_id -> id nhóm trùng gần (đại diện nhỏ nhất)."""
    sh = {q: shingles(t) for q, t in questions.items()}
    inv = collections.defaultdict(list)
    for q, s in sh.items():
        for g in s:
            inv[g].append(q)
    parent = {q: q for q in questions}

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for q, s in sh.items():
        cand = collections.Counter(o for g in s for o in inv[g] if o != q)
        for o, c in cand.items():
            if c >= 3 and len(s & sh[o]) / len(s | sh[o]) >= NEAR_DUP:
                parent[find(q)] = find(o)
    return {q: find(q) for q in questions}


def build(root: Path, fraction: float = FRACTION, test_fraction: float = TEST_FRACTION) -> dict:
    rng = random.Random(SEED)
    qa = {}
    for line in (root / "qa.jsonl").open(encoding="utf-8"):
        r = json.loads(line)
        if r["parse_status"] == "OK":
            qa[r["query_id"]] = r
    docs = {}
    for line in (root / "documents.jsonl").open(encoding="utf-8"):
        d = json.loads(line)
        docs[d["id"]] = d
    gold = {}
    for line in (root / "gold_candidates.jsonl").open(encoding="utf-8"):
        r = json.loads(line)
        main = [c for c in r["citations"] if not c["quoted"]]
        if main:
            gold[r["query_id"]] = {
                "cites": main,
                "complete": r["complete"],
                "date": r["publication_date"],
            }

    def art(c: dict) -> str:
        return f"{c['doc_id']}:{c['label']}"

    group = groups({q: qa[q]["question"] for q in gold})
    # Điều gold của cả nhóm trùng gần đi cùng nhau
    freq = collections.Counter(a for q, g in gold.items() for a in {art(c) for c in g["cites"]})
    by_bin = collections.defaultdict(list)
    for a, f in sorted(freq.items()):
        by_bin[bin_of(f)].append(a)
    a_test, a_dev = set(), set()
    for _, arts in sorted(by_bin.items()):
        rng.shuffle(arts)
        k_test = max(1, round(test_fraction * len(arts)))
        k_dev = max(1, round(fraction * len(arts)))
        a_test |= set(arts[:k_test])
        a_dev |= set(arts[k_test : k_test + k_dev])
    side = {}
    for q, g in gold.items():
        arts = {art(c) for c in g["cites"]}
        valid = all(
            in_force(
                {k: docs[c["doc_id"]][k] for k in ("valid_from", "valid_to", "end_known")},
                g["date"],
            )
            for c in g["cites"]
        )
        if arts <= a_test:
            side[q] = "test" if g["complete"] and valid else "drop"
        elif arts <= a_dev:
            side[q] = "dev" if g["complete"] and valid else "drop"
        elif arts & (a_test | a_dev):
            side[q] = "drop"
        else:
            side[q] = "train"
    # nhóm trùng gần chỉ vào một tập: nếu nhóm có nhiều tập khác nhau thì bỏ phần dev/test của nhóm
    members = collections.defaultdict(list)
    for q in gold:
        members[group[q]].append(q)
    for qs in members.values():
        kinds = {side[q] for q in qs}
        if len(kinds) > 1:
            for q in qs:
                if side[q] in ("dev", "test") or (side[q] == "train" and {"dev", "test"} & kinds):
                    side[q] = "drop"
    # test phụ trong phân phối: câu gold đầy đủ ngẫu nhiên từ phần train, theo nhóm
    train_groups = sorted(
        {group[q] for q, s in side.items() if s == "train" and gold[q]["complete"]}
    )
    rng.shuffle(train_groups)
    held = set(train_groups[: round(INDIST_FRACTION * len(train_groups))])
    for q, s in side.items():
        if s == "train" and group[q] in held:
            side[q] = "test_indist"
    rows = []
    for q, s in sorted(side.items()):
        rows.append(
            {
                "query_id": q,
                "split": s,
                "complete": gold[q]["complete"],
                "publication_date": gold[q]["date"],
                "gold": sorted({art(c) for c in gold[q]["cites"]}),
                "gold_keys": sorted({c["article_key"] for c in gold[q]["cites"]}),
                "group": group[q],
            }
        )
    out = root / "split.jsonl"
    out.write_text(
        "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8"
    )
    (root / "split_articles.json").write_text(
        json.dumps(
            {"seed": SEED, "a_test": sorted(a_test), "a_dev": sorted(a_dev)}, ensure_ascii=False
        ),
        encoding="utf-8",
    )
    sha = hashlib.sha256(out.read_bytes()).hexdigest()
    summary = {
        "seed": SEED,
        "questions_with_gold": len(gold),
        "split_counts": dict(collections.Counter(side.values())),
        "articles": len(freq),
        "a_test": len(a_test),
        "a_dev": len(a_dev),
        "split_sha256": sha,
    }
    (root / "split.summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    return summary


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument(
        "--fraction",
        type=float,
        default=FRACTION,
        help="tỉ lệ Điều cho A_dev (và A_test nếu không đặt riêng)",
    )
    parser.add_argument(
        "--test-fraction", type=float, default=TEST_FRACTION, help="tỉ lệ Điều cho A_test"
    )
    args = parser.parse_args()
    print(json.dumps(build(args.root, args.fraction, args.test_fraction)))


if __name__ == "__main__":
    main()
