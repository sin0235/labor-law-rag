

def test_b0_versions_are_eligible_when_any_source_provision_is_eligible():
    from labor_law_rag.retrieval.b0 import b0_eligible_versions

    versions = [
        {"version_id": "b0-1", "source_version_ids": ["p1", "p2"]},
        {"version_id": "b0-2", "source_version_ids": ["p3"]},
        {"version_id": "b0-3", "source_version_ids": []},
    ]
    assert b0_eligible_versions(versions, {"p2", "p9"}) == {"b0-1"}
    assert b0_eligible_versions(versions, set()) == set()
