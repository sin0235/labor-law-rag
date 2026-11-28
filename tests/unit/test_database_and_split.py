"""Kiểm thử SQLite LexiDatabase, đặt tên song song Luna và kiến trúc tách Local ↔ Kaggle GPU."""

from __future__ import annotations

import asyncio
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from labor_law_rag.api import remote_gpu
from labor_law_rag.api.database import LexiDatabase
from labor_law_rag.api.remote_gpu import (
    RemoteCatalogProxy,
    RemoteGPUQAService,
    _clean_generated_title,
    generate_conversation_title,
)
from labor_law_rag.api.server import create_app
from labor_law_rag.api.service import _qa_cache_key


def test_gateway_retries_partial_and_separates_worker_runtime_cache(tmp_path, monkeypatch):
    db = LexiDatabase(tmp_path / "qa_runtime_cache.sqlite3")
    service = RemoteGPUQAService("https://worker.example.test", db=db, enable_guardrails=False)
    runtime = {"qa_runtime_key": "rules"}
    monkeypatch.setattr(service, "health", lambda: runtime)
    calls = []

    def worker(*_, **__):
        calls.append(runtime["qa_runtime_key"])
        status = "PARTIAL" if len(calls) == 1 else "ANSWERED"
        return {"status": status, "answer": "Trả lời fixture."}

    monkeypatch.setattr(remote_gpu, "_stream_ndjson_post", worker)
    try:
        question = "Tôi cần làm gì nếu công ty cho thôi việc?"
        assert service.ask(question)["status"] == "PARTIAL"
        assert service.ask(question)["status"] == "ANSWERED"
        assert service.ask(question)["cached"] is True
        runtime["qa_runtime_key"] = "luna"
        assert service.ask(question)["status"] == "ANSWERED"
        assert calls == ["rules", "rules", "luna"]
    finally:
        db.close()


def test_qa_cache_key_keeps_case_fact_identity_and_type():
    options = {
        "system": "c1",
        "model_profile": "flash",
        "legal_as_of": None,
        "legal_interval": None,
    }

    def key(fact_id, value):
        return _qa_cache_key(
            "Tôi cần làm gì?",
            **options,
            case_facts=[{"case_fact_id": fact_id, "type": "USER_CONTEXT", "value": value}],
        )

    assert len({key("a", 0), key("a", False), key("a", "0"), key("b", 0)}) == 4


def _asgi_request(
    app,
    method: str,
    path: str,
    *,
    body: dict[str, Any] | None = None,
    headers: dict[str, str] | None = None,
) -> tuple[int, dict[str, str], bytes]:
    """Gọi trực tiếp ASGI app (có hỗ trợ StreamingResponse mà không cần httpx)."""
    raw_body = json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else b""
    req_headers: list[tuple[bytes, bytes]] = []
    if body is not None:
        req_headers.append((b"content-type", b"application/json"))
        req_headers.append((b"content-length", str(len(raw_body)).encode("ascii")))
    for key, value in (headers or {}).items():
        req_headers.append((key.lower().encode("ascii"), value.encode("utf-8")))

    query_string = b""
    clean_path = path
    if "?" in path:
        clean_path, qs = path.split("?", 1)
        query_string = qs.encode("utf-8")

    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": method.upper(),
        "scheme": "http",
        "path": clean_path,
        "raw_path": clean_path.encode("utf-8"),
        "query_string": query_string,
        "headers": req_headers,
        "client": ("127.0.0.1", 12345),
        "server": ("127.0.0.1", 8000),
    }

    sent_body = False
    status_code = 0
    resp_headers: dict[str, str] = {}
    chunks: list[bytes] = []

    async def _run() -> None:
        done = asyncio.Event()

        async def receive() -> dict[str, Any]:
            nonlocal sent_body
            if not sent_body:
                sent_body = True
                return {"type": "http.request", "body": raw_body, "more_body": False}
            await done.wait()
            return {"type": "http.disconnect"}

        async def send(message: dict[str, Any]) -> None:
            nonlocal status_code, resp_headers
            if message["type"] == "http.response.start":
                status_code = int(message["status"])
                resp_headers = {
                    k.decode("latin1").lower(): v.decode("latin1")
                    for k, v in message.get("headers", [])
                }
            elif message["type"] == "http.response.body":
                data = message.get("body") or b""
                if data:
                    chunks.append(data)
                if not message.get("more_body", False):
                    done.set()

        await app(scope, receive, send)

    asyncio.run(_run())
    return status_code, resp_headers, b"".join(chunks)


def test_lexi_database_crud_search_import_and_cache(tmp_path: Path) -> None:
    db = LexiDatabase(tmp_path / "lexi.sqlite3")
    try:
        conv = db.create_conversation(title="Câu hỏi thử việc ban đầu", draft="nháp")
        assert conv["title_source"] == "initial"
        assert conv["draft"] == "nháp"
        assert conv["message_count"] == 0

        # Thêm tin nhắn user (tự xoá nháp) và assistant (kèm result + thinking snapshot)
        db.append_message(conv["id"], role="user", text="Thử việc 3 tháng có đúng luật không?")
        db.append_message(
            conv["id"],
            role="assistant",
            result={"answer": "Không quá 60 ngày theo Điều 25 BLLĐ 2019", "status": "ANSWERED"},
            thinking={"elapsedSec": 2.4, "steps": [{"key": "RETRIEVAL", "title": "Tra cứu"}]},
        )

        loaded = db.get_conversation(conv["id"])
        assert loaded is not None
        assert loaded["draft"] == ""
        assert loaded["message_count"] == 2
        assert loaded["messages"][0]["role"] == "user"
        assert loaded["messages"][1]["result"]["status"] == "ANSWERED"
        assert loaded["messages"][1]["thinking"]["elapsedSec"] == 2.4

        # Đặt tên bởi LLM được phép khi title_source == 'initial'
        updated = db.update_conversation(
            conv["id"],
            title="Thời gian thử việc tối đa",
            title_source="llm",
            only_if_initial_title=True,
        )
        assert updated is not None
        assert updated["title"] == "Thời gian thử việc tối đa"
        assert updated["title_source"] == "llm"

        # Không ghi đè khi user đã đổi tên hoặc đã có tiêu đề LLM
        ignored = db.update_conversation(
            conv["id"],
            title="Tiêu đề ghi đè sai",
            title_source="llm",
            only_if_initial_title=True,
        )
        assert ignored is not None
        assert ignored["title"] == "Thời gian thử việc tối đa"

        # Tìm kiếm theo cả tiêu đề lẫn nội dung tin nhắn
        assert len(db.list_conversations(q="Điều 25")) == 1
        assert len(db.list_conversations(q="Thời gian thử việc")) == 1
        assert len(db.list_conversations(q="không tồn tại")) == 0

        # Import bỏ qua trùng ID
        imported = db.import_conversations(
            [
                {"id": conv["id"], "title": "Bản trùng bị bỏ qua", "messages": []},
                {
                    "id": "legacy-conv-1",
                    "title": "Hỏi về nghỉ phép năm",
                    "messages": [{"role": "user", "text": "Nghỉ phép năm bao nhiêu ngày?"}],
                },
            ]
        )
        assert imported == 1
        assert db.stats()["conversations"] == 2

        # Persistent QA cache + hit count + hết hạn
        db.put_cache(
            "k1",
            question_norm="thu viec 3 thang",
            system="c1",
            model_profile="pro",
            response={"answer": "Tối đa 60 ngày", "status": "ANSWERED"},
            meta={"used_model": "cx/gpt-6.2-sol"},
            ttl_seconds=300.0,
        )
        hit = db.get_cache("k1")
        assert hit is not None
        assert hit["response"]["answer"] == "Tối đa 60 ngày"
        assert hit["used_model"] == "cx/gpt-6.2-sol"

        # Hết hạn cache
        db._conn.execute(
            "UPDATE qa_cache SET expires_at = ? WHERE cache_key = 'k1'", (time.time() - 5,)
        )
        db._conn.commit()
        assert db.get_cache("k1") is None

        # Xoá hội thoại sẽ cascade xoá messages
        assert db.delete_conversation(conv["id"]) is True
        assert db.get_conversation(conv["id"]) is None
        assert db.stats()["messages"] == 1
    finally:
        db.close()


def test_clean_and_generate_conversation_title() -> None:
    assert (
        _clean_generated_title('Tiêu đề: "Thời gian thử việc tối đa."')
        == "Thời gian thử việc tối đa"
    )
    assert _clean_generated_title("Chủ đề: Nghỉ phép năm\nDòng thừa") == "Nghỉ phép năm"

    captured_auth: list[str] = []

    class Fake9Router(BaseHTTPRequestHandler):
        def log_message(self, format, *args):
            return

        def do_POST(self) -> None:
            captured_auth.append(self.headers.get("Authorization") or "")
            length = int(self.headers.get("Content-Length") or "0")
            _ = self.rfile.read(length)
            body = json.dumps(
                {"choices": [{"message": {"content": '"Quy định thử việc nhân viên văn phòng"'}}]},
                ensure_ascii=False,
            ).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    server = ThreadingHTTPServer(("127.0.0.1", 0), Fake9Router)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        base_url = f"http://127.0.0.1:{server.server_port}/v1"
        title = generate_conversation_title(
            "Công ty bắt thử việc 3 tháng vị trí nhân viên văn phòng có đúng không?",
            base_url=base_url,
            api_key="test-key",
            model="cx/gpt-6-luna",
        )
        assert title == "Quy định thử việc nhân viên văn phòng"
        assert captured_auth == ["Bearer test-key"]
    finally:
        server.shutdown()
        server.server_close()


def test_remote_gpu_service_streaming_auth_and_sqlite_cache(tmp_path: Path) -> None:
    ask_calls: list[dict[str, Any]] = []
    worker_secret = "secret-worker-token"

    class MockKaggleGPUHandler(BaseHTTPRequestHandler):
        def log_message(self, format, *args):
            return

        def do_GET(self) -> None:
            if self.path == "/api/health":
                payload = {
                    "status": "ready",
                    "systems": ["c1"],
                    "snapshot_cutoff": "2026-09-04",
                    "model_profiles": [
                        {"id": "flash", "label": "Flash", "default": False},
                        {"id": "pro", "label": "Pro", "default": True},
                    ],
                    "default_model_profile": "pro",
                }
            elif self.path.startswith("/api/documents"):
                payload = {
                    "items": [{"document_id": "doc-1", "document_number": "45/2019/QH14"}],
                    "total": 1,
                }
            elif self.path == "/documents/doc-1/source":
                body = b"<html><body>Dieu 25</body></html>"
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            else:
                payload = {"documents": [], "total": 0}
            raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def do_POST(self) -> None:
            if self.headers.get("X-Worker-Token") != worker_secret:
                raw = json.dumps({"detail": "Unauthorized"}).encode("utf-8")
                self.send_response(403)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)
                return
            length = int(self.headers.get("Content-Length") or "0")
            body = json.loads(self.rfile.read(length).decode("utf-8"))
            ask_calls.append(body)
            events = [
                {"stage": "RETRIEVAL", "label": "Đang tra cứu"},
                {"narration": {"id": "n1", "delta": "Mình kiểm tra quy định thử việc."}},
                {"narration": {"id": "n1", "done": True}},
                {"substage": "RERANK", "label": "Sắp xếp 2 căn cứ", "docs": ["Điều 25 BLLĐ 2019"]},
                {"draft": "Thời gian thử việc tối đa 60 ngày."},
                {
                    "result": {
                        "question": body["question"],
                        "system": "C1",
                        "status": "ANSWERED",
                        "answer": "Thời gian thử việc tối đa 60 ngày.",
                        "citations": [],
                        "evidence": [],
                        "evidence_path": [],
                        "trace": {"model": "cx/gpt-6.2-sol", "model_profile": "pro"},
                    }
                },
            ]
            self.send_response(200)
            self.send_header("Content-Type", "application/x-ndjson; charset=utf-8")
            self.end_headers()
            for ev in events:
                self.wfile.write((json.dumps(ev, ensure_ascii=False) + "\n").encode("utf-8"))
                self.wfile.flush()

    server = ThreadingHTTPServer(("127.0.0.1", 0), MockKaggleGPUHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    db = LexiDatabase(tmp_path / "split.sqlite3")
    try:
        gpu_url = f"http://127.0.0.1:{server.server_port}"
        catalog = RemoteCatalogProxy(gpu_url, worker_token=worker_secret)
        service = RemoteGPUQAService(
            gpu_url,
            db=db,
            worker_token=worker_secret,
            catalog=catalog,
            cache_replay_delay=0.0,
        )

        health = service.health()
        assert health["gpu_worker_status"] == "ready"
        assert health["db_enabled"] is True
        assert catalog.source_html("doc-1") == "<html><body>Dieu 25</body></html>"

        events_seen: list[dict[str, Any]] = []

        # Lượt 1: gọi Kaggle GPU Worker theo NDJSON stream
        res1 = service.ask(
            "Công ty bắt thử việc 3 tháng có đúng không?",
            system="c1",
            model_profile="pro",
            on_event=events_seen.append,
        )
        assert res1["status"] == "ANSWERED"
        assert len(ask_calls) == 1
        assert any(ev.get("substage") == "RERANK" for ev in events_seen)
        assert any(
            isinstance(ev.get("narration"), dict) and ev["narration"].get("id") == "n1"
            for ev in events_seen
        )
        assert any(ev.get("draft") == "Thời gian thử việc tối đa 60 ngày." for ev in events_seen)

        # Lượt 2: cùng câu hỏi (khác hoa thường/khoảng trắng) -> trúng SQLite cache, không gọi GPU Worker
        res2 = service.ask(
            "  công ty bắt thử việc 3 tháng có đúng không? ",
            system="c1",
            model_profile="pro",
        )
        assert res2["answer"] == res1["answer"]
        assert res2["cached"] is True
        assert len(ask_calls) == 1
    finally:
        db.close()
        server.shutdown()
        server.server_close()


def test_fastapi_server_db_parallel_title_and_worker_token(tmp_path: Path) -> None:
    db = LexiDatabase(tmp_path / "app.sqlite3")
    title_calls: list[str] = []

    class DummyService:
        def health(self) -> dict[str, Any]:
            return {"status": "ready", "systems": ["c1"], "default_model_profile": "pro"}

        def documents(self) -> dict[str, Any]:
            return {"items": [], "total": 0}

        def ask(
            self,
            question: str,
            *,
            system: str = "c1",
            on_event=None,
            **kwargs: Any,
        ) -> dict[str, Any]:
            if on_event:
                on_event({"stage": "RETRIEVAL", "label": "Tra cứu"})
                on_event(
                    {
                        "substage": "EVIDENCE_SELECTED",
                        "label": "Chọn căn cứ",
                        "meta": {"documents": ["Điều 25 BLLĐ 2019"], "evidence_count": 1},
                    }
                )
                on_event(
                    {"narration": {"id": "n1", "phase": "INTRO", "text": "Đang đối chiếu Điều 25."}}
                )
                on_event({"draft": "Thời gian thử việc tối đa 60 ngày."})
            return {
                "question": question,
                "system": system.upper(),
                "status": "ANSWERED",
                "answer": "Thời gian thử việc tối đa 60 ngày.",
                "citations": [],
                "evidence": [],
                "evidence_path": [],
            }

    class DummyCatalog:
        def summary(self) -> dict[str, Any]:
            return {"total_documents": 1}

    def fake_title_gen(question: str) -> str:
        title_calls.append(question)
        return "Thời gian thử việc tối đa"

    app = create_app(
        DummyService(),
        Path("frontend"),
        catalog=DummyCatalog(),
        db=db,
        worker_token="demo-secret",
        title_generator=fake_title_gen,
    )
    try:
        # 1. Summary báo db_enabled = True
        status, _, raw = _asgi_request(app, "GET", "/api/corpus-summary")
        assert status == 200
        assert json.loads(raw)["db_enabled"] is True

        # 2. Tạo cuộc trò chuyện mới qua REST API
        status, _, raw = _asgi_request(
            app, "POST", "/api/conversations", body={"title": "Trò chuyện mới"}
        )
        assert status == 200
        conv_id = json.loads(raw)["conversation"]["id"]

        # 3. Gọi /api/ask thiếu X-Worker-Token bị chặn 401
        status, _, _ = _asgi_request(
            app,
            "POST",
            "/api/ask",
            body={"question": "Thử việc 3 tháng có đúng không?", "conversation_id": conv_id},
        )
        assert status == 401

        # 4. Gọi /api/ask đủ token với stream NDJSON: đặt tên song song + lưu user & assistant + thinking
        status, headers, raw = _asgi_request(
            app,
            "POST",
            "/api/ask",
            body={"question": "Thử việc 3 tháng có đúng không?", "conversation_id": conv_id},
            headers={"Accept": "application/x-ndjson", "X-Worker-Token": "demo-secret"},
        )
        assert status == 200
        assert "application/x-ndjson" in headers.get("content-type", "")
        events = [json.loads(line) for line in raw.decode("utf-8").splitlines() if line.strip()]
        assert any(
            ev.get("conversation_title", {}).get("title") == "Thời gian thử việc tối đa"
            for ev in events
        )
        assert any(ev.get("result", {}).get("status") == "ANSWERED" for ev in events)
        assert len(title_calls) == 1

        # Kiểm dữ liệu đã lưu trong SQLite (gồm cả thinking snapshot và tiêu đề từ LLM)
        status, _, raw = _asgi_request(app, "GET", f"/api/conversations/{conv_id}")
        assert status == 200
        saved = json.loads(raw)["conversation"]
        assert saved["title"] == "Thời gian thử việc tối đa"
        assert saved["title_source"] == "llm"
        assert len(saved["messages"]) == 2
        assert saved["messages"][1]["thinking"]["docs"] == ["Điều 25 BLLĐ 2019"]
        assert saved["messages"][1]["thinking"]["narrations"] == ["Đang đối chiếu Điều 25."]

        # 5. Câu hỏi thứ 2 trong cùng hội thoại không gọi lại title_generator
        status, _, _ = _asgi_request(
            app,
            "POST",
            "/api/ask",
            body={"question": "Nếu lương thử việc dưới 85% thì sao?", "conversation_id": conv_id},
            headers={"Accept": "application/x-ndjson", "X-Worker-Token": "demo-secret"},
        )
        assert status == 200
        assert len(title_calls) == 1
    finally:
        db.close()


def test_official_v2_catalog_fts5_and_gpu_citation_mapping(tmp_path: Path) -> None:
    from labor_law_rag.api.official_v2_catalog import OfficialV2Catalog

    corpus = tmp_path / "r9"
    corpus.mkdir()
    (corpus / "scope_s3.json").write_text(
        json.dumps({"docs": ["139264"], "tiers": {"139264": "cited"}}),
        encoding="utf-8",
    )
    (corpus / "documents.jsonl").write_text(
        json.dumps(
            {
                "id": "139264",
                "number": "45/2019/QH14",
                "title": "Bộ Luật lao động số 45/2019/QH14",
                "doc_type": "Bộ luật",
                "issue_date": "2019-11-20",
                "valid_from": "2021-01-01",
                "valid_to": None,
                "eff_status": "HHL1P",
                "agency": "Quốc hội",
                "has_content": True,
            },
            ensure_ascii=False,
        )
        + "\n",
        encoding="utf-8",
    )
    (corpus / "provisions.jsonl").write_text(
        json.dumps(
            {
                "kind": "article",
                "provision_id": "139264:article:25",
                "doc_id": "139264",
                "doc_number": "45/2019/QH14",
                "label": "25",
                "heading": "Thời gian thử việc",
                "chapter": {"label": "III", "title": "Hợp đồng lao động"},
                "section": None,
                "text": "Điều 25. Thời gian thử việc không quá 60 ngày đối với công việc cần trình độ từ cao đẳng trở lên.",
            },
            ensure_ascii=False,
        )
        + "\n",
        encoding="utf-8",
    )
    (corpus / "relations.jsonl").write_text("", encoding="utf-8")

    cat = OfficialV2Catalog.from_corpus_dir(
        corpus, db_path=tmp_path / "r9_s3.sqlite3", scope="s3", snapshot_cutoff="2026-11-18"
    )
    try:
        assert cat.summary()["documents"] == 1
        assert cat.summary()["provisions"] == 1
        res = cat.catalog(q="45/2019/QH14")
        assert res["total"] == 1
        assert res["documents"][0]["source_status"] == "Hết hiệu lực một phần"
        # Ánh xạ trích dẫn từ Kaggle v51 (version_id khác hẳn) sang đúng Điều 25 của r9
        mapped = cat.citation_target(
            "v51-version-xyz", document_number="45/2019/QH14", locator="Điều 25, Khoản 2"
        )
        assert mapped is not None
        assert mapped["document_id"] == "139264"
        assert mapped["provision_id"] == "139264:article:25"
        assert "/documents/139264?provision=139264%3Aarticle%3A25" in mapped["document_url"]
        hits = cat.search_provisions("thời gian thử việc 60 ngày", limit=2)
        assert len(hits) == 1
        assert hits[0]["provision_id"] == "139264:article:25"
    finally:
        cat.close()
