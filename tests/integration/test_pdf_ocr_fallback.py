from pathlib import Path
from types import SimpleNamespace

import pytest

from labor_law_rag.parsing import source_text

_SPARSE_PDF_XML = """<pdf2xml>
<page number="1"><text top="10" left="10" width="40" height="10">Ký bởi</text></page>
<page number="2"></page>
</pdf2xml>"""
_GARBLED_NATIVE_PDF_XML = """<pdf2xml>
<page number="1"><text top="10" left="10" width="800" height="10">Thong tu huong dan f)i~u chinh, doi tuong va pham vi ap dung; noi dung quy dinh chung. Thong tu huong dan f)i~u chinh, doi tuong va pham vi ap dung; f)i~u khoan ap dung.</text></page>
<page number="2"><text top="10" left="10" width="800" height="10">Quy dinh f)i~u chinh phap luat ve dieu kien ap dung va trach nhiem thuc hien; cac muc f)i~u, bieu mau va quy trinh lien quan f)i~u nay. Quy dinh f)i~u chinh phap luat ve dieu kien ap dung va trach nhiem thuc hien.</text></page>
</pdf2xml>"""
_HEALTHY_NATIVE_PDF_XML = """<pdf2xml>
<page number="1"><text top="10" left="10" width="800" height="10">This ordinary English paragraph contains more than one hundred characters and has no encoding artifacts or unusual accent markers.</text></page>
<page number="2"><text top="10" left="10" width="800" height="10">Another ordinary paragraph contains enough native text to remain on the direct extraction path without an OCR fallback.</text></page>
</pdf2xml>"""


def _pgm_with_vertical_strokes(stroke_count, *, width=None, height=60):
    width = width or max(48, stroke_count * 20 + 20)
    pixels = bytearray([255] * (width * height))
    for index in range(stroke_count):
        left = 10 + index * 20
        for y in range(10, 50):
            for x in range(left, left + 4):
                pixels[y * width + x] = 0
    for x in range(3, 6):
        pixels[53 * width + x] = 0
    return f"P5\r\n# projected label\r\n{width} {height}\r\n255\r\n".encode() + bytes(pixels)


def _mock_pdf_tools(
    monkeypatch,
    tmp_path,
    *,
    tsv_outputs=None,
    pdf_xml=_SPARSE_PDF_XML,
    heading_tsv_outputs=None,
    heading_ocr_outputs=None,
    label_ocr_outputs=None,
    label_projection_counts=None,
):
    pdf_path = tmp_path / "source.pdf"
    pdf_path.write_bytes(b"%PDF-test-source")
    cache_dir = tmp_path / "ocr-cache"
    monkeypatch.setattr(source_text, "_OCR_CACHE_DIR", cache_dir, raising=False)
    commands = []

    def make_tsv(text):
        header = (
            "level\tpage_num\tblock_num\tpar_num\tline_num\tword_num\tleft\ttop\t"
            "width\theight\tconf\ttext\n"
        )
        words = text.split()
        rows = []
        left = 20
        for index, word in enumerate(words, start=1):
            width = max(8, len(word) * 9)
            rows.append(f"5\t1\t1\t1\t1\t{index}\t{left}\t20\t{width}\t18\t95\t{word}")
            left += width + 5
        return header + "\n".join(rows) + ("\n" if rows else "")

    def make_boxes(text):
        rows = []
        left = 0
        for character in "".join(text.split()):
            rows.append(f"{character} {left} 0 {left + 8} 18 0")
            left += 12
        return "\n".join(rows)

    def fake_run(command, **_kwargs):
        commands.append(command)
        if command[0] == "pdftohtml":
            if command[1] == "-v":
                return SimpleNamespace(stdout="", stderr="pdftohtml version 26.01.0\n")
            return SimpleNamespace(stdout=pdf_xml, stderr="")
        if command[0] == "tesseract" and command[1] == "--version":
            return SimpleNamespace(stdout="tesseract 5.5.3\n", stderr="")
        if command[0] == "pdftoppm":
            prefix = Path(command[-1])
            if "-x" in command:
                if "-gray" in command:
                    stem = prefix.stem
                    prefix.with_suffix(".pgm").write_bytes(
                        _pgm_with_vertical_strokes((label_projection_counts or {}).get(stem, 0))
                    )
                else:
                    prefix.with_suffix(".png").write_bytes(b"region image")
                return SimpleNamespace(stdout="", stderr="")
            first_page = int(command[command.index("-f") + 1])
            last_page = int(command[command.index("-l") + 1])
            for page in range(first_page, last_page + 1):
                Path(f"{prefix}-{page}.png").write_bytes(b"test image")
            return SimpleNamespace(stdout="", stderr="")
        if command[0] == "tesseract":
            if "--psm" in command:
                psm = int(command[command.index("--psm") + 1])
                image_stem = Path(command[1]).stem
                if image_stem.startswith("region-"):
                    if command[-1] == "tsv":
                        text = (heading_tsv_outputs or {}).get((image_stem, psm))
                        if text is None:
                            text = (heading_tsv_outputs or {}).get(image_stem)
                        if text is None:
                            text = make_tsv((heading_ocr_outputs or {}).get(image_stem, ""))
                    else:
                        text = (heading_ocr_outputs or {}).get((image_stem, psm), "")
                    return SimpleNamespace(stdout=text, stderr="")
                if image_stem.startswith("label-"):
                    language = command[command.index("-l") + 1]
                    text = (label_ocr_outputs or {}).get(
                        (image_stem, language, psm),
                        (label_ocr_outputs or {}).get((image_stem, psm), ""),
                    )
                    if command[-1] == "makebox":
                        return SimpleNamespace(stdout=make_boxes(text), stderr="")
                    return SimpleNamespace(stdout=text, stderr="")
            page = Path(command[1]).stem.rsplit("-", 1)[1]
            if tsv_outputs is not None:
                return SimpleNamespace(stdout=tsv_outputs[page], stderr="")
            rows = {
                "1": [
                    (1, 1, 1, 1, 50, 100, 30, 20, 95, "Điều"),
                    (1, 1, 1, 2, 85, 100, 15, 20, 95, "1."),
                    (1, 1, 1, 3, 105, 100, 45, 20, 95, "Phạm"),
                    (1, 1, 1, 4, 155, 100, 20, 20, 95, "vi"),
                    (1, 1, 2, 1, 50, 130, 30, 20, 95, "Nội"),
                    (1, 1, 2, 2, 85, 130, 40, 20, 95, "dung"),
                    (1, 1, 2, 3, 130, 130, 35, 20, 95, "trang"),
                    (1, 1, 2, 4, 170, 130, 30, 20, 95, "một."),
                ],
                "2": [
                    (1, 1, 1, 1, 60, 110, 30, 20, 90, "Điều"),
                    (1, 1, 1, 2, 95, 110, 15, 20, 90, "2."),
                    (1, 1, 1, 3, 115, 110, 55, 20, 90, "Đối"),
                    (1, 1, 1, 4, 175, 110, 45, 20, 90, "tượng"),
                    (1, 1, 2, 1, 60, 140, 35, 20, 90, "Nội"),
                    (1, 1, 2, 2, 100, 140, 40, 20, 90, "dung"),
                    (1, 1, 2, 3, 145, 140, 35, 20, 90, "trang"),
                    (1, 1, 2, 4, 185, 140, 25, 20, 90, "hai."),
                ],
            }[page]
            header = "level\tpage_num\tblock_num\tpar_num\tline_num\tword_num\tleft\ttop\twidth\theight\tconf\ttext\n"
            body = "\n".join(
                f"5\t1\t{block}\t{paragraph}\t{line}\t{word}\t{left}\t{top}\t{width}\t{height}\t{confidence}\t{text}"
                for block, paragraph, line, word, left, top, width, height, confidence, text in rows
            )
            return SimpleNamespace(stdout=header + body + "\n", stderr="")
        raise AssertionError(f"Unexpected command: {command}")

    monkeypatch.setattr(source_text.subprocess, "run", fake_run)
    return pdf_path, commands


def test_tsv_quote_word_does_not_merge_later_ocr_rows_into_text(monkeypatch, tmp_path):
    header = (
        "level\tpage_num\tblock_num\tpar_num\tline_num\tword_num\tleft\ttop\twidth\t"
        "height\tconf\ttext\n"
    )
    tsv_outputs = {
        "1": header
        + "5\t1\t1\t1\t9\t1\t40\t100\t40\t20\t95\tCỔNG\n"
        + '5\t1\t1\t1\t9\t2\t85\t100\t10\t20\t95\t"\n'
        + "5\t1\t1\t1\t10\t1\t40\t130\t40\t20\t95\tở\n"
        + "5\t1\t1\t1\t12\t1\t40\t190\t45\t20\t95\tcuối\n",
        "2": header + "5\t1\t1\t1\t1\t1\t40\t100\t45\t20\t95\ttrang\n",
    }
    pdf_path, _commands = _mock_pdf_tools(monkeypatch, tmp_path, tsv_outputs=tsv_outputs)

    lines, _metadata = source_text.extract_pdf_lines(pdf_path)

    assert [(line["page"], line["line"], line["text"]) for line in lines] == [
        (1, 0, 'CỔNG "'),
        (1, 1, "ở"),
        (1, 2, "cuối"),
        (2, 0, "trang"),
    ]


def test_sparse_pdf_text_uses_ocr_with_stable_page_line_locators(monkeypatch, tmp_path):
    pdf_path, _commands = _mock_pdf_tools(monkeypatch, tmp_path)

    lines, metadata = source_text.extract_pdf_lines(pdf_path)

    assert [(line["page"], line["line"], line["text"]) for line in lines] == [
        (1, 0, "Điều 1. Phạm vi"),
        (1, 1, "Nội dung trang một."),
        (2, 0, "Điều 2. Đối tượng"),
        (2, 1, "Nội dung trang hai."),
    ]
    assert source_text.pdf_locator(lines[2]["page"], lines[2]["line"]) == "pdf.pages[2].lines[0]"
    assert metadata["extractor"] == "pdftohtml+tesseract"
    assert metadata["raw_artifact_sha256"]
    assert metadata["ocr"]["tesseract_version"] == "5.5.3"
    assert metadata["ocr"]["page_count"] == 2
    assert metadata["ocr"]["empty_pages"] == []
    assert metadata["ocr"]["pages"] == [
        {"page": 1, "line_count": 2, "mean_confidence": 95.0},
        {"page": 2, "line_count": 2, "mean_confidence": 90.0},
    ]
    assert metadata["ocr"]["cache_hit"] is False


def test_ocr_renders_long_pdf_in_bounded_page_batches(monkeypatch, tmp_path):
    page_count = 21
    pdf_xml = (
        "<pdf2xml>"
        + "".join(
            f'<page number="{page}"><text top="10" left="10" width="40" height="10">Ký bởi</text></page>'
            for page in range(1, page_count + 1)
        )
        + "</pdf2xml>"
    )
    header = (
        "level\tpage_num\tblock_num\tpar_num\tline_num\tword_num\tleft\ttop\t"
        "width\theight\tconf\ttext\n"
    )
    tsv_outputs = {
        str(page): header + "5\t1\t1\t1\t1\t1\t20\t20\t30\t18\t95\tTrang\n"
        for page in range(1, page_count + 1)
    }
    pdf_path, commands = _mock_pdf_tools(
        monkeypatch, tmp_path, pdf_xml=pdf_xml, tsv_outputs=tsv_outputs
    )

    lines, _metadata = source_text.extract_pdf_lines(pdf_path)

    render_ranges = [
        (
            int(command[command.index("-f") + 1]),
            int(command[command.index("-l") + 1]),
        )
        for command in commands
        if command[0] == "pdftoppm" and "-x" not in command
    ]
    assert render_ranges == [(1, 10), (11, 20), (21, 21)]
    assert {line["page"] for line in lines} == set(range(1, page_count + 1))


def test_garbled_vietnamese_native_text_uses_ocr_even_when_dense(monkeypatch, tmp_path):
    pdf_path, commands = _mock_pdf_tools(monkeypatch, tmp_path, pdf_xml=_GARBLED_NATIVE_PDF_XML)

    lines, metadata = source_text.extract_pdf_lines(pdf_path)

    assert metadata["extractor"] == "pdftohtml+tesseract"
    assert metadata["native_text_quality"]["status"] == "SUSPECT_ENCODING"
    assert metadata["native_text_quality"]["pages_checked"] == 2
    assert metadata["native_text_quality"]["suspicious_pages"] == [1, 2]
    assert lines[0]["text"].startswith("Điều 1.")
    assert any(command[0] == "tesseract" and command[1] != "--version" for command in commands)


def test_clean_dense_ascii_native_text_does_not_trigger_ocr(monkeypatch, tmp_path):
    pdf_path, commands = _mock_pdf_tools(monkeypatch, tmp_path, pdf_xml=_HEALTHY_NATIVE_PDF_XML)

    lines, metadata = source_text.extract_pdf_lines(pdf_path)

    assert metadata["extractor"] == "pdftohtml"
    assert metadata["native_text_quality"]["status"] == "NATIVE_TEXT"
    assert lines[0]["text"].startswith("This ordinary English paragraph")
    assert not any(command[0] == "tesseract" and command[1] != "--version" for command in commands)


def test_explicit_ocr_reads_image_overlays_even_with_healthy_native_text(monkeypatch, tmp_path):
    pdf_path, commands = _mock_pdf_tools(monkeypatch, tmp_path, pdf_xml=_HEALTHY_NATIVE_PDF_XML)

    lines, metadata = source_text.extract_pdf_lines(pdf_path, force_ocr=True)

    assert metadata["extractor"] == "pdftohtml+tesseract"
    assert metadata["native_text_quality"]["status"] == "NATIVE_TEXT"
    assert metadata["native_text_quality"]["fallback_reason"] == "FORCED_OCR"
    assert lines[0]["text"].startswith("Điều 1.")
    assert any(command[0] == "tesseract" and command[1] != "--version" for command in commands)


def test_heading_region_refinement_reuses_base_ocr_cache_and_has_own_version(monkeypatch, tmp_path):
    header = "level\tpage_num\tblock_num\tpar_num\tline_num\tword_num\tleft\ttop\twidth\theight\tconf\ttext\n"
    tsv_outputs = {
        "1": header
        + "5\t1\t1\t1\t1\t1\t40\t100\t10\t20\t95\tl\n"
        + "5\t1\t1\t1\t1\t2\t55\t100\t35\t20\t95\tĐiều\n"
        + "5\t1\t1\t1\t1\t3\t95\t100\t15\t20\t95\t3.\n"
        + "5\t1\t1\t1\t1\t4\t115\t100\t45\t20\t95\tPhạm\n"
        + "5\t1\t1\t1\t1\t5\t165\t100\t20\t20\t95\tvi\n"
        + "5\t1\t1\t1\t2\t1\t50\t150\t65\t20\t95\tChương\n"
        + "5\t1\t1\t1\t2\t2\t120\t150\t25\t20\t95\tVH\n",
        "2": header,
    }
    pdf_path, commands = _mock_pdf_tools(
        monkeypatch,
        tmp_path,
        tsv_outputs=tsv_outputs,
        heading_tsv_outputs={
            "region-1-0": header
            + "5\t1\t1\t1\t1\t1\t20\t20\t32\t18\t95\tĐiều\n"
            + "5\t1\t1\t1\t1\t2\t57\t20\t18\t18\t95\t3.\n"
            + "5\t1\t1\t1\t1\t3\t80\t20\t45\t18\t95\tPhạm\n"
            + "5\t1\t1\t1\t1\t4\t130\t20\t18\t18\t95\tvi\n",
            "region-1-1": header
            + "5\t1\t1\t1\t1\t1\t20\t20\t52\t18\t95\tChương\n"
            + "5\t1\t1\t1\t1\t2\t78\t20\t24\t18\t95\tVII\n",
        },
        label_ocr_outputs={
            ("label-1-1", 7): "VII",
            ("label-1-1", 13): "VII",
        },
    )

    first_lines, first = source_text.extract_pdf_lines(pdf_path)

    assert [line["text"] for line in first_lines] == ["Điều 3. Phạm vi", "Chương VII"]
    assert first["ocr"]["cache_hit"] is False
    assert first["ocr"]["heading_refinement"]["cache_hit"] is False
    assert first["ocr"]["heading_refinement"]["candidate_count"] == 2
    assert first["ocr"]["heading_refinement"]["applied_count"] == 2
    full_page_ocr_calls = sum(
        command[0] == "tesseract"
        and command[1] != "--version"
        and "--psm" in command
        and command[command.index("--psm") + 1] == "6"
        for command in commands
    )
    total_ocr_calls = sum(
        command[0] == "tesseract" and command[1] != "--version" for command in commands
    )
    assert full_page_ocr_calls == 2

    _, cached = source_text.extract_pdf_lines(pdf_path)

    assert cached["ocr"]["cache_hit"] is True
    assert cached["ocr"]["heading_refinement"]["cache_hit"] is True
    assert (
        sum(command[0] == "tesseract" and command[1] != "--version" for command in commands)
        == total_ocr_calls
    )

    first_refinement_key = first["ocr"]["heading_refinement"]["cache_key"]
    monkeypatch.setattr(
        source_text,
        "_OCR_HEADING_REFINEMENT_VERSION",
        source_text._OCR_HEADING_REFINEMENT_VERSION + 1,
    )
    _, versioned = source_text.extract_pdf_lines(pdf_path)

    assert versioned["ocr"]["cache_hit"] is True
    assert versioned["ocr"]["heading_refinement"]["cache_hit"] is False
    assert versioned["ocr"]["heading_refinement"]["cache_key"] != first_refinement_key
    assert (
        sum(
            command[0] == "tesseract"
            and command[1] != "--version"
            and "--psm" in command
            and command[command.index("--psm") + 1] == "6"
            for command in commands
        )
        == full_page_ocr_calls
    )


def test_heading_refinement_candidates_exclude_prose_and_ambiguous_references():
    chapter_labels = [
        "ÖChươnH =-",
        "Ộ ¬ ChươngVI -",
        "_ CHUONG II",
        "Chương VH",
        "Chuong WT -",
    ]
    article_labels = [
        "l Điều 3. Quy định về chứng từ kế toán",
        ": Điều 25. Trách nhiệm",
        "f Điều 10. Lập kế hoạch tổ chức các kỳ đánh giá",
    ]
    appendix_labels = ["Phụ lục H", "Phụ lục III", "Phụ lục 1", "Phụ luc IH"]
    roman_outline_labels = [
        "II. THỜI GIAN, DIA DIEM HOÀN THÀNH VIỆC GIÁM ĐỊNH",
        "II. Nghé...... -",
        "I1I. DANH MỤC MẪU BIỂU",
        "II. Thông tin bổ sung về hồ sơ",
        "II. ......",
    ]
    prose_references = [
        "2 Điều 8 của Thông tư này;",
        "tại Điều 3 Thông tư này",
        "| Điều 16 hoặc tại Khoản 2 Điều 18",
        "2 Chương XIV của Bộ luật Lao động.",
        "Chương VII của Bộ luật Lao động",
        "II | Phải thu tổ chức, cá nhân về số chi chế độ bảo hiểm",
        "B04/BCTC-QBH tại Phụ lục này, thực tế triển khai tại đơn vị",
        "1. Tổ chức đánh giá kỹ năng nghề; người đề nghị cấp thẻ đánh giá viên",
    ]

    assert [source_text._heading_candidate_kind(text) for text in chapter_labels] == [
        "chapter",
        "chapter",
        "chapter",
        "chapter",
        "chapter",
    ]
    assert [source_text._heading_candidate_kind(text) for text in article_labels] == [
        "article",
        "article",
        "article",
    ]
    assert [source_text._heading_candidate_kind(text) for text in appendix_labels] == [
        "appendix",
        "appendix",
        "appendix",
        "appendix",
    ]
    assert [source_text._heading_candidate_kind(text) for text in roman_outline_labels] == [
        "roman_outline",
        "roman_outline",
        "roman_outline",
        "roman_outline",
        "roman_outline",
    ]
    assert [source_text._heading_candidate_kind(text) for text in prose_references] == [
        None,
        None,
        None,
        None,
        None,
        None,
        None,
        None,
    ]


@pytest.mark.parametrize("psm7_state", ["empty", "cross_line_bbox"])
@pytest.mark.parametrize("original", ["- Chương I", "Chương ]", "Chuong WT -"])
@pytest.mark.parametrize("physical_strokes", [0, 1])
def test_chapter_refinement_retries_empty_psm7_and_requires_physical_label(
    monkeypatch, tmp_path, original, physical_strokes, psm7_state
):
    header = (
        "level\tpage_num\tblock_num\tpar_num\tline_num\tword_num\tleft\ttop\t"
        "width\theight\tconf\ttext\n"
    )
    base_tsv = header + (f"5\t1\t1\t1\t1\t1\t40\t100\t120\t20\t95\t{original}\n")
    retry_tsv = header + (
        "5\t1\t1\t1\t1\t1\t15\t15\t100\t40\t95\tChương\n5\t1\t1\t1\t1\t2\t130\t15\t20\t40\t95\tI\n"
    )
    pdf_path, commands = _mock_pdf_tools(
        monkeypatch,
        tmp_path,
        tsv_outputs={"1": base_tsv, "2": header},
        heading_tsv_outputs={
            ("region-1-0", 7): header
            if psm7_state == "empty"
            else retry_tsv.replace("\t40\t95\t", "\t90\t95\t"),
            ("region-1-0", 6): retry_tsv,
        },
        label_ocr_outputs={("label-1-0", 7): "I"},
        label_projection_counts={"label-1-0": physical_strokes},
    )

    lines, metadata = source_text.extract_pdf_lines(pdf_path)

    assert source_text._heading_candidate_kind(original) == "chapter"
    assert lines[0]["text"] == ("Chương I" if physical_strokes else original)
    update = metadata["ocr"]["heading_refinement"]["updates"][0]
    assert update["line_tsv_fallback"]["used"] is True
    assert update["isolated_label_crop"]["physical_projection"]["stroke_count"] == physical_strokes
    assert update["verified_label"] == ("I" if physical_strokes else None)
    assert not any(
        command[0] == "tesseract"
        and "--psm" in command
        and command[-1] != "tsv"
        and "label-" not in command[1]
        for command in commands
    )


def test_physical_projection_counts_vertical_i_strokes_and_ignores_bottom_marks():
    two = source_text._project_all_i_roman_label(_pgm_with_vertical_strokes(2))
    three = source_text._project_all_i_roman_label(_pgm_with_vertical_strokes(3))

    assert two["stroke_count"] == 2
    assert two["canonical_roman"] == "II"
    assert three["stroke_count"] == 3
    assert three["canonical_roman"] == "III"
    assert len(three["stroke_runs"]) == 3
    assert source_text._all_i_label_stroke_count("1") is None


def test_heading_region_updates_only_a_canonical_crop_label_with_source_text_support():
    assert (
        source_text._refined_heading_text(
            "chapter", "Ộ ¬ ChươngVI -", "Chương VII", verified_label="VII"
        )
        == "Chương VII"
    )
    assert source_text._refined_heading_text("chapter", "Chương VH", "Chương VIL") is None
    assert source_text._refined_heading_text("chapter", "Chương III", "Chương II") is None
    assert (
        source_text._refined_heading_text(
            "appendix", "Phụ lục H", "Phụ lục II", verified_label="II"
        )
        == "Phụ lục II"
    )
    assert source_text._refined_heading_text("appendix", "Phụ lục H", "Phụ lục H") is None

    original = "II. THỜI GIAN, DIA DIEM HOÀN THÀNH VIỆC GIÁM ĐỊNH"
    retry = "III. THỜI GIAN, DJA DIEM HOÀN THÀNH VIỆC GIÁM ĐỊNH"
    assert source_text._refined_heading_text(
        "roman_outline", original, retry, verified_label="III"
    ) == ("III. THỜI GIAN, DIA DIEM HOÀN THÀNH VIỆC GIÁM ĐỊNH")
    assert (
        source_text._refined_heading_text(
            "roman_outline",
            original,
            "III. ĐỊA ĐIỂM KHÁC, HOÀN THÀNH VIỆC GIÁM ĐỊNH",
            verified_label="III",
        )
        is None
    )
    assert (
        source_text._refined_heading_text(
            "roman_outline", "II. ......", "II.", verified_label="III"
        )
        == "III. ......"
    )
    assert (
        source_text._refined_heading_text(
            "roman_outline", "II. ......", "IMI......'),..", verified_label="III"
        )
        == "III. ......"
    )
    assert (
        source_text._refined_heading_text(
            "article",
            "f Điều 10. Lập kế hoạch tổ chức các kỳ đánh giá",
            "Điều 10. Lập kế hoạch tổ chức các kỳ đánh giá",
        )
        == "Điều 10. Lập kế hoạch tổ chức các kỳ đánh giá"
    )


def test_single_whole_line_roman_retry_cannot_override_without_label_consensus(
    monkeypatch, tmp_path
):
    header = (
        "level\tpage_num\tblock_num\tpar_num\tline_num\tword_num\tleft\ttop\t"
        "width\theight\tconf\ttext\n"
    )
    tsv_outputs = {
        "1": header
        + "5\t1\t1\t1\t1\t1\t40\t100\t30\t20\t95\tIII.\n"
        + "5\t1\t1\t1\t1\t2\t78\t100\t65\t20\t95\tHEADING\n"
        + "5\t1\t1\t1\t1\t3\t148\t100\t60\t20\t95\tTITLE\n",
        "2": header,
    }
    heading_tsv = header + (
        "5\t1\t1\t1\t1\t1\t20\t20\t22\t18\t95\tII.\n"
        "5\t1\t1\t1\t1\t2\t47\t20\t65\t18\t95\tHEADING\n"
        "5\t1\t1\t1\t1\t3\t117\t20\t60\t18\t95\tTITLE\n"
    )
    pdf_path, _commands = _mock_pdf_tools(
        monkeypatch,
        tmp_path,
        tsv_outputs=tsv_outputs,
        heading_tsv_outputs={"region-1-0": heading_tsv},
        label_ocr_outputs={
            ("label-1-0", 7): "II",
            ("label-1-0", 13): "III",
        },
    )

    lines, metadata = source_text.extract_pdf_lines(pdf_path)

    assert lines[0]["text"] == "III. HEADING TITLE"
    update = metadata["ocr"]["heading_refinement"]["updates"][0]
    assert update["retry_text"] == "II. HEADING TITLE"
    assert update["verified_label"] is None
    assert update["isolated_label_crop"]["consensus"] is None
    assert metadata["ocr"]["heading_refinement"]["applied_count"] == 0


def test_isolated_label_consensus_can_correct_only_a_roman_prefix(monkeypatch, tmp_path):
    header = (
        "level\tpage_num\tblock_num\tpar_num\tline_num\tword_num\tleft\ttop\t"
        "width\theight\tconf\ttext\n"
    )
    tsv_outputs = {
        "1": header
        + "5\t1\t1\t1\t1\t1\t40\t100\t22\t20\t95\tII.\n"
        + "5\t1\t1\t1\t1\t2\t68\t100\t65\t20\t95\tHEADING\n"
        + "5\t1\t1\t1\t1\t3\t138\t100\t50\t20\t95\tTITLE\n",
        "2": header,
    }
    heading_tsv = header + (
        "5\t1\t1\t1\t1\t1\t20\t20\t30\t18\t95\tIII.\n"
        "5\t1\t1\t1\t1\t2\t55\t30\t65\t18\t95\tHEADING\n"
        "5\t1\t1\t1\t1\t3\t125\t35\t50\t18\t95\tTITLE\n"
    )
    pdf_path, _commands = _mock_pdf_tools(
        monkeypatch,
        tmp_path,
        tsv_outputs=tsv_outputs,
        heading_tsv_outputs={"region-1-0": heading_tsv},
        label_ocr_outputs={("label-1-0", 7): "II"},
        label_projection_counts={"label-1-0": 3},
    )

    lines, metadata = source_text.extract_pdf_lines(pdf_path)

    assert lines[0]["text"] == "III. HEADING TITLE"
    update = metadata["ocr"]["heading_refinement"]["updates"][0]
    assert update["verified_label"] == "III"
    assert update["isolated_label_crop"]["word_consensus"] == "II"
    assert update["isolated_label_crop"]["whole_line_tsv_label"] == "III."
    assert update["isolated_label_crop"]["physical_projection"]["stroke_count"] == 3
    assert update["isolated_label_crop"]["verification_method"] == (
        "physical_roman_stroke_projection"
    )
    assert metadata["ocr"]["heading_refinement"]["applied_count"] == 1


def test_bad_psm7_label_bbox_falls_back_to_psm6_source_line_and_projection(monkeypatch, tmp_path):
    header = (
        "level\tpage_num\tblock_num\tpar_num\tline_num\tword_num\tleft\ttop\t"
        "width\theight\tconf\ttext\n"
    )
    base_tsv = header + (
        "5\t1\t1\t1\t1\t1\t40\t100\t30\t20\t95\tPhụ\n"
        "5\t1\t1\t1\t1\t2\t75\t100\t25\t20\t95\tlục\n"
        "5\t1\t1\t1\t1\t3\t105\t100\t20\t20\t95\tIH\n"
    )
    psm7_tsv = header + (
        "5\t1\t1\t1\t1\t1\t15\t22\t94\t52\t95\tPhụ\n"
        "5\t1\t1\t1\t1\t2\t128\t22\t71\t52\t95\tlục\n"
        "5\t1\t1\t1\t1\t3\t292\t88\t5\t5\t95\tHI\n"
    )
    psm6_tsv = header + (
        "5\t1\t1\t1\t1\t1\t15\t22\t94\t52\t95\tPhụ\n"
        "5\t1\t1\t1\t1\t2\t128\t22\t71\t52\t95\tlục\n"
        "5\t1\t1\t1\t1\t3\t216\t21\t66\t40\t95\tII\n"
        "5\t1\t1\t1\t2\t1\t20\t90\t70\t20\t95\tNEXTLINE\n"
    )
    pdf_path, _commands = _mock_pdf_tools(
        monkeypatch,
        tmp_path,
        tsv_outputs={"1": base_tsv, "2": header},
        heading_tsv_outputs={
            "region-1-0": psm7_tsv,
            ("region-1-0", 6): psm6_tsv,
        },
        label_ocr_outputs={("label-1-0", 7): "II"},
        label_projection_counts={"label-1-0": 3},
    )

    lines, metadata = source_text.extract_pdf_lines(pdf_path)

    update = metadata["ocr"]["heading_refinement"]["updates"][0]
    assert lines[0]["text"] == "Phụ lục III"
    assert update["line_tsv_psm"] == 6
    assert update["line_tsv_fallback"]["used"] is True
    assert update["line_tsv_fallback"]["selected_line_group"] == ["1", "1", "1"]
    assert [word["text"] for word in update["line_tsv_words"]] == ["Phụ", "lục", "II"]
    assert "NEXTLINE" not in update["retry_text"]
    assert update["isolated_label_crop"]["source_word"]["text"] == "II"
    assert update["isolated_label_crop"]["physical_projection"]["stroke_count"] == 3


@pytest.mark.parametrize(
    ("source_label", "tsv_label", "title"),
    [
        ("HI", "HI", "QUÁ TRÌNH THỰC HIỆN"),
        ("IH", "II", "BẢO ĐẢM AN TOÀN"),
    ],
)
def test_h_i_confusable_source_labels_require_and_follow_physical_projection(
    monkeypatch, tmp_path, source_label, tsv_label, title
):
    header = (
        "level\tpage_num\tblock_num\tpar_num\tline_num\tword_num\tleft\ttop\t"
        "width\theight\tconf\ttext\n"
    )
    source_words = [source_label + ".", *title.split()]
    source_rows = "".join(
        f"5\t1\t1\t1\t1\t{index}\t{40 + (index - 1) * 70}\t100\t60\t20\t95\t{word}\n"
        for index, word in enumerate(source_words, start=1)
    )
    heading_words = [tsv_label + ".", *title.split()]
    heading_rows = "".join(
        f"5\t1\t1\t1\t1\t{index}\t{20 + (index - 1) * 70}\t20\t60\t18\t95\t{word}\n"
        for index, word in enumerate(heading_words, start=1)
    )
    pdf_path, _commands = _mock_pdf_tools(
        monkeypatch,
        tmp_path,
        tsv_outputs={"1": header + source_rows, "2": header},
        heading_tsv_outputs={"region-1-0": header + heading_rows},
        label_ocr_outputs={("label-1-0", 7): "II"},
        label_projection_counts={"label-1-0": 3},
    )

    lines, metadata = source_text.extract_pdf_lines(pdf_path)

    update = metadata["ocr"]["heading_refinement"]["updates"][0]
    assert lines[0]["text"] == f"III. {title}"
    assert update["isolated_label_crop"]["source_line_label"] == source_label
    assert update["isolated_label_crop"]["whole_line_tsv_label"] == tsv_label + "."
    assert update["isolated_label_crop"]["word_consensus"] == "II"
    assert update["verified_label"] == "III"
    assert update["isolated_label_crop"]["physical_projection"]["stroke_count"] == 3


def test_placeholder_label_merged_with_dots_is_cropped_to_roman_prefix(monkeypatch, tmp_path):
    header = (
        "level\tpage_num\tblock_num\tpar_num\tline_num\tword_num\tleft\ttop\t"
        "width\theight\tconf\ttext\n"
    )
    source_tsv = header + (
        "5\t1\t1\t1\t1\t1\t40\t100\t22\t20\t95\tII.\n"
        "5\t1\t1\t1\t1\t2\t65\t100\t80\t20\t95\t......\n"
    )
    merged_placeholder = header + "5\t1\t1\t1\t1\t1\t20\t20\t212\t48\t95\tIMI......'),..\n"
    pdf_path, _commands = _mock_pdf_tools(
        monkeypatch,
        tmp_path,
        tsv_outputs={"1": source_tsv, "2": header},
        heading_tsv_outputs={"region-1-0": merged_placeholder},
        label_ocr_outputs={("label-1-0", 7): "II"},
        label_projection_counts={"label-1-0": 3},
    )

    lines, metadata = source_text.extract_pdf_lines(pdf_path)

    update = metadata["ocr"]["heading_refinement"]["updates"][0]
    crop = update["isolated_label_crop"]
    assert lines[0]["text"] == "III. ......"
    assert crop["whole_line_tsv_label"] == "IMI......'),.."
    assert crop["isolated_label_token"] == "IMI"
    assert crop["crop_word_width"] == round(48 * 2.2)
    assert crop["physical_projection"]["stroke_count"] == 3
    assert update["line_tsv_psm"] == 7


@pytest.mark.parametrize(
    ("source_label", "whole_line_label", "stroke_count", "expected_text", "allowed"),
    [
        ("1", "1", 1, "Phụ lục 1", False),
        ("1", "I", 1, "Phụ lục I", True),
        ("11", "11", 2, "Phụ lục 11", False),
        ("11", "II", 2, "Phụ lục II", True),
    ],
)
def test_arabic_one_needs_unwhitelisted_full_line_roman_confirmation(
    monkeypatch, tmp_path, source_label, whole_line_label, stroke_count, expected_text, allowed
):
    header = (
        "level\tpage_num\tblock_num\tpar_num\tline_num\tword_num\tleft\ttop\t"
        "width\theight\tconf\ttext\n"
    )
    base_tsv = header + (
        "5\t1\t1\t1\t1\t1\t40\t100\t30\t20\t95\tPhụ\n"
        "5\t1\t1\t1\t1\t2\t75\t100\t25\t20\t95\tlục\n"
        f"5\t1\t1\t1\t1\t3\t105\t100\t12\t20\t95\t{source_label}\n"
    )
    heading_tsv = header + (
        "5\t1\t1\t1\t1\t1\t15\t20\t50\t18\t95\tPhụ\n"
        "5\t1\t1\t1\t1\t2\t70\t20\t40\t18\t95\tlục\n"
        f"5\t1\t1\t1\t1\t3\t115\t20\t10\t18\t95\t{whole_line_label}\n"
    )
    pdf_path, _commands = _mock_pdf_tools(
        monkeypatch,
        tmp_path,
        tsv_outputs={"1": base_tsv, "2": header},
        heading_tsv_outputs={"region-1-0": heading_tsv},
        label_ocr_outputs={("label-1-0", 7): "I"},
        label_projection_counts={"label-1-0": stroke_count},
    )

    lines, metadata = source_text.extract_pdf_lines(pdf_path)

    update = metadata["ocr"]["heading_refinement"]["updates"][0]
    crop = update["isolated_label_crop"]
    assert lines[0]["text"] == expected_text
    assert crop["physical_projection"]["canonical_roman"] == "I" * stroke_count
    assert crop["arabic_digit_gate"]["allowed"] is allowed
    if not allowed:
        assert update["verified_label"] is None
        assert (
            update["label_reading_reason"] == "arabic_digits_require_unwhitelisted_full_line_roman"
        )


def test_placeholder_with_ocr_footnote_punctuation_can_recover_physical_roman_label():
    original = 'II. ...")...'
    assert source_text._heading_candidate_kind(original) == "roman_outline"
    assert (
        source_text._refined_heading_text(
            "roman_outline", original, 'III....")...', verified_label="III"
        )
        == 'III. ...")...'
    )


def test_placeholder_roman_glyphs_use_physical_read_when_tsv_calls_them_ul(monkeypatch, tmp_path):
    header = "level\tpage_num\tblock_num\tpar_num\tline_num\tword_num\tleft\ttop\twidth\theight\tconf\ttext\n"
    original = header + (
        "5\t1\t1\t1\t1\t1\t40\t100\t22\t20\t95\tII.\n"
        '5\t1\t1\t1\t1\t2\t65\t100\t80\t20\t95\t...")...\n'
    )
    retry = header + (
        "5\t1\t1\t1\t1\t1\t15\t29\t66\t35\t45\tUL.\n5\t1\t1\t1\t1\t2\t99\t15\t128\t49\t61\t......\n"
    )
    pdf, _ = _mock_pdf_tools(
        monkeypatch,
        tmp_path,
        tsv_outputs={"1": original, "2": header},
        heading_tsv_outputs={"region-1-0": retry},
        label_ocr_outputs={("label-1-0", 7): "II"},
        label_projection_counts={"label-1-0": 3},
    )
    lines, metadata = source_text.extract_pdf_lines(pdf)
    assert lines[0]["text"] == 'III. ...")...'
    update = metadata["ocr"]["heading_refinement"]["updates"][0]
    assert update["isolated_label_crop"]["physical_projection"]["stroke_count"] == 3


def test_ocr_cache_uses_pdf_checksum_and_extraction_version(monkeypatch, tmp_path):
    pdf_path, commands = _mock_pdf_tools(monkeypatch, tmp_path)

    source_text.extract_pdf_lines(pdf_path)

    def ocr_call_count():
        return sum(command[0] == "tesseract" and command[1] != "--version" for command in commands)

    first_ocr_calls = ocr_call_count()
    _, cached = source_text.extract_pdf_lines(pdf_path)

    assert cached["ocr"]["cache_hit"] is True
    assert ocr_call_count() == first_ocr_calls

    pdf_path.write_bytes(b"%PDF-changed-source")
    _, changed_source = source_text.extract_pdf_lines(pdf_path)
    assert changed_source["ocr"]["cache_hit"] is False
    assert ocr_call_count() > first_ocr_calls

    monkeypatch.setattr(source_text, "_OCR_CACHE_VERSION", 3, raising=False)
    _, changed_config = source_text.extract_pdf_lines(pdf_path)
    assert changed_config["ocr"]["cache_hit"] is False


@pytest.mark.parametrize(
    ("natural_label", "isolated_label"), [("VII", "V"), ("V", "M"), ("Ht", "L")]
)
def test_mixed_roman_consensus_must_agree_with_unwhitelisted_line(
    monkeypatch, tmp_path, natural_label, isolated_label
):
    header = "level\tpage_num\tblock_num\tpar_num\tline_num\tword_num\tleft\ttop\twidth\theight\tconf\ttext\n"
    base = header + "5\t1\t1\t1\t1\t1\t40\t100\t120\t20\t95\tChương VH\n"
    pdf, _commands = _mock_pdf_tools(
        monkeypatch,
        tmp_path,
        tsv_outputs={"1": base, "2": header},
        heading_ocr_outputs={"region-1-0": f"Chương {natural_label}"},
        label_ocr_outputs={("label-1-0", 7): isolated_label},
    )
    lines, metadata = source_text.extract_pdf_lines(pdf)
    update = metadata["ocr"]["heading_refinement"]["updates"][0]
    assert lines[0]["text"] == "Chương VH"
    assert update["isolated_label_crop"]["word_consensus"] == isolated_label
    assert update["verified_label"] is None
