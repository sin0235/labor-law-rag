"""Giữ mẫu số câu lỗi và phân biệt hai hợp đồng khi chấm."""

import gzip
import json

import pytest

from scripts.evaluation.score_fair_native_eval import sha
from scripts.evaluation.score_original278_eval import (
    _COMMITMENT,
    load_colab_sample,
    load_shard,
    score_panels,
    validate_execution_selection,
)


def test_original_source_and_grounded_denominators_keep_run_failure():
    selection = {"panels": {"main_core": ["q1", "q2"]}}
    ledger = [
        {"query_id": "q1", "split_family_id": "f1"},
        {"query_id": "q2", "split_family_id": "f2"},
    ]
    old = [
        {"query_id": "q1", "source_article_keys": ["law::article:1"]},
        {"query_id": "q2", "source_article_keys": []},
    ]
    grounded = [{"query_id": qid, "article_keys": ["law::article:1"]} for qid in ("q1", "q2")]
    rows = []
    for contract in ("source_content", "normative"):
        for system in ("B0", "C1"):
            for qid in ("q1", "q2"):
                rows.append(
                    {
                        "panel": contract,
                        "system": system,
                        "query_id": qid,
                        "run_status": "RUN_FAILURE" if qid == "q2" else "COMPLETED",
                        "result": {"status": "RETRIEVAL_COMPLETE"} if qid == "q1" else {},
                        "retrieval": {
                            "pre_rerank": ["law::article:1"],
                            "post_rerank": ["law::article:1"],
                        },
                    }
                )
    reports, details = score_panels(rows, selection, ledger, old, grounded)
    for contract in ("source_content", "normative"):
        panel = reports[contract]["main_core"]
        assert panel["status_counts"]["C1"]["RUN_FAILURE"] == 1
        views = panel["gold_views"]
        assert views["original_source_articles"]["queries_without_article_gold_kept_in_audit"] == 1
        scores = details[f"{contract}/main_core/grounded_article_union_diagnostic"]
        c1 = [r for r in scores if r["system"] == "C1"]
        assert len(c1) == 2
        assert sum(r["post_rerank"]["article_recall_at_10"] for r in c1) / 2 == 0.5


def _write_retrieval_run(tmp_path, corruption, mode, query_id):
    commitment = dict.fromkeys(_COMMITMENT, "bound")
    hashes = {}
    for contract in ("source_content", "normative"):
        directory = tmp_path / contract
        directory.mkdir()
        records = [
            {
                "panel": contract,
                "query_id": query_id,
                "system": system,
                "run_status": "COMPLETED",
                "result": {"status": "RETRIEVAL_COMPLETE"},
            }
            for system in ("B0", "C1")
        ]
        (directory / "retrieval_results.jsonl").write_text(
            "".join(json.dumps(r) + "\n" for r in records)
        )
        traces = json.loads(json.dumps(records))
        if contract == "source_content":
            if corruption == "duplicate_trace":
                traces.append(traces[0])
            elif corruption == "different_status":
                traces[0]["run_status"] = "RUN_FAILURE"
            elif corruption == "over_budget":
                traces[0]["result"]["fused_candidates"] = [{}] * 101
        with gzip.open(directory / "retrieval_traces.jsonl.gz", "wt") as stream:
            stream.write("".join(json.dumps(r) + "\n" for r in traces))
        for file in directory.iterdir():
            hashes[str(file.relative_to(tmp_path))] = sha(file)
    receipt = {
        **commitment,
        "selection": mode,
        "status": "RETRIEVAL_SELECTION_FINISHED",
        "query_ids": [query_id],
        "outputs_sha256": hashes,
        "expected_calls": 4,
        "completed": 4,
        "failed": 0,
    }
    (tmp_path / "completion_receipt.json").write_text(json.dumps(receipt))
    return commitment


@pytest.mark.parametrize("corruption", [None, "duplicate_trace", "different_status", "over_budget"])
@pytest.mark.parametrize("mode,query_id", [("a", "q1"), ("c", "q3")])
def test_shard_checks_trace_semantics_even_when_file_checksums_match(
    tmp_path,
    corruption,
    mode,
    query_id,
):
    selection = {"shards": {"a": ["q1"], "b": ["q2"], "c": ["q3"]}}
    commitment = _write_retrieval_run(tmp_path, corruption, mode, query_id)
    if corruption is None:
        loaded_mode, rows = load_shard(tmp_path, selection, commitment)
        assert loaded_mode == mode and len(rows) == 4
    else:
        with pytest.raises(ValueError, match="Trace"):
            load_shard(tmp_path, selection, commitment)


@pytest.mark.parametrize("corruption", [None, "duplicate", "missing", "wrong_provider"])
def test_three_execution_shards_preserve_the_same_question_set(corruption):
    selection = {
        "full_query_ids": ["q1", "q2", "q3"],
        "shards": {"a": ["q1"], "b": ["q2"], "c": ["q3"]},
        "shard_providers": {"a": "kaggle", "b": "kaggle", "c": "colab"},
    }
    if corruption == "duplicate":
        selection["shards"]["c"].append("q1")
    elif corruption == "missing":
        selection["shards"]["c"] = []
    elif corruption == "wrong_provider":
        selection["shard_providers"].pop("c")
    if corruption is None:
        assert validate_execution_selection(selection) == {"a", "b", "c"}
    else:
        with pytest.raises(ValueError):
            validate_execution_selection(selection)


@pytest.mark.parametrize("corruption", [None, "wrong_provider", "changed_worker", "changed_gpu"])
def test_colab_retrieval_gate_binds_same_runtime_without_claiming_generation(tmp_path, corruption):
    import scripts.evaluation.score_original278_eval as scorer

    commitment = _write_retrieval_run(tmp_path, None, "sample_ir", "q1")
    receipt_path = tmp_path / "completion_receipt.json"
    receipt = json.loads(receipt_path.read_text())
    receipt.update(
        status="RETRIEVAL_SAMPLE_FINISHED", execution_provider="colab", generation_evaluated=False
    )
    if corruption == "wrong_provider":
        receipt["execution_provider"] = "kaggle"
    elif corruption == "changed_worker":
        receipt["worker_sha256"] = "different"
    elif corruption == "changed_gpu":
        receipt["runtime"] = {"gpu": "different"}
    receipt_path.write_text(json.dumps(receipt))
    gate = {
        "status": "PASSED",
        "scope": "TECHNICAL_RETRIEVAL_ONLY_COLAB_NOT_GENERATION_QA",
        "sample_completion_receipt_sha256": sha(receipt_path),
        "scorer_sha256": sha(scorer.__file__),
    }
    gate_path = tmp_path / "colab_gate.json"
    gate_path.write_text(json.dumps(gate))
    if corruption is None:
        assert (
            len(load_colab_sample(tmp_path, gate_path, {"sample_query_ids": ["q1"]}, commitment))
            == 4
        )
    else:
        with pytest.raises(ValueError, match="Colab"):
            load_colab_sample(tmp_path, gate_path, {"sample_query_ids": ["q1"]}, commitment)


@pytest.mark.parametrize("provider", ["colab", "kaggle"])
def test_full_colab_shard_must_match_the_frozen_execution_provider(tmp_path, provider):
    commitment = _write_retrieval_run(tmp_path, None, "c", "q3")
    path = tmp_path / "completion_receipt.json"
    receipt = json.loads(path.read_text())
    receipt["execution_provider"] = provider
    path.write_text(json.dumps(receipt))
    selection = {"shards": {"c": ["q3"]}, "shard_providers": {"c": "colab"}}
    if provider == "colab":
        assert load_shard(tmp_path, selection, commitment)[0] == "c"
    else:
        with pytest.raises(ValueError, match="provider"):
            load_shard(tmp_path, selection, commitment)


@pytest.mark.parametrize(
    "corruption",
    [None, "worker", "runtime", "generation", "instruction", "stage3", "alignment", "scorer"],
)
def test_direct_full_uses_locked_inputs_without_fabricating_a_sample(tmp_path, corruption):
    import scripts.evaluation.score_original278_eval as scorer

    release = tmp_path / "release"
    release.mkdir()
    (release / "selection.json").write_text("{}")
    (release / "original_worker.py").write_text("worker")
    inputs = {
        "worker_sha256": sha(release / "original_worker.py"),
        "source_inputs_receipt_sha256": "sources",
        "source_gold_preparation_receipt_sha256": "gold",
        "runtime_base_manifest_sha256": "runtime-source",
        "files_sha256": {"src/model.py": "source-code"},
    }
    input_path = release / "input.json"
    input_path.write_text(json.dumps(inputs))
    instruction = {
        "status": "DIRECT_FULL_RETRIEVAL_USER_REQUESTED",
        "sample_gate_required": False,
        "sample_gate_passed": False,
        "generation_evaluated": False,
        "scope": "RETRIEVAL_GRAPH_EVIDENCE_CONTEXT_NO_LLM_GENERATION",
        "worker_sha256": inputs["worker_sha256"],
        "execution_receipt_sha256": sha(input_path),
        "selection_sha256": sha(release / "selection.json"),
        "direct_full_scorer_sha256": sha(scorer.__file__),
        "expected_stage3_receipt_sha256": "stage3",
        "expected_runtime": {"torch": "2.6.0+cu124", "gpu": "Tesla T4"},
    }
    instruction_path = release / "instruction.json"
    instruction_path.write_text(json.dumps(instruction))
    run = tmp_path / "run"
    run.mkdir()
    (run / "alignment").mkdir()
    (run / "alignment/main_alignment.json").write_text("{}")
    receipt = {
        "worker_sha256": inputs["worker_sha256"],
        "stage3_receipt_sha256": "stage3",
        "source_receipt_sha256": "sources",
        "preparation_receipt_sha256": "gold",
        "runtime_source_manifest_sha256": "runtime-source",
        "original_execution_receipt_sha256": sha(input_path),
        "selection_sha256": instruction["selection_sha256"],
        "content_extension_sha256": {"src/model.py": "source-code"},
        "runtime": instruction["expected_runtime"],
        "alignment_sha256": {"main": sha(run / "alignment/main_alignment.json")},
        "execution_mode": "RETRIEVAL_ONLY",
        "generation_evaluated": False,
    }
    if corruption == "worker":
        receipt["worker_sha256"] = "changed"
    elif corruption == "runtime":
        receipt["runtime"] = {"torch": "changed"}
    elif corruption == "generation":
        receipt["generation_evaluated"] = True
    elif corruption == "stage3":
        receipt["stage3_receipt_sha256"] = "changed"
    elif corruption == "alignment":
        (run / "alignment/main_alignment.json").write_text("changed")
    elif corruption == "scorer":
        instruction["direct_full_scorer_sha256"] = "changed"
        instruction_path.write_text(json.dumps(instruction))
    elif corruption == "instruction":
        instruction["sample_gate_passed"] = True
        instruction_path.write_text(json.dumps(instruction))
    (run / "completion_receipt.json").write_text(json.dumps(receipt))
    if corruption is None:
        assert (
            scorer.load_direct_full_commitment(release, input_path, instruction_path, run)
            == receipt
        )
    else:
        with pytest.raises(ValueError):
            scorer.load_direct_full_commitment(release, input_path, instruction_path, run)
