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
from datetime import UTC, datetime
from pathlib import Path

from labor_law_rag.ingestion.acquire import load_catalog
from labor_law_rag.parsing.vbpl import _sha256, _stable_id, _write_line


class AdjudicationError(ValueError):
    """Đầu vào đã cũ, chưa đầy đủ hoặc vi phạm hợp đồng phán quyết."""


_CORE_REASONS = {"required_seed", "scope_metadata", "candidate_seed"}
_SAFE_IDENTITIES = {
    "UNIQUE_NUMBER",
    "UNIQUE_COMPOSITE_KEY",
    "EXACT_DUPLICATE",
    "COMPOSITE_KEY_MATCH",
}
_DECISIONS = {"VERIFIED", "REJECTED", "CONFLICT", "NEEDS_SOURCE"}
_STRONG_ACTION_TARGETS = {
    "CANDIDATE_UNIQUE_EXACT_NUMBER",
    "CANDIDATE_UNIQUE_OFFICIAL_MODIFICATION_RELATION",
    "CANDIDATE_MULTIPLE_UNIQUE_EXACT_NUMBERS",
}
_DIRECT_EFFECTIVITY_DATES = {"DATE_PARSED", "DATE_PARSED_FROM_CONTEXT"}
_SELECTION_BASIS = {
    "required_seed": "CURATED_REQUIRED_SEED",
    "candidate_seed": "CURATED_CANDIDATE_SEED",
    "scope_metadata": "BOOTSTRAP_METADATA_CANDIDATE",
    "relation_candidate": "BOOTSTRAP_RELATION_CLOSURE_CANDIDATE",
}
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
        "source_context_start",
        "source_context_end",
        "source_context",
        "ancestor_context",
        "candidate_basis",
        "verification_status",
    )
    return {name: candidate.get(name) for name in names}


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
        }
        stratum_value = candidate.get("action_type") or "UNKNOWN"
    else:
        asserting_document = documents.get(document_key, {"document_id": document_id})
        date_normalized = candidate.get("date_normalized_candidate")
        date_status = candidate.get("date_resolution_status")
        date_basis = candidate.get("date_resolution_basis")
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
    fields = (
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
    with tempfile.NamedTemporaryFile(
        "w", encoding="utf-8", newline="", dir=path.parent, delete=False
    ) as file:
        temporary = Path(file.name)
        writer = csv.DictWriter(file, fieldnames=fields)
        writer.writeheader()
        for item in rows:
            asserting = item["asserting_document"]
            targets = item.get("candidate_target_documents", [])
            writer.writerow(
                {
                    **{name: item.get(name) for name in fields},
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
                }
            )
        file.flush()
        os.fsync(file.fileno())
    temporary.replace(path)


def build_review_queue(
    catalog_path: str | Path,
    identity_dir: str | Path,
    legal_candidates_dir: str | Path,
    action_targets_dir: str | Path,
    output_dir: str | Path,
    pilot_per_stratum: int = 10,
) -> dict:
    """Tạo hàng đợi ưu tiên và mẫu thử xác định; không bao giờ thăng hạng ứng viên."""

    if pilot_per_stratum < 1:
        raise AdjudicationError("pilot_per_stratum must be positive")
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

    reasons, source_urls = _catalog_records(catalog)
    documents, external_ids = _documents(documents_path, source_urls)
    output_dir.mkdir(parents=True, exist_ok=True)
    counts = {
        "subjects": Counter(),
        "priorities": Counter(),
        "strata": Counter(),
        "selection_reasons": Counter(),
    }
    pilot: dict[str, list[tuple[str, dict]]] = defaultdict(list)
    buckets = {}
    started_at = _utc_now()
    try:
        for priority in ("P0", "P1", "P2", "P3", "P4"):
            file = tempfile.NamedTemporaryFile(  # noqa: SIM115 - được đóng ở bên dưới
                "w", encoding="utf-8", dir=output_dir, delete=False
            )
            buckets[priority] = (file, Path(file.name))

        def add(item: dict) -> None:
            _write_line(buckets[item["review_priority"]][0], item)
            counts["subjects"][item["subject_type"]] += 1
            counts["priorities"][item["review_priority"]] += 1
            counts["strata"][item["review_stratum"]] += 1
            counts["selection_reasons"][item["selection_reason"] or "UNMAPPED"] += 1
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
        for candidate in _json_lines(effectivity_path, "effectivity candidate"):
            add(_review_item(candidate, None, documents, external_ids, reasons))

        for file, _ in buckets.values():
            file.flush()
            os.fsync(file.fileno())
            file.close()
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
        "schema_version": 1,
        "adjudication_queue_run_id": str(uuid.uuid4()),
        "snapshot_cutoff": catalog["snapshot_cutoff"],
        "catalog_path": Path(catalog_path).as_posix(),
        "catalog_sha256": catalog_sha256,
        "scope_config_sha256": catalog["catalog_lineage"]["scope_config_sha256"],
        "inputs": {
            "identity_documents_sha256": identity_run["output_sha256"][documents_path.name],
            "action_candidates_sha256": legal_run["output_sha256"][actions_path.name],
            "effectivity_candidates_sha256": legal_run["output_sha256"][effectivity_path.name],
            "action_targets_sha256": targets_run["output_sha256"][targets_path.name],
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


def _official_source_evidence(item: dict) -> bool:
    asserting = item.get("asserting_document")
    start = item.get("source_span_start")
    end = item.get("source_span_end")
    return bool(
        isinstance(asserting, dict)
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
    return None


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
    if item.get("asserting_node_type") == "ARTICLE" and re.search(
        r"\b(?:sửa\s+đổi|bổ\s+sung|thay\s+thế|bãi\s+bỏ|đính\s+chính)\b",
        str(item.get("asserting_heading_text") or ""),
        re.IGNORECASE,
    ):
        return True
    context = str(item.get("source_context") or "")
    if re.search(r"\bVăn\s+bản\s+này\s+có\s+hiệu\s+lực", context, re.IGNORECASE) and any(
        isinstance(ancestor, dict) and ancestor.get("node_type") == "APPENDIX"
        for ancestor in (item.get("ancestor_context") or [])
    ):
        return True
    heading = str(item.get("asserting_heading_text") or "")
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
        if not starts_execution_section and not closed_replacement:
            return True
    title = str(item.get("asserting_document", {}).get("title") or "")
    expression = str(item.get("expression_raw") or "")
    prefix = context.partition(expression)[0]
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
    if item.get("target_resolution_basis") != "SOURCE_OR_ANCESTOR_EXACT_NUMBER" or not isinstance(
        matches, list
    ):
        return False
    if status == "CANDIDATE_UNIQUE_EXACT_NUMBER":
        return len(targets) == len(matches) == 1
    return status == "CANDIDATE_MULTIPLE_UNIQUE_EXACT_NUMBERS" and len(matches) > 1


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
        }
    else:
        evidence |= {
            "date_normalized": item.get("date_normalized_candidate"),
            "effective_from_asserted": asserting.get("effective_from_asserted"),
            "date_resolution_status": item.get("date_resolution_status"),
            "date_resolution_basis": item.get("date_resolution_basis"),
            "relative_offset_days": item.get("relative_offset_days"),
            "relative_anchor_raw": item.get("relative_anchor_raw"),
            "effectivity_subject_scope": item.get("effectivity_subject_scope"),
            "effectivity_subject_raw": item.get("effectivity_subject_raw"),
            "effectivity_subject_kind": item.get("effectivity_subject_kind"),
        }
    return evidence


def _verified_evidence_error(item: dict) -> str | None:
    subject_type = item.get("subject_type")
    if item.get("identity_status") not in _SAFE_IDENTITIES:
        return "document identity is not safe"
    if not _official_source_evidence(item):
        return "official source span is incomplete"
    if subject_type == "LEGISLATIVE_ACTION_CANDIDATE":
        if _clear_false_positive(item):
            return "source context is not an executed legislative action"
        if item.get("target_resolution_basis") != "SOURCE_OR_ANCESTOR_EXACT_NUMBER":
            return "target is not named by an exact number in the source span or ancestor"
        if item.get("target_resolution_status") not in {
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
        if item.get("date_resolution_status") not in _DIRECT_EFFECTIVITY_DATES:
            return "effectivity date is not directly present in official source context"
        if not _nonempty(item.get("date_normalized_candidate")):
            return "effectivity date is unresolved"
        return None
    return "unsupported review subject"


def _rule_assisted_decision(item: dict, reviewer: str, decided_at: str) -> dict:
    subject_type = item.get("subject_type")
    subject_id = item.get("subject_id")
    rule = None
    if subject_type == "LEGISLATIVE_ACTION_CANDIDATE":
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
        elif _effectivity_subject_type_mismatch(item):
            verdict = "REJECTED"
            rule = "REJECT_EMBEDDED_EFFECTIVITY_SUBJECT_TYPE_MISMATCH"
            legal_basis = "REVIEW_PROTOCOL_2025_ASSERTING_DOCUMENT_SCOPE"
            notes = "Chủ thể hiệu lực nêu trong span khác loại văn bản nguồn; đây là nội dung nhúng hoặc biểu mẫu, không phải hiệu lực của văn bản khẳng định."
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
        "normative_gold_eligible": False,
    }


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
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    decisions_path = output_dir / "rule_assisted_decisions.jsonl"
    adjudications_path = output_dir / "adjudications.jsonl"
    severe_path = output_dir / "manual_review_required.jsonl"
    severe_summary_path = output_dir / "manual_review_summary.json"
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
                    decision.get("review_rule") == "CONFLICT_EFFECTIVITY_SOURCE_ASSERTION"
                )
                cause = (
                    "EFFECTIVITY_SOURCE_ASSERTION"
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
        "manual_review_identity_clusters": len(clusters),
        "validation": validation,
        "status": "SUCCEEDED",
        "output_sha256": {
            path.name: _sha256(path)
            for path in (decisions_path, adjudications_path, severe_path, severe_summary_path)
        },
    }
    _atomic_json(output_dir / "decision_run.json", run)
    return run


def _decisions(path: Path):
    if path.suffix.lower() != ".csv":
        yield from _json_lines(path, "adjudication decision")
        return
    with path.open(encoding="utf-8", newline="") as file:
        for row in csv.DictReader(file):
            row["assertion_ids"] = [row.get("subject_id")]
            yield row


def validate_adjudications(
    queue_path: str | Path, decisions_path: str | Path, output_path: str | Path
) -> dict:
    """Xác thực các quyết định đầy đủ dựa trên hàng đợi hoặc mẫu rà soát bất biến."""

    queue_path = Path(queue_path)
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
                    "review_evidence": decision.get("review_evidence"),
                    "notes": decision.get("notes"),
                    "catalog_selection_reason": item.get("selection_reason"),
                    "catalog_selection_basis": item.get("selection_basis"),
                    "normative_gold_eligible": False,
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
            "Diagnostic only: VERIFIED / (VERIFIED + REJECTED); unresolved decisions excluded."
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
    validate = subparsers.add_parser("validate", help="validate complete adjudication decisions")
    validate.add_argument("queue")
    validate.add_argument("decisions")
    validate.add_argument("output")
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
            )
        elif args.command == "validate":
            result = validate_adjudications(args.queue, args.decisions, args.output)
        else:
            result = review_queue(args.queue, args.output_dir, args.reviewer, args.decided_at)
    except (OSError, ValueError) as error:
        parser.exit(1, f"error: {error}\n")
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
