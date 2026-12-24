"""Ứng viên bổ sung cùng văn bản cho context: Điều được viện dẫn, giải thích từ ngữ, chuyển tiếp (26/11/2026).

Chỉ nhận viện dẫn nói rõ văn bản hiện tại (đuôi `<loại văn bản> này`) và nằm ngoài ngoặc kép (đoạn trích sửa đổi hoặc
trích văn bản khác), để không gán nhầm Điều của văn bản khác.
Dựa trên mẫu chữ: không chứng minh quan hệ pháp lý và không tự đưa Điều vào context.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass

from labor_law_rag.official.corpus.validity import in_force

SOURCES = ("reference", "definition", "transition")
MAX_RANGE = 20

_LABEL = r"\d+[a-zđ]?(?![\w/])"
# hai nhóm tùy chọn đặt liền nhau, không bọc thêm lớp tùy chọn: lớp bọc cho hai cách khớp rỗng, quay lui theo cấp số nhân
_UNIT = r"(?:điểm\s+[a-zđ]\s+)?(?:khoản\s+\d+\s+)?"
# giữa hai Điều: dấu phẩy, "và", "hoặc", "đến", có thể lặp "điểm", "khoản", "Điều"
_JOIN = rf"\s*(?:,|và|hoặc|đến)\s*{_UNIT}(?:(?:các\s+)?điều\s+)?"
_CHAIN = re.compile(
    # đuôi "<loại văn bản> này" phải cùng dòng: xuống dòng là sang câu hoặc mục khác
    rf"\bđiều\s+({_LABEL}(?:{_JOIN}{_LABEL})*)[^\S\n]+(?:của[^\S\n]+)?"
    r"(?:nghị định|thông tư liên tịch|thông tư|bộ luật|luật|quyết định|nghị quyết|pháp lệnh)[^\S\n]+này\b",
    re.IGNORECASE,
)
_PART = re.compile(rf"(đến\s*)?{_UNIT}(?:(?:các\s+)?điều\s+)?(?<![\w/])({_LABEL})", re.IGNORECASE)


def _outside_quotes(text: str) -> str:
    """Bỏ mọi đoạn trong ngoặc kép (thay bằng xuống dòng); ngoặc mở không đóng thì bỏ tới hết."""
    out: list[str] = []
    depth, straight = 0, False
    for char in text:
        if char == "“":
            depth += 1
        elif char == "”" and depth:
            depth -= 1
        elif char == '"':
            straight = not straight
        else:
            if not depth and not straight:
                out.append(char)
            continue
        out.append("\n")
    return "".join(out)


def same_doc_references(text: str, own_label: str) -> list[str]:
    """Nhãn Điều cùng văn bản được viện dẫn trong `text`, theo thứ tự xuất hiện, không trùng, bỏ `own_label`."""
    found: dict[str, None] = {}
    for chain in _CHAIN.finditer(_outside_quotes(text)):
        previous = None
        for part in _PART.finditer(chain.group(1)):
            ranged, label = part.group(1), part.group(2).lower()
            if ranged and previous and previous.isdigit() and label.isdigit():
                start, end = int(previous), int(label)
                if 0 < end - start <= MAX_RANGE:
                    for number in range(start + 1, end):
                        found[str(number)] = None
            found[label] = None
            previous = label
    found.pop(own_label.lower(), None)
    return list(found)


def is_definition_article(heading: str | None) -> bool:
    return "giải thích từ ngữ" in (heading or "").casefold()


def is_transition_article(heading: str | None) -> bool:
    return "chuyển tiếp" in (heading or "").casefold()


def expansion_candidates(
    anchors: Sequence[str],
    text_of: Mapping[str, str],
    heading_of: Mapping[str, str],
    articles_of_doc: Mapping[str, Sequence[str]],
    sources: Sequence[str] = SOURCES,
) -> list[tuple[str, str, str]]:
    """`(Điều, nguồn, anchor)` cho mỗi anchor theo thứ tự `sources`; mỗi Điều chỉ xuất hiện một lần, bỏ anchor."""
    unknown = [s for s in sources if s not in SOURCES]
    if unknown:
        raise ValueError(f"nguồn không hỗ trợ: {unknown}")
    seen = set(anchors)
    out: list[tuple[str, str, str]] = []
    for anchor in anchors:
        doc, label = anchor.split(":", 1)
        labels = articles_of_doc.get(doc, ())
        for source in sources:
            if source == "reference":
                picked = same_doc_references(text_of.get(anchor, ""), label)
                picked = [x for x in picked if x in set(labels)]
            else:
                match = is_definition_article if source == "definition" else is_transition_article
                picked = [x for x in labels if match(heading_of.get(f"{doc}:{x}"))]
            for item in picked:
                article = f"{doc}:{item}"
                if article not in seen:
                    seen.add(article)
                    out.append((article, source, anchor))
    return out


@dataclass
class ArticleIndex:
    """Văn bản, tên và unit của các Điều trong một tập văn bản, dựng từ dòng `units.jsonl`."""

    text_of: dict[str, str]
    heading_of: dict[str, str]
    articles_of_doc: dict[str, list[str]]
    units_of: dict[str, list[dict]]  # theo thứ tự `part`

    @classmethod
    def from_units(cls, rows: Iterable[Mapping], docs: set[str]) -> ArticleIndex:
        units_of: dict[str, list[dict]] = {}
        heading_of: dict[str, str] = {}
        labels: dict[str, dict[str, None]] = {}
        for u in rows:
            doc = u["doc_id"]
            if doc not in docs:
                continue
            label = u["provision_id"].split(":", 2)[2]
            article = f"{doc}:{label}"
            labels.setdefault(doc, {})[label] = None
            heading_of[article] = u.get("heading") or ""
            units_of.setdefault(article, []).append(dict(u))
        for units in units_of.values():
            units.sort(key=lambda u: u["part"])
        return cls(
            {a: "\n".join(u["text_raw"] for u in us) for a, us in units_of.items()},
            heading_of,
            {d: list(v) for d, v in labels.items()},
            units_of,
        )

    def live_units(self, article: str, query_time: str | None) -> list[str]:
        """Unit còn hiệu lực tại ngày hỏi theo thứ tự phần (không có ngày thì mọi unit)."""
        return [
            u["unit_id"]
            for u in self.units_of.get(article, ())
            if not query_time or in_force(u, query_time)
        ]

    def live_unit(self, article: str, query_time: str | None) -> str | None:
        """Unit đầu tiên còn hiệu lực tại ngày hỏi; không có thì None."""
        units = self.live_units(article, query_time)
        return units[0] if units else None

    def live_references(
        self, anchor: str, query_time: str | None, mask: Iterable[str] = ()
    ) -> list[tuple[str, str]]:
        """`(Điều, unit)` được `anchor` viện dẫn trong cùng văn bản, còn hiệu lực và không bị mask."""
        masked = set(mask)
        out = []
        for article, _, _ in expansion_candidates(
            [anchor], self.text_of, self.heading_of, self.articles_of_doc, ("reference",)
        ):
            unit = self.live_unit(article, query_time)
            if unit is not None and article not in masked:
                out.append((article, unit))
        return out
