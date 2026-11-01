"""Đọc OCR PDF đã khóa, giữ tọa độ nguồn và ranh giới thân văn bản đã khai báo."""

from __future__ import annotations

import re
import unicodedata
from pathlib import Path

from labor_law_rag.indexing.metadata import normalize_reference_key
from labor_law_rag.parsing.structure import _heading

from .cohort_sources import checked_bytes, digest, strict_json

PDF_SOURCE_FORMATS = ("PRIMARY_PDF_OCR", "PRIMARY_PDF_NATIVE")


def pdf_source_files(spec, project_root):
    """Liệt kê đúng các phụ thuộc producer mà verifier và transport phải cùng giữ."""
    extraction = spec.get("extraction")
    if (
        spec.get("source_format") not in PDF_SOURCE_FORMATS
        or spec.get("locator") != "pdf"
        or not isinstance(extraction, dict)
        or set(extraction) != {"receipt", "lines", "execution", "implementation"}
    ):
        raise ValueError("Mô tả PDF thiếu format hoặc phụ thuộc đã khóa")
    references = [spec, *extraction.values()]
    if "transcription" in spec:
        references.append(spec["transcription"])
    for ref in references:
        if (
            not isinstance(ref, dict)
            or not isinstance(ref.get("path"), str)
            or not ref["path"]
            or not isinstance(ref.get("sha256"), str)
            or re.fullmatch(r"[0-9a-f]{64}", ref["sha256"]) is None
        ):
            raise ValueError("Phụ thuộc PDF thiếu path hoặc SHA-256")
    if "transcription" in spec:
        transcription = strict_json(_read(spec["transcription"], project_root))
        if not isinstance(transcription, dict) or not isinstance(transcription.get("lines"), list):
            raise ValueError("Phiên chép PDF sai schema")
        for row in transcription["lines"]:
            if not isinstance(row, dict) or not isinstance(row.get("witness"), dict):
                raise TypeError("Phiên chép thiếu ảnh trang nguồn")
            witness = row["witness"]
            if (
                not isinstance(witness.get("path"), str)
                or not witness["path"]
                or not isinstance(witness.get("sha256"), str)
                or re.fullmatch(r"[0-9a-f]{64}", witness["sha256"]) is None
            ):
                raise ValueError("Ảnh nguồn phiên chép thiếu path hoặc checksum")
            references.append(witness)
    unique = {}
    for ref in references:
        if ref["path"] in unique and unique[ref["path"]] != ref:
            raise ValueError("Phụ thuộc PDF trùng path nhưng khác mô tả")
        unique[ref["path"]] = ref
    return list(unique.values())


def _read(ref, root):
    path = Path(ref["path"])
    root = Path(root).resolve()
    if path.is_absolute() or ".." in path.parts or "baseline" in path.parts:
        raise ValueError("Phụ thuộc PDF phải là đường dẫn tương đối trong project expand")
    current = root
    for part in path.parts:
        current = current / part
        if current.is_symlink():
            raise ValueError("Phụ thuộc PDF không được đi qua symlink")
    if not current.is_file():
        raise ValueError("Thiếu phụ thuộc PDF: " + ref["path"])
    raw = current.read_bytes()
    if digest(raw) != ref["sha256"]:
        raise ValueError("Phụ thuộc PDF sai checksum: " + ref["path"])
    return raw


def _identity(value):
    value = unicodedata.normalize("NFKD", value.replace("Đ", "D").replace("đ", "d"))
    return "".join(c for c in value if not unicodedata.combining(c) and not c.isspace()).upper()


def load_pdf_source(spec, project_root):
    """Kiểm bytes/provenance OCR; không chạy lại OCR hoặc chứng nhận diễn giải pháp lý."""
    references = pdf_source_files(spec, project_root)
    contents = {ref["path"]: _read(ref, project_root) for ref in references}
    raw, descriptor = checked_bytes(spec, Path(project_root))
    if not raw.startswith(b"%PDF-"):
        raise ValueError("Raw PDF sai định dạng")
    refs = spec["extraction"]
    receipt = strict_json(contents[refs["receipt"]["path"]])
    execution = strict_json(contents[refs["execution"]["path"]])
    native = spec["source_format"] == "PRIMARY_PDF_NATIVE"
    expected_status = (
        "OFFICIAL_PDF_NATIVE_FINISHED_NOT_GOLD" if native else "OFFICIAL_PDF_OCR_FINISHED_NOT_GOLD"
    )
    if (
        not isinstance(receipt, dict)
        or not isinstance(execution, dict)
        or execution.get("status") != expected_status
        or execution.get("namespace") != "expand"
        or execution.get("input_sha256", {}).get("input.pdf") != spec["sha256"]
        or execution.get("input_sha256", {}).get("source_text.py")
        != refs["implementation"]["sha256"]
        or receipt.get("raw_artifact_sha256") != spec["sha256"]
    ):
        raise ValueError("Receipt OCR khác raw PDF hoặc implementation đã khóa")
    producer_dir = Path(refs["execution"]["path"]).parent
    for name in ("receipt", "lines", "implementation"):
        relative = Path(refs[name]["path"]).relative_to(producer_dir).as_posix()
        if execution.get("outputs_sha256", {}).get(relative) != refs[name]["sha256"]:
            raise ValueError("Phụ thuộc OCR không nằm trong cùng output producer")
    lines = [strict_json(line) for line in contents[refs["lines"]["path"]].splitlines()]
    ocr = receipt.get("pdf_pages" if native else "ocr", {})
    if not isinstance(ocr, dict):
        raise TypeError("Receipt thiếu kiểm kê trang PDF")
    page_count = ocr.get("page_count")
    quality = receipt.get("native_text_quality", {})
    if native and (
        receipt.get("extractor") != "pdftohtml"
        or not isinstance(quality, dict)
        or quality.get("status") != "NATIVE_TEXT"
        or quality.get("fallback_reason") is not None
        or quality.get("page_count") != page_count
        or "ocr" in receipt
    ):
        raise ValueError("PDF native thiếu extractor/chất lượng text gốc hoặc lẫn receipt OCR")
    if (
        type(page_count) is not int
        or page_count < 1
        or not lines
        or receipt.get("line_count") != len(lines)
    ):
        raise ValueError("OCR thiếu số trang hoặc dòng")
    seen, previous = set(), (0, -1)
    for index, row in enumerate(lines):
        if (
            not isinstance(row, dict)
            or type(row.get("global_line")) is not int
            or row["global_line"] != index
            or type(row.get("page")) is not int
            or not 1 <= row["page"] <= page_count
            or type(row.get("line")) is not int
            or row["line"] < 0
            or not isinstance(row.get("text"), str)
            or not row["text"].strip()
        ):
            raise ValueError("Dòng OCR sai tọa độ hoặc nội dung")
        position = (row["page"], row["line"])
        if position in seen or position <= previous:
            raise ValueError("Dòng OCR trùng hoặc đảo thứ tự")
        seen.add(position)
        previous = position
    empty = ocr.get("empty_pages")
    if (
        not isinstance(empty, list)
        or any(type(p) is not int for p in empty)
        or len(empty) != len(set(empty))
        or set(empty) & {r["page"] for r in lines}
        or {r["page"] for r in lines} | set(empty) != set(range(1, page_count + 1))
    ):
        raise ValueError("OCR không giải trình đủ mọi trang")
    text = "\n".join(row["text"] for row in lines)
    if digest(text.encode()) != receipt.get("source_content_sha256"):
        raise ValueError("Text OCR sai checksum")
    structure = spec.get("document_structure", "ARTICLES")
    if structure not in ("ARTICLES", "UNNUMBERED_BODY", "APPENDIX", "ATTACHED_ARTICLES"):
        raise ValueError("Cấu trúc thân PDF chưa được hỗ trợ")
    attached = structure in ("APPENDIX", "ATTACHED_ARTICLES")
    body = spec.get("main_body_pages", {})
    if (
        not isinstance(body, dict)
        or set(body) != {"start", "end"}
        or type(body["start"]) is not int
        or type(body["end"]) is not int
        or not 1 <= body["start"] <= body["end"] <= page_count
        or (not attached and body["start"] != 1)
    ):
        raise ValueError("Thiếu phạm vi trang thân văn bản đã khóa")
    anchor = spec.get("identity_anchor", {})
    if (
        not isinstance(anchor, dict)
        or type(anchor.get("page")) is not int
        or type(anchor.get("line")) is not int
    ):
        raise ValueError("Anchor identity thiếu tọa độ PDF")
    identity = [r for r in lines if r["page"] == anchor["page"] and r["line"] == anchor["line"]]
    number = spec.get("document_number")
    if (
        not isinstance(number, str)
        or not number.strip()
        or len(identity) != 1
        or identity[0]["page"] != body["start"]
        or identity[0]["text"] != anchor.get("quote")
    ):
        raise ValueError("Identity PDF không gắn đúng dòng OCR gốc")
    transcribed = set()
    if "transcription" in spec:
        transcription = strict_json(contents[spec["transcription"]["path"]])
        if (
            transcription.get("schema_version") != 1
            or transcription.get("namespace") != "expand"
            or transcription.get("raw_artifact_sha256") != spec["sha256"]
            or transcription.get("ocr_lines_sha256") != refs["lines"]["sha256"]
            or transcription.get("method") != "SOURCE_IMAGE_TRANSCRIPTION"
        ):
            raise ValueError("Phiên chép khác raw PDF hoặc OCR đã khóa")
        by_position = {(r["page"], r["line"]): r for r in lines}
        for entry in transcription["lines"]:
            position = (entry.get("page"), entry.get("line"))
            if any(type(v) is not int for v in position):
                raise ValueError("Dòng phiên chép sai tọa độ")
            row = by_position.get(position)
            if (
                any(type(v) is not int for v in position)
                or row is None
                or position in transcribed
                or row["page"] > body["end"]
                or entry.get("original") != row["text"]
                or not isinstance(entry.get("text"), str)
                or not entry["text"].strip()
                or "\n" in entry["text"]
                or "\r" in entry["text"]
                or entry["witness"].get("pdf_page") != row["page"]
                or not contents[entry["witness"]["path"]].startswith(b"\x89PNG\r\n\x1a\n")
            ):
                raise ValueError("Dòng phiên chép không gắn đúng OCR và ảnh trang nguồn")
            row["text"] = entry["text"]
            transcribed.add(position)
        text = "\n".join(row["text"] for row in lines)
    prefix = (
        r"\(?\s*(?:Ban hành kèm theo|Kèm theo)\s+(?:Thông tư|Quyết định)\s+số\s*"
        if attached
        else r"Số\s*:\s*"
    )
    number_match = re.search(
        prefix + r"(\d[\d\s]*/\s*(?:\d{4}/\s*)?[^\s,;/)]+)", identity[0]["text"], re.IGNORECASE
    )
    if number_match is None or _identity(number) != _identity(number_match[1]):
        raise ValueError("Identity PDF không được chứng minh tại dòng đầu văn bản")
    if attached and (identity[0]["page"], identity[0]["line"]) not in transcribed:
        raise ValueError("Identity văn bản kèm theo chưa được chứng minh bằng ảnh nguồn")
    appendix = []
    if structure == "APPENDIX":
        label = spec.get("appendix_anchor", {})
        if (
            not isinstance(label, dict)
            or type(label.get("page")) is not int
            or type(label.get("line")) is not int
        ):
            raise ValueError("Phụ lục thiếu anchor tiêu đề")
        appendix = [r for r in lines if (r["page"], r["line"]) == (label["page"], label["line"])]
        if (
            len(appendix) != 1
            or label["page"] != body["start"]
            or appendix[0]["text"] != label.get("quote")
            or re.fullmatch(
                r"PHỤ LỤC\s+(?:[IVXLCDM]+|\d+[A-Z]?)", appendix[0]["text"], re.IGNORECASE
            )
            is None
            or any(
                (row["page"], row["line"]) not in transcribed for row in [identity[0], appendix[0]]
            )
        ):
            raise ValueError("Phụ lục chưa chứng minh tiêu đề và văn bản mẹ bằng ảnh nguồn")
    headings, boundaries, offsets, offset = [], [], [], 0
    for row in lines:
        offsets.append(offset)
        if body["start"] <= row["page"] <= body["end"]:
            value = row["text"].lstrip(" |_'\"`~")
            # Dẫn chiếu xuống dòng có dạng “Điều 4: mức đóng...” không mở Điều mới.
            colon_reference = re.match(r"Điều\s+\d+[a-zđ]?\s*:\s+(\S)", value, re.IGNORECASE)
            article = (
                _heading("ARTICLE", value)[0]
                if re.match(r"Điều\s+\d+[a-zđ]?\s*[.:]\s+", value, re.IGNORECASE)
                and not (colon_reference and colon_reference[1].islower())
                else None
            )
            if article:
                headings.append((article.casefold(), offset))
            if article or any(_heading(kind, value)[0] for kind in ("CLAUSE", "POINT")):
                boundaries.append(offset)
        offset += len(row["text"]) + 1
    body_indices = [i for i, r in enumerate(lines) if body["start"] <= r["page"] <= body["end"]]
    if not body_indices:
        raise ValueError("Phạm vi trang thân PDF không có dòng nội dung")
    body_start = offsets[body_indices[0]]
    body_end = offsets[body_indices[-1]] + len(lines[body_indices[-1]]["text"])
    if structure == "UNNUMBERED_BODY" and headings:
        raise ValueError("Thân PDF khai báo không có Điều nhưng phát hiện tiêu đề Điều")
    if structure in ("ARTICLES", "ATTACHED_ARTICLES") and (
        not headings
        or offsets[identity[0]["global_line"]] >= headings[0][1]
        or len({label for label, _offset in headings}) != len(headings)
    ):
        raise ValueError("Không xác lập được ranh giới Điều sau header PDF")
    if (
        structure == "APPENDIX"
        and headings
        and any(offsets[row["global_line"]] >= headings[0][1] for row in [identity[0], appendix[0]])
    ):
        raise ValueError("Identity và tiêu đề phụ lục phải đứng trước nội dung Điều trong mẫu")
    if structure == "APPENDIX":
        # Điều trong mẫu không phải Điều của văn bản mẹ; giữ ranh giới span để trích nguồn.
        headings = []
    starts = sorted({headings[0][1] if headings else body_start, *boundaries})
    paragraphs = [
        (start, end)
        for start, end in zip(starts, [*starts[1:], body_end], strict=True)
        if start < end
    ]
    return {
        "text": text,
        "headings": headings,
        "source": descriptor,
        "number": normalize_reference_key(number).upper(),
        "body_start": body_start,
        "body_end": body_end,
        "header_end": headings[0][1] if headings else body_end,
        "paragraphs": paragraphs,
        "source_content_sha256": digest(text.encode()),
        "line_spans": [
            (offsets[i], offsets[i] + len(r["text"]), (r["page"], r["line"]))
            for i, r in enumerate(lines)
        ],
        "transcribed_lines": transcribed,
    }


def check_pdf_span(source, start, end):
    """Chỉ nhận span đối chiếu ảnh trong đúng phạm vi thân văn bản hoặc phụ lục đã khai báo."""
    touched = [
        position for left, right, position in source["line_spans"] if left < end and start < right
    ]
    if (
        not source["body_start"] <= start < end <= source["body_end"]
        or not touched
        or any(position not in source["transcribed_lines"] for position in touched)
    ):
        raise ValueError("Span PDF chưa có phiên chép gắn ảnh nguồn trong thân văn bản")
