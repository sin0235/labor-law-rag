from scripts.diagnostics.diagnose_gate_blocked_gold import _interval_relation, diagnose


def test_interval_relation_against_as_of():
    assert (
        _interval_relation({"valid_from": "2005-01-04", "valid_to": "2013-07-01"}, "2026-09-04")
        == "ENDED_BEFORE_AS_OF"
    )
    assert (
        _interval_relation({"valid_from": "2027-01-01", "valid_to": None}, "2026-09-04")
        == "NOT_YET_IN_FORCE"
    )
    assert (
        _interval_relation({"valid_from": "2013-07-01", "valid_to": None}, "2026-09-04") == "OTHER"
    )


def test_diagnose_classifies_reachable_and_blocked():
    def b0(entity, article, sources):
        return {
            "source_entity_id": entity,
            "unit_id": f"w-{entity}",
            "unit_type": "PROVISION_VERSION",
            "structure": {"path": [f"ARTICLE:{article}"]},
            "document": {"number": "1/2020"},
            "provenance": {"source_version_ids": sources},
        }

    def c1(sid, row_id, valid_to):
        return {
            "source_entity_id": sid,
            "row_id": row_id,
            "document": {"number": "1/2020"},
            "temporal": {"legal_interval": {"valid_from": "2000-01-01", "valid_to": valid_to}},
        }

    decisions = {
        0: {"status": "TRUE", "reason_code": "ELIGIBLE_ORDINARY"},
        1: {"status": "FALSE", "reason_code": "OUTSIDE_EFFECTIVITY"},
    }
    result = diagnose(
        [{"source_article_keys": ["1/2020::article:1", "1/2020::article:2"]}],
        [b0("e1", "1", ["p0"]), b0("e2", "2", ["p1"])],
        [c1("p0", 0, None), c1("p1", 1, "2010-01-01")],
        decisions,
    )
    assert result["class_counts"] == {"REACHABLE": 1, "BLOCKED": 1}
    assert result["blocked_outside_relation"] == {"ENDED_BEFORE_AS_OF": 1}
