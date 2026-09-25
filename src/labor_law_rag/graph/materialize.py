"""Materialize graph snapshot từ các output offline đã kiểm tra."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import tempfile
from collections import defaultdict
from collections.abc import Iterable
from pathlib import Path
from typing import Any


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
_EDGE_TYPES = frozenset(
    {
        "CONTAINS",
        "STRUCTURAL_PARENT",
        "HAS_VERSION",
        "ASSERTED_BY",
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
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _snapshot_id(snapshot_cutoff: str) -> str:
    return f"snapshot_{snapshot_cutoff}"


def _project_root(input_root: Path, project_root: Path | None) -> Path:
    if project_root is not None:
        return Path(project_root).resolve()
    resolved = input_root.resolve()
    if resolved.parent.name == "interim" and resolved.parent.parent.name == "data":
        return resolved.parents[2]
    if resolved.parent.name == "interim":
        return resolved.parent.parent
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
        or gate.get("normative_snapshot_status") != "READY"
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
    identity_dir = input_root / "identity" / snapshot_cutoff
    reconstruction_dir = input_root / "reconstruction" / snapshot_cutoff
    promotion_dir = input_root / "promotion" / snapshot_cutoff
    nodes: dict[tuple[str, str], dict[str, Any]] = {}
    for row in (artifact_records or {}).values():
        artifact = _artifact_node(row, snapshot_id)
        if artifact:
            _add_node(nodes, artifact, snapshot_id=snapshot_id)

    identity_documents = _read_jsonl(identity_dir / "documents.jsonl", required=True)
    for row in identity_documents:
        manifest_row = (artifact_records or {}).get(row.get("artifact_id"), {})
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
    source_type: str,
    source_id: object,
    target_type: str,
    target_id: object,
    *,
    snapshot_id: str,
    raw: dict[str, Any] | None = None,
    normative: bool = True,
) -> dict[str, Any] | None:
    if (
        edge_type not in _EDGE_TYPES
        or source_type not in _NODE_TYPES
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
    relation_dir = input_root / "relation_intervals" / snapshot_cutoff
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
        edge_type = _RELATION_TYPES.get(raw_type)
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
    nodes: list[dict[str, Any]], edges: list[dict[str, Any]], snapshot_id: str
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
    for edge in edges:
        if edge.get("snapshot_id") != snapshot_id:
            raise GraphMaterializationError("graph edge snapshot mismatch")
        if edge.get("edge_type") not in _EDGE_TYPES:
            raise GraphMaterializationError("unsupported graph edge type")
        source_key = (edge.get("source_entity_type"), edge.get("source_entity_id"))
        target_key = (edge.get("target_entity_type"), edge.get("target_entity_id"))
        if source_key not in node_keys or target_key not in node_keys:
            raise GraphMaterializationError("graph edge endpoint missing")
        if edge.get("normative_graph_eligible") is not True:
            raise GraphMaterializationError("non-normative edge in graph snapshot")
        if edge.get("verification_status") != "VERIFIED":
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
            required = ("artifact_id", "artifact_locator", "source_span_start", "source_span_end")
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
                raise GraphMaterializationError("normative edge missing provenance")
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
            normative_gate_path = (
                input_root / "normative_closure" / snapshot_cutoff / "normative_gate.json"
            )
        try:
            normative_gate, input_hashes = _verify_normative_gate(
                normative_gate_path, root, snapshot_cutoff
            )
        except GraphMaterializationError as error:
            if not allow_partial:
                raise
            blocked.append(str(error))

    for stage in _REQUIRED_STAGES:
        run_path = input_root / stage / snapshot_cutoff / "run.json"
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
            / resolved_root.name
            / "augmented"
            / f"official_sources_{snapshot_cutoff}.json",
            root
            / "data"
            / "manifests"
            / resolved_root.name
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

    artifact_records = {
        row.get("artifact_id"): row
        for row in manifest.get("artifacts", [])
        if isinstance(row, dict) and isinstance(row.get("artifact_id"), str)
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
        "normative_graph_status": (
            "NOT_CERTIFIED"
            if demo_only
            else ("READY" if input_ready and not allow_partial else "BLOCKED_INPUT_GATE")
        ),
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
