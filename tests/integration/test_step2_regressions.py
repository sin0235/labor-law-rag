"""Hồi quy bước 2 bằng fixture nhỏ; không chạy trên corpus đang lưu."""

import hashlib
import json
from collections import Counter
from io import StringIO

import pytest

from labor_law_rag.chunking.logical_units import _provenance
from labor_law_rag.cross_document.adjudication import (
    AdjudicationError,
    _rule_assisted_decision,
    _source_fields,
    _verified_evidence_error,
    _verify_review_queue,
)
from labor_law_rag.cross_document.domain_scope import build_provision_domain_scope
from labor_law_rag.cross_document.legal_candidates import _EFFECTIVITY_PATTERN, _source
from labor_law_rag.parsing.identity import resolve_identity
from labor_law_rag.parsing.source_text import SourceTextError, project_source_segments
from labor_law_rag.parsing.structure import (
    StructureParsingError,
    _parse_html,
    _parse_pdf,
    parse_structure,
)
from labor_law_rag.temporal.reconciliation_gate import _domain_structure_gap_count
from labor_law_rag.temporal.reconstruct import _write_structure_snapshot
from tests.integration.test_identity_resolution import _fixture as identity_fixture
from tests.integration.test_provision_domain_scope import _fresh_sources
from tests.integration.test_structure_parsing import _fixture as structure_fixture


def _sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _save(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")


def _rows(path):
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def _write_rows(path, rows):
    path.write_text(
        "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows), encoding="utf-8"
    )


def _document(content):
    return {
        "document_id": "doc",
        "document_candidate_id": "vbpl:1",
        "artifact_id": "raw",
        "content_locator": "$.data.documentContent.content",
        "content_sha256": hashlib.sha256(content.encode()).hexdigest(),
        "identity_status": "UNIQUE_NUMBER",
    }


@pytest.mark.parametrize("css", ["", ' class="prov-article"'])
def test_article_reference_stays_in_content(css):
    content = f"<p>Điều 1. Phạm vi</p><p{css}>Điều 2 của Luật này được áp dụng.</p>"
    nodes, _ = _parse_html(_document(content), content)
    assert len(nodes) == 1
    assert nodes[0]["direct_content"] == "Điều 2 của Luật này được áp dụng."


def test_ocr_chapter_reference_stays_with_its_article():
    reference = "Chương VII của Bộ luật Lao động và Chương VII Nghị định này, trong đó"
    lines = [
        {"text": text, "page": 1, "line": index, "global_line": index, "is_ocr": True}
        for index, text in enumerate(["Điều 1. Nội dung", reference, "bao gồm các quy định sau."])
    ]
    nodes, _ = _parse_pdf(
        _document(""),
        lines,
        {
            "source_content_sha256": "a" * 64,
            "raw_artifact_sha256": "b" * 64,
            "extractor": "pdftohtml+tesseract",
            "extractor_version": "test",
            "ocr": {"version": 2},
        },
        "pdf",
    )
    assert [node["node_type"] for node in nodes] == ["ARTICLE"]
    assert nodes[0]["direct_content"] == reference + " bao gồm các quy định sau."


def test_chapter_title_continuations_remain_headings():
    content = "<p class='prov-chapter'>Chương III VÀ BIỆN PHÁP KHẮC PHỤC HẬU QUẢ</p>"
    nodes, _ = _parse_html(_document(content), content)
    assert nodes[0]["node_type"] == "CHAPTER"


@pytest.mark.parametrize("heading", ["Điều 1", "Điều 1 Phạm vi", "Điều 1. Phạm vi"])
def test_legacy_article_headings_remain_supported(heading):
    nodes, _ = _parse_html(_document(heading), f"<p>{heading}</p><p>Nội dung.</p>")
    assert nodes[0]["structure_path"] == ["ARTICLE:1"]


@pytest.mark.parametrize(
    "chapeau",
    [
        "Người lao động có quyền lựa chọn các hình thức sau đây:",
        "Người lao động có các quyền sau đây:",
    ],
)
def test_heading_chapeau_is_direct_content_and_composed_only_once(tmp_path, chapeau):
    content = f"<p>Điều 1. {chapeau}</p><p>1. Hình thức A.</p><p>2. Hình thức B.</p>"
    nodes, _ = _parse_html(_document(content), content)
    assert nodes[0]["direct_content"] == chapeau
    path = tmp_path / "structure.jsonl"
    _write_rows(path, nodes)
    files = {
        name: StringIO()
        for name in (
            "provision_identities.jsonl",
            "provision_versions.jsonl",
            "effectivity_intervals.jsonl",
        )
    }
    _write_structure_snapshot(files, Counter(), {}, path)
    versions = [
        json.loads(line) for line in files["provision_versions.jsonl"].getvalue().splitlines()
    ]
    article = next(
        v for v in versions if v["version_kind"] == "SOURCE_COMPOSED_FROM_DESCENDANTS_CANDIDATE"
    )
    assert article["text_normalized"].count(chapeau) == 1


@pytest.mark.parametrize(
    "body",
    [
        "Nguồn kinh phí chi trả lương do ngân sách của tỉnh đáp ứng.",
        "Bộ Luật Lao động điều chỉnh quan hệ lao động giữa người lao động và người sử dụng lao động.",
        "Thời giờ làm việc ban đêm tính từ 22 giờ đến 6 giờ.",
        "(Được bãi bỏ)",
        "Trách nhiệm tổ chức thực hiện..(6)..",
        (
            "Tổ chức, cá nhân phát hiện dấu hiệu ngộ độc thực phẩm hoặc bệnh truyền qua thực phẩm "
            "có trách nhiệm thông báo ngay cho cơ sở y tế hoặc Uỷ ban nhân dân địa phương "
            "nơi gần nhất để có biện pháp phòng ngừa, khắc phục kịp thời"
        ),
        (
            "Thí điểm thành lập tập đoàn kinh doanh. Việc chọn đơn vị làm thí điểm phải dựa "
            "vào một số Tổng công ty, công ty lớn. \\"
        ),
    ],
)
def test_heading_only_article_preserves_literal_text_through_consumer(tmp_path, body):
    content = f"<p>Điều 4:- {body}</p>"
    nodes, status = _parse_html(_document(content), content)
    assert not status["requires_structure_review"]
    assert len(nodes) == 1
    assert nodes[0]["direct_content"] == body
    segments = nodes[0]["direct_content_segments"]
    assert len(segments) == 1
    heading = nodes[0]["heading_text"]
    assert heading[segments[0]["source_start"] : segments[0]["source_end"]] == body
    path = tmp_path / "structure.jsonl"
    _write_rows(path, nodes)
    files = {
        name: StringIO()
        for name in (
            "provision_identities.jsonl",
            "provision_versions.jsonl",
            "effectivity_intervals.jsonl",
        )
    }
    counts = Counter()
    _write_structure_snapshot(files, counts, {}, path)
    versions = [
        json.loads(line) for line in files["provision_versions.jsonl"].getvalue().splitlines()
    ]
    assert len(versions) == 1
    assert versions[0]["text_normalized"] == body
    assert counts["provision_identities_without_version:ARTICLE"] == 0
    intervals = [
        json.loads(line) for line in files["effectivity_intervals.jsonl"].getvalue().splitlines()
    ]
    assert intervals[0]["verification_status"] == "UNKNOWN"


def test_historical_parenthesized_numbered_paragraphs_keep_source_labels():
    content = (
        "<p>1) Người sử dụng lao động phải ký kết hợp đồng lao động bằng văn bản.</p>"
        "<p>2) Sở Lao động - Thương binh và Xã hội có trách nhiệm hướng dẫn.</p>"
        "<p>3) Thông tư này có hiệu lực từ ngày ký.</p>"
    )
    nodes, status = _parse_html(_document(content), content)
    assert not status["requires_structure_review"]
    assert [node["structure_path"] for node in nodes] == [["CLAUSE:1"], ["CLAUSE:2"], ["CLAUSE:3"]]
    assert all(node["direct_content"] and node["direct_content_segments"] for node in nodes)


def test_article_title_with_body_is_not_copied_into_direct_content():
    content = "<p>Điều 4. Trách nhiệm tổ chức thực hiện</p><p>Cơ quan chịu trách nhiệm.</p>"
    nodes, _ = _parse_html(_document(content), content)
    assert nodes[0]["direct_content"] == "Cơ quan chịu trách nhiệm."


def test_heading_only_form_article_keeps_placeholder_without_sentence_punctuation():
    body = "Cử ông (bà) ......6 làm thành viên Đoàn kiểm tra về .............4"
    content = f"<p>Phụ lục I</p><p>Mẫu số 13/KT</p><p>Điều 1. {body}</p>"
    nodes, _ = _parse_html(_document(content), content)
    article = next(node for node in nodes if node["node_type"] == "ARTICLE")
    assert any(part.startswith("FORM:") for part in article["structure_path"])
    assert article["direct_content"] == body


def test_shared_unnumbered_paragraph_keeps_text_and_records_resolved_scope():
    text = "Các điều kiện tại điểm a và điểm b khoản này phải đồng thời được đáp ứng."
    content = f"<p>Điều 1. Điều kiện</p><p>1. Áp dụng nếu:</p><p>a) A;</p><p>b) B.</p><p>{text}</p>"
    nodes, status = _parse_html(_document(content), content)
    assert nodes[1]["direct_content"].endswith(text)
    assert text not in nodes[-1]["direct_content"]
    assert not status["requires_structure_review"]
    assert (
        status["content_scope_resolutions"][0]["resolved_parent_id"]
        == nodes[1]["node_candidate_id"]
    )
    assert not nodes[-1]["structure_issues"]
    continued = "<p>Điều 1. Phạm vi</p><p>1. Khoản</p><p>a) Người lao động nghỉ ốm.</p><p>Khi bình phục thì tiếp tục làm việc.</p>"
    _, status = _parse_html(_document(continued), continued)
    assert not status["requires_structure_review"]


def test_pdf_excludes_only_repeated_gazette_headers_and_keeps_original_locators():
    header = "CÔNG BÁO/Số 837 + 838/Ngày 06-8-2018"
    lines = [
        {"page": 1, "line": 0, "global_line": 0, "text": "2 " + header},
        {"page": 1, "line": 1, "global_line": 1, "text": "Điều 1. Phạm vi", "bold_ratio": 1.0},
        {"page": 1, "line": 2, "global_line": 2, "text": "1. Nội dung qua trang"},
        {"page": 2, "line": 0, "global_line": 3, "text": header + " 3"},
        {"page": 2, "line": 1, "global_line": 4, "text": "vẫn thuộc khoản một."},
        {"page": 2, "line": 2, "global_line": 5, "text": "Đăng Công báo theo quy định."},
    ]
    metadata = {
        "source_content_sha256": "a" * 64,
        "raw_artifact_sha256": "b" * 64,
        "extractor": "pdftohtml",
        "extractor_version": "fixture",
    }
    nodes, status = _parse_pdf(_document(""), lines, metadata, "pdf")
    clause = nodes[-1]
    assert (
        clause["direct_content"]
        == "Nội dung qua trang vẫn thuộc khoản một. Đăng Công báo theo quy định."
    )
    assert [s["locator"] for s in clause["direct_content_segments"]] == [
        "pdf.pages[1].lines[2]",
        "pdf.pages[2].lines[1]",
        "pdf.pages[2].lines[2]",
    ]
    assert len(status["excluded_source_lines"]) == 2
    _, single = _parse_pdf(_document(""), lines[:3], metadata, "pdf")
    assert single["excluded_source_lines"] == []


def test_identity_prefers_fulltext_and_does_not_certify_different_content(tmp_path):
    catalog, extraction = identity_fixture(tmp_path)
    documents = _rows(extraction / "documents.jsonl")
    documents[1].update(has_embedded_fulltext=True, content_sha256="a" * 64)
    documents[2].update(has_embedded_fulltext=False)
    _write_rows(extraction / "documents.jsonl", documents)
    run = json.loads((extraction / "run.json").read_text())
    run["output_sha256"]["documents.jsonl"] = _sha(extraction / "documents.jsonl")
    _save(extraction / "run.json", run)
    output = tmp_path / "identity"
    resolve_identity(catalog, extraction, output)
    resolved = {d["document_candidate_id"]: d for d in _rows(output / "documents.jsonl")}
    assert resolved["vbpl:2"]["is_canonical"]
    assert not resolved["vbpl:3"]["is_canonical"]
    documents[2].update(has_embedded_fulltext=True, content_sha256="b" * 64)
    _write_rows(extraction / "documents.jsonl", documents)
    run["output_sha256"]["documents.jsonl"] = _sha(extraction / "documents.jsonl")
    _save(extraction / "run.json", run)
    resolve_identity(catalog, extraction, output)
    pair = _rows(output / "documents.jsonl")[1:3]
    assert {d["content_identity_status"] for d in pair} == {"MULTIPLE_SOURCE_CONTENTS_UNRESOLVED"}
    assert pair[0]["document_id"] == pair[1]["document_id"]


def test_partial_structure_checks_only_requested_sources(tmp_path):
    catalog, manifest, identity = structure_fixture(tmp_path)
    data = json.loads(manifest.read_text())
    data["artifacts"] = data["artifacts"][:1]
    _save(manifest, data)
    documents = _rows(identity / "documents.jsonl")
    _write_rows(identity / "documents.jsonl", documents[:1])
    run = json.loads((identity / "run.json").read_text())
    run["output_sha256"]["documents.jsonl"] = _sha(identity / "documents.jsonl")
    _save(identity / "run.json", run)
    output = tmp_path / "structure"
    assert parse_structure(catalog, manifest, identity, output)["counts"]["documents_parsed"] == 1
    before = {p.name: p.read_bytes() for p in output.iterdir()}
    _write_rows(identity / "documents.jsonl", documents)
    run["output_sha256"]["documents.jsonl"] = _sha(identity / "documents.jsonl")
    _save(identity / "run.json", run)
    with pytest.raises(StructureParsingError, match="missing"):
        parse_structure(catalog, manifest, identity, output)
    assert before == {p.name: p.read_bytes() for p in output.iterdir()}


def test_structure_warnings_are_scoped_and_skipped_alias_does_not_hide_gap(tmp_path):
    _write_rows(
        tmp_path / "document_parse_status.jsonl",
        [
            {
                "document_id": "bad",
                "parse_status": "PARSED_FALLBACK",
                "requires_structure_review": True,
            },
            {"document_id": "bad", "parse_status": "DUPLICATE_DOCUMENT_SKIPPED"},
            {"document_id": "good", "parse_status": "PARSED_FALLBACK"},
        ],
    )
    _write_rows(tmp_path / "domain_documents.jsonl", [{"document_id": "good"}])
    assert _domain_structure_gap_count(tmp_path, tmp_path) == 0
    _write_rows(tmp_path / "domain_documents.jsonl", [{"document_id": "bad"}])
    assert _domain_structure_gap_count(tmp_path, tmp_path) == 1


def test_flagged_structure_is_kept_unknown_in_early_domain_scope(tmp_path):
    scope, catalog, identity, structure, relations, _, _ = _fresh_sources(tmp_path)
    path = structure / "structure_candidates.jsonl"
    nodes = _rows(path)
    nodes[0]["structure_issues"] = ["DUPLICATE_STRUCTURE_PATH"]
    _write_rows(path, nodes)
    run = json.loads((structure / "run.json").read_text())
    run["output_sha256"][path.name] = _sha(path)
    _save(structure / "run.json", run)
    output = tmp_path / "early"
    build_provision_domain_scope(scope, catalog, identity, structure, relations, output)
    decisions = _rows(output / "provision_domain_decisions.jsonl")
    assert decisions[0]["domain_decision"] == "UNKNOWN"
    assert decisions[1]["domain_decision"] == "OUT_OF_SCOPE"


def _span_queue(tmp_path, pdf_lines=None):
    content = "<p>Điều 1. Hiệu lực</p><p>Nghị định này có hiệu lực</p><p>từ ngày 01 tháng 01 năm 2020.</p>"
    if pdf_lines is None:
        nodes, _ = _parse_html(_document(content), content)
    else:
        metadata = {
            "source_content_sha256": "a" * 64,
            "raw_artifact_sha256": hashlib.sha256(b"%PDF-fixture").hexdigest(),
            "extractor": "pdftohtml",
            "extractor_version": "fixture",
        }
        nodes, _ = _parse_pdf(_document(content), pdf_lines, metadata, "raw")
    node = nodes[0]
    text = node["direct_content"]
    match = _EFFECTIVITY_PATTERN.search(text)
    assert match is not None
    item = _source(node, match.start(), match.end(), text, 0, len(text), [])
    structure = tmp_path / "structure"
    structure.mkdir()
    _write_rows(structure / "structure_candidates.jsonl", nodes)
    raw = tmp_path / "raw.json"
    if pdf_lines is None:
        _save(raw, {"data": {"documentContent": {"content": content}}})
    else:
        raw.write_bytes(b"%PDF-fixture")
    manifest = tmp_path / "manifest.json"
    _save(
        manifest,
        {
            "artifacts": [
                {
                    "artifact_id": "raw",
                    "quality_status": "PASSED",
                    "storage_path": str(raw),
                    "sha256": _sha(raw),
                }
            ]
        },
    )
    _save(
        structure / "run.json",
        {
            "status": "SUCCEEDED",
            "catalog_sha256": "a" * 64,
            "output_sha256": {
                "structure_candidates.jsonl": _sha(structure / "structure_candidates.jsonl")
            },
            "manifest_path": str(manifest),
            "manifest_sha256": _sha(manifest),
        },
    )
    queue = tmp_path / "queue.jsonl"
    _write_rows(queue, [item])
    _save(
        tmp_path / "run.json",
        {
            "status": "SUCCEEDED",
            "catalog_sha256": "a" * 64,
            "output_sha256": {queue.name: _sha(queue)},
            "structure_dir": str(structure),
            "structure_candidates_sha256": _sha(structure / "structure_candidates.jsonl"),
        },
    )
    return queue, item, node


def test_pdf_span_across_pages_is_verified_against_each_source_line(tmp_path, monkeypatch):
    lines = [
        {"page": 1, "line": 0, "global_line": 0, "text": "Điều 1. Hiệu lực", "bold_ratio": 1.0},
        {"page": 1, "line": 1, "global_line": 1, "text": "Nghị định này có hiệu lực"},
        {"page": 2, "line": 0, "global_line": 2, "text": "từ ngày 01 tháng 01 năm 2020."},
    ]
    queue, item, _ = _span_queue(tmp_path, pdf_lines=lines)
    assert [s["locator"] for s in item["source_span_segments"]] == [
        "pdf.pages[1].lines[1]",
        "pdf.pages[2].lines[0]",
    ]
    calls = []

    def extract(path, *, expected_sha256):
        assert _sha(path) == expected_sha256
        calls.append(path)
        return lines, {}

    monkeypatch.setattr("labor_law_rag.cross_document.adjudication.extract_pdf_lines", extract)
    _verify_review_queue(queue)
    assert len(calls) == 1
    lines[2]["text"] = lines[2]["text"].replace("2020", "2021")
    with pytest.raises(AdjudicationError, match="raw artifact"):
        _verify_review_queue(queue)


def test_content_difference_is_carried_to_structure_status_and_nodes(tmp_path):
    catalog, manifest, identity = structure_fixture(tmp_path)
    documents = _rows(identity / "documents.jsonl")
    documents[0]["content_identity_status"] = "MULTIPLE_SOURCE_CONTENTS_UNRESOLVED"
    _write_rows(identity / "documents.jsonl", documents)
    run = json.loads((identity / "run.json").read_text())
    run["output_sha256"]["documents.jsonl"] = _sha(identity / "documents.jsonl")
    _save(identity / "run.json", run)
    output = tmp_path / "structure"
    result = parse_structure(catalog, manifest, identity, output)
    assert result["counts"]["documents_requiring_structure_review"] == 1
    assert _rows(output / "document_parse_status.jsonl")[0]["requires_structure_review"]
    assert all(
        "MULTIPLE_SOURCE_CONTENTS_UNRESOLVED" in n["structure_issues"]
        for n in _rows(output / "structure_candidates.jsonl")
    )


def test_multisegment_span_round_trips_to_all_raw_elements(tmp_path):
    queue, item, node = _span_queue(tmp_path)
    assert item["artifact_locator"].endswith("html_elements[1]")
    assert len(item["source_span_segments"]) == 2
    assert len(item["source_context_segments"]) == 2
    assert _source_fields(item)["source_span_segments"] == item["source_span_segments"]
    provenance = _provenance({"raw": {}}, item, "raw", content_origin="OFFICIAL_SOURCE")
    assert provenance["source_locators"] == [s["locator"] for s in item["source_span_segments"]]
    assert provenance["source_span_segments"] == item["source_span_segments"]
    _verify_review_queue(queue)
    node["direct_content_segments"].pop()
    with pytest.raises(SourceTextError, match="cover"):
        project_source_segments(node, 0, len(node["direct_content"]))


@pytest.mark.parametrize(
    "tamper", ["locator", "omit_segment", "source_offset", "raw_text", "warnings"]
)
def test_multisegment_verifier_rejects_forged_provenance(tmp_path, tamper):
    queue, item, _ = _span_queue(tmp_path)
    if tamper == "locator":
        item["artifact_locator"] = "$.data.documentContent.content.html_elements[0]"
    elif tamper == "omit_segment":
        item["source_span_segments"].pop()
    elif tamper == "source_offset":
        item["source_context_segments"][0]["source_start"] += 1
    elif tamper == "warnings":
        item["structure_issues"] = ["CORRUPT_SOURCE_TAIL"]
    else:
        raw = tmp_path / "raw.json"
        raw.write_text(raw.read_text().replace("2020", "2021"))
        manifest = tmp_path / "manifest.json"
        data = json.loads(manifest.read_text())
        data["artifacts"][0]["sha256"] = _sha(raw)
        _save(manifest, data)
        path = tmp_path / "structure/run.json"
        run = json.loads(path.read_text())
        run["manifest_sha256"] = _sha(manifest)
        _save(path, run)
    _write_rows(queue, [item])
    run_path = tmp_path / "run.json"
    run = json.loads(run_path.read_text())
    run["output_sha256"][queue.name] = _sha(queue)
    _save(run_path, run)
    with pytest.raises(AdjudicationError, match="source|structure"):
        _verify_review_queue(queue)


@pytest.mark.parametrize("subject", ["LEGISLATIVE_ACTION_CANDIDATE", "EFFECTIVITY_CANDIDATE"])
def test_unresolved_structure_cannot_be_verified(subject):
    item = {
        "subject_type": subject,
        "subject_id": "x",
        "review_item_id": "r",
        "candidate_sha256": "a" * 64,
        "identity_status": "UNIQUE_NUMBER",
        "structure_issues": ["UNNUMBERED_SCOPE_UNRESOLVED"],
    }
    assert _verified_evidence_error(item) == "source structure is unresolved"
    result = _rule_assisted_decision(item, "Trần Phúc Toàn", "2026-10-11T00:00:00+07:00")
    assert result["decision"] == "NEEDS_SOURCE"
