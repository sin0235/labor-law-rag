import hashlib
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from labor_law_rag.generation.qa import QAPipeline
from labor_law_rag.indexing import dense as dense_index
from labor_law_rag.indexing.provision import complete_provision_indexes, prepare_provision_indexes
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
    unknown_end_source_ids=(),
):
    units_path, catalog_path, index_dir = _provision_fixture(tmp_path)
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

    for unit in provision_rows:
        if unit["source_entity_id"] not in unknown_end_source_ids:
            continue
        interval = unit["temporal"]["legal_interval"]
        interval.update(
            valid_to=None,
            end_bound_state="UNKNOWN",
            verification_status="VERIFIED_START_END_UNKNOWN",
        )
        unit["normative_retrieval_eligible"] = False
        unit["temporal"].update(
            normative_temporal_query_eligible=False,
            reviewed_window_candidate=True,
            source_role="NORMATIVE_DOCUMENT",
            upstream_temporal_disabled=False,
        )

    rows = [*other_rows, *provision_rows]
    units_sha256 = _rewrite_units(units_path, rows)
    model = _FakeSentenceTransformer()
    loaded_revisions = []

    def load_model(revision):
        loaded_revisions.append(revision)
        return model

    monkeypatch.setattr(dense_index, "_load_model", load_model)
    monkeypatch.setattr(dense_retrieval, "_load_model", load_model)
    prepare_provision_indexes(units_path, catalog_path, index_dir)
    complete_provision_indexes(units_path, catalog_path, index_dir)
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
    seen_question = None
    seen_windows = None

    def __init__(self, *, device=None, max_length=1024, batch_size=4):
        self.model_info = {
            "name": "BAAI/bge-reranker-v2-m3",
            "revision": "953dc6f6f85a1b2dbfca4c34a2796e7dde08d41e",
            "max_length": max_length,
            "batch_size": batch_size,
            "device": device or "cpu",
        }

    def rerank(self, question, windows):
        type(self).seen_question = question
        type(self).seen_windows = [dict(row) for row in windows]
        return [
            {
                **row,
                "reranker_score": 1.0 if "CLAUSE:2" in row["text"] else 0.5,
            }
            for row in windows
        ]


def test_c1_auto_evaluates_known_intervals_before_loading_models(tmp_path, monkeypatch):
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


def test_c1_clarifies_unresolved_issue_time_before_scoring(tmp_path, monkeypatch):
    index_dir, _units_path, _rows, _units_sha256, loaded_revisions = _indexed_c1(
        tmp_path, monkeypatch
    )
    question = "Điều kiện hưởng BHTN tại ngày 2025-07-01 là gì? Thủ tục nộp hồ sơ thế nào?"

    result = C1Pipeline(index_dir).retrieve(question)

    assert result["status"] == "NEED_TIME_CLARIFICATION"
    assert result["reason_code"] == "MISSING_LEGAL_TIME"
    assert result["eligibility"]["eligible_row_ids"] == [1]
    assert loaded_revisions == []


def test_c1_full_time_clarification_keeps_query_compiler_stage_and_policy_source(
    tmp_path, monkeypatch
):
    index_dir, _units_path, _rows, _units_sha256, _loaded_revisions = _indexed_c1(
        tmp_path, monkeypatch
    )

    def load_graph(pipeline):
        pipeline.graph_binding = {
            "graph_role": "CONTENT_QUERY_SCOPED",
            "normative_graph_status": "NOT_CERTIFIED",
            "logical_units_sha256": "a" * 64,
            "manifest_sha256": "b" * 64,
            "config_sha256": "c" * 64,
        }
        return object()

    monkeypatch.setattr(C1Pipeline, "_load_content_graph", load_graph)
    pipeline = C1Pipeline(
        index_dir,
        graph_dir=tmp_path / "graph",
        graph_config={"policy_version": "test"},
        context_token_budget=4096,
    )
    result = pipeline.retrieve(
        "Điều kiện hưởng BHTN tại ngày 2025-07-01 là gì? Thủ tục nộp hồ sơ thế nào?",
        mode="full",
    )

    assert result["status"] == "NEED_TIME_CLARIFICATION"
    assert result["scope"] == "FULL_C1_RETRIEVAL"
    assert result["end_stage"] == "QUERY_COMPILER"
    assert result["stages"] == ["QUERY_COMPILER"]
    assert result["eligibility"] is None
    assert result["applicability"] == {
        "source": "AUTO_ORDINARY",
        "rules_sha256": None,
        "evaluations": [],
    }
    assert result["graph_binding"]["graph_role"] == "CONTENT_QUERY_SCOPED"
    assert result["models"]["context_tokenizer"] == {
        "name": c1_pipeline._CONTEXT_TOKENIZER_NAME,
        "revision": c1_pipeline._CONTEXT_TOKENIZER_REVISION,
    }
    assert result["models"]["context_token_budget"] == 4096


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


def test_c1_keeps_unrelated_negated_event_fact_out_of_clarification_gate(tmp_path, monkeypatch):
    index_dir, _units_path, _rows, _units_sha256, loaded_revisions = _indexed_c1(
        tmp_path, monkeypatch
    )
    monkeypatch.setattr(c1_pipeline, "B0Reranker", _TrackingReranker)

    result = C1Pipeline(index_dir).retrieve(
        "Tôi chưa ký hợp đồng ngày 01/01/2020. Điều kiện giao kết tại ngày 2025-01-01 là gì?"
    )

    assert result["status"] == "RETRIEVAL_COMPLETE"
    assert result["eligibility"]["eligible_row_ids"]
    assert loaded_revisions


def test_c1_unsupported_issue_decomposition_requests_clarification(tmp_path, monkeypatch):
    index_dir, _units_path, _rows, _units_sha256, loaded_revisions = _indexed_c1(
        tmp_path, monkeypatch
    )

    result = C1Pipeline(index_dir).retrieve(
        "Định nghĩa của HĐLĐ và điều kiện giao kết có ý nghĩa gì?",
        legal_as_of="2025-01-01",
    )

    assert result["status"] == "NEED_CASE_FACT_CLARIFICATION"
    assert result["reason_code"] == "ISSUE_DECOMPOSITION_UNRESOLVED"
    assert loaded_revisions == []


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
    assert result["normative_snapshot_status"] == "NOT_CERTIFIED"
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
    assert {row["source_entity_id"] for row in _TrackingReranker.seen_windows} == expected_sources
    assert loaded_revisions == ["5617a9f61b028005a4858fdac845db406aefb181"]
    assert result["models"]["reranker"]["revision"] == "953dc6f6f85a1b2dbfca4c34a2796e7dde08d41e"
    assert result["applicability"]["source"] == "REVIEWED_DECISIONS"
    assert result["applicability"]["evaluations"] == []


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
        def rerank(self, question, windows):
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


def test_c1_cli_prints_json_for_no_applicable_provisions(tmp_path, monkeypatch, capsys):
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
    assert result["applicability"]["source"] == "AUTO_ORDINARY"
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


def test_c1_scopes_unknown_end_candidate_to_reviewed_effectivity_window_before_channels(
    tmp_path, monkeypatch
):
    index_dir, units_path, rows, _units_sha256, loaded_revisions = _indexed_c1(
        tmp_path,
        monkeypatch,
        unknown_end_source_ids={"provision-version-a"},
    )
    monkeypatch.setattr(c1_pipeline, "B0Reranker", _TrackingReranker)
    pipeline = C1Pipeline(index_dir)
    units_by_source = {row["source_entity_id"]: row for row in rows}
    target = units_by_source["provision-version-a"]
    policy = _policy(target)
    policy["coverage"].update(
        start="2023-01-01",
        end="2025-12-31",
        effectivity_review="VERIFIED_QUERY_WINDOW",
    )
    rules = _rules_envelope(
        units_path,
        [policy, _policy(units_by_source["provision-version-z"])],
    )

    result = pipeline.retrieve(_QUESTION, applicability_rules=rules)

    indexed = [
        row
        for row in result["eligibility"]["decisions"]
        if row["source_entity_id"] == "provision-version-a"
    ]
    assert [(row["issue_id"], row["status"], row["reason_code"]) for row in indexed] == [
        ("issue-1", "UNKNOWN", "POLICY_OUTSIDE_REVIEWED_WINDOW"),
        ("issue-2", "TRUE", "ELIGIBLE_REVIEWED_WINDOW"),
    ]
    assert all(
        {hit["row_id"] for hit in channel} <= set(result["eligibility"]["eligible_row_ids"])
        for channel in result["channels"].values()
    )
    assert result["status"] == "RETRIEVAL_COMPLETE"
    assert target["temporal"]["legal_interval"]["valid_to"] is None
    assert target["temporal"]["legal_interval"]["end_bound_state"] == "UNKNOWN"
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


def test_c1_default_index_dir_uses_binary_scope_bundle():
    assert c1_pipeline._DEFAULT_INDEX_DIR == Path(
        "artifacts/indexes/expand/2026-09-04/c1/binary-scope-2026-10-01"
    )


def test_c1_cli_accepts_rules_file_and_reports_empty_unknown_without_models(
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


def test_c1_full_admission_reserves_capacity_for_required_graph_path():
    pipeline = C1Pipeline.__new__(C1Pipeline)
    issue_id = "issue-1"
    seeds = [f"seed-{index:03}" for index in range(100)]
    endpoint = "graph-endpoint"
    pool = {
        source_id: {
            "source_entity_id": source_id,
            "fusion_rank": index + 1,
            "issue_roles": {issue_id: ["DIRECT_RULE"]},
            "graph_rank": {},
        }
        for index, source_id in enumerate(seeds)
    }
    pool[endpoint] = {
        "source_entity_id": endpoint,
        "fusion_rank": None,
        "issue_roles": {issue_id: ["PROCEDURE_BENEFIT"]},
        "graph_rank": {issue_id: 1},
    }
    paths = [
        {
            "path_id": f"seed-path-{index:03}",
            "node_refs": [{"entity_type": "PROVISION_VERSION", "entity_id": source_id}],
            "steps": [{"edge_id": f"seed-edge-{index:03}", "edge_type": "IMPLEMENTS"}],
        }
        for index, source_id in enumerate(seeds)
    ]
    paths.append(
        {
            "path_id": "z-required-procedure",
            "node_refs": [
                {"entity_type": "PROVISION_VERSION", "entity_id": seeds[0]},
                {"entity_type": "PROVISION_VERSION", "entity_id": endpoint},
            ],
            "steps": [{"edge_id": "required-edge", "edge_type": "IMPLEMENTS"}],
        }
    )

    admitted = pipeline._admit_full_candidates(
        {
            "issues": [
                {
                    "issue_id": issue_id,
                    "required_evidence_roles": ["DIRECT_RULE", "PROCEDURE_BENEFIT"],
                }
            ]
        },
        [{"issue_id": issue_id, "paths": paths}],
        pool,
    )

    admitted_ids = {row["source_entity_id"] for row in admitted}
    assert len(admitted_ids) == 100
    assert seeds[0] in admitted_ids
    assert endpoint in admitted_ids


def test_c1_full_admission_reserves_versions_for_history_interval_coverage():
    pipeline = C1Pipeline.__new__(C1Pipeline)
    issue_id = "history-issue"
    first, second = "history-first", "history-second"
    filler = [f"filler-{index:03}" for index in range(98)]
    pool = {
        source_id: {
            "source_entity_id": source_id,
            "fusion_rank": None,
            "issue_roles": {issue_id: ["DIRECT_RULE"]},
            "issue_segments": {
                issue_id: [
                    {
                        "issue_id": issue_id,
                        "start_inclusive": "2020-01-01",
                        "end_exclusive": "2021-01-01",
                    }
                ]
                if source_id == first
                else [
                    {
                        "issue_id": issue_id,
                        "start_inclusive": "2021-01-01",
                        "end_exclusive": "2022-01-01",
                    }
                ]
                if source_id == second
                else [],
            },
            "graph_rank": {issue_id: 1},
        }
        for source_id in [first, second, *filler]
    }
    paths = [
        {
            "path_id": f"history-path-{index}",
            "node_refs": [{"entity_type": "PROVISION_VERSION", "entity_id": source_id}],
            "steps": [{"edge_id": f"history-edge-{index}", "edge_type": "IMPLEMENTS"}],
        }
        for index, source_id in enumerate((first, second))
    ]

    admitted = pipeline._admit_full_candidates(
        {
            "issues": [
                {
                    "issue_id": issue_id,
                    "required_evidence_roles": ["DIRECT_RULE"],
                    "legal_interval": {"start": "2020-01-01", "end": "2021-12-31"},
                }
            ]
        },
        [{"issue_id": issue_id, "paths": paths}],
        pool,
    )

    admitted_ids = {row["source_entity_id"] for row in admitted}
    assert len(admitted_ids) == 100
    assert {first, second} <= admitted_ids


def test_c1_full_result_packet_passes_bound_context_to_qa_generator():
    pipeline = C1Pipeline.__new__(C1Pipeline)
    pipeline.snapshot_cutoff = "2026-09-04"
    pipeline.context_token_budget = 4096
    pipeline.context_tokenizer = SimpleNamespace(encode=lambda text, add_special_tokens=False: [1])
    pipeline._context_tokenizer_supplied = True
    pipeline.graph_binding = {
        "graph_role": "CONTENT_QUERY_SCOPED",
        "normative_graph_status": "NOT_CERTIFIED",
        "logical_units_sha256": "a" * 64,
        "manifest_sha256": "b" * 64,
        "config_sha256": "c" * 64,
    }
    pipeline.index_input_hashes = {}
    pipeline.dense_manifest = {"encoding": {"precision": "float16"}}
    pipeline.reranker = None
    pipeline.reranker_max_length = 1024
    pipeline.reranker_batch_size = 4
    pipeline.device = "cpu"

    source_id = "version-1"
    unit_id = "unit-1"
    raw_text = "Người lao động phải đáp ứng điều kiện theo Điều 36."
    retrieval_text = f"[DOCUMENT] 45/2019/QH14 — Bộ luật mẫu\n[TEXT] {raw_text}"
    content_hash = hashlib.sha256(retrieval_text.encode("utf-8")).hexdigest()
    provenance = {
        "official_source_url": "https://vbpl.vn/example",
        "artifact_id": "artifact-1",
        "artifact_sha256": "d" * 64,
        "source_locator": "$.provisions.version-1",
    }
    unit = {
        "unit_id": unit_id,
        "unit_type": "PROVISION_VERSION",
        "source_entity_type": "PROVISION_VERSION",
        "source_entity_id": source_id,
        "text_raw": raw_text,
        "retrieval_text": retrieval_text,
        "content_hash": content_hash,
        "provenance": provenance,
        "temporal": {},
    }
    metadata = {
        "unit_id": unit_id,
        "document": {"number": "45/2019/QH14", "title": "Bộ luật mẫu"},
        "structure": {"path": ["ARTICLE:36", "CLAUSE:1", "POINT:a"]},
    }
    query_plan = {
        "question": "Điều kiện tại ngày 2024-01-01 là gì?",
        "legal_as_of": "2024-01-01",
        "case_facts": [],
        "issues": [
            {
                "issue_id": "issue-1",
                "text": "Điều kiện?",
                "evidence_role": "DIRECT_RULE",
                "required_evidence_roles": ["DIRECT_RULE"],
                "time_basis": "LEGAL_AS_OF:2024-01-01",
                "legal_as_of": "2024-01-01",
                "legal_interval": None,
                "case_fact_ids": [],
            }
        ],
    }
    decision_receipt = {
        "query_plan_sha256": query_plan_sha256(query_plan),
        "logical_units_sha256": "a" * 64,
        "decisions": [{"issue_id": "issue-1", "source_entity_id": source_id, "status": "TRUE"}],
    }
    node = {
        "evidence_id": "graph-evidence-1",
        "unit_id": unit_id,
        "unit_type": "PROVISION_VERSION",
        "source_entity_type": "PROVISION_VERSION",
        "source_entity_id": source_id,
        "version_id": source_id,
        "snapshot_cutoff": "2026-09-04",
        "text_raw": raw_text,
        "excerpt": raw_text,
        "content_hash": content_hash,
        "provenance": provenance,
        "temporal": {},
        "roles": ["DIRECT_RULE"],
        "issue_ids": ["issue-1"],
        "origin": "SEED",
        "seed_id": source_id,
    }
    pipeline.units_by_id = {unit_id: unit}
    pipeline.metadata_by_unit_id = {unit_id: metadata}
    pipeline.context_token_budget = 4096

    retrieval_result = pipeline._full_result(
        query_plan,
        decision_receipt,
        {"source": "AUTO_ORDINARY", "rules_sha256": None, "evaluations": []},
        {"exact_reference": [], "dense": [], "bm25": []},
        [],
        [{"unit_id": unit_id, "source_entity_id": source_id, "reranker_score": 1.0}],
        [{"issue_id": "issue-1", "status": "READY", "evidence_nodes": [node], "paths": []}],
        SimpleNamespace(
            query_plan_sha256=query_plan_sha256(query_plan),
            logical_units_sha256="a" * 64,
            snapshot_cutoff="2026-09-04",
            receipt_sha256="e" * 64,
        ),
        "f" * 64,
        {},
        [
            "QUERY_COMPILER",
            "ELIGIBILITY",
            "CHANNELS",
            "RRF",
            "GRAPH_EXPANSION",
            "RERANKER",
            "EVIDENCE_SELECTION",
            "CONTEXT_PROJECTION",
        ],
    )

    selection = retrieval_result["selection"]
    assert selection["selector_policy_version"] == "c1-bounded-feasibility-v1"
    assert selection["search_trace"]["stop_reason"] == "GREEDY_FEASIBLE"
    assert selection["search_trace"]["token_evaluations"] == 2
    assert len(selection["selector_config_sha256"]) == 64
    assert all(len(value) == 64 for value in selection["input_hashes"].values())
    assert selection["atom_exclusions"] == []
    assert retrieval_result["evidence_packet"]["selection"] == selection

    class Retriever:
        def retrieve(self, _question, **options):
            assert options == {"mode": "full"}
            return retrieval_result

    class Generator:
        def count_evidence_tokens(self, context):
            assert context == retrieval_result["generator_context"]
            return 1

        def generate(self, context):
            assert context == retrieval_result["generator_context"]
            return "not-json"

    result = QAPipeline(Retriever(), system="C1", generator=Generator()).run(query_plan["question"])

    assert (
        retrieval_result["evidence_packet"]["generator_context"]
        == retrieval_result["generator_context"]
    )
    assert result["trace"]["generator_output_received"] is True
    assert result["response"]["reason_code"] == "UNSUPPORTED_CLAIM"
