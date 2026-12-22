"""Ca nhỏ kiểm denominator và ranh giới calibration; không chạy model local."""

import json
import subprocess
import sys

import pytest

from labor_law_rag.evaluation.cohort_sources import canonical
from labor_law_rag.evaluation.source_gold_reviewer_calibration import score_controls
from scripts.kaggle.kaggle_evaluation import _prepare_job


def test_control_scoring_retains_failures_and_detects_false_missing_confirmation():
    samples = [
        {"sample_id": "positive", "kind": "SEED_REFERENCE", "expected_issue_support": {"i": True}},
        {"sample_id": "failed", "kind": "SEED_REFERENCE", "expected_issue_support": {"i": True}},
        {
            "sample_id": "negative",
            "kind": "FALSE_MISSING_CONTROL",
            "expected_issue_support": {"i": False},
            "expected_missing_checks": [{"issue_id": "i", "field": "f", "confirmed": False}],
        },
    ]
    results = [
        {
            "sample_id": "positive",
            "status": "COMPLETED",
            "review": {"issues": [{"issue_id": "i", "supported": True}], "checks": []},
        },
        {
            "sample_id": "negative",
            "status": "COMPLETED",
            "review": {
                "issues": [{"issue_id": "i", "supported": False}],
                "checks": [{"issue_id": "i", "field": "f", "confirmed": True}],
            },
        },
    ]
    score = score_controls(samples, results)
    assert score["samples"] == 3 and score["completed"] == 2
    assert score["by_kind"]["SEED_REFERENCE"]["support_matches_reference"] == 1
    assert score["by_kind"]["SEED_REFERENCE"]["samples"] == 2
    assert score["by_kind"]["FALSE_MISSING_CONTROL"]["false_missing_confirmations"] == 1


@pytest.mark.parametrize("result_ids", [["a", "a"], ["other"]])
def test_control_scoring_rejects_duplicate_or_out_of_scope_result(result_ids):
    with pytest.raises(ValueError):
        score_controls(
            [{"sample_id": "a", "kind": "SEED_REFERENCE", "expected_issue_support": {}}],
            [{"sample_id": key, "status": "MODEL_FAILURE"} for key in result_ids],
        )


@pytest.mark.parametrize(
    "artifact_kind", ["GOLD_REVIEWER_CALIBRATION", "SOURCE_GROUNDED_GOLD_SUPPLEMENT"]
)
def test_packaged_calibration_worker_never_publishes_benchmark_gold(tmp_path, artifact_kind):
    fake = f"""
import json
def calibrate_reviewer(input_path,project_root,output_dir):
    output_dir.mkdir(parents=True)
    manifest={{'namespace':'expand','artifact_kind':{artifact_kind!r},
              'status':'REVIEWER_CALIBRATION_COMPLETED','new_gold_produced':False}}
    (output_dir/'manifest.json').write_text(json.dumps(manifest))
    return {{'calibration_only':True,'new_gold_produced':False}}
"""
    config = "configs/evaluation/reviewer_calibration.json"
    files = {
        "src/labor_law_rag/evaluation/source_gold_reviewer_calibration.py": fake.encode(),
        config: canonical({"mode": "REVIEWER_CALIBRATION", "controls": "fixture.json"}),
        "fixture.json": canonical({"fixture_only": True}),
    }
    job = tmp_path / "job"
    _prepare_job(files, job, kernel_id="testuser/reviewer-calibration", gold_author_config=config)
    working = tmp_path / "working"
    working.mkdir()
    code = (
        (job / "run_dataset.py")
        .read_text()
        .replace("/kaggle/working", str(working))
        .replace("/kaggle/input", str(job / "dataset"))
    )
    worker = tmp_path / "worker.py"
    worker.write_text(code)
    bootstrap = tmp_path / "bootstrap.py"
    bootstrap.write_text(
        "import runpy,subprocess,sys,types\n"
        "for name in ('accelerate','bs4','torch','transformers'):\n"
        " sys.modules[name]=types.SimpleNamespace(__version__='CPU_DISPATCH_FIXTURE')\n"
        "real_run=subprocess.run\n"
        "def run(args,**kwargs):\n"
        " if args[1:4]==['-m','pip','install']: return subprocess.CompletedProcess(args,0)\n"
        " return real_run(args,**kwargs)\n"
        "subprocess.run=run\n"
        f"runpy.run_path({str(worker)!r},run_name='__main__')\n"
    )
    result = subprocess.run(
        [sys.executable, str(bootstrap)], capture_output=True, text=True, timeout=30, check=False
    )
    receipt = json.loads((working / "evaluation_dataset_execution.json").read_bytes())
    if artifact_kind == "GOLD_REVIEWER_CALIBRATION":
        assert result.returncode == 0, result.stderr
        assert receipt["status"] == "GOLD_REVIEWER_CALIBRATION_COMPLETED"
        assert receipt["manifest"]["new_gold_produced"] is False
    else:
        assert result.returncode != 0
        assert receipt["status"] == "FAILED"
        assert not (working / "evaluation_dataset.zip").exists()
    assert "gold_authoring" not in receipt
    assert not (working / "gold_family_audit.zip").exists()
