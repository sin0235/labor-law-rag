"""Sinh và kiểm chứng câu trả lời từ retrieval result đã đủ evidence."""

from __future__ import annotations

import json
import logging
import re
from collections.abc import Callable
from contextvars import ContextVar
from datetime import UTC, datetime
from pathlib import Path
from time import perf_counter
from typing import Any
from uuid import uuid4

from labor_law_rag.generation.answer_layer import (
    ANSWER_LAYER_FORMAT,
    claim_premises,
    excerpt_evidence,
    fallback_segments,
    order_layer_evidence,
    parse_answer_output,
    recover_truncated_answer_json,
    render_answer,
    render_excerpt_answer,
    salvage_answer_output,
)
from labor_law_rag.generation.citations import CitationError, build_b0_context, render_citations
from labor_law_rag.generation.context import (
    GeneratorContextError,
    count_evidence_body_tokens,
    generator_output_schema,
    prompt_messages,
    source_quote_text,
    validate_generator_context,
)
from labor_law_rag.generation.excerpts import expand_source_selection, render_quote_answer
from labor_law_rag.generation.verifier import (
    NLIUnavailable,
    TransformersNLI,
    VerificationError,
    validate_bound_context,
    validate_claims,
    verify_claim_support,
)

_QWEN_MODEL = "Qwen/Qwen3-32B-AWQ"
_QWEN_REVISION = "0499c3ac83fdef8810b907a23894ba91e95eddd8"
# Không phạt token nguồn cần được trích lại cùng các điều kiện pháp lý.
_REPETITION_PENALTY = 1.0
# Chọn ID nguồn bằng greedy; không phạt các token JSON lặp hoặc thêm nhiễu lấy mẫu.
_SAMPLING_SEED = 42
_PRESENCE_PENALTY = 0.0
_SAMPLING_PARAMETERS = {
    "do_sample": False,
    "temperature": None,
    "top_p": None,
    "top_k": None,
    "min_p": None,
}
_CLARIFICATION_STATUSES = {"NEED_TIME_CLARIFICATION", "NEED_CASE_FACT_CLARIFICATION"}
_TERMINAL_STATUSES = _CLARIFICATION_STATUSES | {"INSUFFICIENT_EVIDENCE"}
_EXECUTION_FAILURE_REASONS = {
    "TOKENIZER_UNAVAILABLE",
    "INVALID_EVIDENCE_PACKET",
    "GENERATOR_UNAVAILABLE",
    "SEMANTIC_VERIFICATION_UNAVAILABLE",
    "PROMPT_BUDGET_EXCEEDED",
    "EVIDENCE_CONTEXT_BUDGET_EXCEEDED",
    "INVALID_GENERATOR_JSON",
    "INVALID_GENERATOR_CLAIMS",
    "GENERATOR_OUTPUT_TRUNCATED",
}
_DEBUG_LOGGER = logging.getLogger("labor_law_rag.qa_debug")
_DEBUG_REQUEST: ContextVar[dict[str, str] | None] = ContextVar("qa_debug_request", default=None)


_SEGMENT_ID_IN_RELEVANT_RE = re.compile(r'"E\d+\.\d+"')


def _count_selected_segments(output: str) -> int:
    """Đếm số ID đoạn đã chọn trong relevant_segment_ids trước khi phần answer bắt đầu sinh."""
    marker = output.find('"relevant_segment_ids"')
    if marker < 0:
        return 0
    section = output[marker:]
    answer_pos = section.find('"answer"')
    if answer_pos >= 0:
        section = section[:answer_pos]
    return len(_SEGMENT_ID_IN_RELEVANT_RE.findall(section))


def _context_document_labels(context: dict) -> list[str]:
    """Rút gọn danh sách văn bản công khai từ evidence để hiển thị tiến trình tra cứu."""
    labels: list[str] = []
    seen: set[str] = set()
    for row in context.get("evidence", []):
        citation = row.get("citation") if isinstance(row, dict) else None
        if not isinstance(citation, dict):
            continue
        number = str(citation.get("document_number") or "").strip()
        locator = str(citation.get("locator") or "").strip()
        title = str(citation.get("title") or "").strip()
        label = " · ".join(part for part in (locator, number) if part) or number or title[:60]
        if label and label not in seen:
            seen.add(label)
            labels.append(label)
    return labels


def _draft_answer(output: str) -> str:
    """Chiếu riêng text của claim từ JSON đang sinh, chưa dùng làm kết luận QA."""
    texts = []
    awaiting_text = False
    for match in re.finditer(r'"((?:[^"\\]|\\.)*)(?:"|\\?$)', output):
        if awaiting_text:
            value = match.group(1)
            # Token có thể dừng giữa escape JSON hoặc cặp surrogate Unicode.
            for trim in range(min(6, len(value)) + 1):
                try:
                    text = json.loads('"' + (value[:-trim] if trim else value) + '"')
                    if text and 0xD800 <= ord(text[-1]) <= 0xDBFF:
                        text = text[:-1]
                    texts.append(text)
                    break
                except json.JSONDecodeError:
                    continue
        awaiting_text = match.group(0) == '"text"' and output[match.end() :].lstrip().startswith(
            ":"
        )
    return "\n\n".join(texts)


def _debug_event(stage: str, **data) -> None:
    """Ghi dữ liệu thật vào logger riêng; debug không được đổi kết quả QA."""
    request = _DEBUG_REQUEST.get()
    if request is None or not _DEBUG_LOGGER.isEnabledFor(logging.DEBUG):
        return
    try:
        event = {
            "utc": datetime.now(UTC).isoformat(),
            **request,
            "stage": stage,
            **data,
        }
        _DEBUG_LOGGER.debug("%s", json.dumps(event, ensure_ascii=False, allow_nan=False))
    except (TypeError, ValueError):
        logging.getLogger(__name__).exception("Không serialize được QA debug ở bước %s", stage)


class GenerationError(RuntimeError):
    """Lỗi nạp hoặc chạy backend sinh đã pin."""


class PromptBudgetError(GenerationError):
    """Prompt và phần sinh vượt giới hạn context của model."""


class OutputTruncatedError(GenerationError):
    """Đầu ra chạm giới hạn token khi JSON còn chưa hoàn chỉnh."""

    def __init__(self, output: str):
        super().__init__("generator hết ngân sách token trước khi đóng JSON")
        self.output = output


class InvalidGeneratorJSON(VerificationError):
    """Đầu ra không phân tích được thành JSON; tách khỏi lỗi hỗ trợ claim."""


class Qwen3AWQGenerator:
    """Backend Transformers cho Qwen3-AWQ ở revision cố định."""

    def __init__(self, *, max_new_tokens: int = 2048, device_map: str = "auto"):
        if type(max_new_tokens) is not int or max_new_tokens <= 0:
            raise ValueError("max_new_tokens phải là số nguyên dương")
        if not isinstance(device_map, str) or not device_map.strip():
            raise ValueError("device_map phải là chuỗi không rỗng")
        self.max_new_tokens = max_new_tokens
        self.device_map = device_map
        self._torch: Any = None
        self._tokenizer: Any = None
        self._config: Any = None
        self._model: Any = None
        self._format_tokenizer_data: Any = None

    @property
    def model_info(self) -> dict:
        return {
            "name": _QWEN_MODEL,
            "revision": _QWEN_REVISION,
            "max_new_tokens": self.max_new_tokens,
            "max_position_embeddings": getattr(self._config, "max_position_embeddings", None),
            "attn_implementation": "sdpa",
            "enable_thinking": False,
            "repetition_penalty": _REPETITION_PENALTY,
            "sampling": {
                **_SAMPLING_PARAMETERS,
                "seed": _SAMPLING_SEED,
                "presence_penalty": _PRESENCE_PENALTY,
            },
            "output_format": "SOURCE_SELECTION_THEN_CORPUS_QUOTATIONS_V1",
            "structured_decoding": "LLGUIDANCE_JSON_SCHEMA_V1",
        }

    def _load_tokenizer_and_config(self) -> None:
        if self._tokenizer is not None:
            return
        try:
            from transformers import AutoConfig, AutoTokenizer

            config = AutoConfig.from_pretrained(_QWEN_MODEL, revision=_QWEN_REVISION)
            tokenizer = AutoTokenizer.from_pretrained(_QWEN_MODEL, revision=_QWEN_REVISION)
        except (ImportError, OSError, RuntimeError, TypeError, ValueError) as error:
            raise GenerationError("không nạp được tokenizer/config Qwen đã pin") from error
        max_positions = getattr(config, "max_position_embeddings", None)
        if config.model_type != "qwen3" or type(max_positions) is not int or max_positions <= 0:
            raise GenerationError("config model không khớp Qwen3 hoặc thiếu context limit")
        if not callable(getattr(tokenizer, "apply_chat_template", None)):
            raise GenerationError("tokenizer Qwen không có chat template")
        self._config = config
        self._tokenizer = tokenizer

    def count_evidence_tokens(self, context: dict) -> int:
        try:
            self._load_tokenizer_and_config()
            value = validate_generator_context(context)
            return count_evidence_body_tokens(value["evidence"], self._tokenizer)
        except (ImportError, OSError, RuntimeError, TypeError, ValueError) as error:
            raise GenerationError("không đếm được evidence bằng tokenizer Qwen đã pin") from error

    def _encode_prompt(self, context: dict, repair_feedback: dict | None = None):
        self._load_tokenizer_and_config()
        tokenizer = self._tokenizer
        config = self._config
        if tokenizer is None or config is None:
            raise GenerationError("tokenizer/config Qwen chưa được nạp")
        value = validate_generator_context(context)
        try:
            messages = prompt_messages(
                value,
                repair_feedback=repair_feedback,
                output_token_budget=self.max_new_tokens,
            )
            encoded = tokenizer.apply_chat_template(
                messages,
                tokenize=True,
                add_generation_prompt=True,
                return_tensors="pt",
                return_dict=True,
                enable_thinking=False,
            )
        except (TypeError, ValueError, KeyError) as error:
            raise GenerationError("tokenizer không hỗ trợ chat template tắt thinking") from error
        input_ids = encoded.get("input_ids")
        if input_ids is None or len(input_ids.shape) != 2 or input_ids.shape[0] != 1:
            raise GenerationError("chat template trả input_ids sai shape")
        prompt_tokens = int(input_ids.shape[-1])
        limit = int(config.max_position_embeddings)
        _debug_event(
            "MODEL_INPUT",
            messages=messages,
            prompt_tokens=prompt_tokens,
            max_new_tokens=self.max_new_tokens,
            model_window=limit,
            enable_thinking=False,
            repair=repair_feedback is not None,
        )
        if prompt_tokens + self.max_new_tokens > limit:
            raise PromptBudgetError(
                f"prompt {prompt_tokens} + output {self.max_new_tokens} vượt model window {limit}"
            )
        return encoded

    def _load_model(self) -> None:
        if self._model is not None:
            return
        self._load_tokenizer_and_config()
        try:
            import torch
            from transformers import AutoModelForCausalLM

            if self.device_map == "auto" and torch.cuda.is_available():
                torch.cuda.empty_cache()
            model = AutoModelForCausalLM.from_pretrained(
                _QWEN_MODEL,
                revision=_QWEN_REVISION,
                device_map=self.device_map,
                torch_dtype="auto",
                attn_implementation="sdpa",
            )
            loaded_revision = getattr(model.config, "_commit_hash", None)
            if loaded_revision is not None and loaded_revision != _QWEN_REVISION:
                raise GenerationError("Qwen loader trả revision khác model đã pin")
            if any(
                str(device) in {"cpu", "disk"}
                for device in getattr(model, "hf_device_map", {}).values()
            ):
                raise GenerationError(
                    "không đủ bộ nhớ GPU để nạp Qwen, cần GPU lớn hơn hoặc nhiều GPU"
                )
            model.eval()
        except (ImportError, OSError, RuntimeError, TypeError, ValueError) as error:
            raise GenerationError("không nạp được trọng số Qwen3-AWQ đã pin") from error
        self._torch = torch
        self._model = model

    def generate(
        self,
        context: dict,
        *,
        repair_feedback: dict | None = None,
        on_text: Callable[[str], None] | None = None,
    ) -> str:
        """Sinh đúng một JSON claim object; mọi đầu ra khác sẽ được caller abstain."""
        encoded = self._encode_prompt(context, repair_feedback)
        prefix_function = self._structured_prefix(context)
        self._load_model()
        tokenizer = self._tokenizer
        model = self._model
        torch_mod = self._torch
        if tokenizer is None or model is None or torch_mod is None:
            raise GenerationError("mô hình Qwen3-AWQ chưa được nạp đầy đủ")
        try:
            stream_options = {}
            if on_text is not None:
                from transformers import TextStreamer

                class CallbackStreamer(TextStreamer):
                    def on_finalized_text(self, text: str, stream_end: bool = False):
                        if text:
                            on_text(text)

                stream_options["streamer"] = CallbackStreamer(
                    tokenizer, skip_prompt=True, skip_special_tokens=True
                )
            input_device = model.get_input_embeddings().weight.device
            encoded = {key: value.to(input_device) for key, value in encoded.items()}
            with (
                torch_mod.random.fork_rng(devices=list(range(torch_mod.cuda.device_count()))),
                torch_mod.inference_mode(),
            ):
                torch_mod.manual_seed(_SAMPLING_SEED)
                generated = model.generate(
                    **encoded,
                    **stream_options,
                    max_new_tokens=self.max_new_tokens,
                    **_SAMPLING_PARAMETERS,
                    repetition_penalty=_REPETITION_PENALTY,
                    use_cache=True,
                    prefix_allowed_tokens_fn=prefix_function,
                    pad_token_id=tokenizer.pad_token_id
                    if tokenizer.pad_token_id is not None
                    else tokenizer.eos_token_id,
                )
        except (RuntimeError, TypeError, ValueError, AttributeError) as error:
            raise GenerationError("lỗi khi chạy Qwen3-AWQ") from error
        prompt_length = int(encoded["input_ids"].shape[-1])
        if generated.ndim != 2 or generated.shape[0] != 1 or generated.shape[1] <= prompt_length:
            raise GenerationError("Qwen không trả token sinh hợp lệ")
        output = tokenizer.decode(generated[0, prompt_length:], skip_special_tokens=True).strip()
        output_tokens = int(generated.shape[1] - prompt_length)
        eos = getattr(model.generation_config, "eos_token_id", None)
        eos_ids = eos if isinstance(eos, (list, tuple)) else [eos]
        ended = int(generated[0, -1]) in eos_ids
        limited = output_tokens >= self.max_new_tokens and not ended
        _debug_event(
            "GENERATION_FINISH",
            generated_tokens=output_tokens,
            max_new_tokens=self.max_new_tokens,
            finish_reason="TOKEN_LIMIT" if limited else "EOS" if ended else "STOP",
        )
        if limited:
            try:
                _decode_generator_json(output)
            except InvalidGeneratorJSON as error:
                raise OutputTruncatedError(output) from error
        return output

    def _structured_prefix(self, context: dict):
        """Dùng parser chuẩn để lọc token, không tự vá JSON hoặc bỏ qua verifier."""
        try:
            import llguidance
            import numpy as np
            from llguidance.hf import from_tokenizer

            if self._format_tokenizer_data is None:
                if self._tokenizer is None or self._config is None:
                    raise GenerationError("tokenizer/config Qwen chưa được nạp")
                self._format_tokenizer_data = from_tokenizer(
                    self._tokenizer, n_vocab=self._config.vocab_size
                )
            grammar = llguidance.LLMatcher.grammar_from_json_schema(
                generator_output_schema(context),
                defaults={"whitespace_flexible": True},
            )
            matcher = llguidance.LLMatcher(
                self._format_tokenizer_data,
                grammar,
                limits=llguidance.LLParserLimits(verbose_errors=False),
            )
            if matcher.is_error():
                raise ValueError("schema không được decoder hỗ trợ")
            consumed = None

            def prefix(batch_id, input_ids):
                nonlocal consumed
                if batch_id != 0 or input_ids.ndim != 1:
                    raise GenerationError("decoder chỉ nhận một chuỗi sinh")
                length = len(input_ids)
                if consumed is None:
                    consumed = length
                if length < consumed or not matcher.consume_tokens(input_ids[consumed:].tolist()):
                    raise GenerationError("chuỗi token không khớp grammar generator")
                consumed = length
                allowed = np.frombuffer(matcher.compute_logit_bias(), dtype=np.uint8).nonzero()[0]
                if matcher.is_error() or not len(allowed):
                    raise GenerationError("decoder không còn token hợp lệ")
                return allowed.tolist()

            return prefix
        except (ImportError, RuntimeError, TypeError, ValueError, AttributeError) as error:
            raise GenerationError("không tạo được ràng buộc JSON cho Qwen") from error


def _should_skip_redundant_repair(
    claims: list[dict],
    verification: dict,
    *,
    min_supported_ratio: float = 0.75,
) -> bool:
    """Chính sách chế độ Flash: bỏ vòng REPAIR tốn ~20s nếu lượt 1 đã sạch (0 CONTRADICTED, >=75% SUPPORTED, đủ mọi ý)."""
    if not claims or not isinstance(verification, dict):
        return False
    rows = verification.get("claims")
    if not isinstance(rows, list) or not rows:
        return False
    verdicts_by_id: dict[str, str] = {}
    for row in rows:
        if not isinstance(row, dict):
            continue
        verdict = str(row.get("verdict") or "")
        if verdict == "CONTRADICTED":
            return False
        for ev in row.get("evidence_verdicts") or []:
            if isinstance(ev, dict) and str(ev.get("label") or "").casefold() == "contradiction":
                return False
        cid = row.get("claim_id")
        if isinstance(cid, str):
            verdicts_by_id[cid] = verdict

    kept: list[dict] = []
    kept_ids: set[str] = set()
    for claim in claims:
        cid = claim.get("claim_id")
        if not isinstance(cid, str) or verdicts_by_id.get(cid) != "SUPPORTED":
            continue
        deps = claim.get("depends_on") or []
        if all(dep in kept_ids for dep in deps):
            kept.append(claim)
            kept_ids.add(cid)

    if not kept or (len(kept) / len(claims)) < min_supported_ratio:
        return False
    all_issues = {iid for claim in claims for iid in (claim.get("issue_ids") or [])}
    kept_issues = {iid for claim in kept for iid in (claim.get("issue_ids") or [])}
    return kept_issues >= all_issues


class QAPipeline:
    """Dùng chung generator; chỉ C1/P1 kiểm nội dung và repair."""

    def __init__(
        self,
        retriever,
        *,
        system: str,
        generator=None,
        semantic_verifier=None,
        evidence_token_budget: int = 4096,
    ):
        if system not in {"B0", "C1", "P1"}:
            raise ValueError("system phải là B0, C1 hoặc P1")
        if type(evidence_token_budget) is not int or evidence_token_budget <= 0:
            raise ValueError("evidence_token_budget phải là số nguyên dương")
        self.retriever = retriever
        self.system = system
        self.generator = generator or Qwen3AWQGenerator()
        self.semantic_verifier = semantic_verifier or TransformersNLI() if system != "B0" else None
        self.evidence_token_budget = evidence_token_budget

    def answer(self, question: str, **query_options) -> dict:
        """Chạy retrieval full rồi sinh câu trả lời hoặc trả trạng thái làm rõ/abstain."""
        return self.run(question, **query_options)["response"]

    def run(
        self,
        question: str,
        *,
        on_event: Callable[[dict], None] | None = None,
        generator_override=None,
        skip_repair_if_mostly_supported: bool = False,
        **query_options,
    ) -> dict:
        """Gắn ID cho trace backend; giữ nguyên response khi bật hoặc tắt debug."""
        if not _DEBUG_LOGGER.isEnabledFor(logging.DEBUG):
            return self._run(
                question,
                query_options,
                on_event,
                generator_override,
                skip_repair_if_mostly_supported=skip_repair_if_mostly_supported,
            )
        token = _DEBUG_REQUEST.set({"request_id": uuid4().hex, "system": self.system})
        started = perf_counter()
        _debug_event("REQUEST", question=question, query_options=query_options)
        try:
            result = self._run(
                question,
                query_options,
                on_event,
                generator_override,
                skip_repair_if_mostly_supported=skip_repair_if_mostly_supported,
            )
            _debug_event(
                "RESPONSE",
                response=result["response"],
                trace=result["trace"],
                elapsed_seconds=perf_counter() - started,
            )
            return result
        except Exception as error:
            _debug_event("ERROR", error_type=type(error).__name__, error=str(error))
            raise
        finally:
            _DEBUG_REQUEST.reset(token)

    def _run(
        self,
        question: str,
        query_options: dict,
        on_event=None,
        generator_override=None,
        *,
        skip_repair_if_mostly_supported: bool = False,
    ) -> dict:
        from labor_law_rag.retrieval.query_compiler import progress_scope

        active_generator = generator_override or self.generator

        emit = on_event or (lambda _event: None)
        emit({"stage": "RETRIEVAL"})
        _debug_event("RETRIEVAL_START")
        with progress_scope(on_event):
            retrieval_result = self._retrieve(question, query_options)
        _debug_event(
            "RETRIEVAL_FINISHED",
            status=retrieval_result.get("status"),
            reason_code=retrieval_result.get("reason_code"),
            end_stage=retrieval_result.get("end_stage"),
            completed_stages=retrieval_result.get("stages"),
            timings=retrieval_result.get("stage_timings_seconds"),
            models=retrieval_result.get("models"),
            index_input_hashes=retrieval_result.get("index_input_hashes"),
            diagnostics=retrieval_result.get("diagnostics"),
        )
        _debug_event("QUERY_PLAN", query_plan=retrieval_result.get("query_plan"))
        if self.system == "B0":
            _debug_event("ELIGIBILITY", status="NOT_EVALUATED_BY_B0")
        elif retrieval_result.get("eligibility") is not None:
            _debug_event(
                "ELIGIBILITY",
                eligibility=retrieval_result["eligibility"],
                applicability=retrieval_result.get("applicability"),
            )
        if "channels" in retrieval_result:
            _debug_event("CHANNELS", channels=retrieval_result["channels"])
        if "fused_candidates" in retrieval_result:
            _debug_event("RRF", candidates=retrieval_result["fused_candidates"])
        if self.system == "B0":
            _debug_event("GRAPH_EXPANSION", status="NOT_USED_BY_B0")
        packet = retrieval_result.get("evidence_packet")
        packet = packet if isinstance(packet, dict) else {}
        if self.system != "B0" and packet.get("issue_packets") is not None:
            _debug_event(
                "GRAPH_EXPANSION",
                binding=retrieval_result.get("graph_binding"),
                issue_packets=packet["issue_packets"],
            )
        if "reranked_candidates" in retrieval_result:
            _debug_event(
                "RERANKER",
                candidates=retrieval_result["reranked_candidates"],
                window_count=retrieval_result.get("reranked_window_count"),
            )
        if "selection" in retrieval_result or "context" in retrieval_result:
            _debug_event(
                "EVIDENCE_SELECTION",
                selection=retrieval_result.get("selection", retrieval_result.get("context")),
            )
        trace = {
            "contract": "proposal-output-v2",
            "system": self.system,
            "retrieval_status": retrieval_result.get("status"),
            "generator_model": getattr(active_generator, "model_info", None),
            "generator_output_received": False,
            "verification": None,
        }
        if self.system == "B0":
            trace["verification_scope"] = {
                "semantic_support": "NOT_EVALUATED_BY_B0",
                "temporal_eligibility": "NOT_EVALUATED_BY_B0",
            }
        retrieval_status = retrieval_result.get("status")
        query_plan = retrieval_result.get("query_plan")
        if isinstance(query_plan, dict) and query_plan.get("out_of_scope_parts"):
            trace["out_of_scope_parts"] = list(query_plan["out_of_scope_parts"])
        legal_as_of = _output_legal_as_of(None, query_plan)
        if retrieval_status in _TERMINAL_STATUSES:
            response = _empty_response(
                retrieval_status, legal_as_of, retrieval_result.get("reason_code")
            )
            return {"response": response, "trace": trace}

        emit({"stage": "CONTEXT"})
        try:
            if self.system == "B0":
                context, audit_packet = build_b0_context(retrieval_result, self.retriever)
            else:
                context = retrieval_result.get("generator_context")
                audit_packet = retrieval_result.get("evidence_packet")
                if not isinstance(audit_packet, dict) or audit_packet.get(
                    "query_plan"
                ) != retrieval_result.get("query_plan"):
                    raise VerificationError("C1 evidence packet khác QueryPlan retrieval")
        except (CitationError, VerificationError, TypeError, ValueError):
            response = _empty_response(
                "INSUFFICIENT_EVIDENCE", legal_as_of, "INVALID_EVIDENCE_PACKET"
            )
            return {"response": response, "trace": trace}

        packet_status = _packet_status(audit_packet)
        if packet_status not in {"READY", "GENERATOR_READY"}:
            selection = audit_packet.get("selection", {})
            reason = (
                audit_packet.get("reason_code")
                or (selection.get("reason_code") if isinstance(selection, dict) else None)
                or "INSUFFICIENT_EVIDENCE"
            )
            response = _empty_response("INSUFFICIENT_EVIDENCE", legal_as_of, reason)
            return {"response": response, "trace": trace}

        try:
            if not isinstance(context, dict):
                raise GeneratorContextError("GeneratorContext phải là object")
            context = validate_generator_context(context)
            validate_bound_context(context, audit_packet)
        except (GeneratorContextError, VerificationError, TypeError, ValueError):
            response = _empty_response(
                "INSUFFICIENT_EVIDENCE", legal_as_of, "INVALID_EVIDENCE_PACKET"
            )
            return {"response": response, "trace": trace}
        _debug_event("GENERATOR_CONTEXT", context=context, evidence_packet=audit_packet)
        try:
            body_tokens = active_generator.count_evidence_tokens(context)
        except (AttributeError, GenerationError, GeneratorContextError, TypeError, ValueError):
            response = _empty_response(
                "INSUFFICIENT_EVIDENCE", legal_as_of, "TOKENIZER_UNAVAILABLE"
            )
            return {"response": response, "trace": trace}
        trace["evidence_body_tokens"] = body_tokens
        _debug_event(
            "CONTEXT_BUDGET",
            evidence_body_tokens=body_tokens,
            token_budget=self.evidence_token_budget,
        )
        if body_tokens > self.evidence_token_budget:
            response = _empty_response(
                "INSUFFICIENT_EVIDENCE", legal_as_of, "EVIDENCE_CONTEXT_BUDGET_EXCEEDED"
            )
            return {"response": response, "trace": trace}

        if on_event is not None:
            doc_labels = _context_document_labels(context)
            evidence_count = len(context.get("evidence", []))
            emit(
                {
                    "stage": "CONTEXT",
                    "substage": "EVIDENCE_SELECTED",
                    "detail": (
                        f"Đã tìm thấy {evidence_count} căn cứ liên quan"
                        if not doc_labels
                        else f"Đã chọn {evidence_count} căn cứ pháp luật liên quan"
                    ),
                    "meta": {
                        "evidence_count": evidence_count,
                        "documents": doc_labels[:4],
                    },
                }
            )

        feedback = None
        previous_output = None
        failure_reason = "UNSUPPORTED_CLAIM"
        trace["generation_attempts"] = []
        claims = []
        model_info = trace["generator_model"]
        answer_layer = (
            isinstance(model_info, dict) and model_info.get("output_format") == ANSWER_LAYER_FORMAT
        )
        segment_selection: dict[str, Any] | None = None
        fallback_segment_ids = None
        reported_coverage: str | None = None
        original_claim_texts: dict[str, str] = {}
        verification: dict[str, Any] | None = None
        for attempt in range(1 if self.system == "B0" else 2):
            stage_name = "REPAIR" if attempt else "GENERATION"
            emit({"stage": stage_name})
            draft_output, previous_draft = "", ""
            last_selected_segments = 0

            def stream_text(text, *, _stage=stage_name):
                nonlocal draft_output, previous_draft, last_selected_segments
                draft_output += text
                draft = _draft_answer(draft_output)
                if draft != previous_draft:
                    emit({"draft": draft})
                    previous_draft = draft
                elif answer_layer and not previous_draft:
                    selected = _count_selected_segments(draft_output)
                    if selected > last_selected_segments:
                        last_selected_segments = selected
                        emit(
                            {
                                "stage": _stage,
                                "substage": "SELECTING_SEGMENTS",
                                "detail": f"Đang chọn lọc {selected} đoạn quy định trọng tâm…",
                                "meta": {"selected_segments": selected},
                            }
                        )

            _debug_event("GENERATION_START", attempt=attempt + 1, repair_feedback=feedback)
            if attempt:
                logging.getLogger(__name__).warning(
                    "Repair claim %s đúng một lần bằng cùng evidence", self.system
                )
            try:
                generation_options = {}
                if feedback is not None:
                    generation_options["repair_feedback"] = feedback
                if on_event is not None:
                    generation_options["on_text"] = stream_text
                with progress_scope(on_event):
                    raw_output = active_generator.generate(context, **generation_options)
            except PromptBudgetError:
                response = _empty_response(
                    "INSUFFICIENT_EVIDENCE", legal_as_of, "PROMPT_BUDGET_EXCEEDED"
                )
                return {"response": response, "trace": trace}
            except OutputTruncatedError as error:
                trace["generator_output_received"] = True
                _debug_event("MODEL_OUTPUT", attempt=attempt + 1, raw_output=error.output)
                recovered = (
                    recover_truncated_answer_json(error.output)
                    if answer_layer and self.system != "B0"
                    else None
                )
                if recovered is not None:
                    raw_output = json.dumps(recovered, ensure_ascii=False)
                else:
                    trace["generation_attempts"].append(
                        {"reason_code": "GENERATOR_OUTPUT_TRUNCATED", "raw_output": error.output}
                    )
                    feedback = {"validation_error": str(error), "previous_output": error.output}
                    previous_output = error.output
                    failure_reason = "GENERATOR_OUTPUT_TRUNCATED"
                    continue
            except GenerationError as error:
                _debug_event(
                    "GENERATION_ERROR",
                    attempt=attempt + 1,
                    error_type=type(error).__name__,
                    cause_type=type(error.__cause__).__name__ if error.__cause__ else None,
                )
                response = _empty_response(
                    "INSUFFICIENT_EVIDENCE", legal_as_of, "GENERATOR_UNAVAILABLE"
                )
                return {"response": response, "trace": trace}
            trace["generator_output_received"] = True
            _debug_event("MODEL_OUTPUT", attempt=attempt + 1, raw_output=raw_output)
            if attempt and raw_output == previous_output:
                trace["generation_attempts"].append(
                    {
                        "repair_unchanged": True,
                        "reason_code": failure_reason,
                        "coverage": trace["generation_attempts"][-1].get("coverage"),
                    }
                )
                _debug_event("REPAIR_UNCHANGED", reason_code=failure_reason)
                break
            previous_output = raw_output
            emit({"stage": "VERIFICATION"})
            reported_coverage = None
            try:
                model_info = trace["generator_model"]
                parsed_output = _parse_generator_output(
                    raw_output,
                    context=context,
                    expected_format=(
                        model_info.get("output_format") if isinstance(model_info, dict) else None
                    ),
                )
                reported_coverage = parsed_output.get("coverage")
                claims = parsed_output["claims"]
                if claims and audit_packet.get("missing_issue_ids"):
                    reported_coverage = "PARTIAL"
                segment_selection = parsed_output.get("segments")
                if segment_selection and segment_selection["relevant"]:
                    fallback_segment_ids = list(
                        segment_selection.get("fallback_order") or segment_selection["relevant"]
                    )
                if not claims:
                    trace["generation_attempts"].append(
                        {
                            "claims": [],
                            "coverage": reported_coverage,
                            "abstain_reason_code": "INSUFFICIENT_EVIDENCE",
                            "raw_output": raw_output,
                        }
                    )
                    _debug_event("GENERATOR_ABSTENTION", attempt=attempt + 1)
                    response = _empty_response(
                        "INSUFFICIENT_EVIDENCE", legal_as_of, "INSUFFICIENT_EVIDENCE"
                    )
                    if reported_coverage is not None:
                        response["coverage"] = reported_coverage
                    return {"response": response, "trace": trace}
                original_claim_texts = {
                    row["claim_id"]: row["text"]
                    for row in claims
                    if isinstance(row, dict)
                    and isinstance(row.get("claim_id"), str)
                    and isinstance(row.get("text"), str)
                }
                claims = validate_claims(
                    claims,
                    context,
                    coverage=reported_coverage,
                    evidence_nodes=(
                        audit_packet.get("evidence_nodes", audit_packet.get("selected_evidence"))
                        if self.system in {"C1", "P1"}
                        else None
                    ),
                )
                if all(claim["claim_type"] == "QUOTE" for claim in claims):
                    _debug_event(
                        "SOURCE_QUOTATIONS",
                        coverage=reported_coverage,
                        claims=claims,
                        quoted_characters=sum(len(claim["text"]) for claim in claims),
                    )
            except VerificationError as error:
                salvaged_ok = False
                salvaged_error_note = str(error)
                if answer_layer and self.system != "B0":
                    raw_parsed = None
                    try:
                        raw_parsed = _decode_generator_json(
                            raw_output, allow_trailing_brackets=True
                        )
                    except InvalidGeneratorJSON:
                        raw_parsed = recover_truncated_answer_json(raw_output)
                    salvaged = (
                        salvage_answer_output(raw_parsed, context)
                        if isinstance(raw_parsed, dict)
                        else None
                    )
                    if salvaged is not None:
                        evidence_nodes = audit_packet.get(
                            "evidence_nodes", audit_packet.get("selected_evidence")
                        )
                        cand_claims = list(salvaged["claims"])
                        cand_coverage = salvaged["coverage"]
                        if cand_claims and audit_packet.get("missing_issue_ids"):
                            cand_coverage = "PARTIAL"
                        # Thử kiểm lại; nếu riêng 1 issue trượt coverage/HISTORY thì bỏ riêng issue đó, giữ các issue hợp lệ.
                        for _ in range(max(1, len(context.get("issues") or []))):
                            if not cand_claims:
                                break
                            try:
                                cand_claims = validate_claims(
                                    cand_claims,
                                    context,
                                    coverage=cand_coverage,
                                    evidence_nodes=evidence_nodes,
                                )
                                salvaged_ok = True
                                break
                            except VerificationError as sub_err:
                                err_text = str(sub_err)
                                bad_issue = next(
                                    (
                                        issue["issue_id"]
                                        for issue in context.get("issues") or []
                                        if issue["issue_id"] in err_text
                                    ),
                                    None,
                                )
                                if bad_issue is None:
                                    break
                                cand_claims = [
                                    c for c in cand_claims if bad_issue not in c["issue_ids"]
                                ]
                                cand_coverage = "PARTIAL"
                        if salvaged_ok:
                            claims = cand_claims
                            reported_coverage = cand_coverage
                            segment_selection = salvaged["segments"]
                            if segment_selection and segment_selection["relevant"]:
                                fallback_segment_ids = list(
                                    segment_selection.get("fallback_order")
                                    or segment_selection["relevant"]
                                )
                            original_claim_texts = {row["claim_id"]: row["text"] for row in claims}
                if not salvaged_ok:
                    claims = []
                    failure_reason = (
                        "INVALID_GENERATOR_JSON"
                        if isinstance(error, InvalidGeneratorJSON)
                        else "INVALID_GENERATOR_CLAIMS"
                    )
                    feedback = {"validation_error": str(error), "previous_output": raw_output}
                    partial_segment_ids = getattr(error, "relevant_segment_ids", None)
                    if answer_layer and partial_segment_ids:
                        fallback_segment_ids = list(partial_segment_ids)
                    trace["generation_attempts"].append(
                        {
                            "reason_code": failure_reason,
                            "claim_validation_error": str(error),
                            "raw_output": raw_output,
                            "coverage": reported_coverage,
                            **(
                                {"partial_segment_ids": list(partial_segment_ids)}
                                if answer_layer and partial_segment_ids
                                else {}
                            ),
                        }
                    )
                    _debug_event("CLAIM_VALIDATION", attempt=attempt + 1, error=str(error))
                    continue
                _debug_event(
                    "CLAIM_SALVAGED",
                    attempt=attempt + 1,
                    original_error=salvaged_error_note,
                    kept_claims=len(claims),
                )
            attempt_record = {"claims": claims, "coverage": reported_coverage}
            if answer_layer:
                attempt_record["segments"] = segment_selection
            trace["generation_attempts"].append(attempt_record)
            if self.system == "B0":
                break
            if on_event is not None:
                emit(
                    {
                        "stage": "VERIFICATION",
                        "substage": "VERIFYING_CLAIMS",
                        "detail": f"Đang đối chiếu {len(claims)} nội dung với từng đoạn trích nguồn…",
                        "meta": {"claim_count": len(claims)},
                    }
                )
            try:
                if self.semantic_verifier is None:
                    raise NLIUnavailable("thiếu semantic_verifier cho hệ thống C1/P1")
                verification = verify_claim_support(
                    claims,
                    context,
                    self.semantic_verifier,
                    original_claim_texts=original_claim_texts,
                    premise_overrides=(
                        claim_premises(claims, segment_selection, context)
                        if answer_layer and segment_selection is not None
                        else None
                    ),
                )
            except NLIUnavailable:
                response = _empty_response(
                    "INSUFFICIENT_EVIDENCE", legal_as_of, "SEMANTIC_VERIFICATION_UNAVAILABLE"
                )
                return {"response": response, "trace": trace}
            except VerificationError:
                response = _empty_response(
                    "INSUFFICIENT_EVIDENCE", legal_as_of, "INVALID_EVIDENCE_PACKET"
                )
                return {"response": response, "trace": trace}
            trace["verification"] = verification
            trace["generator_model"] = getattr(self.generator, "model_info", None)
            attempt_record["verification"] = verification
            _debug_event(
                "VERIFICATION", attempt=attempt + 1, claims=claims, verification=verification
            )
            if verification["verdict"] == "PASS":
                break
            if (
                attempt == 0
                and skip_repair_if_mostly_supported
                and answer_layer
                and _should_skip_redundant_repair(claims, verification)
            ):
                _debug_event(
                    "REPAIR_SKIPPED_MOSTLY_SUPPORTED",
                    supported=sum(
                        1 for row in verification["claims"] if row.get("verdict") == "SUPPORTED"
                    ),
                    total=len(verification["claims"]),
                )
                break
            failure_reason = "UNSUPPORTED_CLAIM"
            feedback = {
                **({"previous_output": raw_output} if answer_layer else {}),
                "previous_claims": claims,
                "unsupported_claim_ids": [
                    row["claim_id"]
                    for row in verification["claims"]
                    if row["verdict"] != "SUPPORTED"
                ],
                "verification_policy": verification["policy"],
                "failed_claims": [
                    {
                        "claim_id": row["claim_id"],
                        "unsupported_dependency_ids": row.get("unsupported_dependency_ids", []),
                        "evidence": [
                            _repair_evidence_feedback(evidence)
                            for evidence in row["evidence_verdicts"]
                        ],
                    }
                    for row in verification["claims"]
                    if row["verdict"] != "SUPPORTED"
                ],
            }
        if (
            answer_layer
            and self.system != "B0"
            and claims
            and trace["verification"] is not None
            and trace["verification"]["verdict"] != "PASS"
        ):
            # Giữ lại các câu đã được verifier chứng nhận SUPPORTED (và thỏa phụ thuộc depends_on)
            # thay vì vứt sạch cả câu trả lời chính thức chỉ vì một vài câu không qua ngưỡng NLI.
            verdicts_by_id = {
                row["claim_id"]: row["verdict"]
                for row in (trace["verification"].get("claims") or [])
                if isinstance(row, dict) and isinstance(row.get("claim_id"), str)
            }
            kept_ids = {cid for cid, v in verdicts_by_id.items() if v == "SUPPORTED"}
            changed = True
            while changed:
                changed = False
                for claim in claims:
                    cid = claim["claim_id"]
                    if cid in kept_ids and not all(
                        dep in kept_ids for dep in (claim.get("depends_on") or ())
                    ):
                        kept_ids.remove(cid)
                        changed = True
            supported_claims = [claim for claim in claims if claim["claim_id"] in kept_ids]
            if supported_claims:
                dropped_ids = [
                    claim["claim_id"] for claim in claims if claim["claim_id"] not in kept_ids
                ]
                trace["partial_verified_claims"] = {
                    "kept": [claim["claim_id"] for claim in supported_claims],
                    "dropped": dropped_ids,
                }
                claims = supported_claims
                reported_coverage = "PARTIAL"
                trace["verification"] = {
                    **trace["verification"],
                    "verdict": "PASS",
                    "partial_filtered": True,
                    "dropped_claim_ids": dropped_ids,
                    "claims": [
                        row
                        for row in (trace["verification"].get("claims") or [])
                        if row.get("claim_id") in kept_ids
                    ],
                }
        if not claims or (
            self.system != "B0"
            and (trace["verification"] is None or trace["verification"]["verdict"] != "PASS")
        ):
            if answer_layer and fallback_segment_ids:
                return self._excerpt_fallback(
                    fallback_segment_ids, context, query_plan, trace, failure_reason
                )
            response = _empty_response("INSUFFICIENT_EVIDENCE", legal_as_of, failure_reason)
            return {"response": response, "trace": trace}

        used_evidence_set = {item for claim in claims for item in claim["evidence_ids"]}
        used_issue_ids = {item for claim in claims for item in claim["issue_ids"]}
        selected_paths = []
        pending_paths = list(context["evidence_path"])
        while True:
            included = []
            for path in pending_paths:
                if (
                    set(path["issue_ids"]) & used_issue_ids
                    and set(path["evidence_ids"]) & used_evidence_set
                ):
                    selected_paths.append(path)
                    used_evidence_set.update(path["evidence_ids"])
                    included.append(path)
            if not included:
                break
            pending_paths = [path for path in pending_paths if path not in included]
        used_evidence = [
            row["evidence_id"]
            for row in context["evidence"]
            if row["evidence_id"] in used_evidence_set
        ]
        evidence_by_id = {row["evidence_id"]: row for row in context["evidence"]}
        quoted_answer = all(claim["claim_type"] == "QUOTE" for claim in claims)
        layer_excerpts = (
            {
                row["evidence_id"]: row["text"]
                for row in excerpt_evidence(
                    list(
                        dict.fromkeys(
                            item
                            for claim in claims
                            for item in segment_selection["by_claim"][claim["claim_id"]]
                        )
                    ),
                    context,
                )
            }
            if answer_layer and segment_selection is not None
            else {}
        )
        # Tầng trả lời (v2.3, C1 th-09 của replay v2.2): evidence chỉ được thêm qua evidence_path, không câu nào
        # trỏ, từng hiện nguyên văn cả Điều (8.334 ký tự). Nay xếp nó sau các evidence được trỏ (web đánh số "Căn cứ
        # n" theo thứ tự này, `[n]` trong câu trả lời cũng vậy) và chỉ hiện nhãn văn bản, vị trí qua citation.
        citation_only: set[str] = set()
        if answer_layer:
            used_evidence, citation_only = order_layer_evidence(used_evidence, set(layer_excerpts))
        case_application_excerpts = (
            self.system in {"C1", "P1"}
            and quoted_answer
            and (
                (
                    isinstance(query_plan, dict)
                    and query_plan.get("requires_case_application") is True
                )
                or any(issue.get("case_fact_ids") for issue in context["issues"])
            )
        )
        response_coverage = "PARTIAL" if case_application_excerpts else reported_coverage
        if answer_layer:
            answer_text = render_answer(
                claims,
                used_evidence,
                question=context["question"],
                issue_order=[issue["issue_id"] for issue in context["issues"]],
            )
        elif quoted_answer:
            answer_text = render_quote_answer(claims, context)
        else:
            answer_text = "\n\n".join(dict.fromkeys(claim["text"] for claim in claims))
        response = {
            "answer": answer_text,
            **({"answer_kind": "SOURCE_EXCERPTS"} if quoted_answer else {}),
            **({"answer_kind": "GROUNDED_ANSWER"} if answer_layer else {}),
            "evidence": [
                {
                    "evidence_id": item,
                    "text": (
                        ""
                        if item in citation_only
                        else layer_excerpts[item]
                        if item in layer_excerpts
                        else source_quote_text(evidence_by_id[item], context["system"])
                        if quoted_answer
                        else evidence_by_id[item]["text"]
                    ),
                    **({"display": "CITATION_ONLY"} if item in citation_only else {}),
                    **(
                        {"source_window": evidence_by_id[item]["source_window"]}
                        if "source_window" in evidence_by_id[item] and item not in citation_only
                        else {}
                    ),
                    **(
                        {"applicable_segments": evidence_by_id[item]["applicable_segments"]}
                        if quoted_answer and "applicable_segments" in evidence_by_id[item]
                        else {}
                    ),
                }
                for item in used_evidence
            ],
            "citations": render_citations(context, used_evidence),
            "evidence_path": selected_paths,
            **_public_time(_output_legal_as_of(context, query_plan)),
            "status": "PARTIAL" if response_coverage == "PARTIAL" else "ANSWERED",
            **({"coverage": response_coverage} if response_coverage is not None else {}),
            **({"reason_code": "PARTIAL_EVIDENCE"} if response_coverage == "PARTIAL" else {}),
        }
        if self.system == "C1" and not case_application_excerpts:
            receipt = audit_packet.get("eligibility_receipt", audit_packet.get("eligibility"))
            if not isinstance(receipt, dict) or verification is None:
                raise VerificationError("thiếu chứng nhận eligibility hoặc verification cho C1")
            certification = {
                "scope": "QUERY_EVIDENCE",
                "status": "VERIFIED",
                "checked_dimensions": [
                    "source_citation_binding",
                    "query_eligibility",
                    "issue_role_binding",
                    "claim_support",
                ],
                "answer_sufficiency": "NOT_CERTIFIED",
                "query_plan_sha256": receipt["query_plan_sha256"],
                "logical_units_sha256": receipt["logical_units_sha256"],
                "evidence_ids": used_evidence,
                "verification_policy": verification["policy"],
                "nli_pair_count": verification["nli_pair_count"],
                "proof_method_counts": dict(verification["proof_method_counts"]),
                **({"nli_premise": "SEGMENT_EXCERPT"} if answer_layer else {}),
            }
            trace["evidence_certification"] = certification
            response["evidence_certification"] = certification
            _debug_event("EVIDENCE_CERTIFICATION", **certification)
        return {"response": response, "trace": trace}

    def _excerpt_fallback(
        self,
        segment_ids: list[str],
        context: dict,
        query_plan: dict | None,
        trace: dict,
        failure_reason: str,
    ) -> dict:
        """Câu tự viết không qua kiểm: chỉ trả các đoạn model đã chọn, nguyên văn, trạng thái PARTIAL.

        Đoạn được câu trỏ đứng trước; phần trích dừng ở ngân sách ký tự (`fallback_segments`), đoạn bị bỏ được ghi
        trong trace.
        """
        segment_ids, omitted = fallback_segments(segment_ids, context)
        excerpts = excerpt_evidence(segment_ids, context)
        evidence_by_id = {row["evidence_id"]: row for row in context["evidence"]}
        used_evidence = [row["evidence_id"] for row in excerpts]
        used_issue_ids = {
            issue_id
            for item in used_evidence
            for issue_id in evidence_by_id[item].get("issue_ids", [])
        }
        trace["answer_fallback"] = {
            "kind": "SEGMENT_EXCERPTS",
            "reason_code": failure_reason,
            "segment_ids": [item for row in excerpts for item in row["segment_ids"]],
            **({"omitted_segment_ids": omitted} if omitted else {}),
        }
        _debug_event("ANSWER_FALLBACK", **trace["answer_fallback"])
        evidence = []
        for row in excerpts:
            source = evidence_by_id[row["evidence_id"]]
            evidence.append(
                {
                    "evidence_id": row["evidence_id"],
                    "text": row["text"],
                    **(
                        {"source_window": source["source_window"]}
                        if "source_window" in source
                        else {}
                    ),
                    **(
                        {"applicable_segments": source["applicable_segments"]}
                        if "applicable_segments" in source
                        else {}
                    ),
                }
            )
        response = {
            "answer": render_excerpt_answer(excerpts, context),
            "answer_kind": "SOURCE_EXCERPTS",
            "evidence": evidence,
            "citations": render_citations(context, used_evidence),
            "evidence_path": [
                path
                for path in context["evidence_path"]
                if set(path["issue_ids"]) & used_issue_ids
                and set(path["evidence_ids"]) <= set(used_evidence)
            ],
            **_public_time(_output_legal_as_of(context, query_plan)),
            "status": "PARTIAL",
            "coverage": "PARTIAL",
            "reason_code": "ANSWER_NOT_VERIFIED_EXCERPTS_ONLY",
        }
        return {"response": response, "trace": trace}

    def _retrieve(self, question: str, options: dict) -> dict:
        options = dict(options)
        time_context = options.pop("query_time_context", None)
        if self.system == "C1":
            if time_context is not None:
                options["query_time_context"] = time_context
            result = self.retriever.retrieve(question, mode="full", **options)
        else:
            result = self.retriever.retrieve(question, **options)
        if not isinstance(result, dict) or result.get("system") != self.system:
            raise GenerationError("retriever trả system hoặc schema không khớp")
        if self.system == "B0" and time_context is not None:
            from labor_law_rag.retrieval.query_time_context import apply_query_time_context

            # B0 nhận cùng bối cảnh cho prompt; không dùng nó để lọc retrieval.
            result = {
                **result,
                "query_plan": apply_query_time_context(result["query_plan"], time_context),
            }
        return result


def _decode_generator_json(raw_output: str, *, allow_trailing_brackets: bool = False) -> object:
    """Bỏ dấu đóng/một dấu nháy thừa sau JSON hoàn chỉnh, không vá nội dung.

    `allow_trailing_brackets` chỉ bật cho tầng extract_then_answer: replay v2 (`so_sanh_extract_then_answer_v2.md`,
    lỗi 2), Luna trả object hoàn chỉnh kèm `]}` ở cả hai lượt sinh của C1 th-01. Các chế độ khác vẫn từ chối `]`
    như test `test_complete_claim_json_accepts_only_redundant_closing_suffix`.
    """

    def unique_object(pairs):
        value = {}
        for key, item in pairs:
            if key in value:
                raise InvalidGeneratorJSON("generator trả JSON có khóa trùng")
            value[key] = item
        return value

    def reject_nonfinite(_value):
        raise InvalidGeneratorJSON("generator trả hằng số ngoài chuẩn JSON")

    stripped = raw_output.lstrip()
    try:
        parsed, end = json.JSONDecoder(
            object_pairs_hook=unique_object, parse_constant=reject_nonfinite
        ).raw_decode(stripped)
    except json.JSONDecodeError as error:
        raise InvalidGeneratorJSON("generator trả JSON không hợp lệ") from error
    suffix = stripped[end:].strip().removesuffix('"')
    if set(suffix) - set("} \t\r\n" + ("]" if allow_trailing_brackets else "")):
        raise InvalidGeneratorJSON("generator trả nội dung ngoài JSON")
    return parsed


def _parse_generator_output(
    raw_output: object, *, context: dict | None = None, expected_format: str | None = None
) -> dict:
    """Kiểm envelope và phạm vi nguồn; vẫn đọc được artifact cũ chưa có coverage."""
    if not isinstance(raw_output, str):
        raise VerificationError("generator không trả chuỗi JSON")
    parsed = _decode_generator_json(
        raw_output, allow_trailing_brackets=expected_format == ANSWER_LAYER_FORMAT
    )
    segments = None
    if expected_format == ANSWER_LAYER_FORMAT:
        if context is None:
            raise VerificationError("tầng trả lời cần context để đọc ID đoạn")
        try:
            parsed = parse_answer_output(parsed, context)
        except (TypeError, ValueError, KeyError) as error:
            failure = VerificationError(f"đầu ra tầng trả lời không hợp lệ: {error}")
            # Đầu ra hỏng một phần: giữ các đoạn đã chọn hợp lệ để pipeline lùi về đoạn trích nguyên văn.
            failure.relevant_segment_ids = getattr(error, "relevant_segment_ids", None)
            raise failure from error
        segments = parsed.pop("segments")
    if expected_format == "SOURCE_SELECTION_THEN_CORPUS_QUOTATIONS_V1" and (
        not isinstance(parsed, dict) or "sources" not in parsed
    ):
        raise VerificationError("generator chọn nguồn không được trả claim tự viết")
    if isinstance(parsed, dict) and "sources" in parsed:
        if context is None:
            raise VerificationError("lựa chọn nguồn cần context để lấy đúng nội dung")
        try:
            parsed = expand_source_selection(parsed, context)
        except (TypeError, ValueError, KeyError) as error:
            raise VerificationError(f"lựa chọn nguồn không hợp lệ: {error}") from error
    if not isinstance(parsed, dict) or set(parsed) - {"coverage", "claims", "abstain_reason_code"}:
        raise VerificationError("generator trả object ngoài schema")
    abstain_reason = parsed.get("abstain_reason_code")
    if abstain_reason not in (None, "", "INSUFFICIENT_EVIDENCE"):
        raise VerificationError("generator trả abstain_reason_code không hợp lệ")
    claims = parsed.get("claims")
    if not isinstance(claims, list) or ("abstain_reason_code" in parsed and claims):
        raise VerificationError("generator trả claims/abstention sai schema")
    if not claims and abstain_reason != "INSUFFICIENT_EVIDENCE":
        raise VerificationError("generator trả claims rỗng thiếu abstain_reason_code hợp lệ")
    if "coverage" in parsed:
        coverage = parsed["coverage"]
        if not isinstance(coverage, str) or coverage not in {
            "SUFFICIENT",
            "PARTIAL",
            "INSUFFICIENT",
        }:
            raise VerificationError("generator trả coverage không hợp lệ")
        if (coverage == "INSUFFICIENT") != (not claims):
            raise VerificationError("coverage mâu thuẫn claims/abstention")
    if segments is not None:
        parsed["segments"] = segments
    return parsed


def _parse_claims(raw_output: object) -> list[dict]:
    """Giữ API đọc claim cũ; metadata không thay thế kiểm binding hoặc support."""
    return _parse_generator_output(raw_output)["claims"]


def _packet_status(packet: dict) -> object:
    selection = packet.get("selection")
    if isinstance(selection, dict) and selection.get("status") is not None:
        return selection["status"]
    return packet.get("status")


def _output_legal_as_of(context: dict | None, query_plan: dict | None):
    if context and context.get("legal_as_of"):
        return context["legal_as_of"]
    issues = context.get("issues", []) if context else []
    if not issues and isinstance(query_plan, dict):
        issues = query_plan.get("issues", [])
    times = []
    for issue in issues:
        if not isinstance(issue, dict):
            continue
        interval = issue.get("legal_interval")
        if isinstance(interval, dict):
            interval = {key: interval.get(key) for key in ("start", "end")}
        value = {
            "issue_id": issue.get("issue_id"),
            "legal_as_of": issue.get("legal_as_of"),
            "legal_interval": interval,
        }
        if value["legal_as_of"] is not None or value["legal_interval"] is not None:
            times.append(value)
    if not times:
        return query_plan.get("legal_as_of") if isinstance(query_plan, dict) else None
    if len(times) == 1 and times[0]["legal_as_of"] is not None:
        return times[0]["legal_as_of"]
    unique = {
        (row["legal_as_of"], json.dumps(row["legal_interval"], sort_keys=True)) for row in times
    }
    if len(unique) == 1 and times[0]["legal_as_of"] is not None:
        return times[0]["legal_as_of"]
    return times


def _public_time(value) -> dict:
    """Chiếu mốc/khoảng thống nhất; nhiều mốc khác nhau có field issue_times riêng."""
    if not isinstance(value, list):
        return {"legal_as_of": value, "legal_interval": None}
    times = {
        (row["legal_as_of"], json.dumps(row["legal_interval"], sort_keys=True)) for row in value
    }
    if len(times) == 1:
        return {
            "legal_as_of": value[0]["legal_as_of"],
            "legal_interval": value[0]["legal_interval"],
        }
    return {"legal_as_of": None, "legal_interval": None, "issue_times": value}


def _empty_response(status: str, legal_as_of, reason_code: object = None) -> dict:
    result = {
        "answer": "",
        "evidence": [],
        "citations": [],
        "evidence_path": [],
        **_public_time(legal_as_of),
        "status": status,
    }
    if isinstance(reason_code, str):
        result["reason_code"] = reason_code
    if status == "INSUFFICIENT_EVIDENCE":
        result["reason_code"] = (
            reason_code if isinstance(reason_code, str) else "INSUFFICIENT_EVIDENCE"
        )
        if result["reason_code"] in _EXECUTION_FAILURE_REASONS:
            result["status"] = "RUN_FAILURE"
    return result


def _repair_evidence_feedback(evidence: dict) -> dict:
    feedback = {"evidence_id": evidence["evidence_id"]}
    if "proof_kind" in evidence:
        feedback["proof_kind"] = evidence["proof_kind"]
    else:
        feedback["max_entailment"] = max(
            window["scores"]["entailment"] for window in evidence["windows"]
        )
        feedback["max_contradiction"] = max(
            window["scores"]["contradiction"] for window in evidence["windows"]
        )
    return feedback


def main(argv: list[str] | None = None) -> None:
    """Chạy QA đầy đủ từ câu hỏi và các index local đã dựng."""
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("question")
    parser.add_argument("--system", choices=("B0", "C1"), required=True)
    parser.add_argument("--index-dir", type=Path)
    parser.add_argument("--graph-dir", type=Path)
    parser.add_argument("--graph-config", type=Path)
    parser.add_argument("--context-token-budget", type=int, default=4096)
    parser.add_argument("--device")
    parser.add_argument("--verifier-device")
    parser.add_argument("--reranker-max-length", type=int, default=1024)
    parser.add_argument("--reranker-batch-size", type=int, default=4)
    parser.add_argument("--max-new-tokens", type=int, default=1024)
    parser.add_argument("--include-trace", action="store_true")
    parser.add_argument("--legal-as-of")
    parser.add_argument("--legal-interval", nargs=2, metavar=("START", "END"))
    parser.add_argument("--case-facts", type=Path)
    applicability_group = parser.add_mutually_exclusive_group()
    applicability_group.add_argument("--applicability-decisions", type=Path)
    applicability_group.add_argument("--applicability-rules", type=Path)
    args = parser.parse_args(argv)

    def read_json(path: Path | None, label: str):
        if path is None:
            return None
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as error:
            parser.error(f"không đọc được --{label} JSON: {error}")

    case_facts = read_json(args.case_facts, "case-facts")
    decisions = read_json(args.applicability_decisions, "applicability-decisions")
    rules = read_json(args.applicability_rules, "applicability-rules")
    graph_config = read_json(args.graph_config, "graph-config")
    if case_facts is not None and (
        not isinstance(case_facts, list) or any(not isinstance(row, dict) for row in case_facts)
    ):
        parser.error("--case-facts phải là danh sách object JSON")
    if decisions is not None and not isinstance(decisions, dict):
        parser.error("--applicability-decisions phải là object JSON")
    if rules is not None and not isinstance(rules, dict):
        parser.error("--applicability-rules phải là object JSON")
    if args.system == "C1" and args.index_dir is None:
        parser.error("C1 cần --index-dir trỏ tới bộ index đã kiểm chứng")
    if args.system == "C1" and args.graph_dir is None:
        parser.error("C1 full mode cần --graph-dir trỏ tới graph đã kiểm chứng")
    if args.system == "C1" and (args.graph_config is None or graph_config is None):
        parser.error("C1 full mode cần --graph-config trỏ tới object JSON")
    if args.system == "B0" and args.index_dir is None:
        parser.error("B0 cần --index-dir trỏ tới bộ index đã kiểm chứng")
    if graph_config is not None and not isinstance(graph_config, dict):
        parser.error("--graph-config phải là object JSON")
    if args.context_token_budget <= 0 or args.max_new_tokens <= 0:
        parser.error("context-token-budget và max-new-tokens phải là số nguyên dương")

    interval = (
        {"start": args.legal_interval[0], "end": args.legal_interval[1]}
        if args.legal_interval
        else None
    )
    try:
        if args.system == "B0":
            from labor_law_rag.retrieval.b0_pipeline import B0Pipeline

            retriever = B0Pipeline(
                args.index_dir,
                context_token_budget=args.context_token_budget,
                device=args.device,
                reranker_max_length=args.reranker_max_length,
                reranker_batch_size=args.reranker_batch_size,
            )
            options = {
                "legal_as_of": args.legal_as_of,
                "legal_interval": interval,
                "case_facts": case_facts,
            }
        else:
            from labor_law_rag.retrieval.c1_pipeline import C1Pipeline

            retriever = C1Pipeline(
                args.index_dir,
                device=args.device,
                reranker_max_length=args.reranker_max_length,
                reranker_batch_size=args.reranker_batch_size,
                graph_dir=args.graph_dir,
                graph_config=graph_config,
                graph_config_path=args.graph_config,
                context_token_budget=args.context_token_budget,
            )
            options = {
                "legal_as_of": args.legal_as_of,
                "legal_interval": interval,
                "case_facts": case_facts,
                "applicability_decisions": decisions,
                "applicability_rules": rules,
            }
        pipeline = QAPipeline(
            retriever,
            system=args.system,
            generator=Qwen3AWQGenerator(max_new_tokens=args.max_new_tokens),
            semantic_verifier=(
                TransformersNLI(device=args.verifier_device) if args.system != "B0" else None
            ),
            evidence_token_budget=args.context_token_budget,
        )
        result = pipeline.run(args.question, **options)
    except (ImportError, OSError, RuntimeError, TypeError, ValueError, KeyError) as error:
        parser.error(str(error))
    output = result if args.include_trace else result["response"]
    print(json.dumps(output, ensure_ascii=False, sort_keys=True, allow_nan=False))


if __name__ == "__main__":
    main()
