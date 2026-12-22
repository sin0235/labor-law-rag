"""Chấm hai shard normative cùng phiên bản; giữ lỗi và tách phạm vi đã khóa."""

from __future__ import annotations

import argparse
import gzip
import json
from pathlib import Path

from labor_law_rag.evaluation.source_temporal_scoring import score_temporal_decisions
from scripts.score_fair_native_eval import jsonl, score_rows, sha


def retrieval_events(trace):
    """Chiếu nguyên giá trị native; không giả thành log generation hay suy nhãn thiếu."""
    if trace["run_status"] != "COMPLETED":
        return []
    result = trace["result"]
    origin = "DIRECT_NATIVE_RETRIEVAL_OUTPUT_PROJECTION_NOT_GENERATION"
    events = [
        {"stage": "QUERY_PLAN", "query_plan": result.get("query_plan"), "trace_origin": origin}
    ]
    if result.get("eligibility") is not None:
        events.append(
            {
                "stage": "ELIGIBILITY",
                "eligibility": result["eligibility"],
                "applicability": result.get("applicability"),
                "trace_origin": origin,
            }
        )
    return events


def checked_outputs(directory, hashes):
    for name, expected in hashes.items():
        path = Path(name)
        if (
            path.is_absolute()
            or ".." in path.parts
            or (directory / path).is_symlink()
            or sha(directory / path) != expected
        ):
            raise ValueError("Output khác receipt hoặc path không an toàn")


def load_run(directory, selection, expected_commitment):
    """Receipt input và toàn bộ output phải khớp trước khi đọc metric."""
    directory = Path(directory)
    receipt = json.loads((directory / "completion_receipt.json").read_bytes())
    mode = receipt["selection"]
    if mode not in {"a", "b"} or receipt["query_ids"] != selection["shards"][mode]:
        raise ValueError("Run khác shard đã khóa")
    if (
        receipt["status"] != "RETRIEVAL_SELECTION_FINISHED"
        or receipt["execution_mode"] != "RETRIEVAL_ONLY"
        or any(receipt.get(k) != v for k, v in expected_commitment.items())
    ):
        raise ValueError("Run khác runtime/gold của mẫu end-to-end")
    checked_outputs(directory, receipt["outputs_sha256"])
    export = json.loads((directory / "alignment_export_receipt.json").read_bytes())
    if export["completion_receipt_sha256"] != sha(directory / "completion_receipt.json"):
        raise ValueError("Alignment export khác run")
    checked_outputs(directory, export["files_sha256"])
    for panel, expected in receipt["alignment_sha256"].items():
        if sha(directory / "alignment" / (panel + "_alignment.json")) != expected:
            raise ValueError("Alignment khác producer đã khóa")
    rows = jsonl(directory / "retrieval_results.jsonl")
    with gzip.open(directory / "retrieval_traces.jsonl.gz", "rt") as stream:
        traces = [json.loads(line) for line in stream]
    expected = {("main", system, qid) for system in ("B0", "C1") for qid in receipt["query_ids"]}
    key = lambda row: (row["panel"], row["system"], row["query_id"])
    if (
        len(rows) != len(expected)
        or {key(r) for r in rows} != expected
        or len(traces) != len(expected)
        or {key(r) for r in traces} != expected
        or receipt["expected_calls"] != len(expected)
    ):
        raise ValueError("Checkpoint/trace thiếu, trùng hoặc ngoài selection")
    indexed = {key(r): r for r in traces}
    for row in rows:
        if (
            row["run_status"] not in {"COMPLETED", "RUN_FAILURE"}
            or row["run_status"] != indexed[key(row)]["run_status"]
        ):
            raise ValueError("Checkpoint và trace khác trạng thái")
    failed = sum(r["run_status"] == "RUN_FAILURE" for r in rows)
    if receipt["failed"] != failed or receipt["completed"] != len(rows) - failed:
        raise ValueError("Bộ đếm receipt khác checkpoint")
    return receipt, rows, traces


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--release", type=Path, required=True)
    parser.add_argument("--scope-ledger", type=Path, required=True)
    parser.add_argument("--article-labels", type=Path, required=True)
    parser.add_argument("--gold-labels", type=Path, required=True)
    parser.add_argument("--sample-commitment", type=Path, required=True)
    parser.add_argument("--runs", type=Path, nargs=2, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    release = json.loads((args.release / "manifest.json").read_bytes())
    checked_outputs(args.release, release["files_sha256"])
    selection = json.loads((args.release / "selection.json").read_bytes())
    sample = json.loads(args.sample_commitment.read_bytes())
    fields = (
        "worker_sha256",
        "stage3_receipt_sha256",
        "source_receipt_sha256",
        "preparation_receipt_sha256",
        "runtime_source_manifest_sha256",
        "primary_article_labels_sha256",
        "scope_ledger_sha256",
        "alignment_sha256",
        "runtime",
    )
    commitment = {k: sample[k] for k in fields}
    if (
        sha(args.scope_ledger) != commitment["scope_ledger_sha256"]
        or sha(args.article_labels) != commitment["primary_article_labels_sha256"]
    ):
        raise ValueError("Gold projection/phạm vi khác input trước inference")
    loaded = [load_run(p, selection, commitment) for p in args.runs]
    if {r[0]["selection"] for r in loaded} != {"a", "b"}:
        raise ValueError("Phải đủ hai shard khác nhau")
    rows = [row for _, members, _ in loaded for row in members]
    traces = [row for _, _, members in loaded for row in members]
    if len(rows) != 2 * len(selection["full_query_ids"]):
        raise ValueError("Số lượt khác selection")
    ledger = json.loads(args.scope_ledger.read_bytes())
    article_labels = jsonl(args.article_labels)
    gold_labels = jsonl(args.gold_labels)
    gold_manifest = args.gold_labels.parent / "manifest.json"
    if (
        sha(gold_manifest) != release["gold_manifest_sha256"]
        or sha(args.gold_labels)
        != json.loads(gold_manifest.read_bytes())["files_sha256"]["labels.jsonl"]
    ):
        raise ValueError("Gold khác annotation nguồn đã khóa")
    expected_ids = set(selection["full_query_ids"])
    records = ledger["records"]
    if (
        len(records) != len(expected_ids)
        or {r["query_id"] for r in records} != expected_ids
        or {r["panel"] for r in records} != {"CORE_TEMPORAL", "AUX_SCOPE_OR_CAPABILITY"}
        or len(article_labels) != len(expected_ids)
        or {r["query_id"] for r in article_labels} != expected_ids
    ):
        raise ValueError("Ledger/gold projection không phủ đúng selection")
    families = jsonl(args.release / "families.jsonl")
    alignment = json.loads((args.runs[0] / "alignment/main_alignment.json").read_bytes())
    events = {(r["system"], r["query_id"]): retrieval_events(r) for r in traces}
    panels, details = {}, {}
    for panel in ("CORE_TEMPORAL", "AUX_SCOPE_OR_CAPABILITY"):
        ids = {r["query_id"] for r in ledger["records"] if r["panel"] == panel}
        labels = [
            {"query_id": r["query_id"], "relevant_articles": r["source_article_keys"]}
            for r in article_labels
            if r["query_id"] in ids
        ]
        subset = [r for r in rows if r["query_id"] in ids]
        groups = [
            {**r, "query_ids": [qid for qid in r["query_ids"] if qid in ids]}
            for r in families
            if set(r["query_ids"]) & ids
        ]
        ir, per_query = score_rows(subset, labels, groups)
        temporal = score_temporal_decisions(
            [r for r in gold_labels if r["query_id"] in ids], subset, events, alignment
        )
        if temporal["gold_decision_count"] != sum(
            ledger["temporal_assertion_counts"][panel].values()
        ):
            raise ValueError("Không được làm giảm mẫu số nhận định thời gian")
        panels[panel] = {"retrieval": ir, "temporal": temporal}
        details[panel] = per_query
    summary = {
        "namespace": "expand",
        "scope": "DEVELOPMENT_PAIRED_EVALUATION_NOT_INDEPENDENT_HOLDOUT",
        "generation_evaluated": False,
        "query_count": len(selection["full_query_ids"]),
        "retrieval_gold_policy": "ALL_SOURCE_EVIDENCE_ROLES_INCLUDING_HISTORICAL_BACKGROUND",
        "temporal_trace_origin": "DIRECT_NATIVE_RETRIEVAL_OUTPUT_PROJECTION_NOT_GENERATION",
        "commitment": commitment,
        "panels": panels,
        "gold_labels_sha256": sha(args.gold_labels),
        "scorer_sha256": sha(__file__),
    }
    args.output.mkdir(parents=True, exist_ok=False)
    for name, value in (("summary.json", summary), ("retrieval_per_query.json", details)):
        (args.output / name).write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps({p: v["retrieval"]["metrics"] for p, v in panels.items()}, indent=2))


if __name__ == "__main__":
    main()
