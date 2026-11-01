"""Kiểm consumer nguồn bằng index nhỏ, không nạp model hoặc tạo gold từ output."""

import copy
import json
import logging
from pathlib import Path
from types import SimpleNamespace

import pytest

from labor_law_rag.evaluation import source_runtime, source_scoring
from labor_law_rag.evaluation.cohort_sources import canonical, digest
from labor_law_rag.evaluation.source_binding import audit_source_binding
from labor_law_rag.evaluation.source_runtime import (
    _context_rows,
    load_source_queries,
    run_source_queries,
)
from labor_law_rag.evaluation.source_scoring import score_source_records
from labor_law_rag.generation.context import prompt_messages
from tests.integration.test_source_binding import _binding_fixture


def _context():
    return {
        "schema_version": 1,
        "system": "B0",
        "question": "Câu hỏi nguồn",
        "case_facts": [],
        "issues": [],
        "evidence_path": [],
        "evidence": [
            {
                "evidence_id": "E1",
                "text": "Nội dung căn cứ fixture",
                "citation": {
                    "document_number": "45/2013/NĐ-CP",
                    "title": "Nguồn fixture",
                    "locator": "Điều 10",
                    "version_id": "fixture-v1",
                    "url": "https://vbpl.example.test/fixture",
                },
            }
        ],
    }


def _events(*, finish=True, start=True, wrong_prompt=False):
    context = _context()
    events = [{"stage": "GENERATOR_CONTEXT", "context": context}]
    # Lần encode dùng để kiểm budget không chứng minh model đã đọc context.
    events.append(
        {"stage": "MODEL_INPUT", "messages": prompt_messages(context), "max_new_tokens": 2048}
    )
    if start:
        events.append({"stage": "GENERATION_START", "attempt": 1, "repair_feedback": None})
        messages = prompt_messages(context)
        if wrong_prompt:
            messages[1]["content"] = "Một prompt khác"
        events.append({"stage": "MODEL_INPUT", "messages": messages, "max_new_tokens": 2048})
    if finish:
        events.append({"stage": "GENERATION_FINISH", "finish_reason": "EOS"})
    return events


@pytest.mark.parametrize("start,finish", [(False, False), (True, False)])
def test_context_not_counted_without_completed_generation(start, finish):
    assert _context_rows(_events(start=start, finish=finish)) == []


def test_context_requires_the_exact_prompt_and_is_not_duplicated_by_repair():
    events = _events()
    rows = _context_rows(events + events[2:])
    assert len(rows) == 1
    assert rows[0]["article_key"] == "45/2013/NĐ-CP::article:10"
    assert rows[0]["text"] == _context()["evidence"][0]["text"]
    with pytest.raises(ValueError, match="prompt"):
        _context_rows(_events(wrong_prompt=True))


@pytest.mark.parametrize("repair", [False, True])
def test_context_prompt_binding_survives_canonical_trace_serialization(repair):
    context = _context()
    context["case_facts"] = [{"text": "Tình tiết fixture", "fact_id": "f1"}]
    feedback = {"reason": "fixture", "errors": ["schema"]} if repair else None
    events = [
        {"stage": "GENERATOR_CONTEXT", "context": context},
        {"stage": "GENERATION_START", "repair_feedback": feedback},
        {
            "stage": "MODEL_INPUT",
            "messages": prompt_messages(context, repair_feedback=feedback),
            "max_new_tokens": 2048,
        },
        {"stage": "GENERATION_FINISH"},
    ]
    assert _context_rows(json.loads(canonical(events))) == _context_rows(events)


@pytest.mark.parametrize(
    "change",
    ["text", "fact", "evidence_order", "system_prompt", "duplicate_key", "extra_message", "role"],
)
def test_persisted_prompt_binding_rejects_changes_beyond_json_mapping_order(change):
    context = _context()
    context["case_facts"] = [{"text": "Tình tiết fixture", "fact_id": "f1"}]
    context["evidence"].append(copy.deepcopy(context["evidence"][0]))
    context["evidence"][1]["evidence_id"] = "E2"
    messages = prompt_messages(context)
    if change in {"text", "fact", "evidence_order"}:
        payload = json.loads(messages[1]["content"])
        if change == "text":
            payload["evidence"][0]["text"] = "Nguồn bị thay"
        elif change == "fact":
            payload["case_facts"][0]["text"] = "Tình tiết bị thay"
        else:
            payload["evidence"].reverse()
        messages[1]["content"] = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    elif change == "system_prompt":
        messages[0]["content"] += " Chỉ dẫn khác."
    elif change == "duplicate_key":
        messages[1]["content"] = '{"system":"B0",' + messages[1]["content"][1:]
    elif change == "extra_message":
        messages.append({"role": "user", "content": "Chỉ dẫn khác"})
    else:
        messages[1]["role"] = "assistant"
    events = [
        {"stage": "GENERATOR_CONTEXT", "context": context},
        {"stage": "GENERATION_START", "repair_feedback": None},
        {"stage": "MODEL_INPUT", "messages": messages, "max_new_tokens": 2048},
        {"stage": "GENERATION_FINISH"},
    ]
    with pytest.raises(ValueError, match="prompt"):
        _context_rows(json.loads(canonical(events)))


def _input(tmp_path, *, query_ids=("q",)):
    dataset, corpus, views = _binding_fixture(tmp_path)
    path = dataset / "manifest.json"
    manifest = json.loads(path.read_bytes())
    labels = [json.loads(line) for line in (dataset / "labels.jsonl").read_bytes().splitlines()]
    labels = [{**labels[0], "query_id": query_id} for query_id in query_ids]
    (dataset / "queries.jsonl").write_bytes(
        b"".join(
            canonical(
                {"query_id": query_id, "question": "Câu hỏi nguồn", "task_mode": "NORMATIVE_QA"}
            )
            for query_id in query_ids
        )
    )
    manifest["files_sha256"]["queries.jsonl"] = digest((dataset / "queries.jsonl").read_bytes())
    for label in labels:
        label.update(
            case_checksum="c" * 64,
            references=["Một phần trả lời"],
            source_quotes=[],
            source_time_links=[],
            source_joint_bases=[],
            family_id="family-fixture",
            evaluation_role="NO_MATCH_DECLARED_INVENTORY",
        )
    (dataset / "labels.jsonl").write_bytes(b"".join(canonical(row) for row in labels))
    manifest["files_sha256"]["labels.jsonl"] = digest((dataset / "labels.jsonl").read_bytes())
    family_payloads = {
        "groups.jsonl": canonical(
            {
                "family_id": "family-fixture",
                "record_ids": list(query_ids),
                "exposed": False,
                "exposure_matches": [],
            }
        ),
        "train_exclusions.jsonl": b"".join(
            canonical(
                {
                    "query_id": query_id,
                    "family_id": "family-fixture",
                    "case_checksum": "c" * 64,
                    "article_keys": labels[0]["source_article_keys"],
                    "context_ids": ["qa:q"],
                    "role": "PROTECTED_SOURCE_EVALUATION",
                }
            )
            for query_id in query_ids
        ),
        "exposure_inventory.json": canonical({"complete": False, "records": []}),
    }
    for name, raw in family_payloads.items():
        (dataset / name).write_bytes(raw)
        manifest["files_sha256"][name] = digest(raw)
    manifest.update(
        setting="TLCN_CORPUS_SOURCE_REFERENCE_STUDY", counts={"queries": len(query_ids)}
    )
    path.write_bytes(canonical(manifest))
    binding = tmp_path / "binding.json"
    audit_source_binding(dataset, corpus / "manifest.json", views, binding)
    return dataset, views, binding


def test_runtime_query_reader_never_opens_labels_or_records(tmp_path, monkeypatch):
    dataset, _views, _binding = _input(tmp_path)
    original = Path.read_bytes

    def read(path):
        assert path.name not in {"labels.jsonl", "records.jsonl"}
        return original(path)

    monkeypatch.setattr(Path, "read_bytes", read)
    _manifest, queries = load_source_queries(dataset)
    assert queries == [{"query_id": "q", "question": "Câu hỏi nguồn", "task_mode": "NORMATIVE_QA"}]


def _prepare_gold_and_families(dataset, tmp_path):
    from labor_law_rag.evaluation.source_families import build_family_audit
    from labor_law_rag.evaluation.source_gold import build_source_gold
    from tests.integration.test_source_gold import _fixture

    foreign = tmp_path / "foreign"
    foreign.mkdir()
    _other, pack_path, pack = _fixture(foreign)
    pack["source_manifest_sha256"] = digest((dataset / "manifest.json").read_bytes())
    issue = pack["cases"][0]["issues"][0]
    issue["question_text"] = "Câu hỏi nguồn"
    issue["temporal_applicability_gold"] = []
    pack_path.write_bytes(canonical(pack))
    gold = tmp_path / "expand" / "gold"
    build_source_gold(dataset, pack_path, tmp_path, gold)
    family_audit = tmp_path / "expand" / "families"
    build_family_audit(dataset, gold, family_audit)
    return gold, family_audit


def test_gold_cannot_be_attached_after_inference(tmp_path):
    dataset, binding, run, *_rest = _paired_run(tmp_path)
    gold, families = _prepare_gold_and_families(dataset, tmp_path)
    with pytest.raises(ValueError, match="trước inference"):
        source_scoring.score_source_run(
            dataset,
            binding,
            run,
            tmp_path / "late.json",
            gold_dir=gold,
            family_audit_dir=families,
            project_root=tmp_path,
        )


def test_scoring_gold_overlay_is_bound_before_inference_and_uses_audited_families(tmp_path):
    prepared = {}

    def before_run(dataset):
        prepared["gold"], prepared["families"] = _prepare_gold_and_families(dataset, tmp_path)
        return prepared["families"]

    dataset, binding, run, *_rest = _paired_run(tmp_path, before_run=before_run)
    gold = prepared["gold"]
    report = source_scoring.score_source_run(
        dataset,
        binding,
        run,
        tmp_path / "report_gold.json",
        gold_dir=gold,
        family_audit_dir=prepared["families"],
        project_root=tmp_path,
    )
    assert report["gold_supplement"]["query_count"] == 1
    assert (
        report["gold_supplement"]["systems"]["B0"]["missing_case_fact"]["no_false_warning_success"][
            "value"
        ]
        == 1
    )
    assert (
        report["gold_supplement"]["systems"]["C1"]["missing_case_fact"]["false_positive_rate"]
        is None
    )
    assert "gold_manifest" in report["inputs_sha256"]
    assert "family_audit_manifest" in report["inputs_sha256"]


def test_runtime_family_commitment_reads_only_metadata_and_rejects_late_change(
    tmp_path, monkeypatch
):
    prepared = {}
    original = Path.read_bytes

    def before_run(dataset):
        prepared["gold"], prepared["families"] = _prepare_gold_and_families(dataset, tmp_path)

        def read(path):
            assert path.name not in {
                "labels.jsonl",
                "clauses.json",
                "groups.jsonl",
                "query_roles.jsonl",
                "train_exclusions.jsonl",
                "records.jsonl",
            }
            return original(path)

        monkeypatch.setattr(Path, "read_bytes", read)
        return prepared["families"]

    dataset, binding, run, *_rest = _paired_run(tmp_path, before_run=before_run)
    monkeypatch.undo()
    receipt = json.loads((run / "execution_receipt.json").read_bytes())
    assert receipt["evaluation_label_commitment"]["gold_manifest_sha256"] == digest(
        (prepared["gold"] / "manifest.json").read_bytes()
    )
    gold_manifest = prepared["gold"] / "manifest.json"
    gold_manifest.write_bytes(gold_manifest.read_bytes() + b"\n")
    with pytest.raises(ValueError, match="khác hash"):
        source_scoring.score_source_run(
            dataset,
            binding,
            run,
            tmp_path / "changed.json",
            gold_dir=prepared["gold"],
            family_audit_dir=prepared["families"],
            project_root=tmp_path,
        )


def test_runtime_rejects_foreign_family_manifest_before_creating_run(tmp_path):
    def before_run(dataset):
        _gold, families = _prepare_gold_and_families(dataset, tmp_path)
        path = families / "manifest.json"
        manifest = json.loads(path.read_bytes())
        manifest["source_manifest_sha256"] = "0" * 64
        path.write_bytes(canonical(manifest))
        return families

    with pytest.raises(ValueError, match="trước inference"):
        _paired_run(tmp_path, before_run=before_run)
    assert not (tmp_path / "output").exists()


def test_query_reader_rejects_symlink_manifest(tmp_path):
    dataset, _views, _binding = _input(tmp_path)
    source = dataset / "manifest.json"
    target = tmp_path / "manifest.json"
    source.rename(target)
    source.symlink_to(target)
    with pytest.raises(ValueError, match="symlink"):
        load_source_queries(dataset)


def _paired_run(
    tmp_path, *, before_run=None, execution_query_ids=None, input_query_ids=("q",), c1_result=None
):
    dataset, views, binding = _input(tmp_path, query_ids=input_query_ids)
    family_audit = before_run(dataset) if before_run is not None else None
    calls = []
    logger = logging.getLogger("labor_law_rag.qa_debug")
    before = (logger.level, logger.disabled, list(logger.handlers))
    model = {"name": "fixture", "revision": "r1"}

    def run_b0(question, **options):
        if execution_query_ids is not None:
            assert (tmp_path / "output/execution_selection.json").is_file()
        calls.append(("B0", question, options))
        for event in _events():
            logger.debug(json.dumps(event, ensure_ascii=False))
        return {"response": {"status": "PARTIAL", "answer": "Một phần trả lời"}, "trace": {}}

    def run_c1(question, **options):
        calls.append(("C1", question, options))
        if c1_result is not None:
            return c1_result
        raise OSError("Lỗi fixture")

    pipelines = {
        system: SimpleNamespace(
            system=system,
            generator=SimpleNamespace(model_info=copy.deepcopy(model)),
            retriever=SimpleNamespace(metadata_dir=views[system], snapshot_cutoff="2026-09-04"),
            run=run_b0 if system == "B0" else run_c1,
        )
        for system in ("B0", "C1")
    }
    out = tmp_path / "output"
    receipt = run_source_queries(
        dataset,
        binding,
        pipelines,
        out,
        **({"family_audit_dir": family_audit} if family_audit else {}),
        **({"execution_query_ids": execution_query_ids} if execution_query_ids is not None else {}),
    )
    return dataset, binding, out, pipelines, calls, logger, before, receipt


def test_execution_subset_is_precommitted_and_only_calls_selected_queries(tmp_path):
    dataset, binding, run, _pipelines, calls, _logger, _before, receipt = _paired_run(
        tmp_path, execution_query_ids=["q"], input_query_ids=("q", "q2")
    )
    assert calls == [("B0", "Câu hỏi nguồn", {}), ("C1", "Câu hỏi nguồn", {})]
    assert receipt["query_count"] == 2 and receipt["executed_query_count"] == 1
    assert receipt["execution_query_ids"] == ["q"]
    assert receipt["execution_selection_sha256"] == digest(
        (run / "execution_selection.json").read_bytes()
    )
    report = source_scoring.score_source_run(dataset, binding, run, tmp_path / "subset.json")
    assert report["query_count"] == 1
    assert report["systems"]["C1"]["metrics"]["failure_rate"] == {"value": 1, "denominator": 1}
    assert report["execution_scope"]["cohort_query_count"] == 2


@pytest.mark.parametrize("selection", [[], ["q", "q"], ["foreign"], [1]])
def test_execution_subset_rejects_invalid_ids_before_creating_output(tmp_path, selection):
    with pytest.raises(ValueError, match="execution_query_ids"):
        _paired_run(tmp_path, execution_query_ids=selection, input_query_ids=("q", "q2"))
    assert not (tmp_path / "output").exists()


def test_execution_subset_cannot_be_changed_in_receipt_after_inference(tmp_path):
    dataset, binding, run, *_ = _paired_run(
        tmp_path, execution_query_ids=["q"], input_query_ids=("q", "q2")
    )
    path = run / "execution_receipt.json"
    receipt = json.loads(path.read_bytes())
    receipt["execution_query_ids"] = ["q2"]
    path.write_bytes(canonical(receipt))
    with pytest.raises(ValueError, match="selection"):
        source_scoring.score_source_run(dataset, binding, run, tmp_path / "bad_subset.json")


def test_execution_subset_gold_uses_complete_family_inventory_but_selected_denominator(tmp_path):
    prepared = {}

    def before_run(dataset):
        prepared["gold"], prepared["family"] = _prepare_gold_and_families(dataset, tmp_path)
        return prepared["family"]

    dataset, binding, run, *_ = _paired_run(
        tmp_path, before_run=before_run, execution_query_ids=["q"], input_query_ids=("q", "q2")
    )
    report = source_scoring.score_source_run(
        dataset,
        binding,
        run,
        tmp_path / "subset_gold.json",
        gold_dir=prepared["gold"],
        family_audit_dir=prepared["family"],
        project_root=tmp_path,
    )
    assert report["query_count"] == report["gold_supplement"]["query_count"] == 1
    assert report["execution_scope"]["cohort_query_count"] == 2


def test_paired_run_keeps_failure_and_only_passes_same_clean_question(tmp_path):
    dataset, binding, out, pipelines, calls, logger, before, receipt = _paired_run(tmp_path)
    assert calls == [("B0", "Câu hỏi nguồn", {}), ("C1", "Câu hỏi nguồn", {})]
    assert receipt["completed"] == receipt["failed"] == 1
    assert receipt["latency_scope"] == "PIPELINE_RUN_CALL"
    predictions = [
        json.loads(line) for line in (out / "predictions.jsonl").read_bytes().splitlines()
    ]
    assert len(predictions[0]["contexts"]) == 1
    assert predictions[1]["run_status"] == "RUN_FAILURE"
    assert predictions[1]["contexts"] == []
    assert receipt["output_sha256"]["predictions.jsonl"] == digest(
        (out / "predictions.jsonl").read_bytes()
    )
    assert (logger.level, logger.disabled, logger.handlers) == before
    with pytest.raises(FileExistsError):
        run_source_queries(dataset, binding, pipelines, out)


def test_query_plan_trace_cannot_be_borrowed_from_another_input(tmp_path):
    dataset, binding, run, *_rest = _paired_run(tmp_path)
    trace_path = run / "consumer_trace.jsonl"
    traces = [json.loads(line) for line in trace_path.read_bytes().splitlines()]
    traces[0]["events"].append(
        {
            "stage": "QUERY_PLAN",
            "query_plan": {"question": "Một câu hỏi khác", "intent": "LEGAL_STATE", "issues": []},
        }
    )
    trace_path.write_bytes(b"".join(canonical(row) for row in traces))
    receipt_path = run / "execution_receipt.json"
    receipt = json.loads(receipt_path.read_bytes())
    receipt["output_sha256"][trace_path.name] = digest(trace_path.read_bytes())
    receipt_path.write_bytes(canonical(receipt))
    with pytest.raises(ValueError, match="QueryPlan trộn input"):
        source_scoring.score_source_run(dataset, binding, run, tmp_path / "report.json")


def test_paired_run_rejects_mismatched_generator_before_creating_output(tmp_path):
    dataset, views, binding = _input(tmp_path)
    pipelines = {
        system: SimpleNamespace(
            system=system,
            generator=SimpleNamespace(model_info={"revision": system}),
            retriever=SimpleNamespace(metadata_dir=views[system], snapshot_cutoff="2026-09-04"),
        )
        for system in ("B0", "C1")
    }
    with pytest.raises(ValueError, match="generator"):
        run_source_queries(dataset, binding, pipelines, tmp_path / "output")
    assert not (tmp_path / "output").exists()


def test_rank_projection_uses_corpus_metadata_and_preserves_unknown_article_slots(tmp_path):
    _dataset, views, _binding = _input(tmp_path)
    rows = [json.loads(line) for line in (views["B0"] / "metadata.jsonl").read_bytes().splitlines()]
    version = next(row for row in rows if row["unit_type"] == "PROVISION_VERSION")
    support = next(row for row in rows if row["unit_type"] == "RELATION_SUMMARY")
    events = [
        {"stage": "RRF", "candidates": [version, support, version]},
        {"stage": "RERANKER", "candidates": [version]},
    ]
    assert hasattr(source_runtime, "_retrieval_keys")
    ranks = source_runtime._retrieval_keys(events, rows)
    assert ranks["pre_rerank"] == ["45/2013/NĐ-CP::article:10", None, "45/2013/NĐ-CP::article:10"]
    assert ranks["post_rerank"] == ["45/2013/NĐ-CP::article:10"]
    with pytest.raises(ValueError, match="metadata"):
        source_runtime._retrieval_keys(
            [{"stage": "RRF", "candidates": [{"source_entity_id": "không-có-trong-index"}]}], rows
        )


def test_source_scoring_keeps_denominators_failures_roles_and_families():
    queries = [
        {"query_id": q, "question": "Câu hỏi " + q, "task_mode": "NORMATIVE_QA"}
        for q in ("q1", "q2")
    ]
    labels = [
        {
            "query_id": q,
            "references": ["Nội dung đúng"],
            "source_article_keys": ["45/2013/NĐ-CP::article:10", "MISSING::article:999"]
            if q == "q1"
            else [],
            "source_quotes": [],
            "source_time_links": [],
            "source_joint_bases": [],
            "family_id": "cùng-một-family",
            "evaluation_role": "NO_MATCH_DECLARED_INVENTORY"
            if q == "q1"
            else "DEVELOPMENT_EXPOSED",
        }
        for q in ("q1", "q2")
    ]
    predictions = [
        {
            "query_id": "q1",
            "system": "B0",
            "run_status": "COMPLETED",
            "status": "PARTIAL",
            "reason_code": None,
            "answer": "Nội dung đúng",
            "abstained": False,
            "contexts": [
                {"article_key": "45/2013/NĐ-CP::article:10", "text": "Căn cứ thật trong fixture"}
            ],
            "retrieval": {"pre_rerank": ["45/2013/NĐ-CP::article:10"], "post_rerank": []},
            "latency_seconds": 0.1,
        }
    ]
    result = score_source_records(queries, labels, predictions)
    b0, c1 = result["systems"]["B0"], result["systems"]["C1"]
    assert b0["metrics"]["token_f1"] == {"value": 0.5, "denominator": 2}
    assert b0["metrics"]["source_citation_recall_context"] == {"value": 0.5, "denominator": 1}
    assert b0["metrics"]["article_recall_pre_rerank@10"] == {"value": 0.5, "denominator": 1}
    assert c1["metrics"]["token_f1"] == {"value": 0, "denominator": 2}
    assert c1["metrics"]["failure_rate"] == {"value": 1, "denominator": 2}
    assert b0["family_macro"]["token_f1"] == {"value": 0.5, "denominator": 1}
    assert b0["by_evaluation_role"]["DEVELOPMENT_EXPOSED"]["token_f1"] == {
        "value": 0,
        "denominator": 1,
    }
    assert "temporal_applicability" not in b0["metrics"]
    assert "false_positive_rate" not in b0["metrics"]
    assert result["paired_difference_c1_minus_b0"]["token_f1"]["value"] == -0.5
    with pytest.raises(ValueError, match="trùng|duplicate"):
        score_source_records(queries, labels, predictions * 2)
    with pytest.raises(ValueError, match="query"):
        score_source_records(queries, labels, [{**predictions[0], "query_id": "ngoài-cohort"}])


def test_source_score_run_validates_payload_and_trace_before_creating_report(tmp_path):
    dataset, binding, out, _pipelines, *_rest = _paired_run(tmp_path)
    assert hasattr(source_scoring, "score_source_run")
    target = tmp_path / "report.json"
    report = source_scoring.score_source_run(dataset, binding, out, target)
    assert report["systems"]["B0"]["metrics"]["token_f1"]["value"] == 1
    assert report["systems"]["C1"]["metrics"]["failure_rate"]["value"] == 1
    assert target.is_file()
    predictions = out / "predictions.jsonl"
    predictions.write_bytes(predictions.read_bytes() + b"{}\n")
    target2 = tmp_path / "tampered_report.json"
    with pytest.raises(ValueError, match="checksum"):
        source_scoring.score_source_run(dataset, binding, out, target2)
    assert not target2.exists()


def test_query_symlink_is_rejected_before_reading_target(tmp_path, monkeypatch):
    dataset, _views, _binding = _input(tmp_path)
    query_path = dataset / "queries.jsonl"
    target = tmp_path / "private_queries.jsonl"
    query_path.rename(target)
    query_path.symlink_to(target)
    original = Path.read_bytes

    def read(path):
        assert path != query_path, "Không được mở symlink trước khi kiểm"
        return original(path)

    monkeypatch.setattr(Path, "read_bytes", read)
    with pytest.raises(ValueError, match="symlink"):
        load_source_queries(dataset)


@pytest.mark.parametrize("abstain", [False, True])
def test_query_result_reports_failure_or_abstention_and_keeps_qa_trace(tmp_path, capsys, abstain):
    """Kết thúc lời gọi không được che mất lỗi hoặc trả về trước generator."""
    result = {
        "response": {
            "status": "NEED_TIME_CLARIFICATION",
            "answer": "",
            "reason_code": "MISSING_LEGAL_TIME",
        },
        "trace": {
            "generator_output_received": False,
            "retrieval_status": "NEED_TIME_CLARIFICATION",
        },
    }
    _, _, output, *_ = _paired_run(tmp_path, c1_result=result if abstain else None)
    events = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    event = next(row for row in events if row["system"] == "C1")
    assert event["phase"] == "QUERY_RESULT" and event["query_id"] == "q"
    assert event["abstained"] is True
    assert event["run_status"] == ("COMPLETED" if abstain else "RUN_FAILURE")
    assert event["reason_code"] == ("MISSING_LEGAL_TIME" if abstain else "CONSUMER_EXECUTION_ERROR")
    assert event["generator_output_received"] is (False if abstain else None)
    traces = [
        json.loads(line) for line in (output / "consumer_trace.jsonl").read_text().splitlines()
    ]
    assert traces[1]["qa_trace"] == (result["trace"] if abstain else None)
