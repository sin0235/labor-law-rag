import hashlib
import json

import pytest

from labor_law_rag.cross_document import adjudication


def _sources(tmp_path, source, role, document_key, text):
    path = tmp_path / "source"
    path.write_text(text)
    artifact = {
        "source": source,
        "role": role,
        "document_key": document_key,
        "artifact_key": "source",
        "url": "https://example.test/source",
    }
    catalog = {"snapshot_cutoff": "2026-09-04", "artifacts": [artifact]}
    manifest = tmp_path / "manifest.json"
    manifest.write_text(
        json.dumps(
            {
                "snapshot_cutoff": "2026-09-04",
                "catalog_sha256": "catalog",
                "artifacts": [
                    {
                        "artifact_key": "source",
                        "source_url": artifact["url"],
                        "artifact_id": "artifact",
                        "quality_status": "PASSED",
                        "storage_path": str(path),
                        "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
                    }
                ],
            }
        )
    )
    return catalog, manifest


def test_vbpl_metadata_does_not_create_signed_anchor(tmp_path):
    catalog, manifest = _sources(
        tmp_path,
        "vbpl",
        "official_record_candidate",
        "1/2026/QĐ-TTg",
        json.dumps({"data": {"issueDate": "2026-01-02T00:00:00"}}),
    )
    documents = {"doc": {"number": "1/2026/QĐ-TTG", "issue_date": "2026-01-02"}}
    assert adjudication._relative_anchor_evidence(catalog, manifest, "catalog", documents) == {}


def test_vbpl_fulltext_date_creates_signed_anchor(tmp_path):
    payload = {
        "data": {
            "documentContent": {
                "content": (
                    "<div>THÔNG TƯ SỐ 32 TC/TCT NGÀY 6 THÁNG 7 NĂM 1996 HƯỚNG DẪN THI HÀNH</div>"
                )
            }
        }
    }
    catalog, manifest = _sources(
        tmp_path,
        "vbpl",
        "official_record_candidate",
        "32-TC/TCT",
        json.dumps(payload, ensure_ascii=False),
    )
    evidence = adjudication._relative_anchor_evidence(
        catalog,
        manifest,
        "catalog",
        {"doc": {"number": "32-TC/TCT", "issue_date": "1996-07-05"}},
    )
    anchor = evidence[("32-TC/TCT", "SIGNED_ISSUE_ANCHOR")]
    assert anchor["relative_anchor_date_candidate"] == "1996-07-06"
    assert anchor["relative_anchor_artifact_locator"] == "$.data.documentContent.content"
    assert anchor["relative_anchor_source_span_text"] == "6 THÁNG 7 NĂM 1996"


def test_vbpl_fulltext_date_accepts_html_inserted_punctuation_in_number(tmp_path):
    payload = {
        "data": {
            "documentContent": {
                "content": (
                    "<div>THÔNG TƯ LIÊN TỊCH BAN TỔ CHỨC - CÁN BỘ CHÍNH PHỦ - "
                    "BỘ LAO ĐỘNG - THƯƠNG BINH VÀ XÃ HỘI - BỘ TÀI CHÍNH - BỘ Y TẾ "
                    "SỐ 09/2002/TTLT-BTCCBCP - BLĐTB&amp;XH-BTC-BYT NGÀY 08 THÁNG "
                    "02 NĂM 2002</div>"
                )
            }
        }
    }
    catalog, manifest = _sources(
        tmp_path,
        "vbpl",
        "official_record_candidate",
        "09/2002/TTLT/BTCCBCP-BLĐTBXH-BTC-BYT",
        json.dumps(payload),
    )
    evidence = adjudication._relative_anchor_evidence(
        catalog,
        manifest,
        "catalog",
        {
            "doc": {
                "number": "09/2002/TTLT/BTCCBCP-BLĐTBXH-BTC-BYT",
                "issue_date": "2002-02-08",
            }
        },
    )
    assert (
        evidence[("09/2002/TTLT/BTCCBCP-BLĐTBXH-BTC-BYT", "SIGNED_ISSUE_ANCHOR")][
            "relative_anchor_date_candidate"
        ]
        == "2002-02-08"
    )


def test_stale_signed_anchor_from_metadata_is_rejected():
    item = {
        "date_resolution_status": "DATE_RESOLVED_FROM_SIGNED_ISSUE_ANCHOR",
        "date_resolution_basis": "SIGNED_ISSUE_ANCHOR",
        "date_normalized_candidate": "2026-01-17",
        "relative_offset_days": 15,
        "relative_anchor_raw": "ký",
        "relative_anchor_date_candidate": "2026-01-02",
        "relative_anchor_assertion_id": "anchor",
        "relative_anchor_artifact_id": "artifact",
        "relative_anchor_artifact_locator": "$.data.issueDate",
        "relative_anchor_source_content_sha256": "a" * 64,
        "relative_anchor_source_span_start": 0,
        "relative_anchor_source_span_end": 10,
        "relative_anchor_source_span_text": "2026-01-02",
    }
    assert adjudication._relative_effectivity_evidence_error(item) is not None
    unresolved = item | {
        "date_resolution_status": "RELATIVE_OFFSET_UNRESOLVED",
        "date_normalized_candidate": None,
        "date_resolution_basis": None,
    }
    assert adjudication._resolve_relative_effectivity(unresolved)[0] is None
    publication = item | {
        "relative_anchor_artifact_locator": "https://congbao.example.test/source.pdf",
        "date_resolution_status": "DATE_RESOLVED_FROM_OFFICIAL_PUBLICATION_ANCHOR",
        "date_resolution_basis": "OFFICIAL_PUBLICATION_ANCHOR",
        "relative_anchor_raw": "ban hành",
    }
    assert adjudication._relative_effectivity_evidence_error(publication) is not None


@pytest.mark.parametrize("source_date, accepted", [("2013-11-04", True), ("2011-11-14", False)])
def test_pdf_anchor_requires_matching_document_issue_date(
    tmp_path, monkeypatch, source_date, accepted
):
    catalog, manifest = _sources(
        tmp_path, "congbao", "official_publication_pdf", "2016/QĐ-TTg", "pdf"
    )
    day = "/".join(reversed(source_date.split("-")))
    monkeypatch.setattr(
        adjudication,
        "extract_pdf_lines",
        lambda *args, **kwargs: (
            [
                {"text": f"Số: 2016/QĐ-TTg Hà Nội, ngày {day}", "global_line": 1},
                {"text": "CÔNG BÁO/Số 797 + 798/Ngày 15/11/2013", "global_line": 2},
            ],
            {"source_content_sha256": "a" * 64},
        ),
    )
    documents = {"doc": {"number": "2016/QĐ-TTG", "issue_date": "2013-11-04"}}
    anchors = adjudication._relative_anchor_evidence(catalog, manifest, "catalog", documents)
    assert bool(anchors) is accepted
    if accepted:
        assert (
            anchors[("2016/QĐ-TTG", "SIGNED_ISSUE_ANCHOR")]["relative_anchor_date_candidate"]
            == source_date
        )


def test_independent_html_anchor_checks_date_and_normalizes_number(tmp_path):
    catalog, manifest = _sources(
        tmp_path,
        "chinhphu",
        "official_fallback_detail",
        "1727/QĐ-TTg",
        "<h1>1727/QĐ-TTg</h1> <p>Ngày ban hành 02-01-2026</p>",
    )
    documents = {"doc": {"number": "1727/QĐ-TTG", "issue_date": "2026-01-02"}}
    anchors = adjudication._relative_anchor_evidence(catalog, manifest, "catalog", documents)
    assert (
        anchors[("1727/QĐ-TTG", "SIGNED_ISSUE_ANCHOR")]["relative_anchor_date_candidate"]
        == "2026-01-02"
    )
    documents["doc"]["issue_date"] = "2025-01-02"
    assert adjudication._relative_anchor_evidence(catalog, manifest, "catalog", documents) == {}


def test_anchor_document_number_must_not_be_a_substring():
    assert (
        adjudication._anchor_date(
            "Số 12016/QĐ-TTg ngày 04/11/2013", "2016/QĐ-TTg", "SIGNED_ISSUE_ANCHOR"
        )
        is None
    )
    assert (
        adjudication._signed_issue_anchor_span(
            "12016/QĐ-TTg Ngày ban hành 04/11/2013", "2016/QĐ-TTg"
        )
        is None
    )
