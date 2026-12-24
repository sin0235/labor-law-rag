"""Crawler vbpl và Chính sách Online: ledger đủ trạng thái, bỏ qua mục đã xong, dừng ở trang hết câu hỏi."""

import gzip
import json
from email.message import Message
from urllib.error import HTTPError

from scripts.acquisition import crawl_chinhphu_qa as qa
from scripts.acquisition import crawl_vbpl_gateway as vbpl


def _doc(doc_id):
    data = {
        "docNum": f"{doc_id}/2020/NĐ-CP",
        "title": "t",
        "documentMajors": [{"name": "Lao động - Thương binh và Xã hội"}],
        "documentFields": [{"name": "Chưa phân loại"}],
        "effStatus": {"code": "CHL"},
        "agencyName": "Chính phủ",
    }
    return 200, json.dumps({"success": True, "data": data}).encode()


def test_vbpl_ledger_keeps_every_id_and_resume_retries_only_failures(tmp_path):
    calls = []
    broken = {3}

    def fetcher(doc_id):
        calls.append(doc_id)
        if doc_id == "2":
            return 400, b'{"success":false,"messageCode":"invalid.document.entity.not.found"}'
        if int(doc_id) in broken:
            return 503, b"busy"
        return _doc(int(doc_id))

    first = vbpl.crawl(tmp_path, ["1", "2", "3"], workers=2, delay=0, fetcher=fetcher)
    assert first["counts"] == {"FOUND": 1, "NOT_FOUND": 1, "FAILED": 1}
    rows = {
        r["id"]: r for r in map(json.loads, (tmp_path / "ledger.jsonl").read_text().splitlines())
    }
    assert (
        rows["1"]["majors"] == ["Lao động - Thương binh và Xã hội"]
        and rows["1"]["effStatus"] == "CHL"
    )
    assert json.loads(gzip.decompress((tmp_path / "archive/1.json.gz").read_bytes()))["success"]
    assert not (tmp_path / "archive/2.json.gz").exists()

    broken.clear()
    calls.clear()
    second = vbpl.crawl(tmp_path, ["1", "2", "3"], workers=2, delay=0, fetcher=fetcher)
    assert calls == ["3"] and second["counts"]["FOUND"] == 1


def test_qa_crawl_stops_at_empty_page_and_downloads_every_question(tmp_path):
    def item(n):
        return (
            f'<div class="content"><a class="question-title" href="/cau-hoi-{n}.htm">Q{n}</a>'
            f'<div class="question-sapo">s</div><span class="time">01/01/2026</span></div>'
        )

    def fetcher(url):
        if url.endswith("trang-1.htm"):
            return f"<html>{item(1)}{item(2)}</html>".encode()
        if url.endswith("trang-2.htm"):
            return b"<html><p>het</p></html>"
        if url.endswith("trang-3.htm"):
            raise HTTPError(url, 404, "nf", Message(), None)
        return f"<html>{url}</html>".encode()

    result = qa.crawl(tmp_path, {"1": "slug"}, max_pages=5, workers=2, delay=0, fetcher=fetcher)
    assert result["discovered"] == 2 and result["counts"] == {"DOWNLOADED": 2, "FAILED": 0}
    rows = [json.loads(line) for line in (tmp_path / "ledger.jsonl").read_text().splitlines()]
    assert sum(r["role"] == "LISTING" for r in rows) == 1
    assert all(r["listing_source"].endswith("trang-1.htm") for r in rows if r["role"] == "QA")
    again = qa.crawl(tmp_path, {"1": "slug"}, max_pages=5, workers=2, delay=0, fetcher=fetcher)
    assert again["requested"] == 0


def test_vbpl_sitemap_central_only_keeps_string_ids_and_shards_are_disjoint(tmp_path):
    index = (
        "<sitemapindex><!-- Trang tĩnh --><sitemap><loc>https://vbpl.vn/sitemap/0.xml</loc></sitemap>"
        "<!-- Trung ương --><sitemap><loc>https://vbpl.vn/sitemap/1.xml</loc></sitemap>"
        "<!-- Địa phương --><sitemap><loc>https://vbpl.vn/sitemap/2.xml</loc></sitemap></sitemapindex>"
    )
    assert vbpl.central_sitemaps(index) == ["https://vbpl.vn/sitemap/1.xml"]
    pages = {
        vbpl.SITEMAP_INDEX: index,
        "https://vbpl.vn/sitemap/1.xml": (
            "<urlset><url><loc>https://vbpl.vn/van-ban/chi-tiet/luat-a--179989</loc></url>"
            "<url><loc>https://vbpl.vn/van-ban/chi-tiet/qd-656-ttg--vbpqta_2038</loc></url>"
            "<url><loc>https://vbpl.vn/van-ban/chi-tiet/luat-a--179989</loc></url></urlset>"
        ),
    }
    ids = vbpl.collect_ids(tmp_path, 0, getter=lambda url: pages[url].encode())
    assert ids == ["179989", "vbpqta_2038"]
    shards = [[i for i in ids if vbpl.shard_of(i, 3) == k] for k in range(3)]
    assert sorted(i for part in shards for i in part) == sorted(ids)


def test_qa_listing_retries_transient_errors(tmp_path):
    calls = {"n": 0}
    page = (
        b'<div class="content"><a class="question-title" href="/q-1.htm">Q</a>'
        b'<div class="question-sapo">s</div></div>'
    )

    def fetcher(url):
        if url.endswith("trang-1.htm"):
            calls["n"] += 1
            if calls["n"] == 1:
                raise TimeoutError("timed out")
            return page
        if url.endswith("trang-2.htm"):
            return b"<html></html>"
        return b"<html>detail</html>"

    result = qa.crawl(tmp_path, {"1": "slug"}, max_pages=3, workers=1, delay=0, fetcher=fetcher)
    assert calls["n"] == 2 and result["discovered"] == 1
