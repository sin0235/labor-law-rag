"""Kiểm tra adapter API không đổi quyết định hoặc gọi sai hệ thống."""

import json
from types import SimpleNamespace

import pytest

from labor_law_rag.api.service import _MESSAGES, QAService, _corpus_documents


class Pipeline:
    def __init__(self, status="ANSWERED", response_overrides=None):
        self.status = status
        self.response_overrides = response_overrides or {}
        self.calls = []

    def run(self, question, **options):
        self.calls.append((question, options))
        response = {
            "answer": "Nội dung có căn cứ.",
            "status": self.status,
            "reason_code": "UNKNOWN_EFFECTIVITY_BOUND",
            "legal_as_of": options["legal_as_of"],
            "evidence": [{"evidence_id": "E1", "text": "Nguồn"}],
            "evidence_path": [],
            "citations": [
                {
                    "evidence_id": "E1",
                    "locator": "Điều 35",
                    "document_number": "45/2019/QH14",
                    "title": "Bộ luật Lao động",
                    "version_id": "V1",
                    "url": "https://vbpl.vn/example",
                }
            ],
        }
        response.update(self.response_overrides)
        return {"response": response}


def test_dispatch_preserves_evidence_and_corpus_citations():
    b0, c1 = Pipeline(), Pipeline()
    service = QAService({"b0": b0, "c1": c1})
    result = service.ask("Hỏi", system="b0", legal_as_of="2026-09-04")
    assert len(b0.calls) == 1 and not c1.calls
    assert result["answer"] == "Nội dung có căn cứ."
    assert result["citations"][0]["source_url"] == "https://vbpl.vn/example"
    assert result["citations"][0]["version_id"] == "V1"
    assert result["evidence"] == [{"evidence_id": "E1", "text": "Nguồn"}]
    assert result["system"] == "B0"


def test_partial_answer_keeps_its_content_citations_and_coverage_metadata():
    pipeline = Pipeline(
        "PARTIAL",
        {
            "answer": "Có căn cứ cho phần đã nêu; một vấn đề chưa đủ nguồn.",
            "reason_code": "PARTIAL_EVIDENCE",
            "coverage": "PARTIAL",
            "evidence": [
                {
                    "evidence_id": "E1",
                    "text": "Nguồn",
                    "source_window": {"word_start": 12, "word_end": 13, "total_words": 28},
                }
            ],
        },
    )

    result = QAService({"b0": Pipeline(), "c1": pipeline}).ask("Hỏi")

    assert result["status"] == "PARTIAL"
    assert result["answer"] == "Có căn cứ cho phần đã nêu; một vấn đề chưa đủ nguồn."
    assert result["reason_code"] == "PARTIAL_EVIDENCE"
    assert result["coverage"] == "PARTIAL"
    assert result["citations"][0]["evidence_id"] == "E1"
    assert result["citations"][0]["version_id"] == "V1"
    assert result["citations"][0]["source_url"] == "https://vbpl.vn/example"
    assert result["evidence"][0]["source_window"] == {
        "word_start": 12,
        "word_end": 13,
        "total_words": 28,
    }


@pytest.mark.parametrize("url", ["javascript:alert(1)", "https://user:password@vbpl.vn/doc"])
def test_citation_drops_unsafe_original_url(url):
    class UnsafeCitationPipeline(Pipeline):
        def run(self, question, **options):
            result = super().run(question, **options)
            result["response"]["citations"][0]["url"] = url
            return result

    service = QAService({"b0": Pipeline(), "c1": UnsafeCitationPipeline()})
    citation = service.ask("Hỏi")["citations"][0]
    assert citation["source_url"] is None
    assert citation.get("url") is None


@pytest.mark.parametrize(
    "status", ["INSUFFICIENT_EVIDENCE", "NEED_TIME_CLARIFICATION", "NEED_CASE_FACT_CLARIFICATION"]
)
def test_clarification_and_unknown_are_never_changed_to_answered(status):
    service = QAService({"b0": Pipeline(), "c1": Pipeline(status)})
    result = service.ask("Hỏi")
    assert result["status"] == status
    assert result["reason_code"] == "UNKNOWN_EFFECTIVITY_BOUND"
    assert result["answer"] != "Nội dung có căn cứ."


def test_rejects_unknown_system():
    service = QAService({"b0": Pipeline(), "c1": Pipeline()})
    with pytest.raises(ValueError):
        service.ask("Hỏi", system="p1")


def test_document_catalog_keeps_source_identity_and_has_no_inferred_effectivity():
    rows = [
        {"unit_id": str(i), "document": {"number": number, "title": "Cùng tên"}}
        for i, number in enumerate(["1/2020", "1/2020", "2/2021", "3/2022", None])
    ]
    units = {
        str(i): {"provenance": {"artifact_id": source, "official_source_url": url}}
        for i, (source, url) in enumerate(
            [
                ("a", "https://vbpl.vn/a"),
                ("a", "https://vbpl.vn/a"),
                ("b", "https://vbpl.vn/b"),
                ("c", "javascript:alert(1)"),
                ("d", "https://vbpl.vn/d"),
            ]
        )
    }
    rows.append(
        {
            "unit_id": "relation-summary",
            "unit_type": "RELATION_SUMMARY",
            "document": None,
            "document_references": [{"role": "SOURCE", "number": "45/2019/QH14"}],
        }
    )
    units["relation-summary"] = {
        "provenance": {
            "artifact_id": "support-source",
            "official_source_url": "https://vbpl.vn/support-source",
        }
    }
    documents = _corpus_documents(SimpleNamespace(metadata_rows=rows, units_by_id=units))
    assert documents == [
        {"document_number": "", "title": "Cùng tên", "source_url": "https://vbpl.vn/d"},
        {"document_number": "1/2020", "title": "Cùng tên", "source_url": "https://vbpl.vn/a"},
        {"document_number": "2/2021", "title": "Cùng tên", "source_url": "https://vbpl.vn/b"},
    ]


def test_service_forwards_history_interval():
    b0, c1 = Pipeline(), Pipeline()
    interval = {"start": "2024-01-01", "end": "2024-03-01"}
    result = QAService({"b0": b0, "c1": c1}).ask("Lịch sử", legal_interval=interval)
    assert c1.calls == [
        ("Lịch sử", {"legal_as_of": None, "legal_interval": interval, "case_facts": []})
    ]
    assert not b0.calls and result["status"] == "ANSWERED"


@pytest.mark.parametrize(
    "reason",
    [
        "INVALID_GENERATOR_JSON",
        "INVALID_GENERATOR_CLAIMS",
        "GENERATOR_OUTPUT_TRUNCATED",
        "GENERATOR_UNAVAILABLE",
        "SEMANTIC_VERIFICATION_UNAVAILABLE",
        "PROMPT_BUDGET_EXCEEDED",
        "INVALID_EVIDENCE_PACKET",
        "TOKENIZER_UNAVAILABLE",
        "EVIDENCE_CONTEXT_BUDGET_EXCEEDED",
    ],
)
def test_generation_failure_is_not_displayed_as_missing_legal_evidence(reason):
    response = {
        "status": "RUN_FAILURE",
        "reason_code": reason,
        "answer": "",
        "citations": [],
    }
    pipeline = SimpleNamespace(run=lambda *_args, **_kwargs: {"response": response, "trace": {}})
    result = QAService({"b0": pipeline, "c1": pipeline}).ask("Hỏi", system="b0")
    assert result["reason_code"] == reason
    assert result["status"] == "RUN_FAILURE"
    assert result["answer"] != _MESSAGES["INSUFFICIENT_EVIDENCE"]


@pytest.mark.parametrize(
    "reason", ["UNSUPPORTED_ISSUE_DECOMPOSITION", "ISSUE_DECOMPOSITION_UNRESOLVED"]
)
def test_issue_parser_limit_does_not_request_missing_user_information(reason):
    response = {
        "status": "INSUFFICIENT_EVIDENCE",
        "reason_code": reason,
        "answer": "",
        "citations": [],
    }
    pipeline = SimpleNamespace(run=lambda *_args, **_kwargs: {"response": response, "trace": {}})
    result = QAService({"b0": pipeline, "c1": pipeline}).ask("Hỏi", system="c1")
    assert result["status"] == "INSUFFICIENT_EVIDENCE"
    assert result["reason_code"] == reason
    assert "Hệ thống chưa" in result["answer"]
    assert "bổ sung dữ kiện" not in result["answer"]
    assert "nguồn truy xuất chưa đủ" not in result["answer"].lower()


@pytest.mark.parametrize("graph_valid", [True, False])
@pytest.mark.parametrize("gpu_count", [1, 2])
def test_startup_validates_graph_before_loading_models(
    tmp_path, monkeypatch, graph_valid, gpu_count
):
    import torch

    from labor_law_rag.generation import qa, verifier
    from labor_law_rag.retrieval import b0_pipeline, c1_pipeline

    calls = []
    binding = {"manifest_sha256": "a" * 64}

    class Generator:
        def __init__(self, **_options):
            if "device_map" in _options:
                assert _options["device_map"] == "auto"
            self.model_info = {}

        def _load_model(self):
            calls.append("generator")

    class Verifier(Generator):
        def _load(self):
            calls.append("verifier")

    class B0:
        def __init__(self, *_args, **_options):
            assert _options["device"] is None
            self.context_tokenizer = object()
            self.reranker = SimpleNamespace(model_info={})
            self.index_input_hashes = {"dense_model": {}}
            self.metadata_rows = []

    class C1:
        graph_binding = binding

        def __init__(self, *_args, **options):
            assert options["device"] is None
            assert options["graph_dir"] == tmp_path / "graph"
            assert options["context_token_budget"] == 4096

        def _load_content_graph(self):
            calls.append("graph")
            if not graph_valid:
                raise c1_pipeline.C1PipelineError("graph khác logical units")

    monkeypatch.setattr(torch.cuda, "is_available", lambda: True)
    monkeypatch.setattr(torch.cuda, "device_count", lambda: gpu_count)
    monkeypatch.setattr(qa, "Qwen3AWQGenerator", Generator)
    monkeypatch.setattr(verifier, "TransformersNLI", Verifier)
    monkeypatch.setattr(b0_pipeline, "B0Pipeline", B0)
    monkeypatch.setattr(c1_pipeline, "C1Pipeline", C1)
    config = tmp_path / "web_qa_config.json"
    (tmp_path / "graph_config.json").write_text("{}")
    config.write_text(
        json.dumps(
            {
                "b0_index_dir": "b0",
                "c1_index_dir": "c1",
                "graph_dir": "graph",
                "graph_config_path": "graph_config.json",
            }
        )
    )
    if graph_valid:
        service = QAService.from_config(config)
        assert calls == ["graph", "generator", "verifier"]
        assert service.health()["systems"] == ["b0", "c1"]
        assert service.health()["models"]["c1_retrieval"] == {
            "mode": "full",
            "graph_binding": binding,
        }
    else:
        with pytest.raises(c1_pipeline.C1PipelineError, match="logical units"):
            QAService.from_config(config)
        assert calls == ["graph"]


def test_c1_only_service_init_and_health_report_only_c1():
    service = QAService({"c1": Pipeline()})

    assert service.health()["systems"] == ["c1"]
    assert service.ask("Hỏi")["system"] == "C1"


def test_c1_only_catalog_binds_existing_lineage_and_rejects_mismatch():
    retriever = SimpleNamespace(
        snapshot_cutoff="2026-09-04",
        index_input_hashes={
            "logical_retrieval_units_sha256": "units-sha",
            "catalog_sha256": "catalog-sha",
        },
    )
    pipeline = SimpleNamespace(retriever=retriever)
    catalog = SimpleNamespace(
        snapshot_cutoff="2026-09-04",
        input_hashes={
            "logical_units/logical_retrieval_units.jsonl": "units-sha",
            "catalog/expanded.json": "catalog-sha",
        },
    )

    service = QAService({"c1": pipeline}, catalog=catalog)

    assert service.catalog is catalog
    catalog.input_hashes["logical_units/logical_retrieval_units.jsonl"] = "other-units-sha"
    with pytest.raises(ValueError, match="Catalog"):
        QAService({"c1": pipeline}, catalog=catalog)


@pytest.mark.parametrize("graph_valid", [True, False])
def test_c1_only_config_loads_dense_after_graph_before_models(tmp_path, monkeypatch, graph_valid):
    import torch

    from labor_law_rag.generation import qa, verifier
    from labor_law_rag.retrieval import b0_pipeline, c1_pipeline, dense

    calls = []
    dense_instances = []
    binding = {"manifest_sha256": "a" * 64}
    document = {
        "unit_id": "c1-unit",
        "document": {"number": "45/2019/QH14", "title": "C1 source"},
    }
    unit = {
        "provenance": {
            "artifact_id": "c1-source",
            "official_source_url": "https://vbpl.vn/c1-source",
        }
    }
    c1_models = {"dense": {"name": "C1 dense"}, "reranker": {"name": "C1 reranker"}}

    class Generator:
        def __init__(self, **options):
            assert options["device_map"] == "auto"
            self.model_info = {"name": "generator"}

        def _load_model(self):
            calls.append("generator")

    class Verifier:
        def __init__(self, **_options):
            self.model_info = {"name": "verifier"}

        def _load(self):
            calls.append("verifier")

    class C1:
        graph_binding = binding

        def _models(self):
            return {**c1_models, "reranker": {"name": "C1 reranker", "device": self.device}}

        def __init__(self, index_dir, **options):
            self.index_dir = index_dir
            self.metadata_dir = index_dir / "metadata"
            self.device = options["device"]
            self.dense = None
            self.units_by_id = {"c1-unit": unit}
            self.metadata_by_row_id = {0: document}
            assert options["device"] == "cuda:1"
            assert options["context_tokenizer"] is None

        def _load_content_graph(self):
            calls.append("graph")
            if not graph_valid:
                raise c1_pipeline.C1PipelineError("graph mismatch")

    class DenseRetriever:
        def __init__(self, index_dir, metadata_dir):
            assert index_dir == tmp_path / "c1" / "dense"
            assert metadata_dir == tmp_path / "c1" / "metadata"
            calls.append("dense")
            dense_instances.append(self)

    def reject_b0(*_args, **_options):
        pytest.fail("C1-only startup must not construct B0Pipeline")

    monkeypatch.setattr(torch.cuda, "is_available", lambda: True)
    monkeypatch.setattr(qa, "Qwen3AWQGenerator", Generator)
    monkeypatch.setattr(verifier, "TransformersNLI", Verifier)
    monkeypatch.setattr(b0_pipeline, "B0Pipeline", reject_b0)
    monkeypatch.setattr(c1_pipeline, "C1Pipeline", C1)
    monkeypatch.setattr(dense, "DenseRetriever", DenseRetriever)
    config = tmp_path / "web_qa_config.json"
    (tmp_path / "graph_config.json").write_text("{}")
    config.write_text(
        json.dumps(
            {
                "systems": ["c1"],
                "c1_index_dir": "c1",
                "graph_dir": "graph",
                "graph_config_path": "graph_config.json",
                "device": "cuda:1",
            }
        )
    )

    if not graph_valid:
        with pytest.raises(c1_pipeline.C1PipelineError, match="graph mismatch"):
            QAService.from_config(config)
        assert calls == ["graph"]
        return

    service = QAService.from_config(config)

    assert calls == ["graph", "dense", "generator", "verifier"]
    assert service.health()["systems"] == ["c1"]
    assert service.pipelines["c1"].retriever.dense is dense_instances[0]
    assert service.model_info["dense"] == {"name": "C1 dense"}
    assert service.model_info["reranker"] == {"name": "C1 reranker", "device": "cuda:1"}
    assert service.documents()["documents"] == [
        {
            "document_number": "45/2019/QH14",
            "title": "C1 source",
            "source_url": "https://vbpl.vn/c1-source",
        }
    ]


@pytest.mark.parametrize("systems", [None, [], "c1", ["p1"], ["b0"], ["c1", "c1"]])
def test_from_config_rejects_invalid_systems_before_gpu_startup(tmp_path, monkeypatch, systems):
    import torch

    monkeypatch.setattr(torch.cuda, "is_available", lambda: False)
    config = tmp_path / "web_qa_config.json"
    config.write_text(json.dumps({"systems": systems}))

    with pytest.raises(ValueError, match="systems"):
        QAService.from_config(config)


def test_b0_receives_lookup_context_for_prompt_after_unfiltered_retrieval():
    from types import SimpleNamespace

    from labor_law_rag.generation.qa import QAPipeline

    calls = []
    plan = {
        "issues": [{"issue_id": "i1", "time_basis": "UNRESOLVED"}],
        "unresolved_fields": [{"issue_id": "i1", "reason": "MISSING_LEGAL_TIME"}],
    }

    def retrieve(question, **options):
        calls.append((question, options))
        return {"system": "B0", "query_plan": plan, "channels": {"dense": [1]}}

    pipeline = object.__new__(QAPipeline)
    pipeline.system = "B0"
    pipeline.retriever = SimpleNamespace(retrieve=retrieve)
    context = {
        "lookup_date": "2026-09-04",
        "basis": "AS_OF_SNAPSHOT_SCENARIO",
        "source_url": "https://example.com/snapshot",
        "source_sha256": "a" * 64,
    }
    result = pipeline._retrieve("Câu hỏi", {"query_time_context": context})
    assert calls == [("Câu hỏi", {})]
    assert result["query_plan"]["legal_as_of"] == "2026-09-04"
    assert result["query_plan"]["query_time_context"] == context
    assert result["channels"] == {"dense": [1]}
    assert plan["issues"][0]["time_basis"] == "UNRESOLVED"
