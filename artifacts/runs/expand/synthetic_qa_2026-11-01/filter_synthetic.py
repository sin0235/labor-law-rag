"""Lọc output generator thành synthetic_queries.jsonl (chỉ dùng cho train).

Loại: BỎ_QUA, output bị cắt, độ dài ngoài [MIN_WORDS, MAX_WORDS], nhắc số Điều/Khoản/Điểm hoặc số hiệu văn bản,
chép seed (>= COPY_RATIO trigram của câu nằm trong seed), trùng câu khác, và trùng/gần trùng với câu eval/dev
(near_duplicate_pairs, Jaccard char-trigram >= 0,90). Positive là mọi unit cùng văn bản của seed.
"""

import argparse
import hashlib
import json
import re
from collections import Counter
from pathlib import Path

from labor_law_rag.evaluation.cohort import near_duplicate_pairs
from labor_law_rag.evaluation.cohort_sources import normalized

ROOT = Path(__file__).resolve().parents[4]
EVAL = ROOT / "data/processed/expand/evaluation"
OFFICIAL = (
    ROOT
    / "data/processed/expand/training/official_qa_train_inputs_2026-11-01_v2/official_pairs.jsonl"
)
PROTECTED_QUESTIONS = [
    (EVAL / "fair_filtered_source_2026-10-25_v32/queries.jsonl", "question"),
    (EVAL / "holdout_2026-10-28_v1/queries.jsonl", "question"),
]
SPLIT = EVAL / "official_qa_split_2026-11-01_v2/split_ledger.jsonl"
SOURCE_RECORDS = EVAL / "official_qa_source_2026-11-01_v1/records.jsonl"
MIN_WORDS, MAX_WORDS, COPY_RATIO = 8, 90, 0.6
REFERENCE = re.compile(
    r"\b(?:điều|khoản|điểm)\s+\d|\d+/\d{4}/|\bnghị định số\b|\bthông tư số\b", re.IGNORECASE
)


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def rows(path):
    return [json.loads(line) for line in open(path, encoding="utf-8") if line.strip()]


def word_trigrams(text):
    tokens = re.findall(r"\w+", text.casefold())
    return {tuple(tokens[i : i + 3]) for i in range(len(tokens) - 2)}


def clean(output):
    text = output.strip().strip('"“”').strip()
    text = re.sub(r"^(?:câu hỏi|question)\s*:\s*", "", text, flags=re.IGNORECASE).strip()
    return " ".join(text.split())


def protected_questions(include_dev=True):
    """Câu eval (panel chính, holdout, eval Q&A mới) và tùy chọn câu dev."""
    protected = [r[field] for path, field in PROTECTED_QUESTIONS for r in rows(path)]
    eval_ids = {x["query_id"] for x in rows(SPLIT) if x["split"] == "EVAL"}
    protected += [r["question"] for r in rows(SOURCE_RECORDS) if r["query_id"] in eval_ids]
    if include_dev:
        protected += [r["query"] for r in rows(OFFICIAL) if r["split"] == "dev"]
    return protected


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--seeds", type=Path, required=True)
    parser.add_argument("--generations", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args()
    seeds = {s["seed_id"]: s for s in rows(args.seeds)}
    gens = rows(args.generations)

    protected = protected_questions()

    reasons, kept, seen = Counter(), [], set()
    for g in gens:
        seed, text = seeds[g["seed_id"]], clean(g["output"])
        words = len(text.split())
        grams = word_trigrams(text)
        if "BỎ_QUA" in text.upper():
            reasons["SKIP_BY_MODEL"] += 1
        elif g["finish_reason"] != "stop":
            reasons["TRUNCATED"] += 1
        elif not MIN_WORDS <= words <= MAX_WORDS:
            reasons["LENGTH"] += 1
        elif REFERENCE.search(text):
            reasons["CITES_REFERENCE"] += 1
        elif grams and len(grams & word_trigrams(seed["text"])) / len(grams) >= COPY_RATIO:
            reasons["COPIES_SEED"] += 1
        elif normalized(text) in seen:
            reasons["DUPLICATE"] += 1
        else:
            seen.add(normalized(text))
            kept.append((g, seed, text))

    texts = [normalized(t) for _, _, t in kept] + [normalized(q) for q in protected]
    exact = set(texts[len(kept) :])
    near = {i for i, j in near_duplicate_pairs(texts) if i < len(kept) <= j}
    out = []
    for i, (g, seed, text) in enumerate(kept):
        if texts[i] in exact or i in near:
            reasons["NEAR_DUPLICATE_EVAL_OR_DEV"] += 1
            continue
        out.append(
            {
                "query_id": "synthetic:"
                + hashlib.sha256((seed["seed_id"] + text).encode()).hexdigest()[:24],
                "query": text,
                "family_id": "synthetic:" + seed["article_keys"][0],
                "origin": "SYNTHETIC",
                "positives": seed["unit_ids"],
                "seed_id": seed["seed_id"],
                "generator": {
                    "model": g["model"],
                    "revision": g["revision"],
                    "prompt_sha256": g["prompt_sha256"],
                },
            }
        )
    args.output_dir.mkdir(parents=True, exist_ok=False)
    payload = "".join(json.dumps(x, ensure_ascii=False, sort_keys=True) + "\n" for x in out)
    (args.output_dir / "synthetic_queries.jsonl").write_text(payload, encoding="utf-8")
    manifest = {
        "schema_version": 1,
        "namespace": "expand",
        "artifact_kind": "SYNTHETIC_QUERIES_FILTERED",
        "use": "TRAIN_ONLY",
        "label_strength": "WEAK_TRAIN_LABEL",
        "thresholds": {"min_words": MIN_WORDS, "max_words": MAX_WORDS, "copy_ratio": COPY_RATIO},
        "counts": {
            "generations": len(gens),
            "kept": len(out),
            "dropped": dict(reasons),
            "protected_questions": len(protected),
        },
        "inputs_sha256": {
            "seeds": sha(args.seeds),
            "generations": sha(args.generations),
            **{str(p.relative_to(ROOT)): sha(p) for p, _ in PROTECTED_QUESTIONS},
            str(OFFICIAL.relative_to(ROOT)): sha(OFFICIAL),
        },
        "code_sha256": sha(__file__),
        "files_sha256": {"synthetic_queries.jsonl": hashlib.sha256(payload.encode()).hexdigest()},
        "responsible_person": "Trần Phúc Toàn",
    }
    (args.output_dir / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n"
    )
    print(json.dumps(manifest["counts"], ensure_ascii=False))


if __name__ == "__main__":
    main()
