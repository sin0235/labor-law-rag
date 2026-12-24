import json
import math
import types

import pytest

from labor_law_rag.evaluation.scoring import main, score_records


def test_cli_reads_mapping_from_real_dataset_builder(tmp_path):
    from labor_law_rag.evaluation.dataset import build_dataset
    from tests.integration.test_evaluation_dataset import _fixture

    source = tmp_path / "source"
    _fixture(source)
    dataset = tmp_path / "dataset"
    build_dataset(source, dataset)
    predictions = tmp_path / "predictions.jsonl"
    predictions.write_text("")
    output = tmp_path / "scores"
    assert (
        main(
            [
                "--dataset-dir",
                str(dataset),
                "--predictions",
                str(predictions),
                "--output-dir",
                str(output),
            ]
        )
        == 0
    )
    report = json.loads((output / "scoring_report.json").read_text())
    assert report["query_count"] == 19
    assert report["mapping_coverage"]["value"] == 1
    assert report["systems"]["B0"]["macro"]["failure_rate"]["value"] == 1


def _query(query_id: str) -> dict:
    return {
        "query_id": query_id,
        "question": "Câu hỏi thử nghiệm",
        "task_mode": "SNAPSHOT_QA",
    }


def _label(query_id: str, references: list[str], relevant_articles: list[str]) -> dict:
    return {
        "query_id": query_id,
        "references": references,
        "relevant_articles": relevant_articles,
    }


def _prediction(
    query_id: str,
    *,
    system: str = "B0",
    answer: str = "",
    pre_rerank: list[str | None] | None = None,
    post_rerank: list[str | None] | None = None,
    context: list[str | None] | None = None,
    run_status: str = "COMPLETED",
    abstained: bool = False,
    latency_seconds: float | None = None,
) -> dict:
    return {
        "query_id": query_id,
        "system": system,
        "task_mode": "SNAPSHOT_QA",
        "run_status": run_status,
        "abstained": abstained,
        "answer": answer,
        "explanation": "",
        "citations": [],
        "retrieval": {
            "pre_rerank": pre_rerank or [],
            "post_rerank": post_rerank or [],
            "context": context or [],
        },
        "latency_seconds": latency_seconds,
        "reason_code": None,
    }


def _system(report: dict, system: str = "B0") -> dict:
    return report["systems"][system]


def test_unmapped_and_duplicate_candidates_keep_first_mapped_rank():
    report = score_records(
        [_query("q1")],
        [_label("q1", ["căn cứ"], ["gold-a", "gold-b"])],
        [
            _prediction(
                "q1",
                answer="căn cứ",
                pre_rerank=[None, "A", "A", "B"],
                post_rerank=[None, "B"],
                context=[None, "A", "A", "B"],
            )
        ],
        mapping={"gold-a": "A", "gold-b": "B"},
    )

    result = _system(report)
    assert result["per_query"][0]["article_recall_pre_rerank@10"] == 1
    assert result["per_query"][0]["mrr_pre_rerank@10"] == 0.5
    assert result["per_query"][0]["article_presence_context"] == 1
    assert result["macro"]["article_recall_pre_rerank@10"] == {
        "value": 1,
        "denominator": 1,
    }


def test_unmapped_entries_consume_top_ten_ranks():
    report = score_records(
        [_query("q1")],
        [_label("q1", ["đáp án"], ["gold-a"])],
        [_prediction("q1", pre_rerank=[None] * 10 + ["A"])],
        mapping={"gold-a": "A"},
    )

    row = _system(report)["per_query"][0]
    assert row["article_recall_pre_rerank@10"] == 0
    assert row["mrr_pre_rerank@10"] == 0


def test_missing_predictions_remain_in_answer_and_failure_denominators():
    report = score_records(
        [_query("q1"), _query("q2")],
        [
            _label("q1", ["đủ căn cứ"], ["A"]),
            _label("q2", ["đáp án"], ["B"]),
        ],
        [_prediction("q1", answer="đủ căn cứ")],
    )

    result = _system(report)
    assert result["macro"]["token_f1"] == {"value": 0.5, "denominator": 2}
    assert result["macro"]["failure_rate"] == {"value": 0.5, "denominator": 2}
    assert result["macro"]["answer_coverage"] == {"value": 0.5, "denominator": 2}
    assert result["macro"]["article_recall_pre_rerank@10"] == {
        "value": 0,
        "denominator": 2,
    }
    assert result["per_query"][1]["run_status"] == "RUN_FAILURE"
    assert _system(report, "C1")["macro"]["failure_rate"] == {"value": 1, "denominator": 2}
    assert report["benchmark_scope"]["normative_claim"] is False


def test_failure_keeps_retrieval_checkpoint_but_qa_is_zero():
    report = score_records(
        [_query("q1")],
        [_label("q1", ["đáp án"], ["gold-a"])],
        [
            _prediction(
                "q1",
                answer="đáp án",
                pre_rerank=["A"],
                post_rerank=["A"],
                run_status="RUN_FAILURE",
            )
        ],
        mapping={"gold-a": "A"},
    )

    row = _system(report)["per_query"][0]
    assert row["article_recall_pre_rerank@10"] == 1
    assert row["article_recall_post_rerank@10"] == 1
    assert row["token_f1"] == 0
    assert row["rouge_l_f1"] == 0
    assert row["exact_match"] == 0
    assert row["answer_coverage"] == 0
    assert row["failure_rate"] == 1


def test_query_is_scored_separately_for_each_system():
    report = score_records(
        [_query("q1")],
        [_label("q1", ["đáp án"], [])],
        [
            _prediction("q1", system="B0", answer="đáp án"),
            _prediction("q1", system="C1", answer="khác"),
        ],
    )

    assert _system(report, "B0")["per_query"][0]["token_f1"] == 1
    assert _system(report, "C1")["per_query"][0]["token_f1"] == 0


def test_empty_retrieval_denominator_is_reported_as_na():
    report = score_records(
        [_query("q1")],
        [_label("q1", ["đáp án"], [])],
        [],
    )

    result = _system(report)
    assert result["per_query"][0]["article_recall_pre_rerank@10"] is None
    assert result["macro"]["article_recall_pre_rerank@10"] == {
        "value": None,
        "denominator": 0,
    }


def test_multiple_references_choose_the_best_lexical_score():
    report = score_records(
        [_query("q1")],
        [_label("q1", ["một hai ba", "X y"], [])],
        [_prediction("q1", answer="x   Y")],
    )

    row = _system(report)["per_query"][0]
    assert row["token_f1"] == 1
    assert row["rouge_l_f1"] == 1
    assert row["exact_match"] == 1


def test_token_f1_preserves_negation_numbers_and_repeated_tokens():
    report = score_records(
        [_query("q1"), _query("q2"), _query("q3")],
        [
            _label("q1", ["không đủ 12 tháng"], []),
            _label("q2", ["đủ đủ 12"], []),
            _label("q3", ["12 tháng"], []),
        ],
        [
            _prediction("q1", answer="đủ 12 tháng"),
            _prediction("q2", answer="đủ 12 12"),
            _prediction("q3", answer="10 tháng"),
        ],
    )

    rows = _system(report)["per_query"]
    assert rows[0]["token_f1"] == pytest.approx(6 / 7)
    assert rows[1]["token_f1"] == pytest.approx(2 / 3)
    assert rows[2]["token_f1"] == 0.5


def test_rouge_l_respects_token_order():
    report = score_records(
        [_query("q1")],
        [_label("q1", ["a b c"], [])],
        [_prediction("q1", answer="c b a")],
    )

    row = _system(report)["per_query"][0]
    assert row["token_f1"] == 1
    assert row["rouge_l_f1"] == pytest.approx(1 / 3)
    assert row["exact_match"] == 0


def test_unicode_nfc_and_citation_like_text_are_preserved():
    report = score_records(
        [_query("q1")],
        [_label("q1", ["Khoản 1, Điều 2 [1]"], [])],
        [_prediction("q1", answer="Khoa\u0309n   1, ĐIỀU 2 [1]")],
    )

    row = _system(report)["per_query"][0]
    assert row["exact_match"] == 1
    assert row["token_f1"] == 1


def test_abstentions_stay_in_the_qa_denominator_and_do_not_count_as_coverage():
    report = score_records(
        [_query("q1")],
        [_label("q1", ["đáp án"], [])],
        [_prediction("q1", answer="đáp án", abstained=True)],
    )

    result = _system(report)
    assert result["macro"]["token_f1"] == {"value": 0, "denominator": 1}
    assert result["macro"]["answer_coverage"] == {"value": 0, "denominator": 1}


@pytest.mark.parametrize("references", [[], [""]])
def test_empty_references_are_invalid(references: list[str]):
    with pytest.raises(ValueError, match="reference"):
        score_records(
            [_query("q1")],
            [_label("q1", references, [])],
            [],
        )


def test_mapping_coverage_counts_unique_gold_keys_without_dropping_unmapped():
    report = score_records(
        [_query("q1")],
        [_label("q1", ["đáp án"], ["mapped", "missing", "mapped"])],
        [_prediction("q1")],
        mapping={"mapped": "A"},
    )

    assert report["mapping_coverage"] == {
        "mapped": 1,
        "total": 2,
        "value": 0.5,
    }
    assert _system(report)["per_query"][0]["article_recall_pre_rerank@10"] == 0


def test_duplicate_system_query_predictions_are_rejected():
    with pytest.raises(ValueError, match="duplicate"):
        score_records(
            [_query("q1")],
            [_label("q1", ["đáp án"], [])],
            [_prediction("q1"), _prediction("q1")],
        )


def test_unknown_prediction_query_is_rejected():
    with pytest.raises(ValueError, match="unknown query"):
        score_records(
            [_query("q1")],
            [_label("q1", ["đáp án"], [])],
            [_prediction("q2")],
        )


@pytest.mark.parametrize(
    "changes",
    [
        {"run_status": "UNKNOWN"},
        {"latency_seconds": math.nan},
        {"task_mode": "NORMATIVE_QA"},
    ],
)
def test_invalid_prediction_status_numbers_and_schema_are_rejected(changes: dict):
    prediction = _prediction("q1")
    prediction.update(changes)
    with pytest.raises(ValueError):
        score_records(
            [_query("q1")],
            [_label("q1", ["đáp án"], [])],
            [prediction],
        )


def test_cli_writes_json_report_after_dataset_verification(
    tmp_path, monkeypatch: pytest.MonkeyPatch
):
    dataset_dir = tmp_path / "dataset"
    dataset_dir.mkdir()
    (dataset_dir / "queries.jsonl").write_text(
        json.dumps(_query("q1"), ensure_ascii=False) + "\n", encoding="utf-8"
    )
    (dataset_dir / "labels.jsonl").write_text(
        json.dumps(_label("q1", ["đáp án"], []), ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    (dataset_dir / "mapping.json").write_text("{}\n", encoding="utf-8")
    (dataset_dir / "manifest.json").write_text("{}\n", encoding="utf-8")
    predictions_path = tmp_path / "predictions.jsonl"
    predictions_path.write_text(
        json.dumps(_prediction("q1", answer="đáp án"), ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    verifier = types.ModuleType("labor_law_rag.evaluation.dataset")
    monkeypatch.setattr(verifier, "verify_dataset", lambda path: None, raising=False)
    monkeypatch.setitem(__import__("sys").modules, verifier.__name__, verifier)

    output_dir = tmp_path / "report"
    assert (
        main(
            [
                "--dataset-dir",
                str(dataset_dir),
                "--predictions",
                str(predictions_path),
                "--output-dir",
                str(output_dir),
            ]
        )
        == 0
    )

    report = json.loads((output_dir / "scoring_report.json").read_text(encoding="utf-8"))
    assert report["systems"]["B0"]["macro"]["token_f1"] == {"value": 1, "denominator": 1}
    assert "cost" not in report
