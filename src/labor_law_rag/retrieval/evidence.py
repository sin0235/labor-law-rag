"""Gói bằng chứng nội bộ; module này không tự tổng hợp claim hoặc citation."""

from __future__ import annotations

import copy
import hashlib
import json
from typing import Any

from labor_law_rag.temporal.support_evidence import SUPPORT_TYPES

from .graph import (
    CONTEXT_EDGES,
    SCHEMA_VERSION,
    SEMANTIC_EDGES,
    GraphInputError,
    GraphStore,
    GraphTraversalBudget,
    QueryEligibilityContext,
    _content_history_window,
    _content_query_scope,
    _content_unit_reason,
    _date,
    _support_edges,
    _unit_interval_reason,
    _validated_content_role_bindings,
    expand_from_seeds,
    runtime_gate,
    traversal_policy,
)


def _id(prefix: str, *parts: Any) -> str:
    raw = json.dumps(parts, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return prefix + ":" + hashlib.sha256(raw.encode("utf-8")).hexdigest()[:24]


def _unit_node(
    unit: dict,
    candidate: dict,
    query: dict,
    snapshot_id: str,
    applicable_segments: list[dict] | None = None,
) -> dict:
    node = {
        "evidence_id": _id("evidence", SCHEMA_VERSION, snapshot_id, unit["unit_id"]),
        "unit_id": unit["unit_id"],
        "unit_type": unit["unit_type"],
        "source_entity_type": unit["source_entity_type"],
        "source_entity_id": unit["source_entity_id"],
        "version_id": unit["source_entity_id"]
        if unit["source_entity_type"] == "PROVISION_VERSION"
        else None,
        "snapshot_cutoff": unit["snapshot_cutoff"],
        "text_raw": unit["text_raw"],
        "excerpt": unit["text_raw"],
        "content_hash": unit.get("content_hash"),
        "provenance": copy.deepcopy(unit.get("provenance")),
        "temporal": copy.deepcopy(unit.get("temporal")),
        "content_origin": unit.get("content_origin", "SOURCE_UNIT"),
        "roles": list(candidate.get("roles", [])),
        "issue_ids": [
            row["issue_id"]
            for row in query.get("issues", [])
            if query.get("_content_query_scoped") is True
            or any(role == row.get("evidence_role") for role in candidate.get("roles", []))
        ],
        "origin": candidate["origin"],
        "seed_id": candidate["seed_id"],
        "eligibility_decision": "ACCEPTED",
    }
    if candidate.get("discovery_only"):
        node["discovery_only"] = True
    if applicable_segments is not None:
        node["applicable_segments"] = copy.deepcopy(applicable_segments)
    return node


def build_packet(
    graph: GraphStore,
    units: dict[str, dict],
    query: dict,
    expansion: dict,
    *,
    eligibility_context: QueryEligibilityContext | None = None,
    issue_id: str | None = None,
    role_assignments: dict[str, list[str]] | None = None,
    role_assignment_proofs: list[dict] | None = None,
    validate: bool = True,
) -> dict:
    snapshot_id = graph.manifest["graph_snapshot_id"]
    content_mode = graph.manifest.get("graph_role") == "CONTENT_QUERY_SCOPED"
    if content_mode:
        scoped = _content_query_scope(query, graph, eligibility_context, issue_id)
        if scoped is None or eligibility_context is None or issue_id is None:
            raise GraphInputError("QUERY_ELIGIBILITY_CONTEXT_REQUIRED", "content packet")
        scoped_query, issue = scoped
    else:
        scoped_query, issue = query, None
    base = {
        "schema_version": SCHEMA_VERSION,
        "query_context": copy.deepcopy(query),
        "graph_snapshot_id": snapshot_id,
        "snapshot_cutoff": graph.manifest["snapshot_cutoff"],
        "graph_role": graph.manifest["graph_role"],
        "evaluation_mode": graph.manifest.get("evaluation_mode"),
        "evidence_nodes": [],
        "candidate_refs": copy.deepcopy(expansion.get("candidates", [])),
        "paths": copy.deepcopy(expansion.get("paths", [])),
        "discovery_paths": copy.deepcopy(expansion.get("discovery_paths", [])),
        "traversal_seeds": copy.deepcopy(expansion.get("traversal_seeds", [])),
        "diagnostics": copy.deepcopy(expansion.get("decisions", [])),
        "budget": copy.deepcopy(expansion.get("budget", {})),
        "covered_roles": [],
        "missing_roles": [],
        "warnings": [],
    }
    if (
        content_mode
        and eligibility_context is not None
        and issue is not None
        and issue_id is not None
    ):
        expected_scope = {
            "issue_id": issue_id,
            "query_plan_sha256": eligibility_context.query_plan_sha256,
            "logical_units_sha256": eligibility_context.logical_units_sha256,
            "receipt_sha256": eligibility_context.receipt_sha256,
            "legal_as_of": issue.get("legal_as_of"),
            "legal_interval": (
                {"start": issue["legal_interval"]["start"], "end": issue["legal_interval"]["end"]}
                if isinstance(issue.get("legal_interval"), dict)
                else None
            ),
            "time_basis": issue.get("time_basis"),
        }
        if expansion.get("query_scope") != expected_scope:
            raise GraphInputError("QUERY_SCOPE_MISMATCH", str(issue_id))
        base["query_scope"] = expected_scope
        base["role_assignments"] = copy.deepcopy(
            expansion.get("role_assignments", {}) if role_assignments is None else role_assignments
        )
        base["role_assignment_proofs"] = copy.deepcopy(
            expansion.get("role_assignment_proofs", [])
            if role_assignment_proofs is None
            else role_assignment_proofs
        )
    if expansion["status"] == "UNSUPPORTED":
        return {**base, "status": "UNSUPPORTED", "reason_code": expansion["reason_code"]}
    interval_issue = scoped_query.get("issues", [{}])[0] if scoped_query.get("issues") else {}
    is_interval_query = isinstance(interval_issue.get("legal_interval"), dict)
    legal_as_of = None if is_interval_query else _date(scoped_query["legal_as_of"], "legal_as_of")
    cutoff = _date(scoped_query["snapshot_cutoff"], "snapshot_cutoff")
    evidence = []
    for candidate in expansion["candidates"]:
        for unit_id in candidate["unit_ids"]:
            unit = units.get(unit_id)
            if unit is None:
                base["diagnostics"].append(
                    {"stage": "PACKET", "reason_code": "MISSING_UNIT", "unit_id": unit_id}
                )
                continue
            if (unit.get("source_entity_type"), unit.get("source_entity_id")) != (
                candidate["entity_type"],
                candidate["entity_id"],
            ):
                raise GraphInputError("UNIT_ENTITY_MISMATCH", unit_id)
            if unit.get("snapshot_cutoff") != graph.manifest["snapshot_cutoff"]:
                raise GraphInputError("SNAPSHOT_MISMATCH", unit_id)
            if not isinstance(unit.get("text_raw"), str) or not unit["text_raw"]:
                base["diagnostics"].append(
                    {"stage": "PACKET", "reason_code": "MISSING_TEXT", "unit_id": unit_id}
                )
                continue
            if content_mode and eligibility_context is not None and issue_id is not None:
                reason = _content_unit_reason(unit, graph, eligibility_context, issue_id)
            else:
                if legal_as_of is None:
                    raise GraphInputError("MISSING_LEGAL_AS_OF", unit_id)
                reason = _unit_interval_reason(unit, legal_as_of, cutoff, graph)
            if reason:
                base["diagnostics"].append(
                    {"stage": "PACKET", "reason_code": reason, "unit_id": unit_id}
                )
                continue
            applicable_segments = None
            if (
                content_mode
                and is_interval_query
                and eligibility_context is not None
                and issue_id is not None
            ):
                raw_segments = eligibility_context.applicable_segments_by_issue_entity.get(
                    (issue_id, candidate["entity_id"]), ()
                )
                if not raw_segments:
                    base["diagnostics"].append(
                        {
                            "stage": "PACKET",
                            "reason_code": "NO_VERIFIED_APPLICABLE_SEGMENT",
                            "unit_id": unit_id,
                        }
                    )
                    continue
                applicable_segments = [
                    {"issue_id": issue_id, **segment} for segment in raw_segments
                ]
            if (
                unit["source_entity_type"] != "PROVISION_VERSION"
                and unit.get("unit_type") not in SUPPORT_TYPES
            ):
                base["diagnostics"].append(
                    {"stage": "PACKET", "reason_code": "DIAGNOSTIC_ONLY_ENTITY", "unit_id": unit_id}
                )
                continue
            evidence.append(
                _unit_node(
                    unit,
                    candidate,
                    scoped_query,
                    snapshot_id,
                    applicable_segments,
                )
            )
    unique = {row["evidence_id"]: row for row in evidence}
    base["evidence_nodes"] = list(unique.values())
    required = list(
        dict.fromkeys(
            [
                *scoped_query.get("required_evidence_roles", []),
                *(issue["evidence_role"] for issue in scoped_query.get("issues", [])),
            ]
        )
    )
    covered = {role for row in base["evidence_nodes"] for role in row["roles"]}
    base["covered_roles"] = [role for role in required if role in covered]
    base["missing_roles"] = [role for role in required if role not in covered]
    base["status"] = "READY" if required and not base["missing_roles"] else "INCOMPLETE"
    if graph.manifest["graph_role"] in {"DEMO_ONLY", "AUDIT_ONLY"}:
        base["status"] = "INCOMPLETE"
        base["warnings"].append("GRAPH_NOT_NORMATIVE")
    if validate:
        validate_packet(
            base,
            graph,
            units,
            eligibility_context=eligibility_context,
            role_assignments=role_assignments,
            role_assignment_proofs=role_assignment_proofs,
        )
    return base


def validate_packet(
    packet: dict,
    graph: GraphStore,
    units: dict[str, dict],
    *,
    eligibility_context: QueryEligibilityContext | None = None,
    role_assignments: dict[str, list[str]] | None = None,
    role_assignment_proofs: list[dict] | None = None,
    replay_expansion: dict | None = None,
) -> None:
    if not isinstance(packet, dict) or packet.get("schema_version") != SCHEMA_VERSION:
        raise GraphInputError("INVALID_PACKET_SCHEMA", "schema_version")
    for field in ("evidence_nodes", "candidate_refs", "paths", "diagnostics"):
        if not isinstance(packet.get(field), list) or any(
            not isinstance(row, dict) for row in packet[field]
        ):
            raise GraphInputError("INVALID_PACKET_SCHEMA", field)
    if packet.get("evaluation_mode") != graph.manifest.get("evaluation_mode"):
        raise GraphInputError("PACKET_GRAPH_ROLE_MISMATCH", "evaluation_mode")
    if (
        packet.get("graph_snapshot_id") != graph.manifest["graph_snapshot_id"]
        or packet.get("snapshot_cutoff") != graph.manifest["snapshot_cutoff"]
    ):
        raise GraphInputError("PACKET_SNAPSHOT_MISMATCH", "packet")
    if packet.get("graph_role") != graph.manifest["graph_role"]:
        raise GraphInputError("PACKET_GRAPH_ROLE_MISMATCH", "packet")
    query = packet.get("query_context")
    if not isinstance(query, dict):
        raise GraphInputError("INVALID_PACKET_QUERY", "query_context")
    content_mode = graph.manifest.get("graph_role") == "CONTENT_QUERY_SCOPED"
    issue_id = None
    if content_mode:
        scope_data = packet.get("query_scope")
        if not isinstance(scope_data, dict):
            raise GraphInputError("QUERY_SCOPE_MISMATCH", "missing query_scope")
        issue_id = scope_data.get("issue_id")
        scoped = _content_query_scope(query, graph, eligibility_context, issue_id)
        if scoped is None or eligibility_context is None or not isinstance(issue_id, str):
            raise GraphInputError("QUERY_ELIGIBILITY_CONTEXT_REQUIRED", "packet replay")
        scoped_query, issue = scoped
        expected_scope = {
            "issue_id": issue_id,
            "query_plan_sha256": eligibility_context.query_plan_sha256,
            "logical_units_sha256": eligibility_context.logical_units_sha256,
            "receipt_sha256": eligibility_context.receipt_sha256,
            "legal_as_of": issue.get("legal_as_of"),
            "legal_interval": (
                {"start": issue["legal_interval"]["start"], "end": issue["legal_interval"]["end"]}
                if isinstance(issue.get("legal_interval"), dict)
                else None
            ),
            "time_basis": issue.get("time_basis"),
        }
        if scope_data != expected_scope:
            raise GraphInputError("QUERY_SCOPE_MISMATCH", str(issue_id))
        assignments, proofs = _validated_content_role_bindings(
            query,
            units,
            eligibility_context,
            issue_id,
            packet.get("traversal_seeds", []),
            packet.get("role_assignments"),
            packet.get("role_assignment_proofs"),
        )
        if role_assignments is not None and assignments != role_assignments:
            raise GraphInputError("ROLE_ASSIGNMENT_MISMATCH", str(issue_id))
        if role_assignment_proofs is not None and proofs != role_assignment_proofs:
            raise GraphInputError("ROLE_ASSIGNMENT_PROOF_MISMATCH", str(issue_id))
    else:
        scoped_query = query
        assignments = None
        proofs = None
    unsupported = (scoped_query.get("intent") != "LEGAL_STATE" and not content_mode) or (
        any(
            issue.get("time_basis") not in (None, "LEGAL_STATE")
            for issue in query.get("issues", [])
        )
        and not content_mode
    )
    if unsupported:
        if (
            packet.get("status") != "UNSUPPORTED"
            or packet.get("reason_code") != "UNSUPPORTED_PROFILE"
            or any(
                packet[field]
                for field in (
                    "evidence_nodes",
                    "candidate_refs",
                    "paths",
                    "covered_roles",
                    "missing_roles",
                )
            )
            or query.get("graph_snapshot_id") != packet["graph_snapshot_id"]
            or query.get("snapshot_cutoff") != packet["snapshot_cutoff"]
        ):
            raise GraphInputError("PACKET_STATUS_MISMATCH", "unsupported profile")
        return
    interval_issue = scoped_query.get("issues", [{}])[0] if scoped_query.get("issues") else {}
    is_interval_query = content_mode and isinstance(interval_issue.get("legal_interval"), dict)
    legal_as_of = (
        None if is_interval_query else _date(scoped_query.get("legal_as_of"), "legal_as_of")
    )
    cutoff = _date(scoped_query.get("snapshot_cutoff"), "snapshot_cutoff")
    if legal_as_of is not None and legal_as_of > cutoff:
        raise GraphInputError("AFTER_SNAPSHOT", "packet")
    if (
        is_interval_query
        and _date(interval_issue["legal_interval"]["end"], "legal_interval.end") > cutoff
    ):
        raise GraphInputError("AFTER_SNAPSHOT", "packet")
    if scoped_query.get("graph_snapshot_id") != packet["graph_snapshot_id"] or cutoff != _date(
        packet["snapshot_cutoff"], "snapshot_cutoff"
    ):
        raise GraphInputError("PACKET_SNAPSHOT_MISMATCH", "query_context")
    required = list(
        dict.fromkeys(
            [
                *scoped_query.get("required_evidence_roles", []),
                *(issue["evidence_role"] for issue in scoped_query.get("issues", [])),
            ]
        )
    )
    if not content_mode:
        assignments = (
            role_assignments or packet.get("role_assignments") or query.get("role_assignments", {})
        )
    if not isinstance(assignments, dict):
        raise GraphInputError("INVALID_PACKET_QUERY", "role_assignments")
    candidates = packet.get("candidate_refs")
    if not isinstance(candidates, list):
        raise GraphInputError("INVALID_PACKET_CANDIDATES", "candidate_refs")
    by_candidate = {
        (row.get("entity_type"), row.get("entity_id")): row
        for row in candidates
        if isinstance(row, dict)
    }
    units_by_entity: dict[tuple[str, str], list[dict]] = {}
    for unit in units.values():
        entity_type = unit.get("source_entity_type")
        entity_id = unit.get("source_entity_id")
        if isinstance(entity_type, str) and isinstance(entity_id, str):
            units_by_entity.setdefault((entity_type, entity_id), []).append(unit)
    if len(by_candidate) != len(candidates):
        raise GraphInputError("INVALID_PACKET_CANDIDATES", "duplicate/entity")
    if any(
        (
            not isinstance(key[0], str)
            or not isinstance(key[1], str)
            or (key not in graph.nodes and key[0] != "RELATION")
            or not isinstance(row.get("unit_ids"), list)
            or row.get("origin") not in {"SEED", "EXPANSION"}
        )
        for key, row in by_candidate.items()
    ):
        raise GraphInputError("INVALID_PACKET_CANDIDATES", "metadata")
    evidence_ids: set[str] = set()
    for row in packet.get("evidence_nodes", []):
        if row.get("evidence_id") in evidence_ids:
            raise GraphInputError("DUPLICATE_EVIDENCE", row["evidence_id"])
        evidence_ids.add(row["evidence_id"])
        if row.get("evidence_id") != _id(
            "evidence", SCHEMA_VERSION, packet["graph_snapshot_id"], row.get("unit_id")
        ):
            raise GraphInputError("EVIDENCE_ID_MISMATCH", str(row.get("evidence_id")))
        unit = units.get(row.get("unit_id"))
        if unit is None:
            raise GraphInputError("MISSING_UNIT", str(row.get("unit_id")))
        if (
            row.get("source_entity_type"),
            row.get("source_entity_id"),
            row.get("snapshot_cutoff"),
        ) != (
            unit.get("source_entity_type"),
            unit.get("source_entity_id"),
            unit.get("snapshot_cutoff"),
        ):
            raise GraphInputError("EVIDENCE_METADATA_MISMATCH", row["evidence_id"])
        if (
            row.get("unit_type") != unit.get("unit_type")
            or row.get("unit_type") not in {"PROVISION_VERSION", *SUPPORT_TYPES}
            or row.get("version_id")
            != (
                row.get("source_entity_id") if row.get("unit_type") == "PROVISION_VERSION" else None
            )
            or row.get("eligibility_decision") != "ACCEPTED"
        ):
            raise GraphInputError("EVIDENCE_METADATA_MISMATCH", row["evidence_id"])
        if (
            row.get("text_raw") != unit.get("text_raw")
            or not isinstance(row.get("excerpt"), str)
            or not row["excerpt"]
            or row["excerpt"] not in unit["text_raw"]
        ):
            raise GraphInputError("EXCERPT_MISMATCH", row["evidence_id"])
        if (
            row.get("provenance") != unit.get("provenance")
            or row.get("temporal") != unit.get("temporal")
            or row.get("content_hash") != unit.get("content_hash")
        ):
            raise GraphInputError("EVIDENCE_METADATA_MISMATCH", row["evidence_id"])
        if content_mode and eligibility_context is not None and isinstance(issue_id, str):
            reason = _content_unit_reason(unit, graph, eligibility_context, issue_id)
        else:
            if legal_as_of is None:
                raise GraphInputError("MISSING_LEGAL_AS_OF", row["evidence_id"])
            reason = _unit_interval_reason(unit, legal_as_of, cutoff, graph)
        if reason:
            raise GraphInputError(reason, row["evidence_id"])
        if is_interval_query and eligibility_context is not None and isinstance(issue_id, str):
            expected_segments = [
                {"issue_id": issue_id, **segment}
                for segment in eligibility_context.applicable_segments_by_issue_entity.get(
                    (issue_id, row["source_entity_id"]), ()
                )
            ]
            if not expected_segments or row.get("applicable_segments") != expected_segments:
                raise GraphInputError("APPLICABLE_SEGMENT_MISMATCH", row["evidence_id"])
        elif content_mode and row.get("applicable_segments"):
            raise GraphInputError("APPLICABLE_SEGMENT_MISMATCH", row["evidence_id"])
        roles = row.get("roles")
        if not isinstance(roles, list) or any(
            role not in assignments.get(row["source_entity_id"], []) for role in roles
        ):
            raise GraphInputError("INVALID_EVIDENCE_ROLE", row["evidence_id"])
        expected_issues = [
            issue["issue_id"]
            for issue in scoped_query.get("issues", [])
            if content_mode or issue["evidence_role"] in roles
        ]
        if row.get("issue_ids") != expected_issues:
            raise GraphInputError("INVALID_EVIDENCE_ROLE", row["evidence_id"])
        if (
            row.get("origin") not in {"SEED", "EXPANSION"}
            or not isinstance(row.get("seed_id"), str)
            or not row["seed_id"]
            or not isinstance(row.get("discovery_only", False), bool)
            or (row.get("origin") == "SEED" and row.get("discovery_only"))
        ):
            raise GraphInputError("EVIDENCE_METADATA_MISMATCH", row["evidence_id"])
        candidate = by_candidate.get((row["source_entity_type"], row["source_entity_id"]))
        if (
            candidate is None
            or row["unit_id"] not in candidate.get("unit_ids", [])
            or row["origin"] != candidate.get("origin")
            or row["seed_id"] != candidate.get("seed_id")
            or bool(row.get("discovery_only")) != bool(candidate.get("discovery_only"))
            or roles != candidate.get("roles")
        ):
            raise GraphInputError("EVIDENCE_CANDIDATE_MISMATCH", row["evidence_id"])
    path_ids: set[str] = set()
    discovery_paths = packet.get("discovery_paths", [])
    if not isinstance(discovery_paths, list) or any(
        not isinstance(path, dict) for path in discovery_paths
    ):
        raise GraphInputError("INVALID_PACKET_SCHEMA", "discovery_paths")
    for path, discovery_only in [
        *((path, False) for path in packet.get("paths", [])),
        *((path, True) for path in discovery_paths),
    ]:
        if path.get("path_id") in path_ids:
            raise GraphInputError("DUPLICATE_PATH", str(path.get("path_id")))
        path_ids.add(path["path_id"])
        refs, steps = path.get("node_refs"), path.get("steps")
        support_refs = path.get("support_entity_refs", [])
        if not isinstance(support_refs, list) or any(
            not isinstance(ref, dict)
            or set(ref) != {"entity_type", "entity_id"}
            or ref.get("entity_type") != "RELATION"
            or ("RELATION", ref.get("entity_id")) not in by_candidate
            for ref in support_refs
        ):
            raise GraphInputError("BROKEN_SUPPORT_PATH", str(path.get("path_id")))
        for ref in support_refs:
            candidate = by_candidate[("RELATION", ref["entity_id"])]
            if not candidate["unit_ids"] or any(
                not any(
                    edge["edge_id"] in {step.get("edge_id") for step in steps}
                    for edge in _support_edges(units[uid], graph)
                )
                for uid in candidate["unit_ids"]
            ):
                raise GraphInputError("BROKEN_SUPPORT_PATH", str(path.get("path_id")))
        if (
            not isinstance(refs, list)
            or not isinstance(steps, list)
            or not steps
            or len(refs) != len(steps) + 1
        ):
            raise GraphInputError("BROKEN_PATH", path["path_id"])
        seed = path.get("seed")
        if (
            not isinstance(seed, dict)
            or seed != refs[0]
            or (seed.get("entity_type"), seed.get("entity_id")) not in graph.nodes
        ):
            raise GraphInputError("BROKEN_PATH", path["path_id"])
        if by_candidate.get((seed["entity_type"], seed["entity_id"]), {}).get("origin") != "SEED":
            raise GraphInputError("BROKEN_PATH", path["path_id"])
        if any(
            not isinstance(ref, dict)
            or (ref.get("entity_type"), ref.get("entity_id")) not in graph.nodes
            for ref in refs
        ):
            raise GraphInputError("BROKEN_PATH", path["path_id"])
        if content_mode and (refs[-1]["entity_type"], refs[-1]["entity_id"]) not in by_candidate:
            raise GraphInputError("BROKEN_PATH", path["path_id"])
        if not content_mode and any(
            (ref["entity_type"], ref["entity_id"]) not in by_candidate for ref in refs
        ):
            raise GraphInputError("BROKEN_PATH", path["path_id"])
        if any(ref.get("entity_type") == "SOURCE_ARTIFACT" for ref in refs[:-1]):
            raise GraphInputError("BROKEN_PATH", path["path_id"])
        if len({(ref["entity_type"], ref["entity_id"]) for ref in refs}) != len(refs) or any(
            step.get("edge_type") in CONTEXT_EDGES for step in steps[:-1]
        ):
            raise GraphInputError("BROKEN_PATH", path["path_id"])
        if path.get("physical_edge_count") != len(steps) or path.get("semantic_hop_count") != sum(
            step.get("edge_type") in SEMANTIC_EDGES for step in steps
        ):
            raise GraphInputError("BROKEN_PATH", path["path_id"])
        expected_path_id = (
            "path:"
            + hashlib.sha256(
                json.dumps(
                    [
                        (seed["entity_type"], seed["entity_id"]),
                        [(step.get("edge_id"), step.get("traversal_direction")) for step in steps],
                    ],
                    sort_keys=True,
                ).encode()
            ).hexdigest()[:20]
        )
        if path.get("path_id") != expected_path_id:
            raise GraphInputError("BROKEN_PATH", path["path_id"])
        active_window = None
        if is_interval_query and eligibility_context is not None and isinstance(issue_id, str):
            active_window = _content_history_window(
                None,
                graph,
                scoped_query,
                eligibility_context,
                issue_id,
                endpoint_keys=[(seed["entity_type"], seed["entity_id"])],
            )
            if active_window is None:
                raise GraphInputError("NO_COMMON_TEMPORAL_INTERSECTION", path["path_id"])
        semantic_prefix = ()
        relaxed_edges = 0
        for left, right, step in zip(refs, refs[1:], steps):
            edge = graph.edges.get(step.get("edge_id"))
            if edge is None or step.get("edge_type") != edge["edge_type"]:
                raise GraphInputError("BROKEN_PATH", path["path_id"])
            reason = traversal_policy(
                edge,
                scoped_query,
                step.get("traversal_direction"),
                semantic_chain=semantic_prefix,
            ) or runtime_gate(
                edge,
                graph,
                scoped_query,
                eligibility_context=eligibility_context,
                issue_id=issue_id,
                history_window=active_window,
            )
            if (
                discovery_only
                and content_mode
                and not is_interval_query
                and edge["edge_type"] == "REFERENCES"
                and reason in {"UNKNOWN_BOUND", "CLOSURE_NOT_VERIFIED"}
                and step.get("discovery_reason") == reason
            ):
                if step.get("eligibility_decision") != "DISCOVERY_ONLY":
                    raise GraphInputError("PATH_METADATA_MISMATCH", path["path_id"])
                relaxed_edges += 1
                reason = None
            elif step.get("eligibility_decision") != "ACCEPTED" or "discovery_reason" in step:
                raise GraphInputError("PATH_METADATA_MISMATCH", path["path_id"])
            if reason:
                raise GraphInputError(reason, path["path_id"])
            if edge["edge_type"] in SEMANTIC_EDGES:
                semantic_prefix = (*semantic_prefix, edge["edge_type"])
            if is_interval_query and eligibility_context is not None and isinstance(issue_id, str):
                active_window = _content_history_window(
                    edge,
                    graph,
                    scoped_query,
                    eligibility_context,
                    issue_id,
                    active_window,
                )
                if active_window is None:
                    raise GraphInputError("NO_COMMON_TEMPORAL_INTERSECTION", path["path_id"])
            for ref in (left, right):
                if ref["entity_type"] == "PROVISION_VERSION":
                    endpoint_units = [
                        unit
                        for unit in units_by_entity.get(("PROVISION_VERSION", ref["entity_id"]), [])
                        if unit.get("snapshot_cutoff") == packet["snapshot_cutoff"]
                    ]
                    if not endpoint_units or all(
                        _content_unit_reason(unit, graph, eligibility_context, issue_id)
                        if content_mode
                        and eligibility_context is not None
                        and isinstance(issue_id, str)
                        else (
                            "MISSING_LEGAL_AS_OF"
                            if legal_as_of is None
                            else _unit_interval_reason(unit, legal_as_of, cutoff, graph)
                        )
                        for unit in endpoint_units
                    ):
                        raise GraphInputError("ENDPOINT_NOT_ELIGIBLE", path["path_id"])
            source = (edge["source_entity_type"], edge["source_entity_id"])
            target = (edge["target_entity_type"], edge["target_entity_id"])
            pair = (
                (left.get("entity_type"), left.get("entity_id")),
                (right.get("entity_type"), right.get("entity_id")),
            )
            if (
                (step.get("traversal_direction") == "OUTGOING" and pair != (source, target))
                or (step.get("traversal_direction") == "INCOMING" and pair != (target, source))
                or step.get("traversal_direction") not in {"OUTGOING", "INCOMING"}
            ):
                raise GraphInputError("BROKEN_PATH", path["path_id"])
            for field in (
                "source_entity_type",
                "source_entity_id",
                "target_entity_type",
                "target_entity_id",
                "artifact_id",
                "artifact_locator",
                "source_span_start",
                "source_span_end",
                "source_content_hash",
            ):
                if step.get(field) != edge.get(field):
                    raise GraphInputError("PATH_METADATA_MISMATCH", path["path_id"])
        if is_interval_query:
            if active_window is None:
                raise GraphInputError("NO_COMMON_TEMPORAL_INTERSECTION", path["path_id"])
            expected_interval = {
                "start_inclusive": active_window[0],
                "end_exclusive": active_window[1],
            }
            if path.get("applicable_interval") != expected_interval:
                raise GraphInputError("PATH_INTERVAL_MISMATCH", path["path_id"])
        elif "applicable_interval" in path:
            raise GraphInputError("PATH_INTERVAL_MISMATCH", path["path_id"])
        if discovery_only and not relaxed_edges:
            raise GraphInputError(
                "PATH_METADATA_MISMATCH", "discovery path thiếu cạnh discovery-only"
            )
    for row in packet.get("evidence_nodes", []):
        if row["origin"] == "EXPANSION" and not any(
            (
                path["node_refs"][-1]
                == {"entity_type": row["source_entity_type"], "entity_id": row["source_entity_id"]}
                or {"entity_type": row["source_entity_type"], "entity_id": row["source_entity_id"]}
                in path.get("support_entity_refs", [])
            )
            for path in (discovery_paths if row.get("discovery_only") else packet.get("paths", []))
        ):
            raise GraphInputError("MISSING_EVIDENCE_PATH", row["evidence_id"])
    covered = {role for row in packet.get("evidence_nodes", []) for role in row["roles"]}
    expected_covered = [role for role in required if role in covered]
    expected_missing = [role for role in required if role not in covered]
    expected_status = "READY" if required and not expected_missing else "INCOMPLETE"
    if graph.manifest["graph_role"] in {"DEMO_ONLY", "AUDIT_ONLY"}:
        expected_status = "INCOMPLETE"
    if (
        packet.get("covered_roles") != expected_covered
        or packet.get("missing_roles") != expected_missing
        or packet.get("status") != expected_status
    ):
        raise GraphInputError("PACKET_STATUS_MISMATCH", "roles/status")
    budget = packet.get("budget", {})
    fields = (
        "max_hops",
        "max_nodes",
        "candidate_budget",
        "max_paths",
        "max_physical_steps",
        "candidate_count",
        "path_count",
    )
    if not isinstance(budget, dict) or any(
        type(budget.get(field)) is not int or budget[field] < 0 for field in fields
    ):
        raise GraphInputError("INVALID_PACKET_BUDGET", "budget")
    if "discovery_path_count" in budget and (
        type(budget["discovery_path_count"]) is not int or budget["discovery_path_count"] < 0
    ):
        raise GraphInputError("INVALID_PACKET_BUDGET", "discovery_path_count")
    if content_mode:
        expansion_fields = ("expansion_candidate_budget", "expansion_node_budget")
        if any(type(budget.get(field)) is not int for field in expansion_fields) or any(
            budget[field] < 1 or budget[field] > 200 for field in expansion_fields
        ):
            raise GraphInputError("INVALID_PACKET_BUDGET", "graph intermediate limits")
    if not isinstance(budget.get("policy_version"), str) or not budget["policy_version"]:
        raise GraphInputError("INVALID_PACKET_BUDGET", "policy_version")
    if budget["max_hops"] not in (1, 2) or not 1 <= budget["candidate_budget"] <= 100:
        raise GraphInputError("INVALID_PACKET_BUDGET", "policy limits")
    all_paths = (*packet["paths"], *discovery_paths)
    if any(
        step.get("policy_version") != budget["policy_version"]
        for path in all_paths
        for step in path["steps"]
    ):
        raise GraphInputError("INVALID_PACKET_BUDGET", "path policy_version")
    candidate_limit = (
        min(budget["expansion_candidate_budget"], budget["expansion_node_budget"])
        if content_mode
        else min(budget["candidate_budget"], budget["max_nodes"])
    )
    over_budget = (
        len(candidates) != budget["candidate_count"]
        or len(packet.get("paths", [])) != budget["path_count"]
        or (
            "discovery_path_count" in budget
            and len(discovery_paths) != budget["discovery_path_count"]
        )
        or len(packet["paths"]) > budget["max_paths"]
        or len(discovery_paths) > budget["max_paths"]
        or budget["candidate_count"] > candidate_limit
        or any(
            path["physical_edge_count"] > budget["max_physical_steps"]
            or path["semantic_hop_count"] > budget["max_hops"]
            for path in all_paths
        )
    )
    if over_budget:
        raise GraphInputError("BUDGET_EXCEEDED", "packet")
    work = budget.get("work_budget")
    replay_work_budget = None
    if work is not None:
        limits = ("max_nodes_examined", "max_edges_examined")
        counters = ("nodes_examined", "edges_examined")
        if (
            not isinstance(work, dict)
            or any(type(work.get(key)) is not int or work[key] < 0 for key in limits)
            or any(
                not isinstance(work.get(stage), dict)
                or any(
                    type(work[stage].get(key)) is not int
                    or not 0 <= work[stage][key] <= work[limit]
                    for key, limit in zip(counters, limits)
                )
                for stage in ("start", "end")
            )
            or any(work["start"][key] > work["end"][key] for key in counters)
        ):
            raise GraphInputError("INVALID_PACKET_BUDGET", "work_budget")
        replay_work_budget = GraphTraversalBudget(
            **{key: work[key] for key in limits}, **work["start"]
        )
    elif content_mode:
        raise GraphInputError("INVALID_PACKET_BUDGET", "missing work_budget")
    if discovery_paths or any(path["semantic_hop_count"] == 2 for path in packet["paths"]):
        # Coverage cuối không cho biết role nào còn thiếu khi mở hop thứ hai.
        # Replay lại policy stateful chung, kể cả seed đã bị loại.
        seeds = packet.get("traversal_seeds")
        if (
            not isinstance(seeds, list)
            or not seeds
            or any(not isinstance(seed, dict) for seed in seeds)
        ):
            raise GraphInputError("INVALID_PACKET_SEEDS", "two-hop replay requires traversal_seeds")
        if replay_expansion is not None:
            if seeds != replay_expansion.get("traversal_seeds") or budget != replay_expansion.get(
                "budget"
            ):
                raise GraphInputError("PACKET_TRAVERSAL_MISMATCH", "stateful two-hop policy")
            replay = replay_expansion
        else:
            try:
                replay = expand_from_seeds(
                    graph,
                    units,
                    query,
                    seeds,
                    budget,
                    eligibility_context=eligibility_context,
                    issue_id=issue_id,
                    role_assignments=assignments if content_mode else None,
                    role_assignment_proofs=proofs if content_mode else None,
                    work_budget=replay_work_budget,
                )
            except (KeyError, TypeError, ValueError) as exc:
                raise GraphInputError("INVALID_PACKET_SEEDS", str(exc)) from exc
        if (
            replay["paths"] != packet["paths"]
            or replay.get("discovery_paths", []) != discovery_paths
            or replay["candidates"] != candidates
        ):
            raise GraphInputError("PACKET_TRAVERSAL_MISMATCH", "stateful two-hop policy")
        if work is not None and replay["budget"]["work_budget"] != work:
            raise GraphInputError("PACKET_TRAVERSAL_MISMATCH", "work_budget replay")
