"""Typed seed adapters; neither adapter can see fixture expected labels."""

from __future__ import annotations

import copy
import json
import math
from pathlib import Path

from labor_law_rag.retrieval.graph import SEMANTIC_EDGES, GraphInputError


def validate_query(query: dict) -> dict:
    if not isinstance(query, dict) or not all(
        isinstance(query.get(field), str) and query[field]
        for field in ("query_id", "intent", "snapshot_cutoff", "graph_snapshot_id")
    ):
        raise GraphInputError("INVALID_QUERY", "required fields")
    facts = query.get("case_facts", [])
    issues = query.get("issues", [])
    if not isinstance(facts, list) or not isinstance(issues, list):
        raise GraphInputError("INVALID_QUERY", "facts/issues")
    fact_ids = set()
    for fact in facts:
        if (
            not isinstance(fact, dict)
            or not isinstance(fact.get("fact_id"), str)
            or not isinstance(fact.get("text"), str)
            or not isinstance(fact.get("input_span"), dict)
        ):
            raise GraphInputError("INVALID_FACT", str(fact))
        fact_ids.add(fact["fact_id"])
    if len(fact_ids) != len(facts):
        raise GraphInputError("DUPLICATE_FACT", "fact_id")
    for issue in issues:
        if (
            not isinstance(issue, dict)
            or not all(
                isinstance(issue.get(k), str) and issue[k]
                for k in ("issue_id", "evidence_role", "time_basis")
            )
            or not isinstance(issue.get("case_fact_ids", []), list)
            or not set(issue.get("case_fact_ids", [])).issubset(fact_ids)
        ):
            raise GraphInputError("INVALID_ISSUE", str(issue))
    if len({issue["issue_id"] for issue in issues}) != len(issues):
        raise GraphInputError("DUPLICATE_ISSUE", "issue_id")
    roles = query.get("required_evidence_roles", [])
    if not isinstance(roles, list) or any(not isinstance(role, str) or not role for role in roles):
        raise GraphInputError("INVALID_QUERY", "roles")
    assignments = query.get("role_assignments", {})
    if not isinstance(assignments, dict) or any(
        not isinstance(entity_id, str)
        or not entity_id
        or not isinstance(entity_roles, list)
        or any(not isinstance(role, str) or not role for role in entity_roles)
        for entity_id, entity_roles in assignments.items()
    ):
        raise GraphInputError("INVALID_QUERY", "role_assignments")
    chains = query.get("required_edge_chains", [])
    if not isinstance(chains, list) or any(
        not isinstance(chain, list)
        or len(chain) != 2
        or any(kind not in SEMANTIC_EDGES for kind in chain)
        for chain in chains
    ):
        raise GraphInputError("INVALID_QUERY", "required_edge_chains")
    return copy.deepcopy(query)


def _registry(units: list[dict], cutoff: str) -> dict[str, dict]:
    result = {}
    for unit in units:
        uid = unit.get("unit_id")
        if not isinstance(uid, str) or not uid or uid in result:
            raise GraphInputError("INVALID_UNIT_REGISTRY", str(uid))
        if (
            unit.get("snapshot_cutoff") != cutoff
            or not isinstance(unit.get("source_entity_type"), str)
            or not isinstance(unit.get("source_entity_id"), str)
        ):
            raise GraphInputError("SNAPSHOT_MISMATCH", uid)
        result[uid] = copy.deepcopy(unit)
    return result


def _unit_ids(hit: dict) -> list[str]:
    if isinstance(hit.get("unit_ids"), list):
        return hit["unit_ids"]
    if isinstance(hit.get("unit_id"), str):
        return [hit["unit_id"]]
    channel_hits = hit.get("channel_hits")
    if isinstance(channel_hits, dict):
        values = channel_hits.values()
    elif isinstance(channel_hits, list):
        values = channel_hits
    else:
        values = []
    return sorted(
        {
            row["unit_id"]
            for row in values
            if isinstance(row, dict) and isinstance(row.get("unit_id"), str)
        }
    )


class RetrievalInputAdapter:
    name = "retrieval_hits"

    def adapt(
        self,
        query: dict,
        hits: list[dict],
        units: list[dict],
        graph_manifest: dict,
        relation_mapping: dict | None = None,
    ) -> tuple[dict, list[dict], dict[str, dict]]:
        query = validate_query(query)
        if query["snapshot_cutoff"] != graph_manifest.get("snapshot_cutoff") or query[
            "graph_snapshot_id"
        ] != graph_manifest.get("graph_snapshot_id"):
            raise GraphInputError("SNAPSHOT_MISMATCH", query["query_id"])
        registry = _registry(units, query["snapshot_cutoff"])
        seeds = []
        seen = set()
        for index, hit in enumerate(hits, 1):
            if not isinstance(hit, dict):
                raise GraphInputError("INVALID_HIT", str(index))
            unit_ids = _unit_ids(hit)
            if (
                not unit_ids
                or len(unit_ids) != len(set(unit_ids))
                or any(uid not in registry for uid in unit_ids)
            ):
                raise GraphInputError("INVALID_HIT_UNITS", str(index))
            unit_ids = sorted(unit_ids)
            entities = {
                (registry[uid]["source_entity_type"], registry[uid]["source_entity_id"])
                for uid in unit_ids
            }
            if len(entities) != 1:
                raise GraphInputError("UNIT_ENTITY_MISMATCH", str(index))
            entity_type, entity_id = next(iter(entities))
            if hit.get("source_entity_id") != entity_id or (
                hit.get("source_entity_type") is not None
                and hit["source_entity_type"] != entity_type
            ):
                raise GraphInputError("UNIT_ENTITY_MISMATCH", str(index))
            rank = hit.get("rank", index)
            score = hit.get("score", 0.0)
            if (
                type(rank) is not int
                or rank < 1
                or isinstance(score, bool)
                or not isinstance(score, (int, float))
                or not math.isfinite(score)
            ):
                raise GraphInputError("INVALID_HIT", str(index))
            key = (entity_type, entity_id)
            if key in seen:
                raise GraphInputError("DUPLICATE_SEED", entity_id)
            seen.add(key)
            seed = {
                "source_entity_type": entity_type,
                "source_entity_id": entity_id,
                "unit_ids": unit_ids,
                "snapshot_cutoff": query["snapshot_cutoff"],
                "graph_snapshot_id": query["graph_snapshot_id"],
                "rank": rank,
                "score": score,
                "channel_hits": copy.deepcopy(hit.get("channel_hits", {})),
            }
            if entity_type == "RELATION":
                mapping = (relation_mapping or {}).get(entity_id)
                if (
                    not isinstance(mapping, dict)
                    or not isinstance(mapping.get("edge_id"), str)
                    or not mapping["edge_id"]
                    or mapping.get("snapshot_id") != query["graph_snapshot_id"]
                    or not isinstance(mapping.get("lineage_hash"), str)
                    or not mapping["lineage_hash"]
                    or any(
                        registry[uid].get("content_hash") != mapping["lineage_hash"]
                        for uid in unit_ids
                    )
                ):
                    raise GraphInputError("UNRESOLVED_RELATION_MAPPING", entity_id)
                seed["edge_id"] = mapping["edge_id"]
                seed["lineage_hash"] = mapping["lineage_hash"]
            seeds.append(seed)
        return query, seeds, registry


class FixtureInputAdapter(RetrievalInputAdapter):
    name = "fixture"

    def adapt_case(
        self,
        case: dict,
        units: list[dict],
        graph_manifest: dict,
        relation_mapping: dict | None = None,
    ) -> tuple[dict, list[dict], dict[str, dict]]:
        consumer = {key: copy.deepcopy(value) for key, value in case.items() if key != "expected"}
        return self.adapt(
            consumer["query"], consumer["hits"], units, graph_manifest, relation_mapping
        )


class PacketInputAdapter:
    """Load an existing packet without access to expected labels or retrieval."""

    name = "packet"

    def adapt(self, path: Path, units: list[dict], graph) -> dict:
        from labor_law_rag.retrieval.evidence import validate_packet

        try:
            packet = json.loads(Path(path).read_text(encoding="utf-8"))
            if not isinstance(packet, dict):
                raise GraphInputError("INVALID_PACKET_SCHEMA", "packet must be an object")
            query_context = packet.get("query_context")
            if not isinstance(query_context, dict):
                raise TypeError("packet query_context must be an object")
            validate_query(query_context)
            registry = _registry(units, graph.manifest["snapshot_cutoff"])
            validate_packet(packet, graph, registry)
        except GraphInputError:
            raise
        except (ValueError, TypeError, KeyError, AttributeError) as exc:
            raise GraphInputError("INVALID_PACKET_SCHEMA", str(exc)) from exc
        return copy.deepcopy(packet)
