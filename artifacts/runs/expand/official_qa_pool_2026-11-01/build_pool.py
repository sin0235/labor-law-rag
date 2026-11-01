"""Lọc pool Q&A chính thức thu ngày 01/11/2026 theo định nghĩa "chưa lộ" của phương án 2 (28/10/2026).

Pool đã dùng = source_reference_combined v2 cộng toàn bộ câu SELECTED của holdout_source 28/10
(nguồn của panel 28/10). Loại câu trùng/gần trùng, chung URL, hoặc Điều nguồn ngoài corpus snapshot v49.
Cho phép chung Điều. Không đọc output hệ thống.
"""

import hashlib
import json
from collections import Counter
from pathlib import Path

from labor_law_rag.evaluation.cohort import near_duplicate_pairs
from labor_law_rag.evaluation.cohort_sources import normalized
from labor_law_rag.evaluation.source_runtime import _lookup

ROOT = Path(__file__).resolve().parents[4]
NEW = ROOT / "data/processed/expand/evaluation/official_qa_source_2026-11-01_v1"
USED = [
    ROOT / "data/processed/expand/evaluation/source_reference_combined_2026-10-17_v2",
    ROOT / "data/processed/expand/evaluation/holdout_source_2026-10-28_v1",
]
META = (
    ROOT
    / "artifacts/runs/expand/fair_eval_2026-10-24_v31/original_278/snapshot_time_v49/full_version_inputs/metadata.jsonl"
)
OUT = ROOT / "data/processed/expand/evaluation/official_qa_pool_2026-11-01_v1"


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def rows(path):
    return [json.loads(line) for line in open(path, encoding="utf-8") if line.strip()]


def norm_key(key):
    # Chỉ viết hoa số hiệu; giữ nguyên "article".
    number, article = key.split("::article:", 1)
    return number.upper() + "::article:" + article


def main():
    new, labels = (
        rows(NEW / "records.jsonl"),
        {r["query_id"]: r for r in rows(NEW / "labels.jsonl")},
    )
    used = [r for d in USED for r in rows(d / "records.jsonl") if r["disposition"] == "SELECTED"]
    corpus = {norm_key(k) for k in _lookup(rows(META))}
    used_urls = {
        r["source"]["source_url"] for r in used if r["query_id"].startswith("official-qa:")
    }
    selected = [r for r in new if r["disposition"] == "SELECTED"]
    texts = [normalized(r["question"]) for r in selected] + [
        normalized(r["question"]) for r in used
    ]
    exact = set(texts[len(selected) :])
    near = {i for i, j in near_duplicate_pairs(texts) if i < len(selected) <= j}
    ledger = []
    for i, r in enumerate(selected):
        keys = [norm_key(k) for k in labels[r["query_id"]]["source_article_keys"]]
        reasons = []
        if not keys:
            reasons.append("NO_SOURCE_ARTICLE_KEY")
        elif not set(keys) <= corpus:
            reasons.append("SOURCE_ARTICLE_OUTSIDE_SNAPSHOT_CORPUS")
        if texts[i] in exact:
            reasons.append("EXACT_QUESTION_IN_USED_POOL")
        elif i in near:
            reasons.append("NEAR_DUPLICATE_QUESTION_IN_USED_POOL")
        if r["source"]["source_url"] in used_urls:
            reasons.append("OFFICIAL_URL_IN_USED_POOL")
        ledger.append(
            {
                "query_id": r["query_id"],
                "case_checksum": r["case_checksum"],
                "question": r["question"],
                "source_url": r["source"]["source_url"],
                "source_article_keys": keys,
                "split_family_id": r["split_family_id"],
                "pool_status": "ELIGIBLE" if not reasons else "EXCLUDED",
                "reason_codes": reasons,
            }
        )
    eligible = [x for x in ledger if x["pool_status"] == "ELIGIBLE"]
    OUT.mkdir(parents=True, exist_ok=False)
    payload = "".join(json.dumps(x, ensure_ascii=False, sort_keys=True) + "\n" for x in ledger)
    (OUT / "pool_ledger.jsonl").write_text(payload, encoding="utf-8")
    manifest = {
        "schema_version": 1,
        "namespace": "expand",
        "artifact_kind": "OFFICIAL_QA_CANDIDATE_POOL",
        "exposure_definition": "OPTION_2_QUESTION_URL_DISJOINT_ARTICLE_OVERLAP_ALLOWED",
        "split_decided": False,
        "selection_uses_system_output": False,
        "counts": {
            "selected_by_source_scope": len(selected),
            "eligible": len(eligible),
            "eligible_families": len({x["split_family_id"] for x in eligible}),
            "reasons": dict(Counter(c for x in ledger for c in x["reason_codes"])),
        },
        "inputs_sha256": {
            str(p.relative_to(ROOT)): sha(p)
            for p in (NEW / "manifest.json", *(d / "manifest.json" for d in USED), META)
        },
        "code_sha256": sha(__file__),
        "files_sha256": {"pool_ledger.jsonl": hashlib.sha256(payload.encode()).hexdigest()},
        "responsible_person": "Trần Phúc Toàn",
    }
    (OUT / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(json.dumps(manifest["counts"], ensure_ascii=False))


if __name__ == "__main__":
    main()
