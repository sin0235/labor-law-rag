import hashlib
from types import SimpleNamespace

import pytest

from labor_law_rag.parsing.source_text import (
    _parse_pdf_xml,
    extract_pdf_lines,
    resolve_source_locator,
)

_PDF_XML = """<?xml version="1.0" encoding="UTF-8"?>
<pdf2xml>
  <page number="3" position="absolute" top="0" left="0" height="842" width="595">
    <fontspec id="0" size="14" family="Times" color="#000000" />
    <text top="100" left="80" width="20" height="14" font="0"><b>Điều 1. </b></text>
    <text top="100" left="100" width="100" height="14" font="0"><b>Phạm vi</b></text>
    <text top="130" left="80" width="20" height="14" font="0">Điều 47 Luật Việc làm</text>
  </page>
</pdf2xml>
"""


@pytest.mark.parametrize(("left", "expected"), [(30, "khôngđược"), (35, "không được")])
def test_pdf_fragment_spacing_uses_geometry(left, expected):
    xml = (
        '<pdf2xml><page number="1">'
        '<text top="10" left="10" width="20" height="12">không</text>'
        f'<text top="10" left="{left}" width="20" height="12">được</text>'
        "</page></pdf2xml>"
    )
    assert _parse_pdf_xml(xml)[0]["text"] == expected


def test_pdf_bold_article_label_survives_long_plain_title():
    from labor_law_rag.parsing.structure import _pdf_heading_kinds

    xml = (
        '<pdf2xml><page number="1">'
        '<text top="10" left="10" width="200" height="12">'
        "<b>Điều 1. </b>Tiêu đề dài không được in đậm trong toàn bộ phần còn lại"
        "</text></page></pdf2xml>"
    )
    assert _pdf_heading_kinds(_parse_pdf_xml(xml)) == ["ARTICLE"]


def test_pdf_fragment_spacing_does_not_split_clause_label():
    xml = (
        '<pdf2xml><page number="1">'
        '<text top="10" left="10" width="5" height="12">1</text>'
        '<text top="10" left="20" width="80" height="12">. Nội dung khoản</text>'
        "</page></pdf2xml>"
    )
    assert _parse_pdf_xml(xml)[0]["text"] == "1. Nội dung khoản"


def test_extract_pdf_lines_keeps_page_line_and_bold_metadata(tmp_path, monkeypatch):
    raw_path = tmp_path / "source.pdf"
    raw_path.write_bytes(b"%PDF-test")

    def fake_run(command, **_kwargs):
        if command[-1] == "-v":
            return SimpleNamespace(stdout="", stderr="pdftohtml version 26.01.0\n")
        return SimpleNamespace(stdout=_PDF_XML, stderr="")

    monkeypatch.setattr("labor_law_rag.parsing.source_text.subprocess.run", fake_run)

    lines, metadata = extract_pdf_lines(
        raw_path, expected_sha256=hashlib.sha256(raw_path.read_bytes()).hexdigest()
    )

    assert lines[0]["page"] == 3
    assert lines[0]["line"] == 0
    assert lines[0]["text"] == "Điều 1. Phạm vi"
    assert lines[0]["bold_ratio"] == 1.0
    assert lines[1]["text"] == "Điều 47 Luật Việc làm"
    assert lines[1]["bold_ratio"] == 0.0
    assert metadata["extractor_version"] == "26.01.0"
    assert metadata["raw_artifact_sha256"] == hashlib.sha256(raw_path.read_bytes()).hexdigest()


def test_resolve_source_locator_returns_exact_pdf_line(tmp_path, monkeypatch):
    raw_path = tmp_path / "source.pdf"
    raw_path.write_bytes(b"%PDF-test")

    def fake_run(command, **_kwargs):
        if command[-1] == "-v":
            return SimpleNamespace(stdout="", stderr="pdftohtml version 26.01.0\n")
        return SimpleNamespace(stdout=_PDF_XML, stderr="")

    monkeypatch.setattr("labor_law_rag.parsing.source_text.subprocess.run", fake_run)

    assert resolve_source_locator(raw_path, "pdf.pages[3].lines[1]") == "Điều 47 Luật Việc làm"

    with pytest.raises(ValueError, match="PDF locator"):
        resolve_source_locator(raw_path, "pdf.pages[3].blocks[1]")
