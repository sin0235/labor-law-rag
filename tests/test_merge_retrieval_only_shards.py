import gzip
import hashlib
import json

import pytest

from scripts.evaluation.merge_retrieval_only_shards import _iter_trace_rows, merge_shards


def _sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _write_json(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False))


def _write_shard(path, selection, panel_queries, main_scores, plan_sha, failed=()):
    path.mkdir(parents=True)
    rows, traces = [], []
    for panel, query_ids in panel_queries.items():
        for query_id in query_ids:
            for system in ("B0", "C1"):
                status = "RUN_FAILURE" if (system, query_id) in failed else "COMPLETED"
                row = {
                    "panel": panel,
                    "system": system,
                    "query_id": query_id,
                    "run_status": status,
                    "execution_mode": "RETRIEVAL_ONLY",
                    "generation_evaluated": False,
                    "retrieval": {"post_rerank": []},
                }
                rows.append(row)
                traces.append(row)
    results = path / "retrieval_results.jsonl"
    results.write_text("".join(json.dumps(row) + "\n" for row in rows))
    trace_path = path / "retrieval_traces.jsonl.gz"
    with gzip.open(trace_path, "wt", encoding="utf-8") as stream:
        stream.writelines(json.dumps(row) + "\n" for row in traces)
    score_path = path / "retrieval_scores.json"
    _write_json(
        score_path,
        {
            "scope": "DEVELOPMENT_SAMPLE_NOT_FULL_BENCHMARK",
            "query_count": len(selection["main_execution_query_ids"]),
            "definition": "SOURCE_ARTICLE_MACRO_RECALL_TOP10_DISTINCT_ARTICLES",
            "generation_evaluated": False,
            "systems": {"B0": {}, "C1": {}},
            "per_query": main_scores,
        },
    )
    hashes = {
        name: _sha(path / name)
        for name in (
            "retrieval_results.jsonl",
            "retrieval_traces.jsonl.gz",
            "retrieval_scores.json",
        )
    }
    receipt = {
        "execution_mode": "RETRIEVAL_ONLY",
        "completed": len(rows) - len(failed),
        "failed": len(failed),
        "generation_evaluated": False,
        "answer_metrics": "NOT_EVALUATED",
        "plan_sha256": plan_sha,
        "code_sha256": "same-code",
        "results_sha256": hashes["retrieval_results.jsonl"],
        "outputs_sha256": hashes,
    }
    _write_json(path / "retrieval_receipt.json", receipt)
    completion = {
        **receipt,
        "status": "RETRIEVAL_ONLY_DIAGNOSTIC_FINISHED",
        "expected_native_calls": selection["expected_native_calls"],
    }
    _write_json(path / "completion_receipt.json", completion)
    return rows


def _metric(system, query_id, value, status="COMPLETED"):
    return {
        "system": system,
        "query_id": query_id,
        "run_status": status,
        "gold_article_keys": ["DOC::article:1"],
        "article_recall_pre_rerank@10": value,
        "mrr_pre_rerank@10": value,
        "article_recall_post_rerank@10": value,
        "mrr_post_rerank@10": value,
    }


def test_trace_reader_yields_rows_incrementally(tmp_path):
    path = tmp_path / "traces.jsonl.gz"
    expected = [{"query_id": f"q{i}"} for i in range(3)]
    with gzip.open(path, "wt", encoding="utf-8") as stream:
        stream.writelines(json.dumps(row) + "\n" for row in expected)

    rows = _iter_trace_rows(path)

    assert iter(rows) is rows
    assert next(rows)[0] == expected[0]
    assert next(rows)[0] == expected[1]
    assert next(rows)[0] == expected[2]


def test_merge_shards_checks_coverage_and_aggregates_main_scores(tmp_path):
    full_plan = {
        "namespace": "expand",
        "source_plan_sha256": "source",
        "execution_mode": "RETRIEVAL_ONLY",
        "generation_evaluated": False,
        "expected_native_calls": 6,
        "query_counts": {"main": 2, "history": 1, "temporal": 0},
        "shards": {
            "a": {
                "main_execution_query_ids": ["q1"],
                "include_supplementary": True,
                "expected_native_calls": 4,
            },
            "b": {
                "main_execution_query_ids": ["q2"],
                "include_supplementary": False,
                "expected_native_calls": 2,
            },
        },
        "merge_key": ["panel", "system", "query_id"],
    }
    full_plan_path = tmp_path / "full_plan.json"
    _write_json(full_plan_path, full_plan)
    full_plan_sha = _sha(full_plan_path)
    selections = []
    for shard, main, history, calls, include in (
        ("a", ["q1"], ["h1"], 4, True),
        ("b", ["q2"], [], 2, False),
    ):
        selection = {
            "shard_id": shard,
            "expected_native_calls": calls,
            "main_execution_query_ids": main,
            "history_execution_query_ids": history,
            "temporal_execution_query_ids": [],
            "include_supplementary": include,
            "source_plan": {"path": "source-plan", "sha256": "source"},
            "two_shard_plan": {"path": str(full_plan_path), "sha256": full_plan_sha},
        }
        path = tmp_path / f"selection_{shard}.json"
        _write_json(path, selection)
        selections.append(path)

    plans = []
    for shard in ("a", "b"):
        path = tmp_path / f"plan_{shard}.json"
        selection = json.loads((tmp_path / f"selection_{shard}.json").read_text())
        panels = {
            panel: {"execution_query_ids": ids}
            for panel, ids in {
                "main": selection["main_execution_query_ids"],
                "history": selection["history_execution_query_ids"],
                "temporal": selection["temporal_execution_query_ids"],
            }.items()
        }
        _write_json(
            path,
            {
                "shard": f"FULL_V30_{shard.upper()}",
                "retrieval_scoring": {"labels_sha256": "labels"},
                "selection_sha256": "shared-selection",
                "main_execution_query_ids": selection["main_execution_query_ids"],
                "include_supplementary": selection["include_supplementary"],
                "expected_native_calls": selection["expected_native_calls"],
                "selection": {"panels": panels},
            },
        )
        plans.append(path)
    score_a = [_metric(system, "q1", value) for system, value in (("B0", 1.0), ("C1", 0.5))]
    score_b = [_metric("B0", "q2", 0.0), _metric("C1", "q2", 0.0, "RUN_FAILURE")]
    _write_shard(
        tmp_path / "a",
        json.loads(selections[0].read_text()),
        {"main": ["q1"], "history": ["h1"]},
        score_a,
        _sha(plans[0]),
    )
    _write_shard(
        tmp_path / "b",
        json.loads(selections[1].read_text()),
        {"main": ["q2"]},
        score_b,
        _sha(plans[1]),
        failed={("C1", "q2")},
    )

    merged = merge_shards(
        tmp_path / "a",
        tmp_path / "b",
        selections[0],
        selections[1],
        full_plan_path,
        tmp_path / "merged",
        plans[0],
        plans[1],
    )

    rows = [
        json.loads(line)
        for line in (tmp_path / "merged/retrieval_results.jsonl").read_text().splitlines()
    ]
    scores = json.loads((tmp_path / "merged/retrieval_scores.json").read_text())
    with gzip.open(tmp_path / "merged/retrieval_traces.jsonl.gz", "rt", encoding="utf-8") as stream:
        traces = [json.loads(line) for line in stream if line.strip()]
    assert len(rows) == merged["expected_native_calls"] == 6
    assert sum(row["run_status"] == "RUN_FAILURE" for row in rows) == 1
    assert len(traces) == 6
    assert sum(row["run_status"] == "RUN_FAILURE" for row in traces) == 1
    assert scores["query_count"] == 2
    assert scores["systems"]["B0"]["article_recall_post_rerank@10"] == {
        "value": 0.5,
        "denominator": 2,
    }
    assert scores["systems"]["C1"]["article_recall_post_rerank@10"] == {
        "value": 0.25,
        "denominator": 2,
    }


def test_merge_rejects_duplicate_selection_ids(tmp_path):
    from scripts.evaluation.merge_retrieval_only_shards import validate_selection_coverage

    with pytest.raises(ValueError, match="trùng"):
        validate_selection_coverage({"main": ["q", "q"]}, {"main": []}, {"main": 1})
    with pytest.raises(ValueError, match="thiếu"):
        validate_selection_coverage({"main": ["q"]}, {"main": []}, {"main": 2})
