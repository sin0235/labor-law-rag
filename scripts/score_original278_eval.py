"""Chấm cohort đã lọc từ 278 câu, giữ lỗi và mẫu số từng hợp đồng."""

from __future__ import annotations

import argparse
import gzip
import json
from collections import Counter, defaultdict
from pathlib import Path

from labor_law_rag.evaluation.source_temporal_scoring import score_temporal_decisions
from scripts.score_fair_native_eval import jsonl, score_rows, sha
from scripts.score_fair_temporal_eval import checked_outputs, retrieval_events

_COMMITMENT = (
    "worker_sha256",
    "stage3_receipt_sha256",
    "source_receipt_sha256",
    "preparation_receipt_sha256",
    "runtime_source_manifest_sha256",
    "original_execution_receipt_sha256",
    "selection_sha256",
    "content_extension_sha256",
    "alignment_sha256",
    "runtime",
)


def _checked_retrieval_rows(path, receipt, query_ids):
    """Kiểm toàn bộ checkpoint và trace cho đúng tập câu đã khóa."""
    path = Path(path)
    required_outputs = {
        f"{contract}/{name}"
        for contract in ("source_content", "normative")
        for name in ("retrieval_results.jsonl", "retrieval_traces.jsonl.gz")
    }
    if not required_outputs <= receipt["outputs_sha256"].keys():
        raise ValueError("Receipt thiếu checkpoint hoặc trace native")
    checked_outputs(path, receipt["outputs_sha256"])
    rows = []
    for contract in ("source_content", "normative"):
        members = jsonl(path / contract / "retrieval_results.jsonl")
        expected = {(contract, system, qid) for system in ("B0", "C1") for qid in query_ids}
        keys = [(r["panel"], r["system"], r["query_id"]) for r in members]
        if (
            len(keys) != len(set(keys))
            or set(keys) != expected
            or any(r["run_status"] not in {"COMPLETED", "RUN_FAILURE"} for r in members)
        ):
            raise ValueError("Thiếu, thừa hoặc trùng lượt trong hợp đồng")
        checkpoints = {(r["panel"], r["system"], r["query_id"]): r for r in members}
        traced = set()
        with gzip.open(path / contract / "retrieval_traces.jsonl.gz", "rt") as stream:
            for line in stream:
                trace = json.loads(line)
                key = trace["panel"], trace["system"], trace["query_id"]
                if (
                    key not in checkpoints
                    or key in traced
                    or trace["run_status"] != checkpoints[key]["run_status"]
                ):
                    raise ValueError("Trace trùng, thừa hoặc khác trạng thái checkpoint")
                if trace["run_status"] == "COMPLETED":
                    native = trace["result"]
                    if (
                        native.get("status") != checkpoints[key]["result"].get("status")
                        or len(native.get("fused_candidates", [])) > 100
                        or len(native.get("reranked_candidates", [])) > 100
                    ):
                        raise ValueError("Trace khác native status hoặc vượt B_pre=100")
                traced.add(key)
        if traced != expected:
            raise ValueError("Trace thiếu lượt so với checkpoint")
        rows.extend(members)
    failed = sum(r["run_status"] == "RUN_FAILURE" for r in rows)
    if (
        receipt["expected_calls"] != len(rows)
        or receipt["failed"] != failed
        or receipt["completed"] != len(rows) - failed
    ):
        raise ValueError("Bộ đếm receipt khác toàn bộ checkpoint")
    return rows


def load_shard(path, selection, commitment):
    """Không ghép code, corpus, query list hoặc phiên bản C1 khác mẫu đã chạy."""
    path = Path(path)
    receipt = json.loads((path / "completion_receipt.json").read_bytes())
    mode = receipt["selection"]
    if (
        mode not in selection["shards"]
        or receipt["status"] != "RETRIEVAL_SELECTION_FINISHED"
        or receipt["query_ids"] != selection["shards"][mode]
        or any(receipt.get(k) != commitment[k] for k in _COMMITMENT)
    ):
        raise ValueError("Shard khác query/code/runtime của mẫu đã khóa")
    providers = selection.get("shard_providers", {})
    if providers and receipt.get("execution_provider") != providers.get(mode):
        raise ValueError("Shard khác provider đã khóa")
    return mode, _checked_retrieval_rows(path, receipt, selection["shards"][mode])


def validate_execution_selection(selection):
    """Chia thực thi không được làm mất hoặc lặp câu của cohort đã khóa."""
    shards = selection["shards"]
    members = [qid for ids in shards.values() for qid in ids]
    full = selection["full_query_ids"]
    if (
        not shards
        or any(not ids for ids in shards.values())
        or len(members) != len(set(members))
        or len(full) != len(set(full))
        or set(members) != set(full)
    ):
        raise ValueError("Shard làm thiếu hoặc trùng query của cohort")
    providers = selection.get("shard_providers", {})
    if providers and (
        set(providers) != set(shards) or not set(providers.values()) <= {"kaggle", "colab"}
    ):
        raise ValueError("Provider không phủ đúng các shard")
    return set(shards)


def load_colab_sample(path, gate_path, selection, commitment):
    """Colab phải kiểm đúng retrieval runtime; không gán thành QA có generation."""
    path, gate_path = Path(path), Path(gate_path)
    receipt = json.loads((path / "completion_receipt.json").read_bytes())
    gate = json.loads(gate_path.read_bytes())
    if (
        receipt["status"] != "RETRIEVAL_SAMPLE_FINISHED"
        or receipt["failed"] != 0
        or receipt.get("execution_provider") != "colab"
        or receipt.get("generation_evaluated") is not False
        or receipt["query_ids"] != selection["sample_query_ids"]
        or any(receipt.get(k) != commitment[k] for k in _COMMITMENT)
        or "resume_provenance" in receipt
        or gate["status"] != "PASSED"
        or gate.get("scope") != "TECHNICAL_RETRIEVAL_ONLY_COLAB_NOT_GENERATION_QA"
        or gate["sample_completion_receipt_sha256"] != sha(path / "completion_receipt.json")
        or gate["scorer_sha256"] != sha(Path(__file__))
    ):
        raise ValueError("Colab chưa có mẫu retrieval đúng input/code/runtime")
    return _checked_retrieval_rows(path, receipt, selection["sample_query_ids"])


def score_panels(rows, selection, ledger, old_labels, projection):
    """Giữ metric Điều cũ riêng; projection gold nguồn không phải gold hiệu lực."""
    old = {r["query_id"]: r["source_article_keys"] for r in old_labels}
    grounded = {r["query_id"]: r["article_keys"] for r in projection}
    families = {r["query_id"]: r["split_family_id"] for r in ledger}
    reports, details = {}, {}
    for contract in ("source_content", "normative"):
        members = [r for r in rows if r["panel"] == contract]
        reports[contract] = {}
        for panel, ids in selection["panels"].items():
            reports[contract][panel] = {"queries": len(ids), "gold_views": {}}
            for name, labels in (
                ("original_source_articles", old),
                ("grounded_article_union_diagnostic", grounded),
            ):
                scored_ids = [qid for qid in ids if labels.get(qid)]
                if not scored_ids:
                    continue
                groups = defaultdict(list)
                for qid in scored_ids:
                    groups[families[qid]].append(qid)
                scored_set = set(scored_ids)
                selected = [r for r in members if r["query_id"] in scored_set]
                summary, scores = score_rows(
                    selected,
                    [{"query_id": qid, "relevant_articles": labels[qid]} for qid in scored_ids],
                    [{"query_ids": values} for values in groups.values()],
                )
                summary["queries_without_article_gold_kept_in_audit"] = len(ids) - len(scored_ids)
                summary["family_count"] = len(groups)
                reports[contract][panel]["gold_views"][name] = summary
                details[f"{contract}/{panel}/{name}"] = scores
            reports[contract][panel]["status_counts"] = {
                system: dict(
                    Counter(
                        r.get("result", {}).get("status", r["run_status"])
                        for r in members
                        if r["query_id"] in set(ids) and r["system"] == system
                    )
                )
                for system in ("B0", "C1")
            }
    return reports, details


def load_direct_full_commitment(release, execution_path, instruction_path, run):
    """Bỏ gate mẫu theo chỉ dẫn đã ghi, vẫn khóa input và runtime thực thi."""
    release, run = Path(release), Path(run)
    instruction = json.loads(Path(instruction_path).read_bytes())
    inputs = json.loads(Path(execution_path).read_bytes())
    receipt = json.loads((run / "completion_receipt.json").read_bytes())
    if (
        instruction.get("status") != "DIRECT_FULL_RETRIEVAL_USER_REQUESTED"
        or instruction.get("scope") != "RETRIEVAL_GRAPH_EVIDENCE_CONTEXT_NO_LLM_GENERATION"
        or instruction.get("sample_gate_required") is not False
        or instruction.get("sample_gate_passed") is not False
        or instruction.get("generation_evaluated") is not False
        or instruction["direct_full_scorer_sha256"] != sha(Path(__file__))
        or instruction["worker_sha256"] != inputs["worker_sha256"]
        or sha(release / "original_worker.py") != inputs["worker_sha256"]
        or instruction["selection_sha256"] != sha(release / "selection.json")
        or instruction["execution_receipt_sha256"] != sha(execution_path)
    ):
        raise ValueError("Chỉ dẫn full retrieval không khớp input đã khóa")
    expected = {
        "worker_sha256": inputs["worker_sha256"],
        "stage3_receipt_sha256": instruction["expected_stage3_receipt_sha256"],
        "source_receipt_sha256": inputs["source_inputs_receipt_sha256"],
        "preparation_receipt_sha256": inputs["source_gold_preparation_receipt_sha256"],
        "runtime_source_manifest_sha256": inputs["runtime_base_manifest_sha256"],
        "original_execution_receipt_sha256": sha(execution_path),
        "selection_sha256": sha(release / "selection.json"),
        "content_extension_sha256": {
            k: v for k, v in inputs["files_sha256"].items() if k.startswith("src/")
        },
        "runtime": instruction["expected_runtime"],
    }
    if (
        any(receipt.get(k) != value for k, value in expected.items())
        or receipt.get("execution_mode") != "RETRIEVAL_ONLY"
        or receipt.get("generation_evaluated") is not False
        or "resume_provenance" in receipt
        or not receipt.get("alignment_sha256")
    ):
        raise ValueError("Full retrieval khác worker/input/runtime đã khóa hoặc có generation")
    for panel, digest in receipt["alignment_sha256"].items():
        if (
            panel not in {"main", "temporal"}
            or sha(run / "alignment" / (panel + "_alignment.json")) != digest
        ):
            raise ValueError("Alignment khác receipt full retrieval")
    return receipt


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--release", type=Path, required=True)
    parser.add_argument("--audit", type=Path, required=True)
    parser.add_argument("--source-labels", type=Path, required=True)
    parser.add_argument("--execution-receipt", type=Path, required=True)
    parser.add_argument("--gold-labels", type=Path, required=True)
    parser.add_argument("--sample", type=Path)
    parser.add_argument("--sample-gate", type=Path)
    parser.add_argument("--direct-full-instruction", type=Path)
    parser.add_argument("--runs", type=Path, nargs="+", required=True)
    parser.add_argument("--colab-sample", type=Path)
    parser.add_argument("--colab-sample-gate", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    selection = json.loads((args.release / "selection.json").read_bytes())
    expected_shards = validate_execution_selection(selection)
    input_receipt = json.loads(args.execution_receipt.read_bytes())
    if (
        sha(args.release / "selection.json")
        != input_receipt["files_sha256"]["original278/selection.json"]
    ):
        raise ValueError("Selection khác input precommit")
    if args.direct_full_instruction is not None:
        if any(
            p is not None
            for p in (args.sample, args.sample_gate, args.colab_sample, args.colab_sample_gate)
        ):
            raise ValueError("Full không mẫu không được khai báo gate mẫu")
        sample = load_direct_full_commitment(
            args.release,
            args.execution_receipt,
            args.direct_full_instruction,
            args.runs[0],
        )
    else:
        if args.sample is None or args.sample_gate is None:
            raise ValueError("Thiếu mẫu hoặc chỉ dẫn full retrieval không mẫu")
        sample = json.loads((args.sample / "completion_receipt.json").read_bytes())
        gate = json.loads(args.sample_gate.read_bytes())
        if (
            sample["status"] != "SAMPLE_FINISHED"
            or sample["failed"] != 0
            or gate["status"] != "PASSED"
            or gate["scorer_sha256"] != sha(Path(__file__))
            or gate["sample_completion_receipt_sha256"]
            != sha(args.sample / "completion_receipt.json")
            or sample["selection_sha256"] != sha(args.release / "selection.json")
            or sample["original_execution_receipt_sha256"] != sha(args.execution_receipt)
        ):
            raise ValueError("Chưa có mẫu end-to-end đã kiểm đúng phiên bản")
        checked_outputs(args.sample, sample["outputs_sha256"])
    if (
        args.direct_full_instruction is None
        and "colab" in selection.get("shard_providers", {}).values()
    ):
        if args.colab_sample is None or args.colab_sample_gate is None:
            raise ValueError("Thiếu mẫu retrieval Colab trước khi ghép shard")
        load_colab_sample(args.colab_sample, args.colab_sample_gate, selection, sample)
    loaded = [load_shard(path, selection, sample) for path in args.runs]
    if args.direct_full_instruction is not None:
        for path in args.runs:
            load_direct_full_commitment(
                args.release, args.execution_receipt, args.direct_full_instruction, path
            )
    if len(loaded) != len(expected_shards) or {mode for mode, _rows in loaded} != expected_shards:
        raise ValueError("Phải có đủ mọi shard khác nhau đã khóa")
    ledger = jsonl(args.audit / "scope_ledger.jsonl")
    audit = json.loads((args.audit / "audit_selection.json").read_bytes())
    if (
        sha(args.audit / "scope_ledger.jsonl") != audit["hashes"]["scope_ledger"]
        or sha(args.source_labels.with_name("manifest.json")) != audit["hashes"]["source_manifest"]
        or sha(args.source_labels)
        != json.loads(args.source_labels.with_name("manifest.json").read_bytes())["files_sha256"][
            "labels.jsonl"
        ]
        or sha(args.audit / "audit_selection.json")
        != input_receipt["source_scope_selection_sha256"]
        or len(ledger) != selection["origin_audit_count"]
        or not set(selection["full_query_ids"]) <= {r["query_id"] for r in ledger}
    ):
        raise ValueError("Ledger hoặc gold nguồn khác scope đã khóa")
    projection_receipt = json.loads((args.audit / "grounded_projection_receipt.json").read_bytes())
    if (
        sha(args.audit / "grounded_article_projection.jsonl")
        != projection_receipt["projection_sha256"]
    ):
        raise ValueError("Projection khác nguồn đã khóa")
    rows = [r for _mode, members in loaded for r in members]
    reports, details = score_panels(
        rows,
        selection,
        ledger,
        jsonl(args.source_labels),
        jsonl(args.audit / "grounded_article_projection.jsonl"),
    )
    # Gold nguồn được chọn nguyên record, không lấy thời điểm gold làm input truy hồi.
    if sha(args.gold_labels) != projection_receipt["source_gold_labels_sha256"]:
        raise ValueError("Gold thời gian khác annotation nguồn đã khóa")
    labels = [
        r for r in jsonl(args.gold_labels) if r["query_id"] in set(selection["full_query_ids"])
    ]
    checked_ids = {
        r["query_id"] for r in labels if any(i["temporal_applicability_gold"] for i in r["issues"])
    }
    events = {}
    for path in args.runs:
        with gzip.open(path / "normative/retrieval_traces.jsonl.gz", "rt") as stream:
            for line in stream:
                trace = json.loads(line)
                if trace["query_id"] in checked_ids:
                    events[trace["system"], trace["query_id"]] = retrieval_events(trace)
    alignment_path = args.runs[0] / "alignment/main_alignment.json"
    if sha(alignment_path) != sample["alignment_sha256"]["main"]:
        raise ValueError("Alignment thời gian khác mẫu đã khóa")
    temporal = score_temporal_decisions(
        labels,
        [r for r in rows if r["panel"] == "normative"],
        events,
        json.loads(alignment_path.read_bytes()),
    )
    expected_checks = sum(
        len(i["temporal_applicability_gold"]) for r in labels for i in r["issues"]
    )
    if temporal["gold_decision_count"] != expected_checks:
        raise ValueError("Scorer thời gian làm thay đổi mẫu số gold")
    args.output.mkdir(parents=True, exist_ok=False)
    summary = {
        "status": "FILTERED_COHORT_PAIRED_RETRIEVAL_SCORED",
        "native_calls": len(rows),
        "original_audit_queries": selection["origin_audit_count"],
        "executed_queries": selection["execution_query_count"],
        "panels": reports,
        "generation_full_batch_evaluated": False,
        "content_scores_are_normative_accuracy": False,
        "source_grounded_union_is_complete_evidence_or_temporal_accuracy": False,
        "temporal_decisions": temporal,
        "selection_sha256": sha(args.release / "selection.json"),
        "sample_gate_sha256": sha(args.sample_gate) if args.sample_gate is not None else None,
        "pre_inference_sample_gate_passed": args.direct_full_instruction is None,
        "direct_full_instruction_sha256": (
            sha(args.direct_full_instruction) if args.direct_full_instruction is not None else None
        ),
        "scorer_sha256": sha(Path(__file__)),
        "shard_receipt_sha256": [sha(p / "completion_receipt.json") for p in args.runs],
        "execution_providers": selection.get("shard_providers", {}),
        "execution_hardware_by_shard": {
            json.loads((path / "completion_receipt.json").read_bytes())["selection"]: json.loads(
                (path / "completion_receipt.json").read_bytes()
            ).get("execution_hardware")
            for path in args.runs
        },
        "colab_retrieval_sample_gate_sha256": (
            sha(args.colab_sample_gate) if args.colab_sample_gate is not None else None
        ),
    }
    (args.output / "summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2) + "\n"
    )
    (args.output / "scored_queries.json").write_text(
        json.dumps(details, ensure_ascii=False, indent=2) + "\n"
    )
    print(json.dumps({"status": summary["status"], "native_calls": len(rows)}, ensure_ascii=False))


if __name__ == "__main__":
    main()
