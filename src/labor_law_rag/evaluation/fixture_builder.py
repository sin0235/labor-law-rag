"""Build a small, explicitly synthetic fixture with hand-authored expected labels."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path


def _bytes(rows: list[dict]) -> bytes:
    return "".join(
        json.dumps(row, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n"
        for row in rows
    ).encode("utf-8")


def _write_locked(path: Path, data: bytes) -> None:
    if path.exists():
        if path.read_bytes() != data:
            raise ValueError(f"locked fixture differs: {path}; choose a new version/output")
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


def _edge(
    edge_id: str,
    kind: str,
    source_type: str,
    source_id: str,
    target_type: str,
    target_id: str,
    *,
    provenance: bool = False,
    **extra: object,
) -> dict:
    row = {
        "edge_id": edge_id,
        "edge_type": kind,
        "source_entity_type": source_type,
        "source_entity_id": source_id,
        "target_entity_type": target_type,
        "target_entity_id": target_id,
        "snapshot_id": "fixture:snapshot:1",
        "verification_status": "VERIFIED",
        "normative_graph_eligible": True,
        "source_version_binding_status": "BOUND"
        if source_type == "PROVISION_VERSION"
        else "NOT_APPLICABLE",
        "source_version_id": source_id if source_type == "PROVISION_VERSION" else None,
        "start_bound_state": "NOT_APPLICABLE",
        "end_bound_state": "NOT_APPLICABLE",
        "valid_from": None,
        "valid_to": None,
        "artifact_id": None,
        "artifact_locator": None,
        "source_span_start": None,
        "source_span_end": None,
        "source_span_text": None,
        "source_content_hash": None,
    }
    if provenance:
        row.update(
            {
                "artifact_id": "fixture:artifact",
                "artifact_locator": "fixture:line:1",
                "source_span_start": 0,
                "source_span_end": 12,
                "source_span_text": "SYNTHETIC TXT",
                "source_content_hash": "fixture:source-hash",
            }
        )
    row.update(extra)
    return row


def _unit(
    unit_id: str, entity_id: str, text: str, *, start: str, roles: list[str] | None = None
) -> dict:
    return {
        "unit_id": unit_id,
        "snapshot_cutoff": "2026-09-01",
        "source_entity_type": "PROVISION_VERSION",
        "source_entity_id": entity_id,
        "unit_type": "PROVISION_VERSION",
        "text_raw": text,
        "content_hash": hashlib.sha256(text.encode("utf-8")).hexdigest(),
        "content_origin": "SYNTHETIC",
        "verification_status": "VERIFIED",
        "normative_retrieval_eligible": True,
        "provenance": {
            "artifact_id": "fixture:artifact",
            "artifact_locator": "fixture:line:1",
            "source_span_start": 0,
            "source_span_end": len(text),
            "source_content_hash": "fixture:source-hash",
        },
        "temporal": {
            "legal_interval": {
                "valid_from": start,
                "valid_to": None,
                "start_bound_state": "KNOWN",
                "end_bound_state": "OPEN_ENDED_VERIFIED",
                "verification_status": "OPEN_ENDED_VERIFIED",
                "closure_verified_through": "2026-09-01",
            }
        },
    }


def build(output: Path) -> dict:
    output = Path(output)
    snapshot = "fixture:snapshot:1"
    nodes = [
        {
            "entity_type": "SOURCE_ARTIFACT",
            "entity_id": "fixture:artifact",
            "snapshot_id": snapshot,
            "source_id": "fixture:source",
            "source_url": "fixture://source",
            "retrieved_at": "2026-09-01",
            "media_type": "text/plain",
            "sha256": "fixture:artifact-hash",
        },
        {
            "entity_type": "DOCUMENT",
            "entity_id": "fixture:doc",
            "snapshot_id": snapshot,
            "verification_status": "VERIFIED",
        },
        {
            "entity_type": "PROVISION_IDENTITY",
            "entity_id": "fixture:rule",
            "snapshot_id": snapshot,
            "document_id": "fixture:doc",
            "verification_status": "VERIFIED",
        },
        {
            "entity_type": "PROVISION_IDENTITY",
            "entity_id": "fixture:guide",
            "snapshot_id": snapshot,
            "document_id": "fixture:doc",
            "verification_status": "VERIFIED",
        },
        {
            "entity_type": "PROVISION_VERSION",
            "entity_id": "fixture:v_rule",
            "snapshot_id": snapshot,
            "provision_id": "fixture:rule",
            "artifact_id": "fixture:artifact",
            "verification_status": "VERIFIED",
            "normative_graph_eligible": True,
        },
        {
            "entity_type": "PROVISION_VERSION",
            "entity_id": "fixture:v_guide",
            "snapshot_id": snapshot,
            "provision_id": "fixture:guide",
            "artifact_id": "fixture:artifact",
            "verification_status": "VERIFIED",
            "normative_graph_eligible": True,
        },
        {
            "entity_type": "LEGISLATIVE_ACTION",
            "entity_id": "fixture:action",
            "snapshot_id": snapshot,
            "verification_status": "VERIFIED",
            "target_entity_type": "PROVISION_IDENTITY",
            "target_entity_id": "fixture:rule",
            "creates_version_id": "fixture:v_rule",
            "effective_date": "2024-01-01",
            "effective_date_bound_state": "KNOWN",
            "artifact_id": "fixture:artifact",
            "normative_graph_eligible": True,
        },
    ]
    edges = [
        _edge(
            "fixture:e_contains_rule",
            "CONTAINS",
            "DOCUMENT",
            "fixture:doc",
            "PROVISION_IDENTITY",
            "fixture:rule",
        ),
        _edge(
            "fixture:e_contains_guide",
            "CONTAINS",
            "DOCUMENT",
            "fixture:doc",
            "PROVISION_IDENTITY",
            "fixture:guide",
        ),
        _edge(
            "fixture:e_has_rule",
            "HAS_VERSION",
            "PROVISION_IDENTITY",
            "fixture:rule",
            "PROVISION_VERSION",
            "fixture:v_rule",
        ),
        _edge(
            "fixture:e_has_guide",
            "HAS_VERSION",
            "PROVISION_IDENTITY",
            "fixture:guide",
            "PROVISION_VERSION",
            "fixture:v_guide",
        ),
        _edge(
            "fixture:e_source_rule",
            "ASSERTED_BY",
            "PROVISION_VERSION",
            "fixture:v_rule",
            "SOURCE_ARTIFACT",
            "fixture:artifact",
            provenance=True,
        ),
        _edge(
            "fixture:e_source_guide",
            "ASSERTED_BY",
            "PROVISION_VERSION",
            "fixture:v_guide",
            "SOURCE_ARTIFACT",
            "fixture:artifact",
            provenance=True,
        ),
        _edge(
            "fixture:e_guidance",
            "DETAILS_OR_GUIDES",
            "PROVISION_VERSION",
            "fixture:v_guide",
            "PROVISION_VERSION",
            "fixture:v_rule",
            provenance=True,
            valid_from="2024-01-01",
            start_bound_state="KNOWN",
            end_bound_state="OPEN_ENDED_VERIFIED",
            closure_verified_through="2026-09-01",
            guidance_role="DETAILS",
        ),
        _edge(
            "fixture:e_affects",
            "AFFECTS",
            "LEGISLATIVE_ACTION",
            "fixture:action",
            "PROVISION_IDENTITY",
            "fixture:rule",
            provenance=True,
        ),
        _edge(
            "fixture:e_creates",
            "CREATES_VERSION",
            "LEGISLATIVE_ACTION",
            "fixture:action",
            "PROVISION_VERSION",
            "fixture:v_rule",
            provenance=True,
        ),
    ]
    units = [
        _unit("fixture:u_rule", "fixture:v_rule", "Fixture direct rule text.", start="2024-01-01"),
        _unit("fixture:u_guide", "fixture:v_guide", "Fixture guidance text.", start="2024-01-01"),
    ]
    base_query = {
        "query_id": "fixture:q1",
        "intent": "LEGAL_STATE",
        "legal_as_of": "2025-01-01",
        "snapshot_cutoff": "2026-09-01",
        "graph_snapshot_id": snapshot,
        "case_facts": [],
        "issues": [
            {
                "issue_id": "fixture:issue",
                "evidence_role": "DIRECT_RULE",
                "time_basis": "LEGAL_STATE",
                "case_fact_ids": [],
            }
        ],
        "unresolved_fields": [],
        "required_evidence_roles": ["DIRECT_RULE", "GUIDANCE"],
        "role_assignments": {"fixture:v_rule": ["DIRECT_RULE"], "fixture:v_guide": ["GUIDANCE"]},
    }
    hit = {
        "unit_id": "fixture:u_rule",
        "source_entity_id": "fixture:v_rule",
        "rank": 1,
        "score": 1.0,
        "channel_hits": {"exact": {"unit_id": "fixture:u_rule", "rank": 1}},
    }
    cases = [
        {
            "case_id": "fixture:legal_state",
            "query": base_query,
            "hits": [hit],
            "config": {
                "max_hops": 1,
                "max_nodes": 30,
                "candidate_budget": 100,
                "max_paths": 100,
                "max_physical_steps": 3,
                "policy_version": "m1",
            },
        },
        {
            "case_id": "fixture:unsupported_history",
            "query": {
                **base_query,
                "query_id": "fixture:q_history",
                "intent": "CHANGE_HISTORY",
                "legal_interval": ["2024-01-01", "2025-01-01"],
            },
            "hits": [hit],
            "config": {
                "max_hops": 1,
                "max_nodes": 30,
                "candidate_budget": 100,
                "max_paths": 100,
                "max_physical_steps": 3,
                "policy_version": "m1",
            },
        },
    ]
    # Hand-authored oracle is a separate tracked file; no pipeline output is read here.
    expected_bytes = (Path(__file__).parent / "fixture_specs" / "expected.jsonl").read_bytes()
    payloads = {
        "graph_nodes.jsonl": _bytes(nodes),
        "graph_edges.jsonl": _bytes(edges),
        "units.jsonl": _bytes(units),
        "cases.jsonl": _bytes(cases),
        "expected.jsonl": expected_bytes,
    }
    for name, content in payloads.items():
        _write_locked(output / name, content)
    manifest = {
        "schema_version": "graph-evidence.m1",
        "graph_snapshot_id": snapshot,
        "snapshot_cutoff": "2026-09-01",
        "status": "SUCCEEDED",
        "graph_role": "FIXTURE",
        "evaluation_mode": "FIXTURE",
        "content_origin": "SYNTHETIC",
        "normative_graph_status": "NOT_CERTIFIED",
        "output_sha256": {
            name: hashlib.sha256(content).hexdigest() for name, content in payloads.items()
        },
    }
    _write_locked(
        output / "manifest.json",
        (json.dumps(manifest, ensure_ascii=False, sort_keys=True, indent=2) + "\n").encode("utf-8"),
    )
    malformed = output / "malformed" / "wrong_has_version"
    wrong_edges = [dict(edge) for edge in edges]
    next(edge for edge in wrong_edges if edge["edge_id"] == "fixture:e_has_rule")[
        "source_entity_id"
    ] = "fixture:guide"
    wrong_edge_bytes = _bytes(wrong_edges)
    _write_locked(malformed / "graph_nodes.jsonl", payloads["graph_nodes.jsonl"])
    _write_locked(malformed / "graph_edges.jsonl", wrong_edge_bytes)
    malformed_manifest = {
        **manifest,
        "output_sha256": {
            "graph_nodes.jsonl": manifest["output_sha256"]["graph_nodes.jsonl"],
            "graph_edges.jsonl": hashlib.sha256(wrong_edge_bytes).hexdigest(),
        },
    }
    _write_locked(
        malformed / "manifest.json",
        (
            json.dumps(malformed_manifest, ensure_ascii=False, sort_keys=True, indent=2) + "\n"
        ).encode("utf-8"),
    )
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(build(args.output), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
