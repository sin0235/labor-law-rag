"""Generator gọi model qua API tương thích OpenAI (ví dụ Luna 6 qua 9router), cùng giao diện Qwen3AWQGenerator.

QAPipeline chỉ dùng `model_info`, `count_evidence_tokens(context)` và
`generate(context, repair_feedback=, on_text=)`; QAService gọi thêm `_load_model()` lúc khởi động.
Prompt dùng nguyên `prompt_messages` của repo. Khác Qwen ở hai điểm:

1. Qwen được llguidance ép schema lúc sinh, nên prompt gốc không mô tả định dạng JSON. Endpoint OpenAI-compatible
   không bảo đảm áp `response_format` strict (9router/Codex không áp), nên schema `generator_output_schema` được ghép
   vào cuối system message và vẫn gửi kèm `response_format`.
2. Chỉ gỡ code fence Markdown nếu model bọc JSON trong ```; không sửa nội dung JSON. Parser của QAPipeline vẫn kiểm
   như cũ, sai schema thì pipeline tự abstain hoặc repair.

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
_SCHEMA_INSTRUCTION = (
    "\n\nĐịnh dạng đầu ra bắt buộc: một object JSON duy nhất, không kèm chữ nào khác, "
    "khớp JSON Schema sau:\n"
)


class OpenAICompatGenerator:
    """Sinh qua `/chat/completions`; không giữ model local nên `_load_model` chỉ nạp tokenizer đếm evidence."""

    def __init__(
        self,
        *,
        base_url: str,
        model: str,
        api_key_env: str = "LLM_API_KEY",
        max_new_tokens: int = 2048,
        timeout_seconds: float = 300.0,
        schema_in_prompt: bool = True,
        transport: httpx.BaseTransport | None = None,
    ):
        if not isinstance(base_url, str) or not base_url.strip():
            raise ValueError("generator.base_url phải là chuỗi không rỗng")
        if not isinstance(model, str) or not model.strip():
            raise ValueError("generator.model phải là chuỗi không rỗng")
        if type(max_new_tokens) is not int or max_new_tokens <= 0:
            raise ValueError("max_new_tokens phải là số nguyên dương")
        key = os.environ.get(api_key_env, "")
        if not key:
            raise GenerationError(f"thiếu API key trong biến môi trường {api_key_env}")
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.max_new_tokens = max_new_tokens
        self.schema_in_prompt = schema_in_prompt
        self._client = httpx.Client(
            timeout=timeout_seconds,
            headers={"Authorization": f"Bearer {key}"},
            transport=transport,
        )
        self._tokenizer = None
        self.last_call: dict | None = None

    @property
    def model_info(self) -> dict:
        return {
            "name": self.model,
            "backend": "openai_compat",
            "max_new_tokens": self.max_new_tokens,
            "schema_in_prompt": self.schema_in_prompt,
            "structured_decoding": "NONE_SCHEMA_IN_PROMPT_PLUS_RESPONSE_FORMAT",
            "evidence_token_counter": {"name": _QWEN_MODEL, "revision": _QWEN_REVISION},
            "output_format": "SOURCE_SELECTION_THEN_CORPUS_QUOTATIONS_V1",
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
        messages = [
            dict(row)
            for row in prompt_messages(
                value, repair_feedback=repair_feedback, output_token_budget=self.max_new_tokens
            )
        ]
        if self.schema_in_prompt:
            schema = generator_output_schema(value)
            messages[0]["content"] += _SCHEMA_INSTRUCTION + json.dumps(
                schema, ensure_ascii=False, separators=(",", ":")
            )
        return messages

    def generate(
        self,
        context: dict,
        *,
        repair_feedback: dict | None = None,
        on_text: Callable[[str], None] | None = None,
    ) -> str:
        value = validate_generator_context(context)
        schema = generator_output_schema(value)
        messages = self.messages(value, repair_feedback)
        _debug_event(
            "MODEL_INPUT",
            messages=messages,
            max_new_tokens=self.max_new_tokens,
            repair=repair_feedback is not None,
            generator=self.model,
        )
        body = {
            "model": self.model,
            "messages": messages,
            "max_tokens": self.max_new_tokens,
            "response_format": {
                "type": "json_schema",
                "json_schema": {"name": "generator_output", "schema": schema},
            },
        }
        started = time.perf_counter()
        try:
            response = self._client.post(f"{self.base_url}/chat/completions", json=body)
        except httpx.HTTPError as error:
            raise GenerationError(f"không gọi được generator: {type(error).__name__}") from error
        elapsed = time.perf_counter() - started
        try:
            payload = response.json()
        except ValueError as error:
            raise GenerationError(
                f"generator trả HTTP {response.status_code} không phải JSON"
            ) from error
        choices = payload.get("choices") if isinstance(payload, dict) else None
        if response.status_code != 200 or not isinstance(choices, list) or not choices:
            raise GenerationError(f"generator lỗi HTTP {response.status_code}")
        choice = choices[0] if isinstance(choices[0], dict) else {}
        message = choice.get("message") if isinstance(choice.get("message"), dict) else {}
        raw = message.get("content") or ""
        if not isinstance(raw, str):
            raise GenerationError("generator trả content không phải chuỗi")
        match = _FENCE.match(raw)
        output = match.group(1) if match else raw.strip()
        finish = choice.get("finish_reason")
        self.last_call = {
            "model": payload.get("model"),
            "finish_reason": finish,
            "usage": payload.get("usage"),
            "elapsed_seconds": round(elapsed, 2),
            "repair": repair_feedback is not None,
            "fence_stripped": bool(match),
        }
        if on_text is not None and output:
            on_text(output)
        _debug_event("GENERATION_FINISH", finish_reason=finish, usage=payload.get("usage"))
        if finish == "length":
            raise OutputTruncatedError(output)
        return output
