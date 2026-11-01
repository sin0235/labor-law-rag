"""Load synthetic qa.v1 cases without exposing their oracle to consumers."""

from __future__ import annotations

import copy
import json
from pathlib import Path

FIXTURES = Path(__file__).parent / "fixtures"


def load_case(path: str | Path) -> dict:
    case = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(case, dict) or case.get("contract_version") != "qa.v1":
        raise ValueError(f"not a qa.v1 fixture: {path}")
    return case


def cases(directory: str | Path = FIXTURES) -> list[dict]:
    paths = sorted(Path(directory).glob("*.json"))
    if not paths:
        raise ValueError(f"no fixtures found: {directory}")
    result = [load_case(path) for path in paths]
    ids = [item.get("case_id") for item in result]
    if any(not isinstance(item, str) or not item.strip() for item in ids) or len(set(ids)) != len(
        ids
    ):
        raise ValueError("fixture case_id must be a unique nonempty string")
    return result


def consumer_input(case: dict) -> dict:
    """Return only the values available to generation and citation consumers."""
    return copy.deepcopy(
        {
            "request": case["request"],
            "retrieved_units": case["retrieved_units"],
            "support_links": case["support_links"],
        }
    )
