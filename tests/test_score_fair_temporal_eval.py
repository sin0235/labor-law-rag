"""Không biến quan sát thiếu thành UNKNOWN hay loại câu lỗi khỏi gold."""

import json

import pytest

from scripts.evaluation.score_fair_temporal_eval import checked_outputs, retrieval_events


def test_retrieval_projection_preserves_native_values_and_missing_receipts():
    native = {"query_plan": {"issues": []}, "eligibility": {"decisions": []}}
    events = retrieval_events({"run_status": "COMPLETED", "result": native})
    assert events[0]["query_plan"] is native["query_plan"]
    assert events[1]["eligibility"] is native["eligibility"]
    assert len(retrieval_events({"run_status": "COMPLETED", "result": {}})) == 1
    assert retrieval_events({"run_status": "RUN_FAILURE"}) == []


def test_checked_outputs_rejects_changed_and_escaping_output(tmp_path):
    path = tmp_path / "receipt.json"
    path.write_text(json.dumps({"status": "COMPLETED"}))
    from scripts.evaluation.score_fair_native_eval import sha

    checked_outputs(tmp_path, {path.name: sha(path)})
    with pytest.raises(ValueError):
        checked_outputs(tmp_path, {"../receipt.json": sha(path)})
    expected = sha(path)
    path.write_text("changed")
    with pytest.raises(ValueError):
        checked_outputs(tmp_path, {path.name: expected})
