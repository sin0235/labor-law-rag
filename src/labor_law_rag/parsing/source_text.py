"""Đọc text nguồn theo locator mà không làm thay đổi raw artifact."""

from __future__ import annotations

import hashlib
import re
import subprocess
import unicodedata
import xml.etree.ElementTree as ET
from html.parser import HTMLParser
from pathlib import Path


class SourceTextError(ValueError):
    """Artifact nguồn không thể chuyển thành text có provenance."""


_PDF_LOCATOR = re.compile(r"^pdf\.pages\[(\d+)\]\.lines\[(\d+)\]$")
_POPPLER_VERSION = re.compile(r"pdftohtml version\s+(\S+)")


class _HtmlText(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self._ignored_depth = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in {"head", "script", "style", "template"}:
            self._ignored_depth += 1

    def handle_endtag(self, tag: str) -> None:
        if tag in {"head", "script", "style", "template"} and self._ignored_depth:
            self._ignored_depth -= 1

    def handle_data(self, data: str) -> None:
        if not self._ignored_depth:
            self.parts.append(data)


def visible_html_text(content: str) -> str:
    """Trả text nhìn thấy sau khi bỏ markup HTML và chuẩn hóa khoảng trắng."""

    parser = _HtmlText()
    parser.feed(content)
    parser.close()
    return " ".join(unicodedata.normalize("NFKC", "".join(parser.parts)).split())


def pdf_locator(page: int, line: int) -> str:
    return f"pdf.pages[{page}].lines[{line}]"


def _sha256(path: Path) -> str:
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def _poppler_version() -> str:
    try:
        result = subprocess.run(
            ["pdftohtml", "-v"],
            check=False,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=10,
        )
    except FileNotFoundError as error:
        raise SourceTextError("pdftohtml is required for PDF source extraction") from error
    match = _POPPLER_VERSION.search(f"{result.stdout}\n{result.stderr}")
    if match is None:
        raise SourceTextError("cannot determine pdftohtml version")
    return match.group(1)


def _parse_pdf_xml(xml_text: str) -> list[dict]:
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError as error:
        raise SourceTextError("pdftohtml returned invalid XML") from error

    lines: list[dict] = []
    for page in root.findall("page"):
        page_number = int(page.attrib["number"])
        fragments = []
        for node in page.findall("text"):
            text = "".join(node.itertext())
            if not text.strip():
                continue
            fragments.append(
                {
                    "top": float(node.attrib["top"]),
                    "left": float(node.attrib["left"]),
                    "width": float(node.attrib.get("width", 0)),
                    "height": float(node.attrib.get("height", 0)),
                    "text": text,
                    "bold_prefix": (
                        "".join(node[0].itertext())
                        if len(node) and node[0].tag == "b" and not (node.text or "").strip()
                        else ""
                    ),
                    "bold_text": "".join(
                        value for child in node.findall(".//b") for value in child.itertext()
                    ),
                }
            )
        fragments.sort(key=lambda item: (item["top"], item["left"]))
        rows: list[list[dict]] = []
        for fragment in fragments:
            if rows and abs(fragment["top"] - rows[-1][0]["top"]) <= 1:
                rows[-1].append(fragment)
            else:
                rows.append([fragment])
        for line_number, row in enumerate(rows):
            row.sort(key=lambda item: item["left"])
            parts = []
            for index, item in enumerate(row):
                if index:
                    previous = row[index - 1]
                    gap = item["left"] - previous["left"] - previous["width"]
                    # Heuristic theo chiều cao chữ; không tự suy diễn ranh giới cột/bảng.
                    if (
                        gap > 0.15 * max(item["height"], previous["height"])
                        and item["text"][0] not in ".,;:!?)]}"
                        and not previous["text"].endswith(("(", "[", "{"))
                    ):
                        parts.append(" ")
                parts.append(item["text"])
            text = " ".join("".join(parts).split())
            char_count = len(text)
            bold_count = sum(len(item["bold_text"]) for item in row)
            lines.append(
                {
                    "global_line": len(lines),
                    "page": page_number,
                    "line": line_number,
                    "text": text,
                    "top": min(item["top"] for item in row),
                    "left": min(item["left"] for item in row),
                    "width": max(item["left"] + item["width"] for item in row)
                    - min(item["left"] for item in row),
                    "height": max(item["height"] for item in row),
                    "bold_ratio": bold_count / char_count if char_count else 0.0,
                    "article_label_bold": bool(
                        re.match(
                            r"^\s*Điều\s+\d+[A-ZĐ]?\s*[.:]", row[0]["bold_prefix"], re.IGNORECASE
                        )
                    ),
                }
            )
    return lines


def extract_pdf_lines(path: Path, *, expected_sha256: str | None = None) -> tuple[list[dict], dict]:
    """Trích các dòng PDF, giữ page/line/bold để structure parser tự quyết định."""

    if not path.is_file():
        raise SourceTextError(f"PDF artifact does not exist: {path}")
    raw_sha256 = _sha256(path)
    if expected_sha256 is not None and raw_sha256 != expected_sha256:
        raise SourceTextError(f"PDF artifact checksum differs: {path}")
    version = _poppler_version()
    try:
        result = subprocess.run(
            ["pdftohtml", "-xml", "-i", "-stdout", str(path)],
            check=True,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="strict",
            timeout=300,
        )
    except FileNotFoundError as error:
        raise SourceTextError("pdftohtml is required for PDF source extraction") from error
    except subprocess.CalledProcessError as error:
        raise SourceTextError(f"pdftohtml failed for PDF artifact: {path}") from error
    except subprocess.TimeoutExpired as error:
        raise SourceTextError(f"pdftohtml timed out for PDF artifact: {path}") from error

    lines = _parse_pdf_xml(result.stdout)
    canonical_text = "\n".join(line["text"] for line in lines)
    return lines, {
        "extractor": "pdftohtml",
        "extractor_version": version,
        "raw_artifact_sha256": raw_sha256,
        "source_content_sha256": hashlib.sha256(canonical_text.encode()).hexdigest(),
        "line_count": len(lines),
    }


def resolve_source_locator(path: Path, locator: str, *, expected_sha256: str | None = None) -> str:
    match = _PDF_LOCATOR.fullmatch(locator)
    if match is None:
        raise ValueError(f"unsupported PDF locator: {locator}")
    page, line = map(int, match.groups())
    lines, _ = extract_pdf_lines(path, expected_sha256=expected_sha256)
    for item in lines:
        if item["page"] == page and item["line"] == line:
            return item["text"]
    raise ValueError(f"PDF locator does not exist: {locator}")
