"""LLM nhỏ chạy cục bộ trên GPU >=20GB (NVIDIA L4/A100) để gánh các tác vụ phụ trợ nhanh.

Tận dụng phần VRAM dư (~9-10 GB trên L4 sau khi nạp P1 + Yuanbao-4B + mDeBERTa) để xử lý:
1. Phân loại Guardrails Tầng 2 (GREETING / OUT_OF_SCOPE / MIXED_DOMAIN / LEGAL / UNSAFE).
2. Tường thuật tiến trình (Narration INTRO / POST_RETRIEVAL / REPAIR) có streaming.
3. Viết lại câu hỏi nối tiếp ngữ cảnh (follow-up rewrite) và tóm tắt hội thoại.
4. Đặt tiêu đề hội thoại tự động (auto-title).

Thiết kế an toàn:
- Ưu tiên `Qwen/Qwen3-4B` lượng tử hóa 4-bit NF4 (~3,0 GB VRAM, tắt thinking mode) khi có `bitsandbytes`,
  tự động rơi về `Qwen/Qwen3-1.7B` BF16 (~3,6 GB VRAM) nếu thiếu `bitsandbytes`.
- Chỉ tự kích hoạt ở chế độ `auto` khi GPU >= 20 GB VRAM (giữ nguyên an toàn cho T4 15 GB / CPU).
- Mọi lời gọi đều có khóa `_lock` riêng và fallback mượt sang 9router nếu gặp lỗi.
"""

from __future__ import annotations

import json
import logging
import os
import re
import threading
import urllib.error
import urllib.request
from collections.abc import Callable
from typing import Any

logger = logging.getLogger(__name__)

LOCAL_HELPER_4B_MODEL = "Qwen/Qwen3-4B"
LOCAL_HELPER_4B_REVISION = "1cfa9a7208912126459214e8b04321603b3df60c"
LOCAL_HELPER_BF16_MODEL = "Qwen/Qwen3-1.7B"
LOCAL_HELPER_BF16_REVISION = "70d244cc86ccca08cf5af4e1e306ecf908b1ad5e"
MIN_AUTO_VRAM_BYTES = 20 * (1024**3)

_THINK_BLOCK_RE = re.compile(r"<think>[\s\S]*?</think>", re.IGNORECASE)
_THINK_OPEN_RE = re.compile(r"</?think>", re.IGNORECASE)


def _strip_think_tags(text: str) -> str:
    cleaned = _THINK_BLOCK_RE.sub("", text or "")
    cleaned = _THINK_OPEN_RE.sub("", cleaned)
    return cleaned.strip()


def gpu_supports_local_helper(device: str = "cuda:0") -> bool:
    """Kiểm tra GPU có đủ VRAM (>= 20 GB, như L4/A100) để nạp model phụ trợ an toàn không."""
    if not device.startswith("cuda"):
        return False
    try:
        import torch

        if not torch.cuda.is_available():
            return False
        dev = torch.device(device)
        return torch.cuda.get_device_properties(dev).total_memory >= MIN_AUTO_VRAM_BYTES
    except (ImportError, RuntimeError):
        return False


def _has_bitsandbytes() -> bool:
    try:
        import importlib.util

        return importlib.util.find_spec("bitsandbytes") is not None
    except ImportError:
        return False


class LocalHelperLLM:
    """Model ngôn ngữ nhỏ chạy trực tiếp trên L4 phục vụ Guardrails T2, Narration, Rewrite và Auto-Title."""

    def __init__(
        self,
        *,
        device: str = "cuda:0",
        model_name: str = LOCAL_HELPER_4B_MODEL,
        revision: str = LOCAL_HELPER_4B_REVISION,
        fallback_bf16_model: str = LOCAL_HELPER_BF16_MODEL,
        fallback_bf16_revision: str = LOCAL_HELPER_BF16_REVISION,
        load_in_4bit: bool = False,
        model_loader: Callable[[], tuple[Any, Any, dict[str, Any]]] | None = None,
    ) -> None:
        self.device = device
        self.model_name = model_name
        self.revision = revision
        self.fallback_bf16_model = fallback_bf16_model
        self.fallback_bf16_revision = fallback_bf16_revision
        self.load_in_4bit = bool(load_in_4bit)
        self._custom_loader = model_loader
        self._lock = threading.Lock()
        self._tokenizer: Any = None
        self._model: Any = None
        self._loaded_info: dict[str, Any] = {}
        self._load_error: str | None = None

    @property
    def ready(self) -> bool:
        return self._model is not None and self._tokenizer is not None

    @property
    def model_info(self) -> dict[str, Any]:
        if self._loaded_info:
            return dict(self._loaded_info)
        return {
            "name": self.model_name,
            "revision": self.revision,
            "device": self.device,
            "loaded": self.ready,
            **({"error": self._load_error} if self._load_error else {}),
        }

    def load(self) -> bool:
        """Nạp model phụ trợ vào VRAM một lần; trả False thay vì làm sập server nếu thiếu tài nguyên."""
        with self._lock:
            if self._model is not None and self._tokenizer is not None:
                return True
            if self._custom_loader is not None:
                try:
                    tok, mdl, info = self._custom_loader()
                    self._tokenizer = tok
                    self._model = mdl
                    self._loaded_info = dict(info)
                    self._load_error = None
                    return True
                except Exception as exc:  # noqa: BLE001
                    self._load_error = f"{type(exc).__name__}: {exc}"
                    logger.warning("LocalHelperLLM custom loader failed: %s", self._load_error)
                    return False

            try:
                import torch
                from transformers import AutoModelForCausalLM, AutoTokenizer

                use_cuda = self.device.startswith("cuda") and torch.cuda.is_available()
                if not use_cuda:
                    self._load_error = "CUDA không sẵn sàng cho LocalHelperLLM"
                    return False

                major, _ = torch.cuda.get_device_capability(self.device)
                compute_dtype = (
                    torch.bfloat16
                    if major >= 8 and torch.cuda.is_bf16_supported()
                    else torch.float16
                )

                use_4bit = self.load_in_4bit and _has_bitsandbytes()
                if use_4bit:
                    from transformers import BitsAndBytesConfig

                    chosen_name = self.model_name
                    chosen_rev = self.revision
                    quant_cfg = BitsAndBytesConfig(
                        load_in_4bit=True,
                        bnb_4bit_quant_type="nf4",
                        bnb_4bit_use_double_quant=True,
                        bnb_4bit_compute_dtype=compute_dtype,
                    )
                    tok = AutoTokenizer.from_pretrained(chosen_name, revision=chosen_rev)
                    load_kwargs: dict[str, Any] = {
                        "revision": chosen_rev,
                        "quantization_config": quant_cfg,
                        "device_map": {"": self.device},
                        "attn_implementation": "sdpa",
                    }
                    try:
                        mdl = AutoModelForCausalLM.from_pretrained(chosen_name, **load_kwargs)
                    except (TypeError, ValueError):
                        load_kwargs.pop("attn_implementation", None)
                        mdl = AutoModelForCausalLM.from_pretrained(chosen_name, **load_kwargs)
                    mode_label = "4bit_nf4"
                else:
                    chosen_name = self.fallback_bf16_model
                    chosen_rev = self.fallback_bf16_revision
                    tok = AutoTokenizer.from_pretrained(chosen_name, revision=chosen_rev)
                    load_kwargs = {
                        "revision": chosen_rev,
                        "torch_dtype": compute_dtype,
                        "attn_implementation": "sdpa",
                    }
                    try:
                        raw_mdl: Any = AutoModelForCausalLM.from_pretrained(
                            chosen_name, **load_kwargs
                        )
                        mdl = raw_mdl.to(self.device)
                    except (TypeError, ValueError):
                        load_kwargs.pop("attn_implementation", None)
                        raw_mdl = AutoModelForCausalLM.from_pretrained(chosen_name, **load_kwargs)
                        mdl = raw_mdl.to(self.device)
                    mode_label = str(compute_dtype).replace("torch.", "")

                mdl.eval()
                if tok.pad_token_id is None and tok.eos_token_id is not None:
                    tok.pad_token_id = tok.eos_token_id
                self._tokenizer = tok
                self._model = mdl
                self._loaded_info = {
                    "name": chosen_name,
                    "revision": chosen_rev,
                    "device": self.device,
                    "precision": mode_label,
                    "loaded": True,
                }
                self._load_error = None
                logger.info("LocalHelperLLM loaded: %s", self._loaded_info)
                return True
            except Exception as exc:  # noqa: BLE001
                self._load_error = f"{type(exc).__name__}: {exc}"
                logger.warning(
                    "LocalHelperLLM không nạp được (fallback 9router): %s", self._load_error
                )
                return False

    def _build_prompt(self, messages: list[dict[str, str]]) -> str:
        tok = self._tokenizer
        if hasattr(tok, "apply_chat_template"):
            try:
                return str(
                    tok.apply_chat_template(
                        messages,
                        tokenize=False,
                        add_generation_prompt=True,
                        enable_thinking=False,
                    )
                )
            except TypeError:
                return str(
                    tok.apply_chat_template(
                        messages,
                        tokenize=False,
                        add_generation_prompt=True,
                    )
                )
        parts = [f"{m.get('role', 'user')}: {m.get('content', '')}" for m in messages]
        parts.append("assistant:")
        return "\n".join(parts)

    def complete(
        self,
        messages: list[dict[str, str]],
        *,
        max_tokens: int = 160,
        temperature: float = 0.2,
    ) -> str:
        """Sinh phản hồi ngắn không stream (dùng cho Guardrails T2, Rewrite, Auto-Title)."""
        if not self.ready and not self.load():
            return ""
        with self._lock:
            if not self.ready:
                return ""
            try:
                import torch

                prompt = self._build_prompt(messages)
                inputs = self._tokenizer(prompt, return_tensors="pt")
                model_device = getattr(self._model, "device", None)
                if model_device is not None:
                    inputs = {k: v.to(model_device) for k, v in inputs.items()}
                prompt_len = int(inputs["input_ids"].shape[-1])
                gen_kwargs: dict[str, Any] = {
                    "max_new_tokens": max(1, int(max_tokens)),
                    "pad_token_id": self._tokenizer.pad_token_id or self._tokenizer.eos_token_id,
                    "do_sample": temperature > 0.05,
                }
                if gen_kwargs["do_sample"]:
                    gen_kwargs["temperature"] = float(temperature)
                    gen_kwargs["top_p"] = 0.9
                with torch.inference_mode():
                    out_ids = self._model.generate(**inputs, **gen_kwargs)
                new_ids = out_ids[0][prompt_len:]
                text = self._tokenizer.decode(new_ids, skip_special_tokens=True)
                return _strip_think_tags(text)
            except Exception as exc:  # noqa: BLE001
                logger.warning("LocalHelperLLM.complete error: %s", exc)
                return ""

    def stream_narration(
        self,
        messages: list[dict[str, str]],
        *,
        max_tokens: int = 128,
        temperature: float = 0.72,
        on_chunk: Callable[[str], None] | None = None,
        stop_event: threading.Event | None = None,
    ) -> str:
        """Stream đoạn tường thuật ngắn từ GPU L4; hỗ trợ dừng sớm qua stop_event."""
        if not self.ready and not self.load():
            return ""
        if stop_event is not None and stop_event.is_set():
            return ""
        # Không chờ hàng đợi cho narration phụ trợ để tránh nghẽn GPU khi nhiều luồng hỏi song song;
        # nếu GPU đang bận Guardrails/câu khác thì trả rỗng ngay để fallback xử lý tức thì.
        if not self._lock.acquire(blocking=False):
            return ""
        try:
            if not self.ready or (stop_event is not None and stop_event.is_set()):
                return ""
            try:
                import torch
                from transformers import (
                    StoppingCriteria,
                    StoppingCriteriaList,
                    TextIteratorStreamer,
                )

                class _EventStop(StoppingCriteria):
                    def __call__(self, _input_ids, _scores, **_kwargs) -> bool:
                        return stop_event is not None and stop_event.is_set()

                prompt = self._build_prompt(messages)
                inputs = self._tokenizer(prompt, return_tensors="pt")
                model_device = getattr(self._model, "device", None)
                if model_device is not None:
                    inputs = {k: v.to(model_device) for k, v in inputs.items()}
                streamer = TextIteratorStreamer(
                    self._tokenizer, skip_prompt=True, skip_special_tokens=True, timeout=15.0
                )
                gen_kwargs: dict[str, Any] = {
                    **inputs,
                    "max_new_tokens": max(1, int(max_tokens)),
                    "pad_token_id": self._tokenizer.pad_token_id or self._tokenizer.eos_token_id,
                    "do_sample": temperature > 0.05,
                    "streamer": streamer,
                    "stopping_criteria": StoppingCriteriaList([_EventStop()]),
                }
                if gen_kwargs["do_sample"]:
                    gen_kwargs["temperature"] = float(temperature)
                    gen_kwargs["top_p"] = 0.9

                gen_exc: list[Exception] = []

                def _run() -> None:
                    try:
                        with torch.inference_mode():
                            self._model.generate(**gen_kwargs)
                    except Exception as err:  # noqa: BLE001
                        gen_exc.append(err)

                worker = threading.Thread(target=_run, daemon=True)
                worker.start()
                pieces: list[str] = []
                for chunk in streamer:
                    if stop_event is not None and stop_event.is_set():
                        break
                    if chunk:
                        pieces.append(chunk)
                        if on_chunk is not None:
                            cleaned_piece = _THINK_OPEN_RE.sub("", chunk)
                            if cleaned_piece:
                                on_chunk(cleaned_piece)
                worker.join(timeout=5.0)
                if gen_exc:
                    logger.warning("LocalHelperLLM.stream_narration error: %s", gen_exc[0])
                return _strip_think_tags("".join(pieces))
            except Exception as exc:  # noqa: BLE001
                logger.warning("LocalHelperLLM.stream_narration fallback: %s", exc)
                return ""
        finally:
            self._lock.release()


class FallbackNarrationGenerator:
    """Bọc LocalHelperLLM làm narrator ưu tiên, tự động rơi về generator 9router khi local rỗng/lỗi."""

    def __init__(self, primary: Any, fallback: Any | None = None) -> None:
        self.primary = primary
        self.fallback = fallback

    def stream_narration(
        self,
        messages: list[dict],
        *,
        max_tokens: int = 128,
        temperature: float = 0.72,
        on_chunk: Callable[[str], None] | None = None,
        stop_event=None,
    ) -> str:
        if self.primary is not None and callable(getattr(self.primary, "stream_narration", None)):
            text = self.primary.stream_narration(
                messages,
                max_tokens=max_tokens,
                temperature=temperature,
                on_chunk=on_chunk,
                stop_event=stop_event,
            )
            if isinstance(text, str) and text.strip():
                return text
        if stop_event is not None and stop_event.is_set():
            return ""
        if self.fallback is not None and callable(getattr(self.fallback, "stream_narration", None)):
            return self.fallback.stream_narration(
                messages,
                max_tokens=max_tokens,
                temperature=temperature,
                on_chunk=on_chunk,
                stop_event=stop_event,
            )
        return ""


def call_remote_helper(
    *,
    system_prompt: str,
    user_content: str,
    max_tokens: int = 160,
    temperature: float = 0.15,
    task: str = "generic",
    gpu_base_url: str | None = None,
    worker_token: str | None = None,
    timeout_seconds: float = 10.0,
) -> str | None:
    """Gọi endpoint `POST /api/helper` trên GPU Worker L4 (không tốn quota 9router); lỗi trả None để fallback."""
    base = (
        (gpu_base_url or os.environ.get("GPU_WORKER_URL") or os.environ.get("KAGGLE_GPU_URL") or "")
        .strip()
        .rstrip("/")
    )
    if not base:
        return None
    token = (worker_token or os.environ.get("GPU_WORKER_TOKEN") or "").strip()
    headers = {
        "Content-Type": "application/json",
        "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
    }
    if token:
        headers["X-Worker-Token"] = token
    payload = {
        "task": task,
        "system_prompt": system_prompt,
        "user_content": user_content,
        "max_tokens": int(max_tokens),
        "temperature": float(temperature),
    }
    req = urllib.request.Request(
        f"{base}/api/helper",
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers=headers,
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout_seconds) as resp:
            if resp.status != 200:
                return None
            data = json.loads(resp.read().decode("utf-8", errors="ignore"))
        text = str(data.get("text") or "").strip()
        return text or None
    except (urllib.error.URLError, OSError, TimeoutError, ValueError, KeyError):
        return None
