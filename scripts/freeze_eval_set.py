"""Đóng băng bộ eval: gán panel cho từng câu theo mốc cố định, độc lập với output của mọi hệ thống.

Panel (CURRENT/MIXED/STALE, và CURRENT_VERIFIED/CURRENT_UNVERIFIED) tính từ interval trong metadata và
units C1 v49 tại mốc `--as-of` (mặc định snapshot 2026-09-04), cùng luật với scripts/score_version_panels.py.
Chỉ dòng PROVISION_VERSION tính vào ENDED. Khóa Điều được chuẩn hóa như build_train_inputs (số hiệu viết hoa) và Điều gold không có trong metadata bị
báo lỗi thay vì lặng lẽ tính thành CURRENT. Scorer đọc file này qua --frozen để panel không đổi theo lần chạy.
"""

import argparse
import hashlib
import json
from collections import Counter
from pathlib import Path

from scripts.score_version_panels import (
    article_ends,
    gold_epoch,
    status_at,
    verified_articles,
)

ROOT = Path(__file__).resolve().parents[1]
EVAL = ROOT / "data/processed/expand/evaluation"
SPLIT = EVAL / "official_qa_split_2026-11-01_v2/split_ledger.jsonl"
SOURCES = {
    "PRIMARY_OFFICIAL_QA": EVAL / "official_qa_source_2026-11-01_v1/labels.jsonl",
    "LEGACY_FAIR_V32": EVAL / "fair_filtered_source_2026-10-25_v32/source_labels.jsonl",
    "LEGACY_HOLDOUT_V1": EVAL / "holdout_2026-10-28_v1/source_labels.jsonl",
}
UNITS_SHA = "03e73f258fbc2f534cf4f402f0d0c092935ad87cddc5f763ae4550a34571bbed"
META_SHA = "8d561bb1a29bbb1b2a5e92f97b84123501c35ea4b4ef42f42e97ee2be9762b1b"
PREVIOUS = EVAL / "eval_freeze_2026-11-01_v1"
OUT = EVAL / "eval_freeze_2026-11-02_v2"


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def rows(path):
    return [json.loads(line) for line in open(path, encoding="utf-8") if line.strip()]


def norm_key(key):
    number, article = key.split("::article:", 1)
    return number.upper() + "::article:" + article


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--units", type=Path, required=True)
    parser.add_argument("--metadata", type=Path, required=True)
    parser.add_argument("--as-of", default="2026-09-04")
    args = parser.parse_args()
    if sha(args.units) != UNITS_SHA or sha(args.metadata) != META_SHA:
        raise ValueError("Units/metadata không khớp snapshot C1 v49")
    metadata, units = rows(args.metadata), rows(args.units)
    ends = {norm_key(k): v for k, v in article_ends(metadata).items()}
    ended = {k: status_at(v, args.as_of) for k, v in ends.items()}
    verified = {
        norm_key(k) for k in verified_articles(metadata, units, args.as_of)(args.as_of) if k
    }
    eval_ids = {x["query_id"] for x in rows(SPLIT) if x["split"] == "EVAL"}

    frozen, unmatched, no_gold = [], {}, Counter()
    for name, path in SOURCES.items():
        for label in rows(path):
            if name == "PRIMARY_OFFICIAL_QA" and label["query_id"] not in eval_ids:
                continue
            gold = sorted({norm_key(k) for k in label["source_article_keys"]})
            if not gold:
                no_gold[name] += 1
                continue
            missing = [k for k in gold if k not in ends]
            if missing:
                if name == "PRIMARY_OFFICIAL_QA":
                    raise ValueError(
                        f"Gold của bộ chính không có trong corpus: {label['query_id']}"
                    )
                unmatched.setdefault(name, []).append(label["query_id"])
                continue
            epoch = gold_epoch(gold, ended)
            frozen.append(
                {
                    "set": name,
                    "query_id": label["query_id"],
                    "case_checksum": label["case_checksum"],
                    "source_article_keys": gold,
                    "gold_epoch": epoch,
                    "current_detail": (
                        ("CURRENT_VERIFIED" if set(gold) <= verified else "CURRENT_UNVERIFIED")
                        if epoch == "CURRENT"
                        else None
                    ),
                    "has_time_mention": bool(label["question_time_mentions"]),
                }
            )
    before = {(x["set"], x["query_id"]): x for x in rows(PREVIOUS / "eval_set.jsonl")}
    changed = [
        {
            "set": x["set"],
            "query_id": x["query_id"],
            "before": before[(x["set"], x["query_id"])]["current_detail"]
            or before[(x["set"], x["query_id"])]["gold_epoch"],
            "after": x["current_detail"] or x["gold_epoch"],
        }
        for x in frozen
        if (
            before[(x["set"], x["query_id"])]["gold_epoch"],
            before[(x["set"], x["query_id"])]["current_detail"],
        )
        != (x["gold_epoch"], x["current_detail"])
    ]
    if set(before) != {(x["set"], x["query_id"]) for x in frozen}:
        raise ValueError("Tập câu của bản đóng băng mới khác bản v1")
    OUT.mkdir(exist_ok=False)
    payload = "".join(json.dumps(x, ensure_ascii=False, sort_keys=True) + "\n" for x in frozen)
    (OUT / "eval_set.jsonl").write_text(payload, encoding="utf-8")
    by_set = {
        name: dict(
            Counter(
                (x["current_detail"] or x["gold_epoch"]) for x in frozen if x["set"] == name
            ).items()
        )
        for name in SOURCES
    }
    manifest = {
        "schema_version": 1,
        "namespace": "expand",
        "artifact_kind": "EVAL_SET_FREEZE",
        "frozen_on": "2026-11-02",
        "supersedes": {
            "path": str(PREVIOUS.relative_to(ROOT)),
            "manifest_sha256": sha(PREVIOUS / "manifest.json"),
            "eval_set_sha256": sha(PREVIOUS / "eval_set.jsonl"),
            "reason": "article_ends tính cả dòng LEGISLATIVE_ACTION (valid_to rỗng) nên Điều đã hết hiệu lực bị xếp chưa kết thúc",
            "changed_queries": changed,
        },
        "as_of": args.as_of,
        "panel_rule": "Điều ENDED khi mọi version (PROVISION_VERSION) có valid_to <= as_of; CURRENT khi không Điều gold nào ENDED; "
        "STALE khi mọi Điều gold ENDED; còn lại MIXED. valid_to rỗng là NOT_ENDED. CURRENT_VERIFIED khi mọi "
        "Điều gold có version mà temporal_validity trả TRUE tại as_of.",
        "main_table": "CURRENT (gồm CURRENT_VERIFIED và CURRENT_UNVERIFIED, luôn báo kèm hai phần); "
        "STALE và MIXED là panel phụ. Quyết định ngày 01/11/2026, trước khi có kết quả eval trên bộ này; "
        "số câu theo quy tắc ENDED đã sửa ngày 02/11/2026 (xem supersedes).",
        "sets": {
            "PRIMARY_OFFICIAL_QA": "178 câu EVAL của Q&A chính thức, Điều tách rời với train; bộ chính cho Q1/Q2",
            "LEGACY_FAIR_V32": "panel bảng chính cũ (218 câu); đã dùng trong phát triển C1, chỉ báo phụ",
            "LEGACY_HOLDOUT_V1": "holdout 28/10 (133 câu), độc lập gia đình chưa được chứng nhận; chỉ báo phụ",
        },
        "external_not_frozen_here": "ALQAC 2022 là benchmark ngoài, có manifest riêng, không tái phân phối",
        "counts": {
            "queries": dict(Counter(x["set"] for x in frozen)),
            "panels": by_set,
            "no_gold_skipped": dict(no_gold),
            "gold_not_in_corpus_skipped": {k: len(v) for k, v in unmatched.items()},
        },
        "gold_not_in_corpus_query_ids": unmatched,
        "limitations": [
            "Cả 178 câu PRIMARY nằm trong Điều của hai panel cũ (Điều bị ép về eval); câu hỏi mới nhưng Điều đã lộ cho phát triển C1",
            "Gold chỉ ở cấp Điều",
            "Panel cũ có câu không gold hoặc gold ngoài corpus (xem counts); bị loại khỏi bộ đóng băng, trong khi scorer cũ tính câu gold ngoài corpus là CURRENT",
            "MDE chưa tính: cần phương sai ghép cặp từ lượt chạy thử trên bộ này",
        ],
        "inputs_sha256": {
            "c1_v49_units": UNITS_SHA,
            "c1_v49_metadata": META_SHA,
            "split_ledger": sha(SPLIT),
            **{str(p.relative_to(ROOT)): sha(p) for p in SOURCES.values()},
        },
        "files_sha256": {"eval_set.jsonl": hashlib.sha256(payload.encode()).hexdigest()},
        "code_sha256": sha(__file__),
        "responsible_person": "Trần Phúc Toàn",
    }
    (OUT / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(json.dumps(manifest["counts"], ensure_ascii=False))


if __name__ == "__main__":
    main()
