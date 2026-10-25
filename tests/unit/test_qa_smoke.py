"""Smoke orchestration tests use synthetic backends, never model-quality labels."""

import copy
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from labor_law_rag.evaluation import qa_smoke as smoke
from labor_law_rag.evaluation.qa_evaluation import run_evaluation
from labor_law_rag.generation.qa import QAPipeline
from tests.unit.test_c1_support_v2 import fixture
from tests.unit.test_evidence_qa_regressions import ControlledNLI
from tests.unit.test_qa_evaluation import gold_file, labelled_case
from tests.unit.test_qa_replay import Generator, retrieval

ROOT = Path(__file__).resolve().parents[2]
DRAFT = ROOT / "configs/evaluation/qa_smoke_cases.draft.json"


def _case(category="point_date", **changes):
    return {
        "case_id": category,
        "category": category,
        "question": "Synthetic?",
        "query_options": {},
        "requires_inference": category in smoke.INFERENCE_CATEGORIES,
        **changes,
    }


def _pipeline(*, failure=None, terminal=False):
    context, packet, output = fixture()

    class Retriever:
        def retrieve(self, question, *, mode, **options):
            assert mode == "full"
            if question == "raise":
                raise RuntimeError("synthetic retrieval failure")
            result = retrieval(context, packet)
            if terminal:
                result.update(
                    status="INSUFFICIENT_EVIDENCE", reason_code="NO_APPLICABLE_PROVISIONS"
                )
            return result

    return QAPipeline(
        Retriever(),
        system="C1",
        generator=Generator(output, failure=failure),
        semantic_verifier=ControlledNLI("entailment"),
    )


def test_draft_covers_all_categories_and_compiles_without_models():
    from labor_law_rag.retrieval.query_compiler import compile_query

    value = json.loads(DRAFT.read_text(encoding="utf-8"))
    before = copy.deepcopy(value)
    cases = smoke.validate_cases(value)
    assert {case["category"] for case in cases} == smoke.CATEGORIES
    plans = {
        case["case_id"]: compile_query(case["question"], **case["query_options"]) for case in cases
    }
    assert plans["history"]["legal_interval"] == {
        "start": "2020-12-31",
        "end": "2021-01-02",
        "source": "request",
    }
    assert plans["candidate-boundary-before"]["legal_as_of"] == "2020-12-31"
    assert plans["candidate-boundary-on"]["legal_as_of"] == "2021-01-01"
    assert any(
        "CONDITION_EXCEPTION" in issue["required_evidence_roles"]
        for issue in plans["condition-exception"]["issues"]
    )
    assert any(
        item["reason"] == "MISSING_EVENT_TIME_FACT"
        for item in plans["missing-facts"]["unresolved_fields"]
    )
    assert value == before


@pytest.mark.parametrize(
    "mutation",
    [
        lambda c: c.update(gold={}),
        lambda c: c["query_options"].update(artifact_dir="escape"),
        lambda c: c.update(requires_inference=False),
        lambda c: c["query_options"].update(applicability_rules={}, applicability_decisions={}),
        lambda c: c.update(category=[]),
    ],
)
def test_reject_invalid_envelope_and_label_leaks(mutation):
    case = _case()
    mutation(case)
    with pytest.raises(ValueError):
        smoke.validate_cases({"schema": smoke.SCHEMA, "cases": [case]})


def test_reject_duplicate_cases():
    with pytest.raises(ValueError, match="duplicate"):
        smoke.validate_cases({"schema": smoke.SCHEMA, "cases": [_case(), _case()]})


def test_partial_cached_snapshot_does_not_pass_inventory(tmp_path):
    model = {"name": "example/model", "revision": "a" * 40}
    root = tmp_path / "models--example--model" / "snapshots" / model["revision"]
    root.mkdir(parents=True)
    for name in ("config.json", "tokenizer_config.json", "tokenizer.json"):
        (root / name).write_text("{}")
    (root / "model.safetensors.index.json").write_text(
        json.dumps({"weight_map": {"a": "first.safetensors", "b": "second.safetensors"}})
    )
    (root / "first.safetensors").write_bytes(b"synthetic")
    report = smoke._snapshot_inventory(tmp_path, model)
    assert report["missing"] == ["second.safetensors"]
    (root / "second.safetensors").write_bytes(b"synthetic")
    assert smoke._snapshot_inventory(tmp_path, model)["status"] == "PRESENT_UNVERIFIED"
    # Another cached revision must not satisfy this pin.
    assert (
        smoke._snapshot_inventory(tmp_path, dict(model, revision="b" * 40))["status"] == "MISSING"
    )


def test_cache_overrides_match_transformers_and_hub(monkeypatch, tmp_path):
    monkeypatch.setenv("TRANSFORMERS_CACHE", str(tmp_path / "transformers"))
    monkeypatch.setenv("HF_HUB_CACHE", str(tmp_path / "hub"))
    assert smoke._cache_root() == tmp_path / "transformers"
    assert smoke._cache_root(transformers=False) == tmp_path / "hub"


def test_preflight_reports_absence_and_pin_mismatch_without_loading_models(monkeypatch, tmp_path):
    def version(name):
        if name == "torch":
            return "0.0.0"
        raise smoke.metadata.PackageNotFoundError(name)

    monkeypatch.setattr(smoke.metadata, "version", version)
    monkeypatch.setattr(smoke, "_cache_root", lambda **kwargs: tmp_path / "cache")
    monkeypatch.setattr(
        smoke.subprocess, "run", lambda *a, **kw: SimpleNamespace(returncode=0, stdout="GPU")
    )
    monkeypatch.setattr(
        smoke, "_make_pipeline", lambda *a: pytest.fail("inventory must not load models")
    )
    report = smoke.preflight(
        project_file=ROOT / "pyproject.toml",
        index_dir=tmp_path / "index",
        graph_dir=tmp_path / "graph",
        graph_config=ROOT / "configs/retrieval/c1_full.json",
    )
    assert report["status"] == "BLOCKED"
    assert any("torch==2.6.0" in reason for reason in report["blockers"])
    assert all(m["status"] == "MISSING" for m in report["models"])
    assert len(report["models"]) == 4
    assert report["files"][-1]["sha256"]


def test_live_qa_receipts_replay_and_errors_do_not_drop_later_cases(tmp_path):
    cases = [_case(case_id="broken", question="raise"), _case()]
    before = copy.deepcopy(cases)
    result = smoke.execute_cases(_pipeline(), cases, tmp_path)
    assert result["status"] == "FAILED"
    failed, success = result["records"]
    assert failed["replay"] == "EXCEPTION_RECEIPT_ONLY"
    assert failed["error"]["type"] == "RuntimeError"
    assert success["generation_completed"] and success["nli_completed"]
    assert success["replay"] == "REPLAY_MATCH"
    assert success["status"] == "EXECUTED_PENDING_REVIEW"
    assert len((tmp_path / "records.jsonl").read_text(encoding="utf-8").splitlines()) == 2
    assert len(json.loads((tmp_path / "evaluation_cases.json").read_text())) == 2
    assert cases == before


def test_early_abstention_does_not_count_as_real_inference(tmp_path):
    result = smoke.execute_cases(_pipeline(terminal=True), [_case()], tmp_path)
    assert result["status"] == "INCOMPLETE"
    assert result["records"][0]["status"] == "INCOMPLETE"
    assert result["records"][0]["replay"] == "REPLAY_MATCH"
    assert "point_date" in result["missing_categories"]


@pytest.mark.parametrize("failure", ["generator", "tokenizer"])
def test_backend_failure_cannot_pass_even_negative_case(tmp_path, failure):
    result = smoke.execute_cases(
        _pipeline(failure=failure), [_case("insufficient_evidence")], tmp_path
    )
    assert result["status"] == "FAILED"
    assert result["records"][0]["backend_errors"]
    assert result["records"][0]["replay"] == "REPLAY_MATCH"


@pytest.mark.parametrize("failure", ["corrupt", "missing", "unreadable_checksum"])
@pytest.mark.parametrize("include_success", [False, True])
def test_receipt_failures_remain_in_evaluator_export(
    tmp_path, monkeypatch, failure, include_success
):
    pipeline = _pipeline()
    run = pipeline.run
    expected_checksum = None

    def fail_receipt(*args, **kwargs):
        nonlocal expected_checksum
        if args[0] != "broken receipt":
            return run(*args, **kwargs)
        if failure == "missing":
            raise RuntimeError("failed before receipt creation")
        result = run(*args, **kwargs)
        expected_checksum = result["trace"]["artifact_manifest"]["sha256"]
        if failure == "unreadable_checksum":
            (kwargs["artifact_dir"] / "manifest.sha256").unlink()
            raise RuntimeError("failed after receipt creation")
        (kwargs["artifact_dir"] / "manifest.json").write_text("{}")
        return result

    pipeline.run = fail_receipt
    cases = [_case(case_id="broken", question="broken receipt")]
    if include_success:
        cases.append(_case(case_id="healthy"))
    result = smoke.execute_cases(pipeline, cases, tmp_path)
    assert result["status"] == "FAILED"
    assert result["records"][0]["receipt_error"]
    exported = json.loads((tmp_path / "evaluation_cases.json").read_text())
    assert [c["case_id"] for c in exported] == [c["case_id"] for c in cases]
    if failure == "corrupt":
        assert exported[0]["receipt"]["manifest_sha256"] == expected_checksum
    else:
        assert exported[0]["receipt"]["manifest_sha256"] == "UNAVAILABLE"
    assert exported[0]["receipt"] == result["records"][0]["receipt"]
    directory, evaluation = run_evaluation(
        exported,
        tmp_path / "evaluation",
        gold_path=gold_file(
            tmp_path / "gold.json", [dict(labelled_case(), case_id=c["case_id"]) for c in cases]
        ),
    )
    assert evaluation["status"] == "FAILED"
    assert evaluation["gold_error"] is None
    assert evaluation["summary"]["record_count"] == len(cases)
    metric = evaluation["summary"]["systems"]["C1"]["metrics"]["answer_requirement_recall"]
    assert metric["total_queries"] == len(cases)
    # Failed execution contributes zero recall; the healthy output has no QA review yet.
    assert metric["eligible_queries"] == 1
    assert metric["numerator"] == 0 and metric["denominator"] == 2
    decisions = evaluation["summary"]["systems"]["C1"]["metrics"]["status_accuracy"]
    assert decisions["total_queries"] == decisions["eligible_queries"] == len(cases)
    assert decisions["denominator"] == len(cases)
    rows = [json.loads(line) for line in (directory / "records.jsonl").read_text().splitlines()]
    assert rows[0]["execution_error"] is not None
    if include_success:
        assert rows[1]["execution_error"] is None
        assert result["records"][1]["replay"] == "REPLAY_MATCH"


def test_exception_receipt_rejects_manifest_rewritten_after_save(tmp_path):
    pipeline = _pipeline()
    run = pipeline.run

    def tamper_then_fail(*args, **kwargs):
        run(*args, **kwargs)
        path = kwargs["artifact_dir"] / "manifest.json"
        manifest = json.loads(path.read_text(encoding="utf-8"))
        manifest["stages"]["RETRIEVAL"]["reason"] = "TAMPERED"
        path.write_text(json.dumps(manifest), encoding="utf-8")
        raise RuntimeError("failed after receipt creation")

    pipeline.run = tamper_then_fail
    result = smoke.execute_cases(pipeline, [_case()], tmp_path)
    row = result["records"][0]
    assert "checksum mismatch" in row["receipt_error"]["message"]
    assert row["receipt"]["manifest_sha256"] == "UNAVAILABLE"


def test_prompt_budget_abstention_is_not_a_backend_failure(tmp_path):
    result = smoke.execute_cases(
        _pipeline(failure="prompt"), [_case("insufficient_evidence")], tmp_path
    )
    row = result["records"][0]
    assert row["response"]["reason_code"] == "PROMPT_BUDGET_EXCEEDED"
    assert row["backend_errors"] == []
    assert row["handled_backend_errors"][0]["type"] == "PromptBudgetError"
    assert row["status"] == "EXECUTED_PENDING_REVIEW"


def test_preflight_enforces_version_ranges(monkeypatch, tmp_path):
    installed = {
        "sentence-transformers": "4.1.0",
        "bm25s": "0.3.11",
        "torch": "2.6.0+cu124",
    }
    monkeypatch.setattr(
        smoke.metadata,
        "version",
        lambda name: installed.get(name) or pytest.fail(f"unexpected lookup {name}"),
    )
    monkeypatch.setattr(smoke, "_cache_root", lambda **kwargs: tmp_path / "cache")
    monkeypatch.setattr(
        smoke.subprocess, "run", lambda *a, **kw: SimpleNamespace(returncode=0, stdout="")
    )
    project = tmp_path / "pyproject.toml"
    project.write_text(
        "[project]\n"
        'dependencies = ["bm25s>=0.3.11,<0.4", "bs4>=0.0.2"]\n'
        "[project.optional-dependencies]\n"
        'generation = ["torch==2.6.0"]\n'
        'dense = ["sentence-transformers>=5.7,<6"]\n',
        encoding="utf-8",
    )
    report = smoke.preflight(
        project_file=project,
        index_dir=tmp_path / "index",
        graph_dir=tmp_path / "graph",
        graph_config=ROOT / "configs/retrieval/c1_full.json",
    )
    checks = {row["requirement"]: row["check"] for row in report["packages"]}
    assert checks == {
        "torch==2.6.0": "EXACT_PIN",
        "sentence-transformers>=5.7,<6": "VERSION_RANGE",
        "bm25s>=0.3.11,<0.4": "VERSION_RANGE",
    }
    mismatched = [r for r in report["blockers"] if r.startswith("dependency")]
    assert mismatched == ["dependency missing or version mismatch: sentence-transformers>=5.7,<6"]


def test_run_rewrites_query_plans_with_runtime_aliases(tmp_path, monkeypatch):
    monkeypatch.setenv("HF_HUB_OFFLINE", "0")
    monkeypatch.setenv("TRANSFORMERS_OFFLINE", "0")
    monkeypatch.setattr(smoke, "preflight", lambda **kw: {"blockers": []})
    pipeline = _pipeline()
    pipeline.retriever.document_aliases = {"45/2019/QH14": ["Bộ luật Lao động"]}
    monkeypatch.setattr(smoke, "_make_pipeline", lambda *a: pipeline)
    common = [
        "--cases",
        str(DRAFT),
        "--index-dir",
        str(tmp_path / "index"),
        "--graph-dir",
        str(tmp_path / "graph"),
        "--graph-config",
        str(ROOT / "configs/retrieval/c1_full.json"),
    ]
    smoke.main([*common, "--output-root", str(tmp_path / "preflight")])
    smoke.main([*common, "--output-root", str(tmp_path / "run"), "--run"])

    def plans(root):
        path = next((tmp_path / root).glob("*/query_plans.json"))
        return json.loads(path.read_text(encoding="utf-8"))

    assert {p["compiled_with"] for p in plans("preflight")} == {
        "PRELIMINARY_WITHOUT_DOCUMENT_ALIASES"
    }
    executed = plans("run")
    assert {p["compiled_with"] for p in executed} == {"RUNTIME_DOCUMENT_ALIASES"}
    assert all(p["document_aliases_sha256"] for p in executed)


def test_completed_synthetic_orchestration_still_requires_independent_review(tmp_path):
    result = smoke.execute_cases(
        _pipeline(), [_case(c) for c in sorted(smoke.CATEGORIES)], tmp_path
    )
    assert result["status"] == "EXECUTED_PENDING_REVIEW"
    assert result["legal_quality"] == "NOT_EVALUATED"
    assert result["missing_categories"] == []
    assert all(r["review_status"] == "PENDING" for r in result["records"])
    assert all(
        r["models"]["generator_model_before"]["name"] == "synthetic-step4"
        for r in result["records"]
    )


@pytest.mark.parametrize("run", [False, True])
def test_blocked_cli_persists_report_and_does_not_construct_backend(tmp_path, monkeypatch, run):
    monkeypatch.setenv("HF_HUB_OFFLINE", "0")
    monkeypatch.setenv("TRANSFORMERS_OFFLINE", "0")
    monkeypatch.setattr(smoke, "preflight", lambda **kw: {"blockers": ["missing index"]})
    monkeypatch.setattr(
        smoke, "_make_pipeline", lambda *a: pytest.fail("blocked run loaded models")
    )
    args = [
        "--cases",
        str(DRAFT),
        "--index-dir",
        str(tmp_path / "index"),
        "--graph-dir",
        str(tmp_path / "graph"),
        "--graph-config",
        str(ROOT / "configs/retrieval/c1_full.json"),
        "--output-root",
        str(tmp_path / "runs"),
    ]
    if run:
        args.append("--run")
    with pytest.raises(SystemExit) as error:
        smoke.main(args)
    assert error.value.code == 2
    report = json.loads(next((tmp_path / "runs").glob("*/run.json")).read_text())
    assert report["status"] == "BLOCKED"
    assert report["legal_quality"] == "NOT_EVALUATED"
    assert next((tmp_path / "runs").glob("*/query_plans.json")).is_file()


def test_initialization_error_is_saved_as_failed(tmp_path, monkeypatch):
    monkeypatch.setenv("HF_HUB_OFFLINE", "0")
    monkeypatch.setenv("TRANSFORMERS_OFFLINE", "0")
    monkeypatch.setattr(smoke, "preflight", lambda **kw: {"blockers": []})

    def fail(*args):
        raise RuntimeError("synthetic corrupt bundle")

    monkeypatch.setattr(smoke, "_make_pipeline", fail)
    with pytest.raises(SystemExit):
        smoke.main(
            [
                "--cases",
                str(DRAFT),
                "--index-dir",
                str(tmp_path / "index"),
                "--graph-dir",
                str(tmp_path / "graph"),
                "--graph-config",
                str(ROOT / "configs/retrieval/c1_full.json"),
                "--output-root",
                str(tmp_path / "runs"),
                "--run",
            ]
        )
    report = json.loads(next((tmp_path / "runs").glob("*/run.json")).read_text())
    assert report["status"] == "FAILED"
    assert report["error"]["message"] == "synthetic corrupt bundle"


@pytest.mark.parametrize("run", [False, True])
def test_cli_ready_inventory_does_not_claim_quality(tmp_path, monkeypatch, run):
    monkeypatch.setenv("HF_HUB_OFFLINE", "0")
    monkeypatch.setenv("TRANSFORMERS_OFFLINE", "0")
    monkeypatch.setattr(smoke, "preflight", lambda **kw: {"blockers": []})

    def pipeline(*args):
        assert run, "preflight-only command must not initialize models"
        assert smoke.os.environ["HF_HUB_OFFLINE"] == "1"
        assert smoke.os.environ["TRANSFORMERS_OFFLINE"] == "1"
        return _pipeline()

    monkeypatch.setattr(smoke, "_make_pipeline", pipeline)
    args = [
        "--cases",
        str(DRAFT),
        "--index-dir",
        str(tmp_path / "index"),
        "--graph-dir",
        str(tmp_path / "graph"),
        "--graph-config",
        str(ROOT / "configs/retrieval/c1_full.json"),
        "--output-root",
        str(tmp_path / "runs"),
    ]
    if run:
        args.append("--run")
    smoke.main(args)
    report = json.loads(next((tmp_path / "runs").glob("*/run.json")).read_text())
    assert report["status"] == ("EXECUTED_PENDING_REVIEW" if run else "PREFLIGHT_ONLY")
    assert report["legal_quality"] == "NOT_EVALUATED"
    if run:
        assert len(report["records"]) == 7
        assert all(r["replay"] == "REPLAY_MATCH" for r in report["records"])
