"""Internal evidence packets. No QA claims or citations are synthesized here."""

from __future__ import annotations

import copy
import hashlib
import json
from typing import Any

from .graph import (
    CONTEXT_EDGES,
    SCHEMA_VERSION,
    SEMANTIC_EDGES,
    GraphInputError,
    GraphStore,
    _date,
    _unit_interval_reason,
    expand_from_seeds,
    runtime_gate,
    traversal_policy,
)


def _id(prefix: str, *parts: Any) -> str:
    raw = json.dumps(parts, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return prefix + ":" + hashlib.sha256(raw.encode("utf-8")).hexdigest()[:24]


def _unit_node(unit: dict, candidate: dict, query: dict, snapshot_id: str) -> dict:
    return {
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
            if any(role == row.get("evidence_role") for role in candidate.get("roles", []))
        ],
        "origin": candidate["origin"],
        "seed_id": candidate["seed_id"],
        "eligibility_decision": "ACCEPTED",
    }


def build_packet(graph: GraphStore, units: dict[str, dict], query: dict, expansion: dict) -> dict:
    snapshot_id = graph.manifest["graph_snapshot_id"]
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
        "traversal_seeds": copy.deepcopy(expansion.get("traversal_seeds", [])),
        "diagnostics": copy.deepcopy(expansion.get("decisions", [])),
        "budget": copy.deepcopy(expansion.get("budget", {})),
        "covered_roles": [],
        "missing_roles": [],
        "warnings": [],
    }
    if expansion["status"] == "UNSUPPORTED":
        return {**base, "status": "UNSUPPORTED", "reason_code": expansion["reason_code"]}
    legal_as_of = _date(query["legal_as_of"], "legal_as_of")
    cutoff = _date(query["snapshot_cutoff"], "snapshot_cutoff")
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
            reason = _unit_interval_reason(unit, legal_as_of, cutoff, graph)
            if reason:
                base["diagnostics"].append(
                    {"stage": "PACKET", "reason_code": reason, "unit_id": unit_id}
                )
                continue
            if unit["source_entity_type"] != "PROVISION_VERSION":
                base["diagnostics"].append(
                    {"stage": "PACKET", "reason_code": "DIAGNOSTIC_ONLY_ENTITY", "unit_id": unit_id}
                )
                continue
            evidence.append(_unit_node(unit, candidate, query, snapshot_id))
    unique = {row["evidence_id"]: row for row in evidence}
    base["evidence_nodes"] = list(unique.values())
    required = list(
        dict.fromkeys(
            [
                *query.get("required_evidence_roles", []),
                *(issue["evidence_role"] for issue in query.get("issues", [])),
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
    validate_packet(base, graph, units)
    return base


def validate_packet(packet: dict, graph: GraphStore, units: dict[str, dict]) -> None:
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
    unsupported = query.get("intent") != "LEGAL_STATE" or any(
        issue.get("time_basis") not in (None, "LEGAL_STATE") for issue in query.get("issues", [])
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
    legal_as_of = _date(query.get("legal_as_of"), "legal_as_of")
    cutoff = _date(query.get("snapshot_cutoff"), "snapshot_cutoff")
    if legal_as_of > cutoff:
        raise GraphInputError("AFTER_SNAPSHOT", "packet")
    if query.get("graph_snapshot_id") != packet["graph_snapshot_id"] or cutoff != _date(
        packet["snapshot_cutoff"], "snapshot_cutoff"
    ):
        raise GraphInputError("PACKET_SNAPSHOT_MISMATCH", "query_context")
    required = list(
        dict.fromkeys(
            [
                *query.get("required_evidence_roles", []),
                *(issue["evidence_role"] for issue in query.get("issues", [])),
            ]
        )
    )
    assignments = query.get("role_assignments", {})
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
    if len(by_candidate) != len(candidates):
        raise GraphInputError("INVALID_PACKET_CANDIDATES", "duplicate/entity")
    if any(
        (
            not isinstance(key[0], str)
            or not isinstance(key[1], str)
            or key not in graph.nodes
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
            or row.get("unit_type") != "PROVISION_VERSION"
            or row.get("version_id") != row.get("source_entity_id")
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
        reason = _unit_interval_reason(unit, legal_as_of, cutoff, graph)
        if reason:
            raise GraphInputError(reason, row["evidence_id"])
        roles = row.get("roles")
        if not isinstance(roles, list) or any(
            role not in assignments.get(row["source_entity_id"], []) for role in roles
        ):
            raise GraphInputError("INVALID_EVIDENCE_ROLE", row["evidence_id"])
        expected_issues = [
            issue["issue_id"]
            for issue in query.get("issues", [])
            if issue["evidence_role"] in roles
        ]
        if row.get("issue_ids") != expected_issues:
            raise GraphInputError("INVALID_EVIDENCE_ROLE", row["evidence_id"])
        if (
            row.get("origin") not in {"SEED", "EXPANSION"}
            or not isinstance(row.get("seed_id"), str)
            or not row["seed_id"]
        ):
            raise GraphInputError("EVIDENCE_METADATA_MISMATCH", row["evidence_id"])
        candidate = by_candidate.get((row["source_entity_type"], row["source_entity_id"]))
        if (
            candidate is None
            or row["unit_id"] not in candidate.get("unit_ids", [])
            or row["origin"] != candidate.get("origin")
            or row["seed_id"] != candidate.get("seed_id")
            or roles != candidate.get("roles")
        ):
            raise GraphInputError("EVIDENCE_CANDIDATE_MISMATCH", row["evidence_id"])
    path_ids: set[str] = set()
    for path in packet.get("paths", []):
        if path.get("path_id") in path_ids:
            raise GraphInputError("DUPLICATE_PATH", str(path.get("path_id")))
        path_ids.add(path["path_id"])
        refs, steps = path.get("node_refs"), path.get("steps")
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
        if any((ref.get("entity_type"), ref.get("entity_id")) not in by_candidate for ref in refs):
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
        for left, right, step in zip(refs, refs[1:], steps):
            edge = graph.edges.get(step.get("edge_id"))
            if edge is None or step.get("edge_type") != edge["edge_type"]:
                raise GraphInputError("BROKEN_PATH", path["path_id"])
            reason = traversal_policy(edge, query, step.get("traversal_direction")) or runtime_gate(
                edge, graph, query
            )
            if reason:
                raise GraphInputError(reason, path["path_id"])
            if step.get("eligibility_decision") != "ACCEPTED":
                raise GraphInputError("PATH_METADATA_MISMATCH", path["path_id"])
            for ref in (left, right):
                if ref["entity_type"] == "PROVISION_VERSION":
                    candidate = by_candidate[(ref["entity_type"], ref["entity_id"])]
                    endpoint_units = [
                        units[uid]
                        for uid in candidate["unit_ids"]
                        if uid in units
                        and units[uid].get("source_entity_id") == ref["entity_id"]
                        and units[uid].get("source_entity_type") == "PROVISION_VERSION"
                        and units[uid].get("snapshot_cutoff") == packet["snapshot_cutoff"]
                    ]
                    if not endpoint_units or all(
                        _unit_interval_reason(unit, legal_as_of, cutoff, graph)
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
    for row in packet.get("evidence_nodes", []):
        if row["origin"] == "EXPANSION" and not any(
            path["node_refs"][-1]
            == {"entity_type": row["source_entity_type"], "entity_id": row["source_entity_id"]}
            for path in packet.get("paths", [])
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
    if not isinstance(budget.get("policy_version"), str) or not budget["policy_version"]:
        raise GraphInputError("INVALID_PACKET_BUDGET", "policy_version")
    if budget["max_hops"] not in (1, 2) or not 1 <= budget["candidate_budget"] <= 100:
        raise GraphInputError("INVALID_PACKET_BUDGET", "policy limits")
    if any(
        step.get("policy_version") != budget["policy_version"]
        for path in packet["paths"]
        for step in path["steps"]
    ):
        raise GraphInputError("INVALID_PACKET_BUDGET", "path policy_version")
    if (
        len(candidates) != budget["candidate_count"]
        or len(packet.get("paths", [])) != budget["path_count"]
        or len(packet["paths"]) > budget["max_paths"]
        or budget["candidate_count"] > min(budget["candidate_budget"], budget["max_nodes"])
        or any(
            path["physical_edge_count"] > budget["max_physical_steps"]
            or path["semantic_hop_count"] > budget["max_hops"]
            for path in packet["paths"]
        )
    ):
        raise GraphInputError("BUDGET_EXCEEDED", "packet")
    if any(path["semantic_hop_count"] == 2 for path in packet["paths"]):
        # Final coverage cannot explain whether a role was missing when hop 2
        # opened. Replay the shared stateful policy, including evicted seeds.
        seeds = packet.get("traversal_seeds")
        if (
            not isinstance(seeds, list)
            or not seeds
            or any(not isinstance(seed, dict) for seed in seeds)
        ):
            raise GraphInputError("INVALID_PACKET_SEEDS", "two-hop replay requires traversal_seeds")
        try:
            replay = expand_from_seeds(graph, units, query, seeds, budget)
        except (KeyError, TypeError, ValueError) as exc:
            raise GraphInputError("INVALID_PACKET_SEEDS", str(exc)) from exc
        if replay["paths"] != packet["paths"] or replay["candidates"] != candidates:
            raise GraphInputError("PACKET_TRAVERSAL_MISMATCH", "stateful two-hop policy")
