"""Audit projection of frozen QA receipts; never infer legal labels."""

from __future__ import annotations

import copy
import hashlib

from labor_law_rag.generation.replay import json_bytes


def output_sha256(result: dict | None, *, context=None, packet=None) -> str:
    """Bind output annotations to the response, diagnostic trace AND source evidence."""
    value = copy.deepcopy(result)
    if value is not None:
        value.get("trace", {}).pop("artifact_manifest", None)
    return hashlib.sha256(
        json_bytes({"result": value, "context": context, "packet": packet})
    ).hexdigest()


def project_record(data: dict) -> dict:
    runtime = data["runtime"]
    system = runtime["system"]
    retrieval = data.get("retrieval_result") or {}
    packet = data.get("packet") or retrieval.get("evidence_packet") or {}
    context = data.get("context") or packet.get("generator_context") or {}
    result = data.get("result")
    trace = (result or {}).get("trace", {})
    response = (result or {}).get("response", {})
    selection = packet.get("selection") or retrieval.get("selection") or {}
    if system == "B0" and not selection:
        selection = {
            key: value
            for key, value in (retrieval.get("context") or {}).items()
            if key != "generator_context"
        }
    rows = packet.get("selected_evidence" if system == "C1" else "evidence_nodes")
    # Terminal retrieval intentionally produces an empty final evidence set.
    terminal = trace.get("stage") == "RETRIEVAL" and result is not None
    mapping_error = None
    if response.get("reason_code") == "INVALID_EVIDENCE_PACKET":
        mapping_error = "INVALID_EVIDENCE_PACKET"
    if rows is None:
        rows = []
        if not terminal:
            mapping_error = "MISSING_SELECTED_EVIDENCE_MAPPING"
    issues = {r["issue_id"]: r for r in context.get("issues", [])}
    evidence = []
    for row in rows:
        eid = row.get("generator_evidence_id", row.get("evidence_id"))
        if not eid or not row.get("source_entity_id") or not isinstance(row.get("text_raw"), str):
            mapping_error = "MISSING_SELECTED_EVIDENCE_MAPPING"
        issue_id = row.get("issue_id")
        issue = issues.get(issue_id, {})
        scopes = [
            {
                "kind": "INTERVAL",
                "start_inclusive": s["start_inclusive"],
                "end_exclusive": s["end_exclusive"],
            }
            for s in row.get("applicable_segments", [])
            if s.get("issue_id") == issue_id
        ]
        if not scopes and issue.get("legal_as_of"):
            scopes = [{"kind": "POINT", "legal_as_of": issue["legal_as_of"]}]
        evidence.append(
            {
                "evidence_id": eid,
                "source_entity_id": row.get("source_entity_id"),
                "unit_id": row.get("unit_id"),
                "issue_id": issue_id,
                "roles": copy.deepcopy(row.get("roles", [])),
                "temporal_scopes": scopes,
                "text_raw": row.get("text_raw"),
                "content_hash": row.get("content_hash"),
                "provenance": copy.deepcopy(row.get("provenance")),
                "citation": copy.deepcopy(row.get("citation")),
            }
        )
    return {
        "system": system,
        "output_sha256": output_sha256(result, context=context, packet=packet),
        "response": copy.deepcopy(response),
        "claims": copy.deepcopy(data.get("claims") or []),
        "trace": copy.deepcopy(trace),
        "evidence": evidence,
        "mapping_error": mapping_error,
        "paths": copy.deepcopy(packet.get("selected_paths", [])),
        "projected_paths": copy.deepcopy(context.get("evidence_path", [])),
        "path_mapping_error": bool(context.get("evidence_path")) and "selected_paths" not in packet,
        "selection": copy.deepcopy(selection),
        "tokens": trace.get("evidence_body_tokens", selection.get("token_count")),
        "token_budget": runtime["evidence_token_budget"],
        "retrieval": copy.deepcopy(retrieval),
        "execution_error": copy.deepcopy(data.get("exception")),
    }


def ranked_candidates(observation: dict, article_mapping: dict) -> list[dict] | None:
    """Project ranks without inferring parent articles from provision IDs."""
    rows = observation["retrieval"].get("reranked_candidates")
    if rows is None:
        return None
    result = []
    for row in rows:
        entity_id = row["source_entity_id"]
        result.append(
            {
                "rank": row["rank"],
                "score": row["reranker_score"],
                "entity_type": "PROVISION_VERSION"
                if observation["system"] == "C1"
                else "ARTICLE_VERSION",
                "entity_id": entity_id,
                "parent_article_version_id": article_mapping.get(entity_id),
            }
        )
    return result
