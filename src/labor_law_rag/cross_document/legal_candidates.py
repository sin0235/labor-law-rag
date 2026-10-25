"""Trích xuất ứng viên hành vi pháp lý và hiệu lực có thể rà soát từ các đoạn nguồn đã phân tích."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import tempfile
import uuid
from datetime import UTC, date, datetime
from pathlib import Path

from labor_law_rag.ingestion.acquire import load_catalog
from labor_law_rag.parsing.source_text import project_source_segments
from labor_law_rag.parsing.vbpl import _sha256, _stable_id, _write_line


class LegalCandidateError(ValueError):
    """Đầu vào cấu trúc đã phân tích chưa phải đầu ra đã xác minh khớp danh mục."""


_ACTION_PATTERNS = {
    "ADD": re.compile(r"\bbổ\s+sung\b", re.IGNORECASE),
    "AMEND": re.compile(r"\bsửa\s+đổi\b", re.IGNORECASE),
    "REPLACE": re.compile(r"\bthay\s+thế\b", re.IGNORECASE),
    "REPEAL": re.compile(r"\b(?:bãi\s+bỏ|bỏ|hết\s+hiệu\s+lực(?:\s+thi\s+hành)?)\b", re.IGNORECASE),
    "SUSPEND": re.compile(
        r"\b(?:tạm\s+ngừng|ngưng|đình\s+chỉ)\s+"
        r"(?:thi\s+hành|hiệu\s+lực(?:\s+thi\s+hành)?)\b",
        re.IGNORECASE,
    ),
    "RESUME": re.compile(
        r"\b(?:tiếp\s+tục\s+thi\s+hành|khôi\s+phục\s+hiệu\s+lực)\b", re.IGNORECASE
    ),
    "CORRECT": re.compile(r"\bđính\s+chính\b", re.IGNORECASE),
}
_STRUCTURAL_ACTION_OBJECT = (
    r"(?:(?:một\s+số|các|toàn\s+bộ)\s+"
    r"(?:Phần|Chương|Mục|Tiểu\s+mục|Điều|Khoản|Điểm|Tiết|Đoạn|gạch\s+đầu\s+dòng)"
    r"(?=\s+(?:của|tại|trong|sau|số|thứ|\d|[a-zđ]\d*\b)|[,;:]|$)"
    r"|(?:Phần|Chương|Điều|Khoản|Mục|Tiểu\s+mục)\s+(?:số\s+)?"
    r"(?:\(\d+\)(?=\s|[,;:]|$)|\d+[a-zđ]?|[a-zđ]\b|"
    r"[IVXLCDM]+[A-ZĐ]\b|[IVXLCDM]+\b)"
    r"|(?:Điểm|Tiết)\s+(?:số\s+)?[\"“]?(?:\d+|[a-zđ]\d*)[\"”]?"
    r"(?=\s|[.,;:(]|$)"
    r"|Đoạn\s+(?:(?:mở\s+)?đầu|cuối|dẫn|\d+|thứ\s+\w+)\b"
    r"|gạch\s+đầu\s+dòng\s+(?:thứ\s+\w+|\d+)\b"
    r"|(?:quy\s+định\s+tại\s+)?số\s+thứ\s+tự\s+(?:thứ\s+)?"
    r"(?:\d+(?:\.\d+)*|[IVXLCDM]+)\b)"
)
_TEXTUAL_ACTION_OBJECT = (
    r"(?:(?:(?:một\s+số|các)\s+)?"
    r"(?:tên|Mẫu|Biểu\s+số|biểu\s+mẫu|Phụ\s+lục|cột|"
    r"đoạn(?=\s*[\"“])|cụm\s+từ|danh\s+từ|"
    r"từ|chữ\s+viết\s+tắt|chữ|nội\s+dung|quy\s+định|thẩm\s+quyền|"
    r"hình\s+phạt|mức\s+định\s+lượng|định\s+mức|kết\s+cấu|thời\s+điểm|danh\s+mục|"
    r"dấu\s+(?:phẩy|chấm(?:\s+phẩy)?|hai\s+chấm))\b)"
)
_ACTION_OBJECT = rf"(?:{_STRUCTURAL_ACTION_OBJECT}|{_TEXTUAL_ACTION_OBJECT})"
_REVIEWED_AMENDMENT_OBJECT = (
    r"(?:[\"“]|đoạn\b|khổ\b|câu\b|dòng\b|lời\s+dẫn\b|tiêu\s+đề\b|"
    r"bảng\b|hệ\s+số\b|"
    r"mức\b|định\s+biên\b|thời\s+gian\b|phần\s+[\"“]?ghi\s+chú\b|"
    r"địa\s+điểm\s+nộp\s+hồ\s+sơ\b|chỉ\s+tiêu\b|ghi\s+chú\b|chi\s+phí\b|"
    r"thứ\s+tự\b|mã\s+cấp\b|hướng\s+dẫn\b|chuyên\s+đề\b|công\s+thức\b|"
    r"định\s+nghĩa\b|khái\s+niệm\b|giải\s+thích\b|ví\s+dụ\b|"
    r"về\s+thời\s+hạn\s+ban\s+hành\b|điểm\s+ở\s+khoản\b|"
    r"(?:[a-zđ]\s+(?:và|,)\s+)+[a-zđ]\s+khoản\b|"
    r"đối\s+tượng\s+ưu\s+tiên\b|nhiệm\s+vụ\b|"
    r"Quyết\s+định\s+số\b|K\d+\b|hai\s+\(\d+\)\s+điểm\b|"
    r"tương\s+ứng\s+cụm\s+từ\b)"
)
_COMPOUND_ACTION_CONTEXT = re.compile(
    rf"^(?:Sửa\s+đổi|Bổ\s+sung|Thay\s+thế|Bãi\s+bỏ|Bỏ)"
    rf"(?:(?:,|\s+và)\s*(?:sửa\s+đổi|bổ\s+sung|thay\s+thế|bãi\s+bỏ|bỏ))+"
    rf"\s+(?={_ACTION_OBJECT})",
    re.IGNORECASE,
)
_PASSIVE_ACTION_CONTEXT = {
    "ADD": re.compile(
        rf"^{_ACTION_OBJECT}[^.;]{{0,500}}\bđược\s+bổ\s+sung(?:\s+thêm)?"
        rf"(?:\s+như\s+sau|\s+vào\s+(?:sau\s+)?(?={_ACTION_OBJECT})|"
        rf"\s+(?={_ACTION_OBJECT})|\s*:)",
        re.IGNORECASE,
    ),
    "AMEND": re.compile(
        rf"^{_ACTION_OBJECT}[^.;]{{0,500}}\bđược\s+sửa\s+đổi"
        r"(?:,\s*bổ\s+sung)?(?:\s+(?:như\s+sau|thành|bằng)|\s*:)",
        re.IGNORECASE,
    ),
    "REPLACE": re.compile(
        rf"^{_ACTION_OBJECT}[^.;]{{0,500}}\bđược\s+thay\s+thế\s+"
        r"(?:tương\s+ứng\s+)?(?:bằng|như\s+sau)",
        re.IGNORECASE,
    ),
    "REPEAL": re.compile(
        rf"^{_ACTION_OBJECT}[^.;]{{0,500}}\bđược\s+(?:bãi\s+)?bỏ\b(?!\s+đi\b)",
        re.IGNORECASE,
    ),
}
_DIRECT_ACTION_CONTEXT = {
    "ADD": re.compile(
        rf"^Bổ\s+sung(?:\s+thêm)?\s+(?={_ACTION_OBJECT})"
        rf"|^Bổ\s+sung\s+vào\s+(?:sau\s+)?(?={_STRUCTURAL_ACTION_OBJECT})"
        rf"|^Bổ\s+sung\s+hướng\s+dẫn\s+(?={_STRUCTURAL_ACTION_OBJECT})",
        re.IGNORECASE,
    ),
    "AMEND": re.compile(
        r"^(?:Sửa\s+đổi(?:(?:,\s*|\s+và\s+|\s+)bổ\s+sung)?\s+"
        rf"(?={_ACTION_OBJECT}|{_REVIEWED_AMENDMENT_OBJECT})"
        r"|.{1,160}\bđược\s+sửa\s+đổi(?:,\s*bổ\s+sung)?\s+như\s+sau)",
        re.IGNORECASE,
    ),
    "REPLACE": re.compile(
        r"^(?:(?:Thông\s+tư|Nghị\s+đ[iị]nh|Quyết\s+định|Luật|Bộ\s+luật)\s+này"
        r"(?:\s+có\s+hiệu\s+lực[^.;]{0,120})?\s+(?:và\s+)?thay\s+thế:?\s+"
        rf"|Thay\s+thế:?\s+(?=(?:{_ACTION_OBJECT}|văn\s+bản\b|"
        r"(?:Thông\s+tư|Nghị\s+đ[iị]nh|Quyết\s+định|Luật|Bộ\s+luật)\b)))",
        re.IGNORECASE,
    ),
    "REPEAL": re.compile(
        rf"^(?:(?:(?:Thông\s+tư|Nghị\s+định|Quyết\s+định|Luật|Bộ\s+luật)\s+này\s+)?"
        rf"bãi\s+bỏ:?\s+|Bỏ\s+(?={_ACTION_OBJECT})|"
        rf"Kể\s+từ\s+ngày[^.;]{{0,120}}\bbãi\s+bỏ\s+)",
        re.IGNORECASE,
    ),
    "CORRECT": re.compile(
        r"^Đính\s+chính\s+(?:sai\s+sót|cụ\s+thể|các\s+mẫu|số\s+thứ\s+tự|lại\s+là|tên\b)",
        re.IGNORECASE,
    ),
    "RESUME": re.compile(
        r"^Khôi\s+phục\s+hiệu\s+lực(?:\s+thi\s+hành)?\s+(?:của\s+)?"
        r"(?:Thông\s+tư|Nghị\s+định|Quyết\s+định|Luật|Điều|Khoản)\b",
        re.IGNORECASE,
    ),
    "SUSPEND": re.compile(
        r"^(?:Tạm\s+ngừng|Ngưng|Đình\s+chỉ)\s+"
        r"(?:thi\s+hành|hiệu\s+lực(?:\s+thi\s+hành)?)\s+"
        r"(?:một\s+phần\s+|toàn\s+bộ\s+|của\s+)?"
        r"(?:Thông\s+tư|Nghị\s+định|Quyết\s+định\s+số|Nghị\s+quyết|Pháp\s+lệnh|"
        r"Luật|Văn\s+bản|Phần|Chương|Mục|Tiểu\s+mục|Điều|Khoản|Điểm|Tiết|"
        r"(?:một\s+số\s+)?quy\s+định)\b",
        re.IGNORECASE,
    ),
}
_EFFECTIVITY_PATTERN = re.compile(
    r"\bcó\s*hiệu\s+lực(?:\s+thi\s+hành)?"
    r"(?:"
    r"\s+(?P<immediate_raw>ngay)"
    r"|\s+sau(?:\s+ngày)?\s+(?P<relative_offset_raw>"
    r"(?:\d{1,3}|mười\s+(?:lăm|năm)|bốn\s+mươi\s+lăm|ba\s+mươi|mười|bảy|năm)"
    r"(?:\s*\((?:\d{1,3}|mười\s+(?:lăm|năm)|bốn\s+mươi\s+lăm|ba\s+mươi|mười|bảy|năm)\))?)"
    r"(?:\s+ngày(?:\s*\((?:\d{1,3}|mười\s+(?:lăm|năm)|bốn\s+mươi\s+lăm|ba\s+mươi|mười|bảy|năm)\s+ngày\))?)?"
    r"(?:\s*,?\s*(?:(?:(?:kể|kế)\s+từ|từ|tính\s+từ)\s*(?:ngày\s+)?|được\s+)?"
    r"(?P<relative_anchor_raw>(?:được\s+)?k[ýí](?:\s+ban\s+hành)?|ban\s+hành|"
    r"công\s+bố|đăng(?:\s+(?:trên|ký))?\s+Công\s+báo|"
    r"\d{1,2}\s+tháng\s+\d{1,2}\s+(?:năm|ngày)\s+\d{4}|"
    r"\d{1,2}\s*[/-]\s*\d{1,2}\s*[/-]\s*\d{4}))?"
    r"|\s+(?:kể\s+ngày\s+)?(?:(?:kể\s+từ|tõ|từ|kể)\s+)?(?:ngày\s+)?"
    r"(?P<date>(?:\d{1,2}\s*[/-]\s*\d{1,2}\s*[/-]\s*\d{4})|"
    r"(?:\d{1,2}\s*tháng\s+\d{1,2}\s+(?:năm|ngày)\s+\d{4})|"
    r"(?:được\s+)?k[ýí](?:\s+ban\s+hành)?|ban\s+hành|công\s+bố|"
    r"đăng\s+Công\s+báo|(?:được\s+)?(?:(?:Quốc\s+hội)\s+)?thông\s+qua)"
    r"|\s+(?:kể\s+từ|từ)\s+năm\s+ngân\s+sách\s+(?P<year_raw>\d{4})"
    r"|\s+(?P<unparsed_temporal_raw>(?:(?:bắt\s+đầu\s+)?(?:kể\s+từ|từ|kể)\b|"
    r"sau\b(?!\s+đó\b))[^.;\n]{0,500})"
    r")",
    re.IGNORECASE,
)
_VIETNAMESE_DATE = re.compile(
    r"^(\d{1,2})\s*tháng\s+(\d{1,2})\s+(?:năm|ngày)\s+(\d{4})$", re.IGNORECASE
)
_NUMERIC_DATE = re.compile(r"^(\d{1,2})\s*[/-]\s*(\d{1,2})\s*[/-]\s*(\d{4})$")
_PARENTHETICAL_DATE = re.compile(r"^\s*\(\s*(?P<date>\d{1,2}[/-]\d{1,2}[/-]\d{4})\s*\)")
_TARGET_REFERENCE = re.compile(
    r"\b(?:Điều|Khoản|Điểm|Tiết|Chương|Mục|Phụ\s+lục)\s+"
    r"(?:[^.;]|(?<=\d)\.(?=\d)){1,240}",
    re.IGNORECASE,
)
_DIRECT_EFFECTIVITY_SUBJECT = re.compile(
    r"(?:(?:Bộ\s*luật|Luật|Nghị\s*định|Thông\s*t[ưừự](?:\s+liên\s+tịch)?|"
    r"Quyết\s*định|Nghị\s+quyết(?:\s+liên\s+tịch)?|Pháp\s+lệnh|Văn\s+bản)"
    r"\s*(?:(?:này|naỳ)(?:\s+này)?|nói\s+trên)|(?:Khoản|Điểm|Điều)\s+này|"
    r"(?:Khoản|Điểm|Điều|các\s+điều).{0,180}\bcủa\s+"
    r"(?:Bộ\s+luật|Luật|Nghị\s+định|Thông\s+tư)\s+này)$",
    re.IGNORECASE,
)
_EFFECTIVITY_SECTION_PREFIX = re.compile(
    r"^(?:(?:[IVXLCDM]+|\d+)[./-]?\s*)?"
    r"(?:HIỆU\s+LỰC(?:\s+THI\s+HÀNH)?|ĐIỀU\s+KHOẢN\s+THI\s+HÀNH|"
    r"TỔ\s+CHỨC\s+THỰC\s+HIỆN)(?:\s+\d+[.)-]?)?$",
    re.IGNORECASE,
)
_PROVISION_EFFECTIVITY_PREFIX = re.compile(
    r"^[\"“]|\b(?:quy\s+định|nội\s+dung|khoản|điểm|điều|chương|mục|phụ\s+lục|"
    r"chế\s+độ|biểu\s+mẫu|mẫu)\b",
    re.IGNORECASE,
)
_NON_NORMATIVE_ACTION_OBJECT = re.compile(
    r"^(?:Sửa\s+đổi(?:,\s*bổ\s+sung)?|Bổ\s+sung(?:,\s*sửa\s+đổi)?)\s+"
    r"(?:Điều\s+lệ|(?:nội\s+dung\s+)?(?:Giấy\s+chứng\s+nhận|Giấy\s+phép|hồ\s+sơ)|"
    r"thông\s+tin|"
    r"(?:(?:các|một\s+số)\s+)?quy\s+định\s+để\b|"
    r"(?:(?:các|một\s+số)\s+)?quy\s+định\b[^.;]{0,180}:\s*"
    r"(?:thực\s+hiện\s+)?năm\b|"
    r"(?:danh\s+mục|bảng\s+giá\s+đất)\b[^.;]{0,260}\bkhi\s+cần\s+thiết\b|"
    r"nội\s+dung\s+(?:áp\s+dụng|(?:trên\s+)?(?:giấy|chứng\s+chỉ|hồ\s+sơ))\b|"
    r"các\s+nội\s+dung\b[^.;]{0,100}\bphép\s+bay\b|"
    r"nội\s+dung\b[^.;]{0,100}\bvào\s+máy\s+vi\s+tính\b)",
    re.IGNORECASE,
)
_NON_NORMATIVE_POLICY_ACTION = re.compile(
    r"^(?:Bãi\s+bỏ|Bỏ)\s+những\s+quy\s+định\b[^.;]{0,220}"
    r"(?:không\s+phản\s+ánh\s+đúng\s+thực\s+tiễn|chi\s+phí\s+thực\s+hiện)",
    re.IGNORECASE,
)
_META_ACTION_CONTEXT = re.compile(
    r"^(?:Bãi\s+bỏ|Thay\s+thế)\s+"
    r"(?:(?:toàn\s+bộ|một\s+phần)(?:\s+nội\s+dung)?\s+(?:của\s+)?|nội\s+dung\s+của\s+)?"
    r"văn\s+bản\b[^.;]{0,180}\b"
    r"(?:(?:được\s+)?áp\s+dụng\s+(?:trong|như\s+sau)|trong\s+(?:các\s+)?trường\s+hợp)",
    re.IGNORECASE,
)
_META_ACTION_HEADING = re.compile(
    r"\bhình\s+thức\s+xử\s+lý\s+(?:nội\s+dung\s+)?văn\s+bản\b",
    re.IGNORECASE,
)
_NON_EXECUTED_PASSIVE_REPEAL = re.compile(
    r"\b(?:cho\s+đến\s+khi|trừ\s+khi)\s+được\s+(?:bãi\s+)?bỏ\b"
    r"|\b(?:sẽ|chưa)\s+được\s+(?:bãi\s+)?bỏ\b"
    r"|\bkhi\b[^.;]{0,400}\bđược\s+(?:bãi\s+)?bỏ\b",
    re.IGNORECASE,
)
_NON_NORMATIVE_PASSIVE_ACTION = re.compile(r"^Từ\s+khi\b", re.IGNORECASE)
_NON_NORMATIVE_PASSIVE_REPLACE = re.compile(
    r"\b(?:các\s+)?thông\s+tin\s+này\s+được\s+thay\s+thế\s+bằng\b",
    re.IGNORECASE,
)
_LEADING_ITEM_LABEL = re.compile(
    r"^(?:(?:\(?[a-zđ]\)?|\d{1,3})[.)-])\s+",
    re.IGNORECASE,
)
_GENERIC_TEXT_ACTION = re.compile(
    r"^(?:Sửa\s+đổi(?:,\s*bổ\s+sung)?|Bổ\s+sung)\s+"
    r"(?:(?:một\s+số|các)\s+)?"
    r"(?:tên|cụm\s+từ|từ|chữ|nội\s+dung|quy\s+định|danh\s+mục)\b",
    re.IGNORECASE,
)
_NORMATIVE_TEXT_CUE = re.compile(
    r"\b(?:như\s+sau|vào(?:\s+sau)?|tại)\b"
    r"|\bthành\s*:?[ \t]*(?:[\"“]|Điều|Khoản|Điểm|Mục|Chương|Phụ\s+lục|Mẫu|\d)"
    r"|\bbằng\s+(?:cụm\s+từ|từ|nội\s+dung|[\"“])"
    r"|\bcủa\s+(?:Điều|Khoản|Điểm|Mục|Chương|Phụ\s+lục|Mẫu|"
    r"Thông\s+tư|Nghị\s+định|Quyết\s+định|Luật|Bộ\s+luật)\b"
    r"|(?:Thông\s+tư|Nghị\s+định|Quyết\s+định|Luật|Bộ\s+luật)\s+số\s+"
    r"|:\s*[\"“]?",
    re.IGNORECASE,
)


def _utc_now() -> str:
    return datetime.now(UTC).isoformat()


def _structure_nodes(structure_dir: Path, catalog_sha256: str) -> tuple[dict, Path]:
    run_path = structure_dir / "run.json"
    nodes_path = structure_dir / "structure_candidates.jsonl"
    try:
        run = json.loads(run_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as error:
        raise LegalCandidateError(f"invalid structure run: {run_path}") from error
    if not isinstance(run, dict):
        raise LegalCandidateError(f"invalid structure run: {run_path}")
    expected_sha256 = run.get("output_sha256", {}).get(nodes_path.name)
    if (
        run.get("status") != "SUCCEEDED"
        or run.get("catalog_sha256") != catalog_sha256
        or not isinstance(expected_sha256, str)
        or not nodes_path.is_file()
        or _sha256(nodes_path) != expected_sha256
    ):
        raise LegalCandidateError("structure candidates are not a verified catalog-matching output")
    return run, nodes_path


def _context(text: str, start: int, end: int) -> tuple[str, int, int]:
    text_replacement = bool(re.match(r"thay\s+thế\s+(?:cụm\s+)?từ\b", text[start:], re.IGNORECASE))
    boundary = r"(?<!\d)\.|\.(?!\d)|\n" if text_replacement else r"(?<!\d)\.|\.(?!\d)|[;\n]"
    boundaries = [match.start() for match in re.finditer(boundary, text)]
    left = max((position for position in boundaries if position < start), default=-1) + 1
    right = next((position + 1 for position in boundaries if position >= end), len(text))
    if text_replacement:
        next_action = re.search(
            r";\s*(?:Sửa\s+đổi|Bổ\s+sung|Thay\s+thế|Bãi\s+bỏ)\b", text[end:right], re.IGNORECASE
        )
        if next_action:
            right = end + next_action.start() + 1
    if right - left > 1200 and not text_replacement:
        left = max(left, start - 500)
        right = min(right, end + 500)
    raw = text[left:right]
    context = raw.strip()
    context_start = left + len(raw) - len(raw.lstrip())
    return context, context_start, context_start + len(context)


def _target_references(context: str) -> list[str]:
    # Không biến dẫn chiếu trong nội dung thay thế thành target của hành động.
    parts = re.split(r'\bnhư\s+sau\b|:\s*[“"]', context, maxsplit=1, flags=re.IGNORECASE)
    if len(parts) > 1 and _TARGET_REFERENCE.search(parts[0]):
        context = parts[0]
    else:
        context = re.sub(r'[“"][^”"]*(?:[”"]|$)', " ", context)
    return list(
        dict.fromkeys(match.group().strip() for match in _TARGET_REFERENCE.finditer(context))
    )


def _vbhn_document_candidates(catalog: dict) -> set[str]:
    candidates = set()
    for artifact in catalog.get("artifacts", []):
        key = artifact.get("artifact_key")
        document_key = artifact.get("document_key")
        if (
            isinstance(key, str)
            and key.startswith("vbpl-")
            and key.endswith("-record")
            and isinstance(document_key, str)
            and "/VBHN-" in document_key.upper()
        ):
            candidates.add(f"vbpl:{key.removeprefix('vbpl-').removesuffix('-record')}")
    return candidates


def _is_direct_action(
    action_type: str, context: str, match_start: int, heading_context: tuple[str, ...]
) -> bool:
    context = context.strip()
    if action_type == "REPEAL" and re.match(
        r"hết\s+hiệu\s+lực", context[match_start:], re.IGNORECASE
    ):
        from labor_law_rag.cross_document.action_targets import _DOCUMENT_NUMBER
        from labor_law_rag.cross_document.domain_relations import _relation_context_kind

        return any(
            _relation_context_kind(context, match.start(), match.end())[0] == "REPEALS"
            for match in _DOCUMENT_NUMBER.finditer(context[:match_start])
        )
    action_context = context
    label_match = _LEADING_ITEM_LABEL.match(context)
    if label_match is not None and match_start >= label_match.end():
        action_context = context[label_match.end() :]
        match_start -= label_match.end()
    direct_match = _DIRECT_ACTION_CONTEXT[action_type].search(action_context)
    passive_match = _PASSIVE_ACTION_CONTEXT.get(action_type)
    if direct_match is None and passive_match is not None:
        direct_match = passive_match.search(action_context)
    compound_match = _COMPOUND_ACTION_CONTEXT.search(action_context)
    if (
        compound_match is not None
        and match_start < compound_match.end()
        and not (action_type == "ADD" and re.match(r"^Sửa\s+đổi", action_context, re.IGNORECASE))
    ):
        direct_match = compound_match
    if (
        _NON_NORMATIVE_ACTION_OBJECT.search(action_context)
        or _NON_NORMATIVE_POLICY_ACTION.search(action_context)
        or _META_ACTION_CONTEXT.search(action_context)
        or _NON_NORMATIVE_PASSIVE_ACTION.search(action_context)
        or re.search(r"\bđã\s+được\s*$", action_context[:match_start], re.IGNORECASE)
        or (action_type == "REPLACE" and _NON_NORMATIVE_PASSIVE_REPLACE.search(action_context))
        or any(_META_ACTION_HEADING.search(heading) for heading in heading_context)
        or (action_type == "REPEAL" and _NON_EXECUTED_PASSIVE_REPEAL.search(context))
        or direct_match is None
        or match_start >= direct_match.end()
    ):
        return False
    if action_type == "AMEND" and not re.match(r"^Sửa\s+đổi\b", action_context, re.IGNORECASE):
        direct_actions = list(
            _ACTION_PATTERNS["AMEND"].finditer(action_context, 0, direct_match.end())
        )
        if not direct_actions or match_start != direct_actions[-1].start():
            return False
    return not _GENERIC_TEXT_ACTION.search(action_context) or bool(
        _NORMATIVE_TEXT_CUE.search(action_context)
    )


def _effectivity_subject(context: str, expression: str) -> tuple[str, str, str] | None:
    match_start = context.casefold().find(expression.casefold())
    if match_start < 0:
        return None
    subject = _DIRECT_EFFECTIVITY_SUBJECT.search(context[:match_start].strip())
    if subject is None:
        return None
    subject_raw = subject.group().strip()
    scope = "REFERENCED_DOCUMENT" if "nói trên" in subject_raw.casefold() else "ASSERTING_DOCUMENT"
    kind = (
        "DOCUMENT"
        if re.match(
            r"^(?:Bộ\s*luật|Luật|Nghị\s*định|Thông\s*t[ưừự](?:\s+liên\s+tịch)?|"
            r"Quyết\s*định|Nghị\s+quyết(?:\s+liên\s+tịch)?|Pháp\s+lệnh|"
            r"Văn\s+bản)\b",
            subject_raw,
            re.IGNORECASE,
        )
        else "PROVISION"
    )
    leading = context[:match_start].strip()[: subject.start()].strip(" :-\t")
    if (
        kind == "DOCUMENT"
        and leading
        and not _EFFECTIVITY_SECTION_PREFIX.fullmatch(leading)
        and _PROVISION_EFFECTIVITY_PREFIX.search(leading)
    ):
        subject_raw = context[:match_start].strip()
        kind = "PROVISION"
    return scope, subject_raw, kind


def _parse_date(value: str) -> tuple[str | None, str]:
    if re.fullmatch(
        r"(?:(?:được\s+)?k[ýí](?:\s+ban\s+hành)?|ban\s+hành|"
        r"(?:được\s+)?(?:(?:Quốc\s+hội)\s+)?thông\s+qua)",
        value,
        re.IGNORECASE,
    ):
        return None, "RELATIVE_DATE_UNRESOLVED"
    if re.fullmatch(r"(?:công\s+bố|đăng\s+Công\s+báo)", value, re.IGNORECASE):
        return None, "RELATIVE_PUBLICATION_DATE_UNRESOLVED"
    try:
        match = _NUMERIC_DATE.fullmatch(value)
        if match:
            return date(
                int(match.group(3)), int(match.group(2)), int(match.group(1))
            ).isoformat(), "DATE_PARSED"
        match = _VIETNAMESE_DATE.fullmatch(value)
        if match:
            return date(
                int(match.group(3)), int(match.group(2)), int(match.group(1))
            ).isoformat(), "DATE_PARSED"
    except ValueError:
        pass
    return None, "DATE_UNPARSEABLE"


def _parse_relative_offset(value: str) -> int | None:
    numeric = re.search(r"\d{1,3}", value)
    if numeric is not None:
        return int(numeric.group())
    return {
        "năm": 5,
        "bảy": 7,
        "mười": 10,
        "mười lăm": 15,
        "mười năm": 15,
        "ba mươi": 30,
        "bốn mươi lăm": 45,
    }.get(" ".join(value.casefold().split()))


def _parse_context_date(context: str, expression_end: int) -> tuple[str | None, str | None]:
    match = _PARENTHETICAL_DATE.match(context[expression_end:])
    if match is None:
        return None, None
    normalized, status = _parse_date(match.group("date"))
    return (normalized, match.group("date")) if status == "DATE_PARSED" else (None, None)


def _source(
    node: dict,
    start: int,
    end: int,
    context: str,
    context_start: int,
    context_end: int,
    ancestor_context: list[dict],
) -> dict:
    span_segments = project_source_segments(node, start, end)
    context_segments = project_source_segments(node, context_start, context_end)
    locator = span_segments[0]["locator"] if span_segments else node.get("source_locator")
    return {
        "asserting_node_candidate_id": node["node_candidate_id"],
        "asserting_node_type": node.get("node_type"),
        "asserting_label_raw": node.get("label_raw"),
        "asserting_heading_text": node.get("heading_text"),
        "asserting_structure_path": node.get("structure_path"),
        "asserting_document_id": node.get("document_id"),
        "asserting_document_candidate_id": node.get("document_candidate_id"),
        "identity_status": node.get("identity_status"),
        "artifact_id": node.get("artifact_id"),
        "artifact_locator": locator,
        "source_content_sha256": node.get("direct_content_sha256"),
        "source_span_start": start,
        "source_span_end": end,
        "source_span_text": node["direct_content"][start:end],
        "source_span_segments": span_segments,
        "source_context_start": context_start,
        "source_context_end": context_end,
        "source_context": context,
        "source_context_segments": context_segments,
        "structure_issues": node.get("structure_issues", []),
        "ancestor_context": ancestor_context,
        "verification_status": "CANDIDATE",
        "candidate_basis": "STRUCTURE_TEXT_CONTEXT_RULES_V17",
    }


def _document_list_source_context(parent: dict, child: dict) -> dict:
    """Giữ câu dẫn và mục liệt kê trong cùng context với locator riêng của từng đoạn."""
    content = parent["direct_content"]
    child_text = child["direct_content"]
    shift = len(content) + 1
    parent_segments = project_source_segments(parent, 0, len(content)) or [
        {"start": 0, "end": len(content), "locator": parent["source_locator"]}
    ]
    child_segments = project_source_segments(child, 0, len(child_text)) or [
        {"start": 0, "end": len(child_text), "locator": child["source_locator"]}
    ]
    segments = parent_segments + [
        segment | {"start": segment["start"] + shift, "end": segment["end"] + shift}
        for segment in child_segments
    ]
    return parent | {
        "direct_content": content + " " + child_text,
        "direct_content_segments": segments,
    }


def _document_list_children(path: Path) -> dict[str, list[dict]]:
    """Nối lệnh ở câu dẫn với từng mục trực tiếp, không lấy số hiệu bên trong tên làm chủ thể."""
    declarations = set()
    children = {}
    for line in path.open(encoding="utf-8"):
        node = json.loads(line)
        content = node.get("direct_content") or ""
        if re.search(
            r"(?:\bbãi\s+bỏ\b[^.;]{0,240}(?:sau\s+đây|sau)|"
            r"\bsau\s+đây\s+hết\s+hiệu\s+lực(?:\s+thi\s+hành)?"
            r"(?:\s+kể\s+từ\s+ngày\s+(?:Thông\s+tư|Nghị\s+định|Luật|Bộ\s+luật|Quyết\s+định)"
            r"\s+này\s+có\s+hiệu\s+lực(?:\s+thi\s+hành)?)?)\s*:\s*$",
            content,
            re.IGNORECASE,
        ) and not content.lstrip().startswith(('"', "“")):
            declarations.add(node["node_candidate_id"])
        parent_id = node.get("parent_node_candidate_id")
        if parent_id in declarations and node.get("node_type") in {"CLAUSE", "POINT"} and content:
            children.setdefault(parent_id, []).append(node)
    return children


def extract_legal_candidates(
    catalog_path: str | Path, structure_dir: str | Path, output_dir: str | Path
) -> dict:
    """Chỉ trích xuất ứng viên; không tạo phiên bản, khoảng hiệu lực hoặc cạnh đồ thị đã xác minh."""

    catalog, catalog_sha256 = load_catalog(catalog_path)
    vbhn_documents = _vbhn_document_candidates(catalog)
    structure_dir = Path(structure_dir)
    structure_run, nodes_path = _structure_nodes(structure_dir, catalog_sha256)
    list_children = _document_list_children(nodes_path)
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    names = ("legislative_action_candidates.jsonl", "effectivity_candidates.jsonl")
    temporary_paths: dict[str, Path] = {}
    files = {}
    counts = {
        "structure_nodes": 0,
        "vbhn_structure_nodes_skipped": 0,
        "action_candidates": {},
        "discarded_action_matches": {},
        "effectivity_candidates": 0,
        "discarded_effectivity_matches": 0,
    }
    started_at = _utc_now()
    legal_candidates_run_id = str(uuid.uuid4())
    current_document_id = None
    headings_by_path: dict[tuple[str, ...], dict] = {}
    ancestors_by_id: dict[str, list[dict]] = {}

    try:
        for name in names:
            file = tempfile.NamedTemporaryFile(  # noqa: SIM115 - được đóng trong khối finally
                "w", encoding="utf-8", dir=output_dir, delete=False
            )
            files[name] = file
            temporary_paths[name] = Path(file.name)
        with nodes_path.open(encoding="utf-8") as nodes:
            for line_number, line in enumerate(nodes, 1):
                try:
                    node = json.loads(line)
                except json.JSONDecodeError as error:
                    raise LegalCandidateError(
                        f"invalid structure JSON at {nodes_path}:{line_number}"
                    ) from error
                if not isinstance(node, dict) or not isinstance(node.get("node_candidate_id"), str):
                    raise LegalCandidateError(
                        f"invalid structure node at {nodes_path}:{line_number}"
                    )
                document_id = node.get("document_id")
                if document_id != current_document_id:
                    current_document_id = document_id
                    headings_by_path.clear()
                    ancestors_by_id.clear()
                structure_path = node.get("structure_path")
                path = (
                    tuple(structure_path)
                    if isinstance(structure_path, list)
                    and all(isinstance(part, str) for part in structure_path)
                    else ()
                )
                ancestor_context = [
                    headings_by_path[prefix]
                    for depth in range(1, len(path))
                    if (prefix := path[:depth]) in headings_by_path
                ]
                if "parent_node_candidate_id" in node:
                    parent_id = node["parent_node_candidate_id"]
                    if parent_id is not None and parent_id not in ancestors_by_id:
                        raise LegalCandidateError(
                            f"missing or unordered parent at line {line_number}"
                        )
                    ancestor_context = ancestors_by_id[parent_id] if parent_id is not None else []
                if node["node_candidate_id"] in ancestors_by_id:
                    raise LegalCandidateError(f"duplicate structure node at line {line_number}")
                heading_text = node.get("heading_text")
                if path and isinstance(heading_text, str) and heading_text:
                    headings_by_path[path] = {
                        "node_candidate_id": node["node_candidate_id"],
                        "node_type": node.get("node_type"),
                        "label_raw": node.get("label_raw"),
                        "heading_text": heading_text,
                        "source_locator": node.get("source_locator"),
                    }
                ancestors_by_id[node["node_candidate_id"]] = ancestor_context + (
                    [headings_by_path[path]]
                    if path and isinstance(heading_text, str) and heading_text
                    else []
                )
                content = node.get("direct_content")
                if not isinstance(content, str) or not content:
                    continue
                if hashlib.sha256(content.encode()).hexdigest() != node.get(
                    "direct_content_sha256"
                ):
                    raise LegalCandidateError(
                        f"structure content hash differs at {nodes_path}:{line_number}"
                    )
                counts["structure_nodes"] += 1
                if node.get("document_candidate_id") in vbhn_documents:
                    counts["vbhn_structure_nodes_skipped"] += 1
                    continue
                children = list_children.get(node["node_candidate_id"], [])
                if children:
                    match = _ACTION_PATTERNS["REPEAL"].search(content)
                    for child in children:
                        if match is None:
                            break
                        child_text = child["direct_content"]
                        source_node = _document_list_source_context(node, child)
                        context = source_node["direct_content"]
                        candidate = _source(
                            source_node,
                            match.start(),
                            match.end(),
                            context,
                            0,
                            len(context),
                            ancestor_context,
                        )
                        candidate |= {
                            "action_candidate_id": _stable_id(
                                "legislative-action-candidate",
                                node["node_candidate_id"],
                                "REPEAL",
                                match.start(),
                                match.end(),
                                child["node_candidate_id"],
                            ),
                            "action_type": "REPEAL",
                            "action_verb_raw": match.group(),
                            "target_references_raw": _target_references(child_text),
                            "document_list_operation": True,
                            "source_list_item_node_candidate_id": child["node_candidate_id"],
                            "source_list_item_locator": child["source_locator"],
                        }
                        _write_line(files["legislative_action_candidates.jsonl"], candidate)
                        counts["action_candidates"]["REPEAL"] = (
                            counts["action_candidates"].get("REPEAL", 0) + 1
                        )
                for action_type, pattern in _ACTION_PATTERNS.items():
                    for match in pattern.finditer(content):
                        if children and action_type == "REPEAL":
                            continue
                        context, context_start, context_end = _context(
                            content, match.start(), match.end()
                        )
                        if (
                            node.get("node_type") == "ARTICLE"
                            and re.match(
                                r"^Điều\s+\d+[a-zđ]?\.\s+Sửa\s+đổi(?:,\s*bổ\s+sung)?\s+"
                                r"(?:Luật|Bộ\s+luật|Nghị\s+định|Thông\s+tư)\b",
                                node.get("heading_text") or "",
                                re.IGNORECASE,
                            )
                            and any(
                                segment["start"] == match.start() and segment["start"] > 0
                                for segment in node.get("direct_content_segments", [])
                            )
                        ):
                            context, local_start, local_end = _context(
                                content[match.start() :], 0, match.end() - match.start()
                            )
                            context_start = match.start() + local_start
                            context_end = match.start() + local_end
                        if not _is_direct_action(
                            action_type,
                            context,
                            match.start() - context_start,
                            tuple(
                                heading
                                for heading in (
                                    node.get("heading_text"),
                                    *(item["heading_text"] for item in ancestor_context),
                                )
                                if isinstance(heading, str)
                            ),
                        ):
                            counts["discarded_action_matches"][action_type] = (
                                counts["discarded_action_matches"].get(action_type, 0) + 1
                            )
                            continue
                        _write_line(
                            files["legislative_action_candidates.jsonl"],
                            _source(
                                node,
                                match.start(),
                                match.end(),
                                context,
                                context_start,
                                context_end,
                                ancestor_context,
                            )
                            | {
                                "action_candidate_id": _stable_id(
                                    "legislative-action-candidate",
                                    node["node_candidate_id"],
                                    action_type,
                                    match.start(),
                                    match.end(),
                                ),
                                "action_type": action_type,
                                "action_verb_raw": match.group(),
                                "target_references_raw": _target_references(context),
                            },
                        )
                        counts["action_candidates"][action_type] = (
                            counts["action_candidates"].get(action_type, 0) + 1
                        )
                for match in _EFFECTIVITY_PATTERN.finditer(content):
                    context, context_start, context_end = _context(
                        content, match.start(), match.end()
                    )
                    subject = _effectivity_subject(context, match.group())
                    if subject is None:
                        counts["discarded_effectivity_matches"] += 1
                        continue
                    subject_scope, subject_raw, subject_kind = subject
                    relative_offset_raw = match.group("relative_offset_raw")
                    relative_anchor_raw = match.group("relative_anchor_raw")
                    immediate_raw = match.group("immediate_raw")
                    year_raw = match.group("year_raw")
                    unparsed_temporal_raw = match.group("unparsed_temporal_raw")
                    relative_offset_days = None
                    if relative_offset_raw is not None:
                        relative_offset_days = _parse_relative_offset(relative_offset_raw)
                        date_raw = relative_anchor_raw or relative_offset_raw
                        if relative_anchor_raw is None:
                            date_status = "RELATIVE_OFFSET_ANCHOR_UNRESOLVED"
                        elif re.fullmatch(
                            r"(?:(?:được\s+)?ký(?:\s+ban\s+hành)?|ban\s+hành)",
                            relative_anchor_raw,
                            re.IGNORECASE,
                        ):
                            date_status = "RELATIVE_OFFSET_UNRESOLVED"
                        elif _VIETNAMESE_DATE.fullmatch(
                            relative_anchor_raw
                        ) or _NUMERIC_DATE.fullmatch(relative_anchor_raw):
                            date_status = "RELATIVE_OFFSET_EXPLICIT_DATE_UNRESOLVED"
                        else:
                            date_status = "RELATIVE_OFFSET_PUBLICATION_DATE_UNRESOLVED"
                        date_normalized = None
                    elif immediate_raw is not None:
                        date_raw = immediate_raw
                        date_normalized = None
                        date_status = "RELATIVE_IMMEDIATE_UNRESOLVED"
                    elif year_raw is not None:
                        date_raw = year_raw
                        date_normalized = None
                        date_status = "YEAR_ONLY_UNRESOLVED"
                    elif unparsed_temporal_raw is not None:
                        date_raw = unparsed_temporal_raw
                        date_normalized = None
                        date_status = "EFFECTIVITY_EXPRESSION_UNPARSED"
                    else:
                        date_raw = match.group("date")
                        date_normalized, date_status = _parse_date(date_raw)
                    date_basis = None
                    date_context_raw = None
                    if date_status in {
                        "RELATIVE_DATE_UNRESOLVED",
                        "RELATIVE_PUBLICATION_DATE_UNRESOLVED",
                    }:
                        date_normalized, date_context_raw = _parse_context_date(
                            context, match.end() - context_start
                        )
                        if date_normalized is not None:
                            date_status = "DATE_PARSED_FROM_CONTEXT"
                            date_basis = "INLINE_PARENTHETICAL_DATE"
                    _write_line(
                        files["effectivity_candidates.jsonl"],
                        _source(
                            node,
                            match.start(),
                            match.end(),
                            context,
                            context_start,
                            context_end,
                            ancestor_context,
                        )
                        | {
                            "effectivity_candidate_id": _stable_id(
                                "effectivity-candidate",
                                node["node_candidate_id"],
                                match.start(),
                                match.end(),
                            ),
                            "expression_raw": match.group(),
                            "date_raw": date_raw,
                            "date_context_raw": date_context_raw,
                            "date_normalized_candidate": date_normalized,
                            "date_resolution_status": date_status,
                            "date_resolution_basis": date_basis,
                            "relative_offset_days": relative_offset_days,
                            "relative_anchor_raw": relative_anchor_raw,
                            "effectivity_subject_scope": subject_scope,
                            "effectivity_subject_raw": subject_raw,
                            "effectivity_subject_kind": subject_kind,
                            "candidate_basis": "STRUCTURE_TEXT_CONTEXT_RULES_V12",
                        },
                    )
                    counts["effectivity_candidates"] += 1
        for file in files.values():
            file.flush()
            os.fsync(file.fileno())
            file.close()
        files.clear()
        for name, temporary_path in temporary_paths.items():
            temporary_path.replace(output_dir / name)
    finally:
        for file in files.values():
            file.close()
        for path in temporary_paths.values():
            if path.exists():
                path.unlink()

    output_sha256 = {name: _sha256(output_dir / name) for name in names}
    run = {
        "schema_version": 1,
        "legal_candidates_run_id": legal_candidates_run_id,
        "snapshot_cutoff": catalog["snapshot_cutoff"],
        "catalog_path": Path(catalog_path).as_posix(),
        "catalog_sha256": catalog_sha256,
        "structure_dir": structure_dir.as_posix(),
        "input_structure_run_id": structure_run.get("structure_run_id"),
        "input_structure_candidates_sha256": structure_run["output_sha256"][nodes_path.name],
        "started_at": started_at,
        "ended_at": _utc_now(),
        "status": "SUCCEEDED",
        "counts": counts,
        "output_sha256": output_sha256,
    }
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=output_dir, delete=False) as file:
        json.dump(run, file, ensure_ascii=False, indent=2)
        file.write("\n")
        file.flush()
        os.fsync(file.fileno())
        temporary_run = Path(file.name)
    temporary_run.replace(output_dir / "run.json")
    return run


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("catalog")
    parser.add_argument("structure_dir")
    parser.add_argument("output_dir")
    args = parser.parse_args(argv)
    try:
        result = extract_legal_candidates(args.catalog, args.structure_dir, args.output_dir)
    except (OSError, ValueError) as error:
        parser.exit(1, f"error: {error}\n")
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
