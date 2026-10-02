"""Nạp graph theo snapshot và mở rộng có giới hạn bằng edge đã xác minh.

Module không suy ra hiệu lực pháp luật từ độ gần trong graph. Role định tuyến
chỉ dùng bằng chứng đã bind với nguồn hoặc seed retrieval.
"""

from __future__ import annotations

import copy
import hashlib
import json
from collections import defaultdict, deque
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path
from types import MappingProxyType
from typing import Any

from labor_law_rag.temporal.eligibility import (
    QueryEligibilityError,
    _verified_provenance,
    _verified_version_content,
    materialize_eligibility,
    query_applicable_segments,
    query_plan_sha256,
)

from .snapshot_validation import SnapshotValidationError, validate_graph

SCHEMA_VERSION = "graph-evidence.m1"
NODE_TYPES = frozenset(
    {"SOURCE_ARTIFACT", "DOCUMENT", "PROVISION_IDENTITY", "PROVISION_VERSION", "LEGISLATIVE_ACTION"}
)
EDGE_ENDPOINTS = {
    "CONTAINS": ({"DOCUMENT"}, {"PROVISION_IDENTITY"}),
    "STRUCTURAL_PARENT": ({"PROVISION_IDENTITY"}, {"PROVISION_IDENTITY"}),
    "HAS_VERSION": ({"PROVISION_IDENTITY"}, {"PROVISION_VERSION"}),
    "ASSERTED_BY": ({"PROVISION_VERSION", "LEGISLATIVE_ACTION"}, {"SOURCE_ARTIFACT"}),
    "AFFECTS": ({"LEGISLATIVE_ACTION"}, {"DOCUMENT", "PROVISION_IDENTITY"}),
    "CREATES_VERSION": ({"LEGISLATIVE_ACTION"}, {"PROVISION_VERSION"}),
    "ENDS_VERSION": ({"LEGISLATIVE_ACTION"}, {"PROVISION_VERSION"}),
    "VERSION_SUCCESSION": ({"PROVISION_VERSION"}, {"PROVISION_VERSION"}),
    "REFERENCES": ({"PROVISION_VERSION"}, {"DOCUMENT", "PROVISION_IDENTITY", "PROVISION_VERSION"}),
    "DETAILS_OR_GUIDES": ({"PROVISION_VERSION"}, {"PROVISION_IDENTITY", "PROVISION_VERSION"}),
    "DEFINES_OR_EXPLAINS": ({"PROVISION_VERSION"}, {"PROVISION_IDENTITY", "PROVISION_VERSION"}),
    "LEGAL_BASIS": ({"DOCUMENT", "PROVISION_VERSION"}, {"DOCUMENT"}),
    "CONSOLIDATES": ({"DOCUMENT"}, {"DOCUMENT"}),
}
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


def traversal_policy(edge: dict, query: dict, direction: str) -> str | None:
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
    if direction == "INCOMING" and edge["edge_type"] not in INCOMING_EDGES:
        return "DIRECTION_NOT_ALLOWED"
    roles = set(query.get("required_evidence_roles", []))
    roles.update(issue["evidence_role"] for issue in query.get("issues", []))
    chains = {kind for chain in query.get("required_edge_chains", []) for kind in chain}
    role_map = (
        {"DETAILS_OR_GUIDES": "DETAIL_GUIDANCE", "DEFINES_OR_EXPLAINS": "DEFINITION_SCOPE"}
        if query.get("_content_query_scoped") is True
        else {"DETAILS_OR_GUIDES": "GUIDANCE", "DEFINES_OR_EXPLAINS": "DEFINITION"}
    )
    role = role_map.get(edge["edge_type"])
    if role and role not in roles and edge["edge_type"] not in chains:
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
        if unit.get("source_entity_type") == "PROVISION_VERSION"
    }
    raw_rows = (applicability_decisions or {}).get("decisions", [])
    raw_by_key: dict[tuple[str, str], dict] = {}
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
            if isinstance(source_row, dict) and entity_id in unit_by_entity:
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
        if source.get(field) != tid:
            return "ENDPOINT_LINK_MISMATCH"
    if kind == "VERSION_SUCCESSION":
        action_id = edge.get("derived_from_action_id")
        action = (
            nodes.get(("LEGISLATIVE_ACTION", action_id)) if isinstance(action_id, str) else None
        )
        if (
            not action
            or action.get("verification_status") != "VERIFIED"
            or action.get("ends_version_id") != sid
            or action.get("creates_version_id") != tid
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


def _content_assertion_proof_ok(edge: dict, nodes: dict[tuple[str, str], dict]) -> bool:
    source = nodes.get((edge.get("source_entity_type"), edge.get("source_entity_id")), {})
    artifact_id = edge.get("target_entity_id")
    artifact = nodes.get(("SOURCE_ARTIFACT", artifact_id), {})
    proof = source.get("source_content_verification")
    return bool(
        edge.get("edge_type") == "ASSERTED_BY"
        and source.get("entity_type") == "PROVISION_VERSION"
        and isinstance(proof, dict)
        and proof.get("status") == "SOURCE_CONTENT_VERIFIED"
        and proof.get("verification_basis") == "VALIDATED_STRUCTURE_STAGE_BINDING"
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
    artifact = nodes.get(("SOURCE_ARTIFACT", artifact_id))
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


def _content_structural_proof_ok(edge: dict, graph: GraphStore) -> bool:
    if (
        edge.get("verification_status") != "SOURCE_BOUND_STRUCTURAL"
        or edge.get("verification_basis") != "SOURCE_BOUND_STRUCTURE"
    ):
        return False
    source_key = (edge.get("source_entity_type"), edge.get("source_entity_id"))
    target_key = (edge.get("target_entity_type"), edge.get("target_entity_id"))
    source, target = graph.nodes.get(source_key), graph.nodes.get(target_key)
    if source is None or target is None:
        return False
    binding = edge.get("source_structure_binding")
    if edge.get("edge_type") == "CONTAINS":
        return bool(
            source_key[0] == "DOCUMENT"
            and target_key[0] == "PROVISION_IDENTITY"
            and _structure_binding_ok(binding, target, graph.nodes)
            and binding.get("document_id") == source_key[1] == target.get("document_id")
        )
    if edge.get("edge_type") == "STRUCTURAL_PARENT":
        child_binding = binding.get("child") if isinstance(binding, dict) else None
        parent_binding = binding.get("parent") if isinstance(binding, dict) else None
        return bool(
            source_key[0] == target_key[0] == "PROVISION_IDENTITY"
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
        reconstruction = (
            stage_paths.get("reconstruction") if isinstance(stage_paths, dict) else None
        )
        versions_path = (
            str((Path(reconstruction) / "provision_versions.jsonl").resolve())
            if isinstance(reconstruction, str)
            else None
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
        )
    return False


def _content_semantic_source_proof_ok(edge: dict, nodes: dict[tuple[str, str], dict]) -> bool:
    source = nodes.get((edge.get("source_entity_type"), edge.get("source_entity_id")))
    if source is None or source.get("entity_type") != "PROVISION_VERSION":
        return isinstance(edge.get("source_content_verification"), dict)
    proof = source.get("source_content_verification")
    text = source.get("text_raw")
    start, end = edge.get("source_span_start"), edge.get("source_span_end")
    return bool(
        isinstance(proof, dict)
        and proof.get("status") == "SOURCE_CONTENT_VERIFIED"
        and edge.get("source_content_verification") == proof
        and isinstance(text, str)
        and type(start) is int
        and type(end) is int
        and 0 <= start < end <= len(text)
        and text[start:end] == edge.get("source_span_text")
        and edge.get("source_version_binding_status") == "BOUND"
        and edge.get("source_version_id") == source.get("entity_id")
        and edge.get("artifact_id") == source.get("artifact_id") == proof.get("artifact_id")
        and edge.get("artifact_locator")
        == source.get("artifact_locator")
        == proof.get("source_locator")
        and edge.get("source_content_hash")
        == source.get("source_content_hash")
        == proof.get("source_content_sha256")
    )


def validate_endpoint_links(
    nodes: list[dict], edges: list[dict], *, graph_role: str | None = None
) -> None:
    """Kiểm tra endpoint, binding và provenance trước khi graph được sử dụng."""
    by_key = {(row["entity_type"], row["entity_id"]): row for row in nodes}
    for edge in edges:
        reason = _edge_link_error(edge, by_key)
        if reason:
            raise GraphInputError(reason, edge["edge_id"])
        if graph_role == "CONTENT_QUERY_SCOPED" and edge.get("edge_type") in {
            "CONTAINS",
            "STRUCTURAL_PARENT",
        }:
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
                    _structure_binding_ok(binding, target, by_key)
                    and binding.get("document_id") == edge["source_entity_id"]
                )
            else:
                binding = edge.get("source_structure_binding")
                child = binding.get("child") if isinstance(binding, dict) else None
                parent = binding.get("parent") if isinstance(binding, dict) else None
                ok = (
                    _structure_binding_ok(child, source, by_key)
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
                graph_role == "CONTENT_QUERY_SCOPED" and _content_assertion_proof_ok(edge, by_key)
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
        if role == "NORMATIVE" and (
            manifest.get("status") != "SUCCEEDED"
            or manifest.get("normative_graph_status") != "READY"
        ):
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
                or manifest.get("normative_graph_status") != "NOT_CERTIFIED"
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
        if not _content_assertion_proof_ok(edge, graph.nodes):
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
        if edge.get("edge_type") in {"AFFECTS", "CREATES_VERSION", "ENDS_VERSION"}:
            action = graph.nodes[(edge["source_entity_type"], edge["source_entity_id"])]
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
    if isinstance(edge, dict):
        endpoints.extend(
            [
                (edge.get("source_entity_type"), edge.get("source_entity_id")),
                (edge.get("target_entity_type"), edge.get("target_entity_id")),
            ]
        )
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
        if edge.get("edge_type") in {"AFFECTS", "CREATES_VERSION", "ENDS_VERSION"}:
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
    source_key = (unit.get("source_entity_type"), unit.get("source_entity_id"))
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
    if entity_type != "PROVISION_VERSION":
        return "DIAGNOSTIC_ONLY_ENTITY"
    if entity_id not in context.eligible_entity_ids_by_issue.get(issue_id, frozenset()):
        status = context.decision_status_by_issue_entity.get((issue_id, entity_id))
        return "UNKNOWN_APPLICABILITY" if status == "UNKNOWN" else "INELIGIBLE_ENDPOINT"
    if not _verified_version_content(unit) or not _verified_provenance(unit):
        return "SOURCE_CONTENT_PROOF_MISSING"
    proof = context.source_proof_by_entity.get(entity_id)
    if not isinstance(proof, dict):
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
        unit["source_content_verification"].get("version_content_sha256") != raw_hash
        or node.get("content_hash") != raw_hash
        or unit.get("content_hash") != retrieval_hash
        or node.get("retrieval_content_hash") != retrieval_hash
    ):
        return "UNIT_CONTENT_HASH_MISMATCH"
    return None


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

    seed_entity_ids = {
        row.get("source_entity_id")
        for row in seeds
        if isinstance(row, dict)
        and row.get("source_entity_type") == "PROVISION_VERSION"
        and isinstance(row.get("source_entity_id"), str)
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
) -> dict:
    """Mở rộng seed có edge đã xác minh với thứ tự candidate/path ổn định."""
    content_mode = graph.manifest.get("graph_role") == "CONTENT_QUERY_SCOPED"
    query_scope = None
    original_query = query
    if content_mode:
        scoped = _content_query_scope(query, graph, eligibility_context, issue_id)
        if scoped is None:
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
            "budget": {"policy_version": config.get("policy_version", "m1")},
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
    elif legal_as_of > cutoff:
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
        if unit.get("source_entity_type") != "PROVISION_VERSION":
            continue
        reason = (
            _content_unit_reason(unit, graph, eligibility_context, issue_id)
            if content_mode and eligibility_context is not None and issue_id is not None
            else _unit_interval_reason(unit, legal_as_of, cutoff, graph)
        )
        if (
            reason is None
            and is_interval_query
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
    if content_mode:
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
    paths: list[dict] = []
    decisions: list[dict] = []
    frontier = deque()
    seen_states: set[tuple] = set()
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
        if key[0] == "PROVISION_VERSION":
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
        initial_window = None
        if is_interval_query:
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
        frontier.append((key, key, (), (key,), 0, 0, initial_window))
    while frontier:
        current, seed_key, steps, visited, semantic_hops, physical_steps, active_window = (
            frontier.popleft()
        )
        if current not in candidates:
            continue
        # Artifact chỉ là nút truy vết cuối, không làm cầu nối sang quy định khác.
        if current[0] == "SOURCE_ARTIFACT" or (steps and steps[-1]["edge_type"] in CONTEXT_EDGES):
            continue
        state = (current, seed_key, tuple(s["edge_id"] for s in steps), active_window)
        if state in seen_states:
            continue
        seen_states.add(state)
        if physical_steps >= max_steps:
            decisions.append(
                {
                    "stage": "TRAVERSAL",
                    "reason_code": "PHYSICAL_STEP_BUDGET",
                    "entity_id": current[1],
                }
            )
            continue
        adjacency = [(eid, "OUTGOING") for eid in graph.outgoing.get(current, ())]
        adjacency += [(eid, "INCOMING") for eid in graph.incoming.get(current, ())]
        for edge_id, direction in sorted(adjacency):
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
            policy_reason = traversal_policy(edge, query, direction)
            if policy_reason:
                decisions.append({**decision, "reason_code": policy_reason})
                continue
            next_hops = semantic_hops + (edge["edge_type"] in SEMANTIC_EDGES)
            if next_hops > max_hops:
                decisions.append({**decision, "reason_code": "HOP_BUDGET"})
                continue
            covered_roles = {
                role
                for candidate in candidates.values()
                if candidate["entity_type"] == "PROVISION_VERSION"
                for role in candidate["roles"]
                if role in roles
                if any(unit_reasons[uid] is None for uid in candidate["unit_ids"])
            }
            missing_roles = [role for role in roles if role not in covered_roles]
            semantic_chain = (
                *(step["edge_type"] for step in steps if step["edge_type"] in SEMANTIC_EDGES),
                *([edge["edge_type"]] if edge["edge_type"] in SEMANTIC_EDGES else []),
            )
            chain_required = next_hops == 2 and semantic_chain in required_chains
            if next_hops == 2 and not missing_roles and not chain_required:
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
                if is_interval_query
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
            if len(paths) >= max_paths:
                decisions.append({**decision, "reason_code": "PATH_BUDGET"})
                continue
            target_units = by_entity.get(other, [])
            if other[0] == "PROVISION_VERSION":
                if not target_units:
                    decisions.append({**decision, "reason_code": "MISSING_UNIT"})
                    continue
                reasons = [unit_reasons[unit["unit_id"]] for unit in target_units]
                if all(reasons):
                    decisions.append({**decision, "reason_code": reasons[0]})
                    continue
            if other not in candidates and (
                len(candidates) >= expansion_candidate_budget
                or len(candidates) >= expansion_node_budget
            ):
                # Candidate graph bù role còn thiếu có thể thay seed thấp nhất nếu seed
                # đó chưa được dùng làm đầu mút của path hoặc evidence.
                evictable = [
                    key
                    for key, candidate in candidates.items()
                    if candidate["origin"] == "SEED"
                    and key != seed_key
                    and all(
                        role not in roles
                        or any(
                            other_key != key
                            and other_candidate["entity_type"] == "PROVISION_VERSION"
                            and role in other_candidate["roles"]
                            and any(
                                unit_reasons[uid] is None for uid in other_candidate["unit_ids"]
                            )
                            for other_key, other_candidate in candidates.items()
                        )
                        for role in candidate["roles"]
                    )
                    and all(
                        key
                        not in {(ref["entity_type"], ref["entity_id"]) for ref in path["node_refs"]}
                        for path in paths
                    )
                ]
                new_roles = set(role_by_entity.get(other[1], [])) & set(missing_roles)
                if other[0] == "PROVISION_VERSION" and new_roles and evictable:
                    evicted = max(evictable, key=lambda key: (candidates[key]["rank"], key))
                    decisions.append(
                        {
                            **decision,
                            "reason_code": "LOW_PRIORITY_SEED_REPLACED",
                            "seed_id": evicted[1],
                        }
                    )
                    del candidates[evicted]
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
                if next_hops == 2
                else "EXPLICIT_ROLE_POLICY"
            )
            next_steps = (*steps, _step(edge, direction, expansion_reason, policy_version))
            path_id = (
                "path:"
                + hashlib.sha256(
                    json.dumps(
                        [seed_key, [(s["edge_id"], s["traversal_direction"]) for s in next_steps]],
                        sort_keys=True,
                    ).encode()
                ).hexdigest()[:20]
            )
            paths.append(
                {
                    "path_id": path_id,
                    "seed": {"entity_type": seed_key[0], "entity_id": seed_key[1]},
                    "node_refs": [{"entity_type": t, "entity_id": i} for t, i in (*visited, other)],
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
            decisions.append(
                {
                    **decision,
                    "reason_code": "ACCEPTED",
                    "path_id": path_id,
                    "expansion_reason": expansion_reason,
                    "missing_roles": missing_roles if next_hops == 2 else [],
                    "required_edge_chain": list(semantic_chain) if chain_required else None,
                }
            )
            if other not in candidates:
                candidates[other] = {
                    "entity_type": other[0],
                    "entity_id": other[1],
                    "unit_ids": [row["unit_id"] for row in target_units],
                    "origin": "EXPANSION",
                    "rank": None,
                    "roles": role_by_entity.get(other[1], []),
                    "seed_id": seed_key[1],
                }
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
                    )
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
        "normative_graph_status": graph.manifest.get("normative_graph_status"),
        "role_assignments": copy.deepcopy(role_by_entity),
        "role_assignment_proofs": copy.deepcopy(validated_role_proofs),
        "candidates": list(candidates.values()),
        "paths": paths,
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
        },
    }
