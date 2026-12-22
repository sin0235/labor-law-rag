"""Chấm Track N (B0, B0_FILTER, C1 trên panel normative của holdout) theo Điều và ghép cặp theo câu."""

from __future__ import annotations

import argparse
import gzip
import json
from pathlib import Path

from labor_law_rag.evaluation.scoring import _gold_articles, _retrieval_scores
from labor_law_rag.evaluation.source_runtime import _retrieval_keys
from scripts.evaluation.score_paired_by_query import paired_bootstrap

VARIANTS = ("C1", "B0", "B0_FILTER")
STAGES = ("pre_rerank", "post_rerank")
PAIRS = (("B0_FILTER", "B0"), ("C1", "B0"), ("C1", "B0_FILTER"))


def stage_scores(retrieval, gold_keys):
    out = {}
    for stage in STAGES:
        recall, mrr = _retrieval_scores(retrieval[stage], _gold_articles(gold_keys, None))
        out[stage] = {"article_recall_at_10": recall, "mrr_at_10": mrr}
    return out


def load_shard(folder, query_ids, c1_metadata, b0_metadata):
    """Đọc trace của một shard; thiếu hoặc trùng (system, query_id) và RUN_FAILURE đều raise."""
    folder = Path(folder)
    receipt = json.loads((folder / "completion_receipt.json").read_text(encoding="utf-8"))
    if receipt["systems"] != list(VARIANTS) or receipt["query_ids"] != query_ids:
        raise ValueError(f"Receipt {folder} không khớp danh sách variant hoặc query")
    projection = {"C1": c1_metadata, "B0": b0_metadata, "B0_FILTER": b0_metadata}
    rows = {}
    with gzip.open(
        folder / "normative" / "retrieval_traces.jsonl.gz", "rt", encoding="utf-8"
    ) as stream:
        for line in stream:
            trace = json.loads(line)
            key = (trace["system"], trace["query_id"])
            if key in rows:
                raise ValueError(f"Lượt trùng {key}")
            if trace["run_status"] != "COMPLETED":
                raise ValueError(f"RUN_FAILURE {key}: {(trace.get('failure') or {}).get('error')}")
            result = trace["result"]
            events = [
                {"stage": stage, "candidates": result.get(field, [])}
                for stage, field in (
                    ("RRF", "fused_candidates"),
                    ("RERANKER", "reranked_candidates"),
                )
            ]
            rows[key] = {
                "status": result["status"],
                "filter": trace.get("filter"),
                "latency_seconds": trace["latency_seconds"],
                "retrieval": _retrieval_keys(events, projection[trace["system"]]),
            }
    if rows.keys() != {(v, q) for v in VARIANTS for q in query_ids}:
        raise ValueError(f"Shard {folder} thiếu lượt")
    return rows


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runs", type=Path, nargs="+", required=True)
    parser.add_argument("--labels", type=Path, required=True)
    parser.add_argument("--b0-metadata", type=Path, required=True)
    parser.add_argument(
        "--only-ids-from-receipts",
        action="store_true",
        help="Dùng cho mẫu nhỏ: chỉ chấm các query có trong receipt",
    )
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    labels = {row["query_id"]: row for row in map(json.loads, args.labels.open(encoding="utf-8"))}
    b0_metadata = [json.loads(line) for line in args.b0_metadata.open(encoding="utf-8")]
    rows = {}
    for folder in args.runs:
        receipt = json.loads((folder / "completion_receipt.json").read_text(encoding="utf-8"))
        with gzip.open(folder / "metadata.jsonl.gz", "rt", encoding="utf-8") as stream:
            c1_metadata = [json.loads(line) for line in stream]
        shard = load_shard(folder, receipt["query_ids"], c1_metadata, b0_metadata)
        if rows.keys() & shard.keys():
            raise ValueError("Hai shard trùng lượt")
        rows.update(shard)
    query_ids = sorted({q for _, q in rows})
    if not args.only_ids_from_receipts and set(query_ids) != set(labels):
        raise ValueError("Tập query chạy không bằng tập nhãn")
    scored = [
        {
            "system": v,
            "query_id": q,
            "status": rows[(v, q)]["status"],
            "filter": rows[(v, q)]["filter"],
            "latency_seconds": rows[(v, q)]["latency_seconds"],
            **stage_scores(rows[(v, q)]["retrieval"], labels[q]["source_article_keys"]),
        }
        for v in VARIANTS
        for q in query_ids
    ]
    summary = {"unit": "query", "n_queries": len(query_ids), "variants": {}, "pairs": {}}
    for variant in VARIANTS:
        mine = [row for row in scored if row["system"] == variant]
        summary["variants"][variant] = {
            stage: {
                metric: sum(r[stage][metric] for r in mine) / len(mine)
                for metric in ("article_recall_at_10", "mrr_at_10")
            }
            for stage in STAGES
        }
        summary["variants"][variant]["status_counts"] = {
            s: sum(r["status"] == s for r in mine) for s in sorted({r["status"] for r in mine})
        }
    for left, right in PAIRS:
        summary["pairs"][f"{left}_minus_{right}"] = {
            stage: {
                metric: paired_bootstrap(
                    {r["query_id"]: r[stage][metric] for r in scored if r["system"] == left},
                    {r["query_id"]: r[stage][metric] for r in scored if r["system"] == right},
                )
                for metric in ("article_recall_at_10", "mrr_at_10")
            }
            for stage in STAGES
        }
    args.output.mkdir(parents=True, exist_ok=False)
    (args.output / "scored_queries.jsonl").write_text(
        "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in scored), encoding="utf-8"
    )
    (args.output / "summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return summary


if __name__ == "__main__":
    main()
