"""Kiểm đủ shard và chấm cùng gold nguồn; câu lỗi vẫn ở trong mẫu số."""

from __future__ import annotations

import argparse
import hashlib
import json
import random
from pathlib import Path
from statistics import mean

from labor_law_rag.evaluation.scoring import _retrieval_scores


def sha(path):
    with Path(path).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def jsonl(path):
    return [json.loads(line) for line in Path(path).read_text().splitlines()]


def variant_of(row):
    """Run cũ không có `variant`; khi đó tên variant chính là system."""
    return row.get("variant", row["system"])


def load_run(directory, release, runtime_input):
    """Đối chiếu receipt, checkpoint và trace với input đã khóa trước inference."""
    directory, release = Path(directory), Path(release)
    manifest = json.loads((release / "manifest.json").read_bytes())
    selection = json.loads((release / "selection.json").read_bytes())
    receipt = json.loads((directory / "completion_receipt.json").read_bytes())
    mode = receipt["selection"]
    ids = selection["sample_query_ids"] if mode == "sample" else selection["shards"][mode]
    if (
        receipt["status"] != "FINISHED"
        or receipt["query_ids"] != ids
        or receipt["release_manifest_sha256"] != sha(release / "manifest.json")
        or receipt["index_manifest_sha256"] != manifest["index_manifest_sha256"]
        or receipt["worker_code_sha256"] != runtime_input["worker_code_sha256"]
        or receipt["release_manifest_sha256"] != runtime_input["release_manifest_sha256"]
    ):
        raise ValueError("Run khác release/runtime đã khóa")
    for name, expected in receipt["output_sha256"].items():
        if Path(name).name != name or sha(directory / name) != expected:
            raise ValueError("Output khác checksum trong receipt")
    rows, traces = (
        jsonl(directory / name) for name in ("retrieval_results.jsonl", "retrieval_traces.jsonl")
    )
    variants = receipt.get("variants", ["B0", "C1"])
    expected = {("native_content", variant, qid) for variant in variants for qid in ids}
    key = lambda row: (row["panel"], variant_of(row), row["query_id"])
    if (
        len(rows) != len(expected)
        or {key(row) for row in rows} != expected
        or len(traces) != len(expected)
        or {key(row) for row in traces} != expected
        or receipt["expected_calls"] != len(expected)
    ):
        raise ValueError("Checkpoint/trace thiếu, thừa hoặc trùng")
    by_key = {key(row): row for row in traces}
    for row in rows:
        trace = by_key[key(row)]
        if row["run_status"] != trace["run_status"] or row["retrieval"] != trace["retrieval"]:
            raise ValueError("Trace và checkpoint không khớp")
        if row["run_status"] == "COMPLETED":
            details = trace["details"]
            context = details["context_selection"]
            if (
                len(details["fused_candidates"]) > 100
                or not 0 <= context["token_count"] <= context["token_budget"] == 4096
                or not isinstance(details["graph"]["edges_examined"], int)
            ):
                raise ValueError("Trace vượt budget hoặc thiếu graph/context")
        elif row["run_status"] != "RUN_FAILURE":
            raise ValueError("Trạng thái checkpoint không hợp lệ")
    failed = sum(row["run_status"] == "RUN_FAILURE" for row in rows)
    if receipt["failed"] != failed or receipt["completed"] != len(rows) - failed:
        raise ValueError("Bộ đếm receipt không khớp checkpoint")
    return receipt, rows


def score_rows(rows, labels, families, *, variants=("B0", "C1"), pairs=None):
    """Dùng metric hiện hành, bổ sung macro family và CI ghép cặp theo family.

    `pairs=None` giữ dạng đầu ra cũ (chỉ C1 trừ B0); truyền `pairs` để so nhiều cặp variant.
    """
    named_pairs = pairs if pairs is not None else (("C1", "B0"),)
    if not all(len(pair) == 2 and set(pair) <= set(variants) for pair in named_pairs):
        raise ValueError("Mỗi cặp phải gồm hai variant có trong danh sách chạy")
    gold = {row["query_id"]: row["relevant_articles"] for row in labels}
    lookup = {(variant_of(row), row["query_id"]): row for row in rows}
    expected = {(variant, qid) for variant in variants for qid in gold}
    if len(rows) != len(expected) or set(lookup) != expected:
        raise ValueError("Phải có đủ mọi variant cho toàn bộ gold, không trùng")
    grouped = [group["query_ids"] for group in families]
    members = [qid for group in grouped for qid in group]
    if len(members) != len(set(members)) or set(members) != set(gold):
        raise ValueError("Family không phủ đúng gold")
    scored = []
    for (system, qid), row in sorted(lookup.items()):
        item = {"system": system, "query_id": qid, "run_status": row["run_status"]}
        for stage in ("pre_rerank", "post_rerank"):
            checkpoint = row["retrieval"][stage] if row["run_status"] == "COMPLETED" else []
            recall, mrr = _retrieval_scores(checkpoint, {("mapped", key) for key in gold[qid]})
            item[stage] = {"article_recall_at_10": recall, "mrr_at_10": mrr}
        scored.append(item)
    indexed = {(row["system"], row["query_id"]): row for row in scored}
    metrics, deltas = {}, {}
    for stage in ("pre_rerank", "post_rerank"):
        metrics[stage], deltas[stage] = {}, {}
        for metric in ("article_recall_at_10", "mrr_at_10"):
            values = {
                system: {qid: indexed[system, qid][stage][metric] for qid in gold}
                for system in variants
            }
            metrics[stage][metric] = {
                system: {
                    "query_macro": mean(scores.values()),
                    "family_macro": mean(mean(scores[qid] for qid in group) for group in grouped),
                }
                for system, scores in values.items()
            }
            per_pair = {}
            for left, right in named_pairs:
                diffs = [
                    [values[left][qid] - values[right][qid] for qid in group] for group in grouped
                ]
                rng = random.Random(42)
                draws = []
                for _ in range(5000):
                    chosen = rng.choices(diffs, k=len(diffs))
                    draws.append(sum(map(sum, chosen)) / sum(map(len, chosen)))
                draws.sort()
                per_pair[f"{left.lower()}_minus_{right.lower()}"] = (
                    mean(value for group in diffs for value in group),
                    [draws[124], draws[4874]],
                )
            if pairs is None:
                ((name, (delta, interval)),) = per_pair.items()
                deltas[stage][metric] = {name: delta, "paired_family_bootstrap_ci95": interval}
            else:
                deltas[stage][metric] = {
                    name: {"delta": delta, "paired_family_bootstrap_ci95": interval}
                    for name, (delta, interval) in per_pair.items()
                }
    return {
        "query_count": len(gold),
        "family_count": len(grouped),
        "metrics": metrics,
        "paired_deltas": deltas,
        "run_failures": {
            variant: sum(
                variant_of(row) == variant and row["run_status"] == "RUN_FAILURE" for row in rows
            )
            for variant in variants
        },
    }, scored


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--release", type=Path, required=True)
    parser.add_argument("--runtime-input", type=Path, required=True)
    parser.add_argument("--runs", type=Path, nargs=2, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument(
        "--pairs", help="Cặp trái:phải cách nhau bằng dấu phẩy, ví dụ C1:B0,C1:C1_NOGRAPH"
    )
    args = parser.parse_args()
    manifest = json.loads((args.release / "manifest.json").read_bytes())
    for name, expected in manifest["files_sha256"].items():
        if sha(args.release / name) != expected:
            raise ValueError("Release bị thay đổi")
    runtime = json.loads(args.runtime_input.read_bytes())
    loaded = [load_run(path, args.release, runtime) for path in args.runs]
    if {receipt["selection"] for receipt, _ in loaded} != {"a", "b"} or loaded[0][0][
        "runtime"
    ] != loaded[1][0]["runtime"]:
        raise ValueError("Phải đủ hai shard cùng runtime")
    variants = loaded[0][0].get("variants", ["B0", "C1"])
    if loaded[1][0].get("variants", ["B0", "C1"]) != variants:
        raise ValueError("Hai shard phải chạy cùng danh sách variant")
    pairs = [tuple(item.split(":")) for item in args.pairs.split(",")] if args.pairs else None
    summary, rows = score_rows(
        [row for _, shard in loaded for row in shard],
        jsonl(args.release / "labels.jsonl"),
        jsonl(args.release / "families.jsonl"),
        variants=tuple(variants),
        pairs=pairs,
    )
    summary.update(
        task_mode="SNAPSHOT_QA",
        system_variants=["C1-Snapshot" if v == "C1" else v for v in variants],
        independent_holdout_certified=False,
        normative_temporal_gold=False,
        release_manifest_sha256=sha(args.release / "manifest.json"),
        runtime_input_sha256=sha(args.runtime_input),
        scorer_sha256=sha(__file__),
    )
    args.output.mkdir(parents=True, exist_ok=False)
    (args.output / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2))
    (args.output / "scored_queries.jsonl").write_text(
        "".join(json.dumps(row) + "\n" for row in rows)
    )
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
