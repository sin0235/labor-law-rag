"""Đọc text nguồn theo locator mà không làm thay đổi raw artifact."""

from __future__ import annotations

import csv
import hashlib
import io
import json
import os
import re
import subprocess
import tempfile
import unicodedata
import xml.etree.ElementTree as ET
from html.parser import HTMLParser
from pathlib import Path


class SourceTextError(ValueError):
    """Artifact nguồn không thể chuyển thành text có provenance."""


_PDF_LOCATOR = re.compile(r"^pdf\.pages\[(\d+)\]\.lines\[(\d+)\]$")
_POPPLER_VERSION = re.compile(r"pdftohtml version\s+(\S+)")
_OCR_CACHE_VERSION = 2
_OCR_CACHE_DIR = (
    Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache")) / "labor_law_rag" / "pdf_ocr"
)
_OCR_DPI = 300
_OCR_RENDER_BATCH_PAGES = 10
_OCR_LANGUAGE = "vie+eng"
_OCR_PSM = 6
_OCR_HEADING_REFINEMENT_VERSION = 15
_OCR_HEADING_REGION_PADDING_PX = 15
_OCR_HEADING_LABEL_PADDING_PX = 8
_OCR_HEADING_LABEL_DPI = 600
_OCR_HEADING_LABEL_READERS = (("eng", 7), ("vie", 7), ("vie+eng", 7))
_OCR_MIN_CHARS_PER_PAGE = 100
_NATIVE_QUALITY_MIN_LETTERS_PER_PAGE = 100
_NATIVE_QUALITY_MIN_TILDE_RATIO = 0.005
_NATIVE_QUALITY_MAX_DIACRITIC_RATIO = 0.08
_NATIVE_QUALITY_MIN_SUSPICIOUS_PAGE_RATIO = 0.2
_ATTACHED_TILDE = re.compile(r"(?<=[A-Za-z])~|~(?=[A-Za-z])")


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


def project_source_segments(node: dict, start: int, end: int) -> list[dict]:
    """Cắt span trong text chuẩn hóa thành các đoạn nguồn, giữ đúng hệ tọa độ."""
    content = node.get("direct_content")
    if (
        not isinstance(content, str)
        or type(start) is not int
        or type(end) is not int
        or not 0 <= start < end <= len(content)
    ):
        raise SourceTextError("invalid normalized source span")
    segments = node.get("direct_content_segments") or []
    if not segments:
        return []
    projected = []
    cursor = start
    for segment in segments:
        left, right = segment.get("start"), segment.get("end")
        if (
            type(left) is not int
            or type(right) is not int
            or not 0 <= left < right <= len(content)
            or not isinstance(segment.get("locator"), str)
        ):
            raise SourceTextError("invalid source segment")
        if right <= start or left >= end:
            continue
        lower, upper = max(start, left), min(end, right)
        if lower < cursor or content[cursor:lower] not in {"", " "}:
            raise SourceTextError("source segments do not cover the span")
        part = {"start": lower, "end": upper, "locator": segment["locator"]}
        if "source_start" in segment or "source_end" in segment:
            source_start, source_end = segment.get("source_start"), segment.get("source_end")
            if (
                type(source_start) is not int
                or type(source_end) is not int
                or source_start < 0
                or source_end - source_start != right - left
            ):
                raise SourceTextError("invalid source element offsets")
            part.update(
                source_start=source_start + lower - left, source_end=source_start + upper - left
            )
        projected.append(part)
        cursor = upper
    if not projected or content[cursor:end] not in {"", " "}:
        raise SourceTextError("source segments do not cover the span")
    return projected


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


def _pdf_page_count(xml_text: str) -> int:
    try:
        return len(ET.fromstring(xml_text).findall("page"))
    except ET.ParseError as error:
        raise SourceTextError("pdftohtml returned invalid XML") from error


def _tesseract_version() -> str:
    try:
        result = subprocess.run(
            ["tesseract", "--version"],
            check=True,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=10,
        )
    except FileNotFoundError as error:
        raise SourceTextError("tesseract is required for PDF OCR fallback") from error
    except subprocess.CalledProcessError as error:
        raise SourceTextError("cannot determine tesseract version") from error
    except subprocess.TimeoutExpired as error:
        raise SourceTextError("tesseract version check timed out") from error
    match = re.search(r"^tesseract\s+(\S+)", f"{result.stdout}\n{result.stderr}", re.MULTILINE)
    if match is None:
        raise SourceTextError("cannot determine tesseract version")
    return match.group(1)


def _ocr_pdf_lines(path: Path, page_count: int) -> tuple[list[dict], list[int], list[dict]]:
    try:
        with tempfile.TemporaryDirectory(prefix="labor-law-pdf-ocr-") as directory:
            prefix = Path(directory) / "page"
            for first_page in range(1, page_count + 1, _OCR_RENDER_BATCH_PAGES):
                last_page = min(first_page + _OCR_RENDER_BATCH_PAGES - 1, page_count)
                subprocess.run(
                    [
                        "pdftoppm",
                        "-png",
                        "-r",
                        str(_OCR_DPI),
                        "-f",
                        str(first_page),
                        "-l",
                        str(last_page),
                        str(path),
                        str(prefix),
                    ],
                    check=True,
                    capture_output=True,
                    timeout=300,
                )
            images = sorted(
                prefix.parent.glob(f"{prefix.name}-*.png"),
                key=lambda image: int(image.stem.rsplit("-", 1)[1]),
            )
            page_numbers = [int(image.stem.rsplit("-", 1)[1]) for image in images]
            if page_numbers != list(range(1, page_count + 1)):
                raise SourceTextError("PDF renderer did not produce an image for every page")

            lines = []
            empty_pages = []
            page_quality = []
            for page_number, image in zip(page_numbers, images, strict=True):
                result = subprocess.run(
                    [
                        "tesseract",
                        str(image),
                        "stdout",
                        "-l",
                        _OCR_LANGUAGE,
                        "--psm",
                        str(_OCR_PSM),
                        "tsv",
                    ],
                    check=True,
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    timeout=120,
                )
                reader = csv.DictReader(
                    io.StringIO(result.stdout), delimiter="\t", quoting=csv.QUOTE_NONE
                )
                required_columns = {
                    "level",
                    "block_num",
                    "par_num",
                    "line_num",
                    "word_num",
                    "left",
                    "top",
                    "width",
                    "height",
                    "conf",
                    "text",
                }
                if not reader.fieldnames or not required_columns.issubset(reader.fieldnames):
                    raise SourceTextError(
                        f"tesseract returned invalid TSV for PDF page {page_number}"
                    )
                groups = {}
                for word in reader:
                    text = " ".join((word.get("text") or "").split())
                    if word.get("level") != "5" or not text:
                        continue
                    try:
                        group_key = tuple(
                            int(word[field]) for field in ("block_num", "par_num", "line_num")
                        )
                        word_number = int(word["word_num"])
                        left, top = int(word["left"]), int(word["top"])
                        width, height = int(word["width"]), int(word["height"])
                        confidence = float(word["conf"])
                    except (TypeError, ValueError) as error:
                        raise SourceTextError(
                            f"tesseract returned invalid word geometry for PDF page {page_number}"
                        ) from error
                    group = groups.setdefault(
                        group_key,
                        {
                            "words": [],
                            "left": left,
                            "top": top,
                            "right": left,
                            "bottom": top,
                            "confidence": [],
                        },
                    )
                    group["words"].append((word_number, text))
                    group["left"] = min(group["left"], left)
                    group["top"] = min(group["top"], top)
                    group["right"] = max(group["right"], left + width)
                    group["bottom"] = max(group["bottom"], top + height)
                    if confidence >= 0:
                        group["confidence"].append(confidence)
                ordered_groups = sorted(
                    groups.values(), key=lambda group: (group["top"], group["left"])
                )
                page_lines = []
                confidences = []
                scale = 72 / _OCR_DPI
                for line_number, group in enumerate(ordered_groups):
                    text = " ".join(value for _, value in sorted(group["words"]))
                    page_lines.append(
                        {
                            "global_line": len(lines) + len(page_lines),
                            "page": page_number,
                            "line": line_number,
                            "text": text,
                            "top": round(group["top"] * scale, 2),
                            "left": round(group["left"] * scale, 2),
                            "width": round((group["right"] - group["left"]) * scale, 2),
                            "height": round((group["bottom"] - group["top"]) * scale, 2),
                            "bold_ratio": 0.0,
                            "article_label_bold": False,
                        }
                    )
                    confidences.extend(group["confidence"])
                page_quality.append(
                    {
                        "page": page_number,
                        "line_count": len(page_lines),
                        "mean_confidence": (
                            round(sum(confidences) / len(confidences), 2) if confidences else None
                        ),
                    }
                )
                if not page_lines:
                    empty_pages.append(page_number)
                lines.extend(page_lines)
            return lines, empty_pages, page_quality
    except FileNotFoundError as error:
        raise SourceTextError(
            "pdftoppm and tesseract are required for OCR PDF extraction"
        ) from error
    except subprocess.CalledProcessError as error:
        raise SourceTextError(f"PDF OCR failed for source artifact: {path}") from error
    except subprocess.TimeoutExpired as error:
        raise SourceTextError(f"PDF OCR timed out for source artifact: {path}") from error


def _load_ocr_cache(path: Path, cache_key: str, page_count: int) -> dict | None:
    try:
        cached = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    if not isinstance(cached, dict):
        return None
    lines, empty_pages = cached.get("lines"), cached.get("empty_pages")
    pages = cached.get("pages")
    if (
        cached.get("schema_version") != _OCR_CACHE_VERSION
        or cached.get("cache_key") != cache_key
        or cached.get("page_count") != page_count
        or not isinstance(lines, list)
        or not isinstance(empty_pages, list)
        or not isinstance(pages, list)
        or not all(
            isinstance(line, dict)
            and type(line.get("page")) is int
            and 1 <= line["page"] <= page_count
            and type(line.get("line")) is int
            and line["line"] >= 0
            and isinstance(line.get("text"), str)
            and line["text"].strip()
            for line in lines
        )
        or not all(type(page) is int and 1 <= page <= page_count for page in empty_pages)
    ):
        return None
    covered_pages = {line["page"] for line in lines} | set(empty_pages)
    if [page.get("page") for page in pages if isinstance(page, dict)] != list(
        range(1, page_count + 1)
    ):
        return None
    canonical_text = "\n".join(line["text"] for line in lines)
    if (
        covered_pages != set(range(1, page_count + 1))
        or len(empty_pages) != len(set(empty_pages))
        or hashlib.sha256(canonical_text.encode()).hexdigest()
        != cached.get("source_content_sha256")
    ):
        return None
    return cached


_CHAPTER_LABEL_CANDIDATE = re.compile(
    r"^[\s|:;.,_~¬'\"!°=\-–—]*"
    r"(?:[ÖỘ][\s|:;.,_~¬'\"!°=\-–—]{0,3})?"
    r"ch(?:u|ư)(?:o|ơ)n(?:g|h)?\s*"
    r"(?P<label>[A-Z]{1,8}|\d{1,2}|\])?"
    r"[\s|:;.,_~¬'\"!°=\-–—]*$",
    re.IGNORECASE,
)
_ARTICLE_LABEL_CANDIDATE = re.compile(
    r"^\s*(?P<prefix>[|:;.,_~¬'\"!Ilf]{1,3})\s*điều\s*\d{1,3}[A-ZĐ]?\s*[.:]",
    re.IGNORECASE,
)
_APPENDIX_LABEL_CANDIDATE = re.compile(
    r"^\s*[|_]*\s*(?:phụ|phu)\s+l(?:ụ|u)c\s+(?P<label>[IVXLCDMH1Il]{1,6})"
    r"[\s|:;.,_~¬'\"!°=\-–—]*$",
    re.IGNORECASE,
)
_ROMAN_OUTLINE_CANDIDATE = re.compile(
    r"^\s*[|_]*\s*(?P<label>I1I|Ill|Il|[IVXLCDMH]{1,6}|1)[.)]\s+(?P<title>\S.*)$"
)
_PLACEHOLDER_TITLE = re.compile(r"""[\s.…·*_\-—–"'()]{3,}""")


def _heading_candidate_kind(text: str) -> str | None:
    if _CHAPTER_LABEL_CANDIDATE.fullmatch(text):
        return "chapter"
    article = _ARTICLE_LABEL_CANDIDATE.match(text)
    if article is not None and len(article.group("prefix")) <= 2:
        return "article"
    if _APPENDIX_LABEL_CANDIDATE.fullmatch(text):
        return "appendix"
    outline = _ROMAN_OUTLINE_CANDIDATE.fullmatch(text)
    if outline is not None:
        title = outline.group("title")
        letters = [char for char in title if char.isalpha()]
        uppercase_ratio = sum(char.isupper() for char in letters) / max(1, len(letters))
        label = outline.group("label")
        first_letter = next((char for char in title if char.isalpha()), "")
        placeholder = _PLACEHOLDER_TITLE.fullmatch(title) is not None
        if placeholder and _all_i_projection_candidate_count(label) is not None:
            return "roman_outline"
        if len(letters) >= 4 and (
            uppercase_ratio >= 0.75
            or (
                label != "1"
                and _all_i_projection_candidate_count(label) is not None
                and first_letter.isupper()
            )
        ):
            return "roman_outline"
    return None


def _canonical_roman(value: str) -> str | None:
    roman = value.upper()
    if roman and re.fullmatch(r"M{0,3}(CM|CD|D?C{0,3})(XC|XL|L?X{0,3})(IX|IV|V?I{0,3})", roman):
        return roman
    return None


def _title_tokens(value: str) -> list[str]:
    tokens = re.findall(r"\w+", value, flags=re.UNICODE)
    normalized = []
    for token in tokens:
        decomposed = unicodedata.normalize("NFKD", token.casefold())
        normalized.append("".join(char for char in decomposed if not unicodedata.combining(char)))
    return normalized


def _refined_heading_text(
    kind: str,
    original: str,
    retry_text: str,
    verified_label: str | None = None,
) -> str | None:
    if kind == "chapter":
        roman = _canonical_roman(verified_label or "")
        if roman is None:
            return None
        return f"Chương {roman}"

    if kind == "article":
        original_article = re.search(r"(?i)điều\s*(\d+)", original)
        retry_article = re.search(r"(?i)điều\s*(\d+)", retry_text)
        if (
            original_article is None
            or retry_article is None
            or retry_article.start() > 8
            or original_article.group(1) != retry_article.group(1)
        ):
            return None
        return original[original_article.start() :].strip()

    if kind == "appendix":
        roman = _canonical_roman(verified_label or "")
        return f"Phụ lục {roman}" if roman is not None else None

    if kind == "roman_outline":
        original_match = _ROMAN_OUTLINE_CANDIDATE.fullmatch(original)
        if original_match is None:
            return None
        roman = _canonical_roman(verified_label or "")
        if roman is None:
            return None
        original_title = _title_tokens(original_match.group("title"))
        if not original_title and _PLACEHOLDER_TITLE.fullmatch(original_match.group("title")):
            start, end = original_match.span("label")
            return f"{original[:start]}{roman}{original[end:]}"
        retry_match = _ROMAN_OUTLINE_CANDIDATE.fullmatch(retry_text)
        if retry_match is None:
            return None
        retry_title = _title_tokens(retry_match.group("title"))
        compared_tokens = min(2, len(original_title), len(retry_title))
        if (
            compared_tokens == 0
            or original_title[:compared_tokens] != retry_title[:compared_tokens]
        ):
            return None
        start, end = original_match.span("label")
        return f"{original[:start]}{roman}{original[end:]}"

    return None


def _parse_heading_tsv(tsv_text: str) -> list[dict] | None:
    reader = csv.DictReader(io.StringIO(tsv_text), delimiter="\t", quoting=csv.QUOTE_NONE)
    required = {"level", "left", "top", "width", "height", "conf", "text"}
    if not reader.fieldnames or not required.issubset(reader.fieldnames):
        return None
    words = []
    try:
        for row in reader:
            text = " ".join((row.get("text") or "").split())
            if row.get("level") != "5" or not text:
                continue
            words.append(
                {
                    "text": text,
                    "left": int(row["left"]),
                    "top": int(row["top"]),
                    "width": int(row["width"]),
                    "height": int(row["height"]),
                    "confidence": float(row["conf"]),
                    "line_group": tuple(
                        row.get(field, "") for field in ("block_num", "par_num", "line_num")
                    ),
                }
            )
    except (TypeError, ValueError):
        return None
    # Each candidate is already one OCR line; horizontal order preserves word sequence
    # when uppercase labels sit on a different baseline from the title.
    return sorted(words, key=lambda word: (word["left"], word["top"]))


def _heading_tsv_text(words: list[dict]) -> str:
    return " ".join(word["text"] for word in words)


def _select_heading_tsv_line(words: list[dict], target_top: int, target_bottom: int) -> list[dict]:
    groups = {}
    for index, word in enumerate(words):
        key = word.get("line_group")
        if not key or not any(key):
            key = ("fallback", index)
        groups.setdefault(key, []).append(word)
    target_center = (target_top + target_bottom) / 2
    ranked = []
    for group in groups.values():
        group_top = min(word["top"] for word in group)
        group_bottom = max(word["top"] + word["height"] for word in group)
        overlap = max(0, min(group_bottom, target_bottom) - max(group_top, target_top))
        center_distance = abs((group_top + group_bottom) / 2 - target_center)
        ranked.append((overlap, -center_distance, group))
    if not ranked or max(ranked, key=lambda item: (item[0], item[1]))[0] == 0:
        return []
    return sorted(
        max(ranked, key=lambda item: (item[0], item[1]))[2],
        key=lambda word: (word["left"], word["top"]),
    )


def _heading_label_bbox(kind: str, words: list[dict]) -> dict | None:
    def token_text(word: dict) -> str:
        return re.sub(r"^[^A-Za-z0-9]+|[^A-Za-z0-9]+$", "", word["text"])

    def next_short_word(index: int) -> dict | None:
        for word in words[index + 1 : index + 4]:
            token = token_text(word)
            if token:
                return word if len(token) <= 8 else None
        return None

    if kind in {"chapter", "appendix"}:
        keyword = "chuong" if kind == "chapter" else "luc"
        for index, word in enumerate(words):
            normalized = _title_tokens(token_text(word))
            if not normalized:
                continue
            matches_keyword = (
                normalized[0] == keyword if kind == "chapter" else normalized[-1] == keyword
            )
            if matches_keyword:
                label = next_short_word(index)
                if label is None or label["width"] < 8:
                    return None
                if label["height"] < max(12, word["height"] * 0.45):
                    return None
                return label
        return None

    if kind == "roman_outline":
        for index, word in enumerate(words[:3]):
            raw_token = re.sub(r"^[^A-Za-z0-9]+", "", word["text"].strip())
            match = re.match(r"(?i:I1I|Ill|Il|[IVXLCDMH1]{1,6})", raw_token)
            if match and (match.end() == len(raw_token) or not raw_token[match.end()].isalnum()):
                if word["width"] < 8 or word["height"] < 12:
                    continue
                title_word = next_short_word(index)
                if title_word is not None and word["height"] < title_word["height"] * 0.45:
                    continue
                label_word = dict(word)
                label_word["label_text"] = match.group()
                if match.end() < len(raw_token):
                    # Tesseract can merge a placeholder title (for example
                    # "IMI......") into the label word. Crop only the leading
                    # Roman-shaped glyphs plus the normal padding.
                    label_word["crop_width"] = min(
                        word["width"], max(8, round(word["height"] * 2.2))
                    )
                return label_word
    return None


def _canonical_isolated_roman(text: str) -> str | None:
    compact = "".join(text.split()).upper()
    return _canonical_roman(compact) if re.fullmatch(r"[IVXLCDM]+", compact) else None


def _all_i_label_stroke_count(text: str) -> int | None:
    compact = re.sub(r"[^A-Za-z0-9]", "", text)
    if not re.fullmatch(r"(?i:[il]{1,3})", compact):
        return None
    return len(compact)


def _all_i_projection_candidate_count(text: str) -> int | None:
    compact = re.sub(r"[^A-Za-z0-9]", "", text)
    if not re.fullmatch(r"(?i:[ilh1]{1,3})", compact) or not re.search(r"(?i:[il1])", compact):
        return None
    return len(compact)


def _whole_line_projection_candidate_count(text: str) -> int | None:
    compact = re.sub(r"[^A-Za-z0-9]", "", text)
    if not re.fullmatch(r"(?i:[ilh1m]{1,5})", compact) or not re.search(r"(?i:[il1])", compact):
        return None
    return len(compact)


def _heading_label_token(kind: str, text: str) -> str | None:
    if kind == "chapter":
        match = _CHAPTER_LABEL_CANDIDATE.fullmatch(text)
    elif kind == "appendix":
        match = _APPENDIX_LABEL_CANDIDATE.fullmatch(text)
    elif kind == "roman_outline":
        match = _ROMAN_OUTLINE_CANDIDATE.fullmatch(text)
    else:
        return None
    return match.group("label") if match is not None else None


def _parse_pgm(data: bytes) -> tuple[int, int, bytes]:
    """Read the 8-bit grayscale PGM emitted by Poppler's ``-gray`` option."""

    cursor = 0

    def token() -> bytes:
        nonlocal cursor
        while cursor < len(data):
            if data[cursor] == ord("#"):
                while cursor < len(data) and data[cursor] not in b"\r\n":
                    cursor += 1
            elif data[cursor] in b" \t\r\n":
                cursor += 1
            else:
                break
        start = cursor
        while cursor < len(data) and data[cursor] not in b" \t\r\n#":
            cursor += 1
        return data[start:cursor]

    magic = token()
    try:
        width = int(token())
        height = int(token())
        maximum = int(token())
    except ValueError as error:
        raise ValueError("invalid PGM header") from error
    if magic != b"P5" or width < 1 or height < 1 or maximum != 255:
        raise ValueError("expected an 8-bit binary grayscale PGM")
    if cursor >= len(data) or data[cursor] not in b" \t\r\n":
        raise ValueError("missing PGM raster separator")
    if data[cursor : cursor + 2] == b"\r\n":
        cursor += 2
    else:
        cursor += 1
    pixels = data[cursor : cursor + width * height]
    if len(pixels) != width * height:
        raise ValueError("truncated PGM raster")
    return width, height, pixels


def _project_all_i_roman_label(data: bytes) -> dict:
    width, height, pixels = _parse_pgm(data)
    band_top = round(height * 0.28)
    band_bottom = round(height * 0.72)
    band_height = band_bottom - band_top
    threshold = 160
    minimum_occupancy = 0.65
    active_columns = []
    for x in range(width):
        dark_pixels = sum(pixels[y * width + x] < threshold for y in range(band_top, band_bottom))
        if dark_pixels >= band_height * minimum_occupancy:
            active_columns.append(x)

    groups = []
    for x in active_columns:
        if not groups or x > groups[-1][-1] + 2:
            groups.append([x])
        else:
            groups[-1].append(x)
    usable_groups = [group for group in groups if len(group) >= 2]
    touches_edge = any(group[0] == 0 or group[-1] == width - 1 for group in usable_groups)
    stroke_count = len(usable_groups)
    roman = "I" * stroke_count if stroke_count in {1, 2, 3} and not touches_edge else None
    return {
        "method": "vertical_column_projection",
        "crop_width": width,
        "crop_height": height,
        "band_y": [band_top, band_bottom],
        "dark_pixel_threshold": threshold,
        "minimum_column_occupancy": minimum_occupancy,
        "stroke_runs": [[group[0], group[-1]] for group in usable_groups],
        "stroke_count": stroke_count,
        "canonical_roman": roman,
        "touches_crop_edge": touches_edge,
    }


def _canonical_roman_from_character_boxes(text: str) -> str | None:
    boxes = []
    for row in text.splitlines():
        fields = row.split()
        if len(fields) < 6 or len(fields[0]) != 1 or fields[0].upper() not in "IVXLCDM":
            continue
        try:
            left, right = int(fields[1]), int(fields[3])
        except ValueError:
            continue
        if right > left:
            boxes.append({"character": fields[0].upper(), "left": left, "right": right})
    boxes.sort(key=lambda box: (box["left"], box["right"]))

    distinct = []
    for box in boxes:
        overlaps = [
            existing
            for existing in distinct
            if min(box["right"], existing["right"]) - max(box["left"], existing["left"])
            >= 0.6 * min(box["right"] - box["left"], existing["right"] - existing["left"])
        ]
        if not overlaps:
            distinct.append(box)
        elif box["character"] == "I" and all(existing["character"] == "I" for existing in overlaps):
            narrowest = min(overlaps, key=lambda existing: existing["right"] - existing["left"])
            if box["right"] - box["left"] < narrowest["right"] - narrowest["left"]:
                distinct.remove(narrowest)
                distinct.append(box)

    roman = "".join(box["character"] for box in sorted(distinct, key=lambda box: box["left"]))
    return _canonical_roman(roman)


def _label_reader_consensus(reads: list[dict], field: str) -> str | None:
    values = [read.get(field) for read in reads]
    candidates = {value for value in values if isinstance(value, str) and value}
    ranked = sorted(((values.count(value), value) for value in candidates), reverse=True)
    if not ranked or ranked[0][0] < 2 or (len(ranked) > 1 and ranked[0][0] == ranked[1][0]):
        return None
    return ranked[0][1]


def _run_tesseract_text(
    image: Path,
    *,
    language: str,
    psm: int,
    tsv: bool = False,
    roman_whitelist: bool = False,
    output_config: str | None = None,
) -> str:
    command = ["tesseract", str(image), "stdout", "-l", language, "--psm", str(psm)]
    if roman_whitelist:
        command.extend(["-c", "tessedit_char_whitelist=IVXLCDM"])
    if tsv:
        command.append("tsv")
    if output_config:
        command.append(output_config)
    result = subprocess.run(
        command,
        check=True,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=60,
    )
    return result.stdout


def _render_pdf_crop(
    path: Path, page: int, box: dict, dpi: int, prefix: Path, *, grayscale: bool = False
) -> Path:
    subprocess.run(
        [
            "pdftoppm",
            "-gray" if grayscale else "-png",
            "-r",
            str(dpi),
            "-f",
            str(page),
            "-l",
            str(page),
            "-x",
            str(box["x"]),
            "-y",
            str(box["y"]),
            "-W",
            str(box["width"]),
            "-H",
            str(box["height"]),
            "-singlefile",
            str(path),
            str(prefix),
        ],
        check=True,
        capture_output=True,
        timeout=60,
    )
    return prefix.with_suffix(".pgm" if grayscale else ".png")


def _load_heading_refinement_cache(
    path: Path, refinement_key: str, base_cache_key: str, lines: list[dict]
) -> dict | None:
    try:
        cached = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    updates = cached.get("updates") if isinstance(cached, dict) else None
    if (
        not isinstance(cached, dict)
        or cached.get("schema_version") != _OCR_HEADING_REFINEMENT_VERSION
        or cached.get("refinement_key") != refinement_key
        or cached.get("base_cache_key") != base_cache_key
        or not isinstance(updates, list)
    ):
        return None
    for update in updates:
        if not isinstance(update, dict):
            return None
        index = update.get("line_index")
        if (
            type(index) is not int
            or not 0 <= index < len(lines)
            or update.get("page") != lines[index].get("page")
            or update.get("line") != lines[index].get("line")
            or update.get("original_text") != lines[index].get("text")
            or update.get("status")
            not in {"APPLIED", "UNCHANGED", "NO_CANONICAL_HEADING", "OCR_EMPTY"}
            or (
                update.get("status") == "APPLIED"
                and not isinstance(update.get("refined_text"), str)
            )
        ):
            return None
    return cached


def _refine_heading_regions(
    path: Path,
    lines: list[dict],
    base_cache_key: str,
    base_content_sha256: str,
) -> tuple[list[dict], dict]:
    config = {
        "version": _OCR_HEADING_REFINEMENT_VERSION,
        "candidate_policy_version": 12,
        "quality_gate": "I_H_and_lost_chapter_glyph_require_natural_TSV_candidate_plus_physical_projection; empty_or_cross_line_PSM7_retries_PSM6_topline; mixed_roman_requires_natural_line_word_and_character_box_consensus",
        "runtime": {
            "poppler_version": _poppler_version(),
            "tesseract_version": _tesseract_version(),
        },
        "renderer": "pdftoppm_crop",
        "line_crop": {
            "dpi": _OCR_DPI,
            "padding_px": _OCR_HEADING_REGION_PADDING_PX,
            "language": _OCR_LANGUAGE,
            "page_segmentation_mode": 7,
            "bad_label_geometry_fallback_psm": 6,
            "fallback_line_selection": "maximum_vertical_overlap_with_source_line_band",
            "output": "tsv",
        },
        "label_crop": {
            "dpi": _OCR_HEADING_LABEL_DPI,
            "padding_px_at_line_dpi": _OCR_HEADING_LABEL_PADDING_PX,
            "render_format": "8-bit-grayscale-pgm",
            "roman_projection": {
                "vertical_band_fraction": [0.28, 0.72],
                "dark_pixel_threshold": 160,
                "minimum_column_occupancy": 0.65,
                "allow_one_column_gap": True,
                "accepted_stroke_counts": [1, 2, 3],
            },
            "readers": [
                {"language": language, "page_segmentation_mode": psm}
                for language, psm in _OCR_HEADING_LABEL_READERS
            ],
            "character_whitelist": "IVXLCDM",
            "word_agreement": "two_of_three_readers_must_return_same_canonical_roman",
            "character_box_agreement": "two_of_three_readers_must_return_same_canonical_roman",
            "acceptance": "I_H_or_lost_chapter_glyph_and_whole_line_TSV_labels_require_physical_projection; mixed_roman_word_and_character_box_consensus_must_not_conflict",
            "arabic_digit_gate": "source_digits_require_same_physical_and_unwhitelisted_whole_line_Roman_label",
        },
        "article_prefix_gate": "line_tsv_must_confirm_same_article_number",
    }
    refinement_key = hashlib.sha256(
        json.dumps(
            {"base_cache_key": base_cache_key, "config": config},
            sort_keys=True,
            separators=(",", ":"),
        ).encode()
    ).hexdigest()
    cache_path = _OCR_CACHE_DIR / f"{refinement_key}.heading.json"
    cached = _load_heading_refinement_cache(cache_path, refinement_key, base_cache_key, lines)
    cache_hit = cached is not None
    if cached is None:
        updates = []
        scale = _OCR_DPI / 72
        for line_index, line in enumerate(lines):
            kind = _heading_candidate_kind(line["text"])
            if kind is None:
                continue
            left, top, width, height = (
                line.get("left"),
                line.get("top"),
                line.get("width"),
                line.get("height"),
            )
            if (
                not isinstance(left, (int, float))
                or isinstance(left, bool)
                or not isinstance(top, (int, float))
                or isinstance(top, bool)
                or not isinstance(width, (int, float))
                or isinstance(width, bool)
                or not isinstance(height, (int, float))
                or isinstance(height, bool)
            ):
                updates.append(
                    {
                        "line_index": line_index,
                        "page": line["page"],
                        "line": line["line"],
                        "kind": kind,
                        "original_text": line["text"],
                        "retry_text": "",
                        "status": "NO_CANONICAL_HEADING",
                        "reason": "missing_region_geometry",
                    }
                )
                continue
            x = max(0, round(left * scale) - _OCR_HEADING_REGION_PADDING_PX)
            y = max(0, round(top * scale) - _OCR_HEADING_REGION_PADDING_PX)
            crop_width = max(1, round(width * scale) + 2 * _OCR_HEADING_REGION_PADDING_PX)
            crop_height = max(1, round(height * scale) + 2 * _OCR_HEADING_REGION_PADDING_PX)
            update = {
                "line_index": line_index,
                "page": line["page"],
                "line": line["line"],
                "kind": kind,
                "original_text": line["text"],
                "retry_text": "",
                "line_crop_box_px": {"x": x, "y": y, "width": crop_width, "height": crop_height},
                "line_crop_dpi": _OCR_DPI,
                "status": "OCR_EMPTY",
            }
            refined_text = None
            try:
                with tempfile.TemporaryDirectory(prefix="labor-law-pdf-heading-") as directory:
                    line_prefix = Path(directory) / f"region-{line['page']}-{line['line']}"
                    line_image = _render_pdf_crop(
                        path,
                        line["page"],
                        {"x": x, "y": y, "width": crop_width, "height": crop_height},
                        _OCR_DPI,
                        line_prefix,
                    )
                    update["line_crop_sha256"] = hashlib.sha256(line_image.read_bytes()).hexdigest()
                    tsv_text = _run_tesseract_text(
                        line_image, language=_OCR_LANGUAGE, psm=7, tsv=True
                    )
                    words = _parse_heading_tsv(tsv_text) or []
                    update["line_tsv_words"] = words or []
                    update["line_tsv_psm"] = 7
                    retry_text = _heading_tsv_text(words or [])
                    update["retry_text"] = retry_text

                    verified_label = None
                    if kind in {"chapter", "appendix", "roman_outline"}:
                        label_word = _heading_label_bbox(kind, words)
                        target_top = max(0, round(top * scale) - y)
                        target_bottom = target_top + max(1, round(height * scale))
                        if (
                            kind in {"chapter", "appendix"}
                            and label_word is not None
                            and (
                                label_word["top"] < target_top - 3
                                or label_word["top"] + label_word["height"] > target_bottom + 3
                            )
                        ):
                            # PSM 7 có thể nối nét nhãn với chữ ở dòng kế tiếp.
                            update["psm7_label_outside_source_band"] = True
                            label_word = None
                        outline = _ROMAN_OUTLINE_CANDIDATE.fullmatch(line["text"])
                        physical_placeholder = bool(
                            kind == "roman_outline"
                            and outline
                            and outline["label"] != "1"
                            and _all_i_projection_candidate_count(outline["label"]) is not None
                            and _PLACEHOLDER_TITLE.fullmatch(outline["title"])
                        )
                        if label_word is None and physical_placeholder and words:
                            first_word = words[0]
                            if first_word["width"] >= 8 and first_word["height"] >= 12:
                                # Chữ III trong dòng điền trống có thể bị đọc thành UL.
                                label_word = first_word | {
                                    "crop_width": min(
                                        first_word["width"], round(first_word["height"] * 2.2)
                                    ),
                                }
                                update["placeholder_prefix_geometry"] = True
                        if label_word is None:
                            fallback_tsv = _run_tesseract_text(
                                line_image, language=_OCR_LANGUAGE, psm=6, tsv=True
                            )
                            fallback_words = _parse_heading_tsv(fallback_tsv) or []
                            selected_words = _select_heading_tsv_line(
                                fallback_words, target_top, target_bottom
                            )
                            fallback_label = _heading_label_bbox(kind, selected_words)
                            fallback = {
                                "psm": 6,
                                "target_y_px": [target_top, target_bottom],
                                "all_words": fallback_words,
                                "selected_words": selected_words,
                                "selected_line_group": list(selected_words[0]["line_group"])
                                if selected_words
                                else None,
                                "label_bbox_valid": fallback_label is not None,
                                "used": fallback_label is not None,
                            }
                            update["line_tsv_fallback"] = fallback
                            if fallback_label is not None:
                                words = selected_words
                                label_word = fallback_label
                                retry_text = _heading_tsv_text(words)
                                update["line_tsv_words"] = words
                                update["line_tsv_psm"] = 6
                                update["retry_text"] = retry_text
                        if label_word is not None:
                            label_origin_x = x + label_word["left"] - _OCR_HEADING_LABEL_PADDING_PX
                            label_origin_y = y + label_word["top"] - _OCR_HEADING_LABEL_PADDING_PX
                            label_scale = _OCR_HEADING_LABEL_DPI / _OCR_DPI
                            label_word_width = label_word.get("crop_width", label_word["width"])
                            label_box = {
                                "x": max(0, round(label_origin_x * label_scale)),
                                "y": max(0, round(label_origin_y * label_scale)),
                                "width": max(
                                    1,
                                    round(
                                        (label_word_width + 2 * _OCR_HEADING_LABEL_PADDING_PX)
                                        * label_scale
                                    ),
                                ),
                                "height": max(
                                    1,
                                    round(
                                        (label_word["height"] + 2 * _OCR_HEADING_LABEL_PADDING_PX)
                                        * label_scale
                                    ),
                                ),
                            }
                            label_prefix = Path(directory) / f"label-{line['page']}-{line['line']}"
                            label_image = _render_pdf_crop(
                                path,
                                line["page"],
                                label_box,
                                _OCR_HEADING_LABEL_DPI,
                                label_prefix,
                                grayscale=True,
                            )
                            label_crop = {
                                "dpi": _OCR_HEADING_LABEL_DPI,
                                "box_px": label_box,
                                "source_word": label_word,
                                "whole_line_tsv_label": label_word["text"],
                                "isolated_label_token": label_word.get(
                                    "label_text", label_word["text"]
                                ),
                                "crop_word_width": label_word_width,
                                "sha256": hashlib.sha256(label_image.read_bytes()).hexdigest(),
                                "reads": [],
                            }
                            for language, psm in _OCR_HEADING_LABEL_READERS:
                                raw_read = _run_tesseract_text(
                                    label_image,
                                    language=language,
                                    psm=psm,
                                    roman_whitelist=True,
                                )
                                read_text = " ".join(raw_read.split())
                                character_boxes = _run_tesseract_text(
                                    label_image,
                                    language=language,
                                    psm=psm,
                                    roman_whitelist=True,
                                    output_config="makebox",
                                )
                                label_crop["reads"].append(
                                    {
                                        "language": language,
                                        "psm": psm,
                                        "text": read_text,
                                        "canonical_roman": _canonical_isolated_roman(read_text),
                                        "character_boxes": character_boxes,
                                        "character_box_roman": _canonical_roman_from_character_boxes(
                                            character_boxes
                                        ),
                                    }
                                )
                            word_consensus = _label_reader_consensus(
                                label_crop["reads"], "canonical_roman"
                            )
                            character_box_consensus = _label_reader_consensus(
                                label_crop["reads"], "character_box_roman"
                            )
                            source_label = _heading_label_token(kind, line["text"])
                            whole_line_label = label_word.get("label_text", label_word["text"])
                            source_projection_candidate_count = (
                                _all_i_projection_candidate_count(source_label)
                                if source_label is not None
                                else None
                            )
                            whole_line_projection_candidate_count = (
                                _whole_line_projection_candidate_count(whole_line_label)
                            )
                            label_crop["source_line_label"] = source_label
                            label_crop["projection_source_candidate_length"] = (
                                source_projection_candidate_count
                            )
                            label_crop["projection_tsv_candidate_length"] = (
                                whole_line_projection_candidate_count
                            )
                            projection_candidate_verified = (
                                source_projection_candidate_count is not None
                                and (
                                    whole_line_projection_candidate_count is not None
                                    or physical_placeholder
                                )
                            ) or (
                                # Nhãn OCR mất dạng La Mã vẫn cần nét ảnh và dòng đọc tự nhiên.
                                kind == "chapter"
                                and _canonical_roman(source_label or "") is None
                                and whole_line_projection_candidate_count is not None
                            )
                            if projection_candidate_verified:
                                projection = _project_all_i_roman_label(label_image.read_bytes())
                                label_crop["physical_projection"] = projection
                                verified_label = projection["canonical_roman"]
                                source_compact = re.sub(r"[^A-Za-z0-9]", "", source_label or "")
                                if source_compact.isdecimal():
                                    tsv_compact = re.sub(r"[^A-Za-z0-9]", "", whole_line_label)
                                    natural_tsv_roman = (
                                        _canonical_roman(tsv_compact.upper())
                                        if re.fullmatch(r"(?i:[IVXLCDM]+)", tsv_compact)
                                        else None
                                    )
                                    allow_arabic_one = (
                                        verified_label is not None
                                        and natural_tsv_roman == verified_label
                                    )
                                    label_crop["arabic_digit_gate"] = {
                                        "source_label": source_label,
                                        "whole_line_tsv_roman": natural_tsv_roman,
                                        "allowed": allow_arabic_one,
                                    }
                                    if not allow_arabic_one:
                                        verified_label = None
                                        label_crop["verification_method"] = (
                                            "arabic_digits_ambiguous_after_physical_projection"
                                        )
                                    else:
                                        label_crop["verification_method"] = (
                                            "physical_roman_stroke_projection_with_natural_roman"
                                        )
                                else:
                                    label_crop["verification_method"] = (
                                        "physical_roman_stroke_projection"
                                    )
                            elif (
                                character_box_consensus
                                and _canonical_isolated_roman(whole_line_label.strip(".)("))
                                == character_box_consensus
                                and word_consensus in {None, character_box_consensus}
                            ):
                                verified_label = character_box_consensus
                                label_crop["verification_method"] = (
                                    "natural_line_word_and_character_box_consensus"
                                )
                            label_crop["word_consensus"] = word_consensus
                            label_crop["character_box_consensus"] = character_box_consensus
                            label_crop["consensus"] = verified_label
                            update["isolated_label_crop"] = label_crop
                        else:
                            update["label_reading_reason"] = "tsv_label_bbox_not_isolated"

                    refined_text = _refined_heading_text(
                        kind, line["text"], retry_text, verified_label=verified_label
                    )
                    update["status"] = (
                        "APPLIED"
                        if refined_text is not None and refined_text != line["text"]
                        else "UNCHANGED"
                        if refined_text is not None
                        else "NO_CANONICAL_HEADING"
                        if retry_text
                        else "OCR_EMPTY"
                    )
                    if kind in {"chapter", "appendix", "roman_outline"}:
                        update["verified_label"] = verified_label
                        if verified_label is None:
                            update.setdefault(
                                "label_reading_reason",
                                "arabic_digits_require_unwhitelisted_full_line_roman"
                                if update.get("isolated_label_crop", {}).get("verification_method")
                                == "arabic_digits_ambiguous_after_physical_projection"
                                else "physical_roman_projection_unresolved"
                                if update.get("isolated_label_crop", {}).get("verification_method")
                                in {
                                    "physical_roman_stroke_projection",
                                    "physical_roman_stroke_projection_with_natural_I",
                                }
                                else "isolated_reads_disagree_or_invalid",
                            )
            except (
                FileNotFoundError,
                OSError,
                subprocess.CalledProcessError,
                subprocess.TimeoutExpired,
            ) as error:
                update["status"] = "OCR_EMPTY"
                update["error"] = type(error).__name__
            if refined_text is not None:
                update["refined_text"] = refined_text
            updates.append(update)
        cached = {
            "schema_version": _OCR_HEADING_REFINEMENT_VERSION,
            "refinement_key": refinement_key,
            "base_cache_key": base_cache_key,
            "base_content_sha256": base_content_sha256,
            "config": config,
            "updates": updates,
        }
        cache_written = _write_ocr_cache(cache_path, cached)
    else:
        cache_written = True

    refined_lines = [dict(line) for line in lines]
    for update in cached["updates"]:
        if update["status"] == "APPLIED":
            refined_lines[update["line_index"]]["text"] = update["refined_text"]
    return refined_lines, {
        "version": _OCR_HEADING_REFINEMENT_VERSION,
        "cache_key": refinement_key,
        "cache_hit": cache_hit,
        "cache_written": cache_written,
        "config": config,
        "candidate_count": len(cached["updates"]),
        "applied_count": sum(update["status"] == "APPLIED" for update in cached["updates"]),
        "base_content_sha256": base_content_sha256,
        "updates": cached["updates"],
    }


def _write_ocr_cache(path: Path, cached: dict) -> bool:
    temporary_path = None
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(
            "w", dir=path.parent, encoding="utf-8", delete=False
        ) as file:
            temporary_path = Path(file.name)
            json.dump(cached, file, ensure_ascii=False, sort_keys=True)
            file.write("\n")
            file.flush()
            os.fsync(file.fileno())
        temporary_path.replace(path)
        return True
    except OSError:
        return False
    finally:
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)


def _native_pdf_text_quality(lines: list[dict], page_count: int) -> dict:
    """Phát hiện text layer có mật độ cao nhưng lỗi mã hóa tiếng Việt rõ rệt."""

    page_text: dict[int, list[str]] = {}
    for line in lines:
        page_text.setdefault(line["page"], []).append(line["text"])

    checked_pages = []
    suspicious_pages = []
    for page, parts in sorted(page_text.items()):
        text = " ".join(parts)
        letters = [char for char in text if char.isalpha()]
        if len(letters) < _NATIVE_QUALITY_MIN_LETTERS_PER_PAGE:
            continue
        non_ascii_latin = sum(
            char.isalpha() and (0x00C0 <= ord(char) <= 0x024F or 0x1E00 <= ord(char) <= 0x1EFF)
            for char in text
        )
        attached_tildes = len(_ATTACHED_TILDE.findall(text))
        checked_pages.append(page)
        if (
            attached_tildes >= max(3, int(len(letters) * _NATIVE_QUALITY_MIN_TILDE_RATIO + 0.999))
            and non_ascii_latin / len(letters) <= _NATIVE_QUALITY_MAX_DIACRITIC_RATIO
        ):
            suspicious_pages.append(page)

    required_suspicious_pages = max(
        1, int(len(checked_pages) * _NATIVE_QUALITY_MIN_SUSPICIOUS_PAGE_RATIO + 0.999)
    )
    suspect_encoding = bool(checked_pages) and len(suspicious_pages) >= required_suspicious_pages
    return {
        "status": "SUSPECT_ENCODING" if suspect_encoding else "NATIVE_TEXT",
        "page_count": page_count,
        "pages_with_lines": len(page_text),
        "pages_checked": len(checked_pages),
        "suspicious_pages": suspicious_pages,
        "suspicious_page_ratio": round(len(suspicious_pages) / len(checked_pages), 4)
        if checked_pages
        else 0.0,
        "native_char_count": sum(len(line["text"]) for line in lines),
    }


def extract_pdf_lines(
    path: Path,
    *,
    expected_sha256: str | None = None,
    force_ocr: bool = False,
) -> tuple[list[dict], dict]:
    """Giữ page/line/bold; force_ocr đọc cả chữ nằm ở lớp ảnh ngoài text gốc."""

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
    page_count = _pdf_page_count(result.stdout)
    native_char_count = sum(len(line["text"]) for line in lines)
    native_quality = _native_pdf_text_quality(lines, page_count)
    sparse_native_text = page_count > 1 and native_char_count < page_count * _OCR_MIN_CHARS_PER_PAGE
    fallback_reason = None
    if force_ocr:
        fallback_reason = "FORCED_OCR"
    elif not lines:
        fallback_reason = "NO_NATIVE_TEXT"
    elif sparse_native_text:
        fallback_reason = "SPARSE_NATIVE_TEXT"
    elif native_quality["status"] == "SUSPECT_ENCODING":
        fallback_reason = "SUSPECT_TEXT_ENCODING"
    if fallback_reason:
        if page_count < 1:
            raise SourceTextError(f"PDF source has no readable pages: {path}")
        tesseract_version = _tesseract_version()
        config = {
            "version": _OCR_CACHE_VERSION,
            "renderer": "pdftoppm",
            "dpi": _OCR_DPI,
            "language": _OCR_LANGUAGE,
            "page_segmentation_mode": _OCR_PSM,
            "poppler_version": version,
            "tesseract_version": tesseract_version,
        }
        cache_key = hashlib.sha256(
            json.dumps(
                {"raw_artifact_sha256": raw_sha256, "config": config},
                sort_keys=True,
                separators=(",", ":"),
            ).encode()
        ).hexdigest()
        cache_path = _OCR_CACHE_DIR / f"{cache_key}.json"
        cached = _load_ocr_cache(cache_path, cache_key, page_count)
        cache_hit = cached is not None
        if cached is None:
            lines, empty_pages, page_quality = _ocr_pdf_lines(path, page_count)
            if not lines:
                raise SourceTextError(f"OCR returned no text from PDF source: {path}")
            canonical_text = "\n".join(line["text"] for line in lines)
            cached = {
                "schema_version": _OCR_CACHE_VERSION,
                "cache_key": cache_key,
                "page_count": page_count,
                "lines": lines,
                "empty_pages": empty_pages,
                "pages": page_quality,
                "source_content_sha256": hashlib.sha256(canonical_text.encode()).hexdigest(),
            }
            cache_written = _write_ocr_cache(cache_path, cached)
        else:
            lines, empty_pages, page_quality = (
                cached["lines"],
                cached["empty_pages"],
                cached["pages"],
            )
            cache_written = True
        base_canonical_text = "\n".join(line["text"] for line in lines)
        base_content_sha256 = hashlib.sha256(base_canonical_text.encode()).hexdigest()
        lines, heading_refinement = _refine_heading_regions(
            path, lines, cache_key, base_content_sha256
        )
        canonical_text = "\n".join(line["text"] for line in lines)
        return lines, {
            "extractor": "pdftohtml+tesseract",
            "extractor_version": version,
            "raw_artifact_sha256": raw_sha256,
            "source_content_sha256": hashlib.sha256(canonical_text.encode()).hexdigest(),
            "line_count": len(lines),
            "native_text_quality": native_quality | {"fallback_reason": fallback_reason},
            "ocr": {
                **config,
                "cache_key": cache_key,
                "cache_hit": cache_hit,
                "cache_written": cache_written,
                "page_count": page_count,
                "empty_pages": empty_pages,
                "pages": page_quality,
                "heading_refinement": heading_refinement,
            },
        }
    canonical_text = "\n".join(line["text"] for line in lines)
    return lines, {
        "extractor": "pdftohtml",
        "extractor_version": version,
        "raw_artifact_sha256": raw_sha256,
        "source_content_sha256": hashlib.sha256(canonical_text.encode()).hexdigest(),
        "line_count": len(lines),
        "native_text_quality": native_quality | {"fallback_reason": None},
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
