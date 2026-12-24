"""Rút trích dẫn Điều từ câu trả lời Q&A: "Điều N" gắn với văn bản gần nhất (số hiệu hoặc tên luật).

Văn bản có nhiều phiên bản cùng tên (Luật BHXH 2006, 2014, 2024) được chọn theo năm nếu câu có ghi, không thì theo
bản đang hiệu lực tại ngày đăng câu hỏi. Chỉ nhận cặp (văn bản, Điều) mà Điều đó có trong `provisions.jsonl`.
"""

from __future__ import annotations

import bisect
import re
import unicodedata

from labor_law_rag.official.corpus.validity import in_force

from .text_relations import NUMBER, norm_number

ARTICLE_REF = re.compile(
    r"điều\s+(\d+[a-zđ]?)((?:\s*(?:,|;|và|hoặc)\s*\d+[a-zđ]?"
    r"(?!\d|\s*(?:/|tháng|năm|ngày|%|đồng|lần|tuổi|giờ|người|ngày)))*)"
)
EXTRA_LABEL = re.compile(r"\d+[a-zđ]?")
LAW_TYPES = ("bộ luật", "luật", "pháp lệnh")
ALIASES = (
    ("bộ luật lao động", "bllđ"),
    ("bảo hiểm xã hội", "bhxh"),
    ("bảo hiểm y tế", "bhyt"),
    ("bảo hiểm thất nghiệp", "bhtn"),
)
DATE_AFTER = re.compile(
    r"^[^\d]{0,6}?(?:ngày\s*)?\d{1,2}\s*(?:[/\-.]\s*\d{1,2}\s*[/\-.]|tháng\s*\d{1,2}\s*năm)\s*((?:19|20)\d{2})"
)
YEAR = re.compile(r"^\s*[\(,]?\s*(?:năm\s*)?((?:19|20)\d{2})\b")


def clean(text: str) -> str:
    """Giữ nguyên chữ hoa và độ dài để vị trí khớp giữa văn bản gốc và bản hạ chữ thường."""
    return re.sub(r"\s+", " ", unicodedata.normalize("NFKC", text).replace("Ð", "Đ"))


def normalize(text: str) -> str:
    return clean(text).lower()


def law_core(title: str, kind: str) -> str | None:
    text = normalize(title)
    match = re.match(rf"^{re.escape(kind)}\s+(.*?)(?:\s+số\s+\S+.*)?$", text)
    return match[1].strip() if match else None


class CitationIndex:
    def __init__(self, documents, provisions_labels: dict[str, set[str]]):
        self.labels = provisions_labels
        self.by_number: dict[str, list[dict]] = {}
        self.known: dict[
            str, list[dict]
        ] = {}  # mọi văn bản đã tải theo số hiệu, để chẩn đoán lý do thiếu
        self.laws: dict[str, list[dict]] = {}
        for doc in documents:
            if doc.get("number"):
                self.known.setdefault(norm_number(doc["number"]), []).append(doc)
            if doc["id"] not in provisions_labels:
                continue
            if doc.get("number"):
                self.by_number.setdefault(norm_number(doc["number"]), []).append(doc)
            kind = (doc.get("doc_type") or "").lower()
            if kind in LAW_TYPES and doc.get("title"):
                core = law_core(doc["title"], kind)
                if core:
                    names = {f"{kind} {core}"}
                    if kind == "bộ luật":
                        names.add(f"luật {core}")
                    for long, short in ALIASES:
                        names |= {n.replace(long, short) for n in names if long in n}
                    for name in names:
                        self.laws.setdefault(name, []).append(doc)
        self.number_keys = sorted(self.by_number)
        self.law_pattern = (
            re.compile("|".join(re.escape(k) for k in sorted(self.laws, key=len, reverse=True)))
            if self.laws
            else None
        )

    @staticmethod
    def _pick(cands: list[dict], pub: str | None, year: str | None) -> dict | None:
        if year:
            by_year = [d for d in cands if (d.get("issue_date") or "")[:4] == year]
            if by_year:
                cands = by_year
        if pub:
            live = [
                d
                for d in cands
                if in_force(
                    {
                        "valid_from": d["valid_from"],
                        "valid_to": d["valid_to"],
                        "end_known": d["end_known"],
                    },
                    pub,
                )
            ]
            cands = live or [d for d in cands if (d.get("issue_date") or "") <= pub] or cands
        return max(cands, key=lambda d: d.get("issue_date") or "") if cands else None

    def doc_state(self, mention: str) -> str:
        """Vì sao số hiệu được nhắc không có trong corpus: không tải được (`DOC_ABSENT`), có trong danh sách nhưng không có nội
        dung (`DOC_NO_CONTENT`), hoặc có nội dung nhưng không bóc được Điều (`DOC_NO_ARTICLES`)."""
        docs = self.known.get(norm_number(mention))
        if not docs:
            return "DOC_ABSENT"
        if not any(d.get("has_content") for d in docs):
            return "DOC_NO_CONTENT"
        if any(d["id"] in self.labels for d in docs):
            return "DOC_MATCH_REJECTED"  # có Điều trong corpus nhưng bị loại do ngày kèm theo hoặc số hiệu mơ hồ
        return "DOC_NO_ARTICLES"

    def candidates(self, number: str) -> list[dict] | None:
        """Văn bản theo số hiệu; số hiệu viết cụt (ví dụ `141/2026/NĐ` cho `141/2026/NĐ-CP`) chỉ nhận khi có năm trong số
        và đúng một số hiệu đầy đủ bắt đầu bằng nó, nối tại ranh giới `-` hoặc `/`."""
        key = norm_number(number)
        exact = self.by_number.get(key)
        if exact or not re.search(r"/(19|20)\d{2}/", number):
            return exact
        start = bisect.bisect_left(self.number_keys, key)
        full = []
        for other in self.number_keys[start:]:
            if not other.startswith(key):
                break
            if other[len(key)] in "-/":
                full.append(other)
        return self.by_number[full[0]] if len(full) == 1 else None

    def doc_mentions(
        self, original: str, pub: str | None
    ) -> list[tuple[int, dict | None, str, str]]:
        text = original.lower()
        found = []
        for m in NUMBER.finditer(original):
            cands = self.candidates(m.group(1))
            doc = None
            if cands:
                tail = DATE_AFTER.match(original[m.end() : m.end() + 40])
                year = tail[1] if tail else None
                has_year = re.search(r"/(19|20)\d{2}/", m.group(1))
                if year:  # ngày kèm theo quyết định văn bản nào khi số hiệu trùng nhiều văn bản
                    by_year = [d for d in cands if (d.get("issue_date") or "")[:4] == year]
                    if (
                        by_year or not has_year
                    ):  # số hiệu có năm mà không văn bản nào khớp ngày (gõ nhầm): giữ theo số hiệu
                        cands = by_year
                elif len(cands) > 1 and not has_year:
                    cands = []  # số hiệu kiểu cũ không có năm, trùng nhiều văn bản, không có ngày: mơ hồ
                doc = self._pick(cands, pub, None) if cands else None
            found.append((m.start(), doc, "number", m.group(1)))
        if self.law_pattern:
            numbers = [(pos, doc) for pos, doc, via, _ in found if via == "number" and doc]
            for m in self.law_pattern.finditer(text):
                cands = self.laws[m.group(0)]
                # số hiệu tường minh ngay sau tên luật (thuộc các phiên bản của luật đó) thắng việc chọn theo ngày đăng
                explicit = next(
                    (
                        doc
                        for pos, doc in numbers
                        if m.end() <= pos <= m.end() + 80
                        and any(doc["id"] == c["id"] for c in cands)
                    ),
                    None,
                )
                year = YEAR.match(text[m.end() : m.end() + 14])
                doc = explicit or self._pick(cands, pub, year[1] if year else None)
                if doc:
                    found.append((m.start(), doc, "name", m.group(0)))
        return sorted(found, key=lambda x: x[0])

    def extract(self, answer: str, pub: str | None) -> tuple[list[dict], list[dict]]:
        """(trích dẫn giải được, trích dẫn chưa giải được kèm lý do). Câu có chưa giải được chưa có gold đầy đủ."""
        original = clean(answer)
        text = original.lower()
        mentions = self.doc_mentions(original, pub)
        result, seen, unresolved = [], set(), []
        for m in ARTICLE_REF.finditer(text):
            labels = [m[1]] + EXTRA_LABEL.findall(m[2] or "")
            after = [x for x in mentions if m.end() <= x[0] <= m.end() + 160]
            before = [x for x in mentions if m.start() - 300 <= x[0] < m.start()]
            pick = after[0] if after else (before[-1] if before else None)
            quoted = (text.count("“", 0, m.start()) - text.count("”", 0, m.start())) > 0
            if (
                pick is None or pick[1] is None
            ):  # không rõ văn bản, hoặc văn bản chưa có trong corpus
                if not quoted:
                    reason = "NO_DOC_MENTION" if pick is None else "DOC_NOT_IN_CORPUS"
                    item = {"labels": labels, "reason": reason, "pos": m.start()}
                    if pick is not None:
                        item["mention"] = pick[3]
                        item["doc_state"] = (
                            self.doc_state(pick[3]) if pick[2] == "number" else "DOC_ABSENT"
                        )
                    unresolved.append(item)
                continue
            _, doc, via, _ = pick
            assert doc is not None
            for label in labels:
                key = (doc["id"], label)
                if key in seen:
                    continue
                if label not in self.labels[doc["id"]]:
                    if not quoted:
                        unresolved.append(
                            {
                                "labels": [label],
                                "reason": "ARTICLE_NOT_FOUND",
                                "pos": m.start(),
                                "doc_number": doc["number"],
                            }
                        )
                    continue
                seen.add(key)
                result.append(
                    {
                        "doc_id": doc["id"],
                        "doc_number": doc["number"],
                        "label": label,
                        "article_key": f"{doc['number']}::article:{label}",
                        "via": via,
                        "quoted": quoted,
                        "pos": m.start(),
                    }
                )
        return result, unresolved
