"""Kiểm tra bản nháp streaming tách khỏi kết quả QA đã kiểm chứng."""

import asyncio
import json
from pathlib import Path
from threading import Event
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from labor_law_rag.api.server import create_app
from labor_law_rag.api.service import QAService
from labor_law_rag.generation import qa


def test_draft_only_contains_claim_text_at_every_json_boundary():
    texts = ['Điều kiện "text": "giả" và đường dẫn \\;\nTiếng Việt 😀.', "Căn cứ thứ hai."]
    output = json.dumps(
        {
            "coverage": "FULL",
            "claims": [
                {"claim_id": f"private-{index}", "text": text, "evidence_ids": ["private-source"]}
                for index, text in enumerate(texts)
            ],
        }
    )
    expected = "\n\n".join(texts)
    previous = ""
    for end in range(len(output) + 1):
        preview = qa._draft_answer(output[:end])
        assert expected.startswith(preview)
        assert preview.startswith(previous)
        assert "private" not in preview
        previous = preview
    assert previous == expected


def test_pipeline_progress_is_not_forwarded_as_retrieval_options():
    options_seen, events = [], []

    def retrieve(question, options):
        _ = question
        options_seen.append(options)
        assert events == [{"stage": "RETRIEVAL"}]
        return {"status": "NEED_TIME_CLARIFICATION"}

    pipeline = qa.QAPipeline(SimpleNamespace(), system="C1", generator=SimpleNamespace())
    pipeline._retrieve = retrieve
    result = pipeline.run("Hỏi", legal_as_of=None, on_event=events.append)
    assert options_seen == [{"legal_as_of": None}]
    assert result["response"]["status"] == "NEED_TIME_CLARIFICATION"


def test_service_forwards_stream_callback_without_changing_final_result():
    events = []

    def run(_question, **options):
        callback = options.pop("on_event", None)
        if callback:
            callback({"stage": "VERIFICATION"})
        return {"response": {"status": "INSUFFICIENT_EVIDENCE", "answer": ""}}

    service = QAService({key: SimpleNamespace(run=run) for key in ("b0", "c1")})
    assert service.ask("Hỏi", on_event=events.append) == service.ask("Hỏi")
    assert events == [{"stage": "VERIFICATION"}]


def test_api_stream_keeps_draft_separate_from_terminal_abstention(tmp_path: Path):
    (tmp_path / "static").mkdir()

    def ask(_question, *, on_event, **_options):
        on_event({"stage": "GENERATION"})
        on_event({"draft": "Nội dung chưa kiểm chứng"})
        on_event({"stage": "VERIFICATION"})
        return {"answer": "Chưa đủ căn cứ", "status": "INSUFFICIENT_EVIDENCE"}

    with TestClient(create_app(SimpleNamespace(ask=ask), tmp_path)) as client:
        response = client.post(
            "/api/ask", json={"question": "Hỏi"}, headers={"Accept": "application/x-ndjson"}
        )
    events = [json.loads(line) for line in response.text.splitlines()]
    assert events == [
        {"status": "PROCESSING"},
        {"stage": "GENERATION"},
        {"draft": "Nội dung chưa kiểm chứng"},
        {"stage": "VERIFICATION"},
        {"result": {"answer": "Chưa đủ căn cứ", "status": "INSUFFICIENT_EVIDENCE"}},
    ]


def test_api_delivers_draft_while_worker_is_still_running(tmp_path: Path):
    (tmp_path / "static").mkdir()
    received = Event()
    events = []

    def ask(_question, *, on_event, **_options):
        on_event({"draft": "Đang sinh"})
        assert received.wait(timeout=3), "Bản nháp bị giữ đến khi worker kết thúc"
        return {"answer": "Kết quả cuối"}

    app = create_app(SimpleNamespace(ask=ask), tmp_path)

    async def request():
        async def receive():
            return {"type": "http.request", "body": b'{"question":"Hoi"}'}

        async def send(message):
            if message["type"] == "http.response.body" and message.get("body"):
                for line in message["body"].splitlines():
                    event = json.loads(line)
                    events.append(event)
                    if "draft" in event:
                        received.set()

        await app(
            {
                "type": "http",
                "asgi": {"version": "3.0", "spec_version": "2.4"},
                "http_version": "1.1",
                "method": "POST",
                "scheme": "http",
                "path": "/api/ask",
                "query_string": b"",
                "root_path": "",
                "headers": [
                    (b"content-type", b"application/json"),
                    (b"accept", b"application/x-ndjson"),
                ],
                "server": ("test", 80),
                "client": ("test", 123),
            },
            receive,
            send,
        )

    asyncio.run(request())
    assert events == [
        {"status": "PROCESSING"},
        {"draft": "Đang sinh"},
        {"result": {"answer": "Kết quả cuối"}},
    ]


def test_generator_streams_model_output_without_prompt_or_stdout(monkeypatch, capsys):
    from contextlib import nullcontext

    np = pytest.importorskip("numpy")
    pytest.importorskip("transformers")
    fragments, options_seen = [], []
    tokenizer = SimpleNamespace(
        pad_token_id=0,
        eos_token_id=0,
        decode=lambda ids, **_kw: "".join({1: "{", 2: "Nội dung ", 3: "}", 0: ""}[i] for i in ids),
    )

    def generate(**options):
        options_seen.append(options)
        streamer = options["streamer"]
        streamer.put(np.array([[99, 99]]))
        for token in (1, 2, 3, 0):
            streamer.put(np.array([token]))
        streamer.end()
        assert "".join(fragments) == "{Nội dung }"
        return np.array([[99, 99, 1, 2, 3, 0]])

    generator = qa.Qwen3AWQGenerator()
    input_ids = SimpleNamespace(shape=(1, 2), to=lambda _device: input_ids)
    monkeypatch.setattr(generator, "_encode_prompt", lambda *_args: {"input_ids": input_ids})
    monkeypatch.setattr(generator, "_structured_prefix", lambda _ctx: None)
    monkeypatch.setattr(generator, "_load_model", lambda: None)
    generator._tokenizer = tokenizer
    generator._torch = SimpleNamespace(
        random=SimpleNamespace(fork_rng=lambda **_kw: nullcontext()),
        inference_mode=nullcontext,
        cuda=SimpleNamespace(device_count=lambda: 0),
        manual_seed=lambda _seed: None,
    )
    generator._model = SimpleNamespace(
        get_input_embeddings=lambda: SimpleNamespace(weight=SimpleNamespace(device="cpu")),
        generate=generate,
        generation_config=SimpleNamespace(eos_token_id=0),
    )
    assert generator.generate({}, on_text=fragments.append) == "{Nội dung }"
    assert capsys.readouterr().out == ""
    assert len(options_seen) == 1
