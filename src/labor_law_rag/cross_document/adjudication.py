"""Tạo hàng đợi rà soát và xác thực phán quyết thủ công cho các ứng viên pháp lý."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import re
import shutil
import sqlite3
import tempfile
import uuid
from collections import Counter, defaultdict
from contextlib import contextmanager
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from urllib.parse import urlsplit

from labor_law_rag.cross_document.action_targets import (
    _action_preamble,
    _document_name,
    _document_numbers,
    _named_preamble_target,
)
from labor_law_rag.cross_document.domain_scope import (
    domain_processing_required,
    load_provision_domain_scope,
    scope_processing_documents,
)
from labor_law_rag.ingestion.acquire import _slug, load_catalog
from labor_law_rag.parsing.source_text import (
    SourceTextError,
    extract_pdf_lines,
    pdf_locator,
    project_source_segments,
    visible_html_text,
)
from labor_law_rag.parsing.structure import _HtmlElements
from labor_law_rag.parsing.vbpl import _sha256, _stable_id, _text, _write_line
from labor_law_rag.temporal.review_resolution import (
    ReviewResolutionError,
    apply_owned_resolutions,
    load_resolution,
)


class AdjudicationError(ValueError):
    """Đầu vào đã cũ, chưa đầy đủ hoặc vi phạm hợp đồng phán quyết."""


_CORE_REASONS = {"required_seed", "scope_metadata", "candidate_seed", "static_seed"}
_SAFE_IDENTITIES = {
    "UNIQUE_NUMBER",
    "UNIQUE_COMPOSITE_KEY",
    "EXACT_DUPLICATE",
    "COMPOSITE_KEY_MATCH",
}
_DECISIONS = {"VERIFIED", "REJECTED", "CONFLICT", "NEEDS_SOURCE"}
_STRONG_ACTION_TARGETS = {
    "CANDIDATE_UNIQUE_NAMED_SOURCE",
    "CANDIDATE_UNIQUE_EXACT_NUMBER",
    "CANDIDATE_UNIQUE_OFFICIAL_MODIFICATION_RELATION",
    "CANDIDATE_MULTIPLE_UNIQUE_EXACT_NUMBERS",
}
_DIRECT_EFFECTIVITY_DATES = {
    "DATE_PARSED",
    "DATE_PARSED_FROM_CONTEXT",
    "DATE_RESOLVED_FROM_OFFICIAL_PUBLICATION_ANCHOR",
    "DATE_RESOLVED_FROM_SIGNED_ISSUE_ANCHOR",
}
_SELECTION_BASIS = {
    "required_seed": "CURATED_REQUIRED_SEED",
    "candidate_seed": "CURATED_CANDIDATE_SEED",
    "static_seed": "CURATED_STATIC_SEED",
    "scope_metadata": "BOOTSTRAP_METADATA_CANDIDATE",
    "relation_candidate": "BOOTSTRAP_RELATION_CLOSURE_CANDIDATE",
}
_REVIEW_CSV_FIELDS = (
    "review_item_id",
    "subject_type",
    "subject_id",
    "candidate_sha256",
    "review_priority",
    "review_stratum",
    "selection_reason",
    "asserting_number",
    "asserting_title",
    "asserting_url",
    "action_type",
    "target_resolution_status",
    "target_numbers",
    "target_titles",
    "target_urls",
    "target_portal_urls",
    "date_raw",
    "date_context_raw",
    "date_normalized_candidate",
    "date_resolution_status",
    "date_resolution_basis",
    "relative_offset_days",
    "relative_anchor_raw",
    "effectivity_subject_scope",
    "effectivity_subject_raw",
    "effectivity_subject_kind",
    "source_span_text",
    "source_context",
    "decision",
    "legal_basis",
    "reviewer",
    "decided_at",
    "notes",
)
_REVIEW_DECISION_FIELDS = ("decision", "legal_basis", "reviewer", "decided_at", "notes")
_ASSERTING_EFFECTIVITY_TYPE = re.compile(
    r"\b(Bộ\s*luật|Luật|Nghị\s*định|Thông\s*t[ưừự](?:\s+liên\s+tịch)?|"
    r"Quyết\s*định|Nghị\s+quyết(?:\s+liên\s+tịch)?|Pháp\s+lệnh)"
    r"\s*(?:này|naỳ)(?:\s+này)?\s+có\s+hiệu\s+lực",
    re.IGNORECASE,
)
_NON_OPERATIVE_POLICY_TITLE = re.compile(
    r"^Nghị\s+quyết\b.*(?:đơn\s+giản\s+hóa\s+thủ\s+tục\s+hành\s+chính|"
    r"kết\s+quả\s+giám\s+sát|tiếp\s+tục\s+nâng\s+cao)",
    re.IGNORECASE,
)
_NON_LEGISLATIVE_ACTION_CONTEXT = re.compile(
    r"^(?:(?:Sửa\s+đổi(?:,\s*bổ\s+sung)?|Bổ\s+sung(?:,\s*sửa\s+đổi)?)\s+"
    r"(?:(?:các|một\s+số)\s+)?(?:"
    r"quy\s+định\s+để\b|"
    r"quy\s+định\b[^.;]{0,180}:\s*(?:thực\s+hiện\s+)?năm\b|"
    r"(?:danh\s+mục|bảng\s+giá\s+đất)\b[^.;]{0,260}\bkhi\s+cần\s+thiết\b|"
    r"nội\s+dung\s+(?:áp\s+dụng|(?:trên\s+)?(?:giấy|chứng\s+chỉ|hồ\s+sơ))\b|"
    r"các\s+nội\s+dung\b[^.;]{0,100}\bphép\s+bay\b|"
    r"nội\s+dung\b[^.;]{0,100}\bvào\s+máy\s+vi\s+tính\b)|"
    r"Bãi\s+bỏ\s+những\s+quy\s+định\b[^.;]{0,220}"
    r"(?:không\s+phản\s+ánh\s+đúng\s+thực\s+tiễn|chi\s+phí\s+thực\s+hiện))",
    re.IGNORECASE,
)
_META_ACTION_CONTEXT = re.compile(
    r"^(?:Bãi\s+bỏ|Thay\s+thế)\s+"
    r"(?:(?:toàn\s+bộ|một\s+phần)(?:\s+nội\s+dung)?\s+(?:của\s+)?|nội\s+dung\s+của\s+)?"
    r"văn\s+bản\b[^.;]{0,180}\b"
    r"(?:(?:được\s+)?áp\s+dụng\s+(?:trong|như\s+sau)|trong\s+(?:các\s+)?trường\s+hợp)",
    re.IGNORECASE,
)
_META_ACTION_HEADING = re.compile(
    r"\bhình\s+thức\s+xử\s+lý\s+(?:nội\s+dung\s+)?văn\s+bản\b",
    re.IGNORECASE,
)
_LEAD_IN_HEADER_CONTEXT = re.compile(
    r"^(?:(?:\d+\.|\w\))\s*)?(?:(?:Sửa\s+đổi(?:,\s*bãi\s+bỏ)?|Thay\s+thế|Bãi\s+bỏ|Bỏ)\s+(?:các\s+)?(?:văn\s+bản|quy\s+định|cụm\s+từ)[^:]{0,50}(?:sau\s+đây|như\s+sau|sau)|Thông\s+tư\s+này\s+bãi\s+bỏ)\s*:\s*(?:[a-z]\.)?\s*$",
    re.IGNORECASE,
)
_GENERIC_CONFLICT_REPEAL_CONTEXT = re.compile(
    r"\bBãi\s+bỏ\s+(?:những|các)?\s*quy\s+định\s+trước\s+đây\s+(?:của\s+Bộ\s+)?trái\s+với\s+(?:(?:Bộ\s+Luật\s+Lao\s+động\s+và\s+)?(?:Thông\s+tư|Quyết\s+định|Nghị\s+định)\s+này\b|quy\s+định\s+tại\s+Thông\s+tư\s+này)",
    re.IGNORECASE,
)
_OPERATIONAL_TEMPLATE_OR_CV_CONTEXT = re.compile(
    r"^(?:(?:\d+[-\.]\s*)?(?:Bỏ\s+các\s+mẫu\s+chứng\s+từ|Bổ\s+sung\s+thêm\s+các\s+mẫu\s+sổ|Sửa\s+đổi\s+nội\s+dung,\s*kết\s+cấu\s+các\s+mẫu\s+sổ)\b|(?:\d+\.\s*)?Bãi\s+bỏ\s+Công\s+văn\s+số\s+\d+)",
    re.IGNORECASE,
)


def _utc_now() -> str:
    return datetime.now(UTC).isoformat()


def _canonical_sha256(value: object) -> str:
    encoded = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(encoded).hexdigest()


def _load_run(directory: Path, label: str) -> dict:
    path = directory / "run.json"
    try:
        run = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as error:
        raise AdjudicationError(f"invalid {label} run: {path}") from error
    if not isinstance(run, dict):
        raise AdjudicationError(f"invalid {label} run: {path}")
    return run


def _verified_output(
    run: dict, directory: Path, name: str, catalog_sha256: str, label: str
) -> Path:
    path = directory / name
    expected = run.get("output_sha256", {}).get(name)
    if (
        run.get("status") != "SUCCEEDED"
        or run.get("catalog_sha256") != catalog_sha256
        or not isinstance(expected, str)
        or not path.is_file()
        or _sha256(path) != expected
    ):
        raise AdjudicationError(f"{label} is not a verified catalog-matching output")
    return path


def _json_lines(path: Path, label: str):
    with path.open(encoding="utf-8") as file:
        for line_number, line in enumerate(file, 1):
            try:
                row = json.loads(line)
            except json.JSONDecodeError as error:
                raise AdjudicationError(f"invalid {label} JSON at {path}:{line_number}") from error
            if not isinstance(row, dict):
                raise AdjudicationError(f"invalid {label} row at {path}:{line_number}")
            yield row


@contextmanager
def _disk_jsonl_index(
    path: Path,
    label: str,
    key_name: str,
    error_type: type[ValueError] = AdjudicationError,
):
    """Lập chỉ mục JSONL tạm trên đĩa để join theo khóa với RAM hữu hạn."""

    with tempfile.TemporaryDirectory(prefix="labor-law-rag-index-", dir=path.parent) as directory:
        connection = sqlite3.connect(Path(directory) / "records.sqlite3")
        try:
            connection.execute("PRAGMA journal_mode = OFF")
            connection.execute("PRAGMA synchronous = OFF")
            connection.execute("PRAGMA temp_store = FILE")
            connection.execute("PRAGMA cache_size = -8192")
            connection.execute("PRAGMA mmap_size = 0")
            connection.execute(
                "CREATE TABLE records ("
                "key TEXT PRIMARY KEY, payload TEXT NOT NULL, seen INTEGER NOT NULL DEFAULT 0"
                ") WITHOUT ROWID"
            )
            count = 0
            with path.open(encoding="utf-8") as file, connection:
                for line_number, line in enumerate(file, 1):
                    try:
                        item = json.loads(line)
                    except json.JSONDecodeError as error:
                        raise error_type(f"invalid {label} JSON at {path}:{line_number}") from error
                    key = item.get(key_name) if isinstance(item, dict) else None
                    if not isinstance(key, str):
                        raise error_type(f"duplicate or missing {key_name}: {key!r}")
                    try:
                        connection.execute(
                            "INSERT INTO records(key, payload) VALUES (?, ?)", (key, line)
                        )
                    except sqlite3.IntegrityError as error:
                        raise error_type(f"duplicate or missing {key_name}: {key!r}") from error
                    count += 1
            yield connection, count
        finally:
            connection.close()


def _vbpl_portal_url(document: dict) -> str:
    title = document.get("title")
    source_url = document.get("official_source_url")
    if not isinstance(title, str) or not title.strip() or not isinstance(source_url, str):
        return ""
    source_id = source_url.rstrip("/").rsplit("/", 1)[-1]
    if not source_id.isdigit():
        return ""
    return f"https://vbpl.vn/van-ban/chi-tiet/{_slug(title, limit=512)}--{source_id}"


def _documents(path: Path, source_urls: dict[str, str]) -> tuple[dict[str, dict], dict[str, str]]:
    documents = {}
    external_ids = {}
    for row in _json_lines(path, "identity document"):
        document_id = row.get("document_id")
        candidate_id = row.get("document_candidate_id")
        if not isinstance(document_id, str) or not isinstance(candidate_id, str):
            raise AdjudicationError(f"identity document lacks IDs: {candidate_id!r}")
        documents[document_id] = {
            "document_id": document_id,
            "document_candidate_id": candidate_id,
            "number": row.get("number_normalized") or row.get("number_raw"),
            "title": row.get("title"),
            "document_type": row.get("type_raw"),
            "issue_date": row.get("issue_date"),
            "effective_from_asserted": row.get("effective_from"),
            "identity_status": row.get("identity_status"),
            "artifact_id": row.get("artifact_id"),
            "artifact_locator": row.get("artifact_locator"),
            "source_content_sha256": row.get("content_sha256"),
            "source_content_locator": row.get("content_locator"),
            "official_source_url": source_urls.get(str(row.get("external_id"))),
        }
        external_id = row.get("external_id")
        if isinstance(external_id, str):
            external_ids[candidate_id] = external_id
    return documents, external_ids


def _catalog_records(catalog: dict) -> tuple[dict[str, str], dict[str, str]]:
    reasons = {}
    urls = {}
    for artifact in catalog.get("artifacts", []):
        key = artifact.get("artifact_key")
        reason = artifact.get("selection_reason")
        if not isinstance(key, str) or not isinstance(reason, str):
            continue
        if key.startswith("vbpl-") and key.endswith("-record"):
            external_id = key.removeprefix("vbpl-").removesuffix("-record")
            reasons[external_id] = reason
            if isinstance(artifact.get("url"), str):
                urls[external_id] = artifact["url"]
    return reasons, urls


def _priority(reason: str | None, safe: bool, strong: bool) -> str:
    if reason == "required_seed" and safe and strong:
        return "P0"
    if reason in _CORE_REASONS and safe and strong:
        return "P1"
    if reason in _CORE_REASONS and safe:
        return "P2"
    if reason == "relation_candidate" and safe and strong:
        return "P3"
    return "P4"


def _source_fields(candidate: dict) -> dict:
    names = (
        "asserting_node_candidate_id",
        "asserting_node_type",
        "asserting_label_raw",
        "asserting_heading_text",
        "asserting_structure_path",
        "asserting_document_id",
        "asserting_document_candidate_id",
        "identity_status",
        "artifact_id",
        "artifact_locator",
        "source_content_sha256",
        "source_span_start",
        "source_span_end",
        "source_span_text",
        "source_span_segments",
        "source_context_start",
        "source_context_end",
        "source_context",
        "source_context_segments",
        "document_list_operation",
        "source_list_item_node_candidate_id",
        "source_list_item_locator",
        "structure_issues",
        "ancestor_context",
        "relative_anchor_date_candidate",
        "relative_anchor_assertion_id",
        "relative_anchor_artifact_id",
        "relative_anchor_artifact_locator",
        "relative_anchor_source_content_sha256",
        "relative_anchor_source_span_start",
        "relative_anchor_source_span_end",
        "relative_anchor_source_span_text",
        "candidate_basis",
        "verification_status",
    )
    return {
        name: candidate.get(name)
        for name in names
        if name
        not in (
            "document_list_operation",
            "source_list_item_node_candidate_id",
            "source_list_item_locator",
        )
        or candidate.get("document_list_operation") is True
    }


def _review_item(
    candidate: dict,
    target: dict | None,
    documents: dict[str, dict],
    external_ids: dict[str, str],
    reasons: dict[str, str],
) -> dict:
    is_action = target is not None
    subject_type = "LEGISLATIVE_ACTION_CANDIDATE" if is_action else "EFFECTIVITY_CANDIDATE"
    id_field = "action_candidate_id" if is_action else "effectivity_candidate_id"
    subject_id = candidate.get(id_field)
    if not isinstance(subject_id, str):
        raise AdjudicationError(f"candidate lacks {id_field}")
    candidate_id = candidate.get("asserting_document_candidate_id")
    external_id = external_ids.get(candidate_id) if isinstance(candidate_id, str) else None
    reason = reasons.get(external_id) if external_id else None
    document_id = candidate.get("asserting_document_id")
    document_key = document_id if isinstance(document_id, str) else ""
    identity_status = candidate.get("identity_status")
    safe = identity_status in _SAFE_IDENTITIES
    if is_action:
        strong = target.get("target_resolution_status") in {
            "CANDIDATE_UNIQUE_NAMED_SOURCE",
            "CANDIDATE_UNIQUE_EXACT_NUMBER",
            "CANDIDATE_UNIQUE_OFFICIAL_MODIFICATION_RELATION",
            "CANDIDATE_MULTIPLE_UNIQUE_EXACT_NUMBERS",
        }
        details = {
            "action_type": candidate.get("action_type"),
            "action_verb_raw": candidate.get("action_verb_raw"),
            "target_references_raw": candidate.get("target_references_raw"),
            "action_target_candidate_id": target.get("action_target_candidate_id"),
            "target_resolution_status": target.get("target_resolution_status"),
            "target_resolution_basis": target.get("target_resolution_basis"),
            "relation_assertion_ids": target.get("relation_assertion_ids", []),
            "candidate_target_document_ids": target.get("candidate_document_ids"),
            "candidate_target_documents": [
                documents.get(document_id, {"document_id": document_id})
                for document_id in target.get("candidate_document_ids", [])
            ],
            "number_matches": target.get("number_matches"),
            "target_resolution_evidence": target.get("target_resolution_evidence"),
        }
        stratum_value = candidate.get("action_type") or "UNKNOWN"
    else:
        asserting_document = documents.get(document_key, {"document_id": document_id})
        date_normalized = candidate.get("date_normalized_candidate")
        date_status = candidate.get("date_resolution_status")
        date_basis = candidate.get("date_resolution_basis")
        (
            date_normalized,
            date_status,
            date_basis,
        ) = _resolve_relative_effectivity(candidate)
        if (
            date_status == "RELATIVE_DATE_UNRESOLVED"
            and candidate.get("effectivity_subject_scope") == "ASSERTING_DOCUMENT"
            and isinstance(asserting_document.get("issue_date"), str)
        ):
            date_normalized = asserting_document["issue_date"]
            date_status = "DATE_RESOLVED_FROM_ISSUE_DATE"
            date_basis = "ASSERTING_DOCUMENT_ISSUE_DATE"
        strong = (
            candidate.get("effectivity_subject_scope") == "ASSERTING_DOCUMENT"
            and candidate.get("effectivity_subject_kind") == "DOCUMENT"
            and date_status
            in {
                "DATE_PARSED",
                "DATE_PARSED_FROM_CONTEXT",
                "DATE_RESOLVED_FROM_ISSUE_DATE",
            }
        )
        details = {
            "expression_raw": candidate.get("expression_raw"),
            "date_raw": candidate.get("date_raw"),
            "date_context_raw": candidate.get("date_context_raw"),
            "date_normalized_candidate": date_normalized,
            "date_resolution_status": date_status,
            "date_resolution_basis": date_basis,
            "relative_offset_days": candidate.get("relative_offset_days"),
            "relative_anchor_raw": candidate.get("relative_anchor_raw"),
            "effectivity_subject_scope": candidate.get("effectivity_subject_scope"),
            "effectivity_subject_raw": candidate.get("effectivity_subject_raw"),
            "effectivity_subject_kind": candidate.get("effectivity_subject_kind"),
        }
        stratum_value = date_status or "UNKNOWN"
    priority = _priority(reason, safe, strong)
    candidate_payload = {"candidate": candidate, "target": target}
    document_id = candidate.get("asserting_document_id")
    return {
        "review_item_id": _stable_id("review-item", subject_type, subject_id),
        "subject_type": subject_type,
        "subject_id": subject_id,
        "candidate_sha256": _canonical_sha256(candidate_payload),
        "review_priority": priority,
        "review_stratum": f"{'ACTION' if is_action else 'EFFECTIVITY'}:{stratum_value}:{priority}",
        "selection_reason": reason,
        "selection_basis": _SELECTION_BASIS.get(reason or "", "UNMAPPED_CANDIDATE"),
        "scope_review_bucket": (
            "CORE_SOURCE_CANDIDATE" if reason in _CORE_REASONS else "RELATION_CLOSURE_CANDIDATE"
        ),
        "asserting_document": documents.get(document_key, {"document_id": document_id}),
        **details,
        **_source_fields(candidate),
    }


def _atomic_jsonl(path: Path, rows) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=path.parent, delete=False) as file:
        temporary = Path(file.name)
        try:
            for row in rows:
                _write_line(file, row)
            file.flush()
            os.fsync(file.fileno())
        except BaseException:
            temporary.unlink(missing_ok=True)
            raise
    temporary.replace(path)


def _atomic_json(path: Path, value: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=path.parent, delete=False) as file:
        json.dump(value, file, ensure_ascii=False, indent=2)
        file.write("\n")
        file.flush()
        os.fsync(file.fileno())
        temporary = Path(file.name)
    temporary.replace(path)


def _atomic_review_csv(path: Path, rows: list[dict]) -> None:
    with tempfile.NamedTemporaryFile(
        "w", encoding="utf-8", newline="", dir=path.parent, delete=False
    ) as file:
        temporary = Path(file.name)
        writer = csv.DictWriter(file, fieldnames=_REVIEW_CSV_FIELDS)
        writer.writeheader()
        for item in rows:
            asserting = item["asserting_document"]
            targets = item.get("candidate_target_documents", [])
            writer.writerow(
                {
                    **{name: item.get(name) for name in _REVIEW_CSV_FIELDS},
                    "asserting_number": asserting.get("number"),
                    "asserting_title": asserting.get("title"),
                    "asserting_url": asserting.get("official_source_url"),
                    "target_numbers": " | ".join(
                        str(target.get("number") or "") for target in targets
                    ),
                    "target_titles": " | ".join(
                        str(target.get("title") or "") for target in targets
                    ),
                    "target_urls": " | ".join(
                        str(target.get("official_source_url") or "") for target in targets
                    ),
                    "target_portal_urls": " | ".join(
                        _vbpl_portal_url(target) for target in targets
                    ),
                }
            )
        file.flush()
        os.fsync(file.fileno())
        temporary.replace(path)


def _review_csv_rows(path: Path) -> list[dict]:
    with path.open(encoding="utf-8-sig", newline="") as file:
        reader = csv.DictReader(file)
        fields = reader.fieldnames or []
        missing = [field for field in _REVIEW_CSV_FIELDS if field not in fields]
        if missing:
            raise AdjudicationError(f"review CSV thiếu cột: {', '.join(missing)}")
        rows = []
        for line_number, row in enumerate(reader, 2):
            if None in row:
                raise AdjudicationError(f"review CSV thừa cột tại dòng {line_number}")
            rows.append({field: row.get(field) or "" for field in _REVIEW_CSV_FIELDS})
    return rows


def export_review(
    queue_path: str | Path,
    output_csv: str | Path,
    seed_decisions_path: str | Path | None = None,
) -> dict:
    """Xuất toàn bộ queue thành worksheet và seed theo review_item_id + candidate hash."""

    queue_path = Path(queue_path)
    output_csv = Path(output_csv)
    queue = list(_json_lines(queue_path, "review queue"))
    queue_by_id = {}
    for item in queue:
        review_id = item.get("review_item_id")
        if not isinstance(review_id, str) or not review_id or review_id in queue_by_id:
            raise AdjudicationError(f"duplicate or missing review_item_id: {review_id!r}")
        queue_by_id[review_id] = item

    seeds = {}
    stale = 0
    seed_sha256 = None
    if seed_decisions_path is not None:
        seed_decisions_path = Path(seed_decisions_path)
        seed_sha256 = _sha256(seed_decisions_path)
        for row in _review_csv_rows(seed_decisions_path):
            review_id = row.get("review_item_id")
            if review_id in seeds:
                raise AdjudicationError(f"duplicate seed decision for {review_id!r}")
            item = queue_by_id.get(review_id)
            if item is None or row.get("candidate_sha256") != item.get("candidate_sha256"):
                stale += 1
                continue
            if _nonempty(row.get("decision")):
                seeds[review_id] = row

    rows = []
    for item in queue:
        row = dict(item)
        seed = seeds.get(item["review_item_id"])
        for field in _REVIEW_DECISION_FIELDS:
            row[field] = seed.get(field, "") if seed is not None else ""
        rows.append(row)
    _atomic_review_csv(output_csv, rows)
    counts = {
        "queue_items": len(queue),
        "carried": len(seeds),
        "pending": len(queue) - len(seeds),
        "stale": stale,
    }
    return {
        "status": "SUCCEEDED",
        "queue_sha256": _sha256(queue_path),
        "seed_sha256": seed_sha256,
        "output_sha256": _sha256(output_csv),
        "counts": counts,
    }


def _atomic_copy(source: Path, destination: Path) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    with (
        source.open("rb") as source_file,
        tempfile.NamedTemporaryFile("wb", dir=destination.parent, delete=False) as file,
    ):
        temporary = Path(file.name)
        try:
            shutil.copyfileobj(source_file, file)
            file.flush()
            os.fsync(file.fileno())
        except BaseException:
            temporary.unlink(missing_ok=True)
            raise
        temporary.replace(destination)


def _anchor_document_number(text: str, document_number: str) -> re.Match[str] | None:
    """Khớp toàn bộ số hiệu, không nhận số hiệu nằm trong một số khác."""
    return re.search(rf"(?<![\w/]){re.escape(document_number)}(?![\w/-])", text, re.IGNORECASE)


def _anchor_date(text: str, document_number: str, kind: str) -> str | None:
    context = text
    if kind == "SIGNED_ISSUE_ANCHOR":
        document_match = _anchor_document_number(text, document_number)
        if document_match is None:
            return None
        context = text[document_match.end() :]
    patterns = (
        r"\b(\d{1,2})\s*[-/.]\s*(\d{1,2})\s*[-/.]\s*(\d{4})\b",
        r"\b(\d{1,2})\D{1,12}(\d{1,2})\D{1,12}(\d{4})\b",
    )
    for pattern in patterns:
        match = re.search(pattern, context)
        if match is None:
            continue
        try:
            return date(*map(int, reversed(match.groups()))).isoformat()
        except ValueError:
            continue
    return None


def _signed_issue_anchor_span(text: str, document_number: str) -> tuple[str, int, int, str] | None:
    document_match = _anchor_document_number(text, document_number)
    if document_match is None:
        return None
    label = re.search(
        r"\bngày\s+ban\s+hành\b",
        text[document_match.end() :],
        re.IGNORECASE,
    )
    if label is None:
        return None
    date_start = document_match.end() + label.end()
    match = re.search(
        r"\b\d{1,2}\s*[-/.]\s*\d{1,2}\s*[-/.]\s*\d{4}\b",
        text[date_start : date_start + 80],
    )
    if match is None:
        return None
    try:
        anchor_date = date(
            *map(int, reversed(re.split(r"\s*[-/.]\s*", match.group(0))))
        ).isoformat()
    except ValueError:
        return None
    span_start = date_start + match.start()
    span_end = date_start + match.end()
    return anchor_date, span_start, span_end, match.group(0)


def _vbpl_issue_anchor_span(
    text: str, document_number: str, expected_year: str | None
) -> tuple[str, int, int, str] | None:
    """Tìm ngày trên phần đầu toàn văn VBPL, không dùng trường metadata issueDate."""
    head = text[:1600]
    tokens = [token for token in re.split(r"[-/\s]+", document_number) if token]
    separator = r"[\s/-]+"
    number_pattern = (
        rf"(?<!\w){separator.join(re.escape(token) for token in tokens)}(?![\w/-])"
        if tokens
        else r"(?!)"
    )
    number_match = re.search(number_pattern, head, re.IGNORECASE)
    number_end = number_match.end() if number_match is not None else None
    if number_match is None and tokens:
        compact_head = "".join(char for char in head if char.isalnum()).replace("Ð", "Đ")
        compact_number = "".join(char for char in document_number if char.isalnum()).replace(
            "Ð", "Đ"
        )
        compact_match = re.search(re.escape(compact_number), compact_head, re.IGNORECASE)
        if compact_match is not None:
            compact_offsets = [index for index, char in enumerate(head) if char.isalnum()]
            original_start = compact_offsets[compact_match.start()]
            original_end = compact_offsets[compact_match.end() - 1] + 1
            if (original_start == 0 or not head[original_start - 1].isalnum()) and (
                original_end == len(head) or not head[original_end].isalnum()
            ):
                number_end = original_end
    # Không suy ngày từ tiêu đề chung: hồ sơ VBPL có thể chứa văn bản khác
    # hoặc số hiệu bị lệch, khi đó ngày gần nhất không phải ngày ký của hồ sơ.
    if number_end is None:
        return None
    window = head[number_end : number_end + 280]
    candidates = list(
        re.finditer(
            r"(?P<date>\d{1,2}\s+THÁNG\s+\d{1,2}\s+NĂM\s+\d{4}|"
            r"\d{1,2}\s*[-/.]\s*\d{1,2}\s*[-/.]\s*\d{4}|"
            r"\d{1,2}\s+\d{1,2}\s+\d{4})",
            window,
            re.IGNORECASE,
        )
    )
    offset = number_end
    for match in candidates:
        raw = match.group("date")
        normalized = re.sub(r"\s+THÁNG\s+", "/", raw, flags=re.IGNORECASE)
        normalized = re.sub(r"\s+NĂM\s+", "/", normalized, flags=re.IGNORECASE)
        normalized = re.sub(r"\s+", "/", normalized)
        parts = re.split(r"\s*[-/.]\s*|/", normalized)
        if len(parts) != 3:
            continue
        try:
            anchor_date = date(int(parts[2]), int(parts[1]), int(parts[0])).isoformat()
        except ValueError:
            continue
        if expected_year and not anchor_date.startswith(f"{expected_year}-"):
            continue
        return anchor_date, offset + match.start("date"), offset + match.end("date"), raw
    return None


def _html_issue_anchor_span(
    text: str, expected_year: str | None
) -> tuple[str, int, int, str] | None:
    """Tìm mốc ban hành trên trang chi tiết Công báo."""
    match = re.search(
        r"\b(?:ban\s+hành|ngày\s+ban\s+hành)\s*[:：]?\s*"
        r"(?P<date>\d{1,2}\s*[-/.]\s*\d{1,2}\s*[-/.]\s*\d{4})",
        text[:3000],
        re.IGNORECASE,
    )
    if match is None:
        return None
    raw = match.group("date")
    try:
        anchor_date = date(*map(int, reversed(re.split(r"\s*[-/.]\s*", raw)))).isoformat()
    except ValueError:
        return None
    if expected_year and not anchor_date.startswith(f"{expected_year}-"):
        return None
    return anchor_date, match.start("date"), match.end("date"), raw


def _relative_anchor_evidence(
    catalog: dict,
    manifest_path: str | Path | None,
    catalog_sha256: str,
    documents: dict | None = None,
) -> dict[tuple[str, str], dict]:
    if manifest_path is None:
        return {}
    path = Path(manifest_path)
    try:
        manifest = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise AdjudicationError(f"invalid acquisition manifest: {path}") from error
    if (
        manifest.get("snapshot_cutoff") != catalog.get("snapshot_cutoff")
        or manifest.get("catalog_sha256") != catalog_sha256
    ):
        raise AdjudicationError("relative anchor manifest does not match current catalog")
    latest = {
        (record.get("artifact_key"), record.get("source_url")): record
        for record in manifest.get("artifacts", [])
    }
    expected_dates: dict[str, set[str]] = defaultdict(set)
    expected_dates_by_artifact: dict[str, set[str]] = defaultdict(set)
    for document in (documents or {}).values():
        if isinstance(document.get("number"), str) and isinstance(document.get("issue_date"), str):
            expected_dates[document["number"].upper()].add(document["issue_date"])
            if isinstance(document.get("artifact_id"), str):
                expected_dates_by_artifact[document["artifact_id"]].add(document["issue_date"])
    evidence: dict[tuple[str, str], list[dict]] = defaultdict(list)
    for artifact in catalog.get("artifacts", []):
        source = artifact.get("source")
        role = artifact.get("role")
        document_key = artifact.get("document_key")
        record = latest.get((artifact.get("artifact_key"), artifact.get("url")))
        if not isinstance(document_key, str) or not isinstance(record, dict):
            continue
        canonical_number = document_key.upper()
        artifact_id = record.get("artifact_id")
        issue_dates = (
            expected_dates_by_artifact.get(artifact_id) if isinstance(artifact_id, str) else None
        ) or expected_dates.get(canonical_number, set())
        if len(issue_dates) != 1:
            continue
        expected_issue_date = next(iter(issue_dates))
        source_path = Path(record.get("storage_path", ""))
        if record.get("quality_status") != "PASSED" or not source_path.is_file():
            continue

        if source == "vbpl":
            try:
                if _sha256(source_path) != record.get("sha256"):
                    continue
                payload = json.loads(source_path.read_text(encoding="utf-8"))
                data = payload.get("data") if isinstance(payload, dict) else None
                document_content = data.get("documentContent") if isinstance(data, dict) else None
                content = (
                    document_content.get("content") if isinstance(document_content, dict) else None
                )
                if not isinstance(content, str):
                    continue
                visible = visible_html_text(content)
                anchor = _vbpl_issue_anchor_span(visible, document_key, expected_issue_date[:4])
            except (OSError, UnicodeError, json.JSONDecodeError):
                continue
            if anchor is not None:
                anchor_date, span_start, span_end, span_text = anchor
                evidence[(canonical_number, "SIGNED_ISSUE_ANCHOR")].append(
                    {
                        "relative_anchor_date_candidate": anchor_date,
                        "relative_anchor_assertion_id": _stable_id(
                            "relative-anchor",
                            record.get("artifact_id"),
                            "SIGNED_ISSUE_ANCHOR",
                            span_start,
                        ),
                        "relative_anchor_artifact_id": record.get("artifact_id"),
                        "relative_anchor_artifact_locator": "$.data.documentContent.content",
                        "relative_anchor_source_content_sha256": hashlib.sha256(
                            visible.encode("utf-8")
                        ).hexdigest(),
                        "relative_anchor_source_span_start": span_start,
                        "relative_anchor_source_span_end": span_end,
                        "relative_anchor_source_span_text": span_text,
                    }
                )
            continue

        if source == "congbao" and role == "publication_detail":
            try:
                if _sha256(source_path) != record.get("sha256"):
                    continue
                text = visible_html_text(source_path.read_text(encoding="utf-8"))
            except (OSError, UnicodeError):
                continue
            anchor = _html_issue_anchor_span(text, expected_issue_date[:4])
            if anchor is None:
                continue
            anchor_date, span_start, span_end, span_text = anchor
            evidence[(canonical_number, "SIGNED_ISSUE_ANCHOR")].append(
                {
                    "relative_anchor_date_candidate": anchor_date,
                    "relative_anchor_assertion_id": _stable_id(
                        "relative-anchor",
                        record.get("artifact_id"),
                        "SIGNED_ISSUE_ANCHOR",
                        span_start,
                    ),
                    "relative_anchor_artifact_id": record.get("artifact_id"),
                    "relative_anchor_artifact_locator": record.get("locator")
                    or record.get("source_url"),
                    "relative_anchor_source_content_sha256": hashlib.sha256(
                        text.encode("utf-8")
                    ).hexdigest(),
                    "relative_anchor_source_span_start": span_start,
                    "relative_anchor_source_span_end": span_end,
                    "relative_anchor_source_span_text": span_text,
                }
            )
            continue

        if source == "chinhphu" and role == "official_fallback_detail":
            try:
                if _sha256(source_path) != record.get("sha256"):
                    continue
                text = visible_html_text(source_path.read_text(encoding="utf-8"))
            except (OSError, UnicodeError):
                continue
            anchor = _signed_issue_anchor_span(text, document_key)
            if anchor is None:
                continue
            anchor_date, span_start, span_end, span_text = anchor
            if anchor_date != expected_issue_date:
                continue
            evidence[(canonical_number, "SIGNED_ISSUE_ANCHOR")].append(
                {
                    "relative_anchor_date_candidate": anchor_date,
                    "relative_anchor_assertion_id": _stable_id(
                        "relative-anchor",
                        record.get("artifact_id"),
                        "SIGNED_ISSUE_ANCHOR",
                        span_start,
                    ),
                    "relative_anchor_artifact_id": record.get("artifact_id"),
                    "relative_anchor_artifact_locator": record.get("locator")
                    or record.get("source_url"),
                    "relative_anchor_source_content_sha256": hashlib.sha256(
                        text.encode("utf-8")
                    ).hexdigest(),
                    "relative_anchor_source_span_start": span_start,
                    "relative_anchor_source_span_end": span_end,
                    "relative_anchor_source_span_text": span_text,
                }
            )
            continue

        if source != "congbao" or role not in {
            "official_publication_pdf",
            "signed_publication_pdf",
        }:
            continue
        try:
            lines, metadata = extract_pdf_lines(source_path, expected_sha256=record.get("sha256"))
        except (OSError, SourceTextError):
            continue
        # Metadata chỉ ràng buộc định danh, không thay bằng chứng ngày trong PDF.
        signed_dates = {
            value
            for line in lines
            if (
                value := _anchor_date(
                    str(line.get("text") or ""), document_key, "SIGNED_ISSUE_ANCHOR"
                )
            )
        }
        if signed_dates != {expected_issue_date}:
            continue
        for kind in ("OFFICIAL_PUBLICATION_ANCHOR", "SIGNED_ISSUE_ANCHOR"):
            for line in lines:
                text = str(line.get("text") or "")
                if kind == "OFFICIAL_PUBLICATION_ANCHOR" and "công báo" not in text.casefold():
                    continue
                anchor_date = _anchor_date(text, document_key, kind)
                if anchor_date is None:
                    continue
                line_number = line.get("global_line", line.get("line"))
                evidence[(canonical_number, kind)].append(
                    {
                        "relative_anchor_date_candidate": anchor_date,
                        "relative_anchor_assertion_id": _stable_id(
                            "relative-anchor", record.get("artifact_id"), kind, line_number
                        ),
                        "relative_anchor_artifact_id": record.get("artifact_id"),
                        "relative_anchor_artifact_locator": record.get("locator")
                        or record.get("source_url"),
                        "relative_anchor_source_content_sha256": metadata["source_content_sha256"],
                        "relative_anchor_source_span_start": line_number,
                        "relative_anchor_source_span_end": line_number,
                        "relative_anchor_source_span_text": text,
                    }
                )
                break
    return {
        key: values[0]
        for key, values in evidence.items()
        if len({value["relative_anchor_date_candidate"] for value in values}) == 1
    }


def finalize_adjudications(
    queue_path: str | Path,
    human_decisions_path: str | Path,
    rule_baseline_path: str | Path,
    output_dir: str | Path,
    *,
    review_resolution_path: str | Path | None = None,
) -> dict:
    """Chuẩn hóa review người dùng, hạ VERIFIED thiếu evidence và ghi run manifest."""

    queue_path = Path(queue_path)
    human_decisions_path = Path(human_decisions_path)
    queue_run = _verify_review_queue(queue_path)
    rule_baseline_path = Path(rule_baseline_path)
    output_dir = Path(output_dir)
    queue = list(_json_lines(queue_path, "review queue"))
    resolution = (
        load_resolution(
            review_resolution_path,
            snapshot_cutoff=queue_run["snapshot_cutoff"],
            catalog_sha256=queue_run["catalog_sha256"],
        )
        if review_resolution_path is not None
        else None
    )
    queue_by_id = {}
    for item in queue:
        review_id = item.get("review_item_id")
        if not isinstance(review_id, str) or not review_id or review_id in queue_by_id:
            raise AdjudicationError(f"duplicate or missing review_item_id: {review_id!r}")
        queue_by_id[review_id] = item

    baseline = list(_json_lines(rule_baseline_path, "rule baseline"))
    expected_hashes = Counter(item.get("candidate_sha256") for item in queue)
    actual_hashes = Counter(item.get("candidate_sha256") for item in baseline)
    if actual_hashes != expected_hashes:
        raise AdjudicationError("rule baseline does not cover the current queue")

    human_rows = (
        _review_csv_rows(human_decisions_path)
        if human_decisions_path.suffix.lower() == ".csv"
        else list(_json_lines(human_decisions_path, "human decision"))
    )
    human_by_id = {}
    for row in human_rows:
        review_id = row.get("review_item_id")
        if review_id in human_by_id:
            raise AdjudicationError(f"duplicate human decision for {review_id!r}")
        human_by_id[review_id] = row

    human_output = []
    adjudications = []
    human_counts = Counter()
    canonical_counts = Counter()
    evidence_downgrades = Counter()
    reviewers = set()
    for item in queue:
        review_id = item["review_item_id"]
        human = human_by_id.get(review_id)
        if human is None:
            raise AdjudicationError(f"{review_id} has no human decision")
        if (
            human.get("subject_type") != item.get("subject_type")
            or human.get("subject_id") != item.get("subject_id")
            or human.get("candidate_sha256") != item.get("candidate_sha256")
        ):
            raise AdjudicationError(f"stale or altered human decision subject: {review_id}")
        verdict = human.get("decision")
        if verdict not in _DECISIONS:
            raise AdjudicationError(f"invalid human decision for {review_id}: {verdict!r}")
        if not _nonempty(human.get("legal_basis")):
            raise AdjudicationError(f"legal_basis is required for {review_id}")
        if not _nonempty(human.get("reviewer")):
            raise AdjudicationError(f"reviewer is required for {review_id}")
        if not _aware_iso8601(human.get("decided_at")):
            raise AdjudicationError(f"timezone-aware decided_at is required for {review_id}")

        canonical = verdict
        evidence_error = _verified_evidence_error(item) if verdict == "VERIFIED" else None
        if evidence_error is not None:
            canonical = "CONFLICT" if _relative_effectivity_conflict(item) else "NEEDS_SOURCE"
            evidence_downgrades[evidence_error] += 1
        human_counts[verdict] += 1
        canonical_counts[canonical] += 1
        reviewers.add(human["reviewer"])
        human_output.append(dict(human))
        adjudications.append(
            {
                "adjudication_id": _stable_id(
                    "adjudication", item["subject_type"], item["subject_id"]
                ),
                "review_item_id": review_id,
                "subject_type": item["subject_type"],
                "subject_id": item["subject_id"],
                "assertion_ids": [item["subject_id"]],
                "candidate_sha256": item["candidate_sha256"],
                "decision": canonical,
                "reviewer_decision": verdict,
                "canonical_decision": canonical,
                "legal_basis": human["legal_basis"],
                "reviewer": human["reviewer"],
                "decided_at": human["decided_at"],
                "review_rule": ("HUMAN_REVIEW_EVIDENCE_GATE" if evidence_error else "HUMAN_REVIEW"),
                "review_evidence": _review_evidence(item),
                "evidence_gate_reason": evidence_error,
                "notes": human.get("notes") or "",
                "catalog_selection_reason": item.get("selection_reason"),
                "catalog_selection_basis": item.get("selection_basis"),
                "normative_use_status": (
                    "BLOCKED_PENDING_VERSION_RELATION_EFFECTIVITY_RECONCILIATION"
                ),
            }
        )
    if set(human_by_id) != set(queue_by_id):
        raise AdjudicationError("human decisions do not exactly cover the current queue")

    output_dir.mkdir(parents=True, exist_ok=True)
    human_output_path = output_dir / "human_review_decisions.jsonl"
    adjudications_path = output_dir / "adjudications.jsonl"
    baseline_output_path = output_dir / "rule_assisted_decisions.jsonl"
    _atomic_jsonl(human_output_path, human_output)
    _atomic_jsonl(adjudications_path, adjudications)
    if rule_baseline_path.resolve() != baseline_output_path.resolve():
        _atomic_copy(rule_baseline_path, baseline_output_path)
    if resolution is not None:
        try:
            for path, case_types in (
                (
                    adjudications_path,
                    {"ADJUDICATION_CONFLICT", "ADJUDICATION_SOURCE_GAP"},
                ),
                (baseline_output_path, {"BASE_RULE_AUDIT"}),
            ):
                rows = list(_json_lines(path, path.name))
                apply_owned_resolutions(
                    rows,
                    resolution,
                    "adjudication",
                    case_fields={
                        "ADJUDICATION_CONFLICT": ("review_item_id",),
                        "ADJUDICATION_SOURCE_GAP": ("review_item_id",),
                        "BASE_RULE_AUDIT": ("review_item_id",),
                    },
                    positive_predicates={
                        case_type: lambda row: (
                            row.get("decision") == "VERIFIED"
                            or row.get("reviewer_decision") == "VERIFIED"
                        )
                        for case_type in (
                            "ADJUDICATION_CONFLICT",
                            "ADJUDICATION_SOURCE_GAP",
                            "BASE_RULE_AUDIT",
                        )
                    },
                    case_types=case_types,
                )
                _atomic_jsonl(path, rows)
        except ReviewResolutionError as error:
            raise AdjudicationError(str(error)) from error
    output_sha256 = {
        baseline_output_path.name: _sha256(baseline_output_path),
        human_output_path.name: _sha256(human_output_path),
        adjudications_path.name: _sha256(adjudications_path),
    }
    validation = {
        "status": "SUCCEEDED",
        "queue_sha256": _sha256(queue_path),
        "human_decisions_sha256": output_sha256[human_output_path.name],
        "adjudications_sha256": output_sha256[adjudications_path.name],
        "counts": dict(sorted(canonical_counts.items())),
        "human_counts": dict(sorted(human_counts.items())),
        "evidence_gate_downgrades": dict(sorted(evidence_downgrades.items())),
    }
    run = {
        "schema_version": 1,
        "review_protocol": "HUMAN_REVIEW_2026_V1",
        "queue_path": queue_path.as_posix(),
        "queue_sha256": _sha256(queue_path),
        "rule_assisted_baseline_sha256": output_sha256[baseline_output_path.name],
        "human_review_decisions_path": human_output_path.as_posix(),
        "reviewers": sorted(reviewers),
        "counts": dict(sorted(canonical_counts.items())),
        "human_counts": dict(sorted(human_counts.items())),
        "validation": validation,
        "status": "SUCCEEDED",
        "output_sha256": output_sha256,
    }
    if resolution is not None:
        run["inputs"] = {
            "review_resolution": {
                "path": resolution.path.as_posix(),
                "sha256": resolution.sha256,
            }
        }
    _atomic_json(output_dir / "decision_run.json", run)
    return run


def build_review_queue(
    catalog_path: str | Path,
    identity_dir: str | Path,
    legal_candidates_dir: str | Path,
    action_targets_dir: str | Path,
    output_dir: str | Path,
    pilot_per_stratum: int = 10,
    manifest_path: str | Path | None = None,
    *,
    provision_scope_dir: str | Path | None = None,
) -> dict:
    """Tạo hàng đợi ưu tiên; mẫu review phân tầng là tùy chọn và không phải gold."""

    if pilot_per_stratum < 0:
        raise AdjudicationError("pilot_per_stratum must be non-negative")
    catalog, catalog_sha256 = load_catalog(catalog_path)
    identity_dir = Path(identity_dir)
    legal_candidates_dir = Path(legal_candidates_dir)
    action_targets_dir = Path(action_targets_dir)
    output_dir = Path(output_dir)
    identity_run = _load_run(identity_dir, "identity")
    legal_run = _load_run(legal_candidates_dir, "legal candidates")
    targets_run = _load_run(action_targets_dir, "action targets")
    documents_path = _verified_output(
        identity_run, identity_dir, "documents.jsonl", catalog_sha256, "identity documents"
    )
    actions_path = _verified_output(
        legal_run,
        legal_candidates_dir,
        "legislative_action_candidates.jsonl",
        catalog_sha256,
        "action candidates",
    )
    effectivity_path = _verified_output(
        legal_run,
        legal_candidates_dir,
        "effectivity_candidates.jsonl",
        catalog_sha256,
        "effectivity candidates",
    )
    targets_path = _verified_output(
        targets_run,
        action_targets_dir,
        "action_target_candidates.jsonl",
        catalog_sha256,
        "action target candidates",
    )
    if targets_run.get("input_action_candidates_sha256") not in (
        None,
        legal_run["output_sha256"][actions_path.name],
    ):
        raise AdjudicationError("action targets do not match the current action candidates")

    scope_documents = None
    if provision_scope_dir is not None:
        scope_run = load_provision_domain_scope(provision_scope_dir, catalog_sha256)
        if scope_run["inputs"]["identity_documents"]["sha256"] != _sha256(
            documents_path
        ) or scope_run["inputs"]["structure_candidates"]["sha256"] != legal_run.get(
            "input_structure_candidates_sha256"
        ):
            raise AdjudicationError("early domain scope does not match queue sources")
        scope_documents = scope_processing_documents(provision_scope_dir)
    reasons, source_urls = _catalog_records(catalog)
    documents, external_ids = _documents(documents_path, source_urls)
    relative_anchor_evidence = (
        _relative_anchor_evidence(catalog, manifest_path, catalog_sha256, documents)
        if scope_documents is None
        else {}
    )
    output_dir.mkdir(parents=True, exist_ok=True)
    counts = {
        "subjects": Counter(),
        "priorities": Counter(),
        "strata": Counter(),
        "selection_reasons": Counter(),
        "excluded_selection_reasons": Counter(),
    }
    if scope_documents is not None:
        counts["domain_excluded_subjects"] = Counter()
        counts["domain_input_subjects"] = Counter()
    retained_action_documents = set()
    pilot: dict[str, list[tuple[str, dict]]] = defaultdict(list)
    buckets = {}
    started_at = _utc_now()
    try:
        for priority in ("P0", "P1", "P2", "P3", "P4"):
            file = tempfile.NamedTemporaryFile(  # noqa: SIM115 - được đóng ở bên dưới
                "w", encoding="utf-8", dir=output_dir, delete=False
            )
            buckets[priority] = (file, Path(file.name))
        exclusions = None
        if scope_documents is not None:
            exclusions = tempfile.NamedTemporaryFile(  # noqa: SIM115 - đóng cùng các bucket
                "w", encoding="utf-8", dir=output_dir, delete=False
            )
            buckets["DOMAIN_EXCLUSIONS"] = (exclusions, Path(exclusions.name))

        def add(item: dict) -> None:
            reason = item.get("selection_reason")
            if scope_documents is None and reason not in _CORE_REASONS:
                counts["excluded_selection_reasons"][reason or "UNMAPPED"] += 1
                return
            if scope_documents is not None:
                counts["domain_input_subjects"][item["subject_type"]] += 1
                required = domain_processing_required(item, scope_documents)
                if item["subject_type"] == "EFFECTIVITY_CANDIDATE":
                    required |= item.get("asserting_document_id") in retained_action_documents
                if not required:
                    assert exclusions is not None
                    _write_line(
                        exclusions,
                        item
                        | {
                            "exclusion_reason": "OUT_OF_SCOPE_NO_REQUIRED_DEPENDENCY",
                        },
                    )
                    counts["domain_excluded_subjects"][item["subject_type"]] += 1
                    return
                if item["subject_type"] == "LEGISLATIVE_ACTION_CANDIDATE":
                    retained_action_documents.add(item.get("asserting_document_id"))
                    retained_action_documents.update(
                        item.get("candidate_target_document_ids") or []
                    )
            _write_line(buckets[item["review_priority"]][0], item)
            counts["subjects"][item["subject_type"]] += 1
            counts["priorities"][item["review_priority"]] += 1
            counts["strata"][item["review_stratum"]] += 1
            counts["selection_reasons"][item["selection_reason"] or "UNMAPPED"] += 1
            if pilot_per_stratum:
                score = hashlib.sha256(item["review_item_id"].encode()).hexdigest()
                reservoir = pilot[item["review_stratum"]]
                reservoir.append((score, item))
                reservoir.sort(key=lambda pair: pair[0])
                del reservoir[pilot_per_stratum:]

        actions = _json_lines(actions_path, "action candidate")
        targets = _json_lines(targets_path, "action target candidate")
        action_count = 0
        for action_count, (action, target) in enumerate(zip(actions, targets, strict=True), 1):
            if action.get("action_candidate_id") != target.get("action_candidate_id"):
                raise AdjudicationError(f"action target order mismatch at row {action_count}")
            add(_review_item(action, target, documents, external_ids, reasons))
        if scope_documents is not None:
            anchor_documents = {
                key: document
                for key, document in documents.items()
                if scope_documents.get(key, {}).get("processing_required") is not False
                or key in retained_action_documents
            }
            relative_anchor_evidence = _relative_anchor_evidence(
                catalog, manifest_path, catalog_sha256, anchor_documents
            )
        for candidate in _json_lines(effectivity_path, "effectivity candidate"):
            # Quyết định bỏ xử lý được ghi trên candidate gốc, trước bổ sung anchor.
            original = _review_item(candidate, None, documents, external_ids, reasons)
            if (
                scope_documents is not None
                and not domain_processing_required(original, scope_documents)
                and candidate.get("asserting_document_id") not in retained_action_documents
            ):
                add(original)
                continue
            candidate_for_review = dict(candidate)
            asserting_doc_id = candidate.get("asserting_document_id")
            asserting_doc = (
                documents.get(asserting_doc_id) if isinstance(asserting_doc_id, str) else None
            )
            document_number = asserting_doc.get("number") if asserting_doc else None
            anchor_raw = str(
                candidate.get("relative_anchor_raw") or candidate.get("date_raw") or ""
            )
            anchor_kind = (
                "OFFICIAL_PUBLICATION_ANCHOR"
                if "công báo" in anchor_raw.casefold()
                else "SIGNED_ISSUE_ANCHOR"
                if re.search(r"k[ýí]|ban\s+hành|thông\s+qua", anchor_raw, re.IGNORECASE)
                else None
            )
            if isinstance(document_number, str) and anchor_kind is not None:
                anchor_evidence = relative_anchor_evidence.get(
                    (document_number.upper(), anchor_kind), {}
                )
                if anchor_evidence:
                    candidate_for_review.update(anchor_evidence)
                    candidate_for_review["relative_anchor_raw"] = anchor_raw
                    if anchor_kind == "SIGNED_ISSUE_ANCHOR":
                        candidate_for_review["date_normalized_candidate"] = None
                        candidate_for_review["date_resolution_status"] = (
                            "RELATIVE_OFFSET_UNRESOLVED"
                            if candidate_for_review.get("relative_offset_days") is not None
                            else "RELATIVE_DATE_UNRESOLVED"
                        )
                        candidate_for_review["date_resolution_basis"] = None
                        candidate_for_review.setdefault("relative_offset_days", 0)
                elif candidate.get("date_resolution_status") == "RELATIVE_DATE_UNRESOLVED":
                    candidate_for_review.setdefault("relative_anchor_raw", anchor_raw)
                    candidate_for_review.setdefault("relative_offset_days", 0)
            add(_review_item(candidate_for_review, None, documents, external_ids, reasons))

        for file, _ in buckets.values():
            file.flush()
            os.fsync(file.fileno())
            file.close()
        if scope_documents is not None:
            buckets["DOMAIN_EXCLUSIONS"][1].replace(
                output_dir / "domain_processing_exclusions.jsonl"
            )
        queue_path = output_dir / "priority_review_queue.jsonl"
        with tempfile.NamedTemporaryFile("wb", dir=output_dir, delete=False) as queue:
            queue_temporary = Path(queue.name)
            for priority in ("P0", "P1", "P2", "P3", "P4"):
                with buckets[priority][1].open("rb") as bucket:
                    shutil.copyfileobj(bucket, queue)
            queue.flush()
            os.fsync(queue.fileno())
        queue_temporary.replace(queue_path)
    finally:
        for file, path in buckets.values():
            if not file.closed:
                file.close()
            path.unlink(missing_ok=True)

    pilot_rows = [
        item
        for stratum in sorted(pilot)
        for _, item in sorted(pilot[stratum], key=lambda pair: pair[0])
    ]
    pilot_path = output_dir / "pilot_review_sample.jsonl"
    _atomic_jsonl(pilot_path, pilot_rows)
    review_csv_path = output_dir / "pilot_review.csv"
    _atomic_review_csv(review_csv_path, pilot_rows)
    template_path = output_dir / "adjudication_template.jsonl"
    _atomic_jsonl(
        template_path,
        (
            {
                "adjudication_id": _stable_id(
                    "adjudication", item["subject_type"], item["subject_id"]
                ),
                "review_item_id": item["review_item_id"],
                "subject_type": item["subject_type"],
                "subject_id": item["subject_id"],
                "assertion_ids": [item["subject_id"]],
                "candidate_sha256": item["candidate_sha256"],
                "decision": None,
                "legal_basis": None,
                "reviewer": None,
                "decided_at": None,
                "notes": None,
                "review_status": "PENDING",
            }
            for item in pilot_rows
        ),
    )
    run = {
        "schema_version": 2 if scope_documents is not None else 1,
        "adjudication_queue_run_id": str(uuid.uuid4()),
        "snapshot_cutoff": catalog["snapshot_cutoff"],
        "catalog_path": Path(catalog_path).as_posix(),
        "catalog_sha256": catalog_sha256,
        "scope_config_sha256": catalog["catalog_lineage"]["scope_config_sha256"],
        "structure_dir": legal_run.get("structure_dir"),
        "structure_candidates_sha256": legal_run.get("input_structure_candidates_sha256"),
        "inputs": {
            "identity_documents_sha256": identity_run["output_sha256"][documents_path.name],
            "action_candidates_sha256": legal_run["output_sha256"][actions_path.name],
            "effectivity_candidates_sha256": legal_run["output_sha256"][effectivity_path.name],
            "action_targets_sha256": targets_run["output_sha256"][targets_path.name],
        },
        "input_paths": {
            "identity_documents_sha256": str(documents_path.resolve()),
            "action_candidates_sha256": str(actions_path.resolve()),
            "effectivity_candidates_sha256": str(effectivity_path.resolve()),
            "action_targets_sha256": str(targets_path.resolve()),
        },
        "pilot_per_stratum": pilot_per_stratum,
        "counts": {name: dict(sorted(values.items())) for name, values in counts.items()}
        | {"pilot_items": len(pilot_rows)},
        "started_at": started_at,
        "ended_at": _utc_now(),
        "status": "SUCCEEDED",
        "output_sha256": {
            path.name: _sha256(path)
            for path in (queue_path, pilot_path, review_csv_path, template_path)
        },
    }
    if provision_scope_dir is not None:
        scope_path = Path(provision_scope_dir) / "run.json"
        run["provision_scope_dir"] = str(Path(provision_scope_dir).resolve())
        run["domain_processing_code_sha256"] = _sha256(Path(__file__))
        run["inputs"]["provision_scope_run_sha256"] = _sha256(scope_path)
        run["input_paths"]["provision_scope_run_sha256"] = str(scope_path.resolve())
        name = "domain_processing_exclusions.jsonl"
        run["output_sha256"][name] = _sha256(output_dir / name)
    _atomic_json(output_dir / "run.json", run)
    return run


def _nonempty(value: object) -> bool:
    return bool(value.strip()) if isinstance(value, str) else bool(value)


def _aware_iso8601(value: object) -> bool:
    if not isinstance(value, str):
        return False
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return False
    return parsed.tzinfo is not None and parsed.utcoffset() is not None


def _resolve_relative_effectivity(candidate: dict) -> tuple[str | None, str | None, str | None]:
    status = candidate.get("date_resolution_status")
    if candidate.get("relative_anchor_artifact_locator") == "$.data.issueDate":
        return None, status, candidate.get("date_resolution_basis")
    if status not in {
        "RELATIVE_OFFSET_PUBLICATION_DATE_UNRESOLVED",
        "RELATIVE_OFFSET_UNRESOLVED",
        "RELATIVE_DATE_UNRESOLVED",
    }:
        return (
            candidate.get("date_normalized_candidate"),
            status,
            candidate.get("date_resolution_basis"),
        )
    anchor_date = candidate.get("relative_anchor_date_candidate")
    offset = 0 if status == "RELATIVE_DATE_UNRESOLVED" else candidate.get("relative_offset_days")
    evidence_fields = (
        "relative_anchor_assertion_id",
        "relative_anchor_artifact_id",
        "relative_anchor_artifact_locator",
        "relative_anchor_source_content_sha256",
        "relative_anchor_source_span_text",
    )
    if (
        not isinstance(anchor_date, str)
        or not all(_nonempty(candidate.get(field)) for field in evidence_fields)
        or not isinstance(candidate.get("relative_anchor_source_span_start"), int)
        or not isinstance(candidate.get("relative_anchor_source_span_end"), int)
        or candidate["relative_anchor_source_span_start"] < 0
        or candidate["relative_anchor_source_span_end"]
        < candidate["relative_anchor_source_span_start"]
        or not re.fullmatch(
            r"[0-9a-f]{64}", str(candidate.get("relative_anchor_source_content_sha256"))
        )
    ):
        return None, status, candidate.get("date_resolution_basis")
    if not isinstance(offset, int) or offset < 0:
        return None, status, candidate.get("date_resolution_basis")
    try:
        normalized = (date.fromisoformat(anchor_date) + timedelta(days=offset)).isoformat()
    except ValueError:
        return None, status, candidate.get("date_resolution_basis")
    resolved = (
        (
            "DATE_RESOLVED_FROM_OFFICIAL_PUBLICATION_ANCHOR",
            "OFFICIAL_PUBLICATION_ANCHOR",
        )
        if status == "RELATIVE_OFFSET_PUBLICATION_DATE_UNRESOLVED"
        else (
            "DATE_RESOLVED_FROM_SIGNED_ISSUE_ANCHOR",
            "SIGNED_ISSUE_ANCHOR",
        )
    )
    existing = candidate.get("date_normalized_candidate")
    return existing or normalized, resolved[0], resolved[1]


def _official_source_evidence(item: dict) -> bool:
    asserting = item.get("asserting_document")
    try:
        url = (
            urlsplit(str((asserting or {}).get("official_source_url") or ""))
            if isinstance(asserting, dict)
            else None
        )
    except ValueError:
        return False
    start = item.get("source_span_start")
    end = item.get("source_span_end")
    return bool(
        isinstance(asserting, dict)
        and url is not None
        and url.scheme in {"http", "https"}
        and url.hostname
        and _nonempty(asserting.get("official_source_url"))
        and _nonempty(item.get("artifact_id"))
        and _nonempty(item.get("artifact_locator"))
        and isinstance(item.get("source_content_sha256"), str)
        and re.fullmatch(r"[0-9a-f]{64}", item["source_content_sha256"])
        and isinstance(start, int)
        and isinstance(end, int)
        and 0 <= start < end
        and _nonempty(item.get("source_span_text"))
    )


def _official_metadata_issue_date_evidence(item: dict) -> bool:
    """Cho phép dùng ngày ban hành metadata chính thức với provenance đầy đủ."""

    asserting = item.get("asserting_document")
    if not isinstance(asserting, dict):
        return False
    try:
        hostname = urlsplit(str(asserting.get("official_source_url") or "")).hostname
    except ValueError:
        return False
    return bool(
        _official_source_evidence(item)
        and hostname in {"vbpl.vn", "vbpl-bientap-gateway.moj.gov.vn", "congbao.chinhphu.vn"}
        and item.get("date_resolution_status") == "DATE_RESOLVED_FROM_ISSUE_DATE"
        and item.get("date_resolution_basis") == "ASSERTING_DOCUMENT_ISSUE_DATE"
        and isinstance(asserting.get("issue_date"), str)
        and asserting["issue_date"] == item.get("date_normalized_candidate")
    )


def _clear_false_positive(item: dict) -> str | None:
    title = str(item.get("asserting_document", {}).get("title") or "")
    context = str(item.get("source_context") or "")
    headings = " ".join(
        str(ancestor.get("heading_text") or "")
        for ancestor in (item.get("ancestor_context") or [])
        if isinstance(ancestor, dict)
    )
    if _NON_OPERATIVE_POLICY_TITLE.search(title):
        return "REJECT_NON_OPERATIVE_POLICY_DOCUMENT"
    if _NON_LEGISLATIVE_ACTION_CONTEXT.search(context):
        return "REJECT_OPERATIONAL_OR_POLICY_LANGUAGE"
    if _META_ACTION_CONTEXT.search(context) or _META_ACTION_HEADING.search(headings):
        return "REJECT_META_RULE_NOT_EXECUTED_ACTION"
    if _LEAD_IN_HEADER_CONTEXT.search(context):
        return "REJECT_LEAD_IN_HEADER"
    if _GENERIC_CONFLICT_REPEAL_CONTEXT.search(context) and not item.get(
        "candidate_target_documents"
    ):
        return "REJECT_GENERIC_CONFLICT_REPEAL"
    if _OPERATIONAL_TEMPLATE_OR_CV_CONTEXT.search(context):
        return "REJECT_OPERATIONAL_TEMPLATE_OR_INTERNAL_DISPATCH"
    return None


def _non_document_effectivity_context(item: dict) -> bool:
    context = str(item.get("source_context") or "")
    return bool(
        re.search(
            r"\bQuyết\s+định\s+của\s+Toà\s+án\b|\bCác\s+chế\s+độ\s+quy\s+định\s+tại\s+Điều\b",
            context,
            re.IGNORECASE,
        )
    )


def _effectivity_subject_type_mismatch(item: dict) -> bool:
    match = _ASSERTING_EFFECTIVITY_TYPE.search(str(item.get("source_context") or ""))
    actual = str(item.get("asserting_document", {}).get("document_type") or "").casefold()
    if match is None or not actual:
        return False
    subject = " ".join(match.group(1).casefold().split())
    subject = re.sub(r"^thông\s*t[ưừự]", "thông tư", subject)
    subject = re.sub(r"^bộ\s*luật", "bộ luật", subject)
    subject = re.sub(r"^nghị\s*định", "nghị định", subject)
    subject = re.sub(r"^quyết\s*định", "quyết định", subject)
    base_subject = subject.removesuffix(" liên tịch")
    return not actual.startswith(subject) and not (
        subject.endswith(" liên tịch") and actual.startswith(base_subject)
    )


def _embedded_effectivity_context(item: dict) -> bool:
    if any(
        isinstance(ancestor, dict) and ancestor.get("node_type") == "APPENDIX"
        for ancestor in (item.get("ancestor_context") or [])
    ):
        return True
    heading = str(item.get("asserting_heading_text") or "")
    context = str(item.get("source_context") or "")
    has_direct_doc_effectivity = bool(
        re.search(
            r"\b(?:(?:Nghị\s+định|Quyết\s+định|Thông\s+tư|Luật|Bộ\s+luật|Văn\s+bản)\s+này)\s+có\s+hiệu\s+lực\b",
            heading,
            re.IGNORECASE,
        )
    )
    # Mốc hiệu lực trực tiếp của chính văn bản khẳng định xuất hiện trong context (ví dụ QĐ 38/2019 Điều 2 dính vào Khoản 10)
    has_direct_doc_effectivity_in_context = bool(
        re.search(
            r"\b(?:(?:Nghị\s+định|Quyết\s+định|Thông\s+tư|Luật|Bộ\s+luật|Văn\s+bản)\s+này)\s+có\s+hiệu\s+lực\b",
            context,
            re.IGNORECASE,
        )
    )
    if (
        item.get("asserting_node_type") == "ARTICLE"
        and not has_direct_doc_effectivity
        and re.search(
            r"\b(?:sửa\s+đổi|bổ\s+sung|thay\s+thế|bãi\s+bỏ|đính\s+chính)\b",
            heading,
            re.IGNORECASE,
        )
    ):
        return True
    if re.search(r"\bVăn\s+bản\s+này\s+có\s+hiệu\s+lực", context, re.IGNORECASE) and any(
        isinstance(ancestor, dict) and ancestor.get("node_type") == "APPENDIX"
        for ancestor in (item.get("ancestor_context") or [])
    ):
        return True
    if (
        item.get("asserting_node_type") in {"CLAUSE", "POINT"}
        and re.search(
            r"\b(?:sửa\s+đổi|bổ\s+sung|thay\s+thế|bãi\s+bỏ|đính\s+chính)\b",
            heading,
            re.IGNORECASE,
        )
        and re.search(r"\bnhư\s+sau\b", heading, re.IGNORECASE)
    ):
        starts_execution_section = re.search(
            r"\b(?:HIỆU\s+LỰC|ĐIỀU\s+KHOẢN)\s+THI\s+HÀNH\b",
            context,
        )
        closed_replacement = re.search(
            r"\bnhư\s+sau\s*:\s*[\"“].*[\"”]\.?\s*$",
            heading,
            re.IGNORECASE,
        )
        if (
            not starts_execution_section
            and not closed_replacement
            and not has_direct_doc_effectivity_in_context
        ):
            return True
    title = str(item.get("asserting_document", {}).get("title") or "")
    expression = str(item.get("expression_raw") or "")
    prefix = context.partition(expression)[0] if expression else context
    return bool(
        re.search(r"\bđính\s+chính\b", title, re.IGNORECASE)
        and re.search(
            r"(?:Đã\s+in|Nay\s+sửa|sửa\s+lại|quy\s+định\s+như\s+sau)",
            prefix,
            re.IGNORECASE,
        )
    )


def _target_chain_complete(item: dict) -> bool:
    status = item.get("target_resolution_status")
    targets = item.get("candidate_target_documents")
    target_ids = item.get("candidate_target_document_ids")
    if not isinstance(targets, list) or not isinstance(target_ids, list):
        return False
    if len(targets) != len(target_ids) or not targets:
        return False
    if any(
        not isinstance(target, dict)
        or target.get("document_id") not in target_ids
        or target.get("identity_status") not in _SAFE_IDENTITIES
        or not _nonempty(target.get("official_source_url"))
        for target in targets
    ):
        return False
    if status == "CANDIDATE_UNIQUE_OFFICIAL_MODIFICATION_RELATION":
        return (
            len(targets) == 1
            and item.get("target_resolution_basis") == "VBPL_REFERENCE_TYPE_10_UNIQUE_TARGET"
            and bool(item.get("relation_assertion_ids"))
        )
    matches = item.get("number_matches")
    basis = item.get("target_resolution_basis")
    if basis == "SOURCE_PREAMBLE_NAMED_TARGET":
        evidence = item.get("target_resolution_evidence")
        if not isinstance(evidence, dict) or len(targets) != 1:
            return False
        target = targets[0]
        return (
            status == "CANDIDATE_UNIQUE_NAMED_SOURCE"
            and evidence.get("kind") == basis
            and evidence.get("source_document_id") == item.get("asserting_document_id")
            and evidence.get("target_document_id") == target.get("document_id")
            and evidence.get("target_name") == _document_name(target)
            and evidence.get("target_number") == target.get("number")
            and evidence.get("target_issue_date") == target.get("issue_date")
            and evidence.get("binding_basis")
            in {"EXACT_NAME_AND_SOURCE_NUMBER", "EXACT_NAME_AND_SOURCE_ISSUE_DATE"}
            and _nonempty(evidence.get("artifact_locator"))
            and _nonempty(evidence.get("text"))
        )
    if basis == "ASSERTING_DOCUMENT_TITLE_EXACT_NUMBER":
        evidence = item.get("target_resolution_evidence")
        asserting = item.get("asserting_document")
        if not isinstance(evidence, dict) or not isinstance(asserting, dict):
            return False
        if (
            evidence.get("kind") != "ASSERTING_DOCUMENT_TITLE"
            or evidence.get("document_id") != asserting.get("document_id")
            or evidence.get("artifact_id") != item.get("artifact_id")
            or not _nonempty(evidence.get("artifact_locator"))
            or not _nonempty(evidence.get("text"))
        ):
            return False
        target_numbers = {
            " ".join(str(target.get("number") or "").split()).casefold()
            for target in targets
            if isinstance(target, dict)
        }
        evidence_numbers = {
            str(
                match.get("canonical_number_normalized") or match.get("number_normalized")
            ).casefold()
            for match in evidence.get("number_matches", [])
            if isinstance(match, dict)
        }
        evidence_text = str(evidence.get("normalized_text") or evidence.get("text"))
        if not evidence_numbers.intersection(target_numbers) and not any(
            number and number in evidence_text.casefold() for number in target_numbers
        ):
            return False
    elif basis not in {
        "SOURCE_OR_ANCESTOR_EXACT_NUMBER",
        "OFFICIAL_SOURCE_NUMBER_TYPO_CORRECTION",
    }:
        return False
    if not isinstance(matches, list):
        return False
    snapshot_matches = [
        match
        for match in matches
        if isinstance(match, dict) and match.get("match_status") != "NO_SNAPSHOT_DOCUMENT_NUMBER"
    ]
    if status == "CANDIDATE_UNIQUE_EXACT_NUMBER":
        return len(targets) == len(snapshot_matches) == 1
    return (
        status == "CANDIDATE_MULTIPLE_UNIQUE_EXACT_NUMBERS"
        and len(snapshot_matches) > 1
        and len(targets) == len(snapshot_matches)
    )


def _relative_effectivity_evidence_error(item: dict) -> str | None:
    if item.get("relative_anchor_artifact_locator") == "$.data.issueDate":
        return "metadata issueDate is not an independent or signed source anchor"
    status = item.get("date_resolution_status")
    if status not in {
        "DATE_RESOLVED_FROM_OFFICIAL_PUBLICATION_ANCHOR",
        "DATE_RESOLVED_FROM_SIGNED_ISSUE_ANCHOR",
    }:
        return None
    expected_basis = (
        "OFFICIAL_PUBLICATION_ANCHOR"
        if status == "DATE_RESOLVED_FROM_OFFICIAL_PUBLICATION_ANCHOR"
        else "SIGNED_ISSUE_ANCHOR"
    )
    if item.get("date_resolution_basis") != expected_basis:
        return "relative effectivity resolution basis is inconsistent"
    required = (
        "relative_anchor_assertion_id",
        "relative_anchor_artifact_id",
        "relative_anchor_artifact_locator",
        "relative_anchor_source_content_sha256",
        "relative_anchor_source_span_text",
    )
    if not all(_nonempty(item.get(field)) for field in required):
        return "relative anchor evidence is incomplete"
    start = item.get("relative_anchor_source_span_start")
    end = item.get("relative_anchor_source_span_end")
    if not isinstance(start, int) or not isinstance(end, int) or not 0 <= start <= end:
        return "relative anchor span is invalid"
    if not re.fullmatch(r"[0-9a-f]{64}", str(item.get("relative_anchor_source_content_sha256"))):
        return "relative anchor content hash is invalid"
    raw_anchor = str(item.get("relative_anchor_raw") or item.get("date_raw") or "").casefold()
    expected_anchor = "đăng công báo" if "PUBLICATION" in status else "ký"
    if expected_anchor not in raw_anchor and (
        "PUBLICATION" in status or not re.search(r"ban\s+hành|thông\s+qua", raw_anchor)
    ):
        return "relative anchor kind is inconsistent"
    offset = item.get("relative_offset_days") or 0
    try:
        expected_date = (
            date.fromisoformat(str(item["relative_anchor_date_candidate"])) + timedelta(days=offset)
        ).isoformat()
        date.fromisoformat(str(item["date_normalized_candidate"]))
    except (KeyError, TypeError, ValueError):
        return "relative anchor date is invalid"
    if expected_date != item.get("date_normalized_candidate"):
        return "CONFLICT_RELATIVE_EFFECTIVITY_DATE"
    asserted_date = (item.get("asserting_document") or {}).get("effective_from_asserted")
    if _nonempty(asserted_date) and asserted_date != expected_date:
        return "CONFLICT_RELATIVE_EFFECTIVITY_DATE"
    return None


def _relative_effectivity_conflict(item: dict) -> bool:
    return _relative_effectivity_evidence_error(item) == "CONFLICT_RELATIVE_EFFECTIVITY_DATE"


def _review_evidence(item: dict) -> dict:
    asserting = item.get("asserting_document", {})
    evidence = {
        "asserting_source_url": asserting.get("official_source_url"),
        "artifact_id": item.get("artifact_id"),
        "artifact_locator": item.get("artifact_locator"),
        "source_content_sha256": item.get("source_content_sha256"),
        "source_span_start": item.get("source_span_start"),
        "source_span_end": item.get("source_span_end"),
        "source_span_text": item.get("source_span_text"),
        "source_span_segments": item.get("source_span_segments"),
        "source_context_segments": item.get("source_context_segments"),
        "structure_issues": item.get("structure_issues"),
        "catalog_selection_reason": item.get("selection_reason"),
        "catalog_selection_basis": item.get("selection_basis"),
    }
    if item.get("subject_type") == "LEGISLATIVE_ACTION_CANDIDATE":
        evidence |= {
            "target_resolution_status": item.get("target_resolution_status"),
            "target_resolution_basis": item.get("target_resolution_basis"),
            "target_source_urls": [
                target.get("official_source_url")
                for target in (item.get("candidate_target_documents") or [])
                if isinstance(target, dict)
            ],
            "relation_assertion_ids": item.get("relation_assertion_ids", []),
            "target_resolution_evidence": item.get("target_resolution_evidence"),
        }
    else:
        evidence |= {
            "date_normalized": item.get("date_normalized_candidate"),
            "effective_from_asserted": asserting.get("effective_from_asserted"),
            "date_resolution_status": item.get("date_resolution_status"),
            "date_resolution_basis": item.get("date_resolution_basis"),
            "relative_offset_days": item.get("relative_offset_days"),
            "relative_anchor_raw": item.get("relative_anchor_raw"),
            "relative_anchor_date_candidate": item.get("relative_anchor_date_candidate"),
            "relative_anchor_assertion_id": item.get("relative_anchor_assertion_id"),
            "relative_anchor_artifact_id": item.get("relative_anchor_artifact_id"),
            "relative_anchor_artifact_locator": item.get("relative_anchor_artifact_locator"),
            "relative_anchor_source_content_sha256": item.get(
                "relative_anchor_source_content_sha256"
            ),
            "relative_anchor_source_span_start": item.get("relative_anchor_source_span_start"),
            "relative_anchor_source_span_end": item.get("relative_anchor_source_span_end"),
            "relative_anchor_source_span_text": item.get("relative_anchor_source_span_text"),
            "effectivity_subject_scope": item.get("effectivity_subject_scope"),
            "effectivity_subject_raw": item.get("effectivity_subject_raw"),
            "effectivity_subject_kind": item.get("effectivity_subject_kind"),
        }
    return evidence


def _verified_evidence_error(item: dict) -> str | None:
    subject_type = item.get("subject_type")
    if item.get("structure_issues"):
        return "source structure is unresolved"
    if item.get("identity_status") not in _SAFE_IDENTITIES:
        return "document identity is not safe"
    if not _official_source_evidence(item):
        return "official source span is incomplete"
    if subject_type == "LEGISLATIVE_ACTION_CANDIDATE":
        if _clear_false_positive(item):
            return "source context is not an executed legislative action"
        if item.get("target_resolution_basis") not in {
            "SOURCE_PREAMBLE_NAMED_TARGET",
            "SOURCE_OR_ANCESTOR_EXACT_NUMBER",
            "ASSERTING_DOCUMENT_TITLE_EXACT_NUMBER",
            "OFFICIAL_SOURCE_NUMBER_TYPO_CORRECTION",
        }:
            return "target is not named by an exact number in the source span or ancestor"
        if item.get("target_resolution_status") not in {
            "CANDIDATE_UNIQUE_NAMED_SOURCE",
            "CANDIDATE_UNIQUE_EXACT_NUMBER",
            "CANDIDATE_MULTIPLE_UNIQUE_EXACT_NUMBERS",
        }:
            return "action target is not directly resolved"
        if not _target_chain_complete(item):
            return "official target chain is incomplete"
        return None
    if subject_type == "EFFECTIVITY_CANDIDATE":
        if _embedded_effectivity_context(item) or _effectivity_subject_type_mismatch(item):
            return "effectivity expression belongs to embedded or mismatched content"
        if item.get("effectivity_subject_scope") != "ASSERTING_DOCUMENT":
            return "effectivity subject is not the asserting document"
        if item.get("effectivity_subject_kind") != "DOCUMENT":
            return "effectivity subject is not document-level"
        if item.get(
            "date_resolution_status"
        ) not in _DIRECT_EFFECTIVITY_DATES and not _official_metadata_issue_date_evidence(item):
            return "effectivity date is not directly present in official source context"
        if not _nonempty(item.get("date_normalized_candidate")):
            return "effectivity date is unresolved"
        if (reason := _relative_effectivity_evidence_error(item)) is not None:
            return reason
        return None
    return "unsupported review subject"


def _rule_assisted_decision(item: dict, reviewer: str, decided_at: str) -> dict:
    subject_type = item.get("subject_type")
    subject_id = item.get("subject_id")
    rule = None
    if item.get("structure_issues") and subject_type in {
        "LEGISLATIVE_ACTION_CANDIDATE",
        "EFFECTIVITY_CANDIDATE",
    }:
        verdict = "NEEDS_SOURCE"
        rule = "NEEDS_SOURCE_STRUCTURE_UNRESOLVED"
        legal_basis = "CORPUS_PROTOCOL_SOURCE_REQUIRED"
        notes = "Cấu trúc hoặc phạm vi đoạn nguồn còn mơ hồ; chưa dùng để xác minh pháp lý."
    elif subject_type == "LEGISLATIVE_ACTION_CANDIDATE":
        rule = _clear_false_positive(item)
        targets = item.get("candidate_target_documents", [])
        if rule:
            verdict = "REJECTED"
            legal_basis = "REVIEW_PROTOCOL_2025_NON_EXECUTED_ACTION"
            notes = "Ngôn ngữ chính sách, nghiệp vụ hoặc quy tắc về cách xử lý; không phải hành vi sửa VBQPPL đang được thực hiện."
        elif item.get("identity_status") not in _SAFE_IDENTITIES or any(
            not isinstance(target, dict) or target.get("identity_status") not in _SAFE_IDENTITIES
            for target in targets
        ):
            verdict = "CONFLICT"
            rule = "CONFLICT_DOCUMENT_IDENTITY"
            legal_basis = "CORPUS_PROTOCOL_IDENTITY_CONFLICT"
            notes = "Định danh văn bản khẳng định hoặc văn bản đích chưa được hòa giải."
        elif item.get("target_resolution_status") == "AMBIGUOUS_EXACT_NUMBER":
            verdict = "CONFLICT"
            rule = "CONFLICT_AMBIGUOUS_EXACT_NUMBER"
            legal_basis = "CORPUS_PROTOCOL_AMBIGUOUS_TARGET"
            notes = "Số hiệu khớp nhiều định danh và chưa thể chọn đích duy nhất."
        elif item.get("target_resolution_basis") == "VBPL_REFERENCE_TYPE_10_UNIQUE_TARGET":
            verdict = "NEEDS_SOURCE"
            rule = "NEEDS_SOURCE_RELATION_ONLY_TARGET"
            legal_basis = "CORPUS_PROTOCOL_DIRECT_TARGET_SOURCE_REQUIRED"
            notes = "Quan hệ metadata chỉ đề xuất đích; cần số hiệu hoặc span nguồn trực tiếp để xác minh."
        elif (
            item.get("target_resolution_status") in _STRONG_ACTION_TARGETS
            and _verified_evidence_error(item) is None
        ):
            verdict = "VERIFIED"
            rule = "VERIFY_DIRECT_ACTION_OFFICIAL_CHAIN"
            legal_basis = "REVIEW_PROTOCOL_2025_DIRECT_ACTION_AND_TARGET"
            notes = "Có span nguồn chính thức và chuỗi đích chính thức, định danh an toàn."
        else:
            verdict = "NEEDS_SOURCE"
            rule = "NEEDS_SOURCE_ACTION_TARGET"
            legal_basis = "CORPUS_PROTOCOL_SOURCE_REQUIRED"
            notes = "Chưa đủ nguồn chính thức hoặc chuỗi đích để xác minh hành vi."
    elif subject_type == "EFFECTIVITY_CANDIDATE":
        if item.get("identity_status") not in _SAFE_IDENTITIES:
            verdict = "CONFLICT"
            rule = "CONFLICT_DOCUMENT_IDENTITY"
            legal_basis = "CORPUS_PROTOCOL_IDENTITY_CONFLICT"
            notes = "Định danh văn bản chứa mốc hiệu lực chưa được hòa giải."
        elif _embedded_effectivity_context(item):
            verdict = "REJECTED"
            rule = "REJECT_EMBEDDED_EFFECTIVITY_CONTEXT"
            legal_basis = "REVIEW_PROTOCOL_2025_ASSERTING_DOCUMENT_SCOPE"
            notes = "Mốc hiệu lực thuộc nội dung đính chính hoặc biểu mẫu nhúng, không phải hiệu lực của văn bản khẳng định."
        elif _effectivity_subject_type_mismatch(item) or _non_document_effectivity_context(item):
            verdict = "REJECTED"
            rule = "REJECT_EMBEDDED_EFFECTIVITY_SUBJECT_TYPE_MISMATCH"
            legal_basis = "REVIEW_PROTOCOL_2025_ASSERTING_DOCUMENT_SCOPE"
            notes = "Chủ thể hiệu lực nêu trong span khác loại văn bản nguồn hoặc chỉ áp dụng cục bộ phán quyết/chế độ; không phải hiệu lực của văn bản khẳng định."
        elif _relative_effectivity_conflict(item):
            verdict = "CONFLICT"
            rule = "CONFLICT_RELATIVE_EFFECTIVITY_DATE"
            legal_basis = "CORPUS_PROTOCOL_EFFECTIVITY_DATE_CONFLICT"
            notes = "Ngày hiệu lực không khớp với ngày neo cộng offset trong source evidence."
        elif _official_metadata_issue_date_evidence(item):
            verdict = "VERIFIED"
            rule = "VERIFY_OFFICIAL_METADATA_ISSUE_DATE"
            legal_basis = "REVIEW_PROTOCOL_2025_OFFICIAL_METADATA_DATE"
            notes = "Ngày ban hành lấy từ metadata chính thức, có artifact và source span; giữ ngoài normative gold để đối soát pháp lý riêng."
        elif item.get("date_resolution_status") == "DATE_RESOLVED_FROM_ISSUE_DATE":
            verdict = "NEEDS_SOURCE"
            rule = "NEEDS_SOURCE_ISSUE_DATE_CORROBORATION"
            legal_basis = "CORPUS_PROTOCOL_ISSUE_DATE_SOURCE_REQUIRED"
            notes = "Ngày hiệu lực được suy từ metadata ngày ban hành; cần ngày ban hành trong văn bản ký hoặc nguồn độc lập."
        elif (
            _verified_evidence_error(item) is None
            and _nonempty(item.get("asserting_document", {}).get("effective_from_asserted"))
            and item["date_normalized_candidate"]
            != item["asserting_document"]["effective_from_asserted"]
        ):
            verdict = "VERIFIED"
            rule = "VERIFY_DIRECT_EFFECTIVITY_SOURCE_OVERRIDES_METADATA"
            legal_basis = "REVIEW_PROTOCOL_2025_DIRECT_NORMATIVE_TEXT_PRIORITY"
            notes = "Xác minh mốc trong toàn văn chính thức; metadata khác biệt chỉ được giữ làm assertion cần hòa giải, không được ghi đè span nguồn."
        elif _verified_evidence_error(item) is None:
            verdict = "VERIFIED"
            rule = "VERIFY_ASSERTING_DOCUMENT_EFFECTIVITY_DATE"
            legal_basis = "REVIEW_PROTOCOL_2025_EFFECTIVITY_SOURCE_DATE"
            notes = "Mốc hiệu lực của chính văn bản được đọc từ span nguồn chính thức và đã chuẩn hóa ngày."
        else:
            verdict = "NEEDS_SOURCE"
            rule = "NEEDS_SOURCE_EFFECTIVITY_SUBJECT_OR_DATE"
            legal_basis = "CORPUS_PROTOCOL_SOURCE_REQUIRED"
            notes = "Chủ thể hiệu lực hoặc ngày hiệu lực chưa đủ điều kiện xác minh."
    else:
        raise AdjudicationError(f"unsupported review subject_type: {subject_type!r}")
    return {
        "adjudication_id": _stable_id("adjudication", subject_type, subject_id),
        "review_item_id": item["review_item_id"],
        "subject_type": subject_type,
        "subject_id": subject_id,
        "assertion_ids": [subject_id],
        "candidate_sha256": item["candidate_sha256"],
        "decision": verdict,
        "legal_basis": legal_basis,
        "reviewer": reviewer,
        "decided_at": decided_at,
        "review_rule": rule,
        "review_evidence": _review_evidence(item),
        "notes": notes,
        "selection_basis": item.get("selection_basis"),
    }


def verify_domain_processing_partition(
    directory: Path,
    run: dict,
    *,
    provision_scope_producer_code_path: str | Path | None = None,
    queue_producer_code_path: str | Path | None = None,
) -> dict[str, str]:
    """Đối chiếu đầy đủ candidate với queue/ledger; loại sai domain là lỗi gate."""
    scope_dir = run.get("provision_scope_dir")
    if run.get("schema_version") != 2 or not isinstance(scope_dir, str):
        raise AdjudicationError("early domain queue receipt is incomplete")
    if run.get("domain_processing_code_sha256") != _sha256(Path(__file__)):
        import ast

        if queue_producer_code_path is None or _sha256(Path(queue_producer_code_path)) != run.get(
            "domain_processing_code_sha256"
        ):
            raise AdjudicationError("early domain queue code checksum mismatch")
        # Queue cũ giữ nguyên schema; nhánh liệt kê mới chỉ thêm trường khi có chứng cứ liệt kê.
        trees = [ast.parse(Path(path).read_text()) for path in (queue_producer_code_path, __file__)]
        list_fields = {
            "document_list_operation",
            "source_list_item_node_candidate_id",
            "source_list_item_locator",
        }
        optional_guard = ast.parse(
            'name not in ("document_list_operation", "source_list_item_node_candidate_id", '
            '"source_list_item_locator") or candidate.get("document_list_operation") is True',
            mode="eval",
        ).body
        for tree in trees:
            for node in tree.body:
                if isinstance(node, ast.FunctionDef) and node.name == "_source_fields":
                    for child in ast.walk(node):
                        if (
                            isinstance(child, ast.Assign)
                            and any(
                                isinstance(target, ast.Name) and target.id == "names"
                                for target in child.targets
                            )
                            and isinstance(child.value, ast.Tuple)
                        ):
                            child.value.elts = [
                                part
                                for part in child.value.elts
                                if not isinstance(part, ast.Constant)
                                or part.value not in list_fields
                            ]
                        if isinstance(child, ast.DictComp) and child.generators[0].ifs:
                            if len(child.generators[0].ifs) != 1 or ast.dump(
                                child.generators[0].ifs[0], include_attributes=False
                            ) != ast.dump(optional_guard, include_attributes=False):
                                raise AdjudicationError("early domain queue source schema mismatch")
                            child.generators[0].ifs = []
            tree.body = [
                node
                for node in tree.body
                if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
                or node.name not in {"verify_domain_processing_partition", "_verify_review_queue"}
            ]
        if ast.dump(trees[0], include_attributes=False) != ast.dump(
            trees[1], include_attributes=False
        ):
            raise AdjudicationError("early domain queue producer logic mismatch")
    scope_run = load_provision_domain_scope(
        scope_dir, run["catalog_sha256"], producer_code_path=provision_scope_producer_code_path
    )
    scope_hash = _sha256(Path(scope_dir) / "run.json")
    if run["inputs"].get("provision_scope_run_sha256") != scope_hash:
        raise AdjudicationError("early domain queue scope checksum mismatch")
    for key, input_key in (
        ("identity_documents", "identity_documents_sha256"),
        ("structure_candidates", "structure_candidates_sha256"),
    ):
        expected = (
            run.get("inputs", {}).get(input_key)
            if key == "identity_documents"
            else run.get(input_key)
        )
        if scope_run["inputs"][key]["sha256"] != expected:
            raise AdjudicationError("early domain queue source lineage mismatch")
    for key, name in (
        ("queue", "priority_review_queue.jsonl"),
        ("exclusions", "domain_processing_exclusions.jsonl"),
    ):
        path = directory / name
        if not path.is_file() or _sha256(path) != run.get("output_sha256", {}).get(name):
            raise AdjudicationError(f"domain partition checksum mismatch: {key}")
    paths = {}
    for key in (
        "identity_documents_sha256",
        "action_candidates_sha256",
        "effectivity_candidates_sha256",
        "action_targets_sha256",
    ):
        path = Path(run.get("input_paths", {}).get(key, ""))
        if not path.is_file() or _sha256(path) != run["inputs"].get(key):
            raise AdjudicationError(f"domain partition input checksum mismatch: {key}")
        paths[key] = path
    reasons, urls = _catalog_records(load_catalog(scope_run["inputs"]["catalog"]["path"])[0])
    documents, external_ids = _documents(paths["identity_documents_sha256"], urls)
    processing = scope_processing_documents(scope_dir)
    retained_documents = set()
    totals, excluded, queued = Counter(), Counter(), Counter()
    with (
        _disk_jsonl_index(directory / "priority_review_queue.jsonl", "queue", "review_item_id") as (
            queue,
            _,
        ),
        _disk_jsonl_index(
            directory / "domain_processing_exclusions.jsonl", "exclusions", "review_item_id"
        ) as (ledger, _),
    ):

        def check(item: dict) -> None:
            required = domain_processing_required(item, processing)
            subject = item["subject_type"]
            if subject == "EFFECTIVITY_CANDIDATE":
                required |= item.get("asserting_document_id") in retained_documents
            key = item["review_item_id"]
            kept = queue.execute(
                "SELECT payload, seen FROM records WHERE key = ?", (key,)
            ).fetchone()
            omitted = ledger.execute(
                "SELECT payload, seen FROM records WHERE key = ?", (key,)
            ).fetchone()
            if (kept is None) == (omitted is None) or (required and kept is None):
                raise AdjudicationError(
                    "domain partition is incomplete or excludes required evidence"
                )
            stored, seen = kept or omitted
            if seen:
                raise AdjudicationError("domain partition contains duplicate candidate IDs")
            stored = json.loads(stored)
            if omitted is not None:
                if required or stored != item | {
                    "exclusion_reason": "OUT_OF_SCOPE_NO_REQUIRED_DEPENDENCY"
                }:
                    raise AdjudicationError("domain exclusion lacks source-backed scope evidence")
                excluded[subject] += 1
            else:
                if stored.get("subject_id") != item["subject_id"] or stored.get(
                    "asserting_document_id"
                ) != item.get("asserting_document_id"):
                    raise AdjudicationError("domain partition candidate mismatch")
                if subject == "LEGISLATIVE_ACTION_CANDIDATE":
                    if stored.get("candidate_sha256") != item["candidate_sha256"]:
                        raise AdjudicationError("domain partition action checksum mismatch")
                    retained_documents.add(item.get("asserting_document_id"))
                    retained_documents.update(item.get("candidate_target_document_ids") or [])
                queued[subject] += 1
            (queue if kept is not None else ledger).execute(
                "UPDATE records SET seen = 1 WHERE key = ?", (key,)
            )
            totals[subject] += 1

        for action, target in zip(
            _json_lines(paths["action_candidates_sha256"], "actions"),
            _json_lines(paths["action_targets_sha256"], "targets"),
            strict=True,
        ):
            if action.get("action_candidate_id") != target.get("action_candidate_id"):
                raise AdjudicationError("domain partition action target mismatch")
            check(_review_item(action, target, documents, external_ids, reasons))
        for candidate in _json_lines(paths["effectivity_candidates_sha256"], "effectivity"):
            check(_review_item(candidate, None, documents, external_ids, reasons))
        for connection in (queue, ledger):
            if connection.execute("SELECT COUNT(*) FROM records WHERE seen = 0").fetchone()[0]:
                raise AdjudicationError("domain partition contains unknown candidate IDs")
    if any(
        dict(actual) != run["counts"].get(key)
        for actual, key in (
            (totals, "domain_input_subjects"),
            (excluded, "domain_excluded_subjects"),
            (queued, "subjects"),
        )
    ):
        raise AdjudicationError("domain partition counts mismatch")
    return {"provision_scope_run_sha256": scope_hash}


def _verify_segment_sources(node: dict, item: dict, record: dict, cache: dict) -> None:
    """Kiểm slice của từng locator nguồn, không thay bằng tìm substring toàn văn."""
    segments = node.get("direct_content_segments") or []
    if not segments:
        if item.get("source_span_segments") or item.get("source_context_segments"):
            raise AdjudicationError("source segment mapping has no structure evidence")
        return
    artifact_id = node["artifact_id"]
    if artifact_id not in cache:
        path = Path(record["storage_path"])
        if all(s["locator"].startswith("pdf.pages[") for s in segments):
            lines, _ = extract_pdf_lines(path, expected_sha256=record["sha256"])
            cache[artifact_id] = {
                pdf_locator(line["page"], line["line"]): _text(line["text"]) for line in lines
            }
        else:
            payload = json.loads(path.read_text(encoding="utf-8"))
            content = ((payload.get("data") or {}).get("documentContent") or {}).get("content")
            if not isinstance(content, str):
                raise AdjudicationError("source HTML is missing")
            parser = _HtmlElements()
            parser.feed(content)
            parser.close()
            cache[artifact_id] = {
                f"$.data.documentContent.content.html_elements[{element['index']}]": element["text"]
                for element in parser.elements
            }
    for prefix in ("source_span", "source_context"):
        try:
            expected = project_source_segments(node, item[f"{prefix}_start"], item[f"{prefix}_end"])
        except (KeyError, SourceTextError) as error:
            raise AdjudicationError("source segment coverage mismatch") from error
        if item.get(f"{prefix}_segments") != expected:
            raise AdjudicationError("source segment provenance mismatch; rebuild the queue")
        if prefix == "source_span" and item.get("artifact_locator") != expected[0]["locator"]:
            raise AdjudicationError("source span primary locator mismatch")
        for segment in expected:
            source = cache[artifact_id].get(segment["locator"])
            lower, upper = segment.get("source_start"), segment.get("source_end")
            if (
                not isinstance(source, str)
                or type(lower) is not int
                or type(upper) is not int
                or not 0 <= lower < upper <= len(source)
                or source[lower:upper] != node["direct_content"][segment["start"] : segment["end"]]
            ):
                raise AdjudicationError("source segment text differs from raw artifact")


def _verify_review_queue(queue_path: Path) -> dict:
    """Khóa queue hoặc pilot theo manifest của bước tạo, trước khi dùng quyết định."""
    run = _load_run(queue_path.parent, "adjudication queue")
    if run.get("status") != "SUCCEEDED" or run.get("output_sha256", {}).get(
        queue_path.name
    ) != _sha256(queue_path):
        raise AdjudicationError("review queue checksum mismatch; rebuild the queue")
    for key, source_path in run.get("input_paths", {}).items():
        path = Path(source_path)
        if not path.is_file() or _sha256(path) != run.get("inputs", {}).get(key):
            raise AdjudicationError(f"review queue input checksum mismatch: {key}")
    if run.get("schema_version") == 2 or "provision_scope_run_sha256" in run.get("inputs", {}):
        verify_domain_processing_partition(queue_path.parent, run)
    structure_dir = run.get("structure_dir")
    if not isinstance(structure_dir, str) or not structure_dir:
        raise AdjudicationError("review queue lacks structure evidence; rebuild the queue")
    structure = Path(structure_dir)
    structure_run = _load_run(structure, "structure evidence")
    catalog_sha256 = run.get("catalog_sha256")
    if not isinstance(catalog_sha256, str) or not catalog_sha256:
        raise AdjudicationError("review queue lacks catalog_sha256; rebuild the queue")
    nodes_path = _verified_output(
        structure_run,
        structure,
        "structure_candidates.jsonl",
        catalog_sha256,
        "structure evidence",
    )
    if run.get("structure_candidates_sha256") != _sha256(nodes_path):
        raise AdjudicationError("review queue structure lineage mismatch")
    items = list(_json_lines(queue_path, "review queue"))
    needed = {item.get("asserting_node_candidate_id") for item in items}
    needed.update(
        item.get("source_list_item_node_candidate_id")
        for item in items
        if item.get("document_list_operation") is True
    )
    nodes = {
        node["node_candidate_id"]: node
        for node in _json_lines(nodes_path, "structure evidence")
        if node.get("node_candidate_id") in needed
    }
    manifest_name = structure_run.get("manifest_path")
    if not isinstance(manifest_name, str) or not manifest_name:
        raise AdjudicationError("structure source manifest is required; rebuild the structure")
    manifest_path = Path(manifest_name)
    if not manifest_path.is_file() or _sha256(manifest_path) != structure_run.get(
        "manifest_sha256"
    ):
        raise AdjudicationError("structure source manifest checksum mismatch")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    records = {record["artifact_id"]: record for record in manifest.get("artifacts", [])}
    for artifact_id in {node.get("artifact_id") for node in nodes.values()}:
        record = records.get(artifact_id)
        if not record or record.get("quality_status") != "PASSED":
            raise AdjudicationError(f"source artifact is not verified: {artifact_id}")
        raw_path = Path(record.get("storage_path") or "")
        if not raw_path.is_file() or _sha256(raw_path) != record.get("sha256"):
            raise AdjudicationError(f"source artifact checksum mismatch: {artifact_id}")
    source_cache = {}
    from labor_law_rag.cross_document.legal_candidates import (
        _document_list_children,
        _document_list_source_context,
    )

    document_lists = (
        _document_list_children(nodes_path)
        if any(item.get("document_list_operation") is True for item in items)
        else {}
    )
    named_documents, preamble_cache = None, {}
    for item in items:
        node = nodes.get(item.get("asserting_node_candidate_id"))
        if node is None:
            raise AdjudicationError("review queue source node is missing")
        content = node.get("direct_content")
        if (item.get("structure_issues") or []) != (node.get("structure_issues") or []):
            raise AdjudicationError("review queue structure warnings mismatch")
        if (
            not isinstance(content, str)
            or hashlib.sha256(content.encode()).hexdigest() != item.get("source_content_sha256")
            or node.get("direct_content_sha256") != item.get("source_content_sha256")
            or node.get("artifact_id") != item.get("artifact_id")
            or (
                not node.get("direct_content_segments")
                and node.get("source_locator") != item.get("artifact_locator")
            )
        ):
            raise AdjudicationError("review queue source content or provenance mismatch")
        if item.get("document_list_operation") is True:
            child = nodes.get(item.get("source_list_item_node_candidate_id"))
            if (
                child is None
                or child.get("parent_node_candidate_id") != node["node_candidate_id"]
                or child.get("document_id") != node.get("document_id")
                or child.get("artifact_id") != node.get("artifact_id")
                or child.get("source_locator") != item.get("source_list_item_locator")
                or child not in document_lists.get(node["node_candidate_id"], [])
                or hashlib.sha256(child["direct_content"].encode()).hexdigest()
                != child.get("direct_content_sha256")
            ):
                raise AdjudicationError("review queue document list parent/item mismatch")
            node = _document_list_source_context(node, child)
            content = node["direct_content"]
        for prefix, text_field in (
            ("source_span", "source_span_text"),
            ("source_context", "source_context"),
        ):
            start, end = item.get(f"{prefix}_start"), item.get(f"{prefix}_end")
            if (
                type(start) is not int
                or type(end) is not int
                or not 0 <= start < end <= len(content)
                or content[start:end] != item.get(text_field)
            ):
                raise AdjudicationError(f"review queue {prefix} mismatch")
        _verify_segment_sources(node, item, records[node["artifact_id"]], source_cache)
        if item.get("target_resolution_basis") == "SOURCE_PREAMBLE_NAMED_TARGET":
            if named_documents is None:
                named_documents = _document_numbers(
                    Path(run["input_paths"]["identity_documents_sha256"])
                )[2]
            preamble = _action_preamble(item, named_documents, records, preamble_cache)
            expected = _named_preamble_target(item, named_documents, preamble)
            if not expected or item.get("target_resolution_evidence") != {
                "kind": "SOURCE_PREAMBLE_NAMED_TARGET",
                "source_document_id": item["asserting_document_id"],
                **expected,
            }:
                raise AdjudicationError("named target source binding mismatch")
    return run


def review_queue(
    queue_path: str | Path,
    output_dir: str | Path,
    reviewer: str,
    decided_at: str | None = None,
) -> dict:
    """Áp dụng quy tắc rà soát thận trọng cho mọi mục rồi xác thực toàn bộ tập quyết định."""

    if not _nonempty(reviewer):
        raise AdjudicationError("reviewer is required")
    decided_at = decided_at or _utc_now()
    if not _aware_iso8601(decided_at):
        raise AdjudicationError("timezone-aware decided_at is required")
    queue_path = Path(queue_path)
    _verify_review_queue(queue_path)
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    decisions_path = output_dir / "rule_assisted_decisions.jsonl"
    adjudications_path = output_dir / "adjudications.jsonl"
    severe_path = output_dir / "manual_review_required.jsonl"
    severe_summary_path = output_dir / "manual_review_summary.json"
    needs_source_path = output_dir / "needs_source_review.jsonl"
    decision_counts = Counter()
    rule_counts = Counter()
    conflict_causes = Counter()
    conflict_statuses = Counter()
    conflict_documents = {}
    conflict_document_items = Counter()

    def decisions():
        for item in _json_lines(queue_path, "review queue"):
            decision = _rule_assisted_decision(item, reviewer, decided_at)
            decision_counts[decision["decision"]] += 1
            rule_counts[decision["review_rule"]] += 1
            yield decision

    _atomic_jsonl(decisions_path, decisions())
    _atomic_jsonl(
        needs_source_path,
        (
            item | {"adjudication": decision}
            for item, decision in zip(
                _json_lines(queue_path, "review queue"),
                _json_lines(decisions_path, "rule-assisted decision"),
                strict=True,
            )
            if decision["decision"] == "NEEDS_SOURCE"
        ),
    )

    def severe_items():
        queue = _json_lines(queue_path, "review queue")
        decisions = _json_lines(decisions_path, "rule-assisted decision")
        for item, decision in zip(queue, decisions, strict=True):
            if decision["decision"] == "CONFLICT":
                asserting = item.get("asserting_document", {})
                targets = item.get("candidate_target_documents") or []
                bad_asserting = isinstance(asserting, dict) and (
                    item.get("identity_status") not in _SAFE_IDENTITIES
                    or asserting.get("identity_status") not in _SAFE_IDENTITIES
                )
                bad_targets = [
                    target
                    for target in targets
                    if isinstance(target, dict)
                    and target.get("identity_status") not in _SAFE_IDENTITIES
                ]
                effectivity_conflict = (
                    decision.get("review_rule") == "CONFLICT_RELATIVE_EFFECTIVITY_DATE"
                )
                cause = (
                    "RELATIVE_EFFECTIVITY_DATE"
                    if effectivity_conflict
                    else "ASSERTING_AND_TARGET"
                    if bad_asserting and bad_targets
                    else "ASSERTING_ONLY"
                    if bad_asserting
                    else "TARGET_ONLY"
                    if bad_targets
                    else "AMBIGUOUS_TARGET"
                )
                conflict_causes[cause] += 1
                conflict_statuses[
                    f"{item['subject_type']}:{item.get('target_resolution_status') or 'NONE'}"
                ] += 1
                asserting_conflict = asserting | {
                    "identity_status": item.get("identity_status")
                    or asserting.get("identity_status")
                }
                documents = (
                    [asserting_conflict] if bad_asserting or effectivity_conflict else []
                ) + bad_targets
                for document in {doc.get("document_id"): doc for doc in documents}.values():
                    document_id = document.get("document_id")
                    if isinstance(document_id, str):
                        conflict_documents[document_id] = document
                        conflict_document_items[document_id] += 1
                yield item | {"adjudication": decision}

    _atomic_jsonl(severe_path, severe_items())
    clusters = defaultdict(list)
    for document_id, document in conflict_documents.items():
        clusters[str(document.get("number") or f"MISSING_NUMBER:{document_id}")].append(
            document | {"affected_review_items": conflict_document_items[document_id]}
        )
    severe_summary = {
        "review_items": decision_counts["CONFLICT"],
        "causes": dict(sorted(conflict_causes.items())),
        "by_subject_and_target_status": dict(sorted(conflict_statuses.items())),
        "conflict_documents": len(conflict_documents),
        "identity_clusters": len(clusters),
        "clusters": [
            {
                "number": number,
                "documents": sorted(documents, key=lambda row: row["document_id"]),
            }
            for number, documents in sorted(clusters.items())
        ],
    }
    _atomic_json(severe_summary_path, severe_summary)
    validation = validate_adjudications(queue_path, decisions_path, adjudications_path)
    run = {
        "schema_version": 1,
        "review_protocol": "RULE_ASSISTED_REVIEW_2025_V1",
        "queue_path": queue_path.as_posix(),
        "queue_sha256": _sha256(queue_path),
        "reviewer": reviewer,
        "decided_at": decided_at,
        "counts": dict(sorted(decision_counts.items())),
        "rule_counts": dict(sorted(rule_counts.items())),
        "manual_review_required": decision_counts["CONFLICT"],
        "needs_source_count": decision_counts["NEEDS_SOURCE"],
        "unresolved_review_items": decision_counts["CONFLICT"] + decision_counts["NEEDS_SOURCE"],
        "human_review_status": "NOT_ESTABLISHED_BY_RULE_REVIEW",
        "manual_review_identity_clusters": len(clusters),
        "validation": validation,
        "status": "SUCCEEDED",
        "output_sha256": {
            path.name: _sha256(path)
            for path in (
                decisions_path,
                adjudications_path,
                severe_path,
                severe_summary_path,
                needs_source_path,
            )
        },
    }
    _atomic_json(output_dir / "decision_run.json", run)
    return run


def _decisions(path: Path):
    if path.suffix.lower() != ".csv":
        yield from _json_lines(path, "adjudication decision")
        return
    with path.open(encoding="utf-8-sig", newline="") as file:
        for row in csv.DictReader(file):
            row["assertion_ids"] = [row.get("subject_id")]
            yield row


def validate_adjudications(
    queue_path: str | Path, decisions_path: str | Path, output_path: str | Path
) -> dict:
    """Xác thực các quyết định đầy đủ dựa trên hàng đợi hoặc mẫu rà soát bất biến."""

    queue_path = Path(queue_path)
    _verify_review_queue(queue_path)
    decisions_path = Path(decisions_path)
    output_path = Path(output_path)
    decision_counts = Counter()
    stratum_counts: dict[str, Counter] = defaultdict(Counter)
    with _disk_jsonl_index(queue_path, "review queue", "review_item_id") as (
        queue,
        _queue_count,
    ):

        def normalized():
            for decision in _decisions(decisions_path):
                review_id = decision.get("review_item_id")
                indexed = queue.execute(
                    "SELECT payload, seen FROM records WHERE key = ?", (review_id,)
                ).fetchone()
                if indexed is None:
                    raise AdjudicationError(
                        f"decision references unknown review item: {review_id!r}"
                    )
                if indexed[1]:
                    raise AdjudicationError(f"duplicate decision for {review_id!r}")
                queue.execute("UPDATE records SET seen = 1 WHERE key = ?", (review_id,))
                item = json.loads(indexed[0])
                subject_type = item["subject_type"]
                subject_id = item["subject_id"]
                if (
                    decision.get("subject_type") != subject_type
                    or decision.get("subject_id") != subject_id
                    or decision.get("assertion_ids") != [subject_id]
                    or decision.get("candidate_sha256") != item["candidate_sha256"]
                ):
                    raise AdjudicationError(f"stale or altered decision subject: {review_id}")
                verdict = decision.get("decision")
                if verdict not in _DECISIONS:
                    raise AdjudicationError(
                        f"invalid or pending decision for {review_id}: {verdict!r}"
                    )
                if not _nonempty(decision.get("legal_basis")):
                    raise AdjudicationError(f"legal_basis is required for {review_id}")
                if not _nonempty(decision.get("reviewer")):
                    raise AdjudicationError(f"reviewer is required for {review_id}")
                if not _aware_iso8601(decision.get("decided_at")):
                    raise AdjudicationError(
                        f"timezone-aware decided_at is required for {review_id}"
                    )
                if verdict == "VERIFIED" and (reason := _verified_evidence_error(item)):
                    raise AdjudicationError(
                        f"VERIFIED lacks direct official evidence for {review_id}: {reason}"
                    )
                decision_counts[verdict] += 1
                stratum_counts[item["review_stratum"]][verdict] += 1
                yield {
                    "adjudication_id": _stable_id("adjudication", subject_type, subject_id),
                    "subject_type": subject_type,
                    "subject_id": subject_id,
                    "assertion_ids": [subject_id],
                    "decision": verdict,
                    "legal_basis": decision["legal_basis"],
                    "reviewer": decision["reviewer"],
                    "decided_at": decision["decided_at"],
                    "candidate_sha256": item["candidate_sha256"],
                    "review_rule": decision.get("review_rule"),
                    "review_evidence": _review_evidence(item),
                    "notes": decision.get("notes"),
                    "catalog_selection_reason": item.get("selection_reason"),
                    "catalog_selection_basis": item.get("selection_basis"),
                    "normative_use_status": (
                        "BLOCKED_PENDING_VERSION_RELATION_EFFECTIVITY_RECONCILIATION"
                    ),
                }
            missing = queue.execute("SELECT COUNT(*) FROM records WHERE seen = 0").fetchone()[0]
            if missing:
                raise AdjudicationError(f"{missing} review items have no decision")

        _atomic_jsonl(output_path, normalized())
    denominator = decision_counts["VERIFIED"] + decision_counts["REJECTED"]
    return {
        "status": "SUCCEEDED",
        "queue_sha256": _sha256(queue_path),
        "decisions_sha256": _sha256(decisions_path),
        "output_sha256": _sha256(output_path),
        "counts": dict(sorted(decision_counts.items())),
        "by_stratum": {
            stratum: dict(sorted(values.items()))
            for stratum, values in sorted(stratum_counts.items())
        },
        "precision_proxy": decision_counts["VERIFIED"] / denominator if denominator else None,
        "precision_proxy_note": (
            "Diagnostic only: VERIFIED / (VERIFIED + REJECTED); unresolved decisions excluded. "
            "Not measured precision without independent reference labels."
        ),
    }


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="command", required=True)
    build = subparsers.add_parser("build", help="build queue, pilot, and pending template")
    build.add_argument("catalog")
    build.add_argument("identity_dir")
    build.add_argument("legal_candidates_dir")
    build.add_argument("action_targets_dir")
    build.add_argument("output_dir")
    build.add_argument("--pilot-per-stratum", type=int, default=10)
    build.add_argument("--manifest")
    build.add_argument("--provision-scope-dir")
    validate = subparsers.add_parser("validate", help="validate complete adjudication decisions")
    validate.add_argument("queue")
    validate.add_argument("decisions")
    validate.add_argument("output")
    export = subparsers.add_parser("export-review", help="export a complete review worksheet")
    export.add_argument("queue")
    export.add_argument("output")
    export.add_argument("--seed-decisions")
    finalize = subparsers.add_parser("finalize", help="finalize human review decisions")
    finalize.add_argument("queue")
    finalize.add_argument("human_csv")
    finalize.add_argument("rule_baseline")
    finalize.add_argument("output_dir")
    finalize.add_argument("--review-resolution")
    review = subparsers.add_parser(
        "review", help="review every queue item conservatively and validate all decisions"
    )
    review.add_argument("queue")
    review.add_argument("output_dir")
    review.add_argument("--reviewer", required=True)
    review.add_argument("--decided-at")
    args = parser.parse_args(argv)
    try:
        if args.command == "build":
            result = build_review_queue(
                args.catalog,
                args.identity_dir,
                args.legal_candidates_dir,
                args.action_targets_dir,
                args.output_dir,
                args.pilot_per_stratum,
                manifest_path=args.manifest,
                provision_scope_dir=args.provision_scope_dir,
            )
        elif args.command == "validate":
            result = validate_adjudications(args.queue, args.decisions, args.output)
        elif args.command == "export-review":
            result = export_review(args.queue, args.output, args.seed_decisions)
        elif args.command == "finalize":
            result = finalize_adjudications(
                args.queue,
                args.human_csv,
                args.rule_baseline,
                args.output_dir,
                review_resolution_path=args.review_resolution,
            )
        else:
            result = review_queue(args.queue, args.output_dir, args.reviewer, args.decided_at)
    except (OSError, ValueError) as error:
        parser.exit(1, f"error: {error}\n")
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
