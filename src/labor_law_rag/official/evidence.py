"""Selected evidence chính thức của corpus v2 (khóa 26/11/2026).

Đầu vào là ứng viên đã xếp theo reranker (`selection.rank_candidates`) trên pool đã lọc hiệu lực theo `ranking.py`.
Nhồi theo thứ hạng trong ngân sách token; ngay sau mỗi Điều thuộc `reference_anchors` Điều đầu, thử thêm các Điều
cùng văn bản mà nó viện dẫn (còn hiệu lực tại ngày hỏi, không bị mask); bỏ Điều tương đương Điều đã chọn.
Cấu hình `OFFICIAL` chọn trên dev_b của hệ `c1x[base]`; không dùng gold.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, replace

from .context_expand import ArticleIndex
from .selection import Candidate, Selection, pack_greedy


@dataclass(frozen=True)
class SelectorConfig:
    budget: int | None
    reference_anchors: int
    dedupe: bool = True
    full_articles: int = 0  # số Điều đầu được đưa mọi phần còn hiệu lực; 0: chỉ unit đã rerank


OFFICIAL = SelectorConfig(budget=4096, reference_anchors=15, dedupe=True)
# Context để sinh câu trả lời: chọn trên dev_b theo điểm chấm câu trả lời (80 câu, 26/11/2026), không dùng cho bảng
# truy xuất. Ngân sách đếm bằng cùng tokenizer với OFFICIAL.
ANSWERING = SelectorConfig(budget=16384, reference_anchors=15, dedupe=True, full_articles=10)


def _full_article(
    cand: Candidate, index: ArticleIndex, tokens_of: Mapping[str, int], query_time: str | None
) -> Candidate:
    """Mọi unit còn hiệu lực của Điều theo thứ tự phần; vượt ngân sách thì lùi về unit đã rerank."""
    if cand.article not in index.units_of:
        raise ValueError(f"Điều {cand.article} chưa có trong chỉ mục, không biết đủ các phần")
    units = tuple(index.live_units(cand.article, query_time))
    if len(units) <= 1:
        return cand
    missing = [u for u in units if u not in tokens_of]
    if missing:
        raise ValueError(f"thiếu số token cho unit {missing[0]}")
    total = sum(tokens_of[u] for u in units)
    return replace(cand, tokens=total, parts=units, fallback=cand)


def select_evidence(
    candidates: Sequence[Candidate],
    index: ArticleIndex,
    tokens_of: Mapping[str, int],
    equivalents: Mapping[str, set[str]],
    query_time: str | None,
    mask: Iterable[str] = (),
    config: SelectorConfig = OFFICIAL,
    max_articles: int | None = None,
) -> Selection:
    """`index` phải nạp đủ văn bản của các anchor; `tokens_of` đủ unit của Điều được viện dẫn (thiếu thì dừng)."""
    masked = set(mask)
    ranked = {c.article: c for c in candidates}
    expansions: dict[str, list[Candidate]] = {}
    for anchor in candidates[: config.reference_anchors]:
        extras = []
        for article, unit in index.live_references(anchor.article, query_time, masked):
            known = ranked.get(article)
            if known is not None:  # Điều đã trong pool giữ unit đã được rerank chấm
                extras.append(
                    Candidate(article, known.unit_id, known.score, known.tokens, "reference")
                )
            elif unit in tokens_of:
                extras.append(Candidate(article, unit, None, tokens_of[unit], "reference"))
            else:
                raise ValueError(f"thiếu số token cho unit {unit}")
        expansions[anchor.article] = extras
    packed = [
        _full_article(c, index, tokens_of, query_time) if rank < config.full_articles else c
        for rank, c in enumerate(candidates)
    ]
    return pack_greedy(
        packed,
        config.budget,
        max_articles,
        equivalents if config.dedupe else None,
        expansions,
    )
