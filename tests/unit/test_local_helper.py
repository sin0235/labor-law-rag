"""Kiểm thử đơn vị cho LocalHelperLLM, FallbackNarrationGenerator, remote helper và concurrency QAService."""

from __future__ import annotations

import json
import threading
import time

from labor_law_rag.api.guardrails import (
    _LLM_CLASSIFIER_CACHE,
    _LLM_CLASSIFIER_MIXED_META,
    _classify_with_llm,
)
from labor_law_rag.api.service import QAService
from labor_law_rag.generation.local_helper import (
    FallbackNarrationGenerator,
    LocalHelperLLM,
    _strip_think_tags,
)


def test_strip_think_tags_removes_qwen3_reasoning_block() -> None:
    raw = "<think>phân tích nội bộ dài dòng</think>\nMình đang tra cứu Điều 35 giúp bạn."
    assert _strip_think_tags(raw) == "Mình đang tra cứu Điều 35 giúp bạn."


def test_fallback_narration_prefers_local_and_falls_back_on_empty() -> None:
    calls: list[str] = []

    class _GoodLocal:
        def stream_narration(self, messages, **_kwargs):
            calls.append("local")
            return "Mình đã đối chiếu Điều 35 Bộ luật Lao động cho bạn."

    class _EmptyLocal:
        def stream_narration(self, messages, **_kwargs):
            calls.append("local_empty")
            return ""

    class _Remote:
        def stream_narration(self, messages, **_kwargs):
            calls.append("remote")
            return "Mình đang tổng hợp căn cứ từ 9router."

    proxy_ok = FallbackNarrationGenerator(_GoodLocal(), _Remote())
    assert "Điều 35" in proxy_ok.stream_narration([{"role": "user", "content": "hi"}])
    assert calls == ["local"]

    calls.clear()
    proxy_fb = FallbackNarrationGenerator(_EmptyLocal(), _Remote())
    assert "9router" in proxy_fb.stream_narration([{"role": "user", "content": "hi"}])
    assert calls == ["local_empty", "remote"]


def test_guardrail_classify_uses_local_helper_without_calling_9router(monkeypatch) -> None:
    _LLM_CLASSIFIER_CACHE.clear()
    _LLM_CLASSIFIER_MIXED_META.clear()
    monkeypatch.delenv("9ROUTER_BASE_URL", raising=False)
    monkeypatch.delenv("9ROUTER_API_KEY", raising=False)
    monkeypatch.delenv("GPU_WORKER_URL", raising=False)

    seen_prompts: list[str] = []

    class _FakeHelper:
        def complete(self, messages, **_kwargs) -> str:
            seen_prompts.append(messages[-1]["content"])
            return json.dumps(
                {
                    "category": "MIXED_DOMAIN",
                    "in_scope_question": "Nghỉ việc có rút BHXH một lần được không?",
                    "out_of_scope_parts": ["lập kế hoạch xây nhà"],
                    "reply": "",
                },
                ensure_ascii=False,
            )

    res = _classify_with_llm(
        "Nghỉ việc có rút BHXH một lần được không và cho tôi kế hoạch xây nhà?",
        local_helper=_FakeHelper(),
    )
    assert res == ("MIXED_DOMAIN", "")
    assert len(seen_prompts) == 1


def test_local_helper_model_info_and_custom_loader_failure_graceful() -> None:
    helper = LocalHelperLLM(model_loader=lambda: (_ for _ in ()).throw(RuntimeError("OOM")))
    assert helper.load() is False
    assert helper.ready is False
    assert "OOM" in str(helper.model_info.get("error") or "")


def test_qa_service_concurrent_different_profiles_use_generator_override() -> None:
    """Hai lượt hỏi song song dùng 2 profile khác nhau không được ghi đè lẫn generator của nhau."""
    observed: list[tuple[str, str]] = []
    barrier = threading.Barrier(2)

    class _ThreadSafePipeline:
        def __init__(self) -> None:
            self.generator = "default_gen"

        def run(self, question: str, *, generator_override=None, **_kwargs):
            # Chờ cả 2 luồng cùng vào run() để kiểm race condition
            barrier.wait(timeout=3.0)
            time.sleep(0.02)
            gen_name = getattr(generator_override, "model", str(generator_override))
            observed.append((question, gen_name))
            return {
                "response": {
                    "status": "ANSWERED",
                    "answer_kind": "GROUNDED_ANSWER",
                    "question": question,
                    "answer": f"Trả lời bằng {gen_name}",
                    "citations": [],
                    "evidence": [],
                }
            }

    class _StubGen:
        def __init__(self, name: str) -> None:
            self.model = name
            self.last_call = {"model": name}

    pipe = _ThreadSafePipeline()
    svc = QAService(
        {"c1": pipe},
        documents=[],
        model_generators={"flash": _StubGen("luna"), "balance": _StubGen("terra")},
        default_model_profile="balance",
        enable_cache=False,
        enable_narration=False,
    )

    results: dict[str, dict] = {}

    def _call(key: str, q: str, prof: str) -> None:
        results[key] = svc.ask(q, system="c1", model_profile=prof)

    t1 = threading.Thread(target=_call, args=("a", "Câu hỏi flash", "flash"))
    t2 = threading.Thread(target=_call, args=("b", "Câu hỏi balance", "balance"))
    t1.start()
    t2.start()
    t1.join(timeout=5.0)
    t2.join(timeout=5.0)

    assert pipe.generator == "default_gen"
    assert results["a"]["model_name"] == "luna"
    assert results["b"]["model_name"] == "terra"
    assert ("Câu hỏi flash", "luna") in observed
    assert ("Câu hỏi balance", "terra") in observed


def test_local_helper_defaults_bf16_and_non_blocking_narration_lock() -> None:
    helper = LocalHelperLLM(model_loader=lambda: ("tok", "mod", {"name": "Qwen3-1.7B"}))
    assert helper.load_in_4bit is False
    assert helper.load() is True
    assert helper.ready is True

    # Khi lock đang bị chiếm bởi Guardrails hoặc request khác, stream_narration phải trả rỗng ngay lập tức.
    assert helper._lock.acquire(blocking=False) is True
    try:
        t0 = time.monotonic()
        out = helper.stream_narration([{"role": "user", "content": "hi"}])
        elapsed = time.monotonic() - t0
        assert out == ""
        assert elapsed < 0.2
    finally:
        helper._lock.release()
