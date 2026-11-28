"""Kiểm thử tiến trình streaming chi tiết (substage, document chips, segment progress và SSE)."""

from __future__ import annotations

import json
import sys
from contextlib import contextmanager
from types import ModuleType, SimpleNamespace

from labor_law_rag.generation.answer_layer import ANSWER_LAYER_FORMAT
from labor_law_rag.generation.qa import (
    QAPipeline,
    _context_document_labels,
    _count_selected_segments,
)
from labor_law_rag.retrieval.query_compiler import emit_progress, progress_scope


def test_progress_scope_emits_and_restores_cleanly():
    seen: list[dict] = []
    emit_progress({"stage": "IGNORED"})
    assert seen == []

    with progress_scope(seen.append):
        emit_progress({"stage": "RETRIEVAL", "substage": "QUERY_ANALYSIS"})
        emit_progress({"stage": "RETRIEVAL", "substage": "SEARCH"})

    emit_progress({"stage": "IGNORED_AFTER"})
    assert seen == [
        {"stage": "RETRIEVAL", "substage": "QUERY_ANALYSIS"},
        {"stage": "RETRIEVAL", "substage": "SEARCH"},
    ]


def test_count_selected_segments_only_reads_relevant_segment_ids_before_answer():
    partial = '{"relevant_segment_ids":["E1.2","E1.4"'
    assert _count_selected_segments(partial) == 2
    with_answer = '{"relevant_segment_ids":["E1.2"],"answer":[{"segment_ids":["E1.2","E1.5"]}]}'
    assert _count_selected_segments(with_answer) == 1
    assert _count_selected_segments('{"coverage":"SUFFICIENT"}') == 0


def test_context_document_labels_deduplicates_and_formats_public_citations():
    context = {
        "evidence": [
            {
                "citation": {
                    "document_number": "45/2019/QH14",
                    "locator": "Điều 35",
                    "title": "Bộ luật Lao động",
                }
            },
            {
                "citation": {
                    "document_number": "45/2019/QH14",
                    "locator": "Điều 35",
                    "title": "Bộ luật Lao động",
                }
            },
            {
                "citation": {
                    "document_number": "145/2020/NĐ-CP",
                    "locator": "Điều 7",
                    "title": "Nghị định hướng dẫn",
                }
            },
        ]
    }
    assert _context_document_labels(context) == [
        "Điều 35 · 45/2019/QH14",
        "Điều 7 · 145/2020/NĐ-CP",
    ]


def test_qa_pipeline_emits_context_docs_segment_selection_and_draft():
    from tests.integration.test_answer_layer import _output, _pipeline

    pipeline, _calls = _pipeline([_output()], nli_fail=False, system="C1")
    events: list[dict] = []

    raw_payload = json.dumps(_output(), ensure_ascii=False)

    def streaming_generate(_context, *, repair_feedback=None, on_text=None):
        emit_progress(
            {
                "stage": "GENERATION",
                "substage": "THINKING",
                "detail": "Đang tổng hợp căn cứ và lập luận câu trả lời…",
            }
        )
        if on_text is not None:
            for index in range(0, len(raw_payload), 18):
                on_text(raw_payload[index : index + 18])
        return raw_payload

    pipeline.generator = SimpleNamespace(
        generate=streaming_generate,
        count_evidence_tokens=lambda _ctx: 10,
        model_info={"output_format": ANSWER_LAYER_FORMAT},
    )

    result = pipeline.run("Thử việc bao lâu?", on_event=events.append)
    assert result["response"]["status"] == "ANSWERED"
    substages = [event.get("substage") for event in events if "substage" in event]
    assert "EVIDENCE_SELECTED" in substages
    assert "THINKING" in substages
    assert "SELECTING_SEGMENTS" in substages
    assert "VERIFYING_CLAIMS" in substages
    context_event = next(event for event in events if event.get("substage") == "EVIDENCE_SELECTED")
    assert context_event["meta"]["evidence_count"] == 1
    assert context_event["meta"]["documents"] == ["Điều 25 · 01/TEST"]
    drafts = [event["draft"] for event in events if "draft" in event]
    assert len(drafts) >= 2
    assert drafts[-1].startswith("Nếu là công việc cần trình độ trung cấp")


def test_openai_compat_sse_streams_tokens_and_reasoning_events(monkeypatch):
    """Kiểm luồng SSE thật của OpenAICompatGenerator mà không cần kết nối mạng hay httpx thật."""
    fake_httpx = ModuleType("httpx")

    class FakeHTTPError(Exception):
        pass

    class FakeResponse:
        def __init__(self, lines):
            self.status_code = 200
            self.headers = {"content-type": "text/event-stream; charset=utf-8"}
            self._lines = lines

        def iter_lines(self):
            yield from self._lines

    sse_lines = [
        'data: {"model":"gpt-6-luna","choices":[{"delta":{"reasoning_content":"Phân tích..."}}]}',
        'data: {"choices":[{"delta":{"content":"{\\"sources\\":{\\"E1\\":true},"}}]}',
        'data: {"choices":[{"delta":{"content":"\\"coverage\\":\\"SUFFICIENT\\"}"}}]}',
        'data: {"choices":[{"delta":{},"finish_reason":"stop"}],"usage":{"completion_tokens":8}}',
        "data: [DONE]",
    ]
    captured_bodies: list[dict] = []

    class FakeClient:
        def __init__(self, **_kwargs):
            pass

        @contextmanager
        def stream(self, method, url, json=None):
            assert method == "POST"
            assert url == "http://router.test/v1/chat/completions"
            captured_bodies.append(json)
            yield FakeResponse(sse_lines)

    fake_httpx.HTTPError = FakeHTTPError
    fake_httpx.Client = FakeClient
    fake_httpx.BaseTransport = object
    fake_httpx.Response = FakeResponse
    monkeypatch.setitem(sys.modules, "httpx", fake_httpx)
    sys.modules.pop("labor_law_rag.generation.openai_compat", None)

    from labor_law_rag.generation.openai_compat import OpenAICompatGenerator

    monkeypatch.setenv("TEST_SSE_KEY", "secret-key")
    generator = OpenAICompatGenerator(
        base_url="http://router.test/v1",
        model="cx/gpt-6-luna",
        api_key_env="TEST_SSE_KEY",
    )
    context = {
        "schema_version": 1,
        "system": "B0",
        "question": "Nguồn nói gì?",
        "case_facts": [],
        "issues": [],
        "evidence_path": [],
        "evidence": [
            {
                "evidence_id": "E1",
                "text": "nguồn fixture",
                "citation": {
                    "document_number": "01/TEST",
                    "title": "Nguồn fixture",
                    "locator": "Điều 1",
                    "version_id": "v1",
                    "url": "https://vbpl.example.test/1",
                },
            }
        ],
    }
    pieces: list[str] = []
    progress_events: list[dict] = []
    with progress_scope(progress_events.append):
        output = generator.generate(context, on_text=pieces.append)

    assert captured_bodies[0]["stream"] is True
    assert pieces == ['{"sources":{"E1":true},', '"coverage":"SUFFICIENT"}']
    assert output == '{"sources":{"E1":true},"coverage":"SUFFICIENT"}'
    assert generator.last_call["streamed"] is True
    assert generator.last_call["finish_reason"] == "stop"
    assert progress_events == [
        {
            "stage": "GENERATION",
            "substage": "THINKING",
            "detail": "Đang tổng hợp căn cứ và lập luận câu trả lời…",
        }
    ]
    assert QAPipeline is not None


def test_9router_two_models_and_auto_fallback_without_leaking_secrets(monkeypatch, tmp_path):
    """Kiểm cấu hình 2 model Demo/Test, chọn profile trên QAService, auto-fallback và lọc secret env."""
    from scripts.kaggle_qa_server import build_9router_generator_config, load_public_demo_env

    env_file = tmp_path / ".env"
    env_file.write_text(
        "DOMAIN_TUNEL=lexi.sin-studio.tech\n"
        "9ROUTER_API_KEY=super-secret-do-not-leak\n"
        "CLOUDFLARE_TUNNEL_TOKEN=cf-secret-do-not-leak\n"
        "9ROUTER_BASE_URL=https://router.example/v1\n"
        "MODEL_TEST=cx/gpt-6-luna\n"
        "MODEL_DEMO=cx/gpt-6.2-sol\n",
        encoding="utf-8",
    )
    public_env = load_public_demo_env(env_file)
    assert set(public_env) == {"DOMAIN_TUNEL", "9ROUTER_BASE_URL", "MODEL_TEST", "MODEL_DEMO"}
    gen_cfg = build_9router_generator_config(public_env)
    serialized = json.dumps(gen_cfg, ensure_ascii=False)
    assert "super-secret-do-not-leak" not in serialized
    assert "cf-secret-do-not-leak" not in serialized
    assert gen_cfg["default_profile"] == "pro"
    assert gen_cfg["fallback_profile"] == "flash"
    assert gen_cfg["profiles"]["flash"]["model"] == "cx/gpt-6-luna"
    assert gen_cfg["profiles"]["balance"]["model"] == "cx/gpt-6.1-terra"
    assert gen_cfg["profiles"]["pro"]["model"] == "cx/gpt-6.2-sol"
    assert gen_cfg["profiles"]["flash"]["label"] == "Flash"
    assert gen_cfg["profiles"]["balance"]["label"] == "Balance"
    assert gen_cfg["profiles"]["pro"]["label"] == "Pro"

    fake_httpx = ModuleType("httpx")

    class FakeHTTPError(Exception):
        pass

    calls_seen: list[str] = []

    class FakeResponse:
        def __init__(self, status, payload):
            self.status_code = status
            self.headers = {"content-type": "application/json"}
            self._payload = payload

        def read(self):
            return b""

        def json(self):
            return self._payload

    class FakeClient:
        def __init__(self, **_kwargs):
            pass

        def post(self, _url, json=None):
            model = json["model"]
            calls_seen.append(model)
            if model == "cx/gpt-6.2-sol":
                return FakeResponse(429, {"error": {"message": "rate_limited"}})
            return FakeResponse(
                200,
                {
                    "model": model,
                    "choices": [
                        {
                            "message": {
                                "content": '{"sources":{"E1":true},"coverage":"SUFFICIENT"}'
                            },
                            "finish_reason": "stop",
                        }
                    ],
                },
            )

    fake_httpx.HTTPError = FakeHTTPError
    fake_httpx.Client = FakeClient
    fake_httpx.BaseTransport = object
    fake_httpx.Response = FakeResponse
    monkeypatch.setitem(sys.modules, "httpx", fake_httpx)
    sys.modules.pop("labor_law_rag.generation.openai_compat", None)
    monkeypatch.setenv("9ROUTER_API_KEY", "super-secret-do-not-leak")

    from labor_law_rag.api.service import QAService, _remote_generators

    default_gen, by_profile, profiles, default_id = _remote_generators(gen_cfg, max_new_tokens=2048)
    assert default_id == "pro"
    assert [p["id"] for p in profiles] == ["flash", "balance", "pro"]
    assert [p["label"] for p in profiles] == ["Flash", "Balance", "Pro"]
    assert all("model" not in p for p in profiles)
    assert by_profile["pro"] is default_gen
    assert by_profile["pro"].fallback_model == "cx/gpt-6-luna"
    assert by_profile["balance"].fallback_model == "cx/gpt-6-luna"
    assert by_profile["flash"].fallback_model is None

    context = {
        "schema_version": 1,
        "system": "B0",
        "question": "Nguồn nói gì?",
        "case_facts": [],
        "issues": [],
        "evidence_path": [],
        "evidence": [
            {
                "evidence_id": "E1",
                "text": "nguồn fixture",
                "citation": {
                    "document_number": "01/TEST",
                    "title": "Nguồn fixture",
                    "locator": "Điều 1",
                    "version_id": "v1",
                    "url": "https://vbpl.example.test/1",
                },
            }
        ],
    }
    fallback_events: list[dict] = []
    with progress_scope(fallback_events.append):
        output = default_gen.generate(context)
    assert output == '{"sources":{"E1":true},"coverage":"SUFFICIENT"}'
    assert calls_seen == ["cx/gpt-6.2-sol", "cx/gpt-6-luna"]
    assert default_gen.last_call["fallback_used"] is True
    assert default_gen.last_call["model"] == "cx/gpt-6-luna"
    assert any(event.get("substage") == "MODEL_FALLBACK" for event in fallback_events)

    seen_models: list[str] = []

    class FakePipeline:
        def __init__(self, gen):
            self.generator = gen
            self.retriever = SimpleNamespace(snapshot_cutoff="2026-09-04")

        def run(self, _question, **_options):
            seen_models.append(self.generator.model)
            return {
                "response": {
                    "status": "ANSWERED",
                    "answer": "Ok",
                    "evidence": [],
                    "citations": [],
                    "evidence_path": [],
                    "legal_as_of": "2026-09-04",
                },
                "trace": {},
            }

    service = QAService(
        {"c1": FakePipeline(default_gen)},
        model_generators=by_profile,
        model_profiles=profiles,
        default_model_profile=default_id,
    )
    assert service.health()["default_model_profile"] == "pro"
    assert len(service.health()["model_profiles"]) == 3
    res_pro = service.ask("Hỏi mặc định")
    res_balance = service.ask("Hỏi bản cân bằng", model_profile="balance")
    res_flash = service.ask("Hỏi bản nhanh", model_profile="flash")
    assert seen_models == ["cx/gpt-6.2-sol", "cx/gpt-6.1-terra", "cx/gpt-6-luna"]
    assert res_pro["model_profile"] == "pro"
    assert res_balance["model_profile"] == "balance"
    assert res_flash["model_profile"] == "flash"
    assert res_flash["model_name"] == "cx/gpt-6-luna"


def test_qa_response_cache_and_interleaved_narration(monkeypatch):
    """Kiểm cache 2 tầng chống dao động khi hỏi lại và tường thuật đan xen nhiều đoạn (n1, n2, n3)."""
    from labor_law_rag.api.service import QAService

    run_count = 0

    class SlowPipeline:
        def __init__(self):
            self.generator = None
            self.retriever = SimpleNamespace(snapshot_cutoff="2026-09-04")

        def run(self, question, *, on_event=None, **options):
            nonlocal run_count
            run_count += 1
            emit = on_event or (lambda _e: None)
            emit({"stage": "RETRIEVAL", "substage": "QUERY_ANALYSIS"})
            emit(
                {
                    "stage": "CONTEXT",
                    "substage": "EVIDENCE_SELECTED",
                    "meta": {
                        "evidence_count": 2,
                        "documents": ["Điều 25 · 45/2019/QH14", "Điều 24 · 45/2019/QH14"],
                    },
                }
            )
            emit({"stage": "GENERATION"})
            emit({"draft": "Thời gian thử việc tối đa 30 ngày."})
            emit({"stage": "REPAIR"})
            emit({"stage": "VERIFICATION"})
            if question == "fail-case":
                return {
                    "response": {
                        "status": "INSUFFICIENT_EVIDENCE",
                        "reason_code": "INSUFFICIENT_EVIDENCE",
                        "answer": "",
                        "evidence": [],
                        "citations": [],
                        "evidence_path": [],
                        "legal_as_of": options.get("legal_as_of"),
                    },
                    "trace": {},
                }
            return {
                "response": {
                    "status": "ANSWERED",
                    "answer": f"Kết luận lượt {run_count} tại mốc {options.get('legal_as_of')}.",
                    "evidence": [{"evidence_id": "E1", "text": "Trích Điều 25"}],
                    "citations": [
                        {
                            "evidence_id": "E1",
                            "document_number": "45/2019/QH14",
                            "locator": "Điều 25",
                            "title": "Bộ luật Lao động",
                            "url": "https://vbpl.example/25",
                        }
                    ],
                    "evidence_path": [],
                    "legal_as_of": options.get("legal_as_of"),
                },
                "trace": {},
            }

    class FakeNarrator:
        def __init__(self):
            self.calls: list[dict] = []

        def stream_narration(
            self,
            messages,
            *,
            max_tokens=96,
            temperature=0.72,
            on_chunk=None,
            stop_event=None,
        ):
            assert max_tokens > 0
            assert 0.5 <= temperature <= 1.0
            self.calls.append({"messages": messages, "temperature": temperature})
            user_content = messages[-1]["content"]
            sys_content = messages[0]["content"]
            if "Số căn cứ tìm được" in user_content:
                pieces = [
                    "Có 2 căn cứ nổi bật gồm Điều 25 · 45/2019/QH14, ",
                    "để mình rà kỹ từng ý áp dụng nhé.",
                ]
            elif "kiểm chứng vừa yêu cầu rà lại" in sys_content:
                pieces = ["Mình đang soát nhanh lại một chi tiết cho thật khớp nguyên văn."]
            else:
                pieces = ["Về thời gian thử việc, ", "để mình kiểm tra quy định hiện hành cho bạn."]
            for piece in pieces:
                if stop_event is not None and stop_event.is_set():
                    break
                if on_chunk is not None:
                    on_chunk(piece)
            return "".join(pieces)

    narrator = FakeNarrator()
    service = QAService(
        {"c1": SlowPipeline()},
        enable_cache=True,
        cache_replay_delay=0.0,
        enable_narration=True,
        narration_generator=narrator,
    )

    events_first: list[dict] = []
    first = service.ask(
        "Thử việc nhân viên văn phòng tối đa mấy tháng?",
        legal_as_of="2026-09-04",
        on_event=events_first.append,
    )
    assert run_count == 1
    assert first.get("cached") is not True
    narrations = [e["narration"] for e in events_first if "narration" in e]
    phases = [n["phase"] for n in narrations]
    assert "INTRO" in phases
    assert "POST_RETRIEVAL" in phases
    assert "REPAIR" in phases
    assert len(narrator.calls) == 3
    post_note = next(n["text"] for n in reversed(narrations) if n["phase"] == "POST_RETRIEVAL")
    assert "2 căn cứ" in post_note
    assert "Điều 25 · 45/2019/QH14" in post_note

    # Hỏi lại khác hoa/thường và bỏ dấu hỏi cuối câu -> phải trúng cache, trả 100% cùng câu trả lời.
    events_cached: list[dict] = []
    second = service.ask(
        "  thử việc nhân viên văn phòng tối đa mấy tháng  ",
        legal_as_of="2026-09-04",
        on_event=events_cached.append,
    )
    assert run_count == 1
    assert second["cached"] is True
    assert second["answer"] == first["answer"]
    assert any(e.get("substage") == "CACHE_HIT" for e in events_cached)
    assert any(e.get("narration", {}).get("phase") == "POST_RETRIEVAL" for e in events_cached)
    assert any(e.get("draft") == first["answer"] for e in events_cached)

    # Đổi mốc thời gian -> phải cache miss để giữ đúng bất biến hiệu lực pháp lý.
    third = service.ask(
        "Thử việc nhân viên văn phòng tối đa mấy tháng?",
        legal_as_of="2018-01-01",
    )
    assert run_count == 2
    assert third.get("cached") is not True
    assert "2018-01-01" in third["answer"]

    # Không cache INSUFFICIENT_EVIDENCE.
    r1 = service.ask("fail-case", legal_as_of="2026-09-04")
    r2 = service.ask("fail-case", legal_as_of="2026-09-04")
    assert r1["status"] == "INSUFFICIENT_EVIDENCE"
    assert r2.get("cached") is not True
    assert run_count == 4


def test_openai_compat_prompt_cache_key_and_narration_stream(monkeypatch):
    """Kiểm gửi prompt_cache_key lên 9router và helper stream_narration chịu lỗi an toàn."""
    fake_httpx = ModuleType("httpx")

    class FakeHTTPError(Exception):
        pass

    class FakeResponse:
        def __init__(self, status_code, lines):
            self.status_code = status_code
            self.headers = {"content-type": "text/event-stream"}
            self._lines = lines

        def iter_lines(self):
            yield from self._lines

    captured_bodies: list[dict] = []

    class FakeClient:
        def __init__(self, **_kwargs):
            pass

        @contextmanager
        def stream(self, _method, _url, json=None):
            captured_bodies.append(json)
            if json.get("messages", [{}])[-1].get("content") == "trigger-error":
                raise FakeHTTPError("timeout")
            yield FakeResponse(
                200,
                [
                    'data: {"choices":[{"delta":{"content":"Bạn hỏi về thử việc; "}}]}',
                    'data: {"choices":[{"delta":{"content":"mình sẽ tra cứu ngay."}}]}',
                    "data: [DONE]",
                ],
            )

    fake_httpx.HTTPError = FakeHTTPError
    fake_httpx.Client = FakeClient
    fake_httpx.BaseTransport = object
    fake_httpx.Response = FakeResponse
    monkeypatch.setitem(sys.modules, "httpx", fake_httpx)
    sys.modules.pop("labor_law_rag.generation.openai_compat", None)
    monkeypatch.setenv("TEST_CACHE_KEY", "k")

    from labor_law_rag.generation.openai_compat import OpenAICompatGenerator

    gen = OpenAICompatGenerator(
        base_url="http://router.test/v1",
        model="cx/gpt-6.2-sol",
        fallback_model="cx/gpt-6-luna",
        prompt_cache_key="tlcn-lexi-extract_then_answer-demo",
        api_key_env="TEST_CACHE_KEY",
    )
    chunks: list[str] = []
    text = gen.stream_narration(
        [{"role": "user", "content": "Hỏi thử việc"}],
        on_chunk=chunks.append,
    )
    assert text == "Bạn hỏi về thử việc; mình sẽ tra cứu ngay."
    assert chunks == ["Bạn hỏi về thử việc; ", "mình sẽ tra cứu ngay."]
    assert captured_bodies[0]["model"] == "cx/gpt-6-luna"
    assert captured_bodies[0]["prompt_cache_key"] == "tlcn-lexi-extract_then_answer-demo:narration"

    # Lỗi mạng ở narration phải trả chuỗi rỗng, không raise exception.
    assert gen.stream_narration([{"role": "user", "content": "trigger-error"}]) == ""


def test_citation_target_and_service_attaches_internal_document_url():
    """Kiểm CorpusBrowser.citation_target ánh xạ version_id sang /documents/{id}?provision=...&version=..."""
    from labor_law_rag.api.catalog import CorpusBrowser
    from labor_law_rag.api.service import QAService

    browser = CorpusBrowser()
    browser.snapshot_cutoff = "2026-09-04"
    browser.input_hashes = {
        "logical_units/logical_retrieval_units.jsonl": "u-sha",
        "catalog/expanded.json": "c-sha",
    }
    browser._documents = {
        "doc-45": {"document_id": "doc-45", "document_number": "45/2019/QH14", "title": "BLLĐ"}
    }
    browser._provisions = {"prov-25": {"provision_id": "prov-25", "document_id": "doc-45"}}
    browser._versions = {"ver-25-v1": {"version_id": "ver-25-v1", "provision_id": "prov-25"}}

    target = browser.citation_target("ver-25-v1")
    assert target == {
        "document_id": "doc-45",
        "provision_id": "prov-25",
        "version_id": "ver-25-v1",
        "document_url": "/documents/doc-45?provision=prov-25&version=ver-25-v1",
    }
    fallback = browser.citation_target("missing", document_number="45/2019/qh14")
    assert fallback["document_url"] == "/documents/doc-45"

    class FakePipeline:
        def __init__(self):
            self.retriever = SimpleNamespace(
                snapshot_cutoff="2026-09-04",
                index_input_hashes={
                    "logical_retrieval_units_sha256": "u-sha",
                    "catalog_sha256": "c-sha",
                },
            )

        def run(self, _question, **_options):
            return {
                "response": {
                    "status": "ANSWERED",
                    "answer": "Thời gian thử việc tối đa 30 ngày [1].",
                    "evidence": [{"evidence_id": "E1", "text": "Không quá 30 ngày đối với..."}],
                    "citations": [
                        {
                            "evidence_id": "E1",
                            "document_number": "45/2019/QH14",
                            "locator": "Điều 25",
                            "title": "Bộ luật Lao động",
                            "version_id": "ver-25-v1",
                            "url": "https://vbpl.example/45",
                        }
                    ],
                    "evidence_path": [],
                    "legal_as_of": "2026-09-04",
                },
                "trace": {},
            }

    service = QAService({"c1": FakePipeline()}, catalog=browser)
    res = service.ask("Thử việc tối đa bao lâu?")
    cite = res["citations"][0]
    assert cite["document_url"] == "/documents/doc-45?provision=prov-25&version=ver-25-v1"
    assert cite["document_id"] == "doc-45"
    assert cite["provision_id"] == "prov-25"
    assert cite["source_url"] == "https://vbpl.example/45"


def test_grounded_answer_polish_validation_and_narration_dedup():
    """Kiểm hậu kiểm lớp biên tập câu trả lời, fallback model, khử lặp narration và trích đoạn."""
    from labor_law_rag.api.service import (
        QAService,
        _clean_narration_text,
        _polish_grounded_answer,
        _validate_polished_answer,
    )
    from labor_law_rag.generation.answer_layer import render_excerpt_answer

    original = (
        "Nếu bạn đơn phương chấm dứt hợp đồng lao động, bạn phải báo trước ít nhất 45 ngày nếu "
        "hợp đồng không xác định thời hạn, hoặc ít nhất 30 ngày nếu hợp đồng xác định thời hạn từ "
        "12 đến 36 tháng [2]. Trong thời hạn 14 ngày làm việc kể từ ngày chấm dứt, hai bên thanh "
        "toán đầy đủ các khoản quyền lợi [1]."
    )
    good_polish = (
        "Khi chủ động nghỉ việc, bạn cần lưu ý hai phần chính về báo trước và thanh toán quyền lợi:\n\n"
        "**1. Thời hạn báo trước**\n"
        "- Hợp đồng không xác định thời hạn: báo trước ít nhất 45 ngày [2].\n"
        "- Hợp đồng xác định thời hạn từ 12 đến 36 tháng: báo trước ít nhất 30 ngày [2].\n\n"
        "**2. Thời hạn thanh toán quyền lợi**\n"
        "- Trong vòng 14 ngày làm việc kể từ ngày chấm dứt hợp đồng, hai bên phải thanh toán đầy đủ "
        "các khoản liên quan theo Điều 48 [1]."
    )
    citations = [
        {"label": "Điều 48 · 45/2019/QH14 · Bộ Luật lao động số 45/2019/QH14"},
        {"label": "Điều 35 · 45/2019/QH14 · Bộ Luật lao động số 45/2019/QH14"},
    ]

    assert (
        _validate_polished_answer(
            original,
            good_polish,
            question="Tôi muốn nghỉ việc cần làm thủ tục gì?",
            max_citation_index=2,
            citation_texts=[c["label"] for c in citations],
        )
        == good_polish
    )
    # Xóa mất trích dẫn [2] -> bắt buộc từ chối.
    assert (
        _validate_polished_answer(
            original,
            good_polish.replace("[2]", ""),
            question="Tôi muốn nghỉ việc?",
            max_citation_index=2,
            citation_texts=[c["label"] for c in citations],
        )
        is None
    )
    # Bịa thêm trích dẫn [3] -> từ chối.
    assert (
        _validate_polished_answer(
            original,
            good_polish + " [3]",
            question="Tôi muốn nghỉ việc?",
            max_citation_index=2,
            citation_texts=[c["label"] for c in citations],
        )
        is None
    )
    # Bịa thêm con số 90 ngày không có trong nguồn/câu hỏi/citation -> từ chối.
    assert (
        _validate_polished_answer(
            original,
            good_polish + "\n- Thời hạn khiếu nại bổ sung là 90 ngày [1].",
            question="Tôi muốn nghỉ việc?",
            max_citation_index=2,
            citation_texts=[c["label"] for c in citations],
        )
        is None
    )

    # Ưu tiên model chính, tự fallback sang fallback_model khi model chính trả rỗng.
    tried_models: list[str | None] = []

    class FallbackEditor:
        model = "cx/gpt-6.1-terra"
        fallback_model = "cx/gpt-6-luna"

        def stream_narration(self, _messages, *, model=None, **_kwargs):
            tried_models.append(model)
            if model == self.model:
                return ""
            return good_polish

    polished = _polish_grounded_answer(
        FallbackEditor(),
        question="Tôi muốn nghỉ việc?",
        verified_answer=original,
        citations=citations,
    )
    assert polished == good_polish
    assert tried_models == ["cx/gpt-6.1-terra", "cx/gpt-6-luna"]

    # QAService.ask phải chạy polish cho GROUNDED_ANSWER cả khi không stream (on_event=None) và emit POLISHING khi stream.
    class GroundedPipeline:
        def run(self, _question, **_options):
            return {
                "response": {
                    "status": "ANSWERED",
                    "answer_kind": "GROUNDED_ANSWER",
                    "answer": original,
                    "evidence": [
                        {"evidence_id": "E1", "text": "A"},
                        {"evidence_id": "E2", "text": "B"},
                    ],
                    "citations": [
                        {
                            "evidence_id": "E1",
                            "document_number": "45/2019/QH14",
                            "locator": "Điều 48",
                            "title": "Bộ Luật lao động số 45/2019/QH14",
                            "url": "https://vbpl.example/45",
                        },
                        {
                            "evidence_id": "E2",
                            "document_number": "45/2019/QH14",
                            "locator": "Điều 35",
                            "title": "Bộ Luật lao động số 45/2019/QH14",
                            "url": "https://vbpl.example/45",
                        },
                    ],
                    "evidence_path": [],
                    "legal_as_of": "2026-11-18",
                },
                "trace": {},
            }

    service = QAService(
        {"c1": GroundedPipeline()},
        enable_narration=True,
        narration_generator=FallbackEditor(),
    )
    non_stream_res = service.ask("Tôi muốn nghỉ việc cần làm thủ tục gì?")
    assert non_stream_res["answer"] == good_polish

    stream_events: list[dict] = []
    stream_res = service.ask(
        "Thủ tục nghỉ việc công ty gồm những gì?", on_event=stream_events.append
    )
    assert stream_res["answer"] == good_polish
    assert any(ev.get("substage") == "POLISHING" for ev in stream_events)

    # Khử lặp câu dính liền trong narration.
    doubled = (
        "Mình sẽ kiểm tra quy định nghỉ việc cho bạn.Mình sẽ kiểm tra quy định nghỉ việc cho bạn."
    )
    assert _clean_narration_text(doubled) == "Mình sẽ kiểm tra quy định nghỉ việc cho bạn."

    # render_excerpt_answer không lặp lại số hiệu văn bản khi tiêu đề đã chứa số hiệu đó.
    rendered_excerpt = render_excerpt_answer(
        [{"evidence_id": "E1", "text": "Nội dung điều luật."}],
        {
            "evidence": [
                {
                    "evidence_id": "E1",
                    "citation": {
                        "title": "Bộ Luật lao động số 45/2019/QH14",
                        "document_number": "45/2019/QH14",
                        "locator": "Điều 42",
                    },
                }
            ]
        },
    )
    assert rendered_excerpt.startswith("Trích Bộ Luật lao động số 45/2019/QH14 — Điều 42:\n")
    assert "45/2019/QH14 — 45/2019/QH14" not in rendered_excerpt
