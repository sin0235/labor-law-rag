"""Strict snapshot loading and bounded, typed graph expansion for fixture M1.

This module never infers legal applicability from graph proximity. Only supplied
roles and verified point-in-time metadata can make a candidate usable.
"""

from __future__ import annotations

import copy
import hashlib
import json
from collections import defaultdict, deque
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any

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
DIRECT_ROLES = frozenset({"DIRECT_RULE", "GUIDANCE", "DEFINITION"})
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
    """Shared LEGAL_STATE policy; provenance edges are terminal context only."""
    if query.get("intent") != "LEGAL_STATE":
        return "UNSUPPORTED_PROFILE"
    if direction not in {"INCOMING", "OUTGOING"}:
        return "DIRECTION_NOT_ALLOWED"
    if direction == "INCOMING" and edge["edge_type"] not in INCOMING_EDGES:
        return "DIRECTION_NOT_ALLOWED"
    roles = set(query.get("required_evidence_roles", []))
    roles.update(issue["evidence_role"] for issue in query.get("issues", []))
    chains = {kind for chain in query.get("required_edge_chains", []) for kind in chain}
    role = {"DETAILS_OR_GUIDES": "GUIDANCE", "DEFINES_OR_EXPLAINS": "DEFINITION"}.get(
        edge["edge_type"]
    )
    if role and role not in roles and edge["edge_type"] not in chains:
        return "EDGE_ROLE_NOT_REQUIRED"
    return None


class GraphInputError(ValueError):
    def __init__(self, reason_code: str, detail: str):
        super().__init__(f"{reason_code}: {detail}")
        self.reason_code = reason_code
        self.detail = detail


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


def validate_endpoint_links(nodes: list[dict], edges: list[dict]) -> None:
    """Add A.6 endpoint/link checks to materializer's public validator."""
    by_key = {(row["entity_type"], row["entity_id"]): row for row in nodes}
    for edge in edges:
        reason = _edge_link_error(edge, by_key)
        if reason:
            raise GraphInputError(reason, edge["edge_id"])
        if edge["edge_type"] in PROVENANCE_EDGES | {"ASSERTED_BY"} and not _provenance_ok(edge):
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
        if role not in {"NORMATIVE", "DEMO_ONLY", "AUDIT_ONLY", "FIXTURE"}:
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
        names = ("graph_nodes.jsonl", "graph_edges.jsonl")
        hashes = manifest.get("output_sha256")
        if not isinstance(hashes, dict):
            raise GraphInputError("MISSING_CHECKSUM", "output_sha256")
        for name in names:
            path = root / name
            if not path.is_file() or hashes.get(name) != _sha256(path):
                raise GraphInputError("CHECKSUM_MISMATCH", name)
        nodes, edges = (_read_jsonl(root / name) for name in names)
        try:
            validate_graph(nodes, edges, snapshot_id)
        except (SnapshotValidationError, TypeError, KeyError) as exc:
            raise GraphInputError("INVALID_GRAPH", str(exc)) from exc
        validate_endpoint_links(nodes, edges)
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
    edge: dict, graph: GraphStore, query: dict, *, role: str | None = None
) -> str | None:
    """Return a rejection reason; also usable with an injected edge in unit tests."""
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
    graph: GraphStore, units: dict[str, dict], query: dict, seeds: list[dict], config: dict
) -> dict:
    """Expand verified LEGAL_STATE seeds; all candidate/path ordering is deterministic."""
    if query.get("intent") != "LEGAL_STATE" or any(
        issue.get("time_basis") not in (None, "LEGAL_STATE") for issue in query.get("issues", [])
    ):
        return {
            "status": "UNSUPPORTED",
            "reason_code": "UNSUPPORTED_PROFILE",
            "candidates": [],
            "paths": [],
            "decisions": [],
            "budget": {"policy_version": config.get("policy_version", "m1")},
        }
    legal_as_of = _date(query.get("legal_as_of"), "legal_as_of")
    cutoff = _date(query.get("snapshot_cutoff"), "snapshot_cutoff")
    if (
        cutoff != _date(graph.manifest["snapshot_cutoff"], "snapshot_cutoff")
        or query.get("graph_snapshot_id") != graph.manifest["graph_snapshot_id"]
    ):
        raise GraphInputError("SNAPSHOT_MISMATCH", query.get("query_id", "query"))
    if legal_as_of > cutoff:
        raise GraphInputError("AFTER_SNAPSHOT", query.get("query_id", "query"))
    max_hops = config.get("max_hops", 1)
    max_nodes = config.get("max_nodes", 100)
    candidate_budget = config.get("candidate_budget", 100)
    max_paths = config.get("max_paths", 200)
    max_steps = config.get("max_physical_steps", 4)
    if (
        any(
            type(value) is not int or value < 1
            for value in (max_hops, max_nodes, candidate_budget, max_paths, max_steps)
        )
        or candidate_budget > 100
        or max_hops > 2
    ):
        raise GraphInputError("INVALID_CONFIG", "budgets")
    by_entity: dict[tuple[str, str], list[dict]] = defaultdict(list)
    for unit in units.values():
        by_entity[(unit["source_entity_type"], unit["source_entity_id"])].append(unit)
    for values in by_entity.values():
        values.sort(key=lambda row: row["unit_id"])
    unit_reasons = {
        uid: _unit_interval_reason(unit, legal_as_of, cutoff, graph)
        for uid, unit in units.items()
        if unit.get("source_entity_type") == "PROVISION_VERSION"
    }
    roles = tuple(
        dict.fromkeys(
            [
                *query.get("required_evidence_roles", []),
                *(issue["evidence_role"] for issue in query.get("issues", [])),
            ]
        )
    )
    role_by_entity = query.get("role_assignments", {})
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
            gate_reason = runtime_gate(edge, graph, query)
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
            if len(candidates) >= candidate_budget or len(candidates) >= max_nodes:
                decisions.append(
                    {
                        "stage": "TRAVERSAL",
                        "reason_code": "BUDGET_EXCEEDED"
                        if len(candidates) >= candidate_budget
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
        frontier.append((key, key, (), (key,), 0, 0))
    while frontier:
        current, seed_key, steps, visited, semantic_hops, physical_steps = frontier.popleft()
        if current not in candidates:
            continue
        # An artifact is a terminal trace node, never a bridge to other provisions.
        if current[0] == "SOURCE_ARTIFACT" or (steps and steps[-1]["edge_type"] in CONTEXT_EDGES):
            continue
        state = (current, seed_key, tuple(s["edge_id"] for s in steps))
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
            reason = runtime_gate(edge, graph, query)
            if reason:
                decisions.append({**decision, "stage": "RUNTIME_GATE", "reason_code": reason})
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
                len(candidates) >= candidate_budget or len(candidates) >= max_nodes
            ):
                # A graph result covering a missing role may replace the lowest ranked
                # seed only while that seed has no path or evidence dependency.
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
                        "BUDGET_EXCEEDED" if len(candidates) >= candidate_budget else "NODE_BUDGET"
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
                    (other, seed_key, next_steps, (*visited, other), next_hops, physical_steps + 1)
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
        "candidates": list(candidates.values()),
        "paths": paths,
        "decisions": decisions,
        "budget": {
            "policy_version": policy_version,
            "max_hops": max_hops,
            "max_nodes": max_nodes,
            "candidate_budget": candidate_budget,
            "max_paths": max_paths,
            "max_physical_steps": max_steps,
            "candidate_count": len(candidates),
            "path_count": len(paths),
        },
    }
