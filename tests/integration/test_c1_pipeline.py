import hashlib
import json
from typing import Any, cast

import numpy as np
import pytest

from labor_law_rag.indexing import dense as dense_index
from labor_law_rag.indexing.provision import (
    ProvisionIndexError,
    complete_provision_indexes,
    prepare_provision_indexes,
)
from labor_law_rag.retrieval import C1Pipeline, C1PipelineError, c1_pipeline
from labor_law_rag.retrieval import dense as dense_retrieval
from labor_law_rag.retrieval.c1_pipeline import main
from labor_law_rag.retrieval.query_compiler import QueryCompilationError, compile_query
from labor_law_rag.temporal.eligibility import query_plan_sha256
from tests.integration.test_provision_index import (
    _FakeSentenceTransformer,
    _logical_unit,
    _provision_fixture,
    _write_json,
    _write_units,
)

_QUESTION = (
    "Tại ngày 2020-01-01, theo 45/2013/NĐ-CP, Điều 10 khoản 1, cobalt điều kiện là gì? "
    "Tại ngày 2025-01-01, theo 45/2013/NĐ-CP, Điều 10 khoản 2, cobalt thủ tục ra sao?"
)


def _verified_version(unit, *, valid_from, valid_to, text=None):
    unit["verification_status"] = "VERIFIED"
    unit["normative_retrieval_eligible"] = True
    if text is not None:
        unit["text_raw"] = text
        unit["retrieval_text"] = f"{unit['context_header']}\n[TEXT] {text}"
        unit["content_hash"] = hashlib.sha256(unit["retrieval_text"].encode("utf-8")).hexdigest()
    source_id = unit["source_entity_id"]
    unit["provenance"] = {
        "artifact_id": f"artifact-{source_id}",
        "artifact_sha256": "a" * 64,
        "source_locator": f"$.provisions.{source_id}",
        "source_content_hash": "b" * 64,
    }
    unit["temporal"] = {
        "legal_interval": {
            "valid_from": valid_from,
            "valid_to": valid_to,
            "start_bound_state": "KNOWN",
            "end_bound_state": "KNOWN",
            "verification_status": "VERIFIED_BOUNDED",
        }
    }
    return unit


def _rewrite_units(units_path, rows):
    units_sha256 = _write_units(units_path, rows)
    run_path = units_path.parent / "run.json"
    run = json.loads(run_path.read_text(encoding="utf-8"))
    run["output_sha256"]["logical_retrieval_units.jsonl"] = units_sha256
    _write_json(run_path, run)
    return units_sha256


def _indexed_c1(
    tmp_path,
    monkeypatch,
    *,
    candidate_count=0,
    extra_false=False,
    model=None,
    dense_model=None,
):
    units_path, catalog_path, index_dir = _provision_fixture(tmp_path)
    # Fixture chạy pipeline phải dùng layout processed mà producer hiện hành kiểm tra.
    index_dir = tmp_path / "data/processed/expand/2026-09-04/indexes/c1/run-1"
    old_rows = [json.loads(line) for line in units_path.read_text(encoding="utf-8").splitlines()]
    other_rows = [row for row in old_rows if row["unit_type"] != "PROVISION_VERSION"]
    if candidate_count:
        provision_rows = [
            _logical_unit(
                f"provision-{index:03}",
                "PROVISION_VERSION",
                "PROVISION_VERSION",
                f"version-{index:03}",
                "[DOCUMENT] 45/2013/NĐ-CP — Nghị định mẫu\n"
                f"[STRUCTURE] ARTICLE:10 > CLAUSE:{index + 1}\n"
                "[UNIT_TYPE] PROVISION_VERSION",
                "cobalt labor rule " * 8,
            )
            for index in range(candidate_count)
        ]
        for unit in provision_rows:
            _verified_version(unit, valid_from="2020-01-01", valid_to="2026-01-01")
    else:
        provision_rows = []
        for row in old_rows:
            if row["unit_type"] != "PROVISION_VERSION":
                continue
            source_id = row["source_entity_id"]
            if source_id.endswith("-z"):
                _verified_version(
                    row,
                    valid_from="2018-01-01",
                    valid_to="2022-01-01",
                    text="cobalt " * 650,
                )
            else:
                _verified_version(
                    row,
                    valid_from="2023-01-01",
                    valid_to="2026-01-01",
                    text="cobalt silver quartz rule",
                )
            provision_rows.append(row)
        if extra_false:
            false_unit = _logical_unit(
                "provision-x",
                "PROVISION_VERSION",
                "PROVISION_VERSION",
                "provision-version-x",
                "[DOCUMENT] 45/2013/NĐ-CP — Nghị định mẫu\n"
                "[STRUCTURE] ARTICLE:10 > CLAUSE:3\n"
                "[UNIT_TYPE] PROVISION_VERSION",
                "cobalt " * 700,
            )
            _verified_version(false_unit, valid_from="2018-01-01", valid_to="2026-01-01")
            provision_rows.append(false_unit)

    rows = [*other_rows, *provision_rows]
    units_sha256 = _rewrite_units(units_path, rows)
    model = model or _FakeSentenceTransformer()
    loaded_revisions = []

    def load_model(revision, _model_name):
        loaded_revisions.append(revision)
        return model

    monkeypatch.setattr(dense_index, "_load_model", load_model)
    monkeypatch.setattr(dense_retrieval, "_load_model", load_model)
    spec = (
        {}
        if dense_model is None
        else {"model_name": dense_model["name"], "model_revision": dense_model["revision"]}
    )
    prepare_provision_indexes(units_path, catalog_path, index_dir, **spec)
    complete_provision_indexes(units_path, catalog_path, index_dir, **spec)
    loaded_revisions.clear()
    return index_dir, units_path, rows, units_sha256, loaded_revisions


def _source_proof(unit):
    provenance = unit["provenance"]
    return {
        "source_entity_id": unit["source_entity_id"],
        "artifact_id": provenance["artifact_id"],
        "artifact_sha256": provenance["artifact_sha256"],
        "source_locator": provenance["source_locator"],
        "source_content_hash": provenance["source_content_hash"],
    }


def _decision_envelope(pipeline, question, units_path, rows, assignments, *, legal_as_of=None):
    query_plan = compile_query(
        question,
        legal_as_of=legal_as_of,
        document_aliases=pipeline.document_aliases,
    )
    units_by_source = {row["source_entity_id"]: row for row in rows}
    issues_by_id = {row["issue_id"]: row for row in query_plan["issues"]}
    decisions = []
    for issue_id, source_id, status in assignments:
        issue = issues_by_id[issue_id]
        unit = units_by_source[source_id]
        decisions.append(
            {
                "issue_id": issue_id,
                "source_entity_id": source_id,
                "status": status,
                "basis": "ORDINARY",
                "time_basis": issue["time_basis"],
                "case_fact_ids": list(issue["case_fact_ids"]),
                "rule_version_ids": [],
                "source_spans": [_source_proof(unit)],
                "reason_code": "TEST_REVIEWED_APPLICABILITY",
            }
        )
    return query_plan, {
        "schema_version": 1,
        "namespace": "expand",
        "snapshot_cutoff": "2026-09-04",
        "query_plan_sha256": query_plan_sha256(query_plan),
        "logical_units_sha256": hashlib.sha256(units_path.read_bytes()).hexdigest(),
        "decisions": decisions,
    }


def _policy(unit, *, ordinary_conditions=None, transitions=None):
    return {
        "policy_id": f"policy-{unit['source_entity_id']}",
        "source_entity_id": unit["source_entity_id"],
        "verification_status": "VERIFIED",
        "reviewer": "Trần Phúc Toàn",
        "decided_at": "2026-10-01T12:00:00+07:00",
        "coverage": {
            "start": "2018-01-01",
            "end": "2026-09-04",
            "transition_review": "COMPLETE",
        },
        "ordinary_conditions": [] if ordinary_conditions is None else ordinary_conditions,
        "transitions": [] if transitions is None else transitions,
        "source_spans": [_source_proof(unit)],
    }


def _rules_envelope(units_path, policies):
    return {
        "schema_version": 1,
        "namespace": "expand",
        "snapshot_cutoff": "2026-09-04",
        "logical_units_sha256": hashlib.sha256(units_path.read_bytes()).hexdigest(),
        "policies": policies,
    }


class _TrackingReranker:
    seen_question: str | None = None
    seen_windows: list[dict[str, Any]] | None = None

    def __init__(self, *, device=None, max_length=1024, batch_size=4):
        self.model_info = {
            "name": "BAAI/bge-reranker-v2-m3",
            "revision": "953dc6f6f85a1b2dbfca4c34a2796e7dde08d41e",
            "max_length": max_length,
            "batch_size": batch_size,
            "device": device or "cpu",
        }

    def rerank(self, question, windows, *, source_budget=100):
        type(self).seen_question = question
        type(self).seen_windows = [dict(row) for row in windows]
        return [
            {
                **row,
                "reranker_score": 1.0 if "CLAUSE:2" in row["text"] else 0.5,
            }
            for row in windows
        ]


def test_c1_blocks_outside_verified_intervals_before_loading_models(tmp_path, monkeypatch):
    index_dir, _units_path, _rows, _units_sha256, loaded_revisions = _indexed_c1(
        tmp_path, monkeypatch
    )
    reranker_constructions = []

    class NeverReranker:
        def __init__(self, **_kwargs):
            reranker_constructions.append(True)
            raise AssertionError("reranker không được nạp khi chưa có eligibility TRUE")

    monkeypatch.setattr(c1_pipeline, "B0Reranker", NeverReranker)
    result = C1Pipeline(index_dir).retrieve(
        "Người lao động được hưởng trợ cấp thất nghiệp như thế nào?",
        legal_as_of="2026-09-04",
    )

    assert result["status"] == "INSUFFICIENT_EVIDENCE"
    assert result["reason_code"] == "NO_APPLICABLE_PROVISIONS"
    assert result["eligibility"]["eligible_row_ids"] == []
    assert result["applicability"] == {
        "source": "AUTO_ORDINARY",
        "rules_sha256": None,
        "evaluations": [],
    }
    assert loaded_revisions == []
    assert reranker_constructions == []


@pytest.mark.parametrize("outside_time_kind", ["point", "interval"])
def test_c1_returns_issue_scoped_unsupported_after_snapshot(
    tmp_path, monkeypatch, outside_time_kind
):
    index_dir, units_path, rows, units_sha256, _loaded_revisions = _indexed_c1(
        tmp_path, monkeypatch
    )
    graph_dir = tmp_path / "graph"
    graph_dir.mkdir()
    manifest = {
        "graph_role": "CONTENT_QUERY_SCOPED",
        "graph_snapshot_id": "snapshot_2026-09-04",
        "snapshot_cutoff": "2026-09-04",
        "logical_units_sha256": units_sha256,
    }
    _write_json(graph_dir / "manifest.json", manifest)
    graph = c1_pipeline.GraphStore(manifest, {}, {}, {}, {})
    monkeypatch.setattr(c1_pipeline.GraphStore, "load", lambda *_args, **_kwargs: graph)

    class Tokenizer:
        def encode(self, text, **_options):
            return list(text)

    pipeline = C1Pipeline(
        index_dir,
        graph_dir=graph_dir,
        graph_config={"max_hops": 2, "max_nodes": 100, "candidate_budget": 100},
        context_token_budget=4096,
        context_tokenizer=Tokenizer(),
    )
    question = (
        _QUESTION.replace("2025-01-01", "2026-09-05")
        if outside_time_kind == "point"
        else (
            "Lịch sử sửa đổi cobalt từ ngày 2020-01-01 đến ngày 2021-01-01 là gì? "
            "Lịch sử sửa đổi cobalt từ ngày 2026-09-01 đến ngày 2026-09-05 của Điều 36?"
        )
    )
    query_plan = compile_query(question, document_aliases=pipeline.document_aliases)
    in_snapshot_issue, outside_snapshot_issue = [
        issue["issue_id"] for issue in query_plan["issues"]
    ]
    _plan, decisions = _decision_envelope(
        pipeline,
        question,
        units_path,
        rows,
        [
            (in_snapshot_issue, "provision-version-z", "TRUE"),
            (in_snapshot_issue, "provision-version-a", "FALSE"),
            (outside_snapshot_issue, "provision-version-z", "FALSE"),
            (outside_snapshot_issue, "provision-version-a", "TRUE"),
        ],
    )
    if outside_time_kind == "interval":
        for decision in decisions["decisions"]:
            decision["basis"] = "HISTORY"

    result = pipeline.retrieve(
        question,
        mode="full",
        applicability_decisions=decisions,
    )

    assert result["status"] == "INSUFFICIENT_EVIDENCE"
    assert result["reason_code"] == "AFTER_SNAPSHOT"
    assert result["snapshot_cutoff"] == "2026-09-04"
    outside_issue = next(
        issue
        for issue in result["query_plan"]["issues"]
        if issue["issue_id"] == outside_snapshot_issue
    )
    if outside_time_kind == "point":
        assert outside_issue["legal_as_of"] == "2026-09-05"
    else:
        assert outside_issue["legal_interval"]["end"] == "2026-09-05"
    in_snapshot_row_id = pipeline.row_by_entity["provision-version-z"]
    assert set(result["eligibility"]["eligible_row_ids"]) == {in_snapshot_row_id}
    assert result["eligibility"]["issue_ids_by_row_id"][str(in_snapshot_row_id)] == [
        in_snapshot_issue
    ]
    in_snapshot_packet = next(
        packet
        for packet in result["evidence_packet"]["issue_packets"]
        if packet["issue_id"] == in_snapshot_issue
    )
    assert in_snapshot_packet["status"] != "UNSUPPORTED"
    assert result["issue_clarifications"] == [
        {
            "issue_id": outside_snapshot_issue,
            "status": "INSUFFICIENT_EVIDENCE",
            "reason_code": "AFTER_SNAPSHOT",
        }
    ]
    issue_packet = next(
        packet
        for packet in result["evidence_packet"]["issue_packets"]
        if packet["issue_id"] == outside_snapshot_issue
    )
    assert issue_packet["status"] == "UNSUPPORTED"
    assert issue_packet["reason_code"] == "AFTER_SNAPSHOT"
    assert issue_packet["evidence_nodes"] == []
    assert issue_packet["paths"] == []
    assert issue_packet["discovery_paths"] == []


def test_c1_clarifies_unresolved_issue_time_before_scoring(tmp_path, monkeypatch):
    index_dir, _units_path, _rows, _units_sha256, loaded_revisions = _indexed_c1(
        tmp_path, monkeypatch
    )
    question = "Điều kiện hưởng BHTN tại ngày 2025-07-01 là gì? Thủ tục nộp hồ sơ thế nào?"

    result = C1Pipeline(index_dir).retrieve(question)

    assert result["status"] == "NEED_TIME_CLARIFICATION"
    assert result["reason_code"] == "MISSING_LEGAL_TIME"
    assert any(
        row["reason_code"] == "MISSING_LEGAL_TIME" for row in result["eligibility"]["decisions"]
    )
    assert loaded_revisions == []


def test_c1_unresolved_event_time_basis_reaches_api_without_missing_date_warning(
    tmp_path, monkeypatch
):
    from labor_law_rag.api.service import QAService
    from labor_law_rag.generation.qa import QAPipeline

    index_dir, _units_path, _rows, _units_sha256, loaded = _indexed_c1(tmp_path, monkeypatch)
    retriever = C1Pipeline(
        index_dir,
        graph_dir=tmp_path / "unused_graph",
        graph_config={"max_hops": 2, "max_nodes": 100, "candidate_budget": 100},
        context_token_budget=4096,
    )
    qa = QAPipeline(retriever, system="C1", generator=object(), semantic_verifier=object())
    service = QAService({"c1": qa})

    result = service.ask(
        "Tôi ký hợp đồng ngày 01/02/2024. Tôi có được hưởng trợ cấp không?",
        system="c1",
    )

    assert result["status"] == "INSUFFICIENT_EVIDENCE"
    assert result["reason_code"] == "UNRESOLVED_LEGAL_TIME_BASIS"
    assert "đã có ngày sự kiện" in result["answer"]
    assert "chọn ngày" not in result["answer"]
    assert "bổ sung dữ kiện" not in result["answer"]
    assert loaded == []


def test_c1_requests_ambiguous_event_facts_before_scoring(tmp_path, monkeypatch):
    index_dir, _units_path, _rows, _units_sha256, loaded_revisions = _indexed_c1(
        tmp_path, monkeypatch
    )
    facts = [
        {"case_fact_id": "signed-1", "type": "CONTRACT_SIGNED", "value": "2020-01-02"},
        {"case_fact_id": "signed-2", "type": "CONTRACT_SIGNED", "value": "2020-01-03"},
    ]

    result = C1Pipeline(index_dir).retrieve(
        "Áp dụng pháp luật tại thời điểm ký hợp đồng ra sao?", case_facts=facts
    )

    assert result["status"] == "NEED_CASE_FACT_CLARIFICATION"
    assert result["reason_code"] == "AMBIGUOUS_EVENT_TIME_FACT"
    assert loaded_revisions == []


def test_c1_preserves_real_missing_time_beside_unresolved_event_basis():
    plan = compile_query(
        "Tôi có được hưởng trợ cấp không? "
        "Tôi chấm dứt hợp đồng ngày 01/02/2024. Tôi có được hưởng trợ cấp không?"
    )

    assert c1_pipeline._query_clarification(plan) == (
        "NEED_TIME_CLARIFICATION",
        "MISSING_LEGAL_TIME",
    )
    assert c1_pipeline._issue_clarifications(plan) == {
        "issue-1": ("NEED_TIME_CLARIFICATION", "MISSING_LEGAL_TIME"),
        "issue-2": ("INSUFFICIENT_EVIDENCE", "UNRESOLVED_LEGAL_TIME_BASIS"),
    }


def test_c1_keeps_unrelated_negated_event_fact_out_of_clarification_gate(tmp_path, monkeypatch):
    index_dir, _units_path, _rows, _units_sha256, loaded_revisions = _indexed_c1(
        tmp_path, monkeypatch
    )

    monkeypatch.setattr(c1_pipeline, "B0Reranker", _TrackingReranker)
    result = C1Pipeline(index_dir).retrieve(
        "Tôi chưa ký hợp đồng ngày 01/01/2020. Điều kiện giao kết tại ngày 2025-01-01 là gì?"
    )

    assert result["status"] == "RETRIEVAL_COMPLETE"
    assert result.get("reason_code") is None
    assert loaded_revisions == ["5617a9f61b028005a4858fdac845db406aefb181"]


def test_c1_unsupported_issue_decomposition_does_not_claim_missing_user_facts(
    tmp_path, monkeypatch
):
    index_dir, _units_path, _rows, _units_sha256, loaded_revisions = _indexed_c1(
        tmp_path, monkeypatch
    )

    result = C1Pipeline(index_dir).retrieve(
        "Định nghĩa của HĐLĐ và điều kiện giao kết có ý nghĩa gì?",
        legal_as_of="2025-01-01",
    )

    assert result["status"] == "INSUFFICIENT_EVIDENCE"
    assert result["reason_code"] == "ISSUE_DECOMPOSITION_UNRESOLVED"
    assert loaded_revisions == []


@pytest.mark.parametrize("ambiguous_facts", [False, True])
def test_query_limit_and_true_fact_conflict_reach_api_as_distinct_results(
    tmp_path, monkeypatch, ambiguous_facts
):
    from labor_law_rag.api.service import QAService
    from labor_law_rag.generation.qa import QAPipeline

    index_dir, _units_path, _rows, _units_sha256, loaded = _indexed_c1(tmp_path, monkeypatch)
    retriever = C1Pipeline(
        index_dir,
        graph_dir=tmp_path / "unused_graph",
        graph_config={"max_hops": 2, "max_nodes": 100, "candidate_budget": 100},
        context_token_budget=4096,
    )
    qa = QAPipeline(retriever, system="C1", generator=object(), semantic_verifier=object())
    service = QAService({"b0": qa, "c1": qa})
    if ambiguous_facts:
        result = service.ask(
            "Áp dụng pháp luật tại thời điểm ký hợp đồng ra sao?",
            system="c1",
            case_facts=[
                {"case_fact_id": "s1", "type": "CONTRACT_SIGNED", "value": "2020-01-02"},
                {"case_fact_id": "s2", "type": "CONTRACT_SIGNED", "value": "2020-01-03"},
            ],
        )
        assert result["status"] == "NEED_CASE_FACT_CLARIFICATION"
        assert result["reason_code"] == "AMBIGUOUS_EVENT_TIME_FACT"
        assert "bổ sung dữ kiện" in result["answer"]
    else:
        result = service.ask(
            "Định nghĩa của HĐLĐ và điều kiện giao kết có ý nghĩa gì?",
            system="c1",
            legal_as_of="2025-01-01",
        )
        assert result["status"] == "INSUFFICIENT_EVIDENCE"
        assert result["reason_code"] == "ISSUE_DECOMPOSITION_UNRESOLVED"
        assert "bổ sung dữ kiện" not in result["answer"]
        assert "Hệ thống chưa" in result["answer"]
    assert loaded == []


def test_c1_retrieves_issue_union_with_real_channels_and_keeps_clause_units(tmp_path, monkeypatch):
    index_dir, units_path, rows, units_sha256, loaded_revisions = _indexed_c1(
        tmp_path, monkeypatch, extra_false=True
    )
    monkeypatch.setattr(c1_pipeline, "B0Reranker", _TrackingReranker)
    pipeline = C1Pipeline(index_dir)
    assignments = [
        ("issue-1", "provision-version-z", "TRUE"),
        ("issue-2", "provision-version-a", "TRUE"),
        ("issue-1", "provision-version-x", "FALSE"),
        ("issue-2", "provision-version-x", "FALSE"),
    ]
    plan, decisions = _decision_envelope(pipeline, _QUESTION, units_path, rows, assignments)

    result = pipeline.retrieve(_QUESTION, applicability_decisions=decisions)

    assert result["status"] == "RETRIEVAL_COMPLETE"
    assert result["scope"] == "SEED_RETRIEVAL"
    assert result["end_stage"] == "RERANKER"
    assert "normative_snapshot_status" not in result
    assert result["applicability"] == {
        "source": "REVIEWED_DECISIONS",
        "rules_sha256": None,
        "evaluations": [],
    }
    assert result["query_plan"] == plan
    assert (
        result["index_input_hashes"]["channel_manifests"]["metadata"]["input_sha256"][
            "logical_retrieval_units.jsonl"
        ]
        == units_sha256
    )
    assert result["eligibility"]["issue_ids_by_row_id"] == {
        "1": ["issue-2"],
        "3": ["issue-1"],
    }
    expected_sources = {"provision-version-a", "provision-version-z"}
    for channel in result["channels"].values():
        assert {hit["source_entity_id"] for hit in channel} == expected_sources
        assert all(hit["row_id"] in result["eligibility"]["eligible_row_ids"] for hit in channel)
    assert [row["source_entity_id"] for row in result["reranked_candidates"]] == [
        "provision-version-a",
        "provision-version-z",
    ]
    assert all(row["unit_type"] == "PROVISION_VERSION" for row in result["reranked_candidates"])
    assert all("CLAUSE:" in row["retrieval_text"] for row in result["reranked_candidates"])
    assert all(row["source_provenance"]["content_hash"] for row in result["reranked_candidates"])
    assert {
        row["source_entity_id"]: row["eligible_issue_ids"] for row in result["reranked_candidates"]
    } == {"provision-version-a": ["issue-2"], "provision-version-z": ["issue-1"]}
    assert _TrackingReranker.seen_question == _QUESTION
    assert _TrackingReranker.seen_windows is not None
    assert {row["source_entity_id"] for row in _TrackingReranker.seen_windows} == expected_sources
    assert loaded_revisions == ["5617a9f61b028005a4858fdac845db406aefb181"]
    assert result["models"]["reranker"]["revision"] == "953dc6f6f85a1b2dbfca4c34a2796e7dde08d41e"
    assert result["applicability"]["source"] == "REVIEWED_DECISIONS"
    assert result["applicability"]["evaluations"] == []


@pytest.mark.parametrize(
    "question",
    [
        "Khi nào được chấm dứt HĐLĐ?",
        "Nghỉ việc rồi có được hưởng trợ cấp thất nghiệp không?",
        "Người lao động được hưởng BHXH như thế nào?",
    ],
)
def test_c1_plain_question_retrieves_without_requiring_legal_references(
    tmp_path, monkeypatch, question
):
    index_dir, units_path, rows, _, _ = _indexed_c1(tmp_path, monkeypatch, extra_false=True)
    monkeypatch.setattr(c1_pipeline, "B0Reranker", _TrackingReranker)
    pipeline = C1Pipeline(index_dir)
    plan, decisions = _decision_envelope(
        pipeline,
        question,
        units_path,
        rows,
        [
            ("issue-1", "provision-version-a", "TRUE"),
            ("issue-1", "provision-version-z", "FALSE"),
            ("issue-1", "provision-version-x", "FALSE"),
        ],
        legal_as_of="2025-01-01",
    )
    result = pipeline.retrieve(
        question, legal_as_of="2025-01-01", applicability_decisions=decisions
    )
    assert plan["explicit_document_refs"] == plan["explicit_provision_refs"] == []
    assert result["status"] == "RETRIEVAL_COMPLETE"
    assert result["channels"]["exact_reference"] == []
    assert result["channels"]["dense"]
    assert result["fused_candidates"]
    assert {row["source_entity_id"] for row in result["reranked_candidates"]} == {
        "provision-version-a"
    }


def test_c1_bm25_tier_skips_dense_channel_and_records_it(tmp_path, monkeypatch):
    index_dir, units_path, rows, _, _ = _indexed_c1(tmp_path, monkeypatch, extra_false=True)
    monkeypatch.setattr(c1_pipeline, "B0Reranker", _TrackingReranker)
    monkeypatch.setattr(
        c1_pipeline, "DenseRetriever", lambda *_a, **_k: pytest.fail("không được nạp dense")
    )
    pipeline = C1Pipeline(index_dir, dense_enabled=False)
    assignments = [
        ("issue-1", "provision-version-z", "TRUE"),
        ("issue-2", "provision-version-a", "TRUE"),
        ("issue-1", "provision-version-x", "FALSE"),
        ("issue-2", "provision-version-x", "FALSE"),
    ]
    _plan, decisions = _decision_envelope(pipeline, _QUESTION, units_path, rows, assignments)
    result = pipeline.retrieve(_QUESTION, applicability_decisions=decisions)
    assert result["channels"]["dense"] == []
    assert result["channels"]["exact_reference"] or result["channels"]["bm25"]
    assert result["status"] == "RETRIEVAL_COMPLETE"
    assert result["models"]["dense"]["enabled"] is False


def test_c1_rejects_non_bool_dense_enabled(tmp_path):
    with pytest.raises(C1PipelineError, match="dense_enabled"):
        # Cố tình truyền sai kiểu để kiểm tra xác thực runtime.
        C1Pipeline(tmp_path, dense_enabled=cast(Any, "no"))


def test_c1_without_temporal_gate_retrieves_every_provision_version(tmp_path, monkeypatch):
    index_dir, units_path, rows, _, _ = _indexed_c1(tmp_path, monkeypatch, extra_false=True)
    monkeypatch.setattr(c1_pipeline, "B0Reranker", _TrackingReranker)
    pipeline = C1Pipeline(index_dir, temporal_gate=False)
    assignments = [
        ("issue-1", "provision-version-z", "TRUE"),
        ("issue-2", "provision-version-a", "TRUE"),
        ("issue-1", "provision-version-x", "FALSE"),
        ("issue-2", "provision-version-x", "FALSE"),
    ]
    _plan, decisions = _decision_envelope(pipeline, _QUESTION, units_path, rows, assignments)

    result = pipeline.retrieve(_QUESTION, applicability_decisions=decisions)

    assert result["status"] == "RETRIEVAL_COMPLETE"
    assert result["ablation"] == {"temporal_gate": False}
    reranked = {row["source_entity_id"] for row in result["reranked_candidates"]}
    assert "provision-version-x" in reranked  # bản FALSE vẫn vào vì gate tắt
    assert all(row["eligible_issue_ids"] for row in result["reranked_candidates"])
    # Tắt gate chỉ mở cửa cho PROVISION_VERSION, không thêm loại unit khác.
    assert all(row["unit_type"] == "PROVISION_VERSION" for row in result["reranked_candidates"])


def test_c1_with_temporal_gate_keeps_default_output_shape(tmp_path, monkeypatch):
    index_dir, units_path, rows, _, _ = _indexed_c1(tmp_path, monkeypatch, extra_false=True)
    monkeypatch.setattr(c1_pipeline, "B0Reranker", _TrackingReranker)
    pipeline = C1Pipeline(index_dir)
    assignments = [
        ("issue-1", "provision-version-z", "TRUE"),
        ("issue-2", "provision-version-a", "TRUE"),
        ("issue-1", "provision-version-x", "FALSE"),
        ("issue-2", "provision-version-x", "FALSE"),
    ]
    _plan, decisions = _decision_envelope(pipeline, _QUESTION, units_path, rows, assignments)

    result = pipeline.retrieve(_QUESTION, applicability_decisions=decisions)

    assert "ablation" not in result
    assert "provision-version-x" not in {
        row["source_entity_id"] for row in result["reranked_candidates"]
    }


def test_c1_without_temporal_gate_ignores_unresolved_time_only(tmp_path, monkeypatch):
    index_dir, _units_path, _rows, _units_sha256, _ = _indexed_c1(tmp_path, monkeypatch)
    monkeypatch.setattr(c1_pipeline, "B0Reranker", _TrackingReranker)
    question = "Điều kiện hưởng BHTN tại ngày 2025-07-01 là gì? Thủ tục nộp hồ sơ thế nào?"

    result = C1Pipeline(index_dir, temporal_gate=False).retrieve(question)

    assert result["ablation"] == {"temporal_gate": False}
    assert result.get("reason_code") != "MISSING_LEGAL_TIME"
    assert result["status"] != "NEED_TIME_CLARIFICATION"
    assert result["end_stage"] != "ELIGIBILITY"


def test_c1_without_temporal_gate_keeps_unresolved_decomposition_blocker(tmp_path, monkeypatch):
    index_dir, _units_path, _rows, _units_sha256, loaded_revisions = _indexed_c1(
        tmp_path, monkeypatch
    )

    result = C1Pipeline(index_dir, temporal_gate=False).retrieve(
        "Định nghĩa của HĐLĐ và điều kiện giao kết có ý nghĩa gì?",
        legal_as_of="2025-01-01",
    )

    assert result["status"] == "INSUFFICIENT_EVIDENCE"
    assert result["reason_code"] == "ISSUE_DECOMPOSITION_UNRESOLVED"
    assert loaded_revisions == []


def test_non_temporal_clarification_keeps_alias_blocker_behind_unresolved_time():
    plan = {
        "issues": [{"issue_id": "I1", "time_basis": "UNRESOLVED"}],
        "unresolved_fields": [
            {"issue_id": "I1", "reason": "MISSING_LEGAL_TIME", "field": "legal_as_of"},
            {"issue_id": "I1", "reason": "AMBIGUOUS_DOCUMENT_ALIAS", "field": "document_number"},
        ],
    }
    # Có cả hai blocker thì _query_clarification trả blocker thời gian trước và che bí danh mơ hồ.
    clarification = c1_pipeline._query_clarification(plan)
    assert clarification is not None
    assert clarification[0] == "NEED_TIME_CLARIFICATION"
    assert c1_pipeline._non_temporal_clarification(plan) == (
        "INSUFFICIENT_EVIDENCE",
        "AMBIGUOUS_DOCUMENT_ALIAS",
    )
    assert (
        c1_pipeline._non_temporal_clarification(
            {**plan, "unresolved_fields": plan["unresolved_fields"][:1]}
        )
        is None
    )


def test_c1_rejects_non_bool_temporal_gate(tmp_path):
    with pytest.raises(C1PipelineError, match="temporal_gate"):
        # Cố tình truyền sai kiểu để kiểm tra xác thực runtime.
        C1Pipeline(tmp_path, temporal_gate=cast(Any, "no"))


def test_c1_rejects_full_mode_without_temporal_gate(tmp_path, monkeypatch):
    index_dir, _units_path, _rows, _, _ = _indexed_c1(tmp_path, monkeypatch, extra_false=True)
    pipeline = C1Pipeline(index_dir, temporal_gate=False)
    with pytest.raises(C1PipelineError, match="temporal_gate"):
        pipeline.retrieve(_QUESTION, mode="full")


class _ShortEncoder:
    """Encoder ngắn kiểu PhoBERT: 256 token, 768 chiều."""

    max_seq_length = 256

    def __init__(self):
        self.tokenizer = _FakeSentenceTransformer().tokenizer

    def encode(self, texts, **kwargs):
        vectors = np.zeros((len(texts), 768), dtype=np.float32)
        for index, text in enumerate(texts):
            vectors[index, 1 if "cobalt" in text.lower() else 0] = 1.0
        return vectors


_PHOBERT_SLOT = {"name": "vinai/phobert-base-v2", "revision": "c" * 40}


def test_c1_dense_slot_loads_bundle_built_with_declared_encoder(tmp_path, monkeypatch):
    index_dir, *_ = _indexed_c1(
        tmp_path, monkeypatch, model=_ShortEncoder(), dense_model=_PHOBERT_SLOT
    )
    manifest = json.loads((index_dir / "dense" / "dense_manifest.json").read_text("utf-8"))
    assert manifest["index_type"] == "DENSE_SENTENCE_TRANSFORMER"
    assert manifest["model"] == _PHOBERT_SLOT
    assert manifest["encoding"]["dimension"] == 768
    assert manifest["encoding"]["max_seq_length"] == 256
    # Overlap co theo độ dài encoder; đơn vị 650 token phải bị chia window.
    assert manifest["encoding"]["window_overlap_tokens"] == 64
    assert manifest["counts"]["windowed_documents"] >= 1

    pipeline = C1Pipeline(index_dir, dense_model=_PHOBERT_SLOT)
    assert pipeline._models()["dense"]["name"] == _PHOBERT_SLOT["name"]
    assert pipeline._models()["dense"]["revision"] == _PHOBERT_SLOT["revision"]
    # Spec mặc định (BGE-M3) không được nạp bundle của encoder khác.
    with pytest.raises(C1PipelineError):
        C1Pipeline(index_dir)
    with pytest.raises(C1PipelineError):
        C1Pipeline(index_dir, dense_model={**_PHOBERT_SLOT, "revision": "d" * 40})


def test_c1_bge_bundle_still_requires_1024_dimensions(tmp_path, monkeypatch):
    with pytest.raises(ProvisionIndexError, match="shape"):
        _indexed_c1(tmp_path, monkeypatch, model=_ShortEncoder())


@pytest.mark.parametrize(
    "dense_model",
    [
        {"name": "BAAI/bge-m3"},
        {"name": "BAAI/bge-m3", "revision": "abc"},
        {"name": "bge-m3", "revision": "a" * 40},
        {"name": "BAAI/bge-m3", "revision": "a" * 40, "pooling": "cls"},
        "BAAI/bge-m3",
    ],
)
def test_c1_rejects_malformed_dense_model(tmp_path, dense_model):
    with pytest.raises(C1PipelineError, match="dense_model"):
        C1Pipeline(tmp_path, dense_model=dense_model)


def test_c1_rejects_channel_hit_outside_true_mask(tmp_path, monkeypatch):
    index_dir, units_path, rows, _units_sha256, _loaded_revisions = _indexed_c1(
        tmp_path, monkeypatch, extra_false=True
    )
    pipeline = C1Pipeline(index_dir)
    _plan, decisions = _decision_envelope(
        pipeline,
        _QUESTION,
        units_path,
        rows,
        [
            ("issue-1", "provision-version-z", "TRUE"),
            ("issue-2", "provision-version-a", "TRUE"),
            ("issue-1", "provision-version-x", "FALSE"),
            ("issue-2", "provision-version-x", "FALSE"),
        ],
    )
    false_row = next(
        row
        for row in pipeline.metadata_by_row_id.values()
        if row["source_entity_id"] == "provision-version-x"
    )

    def malformed_hit(*_args, **_kwargs):
        return [
            {
                "channel": "exact_reference",
                "rank": 1,
                "row_id": false_row["row_id"],
                "unit_id": false_row["unit_id"],
                "source_entity_id": false_row["source_entity_id"],
                "score": 1000.0,
            }
        ]

    monkeypatch.setattr(c1_pipeline, "retrieve_exact_reference_seeds", malformed_hit)

    with pytest.raises(C1PipelineError, match="row ngoài eligibility mask"):
        pipeline.retrieve(_QUESTION, applicability_decisions=decisions)


@pytest.mark.parametrize(
    ("tamper", "message"),
    [("text", "đổi nội dung"), ("score", "số hữu hạn")],
)
def test_c1_rejects_tampered_reranker_output(tmp_path, monkeypatch, tamper, message):
    index_dir, units_path, rows, _units_sha256, _loaded_revisions = _indexed_c1(
        tmp_path, monkeypatch
    )

    class TamperingReranker(_TrackingReranker):
        def rerank(self, question, windows, *, source_budget=100):
            return [
                {
                    **row,
                    "text": row["text"] + " altered" if tamper == "text" else row["text"],
                    "reranker_score": float("nan") if tamper == "score" else 1.0,
                }
                for row in windows
            ]

    monkeypatch.setattr(c1_pipeline, "B0Reranker", TamperingReranker)
    pipeline = C1Pipeline(index_dir)
    _plan, decisions = _decision_envelope(
        pipeline,
        _QUESTION,
        units_path,
        rows,
        [
            ("issue-1", "provision-version-z", "TRUE"),
            ("issue-2", "provision-version-a", "TRUE"),
        ],
    )

    with pytest.raises(C1PipelineError, match=message):
        pipeline.retrieve(_QUESTION, applicability_decisions=decisions)


def test_c1_limits_reranker_to_one_hundred_seed_candidates(tmp_path, monkeypatch):
    index_dir, units_path, rows, _units_sha256, _loaded_revisions = _indexed_c1(
        tmp_path, monkeypatch, candidate_count=101
    )
    monkeypatch.setattr(c1_pipeline, "B0Reranker", _TrackingReranker)
    pipeline = C1Pipeline(index_dir)
    question = "Cobalt điều kiện lao động theo pháp luật là gì?"
    assignments = [
        ("issue-1", row["source_entity_id"], "TRUE")
        for row in rows
        if row["unit_type"] == "PROVISION_VERSION"
    ]
    _plan, decisions = _decision_envelope(
        pipeline, question, units_path, rows, assignments, legal_as_of="2024-06-01"
    )

    result = pipeline.retrieve(
        question,
        legal_as_of="2024-06-01",
        applicability_decisions=decisions,
    )

    assert result["status"] == "RETRIEVAL_COMPLETE"
    assert len(result["fused_candidates"]) == 100
    assert len(result["reranked_candidates"]) == 100
    assert _TrackingReranker.seen_windows is not None
    assert len(_TrackingReranker.seen_windows) == 100
    assert all(len(hits) <= 100 for hits in result["channels"].values())


def test_c1_rejects_wrong_bundle_model_lineage(tmp_path, monkeypatch):
    index_dir, _units_path, _rows, _units_sha256, _loaded_revisions = _indexed_c1(
        tmp_path, monkeypatch
    )
    manifest_path = index_dir / "provision_manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["model"]["revision"] = "0" * 40
    _write_json(manifest_path, manifest)

    with pytest.raises(C1PipelineError, match="lineage"):
        C1Pipeline(index_dir)


@pytest.mark.parametrize("malformation", ["source", "units-input"])
def test_c1_rejects_malformed_bundle_nested_records(tmp_path, monkeypatch, malformation):
    index_dir, _units_path, _rows, _units_sha256, _loaded_revisions = _indexed_c1(
        tmp_path, monkeypatch
    )
    manifest_path = index_dir / "provision_manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if malformation == "source":
        manifest["source"] = "bad"
    else:
        manifest["source"]["logical_retrieval_units.jsonl"] = []
    _write_json(manifest_path, manifest)

    with pytest.raises(C1PipelineError):
        C1Pipeline(index_dir)


def test_c1_raises_on_conflicting_caller_and_question_dates(tmp_path, monkeypatch):
    index_dir, _units_path, _rows, _units_sha256, _loaded_revisions = _indexed_c1(
        tmp_path, monkeypatch
    )

    with pytest.raises(QueryCompilationError, match="conflict"):
        C1Pipeline(index_dir).retrieve(
            "Điều kiện hưởng BHTN tại ngày 2024-01-01 là gì?",
            legal_as_of="2025-01-01",
        )


def test_c1_cli_prints_json_for_ineligible_intervals(tmp_path, monkeypatch, capsys):
    index_dir, _units_path, _rows, _units_sha256, loaded_revisions = _indexed_c1(
        tmp_path, monkeypatch
    )
    capsys.readouterr()

    main(
        [
            "Điều kiện hưởng BHTN thế nào?",
            "--index-dir",
            str(index_dir),
            "--legal-as-of",
            "2026-09-04",
        ]
    )

    result = json.loads(capsys.readouterr().out)
    assert result["system"] == "C1"
    assert result["status"] == "INSUFFICIENT_EVIDENCE"
    assert result["reason_code"] == "NO_APPLICABLE_PROVISIONS"
    assert loaded_revisions == []


def test_c1_uses_reviewed_rules_to_produce_receipt_and_retrieve(tmp_path, monkeypatch):
    index_dir, units_path, rows, _units_sha256, loaded_revisions = _indexed_c1(
        tmp_path, monkeypatch
    )
    monkeypatch.setattr(c1_pipeline, "B0Reranker", _TrackingReranker)
    pipeline = C1Pipeline(index_dir)
    units_by_source = {row["source_entity_id"]: row for row in rows}
    rules = _rules_envelope(
        units_path,
        [
            _policy(units_by_source["provision-version-z"]),
            _policy(units_by_source["provision-version-a"]),
        ],
    )

    result = pipeline.retrieve(_QUESTION, applicability_rules=rules)

    assert result["status"] == "RETRIEVAL_COMPLETE"
    assert result["applicability"]["source"] == "RULES"
    assert (
        result["applicability"]["rules_sha256"]
        == hashlib.sha256(
            json.dumps(rules, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()
        ).hexdigest()
    )
    assert result["applicability"]["evaluations"]
    eligibility_by_source_and_issue = {
        (row["source_entity_id"], row["issue_id"]): row["status"]
        for row in result["eligibility"]["decisions"]
        if row["source_entity_id"] in {"provision-version-z", "provision-version-a"}
    }
    assert eligibility_by_source_and_issue == {
        ("provision-version-z", "issue-1"): "TRUE",
        ("provision-version-z", "issue-2"): "FALSE",
        ("provision-version-a", "issue-1"): "FALSE",
        ("provision-version-a", "issue-2"): "TRUE",
    }
    assert loaded_revisions == ["5617a9f61b028005a4858fdac845db406aefb181"]


def test_c1_rules_can_apply_reviewed_transition_to_expired_version_per_issue(tmp_path, monkeypatch):
    index_dir, units_path, rows, _units_sha256, loaded_revisions = _indexed_c1(
        tmp_path, monkeypatch
    )
    monkeypatch.setattr(c1_pipeline, "B0Reranker", _TrackingReranker)
    pipeline = C1Pipeline(index_dir)
    units_by_source = {row["source_entity_id"]: row for row in rows}
    question = (
        "Điều kiện tại ngày 2025-01-01 theo Điều 10 khoản 1 là gì? "
        "Thủ tục tại ngày 2025-02-01 theo Điều 10 khoản 1 thế nào?"
    )
    facts = [{"case_fact_id": "signed-date", "type": "CONTRACT_SIGNED", "value": "2020-01-01"}]
    old_policy = _policy(
        units_by_source["provision-version-z"],
        transitions=[
            {
                "rule_version_id": "provision-version-a",
                "outcome": "APPLY",
                "legal_interval": {"start": "2023-01-01", "end": "2026-09-04"},
                "conditions": [
                    {
                        "fact_type": "CONTRACT_SIGNED",
                        "value_type": "DATE",
                        "operator": "LT",
                        "value": "2024-01-01",
                    }
                ],
            }
        ],
    )
    old_policy["source_spans"].append(_source_proof(units_by_source["provision-version-a"]))
    rules = _rules_envelope(
        units_path,
        [old_policy, _policy(units_by_source["provision-version-a"])],
    )

    result = pipeline.retrieve(question, case_facts=facts, applicability_rules=rules)

    assert result["status"] == "RETRIEVAL_COMPLETE"
    assert (
        result["query_plan"]["issues"][0]["time_basis"]
        != result["query_plan"]["issues"][1]["time_basis"]
    )
    old_eligibility = [
        row
        for row in result["eligibility"]["decisions"]
        if row["source_entity_id"] == "provision-version-z" and row["status"] == "TRUE"
    ]
    assert [row["issue_id"] for row in old_eligibility] == ["issue-1", "issue-2"]
    assert all(row["case_fact_ids"] == ["signed-date"] for row in old_eligibility)
    assert all(row["reason_code"] == "ELIGIBLE_TRANSITION" for row in old_eligibility)
    assert loaded_revisions == ["5617a9f61b028005a4858fdac845db406aefb181"]


def test_c1_api_rejects_reviewed_receipt_and_rules_together(tmp_path, monkeypatch):
    index_dir, units_path, rows, _units_sha256, _loaded_revisions = _indexed_c1(
        tmp_path, monkeypatch
    )
    pipeline = C1Pipeline(index_dir)
    _plan, decisions = _decision_envelope(
        pipeline,
        _QUESTION,
        units_path,
        rows,
        [
            ("issue-1", "provision-version-z", "TRUE"),
            ("issue-2", "provision-version-a", "TRUE"),
        ],
    )
    rules = _rules_envelope(units_path, [])

    with pytest.raises(C1PipelineError, match="mutually exclusive"):
        pipeline.retrieve(
            _QUESTION,
            applicability_decisions=decisions,
            applicability_rules=rules,
        )


def test_c1_cli_rejects_reviewed_receipt_and_rules_together(capsys):
    with pytest.raises(SystemExit) as error:
        main(
            [
                "Điều kiện hưởng BHTN thế nào?",
                "--applicability-decisions",
                "receipt.json",
                "--applicability-rules",
                "rules.json",
            ]
        )

    assert error.value.code == 2
    assert "not allowed with argument" in capsys.readouterr().err


def test_c1_cli_requires_selected_bundle_instead_of_legacy_default(capsys):
    with pytest.raises(SystemExit) as error:
        main(["Điều kiện hưởng BHTN thế nào?"])
    assert error.value.code == 2
    assert "--index-dir" in capsys.readouterr().err


def test_c1_cli_accepts_rules_file_and_reports_ineligible_intervals_without_models(
    tmp_path, monkeypatch, capsys
):
    index_dir, units_path, _rows, _units_sha256, loaded_revisions = _indexed_c1(
        tmp_path, monkeypatch
    )
    rules_path = tmp_path / "rules.json"
    rules_path.write_text(json.dumps(_rules_envelope(units_path, [])), encoding="utf-8")
    capsys.readouterr()

    main(
        [
            "Điều kiện hưởng BHTN thế nào?",
            "--index-dir",
            str(index_dir),
            "--legal-as-of",
            "2026-09-04",
            "--applicability-rules",
            str(rules_path),
        ]
    )

    result = json.loads(capsys.readouterr().out)
    assert result["status"] == "INSUFFICIENT_EVIDENCE"
    assert result["reason_code"] == "NO_APPLICABLE_PROVISIONS"
    assert result["applicability"]["source"] == "RULES"
    assert loaded_revisions == []
