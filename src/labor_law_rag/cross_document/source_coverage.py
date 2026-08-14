"""Đối soát coverage nguồn chính thống bằng Pháp điển và artifact đã thu thập."""

from __future__ import annotations

import argparse
import json
import re
from collections import Counter, defaultdict
from datetime import UTC, datetime
from html.parser import HTMLParser
from pathlib import Path
from zipfile import ZipFile

from labor_law_rag.cross_document.action_targets import _DOCUMENT_NUMBER, _normalized_number
from labor_law_rag.ingestion.acquire import load_catalog
from labor_law_rag.parsing.vbpl import _sha256, _write_line


class SourceCoverageError(ValueError):
    """Đầu vào coverage thiếu artifact chính thức hoặc không còn khớp checksum."""


_TOPICS = {
    "2.1": "Bảo hiểm xã hội",
    "20.1": "Giáo dục nghề nghiệp",
    "20.2": "Lao động",
    "20.3": "Người lao động Việt Nam đi làm việc ở nước ngoài theo hợp đồng",
    "20.4": "Việc làm",
    "20.5": "An toàn, vệ sinh lao động",
    "36.1": "Công đoàn",
    "39.13": "Xử lý vi phạm hành chính",
}
_TOPIC_HEADER = re.compile(r"Đề mục\s+([0-9]+\.[0-9]+)\s*<br\s*/?>\s*([^<\r\n]+)", re.IGNORECASE)
_ITEM_ID = re.compile(r"[?&]ItemID=([0-9]+)", re.IGNORECASE)
_VBPL_ID = re.compile(r"/doc/([^/?#]+)")
_PHAPLUAT_ID = re.compile(r"[?&]docGUId=([^&#]+)", re.IGNORECASE)
_PHAPLUAT_SOURCE = {
    "source_url": "https://phapluat.gov.vn/",
    "access": "public_ungated",
    "license": "not_declared",
    "revision": None,
    "limitations": [
        "Chỉ dùng khi Pháp điển và artifact Công báo chưa phủ.",
        "Không tự xác lập hiệu lực hay benchmark gold.",
    ],
    "allowed_hosts": ["phapluat.gov.vn"],
    "max_bytes": 104857600,
    "timeout": 60,
    "request_delay_seconds": 0.1,
}


class _CitationParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.citations: list[dict[str, str]] = []
        self.notes: list[str] = []
        self._href: str | None = None
        self._text: list[str] = []
        self._note_text: list[str] | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag.casefold() == "p" and "pghichu" in (dict(attrs).get("class") or "").casefold():
            self._note_text = []
        if tag.casefold() != "a":
            return
        href = dict(attrs).get("href") or ""
        if _ITEM_ID.search(href):
            self._href = href
            self._text = []

    def handle_data(self, data: str) -> None:
        if self._href is not None:
            self._text.append(data)
        if self._note_text is not None:
            self._note_text.append(data)

    def handle_endtag(self, tag: str) -> None:
        if tag.casefold() == "p" and self._note_text is not None:
            note = " ".join("".join(self._note_text).split())
            if note:
                self.notes.append(note)
            self._note_text = None
        if tag.casefold() != "a" or self._href is None:
            return
        item_id = _ITEM_ID.search(self._href)
        if item_id:
            self.citations.append(
                {
                    "document_id": item_id.group(1),
                    "href": self._href,
                    "text": " ".join("".join(self._text).split()),
                }
            )
        self._href = None
        self._text = []


def _load_json(path: Path, label: str) -> dict:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise SourceCoverageError(f"invalid {label}: {path}") from error
    if not isinstance(value, dict):
        raise SourceCoverageError(f"invalid {label}: {path}")
    return value


def _manifest_records(manifest: dict) -> dict[str, dict]:
    records = {}
    for record in manifest.get("artifacts", []):
        if isinstance(record, dict) and record.get("quality_status") == "PASSED":
            records[record.get("artifact_key")] = record
    return records


def _verified_record(records: dict[str, dict], artifact_key: str) -> dict:
    record = records.get(artifact_key)
    if not isinstance(record, dict):
        raise SourceCoverageError(f"missing PASSED artifact: {artifact_key}")
    path = Path(record.get("storage_path", ""))
    expected = record.get("sha256")
    if not path.is_file() or not isinstance(expected, str) or _sha256(path) != expected:
        raise SourceCoverageError(f"artifact checksum mismatch: {artifact_key}")
    return record


def _verify_portal_document(record: dict, document_id: str) -> None:
    try:
        payload = json.loads(Path(record["storage_path"]).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise SourceCoverageError(f"invalid official portal artifact: {document_id}") from error
    data = payload.get("data") if isinstance(payload, dict) else None
    if (
        not isinstance(payload, dict)
        or payload.get("success") is not True
        or not isinstance(data, dict)
    ):
        raise SourceCoverageError(f"unsuccessful official portal artifact: {document_id}")
    if str(data.get("docGUId")) != document_id:
        raise SourceCoverageError(f"official portal document ID mismatch: {document_id}")


def _phapdien_support(
    zip_path: Path, artifact: dict, record: dict
) -> tuple[dict, dict, list[dict]]:
    support_by_id: dict[str, list[dict]] = defaultdict(list)
    support_by_number: dict[str, list[dict]] = defaultdict(list)
    topic_stats = []
    with ZipFile(zip_path) as archive:
        topic_files = {}
        for member in archive.namelist():
            if not member.startswith("demuc/") or not member.endswith(".html"):
                continue
            text = archive.read(member).decode("utf-8-sig", errors="replace")
            header = _TOPIC_HEADER.search(text)
            if header and header.group(1) in _TOPICS:
                topic_files[header.group(1)] = (member, header.group(2).strip(), text)

        if set(topic_files) != set(_TOPICS):
            missing = sorted(set(_TOPICS) - set(topic_files))
            raise SourceCoverageError(f"missing Pháp điển topics: {missing}")

        for code, expected_title in _TOPICS.items():
            member, title, text = topic_files[code]
            if title.casefold() != expected_title.casefold():
                raise SourceCoverageError(f"unexpected Pháp điển topic title: {code} {title}")
            parser = _CitationParser()
            parser.feed(text)
            unique = {}
            for citation in parser.citations:
                unique.setdefault(citation["document_id"], citation)
            for document_id, citation in unique.items():
                support_by_id[document_id].append(
                    {
                        "source": "phapdien",
                        "artifact_key": artifact["artifact_key"],
                        "artifact_sha256": record["sha256"],
                        "match_basis": "PHAPDIEN_TOPIC_ITEM_ID",
                        "topic_code": code,
                        "topic_title": title,
                        "zip_member": member,
                        "cited_href": citation["href"],
                        "cited_text": citation["text"],
                    }
                )
            unique_numbers = {}
            for note in parser.notes:
                for number in _DOCUMENT_NUMBER.findall(note):
                    normalized = _normalized_number(number)
                    if normalized:
                        unique_numbers.setdefault(normalized, note)
            for number, note in unique_numbers.items():
                support_by_number[number].append(
                    {
                        "source": "phapdien",
                        "artifact_key": artifact["artifact_key"],
                        "artifact_sha256": record["sha256"],
                        "match_basis": "PHAPDIEN_TOPIC_UNIQUE_DOCUMENT_NUMBER",
                        "topic_code": code,
                        "topic_title": title,
                        "zip_member": member,
                        "source_span": note,
                    }
                )
            topic_stats.append(
                {
                    "topic_code": code,
                    "topic_title": title,
                    "zip_member": member,
                    "citation_document_ids": len(unique),
                    "citation_document_numbers": len(unique_numbers),
                    "source_status": "AVAILABLE" if unique else "EMPTY_OFFICIAL_TOPIC",
                }
            )
    return support_by_id, support_by_number, topic_stats


def _secondary_support(
    vbpl_artifacts: list[dict], catalogs: list[dict], records: dict[str, dict]
) -> tuple[dict, list[str]]:
    by_id = {}
    by_number: dict[str, list[dict]] = defaultdict(list)
    for artifact in vbpl_artifacts:
        match = _VBPL_ID.search(artifact.get("url", ""))
        if match:
            by_id[match.group(1)] = artifact
        number = _normalized_number(artifact.get("document_key"))
        if number:
            by_number[number].append(artifact)

    support: dict[str, list[dict]] = defaultdict(list)
    ambiguous = []
    for catalog in catalogs:
        for artifact in catalog.get("artifacts", []):
            if artifact.get("source") == "vbpl":
                continue
            record = records.get(artifact.get("artifact_key"))
            if not isinstance(record, dict):
                continue
            target = None
            match_basis = "UNIQUE_DOCUMENT_NUMBER"
            if artifact.get("source") == "phapluat":
                match = _PHAPLUAT_ID.search(artifact.get("url", ""))
                target = by_id.get(match.group(1)) if match else None
                match_basis = "OFFICIAL_PORTAL_DOCUMENT_ID"
            else:
                number = _normalized_number(artifact.get("document_key"))
                candidates = by_number.get(number, []) if number else []
                if len(candidates) == 1:
                    target = candidates[0]
                elif len(candidates) > 1:
                    ambiguous.append(artifact["artifact_key"])
            if target is None:
                continue
            record = _verified_record(records, artifact["artifact_key"])
            if artifact.get("source") == "phapluat":
                _verify_portal_document(record, _PHAPLUAT_ID.search(artifact["url"]).group(1))
            document_id = _VBPL_ID.search(target["url"]).group(1)
            support[document_id].append(
                {
                    "source": artifact["source"],
                    "artifact_key": artifact["artifact_key"],
                    "artifact_sha256": record["sha256"],
                    "match_basis": match_basis,
                    "locator": artifact.get("locator", artifact["url"]),
                    "role": artifact.get("role"),
                }
            )
    return support, sorted(set(ambiguous))


def build_source_coverage(
    catalog_path: str | Path,
    manifest_path: str | Path,
    output_dir: str | Path,
    *,
    supplemental_catalog_path: str | Path | None = None,
    supplemental_manifest_path: str | Path | None = None,
    include_relation_fallbacks: bool = False,
) -> dict:
    """Lập coverage nguồn; kết quả không tự cấp quyền dùng làm căn cứ quy phạm."""

    if bool(supplemental_catalog_path) != bool(supplemental_manifest_path):
        raise SourceCoverageError("supplemental catalog and manifest must be provided together")
    catalog_path = Path(catalog_path)
    manifest_path = Path(manifest_path)
    output_dir = Path(output_dir)
    catalog, catalog_sha256 = load_catalog(catalog_path)
    manifest = _load_json(manifest_path, "source manifest")
    if manifest.get("snapshot_cutoff") != catalog["snapshot_cutoff"]:
        raise SourceCoverageError("primary snapshot_cutoff mismatch")

    catalogs = [catalog]
    supplemental = None
    records = _manifest_records(manifest)
    input_sha256 = {
        "catalog": catalog_sha256,
        "manifest": _sha256(manifest_path),
    }
    if supplemental_catalog_path and supplemental_manifest_path:
        supplemental_catalog_path = Path(supplemental_catalog_path)
        supplemental_manifest_path = Path(supplemental_manifest_path)
        supplemental, supplemental_sha256 = load_catalog(supplemental_catalog_path)
        supplemental_manifest = _load_json(supplemental_manifest_path, "supplemental manifest")
        if (
            supplemental["snapshot_cutoff"] != catalog["snapshot_cutoff"]
            or supplemental_manifest.get("snapshot_cutoff") != catalog["snapshot_cutoff"]
        ):
            raise SourceCoverageError("supplemental snapshot_cutoff mismatch")
        catalogs.append(supplemental)
        records.update(_manifest_records(supplemental_manifest))
        input_sha256.update(
            {
                "supplemental_catalog": supplemental_sha256,
                "supplemental_manifest": _sha256(supplemental_manifest_path),
            }
        )

    vbpl_artifacts = [item for item in catalog["artifacts"] if item.get("source") == "vbpl"]
    phapdien = next(
        (item for item in catalog["artifacts"] if item.get("source") == "phapdien"), None
    )
    if phapdien is None:
        raise SourceCoverageError("primary catalog has no Pháp điển artifact")
    phapdien_record = _verified_record(records, phapdien["artifact_key"])
    phapdien_id_support, phapdien_number_support, topic_stats = _phapdien_support(
        Path(phapdien_record["storage_path"]), phapdien, phapdien_record
    )
    secondary_support, ambiguous = _secondary_support(vbpl_artifacts, catalogs, records)

    rows = []
    gaps = []
    status_counts = Counter()
    reason_counts: dict[str, Counter] = defaultdict(Counter)
    source_documents: dict[str, set[str]] = defaultdict(set)
    number_counts = Counter(
        _normalized_number(artifact.get("document_key")) for artifact in vbpl_artifacts
    )
    for artifact in vbpl_artifacts:
        document_id = _VBPL_ID.search(artifact["url"]).group(1)
        support = list(phapdien_id_support.get(document_id, []))
        number = _normalized_number(artifact.get("document_key"))
        existing_topics = {item["topic_code"] for item in support}
        if number and number_counts[number] == 1:
            support.extend(
                item
                for item in phapdien_number_support.get(number, [])
                if item["topic_code"] not in existing_topics
            )
        support.extend(secondary_support.get(document_id, []))
        sources = {item["source"] for item in support}
        if "phapdien" in sources or "congbao" in sources:
            status = "DIRECT_OFFICIAL_CORROBORATION"
        elif support:
            status = "OFFICIAL_FALLBACK_ONLY"
        else:
            status = "UNRESOLVED"
        row = {
            "artifact_key": artifact["artifact_key"],
            "document_id": document_id,
            "document_key": artifact.get("document_key"),
            "selection_reason": artifact.get("selection_reason"),
            "selection_verification_status": artifact.get(
                "selection_verification_status", "CANDIDATE"
            ),
            "source_coverage_status": status,
            "official_source_support": support,
            "normative_gold_eligible": False,
        }
        rows.append(row)
        status_counts[status] += 1
        reason_counts[str(artifact.get("selection_reason"))][status] += 1
        for source in sources:
            source_documents[source].add(document_id)
        if status == "UNRESOLVED":
            reason = artifact.get("selection_reason")
            priority = (
                "CRITICAL"
                if reason == "required_seed"
                else ("HIGH" if reason != "relation_candidate" else "NORMAL")
            )
            gaps.append(
                {
                    "priority": priority,
                    "artifact_key": artifact["artifact_key"],
                    "document_id": document_id,
                    "document_key": artifact.get("document_key"),
                    "selection_reason": reason,
                    "required_next_source": "CONGBAO_THEN_OFFICIAL_FALLBACK",
                    "normative_gold_eligible": False,
                }
            )

    output_dir.mkdir(parents=True, exist_ok=True)
    rows.sort(key=lambda item: item["document_id"])
    priority_order = {"CRITICAL": 0, "HIGH": 1, "NORMAL": 2}
    gaps.sort(key=lambda item: (priority_order[item["priority"]], item["document_id"]))
    for name, values in (
        ("document_source_coverage.jsonl", rows),
        ("official_source_gap_queue.jsonl", gaps),
    ):
        with (output_dir / name).open("w", encoding="utf-8") as file:
            for value in values:
                _write_line(file, value)

    existing_artifacts = list(supplemental.get("artifacts", [])) if supplemental else []
    existing_keys = {item["artifact_key"] for item in existing_artifacts}
    generated_artifacts = []
    for gap in gaps:
        if gap["priority"] == "NORMAL" and not include_relation_fallbacks:
            continue
        artifact_key = f"phapluat-{gap['document_id']}-detail"
        if artifact_key in existing_keys:
            continue
        generated_artifacts.append(
            {
                "artifact_key": artifact_key,
                "source": "phapluat",
                "document_key": gap["document_key"],
                "role": "official_fallback_record",
                "locator": (
                    f"https://phapluat.gov.vn/legal-documents/{gap['document_id']}?tabName=noidung"
                ),
                "selection_reason": f"{gap['selection_reason']}_missing_phapdien_congbao",
                "selection_verification_status": "CANDIDATE",
                "url": (
                    "https://phapluat.gov.vn/api/legal-documents/detail?"
                    f"docGUId={gap['document_id']}&tabName=tomtat"
                ),
                "expected_media_types": ["application/json"],
                "min_bytes": 100,
                "required_json_paths": [
                    "success",
                    "data.docGUId",
                    "data.docIdentity",
                    "data.docName",
                ],
                "required_text": [gap["document_id"]],
            }
        )
    fallback_catalog = {
        "schema_version": 1,
        "snapshot_cutoff": catalog["snapshot_cutoff"],
        "sources": dict(supplemental.get("sources", {})) if supplemental else {},
        "artifacts": existing_artifacts + generated_artifacts,
        "selection_provenance": {
            "coverage_report": (output_dir / "source_coverage_report.json").as_posix(),
            "policy": "Pháp điển, Công báo, rồi Cổng Pháp luật quốc gia cho gap ưu tiên cao.",
            "verification_status": "CANDIDATE_ONLY",
            "normative_gold_eligible": False,
        },
    }
    fallback_catalog["sources"].setdefault("phapluat", _PHAPLUAT_SOURCE)
    fallback_catalog_path = output_dir / "official_fallback_catalog.json"
    fallback_catalog_path.write_text(
        json.dumps(fallback_catalog, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )

    matched_by_topic: dict[str, set[str]] = defaultdict(set)
    for row in rows:
        for item in row["official_source_support"]:
            if item["source"] == "phapdien":
                matched_by_topic[item["topic_code"]].add(row["document_id"])
    for item in topic_stats:
        item["matched_vbpl_artifacts"] = len(matched_by_topic[item["topic_code"]])
    priority_scope_rows = [row for row in rows if row["selection_reason"] != "relation_candidate"]
    priority_scope_unresolved = sum(
        row["source_coverage_status"] == "UNRESOLVED" for row in priority_scope_rows
    )
    report = {
        "schema_version": 1,
        "status": "SUCCEEDED",
        "generated_at": datetime.now(UTC).isoformat(),
        "snapshot_cutoff": catalog["snapshot_cutoff"],
        "input_sha256": input_sha256,
        "selection_verification_status": "CANDIDATE_ONLY",
        "selection_coverage_status": (
            "PRIORITY_SCOPE_FULLY_SOURCE_BACKED"
            if priority_scope_unresolved == 0
            else "PRIORITY_SCOPE_HAS_GAPS"
        ),
        "normative_gold_eligible": False,
        "vbpl_artifacts": len(rows),
        "priority_scope_artifacts": len(priority_scope_rows),
        "priority_scope_unresolved": priority_scope_unresolved,
        "coverage_status_counts": dict(sorted(status_counts.items())),
        "coverage_by_selection_reason": {
            reason: dict(sorted(counts.items())) for reason, counts in sorted(reason_counts.items())
        },
        "documents_by_supporting_source": {
            source: len(ids) for source, ids in sorted(source_documents.items())
        },
        "phapdien_topics": topic_stats,
        "ambiguous_secondary_artifacts": ambiguous,
        "unresolved_artifacts": len(gaps),
        "unresolved_by_priority": dict(sorted(Counter(item["priority"] for item in gaps).items())),
        "official_fallback_catalog": fallback_catalog_path.as_posix(),
        "official_fallback_catalog_artifacts": len(fallback_catalog["artifacts"]),
        "new_official_fallback_candidates": len(generated_artifacts),
        "include_relation_fallbacks": include_relation_fallbacks,
    }
    (output_dir / "source_coverage_report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("catalog")
    parser.add_argument("manifest")
    parser.add_argument("output_dir")
    parser.add_argument("--supplemental-catalog")
    parser.add_argument("--supplemental-manifest")
    parser.add_argument(
        "--include-relation-fallbacks",
        action="store_true",
        help="Đưa cả relation_candidate mức NORMAL vào catalog fallback.",
    )
    args = parser.parse_args(argv)
    report = build_source_coverage(
        args.catalog,
        args.manifest,
        args.output_dir,
        supplemental_catalog_path=args.supplemental_catalog,
        supplemental_manifest_path=args.supplemental_manifest,
        include_relation_fallbacks=args.include_relation_fallbacks,
    )
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
