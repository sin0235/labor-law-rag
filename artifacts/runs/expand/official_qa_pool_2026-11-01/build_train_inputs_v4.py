"""Đầu vào train v4: tách train/eval theo CÂU HỎI thay cho tách rời theo Điều (Trần Phúc Toàn cho sửa thiết kế 12/11/2026).

Lý do đổi thiết kế. Các bản v1-v3 cấm mọi Điều là gold của eval (và của dev) xuất hiện trong train, kể cả làm
negative. Điều gold của eval lại chính là các Điều lõi mà câu hỏi thật hay hỏi, nên luật này loại phần lớn câu hỏi
thật khỏi train (56 câu `DROPPED_BRIDGE`, 53 câu pool chạm Điều eval, positive của 58 câu bị cắt) và mô hình không
bao giờ được học phân biệt các Điều đó. Bản v4 dùng cách tách chuẩn của bài toán truy xuất có giám sát: corpus dùng
chung, câu hỏi train và eval tách rời (không câu EVAL nào vào train; câu trùng/gần trùng câu eval do
`build_candidates.py` loại). Hệ quả phải nêu khi báo cáo: Điều gold của panel có thể đã là positive của câu train
khác; đây không còn là đánh giá trên Điều chưa thấy.

Khác v3:
- Không cắt khóa/positive theo Điều bảo vệ; mọi khóa gắn lại (`label_rebinding_2026-11-11_v1`) có trong corpus được dùng.
- Câu `DROPPED_BRIDGE` của split ledger (bắc cầu Điều giữa hai phía) và của bước tách dev vào train.
- Câu pool chỉ thiếu khóa (`NO_SOURCE_ARTICLE_KEY`) có khóa gắn lại trong corpus vào train, kể cả khi chạm Điều eval.
- Thành phần dev giữ nguyên như v3; positive của dev được bổ sung đủ theo cùng luật.
- `protected_articles.json` rỗng (không còn Điều bảo vệ); `eval_article_keys.json` ghi Điều gold phía eval để báo cáo
  phần gold đã thấy khi train.
Luật positive không đổi (`positives_for`). Nhãn tự động, WEAK_TRAIN_LABEL; không đọc output hệ thống.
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

V3 = ROOT / "data/processed/expand/training/official_qa_train_inputs_2026-11-11_v3"
SPLIT = EVAL / "official_qa_split_2026-11-01_v2/split_ledger.jsonl"
POOL = EVAL / "official_qa_pool_2026-11-01_v1/pool_ledger.jsonl"
REBOUND = EVAL / "label_rebinding_2026-11-11_v1/rebound_labels.jsonl"
OUT = ROOT / "data/processed/expand/training/official_qa_train_inputs_2026-11-12_v4"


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
    split = {x["query_id"]: x for x in rows(SPLIT)}
    eval_ids = {q for q, x in split.items() if x["split"] == "EVAL"}
    eval_keys = {norm_key(k) for q in eval_ids for k in split[q]["source_article_keys"]} | {
        k for q in eval_ids for k in added.get(q, []) if k in lookup
    }

    def build(query_id, keys, base=None, ledger=None):
        """Một dòng train/dev: positive tính lại trên toàn bộ khóa có trong corpus, cộng positive đã có."""
        label, record = labels[query_id], records[query_id]
        keys = sorted({norm_key(k) for k in keys} & set(lookup))
        pos, method = positives_for(label, record["reference_answer"], keys, lookup, texts)
        if base:
            pos = sorted(set(pos) | set(base["positives"]))
            method = base["positive_method"] or method
        return keys, pos, method

    stats, pairs, seen = Counter(), [], set()
    for c in rows(V3 / "official_pairs.jsonl"):
        q = c["query_id"]
        assert q not in eval_ids, q
        keys, pos, method = build(q, c["source_article_keys"] + added.get(q, []), base=c)
        row = dict(c, source_article_keys=keys, positives=pos, positive_method=method)
        if len(pos) > len(c["positives"]):
            stats[f"v3_{c['split']}_positives_added"] += 1
        if c["split"] in ("DROPPED_NO_POSITIVE", "DROPPED_BRIDGE") and pos:
            row["split"] = "train"
            stats[f"recovered_from_{c['split']}"] += 1
        pairs.append(row)
        seen.add(q)

    def fresh(query_id, ledger, keys, tag):
        assert query_id not in eval_ids and query_id not in seen, query_id
        assert labels[query_id]["case_checksum"] == ledger["case_checksum"], query_id
        keys, pos, method = build(query_id, keys)
        stats[f"{tag}_train" if pos else f"{tag}_dropped_no_positive"] += 1
        seen.add(query_id)
        pairs.append(
            {
                "query_id": query_id,
                "case_checksum": ledger["case_checksum"],
                "query": records[query_id]["question"],
                "query_time": None,
                "question_time_mentions": labels[query_id]["question_time_mentions"],
                "family_id": ledger["split_family_id"],
                "origin": "OFFICIAL_QA",
                "source_url": ledger["source_url"],
                "source_article_keys": keys,
                "positives": pos,
                "positive_method": method,
                "label_strength": "WEAK_TRAIN_LABEL",
                "split": "train" if pos else "DROPPED_NO_POSITIVE",
            }
        )

    for q, x in sorted(split.items()):
        if x["split"] == "DROPPED_BRIDGE" and q not in seen:
            fresh(q, x, x["source_article_keys"] + added.get(q, []), "split_bridge")
    for x in rows(POOL):
        q = x["query_id"]
        if x["reason_codes"] != ["NO_SOURCE_ARTICLE_KEY"] or q in seen or q in eval_ids:
            continue
        keys = added.get(q, [])
        if not keys:
            continue
        if set(keys) - set(lookup):
            stats["pool_excluded_key_outside_corpus"] += 1
            continue
        fresh(q, x, keys, "pool")

    OUT.mkdir(parents=True, exist_ok=False)
    files = {"official_pairs.jsonl": dump(OUT / "official_pairs.jsonl", pairs)}
    for name, doc in (
        ("protected_articles.json", {"eval": [], "dev": []}),
        ("eval_article_keys.json", {"article_keys": sorted(eval_keys)}),
    ):
        payload = json.dumps(doc, ensure_ascii=False, indent=0) + "\n"
        (OUT / name).write_text(payload, encoding="utf-8")
        files[name] = hashlib.sha256(payload.encode()).hexdigest()
    train_keys = {k for c in pairs if c["split"] == "train" for k in c["source_article_keys"]}
    manifest = {
        "schema_version": 1,
        "namespace": "expand",
        "artifact_kind": "TRAIN_INPUT_PREPARATION",
        "supersedes": "official_qa_train_inputs_2026-11-11_v3 (giữ nguyên, không sửa)",
        "split_rule": "QUERY_DISJOINT_SHARED_CORPUS",
        "positive_rule": "V2_RULE_ON_ALL_IN_CORPUS_KEYS_NO_ARTICLE_PROTECTION",
        "label_strength": "WEAK_TRAIN_LABEL",
        "selection_uses_system_output": False,
        "decided_by": "Trần Phúc Toàn",
        "decided_at": "2026-11-12",
        "counts": {
            "by_split": dict(Counter(c["split"] for c in pairs)),
            "eval_split_queries_excluded": len(eval_ids),
            "eval_article_keys": len(eval_keys),
            "train_article_keys": len(train_keys),
            "train_article_keys_also_eval_gold": len(train_keys & eval_keys),
            **dict(stats),
        },
        "inputs_sha256": {
            **{
                str(p.relative_to(ROOT)): sha(p)
                for p in (
                    V3 / "manifest.json",
                    V3 / "official_pairs.jsonl",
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
            "build_train_inputs_v4.py": sha(__file__),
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
