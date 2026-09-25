"""Gộp điểm cửa sổ B0 trước khi hợp nhất thứ hạng."""

from __future__ import annotations

from collections.abc import Iterable
from math import isfinite


def collapse_b0_window_hits(hits: Iterable[dict]) -> list[dict]:
    """Gộp một kênh điểm cửa sổ về Điều-version bằng điểm cao nhất trước RRF."""
    best_by_version: dict[str, dict] = {}
    for hit in hits:
        if not isinstance(hit, dict):
            raise TypeError("B0 hit must be an object")
        unit_id = hit.get("unit_id")
        version_id = hit.get("source_entity_id")
        raw_score = hit.get("score")
        if not isinstance(unit_id, str) or not unit_id:
            raise ValueError("B0 hit is missing unit_id")
        if not isinstance(version_id, str) or not version_id:
            raise ValueError("B0 hit is missing source_entity_id")
        if isinstance(raw_score, (bool, str, bytes)):
            raise TypeError("B0 score must be numeric")
        try:
            score = float(raw_score)
        except TypeError as error:
            raise TypeError("B0 score must be numeric") from error
        except (ValueError, OverflowError) as error:
            raise ValueError("B0 score must be a finite number") from error
        if not isfinite(score):
            raise ValueError("B0 score must be a finite number")

        current = best_by_version.get(version_id)
        if (
            current is None
            or score > current["score"]
            or (score == current["score"] and unit_id < current["best_window_unit_id"])
        ):
            best_by_version[version_id] = {
                "source_entity_id": version_id,
                "score": score,
                "best_window_unit_id": unit_id,
            }
    return sorted(
        best_by_version.values(),
        key=lambda row: (-row["score"], row["source_entity_id"]),
    )
