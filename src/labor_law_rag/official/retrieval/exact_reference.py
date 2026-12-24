"""Kênh exact-reference cho corpus v2 (24/11/2026): tham chiếu "Điều N" gắn với văn bản trong chính câu hỏi.

Dùng lại `CitationIndex` (bộ rút trích của gold) trên văn bản câu hỏi: "Điều N" gắn với số hiệu hoặc tên luật gần nhất, chỉ nhận
cặp (văn bản, Điều) có trong `provisions.jsonl`. Kênh trả các Điều thực sự resolve được, theo thứ tự xuất hiện trong câu, có thể
rỗng. Hai chế độ:

- `temporal=False` (B0, không có bộ lọc thời gian): văn bản nhiều phiên bản cùng tên chọn bản mới nhất, Điều không lọc hiệu lực.
- `temporal=True` (C1): chọn phiên bản theo ngày đăng câu hỏi và bỏ Điều không có unit còn hiệu lực tại ngày đó.
"""

from __future__ import annotations

import collections
import json
from collections.abc import Iterable
from pathlib import Path

from labor_law_rag.official.legal_relations.citations import CitationIndex

from .ranking import live_articles


class ExactReference:
    def __init__(self, root: Path):
        documents = [
            json.loads(x) for x in (root / "documents.jsonl").read_text("utf-8").splitlines()
        ]
        labels: dict[str, set[str]] = collections.defaultdict(set)
        with (root / "provisions.jsonl").open(encoding="utf-8") as handle:
            for line in handle:
                row = json.loads(line)
                if row["kind"] == "article" and "~" not in row["label"]:
                    labels[row["doc_id"]].add(row["label"])
        self.index = CitationIndex(documents, labels)
        self.article_of: dict[str, str] = {}
        self.validity_of: dict[str, dict] = {}
        self.units_of: dict[str, list[str]] = collections.defaultdict(list)
        with (root / "units.jsonl").open(encoding="utf-8") as handle:
            for line in handle:
                unit = json.loads(line)
                label = unit["provision_id"].split(":", 1)[1].split(":", 1)[1]
                article = f"{unit['doc_id']}:{label}"
                self.article_of[unit["unit_id"]] = article
                self.validity_of[unit["unit_id"]] = {k: unit[k] for k in ("valid_from", "valid_to")}
                self.units_of[article].append(unit["unit_id"])

    def refs(
        self, query: str, query_time: str | None, *, temporal: bool, mask: Iterable[str] = ()
    ) -> list[str]:
        """Điều (`doc_id:label`) resolve từ câu hỏi, theo thứ tự xuất hiện, đã bỏ mask."""
        found, _ = self.index.extract(query, query_time if temporal else None)
        ordered = list(dict.fromkeys(f"{item['doc_id']}:{item['label']}" for item in found))
        if not temporal:
            masked = set(mask)
            return [a for a in ordered if a not in masked and a in self.units_of]
        units = [u for a in ordered for u in self.units_of.get(a, ())]
        return live_articles(units, self.article_of, self.validity_of, query_time, mask)
