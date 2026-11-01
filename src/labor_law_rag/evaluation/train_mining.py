"""Mining negative N_LEX / N_STRUCT / N_TEMP cho dữ liệu train dense (nhãn WEAK_TRAIN_LABEL).

Mọi loại negative qua cùng một mask theo câu hỏi:
- mọi unit của Điều positive (không gán phần còn lại của Điều thành negative);
- unit tổ tiên/hậu duệ cấu trúc của positive trong cùng văn bản;
- mọi version của provision được positive dẫn chiếu VERIFIED, và unit dẫn chiếu VERIFIED tới positive;
- Điều được bảo vệ (eval/dev) và mọi unit trùng văn bản chuẩn hóa với unit của Điều đó (văn bản hợp nhất,
  nghị định chép lại luật), xem `protect`;
- unit chứa đoạn trích của đáp án hoặc trùng văn bản chuẩn hóa với positive.
N_TEMP chỉ sinh khi câu hỏi có query_time: positive Eligible=TRUE tại t, negative là version khác của
cùng provision identity có FALSE/OUTSIDE_EFFECTIVITY tại t và văn bản khác positive.
Không tự xác lập hiệu lực: trạng thái lấy từ temporal_validity.
"""

from __future__ import annotations

import re
import unicodedata
from collections import defaultdict
from dataclasses import dataclass, field

from labor_law_rag.temporal.eligibility import temporal_validity


def norm(text: str) -> str:
    return re.sub(r"\s+", " ", unicodedata.normalize("NFC", text).casefold()).strip()


def article_key(row: dict) -> str | None:
    """Khóa Điều theo cùng quy ước `source_binding._lookup` (số hiệu viết hoa); unit phụ lục không có khóa."""
    path = (row.get("structure") or {}).get("path") or []
    if any(isinstance(p, str) and p.startswith("APPENDIX:") for p in path):
        return None
    number = (row.get("document") or {}).get("number")
    articles = [p.split(":", 1)[1] for p in path if isinstance(p, str) and p.startswith("ARTICLE:")]
    if not number or len(articles) != 1:
        return None
    return f"{number.upper()}::article:{articles[0]}"


@dataclass
class CorpusView:
    units: dict[str, dict]
    meta: dict[str, dict]
    text: dict[str, str] = field(default_factory=dict)
    article: dict[str, str | None] = field(default_factory=dict)
    by_article: dict[str, list[str]] = field(default_factory=lambda: defaultdict(list))
    identity: dict[str, str] = field(default_factory=dict)
    by_identity: dict[str, list[str]] = field(default_factory=lambda: defaultdict(list))
    refs_out: dict[str, set[str]] = field(default_factory=lambda: defaultdict(set))
    refs_in: dict[str, set[str]] = field(default_factory=lambda: defaultdict(set))
    by_document: dict[str, list[str]] = field(default_factory=lambda: defaultdict(list))
    by_text: dict[str, list[str]] = field(default_factory=lambda: defaultdict(list))


def build_view(units: list[dict], metadata: list[dict], edges: list[dict]) -> CorpusView:
    view = CorpusView({u["unit_id"]: u for u in units}, {m["unit_id"]: m for m in metadata})
    if view.units.keys() != view.meta.keys():
        raise ValueError("Units và metadata không cùng tập unit_id")
    version_unit = defaultdict(list)
    for uid, meta in view.meta.items():
        view.text[uid] = norm(view.units[uid]["text_raw"])
        view.by_text[view.text[uid]].append(uid)
        view.article[uid] = key = article_key(meta)
        if key:
            view.by_article[key].append(uid)
        version_unit[meta["source_entity_id"]].append(uid)
        number = (meta.get("document") or {}).get("number")
        if number and meta.get("unit_type") == "PROVISION_VERSION":
            view.by_document[number.upper()].append(uid)
    for edge in edges:
        if edge["edge_type"] == "HAS_VERSION":
            for uid in version_unit.get(edge["target_entity_id"], []):
                view.identity[uid] = edge["source_entity_id"]
                view.by_identity[edge["source_entity_id"]].append(uid)
    for edge in edges:
        if edge["edge_type"] == "REFERENCES" and edge["verification_status"] == "VERIFIED":
            for uid in version_unit.get(edge["source_entity_id"], []):
                view.refs_out[uid].add(edge["target_entity_id"])
                view.refs_in[edge["target_entity_id"]].add(uid)
    return view


def _path(view: CorpusView, uid: str) -> tuple[str, list]:
    meta = view.meta[uid]
    return ((meta.get("document") or {}).get("number") or "").upper(), (
        meta.get("structure") or {}
    ).get("path") or []


def _related(view: CorpusView, a: str, b: str) -> bool:
    """Quan hệ cấu trúc tổ tiên/hậu duệ hoặc dẫn chiếu VERIFIED theo một trong hai chiều."""
    (doc_a, path_a), (doc_b, path_b) = _path(view, a), _path(view, b)
    n = min(len(path_a), len(path_b))
    if doc_a and doc_a == doc_b and n and path_a[:n] == path_b[:n]:
        return True
    id_a, id_b = view.identity.get(a), view.identity.get(b)
    return (id_b is not None and id_b in view.refs_out.get(a, ())) or (
        id_a is not None and id_a in view.refs_out.get(b, ())
    )


def protect(view: CorpusView, article_keys: set[str]) -> set[str]:
    """Unit của Điều được bảo vệ cộng mọi unit nơi khác có cùng văn bản chuẩn hóa."""
    units = {u for key in article_keys for u in view.by_article.get(key, ())}
    return units | {v for u in units for v in view.by_text[view.text[u]]}


def expand_article_groups(
    view: CorpusView, positive_groups: list[list[str]], article_keys: set[str]
) -> set[str]:
    """Bảo vệ trọn nhóm Điều cùng positive, kể cả các nhóm nối gián tiếp."""
    groups = [{view.article[u] for u in positives} - {None} for positives in positive_groups]
    protected = set(article_keys)
    while True:
        expanded = protected | {a for group in groups if group & protected for a in group}
        if expanded == protected:
            return protected
        protected = expanded


def in_batch_masked(view: CorpusView, positives: list[str], uid: str) -> bool:
    """Luật cho trainer: item trong batch không là negative của câu nếu cùng Điều, trùng văn bản hoặc có quan hệ
    cấu trúc/dẫn chiếu VERIFIED với một positive của câu đó."""
    return any(
        uid == p
        or view.text[uid] == view.text[p]
        or (view.article[p] is not None and view.article[uid] == view.article[p])
        or _related(view, uid, p)
        for p in positives
    )


def build_mask(
    view: CorpusView, positives: list[str], protected_units: set[str], quotes: list[str]
) -> set[str]:
    mask = set(positives)
    for p in positives:
        mask.update(view.by_text[view.text[p]])
        mask.update(view.by_article.get(view.article[p] or "", ()))
        for target in view.refs_out.get(p, ()):
            mask.update(view.by_identity.get(target, ()))
        if view.identity.get(p):
            mask.update(view.refs_in.get(view.identity[p], ()))
    mask |= protected_units
    quotes = [norm(q) for q in quotes if len(norm(q)) >= 20]
    if quotes:
        mask.update(u for u, text in view.text.items() if any(q in text for q in quotes))
    return mask


def n_lex(scores: dict[str, float], mask: set[str], k: int) -> list[str]:
    ranked = sorted((s, u) for u, s in scores.items() if s > 0 and u not in mask)
    return [u for _, u in sorted(ranked, key=lambda x: (-x[0], x[1]))[:k]]


def n_struct(
    view: CorpusView, positives: list[str], scores: dict[str, float], mask: set[str], k: int
) -> list[str]:
    """Unit cùng văn bản và cùng Chương với positive, khác Điều, không quan hệ với positive, xếp theo BM25."""
    out = set()
    for p in positives:
        doc, path = _path(view, p)
        chapter = [x for x in path[:1] if isinstance(x, str) and x.startswith("CHAPTER:")]
        for uid in view.by_document.get(doc, ()):
            if uid in mask or scores.get(uid, 0.0) <= 0:
                continue
            if chapter and _path(view, uid)[1][:1] != chapter:
                continue
            if not any(_related(view, uid, q) for q in positives):
                out.add(uid)
    return sorted(out, key=lambda u: (-scores[u], u))[:k]


def _status(unit: dict, as_of: str) -> dict:
    return temporal_validity(unit, {"legal_as_of": as_of}, snapshot_cutoff=unit["snapshot_cutoff"])


def n_temp(
    view: CorpusView, positives: list[str], query_time: str | None, mask_extra: set[str]
) -> list[str]:
    if query_time is None:
        return []
    out = set()
    for p in positives:
        if _status(view.units[p], query_time)["status"] != "TRUE":
            continue
        for uid in view.by_identity.get(view.identity.get(p, ""), ()):
            if uid == p or uid in mask_extra or view.text[uid] == view.text[p]:
                continue
            status = _status(view.units[uid], query_time)
            if status == {"status": "FALSE", "reason_code": "OUTSIDE_EFFECTIVITY"}:
                out.add(uid)
    return sorted(out)


def temp_query_time(view: CorpusView, positive: str) -> str | None:
    """Chọn t = ngày bắt đầu hiệu lực VERIFIED của positive nếu tại t có version khác cùng identity
    hết/chưa có hiệu lực với văn bản khác; ngược lại không gán t."""
    interval = (view.units[positive].get("temporal") or {}).get("legal_interval") or {}
    start = interval.get("valid_from")
    if not start or start > view.units[positive]["snapshot_cutoff"]:
        return None
    return start if n_temp(view, [positive], start, set()) else None
