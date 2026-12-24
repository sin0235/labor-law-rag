"""Quan hệ giữa văn bản suy từ nội dung chính thức khi gateway không trả `references`.

Hai cách nhận diện văn bản được nhắc tới: (1) số hiệu (`45/2019/QH14`), (2) cặp (loại văn bản, ngày ban hành) trong
cụm "Luật Tổ chức Chính phủ ngày 25 tháng 12 năm 2001" khi không có số hiệu. Loại quan hệ theo vị trí và từ khóa:
đoạn "Căn cứ" là LEGAL_BASIS; tiêu đề sửa đổi, hướng dẫn; câu có "thay thế" hoặc "bãi bỏ" trong thân văn bản.
Mọi quy tắc được đo trên quan hệ chính thức của 1.111 văn bản cũ, xem `artifacts/runs/expand/official_relations_calibration_*`.
"""

from __future__ import annotations

import re
import unicodedata

from bs4 import BeautifulSoup

NUMBER = re.compile(
    r"(?<![\w/])(\d{1,4}(?:-\d{1,3})?/(?:\d{4}/)?[A-ZĐÐ][A-Za-zĐđÐ0-9]*(?:[-/][A-Za-zĐđÐ0-9]+)*)"
)
DATED = re.compile(
    r"(Luật|Bộ luật|Pháp lệnh|Nghị định|Nghị quyết|Thông tư liên tịch|Thông tư|Quyết định|Chỉ thị)"
    r"\s+([^;:\n]{0,160}?)\s*ngày\s+(\d{1,2})\s+tháng\s+(\d{1,2})\s+năm\s+(\d{4})"
)
TYPE_ALIAS = {"Bộ luật": "Luật"}


def norm_number(value: str) -> str:
    text = unicodedata.normalize("NFKC", value).replace("Ð", "Đ").replace("ð", "đ")
    return re.sub(r"\s+", "", text).casefold()


def paragraphs(content: str) -> list[str]:
    soup = BeautifulSoup(content, "html.parser")
    result = []
    for node in soup.find_all(["p", "div"]):
        if node.find(["p", "div"]):  # chỉ lấy nút lá để không lặp đoạn
            continue
        text = node.get_text(" ", strip=True)
        if text:
            result.append(text)
    return result


def split_parts(paras: list[str]) -> tuple[list[str], list[str], list[str]]:
    """(tiêu đề, đoạn căn cứ ở phần mở đầu, thân văn bản)."""
    first_basis = next((i for i, p in enumerate(paras[:60]) if p.startswith("Căn cứ")), None)
    first_article = next((i for i, p in enumerate(paras) if re.match(r"Điều 1\b", p)), len(paras))
    if first_basis is None:
        return paras[: min(4, len(paras))], [], paras[min(4, len(paras)) :]
    basis_end = max(
        (i for i, p in enumerate(paras[:first_article]) if p.startswith("Căn cứ")),
        default=first_basis,
    )
    return paras[:first_basis], paras[first_basis : basis_end + 1], paras[basis_end + 1 :]


def mentions(text: str) -> tuple[list[str], list[tuple[str, str, str]]]:
    """(số hiệu chuẩn hóa, [(loại, tên, ngày ISO)])."""
    numbers = [norm_number(m) for m in NUMBER.findall(text)]
    dated = []
    for kind, name, d, m, y in DATED.findall(text):
        dated.append((TYPE_ALIAS.get(kind, kind), name.strip(), f"{y}-{int(m):02d}-{int(d):02d}"))
    return numbers, dated


def _relation_type(part: str, text: str) -> str:
    low = text.casefold()
    if part == "basis":
        return "LEGAL_BASIS"
    if part == "title":
        if re.search(r"sửa đổi|bổ sung", low):
            return "AMENDS"
        if re.search(r"hướng dẫn|quy định chi tiết", low):
            return "DETAILS_OR_GUIDES"
        return "REFERENCES"
    if re.search(r"thay thế", low):
        return "REPLACES"
    if re.search(r"bãi bỏ|hết hiệu lực", low):
        return "REPEALS"
    if re.search(r"sửa đổi|bổ sung", low):
        return "AMENDS"
    return "REFERENCES"


class Index:
    """Tra văn bản theo số hiệu và theo (loại, ngày ban hành) từ các dòng `documents.jsonl`."""

    def __init__(self, documents):
        self.by_number: dict[str, list[dict]] = {}
        self.by_kind_date: dict[tuple[str, str], list[dict]] = {}
        for doc in documents:
            if doc.get("number"):
                self.by_number.setdefault(norm_number(doc["number"]), []).append(doc)
            if doc.get("doc_type") and doc.get("issue_date"):
                self.by_kind_date.setdefault((doc["doc_type"], doc["issue_date"]), []).append(doc)

    def resolve_number(self, number: str, source: dict) -> dict | None:
        found = self.by_number.get(number, [])
        cutoff = source.get("issue_date") or "9999"
        found = [
            d for d in found if d["id"] != source["id"] and (d.get("issue_date") or "") <= cutoff
        ]
        return found[0] if len(found) == 1 else None

    def resolve_dated(self, kind: str, name: str, date: str, source: dict) -> dict | None:
        found = [d for d in self.by_kind_date.get((kind, date), []) if d["id"] != source["id"]]
        if len(found) == 1:
            return found[0]
        words = set(re.findall(r"\w+", unicodedata.normalize("NFKC", name).casefold()))
        if not found or not words:
            return None
        scored = sorted(
            (
                (
                    len(words & set(re.findall(r"\w+", (d.get("title") or "").casefold())))
                    / len(words),
                    d,
                )
                for d in found
            ),
            key=lambda x: -x[0],
        )
        top = scored[0]
        return top[1] if top[0] >= 0.6 and (len(scored) == 1 or top[0] > scored[1][0]) else None


def text_relations(source: dict, content: str, index: Index) -> list[dict]:
    """`source` là dòng documents.jsonl của văn bản nguồn; trả cạnh (id nguồn, id đích, loại, vị trí)."""
    title, basis, body = split_parts(paragraphs(content))
    edges: dict[tuple[str, str], dict] = {}
    for part, texts in (("title", title), ("basis", basis), ("body", body)):
        for text in texts:
            numbers, dated = mentions(text)
            targets = [index.resolve_number(n, source) for n in numbers]
            targets += [index.resolve_dated(k, nm, dt, source) for k, nm, dt in dated]
            kind = _relation_type(part, text)
            for target in filter(None, targets):
                key = (target["id"], kind)
                edges.setdefault(
                    key,
                    {
                        "source_id": source["id"],
                        "target_id": target["id"],
                        "type": kind,
                        "part": part,
                    },
                )
    return list(edges.values())
