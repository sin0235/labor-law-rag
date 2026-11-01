"""Phân giải định danh văn bản theo hướng thận trọng từ các ứng viên VBPL đã xác minh."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import tempfile
import unicodedata
import uuid
from collections import defaultdict
from datetime import UTC, datetime
from pathlib import Path

from labor_law_rag.ingestion.acquire import load_catalog
from labor_law_rag.parsing.source_text import visible_html_text
from labor_law_rag.parsing.vbpl import _sha256, _stable_id, _text, _write_line


class IdentityResolutionError(ValueError):
    """Không thể phân giải các ứng viên đã trích xuất theo ảnh chụp đã xác minh."""


_CONTENT_IDENTITY_ALGORITHM = "verified-vbpl-content-v1"


def _utc_now() -> str:
    return datetime.now(UTC).isoformat()


def _normalized(value: object) -> str | None:
    value = _text(value)
    if not value:
        return None
    value = re.sub(r"\s*/\s*", "/", value)
    value = re.sub(r"\s*-\s*", "-", value)
    return value.casefold()


def _identity_key(document: dict) -> tuple[str | None, ...]:
    return (
        _normalized(document.get("number_normalized")),
        _normalized(document.get("issue_date")),
        _normalized(document.get("type_raw")),
        _normalized(document.get("issuer_name_raw")),
    )


def _signature(document: dict) -> tuple[str | None, ...]:
    return (
        *_identity_key(document),
        _normalized(document.get("title")),
    )


def _data_root(catalog_path: Path) -> Path | None:
    for parent in catalog_path.resolve().parents:
        if parent.name == "data":
            return parent
    return None


def _manifest_preference(path: Path) -> tuple[int, str]:
    if path.parent.name.startswith("collection_"):
        preference = 0
    elif path.parent.name == "augmented":
        preference = 1
    else:
        preference = 2
    return preference, path.as_posix()


def _source_manifest_index(
    data_root: Path | None,
    snapshot_cutoff: str,
    documents: list[dict],
    *,
    manifest_path: str | Path | None = None,
    manifest_sha256: str | None = None,
) -> dict[str, list[dict]]:
    if data_root is None:
        return {}
    manifest_root = data_root / "manifests" / "expand"
    wanted = {str(document.get("artifact_id")) for document in documents}
    indexed: dict[str, list[dict]] = defaultdict(list)

    explicit_manifest = manifest_path is not None or manifest_sha256 is not None
    if explicit_manifest:
        if not isinstance(manifest_path, (str, Path)) or not isinstance(manifest_sha256, str):
            return {}
        repo_root = data_root.parent.resolve()
        path = Path(manifest_path)
        if not path.is_absolute():
            path = repo_root / path
        try:
            path = path.resolve()
            path.relative_to(repo_root)
            manifest_bytes = path.read_bytes()
            if hashlib.sha256(manifest_bytes).hexdigest() != manifest_sha256:
                return {}
            manifest = json.loads(manifest_bytes)
        except (OSError, ValueError, json.JSONDecodeError):
            return {}
        manifest_paths = [(path, manifest_bytes, manifest)]
    else:
        if not manifest_root.is_dir():
            return {}
        manifest_paths = []
        for path in sorted(
            manifest_root.rglob(f"official_sources_{snapshot_cutoff}.json"),
            key=_manifest_preference,
        ):
            if any(part in {".history", "history"} for part in path.parts):
                continue
            try:
                manifest_bytes = path.read_bytes()
                manifest = json.loads(manifest_bytes)
            except (OSError, json.JSONDecodeError):
                continue
            manifest_paths.append((path, manifest_bytes, manifest))

    for path, manifest_bytes, manifest in manifest_paths:
        if not isinstance(manifest, dict) or manifest.get("snapshot_cutoff") not in (
            None,
            snapshot_cutoff,
        ):
            continue
        declared_catalog_hash = manifest.get("catalog_sha256")
        if declared_catalog_hash is not None and not isinstance(declared_catalog_hash, str):
            continue
        verified_manifest_sha256 = hashlib.sha256(manifest_bytes).hexdigest()
        for record in manifest.get("artifacts", []):
            if not isinstance(record, dict) or str(record.get("artifact_id")) not in wanted:
                continue
            indexed[str(record["artifact_id"])].append(
                {
                    "manifest_path": path,
                    "manifest_sha256": verified_manifest_sha256,
                    "record": record,
                    "declared_catalog_sha256": declared_catalog_hash,
                }
            )
    return indexed


def _manifest_record_fingerprint(record: dict) -> str:
    fields = (
        "artifact_id",
        "artifact_key",
        "source",
        "source_id",
        "source_url",
        "storage_path",
        "sha256",
        "byte_size",
        "quality_status",
    )
    value = {field: record.get(field) for field in fields}
    validation = record.get("validation")
    value["validation_status"] = validation.get("status") if isinstance(validation, dict) else None
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _header_date_pattern(document: dict) -> str | None:
    issue_date = document.get("issue_date")
    if not isinstance(issue_date, str):
        return None
    try:
        year, month, day = (int(part) for part in issue_date.split("-"))
    except (TypeError, ValueError):
        return None
    return rf"ngày\s+0?{day}\s+tháng\s+0?{month}\s+năm\s+{year}"


def _strip_verified_header(text: str, document: dict) -> tuple[str, bool]:
    number = _normalized(document.get("number_normalized") or document.get("number_raw"))
    date_pattern = _header_date_pattern(document)
    if not number or not date_pattern:
        return text, False
    number_pattern = "".join(
        rf"\s*{re.escape(character)}\s*" if character in "/-" else re.escape(character)
        for character in number
    )
    number_match = re.search(rf"(?<!\w){number_pattern}(?![\w-])", text[:1200])
    if number_match is None:
        return text, False
    date_match = re.search(date_pattern, text[number_match.end() : 1200])
    if date_match is None:
        return text, False
    date_start = number_match.end() + date_match.start()
    date_end = number_match.end() + date_match.end()
    header = text[:date_end]
    if (
        "cộng hòa xã hội chủ nghĩa việt nam" not in header
        or "độc lập" not in header
        or number_match.start() >= date_start
    ):
        return text, False
    document_type = _normalized(document.get("type_raw")) or ""
    after_date = re.sub(r"^[\s_–—-]+", "", text[date_end:])
    type_pattern = r"\s+".join(re.escape(part) for part in document_type.split())
    if not type_pattern or re.match(type_pattern, after_date) is None:
        return text, False
    return after_date, True


def _strip_verified_signature(text: str, document: dict) -> tuple[str, bool]:
    signature_pattern = re.compile(
        r"(?P<tail>\b(?:tm|kt)\.\s+.{1,180}?"
        r"\b(?:thủ tướng|phó thủ tướng|bộ trưởng|thứ trưởng|chủ tịch|"
        r"chánh án|viện trưởng|tổng cục trưởng|cục trưởng|tổng giám đốc)"
        r"\s*\(đã ký\)\s+[\w][\w .'-]*)$"
    )
    match = signature_pattern.search(text)
    issuer = _normalized(document.get("issuer_name_raw"))
    if match is None or not issuer or issuer not in match.group("tail"):
        return text, False
    return text[: match.start("tail")].rstrip(), True


def _normalized_content(document: dict, content: str) -> tuple[str, list[str]]:
    text = unicodedata.normalize("NFKC", visible_html_text(content)).casefold()
    rules = ["VISIBLE_HTML_TEXT", "NFKC", "WHITESPACE_COLLAPSED", "CASEFOLD"]

    updated = re.sub(r"\s*/\s*", "/", text)
    updated = re.sub(r"\s*-\s*", "-", updated)
    if updated != text:
        rules.append("SPACING_AROUND_SLASH_AND_HYPHEN_NORMALIZED")
    text = updated

    updated = re.sub(r'(["“])\s+', r"\1", text)
    updated = re.sub(r'\s+(["”])', r"\1", updated)
    if updated != text:
        rules.append("QUOTED_TEXT_EDGE_WHITESPACE_NORMALIZED")
    text = updated

    text, header_removed = _strip_verified_header(text, document)
    if header_removed:
        rules.append("VERIFIED_NUMBER_DATE_NATIONAL_HEADER_REMOVED")
    text, signature_removed = _strip_verified_signature(text, document)
    if signature_removed:
        rules.append("VERIFIED_ISSUER_SIGNATURE_REMOVED")

    updated = re.sub(r"(?<=\s)_{3,}(?=\s+căn cứ\b)", "", text)
    if updated != text:
        rules.append("DECORATIVE_CITATION_SEPARATOR_REMOVED")
    text = updated

    updated = re.sub(
        r"(ngày\s+\d{1,2}\s+tháng\s+\d{1,2}\s+năm\s+\d{4})\s+"
        r"(2\.\s+trong quá trình thực hiện\b)",
        r"\1. \2",
        text,
    )
    if updated != text:
        rules.append("KNOWN_CLAUSE_2_BOUNDARY_PERIOD_NORMALIZED")
    text = " ".join(updated.split())
    return text, rules


def _source_content_evidence(
    document: dict,
    catalog_artifacts: dict[str, list[dict]],
    manifest_index: dict[str, list[dict]],
    data_root: Path | None,
    catalog_sha256: str,
) -> tuple[dict, str | None]:
    external_id = str(document.get("external_id"))
    evidence = {
        "document_candidate_id": document["document_candidate_id"],
        "external_id": external_id,
        "artifact_id": document.get("artifact_id"),
        "raw_artifact_verified": False,
        "verification_errors": [],
        "normalized_text_sha256": None,
        "normalized_characters": None,
        "normalization_rules": [],
    }
    errors = evidence["verification_errors"]
    if not document.get("has_embedded_fulltext"):
        errors.append("NO_EMBEDDED_FULLTEXT")
        return evidence, None
    if data_root is None:
        errors.append("DATA_ROOT_NOT_FOUND")
        return evidence, None

    artifact_id = str(document.get("artifact_id"))
    entries = manifest_index.get(artifact_id, [])
    if not entries:
        errors.append("SOURCE_MANIFEST_RECORD_NOT_FOUND")
        return evidence, None
    selected = entries[0]
    record = selected["record"]
    evidence.update(
        manifest_path=selected["manifest_path"].relative_to(data_root.parent).as_posix(),
        manifest_sha256=selected["manifest_sha256"],
        storage_path=record.get("storage_path"),
        manifest_artifact_sha256=record.get("sha256"),
        manifest_byte_size=record.get("byte_size"),
    )
    if len({_manifest_record_fingerprint(entry["record"]) for entry in entries}) > 1:
        errors.append("DUPLICATE_MANIFEST_RECORDS_DISAGREE")
    if selected.get("declared_catalog_sha256") not in (None, ""):
        catalog_hash = selected["declared_catalog_sha256"]
        if not isinstance(catalog_hash, str) or catalog_hash != catalog_sha256:
            errors.append("MANIFEST_CATALOG_HASH_MISMATCH")

    if record.get("artifact_id") != document.get("artifact_id"):
        errors.append("ARTIFACT_ID_MISMATCH")
    if record.get("source") != document.get("source") or record.get("source") != "vbpl":
        errors.append("SOURCE_MISMATCH")
    if str(record.get("source_id")) != external_id:
        errors.append("SOURCE_ID_MISMATCH")
    if record.get("quality_status") != "PASSED":
        errors.append("SOURCE_QUALITY_NOT_PASSED")
    validation = record.get("validation")
    if not isinstance(validation, dict) or validation.get("status") != "PASSED":
        errors.append("SOURCE_VALIDATION_NOT_PASSED")

    artifact_key = record.get("artifact_key")
    catalog_matches = [
        artifact
        for artifact in catalog_artifacts.get(str(artifact_key), [])
        if artifact.get("source") == record.get("source")
        and artifact.get("url") == record.get("source_url")
    ]
    if len(catalog_matches) != 1:
        errors.append("CATALOG_SOURCE_RECORD_MISMATCH")
    else:
        artifact = catalog_matches[0]
        if artifact.get("source_id") is not None and str(artifact["source_id"]) != external_id:
            errors.append("CATALOG_SOURCE_ID_MISMATCH")
        if _normalized(artifact.get("document_key")) != _normalized(
            document.get("number_normalized")
        ):
            errors.append("CATALOG_DOCUMENT_KEY_MISMATCH")

    raw_path_text = record.get("storage_path")
    raw_path = Path(raw_path_text) if isinstance(raw_path_text, str) else Path(".")
    repo_root = data_root.parent.resolve()
    if not isinstance(raw_path_text, str) or raw_path.is_absolute() or ".." in raw_path.parts:
        errors.append("UNSAFE_RAW_STORAGE_PATH")
        return evidence, None
    resolved_raw_path = (repo_root / raw_path).resolve()
    if not resolved_raw_path.is_relative_to(repo_root):
        errors.append("RAW_STORAGE_PATH_ESCAPES_REPOSITORY")
        return evidence, None
    try:
        raw_bytes = resolved_raw_path.read_bytes()
    except OSError:
        errors.append("RAW_ARTIFACT_UNAVAILABLE")
        return evidence, None

    raw_sha256 = hashlib.sha256(raw_bytes).hexdigest()
    evidence["raw_artifact_sha256"] = raw_sha256
    evidence["raw_artifact_byte_size"] = len(raw_bytes)
    if len(raw_bytes) != record.get("byte_size"):
        errors.append("RAW_ARTIFACT_BYTE_SIZE_MISMATCH")
    if raw_sha256 != record.get("sha256"):
        errors.append("RAW_ARTIFACT_CHECKSUM_MISMATCH")
    try:
        payload = json.loads(raw_bytes)
    except (UnicodeDecodeError, json.JSONDecodeError):
        errors.append("RAW_ARTIFACT_INVALID_JSON")
        return evidence, None
    data = payload.get("data") if isinstance(payload, dict) else None
    if not isinstance(data, dict):
        errors.append("RAW_ARTIFACT_DATA_MISSING")
        return evidence, None
    if str(data.get("id")) != external_id:
        errors.append("RAW_ARTIFACT_SOURCE_ID_MISMATCH")
    if _normalized(data.get("docNum")) != _normalized(document.get("number_normalized")):
        errors.append("RAW_ARTIFACT_DOCUMENT_KEY_MISMATCH")
    document_content = data.get("documentContent")
    content = document_content.get("content") if isinstance(document_content, dict) else None
    if not isinstance(content, str):
        errors.append("RAW_ARTIFACT_CONTENT_MISSING")
        return evidence, None
    content_sha256 = hashlib.sha256(content.encode("utf-8")).hexdigest()
    visible_text = visible_html_text(content)
    visible_sha256 = hashlib.sha256(visible_text.encode("utf-8")).hexdigest()
    evidence["extracted_content_sha256"] = document.get("content_sha256")
    evidence["raw_content_sha256"] = content_sha256
    evidence["extracted_visible_text_sha256"] = document.get("content_text_sha256")
    evidence["raw_visible_text_sha256"] = visible_sha256
    if content_sha256 != document.get("content_sha256"):
        errors.append("EXTRACTED_CONTENT_CHECKSUM_MISMATCH")
    if visible_sha256 != document.get("content_text_sha256"):
        errors.append("EXTRACTED_VISIBLE_TEXT_CHECKSUM_MISMATCH")
    if document.get("content_locator") != "$.data.documentContent.content":
        errors.append("UNEXPECTED_CONTENT_LOCATOR")

    if not errors:
        normalized, rules = _normalized_content(document, content)
        evidence.update(
            raw_artifact_verified=True,
            normalized_text_sha256=hashlib.sha256(normalized.encode("utf-8")).hexdigest(),
            normalized_characters=len(normalized),
            normalization_rules=rules,
        )
        return evidence, normalized
    return evidence, None


def _content_identity_proof(
    members: list[dict],
    catalog_artifacts: dict[str, list[dict]],
    manifest_index: dict[str, list[dict]],
    data_root: Path | None,
    catalog_sha256: str,
) -> tuple[str, dict]:
    source_records: list[dict] = []
    normalized_by_candidate: dict[str, str] = {}
    for document in members:
        evidence, normalized = _source_content_evidence(
            document, catalog_artifacts, manifest_index, data_root, catalog_sha256
        )
        source_records.append(evidence)
        if normalized is not None:
            normalized_by_candidate[document["document_candidate_id"]] = normalized

    all_embedded = all(document.get("has_embedded_fulltext") for document in members)
    all_verified = all(record["raw_artifact_verified"] for record in source_records)
    has_verified_signature = any(
        "VERIFIED_ISSUER_SIGNATURE_REMOVED" in record["normalization_rules"]
        for record in source_records
    )
    if (
        len(members) > 1
        and all_embedded
        and all_verified
        and has_verified_signature
        and all(
            re.search(r"\bnày\s*\./\.?\s*$", text) is not None
            for text in normalized_by_candidate.values()
        )
    ):
        for document, record in zip(members, source_records, strict=True):
            candidate_id = document["document_candidate_id"]
            normalized = normalized_by_candidate[candidate_id]
            normalized, changed = re.subn(r"\bnày(\s*\./)\.$", r"này\1", normalized)
            if changed:
                normalized_by_candidate[candidate_id] = normalized
                record["normalized_text_sha256"] = hashlib.sha256(
                    normalized.encode("utf-8")
                ).hexdigest()
                record["normalized_characters"] = len(normalized)
                record["normalization_rules"].append(
                    "SIGNATURE_VARIANT_TERMINATOR_PERIOD_NORMALIZED"
                )
    equivalent = bool(
        len(members) > 1
        and all_embedded
        and all_verified
        and len(set(normalized_by_candidate.values())) == 1
    )
    if not any(document.get("has_embedded_fulltext") for document in members):
        status = "NO_EMBEDDED_CONTENT"
        comparison_status = "NO_EMBEDDED_CONTENT"
    elif len(members) == 1 and all_embedded:
        status = "SINGLE_SOURCE_CONTENT"
        comparison_status = "SINGLE_SOURCE"
    elif equivalent:
        status = "VERIFIED_EQUIVALENT_SOURCE_CONTENT"
        comparison_status = "VERIFIED_EQUIVALENT"
    else:
        status = "MULTIPLE_SOURCE_CONTENTS_UNRESOLVED"
        comparison_status = (
            "VERIFIED_DIFFERENT"
            if all_embedded and all_verified and len(set(normalized_by_candidate.values())) > 1
            else "INSUFFICIENT_VERIFIED_SOURCE_TEXT"
        )

    normalized_hashes = {
        str(document.get("external_id")): record["normalized_text_sha256"]
        for document, record in zip(members, source_records, strict=True)
        if record["normalized_text_sha256"] is not None
    }
    proof = {
        "algorithm": _CONTENT_IDENTITY_ALGORITHM,
        "comparison_status": comparison_status,
        "equivalent": equivalent,
        "normalized_text_sha256": normalized_hashes,
        "normalization_rules": sorted(
            {rule for record in source_records for rule in record["normalization_rules"]}
        ),
        "source_records": source_records,
        "canonical_basis": "EXISTING_CANONICAL_SORT",
    }
    if all_embedded and all_verified and len(members) > 1:
        candidate_by_id = {
            document["document_candidate_id"]: normalized_by_candidate[
                document["document_candidate_id"]
            ]
            for document in members
        }
        longest_id, longest = max(candidate_by_id.items(), key=lambda item: len(item[1]))
        is_proven_prefix_set = (
            bool(longest)
            and re.search(r"\bnày\s*\./\.\s*$", longest) is not None
            and all(
                text == longest
                or (
                    len(text) < len(longest)
                    and longest.startswith(text)
                    and re.search(r"\bnày\s*\./\.?\s*$", text) is None
                )
                for text in candidate_by_id.values()
            )
        )
        if is_proven_prefix_set and len(set(candidate_by_id.values())) > 1:
            proof["canonical_basis"] = "PROVEN_COMPLETE_TEXT_OVER_PREFIX"
            proof["canonical_candidate_id"] = longest_id
    return status, proof


def _canonical_key(identity_key: tuple[str | None, ...]) -> str:
    return json.dumps(identity_key, ensure_ascii=False, separators=(",", ":"))


def _read_documents(path: Path) -> list[dict]:
    documents = []
    with path.open(encoding="utf-8") as file:
        for line_number, line in enumerate(file, 1):
            try:
                document = json.loads(line)
            except json.JSONDecodeError as error:
                raise IdentityResolutionError(
                    f"invalid document JSON at {path}:{line_number}"
                ) from error
            if not isinstance(document, dict) or not isinstance(
                document.get("document_candidate_id"), str
            ):
                raise IdentityResolutionError(
                    f"document candidate ID is required at {path}:{line_number}"
                )
            documents.append(document)
    if not documents:
        raise IdentityResolutionError("extraction produced no document candidates")
    return documents


def _verified_extraction(extraction_dir: Path, catalog_sha256: str) -> tuple[dict, list[dict]]:
    run_path = extraction_dir / "run.json"
    document_path = extraction_dir / "documents.jsonl"
    try:
        run = json.loads(run_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as error:
        raise IdentityResolutionError(f"invalid extraction run: {run_path}") from error
    if not isinstance(run, dict):
        raise IdentityResolutionError(f"invalid extraction run: {run_path}")
    expected_sha256 = run.get("output_sha256", {}).get("documents.jsonl")
    if (
        run.get("status") != "SUCCEEDED"
        or run.get("catalog_sha256") != catalog_sha256
        or not isinstance(expected_sha256, str)
        or not document_path.is_file()
        or _sha256(document_path) != expected_sha256
    ):
        raise IdentityResolutionError(
            "extraction documents are not a verified catalog-matching output"
        )
    return run, _read_documents(document_path)


def _conflict_candidate(document: dict, document_id: str) -> dict:
    number, issue_date, document_type, issuer, title = _signature(document)
    return {
        "document_candidate_id": document["document_candidate_id"],
        "document_id": document_id,
        "artifact_id": document.get("artifact_id"),
        "signature": {
            "number_normalized": number,
            "issue_date": issue_date,
            "document_type": document_type,
            "issuer_name": issuer,
            "title": title,
        },
    }


def resolve_identity(
    catalog_path: str | Path, extraction_dir: str | Path, output_dir: str | Path
) -> dict:
    """Ghi mã định danh văn bản xác định, bí danh nguồn và các xung đột chưa được phân giải."""

    catalog, catalog_sha256 = load_catalog(catalog_path)
    catalog_path = Path(catalog_path)
    extraction_dir = Path(extraction_dir)
    extraction_run, documents = _verified_extraction(extraction_dir, catalog_sha256)
    data_root = _data_root(catalog_path)
    manifest_index = _source_manifest_index(
        data_root,
        catalog["snapshot_cutoff"],
        documents,
        manifest_path=extraction_run.get("manifest_path"),
        manifest_sha256=extraction_run.get("manifest_sha256"),
    )
    catalog_artifacts: dict[str, list[dict]] = defaultdict(list)
    for artifact in catalog["artifacts"]:
        if isinstance(artifact.get("artifact_key"), str):
            catalog_artifacts[artifact["artifact_key"]].append(artifact)

    grouped: dict[str, list[dict]] = defaultdict(list)
    for document in documents:
        number = _normalized(document.get("number_normalized"))
        group_key = number or f"missing:{document['document_candidate_id']}"
        grouped[group_key].append(document)

    resolved: dict[str, dict] = {}
    conflicts = []
    for group_key, members in grouped.items():
        identity_keys: dict[tuple[str | None, ...], list[dict]] = defaultdict(list)
        for document in members:
            identity_keys[_identity_key(document)].append(document)
        complete = all(all(value is not None for value in key) for key in identity_keys)
        if not group_key.startswith("missing:") and complete:
            for identity_key, key_members in identity_keys.items():
                document_id = _stable_id("document", *identity_key)
                signatures = {_signature(document) for document in key_members}
                identity_status = (
                    "UNIQUE_NUMBER"
                    if len(members) == 1
                    else "UNIQUE_COMPOSITE_KEY"
                    if len(identity_keys) > 1
                    else "EXACT_DUPLICATE"
                    if len(signatures) == 1
                    else "COMPOSITE_KEY_MATCH"
                )
                content_identity_status, content_identity_proof = _content_identity_proof(
                    key_members,
                    catalog_artifacts,
                    manifest_index,
                    data_root,
                    catalog_sha256,
                )
                preferred_candidate_id = content_identity_proof.get("canonical_candidate_id")
                # Ưu tiên bản có toàn văn trước tiêu chí trình bày metadata.
                key_members.sort(
                    key=lambda doc: (
                        doc["document_candidate_id"] != preferred_candidate_id
                        if preferred_candidate_id
                        else False,
                        not bool(doc.get("has_embedded_fulltext")),
                        bool(re.search(r"\s/\s|\s/|/\s", doc.get("number_raw") or "")),
                        -(
                            int(doc["external_id"])
                            if (doc.get("external_id") or "").isdigit()
                            else 0
                        ),
                    )
                )
                content_identity_proof["canonical_candidate_id"] = key_members[0][
                    "document_candidate_id"
                ]
                for index, document in enumerate(key_members):
                    resolved[document["document_candidate_id"]] = {
                        "document_id": document_id,
                        "canonical_key": _canonical_key(identity_key),
                        "identity_status": identity_status,
                        "is_canonical": index == 0,
                        "content_identity_status": content_identity_status,
                        "content_identity_proof": content_identity_proof,
                    }
            continue

        reason = "MISSING_NUMBER" if group_key.startswith("missing:") else "INCOMPLETE_LEGAL_KEY"
        candidates = []
        for document in members:
            document_id = _stable_id("document", "unresolved", document["document_candidate_id"])
            resolved[document["document_candidate_id"]] = {
                "document_id": document_id,
                "canonical_key": None,
                "identity_status": "CONFLICT_UNRESOLVED",
                "is_canonical": False,
            }
            candidates.append(_conflict_candidate(document, document_id))
        conflicts.append(
            {
                "conflict_id": _stable_id("identity-conflict", group_key),
                "number_normalized": None if group_key.startswith("missing:") else group_key,
                "resolution_status": "CANDIDATE",
                "reason": reason,
                "candidates": candidates,
            }
        )

    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    names = (
        "documents.jsonl",
        "external_aliases.jsonl",
        "identity_conflicts.jsonl",
        "static_alias_candidates.jsonl",
    )
    temporary_paths: dict[str, Path] = {}
    files = {}
    counts = {
        "documents": len(documents),
        "external_aliases": len(documents),
        "identity_conflicts": len(conflicts),
        "static_alias_candidates": 0,
    }
    started_at = _utc_now()
    identity_run_id = str(uuid.uuid4())

    try:
        for name in names:
            file = tempfile.NamedTemporaryFile(  # noqa: SIM115 - được đóng trong khối finally
                "w", encoding="utf-8", dir=output_dir, delete=False
            )
            files[name] = file
            temporary_paths[name] = Path(file.name)

        for document in documents:
            resolution = resolved[document["document_candidate_id"]]
            _write_line(files["documents.jsonl"], document | resolution)
            _write_line(
                files["external_aliases.jsonl"],
                {
                    "alias_id": _stable_id(
                        "alias",
                        "document",
                        "vbpl",
                        document.get("external_id"),
                        document.get("artifact_id"),
                    ),
                    "entity_type": "document",
                    "entity_id": resolution["document_id"],
                    "source": "vbpl",
                    "external_id": document.get("external_id"),
                    "external_label": document.get("number_raw"),
                    "artifact_id": document.get("artifact_id"),
                    "artifact_locator": document.get("artifact_locator"),
                    "verification_status": "SOURCE_ASSERTION",
                },
            )
        for conflict in conflicts:
            _write_line(files["identity_conflicts.jsonl"], conflict)

        for artifact in catalog["artifacts"]:
            if artifact["source"] == "vbpl" or not isinstance(artifact.get("document_key"), str):
                continue
            number = _normalized(artifact["document_key"])
            candidate_ids = sorted(
                {
                    resolved[document["document_candidate_id"]]["document_id"]
                    for document in grouped.get(number or "", [])
                }
            )
            match_status = (
                "CANDIDATE_UNIQUE_NUMBER"
                if len(candidate_ids) == 1
                else "AMBIGUOUS_NUMBER"
                if candidate_ids
                else "NO_VBPL_NUMBER_MATCH"
            )
            _write_line(
                files["static_alias_candidates.jsonl"],
                {
                    "candidate_id": _stable_id("static-alias-candidate", artifact["artifact_key"]),
                    "artifact_key": artifact["artifact_key"],
                    "source": artifact["source"],
                    "source_url": artifact["url"],
                    "locator": artifact.get("locator"),
                    "role": artifact.get("role"),
                    "document_key_raw": artifact["document_key"],
                    "document_key_normalized": number,
                    "candidate_document_ids": candidate_ids,
                    "match_status": match_status,
                    "verification_status": "CANDIDATE",
                },
            )
            counts["static_alias_candidates"] += 1

        for file in files.values():
            file.flush()
            os.fsync(file.fileno())
            file.close()
        files.clear()
        for name, temporary_path in temporary_paths.items():
            temporary_path.replace(output_dir / name)
    finally:
        for file in files.values():
            file.close()
        for path in temporary_paths.values():
            if path.exists():
                path.unlink()

    output_sha256 = {name: _sha256(output_dir / name) for name in names}
    run = {
        "schema_version": 1,
        "identity_run_id": identity_run_id,
        "snapshot_cutoff": catalog["snapshot_cutoff"],
        "catalog_path": Path(catalog_path).as_posix(),
        "catalog_sha256": catalog_sha256,
        "scope_config_sha256": catalog["catalog_lineage"]["scope_config_sha256"],
        "extraction_dir": extraction_dir.as_posix(),
        "input_extraction_run_id": extraction_run.get("extraction_run_id"),
        "input_documents_sha256": extraction_run["output_sha256"]["documents.jsonl"],
        "started_at": started_at,
        "ended_at": _utc_now(),
        "status": "SUCCEEDED",
        "counts": counts,
        "output_sha256": output_sha256,
    }
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=output_dir, delete=False) as file:
        json.dump(run, file, ensure_ascii=False, indent=2)
        file.write("\n")
        file.flush()
        os.fsync(file.fileno())
        temporary_run = Path(file.name)
    temporary_run.replace(output_dir / "run.json")
    return run


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("catalog")
    parser.add_argument("extraction_dir")
    parser.add_argument("output_dir")
    args = parser.parse_args(argv)
    try:
        result = resolve_identity(args.catalog, args.extraction_dir, args.output_dir)
    except (OSError, ValueError) as error:
        parser.exit(1, f"error: {error}\n")
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
