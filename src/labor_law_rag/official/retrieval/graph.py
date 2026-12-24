"""Đồ thị quan hệ giữa văn bản (từ `relations.jsonl`) và mở rộng ứng viên theo văn bản.

Nút là văn bản; cạnh có loại và trọng số. Mở rộng đi từ các văn bản hạt giống sang láng giềng một bước (cả hai hướng) và
trả điểm lan truyền; việc chọn Điều trong văn bản láng giềng thuộc bộ xếp hạng (BM25 hoặc dense), không do đồ thị quyết định.
"""

from __future__ import annotations

import collections
import json
from pathlib import Path

WEIGHTS = {
    "AMENDS": 1.0,
    "REPLACES": 1.0,
    "DETAILS_OR_GUIDES": 1.0,
    "REPEALS": 0.7,
    "LEGAL_BASIS": 0.5,
    "REFERENCES": 0.3,
}
DECAY = 0.5


class DocGraph:
    def __init__(self, edges, scope: set[str] | None = None):
        self.adj: dict[str, dict[str, float]] = collections.defaultdict(dict)
        for e in edges:
            a, b = e["source_id"], e["target_id"]
            if scope is not None and (a not in scope or b not in scope):
                continue
            w = WEIGHTS.get(e["type"], 0.0)
            if w:
                for x, y in ((a, b), (b, a)):
                    self.adj[x][y] = max(self.adj[x].get(y, 0.0), w)

    @classmethod
    def load(cls, root: Path, scope: set[str] | None = None) -> DocGraph:
        with (root / "relations.jsonl").open(encoding="utf-8") as handle:
            return cls((json.loads(line) for line in handle), scope)

    def expand(self, seeds: dict[str, float], limit: int | None = None) -> dict[str, float]:
        """Láng giềng một bước (chưa kể hạt giống) với điểm = điểm hạt giống x trọng số cạnh x DECAY; lấy tối đa `limit`."""
        out: dict[str, float] = {}
        for doc, score in seeds.items():
            for nb, w in self.adj.get(doc, {}).items():
                if nb not in seeds:
                    out[nb] = max(out.get(nb, 0.0), score * w * DECAY)
        ranked = sorted(out.items(), key=lambda kv: -kv[1])
        return dict(ranked[:limit] if limit else ranked)
