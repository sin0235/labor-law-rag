"""Chọn evidence C1 theo vai trò, issue, đường đi và ngân sách token."""

from __future__ import annotations

import hashlib
import math
import re
from collections.abc import Callable
from datetime import date, timedelta
from itertools import pairwise
from typing import Any, NoReturn
from urllib.parse import urlsplit

from labor_law_rag.indexing.metadata import _parse_header
from labor_law_rag.temporal.eligibility import query_plan_sha256
from labor_law_rag.temporal.interval_coverage import merge_intervals, uncovered_segments
from labor_law_rag.temporal.support_evidence import SUPPORT_TYPES


class C1EvidenceError(ValueError):
    """Lỗi packet evidence C1 hoặc ánh xạ nguồn."""


_SOURCE_ROLE_CUES = {
    "DEFINITION_SCOPE": re.compile(
        r"\b(?:được hiểu là|được gọi là|là sự thỏa thuận|là việc|phạm vi điều chỉnh|"
        r"đối tượng áp dụng)\b",
        re.IGNORECASE,
    ),
    "CONDITION_EXCEPTION": re.compile(
        r"\btrừ trường hợp\b|\bđiều kiện\b.{0,100}\b(?:là|gồm|bao gồm|phải|được)\b|"
        r"\btrường hợp\b.{0,100}\b(?:thì|được|phải|không được|có quyền|được hưởng)\b",
        re.IGNORECASE | re.DOTALL,
    ),
    "PROCEDURE_BENEFIT": re.compile(
        r"\bhồ sơ\s+(?:gồm|bao gồm|được nộp|nộp)\b|"
        r"\b(?:người lao động|người sử dụng lao động|cơ quan)\b.{0,100}"
        r"\b(?:nộp|gửi|tiếp nhận|giải quyết|trả kết quả)\b|"
        r"\b(?:mức hưởng|mức trợ cấp|được hưởng|thời hạn giải quyết|được trợ cấp)\b|"
        r"\bcó\s+(?:trách nhiệm|nghĩa vụ)\s+(?:chi\s+)?trả\s+trợ cấp\b|"
        r"\b(?:tiền lương|thời gian làm việc)\s+để\s+tính\s+trợ cấp\b",
        re.IGNORECASE | re.DOTALL,
    ),
    "TRANSITION": re.compile(
        r"\b(?:điều khoản chuyển tiếp|quy định chuyển tiếp|chuyển tiếp|"
        r"tiếp tục thực hiện|tiếp tục áp dụng|tiếp tục được hưởng)\b",
        re.IGNORECASE,
    ),
    "DETAIL_GUIDANCE": re.compile(
        r"\b(?:quy định chi tiết|hướng dẫn thi hành|hướng dẫn thực hiện)\b",
        re.IGNORECASE,
    ),
}
_ROLE_CUE_POLICY = "c1_source_role_cues_v4"
_BENEFIT_REGIMES = re.compile(
    r"\btrợ\s+cấp\s+(thất\s+nghiệp|thôi\s+việc|mất\s+việc)(?:\s+làm)?\b",
    re.IGNORECASE,
)
_MAX_SELECTION_STATES = 256


def _fail(message: str) -> NoReturn:
    raise C1EvidenceError(message)


def _benefit_regimes(text: str) -> set[str]:
    return {
        " ".join(match.group(1).casefold().split()) for match in _BENEFIT_REGIMES.finditer(text)
    }


def build_source_role_assignments(
    query_plan: dict,
    units: list[dict],
    eligible_entity_ids_by_issue: dict[str, frozenset[str]],
    source_proof_by_entity: dict[str, dict],
    seed_entity_ids_by_issue: dict[str, set[str]],
) -> tuple[dict[str, dict[str, list[str]]], dict[str, list[dict]]]:
    """Gán role định tuyến từ nguồn đã xác minh hoặc seed retrieval trực tiếp."""
    assignments_by_issue = {}
    proofs_by_issue = {}
    units_by_entity = {}
    for unit in units:
        if (
            unit.get("unit_type") in {"PROVISION_VERSION", *SUPPORT_TYPES}
            and unit.get("source_entity_type") in {"PROVISION_VERSION", *SUPPORT_TYPES.values()}
            and isinstance(unit.get("source_entity_id"), str)
        ):
            units_by_entity.setdefault(unit["source_entity_id"], []).append(unit)
    for rows in units_by_entity.values():
        rows.sort(key=lambda row: row["unit_id"])

    for issue in query_plan.get("issues", []):
        issue_id = issue["issue_id"]
        eligible = eligible_entity_ids_by_issue.get(issue_id, frozenset())
        required = set(issue.get("required_evidence_roles", []))
        requested_benefits = _benefit_regimes(issue.get("text", ""))
        assignments = {}
        proofs = []
        seeds = seed_entity_ids_by_issue.get(issue_id, set())
        reference_scope_is_unavailable = (
            "explicit_document_refs" not in issue
            and "explicit_provision_refs" not in issue
            and bool(
                query_plan.get("explicit_document_refs")
                or query_plan.get("explicit_provision_refs")
            )
        )
        contextual_reference = bool(
            issue.get("explicit_provision_refs")
        ) and not _has_target_reference(issue, query_plan)
        for entity_id in sorted(eligible):
            source_units = units_by_entity.get(entity_id, [])
            source_proof = source_proof_by_entity.get(entity_id)
            if not source_units or (
                not isinstance(source_proof, dict)
                and not all(unit.get("unit_type") in SUPPORT_TYPES for unit in source_units)
            ):
                continue
            entity_roles = set()
            for unit in source_units:
                source_text = unit.get("text_raw")
                if unit.get("unit_type") in SUPPORT_TYPES:
                    if isinstance(issue.get("legal_interval"), dict):
                        support_role = (
                            "CHANGE_EVENT"
                            if unit["unit_type"] == "LEGISLATIVE_ACTION"
                            else "RELATION_SUPPORT"
                        )
                        entity_roles.add(support_role)
                        proofs.append(
                            {
                                "source_entity_id": entity_id,
                                "unit_id": unit["unit_id"],
                                "roles": [support_role],
                                "assignment_basis": "VERIFIED_HISTORY_SUPPORT",
                                "policy_version": _ROLE_CUE_POLICY,
                                "content_hash": unit["content_hash"],
                                "source_span": unit["provenance"]["source_span"],
                            }
                        )
                    continue
                if (
                    not isinstance(source_proof, dict)
                    or not isinstance(source_text, str)
                    or hashlib.sha256(source_text.encode("utf-8")).hexdigest()
                    != source_proof.get("version_content_sha256")
                ):
                    continue
                source_benefits = _benefit_regimes(source_text)
                if (
                    requested_benefits
                    and source_benefits
                    and requested_benefits.isdisjoint(source_benefits)
                ):
                    continue
                resolved_reference = _resolved_seed_reference(issue, unit)
                if (
                    (entity_id in seeds or isinstance(resolved_reference, dict))
                    and "DIRECT_RULE" in required
                    and not reference_scope_is_unavailable
                    and (contextual_reference or resolved_reference is not _UNMATCHED_REFERENCE)
                ):
                    entity_roles.add("DIRECT_RULE")
                    proofs.append(
                        {
                            "source_entity_id": entity_id,
                            "unit_id": unit["unit_id"],
                            "roles": ["DIRECT_RULE"],
                            "assignment_basis": (
                                "FUSED_SEED" if entity_id in seeds else "RESOLVED_REFERENCE"
                            ),
                            "policy_version": _ROLE_CUE_POLICY,
                            "content_hash": unit["content_hash"],
                            "source_span": None,
                            "resolved_reference": None
                            if resolved_reference is _UNMATCHED_REFERENCE
                            else resolved_reference,
                        }
                    )
                if not source_text.strip():
                    continue
                for role, pattern in _SOURCE_ROLE_CUES.items():
                    if role not in required:
                        continue
                    match = pattern.search(source_text)
                    if match is None or _reference_only_cue(source_text, match):
                        continue
                    entity_roles.add(role)
                    proofs.append(
                        {
                            "source_entity_id": entity_id,
                            "unit_id": unit["unit_id"],
                            "roles": [role],
                            "assignment_basis": "SOURCE_CUE",
                            "policy_version": _ROLE_CUE_POLICY,
                            "content_hash": unit["content_hash"],
                            "source_span": {
                                "start": match.start(),
                                "end": match.end(),
                                "text": match.group(0),
                            },
                        }
                    )
            if entity_roles:
                assignments[entity_id] = sorted(entity_roles)
        assignments_by_issue[issue_id] = assignments
        proofs_by_issue[issue_id] = proofs
    return assignments_by_issue, proofs_by_issue


_UNMATCHED_REFERENCE = object()


def _reference_span(reference: dict) -> dict | None:
    span = reference.get("source_span")
    if not isinstance(span, dict):
        return None
    start, end, text = span.get("start"), span.get("end"), span.get("text")
    if type(start) is not int or type(end) is not int or not isinstance(text, str):
        return None
    return {"start": start, "end": end, "text": text}


def _reference_key(value: object) -> str | None:
    if not isinstance(value, str) or not value.strip():
        return None
    return " ".join(value.casefold().split())


def _target_provision_references(issue: dict, query_plan: dict | None = None) -> list[dict]:
    """Lọc locator thuộc phạm vi ý hỏi; bỏ viện dẫn kế thừa từ phần dẫn nhập."""
    references = (
        issue.get("explicit_provision_refs", query_plan.get("explicit_provision_refs", []))
        if query_plan is not None
        else issue.get("explicit_provision_refs", [])
    )
    span = issue.get("source_span")
    if (
        not isinstance(span, dict)
        or type(span.get("start")) is not int
        or type(span.get("end")) is not int
    ):
        return list(references)
    return [
        reference
        for reference in references
        if (reference_span := _reference_span(reference)) is None
        or span["start"] <= reference_span["start"] < reference_span["end"] <= span["end"]
    ]


def _has_target_reference(issue: dict, query_plan: dict) -> bool:
    """Locator trong ý hỏi khóa target; viện dẫn kế thừa từ dẫn nhập chỉ là bối cảnh."""
    return bool(_target_provision_references(issue, query_plan))


def _resolved_seed_reference(issue: dict, unit: dict) -> dict | None | object:
    """Gắn DIRECT_RULE của seed với văn bản và nhánh quy định đã phân giải."""
    document_refs = issue.get("explicit_document_refs", [])
    provision_refs = issue.get("explicit_provision_refs", [])
    if not isinstance(document_refs, list) or not isinstance(provision_refs, list):
        return _UNMATCHED_REFERENCE
    if not document_refs and not provision_refs:
        return None

    header = unit.get("context_header")
    if not isinstance(header, str):
        return _UNMATCHED_REFERENCE
    document, _, structure = _parse_header(header)
    document_number = document.get("number") if isinstance(document, dict) else None
    source_document_key = _reference_key(document_number)
    source_path = structure.get("path") if isinstance(structure, dict) else None
    if source_document_key is None or not isinstance(source_path, list):
        return _UNMATCHED_REFERENCE

    if provision_refs:
        document_numbers = {
            key
            for reference in document_refs
            if isinstance(reference, dict)
            if (key := _reference_key(reference.get("number"))) is not None
        }
        matches = []
        for reference in provision_refs:
            if not isinstance(reference, dict):
                continue
            target_path = reference.get("path")
            if (
                not isinstance(target_path, list)
                or not target_path
                or not all(isinstance(part, str) and part for part in target_path)
                or not target_path[0].startswith("ARTICLE:")
            ):
                continue
            try:
                article_index = source_path.index(target_path[0])
            except ValueError:
                continue
            if source_path[article_index : article_index + len(target_path)] != target_path:
                continue
            target_document = _reference_key(reference.get("document_number"))
            if target_document is None and len(document_numbers) == 1:
                target_document = next(iter(document_numbers))
            if target_document != source_document_key:
                continue
            span = _reference_span(reference)
            if span is None:
                continue
            matches.append(
                {
                    "kind": "PROVISION",
                    "document_number": document_number,
                    "path": list(target_path),
                    "source_span": span,
                }
            )
        if not matches:
            return _UNMATCHED_REFERENCE
        matches.sort(
            key=lambda row: (
                -len(row["path"]),
                row["source_span"]["start"],
                row["source_span"]["end"],
            )
        )
        return matches[0]

    matches = [
        reference
        for reference in document_refs
        if isinstance(reference, dict)
        and _reference_key(reference.get("number")) == source_document_key
    ]
    if not matches:
        return _UNMATCHED_REFERENCE
    matches.sort(
        key=lambda reference: (
            ref_span["start"] if (ref_span := _reference_span(reference)) is not None else -1
        )
    )
    span = _reference_span(matches[0])
    if span is None:
        return _UNMATCHED_REFERENCE
    return {"kind": "DOCUMENT", "document_number": document_number, "source_span": span}


def _reference_only_cue(text: str, match: re.Match) -> bool:
    """Bỏ cue ngắn khi chính nó chỉ nằm trong câu dẫn chiếu sang điều khác."""
    before = text[max(0, match.start() - 48) : match.start()]
    after = text[match.end() : min(len(text), match.end() + 48)]
    return bool(
        re.search(r"\b(?:theo|căn cứ|quy định tại|được nêu tại)\s*$", before, re.IGNORECASE)
        and re.search(
            r"\b(?:(?:tại|ở|theo)\s+)?(?:Điều|Khoản|Điểm)\s+\d+",
            after,
            re.IGNORECASE,
        )
    )


def _citation(node: dict, metadata: dict) -> dict | None:
    document = metadata.get("document")
    if node.get("unit_type") == "RELATION_SUMMARY" and not isinstance(document, dict):
        document = next(
            (row for row in metadata.get("document_references", []) if row.get("role") == "SOURCE"),
            None,
        )
    structure = metadata.get("structure")
    provenance = node.get("provenance")
    if not isinstance(document, dict) or not isinstance(structure, dict):
        return None
    if not isinstance(provenance, dict):
        return None
    number, title = document.get("number"), document.get("title")
    path = structure.get("path")
    support = node.get("unit_type") in SUPPORT_TYPES
    version_id, url = node.get("version_id"), provenance.get("official_source_url")
    if support and not path:
        path = [provenance.get("source_locator")]
    if (
        (number is not None and (not isinstance(number, str) or not number.strip()))
        or not isinstance(title, str)
        or not title.strip()
        or not isinstance(path, list)
        or not path
        or any(not isinstance(item, str) or not item.strip() for item in path)
        or (not support and (not isinstance(version_id, str) or not version_id))
        or not isinstance(url, str)
    ):
        return None
    parsed = urlsplit(url)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        return None
    return {
        "document_number": number,
        "title": title,
        "locator": " > ".join(str(item) for item in path),
        "version_id": version_id,
        "url": url,
        **(
            {"entity_type": node["source_entity_type"], "entity_id": node["source_entity_id"]}
            if support
            else {}
        ),
    }


def _required_slots(query_plan: dict) -> set[tuple[str, str]]:
    issues = query_plan.get("issues")
    if not isinstance(issues, list) or not issues:
        _fail("C1 cần QueryPlan có ít nhất một issue")
    result = set()
    issue_ids = set()
    for issue in issues:
        if not isinstance(issue, dict):
            _fail("QueryPlan issue phải là object")
        issue_id = issue.get("issue_id")
        if not isinstance(issue_id, str) or not issue_id or issue_id in issue_ids:
            _fail("QueryPlan issue_id thiếu hoặc trùng")
        issue_ids.add(issue_id)
        roles = issue.get("required_evidence_roles")
        if not isinstance(roles, list) or not roles:
            role = issue.get("evidence_role")
            roles = [role] if isinstance(role, str) and role else []
        if any(not isinstance(role, str) or not role for role in roles):
            _fail(f"{issue_id} có required_evidence_roles không hợp lệ")
        result.update((issue_id, role) for role in roles)
    return result


def _interval_targets(query_plan: dict) -> dict[str, tuple[date, date]]:
    targets = {}
    for issue in query_plan["issues"]:
        interval = issue.get("legal_interval")
        if interval is None:
            continue
        try:
            start = date.fromisoformat(interval["start"])
            end = date.fromisoformat(interval["end"]) + timedelta(days=1)
        except (KeyError, TypeError, ValueError) as error:
            _fail(f"issue {issue['issue_id']} có legal_interval không hợp lệ: {error}")
        if end <= start:
            _fail(f"issue {issue['issue_id']} có legal_interval sai thứ tự")
        targets[issue["issue_id"]] = (start, end)
    return targets


def _validated_segments(row: dict, issue_id: str, target: tuple[date, date] | None) -> list[dict]:
    value = row.get("applicable_segments")
    if target is None:
        if value not in (None, []):
            _fail("point-date evidence không được mang interval segment")
        return []
    if not isinstance(value, list) or not value:
        _fail(f"interval evidence {row.get('evidence_id')} thiếu applicable_segments")
    normalized = []
    for segment in value:
        if not isinstance(segment, dict) or set(segment) != {
            "issue_id",
            "start_inclusive",
            "end_exclusive",
        }:
            _fail("applicable segment sai schema")
        if segment.get("issue_id") != issue_id:
            _fail("applicable segment gắn sai issue")
        try:
            start = date.fromisoformat(segment["start_inclusive"])
            end = date.fromisoformat(segment["end_exclusive"])
        except (TypeError, ValueError) as error:
            _fail(f"applicable segment có ngày không hợp lệ: {error}")
        if start < target[0] or end > target[1] or start >= end:
            _fail("applicable segment nằm ngoài legal_interval")
        normalized.append((start, end))
    if normalized != sorted(normalized) or any(
        previous[1] > following[0] for previous, following in pairwise(normalized)
    ):
        _fail("applicable segments không được sắp xếp hoặc bị chồng lấn")
    return [
        {
            "issue_id": issue_id,
            "start_inclusive": start.isoformat(),
            "end_exclusive": end.isoformat(),
        }
        for start, end in normalized
    ]


def _validated_packets(
    query_plan: dict, issue_packets: list[dict]
) -> tuple[dict, list[dict], dict[str, str]]:
    issues = {row["issue_id"] for row in query_plan["issues"]}
    interval_targets = _interval_targets(query_plan)
    packet_issues = set()
    nodes = {}
    source_bindings = {}
    paths = []
    unsupported = {}
    for packet in issue_packets:
        issue_id = packet.get("issue_id") if isinstance(packet, dict) else None
        if not isinstance(issue_id, str) or issue_id not in issues or issue_id in packet_issues:
            _fail("graph packet có issue_id thiếu, ngoài QueryPlan hoặc trùng")
        packet_issues.add(issue_id)
        if packet.get("status") == "UNSUPPORTED":
            reason = packet.get("reason_code")
            if not isinstance(reason, str) or not reason:
                _fail(f"graph packet unsupported thiếu reason cho issue {issue_id}")
            unsupported[issue_id] = reason
            continue
        evidence_nodes, packet_paths = packet.get("evidence_nodes"), packet.get("paths")
        discovery_paths = packet.get("discovery_paths", [])
        if (
            not isinstance(evidence_nodes, list)
            or not isinstance(packet_paths, list)
            or not isinstance(discovery_paths, list)
        ):
            _fail("graph packet thiếu evidence_nodes hoặc paths")
        for row in evidence_nodes:
            evidence_id = row.get("evidence_id") if isinstance(row, dict) else None
            roles, scoped_issues = row.get("roles"), row.get("issue_ids")
            if (
                not isinstance(evidence_id, str)
                or not evidence_id
                or not isinstance(row.get("unit_id"), str)
                or row.get("source_entity_type")
                not in {"PROVISION_VERSION", *SUPPORT_TYPES.values()}
                or not isinstance(row.get("text_raw"), str)
                or not row["text_raw"].strip()
                or not isinstance(roles, list)
                or any(not isinstance(role, str) or not role for role in roles)
                or not isinstance(scoped_issues, list)
                or issue_id not in scoped_issues
                or any(value not in issues for value in scoped_issues)
            ):
                _fail("graph evidence thiếu source, role hoặc issue binding")
            segments = _validated_segments(
                row,
                issue_id,
                interval_targets.get(issue_id),
            )
            for field in (
                "unit_id",
                "source_entity_type",
                "source_entity_id",
                "version_id",
                "text_raw",
                "content_hash",
                "provenance",
            ):
                previous = source_bindings.get((evidence_id, field))
                if previous is not None and previous != row.get(field):
                    _fail(f"evidence {evidence_id} đổi source binding giữa issue")
                source_bindings[(evidence_id, field)] = row.get(field)
            node_key = (issue_id, evidence_id)
            current = nodes.get(node_key)
            if current is not None and (
                current["roles"] != roles
                or current.get("origin") != row.get("origin")
                or bool(current.get("discovery_only")) != bool(row.get("discovery_only"))
            ):
                _fail(f"evidence {evidence_id} có role/origin không nhất quán trong issue")
            nodes[node_key] = {
                **row,
                "roles": list(roles),
                "issue_ids": [issue_id],
                **({"applicable_segments": segments} if segments else {}),
                "base_evidence_id": evidence_id,
                "issue_id": issue_id,
            }
        proof_versions = set()
        discovery_versions = set()
        for path, is_discovery in [
            *((path, False) for path in packet_paths),
            *((path, True) for path in discovery_paths),
        ]:
            if not isinstance(path, dict):
                _fail("graph path phải là object")
            path_id, refs, steps = path.get("path_id"), path.get("node_refs"), path.get("steps")
            if (
                not isinstance(path_id, str)
                or not path_id
                or not isinstance(refs, list)
                or not isinstance(steps, list)
                or not steps
            ):
                _fail("graph path thiếu ID, node_refs hoặc steps")
            if is_discovery:
                # Discovery chỉ đưa node đích vào singleton, không yêu cầu mọi provision
                # trung gian chiếm slot evidence khi quota proof đã hết.
                target = refs[-1]
                target_id = target.get("entity_id") if isinstance(target, dict) else None
                if not any(
                    key[0] == issue_id and node.get("source_entity_id") == target_id
                    for key, node in nodes.items()
                ):
                    _fail(f"discovery path {path_id} thiếu evidence của node đích")
                discovery_versions.add(target_id)
                continue
            version_ids = {
                ref.get("entity_id")
                for ref in [*refs, *path.get("support_entity_refs", [])]
                if isinstance(ref, dict)
                and ref.get("entity_type") in {"PROVISION_VERSION", *SUPPORT_TYPES.values()}
            }
            node_keys = sorted(
                key
                for key, node in nodes.items()
                if key[0] == issue_id and node.get("source_entity_id") in version_ids
            )
            mapped_versions = {nodes[key]["source_entity_id"] for key in node_keys}
            if not node_keys or version_ids != mapped_versions:
                _fail(f"path {path_id} thiếu evidence cho một provision endpoint")
            proof_versions.update(mapped_versions)
            # Self-reference vẫn ở packet audit, không tạo path chỉ có một endpoint nội dung.
            if len(mapped_versions) < 2:
                continue
            paths.append(
                {
                    "issue_id": issue_id,
                    "path_id": path_id,
                    "node_keys": node_keys,
                    "edge_ids": [step.get("edge_id") for step in steps],
                    "relation_types": [step.get("edge_type") for step in steps],
                    "raw": path,
                }
            )
        discovery_only_versions = discovery_versions - proof_versions
        if discovery_only_versions:
            for key, node in nodes.items():
                if (
                    key[0] == issue_id
                    and node.get("origin") == "EXPANSION"
                    and node.get("source_entity_id") in discovery_only_versions
                ):
                    node["discovery_only"] = True
    if packet_issues != issues:
        _fail("C1 graph packet coverage thiếu một hoặc nhiều issue")
    return nodes, paths, unsupported


def _projection_entries(node_keys: list[tuple[str, str]], nodes: dict) -> list[dict]:
    """Dùng chung nguồn đã bind nếu cùng roles; giữ segments HISTORY theo từng issue."""
    groups = {}
    order = []
    for node_key in node_keys:
        node = nodes[node_key]
        segments = tuple(
            (row["issue_id"], row["start_inclusive"], row["end_exclusive"])
            for row in node.get("applicable_segments", [])
        )
        group_key = (
            node["base_evidence_id"],
            tuple(sorted(node["roles"])),
            segments,
        )
        if group_key not in groups:
            group = {
                "text": node["text_raw"],
                "roles": list(group_key[1]),
                "issue_ids": [node_key[0]],
                "citation": node["citation"],
                "node_keys": [],
            }
            if segments:
                group["applicable_segments"] = [
                    {
                        "issue_id": issue_id,
                        "start_inclusive": start,
                        "end_exclusive": end,
                    }
                    for issue_id, start, end in segments
                ]
            groups[group_key] = group
            order.append(group_key)
        group = groups[group_key]
        if node_key[0] not in group["issue_ids"]:
            group["issue_ids"].append(node_key[0])
        group["node_keys"].append(node_key)
    return [
        {
            "evidence_id": f"E{index}",
            **groups[key],
            "issue_ids": sorted(groups[key]["issue_ids"]),
        }
        for index, key in enumerate(order, start=1)
    ]


def _reference_requirements(
    query_plan: dict,
    metadata: dict,
    nodes: dict,
    eligibility_context=None,
    *,
    target_only: bool = False,
) -> list[dict]:
    """Phủ target bằng unit toàn phạm vi hoặc đủ các nhánh con có trong corpus."""
    requirements = []
    for issue in query_plan["issues"]:
        references = (
            _target_provision_references(issue)
            if target_only
            else issue.get("explicit_provision_refs", [])
        )
        for reference in references:
            number = reference.get("document_number")
            target = reference.get("path")
            if not number or not isinstance(target, list) or not target:
                continue
            matching = {}
            ineligible_members = set()
            for unit_id, row in metadata.items():
                if row.get("unit_type", "PROVISION_VERSION") != "PROVISION_VERSION":
                    continue
                document = row.get("document") or {}
                path = (row.get("structure") or {}).get("path") or []
                if _reference_key(document.get("number")) != _reference_key(number):
                    continue
                if target[0] not in path:
                    continue
                scoped = path[path.index(target[0]) :]
                if scoped[: len(target)] == target:
                    status = (
                        eligibility_context.decision_status_by_issue_entity.get(
                            (issue["issue_id"], row.get("source_entity_id"))
                        )
                        if eligibility_context is not None
                        else None
                    )
                    if status == "FALSE":
                        ineligible_members.add(unit_id)
                    else:
                        matching[unit_id] = scoped
            paths = sorted({tuple(path) for path in matching.values()}, key=lambda p: (len(p), p))
            required_paths = [
                path
                for path in paths
                if not any(
                    path[: len(parent)] == parent for parent in paths if len(parent) < len(path)
                )
            ] or [tuple(target)]
            for required_path in required_paths:
                members = {
                    unit_id for unit_id, path in matching.items() if tuple(path) == required_path
                }
                requirements.append(
                    {
                        "issue_id": issue["issue_id"],
                        "document_number": number,
                        "path": list(target),
                        "required_unit_path": list(required_path),
                        "availability": (
                            "IN_CORPUS"
                            if matching
                            else "NOT_APPLICABLE"
                            if ineligible_members
                            else "MISSING_FROM_CORPUS"
                        ),
                        "node_keys": {
                            key
                            for key, node in nodes.items()
                            if key[0] == issue["issue_id"]
                            and node["unit_id"] in members
                            and node.get("unit_type") == "PROVISION_VERSION"
                        },
                    },
                )
    return requirements


def select_c1_evidence(
    query_plan: dict,
    issue_packets: list[dict],
    reranked_candidates: list[dict],
    metadata_by_unit_id: dict[str, dict],
    units_by_id: dict[str, dict],
    *,
    token_budget: int,
    render_evidence_body: Callable[[list[dict]], str],
    count_evidence_body_tokens: Callable[[list[dict]], int],
    eligibility_context=None,
) -> dict:
    """Phủ vai trò bắt buộc, rồi bổ sung nội dung liên quan khi câu hỏi chưa khóa locator."""
    if type(token_budget) is not int or token_budget <= 0:
        _fail("token_budget phải là số nguyên dương")
    if not callable(render_evidence_body) or not callable(count_evidence_body_tokens):
        _fail("C1 cần renderer và bộ đếm token evidence đã khóa")
    if eligibility_context is not None:
        from .graph import QueryEligibilityContext

        if not isinstance(
            eligibility_context, QueryEligibilityContext
        ) or eligibility_context.query_plan_sha256 != query_plan_sha256(query_plan):
            _fail("eligibility context của selector khác QueryPlan")
    if (
        not isinstance(reranked_candidates, list)
        or not isinstance(metadata_by_unit_id, dict)
        or not isinstance(units_by_id, dict)
    ):
        _fail("C1 candidate hoặc metadata mapping không hợp lệ")
    nodes, paths, unsupported = _validated_packets(query_plan, issue_packets)
    required = _required_slots(query_plan)
    interval_targets = _interval_targets(query_plan)
    broad_issue_ids = {
        issue["issue_id"]
        for issue in query_plan["issues"]
        if not _has_target_reference(issue, query_plan)
    }
    general_issue_ids = {
        issue["issue_id"]
        for issue in query_plan["issues"]
        if issue["issue_id"] in broad_issue_ids
        and issue["issue_id"] not in interval_targets
        and re.search(
            r"\b(?:khi nào|trường hợp nào|các trường hợp)\b", issue["text"], re.IGNORECASE
        )
    }

    scores = {}
    for row in reranked_candidates:
        if not isinstance(row, dict):
            _fail("reranked candidate phải là object")
        unit_id, entity_id, score = (
            row.get("unit_id"),
            row.get("source_entity_id"),
            row.get("reranker_score"),
        )
        if (
            not isinstance(unit_id, str)
            or not isinstance(entity_id, str)
            or isinstance(score, bool)
            or not isinstance(score, (int, float))
            or not math.isfinite(score)
        ):
            _fail("reranked candidate thiếu ID hoặc score hữu hạn")
        if unit_id in scores:
            _fail("reranked candidate unit_id trùng")
        scores[unit_id] = {"source_entity_id": entity_id, "score": float(score)}

    usable = {}
    diagnostics = []
    for node_key, node in nodes.items():
        issue_id, evidence_id = node_key
        unit = units_by_id.get(node["unit_id"])
        if (
            not isinstance(unit, dict)
            or unit.get("unit_type") not in {"PROVISION_VERSION", *SUPPORT_TYPES}
            or unit.get("source_entity_type") != node.get("source_entity_type")
            or unit.get("source_entity_id") != node.get("source_entity_id")
            or unit.get("text_raw") != node.get("text_raw")
            or unit.get("content_hash") != node.get("content_hash")
            or unit.get("provenance") != node.get("provenance")
            or unit.get("temporal") != node.get("temporal")
        ):
            _fail(f"evidence {evidence_id} khác logical unit đã nạp")
        retrieval_text = unit.get("retrieval_text")
        if not isinstance(retrieval_text, str) or hashlib.sha256(
            retrieval_text.encode("utf-8")
        ).hexdigest() != unit.get("content_hash"):
            _fail(f"evidence {evidence_id} thiếu retrieval_text/content hash hợp lệ")
        ranked = scores.get(node["unit_id"])
        if ranked is None or ranked["source_entity_id"] != node["source_entity_id"]:
            diagnostics.append(
                {
                    "issue_id": issue_id,
                    "evidence_id": evidence_id,
                    "reason_code": "RERANK_BINDING_MISSING",
                }
            )
            continue
        metadata = metadata_by_unit_id.get(node["unit_id"])
        citation = _citation(node, metadata) if isinstance(metadata, dict) else None
        if not isinstance(metadata, dict) or citation is None:
            diagnostics.append(
                {
                    "issue_id": issue_id,
                    "evidence_id": evidence_id,
                    "reason_code": "MISSING_SOURCE_CITATION",
                }
            )
            continue
        usable[node_key] = {
            **node,
            "retrieval_text": retrieval_text,
            "citation": citation,
            "reranker_score": ranked["score"],
            "article_scope": bool(
                metadata.get("structure", {}).get("path", [])
                and metadata["structure"]["path"][-1].startswith("ARTICLE:")
            ),
        }

    atoms = []
    atom_keys = set()
    for node_key, node in usable.items():
        if node.get("origin") == "SEED" or node.get("discovery_only"):
            key = (node_key[0], None, (node_key,))
            if key not in atom_keys:
                atom_keys.add(key)
                atoms.append({"issue_id": node_key[0], "path_id": None, "node_keys": [node_key]})
    for path in paths:
        if any(node_key not in usable for node_key in path["node_keys"]):
            diagnostics.append(
                {
                    "issue_id": path["issue_id"],
                    "path_id": path["path_id"],
                    "reason_code": "PATH_SOURCE_CITATION_MISSING",
                }
            )
            continue
        key = (path["issue_id"], path["path_id"], tuple(path["node_keys"]))
        if key not in atom_keys:
            atom_keys.add(key)
            atoms.append(
                {
                    "issue_id": path["issue_id"],
                    "path_id": path["path_id"],
                    "node_keys": path["node_keys"],
                }
            )

    reference_requirements = _reference_requirements(
        query_plan,
        metadata_by_unit_id,
        usable,
        eligibility_context,
        target_only=True,
    )
    search_reference_requirements = [
        row for row in reference_requirements if row["issue_id"] not in unsupported
    ]

    def reference_progress(requirement: dict, selected_keys: list) -> float:
        keys = requirement["node_keys"].intersection(selected_keys)
        target = interval_targets.get(requirement["issue_id"])
        if target is None:
            return float(bool(keys))
        spans = [
            (date.fromisoformat(row["start_inclusive"]), date.fromisoformat(row["end_exclusive"]))
            for key in keys
            for row in usable[key].get("applicable_segments", [])
            if row["issue_id"] == requirement["issue_id"]
        ]
        missing_days = sum((end - start).days for start, end in uncovered_segments(target, spans))
        return 1 - missing_days / (target[1] - target[0]).days

    selected: list[tuple[str, str]] = []
    selected_path_keys = set()
    selected_paths = []
    covered_roles = set()
    covered_intervals = {slot: [] for slot in required if slot[0] in interval_targets}
    token_count = 0

    def candidate_rows(keys: list[tuple[str, str]]) -> list[dict]:
        return [
            {"evidence_id": row["evidence_id"], "text": row["text"]}
            for row in _projection_entries(keys, usable)
        ]

    body_token_counts = {}

    def count_body_tokens(rows: list[dict]) -> int:
        # Nhiều path có cùng projection; chỉ tokenize một lần trong lượt chọn này.
        key = tuple((row["evidence_id"], row["text"]) for row in rows)
        if key not in body_token_counts:
            rendered = render_evidence_body(rows)
            count = count_evidence_body_tokens(rows)
            if not isinstance(rendered, str) or type(count) is not int or count < 0:
                _fail("evidence renderer hoặc tokenizer trả kết quả không hợp lệ")
            body_token_counts[key] = count
        return body_token_counts[key]

    def atom_coverage(atom: dict) -> tuple[float, set, dict]:
        new_roles = set()
        new_intervals = {}
        gain = 0.0
        additions_by_slot = {}
        for key in atom["node_keys"]:
            node = usable[key]
            for role in node["roles"]:
                slot = (atom["issue_id"], role)
                if slot not in required:
                    continue
                if atom["issue_id"] not in interval_targets:
                    if slot not in covered_roles:
                        new_roles.add(slot)
                    continue
                segments = [
                    (
                        date.fromisoformat(row["start_inclusive"]),
                        date.fromisoformat(row["end_exclusive"]),
                    )
                    for row in node.get("applicable_segments", [])
                    if row["issue_id"] == atom["issue_id"]
                ]
                if segments:
                    additions_by_slot.setdefault(slot, []).extend(segments)
        gain += len(new_roles)
        for slot, additions in additions_by_slot.items():
            target = interval_targets[slot[0]]
            previous = merge_intervals(covered_intervals[slot])
            combined = merge_intervals([*previous, *additions])
            old_days = sum((end - start).days for start, end in previous)
            new_days = sum((end - start).days for start, end in combined)
            delta_days = max(0, new_days - old_days)
            if delta_days:
                new_intervals[slot] = combined
                target_days = (target[1] - target[0]).days
                gain += delta_days / target_days
        return gain, new_roles, new_intervals

    def complete_slots(roles: set, intervals: dict) -> set:
        result = set(roles)
        for slot, target in (
            (slot, interval_targets[slot[0]]) for slot in required if slot[0] in interval_targets
        ):
            spans = intervals.get(slot, [])
            if not uncovered_segments(target, spans):
                result.add(slot)
        return result

    issue_order = {issue["issue_id"]: index for index, issue in enumerate(query_plan["issues"])}
    required_slot_order = [
        (issue["issue_id"], role)
        for issue in query_plan["issues"]
        for role in issue.get(
            "required_evidence_roles",
            [issue["evidence_role"]] if issue.get("evidence_role") else [],
        )
        if (issue["issue_id"], role) in required and issue["issue_id"] not in unsupported
    ]
    article_keys_by_issue = {
        issue_id: {
            key
            for key, node in usable.items()
            if key[0] == issue_id
            and node["origin"] == "SEED"
            and node["article_scope"]
            and "DIRECT_RULE" in node["roles"]
        }
        for issue_id in general_issue_ids
    }

    def advance_coverage(atom: dict, roles: set, intervals: dict) -> tuple[set, dict]:
        next_roles = set(roles)
        next_intervals = {slot: list(spans) for slot, spans in intervals.items()}
        additions_by_slot = {}
        for key in atom["node_keys"]:
            node = usable[key]
            for role in node["roles"]:
                slot = (atom["issue_id"], role)
                if slot not in required:
                    continue
                if atom["issue_id"] not in interval_targets:
                    next_roles.add(slot)
                else:
                    additions_by_slot.setdefault(slot, []).extend(
                        (
                            date.fromisoformat(row["start_inclusive"]),
                            date.fromisoformat(row["end_exclusive"]),
                        )
                        for row in node.get("applicable_segments", [])
                        if row["issue_id"] == atom["issue_id"]
                    )
        for slot, additions in additions_by_slot.items():
            next_intervals[slot] = merge_intervals([*next_intervals.get(slot, []), *additions])
        return next_roles, next_intervals

    def slot_progress(slot: tuple[str, str], roles: set, intervals: dict) -> float:
        if slot[0] not in interval_targets:
            return float(slot in roles)
        target = interval_targets[slot[0]]
        target_days = (target[1] - target[0]).days
        missing_days = sum(
            (end - start).days for start, end in uncovered_segments(target, intervals.get(slot, []))
        )
        return (target_days - missing_days) / target_days

    def coverage_progress(roles: set, intervals: dict) -> float:
        return sum(slot_progress(slot, roles, intervals) for slot in required_slot_order)

    best_partial: dict[str, Any] | None = None
    best_progress = -1.0
    search_states_examined = 0
    search_limit_hit = False
    solution: dict[str, Any] | None = None

    def search(
        current: list[tuple[str, str]],
        path_keys: set,
        paths_used: list[dict],
        roles: set,
        intervals: dict,
        current_tokens: int,
    ) -> bool:
        nonlocal best_partial, best_progress, search_states_examined, search_limit_hit, solution
        if search_states_examined >= _MAX_SELECTION_STATES:
            search_limit_hit = True
            return False
        search_states_examined += 1

        progress = coverage_progress(roles, intervals) + sum(
            reference_progress(row, current) for row in search_reference_requirements
        )
        partial_score = min(
            (usable[key]["reranker_score"] for key in current), default=float("-inf")
        )
        best_score = (
            min(
                (usable[key]["reranker_score"] for key in best_partial["selected"]),
                default=float("-inf"),
            )
            if best_partial
            else float("-inf")
        )
        if (progress, partial_score) > (best_progress, best_score):
            best_progress = progress
            best_partial = {
                "selected": list(current),
                "path_keys": set(path_keys),
                "paths": list(paths_used),
                "roles": set(roles),
                "intervals": {slot: list(spans) for slot, spans in intervals.items()},
                "token_count": current_tokens,
            }

        slot = next(
            (slot for slot in required_slot_order if slot not in complete_slots(roles, intervals)),
            None,
        )
        article_issue_id = None
        missing_reference = (
            next(
                (
                    row
                    for row in search_reference_requirements
                    if reference_progress(row, current) < 1
                ),
                None,
            )
            if slot is None
            else None
        )
        if slot is None:
            article_issue_id = next(
                (
                    issue["issue_id"]
                    for issue in query_plan["issues"]
                    if article_keys_by_issue.get(issue["issue_id"])
                    and not article_keys_by_issue[issue["issue_id"]].intersection(current)
                ),
                None,
            )
        if slot is None and article_issue_id is None and missing_reference is None:
            solution = {
                "selected": list(current),
                "path_keys": set(path_keys),
                "paths": list(paths_used),
                "roles": set(roles),
                "intervals": {slot: list(spans) for slot, spans in intervals.items()},
                "token_count": current_tokens,
            }
            return True

        target_issue_id = (
            slot[0]
            if slot is not None
            else missing_reference["issue_id"]
            if missing_reference is not None
            else article_issue_id
        )
        options = []
        for atom in atoms:
            if atom["issue_id"] != target_issue_id:
                continue
            path_key = (atom["issue_id"], atom["path_id"])
            if atom["path_id"] is not None and path_key in path_keys:
                continue
            if missing_reference is not None and reference_progress(
                missing_reference, [*current, *atom["node_keys"]]
            ) <= reference_progress(missing_reference, current):
                continue
            if (
                slot is None
                and missing_reference is None
                and not article_keys_by_issue[article_issue_id].intersection(atom["node_keys"])
            ):
                continue
            added = [key for key in atom["node_keys"] if key not in current]
            if not added and atom["path_id"] is None:
                continue
            next_roles, next_intervals = advance_coverage(atom, roles, intervals)
            if slot is not None and slot_progress(
                slot, next_roles, next_intervals
            ) <= slot_progress(slot, roles, intervals):
                continue
            added.sort(
                key=lambda key: (
                    -usable[key]["reranker_score"],
                    usable[key]["unit_id"],
                    key[1],
                )
            )
            proposal = [*current, *added]
            body_rows = candidate_rows(proposal)
            proposed_tokens = count_body_tokens(body_rows)
            if proposed_tokens > token_budget:
                continue
            branch_score = min(usable[key]["reranker_score"] for key in atom["node_keys"])
            stable_ids = tuple(
                sorted((usable[key]["unit_id"], key[1]) for key in atom["node_keys"])
            )
            options.append(
                (
                    -branch_score,
                    proposed_tokens,
                    stable_ids,
                    issue_order[atom["issue_id"]],
                    atom["path_id"] or "",
                    tuple(added),
                    atom,
                    proposal,
                    next_roles,
                    next_intervals,
                    proposed_tokens,
                )
            )
        options.sort(key=lambda option: option[:6])
        for option in options:
            atom, proposal, next_roles, next_intervals, proposed_tokens = option[6:]
            next_path_keys = set(path_keys)
            next_paths = list(paths_used)
            if atom["path_id"] is not None:
                path_key = (atom["issue_id"], atom["path_id"])
                next_path_keys.add(path_key)
                next_paths.append(
                    next(path for path in paths if (path["issue_id"], path["path_id"]) == path_key)
                )
            if search(
                proposal,
                next_path_keys,
                next_paths,
                next_roles,
                next_intervals,
                proposed_tokens,
            ):
                return True
            if search_limit_hit:
                return False
        return False

    mandatory_found = search([], set(), [], covered_roles, covered_intervals, 0)
    chosen = (
        solution
        or best_partial
        or {
            "selected": [],
            "path_keys": set(),
            "paths": [],
            "roles": set(),
            "intervals": covered_intervals,
            "token_count": 0,
        }
    )
    selected = chosen["selected"]
    selected_path_keys = chosen["path_keys"]
    selected_paths = chosen["paths"]
    covered_roles = chosen["roles"]
    covered_intervals = chosen["intervals"]
    token_count = chosen["token_count"]

    while mandatory_found:
        options = []
        covered_texts = [(key[0], " ".join(usable[key]["text_raw"].split())) for key in selected]
        for atom in atoms:
            path_key = (atom["issue_id"], atom["path_id"])
            if atom["path_id"] is not None and path_key in selected_path_keys:
                continue
            added = [key for key in atom["node_keys"] if key not in selected]
            if not added and atom["path_id"] is None:
                continue
            added.sort(
                key=lambda key: (
                    -usable[key]["reranker_score"],
                    usable[key]["unit_id"],
                    key[1],
                )
            )
            proposal = [*selected, *added]
            body_rows = candidate_rows(proposal)
            proposed_tokens = count_body_tokens(body_rows)
            if proposed_tokens > token_budget:
                continue
            marginal, new_roles, new_intervals = atom_coverage(atom)
            # Vai trò đã phủ không đồng nghĩa câu hỏi chung chỉ cần một Khoản/Điểm.
            # Bổ sung seed đã bind nguồn/rerank nếu còn nội dung chưa có trong issue.
            path_support = atom["path_id"] is not None and (
                not any(path["issue_id"] == atom["issue_id"] for path in selected_paths)
                or any(usable[key].get("unit_type") in SUPPORT_TYPES for key in added)
            )
            direct_support = path_support or (
                atom["path_id"] is None
                and atom["issue_id"] in broad_issue_ids
                and any(
                    (
                        "DIRECT_RULE" in usable[key]["roles"]
                        or usable[key].get("discovery_only")
                        or usable[key].get("unit_type") in SUPPORT_TYPES
                    )
                    and not any(
                        " ".join(usable[key]["text_raw"].split()) in text
                        for issue_id, text in covered_texts
                        if issue_id == atom["issue_id"]
                    )
                    for key in added
                )
            )
            if marginal <= 0 and not direct_support:
                continue
            delta = proposed_tokens - token_count
            score = sum(usable[key]["reranker_score"] for key in added)
            mean_score = score / len(added) if added else float("-inf")
            options.append(
                (
                    # Logit chỉ xếp hạng; dấu âm không phải bằng chứng không liên quan.
                    -marginal,
                    # Câu hỏi liệt kê ưu tiên Điều ngay khi phủ role để không tự
                    # chiếm budget bằng Khoản rồi bỏ mất căn cứ tổng quát vừa đủ.
                    -int(
                        (marginal <= 0 or atom["issue_id"] in general_issue_ids)
                        and any(usable[key]["article_scope"] for key in added)
                    ),
                    -mean_score,
                    proposed_tokens,
                    delta,
                    atom["issue_id"],
                    atom["path_id"] or "",
                    tuple(added),
                    atom,
                    proposal,
                    proposed_tokens,
                    new_roles,
                    new_intervals,
                )
            )
        if not options:
            break
        options.sort(key=lambda option: option[:8])
        best = options[0]
        atom, proposal, token_count, new_roles, new_intervals = (
            best[8],
            best[9],
            best[10],
            best[11],
            best[12],
        )
        selected.extend(key for key in proposal if key not in selected)
        covered_roles.update(new_roles)
        covered_intervals.update(new_intervals)
        if atom["path_id"] is not None:
            path_key = (atom["issue_id"], atom["path_id"])
            selected_path_keys.add(path_key)
            selected_paths.append(
                next(path for path in paths if (path["issue_id"], path["path_id"]) == path_key)
            )

    covered = complete_slots(covered_roles, covered_intervals)
    missing = sorted(required - covered)
    possible_roles = set()
    possible_intervals = {slot: [] for slot in covered_intervals}
    for node_key, node in usable.items():
        issue_id = node_key[0]
        for role in node["roles"]:
            slot = (issue_id, role)
            if slot not in required:
                continue
            if issue_id not in interval_targets:
                possible_roles.add(slot)
                continue
            possible_intervals[slot].extend(
                (
                    date.fromisoformat(row["start_inclusive"]),
                    date.fromisoformat(row["end_exclusive"]),
                )
                for row in node.get("applicable_segments", [])
                if row["issue_id"] == issue_id
            )
    possible = complete_slots(
        possible_roles,
        {slot: merge_intervals(spans) for slot, spans in possible_intervals.items()},
    )
    status = "READY" if required and not missing else "INSUFFICIENT_EVIDENCE"
    missing_references = [
        {key: value for key, value in row.items() if key != "node_keys"}
        for row in reference_requirements
        if reference_progress(row, selected) < 1
    ]
    reason_code = None
    if missing:
        if unsupported:
            reason_code = min(unsupported.values())
        else:
            reason_code = (
                "MANDATORY_PROOF_OVER_BUDGET"
                if any(slot in possible for slot in missing)
                else "HISTORY_COVERAGE_GAP"
                if any(slot[0] in interval_targets for slot in missing)
                else "MISSING_REQUIRED_EVIDENCE_ROLE"
            )
    selection_incomplete = search_limit_hit or (
        bool(missing) and all(slot in possible for slot in missing)
    )
    if selection_incomplete:
        status, reason_code = "INSUFFICIENT_EVIDENCE", "CONTEXT_SELECTION_INCOMPLETE"
        incomplete_issues = {issue_id for issue_id, _ in missing} | {
            issue_id
            for issue_id, article_keys in article_keys_by_issue.items()
            if search_limit_hit and article_keys and article_keys.intersection(selected) == set()
        }
        diagnostics.append(
            {
                "reason_code": reason_code,
                "issue_ids": [
                    issue["issue_id"]
                    for issue in query_plan["issues"]
                    if issue["issue_id"] in incomplete_issues
                ],
                "states_examined": search_states_examined,
                "state_limit": _MAX_SELECTION_STATES,
                "search_exhausted": not search_limit_hit,
                "limit_reached": search_limit_hit,
            }
        )
    if missing_references:
        status = "INSUFFICIENT_EVIDENCE"
        if not missing:
            reason_code = (
                "CONTEXT_SELECTION_INCOMPLETE"
                if search_limit_hit or all(row["node_keys"] for row in reference_requirements)
                else "MISSING_REFERENCED_EVIDENCE"
            )
        diagnostics.extend(
            {"reason_code": "MISSING_REFERENCED_EVIDENCE", **row} for row in missing_references
        )
    # READY không được che việc budget chỉ giữ một trường hợp hẹp của câu hỏi
    # liệt kê khi pool đã có Điều tổng quát đủ nguồn nhưng không thể đưa vào.
    if status == "READY":
        for issue_id in (issue["issue_id"] for issue in query_plan["issues"]):
            article_keys = article_keys_by_issue.get(issue_id, set())
            if article_keys and not any(key in selected for key in article_keys):
                status, reason_code = "INSUFFICIENT_EVIDENCE", "GENERAL_COVERAGE_OVER_BUDGET"
                diagnostics.append({"issue_id": issue_id, "reason_code": reason_code})
    for issue_id, role in missing:
        if issue_id not in interval_targets:
            continue
        target = interval_targets[issue_id]
        spans = merge_intervals(covered_intervals[(issue_id, role)])
        gaps = uncovered_segments(target, spans)
        diagnostics.append(
            {
                "issue_id": issue_id,
                "role": role,
                "reason_code": "HISTORY_COVERAGE_GAP",
                "required_segment": {
                    "start_inclusive": target[0].isoformat(),
                    "end_exclusive": target[1].isoformat(),
                },
                "covered_segments": [
                    {"start_inclusive": start.isoformat(), "end_exclusive": end.isoformat()}
                    for start, end in spans
                ],
                "missing_segments": [
                    {"start_inclusive": start.isoformat(), "end_exclusive": end.isoformat()}
                    for start, end in gaps
                ],
            }
        )

    selected_article_keys = [
        key
        for issue in query_plan["issues"]
        for key in selected
        if key in article_keys_by_issue.get(issue["issue_id"], set())
    ]
    selected_article_key_set = set(selected_article_keys)
    selected_for_projection = [
        *selected_article_keys,
        *(key for key in selected if key not in selected_article_key_set),
    ]
    entries = _projection_entries(selected_for_projection, usable)
    context_evidence = []
    for row in entries:
        projected = {
            field: row[field] for field in ("evidence_id", "text", "roles", "issue_ids", "citation")
        }
        if row.get("applicable_segments"):
            projected["applicable_segments"] = row["applicable_segments"]
        context_evidence.append(projected)
    evidence_body_rows = [
        {"evidence_id": row["evidence_id"], "text": row["text"]} for row in entries
    ]
    evidence_body = render_evidence_body(evidence_body_rows)
    token_count = count_body_tokens(evidence_body_rows)
    if type(token_count) is not int or token_count < 0 or token_count > token_budget:
        _fail("GeneratorContext evidence body vượt token budget")
    key_to_context_id = {
        node_key: row["evidence_id"] for row in entries for node_key in row["node_keys"]
    }

    projected_paths = []
    internal_paths = []
    for path in selected_paths:
        projected_paths.append(
            {
                "path_id": f"{path['issue_id']}:{path['path_id']}",
                "issue_ids": [path["issue_id"]],
                "evidence_ids": [key_to_context_id[key] for key in path["node_keys"]],
                "edge_ids": list(path["edge_ids"]),
                "relation_types": list(path["relation_types"]),
            }
        )
        internal_paths.append({"issue_id": path["issue_id"], "path": path["raw"]})

    issue_context = []
    used_fact_ids = set()
    for issue in query_plan["issues"]:
        fact_ids = list(issue.get("case_fact_ids", []))
        used_fact_ids.update(fact_ids)
        interval = issue.get("legal_interval")
        issue_context.append(
            {
                "issue_id": issue["issue_id"],
                "text": issue.get("text", query_plan["question"]),
                "evidence_role": issue.get("evidence_role"),
                "required_evidence_roles": issue.get(
                    "required_evidence_roles",
                    [issue.get("evidence_role")] if issue.get("evidence_role") else [],
                ),
                "time_basis": issue.get("time_basis"),
                "legal_as_of": issue.get("legal_as_of"),
                "legal_interval": (
                    {"start": interval["start"], "end": interval["end"]}
                    if isinstance(interval, dict)
                    else None
                ),
                "case_fact_ids": fact_ids,
            }
        )
    case_facts = []
    for fact in query_plan.get("case_facts", []):
        fact_id = fact.get("case_fact_id")
        if fact_id not in used_fact_ids:
            continue
        kind, value = fact.get("type"), fact.get("value")
        fact_text = f"{kind}: {value}" if isinstance(kind, str) and kind else str(value)
        case_facts.append({"fact_id": fact_id, "text": fact_text})

    context = {
        "schema_version": 1,
        "system": "C1",
        "question": query_plan["question"],
        "legal_as_of": query_plan.get("legal_as_of"),
        "case_facts": case_facts,
        "issues": issue_context,
        "evidence": context_evidence,
        "evidence_path": projected_paths,
    }
    from labor_law_rag.generation.context import validate_generator_context

    try:
        validate_generator_context(context)
    except ValueError as error:
        _fail(f"GeneratorContext không hợp lệ: {error}")

    selected_evidence = [
        {
            **usable[node_key],
            "issue_id": node_key[0],
            "generator_evidence_id": key_to_context_id[node_key],
        }
        for node_key in selected_for_projection
    ]
    return {
        "status": status,
        "reason_code": reason_code,
        "token_count": token_count,
        "token_budget": token_budget,
        "covered_issue_roles": sorted(covered),
        "missing_issue_roles": missing,
        "diagnostics": diagnostics,
        "selected_evidence": selected_evidence,
        "selected_paths": internal_paths,
        "evidence_body": evidence_body,
        "generator_context": context,
    }
