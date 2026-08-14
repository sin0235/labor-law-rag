"""E2E hẹp: parse cấu trúc → phiên bản nền → trích xuất thay thế toàn văn."""

import hashlib
import json
from collections import Counter
from io import StringIO

from labor_law_rag.parsing.structure import _parse_html
from labor_law_rag.parsing.vbpl import _stable_id
from labor_law_rag.temporal.reconstruct import _COMPOSED_VERSION_KIND, _write_structure_snapshot
from labor_law_rag.temporal.transitions import _has_composed_base_version, _replacement_content

_OUTPUT_NAMES = (
    "provision_identities.jsonl",
    "provision_versions.jsonl",
    "effectivity_intervals.jsonl",
)

_BASE_ARTICLE = (
    '<p class="prov-article">Điều 5. Hợp đồng lao động</p>'
    '<p class="prov-clause">1. Nội dung cũ khoản một.</p>'
    '<p class="prov-clause">2. Nội dung cũ khoản hai.</p>'
)
_BASE_ARTICLE_TEXT = "Điều 5. Hợp đồng lao động 1. Nội dung cũ khoản một. 2. Nội dung cũ khoản hai."


def _document(document_id, content):
    return {
        "document_id": document_id,
        "document_candidate_id": document_id,
        "artifact_id": f"artifact:{document_id}",
        "identity_status": "UNIQUE_NUMBER",
        "content_sha256": hashlib.sha256(content.encode()).hexdigest(),
        "content_locator": "$.data.documentContent.content",
    }


def _amending(quoted):
    return (
        '<p class="prov-article">Điều 1. Sửa đổi, bổ sung</p>'
        f'<p class="prov-clause">1. Sửa đổi Điều 5 như sau: “{quoted}”</p>'
    )


def _amending_clause(quoted):
    content = _amending(quoted)
    nodes, _ = _parse_html(_document("vbpl:amend", content), content)
    return next(node for node in nodes if node["node_type"] == "CLAUSE")


def _base_versions(tmp_path):
    nodes, _ = _parse_html(_document("vbpl:base", _BASE_ARTICLE), _BASE_ARTICLE)
    structure_path = tmp_path / "structure_candidates.jsonl"
    structure_path.write_text(
        "".join(json.dumps(node, ensure_ascii=False) + "\n" for node in nodes),
        encoding="utf-8",
    )
    files = {name: StringIO() for name in _OUTPUT_NAMES}
    counts = Counter()
    _write_structure_snapshot(files, counts, {}, structure_path)
    versions = [
        json.loads(line)
        for line in files["provision_versions.jsonl"].getvalue().splitlines()
        if line
    ]
    return versions, counts


def _composed(tmp_path):
    versions, _ = _base_versions(tmp_path)
    return next(
        version for version in versions if version["version_kind"] == _COMPOSED_VERSION_KIND
    )


def test_parsed_article_gets_a_base_version_composed_from_its_clauses(tmp_path):
    versions, counts = _base_versions(tmp_path)
    composed = [
        version for version in versions if version["version_kind"] == _COMPOSED_VERSION_KIND
    ]

    assert len(versions) == 3
    assert len(composed) == 1
    assert composed[0]["text_normalized"] == _BASE_ARTICLE_TEXT
    assert composed[0]["composed_descendant_count"] == 2
    assert counts["provision_versions_composed"] == 1


def test_whole_article_replacement_stays_gated_by_default():
    clause = _amending_clause("Điều 5. Nội dung mới.")

    result = _replacement_content(clause["direct_content"], ["ARTICLE:5"])

    assert result["status"] == "ARTICLE_REQUIRES_STRUCTURAL_REPARSE"


def test_whole_article_replacement_extracts_once_a_composed_base_exists(tmp_path):
    composed = _composed(tmp_path)
    quoted = "Điều 5. Hợp đồng lao động 1. Nội dung mới khoản một. 2. Nội dung cũ khoản hai."
    clause = _amending_clause(quoted)

    assert _has_composed_base_version(
        {composed["provision_id"]: [composed]}, composed["provision_id"]
    )

    result = _replacement_content(clause["direct_content"], ["ARTICLE:5"], allow_article=True)

    assert result["status"] == "FULL_REPLACEMENT_EXTRACTED"
    assert result["text_normalized"] == quoted
    assert result["content_hash"] != composed["content_hash"]


def test_reenacting_the_article_verbatim_lands_on_the_same_version_id(tmp_path):
    composed = _composed(tmp_path)
    clause = _amending_clause(_BASE_ARTICLE_TEXT)

    result = _replacement_content(clause["direct_content"], ["ARTICLE:5"], allow_article=True)
    successor_id = _stable_id("provision-version", composed["provision_id"], result["content_hash"])

    assert result["content_hash"] == composed["content_hash"]
    assert successor_id == composed["version_id"]


def test_a_quote_for_another_article_is_never_extracted():
    clause = _amending_clause("Điều 6. Nội dung của điều khác.")

    result = _replacement_content(clause["direct_content"], ["ARTICLE:5"], allow_article=True)

    assert result["status"] == "REPLACEMENT_LABEL_MISMATCH"


def test_plain_snapshot_base_versions_keep_the_structural_reparse_gate(tmp_path):
    versions, _ = _base_versions(tmp_path)
    snapshot = next(
        version for version in versions if version["version_kind"] == "SOURCE_SNAPSHOT_CANDIDATE"
    )
    base_versions = {snapshot["provision_id"]: [snapshot]}

    assert _has_composed_base_version(base_versions, snapshot["provision_id"]) is False
    assert _has_composed_base_version(base_versions, "unknown-provision") is False
