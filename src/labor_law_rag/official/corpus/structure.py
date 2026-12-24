"""Bóc Chương, Mục, Điều, Khoản, Điểm từ nội dung HTML của vbpl bằng quy tắc đầu dòng ngắn.

Chỉ nhận tiêu đề ở ĐẦU đoạn và không bắt đầu bằng dấu trích dẫn, để đoạn sửa đổi trích lại cả Điều ("Điều 3. ...")
được giữ làm nội dung của khoản sửa đổi, không thành Điều mới. Mọi quy tắc được đo bằng cách so với cấu trúc cũ trên các
văn bản chung (`artifacts/runs/expand/official_structure_calibration_*`).
"""

from __future__ import annotations

import re

from bs4 import BeautifulSoup

QUOTE_START = tuple("\"“”'‘’«»")
CHAPTER = re.compile(r"^Chương\s+([IVXLCDM]+|\d+)\b\s*[\.:\-–]?\s*(.*)$", re.IGNORECASE)
SECTION = re.compile(r"^Mục\s+(\d+|[IVXLCDM]+)\b\s*[\.:\-–]?\s*(.*)$", re.IGNORECASE)
ARTICLE = re.compile(r"^Điều\s+(\d+[a-zđ]{0,2}(?:\.\d+)?)\s*(?:[\.:\-–]\s*(.*)|\s*)$", re.DOTALL)
CLAUSE = re.compile(r"^(\d{1,3})\s*[\.\)]\s+(.*)$", re.DOTALL)
POINT = re.compile(r"^([a-zđ])\s*\)\s+(.*)$", re.DOTALL)
ROMAN = re.compile(
    r"^((?:XL|L)?(?:IX|IV|V?I{0,3}|X{1,3}(?:IX|IV|V?I{0,3})))\s*[\.\)]\s+(\S.*)$", re.DOTALL
)


def paragraphs(content: str) -> list[str]:
    soup = BeautifulSoup(content, "lxml")
    result = []
    for node in soup.find_all(["p", "div", "li", "tr"]):
        if node.find(["p", "div", "li", "tr"]):
            continue
        text = " ".join(node.get_text(" ", strip=True).split())
        if text:
            result.append(text)
    if len(result) <= 3:  # nội dung dạng văn bản thuần có xuống dòng
        text = soup.get_text("\n")
        lines = [" ".join(line.split()) for line in text.split("\n")]
        lines = [line for line in lines if line]
        if len(lines) > len(result):
            return lines
    return result


def parse_articles(content: str) -> list[dict]:
    """Danh sách Điều theo thứ tự xuất hiện: nhãn, tiêu đề, chương, mục, khoản, điểm, văn bản."""
    articles: list[dict] = []
    chapter = section = None
    article: dict | None = None
    clause: dict | None = None
    pending_title: tuple[str, dict] | None = (
        None  # "Điều 5" hoặc "Chương II" mà tiêu đề nằm ở đoạn kế
    )
    for para in paragraphs(content):
        quoted = para.startswith(QUOTE_START)
        if pending_title is not None and not quoted:
            kind, node = pending_title
            pending_title = None
            if kind == "chapter":
                node["title"] = para
                continue
            if kind == "article" and not CLAUSE.match(para) and not POINT.match(para):
                node["heading"] = para
                continue
        if not quoted:
            if match := CHAPTER.match(para):
                chapter = {"label": match[1].upper(), "title": match[2].strip()}
                section = None
                article = clause = None
                if not chapter["title"]:
                    pending_title = ("chapter", chapter)
                continue
            if match := SECTION.match(para):
                section = {"label": match[1].upper(), "title": match[2].strip()}
                article = clause = None
                continue
            if match := ARTICLE.match(para):
                article = {
                    "label": match[1],
                    "heading": (match[2] or "").strip(),
                    "chapter": dict(chapter) if chapter else None,
                    "section": dict(section) if section else None,
                    "intro": [],
                    "clauses": [],
                }
                articles.append(article)
                clause = None
                if not article["heading"]:
                    pending_title = ("article", article)
                continue
        if article is None:
            continue
        if not quoted and (match := CLAUSE.match(para)):
            clause = {"label": match[1], "text": match[2].strip(), "points": []}
            article["clauses"].append(clause)
        elif not quoted and clause is not None and (match := POINT.match(para)):
            clause["points"].append({"label": match[1], "text": match[2].strip()})
        elif clause is not None:
            target = clause["points"][-1] if clause["points"] else clause
            target["text"] = f"{target['text']}\n{para}"
        else:
            article["intro"].append(para)
    for item in articles:
        item["text"] = article_text(item)
    return articles


def article_text(article: dict) -> str:
    lines = [f"Điều {article['label']}. {article['heading']}".strip()]
    lines += article["intro"]
    for clause in article["clauses"]:
        lines.append(f"{clause['label']}. {clause['text']}")
        lines += [f"{p['label']}) {p['text']}" for p in clause["points"]]
    return "\n".join(lines)


def parse_sections(content: str) -> list[dict]:
    """Dự phòng cho văn bản không có Điều: mục số La Mã cấp cao nhất ("I. QUY ĐỊNH CHUNG") theo thứ tự xuất hiện."""
    sections: list[dict] = []
    for para in paragraphs(content):
        match = None if para.startswith(QUOTE_START) else ROMAN.match(para)
        if match and match[1]:
            sections.append({"label": match[1], "heading": match[2].strip(), "lines": []})
        elif sections:
            sections[-1]["lines"].append(para)
    for item in sections:
        item["text"] = "\n".join([f"{item['label']}. {item['heading']}", *item["lines"]])
    return sections


def parse_provisions(content: str) -> list[dict]:
    """Điều nếu có; không thì mục La Mã; không thì cả văn bản là một đơn vị (kind: article, section, whole)."""
    if articles := parse_articles(content):
        return [{"kind": "article"} | a for a in articles]
    if sections := parse_sections(content):
        return [
            {"kind": "section", "chapter": None, "section": None, "clauses": []} | a
            for a in sections
        ]
    text = "\n".join(paragraphs(content))
    if len(text) < 80:
        return []
    return [
        {
            "kind": "whole",
            "label": "doc",
            "heading": "",
            "chapter": None,
            "section": None,
            "clauses": [],
            "text": text,
        }
    ]
