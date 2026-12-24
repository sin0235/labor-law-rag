"""Generator gọi model qua API tương thích OpenAI (ví dụ Luna 6 qua 9router), cùng giao diện Qwen3AWQGenerator.

QAPipeline chỉ dùng `model_info`, `count_evidence_tokens(context)` và
`generate(context, repair_feedback=, on_text=)`; QAService gọi thêm `_load_model()` lúc khởi động.
Prompt dùng nguyên `prompt_messages` của repo. Khác Qwen ở hai điểm:

1. Qwen được llguidance ép schema lúc sinh, nên prompt gốc không mô tả định dạng JSON. Endpoint OpenAI-compatible
   không bảo đảm áp `response_format` strict (9router/Codex không áp), nên schema `generator_output_schema` được ghép
   vào cuối system message và vẫn gửi kèm `response_format`.
2. Chỉ gỡ code fence Markdown nếu model bọc JSON trong ```; không sửa nội dung JSON. Parser của QAPipeline vẫn kiểm
   như cũ, sai schema thì pipeline tự abstain hoặc repair.

`answer_mode="grounded_claims"` thay prompt chọn nguồn bằng prompt viết claim (`claim_prompt.py`,
GROUNDED_CLAIMS_V1); `answer_mode="extract_then_answer"` dùng tầng trả lời trên đoạn trích (`answer_layer.py`,
EXTRACT_THEN_ANSWER_V1). Mặc định vẫn là `source_selection`, giữ nguyên hành vi đã chạy.

Đếm evidence vẫn bằng tokenizer Qwen đã pin, để ngân sách bằng chứng giống runtime đã chấm.
API key đọc từ biến môi trường (mặc định `LLM_API_KEY`), không nhận key trực tiếp trong config.
"""

from __future__ import annotations

import json
import os
import re
import time
from collections.abc import Callable

import httpx

from labor_law_rag.generation.answer_layer import (
    ANSWER_LAYER_FORMAT,
    ANSWER_LAYER_MODE,
    ANSWER_LAYER_PROMPT_VERSION,
    answer_output_schema,
    answer_prompt_messages,
)
from labor_law_rag.generation.claim_prompt import (
    ANSWER_MODES,
    CLAIM_OUTPUT_FORMAT,
    CLAIM_PROMPT_VERSION,
    claim_output_schema,
    claim_prompt_messages,
)
from labor_law_rag.generation.context import (
    count_evidence_body_tokens,
    generator_output_schema,
    prompt_messages,
    validate_generator_context,
)
from labor_law_rag.generation.qa import (
    _QWEN_MODEL,
    _QWEN_REVISION,
    GenerationError,
    OutputTruncatedError,
    _debug_event,
)

_FENCE = re.compile(r"^\s*```(?:json)?\s*(.*?)\s*```\s*$", re.DOTALL)
_INTERNAL_THINKING_TERMS_RE = re.compile(
    r"(?:`[^`]*`|\b(?:relevant_segment_ids|segment_ids|claim_id|claim_type|case_fact_ids|"
    r"issue_ids|depends_on|abstain_reason_code|out_of_scope_parts|related_queries|"
    r"search_query|EXTRACT_THEN_ANSWER_V1|GROUNDED_CLAIMS_V1|NORMATIVE_RULE|"
    r"SNAPSHOT_QA|NOTICE_DATE_SCENARIO|json_schema|response_format)\b|"
    r"\[?E\d+(?:\.\d+)?\]?|\bc\d+\b)",
    re.IGNORECASE,
)
_THINKING_MULTI_SPACE_RE = re.compile(r"[ \t]{2,}")
_THINKING_MULTI_NL_RE = re.compile(r"\n{3,}")
_MAX_REASONING_DISPLAY_CHARS = 1800


def sanitize_reasoning_text(text: str) -> str:
    """Làm sạch mạch suy luận thật của model để hiển thị gọn gàng, không lộ ký hiệu kỹ thuật hay bí mật."""
    if not isinstance(text, str) or not text.strip():
        return ""
    cleaned = _INTERNAL_THINKING_TERMS_RE.sub("", text)
    cleaned = re.sub(r"```[\s\S]*?```", "", cleaned)
    cleaned = re.sub(r"\{[^{}]{0,220}\}", "", cleaned)
    cleaned = _THINKING_MULTI_SPACE_RE.sub(" ", cleaned)
    cleaned = _THINKING_MULTI_NL_RE.sub("\n\n", cleaned)
    cleaned = re.sub(r"\s+([,.;:?!])", r"\1", cleaned).strip()
    if not cleaned:
        return ""
    try:
        from labor_law_rag.api.guardrails import guard_output_text
    except ImportError:
        guard_output_text = None
    if guard_output_text is not None:
        cleaned = guard_output_text(cleaned)
    if len(cleaned) > _MAX_REASONING_DISPLAY_CHARS:
        cleaned = cleaned[: _MAX_REASONING_DISPLAY_CHARS - 1].rstrip() + "…"
    return cleaned


_SCHEMA_INSTRUCTION = (
    "\n\nĐịnh dạng đầu ra bắt buộc: một object JSON duy nhất, không kèm chữ nào khác, "
    "khớp JSON Schema sau:\n"
)
_SEGMENT_ID_RE = re.compile(r"^E\d+\.\d+$")
_TRANSIENT_HTTP_RE = re.compile(r"\bHTTP\s+(?:429|500|502|503|504|520|522|524)\b")


def _compact_prompt_schema(node: object) -> object:
    """Rút gọn danh sách enum segment_id quá dài khi nhúng schema vào system prompt để giảm độ trễ."""
    if isinstance(node, list):
        return [_compact_prompt_schema(item) for item in node]
    if not isinstance(node, dict):
        return node
    enum_vals = node.get("enum")
    if (
        node.get("type") == "string"
        and isinstance(enum_vals, list)
        and len(enum_vals) > 16
        and all(isinstance(v, str) and _SEGMENT_ID_RE.match(v) for v in enum_vals)
    ):
        compacted = {k: _compact_prompt_schema(v) for k, v in node.items() if k != "enum"}
        compacted["pattern"] = r"^E[0-9]+\.[0-9]+$"
        compacted["description"] = "ID đoạn trích có thật trong danh sách segments của user message"
        return compacted
    return {k: _compact_prompt_schema(v) for k, v in node.items()}


def _is_transient_generation_error(error: Exception) -> bool:
    """Nhận diện lỗi mạng hoặc HTTP tạm thời (429/5xx) đáng thử lại một lần."""
    if isinstance(error, httpx.HTTPError) or isinstance(error.__cause__, httpx.HTTPError):
        return True
    msg = str(error)
    return bool(_TRANSIENT_HTTP_RE.search(msg) or "không gọi được generator" in msg)


class OpenAICompatGenerator:
    """Sinh qua `/chat/completions`; không giữ model local nên `_load_model` chỉ nạp tokenizer đếm evidence."""

    def __init__(
        self,
        *,
        base_url: str,
        model: str,
        api_key_env: str = "LLM_API_KEY",
        fallback_api_key_envs: tuple[str, ...] = (),
        fallback_model: str | None = None,
        prompt_cache_key: str | None = None,
        max_new_tokens: int = 2048,
        timeout_seconds: float = 300.0,
        schema_in_prompt: bool = True,
        answer_mode: str = "source_selection",
        stream_reasoning: bool = False,
        retry_delay_seconds: float = 1.2,
        transport: httpx.BaseTransport | None = None,
    ):
        if answer_mode not in ANSWER_MODES:
            raise ValueError(f"answer_mode phải là một trong {ANSWER_MODES}")
        if not isinstance(base_url, str) or not base_url.strip():
            raise ValueError("generator.base_url phải là chuỗi không rỗng")
        if not isinstance(model, str) or not model.strip():
            raise ValueError("generator.model phải là chuỗi không rỗng")
        if fallback_model is not None and (
            not isinstance(fallback_model, str) or not fallback_model.strip()
        ):
            raise ValueError("generator.fallback_model phải là chuỗi không rỗng")
        if prompt_cache_key is not None and (
            not isinstance(prompt_cache_key, str) or not prompt_cache_key.strip()
        ):
            raise ValueError("generator.prompt_cache_key phải là chuỗi không rỗng")
        if type(max_new_tokens) is not int or max_new_tokens <= 0:
            raise ValueError("max_new_tokens phải là số nguyên dương")
        key = ""
        for env_name in (api_key_env, *fallback_api_key_envs):
            candidate = os.environ.get(env_name, "").strip()
            if candidate:
                key = candidate
                break
        if not key:
            raise GenerationError(f"thiếu API key trong biến môi trường {api_key_env}")
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.fallback_model = (
            fallback_model.strip()
            if isinstance(fallback_model, str) and fallback_model.strip() != model.strip()
            else None
        )
        self.prompt_cache_key = prompt_cache_key.strip() if prompt_cache_key else None
        self.max_new_tokens = max_new_tokens
        self.schema_in_prompt = schema_in_prompt
        self.answer_mode = answer_mode
        self.stream_reasoning = bool(stream_reasoning)
        self.retry_delay_seconds = max(0.0, float(retry_delay_seconds))
        self._client = httpx.Client(
            timeout=timeout_seconds,
            headers={"Authorization": f"Bearer {key}"},
            transport=transport,
        )
        self._tokenizer = None
        self.last_call: dict | None = None

    def _mode(self, context: dict) -> str:
        if context.get("task_mode") == "SNAPSHOT_QA":
            return "source_selection"
        return self.answer_mode

    @property
    def model_info(self) -> dict:
        output_format, prompt_version = {
            "grounded_claims": (CLAIM_OUTPUT_FORMAT, CLAIM_PROMPT_VERSION),
            ANSWER_LAYER_MODE: (ANSWER_LAYER_FORMAT, ANSWER_LAYER_PROMPT_VERSION),
        }.get(self.answer_mode, ("SOURCE_SELECTION_THEN_CORPUS_QUOTATIONS_V1", None))
        return {
            "name": self.model,
            "backend": "openai_compat",
            "max_new_tokens": self.max_new_tokens,
            "schema_in_prompt": self.schema_in_prompt,
            "structured_decoding": "NONE_SCHEMA_IN_PROMPT_PLUS_RESPONSE_FORMAT",
            "evidence_token_counter": {"name": _QWEN_MODEL, "revision": _QWEN_REVISION},
            "output_format": output_format,
            "answer_mode": self.answer_mode,
            **({"prompt_version": prompt_version} if prompt_version else {}),
        }

    def _load_tokenizer(self):
        if self._tokenizer is None:
            from transformers import AutoTokenizer

            self._tokenizer = AutoTokenizer.from_pretrained(_QWEN_MODEL, revision=_QWEN_REVISION)
        return self._tokenizer

    def _load_model(self) -> None:
        """Nạp sẵn tokenizer đếm evidence để lỗi hiện lúc khởi động, không phải ở câu hỏi đầu."""
        try:
            self._load_tokenizer()
        except (ImportError, OSError, RuntimeError, ValueError) as error:
            raise GenerationError("không nạp được tokenizer Qwen đã pin") from error

    def count_evidence_tokens(self, context: dict) -> int:
        try:
            value = validate_generator_context(context)
            return count_evidence_body_tokens(value["evidence"], self._load_tokenizer())
        except (ImportError, OSError, RuntimeError, TypeError, ValueError) as error:
            raise GenerationError("không đếm được evidence bằng tokenizer Qwen đã pin") from error

    def messages(self, context: dict, repair_feedback: dict | None = None) -> list[dict]:
        value = validate_generator_context(context)
        build = {
            "grounded_claims": claim_prompt_messages,
            ANSWER_LAYER_MODE: answer_prompt_messages,
        }.get(self._mode(value), prompt_messages)
        messages = [
            dict(row)
            for row in build(
                value, repair_feedback=repair_feedback, output_token_budget=self.max_new_tokens
            )
        ]
        if self.schema_in_prompt:
            schema = _compact_prompt_schema(self._schema(value))
            messages[0]["content"] += _SCHEMA_INSTRUCTION + json.dumps(
                schema, ensure_ascii=False, separators=(",", ":")
            )
        return messages

    def _schema(self, context: dict) -> dict:
        build = {
            "grounded_claims": claim_output_schema,
            ANSWER_LAYER_MODE: answer_output_schema,
        }.get(self._mode(context), generator_output_schema)
        return build(context)

    def plan_query(self, question: str) -> str:
        from labor_law_rag.retrieval.luna_query_planner import (
            LUNA_PLAN_INSTRUCTIONS,
            LUNA_PLAN_SCHEMA,
        )
        from labor_law_rag.retrieval.query_compiler import emit_progress

        models_to_try = [self.model]
        if self.fallback_model and self.fallback_model not in models_to_try:
            models_to_try.append(self.fallback_model)
        last_error: Exception | None = None
        for target_model in models_to_try:
            body = {
                "model": target_model,
                "messages": [
                    {
                        "role": "system",
                        "content": LUNA_PLAN_INSTRUCTIONS
                        + " Trả đúng một object JSON theo schema sau: "
                        + json.dumps(LUNA_PLAN_SCHEMA, ensure_ascii=False),
                    },
                    {
                        "role": "user",
                        "content": json.dumps({"question": question}, ensure_ascii=False),
                    },
                ],
                "max_tokens": 1600,
                "response_format": {"type": "json_object"},
            }
            try:
                if self.stream_reasoning and callable(getattr(self._client, "stream", None)):
                    raw, finish = self._stream_plan_with_reasoning(body, emit_progress)
                else:
                    response = self._client.post(
                        f"{self.base_url}/chat/completions",
                        json=body,
                        timeout=45.0,
                    )
                    raw, finish, _, _ = self._parse_json_response(response)
            except (httpx.HTTPError, GenerationError) as error:
                last_error = error
                continue
            if finish == "length" or not raw.strip():
                last_error = ValueError("Kế hoạch tra cứu Luna chưa đầy đủ")
                continue
            fence = _FENCE.match(raw)
            return fence.group(1) if fence else raw.strip()
        raise ValueError("Luna không trả được kế hoạch tra cứu") from last_error

    def _stream_plan_with_reasoning(
        self, body: dict, emit_progress: Callable[[dict], None]
    ) -> tuple[str, str | None]:
        """Stream kế hoạch tra cứu để chiếu trực tiếp mạch suy luận thật của Luna ở pha Phân tích."""
        stream_body = {**body, "stream": True}
        chunks: list[str] = []
        reasoning_chunks: list[str] = []
        last_emitted_len = 0
        reasoning_closed = False
        finish: str | None = None
        with self._client.stream(
            "POST", f"{self.base_url}/chat/completions", json=stream_body, timeout=45.0
        ) as response:
            content_type = response.headers.get("content-type", "").casefold()
            if response.status_code == 200 and "text/event-stream" in content_type:
                for line in response.iter_lines():
                    stripped = line.strip()
                    if not stripped or not stripped.startswith("data:"):
                        continue
                    data_text = stripped[5:].strip()
                    if data_text == "[DONE]":
                        break
                    try:
                        chunk = json.loads(data_text)
                    except ValueError:
                        continue
                    if not isinstance(chunk, dict):
                        continue
                    chunk_choices = chunk.get("choices")
                    if not isinstance(chunk_choices, list) or not chunk_choices:
                        continue
                    first = chunk_choices[0] if isinstance(chunk_choices[0], dict) else {}
                    if first.get("finish_reason"):
                        finish = first.get("finish_reason")
                    delta = first.get("delta")
                    if not isinstance(delta, dict):
                        continue
                    reasoning = delta.get("reasoning_content") or delta.get("reasoning")
                    if isinstance(reasoning, str) and reasoning:
                        reasoning_chunks.append(reasoning)
                        cleaned = sanitize_reasoning_text("".join(reasoning_chunks))
                        if cleaned and (
                            len(cleaned) - last_emitted_len >= 28
                            or reasoning.endswith(("\n", ".", "!", "?"))
                        ):
                            last_emitted_len = len(cleaned)
                            emit_progress(
                                {"thinking": {"phase": "PLAN", "text": cleaned, "done": False}}
                            )
                    piece = delta.get("content")
                    if isinstance(piece, str) and piece:
                        if reasoning_chunks and not reasoning_closed:
                            reasoning_closed = True
                            cleaned = sanitize_reasoning_text("".join(reasoning_chunks))
                            if cleaned:
                                emit_progress(
                                    {"thinking": {"phase": "PLAN", "text": cleaned, "done": True}}
                                )
                        chunks.append(piece)
                if reasoning_chunks and not reasoning_closed:
                    cleaned = sanitize_reasoning_text("".join(reasoning_chunks))
                    if cleaned:
                        emit_progress(
                            {"thinking": {"phase": "PLAN", "text": cleaned, "done": True}}
                        )
                return "".join(chunks), finish
            response.read()
            raw, finish, _, _ = self._parse_json_response(response)
            return raw, finish

    def _invoke_model(
        self,
        model_name: str,
        messages: list[dict],
        schema: dict,
        *,
        repair_feedback: dict | None,
        on_text: Callable[[str], None] | None,
    ) -> tuple[str, str | None, str | None, object, bool, float]:
        from labor_law_rag.retrieval.query_compiler import emit_progress

        stream_requested = on_text is not None
        body = {
            "model": model_name,
            "messages": messages,
            "max_tokens": self.max_new_tokens,
            "response_format": {
                "type": "json_schema",
                "json_schema": {"name": "generator_output", "schema": schema},
            },
            **({"prompt_cache_key": self.prompt_cache_key} if self.prompt_cache_key else {}),
            **({"stream": True} if stream_requested else {}),
        }
        started = time.perf_counter()
        raw = ""
        finish = None
        response_model = None
        usage = None
        streamed_directly = False
        try:
            if stream_requested:
                with self._client.stream(
                    "POST", f"{self.base_url}/chat/completions", json=body
                ) as response:
                    content_type = response.headers.get("content-type", "").casefold()
                    if response.status_code == 200 and "text/event-stream" in content_type:
                        streamed_directly = True
                        chunks: list[str] = []
                        reasoning_chunks: list[str] = []
                        last_reasoning_len = 0
                        reasoning_closed = False
                        thinking_notified = False
                        thinking_phase = "REPAIR" if repair_feedback else "GENERATION"
                        for line in response.iter_lines():
                            stripped = line.strip()
                            if not stripped or not stripped.startswith("data:"):
                                continue
                            data_text = stripped[5:].strip()
                            if data_text == "[DONE]":
                                break
                            try:
                                chunk = json.loads(data_text)
                            except ValueError:
                                continue
                            if not isinstance(chunk, dict):
                                continue
                            if chunk.get("model"):
                                response_model = chunk.get("model")
                            if chunk.get("usage"):
                                usage = chunk.get("usage")
                            chunk_choices = chunk.get("choices")
                            if not isinstance(chunk_choices, list) or not chunk_choices:
                                continue
                            first = chunk_choices[0] if isinstance(chunk_choices[0], dict) else {}
                            if first.get("finish_reason"):
                                finish = first.get("finish_reason")
                            delta = first.get("delta")
                            if not isinstance(delta, dict):
                                continue
                            reasoning = delta.get("reasoning_content") or delta.get("reasoning")
                            if isinstance(reasoning, str) and reasoning:
                                if not thinking_notified:
                                    thinking_notified = True
                                    emit_progress(
                                        {
                                            "stage": thinking_phase,
                                            "substage": "THINKING",
                                            "detail": "Đang tổng hợp căn cứ và lập luận câu trả lời…",
                                        }
                                    )
                                if self.stream_reasoning:
                                    reasoning_chunks.append(reasoning)
                                    cleaned_r = sanitize_reasoning_text("".join(reasoning_chunks))
                                    if cleaned_r and (
                                        len(cleaned_r) - last_reasoning_len >= 28
                                        or reasoning.endswith(("\n", ".", "!", "?"))
                                    ):
                                        last_reasoning_len = len(cleaned_r)
                                        emit_progress(
                                            {
                                                "thinking": {
                                                    "phase": thinking_phase,
                                                    "text": cleaned_r,
                                                    "done": False,
                                                }
                                            }
                                        )
                            piece = delta.get("content")
                            if isinstance(piece, str) and piece:
                                if (
                                    self.stream_reasoning
                                    and reasoning_chunks
                                    and not reasoning_closed
                                ):
                                    reasoning_closed = True
                                    cleaned_r = sanitize_reasoning_text("".join(reasoning_chunks))
                                    if cleaned_r:
                                        emit_progress(
                                            {
                                                "thinking": {
                                                    "phase": thinking_phase,
                                                    "text": cleaned_r,
                                                    "done": True,
                                                }
                                            }
                                        )
                                chunks.append(piece)
                                on_text(piece)
                        if self.stream_reasoning and reasoning_chunks and not reasoning_closed:
                            cleaned_r = sanitize_reasoning_text("".join(reasoning_chunks))
                            if cleaned_r:
                                emit_progress(
                                    {
                                        "thinking": {
                                            "phase": thinking_phase,
                                            "text": cleaned_r,
                                            "done": True,
                                        }
                                    }
                                )
                        raw = "".join(chunks)
                    else:
                        response.read()
                        raw, finish, response_model, usage = self._parse_json_response(response)
            else:
                response = self._client.post(f"{self.base_url}/chat/completions", json=body)
                raw, finish, response_model, usage = self._parse_json_response(response)
        except httpx.HTTPError as error:
            raise GenerationError(f"không gọi được generator: {type(error).__name__}") from error
        elapsed = time.perf_counter() - started
        return raw, finish, response_model, usage, streamed_directly, elapsed

    def generate(
        self,
        context: dict,
        *,
        repair_feedback: dict | None = None,
        on_text: Callable[[str], None] | None = None,
    ) -> str:
        from labor_law_rag.retrieval.query_compiler import emit_progress

        value = validate_generator_context(context)
        schema = self._schema(value)
        messages = self.messages(value, repair_feedback)
        _debug_event(
            "MODEL_INPUT",
            messages=messages,
            max_new_tokens=self.max_new_tokens,
            repair=repair_feedback is not None,
            generator=self.model,
        )
        fallback_used = False
        try:
            raw, finish, response_model, usage, streamed_directly, elapsed = self._invoke_model(
                self.model,
                messages,
                schema,
                repair_feedback=repair_feedback,
                on_text=on_text,
            )
        except GenerationError as primary_error:
            if not self.fallback_model:
                if not _is_transient_generation_error(primary_error):
                    raise
                if self.retry_delay_seconds > 0:
                    time.sleep(self.retry_delay_seconds)
                raw, finish, response_model, usage, streamed_directly, elapsed = self._invoke_model(
                    self.model,
                    messages,
                    schema,
                    repair_feedback=repair_feedback,
                    on_text=on_text,
                )
            else:
                fallback_used = True
                emit_progress(
                    {
                        "stage": "REPAIR" if repair_feedback else "GENERATION",
                        "substage": "MODEL_FALLBACK",
                        "detail": "Đang tiếp tục tổng hợp câu trả lời…",
                    }
                )
                try:
                    raw, finish, response_model, usage, streamed_directly, elapsed = (
                        self._invoke_model(
                            self.fallback_model,
                            messages,
                            schema,
                            repair_feedback=repair_feedback,
                            on_text=on_text,
                        )
                    )
                except GenerationError as fb_error:
                    if not _is_transient_generation_error(fb_error):
                        raise
                    if self.retry_delay_seconds > 0:
                        time.sleep(self.retry_delay_seconds)
                    raw, finish, response_model, usage, streamed_directly, elapsed = (
                        self._invoke_model(
                            self.fallback_model,
                            messages,
                            schema,
                            repair_feedback=repair_feedback,
                            on_text=on_text,
                        )
                    )
        match = _FENCE.match(raw)
        output = match.group(1) if match else raw.strip()
        cached_tokens = None
        if isinstance(usage, dict):
            details = usage.get("prompt_tokens_details")
            if isinstance(details, dict) and isinstance(details.get("cached_tokens"), int):
                cached_tokens = details["cached_tokens"]
        self.last_call = {
            "model": response_model or (self.fallback_model if fallback_used else self.model),
            "finish_reason": finish,
            "usage": usage,
            "elapsed_seconds": round(elapsed, 2),
            "repair": repair_feedback is not None,
            "fence_stripped": bool(match),
            **({"streamed": True} if streamed_directly else {}),
            **({"fallback_used": True} if fallback_used else {}),
            **({"cached_tokens": cached_tokens} if cached_tokens is not None else {}),
        }
        if on_text is not None and not streamed_directly and output:
            on_text(output)
        _debug_event("GENERATION_FINISH", finish_reason=finish, usage=usage)
        if finish == "length":
            raise OutputTruncatedError(output)
        return output

    def stream_narration(
        self,
        messages: list[dict],
        *,
        model: str | None = None,
        max_tokens: int = 96,
        temperature: float = 0.72,
        on_chunk: Callable[[str], None] | None = None,
        stop_event=None,
    ) -> str:
        """Stream đoạn tường thuật ngắn (không kết luận pháp lý); luôn trả chuỗi rỗng nếu lỗi mạng."""
        target_model = (model or self.fallback_model or self.model).strip()
        body: dict = {
            "model": target_model,
            "messages": messages,
            "max_tokens": max_tokens,
            "temperature": temperature,
            "stream": True,
        }
        if self.prompt_cache_key:
            body["prompt_cache_key"] = f"{self.prompt_cache_key}:narration"
        chunks: list[str] = []
        try:
            with self._client.stream(
                "POST", f"{self.base_url}/chat/completions", json=body
            ) as response:
                content_type = response.headers.get("content-type", "").casefold()
                if response.status_code != 200:
                    return ""
                if "text/event-stream" in content_type:
                    for line in response.iter_lines():
                        if stop_event is not None and stop_event.is_set():
                            break
                        stripped = line.strip()
                        if not stripped or not stripped.startswith("data:"):
                            continue
                        data_text = stripped[5:].strip()
                        if data_text == "[DONE]":
                            break
                        try:
                            chunk = json.loads(data_text)
                        except ValueError:
                            continue
                        if not isinstance(chunk, dict):
                            continue
                        chunk_choices = chunk.get("choices")
                        if not isinstance(chunk_choices, list) or not chunk_choices:
                            continue
                        first = chunk_choices[0] if isinstance(chunk_choices[0], dict) else {}
                        delta = first.get("delta")
                        if not isinstance(delta, dict):
                            continue
                        piece = delta.get("content")
                        if isinstance(piece, str) and piece:
                            accumulated = "".join(chunks)
                            if accumulated and piece.strip() == accumulated.strip():
                                continue
                            chunks.append(piece)
                            if on_chunk is not None:
                                on_chunk(piece)
                else:
                    response.read()
                    raw, _finish, _rm, _usage = self._parse_json_response(response)
                    if raw.strip():
                        chunks.append(raw.strip())
                        if on_chunk is not None:
                            on_chunk(raw.strip())
        except (httpx.HTTPError, GenerationError, OSError, RuntimeError, TypeError, ValueError):
            return ""
        return "".join(chunks).strip()

    def _parse_json_response(
        self, response: httpx.Response
    ) -> tuple[str, str | None, str | None, object]:
        try:
            payload = response.json()
        except ValueError as error:
            raise GenerationError(
                f"generator trả HTTP {response.status_code} không phải JSON"
            ) from error
        choices = payload.get("choices") if isinstance(payload, dict) else None
        if (
            response.status_code != 200
            or not isinstance(payload, dict)
            or not isinstance(choices, list)
            or not choices
        ):
            raise GenerationError(f"generator lỗi HTTP {response.status_code}")
        raw_choice = choices[0]
        choice = raw_choice if isinstance(raw_choice, dict) else {}
        raw_message = choice.get("message")
        message = raw_message if isinstance(raw_message, dict) else {}
        raw = message.get("content") or ""
        if not isinstance(raw, str):
            raise GenerationError("generator trả content không phải chuỗi")
        return raw, choice.get("finish_reason"), payload.get("model"), payload.get("usage")
