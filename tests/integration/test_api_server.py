import json
import logging
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Event
from typing import NoReturn

import pytest
from fastapi.testclient import TestClient

from labor_law_rag.api.server import MAX_REQUEST_BYTES, configure_debug_log, create_app


class StubService:
    def __init__(self) -> None:
        self.calls: list[tuple[str, dict]] = []
        self.health_result = {
            "status": "ready",
            "systems": ["b0", "c1"],
            "snapshot_cutoff": "2026-09-04",
            "scope": "WEB_QA",
            "models": {
                "generator": {"name": "Qwen3-8B-AWQ"},
                "verifier": {"name": "TransformersNLI"},
                "reranker": {"name": "BAAI/bge-reranker-v2-m3"},
            },
            "index_path": "/private/index",
        }

    def health(self) -> dict:
        return self.health_result

    def documents(self) -> dict:
        return {"snapshot_cutoff": "2026-09-04", "documents": []}

    def ask(self, question: str, **kwargs: object) -> dict:
        self.calls.append((question, kwargs))
        return {"answer": "stub"}


def make_client(tmp_path: Path, service: StubService) -> TestClient:
    frontend = tmp_path / "frontend"
    static = frontend / "static"
    static.mkdir(parents=True)
    (frontend / "index.html").write_text("QA home", encoding="utf-8")
    (static / "app.js").write_text("QA asset", encoding="utf-8")
    return TestClient(create_app(service, frontend))


def test_health_and_existing_frontend_are_served(tmp_path: Path) -> None:
    service = StubService()
    with make_client(tmp_path, service) as client:
        health = client.get("/api/health")
        assert health.json() == {
            "status": "ready",
            "systems": ["b0", "c1"],
            "snapshot_cutoff": "2026-09-04",
            "scope": "WEB_QA",
            "models": {
                "generator": {"name": "Qwen3-8B-AWQ"},
                "verifier": {"name": "TransformersNLI"},
                "reranker": {"name": "BAAI/bge-reranker-v2-m3"},
            },
        }
        assert client.get("/").text == "QA home"
        assert client.get("/static/app.js").text == "QA asset"
        assert client.get("/api/documents").json() == service.documents()


def test_debug_log_is_private_append_only_and_not_served(tmp_path, monkeypatch):
    logger = logging.getLogger("labor_law_rag.qa_debug")
    monkeypatch.setattr(logger, "handlers", [])
    monkeypatch.setattr(logger, "level", logging.WARNING)
    monkeypatch.setattr(logger, "propagate", True)
    path = tmp_path / "private" / "qa.jsonl"
    path.parent.mkdir()
    path.write_text('{"existing":true}\n')
    handler = configure_debug_log(path)
    try:
        logger.debug("%s", '{"stage":"REQUEST","question":"private question"}')
        assert path.stat().st_mode & 0o777 == 0o600
        lines = path.read_text().splitlines()
        assert json.loads(lines[0]) == {"existing": True}
        assert json.loads(lines[1])["question"] == "private question"
        with make_client(tmp_path, StubService()) as client:
            assert client.get("/private/qa.jsonl").status_code == 404
            assert client.get("/static/qa.jsonl").status_code == 404
            assert "private question" not in client.get("/api/health").text
    finally:
        logger.removeHandler(handler)
        handler.close()


def test_ask_defaults_to_c1_and_forwards_validated_values(tmp_path: Path) -> None:
    service = StubService()
    with make_client(tmp_path, service) as client:
        response = client.post("/api/ask", json={"question": "  Ai được hưởng trợ cấp?  "})
    assert response.status_code == 200
    assert service.calls == [
        (
            "Ai được hưởng trợ cấp?",
            {"system": "c1", "legal_as_of": None, "legal_interval": None, "case_facts": []},
        )
    ]


def test_ask_forwards_b0_date_and_case_facts(tmp_path: Path) -> None:
    service = StubService()
    facts = [
        {
            "case_fact_id": "contract_end",
            "type": "date",
            "value": "2025-01-01",
            "event": "termination",
        }
    ]
    with make_client(tmp_path, service) as client:
        response = client.post(
            "/api/ask",
            json={
                "question": "Thời hạn báo trước là bao lâu?",
                "system": "b0",
                "legal_as_of": "2025-01-01",
                "legal_interval": None,
                "case_facts": facts,
            },
        )
    assert response.status_code == 200
    assert service.calls == [
        (
            "Thời hạn báo trước là bao lâu?",
            {
                "system": "b0",
                "legal_as_of": "2025-01-01",
                "legal_interval": None,
                "case_facts": facts,
            },
        )
    ]


@pytest.mark.parametrize(
    "payload",
    [
        {"question": "   "},
        {"question": "x" * 4001},
        {"question": "Câu hỏi", "system": "p1"},
        {"question": "Câu hỏi", "legal_as_of": "2025-02-30"},
        {"question": "Câu hỏi", "legal_as_of": "20250101"},
        {"question": "Câu hỏi", "case_facts": [{}] * 33},
        {"question": "Câu hỏi", "case_facts": ["not an object"]},
        {
            "question": "Câu hỏi",
            "case_facts": [{"case_fact_id": "x", "value": {"nested": "object"}}],
        },
        {
            "question": "Câu hỏi",
            "case_facts": [
                {"case_fact_id": "x", "value": "a"},
                {"case_fact_id": "x", "value": "b"},
            ],
        },
        {
            "question": "Câu hỏi",
            "case_facts": [{"case_fact_id": "x", "type": "date", "value": "yesterday"}],
        },
    ],
)
def test_invalid_ask_payloads_are_rejected(tmp_path: Path, payload: dict[str, object]) -> None:
    service = StubService()
    with make_client(tmp_path, service) as client:
        response = client.post("/api/ask", json=payload)
    assert response.status_code == 422
    assert service.calls == []


def test_request_body_over_configured_limit_is_rejected(tmp_path: Path) -> None:
    with make_client(tmp_path, StubService()) as client:
        response = client.post("/api/ask", json={"question": "x" * MAX_REQUEST_BYTES})
    assert response.status_code == 413


def test_service_errors_are_logged_and_sanitized(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    service = StubService()

    def fail(*args: object, **kwargs: object) -> None:
        raise RuntimeError("/private/model/config.yaml")

    service.ask = fail  # type: ignore[method-assign]
    with make_client(tmp_path, service) as client:
        response = client.post("/api/ask", json={"question": "Câu hỏi"})
    assert response.status_code == 500
    assert "/private/model/config.yaml" not in response.text
    assert "QA execution failed" in caplog.text
    assert "RuntimeError" in caplog.text


def test_query_compilation_errors_are_client_errors(tmp_path: Path) -> None:
    from labor_law_rag.retrieval.query_compiler import QueryCompilationError

    service = StubService()

    def fail(*args: object, **kwargs: object) -> None:
        raise QueryCompilationError("private parser detail")

    service.ask = fail  # type: ignore[method-assign]
    with make_client(tmp_path, service) as client:
        response = client.post("/api/ask", json={"question": "Câu hỏi"})
    assert response.status_code == 422
    assert "private parser detail" not in response.text


def test_concurrent_ask_returns_retry_after(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("LEXI_MAX_CONCURRENT_ASKS", "1")
    service = StubService()
    entered = Event()
    release = Event()

    def slow_ask(question: str, **kwargs: object) -> dict:
        entered.set()
        release.wait(timeout=3)
        return {"answer": question}

    service.ask = slow_ask  # type: ignore[method-assign]
    with make_client(tmp_path, service) as client, ThreadPoolExecutor(max_workers=1) as pool:
        first = pool.submit(client.post, "/api/ask", json={"question": "đầu tiên"})
        try:
            assert entered.wait(timeout=2)
            second = client.post("/api/ask", json={"question": "đến sau"})
        finally:
            release.set()
        assert first.result(timeout=3).status_code == 200
    assert second.status_code == 503
    assert second.headers["retry-after"] == "1"


def test_streaming_ask_preserves_result_errors_and_gpu_lock(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("LEXI_MAX_CONCURRENT_ASKS", "1")
    service = StubService()
    entered, release = Event(), Event()

    def slow_ask(question: str, **kwargs: object) -> dict:
        entered.set()
        assert release.wait(timeout=3)
        return {"answer": question}

    service.ask = slow_ask
    headers = {"Accept": "application/x-ndjson"}
    with make_client(tmp_path, service) as client, ThreadPoolExecutor(max_workers=1) as pool:
        first = pool.submit(client.post, "/api/ask", json={"question": "đầu tiên"}, headers=headers)
        try:
            assert entered.wait(timeout=2)
            assert client.post("/api/ask", json={"question": "đến sau"}).status_code == 503
        finally:
            release.set()
        response = first.result(timeout=3)
        events = [json.loads(line) for line in response.text.splitlines()]
        assert response.headers["content-type"].startswith("application/x-ndjson")
        assert events == [{"status": "PROCESSING"}, {"result": {"answer": "đầu tiên"}}]

        def fail(*args: object, **kwargs: object) -> NoReturn:
            raise RuntimeError("private model path")

        service.ask = fail
        response = client.post("/api/ask", json={"question": "lỗi"}, headers=headers)
        error = json.loads(response.text.splitlines()[-1])["error"]
        assert error == {"status": 500, "detail": "Không thể xử lý yêu cầu."}
        assert "private model path" not in response.text
        service.ask = lambda *args, **kwargs: {"answer": "lần sau"}
        assert client.post("/api/ask", json={"question": "lần sau"}).status_code == 200


@pytest.mark.parametrize(
    "interval",
    [
        {"start": "2024-01-01", "end": "2024-03-01"},
        {"start": "2024-03-01", "end": "2024-01-01"},
        {"start": "2024-02-30", "end": "2024-03-01"},
        {"start": "2024-01-01"},
        {"start": "2024-01-01", "end": "2024-03-01", "extra": True},
    ],
)
def test_interval_contract_and_xor(tmp_path, interval):
    service = StubService()
    with make_client(tmp_path, service) as client:
        response = client.post(
            "/api/ask", json={"question": "Lịch sử quy định", "legal_interval": interval}
        )
        assert response.status_code == (
            200 if interval == {"start": "2024-01-01", "end": "2024-03-01"} else 422
        )
        if response.status_code == 200:
            assert service.calls[-1][1]["legal_interval"] == interval
        count = len(service.calls)
        response = client.post(
            "/api/ask",
            json={"question": "Hỏi", "legal_as_of": "2024-01-01", "legal_interval": interval},
        )
        assert response.status_code == 422 and len(service.calls) == count
