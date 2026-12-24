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

VBHN_OVERLAP = 0.90
VBHN_SHINGLE_SIZE = 6
VBHN_MIN_WORDS = 20


def norm(text: str) -> str:
    return re.sub(r"\s+", " ", unicodedata.normalize("NFC", text).casefold()).strip()


def norm_alnum(text: str) -> str:
    """Chuẩn hóa chữ-số NFC/casefold, bỏ dấu câu để nhận diện bản chép khác dấu câu."""
    return re.sub(r"\s+", " ", re.sub(r"[^\w\s]|_", " ", norm(text))).strip()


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
    text_alnum: dict[str, str] = field(default_factory=dict)
    by_text_alnum: dict[str, list[str]] = field(default_factory=lambda: defaultdict(list))
    text_equiv: dict[str, set[str]] = field(default_factory=lambda: defaultdict(set))


def _is_vbhn(meta: dict) -> bool:
    doc = meta.get("document") or {}
    return "vbhn" in (doc.get("number") or "").casefold() or "hợp nhất" in norm(
        doc.get("title") or ""
    )


def _index_vbhn_equiv(view: CorpusView) -> None:
    """Liên kết cặp bản sao gần như trùng hoàn toàn giữa VBHN và văn bản gốc."""
    shingles: dict[str, set[tuple[str, ...]]] = {}
    docs: dict[str, str] = {}
    vbhn_ids: list[str] = []
    for uid, alnum in view.text_alnum.items():
        ws = alnum.split()
        if len(ws) < VBHN_MIN_WORDS:
            continue
        shingles[uid] = {
            tuple(ws[i : i + VBHN_SHINGLE_SIZE]) for i in range(len(ws) - VBHN_SHINGLE_SIZE + 1)
        }
        docs[uid] = ((view.meta[uid].get("document") or {}).get("number") or "").upper()
        if _is_vbhn(view.meta[uid]):
            vbhn_ids.append(uid)
    if not vbhn_ids:
        return
    inv: dict[tuple[str, ...], list[str]] = defaultdict(list)
    for uid, sh in shingles.items():
        for gram in sh:
            inv[gram].append(uid)
    for uid in vbhn_ids:
        su = shingles[uid]
        counts: dict[str, int] = defaultdict(int)
        for gram in su:
            for other in inv[gram]:
                if other != uid and docs[other] != docs[uid]:
                    counts[other] += 1
        for other, shared in counts.items():
            if shared / max(len(su), len(shingles[other])) >= VBHN_OVERLAP:
                view.text_equiv[uid].add(other)
                view.text_equiv[other].add(uid)


def build_view(units: list[dict], metadata: list[dict], edges: list[dict]) -> CorpusView:
    view = CorpusView({u["unit_id"]: u for u in units}, {m["unit_id"]: m for m in metadata})
    if view.units.keys() != view.meta.keys():
        raise ValueError("Units và metadata không cùng tập unit_id")
    version_unit = defaultdict(list)
    for uid, meta in view.meta.items():
        raw = view.units[uid]["text_raw"]
        view.text[uid] = norm(raw)
        view.by_text[view.text[uid]].append(uid)
        view.text_alnum[uid] = alnum = norm_alnum(raw)
        if alnum:
            view.by_text_alnum[alnum].append(uid)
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
    _index_vbhn_equiv(view)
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


def same_text(view: CorpusView, a: str, b: str) -> bool:
    """Hai unit trùng văn bản chuẩn hóa, trùng alnum hoặc tương đương VBHN-văn bản gốc."""
    if a in view.text and b in view.text and view.text[a] == view.text[b]:
        return True
    aa, ab = view.text_alnum.get(a), view.text_alnum.get(b)
    if aa and aa == ab:
        return True
    return b in view.text_equiv.get(a, ())


def _text_peers(view: CorpusView, uid: str) -> set[str]:
    peers: set[str] = set()
    if uid in view.text:
        peers.update(view.by_text.get(view.text[uid], ()))
    if aa := view.text_alnum.get(uid):
        peers.update(view.by_text_alnum.get(aa, ()))
    peers.update(view.text_equiv.get(uid, ()))
    return peers


def protect(view: CorpusView, article_keys: set[str]) -> set[str]:
    """Unit của Điều được bảo vệ cộng mọi unit nơi khác tương đương văn bản."""
    units = {u for key in article_keys for u in view.by_article.get(key, ())}
    return units | {v for u in units for v in _text_peers(view, u)}


def expand_article_groups(
    view: CorpusView, positive_groups: list[list[str]], article_keys: set[str]
) -> set[str]:
    """Bảo vệ trọn nhóm Điều cùng positive, kể cả các nhóm nối gián tiếp."""
    groups = [
        {a for u in positives if (a := view.article[u]) is not None}
        for positives in positive_groups
    ]
    protected = set(article_keys)
    while True:
        expanded = protected | {a for group in groups if group & protected for a in group}
        if expanded == protected:
            return protected
        protected = expanded


def in_batch_masked(view: CorpusView, positives: list[str], uid: str) -> bool:
    """Luật cho trainer: item trong batch không là negative của câu nếu cùng Điều, tương đương
    văn bản hoặc có quan hệ cấu trúc/dẫn chiếu VERIFIED với một positive của câu đó."""
    return any(
        uid == p
        or same_text(view, uid, p)
        or (view.article[p] is not None and view.article[uid] == view.article[p])
        or _related(view, uid, p)
        for p in positives
    )


def build_mask(
    view: CorpusView, positives: list[str], protected_units: set[str], quotes: list[str]
) -> set[str]:
    mask = set(positives)
    for p in positives:
        mask.update(_text_peers(view, p))
        mask.update(view.by_article.get(view.article[p] or "", ()))
        for target in view.refs_out.get(p, ()):
            mask.update(view.by_identity.get(target, ()))
        if view.identity.get(p):
            mask.update(view.refs_in.get(view.identity[p], ()))
    mask |= protected_units
    norm_quotes = [nq for q in quotes if len(nq := norm(q)) >= 20]
    alnum_quotes = [aq for q in quotes if len(aq := norm_alnum(q)) >= 20]
    if norm_quotes or alnum_quotes:
        mask.update(
            u
            for u, text in view.text.items()
            if any(q in text for q in norm_quotes)
            or ((ua := view.text_alnum.get(u, "")) and any(q in ua for q in alnum_quotes))
        )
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
            if uid == p or uid in mask_extra or same_text(view, uid, p):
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
