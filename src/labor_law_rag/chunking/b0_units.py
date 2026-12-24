"""Tạo các cửa sổ Điều-version độc lập cho hệ thống B0."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import tempfile
import uuid
from collections import Counter, defaultdict
from difflib import SequenceMatcher
from fnmatch import fnmatchcase
from pathlib import Path
from urllib.parse import urlparse

from labor_law_rag.ingestion.acquire import load_catalog
from labor_law_rag.parsing.vbpl import _sha256, _stable_id
from labor_law_rag.temporal.promotion import _run, _verified_output

_WINDOW_WORDS = 512
_WINDOW_OVERLAP = 64
_POINT_ORDER = "ABCDĐEFGHIJKLMNOPQRSTUVWXYZ"


class B0ArticleError(ValueError):
    """Lỗi nội dung hoặc lineage khi dựng Điều-version cho B0."""


def _window_slices(text: str) -> list[dict]:
    """Chia văn bản theo từ với độ chồng lấn cố định, không xét nhãn cấu trúc."""
    words = text.split()
    if not words:
        return []
    step = _WINDOW_WORDS - _WINDOW_OVERLAP
    windows = []
    for start in range(0, len(words), step):
        end = min(start + _WINDOW_WORDS, len(words))
        windows.append({"word_start": start, "word_end": end, "text": " ".join(words[start:end])})
        if end == len(words):
            break
    return windows


def _normalized_text(version: dict | None) -> str:
    if not isinstance(version, dict):
        return ""
    text = version.get("text_raw") or version.get("text_normalized")
    return " ".join(text.split()) if isinstance(text, str) else ""


def _apply_article_action(
    article_text: str,
    action: dict,
    predecessor: dict,
    successor: dict | None,
    provision: dict,
) -> str:
    """Áp dụng thay thế hoặc bãi bỏ khi span predecessor xuất hiện duy nhất."""
    node_type = provision.get("node_type")
    label = provision.get("label_raw")
    old_text = _normalized_text(predecessor)
    if node_type not in {"CLAUSE", "POINT"} or not isinstance(label, str) or not old_text:
        raise B0ArticleError("thiếu identity hoặc nội dung predecessor Khoản/Điểm")
    marker = f"{label}{'.' if node_type == 'CLAUSE' else ')'} "
    old_segment = marker + old_text
    if article_text.count(old_segment) != 1:
        raise B0ArticleError("nội dung predecessor không khớp duy nhất trong Điều")
    action_type = action.get("action_type")
    if action_type == "REPEAL":
        replacement = ""
    elif action_type in {"AMEND", "REPLACE", "CORRECT"}:
        new_text = _normalized_text(successor)
        if not new_text:
            raise B0ArticleError("thiếu nội dung successor của Action sửa đổi")
        replacement = marker + new_text
    else:
        raise B0ArticleError(f"Action chưa hỗ trợ để dựng Điều-version: {action_type}")
    return " ".join(article_text.replace(old_segment, replacement, 1).split())


def _structure_label_key(node_type: str, label: str) -> tuple:
    if node_type == "CLAUSE":
        match = re.fullmatch(r"(?P<number>\d+)(?P<suffix>[A-ZĐ]?)", label.upper())
        if match is not None:
            return (int(match["number"]), match["suffix"])
    elif node_type == "POINT" and len(label) == 1 and label.upper() in _POINT_ORDER:
        return (_POINT_ORDER.index(label.upper()),)
    raise B0ArticleError(f"nhãn cấu trúc không hợp lệ: {node_type}:{label}")


def _apply_article_addition(
    article_text: str,
    action: dict,
    successor: dict,
    provision: dict,
    siblings: list[dict],
    following_siblings: list[dict] | None = None,
) -> str:
    """Chèn Khoản/Điểm mới trước sibling kế tiếp có nhãn và vị trí duy nhất."""
    node_type = provision.get("node_type")
    label = provision.get("label_raw")
    body = _normalized_text(successor)
    if (
        action.get("action_type") != "ADD"
        or node_type not in {"CLAUSE", "POINT"}
        or not isinstance(label, str)
        or not body
    ):
        raise B0ArticleError("thiếu anchor hoặc nội dung Khoản/Điểm bổ sung")
    marker = f"{label}{'.' if node_type == 'CLAUSE' else ')'}"
    if body.startswith(marker + " "):
        segment = body
    else:
        segment = f"{marker} {body}"
    new_key = _structure_label_key(node_type, label)
    peers = [row for row in siblings if row.get("node_type") == node_type]
    later = sorted(
        (
            (_structure_label_key(node_type, row["label_raw"]), row["label_raw"])
            for row in peers
            if isinstance(row.get("label_raw"), str)
            and _structure_label_key(node_type, row["label_raw"]) > new_key
        ),
        key=lambda item: item[0],
    )
    if not later and node_type == "POINT":
        later = sorted(
            (
                (_structure_label_key("CLAUSE", row["label_raw"]), row["label_raw"])
                for row in (following_siblings or [])
                if row.get("node_type") == "CLAUSE" and isinstance(row.get("label_raw"), str)
            ),
            key=lambda item: item[0],
        )
        marker_type = "CLAUSE"
    else:
        marker_type = node_type
    if later:
        next_label = later[0][1]
        next_marker = f"{next_label}{'.' if marker_type == 'CLAUSE' else ')'}"
        matches = list(re.finditer(rf"(?<!\S){re.escape(next_marker)}(?=\s)", article_text))
        if len(matches) != 1:
            raise B0ArticleError("vị trí sibling kế tiếp không xác định duy nhất trong Điều")
        position = matches[0].start()
        return " ".join(
            f"{article_text[:position].rstrip()} {segment} {article_text[position:].lstrip()}".split()
        )
    return " ".join(f"{article_text.rstrip()} {segment}".split())


def _iter_jsonl(path: Path):
    with path.open(encoding="utf-8") as source:
        for line_number, line in enumerate(source, start=1):
            try:
                row = json.loads(line)
            except json.JSONDecodeError as error:
                raise B0ArticleError(f"JSONL không hợp lệ: {path}:{line_number}") from error
            if not isinstance(row, dict):
                raise B0ArticleError(f"bản ghi JSONL không phải object: {path}:{line_number}")
            yield row


def _verified_stage(
    directory: Path, label: str, catalog_sha256: str, snapshot: str, names: tuple[str, ...]
) -> tuple[dict, dict[str, str]]:
    run = _run(directory / "run.json", label)
    if run.get("catalog_sha256") != catalog_sha256 or run.get("snapshot_cutoff") != snapshot:
        raise B0ArticleError(f"{label} không khớp snapshot hoặc catalog")
    checksums = {name: _verified_output(directory, run, name) for name in names}
    return run, checksums


def _unique_rows(rows, key: str, label: str) -> dict[str, dict]:
    result = {}
    for row in rows:
        value = row.get(key)
        if not isinstance(value, str) or value in result:
            raise B0ArticleError(f"{label} có {key} thiếu hoặc trùng: {value}")
        result[value] = row
    return result


def _identities(
    path: Path,
) -> tuple[dict[str, dict], dict[tuple[str, tuple[str, ...]], dict | None]]:
    identities: dict[str, dict] = {}
    paths: dict[tuple[str, tuple[str, ...]], dict | None] = {}
    ambiguous_paths = set()
    for row in _iter_jsonl(path):
        provision_id = row.get("provision_id")
        document_id = row.get("document_id")
        structure_path = row.get("path_raw")
        if (
            not isinstance(provision_id, str)
            or not isinstance(document_id, str)
            or not isinstance(structure_path, list)
            or not all(isinstance(part, str) for part in structure_path)
            or provision_id in identities
        ):
            raise B0ArticleError(f"provision identity không hợp lệ: {provision_id}")
        identities[provision_id] = row
        key = (document_id, tuple(structure_path))
        if key in ambiguous_paths:
            continue
        if key in paths:
            paths[key] = None
            ambiguous_paths.add(key)
        else:
            paths[key] = row
    return identities, paths


def _addition_anchor_identity(
    version: dict, identities: dict[str, dict], document_id: str
) -> dict | None:
    """Tìm đúng identity cha của một bổ sung đã được xác minh."""
    anchor = version.get("addition_anchor")
    structure_path = version.get("structure_key")
    if (
        version.get("verification_status") != "VERIFIED_LEGISLATIVE_TRANSITION"
        or version.get("normative_transition_eligible") is not True
        or not isinstance(anchor, dict)
        or anchor.get("resolution_status") != "EXACT_ANCHOR_MATCH"
        or not isinstance(structure_path, list)
        or not all(isinstance(part, str) for part in structure_path)
    ):
        return None
    anchor_path = anchor.get("anchor_structure_key")
    candidate_ids = anchor.get("source_node_candidate_ids")
    if (
        not isinstance(anchor_path, list)
        or not anchor_path
        or not all(isinstance(part, str) for part in anchor_path)
        or structure_path[:-1] != anchor_path
        or anchor.get("new_structure_key") != structure_path
        or not isinstance(candidate_ids, list)
        or len(candidate_ids) != 1
        or not isinstance(candidate_ids[0], str)
    ):
        return None
    matches = [
        row
        for row in identities.values()
        if row.get("source_node_candidate_id") == candidate_ids[0]
    ]
    if len(matches) != 1:
        return None
    parent = matches[0]
    parent_path = parent.get("path_raw")
    if (
        parent.get("document_id") != document_id
        or not isinstance(parent_path, list)
        or len(parent_path) < len(anchor_path)
        or parent_path[-len(anchor_path) :] != anchor_path
    ):
        return None
    return parent


def _lookup(mapping: dict[str, dict], key: object) -> dict | None:
    return mapping.get(key) if isinstance(key, str) else None


def _article_reference(
    version: dict,
    identities: dict[str, dict],
    paths: dict[tuple[str, tuple[str, ...]], dict | None],
) -> tuple[dict | None, list[str], str | None]:
    provision = _lookup(identities, version.get("provision_id"))
    if provision is not None:
        structure_path = provision["path_raw"]
        document_id = provision["document_id"]
    else:
        structure_path = version.get("structure_key")
        document_id = version.get("target_document_id")
    if (
        not isinstance(structure_path, list)
        or not all(isinstance(part, str) for part in structure_path)
        or not isinstance(document_id, str)
    ):
        return None, [], "STRUCTURE_IDENTITY_MISSING"
    if any(part.startswith("APPENDIX:") for part in structure_path):
        return None, structure_path, None
    article_indexes = [
        index for index, part in enumerate(structure_path) if part.startswith("ARTICLE:")
    ]
    if len(article_indexes) > 1:
        return None, structure_path, "ARTICLE_ANCESTOR_UNRESOLVED"
    article_index = article_indexes[0] if article_indexes else None
    if article_index is None:
        return None, structure_path, None
    article_path = structure_path[: article_index + 1]

    if provision is None:
        anchor_parent = _addition_anchor_identity(version, identities, document_id)
        if anchor_parent is not None:
            article_ancestors = []
            current = anchor_parent
            seen = set()
            while isinstance(current, dict):
                current_id = current.get("provision_id")
                if current_id in seen:
                    return None, article_path, "ARTICLE_ANCESTOR_UNRESOLVED"
                if current_id is not None:
                    seen.add(current_id)
                if current.get("document_id") != document_id:
                    return None, article_path, "ARTICLE_ANCESTOR_UNRESOLVED"
                if current.get("node_type") == "ARTICLE":
                    article_ancestors.append(current)
                parent_id = current.get("parent_id")
                if parent_id is None:
                    break
                current = identities.get(parent_id)
                if current is None:
                    return None, article_path, "ARTICLE_ANCESTOR_UNRESOLVED"
            if len(article_ancestors) == 1:
                article = article_ancestors[0]
                full_article_path = article.get("path_raw")
                if (
                    isinstance(full_article_path, list)
                    and full_article_path[-len(article_path) :] == article_path
                ):
                    return article, full_article_path, None
            return None, article_path, "ARTICLE_ANCESTOR_UNRESOLVED"

    if provision is not None:
        if provision.get("node_type") == "ARTICLE":
            if article_index != len(structure_path) - 1:
                return None, article_path, "ARTICLE_ANCESTOR_UNRESOLVED"
            return provision, article_path, None
        ancestor_id = provision.get("parent_id")
        seen = {provision.get("provision_id")}
        article_ancestors = []
        while isinstance(ancestor_id, str):
            if ancestor_id in seen:
                return None, article_path, "ARTICLE_ANCESTOR_UNRESOLVED"
            seen.add(ancestor_id)
            ancestor = identities.get(ancestor_id)
            if ancestor is None:
                break
            if ancestor.get("document_id") != document_id:
                return None, article_path, "ARTICLE_ANCESTOR_UNRESOLVED"
            if ancestor.get("node_type") == "ARTICLE":
                article_ancestors.append(ancestor)
            ancestor_id = ancestor.get("parent_id")
        if article_ancestors:
            article = article_ancestors[0]
            if len(article_ancestors) != 1 or article.get("path_raw") != article_path:
                return None, article_path, "ARTICLE_ANCESTOR_UNRESOLVED"
            return article, article_path, None
        if ancestor_id is None:
            return None, article_path, "ARTICLE_ANCESTOR_UNRESOLVED"

    article_key = (document_id, tuple(article_path))
    article = paths.get(article_key)
    if article is None or article.get("node_type") != "ARTICLE":
        return None, article_path, "ARTICLE_ANCESTOR_UNRESOLVED"
    added_version_id = article.get("article_add_version_id")
    if (
        added_version_id is not None
        and structure_path == article.get("path_raw")
        and version.get("version_id") != added_version_id
    ):
        return None, article_path, "ARTICLE_ANCESTOR_UNRESOLVED"
    return article, article_path, None


def _document_label(document: dict | None) -> str:
    if document is None:
        raise B0ArticleError("không tìm thấy document cho Điều-version B0")
    number = document.get("number_normalized") or document.get("number_raw") or "KHÔNG SỐ"
    return f"{number} — {document.get('title') or 'Không có tiêu đề'}"


def _labelled_text(version: dict, provision: dict) -> str:
    text = _normalized_text(version)
    node_type = provision.get("node_type")
    label = provision.get("label_raw")
    if not text or node_type not in {"CLAUSE", "POINT"} or not isinstance(label, str):
        return ""
    marker = f"{label}{'.' if node_type == 'CLAUSE' else ')'} "
    return text if text.startswith(marker) else marker + text


def _article_version_id(article: dict, source: dict, text: str, action_ids: list[str]) -> str:
    source_version_id = source.get("version_id")
    if not action_ids and isinstance(source_version_id, str):
        return source_version_id
    content_hash = hashlib.sha256(text.encode("utf-8")).hexdigest()
    return _stable_id(
        "b0-article-version",
        article["provision_id"],
        source_version_id or "",
        content_hash,
        *sorted(action_ids),
    )


def _version_structure_path(version: dict, identities: dict[str, dict]) -> list[str]:
    provision = _lookup(identities, version.get("provision_id"))
    structure_path = provision.get("path_raw") if provision else version.get("structure_key")
    return structure_path if isinstance(structure_path, list) else []


def _with_source_provenance(version: dict, fallback: dict | None = None) -> dict:
    """Giữ provenance sẵn có và chiếu evidence nguồn duy nhất lên version."""
    result = dict(version)
    if fallback is not None:
        for field in (
            "artifact_id",
            "artifact_locator",
            "source_content_sha256",
            "source_span_start",
            "source_span_end",
            "source_element_indexes",
            "source_action_candidate_id",
            "source_node_candidate_id",
        ):
            if result.get(field) is None and fallback.get(field) is not None:
                result[field] = fallback[field]
        if not result.get("evidence") and fallback.get("evidence"):
            result["evidence"] = fallback["evidence"]

    evidence = result.get("evidence")
    if isinstance(evidence, list):
        valid = [
            row
            for row in evidence
            if isinstance(row, dict)
            and isinstance(row.get("artifact_id"), str)
            and isinstance(row.get("artifact_locator"), str)
            and isinstance(row.get("source_content_sha256"), str)
            and type(row.get("replacement_span_start")) is int
            and type(row.get("replacement_span_end")) is int
            and row["replacement_span_start"] < row["replacement_span_end"]
        ]
        if len(valid) == 1:
            source = valid[0]
            for field, value in (
                ("artifact_id", source["artifact_id"]),
                ("artifact_locator", source["artifact_locator"]),
                ("source_content_sha256", source["source_content_sha256"]),
                ("source_span_start", source["replacement_span_start"]),
                ("source_span_end", source["replacement_span_end"]),
                ("source_action_candidate_id", source.get("source_action_candidate_id")),
                ("source_node_candidate_id", source.get("source_node_candidate_id")),
            ):
                if result.get(field) is None and value is not None:
                    result[field] = value
            if not isinstance(result.get("source_element_indexes"), list):
                match = re.search(r"html_elements\[(\d+)\]", source["artifact_locator"])
                if match:
                    result["source_element_indexes"] = [int(match[1])]
    return result


def _version_provenance(version_id: str, version: dict, identities: dict[str, dict]) -> dict:
    version = _with_source_provenance(version)
    provision = _lookup(identities, version.get("provision_id"))
    structure_key = _version_structure_path(version, identities)
    node_type, _, label = structure_key[-1].partition(":") if structure_key else (None, None, None)
    source_element_indexes = version.get("source_element_indexes")
    return {
        "version_id": version_id,
        "provision_id": version.get("provision_id"),
        "structure_key": structure_key,
        "artifact_id": version.get("artifact_id"),
        "artifact_locator": version.get("artifact_locator"),
        "source_content_sha256": version.get("source_content_sha256"),
        "source_span_start": version.get("source_span_start"),
        "source_span_end": version.get("source_span_end"),
        "source_action_candidate_id": version.get("source_action_candidate_id"),
        "source_node_candidate_id": version.get("source_node_candidate_id"),
        "content_hash": version.get("content_hash"),
        "version_kind": version.get("version_kind"),
        "source_element_indexes": source_element_indexes
        if isinstance(source_element_indexes, list)
        else [],
        "composed_from_provision_ids": version.get("composed_from_provision_ids", []),
        "source_content_origin": version.get("content_origin"),
        "node_type": provision.get("node_type") if provision else node_type,
        "label_raw": provision.get("label_raw") if provision else label,
    }


def _article_citation_provenance(
    article: dict,
    artifacts: dict[str, dict],
    catalog_artifacts: dict[str, dict],
    catalog_sources: dict,
    source_manifest_sha256: str,
    catalog_sha256: str,
) -> dict:
    """Gắn citation B0 với artifact chính thức và giữ toàn bộ lineage nguồn."""
    occurrences: dict[str, list[dict]] = defaultdict(list)
    for field in ("source_artifacts", "source_version_provenance", "derivation_steps"):
        values = article.get(field)
        if not isinstance(values, list):
            raise B0ArticleError(f"article version thiếu {field}")
        for value in values:
            if isinstance(value, dict) and isinstance(value.get("artifact_id"), str):
                occurrences[value["artifact_id"]].append(value)
    if not occurrences:
        raise B0ArticleError("article version không có artifact nguồn")

    for artifact_id in list(occurrences):
        artifact = artifacts.get(artifact_id)
        if not isinstance(artifact, dict) or artifact.get("derivation") is None:
            continue
        derivation = artifact["derivation"]
        parent_id = derivation.get("source_artifact_id") if isinstance(derivation, dict) else None
        parent = artifacts.get(parent_id) if isinstance(parent_id, str) else None
        if (
            not isinstance(parent_id, str)
            or not isinstance(parent, dict)
            or parent.get("derivation") is not None
            or not derivation.get("source_sha256")
            or derivation["source_sha256"] != parent.get("sha256")
            or any(
                artifact.get(field) != parent.get(field)
                for field in ("source", "source_id", "document_key", "source_url")
            )
        ):
            raise B0ArticleError(f"lineage PDF dẫn xuất không khớp raw gốc: {artifact_id}")
        occurrences.setdefault(parent_id, [])

    bindings = []
    for artifact_id in sorted(occurrences):
        artifact = artifacts.get(artifact_id)
        if not isinstance(artifact, dict):
            raise B0ArticleError(f"không tìm thấy artifact nguồn: {artifact_id}")
        artifact_key = artifact.get("artifact_key")
        catalog_key = (
            artifacts[artifact["derivation"]["source_artifact_id"]]["artifact_key"]
            if artifact.get("derivation") is not None
            else artifact_key
        )
        catalog_artifact = _lookup(catalog_artifacts, catalog_key)
        source = artifact.get("source")
        source_spec = catalog_sources.get(source) if isinstance(catalog_sources, dict) else None
        if (
            not isinstance(catalog_artifact, dict)
            or catalog_artifact.get("source") != source
            or catalog_artifact.get("selection_verification_status")
            not in {"CANDIDATE", "VERIFIED"}
            or artifact.get("selection_verification_status") not in {"CANDIDATE", "VERIFIED"}
            or not isinstance(source_spec, dict)
        ):
            raise B0ArticleError(f"artifact nguồn không có binding catalog hợp lệ: {artifact_id}")
        catalog_url = catalog_artifact.get("url")
        source_url = artifact.get("source_url")
        resolved_url = artifact.get("resolved_url")
        allowed_hosts = source_spec.get("allowed_hosts")
        if (
            not isinstance(catalog_url, str)
            or source_url != catalog_url
            or not isinstance(allowed_hosts, list)
            or not allowed_hosts
        ):
            raise B0ArticleError(f"URL artifact không khớp catalog: {artifact_id}")
        urls = [url for url in (source_url, resolved_url) if isinstance(url, str)]
        for url in urls:
            parsed = urlparse(url)
            host = parsed.hostname.lower() if parsed.hostname else ""
            if (
                parsed.scheme not in {"http", "https"}
                or not host
                or parsed.username is not None
                or parsed.password is not None
                or not any(fnmatchcase(host, pattern.lower()) for pattern in allowed_hosts)
            ):
                raise B0ArticleError(f"URL artifact vượt host catalog: {artifact_id}")
        official_url = resolved_url or source_url
        if not isinstance(official_url, str):
            raise B0ArticleError(f"artifact nguồn thiếu URL chính thức: {artifact_id}")

        detail_fields = (
            "version_id",
            "action_id",
            "artifact_locator",
            "source_content_sha256",
            "source_span_start",
            "source_span_end",
            "source_element_indexes",
            "content_hash",
        )
        details = []
        for occurrence in occurrences[artifact_id]:
            detail = {key: occurrence[key] for key in detail_fields if key in occurrence}
            if detail:
                details.append(detail)
        unique_details = {
            json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")): value
            for value in details
        }
        binding = {
            "artifact_id": artifact_id,
            "artifact_key": artifact_key,
            "source": source,
            "document_key": artifact.get("document_key"),
            "role": artifact.get("role"),
            "source_url": source_url,
            "resolved_url": resolved_url,
            "official_source_url": official_url,
            "sha256": artifact.get("sha256"),
            "storage_path": artifact.get("storage_path"),
            "version_bindings": [unique_details[key] for key in sorted(unique_details)],
        }
        if artifact.get("derivation") is not None:
            binding["derivation"] = artifact["derivation"]
        bindings.append(binding)

    article_version_id = article.get("article_version_id")
    version_sources = article["source_version_provenance"]
    root_rows = [
        row
        for row in version_sources
        if isinstance(row, dict)
        and row.get("node_type") == "ARTICLE"
        and row.get("version_id") == article_version_id
    ]
    if not root_rows:
        root_rows = [
            row
            for row in version_sources
            if isinstance(row, dict) and row.get("node_type") == "ARTICLE"
        ]
    root_artifact_ids = {
        row["artifact_id"]
        for row in root_rows
        if isinstance(row.get("artifact_id"), str) and row["artifact_id"] in artifacts
    }
    if not root_artifact_ids:
        raise B0ArticleError(
            f"article version không có artifact nguồn cấp Điều: {article_version_id}"
        )
    role_priority = {
        "official_consolidated_text": 0,
        "official_record_with_fulltext": 1,
        "required_seed": 2,
        "official_fulltext_attachment": 3,
        "official_record_candidate": 4,
        "official_relation_target": 5,
        "official_publication_pdf": 6,
    }
    binding_by_id = {row["artifact_id"]: row for row in bindings}
    primary_id = min(
        root_artifact_ids,
        key=lambda value: (
            role_priority.get(binding_by_id[value]["role"], 99),
            binding_by_id[value]["source"],
            binding_by_id[value]["artifact_key"],
            value,
        ),
    )
    primary_root_rows = [row for row in root_rows if row.get("artifact_id") == primary_id]
    primary_locator_values = [row.get("artifact_locator") for row in primary_root_rows]
    if (
        not primary_root_rows
        or any(
            not isinstance(locator, str) or not locator.strip()
            for locator in primary_locator_values
        )
        or len(set(primary_locator_values)) != 1
    ):
        raise B0ArticleError(
            f"artifact primary của Điều thiếu artifact_locator duy nhất: {article_version_id}"
        )
    primary_locator = primary_locator_values[0]
    primary_sha256 = binding_by_id[primary_id].get("sha256")
    if not isinstance(primary_sha256, str) or re.fullmatch(r"[0-9a-f]{64}", primary_sha256) is None:
        raise B0ArticleError(f"artifact primary của Điều thiếu SHA-256 hợp lệ: {primary_id}")
    source_version_ids = set(article.get("source_version_ids", []))
    source_version_ids.update(
        row["version_id"]
        for row in version_sources
        if isinstance(row, dict) and isinstance(row.get("version_id"), str)
    )
    return {
        "schema_version": 1,
        "official_source_url": binding_by_id[primary_id]["official_source_url"],
        "official_source_urls": sorted({row["official_source_url"] for row in bindings}),
        "primary_artifact_id": primary_id,
        "artifact_id": primary_id,
        "artifact_sha256": primary_sha256,
        "artifact_locator": primary_locator,
        "source_manifest_sha256": source_manifest_sha256,
        "catalog_sha256": catalog_sha256,
        "content_origin": article.get("content_origin"),
        "source_version_ids": sorted(source_version_ids),
        "artifact_bindings": bindings,
    }


def _has_article_composition_provenance(article_version: dict, version: dict) -> bool:
    article_provision_ids = article_version.get("composed_from_provision_ids")
    version_provision_ids = version.get("composed_from_provision_ids")
    if not isinstance(version_provision_ids, list) or not version_provision_ids:
        version_provision_ids = [version.get("provision_id")]
    article_indexes = article_version.get("source_element_indexes")
    version_indexes = version.get("source_element_indexes")
    if (
        not isinstance(article_provision_ids, list)
        or not article_provision_ids
        or not all(isinstance(value, str) for value in article_provision_ids)
        or not all(isinstance(value, str) for value in version_provision_ids)
        or not isinstance(article_version.get("artifact_id"), str)
        or article_version.get("artifact_id") != version.get("artifact_id")
        or not isinstance(article_indexes, list)
        or not isinstance(version_indexes, list)
        or not article_indexes
        or not version_indexes
        or not all(type(index) is int for index in article_indexes + version_indexes)
        or not set(version_provision_ids).issubset(article_provision_ids)
    ):
        return False
    return bool(set(version_indexes).intersection(article_indexes))


def _article_row(
    article: dict,
    document: dict | None,
    source: dict,
    text: str,
    source_version_ids: set[str],
    action_rows: list[dict],
    versions: dict[str, dict],
    identities: dict[str, dict],
    blockers: list[dict],
) -> dict:
    text = " ".join(text.split())
    if not text:
        raise B0ArticleError(f"Điều rỗng: {article['provision_id']}")
    action_ids = sorted({row["action_id"] for row in action_rows})
    artifacts = []
    primary_artifact_id = source.get("artifact_id")
    if isinstance(primary_artifact_id, str):
        artifacts.append(
            {
                "artifact_id": primary_artifact_id,
                "artifact_locator": source.get("artifact_locator"),
                "source_content_sha256": source.get("source_content_sha256"),
                "source_span_start": source.get("source_span_start"),
                "source_span_end": source.get("source_span_end"),
                "source_element_indexes": source.get("source_element_indexes", []),
                "source_action_candidate_id": source.get("source_action_candidate_id"),
                "source_node_candidate_id": source.get("source_node_candidate_id"),
            }
        )
    for action in action_rows:
        artifacts.append(
            {
                "artifact_id": action.get("artifact_id"),
                "artifact_locator": action.get("artifact_locator"),
                "action_id": action["action_id"],
                "source_span_start": action.get("source_span_start"),
                "source_span_end": action.get("source_span_end"),
            }
        )
    source_versions = [
        _version_provenance(version_id, versions[version_id], identities)
        for version_id in sorted(source_version_ids)
        if version_id in versions
    ]
    artifacts.extend(
        {
            "artifact_id": version["artifact_id"],
            "artifact_locator": version.get("artifact_locator"),
            "version_id": version["version_id"],
            "source_content_sha256": version.get("source_content_sha256"),
        }
        for version in source_versions
        if isinstance(version.get("artifact_id"), str)
    )
    source_segments = []
    article_path = article.get("path_raw", [])
    action_ids_by_created_version = {
        action.get("creates_version_id"): action["action_id"]
        for action in action_rows
        if isinstance(action.get("creates_version_id"), str)
    }
    active_action_versions = set(action_ids_by_created_version)
    active_action_versions.difference_update(
        action.get("ends_version_id")
        for action in action_rows
        if isinstance(action.get("ends_version_id"), str)
    )
    for version_id in sorted(source_version_ids):
        version = versions.get(version_id)
        if version is None:
            continue
        structure_path = _version_structure_path(version, identities)
        if structure_path == article_path:
            source_text = " ".join(_normalized_text(version).split())
            if not action_ids:
                source_segments.append(
                    {
                        "version_id": version_id,
                        "provision_id": article["provision_id"],
                        "scope": "ARTICLE",
                        "char_start": 0,
                        "char_end": len(text),
                        "source_char_start": 0,
                        "source_char_end": len(source_text),
                    }
                )
                continue
            source_words = list(re.finditer(r"\S+", source_text))
            result_words = list(re.finditer(r"\S+", text))
            for block in SequenceMatcher(
                None,
                [match.group() for match in source_words],
                [match.group() for match in result_words],
                autojunk=False,
            ).get_matching_blocks():
                if not block.size:
                    continue
                source_start = source_words[block.a].start()
                source_end = source_words[block.a + block.size - 1].end()
                char_start = result_words[block.b].start()
                char_end = result_words[block.b + block.size - 1].end()
                segment = text[char_start:char_end]
                source_segments.append(
                    {
                        "version_id": version_id,
                        "provision_id": article["provision_id"],
                        "scope": "ARTICLE",
                        "char_start": char_start,
                        "char_end": char_end,
                        "source_char_start": source_start,
                        "source_char_end": source_end,
                        "segment_sha256": hashlib.sha256(segment.encode("utf-8")).hexdigest(),
                    }
                )
            continue
        if (
            len(structure_path) <= len(article_path)
            or structure_path[: len(article_path)] != article_path
        ):
            continue
        node_type, _, label = structure_path[-1].partition(":")
        provision = _lookup(identities, version.get("provision_id")) or {
            "node_type": node_type,
            "label_raw": label,
        }
        action_id = action_ids_by_created_version.get(version_id)
        source_indexes = version.get("source_element_indexes")
        source_indexes = source_indexes if isinstance(source_indexes, list) else []
        belongs_to_composed_article = _has_article_composition_provenance(source, version)
        if not belongs_to_composed_article and not action_id:
            continue
        segment = _labelled_text(version, provision)
        if not segment:
            if version_id in active_action_versions and action_id:
                _add_blocker(
                    blockers,
                    "ACTION_SOURCE_SEGMENT_UNRESOLVED",
                    action_id=action_id,
                    source_version_id=version_id,
                    article_identity_id=article["provision_id"],
                    matching_segment_count=0,
                )
            continue
        matches = list(re.finditer(re.escape(segment), text))
        if not matches:
            if version_id in active_action_versions and action_id:
                _add_blocker(
                    blockers,
                    "ACTION_SOURCE_SEGMENT_UNRESOLVED",
                    action_id=action_id,
                    source_version_id=version_id,
                    article_identity_id=article["provision_id"],
                    matching_segment_count=0,
                )
            continue
        if len(matches) != 1 and version_id in active_action_versions and action_id:
            _add_blocker(
                blockers,
                "ACTION_SOURCE_SEGMENT_UNRESOLVED",
                action_id=action_id,
                source_version_id=version_id,
                article_identity_id=article["provision_id"],
                matching_segment_count=len(matches),
            )
            continue
        source_segment = {
            "version_id": version_id,
            "provision_id": version.get("provision_id"),
            "scope": node_type,
            "source_element_indexes": source_indexes,
            "segment_sha256": hashlib.sha256(segment.encode("utf-8")).hexdigest(),
        }
        if len(matches) == 1:
            source_segment["char_start"] = matches[0].start()
            source_segment["char_end"] = matches[0].end()
        action_id = action_ids_by_created_version.get(version_id)
        if action_id:
            source_segment["action_id"] = action_id
        source_segments.append(source_segment)
    article_version_id = _article_version_id(article, source, text, action_ids)
    return {
        "article_version_id": article_version_id,
        "version_id": article_version_id,
        "snapshot_cutoff": source.get("snapshot_cutoff"),
        "article_identity_id": article["provision_id"],
        "document_id": article["document_id"],
        "document_label": _document_label(document),
        "article_label": article.get("path_raw", [""])[-1],
        "text_raw": text,
        "content_hash": hashlib.sha256(text.encode("utf-8")).hexdigest(),
        "source_version_ids": sorted(source_version_ids),
        "source_version_provenance": source_versions,
        "source_segments": source_segments,
        "source_action_ids": action_ids,
        "derivation_steps": [
            {
                "action_id": action["action_id"],
                "action_type": action.get("action_type"),
                "ends_version_id": action.get("ends_version_id"),
                "creates_version_id": action.get("creates_version_id"),
                "artifact_id": action.get("artifact_id"),
                "artifact_locator": action.get("artifact_locator"),
                "source_span_start": action.get("source_span_start"),
                "source_span_end": action.get("source_span_end"),
            }
            for action in sorted(action_rows, key=lambda row: row["action_id"])
        ],
        "source_artifacts": artifacts,
        "content_origin": "RECONSTRUCTED"
        if action_rows
        else source.get("content_origin", "SOURCE"),
    }


def _json_line(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n"


def _merge_version_rows(current: dict | None, incoming: dict) -> dict:
    """Hợp nhất version giữa các stage mà không làm mất provenance."""
    if current is None:
        return incoming
    for field in (
        "version_id",
        "provision_id",
        "target_document_id",
        "structure_key",
        "text_raw",
        "text_normalized",
        "content_hash",
    ):
        if (
            current.get(field) is not None
            and incoming.get(field) is not None
            and current[field] != incoming[field]
        ):
            raise B0ArticleError(
                f"source version mâu thuẫn giữa các stage: {current.get('version_id')}"
            )
    merged = dict(current)
    for field, value in incoming.items():
        if field != "evidence" and value is not None:
            merged[field] = value
    evidence = []
    seen_evidence = set()
    for rows in (current.get("evidence"), incoming.get("evidence")):
        if not isinstance(rows, list):
            continue
        for row in rows:
            encoded = _json_line(row)
            if encoded not in seen_evidence:
                evidence.append(row)
                seen_evidence.add(encoded)
    if evidence:
        merged["evidence"] = evidence
    return _with_source_provenance(merged)


def _load_versions(path: Path, selected: set[str]) -> dict[str, dict]:
    return _unique_rows(
        (row for row in _iter_jsonl(path) if row.get("version_id") in selected),
        "version_id",
        "provision version",
    )


def _load_actions(paths: tuple[Path, ...]) -> tuple[list[dict], set[str]]:
    grouped: dict[str, dict[tuple[str | None, str | None], dict]] = defaultdict(dict)
    conflicts = set()
    for path in paths:
        for row in _iter_jsonl(path):
            if path.name == "b0_legislative_actions.jsonl" and (
                row.get("b0_content_required") is not True
                or row.get("verification_status") != "VERIFIED_LEGISLATIVE_TRANSITION"
                or row.get("normative_transition_eligible") is not True
            ):
                raise B0ArticleError("Action giữ nội dung B0 chưa được xác minh")
            # Nhãn routing khác nhau không làm thay đổi nội dung Action đã xác minh.
            row = {
                key: value
                for key, value in row.items()
                if key
                not in {
                    "b0_content_required",
                    "labor_domain_eligible",
                    "domain_decision",
                    "verified_relation_id",
                }
            }
            action_id = row.get("action_id")
            if not isinstance(action_id, str):
                raise B0ArticleError(f"Action thiếu action_id: {path}")
            endpoint = (row.get("ends_version_id"), row.get("creates_version_id"))
            current = grouped[action_id].get(endpoint)
            if current is not None and current != row:
                conflicts.add(action_id)
            else:
                grouped[action_id][endpoint] = row
    actions = []
    for action_id, variants in grouped.items():
        rows = list(variants.values())
        if rows:
            shared_fields = rows[0] | {"ends_version_id": None, "creates_version_id": None}
            if any(
                row | {"ends_version_id": None, "creates_version_id": None} != shared_fields
                for row in rows[1:]
            ):
                conflicts.add(action_id)
        actions.extend(rows)
    return [row for row in actions if row["action_id"] not in conflicts], conflicts


def _load_documents(path: Path) -> dict[str, dict]:
    selected = {}
    for row in _iter_jsonl(path):
        document_id = row.get("document_id")
        if not isinstance(document_id, str):
            raise B0ArticleError("identity document thiếu document_id")
        current = selected.get(document_id)
        rank = (
            not row.get("is_canonical", False),
            row.get("number_normalized") or row.get("number_raw") or "",
            row.get("title") or "",
            row.get("document_candidate_id") or "",
        )
        if current is None or rank < current[0]:
            selected[document_id] = (rank, row)
    return {key: value[1] for key, value in selected.items()}


def _add_blocker(blockers: list[dict], reason: str, **details) -> None:
    blockers.append({"reason": reason, **details})


def _action_has_source_provenance(action: dict, artifacts: dict[str, dict]) -> bool:
    artifact_id = action.get("artifact_id")
    locator = action.get("artifact_locator")
    start = action.get("source_span_start")
    end = action.get("source_span_end")
    return (
        isinstance(artifact_id, str)
        and artifact_id in artifacts
        and isinstance(locator, str)
        and bool(locator)
        and type(start) is int
        and type(end) is int
        and start < end
    )


def _register_verified_article_additions(
    actions: list[dict],
    versions: dict[str, dict],
    artifacts: dict[str, dict],
    documents: dict[str, dict],
    identities: dict[str, dict],
    paths: dict[tuple[str, tuple[str, ...]], dict | None],
    blockers: list[dict],
) -> None:
    """Đăng ký Điều mới chỉ từ Action ADD có nguồn và văn bản đích xác minh được."""
    additions: dict[tuple[str, tuple[str, ...]], list[tuple[dict, dict]]] = defaultdict(list)
    for action in actions:
        if action.get("action_type") != "ADD":
            continue
        version_id = action.get("creates_version_id")
        if not isinstance(version_id, str):
            continue
        version = versions.get(version_id)
        if version is None:
            continue
        structure_path = _version_structure_path(version, identities)
        if (
            not structure_path
            or not all(isinstance(part, str) for part in structure_path)
            or not structure_path[-1].startswith("ARTICLE:")
        ):
            continue
        provision = _lookup(identities, version.get("provision_id"))
        document_ids = {
            value
            for value in (
                action.get("target_document_id"),
                action.get("target_entity_id")
                if action.get("target_entity_type") == "DOCUMENT"
                else None,
                version.get("target_document_id"),
                (provision or {}).get("document_id"),
            )
            if isinstance(value, str)
        }
        document_id = next(iter(document_ids)) if len(document_ids) == 1 else None
        article_path = structure_path
        if not isinstance(document_id, str) or document_id not in documents:
            _add_blocker(
                blockers,
                "DOCUMENT_IDENTITY_CONFLICT"
                if len(document_ids) > 1
                else "DOCUMENT_IDENTITY_MISSING",
                action_id=action["action_id"],
                article_identity_id=(
                    _stable_id("b0-article-identity", document_id, *article_path)
                    if document_id is not None
                    else None
                ),
            )
            continue
        article_id = _stable_id("b0-article-identity", document_id, *article_path)
        if not _action_has_source_provenance(action, artifacts):
            _add_blocker(
                blockers,
                "ACTION_PROVENANCE_MISSING",
                action_id=action["action_id"],
                article_identity_id=article_id,
            )
            continue
        if version.get("target_document_id") is None:
            versions[version_id] = version | {"target_document_id": document_id}
        additions[(document_id, tuple(article_path))].append((action, version))

    for (document_id, article_path), candidates in additions.items():
        if len(candidates) != 1:
            for action, _ in candidates:
                _add_blocker(
                    blockers,
                    "ARTICLE_ACTION_TARGET_AMBIGUOUS",
                    action_id=action["action_id"],
                    article_identity_id=_stable_id(
                        "b0-article-identity", document_id, *article_path
                    ),
                )
            continue
        path_key = (document_id, article_path)
        if path_key in paths:
            if paths[path_key] is None:
                _add_blocker(
                    blockers,
                    "ARTICLE_ANCESTOR_UNRESOLVED",
                    action_id=candidates[0][0]["action_id"],
                    article_identity_id=_stable_id(
                        "b0-article-identity", document_id, *article_path
                    ),
                )
            continue
        article = {
            "provision_id": _stable_id("b0-article-identity", document_id, *article_path),
            "document_id": document_id,
            "node_type": "ARTICLE",
            "label_raw": article_path[-1].split(":", 1)[1],
            "path_raw": list(article_path),
            "parent_id": None,
            "article_add_version_id": candidates[0][1]["version_id"],
        }
        identities[article["provision_id"]] = article
        paths[path_key] = article


def _sibling_identities(
    article: dict,
    addition_version: dict,
    identities: dict[str, dict],
    paths: dict[tuple[str, tuple[str, ...]], dict | None],
) -> tuple[dict, list[dict], list[dict]]:
    structure_key = addition_version.get("structure_key")
    anchor = addition_version.get("addition_anchor")
    if (
        not isinstance(structure_key, list)
        or not structure_key
        or not isinstance(anchor, dict)
        or anchor.get("resolution_status") != "EXACT_ANCHOR_MATCH"
    ):
        raise B0ArticleError("ADD thiếu structure_key hoặc anchor chính xác")
    parent_path = structure_key[:-1]
    candidate_ids = anchor.get("source_node_candidate_ids")
    if isinstance(candidate_ids, list) and candidate_ids:
        parent = _addition_anchor_identity(addition_version, identities, article["document_id"])
    else:
        parent = paths.get((article["document_id"], tuple(parent_path)))
    if parent is None or tuple(anchor.get("anchor_structure_key") or []) != tuple(parent_path):
        raise B0ArticleError("ADD không khớp anchor cấu trúc cha")
    if parent.get("node_type") == "ARTICLE":
        anchor_article = parent
    else:
        anchor_article = None
        current = parent
        seen = set()
        while isinstance(current.get("parent_id"), str):
            parent_id = current["parent_id"]
            if parent_id in seen:
                break
            seen.add(parent_id)
            current = identities.get(parent_id)
            if current is None:
                break
            if current.get("node_type") == "ARTICLE":
                if anchor_article is not None:
                    anchor_article = None
                    break
                anchor_article = current
    if anchor_article is None or anchor_article.get("provision_id") != article.get("provision_id"):
        raise B0ArticleError("ADD không cùng Điều với anchor đã xác minh")
    siblings = [
        row for row in identities.values() if row.get("parent_id") == parent["provision_id"]
    ]
    parent_label = parent.get("label_raw")
    if parent.get("node_type") == "CLAUSE" and isinstance(parent_label, str):
        parent_key = _structure_label_key("CLAUSE", parent_label)
        article_siblings = sorted(
            (
                row
                for row in identities.values()
                if row.get("parent_id") == article["provision_id"]
                and row.get("node_type") == "CLAUSE"
                and isinstance(row.get("label_raw"), str)
                and _structure_label_key("CLAUSE", row["label_raw"]) > parent_key
            ),
            key=lambda row: _structure_label_key("CLAUSE", row["label_raw"]),
        )
    else:
        article_siblings = []
    return parent, siblings, article_siblings


def _apply_action_to_state(
    state: dict,
    action: dict,
    versions: dict[str, dict],
    identities: dict[str, dict],
    paths: dict[tuple[str, tuple[str, ...]], dict | None],
    article: dict,
) -> str:
    action_type = action.get("action_type")
    predecessor_id = action.get("ends_version_id")
    successor_id = action.get("creates_version_id")
    predecessor = _lookup(versions, predecessor_id)
    successor = _lookup(versions, successor_id)
    if action_type in {"AMEND", "REPLACE", "CORRECT", "REPEAL"}:
        if predecessor is None:
            raise B0ArticleError("Action thiếu predecessor version")
        provision = _lookup(identities, predecessor.get("provision_id"))
        if provision is None or provision.get("node_type") not in {"CLAUSE", "POINT"}:
            raise B0ArticleError("predecessor không phải Khoản/Điểm có identity nguồn")
        return _apply_article_action(state["text_raw"], action, predecessor, successor, provision)
    if action_type == "ADD":
        if successor is None:
            raise B0ArticleError("Action bổ sung thiếu successor version")
        provision = _lookup(identities, successor.get("provision_id"))
        if provision is None:
            structure_key = successor.get("structure_key")
            if not isinstance(structure_key, list) or not structure_key:
                raise B0ArticleError("Khoản/Điểm bổ sung thiếu structure_key")
            node_type, label = structure_key[-1].split(":", 1)
            provision = {
                "node_type": node_type,
                "label_raw": label,
                "path_raw": structure_key,
                "document_id": successor.get("target_document_id"),
            }
        if provision.get("node_type") == "ARTICLE":
            raise B0ArticleError("ADD Article phải được xuất thành Điều-version riêng")
        parent, siblings, article_siblings = _sibling_identities(
            article, successor, identities, paths
        )
        if provision.get("node_type") == "POINT":
            parent_article = paths.get(
                (article["document_id"], tuple(parent.get("path_raw", [])[:-1]))
            )
            if parent_article is None:
                raise B0ArticleError("không tìm thấy Điều cha của Điểm bổ sung")
            return _apply_article_addition(
                state["text_raw"], action, successor, provision, siblings, article_siblings
            )
        return _apply_article_addition(state["text_raw"], action, successor, provision, siblings)
    raise B0ArticleError(f"Action chưa hỗ trợ để dựng Điều-version: {action_type}")


def _main_article_source_bounds(
    source_versions: dict[str, dict], identities: dict[str, dict]
) -> tuple[set[str], dict[tuple[str, str], int]]:
    article_documents: set[str] = {
        doc_id
        for identity in identities.values()
        if identity.get("node_type") == "ARTICLE"
        and isinstance((doc_id := identity.get("document_id")), str)
        and not any(
            part.startswith("APPENDIX:")
            for part in (identity.get("path_raw") or [])
            if isinstance(part, str)
        )
    }
    starts_by_source = defaultdict(list)
    for version in source_versions.values():
        identity = _lookup(identities, version.get("provision_id"))
        artifact_id = version.get("artifact_id")
        if (
            identity is None
            or identity.get("node_type") != "ARTICLE"
            or not isinstance(identity.get("document_id"), str)
            or not isinstance(artifact_id, str)
            or any(
                part.startswith("APPENDIX:")
                for part in (identity.get("path_raw") or [])
                if isinstance(part, str)
            )
        ):
            continue
        indexes = version.get("source_element_indexes")
        if (
            not isinstance(indexes, list)
            or not indexes
            or not all(type(index) is int for index in indexes)
        ):
            locator = version.get("artifact_locator")
            match = re.search(r"html_elements\[(\d+)\]", locator or "")
            indexes = [int(match[1])] if match else []
        if indexes:
            starts_by_source[(identity["document_id"], artifact_id)].append(min(indexes))
    first_article_indexes = {key: min(starts) for key, starts in starts_by_source.items()}
    return article_documents, first_article_indexes


def _outside_article_scope_reason(
    version: dict,
    identity: dict | None,
    structure_path: list[str],
    article_documents: set[str],
    first_article_indexes: dict[tuple[str, str], int],
) -> str | None:
    if identity is None or not isinstance(identity.get("document_id"), str):
        return None
    if any(part.startswith("APPENDIX:") for part in structure_path):
        return "APPENDIX_DESCENDANT"
    node_type = identity.get("node_type")
    if node_type in {"APPENDIX", "PART", "CHAPTER", "SECTION", "SUBSECTION"}:
        return "NON_ARTICLE_CONTAINER"
    document_id = identity["document_id"]
    if document_id not in article_documents:
        return "DOCUMENT_HAS_NO_MAIN_ARTICLE_STRUCTURE"
    artifact_id = version.get("artifact_id")
    first_article_index = (
        first_article_indexes.get((document_id, artifact_id))
        if isinstance(artifact_id, str)
        else None
    )
    if first_article_index is None:
        return None
    indexes = version.get("source_element_indexes")
    if (
        not isinstance(indexes, list)
        or not indexes
        or not all(type(index) is int for index in indexes)
    ):
        locator = version.get("artifact_locator")
        match = re.search(r"html_elements\[(\d+)\]", locator or "")
        indexes = [int(match[1])] if match else []
    if not indexes:
        return None
    if max(indexes) < first_article_index:
        return "PRE_ARTICLE_MATERIAL"
    return None


def _make_source_coverage(
    source_ids: list[str],
    source_versions: dict[str, dict],
    identities: dict[str, dict],
    paths: dict[tuple[str, tuple[str, ...]], dict | None],
    articles: list[dict],
    blockers: list[dict],
) -> list[dict]:
    rows = []
    article_documents, first_article_indexes = _main_article_source_bounds(
        source_versions, identities
    )
    by_version = defaultdict(list)
    for article in articles:
        for version_id in article["source_version_ids"]:
            by_version[version_id].append(article["article_version_id"])
    for version_id in source_ids:
        version = source_versions.get(version_id)
        article, structure_path, reason = _article_reference(version or {}, identities, paths)
        if reason:
            _add_blocker(blockers, reason, source_version_id=version_id)
            rows.append(
                {
                    "source_version_id": version_id,
                    "source_membership": "C1_P1_LOGICAL_UNITS",
                    "status": "BLOCKED",
                    "reason": reason,
                    "article_version_ids": [],
                }
            )
        elif article is None:
            identity = _lookup(identities, (version or {}).get("provision_id"))
            outside_reason = _outside_article_scope_reason(
                version or {}, identity, structure_path, article_documents, first_article_indexes
            )
            blocked = outside_reason is None
            if blocked:
                outside_reason = "ARTICLE_ANCESTOR_UNRESOLVED"
                _add_blocker(
                    blockers,
                    outside_reason,
                    source_version_id=version_id,
                    structure_path=structure_path,
                )
            rows.append(
                {
                    "source_version_id": version_id,
                    "source_membership": "C1_P1_LOGICAL_UNITS",
                    "status": "BLOCKED" if blocked else "OUTSIDE_ARTICLE_SCOPE",
                    "reason": outside_reason,
                    "structure_path": structure_path,
                    "source_provenance": _version_provenance(version_id, version or {}, identities),
                    "article_version_ids": [],
                }
            )
        else:
            article_versions = sorted(set(by_version.get(version_id, [])))
            if not article_versions:
                _add_blocker(
                    blockers,
                    "SOURCE_VERSION_NOT_MAPPED_TO_ARTICLE_VERSION",
                    source_version_id=version_id,
                    article_identity_id=article["provision_id"],
                )
            rows.append(
                {
                    "source_version_id": version_id,
                    "source_membership": "C1_P1_LOGICAL_UNITS",
                    "article_identity_id": article["provision_id"],
                    "status": "MAPPED" if article_versions else "BLOCKED",
                    "reason": None if article_versions else "SOURCE_VERSION_NOT_MAPPED",
                    "article_version_ids": sorted(set(article_versions)),
                }
            )
    logical_source_ids = set(source_ids)
    for version_id in sorted(set(by_version) - logical_source_ids):
        sources = [
            source
            for article in articles
            for source in article["source_version_provenance"]
            if source["version_id"] == version_id
        ]
        rows.append(
            {
                "source_version_id": version_id,
                "source_membership": "B0_ARTICLE_PROVENANCE_ONLY",
                "status": "B0_ONLY_ARTICLE_ROOT"
                if any(source.get("node_type") == "ARTICLE" for source in sources)
                else "B0_ONLY_DERIVATION_SOURCE",
                "reason": "NOT_IN_C1_P1_LOGICAL_UNITS",
                "article_version_ids": sorted(set(by_version[version_id])),
            }
        )
    return rows


def build_b0_articles(
    catalog_path: str | Path,
    source_manifest_path: str | Path,
    identity_dir: str | Path,
    reconstruction_dir: str | Path,
    domain_scope_dir: str | Path,
    domain_boundary_dir: str | Path,
    logical_units_dir: str | Path,
    output_dir: str | Path,
    *,
    transitions_dir: str | Path | None = None,
) -> dict:
    """Tạo Điều-version và cửa sổ B0 từ các output expand đã xác minh."""
    paths = {
        "catalog": Path(catalog_path),
        "source_manifest": Path(source_manifest_path),
        "identity": Path(identity_dir),
        "reconstruction": Path(reconstruction_dir),
        "domain_scope": Path(domain_scope_dir),
        "domain_boundary": Path(domain_boundary_dir),
        "logical_units": Path(logical_units_dir),
        "output": Path(output_dir),
    }
    for label, path in paths.items():
        if path.resolve().parts.count("expand") != 1:
            raise B0ArticleError(f"namespace của {label} phải là expand: {path}")

    catalog, catalog_sha256 = load_catalog(paths["catalog"])
    snapshot = catalog["snapshot_cutoff"]
    source_manifest = json.loads(paths["source_manifest"].read_text(encoding="utf-8"))
    if (
        not isinstance(source_manifest, dict)
        or source_manifest.get("snapshot_cutoff") != snapshot
        or not isinstance(source_manifest.get("artifacts"), list)
    ):
        raise B0ArticleError("source manifest không khớp snapshot")
    source_manifest_sha256 = _sha256(paths["source_manifest"])
    artifacts = _unique_rows(source_manifest["artifacts"], "artifact_id", "artifact")
    catalog_artifact_rows = catalog.get("artifacts")
    catalog_sources = catalog.get("sources")
    if not isinstance(catalog_artifact_rows, list) or not isinstance(catalog_sources, dict):
        raise B0ArticleError("catalog thiếu artifact hoặc source registry")
    catalog_artifacts = _unique_rows(catalog_artifact_rows, "artifact_key", "catalog artifact")

    _, identity_hashes = _verified_stage(
        paths["identity"], "identity", catalog_sha256, snapshot, ("documents.jsonl",)
    )
    reconstruction_run, reconstruction_hashes = _verified_stage(
        paths["reconstruction"],
        "reconstruction",
        catalog_sha256,
        snapshot,
        ("provision_identities.jsonl", "provision_versions.jsonl"),
    )
    scope_run, scope_hashes = _verified_stage(
        paths["domain_scope"],
        "domain scope",
        catalog_sha256,
        snapshot,
        ("domain_normative_legislative_actions.jsonl",),
    )
    b0_scope_names = ("b0_legislative_actions.jsonl", "b0_provision_versions.jsonl")
    has_b0_scope = scope_run.get("schema_version") == 3 or any(
        name in scope_run.get("output_sha256", {}) for name in b0_scope_names
    )
    if has_b0_scope:
        _, b0_scope_hashes = _verified_stage(
            paths["domain_scope"], "domain scope B0", catalog_sha256, snapshot, b0_scope_names
        )
        scope_hashes.update(b0_scope_hashes)
    boundary_run, boundary_hashes = _verified_stage(
        paths["domain_boundary"],
        "domain boundary",
        catalog_sha256,
        snapshot,
        (
            "boundary_normative_legislative_actions.jsonl",
            "domain_temporal_provision_versions.jsonl",
        ),
    )
    document_endpoints = set()
    transition_sha = None
    transition_binding = boundary_run.get("inputs", {}).get(
        "transition_provision_transition_candidates.jsonl"
    )
    if transition_binding is not None and transitions_dir is None:
        raise B0ArticleError("B0 thiếu transitions cùng lineage của domain boundary")
    if transitions_dir is not None:
        _, hashes = _verified_stage(
            Path(transitions_dir),
            "transitions",
            catalog_sha256,
            snapshot,
            ("provision_transition_candidates.jsonl",),
        )
        transition_sha = hashes["provision_transition_candidates.jsonl"]
        if transition_binding != transition_sha:
            raise B0ArticleError("B0 transition dependency checksum mismatch")
        document_endpoints = {
            (row["action_id"], row.get("predecessor_version_id"), row.get("successor_version_id"))
            for row in _iter_jsonl(Path(transitions_dir) / "provision_transition_candidates.jsonl")
            if row.get("chain_status") == "CHAIN_READY_REPEAL"
            and row.get("action_type") in {"REPEAL", "REPLACE"}
            and row.get("target_scope_kind") == "DOCUMENT"
            and row.get("target_resolution_status") == "EXACT_DOCUMENT_SCOPE"
            and row.get("reference_scope_complete") is True
            and row.get("document_scope_operation") in {"REPEAL", "REPLACE"}
            and row.get("content_status") == "REPEAL_END_ONLY"
            and row.get("successor_version_id") is None
        }
    logical_run, logical_hashes = _verified_stage(
        paths["logical_units"],
        "logical units",
        catalog_sha256,
        snapshot,
        ("logical_retrieval_units.jsonl",),
    )
    if logical_run.get("schema_version") != 2 or not isinstance(
        logical_run.get("logical_units_run_id"), str
    ):
        raise B0ArticleError("logical units sai schema")
    expected_inputs = (
        (
            "reconstruction",
            reconstruction_run,
            "identity_documents",
            identity_hashes["documents.jsonl"],
        ),
        (
            "domain_scope",
            scope_run,
            "identity_documents",
            identity_hashes["documents.jsonl"],
        ),
        (
            "domain_scope",
            scope_run,
            "reconstruction_provision_identities.jsonl",
            reconstruction_hashes["provision_identities.jsonl"],
        ),
        (
            "domain_scope",
            scope_run,
            "reconstruction_provision_versions.jsonl",
            reconstruction_hashes["provision_versions.jsonl"],
        ),
        (
            "domain_boundary",
            boundary_run,
            "identity_documents.jsonl",
            identity_hashes["documents.jsonl"],
        ),
        (
            "domain_boundary",
            boundary_run,
            "reconstruction_provision_identities.jsonl",
            reconstruction_hashes["provision_identities.jsonl"],
        ),
        (
            "domain_boundary",
            boundary_run,
            "reconstruction_provision_versions.jsonl",
            reconstruction_hashes["provision_versions.jsonl"],
        ),
        (
            "domain_boundary",
            boundary_run,
            "domain_scope_normative_actions.jsonl",
            scope_hashes["domain_normative_legislative_actions.jsonl"],
        ),
        ("logical_units", logical_run, "source_manifest.json", source_manifest_sha256),
        (
            "logical_units",
            logical_run,
            "identity_documents.jsonl",
            identity_hashes["documents.jsonl"],
        ),
        (
            "logical_units",
            logical_run,
            "reconstruction_provision_identities.jsonl",
            reconstruction_hashes["provision_identities.jsonl"],
        ),
        (
            "logical_units",
            logical_run,
            "reconstruction_provision_versions.jsonl",
            reconstruction_hashes["provision_versions.jsonl"],
        ),
        (
            "logical_units",
            logical_run,
            "domain_scope_actions.jsonl",
            scope_hashes["domain_normative_legislative_actions.jsonl"],
        ),
        (
            "logical_units",
            logical_run,
            "domain_boundary_actions.jsonl",
            boundary_hashes["boundary_normative_legislative_actions.jsonl"],
        ),
        (
            "logical_units",
            logical_run,
            "domain_temporal_versions.jsonl",
            boundary_hashes["domain_temporal_provision_versions.jsonl"],
        ),
    )
    blockers: list[dict] = []
    for stage, run, input_name, checksum in expected_inputs:
        actual = run.get("inputs", {}).get(input_name)
        if actual != checksum:
            _add_blocker(
                blockers,
                "LINEAGE_INPUT_MISMATCH",
                stage=stage,
                input_name=input_name,
                expected_sha256=checksum,
                recorded_sha256=actual,
            )

    documents = _load_documents(paths["identity"] / "documents.jsonl")
    identities, structure_paths = _identities(
        paths["reconstruction"] / "provision_identities.jsonl"
    )
    source_ids = []
    source_unit_types = Counter()
    unknown_temporal_ids = set()
    for unit in _iter_jsonl(paths["logical_units"] / "logical_retrieval_units.jsonl"):
        source_unit_types[unit.get("unit_type", "UNKNOWN")] += 1
        if unit.get("unit_type") != "PROVISION_VERSION":
            continue
        version_id = unit.get("source_entity_id")
        if not isinstance(version_id, str) or version_id in source_ids:
            raise B0ArticleError(f"logical unit có source_entity_id thiếu hoặc trùng: {version_id}")
        source_ids.append(version_id)
        temporal = unit.get("temporal") or {}
        interval = temporal.get("legal_interval") or {}
        if (
            unit.get("verification_status") in {"UNKNOWN", "CONFLICT"}
            or interval.get("start_bound_state") in {"UNKNOWN", "CONFLICT"}
            or interval.get("end_bound_state") in {"UNKNOWN", "CONFLICT"}
        ):
            unknown_temporal_ids.add(version_id)
    if not source_ids:
        raise B0ArticleError("logical units không có PROVISION_VERSION")

    actions, action_conflicts = _load_actions(
        (
            paths["domain_scope"]
            / (
                "b0_legislative_actions.jsonl"
                if has_b0_scope
                else "domain_normative_legislative_actions.jsonl"
            ),
            paths["domain_boundary"] / "boundary_normative_legislative_actions.jsonl",
        )
    )
    for action_id in sorted(action_conflicts):
        _add_blocker(blockers, "ACTION_ID_CONFLICT", action_id=action_id)
    eligible_actions = [
        action
        for action in actions
        if action.get("verification_status") == "VERIFIED_LEGISLATIVE_TRANSITION"
        and action.get("normative_transition_eligible") is True
    ]
    needed_version_ids = set(source_ids)
    for action in eligible_actions:
        needed_version_ids.update(
            value
            for value in (action.get("creates_version_id"), action.get("ends_version_id"))
            if isinstance(value, str)
        )
    versions = _load_versions(
        paths["reconstruction"] / "provision_versions.jsonl", needed_version_ids
    )
    if has_b0_scope:
        retained_versions = _load_versions(
            paths["domain_scope"] / "b0_provision_versions.jsonl", needed_version_ids
        )
        for action in _iter_jsonl(paths["domain_scope"] / "b0_legislative_actions.jsonl"):
            if any(
                action.get(key) and action[key] not in retained_versions
                for key in ("creates_version_id", "ends_version_id")
            ):
                raise B0ArticleError("Action giữ nội dung B0 thiếu endpoint trong scope")
        for version_id, row in retained_versions.items():
            versions[version_id] = _merge_version_rows(versions.get(version_id), row)
    boundary_versions = _load_versions(
        paths["domain_boundary"] / "domain_temporal_provision_versions.jsonl",
        needed_version_ids,
    )
    for version_id, row in boundary_versions.items():
        versions[version_id] = _merge_version_rows(versions.get(version_id), row)

    _register_verified_article_additions(
        eligible_actions, versions, artifacts, documents, identities, structure_paths, blockers
    )

    scope_differences: list[dict] = []
    article_targets: dict[str, dict] = {}
    source_article_ids: dict[str, str | None] = {}
    source_versions_by_article: dict[str, list[str]] = defaultdict(list)
    for version_id in source_ids:
        version = versions.get(version_id)
        if version is None:
            _add_blocker(blockers, "SOURCE_VERSION_MISSING", source_version_id=version_id)
            continue
        article, structure_path, reason = _article_reference(version, identities, structure_paths)
        if reason:
            _add_blocker(blockers, reason, source_version_id=version_id)
        elif article is None:
            source_article_ids[version_id] = None
            scope_differences.append(
                {
                    "source_version_id": version_id,
                    "reason": "NO_ARTICLE_ANCESTOR",
                    "structure_path": structure_path,
                }
            )
        else:
            source_article_ids[version_id] = article["provision_id"]
            article_targets[article["provision_id"]] = article
            source_versions_by_article[article["provision_id"]].append(version_id)

    article_actions: dict[str, list[dict]] = defaultdict(list)
    direct_action_versions: dict[str, list[tuple[dict, dict]]] = defaultdict(list)
    for action in eligible_actions:
        endpoint_id = action.get("creates_version_id") or action.get("ends_version_id")
        endpoint = _lookup(versions, endpoint_id)
        if endpoint is None:
            _add_blocker(
                blockers,
                "ACTION_VERSION_MISSING",
                action_id=action["action_id"],
                source_version_id=endpoint_id,
            )
            continue
        article, structure_path, reason = _article_reference(endpoint, identities, structure_paths)
        if reason:
            _add_blocker(blockers, reason, action_id=action["action_id"])
            continue
        if article is None:
            scope_differences.append(
                {
                    "action_id": action["action_id"],
                    "reason": "ACTION_OUTSIDE_ARTICLE_SCOPE",
                    "structure_path": structure_path,
                }
            )
            continue
        article_targets[article["provision_id"]] = article
        if not _action_has_source_provenance(action, artifacts):
            _add_blocker(
                blockers,
                "ACTION_PROVENANCE_MISSING",
                action_id=action["action_id"],
                article_identity_id=article["provision_id"],
            )
            continue
        if (
            (
                (transitions_dir is None and action.get("action_type") == "REPLACE")
                or (
                    action["action_id"],
                    action.get("ends_version_id"),
                    action.get("creates_version_id"),
                )
                in document_endpoints
            )
            and action.get("target_entity_type") == "DOCUMENT"
            and action.get("target_entity_id") == article["document_id"]
            and action.get("creates_version_id") is None
            and isinstance(action.get("ends_version_id"), str)
            and action.get("normative_transition_eligible") is True
            and action.get("verification_status") == "VERIFIED_LEGISLATIVE_TRANSITION"
        ):
            # Kết thúc văn bản cũ không tạo nội dung Điều mới để B0 áp sửa.
            scope_differences.append(
                {
                    "action_id": action["action_id"],
                    "article_identity_id": article["provision_id"],
                    "ends_version_id": action["ends_version_id"],
                    "reason": "DOCUMENT_END_ONLY_NO_CONTENT_VERSION",
                }
            )
            continue
        if _version_structure_path(endpoint, identities) == article.get("path_raw"):
            if action.get("creates_version_id"):
                direct_action_versions[article["provision_id"]].append((endpoint, action))
        elif action.get("action_type") in {"AMEND", "REPLACE", "CORRECT", "REPEAL", "ADD"}:
            article_actions[article["provision_id"]].append(action)

    root_versions: dict[str, dict[str, tuple[dict, dict | None]]] = defaultdict(dict)
    for row in _iter_jsonl(paths["reconstruction"] / "provision_versions.jsonl"):
        if row.get("provision_id") in article_targets:
            version_id = row.get("version_id")
            if not isinstance(version_id, str):
                raise B0ArticleError("Điều-version reconstruction thiếu version_id")
            merged = _merge_version_rows(versions.get(version_id), row)
            versions[version_id] = merged
            root_versions[row["provision_id"]][version_id] = (merged, None)
    for version_id in source_ids:
        row = versions.get(version_id)
        structure_path = _version_structure_path(row or {}, identities)
        if not row or not structure_path or not structure_path[-1].startswith("ARTICLE:"):
            continue
        article, _, reason = _article_reference(row, identities, structure_paths)
        if not reason and article and article["provision_id"] in article_targets:
            root_versions[article["provision_id"]][version_id] = (row, None)
    for article_id, article in article_targets.items():
        document = documents.get(article["document_id"])
        if document is None:
            _add_blocker(blockers, "DOCUMENT_IDENTITY_MISSING", article_identity_id=article_id)
            continue
        for row, action in direct_action_versions[article_id]:
            root_versions[article_id][row["version_id"]] = (row, action)

    article_rows: dict[str, dict] = {}
    current_states: dict[str, list[dict]] = {}
    for article_id, article in article_targets.items():
        document = documents.get(article["document_id"])
        roots = root_versions.get(article_id, {})
        if not roots:
            _add_blocker(blockers, "ARTICLE_VERSION_MISSING", article_identity_id=article_id)
            continue
        current_states[article_id] = []
        for source, source_action in roots.values():
            source = _with_source_provenance(source)
            text = _normalized_text(source)
            artifact_id = source.get("artifact_id")
            if not text:
                _add_blocker(
                    blockers,
                    "ARTICLE_CONTENT_MISSING",
                    article_identity_id=article_id,
                    source_version_id=source.get("version_id"),
                )
                continue
            if not isinstance(artifact_id, str) or artifact_id not in artifacts:
                _add_blocker(
                    blockers,
                    "ARTICLE_PROVENANCE_MISSING",
                    article_identity_id=article_id,
                    source_version_id=source.get("version_id"),
                )
                continue
            source = source | {
                "snapshot_cutoff": snapshot,
                "content_origin": "RAW" if source.get("text_raw") else "NORMALIZED",
            }
            source_ids_for_article = {source["version_id"]}
            for source_id in source_versions_by_article[article_id]:
                selected_version = versions.get(source_id)
                structure_path = _version_structure_path(selected_version or {}, identities)
                provision = _lookup(identities, (selected_version or {}).get("provision_id"))
                if (
                    selected_version
                    and source_article_ids.get(source_id) == article_id
                    and structure_path[: len(article["path_raw"])] == article["path_raw"]
                ):
                    if structure_path == article["path_raw"]:
                        if source_id == source.get("version_id"):
                            source_ids_for_article.add(source_id)
                        continue
                else:
                    continue
                if provision is None:
                    node_type, _, label = structure_path[-1].partition(":")
                    provision = {"node_type": node_type, "label_raw": label}
                if _has_article_composition_provenance(source, selected_version):
                    source_ids_for_article.add(source_id)
            if source_action:
                source_ids_for_article.update(
                    version_id
                    for version_id in (
                        source_action.get("ends_version_id"),
                        source_action.get("creates_version_id"),
                    )
                    if isinstance(version_id, str) and version_id in versions
                )
            row = _article_row(
                article,
                document,
                source,
                text,
                source_ids_for_article,
                [source_action] if source_action else [],
                versions,
                identities,
                blockers,
            )
            article_rows[row["article_version_id"]] = row
            state = {
                "article_identity_id": article_id,
                "document_id": article["document_id"],
                "text_raw": text,
                "root_source": source,
                "source_version_ids": source_ids_for_article,
                "source_action_ids": [source_action["action_id"]] if source_action else [],
                "action_rows": [source_action] if source_action else [],
                "artifact_ids": {artifact_id},
                "snapshot_cutoff": snapshot,
            }
            state["artifact_ids"].update(
                versions[version_id].get("artifact_id")
                for version_id in source_ids_for_article
                if version_id in versions
                and isinstance(versions[version_id].get("artifact_id"), str)
            )
            current_states[article_id].append(state)

    for article_id, action_rows in article_actions.items():
        if article_id not in current_states:
            continue
        pending = sorted(action_rows, key=lambda row: row["action_id"])
        while pending:
            progressed = False
            failure_reasons = {}
            for action in pending:
                predecessor = versions.get(action.get("ends_version_id"))
                predecessor_artifact = (predecessor or {}).get("artifact_id")
                possible = []
                failures = []
                for state in current_states[article_id]:
                    if predecessor_artifact in state["artifact_ids"] or not isinstance(
                        predecessor_artifact, str
                    ):
                        try:
                            new_text = _apply_action_to_state(
                                state,
                                action,
                                versions,
                                identities,
                                structure_paths,
                                article_targets[article_id],
                            )
                        except B0ArticleError as error:
                            failures.append(str(error))
                        else:
                            possible.append((state, new_text))
                if not possible:
                    failure_reasons[action["action_id"]] = sorted(set(failures))
                    continue
                if len(possible) != 1:
                    _add_blocker(
                        blockers,
                        "ARTICLE_ACTION_TARGET_AMBIGUOUS",
                        action_id=action["action_id"],
                        article_identity_id=article_id,
                    )
                    pending.remove(action)
                    progressed = True
                    break
                state, new_text = possible[0]
                state["text_raw"] = new_text
                state["source_action_ids"].append(action["action_id"])
                state["action_rows"].append(action)
                state["source_version_ids"].update(
                    version_id
                    for version_id in (
                        action.get("ends_version_id"),
                        action.get("creates_version_id"),
                    )
                    if isinstance(version_id, str)
                )
                if isinstance(action.get("artifact_id"), str):
                    state["artifact_ids"].add(action["artifact_id"])
                pending.remove(action)
                progressed = True
                break
            if not progressed:
                for action in pending:
                    _add_blocker(
                        blockers,
                        "ARTICLE_ACTION_UNRESOLVED",
                        action_id=action["action_id"],
                        article_identity_id=article_id,
                        failure_reasons=failure_reasons.get(action["action_id"], []),
                    )
                break
        for state in current_states[article_id]:
            if state["source_action_ids"]:
                source = state["root_source"] | {"snapshot_cutoff": snapshot}
                row = _article_row(
                    article_targets[article_id],
                    documents[article_targets[article_id]["document_id"]],
                    source,
                    state["text_raw"],
                    state["source_version_ids"],
                    state["action_rows"],
                    versions,
                    identities,
                    blockers,
                )
                article_rows[row["article_version_id"]] = row

    # Dedupe article versions and map each input version back to its complete Điều.
    articles = sorted(article_rows.values(), key=lambda row: row["article_version_id"])
    source_versions = {version_id: versions.get(version_id, {}) for version_id in source_ids}
    coverage_rows = _make_source_coverage(
        source_ids,
        source_versions,
        identities,
        structure_paths,
        articles,
        blockers,
    )
    blockers = [json.loads(line) for line in sorted({_json_line(blocker) for blocker in blockers})]

    output_dir_path = paths["output"]
    output_dir_path.parent.mkdir(parents=True, exist_ok=True)
    output_dir_path.mkdir(parents=True, exist_ok=True)
    output_names = (
        "b0_article_versions.jsonl",
        "logical_retrieval_units.jsonl",
        "source_coverage.jsonl",
        "coverage_report.json",
    )
    try:
        with tempfile.TemporaryDirectory(
            prefix=".b0-articles-", dir=output_dir_path.parent
        ) as temp:
            staging = Path(temp)
            article_path = staging / output_names[0]
            units_path = staging / output_names[1]
            coverage_path = staging / output_names[2]
            with (
                article_path.open("w", encoding="utf-8") as article_file,
                units_path.open("w", encoding="utf-8") as units_file,
                coverage_path.open("w", encoding="utf-8") as coverage_file,
            ):
                window_count = 0
                for article in articles:
                    citation_provenance = _article_citation_provenance(
                        article,
                        artifacts,
                        catalog_artifacts,
                        catalog_sources,
                        source_manifest_sha256,
                        catalog_sha256,
                    )
                    article_file.write(_json_line(article))
                    header = (
                        f"[DOCUMENT] {article['document_label']}\n"
                        f"[STRUCTURE] {article['article_label']}"
                    )
                    for window_index, window in enumerate(_window_slices(article["text_raw"])):
                        retrieval_text = f"{header}\n[TEXT] {window['text']}"
                        units_file.write(
                            _json_line(
                                {
                                    "unit_id": _stable_id(
                                        "b0-window",
                                        article["article_version_id"],
                                        window_index,
                                        window["word_start"],
                                        window["word_end"],
                                        hashlib.sha256(window["text"].encode("utf-8")).hexdigest(),
                                    ),
                                    "snapshot_cutoff": snapshot,
                                    "version_id": article["article_version_id"],
                                    "source_entity_type": "PROVISION_VERSION",
                                    "source_entity_id": article["article_version_id"],
                                    "unit_type": "PROVISION_VERSION",
                                    "context_header": header,
                                    "text_raw": window["text"],
                                    "retrieval_text": retrieval_text,
                                    "content_hash": hashlib.sha256(
                                        retrieval_text.encode("utf-8")
                                    ).hexdigest(),
                                    "verification_status": "B0_SOURCE_BOUND_CONTENT",
                                    "normative_retrieval_eligible": False,
                                    "provenance": citation_provenance,
                                    "temporal": {},
                                    "window_index": window_index,
                                    "word_start": window["word_start"],
                                    "word_end": window["word_end"],
                                    "total_words": len(article["text_raw"].split()),
                                }
                            )
                        )
                        window_count += 1
                for row in coverage_rows:
                    coverage_file.write(_json_line(row))
            report = {
                "schema_version": 1,
                "status": "BLOCKED" if blockers else "SUCCEEDED",
                "snapshot_cutoff": snapshot,
                "source_comparison": {
                    "systems": ["B0", "C1/P1"],
                    "c1_p1_logical_source_versions": len(source_ids),
                    "c1_p1_versions_mapped_to_b0": sum(
                        row["status"] == "MAPPED"
                        for row in coverage_rows
                        if row["source_membership"] == "C1_P1_LOGICAL_UNITS"
                    ),
                    "c1_p1_versions_outside_article_scope": sum(
                        row["status"] == "OUTSIDE_ARTICLE_SCOPE"
                        for row in coverage_rows
                        if row["source_membership"] == "C1_P1_LOGICAL_UNITS"
                    ),
                    "c1_p1_versions_blocked": sum(
                        row["status"] == "BLOCKED"
                        for row in coverage_rows
                        if row["source_membership"] == "C1_P1_LOGICAL_UNITS"
                    ),
                    "b0_only_article_roots": sum(
                        row["status"] == "B0_ONLY_ARTICLE_ROOT" for row in coverage_rows
                    ),
                    "b0_only_derivation_sources": sum(
                        row["status"] == "B0_ONLY_DERIVATION_SOURCE" for row in coverage_rows
                    ),
                    "temporal_eligibility_filter_applied": False,
                    "graph_expansion_applied": False,
                },
                "scope_differences": scope_differences,
                "blockers": blockers,
                "counts": {
                    "logical_source_versions": len(source_ids),
                    "source_versions_with_unknown_temporal_status": len(unknown_temporal_ids),
                    "article_versions": len(articles),
                    "retrieval_windows": window_count,
                    "source_versions_mapped": sum(
                        row["status"] == "MAPPED" for row in coverage_rows
                    ),
                    "source_versions_outside_article_scope": sum(
                        row["status"] == "OUTSIDE_ARTICLE_SCOPE" for row in coverage_rows
                    ),
                    "source_versions_blocked": sum(
                        row["status"] == "BLOCKED" for row in coverage_rows
                    ),
                    "b0_only_article_roots": sum(
                        row["status"] == "B0_ONLY_ARTICLE_ROOT" for row in coverage_rows
                    ),
                    "b0_only_derivation_sources": sum(
                        row["status"] == "B0_ONLY_DERIVATION_SOURCE" for row in coverage_rows
                    ),
                    "source_unit_types": dict(sorted(source_unit_types.items())),
                    "scope_difference_count": len(scope_differences),
                    "blocker_count": len(blockers),
                },
            }
            report_path = staging / output_names[3]
            report_path.write_text(_json_line(report), encoding="utf-8")
            output_hashes = {name: _sha256(staging / name) for name in output_names}
            run = {
                "schema_version": 2,
                "logical_units_run_id": logical_run["logical_units_run_id"],
                "b0_article_run_id": str(uuid.uuid4()),
                "status": report["status"],
                "snapshot_cutoff": snapshot,
                "catalog_sha256": catalog_sha256,
                "inputs": {
                    **(
                        {"transition_provision_transition_candidates.jsonl": transition_sha}
                        if transition_sha
                        else {}
                    ),
                    **(
                        {
                            "b0_scope_actions.jsonl": scope_hashes["b0_legislative_actions.jsonl"],
                            "b0_scope_versions.jsonl": scope_hashes["b0_provision_versions.jsonl"],
                        }
                        if has_b0_scope
                        else {}
                    ),
                    "catalog.json": catalog_sha256,
                    "source_manifest.json": source_manifest_sha256,
                    "identity_documents.jsonl": identity_hashes["documents.jsonl"],
                    "reconstruction_provision_identities.jsonl": reconstruction_hashes[
                        "provision_identities.jsonl"
                    ],
                    "reconstruction_provision_versions.jsonl": reconstruction_hashes[
                        "provision_versions.jsonl"
                    ],
                    "domain_scope_actions.jsonl": scope_hashes[
                        "domain_normative_legislative_actions.jsonl"
                    ],
                    "domain_boundary_actions.jsonl": boundary_hashes[
                        "boundary_normative_legislative_actions.jsonl"
                    ],
                    "domain_temporal_versions.jsonl": boundary_hashes[
                        "domain_temporal_provision_versions.jsonl"
                    ],
                    "logical_retrieval_units.jsonl": logical_hashes[
                        "logical_retrieval_units.jsonl"
                    ],
                },
                "counts": report["counts"],
                "window_words": _WINDOW_WORDS,
                "window_overlap_words": _WINDOW_OVERLAP,
                "output_sha256": output_hashes,
            }
            run_path = staging / "run.json"
            run_path.write_text(_json_line(run), encoding="utf-8")
            for name in output_names:
                (staging / name).replace(output_dir_path / name)
            run_path.replace(output_dir_path / "run.json")
    except OSError as error:
        raise B0ArticleError(f"không thể công bố artifact B0 tại {output_dir_path}") from error
    return run


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    for name in (
        "catalog",
        "source_manifest",
        "identity_dir",
        "reconstruction_dir",
        "domain_scope_dir",
        "domain_boundary_dir",
        "logical_units_dir",
        "output_dir",
    ):
        parser.add_argument(name)
    parser.add_argument("--transitions-dir")
    args = parser.parse_args(argv)
    try:
        result = build_b0_articles(
            args.catalog,
            args.source_manifest,
            args.identity_dir,
            args.reconstruction_dir,
            args.domain_scope_dir,
            args.domain_boundary_dir,
            args.logical_units_dir,
            args.output_dir,
            transitions_dir=args.transitions_dir,
        )
    except (OSError, TypeError, ValueError) as error:
        parser.exit(1, f"error: {error}\n")
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
