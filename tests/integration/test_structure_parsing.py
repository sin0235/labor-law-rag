import hashlib
import json
from pathlib import Path

import pytest

from labor_law_rag.parsing.structure import (
    StructureParsingError,
    _parse_html,
    _parse_pdf,
    _pdf_heading_kinds,
    parse_structure,
)
from tests.integration.catalog_fixture import catalog_v2


@pytest.mark.parametrize("explicit_appendix", [False, True])
@pytest.mark.parametrize("numbered", [False, True])
def test_standalone_forms_are_peers_instead_of_children_of_the_first_form(
    explicit_appendix,
    numbered,
):
    document = {
        "document_id": "doc",
        "document_candidate_id": "candidate",
        "artifact_id": "artifact",
    }
    headings = ["Mẫu số 01", "Mẫu số 02"] if numbered else ["HỢP ĐỒNG LAO ĐỘNG", "HỒ SƠ ĐỀ NGHỊ"]
    content = "<p>Điều 1. Văn bản chính</p>"
    if explicit_appendix:
        content += "<p>Phụ lục I</p>"
    for index, heading in enumerate(headings, 1):
        content += (
            f"<p>{heading}</p>"
            "<p>Ban hành kèm theo Thông tư số 01/2020/TT-BLĐTBXH ngày 01 tháng 01 năm 2020</p>"
            f"<p>Nội dung riêng mẫu {index}.</p>"
        )
    nodes, _ = _parse_html(document, content)
    forms = [node for node in nodes if node["heading_text"] in headings]
    assert len(forms) == 2
    if explicit_appendix:
        appendix = next(node for node in nodes if node["heading_text"] == "Phụ lục I")
        assert all(node["node_type"] == "FORM" for node in forms)
        assert {node["parent_node_candidate_id"] for node in forms} == {
            appendix["node_candidate_id"]
        }
    else:
        assert all(node["node_type"] == "APPENDIX" for node in forms)
        assert all(node["parent_node_candidate_id"] is None for node in forms)
    assert "Nội dung riêng mẫu 1." in forms[0]["direct_content"]
    assert "Nội dung riêng mẫu 2." not in forms[0]["direct_content"]
    assert "Nội dung riêng mẫu 2." in forms[1]["direct_content"]


@pytest.mark.parametrize("explicit_appendix", [False, True])
@pytest.mark.parametrize("numbered", [False, True])
def test_form_article_inline_body_survives_standalone_and_nested_scopes(
    explicit_appendix,
    numbered,
):
    document = {
        "document_id": "doc",
        "document_candidate_id": "candidate",
        "artifact_id": "artifact",
        "content_locator": "html",
    }
    headings = ["Mẫu số 01", "Mẫu số 02"] if numbered else ["HỢP ĐỒNG LAO ĐỘNG", "HỒ SƠ ĐỀ NGHỊ"]
    bodies = [
        "Cử ông (bà) ......6 làm trưởng đoàn kiểm tra ......4",
        "Đình chỉ cuộc kiểm tra đối với ........6",
    ]
    content = "<p>Điều 1. Phạm vi điều chỉnh</p>"
    if explicit_appendix:
        content += "<p>Phụ lục I</p>"
    for heading, body in zip(headings, bodies, strict=True):
        content += (
            f"<p>{heading}</p><p>Ban hành kèm theo Thông tư số 01/2020/TT-BLĐTBXH</p>"
            f"<p>Điều 1. {body}</p>"
        )
    nodes, detail = _parse_html(document, content)
    articles = [node for node in nodes if node["node_type"] == "ARTICLE"]
    assert articles[0]["direct_content"] is None
    assert [node["direct_content"] for node in articles[1:]] == bodies
    assert not detail["requires_structure_review"]
    for node, body in zip(articles[1:], bodies, strict=True):
        assert node["direct_content_sha256"] == hashlib.sha256(body.encode()).hexdigest()
        assert node["direct_content_element_indexes"] == node["source_element_indexes"]
        (segment,) = node["direct_content_segments"]
        assert node["heading_text"][segment["source_start"] : segment["source_end"]] == body


def test_duplicate_chapter_label_does_not_block_unique_article_source_scope():
    document = {
        "document_id": "doc",
        "document_candidate_id": "candidate",
        "artifact_id": "artifact",
    }
    nodes, detail = _parse_html(
        document,
        "<p>Chương XI TRANH CHẤP</p><p>Điều 100. Tranh chấp</p><p>1. Nội dung</p>"
        "<p>Chương XI THI HÀNH</p><p>Điều 114. Hiệu lực</p><p>2. Bãi bỏ văn bản</p>",
    )
    assert detail["duplicate_structure_paths"] == [["CHAPTER:XI"]]
    assert all(bool(node["structure_issues"]) == (node["node_type"] == "CHAPTER") for node in nodes)
    ambiguous, _ = _parse_html(
        document,
        "<p>Điều 1. Nội dung</p><p>1. Nội dung</p>"
        "<p>Điều 1. Nội dung khác</p><p>2. Nội dung khác</p>",
    )
    assert all("DUPLICATE_STRUCTURE_PATH" in node["structure_issues"] for node in ambiguous)


def test_chapter_title_and_inline_appendix_reference_do_not_open_form_scope():
    document = {
        "document_id": "doc",
        "document_candidate_id": "candidate",
        "artifact_id": "artifact",
    }
    nodes, _ = _parse_html(
        document,
        '<p class="prov-article">Điều 1. Hồ sơ</p>'
        '<p class="prov-content">Phụ lục II ban hành kèm theo Thông tư này.</p>'
        '<p class="prov-chapter" id="chapter">Chương III</p>'
        '<p class="prov-chapter" id="chapter">HỒ SƠ KHÁM GIÁM ĐỊNH</p>'
        '<p class="prov-article">Điều 29. Hiệu lực thi hành</p>'
        '<p class="prov-clause">2. Các văn bản sau đây hết hiệu lực:</p>'
        '<p class="prov-item">a) Thông tư số 56/2017/TT-BYT.</p>',
    )
    assert not any(
        node["node_type"] in {"APPENDIX", "FORM", "FORM_FIELD", "FORM_OPTION"} for node in nodes
    )
    assert nodes[-1]["structure_path"] == ["CHAPTER:III", "ARTICLE:29", "CLAUSE:2", "POINT:a"]


def test_ocr_article_headings_end_grouped_list_scope_without_rewriting_source():
    document = {
        "document_id": "doc",
        "document_candidate_id": "candidate",
        "artifact_id": "artifact",
        "content_locator": "pdf",
        "pdf_ocr": True,
    }
    content = (
        '<p class="prov-article">Diéu 1. Quy dinh chung</p>'
        '<p class="prov-content">Phan mot:</p><p class="prov-clause">1. Noi dung A</p>'
        '<p class="prov-article">Diéu 2. Pham vi</p>'
        '<p class="prov-content">Phan hai:</p><p class="prov-clause">1. Noi dung B</p>'
        '<p class="prov-article">Diéu 3. Hieu luc</p><p class="prov-content">Noi dung C.</p>'
    )

    nodes, _ = _parse_html(document, content)
    articles = [node for node in nodes if node["node_type"] == "ARTICLE"]

    assert [node["label_raw"] for node in articles] == ["1", "2", "3"]
    assert [node["heading_text"] for node in articles] == [
        "Diéu 1. Quy dinh chung",
        "Diéu 2. Pham vi",
        "Diéu 3. Hieu luc",
    ]
    assert [node["source_locator"] for node in articles] == [
        "pdf.html_elements[0]",
        "pdf.html_elements[3]",
        "pdf.html_elements[6]",
    ]


def test_inline_article_appendix_reference_does_not_reclassify_chapter_title_as_form():
    document = {
        "document_id": "doc",
        "document_candidate_id": "candidate",
        "artifact_id": "artifact",
    }
    nodes, _ = _parse_html(
        document,
        "<p>Chương II</p><p>HỢP ĐỒNG LAO ĐỘNG</p>"
        "<p>Điều 3. Ủy quyền giao kết hợp đồng lao động</p>"
        "<p>1. Văn bản ủy quyền được lập theo mẫu số 01 tại Phụ lục ban hành kèm theo Thông tư này.</p>",
    )
    article = next(
        node for node in nodes if node["node_type"] == "ARTICLE" and node["label_raw"] == "3"
    )

    assert article["structure_path"] == ["CHAPTER:II", "ARTICLE:3"]
    assert not any(
        node["node_type"] == "APPENDIX" and node["heading_text"] == "HỢP ĐỒNG LAO ĐỘNG"
        for node in nodes
    )


def test_genuine_issuance_statement_keeps_unnumbered_form_recognition():
    document = {
        "document_id": "doc",
        "document_candidate_id": "candidate",
        "artifact_id": "artifact",
    }

    nodes, _ = _parse_html(
        document,
        "<p>HỢP ĐỒNG LAO ĐỘNG</p>"
        "<p>Ban hành kèm theo Thông tư số 01/2020/TT-BLĐTBXH ngày 01 tháng 01 năm 2020</p>"
        "<p>1. Thông tin người lao động</p>",
    )

    assert any(
        node["node_type"] == "APPENDIX" and node["heading_text"] == "HỢP ĐỒNG LAO ĐỘNG"
        for node in nodes
    )


def test_legacy_uppercase_sections_preserve_part_and_section_parents():
    document = {
        "document_id": "doc",
        "document_candidate_id": "candidate",
        "artifact_id": "artifact",
    }
    nodes, _ = _parse_html(
        document,
        "<p>A. CÁC CHẾ ĐỘ</p><p>I- CHẾ ĐỘ ỐM ĐAU</p>"
        "<p>1. Nội dung thứ nhất</p><p>II. CHẾ ĐỘ THAI SẢN</p>"
        "<p>1. Nội dung thứ hai</p><p>B. QUỸ BẢO HIỂM</p><p>1. Thu quỹ</p>",
    )
    clauses = [n["structure_path"] for n in nodes if n["node_type"] == "CLAUSE"]
    assert clauses == [
        ["PART:A", "SECTION:I", "CLAUSE:1"],
        ["PART:A", "SECTION:II", "CLAUSE:1"],
        ["PART:B", "CLAUSE:1"],
    ]


def test_legacy_headings_do_not_reinterpret_article_content():
    document = {
        "document_id": "doc",
        "document_candidate_id": "candidate",
        "artifact_id": "artifact",
    }
    nodes, _ = _parse_html(document, "<p>Điều 1. Nội dung</p><p>A. NỘI DUNG VIẾT HOA</p>")
    assert not any(n["node_type"] == "PART" for n in nodes)


def test_clause_heading_without_space_after_dash_preserves_numbered_items():
    document = {
        "document_id": "doc",
        "document_candidate_id": "candidate",
        "artifact_id": "artifact",
    }
    nodes, _ = _parse_html(
        document,
        "<p>Điều 1. Sửa đổi</p><p>35-Khoản được sửa</p><p>38- Bổ sung</p>"
        "<p>39-Điều được thay thế</p><p>1.000- 500 đồng</p>"
        "<p>Phụ lục</p><p>40-Điều trong biểu mẫu</p>",
    )
    clauses = [node for node in nodes if node["node_type"] == "CLAUSE"]
    assert [node["label_raw"] for node in clauses] == ["35", "38", "39", "40"]
    assert clauses[-1]["structure_path"][:2] == ["APPENDIX:PHỤ LỤC", "CLAUSE:40"]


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
        assert companion_path is not None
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
        "documents_requiring_structure_review": 0,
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


def test_pdf_effectivity_article_without_bold_starts_new_node():
    kinds = _pdf_heading_kinds(
        [
            {"text": "Điều 1. Sửa đổi quy định", "bold_ratio": 1.0},
            {"text": "10. Sửa đổi khoản 1", "bold_ratio": 0.0},
            {
                "text": "Điều 2. Quyết định này có hiệu lực thi hành từ ngày 20 tháng 02 năm 2020.",
                "bold_ratio": 0.1,
                "article_label_bold": False,
            },
            {"text": "Điều 3. Nội dung dẫn chiếu", "bold_ratio": 0.0},
        ]
    )
    assert kinds == ["ARTICLE", "CLAUSE", "ARTICLE", None]


def test_pdf_article_classifier_output_mismatch_requires_structure_review(monkeypatch):
    document = {
        "document_id": "doc",
        "document_candidate_id": "candidate",
        "artifact_id": "artifact",
    }
    lines = [
        {"text": "Điều 1. Phạm vi", "page": 1, "line": 0, "bold_ratio": 1.0},
        {"text": "Điều 2. Đối tượng", "page": 1, "line": 1, "bold_ratio": 1.0},
    ]
    assert _pdf_heading_kinds(lines) == ["ARTICLE", "ARTICLE"]

    parse_html = _parse_html

    def parse_only_first_article(document, content):
        nodes, detail = parse_html(document, content)
        return [node for node in nodes if node["node_type"] == "ARTICLE"][:1], detail

    monkeypatch.setattr("labor_law_rag.parsing.structure._parse_html", parse_only_first_article)
    nodes, detail = _parse_pdf(
        document,
        lines,
        {
            "source_content_sha256": "a" * 64,
            "raw_artifact_sha256": "b" * 64,
            "extractor": "test",
            "extractor_version": "1",
        },
        "artifact",
    )

    assert len([node for node in nodes if node["node_type"] == "ARTICLE"]) == 1
    assert detail["requires_structure_review"] is True
    assert "PDF_ARTICLE_HEADING_PARSE_COUNT_MISMATCH" in detail["structure_issues"]


def test_pdf_article_classifier_count_matches_without_review_false_positive():
    document = {
        "document_id": "doc",
        "document_candidate_id": "candidate",
        "artifact_id": "artifact",
    }
    lines = [
        {"text": "Điều 1. Phạm vi", "page": 1, "line": 0, "bold_ratio": 1.0},
        {"text": "Điều 2. Đối tượng", "page": 1, "line": 1, "bold_ratio": 1.0},
    ]

    nodes, detail = _parse_pdf(
        document,
        lines,
        {
            "source_content_sha256": "a" * 64,
            "raw_artifact_sha256": "b" * 64,
            "extractor": "test",
            "extractor_version": "1",
        },
        "artifact",
    )

    assert len([node for node in nodes if node["node_type"] == "ARTICLE"]) == 2
    assert detail["requires_structure_review"] is False
    assert "PDF_ARTICLE_HEADING_PARSE_COUNT_MISMATCH" not in detail["structure_issues"]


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


def test_appendix_part_keeps_appendix_ancestry():
    nodes, _ = _parse_html(
        {"document_id": "test", "document_candidate_id": "vbpl:test", "artifact_id": "raw"},
        "<p>Phụ lục I</p><p>Phần I</p><p>1. Thông tin</p>"
        "<p>Điều 1. Mẫu</p><p>Phụ lục II</p><p>Phần I</p>",
    )

    assert nodes[1]["structure_path"] == ["APPENDIX:I", "PART:I"]
    assert nodes[2]["structure_path"] == ["APPENDIX:I", "PART:I", "CLAUSE:1"]
    assert nodes[4]["structure_path"] == ["APPENDIX:II"]
    assert nodes[5]["structure_path"] == ["APPENDIX:II", "PART:I"]


def test_document_number_with_hyphen_is_not_a_clause_heading():
    nodes, _ = _parse_html(
        {"document_id": "test", "document_candidate_id": "vbpl:test", "artifact_id": "raw"},
        "<p>198-CP CỦA CHÍNH PHỦ QUY ĐỊNH CHI TIẾT</p><p>Điều 1. Phạm vi</p>",
    )

    assert [node["node_type"] for node in nodes] == ["ARTICLE"]


def test_legacy_clause_dash_does_not_match_numeric_range():
    nodes, _ = _parse_html(
        {"document_id": "test", "document_candidate_id": "vbpl:test", "artifact_id": "raw"},
        "<p>Điều 1. Phạm vi</p><p>1- Khoản một</p><p>a) Điểm một</p>"
        "<p>2- Khoản hai</p><p>a) Điểm hai</p><p>1-2 ngày</p>",
    )
    assert [n["node_type"] for n in nodes] == ["ARTICLE", "CLAUSE", "POINT", "CLAUSE", "POINT"]
    assert nodes[4]["structure_path"] == ["ARTICLE:1", "CLAUSE:2", "POINT:a"]
    assert nodes[4]["direct_content"].endswith("1-2 ngày")


def test_decimal_subitems_preserve_parent_content_without_false_duplicate_clauses():
    nodes, _ = _parse_html(
        {"document_id": "test", "document_candidate_id": "vbpl:test", "artifact_id": "raw"},
        "<p>I. CHẾ ĐỘ</p><p>1. Trợ cấp:</p><p>1.1. Điều kiện:</p>"
        "<p>a) Điều kiện một;</p><p>1.2. Thời gian:</p><p>a) Thời gian một.</p>"
        "<p>2. Học nghề:</p><p>a) Điểm trực tiếp của khoản 2.</p>",
    )
    assert [n["structure_path"] for n in nodes] == [
        ["SECTION:I"],
        ["SECTION:I", "CLAUSE:1"],
        ["SECTION:I", "CLAUSE:2"],
        ["SECTION:I", "CLAUSE:2", "POINT:a"],
    ]
    assert nodes[1]["direct_content"] == (
        "Trợ cấp: 1.1. Điều kiện: a) Điều kiện một; 1.2. Thời gian: a) Thời gian một."
    )
    assert nodes[1]["direct_content_element_indexes"] == [1, 2, 3, 4, 5]


def test_decimal_subitems_do_not_append_content_across_existing_child_nodes():
    nodes, _ = _parse_html(
        {"document_id": "test", "document_candidate_id": "vbpl:test", "artifact_id": "raw"},
        "<p>I. CHẾ ĐỘ</p><p>1. Khoản cha</p><p>a) Điểm đã có.</p><p>1.1. Nội dung sau.</p>",
    )
    assert nodes[1]["direct_content"] == "Khoản cha"
    assert nodes[1]["direct_content_element_indexes"] == [1]
    assert nodes[2]["direct_content"] == "Điểm đã có."


def test_malformed_earlier_quote_does_not_hide_later_complete_replacement():
    nodes, _ = _parse_html(
        {"document_id": "test", "document_candidate_id": "vbpl:test", "artifact_id": "raw"},
        '<p>Điều 1. Sửa đổi</p><p>1. Sửa đổi Điều 33: "Điều 33. Thiếu dấu đóng.</p>'
        '<p>2. Sửa đổi Điều 34 như sau:</p><p>"Điều 34. Nội dung</p>'
        '<p>1. Quy định thứ nhất.</p><p>2. Quy định thứ hai."</p>'
        "<p>3. Bãi bỏ Điều 35.</p>",
    )
    assert [n["structure_path"] for n in nodes] == [
        ["ARTICLE:1"],
        ["ARTICLE:1", "CLAUSE:1"],
        ["ARTICLE:1", "CLAUSE:2"],
        ["ARTICLE:1", "CLAUSE:3"],
    ]
    assert nodes[2]["direct_content"].endswith(
        '"Điều 34. Nội dung 1. Quy định thứ nhất. 2. Quy định thứ hai."'
    )


def test_consecutive_replacement_quotes_preserve_all_point_labels():
    nodes, _ = _parse_html(
        {"document_id": "test", "document_candidate_id": "vbpl:test", "artifact_id": "raw"},
        "<p>Điều 1. Sửa đổi</p><p>1. Sửa đổi khoản 1, 2 và 5 Điều 77 như sau:</p>"
        "<p>“1. Nội dung một.</p><p>2. Nội dung hai.”</p>"
        "<p>“5. Các điều kiện:</p><p>a) Điều kiện a;</p><p>b) Điều kiện b.”</p>"
        "<p>2. Bãi bỏ Điều 78.</p>",
    )
    assert [n["structure_path"] for n in nodes] == [
        ["ARTICLE:1"],
        ["ARTICLE:1", "CLAUSE:1"],
        ["ARTICLE:1", "CLAUSE:2"],
    ]
    assert nodes[1]["direct_content"].endswith(
        "“1. Nội dung một. 2. Nội dung hai.” “5. Các điều kiện: a) Điều kiện a; b) Điều kiện b.”"
    )
    assert nodes[1]["direct_content_element_indexes"] == [1, 2, 3, 4, 5, 6]


@pytest.mark.parametrize("amount_class", ["", ' class="prov-clause"'])
def test_money_lines_remain_content_without_duplicate_clause_paths(amount_class):
    nodes, detail = _parse_html(
        {"document_id": "test", "document_candidate_id": "vbpl:test", "artifact_id": "raw"},
        "<p>Điều 1. Trợ cấp</p><p>1. Cách tính:</p>"
        f"<p{amount_class}>1.980.000đ</p>"
        f"<p{amount_class}>1.980.000 x 14%</p>"
        f"<p{amount_class}>5.850.000 đồng + 8.809.920 đồng = 14.659.920 đồng</p>"
        "<p>2. 1.000 đồng là mức hỗ trợ.</p>",
    )
    assert [node["structure_path"] for node in nodes] == [
        ["ARTICLE:1"],
        ["ARTICLE:1", "CLAUSE:1"],
        ["ARTICLE:1", "CLAUSE:2"],
    ]
    assert nodes[1]["direct_content"] == (
        "Cách tính: 1.980.000đ 1.980.000 x 14% 5.850.000 đồng + 8.809.920 đồng = 14.659.920 đồng"
    )
    assert nodes[1]["direct_content_element_indexes"] == [1, 2, 3, 4]
    assert nodes[2]["direct_content"] == "1.000 đồng là mức hỗ trợ."
    assert not detail["duplicate_structure_paths"]


@pytest.mark.parametrize(
    "opening_quote,closing_quote", [("“", "”"), ("“", '"'), ("''", "''"), ("''", '"')]
)
def test_replacement_quote_preserves_inner_labels_and_next_action(opening_quote, closing_quote):
    nodes, _ = _parse_html(
        {"document_id": "test", "document_candidate_id": "vbpl:test", "artifact_id": "raw"},
        "<p>Điều 1. Sửa đổi</p><p>1. Sửa đổi, bổ sung Điều 25:</p>"
        f"<p>{opening_quote}Điều 25. Hỗ trợ học nghề</p><p>1. Người lao động được hỗ trợ:</p>"
        f"<p>a) Chi phí học nghề;</p><p>b) Chi phí đi lại.{closing_quote}</p>"
        "<p>2. Bãi bỏ Điều 26.</p>",
    )
    assert [n["structure_path"] for n in nodes] == [
        ["ARTICLE:1"],
        ["ARTICLE:1", "CLAUSE:1"],
        ["ARTICLE:1", "CLAUSE:2"],
    ]
    assert "1. Người lao động" in nodes[1]["direct_content"]
    assert f"a) Chi phí học nghề; b) Chi phí đi lại.{closing_quote}" in nodes[1]["direct_content"]
    assert len(nodes[1]["direct_content_element_indexes"]) == 5


def test_unclosed_replacement_quote_does_not_swallow_next_clause():
    nodes, _ = _parse_html(
        {"document_id": "test", "document_candidate_id": "vbpl:test", "artifact_id": "raw"},
        "<p>Điều 1. Sửa đổi</p><p>1. Sửa đổi Điều 25: “Điều 25.</p><p>2. Bãi bỏ Điều 26.</p>",
    )
    assert nodes[-1]["structure_path"] == ["ARTICLE:1", "CLAUSE:2"]


def test_unclosed_quote_cannot_use_next_actions_opening_quote_as_closure():
    nodes, _ = _parse_html(
        {"document_id": "test", "document_candidate_id": "vbpl:test", "artifact_id": "raw"},
        '<p>Điều 1. Sửa đổi</p><p>1. Sửa đổi Điều 25: "Điều 25. Thiếu dấu đóng.</p>'
        '<p>2. Sửa đổi Điều 26: "Điều 26. Nội dung mới."</p>',
    )
    assert nodes[-1]["structure_path"] == ["ARTICLE:1", "CLAUSE:2"]


def test_leaf_article_sentence_in_heading_is_not_discarded():
    nodes, _ = _parse_html(
        {"document_id": "test", "document_candidate_id": "vbpl:test", "artifact_id": "raw"},
        "<p>Điều 35. Hàng tháng, cơ quan Tài chính có trách nhiệm đóng bảo hiểm xã hội.</p>"
        "<p>Điều 36. Quyền được hưởng bảo hiểm xã hội</p>",
    )
    assert nodes[0]["direct_content"] == (
        "Hàng tháng, cơ quan Tài chính có trách nhiệm đóng bảo hiểm xã hội."
    )
    assert not nodes[1]["direct_content"]


def test_historical_spaced_dash_separates_actions_outside_quote():
    nodes, _ = _parse_html(
        {"document_id": "test", "document_candidate_id": "vbpl:test", "artifact_id": "raw"},
        "<p>Điều 1</p><p>11 -Điều 47 được sửa đổi, bổ sung như sau:</p>"
        '<p>"Điều47</p><p>1 - Người lao động được hỗ trợ.</p>'
        '<p>2 - Người sử dụng lao động phải thực hiện."</p>'
        "<p>12 -Điều 48 được bãi bỏ.</p><p>1 - 2 ngày</p>",
    )
    assert [n["structure_path"] for n in nodes] == [
        ["ARTICLE:1"],
        ["ARTICLE:1", "CLAUSE:11"],
        ["ARTICLE:1", "CLAUSE:12"],
    ]
    assert "2 - Người sử dụng lao động" in nodes[1]["direct_content"]
    assert nodes[-1]["direct_content"].endswith("1 - 2 ngày")


def test_article_class_without_article_label_is_content_not_synthetic_article():
    nodes, _ = _parse_html(
        {"document_id": "test", "document_candidate_id": "vbpl:test", "artifact_id": "raw"},
        '<p class="prov-article">Điều 21. Giáo dục mầm non</p>'
        '<p class="prov-article">Giáo dục mầm non thực hiện việc nuôi dưỡng trẻ em.</p>'
        '<p class="prov-article">Điều 22. Mục tiêu</p>',
    )
    assert [n["label_raw"] for n in nodes] == ["21", "22"]
    assert nodes[0]["direct_content"] == "Giáo dục mầm non thực hiện việc nuôi dưỡng trẻ em."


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


def _office_companion(catalog_path, manifest_path, identity_dir, tmp_path):
    catalog = json.loads(catalog_path.read_text())
    catalog["artifacts"][1]["required_companion_artifact_key"] = "congbao-2-doc"
    catalog["artifacts"][2].update(
        artifact_key="congbao-2-doc",
        url="https://congbao.example.test/2.doc",
        expected_media_types=["application/msword"],
    )
    catalog_path.write_text(json.dumps(catalog))
    catalog_hash = hashlib.sha256(catalog_path.read_bytes()).hexdigest()
    raw_path = tmp_path / "companion.doc"
    raw_path.write_bytes(bytes.fromhex("d0cf11e0a1b11ae1") + b"official")
    raw_hash = hashlib.sha256(raw_path.read_bytes()).hexdigest()
    manifest = json.loads(manifest_path.read_text())
    manifest["processing_runs"][0]["catalog_sha256"] = catalog_hash
    manifest["catalog_sha256"] = manifest["active_catalog_sha256"] = catalog_hash
    pdf = manifest["artifacts"][-1]
    pdf["media_type"] = "application/pdf"
    pdf["derivation"] = {"source_artifact_id": "artifact-doc", "source_sha256": raw_hash}
    manifest["artifacts"].append(
        {
            "artifact_id": "artifact-doc",
            "artifact_key": "congbao-2-doc",
            "source_url": "https://congbao.example.test/2.doc",
            "quality_status": "PASSED",
            "media_type": "application/msword",
            "storage_path": raw_path.as_posix(),
            "sha256": raw_hash,
            "byte_size": raw_path.stat().st_size,
        }
    )
    manifest_path.write_text(json.dumps(manifest))
    run_path = identity_dir / "run.json"
    run = json.loads(run_path.read_text())
    run["catalog_sha256"] = catalog_hash
    run_path.write_text(json.dumps(run))
    return raw_path


@pytest.mark.parametrize("derived", [False, True])
def test_parse_structure_falls_back_to_linked_companion_pdf(tmp_path, monkeypatch, derived):
    catalog_path, manifest_path, identity_dir = _fixture(tmp_path, with_companion=True)
    if derived:
        _office_companion(catalog_path, manifest_path, identity_dir, tmp_path)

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


def test_structure_rejects_derived_pdf_when_original_raw_changed(tmp_path):
    catalog, manifest, identity = _fixture(tmp_path, with_companion=True)
    raw = _office_companion(catalog, manifest, identity, tmp_path)
    raw.write_bytes(b"changed raw")

    with pytest.raises(StructureParsingError, match="checksum"):
        parse_structure(catalog, manifest, identity, tmp_path / "structure")


def test_parse_structure_skips_non_canonical_duplicate_documents(tmp_path):
    """Kiểm tra parse_structure bỏ qua văn bản trùng lặp (is_canonical là False hoặc đã xử lý)."""
    catalog_path, manifest_path, identity_dir = _fixture(tmp_path)
    doc_path = identity_dir / "documents.jsonl"
    existing_docs = _jsonl(doc_path)
    duplicate_doc = dict(existing_docs[0])
    duplicate_doc["document_candidate_id"] = "vbpl:dup-1"
    duplicate_doc["identity_status"] = "EXACT_DUPLICATE"
    duplicate_doc["is_canonical"] = False

    all_docs = [*existing_docs, duplicate_doc]
    doc_path.write_text("".join(json.dumps(d) + "\n" for d in all_docs), encoding="utf-8")

    run_path = identity_dir / "run.json"
    run_data = json.loads(run_path.read_text(encoding="utf-8"))
    run_data["output_sha256"]["documents.jsonl"] = hashlib.sha256(doc_path.read_bytes()).hexdigest()
    run_path.write_text(json.dumps(run_data), encoding="utf-8")

    out_dir = tmp_path / "structure"
    result = parse_structure(catalog_path, manifest_path, identity_dir, out_dir)

    statuses = _jsonl(out_dir / "document_parse_status.jsonl")
    dup_status = next(s for s in statuses if s["document_candidate_id"] == "vbpl:dup-1")
    assert dup_status["parse_status"] == "DUPLICATE_DOCUMENT_SKIPPED"

    nodes = _jsonl(out_dir / "structure_candidates.jsonl")
    assert not any(n["document_candidate_id"] == "vbpl:dup-1" for n in nodes)
    # Số văn bản parse thành công vẫn là 1 (chỉ vbpl:1, vbpl:2 không có embedded fulltext)
    assert result["counts"]["documents_parsed"] == 1


def test_parse_structure_keeps_fulltext_for_unresolved_identity(tmp_path):
    catalog_path, manifest_path, identity_dir = _fixture(tmp_path)
    path = identity_dir / "documents.jsonl"
    documents = _jsonl(path)
    documents[0].update(identity_status="CONFLICT_UNRESOLVED", is_canonical=False)
    path.write_text("".join(json.dumps(d) + "\n" for d in documents), encoding="utf-8")
    run_path = identity_dir / "run.json"
    run = json.loads(run_path.read_text(encoding="utf-8"))
    run["output_sha256"][path.name] = hashlib.sha256(path.read_bytes()).hexdigest()
    run_path.write_text(json.dumps(run), encoding="utf-8")

    output = tmp_path / "structure"
    result = parse_structure(catalog_path, manifest_path, identity_dir, output)
    nodes = _jsonl(output / "structure_candidates.jsonl")
    assert result["counts"]["documents_parsed"] == 1
    assert nodes
    assert {n["identity_status"] for n in nodes} == {"CONFLICT_UNRESOLVED"}
    assert {n["verification_status"] for n in nodes} == {"CANDIDATE"}


def test_catalog_fulltext_companion_is_preferred_over_embedded_portal_text(tmp_path, monkeypatch):
    catalog, manifest, identity = _fixture(tmp_path, with_companion=True)
    path = identity / "documents.jsonl"
    docs = _jsonl(path)
    for field in ("has_embedded_fulltext", "content_sha256", "content_locator"):
        docs[1][field] = docs[0][field]
    docs[1]["content_identity_status"] = "MULTIPLE_SOURCE_CONTENTS_UNRESOLVED"
    path.write_text("".join(json.dumps(d) + "\n" for d in docs))
    run_path = identity / "run.json"
    run = json.loads(run_path.read_text())
    run["output_sha256"]["documents.jsonl"] = hashlib.sha256(path.read_bytes()).hexdigest()
    run_path.write_text(json.dumps(run))

    def extract(path, *, expected_sha256):
        return [{"page": 1, "line": 0, "text": "Điều 1. Quy định chính xác", "bold_ratio": 1.0}], {
            "extractor": "pdftohtml",
            "extractor_version": "test",
            "raw_artifact_sha256": expected_sha256,
            "source_content_sha256": "b" * 64,
            "line_count": 1,
        }

    monkeypatch.setattr("labor_law_rag.parsing.structure.extract_pdf_lines", extract)
    out = tmp_path / "structure"
    parse_structure(catalog, manifest, identity, out)
    status = next(
        s
        for s in _jsonl(out / "document_parse_status.jsonl")
        if s["document_candidate_id"] == "vbpl:2"
    )
    assert status["parse_status"] == "PARSED_PDF_FALLBACK"
    assert status["source_selection"]["reason"] == "CATALOG_FULLTEXT_COMPANION"
    assert status["source_selection"]["embedded_parse_status"] == "PARSED_CLASSIFIED"
    assert not status["requires_structure_review"]
    assert (
        status["source_selection"]["unselected_content_identity_status"]
        == "MULTIPLE_SOURCE_CONTENTS_UNRESOLVED"
    )


def test_official_html_action_view_preserves_parent_lineage_and_refuses_missing_html(tmp_path):
    catalog, manifest, identity = _fixture(tmp_path)
    parent = tmp_path / "parent"
    old = parse_structure(catalog, manifest, identity, parent)
    output = tmp_path / "action-html"
    result = parse_structure(
        catalog,
        manifest,
        identity,
        output,
        official_html_document_ids={"document:one"},
        parent_structure_dir=parent,
    )
    selection = result["official_html_action_sources"]
    assert (
        selection["parent_structure_sha256"] == old["output_sha256"]["structure_candidates.jsonl"]
    )
    assert _jsonl(output / "structure_candidates.jsonl") == _jsonl(
        parent / "structure_candidates.jsonl"
    )
    with pytest.raises(StructureParsingError, match="thiếu raw HTML"):
        parse_structure(
            catalog,
            manifest,
            identity,
            tmp_path / "missing",
            official_html_document_ids={"document:two"},
            parent_structure_dir=parent,
        )
    (parent / "structure_candidates.jsonl").write_text("changed")
    with pytest.raises(StructureParsingError, match="parent structure checksum"):
        parse_structure(
            catalog,
            manifest,
            identity,
            tmp_path / "stale",
            official_html_document_ids={"document:one"},
            parent_structure_dir=parent,
        )
