"""Dựng unit nội dung nội miền và giữ temporal eligibility riêng."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import tempfile
import uuid
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path

from labor_law_rag.cross_document.adjudication import _disk_jsonl_index
from labor_law_rag.ingestion.acquire import load_catalog
from labor_law_rag.parsing.source_text import project_source_segments
from labor_law_rag.parsing.vbpl import _sha256, _stable_id
from labor_law_rag.temporal.interval_coverage import unresolved_transition_ids
from labor_law_rag.temporal.promotion import (
    _atomic_outputs,
    _load_selected,
    _require_inputs,
    _run,
    _verified_output,
)

_OUTPUTS: tuple[str, ...] = ("logical_unit_decisions.jsonl", "logical_retrieval_units.jsonl")


def _utc_now() -> str:
    return datetime.now(UTC).isoformat()


def _verified_stage(
    directory: Path, label: str, catalog_sha256: str, names: tuple[str, ...], *, snapshot: str
) -> tuple[dict, dict[str, str], dict[str, list[dict]]]:
    run = _run(directory / "run.json", label)
    if run.get("catalog_sha256") != catalog_sha256 or run.get("snapshot_cutoff") != snapshot:
        raise ValueError(f"{label} không khớp catalog")
    checksums = {name: _verified_output(directory, run, name) for name in names}
    rows = {name: _load_selected(directory / name, "__all__") for name in names}
    return run, checksums, rows


def _unique(rows: list[dict], key: str, label: str) -> dict[str, dict]:
    result = {}
    for row in rows:
        value = row.get(key)
        if not isinstance(value, str) or value in result:
            raise ValueError(f"{label} có {key} thiếu hoặc trùng: {value}")
        result[value] = row
    return result


def _artifact_fields(artifacts: dict[str, dict], artifact_id: str | None) -> dict:
    if artifact_id is None or artifact_id not in artifacts:
        raise ValueError(f"artifact không thuộc catalog: {artifact_id}")
    artifact = artifacts[artifact_id]
    return {
        "artifact_id": artifact_id,
        "artifact_key": artifact.get("artifact_key"),
        "artifact_sha256": artifact.get("sha256"),
        "official_source_url": artifact.get("source_url"),
        "storage_path": artifact.get("storage_path"),
    }


def _artifact_ids(artifacts: dict[str, dict], entity: dict, primary_artifact_id: str) -> list[str]:
    values = [primary_artifact_id]
    values.extend(
        value for value in (entity.get("source_artifact_ids") or []) if isinstance(value, str)
    )
    for field in ("evidence", "source_segments"):
        values.extend(
            item["artifact_id"]
            for item in (entity.get(field) or [])
            if isinstance(item, dict) and isinstance(item.get("artifact_id"), str)
        )
    result = sorted(set(values))
    missing = [artifact_id for artifact_id in result if artifact_id not in artifacts]
    if missing:
        raise ValueError(f"artifact không thuộc catalog: {missing}")
    return result


def _source_locators(entity: dict) -> list[str]:
    values = []
    for field in ("source_locator", "artifact_locator"):
        if isinstance(entity.get(field), str):
            values.append(entity[field])
    for field in ("evidence", "source_segments"):
        values.extend(
            item[field_name]
            for item in (entity.get(field) or [])
            if isinstance(item, dict)
            for field_name in ("source_locator", "artifact_locator")
            if isinstance(item.get(field_name), str)
        )
    for source in [entity, *(entity.get("evidence") or [])]:
        if isinstance(source, dict):
            for field in ("source_span_segments", "source_context_segments"):
                values.extend(
                    item["locator"]
                    for item in (source.get(field) or [])
                    if isinstance(item, dict) and isinstance(item.get("locator"), str)
                )
    return list(dict.fromkeys(values))


def _source_span(entity: dict) -> dict | None:
    start = entity.get("normalized_text_span_start")
    end = entity.get("normalized_text_span_end")
    if not isinstance(start, int) or not isinstance(end, int):
        start = entity.get("source_span_start")
        end = entity.get("source_span_end")
    text = entity.get("source_span_text")
    if not any(value is not None for value in (start, end, text)):
        return None
    result = {
        "start": start,
        "end": end,
        "text": text,
    }
    content_hash = entity.get("source_content_hash") or entity.get("source_content_sha256")
    if isinstance(content_hash, str):
        result["content_hash"] = content_hash
    return result


def _provenance(
    artifacts: dict[str, dict],
    entity: dict,
    primary_artifact_id: str,
    *,
    content_origin: str,
) -> dict:
    result = _artifact_fields(artifacts, primary_artifact_id)
    result["artifact_ids"] = _artifact_ids(artifacts, entity, primary_artifact_id)
    locators = _source_locators(entity)
    if locators:
        result["source_locator"] = locators[0]
        result["source_locators"] = locators
        # Giữ alias để các consumer cũ đọc được output trong giai đoạn chuyển schema.
        result["artifact_locator"] = locators[0]
    source_content_hash = entity.get("source_content_hash") or entity.get("source_content_sha256")
    if source_content_hash is None:
        hashes = {
            row.get("source_content_hash") or row.get("source_content_sha256")
            for row in entity.get("evidence", [])
            if isinstance(row, dict)
            and row.get("artifact_id") == primary_artifact_id
            and (row.get("source_locator") or row.get("artifact_locator"))
            == result.get("source_locator")
        } - {None}
        if len(hashes) > 1:
            raise ValueError("source content checksum xung đột trong evidence cùng locator")
        source_content_hash = next(iter(hashes), None)
    if isinstance(source_content_hash, str):
        result["source_content_hash"] = source_content_hash
    source_span = _source_span(entity)
    if source_span is not None:
        result["source_span"] = source_span
    for field in ("source_span_segments", "source_context_segments"):
        if entity.get(field):
            result[field] = entity[field]
    result["content_origin"] = content_origin
    return result


def _source_content_verification(version: dict, text_raw: str, provenance: dict) -> dict | None:
    """Chuyển proof nội dung nếu checksum của version khớp text unit thực tế."""
    proof = version.get("source_content_verification")
    if not isinstance(proof, dict):
        return None
    indexes = proof.get("source_element_indexes")
    version_content_sha256 = hashlib.sha256(text_raw.encode("utf-8")).hexdigest()
    if (
        proof.get("status") != "SOURCE_CONTENT_VERIFIED"
        or proof.get("artifact_id") != provenance.get("artifact_id")
        or proof.get("artifact_sha256") != provenance.get("artifact_sha256")
        or proof.get("source_content_sha256") != provenance.get("source_content_hash")
        or proof.get("source_locator") != provenance.get("source_locator")
        or proof.get("version_content_sha256") != version_content_sha256
        or not isinstance(indexes, list)
        or not indexes
        or any(type(index) is not int or index < 0 for index in indexes)
        or proof.get("verification_basis") != "VALIDATED_STRUCTURE_STAGE_BINDING"
    ):
        return None
    return proof


def _bound_label(value: object, state: object) -> str:
    if isinstance(value, str):
        return value
    return state if isinstance(state, str) else "UNKNOWN"


def _temporal_eligible(version: dict, interval: dict) -> bool:
    """Cờ false tường minh chặn eligibility dù interval có nhãn chứng nhận."""
    if (
        version.get("normative_temporal_query_eligible") is False
        or interval.get("normative_temporal_query_eligible") is False
    ):
        return False
    interval_temporal_proof = interval.get("verification_status") in {
        "VERIFIED_BOUNDED",
        "VERIFIED_BOUNDED_OFFICIAL_DOCUMENT_EXPIRY",
        "VERIFIED_BOUNDED_REVIEWED_SOURCE_REPLACEMENT",
        "OPEN_ENDED_VERIFIED",
    }
    if not (
        (
            version.get("normative_temporal_query_eligible") is True
            and interval.get("normative_temporal_query_eligible") is True
        )
        or interval_temporal_proof
    ):
        return False
    if interval.get("start_bound_state") != "KNOWN" or not isinstance(
        interval.get("valid_from"), str
    ):
        return False
    return (
        interval.get("end_bound_state") == "KNOWN"
        and isinstance(interval.get("valid_to"), str)
        and interval["valid_from"] < interval["valid_to"]
    ) or (
        interval.get("end_bound_state") == "OPEN_ENDED_VERIFIED"
        and interval.get("valid_to") is None
        and interval.get("verification_status") == "OPEN_ENDED_VERIFIED"
    )


def _document_label(document: dict | None) -> str:
    if document is None:
        raise ValueError("không tìm thấy document cho retrieval unit")
    number = document.get("number_normalized") or document.get("number_raw") or "KHÔNG SỐ"
    return f"{number} — {document.get('title') or 'Không có tiêu đề'}"


def _documents(rows: list[dict]) -> dict[str, dict]:
    """Chọn một alias ổn định cho mỗi document identity đã được upstream hợp nhất."""

    documents = {}
    for row in rows:
        document_id = row.get("document_id")
        if not isinstance(document_id, str):
            raise TypeError("document thiếu document_id")
        current = documents.get(document_id)
        rank = (
            not row.get("is_canonical", False),
            row.get("number_normalized") or row.get("number_raw") or "",
            row.get("title") or "",
            row.get("document_candidate_id") or "",
        )
        if current is None or rank < current[0]:
            documents[document_id] = (rank, row)
    return {document_id: item[1] for document_id, item in documents.items()}


def _provision_label(provision: dict, documents: dict[str, dict]) -> str:
    document_id = provision.get("document_id")
    document_label = _document_label(
        documents.get(document_id) if isinstance(document_id, str) else None
    )
    path = " > ".join(provision.get("path_raw") or [])
    return f"{document_label} — {path}" if path else document_label


def _entity_label(
    entity_id: str,
    documents: dict[str, dict],
    provisions: dict[str, dict],
    versions: dict[str, dict],
) -> str:
    if entity_id in documents:
        return _document_label(documents[entity_id])
    provision = provisions.get(entity_id)
    if provision is not None:
        return _provision_label(provision, documents)
    version = versions.get(entity_id)
    if version is not None:
        provision_id = version.get("provision_id")
        provision = provisions.get(provision_id) if isinstance(provision_id, str) else None
        if provision is not None:
            return f"{_provision_label(provision, documents)} [version:{entity_id}]"
    raise ValueError(f"không tìm thấy endpoint cho retrieval unit: {entity_id}")


def source_structure_context(node: dict, provenance: dict, text_raw: str) -> list[dict]:
    """Lấy heading và nội dung trực tiếp có nguồn; không lấy version cha đã ghép hậu duệ."""
    if (
        not provenance.get("source_content_hash")
        or node.get("artifact_id") != provenance.get("artifact_id")
        or node.get("source_content_sha256") != provenance.get("source_content_hash")
    ):
        return []
    base = {
        "node_candidate_id": node["node_candidate_id"],
        "document_id": node["document_id"],
        "artifact_id": node["artifact_id"],
        "artifact_sha256": provenance["artifact_sha256"],
        "source_content_sha256": node["source_content_sha256"],
        "verification_basis": "SOURCE_BOUND_STRUCTURE",
    }
    parts = []
    heading = node.get("heading_text")
    if heading:
        if (
            not isinstance(heading, str)
            or not node.get("source_element_indexes")
            or not node.get("source_locator")
        ):
            raise ValueError("heading cấu trúc thiếu locator/phần tử nguồn")
        parts.append(
            {
                **base,
                "kind": "HEADING",
                "text": heading,
                "source_locator": node["source_locator"],
                "source_element_indexes": node["source_element_indexes"],
            }
        )
    direct = node.get("direct_content")
    if direct is not None and not isinstance(direct, str):
        raise ValueError("lời dẫn cấu trúc phải là text")
    if direct and direct not in text_raw and text_raw not in direct:
        if hashlib.sha256(direct.encode()).hexdigest() != node.get("direct_content_sha256"):
            raise ValueError("lời dẫn cấu trúc sai checksum")
        segments = node.get("direct_content_segments") or []
        if not segments or [s.get("element_index") for s in segments] != node.get(
            "direct_content_element_indexes"
        ):
            raise ValueError("lời dẫn cấu trúc thiếu ánh xạ phần tử nguồn")
        projected = project_source_segments(node, 0, len(direct))
        parts.append(
            {
                **base,
                "kind": "DIRECT_CONTENT",
                "text": direct,
                "source_element_indexes": node["direct_content_element_indexes"],
                "source_segments": projected,
            }
        )
    selected = []
    for part in parts:
        text = part["text"]
        if (
            text not in text_raw
            and text_raw not in text
            and not any(text in prior["text"] for prior in selected)
        ):
            selected = [prior for prior in selected if prior["text"] not in text]
            selected.append(part)
    return selected


def _provision_source_context(provision, provenance, text_raw, structures):
    """Dùng cùng chuỗi node nguồn cho biểu diễn index và ngữ cảnh online."""
    node = structures.get(provision.get("source_node_candidate_id"))
    chain, seen = [], set()
    while node is not None:
        candidate_id = node["node_candidate_id"]
        if candidate_id in seen:
            raise ValueError("chuỗi ngữ cảnh cấu trúc có vòng lặp")
        seen.add(candidate_id)
        if (
            node.get("document_id") != provision["document_id"]
            or node.get("artifact_id") != provenance.get("artifact_id")
            or node.get("source_content_sha256") != provenance.get("source_content_hash")
        ):
            break
        chain.append(node)
        parent = structures.get(node.get("parent_node_candidate_id"))
        if parent is not None and node["structure_path"][:-1] != parent["structure_path"]:
            raise ValueError("chuỗi ngữ cảnh không khớp đường cấu trúc")
        node = parent
    selected = []
    for node in reversed(chain):
        for part in source_structure_context(node, provenance, text_raw):
            if not any(part["text"] in prior["text"] for prior in selected):
                selected = [prior for prior in selected if prior["text"] not in part["text"]]
                selected.append(part)
    return selected


def _unit(
    *,
    source_type: str,
    source_id: str,
    unit_type: str,
    header_lines: list[str],
    text_raw: str,
    provenance: dict,
    temporal: dict,
    snapshot_cutoff: str,
    verification_status: str,
    normative_retrieval_eligible: bool,
    source_content_verification: dict | None = None,
) -> dict:
    context_header = "\n".join(header_lines)
    retrieval_text = f"{context_header}\n[TEXT] {text_raw}"
    return {
        "unit_id": _stable_id("logical-unit", source_type, source_id),
        "snapshot_cutoff": snapshot_cutoff,
        "source_entity_type": source_type,
        "source_entity_id": source_id,
        "unit_type": unit_type,
        "context_header": context_header,
        "text_raw": text_raw,
        "retrieval_text": retrieval_text,
        "content_hash": hashlib.sha256(retrieval_text.encode("utf-8")).hexdigest(),
        "verification_status": verification_status,
        "normative_retrieval_eligible": normative_retrieval_eligible,
        "provenance": provenance,
        "temporal": temporal,
        "chunker_version": "logical-structure-v2",
        **(
            {"source_content_verification": source_content_verification}
            if source_content_verification is not None
            else {}
        ),
    }


def with_source_structure_context(unit: dict, provision: dict, structures: dict) -> dict:
    """Đổi riêng biểu diễn index; giữ identity, nguyên văn, provenance và quyết định temporal."""
    if unit.get("source_entity_type") != "PROVISION_VERSION":
        return unit
    header, marker, _ = unit["context_header"].partition("\n[STRUCTURAL_CONTEXT]\n")
    if marker and unit.get("chunker_version") != "logical-structure-v3":
        raise ValueError("header cấu trúc không thuộc schema đã biết")
    if unit["retrieval_text"] != f"{unit['context_header']}\n[TEXT] {unit['text_raw']}":
        raise ValueError("retrieval_text không khớp header/nguyên văn")
    if unit["content_hash"] != hashlib.sha256(unit["retrieval_text"].encode()).hexdigest():
        raise ValueError("retrieval_text không khớp content_hash")
    parts = _provision_source_context(provision, unit["provenance"], unit["text_raw"], structures)
    if not parts:
        if marker:
            raise ValueError("ngữ cảnh cũ không còn binding nguồn")
        return unit
    header += "\n[STRUCTURAL_CONTEXT]\n" + "\n".join(part["text"] for part in parts)
    text = f"{header}\n[TEXT] {unit['text_raw']}"
    return {
        **unit,
        "context_header": header,
        "retrieval_text": text,
        "content_hash": hashlib.sha256(text.encode()).hexdigest(),
        "structural_context_sources": parts,
        "chunker_version": "logical-structure-v3",
    }


def _snapshot_source_versions(article_units, versions, provisions):
    """Lấy cùng Điều vật lý với corpus đối chứng, không dùng nhãn domain hoặc gold."""

    def anchor(version):
        provision = provisions.get(version.get("provision_id"))
        if provision is None or not isinstance(provision.get("path_raw"), list):
            raise ValueError("snapshot thiếu identity/path của version nguồn")
        path = provision["path_raw"]
        index = next((i for i, part in enumerate(path) if part.startswith("ARTICLE:")), None)
        artifact = version.get("artifact_id")
        if not isinstance(artifact, str) or not artifact:
            raise ValueError("snapshot thiếu artifact nguồn")
        return (artifact, *path[: index + 1]) if index is not None else None

    anchors, unresolved = set(), set()
    for unit in article_units:
        provenance = unit.get("provenance") or {}
        members = provenance.get("source_version_ids")
        if (
            unit.get("verification_status") != "B0_SOURCE_BOUND_CONTENT"
            or not isinstance(members, list)
            or not members
            or any(not isinstance(value, str) or not value for value in members)
        ):
            raise ValueError("roster Điều snapshot chưa có binding nguồn")
        artifacts = {provenance.get("artifact_id"), *provenance.get("artifact_ids", [])}
        artifacts.update(row.get("artifact_id") for row in provenance.get("artifact_bindings", []))
        for version_id in members:
            version = versions.get(version_id)
            if version is None:
                unresolved.add(version_id)
                continue
            if version.get("artifact_id") not in artifacts:
                raise ValueError("roster Điều khác artifact nguồn của version")
            value = anchor(version)
            if value is not None:
                anchors.add(value)
    selected = {
        version_id for version_id, version in versions.items() if anchor(version) in anchors
    }
    return selected, sorted(unresolved)


def build_logical_units(
    catalog_path: str | Path,
    source_manifest_path: str | Path,
    identity_dir: str | Path,
    reconstruction_dir: str | Path,
    domain_scope_dir: str | Path,
    domain_boundary_dir: str | Path,
    relation_intervals_dir: str | Path,
    output_dir: str | Path,
    *,
    transitions_dir: str | Path | None = None,
    structure_dir: str | Path | None = None,
    snapshot_article_units_path: str | Path | None = None,
) -> dict:
    """Giữ nội dung có nguồn; phần temporal chưa rõ không đủ điều kiện normative."""

    started_at = _utc_now()
    catalog, catalog_sha256 = load_catalog(catalog_path)
    snapshot = catalog["snapshot_cutoff"]
    source_manifest_path = Path(source_manifest_path)
    source_manifest = json.loads(source_manifest_path.read_text(encoding="utf-8"))
    if (
        not isinstance(source_manifest, dict)
        or source_manifest.get("snapshot_cutoff") != snapshot
        or source_manifest.get("active_catalog_sha256") != catalog_sha256
        or not isinstance(source_manifest.get("artifacts"), list)
    ):
        raise ValueError("source manifest không khớp snapshot")
    source_manifest_sha256 = _sha256(source_manifest_path)
    identity_dir = Path(identity_dir)
    reconstruction_dir = Path(reconstruction_dir)
    domain_scope_dir = Path(domain_scope_dir)
    domain_boundary_dir = Path(domain_boundary_dir)
    relation_intervals_dir = Path(relation_intervals_dir)
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    _, identity_checksums, identity_rows = _verified_stage(
        identity_dir, "identity", catalog_sha256, ("documents.jsonl",), snapshot=snapshot
    )
    reconstruction_names = ["provision_identities.jsonl"]
    if (reconstruction_dir / "provision_versions.jsonl").exists():
        reconstruction_names.extend(("provision_versions.jsonl", "effectivity_intervals.jsonl"))
    reconstruction_run, reconstruction_checksums, reconstruction_rows = _verified_stage(
        reconstruction_dir,
        "reconstruction",
        catalog_sha256,
        tuple(reconstruction_names),
        snapshot=snapshot,
    )
    source_versions = {}
    structures = {}
    structure_checksums = {}
    structure_content_hashes = {}
    if "structure_candidates" in reconstruction_run.get("inputs", {}) and structure_dir is None:
        raise ValueError("logical units thiếu structure cùng lineage để xác minh nội dung base")
    if structure_dir is not None:
        from labor_law_rag.temporal.reconstruct import verify_source_snapshot_versions

        _, structure_checksums, structure_rows = _verified_stage(
            Path(structure_dir),
            "structure",
            catalog_sha256,
            ("structure_candidates.jsonl",),
            snapshot=snapshot,
        )
        _require_inputs(
            reconstruction_run,
            {"structure_candidates": structure_checksums["structure_candidates.jsonl"]},
            "logical source content",
        )
        source_versions = verify_source_snapshot_versions(
            Path(structure_dir) / "structure_candidates.jsonl",
            reconstruction_rows["provision_identities.jsonl"],
            reconstruction_rows.get("provision_versions.jsonl", []),
        )
        structures = _unique(
            structure_rows["structure_candidates.jsonl"], "node_candidate_id", "structure"
        )
        for node in structure_rows["structure_candidates.jsonl"]:
            key = (node["artifact_id"], node["source_locator"])
            digest = node["source_content_sha256"]
            if key in structure_content_hashes and structure_content_hashes[key] != digest:
                raise ValueError("structure source checksum xung đột cùng artifact/locator")
            structure_content_hashes[key] = digest
    scope_names = [
        "domain_normative_legislative_actions.jsonl",
        "provision_domain_decisions.jsonl",
    ]
    scope_names = [name for name in scope_names if (domain_scope_dir / name).exists()]
    scope_run, scope_checksums, scope_rows = _verified_stage(
        domain_scope_dir, "domain scope", catalog_sha256, tuple(scope_names), snapshot=snapshot
    )
    boundary_names = [
        "boundary_normative_legislative_actions.jsonl",
        "domain_temporal_provision_versions.jsonl",
        "domain_temporal_effectivity_intervals.jsonl",
    ]
    if (domain_boundary_dir / "boundary_provision_domain_decisions.jsonl").exists():
        boundary_names.append("boundary_provision_domain_decisions.jsonl")
    boundary_run, boundary_checksums, boundary_rows = _verified_stage(
        domain_boundary_dir,
        "domain boundary",
        catalog_sha256,
        tuple(boundary_names),
        snapshot=snapshot,
    )
    relation_run, relation_checksums, relation_rows = _verified_stage(
        relation_intervals_dir,
        "relation intervals",
        catalog_sha256,
        ("normative_domain_relations.jsonl",),
        snapshot=snapshot,
    )
    _require_inputs(
        reconstruction_run,
        {"identity_documents": identity_checksums["documents.jsonl"]},
        "logical reconstruction",
    )
    reconstruction_bindings = {
        "reconstruction_" + name: digest
        for name, digest in reconstruction_checksums.items()
        if name != "effectivity_intervals.jsonl"
    }
    _require_inputs(
        scope_run,
        {"identity_documents": identity_checksums["documents.jsonl"], **reconstruction_bindings},
        "logical domain scope",
    )
    _require_inputs(
        boundary_run,
        {
            "identity_documents.jsonl": identity_checksums["documents.jsonl"],
            **reconstruction_bindings,
        },
        "logical domain boundary",
    )
    if "provision_domain_decisions.jsonl" in scope_checksums:
        _require_inputs(
            boundary_run,
            {
                "domain_scope_provision_decisions.jsonl": scope_checksums[
                    "provision_domain_decisions.jsonl"
                ]
            },
            "logical provision scope",
        )
    _require_inputs(
        relation_run,
        {
            alias: reconstruction_checksums[name]
            for alias, name in (
                ("reconstruction_versions", "provision_versions.jsonl"),
                ("reconstruction_intervals", "effectivity_intervals.jsonl"),
            )
            if name in reconstruction_checksums
        },
        "logical relation intervals",
    )
    if "source_manifest.json" in relation_run.get("inputs", {}):
        _require_inputs(
            relation_run,
            {"source_manifest.json": source_manifest_sha256},
            "logical relation source manifest",
        )
    transitions_by_provision = {}
    transition_checksums = {}
    transition_binding = boundary_run.get("inputs", {}).get(
        "transition_provision_transition_candidates.jsonl"
    )
    if transition_binding is not None and transitions_dir is None:
        raise ValueError("logical units thiếu transitions cùng lineage của domain boundary")
    if transitions_dir is not None:
        _, transition_checksums, transition_rows = _verified_stage(
            Path(transitions_dir),
            "transitions",
            catalog_sha256,
            ("provision_transition_candidates.jsonl",),
            snapshot=snapshot,
        )
        _require_inputs(
            boundary_run,
            {
                "transition_provision_transition_candidates.jsonl": transition_checksums[
                    "provision_transition_candidates.jsonl"
                ]
            },
            "logical transition chain",
        )
        for transition in transition_rows["provision_transition_candidates.jsonl"]:
            transitions_by_provision.setdefault(transition["provision_id"], []).append(transition)
    if (
        boundary_run.get("inputs", {}).get("domain_scope_normative_actions.jsonl")
        != scope_checksums["domain_normative_legislative_actions.jsonl"]
        or relation_run.get("inputs", {}).get("domain_temporal_intervals")
        != boundary_checksums["domain_temporal_effectivity_intervals.jsonl"]
    ):
        raise ValueError("dependency checksum của logical unit không khớp")

    documents = _documents(identity_rows["documents.jsonl"])
    artifacts = _unique(source_manifest["artifacts"], "artifact_id", "artifact")
    versions = _unique(
        boundary_rows["domain_temporal_provision_versions.jsonl"], "version_id", "version"
    )
    intervals = _unique(
        boundary_rows["domain_temporal_effectivity_intervals.jsonl"], "version_id", "interval"
    )
    if set(versions) != set(intervals):
        raise ValueError("version và interval nội miền không khép kín")
    # Base versions tạo thành corpus nội dung độc lập với đường transition.
    # Temporal eligibility vẫn được lưu riêng và chỉ C1/P1 dùng làm hard filter.
    base_intervals: dict[str, dict] = {}
    if "provision_versions.jsonl" in reconstruction_rows:
        base_intervals = _unique(
            reconstruction_rows["effectivity_intervals.jsonl"], "version_id", "base interval"
        )
        domain_provision_ids = {
            row["provision_id"]
            for row in scope_rows.get("provision_domain_decisions.jsonl", [])
            if row.get("labor_domain_eligible") is True
        }
        for version in reconstruction_rows["provision_versions.jsonl"]:
            if (
                version.get("provision_id") in domain_provision_ids
                and isinstance(version.get("version_id"), str)
                and version["version_id"] not in versions
            ):
                versions[version["version_id"]] = version
                interval = base_intervals.get(
                    version["version_id"],
                    {
                        "version_id": version["version_id"],
                        "valid_from": None,
                        "valid_to": None,
                        "start_bound_state": "UNKNOWN",
                        "end_bound_state": "UNKNOWN",
                        "normative_temporal_query_eligible": False,
                    },
                )
                intervals[version["version_id"]] = interval
    normative_scope_version_ids = set(versions)
    snapshot_checksums, snapshot_unresolved, snapshot_only_ids = {}, [], set()
    if snapshot_article_units_path is not None:
        article_path = Path(snapshot_article_units_path)
        if (
            article_path.name != "logical_retrieval_units.jsonl"
            or not source_versions
            or "provision_versions.jsonl" not in reconstruction_rows
        ):
            raise ValueError("snapshot cần roster Điều và cấu trúc nguồn đã xác minh")
        _, snapshot_checksums, snapshot_rows = _verified_stage(
            article_path.parent,
            "snapshot article inventory",
            catalog_sha256,
            (article_path.name,),
            snapshot=snapshot,
        )
        base_versions = _unique(
            reconstruction_rows["provision_versions.jsonl"], "version_id", "snapshot source version"
        )
        base_provisions = _unique(
            reconstruction_rows["provision_identities.jsonl"],
            "provision_id",
            "snapshot source identity",
        )
        selected, snapshot_unresolved = _snapshot_source_versions(
            snapshot_rows[article_path.name],
            base_versions,
            base_provisions,
        )
        snapshot_unresolved = [
            version_id for version_id in snapshot_unresolved if version_id not in versions
        ]
        snapshot_only_ids = selected - versions.keys()
        if snapshot_only_ids - source_versions.keys():
            raise ValueError("snapshot có version chưa kiểm nội dung với cấu trúc nguồn")
        for version_id in sorted(snapshot_only_ids):
            versions[version_id] = base_versions[version_id]
            intervals[version_id] = base_intervals[version_id]
    action_rows = (
        scope_rows["domain_normative_legislative_actions.jsonl"]
        + boundary_rows["boundary_normative_legislative_actions.jsonl"]
    )
    actions: dict[str, dict] = {}
    for row in action_rows:
        action_id = row.get("action_id")
        if not isinstance(action_id, str):
            raise TypeError(f"action có action_id không hợp lệ: {row}")
        if action_id not in actions:
            actions[action_id] = row | {"version_transitions": []}
        else:
            for field in (
                "action_type",
                "target_entity_type",
                "target_entity_id",
                "asserted_by_provision_id",
                "effective_date",
                "artifact_id",
            ):
                if actions[action_id].get(field) != row.get(field):
                    raise ValueError(f"action trùng nhưng metadata mâu thuẫn: {action_id}")
        transition = {field: row.get(field) for field in ("creates_version_id", "ends_version_id")}
        if transition not in actions[action_id]["version_transitions"]:
            actions[action_id]["version_transitions"].append(transition)
    relations = _unique(
        relation_rows["normative_domain_relations.jsonl"], "relation_id", "relation"
    )

    wanted_provisions = {row["provision_id"] for row in versions.values()} | {
        row["asserted_by_provision_id"] for row in actions.values()
    }
    boundary_provisions = {
        row["provision_id"]: row
        for row in boundary_rows.get("boundary_provision_domain_decisions.jsonl", [])
        if isinstance(row.get("provision_id"), str)
    }
    provision_rows = {}
    remaining_provisions = set()
    for provision_id in wanted_provisions:
        if provision_id in boundary_provisions:
            provision_rows[provision_id] = boundary_provisions[provision_id]
        else:
            remaining_provisions.add(provision_id)

    if remaining_provisions:
        provision_path = reconstruction_dir / "provision_identities.jsonl"
        with _disk_jsonl_index(
            provision_path, "provision identity", "provision_id", ValueError
        ) as (
            index,
            _,
        ):
            for provision_id in sorted(remaining_provisions):
                found = index.execute(
                    "SELECT payload FROM records WHERE key = ?", (provision_id,)
                ).fetchone()
                if found is None:
                    raise ValueError(f"không tìm thấy provision identity: {provision_id}")
                provision_rows[provision_id] = json.loads(found[0])

    open_ended_version_ids = {
        version_id
        for version_id, interval in intervals.items()
        if interval.get("end_bound_state") == "OPEN_ENDED_VERIFIED"
    }

    decisions: list[dict] = []
    units: list[dict] = []
    for version_id, version in sorted(versions.items()):
        interval = intervals[version_id]
        blockers = unresolved_transition_ids(
            interval, transitions_by_provision.get(version["provision_id"], [])
        )
        temporal_eligible = (
            version_id in normative_scope_version_ids
            and _temporal_eligible(version, interval)
            and not blockers
        )
        content_eligible = bool(
            (version.get("text_raw") or version.get("text_normalized"))
            and (
                isinstance(version.get("artifact_id"), str)
                or any(
                    isinstance(row.get("artifact_id"), str) for row in version.get("evidence", [])
                )
            )
        )
        eligible = content_eligible
        unit_id = _stable_id("logical-unit", "PROVISION_VERSION", version_id) if eligible else None
        decisions.append(
            {
                "decision_id": _stable_id("logical-unit-decision", "PROVISION_VERSION", version_id),
                "source_entity_type": "PROVISION_VERSION",
                "source_entity_id": version_id,
                "decision": "INCLUDED" if eligible else "EXCLUDED_CONTENT_UNVERIFIED",
                "reason": "CONTENT_SOURCE_BOUND" if eligible else "MISSING_CONTENT_OR_PROVENANCE",
                "unit_id": unit_id,
                "content_retrieval_eligible": eligible,
                "normative_retrieval_eligible": temporal_eligible,
                "blocking_transition_candidate_ids": blockers,
            }
        )
        if not eligible:
            continue
        provision = provision_rows[version["provision_id"]]
        artifact_id = version.get("artifact_id")
        if artifact_id is None and version.get("evidence"):
            artifact_id = version["evidence"][0].get("artifact_id")
        if not isinstance(artifact_id, str) or not artifact_id:
            raise ValueError(f"version đủ điều kiện nhưng thiếu artifact_id: {version_id}")
        text_raw = version.get("text_raw")
        content_origin = "RAW"
        if not isinstance(text_raw, str) or not text_raw.strip():
            text_raw = version.get("text_normalized")
            content_origin = "NORMALIZED"
        if not isinstance(text_raw, str) or not text_raw.strip():
            raise ValueError(f"version đủ điều kiện nhưng thiếu nội dung: {version_id}")
        if version_id in source_versions:
            source_version = source_versions[version_id]
            version = version | {
                "source_content_verification": {
                    "status": "SOURCE_CONTENT_VERIFIED",
                    "artifact_id": source_version["artifact_id"],
                    "artifact_sha256": artifacts[source_version["artifact_id"]]["sha256"],
                    "source_content_sha256": source_version["source_content_sha256"],
                    "version_content_sha256": source_version["content_hash"],
                    "source_locator": source_version["artifact_locator"],
                    "source_element_indexes": source_version["source_element_indexes"],
                    "verification_basis": "VALIDATED_STRUCTURE_STAGE_BINDING",
                }
            }
        start_bound_state = interval.get("start_bound_state", "UNKNOWN")
        end_bound_state = interval.get("end_bound_state", "UNKNOWN")
        interval_verification_status = interval.get("verification_status") or "UNKNOWN"
        legal_interval = {
            "valid_from": interval.get("valid_from"),
            "valid_to": interval.get("valid_to"),
            "start_bound_state": start_bound_state,
            "end_bound_state": end_bound_state,
            "verification_status": interval_verification_status,
        }
        provenance = _provenance(artifacts, version, artifact_id, content_origin=content_origin)
        if "source_content_hash" not in provenance:
            digest = structure_content_hashes.get((artifact_id, provenance.get("source_locator")))
            if digest is not None:
                provenance["source_content_hash"] = digest
        units.append(
            with_source_structure_context(
                _unit(
                    source_type="PROVISION_VERSION",
                    source_id=version_id,
                    unit_type="PROVISION_VERSION",
                    header_lines=[
                        f"[DOCUMENT] {_document_label(documents.get(provision['document_id']))}",
                        f"[STRUCTURE] {' > '.join(provision.get('path_raw') or [])}",
                        "[UNIT_TYPE] PROVISION_VERSION",
                        f"[VALID_FROM] {_bound_label(interval.get('valid_from'), start_bound_state)}",
                        f"[VALID_TO] {_bound_label(interval.get('valid_to'), end_bound_state)}",
                        f"[START_BOUND_STATE] {start_bound_state}",
                        f"[END_BOUND_STATE] {end_bound_state}",
                    ],
                    text_raw=text_raw,
                    provenance=provenance,
                    temporal={
                        "legal_interval": legal_interval,
                        "end_bound_source": interval.get("end_bound_source"),
                        "end_bound_artifact_id": interval.get("end_bound_artifact_id"),
                        "end_bound_artifact_locator": interval.get("end_bound_artifact_locator"),
                        "closure_basis": interval.get("closure_basis"),
                        "closure_verified_through": interval.get("closure_verified_through"),
                        "closure_certificate_id": interval.get("closure_certificate_id"),
                        "normative_temporal_query_eligible": temporal_eligible,
                        "content_retrieval_eligible": True,
                        "blocking_transition_candidate_ids": blockers,
                        "eligibility_reason": "UPSTREAM_TRANSITION_CHAIN_UNRESOLVED"
                        if blockers
                        else None,
                    },
                    snapshot_cutoff=snapshot,
                    verification_status=str(version.get("verification_status") or "UNKNOWN"),
                    normative_retrieval_eligible=temporal_eligible,
                    source_content_verification=_source_content_verification(
                        version,
                        text_raw,
                        provenance,
                    ),
                ),
                provision,
                structures,
            )
        )

    for action_id, action in sorted(actions.items()):
        if (
            action.get("normative_graph_eligible") is not True
            or action.get("effective_date_bound_state") != "KNOWN"
            or not isinstance(action.get("effective_date"), str)
        ):
            raise ValueError(f"action nội miền không đủ điều kiện: {action_id}")
        provision = provision_rows[action["asserted_by_provision_id"]]
        unit_id = _stable_id("logical-unit", "LEGISLATIVE_ACTION", action_id)
        decisions.append(
            {
                "decision_id": _stable_id("logical-unit-decision", "LEGISLATIVE_ACTION", action_id),
                "source_entity_type": "LEGISLATIVE_ACTION",
                "source_entity_id": action_id,
                "decision": "INCLUDED",
                "reason": "VERIFIED_DOMAIN_ACTION",
                "unit_id": unit_id,
                "normative_retrieval_eligible": True,
            }
        )
        units.append(
            _unit(
                source_type="LEGISLATIVE_ACTION",
                source_id=action_id,
                unit_type="LEGISLATIVE_ACTION",
                header_lines=[
                    f"[DOCUMENT] {_document_label(documents.get(provision['document_id']))}",
                    f"[STRUCTURE] {' > '.join(provision.get('path_raw') or [])}",
                    "[UNIT_TYPE] LEGISLATIVE_ACTION",
                    f"[ACTION_TYPE] {action['action_type']}",
                    f"[TARGET] {_entity_label(action['target_entity_id'], documents, provision_rows, versions)}",
                    f"[EVENT_DATE] {action.get('event_date') or 'UNKNOWN'}",
                    f"[EFFECTIVE_DATE] {action['effective_date']}",
                ],
                text_raw=" ".join(action["affected_span"]),
                provenance=_provenance(
                    artifacts,
                    action,
                    action["artifact_id"],
                    content_origin="SOURCE_SPAN",
                ),
                temporal={
                    "legal_interval": None,
                    "event_date": action.get("event_date"),
                    "effective_date": action["effective_date"],
                    "effective_date_bound_state": action.get("effective_date_bound_state", "KNOWN"),
                },
                snapshot_cutoff=snapshot,
                verification_status=action.get("verification_status") or "UNKNOWN",
                normative_retrieval_eligible=True,
            )
            | {
                field: action.get(field)
                for field in (
                    "action_type",
                    "target_entity_type",
                    "target_entity_id",
                    "asserted_by_provision_id",
                    "creates_version_id",
                    "ends_version_id",
                    "version_transitions",
                    "source_action_candidate_id",
                    "source_adjudication_id",
                )
            }
        )

    for relation_id, relation in sorted(relations.items()):
        if (
            relation.get("normative_graph_eligible") is not True
            or relation.get("start_bound_state") != "KNOWN"
            or not isinstance(relation.get("valid_from"), str)
            or not (
                (
                    relation.get("end_bound_state") == "KNOWN"
                    and isinstance(relation.get("valid_to"), str)
                    and relation["valid_from"] < relation["valid_to"]
                )
                or (
                    relation.get("end_bound_state") == "OPEN_ENDED_VERIFIED"
                    and relation.get("valid_to") is None
                )
            )
        ):
            raise ValueError(f"relation nội miền không đủ điều kiện: {relation_id}")
        unit_id = _stable_id("logical-unit", "RELATION", relation_id)
        decisions.append(
            {
                "decision_id": _stable_id("logical-unit-decision", "RELATION", relation_id),
                "source_entity_type": "RELATION",
                "source_entity_id": relation_id,
                "decision": "INCLUDED",
                "reason": "VERIFIED_KNOWN_RELATION_INTERVAL",
                "unit_id": unit_id,
                "normative_retrieval_eligible": True,
            }
        )
        units.append(
            _unit(
                source_type="RELATION",
                source_id=relation_id,
                unit_type="RELATION_SUMMARY",
                header_lines=[
                    "[UNIT_TYPE] RELATION_SUMMARY",
                    f"[SOURCE] {_entity_label(relation['source_entity_id'], documents, provision_rows, versions)}",
                    f"[RELATION_TYPE] {relation['relation_type']}",
                    f"[TARGET] {_entity_label(relation['target_entity_id'], documents, provision_rows, versions)}",
                    f"[VALID_FROM] {_bound_label(relation.get('valid_from'), relation.get('start_bound_state'))}",
                    f"[VALID_TO] {_bound_label(relation.get('valid_to'), relation.get('end_bound_state'))}",
                    f"[START_BOUND_STATE] {relation.get('start_bound_state', 'UNKNOWN')}",
                    f"[END_BOUND_STATE] {relation.get('end_bound_state', 'UNKNOWN')}",
                ],
                text_raw=relation["source_span_text"],
                provenance=_provenance(
                    artifacts,
                    relation,
                    relation["artifact_id"],
                    content_origin="SOURCE_SPAN",
                ),
                temporal={
                    "legal_interval": {
                        "valid_from": relation.get("valid_from"),
                        "valid_to": relation.get("valid_to"),
                        "start_bound_state": relation.get("start_bound_state", "UNKNOWN"),
                        "end_bound_state": relation.get("end_bound_state", "UNKNOWN"),
                        "verification_status": relation.get("verification_status") or "UNKNOWN",
                    },
                },
                snapshot_cutoff=snapshot,
                verification_status=relation.get("verification_status") or "UNKNOWN",
                normative_retrieval_eligible=True,
            )
        )

    decisions.sort(key=lambda row: row["decision_id"])
    units.sort(key=lambda row: row["unit_id"])
    if len({row["decision_id"] for row in decisions}) != len(decisions) or len(
        {row["unit_id"] for row in units}
    ) != len(units):
        raise ValueError("logical unit có ID trùng")
    included_ids = {row["unit_id"] for row in decisions if row["decision"] == "INCLUDED"}
    if included_ids != {row["unit_id"] for row in units}:
        raise ValueError("decision và logical unit không khép kín")

    output_rows: dict[str, list[dict]] = dict(zip(_OUTPUTS, (decisions, units), strict=True))
    _atomic_outputs(output_dir, output_rows)
    output_sha256 = {name: _sha256(output_dir / name) for name in _OUTPUTS}
    counts = Counter(row["decision"] for row in decisions)
    unit_type_counts = Counter(row["unit_type"] for row in units)
    inputs = {
        "catalog.json": catalog_sha256,
        "source_manifest.json": source_manifest_sha256,
        "identity_documents.jsonl": identity_checksums["documents.jsonl"],
        "reconstruction_provision_identities.jsonl": reconstruction_checksums[
            "provision_identities.jsonl"
        ],
        "domain_scope_actions.jsonl": scope_checksums["domain_normative_legislative_actions.jsonl"],
        "domain_boundary_actions.jsonl": boundary_checksums[
            "boundary_normative_legislative_actions.jsonl"
        ],
        "domain_temporal_versions.jsonl": boundary_checksums[
            "domain_temporal_provision_versions.jsonl"
        ],
        "domain_temporal_intervals.jsonl": boundary_checksums[
            "domain_temporal_effectivity_intervals.jsonl"
        ],
        "normative_domain_relations.jsonl": relation_checksums["normative_domain_relations.jsonl"],
    }
    for name in ("provision_versions.jsonl", "effectivity_intervals.jsonl"):
        if name in reconstruction_checksums:
            inputs[f"reconstruction_{name}"] = reconstruction_checksums[name]
    if structure_checksums:
        inputs["structure_candidates.jsonl"] = structure_checksums["structure_candidates.jsonl"]
    if transition_checksums:
        inputs["transition_provision_transition_candidates.jsonl"] = transition_checksums[
            "provision_transition_candidates.jsonl"
        ]
    if "provision_domain_decisions.jsonl" in scope_checksums:
        inputs["domain_scope_provision_decisions.jsonl"] = scope_checksums[
            "provision_domain_decisions.jsonl"
        ]
    if "boundary_provision_domain_decisions.jsonl" in boundary_checksums:
        inputs["boundary_provision_domain_decisions.jsonl"] = boundary_checksums[
            "boundary_provision_domain_decisions.jsonl"
        ]
    if snapshot_checksums:
        inputs["snapshot_article_units.jsonl"] = snapshot_checksums["logical_retrieval_units.jsonl"]
    run = {
        "schema_version": 2,
        "logical_units_run_id": str(uuid.uuid4()),
        "status": "SUCCEEDED",
        "snapshot_cutoff": snapshot,
        "catalog_sha256": catalog_sha256,
        "inputs": dict(sorted(inputs.items())),
        "counts": {
            "logical_unit_decisions": len(decisions),
            "logical_retrieval_units": len(units),
            "content_retrieval_units": sum(
                row.get("content_retrieval_eligible") is True for row in decisions
            ),
            "normative_temporal_units": sum(
                row.get("normative_retrieval_eligible") is True for row in decisions
            ),
            "open_ended_verified_units": sum(
                row.get("source_entity_id") in open_ended_version_ids for row in decisions
            ),
            **{f"decision:{key}": value for key, value in sorted(counts.items())},
            **{f"unit_type:{key}": value for key, value in sorted(unit_type_counts.items())},
        },
        "closure_status": "CONTENT_CORPUS_WITH_PARTIAL_TEMPORAL_CLOSURE",
        "output_sha256": output_sha256,
        "started_at": started_at,
        "finished_at": _utc_now(),
    }
    if snapshot_checksums and snapshot_article_units_path is not None:
        run["snapshot_content_scope"] = {
            "basis": "LOCKED_SOURCE_ARTICLE_INVENTORY",
            "article_units_path": str(Path(snapshot_article_units_path).resolve()),
            "added_content_only_versions": len(snapshot_only_ids),
            "unresolved_source_version_ids": snapshot_unresolved,
            "normative_scope_preserved": True,
        }
    temporary_path = None
    try:
        with tempfile.NamedTemporaryFile(
            "w", encoding="utf-8", dir=output_dir, delete=False
        ) as handle:
            temporary_path = Path(handle.name)
            json.dump(run, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        temporary_path.replace(output_dir / "run.json")
    finally:
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)
    return run


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("catalog")
    parser.add_argument("source_manifest")
    parser.add_argument("identity_dir")
    parser.add_argument("reconstruction_dir")
    parser.add_argument("domain_scope_dir")
    parser.add_argument("domain_boundary_dir")
    parser.add_argument("relation_intervals_dir")
    parser.add_argument("output_dir")
    parser.add_argument("--transitions-dir")
    parser.add_argument("--structure-dir")
    parser.add_argument("--snapshot-article-units-path")
    args = parser.parse_args(argv)
    try:
        result = build_logical_units(
            args.catalog,
            args.source_manifest,
            args.identity_dir,
            args.reconstruction_dir,
            args.domain_scope_dir,
            args.domain_boundary_dir,
            args.relation_intervals_dir,
            args.output_dir,
            transitions_dir=args.transitions_dir,
            structure_dir=args.structure_dir,
            snapshot_article_units_path=args.snapshot_article_units_path,
        )
    except (OSError, TypeError, ValueError) as error:
        parser.exit(1, f"error: {error}\n")
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
