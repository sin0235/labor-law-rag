"""Tạo review tư vấn mù bằng AI mà không thay quyết định của con người."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import re
import tempfile
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlsplit

from labor_law_rag.cross_document.domain_relations import _elements_and_preamble
from labor_law_rag.parsing.source_text import resolve_source_locator
from labor_law_rag.parsing.vbpl import _HtmlText
from labor_law_rag.temporal.manual_double_review import (
    _REVIEW_FIELDS,
    _REVIEWER_FIELDS,
    _case_checksum,
)
from labor_law_rag.temporal.manual_review_master import _load_json, _resolve, _sha256

_CHECK_VALUES = ("PASS", "FAIL", "INSUFFICIENT", "NOT_APPLICABLE")
_CONFIDENCE_VALUES = ("LOW", "MEDIUM", "HIGH")
_COMPARISON_EXCLUDED_FIELDS = {
    "reviewer_slot",
    "review_order",
    *_REVIEWER_FIELDS,
}
_BLIND_FIELDS = (
    "review_case_id",
    "case_checksum",
    "audit_scope",
    "selection_stratum",
    "case_type",
    "priority",
    "reason_code",
    "workflow_action",
    "source_document_number",
    "source_document_title",
    "target_document_number",
    "target_document_title",
    "subject_id",
    "legal_object_type",
    "base_rule_layer",
    "base_rule_subject_type",
    "source_version_id",
    "source_version_content_hash",
    "allowed_decisions",
    "artifact_key",
    "artifact_sha256",
    "official_source_url",
    "artifact_locator",
    "source_span_start",
    "source_span_end",
    "source_span_text",
)
_JSON_EVIDENCE_FIELDS = {
    "target_identity_candidates_json": list,
    "temporal_context_json": dict,
    "counter_evidence_actions_json": list,
    "base_rule_context_json": dict,
}
_HTML_ELEMENT = re.compile(r"html_elements\[(\d+)\]$")
_PDF_LOCATOR = re.compile(r"^pdf\.pages\[\d+\]\.lines\[\d+\]$")
_JSON_SEGMENT = re.compile(r"([^.[\]]+)|\[(\d+)\]")


def _inside_root(root: Path, value: str) -> Path:
    path = _resolve(root, value).resolve()
    try:
        path.relative_to(root)
    except ValueError as error:
        raise ValueError(f"artifact nằm ngoài project root: {value}") from error
    return path


def _json_locator(payload: object, locator: str) -> object:
    if not locator.startswith("$."):
        raise ValueError(f"JSON locator không hợp lệ: {locator}")
    value = payload
    for key, index in _JSON_SEGMENT.findall(locator[2:]):
        if key:
            if not isinstance(value, dict) or key not in value:
                raise ValueError(f"JSON locator không tồn tại: {locator}")
            value = value[key]
        else:
            position = int(index)
            if not isinstance(value, list) or position >= len(value):
                raise ValueError(f"JSON locator không tồn tại: {locator}")
            value = value[position]
    return value


def _source_evidence(path: Path, locator: str) -> object:
    if _PDF_LOCATOR.fullmatch(locator):
        return {"text": resolve_source_locator(path, locator)}
    raw_text = path.read_text(encoding="utf-8")
    if locator == "html.title":
        parser = _HtmlText()
        parser.feed(raw_text)
        parser.close()
        return {"text": "".join(parser.parts).strip()}
    try:
        payload = json.loads(raw_text)
    except json.JSONDecodeError as error:
        raise ValueError(f"artifact không phải JSON cho locator: {locator}") from error
    match = _HTML_ELEMENT.search(locator)
    if match is None:
        return _json_locator(payload, locator)
    content = ((payload.get("data") or {}).get("documentContent") or {}).get("content")
    if not isinstance(content, str) or not content:
        raise ValueError(f"artifact thiếu document content: {locator}")
    elements = {row["index"]: row for row in _elements_and_preamble(content)[0]}
    element = elements.get(int(match.group(1)))
    if element is None:
        raise ValueError(f"HTML element locator không tồn tại: {locator}")
    return {"index": element["index"], "text": element["text"]}


def _load_worksheet(path: Path, expected_sha256: object) -> list[dict]:
    if not isinstance(expected_sha256, str) or _sha256(path) != expected_sha256:
        raise ValueError(f"worksheet checksum không khớp: {path.name}")
    with path.open(encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle)
        if tuple(reader.fieldnames or ()) != _REVIEW_FIELDS:
            raise ValueError(f"worksheet sai schema: {path.name}")
        return list(reader)


def load_blind_cases(
    packet_dir: str | Path, project_root: str | Path = "."
) -> tuple[dict, list[dict]]:
    """Xác minh packet và trả case canonical không chứa quyết định reviewer."""

    root = Path(project_root).resolve()
    packet_path = _inside_root(root, str(packet_dir))
    run_path = packet_path / "run.json"
    run = _load_json(run_path)
    if run.get("status") != "READY_FOR_INDEPENDENT_REVIEW":
        raise ValueError("packet chưa sẵn sàng cho AI advisory review")
    output_sha256 = run.get("output_sha256")
    if not isinstance(output_sha256, dict):
        raise TypeError("packet run thiếu output checksum")
    protocol_path = packet_path / "REVIEW_PROTOCOL.md"
    if _sha256(protocol_path) != output_sha256.get(protocol_path.name):
        raise ValueError("protocol checksum không khớp")

    worksheets = {
        slot: _load_worksheet(
            packet_path / f"reviewer_{slot}.csv",
            output_sha256.get(f"reviewer_{slot}.csv"),
        )
        for slot in ("A", "B")
    }
    expected_count = run.get("counts", {}).get("cases_per_reviewer")
    if any(len(rows) != expected_count for rows in worksheets.values()):
        raise ValueError("worksheet sai số lượng case")
    indexed = {
        slot: {row["review_case_id"]: row for row in rows} for slot, rows in worksheets.items()
    }
    if any(len(indexed[slot]) != len(worksheets[slot]) for slot in indexed):
        raise ValueError("worksheet có review_case_id trùng")
    if set(indexed["A"]) != set(indexed["B"]):
        raise ValueError("hai worksheet không có cùng case set")
    case_ids = sorted(indexed["A"])
    if hashlib.sha256("\n".join(case_ids).encode()).hexdigest() != run.get("case_set_sha256"):
        raise ValueError("case set checksum không khớp")

    master_path = _inside_root(root, str(run.get("master_csv", "")))
    if _sha256(master_path) != run.get("master_sha256"):
        raise ValueError("master review checksum không khớp")
    with master_path.open(encoding="utf-8", newline="") as handle:
        checksum_sources = {row["review_case_id"]: row for row in csv.DictReader(handle)}
    base_rule = run.get("base_rule_review")
    if isinstance(base_rule, dict):
        base_path = _inside_root(root, str(base_rule["path"])) / "base_rule_review_cases.jsonl"
        with base_path.open(encoding="utf-8") as handle:
            for line in handle:
                source = json.loads(line)
                checksum_sources[source["review_case_id"]] = source

    cases = []
    for case_id in case_ids:
        row = indexed["A"][case_id]
        other = indexed["B"][case_id]
        left = {
            field: row.get(field, "")
            for field in _REVIEW_FIELDS
            if field not in _COMPARISON_EXCLUDED_FIELDS
        }
        right = {
            field: other.get(field, "")
            for field in _REVIEW_FIELDS
            if field not in _COMPARISON_EXCLUDED_FIELDS
        }
        if left != right:
            raise ValueError(f"worksheet immutable fields khác nhau: {case_id}")
        checksum_source = checksum_sources.get(case_id)
        if checksum_source is None:
            raise ValueError(f"không tìm thấy nguồn checksum cho case: {case_id}")
        checksum_input = dict(checksum_source)
        for field in (
            "target_identity_candidates_json",
            "temporal_context_json",
            "counter_evidence_actions_json",
            "base_rule_context_json",
        ):
            checksum_input[field] = row.get(field, "")
        if (
            row.get("review_batch_id") != run.get("review_batch_id")
            or row.get("case_checksum") != _case_checksum(checksum_input)
            or row.get("normative_graph_eligible") != "false"
            or row.get("normative_gold_eligible") != "false"
        ):
            raise ValueError(f"case checksum hoặc eligibility không hợp lệ: {case_id}")

        parsed_evidence = {}
        for field, expected_type in _JSON_EVIDENCE_FIELDS.items():
            default = "[]" if expected_type is list else "{}"
            try:
                value = json.loads(row.get(field) or default)
            except json.JSONDecodeError as error:
                raise ValueError(f"evidence JSON không hợp lệ: {case_id}:{field}") from error
            if not isinstance(value, expected_type):
                raise TypeError(f"evidence JSON sai shape: {case_id}:{field}")
            parsed_evidence[field.removesuffix("_json")] = value

        artifact_path = _inside_root(root, row.get("storage_path", ""))
        if not artifact_path.is_file() or _sha256(artifact_path) != row.get("artifact_sha256"):
            raise ValueError(f"artifact checksum không khớp: {case_id}")
        case = {field: row.get(field, "") for field in _BLIND_FIELDS}
        case |= parsed_evidence | {
            "source_evidence": _source_evidence(artifact_path, row.get("artifact_locator", "")),
            "normative_graph_eligible": False,
            "normative_gold_eligible": False,
        }
        cases.append(case)
    return run, cases


def _output_schema(allowed_decisions: list[str]) -> dict:
    return {
        "type": "object",
        "properties": {
            "review_case_id": {"type": "string"},
            "case_checksum": {"type": "string"},
            "review_role": {"type": "string", "enum": ["ADVISORY"]},
            "identity_check": {"type": "string", "enum": list(_CHECK_VALUES)},
            "artifact_checksum_check": {"type": "string", "enum": list(_CHECK_VALUES)},
            "locator_and_span_check": {"type": "string", "enum": list(_CHECK_VALUES)},
            "temporal_scope_check": {"type": "string", "enum": list(_CHECK_VALUES)},
            "advisory_decision": {"type": "string", "enum": allowed_decisions},
            "advisory_basis": {"type": "string"},
            "evidence_locators": {"type": "array", "items": {"type": "string"}},
            "additional_official_source_urls": {
                "type": "array",
                "items": {"type": "string"},
            },
            "confidence": {"type": "string", "enum": list(_CONFIDENCE_VALUES)},
            "requires_human_adjudication": {"type": "boolean"},
        },
        "required": [
            "review_case_id",
            "case_checksum",
            "review_role",
            "identity_check",
            "artifact_checksum_check",
            "locator_and_span_check",
            "temporal_scope_check",
            "advisory_decision",
            "advisory_basis",
            "evidence_locators",
            "additional_official_source_urls",
            "confidence",
            "requires_human_adjudication",
        ],
        "additionalProperties": False,
    }


def _custom_id(case: dict) -> str:
    digest = hashlib.sha256(
        f"{case['review_case_id']}\0{case['case_checksum']}".encode()
    ).hexdigest()
    return f"ai-review-{digest}"


def build_blind_requests(packet_run: dict, cases: list[dict], model: str) -> list[dict]:
    """Dựng request structured-output không chứa quyết định của reviewer A/B."""

    system = (
        "Bạn là bộ phân loại tư vấn cho review dữ liệu pháp luật Việt Nam. "
        "Chỉ dùng evidence trong case, chọn đúng một allowed_decision, nêu basis ngắn gọn và fail-closed khi thiếu căn cứ. "
        "Kết quả chỉ là ADVISORY, luôn cần con người phân xử, không xác lập hiệu lực, VERIFIED, graph hoặc benchmark gold."
    )
    requests = []
    for case in sorted(cases, key=lambda item: item["review_case_id"]):
        allowed = [value.strip() for value in case["allowed_decisions"].split("|") if value.strip()]
        payload = {
            key: value
            for key, value in case.items()
            if key not in {"normative_graph_eligible", "normative_gold_eligible"}
        }
        requests.append(
            {
                "custom_id": _custom_id(case),
                "params": {
                    "model": model,
                    "max_tokens": 2048,
                    "thinking": {"type": "adaptive"},
                    "system": system,
                    "messages": [
                        {
                            "role": "user",
                            "content": json.dumps(payload, ensure_ascii=False, sort_keys=True),
                        }
                    ],
                    "output_config": {
                        "format": {
                            "type": "json_schema",
                            "schema": _output_schema(allowed),
                        }
                    },
                },
            }
        )
    return requests


def _official_url(value: str) -> bool:
    parsed = urlsplit(value)
    host = (parsed.hostname or "").casefold()
    return parsed.scheme == "https" and (
        host in {"vbpl.vn", "phapluat.gov.vn"} or host.endswith((".moj.gov.vn", ".chinhphu.vn"))
    )


def validate_advisory_output(case: dict, value: object) -> dict:
    """Kiểm tra output AI tại trust boundary và giữ mọi eligibility ở false."""

    if not isinstance(value, dict):
        raise TypeError("AI advisory output không phải object")
    required = {
        "review_case_id",
        "case_checksum",
        "review_role",
        "identity_check",
        "artifact_checksum_check",
        "locator_and_span_check",
        "temporal_scope_check",
        "advisory_decision",
        "advisory_basis",
        "evidence_locators",
        "additional_official_source_urls",
        "confidence",
        "requires_human_adjudication",
    }
    if set(value) != required:
        raise ValueError("AI advisory output sai schema")
    if (
        value["review_case_id"] != case["review_case_id"]
        or value["case_checksum"] != case["case_checksum"]
        or value["review_role"] != "ADVISORY"
    ):
        raise ValueError("AI advisory output sai identity hoặc role")
    checks = [
        value["identity_check"],
        value["artifact_checksum_check"],
        value["locator_and_span_check"],
        value["temporal_scope_check"],
    ]
    if any(check not in _CHECK_VALUES for check in checks):
        raise ValueError("AI advisory output có check không hợp lệ")
    allowed = {item.strip() for item in case["allowed_decisions"].split("|") if item.strip()}
    if value["advisory_decision"] not in allowed:
        raise ValueError("AI advisory decision ngoài allowed_decisions")
    if value["confidence"] not in _CONFIDENCE_VALUES:
        raise ValueError("AI advisory confidence không hợp lệ")
    if not isinstance(value["advisory_basis"], str) or not value["advisory_basis"].strip():
        raise ValueError("AI advisory basis trống")
    if not isinstance(value["evidence_locators"], list) or any(
        not isinstance(item, str) or not item for item in value["evidence_locators"]
    ):
        raise ValueError("AI advisory evidence locator không hợp lệ")
    urls = value["additional_official_source_urls"]
    if not isinstance(urls, list) or any(
        not isinstance(url, str) or not _official_url(url) for url in urls
    ):
        raise ValueError("AI advisory additional source URL không chính thức")
    fail_closed = (
        any(check in {"FAIL", "INSUFFICIENT"} for check in checks)
        or value["confidence"] == "LOW"
        or not value["evidence_locators"]
    )
    if not isinstance(value["requires_human_adjudication"], bool) or (
        fail_closed and value["requires_human_adjudication"] is not True
    ):
        raise ValueError("AI advisory output phải yêu cầu human adjudication")
    return value | {
        "normative_graph_eligible": False,
        "normative_gold_eligible": False,
    }


def _classify(decision_a: str, decision_b: str, decision_ai: str) -> str:
    if not decision_a or not decision_b or not decision_ai:
        return "MISSING_OR_INVALID_REVIEW"
    if decision_a == decision_b == decision_ai:
        return "THREE_WAY_AGREEMENT"
    if decision_a == decision_b:
        return "HUMAN_AGREEMENT_AI_DIFFERS"
    if decision_a == decision_ai:
        return "REVIEWER_A_AI_AGREE"
    if decision_b == decision_ai:
        return "REVIEWER_B_AI_AGREE"
    return "THREE_WAY_DISAGREEMENT"


def compare_reviews(cases: list[dict], advisory: dict[str, dict]) -> list[dict]:
    """Đối soát ba quyết định mà không tạo quyết định cuối hoặc eligibility."""

    rows = []
    for case in sorted(cases, key=lambda item: item["review_case_id"]):
        advisory_row = advisory.get(case["review_case_id"])
        decision_ai = advisory_row.get("advisory_decision", "") if advisory_row else ""
        decision_a = case.get("human_decision_a", "")
        decision_b = case.get("human_decision_b", "")
        comparison_class = _classify(decision_a, decision_b, decision_ai)
        checks = (
            [
                advisory_row.get("identity_check"),
                advisory_row.get("artifact_checksum_check"),
                advisory_row.get("locator_and_span_check"),
                advisory_row.get("temporal_scope_check"),
            ]
            if advisory_row
            else []
        )
        rows.append(
            {
                "review_case_id": case["review_case_id"],
                "case_checksum": case["case_checksum"],
                "reviewer_A_decision": decision_a,
                "reviewer_B_decision": decision_b,
                "ai_advisory_decision": decision_ai,
                "comparison_class": comparison_class,
                "requires_human_adjudication": (
                    comparison_class != "THREE_WAY_AGREEMENT"
                    or any(check in {"FAIL", "INSUFFICIENT"} for check in checks)
                ),
                "normative_graph_eligible": False,
                "normative_gold_eligible": False,
            }
        )
    return rows


def _utc_now() -> str:
    return datetime.now(UTC).isoformat()


def _canonical_json(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _atomic_json(path: Path, value: dict) -> None:
    temporary_path = None
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        with tempfile.NamedTemporaryFile(
            "w", encoding="utf-8", dir=path.parent, delete=False
        ) as handle:
            temporary_path = Path(handle.name)
            json.dump(value, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        temporary_path.replace(path)
    finally:
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)


def _atomic_jsonl(path: Path, rows: list[dict]) -> str:
    temporary_path = None
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        with tempfile.NamedTemporaryFile(
            "w", encoding="utf-8", dir=path.parent, delete=False
        ) as handle:
            temporary_path = Path(handle.name)
            for row in rows:
                handle.write(_canonical_json(row) + "\n")
            handle.flush()
            os.fsync(handle.fileno())
        temporary_path.replace(path)
    finally:
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)
    return _sha256(path)


def _atomic_csv(path: Path, rows: list[dict]) -> str:
    fields = (
        "review_case_id",
        "case_checksum",
        "reviewer_A_decision",
        "reviewer_B_decision",
        "ai_advisory_decision",
        "comparison_class",
        "requires_human_adjudication",
        "normative_graph_eligible",
        "normative_gold_eligible",
    )
    temporary_path = None
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        with tempfile.NamedTemporaryFile(
            "w", encoding="utf-8", newline="", dir=path.parent, delete=False
        ) as handle:
            temporary_path = Path(handle.name)
            writer = csv.DictWriter(handle, fieldnames=fields)
            writer.writeheader()
            writer.writerows(rows)
            handle.flush()
            os.fsync(handle.fileno())
        temporary_path.replace(path)
    finally:
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)
    return _sha256(path)


def _sdk_requests(requests: list[dict]) -> list[object]:
    try:
        from anthropic.types.message_create_params import MessageCreateParamsNonStreaming
        from anthropic.types.messages.batch_create_params import Request
    except ImportError as error:
        raise RuntimeError("thiếu optional dependency: pip install -e '.[ai-review]'") from error
    return [
        Request(
            custom_id=request["custom_id"],
            params=MessageCreateParamsNonStreaming(**request["params"]),
        )
        for request in requests
    ]


def _client(client: object | None) -> tuple[object, str]:
    if client is not None:
        return client, "test-double"
    try:
        import anthropic
    except ImportError as error:
        raise RuntimeError("thiếu optional dependency: pip install -e '.[ai-review]'") from error
    return anthropic.Anthropic(), anthropic.__version__


def _input_metadata(root: Path, packet_dir: Path, run: dict, cases: list[dict]) -> dict:
    packet_path = _inside_root(root, str(packet_dir))
    case_set = "\n".join(case["review_case_id"] for case in cases)
    return {
        "packet_run": {
            "path": (packet_path / "run.json").relative_to(root).as_posix(),
            "sha256": _sha256(packet_path / "run.json"),
        },
        "reviewer_A_sha256": run["output_sha256"]["reviewer_A.csv"],
        "reviewer_B_sha256": run["output_sha256"]["reviewer_B.csv"],
        "protocol_sha256": run["output_sha256"]["REVIEW_PROTOCOL.md"],
        "case_set_sha256": hashlib.sha256(case_set.encode()).hexdigest(),
    }


def submit_advisory_batch(
    packet_dir: str | Path,
    output_dir: str | Path,
    project_root: str | Path = ".",
    *,
    model: str = "claude-opus-5",
    client: object | None = None,
    limit: int | None = None,
) -> dict:
    """Submit một batch duy nhất; resume không tạo batch trùng."""

    root = Path(project_root).resolve()
    output_path = _inside_root(root, str(output_dir))
    run_path = output_path / "run.json"
    packet_run, cases = load_blind_cases(packet_dir, root)
    if limit is not None:
        if limit < 1:
            raise ValueError("limit phải lớn hơn 0")
        cases = cases[:limit]
    inputs = _input_metadata(root, _inside_root(root, str(packet_dir)), packet_run, cases)
    requests = build_blind_requests(packet_run, cases, model)
    blind_packet_sha256 = hashlib.sha256(_canonical_json(requests).encode()).hexdigest()
    if run_path.exists():
        existing = _load_json(run_path)
        if (
            existing.get("inputs") != inputs
            or existing.get("blind_packet_sha256") != blind_packet_sha256
            or existing.get("model") != model
        ):
            raise ValueError("existing AI advisory run không khớp input")
        if existing.get("provider_batch_id"):
            return existing

    api_client, sdk_version = _client(client)
    batch = api_client.messages.batches.create(
        requests=requests if client is not None else _sdk_requests(requests)
    )
    run = {
        "schema_version": 1,
        "status": "SUBMITTED",
        "review_role": "ADVISORY",
        "provider": "anthropic",
        "model": model,
        "sdk_version": sdk_version,
        "prompt_version": "ai-advisory-review-v1",
        "output_schema_version": 1,
        "provider_batch_id": batch.id,
        "provider_processing_status": batch.processing_status,
        "submitted_at": _utc_now(),
        "inputs": inputs,
        "blind_packet_sha256": blind_packet_sha256,
        "requested_case_ids": [case["review_case_id"] for case in cases],
        "custom_ids": {
            request["custom_id"]: case["review_case_id"]
            for request, case in zip(requests, cases, strict=True)
        },
        "counts": {"requested": len(cases)},
        "normative_use_status": "BLOCKED_PENDING_HUMAN_RECONCILIATION",
        "normative_graph_eligible": False,
        "normative_gold_eligible": False,
    }
    _atomic_json(run_path, run)
    return run


def _result_error(custom_id: str, error_class: str, detail: str = "") -> dict:
    return {
        "custom_id": custom_id,
        "error_class": error_class,
        "detail": detail[:500],
    }


def collect_advisory_batch(
    packet_dir: str | Path,
    output_dir: str | Path,
    project_root: str | Path = ".",
    *,
    client: object | None = None,
) -> dict:
    """Collect batch results, validate từng case và ghi artifact fail-closed."""

    root = Path(project_root).resolve()
    output_path = _inside_root(root, str(output_dir))
    run_path = output_path / "run.json"
    run = _load_json(run_path)
    packet_run, all_cases = load_blind_cases(packet_dir, root)
    cases_by_id = {case["review_case_id"]: case for case in all_cases}
    requested_ids = run.get("requested_case_ids")
    if not isinstance(requested_ids, list) or any(
        case_id not in cases_by_id for case_id in requested_ids
    ):
        raise ValueError("AI advisory run có requested case IDs không hợp lệ")
    cases = [cases_by_id[case_id] for case_id in requested_ids]
    expected_inputs = _input_metadata(root, _inside_root(root, str(packet_dir)), packet_run, cases)
    if run.get("inputs") != expected_inputs:
        raise ValueError("AI advisory inputs đã thay đổi trước collect")

    api_client, _ = _client(client)
    batch = api_client.messages.batches.retrieve(run["provider_batch_id"])
    if batch.processing_status != "ended":
        run["status"] = "PROCESSING"
        run["provider_processing_status"] = batch.processing_status
        _atomic_json(run_path, run)
        return run

    custom_ids = run.get("custom_ids", {})
    seen = set()
    advisory = {}
    errors = []
    counts = Counter()
    usage = Counter()
    for result in api_client.messages.batches.results(run["provider_batch_id"]):
        custom_id = result.custom_id
        if custom_id in seen:
            errors.append(_result_error(custom_id, "DUPLICATE_RESULT"))
            counts["duplicate"] += 1
            continue
        seen.add(custom_id)
        case_id = custom_ids.get(custom_id)
        if case_id is None:
            errors.append(_result_error(custom_id, "UNKNOWN_CUSTOM_ID"))
            counts["unknown"] += 1
            continue
        if result.result.type != "succeeded":
            errors.append(_result_error(custom_id, result.result.type.upper()))
            counts["api_error"] += 1
            continue
        message = result.result.message
        if message.stop_reason == "refusal":
            errors.append(_result_error(custom_id, "REFUSAL"))
            counts["refusal"] += 1
            continue
        text = next(
            (block.text for block in message.content if getattr(block, "type", None) == "text"),
            None,
        )
        if not isinstance(text, str):
            errors.append(_result_error(custom_id, "MISSING_TEXT"))
            counts["malformed"] += 1
            continue
        try:
            value = json.loads(text)
            validated = validate_advisory_output(cases_by_id[case_id], value)
        except (json.JSONDecodeError, TypeError, ValueError) as error:
            errors.append(_result_error(custom_id, "INVALID_OUTPUT", str(error)))
            counts["malformed"] += 1
            continue
        advisory[case_id] = validated
        counts["succeeded"] += 1
        message_usage = getattr(message, "usage", None)
        if message_usage is not None:
            usage["input_tokens"] += getattr(message_usage, "input_tokens", 0) or 0
            usage["output_tokens"] += getattr(message_usage, "output_tokens", 0) or 0

    for custom_id, case_id in custom_ids.items():
        if custom_id not in seen:
            errors.append(_result_error(custom_id, "MISSING_RESULT", case_id))
            counts["missing"] += 1
    counts["errors"] = len(errors)
    decisions = [advisory[case_id] for case_id in sorted(advisory)]
    comparisons = compare_reviews(cases, advisory)
    output_sha256 = {
        "advisory_decisions.jsonl": _atomic_jsonl(
            output_path / "advisory_decisions.jsonl", decisions
        ),
        "advisory_errors.jsonl": _atomic_jsonl(output_path / "advisory_errors.jsonl", errors),
        "comparison.csv": _atomic_csv(output_path / "comparison.csv", comparisons),
    }
    protocol_path = output_path / "REVIEW_PROTOCOL.md"
    protocol_path.write_text(
        "AI output chỉ mang vai trò ADVISORY; mọi case cần con người phân xử trước normative use.\n",
        encoding="utf-8",
    )
    output_sha256[protocol_path.name] = _sha256(protocol_path)
    run |= {
        "status": "SUCCEEDED_ADVISORY" if not errors else "PARTIAL_FAILED_CLOSED",
        "provider_processing_status": "ended",
        "completed_at": _utc_now(),
        "counts": {"requested": len(cases)} | dict(sorted(counts.items())),
        "usage": dict(sorted(usage.items())),
        "output_sha256": output_sha256,
        "normative_use_status": "BLOCKED_PENDING_HUMAN_RECONCILIATION",
        "normative_graph_eligible": False,
        "normative_gold_eligible": False,
    }
    _atomic_json(run_path, run)
    return run


def build_comparison(
    packet_dir: str | Path,
    output_dir: str | Path,
    project_root: str | Path = ".",
) -> dict:
    """Tạo lại comparison từ output đã checksum và worksheet hiện hành."""

    root = Path(project_root).resolve()
    output_path = _inside_root(root, str(output_dir))
    run_path = output_path / "run.json"
    run = _load_json(run_path)
    decisions_path = output_path / "advisory_decisions.jsonl"
    if _sha256(decisions_path) != run.get("output_sha256", {}).get(decisions_path.name):
        raise ValueError("advisory decisions checksum không khớp")
    _, all_cases = load_blind_cases(packet_dir, root)
    requested = set(run.get("requested_case_ids", []))
    cases = [case for case in all_cases if case["review_case_id"] in requested]
    with decisions_path.open(encoding="utf-8") as handle:
        rows = [json.loads(line) for line in handle if line.strip()]
    advisory = {row["review_case_id"]: row for row in rows}
    comparisons = compare_reviews(cases, advisory)
    checksum = _atomic_csv(output_path / "comparison.csv", comparisons)
    run["output_sha256"]["comparison.csv"] = checksum
    _atomic_json(run_path, run)
    return run


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="command", required=True)
    for command in ("submit", "collect", "compare"):
        subparser = subparsers.add_parser(command)
        subparser.add_argument("packet_dir")
        subparser.add_argument("output_dir")
        subparser.add_argument("--project-root", default=".")
        if command == "submit":
            subparser.add_argument("--model", default="claude-opus-5")
            subparser.add_argument("--limit", type=int)
    args = parser.parse_args(argv)
    try:
        if args.command == "submit":
            result = submit_advisory_batch(
                args.packet_dir,
                args.output_dir,
                args.project_root,
                model=args.model,
                limit=args.limit,
            )
        elif args.command == "collect":
            result = collect_advisory_batch(args.packet_dir, args.output_dir, args.project_root)
        else:
            result = build_comparison(args.packet_dir, args.output_dir, args.project_root)
    except (OSError, RuntimeError, TypeError, ValueError) as error:
        parser.exit(1, f"error: {error}\n")
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
