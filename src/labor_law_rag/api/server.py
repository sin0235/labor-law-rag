"""API HTTP và CLI cho hệ thống hỏi đáp B0/C1."""

from __future__ import annotations

import argparse
import hmac
import json
import logging
import os
import queue
import re
import threading
import time
import unicodedata
from collections import deque
from collections.abc import Callable
from datetime import date
from pathlib import Path
from typing import Any, ClassVar, Literal

from fastapi import FastAPI, Header, HTTPException, Query, Request
from fastapi.encoders import jsonable_encoder
from fastapi.responses import (
    FileResponse,
    HTMLResponse,
    JSONResponse,
    RedirectResponse,
    StreamingResponse,
)
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, StrictStr, field_validator, model_validator

from labor_law_rag.api.auth import (
    DEFAULT_OAUTH_STATE_TTL_SECONDS,
    DEFAULT_SECURITY_HEADERS,
    OAUTH_STATE_COOKIE_NAME,
    SESSION_COOKIE_NAME,
    AuthConfig,
    AuthFlowError,
    EmailPasswordAuthService,
    build_cookie_header,
    build_google_authorize_url,
    check_csrf_and_origin,
    exchange_google_code,
    generate_pkce_pair,
    is_https_request,
    parse_cookies,
    resolve_base_url,
    resolve_google_redirect_uri,
    sanitize_next_path,
    sign_token,
    validate_google_profile,
    verify_signed_token,
)

MAX_REQUEST_BYTES = 32 * 1024
logger = logging.getLogger(__name__)


def compose_question_with_attachments(
    question: str,
    attachments: list[dict[str, Any]] | None,
) -> str:
    """Ghép gọn ngữ cảnh văn bản/đoạn bôi đen (cây cấu trúc) vào truy vấn, giới hạn token đầu vào."""
    if not attachments:
        return question
    blocks: list[str] = []
    budget = 1200
    for raw in attachments[:4]:
        if not isinstance(raw, dict):
            continue
        kind = str(raw.get("kind") or "document").strip().lower()
        doc_num = str(raw.get("document_number") or "").strip()[:80]
        doc_title = str(raw.get("document_title") or "").strip()[:180]
        status_txt = str(raw.get("source_status") or "").strip()[:60]
        eff_from = str(raw.get("effective_from") or "").strip()[:32]
        path_raw = raw.get("structure_path")
        path_parts = (
            [str(p).strip()[:120] for p in path_raw if isinstance(p, str) and p.strip()][:5]
            if isinstance(path_raw, list)
            else []
        )
        articles_raw = raw.get("articles")
        articles = (
            [str(a).strip()[:60] for a in articles_raw if isinstance(a, str) and a.strip()][:10]
            if isinstance(articles_raw, list)
            else []
        )
        excerpt = " ".join(str(raw.get("excerpt") or "").split())
        truncated = bool(raw.get("truncated"))

        header_bits: list[str] = []
        if doc_num:
            header_bits.append(f"Văn bản {doc_num}")
        if doc_title and doc_title.casefold() != doc_num.casefold():
            header_bits.append(doc_title)
        meta_bits = [b for b in (status_txt, f"Hiệu lực: {eff_from}" if eff_from else "") if b]
        head = " — ".join(header_bits) if header_bits else "Văn bản đang xem"
        if meta_bits:
            head = f"{head} ({', '.join(meta_bits)})"

        lines = [head]
        if path_parts:
            lines.append(f"Cấu trúc: {' > '.join(path_parts)}")
        if articles:
            lines.append(f"Điều khoản liên quan: {', '.join(articles)}")
        if kind == "structure" or truncated:
            if excerpt:
                lines.append(f'Mở đầu đoạn chọn (đã rút gọn theo cấu trúc): "{excerpt[:220]}"')
        elif excerpt:
            remain = max(120, min(680, budget - sum(len(x) for x in lines)))
            clipped = excerpt[:remain] + ("…" if len(excerpt) > remain else "")
            lines.append(f'Đoạn người dùng bôi đen: "{clipped}"')

        block = " | ".join(lines)
        if budget <= 80:
            break
        if len(block) > budget:
            block = block[:budget].rstrip() + "…"
        blocks.append(block)
        budget -= len(block)

    if not blocks:
        return question
    ctx_text = "\n".join(f"- {b}" for b in blocks)
    return f"[Ngữ cảnh văn bản người dùng đang xem:\n{ctx_text}]\nCâu hỏi: {question}"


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
    question: str = Field(min_length=1, max_length=4000)
    system: Literal["b0", "c1"] = "c1"
    legal_as_of: StrictStr | None = None
    legal_interval: dict[str, StrictStr] | None = None
    case_facts: list[dict[str, Any]] = Field(default_factory=list, max_length=32)
    model_profile: StrictStr | None = Field(default=None, max_length=64)
    conversation_id: StrictStr | None = Field(default=None, max_length=128)
    context_attachments: list[dict[str, Any]] = Field(default_factory=list, max_length=6)

    @field_validator("question", mode="before")
    @classmethod
    def strip_question(cls, value: Any) -> Any:
        return unicodedata.normalize("NFC", value).strip() if isinstance(value, str) else value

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


class _SecurityHeadersMiddleware:
    """Bổ sung các HTTP Security Headers chuẩn cho mọi phản hồi."""

    def __init__(self, app: Any) -> None:
        self.app = app

    async def __call__(self, scope: dict[str, Any], receive: Any, send: Any) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        async def send_with_headers(message: dict[str, Any]) -> None:
            if message["type"] == "http.response.start":
                raw_headers = list(message.get("headers") or [])
                existing = {bytes(k).lower() for k, _ in raw_headers}
                for key, value in DEFAULT_SECURITY_HEADERS.items():
                    key_bytes = key.lower().encode("latin-1")
                    if key_bytes not in existing:
                        raw_headers.append((key_bytes, value.encode("latin-1")))
                message["headers"] = raw_headers
            await send(message)

        await self.app(scope, receive, send_with_headers)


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


def _sanitize_model_profiles_for_client(
    profiles: list[dict[str, Any]] | None,
    default_profile: str | None,
) -> tuple[list[dict[str, Any]], str | None]:
    """Khóa chế độ `pro` trên UI và chuyển mặc định sang profile khả dụng khác."""
    if not profiles:
        safe_default = None if (default_profile or "").casefold() == "pro" else default_profile
        return [], safe_default
    sanitized: list[dict[str, Any]] = []
    fallback_default: str | None = None
    for item in profiles:
        if not isinstance(item, dict):
            continue
        pid = str(item.get("id") or "").strip()
        is_pro = pid.casefold() == "pro"
        entry = {
            **item,
            "disabled": bool(item.get("disabled")) or is_pro,
            **({"locked_reason": "Tạm khóa"} if is_pro else {}),
        }
        if is_pro:
            entry["default"] = False
        elif fallback_default is None and not entry["disabled"]:
            fallback_default = pid
        sanitized.append(entry)
    resolved_default = default_profile
    if not resolved_default or resolved_default.casefold() == "pro":
        resolved_default = (
            "balance"
            if any(
                str(x.get("id") or "").casefold() == "balance" and not x.get("disabled")
                for x in sanitized
            )
            else fallback_default
        )
    return sanitized, resolved_default


def _is_duplicate_orphan_user(existing_msgs: list[dict[str, Any]], question: str) -> bool:
    """Trả True nếu tin nhắn cuối cùng trong hội thoại đang là user mồ côi trùng nguyên văn câu hỏi."""
    if not existing_msgs:
        return False
    last_msg = existing_msgs[-1]
    if not isinstance(last_msg, dict) or last_msg.get("role") != "user":
        return False
    return str(last_msg.get("text") or "").strip() == str(question or "").strip()


def _is_persistable_assistant_response(response: object) -> bool:
    """Chặn lưu dòng assistant rỗng (status=None hoặc answer trắng) do lỗi stream/gateway."""
    if not isinstance(response, dict):
        return False
    status = response.get("status")
    answer = response.get("answer")
    return (
        isinstance(status, str)
        and bool(status.strip())
        and isinstance(answer, str)
        and bool(answer.strip())
    )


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


class HelperRequest(BaseModel):
    task: StrictStr = Field(default="generic", max_length=64)
    system_prompt: StrictStr = Field(min_length=1, max_length=8000)
    user_content: StrictStr = Field(min_length=1, max_length=8000)
    max_tokens: int = Field(default=160, ge=1, le=512)
    temperature: float = Field(default=0.15, ge=0.0, le=1.5)


class ConversationCreateRequest(BaseModel):
    id: StrictStr | None = Field(default=None, max_length=128)
    title: StrictStr | None = Field(default=None, max_length=120)
    draft: StrictStr | None = Field(default=None, max_length=2000)


class ConversationUpdateRequest(BaseModel):
    title: StrictStr | None = Field(default=None, max_length=120)
    draft: StrictStr | None = Field(default=None, max_length=2000)
    pinned: bool | None = None


class ConversationImportRequest(BaseModel):
    conversations: list[dict[str, Any]] = Field(default_factory=list, max_length=200)


class AuthRegisterRequest(BaseModel):
    username: StrictStr = Field(min_length=3, max_length=64)
    email: StrictStr = Field(min_length=5, max_length=254)
    password: StrictStr = Field(min_length=1, max_length=128)
    name: StrictStr | None = Field(default=None, max_length=120)


class AuthLoginRequest(BaseModel):
    identifier: StrictStr = Field(min_length=1, max_length=254)
    password: StrictStr = Field(min_length=1, max_length=128)
    remember: bool = True


class AuthVerifyEmailRequest(BaseModel):
    email: StrictStr = Field(min_length=5, max_length=254)
    code: StrictStr = Field(min_length=4, max_length=12)


class AuthResendVerificationRequest(BaseModel):
    email: StrictStr = Field(min_length=5, max_length=254)


class AuthForgotPasswordRequest(BaseModel):
    identifier: StrictStr = Field(min_length=1, max_length=254)


class AuthResetPasswordRequest(BaseModel):
    new_password: StrictStr = Field(min_length=1, max_length=128)
    token: StrictStr = Field(default="", max_length=256)
    email: StrictStr = Field(default="", max_length=254)
    code: StrictStr = Field(default="", max_length=12)


class _ThinkingCollector:
    """Tổng hợp snapshot quá trình Thinking từ các sự kiện stream để lưu bền vững vào SQLite."""

    _TITLES: ClassVar[dict[str, tuple[str, str]]] = {
        "RETRIEVAL": ("Tra cứu", "search"),
        "CONTEXT": ("Chuẩn bị căn cứ", "book"),
        "GENERATION": ("Soạn trả lời", "pen"),
        "VERIFICATION": ("Đối chiếu", "shield"),
    }

    def __init__(self) -> None:
        self._started = time.monotonic()
        self._steps: dict[str, dict[str, Any]] = {}
        self._docs: list[str] = []
        self._narrations: dict[str, str] = {}
        self._narrations_by_phase: dict[str, str] = {}
        self._init_think_steps: list[str] = []
        self._tool_steps: list[str] = []
        self._deep_think_steps: list[str] = []
        self._selecting_substep_idx: int | None = None
        self._selecting_deep_idx: int | None = None
        self._thoughts_by_phase: dict[str, str] = {}

    def observe(self, event: dict[str, Any]) -> None:
        stage = event.get("stage")
        substage = event.get("substage")
        detail = event.get("detail")
        clean_detail = detail.strip() if isinstance(detail, str) and detail.strip() else ""
        if isinstance(stage, str) and stage in {
            "RETRIEVAL",
            "CONTEXT",
            "GENERATION",
            "REPAIR",
            "VERIFICATION",
        }:
            key = "GENERATION" if stage == "REPAIR" else stage
            title, icon = self._TITLES[key]
            entry = self._steps.setdefault(
                key,
                {
                    "stageKey": key,
                    "title": title,
                    "icon": icon,
                    "duration": "",
                    "sub": "",
                    "substeps": [],
                },
            )
            if clean_detail:
                entry["sub"] = clean_detail
                if substage == "SELECTING_SEGMENTS":
                    # Cập nhật tại chỗ số đoạn đang chọn thay vì spam 12–22 dòng giống nhau.
                    if self._selecting_substep_idx is None:
                        self._selecting_substep_idx = len(entry["substeps"])
                        entry["substeps"].append(clean_detail)
                    else:
                        entry["substeps"][self._selecting_substep_idx] = clean_detail
                elif clean_detail not in entry["substeps"]:
                    entry["substeps"].append(clean_detail)
            # Phân loại chi tiết vào đúng pha IRRRS: Phân tích / Tra cứu / Tổng hợp & đối chiếu
            if stage == "RETRIEVAL" and substage in {
                "QUERY_ANALYSIS",
                "QUERY_PLAN",
                "QUERY_PLAN_READY",
                "SCOPE_SPLIT",
            }:
                step_txt = clean_detail or "Phân tích yêu cầu và mốc thời gian"
                if step_txt not in self._init_think_steps:
                    self._init_think_steps.append(step_txt)
            elif stage == "RETRIEVAL" or substage in {
                "TEMPORAL_FILTER",
                "SEARCH",
                "MULTI_CHANNEL_SEARCH",
                "GRAPH_EXPANSION",
                "RERANKING",
                "EVIDENCE_SELECTED",
                "CACHE_HIT",
            }:
                if clean_detail and clean_detail not in self._tool_steps:
                    self._tool_steps.append(clean_detail)
            elif stage in {"CONTEXT", "GENERATION", "REPAIR", "VERIFICATION"}:
                if clean_detail:
                    if substage == "SELECTING_SEGMENTS":
                        if self._selecting_deep_idx is None:
                            self._selecting_deep_idx = len(self._deep_think_steps)
                            self._deep_think_steps.append(clean_detail)
                        else:
                            self._deep_think_steps[self._selecting_deep_idx] = clean_detail
                    elif clean_detail not in self._deep_think_steps:
                        self._deep_think_steps.append(clean_detail)
        thinking = event.get("thinking")
        if isinstance(thinking, dict):
            t_phase = str(thinking.get("phase") or "GENERATION").strip().upper()
            t_text = str(thinking.get("text") or "").strip()
            if t_text:
                self._thoughts_by_phase[t_phase] = t_text[:1800]
        meta = event.get("meta")
        if isinstance(meta, dict) and isinstance(meta.get("documents"), list):
            cleaned = [
                str(item).strip()
                for item in meta["documents"]
                if isinstance(item, str) and item.strip()
            ]
            if cleaned:
                self._docs = cleaned[:4]
        narration = event.get("narration")
        if isinstance(narration, dict):
            n_key = str(narration.get("id") or narration.get("phase") or "")
            n_phase = str(
                narration.get("phase") or ("INTRO" if n_key == "n1" else "POST_RETRIEVAL")
            )
            n_txt = narration.get("text")
            n_delta = narration.get("delta")
            if n_key:
                if isinstance(n_txt, str) and n_txt.strip():
                    self._narrations[n_key] = n_txt.strip()
                    self._narrations_by_phase[n_phase] = n_txt.strip()
                elif isinstance(n_delta, str) and n_delta:
                    merged = (self._narrations.get(n_key, "") + n_delta).strip()
                    self._narrations[n_key] = merged
                    self._narrations_by_phase[n_phase] = merged

    def snapshot(self, response: dict[str, Any]) -> dict[str, Any]:
        total_sec = max(1, round(time.monotonic() - self._started))
        is_cached = response.get("cached") is True
        if is_cached:
            summary = (
                f"Đã tra cứu {len(self._docs)} văn bản và đối chiếu căn cứ"
                if self._docs
                else "Đã tra cứu và đối chiếu căn cứ pháp lý"
            )
        elif self._docs:
            summary = f"Đã tra cứu {len(self._docs)} văn bản trong {total_sec} giây"
        else:
            summary = f"Đã xử lý trong {total_sec} giây"
        irrrs: list[dict[str, Any]] = []
        plan_thought = self._thoughts_by_phase.get("PLAN", "").strip()
        if self._init_think_steps or plan_thought:
            irrrs.append(
                {
                    "type": "think",
                    "phase": "initial",
                    "title": "Phân tích câu hỏi",
                    "steps": self._init_think_steps[:6],
                    **({"thought": plan_thought} if plan_thought else {}),
                }
            )
        intro_txt = self._narrations_by_phase.get("INTRO", "").strip()
        if intro_txt:
            irrrs.append({"type": "narration", "phase": "INTRO", "text": intro_txt})
        if self._tool_steps or self._docs or is_cached:
            tool_title = (
                f"Tra cứu {len(self._docs)} văn bản liên quan"
                if self._docs
                else "Tra cứu văn bản pháp luật"
            )
            irrrs.append(
                {
                    "type": "tool",
                    "phase": "retrieval",
                    "title": tool_title,
                    "steps": self._tool_steps[:8],
                    "docs": self._docs[:4],
                }
            )
        post_txt = self._narrations_by_phase.get("POST_RETRIEVAL", "").strip()
        if post_txt:
            irrrs.append({"type": "narration", "phase": "POST_RETRIEVAL", "text": post_txt})
        deep_thought = (
            self._thoughts_by_phase.get("REPAIR") or self._thoughts_by_phase.get("GENERATION") or ""
        ).strip()
        if self._deep_think_steps or deep_thought:
            irrrs.append(
                {
                    "type": "think",
                    "phase": "continue",
                    "title": "Tổng hợp & đối chiếu nguồn",
                    "steps": self._deep_think_steps[:8],
                    **({"thought": deep_thought} if deep_thought else {}),
                }
            )
        repair_txt = self._narrations_by_phase.get("REPAIR", "").strip()
        if repair_txt:
            irrrs.append({"type": "narration", "phase": "REPAIR", "text": repair_txt})
        return {
            "summary": summary,
            "docs": self._docs[:4],
            "narrations": list(self._narrations.values())[:4],
            "steps": list(self._steps.values()),
            "irrrs": irrrs,
        }


class _ClientRateLimiter:
    """Giới hạn tần suất theo IP (sliding window) và phạt cooldown khi lặp lại Prompt Injection."""

    def __init__(
        self,
        *,
        max_requests_per_minute: int = 60,
        max_unsafe_strikes: int = 5,
        strike_window_seconds: float = 300.0,
        ban_seconds: float = 60.0,
    ) -> None:
        self._max_rpm = max(1, int(max_requests_per_minute))
        self._max_strikes = max(1, int(max_unsafe_strikes))
        self._strike_window = float(strike_window_seconds)
        self._ban_seconds = float(ban_seconds)
        self._lock = threading.Lock()
        self._requests: dict[str, deque[float]] = {}
        self._strikes: dict[str, deque[float]] = {}
        self._banned_until: dict[str, float] = {}

    def check(self, client_key: str) -> int | None:
        """Kiểm tra IP có vượt ngưỡng không; trả về số giây cần chờ nếu bị chặn."""
        now = time.monotonic()
        with self._lock:
            ban_until = self._banned_until.get(client_key, 0.0)
            if ban_until > now:
                return max(1, int(ban_until - now))
            if client_key in self._banned_until:
                self._banned_until.pop(client_key, None)

            bucket = self._requests.setdefault(client_key, deque())
            cutoff = now - 60.0
            while bucket and bucket[0] <= cutoff:
                bucket.popleft()
            if len(bucket) >= self._max_rpm:
                retry_after = max(1, int(60.0 - (now - bucket[0])))
                return retry_after
            bucket.append(now)
        return None

    def record_unsafe(self, client_key: str) -> None:
        """Ghi nhận một lần vi phạm BLOCKED_UNSAFE; khóa tạm nếu spam tấn công liên tiếp."""
        now = time.monotonic()
        with self._lock:
            strikes = self._strikes.setdefault(client_key, deque())
            cutoff = now - self._strike_window
            while strikes and strikes[0] <= cutoff:
                strikes.popleft()
            strikes.append(now)
            if len(strikes) >= self._max_strikes:
                self._banned_until[client_key] = now + self._ban_seconds
                strikes.clear()


def create_app(
    service: Any,
    frontend_dir: str | Path,
    *,
    catalog: Any = None,
    db: Any = None,
    worker_token: str | None = None,
    title_generator: Callable[[str], str] | None = None,
    rate_limit_per_minute: int | None = None,
    auth_config: AuthConfig | None = None,
    oauth_exchange: Callable[..., dict[str, Any]] | None = None,
    email_sender: Callable[[str, dict[str, Any], str], dict[str, Any]] | None = None,
) -> FastAPI:
    frontend_dir = Path(frontend_dir)
    app = FastAPI()
    app.add_middleware(_SecurityHeadersMiddleware)
    app.add_middleware(_RequestBodyLimit, max_bytes=MAX_REQUEST_BYTES)
    # Cho phép tối đa 8 lượt hỏi đồng thời (đoạn GPU tự tuần tự hóa ngắn ~2s qua _gpu_lock).
    max_concurrent_asks = max(1, int(os.environ.get("LEXI_MAX_CONCURRENT_ASKS", "8") or 8))
    ask_lock = threading.Semaphore(max_concurrent_asks)
    resolved_rpm = (
        rate_limit_per_minute
        if rate_limit_per_minute is not None
        else int(os.environ.get("LEXI_RATE_LIMIT_PER_MIN", "60") or 60)
    )
    rate_limiter = _ClientRateLimiter(max_requests_per_minute=resolved_rpm)
    # Trên Web Gateway (RemoteGPUService) biến môi trường GPU_WORKER_TOKEN dùng làm mã gọi ra GPU worker,
    # KHÔNG dùng để bắt trình duyệt người dùng gửi X-Worker-Token vào POST /api/ask.
    is_remote_gateway = bool(
        getattr(service, "gpu_url", None) or type(service).__name__ == "RemoteGPUService"
    )
    if worker_token is not None:
        expected_worker_token = worker_token.strip() or None
    elif is_remote_gateway:
        expected_worker_token = None
    else:
        expected_worker_token = (os.environ.get("GPU_WORKER_TOKEN") or "").strip() or None
    auth_cfg = auth_config or AuthConfig.from_env()
    exchange_fn = oauth_exchange or exchange_google_code
    email_auth = EmailPasswordAuthService(auth_cfg, email_sender=email_sender)

    def require_worker_token(provided: str | None) -> None:
        if expected_worker_token and not hmac.compare_digest(provided or "", expected_worker_token):
            raise HTTPException(status_code=401, detail="Thiếu hoặc sai mã xác thực GPU worker.")

    def require_db() -> Any:
        if db is None:
            raise HTTPException(
                status_code=503, detail="Cơ sở dữ liệu lịch sử chưa được kích hoạt."
            )
        return db

    def _session_from_request(http_request: Request) -> dict[str, Any] | None:
        if db is None:
            return None
        cookies = parse_cookies(http_request.headers.get("cookie"))
        signed = cookies.get(SESSION_COOKIE_NAME)
        session_id = verify_signed_token(signed, auth_cfg.effective_secret)
        if not session_id:
            return None
        return db.get_session(session_id, admin_emails=auth_cfg.admin_emails)

    def _require_user_access(
        http_request: Request,
        *,
        x_worker_token: str | None = None,
        require_csrf: bool = False,
    ) -> dict[str, Any] | None:
        if (
            expected_worker_token
            and x_worker_token
            and hmac.compare_digest(x_worker_token, expected_worker_token)
        ):
            return None
        session = _session_from_request(http_request)
        if auth_cfg.auth_required and session is None:
            raise HTTPException(
                status_code=401,
                detail="Vui lòng đăng nhập bằng Google để sử dụng tính năng này.",
            )
        if require_csrf and session is not None:
            ok = check_csrf_and_origin(
                http_request.headers,
                expected_csrf_token=session.get("csrf_token"),
                scheme=http_request.url.scheme,
                config=auth_cfg,
            )
            if not ok:
                raise HTTPException(status_code=403, detail="Xác thực CSRF không hợp lệ.")
        return session

    @app.get("/api/health")
    def health() -> Any:
        try:
            payload = _public_health(service.health())
            if isinstance(payload, dict) and isinstance(payload.get("model_profiles"), list):
                sanitized, safe_default = _sanitize_model_profiles_for_client(
                    payload["model_profiles"], payload.get("default_model_profile")
                )
                payload["model_profiles"] = sanitized
                if safe_default is not None:
                    payload["default_model_profile"] = safe_default
            return jsonable_encoder(payload)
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
        status: str = Query(default="", max_length=32),
        major: str = Query(default="", max_length=200),
        field: str = Query(default="", max_length=200),
        as_of: str = Query(default="", pattern=r"^(?:\d{4}-\d{2}-\d{2})?$"),
        page: int = Query(default=1, ge=1),
        page_size: int = Query(default=20, ge=1, le=100),
    ) -> Any:
        return read_catalog(
            "catalog",
            q=q,
            kind=kind,
            issuer=issuer,
            year=year,
            status=status,
            major=major,
            field=field,
            as_of=as_of,
            page=page,
            page_size=page_size,
        )

    @app.get("/api/provisions/search")
    def search_provisions_list(
        q: str = Query(default="", max_length=500),
        kind: str = Query(default="", max_length=200),
        issuer: str = Query(default="", max_length=200),
        year: str = Query(default="", pattern=r"^(?:\d{4})?$"),
        status: str = Query(default="", max_length=32),
        major: str = Query(default="", max_length=200),
        field: str = Query(default="", max_length=200),
        as_of: str = Query(default="", pattern=r"^(?:\d{4}-\d{2}-\d{2})?$"),
        dedup: bool = Query(default=True),
        page: int = Query(default=1, ge=1),
        page_size: int = Query(default=20, ge=1, le=100),
    ) -> Any:
        return read_catalog(
            "search_provisions_catalog",
            q=q,
            kind=kind,
            issuer=issuer,
            year=year,
            status=status,
            major=major,
            field=field,
            as_of=as_of,
            dedup=dedup,
            page=page,
            page_size=page_size,
        )

    @app.get("/api/documents/describe")
    def describe_documents_list(
        q: str = Query(default="", max_length=1000),
        kind: str = Query(default="", max_length=200),
        issuer: str = Query(default="", max_length=200),
        year: str = Query(default="", pattern=r"^(?:\d{4})?$"),
        status: str = Query(default="", max_length=32),
        major: str = Query(default="", max_length=200),
        field: str = Query(default="", max_length=200),
        as_of: str = Query(default="", pattern=r"^(?:\d{4}-\d{2}-\d{2})?$"),
        page: int = Query(default=1, ge=1),
        page_size: int = Query(default=20, ge=1, le=100),
    ) -> Any:
        return read_catalog(
            "describe_documents",
            q=q,
            kind=kind,
            issuer=issuer,
            year=year,
            status=status,
            major=major,
            field=field,
            as_of=as_of,
            page=page,
            page_size=page_size,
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
        profiles = getattr(service, "model_profiles", None)
        sanitized_profiles, safe_default = _sanitize_model_profiles_for_client(
            profiles if isinstance(profiles, list) else None,
            getattr(service, "default_model_profile", None),
        )
        extra = (
            {
                "model_profiles": sanitized_profiles,
                "default_model_profile": safe_default,
            }
            if sanitized_profiles
            else {}
        )
        auto_query_planner = False
        health_fn = getattr(service, "health", None)
        if callable(health_fn):
            try:
                health_data = health_fn()
                if isinstance(health_data, dict):
                    c1_ret = (
                        (health_data.get("models") or {}).get("c1_retrieval")
                        if isinstance(health_data.get("models"), dict)
                        else None
                    )
                    auto_query_planner = bool(
                        health_data.get("auto_query_planner")
                        or (isinstance(c1_ret, dict) and c1_ret.get("query_planner") == "luna")
                    )
            except (OSError, RuntimeError, TypeError, ValueError):
                auto_query_planner = False
        return {
            **result,
            "qa_available": callable(getattr(service, "ask", None)),
            "auto_query_planner": auto_query_planner,
            "db_enabled": db is not None,
            "auth_enabled": auth_cfg.google_enabled,
            "auth_required": auth_cfg.auth_required,
            "google_enabled": auth_cfg.google_enabled,
            **extra,
        }

    @app.get("/api/auth/me")
    def auth_me(http_request: Request) -> JSONResponse:
        session = _session_from_request(http_request)
        payload = {
            "auth_enabled": auth_cfg.google_enabled or auth_cfg.resend_enabled or True,
            "google_enabled": auth_cfg.google_enabled,
            "password_auth_enabled": True,
            "resend_enabled": auth_cfg.resend_enabled,
            "email_verification_required": auth_cfg.email_verification_required
            or auth_cfg.resend_enabled,
            "auth_required": auth_cfg.auth_required,
            "authenticated": session is not None,
            "user": session["user"] if session is not None else None,
            "csrf_token": session["csrf_token"] if session is not None else None,
        }
        return JSONResponse(payload, headers={"Cache-Control": "no-store"})

    def _attach_session_cookie(
        resp: JSONResponse | RedirectResponse,
        http_request: Request,
        session: dict[str, Any],
        *,
        ttl_seconds: int | None = None,
    ) -> None:
        secure_cookie = is_https_request(http_request.headers, scheme=http_request.url.scheme)
        resp.headers.append(
            "Set-Cookie",
            build_cookie_header(
                SESSION_COOKIE_NAME,
                sign_token(session["session_id"], auth_cfg.effective_secret),
                max_age=ttl_seconds if ttl_seconds is not None else auth_cfg.session_ttl_seconds,
                secure=secure_cookie,
            ),
        )

    @app.post("/api/auth/register")
    def auth_register(http_request: Request, body: AuthRegisterRequest) -> JSONResponse:
        store = require_db()
        base_url = resolve_base_url(
            http_request.headers, scheme=http_request.url.scheme, config=auth_cfg
        )
        try:
            payload, session = email_auth.register(
                store,
                username=body.username,
                email=body.email,
                password=body.password,
                name=body.name or "",
                base_url=base_url,
                user_agent=http_request.headers.get("user-agent", ""),
                ip_address=_client_ip(http_request),
            )
        except AuthFlowError as err:
            return JSONResponse(
                err.to_payload(), status_code=err.status_code, headers={"Cache-Control": "no-store"}
            )
        resp = JSONResponse(payload, headers={"Cache-Control": "no-store"})
        if session is not None:
            _attach_session_cookie(resp, http_request, session)
        return resp

    @app.post("/api/auth/login")
    def auth_login(http_request: Request, body: AuthLoginRequest) -> JSONResponse:
        store = require_db()
        try:
            payload, session, ttl = email_auth.login(
                store,
                identifier=body.identifier,
                password=body.password,
                remember=body.remember,
                user_agent=http_request.headers.get("user-agent", ""),
                ip_address=_client_ip(http_request),
            )
        except AuthFlowError as err:
            return JSONResponse(
                err.to_payload(), status_code=err.status_code, headers={"Cache-Control": "no-store"}
            )
        resp = JSONResponse(payload, headers={"Cache-Control": "no-store"})
        _attach_session_cookie(resp, http_request, session, ttl_seconds=ttl)
        return resp

    @app.get("/api/auth/verify-email", include_in_schema=False)
    def auth_verify_email_link(
        http_request: Request,
        token: str = Query(default="", max_length=256),
    ) -> RedirectResponse:
        store = require_db()
        try:
            _payload, session = email_auth.verify_email_by_token(
                store,
                token=token,
                user_agent=http_request.headers.get("user-agent", ""),
                ip_address=_client_ip(http_request),
            )
        except AuthFlowError:
            return RedirectResponse(url="/login?auth_error=verify_invalid", status_code=302)
        resp = RedirectResponse(url="/#chat", status_code=302)
        _attach_session_cookie(resp, http_request, session)
        resp.headers["Cache-Control"] = "no-store"
        return resp

    @app.post("/api/auth/verify-email")
    def auth_verify_email_code(http_request: Request, body: AuthVerifyEmailRequest) -> JSONResponse:
        store = require_db()
        try:
            payload, session = email_auth.verify_email_by_code(
                store,
                email=body.email,
                code=body.code,
                user_agent=http_request.headers.get("user-agent", ""),
                ip_address=_client_ip(http_request),
            )
        except AuthFlowError as err:
            return JSONResponse(
                err.to_payload(), status_code=err.status_code, headers={"Cache-Control": "no-store"}
            )
        resp = JSONResponse(payload, headers={"Cache-Control": "no-store"})
        _attach_session_cookie(resp, http_request, session)
        return resp

    @app.post("/api/auth/resend-verification")
    def auth_resend_verification(
        http_request: Request, body: AuthResendVerificationRequest
    ) -> JSONResponse:
        store = require_db()
        base_url = resolve_base_url(
            http_request.headers, scheme=http_request.url.scheme, config=auth_cfg
        )
        try:
            payload = email_auth.resend_verification(
                store,
                email=body.email,
                base_url=base_url,
                ip_address=_client_ip(http_request),
            )
        except AuthFlowError as err:
            return JSONResponse(
                err.to_payload(), status_code=err.status_code, headers={"Cache-Control": "no-store"}
            )
        return JSONResponse(payload, headers={"Cache-Control": "no-store"})

    @app.post("/api/auth/forgot-password")
    def auth_forgot_password(
        http_request: Request, body: AuthForgotPasswordRequest
    ) -> JSONResponse:
        store = require_db()
        base_url = resolve_base_url(
            http_request.headers, scheme=http_request.url.scheme, config=auth_cfg
        )
        try:
            payload = email_auth.forgot_password(
                store,
                identifier=body.identifier,
                base_url=base_url,
                ip_address=_client_ip(http_request),
            )
        except AuthFlowError as err:
            return JSONResponse(
                err.to_payload(), status_code=err.status_code, headers={"Cache-Control": "no-store"}
            )
        return JSONResponse(payload, headers={"Cache-Control": "no-store"})

    @app.post("/api/auth/reset-password")
    def auth_reset_password(body: AuthResetPasswordRequest) -> JSONResponse:
        store = require_db()
        try:
            payload = email_auth.reset_password(
                store,
                new_password=body.new_password,
                token=body.token,
                email=body.email,
                code=body.code,
            )
        except AuthFlowError as err:
            return JSONResponse(
                err.to_payload(), status_code=err.status_code, headers={"Cache-Control": "no-store"}
            )
        return JSONResponse(payload, headers={"Cache-Control": "no-store"})

    @app.get("/api/auth/google/login", include_in_schema=False)
    def google_login(
        http_request: Request,
        next: str = Query(default="/#chat", max_length=300),
    ) -> RedirectResponse:
        if not auth_cfg.google_enabled:
            raise HTTPException(status_code=503, detail="Đăng nhập Google chưa được cấu hình.")
        store = require_db()
        import secrets as _secrets

        state = _secrets.token_urlsafe(32)
        nonce = _secrets.token_urlsafe(24)
        code_verifier, code_challenge = generate_pkce_pair()
        safe_next = sanitize_next_path(next)
        store.create_oauth_state(
            state=state,
            code_verifier=code_verifier,
            nonce=nonce,
            next_path=safe_next,
            ttl_seconds=DEFAULT_OAUTH_STATE_TTL_SECONDS,
        )
        redirect_uri = resolve_google_redirect_uri(
            http_request.headers, scheme=http_request.url.scheme, config=auth_cfg
        )
        authorize_url = build_google_authorize_url(
            client_id=auth_cfg.google_client_id,
            redirect_uri=redirect_uri,
            state=state,
            nonce=nonce,
            code_challenge=code_challenge,
        )
        resp = RedirectResponse(url=authorize_url, status_code=302)
        resp.headers.append(
            "Set-Cookie",
            build_cookie_header(
                OAUTH_STATE_COOKIE_NAME,
                sign_token(state, auth_cfg.effective_secret),
                max_age=DEFAULT_OAUTH_STATE_TTL_SECONDS,
                secure=is_https_request(http_request.headers, scheme=http_request.url.scheme),
            ),
        )
        resp.headers["Cache-Control"] = "no-store"
        return resp

    @app.get("/api/auth/google/callback", include_in_schema=False)
    def google_callback(
        http_request: Request,
        code: str = Query(default=""),
        state: str = Query(default=""),
        error: str = Query(default=""),
    ) -> RedirectResponse:
        if not auth_cfg.google_enabled:
            raise HTTPException(status_code=503, detail="Đăng nhập Google chưa được cấu hình.")
        store = require_db()
        secure_cookie = is_https_request(http_request.headers, scheme=http_request.url.scheme)
        clear_state_cookie = build_cookie_header(
            OAUTH_STATE_COOKIE_NAME, "", max_age=0, secure=secure_cookie
        )
        if error:
            resp = RedirectResponse(url="/?auth_error=access_denied#chat", status_code=302)
            resp.headers.append("Set-Cookie", clear_state_cookie)
            return resp

        cookies = parse_cookies(http_request.headers.get("cookie"))
        cookie_state = verify_signed_token(
            cookies.get(OAUTH_STATE_COOKIE_NAME), auth_cfg.effective_secret
        )
        if (
            not code
            or not state
            or not cookie_state
            or not hmac.compare_digest(state, cookie_state)
        ):
            raise HTTPException(status_code=400, detail="Trạng thái xác thực Google không hợp lệ.")
        oauth_row = store.consume_oauth_state(state)
        if oauth_row is None:
            raise HTTPException(status_code=400, detail="Phiên đăng nhập Google đã hết hạn.")

        redirect_uri = resolve_google_redirect_uri(
            http_request.headers, scheme=http_request.url.scheme, config=auth_cfg
        )
        try:
            raw_profile = exchange_fn(
                code=code,
                client_id=auth_cfg.google_client_id,
                client_secret=auth_cfg.google_client_secret,
                redirect_uri=redirect_uri,
                code_verifier=oauth_row["code_verifier"],
            )
            profile = validate_google_profile(raw_profile, config=auth_cfg)
        except PermissionError as err:
            resp = RedirectResponse(
                url="/?auth_error=forbidden#chat",
                status_code=302,
            )
            resp.headers.append("Set-Cookie", clear_state_cookie)
            logger.warning("Google login rejected: %s", err)
            return resp
        except Exception:
            logger.exception("Google OAuth callback failed")
            raise HTTPException(
                status_code=401, detail="Không thể xác thực tài khoản Google."
            ) from None

        user = store.upsert_google_user(
            google_sub=profile["google_sub"],
            email=profile["email"],
            email_verified=profile["email_verified"],
            name=profile["name"],
            avatar_url=profile["avatar_url"],
            admin_emails=auth_cfg.admin_emails,
        )
        session = store.create_session(
            user["id"],
            ttl_seconds=auth_cfg.session_ttl_seconds,
            user_agent=http_request.headers.get("user-agent", ""),
            ip_address=_client_ip(http_request),
        )
        target_url = sanitize_next_path(oauth_row.get("next_path"))
        resp = RedirectResponse(url=target_url, status_code=302)
        resp.headers.append("Set-Cookie", clear_state_cookie)
        resp.headers.append(
            "Set-Cookie",
            build_cookie_header(
                SESSION_COOKIE_NAME,
                sign_token(session["session_id"], auth_cfg.effective_secret),
                max_age=auth_cfg.session_ttl_seconds,
                secure=secure_cookie,
            ),
        )
        resp.headers["Cache-Control"] = "no-store"
        return resp

    @app.post("/api/auth/logout")
    def auth_logout(http_request: Request) -> JSONResponse:
        session = _session_from_request(http_request)
        if session is not None:
            ok = check_csrf_and_origin(
                http_request.headers,
                expected_csrf_token=session.get("csrf_token"),
                scheme=http_request.url.scheme,
                config=auth_cfg,
            )
            if not ok:
                raise HTTPException(status_code=403, detail="Xác thực CSRF không hợp lệ.")
            if db is not None:
                db.revoke_session(session["session_id"])
        secure_cookie = is_https_request(http_request.headers, scheme=http_request.url.scheme)
        resp = JSONResponse({"logged_out": True}, headers={"Cache-Control": "no-store"})
        resp.headers.append(
            "Set-Cookie",
            build_cookie_header(SESSION_COOKIE_NAME, "", max_age=0, secure=secure_cookie),
        )
        return resp

    @app.get("/api/auth/sessions")
    def auth_sessions(http_request: Request) -> JSONResponse:
        store = require_db()
        session = _session_from_request(http_request)
        if session is None:
            raise HTTPException(status_code=401, detail="Chưa đăng nhập.")
        uid = session["user_id"]
        return JSONResponse(
            {
                "user": session["user"],
                "stats": store.get_user_stats(uid),
                "sessions": store.list_user_sessions(uid, current_session_id=session["session_id"]),
            },
            headers={"Cache-Control": "no-store"},
        )

    @app.post("/api/auth/sessions/revoke-others")
    def auth_revoke_other_sessions(http_request: Request) -> JSONResponse:
        store = require_db()
        session = _require_user_access(http_request, require_csrf=True)
        if session is None:
            raise HTTPException(status_code=401, detail="Chưa đăng nhập.")
        revoked = store.revoke_other_sessions(session["user_id"], session["session_id"])
        return JSONResponse({"revoked": revoked}, headers={"Cache-Control": "no-store"})

    @app.delete("/api/auth/sessions/{session_id}")
    def auth_revoke_single_session(http_request: Request, session_id: str) -> JSONResponse:
        store = require_db()
        session = _require_user_access(http_request, require_csrf=True)
        if session is None:
            raise HTTPException(status_code=401, detail="Chưa đăng nhập.")
        ok = store.revoke_user_session(session["user_id"], session_id)
        if not ok:
            raise HTTPException(status_code=404, detail="Không tìm thấy phiên đăng nhập.")
        return JSONResponse(
            {
                "revoked": True,
                "id": session_id,
                "revoked_current": session_id == session["session_id"],
            },
            headers={"Cache-Control": "no-store"},
        )

    @app.get("/api/conversations")
    def list_conversations(
        http_request: Request,
        q: str = Query(default="", max_length=200),
        limit: int = Query(default=100, ge=1, le=500),
    ) -> Any:
        store = require_db()
        session = _require_user_access(http_request)
        uid = session["user_id"] if session is not None else None
        return {"conversations": store.list_conversations(q=q, limit=limit, user_id=uid)}

    @app.get("/api/conversations/export")
    def export_conversations(http_request: Request) -> JSONResponse:
        store = require_db()
        session = _require_user_access(http_request)
        uid = session["user_id"] if session is not None else None
        items = store.export_conversations(user_id=uid)
        return JSONResponse(
            {
                "exported_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                "user": session["user"] if session is not None else None,
                "conversations": items,
            },
            headers={"Cache-Control": "no-store"},
        )

    @app.delete("/api/conversations")
    def delete_all_conversations(http_request: Request) -> Any:
        store = require_db()
        session = _require_user_access(http_request, require_csrf=True)
        uid = session["user_id"] if session is not None else None
        deleted = store.delete_all_conversations(user_id=uid)
        return {"deleted": deleted}

    @app.post("/api/conversations")
    def create_conversation(http_request: Request, body: ConversationCreateRequest) -> Any:
        store = require_db()
        session = _require_user_access(http_request, require_csrf=True)
        uid = session["user_id"] if session is not None else None
        conv = store.create_conversation(
            conversation_id=body.id,
            title=body.title or "Trò chuyện mới",
            draft=body.draft or "",
            user_id=uid,
        )
        return {"conversation": conv}

    @app.post("/api/conversations/import")
    def import_conversations(http_request: Request, body: ConversationImportRequest) -> Any:
        store = require_db()
        session = _require_user_access(http_request, require_csrf=True)
        uid = session["user_id"] if session is not None else None
        imported = store.import_conversations(body.conversations, user_id=uid)
        return {"imported": imported, "conversations": store.list_conversations(user_id=uid)}

    @app.get("/api/conversations/{conversation_id}")
    def get_conversation(http_request: Request, conversation_id: str) -> Any:
        store = require_db()
        session = _require_user_access(http_request)
        uid = session["user_id"] if session is not None else None
        conv = store.get_conversation(conversation_id, user_id=uid)
        if conv is None:
            raise HTTPException(status_code=404, detail="Không tìm thấy cuộc trò chuyện.")
        return {"conversation": conv}

    @app.patch("/api/conversations/{conversation_id}")
    def update_conversation(
        http_request: Request, conversation_id: str, body: ConversationUpdateRequest
    ) -> Any:
        store = require_db()
        session = _require_user_access(http_request, require_csrf=True)
        uid = session["user_id"] if session is not None else None
        conv = store.update_conversation(
            conversation_id,
            title=body.title,
            title_source="user" if body.title is not None else None,
            draft=body.draft,
            pinned=body.pinned,
            touch_updated_at=body.title is not None or body.pinned is not None,
            user_id=uid,
        )
        if conv is None:
            raise HTTPException(status_code=404, detail="Không tìm thấy cuộc trò chuyện.")
        return {"conversation": conv}

    @app.delete("/api/conversations/{conversation_id}")
    def delete_conversation(http_request: Request, conversation_id: str) -> Any:
        store = require_db()
        session = _require_user_access(http_request, require_csrf=True)
        uid = session["user_id"] if session is not None else None
        deleted = store.delete_conversation(conversation_id, user_id=uid)
        if not deleted:
            raise HTTPException(status_code=404, detail="Không tìm thấy cuộc trò chuyện.")
        return {"deleted": True, "id": conversation_id}

    def execute(
        request: AskRequest, on_event=None, *, effective_question: str | None = None
    ) -> Any:
        from labor_law_rag.retrieval.query_compiler import QueryCompilationError

        if not callable(getattr(service, "ask", None)):
            raise HTTPException(status_code=503, detail="Lexi chưa kết nối runtime hỏi đáp GPU.")
        query_to_run = effective_question or request.question
        try:
            res = service.ask(
                query_to_run,
                system=request.system,
                legal_as_of=request.legal_as_of,
                legal_interval=request.legal_interval,
                case_facts=request.case_facts,
                **(
                    {"model_profile": request.model_profile}
                    if request.model_profile is not None
                    else {}
                ),
                **({"on_event": on_event} if on_event is not None else {}),
            )
            if (
                isinstance(res, dict)
                and effective_question
                and effective_question != request.question
            ):
                res["question"] = request.question
                res["resolved_question"] = effective_question
            return res
        except (QueryCompilationError, ValueError):
            raise HTTPException(status_code=422, detail="Dữ liệu yêu cầu không hợp lệ.") from None
        except Exception as exc:
            from labor_law_rag.api.remote_gpu import GPUWorkerUnavailableError

            if isinstance(exc, GPUWorkerUnavailableError):
                logger.warning("GPU worker unavailable: %s", exc)
                raise HTTPException(status_code=503, detail=str(exc)) from None
            logger.exception("QA execution failed")
            raise HTTPException(status_code=500, detail="Không thể xử lý yêu cầu.") from None

    def _resolve_title_generator() -> Callable[[str], str] | None:
        if title_generator is not None:
            return title_generator
        if db is None:
            return None
        from labor_law_rag.api.remote_gpu import generate_conversation_title

        return generate_conversation_title

    def _run_with_persistence(
        request: AskRequest, on_event=None, *, user_id: str | None = None
    ) -> Any:
        from labor_law_rag.api.conversation_context import (
            DEFAULT_RECENT_WINDOW_TURNS,
            compact_conversation_turns,
            extract_clean_turns,
            extract_recent_user_inputs,
            resolve_contextual_question,
        )
        from labor_law_rag.api.guardrails import (
            build_guardrail_response,
            detect_prompt_injection,
            evaluate_input_guardrails,
        )

        conv_id = request.conversation_id
        should_autotitle = False
        effective_question = compose_question_with_attachments(
            request.question, request.context_attachments
        )
        conv_summary = ""
        compacted_seq = 0
        clean_turns = []
        crescendo_blocked: dict | None = None

        if db is not None and conv_id:
            try:
                conv = db.ensure_conversation(conv_id, title=request.question[:70], user_id=user_id)
            except PermissionError:
                raise HTTPException(
                    status_code=403, detail="Không có quyền truy cập cuộc trò chuyện này."
                ) from None
            existing_msgs = conv.get("messages") or []
            should_autotitle = conv.get("title_source") == "initial" and not existing_msgs
            conv_summary = str(conv.get("context_summary") or "")
            compacted_seq = int(conv.get("compacted_seq") or 0)
            recent_user_inputs = extract_recent_user_inputs(existing_msgs, limit=4)
            clean_turns = extract_clean_turns(existing_msgs)

            # Kiểm tra dẫn dắt nhiều lượt (Crescendo) trước khi mở rộng ngữ cảnh
            if recent_user_inputs and getattr(service, "enable_guardrails", False):
                crescendo_decision = evaluate_input_guardrails(
                    request.question,
                    llm_classifier=getattr(service, "_guardrail_llm_classifier", None),
                    case_facts=request.case_facts,
                    recent_questions=recent_user_inputs,
                )
                if not crescendo_decision.allowed:
                    crescendo_blocked = build_guardrail_response(
                        crescendo_decision,
                        question=request.question,
                        system=request.system,
                        legal_as_of=request.legal_as_of,
                        model_profile=request.model_profile,
                    )

            if (
                crescendo_blocked is None
                and detect_prompt_injection(request.question) is None
                and (conv_summary or clean_turns)
            ):
                active_recent = [t for t in clean_turns if t.seq > compacted_seq][
                    -DEFAULT_RECENT_WINDOW_TURNS:
                ]
                resolved_base = resolve_contextual_question(
                    request.question,
                    context_summary=conv_summary,
                    recent_turns=active_recent or clean_turns[-DEFAULT_RECENT_WINDOW_TURNS:],
                )
                effective_question = compose_question_with_attachments(
                    resolved_base, request.context_attachments
                )

            if not _is_duplicate_orphan_user(existing_msgs, request.question):
                db.append_message(
                    conv_id,
                    role="user",
                    text=request.question,
                    user_id=user_id,
                    payload={
                        "question": request.question,
                        "system": request.system,
                        "legal_as_of": request.legal_as_of,
                        "legal_interval": request.legal_interval,
                        "case_facts": request.case_facts,
                        **(
                            {"context_attachments": request.context_attachments}
                            if request.context_attachments
                            else {}
                        ),
                        **(
                            {"model_profile": request.model_profile}
                            if request.model_profile
                            else {}
                        ),
                    },
                )

        collector = _ThinkingCollector() if (db is not None and conv_id) else None
        emit_lock = threading.Lock()
        title_thread: threading.Thread | None = None
        title_gen = _resolve_title_generator() if should_autotitle else None

        def safe_emit(event: dict[str, Any]) -> None:
            if collector is not None:
                collector.observe(event)
            if on_event is not None:
                with emit_lock:
                    on_event(event)

        response = (
            crescendo_blocked
            if crescendo_blocked is not None
            else execute(
                request,
                safe_emit if (on_event is not None or collector is not None) else None,
                effective_question=effective_question,
            )
        )
        # Chỉ tự động đặt tên hội thoại khi yêu cầu không bị Guardrails chặn (tránh đốt quota LLM)
        is_blocked_or_guardrail = isinstance(response, dict) and (
            response.get("answer_kind") == "GUARDRAIL_REPLY"
            or response.get("status") in {"BLOCKED_UNSAFE", "RUN_FAILURE"}
        )
        if (
            should_autotitle
            and conv_id
            and title_gen is not None
            and db is not None
            and not is_blocked_or_guardrail
        ):

            def run_autotitle() -> None:
                try:
                    generated = title_gen(request.question)
                except Exception:  # noqa: BLE001
                    return
                if not isinstance(generated, str) or not generated.strip():
                    return
                updated = db.update_conversation(
                    conv_id,
                    title=generated.strip(),
                    title_source="llm",
                    only_if_initial_title=True,
                    touch_updated_at=False,
                    user_id=user_id,
                )
                if (
                    updated is not None
                    and updated.get("title_source") == "llm"
                    and on_event is not None
                ):
                    with emit_lock:
                        on_event(
                            {
                                "conversation_title": {
                                    "conversation_id": conv_id,
                                    "title": updated["title"],
                                }
                            }
                        )

            title_thread = threading.Thread(target=run_autotitle, daemon=True)
            title_thread.start()
        if title_thread is not None:
            title_thread.join(timeout=1.0)
        if db is not None and conv_id and _is_persistable_assistant_response(response):
            thinking_snap = (
                collector.snapshot(response)
                if collector is not None
                and response.get("status") != "RUN_FAILURE"
                and response.get("answer_kind") != "GUARDRAIL_REPLY"
                else None
            )
            db.append_message(
                conv_id,
                role="assistant",
                result=response,
                thinking=thinking_snap,
                user_id=user_id,
            )
            # Tự động nén ngữ cảnh cũ (Auto-Compact) khi cuộc trò chuyện dài lên
            if response.get("answer_kind") != "GUARDRAIL_REPLY" and response.get("status") in {
                "ANSWERED",
                "PARTIAL",
            }:
                updated_conv = db.get_conversation(conv_id, user_id=user_id)
                if updated_conv is not None:
                    all_clean = extract_clean_turns(updated_conv.get("messages") or [])
                    new_summary, new_seq, _ = compact_conversation_turns(
                        str(updated_conv.get("context_summary") or ""),
                        all_clean,
                        compacted_seq=int(updated_conv.get("compacted_seq") or 0),
                    )
                    if new_seq > int(updated_conv.get("compacted_seq") or 0):
                        db.update_conversation_context(
                            conv_id,
                            context_summary=new_summary,
                            compacted_seq=new_seq,
                            user_id=user_id,
                        )
        return response

    def _client_ip(http_request: Request) -> str:
        forwarded = (http_request.headers.get("x-forwarded-for") or "").split(",")[0].strip()
        if forwarded:
            return forwarded
        return (http_request.client.host if http_request.client else "") or "unknown"

    @app.post("/api/helper")
    def helper_complete(
        request: HelperRequest,
        x_worker_token: str | None = Header(default=None),
    ) -> dict[str, Any]:
        require_worker_token(x_worker_token)
        helper = getattr(service, "local_helper", None)
        if helper is None or not getattr(helper, "ready", False):
            raise HTTPException(
                status_code=503, detail="LocalHelperLLM chưa được kích hoạt trên GPU worker."
            )
        text = helper.complete(
            [
                {"role": "system", "content": request.system_prompt},
                {"role": "user", "content": request.user_content},
            ],
            max_tokens=request.max_tokens,
            temperature=request.temperature,
        )
        return {"task": request.task, "text": text, "model": helper.model_info.get("name")}

    @app.post("/api/ask")
    def ask(
        request: AskRequest,
        http_request: Request,
        accept: str | None = Header(default=None),
        x_worker_token: str | None = Header(default=None),
    ) -> Any:
        require_worker_token(x_worker_token)
        session = _require_user_access(
            http_request, x_worker_token=x_worker_token, require_csrf=True
        )
        if request.model_profile and request.model_profile.casefold() == "pro":
            raise HTTPException(
                status_code=403,
                detail="Chế độ Pro hiện đang tạm khóa, vui lòng chọn Balance hoặc Flash.",
            )
        if request.model_profile is None:
            raw_profiles = getattr(service, "model_profiles", None)
            _, safe_default = _sanitize_model_profiles_for_client(
                raw_profiles if isinstance(raw_profiles, list) else None,
                getattr(service, "default_model_profile", None),
            )
            if (
                safe_default is not None
                and (getattr(service, "default_model_profile", None) or "").casefold() == "pro"
            ):
                request = request.model_copy(update={"model_profile": safe_default})
        uid = session["user_id"] if session is not None else None
        client_key = f"user:{uid}" if uid else _client_ip(http_request)
        retry_after = rate_limiter.check(client_key)
        if retry_after is not None:
            raise HTTPException(
                status_code=429,
                detail="Bạn gửi quá nhiều yêu cầu. Vui lòng thử lại sau ít phút.",
                headers={"Retry-After": str(retry_after)},
            )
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
                    res = _run_with_persistence(request, emit, user_id=uid)
                    if isinstance(res, dict) and res.get("status") == "BLOCKED_UNSAFE":
                        rate_limiter.record_unsafe(client_key)
                    result = {"result": jsonable_encoder(res)}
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
                            event = events.get(timeout=5)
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
            res = _run_with_persistence(request, user_id=uid)
            if isinstance(res, dict) and res.get("status") == "BLOCKED_UNSAFE":
                rate_limiter.record_unsafe(client_key)
            return res
        finally:
            ask_lock.release()

    @app.get("/", include_in_schema=False)
    def home() -> FileResponse:
        return FileResponse(frontend_dir / "index.html")

    @app.get("/favicon.ico", include_in_schema=False)
    def favicon() -> FileResponse:
        return FileResponse(
            frontend_dir / "static" / "img" / "logo-without-text.svg",
            media_type="image/svg+xml",
        )

    @app.get("/login", include_in_schema=False)
    def login_page() -> FileResponse:
        login_file = frontend_dir / "login.html"
        return FileResponse(login_file if login_file.is_file() else frontend_dir / "index.html")

    @app.get("/documents/{document_id}/source", include_in_schema=False)
    def source_document(document_id: str, artifact: str = Query(default="", max_length=200)):
        if catalog is not None and callable(getattr(catalog, "source_html", None)):
            html_text = read_catalog("source_html", document_id, artifact)
            return HTMLResponse(
                html_text,
                headers={
                    "Content-Security-Policy": "default-src 'none'; style-src 'self'; font-src 'self'; base-uri 'none'; frame-ancestors 'none'; form-action 'none'",
                    "X-Content-Type-Options": "nosniff",
                },
            )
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
    db = None
    if isinstance(config, dict) and config.get("db_path"):
        from labor_law_rag.api.database import LexiDatabase

        db = LexiDatabase(config["db_path"])
    uvicorn.run(
        create_app(service, frontend_dir, catalog=catalog, db=db),
        host=args.host,
        port=args.port,
    )


if __name__ == "__main__":
    main()
