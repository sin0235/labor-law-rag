"""Kiểm tra bản đọc nguồn, ràng buộc văn bản và loại bỏ HTML có thể thực thi."""

import hashlib
import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from bs4 import BeautifulSoup
from fastapi.testclient import TestClient

from labor_law_rag.api.catalog import CorpusBrowser
from labor_law_rag.api.server import create_app
from labor_law_rag.api.source_document import read_source, sanitize_source, source_page


def source_fixture(tmp_path):
    from tests.integration.test_corpus_browser import make_pointer

    pointer = make_pointer(tmp_path)
    config = json.loads(pointer.read_text())
    corpus = Path(config["corpus_dir"])
    content = '<p align="center"><b>BỘ LUẬT LAO ĐỘNG</b></p><p>Điều 1. Nội dung</p><p>1. Khoản một.</p><table><tr><td>A</td><td>B</td></tr></table>'
    payload = json.dumps(
        {"data": {"id": "139264", "documentContent": {"content": content}}}
    ).encode()
    path = tmp_path / "data/raw/vbpl/source.json"
    path.parent.mkdir(parents=True)
    path.write_bytes(payload)
    record = {
        "artifact_id": "a1",
        "external_id": "139264",
        "raw_artifact_verified": True,
        "storage_path": str(path.relative_to(tmp_path)),
        "raw_artifact_byte_size": len(payload),
        "raw_artifact_sha256": hashlib.sha256(payload).hexdigest(),
        "raw_content_sha256": hashlib.sha256(content.encode()).hexdigest(),
    }
    identities = corpus / "identity/documents.jsonl"
    rows = [json.loads(line) for line in identities.read_text().splitlines()]
    rows[0].update(has_embedded_fulltext=True, content_identity_proof={"source_records": [record]})
    data = "".join(json.dumps(row) + "\n" for row in rows).encode()
    identities.write_bytes(data)
    manifest_path = corpus / "manifest.json"
    manifest = json.loads(manifest_path.read_text())
    manifest["files"]["identity/documents.jsonl"]["sha256"] = hashlib.sha256(data).hexdigest()
    manifest_path.write_text(json.dumps(manifest))
    config["corpus_manifest_sha256"] = hashlib.sha256(manifest_path.read_bytes()).hexdigest()
    pointer.write_text(json.dumps(config))
    browser = CorpusBrowser.from_pointer(pointer)
    browser._root = tmp_path
    return browser, path, record


def test_source_reader_preserves_structure_and_rejects_active_html():
    content = '<p style="text-align:center;position:fixed" onclick="bad()"><b>Điều 1</b><br>Văn bản</p><table><tr><td rowspan="2">Điểm a</td></tr></table><a href="javascript:bad()">Chữ liên kết</a><script>bad()</script><svg onload="bad()"></svg><img src="https://tracker.example">'
    soup = BeautifulSoup(sanitize_source(content), "html.parser")
    assert soup.p is not None and soup.p["class"] == ["source-align-center"]
    assert soup.b is not None and soup.b.get_text() == "Điều 1"
    assert soup.td is not None and soup.td["rowspan"] == "2"
    assert "Chữ liên kết" in soup.get_text()
    assert not soup.find(["script", "svg", "img", "a"])
    assert all(set(node.attrs) <= {"class", "rowspan", "colspan"} for node in soup.find_all(True))


def test_source_route_is_a_readable_page_with_csp_and_correct_binding(tmp_path):
    browser, _, _ = source_fixture(tmp_path)
    reader = browser.document("d1")["document"]["source_reader_url"]
    assert reader == "/documents/d1/source?artifact=a1"
    assert browser.provision("p1")["versions"][0]["source_reader_url"] == reader
    client = TestClient(create_app(SimpleNamespace(), "frontend", catalog=browser))
    result = client.get(reader)
    assert result.status_code == 200
    assert result.headers["content-type"].startswith("text/html")
    assert "default-src 'none'" in result.headers["content-security-policy"]
    assert "BỘ LUẬT LAO ĐỘNG" in result.text and "1. Khoản một." in result.text
    assert "chưa được xác minh thống nhất" in result.text
    assert "<table>" in result.text
    assert client.get("/documents/d2/source?artifact=a1").status_code == 404
    assert client.get("/documents/d1/source?artifact=../../secret").status_code == 404


def test_source_reader_rejects_modified_artifact(tmp_path):
    browser, path, _ = source_fixture(tmp_path)
    path.write_bytes(path.read_bytes() + b" ")
    with pytest.raises(ValueError, match="không khớp"):
        browser.source_document("d1", "a1")


def test_source_reader_rejects_path_outside_raw(tmp_path):
    _, _, record = source_fixture(tmp_path)
    record["storage_path"] = "../private.json"
    with pytest.raises(ValueError, match="ngoài vùng"):
        read_source(tmp_path, record)


def test_source_page_escapes_metadata():
    result = source_page(
        {
            "document_id": "d1",
            "document_number": "<script>x</script>",
            "title": '<img src=x onerror="bad()">',
        },
        "<p>Chữ</p>",
    )
    assert "<script>" not in result and "<img " not in result
    assert "&lt;img" in result


def test_source_page_preserves_content_identity_conflicts():
    document = {
        "document_id": "d1",
        "document_number": "01",
        "title": "Văn bản",
        "identity_status": "UNIQUE_NUMBER",
        "aliases": [{"content_identity_status": "CONFLICT"}],
    }
    assert "chưa được xác minh thống nhất" in source_page(document, "<p>Nội dung</p>")
    document["aliases"] = [{"content_identity_status": "SINGLE_SOURCE_CONTENT"}]
    assert "chưa được xác minh thống nhất" not in source_page(document, "<p>Nội dung</p>")
