"""Chấm lại checkpoint cấp Điều theo hiệu lực tại mốc tra cứu và thời kỳ của gold.

Article Recall@10 không phân biệt version: Điều của văn bản đã hết hiệu lực vẫn được tính
đúng. Script này giữ metric cũ, bổ sung Wrong-Version@10, Correct-Version@1 và
Complete-Evidence Recall@50, rồi báo riêng theo thời kỳ của gold so với mốc tra cứu.
Hiệu lực lấy từ interval trong metadata C1; không suy từ tiêu đề hay kiến thức ngoài corpus.
"""

from __future__ import annotations

import argparse
import json
from collections import Counter, defaultdict
from pathlib import Path
from statistics import mean

from labor_law_rag.evaluation.scoring import _ranked_articles, _retrieval_scores
from labor_law_rag.temporal.eligibility import temporal_validity
from scripts.score_fair_native_eval import jsonl, sha

SYSTEMS = ("B0", "C1")
STAGES = ("pre_rerank", "post_rerank")


def article_status(metadata_rows, as_of):
    """Điều ENDED khi mọi version (PROVISION_VERSION) có interval đã kết thúc trước hoặc tại mốc tra cứu."""
    ends = article_ends(metadata_rows)
    return {key: status_at(values, as_of) for key, values in ends.items()}


def _article_key(row):
    number = (row.get("document") or {}).get("number")
    articles = [
        part for part in (row.get("structure") or {}).get("path", []) if part.startswith("ARTICLE:")
    ]
    return f"{number}::article:{articles[0].split(':', 1)[1]}" if number and articles else None


def article_ends(metadata_rows):
    ends = defaultdict(list)
    for row in metadata_rows:
        # Chỉ PROVISION_VERSION có interval; dòng LEGISLATIVE_ACTION (valid_to rỗng) không phải version
        # và không được giữ một Điều đã hết hiệu lực ở trạng thái chưa kết thúc.
        key = _article_key(row) if row.get("unit_type") == "PROVISION_VERSION" else None
        if key:
            interval = (row.get("temporal") or {}).get("legal_interval") or {}
            ends[key].append(interval.get("valid_to"))
    # shortcut: gộp theo Điều vì checkpoint chỉ còn khóa Điều; cần trace version để chấm từng version.
    return ends


def document_ends(metadata_rows, documents):
    """Hiệu lực cấp văn bản theo VBPL (SOURCE_ASSERTION), độc lập với interval C1 dựng lại.

    Chỉ "Hết hiệu lực toàn bộ" có effective_to mới được coi là kết thúc; hết hiệu lực một phần,
    còn hiệu lực hay không rõ đều giữ None. Văn bản không có trong VBPL thì bỏ khỏi bảng.
    """
    ended = {}
    for row in documents:
        number = (row.get("number_normalized") or "").lower()
        if number and row.get("is_canonical"):
            full = row.get("effectivity_status_raw") == "Hết hiệu lực toàn bộ"
            ended[number] = row.get("effective_to") if full else None
    return {
        key: [ended[key.split("::")[0].lower()]]
        for key in article_ends(metadata_rows)
        if key.split("::")[0].lower() in ended
    }


def verified_articles(metadata_rows, units, snapshot_cutoff):
    """as_of -> Điều có ít nhất một version mà `temporal_validity` trả TRUE (interval có căn cứ).

    Dùng để tách CURRENT thành phần có căn cứ và phần chỉ CURRENT vì interval UNKNOWN (valid_to rỗng).
    Cần units vì metadata thiếu trường provenance/nội dung mà temporal_validity kiểm.
    """
    keys = {row["unit_id"]: _article_key(row) for row in metadata_rows}
    by_id = {unit["unit_id"]: unit for unit in units}
    cache = {}

    def at(as_of):
        if as_of not in cache:
            cache[as_of] = {
                keys[uid]
                for uid, unit in by_id.items()
                if keys.get(uid)
                and temporal_validity(
                    unit, {"legal_as_of": as_of}, snapshot_cutoff=snapshot_cutoff
                )["status"]
                == "TRUE"
            }
        return cache[as_of]

    return at


def check_gold_in_corpus(labels, ends):
    """Gold ngoài corpus không thể truy hồi; thiếu khóa khiến Điều bị tính là chưa kết thúc (CURRENT) một cách lặng lẽ."""
    missing = {
        row["query_id"]
        for row in labels
        if any(key not in ends for key in row["source_article_keys"])
    }
    if missing:
        raise ValueError(
            f"{len(missing)} câu có Điều gold không có trong corpus: {sorted(missing)[:5]}"
        )


def status_at(valid_tos, as_of):
    ended = all(value is not None and value <= as_of for value in valid_tos)
    return "ENDED" if ended else "NOT_ENDED"


def gold_epoch(gold, status):
    ended = [status.get(key) == "ENDED" for key in gold]
    return "STALE" if all(ended) else "CURRENT" if not any(ended) else "MIXED"


def score_query(checkpoint, gold, status, epoch):
    ranked = [item[1] for item in _ranked_articles(checkpoint) if item is not None]
    recall, mrr = _retrieval_scores(checkpoint, {("mapped", key) for key in gold})
    top10 = ranked[:10]
    return {
        "article_recall_at_10": recall,
        "mrr_at_10": mrr,
        "complete_evidence_recall_at_50": float(set(gold) <= set(ranked[:50])),
        "wrong_version_at_10": (
            sum(status.get(key) == "ENDED" for key in top10) / len(top10) if top10 else None
        ),
        # Chỉ định nghĩa khi gold còn hiệu lực; gold STALE chưa có Điều kế nhiệm để đối chiếu.
        "correct_version_at_1": (
            float(bool(ranked) and ranked[0] in gold and status.get(ranked[0]) != "ENDED")
            if epoch == "CURRENT"
            else None
        ),
    }


def lookup_date(row, default):
    """Mốc mà C1 thực sự lọc theo; B0 chấm cùng mốc đó để so ghép cặp.

    Ngày nêu trong câu (legal_as_of chung của plan) đứng trước mốc ngầm định của context.
    """
    plan = (row.get("result") or {}).get("query_plan") or {}
    return (
        plan.get("legal_as_of")
        or (plan.get("query_time_context") or {}).get("lookup_date")
        or default
    )


def score(rows, labels, ends, panel, default_as_of, verified=None, frozen=None, systems=SYSTEMS):
    """`systems` phải có C1 (nguồn as_of); ghép cặp thắng/thua chỉ tính giữa hai hệ thống đầu."""
    gold = {
        row["query_id"]: row["source_article_keys"] for row in labels if row["source_article_keys"]
    }
    lookup = {(row["system"], row["query_id"]): row for row in rows if row["panel"] == panel}
    missing = {(system, qid) for system in systems for qid in gold} - lookup.keys()
    if missing:
        raise ValueError(f"Thiếu {len(missing)} lượt của panel {panel}")
    as_of = {qid: lookup_date(lookup["C1", qid], default_as_of) for qid in gold}
    cache = {}

    def status(qid):
        if as_of[qid] not in cache:
            cache[as_of[qid]] = {key: status_at(values, as_of[qid]) for key, values in ends.items()}
        return cache[as_of[qid]]

    epochs = {qid: gold_epoch(keys, status(qid)) for qid, keys in gold.items()}
    # Chỉ phụ, không đổi gold_epoch của bảng chính; CURRENT_UNVERIFIED = có Điều gold chưa có version TRUE.
    detail = {
        qid: (
            "CURRENT_VERIFIED" if set(gold[qid]) <= verified(as_of[qid]) else "CURRENT_UNVERIFIED"
        )
        if verified and epochs[qid] == "CURRENT"
        else None
        for qid in gold
    }
    if frozen is not None:
        # Panel đóng băng độc lập với as_of của từng lần chạy; metric vẫn dùng as_of của query plan.
        absent = gold.keys() - frozen.keys()
        if absent:
            raise ValueError(f"Thiếu {len(absent)} câu trong file đóng băng")
        epochs = {qid: frozen[qid]["gold_epoch"] for qid in gold}
        detail = {qid: frozen[qid]["current_detail"] for qid in gold}
    scored = []
    for qid in sorted(gold):
        for system in systems:
            row = lookup[system, qid]
            item = {
                "system": system,
                "query_id": qid,
                "gold_epoch": epochs[qid],
                "current_detail": detail[qid],
                "as_of": as_of[qid],
                "run_status": row["run_status"],
                "native_status": (row.get("result") or {}).get("status"),
            }
            for stage in STAGES:
                checkpoint = row["retrieval"][stage] if row["run_status"] == "COMPLETED" else []
                item[stage] = score_query(checkpoint, gold[qid], status(qid), epochs[qid])
            scored.append(item)
    summary = {}
    groups = ["ALL", "CURRENT", "STALE", "MIXED"] + (
        ["CURRENT_VERIFIED", "CURRENT_UNVERIFIED"] if verified or frozen is not None else []
    )
    for group in groups:
        members = [
            row
            for row in scored
            if group == "ALL" or group in (row["gold_epoch"], row["current_detail"])
        ]
        if not members:
            continue
        summary[group] = {"query_count": len(members) // len(systems)}
        for stage in STAGES:
            summary[group][stage] = {}
            for metric in members[0][stage]:
                summary[group][stage][metric] = {}
                for system in systems:
                    values = [
                        row[stage][metric]
                        for row in members
                        if row["system"] == system and row[stage][metric] is not None
                    ]
                    summary[group][stage][metric][system] = {
                        "value": mean(values) if values else None,
                        "denominator": len(values),
                    }
        by_query = {(row["system"], row["query_id"]): row for row in members}
        wins = Counter()
        first, second = systems[:2]
        for qid in {row["query_id"] for row in members}:
            a = by_query[first, qid]["post_rerank"]["article_recall_at_10"]
            b = by_query[second, qid]["post_rerank"]["article_recall_at_10"]
            wins[second if b > a else first if a > b else "tie"] += 1
        summary[group]["paired_post_recall"] = dict(wins)
        summary[group]["c1_native_status"] = dict(
            Counter(row["native_status"] for row in members if row["system"] == "C1")
        )
    return summary, scored


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--results", type=Path, required=True)
    parser.add_argument("--panel", required=True)
    parser.add_argument("--labels", type=Path, required=True)
    parser.add_argument("--metadata", type=Path, required=True)
    parser.add_argument("--as-of", required=True)
    parser.add_argument(
        "--documents",
        type=Path,
        help="identity_documents.jsonl: dùng hiệu lực cấp văn bản VBPL thay interval C1",
    )
    parser.add_argument(
        "--units",
        type=Path,
        help="logical_retrieval_units.jsonl: thêm panel CURRENT_VERIFIED/CURRENT_UNVERIFIED",
    )
    parser.add_argument(
        "--frozen",
        type=Path,
        help="eval_set.jsonl của eval_freeze: dùng panel đã đóng băng thay cho panel tính lại",
    )
    parser.add_argument(
        "--frozen-set", help="giá trị trường set của --frozen, ví dụ PRIMARY_OFFICIAL_QA"
    )
    parser.add_argument(
        "--systems",
        default=",".join(SYSTEMS),
        help="danh sách hệ thống phân tách bằng dấu phẩy, phải gồm C1; mặc định B0,C1",
    )
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if bool(args.frozen) != bool(args.frozen_set):
        parser.error("--frozen và --frozen-set đi cùng nhau")
    frozen = (
        {x["query_id"]: x for x in jsonl(args.frozen) if x["set"] == args.frozen_set}
        if args.frozen
        else None
    )
    metadata = jsonl(args.metadata)
    verified = verified_articles(metadata, jsonl(args.units), args.as_of) if args.units else None
    ends = (
        document_ends(metadata, jsonl(args.documents)) if args.documents else article_ends(metadata)
    )
    labels = jsonl(args.labels)
    if not args.documents:  # chế độ VBPL cố ý bỏ văn bản không có trong VBPL khỏi bảng
        check_gold_in_corpus(labels, ends)
    summary, scored = score(
        jsonl(args.results),
        labels,
        ends,
        args.panel,
        args.as_of,
        verified,
        frozen,
        tuple(args.systems.split(",")),
    )
    receipt = {
        "scope": "VERSION_AWARE_RESCORE_OF_EXISTING_CHECKPOINTS",
        "default_as_of": args.as_of,
        "panel": args.panel,
        "status_source": (
            "VBPL_DOCUMENT_EFFECTIVITY" if args.documents else "C1_METADATA_LEGAL_INTERVAL"
        ),
        "definitions": {
            "as_of": "legal_as_of chung của query plan C1, rồi lookup_date của query_time_context, rồi default_as_of",
            "gold_epoch": "STALE nếu mọi Điều gold ENDED tại as_of theo interval metadata C1; "
            "CURRENT nếu không Điều nào ENDED; còn lại MIXED",
            "wrong_version_at_10": "tỷ lệ Điều ENDED trong top-10 Điều khác nhau",
            "correct_version_at_1": "top-1 là Điều gold và không ENDED; chỉ tính trên CURRENT",
            "complete_evidence_recall_at_50": "mọi Điều gold nằm trong top-50; một tập gold duy nhất",
        },
        "limitations": [
            "Hiệu lực gộp theo Điều vì checkpoint không còn version id",
            "END_UNKNOWN được xem là NOT_ENDED",
            (
                "--units tách CURRENT_VERIFIED (mọi Điều gold có version TRUE) khỏi CURRENT_UNVERIFIED; "
                "bảng chính vẫn dùng CURRENT"
            ),
            "Gold chỉ ở cấp Điều, không có alternative set hay gold cấp version",
        ],
        "inputs_sha256": {
            "results": sha(args.results),
            "labels": sha(args.labels),
            "metadata": sha(args.metadata),
            "documents": sha(args.documents) if args.documents else None,
            "units": sha(args.units) if args.units else None,
            "frozen": sha(args.frozen) if args.frozen else None,
        },
        "scorer_sha256": sha(__file__),
        "model_calls": 0,
        "responsible_person": "Trần Phúc Toàn",
        "summary": summary,
    }
    args.output.mkdir(parents=True, exist_ok=False)
    (args.output / "summary.json").write_text(json.dumps(receipt, ensure_ascii=False, indent=2))
    (args.output / "scored_queries.jsonl").write_text(
        "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in scored)
    )
    print(json.dumps(summary, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
