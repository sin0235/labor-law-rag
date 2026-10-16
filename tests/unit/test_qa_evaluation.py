"""Independent synthetic labels for evaluator logic, not legal benchmark gold."""

from __future__ import annotations

import copy
import hashlib
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from labor_law_rag.evaluation import qa_evaluation
from labor_law_rag.evaluation.qa_evaluation import main, run_evaluation
from labor_law_rag.evaluation.qa_metrics import (
    GOLD_SCHEMA,
    evaluate_observation,
    ratio,
    risk_coverage,
    summarize,
    validate_gold,
)
from labor_law_rag.evaluation.qa_projection import project_record
from labor_law_rag.generation.qa import QAPipeline, Qwen3AWQGenerator
from labor_law_rag.generation.replay import load_record
from labor_law_rag.retrieval.reranker import select_b0_context
from tests.unit.test_c1_support_v2 import fixture
from tests.unit.test_evidence_qa_regressions import ControlledNLI
from tests.unit.test_qa_replay import Generator, retrieval


def pipeline(output, *, failure=None):
    return QAPipeline(
        None,
        system="C1",
        generator=Generator(output, failure=failure),
        semantic_verifier=ControlledNLI("entailment"),
    )


def labelled_case(*, history=False, output_hash=None):
    # Expected source, role, scope, claims and requirements are specified separately
    # from producer obligations and NLI scores. Hash binding is not label derivation.
    slots = []
    for i in (1, 2):
        slots.append(
            {
                "source_entity_id": f"version-{i}",
                "issue_id": "issue-1",
                "role": "DIRECT_RULE" if history or i == 1 else "CONDITION_EXCEPTION",
                "temporal_scope": {
                    "kind": "INTERVAL",
                    "start_inclusive": "2024-01-01" if i == 1 else "2024-01-06",
                    "end_exclusive": "2024-01-06" if i == 1 else "2024-01-11",
                }
                if history
                else {"kind": "POINT", "legal_as_of": "2024-01-01"},
            }
        )
    value = {
        "case_id": "q1",
        "system": "C1",
        "evidence": {"alternatives": [slots]},
        "requirements": [
            {"requirement_id": "rule", "temporal": history},
            {"requirement_id": "exception-or-later", "temporal": history},
        ],
        "decision": {"status": "ANSWERED", "reason_code": None},
    }
    if output_hash is not None:
        value["qa_review"] = {
            "output_sha256": output_hash,
            "answer_correct": True,
            "claims": [
                {
                    "claim_id": "c-0",
                    "correct": True,
                    "supported": True,
                    "requirement_ids": ["rule"],
                },
                {
                    "claim_id": "c-1",
                    "correct": True,
                    "supported": True,
                    "requirement_ids": ["exception-or-later"],
                },
            ],
            "citations": [
                {
                    "evidence_id": "E1",
                    "correct": True,
                    "classification": "SUPPORTING",
                    "requirement_ids": ["rule"],
                },
                {
                    "evidence_id": "E2",
                    "correct": True,
                    "classification": "SUPPORTING",
                    "requirement_ids": ["exception-or-later"],
                },
            ],
        }
    return value


def gold_file(path, rows):
    envelope = {"schema": GOLD_SCHEMA, "evaluation_mode": "SYNTHETIC", "cases": rows}
    path.write_text(json.dumps(envelope), encoding="utf-8")
    return path


def observe(tmp_path, *, history=False, omit=False, failure=None):
    context, packet, output = fixture(history)
    if omit:
        output["claims"].pop()
        output["support_groups"].pop()
    pipe = pipeline(output, failure=failure)
    result = pipe.run_from_retrieval(retrieval(context, packet), artifact_dir=tmp_path / "receipt")
    _, data = load_record(tmp_path / "receipt")
    return project_record(data), data, result


@pytest.mark.parametrize("history", [False, True])
def test_actual_receipt_projects_without_losing_binding_and_scores(tmp_path, history):
    observation, data, _ = observe(tmp_path, history=history)
    gold = labelled_case(history=history, output_hash=observation["output_sha256"])
    validate_gold({"schema": GOLD_SCHEMA, "evaluation_mode": "SYNTHETIC", "cases": [gold]})
    metrics = evaluate_observation(observation, gold)["metrics"]
    for name in (
        "complete_evidence_in_budget",
        "role_recall",
        "temporal_coverage",
        "generated_claim_support",
        "answer_requirement_recall",
        "citation_completeness",
        "status_accuracy",
    ):
        assert metrics[name]["value"] == 1, name
    assert metrics["span_grounded_recall"]["reason"] == "MISSING_SPAN_GOLD"
    assert metrics["retrieval.article_recall@10"]["status"] == "NOT_COMPUTED"
    assert (
        observation["evidence"][0]["provenance"]
        == data["packet"]["selected_evidence"][0]["provenance"]
    )


def test_correct_but_incomplete_claims_are_not_a_complete_answer(tmp_path):
    obs, _, _ = observe(tmp_path, omit=True)
    gold = labelled_case(output_hash=obs["output_sha256"])
    gold["qa_review"]["claims"].pop()
    gold["qa_review"]["citations"] = []
    scores = evaluate_observation(obs, gold)
    assert scores["decision_layer"] == "VERIFICATION"
    assert scores["metrics"]["generated_claim_correctness"]["value"] == 1
    assert scores["metrics"]["generated_requirement_recall"]["value"] == 0.5
    assert scores["metrics"]["answer_requirement_recall"]["value"] == 0
    # Even an externally supplied ANSWERED result needs every independent requirement.
    obs["response"]["status"] = "ANSWERED"
    assert evaluate_observation(obs, gold)["metrics"]["answer_requirement_recall"]["value"] == 0.5


def test_nli_pass_is_not_independent_correctness_and_provenance_is_not_support(tmp_path):
    obs, _, _ = observe(tmp_path)
    gold = labelled_case(output_hash=obs["output_sha256"])
    gold["qa_review"]["claims"][1].update(correct=False, supported=False)
    gold["qa_review"]["answer_correct"] = False
    gold["qa_review"]["citations"][1]["classification"] = "PROVENANCE"
    metrics = evaluate_observation(obs, gold)["metrics"]
    assert obs["trace"]["verification"]["verdict"] == "PASS"
    assert metrics["unsupported_claim_rate"]["value"] == 0.5
    assert metrics["answer_correctness"]["value"] == 0
    assert metrics["citation_correctness"]["value"] == 1
    assert metrics["citation_completeness"]["value"] == 0.5


@pytest.mark.parametrize(
    "mutation,reason",
    [
        ("hash", "OUTPUT_REVIEW_HASH_MISMATCH"),
        ("partial", "INCOMPLETE_CLAIMS_LABELS"),
        ("missing", "MISSING_OUTPUT_REVIEW"),
    ],
)
def test_missing_or_stale_annotations_never_become_zero_or_pass(tmp_path, mutation, reason):
    obs, _, _ = observe(tmp_path)
    gold = labelled_case(output_hash=obs["output_sha256"])
    if mutation == "hash":
        gold["qa_review"]["output_sha256"] = "0" * 64
    elif mutation == "partial":
        gold["qa_review"]["claims"].pop()
    else:
        del gold["qa_review"]
    metrics = evaluate_observation(obs, gold)["metrics"]
    assert metrics["generated_claim_correctness"]["reason"] == reason
    assert metrics["generated_claim_correctness"]["value"] is None
    assert metrics["complete_evidence_in_budget"]["value"] == 1


@pytest.mark.parametrize(
    "mutation",
    [
        "wrong-version",
        "wrong-issue",
        "wrong-role",
        "wrong-date",
        "history-gap",
        "budget",
        "missing-mapping",
    ],
)
def test_evidence_perturbations_and_budget(tmp_path, mutation):
    history = mutation == "history-gap"
    obs, _, _ = observe(tmp_path, history=history)
    gold = labelled_case(history=history)
    row = obs["evidence"][1]
    if mutation == "wrong-version":
        row["source_entity_id"] = "other-version"
    elif mutation == "wrong-issue":
        row["issue_id"] = "other-issue"
    elif mutation == "wrong-role":
        row["roles"] = ["DIRECT_RULE"]
    elif mutation == "wrong-date":
        row["temporal_scopes"][0]["legal_as_of"] = "2024-01-02"
    elif history:
        row["temporal_scopes"][0]["start_inclusive"] = "2024-01-07"
    elif mutation == "budget":
        obs["tokens"] = obs["token_budget"] + 1
    else:
        obs["mapping_error"] = "MISSING_SELECTED_EVIDENCE_MAPPING"
    scores = evaluate_observation(obs, gold)["metrics"]
    assert scores["complete_evidence_in_budget"]["value"] == (
        None if mutation == "missing-mapping" else 0
    )


def test_alternative_sets_are_not_combined_and_adjacent_intervals_can_cover(tmp_path):
    obs, _, _ = observe(tmp_path, history=True)
    gold = labelled_case(history=True)
    original = gold["evidence"]["alternatives"][0]
    alternatives = [
        [original[0], dict(original[1], source_entity_id="missing-B")],
        [dict(original[0], source_entity_id="missing-A"), original[1]],
    ]
    gold["evidence"]["alternatives"] = alternatives
    assert evaluate_observation(obs, gold)["metrics"]["complete_evidence_in_budget"]["value"] == 0
    gold["evidence"]["alternatives"].append(original)
    assert evaluate_observation(obs, gold)["metrics"]["complete_evidence_in_budget"]["value"] == 1
    obs["evidence"][1]["source_entity_id"] = "version-1"
    gold["evidence"]["alternatives"] = [
        [
            dict(
                original[0],
                temporal_scope={
                    "kind": "INTERVAL",
                    "start_inclusive": "2024-01-01",
                    "end_exclusive": "2024-01-11",
                },
            )
        ]
    ]
    assert evaluate_observation(obs, gold)["metrics"]["temporal_coverage"]["value"] == 1


@pytest.mark.parametrize("mutation", [None, "unit", "text", "span"])
def test_source_spans_are_bound_to_exact_text_and_unit(tmp_path, mutation):
    obs, _, _ = observe(tmp_path)
    gold = labelled_case()
    for i, slot in enumerate(gold["evidence"]["alternatives"][0], 1):
        text = f"SOURCE_{i} synthetic assertion"
        slot["source_span"] = {
            "unit_id": f"unit-{i}",
            "start": 0,
            "end": 8,
            "text_sha256": hashlib.sha256(text.encode()).hexdigest(),
            "span_sha256": hashlib.sha256(f"SOURCE_{i}".encode()).hexdigest(),
        }
    if mutation == "unit":
        obs["evidence"][1]["unit_id"] = "different-unit"
    elif mutation == "text":
        obs["evidence"][1]["text_raw"] += " changed"
    elif mutation == "span":
        gold["evidence"]["alternatives"][0][1]["source_span"]["span_sha256"] = "0" * 64
    metrics = evaluate_observation(obs, gold)["metrics"]
    assert metrics["span_grounded_recall"]["value"] == (1 if mutation is None else 0.5)


def test_ordered_paths_require_issue_edges_and_direction(tmp_path):
    obs, _, _ = observe(tmp_path)
    steps = [
        {"edge_id": "e1", "edge_type": "REFERENCES", "traversal_direction": "OUTGOING"},
        {"edge_id": "e2", "edge_type": "REFERENCES", "traversal_direction": "OUTGOING"},
    ]
    gold = labelled_case()
    gold["evidence"]["paths"] = [{"issue_id": "issue-1", "steps": steps}]
    obs["paths"] = [{"issue_id": "issue-1", "path": {"steps": copy.deepcopy(steps)}}]
    assert evaluate_observation(obs, gold)["metrics"]["ordered_path_recall"]["value"] == 1
    obs["paths"][0]["path"]["steps"].reverse()
    assert evaluate_observation(obs, gold)["metrics"]["ordered_path_recall"]["value"] == 0
    assert evaluate_observation(obs, gold)["metrics"]["complete_evidence_in_budget"]["value"] == 0
    obs["path_mapping_error"] = True
    assert (
        evaluate_observation(obs, gold)["metrics"]["complete_evidence_in_budget"]["reason"]
        == "MISSING_ORDERED_PATH_MAPPING"
    )


def test_retrieval_metrics_remain_distinct_from_final_set(tmp_path):
    obs, _, _ = observe(tmp_path)
    obs["retrieval"]["reranked_candidates"] = [
        {"rank": 1, "source_entity_id": "version-1", "reranker_score": 0.9},
        {"rank": 2, "source_entity_id": "version-2", "reranker_score": 0.8},
    ]
    obs["evidence"].pop()
    gold = labelled_case()
    gold["retrieval"] = {
        "relevant_articles": ["article-1", "article-2"],
        "ndcg_relevance_mode": "binary",
    }
    mapping = {"version-1": "article-1", "version-2": "article-2"}
    metrics = evaluate_observation(obs, gold, mapping)["metrics"]
    assert metrics["retrieval.article_recall@10"]["value"] == 1
    assert metrics["complete_evidence_in_budget"]["value"] == 0
    assert (
        evaluate_observation(obs, gold)["metrics"]["retrieval.article_recall@10"]["reason"]
        == "MISSING_ARTICLE_MAPPING"
    )


def test_confidence_curve_groups_ties_and_keeps_errors_in_coverage_denominator():
    records = [
        {
            "status": "ANSWERED",
            "confidence": {"value": 0.8, "policy": "independent-v1", "higher_is_better": True},
            "metrics": {"answer_correctness": ratio(int(correct), 1)},
        }
        for correct in (True, False)
    ] + [{"status": "ERROR"}]
    curve = risk_coverage(records)
    assert len(curve["points"]) == 1
    assert curve["points"][0]["risk"]["value"] == 0.5
    assert curve["points"][0]["coverage"]["value"] == 2 / 3
    del records[0]["confidence"]
    assert risk_coverage(records)["reason"] == "MISSING_DEFINED_CONFIDENCE"


@pytest.mark.parametrize(
    "mutation",
    ["schema", "duplicate", "bool-label", "unknown-requirement", "empty-set", "bad-scope"],
)
def test_invalid_gold_rejected(mutation):
    label = labelled_case(output_hash="a" * 64)
    gold = {"schema": GOLD_SCHEMA, "evaluation_mode": "SYNTHETIC", "cases": [label]}
    if mutation == "schema":
        gold["schema"] = "v0"
    elif mutation == "duplicate":
        gold["cases"].append(copy.deepcopy(label))
    elif mutation == "bool-label":
        label["qa_review"]["claims"][0]["correct"] = 1
    elif mutation == "unknown-requirement":
        label["qa_review"]["claims"][0]["requirement_ids"] = ["invented"]
    elif mutation == "empty-set":
        label["evidence"]["alternatives"] = [[]]
    else:
        label["evidence"]["alternatives"][0][0]["temporal_scope"] = {
            "kind": "POINT",
            "legal_as_of": "invalid",
        }
    with pytest.raises((ValueError, TypeError)):
        validate_gold(gold)


def test_all_execution_outputs_are_durable_before_gold_open(tmp_path, monkeypatch):
    context, packet, output = fixture()
    frozen = retrieval(context, packet)
    before = copy.deepcopy(frozen)
    cases = [{"case_id": key, "system": "C1", "retrieval_result": frozen} for key in ("q1", "q2")]
    gold_path = gold_file(tmp_path / "gold.json", [labelled_case()])
    calls = []

    class SpyPipeline:
        def run_from_retrieval(self, value, *, artifact_dir):
            assert value == before
            assert not calls  # gold has not been opened
            return pipeline(output).run_from_retrieval(value, artifact_dir=artifact_dir)

    reader = qa_evaluation._read_json

    def read_gold(path):
        calls.append(path)
        root = next((tmp_path / "runs").iterdir())
        assert len(list((root / "outputs").glob("*.json"))) == 2
        assert len((root / "execution.jsonl").read_text().splitlines()) == 2
        return reader(path)

    monkeypatch.setattr(qa_evaluation, "_read_json", read_gold)
    run_dir, run = run_evaluation(
        cases, tmp_path / "runs", gold_path=gold_path, pipelines={"C1": SpyPipeline()}
    )
    assert calls == [gold_path] and frozen == before
    assert run["status"] == "SUCCEEDED"
    assert run["summary"]["record_count"] == 2
    metric = run["summary"]["systems"]["C1"]["metrics"]["complete_evidence_in_budget"]
    assert metric["eligible_queries"] == 1 and metric["total_queries"] == 2
    assert all((run_dir / p).is_file() for p in run["output_hashes"])


def test_model_error_and_missing_receipt_remain_in_denominators(tmp_path):
    context, packet, output = fixture()
    cases = [
        {"case_id": "q1", "system": "C1", "retrieval_result": retrieval(context, packet)},
        {
            "case_id": "missing",
            "system": "C1",
            "receipt": {"directory": str(tmp_path / "missing"), "manifest_sha256": "0" * 64},
        },
    ]
    gold = [labelled_case(), dict(labelled_case(), case_id="missing")]
    directory, run = run_evaluation(
        cases,
        tmp_path / "runs",
        gold_path=gold_file(tmp_path / "gold.json", gold),
        pipelines={"C1": pipeline(output, failure="generator")},
    )
    assert run["status"] == "FAILED"
    metric = run["summary"]["systems"]["C1"]["metrics"]["answer_requirement_recall"]
    assert metric["total_queries"] == metric["eligible_queries"] == 2
    assert metric["numerator"] == 0 and metric["denominator"] == 4
    rows = [json.loads(line) for line in (directory / "records.jsonl").read_text().splitlines()]
    assert rows[0]["reason_code"] == "GENERATOR_UNAVAILABLE"
    assert rows[0]["decision_layer"] == "GENERATION"
    assert rows[1]["execution_error"] is not None


def test_cli_rescores_receipts_and_preserves_output_review_binding(tmp_path, capsys):
    obs, _, result = observe(tmp_path)
    case = {
        "case_id": "q1",
        "system": "C1",
        "receipt": {
            "directory": "receipt",
            "manifest_sha256": result["trace"]["artifact_manifest"]["sha256"],
        },
    }
    (tmp_path / "cases.json").write_text(json.dumps([case]), encoding="utf-8")
    gold_file(tmp_path / "gold.json", [labelled_case(output_hash=obs["output_sha256"])])
    main(
        [
            "--cases",
            str(tmp_path / "cases.json"),
            "--gold",
            str(tmp_path / "gold.json"),
            "--output-root",
            str(tmp_path / "runs"),
        ]
    )
    reported = json.loads(capsys.readouterr().out)
    assert reported["status"] == "SUCCEEDED"
    summary = json.loads((Path(reported["run_dir"]) / "summary.json").read_text())
    assert summary["systems"]["C1"]["metrics"]["answer_requirement_recall"]["macro_value"] == 1


def test_invalid_gold_saves_failed_report_after_execution(tmp_path):
    context, packet, output = fixture()
    gold = tmp_path / "gold.json"
    gold.write_text('{"schema":1,"schema":2}', encoding="utf-8")
    directory, run = run_evaluation(
        [{"case_id": "q1", "system": "C1", "retrieval_result": retrieval(context, packet)}],
        tmp_path / "runs",
        gold_path=gold,
        pipelines={"C1": pipeline(output)},
    )
    assert run["status"] == "FAILED" and run["gold_error"]
    assert (directory / "receipts" / "case_0000" / "manifest.json").is_file()
    assert run["summary"]["systems"]["C1"]["metrics"]["answered"]["macro_value"] == 1


def test_paired_summary_requires_same_execution_settings():
    rows = [
        {
            "case_id": "q1",
            "system": s,
            "status": "INSUFFICIENT_EVIDENCE",
            "paired_comparable": False,
            "metrics": {"answer_requirement_recall": ratio(i, 1)},
        }
        for i, s in enumerate(("B0", "C1"))
    ]
    assert summarize(rows)["paired"]["answer_requirement_recall"]["status"] == "NOT_COMPUTED"
    for row in rows:
        row["paired_comparable"] = True
        row["paired_requirements_comparable"] = True
    assert summarize(rows)["paired"]["answer_requirement_recall"]["c1_minus_b0"] == 1


def test_annotation_hash_changes_when_source_evidence_changes(tmp_path):
    obs, data, _ = observe(tmp_path)
    data["packet"]["selected_evidence"][0]["text_raw"] += " altered premise"
    assert project_record(data)["output_sha256"] != obs["output_sha256"]


def test_partial_temporal_reviews_do_not_hide_unlabelled_claims(tmp_path):
    obs, _, _ = observe(tmp_path, history=True)
    label = labelled_case(history=True, output_hash=obs["output_sha256"])
    label["qa_review"]["claims"][0]["temporal_correct"] = True
    assert (
        evaluate_observation(obs, label)["metrics"]["temporal_claim_correctness"]["reason"]
        == "INCOMPLETE_TEMPORAL_LABELS"
    )
    label["qa_review"]["claims"][1]["temporal_correct"] = False
    assert evaluate_observation(obs, label)["metrics"]["temporal_claim_correctness"]["value"] == 0.5


@pytest.mark.parametrize(
    "mode", ["malformed", "neutral", "exception", "terminal", "selection", "selection-top-level"]
)
def test_all_failure_receipts_are_preserved_and_scored(tmp_path, mode):
    context, packet, output = fixture()
    frozen = retrieval(context, packet)
    pipe = pipeline(output)
    if mode == "malformed":
        pipe.generator = Generator("{bad json")
    elif mode == "neutral":
        pipe.semantic_verifier = ControlledNLI("neutral")
    elif mode == "exception":

        class BrokenGenerator(Generator):
            def generate(self, context):
                raise RuntimeError("unhandled backend failure")

        pipe.generator = BrokenGenerator(output)
    else:
        frozen = {
            "system": "C1",
            "status": "INSUFFICIENT_EVIDENCE",
            "query_plan": packet["query_plan"],
            "reason_code": "NO_RETRIEVAL_CANDIDATES",
        }
        if mode.startswith("selection"):
            selection = {
                "status": "INSUFFICIENT_EVIDENCE",
                "reason_code": "BUDGET_EXHAUSTED",
                "token_count": 0,
            }
            frozen["reason_code"] = selection["reason_code"]
            frozen["selection"] = selection
            if mode == "selection":
                packet["selection"] = selection
                packet["selected_evidence"] = []
                frozen["evidence_packet"] = packet
    directory, run = run_evaluation(
        [{"case_id": "q1", "system": "C1", "retrieval_result": frozen}],
        tmp_path / "runs",
        pipelines={"C1": pipe},
        gold_path=gold_file(tmp_path / "gold.json", [labelled_case()]),
    )
    row = json.loads((directory / "records.jsonl").read_text())
    assert row["metrics"]["answer_requirement_recall"]["value"] == 0
    assert row["receipt"] is not None
    assert (run["status"] == "FAILED") == (mode == "exception")
    if mode == "terminal":
        assert row["decision_layer"] == "RETRIEVAL"
        assert row["metrics"]["evidence_slot_recall"]["value"] == 0
        assert row["metrics"]["complete_evidence_in_budget"]["value"] == 0
    elif mode.startswith("selection"):
        _, data = load_record(directory / "receipts" / "case_0000")
        assert data["result"]["trace"]["stage"] == "RETRIEVAL"
        assert row["decision_layer"] == "SELECTION"
        assert row["reason_code"] == "BUDGET_EXHAUSTED"


def test_gold_bytes_are_not_read_or_hashed_before_outputs(tmp_path, monkeypatch):
    context, packet, output = fixture()
    gold = gold_file(tmp_path / "gold.json", [labelled_case()])
    read_bytes, read_text = Path.read_bytes, Path.read_text

    def check(path):
        if path == gold:
            root = next((tmp_path / "runs").iterdir())
            assert (root / "execution.jsonl").exists()
            assert len(list((root / "outputs").glob("*.json"))) == 1

    def bytes_spy(path, *args, **kwargs):
        check(path)
        return read_bytes(path, *args, **kwargs)

    def text_spy(path, *args, **kwargs):
        check(path)
        return read_text(path, *args, **kwargs)

    monkeypatch.setattr(Path, "read_bytes", bytes_spy)
    monkeypatch.setattr(Path, "read_text", text_spy)
    run_evaluation(
        [{"case_id": "q1", "system": "C1", "retrieval_result": retrieval(context, packet)}],
        tmp_path / "runs",
        pipelines={"C1": pipeline(output)},
        gold_path=gold,
    )


def test_changed_frozen_retrieval_is_rejected_and_caller_input_is_preserved(tmp_path):
    context, packet, output = fixture()
    frozen = retrieval(context, packet)
    before = copy.deepcopy(frozen)

    class ChangingPipeline:
        def run_from_retrieval(self, value, *, artifact_dir):
            value["index_input_hashes"]["fixture_index"] = "b" * 64
            return pipeline(output).run_from_retrieval(value, artifact_dir=artifact_dir)

    _, run = run_evaluation(
        [{"case_id": "q1", "system": "C1", "retrieval_result": frozen}],
        tmp_path / "runs",
        pipelines={"C1": ChangingPipeline()},
    )
    assert run["status"] == "FAILED"
    assert frozen == before


@pytest.mark.parametrize("mismatch", [None, "budget", "question"])
@pytest.mark.parametrize("shared_lazy_generator", [False, True])
def test_frozen_b0_c1_execution_uses_one_shared_query_and_keeps_b0_flat(
    tmp_path, mismatch, shared_lazy_generator
):
    context, packet, output = fixture()
    c1 = retrieval(context, packet)
    text = "SOURCE_1 synthetic assertion"
    unit = {
        "unit_id": "u1",
        "source_entity_id": "article-v1",
        "version_id": "article-v1",
        "text_raw": text,
        "retrieval_text": text,
        "content_hash": hashlib.sha256(text.encode()).hexdigest(),
        "provenance": {
            "official_source_url": "https://example.org/fixture",
            "artifact_id": "a1",
            "artifact_sha256": "a" * 64,
            "source_locator": "article:1",
        },
    }
    metadata = {
        "unit_id": "u1",
        "source_entity_id": "article-v1",
        "document": {"number": "fixture", "title": "Synthetic"},
        "structure": {"path": ["ARTICLE:1"]},
    }
    b0 = {
        "system": "B0",
        "status": "RETRIEVAL_COMPLETE",
        "query_plan": copy.deepcopy(packet["query_plan"]),
        "context": select_b0_context(
            [
                {
                    "unit_id": "u1",
                    "source_entity_id": "article-v1",
                    "text": text,
                    "reranker_score": 1,
                }
            ],
            SimpleNamespace(encode=lambda text, **kwargs: text.split()),
            token_budget=4096,
        ),
    }
    legacy_output = {
        "claims": [
            {
                "claim_id": "c1",
                "claim_type": "RULE",
                "text": text,
                "evidence_ids": ["E1"],
                "case_fact_ids": [],
                "issue_ids": [],
                "depends_on": [],
            }
        ]
    }
    b0_pipeline = QAPipeline(
        SimpleNamespace(metadata_rows=[metadata], units_by_id={"u1": unit}),
        system="B0",
        generator=Generator(legacy_output),
        semantic_verifier=ControlledNLI("entailment"),
    )
    c1_pipeline = pipeline(output)
    if shared_lazy_generator:

        class LazyGenerator(Qwen3AWQGenerator):
            def count_evidence_tokens(self, context):
                self._config = SimpleNamespace(max_position_embeddings=40960)
                return 10

            def generate(self, context):
                return json.dumps(output if context["schema_version"] == 2 else legacy_output)

        b0_pipeline.generator = c1_pipeline.generator = LazyGenerator()
    if mismatch == "budget":
        b0_pipeline.evidence_token_budget = 2048
    elif mismatch == "question":
        b0["query_plan"]["question"] += " another question"
    b0_gold = dict(
        labelled_case(),
        system="B0",
        evidence={
            "alternatives": [[{"source_entity_id": "article-v1"}]],
            "feasible_in_budget": True,
        },
    )
    directory, run = run_evaluation(
        [
            {"case_id": "q1", "system": "B0", "retrieval_result": b0},
            {"case_id": "q1", "system": "C1", "retrieval_result": c1},
        ],
        tmp_path / "runs",
        pipelines={"B0": b0_pipeline, "C1": c1_pipeline},
        gold_path=gold_file(tmp_path / "gold.json", [b0_gold, labelled_case()]),
    )
    assert run["status"] == "SUCCEEDED"
    rows = [json.loads(line) for line in (directory / "records.jsonl").read_text().splitlines()]
    assert all(r["paired_comparable"] == (mismatch is None) for r in rows)
    delta = run["summary"]["paired"]["complete_evidence_in_budget"]
    assert delta["c1_minus_b0"] == (0 if mismatch is None else None)
    _, data = load_record(directory / "receipts" / "case_0000")
    assert data["context"]["schema_version"] == 1 and "support_obligations" not in data["context"]
    assert rows[0]["metrics"]["role_recall"]["reason"] == "B0_HAS_NO_ROLE_TEMPORAL_BINDING"
    assert rows[0]["metrics"]["feasible_selection_rejection"]["value"] == 0
    assert project_record(data)["selection"]["status"] == "READY"
    assert project_record(data)["tokens"] == 10  # QA count takes priority over selector count.
    if shared_lazy_generator:
        _, c1_data = load_record(directory / "receipts" / "case_0001")
        assert data["runtime"]["generator_model_before"]["max_position_embeddings"] is None
        assert c1_data["runtime"]["generator_model_before"]["max_position_embeddings"] == 40960


@pytest.mark.parametrize("field", ["revision", "tokenizer", "max_new_tokens", "device_map"])
def test_stable_generator_settings_still_gate_pair_comparison(field):
    runtime = {
        "generator_model_before": Qwen3AWQGenerator().model_info,
        "nli_model_before": {"name": "nli", "revision": "pinned"},
        "evidence_token_budget": 4096,
        "threshold_policy": "fixed",
        "prompt_serialization": "canonical-json-v1",
    }
    data = {"runtime": runtime, "retrieval_result": {"query_plan": {"question": "same"}}}
    original = copy.deepcopy(data)
    binding = qa_evaluation._comparison_binding(data)
    assert data == original  # Normalizing a comparison must not alter the receipt.
    runtime["generator_model_before"][field] = "different-setting"
    assert qa_evaluation._comparison_binding(data) != binding


def test_b0_rejected_selection_keeps_tokens_when_qa_exits_before_counting(tmp_path):
    _context, packet, output = fixture()
    selection = select_b0_context(
        [{"unit_id": "u1", "source_entity_id": "a1", "text": "too large", "reranker_score": 1}],
        SimpleNamespace(encode=lambda text, **kwargs: text.split()),
        token_budget=1,
    )
    assert selection["status"] == "BUDGET_EXHAUSTED"
    pipe = QAPipeline(
        SimpleNamespace(metadata_rows=[], units_by_id={}),
        system="B0",
        generator=Generator(output),
        semantic_verifier=ControlledNLI("entailment"),
    )
    pipe.run_from_retrieval(
        {
            "system": "B0",
            "status": "RETRIEVAL_COMPLETE",
            "query_plan": packet["query_plan"],
            "context": selection,
        },
        artifact_dir=tmp_path / "receipt",
    )
    _, data = load_record(tmp_path / "receipt")
    assert data["generator_calls"] == []
    obs = project_record(data)
    assert obs["tokens"] == selection["token_count"] == 0
    assert obs["selection"]["status"] == "BUDGET_EXHAUSTED"
    labels = {"evidence": {"feasible_in_budget": True}}
    scored = evaluate_observation(obs, labels)
    assert scored["metrics"]["feasible_selection_rejection"]["value"] == 1
    assert scored["decision_layer"] == "SELECTION"
