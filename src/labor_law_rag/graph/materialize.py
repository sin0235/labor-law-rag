"""Materialize graph snapshot từ các output offline đã kiểm tra."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import tempfile
from collections import defaultdict
from collections.abc import Iterable
from datetime import date
from pathlib import Path
from typing import Any

from labor_law_rag.graph.schema import EDGE_ENDPOINTS


class GraphMaterializationError(ValueError):
    """Lỗi input hoặc bất biến graph khiến materializer phải dừng."""


_NODE_ID_FIELDS = {
    "SOURCE_ARTIFACT": "artifact_id",
    "DOCUMENT": "document_id",
    "PROVISION_IDENTITY": "provision_id",
    "PROVISION_VERSION": "version_id",
    "LEGISLATIVE_ACTION": "action_id",
}
_NODE_TYPES = frozenset(_NODE_ID_FIELDS)
_EDGE_TYPES = frozenset(EDGE_ENDPOINTS)

_RELATION_TYPES = {
    "REFERENCES": "REFERENCES",
    "DETAILS_OR_GUIDES": "DETAILS_OR_GUIDES",
    "GUIDES_APPLICATION": "DETAILS_OR_GUIDES",
    "DEFINES_OR_EXPLAINS": "DEFINES_OR_EXPLAINS",
    "LEGAL_BASIS": "LEGAL_BASIS",
    "CONSOLIDATES": "CONSOLIDATES",
}
_ACTION_RELATION_TYPES = {"AMENDS", "REPLACES", "REPEALS", "SUSPENDS", "RESUMES", "CORRECTS"}
_PROVENANCE_EDGE_TYPES = frozenset(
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
_STATUS_VALUES = {"CANDIDATE", "VERIFIED", "REJECTED", "UNKNOWN", "CONFLICT"}
_REQUIRED_STAGES = ("identity", "reconstruction", "promotion", "relation_intervals")
_OUTPUTS = (
    "graph_nodes.jsonl",
    "graph_edges.jsonl",
    "adjacency_by_source.jsonl",
    "adjacency_by_target.jsonl",
    "rejected_and_unresolved_ledger.jsonl",
)


def _read_jsonl(path: Path, *, required: bool = False) -> list[dict[str, Any]]:
    if not path.exists():
        if required:
            raise GraphMaterializationError(f"missing graph input: {path}")
        return []
    rows: list[dict[str, Any]] = []
    for line_number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError as exc:
            raise GraphMaterializationError(f"invalid JSONL {path}:{line_number}") from exc
        if not isinstance(row, dict):
            raise GraphMaterializationError(f"JSONL row must be object: {path}:{line_number}")
        rows.append(row)
    return rows


def _read_run(path: Path) -> dict[str, Any]:
    if not path.exists():
        raise GraphMaterializationError(f"missing stage run: {path}")
    try:
        run = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise GraphMaterializationError(f"invalid stage run: {path}") from exc
    if not isinstance(run, dict):
        raise GraphMaterializationError(f"stage run must be object: {path}")
    return run


def _read_manifest(path: Path, snapshot_cutoff: str) -> dict[str, Any]:
    if not path.exists():
        raise GraphMaterializationError(f"missing source manifest: {path}")
    try:
        manifest = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise GraphMaterializationError(f"invalid source manifest: {path}") from exc
    if not isinstance(manifest, dict):
        raise GraphMaterializationError(f"source manifest must be object: {path}")
    if manifest.get("snapshot_cutoff") != snapshot_cutoff:
        raise GraphMaterializationError("source manifest snapshot_cutoff mismatch")
    if manifest.get("status") != "SUCCEEDED":
        raise GraphMaterializationError("source manifest is not SUCCEEDED")
    return manifest


def _sha256(path: Path) -> str:
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def _snapshot_id(snapshot_cutoff: str) -> str:
    return f"snapshot_{snapshot_cutoff}"


def _project_root(input_root: Path, project_root: Path | None) -> Path:
    if project_root is not None:
        return Path(project_root).resolve()
    resolved = input_root.resolve()
    if (
        resolved.name == "offline"
        and resolved.parents[1].name == "expand"
        and resolved.parents[2].name == "processed"
    ):
        return resolved.parents[4]
    raise GraphMaterializationError("cannot infer project root from expand input path")


def _verify_normative_gate(
    gate_path: Path,
    root: Path,
    snapshot_cutoff: str,
) -> tuple[dict[str, Any], dict[str, str]]:
    gate_path = gate_path.resolve()
    root = root.resolve()
    if not gate_path.is_relative_to(root):
        raise GraphMaterializationError("normative_gate must be inside the project root")
    gate = _read_run(gate_path)
    gate_sha256 = _sha256(gate_path)
    run_path = gate_path.parent / "run.json"
    gate_run = _read_run(run_path)
    catalog_sha256 = gate.get("catalog_sha256")
    if (
        gate.get("status") != "READY"
        or gate.get("snapshot_cutoff") != snapshot_cutoff
        or not isinstance(catalog_sha256, str)
        or len(catalog_sha256) != 64
        or gate_run.get("status") != "SUCCEEDED"
        or gate_run.get("snapshot_cutoff") != snapshot_cutoff
        or gate_run.get("catalog_sha256") != catalog_sha256
        or gate_run.get("normative_gate_sha256") != gate_sha256
        or gate_run.get("input_hashes") != gate.get("input_hashes")
    ):
        raise GraphMaterializationError("normative_gate is not a valid READY certificate")
    application = gate.get("review_decision_application")
    if (
        not isinstance(application, dict)
        or application.get("status") != "APPLIED"
        or type(application.get("applied_cases")) is not int
        or application["applied_cases"] < 0
        or not isinstance(application.get("by_case_type"), dict)
    ):
        raise GraphMaterializationError("normative_gate review decision application is missing")
    expected_hashes = gate.get("input_hashes")
    if not isinstance(expected_hashes, dict) or not expected_hashes:
        raise GraphMaterializationError("normative_gate input_hashes are missing")
    hashes = {}
    for relative_path, expected in expected_hashes.items():
        source_path = Path(relative_path)
        source_path = (source_path if source_path.is_absolute() else root / source_path).resolve()
        if (
            not source_path.is_relative_to(root)
            or not source_path.is_file()
            or not isinstance(expected, str)
            or _sha256(source_path) != expected
        ):
            raise GraphMaterializationError(f"normative_gate input hash mismatch: {relative_path}")
        hashes[source_path.relative_to(root).as_posix()] = expected
    hashes[gate_path.relative_to(root).as_posix()] = gate_sha256
    hashes[run_path.relative_to(root).as_posix()] = _sha256(run_path)
    return gate, hashes


def _stable_id(*parts: object) -> str:
    payload = json.dumps(parts, ensure_ascii=False, separators=(",", ":"), sort_keys=True)
    return f"edge:{hashlib.sha256(payload.encode()).hexdigest()}"


def _status(value: object) -> str | None:
    if not isinstance(value, str):
        return None
    if value in _STATUS_VALUES:
        return value
    upper = value.upper()
    if "CONFLICT" in upper:
        return "CONFLICT"
    if "UNKNOWN" in upper or "UNRESOLVED" in upper:
        return "UNKNOWN"
    if "REJECT" in upper or "FALSE_POSITIVE" in upper:
        return "REJECTED"
    if "VERIFIED" in upper:
        return "VERIFIED"
    return "CANDIDATE"


def _is_verified(value: object) -> bool:
    return _status(value) == "VERIFIED"


def _add_node(
    nodes: dict[tuple[str, str], dict[str, Any]],
    node: dict[str, Any],
    *,
    snapshot_id: str,
) -> None:
    entity_type = node.get("entity_type")
    entity_id = node.get("entity_id")
    if entity_type not in _NODE_TYPES or not isinstance(entity_id, str):
        return
    node = dict(node)
    node["snapshot_id"] = snapshot_id
    node[_NODE_ID_FIELDS[entity_type]] = entity_id
    key = (entity_type, entity_id)
    existing = nodes.get(key)
    if existing is None:
        nodes[key] = node
        return
    for key_name, value in node.items():
        if existing.get(key_name) is None and value is not None:
            existing[key_name] = value


def _node(
    entity_type: str,
    entity_id: object,
    *,
    snapshot_id: str,
    verification_status: str | None = None,
    **properties: Any,
) -> dict[str, Any] | None:
    if entity_type not in _NODE_TYPES or not isinstance(entity_id, str):
        return None
    row = {
        "entity_type": entity_type,
        "entity_id": entity_id,
        "snapshot_id": snapshot_id,
        **properties,
    }
    if verification_status is not None:
        row["verification_status"] = verification_status
    row[_NODE_ID_FIELDS[entity_type]] = entity_id
    return row


def _artifact_node(row: dict[str, Any], snapshot_id: str) -> dict[str, Any] | None:
    artifact_id = row.get("artifact_id")
    if not isinstance(artifact_id, str):
        return None
    sha256 = row.get("sha256") or row.get("artifact_sha256")
    return _node(
        "SOURCE_ARTIFACT",
        artifact_id,
        snapshot_id=snapshot_id,
        source_id=row.get("source_id") or row.get("source"),
        source_url=row.get("source_url"),
        retrieved_at=row.get("retrieved_at"),
        media_type=row.get("media_type"),
        sha256=sha256,
        artifact_locator=row.get("artifact_locator") or row.get("locator"),
    )


def _build_nodes(
    input_root: Path,
    snapshot_cutoff: str,
    snapshot_id: str,
    artifact_records: dict[str, dict[str, Any]] | None = None,
) -> dict[tuple[str, str], dict[str, Any]]:
    identity_dir = input_root / "identity"
    reconstruction_dir = input_root / "reconstruction"
    promotion_dir = input_root / "promotion"
    nodes: dict[tuple[str, str], dict[str, Any]] = {}
    for row in (artifact_records or {}).values():
        artifact = _artifact_node(row, snapshot_id)
        if artifact:
            _add_node(nodes, artifact, snapshot_id=snapshot_id)

    identity_documents = _read_jsonl(identity_dir / "documents.jsonl", required=True)
    for row in identity_documents:
        doc_artifact_id = row.get("artifact_id")
        manifest_row = (
            (artifact_records or {}).get(doc_artifact_id, {})
            if isinstance(doc_artifact_id, str)
            else {}
        )
        artifact = _artifact_node({**manifest_row, **row}, snapshot_id)
        if artifact:
            _add_node(nodes, artifact, snapshot_id=snapshot_id)
        document = _node(
            "DOCUMENT",
            row.get("document_id"),
            snapshot_id=snapshot_id,
            verification_status=_status(
                row.get("verification_status") or row.get("identity_status")
            ),
            official_number=row.get("number_normalized"),
            title=row.get("title"),
            document_type=row.get("type_raw"),
            issuer=row.get("issuer_name_raw"),
            issue_date=row.get("issue_date"),
            publication_date=row.get("publication_date"),
            jurisdiction=row.get("jurisdiction") or "VN",
            language=row.get("language") or "vi",
            canonical_artifact_id=row.get("artifact_id"),
        )
        if document:
            _add_node(nodes, document, snapshot_id=snapshot_id)

    for row in _read_jsonl(reconstruction_dir / "provision_identities.jsonl", required=True):
        provision = _node(
            "PROVISION_IDENTITY",
            row.get("provision_id"),
            snapshot_id=snapshot_id,
            verification_status=_status(
                row.get("verification_status") or row.get("identity_status")
            ),
            document_id=row.get("document_id"),
            structural_type=row.get("structural_type") or row.get("node_type"),
            label=row.get("label") or row.get("label_raw"),
            parent_id=row.get("parent_id"),
            path=row.get("path") or row.get("path_raw"),
            display_order=row.get("display_order"),
        )
        if provision:
            _add_node(nodes, provision, snapshot_id=snapshot_id)

    source_versions = {
        row.get("version_id"): row
        for row in _read_jsonl(reconstruction_dir / "provision_versions.jsonl")
        if isinstance(row.get("version_id"), str)
    }
    for row in _read_jsonl(promotion_dir / "normative_provision_versions.jsonl", required=True):
        source = source_versions.get(row.get("version_id"), {})
        evidence = row.get("evidence") if isinstance(row.get("evidence"), list) else []
        first_evidence = evidence[0] if evidence and isinstance(evidence[0], dict) else {}
        version = _node(
            "PROVISION_VERSION",
            row.get("version_id"),
            snapshot_id=snapshot_id,
            verification_status=_status(row.get("verification_status")),
            provision_id=row.get("provision_id"),
            content_origin=(
                "DIRECT_SOURCE"
                if str(row.get("version_kind", "")).startswith("DIRECT_SOURCE")
                else "RECONSTRUCTED"
            ),
            text_raw=row.get("text_raw") or source.get("text_raw"),
            text_normalized=row.get("text_normalized") or source.get("text_normalized"),
            content_hash=row.get("content_hash") or source.get("content_hash"),
            version_kind=row.get("version_kind"),
            normative_graph_eligible=bool(row.get("normative_transition_eligible")),
            artifact_id=first_evidence.get("artifact_id") or source.get("artifact_id"),
            artifact_locator=first_evidence.get("artifact_locator")
            or source.get("artifact_locator"),
            source_span_start=first_evidence.get("source_span_start"),
            source_span_end=first_evidence.get("source_span_end"),
            source_span_text=first_evidence.get("source_span_text"),
            source_content_hash=first_evidence.get("source_content_sha256"),
        )
        if version:
            _add_node(nodes, version, snapshot_id=snapshot_id)

    for row in _read_jsonl(promotion_dir / "normative_legislative_actions.jsonl", required=True):
        action = _node(
            "LEGISLATIVE_ACTION",
            row.get("action_id"),
            snapshot_id=snapshot_id,
            verification_status=_status(row.get("verification_status")),
            action_type=row.get("action_type"),
            target_entity_type=row.get("target_entity_type"),
            target_entity_id=row.get("target_entity_id"),
            effective_date=row.get("effective_date"),
            effective_date_bound_state=row.get("effective_date_bound_state"),
            creates_version_id=row.get("creates_version_id"),
            ends_version_id=row.get("ends_version_id"),
            artifact_id=row.get("artifact_id"),
            artifact_locator=row.get("artifact_locator"),
            source_span_start=row.get("source_span_start"),
            source_span_end=row.get("source_span_end"),
            source_span_text=row.get("source_span_text"),
            source_content_hash=row.get("source_content_hash") or row.get("source_content_sha256"),
            normative_graph_eligible=bool(row.get("normative_graph_eligible")),
        )
        if action:
            _add_node(nodes, action, snapshot_id=snapshot_id)
    return nodes


def _row_span(row: dict[str, Any]) -> tuple[int | None, int | None, str | None, str | None]:
    start = row.get("source_span_start", row.get("normalized_text_span_start"))
    end = row.get("source_span_end", row.get("normalized_text_span_end"))
    return start, end, row.get("source_span_text"), row.get("source_content_hash")


def _relation_source_verified(row: dict[str, Any]) -> bool:
    status = row.get("source_verification_status") or row.get("verification_status")
    if _is_verified(status):
        return True
    return (
        isinstance(status, str)
        and status.startswith("SOURCE_SPAN_VERIFIED")
        and row.get("temporal_verification_status") == "VERIFIED_SOURCE_VERSION_INTERVAL"
    )


def _eligible(row: dict[str, Any], *, input_ready: bool, relation: bool = False) -> bool:
    if not input_ready or row.get("normative_graph_eligible") is not True:
        return False
    if not (
        _relation_source_verified(row) if relation else _is_verified(row.get("verification_status"))
    ):
        return False
    if row.get("source_version_binding_status") == "UNRESOLVED":
        return False
    if row.get("start_bound_state") in {"UNKNOWN", "CONFLICT"}:
        return False
    if row.get("end_bound_state") in {"UNKNOWN", "CONFLICT"}:
        return False
    if relation:
        start, end, _, _ = _row_span(row)
        if not isinstance(start, int) or not isinstance(end, int) or start >= end:
            return False
    return True


def _edge(
    edge_type: str,
    source_type: object,
    source_id: object,
    target_type: object,
    target_id: object,
    *,
    snapshot_id: str,
    raw: dict[str, Any] | None = None,
    normative: bool = True,
) -> dict[str, Any] | None:
    if (
        edge_type not in _EDGE_TYPES
        or not isinstance(source_type, str)
        or source_type not in _NODE_TYPES
        or not isinstance(target_type, str)
        or target_type not in _NODE_TYPES
        or not isinstance(source_id, str)
        or not isinstance(target_id, str)
    ):
        return None
    raw = raw or {}
    start, end, text, content_hash = _row_span(raw)
    source_binding = raw.get("source_version_binding_status")
    if source_binding is None:
        source_binding = "NOT_APPLICABLE" if source_type != "PROVISION_VERSION" else "BOUND"
    return {
        "edge_id": _stable_id(
            edge_type, source_type, source_id, target_type, target_id, raw.get("relation_id")
        ),
        "edge_type": edge_type,
        "source_entity_type": source_type,
        "source_entity_id": source_id,
        "target_entity_type": target_type,
        "target_entity_id": target_id,
        "source_version_id": raw.get("source_version_id")
        or (source_id if source_type == "PROVISION_VERSION" else None),
        "source_version_binding_status": source_binding,
        "valid_from": raw.get("valid_from") or raw.get("effective_date"),
        "valid_to": raw.get("valid_to"),
        "start_bound_state": raw.get("start_bound_state", "NOT_APPLICABLE"),
        "end_bound_state": raw.get("end_bound_state", "NOT_APPLICABLE"),
        "verification_status": "VERIFIED" if normative else _status(raw.get("verification_status")),
        "normative_graph_eligible": normative,
        "artifact_id": raw.get("artifact_id"),
        "artifact_locator": raw.get("artifact_locator"),
        "source_span_start": start,
        "source_span_end": end,
        "source_span_text": text,
        "source_content_hash": content_hash,
        "snapshot_id": snapshot_id,
    }


def _append_edge(
    edges: list[dict[str, Any]],
    ledger: list[dict[str, Any]],
    nodes: dict[tuple[str, str], dict[str, Any]],
    edge: dict[str, Any] | None,
    *,
    reason: str,
    input_ready: bool,
    raw: dict[str, Any] | None = None,
    relation: bool = False,
) -> None:
    if edge is None:
        ledger.append({"reason": "INVALID_EDGE_SHAPE", "record": raw or {}})
        return
    source_key = (edge["source_entity_type"], edge["source_entity_id"])
    target_key = (edge["target_entity_type"], edge["target_entity_id"])
    if source_key not in nodes or target_key not in nodes:
        ledger.append({"reason": "MISSING_ENDPOINT", "edge": edge})
        return
    if edge["edge_type"] == "ASSERTED_BY":
        artifact = nodes[target_key]
        required = ("source_id", "source_url", "retrieved_at", "media_type", "sha256")
        if any(artifact.get(field) is None for field in required):
            ledger.append({"reason": "SOURCE_ARTIFACT_INCOMPLETE", "edge": edge})
            return
        provenance = ("artifact_id", "artifact_locator", "source_span_start", "source_span_end")
        if (
            any(edge.get(field) is None for field in provenance)
            or edge.get("source_content_hash") is None
        ):
            ledger.append({"reason": "ASSERTED_BY_MISSING_PROVENANCE", "edge": edge})
            return
    if edge["edge_type"] in _PROVENANCE_EDGE_TYPES:
        provenance = (
            "artifact_id",
            "artifact_locator",
            "source_span_start",
            "source_span_end",
            "source_span_text",
            "source_content_hash",
        )
        if any(edge.get(field) is None for field in provenance):
            ledger.append({"reason": "EDGE_MISSING_PROVENANCE", "edge": edge})
            return
    eligible = input_ready and _eligible(raw or edge, input_ready=input_ready, relation=relation)
    if not eligible:
        ledger.append({"reason": reason, "edge": edge})
        return
    edges.append(edge)


def _build_edges(
    input_root: Path,
    snapshot_cutoff: str,
    snapshot_id: str,
    nodes: dict[tuple[str, str], dict[str, Any]],
    *,
    input_ready: bool,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    relation_dir = input_root / "relation_intervals"
    edges: list[dict[str, Any]] = []
    ledger: list[dict[str, Any]] = []

    for node in nodes.values():
        if node["entity_type"] == "PROVISION_IDENTITY":
            document_id = node.get("document_id")
            if isinstance(document_id, str):
                _append_edge(
                    edges,
                    ledger,
                    nodes,
                    _edge(
                        "CONTAINS",
                        "DOCUMENT",
                        document_id,
                        "PROVISION_IDENTITY",
                        node["entity_id"],
                        snapshot_id=snapshot_id,
                        raw={
                            "normative_graph_eligible": True,
                            "verification_status": node.get("verification_status"),
                        },
                    ),
                    reason="NODE_NOT_VERIFIED",
                    input_ready=input_ready,
                )
            parent_id = node.get("parent_id")
            if isinstance(parent_id, str):
                _append_edge(
                    edges,
                    ledger,
                    nodes,
                    _edge(
                        "STRUCTURAL_PARENT",
                        "PROVISION_IDENTITY",
                        node["entity_id"],
                        "PROVISION_IDENTITY",
                        parent_id,
                        snapshot_id=snapshot_id,
                        raw={
                            "normative_graph_eligible": True,
                            "verification_status": node.get("verification_status"),
                        },
                    ),
                    reason="NODE_NOT_VERIFIED",
                    input_ready=input_ready,
                )
        elif node["entity_type"] == "PROVISION_VERSION":
            provision_id = node.get("provision_id")
            if isinstance(provision_id, str):
                _append_edge(
                    edges,
                    ledger,
                    nodes,
                    _edge(
                        "HAS_VERSION",
                        "PROVISION_IDENTITY",
                        provision_id,
                        "PROVISION_VERSION",
                        node["entity_id"],
                        snapshot_id=snapshot_id,
                        raw={
                            "normative_graph_eligible": node.get("normative_graph_eligible"),
                            "verification_status": node.get("verification_status"),
                        },
                    ),
                    reason="NODE_NOT_VERIFIED",
                    input_ready=input_ready,
                )
            artifact_id = node.get("artifact_id")
            if isinstance(artifact_id, str):
                _append_edge(
                    edges,
                    ledger,
                    nodes,
                    _edge(
                        "ASSERTED_BY",
                        "PROVISION_VERSION",
                        node["entity_id"],
                        "SOURCE_ARTIFACT",
                        artifact_id,
                        snapshot_id=snapshot_id,
                        raw={
                            "normative_graph_eligible": node.get("normative_graph_eligible"),
                            "verification_status": node.get("verification_status"),
                            "source_version_binding_status": "BOUND",
                            "artifact_id": node.get("artifact_id"),
                            "artifact_locator": node.get("artifact_locator"),
                            "source_span_start": node.get("source_span_start"),
                            "source_span_end": node.get("source_span_end"),
                            "source_span_text": node.get("source_span_text"),
                            "source_content_hash": node.get("source_content_hash"),
                        },
                    ),
                    reason="NODE_NOT_VERIFIED",
                    input_ready=input_ready,
                )

    for node in nodes.values():
        if node["entity_type"] != "LEGISLATIVE_ACTION":
            continue
        action_raw = dict(node)
        action_raw["normative_graph_eligible"] = node.get("normative_graph_eligible")
        action_raw["effective_date"] = node.get("effective_date")
        action_raw["start_bound_state"] = node.get("effective_date_bound_state", "UNKNOWN")
        action_raw["verification_status"] = node.get("verification_status")
        action_raw["source_span_start"] = node.get("source_span_start")
        action_raw["source_span_end"] = node.get("source_span_end")
        action_raw["source_span_text"] = node.get("source_span_text")
        action_raw["artifact_locator"] = node.get("artifact_locator")
        target_type = node.get("target_entity_type")
        target_id = node.get("target_entity_id")
        if isinstance(target_type, str) and isinstance(target_id, str):
            _append_edge(
                edges,
                ledger,
                nodes,
                _edge(
                    "AFFECTS",
                    "LEGISLATIVE_ACTION",
                    node["entity_id"],
                    target_type,
                    target_id,
                    snapshot_id=snapshot_id,
                    raw=action_raw,
                ),
                reason="ACTION_NOT_VERIFIED",
                input_ready=input_ready,
            )
        else:
            ledger.append({"reason": "ACTION_ENDPOINT_UNRESOLVED", "record": node})
        creates_id = node.get("creates_version_id")
        if isinstance(creates_id, str):
            _append_edge(
                edges,
                ledger,
                nodes,
                _edge(
                    "CREATES_VERSION",
                    "LEGISLATIVE_ACTION",
                    node["entity_id"],
                    "PROVISION_VERSION",
                    creates_id,
                    snapshot_id=snapshot_id,
                    raw=action_raw,
                ),
                reason="ACTION_NOT_VERIFIED",
                input_ready=input_ready,
            )
        ends_id = node.get("ends_version_id")
        if isinstance(ends_id, str):
            _append_edge(
                edges,
                ledger,
                nodes,
                _edge(
                    "ENDS_VERSION",
                    "LEGISLATIVE_ACTION",
                    node["entity_id"],
                    "PROVISION_VERSION",
                    ends_id,
                    snapshot_id=snapshot_id,
                    raw=action_raw,
                ),
                reason="ACTION_NOT_VERIFIED",
                input_ready=input_ready,
            )
        artifact_id = node.get("artifact_id")
        if isinstance(artifact_id, str):
            _append_edge(
                edges,
                ledger,
                nodes,
                _edge(
                    "ASSERTED_BY",
                    "LEGISLATIVE_ACTION",
                    node["entity_id"],
                    "SOURCE_ARTIFACT",
                    artifact_id,
                    snapshot_id=snapshot_id,
                    raw=action_raw,
                ),
                reason="ACTION_NOT_VERIFIED",
                input_ready=input_ready,
            )

    for row in _read_jsonl(relation_dir / "normative_domain_relations.jsonl", required=True):
        raw_type = row.get("relation_type")
        edge_type = _RELATION_TYPES.get(raw_type) if isinstance(raw_type, str) else None
        if raw_type in _ACTION_RELATION_TYPES:
            ledger.append({"reason": "ACTION_RELATION_REQUIRES_ACTION_NODE", "record": row})
            continue
        if edge_type is None:
            ledger.append({"reason": "UNSUPPORTED_RELATION_TYPE", "record": row})
            continue
        _append_edge(
            edges,
            ledger,
            nodes,
            _edge(
                edge_type,
                row.get("source_entity_type"),
                row.get("source_entity_id"),
                row.get("target_entity_type"),
                row.get("target_entity_id"),
                snapshot_id=snapshot_id,
                raw=row,
            ),
            reason="NOT_NORMATIVE_ELIGIBLE",
            input_ready=input_ready,
            raw=row,
            relation=True,
        )
    return edges, ledger


def validate_graph(
    nodes: list[dict[str, Any]],
    edges: list[dict[str, Any]],
    snapshot_id: str,
    *,
    graph_role: str = "NORMATIVE",
) -> None:
    node_keys = {(row.get("entity_type"), row.get("entity_id")) for row in nodes}
    if len(node_keys) != len(nodes):
        raise GraphMaterializationError("duplicate graph node")
    for node in nodes:
        if node.get("entity_type") not in _NODE_TYPES:
            raise GraphMaterializationError("unsupported graph node type")
        if not isinstance(node.get("entity_id"), str) or node.get("snapshot_id") != snapshot_id:
            raise GraphMaterializationError("invalid graph node identity")
    edge_ids = [row.get("edge_id") for row in edges]
    if any(not isinstance(edge_id, str) for edge_id in edge_ids) or len(set(edge_ids)) != len(
        edge_ids
    ):
        raise GraphMaterializationError("duplicate or missing graph edge_id")
    additions = [
        edge for edge in edges if edge.get("verification_basis") == "VERIFIED_ADDITION_ACTION"
    ]
    if graph_role == "CONTENT_QUERY_SCOPED" and additions:
        from labor_law_rag.retrieval.graph import _added_structural_proof_ok

        by_node = {(row["entity_type"], row["entity_id"]): row for row in nodes}
        by_edge = {row["edge_id"]: row for row in edges}
        if any(not _added_structural_proof_ok(edge, by_node, by_edge) for edge in additions):
            raise GraphMaterializationError("content addition edge lacks verified Action binding")
    for edge in edges:
        if edge.get("snapshot_id") != snapshot_id:
            raise GraphMaterializationError("graph edge snapshot mismatch")
        if edge.get("edge_type") not in _EDGE_TYPES:
            raise GraphMaterializationError("unsupported graph edge type")
        source_key = (edge.get("source_entity_type"), edge.get("source_entity_id"))
        target_key = (edge.get("target_entity_type"), edge.get("target_entity_id"))
        if source_key not in node_keys or target_key not in node_keys:
            raise GraphMaterializationError("graph edge endpoint missing")
        if graph_role == "CONTENT_QUERY_SCOPED":
            if edge.get("normative_graph_eligible") is not False:
                raise GraphMaterializationError(
                    "content graph edge cannot claim normative eligibility"
                )
        elif edge.get("normative_graph_eligible") is not True:
            raise GraphMaterializationError("non-normative edge in graph snapshot")
        structural_edge = edge.get("edge_type") in {
            "CONTAINS",
            "STRUCTURAL_PARENT",
            "HAS_VERSION",
        }
        if graph_role == "CONTENT_QUERY_SCOPED" and structural_edge:
            if edge.get("verification_status") != "SOURCE_BOUND_STRUCTURAL" or edge.get(
                "verification_basis"
            ) not in {"SOURCE_BOUND_STRUCTURE", "VERIFIED_ADDITION_ACTION"}:
                raise GraphMaterializationError("content structural edge lacks source-bound status")
        elif edge.get("verification_status") != "VERIFIED":
            raise GraphMaterializationError("unverified edge in graph snapshot")
        if edge.get("start_bound_state") in {"UNKNOWN", "CONFLICT"}:
            raise GraphMaterializationError("unknown graph edge start bound")
        if edge.get("end_bound_state") in {"UNKNOWN", "CONFLICT"}:
            raise GraphMaterializationError("unknown graph edge end bound")
        if edge.get("source_version_binding_status") == "BOUND" and not isinstance(
            edge.get("source_version_id"), str
        ):
            raise GraphMaterializationError("bound graph edge missing source version")
        if edge.get("edge_type") == "ASSERTED_BY":
            if graph_role == "CONTENT_QUERY_SCOPED":
                if not isinstance(edge.get("source_content_verification"), dict):
                    raise GraphMaterializationError("ASSERTED_BY missing source content proof")
            else:
                required = (
                    "artifact_id",
                    "artifact_locator",
                    "source_span_start",
                    "source_span_end",
                )
                if (
                    any(edge.get(field) is None for field in required)
                    or edge.get("source_content_hash") is None
                ):
                    raise GraphMaterializationError("ASSERTED_BY missing provenance")
        if edge.get("edge_type") in _PROVENANCE_EDGE_TYPES:
            required = (
                "artifact_id",
                "artifact_locator",
                "source_span_start",
                "source_span_end",
                "source_span_text",
                "source_content_hash",
            )
            if any(edge.get(field) is None for field in required):
                if graph_role != "CONTENT_QUERY_SCOPED":
                    raise GraphMaterializationError("normative edge missing provenance")
                raise GraphMaterializationError("content edge missing verified source span")
        if (
            graph_role == "CONTENT_QUERY_SCOPED"
            and edge.get("edge_type")
            in {
                "CONTAINS",
                "STRUCTURAL_PARENT",
                "HAS_VERSION",
            }
            and not isinstance(edge.get("source_structure_binding"), dict)
        ):
            raise GraphMaterializationError("content structural edge lacks source binding")
        start = edge.get("source_span_start")
        end = edge.get("source_span_end")
        if (start is None) != (end is None) or (start is not None and (start < 0 or start >= end)):
            raise GraphMaterializationError("invalid graph source span")


def _jsonl_bytes(rows: Iterable[dict[str, Any]]) -> bytes:
    return "".join(
        json.dumps(row, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n"
        for row in rows
    ).encode("utf-8")


def _atomic_write(path: Path, content: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as file:
        file.write(content)
        file.flush()
        os.fsync(file.fileno())
        temporary_path = Path(file.name)
    temporary_path.replace(path)


def _adjacency(edges: list[dict[str, Any]], side: str) -> list[dict[str, Any]]:
    grouped: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    for edge in edges:
        if side == "source":
            key = (edge["source_entity_type"], edge["source_entity_id"])
            other = {
                "edge_id": edge["edge_id"],
                "edge_type": edge["edge_type"],
                "target_entity_type": edge["target_entity_type"],
                "target_entity_id": edge["target_entity_id"],
            }
        else:
            key = (edge["target_entity_type"], edge["target_entity_id"])
            other = {
                "edge_id": edge["edge_id"],
                "edge_type": edge["edge_type"],
                "source_entity_type": edge["source_entity_type"],
                "source_entity_id": edge["source_entity_id"],
            }
        if edge.get("demo_only") is True:
            other["demo_only"] = True
        grouped[key].append(other)
    rows = []
    for (entity_type, entity_id), values in sorted(grouped.items()):
        row = {
            "entity_type": entity_type,
            "entity_id": entity_id,
            "edges": sorted(values, key=lambda row: row["edge_id"]),
        }
        if any(edge.get("demo_only") is True for edge in values):
            row["demo_only"] = True
        rows.append(row)
    return rows


def _record_stage_lineage(
    stage_dir: Path,
    snapshot_cutoff: str,
    input_hashes: dict[str, str],
) -> dict[str, Any]:
    """Kiểm tra manifest một stage và giữ mọi output đã băm trong lineage graph."""
    stage_dir = stage_dir.resolve()
    run_path = stage_dir / "run.json"
    run = _read_run(run_path)
    if run.get("status") != "SUCCEEDED" or run.get("snapshot_cutoff") != snapshot_cutoff:
        raise GraphMaterializationError(f"stage lineage mismatch: {stage_dir}")
    input_hashes[str(run_path)] = _sha256(run_path)
    outputs = run.get("output_sha256")
    if not isinstance(outputs, dict) or not outputs:
        raise GraphMaterializationError(f"stage output hashes missing: {stage_dir}")
    for name, digest in outputs.items():
        path = stage_dir / name
        if (
            not isinstance(name, str)
            or Path(name).name != name
            or not isinstance(digest, str)
            or not path.is_file()
            or _sha256(path) != digest
        ):
            raise GraphMaterializationError(f"stage output checksum mismatch: {path}")
        input_hashes[str(path.resolve())] = digest
    return run


def _content_edge(
    edge_type: str,
    source_type: str,
    source_id: str,
    target_type: str,
    target_id: str,
    *,
    snapshot_id: str,
    source_version_id: str | None = None,
    source_version_binding_status: str = "NOT_APPLICABLE",
    source_structure_binding: dict[str, Any] | None = None,
    source_content_verification: dict[str, Any] | None = None,
    artifact_id: str | None = None,
    artifact_locator: str | None = None,
    source_span_start: int | None = None,
    source_span_end: int | None = None,
    source_span_text: str | None = None,
    source_content_hash: str | None = None,
    valid_from: str | None = None,
    valid_to: str | None = None,
    start_bound_state: str = "NOT_APPLICABLE",
    end_bound_state: str = "NOT_APPLICABLE",
    verification_status: str = "VERIFIED",
    **properties: Any,
) -> dict[str, Any]:
    edge = {
        "edge_id": _stable_id(
            edge_type,
            source_type,
            source_id,
            target_type,
            target_id,
            properties.get("relation_id"),
        ),
        "edge_type": edge_type,
        "source_entity_type": source_type,
        "source_entity_id": source_id,
        "target_entity_type": target_type,
        "target_entity_id": target_id,
        "source_version_id": source_version_id
        or (source_id if source_type == "PROVISION_VERSION" else None),
        "source_version_binding_status": source_version_binding_status,
        "valid_from": valid_from,
        "valid_to": valid_to,
        "start_bound_state": start_bound_state,
        "end_bound_state": end_bound_state,
        "verification_status": verification_status,
        "normative_graph_eligible": False,
        "artifact_id": artifact_id,
        "artifact_locator": artifact_locator,
        "source_span_start": source_span_start,
        "source_span_end": source_span_end,
        "source_span_text": source_span_text,
        "source_content_hash": source_content_hash,
        "source_structure_binding": source_structure_binding,
        "source_content_verification": source_content_verification,
        "snapshot_id": snapshot_id,
    }
    edge.update(properties)
    return edge


def _locator_in_proof(locator: object, proof: dict) -> bool:
    """Chỉ nhận locator cùng namespace và thuộc tập phần tử nguồn đã xác minh."""
    if locator == proof.get("source_locator"):
        return isinstance(locator, str)
    if not isinstance(locator, str):
        return False
    match = re.fullmatch(r"(.*\.html_elements)\[(\d+)\]", locator)
    primary = re.fullmatch(r"(.*\.html_elements)\[(\d+)\]", proof.get("source_locator") or "")
    return bool(
        match
        and primary
        and match[1] == primary[1]
        and int(match[2]) in (proof.get("source_element_indexes") or [])
    )


def _bind_action_version_span(action: dict, version: dict, source: dict | None) -> dict | None:
    """Đổi offset direct_content sang version ghép bằng đoạn nguồn đầy đủ, duy nhất."""
    from labor_law_rag.parsing.source_text import SourceTextError, project_source_segments

    if action.get("source_content_hash") in {None, version.get("content_hash")}:
        return action
    if not isinstance(source, dict) or source.get("artifact_id") != action.get("artifact_id"):
        return None
    direct = source.get("direct_content")
    text = version.get("text_raw") or version.get("text_normalized")
    start, end = action.get("source_span_start"), action.get("source_span_end")
    if (
        not isinstance(direct, str)
        or not isinstance(text, str)
        or hashlib.sha256(direct.encode()).hexdigest() != action.get("source_content_hash")
        or source.get("direct_content_sha256") != action.get("source_content_hash")
        or type(start) is not int
        or type(end) is not int
        or not 0 <= start < end <= len(direct)
        or direct[start:end] != action.get("source_span_text")
    ):
        return None
    try:
        projected = project_source_segments(source, start, end)
    except SourceTextError:
        return None
    if (
        not projected
        or projected != action.get("source_span_segments")
        or projected[0]["locator"] != action.get("artifact_locator")
    ):
        return None
    covered = [
        s for s in source["direct_content_segments"] if s["start"] < end and s["end"] > start
    ]
    left, right = covered[0]["start"], covered[-1]["end"]
    fragment = direct[left:right]
    offset = text.find(fragment)
    if offset < 0 or text.find(fragment, offset + 1) >= 0:
        return None
    return action | {
        "source_span_start": offset + start - left,
        "source_span_end": offset + end - left,
        "source_content_hash": version.get("content_hash"),
        "source_action_span_binding": {
            key: action.get(key)
            for key in (
                "source_content_hash",
                "source_span_start",
                "source_span_end",
                "source_span_segments",
            )
        },
    }


def _content_action_edges(
    actions: list[dict],
    versions: dict[str, dict],
    nodes: dict[tuple[str, str], dict],
    artifacts: dict[str, dict],
    snapshot_id: str,
    *,
    source_nodes: dict[str, dict] | None = None,
) -> tuple[list[dict], list[dict]]:
    """Dựng path Action từ transition đã xác minh; không nâng candidate hoặc UNKNOWN."""
    from labor_law_rag.temporal.eligibility import _verified_provenance, _verified_version_content

    by_provision: dict[str, list[dict]] = {}
    for version in versions.values():
        prov_id = version.get("provision_id")
        if isinstance(prov_id, str):
            by_provision.setdefault(prov_id, []).append(version)
    edges: dict[str, dict] = {}
    ledger: list[dict] = []
    for action in actions:
        action_id = action.get("action_id")
        try:
            effective_date = date.fromisoformat(action.get("effective_date") or "")
        except (ValueError, TypeError):
            effective_date = None
        if (
            action.get("verification_status") not in {"VERIFIED", "VERIFIED_LEGISLATIVE_TRANSITION"}
            or action.get("normative_graph_eligible") is not True
            or action.get("effective_date_bound_state") != "KNOWN"
            or effective_date is None
            or effective_date.isoformat() != action.get("effective_date")
            or action.get("action_type")
            not in {"ADD", "AMEND", "REPLACE", "REPEAL", "SUSPEND", "RESUME", "CORRECT"}
        ):
            ledger.append({"reason": "ACTION_SOURCE_OR_TIME_PROOF_MISSING", "action_id": action_id})
            continue
        candidates = []
        asserted_prov_id = action.get("asserted_by_provision_id")
        action_artifact_id = action.get("artifact_id")
        for version in (
            by_provision.get(asserted_prov_id, []) if isinstance(asserted_prov_id, str) else []
        ):
            bound_action = _bind_action_version_span(
                action,
                version,
                (source_nodes or {}).get(asserted_prov_id)
                if isinstance(asserted_prov_id, str)
                else None,
            )
            if bound_action is None:
                continue
            proof = version.get("source_content_verification")
            if not isinstance(proof, dict):
                continue
            if proof.get("artifact_id") != action_artifact_id or not _locator_in_proof(
                action.get("artifact_locator"), proof
            ):
                continue
            provenance = {
                "artifact_id": proof.get("artifact_id"),
                "artifact_sha256": proof.get("artifact_sha256"),
                "source_locator": proof.get("source_locator"),
                "source_content_hash": proof.get("source_content_sha256"),
            }
            text = version.get("text_raw") or version.get("text_normalized") or ""
            unit = {
                "verification_status": version.get("verification_status"),
                "text_raw": text,
                "provenance": provenance,
                "source_content_verification": proof,
            }
            start, end = bound_action.get("source_span_start"), bound_action.get("source_span_end")
            if (
                not _verified_version_content(unit)
                or not _verified_provenance(unit)
                or proof.get("status") != "SOURCE_CONTENT_VERIFIED"
                or proof.get("version_content_sha256") != hashlib.sha256(text.encode()).hexdigest()
                or proof.get("artifact_sha256")
                != (
                    artifacts.get(action_artifact_id, {})
                    if isinstance(action_artifact_id, str)
                    else {}
                ).get("sha256")
                or type(start) is not int
                or type(end) is not int
                or not 0 <= start < end <= len(text)
                or (
                    bound_action.get("source_span_text") is not None
                    and text[start:end] != bound_action["source_span_text"]
                )
                or (
                    bound_action.get("source_content_hash") is not None
                    and bound_action["source_content_hash"] != proof.get("version_content_sha256")
                )
            ):
                continue
            candidates.append((version, proof, text[start:end], bound_action))
        if len(candidates) != 1:
            ledger.append({"reason": "ACTION_SOURCE_BINDING_UNRESOLVED", "action_id": action_id})
            continue
        version, proof, span, action = candidates[0]
        source_version_id = version["version_id"]
        source_key = ("PROVISION_VERSION", source_version_id)
        if source_key not in nodes:
            source_node = _node(
                "PROVISION_VERSION",
                source_version_id,
                snapshot_id=snapshot_id,
                verification_status=_status(version.get("verification_status")) or "UNKNOWN",
                source_verification_status=version.get("verification_status"),
                normative_graph_eligible=False,
                provision_id=version["provision_id"],
                text_raw=version.get("text_raw") or version.get("text_normalized"),
                content_hash=proof["version_content_sha256"],
                artifact_id=proof["artifact_id"],
                artifact_locator=proof["source_locator"],
                source_content_hash=proof["source_content_sha256"],
                source_content_verification=proof,
                content_origin="SOURCE_CONTEXT",
            )
            if source_node is not None:
                nodes[source_key] = source_node
            assertion = _content_edge(
                "ASSERTED_BY",
                "PROVISION_VERSION",
                source_version_id,
                "SOURCE_ARTIFACT",
                proof["artifact_id"],
                snapshot_id=snapshot_id,
                source_version_binding_status="BOUND",
                source_content_verification=proof,
                artifact_id=proof["artifact_id"],
                artifact_locator=proof["source_locator"],
                source_content_hash=proof["source_content_sha256"],
            )
            edges[assertion["edge_id"]] = assertion
        target = (action.get("target_entity_type"), action.get("target_entity_id"))
        if target[0] not in {"DOCUMENT", "PROVISION_IDENTITY"} or target not in nodes:
            ledger.append({"reason": "ACTION_ENDPOINT_UNRESOLVED", "action_id": action_id})
            continue
        action_node = _node(
            "LEGISLATIVE_ACTION",
            action_id,
            snapshot_id=snapshot_id,
            verification_status="VERIFIED",
            normative_graph_eligible=False,
            **{
                field: action.get(field)
                for field in (
                    "action_type",
                    "source_action_candidate_id",
                    "target_entity_type",
                    "target_entity_id",
                    "asserted_by_provision_id",
                    "effective_date",
                    "effective_date_bound_state",
                    "artifact_id",
                    "artifact_locator",
                )
            },
        )
        if action_node is None or not isinstance(action_id, str):
            ledger.append({"reason": "ACTION_ID_MISSING", "action_id": action_id})
            continue
        # Các dòng transition cùng Action bổ sung endpoint, không ghi đè một cặp version duy nhất.
        key = ("LEGISLATIVE_ACTION", action_id)
        existing = nodes.get(key)
        if existing is not None:
            for field in (
                "action_type",
                "target_entity_type",
                "target_entity_id",
                "effective_date",
                "asserted_by_provision_id",
                "artifact_id",
                "artifact_locator",
            ):
                if existing.get(field) is not None and existing[field] != action.get(field):
                    raise GraphMaterializationError("conflicting action metadata")
        transitions = list((existing or {}).get("version_transitions") or [])
        transition = {
            field: action.get(field) for field in ("creates_version_id", "ends_version_id")
        }
        if transition not in transitions:
            transitions.append(transition)
        action_node["version_transitions"] = transitions
        nodes[key] = action_node
        properties = {
            "source_version_id": source_version_id,
            "source_version_binding_status": "BOUND",
            "source_content_verification": proof,
            "artifact_id": action["artifact_id"],
            "artifact_locator": action["artifact_locator"],
            "source_span_start": action["source_span_start"],
            "source_span_end": action["source_span_end"],
            "source_span_text": span,
            "source_action_span_binding": action.get("source_action_span_binding"),
            "source_content_hash": proof["source_content_sha256"],
            "valid_from": action["effective_date"],
            "start_bound_state": "KNOWN",
            "end_bound_state": "NOT_APPLICABLE",
            "via_action_id": action_id,
            "effective_date": action["effective_date"],
            "effective_date_bound_state": "KNOWN",
        }
        pairs = [
            ("AFFECTS", "LEGISLATIVE_ACTION", action_id, *target),
            (
                "ASSERTED_BY",
                "LEGISLATIVE_ACTION",
                action_id,
                "SOURCE_ARTIFACT",
                action["artifact_id"],
            ),
        ]
        for edge_type, field in (
            ("CREATES_VERSION", "creates_version_id"),
            ("ENDS_VERSION", "ends_version_id"),
        ):
            version_id = action.get(field)
            if not isinstance(version_id, str):
                continue
            endpoint = ("PROVISION_VERSION", version_id)
            if endpoint not in nodes:
                resolved = versions.get(version_id)
                if resolved is not None:
                    text = resolved.get("text_raw") or resolved.get("text_normalized")
                    endpoint_proof = resolved.get("source_content_verification")
                    endpoint_artifact_id = (
                        endpoint_proof.get("artifact_id")
                        if isinstance(endpoint_proof, dict)
                        else None
                    )
                    direct_content = (
                        isinstance(endpoint_proof, dict)
                        and endpoint_proof.get("status") == "SOURCE_CONTENT_VERIFIED"
                        and endpoint_proof.get("version_content_sha256")
                        == resolved.get("content_hash")
                        and isinstance(endpoint_artifact_id, str)
                        and endpoint_proof.get("artifact_sha256")
                        == artifacts.get(endpoint_artifact_id, {}).get("sha256")
                    )
                    transition_content = resolved.get(
                        "verification_status"
                    ) == "VERIFIED_LEGISLATIVE_TRANSITION" and bool(resolved.get("evidence"))
                    if (
                        isinstance(text, str)
                        and (direct_content or transition_content)
                        and hashlib.sha256(text.encode()).hexdigest()
                        == resolved.get("content_hash")
                        and ("PROVISION_IDENTITY", resolved.get("provision_id")) in nodes
                    ):
                        endpoint_node = _node(
                            "PROVISION_VERSION",
                            version_id,
                            snapshot_id=snapshot_id,
                            verification_status="VERIFIED",
                            normative_graph_eligible=False,
                            provision_id=resolved["provision_id"],
                            text_raw=text,
                            content_hash=resolved["content_hash"],
                            evidence=resolved.get("evidence"),
                            source_content_verification=endpoint_proof,
                            source_verification_status=resolved.get("verification_status"),
                            content_origin="RECONSTRUCTED",
                        )
                        if endpoint_node is not None:
                            nodes[endpoint] = endpoint_node
            if endpoint in nodes:
                pairs.append((edge_type, "LEGISLATIVE_ACTION", action_id, *endpoint))
            else:
                ledger.append(
                    {
                        "reason": "ACTION_VERSION_ENDPOINT_UNRESOLVED",
                        "action_id": action_id,
                        "version_id": version_id,
                        "edge_type": edge_type,
                    }
                )
        old, new = action.get("ends_version_id"), action.get("creates_version_id")
        if (
            isinstance(old, str)
            and isinstance(new, str)
            and ("PROVISION_VERSION", old) in nodes
            and ("PROVISION_VERSION", new) in nodes
        ):
            if old == new:
                raise GraphMaterializationError("action cannot succeed itself")
            pairs.append(("VERSION_SUCCESSION", "PROVISION_VERSION", old, "PROVISION_VERSION", new))
        for edge_type, source_type, source_id, target_type, target_id in pairs:
            if (target_type, target_id) not in nodes:
                ledger.append({"reason": "ACTION_ENDPOINT_UNRESOLVED", "action_id": action_id})
                continue
            edge = _content_edge(
                edge_type,
                source_type,
                source_id,
                target_type,
                target_id,
                snapshot_id=snapshot_id,
                **properties,
            )
            # Hai Action khác nhau có thể nối cùng một cặp version.
            edge["edge_id"] = _stable_id(edge["edge_id"], action_id)
            edges[edge["edge_id"]] = edge
    return list(edges.values()), ledger


def _content_added_identity_edges(
    versions: dict[str, dict], nodes: dict, action_edges: list[dict], snapshot_id: str
) -> tuple[list[dict], list[dict]]:
    """Bổ sung identity từ promotion ADD, không giả lập cấu trúc ở raw văn bản đích."""
    from labor_law_rag.retrieval.graph import _added_identity_binding_ok

    by_edge = {row["edge_id"]: row for row in action_edges}
    result, ledger = [], []
    for version_id, version in versions.items():
        provision_id = version.get("provision_id")
        if (
            version.get("version_kind") != "ADDING_SOURCE_NEW_PROVISION"
            or ("PROVISION_VERSION", version_id) not in nodes
            or ("PROVISION_IDENTITY", provision_id) in nodes
        ):
            continue
        creators = [
            row
            for row in action_edges
            if row["edge_type"] == "CREATES_VERSION" and row["target_entity_id"] == version_id
        ]
        anchor = version.get("addition_anchor") or {}
        anchor_nodes = [
            row
            for (kind, _), row in nodes.items()
            if kind == "PROVISION_IDENTITY"
            and row.get("source_node_candidate_id") in anchor.get("source_node_candidate_ids", [])
            and row.get("document_id") == version.get("target_document_id")
        ]
        key = version.get("structure_key") or []
        anchor_node = anchor_nodes[0] if len(anchor_nodes) == 1 else {}
        binding = {
            "creates_edge_id": creators[0]["edge_id"] if len(creators) == 1 else None,
            "version_id": version_id,
            "provision_id": provision_id,
            "document_id": version.get("target_document_id"),
            "structure_key": key,
            "version_content_hash": version.get("content_hash"),
            "version_verification_status": version.get("verification_status"),
            "normative_transition_eligible": version.get("normative_transition_eligible"),
            "addition_anchor": anchor,
            "anchor_provision_id": anchor_node.get("entity_id"),
        }
        leaf = key[-1] if key and isinstance(key[-1], str) else ""
        structural_type, separator, label = leaf.partition(":")
        anchor_path = anchor_node.get("path") or []
        anchor_kind = anchor.get("anchor_kind")
        if anchor_kind == "DOCUMENT":
            path, parent_id = key, None
        elif anchor_kind == "PARENT":
            path, parent_id = (
                anchor_path + ([leaf] if separator else []),
                anchor_node.get("entity_id"),
            )
        else:
            path, parent_id = anchor_path[:-1] + key, anchor_node.get("parent_id")
        identity = _node(
            "PROVISION_IDENTITY",
            provision_id,
            snapshot_id=snapshot_id,
            verification_status="VERIFIED",
            normative_graph_eligible=False,
            document_id=version.get("target_document_id"),
            structural_type=structural_type if separator else None,
            label=label if separator else None,
            path=path,
            parent_id=parent_id,
            identity_basis="VERIFIED_ADDITION_ACTION",
            addition_binding=binding,
        )
        if (
            identity is None
            or not isinstance(provision_id, str)
            or not _added_identity_binding_ok(binding, identity, nodes, by_edge)
        ):
            ledger.append(
                {
                    "reason": "ADDED_IDENTITY_BINDING_UNRESOLVED",
                    "version_id": version_id,
                    "provision_id": provision_id,
                }
            )
            continue
        nodes[("PROVISION_IDENTITY", provision_id)] = identity
        pairs = [
            ("CONTAINS", "DOCUMENT", identity["document_id"], "PROVISION_IDENTITY", provision_id)
        ]
        if identity["parent_id"] is not None:
            pairs.append(
                (
                    "STRUCTURAL_PARENT",
                    "PROVISION_IDENTITY",
                    provision_id,
                    "PROVISION_IDENTITY",
                    identity["parent_id"],
                )
            )
        for kind, source_type, source_id, target_type, target_id in pairs:
            result.append(
                _content_edge(
                    kind,
                    source_type,
                    source_id,
                    target_type,
                    target_id,
                    snapshot_id=snapshot_id,
                    source_structure_binding=binding,
                    verification_status="SOURCE_BOUND_STRUCTURAL",
                    verification_basis="VERIFIED_ADDITION_ACTION",
                )
            )
    return result, ledger


def _content_relation_edges(
    relation_rows: list[dict],
    unit_by_entity: dict[str, dict],
    nodes: dict[tuple[str, str], dict],
    snapshot_id: str,
    *,
    versions: dict[str, dict] | None = None,
) -> tuple[list[dict], list[dict]]:
    """Dựng quan hệ từ span chính xác trên version và proof thời gian đã khóa."""
    from labor_law_rag.temporal.eligibility import _verified_provenance, _verified_version_content

    edges: list[dict[str, Any]] = []
    ledger: list[dict[str, Any]] = []
    for source_row in relation_rows:
        row = source_row
        if row.get("normative_graph_eligible") is not True:
            ledger.append(
                {
                    "reason": "RELATION_UPSTREAM_INELIGIBLE",
                    "relation_id": row.get("relation_id"),
                    "source_version_id": row.get("source_version_id"),
                    "target_entity_id": row.get("target_entity_id"),
                    "blocking_transition_candidate_ids": row.get(
                        "blocking_transition_candidate_ids", []
                    ),
                }
            )
            continue
        # Tương thích receipt cũ: chuẩn hóa bằng helper của producer, vẫn kiểm exact slice bên dưới.
        if row.get("source_span_start") is None:
            from labor_law_rag.cross_document.domain_relations import _bind_version_span

            raw_source_version_id = row.get("source_version_id")
            source_unit = (
                unit_by_entity.get(raw_source_version_id)
                if isinstance(raw_source_version_id, str)
                else None
            )
            if source_unit is not None:
                row = _bind_version_span(row, source_unit)
        raw_type = row.get("relation_type")
        edge_type = _RELATION_TYPES.get(raw_type) if isinstance(raw_type, str) else None
        relation_id = row.get("relation_id")
        version_id = row.get("source_version_id")
        version_unit = unit_by_entity.get(version_id) if isinstance(version_id, str) else None
        if version_unit is None:
            version = (versions or {}).get(version_id) if isinstance(version_id, str) else None
            proof = version.get("source_content_verification") if version else None
            blockers = row.get("blocking_transition_candidate_ids")
            if (
                isinstance(version, dict)
                and isinstance(proof, dict)
                and proof.get("status") == "SOURCE_CONTENT_VERIFIED"
                and proof.get("verification_basis") == "VALIDATED_STRUCTURE_STAGE_BINDING"
                and proof.get("version_content_sha256") == version.get("content_hash")
                and isinstance(blockers, list)
            ):
                version_unit = {
                    "verification_status": version.get("verification_status"),
                    "text_raw": version.get("text_raw") or version.get("text_normalized") or "",
                    "source_content_verification": proof,
                    "provenance": {
                        "artifact_id": proof.get("artifact_id"),
                        "artifact_sha256": proof.get("artifact_sha256"),
                        "source_locator": proof.get("source_locator"),
                        "source_content_hash": proof.get("source_content_sha256"),
                    },
                    "temporal": {"blocking_transition_candidate_ids": blockers},
                }
        blockers = ((version_unit or {}).get("temporal") or {}).get(
            "blocking_transition_candidate_ids"
        )
        if blockers:
            ledger.append(
                {
                    "reason": "UPSTREAM_TRANSITION_CHAIN_UNRESOLVED",
                    "relation_id": relation_id,
                    "source_version_id": version_id,
                    "target_entity_id": row.get("target_entity_id"),
                    "blocking_transition_candidate_ids": blockers,
                }
            )
            continue
        proof = version_unit.get("source_content_verification") if version_unit else None
        start = row.get("source_span_start", row.get("normalized_text_span_start"))
        end = row.get("source_span_end", row.get("normalized_text_span_end"))
        span_text = row.get("source_span_text")
        bound = bool(
            version_unit
            and isinstance(proof, dict)
            and _verified_version_content(version_unit)
            and _verified_provenance(version_unit)
            and proof.get("status") == "SOURCE_CONTENT_VERIFIED"
            and row.get("source_version_content_hash") == proof.get("version_content_sha256")
            and row.get("artifact_id") == proof.get("artifact_id")
            and _locator_in_proof(row.get("artifact_locator"), proof)
            and type(start) is int
            and type(end) is int
            and 0 <= start < end <= len(version_unit.get("text_raw", ""))
            and version_unit["text_raw"][start:end] == span_text
        )
        try:
            valid_from = date.fromisoformat(row.get("valid_from") or "")
            valid_to = (
                date.fromisoformat(row.get("valid_to") or "")
                if row.get("end_bound_state") == "KNOWN"
                else None
            )
            time_bound = valid_from.isoformat() == row.get("valid_from") and (
                (
                    valid_to is not None
                    and valid_to.isoformat() == row.get("valid_to")
                    and valid_from < valid_to
                )
                or (
                    row.get("end_bound_state") == "OPEN_ENDED_VERIFIED"
                    and row.get("valid_to") is None
                )
            )
        except (ValueError, TypeError):
            time_bound = False
        start_bound_state = row.get("start_bound_state")
        end_bound_state = row.get("end_bound_state")
        if (
            edge_type is None
            or not isinstance(version_id, str)
            or version_unit is None
            or not isinstance(proof, dict)
            or row.get("source_verification_status", "").startswith("SOURCE_SPAN_VERIFIED") is False
            or row.get("temporal_verification_status") != "VERIFIED_SOURCE_VERSION_INTERVAL"
            or start_bound_state != "KNOWN"
            or end_bound_state not in {"KNOWN", "OPEN_ENDED_VERIFIED"}
            or not isinstance(start_bound_state, str)
            or not isinstance(end_bound_state, str)
            or not bound
            or not time_bound
        ):
            ledger.append(
                {
                    "reason": "RELATION_SOURCE_OR_TIME_PROOF_MISSING",
                    "relation_id": relation_id,
                    "source_verification_status": row.get("source_verification_status"),
                    "temporal_verification_status": row.get("temporal_verification_status"),
                    "source_version_binding_status": row.get("source_version_binding_status"),
                }
            )
            continue
        source_id = version_id
        target_type, target_id = row.get("target_entity_type"), row.get("target_entity_id")
        source_node = nodes.get(("PROVISION_VERSION", source_id))
        legal_basis_id = row.get("legal_basis_provision_id")
        if source_node is None:
            source_binding_status = "SOURCE_VERSION_NODE_MISSING"
        elif isinstance(legal_basis_id, str) and source_node.get("provision_id") != legal_basis_id:
            source_binding_status = "SOURCE_VERSION_LEGAL_BASIS_MISMATCH"
        else:
            source_binding_status = "BOUND"
        allowed_source_types, allowed_target_types = EDGE_ENDPOINTS[edge_type]
        if not isinstance(target_type, str) or target_type not in allowed_target_types:
            target_binding_status = "TARGET_TYPE_OUTSIDE_SCHEMA"
        elif not isinstance(target_id, str) or (target_type, target_id) not in nodes:
            target_binding_status = "TARGET_NODE_MISSING"
        else:
            target_binding_status = "BOUND"
        if (
            "PROVISION_VERSION" not in allowed_source_types
            or source_binding_status != "BOUND"
            or target_binding_status != "BOUND"
            or not isinstance(target_type, str)
            or not isinstance(target_id, str)
            or row.get("source_version_binding_status")
            not in {"DIRECT_PROVISION_VERSION", "EXACT_UNIQUE_SOURCE_ELEMENT", "BOUND"}
        ):
            ledger.append(
                {
                    "reason": "RELATION_ENDPOINT_OR_BINDING_MISSING",
                    "relation_id": relation_id,
                    "source_version_id": source_id,
                    "source_endpoint": {
                        "entity_type": "PROVISION_VERSION",
                        "entity_id": source_id,
                        "provision_id": source_node.get("provision_id") if source_node else None,
                        "legal_basis_provision_id": legal_basis_id,
                        "binding_status": source_binding_status,
                    },
                    "target_endpoint": {
                        "entity_type": target_type,
                        "entity_id": target_id,
                        "binding_status": target_binding_status,
                    },
                }
            )
            continue
        relation_temporal = version_unit.get("temporal") or {}
        edge = _content_edge(
            edge_type,
            "PROVISION_VERSION",
            source_id,
            target_type,
            target_id,
            snapshot_id=snapshot_id,
            source_version_id=source_id,
            source_version_binding_status="BOUND",
            artifact_id=row["artifact_id"],
            artifact_locator=row["artifact_locator"],
            source_span_start=start,
            source_span_end=end,
            source_span_text=span_text,
            source_content_hash=proof["source_content_sha256"],
            valid_from=row.get("valid_from"),
            valid_to=row.get("valid_to"),
            start_bound_state=start_bound_state,
            end_bound_state=end_bound_state,
            relation_id=relation_id,
            relation_source_verification_status=row.get("source_verification_status"),
            relation_temporal_verification_status=row.get("temporal_verification_status"),
            relation_interval_decision_id=row.get("relation_interval_decision_id"),
            source_interval_id=row.get("source_interval_id"),
            closure_verified_through=relation_temporal.get("closure_verified_through"),
            reference_text=span_text if edge_type == "REFERENCES" else None,
            reference_kind=row.get("context_relation_type") if edge_type == "REFERENCES" else None,
            guidance_role=row.get("context_relation_type")
            if edge_type == "DETAILS_OR_GUIDES"
            else None,
            source_content_verification=proof,
        )
        if edge_type == "REFERENCES" and not edge.get("reference_kind"):
            ledger.append({"reason": "RELATION_ROLE_MISSING", "relation_id": relation_id})
            continue
        if edge_type == "DETAILS_OR_GUIDES" and not edge.get("guidance_role"):
            ledger.append({"reason": "RELATION_ROLE_MISSING", "relation_id": relation_id})
            continue
        edges.append(edge)

    return edges, ledger


def _content_provision_reference_edges(
    units: dict[str, dict],
    versions: dict[str, dict],
    nodes: dict[tuple[str, str], dict],
    snapshot_id: str,
) -> tuple[list[dict], list[dict]]:
    """Đích Điều/Khoản thuộc snapshot nội dung, độc lập với relation interval normative."""
    from labor_law_rag.cross_document.provision_references import resolve_provision_references

    identities = {
        key[1]: {**row, "provision_id": key[1]}
        for key, row in nodes.items()
        if key[0] == "PROVISION_IDENTITY"
    }
    documents = {
        key[1]: {
            **row,
            "document_id": key[1],
            "number_normalized": row.get("official_number"),
            "type_raw": row.get("document_type"),
            "artifact_id": row.get("canonical_artifact_id"),
        }
        for key, row in nodes.items()
        if key[0] == "DOCUMENT"
    }
    facts, ledger = resolve_provision_references(units, versions, identities, documents)
    edges = []
    for fact in facts:
        source_id, target_id = fact["source_version_id"], fact["target_provision_id"]
        if ("PROVISION_VERSION", source_id) not in nodes:
            ledger.append({**fact, "reason": "REFERENCE_SOURCE_VERSION_NODE_MISSING"})
            continue
        proof = units[source_id]["source_content_verification"]
        target = nodes[("PROVISION_IDENTITY", target_id)]
        if not isinstance(target.get("source_structure_binding"), dict):
            ledger.append({**fact, "reason": "REFERENCE_TARGET_SOURCE_BINDING_MISSING"})
            continue
        edges.append(
            _content_edge(
                "REFERENCES",
                "PROVISION_VERSION",
                source_id,
                "PROVISION_IDENTITY",
                target_id,
                snapshot_id=snapshot_id,
                source_version_binding_status="BOUND",
                artifact_id=proof["artifact_id"],
                artifact_locator=proof["source_locator"],
                source_span_start=fact["source_span_start"],
                source_span_end=fact["source_span_end"],
                source_span_text=fact["source_span_text"],
                source_content_hash=proof["source_content_sha256"],
                source_content_verification=proof,
                reference_kind="PROVISION_REFERENCE",
                reference_text=fact["source_span_text"],
                reference_target_binding={
                    key: fact[key]
                    for key in (
                        "target_document_id",
                        "target_structure_key",
                        "target_number",
                        "target_document_type",
                        "self_reference",
                    )
                }
                | {"target_structure_binding": target.get("source_structure_binding")},
                verification_basis="EXACT_SOURCE_REFERENCE_UNIQUE_PROVISION",
                relation_id=_stable_id(
                    "content-provision-reference",
                    source_id,
                    fact["source_span_start"],
                    fact["source_span_end"],
                    target_id,
                ),
            )
        )
    return edges, ledger


def _content_transition_assertions(
    versions: dict[str, dict],
    nodes: dict[tuple[str, str], dict],
    action_edges: list[dict],
    source_nodes: dict[str, dict],
    snapshot_id: str,
) -> list[dict]:
    """Xác minh tiền nhiệm trước kế nhiệm; dừng khi không có proof mới để tránh vòng chuỗi."""
    assertions = []
    while fresh := _content_transition_assertion_pass(
        versions, nodes, action_edges, source_nodes, snapshot_id
    ):
        assertions.extend(fresh)
    return assertions


def _content_transition_assertion_pass(
    versions: dict[str, dict],
    nodes: dict[tuple[str, str], dict],
    action_edges: list[dict],
    source_nodes: dict[str, dict],
    snapshot_id: str,
) -> list[dict]:
    """Bind bản thay thế với span nguồn; không sửa corpus hoặc nhãn temporal."""
    from labor_law_rag.parsing.source_text import SourceTextError, project_source_segments
    from labor_law_rag.retrieval.graph import _transition_source_proof_ok
    from labor_law_rag.temporal.transitions import (
        _CLAUSE_LABEL,
        _POINT_LABEL,
        _apply_text_replacement,
        _text_replacement_instruction,
    )

    by_edge = {edge["edge_id"]: edge for edge in action_edges}
    candidates: dict[str, list[dict]] = defaultdict(list)
    for creator in action_edges:
        if creator.get("edge_type") != "CREATES_VERSION":
            continue
        version_id = creator["target_entity_id"]
        version = versions.get(version_id, {})
        node = nodes.get(("PROVISION_VERSION", version_id))
        action = nodes.get(("LEGISLATIVE_ACTION", creator["source_entity_id"]), {})
        asserted_pid = action.get("asserted_by_provision_id")
        parent_source = source_nodes.get(asserted_pid, {}) if isinstance(asserted_pid, str) else {}
        src_vid = creator.get("source_version_id")
        source_version = versions.get(src_vid, {}) if isinstance(src_vid, str) else {}
        source_proof = source_version.get("source_content_verification") or {}
        text = version.get("text_normalized")
        evidence_rows = version.get("evidence") or []
        if (
            node is None
            or isinstance(node.get("source_content_verification"), dict)
            or version.get("version_kind")
            not in {
                "AMENDING_SOURCE_FULL_REPLACEMENT",
                "ADDING_SOURCE_NEW_PROVISION",
                "AMENDING_SOURCE_TEXT_REPLACEMENT",
            }
            or version.get("verification_status") != "VERIFIED_LEGISLATIVE_TRANSITION"
            or version.get("normative_transition_eligible") is not True
            or not isinstance(text, str)
            or not text
            or hashlib.sha256(text.encode()).hexdigest() != version.get("content_hash")
            or len(evidence_rows) != 1
            or not isinstance(source_proof, dict)
            or source_proof.get("status") != "SOURCE_CONTENT_VERIFIED"
            or source_proof.get("verification_basis") != "VALIDATED_STRUCTURE_STAGE_BINDING"
            or source_version.get("provision_id") != action.get("asserted_by_provision_id")
            or not parent_source.get("node_candidate_id")
        ):
            continue

        evidence = evidence_rows[0]
        candidate_id = evidence.get("source_node_candidate_id")
        source = source_nodes.get(candidate_id) if isinstance(candidate_id, str) else parent_source
        start, end = evidence.get("replacement_span_start"), evidence.get("replacement_span_end")
        assembled_child_count = evidence.get("assembled_child_count", 0)
        if not isinstance(source, dict):
            continue
        same_source_node = source is parent_source or (
            source.get("node_candidate_id") == parent_source.get("node_candidate_id")
        )
        if (
            evidence.get("source_action_candidate_id") != action.get("source_action_candidate_id")
            or not action.get("source_action_candidate_id")
            or evidence.get("artifact_id") != source.get("artifact_id")
            or evidence.get("artifact_locator") != source.get("source_locator")
            or evidence.get("source_content_sha256", source.get("source_content_sha256"))
            != source.get("source_content_sha256")
            or source.get("artifact_id") != source_proof.get("artifact_id")
            or source.get("source_content_sha256") != source_proof.get("source_content_sha256")
            or not _locator_in_proof(source.get("source_locator"), source_proof)
            or source.get("document_id") != parent_source.get("document_id")
            or type(start) is not int
            or type(end) is not int
        ):
            continue
        if same_source_node:
            if assembled_child_count not in (None, 0):
                continue
        elif (
            assembled_child_count != 1
            or source.get("parent_node_candidate_id") != parent_source.get("node_candidate_id")
            or source.get("document_id") != parent_source.get("document_id")
            or source.get("artifact_id") != parent_source.get("artifact_id")
            or source.get("source_content_sha256") != parent_source.get("source_content_sha256")
        ):
            continue

        direct = source.get("direct_content")
        if not isinstance(direct, str) or not 0 <= start < end <= len(direct):
            continue
        direct_hash = hashlib.sha256(direct.encode()).hexdigest()
        if direct_hash != source.get("direct_content_sha256"):
            continue
        fragment = direct[start:end]
        text_edit = version.get("version_kind") == "AMENDING_SOURCE_TEXT_REPLACEMENT"
        if text_edit:
            previous = versions.get(evidence.get("predecessor_version_id"), {})
            instruction = _text_replacement_instruction(fragment)
            expected_instruction = evidence.get("text_replacement_instruction") or {}
            if (
                not instruction
                or any(
                    instruction.get(key) != expected_instruction.get(key)
                    for key in ("old_text", "new_text")
                )
                or (
                    previous.get("provision_id") != version.get("provision_id")
                    or previous.get("content_hash") != evidence.get("predecessor_content_hash")
                    or _apply_text_replacement(previous.get("text_normalized") or "", instruction)
                    != text
                )
            ):
                continue
        bound_text = fragment if text_edit else text
        offset = fragment.find(bound_text)
        trailing = fragment[offset + len(bound_text) :].strip() if offset >= 0 else None
        if offset < 0 or fragment.find(bound_text, offset + 1) >= 0 or trailing not in {"", ";"}:
            continue

        # Parser bỏ nhãn khoản/điểm; chỉ chấp nhận nhãn đúng identity target đã khóa.
        version_pid = version.get("provision_id")
        target = (
            nodes.get(("PROVISION_IDENTITY", version_pid), {})
            if isinstance(version_pid, str)
            else {}
        )
        if offset:
            prefix = fragment[:offset]
            structural_type = target.get("structural_type")
            label_pattern = (
                {"CLAUSE": _CLAUSE_LABEL, "POINT": _POINT_LABEL}.get(structural_type)
                if isinstance(structural_type, str)
                else None
            )
            label = label_pattern.fullmatch(prefix) if label_pattern else None
            if (
                label is None
                and label_pattern is not None
                and target.get("structural_type") == "CLAUSE"
                and prefix.endswith(("-", "–", "—"))
            ):
                label = label_pattern.fullmatch(f"{prefix} ")
            if label is None or label["label"].casefold() != str(target.get("label")).casefold():
                continue
        start += offset
        end = start + len(bound_text)
        try:
            segments = project_source_segments(source, start, end)
        except SourceTextError:
            continue
        if not segments or any(
            not _locator_in_proof(segment.get("locator"), source_proof) for segment in segments
        ):
            continue

        bound = _bind_action_version_span(
            {
                "artifact_id": source["artifact_id"],
                "artifact_locator": segments[0]["locator"],
                "source_span_start": start,
                "source_span_end": end,
                "source_span_text": bound_text,
                "source_content_hash": source.get("direct_content_sha256"),
                "source_span_segments": segments,
            },
            source_version,
            source,
        )
        span_mapping_basis = "VERIFIED_DIRECT_CONTENT_SEGMENT"
        if bound is None:
            source_text = source_version.get("text_raw") or source_version.get("text_normalized")
            if not isinstance(source_text, str):
                continue
            source_start = source_text.find(bound_text)
            if (
                source_start < 0
                or source_text.find(bound_text, source_start + 1) >= 0
                or source_text[source_start : source_start + len(bound_text)] != bound_text
            ):
                continue
            # Chỉ ánh xạ đúng đoạn duy nhất khi cả structure span và source version đều khớp.
            bound = {
                "source_span_start": source_start,
                "source_span_end": source_start + len(bound_text),
            }
            span_mapping_basis = "UNIQUE_SOURCE_VERSION_TEXT_SPAN"
        proof = source_proof | {
            "verification_basis": "VERIFIED_TRANSITION_TEXT_REPLACEMENT"
            if text_edit
            else "VERIFIED_TRANSITION_REPLACEMENT_SPAN",
            "source_span_mapping_basis": span_mapping_basis,
            "version_content_sha256": version["content_hash"],
            "creator_edge_id": creator["edge_id"],
            "source_version_id": creator["source_version_id"],
            "source_span_start": bound["source_span_start"],
            "source_span_end": bound["source_span_end"],
            "replacement_source_binding": evidence,
            "source_span_segments": segments,
            **({"predecessor_version_id": evidence["predecessor_version_id"]} if text_edit else {}),
        }
        if _transition_source_proof_ok(
            proof, node | {"content_hash": version["content_hash"]}, nodes, by_edge
        ):
            candidates[version_id].append(proof)
    assertions = []
    for version_id, proofs in candidates.items():
        if len(proofs) != 1:
            continue
        proof = proofs[0]
        nodes[("PROVISION_VERSION", version_id)].update(
            source_content_verification=proof,
            content_hash=proof["version_content_sha256"],
            artifact_id=proof["artifact_id"],
            artifact_locator=proof["source_locator"],
            source_content_hash=proof["source_content_sha256"],
            source_element_indexes=proof["source_element_indexes"],
        )
        assertions.append(
            _content_edge(
                "ASSERTED_BY",
                "PROVISION_VERSION",
                version_id,
                "SOURCE_ARTIFACT",
                proof["artifact_id"],
                snapshot_id=snapshot_id,
                source_version_id=version_id,
                source_version_binding_status="BOUND",
                source_content_verification=proof,
                artifact_id=proof["artifact_id"],
                artifact_locator=proof["source_locator"],
                source_content_hash=proof["source_content_sha256"],
            )
        )
    return assertions


def _bind_content_source_versions(
    versions: dict[str, dict],
    units: dict[str, dict],
    identities: dict[str, dict],
    structure_path: Path,
    artifacts: dict[str, dict],
    actions: list[dict],
    *,
    required_version_ids: set[str] | None = None,
) -> None:
    """Nhận proof từ corpus hoặc replay nguồn Action, giữ nguyên nhãn hiệu lực."""
    from labor_law_rag.parsing.vbpl import _stable_id as _provision_version_id
    from labor_law_rag.temporal.eligibility import _verified_provenance, _verified_version_content
    from labor_law_rag.temporal.reconstruct import verify_source_snapshot_versions

    for version_id, unit in units.items():
        if not isinstance(unit.get("source_content_verification"), dict):
            continue
        version = versions.get(version_id)
        proof = unit["source_content_verification"]
        if (
            version is None
            or not _verified_version_content(unit)
            or not _verified_provenance(unit)
            or proof.get("version_content_sha256") != version.get("content_hash")
            or hashlib.sha256(
                (version.get("text_raw") or version.get("text_normalized") or "").encode()
            ).hexdigest()
            != proof.get("version_content_sha256")
        ):
            raise GraphMaterializationError(f"proof corpus khác version nguồn: {version_id}")
        versions[version_id] = version | {"source_content_verification": proof}

    source_provisions = {
        row.get("asserted_by_provision_id")
        for row in actions
        if isinstance(row.get("asserted_by_provision_id"), str)
    }
    required_version_ids = required_version_ids or set()
    context_targets = {
        provision_id: identity
        for provision_id, identity in identities.items()
        if provision_id in source_provisions
        and identity.get("temporal_evidence_role") == "ACTION_SOURCE_CONTEXT"
        and isinstance(identity.get("source_node_candidate_id"), str)
    }
    context_provision_ids = set(context_targets)
    context_target_candidate_ids = {
        identity["source_node_candidate_id"] for identity in context_targets.values()
    }
    context_nodes: dict[str, list[dict]] = {}
    context_parents: set[str] = set()
    if context_target_candidate_ids:
        with structure_path.open(encoding="utf-8") as source:
            for line in source:
                row = json.loads(line)
                parent_candidate_id = row.get("parent_node_candidate_id")
                if parent_candidate_id in context_target_candidate_ids:
                    context_parents.add(parent_candidate_id)
                candidate_id = row.get("node_candidate_id")
                if candidate_id in context_target_candidate_ids:
                    context_nodes.setdefault(candidate_id, []).append(row)

    context_candidates: list[dict] = []
    context_identities: dict[str, dict] = {}
    for provision_id, identity in context_targets.items():
        candidate_id = identity["source_node_candidate_id"]
        rows = context_nodes.get(candidate_id, [])
        if len(rows) != 1 or candidate_id in context_parents:
            continue
        node = rows[0]
        if (
            node.get("document_id") != identity.get("document_id")
            or node.get("node_type") != identity.get("node_type")
            or node.get("structure_path") != identity.get("path_raw")
        ):
            continue
        parent_id = identity.get("parent_id")
        parent = identities.get(parent_id) if isinstance(parent_id, str) else None
        if (parent_id is None and node.get("parent_node_candidate_id") is not None) or (
            parent_id is not None
            and (
                parent is None
                or node.get("parent_node_candidate_id") != parent.get("source_node_candidate_id")
            )
        ):
            continue
        text = node.get("direct_content")
        content_hash = node.get("direct_content_sha256")
        source_hash = node.get("source_content_sha256")
        element_indexes = node.get("direct_content_element_indexes")
        artifact_id = node.get("artifact_id")
        locator = node.get("source_locator")
        if (
            not isinstance(text, str)
            or not text
            or not isinstance(content_hash, str)
            or hashlib.sha256(text.encode()).hexdigest() != content_hash
            or not isinstance(source_hash, str)
            or not isinstance(artifact_id, str)
            or not isinstance(locator, str)
            or not isinstance(element_indexes, list)
            or not element_indexes
            or any(type(index) is not int or index < 0 for index in element_indexes)
        ):
            continue
        version_id = _provision_version_id("provision-version", provision_id, content_hash)
        candidate = versions.get(version_id)
        expected_fields = {
            "version_id": version_id,
            "provision_id": provision_id,
            "text_raw": None,
            "text_normalized": text,
            "content_hash": content_hash,
            "version_kind": "SOURCE_SNAPSHOT_CANDIDATE",
            "artifact_id": artifact_id,
            "artifact_locator": locator,
            "source_element_indexes": element_indexes,
            "source_content_sha256": source_hash,
            "verification_status": "CANDIDATE_TRANSITION_UNRESOLVED",
        }
        if candidate is None:
            candidate = expected_fields | {"language": "vi"}
        elif any(candidate.get(field) != value for field, value in expected_fields.items()):
            continue

        chain = []
        current = identity
        seen = set()
        while current is not None:
            current_id = current.get("provision_id")
            if (
                not isinstance(current_id, str)
                or current_id in seen
                or current.get("document_id") != identity.get("document_id")
                or not isinstance(current.get("source_node_candidate_id"), str)
            ):
                chain = []
                break
            seen.add(current_id)
            chain.append(current)
            ancestor_id = current.get("parent_id")
            if ancestor_id is None:
                break
            current = identities.get(ancestor_id)
        if not chain:
            continue
        context_candidates.append(candidate)
        for row in chain:
            row_id = row["provision_id"]
            replay_identity = dict(row)
            if row_id in context_targets:
                replay_identity.pop("temporal_evidence_role", None)
            else:
                replay_identity["temporal_evidence_role"] = "ACTION_SOURCE_CONTEXT"
            context_identities[row_id] = replay_identity
        if version_id not in versions:
            versions[version_id] = candidate

    missing = [
        version
        for version in versions.values()
        if (
            version.get("provision_id") in source_provisions
            or version.get("version_id") in required_version_ids
        )
        and version.get("provision_id") not in context_provision_ids
        and not isinstance(version.get("source_content_verification"), dict)
        and version.get("version_kind")
        in {"SOURCE_SNAPSHOT_CANDIDATE", "SOURCE_COMPOSED_FROM_DESCENDANTS_CANDIDATE"}
    ]

    replayed: dict[str, dict] = {}
    if missing:
        selected = {version["provision_id"] for version in missing}
        documents = {
            identities[provision_id]["document_id"]
            for provision_id in selected
            if provision_id in identities
        }
        if documents:
            try:
                replayed.update(
                    verify_source_snapshot_versions(
                        structure_path,
                        [row for row in identities.values() if row.get("document_id") in documents],
                        missing,
                    )
                )
            except (ValueError, KeyError) as error:
                raise GraphMaterializationError(
                    f"không replay được nguồn Action: {error}"
                ) from error

    if context_candidates:
        try:
            replayed.update(
                verify_source_snapshot_versions(
                    structure_path,
                    list(context_identities.values()),
                    context_candidates,
                )
            )
        except (ValueError, KeyError) as error:
            raise GraphMaterializationError(
                f"không replay được nguồn Action ghép từ structure: {error}"
            ) from error

    for version_id, source in replayed.items():
        artifact = artifacts.get(source["artifact_id"], {})
        versions[version_id] = versions[version_id] | {
            "source_content_verification": {
                "status": "SOURCE_CONTENT_VERIFIED",
                "artifact_id": source["artifact_id"],
                "artifact_sha256": artifact.get("sha256"),
                "source_content_sha256": source["source_content_sha256"],
                "version_content_sha256": source["content_hash"],
                "source_locator": source["artifact_locator"],
                "source_element_indexes": source["source_element_indexes"],
                "verification_basis": "VALIDATED_STRUCTURE_STAGE_BINDING",
            }
        }


def materialize_content_query_graph(
    output_dir: Path,
    *,
    project_root: Path,
    original_project_root: Path,
    identity_dir: Path,
    structure_dir: Path,
    reconstruction_dir: Path,
    promotion_dir: Path,
    domain_scope_dir: Path,
    domain_boundary_dir: Path,
    domain_relations_dir: Path,
    relation_intervals_dir: Path,
    logical_units_dir: Path,
    scope_receipt_path: Path | None = None,
    source_manifest_path: Path,
    snapshot_cutoff: str = "2026-09-04",
    corpus_manifest_path: Path | None = None,
    transitions_dir: Path | None = None,
) -> dict[str, Any]:
    """Tạo graph truy vấn nội dung từ các stage được bind bằng checksum thật."""
    from labor_law_rag.temporal.eligibility import _verified_provenance, _verified_version_content

    output_dir = Path(output_dir).resolve()
    if output_dir.exists() and any(output_dir.iterdir()):
        raise GraphMaterializationError("content graph output directory must be fresh")
    project_root = Path(project_root).resolve()
    original_project_root = Path(original_project_root).resolve()
    stage_dirs = {
        "identity": Path(identity_dir),
        "structure": Path(structure_dir),
        "reconstruction": Path(reconstruction_dir),
        "reconstruction_temporal": Path(reconstruction_dir),
        "promotion": Path(promotion_dir),
        "domain_scope": Path(domain_scope_dir),
        "domain_boundary": Path(domain_boundary_dir),
        "domain_relations": Path(domain_relations_dir),
        "relation_intervals": Path(relation_intervals_dir),
        "logical_units": Path(logical_units_dir),
    }
    input_hashes: dict[str, str] = {}
    stage_runs = {
        name: _record_stage_lineage(path, snapshot_cutoff, input_hashes)
        for name, path in stage_dirs.items()
    }
    if (scope_receipt_path is None) == (corpus_manifest_path is None):
        raise GraphMaterializationError("cần đúng một receipt scope hoặc manifest corpus")
    raw_receipt_path = (
        corpus_manifest_path if corpus_manifest_path is not None else scope_receipt_path
    )
    assert raw_receipt_path is not None
    receipt_path = Path(raw_receipt_path).resolve()
    receipt = _read_run(receipt_path)
    input_hashes[str(receipt_path)] = _sha256(receipt_path)
    if corpus_manifest_path is not None:
        from labor_law_rag.corpus.export import verify_corpus

        if receipt_path.name != "manifest.json":
            raise GraphMaterializationError("cần đúng manifest.json mà verify_corpus kiểm tra")
        try:
            receipt = verify_corpus(receipt_path.parent)
        except (ValueError, OSError) as error:
            raise GraphMaterializationError(str(error)) from error
        if receipt.get("snapshot_cutoff") != snapshot_cutoff:
            raise GraphMaterializationError("corpus khác snapshot graph")
        for name, directory in stage_dirs.items():
            if name in {"domain_relations", "reconstruction_temporal"}:
                continue
            expected = receipt_path.parent / name
            if directory.resolve() != expected.resolve():
                raise GraphMaterializationError(f"stage không thuộc corpus đã khóa: {name}")
        relation_source = stage_dirs["domain_relations"] / "source_verified_domain_relations.jsonl"
        if stage_runs["relation_intervals"].get("inputs", {}).get(
            "source_verified_relations"
        ) != _sha256(relation_source):
            raise GraphMaterializationError("relation intervals khác producer relation đã truyền")
    else:
        if receipt.get("status") != "SUCCEEDED_WITH_ACCEPTED_UNKNOWN_EXCLUSIONS":
            raise GraphMaterializationError("binary scope receipt has an unexpected status")
        consumers = receipt.get("consumer_stages")
        if not isinstance(consumers, dict):
            raise GraphMaterializationError("scope receipt consumer_stages missing")
        for name in ("domain_relations", "domain_boundary", "relation_intervals", "logical_units"):
            row = consumers.get(name)
            expected_dir = stage_dirs[name].resolve()
            run_path = expected_dir / "run.json"
            if (
                not isinstance(row, dict)
                or Path(row.get("path", "")).resolve() != expected_dir
                or row.get("run_sha256") != _sha256(run_path)
            ):
                raise GraphMaterializationError(f"scope receipt does not bind {name}")
        reused_scope = receipt.get("reused_scope")
        scope_path = stage_dirs["domain_scope"].resolve()
        if (
            not isinstance(reused_scope, dict)
            or Path(reused_scope.get("path", "")).resolve() != scope_path
            or reused_scope.get("run_sha256") != _sha256(scope_path / "run.json")
        ):
            raise GraphMaterializationError("scope receipt does not bind the reused scope stage")

    logical_run = stage_runs["logical_units"]
    units_path = stage_dirs["logical_units"].resolve() / "logical_retrieval_units.jsonl"
    units_sha256 = (logical_run.get("output_sha256") or {}).get(units_path.name)
    if not isinstance(units_sha256, str) or _sha256(units_path) != units_sha256:
        raise GraphMaterializationError("logical units checksum mismatch")
    source_manifest_path = Path(source_manifest_path).resolve()
    source_manifest = _read_manifest(source_manifest_path, snapshot_cutoff)
    input_hashes[str(source_manifest_path)] = _sha256(source_manifest_path)

    reconstruction_run = stage_runs["reconstruction"]
    catalog_path = (
        receipt_path.parent / "catalog/expanded.json"
        if corpus_manifest_path is not None
        else Path(reconstruction_run.get("catalog_path", "")).resolve()
    )
    logical_inputs = logical_run.get("inputs")
    if not isinstance(logical_inputs, dict):
        raise GraphMaterializationError("logical units input hashes missing")
    action_filename = (
        "domain_normative_legislative_actions.jsonl"
        if logical_run.get("schema_version") == 2
        else "verified_action_domain_decisions.jsonl"
    )
    input_paths = {
        "boundary_provision_domain_decisions.jsonl": stage_dirs["domain_boundary"]
        / "boundary_provision_domain_decisions.jsonl",
        "catalog.json": catalog_path,
        "domain_boundary_actions.jsonl": stage_dirs["domain_boundary"]
        / "boundary_normative_legislative_actions.jsonl",
        "domain_scope_actions.jsonl": stage_dirs["domain_scope"] / action_filename,
        "domain_scope_provision_decisions.jsonl": stage_dirs["domain_scope"]
        / "provision_domain_decisions.jsonl",
        "domain_temporal_intervals.jsonl": stage_dirs["domain_boundary"]
        / "domain_temporal_effectivity_intervals.jsonl",
        "domain_temporal_versions.jsonl": stage_dirs["domain_boundary"]
        / "domain_temporal_provision_versions.jsonl",
        "identity_documents.jsonl": stage_dirs["identity"] / "documents.jsonl",
        "normative_domain_relations.jsonl": stage_dirs["relation_intervals"]
        / "normative_domain_relations.jsonl",
        "reconstruction_effectivity_intervals.jsonl": stage_dirs["reconstruction_temporal"]
        / "effectivity_intervals.jsonl",
        "reconstruction_provision_identities.jsonl": stage_dirs["reconstruction"]
        / "provision_identities.jsonl",
        "reconstruction_provision_versions.jsonl": stage_dirs["reconstruction"]
        / "provision_versions.jsonl",
        "source_manifest.json": source_manifest_path,
    }
    if "structure_candidates.jsonl" in logical_inputs:
        input_paths["structure_candidates.jsonl"] = (
            stage_dirs["structure"] / "structure_candidates.jsonl"
        )
    if "snapshot_article_units.jsonl" in logical_inputs:
        scope = logical_run.get("snapshot_content_scope") or {}
        article_path = Path(scope.get("article_units_path", "")).resolve()
        if (
            scope.get("basis") != "LOCKED_SOURCE_ARTICLE_INVENTORY"
            or scope.get("normative_scope_preserved") is not True
            or article_path.name != "logical_retrieval_units.jsonl"
            or not article_path.is_relative_to(project_root)
            or "expand" not in article_path.parts
            or "baseline" in article_path.parts
        ):
            raise GraphMaterializationError("snapshot article inventory không có lineage hợp lệ")
        stage_dirs["snapshot_articles"] = article_path.parent
        stage_runs["snapshot_articles"] = _record_stage_lineage(
            article_path.parent,
            snapshot_cutoff,
            input_hashes,
        )
        input_paths["snapshot_article_units.jsonl"] = article_path
    transition_key = "transition_provision_transition_candidates.jsonl"
    if transition_key in logical_inputs:
        if transitions_dir is None:
            raise GraphMaterializationError("logical units yêu cầu stage transitions đã bind")
        stage_dirs["transitions"] = Path(transitions_dir)
        stage_runs["transitions"] = _record_stage_lineage(
            Path(transitions_dir), snapshot_cutoff, input_hashes
        )
        input_paths[transition_key] = (
            Path(transitions_dir) / "provision_transition_candidates.jsonl"
        )
        if (
            stage_runs["promotion"].get("inputs", {}).get(transition_key)
            != logical_inputs[transition_key]
        ):
            raise GraphMaterializationError("promotion và logical units khác lineage transitions")
    if set(input_paths) != set(logical_inputs):
        raise GraphMaterializationError(
            "logical units input names do not match the bound stage map"
        )
    for name, expected in logical_inputs.items():
        path = Path(input_paths[name]).resolve()
        if not path.is_file() or not isinstance(expected, str) or _sha256(path) != expected:
            raise GraphMaterializationError(f"logical units source input mismatch: {name}")
        input_hashes[str(path)] = expected

    artifact_records: dict[str, dict[str, Any]] = {
        aid: row
        for row in source_manifest.get("artifacts", [])
        if isinstance(row, dict) and isinstance((aid := row.get("artifact_id")), str)
    }
    units = _read_jsonl(units_path, required=True)
    unit_by_entity: dict[str, dict] = {}
    for unit in units:
        if unit.get("source_entity_type") == "PROVISION_VERSION":
            se_id = unit.get("source_entity_id")
            current = unit_by_entity.get(se_id) if isinstance(se_id, str) else None
            if current is not None and current != unit:
                raise GraphMaterializationError("multiple units for a provision version")
            unit_by_entity[unit["source_entity_id"]] = unit

    snapshot_id = _snapshot_id(snapshot_cutoff)
    nodes: dict[tuple[str, str], dict[str, Any]] = {}
    ledger: list[dict[str, Any]] = []
    for artifact_id, row in artifact_records.items():
        artifact = _artifact_node(row, snapshot_id)
        if artifact is not None:
            _add_node(nodes, artifact, snapshot_id=snapshot_id)

    documents_path = stage_dirs["identity"].resolve() / "documents.jsonl"
    for row in _read_jsonl(documents_path, required=True):
        doc_aid = row.get("artifact_id")
        manifest_row = artifact_records.get(doc_aid, {}) if isinstance(doc_aid, str) else {}
        artifact = _artifact_node({**manifest_row, **row}, snapshot_id)
        if artifact:
            _add_node(nodes, artifact, snapshot_id=snapshot_id)
        document = _node(
            "DOCUMENT",
            row.get("document_id"),
            snapshot_id=snapshot_id,
            verification_status=_status(
                row.get("verification_status") or row.get("identity_status")
            ),
            source_identity_status=row.get("verification_status") or row.get("identity_status"),
            official_number=row.get("number_normalized"),
            title=row.get("title"),
            document_type=row.get("type_raw"),
            issuer=row.get("issuer_name_raw"),
            issue_date=row.get("issue_date"),
            publication_date=row.get("publication_date"),
            jurisdiction=row.get("jurisdiction") or "VN",
            language=row.get("language") or "vi",
            canonical_artifact_id=row.get("artifact_id"),
            normative_graph_eligible=False,
        )
        if document:
            _add_node(nodes, document, snapshot_id=snapshot_id)

    structure_rows = _read_jsonl(
        stage_dirs["structure"].resolve() / "structure_candidates.jsonl", required=True
    )
    structure_by_candidate = {
        row.get("node_candidate_id"): row
        for row in structure_rows
        if isinstance(row.get("node_candidate_id"), str)
    }
    identities = _read_jsonl(
        stage_dirs["reconstruction"].resolve() / "provision_identities.jsonl", required=True
    )
    structure_binding_by_identity: dict[str, dict[str, Any]] = {}
    identity_rows: dict[str, dict[str, Any]] = {}
    for row in identities:
        candidate_id = row.get("source_node_candidate_id")
        candidate = structure_by_candidate.get(candidate_id)
        if not isinstance(candidate, dict):
            ledger.append({"reason": "STRUCTURE_CANDIDATE_MISSING", "record": row})
            continue
        artifact_id = candidate.get("artifact_id")
        artifact = artifact_records.get(artifact_id, {}) if isinstance(artifact_id, str) else {}
        if (
            candidate.get("document_id") != row.get("document_id")
            or candidate.get("node_type") != row.get("node_type")
            or candidate.get("source_locator") is None
            or not isinstance(candidate.get("source_content_sha256"), str)
            or not isinstance(candidate.get("source_element_indexes"), list)
            or artifact.get("sha256") is None
        ):
            ledger.append({"reason": "STRUCTURE_SOURCE_BINDING_INCOMPLETE", "record": row})
            continue
        binding = {
            "node_candidate_id": candidate_id,
            "parent_node_candidate_id": candidate.get("parent_node_candidate_id"),
            "document_id": row.get("document_id"),
            "artifact_id": artifact_id,
            "artifact_sha256": artifact.get("sha256"),
            "source_locator": candidate.get("source_locator"),
            "source_content_sha256": candidate.get("source_content_sha256"),
            "source_element_indexes": candidate.get("source_element_indexes"),
            "structure_verification_status": candidate.get("verification_status"),
        }
        node = _node(
            "PROVISION_IDENTITY",
            row.get("provision_id"),
            snapshot_id=snapshot_id,
            verification_status=_status(
                row.get("verification_status") or row.get("identity_status")
            ),
            source_identity_status=row.get("verification_status") or row.get("identity_status"),
            document_id=row.get("document_id"),
            structural_type=row.get("structural_type") or row.get("node_type"),
            label=row.get("label") or row.get("label_raw"),
            parent_id=row.get("parent_id"),
            path=row.get("path") or row.get("path_raw"),
            display_order=row.get("display_order"),
            source_node_candidate_id=candidate_id,
            source_structure_binding=binding,
            normative_graph_eligible=False,
        )
        if node:
            _add_node(nodes, node, snapshot_id=snapshot_id)
            structure_binding_by_identity[row["provision_id"]] = binding
            identity_rows[row["provision_id"]] = row

    version_rows: dict[str, dict[str, Any]] = {
        vid: row
        for row in _read_jsonl(
            stage_dirs["reconstruction"].resolve() / "provision_versions.jsonl", required=True
        )
        if isinstance((vid := row.get("version_id")), str)
    }
    version_mapping_stage = {version_id: "reconstruction" for version_id in version_rows}
    promoted_versions = _read_jsonl(
        stage_dirs["promotion"] / "normative_provision_versions.jsonl", required=True
    )
    for row in promoted_versions:
        version_mapping_stage.setdefault(row["version_id"], "promotion")
        version_rows[row["version_id"]] = version_rows.get(row["version_id"], {}) | row

    action_ids = {
        unit["source_entity_id"]
        for unit in units
        if unit.get("source_entity_type") == "LEGISLATIVE_ACTION"
    }
    action_rows = [
        row
        for stage, name in (
            ("domain_scope", action_filename),
            ("domain_boundary", "boundary_normative_legislative_actions.jsonl"),
        )
        for row in _read_jsonl(stage_dirs[stage] / name, required=True)
        if row.get("action_id") in action_ids
    ]
    relation_rows = _read_jsonl(
        stage_dirs["relation_intervals"].resolve() / "normative_domain_relations.jsonl",
        required=True,
    )
    _bind_content_source_versions(
        version_rows,
        unit_by_entity,
        identity_rows,
        stage_dirs["structure"] / "structure_candidates.jsonl",
        artifact_records,
        action_rows,
        required_version_ids={
            row["source_version_id"]
            for row in relation_rows
            if row.get("normative_graph_eligible") is True
            and isinstance(row.get("source_version_id"), str)
        },
    )
    for version_id in version_rows:
        version_mapping_stage.setdefault(version_id, "structure")

    for entity_id, unit in unit_by_entity.items():
        version = version_rows.get(entity_id, {})
        raw_provenance = unit.get("provenance")
        provenance = raw_provenance if isinstance(raw_provenance, dict) else {}
        proof = unit.get("source_content_verification")
        proof = proof if isinstance(proof, dict) else None
        artifact_id = proof.get("artifact_id") if proof else provenance.get("artifact_id")
        artifact_record = (
            artifact_records.get(artifact_id, {}) if isinstance(artifact_id, str) else {}
        )
        if artifact_id and artifact_record:
            artifact_node = _artifact_node(artifact_record, snapshot_id)
            if artifact_node:
                _add_node(nodes, artifact_node, snapshot_id=snapshot_id)
        node = _node(
            "PROVISION_VERSION",
            entity_id,
            snapshot_id=snapshot_id,
            verification_status=_status(unit.get("verification_status")) or "UNKNOWN",
            source_verification_status=unit.get("verification_status"),
            provision_id=version.get("provision_id"),
            content_origin=unit.get("content_origin", version.get("version_kind")),
            text_raw=unit.get("text_raw"),
            text_normalized=version.get("text_normalized"),
            content_hash=(proof.get("version_content_sha256") if proof else None),
            retrieval_content_hash=unit.get("content_hash"),
            artifact_id=artifact_id,
            artifact_locator=(
                proof.get("source_locator") if proof else provenance.get("artifact_locator")
            ),
            source_content_hash=(
                proof.get("source_content_sha256")
                if proof
                else provenance.get("source_content_hash")
            ),
            source_element_indexes=proof.get("source_element_indexes") if proof else None,
            source_content_verification=proof,
            source_temporal=unit.get("temporal"),
            normative_graph_eligible=False,
        )
        blockers = (unit.get("temporal") or {}).get("blocking_transition_candidate_ids")
        if blockers:
            ledger.append(
                {
                    "reason": "UPSTREAM_TRANSITION_CHAIN_UNRESOLVED",
                    "unit_id": unit["unit_id"],
                    "source_version_id": entity_id,
                    "provision_id": version.get("provision_id"),
                    "blocking_transition_candidate_ids": blockers,
                }
            )
        if node:
            _add_node(nodes, node, snapshot_id=snapshot_id)

    for unit in units:
        if unit.get("source_entity_type") != "LEGISLATIVE_ACTION":
            continue
        raw_temporal = unit.get("temporal")
        temporal = raw_temporal if isinstance(raw_temporal, dict) else {}
        raw_provenance = unit.get("provenance")
        provenance = raw_provenance if isinstance(raw_provenance, dict) else {}
        action = _node(
            "LEGISLATIVE_ACTION",
            unit.get("source_entity_id"),
            snapshot_id=snapshot_id,
            verification_status=_status(unit.get("verification_status")) or "UNKNOWN",
            source_verification_status=unit.get("verification_status"),
            action_type=unit.get("action_type"),
            target_entity_type=unit.get("target_entity_type"),
            target_entity_id=unit.get("target_entity_id"),
            effective_date=temporal.get("effective_date"),
            effective_date_bound_state=temporal.get("effective_date_bound_state"),
            artifact_id=provenance.get("artifact_id"),
            artifact_locator=provenance.get("artifact_locator"),
            normative_graph_eligible=False,
        )
        if action:
            _add_node(nodes, action, snapshot_id=snapshot_id)

    edges: list[dict[str, Any]] = []
    for provision_id, row in identity_rows.items():
        binding = structure_binding_by_identity[provision_id]
        document_id = row.get("document_id")
        if isinstance(document_id, str) and ("DOCUMENT", document_id) in nodes:
            edges.append(
                _content_edge(
                    "CONTAINS",
                    "DOCUMENT",
                    document_id,
                    "PROVISION_IDENTITY",
                    provision_id,
                    snapshot_id=snapshot_id,
                    source_structure_binding=binding,
                    verification_status="SOURCE_BOUND_STRUCTURAL",
                    verification_basis="SOURCE_BOUND_STRUCTURE",
                )
            )
        parent_id = row.get("parent_id")
        if isinstance(parent_id, str):
            parent = identity_rows.get(parent_id)
            parent_binding = structure_binding_by_identity.get(parent_id)
            if (
                parent is not None
                and parent_binding is not None
                and binding.get("parent_node_candidate_id")
                == parent_binding.get("node_candidate_id")
                and binding.get("document_id") == parent_binding.get("document_id")
                and binding.get("artifact_id") == parent_binding.get("artifact_id")
            ):
                edges.append(
                    _content_edge(
                        "STRUCTURAL_PARENT",
                        "PROVISION_IDENTITY",
                        provision_id,
                        "PROVISION_IDENTITY",
                        parent_id,
                        snapshot_id=snapshot_id,
                        source_structure_binding={
                            "child": binding,
                            "parent": parent_binding,
                        },
                        verification_status="SOURCE_BOUND_STRUCTURAL",
                        verification_basis="SOURCE_BOUND_STRUCTURE",
                    )
                )
            else:
                ledger.append({"reason": "STRUCTURE_PARENT_BINDING_MISMATCH", "record": row})

    source_structure_nodes = {
        key: structure_by_candidate[row["source_node_candidate_id"]]
        for key, row in identity_rows.items()
    }
    source_structure_nodes.update(
        {
            row["source_node_candidate_id"]: structure_by_candidate[row["source_node_candidate_id"]]
            for row in identity_rows.values()
            if row.get("source_node_candidate_id") in structure_by_candidate
        }
    )
    action_edges, action_ledger = _content_action_edges(
        action_rows,
        version_rows,
        nodes,
        artifact_records,
        snapshot_id,
        source_nodes=source_structure_nodes,
    )
    edges.extend(action_edges)
    ledger.extend(action_ledger)

    addition_edges, addition_ledger = _content_added_identity_edges(
        version_rows, nodes, action_edges, snapshot_id
    )
    edges.extend(addition_edges)
    ledger.extend(addition_ledger)

    transition_assertions = _content_transition_assertions(
        version_rows,
        nodes,
        action_edges,
        source_structure_nodes,
        snapshot_id,
    )
    edges.extend(transition_assertions)
    bound_transitions = {edge["source_entity_id"] for edge in transition_assertions}
    for entity_id, unit in unit_by_entity.items():
        version_node = nodes.get(("PROVISION_VERSION", entity_id))
        if version_node is None:
            continue
        if entity_id in bound_transitions:
            continue
        proof = unit.get("source_content_verification")
        if (
            not isinstance(proof, dict)
            or not _verified_version_content(unit)
            or not _verified_provenance(unit)
        ):
            ledger.append(
                {"reason": "ASSERTED_BY_SOURCE_CONTENT_UNVERIFIED", "unit_id": unit["unit_id"]}
            )
            continue
        artifact_id = proof.get("artifact_id")
        artifact = (
            nodes.get(("SOURCE_ARTIFACT", artifact_id)) if isinstance(artifact_id, str) else None
        )
        provenance = unit.get("provenance") or {}
        if (
            not isinstance(artifact_id, str)
            or artifact is None
            or artifact.get("sha256") != proof.get("artifact_sha256")
            or provenance.get("artifact_id") != artifact_id
            or provenance.get("artifact_sha256") != proof.get("artifact_sha256")
            or provenance.get("artifact_locator") != proof.get("source_locator")
            or provenance.get("source_content_hash") != proof.get("source_content_sha256")
        ):
            ledger.append(
                {"reason": "ASSERTED_BY_SOURCE_BINDING_MISMATCH", "unit_id": unit["unit_id"]}
            )
            continue
        edges.append(
            _content_edge(
                "ASSERTED_BY",
                "PROVISION_VERSION",
                entity_id,
                "SOURCE_ARTIFACT",
                artifact_id,
                snapshot_id=snapshot_id,
                source_version_id=entity_id,
                source_version_binding_status="BOUND",
                source_content_verification=proof,
                artifact_id=artifact_id,
                artifact_locator=proof["source_locator"],
                source_content_hash=proof["source_content_sha256"],
            )
        )

    for (entity_type, entity_id), version_node in nodes.items():
        if entity_type != "PROVISION_VERSION":
            continue
        provision_id = version_node.get("provision_id")
        if isinstance(provision_id, str) and ("PROVISION_IDENTITY", provision_id) in nodes:
            edges.append(
                _content_edge(
                    "HAS_VERSION",
                    "PROVISION_IDENTITY",
                    provision_id,
                    "PROVISION_VERSION",
                    entity_id,
                    snapshot_id=snapshot_id,
                    source_structure_binding={
                        "provision_id": provision_id,
                        "version_id": entity_id,
                        "version_mapping_stage": version_mapping_stage[entity_id],
                        **(
                            {"source_identity_binding": structure_binding_by_identity[provision_id]}
                            if version_mapping_stage[entity_id] == "structure"
                            else {}
                        ),
                        "version_mapping_sha256": input_hashes[
                            str(
                                (
                                    stage_dirs[version_mapping_stage[entity_id]]
                                    / (
                                        "structure_candidates.jsonl"
                                        if version_mapping_stage[entity_id] == "structure"
                                        else "normative_provision_versions.jsonl"
                                        if version_mapping_stage[entity_id] == "promotion"
                                        else "provision_versions.jsonl"
                                    )
                                ).resolve()
                            )
                        ],
                    },
                    verification_status="SOURCE_BOUND_STRUCTURAL",
                    verification_basis="SOURCE_BOUND_STRUCTURE",
                )
            )
        else:
            ledger.append(
                {
                    "reason": "VERSION_IDENTITY_MISSING",
                    "unit_id": (unit_by_entity.get(entity_id) or {}).get("unit_id"),
                }
            )

    relation_edges, relation_ledger = _content_relation_edges(
        relation_rows, unit_by_entity, nodes, snapshot_id, versions=version_rows
    )
    edges.extend(relation_edges)
    ledger.extend(relation_ledger)
    relation_edge_count = len(relation_edges)

    reference_edges, reference_ledger = _content_provision_reference_edges(
        unit_by_entity,
        version_rows,
        nodes,
        snapshot_id,
    )
    edges.extend(reference_edges)
    ledger.extend(reference_ledger)

    nodes_rows = sorted(nodes.values(), key=lambda row: (row["entity_type"], row["entity_id"]))
    edges.sort(key=lambda row: row["edge_id"])
    ledger.sort(
        key=lambda row: (row.get("reason", ""), json.dumps(row, sort_keys=True, ensure_ascii=False))
    )
    validate_graph(nodes_rows, edges, snapshot_id, graph_role="CONTENT_QUERY_SCOPED")
    from labor_law_rag.retrieval.graph import validate_endpoint_links

    validate_endpoint_links(nodes_rows, edges, graph_role="CONTENT_QUERY_SCOPED")
    for path in (Path(project_root), Path(original_project_root)):
        if not path.is_dir():
            raise GraphMaterializationError(f"source root does not exist: {path}")
    source_roots = sorted({str(project_root), str(original_project_root)})
    output_rows = {
        "graph_nodes.jsonl": nodes_rows,
        "graph_edges.jsonl": edges,
        "adjacency_by_source.jsonl": _adjacency(edges, "source"),
        "adjacency_by_target.jsonl": _adjacency(edges, "target"),
        "rejected_and_unresolved_ledger.jsonl": ledger,
    }
    output_dir.mkdir(parents=True, exist_ok=True)
    if any(output_dir.iterdir()):
        raise GraphMaterializationError(
            "content graph output directory changed during materialization"
        )
    for name, rows in output_rows.items():
        _atomic_write(output_dir / name, _jsonl_bytes(rows))
    run = {
        "schema_version": 1,
        "graph_snapshot_id": snapshot_id,
        "snapshot_cutoff": snapshot_cutoff,
        "status": "SUCCEEDED",
        "graph_role": "CONTENT_QUERY_SCOPED",
        "logical_units_sha256": units_sha256,
        "source_roots": source_roots,
        "source_manifest_path": str(source_manifest_path),
        "scope_receipt_path": str(receipt_path),
        "corpus_manifest_path": str(receipt_path) if corpus_manifest_path is not None else None,
        "accepted_unknown_exclusions": receipt.get("unknown_count"),
        "input_hashes": dict(sorted(input_hashes.items())),
        "stage_paths": {name: str(path.resolve()) for name, path in stage_dirs.items()},
        "counts": {
            "nodes": len(nodes_rows),
            "edges": len(edges),
            "ledger": len(ledger),
            "relation_edges": relation_edge_count,
            "provision_reference_edges": len(reference_edges),
            "node_type": {
                entity_type: sum(row["entity_type"] == entity_type for row in nodes_rows)
                for entity_type in sorted(_NODE_TYPES)
            },
            "edge_type": {
                edge_type: sum(row["edge_type"] == edge_type for row in edges)
                for edge_type in sorted(_EDGE_TYPES)
            },
        },
    }
    run["output_sha256"] = {name: _sha256(output_dir / name) for name in output_rows}
    _atomic_write(
        output_dir / "manifest.json",
        (json.dumps(run, ensure_ascii=False, indent=2) + "\n").encode(),
    )
    _atomic_write(
        output_dir / "run.json", (json.dumps(run, ensure_ascii=False, indent=2) + "\n").encode()
    )
    return run


def materialize_graph(
    input_root: Path,
    output_dir: Path,
    snapshot_cutoff: str,
    *,
    allow_partial: bool = False,
    demo_only: bool = False,
    manifest_path: Path | None = None,
    normative_gate_path: Path | None = None,
    project_root: Path | None = None,
) -> dict[str, Any]:
    """Tạo graph snapshot từ lineage offline đã đóng dấu."""
    input_root = Path(input_root).resolve()
    output_dir = Path(output_dir)
    if allow_partial and demo_only:
        raise GraphMaterializationError("--demo-only cannot be combined with --allow-partial")
    if demo_only and output_dir.exists():
        if not output_dir.is_dir():
            raise GraphMaterializationError("demo output path must be a directory")
        existing_files = list(output_dir.iterdir())
        if existing_files:
            existing_run_path = output_dir / "run.json"
            if not existing_run_path.is_file():
                raise GraphMaterializationError(
                    "demo output directory contains files without a DEMO_ONLY run manifest"
                )
            existing_run = _read_run(existing_run_path)
            if (
                existing_run.get("graph_role") != "DEMO_ONLY"
                or existing_run.get("demo_only") is not True
                or existing_run.get("snapshot_cutoff") != snapshot_cutoff
            ):
                raise GraphMaterializationError(
                    "demo output directory contains a non-demo graph or another snapshot"
                )
    root = _project_root(input_root, project_root)
    snapshot_id = _snapshot_id(snapshot_cutoff)
    stage_runs: dict[str, dict[str, Any]] = {}
    blocked: list[str] = []
    input_hashes: dict[str, str] = {}
    if normative_gate_path is not None:
        normative_gate_path = Path(normative_gate_path).resolve()
    normative_gate = None
    if not demo_only:
        if normative_gate_path is None:
            normative_gate_path = input_root / "normative_closure" / "normative_gate.json"
        try:
            normative_gate, input_hashes = _verify_normative_gate(
                normative_gate_path, root, snapshot_cutoff
            )
        except GraphMaterializationError as error:
            if not allow_partial:
                raise
            blocked.append(str(error))

    for stage in _REQUIRED_STAGES:
        run_path = input_root / stage / "run.json"
        run = _read_run(run_path)
        stage_runs[stage] = run
        run_relative = run_path.relative_to(root).as_posix()
        run_sha256 = _sha256(run_path)
        input_hashes[run_relative] = run_sha256
        if normative_gate is not None and (
            normative_gate["input_hashes"].get(run_relative) != run_sha256
        ):
            blocked.append(f"{stage}: run is not bound by normative_gate")
        if normative_gate is not None and run.get("catalog_sha256") != normative_gate.get(
            "catalog_sha256"
        ):
            blocked.append(f"{stage}:catalog_sha256 mismatch")
        if run.get("status") != "SUCCEEDED":
            blocked.append(f"{stage}:status={run.get('status')}")
        if run.get("snapshot_cutoff") != snapshot_cutoff:
            blocked.append(f"{stage}:snapshot_cutoff={run.get('snapshot_cutoff')}")
        outputs = run.get("output_sha256")
        if not isinstance(outputs, dict) or not outputs:
            blocked.append(f"{stage}:output_sha256 missing")
            continue
        for name, expected in outputs.items():
            output_path = run_path.parent / name
            if (
                not isinstance(name, str)
                or Path(name).name != name
                or not isinstance(expected, str)
                or not output_path.is_file()
                or _sha256(output_path) != expected
            ):
                blocked.append(f"{stage}:output checksum mismatch: {name}")
            else:
                output_relative = output_path.relative_to(root).as_posix()
                input_hashes[output_relative] = expected
                if normative_gate is not None and (
                    normative_gate["input_hashes"].get(output_relative) != expected
                ):
                    blocked.append(f"{stage}: output is not bound by normative_gate: {name}")
    catalog_hashes = {
        run.get("catalog_sha256") for run in stage_runs.values() if run.get("catalog_sha256")
    }
    if len(catalog_hashes) > 1:
        blocked.append("stage catalog_sha256 mismatch")
    if manifest_path is None:
        resolved_root = input_root.resolve()
        manifest_candidates = [
            root
            / "data"
            / "manifests"
            / (
                resolved_root.parents[1].name
                if resolved_root.name == "offline"
                else resolved_root.name
            )
            / "augmented"
            / f"official_sources_{snapshot_cutoff}.json",
            root
            / "data"
            / "manifests"
            / (
                resolved_root.parents[1].name
                if resolved_root.name == "offline"
                else resolved_root.name
            )
            / f"official_sources_{snapshot_cutoff}.json",
        ]
        manifest_path = next((path for path in manifest_candidates if path.exists()), None)
    manifest: dict[str, Any] = {}
    if manifest_path is not None:
        manifest = _read_manifest(Path(manifest_path), snapshot_cutoff)
        manifest_path = Path(manifest_path).resolve()
        input_hashes[manifest_path.relative_to(root).as_posix()] = _sha256(manifest_path)
        manifest_catalog = manifest.get("active_catalog_sha256") or manifest.get("catalog_sha256")
        if catalog_hashes and manifest_catalog not in catalog_hashes:
            blocked.append("manifest catalog_sha256 mismatch")
        if normative_gate is not None:
            if manifest_catalog != normative_gate.get("catalog_sha256"):
                blocked.append("manifest catalog_sha256 mismatch with normative_gate")
            manifest_relative = manifest_path.relative_to(root).as_posix()
            if (normative_gate.get("input_hashes") or {}).get(manifest_relative) != input_hashes[
                manifest_relative
            ]:
                blocked.append("manifest checksum is not bound by normative_gate")
    elif not allow_partial:
        blocked.append("source manifest missing")
    input_ready = not blocked
    if blocked and not allow_partial:
        raise GraphMaterializationError(
            "normative graph input gate is blocked: " + ", ".join(blocked)
        )

    artifact_records: dict[str, dict[str, Any]] = {
        aid: row
        for row in manifest.get("artifacts", [])
        if isinstance(row, dict) and isinstance((aid := row.get("artifact_id")), str)
    }
    nodes_by_key = _build_nodes(input_root, snapshot_cutoff, snapshot_id, artifact_records)
    edges, ledger = _build_edges(
        input_root,
        snapshot_cutoff,
        snapshot_id,
        nodes_by_key,
        input_ready=input_ready,
    )
    nodes = sorted(nodes_by_key.values(), key=lambda row: (row["entity_type"], row["entity_id"]))
    edges.sort(key=lambda row: row["edge_id"])
    ledger.sort(
        key=lambda row: (row.get("reason", ""), json.dumps(row, sort_keys=True, ensure_ascii=False))
    )
    validate_graph(nodes, edges, snapshot_id)
    if demo_only:
        for row in nodes + edges + ledger:
            row["demo_only"] = True

    output_dir.mkdir(parents=True, exist_ok=True)
    output_rows = {
        "graph_nodes.jsonl": nodes,
        "graph_edges.jsonl": edges,
        "adjacency_by_source.jsonl": _adjacency(edges, "source"),
        "adjacency_by_target.jsonl": _adjacency(edges, "target"),
        "rejected_and_unresolved_ledger.jsonl": ledger,
    }
    for name, rows in output_rows.items():
        _atomic_write(output_dir / name, _jsonl_bytes(rows))

    run = {
        "schema_version": 1,
        "graph_snapshot_id": snapshot_id,
        "snapshot_cutoff": snapshot_cutoff,
        "status": "SUCCEEDED" if input_ready and not allow_partial else "PARTIAL",
        "graph_role": (
            "DEMO_ONLY"
            if demo_only
            else ("NORMATIVE" if input_ready and not allow_partial else "AUDIT_ONLY")
        ),
        "demo_only": demo_only,
        "input_hashes": input_hashes,
        "blocked_inputs": blocked,
        "counts": {
            "nodes": len(nodes),
            "edges": len(edges),
            "ledger": len(ledger),
            "node_type": {
                entity_type: sum(row["entity_type"] == entity_type for row in nodes)
                for entity_type in sorted(_NODE_TYPES)
            },
        },
    }
    for name in _OUTPUTS:
        run.setdefault("output_sha256", {})[name] = _sha256(output_dir / name)
    _atomic_write(
        output_dir / "run.json", (json.dumps(run, ensure_ascii=False, indent=2) + "\n").encode()
    )
    return run


def main() -> None:
    parser = argparse.ArgumentParser(description="Materialize graph snapshot từ pipeline offline")
    parser.add_argument("input_root", type=Path)
    parser.add_argument("output_dir", type=Path)
    parser.add_argument("snapshot_cutoff")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--allow-partial", action="store_true")
    mode.add_argument("--demo-only", action="store_true", help="Tạo graph demo, không chứng nhận")
    parser.add_argument("--manifest", type=Path)
    parser.add_argument("--normative-gate", type=Path)
    parser.add_argument("--project-root", type=Path)
    args = parser.parse_args()
    try:
        run = materialize_graph(
            args.input_root,
            args.output_dir,
            args.snapshot_cutoff,
            allow_partial=args.allow_partial,
            demo_only=args.demo_only,
            manifest_path=args.manifest,
            normative_gate_path=args.normative_gate,
            project_root=args.project_root,
        )
    except GraphMaterializationError as exc:
        parser.error(str(exc))
    print(json.dumps(run, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
