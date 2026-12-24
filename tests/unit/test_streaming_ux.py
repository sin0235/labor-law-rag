"""Kiểm thử tiến trình streaming chi tiết (substage, document chips, segment progress và SSE)."""

from __future__ import annotations

import json
from contextlib import contextmanager
from types import ModuleType, SimpleNamespace
from typing import Any, cast

from labor_law_rag.generation import openai_compat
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
            assert json is not None
            captured_bodies.append(json)
            yield FakeResponse(sse_lines)

    fake_httpx_any: Any = fake_httpx
    fake_httpx_any.HTTPError = FakeHTTPError
    fake_httpx_any.Client = FakeClient
    fake_httpx_any.BaseTransport = object
    fake_httpx_any.Response = FakeResponse
    monkeypatch.setattr(openai_compat, "httpx", fake_httpx)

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
    assert generator.last_call is not None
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
            assert json is not None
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

    fake_httpx_any: Any = fake_httpx
    fake_httpx_any.HTTPError = FakeHTTPError
    fake_httpx_any.Client = FakeClient
    fake_httpx_any.BaseTransport = object
    fake_httpx_any.Response = FakeResponse
    monkeypatch.setattr(openai_compat, "httpx", fake_httpx)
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
    assert default_gen.last_call is not None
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
            assert json is not None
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

    fake_httpx_any: Any = fake_httpx
    fake_httpx_any.HTTPError = FakeHTTPError
    fake_httpx_any.Client = FakeClient
    fake_httpx_any.BaseTransport = object
    fake_httpx_any.Response = FakeResponse
    monkeypatch.setattr(openai_compat, "httpx", fake_httpx)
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
    assert fallback is not None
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


def test_web_service_hides_unverified_draft_and_streams_verified_answer():
    """Chế độ web ẩn bản nháp chưa kiểm chứng, thay bằng substage và stream trực tiếp câu trả lời đã kiểm chứng ở chặng POLISHING."""
    from labor_law_rag.api.service import QAService

    original = (
        "Người lao động đơn phương chấm dứt hợp đồng không xác định thời hạn phải báo trước ít nhất 45 ngày [1]. "
        "Người lao động hợp đồng xác định thời hạn từ 12 đến 36 tháng phải báo trước ít nhất 30 ngày [1]."
    )
    polished_pieces = [
        "Bạn cần báo trước theo loại hợp đồng:\n\n",
        "- Không xác định thời hạn: ít nhất 45 ngày [1].\n",
        "- Xác định thời hạn 12–36 tháng: ít nhất 30 ngày [1].",
    ]
    polished_full = "".join(polished_pieces)

    class DraftThenVerifiedPipeline:
        def run(self, _question, *, on_event=None, **_options):
            emit = on_event or (lambda _e: None)
            emit({"stage": "GENERATION"})
            emit({"draft": "Bản nháp thô chưa kiểm chứng có thể bị xóa"})
            emit({"stage": "VERIFICATION"})
            return {
                "response": {
                    "status": "ANSWERED",
                    "answer_kind": "GROUNDED_ANSWER",
                    "answer": original,
                    "evidence": [{"evidence_id": "E1", "text": "Điều 35"}],
                    "citations": [
                        {
                            "evidence_id": "E1",
                            "document_number": "45/2019/QH14",
                            "locator": "Điều 35",
                            "title": "Bộ Luật lao động số 45/2019/QH14",
                            "url": "https://vbpl.example/45",
                        }
                    ],
                    "evidence_path": [],
                    "legal_as_of": "2026-11-18",
                },
                "trace": {},
            }

    class StreamingPolisher:
        model = "cx/gpt-6-luna"
        fallback_model = None

        def stream_narration(self, messages, *, on_chunk=None, **_kwargs):
            if "BIÊN TẬP LẠI" in messages[0]["content"]:
                for p in polished_pieces:
                    if on_chunk is not None:
                        on_chunk(p)
                return polished_full
            if on_chunk is not None:
                on_chunk("M")  # Mô phỏng narration bị cắt cụt giữa chữ đầu -> không được chốt "M"
            return "M"

    service = QAService(
        {"c1": DraftThenVerifiedPipeline()},
        enable_narration=True,
        narration_generator=StreamingPolisher(),
    )
    events: list[dict] = []
    res = service.ask("Báo trước khi nghỉ việc bao nhiêu ngày?", on_event=events.append)
    assert res["answer"] == polished_full
    # Không phát raw unverified draft; thay bằng substage DRAFTING_ANSWER
    assert not any("draft" in ev for ev in events)
    assert any(ev.get("substage") == "DRAFTING_ANSWER" for ev in events)
    # Stream thật sự câu trả lời đã kiểm chứng trong chặng POLISHING
    streamed_answers = [ev["answer_stream"] for ev in events if "answer_stream" in ev]
    assert len(streamed_answers) == 3
    assert streamed_answers[-1] == polished_full
    # Không chốt narration cụt 1 chữ "M"
    done_narrations = [
        ev["narration"]["text"]
        for ev in events
        if isinstance(ev.get("narration"), dict) and ev["narration"].get("done")
    ]
    assert all(text != "M" for text in done_narrations)


def test_real_model_thinking_streams_sanitized_and_collector_dedups_segments(monkeypatch):
    """Kiểm stream thinking thật từ reasoning_content (lọc ký hiệu JSON nội bộ) và _ThinkingCollector chống spam SELECTING_SEGMENTS."""
    from labor_law_rag.api.server import _ThinkingCollector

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
        'data: {"model":"cx/gpt-6-luna","choices":[{"delta":{"reasoning_content":"Cần phân biệt rõ trợ cấp tai nạn lao động một lần và BHXH một lần khi nghỉ việc. "}}]}',
        'data: {"choices":[{"delta":{"reasoning_content":"Chọn relevant_segment_ids E1.2 cho c1 dựa vào Điều 48."}}]}',
        'data: {"choices":[{"delta":{"content":"{\\"sources\\":{\\"E1\\":true},\\"coverage\\":\\"SUFFICIENT\\"}"}}]}',
        'data: {"choices":[{"delta":{},"finish_reason":"stop"}]}',
        "data: [DONE]",
    ]

    class FakeClient:
        def __init__(self, **_kwargs):
            pass

        @contextmanager
        def stream(self, _method, _url, json=None, **_kwargs):
            yield FakeResponse(sse_lines)

    fake_httpx_any: Any = fake_httpx
    fake_httpx_any.HTTPError = FakeHTTPError
    fake_httpx_any.Client = FakeClient
    fake_httpx_any.BaseTransport = object
    fake_httpx_any.Response = FakeResponse
    monkeypatch.setattr(openai_compat, "httpx", fake_httpx)
    monkeypatch.setenv("TEST_THINK_KEY", "k")

    from labor_law_rag.generation.openai_compat import OpenAICompatGenerator

    gen = OpenAICompatGenerator(
        base_url="http://router.test/v1",
        model="cx/gpt-6-luna",
        api_key_env="TEST_THINK_KEY",
        stream_reasoning=True,
    )
    context = {
        "schema_version": 1,
        "system": "B0",
        "question": "Nghỉ việc có rút bảo hiểm tai nạn một lần không?",
        "case_facts": [],
        "issues": [],
        "evidence_path": [],
        "evidence": [
            {
                "evidence_id": "E1",
                "text": "nguồn fixture",
                "citation": {
                    "document_number": "84/2015/QH13",
                    "title": "Luật ATVSLĐ",
                    "locator": "Điều 48",
                    "version_id": "v1",
                    "url": "https://vbpl.example.test/1",
                },
            }
        ],
    }
    progress_events: list[dict] = []
    with progress_scope(progress_events.append):
        gen.generate(context, on_text=lambda _s: None)

    thinking_events = [ev["thinking"] for ev in progress_events if "thinking" in ev]
    assert thinking_events
    assert thinking_events[-1]["done"] is True
    final_thought = thinking_events[-1]["text"]
    assert "trợ cấp tai nạn lao động" in final_thought
    # Không rò rỉ khóa nội bộ JSON / mã segment
    assert "relevant_segment_ids" not in final_thought
    assert "E1.2" not in final_thought

    # _ThinkingCollector: đưa QUERY_PLAN vào pha initial, cập nhật tại chỗ SELECTING_SEGMENTS và lưu thought
    collector = _ThinkingCollector()
    collector.observe(
        {
            "stage": "RETRIEVAL",
            "substage": "QUERY_PLAN",
            "detail": "Đang phân tích các ý cần tra cứu…",
        }
    )
    collector.observe(
        {
            "stage": "RETRIEVAL",
            "substage": "QUERY_PLAN_READY",
            "detail": "Đã tách 2 ý cần tra cứu · 1 phần ngoài phạm vi",
        }
    )
    for n in range(1, 15):
        collector.observe(
            {
                "stage": "GENERATION",
                "substage": "SELECTING_SEGMENTS",
                "detail": f"Đang chọn lọc {n} đoạn quy định trọng tâm…",
            }
        )
    collector.observe(
        {
            "stage": "VERIFICATION",
            "substage": "VERIFYING_CLAIMS",
            "detail": "Đang đối chiếu 3 nội dung với từng đoạn trích nguồn…",
        }
    )
    collector.observe({"thinking": {"phase": "GENERATION", "text": final_thought, "done": True}})
    snap = collector.snapshot({"status": "ANSWERED"})

    gen_step = next(s for s in snap["steps"] if s["stageKey"] == "GENERATION")
    assert gen_step["substeps"] == ["Đang chọn lọc 14 đoạn quy định trọng tâm…"]
    init_block = next(b for b in snap["irrrs"] if b.get("phase") == "initial")
    assert any("Đã tách 2 ý" in s for s in init_block["steps"])
    deep_block = next(b for b in snap["irrrs"] if b.get("phase") == "continue")
    assert deep_block["thought"] == final_thought
    assert any("Đang đối chiếu 3 nội dung" in s for s in deep_block["steps"])


def test_clean_narration_strips_special_tokens_cyrillic_and_prompt_leaks() -> None:
    from labor_law_rag.api.service import _clean_narration_text

    leaked = (
        "Mình đang đối chiếu quy định cho quý khách khi công ty muốn thay người. "
        "</commentary> </|im_end|> гылара We need must only one sentence 14-28 Vietnamese words. "
        "We have sentence count?"
    )
    cleaned = _clean_narration_text(leaked)
    assert "</commentary>" not in cleaned
    assert "im_end" not in cleaned
    assert "гылара" not in cleaned
    assert "We need" not in cleaned
    assert "Vietnamese words" not in cleaned
    assert "quý khách" not in cleaned.casefold()
    assert "cho bạn khi công ty muốn thay người." in cleaned


def test_merge_duplicate_article_citations_remaps_markers_and_evidence() -> None:
    from labor_law_rag.api.service import _merge_duplicate_article_citations

    response = {
        "status": "ANSWERED",
        "answer_kind": "GROUNDED_ANSWER",
        "answer": (
            "Người lao động cần báo trước ít nhất 45 ngày [1]. "
            "Công ty phải thanh toán đủ lương trong 14 ngày làm việc [2]. "
            "Một số trường hợp được nghỉ không cần báo trước [3][1]."
        ),
        "citations": [
            {
                "evidence_id": "E1",
                "document_number": "45/2019/QH14",
                "locator": "Điều 35",
                "label": "Điều 35 · 45/2019/QH14",
            },
            {
                "evidence_id": "E2",
                "document_number": "45/2019/QH14",
                "locator": "Điều 48",
                "label": "Điều 48 · 45/2019/QH14",
            },
            {
                "evidence_id": "E3",
                "document_number": "45/2019/QH14",
                "locator": "Điều 35",
                "label": "Điều 35 · 45/2019/QH14",
            },
        ],
        "evidence": [
            {"evidence_id": "E1", "text": "Khoản 1 Điều 35: báo trước 45 ngày."},
            {"evidence_id": "E2", "text": "Khoản 1 Điều 48: thanh toán trong 14 ngày làm việc."},
            {"evidence_id": "E3", "text": "Khoản 2 Điều 35: các trường hợp không cần báo trước."},
        ],
        "evidence_path": ["E1", "E2", "E3"],
    }
    _merge_duplicate_article_citations(response)
    assert len(response["citations"]) == 2
    assert [c["locator"] for c in response["citations"]] == ["Điều 35", "Điều 48"]
    assert len(response["evidence"]) == 2
    assert "Khoản 1 Điều 35" in response["evidence"][0]["text"]
    assert "Khoản 2 Điều 35" in response["evidence"][0]["text"]
    assert "[3]" not in response["answer"]
    assert "[1][1]" not in response["answer"]
    assert "không cần báo trước [1]." in response["answer"]
    assert response["evidence_path"] == ["E1", "E2"]


def test_source_excerpts_is_never_cached() -> None:
    from labor_law_rag.api.service import QAService

    calls = 0

    class _ExcerptsPipeline:
        def run(self, question, **_kwargs):
            nonlocal calls
            calls += 1
            return {
                "response": {
                    "status": "ANSWERED",
                    "answer_kind": "SOURCE_EXCERPTS",
                    "question": question,
                    "answer": "Trích dẫn nguyên văn nguồn.",
                    "citations": [],
                    "evidence": [],
                }
            }

    svc = QAService({"c1": _ExcerptsPipeline()}, documents=[], enable_narration=False)
    svc.ask("Nghỉ phép năm được mấy ngày?", system="c1")
    svc.ask("Nghỉ phép năm được mấy ngày?", system="c1")
    # SOURCE_EXCERPTS không bao giờ được lưu vào cache -> phải chạy lại lần 2
    assert calls == 2


def test_compact_prompt_schema_and_flash_transient_retry(monkeypatch) -> None:
    fake_httpx = ModuleType("httpx")

    class FakeHTTPError(Exception):
        pass

    attempts = {"count": 0}

    class FakeResponse:
        def __init__(self, status, payload):
            self.status_code = status
            self.headers = {"content-type": "application/json"}
            self._payload = payload

        def json(self):
            return self._payload

    class FakeClient:
        def __init__(self, **_kwargs):
            pass

        def post(self, _url, json=None):
            assert json is not None
            attempts["count"] += 1
            if attempts["count"] == 1:
                return FakeResponse(503, {"error": {"message": "service_unavailable"}})
            return FakeResponse(
                200,
                {
                    "model": json["model"],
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

    fake_httpx_any: Any = fake_httpx
    fake_httpx_any.HTTPError = FakeHTTPError
    fake_httpx_any.Client = FakeClient
    fake_httpx_any.BaseTransport = object
    fake_httpx_any.Response = FakeResponse
    monkeypatch.setattr(openai_compat, "httpx", fake_httpx)
    monkeypatch.setenv("LLM_API_KEY", "test-key")

    from labor_law_rag.generation.openai_compat import (
        OpenAICompatGenerator,
        _compact_prompt_schema,
    )

    big_enum = [f"E1.{i}" for i in range(1, 35)]
    schema: dict[str, Any] = {
        "type": "object",
        "properties": {
            "relevant_segment_ids": {
                "type": "array",
                "items": {"type": "string", "enum": big_enum},
            }
        },
    }
    compacted = cast(dict[str, Any], _compact_prompt_schema(schema))
    assert "enum" not in compacted["properties"]["relevant_segment_ids"]["items"]
    assert (
        compacted["properties"]["relevant_segment_ids"]["items"]["pattern"] == r"^E[0-9]+\.[0-9]+$"
    )
    # Schema gốc dùng cho response_format phải còn nguyên vẹn
    assert schema["properties"]["relevant_segment_ids"]["items"]["enum"] == big_enum

    gen = OpenAICompatGenerator(
        base_url="http://127.0.0.1:20128/v1",
        model="cx/gpt-6-luna",
        fallback_model=None,
        retry_delay_seconds=0.0,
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
    out = gen.generate(context)
    assert attempts["count"] == 2
    assert '"coverage":"SUFFICIENT"' in out


def test_duplicate_orphan_user_and_empty_assistant_guards() -> None:
    from labor_law_rag.api.server import (
        _is_duplicate_orphan_user,
        _is_persistable_assistant_response,
    )

    # Tin cuối là user trùng nội dung (chưa có assistant) -> tránh nhân bản user mồ côi
    assert _is_duplicate_orphan_user(
        [{"role": "user", "text": "Nghỉ việc cần báo trước bao lâu?"}],
        "  Nghỉ việc cần báo trước bao lâu? ",
    )
    # Tin cuối là assistant -> người dùng hỏi lại câu cũ vẫn phải lưu
    assert not _is_duplicate_orphan_user(
        [
            {"role": "user", "text": "Nghỉ việc cần báo trước bao lâu?"},
            {"role": "assistant", "text": "Theo Điều 35..."},
        ],
        "Nghỉ việc cần báo trước bao lâu?",
    )
    # Dòng assistant rỗng / status=None -> không được ghi vào SQLite
    assert not _is_persistable_assistant_response({"status": None, "answer": ""})
    assert not _is_persistable_assistant_response({"status": "ANSWERED", "answer": "   "})
    assert _is_persistable_assistant_response({"status": "ANSWERED", "answer": "Theo Điều 35..."})


def test_finalize_narration_text_never_emits_cut_mid_sentence() -> None:
    from labor_law_rag.api.service import _finalize_narration_text

    fb = "Mình đang tra cứu quy định lao động liên quan cho bạn nhé."
    # Đoạn bị cắt cụt giữa chừng không có câu hoàn chỉnh trước đó -> phải thay bằng fallback hoặc rỗng
    assert _finalize_narration_text("Bạn đang hưởng", fallback_text=fb) == fb
    assert _finalize_narration_text("Bạn đang nghỉ", fallback_text="") == ""
    # Có câu hoàn chỉnh >= 24 ký tự phía trước + mẩu cụt phía sau -> cắt gọn về dấu câu hoàn chỉnh
    mixed = "Mình đang rà soát chế độ thai sản cho trường hợp này. Đồng thời kiểm tra thêm mức"
    assert (
        _finalize_narration_text(mixed, fallback_text=fb)
        == "Mình đang rà soát chế độ thai sản cho trường hợp này."
    )
    # Đoạn quá dài > 260 ký tự phải cắt về dấu kết câu hoàn chỉnh, không chặt ngang giữa chữ rồi gắn dấu '…'
    long_text = (
        "Mình đang rà soát quy định bảo vệ lao động nữ mang thai khi doanh nghiệp thay đổi cơ cấu tổ chức. "
        + "Đồng thời kiểm tra chi tiết chế độ thai sản và trợ cấp thất nghiệp liên quan cho bạn "
        * 5
    )
    final_long = _finalize_narration_text(long_text, fallback_text=fb)
    assert final_long.endswith(".")
    assert "…" not in final_long
    assert len(final_long) <= 260


def test_qa_service_guidance_reply_preserves_flags_and_blocks_fabricated_citations() -> None:
    from labor_law_rag.api.service import QAService, _has_ungrounded_law_ref

    assert _has_ungrounded_law_ref("Theo Điều 99 Bộ luật Lao động...", question="Hỏi nghỉ phép")
    assert _has_ungrounded_law_ref("Căn cứ 12/2020/NĐ-CP thì...", question="Hỏi nghỉ phép")
    assert _has_ungrounded_law_ref("Bạn được hưởng trợ cấp [1].", question="Hỏi trợ cấp")
    # Nếu chính câu hỏi đã nêu Điều 35 thì nhắc lại trong lời hướng dẫn vẫn hợp lệ
    assert not _has_ungrounded_law_ref(
        "Mình chưa tìm thấy văn bản bổ sung cho tình huống gắn với Điều 35 bạn hỏi.",
        question="Cho mình hỏi Điều 35 áp dụng thế nào?",
    )

    class _InsufficientPipeline:
        def run(self, question: str, **_kwargs):
            return {
                "response": {
                    "status": "INSUFFICIENT_EVIDENCE",
                    "reason_code": "NO_SUPPORTING_EVIDENCE",
                    "question": question,
                    "answer": None,
                    "citations": [],
                    "evidence": [],
                }
            }

    class _GoodEditor:
        def stream_narration(self, messages, **_kwargs):
            return (
                "Mình đã rà soát kho văn bản pháp luật lao động hiện có nhưng chưa tìm thấy "
                "căn cứ trực tiếp cho thủ tục đặc thù bạn hỏi. Bạn có thể bổ sung thêm loại "
                "hợp đồng và thời điểm phát sinh sự việc, hoặc liên hệ cơ quan BHXH địa phương nhé."
            )

    class _HallucinatingEditor:
        def stream_narration(self, messages, **_kwargs):
            return (
                "Theo Điều 99 và Nghị định 12/2020/NĐ-CP [1], bạn chắc chắn được nhận 5 triệu đồng "
                "trong vòng 3 ngày làm việc sau khi nộp hồ sơ."
            )

    events: list[dict] = []
    svc_good = QAService(
        {"c1": _InsufficientPipeline()},
        documents=[],
        narration_generator=_GoodEditor(),
        enable_cache=False,
        enable_narration=True,
    )
    resp_good = svc_good.ask(
        "Thủ tục xác nhận thời gian công tác đặc thù ở tỉnh?",
        system="c1",
        on_event=events.append,
    )
    assert resp_good["status"] == "INSUFFICIENT_EVIDENCE"
    assert resp_good["reason_code"] == "NO_SUPPORTING_EVIDENCE"
    assert resp_good["citations"] == []
    assert resp_good["answer_kind"] == "GUIDANCE_REPLY"
    assert "BHXH địa phương" in resp_good["answer"]
    assert any("answer_stream" in ev for ev in events)

    # Nếu editor tự bịa Điều 99 / [1] -> chặn và rơi về câu hướng dẫn tĩnh an toàn
    svc_bad = QAService(
        {"c1": _InsufficientPipeline()},
        documents=[],
        narration_generator=_HallucinatingEditor(),
        enable_cache=False,
        enable_narration=True,
    )
    resp_bad = svc_bad.ask("Thủ tục xác nhận đặc thù ở tỉnh?", system="c1")
    assert resp_bad["status"] == "INSUFFICIENT_EVIDENCE"
    assert resp_bad["citations"] == []
    assert resp_bad["answer_kind"] == "GUIDANCE_REPLY"
    assert "Điều 99" not in resp_bad["answer"]
    assert "[1]" not in resp_bad["answer"]
    assert "chưa tìm thấy điều khoản trực tiếp" in resp_bad["answer"]

    # Chế độ eval/API (enable_narration=False) giữ nguyên thông điệp hợp đồng cũ
    svc_plain = QAService(
        {"c1": _InsufficientPipeline()},
        documents=[],
        enable_cache=False,
        enable_narration=False,
    )
    resp_plain = svc_plain.ask("Thủ tục xác nhận đặc thù ở tỉnh?", system="c1")
    assert resp_plain["status"] == "INSUFFICIENT_EVIDENCE"
    assert resp_plain.get("answer_kind") is None
    assert "Các nguồn truy xuất chưa đủ" in resp_plain["answer"]


def test_flash_skips_redundant_repair_but_keeps_repair_on_contradiction_or_missing_issue() -> None:
    from labor_law_rag.generation.qa import _should_skip_redundant_repair

    claims = [
        {"claim_id": "c1", "issue_ids": ["i1"], "depends_on": []},
        {"claim_id": "c2", "issue_ids": ["i1"], "depends_on": []},
        {"claim_id": "c3", "issue_ids": ["i2"], "depends_on": []},
        {"claim_id": "c4", "issue_ids": ["i2"], "depends_on": []},
    ]
    # 3/4 (75%) SUPPORTED, 0 CONTRADICTED, đủ cả i1 và i2 -> bỏ REPAIR thừa ở Flash
    v_ok = {
        "claims": [
            {"claim_id": "c1", "verdict": "SUPPORTED", "evidence_verdicts": []},
            {"claim_id": "c2", "verdict": "SUPPORTED", "evidence_verdicts": []},
            {"claim_id": "c3", "verdict": "SUPPORTED", "evidence_verdicts": []},
            {
                "claim_id": "c4",
                "verdict": "UNSUPPORTED",
                "evidence_verdicts": [{"label": "neutral"}],
            },
        ]
    }
    assert _should_skip_redundant_repair(claims, v_ok) is True

    # Có 1 claim CONTRADICTED -> BẮT BUỘC chạy REPAIR
    v_contra = {
        "claims": [
            {"claim_id": "c1", "verdict": "SUPPORTED", "evidence_verdicts": []},
            {"claim_id": "c2", "verdict": "SUPPORTED", "evidence_verdicts": []},
            {"claim_id": "c3", "verdict": "SUPPORTED", "evidence_verdicts": []},
            {
                "claim_id": "c4",
                "verdict": "CONTRADICTED",
                "evidence_verdicts": [{"label": "contradiction"}],
            },
        ]
    }
    assert _should_skip_redundant_repair(claims, v_contra) is False

    # Thiếu hẳn 1 issue (i2 không còn claim SUPPORTED nào) -> BẮT BUỘC chạy REPAIR
    claims_miss = [
        {"claim_id": "c1", "issue_ids": ["i1"], "depends_on": []},
        {"claim_id": "c2", "issue_ids": ["i1"], "depends_on": []},
        {"claim_id": "c3", "issue_ids": ["i1"], "depends_on": []},
        {"claim_id": "c4", "issue_ids": ["i2"], "depends_on": []},
    ]
    assert _should_skip_redundant_repair(claims_miss, v_ok) is False
