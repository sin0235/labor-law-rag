"""Kiểm acquisition bằng response fixture, không gọi HTTP trong test."""

import json

import pytest

from labor_law_rag.evaluation import source_acquisition as acquisition
from labor_law_rag.evaluation.source_evidence import build_source_evidence
from tests.integration.test_source_evidence import _fixture

LISTING = "https://chinhsachonline.chinhphu.vn/lao-dong-tien-luong/t1/11/trang-1.htm"


def _item(href, preview):
    return (
        f'<div class="content"><span class="time">1/1/2022</span><h3>'
        f'<a class="question-title" href="{href}">Hỏi hợp đồng</a></h3>'
        f'<div class="question-sapo">{preview}</div></div>'
    ).encode()


def test_acquisition_keeps_failures_and_builds_only_real_source_inputs(tmp_path, monkeypatch):
    catalog, config, _, _ = _fixture(tmp_path)
    listing = _item("/valid.htm", "Hợp đồng lao động?") + _item("/failed.htm", "Hợp đồng lao động?")
    article = (
        '<div class="detail__cquestion">Tôi hỏi hợp đồng lao động?</div>'
        '<div class="detail__reply">Đáp án của cơ quan, chỉ có ở phần trả lời.</div>'
    ).encode()

    def download(url):
        if url == LISTING:
            return listing
        if url.endswith("/valid.htm"):
            return article
        raise OSError("fixture source unavailable")

    monkeypatch.setattr(acquisition, "_download", download)
    output = tmp_path / "raw"
    result = acquisition.acquire_sources([LISTING], catalog, config, tmp_path, output)
    assert result["counts"] == {
        "base_cases": 1,
        "catalog_cases": 2,
        "discovered_urls": 2,
        "fetched_qa": 2,
        "failed_or_rejected": 1,
    }
    ledger = json.loads((output / "access_ledger.json").read_bytes())
    assert any(row["status"] == "FAILED" for row in ledger)
    built = build_source_evidence(output / "catalog.json", config, tmp_path, tmp_path / "dataset")
    assert built["counts"]["queries"] == 2
    assert "Đáp án của cơ quan" not in (tmp_path / "dataset/queries.jsonl").read_text()
    with pytest.raises(FileExistsError):
        acquisition.acquire_sources([LISTING], catalog, config, tmp_path, output)


def test_discovery_rejects_unknown_layout_or_external_links():
    for raw in (b"<h1>empty</h1>", _item("https://untrusted.example/x", "hợp đồng")):
        with pytest.raises(ValueError):
            acquisition.listing_candidates(raw, LISTING)


def test_intake_rejection_does_not_remove_original_sources(tmp_path, monkeypatch):
    catalog, config, _, _ = _fixture(tmp_path)

    def download(url):
        return _item("/bad.htm", "hợp đồng") if url == LISTING else b"<h1>unknown layout</h1>"

    monkeypatch.setattr(acquisition, "_download", download)
    output = tmp_path / "raw"
    receipt = acquisition.acquire_sources([LISTING], catalog, config, tmp_path, output)
    assert receipt["counts"]["catalog_cases"] == 1
    assert receipt["counts"]["failed_or_rejected"] == 1
    assert (
        json.loads((output / "access_ledger.json").read_bytes())[-1]["status"] == "INTAKE_REJECTED"
    )


def test_duplicate_listings_are_rejected_before_creation(tmp_path):
    catalog, config, _, _ = _fixture(tmp_path)
    with pytest.raises(ValueError, match="trùng"):
        acquisition.acquire_sources([LISTING, LISTING], catalog, config, tmp_path, tmp_path / "raw")
    assert not (tmp_path / "raw").exists()
