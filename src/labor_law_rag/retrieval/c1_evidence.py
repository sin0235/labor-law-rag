"""Chọn evidence C1 theo vai trò, issue, đường đi và ngân sách token."""

from __future__ import annotations

import hashlib
import json
import math
import re
from collections.abc import Callable
from datetime import date, timedelta
from itertools import pairwise
from urllib.parse import urlsplit

from labor_law_rag.indexing.metadata import _parse_header
from labor_law_rag.temporal.interval_coverage import merge_intervals, uncovered_segments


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
        r"\b(?:mức hưởng|mức trợ cấp|được hưởng|thời hạn giải quyết)\b",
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
_ROLE_CUE_POLICY = "c1_source_role_cues_v2"
DEFAULT_SELECTOR_CONFIG = {
    "selector_policy_version": "c1-bounded-feasibility-v1",
    "max_search_states": 4096,
    "max_token_evaluations": 4096,
}


def validate_selector_config(config: dict | None) -> dict:
    if config is None:
        return dict(DEFAULT_SELECTOR_CONFIG)
    if not isinstance(config, dict) or set(config) != set(DEFAULT_SELECTOR_CONFIG):
        _fail("selector config sai schema")
    if config["selector_policy_version"] != DEFAULT_SELECTOR_CONFIG["selector_policy_version"]:
        _fail("selector_policy_version không được hỗ trợ")
    for field in ("max_search_states", "max_token_evaluations"):
        if type(config[field]) is not int or not 1 <= config[field] <= 4096:
            _fail(f"{field} phải là số nguyên trong [1, 4096]")
    return dict(config)


def _selection_sha256(value) -> str:
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()
    ).hexdigest()


def _fail(message: str) -> None:
    raise C1EvidenceError(message)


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
            unit.get("unit_type") == "PROVISION_VERSION"
            and unit.get("source_entity_type") == "PROVISION_VERSION"
            and isinstance(unit.get("source_entity_id"), str)
        ):
            units_by_entity.setdefault(unit["source_entity_id"], []).append(unit)
    for rows in units_by_entity.values():
        rows.sort(key=lambda row: row["unit_id"])

    for issue in query_plan.get("issues", []):
        issue_id = issue["issue_id"]
        eligible = eligible_entity_ids_by_issue.get(issue_id, frozenset())
        required = set(issue.get("required_evidence_roles", []))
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
        for entity_id in sorted(eligible):
            source_units = units_by_entity.get(entity_id, [])
            source_proof = source_proof_by_entity.get(entity_id)
            if not source_units or not isinstance(source_proof, dict):
                continue
            entity_roles = set()
            for unit in source_units:
                source_text = unit.get("text_raw")
                if not isinstance(source_text, str) or hashlib.sha256(
                    source_text.encode("utf-8")
                ).hexdigest() != source_proof.get("version_content_sha256"):
                    continue
                resolved_reference = _resolved_seed_reference(issue, unit)
                if (
                    entity_id in seeds
                    and "DIRECT_RULE" in required
                    and not reference_scope_is_unavailable
                    and (resolved_reference is not _UNMATCHED_REFERENCE)
                ):
                    entity_roles.add("DIRECT_RULE")
                    proofs.append(
                        {
                            "source_entity_id": entity_id,
                            "unit_id": unit["unit_id"],
                            "roles": ["DIRECT_RULE"],
                            "assignment_basis": "FUSED_SEED",
                            "policy_version": _ROLE_CUE_POLICY,
                            "content_hash": unit["content_hash"],
                            "source_span": None,
                            "resolved_reference": resolved_reference,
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
            _reference_span(reference)["start"] if _reference_span(reference) is not None else -1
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
    structure = metadata.get("structure")
    provenance = node.get("provenance")
    if not isinstance(document, dict) or not isinstance(structure, dict):
        return None
    if not isinstance(provenance, dict):
        return None
    number, title = document.get("number"), document.get("title")
    path = structure.get("path")
    version_id, url = node.get("version_id"), provenance.get("official_source_url")
    if (
        not isinstance(number, str)
        or not number.strip()
        or not isinstance(title, str)
        or not title.strip()
        or not isinstance(path, list)
        or not path
        or any(not isinstance(item, str) or not item.strip() for item in path)
        or not isinstance(version_id, str)
        or not version_id
        or not isinstance(url, str)
    ):
        return None
    parsed = urlsplit(url)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        return None
    return {
        "document_number": number,
        "title": title,
        "locator": " > ".join(path),
        "version_id": version_id,
        "url": url,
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


def _provision_slots(query_plan: dict) -> dict:
    """Internal coverage slots; public diagnostics retain issue/role pairs."""
    result = {}
    for issue in query_plan["issues"]:
        if "DIRECT_RULE" not in issue.get("required_evidence_roles", [issue.get("evidence_role")]):
            continue
        for reference in issue.get("explicit_provision_refs", []):
            path = reference.get("path", reference.get("provision_path"))
            number = _reference_key(reference.get("document_number"))
            if not isinstance(path, list) or not path:
                _fail("explicit provision target thiếu path")
            key = (issue["issue_id"], "DIRECT_RULE", _selection_sha256([number, path]))
            result[key] = (number, path)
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
        if issue_id not in issues or issue_id in packet_issues:
            _fail("graph packet có issue_id thiếu, ngoài QueryPlan hoặc trùng")
        packet_issues.add(issue_id)
        if packet.get("status") == "UNSUPPORTED":
            reason = packet.get("reason_code")
            if not isinstance(reason, str) or not reason:
                _fail(f"graph packet unsupported thiếu reason cho issue {issue_id}")
            unsupported[issue_id] = reason
            continue
        evidence_nodes, packet_paths = packet.get("evidence_nodes"), packet.get("paths")
        if not isinstance(evidence_nodes, list) or not isinstance(packet_paths, list):
            _fail("graph packet thiếu evidence_nodes hoặc paths")
        for row in evidence_nodes:
            evidence_id = row.get("evidence_id") if isinstance(row, dict) else None
            roles, scoped_issues = row.get("roles"), row.get("issue_ids")
            if (
                not isinstance(evidence_id, str)
                or not evidence_id
                or not isinstance(row.get("unit_id"), str)
                or row.get("source_entity_type") != "PROVISION_VERSION"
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
                current["roles"] != roles or current.get("origin") != row.get("origin")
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
        for path in packet_paths:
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
            version_ids = {
                ref.get("entity_id")
                for ref in refs
                if isinstance(ref, dict) and ref.get("entity_type") == "PROVISION_VERSION"
            }
            node_keys = sorted(
                key
                for key, node in nodes.items()
                if key[0] == issue_id and node.get("source_entity_id") in version_ids
            )
            mapped_versions = {nodes[key]["source_entity_id"] for key in node_keys}
            if not node_keys or version_ids != mapped_versions:
                _fail(f"path {path_id} thiếu evidence cho một provision endpoint")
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
    if packet_issues != issues:
        _fail("C1 graph packet coverage thiếu một hoặc nhiều issue")
    return nodes, paths, unsupported


def _projection_entries(node_keys: list[tuple[str, str]], nodes: dict) -> list[dict]:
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
            node_key[0],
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
        group["node_keys"].append(node_key)
    return [
        {
            "evidence_id": f"E{index}",
            **groups[key],
            "issue_ids": sorted(groups[key]["issue_ids"]),
        }
        for index, key in enumerate(order, start=1)
    ]


class _SelectionLimit(Exception):
    pass


class _FeasibilitySearch:
    """Bounded atom search; token costs are never assumed additive or monotone."""

    def __init__(
        self,
        atoms,
        nodes,
        required,
        targets,
        config,
        budget,
        renderer,
        counter,
        provision_slots=None,
    ):
        self.nodes = nodes
        provision_slots = provision_slots or {}
        self.required = required | set(provision_slots)
        self.node_slots = {}
        for key, node in nodes.items():
            slots = {(key[0], role) for role in node["roles"]}
            if "DIRECT_RULE" in node["roles"]:
                source_path = node["citation"]["locator"].split(" > ")
                for slot, (number, path) in provision_slots.items():
                    if slot[0] != key[0] or (
                        number is not None
                        and number != _reference_key(node["citation"]["document_number"])
                    ):
                        continue
                    if path[0] in source_path:
                        start = source_path.index(path[0])
                        if source_path[start : start + len(path)] == path:
                            slots.add(slot)
            self.node_slots[key] = slots
        self.targets = targets
        self.config = config
        self.budget = budget
        self.renderer = renderer
        self.counter = counter
        self.states = set()
        self.tokens = {}
        self.limit = None
        self.pruned = 0
        self.fallback = False
        self.proof_basis = None
        self.node_order = lambda key: (
            -nodes[key]["reranker_score"],
            key[0],
            nodes[key]["source_entity_id"],
            nodes[key]["unit_id"],
            key[1],
        )
        self.atoms = sorted(atoms, key=self.atom_order)
        self.suffix_keys = [set() for _ in range(len(self.atoms) + 1)]
        for index in range(len(self.atoms) - 1, -1, -1):
            self.suffix_keys[index] = self.suffix_keys[index + 1] | set(
                self.atoms[index]["node_keys"]
            )

    def coverage(self, keys):
        roles = set()
        intervals = {slot: [] for slot in self.required if slot[0] in self.targets}
        for key in keys:
            node = self.nodes[key]
            for slot in self.node_slots[key]:
                if slot not in self.required:
                    continue
                roles.add(slot)
                if slot in intervals:
                    intervals[slot].extend(
                        (
                            date.fromisoformat(row["start_inclusive"]),
                            date.fromisoformat(row["end_exclusive"]),
                        )
                        for row in node.get("applicable_segments", [])
                    )
        complete = {slot for slot in roles if slot not in intervals}
        gain = float(len(complete))
        for slot, spans in intervals.items():
            intervals[slot] = merge_intervals(spans)
            target = self.targets[slot[0]]
            gain += (
                sum((end - start).days for start, end in intervals[slot])
                / (target[1] - target[0]).days
            )
            if not uncovered_segments(target, intervals[slot]):
                complete.add(slot)
        return gain, complete, roles, intervals

    def atom_order(self, atom):
        keys = atom["node_keys"]
        identity = tuple(
            sorted(
                (
                    key[0],
                    self.nodes[key]["source_entity_id"],
                    atom["path_id"] or "",
                    self.nodes[key]["unit_id"],
                    key[1],
                )
                for key in keys
            )
        )
        return (
            -self.coverage(keys)[0],
            -sum(self.nodes[key]["reranker_score"] for key in keys) / len(keys),
            identity,
        )

    def keys(self, state):
        return sorted(
            {key for index in state for key in self.atoms[index]["node_keys"]},
            key=self.node_order,
        )

    def register(self, state):
        if state not in self.states:
            if len(self.states) >= self.config["max_search_states"]:
                self.limit = "MAX_SEARCH_STATES"
                raise _SelectionLimit
            self.states.add(state)

    def token_count(self, state):
        self.register(state)
        if state not in self.tokens:
            if len(self.tokens) >= self.config["max_token_evaluations"]:
                self.limit = "MAX_TOKEN_EVALUATIONS"
                raise _SelectionLimit
            entries = _projection_entries(self.keys(state), self.nodes)
            rows = [{"evidence_id": row["evidence_id"], "text": row["text"]} for row in entries]
            rendered = self.renderer(rows)
            count = self.counter(rows)
            if not isinstance(rendered, str) or type(count) is not int or count < 0:
                _fail("evidence renderer hoặc tokenizer trả kết quả không hợp lệ")
            self.tokens[state] = count
        return self.tokens[state]

    @staticmethod
    def children(state, start, count):
        return ((*state, index) for index in range(start, count))

    def run(self):
        selected = ()
        self.token_count(selected)
        possible = self.coverage(self.suffix_keys[0])[1]
        try:
            while True:
                keys = self.keys(selected)
                gain, complete, _, _ = self.coverage(keys)
                if self.required <= complete:
                    return selected, possible, "GREEDY_FEASIBLE"
                options = []
                for index, atom in enumerate(self.atoms):
                    if index in selected:
                        continue
                    proposal = tuple(sorted((*selected, index)))
                    added = set(atom["node_keys"]) - set(keys)
                    marginal = self.coverage([*keys, *added])[0] - gain
                    if marginal <= 0:
                        continue
                    relevance = sum(self.nodes[key]["reranker_score"] for key in added) / len(added)
                    options.append((-marginal, -relevance, self.atom_order(atom)[2], proposal))
                chosen = None
                for *_, proposal in sorted(options):
                    if self.token_count(proposal) <= self.budget:
                        chosen = proposal
                        break
                if chosen is None:
                    break
                selected = chosen
            if not self.required <= possible:
                return selected, possible, "ATOM_POOL_COVERAGE_GAP"
            self.fallback = True
            # Enumerate combinations without recursion or pruning by token cost.
            stack = [iter([()])]
            while stack:
                state = next(stack[-1], None)
                if state is None:
                    stack.pop()
                    continue
                self.register(state)
                keys = self.keys(state)
                complete = self.coverage(keys)[1]
                if self.required <= complete and self.token_count(state) <= self.budget:
                    return state, possible, "REPLACEMENT_FEASIBLE"
                start = state[-1] + 1 if state else 0
                if not self.required <= self.coverage(set(keys) | self.suffix_keys[start])[1]:
                    self.pruned += 1
                    continue
                # Even a complete over-budget set may have an in-budget superset.
                stack.append(self.children(state, start, len(self.atoms)))
            self.proof_basis = "EXHAUSTIVE_ATOM_SUBSETS_WITH_SUFFIX_COVERAGE_PRUNING"
            return selected, possible, "EXHAUSTIVE_INFEASIBLE"
        except _SelectionLimit:
            return selected, possible, self.limit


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
    selector_config: dict | None = None,
) -> dict:
    """Chọn atom nguyên vẹn; tìm tổ hợp thay thế với giới hạn tường minh."""
    config = validate_selector_config(selector_config)
    if type(token_budget) is not int or token_budget <= 0:
        _fail("token_budget phải là số nguyên dương")
    if not callable(render_evidence_body) or not callable(count_evidence_body_tokens):
        _fail("C1 cần renderer và bộ đếm token evidence đã khóa")
    if (
        not isinstance(reranked_candidates, list)
        or not isinstance(metadata_by_unit_id, dict)
        or not isinstance(units_by_id, dict)
    ):
        _fail("C1 candidate hoặc metadata mapping không hợp lệ")
    nodes, paths, unsupported = _validated_packets(query_plan, issue_packets)
    required = _required_slots(query_plan)
    interval_targets = _interval_targets(query_plan)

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
            or unit.get("unit_type") != "PROVISION_VERSION"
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
        if citation is None:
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
        }

    atoms = []
    atom_keys = set()
    for node_key, node in usable.items():
        if node.get("origin") == "SEED":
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

    atom_nodes = {key for atom in atoms for key in atom["node_keys"]}
    for key in sorted(set(usable) - atom_nodes):
        diagnostics.append(
            {
                "issue_id": key[0],
                "evidence_id": key[1],
                "reason_code": "NO_USABLE_ATOM",
            }
        )
    atom_exclusions = sorted(diagnostics, key=_selection_sha256)
    search = _FeasibilitySearch(
        atoms,
        usable,
        required,
        interval_targets,
        config,
        token_budget,
        render_evidence_body,
        count_evidence_body_tokens,
        _provision_slots(query_plan),
    )
    state, possible, stop_reason = search.run()
    selected = search.keys(state)
    selected_path_keys = {
        (search.atoms[index]["issue_id"], search.atoms[index]["path_id"])
        for index in state
        if search.atoms[index]["path_id"] is not None
    }
    selected_paths = sorted(
        (path for path in paths if (path["issue_id"], path["path_id"]) in selected_path_keys),
        key=lambda path: (path["issue_id"], path["path_id"]),
    )
    _, covered_slots, _, covered_intervals = search.coverage(selected)
    missing_slots = search.required - covered_slots
    pool_missing_slots = search.required - possible
    missing = sorted({slot[:2] for slot in missing_slots})
    pool_missing = sorted({slot[:2] for slot in pool_missing_slots})
    covered = required - set(missing)
    status = "READY" if required and not missing else "INSUFFICIENT_EVIDENCE"
    reason_code = None
    if missing:
        if unsupported:
            reason_code = min(unsupported.values())
        elif not atoms and diagnostics:
            reason_code = min(row["reason_code"] for row in diagnostics)
        elif pool_missing:
            pool_roles = search.coverage(atom_nodes)[2]
            reason_code = (
                "MISSING_REQUIRED_EVIDENCE_ROLE"
                if any(slot not in pool_roles for slot in pool_missing_slots)
                else "HISTORY_COVERAGE_GAP"
            )
        elif stop_reason == "EXHAUSTIVE_INFEASIBLE":
            reason_code = "MANDATORY_PROOF_OVER_BUDGET"
        else:
            reason_code = "SELECTION_SEARCH_EXHAUSTED"
    selection_trace = {
        "strategy": "GREEDY_THEN_DEPTH_FIRST_COMBINATIONS",
        "fallback_used": search.fallback,
        "search_states": len(search.states),
        "token_evaluations": len(search.tokens),
        "stop_reason": stop_reason,
        "proof_basis": search.proof_basis,
        "pruning": {"suffix_coverage_gap": search.pruned, "token_cost": 0},
        "atom_count": len(atoms),
        "selected_atom_indices": list(state),
        "atoms": [
            {
                "issue_id": atom["issue_id"],
                "path_id": atom["path_id"],
                "node_keys": atom["node_keys"],
            }
            for atom in search.atoms
        ],
        "pool_missing_issue_roles": pool_missing,
        "input_hash_scope": "QUERY_PACKET_UNITS_AND_METADATA",
    }
    for issue_id, role in missing:
        if issue_id not in interval_targets:
            continue
        target = interval_targets[issue_id]
        gaps = merge_intervals(
            [
                gap
                for slot in missing_slots
                if slot[:2] == (issue_id, role)
                for gap in uncovered_segments(target, covered_intervals[slot])
            ]
        )
        spans = uncovered_segments(target, gaps)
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

    entries = _projection_entries(selected, usable)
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
    token_count = search.tokens[state]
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
    from labor_law_rag.generation.support import project_support

    try:
        context = project_support(context, query_plan)
        validate_generator_context(context)
    except ValueError as error:
        _fail(f"GeneratorContext không hợp lệ: {error}")

    selected_evidence = [
        {
            **usable[node_key],
            "issue_id": node_key[0],
            "generator_evidence_id": key_to_context_id[node_key],
        }
        for node_key in selected
    ]
    return {
        "status": status,
        "reason_code": reason_code,
        "token_count": token_count,
        "token_budget": token_budget,
        "selector_policy_version": config["selector_policy_version"],
        "selector_config": config,
        "selector_config_sha256": _selection_sha256(config),
        "input_hashes": {
            "query_plan": _selection_sha256(query_plan),
            "issue_packets": _selection_sha256(issue_packets),
            "reranked_candidates": _selection_sha256(reranked_candidates),
            "metadata_by_unit_id": _selection_sha256(
                {
                    node["unit_id"]: metadata_by_unit_id.get(node["unit_id"])
                    for node in nodes.values()
                }
            ),
            "units_by_id": _selection_sha256(
                {node["unit_id"]: units_by_id[node["unit_id"]] for node in nodes.values()}
            ),
            "evidence_body": hashlib.sha256(evidence_body.encode("utf-8")).hexdigest(),
        },
        "atom_exclusions": atom_exclusions,
        "search_trace": selection_trace,
        "covered_issue_roles": sorted(covered),
        "missing_issue_roles": missing,
        "diagnostics": diagnostics,
        "selected_evidence": selected_evidence,
        "selected_paths": internal_paths,
        "evidence_body": evidence_body,
        "generator_context": context,
    }
