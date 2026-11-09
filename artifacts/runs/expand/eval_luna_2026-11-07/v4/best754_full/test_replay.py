"""Kiểm biên trace và đổi thứ hạng mà không truy xuất lại."""

import importlib.util
import json
import sys
from pathlib import Path
from types import MappingProxyType

import pytest

spec = importlib.util.spec_from_file_location("replay", Path(__file__).with_name("replay.py"))
replay = importlib.util.module_from_spec(spec)
spec.loader.exec_module(replay)


def test_pack_preserves_eligibility_keys_and_sets():
    value = MappingProxyType({("issue", "version"): frozenset({"TRUE", "UNKNOWN"})})
    assert replay.unpack(replay.pack(value)) == value


def test_real_eligibility_context_survives_json_without_promoting_unknown():
    project = Path(__file__).resolve().parents[6]
    sys.path.insert(0, str(project / "tmp/release_work/release10/runtime/code/src"))
    from labor_law_rag.retrieval.graph import QueryEligibilityContext

    context = QueryEligibilityContext(
        query_plan_sha256="q", logical_units_sha256="u", snapshot_cutoff="2026-09-04",
        receipt_sha256="r", eligible_entity_ids_by_issue=MappingProxyType({"i": frozenset({"v1"})}),
        decision_status_by_issue_entity=MappingProxyType({("i", "v1"): "TRUE", ("i", "v2"): "UNKNOWN"}),
        reviewed_coverage_by_issue_entity=MappingProxyType({}),
        applicable_segments_by_issue_entity=MappingProxyType({}), source_proof_by_entity=MappingProxyType({}))
    restored = replay.unpack(json.loads(json.dumps(replay.pack(context))))
    assert restored == context
    assert restored.decision_status_by_issue_entity["i", "v2"] == "UNKNOWN"


def test_atomic_gzip_roundtrip(tmp_path):
    path = tmp_path / "query.json.gz"
    receipt = replay.write_gzip(path, {"question": "Điều nào?", "scores": [0.2, 0.9]})
    assert replay.read_gzip(path)["question"] == "Điều nào?"
    assert receipt["sha256"] == replay.sha(path)
    assert not list(tmp_path.glob("*.tmp"))


class Reranker:
    model_info = {"name": "fixture", "revision": "a" * 40}

    def rerank(self, question, windows):
        return [{**w, "reranker_score": float(i)} for i, w in enumerate(windows)]


class Pipeline:
    def __init__(self):
        self.reranker = Reranker()

    def retrieve(self, *_args, **_kwargs):
        raise AssertionError("Replay không được gọi retrieval")

    def _full_result(self, ranked, stage_timings=None):
        return {"ranked": ranked, "stage_timings": stage_timings}


def trace_fixture():
    windows = [{"unit_id": str(i), "source_entity_id": f"v{i}", "text": f"Điều {i}"}
               for i in range(2)]
    return {"reranker_input": {"question": "Hỏi", "windows": windows},
            "selection_inputs": replay.pack({"ranked": [
                {**w, "rank": i + 1, "reranker_score": 0.0, "eligible_issue_ids": ["i"]}
                for i, w in enumerate(windows)], "stage_timings": {"retrieval": 100}})}


def test_new_scores_reorder_and_preserve_evidence_mapping():
    result = replay.replay(Pipeline(), trace_fixture(), Reranker())
    assert [r["unit_id"] for r in result["ranked"]] == ["1", "0"]
    assert [r["rank"] for r in result["ranked"]] == [1, 2]
    assert result["ranked"][0]["eligible_issue_ids"] == ["i"]
    assert result["stage_timings"] == {}


@pytest.mark.parametrize("mode", ["missing", "duplicate", "text", "nan"])
def test_invalid_reranker_cannot_change_pool(mode):
    class Invalid(Reranker):
        def rerank(self, question, windows):
            output = super().rerank(question, windows)
            if mode == "missing":
                return output[:1]
            if mode == "duplicate":
                return [output[0], output[0]]
            output[0]["text" if mode == "text" else "reranker_score"] = (
                "khác" if mode == "text" else float("nan"))
            return output

    with pytest.raises(ValueError):
        replay.replay(Pipeline(), trace_fixture(), Invalid())


def test_capture_does_not_change_inputs_or_result():
    pipeline = Pipeline()
    capture = replay.Capture(pipeline)
    trace = trace_fixture()
    windows = trace["reranker_input"]["windows"]
    output = pipeline.reranker.rerank("Hỏi", windows)
    result = pipeline._full_result(output)
    assert capture.inputs["windows"] == windows
    assert capture.outputs == output
    assert replay.unpack(capture.selection_inputs)["ranked"] == result["ranked"]
    capture.clear()
    assert capture.inputs is None and capture.selection_inputs is None
