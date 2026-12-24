"""Luật mặc định khi biến một xếp hạng unit thành pool hoặc xếp hạng Điều để chấm (23/11/2026).

Đo trên pool dense P1 top-100 unit của dev_b: 43,2% slot là unit hết hiệu lực tại ngày hỏi, 6,6% là unit thêm của Điều
đã có trong pool. Vì vậy mọi bộ dựng pool và scorer của corpus v2 đi qua hai hàm này, và mặc định:

- bỏ unit không còn hiệu lực tại `query_time` (cùng quy ước `validity.in_force`); câu không có ngày thì không lọc;
- bỏ unit của Điều bị mask (Điều gold đã thấy của câu nhiều Điều);
- `k` đếm theo Điều phân biệt, không đếm theo unit: pool "100" là đủ 100 Điều, mọi unit của các Điều đó được giữ.

Muốn tắt lọc hiệu lực phải truyền `filter_validity=False` một cách tường minh (ví dụ B0 không có bộ lọc thời gian).
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping

from labor_law_rag.official.corpus.validity import in_force


def live_units(
    ranked: Iterable[str],
    article_of: Mapping[str, str],
    validity_of: Mapping[str, dict],
    query_time: str | None,
    mask: Iterable[str] = (),
    k_articles: int | None = None,
    filter_validity: bool = True,
) -> list[str]:
    """Unit theo thứ tự gốc sau khi bỏ unit hết hiệu lực và unit của Điều bị mask, dừng khi đủ `k_articles` Điều."""
    masked = set(mask)
    seen: set[str] = set()
    out: list[str] = []
    for uid in ranked:
        art = article_of.get(uid)
        if art is None or art in masked:
            continue
        if filter_validity and query_time and not in_force(validity_of[uid], query_time):
            continue
        if art not in seen:
            if k_articles is not None and len(seen) >= k_articles:
                break
            seen.add(art)
        out.append(uid)
    return out


def live_articles(
    ranked: Iterable[str],
    article_of: Mapping[str, str],
    validity_of: Mapping[str, dict],
    query_time: str | None,
    mask: Iterable[str] = (),
    k: int | None = None,
    filter_validity: bool = True,
) -> list[str]:
    """Điều phân biệt theo thứ tự xuất hiện đầu tiên, cùng luật lọc như `live_units`."""
    units = live_units(ranked, article_of, validity_of, query_time, mask, k, filter_validity)
    return list(dict.fromkeys(article_of[u] for u in units))
