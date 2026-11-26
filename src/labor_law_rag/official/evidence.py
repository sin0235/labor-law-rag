"""Selected evidence chính thức của corpus v2 (khóa 26/11/2026).

Đầu vào là ứng viên đã xếp theo reranker (`selection.rank_candidates`) trên pool đã lọc hiệu lực theo `ranking.py`.
Nhồi theo thứ hạng trong ngân sách token; ngay sau mỗi Điều thuộc `reference_anchors` Điều đầu, thử thêm các Điều
cùng văn bản mà nó viện dẫn (còn hiệu lực tại ngày hỏi, không bị mask); bỏ Điều tương đương Điều đã chọn.
Cấu hình `OFFICIAL` chọn trên dev_b của hệ `c1x[base]`; không dùng gold.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass

from .context_expand import ArticleIndex
from .selection import Candidate, Selection, pack_greedy


@dataclass(frozen=True)
class SelectorConfig:
    budget: int | None
    reference_anchors: int
    dedupe: bool = True


OFFICIAL = SelectorConfig(budget=4096, reference_anchors=15, dedupe=True)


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
    return pack_greedy(
        candidates,
        config.budget,
        max_articles,
        equivalents if config.dedupe else None,
        expansions,
    )
