"""API HTTP và CLI cho hệ thống hỏi đáp B0/C1."""

from __future__ import annotations

import argparse
import json
import logging
import queue
import re
import threading
from datetime import date
from pathlib import Path
from typing import Any, Literal

from fastapi import FastAPI, Header, HTTPException, Query
from fastapi.encoders import jsonable_encoder
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, StrictStr, field_validator, model_validator

MAX_REQUEST_BYTES = 16 * 1024
logger = logging.getLogger(__name__)


def configure_debug_log(path: str | Path) -> logging.FileHandler:
    """Ghi JSONL riêng tư, append để giữ trace các lượt hỏi trước."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.touch(mode=0o600, exist_ok=True)
    path.chmod(0o600)
    handler = logging.FileHandler(path, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(message)s"))
    debug_logger = logging.getLogger("labor_law_rag.qa_debug")
    debug_logger.addHandler(handler)
    debug_logger.setLevel(logging.DEBUG)
    debug_logger.propagate = False
    return handler


class AskRequest(BaseModel):
    question: str = Field(min_length=1, max_length=1000)
    system: Literal["b0", "c1"] = "c1"
    legal_as_of: StrictStr | None = None
    legal_interval: dict[str, StrictStr] | None = None
    case_facts: list[dict[str, Any]] = Field(default_factory=list, max_length=32)

    @field_validator("question", mode="before")
    @classmethod
    def strip_question(cls, value: Any) -> Any:
        return value.strip() if isinstance(value, str) else value

    @field_validator("legal_as_of")
    @classmethod
    def validate_legal_as_of(cls, value: str | None) -> str | None:
        if value is not None:
            if re.fullmatch(r"\d{4}-\d{2}-\d{2}", value) is None:
                raise ValueError("legal_as_of phải theo định dạng YYYY-MM-DD")
            date.fromisoformat(value)
        return value

    @field_validator("legal_interval", mode="before")
    @classmethod
    def validate_legal_interval(cls, value: Any) -> Any:
        from labor_law_rag.retrieval.query_compiler import (
            QueryCompilationError,
            _validate_interval,
        )

        try:
            return _validate_interval(value, "legal_interval")
        except QueryCompilationError as error:
            raise ValueError(str(error)) from error

    @model_validator(mode="after")
    def validate_time_choice(self) -> AskRequest:
        if self.legal_as_of is not None and self.legal_interval is not None:
            raise ValueError("legal_as_of và legal_interval loại trừ nhau")
        return self

    @field_validator("case_facts", mode="before")
    @classmethod
    def validate_case_facts(cls, value: Any) -> Any:
        from labor_law_rag.retrieval.query_compiler import (
            QueryCompilationError,
            _validate_case_facts,
        )

        try:
            _validate_case_facts(value)
        except QueryCompilationError as error:
            raise ValueError(str(error)) from error
        return value


class _RequestBodyLimit:
    """Giới hạn body trước khi FastAPI phân tích dữ liệu yêu cầu."""

    def __init__(self, app: Any, max_bytes: int) -> None:
        self.app = app
        self.max_bytes = max_bytes

    async def __call__(self, scope: dict[str, Any], receive: Any, send: Any) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        headers = dict(scope.get("headers", ()))
        content_length = headers.get(b"content-length")
        if content_length is not None:
            try:
                if int(content_length) > self.max_bytes:
                    await JSONResponse({"detail": "Request body too large"}, status_code=413)(
                        scope, receive, send
                    )
                    return
            except ValueError:
                pass

        chunks: list[bytes] = []
        size = 0
        while True:
            message = await receive()
            if message["type"] == "http.disconnect":
                return
            if message["type"] != "http.request":
                continue
            chunk = message.get("body", b"")
            size += len(chunk)
            if size > self.max_bytes:
                await JSONResponse({"detail": "Request body too large"}, status_code=413)(
                    scope, receive, send
                )
                return
            chunks.append(chunk)
            if not message.get("more_body", False):
                break

        body = b"".join(chunks)
        replayed = False

        async def replay_receive() -> dict[str, Any]:
            nonlocal replayed
            if not replayed:
                replayed = True
                return {"type": "http.request", "body": body, "more_body": False}
            return await receive()

        await self.app(scope, replay_receive, send)


def _public_health(value: Any) -> Any:
    if isinstance(value, dict):
        return {
            key: _public_health(item)
            for key, item in value.items()
            if "path" not in str(key).casefold()
        }
    if isinstance(value, list):
        return [_public_health(item) for item in value]
    return value


def create_app(service: Any, frontend_dir: str | Path, *, catalog: Any = None) -> FastAPI:
    frontend_dir = Path(frontend_dir)
    app = FastAPI()
    app.add_middleware(_RequestBodyLimit, max_bytes=MAX_REQUEST_BYTES)
    # ponytail: một request GPU mỗi lúc; thêm hàng đợi khi cần phục vụ nhiều người đồng thời.
    ask_lock = threading.Lock()

    @app.get("/api/health")
    def health() -> Any:
        try:
            return jsonable_encoder(_public_health(service.health()))
        except Exception:
            logger.exception("Health check failed")
            raise HTTPException(status_code=503, detail="Service unavailable") from None

    @app.get("/api/documents")
    def documents() -> Any:
        try:
            return service.documents()
        except Exception:
            logger.exception("Corpus documents unavailable")
            raise HTTPException(
                status_code=503, detail="Không tải được danh mục văn bản."
            ) from None

    def read_catalog(method: str, *args: Any, **kwargs: Any) -> Any:
        if catalog is None:
            raise HTTPException(status_code=503, detail="Dữ liệu tra cứu chưa được nạp.")
        try:
            return getattr(catalog, method)(*args, **kwargs)
        except KeyError:
            raise HTTPException(status_code=404, detail="Không tìm thấy dữ liệu.") from None
        except ValueError as error:
            raise HTTPException(status_code=422, detail=str(error)) from None
        except Exception:
            logger.exception("Corpus exploration failed")
            raise HTTPException(status_code=503, detail="Không đọc được dữ liệu tra cứu.") from None

    @app.get("/api/catalog")
    def catalog_list(
        q: str = Query(default="", max_length=500),
        kind: str = Query(default="", max_length=200),
        issuer: str = Query(default="", max_length=200),
        year: str = Query(default="", pattern=r"^(?:\d{4})?$"),
        page: int = Query(default=1, ge=1),
        page_size: int = Query(default=20, ge=1, le=100),
    ) -> Any:
        return read_catalog(
            "catalog", q=q, kind=kind, issuer=issuer, year=year, page=page, page_size=page_size
        )

    @app.get("/api/documents/{document_id}")
    def document_detail(document_id: str) -> Any:
        return read_catalog("document", document_id)

    @app.get("/api/documents/{document_id}/graph")
    def document_graph(
        document_id: str,
        provision_id: str = Query(default="", max_length=200),
        page: int = Query(default=1, ge=1),
        page_size: int = Query(default=40, ge=1, le=100),
    ) -> Any:
        return read_catalog(
            "graph", document_id, provision_id=provision_id, page=page, page_size=page_size
        )

    @app.get("/api/provisions/{provision_id}/compare")
    def compare_versions(
        provision_id: str,
        left_version: str = Query(min_length=1, max_length=200),
        right_version: str = Query(min_length=1, max_length=200),
    ) -> Any:
        return read_catalog("compare", provision_id, left_version, right_version)

    @app.get("/api/provisions/{provision_id}")
    def provision_detail(
        provision_id: str,
        page: int = Query(default=1, ge=1),
        page_size: int = Query(default=20, ge=1, le=100),
    ) -> Any:
        return read_catalog("provision", provision_id, page=page, page_size=page_size)

    @app.get("/api/corpus-summary")
    def corpus_summary() -> Any:
        result = read_catalog("summary")
        return {**result, "qa_available": callable(getattr(service, "ask", None))}

    def execute(request: AskRequest, on_event=None) -> Any:
        from labor_law_rag.retrieval.query_compiler import QueryCompilationError

        if not callable(getattr(service, "ask", None)):
            raise HTTPException(status_code=503, detail="Lexi chưa kết nối runtime hỏi đáp GPU.")
        try:
            return service.ask(
                request.question,
                system=request.system,
                legal_as_of=request.legal_as_of,
                legal_interval=request.legal_interval,
                case_facts=request.case_facts,
                **({"on_event": on_event} if on_event is not None else {}),
            )
        except QueryCompilationError:
            raise HTTPException(status_code=422, detail="Dữ liệu yêu cầu không hợp lệ.") from None
        except Exception:
            logger.exception("QA execution failed")
            raise HTTPException(status_code=500, detail="Không thể xử lý yêu cầu.") from None

    @app.post("/api/ask")
    def ask(request: AskRequest, accept: str | None = Header(default=None)) -> Any:
        if not ask_lock.acquire(blocking=False):
            raise HTTPException(
                status_code=503,
                detail="Hệ thống đang xử lý một yêu cầu khác.",
                headers={"Retry-After": "1"},
            )
        if accept and "application/x-ndjson" in accept:
            events: queue.Queue[dict] = queue.Queue()
            disconnected = threading.Event()

            def emit(event: dict) -> None:
                if not disconnected.is_set():
                    events.put(event)

            def process() -> None:
                try:
                    result = {"result": jsonable_encoder(execute(request, emit))}
                    json.dumps(result, allow_nan=False)
                except HTTPException as error:
                    result = {"error": {"status": error.status_code, "detail": error.detail}}
                except Exception:
                    logger.exception("QA response serialization failed")
                    result = {"error": {"status": 500, "detail": "Không thể xử lý yêu cầu."}}
                finally:
                    ask_lock.release()
                emit(result)

            try:
                threading.Thread(target=process, daemon=True).start()
            except Exception:
                logger.exception("QA worker start failed")
                ask_lock.release()
                raise HTTPException(status_code=503, detail="Service unavailable") from None

            def stream():
                try:
                    yield '{"status":"PROCESSING"}\n'
                    while True:
                        try:
                            event = events.get(timeout=15)
                        except queue.Empty:
                            yield '{"status":"PROCESSING"}\n'
                            continue
                        yield json.dumps(event, ensure_ascii=True, allow_nan=False) + "\n"
                        if "result" in event or "error" in event:
                            return
                finally:
                    disconnected.set()

            return StreamingResponse(
                stream(),
                media_type="application/x-ndjson",
                headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no", "Vary": "Accept"},
            )
        try:
            return execute(request)
        finally:
            ask_lock.release()

    @app.get("/", include_in_schema=False)
    def home() -> FileResponse:
        return FileResponse(frontend_dir / "index.html")

    @app.get("/documents/{document_id}/source", include_in_schema=False)
    def source_document(document_id: str, artifact: str = Query(default="", max_length=200)):
        from labor_law_rag.api.source_document import source_page

        document, content = read_catalog("source_document", document_id, artifact)
        return HTMLResponse(
            source_page(document, content),
            headers={
                "Content-Security-Policy": "default-src 'none'; style-src 'self'; font-src 'self'; base-uri 'none'; frame-ancestors 'none'; form-action 'none'",
                "X-Content-Type-Options": "nosniff",
            },
        )

    @app.get("/documents/{document_id}", include_in_schema=False)
    def document_page(document_id: str) -> FileResponse:
        read_catalog("document", document_id)
        return FileResponse(frontend_dir / "document.html")

    app.mount(
        "/static",
        StaticFiles(directory=frontend_dir / "static"),
        name="static",
    )
    return app


def main() -> None:
    parser = argparse.ArgumentParser(description="Chạy API hệ thống hỏi đáp pháp luật lao động")
    inputs = parser.add_mutually_exclusive_group(required=True)
    inputs.add_argument("--config")
    inputs.add_argument(
        "--catalog-pointer", type=Path, help="Phục vụ corpus expand không nạp model"
    )
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--debug-log", type=Path, help="Đường dẫn JSONL trace riêng tư của backend")
    args = parser.parse_args()

    import uvicorn

    from labor_law_rag.api.catalog import CorpusBrowser
    from labor_law_rag.api.service import QAService

    if args.catalog_pointer:
        catalog = CorpusBrowser.from_pointer(args.catalog_pointer)
        frontend_dir = Path(__file__).resolve().parents[3] / "frontend"
        uvicorn.run(
            create_app(catalog, frontend_dir, catalog=catalog), host=args.host, port=args.port
        )
        return

    config_path = Path(args.config).resolve()
    config = json.loads(config_path.read_text(encoding="utf-8"))
    debug_path = args.debug_log or (
        config.get("debug_log_path") if isinstance(config, dict) else None
    )
    if debug_path:
        configure_debug_log(debug_path)
    if isinstance(config, dict) and "frontend_dir" in config:
        configured_frontend = config["frontend_dir"]
        if not isinstance(configured_frontend, str) or not configured_frontend.strip():
            parser.error("frontend_dir trong config phải là chuỗi không rỗng")
        frontend_dir = Path(configured_frontend)
        if not frontend_dir.is_absolute():
            frontend_dir = config_path.parent / frontend_dir
    else:
        frontend_dir = Path(__file__).resolve().parents[3] / "frontend"
    service = QAService.from_config(args.config)
    catalog = getattr(service, "catalog", None)
    uvicorn.run(create_app(service, frontend_dir, catalog=catalog), host=args.host, port=args.port)


if __name__ == "__main__":
    main()
