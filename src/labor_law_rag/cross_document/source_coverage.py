"""Đối soát ba cụm domain với nguồn pháp lý chính thức."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import uuid
from collections import Counter, defaultdict
from datetime import UTC, datetime
from html.parser import HTMLParser
from pathlib import Path
from zipfile import ZipFile

from labor_law_rag.ingestion.acquire import _valid_source_record, load_catalog
from labor_law_rag.parsing.source_text import visible_html_text
from labor_law_rag.temporal.review_resolution import (
    ReviewResolutionError,
    application_marker,
    load_resolution,
)


class SourceCoverageError(ValueError):
    """Đầu vào coverage không còn khớp snapshot hoặc provenance."""


_TOPICS = {"2.1": "Bảo hiểm xã hội", "20.2": "Lao động", "20.4": "Việc làm"}
_COVERAGE_STATUSES = frozenset(
    {"DIRECT_OFFICIAL_CORROBORATION", "OFFICIAL_FALLBACK_ONLY", "UNRESOLVED"}
)
_CORROBORATING_SOURCES = frozenset({"congbao", "chinhphu", "moit", "vbpl_files"})
_GAP_DECISION_FIELDS = (
    "resolution_decision",
    "unresolved_reason",
    "reviewer",
    "decided_at",
)
_ITEM_ID = re.compile(r"[?&]ItemID=([0-9]+)", re.IGNORECASE)
_GENERIC_DOCUMENT_KEYS = {"khongso", "khôngsố"}
_FULLTEXT_ROLES = frozenset(
    {
        "official_fulltext_attachment",
        "official_companion_fulltext",
        "official_fallback_fulltext",
        "official_publication_pdf",
        "signed_publication_pdf",
        "official_consolidated_text",
    }
)


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as file:
        for chunk in iter(lambda: file.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _load_json(path: str | Path, label: str) -> dict:
    try:
        value = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise SourceCoverageError(f"invalid {label}: {path}") from error
    if not isinstance(value, dict):
        raise SourceCoverageError(f"{label} must be an object")
    return value


def _load_scope(path: str | Path) -> tuple[dict, str]:
    scope_path = Path(path)
    scope = _load_json(scope_path, "scope config")
    if scope.get("schema_version") != 2:
        raise SourceCoverageError("scope config schema_version must be 2")
    if scope.get("timezone") != "Asia/Ho_Chi_Minh":
        raise SourceCoverageError("scope config timezone must be Asia/Ho_Chi_Minh")
    if not isinstance(scope.get("snapshot_cutoff"), str):
        raise SourceCoverageError("scope config snapshot_cutoff is required")
    return scope, _sha256(scope_path)


def _verify_manifest(manifest_path: Path, catalog: dict, catalog_sha256: str) -> dict:
    manifest = _load_json(manifest_path, "source manifest")
    if manifest.get("schema_version") != 3 or manifest.get("status") not in {
        "SUCCEEDED",
        "PARTIAL",
        "INTERRUPTED",
    }:
        raise SourceCoverageError("source manifest must be a schema v3 collection checkpoint")
    if manifest.get("snapshot_cutoff") != catalog.get("snapshot_cutoff"):
        raise SourceCoverageError("source manifest snapshot_cutoff mismatch")
    active = manifest.get("active_catalog_sha256")
    recorded = manifest.get("catalog_sha256")
    if not isinstance(active, str) or not isinstance(recorded, str) or active != recorded:
        raise SourceCoverageError("source manifest active catalog hash is invalid")
    if active != catalog_sha256:
        raise SourceCoverageError("source manifest catalog hash mismatch")
    return manifest


def _manifest_records(manifest: dict, catalog: dict) -> dict[str, dict]:
    records = {}
    artifacts = {a["artifact_key"]: a for a in catalog["artifacts"]}
    for record in manifest.get("artifacts", []):
        if not isinstance(record, dict) or record.get("quality_status") != "PASSED":
            continue
        key = record.get("artifact_key")
        artifact = artifacts.get(key)
        if artifact is None:
            continue
        path = Path(record.get("storage_path", ""))
        checksum = record.get("sha256")
        if isinstance(key, str) and path.is_file() and isinstance(checksum, str):
            if _sha256(path) != checksum:
                raise SourceCoverageError(f"artifact checksum mismatch: {key}")
            if _valid_source_record(
                record, artifact, catalog["sources"][artifact["source"]], 100 * 1024 * 1024
            ):
                records[key] = record
    return records


def _document_key_match(left: object, right: object) -> bool:
    """Đối sánh số hiệu khác kiểu hoa thường, dấu và ký tự Đ/ D."""

    if not isinstance(left, str) or not isinstance(right, str):
        return False
    normalized = lambda value: re.sub(
        r"[^\w]+", "", value.casefold().replace("đ", "d"), flags=re.UNICODE
    )
    left_key, right_key = normalized(left), normalized(right)
    return bool(left_key) and left_key == right_key and left_key not in _GENERIC_DOCUMENT_KEYS


def _deduplicate_support(items: list[dict]) -> list[dict]:
    """Một raw artifact tại cùng locator chỉ là một nguồn đối soát."""
    unique = {}
    for item in items:
        sha = item.get("artifact_sha256")
        key = (
            item.get("source"),
            sha if isinstance(sha, str) and sha else item.get("artifact_key"),
            item.get("locator"),
        )
        unique.setdefault(key, item)
    return list(unique.values())


class _CitationParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.citations: list[dict[str, str]] = []
        self._href: str | None = None
        self._text: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag.casefold() != "a":
            return
        href = dict(attrs).get("href") or ""
        if _ITEM_ID.search(href):
            self._href, self._text = href, []

    def handle_data(self, data: str) -> None:
        if self._href is not None:
            self._text.append(data)

    def handle_endtag(self, tag: str) -> None:
        if tag.casefold() != "a" or self._href is None:
            return
        match = _ITEM_ID.search(self._href)
        if match:
            self.citations.append(
                {
                    "source_id": match.group(1),
                    "locator": self._href,
                    "source_span": " ".join("".join(self._text).split()),
                }
            )
        self._href, self._text = None, []


def _phapdien_support(path: Path, artifact: dict, record: dict) -> tuple[dict, list[dict]]:
    by_id: dict[str, list[dict]] = defaultdict(list)
    stats = []
    with ZipFile(path) as archive:
        topic_files = {}
        for member in archive.namelist():
            if not member.startswith("demuc/") or not member.endswith(".html"):
                continue
            text = archive.read(member).decode("utf-8-sig", errors="replace")
            match = re.search(
                r"Đề mục\s+([0-9]+\.[0-9]+)\s*<br\s*/?>\s*([^<\r\n]+)", text, re.IGNORECASE
            )
            if match and match.group(1) in _TOPICS:
                topic_files[match.group(1)] = (member, match.group(2).strip(), text)
        for code, title in _TOPICS.items():
            if code not in topic_files:
                stats.append({"topic_code": code, "topic_title": title, "source_status": "MISSING"})
                continue
            member, _actual_title, text = topic_files[code]
            parser = _CitationParser()
            parser.feed(text)
            unique = {item["source_id"]: item for item in parser.citations}
            for source_id, citation in unique.items():
                by_id[source_id].append(
                    {
                        "source": "phapdien",
                        "artifact_key": artifact["artifact_key"],
                        "artifact_sha256": record["sha256"],
                        "topic_code": code,
                        "topic_title": title,
                        "match_basis": "PHAPDIEN_TOPIC_ITEM_ID",
                        "source_span": citation["source_span"],
                        "locator": citation["locator"],
                    }
                )
            stats.append(
                {
                    "topic_code": code,
                    "topic_title": title,
                    "zip_member": member,
                    "citation_document_ids": len(unique),
                    "source_status": "AVAILABLE" if unique else "EMPTY_OFFICIAL_TOPIC",
                }
            )
    return by_id, stats


def _load_gap_decisions(
    path: str | Path | None, snapshot_cutoff: str, catalog_sha256: str
) -> dict[str, dict]:
    """Đọc quyết định gap đã khóa theo snapshot và catalog hiện tại."""

    if path is None:
        return {}
    data = _load_json(path, "source gap decisions")
    if (
        data.get("schema_version") != 1
        or data.get("snapshot_cutoff") != snapshot_cutoff
        or data.get("catalog_sha256") != catalog_sha256
        or not isinstance(data.get("decisions"), list)
    ):
        raise SourceCoverageError("source gap decisions do not match the snapshot")

    decisions: dict[str, dict] = {}
    for index, decision in enumerate(data["decisions"]):
        if not isinstance(decision, dict):
            raise SourceCoverageError(f"source gap decision {index} must be an object")
        artifact_key = decision.get("artifact_key")
        if not isinstance(artifact_key, str) or not artifact_key:
            raise SourceCoverageError(f"source gap decision {index} has invalid artifact_key")
        if artifact_key in decisions:
            raise SourceCoverageError(f"duplicate source gap decision: {artifact_key}")
        if decision.get("resolution_decision") != "RETAIN_CORPUS_ONLY":
            raise SourceCoverageError(f"unsupported source gap decision: {artifact_key}")
        if decision.get("unresolved_reason") != "NO_DIRECT_OFFICIAL_SOURCE_FOUND":
            raise SourceCoverageError(f"unsupported unresolved reason: {artifact_key}")
        for field in ("reviewer", "decided_at"):
            value = decision.get(field)
            if not isinstance(value, str) or not value.strip():
                raise SourceCoverageError(
                    f"source gap decision {field} is required: {artifact_key}"
                )
        try:
            decided_at = datetime.fromisoformat(decision["decided_at"])
        except ValueError as error:
            raise SourceCoverageError(
                f"source gap decision decided_at is invalid: {artifact_key}"
            ) from error
        if decided_at.tzinfo is None:
            raise SourceCoverageError(
                f"source gap decision decided_at needs timezone: {artifact_key}"
            )
        if "notes" in decision and (
            not isinstance(decision["notes"], str) or not decision["notes"].strip()
        ):
            raise SourceCoverageError(f"source gap decision notes are invalid: {artifact_key}")
        decisions[artifact_key] = decision
    return decisions


def _load_review_resolutions(
    path: str | Path | None, snapshot_cutoff: str, catalog_sha256: str
) -> tuple[dict[str, dict], dict | None]:
    """Đọc quyết định SOURCE_COVERAGE từ resolution đã khóa theo snapshot."""

    if path is None:
        return {}, None
    try:
        bundle = load_resolution(
            path,
            snapshot_cutoff=snapshot_cutoff,
            catalog_sha256=catalog_sha256,
            allow_legacy=True,
        )
    except ReviewResolutionError as error:
        raise SourceCoverageError(str(error)) from error
    decisions = {}
    for row in bundle.rows:
        if row["case_type"] != "SOURCE_COVERAGE":
            continue
        prefix = "SOURCE_COVERAGE:"
        case_id = row["review_case_id"]
        if not case_id.startswith(prefix) or case_id[len(prefix) :] in decisions:
            raise SourceCoverageError(
                f"SOURCE_COVERAGE resolution has invalid review_case_id: {case_id}"
            )
        decisions[case_id[len(prefix) :]] = row
    return decisions, {"path": bundle.path.as_posix(), "sha256": bundle.sha256}


def build_source_coverage(
    scope_path: str | Path,
    catalog_path: str | Path,
    manifest_path: str | Path,
    output_dir: str | Path,
    *,
    decisions_path: str | Path | None = None,
    review_resolution_path: str | Path | None = None,
) -> dict:
    """Đối soát coverage và ghi nhận quyết định review đã gắn với resolution."""

    scope, scope_hash = _load_scope(scope_path)
    catalog, catalog_sha256 = load_catalog(catalog_path)
    if catalog["catalog_lineage"]["scope_config_sha256"] != scope_hash:
        raise SourceCoverageError("catalog scope_config_sha256 mismatch")
    manifest = _verify_manifest(Path(manifest_path), catalog, catalog_sha256)
    decisions = _load_gap_decisions(decisions_path, scope["snapshot_cutoff"], catalog_sha256)
    review_decisions, resolution_input = _load_review_resolutions(
        review_resolution_path, scope["snapshot_cutoff"], catalog_sha256
    )
    records = _manifest_records(manifest, catalog)
    phapdien_artifact = next(
        (row for row in catalog["artifacts"] if row.get("source") == "phapdien"), None
    )
    phapdien_record = records.get(phapdien_artifact["artifact_key"]) if phapdien_artifact else None
    support, topic_stats = {}, []
    if phapdien_artifact is not None and phapdien_record is not None:
        support, topic_stats = _phapdien_support(
            Path(phapdien_record["storage_path"]), phapdien_artifact, phapdien_record
        )

    artifacts = [row for row in catalog["artifacts"] if row.get("source") == "vbpl"]
    rows, gaps, status_counts = [], [], Counter()
    for artifact in artifacts:
        source_id = str(artifact.get("source_id"))
        primary = records.get(artifact["artifact_key"])
        content_support = []
        if primary:
            data = json.loads(Path(primary["storage_path"]).read_text(encoding="utf-8"))["data"]
            document_content = data.get("documentContent")
            content = (
                document_content.get("content") if isinstance(document_content, dict) else None
            )
            if isinstance(content, str) and visible_html_text(content):
                content_support.append(
                    {
                        "source": "vbpl",
                        "artifact_key": artifact["artifact_key"],
                        "artifact_sha256": primary["sha256"],
                        "locator": "$.data.documentContent.content",
                    }
                )
        official = list(support.get(source_id, []))
        for other in catalog["artifacts"]:
            if other is artifact or other.get("source") not in _CORROBORATING_SOURCES:
                continue
            if other["artifact_key"] == artifact.get(
                "required_companion_artifact_key"
            ) or _document_key_match(other.get("document_key"), artifact.get("document_key")):
                record = records.get(other.get("artifact_key"))
                if isinstance(record, dict):
                    if other.get("role") in _FULLTEXT_ROLES:
                        content_support.append(
                            {
                                "source": other["source"],
                                "artifact_key": other["artifact_key"],
                                "artifact_sha256": record["sha256"],
                                "locator": other.get("locator") or other.get("url"),
                            }
                        )
                    official.append(
                        {
                            "source": other["source"],
                            "artifact_key": other["artifact_key"],
                            "artifact_sha256": record["sha256"],
                            "match_basis": "STABLE_DOCUMENT_IDENTITY",
                            "locator": other.get("locator") or other.get("url"),
                        }
                    )
        official = _deduplicate_support(official)
        sources = {item["source"] for item in official}
        status = (
            "DIRECT_OFFICIAL_CORROBORATION"
            if sources & {"phapdien", "congbao"}
            else ("OFFICIAL_FALLBACK_ONLY" if sources else "UNRESOLVED")
        )
        status_counts[status] += 1
        content_status = (
            "AVAILABLE" if content_support else ("MISSING_FULLTEXT" if primary else "MISSING_RAW")
        )
        row = {
            "artifact_key": artifact["artifact_key"],
            "source_id": source_id,
            "document_key": artifact.get("document_key"),
            "domain_clusters": artifact.get("domain_clusters", []),
            "selection_reason": artifact.get("selection_reason"),
            "source_coverage_status": status,
            "official_source_support": official,
            "source_content_status": content_status,
            "content_source_support": _deduplicate_support(content_support),
            "requires_collection": content_status != "AVAILABLE",
        }
        rows.append(row)
        if status == "UNRESOLVED":
            gaps.append(
                {
                    "artifact_key": artifact["artifact_key"],
                    "source_id": source_id,
                    "document_key": artifact.get("document_key"),
                    "selection_reason": artifact.get("selection_reason"),
                    "source_content_status": content_status,
                    "requires_collection": row["requires_collection"],
                }
            )
    rows_by_key = {row["artifact_key"]: row for row in rows}
    gaps_by_key = {gap["artifact_key"]: gap for gap in gaps}
    for artifact_key, decision in decisions.items():
        row = rows_by_key.get(artifact_key)
        gap = gaps_by_key.get(artifact_key)
        if row is None or row["source_coverage_status"] != "UNRESOLVED" or gap is None:
            raise SourceCoverageError(
                f"source gap decision does not target an unresolved gap: {artifact_key}"
            )
        for field in _GAP_DECISION_FIELDS:
            row[field] = decision[field]
            gap[field] = decision[field]
        if "notes" in decision:
            row["notes"] = decision["notes"]
            gap["notes"] = decision["notes"]
    for artifact_key, decision in review_decisions.items():
        row = rows_by_key.get(artifact_key)
        if row is None:
            raise SourceCoverageError(
                f"review resolution does not target a catalog artifact: {artifact_key}"
            )
        status = row["source_coverage_status"]
        support_sources = {item.get("source") for item in row["official_source_support"]}
        expected_status = {
            "VERIFIED_DIRECT_OFFICIAL_SOURCE": "DIRECT_OFFICIAL_CORROBORATION",
            "OFFICIAL_FALLBACK_ONLY": "OFFICIAL_FALLBACK_ONLY",
            "KEEP_UNRESOLVED": "UNRESOLVED",
        }[decision["final_decision"]]
        if status != expected_status:
            raise SourceCoverageError(
                f"review decision does not match official source support: {artifact_key}"
            )
        if decision["final_decision"] == "VERIFIED_DIRECT_OFFICIAL_SOURCE" and not (
            support_sources & {"phapdien", "congbao"}
        ):
            raise SourceCoverageError(f"direct official source support is missing: {artifact_key}")
        if decision["final_decision"] == "OFFICIAL_FALLBACK_ONLY" and not (
            support_sources & _CORROBORATING_SOURCES
        ):
            raise SourceCoverageError(f"official fallback support is missing: {artifact_key}")
        gap = gaps_by_key.get(artifact_key)
        if decision["final_decision"] == "KEEP_UNRESOLVED" and (gap is None or support_sources):
            raise SourceCoverageError(f"unresolved source gap was not retained: {artifact_key}")
        annotation = application_marker(decision)
        row.update(annotation)
        if gap is not None:
            gap.update(annotation)
    rows.sort(key=lambda row: row["artifact_key"])
    gaps.sort(key=lambda row: row["artifact_key"])
    collection_gaps = [
        {
            "artifact_key": row["artifact_key"],
            "source_id": row["source_id"],
            "document_key": row["document_key"],
            "reason": row["source_content_status"],
            "requires_collection": True,
        }
        for row in rows
        if row["requires_collection"]
    ]
    output = Path(output_dir)
    output.mkdir(parents=True, exist_ok=True)
    output_hashes = {}
    for name, values in (
        ("document_source_coverage.jsonl", rows),
        ("official_source_gap_queue.jsonl", gaps),
        ("collection_gap_queue.jsonl", collection_gaps),
    ):
        path = output / name
        path.write_text(
            "".join(
                json.dumps(value, ensure_ascii=False, sort_keys=True) + "\n" for value in values
            ),
            encoding="utf-8",
        )
        output_hashes[name] = _sha256(path)
    report = {
        "schema_version": 2,
        "status": "SUCCEEDED",
        "generated_at": datetime.now(UTC).isoformat(),
        "snapshot_cutoff": scope["snapshot_cutoff"],
        "scope_config_sha256": scope_hash,
        "catalog_sha256": catalog_sha256,
        "manifest_sha256": _sha256(Path(manifest_path)),
        "review_resolution_sha256": resolution_input["sha256"] if resolution_input else None,
        "output_sha256": output_hashes,
        "coverage_status_counts": dict(sorted(status_counts.items())),
        "source_content_status_counts": dict(Counter(r["source_content_status"] for r in rows)),
        "collection_status": "PARTIAL" if collection_gaps else "SUCCEEDED",
        "collection_gap_count": len(collection_gaps),
        "phapdien_topics": topic_stats,
        "unresolved_artifacts": status_counts["UNRESOLVED"],
        "fallback_candidate_count": len(gaps),
        "fallback_policy": "UNRESOLVED_CATALOG_ARTIFACTS",
    }
    report_path = output / "source_coverage_report.json"
    report_path.write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    run = {
        "schema_version": 1,
        "source_coverage_run_id": str(uuid.uuid4()),
        "status": "SUCCEEDED",
        "collection_status": report["collection_status"],
        "snapshot_cutoff": scope["snapshot_cutoff"],
        "catalog_sha256": catalog_sha256,
        "inputs": {
            "scope_config": {"path": Path(scope_path).as_posix(), "sha256": scope_hash},
            "catalog": {"path": Path(catalog_path).as_posix(), "sha256": catalog_sha256},
            "source_manifest": {
                "path": Path(manifest_path).as_posix(),
                "sha256": report["manifest_sha256"],
            },
            **({"review_resolution": resolution_input} if resolution_input else {}),
            **(
                {
                    "legacy_gap_decisions": {
                        "path": Path(decisions_path).as_posix(),
                        "sha256": _sha256(Path(decisions_path)),
                    }
                }
                if decisions_path is not None
                else {}
            ),
        },
        "output_sha256": {
            **output_hashes,
            report_path.name: _sha256(report_path),
        },
    }
    (output / "run.json").write_text(
        json.dumps(run, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("scope")
    parser.add_argument("catalog")
    parser.add_argument("manifest")
    parser.add_argument("output_dir")
    parser.add_argument("--decisions")
    parser.add_argument("--review-resolution")
    args = parser.parse_args(argv)
    print(
        json.dumps(
            build_source_coverage(
                args.scope,
                args.catalog,
                args.manifest,
                args.output_dir,
                decisions_path=args.decisions,
                review_resolution_path=args.review_resolution,
            ),
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
