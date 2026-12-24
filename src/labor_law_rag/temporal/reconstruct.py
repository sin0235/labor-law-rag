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
from labor_law_rag.parsing.vbpl import _date, _sha256, _stable_id, _write_line
from labor_law_rag.temporal.processing_scope import load_processing_scope
from labor_law_rag.temporal.reconciliation_gate import reconciliation_gate
from labor_law_rag.temporal.review_resolution import (
    ReviewResolutionError,
    apply_owned_resolutions,
    load_resolution,
)


class ReconstructionError(ValueError):
    """Không thể tái dựng an toàn ảnh chụp ứng viên đã được phán quyết."""


class _DiskActionRows:
    """Giữ action đã join trên đĩa và giải mã từng dòng khi consumer duyệt."""

    def __init__(self, directory: Path) -> None:
        self._directory = tempfile.TemporaryDirectory(
            prefix="labor-law-rag-actions-", dir=directory
        )
        self._path = Path(self._directory.name) / "actions.sqlite3"
        self._writer: sqlite3.Connection | None = sqlite3.connect(self._path)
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
        if self._writer is None:
            raise ReconstructionError("action rows writer is closed")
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
                if indexed is None:
                    raise ReconstructionError(f"missing adjudication: {item['subject_id']}")
                decision = json.loads(indexed[0])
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
                                "source_span_segments": decision["review_evidence"].get(
                                    "source_span_segments"
                                ),
                                "source_context_segments": decision["review_evidence"].get(
                                    "source_context_segments"
                                ),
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
_SOURCE_DATE_STATUSES = frozenset(
    {
        "VERIFIED_UNIQUE_SOURCE_DATE",
        "PARTIAL_VERIFIED_SOURCE_DATE",
        "VERIFIED_OFFICIAL_METADATA_DATE",
    }
)
_MAX_COMPOSED_CHARACTERS = 200_000


def _labelled_content(node: dict) -> str:
    """Khôi phục nhãn khoản/điểm mà structural parser đã tách khỏi direct_content."""
    text = node.get("direct_content") or ""
    label = node.get("label_raw")
    if not text or not label:
        return text
    if node["node_type"] in {"CLAUSE", "LIST_ITEM", "FORM_FIELD"}:
        return f"{label}. {text}"
    if node["node_type"] in {"POINT", "FORM_OPTION"}:
        return f"{label}) {text}"
    return text


def _content_parts(node: dict, *, labelled: bool = False) -> list[tuple[int, int, str]]:
    """Giữ thứ tự nguồn khi đoạn kết của cha nằm sau các điểm con."""
    text = node.get("direct_content") or ""
    if not text:
        return []
    segments = node.get("direct_content_segments") or []
    if not segments:
        indexes = node.get("direct_content_element_indexes") or node["source_element_indexes"]
        return [(min(indexes), 0, _labelled_content(node) if labelled else text)]
    parts = []
    cursor = 0
    for segment in segments:
        start, end = segment["start"], segment["end"]
        if not (cursor <= start < end <= len(text)) or text[cursor:start].strip():
            raise ReconstructionError(
                f"invalid structure content segments: {node['node_candidate_id']}"
            )
        parts.append((segment["element_index"], segment.get("source_start", 0), text[start:end]))
        cursor = end
    if (
        text[cursor:].strip()
        or [s["element_index"] for s in segments] != node["direct_content_element_indexes"]
    ):
        raise ReconstructionError(
            f"incomplete structure content segments: {node['node_candidate_id']}"
        )
    if labelled:
        prefix = _labelled_content(node)[: -len(text)]
        index, offset, first = parts[0]
        parts[0] = (index, offset, prefix + first)
    return parts


def _effectivity_bounds(summary: dict | None) -> tuple[str | None, str, str | None, str]:
    if (
        summary
        and summary["reconciliation_status"] in _SOURCE_DATE_STATUSES
        and len(summary["verified_dates"]) == 1
        and summary.get("evidence")
    ):
        return (
            summary["verified_dates"][0],
            "KNOWN",
            _provision_id(summary["evidence"][0].get("asserting_node_candidate_id")),
            "PARTIAL_START_VERIFIED_END_UNKNOWN",
        )
    if summary and summary["reconciliation_status"].startswith("CONFLICT"):
        return None, "CONFLICT", None, "CONFLICT"
    return None, "UNKNOWN", None, "UNKNOWN"


def _metadata_effectivity(
    document: dict | None, summary: dict | None, snapshot_cutoff: str
) -> dict | None:
    """Dùng metadata hiệu lực chính thức khi candidate không có ngày mâu thuẫn."""
    if document is None:
        return None
    valid_from = document.get("effective_from")
    status = document.get("effectivity_status_raw")
    valid_to = document.get("effective_to")
    artifact_id = document.get("artifact_id")
    if not isinstance(valid_from, str) or not isinstance(artifact_id, str):
        return None
    verified_dates = (summary or {}).get("verified_dates") or []
    if (
        verified_dates
        and (len(verified_dates) != 1 or verified_dates[0] != valid_from)
        and not (status in {"Còn hiệu lực", "Hết hiệu lực một phần"} and valid_to is None)
        and not (
            status == "Hết hiệu lực toàn bộ" and isinstance(valid_to, str) and valid_to > valid_from
        )
    ):
        return None
    if (summary or {}).get("reconciliation_status", "").startswith("CONFLICT"):
        return None
    start_locator = "$.data.effFrom"
    status_locator = "$.data.effStatus.name"
    status_eligibility = {
        "Còn hiệu lực": "ELIGIBLE_BY_OFFICIAL_STATUS",
        "Hết hiệu lực một phần": "PARTIAL_BY_OFFICIAL_STATUS",
        "Hết hiệu lực toàn bộ": "INELIGIBLE_BY_OFFICIAL_STATUS",
        "Ngưng hiệu lực": "INELIGIBLE_BY_OFFICIAL_STATUS",
        "Không còn phù hợp": "INELIGIBLE_BY_OFFICIAL_STATUS",
    }
    result = {
        "valid_from": valid_from,
        "start_bound_state": "KNOWN",
        "start_bound_source": "VBPL_OFFICIAL_EFFECTIVE_FROM_ASSERTION",
        "start_bound_assertion_id": _stable_id("assertion", artifact_id, start_locator),
        "start_bound_artifact_id": artifact_id,
        "start_bound_artifact_locator": start_locator,
        "end_bound_state": "UNKNOWN",
        "verification_status": "PARTIAL_START_VERIFIED_END_UNKNOWN",
        "snapshot_eligibility": (
            status_eligibility.get(status, "UNKNOWN") if isinstance(status, str) else "UNKNOWN"
        ),
    }
    if not isinstance(valid_to, str) or valid_to <= valid_from:
        return result | {"valid_to": None}
    if status == "Còn hiệu lực" and valid_to <= snapshot_cutoff:
        return result | {"valid_to": None}
    end_locator = "$.data.effTo"
    status_assertion_id = _stable_id("assertion", artifact_id, status_locator)
    return result | {
        "valid_to": valid_to,
        "end_bound_state": "KNOWN",
        "verification_status": "VERIFIED_BOUNDED_OFFICIAL_DOCUMENT_EXPIRY",
        "end_bound_source": "VBPL_OFFICIAL_EFFECTIVE_TO_ASSERTION",
        "end_bound_assertion_id": _stable_id("assertion", artifact_id, end_locator),
        "end_bound_artifact_id": artifact_id,
        "end_bound_artifact_locator": end_locator,
        "end_bound_status_assertion_id": status_assertion_id,
        "end_bound_status_artifact_locator": status_locator,
    }


def _official_metadata_date_evidence(
    document: dict, metadata: dict, records: dict, cache: dict
) -> dict | None:
    """Xác minh thuộc tính ngày từ raw chính thức, không dùng nhãn chọn nguồn làm bằng chứng."""
    artifact_id = document["artifact_id"]
    record = records.get(artifact_id)
    if record is None or record.get("source") != "vbpl":
        return None
    path = Path(record["storage_path"])
    if path.suffix != ".json":
        return None
    if artifact_id not in cache:
        if _sha256(path) != record["sha256"]:
            raise ReconstructionError("official metadata raw checksum mismatch")
        cache[artifact_id] = json.loads(path.read_text(encoding="utf-8")).get("data")
    data = cache[artifact_id]
    if not isinstance(data, dict) or str(data.get("id")) != str(document.get("external_id")):
        raise ReconstructionError("official metadata document identity mismatch")
    if _date(data.get("effFrom")) != metadata["valid_from"]:
        raise ReconstructionError("official metadata date differs from identity")
    return {
        "source_evidence_kind": "OFFICIAL_METADATA_ASSERTION",
        "verification_status": "VERIFIED_SOURCE_ATTRIBUTE",
        "source_assertion_id": metadata["start_bound_assertion_id"],
        "artifact_id": artifact_id,
        "artifact_sha256": record["sha256"],
        "artifact_locator": "$.data.effFrom",
        "source_attribute": "effFrom",
        "source_value": data["effFrom"],
        "normalized_value": metadata["valid_from"],
    }


def _partial_document_open_ended(
    document: dict | None,
    version: dict,
    interval: dict,
    coverage: dict | None,
    snapshot_cutoff: str,
    *,
    creating_action: dict | None = None,
) -> dict | None:
    """Mở biên cho phần không bị tác động sau khi coverage Action đã hoàn tất."""
    direct_source = document is not None and version.get("artifact_id") == document.get(
        "artifact_id"
    )
    derived_source = (
        document is not None
        and isinstance(coverage, dict)
        and isinstance(creating_action, dict)
        and isinstance(coverage.get("source_artifact_ids"), list)
        and isinstance(coverage.get("verified_action_ids"), list)
        and creating_action.get("verification_status") == "VERIFIED_LEGISLATIVE_TRANSITION"
        and creating_action.get("normative_graph_eligible") is True
        and creating_action.get("creates_version_id") == version.get("version_id")
        and creating_action.get("target_entity_id") == document.get("document_id")
        and version.get("verification_status") == "VERIFIED_LEGISLATIVE_TRANSITION"
        and version.get("normative_transition_eligible") is True
        and any(
            isinstance(evidence, dict)
            and evidence.get("artifact_id") == creating_action.get("artifact_id")
            and evidence.get("source_action_candidate_id")
            == creating_action.get("source_action_candidate_id")
            and isinstance(evidence.get("artifact_locator"), str)
            and isinstance(evidence.get("source_content_sha256"), str)
            for evidence in version.get("evidence", [])
        )
        and creating_action.get("artifact_id") in coverage.get("source_artifact_ids", [])
        and creating_action.get("source_action_candidate_id")
        in coverage.get("verified_action_ids", [])
        and creating_action.get("effective_date_bound_state") == "KNOWN"
        and creating_action.get("effective_date") == interval.get("valid_from")
    )
    if (
        document is None
        or document.get("effectivity_status_raw") != "Hết hiệu lực một phần"
        or not isinstance(coverage, dict)
        or coverage.get("coverage_status") != "COMPLETE"
        or coverage.get("snapshot_cutoff") != snapshot_cutoff
        or coverage.get("coverage_basis") != "OFFICIAL_ACTION_COVERAGE_THROUGH_SNAPSHOT"
        or not isinstance(coverage.get("coverage_certificate_id"), str)
        or not isinstance(coverage.get("source_artifact_ids"), list)
        or document.get("artifact_id") not in coverage["source_artifact_ids"]
        or not isinstance(coverage.get("verified_action_ids"), list)
        or not coverage["verified_action_ids"]
        or coverage.get("unresolved_action_candidate_ids") != []
        or not isinstance(coverage.get("affected_version_ids"), list)
        or not coverage["affected_version_ids"]
        or version.get("version_id") in coverage["affected_version_ids"]
        or not (direct_source or derived_source)
        or interval.get("end_bound_state") != "UNKNOWN"
        or interval.get("valid_to") is not None
        or not isinstance(interval.get("valid_from"), str)
        or interval["valid_from"] >= snapshot_cutoff
        or not isinstance(document.get("artifact_locator"), str)
    ):
        return None
    artifact_id = document["artifact_id"]
    status_locator = "$.data.effStatus.name"
    status_assertion_id = _stable_id("assertion", artifact_id, status_locator)
    return interval | {
        "end_bound_state": "OPEN_ENDED_VERIFIED",
        "verification_status": "OPEN_ENDED_VERIFIED",
        "end_bound_source": "VBPL_OFFICIAL_EFFECTIVITY_STATUS_ASSERTION",
        "end_bound_assertion_id": status_assertion_id,
        "end_bound_artifact_id": artifact_id,
        "end_bound_artifact_locator": status_locator,
        "closure_basis": coverage["coverage_basis"],
        "closure_verified_through": snapshot_cutoff,
        "closure_certificate_id": coverage["coverage_certificate_id"],
        "closure_action_ids": sorted(coverage["verified_action_ids"]),
        **(
            {"closure_scope_proof": coverage["closure_scope_proof"]}
            if "closure_scope_proof" in coverage
            else {}
        ),
    }


def _load_action_coverage(
    path: Path | None, snapshot_cutoff: str
) -> tuple[dict[str, dict], str | None]:
    """Đọc chứng chỉ coverage đã review; không suy coverage từ hàng Action vắng mặt."""
    if path is None:
        return {}, None
    coverage: dict[str, dict] = {}
    with path.open(encoding="utf-8") as source:
        for line_number, line in enumerate(source, 1):
            row = json.loads(line)
            if not isinstance(row, dict):
                raise ReconstructionError(
                    f"action coverage không phải object tại dòng {line_number}"
                )
            document_id = row.get("document_id")
            if not isinstance(document_id, str) or document_id in coverage:
                raise ReconstructionError(
                    f"action coverage document_id trùng/thiếu tại dòng {line_number}"
                )
            if row.get("snapshot_cutoff") != snapshot_cutoff:
                raise ReconstructionError(f"action coverage khác snapshot tại dòng {line_number}")
            if row.get("coverage_status") not in {"COMPLETE", "INCOMPLETE", "CONFLICT"}:
                raise ReconstructionError(
                    f"action coverage status không hợp lệ tại dòng {line_number}"
                )
            if row.get("coverage_status") == "COMPLETE":
                required = (
                    "coverage_basis",
                    "coverage_certificate_id",
                    "source_artifact_ids",
                    "verified_action_ids",
                    "unresolved_action_candidate_ids",
                    "affected_version_ids",
                )
                if any(key not in row for key in required):
                    raise ReconstructionError(
                        f"action coverage COMPLETE thiếu trường tại dòng {line_number}"
                    )
                if row["coverage_basis"] != "OFFICIAL_ACTION_COVERAGE_THROUGH_SNAPSHOT":
                    raise ReconstructionError(
                        f"action coverage basis không hợp lệ tại dòng {line_number}"
                    )
                for key in ("source_artifact_ids", "verified_action_ids", "affected_version_ids"):
                    if not isinstance(row[key], list) or not all(
                        isinstance(value, str) for value in row[key]
                    ):
                        raise ReconstructionError(
                            f"action coverage {key} không hợp lệ tại dòng {line_number}"
                        )
                if row["unresolved_action_candidate_ids"] != []:
                    raise ReconstructionError(
                        f"action coverage COMPLETE còn candidate chưa giải quyết tại dòng {line_number}"
                    )
                if not row["verified_action_ids"]:
                    raise ReconstructionError(
                        f"action coverage COMPLETE thiếu Action xác minh tại dòng {line_number}"
                    )
                if not row["affected_version_ids"]:
                    raise ReconstructionError(
                        f"action coverage COMPLETE thiếu version bị tác động tại dòng {line_number}"
                    )
            coverage[document_id] = row
    return coverage, _sha256(path)


def _identity_documents(identity_dir: Path) -> dict[str, dict]:
    documents = {}
    with (identity_dir / "documents.jsonl").open(encoding="utf-8") as source:
        for line in source:
            document = json.loads(line)
            document_id = document.get("document_id")
            if not isinstance(document_id, str):
                raise ReconstructionError(f"identity document is missing: {document_id}")
            current = documents.get(document_id)
            if current is None or document.get("is_canonical") is True:
                documents[document_id] = document
    return documents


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
    document: dict | None = None,
    snapshot_cutoff: str | None = None,
    action_coverage: dict[str, dict] | None = None,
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
        }
        | (extra or {}),
    )
    summary = effectivity_summary.get(node["document_id"])
    valid_from, start_state, basis, interval_status = _effectivity_bounds(summary)
    metadata = _metadata_effectivity(document, summary, snapshot_cutoff or "")
    interval = {
        "interval_id": _stable_id("effectivity-interval", version_id, 0),
        "version_id": version_id,
        "valid_from": valid_from,
        "valid_to": None,
        "start_bound_state": start_state,
        "end_bound_state": "UNKNOWN",
        "legal_basis_provision_id": basis,
        "verification_status": interval_status,
        "snapshot_eligibility": "UNKNOWN",
    }
    if metadata is not None:
        if valid_from is None or valid_from == metadata["valid_from"]:
            interval = interval | metadata
        elif (
            document
            and document.get("effectivity_status_raw") == "Hết hiệu lực toàn bộ"
            and metadata.get("end_bound_state") == "KNOWN"
        ):
            # Ngày bắt đầu từ Action vẫn giữ nguyên; chỉ lấy biên cuối metadata chính thức.
            interval = interval | {
                key: metadata[key]
                for key in (
                    "valid_to",
                    "end_bound_state",
                    "verification_status",
                    "end_bound_source",
                    "end_bound_assertion_id",
                    "end_bound_artifact_id",
                    "end_bound_artifact_locator",
                    "end_bound_status_assertion_id",
                    "end_bound_status_artifact_locator",
                )
                if key in metadata
            }
    partial_open = _partial_document_open_ended(
        document,
        {
            "version_id": version_id,
            "artifact_id": node["artifact_id"],
        },
        interval,
        (action_coverage or {}).get(node["document_id"]),
        snapshot_cutoff or "",
    )
    if partial_open is not None:
        interval = partial_open
        counts["effectivity_intervals:OPEN_ENDED_VERIFIED_PARTIAL_DOCUMENT_COVERAGE"] += 1
    _write_line(
        files["effectivity_intervals.jsonl"],
        interval,
    )
    counts["provision_versions"] += 1
    counts[f"effectivity_intervals:{interval['verification_status']}"] += 1


def _flush_composed(
    files: dict,
    counts: Counter,
    effectivity_summary: dict,
    entry: dict,
    documents: dict[str, dict] | None = None,
    snapshot_cutoff: str | None = None,
    action_coverage: dict[str, dict] | None = None,
) -> None:
    """Ghi duy nhất một version gồm nội dung trực tiếp và hậu duệ của container."""
    if not entry["composable"]:
        return
    if not entry["parts"] or not entry["has_content"]:
        counts[f"provision_identities_without_version:{entry['node']['node_type']}"] += 1
        return
    parts = [part[2] for part in sorted(entry["parts"], key=lambda part: part[:2])]
    heading = entry["node"].get("heading_text")
    if entry["node"]["node_type"] == "ARTICLE" and heading:
        segments = entry["node"].get("direct_content_segments") or []
        heading_indexes = entry["node"].get("source_element_indexes") or []
        if segments and heading_indexes and segments[0]["element_index"] == heading_indexes[0]:
            first = segments[0]
            prefix = (entry["node"].get("direct_content") or "")[first["start"] : first["end"]]
            if prefix and heading.endswith(prefix) and parts[0].startswith(prefix):
                remainder = parts[0][len(prefix) :].lstrip()
                parts = ([remainder] if remainder else []) + parts[1:]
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
        documents.get(entry["node"]["document_id"]) if documents else None,
        snapshot_cutoff,
        action_coverage,
    )
    counts["provision_versions_composed"] += 1


def _write_structure_snapshot(
    files: dict,
    counts: Counter,
    effectivity_summary: dict,
    structure_path: Path,
    documents: dict[str, dict] | None = None,
    snapshot_cutoff: str | None = None,
    action_coverage: dict[str, dict] | None = None,
    selected_node_ids: set[str] | None = None,
    context_only_node_ids: set[str] | None = None,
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
            if selected_node_ids is not None and node_id not in selected_node_ids:
                counts["structure_nodes_outside_processing_scope"] += 1
                continue
            if node_id in seen:
                raise ReconstructionError(f"duplicate structure node: {node_id}")
            seen.add(node_id)
            provision_id = _provision_id(node["node_candidate_id"])
            if provision_id is None:
                raise ReconstructionError(f"missing structure node id: {node_id}")
            context_only = node_id in (context_only_node_ids or ())
            parent_candidate_id = node.get("parent_node_candidate_id")
            parent_id = _provision_id(parent_candidate_id)
            while open_path and open_path[-1]["node_candidate_id"] != parent_candidate_id:
                _flush_composed(
                    files,
                    counts,
                    effectivity_summary,
                    open_path.pop(),
                    documents,
                    snapshot_cutoff,
                    action_coverage,
                )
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
                        and not ancestor["node"].get("direct_content_segments")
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
                    "heading_text": node.get("heading_text"),
                    "label_raw": node.get("label_raw"),
                    "display_order": node["node_order"],
                    "path_raw": node["structure_path"],
                    "source_node_candidate_id": node["node_candidate_id"],
                    "identity_status": "CANDIDATE_SOURCE_STRUCTURE",
                    **({"temporal_evidence_role": "ACTION_SOURCE_CONTEXT"} if context_only else {}),
                },
            )
            counts["provision_identities"] += 1
            text = None if context_only else node.get("direct_content")
            composable = (
                node_id in parents_with_children
                and node["node_type"] in _COMPOSABLE_NODE_TYPES
                and not context_only
            )
            heading_indexes = node.get("source_element_indexes", [])
            if context_only:
                counts["action_source_context_identities"] += 1
            elif text:
                if hashlib.sha256(text.encode()).hexdigest() != node.get("direct_content_sha256"):
                    raise ReconstructionError(f"structure content hash mismatch: {node_id}")
                labelled = _content_parts(node, labelled=True)
                indexes = node["direct_content_element_indexes"]
                for ancestor in open_path:
                    if ancestor["composable"]:
                        ancestor["has_content"] = True
                        ancestor["parts"].extend(labelled)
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
                        document=documents.get(node["document_id"]) if documents else None,
                        snapshot_cutoff=snapshot_cutoff,
                        action_coverage=action_coverage,
                    )
            else:
                counts["provision_identities_without_direct_content"] += 1
                if not composable:
                    counts[f"provision_identities_without_version:{node['node_type']}"] += 1
                if composable and node["node_type"] in {"CLAUSE", "POINT"}:
                    for ancestor in open_path:
                        if ancestor["composable"]:
                            ancestor["element_indexes"].extend(heading_indexes)
                            if node.get("label_raw"):
                                marker = f"{node['label_raw']}{'.' if node['node_type'] == 'CLAUSE' else ')'}"
                                ancestor["parts"].append((min(heading_indexes), 0, marker))
                                ancestor["provision_ids"].append(provision_id)
            open_path.append(
                {
                    "node_candidate_id": node["node_candidate_id"],
                    "node": node,
                    "provision_id": provision_id,
                    "composable": composable,
                    "has_content": bool(text),
                    "parts": _content_parts(node),
                    "provision_ids": [],
                    "element_indexes": list(heading_indexes)
                    + list(node.get("direct_content_element_indexes") or []),
                }
            )
    while open_path:
        _flush_composed(
            files,
            counts,
            effectivity_summary,
            open_path.pop(),
            documents,
            snapshot_cutoff,
            action_coverage,
        )


def verify_source_snapshot_versions(
    structure_path: Path, identities: list[dict], versions: list[dict]
) -> dict[str, dict]:
    """Tái dựng nội dung từ cấu trúc đã khóa, không xác minh hoặc thay đổi hiệu lực."""
    selected = {row["source_node_candidate_id"] for row in identities}
    context_only = {
        row["source_node_candidate_id"]
        for row in identities
        if row.get("temporal_evidence_role") == "ACTION_SOURCE_CONTEXT"
    }
    with tempfile.TemporaryDirectory(prefix="tlcn-source-content-") as name:
        directory = Path(name)
        files = {
            key: (directory / key).open("w", encoding="utf-8")
            for key in (
                "provision_identities.jsonl",
                "provision_versions.jsonl",
                "effectivity_intervals.jsonl",
            )
        }
        try:
            _write_structure_snapshot(
                files,
                Counter(),
                {},
                structure_path,
                selected_node_ids=selected,
                context_only_node_ids=context_only,
            )
        finally:
            for stream in files.values():
                stream.close()
        with (directory / "provision_versions.jsonl").open(encoding="utf-8") as stream:
            replayed = {row["version_id"]: row for row in map(json.loads, stream)}
        with (directory / "provision_identities.jsonl").open(encoding="utf-8") as stream:
            replayed_identities = {row["provision_id"]: row for row in map(json.loads, stream)}
    for identity in identities:
        expected_identity = replayed_identities.get(identity["provision_id"])
        if expected_identity is None or any(
            identity.get(key) != value for key, value in expected_identity.items()
        ):
            raise ReconstructionError(
                f"source identity không khớp cấu trúc: {identity['provision_id']}"
            )
    fields = (
        "version_id",
        "provision_id",
        "text_raw",
        "text_normalized",
        "content_hash",
        "version_kind",
        "artifact_id",
        "artifact_locator",
        "source_element_indexes",
        "source_content_sha256",
        "composed_from_provision_ids",
        "composed_descendant_count",
    )
    verified = {}
    for version in versions:
        if version.get("version_kind") not in {"SOURCE_SNAPSHOT_CANDIDATE", _COMPOSED_VERSION_KIND}:
            continue
        expected = replayed.get(version["version_id"])
        if expected is None or any(version.get(key) != expected.get(key) for key in fields):
            raise ReconstructionError(
                f"source snapshot không khớp cấu trúc: {version['version_id']}"
            )
        verified[version["version_id"]] = expected
    return verified


def reconstruct(
    catalog_path: str | Path,
    identity_dir: str | Path,
    structure_dir: str | Path,
    relations_dir: str | Path,
    legal_candidates_dir: str | Path,
    action_targets_dir: str | Path,
    adjudication_dir: str | Path,
    output_dir: str | Path,
    action_coverage_path: str | Path | None = None,
    *,
    review_resolution_path: str | Path | None = None,
    dependency_verification_dir: str | Path | None = None,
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
    processing_scope = (
        load_processing_scope(
            dependency_verification_dir, catalog_sha256, input_gate["output_sha256"]
        )
        if dependency_verification_dir is not None
        else None
    )
    resolution = (
        load_resolution(
            review_resolution_path,
            snapshot_cutoff=input_gate["snapshot_cutoff"],
            catalog_sha256=catalog_sha256,
        )
        if review_resolution_path is not None
        else None
    )
    documents = _identity_documents(Path(identity_dir))
    adjudication_dir = Path(adjudication_dir)
    effectivity, actions, decision_count = _load_adjudicated_candidates(adjudication_dir)
    action_coverage, action_coverage_sha256 = _load_action_coverage(
        Path(action_coverage_path) if action_coverage_path is not None else None,
        input_gate["snapshot_cutoff"],
    )
    effectivity_summary = {
        document_id: _summarize_effectivity(bucket)
        | {"evidence": sorted(bucket["evidence"], key=lambda item: item["adjudication_id"])}
        for document_id, bucket in effectivity.items()
    }
    structure_run = json.loads((Path(structure_dir) / "run.json").read_text(encoding="utf-8"))
    metadata_records = {}
    metadata_manifest_binding = None
    if "manifest_path" in structure_run and "manifest_sha256" in structure_run:
        manifest_path = Path(structure_run["manifest_path"])
        if _sha256(manifest_path) != structure_run["manifest_sha256"]:
            raise ReconstructionError("official metadata manifest checksum mismatch")
        metadata_records = {
            record["artifact_id"]: record
            for record in json.loads(manifest_path.read_text(encoding="utf-8"))["artifacts"]
        }
        metadata_manifest_binding = {
            "path": str(manifest_path),
            "sha256": structure_run["manifest_sha256"],
        }
    metadata_documents = (
        set(documents) if processing_scope is None else set(processing_scope["document_ids"])
    )
    evidence_pairs = (
        processing_scope["action_pairs"] | processing_scope["source_evidence_pairs"]
        if processing_scope is not None
        else None
    )
    if processing_scope is not None and evidence_pairs is not None:
        for item, _ in actions:
            if any(
                (item["subject_id"], target["document_id"]) in evidence_pairs
                for target in item["candidate_target_documents"]
            ):
                metadata_documents.add(item["asserting_document"]["document_id"])
    metadata_cache = {}
    for document_id in sorted(metadata_documents):
        document = documents[document_id]
        summary = effectivity_summary.get(document_id)
        if (summary or {}).get("verified_dates"):
            continue
        metadata = _metadata_effectivity(document, summary, input_gate["snapshot_cutoff"])
        evidence = (
            _official_metadata_date_evidence(document, metadata, metadata_records, metadata_cache)
            if metadata
            else None
        )
        if evidence is not None and metadata is not None:
            effectivity_summary[document_id] = (summary or {}) | {
                "reconciliation_status": "VERIFIED_OFFICIAL_METADATA_DATE",
                "verified_dates": [metadata["valid_from"]],
                "evidence": [evidence],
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
                },
            )
            counts[f"document_effectivity:{summary['reconciliation_status']}"] += 1

        _write_structure_snapshot(
            files,
            counts,
            effectivity_summary,
            Path(structure_dir) / "structure_candidates.jsonl",
            documents,
            input_gate["snapshot_cutoff"],
            action_coverage,
            processing_scope["node_ids"] if processing_scope else None,
            processing_scope["context_only_node_ids"] if processing_scope else None,
        )

        for item, decision in actions:
            asserting_document_id = item["asserting_document"]["document_id"]
            summary = effectivity_summary.get(asserting_document_id)
            effective_date = (
                summary["verified_dates"][0]
                if summary
                and summary["reconciliation_status"] in _SOURCE_DATE_STATUSES
                and len(summary["verified_dates"]) == 1
                else None
            )
            metadata = _metadata_effectivity(
                documents.get(asserting_document_id),
                summary,
                input_gate["snapshot_cutoff"],
            )
            if effective_date is None and metadata is not None:
                effective_date = metadata["valid_from"]
            effective_date_state = "KNOWN" if effective_date else "UNKNOWN"
            for target in item["candidate_target_documents"]:
                if (
                    processing_scope is not None
                    and evidence_pairs is not None
                    and (item["subject_id"], target["document_id"]) not in evidence_pairs
                ):
                    counts["action_targets_outside_processing_scope"] += 1
                    continue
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
                        "action_verb_raw": item.get("action_verb_raw"),
                        **(
                            {
                                "document_list_operation": True,
                                "source_list_item_node_candidate_id": item[
                                    "source_list_item_node_candidate_id"
                                ],
                                "source_list_item_locator": item["source_list_item_locator"],
                            }
                            if item.get("document_list_operation") is True
                            else {}
                        ),
                        "asserted_by_provision_id": _provision_id(
                            item["asserting_node_candidate_id"]
                        ),
                        "target_entity_type": "DOCUMENT",
                        "target_entity_id": target["document_id"],
                        "affected_span": item.get("target_references_raw"),
                        "event_date": None,
                        "effective_date": effective_date,
                        "effective_date_bound_state": effective_date_state,
                        "effective_date_source": (
                            "ADJUDICATED_EFFECTIVITY_CANDIDATE"
                            if summary
                            and summary["reconciliation_status"]
                            in {"VERIFIED_UNIQUE_SOURCE_DATE", "PARTIAL_VERIFIED_SOURCE_DATE"}
                            else "VBPL_OFFICIAL_EFFECTIVE_FROM_ASSERTION"
                            if metadata is not None
                            else None
                        ),
                        "effective_date_assertion_id": (
                            metadata.get("start_bound_assertion_id") if metadata else None
                        ),
                        "effective_date_artifact_id": (
                            metadata.get("start_bound_artifact_id") if metadata else None
                        ),
                        "effective_date_artifact_locator": (
                            metadata.get("start_bound_artifact_locator") if metadata else None
                        ),
                        "creates_version_id": None,
                        "ends_version_id": None,
                        "artifact_id": decision["review_evidence"]["artifact_id"],
                        "artifact_locator": decision["review_evidence"]["artifact_locator"],
                        "source_span_start": decision["review_evidence"]["source_span_start"],
                        "source_span_end": decision["review_evidence"]["source_span_end"],
                        "source_span_text": decision["review_evidence"].get("source_span_text"),
                        "source_span_segments": decision["review_evidence"].get(
                            "source_span_segments"
                        ),
                        "source_context_segments": decision["review_evidence"].get(
                            "source_context_segments"
                        ),
                        "source_content_hash": decision["review_evidence"].get(
                            "source_content_sha256"
                        ),
                        "verification_status": "EVIDENCE_VERIFIED_TRANSITION_UNRESOLVED",
                        "normative_graph_eligible": False,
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
                    },
                )
                counts["relations"] += 1

        for file in files.values():
            file.flush()
            os.fsync(file.fileno())
            file.close()
        for name, temporary_path in temporary_paths.items():
            temporary_path.replace(output_dir / name)
        if resolution is not None:
            interval_path = output_dir / "effectivity_intervals.jsonl"
            rows = [
                json.loads(line)
                for line in interval_path.read_text(encoding="utf-8").splitlines()
                if line.strip()
            ]
            try:
                apply_owned_resolutions(
                    rows,
                    resolution,
                    "reconstruction",
                    case_fields={"RECONSTRUCTION_END_BOUND": ("version_id",)},
                    positive_predicates={
                        "RECONSTRUCTION_END_BOUND": lambda row: (
                            row.get("end_bound_state") == "KNOWN"
                            and isinstance(row.get("valid_to"), str)
                            and bool(row["valid_to"])
                        )
                    },
                )
            except ReviewResolutionError as error:
                raise ReconstructionError(str(error)) from error
            interval_path.write_text(
                "".join(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n" for row in rows),
                encoding="utf-8",
            )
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
        "inputs": {
            **input_gate["output_sha256"],
            **(
                {"official_metadata_manifest": metadata_manifest_binding}
                if metadata_manifest_binding
                else {}
            ),
            **(
                {"temporal_processing_scope": processing_scope["binding"]}
                if processing_scope
                else {}
            ),
            **(
                {
                    "review_resolution": {
                        "path": resolution.path.as_posix(),
                        "sha256": resolution.sha256,
                    }
                }
                if resolution is not None
                else {}
            ),
        },
        "status": "SUCCEEDED",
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
    if action_coverage_sha256 is not None:
        run["inputs"] = dict(run["inputs"])
        run["inputs"]["action_coverage.jsonl"] = action_coverage_sha256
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
    parser.add_argument("--action-coverage", dest="action_coverage_path")
    parser.add_argument("--review-resolution")
    parser.add_argument("--dependency-verification-dir")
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
            args.action_coverage_path,
            review_resolution_path=args.review_resolution,
            dependency_verification_dir=args.dependency_verification_dir,
        )
    except (OSError, ValueError) as error:
        parser.exit(1, f"error: {error}\n")
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
