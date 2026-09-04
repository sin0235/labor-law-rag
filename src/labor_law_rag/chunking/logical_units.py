"""Dựng retrieval unit logic từ phần corpus nội miền đã đóng khoảng thời gian."""

from __future__ import annotations

import argparse
import json
import os
import tempfile
import uuid
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path

from labor_law_rag.cross_document.adjudication import _disk_jsonl_index
from labor_law_rag.ingestion.acquire import load_catalog
from labor_law_rag.parsing.vbpl import _sha256, _stable_id
from labor_law_rag.temporal.promotion import _atomic_outputs, _load_selected, _run, _verified_output

_OUTPUTS: tuple[str, ...] = ("logical_unit_decisions.jsonl", "logical_retrieval_units.jsonl")


def _utc_now() -> str:
    return datetime.now(UTC).isoformat()


def _verified_stage(
    directory: Path, label: str, catalog_sha256: str, names: tuple[str, ...]
) -> tuple[dict, dict[str, str], dict[str, list[dict]]]:
    run = _run(directory / "run.json", label)
    if run.get("catalog_sha256") != catalog_sha256:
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
            row.get("number_normalized") or row.get("number_raw") or "",
            row.get("title") or "",
            row.get("document_candidate_id") or "",
        )
        if current is None or rank < current[0]:
            documents[document_id] = (rank, row)
    return {document_id: item[1] for document_id, item in documents.items()}


def _unit(
    *,
    source_type: str,
    source_id: str,
    unit_type: str,
    header_lines: list[str],
    text_raw: str,
    provenance: dict,
    temporal: dict,
) -> dict:
    context_header = "\n".join(header_lines)
    return {
        "unit_id": _stable_id("logical-unit", source_type, source_id),
        "source_entity_type": source_type,
        "source_entity_id": source_id,
        "unit_type": unit_type,
        "context_header": context_header,
        "text_raw": text_raw,
        "retrieval_text": f"{context_header}\n[TEXT] {text_raw}",
        "provenance": provenance,
        "temporal": temporal,
        "chunker_version": "logical-structure-v1",
        "token_count": None,
        "token_count_status": "PENDING_MODEL_TOKENIZER",
        "index_status": "PENDING_MODEL_PILOT",
        "normative_gold_eligible": False,
    }


def build_logical_units(
    catalog_path: str | Path,
    source_manifest_path: str | Path,
    identity_dir: str | Path,
    reconstruction_dir: str | Path,
    domain_scope_dir: str | Path,
    domain_boundary_dir: str | Path,
    relation_intervals_dir: str | Path,
    output_dir: str | Path,
) -> dict:
    """Tạo unit chỉ từ entity đã qua gate; UNKNOWN chỉ sinh decision loại trừ."""

    started_at = _utc_now()
    catalog, catalog_sha256 = load_catalog(catalog_path)
    snapshot = catalog["snapshot_cutoff"]
    source_manifest_path = Path(source_manifest_path)
    source_manifest = json.loads(source_manifest_path.read_text(encoding="utf-8"))
    if (
        not isinstance(source_manifest, dict)
        or source_manifest.get("snapshot_cutoff") != snapshot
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
        identity_dir, "identity", catalog_sha256, ("documents.jsonl",)
    )
    _, reconstruction_checksums, _ = _verified_stage(
        reconstruction_dir,
        "reconstruction",
        catalog_sha256,
        ("provision_identities.jsonl",),
    )
    _, scope_checksums, scope_rows = _verified_stage(
        domain_scope_dir,
        "domain scope",
        catalog_sha256,
        ("domain_normative_legislative_actions.jsonl",),
    )
    boundary_run, boundary_checksums, boundary_rows = _verified_stage(
        domain_boundary_dir,
        "domain boundary",
        catalog_sha256,
        (
            "boundary_normative_legislative_actions.jsonl",
            "domain_temporal_provision_versions.jsonl",
            "domain_temporal_effectivity_intervals.jsonl",
        ),
    )
    relation_run, relation_checksums, relation_rows = _verified_stage(
        relation_intervals_dir,
        "relation intervals",
        catalog_sha256,
        ("normative_domain_relations.jsonl",),
    )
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
    actions = _unique(
        scope_rows["domain_normative_legislative_actions.jsonl"]
        + boundary_rows["boundary_normative_legislative_actions.jsonl"],
        "action_id",
        "action",
    )
    relations = _unique(
        relation_rows["normative_domain_relations.jsonl"], "relation_id", "relation"
    )

    wanted_provisions = {row["provision_id"] for row in versions.values()} | {
        row["asserted_by_provision_id"] for row in actions.values()
    }
    provision_rows = {}
    provision_path = reconstruction_dir / "provision_identities.jsonl"
    with _disk_jsonl_index(provision_path, "provision identity", "provision_id", ValueError) as (
        index,
        _,
    ):
        for provision_id in sorted(wanted_provisions):
            found = index.execute(
                "SELECT payload FROM records WHERE key = ?", (provision_id,)
            ).fetchone()
            if found is None:
                raise ValueError(f"không tìm thấy provision identity: {provision_id}")
            provision_rows[provision_id] = json.loads(found[0])

    decisions: list[dict] = []
    units: list[dict] = []
    for version_id, version in sorted(versions.items()):
        interval = intervals[version_id]
        eligible = (
            version.get("normative_temporal_query_eligible") is True
            and interval.get("normative_temporal_query_eligible") is True
            and interval.get("start_bound_state") == "KNOWN"
            and interval.get("end_bound_state") == "KNOWN"
            and isinstance(interval.get("valid_from"), str)
            and isinstance(interval.get("valid_to"), str)
            and interval["valid_from"] < interval["valid_to"]
        )
        unit_id = _stable_id("logical-unit", "PROVISION_VERSION", version_id) if eligible else None
        decisions.append(
            {
                "decision_id": _stable_id("logical-unit-decision", "PROVISION_VERSION", version_id),
                "source_entity_type": "PROVISION_VERSION",
                "source_entity_id": version_id,
                "decision": "INCLUDED" if eligible else "EXCLUDED_TEMPORAL_UNKNOWN",
                "reason": "KNOWN_INTERVAL" if eligible else "TEMPORAL_INTERVAL_NOT_KNOWN_KNOWN",
                "unit_id": unit_id,
                "normative_retrieval_eligible": eligible,
                "normative_gold_eligible": False,
            }
        )
        if not eligible:
            continue
        provision = provision_rows[version["provision_id"]]
        artifact_id = version.get("artifact_id")
        if artifact_id is None and version.get("evidence"):
            artifact_id = version["evidence"][0].get("artifact_id")
        text_raw = version.get("text_raw") or version.get("text_normalized")
        if not isinstance(text_raw, str) or not text_raw.strip():
            raise ValueError(f"version đủ điều kiện nhưng thiếu nội dung: {version_id}")
        units.append(
            _unit(
                source_type="PROVISION_VERSION",
                source_id=version_id,
                unit_type="PROVISION",
                header_lines=[
                    f"[DOCUMENT] {_document_label(documents.get(provision['document_id']))}",
                    f"[STRUCTURE] {' > '.join(provision.get('path_raw') or [])}",
                    "[TYPE] PROVISION_VERSION",
                    f"[TEMPORAL] {interval['valid_from']} đến {interval['valid_to']}",
                ],
                text_raw=text_raw,
                provenance=_artifact_fields(artifacts, artifact_id)
                | {
                    "artifact_locator": version.get("artifact_locator")
                    or (version.get("evidence") or [{}])[0].get("artifact_locator")
                },
                temporal={
                    "valid_from": interval["valid_from"],
                    "valid_to": interval["valid_to"],
                    "start_bound_state": "KNOWN",
                    "end_bound_state": "KNOWN",
                },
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
                "normative_gold_eligible": False,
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
                    f"[TYPE] {action['action_type']}",
                    f"[TARGET] {_document_label(documents.get(action['target_entity_id']))}",
                    f"[TEMPORAL] hiệu lực từ {action['effective_date']}",
                ],
                text_raw=" ".join(action["affected_span"]),
                provenance=_artifact_fields(artifacts, action.get("artifact_id"))
                | {"artifact_locator": action.get("artifact_locator")},
                temporal={
                    "event_date": action.get("event_date"),
                    "effective_date": action["effective_date"],
                    "effective_date_bound_state": "KNOWN",
                },
            )
        )

    for relation_id, relation in sorted(relations.items()):
        if (
            relation.get("normative_graph_eligible") is not True
            or relation.get("start_bound_state") != "KNOWN"
            or relation.get("end_bound_state") != "KNOWN"
            or not isinstance(relation.get("valid_from"), str)
            or not isinstance(relation.get("valid_to"), str)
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
                "normative_gold_eligible": False,
            }
        )
        units.append(
            _unit(
                source_type="RELATION",
                source_id=relation_id,
                unit_type="LEGAL_RELATION",
                header_lines=[
                    f"[DOCUMENT] {_document_label(documents.get(relation['source_entity_id']))}",
                    f"[TYPE] {relation['relation_type']}",
                    f"[TARGET] {_document_label(documents.get(relation['target_entity_id']))}",
                    f"[TEMPORAL] {relation['valid_from']} đến {relation['valid_to']}",
                ],
                text_raw=relation["source_span_text"],
                provenance=_artifact_fields(artifacts, relation.get("artifact_id"))
                | {"artifact_locator": relation.get("artifact_locator")},
                temporal={
                    "valid_from": relation["valid_from"],
                    "valid_to": relation["valid_to"],
                    "start_bound_state": "KNOWN",
                    "end_bound_state": "KNOWN",
                },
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
    type_counts = Counter(row["source_entity_type"] for row in units)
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
    run = {
        "schema_version": 1,
        "logical_units_run_id": str(uuid.uuid4()),
        "status": "SUCCEEDED",
        "snapshot_cutoff": snapshot,
        "catalog_sha256": catalog_sha256,
        "inputs": dict(sorted(inputs.items())),
        "counts": {
            "logical_unit_decisions": len(decisions),
            "logical_retrieval_units": len(units),
            **{f"decision:{key}": value for key, value in sorted(counts.items())},
            **{f"unit_type:{key}": value for key, value in sorted(type_counts.items())},
        },
        "pilot_status": "PARTIAL_VERIFIED_SUBSET_ONLY",
        "normative_gold_status": "BLOCKED_PENDING_BENCHMARK_ADJUDICATION",
        "output_sha256": output_sha256,
        "started_at": started_at,
        "finished_at": _utc_now(),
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
        )
    except (OSError, TypeError, ValueError) as error:
        parser.exit(1, f"error: {error}\n")
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
