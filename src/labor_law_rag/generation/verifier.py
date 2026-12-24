"""Kiểm tra liên kết citation và tín hiệu hỗ trợ claim bằng NLI đã pin."""

from __future__ import annotations

import hashlib
import math
import re
import threading
import unicodedata
from dataclasses import dataclass
from datetime import date, timedelta
from itertools import pairwise
from typing import Any

from labor_law_rag.generation.calibration import scaled_scores
from labor_law_rag.generation.context import source_quote_text
from labor_law_rag.temporal.eligibility import query_plan_sha256
from labor_law_rag.temporal.interval_coverage import uncovered_segments

_NLI_MODEL = "MoritzLaurer/mDeBERTa-v3-base-mnli-xnli"
_NLI_REVISION = "8adb042d524ecd5c26d3e3ba0e3fbcf7e2d0864c"
_SHA256 = re.compile(r"^[0-9a-f]{64}$")
_THRESHOLD_POLICY = {
    "policy_id": "MDEBERTA_XNLI_DIAGNOSTIC_V1",
    "entailment_min": 0.70,
    "contradiction_max": 0.20,
    "calibrated": False,
    "purpose": "diagnostic_support_signal",
}


class VerificationError(ValueError):
    """Lỗi khi input không đủ căn cứ provenance hoặc claim không được hỗ trợ."""

    relevant_segment_ids: list[str] | None = None


class NLIUnavailable(RuntimeError):
    """Mô hình NLI không thể nạp hoặc không thể chấm cặp premise-hypothesis."""


@dataclass(frozen=True)
class NLIVerdict:
    label: str
    scores: dict[str, float]
    windows: list[dict]
    coverage: dict


class TransformersNLI:
    """Nạp đúng multilingual NLI đã pin, không rút ngắn evidence để ép chấm."""

    def __init__(self, *, device: str | None = None, calibration_path=None):
        self.device = device
        self.threshold_policy = dict(_THRESHOLD_POLICY)
        self.calibration_sha256 = None
        if calibration_path is not None:
            from labor_law_rag.generation.calibration import load_calibration

            self.threshold_policy, self.calibration_sha256 = load_calibration(calibration_path)
        self._torch: Any = None
        self._tokenizer: Any = None
        self._model: Any = None
        self._label_ids: dict[str, int] | None = None
        self._max_length: int | None = None
        self._lock = threading.Lock()

    @property
    def model_info(self) -> dict:
        return {
            "name": _NLI_MODEL,
            "revision": _NLI_REVISION,
            "dtype": "float32",
            "policy": dict(self.threshold_policy),
            "calibration_sha256": self.calibration_sha256,
        }

    def _load(self) -> None:
        if self._model is not None:
            return
        try:
            import torch
            from transformers import AutoModelForSequenceClassification, AutoTokenizer

            tokenizer = AutoTokenizer.from_pretrained(_NLI_MODEL, revision=_NLI_REVISION)
            model = AutoModelForSequenceClassification.from_pretrained(
                _NLI_MODEL, revision=_NLI_REVISION, torch_dtype=torch.float32
            )
        except (ImportError, OSError, RuntimeError, TypeError, ValueError) as error:
            raise NLIUnavailable("không nạp được mô hình NLI đã pin") from error
        labels = getattr(model.config, "id2label", None)
        if not isinstance(labels, dict):
            raise NLIUnavailable("mô hình NLI thiếu id2label")
        label_ids = {
            str(label).strip().casefold(): int(index)
            for index, label in labels.items()
            if isinstance(label, str) and str(index).isdigit()
        }
        if set(label_ids) != {"entailment", "neutral", "contradiction"}:
            raise NLIUnavailable("id2label của mô hình NLI không khớp 3 nhãn đã yêu cầu")
        loaded_revision = getattr(model.config, "_commit_hash", None)
        if loaded_revision is not None and loaded_revision != _NLI_REVISION:
            raise NLIUnavailable("NLI loader trả revision khác model đã pin")
        limits = [
            value
            for value in (
                getattr(getattr(model, "config", None), "max_position_embeddings", None),
                getattr(tokenizer, "model_max_length", None),
            )
            if type(value) is int and 0 < value < 1_000_000_000
        ]
        if not limits or not getattr(tokenizer, "is_fast", False):
            raise NLIUnavailable("không xác định được giới hạn token của mô hình NLI")
        try:
            model.eval()
            model.float()
            if self.device is not None:
                model.to(self.device)
        except (RuntimeError, TypeError, ValueError) as error:
            raise NLIUnavailable("không thể đặt NLI vào FP32/device đã yêu cầu") from error
        self._torch = torch
        self._tokenizer = tokenizer
        self._model = model
        self._label_ids = label_ids
        self._max_length = min(limits)

    def score(self, premise: str, hypothesis: str, *, context: str = "") -> NLIVerdict:
        if (
            not isinstance(premise, str)
            or not premise.strip()
            or not isinstance(hypothesis, str)
            or not hypothesis.strip()
        ):
            raise NLIUnavailable("NLI nhận premise và hypothesis dạng chuỗi không rỗng")
        if not isinstance(context, str):
            raise NLIUnavailable("NLI context phải là chuỗi")
        with self._lock:
            return self._score_locked(premise, hypothesis, context=context)

    def _score_locked(self, premise: str, hypothesis: str, *, context: str = "") -> NLIVerdict:
        self._load()
        tokenizer = self._tokenizer
        model = self._model
        torch_mod = self._torch
        label_ids = self._label_ids
        max_length = self._max_length
        if (
            tokenizer is None
            or model is None
            or torch_mod is None
            or label_ids is None
            or max_length is None
        ):
            raise NLIUnavailable("mô hình NLI chưa được nạp đầy đủ")
        # Chuẩn hóa Unicode NFC để tránh chữ tiếng Việt tổ hợp NFD (copy từ PDF/Word) làm gãy offset SentencePiece.
        premise = unicodedata.normalize("NFC", premise)
        hypothesis = unicodedata.normalize("NFC", hypothesis)
        context = unicodedata.normalize("NFC", context) if context else ""
        try:
            hypothesis_ids = tokenizer.encode(
                hypothesis, add_special_tokens=False, truncation=False, verbose=False
            )
            context_header = "\n\nTình tiết caller:\n" if context else ""
            context_header_ids = (
                tokenizer.encode(
                    context_header, add_special_tokens=False, truncation=False, verbose=False
                )
                if context_header
                else []
            )
            context_ids = tokenizer.encode(
                context, add_special_tokens=False, truncation=False, verbose=False
            )
            special_count = tokenizer.num_special_tokens_to_add(pair=True)
            evidence_budget = (
                max_length
                - len(hypothesis_ids)
                - len(context_header_ids)
                - len(context_ids)
                - special_count
            )
            # Nếu tình tiết caller quá dài làm ngân sách đọc đoạn trích < 64 token thì rút gọn phần context an toàn.
            if context and evidence_budget < 64:
                max_ctx_tokens = (
                    max_length - len(hypothesis_ids) - len(context_header_ids) - special_count - 64
                )
                if max_ctx_tokens > 16:
                    context = tokenizer.decode(
                        context_ids[:max_ctx_tokens], skip_special_tokens=True
                    ).strip()
                    context_ids = tokenizer.encode(
                        context, add_special_tokens=False, truncation=False, verbose=False
                    )
                else:
                    context = ""
                    context_header_ids = []
                    context_ids = []
                evidence_budget = (
                    max_length
                    - len(hypothesis_ids)
                    - len(context_header_ids)
                    - len(context_ids)
                    - special_count
                )
            if evidence_budget <= 0:
                raise NLIUnavailable("facts/hypothesis tự vượt giới hạn token NLI")
            tokenized_premise = tokenizer(
                premise,
                add_special_tokens=False,
                truncation=False,
                return_offsets_mapping=True,
                verbose=False,
            )
            premise_offsets = tokenized_premise.get("offset_mapping")
            premise_token_ids = tokenized_premise.get("input_ids")
            if (
                not isinstance(premise_offsets, list)
                or not isinstance(premise_token_ids, list)
                or len(premise_offsets) != len(premise_token_ids)
                or not premise_offsets
                or any(
                    not isinstance(offset, (list, tuple))
                    or len(offset) != 2
                    or type(offset[0]) is not int
                    or type(offset[1]) is not int
                    or not 0 <= offset[0] <= offset[1] <= len(premise)
                    for offset in premise_offsets
                )
                or not any(offset[0] < offset[1] for offset in premise_offsets)
            ):
                raise NLIUnavailable("tokenizer không trả offset để phủ toàn evidence")
            overlap = min(64, max(1, evidence_budget // 4))
            token_start = 0
            windows = []
            while token_start < len(premise_token_ids):
                token_end = min(token_start + evidence_budget, len(premise_token_ids))
                char_start = 0
                char_end = 0
                encoded: Any = None
                while token_end > token_start:
                    char_start = premise_offsets[token_start][0]
                    char_end = premise_offsets[token_end - 1][1]
                    window_text = premise[char_start:char_end]
                    full_premise = window_text
                    if context:
                        full_premise += "\n\nTình tiết caller:\n" + context
                    encoded = tokenizer(
                        full_premise,
                        hypothesis,
                        add_special_tokens=True,
                        truncation=False,
                        return_tensors="pt",
                    )
                    if encoded["input_ids"].shape[-1] <= max_length:
                        break
                    token_end -= 1
                if token_end <= token_start or encoded is None:
                    raise NLIUnavailable("một cửa sổ NLI không vừa giới hạn model")
                model_device = next(model.parameters()).device
                encoded = {key: value.to(model_device) for key, value in encoded.items()}
                with torch_mod.inference_mode():
                    logits = model(**encoded).logits[0].float()
                    probabilities = torch_mod.softmax(logits, dim=-1).tolist()
                scores = {label: float(probabilities[index]) for label, index in label_ids.items()}
                if self.threshold_policy.get("temperature", 1.0) != 1.0:
                    scores = scaled_scores(scores, self.threshold_policy["temperature"])
                if (
                    any(
                        not math.isfinite(value) or value < 0.0 or value > 1.0
                        for value in scores.values()
                    )
                    or abs(sum(scores.values()) - 1.0) > 1e-4
                ):
                    raise NLIUnavailable("mô hình NLI trả xác suất không chuẩn hóa")
                windows.append(
                    {
                        "token_start": token_start,
                        "token_end": token_end,
                        "char_start": char_start,
                        "char_end": char_end,
                        "label": max(scores, key=lambda key: scores[key]),
                        "scores": scores,
                    }
                )
                if token_end == len(premise_token_ids):
                    break
                token_start = max(token_start + 1, token_end - overlap)
        except NLIUnavailable:
            raise
        except (RuntimeError, TypeError, ValueError, KeyError, StopIteration) as error:
            raise NLIUnavailable("lỗi khi chạy mô hình NLI") from error
        if windows[0]["token_start"] != 0 or windows[-1]["token_end"] != len(premise_token_ids):
            raise NLIUnavailable("NLI windows không phủ đủ evidence")
        for left, right in pairwise(windows):
            if right["token_start"] >= left["token_end"]:
                raise NLIUnavailable("NLI windows có khoảng trống giữa các đoạn")
        scores = {
            label: sum(window["scores"][label] for window in windows) / len(windows)
            for label in label_ids
        }
        label = max(scores, key=lambda key: scores[key])
        return NLIVerdict(
            label=label,
            scores=scores,
            windows=windows,
            coverage={
                "token_count": len(premise_token_ids),
                "window_count": len(windows),
                "overlap_tokens": overlap,
                "all_tokens_covered": True,
            },
        )


def validate_bound_context(context: dict, audit_packet: dict) -> None:
    """Đối chiếu projection với packet unit/hash/provenance đã qua kiểm tra upstream."""
    if not isinstance(audit_packet, dict) or audit_packet.get("system") != context.get("system"):
        raise VerificationError("system của evidence packet không khớp GeneratorContext")
    if audit_packet.get("generator_context") != context:
        raise VerificationError("GeneratorContext không khớp packet đã kiểm tra")
    if audit_packet.get("status") not in {"READY", "GENERATOR_READY"}:
        raise VerificationError("evidence packet chưa đủ điều kiện sinh câu trả lời")
    nodes = audit_packet.get("evidence_nodes", audit_packet.get("selected_evidence"))
    if not isinstance(nodes, list):
        raise VerificationError("evidence packet thiếu evidence_nodes")
    context_by_id = {row["evidence_id"]: row for row in context["evidence"]}
    nodes_by_id = {}
    for row in nodes:
        if not isinstance(row, dict):
            raise VerificationError("evidence node không phải object")
        evidence_id = row.get("generator_evidence_id", row.get("evidence_id"))
        if not isinstance(evidence_id, str) or not evidence_id:
            raise VerificationError("evidence node thiếu generator_evidence_id")
        nodes_by_id.setdefault(evidence_id, []).append(row)
    if set(nodes_by_id) != set(context_by_id):
        raise VerificationError("unit registry không khớp evidence projection")
    node_issues_by_evidence = {}
    issue_by_id = {issue["issue_id"]: issue for issue in context.get("issues", [])}
    issue_roles_segments = {}
    for evidence_id, evidence in context_by_id.items():
        audit_rows = nodes_by_id[evidence_id]
        if context["system"] in {"C1", "P1"}:
            if any(
                not isinstance(row.get("issue_id"), str)
                or not isinstance(row.get("roles"), list)
                or any(not isinstance(role, str) for role in row["roles"])
                for row in audit_rows
            ):
                raise VerificationError(f"issue/role binding thiếu ở evidence {evidence_id}")
            audit_issues = {row.get("issue_id") for row in audit_rows}
            audit_roles = {role for row in audit_rows for role in row.get("roles", [])}
            if audit_issues != set(evidence.get("issue_ids", [])) or audit_roles != set(
                evidence.get("roles", [])
            ):
                raise VerificationError(f"issue/role binding sai evidence {evidence_id}")
            node_issues_by_evidence[evidence_id] = audit_issues
            source_segments = []
            for node in audit_rows:
                issue_id = node["issue_id"]
                issue = issue_by_id.get(issue_id)
                if issue is None:
                    raise VerificationError(
                        f"evidence {evidence_id} gắn issue không có trong context: {issue_id}"
                    )
                segments = node.get("applicable_segments", [])
                if issue.get("legal_interval") is None:
                    if segments:
                        raise VerificationError(
                            f"point-date evidence {evidence_id} mang applicable_segments"
                        )
                    continue
                if not isinstance(segments, list) or not segments:
                    raise VerificationError(
                        f"HISTORY source evidence {evidence_id} thiếu applicable_segments"
                    )
                normalized = []
                for segment in segments:
                    if not isinstance(segment, dict):
                        raise VerificationError("source applicable_segment không phải object")
                    if set(segment) == {"issue_id", "start_inclusive", "end_exclusive"}:
                        if segment["issue_id"] != issue_id:
                            raise VerificationError(
                                f"applicable_segment của {evidence_id} gắn sai issue"
                            )
                    elif set(segment) != {"start_inclusive", "end_exclusive"}:
                        raise VerificationError("source applicable_segment sai schema")
                    normalized.append(
                        {
                            "issue_id": issue_id,
                            "start_inclusive": segment["start_inclusive"],
                            "end_exclusive": segment["end_exclusive"],
                        }
                    )
                source_segments.extend(normalized)
                for role in node.get("roles", []):
                    issue_roles_segments.setdefault((issue_id, role), []).extend(
                        (segment["start_inclusive"], segment["end_exclusive"])
                        for segment in normalized
                    )
            if not source_segments and "applicable_segments" in evidence:
                raise VerificationError(
                    f"point-date evidence {evidence_id} chiếu HISTORY applicable_segments"
                )
            if source_segments != evidence.get("applicable_segments", []):
                raise VerificationError(
                    f"applicable_segments projection khác source binding của {evidence_id}"
                )
        for node in audit_rows:
            provenance = node.get("provenance")
            citation = node.get("citation")
            content_hash = node.get("content_hash")
            retrieval_text = node.get("retrieval_text")
            source_text = node.get("text_raw", node.get("text"))
            if (
                not isinstance(node.get("unit_id"), str)
                or not node["unit_id"]
                or node.get("source_entity_id")
                != evidence["citation"].get("entity_id", evidence["citation"]["version_id"])
                or (
                    "entity_type" in evidence["citation"]
                    and node.get("source_entity_type") != evidence["citation"]["entity_type"]
                )
                or not isinstance(source_text, str)
                or (
                    evidence["text"] != retrieval_text
                    if context["system"] == "B0"
                    else evidence["text"] not in source_text
                )
                or not isinstance(retrieval_text, str)
                or not isinstance(content_hash, str)
                or not _SHA256.fullmatch(content_hash)
                or hashlib.sha256(retrieval_text.encode("utf-8")).hexdigest() != content_hash
                or not isinstance(provenance, dict)
                or not isinstance(citation, dict)
                or citation != evidence["citation"]
                or node.get("source_window") != evidence.get("source_window")
                or provenance.get("official_source_url") != citation.get("url")
                or not isinstance(provenance.get("artifact_id"), str)
                or not provenance["artifact_id"].strip()
                or not isinstance(provenance.get("artifact_sha256"), str)
                or not _SHA256.fullmatch(provenance["artifact_sha256"])
                or not isinstance(
                    provenance.get("source_locator") or provenance.get("artifact_locator"), str
                )
                or not (provenance.get("source_locator") or provenance.get("artifact_locator"))
            ):
                raise VerificationError(f"source binding không khớp evidence {evidence_id}")
    if context["system"] in {"C1", "P1"}:
        for path in context["evidence_path"]:
            if any(
                not set(path["issue_ids"]) <= node_issues_by_evidence[evidence_id]
                for evidence_id in path["evidence_ids"]
            ):
                raise VerificationError(
                    f"graph path {path['path_id']} không khớp issue-bound units"
                )
        plan = audit_packet.get("query_plan")
        eligibility = audit_packet.get("eligibility_receipt", audit_packet.get("eligibility"))
        if not isinstance(plan, dict) or not isinstance(eligibility, dict):
            raise VerificationError("C1/P1 packet thiếu QueryPlan hoặc eligibility receipt")
        _validate_c1_projection(context, plan)
        if eligibility.get("query_plan_sha256") != query_plan_sha256(plan):
            raise VerificationError("C1/P1 eligibility receipt khác QueryPlan")
        unit_hash = eligibility.get("logical_units_sha256")
        if not isinstance(unit_hash, str) or not _SHA256.fullmatch(unit_hash):
            raise VerificationError("C1/P1 eligibility receipt thiếu logical_units_sha256")
        decisions = eligibility.get("decisions")
        if not isinstance(decisions, list):
            raise VerificationError("C1/P1 eligibility receipt thiếu decisions")
        for row in context["evidence"]:
            matching = {
                (decision.get("issue_id"), decision.get("source_entity_id")): decision.get("status")
                for decision in decisions
                if isinstance(decision, dict)
            }
            if any(
                matching.get(
                    (issue_id, row["citation"].get("entity_id", row["citation"]["version_id"]))
                )
                != "TRUE"
                for issue_id in row.get("issue_ids", [])
            ):
                raise VerificationError(f"evidence {row['evidence_id']} không qua eligibility")
        missing_issues = audit_packet.get("missing_issue_ids")
        if missing_issues is not None:
            covered_issues = set().union(*node_issues_by_evidence.values())
            if (
                not isinstance(missing_issues, list)
                or any(not isinstance(iid, str) for iid in missing_issues)
                or set(missing_issues) != set(issue_by_id) - covered_issues
            ):
                raise VerificationError("missing_issue_ids không khớp evidence đã chọn")
        for issue in context["issues"]:
            interval = issue.get("legal_interval")
            if not isinstance(interval, dict) or issue["issue_id"] in (missing_issues or ()):
                continue
            issue_id = issue["issue_id"]
            try:
                target = (
                    date.fromisoformat(interval["start"]),
                    date.fromisoformat(interval["end"]) + timedelta(days=1),
                )
            except (OverflowError, ValueError) as error:
                raise VerificationError("QueryPlan HISTORY interval sai ngày") from error
            for role in issue["required_evidence_roles"]:
                try:
                    ranges = [
                        (date.fromisoformat(range_start), date.fromisoformat(range_end))
                        for range_start, range_end in issue_roles_segments.get((issue_id, role), [])
                    ]
                except ValueError as error:
                    raise VerificationError("source HISTORY applicable_segment sai ngày") from error
                try:
                    gaps = uncovered_segments(target, ranges)
                except (TypeError, ValueError) as error:
                    raise VerificationError("source HISTORY coverage sai schema") from error
                if gaps:
                    raise VerificationError(
                        f"HISTORY evidence không phủ hết khoảng {issue_id}/{role}"
                    )


def _validate_c1_projection(context: dict, plan: dict) -> None:
    """Đòi projection issue/fact giữ đúng QueryPlan gốc trong packet C1/P1."""
    if context.get("question") != plan.get("question"):
        raise VerificationError("question của GeneratorContext khác QueryPlan gốc")
    if context.get("legal_as_of") != plan.get("legal_as_of"):
        raise VerificationError("legal_as_of của GeneratorContext khác QueryPlan gốc")
    plan_issues = plan.get("issues")
    context_issues = context.get("issues")
    if not isinstance(plan_issues, list) or not isinstance(context_issues, list):
        raise VerificationError("C1/P1 QueryPlan thiếu issues")
    projected_by_id = {row.get("issue_id"): row for row in context_issues}
    if len(projected_by_id) != len(context_issues) or set(projected_by_id) != {
        row.get("issue_id") for row in plan_issues if isinstance(row, dict)
    }:
        raise VerificationError("C1/P1 issue projection thiếu hoặc thừa issue")
    used_facts = set()
    for issue in plan_issues:
        if not isinstance(issue, dict):
            raise VerificationError("QueryPlan issue không phải object")
        issue_id = issue.get("issue_id")
        projection = projected_by_id[issue_id]
        required_roles = issue.get("required_evidence_roles")
        if not isinstance(required_roles, list) or not required_roles:
            required_roles = [issue.get("evidence_role")]
        interval = issue.get("legal_interval")
        projected_interval = (
            {key: interval.get(key) for key in ("start", "end")}
            if isinstance(interval, dict)
            else None
        )
        expected = {
            "text": issue.get("text", plan.get("question")),
            "evidence_role": issue.get("evidence_role"),
            "required_evidence_roles": required_roles,
            "time_basis": issue.get("time_basis"),
            "legal_as_of": issue.get("legal_as_of"),
            "legal_interval": projected_interval,
            "case_fact_ids": issue.get("case_fact_ids", []),
        }
        if any(projection.get(field) != value for field, value in expected.items()):
            raise VerificationError(f"issue projection {issue_id} khác QueryPlan gốc")
        used_facts.update(expected["case_fact_ids"])
    plan_facts = plan.get("case_facts", [])
    context_facts = context.get("case_facts", [])
    expected_facts = []
    for fact in plan_facts:
        if not isinstance(fact, dict):
            raise VerificationError("QueryPlan case_fact không phải object")
        fact_id = fact.get("case_fact_id")
        if fact_id not in used_facts:
            continue
        kind, value = fact.get("type"), fact.get("value")
        expected_facts.append(
            {"fact_id": fact_id, "text": f"{kind}: {value}" if kind else str(value)}
        )
    if context_facts != expected_facts:
        raise VerificationError("case_facts projection khác QueryPlan gốc")


def validate_claims(
    claims: object,
    context: dict,
    *,
    coverage: str | None = None,
    evidence_nodes: object | None = None,
) -> list[dict]:
    """Kiểm claim; C1/P1 nhận evidence_nodes để giữ nguyên cặp issue/role."""
    if not isinstance(claims, list) or not claims:
        raise VerificationError("generator không trả claim")
    evidence_by_id = {row["evidence_id"]: row for row in context["evidence"]}
    fact_by_id = {row["fact_id"]: row for row in context["case_facts"]}
    known_issues = {item["issue_id"] for item in context["issues"]}
    evidence_issue_roles = {}
    ambiguous_evidence_ids = set()
    if evidence_nodes is not None:
        if not isinstance(evidence_nodes, list):
            raise VerificationError("evidence_nodes không phải list")
        for node in evidence_nodes:
            if not isinstance(node, dict):
                raise VerificationError("evidence node không phải object")
            evidence_id = node.get("generator_evidence_id", node.get("evidence_id"))
            issue_id = node.get("issue_id")
            roles = node.get("roles")
            if (
                not isinstance(evidence_id, str)
                or evidence_id not in evidence_by_id
                or not isinstance(issue_id, str)
                or issue_id not in known_issues
                or not isinstance(roles, list)
                or any(not isinstance(role, str) for role in roles)
                or issue_id not in evidence_by_id[evidence_id].get("issue_ids", [])
                or not set(roles) <= set(evidence_by_id[evidence_id].get("roles", []))
            ):
                raise VerificationError("evidence_nodes chứa issue/role binding sai schema")
            evidence_issue_roles.setdefault((evidence_id, issue_id), set()).update(roles)
        for evidence_id, evidence in evidence_by_id.items():
            node_issues = {
                issue_id for bound_id, issue_id in evidence_issue_roles if bound_id == evidence_id
            }
            node_roles = (
                set().union(
                    *(
                        roles
                        for (bound_id, _issue_id), roles in evidence_issue_roles.items()
                        if bound_id == evidence_id
                    )
                )
                if node_issues
                else set()
            )
            if node_issues != set(evidence.get("issue_ids", [])) or node_roles != set(
                evidence.get("roles", [])
            ):
                raise VerificationError(f"issue/role binding sai evidence {evidence_id}")

    def issue_binding(evidence_id: str, issue_id: str) -> tuple[bool, set[str]]:
        if evidence_nodes is None:
            evidence = evidence_by_id[evidence_id]
            bound_issues = set(evidence.get("issue_ids", []))
            if context["system"] in {"C1", "P1"} and len(bound_issues) > 1:
                ambiguous_evidence_ids.add(evidence_id)
            return (
                issue_id in bound_issues,
                set(evidence.get("roles", [])) if issue_id in bound_issues else set(),
            )
        roles = evidence_issue_roles.get((evidence_id, issue_id))
        return roles is not None, roles or set()

    ids = set()
    cleaned = []
    for row in claims:
        required = {
            "claim_id",
            "claim_type",
            "text",
            "evidence_ids",
            "case_fact_ids",
            "issue_ids",
            "depends_on",
        }
        if not isinstance(row, dict) or set(row) != required:
            raise VerificationError("claim sai schema")
        claim_id = row["claim_id"]
        claim_type = row["claim_type"]
        text = row["text"]
        if (
            not isinstance(claim_id, str)
            or not claim_id.strip()
            or claim_id in ids
            or not isinstance(claim_type, str)
            or claim_type not in {"RULE", "APPLICATION", "CONCLUSION", "LIMITATION", "QUOTE"}
            or not isinstance(text, str)
            or not text.strip()
        ):
            raise VerificationError("claim thiếu ID, loại hoặc nội dung hợp lệ")
        evidence_ids = _ids(row["evidence_ids"], f"claim[{claim_id}].evidence_ids")
        fact_ids = _ids(row["case_fact_ids"], f"claim[{claim_id}].case_fact_ids")
        issue_ids = _ids(row["issue_ids"], f"claim[{claim_id}].issue_ids")
        depends_on = _ids(row["depends_on"], f"claim[{claim_id}].depends_on")
        if not evidence_ids or not set(evidence_ids) <= set(evidence_by_id):
            raise VerificationError(f"claim {claim_id} thiếu hoặc bịa evidence ID")
        if not set(fact_ids) <= set(fact_by_id):
            raise VerificationError(f"claim {claim_id} bịa case_fact_id")
        if claim_type == "QUOTE":
            if len(evidence_ids) != 1:
                raise VerificationError(f"QUOTE {claim_id} phải trích đúng một evidence ID")
            if fact_ids or depends_on:
                raise VerificationError(f"QUOTE {claim_id} không được gắn case fact hoặc phụ thuộc")
            if text != source_quote_text(evidence_by_id[evidence_ids[0]], context["system"]):
                raise VerificationError(f"QUOTE {claim_id} không khớp nguyên văn source quote")
        if not set(issue_ids) <= known_issues:
            raise VerificationError(f"claim {claim_id} bịa issue_id")
        if context["system"] == "B0" and issue_ids:
            raise VerificationError(f"B0 claim {claim_id} không được dùng issue structure")
        if context["system"] != "B0" and not issue_ids:
            raise VerificationError(f"C1/P1 claim {claim_id} thiếu issue_ids")
        if context["system"] != "B0" and claim_type == "APPLICATION" and not fact_ids:
            raise VerificationError(f"application {claim_id} thiếu case_fact_id")
        for issue_id in issue_ids:
            if not any(issue_binding(evidence_id, issue_id)[0] for evidence_id in evidence_ids):
                raise VerificationError(f"claim {claim_id} gắn evidence ngoài issue {issue_id}")
        for fact_id in fact_ids:
            fact_issues = {
                issue["issue_id"]
                for issue in context["issues"]
                if fact_id in issue["case_fact_ids"]
            }
            if fact_issues and not (set(issue_ids) & fact_issues):
                raise VerificationError(f"claim {claim_id} dùng fact ngoài issue của nó")
        ids.add(claim_id)
        cleaned.append(
            {
                "claim_id": claim_id,
                "claim_type": claim_type,
                "text": text if claim_type == "QUOTE" else text.strip(),
                "evidence_ids": evidence_ids,
                "case_fact_ids": fact_ids,
                "issue_ids": issue_ids,
                "depends_on": depends_on,
            }
        )
    by_id = {row["claim_id"]: row for row in cleaned}
    if any(
        dependency not in by_id or dependency == claim["claim_id"]
        for claim in cleaned
        for dependency in claim["depends_on"]
    ):
        raise VerificationError("claim có depends_on không tồn tại hoặc tự phụ thuộc")
    rule_issues = {}
    for claim_id in _claim_dependency_order(by_id):
        claim = by_id[claim_id]
        premises = set().union(*(rule_issues[item] for item in claim["depends_on"]))
        if context["system"] != "B0" and claim["claim_type"] == "APPLICATION":
            required_issues = set(claim["issue_ids"])
            if not required_issues <= premises:
                raise VerificationError(f"application {claim_id} thiếu RULE làm tiền đề cho issue")
        rule_issues[claim_id] = premises
        if claim["claim_type"] == "RULE":
            rule_issues[claim_id].update(claim["issue_ids"] or [None])
    if ambiguous_evidence_ids:
        raise VerificationError(
            "C1/P1 evidence gắn nhiều issue cần evidence_nodes để xác nhận role theo issue"
        )
    quote_excerpts = all(claim["claim_type"] == "QUOTE" for claim in cleaned)
    partial_quote_excerpts = coverage == "PARTIAL" and quote_excerpts
    if context["system"] != "B0" and partial_quote_excerpts:
        for claim in cleaned:
            evidence_id = claim["evidence_ids"][0]
            for issue_id in claim["issue_ids"]:
                bound, roles = issue_binding(evidence_id, issue_id)
                if not bound or not roles:
                    raise VerificationError(
                        f"QUOTE {claim['claim_id']} không có evidence role được cấp "
                        f"cho issue {issue_id}"
                    )
    elif context["system"] != "B0":
        for issue in context["issues"]:
            issue_id = issue["issue_id"]
            issue_claims = [claim for claim in cleaned if issue_id in claim["issue_ids"]]
            if not issue_claims:
                if coverage == "PARTIAL":
                    continue
                raise VerificationError(f"claim plan bỏ sót issue {issue_id}")
            required_facts = set(issue["case_fact_ids"])
            used_facts = {item for claim in issue_claims for item in claim["case_fact_ids"]}
            # QUOTE không áp dụng tình tiết, nên không được ép tạo fact binding.
            if not quote_excerpts and not required_facts <= used_facts:
                raise VerificationError(f"claim plan không bind đủ case facts của {issue_id}")
            used_roles = {
                role
                for claim in issue_claims
                for evidence_id in claim["evidence_ids"]
                for bound, roles in [issue_binding(evidence_id, issue_id)]
                if bound
                for role in roles
            }
            if not set(issue["required_evidence_roles"]) <= used_roles:
                raise VerificationError(f"claim plan không dùng đủ evidence roles của {issue_id}")
            interval = issue.get("legal_interval")
            if isinstance(interval, dict):
                try:
                    target = (
                        date.fromisoformat(interval["start"]),
                        date.fromisoformat(interval["end"]) + timedelta(days=1),
                    )
                    for role in issue["required_evidence_roles"]:
                        cited_segments = []
                        for claim in issue_claims:
                            for evidence_id in claim["evidence_ids"]:
                                evidence = evidence_by_id[evidence_id]
                                bound, roles = issue_binding(evidence_id, issue_id)
                                if not bound or role not in roles:
                                    continue
                                cited_segments.extend(
                                    (
                                        date.fromisoformat(segment["start_inclusive"]),
                                        date.fromisoformat(segment["end_exclusive"]),
                                    )
                                    for segment in evidence.get("applicable_segments", [])
                                    if segment.get("issue_id") == issue_id
                                )
                        if uncovered_segments(target, cited_segments):
                            raise VerificationError(
                                f"claim plan không phủ hết HISTORY cited evidence của "
                                f"{issue_id}/{role}"
                            )
                except (KeyError, OverflowError, TypeError, ValueError) as error:
                    if isinstance(error, VerificationError):
                        raise
                    raise VerificationError(
                        f"HISTORY interval hoặc applicable_segments sai schema: {issue_id}"
                    ) from error
    return cleaned


def verify_claim_support(
    claims: list[dict],
    context: dict,
    nli: TransformersNLI,
    *,
    original_claim_texts: dict[str, str] | None = None,
    premise_overrides: dict[str, dict[str, str]] | None = None,
) -> dict:
    """Kiểm tra claim theo policy chung đã bind vào phiên NLI hiện hành.

    `premise_overrides[claim_id][evidence_id]` thay premise NLI bằng đúng đoạn trích claim đó trỏ (tầng
    extract_then_answer); đoạn trích phải là nguyên văn lấy từ chính evidence, do chương trình ghép.
    """
    premise_overrides = premise_overrides or {}
    evidence_by_id = {row["evidence_id"]: row for row in context["evidence"]}
    fact_by_id = {row["fact_id"]: row["text"] for row in context["case_facts"]}
    policy = getattr(nli, "threshold_policy", _THRESHOLD_POLICY)
    original_claim_texts = original_claim_texts or {}
    nli_pair_count = 0
    proof_method_counts = {"SOURCE_TEXT_IDENTITY": 0, "NLI": 0}
    results = []
    for claim in claims:
        if claim["claim_type"] == "QUOTE":
            if len(claim["evidence_ids"]) != 1 or claim["case_fact_ids"] or claim["depends_on"]:
                raise VerificationError(
                    "QUOTE phải có đúng một evidence, không fact hoặc phụ thuộc"
                )
            quote_evidence = evidence_by_id.get(claim["evidence_ids"][0])
            if quote_evidence is None or claim["text"] != source_quote_text(
                quote_evidence, context["system"]
            ):
                raise VerificationError("QUOTE không khớp nguyên văn source quote")
        # Tình tiết do người hỏi kể không được dùng để chứng minh quy tắc pháp luật.
        fact_context = (
            "\n".join(f"{fact_id}: {fact_by_id[fact_id]}" for fact_id in claim["case_fact_ids"])
            if claim["claim_type"] in {"APPLICATION", "CONCLUSION"}
            else ""
        )
        verdicts = []
        for evidence_id in claim["evidence_ids"]:
            evidence = evidence_by_id[evidence_id]
            citation = evidence["citation"]
            citation_details = [
                f"{field}={citation[field]}"
                for field in ("document_number", "title", "locator")
                if citation.get(field)
            ]
            nli_context_parts = [fact_context] if fact_context else []
            if citation_details:
                nli_context_parts.append(
                    f"Corpus citation metadata for {evidence_id} (identity only): "
                    + "; ".join(citation_details)
                )
            relevant_issues = [
                issue_id
                for issue_id in claim.get("issue_ids", [])
                if issue_id in evidence.get("issue_ids", [])
            ]
            if context["system"] == "B0":
                relevant_issues = [None]
            for issue_id in relevant_issues:
                premise = evidence["text"]
                current_nli_context = list(nli_context_parts)
                if issue_id is not None:
                    issue = next(row for row in context["issues"] if row["issue_id"] == issue_id)
                    if issue.get("legal_interval") is not None and claim["claim_type"] != "QUOTE":
                        segments = [
                            {
                                "start_inclusive": segment["start_inclusive"],
                                "end_exclusive": segment["end_exclusive"],
                            }
                            for segment in evidence.get("applicable_segments", [])
                            if segment.get("issue_id") == issue_id
                        ]
                        if not segments:
                            raise VerificationError(
                                f"HISTORY NLI thiếu applicable_segments cho {evidence_id}/{issue_id}"
                            )
                        current_nli_context.append(
                            "\n\nKhoảng áp dụng đã kiểm chứng cho issue "
                            f"{issue_id} (đầu bao gồm, cuối loại trừ): "
                            + ", ".join(
                                f"[{segment['start_inclusive']}, {segment['end_exclusive']})"
                                for segment in segments
                            )
                        )
                source_text = evidence["text"]
                original_claim_text = original_claim_texts.get(claim["claim_id"])
                if claim["claim_type"] == "QUOTE":
                    quote_text = source_quote_text(evidence, context["system"])
                    quote_start = (
                        len(source_text) - len(quote_text)
                        if source_text != quote_text and source_text.endswith(quote_text)
                        else 0
                    )
                    verdicts.append(
                        {
                            "evidence_id": evidence_id,
                            **({"issue_id": issue_id} if issue_id is not None else {}),
                            "proof_kind": "SOURCE_TEXT_IDENTITY",
                            "source_text_sha256": hashlib.sha256(
                                source_text.encode("utf-8")
                            ).hexdigest(),
                            "char_span": {
                                "start": quote_start,
                                "end": quote_start + len(quote_text),
                                "unit": "unicode_codepoints",
                                "anchor": "GeneratorContext.evidence.text",
                            },
                        }
                    )
                    proof_method_counts["SOURCE_TEXT_IDENTITY"] += 1
                    continue
                if (
                    context["system"] in {"C1", "P1"}
                    and claim["claim_type"] == "RULE"
                    and len(claim["evidence_ids"]) == 1
                    and not claim["case_fact_ids"]
                    and isinstance(original_claim_text, str)
                    and original_claim_text == source_text
                    and claim["text"] == original_claim_text.strip()
                ):
                    verdicts.append(
                        {
                            "evidence_id": evidence_id,
                            **({"issue_id": issue_id} if issue_id is not None else {}),
                            "proof_kind": "SOURCE_TEXT_IDENTITY",
                            "source_text_sha256": hashlib.sha256(
                                source_text.encode("utf-8")
                            ).hexdigest(),
                            "char_span": {
                                "start": 0,
                                "end": len(source_text),
                                "unit": "unicode_codepoints",
                                "anchor": "GeneratorContext.evidence.text",
                            },
                        }
                    )
                    proof_method_counts["SOURCE_TEXT_IDENTITY"] += 1
                    continue
                override = premise_overrides.get(claim["claim_id"], {}).get(evidence_id)
                if override is not None:
                    if not isinstance(override, str) or not override.strip():
                        raise VerificationError(f"premise trích của {claim['claim_id']} rỗng")
                    premise = override
                verdict = nli.score(
                    premise, claim["text"], context="\n\n".join(current_nli_context)
                )
                nli_pair_count += 1
                proof_method_counts["NLI"] += 1
                windows = _validated_nli_windows(verdict)
                verdicts.append(
                    {
                        "evidence_id": evidence_id,
                        **({"issue_id": issue_id} if issue_id is not None else {}),
                        # Ghi nguyên văn premise đoạn trích để dựng lại cặp (câu, premise) từ log khi gán
                        # nhãn; chỉ thêm vào trace, không đổi verdict hay feedback cho lượt sửa.
                        **(
                            {
                                "premise_kind": "SEGMENT_EXCERPT",
                                "premise_sha256": hashlib.sha256(
                                    premise.encode("utf-8")
                                ).hexdigest(),
                                "premise_text": premise,
                            }
                            if override is not None
                            else {}
                        ),
                        "label": verdict.label,
                        "scores": verdict.scores,
                        "coverage": verdict.coverage,
                        "windows": windows,
                    }
                )
        supported_issues = {
            row.get("issue_id")
            for row in verdicts
            if row.get("issue_id") is not None
            and (
                row.get("proof_kind") == "SOURCE_TEXT_IDENTITY"
                or any(
                    window["scores"].get("entailment", 0.0) >= policy["entailment_min"]
                    for window in row.get("windows", [])
                )
            )
        }
        support = (
            set(claim.get("issue_ids", [])) <= supported_issues
            if context["system"] != "B0"
            else any(
                row.get("proof_kind") == "SOURCE_TEXT_IDENTITY"
                or window["scores"].get("entailment", 0.0) >= policy["entailment_min"]
                for row in verdicts
                for window in row.get("windows", [{}])
            )
        )
        contradiction = any(
            window["scores"].get("contradiction", 0.0) >= policy["contradiction_max"]
            for row in verdicts
            for window in row.get("windows", [])
        )
        results.append(
            {
                "claim_id": claim["claim_id"],
                "verdict": "SUPPORTED" if support and not contradiction else "UNSUPPORTED",
                "evidence_verdicts": verdicts,
            }
        )
    # Kiểm chứng riêng một câu không đủ nếu tiền đề của câu đó đã bị bác bỏ.
    results_by_id = {row["claim_id"]: row for row in results}
    claims_by_id = {row["claim_id"]: row for row in claims}
    for claim_id in _claim_dependency_order(claims_by_id):
        failed_dependencies = [
            dependency
            for dependency in claims_by_id[claim_id]["depends_on"]
            if results_by_id[dependency]["verdict"] != "SUPPORTED"
        ]
        if failed_dependencies:
            results_by_id[claim_id]["verdict"] = "UNSUPPORTED"
            results_by_id[claim_id]["unsupported_dependency_ids"] = failed_dependencies
    return {
        "verdict": "PASS" if all(row["verdict"] == "SUPPORTED" for row in results) else "FAIL",
        "policy": dict(policy),
        "model": nli.model_info,
        "nli_pair_count": nli_pair_count,
        "proof_method_counts": proof_method_counts,
        "claims": results,
    }


def _validated_nli_windows(verdict: NLIVerdict) -> list[dict]:
    """Fail closed nếu NLI không chứng minh đủ token coverage và score theo từng cửa sổ."""
    coverage = getattr(verdict, "coverage", None)
    windows = getattr(verdict, "windows", None)
    if (
        not isinstance(coverage, dict)
        or coverage.get("all_tokens_covered") is not True
        or type(coverage.get("token_count")) is not int
        or coverage["token_count"] <= 0
        or type(coverage.get("window_count")) is not int
        or not isinstance(windows, list)
        or coverage["window_count"] != len(windows)
        or not windows
    ):
        raise NLIUnavailable("NLI không chứng minh được coverage đầy đủ")
    previous_end = 0
    for index, window in enumerate(windows):
        if not isinstance(window, dict) or not {
            "token_start",
            "token_end",
            "scores",
        } <= set(window):
            raise NLIUnavailable("NLI window thiếu token range hoặc scores")
        start, end = window["token_start"], window["token_end"]
        scores = window["scores"]
        if (
            type(start) is not int
            or type(end) is not int
            or start < 0
            or start >= end
            or end > coverage["token_count"]
            or (index == 0 and start != 0)
            or start > previous_end
            or not isinstance(scores, dict)
            or set(scores) != {"entailment", "neutral", "contradiction"}
            or any(
                not isinstance(value, (int, float))
                or not math.isfinite(value)
                or value < 0.0
                or value > 1.0
                for value in scores.values()
            )
            or abs(sum(scores.values()) - 1.0) > 1e-4
        ):
            raise NLIUnavailable("NLI window sai token coverage hoặc scores")
        previous_end = end
    if previous_end != coverage["token_count"]:
        raise NLIUnavailable("NLI windows không phủ đủ token evidence")
    return windows


def _ids(value: object, field: str) -> list[str]:
    if not isinstance(value, list) or any(
        not isinstance(item, str) or not item.strip() for item in value
    ):
        raise VerificationError(f"{field} phải là list ID dạng chuỗi")
    if len(value) != len(set(value)):
        raise VerificationError(f"{field} có ID trùng")
    return value


def _claim_dependency_order(claims: dict[str, dict]) -> list[str]:
    """Xếp tiền đề trước claim phụ thuộc, đồng thời chặn chu trình."""
    visiting = set()
    visited = set()
    ordered = []

    def visit(claim_id: str) -> None:
        if claim_id in visiting:
            raise VerificationError("claim depends_on có chu trình")
        if claim_id in visited:
            return
        visiting.add(claim_id)
        for dependency in claims[claim_id]["depends_on"]:
            visit(dependency)
        visiting.remove(claim_id)
        visited.add(claim_id)
        ordered.append(claim_id)

    for claim_id in claims:
        visit(claim_id)
    return ordered
