"""Generator OpenAI-compatible (Luna qua 9router): prompt, gỡ code fence, lỗi HTTP và cấu hình QAService."""

import json
from types import SimpleNamespace

import httpx
import pytest

from labor_law_rag.generation.qa import GenerationError, OutputTruncatedError


@pytest.fixture
def context():
    return {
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


def _generator(monkeypatch, handler, **options):
    from labor_law_rag.generation.openai_compat import OpenAICompatGenerator

    monkeypatch.setenv("TEST_LLM_KEY", "secret-test-key")
    return OpenAICompatGenerator(
        base_url="http://router.test/v1/",
        model="cx/gpt-6-luna",
        api_key_env="TEST_LLM_KEY",
        transport=httpx.MockTransport(handler),
        **options,
    )


def _reply(content, finish="stop", status=200):
    return httpx.Response(
        status,
        json={
            "model": "gpt-6-luna",
            "choices": [{"message": {"content": content}, "finish_reason": finish}],
            "usage": {"prompt_tokens": 10, "completion_tokens": 5},
        },
    )


def test_sends_schema_in_prompt_and_response_format(monkeypatch, context):
    seen = {}

    def handler(request):
        seen["url"] = str(request.url)
        seen["auth"] = request.headers["authorization"]
        seen["body"] = json.loads(request.content)
        return _reply('{"sources":{"E1":true},"coverage":"SUFFICIENT"}')

    generator = _generator(monkeypatch, handler, max_new_tokens=64)
    output = generator.generate(context)

    assert output == '{"sources":{"E1":true},"coverage":"SUFFICIENT"}'
    assert seen["url"] == "http://router.test/v1/chat/completions"
    assert seen["auth"] == "Bearer secret-test-key"
    body = seen["body"]
    assert body["model"] == "cx/gpt-6-luna"
    assert body["max_tokens"] == 64
    assert body["response_format"]["type"] == "json_schema"
    assert "khớp JSON Schema sau" in body["messages"][0]["content"]
    assert (
        json.dumps(
            body["response_format"]["json_schema"]["schema"],
            ensure_ascii=False,
            separators=(",", ":"),
        )
        in body["messages"][0]["content"]
    )
    assert generator.last_call is not None
    assert generator.last_call["fence_stripped"] is False
    assert "secret-test-key" not in json.dumps(generator.model_info)


def test_schema_can_be_left_out_of_prompt(monkeypatch, context):
    generator = _generator(monkeypatch, lambda _request: _reply("{}"), schema_in_prompt=False)
    assert "khớp JSON Schema sau" not in generator.messages(context)[0]["content"]


def test_strips_only_markdown_fence(monkeypatch, context):
    raw = '```json\n{"sources":{},"coverage":"INSUFFICIENT"}\n```'
    generator = _generator(monkeypatch, lambda _request: _reply(raw))
    streamed = []

    assert generator.generate(context, on_text=streamed.append) == (
        '{"sources":{},"coverage":"INSUFFICIENT"}'
    )
    assert streamed == ['{"sources":{},"coverage":"INSUFFICIENT"}']
    assert generator.last_call is not None
    assert generator.last_call["fence_stripped"] is True


def test_length_finish_raises_truncated(monkeypatch, context):
    generator = _generator(monkeypatch, lambda _request: _reply('{"sources":', finish="length"))
    with pytest.raises(OutputTruncatedError):
        generator.generate(context)


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(401, json={"error": {"message": "invalid_jwt"}}),
        httpx.Response(200, json={"choices": []}),
        httpx.Response(502, text="bad gateway"),
    ],
)
def test_http_errors_become_generation_error(monkeypatch, context, response):
    generator = _generator(monkeypatch, lambda _request: response)
    with pytest.raises(GenerationError):
        generator.generate(context)


def test_transport_error_becomes_generation_error(monkeypatch, context):
    def handler(request):
        raise httpx.ConnectError("refused", request=request)

    generator = _generator(monkeypatch, handler)
    with pytest.raises(GenerationError, match="không gọi được generator"):
        generator.generate(context)


def test_missing_api_key_fails_at_construction(monkeypatch):
    from labor_law_rag.generation.openai_compat import OpenAICompatGenerator

    monkeypatch.delenv("TEST_LLM_KEY", raising=False)
    with pytest.raises(GenerationError, match="TEST_LLM_KEY"):
        OpenAICompatGenerator(base_url="http://x/v1", model="m", api_key_env="TEST_LLM_KEY")


def _patch_runtime(monkeypatch, tmp_path, calls):
    import torch

    from labor_law_rag.generation import qa, verifier
    from labor_law_rag.retrieval import b0_pipeline, c1_pipeline

    class Qwen:
        def __init__(self, **_options):
            pytest.fail("không được dựng Qwen khi config chọn generator openai_compat")

    class Verifier:
        def __init__(self, **_options):
            self.model_info = {}

        def _load(self):
            calls.append("verifier")

    class B0:
        def __init__(self, *_args, **_options):
            self.context_tokenizer = object()
            self.reranker = SimpleNamespace(model_info={})
            self.index_input_hashes = {"dense_model": {}}
            self.metadata_rows = []

    class C1:
        def __init__(self, *_args, **_options):
            self.graph_binding = {}

        def _load_content_graph(self):
            calls.append("graph")

    monkeypatch.setattr(torch.cuda, "is_available", lambda: True)
    monkeypatch.setattr(qa, "Qwen3AWQGenerator", Qwen)
    monkeypatch.setattr(verifier, "TransformersNLI", Verifier)
    monkeypatch.setattr(b0_pipeline, "B0Pipeline", B0)
    monkeypatch.setattr(c1_pipeline, "C1Pipeline", C1)
    (tmp_path / "graph_config.json").write_text("{}")


def _config(tmp_path, generator):
    config = tmp_path / "web_qa_config.json"
    config.write_text(
        json.dumps(
            {
                "b0_index_dir": "b0",
                "c1_index_dir": "c1",
                "graph_dir": "graph",
                "graph_config_path": "graph_config.json",
                "max_new_tokens": 512,
                "generator": generator,
            }
        )
    )
    return config


def test_service_uses_openai_compat_generator_from_config(tmp_path, monkeypatch):
    from labor_law_rag.api.service import QAService
    from labor_law_rag.generation import openai_compat

    calls = []
    _patch_runtime(monkeypatch, tmp_path, calls)
    monkeypatch.setattr(
        openai_compat.OpenAICompatGenerator, "_load_model", lambda self: calls.append("generator")
    )
    monkeypatch.setenv("TEST_LLM_KEY", "secret-test-key")
    config = _config(
        tmp_path,
        {
            "backend": "openai_compat",
            "base_url": "http://router.test/v1",
            "model": "cx/gpt-6-luna",
            "api_key_env": "TEST_LLM_KEY",
        },
    )

    service = QAService.from_config(config)

    assert calls == ["graph", "generator", "verifier"]
    generator = service.model_info["generator"]
    assert generator["name"] == "cx/gpt-6-luna"
    assert generator["backend"] == "openai_compat"
    assert generator["max_new_tokens"] == 512


@pytest.mark.parametrize(
    "generator",
    [
        "luna",
        {"backend": "ollama", "base_url": "http://x/v1", "model": "m"},
        {"backend": "openai_compat", "base_url": "http://x/v1", "model": "m", "api_key": "k"},
        {"backend": "openai_compat", "base_url": "", "model": "m"},
    ],
)
def test_service_rejects_invalid_generator_config(tmp_path, monkeypatch, generator):
    from labor_law_rag.api.service import QAService

    _patch_runtime(monkeypatch, tmp_path, [])
    monkeypatch.setenv("LLM_API_KEY", "secret-test-key")
    with pytest.raises(ValueError, match="generator"):
        QAService.from_config(_config(tmp_path, generator))
