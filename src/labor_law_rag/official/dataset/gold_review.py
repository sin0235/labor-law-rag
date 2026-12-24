"""Danh sách câu Q&A bị loại sau lượt rà nhãn gold bằng LLM (`gold_review.json` do `scripts/official_v2/gold/review_gold_llm.py` ghi).

Rà bằng mô hình, không phải rà soát thủ công: câu nghi ngờ bị loại khỏi train và đánh giá, nhãn không bị sửa.
Thiếu tệp thì không loại câu nào (corpus chưa qua lượt rà).
"""

from __future__ import annotations

import json
from pathlib import Path


def excluded(root: Path, train: bool = False) -> set[str]:
    """`exclude` (mọi lượt rà cùng đánh dấu) loại khỏi mọi tập; `exclude_eval` (lượt rà không đồng thuận) chỉ loại khỏi
    dev/test/eval, nên `train=True` không gồm nhóm này."""
    path = root / "gold_review.json"
    if not path.exists():
        return set()
    data = json.loads(path.read_text("utf-8"))
    return set(data["exclude"]) | (set() if train else set(data.get("exclude_eval", ())))
