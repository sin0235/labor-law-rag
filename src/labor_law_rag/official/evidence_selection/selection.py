"""Chọn bằng chứng cấp Điều trong ngân sách token từ kết quả rerank của corpus v2 (26/11/2026).

Mỗi Điều vào context bằng đúng unit đại diện đã được reranker chấm. Hàm thuần, không đọc tệp, không gọi model:
không tự xác lập hiệu lực (pool đã lọc theo `ranking.py`) và không dùng gold.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass

OVER_BUDGET = "OVER_BUDGET"
EQUIVALENT = "EQUIVALENT"


@dataclass(frozen=True)
class Candidate:
    article: str
    unit_id: str
    score: float | None  # None: Điều bổ sung không có điểm rerank
    tokens: int
    source: str = "rerank"
    parts: tuple[str, ...] = ()  # rỗng: chỉ đưa `unit_id`
    fallback: Candidate | None = None  # bản gọn hơn, thử khi bản này vượt ngân sách

    @property
    def units(self) -> tuple[str, ...]:
        return self.parts or (self.unit_id,)


@dataclass(frozen=True)
class Selection:
    items: tuple[Candidate, ...]
    token_count: int
    skipped: tuple[tuple[str, str], ...]  # (Điều, lý do)


def rank_candidates(
    pool: Sequence[str],
    scores: Mapping[str, float],
    unit_of: Mapping[str, str],
    tokens_of: Mapping[str, int],
    mask: Iterable[str] = (),
) -> list[Candidate]:
    """Ứng viên theo điểm reranker giảm dần, hòa giữ thứ tự pool; bỏ Điều bị mask, thiếu dữ liệu thì dừng."""
    if len(set(pool)) != len(pool):
        raise ValueError("pool có Điều lặp")
    masked = set(mask)
    out = []
    for article in pool:
        if article in masked:
            continue
        if article not in scores:
            raise ValueError(f"thiếu điểm rerank cho Điều {article}")
        if article not in unit_of:
            raise ValueError(f"thiếu unit đại diện cho Điều {article}")
        unit = unit_of[article]
        if unit not in tokens_of:
            raise ValueError(f"thiếu số token cho unit {unit}")
        out.append(Candidate(article, unit, scores[article], tokens_of[unit]))
    return sorted(out, key=lambda c: -scores[c.article])


def equivalence_map(rows: Iterable[Mapping[str, str]]) -> dict[str, set[str]]:
    """Cặp Điều tương đương `{"a", "b"}` thành quan hệ đối xứng, không bắc cầu."""
    out: dict[str, set[str]] = {}
    for row in rows:
        a, b = row["a"], row["b"]
        if a != b:
            out.setdefault(a, set()).add(b)
            out.setdefault(b, set()).add(a)
    return out


def _check_limits(budget: int | None, max_articles: int | None) -> None:
    for name, value in (("budget", budget), ("max_articles", max_articles)):
        if value is not None and value <= 0:
            raise ValueError(f"{name} phải lớn hơn 0 hoặc là None")


def pack_prefix(
    candidates: Sequence[Candidate], budget: int | None, max_articles: int | None = None
) -> Selection:
    """Baseline: lấy theo thứ hạng, dừng ở ứng viên đầu tiên làm vượt ngân sách."""
    _check_limits(budget, max_articles)
    items: list[Candidate] = []
    skipped: list[tuple[str, str]] = []
    total = 0
    for cand in candidates:
        if max_articles is not None and len(items) >= max_articles:
            break
        if budget is not None and total + cand.tokens > budget:
            skipped.append((cand.article, OVER_BUDGET))
            break
        items.append(cand)
        total += cand.tokens
    return Selection(tuple(items), total, tuple(skipped))


def pack_greedy(
    candidates: Sequence[Candidate],
    budget: int | None,
    max_articles: int | None = None,
    equivalents: Mapping[str, set[str]] | None = None,
    expansions: Mapping[str, Sequence[Candidate]] | None = None,
) -> Selection:
    """Lấy theo thứ hạng, bỏ qua ứng viên vượt ngân sách hoặc tương đương Điều đã chọn rồi đi tiếp.

    `expansions[Điều]` là các ứng viên bổ sung được thử khi đến lượt hạng của Điều đó và Điều đó có trong context
    (Điều chỉ được bổ sung, không có trong `candidates`, thì không mở rộng tiếp). Điều đã chọn không thêm lần nữa.
    `source="reference"` nghĩa là Điều vào context qua viện dẫn, kể cả khi nó cũng có trong xếp hạng.
    """
    _check_limits(budget, max_articles)
    items: list[Candidate] = []
    skipped: list[tuple[str, str]] = []
    chosen: set[str] = set()
    rejected: set[str] = set()  # ngân sách và tập đã chọn chỉ tăng nên đã từ chối thì không xét lại
    total = 0

    def full() -> bool:
        return max_articles is not None and len(items) >= max_articles

    def offer(cand: Candidate) -> None:
        nonlocal total
        if cand.article in chosen or cand.article in rejected or full():
            return
        if budget is not None and cand.fallback is not None and total + cand.tokens > budget:
            cand = cand.fallback
        if equivalents and equivalents.get(cand.article, set()) & chosen:
            reason = EQUIVALENT
        elif budget is not None and total + cand.tokens > budget:
            reason = OVER_BUDGET
        else:
            items.append(cand)
            chosen.add(cand.article)
            total += cand.tokens
            return
        rejected.add(cand.article)
        skipped.append((cand.article, reason))

    for cand in candidates:
        if full():
            break
        offer(cand)
        # Điều có thể đã vào sớm qua viện dẫn của Điều trước: đến lượt hạng của nó vẫn xét phần bổ sung
        if expansions and cand.article in chosen:
            for extra in expansions.get(cand.article, ()):
                offer(extra)
    return Selection(tuple(items), total, tuple(skipped))
