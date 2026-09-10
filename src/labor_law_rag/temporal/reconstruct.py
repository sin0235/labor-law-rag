"""Hiện thực hóa các phiên bản pháp lý ứng viên mà không thăng hạng hiệu lực pháp lý chưa phân giải."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sqlite3
import tempfile
import uuid
from collections import Counter, defaultdict
from datetime import UTC, datetime
from pathlib import Path

from labor_law_rag.cross_document.adjudication import _disk_jsonl_index
from labor_law_rag.ingestion.acquire import load_catalog
from labor_law_rag.parsing.vbpl import _sha256, _stable_id, _write_line
from labor_law_rag.temporal.reconciliation_gate import reconciliation_gate


class ReconstructionError(ValueError):
    """Không thể tái dựng an toàn ảnh chụp ứng viên đã được phán quyết."""


class _DiskActionRows:
    """Giữ action đã join trên đĩa và giải mã từng dòng khi consumer duyệt."""

    def __init__(self, directory: Path) -> None:
        self._directory = tempfile.TemporaryDirectory(
            prefix="labor-law-rag-actions-", dir=directory
        )
        self._path = Path(self._directory.name) / "actions.sqlite3"
        self._writer = sqlite3.connect(self._path)
        self._writer.execute("PRAGMA journal_mode = OFF")
        self._writer.execute("PRAGMA synchronous = OFF")
        self._writer.execute("PRAGMA temp_store = FILE")
        self._writer.execute("PRAGMA cache_size = -8192")
        self._writer.execute("PRAGMA mmap_size = 0")
        self._writer.execute(
            "CREATE TABLE actions ("
            "sequence INTEGER PRIMARY KEY, item TEXT NOT NULL, decision TEXT NOT NULL"
            ")"
        )
        self._count = 0

    def append(self, item: str, decision: str) -> None:
        self._writer.execute("INSERT INTO actions(item, decision) VALUES (?, ?)", (item, decision))
        self._count += 1

    def __len__(self) -> int:
        return self._count

    def __iter__(self):
        self._finish()
        connection = sqlite3.connect(self._path)
        try:
            for item, decision in connection.execute(
                "SELECT item, decision FROM actions ORDER BY sequence"
            ):
                yield json.loads(item), json.loads(decision)
        finally:
            connection.close()

    def _finish(self) -> None:
        if self._writer is not None:
            self._writer.commit()
            self._writer.close()
            self._writer = None

    def close(self) -> None:
        self._finish()
        self._directory.cleanup()


_OUTPUTS = (
    "provision_identities.jsonl",
    "provision_versions.jsonl",
    "document_effectivity.jsonl",
    "effectivity_intervals.jsonl",
    "legislative_actions.jsonl",
    "relations.jsonl",
)


def _utc_now() -> str:
    return datetime.now(UTC).isoformat()


def _provision_id(node_candidate_id: str | None) -> str | None:
    return _stable_id("provision", node_candidate_id) if node_candidate_id else None


def _summarize_effectivity(bucket: dict) -> dict:
    decisions = Counter(bucket["decisions"])
    verified_dates = sorted(bucket["verified_dates"])
    unresolved = decisions["CONFLICT"] + decisions["NEEDS_SOURCE"]
    if len(verified_dates) > 1:
        status = "CONFLICT_MULTIPLE_VERIFIED_DATES"
    elif decisions["CONFLICT"]:
        status = "CONFLICT_SOURCE_DECISIONS"
    elif len(verified_dates) == 1 and not unresolved:
        status = "VERIFIED_UNIQUE_SOURCE_DATE"
    elif len(verified_dates) == 1:
        status = "PARTIAL_VERIFIED_SOURCE_DATE"
    else:
        status = "UNRESOLVED"
    return {
        "reconciliation_status": status,
        "decisions": dict(sorted(decisions.items())),
        "verified_dates": verified_dates,
        "candidate_count": sum(decisions.values()),
    }


def _load_adjudicated_candidates(adjudication_dir: Path) -> tuple[dict, _DiskActionRows, int]:
    effectivity: dict[str, dict] = defaultdict(
        lambda: {"decisions": [], "verified_dates": set(), "evidence": []}
    )
    actions = _DiskActionRows(adjudication_dir)
    decisions_path = adjudication_dir / "adjudications.jsonl"
    try:
        with (
            _disk_jsonl_index(
                decisions_path, "adjudication", "subject_id", ReconstructionError
            ) as (decisions, decision_count),
            (adjudication_dir / "priority_review_queue.jsonl").open(encoding="utf-8") as file,
        ):
            for line in file:
                item = json.loads(line)
                indexed = decisions.execute(
                    "SELECT payload FROM records WHERE key = ?", (item["subject_id"],)
                ).fetchone()
                decision = json.loads(indexed[0]) if indexed is not None else None
                if decision is None:
                    raise ReconstructionError(f"missing adjudication: {item['subject_id']}")
                if item["subject_type"] == "EFFECTIVITY_CANDIDATE":
                    document_id = item["asserting_document"]["document_id"]
                    bucket = effectivity[document_id]
                    bucket["decisions"].append(decision["decision"])
                    if decision["decision"] == "VERIFIED":
                        normalized = item.get("date_normalized_candidate")
                        if not normalized:
                            raise ReconstructionError(
                                f"VERIFIED effectivity has no source date: {item['subject_id']}"
                            )
                        bucket["verified_dates"].add(normalized)
                        bucket["evidence"].append(
                            {
                                "adjudication_id": decision["adjudication_id"],
                                "asserting_node_candidate_id": item["asserting_node_candidate_id"],
                                "date": normalized,
                                "review_rule": decision.get("review_rule"),
                                "artifact_id": decision["review_evidence"]["artifact_id"],
                                "artifact_locator": decision["review_evidence"]["artifact_locator"],
                                "source_span_start": decision["review_evidence"][
                                    "source_span_start"
                                ],
                                "source_span_end": decision["review_evidence"]["source_span_end"],
                            }
                        )
                elif (
                    item["subject_type"] == "LEGISLATIVE_ACTION_CANDIDATE"
                    and decision["decision"] == "VERIFIED"
                ):
                    actions.append(line, indexed[0])
    except BaseException:
        actions.close()
        raise
    return effectivity, actions, decision_count


_COMPOSED_VERSION_KIND = "SOURCE_COMPOSED_FROM_DESCENDANTS_CANDIDATE"
_COMPOSABLE_NODE_TYPES = frozenset({"ARTICLE", "CLAUSE", "POINT"})
_MAX_COMPOSED_CHARACTERS = 200_000


def _labelled_content(node: dict) -> str:
    """Khôi phục nhãn khoản/điểm mà structural parser đã tách khỏi direct_content."""
    text = node.get("direct_content") or ""
    label = node.get("label_raw")
    if not text or not label:
        return text
    if node["node_type"] == "CLAUSE":
        return f"{label}. {text}"
    if node["node_type"] == "POINT":
        return f"{label}) {text}"
    return text


def _effectivity_bounds(summary: dict | None) -> tuple[str | None, str, str | None, str]:
    if summary and summary["reconciliation_status"] == "VERIFIED_UNIQUE_SOURCE_DATE":
        return (
            summary["verified_dates"][0],
            "KNOWN",
            _provision_id(summary["evidence"][0]["asserting_node_candidate_id"]),
            "PARTIAL_START_VERIFIED_END_UNKNOWN",
        )
    if summary and summary["reconciliation_status"].startswith("CONFLICT"):
        return None, "CONFLICT", None, "CONFLICT"
    return None, "UNKNOWN", None, "UNKNOWN"


def _write_version(
    files: dict,
    counts: Counter,
    effectivity_summary: dict,
    node: dict,
    provision_id: str,
    text: str,
    content_hash: str,
    version_kind: str,
    source_element_indexes: list,
    extra: dict | None = None,
) -> None:
    """Ghi một phiên bản ứng viên kèm interval hiệu lực tương ứng."""
    version_id = _stable_id("provision-version", provision_id, content_hash)
    _write_line(
        files["provision_versions.jsonl"],
        {
            "version_id": version_id,
            "provision_id": provision_id,
            "text_raw": None,
            "text_normalized": text,
            "content_hash": content_hash,
            "language": "vi",
            "version_kind": version_kind,
            "artifact_id": node["artifact_id"],
            "artifact_locator": node["source_locator"],
            "source_element_indexes": source_element_indexes,
            "source_content_sha256": node["source_content_sha256"],
            "verification_status": "CANDIDATE_TRANSITION_UNRESOLVED",
            "normative_gold_eligible": False,
        }
        | (extra or {}),
    )
    valid_from, start_state, basis, interval_status = _effectivity_bounds(
        effectivity_summary.get(node["document_id"])
    )
    _write_line(
        files["effectivity_intervals.jsonl"],
        {
            "interval_id": _stable_id("effectivity-interval", version_id, 0),
            "version_id": version_id,
            "valid_from": valid_from,
            "valid_to": None,
            "start_bound_state": start_state,
            "end_bound_state": "UNKNOWN",
            "legal_basis_provision_id": basis,
            "verification_status": interval_status,
            "normative_gold_eligible": False,
        },
    )
    counts["provision_versions"] += 1
    counts[f"effectivity_intervals:{interval_status}"] += 1


def _flush_composed(files: dict, counts: Counter, effectivity_summary: dict, entry: dict) -> None:
    """Ghi duy nhất một version gồm nội dung trực tiếp và hậu duệ của container."""
    if not entry["composable"]:
        return
    if not entry["parts"] or not entry["has_content"]:
        counts[f"provision_identities_without_version:{entry['node']['node_type']}"] += 1
        return
    parts = entry["parts"]
    heading = entry["node"].get("heading_text")
    if entry["node"]["node_type"] == "ARTICLE" and heading:
        parts = [heading, *parts]
    text = " ".join(parts)
    if len(text) > _MAX_COMPOSED_CHARACTERS:
        counts["provision_versions_composed_skipped_too_large"] += 1
        counts[f"provision_identities_without_version:{entry['node']['node_type']}"] += 1
        return
    _write_version(
        files,
        counts,
        effectivity_summary,
        entry["node"],
        entry["provision_id"],
        text,
        hashlib.sha256(text.encode()).hexdigest(),
        _COMPOSED_VERSION_KIND,
        sorted(set(entry["element_indexes"])),
        {
            "composed_from_provision_ids": entry["provision_ids"],
            "composed_descendant_count": len(entry["provision_ids"]),
        },
    )
    counts["provision_versions_composed"] += 1


def _write_structure_snapshot(
    files: dict, counts: Counter, effectivity_summary: dict, structure_path: Path
) -> None:
    """Duyệt tiền thứ tự cây cấu trúc và ghi identity, phiên bản, interval.

    structure_candidates.jsonl được ghi theo tiền thứ tự trong từng văn bản, nên
    một ngăn xếp tổ tiên là đủ để tổng hợp nội dung con mà không phải nạp toàn bộ
    hai triệu node vào bộ nhớ.
    """
    open_path: list[dict] = []
    with structure_path.open(encoding="utf-8") as source:
        parents_with_children = {
            json.loads(line).get("parent_node_candidate_id") for line in source
        }
    seen: set[str] = set()
    with structure_path.open(encoding="utf-8") as source:
        for line in source:
            node = json.loads(line)
            node_id = node["node_candidate_id"]
            if node_id in seen:
                raise ReconstructionError(f"duplicate structure node: {node_id}")
            seen.add(node_id)
            provision_id = _provision_id(node["node_candidate_id"])
            parent_candidate_id = node.get("parent_node_candidate_id")
            parent_id = _provision_id(parent_candidate_id)
            while open_path and open_path[-1]["node_candidate_id"] != parent_candidate_id:
                _flush_composed(files, counts, effectivity_summary, open_path.pop())
            if parent_candidate_id is not None:
                if not open_path:
                    raise ReconstructionError(f"missing or unordered parent: {node_id}")
                parent = open_path[-1]["node"]
                if any(
                    node[key] != parent[key]
                    for key in ("document_id", "artifact_id", "source_content_sha256")
                ):
                    raise ReconstructionError(f"cross-source structure parent: {node_id}")
                if node["structure_path"][:-1] != parent["structure_path"]:
                    raise ReconstructionError(f"structure parent path mismatch: {node_id}")
                if node["node_order"] <= parent["node_order"]:
                    raise ReconstructionError(f"structure parent order mismatch: {node_id}")
                heading_indexes = node.get("source_element_indexes") or []
                for ancestor in open_path:
                    direct_indexes = ancestor["node"].get("direct_content_element_indexes") or []
                    if (
                        direct_indexes
                        and heading_indexes
                        and max(direct_indexes) >= min(heading_indexes)
                    ):
                        raise ReconstructionError(
                            f"interleaved source order requires reparse: {node_id}"
                        )
            _write_line(
                files["provision_identities.jsonl"],
                {
                    "provision_id": provision_id,
                    "document_id": node["document_id"],
                    "parent_id": parent_id,
                    "node_type": node["node_type"],
                    "label_raw": node.get("label_raw"),
                    "display_order": node["node_order"],
                    "path_raw": node["structure_path"],
                    "source_node_candidate_id": node["node_candidate_id"],
                    "identity_status": "CANDIDATE_SOURCE_STRUCTURE",
                    "normative_gold_eligible": False,
                },
            )
            counts["provision_identities"] += 1
            text = node.get("direct_content")
            composable = (
                node_id in parents_with_children and node["node_type"] in _COMPOSABLE_NODE_TYPES
            )
            heading_indexes = node.get("source_element_indexes", [])
            if text:
                if hashlib.sha256(text.encode()).hexdigest() != node.get("direct_content_sha256"):
                    raise ReconstructionError(f"structure content hash mismatch: {node_id}")
                labelled = _labelled_content(node)
                indexes = node["direct_content_element_indexes"]
                for ancestor in open_path:
                    if ancestor["composable"]:
                        ancestor["has_content"] = True
                        ancestor["parts"].append(labelled)
                        ancestor["provision_ids"].append(provision_id)
                        ancestor["element_indexes"].extend(indexes)
                if not composable:
                    _write_version(
                        files,
                        counts,
                        effectivity_summary,
                        node,
                        provision_id,
                        text,
                        node["direct_content_sha256"],
                        "SOURCE_SNAPSHOT_CANDIDATE",
                        indexes,
                    )
            else:
                counts["provision_identities_without_direct_content"] += 1
                if not composable:
                    counts[f"provision_identities_without_version:{node['node_type']}"] += 1
                if (
                    composable
                    and node["node_type"] in {"CLAUSE", "POINT"}
                    and node.get("label_raw")
                ):
                    marker = f"{node['label_raw']}{'.' if node['node_type'] == 'CLAUSE' else ')'}"
                    for ancestor in open_path:
                        if ancestor["composable"]:
                            ancestor["parts"].append(marker)
                            ancestor["provision_ids"].append(provision_id)
                            ancestor["element_indexes"].extend(heading_indexes)
            open_path.append(
                {
                    "node_candidate_id": node["node_candidate_id"],
                    "node": node,
                    "provision_id": provision_id,
                    "composable": composable,
                    "has_content": bool(text),
                    "parts": [text] if text else [],
                    "provision_ids": [],
                    "element_indexes": list(heading_indexes)
                    + list(node.get("direct_content_element_indexes") or []),
                }
            )
    while open_path:
        _flush_composed(files, counts, effectivity_summary, open_path.pop())


def reconstruct(
    catalog_path: str | Path,
    identity_dir: str | Path,
    structure_dir: str | Path,
    relations_dir: str | Path,
    legal_candidates_dir: str | Path,
    action_targets_dir: str | Path,
    adjudication_dir: str | Path,
    output_dir: str | Path,
) -> dict:
    """Tạo các bảng quy phạm chỉ chứa ứng viên; không biến biên chưa phân giải thành biên mở."""

    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    input_gate = reconciliation_gate(
        catalog_path,
        identity_dir,
        structure_dir,
        relations_dir,
        legal_candidates_dir,
        action_targets_dir,
        output_dir / "input_gate.json",
        adjudication_dir,
    )
    catalog, catalog_sha256 = load_catalog(catalog_path)
    scope_config_sha256 = catalog["catalog_lineage"]["scope_config_sha256"]
    if catalog_sha256 != input_gate["catalog_sha256"]:
        raise ReconstructionError("input gate catalog hash differs from reconstruction catalog")
    adjudication_dir = Path(adjudication_dir)
    effectivity, actions, decision_count = _load_adjudicated_candidates(adjudication_dir)
    effectivity_summary = {
        document_id: _summarize_effectivity(bucket)
        | {"evidence": sorted(bucket["evidence"], key=lambda item: item["adjudication_id"])}
        for document_id, bucket in effectivity.items()
    }

    temporary_paths = {}
    files = {}
    counts = Counter()
    started_at = _utc_now()
    try:
        for name in _OUTPUTS:
            file = tempfile.NamedTemporaryFile(  # noqa: SIM115 - một bộ đầu ra nguyên tử
                "w", encoding="utf-8", dir=output_dir, delete=False
            )
            files[name] = file
            temporary_paths[name] = Path(file.name)

        for document_id, summary in sorted(effectivity_summary.items()):
            _write_line(
                files["document_effectivity.jsonl"],
                {
                    "document_id": document_id,
                    **summary,
                    "verification_status": "CANDIDATE_RECONCILED",
                    "normative_gold_eligible": False,
                },
            )
            counts[f"document_effectivity:{summary['reconciliation_status']}"] += 1

        _write_structure_snapshot(
            files,
            counts,
            effectivity_summary,
            Path(structure_dir) / "structure_candidates.jsonl",
        )

        for item, decision in actions:
            asserting_document_id = item["asserting_document"]["document_id"]
            summary = effectivity_summary.get(asserting_document_id)
            effective_date = (
                summary["verified_dates"][0]
                if summary and summary["reconciliation_status"] == "VERIFIED_UNIQUE_SOURCE_DATE"
                else None
            )
            effective_date_state = "KNOWN" if effective_date else "UNKNOWN"
            for target in item["candidate_target_documents"]:
                action_id = _stable_id(
                    "legislative-action", item["subject_id"], target["document_id"]
                )
                _write_line(
                    files["legislative_actions.jsonl"],
                    {
                        "action_id": action_id,
                        "source_action_candidate_id": item["subject_id"],
                        "source_adjudication_id": decision["adjudication_id"],
                        "action_type": item["action_type"],
                        "asserted_by_provision_id": _provision_id(
                            item["asserting_node_candidate_id"]
                        ),
                        "target_entity_type": "DOCUMENT",
                        "target_entity_id": target["document_id"],
                        "affected_span": item.get("target_references_raw"),
                        "event_date": None,
                        "effective_date": effective_date,
                        "effective_date_bound_state": effective_date_state,
                        "creates_version_id": None,
                        "ends_version_id": None,
                        "artifact_id": decision["review_evidence"]["artifact_id"],
                        "artifact_locator": decision["review_evidence"]["artifact_locator"],
                        "source_span_start": decision["review_evidence"]["source_span_start"],
                        "source_span_end": decision["review_evidence"]["source_span_end"],
                        "verification_status": "EVIDENCE_VERIFIED_TRANSITION_UNRESOLVED",
                        "normative_graph_eligible": False,
                        "normative_gold_eligible": False,
                    },
                )
                counts["legislative_actions"] += 1
                counts[f"legislative_actions_effective_date:{effective_date_state}"] += 1

        with (Path(relations_dir) / "document_relation_candidates.jsonl").open(
            encoding="utf-8"
        ) as source:
            for line in source:
                candidate = json.loads(line)
                target_document_id = candidate.get("target_document_id")
                _write_line(
                    files["relations.jsonl"],
                    {
                        "relation_id": _stable_id("relation", candidate["relation_candidate_id"]),
                        "source_relation_candidate_id": candidate["relation_candidate_id"],
                        "source_entity_type": "DOCUMENT",
                        "source_entity_id": candidate["source_document_id"],
                        "target_entity_type": (
                            "DOCUMENT" if target_document_id else "UNRESOLVED_EXTERNAL_ALIAS"
                        ),
                        "target_entity_id": target_document_id
                        or candidate.get("target_external_id"),
                        "relation_type": f"VBPL_REFERENCE_TYPE_{candidate['relation_type_raw']}",
                        "legal_basis_provision_id": None,
                        "valid_from": None,
                        "valid_to": None,
                        "start_bound_state": "UNKNOWN",
                        "end_bound_state": "UNKNOWN",
                        "artifact_id": candidate.get("artifact_id"),
                        "artifact_locator": candidate.get("artifact_locator"),
                        "verification_status": "CANDIDATE",
                        "normative_graph_eligible": False,
                        "normative_gold_eligible": False,
                    },
                )
                counts["relations"] += 1

        for file in files.values():
            file.flush()
            os.fsync(file.fileno())
            file.close()
        for name, temporary_path in temporary_paths.items():
            temporary_path.replace(output_dir / name)
    finally:
        actions.close()
        for file in files.values():
            if not file.closed:
                file.close()
        for temporary_path in temporary_paths.values():
            temporary_path.unlink(missing_ok=True)

    output_sha256 = {name: _sha256(output_dir / name) for name in _OUTPUTS}
    run = {
        "schema_version": 1,
        "reconstruction_run_id": str(uuid.uuid4()),
        "snapshot_cutoff": input_gate["snapshot_cutoff"],
        "catalog_path": Path(catalog_path).as_posix(),
        "catalog_sha256": catalog_sha256,
        "scope_config_sha256": scope_config_sha256,
        "input_gate_run_id": input_gate["reconciliation_gate_run_id"],
        "inputs": input_gate["output_sha256"],
        "status": "SUCCEEDED",
        "normative_snapshot_status": "NOT_READY",
        "verified_normative_versions": 0,
        "verified_effectivity_intervals": 0,
        "verified_graph_edges": 0,
        "counts": dict(sorted(counts.items())),
        "adjudication_subjects": decision_count,
        "blockers": [
            "PROVISION_TRANSITIONS_UNRESOLVED",
            "EFFECTIVITY_END_BOUNDS_UNKNOWN",
            "RELATIONS_UNADJUDICATED",
        ],
        "started_at": started_at,
        "ended_at": _utc_now(),
        "output_sha256": output_sha256,
    }
    run_path = output_dir / "run.json"
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=output_dir, delete=False) as file:
        json.dump(run, file, ensure_ascii=False, indent=2)
        file.write("\n")
        file.flush()
        os.fsync(file.fileno())
        temporary_run = Path(file.name)
    temporary_run.replace(run_path)
    return run


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("catalog")
    parser.add_argument("identity_dir")
    parser.add_argument("structure_dir")
    parser.add_argument("relations_dir")
    parser.add_argument("legal_candidates_dir")
    parser.add_argument("action_targets_dir")
    parser.add_argument("adjudication_dir")
    parser.add_argument("output_dir")
    args = parser.parse_args(argv)
    try:
        result = reconstruct(
            args.catalog,
            args.identity_dir,
            args.structure_dir,
            args.relations_dir,
            args.legal_candidates_dir,
            args.action_targets_dir,
            args.adjudication_dir,
            args.output_dir,
        )
    except (OSError, ValueError) as error:
        parser.exit(1, f"error: {error}\n")
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
