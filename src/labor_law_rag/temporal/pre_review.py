"""Kiểm tra packet review và gom các gap còn có thể xử lý bằng nguồn chính thống."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import re
import tempfile
import unicodedata
from collections import Counter
from pathlib import Path
from typing import Any
from urllib.parse import quote, unquote, urlsplit

from labor_law_rag.cross_document.action_targets import _normalized_number
from labor_law_rag.cross_document.domain_relations import _elements_and_preamble
from labor_law_rag.parsing.source_text import resolve_source_locator
from labor_law_rag.parsing.vbpl import _HtmlText, _sha256, _write_line
from labor_law_rag.temporal.manual_double_review import (
    _REVIEW_FIELDS,
    _REVIEWER_FIELDS,
    _case_checksum,
    _review_template_sha256,
    _write_json,
)
from labor_law_rag.temporal.manual_review_master import (
    _load_json,
    _resolve,
    _verified_output,
)

_HTML_ELEMENT = re.compile(r"html_elements\[(\d+)\]$")
_PDF_LOCATOR = re.compile(r"^pdf\.pages\[\d+\]\.lines\[\d+\]$")
_OFFICIAL_HOSTS = {"vbpl.vn", "phapluat.gov.vn", "cdnchinhphu.vn"}
_END_BOUND_TYPES = {"BOUNDARY_END_BOUND", "DOMAIN_SCOPE_END_BOUND"}


_PHAPLUAT_SOURCE = {
    "source_url": "https://phapluat.gov.vn/",
    "access": "public_ungated",
    "license": "not_declared",
    "revision": None,
    "limitations": [
        "Chỉ dùng khi Pháp điển và artifact Công báo chưa phủ.",
        "Không tự xác lập hiệu lực hay benchmark gold.",
    ],
    "allowed_hosts": ["phapluat.gov.vn"],
    "max_bytes": 104857600,
    "timeout": 60,
    "request_delay_seconds": 0.1,
}


_CONGBAO_SOURCE = {
    "source_url": "https://congbao.chinhphu.vn/",
    "access": "public_ungated",
    "license": "not_declared",
    "revision": None,
    "limitations": [
        "Chỉ dùng làm evidence endpoint chính thức bổ sung.",
        "Không tự xác lập hiệu lực, relation hoặc benchmark gold.",
    ],
    "allowed_hosts": ["congbao.chinhphu.vn"],
    "max_bytes": 104857600,
    "timeout": 60,
    "request_delay_seconds": 0.1,
}
_ENDPOINT_SOURCES = {"phapluat": _PHAPLUAT_SOURCE, "congbao": _CONGBAO_SOURCE}
_ENDPOINT_HOSTS = {"phapluat": "phapluat.gov.vn", "congbao": "congbao.chinhphu.vn"}


def _normalize(value: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", value).casefold().split())


def _official_url(value: str) -> bool:
    parsed = urlsplit(value)
    host = (parsed.hostname or "").casefold()
    if host.endswith(".cdnchinhphu.vn"):
        # Công báo snapshot hiện dùng CDN HTTP; checksum manifest vẫn là căn cứ integrity.
        return parsed.scheme in {"http", "https"}
    return parsed.scheme == "https" and (
        host in _OFFICIAL_HOSTS or host.endswith((".moj.gov.vn", ".chinhphu.vn"))
    )


def _json_field(row: dict, field: str, expected_type: type) -> tuple[Any, str]:
    try:
        value = json.loads(row.get(field) or ("[]" if expected_type is list else "{}"))
    except json.JSONDecodeError:
        return None, "FAIL"
    return value, "PASS" if isinstance(value, expected_type) else "FAIL"


def _artifact_check(root: Path, row: dict, cache: dict[Path, tuple[str, dict | None, str]]) -> dict:
    path = _resolve(root, row.get("storage_path", ""))
    locator = row.get("artifact_locator", "")
    if path not in cache:
        try:
            actual_sha256 = _sha256(path)
            if _PDF_LOCATOR.fullmatch(locator):
                payload = None
                raw_text = ""
            else:
                raw_text = path.read_text(encoding="utf-8")
                try:
                    payload = json.loads(raw_text)
                except json.JSONDecodeError:
                    payload = None
            cache[path] = (actual_sha256, payload, raw_text)
        except (OSError, UnicodeDecodeError):
            return {
                "artifact_checksum_check": "FAIL",
                "official_source_url_check": "PASS"
                if _official_url(row.get("official_source_url", ""))
                else "FAIL",
                "locator_and_span_check": "FAIL",
            }
    actual_sha256, payload, raw_text = cache[path]
    result = {
        "artifact_checksum_check": (
            "PASS" if actual_sha256 == row.get("artifact_sha256") else "FAIL"
        ),
        "official_source_url_check": (
            "PASS" if _official_url(row.get("official_source_url", "")) else "FAIL"
        ),
        "locator_and_span_check": "NOT_APPLICABLE",
    }
    source_span = row.get("source_span_text", "")
    if not source_span:
        result["locator_and_span_check"] = "INSUFFICIENT"
        return result
    if _PDF_LOCATOR.fullmatch(locator):
        try:
            extracted = resolve_source_locator(
                path, locator, expected_sha256=row.get("artifact_sha256")
            )
        except (ValueError, OSError):
            result["locator_and_span_check"] = "FAIL"
            return result
        result["locator_and_span_check"] = (
            "PASS" if _normalize(source_span) == _normalize(extracted) else "INSUFFICIENT"
        )
        return result
    match = _HTML_ELEMENT.search(locator)
    if match is None:
        parser = _HtmlText()
        parser.feed(raw_text)
        parser.close()
        result["locator_and_span_check"] = (
            "PASS"
            if _normalize(source_span) in _normalize("".join(parser.parts))
            else "INSUFFICIENT"
        )
        return result
    if payload is None:
        result["locator_and_span_check"] = "FAIL"
        return result
    content = ((payload.get("data") or {}).get("documentContent") or {}).get("content")
    if not isinstance(content, str) or not content:
        result["locator_and_span_check"] = "FAIL"
        return result
    element_rows = _elements_and_preamble(content)[0]
    elements = {item["index"]: item for item in element_rows}
    element = elements.get(int(match.group(1)))
    normalized_span = _normalize(source_span)
    normalized_fulltext = _normalize(" ".join(item["text"] for item in element_rows))
    span_parts = [
        part.removeprefix("target reference:").strip()
        for part in normalized_span.split(" | ")
        if part.strip()
    ]
    if element is None:
        result["locator_and_span_check"] = "FAIL"
        return result
    normalized_element = _normalize(element["text"])
    if any(part not in normalized_element for part in span_parts):
        result["locator_and_span_check"] = "FAIL"
        return result
    start = row.get("source_span_start", "")
    end = row.get("source_span_end", "")
    if bool(start) != bool(end):
        result["locator_and_span_check"] = "INSUFFICIENT"
        return result
    try:
        offsets_valid = (
            not start and not end or 0 <= int(start) <= int(end) <= len(normalized_fulltext)
        )
    except ValueError:
        offsets_valid = False
    result["locator_and_span_check"] = "PASS" if offsets_valid else "FAIL"
    return result


def _load_packet_rows(root: Path, packet_dir: Path) -> tuple[dict, list[dict], Counter]:
    run = _load_json(packet_dir / "run.json")
    if run.get("status") != "READY_FOR_INDEPENDENT_REVIEW":
        raise ValueError("packet chưa sẵn sàng cho independent review")
    packets = {}
    for slot in ("A", "B"):
        name = f"reviewer_{slot}.csv"
        path = packet_dir / name
        with path.open(encoding="utf-8", newline="") as handle:
            reader = csv.DictReader(handle)
            fields = set(reader.fieldnames or ())
            extras = fields - set(_REVIEW_FIELDS)
            if not set(_REVIEW_FIELDS) <= fields or not extras <= {"normative" + "_gold_eligible"}:
                raise ValueError(f"worksheet sai schema: {name}")
            packets[slot] = list(reader)
        expected_hash = run.get("output_sha256", {}).get(name)
        if _review_template_sha256(packets[slot]) != expected_hash:
            raise ValueError(f"worksheet đã thay đổi trước preflight: {name}")
    if any(
        len(rows) != run.get("counts", {}).get("cases_per_reviewer") for rows in packets.values()
    ):
        raise ValueError("worksheet sai số lượng case")

    by_slot = {slot: {row["review_case_id"]: row for row in rows} for slot, rows in packets.items()}
    if any(len(rows) != len(by_slot[slot]) for slot, rows in packets.items()):
        raise ValueError("worksheet có review_case_id trùng")
    if set(by_slot["A"]) != set(by_slot["B"]):
        raise ValueError("hai worksheet không có cùng case set")
    case_ids = sorted(by_slot["A"])
    expected_set_sha256 = hashlib.sha256("\n".join(case_ids).encode()).hexdigest()
    if expected_set_sha256 != run.get("case_set_sha256"):
        raise ValueError("case set không khớp run")

    master_path = _resolve(root, run["master_csv"])
    if _sha256(master_path) != run.get("master_sha256"):
        raise ValueError("master review đã thay đổi")
    with master_path.open(encoding="utf-8", newline="") as handle:
        checksum_sources = {row["review_case_id"]: row for row in csv.DictReader(handle)}
    base_rule = run.get("base_rule_review")
    if isinstance(base_rule, dict):
        base_path = _resolve(root, base_rule["path"]) / "base_rule_review_cases.jsonl"
        with base_path.open(encoding="utf-8") as handle:
            for line in handle:
                row = json.loads(line)
                checksum_sources[row["review_case_id"]] = row

    cache: dict[Path, tuple[str, dict | None, str]] = {}
    cases = []
    counts = Counter()
    for case_id in case_ids:
        row = by_slot["A"][case_id]
        other = by_slot["B"][case_id]
        if row.get("case_checksum") != other.get("case_checksum"):
            raise ValueError(f"case checksum khác giữa hai worksheet: {case_id}")
        source = checksum_sources.get(case_id)
        if source is None:
            raise ValueError(f"không tìm thấy nguồn checksum cho case: {case_id}")
        checksum_input = dict(source)
        for field in (
            "target_identity_candidates_json",
            "temporal_context_json",
            "counter_evidence_actions_json",
            "base_rule_context_json",
        ):
            checksum_input[field] = row.get(field, "")
        expected_checksum = _case_checksum(checksum_input)
        for slot, current in (("A", row), ("B", other)):
            if (
                current.get("review_batch_id") != run.get("review_batch_id")
                or current.get("reviewer_slot") != slot
                or current.get("case_checksum") != expected_checksum
                or any(current.get(field) for field in _REVIEWER_FIELDS)
                or current.get("normative_graph_eligible") != "false"
            ):
                raise ValueError(f"worksheet có dữ liệu stale hoặc làm rò quyết định: {case_id}")
        target, target_check = _json_field(row, "target_identity_candidates_json", list)
        temporal, temporal_check = _json_field(row, "temporal_context_json", dict)
        actions, actions_check = _json_field(row, "counter_evidence_actions_json", list)
        base_rule, base_rule_check = _json_field(row, "base_rule_context_json", dict)
        checks = _artifact_check(root, row, cache) | {
            "target_identity_json_check": target_check,
            "temporal_context_json_check": temporal_check,
            "counter_evidence_json_check": actions_check,
            "base_rule_context_json_check": base_rule_check,
        }
        status = "PASS" if "FAIL" not in checks.values() else "FAIL"
        counts[f"machine_preflight:{status}"] += 1
        counts[f"audit_scope:{row['audit_scope']}"] += 1
        counts[f"locator:{checks['locator_and_span_check']}"] += 1
        cases.append(
            {
                "review_case_id": case_id,
                "case_checksum": row["case_checksum"],
                "audit_scope": row["audit_scope"],
                "selection_stratum": row["selection_stratum"],
                "case_type": row["case_type"],
                "priority": row["priority"],
                "reason_code": row["reason_code"],
                "subject_id": row["subject_id"],
                "source_document_number": row["source_document_number"],
                "target_document_number": row["target_document_number"],
                "artifact_key": row["artifact_key"],
                "artifact_locator": row["artifact_locator"],
                "source_span_present": bool(row["source_span_text"]),
                "target_identity_candidates": len(target or []),
                "counter_evidence_actions": len(actions or []),
                "temporal_context_present": bool(temporal),
                "base_rule_context_present": bool(base_rule),
                "machine_preflight_status": status,
                "machine_checks": checks,
                "normative_graph_eligible": False,
            }
        )
    return run, cases, counts


def _endpoint_resolutions(path: Path | None, snapshot_cutoff: str) -> dict[str, dict]:
    if path is None:
        return {}
    payload = _load_json(path)
    if payload.get("schema_version") != 1 or payload.get("snapshot_cutoff") != snapshot_cutoff:
        raise ValueError("endpoint resolution config sai schema hoặc snapshot")
    rows = payload.get("resolutions")
    if not isinstance(rows, list):
        raise TypeError("endpoint resolution config thiếu resolutions")
    resolutions = {}
    for row in rows:
        if not isinstance(row, dict):
            raise TypeError("endpoint resolution phải là object")
        external_id = row.get("legacy_external_id")
        expected_number = row.get("expected_document_number")
        source = row.get("source")
        url = row.get("url")
        locator = row.get("locator")
        if (
            not isinstance(external_id, str)
            or not external_id
            or external_id in resolutions
            or not isinstance(expected_number, str)
            or not _normalized_number(expected_number)
            or source not in _ENDPOINT_SOURCES
            or not isinstance(url, str)
            or not isinstance(locator, str)
        ):
            raise ValueError(f"endpoint resolution không hợp lệ: {external_id}")
        parsed = urlsplit(url)
        locator_parsed = urlsplit(locator)
        expected_host = _ENDPOINT_HOSTS[source]
        if (
            parsed.scheme != "https"
            or parsed.hostname != expected_host
            or locator_parsed.scheme != "https"
            or locator_parsed.hostname != expected_host
        ):
            raise ValueError(f"endpoint resolution sai nguồn chính thức: {external_id}")
        if source == "phapluat":
            resolved_id = row.get("resolved_external_id")
            match = re.search(r"[?&]docGUId=([^&#]+)", url)
            if (
                not isinstance(resolved_id, str)
                or not resolved_id
                or match is None
                or unquote(match.group(1)) != resolved_id
            ):
                raise ValueError(f"endpoint resolution sai resolved ID: {external_id}")
        resolutions[external_id] = row
    return resolutions


def _endpoint_artifact(
    external_id: str, document_key: str | None, resolution: dict | None = None
) -> dict:
    safe_id = re.sub(r"[^a-z0-9]+", "-", external_id.casefold()).strip("-")
    if len(safe_id) > 72:
        safe_id = f"{safe_id[:55]}-{hashlib.sha256(external_id.encode()).hexdigest()[:16]}"
    source = resolution.get("source", "phapluat") if resolution else "phapluat"
    expected_number = (
        resolution.get("expected_document_number") if resolution else document_key or external_id
    )
    resolved_id = resolution.get("resolved_external_id", external_id) if resolution else external_id
    locator = (
        resolution["locator"]
        if resolution
        else f"https://phapluat.gov.vn/legal-documents/{quote(external_id, safe='')}?tabName=noidung"
    )
    url = (
        resolution["url"]
        if resolution
        else "https://phapluat.gov.vn/api/legal-documents/detail?"
        f"docGUId={quote(external_id, safe='')}&tabName=tomtat"
    )
    artifact = {
        "artifact_key": f"phapluat-endpoint-{safe_id}-detail",
        "source": source,
        "document_key": expected_number,
        "role": "official_relation_endpoint_fallback_record",
        "locator": locator,
        "selection_reason": "relation_endpoint_missing_verified_identity",
        "selection_verification_status": "CANDIDATE",
        "url": url,
        "min_bytes": 100,
        "required_text": [expected_number],
    }
    if resolution:
        artifact["related_via"] = external_id
    if source == "phapluat":
        artifact |= {
            "expected_media_types": ["application/json"],
            "required_json_paths": [
                "success",
                "data.docGUId",
                "data.docIdentity",
                "data.docName",
            ],
            "required_text": [resolved_id, expected_number],
        }
    else:
        artifact["expected_media_types"] = ["text/html"]
    return artifact


def _endpoint_records(
    root: Path, manifest_path: Path | None, resolutions: dict[str, dict]
) -> dict[str, dict]:
    if manifest_path is None:
        return {}
    manifest = _load_json(manifest_path)
    records = {}
    for record in manifest.get("artifacts", []):
        if record.get("quality_status") != "PASSED":
            continue
        source_url = record.get("source_url", "")
        alias = record.get("related_via")
        match = re.search(r"[?&]docGUId=([^&#]+)", source_url)
        if isinstance(alias, str) and alias:
            resolution = resolutions.get(alias)
            if resolution is None:
                raise ValueError(f"endpoint fallback thiếu resolution: {alias}")
            external_id = alias
        elif match is not None:
            external_id = unquote(match.group(1))
            resolution = None
        else:
            continue
        path = _resolve(root, record.get("storage_path", ""))
        if not path.is_file() or _sha256(path) != record.get("sha256"):
            raise ValueError(f"endpoint fallback sai checksum: {external_id}")
        source = record.get("source", "phapluat")
        expected_number = (
            resolution.get("expected_document_number") if resolution else record.get("document_key")
        )
        if resolution and (
            source != resolution.get("source")
            or source_url != resolution.get("url")
            or record.get("document_key") != expected_number
        ):
            raise ValueError(f"endpoint fallback sai resolution: {external_id}")
        if source == "phapluat":
            parsed = urlsplit(source_url)
            if parsed.scheme != "https" or parsed.hostname != _ENDPOINT_HOSTS["phapluat"]:
                raise ValueError(f"endpoint fallback sai nguồn Pháp Luật: {external_id}")
            if match is None:
                raise ValueError(f"endpoint fallback thiếu docGUId: {external_id}")
            resolved_id = unquote(match.group(1))
            payload = _load_json(path)
            data = payload.get("data") if isinstance(payload, dict) else None
            if (
                payload.get("success") is not True
                or not isinstance(data, dict)
                or str(data.get("docGUId")) != resolved_id
            ):
                raise ValueError(f"endpoint fallback sai identity: {external_id}")
            document_number = data.get("docIdentity") or (data.get("_qtdcRaw") or {}).get("docNum")
            title = data.get("docName") or (data.get("_qtdcRaw") or {}).get("title")
            issue_date = data.get("issueDate") or (data.get("_qtdcRaw") or {}).get("issueDate")
        elif source == "congbao":
            parsed = urlsplit(source_url)
            if parsed.scheme != "https" or parsed.hostname != _ENDPOINT_HOSTS["congbao"]:
                raise ValueError(f"endpoint fallback sai nguồn Công báo: {external_id}")
            expected_normalized = _normalized_number(expected_number)
            raw_normalized = _normalized_number(path.read_text(encoding="utf-8"))
            if (
                expected_normalized is None
                or raw_normalized is None
                or expected_normalized not in raw_normalized
            ):
                raise ValueError(f"endpoint fallback sai số hiệu: {external_id}")
            resolved_id = None
            document_number = expected_number
            title = None
            issue_date = None
        else:
            raise ValueError(f"endpoint fallback sai source: {external_id}")
        if resolution and (
            _normalized_number(document_number) is None
            or _normalized_number(document_number) != _normalized_number(expected_number)
        ):
            raise ValueError(f"endpoint fallback sai số hiệu: {external_id}")
        records[external_id] = record | {
            "resolved_external_id": resolved_id,
            "official_document_number": document_number,
            "official_document_title": title,
            "official_issue_date": issue_date,
        }
    return records


def _relation_audit(
    root: Path,
    relation_dir: Path,
    endpoint_manifest: Path | None,
    resolutions: dict[str, dict],
) -> tuple[list[dict], dict, Counter]:
    decisions_path, _ = _verified_output(relation_dir, "domain_relation_decisions.jsonl")
    relation_run = _load_json(relation_dir / "run.json")
    endpoint_records = _endpoint_records(root, endpoint_manifest, resolutions)
    rows = []
    endpoints: dict[str, dict] = {}
    counts = Counter()
    with decisions_path.open(encoding="utf-8") as handle:
        for line in handle:
            row = json.loads(line)
            if row.get("review_status") != "REVIEWED_UNRESOLVED":
                continue
            decision = row.get("manual_review_decision") or {}
            reason = decision.get("review_reason_code") or "UNCLASSIFIED"
            source_matches = int(row.get("source_span_candidates") or 0)
            number_matches = int(row.get("official_fulltext_number_matches") or 0)
            if reason == "MISSING_VERIFIED_ENDPOINT":
                audit_class = (
                    "MISSING_ENDPOINT_WITH_SOURCE_MATCH"
                    if source_matches or number_matches
                    else "MISSING_ENDPOINT_NO_SOURCE_MATCH"
                )
                priority = "HIGH" if source_matches else "NORMAL"
                external_id = row.get("target_external_id")
                if isinstance(external_id, str) and external_id:
                    endpoints.setdefault(
                        external_id,
                        _endpoint_artifact(
                            external_id,
                            row.get("target_number_raw"),
                            resolutions.get(external_id),
                        ),
                    )
            elif source_matches or number_matches:
                audit_class = "SOURCE_MATCH_REQUIRES_CONTEXT_REVIEW"
                priority = "HIGH" if source_matches else "NORMAL"
            else:
                audit_class = "NO_MACHINE_SOURCE_MATCH_KEEP_UNRESOLVED"
                priority = "NORMAL"
            external_id = row.get("target_external_id")
            endpoint_record = endpoint_records.get(external_id)
            if endpoint_record is not None:
                expected_number = row.get("target_number_raw")
                actual_number = endpoint_record.get("official_document_number")
                endpoint_status = (
                    "PASSED_OFFICIAL_FALLBACK_IDENTITY_MATCH"
                    if isinstance(expected_number, str)
                    and isinstance(actual_number, str)
                    and _normalized_number(expected_number) == _normalized_number(actual_number)
                    else "OFFICIAL_FALLBACK_IDENTITY_CONFLICT"
                )
            else:
                endpoint_status = (
                    "NOT_ACQUIRED" if reason == "MISSING_VERIFIED_ENDPOINT" else "NOT_APPLICABLE"
                )
            counts[f"audit_class:{audit_class}"] += 1
            counts[f"endpoint_status:{endpoint_status}"] += 1
            endpoint_evidence = (
                {
                    "external_id": external_id,
                    "resolved_external_id": endpoint_record.get("resolved_external_id"),
                    "source": endpoint_record.get("source"),
                    "number": endpoint_record.get("official_document_number"),
                    "title": endpoint_record.get("official_document_title"),
                    "issue_date": endpoint_record.get("official_issue_date"),
                    "artifact_key": endpoint_record.get("artifact_key"),
                    "artifact_sha256": endpoint_record.get("sha256"),
                    "official_source_url": endpoint_record.get("source_url"),
                    "storage_path": endpoint_record.get("storage_path"),
                }
                if endpoint_record is not None
                else None
            )
            rows.append(
                {
                    "relation_candidate_id": row["relation_candidate_id"],
                    "source_external_id": row.get("source_external_id"),
                    "target_external_id": external_id,
                    "target_number_raw": row.get("target_number_raw"),
                    "target_title_raw": row.get("target_title_raw"),
                    "relation_type_candidate": row.get("relation_type_candidate"),
                    "review_reason_code": reason,
                    "source_span_candidates": source_matches,
                    "official_fulltext_number_matches": number_matches,
                    "machine_audit_class": audit_class,
                    "machine_audit_priority": priority,
                    "official_endpoint_status": endpoint_status,
                    "official_endpoint_evidence": endpoint_evidence,
                    "verification_status": "CANDIDATE",
                    "normative_graph_eligible": False,
                }
            )
    used_sources = {artifact["source"] for artifact in endpoints.values()}
    catalog = {
        "schema_version": 1,
        "snapshot_cutoff": relation_run["snapshot_cutoff"],
        "sources": {source: _ENDPOINT_SOURCES[source] for source in sorted(used_sources)},
        "artifacts": [endpoints[key] for key in sorted(endpoints)],
        "selection_provenance": {
            "policy": "Chỉ tải endpoint còn thiếu từ nguồn chính thống; không xác minh relation.",
            "verification_status": "CANDIDATE_ONLY",
        },
    }
    counts["reviewed_unresolved"] = len(rows)
    counts["unique_endpoint_fallback_candidates"] = len(endpoints)
    counts["unique_acquired_endpoint_fallbacks"] = len(set(endpoints) & set(endpoint_records))
    counts["unique_identity_matched_endpoint_fallbacks"] = len(
        {
            row["target_external_id"]
            for row in rows
            if row["official_endpoint_status"] == "PASSED_OFFICIAL_FALLBACK_IDENTITY_MATCH"
        }
    )
    return rows, catalog, counts


def _temporal_audit(root: Path, packet_run: dict) -> tuple[list[dict], Counter]:
    master_path = _resolve(root, packet_run["master_csv"])
    if _sha256(master_path) != packet_run.get("master_sha256"):
        raise ValueError("master review đã thay đổi")
    rows = []
    counts = Counter()
    with master_path.open(encoding="utf-8", newline="") as handle:
        for row in csv.DictReader(handle):
            if row.get("case_type") not in _END_BOUND_TYPES:
                continue
            if row.get("requires_user_decision") == "true":
                audit_class = "HUMAN_DECISION_REQUIRED"
            elif row.get("source_span_text"):
                audit_class = "SOURCE_EVIDENCE_READY_FOR_QC"
            else:
                audit_class = "MISSING_DIRECT_SOURCE_SPAN_KEEP_UNKNOWN"
            counts[f"audit_class:{audit_class}"] += 1
            counts[f"reason_code:{row.get('reason_code') or 'UNCLASSIFIED'}"] += 1
            rows.append(
                {
                    "review_case_id": row["review_case_id"],
                    "case_type": row["case_type"],
                    "priority": row["priority"],
                    "reason_code": row["reason_code"],
                    "source_version_id": row["source_version_id"],
                    "source_document_number": row["source_document_number"],
                    "artifact_key": row["artifact_key"],
                    "artifact_locator": row["artifact_locator"],
                    "source_span_present": bool(row["source_span_text"]),
                    "requires_user_decision": row["requires_user_decision"] == "true",
                    "machine_audit_class": audit_class,
                    "verification_status": "UNKNOWN",
                    "normative_graph_eligible": False,
                }
            )
    counts["temporal_end_bound_unknown"] = len(rows)
    return rows, counts


def _write_jsonl(path: Path, rows: list[dict]) -> str:
    temporary_path = None
    try:
        with tempfile.NamedTemporaryFile(
            "w", encoding="utf-8", dir=path.parent, delete=False
        ) as handle:
            temporary_path = Path(handle.name)
            for row in rows:
                _write_line(handle, row)
            handle.flush()
            os.fsync(handle.fileno())
        temporary_path.replace(path)
    finally:
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)
    return _sha256(path)


def build_pre_review_audit(
    packet_dir: str | Path,
    relation_dir: str | Path,
    output_dir: str | Path,
    *,
    project_root: str | Path = ".",
    endpoint_manifest: str | Path | None = None,
    endpoint_resolutions: str | Path | None = None,
) -> dict:
    """Gom kiểm tra cơ học và gap nguồn mà không ghi quyết định reviewer."""

    root = Path(project_root).resolve()
    packet_dir = _resolve(root, str(packet_dir))
    relation_dir = _resolve(root, str(relation_dir))
    output_dir = _resolve(root, str(output_dir))
    output_dir.mkdir(parents=True, exist_ok=True)
    manifest_path = _resolve(root, str(endpoint_manifest)) if endpoint_manifest else None
    resolution_path = _resolve(root, str(endpoint_resolutions)) if endpoint_resolutions else None
    relation_run = _load_json(relation_dir / "run.json")
    resolutions = _endpoint_resolutions(resolution_path, relation_run["snapshot_cutoff"])
    packet_run, packet_cases, packet_counts = _load_packet_rows(root, packet_dir)
    relation_rows, endpoint_catalog, relation_counts = _relation_audit(
        root, relation_dir, manifest_path, resolutions
    )
    temporal_rows, temporal_counts = _temporal_audit(root, packet_run)
    relation_by_id = {row["relation_candidate_id"]: row for row in relation_rows}
    for case in packet_cases:
        relation = relation_by_id.get(case["subject_id"])
        if relation is not None and relation["official_endpoint_evidence"] is not None:
            case["supplemental_endpoint_evidence"] = relation["official_endpoint_evidence"]
            packet_counts["supplemental_endpoint_evidence"] += 1

    outputs = {
        "pre_review_cases.jsonl": _write_jsonl(output_dir / "pre_review_cases.jsonl", packet_cases),
        "relation_false_negative_audit.jsonl": _write_jsonl(
            output_dir / "relation_false_negative_audit.jsonl", relation_rows
        ),
        "temporal_unknown_audit.jsonl": _write_jsonl(
            output_dir / "temporal_unknown_audit.jsonl", temporal_rows
        ),
    }
    catalog_path = output_dir / "official_endpoint_fallback_catalog.json"
    _write_json(catalog_path, endpoint_catalog)
    outputs[catalog_path.name] = _sha256(catalog_path)
    failed_cases = packet_counts["machine_preflight:FAIL"]
    run = {
        "schema_version": 1,
        "status": "READY_FOR_INDEPENDENT_REVIEW" if failed_cases == 0 else "PREFLIGHT_FAILED",
        "review_batch_id": packet_run["review_batch_id"],
        "packet_dir": packet_dir.relative_to(root).as_posix(),
        "packet_run_sha256": _sha256(packet_dir / "run.json"),
        "relation_dir": relation_dir.relative_to(root).as_posix(),
        "endpoint_manifest": (
            manifest_path.relative_to(root).as_posix() if manifest_path is not None else None
        ),
        "endpoint_resolutions": (
            {
                "path": resolution_path.relative_to(root).as_posix(),
                "sha256": _sha256(resolution_path),
            }
            if resolution_path is not None
            else None
        ),
        "counts": {
            "packet": dict(sorted(packet_counts.items())),
            "relation": dict(sorted(relation_counts.items())),
            "temporal": dict(sorted(temporal_counts.items())),
        },
        "worksheets_regeneration_required": failed_cases > 0,
        "human_decision_fields_written": 0,
        "selection_verification_status": "CANDIDATE_ONLY",
        "normative_graph_eligible": False,
        "output_sha256": outputs,
    }
    _write_json(output_dir / "run.json", run)
    return run


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("packet_dir")
    parser.add_argument("relation_dir")
    parser.add_argument("output_dir")
    parser.add_argument("--project-root", default=".")
    parser.add_argument("--endpoint-manifest")
    parser.add_argument("--endpoint-resolutions")
    args = parser.parse_args(argv)
    try:
        result = build_pre_review_audit(
            args.packet_dir,
            args.relation_dir,
            args.output_dir,
            project_root=args.project_root,
            endpoint_manifest=args.endpoint_manifest,
            endpoint_resolutions=args.endpoint_resolutions,
        )
    except (OSError, TypeError, ValueError) as error:
        parser.exit(1, f"error: {error}\n")
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
