"""Đầu vào train v3: dùng nhãn gắn lại (`label_rebinding_2026-11-11_v1`) để thêm câu hỏi thật và positive.

Trần Phúc Toàn cho phép đổi công thức dữ liệu P1 ngày 11/11/2026. Kế thừa `official_qa_train_inputs_2026-11-01_v2`
và giữ nguyên split của câu đã có (dev không đổi thành phần). Khác v2:
- Điều bảo vệ phía eval gồm thêm mọi khóa gắn lại của câu EVAL, để train không chạm gold bổ sung của panel.
- Câu train/dev đã có: giữ positive cũ, thêm positive tìm được trên khóa gắn lại (cùng luật positive của v2).
  Khóa gắn lại của câu dev được thêm vào danh sách Điều dev để câu tổng hợp trên các Điều đó bị loại khỏi train.
- Câu v2 bỏ vì không có positive (`DROPPED_NO_POSITIVE`) và câu pool loại chỉ vì `NO_SOURCE_ARTICLE_KEY` được xét
  lại: mọi khóa gắn lại phải nằm trong corpus và không chạm Điều bảo vệ phía eval; có positive thì vào train.
Việc cắt positive trùng unit được bảo vệ và bỏ câu train chạm Điều dev vẫn do `build_candidates.py` làm.
Nhãn gắn lại là nhãn tự động (tầng DATE là nhãn yếu theo ngày đăng); không đọc output hệ thống.
"""

import argparse
import hashlib
import json
from collections import Counter
from pathlib import Path

from build_train_inputs import (  # cùng thư mục
    EVAL,
    META_SHA,
    ROOT,
    SRC,
    UNITS_SHA,
    dump,
    norm,
    norm_key,
    positives_for,
    rows,
    sha,
)

from labor_law_rag.evaluation.source_binding import _lookup

V2 = ROOT / "data/processed/expand/training/official_qa_train_inputs_2026-11-01_v2"
SPLIT = EVAL / "official_qa_split_2026-11-01_v2/split_ledger.jsonl"
POOL = EVAL / "official_qa_pool_2026-11-01_v1/pool_ledger.jsonl"
REBOUND = EVAL / "label_rebinding_2026-11-11_v1/rebound_labels.jsonl"
OUT = ROOT / "data/processed/expand/training/official_qa_train_inputs_2026-11-11_v3"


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
    added = {r["query_id"]: [norm_key(a["article_key"]) for a in r["added"]] for r in rows(REBOUND)}
    in_corpus = {q: [k for k in keys if k in lookup] for q, keys in added.items()}

    old = json.loads((V2 / "protected_articles.json").read_text(encoding="utf-8"))
    split = rows(SPLIT)
    eval_added = {k for x in split if x["split"] == "EVAL" for k in in_corpus[x["query_id"]]}
    protected_eval = set(old["eval"]) | eval_added
    dev_articles = set(old["dev"])

    stats = Counter()
    pairs = []
    for c in rows(V2 / "official_pairs.jsonl"):
        q = c["query_id"]
        new_keys = [k for k in in_corpus[q] if k not in c["source_article_keys"]]
        if c["split"] == "dev":
            new_keys = [k for k in new_keys if k not in protected_eval]
            dev_articles |= set(new_keys)
        elif any(k in protected_eval for k in c["source_article_keys"] + new_keys):
            new_keys = [k for k in new_keys if k not in protected_eval]
            stats["existing_touching_eval_article_keys_trimmed"] += 1
        extra, method = positives_for(
            labels[q], records[q]["reference_answer"], new_keys, lookup, texts
        )
        extra = [u for u in extra if u not in c["positives"]]
        row = dict(c)
        if extra:
            stats[f"existing_{c['split']}_with_added_positives"] += 1
            row["positives"] = sorted(set(c["positives"]) | set(extra))
            row["source_article_keys"] = sorted(set(c["source_article_keys"]) | set(new_keys))
            if c["split"] == "DROPPED_NO_POSITIVE":
                row["split"], row["positive_method"] = "train", method
                stats["recovered_from_dropped_no_positive"] += 1
        pairs.append(row)

    seen = {c["query_id"] for c in pairs}
    for x in rows(POOL):
        q = x["query_id"]
        if x["reason_codes"] != ["NO_SOURCE_ARTICLE_KEY"] or q in seen:
            continue
        keys = added[q]
        if not keys:
            continue
        if set(keys) - set(lookup):
            stats["new_excluded_key_outside_corpus"] += 1
            continue
        if set(keys) & protected_eval:
            stats["new_excluded_touches_eval_article"] += 1
            continue
        label, record = labels[q], records[q]
        assert label["case_checksum"] == x["case_checksum"] == record["case_checksum"], q
        pos, method = positives_for(label, record["reference_answer"], keys, lookup, texts)
        stats["new_train" if pos else "new_dropped_no_positive"] += 1
        pairs.append(
            {
                "query_id": q,
                "case_checksum": x["case_checksum"],
                "query": record["question"],
                "query_time": None,
                "question_time_mentions": label["question_time_mentions"],
                "family_id": x["split_family_id"],
                "origin": "OFFICIAL_QA",
                "source_url": x["source_url"],
                "source_article_keys": sorted(keys),
                "positives": pos,
                "positive_method": method,
                "label_strength": "WEAK_TRAIN_LABEL",
                "split": "train" if pos else "DROPPED_NO_POSITIVE",
            }
        )

    OUT.mkdir(parents=True, exist_ok=False)
    files = {"official_pairs.jsonl": dump(OUT / "official_pairs.jsonl", pairs)}
    payload = (
        json.dumps(
            {"eval": sorted(protected_eval), "dev": sorted(dev_articles)},
            ensure_ascii=False,
            indent=0,
        )
        + "\n"
    )
    (OUT / "protected_articles.json").write_text(payload, encoding="utf-8")
    files["protected_articles.json"] = hashlib.sha256(payload.encode()).hexdigest()
    manifest = {
        "schema_version": 1,
        "namespace": "expand",
        "artifact_kind": "TRAIN_INPUT_PREPARATION",
        "supersedes": "official_qa_train_inputs_2026-11-01_v2 (giữ nguyên, không sửa)",
        "positive_rule": "V2_POSITIVES_PLUS_REBOUND_KEYS_SAME_RULE",
        "label_strength": "WEAK_TRAIN_LABEL",
        "selection_uses_system_output": False,
        "decided_by": "Trần Phúc Toàn",
        "decided_at": "2026-11-11",
        "counts": {
            "by_split": dict(Counter(c["split"] for c in pairs)),
            "protected_eval_articles": len(protected_eval),
            "protected_eval_articles_added": len(protected_eval - set(old["eval"])),
            "dev_articles": len(dev_articles),
            "dev_articles_added": len(dev_articles - set(old["dev"])),
            **dict(stats),
        },
        "inputs_sha256": {
            **{
                str(p.relative_to(ROOT)): sha(p)
                for p in (
                    V2 / "manifest.json",
                    V2 / "official_pairs.jsonl",
                    V2 / "protected_articles.json",
                    SPLIT,
                    POOL,
                    REBOUND,
                    SRC / "labels.jsonl",
                    SRC / "records.jsonl",
                )
            },
            "c1_v49_units": UNITS_SHA,
            "c1_v49_metadata": META_SHA,
        },
        "code_sha256": {
            "build_train_inputs_v3.py": sha(__file__),
            "build_train_inputs.py": sha(Path(__file__).with_name("build_train_inputs.py")),
        },
        "files_sha256": files,
        "responsible_person": "Trần Phúc Toàn",
    }
    (OUT / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(json.dumps(manifest["counts"], ensure_ascii=False))


if __name__ == "__main__":
    main()
