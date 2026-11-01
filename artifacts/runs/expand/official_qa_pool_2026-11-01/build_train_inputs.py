"""Chuẩn bị đầu vào train từ split Q&A chính thức v2 (Trần Phúc Toàn giao chọn hướng tốt nhất ngày 01/11/2026).

Luật positive (distant supervision, WEAK_TRAIN_LABEL), thay luật strict của proposal 2.4.3 vì luật đó chỉ giữ 1/252 câu:
- Ứng viên là mọi unit PROVISION_VERSION của Điều được đáp án viện dẫn, mọi version. Không lọc hiệu lực:
  dense học ánh xạ câu hỏi -> văn bản; hiệu lực do temporal gate xử lý lúc suy luận.
- Nếu đoạn trích nguyên văn (`source_quotes`, >= 20 ký tự sau chuẩn hóa NFC + casefold + whitespace) nằm trong
  unit, hoặc unit (>= 40 ký tự) nằm trong đoạn trích, các unit đó là positive (QUOTE_ANCHOR).
- Nếu không, mỗi Điều chọn unit có tỷ lệ trigram âm tiết được đáp án phủ cao nhất, đạt ngưỡng (ANSWER_OVERLAP).
- Unit cùng văn bản chuẩn hóa với positive (version khác cùng nội dung) cũng là positive.

Dev: tách từ câu có positive theo Điều tách rời với train (mục tiêu 20%). Điều của eval và dev được bảo vệ:
không dùng để sinh câu tổng hợp. query_time để null (câu hỏi nêu nhiều mốc sự kiện, không chọn t).
Không đọc output hệ thống.
"""

import argparse
import hashlib
import json
import random
import re
import unicodedata
from collections import Counter
from pathlib import Path

from labor_law_rag.evaluation.source_binding import _lookup

ROOT = Path(__file__).resolve().parents[4]
EVAL = ROOT / "data/processed/expand/evaluation"
SRC = EVAL / "official_qa_source_2026-11-01_v1"
SPLIT = EVAL / "official_qa_split_2026-11-01_v2/split_ledger.jsonl"
PANELS = [
    EVAL / "fair_filtered_source_2026-10-25_v32/source_labels.jsonl",
    EVAL / "holdout_2026-10-28_v1/source_labels.jsonl",
]
UNITS_SHA = "03e73f258fbc2f534cf4f402f0d0c092935ad87cddc5f763ae4550a34571bbed"
META_SHA = "8d561bb1a29bbb1b2a5e92f97b84123501c35ea4b4ef42f42e97ee2be9762b1b"
OUT = ROOT / "data/processed/expand/training/official_qa_train_inputs_2026-11-01_v2"
MIN_QUOTE, MIN_UNIT_IN_QUOTE = 20, 40
MIN_COVERAGE, MIN_SHARED = 0.3, 5
DEV_TARGET, SEEDS, STEPS = 0.2, range(20), 3000


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def rows(path):
    return [json.loads(line) for line in open(path, encoding="utf-8") if line.strip()]


def norm(text):
    return re.sub(r"\s+", " ", unicodedata.normalize("NFC", text).casefold()).strip()


def trigrams(text):
    tokens = re.findall(r"\w+", norm(text))
    return {tuple(tokens[i : i + 3]) for i in range(len(tokens) - 2)}


def norm_key(key):
    number, article = key.split("::article:", 1)
    return number.upper() + "::article:" + article


def dump(path, items):
    payload = "".join(json.dumps(x, ensure_ascii=False, sort_keys=True) + "\n" for x in items)
    path.write_text(payload, encoding="utf-8")
    return hashlib.sha256(payload.encode()).hexdigest()


def positives_for(label, answer, keys, lookup, texts):
    quotes = [norm(q["text"]) for q in label["source_quotes"] if len(norm(q["text"])) >= MIN_QUOTE]
    cand = [e["unit_id"] for k in keys for e in lookup[k]]
    hits = {
        u
        for u in cand
        for q in quotes
        if q in texts[u] or (len(texts[u]) >= MIN_UNIT_IN_QUOTE and texts[u] in q)
    }
    method = "QUOTE_ANCHOR"
    if not hits:
        method, answer_grams = "ANSWER_OVERLAP", trigrams(answer)
        for key in keys:
            best, best_score = None, 0.0
            for e in lookup[key]:
                grams = trigrams(texts[e["unit_id"]])
                shared = len(grams & answer_grams)
                score = shared / len(grams) if grams else 0.0
                if (
                    shared >= MIN_SHARED
                    and score >= MIN_COVERAGE
                    and (score, e["unit_id"]) > (best_score, best or "")
                ):
                    best, best_score = e["unit_id"], score
            if best:
                hits.add(best)
    if not hits:
        return [], None
    same_text = {texts[u] for u in hits}
    return sorted(u for u in cand if texts[u] in same_text), method


def split_dev(items):
    """Local search có seed cố định: Điều dev và Điều train tách rời; câu bắc cầu bị bỏ."""
    arts = sorted(set().union(*items))

    def assign(side):
        out = []
        for keys in items:
            sides = {side[a] for a in keys}
            out.append("dev" if sides == {1} else "train" if sides == {0} else "DROPPED_BRIDGE")
        return out

    def cost(labels):
        dv, tr = labels.count("dev"), labels.count("train")
        return labels.count("DROPPED_BRIDGE") + 3 * abs(dv - DEV_TARGET * (dv + tr))

    best = None
    for seed in SEEDS:
        rnd = random.Random(seed)
        side = {a: int(rnd.random() < DEV_TARGET) for a in arts}
        cur = cost(assign(side))
        for _ in range(STEPS):
            a = rnd.choice(arts)
            side[a] ^= 1
            new = cost(assign(side))
            if new <= cur:
                cur = new
            else:
                side[a] ^= 1
        labels = assign(side)
        key = (labels.count("DROPPED_BRIDGE"), cur, seed)
        if best is None or key < best[0]:
            best = (key, labels)
    return best[0][2], best[1]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--units", type=Path, required=True)
    parser.add_argument("--metadata", type=Path, required=True)
    args = parser.parse_args()
    if sha(args.units) != UNITS_SHA or sha(args.metadata) != META_SHA:
        raise ValueError("Units/metadata không khớp snapshot C1 v49")
    units = {r["unit_id"]: r for r in rows(args.units)}
    texts = {u: norm(r["text_raw"]) for u, r in units.items()}
    lookup = {norm_key(k): v for k, v in _lookup(rows(args.metadata)).items()}
    labels = {r["query_id"]: r for r in rows(SRC / "labels.jsonl")}
    records = {r["query_id"]: r for r in rows(SRC / "records.jsonl")}
    split = rows(SPLIT)

    protected = {norm_key(k) for p in PANELS for r in rows(p) for k in r["source_article_keys"]}
    protected |= {k for x in split if x["split"] == "EVAL" for k in x["source_article_keys"]}
    train = [x for x in split if x["split"] == "TRAIN"]
    assert not {k for x in train for k in x["source_article_keys"]} & protected, (
        "Train chạm Điều được bảo vệ"
    )

    candidates = []
    for x in train:
        label, record = labels[x["query_id"]], records[x["query_id"]]
        assert label["case_checksum"] == x["case_checksum"] == record["case_checksum"], x[
            "query_id"
        ]
        pos, method = positives_for(
            label, record["reference_answer"], x["source_article_keys"], lookup, texts
        )
        candidates.append(
            {
                "query_id": x["query_id"],
                "case_checksum": x["case_checksum"],
                "query": record["question"],
                "query_time": None,
                "question_time_mentions": label["question_time_mentions"],
                "family_id": x["split_family_id"],
                "origin": "OFFICIAL_QA",
                "source_url": x["source_url"],
                "source_article_keys": x["source_article_keys"],
                "positives": pos,
                "positive_method": method,
                "label_strength": "WEAK_TRAIN_LABEL",
                "split": None if pos else "DROPPED_NO_POSITIVE",
            }
        )
    ready = [c for c in candidates if c["positives"]]
    seed, dev_labels = split_dev([set(c["source_article_keys"]) for c in ready])
    for c, s in zip(ready, dev_labels):
        c["split"] = s
    dev_arts = {k for c in ready if c["split"] == "dev" for k in c["source_article_keys"]}
    train_arts = {k for c in ready if c["split"] == "train" for k in c["source_article_keys"]}
    assert not dev_arts & train_arts, "Điều chung giữa dev và train"

    blocked = protected | dev_arts
    unit_article = {e["unit_id"]: k for k, v in lookup.items() for e in v}
    seeds = [
        {
            "unit_id": uid,
            "article_key": unit_article[uid],
            "source_entity_id": r["source_entity_id"],
        }
        for uid, r in sorted(units.items())
        if r["unit_type"] == "PROVISION_VERSION"
        and uid in unit_article
        and unit_article[uid] not in blocked
    ]

    OUT.mkdir(parents=True, exist_ok=False)
    files = {
        "official_pairs.jsonl": dump(OUT / "official_pairs.jsonl", candidates),
        "synthetic_seed_units.jsonl": dump(OUT / "synthetic_seed_units.jsonl", seeds),
    }
    payload = (
        json.dumps(
            {"eval": sorted(protected), "dev": sorted(dev_arts)}, ensure_ascii=False, indent=0
        )
        + "\n"
    )
    (OUT / "protected_articles.json").write_text(payload, encoding="utf-8")
    files["protected_articles.json"] = hashlib.sha256(payload.encode()).hexdigest()
    manifest = {
        "schema_version": 1,
        "namespace": "expand",
        "artifact_kind": "TRAIN_INPUT_PREPARATION",
        "positive_rule": "QUOTE_ANCHOR_THEN_ANSWER_TRIGRAM_COVERAGE_ALL_VERSIONS",
        "thresholds": {
            "min_quote": MIN_QUOTE,
            "min_unit_in_quote": MIN_UNIT_IN_QUOTE,
            "min_coverage": MIN_COVERAGE,
            "min_shared": MIN_SHARED,
        },
        "dev_split": {
            "rule": "ARTICLE_DISJOINT",
            "target": DEV_TARGET,
            "seeds": list(SEEDS),
            "steps": STEPS,
            "chosen_seed": seed,
        },
        "decided_by": "Trần Phúc Toàn",
        "decided_at": "2026-11-01",
        "label_strength": "WEAK_TRAIN_LABEL",
        "selection_uses_system_output": False,
        "counts": {
            "train_side_queries": len(train),
            "by_split": dict(Counter(c["split"] for c in candidates)),
            "by_method": dict(Counter(c["positive_method"] for c in ready)),
            "positives": sum(len(c["positives"]) for c in ready),
            "protected_eval_articles": len(protected),
            "dev_articles": len(dev_arts),
            "synthetic_seed_units": len(seeds),
            "synthetic_seed_articles": len({s["article_key"] for s in seeds}),
        },
        "inputs_sha256": {
            **{
                str(p.relative_to(ROOT)): sha(p)
                for p in (SPLIT, SRC / "labels.jsonl", SRC / "records.jsonl", *PANELS)
            },
            "c1_v49_units": UNITS_SHA,
            "c1_v49_metadata": META_SHA,
        },
        "code_sha256": sha(__file__),
        "files_sha256": files,
        "responsible_person": "Trần Phúc Toàn",
    }
    (OUT / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(json.dumps(manifest["counts"], ensure_ascii=False))


if __name__ == "__main__":
    main()
