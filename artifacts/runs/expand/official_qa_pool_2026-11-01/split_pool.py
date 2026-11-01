"""Chia pool Q&A chính thức 01/11/2026 thành eval mở rộng / train (Trần Phúc Toàn duyệt 01/11/2026).

Family union theo Điều tạo một thành phần 400/486 câu nên không chia theo family được. Thay vào đó
chia theo Điều: train và eval không chung Điều nào; mọi Điều của panel 28/10 bị ép về phía eval để
train không chạm Điều của bảng chính. Panel 28/10 gồm bảng chính (nhãn fair_filtered_source v32, 218 câu,
chứa 193 câu đã chấm) và holdout 133 câu. v1 chỉ ép Điều của holdout nên bị thay bằng v2. Câu có Điều ở cả hai phía bị bỏ (DROPPED_BRIDGE).
Mục tiêu eval 30% của số câu giữ lại. Local search có seed cố định nên tái lập được.
"""

import hashlib
import json
import random
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
POOL = ROOT / "data/processed/expand/evaluation/official_qa_pool_2026-11-01_v1"
PANELS = [
    ROOT
    / "data/processed/expand/evaluation/fair_filtered_source_2026-10-25_v32/source_labels.jsonl",
    ROOT / "data/processed/expand/evaluation/holdout_2026-10-28_v1/source_labels.jsonl",
]
OUT = ROOT / "data/processed/expand/evaluation/official_qa_split_2026-11-01_v2"
TARGET, SEEDS, STEPS = 0.3, range(20), 3000


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def rows(path):
    return [json.loads(line) for line in open(path, encoding="utf-8") if line.strip()]


def norm_key(key):
    number, article = key.split("::article:", 1)
    return number.upper() + "::article:" + article


def assign(items, side):
    out = []
    for keys in items:
        sides = {side[a] for a in keys}
        out.append("EVAL" if sides == {1} else "TRAIN" if sides == {0} else "DROPPED_BRIDGE")
    return out


def cost(labels):
    ev, tr = labels.count("EVAL"), labels.count("TRAIN")
    return labels.count("DROPPED_BRIDGE") + 3 * abs(ev - TARGET * (ev + tr))


def search(items, arts, panel):
    free = [a for a in arts if a not in panel]
    best = None
    for seed in SEEDS:
        rnd = random.Random(seed)
        side = {a: 1 if a in panel else int(rnd.random() < TARGET) for a in arts}
        cur = cost(assign(items, side))
        for _ in range(STEPS):
            a = rnd.choice(free)
            side[a] ^= 1
            new = cost(assign(items, side))
            if new <= cur:
                cur = new
            else:
                side[a] ^= 1
        labels = assign(items, side)
        key = (labels.count("DROPPED_BRIDGE"), cur, seed)
        if best is None or key < best[0]:
            best = (key, dict(side), labels)
    return best


def main():
    pool = [r for r in rows(POOL / "pool_ledger.jsonl") if r["pool_status"] == "ELIGIBLE"]
    panel = {norm_key(k) for p in PANELS for r in rows(p) for k in r["source_article_keys"]}
    items = [set(r["source_article_keys"]) for r in pool]
    arts = sorted(set().union(*items))
    (_, chosen_cost, seed), _side, labels = search(items, arts, panel)
    eval_arts = {a for r, s in zip(items, labels) if s == "EVAL" for a in r}
    train_arts = {a for r, s in zip(items, labels) if s == "TRAIN" for a in r}
    assert not eval_arts & train_arts, "Điều chung giữa eval và train"
    assert not train_arts & panel, "Train chạm Điều của panel 28/10"
    ledger = [
        {
            "query_id": r["query_id"],
            "case_checksum": r["case_checksum"],
            "source_url": r["source_url"],
            "source_article_keys": r["source_article_keys"],
            "split_family_id": r["split_family_id"],
            "split": s,
        }
        for r, s in zip(pool, labels)
    ]
    OUT.mkdir(parents=True, exist_ok=False)
    payload = "".join(json.dumps(x, ensure_ascii=False, sort_keys=True) + "\n" for x in ledger)
    (OUT / "split_ledger.jsonl").write_text(payload, encoding="utf-8")
    manifest = {
        "schema_version": 1,
        "namespace": "expand",
        "artifact_kind": "OFFICIAL_QA_EVAL_TRAIN_SPLIT",
        "split_rule": "ARTICLE_DISJOINT_PANEL_2026-10-28_ARTICLES_FORCED_EVAL",
        "eval_target_ratio": TARGET,
        "supersedes": "official_qa_split_2026-11-01_v1 (chỉ ép Điều của holdout, 78 câu train chạm Điều bảng chính)",
        "search": {
            "seeds": list(SEEDS),
            "steps": STEPS,
            "chosen_seed": seed,
            "chosen_cost": chosen_cost,
        },
        "decided_by": "Trần Phúc Toàn",
        "decided_at": "2026-11-01",
        "selection_uses_system_output": False,
        "counts": {s: labels.count(s) for s in ("EVAL", "TRAIN", "DROPPED_BRIDGE")}
        | {
            "eval_articles": len(eval_arts),
            "train_articles": len(train_arts),
            "panel_articles": len(panel),
        },
        "inputs_sha256": {
            str(p.relative_to(ROOT)): sha(p)
            for p in (POOL / "manifest.json", POOL / "pool_ledger.jsonl", *PANELS)
        },
        "code_sha256": sha(__file__),
        "files_sha256": {"split_ledger.jsonl": hashlib.sha256(payload.encode()).hexdigest()},
        "responsible_person": "Trần Phúc Toàn",
    }
    (OUT / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(json.dumps(manifest["counts"] | {"seed": seed}, ensure_ascii=False))


if __name__ == "__main__":
    main()
