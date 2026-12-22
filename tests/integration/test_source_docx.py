"""Fixture DOCX chỉ kiểm phần mềm; không thêm câu hỏi benchmark."""

import copy
import zipfile
from xml.sax.saxutils import escape

import pytest

from labor_law_rag.evaluation.cohort_sources import canonical, digest, strict_json
from labor_law_rag.evaluation.source_docx import load_docx_source
from labor_law_rag.evaluation.source_gold import build_source_gold, verify_source_gold
from labor_law_rag.evaluation.source_gold_author import _bank
from tests.integration.test_source_gold import _fixture


def _word(tmp_path, *, extra=""):
    paragraphs = [
        "QUY ĐỊNH",
        "(Kèm theo Quyết định số 6696/QĐ-TLĐ ngày 16 tháng 01 năm 2023)",
        "Điều 4. Kinh phí hỗ trợ",
        "Một điều kiện áp dụng phải được giữ.",
        "Hai kết quả khác nhau tùy tình tiết.",
    ]
    xml = (
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body>'
        + "".join("<w:p><w:r><w:t>" + escape(p) + "</w:t></w:r></w:p>" for p in paragraphs)
        + extra
        + "</w:body></w:document>"
    )
    path = tmp_path / "data/raw/expand/source.docx"
    path.parent.mkdir(parents=True)
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("word/document.xml", xml)
    return {
        "path": str(path.relative_to(tmp_path)),
        "sha256": digest(path.read_bytes()),
        "revision": digest(path.read_bytes()),
        "source_url": "https://ldld.example.gov.vn/source.docx",
        "checked_at": "2026-10-19T00:00:00+00:00",
        "locator": "word/document.xml",
        "source_format": "PRIMARY_DOCX_ATTACHMENT",
        "document_structure": "ATTACHED_REGULATION",
        "document_number": "6696/QĐ-TLĐ",
        "main_body_paragraphs": {"start": 0, "end": 4},
        "title_anchor": {"paragraph": 0, "quote": paragraphs[0]},
        "identity_anchor": {"paragraph": 1, "quote": paragraphs[1]},
    }


def test_docx_freeze_author_and_transport_preserve_attachment_identity(tmp_path, monkeypatch):
    from scripts.kaggle import kaggle_evaluation

    dataset, pack_path, pack = _fixture(tmp_path)
    spec = _word(tmp_path)
    source = load_docx_source(spec, tmp_path)
    assert source["headings"] == [] and source["attachment_headings"][0][0] == "4"
    sources, clauses, gaps = _bank({"sources": {"s": spec}}, tmp_path)
    assert clauses and sources == {"s": spec} and not gaps
    assert all(c["article_key"] is None for c in clauses.values())
    pack["sources"] = {"s": spec}
    for c in pack["clauses"].values():
        c["article_key"] = None
    pack_path.write_bytes(canonical(pack))
    output = tmp_path / "gold"
    manifest = build_source_gold(dataset, pack_path, tmp_path, output)
    assert manifest["counts"]["queries"] == 1
    assert "evaluation/source_docx.py" in manifest["dependency_code_sha256"]
    assert verify_source_gold(output, dataset, tmp_path)["valid"] is True
    grounded = strict_json((output / "clauses.json").read_bytes())
    assert all(
        c["document_number"] == "6696/QĐ-TLĐ" and c["article_key"] is None
        for c in grounded.values()
    )
    monkeypatch.setattr(kaggle_evaluation, "ROOT", tmp_path)
    files = {}
    assert kaggle_evaluation._package_primary_source(files, spec) == spec["path"]
    assert digest(files[spec["path"]]) == spec["sha256"]
    assert len(files) == 1


@pytest.mark.parametrize(
    "mutation",
    ["checksum", "identity", "title", "locator", "bounds", "parent_article", "header_span"],
)
def test_docx_rejects_unbound_or_parent_article_evidence(tmp_path, mutation):
    dataset, pack_path, pack = _fixture(tmp_path)
    spec = _word(tmp_path)
    pack["sources"] = {"s": spec}
    for c in pack["clauses"].values():
        c["article_key"] = None
    if mutation == "checksum":
        spec["sha256"] = "0" * 64
    elif mutation == "identity":
        spec["document_number"] = "9999/QĐ-TLĐ"
    elif mutation == "title":
        spec["title_anchor"]["quote"] = "QUYẾT ĐỊNH"
    elif mutation == "locator":
        spec["locator"] = "word/header1.xml"
    elif mutation == "bounds":
        spec["main_body_paragraphs"]["end"] = 100
    elif mutation == "parent_article":
        pack["clauses"]["a"]["article_key"] = "6696/QĐ-TLĐ::article:4"
    else:
        pack["clauses"]["a"]["text"] = spec["identity_anchor"]["quote"]
    pack_path.write_bytes(canonical(pack))
    with pytest.raises((ValueError, TypeError)):
        build_source_gold(dataset, pack_path, tmp_path, tmp_path / "gold")
    assert not (tmp_path / "gold").exists()


@pytest.mark.parametrize("tag", ["del", "ins", "instrText", "altChunk", "txbxContent"])
def test_docx_rejects_changes_fields_and_external_content(tmp_path, tag):
    spec = _word(tmp_path, extra="<w:" + tag + "/>")
    with pytest.raises(ValueError, match="XML tĩnh"):
        load_docx_source(spec, tmp_path)


def test_docx_does_not_accept_changed_paragraph_as_anchor(tmp_path):
    spec = _word(tmp_path)
    changed = copy.deepcopy(spec)
    changed["identity_anchor"]["paragraph"] = 2
    with pytest.raises(ValueError, match="Anchor"):
        load_docx_source(changed, tmp_path)


def test_docx_keeps_indented_article_heading_and_native_tabs(tmp_path):
    spec = _word(tmp_path)
    path = tmp_path / spec["path"]
    with zipfile.ZipFile(path) as archive:
        xml = archive.read("word/document.xml")
    xml = xml.replace("<w:t>Điều".encode(), "<w:tab/><w:t>Điều".encode())
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("word/document.xml", xml)
    spec["sha256"] = spec["revision"] = digest(path.read_bytes())
    source = load_docx_source(spec, tmp_path)
    assert source["attachment_headings"][0][0] == "4"
    assert source["text"][source["header_end"] :].startswith("\tĐiều 4.")
