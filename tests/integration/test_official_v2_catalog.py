"""Kiểm thử nâng cao cho OfficialV2Catalog: lọc hiệu lực/ngành/lĩnh vực, tìm Điều luật, cảnh báo và Điều tương đương."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from urllib.parse import urlencode

import pytest

from labor_law_rag.api.official_v2_catalog import OfficialV2Catalog
from labor_law_rag.api.server import create_app


def _asgi_get_json(app, path: str, params: dict[str, str] | None = None) -> tuple[int, dict]:
    """Gọi thẳng ứng dụng ASGI FastAPI không cần phụ thuộc httpx/TestClient."""
    qs = urlencode(params or {}).encode("utf-8")
    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "GET",
        "scheme": "http",
        "path": path,
        "raw_path": path.encode("utf-8"),
        "query_string": qs,
        "headers": [(b"host", b"testserver"), (b"accept", b"application/json")],
        "client": ("127.0.0.1", 12345),
        "server": ("testserver", 80),
    }
    status_code = 0
    chunks: list[bytes] = []

    async def receive() -> dict:
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message: dict) -> None:
        nonlocal status_code
        if message["type"] == "http.response.start":
            status_code = int(message["status"])
        elif message["type"] == "http.response.body":
            chunks.append(message.get("body", b""))

    asyncio.run(app(scope, receive, send))
    raw = b"".join(chunks).decode("utf-8")
    return status_code, json.loads(raw) if raw else {}


def _write_jsonl(path: Path, rows: list[dict]) -> None:
    path.write_text(
        "\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n",
        encoding="utf-8",
    )


def _make_mini_corpus(tmp_path: Path) -> Path:
    corpus = tmp_path / "r9_mini"
    corpus.mkdir()
    (corpus / "scope_s3.json").write_text(
        json.dumps(
            {
                "rule": "S4",
                "docs": ["doc_old", "doc_new", "doc_future"],
                "tiers": {"doc_old": "domain", "doc_new": "cited", "doc_future": "domain"},
            }
        ),
        encoding="utf-8",
    )
    _write_jsonl(
        corpus / "documents.jsonl",
        [
            {
                "id": "doc_old",
                "number": "10/2012/QH13",
                "title": "Bộ luật Lao động 2012",
                "doc_type": "Luật",
                "agency": "Quốc hội",
                "issue_date": "2012-06-18",
                "valid_from": "2013-05-01",
                "valid_to": "2020-12-31",
                "eff_status": "HHL",
                "end_known": True,
                "majors": ["Lao động - Thương binh và Xã hội"],
                "fields": ["Lao động, tiền lương, tiền công"],
                "has_content": True,
            },
            {
                "id": "doc_new",
                "number": "45/2019/QH14",
                "title": "Bộ luật Lao động 2019",
                "doc_type": "Luật",
                "agency": "Quốc hội",
                "issue_date": "2019-11-20",
                "valid_from": "2021-01-01",
                "valid_to": None,
                "eff_status": "HHL1P",
                "end_known": True,
                "majors": ["Lao động - Thương binh và Xã hội"],
                "fields": ["Lao động, tiền lương, tiền công"],
                "has_content": True,
            },
            {
                "id": "doc_future",
                "number": "99/2026/TT-BTC",
                "title": "Thông tư hướng dẫn tài chính lao động",
                "doc_type": "Thông tư",
                "agency": "Bộ Tài chính",
                "issue_date": "2026-10-01",
                "valid_from": "2027-01-01",
                "valid_to": None,
                "eff_status": "CCHL",
                "end_known": True,
                "majors": ["Tài chính"],
                "fields": ["Quản lý ngân sách"],
                "has_content": True,
            },
        ],
    )
    _write_jsonl(
        corpus / "provisions.jsonl",
        [
            {
                "kind": "article",
                "provision_id": "doc_old:article:111",
                "doc_id": "doc_old",
                "doc_number": "10/2012/QH13",
                "label": "111",
                "heading": "Nghỉ hằng năm cũ",
                "chapter": {"label": "VII", "title": "Thời giờ làm việc"},
                "section": None,
                "text": "Điều 111. Người lao động có đủ 12 tháng làm việc thì được nghỉ hằng năm hưởng nguyên lương.",
            },
            {
                "kind": "article",
                "provision_id": "doc_new:article:113",
                "doc_id": "doc_new",
                "doc_number": "45/2019/QH14",
                "label": "113",
                "heading": "Nghỉ hằng năm",
                "chapter": {"label": "VII", "title": "Thời giờ làm việc, thời giờ nghỉ ngơi"},
                "section": None,
                "text": "Điều 113. Người lao động làm việc đủ 12 tháng cho một người sử dụng lao động thì được nghỉ hằng năm hưởng nguyên lương.",
            },
            {
                "kind": "article",
                "provision_id": "doc_new:article:169",
                "doc_id": "doc_new",
                "doc_number": "45/2019/QH14",
                "label": "169",
                "heading": "Tuổi nghỉ hưu",
                "chapter": {"label": "XI", "title": "Quy định riêng"},
                "section": None,
                "text": "Điều 169. Tuổi nghỉ hưu của người lao động trong điều kiện lao động bình thường được điều chỉnh theo lộ trình.",
            },
            {
                "kind": "article",
                "provision_id": "doc_future:article:1",
                "doc_id": "doc_future",
                "doc_number": "99/2026/TT-BTC",
                "label": "1",
                "heading": "Phạm vi điều chỉnh tài chính",
                "chapter": None,
                "section": None,
                "text": "Điều 1. Quy định về chế độ tài chính và quản lý ngân sách lao động.",
            },
        ],
    )
    _write_jsonl(
        corpus / "provision_expiry_flags.jsonl",
        [
            {
                "doc_id": "doc_new",
                "article_label": "169",
                "state_code": "HHL1P3",
                "text": "Điều 169 khoản 2 hết hiệu lực một phần",
                "source_document": None,
            }
        ],
    )
    _write_jsonl(
        corpus / "article_equiv.jsonl",
        [{"a": "doc_old:111", "b": "doc_new:113"}],
    )
    _write_jsonl(corpus / "article_edges.jsonl", [])
    _write_jsonl(corpus / "relations.jsonl", [])
    _write_jsonl(corpus / "relations_official.jsonl", [])
    _write_jsonl(
        corpus / "near_duplicates.jsonl",
        [
            {"unit_id": "doc_old:article:111#0", "group": 42},
            {"unit_id": "doc_new:article:113#0", "group": 42},
        ],
    )
    return corpus


def test_official_v2_catalog_filters_status_major_field_and_as_of(tmp_path: Path) -> None:
    corpus = _make_mini_corpus(tmp_path)
    cat = OfficialV2Catalog.from_corpus_dir(
        corpus, db_path=tmp_path / "cat.sqlite3", scope="s3", snapshot_cutoff="2026-11-18"
    )
    try:
        full = cat.catalog()
        assert full["total"] == 3
        assert {s["value"] for s in full["facets"]["statuses"]} == {"HHL", "HHL1P", "CCHL"}
        assert "Tài chính" in full["facets"]["majors"]
        assert "Quản lý ngân sách" in full["facets"]["fields"]

        only_active = cat.catalog(status="ACTIVE")
        assert [d["document_id"] for d in only_active["documents"]] == ["doc_new"]

        by_major = cat.catalog(major="Tài chính")
        assert [d["document_id"] for d in by_major["documents"]] == ["doc_future"]

        by_field = cat.catalog(field="Lao động, tiền lương, tiền công")
        assert {d["document_id"] for d in by_field["documents"]} == {"doc_old", "doc_new"}

        as_of_2018 = cat.catalog(as_of="2018-06-01")
        assert [d["document_id"] for d in as_of_2018["documents"]] == ["doc_old"]

        as_of_2025 = cat.catalog(as_of="2025-06-01")
        assert [d["document_id"] for d in as_of_2025["documents"]] == ["doc_new"]

        with pytest.raises(ValueError, match="YYYY-MM-DD"):
            cat.catalog(as_of="2025/01/01")
    finally:
        cat.close()


def test_official_v2_catalog_provision_search_dedup_expiry_and_equivalents(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("LEXI_DISABLE_VBPL_LIVE_FETCH", "1")
    corpus = _make_mini_corpus(tmp_path)
    cat = OfficialV2Catalog.from_corpus_dir(
        corpus, db_path=tmp_path / "cat.sqlite3", scope="s3", snapshot_cutoff="2026-11-18"
    )
    try:
        # Khử trùng lặp giữ bản còn hiệu lực (doc_new:article:113) thay vì trả cả 2 bản trùng nhóm 42
        dedup_res = cat.search_provisions_catalog(q="nghỉ hằng năm", dedup=True)
        assert dedup_res["total"] == 1
        hit = dedup_res["items"][0]
        assert hit["provision_id"] == "doc_new:article:113"
        assert "[[H]]" in hit["snippet"]
        assert hit["document_url"] == "/documents/doc_new?provision=doc_new%3Aarticle%3A113"

        raw_res = cat.search_provisions_catalog(q="nghỉ hằng năm", dedup=False)
        assert raw_res["total"] == 2

        # Cảnh báo hiệu lực từng Điều & gợi ý Điều tương đương còn hiệu lực
        doc_new = cat.document("doc_new")
        assert doc_new["expired_provision_count"] == 1
        prov_169 = next(
            p for p in doc_new["provisions"] if p["provision_id"] == "doc_new:article:169"
        )
        assert prov_169["expiry_state"] == "HHL1P3"
        assert prov_169["expiry_label"] == "Hết hiệu lực một phần"

        doc_old = cat.document("doc_old")
        assert len(doc_old["active_equivalents"]) == 1
        assert doc_old["active_equivalents"][0]["target_provision_id"] == "doc_new:article:113"
        assert doc_old["active_replacement_docs"][0]["document_id"] == "doc_new"
        prov_111 = next(
            p for p in doc_old["provisions"] if p["provision_id"] == "doc_old:article:111"
        )
        assert prov_111["active_equivalent"]["target_document_number"] == "45/2019/QH14"

        # Kiểm tra route FastAPI không bị /api/provisions/{provision_id} nuốt mất /api/provisions/search
        frontend = tmp_path / "frontend"
        (frontend / "static").mkdir(parents=True)
        (frontend / "index.html").write_text("home", encoding="utf-8")
        (frontend / "document.html").write_text("doc", encoding="utf-8")
        app = create_app(cat, frontend, catalog=cat)

        status_code, body = _asgi_get_json(
            app, "/api/provisions/search", {"q": "tuổi nghỉ hưu", "status": "HHL1P"}
        )
        assert status_code == 200
        assert body["total"] == 1
        assert body["items"][0]["provision_id"] == "doc_new:article:169"
        assert body["items"][0]["expiry_label"] == "Hết hiệu lực một phần"

        cat_code, cat_body = _asgi_get_json(
            app,
            "/api/catalog",
            {"as_of": "2025-06-01", "major": "Lao động - Thương binh và Xã hội"},
        )
        assert cat_code == 200
        assert [d["document_id"] for d in cat_body["documents"]] == ["doc_new"]

        desc_code, desc_body = _asgi_get_json(
            app,
            "/api/documents/describe",
            {"q": "tôi muốn tìm quy định mới nhất về nghỉ hằng năm hưởng nguyên lương"},
        )
        assert desc_code == 200
        assert desc_body["total"] >= 1
        assert desc_body["documents"][0]["document_id"] == "doc_new"
        assert desc_body["documents"][0]["matched_provisions"][0]["provision_id"] == (
            "doc_new:article:113"
        )
    finally:
        cat.close()
