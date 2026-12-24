"""Hợp nhất và chấm hai shard retrieval-only theo danh sách câu đã khóa."""

import argparse
import gzip
import hashlib
import json
import tarfile
import tempfile
from pathlib import Path

SYSTEMS = ("B0", "C1")
METRICS = (
    "article_recall_pre_rerank@10",
    "article_recall_post_rerank@10",
    "mrr_pre_rerank@10",
    "mrr_post_rerank@10",
)
FILES = ("retrieval_results.jsonl", "retrieval_traces.jsonl.gz", "retrieval_scores.json")


def sha256(path):
    with Path(path).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def read_json(path):
    return json.loads(Path(path).read_bytes())


def read_evaluation_plan(path):
    path = Path(path)
    if tarfile.is_tarfile(path):
        with tarfile.open(path, "r:*") as archive:
            members = [
                item
                for item in archive.getmembers()
                if Path(item.name).name == "evaluation_plan_v30.json"
            ]
            if len(members) != 1:
                raise ValueError(f"{path}: evaluation_plan_v30.json không duy nhất")
            extracted = archive.extractfile(members[0])
            if extracted is None:
                raise ValueError(f"{path}: không thể đọc evaluation_plan_v30.json")
            raw = extracted.read()
    else:
        raw = path.read_bytes()
    return json.loads(raw), hashlib.sha256(raw).hexdigest()


def panel_queries(selection):
    return {
        "main": selection["main_execution_query_ids"],
        "history": selection["history_execution_query_ids"],
        "temporal": selection["temporal_execution_query_ids"],
    }


def validate_selection_coverage(selection_a, selection_b, query_counts):
    """各 panel の shard ID が、全件を重複なく分割することを確認する。"""
    for panel, expected_count in query_counts.items():
        ids_a, ids_b = selection_a.get(panel, []), selection_b.get(panel, [])
        if len(ids_a) != len(set(ids_a)) or len(ids_b) != len(set(ids_b)):
            raise ValueError(f"panel {panel} có query_id bị trùng trong shard")
        if set(ids_a) & set(ids_b):
            raise ValueError(f"panel {panel} có query_id bị trùng giữa hai shard")
        if len(ids_a) + len(ids_b) != expected_count:
            raise ValueError(f"panel {panel} thiếu hoặc thừa query_id so với full plan")


def _expected_keys(selection):
    return {
        (panel, system, query_id)
        for panel, query_ids in panel_queries(selection).items()
        for query_id in query_ids
        for system in SYSTEMS
    }


def _read_rows(path):
    with Path(path).open(encoding="utf-8") as stream:
        return [json.loads(line) for line in stream if line.strip()]


def _validate_result_row(row, expected, *, source):
    key = tuple(row.get(name) for name in ("panel", "system", "query_id"))
    if key not in expected:
        raise ValueError(f"{source}: có checkpoint ngoài selection {key}")
    if row.get("run_status") not in {"COMPLETED", "RUN_FAILURE"}:
        raise ValueError(f"{source}: run_status không hợp lệ tại {key}")
    if (
        row.get("execution_mode") != "RETRIEVAL_ONLY"
        or row.get("generation_evaluated") is not False
    ):
        raise ValueError(f"{source}: checkpoint không đúng retrieval-only tại {key}")
    return key


def _validate_result_rows(rows, expected, *, source):
    keyed = {}
    for row in rows:
        key = _validate_result_row(row, expected, source=source)
        if key in keyed:
            raise ValueError(f"{source}: checkpoint trùng {key}")
        keyed[key] = row
    missing = expected - keyed.keys()
    if missing:
        raise ValueError(f"{source}: thiếu {len(missing)} checkpoint đã khóa")
    return keyed


def _load_shard(results_dir, selection_path, plan_path, shard_id, full_plan, full_plan_sha):
    results_dir = Path(results_dir)
    selection = read_json(selection_path)
    plan, plan_sha = read_evaluation_plan(plan_path)
    if selection["shard_id"] != shard_id:
        raise ValueError(f"selection không phải shard {shard_id}")
    if selection["two_shard_plan"]["sha256"] != full_plan_sha:
        raise ValueError(f"shard {shard_id}: checksum two-shard plan sai")
    if selection["source_plan"]["sha256"] != full_plan["source_plan_sha256"]:
        raise ValueError(f"shard {shard_id}: checksum source plan sai")
    if plan.get("shard") != f"FULL_V30_{shard_id.upper()}":
        raise ValueError(f"plan không phải shard {shard_id}")
    if plan_sha != read_json(results_dir / "completion_receipt.json").get("plan_sha256"):
        raise ValueError(f"shard {shard_id}: checksum evaluation plan sai")
    expected_plan = full_plan["shards"][shard_id]
    if (
        selection["main_execution_query_ids"] != expected_plan["main_execution_query_ids"]
        or selection["include_supplementary"] != expected_plan["include_supplementary"]
        or selection["expected_native_calls"] != expected_plan["expected_native_calls"]
        or plan.get("main_execution_query_ids") != selection["main_execution_query_ids"]
        or plan.get("include_supplementary") != selection["include_supplementary"]
        or plan.get("expected_native_calls") != selection["expected_native_calls"]
    ):
        raise ValueError(f"shard {shard_id}: selection khác two-shard plan")
    query_ids = panel_queries(selection)
    plan_panels = plan.get("selection", {}).get("panels", {})
    if any(
        plan_panels.get(panel, {}).get("execution_query_ids", []) != ids
        for panel, ids in query_ids.items()
    ):
        raise ValueError(f"shard {shard_id}: panel query ID khác evaluation plan")
    expected_calls = 2 * sum(map(len, query_ids.values()))
    if expected_calls != selection["expected_native_calls"]:
        raise ValueError(f"shard {shard_id}: số call không khớp selection")
    if not selection["include_supplementary"] and (query_ids["history"] or query_ids["temporal"]):
        raise ValueError(f"shard {shard_id}: supplementary query bị ẩn khỏi plan")

    receipt = read_json(results_dir / "completion_receipt.json")
    retrieval_receipt = read_json(results_dir / "retrieval_receipt.json")
    if (
        receipt.get("status") != "RETRIEVAL_ONLY_DIAGNOSTIC_FINISHED"
        or receipt.get("execution_mode") != "RETRIEVAL_ONLY"
        or receipt.get("generation_evaluated") is not False
        or receipt.get("expected_native_calls") != expected_calls
        or receipt.get("completed", 0) + receipt.get("failed", 0) != expected_calls
    ):
        raise ValueError(f"shard {shard_id}: completion receipt không đạt")
    if retrieval_receipt != {
        key: value
        for key, value in receipt.items()
        if key not in {"status", "expected_native_calls"}
    }:
        raise ValueError(f"shard {shard_id}: receipt kết quả và completion receipt lệch nhau")
    hashes = {name: sha256(results_dir / name) for name in FILES}
    if hashes != receipt.get("outputs_sha256") or hashes["retrieval_results.jsonl"] != receipt.get(
        "results_sha256"
    ):
        raise ValueError(f"shard {shard_id}: checksum output sai")
    rows = _validate_result_rows(
        _read_rows(results_dir / FILES[0]), _expected_keys(selection), source=f"shard {shard_id}"
    )
    if len(rows) != expected_calls:
        raise ValueError(f"shard {shard_id}: số checkpoint không khớp")
    if (
        sum(row["run_status"] == "COMPLETED" for row in rows.values()) != receipt["completed"]
        or sum(row["run_status"] == "RUN_FAILURE" for row in rows.values()) != receipt["failed"]
    ):
        raise ValueError(f"shard {shard_id}: số checkpoint lỗi khác receipt")
    scores = read_json(results_dir / FILES[2])
    if (
        scores.get("generation_evaluated") is not False
        or scores.get("query_count") != len(query_ids["main"])
        or set(scores.get("systems", {})) != set(SYSTEMS)
    ):
        raise ValueError(f"shard {shard_id}: retrieval scores sai phạm vi")
    score_rows = {(row["system"], row["query_id"]): row for row in scores.get("per_query", [])}
    expected_score_keys = {(system, qid) for system in SYSTEMS for qid in query_ids["main"]}
    if (
        len(score_rows) != len(scores.get("per_query", []))
        or score_rows.keys() != expected_score_keys
    ):
        raise ValueError(f"shard {shard_id}: điểm main thiếu hoặc trùng")
    for (system, query_id), row in score_rows.items():
        if row.get("run_status") != rows[("main", system, query_id)]["run_status"]:
            raise ValueError(f"shard {shard_id}: status score/result lệch tại {system}/{query_id}")
    return selection, plan, receipt, rows, scores, hashes, results_dir / FILES[1]


def _iter_trace_rows(path):
    with gzip.open(path, "rt", encoding="utf-8") as stream:
        for line in stream:
            if line.strip():
                yield json.loads(line), line.encode("utf-8")


def _append_trace_rows(path, result_rows, output_stream, *, source):
    seen = set()
    for row, raw_line in _iter_trace_rows(path):
        key = _validate_result_row(row, result_rows, source=source)
        if key in seen:
            raise ValueError(f"{source}: checkpoint trace trùng {key}")
        if row.get("run_status") != result_rows[key].get("run_status"):
            raise ValueError(f"{source}: trạng thái trace/result lệch tại {key}")
        output_stream.write(raw_line)
        if not raw_line.endswith(b"\n"):
            output_stream.write(b"\n")
        seen.add(key)
    missing = result_rows.keys() - seen
    if missing:
        raise ValueError(f"{source}: thiếu {len(missing)} trace đã khóa")


def _aggregate_scores(score_sets, main_query_ids):
    per_query = [row for scores in score_sets for row in scores["per_query"]]
    keyed = {(row["system"], row["query_id"]): row for row in per_query}
    expected = {(system, query_id) for system in SYSTEMS for query_id in main_query_ids}
    if len(keyed) != len(per_query) or keyed.keys() != expected:
        raise ValueError("Điểm main sau hợp nhất thiếu hoặc trùng")
    for query_id in main_query_ids:
        if keyed[("B0", query_id)].get("gold_article_keys") != keyed[("C1", query_id)].get(
            "gold_article_keys"
        ):
            raise ValueError(f"Nhãn nguồn B0/C1 lệch tại {query_id}")
    scored_query_count = sum(
        bool(keyed[("B0", qid)].get("gold_article_keys")) for qid in main_query_ids
    )
    systems = {}
    for system in SYSTEMS:
        systems[system] = {}
        for metric in METRICS:
            values = [keyed[(system, qid)].get(metric) for qid in main_query_ids]
            defined = [value for value in values if value is not None]
            if len(defined) != scored_query_count:
                raise ValueError(f"Metric {system}/{metric} không khớp số câu có gold")
            systems[system][metric] = {
                "value": sum(defined) / len(defined) if defined else None,
                "denominator": len(defined),
            }
    return {
        "scope": "FULL_LOCKED_MAIN_COHORT",
        "query_count": len(main_query_ids),
        "definition": score_sets[0]["definition"],
        "generation_evaluated": False,
        "scored_query_count": scored_query_count,
        "systems": systems,
        "per_query": [keyed[key] for key in sorted(keyed)],
    }


def merge_shards(
    shard_a_dir,
    shard_b_dir,
    selection_a_path,
    selection_b_path,
    full_plan_path,
    output_dir,
    plan_a_path=None,
    plan_b_path=None,
):
    """驗證鎖定分片、receipt 與 checkpoint 後輸出完整合併結果。"""
    full_plan = read_json(full_plan_path)
    full_plan_sha = sha256(full_plan_path)
    if (
        full_plan.get("execution_mode") != "RETRIEVAL_ONLY"
        or full_plan.get("generation_evaluated") is not False
        or full_plan.get("merge_key") != ["panel", "system", "query_id"]
    ):
        raise ValueError("two-shard plan không khóa retrieval-only hoặc merge key")
    if plan_a_path is None or plan_b_path is None:
        raise ValueError("Cần evaluation plan của cả hai shard để xác minh lineage")
    a = _load_shard(shard_a_dir, selection_a_path, plan_a_path, "a", full_plan, full_plan_sha)
    b = _load_shard(shard_b_dir, selection_b_path, plan_b_path, "b", full_plan, full_plan_sha)
    sel_a, plan_a, receipt_a, rows_a, scores_a, hashes_a, trace_path_a = a
    sel_b, plan_b, receipt_b, rows_b, scores_b, hashes_b, trace_path_b = b
    if receipt_a["code_sha256"] != receipt_b["code_sha256"]:
        raise ValueError("Hai shard chạy evaluator code khác nhau")
    if plan_a.get("selection_sha256") != plan_b.get("selection_sha256"):
        raise ValueError("Hai shard dùng selection nguồn khác nhau")
    if plan_a.get("retrieval_scoring") != plan_b.get("retrieval_scoring"):
        raise ValueError("Hai shard dùng nhãn hoặc định nghĩa metric khác nhau")
    if scores_a.get("definition") != scores_b.get("definition"):
        raise ValueError("Hai shard dùng định nghĩa metric khác nhau")

    query_counts = full_plan["query_counts"]
    if full_plan["expected_native_calls"] != 2 * sum(query_counts.values()):
        raise ValueError("Full plan expected_native_calls không khớp số query đã khóa")
    validate_selection_coverage(panel_queries(sel_a), panel_queries(sel_b), query_counts)
    if len(rows_a) + len(rows_b) != full_plan["expected_native_calls"]:
        raise ValueError("Tổng checkpoint hai shard khác expected_native_calls")
    rows = {**rows_a, **rows_b}
    all_query_ids = {
        panel: sel_a["main_execution_query_ids"] + sel_b["main_execution_query_ids"]
        if panel == "main"
        else panel_queries(sel_a)[panel] + panel_queries(sel_b)[panel]
        for panel in query_counts
    }
    expected = {
        (panel, system, query_id)
        for panel, ids in all_query_ids.items()
        for system in SYSTEMS
        for query_id in ids
    }
    if rows.keys() != expected:
        raise ValueError("Tổng checkpoint sau hợp nhất thiếu hoặc ngoài full plan")
    scores = _aggregate_scores((scores_a, scores_b), all_query_ids["main"])

    output_dir = Path(output_dir)
    if output_dir.exists():
        raise FileExistsError(output_dir)
    output_dir.parent.mkdir(parents=True, exist_ok=True)
    order = sorted(rows)
    input_shards = {
        "a": {
            "notebook_id": "phctontrn/tlcn-retrieval-only-v30-shard-a",
            "plan_sha256": receipt_a["plan_sha256"],
            "code_sha256": receipt_a["code_sha256"],
            "expected_native_calls": receipt_a["expected_native_calls"],
            "completed": receipt_a["completed"],
            "failed": receipt_a["failed"],
            "outputs_sha256": hashes_a,
        },
        "b": {
            "notebook_id": "phctontrn/tlcn-retrieval-only-v30-shard-b",
            "plan_sha256": receipt_b["plan_sha256"],
            "code_sha256": receipt_b["code_sha256"],
            "expected_native_calls": receipt_b["expected_native_calls"],
            "completed": receipt_b["completed"],
            "failed": receipt_b["failed"],
            "outputs_sha256": hashes_b,
        },
    }
    receipt = {
        "status": "FULL_RETRIEVAL_ONLY_MERGED",
        "namespace": full_plan["namespace"],
        "execution_mode": "RETRIEVAL_ONLY",
        "generation_evaluated": False,
        "answer_metrics": "NOT_EVALUATED",
        "merge_key": full_plan["merge_key"],
        "expected_native_calls": full_plan["expected_native_calls"],
        "observed_native_calls": len(rows),
        "query_counts": query_counts,
        "shards": input_shards,
        "two_shard_plan_sha256": full_plan_sha,
        "source_plan_sha256": full_plan["source_plan_sha256"],
        "output_sha256": {},
    }
    with tempfile.TemporaryDirectory(prefix=f".{output_dir.name}.", dir=output_dir.parent) as temp:
        staged_dir = Path(temp)
        with (staged_dir / FILES[0]).open("x", encoding="utf-8") as stream:
            for key in order:
                stream.write(json.dumps(rows[key], ensure_ascii=False) + "\n")
        with (
            (staged_dir / FILES[1]).open("xb") as raw,
            gzip.GzipFile(filename="", mode="wb", fileobj=raw, mtime=0, compresslevel=1) as stream,
        ):
            _append_trace_rows(trace_path_a, rows_a, stream, source="trace shard a")
            _append_trace_rows(trace_path_b, rows_b, stream, source="trace shard b")
        (staged_dir / FILES[2]).write_text(
            json.dumps(scores, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        receipt["output_sha256"] = {name: sha256(staged_dir / name) for name in FILES}
        (staged_dir / "merge_receipt.json").write_text(
            json.dumps(receipt, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        if output_dir.exists():
            raise FileExistsError(output_dir)
        staged_dir.rename(output_dir)
    return receipt


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--shard-a", type=Path, required=True)
    parser.add_argument("--shard-b", type=Path, required=True)
    parser.add_argument("--selection-a", type=Path, required=True)
    parser.add_argument("--selection-b", type=Path, required=True)
    parser.add_argument("--plan-a", type=Path, required=True)
    parser.add_argument("--plan-b", type=Path, required=True)
    parser.add_argument("--full-plan", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    print(
        json.dumps(
            merge_shards(
                args.shard_a,
                args.shard_b,
                args.selection_a,
                args.selection_b,
                args.full_plan,
                args.output,
                args.plan_a,
                args.plan_b,
            ),
            ensure_ascii=False,
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
