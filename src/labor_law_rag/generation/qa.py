"""Sinh và kiểm chứng câu trả lời từ retrieval result đã đủ evidence."""

from __future__ import annotations

import copy
import json
from pathlib import Path

from labor_law_rag.generation.citations import CitationError, build_b0_context, render_citations
from labor_law_rag.generation.context import (
    GeneratorContextError,
    count_evidence_body_tokens,
    prompt_messages,
    validate_generator_context,
)
from labor_law_rag.generation.verifier import (
    NLIUnavailable,
    TransformersNLI,
    VerificationError,
    validate_bound_context,
    validate_claims,
    verify_claim_support,
)

_QWEN_MODEL = "Qwen/Qwen3-8B-AWQ"
_QWEN_REVISION = "4da05a8edb55c6046cce958586c33b61da07bb79"
_DEFAULT_C1_GRAPH_DIR = Path(
    "artifacts/indexes/expand/2026-09-04/c1/binary-scope-2026-10-01-graph-r3"
)
_CLARIFICATION_STATUSES = {"NEED_TIME_CLARIFICATION", "NEED_CASE_FACT_CLARIFICATION"}
_TERMINAL_STATUSES = _CLARIFICATION_STATUSES | {"INSUFFICIENT_EVIDENCE"}


class GenerationError(RuntimeError):
    """Lỗi nạp hoặc chạy backend sinh đã pin."""


class PromptBudgetError(GenerationError):
    """Prompt và phần sinh vượt giới hạn context của model."""


class Qwen3AWQGenerator:
    """Backend Transformers cho Qwen3-8B-AWQ ở revision cố định."""

    def __init__(self, *, max_new_tokens: int = 1024, device_map: str = "auto"):
        if type(max_new_tokens) is not int or max_new_tokens <= 0:
            raise ValueError("max_new_tokens phải là số nguyên dương")
        if not isinstance(device_map, str) or not device_map.strip():
            raise ValueError("device_map phải là chuỗi không rỗng")
        self.max_new_tokens = max_new_tokens
        self.device_map = device_map
        self._torch = None
        self._tokenizer = None
        self._config = None
        self._model = None

    @property
    def model_info(self) -> dict:
        return {
            "name": _QWEN_MODEL,
            "revision": _QWEN_REVISION,
            "max_new_tokens": self.max_new_tokens,
            "max_position_embeddings": getattr(self._config, "max_position_embeddings", None),
            "attn_implementation": "sdpa",
            "enable_thinking": False,
            "do_sample": False,
            "device_map": self.device_map,
            "tokenizer": {"name": _QWEN_MODEL, "revision": _QWEN_REVISION},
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

    def _encode_prompt(self, context: dict):
        self._load_tokenizer_and_config()
        value = validate_generator_context(context)
        try:
            encoded = self._tokenizer.apply_chat_template(
                prompt_messages(value),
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
        limit = int(self._config.max_position_embeddings)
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
            model.eval()
        except (ImportError, OSError, RuntimeError, TypeError, ValueError) as error:
            raise GenerationError("không nạp được trọng số Qwen3-8B-AWQ đã pin") from error
        self._torch = torch
        self._model = model

    def generate(self, context: dict) -> str:
        """Sinh đúng một JSON claim object; mọi đầu ra khác sẽ được caller abstain."""
        encoded = self._encode_prompt(context)
        self._load_model()
        try:
            input_device = self._model.get_input_embeddings().weight.device
            encoded = {key: value.to(input_device) for key, value in encoded.items()}
            with self._torch.inference_mode():
                generated = self._model.generate(
                    **encoded,
                    max_new_tokens=self.max_new_tokens,
                    do_sample=False,
                    use_cache=True,
                    pad_token_id=self._tokenizer.pad_token_id
                    if self._tokenizer.pad_token_id is not None
                    else self._tokenizer.eos_token_id,
                )
        except (RuntimeError, TypeError, ValueError, AttributeError) as error:
            raise GenerationError("lỗi khi chạy Qwen3-8B-AWQ") from error
        prompt_length = int(encoded["input_ids"].shape[-1])
        if generated.ndim != 2 or generated.shape[0] != 1 or generated.shape[1] <= prompt_length:
            raise GenerationError("Qwen không trả token sinh hợp lệ")
        return self._tokenizer.decode(
            generated[0, prompt_length:], skip_special_tokens=True
        ).strip()


class QAPipeline:
    """Chung một generator/verifier cho B0 và C1, nhận pipeline retrieval đã nạp."""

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
        self.semantic_verifier = semantic_verifier or TransformersNLI()
        self.evidence_token_budget = evidence_token_budget

    def answer(self, question: str, **query_options) -> dict:
        """Chạy retrieval full rồi sinh câu trả lời hoặc trả trạng thái làm rõ/abstain."""
        return self.run(question, **query_options)["response"]

    def run(self, question: str, *, artifact_dir=None, **query_options) -> dict:
        from labor_law_rag.generation.replay import QARecord

        if artifact_dir is not None and Path(artifact_dir).exists():
            raise FileExistsError(f"QA artifact directory already exists: {artifact_dir}")
        record = QARecord(
            self.system,
            self.evidence_token_budget,
            self.generator,
            self.semantic_verifier,
            {"question": question, "query_options": query_options, "input_mode": "LIVE_RETRIEVAL"},
        )
        record.start("RETRIEVAL")
        try:
            retrieval_result = self._retrieve(question, query_options)
        except Exception as error:
            record.finish(error=error)
            if artifact_dir is not None:
                record.save(artifact_dir)
            raise
        return self._run_captured(retrieval_result, record, artifact_dir=artifact_dir)

    def run_from_retrieval(self, retrieval_result: dict, *, artifact_dir=None) -> dict:
        """Use one frozen retrieval result, validating the QA handoff without retrieving again."""
        from labor_law_rag.generation.replay import QARecord

        if artifact_dir is not None and Path(artifact_dir).exists():
            raise FileExistsError(f"QA artifact directory already exists: {artifact_dir}")
        record = QARecord(
            self.system,
            self.evidence_token_budget,
            self.generator,
            self.semantic_verifier,
            {"input_mode": "FROZEN_RETRIEVAL"},
        )
        return self._run_captured(retrieval_result, record, artifact_dir=artifact_dir)

    def _run_captured(self, retrieval_result, record, *, artifact_dir=None):
        from labor_law_rag.generation.replay import RecordingBackend

        record.start("RETRIEVAL")
        record.put("retrieval_result", retrieval_result)
        generator = RecordingBackend(self.generator, record.data["generator_calls"])
        nli = RecordingBackend(self.semantic_verifier, record.data["nli_calls"])
        try:
            if (
                not isinstance(retrieval_result, dict)
                or retrieval_result.get("system") != self.system
            ):
                raise GenerationError("retriever trả system hoặc schema không khớp")
            if self.system == "B0":
                selected = retrieval_result.get("context")
                windows = selected.get("selected_windows", []) if isinstance(selected, dict) else []
                windows = windows if isinstance(windows, list) else []
                unit_ids = {row.get("unit_id") for row in windows if isinstance(row, dict)}
                registry = getattr(self.retriever, "units_by_id", None)
                rows = getattr(self.retriever, "metadata_rows", None)
                record.put(
                    "b0_registry",
                    {
                        "units_by_id": {k: v for k, v in registry.items() if k in unit_ids}
                        if isinstance(registry, dict)
                        else registry,
                        "metadata_rows": [r for r in rows if r.get("unit_id") in unit_ids]
                        if isinstance(rows, list)
                        else rows,
                    },
                )
            result = self._execute(copy.deepcopy(retrieval_result), record, generator, nli)
        except Exception as error:
            record.finish(error=error)
            if artifact_dir is not None:
                record.save(artifact_dir)
            raise
        record.finish(result)
        if artifact_dir is not None:
            result["trace"]["artifact_manifest"] = record.save(artifact_dir)
        return result

    def _execute(self, retrieval_result, record, generator, nli):
        trace = {
            "contract": "proposal-output-v2",
            "system": self.system,
            "retrieval_status": retrieval_result.get("status"),
            "generator_model": generator.model_info,
            "generator_output_received": False,
            "verification": None,
        }
        if self.system == "C1":
            trace.update(trace_schema_version=2, support_policy="c1-support-obligations-v2")
        trace["stage"] = "RETRIEVAL"
        if self.system == "B0":
            trace["verification_scope"] = {
                "semantic_support": "DIAGNOSTIC_ONLY",
                "temporal_eligibility": "NOT_EVALUATED_BY_B0",
            }
        retrieval_status = retrieval_result.get("status")
        query_plan = retrieval_result.get("query_plan")
        legal_as_of = _output_legal_as_of(None, query_plan)
        if retrieval_status in _TERMINAL_STATUSES:
            response = _empty_response(
                retrieval_status, legal_as_of, retrieval_result.get("reason_code")
            )
            return {"response": response, "trace": trace}

        record.start("CONTEXT_BINDING")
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
            record.put("context", context)
            record.put("packet", audit_packet)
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
            trace["stage"] = "CONTEXT_BINDING"
            context = validate_generator_context(context)
            if self.system == "C1" and context.get("schema_version") != 2:
                trace["verification_scope"] = "LEGACY_DIAGNOSTIC"
                trace["replay_status"] = "NOT_REPLAYABLE"
                raise VerificationError("C1 v1 cannot certify ANSWERED")
            validate_bound_context(context, audit_packet)
        except (GeneratorContextError, VerificationError, TypeError, ValueError) as error:
            trace["diagnostic"] = str(error)
            response = _empty_response(
                "INSUFFICIENT_EVIDENCE", legal_as_of, "INVALID_EVIDENCE_PACKET"
            )
            return {"response": response, "trace": trace}
        record.put("prompt", prompt_messages(context))
        record.start("TOKEN_COUNT")
        trace["stage"] = "TOKEN_COUNT"
        try:
            body_tokens = generator.count_evidence_tokens(context)
        except (AttributeError, GenerationError, GeneratorContextError, TypeError, ValueError):
            response = _empty_response(
                "INSUFFICIENT_EVIDENCE", legal_as_of, "TOKENIZER_UNAVAILABLE"
            )
            return {"response": response, "trace": trace}
        trace["evidence_body_tokens"] = body_tokens
        if type(body_tokens) is not int or body_tokens < 0:
            response = _empty_response(
                "INSUFFICIENT_EVIDENCE", legal_as_of, "TOKENIZER_UNAVAILABLE"
            )
            return {"response": response, "trace": trace}
        if body_tokens > self.evidence_token_budget:
            response = _empty_response(
                "INSUFFICIENT_EVIDENCE", legal_as_of, "EVIDENCE_CONTEXT_BUDGET_EXCEEDED"
            )
            return {"response": response, "trace": trace}

        record.start("GENERATION")
        try:
            trace["stage"] = "GENERATION"
            raw_output = generator.generate(context)
        except PromptBudgetError:
            response = _empty_response(
                "INSUFFICIENT_EVIDENCE", legal_as_of, "PROMPT_BUDGET_EXCEEDED"
            )
            return {"response": response, "trace": trace}
        except GenerationError:
            response = _empty_response(
                "INSUFFICIENT_EVIDENCE", legal_as_of, "GENERATOR_UNAVAILABLE"
            )
            return {"response": response, "trace": trace}
        trace["generator_output_received"] = True
        record.put("raw_output", raw_output)
        record.start("CLAIM_BINDING")
        try:
            trace["stage"] = "CLAIM_BINDING"
            support_groups = None
            if context["schema_version"] == 2:
                from labor_law_rag.generation.support import validate_output

                parsed = _parse_output(raw_output)
                record.put("parsed_output", parsed)
                claims, support_groups = validate_output(parsed, context)
                if not claims:
                    raise VerificationError("generator abstained")
            else:
                claims = validate_claims(_parse_claims(raw_output), context)
                record.put("parsed_output", {"claims": claims})
        except VerificationError as error:
            trace["diagnostic"] = str(error)
            response = _empty_response("INSUFFICIENT_EVIDENCE", legal_as_of, "UNSUPPORTED_CLAIM")
            return {"response": response, "trace": trace}
        except (KeyError, TypeError, ValueError) as error:
            trace["stage"] = getattr(error, "stage", trace["stage"])
            trace["diagnostic"] = str(error)
            response = _empty_response("INSUFFICIENT_EVIDENCE", legal_as_of, "UNSUPPORTED_CLAIM")
            return {"response": response, "trace": trace}
        record.put("claims", claims)
        record.put("support_groups", support_groups)
        trace["claims"] = copy.deepcopy(claims)
        trace["support_groups"] = copy.deepcopy(support_groups)
        record.start("SEMANTIC_SUPPORT")
        try:
            trace["stage"] = "SEMANTIC_SUPPORT"
            verification = verify_claim_support(claims, context, nli, support_groups)
        except NLIUnavailable as error:
            trace["diagnostic"] = str(error)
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
        trace["generator_model"] = generator.model_info
        if verification["verdict"] != "PASS":
            if all(c["verdict"] == "SUPPORTED" for c in verification["claims"]):
                trace["stage"] = "ANSWER_COMPLETENESS"
                record.start("ANSWER_COMPLETENESS")
            response = _empty_response("INSUFFICIENT_EVIDENCE", legal_as_of, "UNSUPPORTED_CLAIM")
            return {"response": response, "trace": trace}

        record.start("ANSWER_COMPLETENESS")
        record.start("RESPONSE")
        trace["stage"] = "RESPONSE"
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
        response = {
            "answer": "\n\n".join(claim["text"] for claim in claims),
            "evidence": [
                {"evidence_id": item, "text": evidence_by_id[item]["text"]}
                for item in used_evidence
            ],
            "citations": render_citations(context, used_evidence),
            "evidence_path": selected_paths,
            "legal_as_of": _output_legal_as_of(context, query_plan),
            "status": "ANSWERED",
        }
        if support_groups is not None:
            groups_by_id = {g["group_id"]: g for g in support_groups}
            supporting = {
                e
                for g in verification["support_groups"]
                if g["verdict"] == "SUPPORTED"
                for e in groups_by_id[g["group_id"]]["evidence_ids"]
            }
            declared = {e for c in claims for e in c["evidence_ids"]}
            trace["citation_classifications"] = [
                {
                    "evidence_id": e,
                    "classification": "SUPPORTING"
                    if e in supporting
                    else "CONTEXT"
                    if e in declared
                    else "PROVENANCE",
                }
                for e in used_evidence
            ]
        trace["stage"] = "COMPLETED"
        return {"response": response, "trace": trace}

    def _retrieve(self, question: str, options: dict) -> dict:
        if self.system == "C1":
            result = self.retriever.retrieve(question, mode="full", **options)
        else:
            result = self.retriever.retrieve(question, **options)
        if not isinstance(result, dict) or result.get("system") != self.system:
            raise GenerationError("retriever trả system hoặc schema không khớp")
        return result


def _parse_claims(raw_output: object) -> list[dict]:
    parsed = _parse_output(raw_output)
    if not isinstance(parsed, dict) or set(parsed) - {"claims", "abstain_reason_code"}:
        raise VerificationError("generator trả object ngoài schema")
    abstain_reason = parsed.get("abstain_reason_code")
    if abstain_reason not in (None, "", "INSUFFICIENT_EVIDENCE"):
        raise VerificationError("generator trả abstain_reason_code không hợp lệ")
    claims = parsed.get("claims")
    if not isinstance(claims, list) or (abstain_reason == "INSUFFICIENT_EVIDENCE" and claims):
        raise VerificationError("generator trả claims/abstention sai schema")
    if not claims:
        raise VerificationError("generator abstain hoặc không trả claim")
    return claims


def _parse_output(raw_output: object) -> dict:
    if not isinstance(raw_output, str):
        raise VerificationError("generator không trả chuỗi JSON")
    try:

        def unique_object(pairs):
            result = {}
            for key, value in pairs:
                if key in result:
                    raise VerificationError("duplicate JSON key")
                result[key] = value
            return result

        parsed = json.loads(raw_output, object_pairs_hook=unique_object)
    except json.JSONDecodeError as error:
        raise VerificationError("generator trả JSON không hợp lệ") from error
    if not isinstance(parsed, dict):
        raise VerificationError("generator trả object ngoài schema")
    return parsed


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


def _empty_response(status: str, legal_as_of, reason_code: object = None) -> dict:
    result = {
        "answer": "",
        "evidence": [],
        "citations": [],
        "evidence_path": [],
        "legal_as_of": legal_as_of,
        "status": status,
    }
    if status == "INSUFFICIENT_EVIDENCE":
        result["reason_code"] = (
            reason_code if isinstance(reason_code, str) else "INSUFFICIENT_EVIDENCE"
        )
    return result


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
    parser.add_argument(
        "--artifact-dir", type=Path, help="New directory for immutable QA replay artifacts"
    )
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
    if args.system == "C1" and (args.graph_config is None or graph_config is None):
        parser.error("C1 full mode cần --graph-config trỏ tới object JSON")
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
            from labor_law_rag.retrieval.b0_pipeline import _DEFAULT_INDEX_DIR, B0Pipeline

            retriever = B0Pipeline(
                args.index_dir or _DEFAULT_INDEX_DIR,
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
            from labor_law_rag.retrieval.c1_pipeline import _DEFAULT_INDEX_DIR, C1Pipeline

            retriever = C1Pipeline(
                args.index_dir or _DEFAULT_INDEX_DIR,
                device=args.device,
                reranker_max_length=args.reranker_max_length,
                reranker_batch_size=args.reranker_batch_size,
                graph_dir=args.graph_dir or _DEFAULT_C1_GRAPH_DIR,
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
            semantic_verifier=TransformersNLI(device=args.verifier_device),
            evidence_token_budget=args.context_token_budget,
        )
        result = pipeline.run(args.question, artifact_dir=args.artifact_dir, **options)
    except (ImportError, OSError, RuntimeError, TypeError, ValueError, KeyError) as error:
        parser.error(str(error))
    output = result if args.include_trace else result["response"]
    print(json.dumps(output, ensure_ascii=False, sort_keys=True, allow_nan=False))


if __name__ == "__main__":
    main()
