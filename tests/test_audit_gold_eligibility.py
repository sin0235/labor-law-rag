"""Audit chỉ đọc: phân loại Điều gold theo độ phủ corpus và cờ eligibility tĩnh."""

import json

import pytest

from scripts.diagnostics.audit_gold_eligibility import audit, main


def _unit(number, article, eligible, reason="R"):
    return {
        "unit_type": "PROVISION_VERSION",
        "document": {"number": number},
        "structure": {"path": ["CHAPTER:I", f"ARTICLE:{article}"]},
        "normative_retrieval_eligible": eligible,
        "temporal": {"eligibility_reason": reason},
    }


def _version(number, article):
    return {"document_label": f"{number} — Tên", "article_label": f"ARTICLE:{article}"}


def _label(query_id, *keys):
    return {"query_id": query_id, "source_article_keys": list(keys)}


def test_classifies_each_gold_article_and_counts_affected_queries():
    labels = [
        _label("q1", "L1::article:1"),
        _label("q2", "L1::article:2", "L1::article:3"),
        _label("q3", "L1::article:4"),
        _label("q4", "L1::article:5"),
        _label("q5", "L1::article:1"),
        _label("q6", "L1::article:6"),
    ]
    versions = [_version("L1", n) for n in (1, 2, 3, 4)]
    units = [
        _unit("L1", 1, True),
        _unit("L1", 2, True),
        _unit("L1", 2, False),
        _unit("L1", 3, False, "UNKNOWN_TIME"),
        {**_unit("L1", 9, True), "unit_type": "LEGISLATIVE_ACTION"},
        _unit("L1", 6, True),
    ]

    result = audit(labels, versions, units)

    classes = {key: row["classification"] for key, row in result["per_article"].items()}
    assert classes == {
        "L1::article:1": "ALL_ELIGIBLE",
        "L1::article:2": "PARTIAL",
        "L1::article:3": "BLOCKED_ALL",
        "L1::article:4": "NO_C1_UNITS",
        "L1::article:5": "MISSING_IN_CORPUS",
        "L1::article:6": "ALL_ELIGIBLE",
    }
    assert result["articles_missing_in_b0_corpus"] == ["L1::article:5", "L1::article:6"]
    assert result["article_counts"] == {
        "ALL_ELIGIBLE": 2,
        "PARTIAL": 1,
        "BLOCKED_ALL": 1,
        "NO_C1_UNITS": 1,
        "MISSING_IN_CORPUS": 1,
    }
    assert result["queries_total"] == 6
    assert result["queries_with_unreachable_gold"] == ["q2", "q3", "q4"]
    assert result["queries_all_gold_unreachable"] == ["q3", "q4"]
    assert result["blocked_reasons"] == {"UNKNOWN_TIME": 1}
    assert result["gate"] == "STATIC_FLAG_NOT_PER_QUERY_GATE"


def test_audit_rejects_labels_without_keys_and_duplicate_queries():
    with pytest.raises(TypeError, match="source_article_keys"):
        audit([{"query_id": "q"}], [], [])
    with pytest.raises(ValueError, match="trùng"):
        audit([_label("q", "L::article:1"), _label("q", "L::article:2")], [], [])


def test_main_writes_receipt_with_input_checksums_and_refuses_overwrite(tmp_path):
    labels = tmp_path / "labels.jsonl"
    labels.write_text(json.dumps(_label("q", "L1::article:1")) + "\n")
    versions = tmp_path / "versions.jsonl"
    versions.write_text(json.dumps(_version("L1", 1)) + "\n")
    metadata = tmp_path / "metadata.jsonl"
    metadata.write_text(json.dumps(_unit("L1", 1, True)) + "\n")
    out = tmp_path / "out"
    args = [
        "--labels",
        str(labels),
        "--versions",
        str(versions),
        "--metadata",
        str(metadata),
        "--output",
        str(out),
    ]

    main(args)

    receipt = json.loads((out / "audit.json").read_text())
    assert set(receipt["inputs_sha256"]) == {"labels", "versions", "metadata"}
    assert receipt["article_counts"]["ALL_ELIGIBLE"] == 1
    with pytest.raises(FileExistsError):
        main(args)
