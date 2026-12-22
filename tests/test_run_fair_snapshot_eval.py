"""Chứng minh checkpoint giữ câu lỗi và khóa đủ cặp query/system."""

import hashlib
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from scripts.evaluation import run_fair_snapshot_eval as worker


@pytest.mark.parametrize("selection_name", ["a", "sample"])
def test_worker_retains_failure_and_all_system_query_pairs(tmp_path, monkeypatch, selection_name):
    root = tmp_path / "input"
    (root / "release").mkdir(parents=True)
    (root / "index").mkdir()
    index = root / "index/index_manifest.json"
    index.write_text("{}")
    queries = root / "release/queries.jsonl"
    queries.write_text(
        "\n".join(
            json.dumps({"query_id": qid, "question": qid, "task_mode": "SNAPSHOT_QA"})
            for qid in ("ok", "bad")
        )
        + "\n"
    )
    selection = root / "release/selection.json"
    selection.write_text(
        json.dumps({"sample_query_ids": ["ok", "bad"], "shards": {"a": ["ok", "bad"]}})
    )
    digest = lambda path: hashlib.sha256(path.read_bytes()).hexdigest()
    (root / "release/manifest.json").write_text(
        json.dumps(
            {
                "artifact_kind": "FAIR_NATIVE_SNAPSHOT_EVALUATION",
                "task_mode": "SNAPSHOT_QA",
                "files_sha256": {
                    "queries.jsonl": digest(queries),
                    "selection.json": digest(selection),
                },
                "index_manifest_sha256": digest(index),
            }
        )
    )

    class Pipeline:
        def __init__(self, _index, system, **_options):
            self.system = system
            self._last_retrieval_details = {"fused_candidates": []}
            self._stage_timings = {}

        def retrieve(self, question):
            if self.system == "C1" and question == "bad":
                raise ValueError("Lỗi mẫu phải giữ trong mẫu số")
            return {"pre_rerank": ["article"], "post_rerank": ["article"], "context": ["article"]}

        def run(self, query):
            failed = self.system == "C1" and query["query_id"] == "bad"
            self.last_receipt = {"stage_timings": {"generation_seconds": 0 if failed else 1}}
            return {
                "run_status": "RUN_FAILURE" if failed else "COMPLETED",
                "retrieval": {"context": ["article"]},
            }

    fake_torch = SimpleNamespace(
        __version__="test",
        cuda=SimpleNamespace(is_available=lambda: True, get_device_name=lambda _n: "test-gpu"),
    )
    monkeypatch.setitem(sys.modules, "torch", fake_torch)
    monkeypatch.setitem(sys.modules, "awq", SimpleNamespace())
    for name in ("transformers", "sentence_transformers"):
        monkeypatch.setitem(sys.modules, name, SimpleNamespace(__version__="test"))
    monkeypatch.setitem(
        sys.modules, "labor_law_rag.evaluation.runtime", SimpleNamespace(SnapshotPipeline=Pipeline)
    )
    monkeypatch.setattr(worker.subprocess, "run", lambda *_a, **_kw: None)
    monkeypatch.setattr(
        worker,
        "Path",
        lambda path: tmp_path / "output" if str(path) == "/kaggle/working" else Path(path),
    )
    (tmp_path / "output").mkdir()

    if selection_name == "sample":
        with pytest.raises(RuntimeError, match="Mẫu chưa qua generation"):
            worker.run(root, selection_name)
    else:
        worker.run(root, selection_name)

    output = tmp_path / f"output/fair_native_v31_{selection_name}"
    receipt_name = (
        "failure_receipt.json" if selection_name == "sample" else "completion_receipt.json"
    )
    receipt = json.loads((output / receipt_name).read_bytes())
    rows = [
        json.loads(line) for line in (output / "retrieval_results.jsonl").read_text().splitlines()
    ]
    if selection_name != "sample":
        assert receipt["expected_calls"] == 4
    assert receipt["completed"] == 3 and receipt["failed"] == 1
    assert {(row["system"], row["query_id"]) for row in rows} == {
        (system, qid) for system in ("B0", "C1") for qid in ("ok", "bad")
    }
    failed = next(row for row in rows if row["run_status"] == "RUN_FAILURE")
    assert failed["retrieval"]["post_rerank"] == []


def test_worker_runs_ablation_variants_with_their_switches(tmp_path, monkeypatch):
    seen = []

    class Pipeline:
        def __init__(self, _index, system, **options):
            seen.append((system, options))

    monkeypatch.setattr(worker, "Path", Path)
    built = worker.build_pipelines(
        Path("index"), ("B0", "B0_NOPRIORITY", "C1", "C1_NOGRAPH"), Pipeline
    )

    assert list(built) == ["B0", "B0_NOPRIORITY", "C1", "C1_NOGRAPH"]
    assert seen == [
        ("B0", {"context_token_budget": 4096}),
        ("B0", {"context_token_budget": 4096, "b0_priority": False}),
        ("C1", {"context_token_budget": 4096}),
        ("C1", {"context_token_budget": 4096, "graph_expansion": False}),
    ]
    with pytest.raises(ValueError, match="Variant"):
        worker.build_pipelines(Path("index"), ("C1_MYSTERY",), Pipeline)
    with pytest.raises(ValueError, match="Variant"):
        worker.build_pipelines(Path("index"), ("C1", "C1"), Pipeline)
