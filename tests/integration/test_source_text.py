import hashlib
from types import SimpleNamespace

import pytest

from labor_law_rag.parsing.source_text import extract_pdf_lines, resolve_source_locator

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
