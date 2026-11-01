import pytest

from labor_law_rag.parsing.structure import _parse_html, _parse_pdf

DOC = {
    "document_id": "document:test",
    "document_candidate_id": "vbpl:test",
    "artifact_id": "raw:test",
    "content_locator": "$.data.documentContent.content",
}


def test_appendix_section_before_new_form_is_not_owned_by_previous_form():
    nodes, status = _parse_html(
        DOC,
        "<p>Phụ lục III</p><p>Mẫu số B04/BCTC-QBH</p>"
        "<p>II. Cơ sở lập báo cáo tài chính</p><p>Nội dung biểu mẫu.</p>"
        "<p>II. BÁO CÁO THÔNG TIN TÀI CHÍNH QUỸ BẢO HIỂM</p>"
        "<p>1. Mẫu biểu báo cáo</p><p>Mẫu số B01/TTTC-QBH</p>",
    )
    assert not status["requires_structure_review"]
    sections = [node for node in nodes if node["node_type"] == "SECTION"]
    assert [node["structure_path"] for node in sections] == [
        ["APPENDIX:III", "FORM:MẪU-B04/BCTC-QBH", "SECTION:II"],
        ["APPENDIX:III", "SECTION:II"],
    ]


@pytest.mark.parametrize("clause", ["| 4. Thời gian chăm sóc", "_ 4, Văn bản chứng minh"])
def test_pdf_ocr_clause_and_point_prefix_noise_preserves_owner(clause):
    texts = ["Điều 24. Hồ sơ", "3. Nội dung trước", clause, "_ a) Bản sao", "b) Bản chính"]
    lines = [
        {"page": 1, "line": i, "global_line": i, "text": text, "top": i * 20}
        for i, text in enumerate(texts)
    ]
    nodes, status = _parse_pdf(
        DOC,
        lines,
        {
            "source_content_sha256": "a" * 64,
            "raw_artifact_sha256": "b" * 64,
            "extractor": "tesseract",
            "extractor_version": "test",
            "ocr": {"empty_pages": []},
        },
        "raw:test",
    )
    assert not status["requires_structure_review"]
    assert [n["structure_path"] for n in nodes] == [
        ["ARTICLE:24"],
        ["ARTICLE:24", "CLAUSE:3"],
        ["ARTICLE:24", "CLAUSE:4"],
        ["ARTICLE:24", "CLAUSE:4", "POINT:a"],
        ["ARTICLE:24", "CLAUSE:4", "POINT:b"],
    ]
    assert nodes[2]["heading_text"] == clause
    assert nodes[3]["direct_content_segments"][0]["source_start"] == 5


def test_ocr_appendix_and_form_heading_noise_preserves_form_boundaries():
    nodes, status = _parse_html(
        DOC | {"pdf_ocr": True},
        '<p class="prov-appendix">" Phụ lục 10 |</p><p>Mẫu số B04/BCTC-QBH</p>'
        "<p>II. Cơ sở lập báo cáo tài chính</p>"
        "<p>II. BÁO CÁO THÔNG TIN TÀI CHÍNH QUỸ BẢO HIỂM</p>"
        "<p>1. Mẫu biểu báo cáo</p><p>Mau số B01/TTTC-QBH</p>",
    )
    assert not status["requires_structure_review"]
    assert nodes[0]["label_raw"] == "10"
    assert nodes[0]["heading_text"] == '" Phụ lục 10 |'
    assert nodes[3]["structure_path"] == ["APPENDIX:10", "SECTION:II"]
    assert nodes[-1]["structure_path"] == ["APPENDIX:10", "FORM:MẪU-B01/TTTC-QBH"]


@pytest.mark.parametrize(
    "text,label",
    [
        ("Phụ iục 01", "01"),
        ("SỐ Phụ lục 02", "02"),
        ('7" Phu luc 05 ,', "05"),
        ("| - . , Phu luc 15 .", "15"),
        ("a Phu luc 14", "14"),
    ],
)
def test_isolated_ocr_appendix_headers_are_recognized_but_citations_stay_in_clause(text, label):
    texts = [
        "Điều 1. Nội dung",
        "1. Nộp biểu mẫu tại",
        "| Phụ lục 07 ban hành kèm theo Thông tư này",
        "Điều 2. Hiệu lực",
        "1. Thi hành",
        text,
    ]
    lines = [
        {"page": i // 5 + 1, "line": i % 5, "global_line": i, "text": t, "top": i % 5 * 20}
        for i, t in enumerate(texts)
    ]
    nodes, status = _parse_pdf(
        DOC,
        lines,
        {
            "source_content_sha256": "a" * 64,
            "raw_artifact_sha256": "b" * 64,
            "extractor": "tesseract",
            "extractor_version": "test",
            "ocr": {"empty_pages": []},
        },
        "raw:test",
    )
    assert not status["requires_structure_review"]
    assert [n["label_raw"] for n in nodes if n["node_type"] == "APPENDIX"] == [label]
    assert nodes[2]["structure_path"] == ["ARTICLE:2"]
    assert "Phụ lục 07" in nodes[1]["direct_content"]


def test_pdf_shared_closing_rule_keeps_all_continuation_lines_in_clause():
    texts = [
        "Điều 24. Hồ sơ",
        "4. Văn bản chứng minh",
        "a) Bản sao",
        "b) Bản chính",
        "Các văn bản quy định tại điểm a, điểm b khoản này là văn bản của nước",
        "ngoài thì phải được dịch ra tiếng Việt, chứng thực và được hợp pháp hóa lãnh sự.",
        "5. Giấy chứng nhận tiền ký quỹ",
    ]
    lines = [
        {"page": 1, "line": i, "global_line": i, "text": text, "top": i * 20}
        for i, text in enumerate(texts)
    ]
    nodes, status = _parse_pdf(
        DOC,
        lines,
        {
            "source_content_sha256": "a" * 64,
            "raw_artifact_sha256": "b" * 64,
            "extractor": "tesseract",
            "extractor_version": "test",
            "ocr": {"empty_pages": []},
        },
        "raw:test",
    )
    assert not status["requires_structure_review"]
    clause = next(n for n in nodes if n["structure_path"] == ["ARTICLE:24", "CLAUSE:4"])
    assert texts[4] + " " + texts[5] in clause["direct_content"]
    assert [s["element_index"] for s in clause["direct_content_segments"]] == [1, 4, 5]
    point_b = next(n for n in nodes if n["structure_path"] == ["ARTICLE:24", "CLAUSE:4", "POINT:b"])
    assert "ngoài thì phải" not in point_b["direct_content"]


def test_legacy_roman_sections_accept_mixed_case_and_nested_letter_sections():
    nodes, status = _parse_html(
        DOC,
        "<p>I. ĐỐI TƯỢNG</p><p>A. Bản quy định thương tật</p><p>1. Nội dung A.</p>"
        "<p>B. Bản quy định bệnh tật</p><p>1. Nội dung B.</p>"
        "<p>II. TRÁCH NHIỆM CỦA BÁC Sĩ</p><p>1. Trách nhiệm.</p>",
    )
    assert not status["requires_structure_review"]
    clauses = [node for node in nodes if node["node_type"] == "CLAUSE"]
    assert [node["structure_path"] for node in clauses] == [
        ["SECTION:I", "SUBSECTION:A", "CLAUSE:1"],
        ["SECTION:I", "SUBSECTION:B", "CLAUSE:1"],
        ["SECTION:II", "CLAUSE:1"],
    ]


def test_portal_classes_do_not_turn_numbered_legacy_clauses_into_section_titles():
    nodes, status = _parse_html(
        DOC,
        '<p class="prov-part">I. ĐỐI TƯỢNG</p>'
        '<p class="prov-section">1. Nội dung một.</p>'
        '<p class="prov-section">2. Nội dung hai.</p>'
        '<p class="prov-part">II. QUYỀN LỢI</p>'
        '<p class="prov-section">1. Nội dung ba.</p>',
    )
    assert not status["requires_structure_review"]
    clauses = [node for node in nodes if node["node_type"] == "CLAUSE"]
    assert [node["label_raw"] for node in clauses] == ["1", "2", "1"]
    assert len({tuple(node["structure_path"]) for node in nodes}) == len(nodes)


@pytest.mark.parametrize(
    "amount", ["198.000", "3.250.000", "1.210. 000 đồng x 2,95 x 02 tháng = 7.139.000 đồng."]
)
def test_amounts_without_currency_or_with_digit_spacing_do_not_create_clauses(amount):
    nodes, status = _parse_html(
        DOC, f"<p>Điều 1. Nội dung</p><p>1. Mức tiền:</p><p>{amount}</p><p>2. Nội dung khác.</p>"
    )
    assert [node["label_raw"] for node in nodes] == ["1", "1", "2"]
    assert amount in nodes[1]["direct_content"]
    assert not status["requires_structure_review"]


def test_article_accent_typo_still_preserves_explicit_portal_article_boundary():
    nodes, status = _parse_html(
        DOC,
        '<p class="prov-article">Điều 37. Nội dung</p><p>1. Nội dung một.</p>'
        '<p class="prov-article">Điêu 38. Nội dung tiếp theo</p><p>1. Nội dung hai.</p>',
    )
    assert [node["label_raw"] for node in nodes if node["node_type"] == "ARTICLE"] == ["37", "38"]
    assert nodes[2]["heading_text"] == "Điêu 38. Nội dung tiếp theo"
    assert not status["requires_structure_review"]


def test_closed_replacement_with_inner_ascii_quotes_is_owned_by_amending_clause():
    nodes, status = _parse_html(
        DOC,
        "<p>Điều 1. Sửa đổi</p><p>1. Sửa đổi Điều 23:</p><p>“Điều 23. Quy định</p>"
        '<p>1. Người được gọi là "người lao động".</p><p>2. Nội dung tiếp theo.”</p>'
        "<p>2. Bãi bỏ Điều 24.</p>",
    )
    assert [node["structure_path"] for node in nodes] == [
        ["ARTICLE:1"],
        ["ARTICLE:1", "CLAUSE:1"],
        ["ARTICLE:1", "CLAUSE:2"],
    ]
    assert '"người lao động"' in nodes[1]["direct_content"]
    assert not status["requires_structure_review"]


def test_form_boundaries_and_table_rows_do_not_create_repeated_legal_clauses():
    nodes, status = _parse_html(
        DOC,
        "<p>Phụ lục I</p><p>Mẫu số 01</p><p>ĐỀ NGHỊ KẾT NỐI</p><p>1. Tên tổ chức.</p>"
        "<table><tr><td>1.</td><td>Nội dung dòng một</td></tr><tr><td>2.</td><td>Nội dung dòng hai</td></tr></table>"
        "<p>Mẫu số 02</p><p>ĐỀ NGHỊ THAY ĐỔI</p><p>1. Tên tổ chức.</p>",
    )
    assert not status["requires_structure_review"]
    clauses = [node for node in nodes if node["node_type"] == "FORM_FIELD"]
    assert len(clauses) == 2
    assert clauses[0]["structure_path"] != clauses[1]["structure_path"]
    assert any("Nội dung dòng hai" in (node["direct_content"] or "") for node in nodes)


def test_shared_closing_paragraph_is_mapped_to_clause_with_resolution_evidence():
    nodes, status = _parse_html(
        DOC,
        "<p>Điều 1. Điều kiện</p><p>1. Áp dụng nếu:</p><p>a) Điều kiện A;</p><p>b) Điều kiện B.</p>"
        "<p>Các điều kiện tại điểm a và điểm b khoản này phải đồng thời được đáp ứng.</p>",
    )
    assert not status["requires_structure_review"]
    assert "đồng thời" in nodes[1]["direct_content"]
    assert "đồng thời" not in nodes[-1]["direct_content"]
    assert (
        status["content_scope_resolutions"][0]["resolved_parent_id"]
        == nodes[1]["node_candidate_id"]
    )
    assert nodes[1]["direct_content_segments"][-1]["element_index"] == 4


def test_self_point_reference_and_external_cross_reference_are_not_scope_ambiguities():
    nodes, status = _parse_html(
        DOC,
        "<p>Điều 1. Điều kiện</p><p>1. Các trường hợp:</p><p>a) Trường hợp A.</p>"
        "<p>Trường hợp người lao động thuộc các quy định tại điểm này chỉ hưởng mức cao nhất.</p>"
        "<p>+ Đề xuất các nội dung quy định tại điểm 3 phần I Thông tư này.</p>",
    )
    assert not status["requires_structure_review"]
    assert "mức cao nhất" in nodes[-1]["direct_content"]
    assert "Đề xuất" in nodes[-1]["direct_content"]


def test_pdf_legacy_sections_work_without_bold_or_article_headings():
    lines = [
        {
            "page": 1,
            "line": i,
            "global_line": i,
            "text": text,
            "top": i * 20,
            "left": 85,
            "height": 17,
            "bold_ratio": 0,
            "article_label_bold": False,
        }
        for i, text in enumerate(
            [
                "THÔNG TƯ",
                "I - ĐỐI TƯỢNG THU BẢO HIỂM XÃ HỘI",
                "1. Các doanh nghiệp Nhà nước.",
                "II - MỨC THU",
                "1. Mức thu bảo hiểm.",
            ]
        )
    ]
    nodes, status = _parse_pdf(
        DOC,
        lines,
        {
            "source_content_sha256": "a" * 64,
            "raw_artifact_sha256": "b" * 64,
            "extractor": "pdftohtml",
            "extractor_version": "test",
        },
        "pdf:test",
    )
    assert len(nodes) == 4
    assert not status["requires_structure_review"]
    assert nodes[1]["source_locator"] == "pdf.pages[1].lines[2]"


def test_exact_portal_body_copy_retains_source_aliases_and_not_duplicate_tree():
    body = "<p>Điều 1. Nội dung</p><p>1. Quy định một.</p><p>2. Quy định hai.</p>"
    nodes, status = _parse_html(DOC, body + body)
    assert len(nodes) == 3
    assert not status["requires_structure_review"]
    assert status["duplicate_source_blocks"]
    assert nodes[0]["source_aliases"][0]["source_locator"].endswith("html_elements[3]")


def test_pdf_body_copy_aliases_map_to_original_pdf_page_and_line():
    texts = ["Điều 1. Nội dung", "1. Quy định một.", "2. Quy định hai."] * 2
    lines = [
        {"page": 1 + i // 3, "line": i % 3, "global_line": 10 + i, "text": text, "bold_ratio": 1}
        for i, text in enumerate(texts)
    ]
    nodes, _ = _parse_pdf(
        DOC,
        lines,
        {
            "source_content_sha256": "a" * 64,
            "raw_artifact_sha256": "b" * 64,
            "extractor": "pdftohtml",
            "extractor_version": "test",
        },
        "pdf:test",
    )
    alias = nodes[1]["source_aliases"][0]
    assert alias["source_locator"] == "pdf.pages[2].lines[1]"
    assert alias["direct_content_segments"][0]["locator"] == "pdf.pages[2].lines[1]"
    assert alias["direct_content_segments"][0]["element_index"] == 14


def test_pdf_isolated_chapter_labels_do_not_require_bold_font():
    from labor_law_rag.parsing.structure import _pdf_heading_kinds

    assert _pdf_heading_kinds(
        [
            {"text": "CHƯƠNG I", "bold_ratio": 0},
            {"text": "Điều 1. Phạm vi", "bold_ratio": 1},
            {"text": "CHƯƠNG II", "bold_ratio": 0},
            {"text": "Điều 2. Nội dung", "bold_ratio": 1},
            {"text": "CHƢƠNG III", "bold_ratio": 0},
        ]
    ) == ["CHAPTER", "ARTICLE", "CHAPTER", "ARTICLE", "CHAPTER"]


def test_pdf_bold_isolated_article_without_punctuation_keeps_its_clauses():
    from labor_law_rag.parsing.structure import _pdf_heading_kinds

    assert _pdf_heading_kinds(
        [
            {"text": "Điều 74", "bold_ratio": 1},
            {"text": "1. Nội dung thứ nhất", "bold_ratio": 0},
            {"text": "Điều 75", "bold_ratio": 1},
            {"text": "1. Nội dung thứ hai", "bold_ratio": 0},
            {"text": "Điều 76 của nghị định", "bold_ratio": 1},
            {"text": "Điều 77", "bold_ratio": 0},
        ]
    ) == ["ARTICLE", "CLAUSE", "ARTICLE", "CLAUSE", None, None]


def test_pdf_bold_repealed_article_and_repeated_article_are_not_swallowed():
    from labor_law_rag.parsing.structure import _pdf_heading_kinds

    assert (
        _pdf_heading_kinds(
            [
                {"text": "Điều 16. Nội dung", "bold_ratio": 1},
                {"text": "Điều 17 (được bãi bỏ)", "bold_ratio": 1},
                {"text": "Điều 18. Nội dung", "bold_ratio": 1},
                {"text": "Điều 18. Nội dung khác", "bold_ratio": 1},
            ]
        )
        == ["ARTICLE"] * 4
    )


def test_small_bold_article_in_pdf_footnote_is_not_a_main_article():
    from labor_law_rag.parsing.structure import _pdf_heading_kinds

    assert _pdf_heading_kinds(
        [
            {"text": "Điều 16. Hiệu lực thi hành", "bold_ratio": 1, "height": 23},
            {"text": "Điều 45. Trách nhiệm tổ chức thi hành", "bold_ratio": 1, "height": 17},
            {"text": "Điều 17. Trách nhiệm thi hành", "bold_ratio": 1, "height": 23},
        ]
    ) == ["ARTICLE", None, "ARTICLE"]


def test_ocr_cross_reference_does_not_advance_article_heading_order():
    from labor_law_rag.parsing.structure import _pdf_heading_kinds

    lines = [
        {"text": text, "is_ocr": True}
        for text in [
            "Điều 8. Trợ cấp thôi việc",
            "Điều 125 của Bộ luật Lao động.",
            "Điều 9. Xử lý hợp đồng",
            "Điều 17 (được bãi bỏ)",
        ]
    ]
    assert _pdf_heading_kinds(lines) == ["ARTICLE", None, "ARTICLE", "ARTICLE"]


def test_different_repeated_article_is_not_silently_deduplicated():
    nodes, status = _parse_html(
        DOC,
        "<p>Điều 1. Nội dung</p><p>1. Quy định một.</p><p>Điều 1. Nội dung</p><p>1. Quy định khác.</p>",
    )
    assert len(nodes) == 4
    assert status["requires_structure_review"]


def test_forms_keep_roman_sections_under_each_form():
    nodes, status = _parse_html(
        DOC,
        "<p>Phụ lục I</p><p>Mẫu biểu số 01.</p><p>I. THÔNG TIN</p><p>1. Tên đơn vị.</p>"
        "<p>Mẫu biểu số 02.</p><p>I. THÔNG TIN</p><p>1. Tên đơn vị khác.</p>",
    )
    assert not status["requires_structure_review"]
    assert len([n for n in nodes if n["node_type"] == "FORM"]) == 2
    assert len({tuple(n["structure_path"]) for n in nodes}) == len(nodes)


def test_accounting_form_codes_keep_each_roman_outline_separate():
    nodes, status = _parse_html(
        DOC,
        "<p>Phụ lục III</p><p>Mẫu số B01/BCTC-QBH</p><p>I. THÔNG TIN</p>"
        "<p>Mẫu số B04/BCTC-QBH</p><p>I. THUYẾT MINH</p>",
    )
    assert len([n for n in nodes if n["node_type"] == "FORM"]) == 2
    assert not status["requires_structure_review"]


def test_appendix_catalog_rows_stay_in_catalog_instead_of_repeating_roman_sections():
    nodes, status = _parse_html(
        DOC,
        "<p>Phụ lục III</p><p>I. DANH MỤC MẪU BIỂU</p>"
        "<p>I. Báo cáo tài chính quỹ bảo hiểm</p><p>II. Báo cáo thông tin tài chính</p>"
        "<p>II. BÁO CÁO TÀI CHÍNH</p><p>Mẫu số B01/BCTC-QBH</p>",
    )
    assert not status["requires_structure_review"]
    assert "I. Báo cáo tài chính" in nodes[1]["direct_content"]
    assert [n["label_raw"] for n in nodes if n["node_type"] == "SECTION"] == ["I", "II"]


def test_form_reference_and_unclassified_appendix_reference_do_not_open_outline():
    nodes, status = _parse_html(
        DOC,
        "<p>Điều 1. Nội dung</p><p>1. Quy định:</p>"
        "<p>Mẫu số 29 ban hành kèm theo Thông tư này với trung tâm dịch vụ việc làm.</p>"
        '<p class="prov-appendix">PHỤ LỤC</p><p>Mẫu số 02 Quyết định</p>'
        '<p class="prov-content">Phụ lục này quy định các mẫu.</p>'
        "<p>Mẫu số 02</p><p>I. NỘI DUNG</p>",
    )
    assert [n["label_raw"] for n in nodes if n["node_type"] == "FORM"] == ["MẪU-02"]
    assert not status["requires_structure_review"]
    assert "Mẫu số 29" in nodes[1]["direct_content"]


def test_unnumbered_appendices_have_distinct_source_positions():
    nodes, status = _parse_html(
        DOC,
        "<p>PHỤ LỤC</p><p>Mẫu số 01</p><p>I. NỘI DUNG</p>"
        "<p>PHỤ LỤC</p><p>Mẫu số 02</p><p>I. NỘI DUNG</p>",
    )
    assert [n["label_raw"] for n in nodes if n["node_type"] == "APPENDIX"] == ["PHỤ LỤC"] * 2
    assert not status["requires_structure_review"]


def test_next_explicit_amendment_bounds_replacement_with_missing_closing_quote():
    nodes, status = _parse_html(
        DOC,
        "<p>Điều 1. Sửa đổi</p><p>1. Sửa đổi Điều 23:</p><p>“Điều 23. Quy định</p>"
        "<p>1. Nội dung một.</p><p>2. Nội dung hai.</p><p>2. Sửa đổi khoản 1 Điều 24:</p>"
        "<p>“1. Nội dung ba.”</p><p>Điều 2. Thi hành</p>",
    )
    assert not status["requires_structure_review"]
    assert [n["label_raw"] for n in nodes] == ["1", "1", "2", "2"]
    assert "Nội dung hai" in nodes[1]["direct_content"]


def test_form_field_numbers_are_positional_and_instructions_have_their_own_outline():
    nodes, status = _parse_html(
        DOC,
        "<p>Phụ lục I</p><p>Mẫu số 01</p><p>I. THÔNG TIN</p><p>1. Tên đơn vị.</p>"
        "<p>1. Địa chỉ.</p><p>HƯỚNG DẪN GHI</p><p>I. MỤC ĐÍCH</p><p>1. Hướng dẫn.</p>",
    )
    assert not status["requires_structure_review"]
    fields = [n for n in nodes if n["node_type"] == "FORM_FIELD"]
    assert [n["label_raw"] for n in fields] == ["1", "1", "1"]
    assert len({tuple(n["structure_path"]) for n in nodes}) == len(nodes)
    assert all(n["parser"] == "POSITIONAL_FORM_FIELD" for n in fields)


def test_legacy_numbered_list_does_not_duplicate_its_outer_section_clause():
    nodes, status = _parse_html(
        DOC,
        "<p>Phụ lục</p><p>I. THỦ TỤC</p><p>1. Giám định lần đầu</p>"
        "<p>Khi đi phải mang các giấy tờ sau:</p><p>1. Giấy giới thiệu.</p><p>2. Giấy chứng nhận.</p>"
        "<p>3. Chứng minh thư.</p><p>2. Giám định lại</p><p>Nội dung khác.</p>",
    )
    assert not status["requires_structure_review"]
    assert [n["label_raw"] for n in nodes if n["node_type"] == "CLAUSE"] == ["1", "2"]
    assert [n["label_raw"] for n in nodes if n["node_type"] == "LIST_ITEM"] == ["1", "2", "3"]


def test_reference_to_current_point_keeps_its_continuation_under_that_point():
    nodes, status = _parse_html(
        DOC,
        "<p>Điều 1. Mức hưởng</p><p>1. Các trường hợp:</p><p>a) Trường hợp A.</p>"
        "<p>Mức hưởng của đối tượng quy định tại điểm a khoản này được tính theo mức lương.</p>",
    )
    assert "Mức hưởng của" in nodes[-1]["direct_content"]
    assert status["content_scope_resolutions"] == []


@pytest.mark.parametrize(
    "text,owner",
    [
        (
            (
                "Đối với tai nạn lao động được quy định tại các điểm b, c và d của khoản này có tình tiết phức tạp "
                "thì thời hạn gia hạn không vượt quá thời hạn quy định tại các điểm này."
            ),
            "CLAUSE",
        ),
        (
            "Các đối tượng quy định tại Khoản 1 và Khoản 2 Điều này sau đây gọi chung là người lao động.",
            "ARTICLE",
        ),
    ],
)
def test_plural_point_and_repeated_clause_references_resolve_shared_scope(text, owner):
    nodes, _ = _parse_html(
        DOC,
        "<p>Điều 1. Đối tượng</p><p>1. Nội dung một.</p>"
        "<p>2. Nội dung hai:</p><p>b) Đối tượng B;</p><p>c) Đối tượng C;</p><p>d) Đối tượng D.</p>"
        f"<p>{text}</p>",
    )
    resolved = next(n for n in nodes if text in (n["direct_content"] or ""))
    assert resolved["node_type"] == owner


def test_other_clause_reference_keeps_the_current_point_continuation():
    nodes, status = _parse_html(
        DOC,
        "<p>Điều 14. Hồ sơ</p><p>1. Thành phần hồ sơ.</p><p>2. Nộp hồ sơ</p>"
        "<p>a) Nộp trực tiếp hoặc qua Cổng Dịch vụ công.</p>"
        "<p>Trường hợp người lao động nộp hồ sơ qua Cổng Dịch vụ công Quốc gia: hồ sơ là bản chụp. "
        "Hồ sơ đề nghị hưởng trợ cấp thất nghiệp nộp trực tiếp thực hiện theo quy định tại khoản 1 Điều này.</p>",
    )
    assert "Trường hợp người lao động" in nodes[-1]["direct_content"]
    assert status["content_scope_resolutions"] == []


def test_explicit_sibling_points_scope_resolves_without_requiring_clause_reference():
    nodes, status = _parse_html(
        DOC,
        "<p>Điều 1. Điều kiện</p><p>1. Các điều kiện:</p>"
        "<p>a) Điều kiện A;</p><p>b) Điều kiện B.</p>"
        "<p>Các điểm a và b phải đồng thời đáp ứng điều kiện này.</p>",
    )
    assert "đồng thời" in nodes[1]["direct_content"]
    assert not status["requires_structure_review"]


def test_relative_shared_scope_is_flagged_when_its_scope_is_not_identified():
    _, status = _parse_html(
        DOC,
        "<p>Điều 1. Điều kiện</p><p>1. Các điều kiện:</p>"
        "<p>a) Điều kiện A;</p><p>b) Điều kiện B.</p>"
        "<p>Các khoản trên phải đồng thời đáp ứng điều kiện này.</p>",
    )
    assert status["structure_issues"] == ["UNNUMBERED_SCOPE_UNRESOLVED"]
    assert len(status["unresolved_content_scopes"]) == 1


def test_ocr_pdf_headings_use_explicit_labels_when_font_weight_is_unavailable():
    lines = [
        {"page": 1, "line": i, "global_line": i, "text": text, "bold_ratio": 0.0}
        for i, text in enumerate(
            [
                "Chương I",
                "Điều 1. Phạm vi",
                "1. Nội dung một.",
                "Điều 2. Đối tượng",
                "1. Nội dung hai.",
            ]
        )
    ]
    nodes, status = _parse_pdf(
        DOC,
        lines,
        {
            "source_content_sha256": "a" * 64,
            "raw_artifact_sha256": "b" * 64,
            "extractor": "pdftohtml+tesseract",
            "extractor_version": "test",
            "ocr": {"version": 2, "page_count": 1, "empty_pages": []},
        },
        "pdf:test",
    )
    assert [n["node_type"] for n in nodes] == ["CHAPTER", "ARTICLE", "CLAUSE", "ARTICLE", "CLAUSE"]
    assert not status["requires_structure_review"]
    assert status["ocr"]["version"] == 2


def test_ocr_heading_prefix_noise_keeps_raw_text_and_does_not_accept_quoted_articles():
    texts = [
        "Điều 1. Phạm vi",
        "1. Nội dung.",
        "Í Điều 2. Tài khoản",
        "a Điều 3. Thanh khoản",
        ".Điều 4. Nguồn tài chính",
        "_ Điều 5. Chi phí",
        ": Điều 6. Nuôi dưỡng",
        ". Diéu 7. Bên thuê lại lao động",
        "“Điều 8. Trích dẫn”",
    ]
    lines = [
        {"page": 1, "line": i, "global_line": i, "text": text, "bold_ratio": 0.0}
        for i, text in enumerate(texts)
    ]
    nodes, _ = _parse_pdf(
        DOC,
        lines,
        {
            "source_content_sha256": "a" * 64,
            "raw_artifact_sha256": "b" * 64,
            "extractor": "pdftohtml+tesseract",
            "extractor_version": "test",
            "ocr": {"version": 2},
        },
        "pdf:test",
    )
    articles = [n for n in nodes if n["node_type"] == "ARTICLE"]
    assert [n["label_raw"] for n in articles] == ["1", "2", "3", "4", "5", "6", "7"]
    assert articles[1]["heading_text"] == "Í Điều 2. Tài khoản"
    assert articles[1]["source_locator"] == "pdf.pages[1].lines[2]"


def test_pdf_legacy_outline_is_not_disabled_by_unbold_cross_reference_line():
    texts = [
        "I. PHẠM VI",
        "1. Nội dung một.",
        "Điều 6 Nghị định số 04/2005/NĐ-CP được áp dụng.",
        "II. THẨM QUYỀN",
        "1. Nội dung hai.",
    ]
    lines = [
        {"page": 1, "line": i, "global_line": i, "text": t, "bold_ratio": float(i in {0, 3})}
        for i, t in enumerate(texts)
    ]
    nodes, status = _parse_pdf(
        DOC,
        lines,
        {
            "source_content_sha256": "a" * 64,
            "raw_artifact_sha256": "b" * 64,
            "extractor": "pdftohtml",
            "extractor_version": "test",
        },
        "pdf:test",
    )
    assert [n["label_raw"] for n in nodes if n["node_type"] == "SECTION"] == ["I", "II"]
    assert [n["label_raw"] for n in nodes if n["node_type"] == "CLAUSE"] == ["1", "1"]
    assert not status["requires_structure_review"]


def test_ocr_empty_page_is_not_reported_as_complete_fulltext():
    nodes, status = _parse_pdf(
        DOC,
        [{"page": 1, "line": 0, "global_line": 0, "text": "Điều 1. Nội dung"}],
        {
            "source_content_sha256": "a" * 64,
            "raw_artifact_sha256": "b" * 64,
            "extractor": "pdftohtml+tesseract",
            "extractor_version": "test",
            "ocr": {"version": 2, "empty_pages": [2]},
        },
        "pdf:test",
    )
    assert status["requires_structure_review"]
    assert "OCR_EMPTY_PAGE_UNRESOLVED" in nodes[0]["structure_issues"]


def test_blank_page_review_is_bound_to_source_and_evidence_hash(tmp_path, monkeypatch):
    import base64
    import hashlib
    import subprocess

    from labor_law_rag.parsing.structure import StructureParsingError, _reviewed_blank_pages

    evidence = tmp_path / "review.png"
    evidence.write_bytes(
        base64.b64decode(
            "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+a5AAAAABJRU5ErkJggg=="
        )
    )
    monkeypatch.setattr(
        "labor_law_rag.parsing.structure.subprocess.run",
        lambda *a, **k: subprocess.CompletedProcess(a[0], 0, stdout="", stderr=""),
    )
    observation = {
        "page": 30,
        "method": "VISUAL_INSPECTION",
        "source_artifact_sha256": "b" * 64,
        "evidence_path": str(evidence),
        "evidence_sha256": hashlib.sha256(evidence.read_bytes()).hexdigest(),
        "evidence_byte_size": evidence.stat().st_size,
    }
    metadata = {
        "source_content_sha256": "a" * 64,
        "raw_artifact_sha256": "b" * 64,
        "extractor": "tesseract",
        "extractor_version": "test",
        "ocr": {"empty_pages": [30, 31]},
    }
    reviewed = _reviewed_blank_pages({"reviewed_blank_pdf_pages": [observation]}, metadata)
    _, status = _parse_pdf(
        DOC, [{"page": 1, "line": 0, "text": "Điều 1. Nội dung"}], reviewed, "pdf:test"
    )
    assert status["ocr"]["unresolved_empty_pages"] == [31]
    assert status["requires_structure_review"]
    for replacement in [
        {"source_artifact_sha256": "c" * 64},
        {"page": 32},
        {"evidence_byte_size": 0},
    ]:
        with pytest.raises(StructureParsingError):
            _reviewed_blank_pages(
                {"reviewed_blank_pdf_pages": [observation | replacement]}, metadata
            )

    def invalid_image(*args, **kwargs):
        raise subprocess.CalledProcessError(1, args[0], stderr="invalid image")

    monkeypatch.setattr("labor_law_rag.parsing.structure.subprocess.run", invalid_image)
    with pytest.raises(StructureParsingError):
        _reviewed_blank_pages({"reviewed_blank_pdf_pages": [observation]}, metadata)
    evidence.write_bytes(b"modified page proof")
    with pytest.raises(StructureParsingError):
        _reviewed_blank_pages({"reviewed_blank_pdf_pages": [observation]}, metadata)


def test_slash_clause_markers_separate_legacy_point_groups():
    nodes, status = _parse_html(
        DOC,
        "<p>V. CHẾ ĐỘ TRẢ LƯƠNG</p>"
        "<p>1/ Hình thức trả lương:</p><p>a) Theo thời gian.</p>"
        "<p>2/ Trả lương làm thêm giờ:</p><p>a) Theo thời gian.</p>",
    )
    assert not status["requires_structure_review"]
    assert [n["structure_path"] for n in nodes if n["node_type"] == "POINT"] == [
        ["SECTION:V", "CLAUSE:1", "POINT:a"],
        ["SECTION:V", "CLAUSE:2", "POINT:a"],
    ]


def test_numbered_sublist_under_point_remains_in_its_source_owner():
    nodes, status = _parse_html(
        DOC,
        "<p>Điều 3. Tổ chức bộ máy gồm có:</p>"
        "<p>a) Các cơ quan giúp Bộ trưởng:</p><p>1. Vụ Tổng hợp.</p><p>2. Vụ Chính sách.</p>"
        "<p>b) Các đơn vị sự nghiệp:</p><p>1. Viện Khoa học.</p><p>2. Viện Chỉnh hình.</p>",
    )
    assert not status["requires_structure_review"]
    assert [n["node_type"] for n in nodes] == ["ARTICLE", "POINT", "POINT"]
    assert "2. Vụ Chính sách." in nodes[1]["direct_content"]
    assert "1. Viện Khoa học." in nodes[2]["direct_content"]
    assert len(nodes[2]["direct_content_segments"]) == 3


def test_decimal_letter_subitems_do_not_repeat_point_label():
    nodes, status = _parse_html(
        DOC,
        "<p>II. THANH TOÁN</p><p>3. Thanh toán tiền đặt cọc:</p>"
        "<p>a) Trường hợp đến thanh lý hợp đồng.</p>"
        "<p>a.1) Hoàn thành hợp đồng.</p><p>a.2) Vi phạm hợp đồng.</p>"
        "<p>b) Đơn phương thanh lý.</p>",
    )
    assert not status["requires_structure_review"]
    assert [n["label_raw"] for n in nodes if n["node_type"] == "POINT"] == ["a", "b"]
    assert "a.1) Hoàn thành hợp đồng." in nodes[2]["direct_content"]


def test_portal_content_class_does_not_hide_clause_boundary_with_children():
    nodes, status = _parse_html(
        DOC,
        '<p class="prov-article">Điều 25. Đầu tư</p>'
        '<p class="prov-clause">1. Góp vốn theo các hình thức:</p><p>a) Công ty cổ phần;</p>'
        '<p>b) Công ty hợp danh.</p><p class="prov-content">2. Mua cổ phần theo các hình thức:</p>'
        '<p>a) Mua cổ phần;</p><p>b) Mua phần vốn;</p><p class="prov-content">c) Hình thức khác.</p>',
    )
    assert not status["requires_structure_review"]
    assert [n["label_raw"] for n in nodes if n["node_type"] == "CLAUSE"] == ["1", "2"]
    assert nodes[-1]["structure_path"] == ["ARTICLE:25", "CLAUSE:2", "POINT:c"]


@pytest.mark.parametrize("opening", ["“", '"'])
def test_unclosed_replacement_stops_at_next_explicit_amending_article(opening):
    nodes, status = _parse_html(
        DOC,
        "<p>Điều 1. Sửa đổi Nghị định A</p>"
        f"<p>1. Sửa đổi Điều 21 như sau:</p><p>{opening}Điều 21. Tuyển dụng</p>"
        "<p>1. Đối tượng dự tuyển.</p><p>2. Điều kiện dự tuyển.</p>"
        "<p>Điều 2. Sửa đổi Nghị định B</p><p>1. Sửa đổi Điều 4 như sau:</p>"
        "<p>“Điều 4. Số lượng</p><p>1. Tối đa 23 người.”</p>",
    )
    assert not status["requires_structure_review"]
    assert [n["structure_path"] for n in nodes] == [
        ["ARTICLE:1"],
        ["ARTICLE:1", "CLAUSE:1"],
        ["ARTICLE:2"],
        ["ARTICLE:2", "CLAUSE:1"],
    ]


def test_ascii_replacement_without_closure_stops_at_next_action():
    nodes, status = _parse_html(
        DOC,
        "<p>Điều 1. Sửa đổi</p>"
        '<p>8. Sửa đổi Điều 10 như sau:</p><p>"Điều 10. Kiểm toán quỹ</p>'
        "<p>1. Kiểm toán nhà nước thực hiện kiểm toán.</p>"
        '<p>9. Sửa đổi khoản 1 Điều 11 như sau:</p><p>"1. Chậm đóng bảo hiểm.".</p>',
    )
    assert not status["requires_structure_review"]
    assert [n["label_raw"] for n in nodes] == ["1", "8", "9"]
    assert "1. Kiểm toán nhà nước" in nodes[1]["direct_content"]


def test_replacement_missing_open_quote_requires_target_and_closed_source_block():
    nodes, status = _parse_html(
        DOC,
        "<p>Điều 1. Sửa đổi Nghị định</p>"
        "<p>1. Sửa đổi khoản 1Điều 1 như sau.</p><p>Điều 1.</p>"
        '<p>1. Đối tượng và phạm vi áp dụng gồm:</p><p>a) Doanh nghiệp."</p>'
        "<p>2. Sửa đổi Điều 3 như sau:</p><p>Thay cụm từ A bằng B.</p>",
    )
    assert not status["requires_structure_review"]
    assert [n["structure_path"] for n in nodes] == [
        ["ARTICLE:1"],
        ["ARTICLE:1", "CLAUSE:1"],
        ["ARTICLE:1", "CLAUSE:2"],
    ]
    assert "Điều 1. 1. Đối tượng" in nodes[1]["direct_content"]


def test_declared_outer_clause_ends_numbered_point_sublist():
    nodes, status = _parse_html(
        DOC,
        "<p>Điều 3. Tổ chức:</p><p>1. Các bộ phận:</p>"
        "<p>a) Các đơn vị:</p><p>1. Viện Khoa học.</p>"
        '<p class="prov-clause">2. Nhiệm vụ khác:</p><p>a) Kiểm tra.</p>',
    )
    assert not status["requires_structure_review"]
    assert nodes[-2]["structure_path"] == ["ARTICLE:3", "CLAUSE:2"]
    assert nodes[-1]["structure_path"] == ["ARTICLE:3", "CLAUSE:2", "POINT:a"]


@pytest.mark.parametrize("heading", ["Điều2. Phạm vi", "Điều 2. Phạm vi"])
def test_compact_article_labels_keep_clause_scope(heading):
    nodes, status = _parse_html(
        DOC, f"<p>Điều1. Nội dung</p><p>1. Quy định một.</p><p>{heading}</p><p>1. Quy định hai.</p>"
    )
    assert not status["requires_structure_review"]
    assert nodes[-1]["structure_path"] == ["ARTICLE:2", "CLAUSE:1"]


def test_space_before_clause_separator_restores_point_owner():
    nodes, status = _parse_html(
        DOC,
        "<p>Điều 2. Nhiệm vụ</p><p>11. Ưu đãi:</p><p>a) Chính sách.</p><p>12 . Trợ giúp:</p><p>a) Giảm nghèo.</p>",
    )
    assert not status["requires_structure_review"]
    assert nodes[-1]["structure_path"] == ["ARTICLE:2", "CLAUSE:12", "POINT:a"]


def test_content_class_does_not_hide_chapter_and_section_boundaries():
    nodes, status = _parse_html(
        DOC,
        "<p>Chương II</p><p>Mục 2. TỔ CHỨC</p><p>Điều 34. Yêu cầu</p><p>1. Nội dung.</p>"
        '<p class="prov-content">Chương III</p><p class="prov-content">Mục 1. THỦ TỤC</p>'
        '<p class="prov-content">Điều 35. Thông báo</p><p>1. Nội dung khác.</p>',
    )
    assert not status["requires_structure_review"]
    assert nodes[-1]["structure_path"] == ["CHAPTER:III", "SECTION:1", "ARTICLE:35", "CLAUSE:1"]


def test_form_part_does_not_pop_its_numbered_form_container():
    nodes, status = _parse_html(
        DOC,
        "<p>Phụ lục IV</p><p>Mẫu số 1a</p><p>Phần 1</p><p>1. Họ và tên.</p>"
        "<p>Mẫu số 1b</p><p>Phần 1</p><p>1. Họ và tên.</p>",
    )
    assert not status["requires_structure_review"]
    assert [n["structure_path"] for n in nodes if n["node_type"] == "FORM_PART"] == [
        ["APPENDIX:IV", "FORM:MẪU-1A", "FORM_PART:1"],
        ["APPENDIX:IV", "FORM:MẪU-1B", "FORM_PART:1"],
    ]


def test_unnumbered_contract_occurrences_have_separate_source_containers():
    nodes, status = _parse_html(
        DOC,
        "<p>Điều 1. Ban hành mẫu.</p>"
        "<p>HỢP ĐỒNG LAO ĐỘNG</p><p>(Ban hành kèm theo Quyết định 207)</p><p>Điều 1. Công việc.</p>"
        "<p>HỢP ĐỒNG LAO ĐỘNG</p><p>LABOUR CONTRACT</p><p>(BAN HÀNH KÈM THEO QUYẾT ĐỊNH 207)</p><p>Điều 1. Công việc.</p>",
    )
    assert not status["requires_structure_review"]
    assert len({tuple(n["structure_path"]) for n in nodes}) == len(nodes)
    assert len([n for n in nodes if n["node_type"] == "ARTICLE"]) == 3


def test_adjacent_source_fragment_copy_retains_only_real_alias_segments():
    from labor_law_rag.parsing.structure import _HtmlElements

    content = (
        "<p>I. NGHỈ BÙ</p><p>2. Chế độ nghỉ.</p><p>3. Định mức nhân lực:</p>"
        "<p>2. Chế độ nghỉ.</p><p>3. Định mức nhân lực:</p><p>Nội dung tiếp theo chỉ có một lần.</p>"
    )
    nodes, status = _parse_html(DOC, content)
    assert not status["requires_structure_review"]
    assert status["duplicate_source_blocks"] == [
        {"original_start": 1, "copy_start": 3, "elements": 2}
    ]
    clause = nodes[-1]
    assert "Nội dung tiếp theo" in clause["direct_content"]
    parser = _HtmlElements()
    parser.feed(content)
    parser.close()
    for segment in clause["source_aliases"][0]["direct_content_segments"]:
        assert (
            parser.elements[segment["element_index"]]["text"][
                segment["source_start"] : segment["source_end"]
            ]
            == clause["direct_content"][segment["start"] : segment["end"]]
        )
    assert all(
        s["element_index"] != 7 for s in clause["source_aliases"][0]["direct_content_segments"]
    )
    from labor_law_rag.parsing.source_text import project_source_segments

    alias_node = clause | {
        "direct_content_segments": clause["source_aliases"][0]["direct_content_segments"]
    }
    projected = project_source_segments(alias_node, 0, len(clause["direct_content"]))
    assert projected[-1]["locator"].endswith("html_elements[5]")


def test_separate_unnumbered_chapeaux_keep_numbered_lists_in_article_content():
    nodes, status = _parse_html(
        DOC,
        "<p>Điều 7. Góp vốn</p><p>Bên nước ngoài góp vốn bằng:</p><p>1- Tiền nước ngoài;</p><p>2- Máy móc.</p>"
        "<p>Bên Việt Nam góp vốn bằng:</p><p>1- Tiền Việt Nam;</p><p>2- Tài nguyên.</p><p>Điều 8. Quy định tiếp theo</p>",
    )
    assert not status["requires_structure_review"]
    assert [n["node_type"] for n in nodes] == ["ARTICLE", "ARTICLE"]
    assert "Bên Việt Nam góp vốn bằng: 1- Tiền Việt Nam;" in nodes[0]["direct_content"]


def test_nested_amendment_instructions_stay_under_outer_action():
    nodes, status = _parse_html(
        DOC,
        "<p>Điều 1. Sửa đổi</p><p>1. Sửa đổi Điều 1.</p><p>2. Sửa đổi Điều 2.</p>"
        "<p>19. Sửa đổi, bổ sung Điều 62 như sau:</p><p>1. Sửa đổi điểm b khoản 1 Điều 62 như sau:</p><p>“b) Giấy chứng nhận.”</p>"
        "<p>2. Sửa đổi khoản 3 Điều 62 như sau:</p><p>“3. Phạt tiền.</p><p>a) Tẩy xóa.”</p><p>Điều 2. Thi hành</p>",
    )
    assert not status["requires_structure_review"]
    assert [n["label_raw"] for n in nodes] == ["1", "1", "2", "19", "2"]
    assert "2. Sửa đổi khoản 3" in nodes[-2]["direct_content"]


def test_inserted_unquoted_clause_list_is_content_of_amending_article():
    nodes, status = _parse_html(
        DOC,
        "<p>Điều 1. Sửa đổi</p><p>Bổ sung vào Điều 2 các khoản 6, 7 như sau:</p>"
        "<p>6. Nhà thầu.</p><p>7. Cơ sở y tế.</p><p>2. Điều 5 được sửa đổi như sau:</p><p>“1. Nội dung.”</p>"
        "<p>6. Bãi bỏ Điều 3.</p><p>Điều 2. Thi hành</p>",
    )
    assert not status["requires_structure_review"]
    assert [n["label_raw"] for n in nodes] == ["1", "2", "6", "2"]
    assert "6. Nhà thầu. 7. Cơ sở y tế." in nodes[0]["direct_content"]


def test_mixed_numeric_condition_inside_clause_keeps_literal_without_duplicate_clause():
    nodes, status = _parse_html(
        DOC,
        "<p>Điều 8. Điều kiện</p><p>1. Phải đáp ứng các điều kiện sau:</p>"
        "<p>1. Đã cấp Giấy đăng ký.</p><p>b) Có chương trình.</p><p>2. Nộp hồ sơ.</p>",
    )
    assert not status["requires_structure_review"]
    assert [n["label_raw"] for n in nodes if n["node_type"] == "CLAUSE"] == ["1", "2"]
    assert "1. Đã cấp Giấy đăng ký." in nodes[1]["direct_content"]


def test_example_points_and_attached_list_do_not_share_normative_scope():
    nodes, status = _parse_html(
        DOC,
        "<p>III. CHẾ ĐỘ HƯU TRÍ</p><p>2. Thời gian nghỉ hưu:</p><p>a. Nghề nặng nhọc.</p>"
        "<p>Ví dụ: Nam quân nhân có các thời gian sau:</p><p>a. Từ tháng 3-1962;</p><p>b. Từ tháng 4-1968.</p>"
        "<p>3. Cách tính mức hưởng.</p><p>DANH MỤC</p><p>BỆNH NGHỀ NGHIỆP</p><p>(Theo quy định tại Thông tư số 08)</p>"
        "<p>1. Nhiễm độc chì.</p><p>2. Nhiễm độc benzen.</p>",
    )
    assert not status["requires_structure_review"]
    assert "Ví dụ: Nam quân nhân" in nodes[1]["direct_content"]
    assert nodes[-1]["structure_path"][0].startswith("APPENDIX:")


def test_compact_article_reference_without_separator_is_not_a_new_article():
    nodes, status = _parse_html(DOC, "<p>Điều1. Phạm vi</p><p>Điều2của Luật này áp dụng chung.</p>")
    assert not status["requires_structure_review"]
    assert len(nodes) == 1
    assert nodes[0]["direct_content"] == "Điều2của Luật này áp dụng chung."
