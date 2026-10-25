"""Trích xuất các khẳng định VBPL có thể kiểm toán từ ảnh chụp thô đã xác minh."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import tempfile
import unicodedata
import uuid
from datetime import UTC, date, datetime
from html.parser import HTMLParser
from pathlib import Path

from labor_law_rag.ingestion.acquire import _normalize_document_key, load_catalog
from labor_law_rag.parsing.source_text import visible_html_text


class ExtractionValidationError(ValueError):
    """Ảnh chụp thô chưa sẵn sàng cho quá trình trích xuất xác định."""


_VIETNAMESE_DATE = re.compile(
    r"\bngày\s+(\d{1,2})\s+tháng\s+(\d{1,2})\s+năm\s+(\d{4})\b",
    re.IGNORECASE,
)


class _HtmlText(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []

    def handle_data(self, data: str) -> None:
        self.parts.append(data)


def _has_visible_html_text(content: str) -> bool:
    return bool(visible_html_text(content))


def _utc_now() -> str:
    return datetime.now(UTC).isoformat()


def _sha256(path: Path) -> str:
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def _stable_id(prefix: str, *parts: object) -> str:
    value = "\x1f".join("" if part is None else str(part) for part in parts)
    return f"{prefix}:{hashlib.sha256(value.encode()).hexdigest()}"


def _text(value: object) -> str | None:
    if not isinstance(value, str):
        return None
    normalized = " ".join(unicodedata.normalize("NFKC", value).split())
    return normalized or None


def _number(value: object) -> str | None:
    normalized = _text(value)
    return normalized.upper() if normalized else None


def _date(value: object) -> str | None:
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        return datetime.fromisoformat(value).date().isoformat()
    except ValueError:
        return None


def _header_issue_date(content: str) -> tuple[str, str] | None:
    parser = _HtmlText()
    parser.feed(content)
    parser.close()
    header = _text("".join(parser.parts))
    match = _VIETNAMESE_DATE.search((header or "")[:2000])
    if not match:
        return None
    day, month, year = map(int, match.groups())
    try:
        normalized = date(year, month, day).isoformat()
    except ValueError:
        return None
    return match.group(), normalized


def _name(value: object) -> str | None:
    return _text(value.get("name")) if isinstance(value, dict) else None


def _write_line(file, value: dict) -> None:
    file.write(json.dumps(value, ensure_ascii=False, separators=(",", ":")))
    file.write("\n")


def _verified_artifacts(
    catalog: dict, manifest: dict, catalog_sha256: str, *, allow_partial: bool = False
) -> list[tuple[dict, dict]]:
    runs = manifest.get("processing_runs")
    if not isinstance(runs, list) or not runs:
        raise ExtractionValidationError("manifest has no processing run")
    run = runs[-1]
    if (
        run.get("catalog_sha256") != catalog_sha256
        or manifest.get("catalog_sha256", catalog_sha256) != catalog_sha256
        or manifest.get("active_catalog_sha256", catalog_sha256) != catalog_sha256
    ):
        raise ExtractionValidationError("manifest catalog hash mismatch")

    latest = {
        (item.get("artifact_key"), item.get("source_url")): item
        for item in manifest.get("artifacts", [])
    }
    verified = []
    for artifact in catalog["artifacts"]:
        if artifact["source"] != "vbpl":
            continue
        record = latest.get((artifact["artifact_key"], artifact["url"]))
        if not record or record.get("quality_status") != "PASSED":
            if allow_partial:
                continue
            raise ExtractionValidationError(f"artifact is not verified: {artifact['artifact_key']}")
        if not Path(record.get("storage_path", "")).is_file():
            if allow_partial:
                continue
            raise ExtractionValidationError(f"artifact file is missing: {artifact['artifact_key']}")
        verified.append((artifact, record))
    return verified


def extract_vbpl(
    catalog_path: str | Path,
    manifest_path: str | Path,
    output_dir: str | Path,
    *,
    artifact_keys: set[str] | None = None,
) -> dict:
    """Trích xuất các khẳng định nguồn mà không phân giải định danh hoặc hiệu lực pháp lý."""

    catalog, catalog_sha256 = load_catalog(catalog_path)
    manifest_path = Path(manifest_path)
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if manifest.get("snapshot_cutoff") != catalog["snapshot_cutoff"]:
        raise ExtractionValidationError("catalog and manifest snapshot_cutoff differ")

    verified = _verified_artifacts(catalog, manifest, catalog_sha256, allow_partial=True)
    available_keys = {artifact["artifact_key"] for artifact, _ in verified}
    catalog_keys = {a["artifact_key"] for a in catalog["artifacts"] if a["source"] == "vbpl"}
    if unknown := set(artifact_keys or ()) - catalog_keys:
        raise ExtractionValidationError(f"unknown VBPL artifact keys: {sorted(unknown)}")
    requested_keys = artifact_keys or catalog_keys
    gaps = [
        {"artifact_key": key, "reason": "MISSING_VALID_RAW"}
        for key in sorted(requested_keys - available_keys)
    ]
    selected = [
        pair for pair in verified if not artifact_keys or pair[0]["artifact_key"] in artifact_keys
    ]

    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    output_names = (
        "documents.jsonl",
        "source_assertions.jsonl",
        "relation_assertions.jsonl",
        "attachment_assertions.jsonl",
        "collection_gaps.jsonl",
    )
    temporary_paths: dict[str, Path] = {}
    files = {}
    counts = {"documents": 0, "source_assertions": 0, "relations": 0, "attachments": 0}
    started_at = _utc_now()
    extraction_run_id = str(uuid.uuid4())

    try:
        for name in output_names:
            file = tempfile.NamedTemporaryFile(  # noqa: SIM115 - được đóng trong khối finally
                "w", encoding="utf-8", dir=output_dir, delete=False
            )
            files[name] = file
            temporary_paths[name] = Path(file.name)

        for gap in gaps:
            _write_line(files["collection_gaps.jsonl"], gap)

        for artifact, record in selected:
            raw_bytes = Path(record["storage_path"]).read_bytes()
            if hashlib.sha256(raw_bytes).hexdigest() != record.get("sha256") or len(
                raw_bytes
            ) != record.get("byte_size"):
                raise ExtractionValidationError(
                    f"artifact checksum or byte_size mismatch: {artifact['artifact_key']}"
                )
            payload = json.loads(raw_bytes)
            if not isinstance(payload, dict) or payload.get("success") is not True:
                raise ExtractionValidationError(f"invalid VBPL payload: {artifact['artifact_key']}")
            data = payload.get("data")
            if not isinstance(data, dict) or not data.get("id") or not data.get("title"):
                raise ExtractionValidationError(f"invalid VBPL payload: {artifact['artifact_key']}")

            external_id = str(data["id"])
            if external_id != str(artifact["source_id"]):
                raise ExtractionValidationError(
                    f"VBPL source_id mismatch: {artifact['artifact_key']}"
                )
            if _normalize_document_key(data.get("docNum")) != _normalize_document_key(
                artifact["document_key"]
            ):
                raise ExtractionValidationError(
                    f"VBPL document key mismatch: {artifact['artifact_key']}"
                )
            subject_id = f"vbpl:{external_id}"
            document_content = data.get("documentContent")
            raw_content = (
                document_content.get("content") if isinstance(document_content, dict) else None
            )
            content = (
                raw_content
                if isinstance(raw_content, str) and _has_visible_html_text(raw_content)
                else None
            )
            has_fulltext = content is not None
            issue_date_raw = data.get("issueDate")
            issue_date_assertion_raw = issue_date_raw
            issue_date = _date(issue_date_raw)
            issue_date_locator = "$.data.issueDate"
            if issue_date_raw is None and content is not None:
                header_date = _header_issue_date(content)
                if header_date is not None:
                    _, issue_date = header_date
                    issue_date_assertion_raw = content
                    issue_date_locator = "$.data.documentContent.content"
            issuer_raw = data.get("agencyName") or _name(data.get("organization"))
            issuer_locator = (
                "$.data.agencyName" if data.get("agencyName") else "$.data.organization.name"
            )
            document = {
                "document_candidate_id": subject_id,
                "source": "vbpl",
                "external_id": external_id,
                "artifact_id": record["artifact_id"],
                "artifact_locator": "$.data",
                "number_raw": data.get("docNum"),
                "number_normalized": _number(data.get("docNum")),
                "title": _text(data.get("title")),
                "type_raw": _name(data.get("docType")),
                "issuer_name_raw": issuer_raw,
                "issue_date_raw": issue_date_raw,
                "issue_date": issue_date,
                "publication_date_raw": data.get("publicDate"),
                "publication_date": _date(data.get("publicDate")),
                "effective_from_raw": data.get("effFrom"),
                "effective_from": _date(data.get("effFrom")),
                "effective_to_raw": data.get("effTo"),
                "effective_to": _date(data.get("effTo")),
                "effectivity_status_raw": _name(data.get("effStatus")),
                "language": _text(data.get("lang")),
                "has_embedded_fulltext": has_fulltext,
                "content_sha256": (
                    hashlib.sha256(content.encode()).hexdigest() if content is not None else None
                ),
                "content_locator": "$.data.documentContent.content" if has_fulltext else None,
                "content_text_sha256": (
                    hashlib.sha256(visible_html_text(content).encode()).hexdigest()
                    if content is not None
                    else None
                ),
            }
            _write_line(files["documents.jsonl"], document)
            counts["documents"] += 1

            fields = (
                ("number", data.get("docNum"), _number(data.get("docNum")), "$.data.docNum"),
                ("title", data.get("title"), _text(data.get("title")), "$.data.title"),
                (
                    "document_type",
                    _name(data.get("docType")),
                    _name(data.get("docType")),
                    "$.data.docType.name",
                ),
                ("issuer_name", issuer_raw, _text(issuer_raw), issuer_locator),
                (
                    "issue_date",
                    issue_date_assertion_raw,
                    issue_date,
                    issue_date_locator,
                ),
                (
                    "publication_date",
                    data.get("publicDate"),
                    _date(data.get("publicDate")),
                    "$.data.publicDate",
                ),
                (
                    "effective_from",
                    data.get("effFrom"),
                    _date(data.get("effFrom")),
                    "$.data.effFrom",
                ),
                ("effective_to", data.get("effTo"), _date(data.get("effTo")), "$.data.effTo"),
                (
                    "effectivity_status",
                    _name(data.get("effStatus")),
                    _name(data.get("effStatus")),
                    "$.data.effStatus.name",
                ),
            )
            for field, raw_value, normalized_value, locator in fields:
                if raw_value is None:
                    continue
                assertion = {
                    "assertion_id": _stable_id("assertion", record["artifact_id"], locator),
                    "subject_type": "external_document",
                    "subject_id": subject_id,
                    "field": field,
                    "raw_value": raw_value,
                    "normalized_value": normalized_value,
                    "artifact_id": record["artifact_id"],
                    "artifact_locator": locator,
                    "observed_at": record["retrieved_at"],
                }
                _write_line(files["source_assertions.jsonl"], assertion)
                counts["source_assertions"] += 1

            for index, reference in enumerate(data.get("references") or []):
                target = reference.get("targetDocument") or {}
                relation = {
                    "assertion_id": _stable_id(
                        "relation", record["artifact_id"], reference.get("id"), index
                    ),
                    "source_subject_id": subject_id,
                    "target_subject_id": f"vbpl:{target['id']}" if target.get("id") else None,
                    "relation_type_raw": reference.get("referenceType"),
                    "reference_provisions_raw": reference.get("referenceProvisions"),
                    "is_root_document_raw": reference.get("isRootDocument"),
                    "is_consolidated_document_raw": reference.get("isConsolidatedDocument"),
                    "target_number_raw": target.get("docNum"),
                    "target_title_raw": target.get("title"),
                    "artifact_id": record["artifact_id"],
                    "artifact_locator": f"$.data.references[{index}]",
                    "verification_status": "SOURCE_ASSERTION",
                }
                _write_line(files["relation_assertions.jsonl"], relation)
                counts["relations"] += 1

            for index, attachment in enumerate(data.get("documentRelatedList") or []):
                assertion = {
                    "assertion_id": _stable_id(
                        "attachment", record["artifact_id"], attachment.get("id"), index
                    ),
                    "subject_id": subject_id,
                    "external_id": attachment.get("id"),
                    "file_name_raw": attachment.get("fileName"),
                    "file_title_raw": attachment.get("fileTitle"),
                    "attachment_type_raw": attachment.get("relatedType"),
                    "display_order_raw": attachment.get("fileOrder"),
                    "artifact_id": record["artifact_id"],
                    "artifact_locator": f"$.data.documentRelatedList[{index}]",
                    "verification_status": "SOURCE_ASSERTION",
                }
                _write_line(files["attachment_assertions.jsonl"], assertion)
                counts["attachments"] += 1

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

    outputs = {name: _sha256(output_dir / name) for name in output_names}
    run = {
        "schema_version": 1,
        "extraction_run_id": extraction_run_id,
        "snapshot_cutoff": catalog["snapshot_cutoff"],
        "catalog_path": Path(catalog_path).as_posix(),
        "catalog_sha256": catalog_sha256,
        "manifest_path": manifest_path.as_posix(),
        "manifest_sha256": _sha256(manifest_path),
        "input_processing_run_id": manifest["processing_runs"][-1]["processing_run_id"],
        "started_at": started_at,
        "ended_at": _utc_now(),
        "status": "SUCCEEDED",
        "collection_status": "PARTIAL" if gaps else "SUCCEEDED",
        "selected_artifacts": len(selected),
        "counts": counts,
        "output_sha256": outputs,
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
    parser.add_argument("manifest")
    parser.add_argument("output_dir")
    parser.add_argument("--artifact", action="append", dest="artifact_keys")
    args = parser.parse_args(argv)
    try:
        result = extract_vbpl(
            args.catalog,
            args.manifest,
            args.output_dir,
            artifact_keys=set(args.artifact_keys or []),
        )
    except (OSError, ValueError) as error:
        parser.exit(1, f"error: {error}\n")
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
