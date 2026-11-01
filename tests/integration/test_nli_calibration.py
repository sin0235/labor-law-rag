"""Kiểm tra khóa partition và nạp policy; fixture không phải nhãn benchmark."""

import copy
import json

import pytest

from labor_law_rag.generation.calibration import fit_policy, load_calibration, split_rows
from labor_law_rag.generation.qa import _public_time
from labor_law_rag.generation.verifier import _NLI_MODEL, _NLI_REVISION, TransformersNLI


def _rows():
    labels = ["entailment", "neutral", "contradiction"]
    return [
        {
            "uid": f"{i}-{label}",
            "premise": f"Nguồn fixture {i}",
            "hypothesis": f"Claim fixture {label}",
            "label": label,
            "scores": {k: 0.90 if k == label else 0.05 for k in labels},
        }
        for i in range(100)
        for label in labels
    ]


def test_calibration_partition_replay_and_tamper_rejection(tmp_path):
    rows = _rows()
    fit, holdout = split_rows(rows)
    assert not {r["premise"] for r in fit} & {r["premise"] for r in holdout}
    calibration = fit_policy(fit, holdout)
    changed = copy.deepcopy(holdout)
    for row in changed:
        row["label"] = "neutral"
    assert fit_policy(fit, changed)["policy"] == calibration["policy"]
    artifact = {
        "status": "CALIBRATED",
        "model": {"name": _NLI_MODEL, "revision": _NLI_REVISION},
        "source": {"dataset": "uitnlp/ViANLI", "split": "development", "sha256": "a" * 64},
        "samples": {"fit": fit, "holdout": holdout},
        "calibration": calibration,
    }
    path = tmp_path / "policy.json"
    path.write_text(json.dumps(artifact))
    nli = TransformersNLI(calibration_path=path)
    assert nli.threshold_policy == calibration["policy"] and nli._model is None
    assert nli.model_info["policy"]["calibrated"] is True
    artifact["calibration"]["policy"]["entailment_min"] = 0.0
    path.write_text(json.dumps(artifact))
    with pytest.raises(ValueError, match="không replay"):
        load_calibration(path)
    conflict = {**rows[0], "label": "neutral"}
    with pytest.raises(ValueError, match="xung đột"):
        split_rows(rows + [conflict])


def test_public_history_time_is_not_hidden_in_legal_as_of():
    interval = {"start": "2024-01-01", "end": "2024-03-01"}
    history = [{"issue_id": "i1", "legal_as_of": None, "legal_interval": interval}]
    assert _public_time(history) == {"legal_as_of": None, "legal_interval": interval}
    mixed = history + [{"issue_id": "i2", "legal_as_of": "2024-01-01", "legal_interval": None}]
    assert _public_time(mixed) == {
        "legal_as_of": None,
        "legal_interval": None,
        "issue_times": mixed,
    }
    assert _public_time("2024-01-01") == {"legal_as_of": "2024-01-01", "legal_interval": None}


def test_rejects_policy_that_loses_supported_claims_on_holdout(tmp_path):
    fit, holdout = split_rows(_rows())
    for row in holdout:
        if row["label"] == "entailment":
            row["scores"] = {"entailment": 0.72, "neutral": 0.20, "contradiction": 0.08}
    calibration = fit_policy(fit, holdout)
    assert calibration["acceptance"]["accepted"] is False
    assert "HOLDOUT_SUPPORT_REGRESSION" in calibration["acceptance"]["reason_codes"]
    artifact = {
        "status": "CALIBRATED",
        "model": {"name": _NLI_MODEL, "revision": _NLI_REVISION},
        "source": {"dataset": "uitnlp/ViANLI", "split": "development", "sha256": "a" * 64},
        "samples": {"fit": fit, "holdout": holdout},
        "calibration": calibration,
    }
    path = tmp_path / "policy.json"
    path.write_text(json.dumps(artifact))
    with pytest.raises(ValueError, match="holdout"):
        load_calibration(path)
