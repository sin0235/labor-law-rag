import hashlib

from labor_law_rag.cross_document.domain_relations import _manual_source_evidence
from labor_law_rag.temporal.ai_advisory_review import _source_evidence
from labor_law_rag.temporal.pre_review import _artifact_check


def _pdf_record(tmp_path):
    path = tmp_path / "source.pdf"
    path.write_bytes(b"%PDF-test")
    sha256 = hashlib.sha256(path.read_bytes()).hexdigest()
    return path, sha256


def test_domain_relation_manual_review_resolves_pdf_locator(tmp_path, monkeypatch):
    path, sha256 = _pdf_record(tmp_path)
    monkeypatch.setattr(
        "labor_law_rag.cross_document.domain_relations.resolve_source_locator",
        lambda *_args, **_kwargs: "Điều 1. Phạm vi",
    )
    review = {
        "relation_candidate_id": "candidate:1",
        "evidence_artifact_key": "source-pdf",
        "evidence_artifact_sha256": sha256,
        "evidence_locator": "pdf.pages[3].lines[1]",
        "source_span_text": "Điều 1. Phạm vi",
        "source_span_sha256": hashlib.sha256("Điều 1. Phạm vi".encode()).hexdigest(),
        "matched_text": "Điều 1",
        "verified_relation_type": "REFERENCES",
        "relation_type_raw": 4,
    }

    evidence = _manual_source_evidence(
        review,
        {
            "source-pdf": {
                "artifact_id": "artifact-pdf",
                "sha256": sha256,
                "storage_path": path.as_posix(),
            }
        },
    )

    assert evidence["source_span_text"] == "Điều 1. Phạm vi"
    assert evidence["artifact_locator"] == "pdf.pages[3].lines[1]"


def test_pre_review_artifact_check_resolves_pdf_locator(tmp_path, monkeypatch):
    path, sha256 = _pdf_record(tmp_path)
    monkeypatch.setattr(
        "labor_law_rag.temporal.pre_review.resolve_source_locator",
        lambda *_args, **_kwargs: "Điều 1. Phạm vi",
    )
    row = {
        "storage_path": path.name,
        "artifact_sha256": sha256,
        "official_source_url": "https://congbao.chinhphu.vn/source.pdf",
        "artifact_locator": "pdf.pages[3].lines[1]",
        "source_span_text": "Điều 1. Phạm vi",
        "source_span_start": "",
        "source_span_end": "",
    }

    result = _artifact_check(tmp_path, row, {})

    assert result["artifact_checksum_check"] == "PASS"
    assert result["locator_and_span_check"] == "PASS"


def test_pre_review_accepts_official_congbao_cdn_and_partial_offsets(tmp_path, monkeypatch):
    path, sha256 = _pdf_record(tmp_path)
    monkeypatch.setattr(
        "labor_law_rag.temporal.pre_review.resolve_source_locator",
        lambda *_args, **_kwargs: "Điều 1. Phạm vi",
    )
    row = {
        "storage_path": path.name,
        "artifact_sha256": sha256,
        "official_source_url": "http://g7.cdnchinhphu.vn/api/download/stream?Url=source",
        "artifact_locator": "pdf.pages[3].lines[1]",
        "source_span_text": "Điều 1. Phạm vi",
        "source_span_start": "",
        "source_span_end": "54",
    }
    result = _artifact_check(tmp_path, row, {})
    assert result["official_source_url_check"] == "PASS"
    assert result["locator_and_span_check"] == "PASS"

    html_path = tmp_path / "source.json"
    html_path.write_text(
        '{"data":{"documentContent":{"content":"<p>Điều 1. Phạm vi</p>"}}}',
        encoding="utf-8",
    )
    html_row = row | {
        "storage_path": html_path.name,
        "artifact_sha256": hashlib.sha256(html_path.read_bytes()).hexdigest(),
        "artifact_locator": "$.data.documentContent.content.html_elements[0]",
        "source_span_start": "",
        "source_span_end": "54",
    }
    partial = _artifact_check(tmp_path, html_row, {})
    assert partial["locator_and_span_check"] == "INSUFFICIENT"


def test_ai_advisory_source_evidence_resolves_pdf_locator(tmp_path, monkeypatch):
    path, _ = _pdf_record(tmp_path)
    monkeypatch.setattr(
        "labor_law_rag.temporal.ai_advisory_review.resolve_source_locator",
        lambda *_args, **_kwargs: "Điều 1. Phạm vi",
    )

    evidence = _source_evidence(path, "pdf.pages[3].lines[1]")

    assert evidence == {"text": "Điều 1. Phạm vi"}
