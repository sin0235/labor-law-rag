"""Nạp graph theo snapshot và mở rộng có giới hạn bằng edge đã xác minh.

Module không suy ra hiệu lực pháp luật từ độ gần trong graph. Role định tuyến
chỉ dùng bằng chứng đã bind với nguồn hoặc seed retrieval.
"""

from __future__ import annotations

import copy
import hashlib
import heapq
import json
from collections import Counter, defaultdict, deque
from dataclasses import dataclass
from datetime import date, timedelta
from functools import cached_property
from pathlib import Path
from types import MappingProxyType
from typing import Any

from labor_law_rag.graph.schema import EDGE_ENDPOINTS
from labor_law_rag.temporal.eligibility import (
    QueryEligibilityError,
    _verified_provenance,
    _verified_version_content,
    materialize_eligibility,
    query_plan_sha256,
)
from labor_law_rag.temporal.support_evidence import SUPPORT_TYPES

from .snapshot_validation import SnapshotValidationError, validate_graph

SCHEMA_VERSION = "graph-evidence.m1"
NODE_TYPES = frozenset(
    {"SOURCE_ARTIFACT", "DOCUMENT", "PROVISION_IDENTITY", "PROVISION_VERSION", "LEGISLATIVE_ACTION"}
)

PROVENANCE_EDGES = frozenset(
    {
        "AFFECTS",
        "CREATES_VERSION",
        "ENDS_VERSION",
        "VERSION_SUCCESSION",
        "REFERENCES",
        "DETAILS_OR_GUIDES",
        "DEFINES_OR_EXPLAINS",
        "LEGAL_BASIS",
        "CONSOLIDATES",
    }
)
SEMANTIC_EDGES = frozenset(
    {
        "AFFECTS",
        "CREATES_VERSION",
        "ENDS_VERSION",
        "VERSION_SUCCESSION",
        "REFERENCES",
        "DETAILS_OR_GUIDES",
        "DEFINES_OR_EXPLAINS",
    }
)
DIRECT_ROLES = frozenset(
    {
        "DIRECT_RULE",
        "GUIDANCE",
        "DEFINITION",
        "DEFINITION_SCOPE",
        "DETAIL_GUIDANCE",
        "CONDITION_EXCEPTION",
        "PROCEDURE_BENEFIT",
        "TRANSITION",
    }
)
INCOMING_EDGES = frozenset(
    {
        "HAS_VERSION",
        "STRUCTURAL_PARENT",
        "ASSERTED_BY",
        "DETAILS_OR_GUIDES",
        "DEFINES_OR_EXPLAINS",
        "CREATES_VERSION",
        "ENDS_VERSION",
    }
)
CONTEXT_EDGES = frozenset({"LEGAL_BASIS", "CONSOLIDATES"})


def traversal_policy(
    edge: dict,
    query: dict,
    direction: str,
    *,
    semantic_chain: tuple[str, ...] = (),
) -> str | None:
    """Áp dụng policy LEGAL_STATE; provenance chỉ làm ngữ cảnh cuối đường đi."""
    supported_intents = {"LEGAL_STATE"}
    if query.get("_content_query_scoped") is True:
        supported_intents.update(
            {"APPLICABILITY_WITH_FACTS", "INTERDOCUMENT_APPLICATION", "CHANGE_HISTORY"}
        )
    if query.get("intent") not in supported_intents:
        return "UNSUPPORTED_PROFILE"
    if direction not in {"INCOMING", "OUTGOING"}:
        return "DIRECTION_NOT_ALLOWED"
    incoming_edges = INCOMING_EDGES
    if query.get("_content_query_scoped") is True:
        # Chiều tìm ứng viên không đảo nghĩa quan hệ; witness vẫn giữ source/target gốc.
        incoming_edges = incoming_edges | {"CONTAINS", "REFERENCES"}
    if direction == "INCOMING" and edge["edge_type"] not in incoming_edges:
        return "DIRECTION_NOT_ALLOWED"
    roles = set(query.get("required_evidence_roles", []))
    roles.update(issue["evidence_role"] for issue in query.get("issues", []))
    chains = tuple(tuple(chain) for chain in query.get("required_edge_chains", []))
    chain_allows_edge = any(
        edge["edge_type"] in SEMANTIC_EDGES
        and len(semantic_chain) < len(chain)
        and chain[: len(semantic_chain)] == semantic_chain
        and chain[len(semantic_chain)] == edge["edge_type"]
        for chain in chains
    )
    role_map = (
        {"DETAILS_OR_GUIDES": "DETAIL_GUIDANCE", "DEFINES_OR_EXPLAINS": "DEFINITION_SCOPE"}
        if query.get("_content_query_scoped") is True
        else {"DETAILS_OR_GUIDES": "GUIDANCE", "DEFINES_OR_EXPLAINS": "DEFINITION"}
    )
    role = role_map.get(edge["edge_type"])
    if role and role not in roles and not chain_allows_edge:
        return "EDGE_ROLE_NOT_REQUIRED"
    return None


class GraphInputError(ValueError):
    def __init__(self, reason_code: str, detail: str):
        super().__init__(f"{reason_code}: {detail}")
        self.reason_code = reason_code
        self.detail = detail


@dataclass(frozen=True)
class QueryEligibilityContext:
    """Receipt eligibility đã được temporal.eligibility kiểm tra theo issue và input hash."""

    query_plan_sha256: str
    logical_units_sha256: str
    snapshot_cutoff: str
    receipt_sha256: str
    eligible_entity_ids_by_issue: Any
    decision_status_by_issue_entity: Any
    reviewed_coverage_by_issue_entity: Any
    applicable_segments_by_issue_entity: Any
    source_proof_by_entity: Any


@dataclass
class GraphTraversalBudget:
    max_nodes_examined: int = 2000
    max_edges_examined: int = 10000
    nodes_examined: int = 0
    edges_examined: int = 0


def _canonical_sha256(value: Any) -> str:
    encoded = json.dumps(
        value,
        sort_keys=True,
        ensure_ascii=False,
        separators=(",", ":"),
        allow_nan=False,
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def prepare_query_eligibility_context(
    query_plan: dict,
    units: list[dict],
    applicability_decisions: dict | None,
    *,
    snapshot_cutoff: str,
    units_sha256: str,
) -> QueryEligibilityContext:
    """Xác thực receipt bằng cùng temporal gate mà C1 dùng trước khi xếp hạng."""
    try:
        receipt = materialize_eligibility(
            query_plan,
            units,
            applicability_decisions,
            snapshot_cutoff=snapshot_cutoff,
            units_sha256=units_sha256,
        )
    except QueryEligibilityError as exc:
        raise GraphInputError("INVALID_QUERY_ELIGIBILITY", str(exc)) from exc

    eligible: dict[str, set[str]] = {
        issue["issue_id"]: set() for issue in query_plan.get("issues", [])
    }
    statuses: dict[tuple[str, str], str] = {}
    reviewed_coverage: dict[tuple[str, str], dict] = {}
    applicable_segments: dict[tuple[str, str], tuple[dict[str, str], ...]] = {}
    source_proofs: dict[str, dict] = {}
    source_proof_conflicts: set[str] = set()
    unit_by_entity = {
        unit.get("source_entity_id"): unit
        for unit in units
        if unit.get("source_entity_type") in {"PROVISION_VERSION", *SUPPORT_TYPES.values()}
    }
    raw_rows = (applicability_decisions or {}).get("decisions", [])
    raw_by_key: dict[tuple[Any, Any], dict] = {}
    if not isinstance(raw_rows, list):
        raise GraphInputError("INVALID_QUERY_ELIGIBILITY", "decisions must be a list")
    for source_row in raw_rows:
        if not isinstance(source_row, dict):
            raise GraphInputError("INVALID_QUERY_ELIGIBILITY", "decision row must be an object")
        source_key = (source_row.get("issue_id"), source_row.get("source_entity_id"))
        if source_key in raw_by_key:
            raise GraphInputError("INVALID_QUERY_ELIGIBILITY", "duplicate raw entity decision")
        raw_by_key[source_key] = source_row
    issues_by_id = {issue["issue_id"]: issue for issue in query_plan.get("issues", [])}
    for unit in units:
        if (
            unit.get("source_entity_type") == "PROVISION_VERSION"
            and _verified_version_content(unit)
            and _verified_provenance(unit)
            and isinstance(unit.get("source_content_verification"), dict)
        ):
            proof = unit["source_content_verification"]
            provenance = unit["provenance"]
            bound = {
                key: proof[key]
                for key in (
                    "status",
                    "artifact_id",
                    "artifact_sha256",
                    "source_content_sha256",
                    "version_content_sha256",
                    "source_locator",
                    "verification_basis",
                )
            }
            if bound["artifact_id"] != provenance["artifact_id"]:
                continue
            if bound["artifact_sha256"] != provenance["artifact_sha256"]:
                continue
            if bound["source_content_sha256"] != provenance["source_content_hash"]:
                continue
            if bound["source_locator"] != provenance["source_locator"]:
                continue
            prior = source_proofs.get(unit["source_entity_id"])
            if prior is not None and prior != bound:
                source_proofs.pop(unit["source_entity_id"], None)
                source_proof_conflicts.add(unit["source_entity_id"])
                continue
            if unit["source_entity_id"] not in source_proof_conflicts:
                source_proofs[unit["source_entity_id"]] = bound
    for row in receipt["decisions"]:
        issue_id = row["issue_id"]
        entity_id = row["source_entity_id"]
        key = (issue_id, entity_id)
        if key in statuses and statuses[key] != row["status"]:
            raise GraphInputError("INVALID_QUERY_ELIGIBILITY", "conflicting entity decisions")
        statuses[key] = row["status"]
        if row["status"] == "TRUE":
            eligible[issue_id].add(entity_id)
            source_row = raw_by_key.get(key)
            coverage = source_row.get("reviewed_coverage") if isinstance(source_row, dict) else None
            if isinstance(coverage, dict):
                reviewed_coverage[key] = copy.deepcopy(coverage)
            if (
                isinstance(source_row, dict)
                and entity_id in unit_by_entity
                and isinstance(issues_by_id[issue_id].get("legal_interval"), dict)
            ):
                from labor_law_rag.temporal.eligibility import query_applicable_segments

                try:
                    segments = query_applicable_segments(
                        unit_by_entity[entity_id],
                        issues_by_id[issue_id],
                        source_row,
                        snapshot_cutoff=snapshot_cutoff,
                    )
                except (KeyError, QueryEligibilityError) as exc:
                    raise GraphInputError("INVALID_QUERY_ELIGIBILITY", str(exc)) from exc
                if segments:
                    applicable_segments[key] = tuple(copy.deepcopy(segments))

    return QueryEligibilityContext(
        query_plan_sha256=receipt["query_plan_sha256"],
        logical_units_sha256=receipt["logical_units_sha256"],
        snapshot_cutoff=receipt["snapshot_cutoff"],
        receipt_sha256=_canonical_sha256(receipt),
        eligible_entity_ids_by_issue=MappingProxyType(
            {key: frozenset(value) for key, value in eligible.items()}
        ),
        decision_status_by_issue_entity=MappingProxyType(statuses),
        reviewed_coverage_by_issue_entity=MappingProxyType(reviewed_coverage),
        applicable_segments_by_issue_entity=MappingProxyType(applicable_segments),
        source_proof_by_entity=MappingProxyType(source_proofs),
    )


def _content_query_scope(
    query: dict,
    graph: GraphStore,
    eligibility_context: QueryEligibilityContext | None,
    issue_id: str | None,
) -> tuple[dict, dict] | None:
    """Ràng buộc một issue gốc với receipt đã replay và graph cùng snapshot."""
    if graph.manifest.get("graph_role") != "CONTENT_QUERY_SCOPED":
        return None
    if not isinstance(eligibility_context, QueryEligibilityContext) or not isinstance(
        issue_id, str
    ):
        raise GraphInputError("QUERY_ELIGIBILITY_CONTEXT_REQUIRED", "content graph")
    try:
        plan_hash = query_plan_sha256(query)
    except QueryEligibilityError as exc:
        raise GraphInputError("INVALID_QUERY_PLAN", str(exc)) from exc
    if plan_hash != eligibility_context.query_plan_sha256:
        raise GraphInputError("QUERY_PLAN_BINDING_MISMATCH", issue_id)
    if (
        eligibility_context.logical_units_sha256 != graph.manifest.get("logical_units_sha256")
        or eligibility_context.snapshot_cutoff != graph.manifest.get("snapshot_cutoff")
        or query.get("snapshot_cutoff", eligibility_context.snapshot_cutoff)
        != eligibility_context.snapshot_cutoff
    ):
        raise GraphInputError("QUERY_ELIGIBILITY_BINDING_MISMATCH", issue_id)
    issues = query.get("issues")
    if not isinstance(issues, list):
        raise GraphInputError("INVALID_QUERY_PLAN", "issues")
    matches = [row for row in issues if isinstance(row, dict) and row.get("issue_id") == issue_id]
    if len(matches) != 1:
        raise GraphInputError("UNKNOWN_ISSUE", issue_id)
    issue = matches[0]
    if query.get("intent") not in {
        "LEGAL_STATE",
        "APPLICABILITY_WITH_FACTS",
        "INTERDOCUMENT_APPLICATION",
        "CHANGE_HISTORY",
    }:
        raise GraphInputError("UNSUPPORTED_PROFILE", str(query.get("intent")))
    time_basis = issue.get("time_basis")
    is_point_date = isinstance(time_basis, str) and time_basis.startswith("LEGAL_AS_OF:")
    is_history_interval = (
        isinstance(time_basis, str)
        and time_basis.startswith("LEGAL_INTERVAL:")
        and isinstance(issue.get("legal_interval"), dict)
    )
    if not is_point_date and not is_history_interval:
        raise GraphInputError("UNSUPPORTED_GRAPH_TIME_BASIS", str(time_basis))
    if query.get("intent") == "CHANGE_HISTORY" and not is_history_interval:
        raise GraphInputError("UNSUPPORTED_GRAPH_TIME_BASIS", str(time_basis))
    legal_as_of = issue.get("legal_as_of")
    scoped_query = copy.deepcopy(query)
    scoped_query["_content_query_scoped"] = True
    scoped_query["snapshot_cutoff"] = graph.manifest["snapshot_cutoff"]
    scoped_query["graph_snapshot_id"] = graph.manifest["graph_snapshot_id"]
    scoped_query["legal_as_of"] = legal_as_of
    scoped_query["legal_interval"] = copy.deepcopy(issue.get("legal_interval"))
    scoped_query["issues"] = [copy.deepcopy(issue)]
    scoped_query["required_evidence_roles"] = list(
        dict.fromkeys([*issue.get("required_evidence_roles", []), issue.get("evidence_role")])
    )
    scoped_query["role_assignments"] = query.get("role_assignments", {})
    return scoped_query, issue


def _date(value: Any, name: str) -> date:
    if not isinstance(value, str):
        raise GraphInputError("INVALID_DATE", name)
    try:
        return date.fromisoformat(value)
    except ValueError as exc:
        raise GraphInputError("INVALID_DATE", name) from exc


def _key(row: dict, prefix: str = "") -> tuple[str, str]:
    return (row[f"{prefix}entity_type"], row[f"{prefix}entity_id"])


def _span_ok(row: dict) -> bool:
    start, end = row.get("source_span_start"), row.get("source_span_end")
    return type(start) is int and type(end) is int and 0 <= start < end


def _provenance_ok(row: dict) -> bool:
    return all(
        isinstance(row.get(field), str) and row[field]
        for field in ("artifact_id", "artifact_locator", "source_span_text", "source_content_hash")
    ) and _span_ok(row)


def _edge_link_error(edge: dict, nodes: dict[tuple[str, str], dict]) -> str | None:
    kind = edge["edge_type"]
    source_key = (edge["source_entity_type"], edge["source_entity_id"])
    target_key = (edge["target_entity_type"], edge["target_entity_id"])
    if kind not in EDGE_ENDPOINTS:
        return "UNSUPPORTED_EDGE_TYPE"
    if source_key not in nodes or target_key not in nodes:
        return "MISSING_ENDPOINT"
    sources, targets = EDGE_ENDPOINTS[kind]
    if source_key[0] not in sources or target_key[0] not in targets:
        return "INVALID_ENDPOINT_TYPE"
    source, target = nodes[source_key], nodes[target_key]
    sid, tid = source_key[1], target_key[1]
    if kind == "CONTAINS" and target.get("document_id") != sid:
        return "ENDPOINT_LINK_MISMATCH"
    if kind == "STRUCTURAL_PARENT" and (
        source.get("parent_id") != tid
        or source.get("document_id") != target.get("document_id")
        or sid == tid
    ):
        return "ENDPOINT_LINK_MISMATCH"
    if kind == "HAS_VERSION" and target.get("provision_id") != sid:
        return "ENDPOINT_LINK_MISMATCH"
    if kind == "ASSERTED_BY" and (
        edge.get("artifact_id") != tid or source.get("artifact_id") != tid
    ):
        return "ENDPOINT_LINK_MISMATCH"
    if (
        kind == "AFFECTS"
        and (source.get("target_entity_type"), source.get("target_entity_id")) != target_key
    ):
        return "ENDPOINT_LINK_MISMATCH"
    if kind in {"CREATES_VERSION", "ENDS_VERSION"}:
        field = "creates_version_id" if kind == "CREATES_VERSION" else "ends_version_id"
        transitions = source.get("version_transitions") or [source]
        if not any(row.get(field) == tid for row in transitions):
            return "ENDPOINT_LINK_MISMATCH"
    if kind == "VERSION_SUCCESSION":
        action_id = edge.get("derived_from_action_id", edge.get("via_action_id"))
        action = (
            nodes.get(("LEGISLATIVE_ACTION", action_id)) if isinstance(action_id, str) else None
        )
        if (
            not action
            or action.get("verification_status") != "VERIFIED"
            or not any(
                row.get("ends_version_id") == sid and row.get("creates_version_id") == tid
                for row in (action.get("version_transitions") or [action])
            )
            or source.get("provision_id") != target.get("provision_id")
        ):
            return "UNPROVEN_SUCCESSION"
    if kind in {"REFERENCES", "DETAILS_OR_GUIDES", "DEFINES_OR_EXPLAINS"} and (
        edge.get("source_version_binding_status") != "BOUND" or edge.get("source_version_id") != sid
    ):
        return "UNRESOLVED_SOURCE_BINDING"
    if kind == "DETAILS_OR_GUIDES" and not edge.get("guidance_role"):
        return "MISSING_EDGE_ROLE"
    if kind == "DEFINES_OR_EXPLAINS" and not (
        edge.get("defined_term") and edge.get("definition_scope")
    ):
        return "MISSING_EDGE_ROLE"
    if kind == "REFERENCES" and not (edge.get("reference_text") and edge.get("reference_kind")):
        return "MISSING_EDGE_ROLE"
    if kind == "LEGAL_BASIS" and not edge.get("basis_kind"):
        return "MISSING_EDGE_ROLE"
    if kind == "CONSOLIDATES" and not (
        edge.get("consolidation_role") and edge.get("incorporated_until")
    ):
        return "MISSING_EDGE_ROLE"
    return None


def _transition_source_proof_ok(
    proof: dict,
    version: dict,
    nodes: dict[tuple[str, str], dict],
    edges: dict[str, dict],
    _visited: set[str] | None = None,
) -> bool:
    """Kiểm span thay thế qua Action, source version và structure đã xác minh."""
    from labor_law_rag.graph.materialize import _locator_in_proof
    from labor_law_rag.parsing.vbpl import _stable_id
    from labor_law_rag.temporal.transitions import (
        _apply_text_replacement,
        _text_replacement_instruction,
    )

    visited = set(_visited or ())
    entity_id = version.get("entity_id")
    if not isinstance(entity_id, str) or entity_id in visited:
        return False
    visited.add(entity_id)

    creator_edge_id = proof.get("creator_edge_id")
    creator = edges.get(creator_edge_id, {}) if isinstance(creator_edge_id, str) else {}
    creator_source_id = creator.get("source_entity_id")
    action = (
        nodes.get(("LEGISLATIVE_ACTION", creator_source_id), {})
        if isinstance(creator_source_id, str)
        else {}
    )
    creator_version_id = creator.get("source_version_id")
    source = (
        nodes.get(("PROVISION_VERSION", creator_version_id), {})
        if isinstance(creator_version_id, str)
        else {}
    )
    source_proof = source.get("source_content_verification") or {}
    replacement = proof.get("replacement_source_binding") or {}
    text, source_text = version.get("text_raw"), source.get("text_raw")
    start, end = proof.get("source_span_start"), proof.get("source_span_end")
    segments = proof.get("source_span_segments")
    materialized = (
        source_text[start:end]
        if (
            isinstance(source_text, str)
            and type(start) is int
            and type(end) is int
            and 0 <= start < end <= len(source_text)
        )
        else None
    )
    if proof.get("verification_basis") == "VERIFIED_TRANSITION_TEXT_REPLACEMENT":
        pred_vid = proof.get("predecessor_version_id")
        previous = (
            nodes.get(("PROVISION_VERSION", pred_vid), {}) if isinstance(pred_vid, str) else {}
        )
        previous_proof = previous.get("source_content_verification") or {}
        previous_text = previous.get("text_raw")
        instruction = _text_replacement_instruction(materialized or "")
        expected_instruction = replacement.get("text_replacement_instruction") or {}
        prev_artifact_id = previous_proof.get("artifact_id")
        prev_artifact = (
            nodes.get(("SOURCE_ARTIFACT", prev_artifact_id), {})
            if isinstance(prev_artifact_id, str)
            else {}
        )
        if (
            not isinstance(previous_text, str)
            or not instruction
            or previous.get("provision_id") != version.get("provision_id")
            or previous_proof.get("status") != "SOURCE_CONTENT_VERIFIED"
            or previous_proof.get("artifact_id") != previous.get("artifact_id")
            or previous_proof.get("source_locator") != previous.get("artifact_locator")
            or previous_proof.get("source_content_sha256") != previous.get("source_content_hash")
            or prev_artifact.get("sha256") != previous_proof.get("artifact_sha256")
            or previous_proof.get("version_content_sha256")
            != hashlib.sha256(previous_text.encode()).hexdigest()
            or replacement.get("predecessor_content_hash")
            != previous_proof.get("version_content_sha256")
            or replacement.get("predecessor_version_id") != previous.get("entity_id")
            or any(
                instruction.get(key) != expected_instruction.get(key)
                for key in ("old_text", "new_text")
            )
            or not any(
                t.get("creates_version_id") == version.get("entity_id")
                and t.get("ends_version_id") == previous.get("entity_id")
                for t in action.get("version_transitions", [])
            )
            or (
                previous_proof.get("verification_basis") != "VALIDATED_STRUCTURE_STAGE_BINDING"
                and not _transition_source_proof_ok(previous_proof, previous, nodes, edges, visited)
            )
        ):
            return False
        materialized = _apply_text_replacement(previous_text, instruction)
    asserted_pid = action.get("asserted_by_provision_id")
    source_identity = (
        nodes.get(("PROVISION_IDENTITY", asserted_pid), {}) if isinstance(asserted_pid, str) else {}
    )
    parent_binding = source_identity.get("source_structure_binding") or {}
    replacement_candidate = replacement.get("source_node_candidate_id")
    if replacement_candidate is None:
        replacement_structure_bound = True
    elif replacement_candidate == parent_binding.get("node_candidate_id"):
        replacement_structure_bound = bool(parent_binding)
    else:
        replacement_structure_bound = any(
            identity.get("source_structure_binding", {}).get("node_candidate_id")
            == replacement_candidate
            and identity.get("source_structure_binding", {}).get("parent_node_candidate_id")
            == parent_binding.get("node_candidate_id")
            and identity.get("source_structure_binding", {}).get("document_id")
            == parent_binding.get("document_id")
            and identity.get("source_structure_binding", {}).get("artifact_id")
            == parent_binding.get("artifact_id")
            and identity.get("source_structure_binding", {}).get("source_content_sha256")
            == parent_binding.get("source_content_sha256")
            for (entity_type, _), identity in nodes.items()
            if entity_type == "PROVISION_IDENTITY"
            and isinstance(identity.get("source_structure_binding"), dict)
        )
    return bool(
        proof.get("status") == "SOURCE_CONTENT_VERIFIED"
        and proof.get("verification_basis")
        in {"VERIFIED_TRANSITION_REPLACEMENT_SPAN", "VERIFIED_TRANSITION_TEXT_REPLACEMENT"}
        and version.get("source_verification_status") == "VERIFIED_LEGISLATIVE_TRANSITION"
        and creator.get("edge_type") == "CREATES_VERSION"
        and creator.get("verification_status") == "VERIFIED"
        and creator.get("source_entity_type") == "LEGISLATIVE_ACTION"
        and creator.get("target_entity_type") == "PROVISION_VERSION"
        and creator.get("target_entity_id") == version.get("entity_id")
        and action.get("verification_status") == "VERIFIED"
        and action.get("action_type") in {"ADD", "AMEND", "REPLACE", "CORRECT"}
        and isinstance(action.get("source_action_candidate_id"), str)
        and replacement.get("source_action_candidate_id") == action["source_action_candidate_id"]
        and replacement.get("artifact_id") == proof.get("artifact_id")
        and replacement.get("source_content_sha256", source_proof.get("source_content_sha256"))
        == source_proof.get("source_content_sha256")
        and _locator_in_proof(replacement.get("artifact_locator"), source_proof)
        and replacement_structure_bound
        and isinstance(segments, list)
        and bool(segments)
        and all(
            isinstance(segment, dict) and _locator_in_proof(segment.get("locator"), source_proof)
            for segment in segments
        )
        and action.get("effective_date_bound_state") == "KNOWN"
        and isinstance(action.get("effective_date"), str)
        and creator.get("valid_from") == action.get("effective_date")
        and any(
            t.get("creates_version_id") == version.get("entity_id")
            for t in action.get("version_transitions", [])
        )
        and source_proof.get("verification_basis") == "VALIDATED_STRUCTURE_STAGE_BINDING"
        and _content_semantic_source_proof_ok(creator, nodes)
        and proof.get("source_version_id") == source.get("entity_id")
        and all(
            proof.get(key) == source_proof.get(key)
            for key in (
                "artifact_id",
                "artifact_sha256",
                "source_content_sha256",
                "source_locator",
                "source_element_indexes",
            )
        )
        and isinstance(text, str)
        and bool(text)
        and isinstance(source_text, str)
        and type(start) is int
        and type(end) is int
        and 0 <= start < end <= len(source_text)
        and materialized == text
        and hashlib.sha256(text.encode()).hexdigest() == proof.get("version_content_sha256")
        and version.get("content_hash") == proof.get("version_content_sha256")
        and _stable_id(
            "provision-version", version.get("provision_id"), proof.get("version_content_sha256")
        )
        == version.get("entity_id")
    )


def _content_assertion_proof_ok(
    edge: dict, nodes: dict[tuple[str, str], dict], edges: dict[str, dict] | None = None
) -> bool:
    src_type, src_id = edge.get("source_entity_type"), edge.get("source_entity_id")
    source = (
        nodes.get((src_type, src_id), {})
        if isinstance(src_type, str) and isinstance(src_id, str)
        else {}
    )
    artifact_id = edge.get("target_entity_id")
    artifact = (
        nodes.get(("SOURCE_ARTIFACT", artifact_id), {}) if isinstance(artifact_id, str) else {}
    )
    if source.get("entity_type") == "LEGISLATIVE_ACTION":
        return bool(
            edge.get("edge_type") == "ASSERTED_BY"
            and edge.get("artifact_id") == artifact_id == source.get("artifact_id")
            and _content_semantic_source_proof_ok(edge, nodes)
        )
    proof = source.get("source_content_verification")
    return bool(
        edge.get("edge_type") == "ASSERTED_BY"
        and source.get("entity_type") == "PROVISION_VERSION"
        and isinstance(proof, dict)
        and proof.get("status") == "SOURCE_CONTENT_VERIFIED"
        and (
            proof.get("verification_basis") == "VALIDATED_STRUCTURE_STAGE_BINDING"
            or _transition_source_proof_ok(proof, source, nodes, edges or {})
        )
        and isinstance(proof.get("version_content_sha256"), str)
        and isinstance(proof.get("source_element_indexes"), list)
        and proof["source_element_indexes"]
        and all(type(index) is int and index >= 0 for index in proof["source_element_indexes"])
        and edge.get("artifact_id") == artifact_id == proof.get("artifact_id")
        and edge.get("artifact_locator") == proof.get("source_locator")
        and edge.get("source_content_hash") == proof.get("source_content_sha256")
        and source.get("artifact_id") == artifact_id
        and source.get("artifact_locator") == proof.get("source_locator")
        and source.get("source_content_hash") == proof.get("source_content_sha256")
        and artifact.get("sha256") == proof.get("artifact_sha256")
        and edge.get("source_version_binding_status") == "BOUND"
        and edge.get("source_version_id") == source.get("entity_id")
        and edge.get("source_content_verification") == proof
    )


def _structure_binding_ok(binding: Any, node: dict, nodes: dict[tuple[str, str], dict]) -> bool:
    if not isinstance(binding, dict) or not isinstance(node.get("source_structure_binding"), dict):
        return False
    if binding != node["source_structure_binding"]:
        return False
    candidate_id = binding.get("node_candidate_id")
    source_locator = binding.get("source_locator")
    source_hash = binding.get("source_content_sha256")
    artifact_id = binding.get("artifact_id")
    artifact_hash = binding.get("artifact_sha256")
    indexes = binding.get("source_element_indexes")
    artifact = nodes.get(("SOURCE_ARTIFACT", artifact_id)) if isinstance(artifact_id, str) else None
    return bool(
        isinstance(candidate_id, str)
        and candidate_id
        and isinstance(source_locator, str)
        and source_locator
        and isinstance(source_hash, str)
        and len(source_hash) == 64
        and all(char in "0123456789abcdef" for char in source_hash)
        and isinstance(artifact_id, str)
        and isinstance(artifact_hash, str)
        and artifact
        and artifact.get("sha256") == artifact_hash
        and isinstance(indexes, list)
        and indexes
        and all(type(index) is int and index >= 0 for index in indexes)
        and binding.get("structure_verification_status") in {"CANDIDATE", "VERIFIED"}
        and node.get("source_node_candidate_id") == candidate_id
    )


def _added_identity_binding_ok(binding: Any, identity: dict, nodes: dict, edges: dict) -> bool:
    """Kiểm identity bổ sung bằng Action tạo version và anchor đã bind nguồn."""
    from labor_law_rag.parsing.vbpl import _stable_id

    if not isinstance(binding, dict) or identity.get("addition_binding") != binding:
        return False
    key = binding.get("structure_key")
    anchor = binding.get("addition_anchor")
    document_id = identity.get("document_id")
    if not isinstance(key, list) or not 1 <= len(key) <= 3:
        return False
    parts = []
    for segment in key:
        if not isinstance(segment, str) or ":" not in segment:
            return False
        structural_type, label = segment.split(":", 1)
        if not label:
            return False
        parts.append((structural_type, label))
    if tuple(kind for kind, _ in parts) != ("ARTICLE", "CLAUSE", "POINT")[: len(parts)]:
        return False
    leaf_type, leaf_label = parts[-1]
    if (
        not isinstance(anchor, dict)
        or anchor.get("new_structure_key") != key
        or binding.get("document_id") != document_id
        or identity.get("entity_id") != _stable_id("added-provision", document_id, *key)
        or binding.get("provision_id") != identity.get("entity_id")
        or identity.get("structural_type") != leaf_type
        or identity.get("label") != leaf_label
        or binding.get("normative_transition_eligible") is not True
        or binding.get("version_verification_status") != "VERIFIED_LEGISLATIVE_TRANSITION"
    ):
        return False
    creator = edges.get(binding.get("creates_edge_id"), {})
    action = nodes.get(("LEGISLATIVE_ACTION", creator.get("source_entity_id")), {})
    version_id = binding.get("version_id")
    version = nodes.get(("PROVISION_VERSION", version_id), {})
    text = version.get("text_raw") or version.get("text_normalized")
    if (
        creator.get("edge_type") != "CREATES_VERSION"
        or creator.get("verification_status") != "VERIFIED"
        or creator.get("start_bound_state") != "KNOWN"
        or creator.get("target_entity_id") != version_id
        or action.get("action_type") != "ADD"
        or action.get("verification_status") != "VERIFIED"
        or action.get("effective_date_bound_state") != "KNOWN"
        or creator.get("valid_from") != action.get("effective_date")
        or (action.get("target_entity_type"), action.get("target_entity_id"))
        != ("DOCUMENT", document_id)
        or not any(
            transition.get("creates_version_id") == version_id
            for transition in action.get("version_transitions", [])
        )
        or not _content_semantic_source_proof_ok(creator, nodes)
        or version.get("provision_id") != identity.get("entity_id")
        or not isinstance(text, str)
        or hashlib.sha256(text.encode()).hexdigest() != binding.get("version_content_hash")
        or version_id
        != _stable_id("provision-version", identity["entity_id"], binding["version_content_hash"])
    ):
        return False

    anchor_kind = anchor.get("anchor_kind")
    if anchor_kind == "DOCUMENT":
        return bool(
            len(key) == 1
            and key[0].startswith("ARTICLE:")
            and anchor.get("resolution_status") == "EXACT_DOCUMENT_ANCHOR"
            and not anchor.get("source_node_candidate_ids")
            and identity.get("parent_id") is None
            and identity.get("path") == key
        )

    anchor_key = anchor.get("anchor_structure_key")
    if (
        not isinstance(anchor_key, list)
        or not anchor_key
        or any(not isinstance(segment, str) for segment in anchor_key)
        or len(anchor_key) > len(key)
    ):
        return False
    anchor_parts = []
    for segment in anchor_key:
        if ":" not in segment:
            return False
        structural_type, label = segment.split(":", 1)
        if not label:
            return False
        anchor_parts.append((structural_type, label))
    if (
        tuple(kind for kind, _ in anchor_parts)
        != ("ARTICLE", "CLAUSE", "POINT")[: len(anchor_parts)]
    ):
        return False
    anchor_node = nodes.get(("PROVISION_IDENTITY", binding.get("anchor_provision_id")), {})
    path = anchor_node.get("path")
    if not (
        anchor.get("resolution_status") == "EXACT_ANCHOR_MATCH"
        and anchor.get("source_node_candidate_ids") == [anchor_node.get("source_node_candidate_id")]
        and anchor_node.get("document_id") == document_id
        and _structure_binding_ok(anchor_node.get("source_structure_binding"), anchor_node, nodes)
        and isinstance(path, list)
        and path[-len(anchor_key) :] == anchor_key
        and anchor_node.get("structural_type") == anchor_parts[-1][0]
        and anchor_node.get("label") == anchor_parts[-1][1]
    ):
        return False

    if anchor_kind == "PARENT":
        return bool(
            len(key) == len(anchor_key) + 1
            and key[:-1] == anchor_key
            and (anchor_parts[-1][0], leaf_type) in {("ARTICLE", "CLAUSE"), ("CLAUSE", "POINT")}
            and identity.get("path") == path + [key[-1]]
            and identity.get("parent_id") == anchor_node.get("entity_id")
        )
    return bool(
        anchor_kind in {"AFTER", "BEFORE"}
        and len(key) == len(anchor_key)
        and key[:-1] == anchor_key[:-1]
        and identity.get("path") == path[:-1] + key
        and identity.get("parent_id") == anchor_node.get("parent_id")
    )


def _added_structural_proof_ok(edge: dict, nodes: dict, edges: dict) -> bool:
    if (edge.get("verification_status"), edge.get("verification_basis")) != (
        "SOURCE_BOUND_STRUCTURAL",
        "VERIFIED_ADDITION_ACTION",
    ):
        return False
    identity_id = (
        edge.get("target_entity_id")
        if edge.get("edge_type") == "CONTAINS"
        else edge.get("source_entity_id")
    )
    identity = nodes.get(("PROVISION_IDENTITY", identity_id), {})
    if not _added_identity_binding_ok(edge.get("source_structure_binding"), identity, nodes, edges):
        return False
    if edge.get("edge_type") == "CONTAINS":
        return edge.get("source_entity_id") == identity.get("document_id")
    return bool(
        edge.get("edge_type") == "STRUCTURAL_PARENT"
        and identity.get("parent_id") == edge.get("target_entity_id")
        and nodes.get(("PROVISION_IDENTITY", identity.get("parent_id")), {}).get("document_id")
        == identity.get("document_id")
    )


def _content_structural_proof_ok(edge: dict, graph: GraphStore) -> bool:
    if edge.get("verification_basis") == "VERIFIED_ADDITION_ACTION":
        return _added_structural_proof_ok(edge, graph.nodes, graph.edges)
    if (
        edge.get("verification_status") != "SOURCE_BOUND_STRUCTURAL"
        or edge.get("verification_basis") != "SOURCE_BOUND_STRUCTURE"
    ):
        return False
    src_type, src_id = edge.get("source_entity_type"), edge.get("source_entity_id")
    tgt_type, tgt_id = edge.get("target_entity_type"), edge.get("target_entity_id")
    if not (
        isinstance(src_type, str)
        and isinstance(src_id, str)
        and isinstance(tgt_type, str)
        and isinstance(tgt_id, str)
    ):
        return False
    source_key = (src_type, src_id)
    target_key = (tgt_type, tgt_id)
    source, target = graph.nodes.get(source_key), graph.nodes.get(target_key)
    if source is None or target is None:
        return False
    binding = edge.get("source_structure_binding")
    if edge.get("edge_type") == "CONTAINS":
        return bool(
            source_key[0] == "DOCUMENT"
            and target_key[0] == "PROVISION_IDENTITY"
            and isinstance(binding, dict)
            and _structure_binding_ok(binding, target, graph.nodes)
            and binding.get("document_id") == source_key[1] == target.get("document_id")
        )
    if edge.get("edge_type") == "STRUCTURAL_PARENT":
        child_binding = binding.get("child") if isinstance(binding, dict) else None
        parent_binding = binding.get("parent") if isinstance(binding, dict) else None
        return bool(
            source_key[0] == target_key[0] == "PROVISION_IDENTITY"
            and isinstance(child_binding, dict)
            and isinstance(parent_binding, dict)
            and _structure_binding_ok(child_binding, source, graph.nodes)
            and _structure_binding_ok(parent_binding, target, graph.nodes)
            and child_binding.get("parent_node_candidate_id")
            == parent_binding.get("node_candidate_id")
            and child_binding.get("document_id") == parent_binding.get("document_id")
            and child_binding.get("artifact_id") == parent_binding.get("artifact_id")
            and source.get("parent_id") == target_key[1]
        )
    if edge.get("edge_type") == "HAS_VERSION":
        stage_paths = graph.manifest.get("stage_paths", {})
        stage_inputs = graph.manifest.get("input_hashes", {})
        mapping_stage = (
            binding.get("version_mapping_stage", "reconstruction")
            if isinstance(binding, dict)
            else None
        )
        reconstruction = (
            stage_paths.get(mapping_stage)
            if isinstance(stage_paths, dict)
            and mapping_stage in {"reconstruction", "promotion", "structure"}
            else None
        )
        versions_path = (
            str(
                (
                    Path(reconstruction)
                    / (
                        "structure_candidates.jsonl"
                        if mapping_stage == "structure"
                        else "normative_provision_versions.jsonl"
                        if mapping_stage == "promotion"
                        else "provision_versions.jsonl"
                    )
                ).resolve()
            )
            if isinstance(reconstruction, str)
            else None
        )
        context_ok = True
        if mapping_stage == "structure" and isinstance(binding, dict):
            from labor_law_rag.parsing.vbpl import _stable_id

            identity_binding = binding.get("source_identity_binding", {})
            proof = target.get("source_content_verification", {})
            if not isinstance(identity_binding, dict) or not isinstance(proof, dict):
                return False
            node_cand_id = identity_binding.get("node_candidate_id")
            candidates = (
                graph._source_context_structure_rows.get(node_cand_id, [])
                if isinstance(node_cand_id, str)
                else []
            )
            candidate = candidates[0] if len(candidates) == 1 else {}
            text = target.get("text_raw")
            context_ok = bool(
                _structure_binding_ok(identity_binding, source, graph.nodes)
                and target.get("content_origin") == "SOURCE_CONTEXT"
                and target.get("normative_graph_eligible") is False
                and isinstance(text, str)
                and text == candidate.get("direct_content")
                and hashlib.sha256(text.encode()).hexdigest()
                == target.get("content_hash")
                == candidate.get("direct_content_sha256")
                == proof.get("version_content_sha256")
                and target_key[1]
                == _stable_id("provision-version", source_key[1], target.get("content_hash"))
                and proof.get("verification_basis") == "VALIDATED_STRUCTURE_STAGE_BINDING"
                and proof.get("status") == "SOURCE_CONTENT_VERIFIED"
                and proof.get("source_element_indexes")
                == candidate.get("direct_content_element_indexes")
                and candidate.get("document_id") == source.get("document_id")
                and candidate.get("structure_path") == source.get("path")
                and candidate.get("node_type") == source.get("structural_type")
                and candidate.get("source_locator")
                == proof.get("source_locator")
                == identity_binding.get("source_locator")
                and candidate.get("source_content_sha256")
                == proof.get("source_content_sha256")
                == identity_binding.get("source_content_sha256")
                and candidate.get("artifact_id")
                == proof.get("artifact_id")
                == identity_binding.get("artifact_id")
                and proof.get("artifact_sha256") == identity_binding.get("artifact_sha256")
            )
        elif target.get("content_origin") == "SOURCE_CONTEXT":
            rows = (
                graph._source_context_mapping_rows.get((mapping_stage, target_key[1]), [])
                if isinstance(mapping_stage, str)
                else []
            )
            owner = rows[0] if len(rows) == 1 else {}
            proof = target.get("source_content_verification")
            owner_proof = owner.get("source_content_verification")
            owner_proof = owner_proof if isinstance(owner_proof, dict) else {}
            text = owner.get("text_raw") or owner.get("text_normalized")
            context_ok = bool(
                isinstance(proof, dict)
                and isinstance(text, str)
                and target.get("text_raw") == text
                and hashlib.sha256(text.encode()).hexdigest()
                == target.get("content_hash")
                == owner.get("content_hash")
                == proof.get("version_content_sha256")
                and owner.get("provision_id") == source_key[1]
                and owner.get("artifact_id") == proof.get("artifact_id")
                and owner.get("artifact_locator") == proof.get("source_locator")
                and owner.get("source_content_sha256") == proof.get("source_content_sha256")
                and owner.get("source_element_indexes", owner_proof.get("source_element_indexes"))
                == proof.get("source_element_indexes")
                and proof.get("status") == "SOURCE_CONTENT_VERIFIED"
                and (
                    proof == owner.get("source_content_verification")
                    if isinstance(owner.get("source_content_verification"), dict)
                    else proof.get("verification_basis") == "VALIDATED_STRUCTURE_STAGE_BINDING"
                )
                and target.get("normative_graph_eligible") is False
            )
        return bool(
            source_key[0] == "PROVISION_IDENTITY"
            and target_key[0] == "PROVISION_VERSION"
            and isinstance(binding, dict)
            and binding.get("provision_id") == source_key[1]
            and binding.get("version_id") == target_key[1]
            and target.get("provision_id") == source_key[1]
            and isinstance(versions_path, str)
            and binding.get("version_mapping_sha256") == stage_inputs.get(versions_path)
            and context_ok
        )
    return False


def _content_semantic_source_proof_ok(edge: dict, nodes: dict[tuple[str, str], dict]) -> bool:
    """Kiểm exact span trên version khẳng định Action hoặc quan hệ, kể cả provision ghép."""
    from labor_law_rag.graph.materialize import _locator_in_proof

    version_id = edge.get("source_version_id")
    if not isinstance(version_id, str):
        return False
    source = nodes.get(("PROVISION_VERSION", version_id))
    if source is None:
        return False
    action_id = (
        edge.get("source_entity_id")
        if edge.get("source_entity_type") == "LEGISLATIVE_ACTION"
        else edge.get("derived_from_action_id", edge.get("via_action_id"))
    )
    if action_id is not None:
        action = (
            nodes.get(("LEGISLATIVE_ACTION", action_id)) if isinstance(action_id, str) else None
        )
        if not action or action.get("asserted_by_provision_id") != source.get("provision_id"):
            return False
    elif edge.get("source_entity_id") != version_id:
        return False
    if edge.get("reference_kind") == "PROVISION_REFERENCE" and not (
        _content_reference_target_proof_ok(edge, source, nodes)
    ):
        return False
    proof = source.get("source_content_verification")
    text = source.get("text_raw")
    start, end = edge.get("source_span_start"), edge.get("source_span_end")
    edge_artifact_id = edge.get("artifact_id")
    artifact = (
        nodes.get(("SOURCE_ARTIFACT", edge_artifact_id), {})
        if isinstance(edge_artifact_id, str)
        else {}
    )
    return bool(
        isinstance(proof, dict)
        and proof.get("status") == "SOURCE_CONTENT_VERIFIED"
        and edge.get("source_content_verification") == proof
        and isinstance(text, str)
        and hashlib.sha256(text.encode()).hexdigest() == proof.get("version_content_sha256")
        and artifact.get("sha256") == proof.get("artifact_sha256")
        and type(start) is int
        and type(end) is int
        and 0 <= start < end <= len(text)
        and text[start:end] == edge.get("source_span_text")
        and edge.get("source_version_binding_status") == "BOUND"
        and edge.get("artifact_id") == source.get("artifact_id") == proof.get("artifact_id")
        and _locator_in_proof(edge.get("artifact_locator"), proof)
        and source.get("artifact_locator") == proof.get("source_locator")
        and edge.get("source_content_hash")
        == source.get("source_content_hash")
        == proof.get("source_content_sha256")
    )


def _content_reference_target_proof_ok(edge: dict, source: dict, nodes: dict) -> bool:
    """Reparse span và kiểm đúng target nguồn, không nhận một edge chỉ khớp đầu nguồn."""
    from labor_law_rag.cross_document.provision_references import (
        provision_path,
        provision_reference_spans,
        reference_document_matches,
        self_reference_scope_ok,
    )

    binding = edge.get("reference_target_binding")
    target = nodes.get(("PROVISION_IDENTITY", edge.get("target_entity_id")), {})
    if (
        edge.get("edge_type") != "REFERENCES"
        or edge.get("target_entity_type") != "PROVISION_IDENTITY"
        or edge.get("normative_graph_eligible") is not False
        or edge.get("start_bound_state") != "NOT_APPLICABLE"
        or edge.get("end_bound_state") != "NOT_APPLICABLE"
        or not isinstance(binding, dict)
        or not _structure_binding_ok(binding.get("target_structure_binding"), target, nodes)
    ):
        return False
    text = edge.get("source_span_text")
    source_text = source.get("text_raw")
    references = (
        [
            row
            for row in provision_reference_spans(source_text)
            if row["source_span_start"] == edge.get("source_span_start")
            and row["source_span_end"] == edge.get("source_span_end")
            and row["source_span_text"] == text
        ]
        if isinstance(source_text, str)
        else []
    )
    if len(references) != 1:
        return False
    reference = references[0]
    if (
        not reference["reference_scope_complete"]
        or any(
            reference[key] != binding.get(key)
            for key in ("target_number", "target_document_type", "self_reference")
        )
        or binding.get("target_structure_key")
        not in [row["structure_key"] for row in reference["parsed_references"]]
        or list(provision_path(target)) != binding.get("target_structure_key")
        or target.get("document_id") != binding.get("target_document_id")
    ):
        return False
    document_id = binding["target_document_id"]
    raw_document = nodes.get(("DOCUMENT", document_id), {})
    document = {
        **raw_document,
        "document_id": document_id,
        "number_normalized": raw_document.get("official_number"),
        "type_raw": raw_document.get("document_type"),
        "artifact_id": raw_document.get("canonical_artifact_id"),
    }
    if reference["self_reference"]:
        source_identity = nodes.get(("PROVISION_IDENTITY", source.get("provision_id")), {})
        return self_reference_scope_ok(
            reference,
            source.get("text_raw") or "",
            source_identity,
            document,
            source.get("artifact_id"),
        )
    return reference_document_matches(reference, document)


def validate_endpoint_links(
    nodes: list[dict], edges: list[dict], *, graph_role: str | None = None
) -> None:
    """Kiểm tra endpoint, binding và provenance trước khi graph được sử dụng."""
    by_key = {(row["entity_type"], row["entity_id"]): row for row in nodes}
    by_edge = {row["edge_id"]: row for row in edges}
    for edge in edges:
        reason = _edge_link_error(edge, by_key)
        if reason:
            raise GraphInputError(reason, edge["edge_id"])
        if edge.get("reference_kind") == "PROVISION_REFERENCE" and (
            graph_role != "CONTENT_QUERY_SCOPED"
            or not _content_semantic_source_proof_ok(edge, by_key)
        ):
            raise GraphInputError("REFERENCE_SOURCE_OR_TARGET_BINDING_MISMATCH", edge["edge_id"])
        if graph_role == "CONTENT_QUERY_SCOPED" and edge.get("edge_type") in {
            "CONTAINS",
            "STRUCTURAL_PARENT",
        }:
            if edge.get("verification_basis") == "VERIFIED_ADDITION_ACTION":
                if not _added_structural_proof_ok(edge, by_key, by_edge):
                    raise GraphInputError("ADDITION_BINDING_MISMATCH", edge["edge_id"])
                continue
            source, target = (
                by_key[(edge["source_entity_type"], edge["source_entity_id"])],
                by_key[(edge["target_entity_type"], edge["target_entity_id"])],
            )
            if (
                edge.get("verification_status") != "SOURCE_BOUND_STRUCTURAL"
                or edge.get("verification_basis") != "SOURCE_BOUND_STRUCTURE"
            ):
                raise GraphInputError("UNVERIFIED_STRUCTURAL_EDGE", edge["edge_id"])
            if edge["edge_type"] == "CONTAINS":
                binding = edge.get("source_structure_binding")
                ok = (
                    isinstance(binding, dict)
                    and _structure_binding_ok(binding, target, by_key)
                    and binding.get("document_id") == edge["source_entity_id"]
                )
            else:
                binding = edge.get("source_structure_binding")
                child = binding.get("child") if isinstance(binding, dict) else None
                parent = binding.get("parent") if isinstance(binding, dict) else None
                ok = (
                    isinstance(child, dict)
                    and isinstance(parent, dict)
                    and _structure_binding_ok(child, source, by_key)
                    and _structure_binding_ok(parent, target, by_key)
                    and child.get("parent_node_candidate_id") == parent.get("node_candidate_id")
                    and child.get("document_id") == parent.get("document_id")
                    and child.get("artifact_id") == parent.get("artifact_id")
                )
            if not ok:
                raise GraphInputError("STRUCTURE_BINDING_MISMATCH", edge["edge_id"])
        if (
            edge["edge_type"] in PROVENANCE_EDGES | {"ASSERTED_BY"}
            and not _provenance_ok(edge)
            and not (
                graph_role == "CONTENT_QUERY_SCOPED"
                and _content_assertion_proof_ok(edge, by_key, by_edge)
            )
        ):
            raise GraphInputError("MISSING_PROVENANCE", edge["edge_id"])
        if edge["edge_type"] in PROVENANCE_EDGES | {"ASSERTED_BY"} and (
            "source_version_binding_status" in edge
            and edge["source_version_binding_status"] == "UNRESOLVED"
        ):
            raise GraphInputError("UNRESOLVED_SOURCE_BINDING", edge["edge_id"])
    for node in nodes:
        if node["entity_type"] != "PROVISION_IDENTITY":
            continue
        seen: set[str] = set()
        cursor = node
        while isinstance(cursor.get("parent_id"), str):
            ident = cursor["entity_id"]
            if ident in seen:
                raise GraphInputError("STRUCTURAL_CYCLE", ident)
            seen.add(ident)
            cursor = by_key.get(("PROVISION_IDENTITY", cursor["parent_id"]))
            if cursor is None:
                raise GraphInputError("MISSING_PARENT", ident)


def _read_jsonl(path: Path) -> list[dict]:
    if not path.is_file():
        raise GraphInputError("MISSING_FILE", path.name)
    rows = []
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if line.strip():
            try:
                row = json.loads(line)
            except json.JSONDecodeError as exc:
                raise GraphInputError("INVALID_JSONL", f"{path.name}:{number}") from exc
            if not isinstance(row, dict):
                raise GraphInputError("INVALID_JSONL", f"{path.name}:{number}")
            rows.append(row)
    return rows


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


@dataclass(frozen=True)
class GraphStore:
    manifest: dict
    nodes: dict[tuple[str, str], dict]
    edges: dict[str, dict]
    outgoing: dict[tuple[str, str], tuple[str, ...]]
    incoming: dict[tuple[str, str], tuple[str, ...]]

    @cached_property
    def relations_by_id(self) -> dict[str, list[dict]]:
        """Index identity relation để replay support không quét toàn graph mỗi unit."""
        result = defaultdict(list)
        for edge in self.edges.values():
            for key in {edge.get("relation_id"), edge["edge_id"]} - {None}:
                result[key].append(edge)
        return dict(result)

    @cached_property
    def _source_context_mapping_rows(self) -> dict[tuple[str, str], list[dict]]:
        """Đối chiếu context có sẵn với record nguyên bản của owner được bind."""
        wanted = defaultdict(set)
        for edge in self.edges.values():
            if edge.get("edge_type") != "HAS_VERSION":
                continue
            target_id = edge.get("target_entity_id")
            if not isinstance(target_id, str):
                continue
            node = self.nodes.get(("PROVISION_VERSION", target_id), {})
            binding = edge.get("source_structure_binding")
            if node.get("content_origin") != "SOURCE_CONTEXT" or not isinstance(binding, dict):
                continue
            stage = binding.get("version_mapping_stage", "reconstruction")
            if stage in {"reconstruction", "promotion"}:
                wanted[stage].add(target_id)
        result = defaultdict(list)
        for stage, ids in wanted.items():
            directory = self.manifest.get("stage_paths", {}).get(stage)
            if not isinstance(directory, str):
                continue
            filename = (
                "normative_provision_versions.jsonl"
                if stage == "promotion"
                else "provision_versions.jsonl"
            )
            with (Path(directory) / filename).open(encoding="utf-8") as stream:
                for line in stream:
                    row = json.loads(line)
                    if row.get("version_id") in ids:
                        result[(stage, row["version_id"])].append(row)
        return dict(result)

    @cached_property
    def _source_context_structure_rows(self) -> dict[str, list[dict]]:
        """Đọc một lần node cấu trúc đã bind để kiểm version và lấy heading ngữ cảnh."""
        candidate_ids = {
            identity.get("source_node_candidate_id")
            for (kind, _), identity in self.nodes.items()
            if kind == "PROVISION_IDENTITY" and identity.get("source_node_candidate_id")
        }
        directory = self.manifest.get("stage_paths", {}).get("structure")
        if not isinstance(directory, str):
            return {}
        result = defaultdict(list)
        with (Path(directory) / "structure_candidates.jsonl").open(encoding="utf-8") as stream:
            for line in stream:
                row = json.loads(line)
                if row.get("node_candidate_id") in candidate_ids:
                    result[row["node_candidate_id"]].append(row)
        return dict(result)

    @classmethod
    def load(cls, root: Path, *, project_root: Path | None = None) -> GraphStore:
        root = Path(root)
        run_path = root / "manifest.json"
        if not run_path.is_file():
            run_path = root / "run.json"
        if not run_path.is_file():
            raise GraphInputError("MISSING_MANIFEST", str(root))
        try:
            manifest = json.loads(run_path.read_text(encoding="utf-8"))
        except (ValueError, UnicodeError) as exc:
            raise GraphInputError("INVALID_MANIFEST", run_path.name) from exc
        snapshot_id, cutoff = manifest.get("graph_snapshot_id"), manifest.get("snapshot_cutoff")
        if not isinstance(snapshot_id, str) or not snapshot_id or not isinstance(cutoff, str):
            raise GraphInputError("INVALID_MANIFEST", "snapshot")
        _date(cutoff, "snapshot_cutoff")
        role = manifest.get("graph_role")
        if role not in {
            "NORMATIVE",
            "CONTENT_QUERY_SCOPED",
            "DEMO_ONLY",
            "AUDIT_ONLY",
            "FIXTURE",
        }:
            raise GraphInputError("INVALID_GRAPH_ROLE", str(role))
        if role == "NORMATIVE" and manifest.get("status") != "SUCCEEDED":
            raise GraphInputError("INVALID_GRAPH_ROLE", "normative certificate")
        if role == "NORMATIVE":
            inputs = manifest.get("input_hashes")
            if not isinstance(inputs, dict) or not inputs:
                raise GraphInputError("MISSING_LINEAGE", "input_hashes")
            if project_root is None:
                project_root = next(
                    (p for p in (root, *root.parents) if (p / "pyproject.toml").is_file()), None
                )
            if project_root is None:
                raise GraphInputError("MISSING_LINEAGE", "project_root")
            project_root = Path(project_root).resolve()
            for name, digest in inputs.items():
                path = Path(name)
                path = (path if path.is_absolute() else project_root / path).resolve()
                if (
                    not path.is_relative_to(project_root)
                    or not path.is_file()
                    or not isinstance(digest, str)
                    or _sha256(path) != digest
                ):
                    raise GraphInputError("LINEAGE_HASH_MISMATCH", str(name))
        if role == "FIXTURE" and manifest.get("evaluation_mode") != "FIXTURE":
            raise GraphInputError("INVALID_GRAPH_ROLE", "fixture label")
        if role == "CONTENT_QUERY_SCOPED":
            inputs = manifest.get("input_hashes")
            roots = manifest.get("source_roots")
            if (
                manifest.get("status") != "SUCCEEDED"
                or not isinstance(manifest.get("logical_units_sha256"), str)
                or len(manifest["logical_units_sha256"]) != 64
                or not isinstance(inputs, dict)
                or not inputs
                or not isinstance(roots, list)
                or not roots
                or any(not isinstance(root, str) or not Path(root).is_absolute() for root in roots)
            ):
                raise GraphInputError("INVALID_GRAPH_ROLE", "content query-scoped lineage")
            resolved_roots = [Path(root).resolve() for root in roots]
            if project_root is None:
                project_root = next(
                    (p for p in (root, *root.parents) if (p / "pyproject.toml").is_file()), None
                )
            if project_root is None or Path(project_root).resolve() not in resolved_roots:
                raise GraphInputError("MISSING_LINEAGE", "content source_roots")
            for name, digest in inputs.items():
                path = Path(name)
                if not path.is_absolute():
                    raise GraphInputError("MISSING_LINEAGE", str(name))
                path = path.resolve()
                if (
                    not any(path.is_relative_to(source_root) for source_root in resolved_roots)
                    or not path.is_file()
                    or not isinstance(digest, str)
                    or _sha256(path) != digest
                ):
                    raise GraphInputError("LINEAGE_HASH_MISMATCH", str(name))
        names = ("graph_nodes.jsonl", "graph_edges.jsonl")
        hashes = manifest.get("output_sha256")
        if not isinstance(hashes, dict):
            raise GraphInputError("MISSING_CHECKSUM", "output_sha256")
        for name in names:
            path = root / name
            if not path.is_file() or hashes.get(name) != _sha256(path):
                raise GraphInputError("CHECKSUM_MISMATCH", name)
        if role == "CONTENT_QUERY_SCOPED":
            for name, digest in hashes.items():
                if (
                    not isinstance(name, str)
                    or Path(name).name != name
                    or not isinstance(digest, str)
                    or not (root / name).is_file()
                    or _sha256(root / name) != digest
                ):
                    raise GraphInputError("CHECKSUM_MISMATCH", str(name))
        nodes, edges = (_read_jsonl(root / name) for name in names)
        try:
            validate_graph(nodes, edges, snapshot_id, graph_role=role)
        except (SnapshotValidationError, TypeError, KeyError) as exc:
            raise GraphInputError("INVALID_GRAPH", str(exc)) from exc
        validate_endpoint_links(nodes, edges, graph_role=role)
        by_key = {(n["entity_type"], n["entity_id"]): n for n in nodes}
        outgoing: dict[tuple[str, str], list[str]] = defaultdict(list)
        incoming: dict[tuple[str, str], list[str]] = defaultdict(list)
        for edge in edges:
            outgoing[(edge["source_entity_type"], edge["source_entity_id"])].append(edge["edge_id"])
            incoming[(edge["target_entity_type"], edge["target_entity_id"])].append(edge["edge_id"])
        return cls(
            manifest,
            by_key,
            {e["edge_id"]: e for e in edges},
            {key: tuple(sorted(value)) for key, value in outgoing.items()},
            {key: tuple(sorted(value)) for key, value in incoming.items()},
        )


def runtime_gate(
    edge: dict,
    graph: GraphStore,
    query: dict,
    *,
    role: str | None = None,
    eligibility_context: QueryEligibilityContext | None = None,
    issue_id: str | None = None,
    history_window: tuple[str, str] | None = None,
) -> str | None:
    """Trả mã lý do từ chối; cho phép kiểm tra edge tiêm vào trong unit test."""
    if graph.manifest.get("graph_role") == "CONTENT_QUERY_SCOPED":
        return _content_runtime_gate(
            edge,
            graph,
            query,
            eligibility_context,
            issue_id,
            role,
            history_window,
        )
    reason = _edge_link_error(edge, graph.nodes)
    if reason:
        return reason
    if edge.get("snapshot_id") != graph.manifest["graph_snapshot_id"]:
        return "SNAPSHOT_MISMATCH"
    if edge.get("verification_status") != "VERIFIED":
        return "UNVERIFIED_EDGE"
    if edge.get("normative_graph_eligible") is not True:
        return "EDGE_NOT_ELIGIBLE"
    for prefix in ("source_", "target_"):
        node = graph.nodes[(edge[prefix + "entity_type"], edge[prefix + "entity_id"])]
        if node["entity_type"] in {"PROVISION_VERSION", "LEGISLATIVE_ACTION"} and (
            node.get("verification_status") != "VERIFIED"
            or node.get("normative_graph_eligible") is not True
        ):
            return "ENDPOINT_NOT_ELIGIBLE"
    if edge.get("source_version_binding_status") == "UNRESOLVED":
        return "UNRESOLVED_SOURCE_BINDING"
    if edge.get("start_bound_state") in {"UNKNOWN", "CONFLICT"} or edge.get("end_bound_state") in {
        "UNKNOWN",
        "CONFLICT",
    }:
        return "UNKNOWN_BOUND"
    if edge["edge_type"] in PROVENANCE_EDGES | {"ASSERTED_BY"} and not _provenance_ok(edge):
        return "MISSING_PROVENANCE"
    if edge["edge_type"] in {"LEGAL_BASIS", "CONSOLIDATES"} and role in DIRECT_ROLES:
        return "CONTEXT_ONLY_EDGE"
    legal_as_of = _date(query.get("legal_as_of"), "legal_as_of")
    if legal_as_of > _date(graph.manifest["snapshot_cutoff"], "snapshot_cutoff"):
        return "AFTER_SNAPSHOT"
    if edge["edge_type"] in SEMANTIC_EDGES:
        start, end = edge.get("valid_from"), edge.get("valid_to")
        if edge["edge_type"] in {"AFFECTS", "CREATES_VERSION", "ENDS_VERSION"}:
            action = graph.nodes[(edge["source_entity_type"], edge["source_entity_id"])]
            start = action.get("effective_date")
            if action.get("effective_date_bound_state") != "KNOWN" or not start:
                return "UNKNOWN_BOUND"
            if _date(start, "effective_date") > legal_as_of:
                return "FUTURE_ACTION"
        elif start is not None:
            if edge.get("start_bound_state") != "KNOWN":
                return "UNKNOWN_BOUND"
            if _date(start, "valid_from") > legal_as_of:
                return "OUTSIDE_INTERVAL"
            if end is not None and edge.get("end_bound_state") != "KNOWN":
                return "UNKNOWN_BOUND"
            if end is not None and legal_as_of >= _date(end, "valid_to"):
                return "OUTSIDE_INTERVAL"
            if end is None and edge.get("end_bound_state") != "OPEN_ENDED_VERIFIED":
                return "UNKNOWN_BOUND"
            if end is None:
                closure = edge.get("closure_verified_through")
                if not closure or _date(closure, "closure_verified_through") < _date(
                    graph.manifest["snapshot_cutoff"], "snapshot_cutoff"
                ):
                    return "CLOSURE_NOT_VERIFIED"
        elif edge["edge_type"] in {
            "REFERENCES",
            "DETAILS_OR_GUIDES",
            "DEFINES_OR_EXPLAINS",
            "VERSION_SUCCESSION",
        }:
            return "UNKNOWN_BOUND"
    return None


def _content_node_reason(
    node: dict,
    graph: GraphStore,
    context: QueryEligibilityContext,
    issue_id: str,
) -> str | None:
    if node.get("entity_type") != "PROVISION_VERSION":
        return None
    entity_id = node.get("entity_id")
    if entity_id not in context.eligible_entity_ids_by_issue.get(issue_id, frozenset()):
        status = context.decision_status_by_issue_entity.get((issue_id, entity_id))
        return "UNKNOWN_APPLICABILITY" if status == "UNKNOWN" else "INELIGIBLE_ENDPOINT"
    proof = context.source_proof_by_entity.get(entity_id)
    node_proof = node.get("source_content_verification")
    if (
        proof is None
        and isinstance(node_proof, dict)
        and _transition_source_proof_ok(node_proof, node, graph.nodes, graph.edges)
    ):
        return None
    if not isinstance(proof, dict) or not isinstance(node_proof, dict):
        return "SOURCE_CONTENT_PROOF_MISSING"
    for key, value in proof.items():
        if node_proof.get(key) != value:
            return "SOURCE_CONTENT_BINDING_MISMATCH"
    artifact = graph.nodes.get(("SOURCE_ARTIFACT", proof["artifact_id"]))
    if (
        artifact is None
        or artifact.get("sha256") != proof["artifact_sha256"]
        or node.get("artifact_id") != proof["artifact_id"]
        or node.get("artifact_locator") != proof["source_locator"]
        or node.get("source_content_hash") != proof["source_content_sha256"]
    ):
        return "SOURCE_CONTENT_BINDING_MISMATCH"
    return None


def _content_runtime_gate(
    edge: dict,
    graph: GraphStore,
    query: dict,
    context: QueryEligibilityContext | None,
    issue_id: str | None,
    role: str | None,
    history_window: tuple[str, str] | None = None,
) -> str | None:
    if context is None or issue_id is None:
        return "QUERY_ELIGIBILITY_CONTEXT_REQUIRED"
    reason = _edge_link_error(edge, graph.nodes)
    if reason:
        return reason
    if edge.get("snapshot_id") != graph.manifest.get("graph_snapshot_id"):
        return "SNAPSHOT_MISMATCH"
    if edge.get("edge_type") in {"LEGAL_BASIS", "CONSOLIDATES"} and role in DIRECT_ROLES:
        return "CONTEXT_ONLY_EDGE"
    if edge.get("edge_type") == "ASSERTED_BY":
        if not _content_assertion_proof_ok(edge, graph.nodes, graph.edges):
            return "MISSING_PROVENANCE"
        if (
            isinstance(query.get("legal_interval"), dict)
            and _content_history_window(edge, graph, query, context, issue_id, history_window)
            is None
        ):
            return "NO_COMMON_TEMPORAL_INTERSECTION"
        return None
    structural_edge = edge.get("edge_type") in {
        "CONTAINS",
        "STRUCTURAL_PARENT",
        "HAS_VERSION",
    }
    if structural_edge and not _content_structural_proof_ok(edge, graph):
        return "STRUCTURE_BINDING_MISMATCH"
    if edge.get("edge_type") in SEMANTIC_EDGES and not _content_semantic_source_proof_ok(
        edge, graph.nodes
    ):
        return "MISSING_SOURCE_CONTENT_PROOF"
    if edge.get("verification_status") != "VERIFIED" and not structural_edge:
        return "UNVERIFIED_EDGE"
    if edge.get("source_version_binding_status") == "UNRESOLVED":
        return "UNRESOLVED_SOURCE_BINDING"
    if edge.get("edge_type") in PROVENANCE_EDGES and not _provenance_ok(edge):
        return "MISSING_PROVENANCE"
    for prefix in ("source_", "target_"):
        node = graph.nodes[(edge[prefix + "entity_type"], edge[prefix + "entity_id"])]
        node_reason = _content_node_reason(node, graph, context, issue_id)
        if node_reason:
            return node_reason
    cutoff = _date(graph.manifest["snapshot_cutoff"], "snapshot_cutoff")
    interval = query.get("legal_interval")
    if isinstance(interval, dict):
        if _content_history_window(edge, graph, query, context, issue_id, history_window) is None:
            return "NO_COMMON_TEMPORAL_INTERSECTION"
        return None
    legal_as_of = _date(query.get("legal_as_of"), "legal_as_of")
    if legal_as_of > cutoff:
        return "AFTER_SNAPSHOT"
    if edge.get("edge_type") in SEMANTIC_EDGES:
        if edge.get("edge_type") in {
            "AFFECTS",
            "CREATES_VERSION",
            "ENDS_VERSION",
            "VERSION_SUCCESSION",
        }:
            if edge.get("edge_type") == "VERSION_SUCCESSION":
                action_id = edge.get("derived_from_action_id", edge.get("via_action_id"))
                if not isinstance(action_id, str):
                    raise KeyError(("LEGISLATIVE_ACTION", action_id))
                action_key: tuple[str, str] = ("LEGISLATIVE_ACTION", action_id)
            else:
                action_key = (edge["source_entity_type"], edge["source_entity_id"])
            action = graph.nodes[action_key]
            effective_date = action.get("effective_date")
            if action.get("effective_date_bound_state") != "KNOWN" or not effective_date:
                return "UNKNOWN_BOUND"
            if _date(effective_date, "effective_date") > legal_as_of:
                return "FUTURE_ACTION"
        else:
            start, end = edge.get("valid_from"), edge.get("valid_to")
            if edge.get("start_bound_state") != "KNOWN" or not start:
                return "UNKNOWN_BOUND"
            if _date(start, "valid_from") > legal_as_of:
                return "OUTSIDE_INTERVAL"
            if end is not None:
                if edge.get("end_bound_state") != "KNOWN":
                    return "UNKNOWN_BOUND"
                if legal_as_of >= _date(end, "valid_to"):
                    return "OUTSIDE_INTERVAL"
            elif edge.get("end_bound_state") != "OPEN_ENDED_VERIFIED":
                return "UNKNOWN_BOUND"
            elif not edge.get("closure_verified_through") or legal_as_of > _date(
                edge["closure_verified_through"], "closure_verified_through"
            ):
                return "CLOSURE_NOT_VERIFIED"
    return None


def _intersect_windows(left: tuple[str, str], right: tuple[str, str]) -> tuple[str, str] | None:
    start = max(left[0], right[0])
    end = min(left[1], right[1])
    return (start, end) if start < end else None


def _content_history_window(
    edge: dict | None,
    graph: GraphStore,
    query: dict,
    context: QueryEligibilityContext,
    issue_id: str,
    prior_window: tuple[str, str] | None = None,
    endpoint_keys: list[tuple[str, str]] | None = None,
) -> tuple[str, str] | None:
    """Tính giao nửa kín giữa query, endpoint và mọi edge trên đường đi."""
    interval = query.get("legal_interval")
    if not isinstance(interval, dict):
        return None
    start = _date(interval.get("start"), "legal_interval.start")
    end_inclusive = _date(interval.get("end"), "legal_interval.end")
    cutoff = _date(graph.manifest["snapshot_cutoff"], "snapshot_cutoff")
    if start > end_inclusive or end_inclusive > cutoff:
        return None
    query_window = (start.isoformat(), (end_inclusive + timedelta(days=1)).isoformat())
    window = _intersect_windows(query_window, prior_window) if prior_window else query_window
    if window is None:
        return None

    endpoints = list(endpoint_keys or [])
    action_event = isinstance(edge, dict) and edge.get("edge_type") in {
        "AFFECTS",
        "CREATES_VERSION",
        "ENDS_VERSION",
        "VERSION_SUCCESSION",
    }
    if action_event and isinstance(edge, dict):
        action_id = (
            edge.get("derived_from_action_id", edge.get("via_action_id"))
            if edge.get("edge_type") == "VERSION_SUCCESSION"
            else edge.get("source_entity_id")
        )
        action = (
            graph.nodes.get(("LEGISLATIVE_ACTION", action_id), {})
            if isinstance(action_id, str)
            else {}
        )
        if action.get("effective_date_bound_state") != "KNOWN":
            return None
        event = _date(action.get("effective_date"), "effective_date")
        # Endpoint trước/sau không cần cùng có hiệu lực tại đúng mốc thay đổi.
        if prior_window and not prior_window[0] <= event.isoformat() <= prior_window[1]:
            return None
        for prefix in ("source_", "target_"):
            if edge.get(prefix + "entity_type") != "PROVISION_VERSION":
                continue
            segments = context.applicable_segments_by_issue_entity.get(
                (issue_id, edge[prefix + "entity_id"]), ()
            )
            if not any(
                segment["start_inclusive"] <= event.isoformat() <= segment["end_exclusive"]
                for segment in segments
            ):
                return None
        return _intersect_windows(
            query_window, (event.isoformat(), (event + timedelta(days=1)).isoformat())
        )
    if isinstance(edge, dict):
        for prefix in ("source_", "target_"):
            et, eid = edge.get(prefix + "entity_type"), edge.get(prefix + "entity_id")
            if isinstance(et, str) and isinstance(eid, str):
                endpoints.append((et, eid))
    for entity_type, entity_id in endpoints:
        if entity_type != "PROVISION_VERSION":
            continue
        segments = context.applicable_segments_by_issue_entity.get((issue_id, entity_id), ())
        if not segments:
            return None
        overlaps = [
            _intersect_windows(
                window,
                (
                    _date(segment.get("start_inclusive"), "segment.start_inclusive").isoformat(),
                    _date(segment.get("end_exclusive"), "segment.end_exclusive").isoformat(),
                ),
            )
            for segment in segments
        ]
        overlaps = [value for value in overlaps if value is not None]
        if not overlaps:
            return None
        window = max(overlaps, key=lambda value: (value[0], value[1]))

    if isinstance(edge, dict) and edge.get("edge_type") in SEMANTIC_EDGES:
        if edge.get("edge_type") in {
            "AFFECTS",
            "CREATES_VERSION",
            "ENDS_VERSION",
            "VERSION_SUCCESSION",
        }:
            if edge.get("edge_type") == "VERSION_SUCCESSION":
                action_id = edge.get("derived_from_action_id", edge.get("via_action_id"))
                action = (
                    graph.nodes.get(("LEGISLATIVE_ACTION", action_id))
                    if isinstance(action_id, str)
                    else None
                )
            else:
                action = graph.nodes.get((edge["source_entity_type"], edge["source_entity_id"]))
            effective = action.get("effective_date") if action else None
            if not action or action.get("effective_date_bound_state") != "KNOWN" or not effective:
                return None
            edge_start = _date(effective, "effective_date")
            edge_end = cutoff + timedelta(days=1)
        else:
            effective = edge.get("valid_from")
            if edge.get("start_bound_state") != "KNOWN" or not effective:
                return None
            edge_start = _date(effective, "edge.valid_from")
            edge_end_raw = edge.get("valid_to")
            if edge_end_raw is not None:
                if edge.get("end_bound_state") != "KNOWN":
                    return None
                edge_end = _date(edge_end_raw, "edge.valid_to")
            else:
                if edge.get("end_bound_state") != "OPEN_ENDED_VERIFIED":
                    return None
                closure = edge.get("closure_verified_through")
                if not closure or _date(closure, "closure_verified_through") < cutoff:
                    return None
                edge_end = _date(closure, "closure_verified_through") + timedelta(days=1)
        window = _intersect_windows(window, (edge_start.isoformat(), edge_end.isoformat()))
    return window


def _unit_evidence_reason(graph: GraphStore, unit: dict) -> str | None:
    """Check the source proof used by a provision retrieval unit."""
    if unit.get("verification_status") != "VERIFIED":
        return "UNVERIFIED_UNIT"
    if unit.get("normative_retrieval_eligible") is not True:
        return "UNIT_NOT_ELIGIBLE"
    text = unit.get("retrieval_text", unit.get("text_raw"))
    digest = unit.get("content_hash")
    if (
        not isinstance(text, str)
        or not isinstance(digest, str)
        or hashlib.sha256(text.encode("utf-8")).hexdigest() != digest
    ):
        return "UNIT_CONTENT_HASH_MISMATCH"
    src_type, src_id = unit.get("source_entity_type"), unit.get("source_entity_id")
    if not isinstance(src_type, str) or not isinstance(src_id, str):
        return "MISSING_UNIT_SOURCE"
    source_key = (src_type, src_id)
    source_node = graph.nodes.get(source_key)
    if source_node is None or source_key[0] != "PROVISION_VERSION":
        return "MISSING_UNIT_SOURCE"
    if (
        source_node.get("verification_status") != "VERIFIED"
        or source_node.get("normative_graph_eligible") is not True
    ):
        return "ENDPOINT_NOT_ELIGIBLE"
    provenance = unit.get("provenance")
    if isinstance(provenance, dict) and isinstance(provenance.get("artifact_ids"), list):
        artifact_ids = provenance["artifact_ids"]
        if any(not isinstance(artifact_id, str) for artifact_id in artifact_ids):
            return "MISSING_PROVENANCE"
        if len(set(artifact_ids)) > 1:
            return "MULTI_SOURCE_PROVENANCE_INCOMPLETE"
    entries = [provenance] if isinstance(provenance, dict) else provenance
    if not isinstance(entries, list) or not entries:
        return "MISSING_PROVENANCE"
    for entry in entries:
        if not isinstance(entry, dict):
            return "MISSING_PROVENANCE"
        artifact_id = entry.get("artifact_id")
        locator = entry.get("artifact_locator") or entry.get("source_locator")
        span = entry.get("source_span")
        if isinstance(span, dict):
            start, end = span.get("start"), span.get("end")
            span_hash = span.get("content_hash")
            span_text = span.get("text")
        else:
            start, end = entry.get("source_span_start"), entry.get("source_span_end")
            span_hash = None
            span_text = entry.get("source_span_text")
        source_hash = entry.get("source_content_hash") or span_hash
        if (
            not isinstance(artifact_id, str)
            or not artifact_id
            or not isinstance(locator, str)
            or not locator
            or not isinstance(source_hash, str)
            or not source_hash
            or type(start) is not int
            or type(end) is not int
            or not 0 <= start < end
            or (isinstance(span, dict) and (not isinstance(span_text, str) or not span_text))
            or (
                graph.manifest["graph_role"] != "FIXTURE"
                and not isinstance(span, dict)
                and (not isinstance(span_text, str) or not span_text)
            )
        ):
            return "MISSING_PROVENANCE"
        if (
            entry.get("source_locator") is not None
            and entry.get("artifact_locator") is not None
            and entry["source_locator"] != entry["artifact_locator"]
        ):
            return "PROVENANCE_LOCATOR_MISMATCH"
        if "artifact_ids" in entry and (
            not isinstance(entry["artifact_ids"], list) or artifact_id not in entry["artifact_ids"]
        ):
            return "UNLINKED_PROVENANCE"
        if span_hash is not None and span_hash != source_hash:
            return "PROVENANCE_HASH_MISMATCH"
        artifact = graph.nodes.get(("SOURCE_ARTIFACT", artifact_id))
        if artifact is None:
            return "MISSING_SOURCE_ARTIFACT"
        artifact_hash = entry.get("artifact_sha256")
        if artifact_hash is not None and artifact_hash != artifact.get("sha256"):
            return "PROVENANCE_HASH_MISMATCH"
        asserted = [
            graph.edges[edge_id]
            for edge_id in graph.outgoing.get(source_key, ())
            if graph.edges[edge_id]["edge_type"] == "ASSERTED_BY"
            and graph.edges[edge_id]["target_entity_id"] == artifact_id
        ]
        if not asserted and (
            graph.manifest["graph_role"] == "NORMATIVE"
            or source_node.get("artifact_id") != artifact_id
        ):
            return "UNLINKED_PROVENANCE"
        # A node's artifact_id may supply fixture lineage only when no explicit
        # assertion exists. It must never override rejected/ineligible proof.
        if asserted:
            verified = [edge for edge in asserted if edge.get("verification_status") == "VERIFIED"]
            if not verified:
                return "UNVERIFIED_EDGE"
            asserted = [edge for edge in verified if edge.get("normative_graph_eligible") is True]
            if not asserted:
                return "EDGE_NOT_ELIGIBLE"
        if source_node.get("artifact_id") == artifact_id and source_node.get(
            "source_content_hash"
        ) not in (None, source_hash):
            return "PROVENANCE_HASH_MISMATCH"
        if asserted and not any(
            edge.get("artifact_locator") == locator
            and edge.get("source_content_hash") == source_hash
            for edge in asserted
        ):
            return "PROVENANCE_HASH_MISMATCH"
    return None


def _unit_interval_reason(
    unit: dict, legal_as_of: date, cutoff: date, graph: GraphStore | None = None
) -> str | None:
    if unit.get("normative_retrieval_eligible") is not True:
        return "UNIT_NOT_ELIGIBLE"
    if unit.get("source_entity_type") != "PROVISION_VERSION":
        return None
    if graph is not None:
        source_reason = _unit_evidence_reason(graph, unit)
        if source_reason:
            return source_reason
    temporal = unit.get("temporal") or {}
    interval = temporal.get("legal_interval") if isinstance(temporal, dict) else None
    if not isinstance(interval, dict):
        return "UNKNOWN_BOUND"
    start, end = interval.get("valid_from"), interval.get("valid_to")
    if interval.get("start_bound_state") != "KNOWN" or not start:
        return "UNKNOWN_BOUND"
    if legal_as_of < _date(start, "unit.valid_from"):
        return "OUTSIDE_INTERVAL"
    if end is not None:
        if interval.get("end_bound_state") != "KNOWN" or legal_as_of >= _date(end, "unit.valid_to"):
            return "OUTSIDE_INTERVAL"
    elif (
        interval.get("end_bound_state") != "OPEN_ENDED_VERIFIED"
        or interval.get("verification_status") != "OPEN_ENDED_VERIFIED"
    ):
        return "UNKNOWN_BOUND"
    closure = interval.get("closure_verified_through") or temporal.get("closure_verified_through")
    if end is None and (
        not closure
        or legal_as_of > _date(closure, "closure_verified_through")
        or cutoff > _date(closure, "closure_verified_through")
    ):
        return "CLOSURE_NOT_VERIFIED"
    return None


def _content_unit_reason(
    unit: dict,
    graph: GraphStore,
    context: QueryEligibilityContext,
    issue_id: str,
) -> str | None:
    """Dùng TRUE theo issue và proof nguồn mà không nâng trạng thái unit offline."""
    entity_type = unit.get("source_entity_type")
    entity_id = unit.get("source_entity_id")
    if unit.get("unit_type") in SUPPORT_TYPES:
        return _support_source_reason(unit, graph, context, issue_id)
    if entity_type != "PROVISION_VERSION":
        return "DIAGNOSTIC_ONLY_ENTITY"
    if not isinstance(entity_id, str):
        return "INELIGIBLE_ENDPOINT"
    if entity_id not in context.eligible_entity_ids_by_issue.get(issue_id, frozenset()):
        status = context.decision_status_by_issue_entity.get((issue_id, entity_id))
        return "UNKNOWN_APPLICABILITY" if status == "UNKNOWN" else "INELIGIBLE_ENDPOINT"
    if not _verified_version_content(unit) or not _verified_provenance(unit):
        return "SOURCE_CONTENT_PROOF_MISSING"
    node = graph.nodes.get(("PROVISION_VERSION", entity_id))
    if node is None:
        return "MISSING_UNIT_SOURCE"
    node_reason = _content_node_reason(node, graph, context, issue_id)
    if node_reason:
        return node_reason
    raw_text = unit.get("text_raw")
    retrieval_text = unit.get("retrieval_text", raw_text)
    if not isinstance(raw_text, str) or not isinstance(retrieval_text, str):
        return "UNIT_CONTENT_HASH_MISMATCH"
    raw_hash = hashlib.sha256(raw_text.encode("utf-8")).hexdigest()
    retrieval_hash = hashlib.sha256(retrieval_text.encode("utf-8")).hexdigest()
    if (
        (
            unit.get("source_content_verification") or node.get("source_content_verification") or {}
        ).get("version_content_sha256")
        != raw_hash
        or node.get("content_hash") != raw_hash
        or unit.get("content_hash") != retrieval_hash
        or node.get("retrieval_content_hash") != retrieval_hash
    ):
        return "UNIT_CONTENT_HASH_MISMATCH"
    return None


def _support_edges(unit: dict, graph: GraphStore) -> list[dict]:
    """Resolve Action hoặc relation đúng identity, không ghép theo text tương tự."""
    entity_id = unit.get("source_entity_id")
    if not isinstance(entity_id, str):
        return []
    if unit.get("source_entity_type") == "LEGISLATIVE_ACTION":
        return [
            graph.edges[key]
            for key in graph.outgoing.get(("LEGISLATIVE_ACTION", entity_id), ())
            if graph.edges[key].get("edge_type") in {"AFFECTS", "CREATES_VERSION", "ENDS_VERSION"}
        ]
    return graph.relations_by_id.get(entity_id, [])


def _support_source_reason(
    unit: dict, graph: GraphStore, context: QueryEligibilityContext, issue_id: str
) -> str | None:
    """Kiểm lại text support trên version khẳng định và endpoint đã resolve."""
    entity_id = unit.get("source_entity_id")
    if not isinstance(entity_id, str) or entity_id not in context.eligible_entity_ids_by_issue.get(
        issue_id, frozenset()
    ):
        return "UNKNOWN_SUPPORT_ELIGIBILITY"
    provenance = unit.get("provenance") or {}
    if not _verified_provenance(unit):
        return "MISSING_PROVENANCE"
    edges = _support_edges(unit, graph)
    if not edges:
        return "UNRESOLVED_SUPPORT_MAPPING"
    if unit.get("unit_type") == "LEGISLATIVE_ACTION":
        action = graph.nodes.get(("LEGISLATIVE_ACTION", entity_id), {})
        transitions = unit.get("version_transitions") or [unit]
        action_type = unit.get("action_type")
        required_fields = (
            {
                "ADD": [("creates_version_id", "CREATES_VERSION")],
                "REPEAL": [("ends_version_id", "ENDS_VERSION")],
                "AMEND": [
                    ("ends_version_id", "ENDS_VERSION"),
                    ("creates_version_id", "CREATES_VERSION"),
                ],
                "REPLACE": [
                    ("ends_version_id", "ENDS_VERSION"),
                    ("creates_version_id", "CREATES_VERSION"),
                ],
            }.get(action_type, [])
            if isinstance(action_type, str)
            else []
        )
        if (
            action.get("verification_status") != "VERIFIED"
            or not required_fields
            or not isinstance(transitions, list)
            or not transitions
        ):
            return "UNVERIFIED_ACTION_BINDING"
        for transition in transitions:
            for field, kind in required_fields:
                if (
                    not isinstance(transition, dict)
                    or not isinstance(transition.get(field), str)
                    or not any(
                        edge.get("edge_type") == kind
                        and edge.get("target_entity_id") == transition[field]
                        and not _edge_link_error(edge, graph.nodes)
                        and edge.get("verification_status") == "VERIFIED"
                        and _content_semantic_source_proof_ok(edge, graph.nodes)
                        for edge in edges
                    )
                ):
                    return "UNRESOLVED_ACTION_ENDPOINT"
    text = unit.get("text_raw")
    retrieval = unit.get("retrieval_text")
    if (
        not isinstance(text, str)
        or not isinstance(retrieval, str)
        or hashlib.sha256(retrieval.encode()).hexdigest() != unit.get("content_hash")
    ):
        return "UNIT_CONTENT_HASH_MISMATCH"
    for edge in edges:
        if (
            _edge_link_error(edge, graph.nodes)
            or edge.get("verification_status") != "VERIFIED"
            or not _content_semantic_source_proof_ok(edge, graph.nodes)
        ):
            continue
        if any(
            _content_node_reason(
                graph.nodes[(edge[prefix + "entity_type"], edge[prefix + "entity_id"])],
                graph,
                context,
                issue_id,
            )
            for prefix in ("source_", "target_")
        ):
            continue
        source_vid = edge.get("source_version_id")
        source = (
            graph.nodes.get(("PROVISION_VERSION", source_vid), {})
            if isinstance(source_vid, str)
            else {}
        )
        proof = source.get("source_content_verification") or {}
        span_binding = edge.get("source_action_span_binding") or edge
        if (
            provenance.get("artifact_id") != edge.get("artifact_id")
            or provenance.get("artifact_sha256") != proof.get("artifact_sha256")
            or provenance.get("source_content_hash") != span_binding.get("source_content_hash")
            or provenance.get("source_locator") != edge.get("artifact_locator")
            or not text
            or text not in source.get("text_raw", "")
        ):
            continue
        span = provenance.get("source_span") or {}
        if (
            span.get("text") != edge.get("source_span_text")
            or span.get("start") != span_binding.get("source_span_start")
            or span.get("end") != span_binding.get("source_span_end")
        ):
            continue
        if (
            "source_span_segments" in span_binding
            and provenance.get("source_span_segments") != span_binding["source_span_segments"]
        ):
            continue
        if unit.get("unit_type") == "RELATION_SUMMARY":
            interval = (unit.get("temporal") or {}).get("legal_interval") or {}
            if any(
                interval.get(key) != edge.get(key)
                for key in ("valid_from", "valid_to", "start_bound_state", "end_bound_state")
            ):
                continue
        if unit.get("unit_type") == "LEGISLATIVE_ACTION":
            action = graph.nodes.get(("LEGISLATIVE_ACTION", entity_id), {})
            if any(
                action.get(key) != unit.get(key)
                for key in ("action_type", "target_entity_type", "target_entity_id")
            ) or any(
                action.get(key) != (unit.get("temporal") or {}).get(key)
                for key in ("effective_date", "effective_date_bound_state")
            ):
                continue
        return None
    return "SUPPORT_SOURCE_BINDING_MISMATCH"


def _validated_content_role_bindings(
    query_plan: dict,
    units: dict[str, dict],
    context: QueryEligibilityContext,
    issue_id: str,
    seeds: list[dict],
    role_assignments: dict[str, list[str]] | None,
    role_assignment_proofs: list[dict] | None,
) -> tuple[dict[str, list[str]], list[dict]]:
    """Replay bộ phân loại cue và bind role với unit, issue cùng seed gốc."""
    from .c1_evidence import build_source_role_assignments

    seed_entity_ids: set[str] = {
        eid
        for row in seeds
        if isinstance(row, dict)
        and row.get("source_entity_type") == "PROVISION_VERSION"
        and isinstance((eid := row.get("source_entity_id")), str)
    }
    expected_by_issue, expected_proofs_by_issue = build_source_role_assignments(
        query_plan,
        list(units.values()),
        context.eligible_entity_ids_by_issue,
        context.source_proof_by_entity,
        {issue_id: seed_entity_ids},
    )
    expected = expected_by_issue.get(issue_id, {})
    expected_proofs = expected_proofs_by_issue.get(issue_id, [])
    if role_assignments is not None and role_assignments != expected:
        raise GraphInputError("ROLE_ASSIGNMENT_MISMATCH", issue_id)
    if role_assignment_proofs is not None and role_assignment_proofs != expected_proofs:
        raise GraphInputError("ROLE_ASSIGNMENT_PROOF_MISMATCH", issue_id)
    return copy.deepcopy(expected), copy.deepcopy(expected_proofs)


def _step(edge: dict, direction: str, reason: str, policy_version: str) -> dict:
    return {
        "edge_id": edge["edge_id"],
        "edge_type": edge["edge_type"],
        "source_entity_type": edge["source_entity_type"],
        "source_entity_id": edge["source_entity_id"],
        "target_entity_type": edge["target_entity_type"],
        "target_entity_id": edge["target_entity_id"],
        "traversal_direction": direction,
        "artifact_id": edge.get("artifact_id"),
        "artifact_locator": edge.get("artifact_locator"),
        "source_span_start": edge.get("source_span_start"),
        "source_span_end": edge.get("source_span_end"),
        "source_content_hash": edge.get("source_content_hash"),
        "expansion_reason": reason,
        "eligibility_decision": "ACCEPTED",
        "policy_version": policy_version,
    }


def expand_from_seeds(
    graph: GraphStore,
    units: dict[str, dict],
    query: dict,
    seeds: list[dict],
    config: dict,
    *,
    eligibility_context: QueryEligibilityContext | None = None,
    issue_id: str | None = None,
    role_assignments: dict[str, list[str]] | None = None,
    role_assignment_proofs: list[dict] | None = None,
    work_budget: GraphTraversalBudget | None = None,
) -> dict:
    """Mở rộng seed có edge đã xác minh với thứ tự candidate/path ổn định."""
    if work_budget is None:
        work_budget = GraphTraversalBudget(
            max_nodes_examined=config.get("max_nodes_examined", 2000),
            max_edges_examined=config.get("max_edges_examined", 10000),
        )
    if (
        not isinstance(work_budget, GraphTraversalBudget)
        or any(
            type(value) is not int or value < 0
            for value in (
                work_budget.max_nodes_examined,
                work_budget.max_edges_examined,
                work_budget.nodes_examined,
                work_budget.edges_examined,
            )
        )
        or (
            work_budget.nodes_examined > work_budget.max_nodes_examined
            or work_budget.edges_examined > work_budget.max_edges_examined
        )
    ):
        raise GraphInputError("INVALID_CONFIG", "work_budget")
    work_budget_start = {
        "nodes_examined": work_budget.nodes_examined,
        "edges_examined": work_budget.edges_examined,
    }

    def work_budget_result() -> dict:
        return {
            "max_nodes_examined": work_budget.max_nodes_examined,
            "max_edges_examined": work_budget.max_edges_examined,
            "start": work_budget_start,
            "end": {
                "nodes_examined": work_budget.nodes_examined,
                "edges_examined": work_budget.edges_examined,
            },
        }

    content_mode = graph.manifest.get("graph_role") == "CONTENT_QUERY_SCOPED"
    query_scope = None
    original_query = query
    if content_mode:
        scoped = _content_query_scope(query, graph, eligibility_context, issue_id)
        if scoped is None or eligibility_context is None or issue_id is None:
            raise GraphInputError("QUERY_ELIGIBILITY_CONTEXT_REQUIRED", "content graph")
        query, scoped_issue = scoped
        query_scope = {
            "issue_id": issue_id,
            "query_plan_sha256": eligibility_context.query_plan_sha256,
            "logical_units_sha256": eligibility_context.logical_units_sha256,
            "receipt_sha256": eligibility_context.receipt_sha256,
            "legal_as_of": scoped_issue.get("legal_as_of"),
            "legal_interval": (
                {
                    "start": scoped_issue["legal_interval"]["start"],
                    "end": scoped_issue["legal_interval"]["end"],
                }
                if isinstance(scoped_issue.get("legal_interval"), dict)
                else None
            ),
            "time_basis": scoped_issue.get("time_basis"),
        }
    if (
        query.get("intent")
        not in {
            "LEGAL_STATE",
            "APPLICABILITY_WITH_FACTS" if content_mode else "LEGAL_STATE",
            "INTERDOCUMENT_APPLICATION" if content_mode else "LEGAL_STATE",
            "CHANGE_HISTORY" if content_mode else "LEGAL_STATE",
        }
        or any(
            issue.get("time_basis") not in (None, "LEGAL_STATE")
            for issue in query.get("issues", [])
        )
        and not content_mode
    ):
        return {
            "status": "UNSUPPORTED",
            "reason_code": "UNSUPPORTED_PROFILE",
            "candidates": [],
            "paths": [],
            "decisions": [],
            "budget": {
                "policy_version": config.get("policy_version", "m1"),
                "work_budget": work_budget_result(),
            },
        }
    cutoff = _date(query.get("snapshot_cutoff"), "snapshot_cutoff")
    is_interval_query = content_mode and isinstance(query.get("legal_interval"), dict)
    legal_as_of = None if is_interval_query else _date(query.get("legal_as_of"), "legal_as_of")
    if (
        cutoff != _date(graph.manifest["snapshot_cutoff"], "snapshot_cutoff")
        or query.get("graph_snapshot_id") != graph.manifest["graph_snapshot_id"]
    ):
        raise GraphInputError("SNAPSHOT_MISMATCH", query.get("query_id", "query"))
    if is_interval_query:
        interval = query["legal_interval"]
        interval_start = _date(interval.get("start"), "legal_interval.start")
        interval_end = _date(interval.get("end"), "legal_interval.end")
        if interval_start > interval_end:
            raise GraphInputError("INVALID_INTERVAL", query.get("query_id", "query"))
        if interval_end > cutoff:
            raise GraphInputError("AFTER_SNAPSHOT", query.get("query_id", "query"))
    elif legal_as_of is not None and legal_as_of > cutoff:
        raise GraphInputError("AFTER_SNAPSHOT", query.get("query_id", "query"))
    max_hops = config.get("max_hops", 1)
    max_nodes = config.get("max_nodes", 100)
    candidate_budget = config.get("candidate_budget", 100)
    expansion_candidate_budget = candidate_budget
    expansion_node_budget = max_nodes
    if content_mode:
        expansion_candidate_budget = config.get(
            "expansion_candidate_budget", min(200, candidate_budget * 2)
        )
        expansion_node_budget = config.get("expansion_node_budget", min(200, max_nodes * 2))
    max_paths = config.get("max_paths", 200)
    max_steps = config.get("max_physical_steps", 4)
    if (
        any(
            type(value) is not int or value < 1
            for value in (
                max_hops,
                max_nodes,
                candidate_budget,
                expansion_candidate_budget,
                expansion_node_budget,
                max_paths,
                max_steps,
            )
        )
        or candidate_budget > 100
        or expansion_candidate_budget > 200
        or expansion_node_budget > 200
        or max_hops > 2
    ):
        raise GraphInputError("INVALID_CONFIG", "budgets")
    by_entity: dict[tuple[str, str], list[dict]] = defaultdict(list)
    for unit in units.values():
        by_entity[(unit["source_entity_type"], unit["source_entity_id"])].append(unit)
    for values in by_entity.values():
        values.sort(key=lambda row: row["unit_id"])
    unit_reasons = {}
    for uid, unit in units.items():
        if (
            unit.get("source_entity_type") != "PROVISION_VERSION"
            and unit.get("unit_type") not in SUPPORT_TYPES
        ):
            continue
        if content_mode and eligibility_context is not None and issue_id is not None:
            reason = _content_unit_reason(unit, graph, eligibility_context, issue_id)
        else:
            if legal_as_of is None:
                raise GraphInputError("MISSING_LEGAL_AS_OF", uid)
            reason = _unit_interval_reason(unit, legal_as_of, cutoff, graph)
        if (
            reason is None
            and is_interval_query
            and eligibility_context is not None
            and issue_id is not None
            and _content_history_window(
                None,
                graph,
                query,
                eligibility_context,
                issue_id,
                endpoint_keys=[("PROVISION_VERSION", unit["source_entity_id"])],
            )
            is None
        ):
            reason = "NO_VERIFIED_APPLICABLE_SEGMENT"
        unit_reasons[uid] = reason
    roles = tuple(
        dict.fromkeys(
            [
                *query.get("required_evidence_roles", []),
                *(issue["evidence_role"] for issue in query.get("issues", [])),
            ]
        )
    )
    validated_role_proofs: list[dict] = []
    if content_mode and eligibility_context is not None and issue_id is not None:
        role_by_entity, validated_role_proofs = _validated_content_role_bindings(
            original_query,
            units,
            eligibility_context,
            issue_id,
            seeds,
            role_assignments,
            role_assignment_proofs,
        )
    else:
        role_by_entity = role_assignments or query.get("role_assignments", {})
    if not role_by_entity and not content_mode:
        role_by_entity = {
            seed.get("source_entity_id"): list(seed.get("roles", []))
            for seed in seeds
            if isinstance(seed.get("source_entity_id"), str)
            and isinstance(seed.get("roles", []), list)
        }
    required_chains = {tuple(chain) for chain in query.get("required_edge_chains", [])}
    policy_version = config.get("policy_version", "m1")
    if not isinstance(policy_version, str) or not policy_version:
        raise GraphInputError("INVALID_CONFIG", "policy_version")
    candidates: dict[tuple[str, str], dict] = {}
    roles_set = frozenset(roles)
    candidate_prov_roles: dict[tuple[str, str], frozenset[str]] = {}
    role_cover_counts: Counter[str] = Counter()
    retained_path_nodes: set[tuple[str, str]] = set()

    def _register_candidate_roles(candidate_key: tuple[str, str], candidate: dict) -> None:
        # Lưu chỉ số phủ role theo từng candidate để kiểm missing_roles và eviction trong O(1).
        covered = (
            frozenset(role for role in candidate["roles"] if role in roles_set)
            if candidate["entity_type"] == "PROVISION_VERSION"
            and any(unit_reasons[uid] is None for uid in candidate["unit_ids"])
            else frozenset()
        )
        candidate_prov_roles[candidate_key] = covered
        for role in covered:
            role_cover_counts[role] += 1

    def _unregister_candidate_roles(candidate_key: tuple[str, str]) -> None:
        for role in candidate_prov_roles.pop(candidate_key, ()):
            role_cover_counts[role] -= 1

    paths: list[dict] = []
    discovery_paths: list[dict] = []
    decisions: list[dict] = []
    frontier = deque()
    # Node trung gian vẫn được duyệt; trong C1 chúng không chiếm quota evidence.
    traversal_nodes: set[tuple[str, str]] = set()
    seen_states: set[tuple] = set()
    retained_endpoints: set[tuple] = set()
    budget_exhaustion_reason = None

    for seed in sorted(
        seeds, key=lambda row: (row["rank"], row["source_entity_type"], row["source_entity_id"])
    ):
        key = (seed["source_entity_type"], seed["source_entity_id"])
        if key not in graph.nodes and key[0] != "RELATION":
            raise GraphInputError("MISSING_SEED_ENDPOINT", str(key))
        if key[0] == "RELATION":
            edge_id = seed.get("edge_id")
            if not edge_id or edge_id not in graph.edges:
                decisions.append(
                    {
                        "stage": "SEED",
                        "reason_code": "UNRESOLVED_RELATION_MAPPING",
                        "seed_id": key[1],
                    }
                )
                continue
            edge = graph.edges[edge_id]
            relation_units = [units[uid] for uid in seed["unit_ids"]]
            if any(
                unit.get("unit_type") != "RELATION_SUMMARY"
                or unit.get("content_hash") != seed.get("lineage_hash")
                for unit in relation_units
            ):
                decisions.append(
                    {
                        "stage": "SEED",
                        "reason_code": "UNRESOLVED_RELATION_MAPPING",
                        "seed_id": key[1],
                    }
                )
                continue

            def same_lineage(unit: dict, edge: dict = edge) -> bool:
                provenance = unit.get("provenance")
                if not isinstance(provenance, dict):
                    return False
                span = provenance.get("source_span")
                if not isinstance(span, dict):
                    return False
                return (
                    provenance.get("artifact_id") == edge.get("artifact_id")
                    and provenance.get("artifact_locator") == edge.get("artifact_locator")
                    and provenance.get("source_content_hash") == edge.get("source_content_hash")
                    and span.get("start") == edge.get("source_span_start")
                    and span.get("end") == edge.get("source_span_end")
                    and span.get("text") == edge.get("source_span_text")
                )

            if any(not same_lineage(unit) for unit in relation_units):
                decisions.append(
                    {"stage": "SEED", "reason_code": "RELATION_LINEAGE_MISMATCH", "seed_id": key[1]}
                )
                continue
            gate_reason = runtime_gate(
                edge,
                graph,
                query,
                eligibility_context=eligibility_context,
                issue_id=issue_id,
            )
            if gate_reason:
                decisions.append({"stage": "SEED", "reason_code": gate_reason, "seed_id": key[1]})
                continue
            key = (edge["source_entity_type"], edge["source_entity_id"])
            candidate_unit_ids = [row["unit_id"] for row in by_entity.get(key, [])]
        else:
            candidate_unit_ids = list(seed["unit_ids"])
        if key[0] in {"PROVISION_VERSION", "LEGISLATIVE_ACTION"}:
            if not candidate_unit_ids:
                decisions.append(
                    {
                        "stage": "SEED",
                        "reason_code": "MISSING_UNIT",
                        "seed_id": seed["source_entity_id"],
                    }
                )
                continue
            reasons = [unit_reasons[uid] for uid in candidate_unit_ids]
            if all(reasons):
                decisions.append(
                    {
                        "stage": "SEED",
                        "reason_code": reasons[0],
                        "seed_id": seed["source_entity_id"],
                    }
                )
                continue
        if key not in candidates:
            if (
                len(candidates) >= expansion_candidate_budget
                or len(candidates) >= expansion_node_budget
            ):
                decisions.append(
                    {
                        "stage": "TRAVERSAL",
                        "reason_code": "BUDGET_EXCEEDED"
                        if len(candidates) >= expansion_candidate_budget
                        else "NODE_BUDGET",
                        "seed_id": seed["source_entity_id"],
                    }
                )
                continue
            candidates[key] = {
                "entity_type": key[0],
                "entity_id": key[1],
                "unit_ids": candidate_unit_ids,
                "origin": "SEED",
                "rank": seed["rank"],
                "roles": role_by_entity.get(key[1], []),
                "seed_id": seed["source_entity_id"],
            }
            _register_candidate_roles(key, candidates[key])
        traversal_nodes.add(key)
        initial_window = None
        if is_interval_query and eligibility_context is not None and issue_id is not None:
            initial_window = _content_history_window(
                None,
                graph,
                query,
                eligibility_context,
                issue_id,
                endpoint_keys=[key],
            )
            if initial_window is None:
                decisions.append(
                    {
                        "stage": "SEED",
                        "reason_code": "NO_VERIFIED_APPLICABLE_SEGMENT",
                        "seed_id": seed["source_entity_id"],
                    }
                )
                continue
        frontier.append((key, key, (), (key,), 0, 0, initial_window, False))
    seed_candidate_keys = set(candidates)
    while frontier:
        (
            current,
            seed_key,
            steps,
            visited,
            semantic_hops,
            physical_steps,
            active_window,
            discovery_only,
        ) = frontier.popleft()
        if current not in traversal_nodes:
            continue
        # Artifact chỉ là nút truy vết cuối, không làm cầu nối sang quy định khác.
        if current[0] == "SOURCE_ARTIFACT" or (steps and steps[-1]["edge_type"] in CONTEXT_EDGES):
            continue
        state = (
            (
                current,
                tuple(s["edge_type"] for s in steps if s["edge_type"] in SEMANTIC_EDGES),
                active_window,
                discovery_only,
            )
            if content_mode
            else (current, seed_key, tuple(s["edge_id"] for s in steps), active_window)
        )
        if state in seen_states:
            continue
        if work_budget.nodes_examined >= work_budget.max_nodes_examined:
            budget_exhaustion_reason = "MAX_NODES_EXAMINED"
            break
        seen_states.add(state)
        work_budget.nodes_examined += 1
        if physical_steps >= max_steps:
            decisions.append(
                {
                    "stage": "TRAVERSAL",
                    "reason_code": "PHYSICAL_STEP_BUDGET",
                    "entity_id": current[1],
                }
            )
            continue
        adjacency = heapq.merge(
            ((edge_id, "OUTGOING") for edge_id in graph.outgoing.get(current, ())),
            ((edge_id, "INCOMING") for edge_id in graph.incoming.get(current, ())),
        )
        for edge_id, direction in adjacency:
            if work_budget.edges_examined >= work_budget.max_edges_examined:
                budget_exhaustion_reason = "MAX_EDGES_EXAMINED"
                break
            work_budget.edges_examined += 1
            edge = graph.edges[edge_id]
            other = (
                (edge["target_entity_type"], edge["target_entity_id"])
                if direction == "OUTGOING"
                else (edge["source_entity_type"], edge["source_entity_id"])
            )
            decision = {
                "stage": "TRAVERSAL",
                "edge_id": edge_id,
                "direction": direction,
                "from_entity_id": current[1],
                "to_entity_id": other[1],
            }
            if other in visited:
                decisions.append({**decision, "reason_code": "CYCLE_PREVENTED"})
                continue
            semantic_prefix = tuple(
                step["edge_type"] for step in steps if step["edge_type"] in SEMANTIC_EDGES
            )
            policy_reason = traversal_policy(edge, query, direction, semantic_chain=semantic_prefix)
            if policy_reason:
                decisions.append({**decision, "reason_code": policy_reason})
                continue
            next_hops = semantic_hops + (edge["edge_type"] in SEMANTIC_EDGES)
            if next_hops > max_hops:
                decisions.append({**decision, "reason_code": "HOP_BUDGET"})
                continue
            missing_roles = [role for role in roles if role_cover_counts[role] <= 0]
            semantic_chain = (
                *semantic_prefix,
                *([edge["edge_type"]] if edge["edge_type"] in SEMANTIC_EDGES else []),
            )
            chain_required = next_hops == 2 and semantic_chain in required_chains
            if not content_mode and next_hops == 2 and not missing_roles and not chain_required:
                decisions.append({**decision, "reason_code": "HOP_NOT_REQUIRED"})
                continue
            reason = runtime_gate(
                edge,
                graph,
                query,
                eligibility_context=eligibility_context,
                issue_id=issue_id,
                history_window=active_window,
            )
            discovery_reason = None
            if (
                content_mode
                and not is_interval_query
                and edge["edge_type"] == "REFERENCES"
                and reason in {"UNKNOWN_BOUND", "CLOSURE_NOT_VERIFIED"}
            ):
                # runtime_gate đã kiểm span, provenance và eligibility của cả hai endpoint.
                # Thiếu interval của quan hệ chỉ cho discovery, tuyệt đối không tạo proof path.
                discovery_reason, reason = reason, None
            next_discovery_only = discovery_only or discovery_reason is not None
            if reason:
                decisions.append({**decision, "stage": "RUNTIME_GATE", "reason_code": reason})
                continue
            next_window = (
                _content_history_window(
                    edge,
                    graph,
                    query,
                    eligibility_context,
                    issue_id,
                    active_window,
                )
                if is_interval_query and eligibility_context is not None and issue_id is not None
                else None
            )
            if is_interval_query and next_window is None:
                decisions.append(
                    {
                        **decision,
                        "stage": "RUNTIME_GATE",
                        "reason_code": "NO_COMMON_TEMPORAL_INTERSECTION",
                    }
                )
                continue
            target_units = by_entity.get(other, [])
            if other[0] in {"PROVISION_VERSION", "LEGISLATIVE_ACTION"}:
                if not target_units:
                    decisions.append({**decision, "reason_code": "MISSING_UNIT"})
                    continue
                reasons = [unit_reasons[unit["unit_id"]] for unit in target_units]
                if all(reasons):
                    decisions.append({**decision, "reason_code": reasons[0]})
                    continue
            evidence_endpoint = other[0] in {"PROVISION_VERSION", *SUPPORT_TYPES.values()} and any(
                unit_reasons.get(unit["unit_id"]) is None for unit in target_units
            )
            # Provenance/identity-only path không được chiếm quota admission.
            # HAS_VERSION vẫn hợp lệ trong content graph nếu đường đi kết thúc ở evidence.
            content_path = next_hops > 0 or (
                content_mode
                and (
                    edge["edge_type"] == "HAS_VERSION"
                    or any(step["edge_type"] == "HAS_VERSION" for step in steps)
                )
            )
            retain_path = content_path and (not content_mode or evidence_endpoint)
            endpoint_key = (
                other,
                next_window,
                semantic_chain if required_chains else (),
                next_discovery_only,
            )
            if content_mode and (
                (next_hops == 0 and other in seed_candidate_keys)
                or endpoint_key in retained_endpoints
            ):
                retain_path = False
            retained_paths = discovery_paths if next_discovery_only else paths
            if retain_path and len(retained_paths) >= max_paths:
                decisions.append({**decision, "reason_code": "PATH_BUDGET"})
                # Quota lưu proof không được cắt frontier đang tìm ứng viên.
                retain_path = False
            if (
                retain_path
                and other not in candidates
                and (
                    len(candidates) >= expansion_candidate_budget
                    or len(candidates) >= expansion_node_budget
                )
            ):
                # Candidate graph bù role còn thiếu có thể thay seed thấp nhất nếu seed
                # đó chưa được dùng làm đầu mút của path hoặc evidence.
                new_roles = set(role_by_entity.get(other[1], [])) & set(missing_roles)
                evictable: list[tuple[str, str]] = (
                    [
                        key
                        for key, candidate in candidates.items()
                        if candidate["origin"] == "SEED"
                        and key != seed_key
                        and key not in retained_path_nodes
                        and all(
                            role not in roles_set
                            or (
                                role_cover_counts[role]
                                - (1 if role in candidate_prov_roles[key] else 0)
                            )
                            > 0
                            for role in candidate["roles"]
                        )
                    ]
                    if other[0] == "PROVISION_VERSION" and not next_discovery_only and new_roles
                    else []
                )
                if evictable:
                    evicted = max(evictable, key=lambda key: (candidates[key]["rank"], key))
                    decisions.append(
                        {
                            **decision,
                            "reason_code": "LOW_PRIORITY_SEED_REPLACED",
                            "seed_id": evicted[1],
                        }
                    )
                    del candidates[evicted]
                    _unregister_candidate_roles(evicted)
                    traversal_nodes.discard(evicted)
                    frontier = deque(
                        item for item in frontier if item[0] != evicted and item[1] != evicted
                    )
                else:
                    reason = (
                        "BUDGET_EXCEEDED"
                        if len(candidates) >= expansion_candidate_budget
                        else "NODE_BUDGET"
                    )
                    decisions.append({**decision, "reason_code": reason})
                    continue
            expansion_reason = (
                "REQUIRED_EDGE_CHAIN"
                if next_hops == 2 and chain_required
                else "MISSING_REQUIRED_ROLE"
                if next_hops == 2 and missing_roles
                else "EXPLICIT_ROLE_POLICY"
            )
            next_steps = (*steps, _step(edge, direction, expansion_reason, policy_version))
            if discovery_reason:
                next_steps[-1].update(
                    eligibility_decision="DISCOVERY_ONLY", discovery_reason=discovery_reason
                )
            path_id = None
            if retain_path:
                retained_endpoints.add(endpoint_key)
                path_id = (
                    "path:"
                    + hashlib.sha256(
                        json.dumps(
                            [
                                seed_key,
                                [(s["edge_id"], s["traversal_direction"]) for s in next_steps],
                            ],
                            sort_keys=True,
                        ).encode()
                    ).hexdigest()[:20]
                )
                retained_paths.append(
                    {
                        "path_id": path_id,
                        "seed": {"entity_type": seed_key[0], "entity_id": seed_key[1]},
                        "node_refs": [
                            {"entity_type": t, "entity_id": i} for t, i in (*visited, other)
                        ],
                        "steps": list(next_steps),
                        "physical_edge_count": physical_steps + 1,
                        "semantic_hop_count": next_hops,
                        **(
                            {
                                "applicable_interval": {
                                    "start_inclusive": next_window[0],
                                    "end_exclusive": next_window[1],
                                }
                            }
                            if next_window is not None
                            else {}
                        ),
                    }
                )
                retained_path_nodes.update((*visited, other))
            decisions.append(
                {
                    **decision,
                    "reason_code": "DISCOVERY_ONLY" if next_discovery_only else "ACCEPTED",
                    **({"discovery_reason": discovery_reason} if discovery_reason else {}),
                    **({"path_id": path_id} if path_id else {}),
                    "path_retained": retain_path,
                    "expansion_reason": expansion_reason,
                    "missing_roles": missing_roles if next_hops == 2 else [],
                    "required_edge_chain": list(semantic_chain) if chain_required else None,
                }
            )
            if other not in candidates and (
                not content_mode or (evidence_endpoint and retain_path)
            ):
                candidates[other] = {
                    "entity_type": other[0],
                    "entity_id": other[1],
                    "unit_ids": [row["unit_id"] for row in target_units],
                    "origin": "EXPANSION",
                    "rank": None,
                    "roles": role_by_entity.get(other[1], []),
                    "seed_id": seed_key[1],
                    **({"discovery_only": True} if next_discovery_only else {}),
                }
                _register_candidate_roles(other, candidates[other])
            elif other in candidates and retain_path and not next_discovery_only:
                candidates[other].pop("discovery_only", None)
            if other[0] != "SOURCE_ARTIFACT":
                traversal_nodes.add(other)
            if content_mode and retain_path and not next_discovery_only:
                support_refs = []
                for relation_id in {edge.get("relation_id"), edge["edge_id"]} - {None}:
                    relation_key = ("RELATION", relation_id)
                    relation_units = [
                        row
                        for row in by_entity.get(relation_key, [])
                        if unit_reasons.get(row["unit_id"]) is None
                    ]
                    if not relation_units:
                        continue
                    if relation_key not in candidates and len(candidates) >= min(
                        expansion_candidate_budget, expansion_node_budget
                    ):
                        decisions.append(
                            {
                                "stage": "TRAVERSAL",
                                "reason_code": "BUDGET_EXCEEDED",
                                "entity_id": relation_id,
                            }
                        )
                        continue
                    if relation_key not in candidates:
                        candidates[relation_key] = {
                            "entity_type": "RELATION",
                            "entity_id": relation_id,
                            "unit_ids": [row["unit_id"] for row in relation_units],
                            "origin": "EXPANSION",
                            "rank": None,
                            "roles": role_by_entity.get(relation_id, []),
                            "seed_id": seed_key[1],
                        }
                        _register_candidate_roles(relation_key, candidates[relation_key])
                    support_refs.append({"entity_type": "RELATION", "entity_id": relation_id})
                if support_refs:
                    paths[-1]["support_entity_refs"] = support_refs
            if other[0] != "SOURCE_ARTIFACT":
                frontier.append(
                    (
                        other,
                        seed_key,
                        next_steps,
                        (*visited, other),
                        next_hops,
                        physical_steps + 1,
                        next_window,
                        next_discovery_only,
                    )
                )
        if budget_exhaustion_reason:
            break
    if budget_exhaustion_reason:
        decisions.append(
            {
                "stage": "TRAVERSAL",
                "reason_code": "LOOKUP_BUDGET_EXHAUSTED",
                "reason": budget_exhaustion_reason,
                "nodes_examined": work_budget.nodes_examined,
                "edges_examined": work_budget.edges_examined,
            }
        )
    for decision in decisions:
        decision.setdefault("policy_version", policy_version)
    return {
        "schema_version": SCHEMA_VERSION,
        "status": "OK",
        "traversal_seeds": copy.deepcopy(seeds),
        "graph_snapshot_id": graph.manifest["graph_snapshot_id"],
        "snapshot_cutoff": graph.manifest["snapshot_cutoff"],
        "graph_role": graph.manifest["graph_role"],
        "query_scope": query_scope,
        "role_assignments": copy.deepcopy(role_by_entity),
        "role_assignment_proofs": copy.deepcopy(validated_role_proofs),
        "candidates": list(candidates.values()),
        "paths": paths,
        "discovery_paths": discovery_paths,
        "decisions": decisions,
        "budget": {
            "policy_version": policy_version,
            "max_hops": max_hops,
            "max_nodes": expansion_node_budget,
            "candidate_budget": candidate_budget,
            "expansion_candidate_budget": expansion_candidate_budget,
            "expansion_node_budget": expansion_node_budget,
            "max_paths": max_paths,
            "max_physical_steps": max_steps,
            "candidate_count": len(candidates),
            "path_count": len(paths),
            "discovery_path_count": len(discovery_paths),
            "work_budget": work_budget_result(),
        },
    }
