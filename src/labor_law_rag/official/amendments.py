"""Cạnh cấp Điều từ văn bản sửa đổi: "Sửa đổi, bổ sung Điều N ... như sau", "Bổ sung Điều Na", "Bãi bỏ Điều N".

Văn bản sửa đổi Việt Nam thường có Điều dẫn ("Điều 1. Sửa đổi, bổ sung một số điều của Nghị định số X") rồi từng mục
đánh số 1., 2., ... mỗi mục nói rõ Điều bị tác động; văn bản sửa đổi ngắn thì mỗi Điều là một lần sửa ("Điều 7. Sửa đổi
Điều 12 Thông tư số Y"). Hàm này đọc một Điều của văn bản sửa đổi, tìm văn bản đích ở câu dẫn (số hiệu hoặc tên luật), rồi
từng mục để lấy (hành động, Điều đích). Chỉ nhận mục bắt đầu bằng động từ sửa đổi và chỉ ở ngoài đoạn trích dẫn nguyên văn.
Điều đích phải có trong `provisions` của văn bản đích, trừ hành động `INSERT` (thêm Điều mới). Không ghi cạnh tự trỏ.

Đây là cạnh suy từ nội dung bằng quy tắc; độ chính xác phải đo riêng trước khi dùng làm bằng chứng.
"""

from __future__ import annotations

import re

from .citations import CitationIndex, clean

HEADING = re.compile(r"^\s*Điều\s+\d+[a-zđ]?\.\s*", re.IGNORECASE)
ITEM = re.compile(r"^\s*(\d{1,3})\.\s+(\S.*)$")
ARTICLE = re.compile(r"điều\s+(\d+[a-zđ]?)(?![\d/])", re.IGNORECASE)
VERB_START = re.compile(
    r"^(sửa đổi|bổ sung|bãi bỏ|hủy bỏ|huỷ bỏ|bỏ|thay thế|đính chính)\b"
    r"|^điều\s+\d+[a-zđ]?\s+(?:được\s+)?(sửa đổi|bổ sung|bãi bỏ|thay thế)\b",
    re.IGNORECASE,
)
LEAD_VERBS = re.compile(r"sửa đổi|bổ sung|bãi bỏ|thay thế|đính chính", re.IGNORECASE)
LEAD_WINDOW = 400


def _action(head: str) -> str | None:
    text = head.lower()
    match = VERB_START.match(text)
    if not match:
        return None
    if match.group(2):  # "Điều N được sửa đổi/bổ sung/bãi bỏ/thay thế": tác động lên chính Điều N
        return {"bãi bỏ": "REPEAL", "thay thế": "REPLACE"}.get(match.group(2).lower(), "AMEND")
    verb = match.group(1).lower()
    if verb == "sửa đổi":
        return "AMEND"
    if verb == "bổ sung":
        return "INSERT"
    if verb in {"bãi bỏ", "hủy bỏ", "huỷ bỏ", "bỏ"}:
        return "REPEAL"
    if verb == "thay thế":
        return "REPLACE"
    return "AMEND"


def _items(text: str) -> list[tuple[str, str]]:
    """Các mục đánh số ở đầu dòng, bỏ dòng nằm trong đoạn trích nguyên văn (giữa “ và ”)."""
    result, depth = [], 0
    for line in text.splitlines():
        if depth <= 0:
            found = ITEM.match(line)
            if found:
                result.append((found.group(1), found.group(2)))
        depth += line.count("“") - line.count("”")
    return result


def amendment_edges(
    index: CitationIndex, text: str, pub: str | None, own_doc_id: str | None = None
) -> list[dict]:
    """Cạnh (hành động, văn bản đích, Điều đích) trong một Điều của văn bản sửa đổi; rỗng nếu không phải dạng sửa đổi."""
    raw = text.replace("\r", "")
    body = HEADING.sub("", raw, count=1)
    lead = clean(body)[:LEAD_WINDOW]
    if not LEAD_VERBS.search(lead):
        return []
    mentions = [m for m in index.doc_mentions(lead, pub) if m[1] is not None]
    if not mentions:
        return []
    target = mentions[0][1]
    if target["id"] == own_doc_id:
        return []
    labels = index.labels.get(target["id"], set())
    items = _items(body)
    spans = items or [("", clean(body))]
    edges = []
    for number, rest in spans:
        head = re.split(r"như sau|:|;|“", rest, maxsplit=1)[0].strip()
        action = _action(head)
        if action is None:
            continue
        cut = [m[0] for m in index.doc_mentions(head, pub)]
        scope = head[: min(cut)] if cut else head
        found = [m.group(1).lower() for m in ARTICLE.finditer(scope)]
        if action == "INSERT":
            found = found[:1]  # "Bổ sung Điều 69a vào sau Điều 69": chỉ Điều mới là đích
        for label in dict.fromkeys(found):
            if action != "INSERT" and label not in labels:
                continue
            edges.append(
                {
                    "action": action,
                    "target_doc_id": target["id"],
                    "target_doc_number": target.get("number"),
                    "target_label": label,
                    "item": number,
                }
            )
    return edges
