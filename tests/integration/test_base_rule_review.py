import json

from labor_law_rag.temporal.base_rule_review import _sample_jsonl


def test_base_rule_sample_is_deterministic_and_stratified(tmp_path):
    path = tmp_path / "decisions.jsonl"
    rows = [
        {"id": f"{group}-{index}", "group": group, "include": index < 7}
        for group in ("A", "B")
        for index in range(8)
    ]
    path.write_text(
        "".join(json.dumps(row) + "\n" for row in rows),
        encoding="utf-8",
    )

    arguments = {
        "layer": "TEST",
        "per_stratum": 3,
        "include": lambda row: row["include"],
        "stratum": lambda row: (row["group"],),
        "record_id": lambda row: row["id"],
        "salt": "frozen-snapshot",
    }
    first, population, strata = _sample_jsonl(path, **arguments)
    second, _, _ = _sample_jsonl(path, **arguments)

    assert first == second
    assert population == 14
    assert strata == 2
    assert len(first) == 6
    opaque_strata = {opaque for _, opaque in first}
    assert len(opaque_strata) == 2
    assert all(value.startswith("BASE_RULE::TEST::") for value in opaque_strata)
