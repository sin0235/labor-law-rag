"""Fixture kiểm provenance và consumer PDF; không dùng làm câu đánh giá hoặc review pháp lý."""

import copy
from pathlib import Path

import pytest

from labor_law_rag.evaluation.cohort_sources import canonical, digest, strict_json
from labor_law_rag.evaluation.source_gold import build_source_gold, verify_source_gold
from labor_law_rag.evaluation.source_gold_author import _bank
from labor_law_rag.evaluation.source_history_binding import _source_text
from labor_law_rag.evaluation.source_pdf import check_pdf_span, load_pdf_source, pdf_source_files
from tests.integration.test_source_gold import _fixture


def _pdf_fixture(
    root, *, number="38/2022/NĐ-CP", unnumbered=False, appendix=False, parent="Thông tư"
):
    folder = root / "artifacts/runs/expand/pdf_fixture"
    folder.mkdir(parents=True)

    def write(name, raw):
        path = folder / name
        path.write_bytes(raw)
        return {"path": str(path.relative_to(root)), "sha256": digest(raw)}

    rows = [
        {"global_line": i, "page": page, "line": line, "text": text}
        for i, (page, line, text) in enumerate(
            [
                (
                    1,
                    0,
                    f"(Ban hành kèm theo {parent} số {number})" if appendix else f"Số: {number}",
                ),
                (1, 1, "1. Hướng dẫn thực hiện." if unnumbered else "Điều 1. Phạm vi điều chỉnh."),
                (1, 2, "Một điều kiện áp dụng phải được giữ."),
                (1, 3, "PHỤ LỤC II" if appendix else "Điều 99 Bộ luật Lao động được dẫn chiếu."),
                (1, 4, "2. Quy định khác." if unnumbered else "Điều 2. Quy định khác."),
                (1, 5, "Hải kết quả khác nhau tùy tình tiết."),
                (1, 6, "Bộ luật này có hiệu lực từ ngày 01 tháng 01 năm 2020."),
                (1, 7, "Bộ luật OLD hết hiệu lực kể từ ngày Bộ luật này có hiệu lực."),
                (2, 0, "Phụ lục"),
                (2, 1, "Điều 1. Điều trong mẫu hợp đồng."),
            ]
        )
    ]
    lines = write("lines.jsonl", b"".join(canonical(row) for row in rows))
    implementation = write("source_text.py", b"# Fixture provenance, khong thuc thi.\n")
    pdf = root / "data/raw/chinhphu/fixture.pdf"
    pdf.parent.mkdir(parents=True)
    pdf.write_bytes(b"%PDF-1.4\nfixture chi kiem contract\n")
    raw_hash = digest(pdf.read_bytes())
    receipt = write(
        "extraction_receipt.json",
        canonical(
            {
                "raw_artifact_sha256": raw_hash,
                "line_count": len(rows),
                "source_content_sha256": digest("\n".join(row["text"] for row in rows).encode()),
                "ocr": {"page_count": 2, "empty_pages": []},
            }
        ),
    )
    execution = write(
        "execution_receipt.json",
        canonical(
            {
                "status": "OFFICIAL_PDF_OCR_FINISHED_NOT_GOLD",
                "namespace": "expand",
                "input_sha256": {"input.pdf": raw_hash, "source_text.py": implementation["sha256"]},
                "outputs_sha256": {
                    Path(ref["path"]).name: ref["sha256"]
                    for ref in (lines, receipt, implementation)
                },
            }
        ),
    )
    witness = {**write("page-01.png", b"\x89PNG\r\n\x1a\nfixture"), "pdf_page": 1}
    transcription = write(
        "transcription.json",
        canonical(
            {
                "schema_version": 1,
                "namespace": "expand",
                "method": "SOURCE_IMAGE_TRANSCRIPTION",
                "raw_artifact_sha256": raw_hash,
                "ocr_lines_sha256": lines["sha256"],
                "lines": [
                    {
                        "page": r["page"],
                        "line": r["line"],
                        "original": r["text"],
                        "text": r["text"].replace("Hải kết quả", "Hai kết quả"),
                        "witness": witness,
                    }
                    for r in rows
                    if r["page"] == 1
                ],
            }
        ),
    )
    return {
        "source_format": "PRIMARY_PDF_OCR",
        "path": str(pdf.relative_to(root)),
        "sha256": raw_hash,
        "revision": raw_hash,
        "locator": "pdf",
        "source_url": "https://vanban.chinhphu.vn/fixture.pdf",
        "checked_at": "2026-10-18T00:00:00+00:00",
        "document_number": number,
        "extraction": {
            "receipt": receipt,
            "lines": lines,
            "execution": execution,
            "implementation": implementation,
        },
        "identity_anchor": {"page": 1, "line": 0, "quote": rows[0]["text"]},
        "main_body_pages": {"start": 1, "end": 1},
        "transcription": transcription,
    }


def test_pdf_identity_accepts_official_number_without_year(tmp_path):
    spec = _pdf_fixture(tmp_path, number="6696/QĐ-TLĐ")
    source = load_pdf_source(spec, tmp_path)
    assert source["number"] == "6696/QĐ-TLĐ"
    assert len(source["headings"]) == 2


@pytest.mark.parametrize(
    "reference",
    [
        "Điều 1, điểm d khoản 1 Điều 2 của Nghị định này.",
        "Điều 1: mức đóng hằng tháng vào quỹ hưu trí và tử tuất.",
        "Điều 2: trình Lãnh đạo phê duyệt trước khi điều chỉnh dữ liệu.",
    ],
)
def test_wrapped_article_reference_is_not_a_heading(tmp_path, reference):
    spec = _pdf_fixture(tmp_path)
    path = tmp_path / spec["transcription"]["path"]
    transcription = strict_json(path.read_bytes())
    transcription["lines"][3]["text"] = reference
    path.write_bytes(canonical(transcription))
    spec["transcription"]["sha256"] = digest(path.read_bytes())
    source = load_pdf_source(spec, tmp_path)
    assert len(source["headings"]) == 2
    assert source["headings"][0][1] < source["text"].index(reference) < source["headings"][1][1]


def test_colon_article_title_with_capital_letter_still_opens_article(tmp_path):
    spec = _pdf_fixture(tmp_path)
    path = tmp_path / spec["transcription"]["path"]
    transcription = strict_json(path.read_bytes())
    transcription["lines"][1]["text"] = "Điều 1: Phạm vi điều chỉnh."
    path.write_bytes(canonical(transcription))
    spec["transcription"]["sha256"] = digest(path.read_bytes())
    assert [label for label, _start in load_pdf_source(spec, tmp_path)["headings"]] == ["1", "2"]


def test_identity_uses_image_transcription_and_keeps_original_anchor(tmp_path):
    spec = _pdf_fixture(tmp_path, number="3B/2022/NĐ-CP")
    spec["document_number"] = "38/2022/NĐ-CP"
    path = tmp_path / spec["transcription"]["path"]
    transcription = strict_json(path.read_bytes())
    transcription["lines"][0]["text"] = "Số: 38/2022/NĐ-CP"
    path.write_bytes(canonical(transcription))
    spec["transcription"]["sha256"] = digest(path.read_bytes())
    source = load_pdf_source(spec, tmp_path)
    assert source["number"] == "38/2022/NĐ-CP"
    assert spec["identity_anchor"]["quote"] == "Số: 3B/2022/NĐ-CP"
    del spec["transcription"]
    with pytest.raises(ValueError, match="Identity"):
        load_pdf_source(spec, tmp_path)


def _appendix_fixture(root, *, number="38/2022/NĐ-CP", parent="Thông tư"):
    spec = _pdf_fixture(root, appendix=True, number=number, parent=parent)
    spec["document_structure"] = "APPENDIX"
    # Fixture đặt tiêu đề trước nội dung bằng phiên chép có ảnh, không sửa bytes OCR.
    path = root / spec["transcription"]["path"]
    transcription = strict_json(path.read_bytes())
    transcription["lines"][1]["text"] = "PHỤ LỤC II"
    transcription["lines"][3]["text"] = "Điều 1. Nội dung mẫu hợp đồng."
    path.write_bytes(canonical(transcription))
    spec["transcription"]["sha256"] = digest(path.read_bytes())
    spec["appendix_anchor"] = {"page": 1, "line": 1, "quote": "PHỤ LỤC II"}
    return spec


def _appendix_range_fixture(root, *, attached=False):
    spec = (
        _appendix_fixture(root, number="595/QĐ-BHXH", parent="Quyết định")
        if attached
        else _appendix_fixture(root)
    )
    refs = spec["extraction"]
    lines_path = root / refs["lines"]["path"]
    rows = [strict_json(line) for line in lines_path.read_bytes().splitlines()]
    prefix = [
        {"page": 1, "line": i, "text": text}
        for i, text in enumerate(
            [
                rows[0]["text"],
                "PHỤ LỤC II",
                "Điều 1. Nội dung trước phạm vi.",
                "Điều 2. Nội dung trước phạm vi.",
                "Điều 3. Nội dung trước phạm vi.",
            ]
        )
    ]
    rows = [*prefix, *[{**row, "page": row["page"] + 1} for row in rows]]
    rows = [{**row, "global_line": i} for i, row in enumerate(rows)]
    lines_path.write_bytes(b"".join(canonical(row) for row in rows))
    refs["lines"]["sha256"] = digest(lines_path.read_bytes())
    receipt_path = root / refs["receipt"]["path"]
    receipt = strict_json(receipt_path.read_bytes())
    receipt.update(
        line_count=len(rows),
        source_content_sha256=digest("\n".join(row["text"] for row in rows).encode()),
    )
    receipt["ocr"]["page_count"] = 3
    receipt_path.write_bytes(canonical(receipt))
    refs["receipt"]["sha256"] = digest(receipt_path.read_bytes())
    execution_path = root / refs["execution"]["path"]
    execution = strict_json(execution_path.read_bytes())
    for name in ("receipt", "lines"):
        execution["outputs_sha256"][Path(refs[name]["path"]).name] = refs[name]["sha256"]
    execution_path.write_bytes(canonical(execution))
    refs["execution"]["sha256"] = digest(execution_path.read_bytes())
    path = root / spec["transcription"]["path"]
    transcription = strict_json(path.read_bytes())
    witness = transcription["lines"][0]["witness"]
    image_path = path.parent / "page-02.png"
    image_path.write_bytes(b"\x89PNG\r\n\x1a\nfixture trang 2")
    body_witness = {
        "path": str(image_path.relative_to(root)),
        "sha256": digest(image_path.read_bytes()),
        "pdf_page": 2,
    }
    transcription["ocr_lines_sha256"] = refs["lines"]["sha256"]
    transcription["lines"] = [
        *[
            {
                "page": 1,
                "line": row["line"],
                "original": row["text"],
                "text": row["text"],
                "witness": witness,
            }
            for row in prefix
        ],
        *[{**row, "page": 2, "witness": body_witness} for row in transcription["lines"]],
    ]
    if attached:
        for row in transcription["lines"]:
            if (row["page"], row["line"]) == (2, 1):
                row["text"] = "Điều 1. Phạm vi điều chỉnh."
            elif (row["page"], row["line"]) == (2, 3):
                row["text"] = "Điều 99 Bộ luật Lao động được dẫn chiếu."
    path.write_bytes(canonical(transcription))
    spec["transcription"]["sha256"] = digest(path.read_bytes())
    spec["main_body_pages"] = {"start": 2, "end": 2}
    spec["identity_anchor"]["page"] = spec["appendix_anchor"]["page"] = 2
    if attached:
        spec["document_structure"] = "ATTACHED_ARTICLES"
        del spec["appendix_anchor"]
    return spec


def test_appendix_page_range_keeps_full_pdf_offsets_and_gold_roundtrip(tmp_path, monkeypatch):
    from scripts.kaggle import kaggle_evaluation

    dataset, pack_path, pack = _fixture(tmp_path)
    spec = _appendix_range_fixture(tmp_path)
    source = load_pdf_source(spec, tmp_path)
    body_spans = [
        (left, right) for left, right, position in source["line_spans"] if position[0] == 2
    ]
    assert 0 < source["body_start"] == body_spans[0][0]
    assert source["body_end"] == body_spans[-1][1] < len(source["text"])
    assert source["text"].count(spec["identity_anchor"]["quote"]) == 2
    assert source["text"].count(spec["appendix_anchor"]["quote"]) == 2
    assert source["headings"] == [] and source["paragraphs"]
    assert all(
        source["body_start"] <= left < right <= source["body_end"]
        for left, right in source["paragraphs"]
    )
    before_text = "Điều 1. Nội dung trước phạm vi."
    before = source["text"].index(before_text)
    assert (1, 2) in source["transcribed_lines"]
    for left, right in [
        (before, before + len(before_text)),
        (source["body_start"] - 1, source["body_start"] + 1),
        (source["body_end"] - 1, source["body_end"] + 1),
        (source["body_end"] + 1, len(source["text"])),
    ]:
        with pytest.raises(ValueError, match="phiên chép"):
            check_pdf_span(source, left, right)
    pack["sources"] = {"s": spec}
    for clause in pack["clauses"].values():
        clause["article_key"] = None
    pack_path.write_bytes(canonical(pack))
    output = tmp_path / "expand/gold"
    build_source_gold(dataset, pack_path, tmp_path, output)
    assert verify_source_gold(output, dataset, tmp_path)["valid"]
    clause = strict_json((output / "clauses.json").read_bytes())["b"]
    assert _source_text(clause, tmp_path)[0] == "Hai kết quả khác nhau tùy tình tiết."
    assert clause["source"]["sha256"] == spec["sha256"]
    assert clause["source_span"]["start"] >= source["body_start"]
    forged = {
        **clause,
        "text": before_text,
        "source_span": {"start": before, "end": before + len(before_text)},
    }
    with pytest.raises(ValueError, match="phiên chép"):
        _source_text(forged, tmp_path)
    _sources, bank, gaps = _bank({"sources": {"s": spec}}, tmp_path)
    assert bank and not gaps
    assert all(
        "trước phạm vi" not in row["text"] and row["article_key"] is None for row in bank.values()
    )
    monkeypatch.setattr(kaggle_evaluation, "ROOT", tmp_path)
    files = {}
    kaggle_evaluation._package_primary_source(files, spec)
    assert set(files) == {ref["path"] for ref in pdf_source_files(spec, tmp_path)}
    remote = tmp_path / "remote"
    for name, raw in files.items():
        path = remote / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(raw)
    assert load_pdf_source(spec, remote) == source
    pack["clauses"]["a"]["text"] = before_text
    pack_path.write_bytes(canonical(pack))
    with pytest.raises(ValueError, match="phiên chép"):
        build_source_gold(dataset, pack_path, tmp_path, tmp_path / "invalid")


@pytest.mark.parametrize(
    "change",
    [
        "zero",
        "bool",
        "reversed",
        "past_end",
        "identity",
        "label",
        "unproven",
        "articles",
        "unnumbered",
    ],
)
def test_appendix_range_rejects_invalid_bounds_or_anchors_outside_start(tmp_path, change):
    spec = _appendix_range_fixture(tmp_path)
    if change == "zero":
        spec["main_body_pages"]["start"] = 0
    elif change == "bool":
        spec["main_body_pages"]["start"] = True
    elif change == "reversed":
        spec["main_body_pages"]["end"] = 1
    elif change == "past_end":
        spec["main_body_pages"]["end"] = 4
    elif change in ("identity", "label"):
        spec["identity_anchor" if change == "identity" else "appendix_anchor"]["page"] = 1
    elif change == "unproven":
        path = tmp_path / spec["transcription"]["path"]
        value = strict_json(path.read_bytes())
        value["lines"] = [row for row in value["lines"] if (row["page"], row["line"]) != (2, 0)]
        path.write_bytes(canonical(value))
        spec["transcription"]["sha256"] = digest(path.read_bytes())
    else:
        spec["document_structure"] = "ARTICLES" if change == "articles" else "UNNUMBERED_BODY"
    with pytest.raises(ValueError):
        load_pdf_source(spec, tmp_path)


def test_attached_articles_range_roundtrips_gold_with_parent_article_identity(tmp_path):
    dataset, pack_path, pack = _fixture(tmp_path)
    spec = _appendix_range_fixture(tmp_path, attached=True)
    source = load_pdf_source(spec, tmp_path)
    assert "appendix_anchor" not in spec
    assert source["number"] == "595/QĐ-BHXH"
    assert [label for label, _start in source["headings"]] == ["1", "2"]
    assert source["body_start"] > 0
    assert all(
        source["body_start"] <= start < source["body_end"] for _label, start in source["headings"]
    )
    pack["sources"] = {"s": spec}
    for clause in pack["clauses"].values():
        clause["article_key"] = clause["article_key"].replace("38/2022/NĐ-CP", "595/QĐ-BHXH")
    pack_path.write_bytes(canonical(pack))
    output = tmp_path / "expand/gold"
    build_source_gold(dataset, pack_path, tmp_path, output)
    assert verify_source_gold(output, dataset, tmp_path)["valid"]
    clauses = strict_json((output / "clauses.json").read_bytes())
    assert clauses["a"]["article_key"] == "595/QĐ-BHXH::article:1"
    assert clauses["b"]["article_key"] == "595/QĐ-BHXH::article:2"
    assert _source_text(clauses["b"], tmp_path)[0] == "Hai kết quả khác nhau tùy tình tiết."
    _sources, bank, gaps = _bank({"sources": {"s": spec}}, tmp_path)
    assert bank and not gaps
    assert {row["article_key"] for row in bank.values()} == {
        "595/QĐ-BHXH::article:1",
        "595/QĐ-BHXH::article:2",
    }
    before = source["text"].index("Điều 3. Nội dung trước phạm vi.")
    with pytest.raises(ValueError, match="phiên chép"):
        check_pdf_span(source, before, source["body_start"])


@pytest.mark.parametrize(
    "change",
    [
        "unproven",
        "missing_images",
        "wrong_parent",
        "plain_number",
        "early_identity",
        "late_identity",
        "duplicate",
        "no_articles",
    ],
)
def test_attached_articles_range_requires_grounded_parent_and_unique_body_articles(
    tmp_path, change
):
    spec = _appendix_range_fixture(tmp_path, attached=True)
    path = tmp_path / spec["transcription"]["path"]
    value = strict_json(path.read_bytes())
    if change == "unproven":
        value["lines"] = [row for row in value["lines"] if (row["page"], row["line"]) != (2, 0)]
    elif change == "missing_images":
        del spec["transcription"]
    elif change == "wrong_parent":
        spec["document_number"] = "596/QĐ-BHXH"
    elif change == "early_identity":
        spec["identity_anchor"]["page"] = 1
    else:
        for row in value["lines"]:
            if change == "plain_number" and (row["page"], row["line"]) == (2, 0):
                row["text"] = "Số: 595/QĐ-BHXH"
            elif change == "late_identity" and (row["page"], row["line"]) == (2, 0):
                row["text"] = "Điều 3. Nội dung đứng trước identity."
            elif change == "late_identity" and (row["page"], row["line"]) == (2, 2):
                row["text"] = spec["identity_anchor"]["quote"]
            elif change == "duplicate" and (row["page"], row["line"]) == (2, 4):
                row["text"] = "Điều 1. Tiêu đề trùng trong range."
            elif change == "no_articles" and row["page"] == 2 and row["line"] in (1, 4):
                row["text"] = "Nội dung không có tiêu đề Điều."
        if change == "late_identity":
            # Tọa độ gốc vẫn phải trỏ đúng dòng OCR trước khi kiểm thứ tự identity.
            spec["identity_anchor"].update(line=2, quote="Một điều kiện áp dụng phải được giữ.")
    if "transcription" in spec:
        path.write_bytes(canonical(value))
        spec["transcription"]["sha256"] = digest(path.read_bytes())
    with pytest.raises(ValueError):
        load_pdf_source(spec, tmp_path)


@pytest.mark.parametrize(
    "invalid", [None, "extractor", "native_status", "fallback", "pagecount", "ocr", "status"]
)
def test_native_pdf_uses_its_own_extractor_receipt_and_same_image_contract(
    tmp_path, monkeypatch, invalid
):
    from scripts.kaggle import kaggle_evaluation

    dataset, pack_path, pack = _fixture(tmp_path)
    spec = _appendix_fixture(tmp_path)
    spec["source_format"] = "PRIMARY_PDF_NATIVE"
    receipt_path = tmp_path / spec["extraction"]["receipt"]["path"]
    receipt = strict_json(receipt_path.read_bytes())
    receipt.pop("ocr")
    receipt.update(
        extractor="pdftohtml",
        native_text_quality={"status": "NATIVE_TEXT", "fallback_reason": None, "page_count": 2},
        pdf_pages={"page_count": 2, "empty_pages": []},
    )
    if invalid == "extractor":
        receipt["extractor"] = "pdftohtml+tesseract"
    elif invalid == "native_status":
        receipt["native_text_quality"]["status"] = "SUSPECT_ENCODING"
    elif invalid == "fallback":
        receipt["native_text_quality"]["fallback_reason"] = "FORCED_OCR"
    elif invalid == "pagecount":
        receipt["native_text_quality"]["page_count"] = 3
    elif invalid == "ocr":
        receipt["ocr"] = {"page_count": 2, "empty_pages": []}
    receipt_path.write_bytes(canonical(receipt))
    spec["extraction"]["receipt"]["sha256"] = digest(receipt_path.read_bytes())
    execution_path = tmp_path / spec["extraction"]["execution"]["path"]
    execution = strict_json(execution_path.read_bytes())
    execution["status"] = "OFFICIAL_PDF_NATIVE_FINISHED_NOT_GOLD"
    if invalid == "status":
        execution["status"] = "OFFICIAL_PDF_OCR_FINISHED_NOT_GOLD"
    execution["outputs_sha256"][receipt_path.name] = spec["extraction"]["receipt"]["sha256"]
    execution_path.write_bytes(canonical(execution))
    spec["extraction"]["execution"]["sha256"] = digest(execution_path.read_bytes())
    if invalid:
        with pytest.raises(ValueError):
            load_pdf_source(spec, tmp_path)
        return
    assert load_pdf_source(spec, tmp_path)["headings"] == []
    pack["sources"] = {"s": spec}
    for clause in pack["clauses"].values():
        clause["article_key"] = None
    pack_path.write_bytes(canonical(pack))
    build_source_gold(dataset, pack_path, tmp_path, tmp_path / "expand/gold")
    assert verify_source_gold(tmp_path / "expand/gold", dataset, tmp_path)["valid"]
    clause = strict_json((tmp_path / "expand/gold/clauses.json").read_bytes())["b"]
    assert _source_text(clause, tmp_path)[0] == "Hai kết quả khác nhau tùy tình tiết."
    assert _bank({"sources": {"s": spec}}, tmp_path)[1]
    monkeypatch.setattr(kaggle_evaluation, "ROOT", tmp_path)
    files = {}
    kaggle_evaluation._package_primary_source(files, spec)
    assert set(files) == {ref["path"] for ref in pdf_source_files(spec, tmp_path)}
    del spec["transcription"]
    with pytest.raises(ValueError, match="ảnh nguồn"):
        load_pdf_source(spec, tmp_path)


def test_appendix_gold_binding_author_and_transport_keep_parent_identity(tmp_path, monkeypatch):
    from scripts.kaggle import kaggle_evaluation

    dataset, pack_path, pack = _fixture(tmp_path)
    spec = _appendix_fixture(tmp_path)
    source = load_pdf_source(spec, tmp_path)
    assert source["number"] == "38/2022/NĐ-CP" and source["headings"] == []
    pack["sources"] = {"s": spec}
    for clause in pack["clauses"].values():
        clause["article_key"] = None
    pack_path.write_bytes(canonical(pack))
    output = tmp_path / "expand/gold"
    build_source_gold(dataset, pack_path, tmp_path, output)
    assert verify_source_gold(output, dataset, tmp_path)["valid"]
    clause = strict_json((output / "clauses.json").read_bytes())["b"]
    assert _source_text(clause, tmp_path)[0] == "Hai kết quả khác nhau tùy tình tiết."
    _sources, bank, _gaps = _bank({"sources": {"s": spec}}, tmp_path)
    assert bank and all(c["article_key"] is None for c in bank.values())
    pack["clauses"]["b"]["article_key"] = "38/2022/NĐ-CP::article:2"
    pack_path.write_bytes(canonical(pack))
    with pytest.raises(ValueError, match="Điều"):
        build_source_gold(dataset, pack_path, tmp_path, tmp_path / "invalid")
    monkeypatch.setattr(kaggle_evaluation, "ROOT", tmp_path)
    files = {}
    kaggle_evaluation._package_primary_source(files, spec)
    remote = tmp_path / "remote"
    for name, raw in files.items():
        path = remote / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(raw)
    assert load_pdf_source(spec, remote)["text"] == source["text"]


@pytest.mark.parametrize(
    "change", ["no_parent", "wrong_parent", "no_label", "wrong_label", "no_images", "late_label"]
)
def test_appendix_requires_parent_reference_label_and_image_proof(tmp_path, change):
    spec = _appendix_fixture(tmp_path)
    if change == "no_parent":
        spec["document_structure"] = "ARTICLES"
    elif change == "wrong_parent":
        spec["document_number"] = "8/2022/NĐ-CP"
    elif change == "no_label":
        del spec["appendix_anchor"]
    elif change == "wrong_label":
        spec["appendix_anchor"]["quote"] = "PHỤ LỤC III"
    elif change == "no_images":
        del spec["transcription"]
    else:
        spec["appendix_anchor"] = {"page": 2, "line": 0, "quote": "Phụ lục"}
    with pytest.raises(ValueError):
        load_pdf_source(spec, tmp_path)


def test_explicit_unnumbered_pdf_roundtrips_gold_binding_and_author(tmp_path):
    dataset, pack_path, pack = _fixture(tmp_path)
    spec = _pdf_fixture(tmp_path, number="2210/BYT-TCCB", unnumbered=True)
    spec["document_structure"] = "UNNUMBERED_BODY"
    source = load_pdf_source(spec, tmp_path)
    assert source["headings"] == [] and source["paragraphs"]
    pack["sources"] = {"s": spec}
    for clause in pack["clauses"].values():
        clause["article_key"] = None
    pack_path.write_bytes(canonical(pack))
    output = tmp_path / "expand/gold"
    build_source_gold(dataset, pack_path, tmp_path, output)
    assert verify_source_gold(output, dataset, tmp_path)["valid"]
    clause = strict_json((output / "clauses.json").read_bytes())["b"]
    assert _source_text(clause, tmp_path)[0] == "Hai kết quả khác nhau tùy tình tiết."
    sources, bank, gaps = _bank({"sources": {"letter": spec}}, tmp_path)
    assert set(sources) == {"letter"} and not gaps and bank
    assert all(row["article_key"] is None for row in bank.values())


@pytest.mark.parametrize("change", ["undeclared", "article_present", "unknown_structure"])
def test_unnumbered_pdf_requires_explicit_structure_and_no_article_headings(tmp_path, change):
    spec = _pdf_fixture(tmp_path, unnumbered=change == "undeclared")
    if change != "undeclared":
        spec["document_structure"] = (
            "INVALID" if change == "unknown_structure" else "UNNUMBERED_BODY"
        )
    with pytest.raises(ValueError):
        load_pdf_source(spec, tmp_path)


def test_pdf_source_preserves_ocr_and_excludes_inline_reference_and_appendix(tmp_path):
    spec = _pdf_fixture(tmp_path)
    before = (tmp_path / spec["extraction"]["lines"]["path"]).read_bytes()
    source = load_pdf_source(spec, tmp_path)
    assert [label for label, _start in source["headings"]] == ["1", "2"]
    assert "Hai kết quả" in source["text"] and "Hải kết quả" not in source["text"]
    assert source["text"].index("Phụ lục") > source["body_end"]
    assert (tmp_path / spec["extraction"]["lines"]["path"]).read_bytes() == before
    with pytest.raises(ValueError, match="phiên chép"):
        check_pdf_span(source, source["text"].index("Phụ lục"), len(source["text"]))


def test_pdf_gold_roundtrip_and_source_binding_use_same_transcribed_bytes(tmp_path):
    dataset, pack_path, pack = _fixture(tmp_path)
    spec = _pdf_fixture(tmp_path)
    pack["sources"] = {"s": spec}
    pack_path.write_bytes(canonical(pack))
    output = tmp_path / "expand/gold"
    build_source_gold(dataset, pack_path, tmp_path, output)
    assert verify_source_gold(output, dataset, tmp_path)["valid"]
    clauses = strict_json((output / "clauses.json").read_bytes())
    text, binding = _source_text(clauses["b"], tmp_path)
    assert text == "Hai kết quả khác nhau tùy tình tiết."
    assert binding["sha256"] == spec["sha256"]
    assert (
        binding["source_content_sha256"] == load_pdf_source(spec, tmp_path)["source_content_sha256"]
    )


def test_history_gold_and_author_bank_share_the_pdf_source_contract(tmp_path):
    from labor_law_rag.evaluation import source_history
    from tests.integration.test_source_history import _fixture as history_fixture

    pack = history_fixture(tmp_path)
    spec = _pdf_fixture(tmp_path)
    pack["sources"]["new"] = spec
    pack["clauses"]["new0"]["text"] = "Hai kết quả khác nhau tùy tình tiết."
    clauses, labels, _queries = source_history._derive(pack, tmp_path)
    assert clauses["new0"]["source"]["sha256"] == spec["sha256"]
    assert labels[0]["issues"][0]["stages"][-1]["end_status"] == "UNKNOWN"
    sources, bank, gaps = _bank({"sources": {"new": spec}}, tmp_path)
    assert not gaps and set(sources) == {"new"}
    assert {row["article_key"] for row in bank.values()} == {
        "38/2022/NĐ-CP::article:1",
        "38/2022/NĐ-CP::article:2",
    }


def test_untranscribed_pdf_is_a_source_gap_and_cannot_become_gold(tmp_path):
    dataset, pack_path, pack = _fixture(tmp_path)
    spec = _pdf_fixture(tmp_path)
    del spec["transcription"]
    sources, clauses, gaps = _bank({"sources": {"s": spec}}, tmp_path)
    assert not sources and not clauses
    assert gaps[0]["reason"] == "PDF_TEXT_NOT_TRANSCRIBED_FROM_SOURCE_IMAGES"
    pack["sources"] = {"s": spec}
    pack_path.write_bytes(canonical(pack))
    with pytest.raises(ValueError, match="phiên chép"):
        build_source_gold(dataset, pack_path, tmp_path, tmp_path / "expand/gold")


@pytest.mark.parametrize(
    "change", ["identity", "body", "raw_checksum", "execution_checksum", "traversal"]
)
def test_pdf_rejects_wrong_identity_body_or_input(tmp_path, change):
    spec = _pdf_fixture(tmp_path)
    if change == "identity":
        spec["document_number"] = "8/2022/NĐ-CP"
    elif change == "body":
        spec["main_body_pages"]["end"] = 0
    elif change == "raw_checksum":
        spec["sha256"] = "0" * 64
    elif change == "execution_checksum":
        spec["extraction"]["execution"]["sha256"] = "0" * 64
    else:
        spec["extraction"]["lines"]["path"] = "../outside"
    with pytest.raises(ValueError):
        load_pdf_source(spec, tmp_path)


@pytest.mark.parametrize("change", ["original", "witness_page", "duplicate", "future_line"])
def test_pdf_rejects_unbound_transcription(tmp_path, change):
    spec = _pdf_fixture(tmp_path)
    path = tmp_path / spec["transcription"]["path"]
    value = strict_json(path.read_bytes())
    if change == "original":
        value["lines"][0]["original"] = "Không có trong OCR"
    elif change == "witness_page":
        value["lines"][0]["witness"]["pdf_page"] = 2
    elif change == "duplicate":
        value["lines"].append(copy.deepcopy(value["lines"][0]))
    else:
        value["lines"][0]["line"] = 999
    path.write_bytes(canonical(value))
    spec["transcription"]["sha256"] = digest(path.read_bytes())
    with pytest.raises(ValueError):
        load_pdf_source(spec, tmp_path)


def test_pdf_transport_keeps_raw_ocr_transcription_and_image_witnesses(tmp_path, monkeypatch):
    from scripts.kaggle import kaggle_evaluation

    spec = _pdf_fixture(tmp_path)
    monkeypatch.setattr(kaggle_evaluation, "ROOT", tmp_path)
    files = {}
    assert kaggle_evaluation._package_primary_source(files, spec) == spec["path"]
    assert set(files) == {ref["path"] for ref in pdf_source_files(spec, tmp_path)}
    remote = tmp_path / "remote"
    for name, raw in files.items():
        path = remote / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(raw)
    assert load_pdf_source(spec, remote)["text"] == load_pdf_source(spec, tmp_path)["text"]
