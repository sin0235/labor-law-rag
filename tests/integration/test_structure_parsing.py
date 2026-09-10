import hashlib
import json
from pathlib import Path

import pytest

from labor_law_rag.parsing.structure import (
    StructureParsingError,
    _parse_html,
    _pdf_heading_kinds,
    parse_structure,
)
from tests.integration.catalog_fixture import catalog_v2


def _jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def _fixture(tmp_path: Path, *, with_companion: bool = False) -> tuple[Path, Path, Path]:
    catalog_path = tmp_path / "catalog.json"
    catalog = {
        "schema_version": 2,
        "catalog_stage": "SEED",
        "snapshot_cutoff": "2026-08-04",
        "catalog_lineage": {
            "scope_config_sha256": "a" * 64,
            "parent_catalog_sha256": None,
            "verified_relation_queue_sha256": None,
        },
        "sources": {
            "vbpl": {
                "source_url": "https://vbpl.example.test/",
                "access": "public_ungated",
                "license": "not_declared",
                "revision": None,
                "limitations": ["Test source."],
                "allowed_hosts": ["vbpl.example.test"],
            }
        },
        "artifacts": [
            {
                "artifact_key": "vbpl-1",
                "source": "vbpl",
                "source_id": "1",
                "document_key": "01/2026/QH14",
                "catalog_stage": "SEED",
                "selection_verification_status": "CANDIDATE",
                "selection_reason": "fixture",
                "url": "https://vbpl.example.test/1",
            },
            {
                "artifact_key": "vbpl-2",
                "source": "vbpl",
                "source_id": "2",
                "document_key": "02/2026/QH14",
                "catalog_stage": "SEED",
                "selection_verification_status": "CANDIDATE",
                "selection_reason": "fixture",
                "url": "https://vbpl.example.test/2",
            },
        ],
    }
    companion_path = None
    if with_companion:
        catalog["sources"]["congbao"] = {
            "source_url": "https://congbao.example.test/",
            "access": "public_ungated",
            "license": "not_declared",
            "revision": None,
            "limitations": ["Test source."],
            "allowed_hosts": ["congbao.example.test"],
        }
        catalog["artifacts"][1]["required_companion_artifact_key"] = "congbao-2-pdf"
        catalog["artifacts"].append(
            {
                "artifact_key": "congbao-2-pdf",
                "source": "congbao",
                "source_id": "companion-2",
                "document_key": "02/2026/QH14",
                "catalog_stage": "SEED",
                "selection_verification_status": "CANDIDATE",
                "selection_reason": "fixture",
                "url": "https://congbao.example.test/2.pdf",
                "expected_media_types": ["application/pdf"],
            }
        )
        companion_path = tmp_path / "companion.pdf"
        companion_path.write_bytes(b"%PDF-test")
    catalog_path.write_text(json.dumps(catalog_v2(catalog)), encoding="utf-8")
    content = """
        <p class="prov-chapter">Chương I</p>
        <p class="prov-chapter">QUY ĐỊNH CHUNG</p>
        <p class="prov-article">Điều 1. Phạm vi điều chỉnh</p>
        <p class="prov-content">Nội dung điều.</p>
        <p class="prov-clause">1. Nội dung khoản.</p>
        <p class="prov-point">a) Nội dung điểm.</p>
    """
    raw_path = tmp_path / "raw.json"
    raw_path.write_text(
        json.dumps({"data": {"documentContent": {"content": content}}}), encoding="utf-8"
    )
    catalog_sha256 = hashlib.sha256(catalog_path.read_bytes()).hexdigest()
    manifest = {
        "schema_version": 3,
        "snapshot_cutoff": "2026-08-04",
        "timezone": "Asia/Ho_Chi_Minh",
        "status": "SUCCEEDED",
        "active_catalog_sha256": catalog_sha256,
        "catalog_sha256": catalog_sha256,
        "processing_runs": [
            {
                "processing_run_id": "verified-run",
                "catalog_sha256": catalog_sha256,
                "status": "SUCCEEDED",
                "requested": 2,
                "succeeded": 2,
                "failed": 0,
                "skipped": 0,
            }
        ],
        "artifacts": [
            {
                "artifact_id": "artifact-1",
                "artifact_key": "vbpl-1",
                "source_url": "https://vbpl.example.test/1",
                "quality_status": "PASSED",
                "storage_path": raw_path.as_posix(),
                "sha256": hashlib.sha256(raw_path.read_bytes()).hexdigest(),
                "byte_size": raw_path.stat().st_size,
            },
            {
                "artifact_id": "artifact-2",
                "artifact_key": "vbpl-2",
                "source_url": "https://vbpl.example.test/2",
                "quality_status": "PASSED",
                "storage_path": raw_path.as_posix(),
                "sha256": hashlib.sha256(raw_path.read_bytes()).hexdigest(),
                "byte_size": raw_path.stat().st_size,
            },
        ],
    }
    if with_companion:
        manifest["artifacts"].append(
            {
                "artifact_id": "artifact-pdf",
                "artifact_key": "congbao-2-pdf",
                "source_url": "https://congbao.example.test/2.pdf",
                "quality_status": "PASSED",
                "storage_path": companion_path.as_posix(),
                "sha256": hashlib.sha256(companion_path.read_bytes()).hexdigest(),
            }
        )
        manifest["processing_runs"][0].update(
            {
                "requested": 3,
                "succeeded": 3,
            }
        )
    manifest_path = tmp_path / "manifest.json"
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    documents = [
        {
            "document_id": "document:one",
            "document_candidate_id": "vbpl:1",
            "artifact_id": "artifact-1",
            "identity_status": "UNIQUE_NUMBER",
            "has_embedded_fulltext": True,
            "content_sha256": hashlib.sha256(content.encode()).hexdigest(),
            "content_locator": "$.data.documentContent.content",
        },
        {
            "document_id": "document:two",
            "document_candidate_id": "vbpl:2",
            "artifact_id": "artifact-2",
            "identity_status": "UNIQUE_NUMBER",
            "has_embedded_fulltext": False,
            "content_sha256": None,
            "content_locator": None,
        },
    ]
    identity_dir = tmp_path / "identity"
    identity_dir.mkdir()
    document_path = identity_dir / "documents.jsonl"
    document_path.write_text(
        "".join(json.dumps(document) + "\n" for document in documents), encoding="utf-8"
    )
    (identity_dir / "run.json").write_text(
        json.dumps(
            {
                "status": "SUCCEEDED",
                "catalog_sha256": catalog_sha256,
                "output_sha256": {
                    "documents.jsonl": hashlib.sha256(document_path.read_bytes()).hexdigest()
                },
            }
        ),
        encoding="utf-8",
    )
    return catalog_path, manifest_path, identity_dir


def test_parse_structure_keeps_parentage_content_and_missing_fulltext_status(tmp_path):
    catalog_path, manifest_path, identity_dir = _fixture(tmp_path)
    output_dir = tmp_path / "structure"

    result = parse_structure(catalog_path, manifest_path, identity_dir, output_dir)

    nodes = _jsonl(output_dir / "structure_candidates.jsonl")
    statuses = _jsonl(output_dir / "document_parse_status.jsonl")
    assert result["counts"] == {
        "documents": 2,
        "documents_with_embedded_fulltext": 1,
        "documents_parsed": 1,
        "documents_parsed_from_companion_pdf": 0,
        "documents_without_structure": 0,
        "documents_without_embedded_fulltext": 1,
        "structure_candidates": 4,
    }
    assert [node["node_type"] for node in nodes] == ["CHAPTER", "ARTICLE", "CLAUSE", "POINT"]
    assert nodes[1]["parent_node_candidate_id"] == nodes[0]["node_candidate_id"]
    assert nodes[2]["parent_node_candidate_id"] == nodes[1]["node_candidate_id"]
    assert nodes[3]["parent_node_candidate_id"] == nodes[2]["node_candidate_id"]
    assert nodes[1]["direct_content"] == "Nội dung điều."
    assert nodes[2]["direct_content"] == "Nội dung khoản."
    assert nodes[3]["direct_content"] == "Nội dung điểm."
    assert statuses[0]["parse_status"] == "PARSED_CLASSIFIED"
    assert statuses[1]["parse_status"] == "NO_EMBEDDED_FULLTEXT"


def test_parse_structure_rejects_changed_embedded_fulltext(tmp_path):
    catalog_path, manifest_path, identity_dir = _fixture(tmp_path)
    raw_path = tmp_path / "raw.json"
    raw_path.write_text(
        json.dumps({"data": {"documentContent": {"content": "changed"}}}), encoding="utf-8"
    )

    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    for record in manifest["artifacts"]:
        record["sha256"] = hashlib.sha256(raw_path.read_bytes()).hexdigest()
        record["byte_size"] = raw_path.stat().st_size
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    with pytest.raises(StructureParsingError, match="hash differs"):
        parse_structure(catalog_path, manifest_path, identity_dir, tmp_path / "structure")


def test_parse_html_discards_tail_after_mojibake_markup_boundary():
    content = """
        <p><strong>Điều 4. Hiệu lực thi hành</strong></p>
        <p>1. Thông tư này có hiệu lực thi hành kể từ ngày 15 tháng 9 năm 2013.</p>
        <p>"pt;�A-a�v � l'>b) Nội dung của văn bản khác.</p>
        <p><strong>Điều 13. Hiệu lực thi hành</strong></p>
        <p>Thông tư này có hiệu lực thi hành kể từ ngày 10 tháng 8 năm 2013.</p>
    """

    nodes, detail = _parse_html(
        {
            "document_id": "document:test",
            "document_candidate_id": "vbpl:test",
            "artifact_id": "artifact:test",
            "content_sha256": hashlib.sha256(content.encode()).hexdigest(),
            "content_locator": "$.data.documentContent.content",
        },
        content,
    )

    assert [node["structure_path"] for node in nodes] == [
        ["ARTICLE:4"],
        ["ARTICLE:4", "CLAUSE:1"],
    ]
    assert nodes[1]["direct_content"].endswith("ngày 15 tháng 9 năm 2013.")
    assert detail["corrupt_tail_start_element"] == 2
    assert detail["discarded_corrupt_tail_elements"] == 3


def test_pdf_heading_order_is_scoped_to_article_not_previous_clause():
    kinds = _pdf_heading_kinds(
        [
            {"text": "Điều 1. Phạm vi", "bold_ratio": 1.0},
            {"text": "1. Nội dung thứ nhất", "bold_ratio": 0.0},
            {"text": "2. Nội dung thứ hai", "bold_ratio": 0.0},
            {"text": "1. Dòng biểu mẫu lặp lại", "bold_ratio": 0.0},
        ]
    )

    assert kinds == ["ARTICLE", "CLAUSE", "CLAUSE", None]


def test_leaf_article_keeps_normative_sentence_in_direct_content():
    nodes, _ = _parse_html(
        {"document_id": "test", "document_candidate_id": "vbpl:test", "artifact_id": "raw"},
        "<p>Điều 13. Nghị định này có hiệu lực từ ngày 01/01/2026 và bãi bỏ Nghị định cũ.</p>",
    )
    assert nodes[0]["direct_content"] == (
        "Nghị định này có hiệu lực từ ngày 01/01/2026 và bãi bỏ Nghị định cũ."
    )
    assert nodes[0]["direct_content_element_indexes"] == [0]


def test_heading_overrides_conflicting_class_and_keeps_parentage():
    nodes, _ = _parse_html(
        {"document_id": "test", "document_candidate_id": "vbpl:test", "artifact_id": "raw"},
        '<p class="prov-article">Điều 5. Nguyên tắc</p><p>1. Khoản cũ</p>'
        '<p class="prov-clause">Điều 6. Chính sách</p><p>1. Khoản mới</p>',
    )
    assert nodes[2]["structure_path"] == ["ARTICLE:6"]
    assert nodes[3]["parent_node_candidate_id"] == nodes[2]["node_candidate_id"]
    assert nodes[2]["parser"] == "TEXT_HEADING_CLASS_CONFLICT"


def test_numbered_appendices_have_distinct_paths():
    nodes, _ = _parse_html(
        {"document_id": "test", "document_candidate_id": "vbpl:test", "artifact_id": "raw"},
        "<p>Phụ lục I</p><p>1. Nội dung</p><p>Phụ lục II</p><p>1. Nội dung</p>",
    )
    assert nodes[1]["structure_path"] == ["APPENDIX:I", "CLAUSE:1"]
    assert nodes[3]["structure_path"] == ["APPENDIX:II", "CLAUSE:1"]


def test_legacy_clause_dash_does_not_match_numeric_range():
    nodes, _ = _parse_html(
        {"document_id": "test", "document_candidate_id": "vbpl:test", "artifact_id": "raw"},
        "<p>Điều 1. Phạm vi</p><p>1- Khoản một</p><p>a) Điểm một</p>"
        "<p>2- Khoản hai</p><p>a) Điểm hai</p><p>1-2 ngày</p>",
    )
    assert [n["node_type"] for n in nodes] == ["ARTICLE", "CLAUSE", "POINT", "CLAUSE", "POINT"]
    assert nodes[4]["structure_path"] == ["ARTICLE:1", "CLAUSE:2", "POINT:a"]
    assert nodes[4]["direct_content"].endswith("1-2 ngày")


def test_pdf_points_follow_vietnamese_order_after_d_stroke():
    lines = [
        {"text": "Điều 1. Phạm vi", "bold_ratio": 1.0},
        {"text": "1. Nội dung khoản"},
        *[{"text": f"{label}) Nội dung điểm"} for label in ("a", "b", "c", "d", "đ", "e", "g")],
    ]
    assert _pdf_heading_kinds(lines) == ["ARTICLE", "CLAUSE"] + ["POINT"] * 7


@pytest.mark.parametrize(
    "content",
    [
        "<div>Điều 1. Phạm vi</div><div>1. Khoản một</div><div>2. Khoản hai</div>",
        "<p>Điều 1. Phạm vi<br>1. Khoản một<br>2. Khoản hai</p>",
        (
            "<table><tr><td>Điều 1. Phạm vi</td></tr>"
            "<tr><td>1. Khoản một</td></tr><tr><td>2. Khoản hai</td></tr></table>"
        ),
    ],
)
def test_html_preserves_block_and_break_boundaries(content):
    nodes, _ = _parse_html(
        {"document_id": "test", "document_candidate_id": "vbpl:test", "artifact_id": "raw"},
        content,
    )
    assert [node["node_type"] for node in nodes] == ["ARTICLE", "CLAUSE", "CLAUSE"]
    assert [node["direct_content"] for node in nodes[1:]] == ["Khoản một", "Khoản hai"]


@pytest.mark.parametrize("tag", ["p", "div"])
def test_html_preserves_text_after_nested_blocks(tag):
    nodes, _ = _parse_html(
        {"document_id": "test", "document_candidate_id": "vbpl:test", "artifact_id": "raw"},
        f"<div><{tag}>Điều 1. Phạm vi</{tag}>Nội dung trước"
        f"<{tag}>Đoạn giữa</{tag}>Nội dung sau</div>",
    )
    assert nodes[0]["direct_content"] == "Nội dung trước Đoạn giữa Nội dung sau"


def test_duplicate_paths_are_reported_without_deleting_source_nodes():
    nodes, detail = _parse_html(
        {"document_id": "test", "document_candidate_id": "vbpl:test", "artifact_id": "raw"},
        "<p>Điều 1. Văn bản chính</p><p>Điều 1. Mẫu hợp đồng</p>",
    )
    assert len(nodes) == 2
    assert detail["duplicate_structure_paths"] == [["ARTICLE:1"]]
    assert detail["requires_structure_review"] is True


def test_structure_rejects_raw_metadata_tampering_and_preserves_outputs(tmp_path):
    catalog, manifest, identity = _fixture(tmp_path)
    output = tmp_path / "structure"
    parse_structure(catalog, manifest, identity, output)
    before = {path.name: path.read_bytes() for path in output.iterdir()}
    raw = tmp_path / "raw.json"
    payload = json.loads(raw.read_text())
    payload["data"]["title"] = "Metadata changed, fulltext unchanged"
    raw.write_text(json.dumps(payload), encoding="utf-8")
    with pytest.raises(StructureParsingError, match="checksum"):
        parse_structure(catalog, manifest, identity, output)
    assert {path.name: path.read_bytes() for path in output.iterdir()} == before


def test_empty_companion_pdf_is_counted_as_without_structure(tmp_path, monkeypatch):
    catalog, manifest, identity = _fixture(tmp_path, with_companion=True)
    monkeypatch.setattr(
        "labor_law_rag.parsing.structure.extract_pdf_lines",
        lambda *args, **kwargs: (
            [],
            {
                "source_content_sha256": hashlib.sha256(b"").hexdigest(),
                "raw_artifact_sha256": kwargs["expected_sha256"],
                "extractor": "pdftohtml",
                "extractor_version": "26.01.0",
            },
        ),
    )
    result = parse_structure(catalog, manifest, identity, tmp_path / "out")
    assert result["counts"]["documents_without_structure"] == 1
    statuses = _jsonl(tmp_path / "out/document_parse_status.jsonl")
    assert statuses[1]["pdf_text_status"] == "NO_TEXT_EXTRACTED"


def test_parse_structure_falls_back_to_linked_companion_pdf(tmp_path, monkeypatch):
    catalog_path, manifest_path, identity_dir = _fixture(tmp_path, with_companion=True)

    def fake_extract_pdf_lines(path, *, expected_sha256=None):
        assert path.name == "companion.pdf"
        assert expected_sha256 == hashlib.sha256(path.read_bytes()).hexdigest()
        return [
            {"page": 2, "line": 0, "text": "Điều 1. Phạm vi", "bold_ratio": 1.0},
            {"page": 2, "line": 1, "text": "1. Nội dung khoản", "bold_ratio": 0.0},
            {"page": 2, "line": 2, "text": "a) Nội dung điểm", "bold_ratio": 0.0},
        ], {
            "extractor": "pdftohtml",
            "extractor_version": "26.01.0",
            "raw_artifact_sha256": expected_sha256,
            "source_content_sha256": "b" * 64,
            "line_count": 3,
        }

    monkeypatch.setattr("labor_law_rag.parsing.structure.extract_pdf_lines", fake_extract_pdf_lines)

    result = parse_structure(catalog_path, manifest_path, identity_dir, tmp_path / "structure")

    nodes = _jsonl(tmp_path / "structure" / "structure_candidates.jsonl")
    statuses = _jsonl(tmp_path / "structure" / "document_parse_status.jsonl")
    status = next(item for item in statuses if item["document_candidate_id"] == "vbpl:2")
    pdf_nodes = [node for node in nodes if node["document_candidate_id"] == "vbpl:2"]
    assert result["counts"]["documents_parsed_from_companion_pdf"] == 1
    assert status["parse_status"] == "PARSED_PDF_FALLBACK"
    assert [node["node_type"] for node in pdf_nodes] == ["ARTICLE", "CLAUSE", "POINT"]
    assert pdf_nodes[0]["artifact_id"] == "artifact-pdf"
    assert pdf_nodes[0]["source_locator"] == "pdf.pages[2].lines[0]"
    assert (
        pdf_nodes[0]["source_artifact_sha256"]
        == hashlib.sha256((tmp_path / "companion.pdf").read_bytes()).hexdigest()
    )
