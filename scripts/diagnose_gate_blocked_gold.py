"""Chẩn đoán Điều gold bị cổng eligibility theo câu chặn; chỉ đọc, không đổi nhãn hay dữ liệu."""

from __future__ import annotations

import argparse
import gzip
import json
from collections import Counter, defaultdict
from pathlib import Path

from labor_law_rag.evaluation.source_binding import _lookup

AS_OF = "2026-09-04"


def _norm(key):
    number, article = key.split("::article:", 1)
    return f"{number.upper()}::article:{article}"


def _interval_relation(interval, as_of):
    """Quan hệ khoảng hiệu lực đã biết với mốc tra cứu; ISO date so sánh được dạng chuỗi."""
    start, end = interval.get("valid_from"), interval.get("valid_to")
    if start and start > as_of:
        return "NOT_YET_IN_FORCE"
    if end and end <= as_of:
        return "ENDED_BEFORE_AS_OF"
    return "OTHER"


def diagnose(labels, b0_metadata, c1_metadata, decisions, as_of=AS_OF):
    """Mỗi Điều gold: trạng thái cổng của các provision nguồn của thực thể B0 và lý do chi tiết."""
    entities = defaultdict(set)
    for row in b0_metadata:
        entities[row["source_entity_id"]].update(row["provenance"]["source_version_ids"])
    by_key = defaultdict(set)
    for reference, members in _lookup(b0_metadata).items():
        by_key[_norm(reference)].update(member["source_entity_id"] for member in members)
    c1_by_sid = {row["source_entity_id"]: row for row in c1_metadata}
    gold = sorted({_norm(key) for label in labels for key in label["source_article_keys"]})
    per_article = {}
    for key in gold:
        statuses, relations, reasons, documents = Counter(), Counter(), Counter(), set()
        for entity in by_key.get(key, ()):
            for source in entities[entity]:
                row = c1_by_sid.get(source)
                if row is None:
                    statuses["NOT_IN_C1"] += 1
                    continue
                decision = decisions[row["row_id"]]
                statuses[(decision["status"], decision["reason_code"])] += 1
                documents.add((row.get("document") or {}).get("number"))
                interval = (row.get("temporal") or {}).get("legal_interval") or {}
                if decision["reason_code"] == "OUTSIDE_EFFECTIVITY":
                    relations[_interval_relation(interval, as_of)] += 1
                elif decision["reason_code"] == "UNKNOWN_METADATA_TIME":
                    reasons[
                        (
                            interval.get("verification_status"),
                            (decision.get("temporal_validity") or {}).get("reason_code"),
                        )
                    ] += 1
        eligible = statuses.get(("TRUE", "ELIGIBLE_ORDINARY"), 0) > 0
        per_article[key] = {
            "class": "REACHABLE" if eligible else "BLOCKED" if statuses else "NO_B0_ENTITY",
            "statuses": {
                f"{k[0]}/{k[1]}" if isinstance(k, tuple) else k: v for k, v in statuses.items()
            },
            "outside_effectivity_relation": dict(relations),
            "unknown_time_reasons": {f"{k[0]}|{k[1]}": v for k, v in reasons.items()},
            "documents": sorted(d for d in documents if d),
        }
    blocked = {k: v for k, v in per_article.items() if v["class"] == "BLOCKED"}
    return {
        "as_of": as_of,
        "gold_articles": len(per_article),
        "class_counts": dict(Counter(v["class"] for v in per_article.values())),
        "blocked_outside_relation": dict(
            Counter(r for v in blocked.values() for r in v["outside_effectivity_relation"])
        ),
        "blocked_unknown_reasons": dict(
            Counter(r for v in blocked.values() for r in v["unknown_time_reasons"])
        ),
        "per_article": per_article,
    }


def _first_c1_decisions(trace_path):
    with gzip.open(trace_path, "rt", encoding="utf-8") as stream:
        for line in stream:
            trace = json.loads(line)
            if trace["system"] == "C1":
                return {d["row_id"]: d for d in trace["result"]["eligibility"]["decisions"]}
    raise ValueError("Không có trace C1")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", type=Path, required=True, help="Thư mục output một shard Track N")
    parser.add_argument("--labels", type=Path, required=True)
    parser.add_argument("--b0-metadata", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    labels = [json.loads(line) for line in args.labels.open(encoding="utf-8")]
    b0 = [json.loads(line) for line in args.b0_metadata.open(encoding="utf-8")]
    with gzip.open(args.run / "metadata.jsonl.gz", "rt", encoding="utf-8") as stream:
        c1 = [json.loads(line) for line in stream]
    result = diagnose(
        labels, b0, c1, _first_c1_decisions(args.run / "normative/retrieval_traces.jsonl.gz")
    )
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    return result


if __name__ == "__main__":
    main()
