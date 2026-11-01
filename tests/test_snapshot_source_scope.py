"""Snapshot giữ nội dung Điều chung; domain không cấp quyền normative cho phần bổ sung."""

import pytest

from labor_law_rag.chunking.logical_units import _snapshot_source_versions


def _sources():
    provisions = {
        key: {"provision_id": key, "path_raw": path}
        for key, path in (
            ("article", ["CHAPTER:X", "ARTICLE:155"]),
            ("missing", ["CHAPTER:X", "ARTICLE:155", "CLAUSE:3"]),
            ("kept", ["CHAPTER:X", "ARTICLE:155", "CLAUSE:4"]),
            ("appendix", ["APPENDIX:1", "ARTICLE:155"]),
            ("other", ["CHAPTER:X", "ARTICLE:156"]),
        )
    }
    versions = {
        key: {"version_id": key, "provision_id": pid, "artifact_id": artifact}
        for key, pid, artifact in (
            ("root", "article", "source"),
            ("clause3", "missing", "source"),
            ("clause4", "kept", "source"),
            ("other-version", "missing", "amended"),
            ("appendix-version", "appendix", "source"),
            ("outside", "other", "source"),
        )
    }
    articles = [
        {
            "source_entity_id": "root",
            "verification_status": "B0_SOURCE_BOUND_CONTENT",
            "provenance": {
                "source_version_ids": ["root", "unresolved-addition"],
                "artifact_ids": ["source"],
                "artifact_id": "source",
            },
        }
    ]
    return articles, versions, provisions


def test_snapshot_closure_restores_sibling_without_merging_artifact_or_appendix():
    articles, versions, provisions = _sources()
    selected, missing = _snapshot_source_versions(articles, versions, provisions)
    assert selected == {"root", "clause3", "clause4"}
    assert missing == ["unresolved-addition"]
    assert _snapshot_source_versions(articles * 2, versions, provisions) == (selected, missing)


@pytest.mark.parametrize("case", ["unbound", "missing-identity"])
def test_snapshot_roster_rejects_unbound_or_unknown_source(case):
    articles, versions, provisions = _sources()
    if case == "unbound":
        articles[0]["verification_status"] = "CANDIDATE"
    else:
        del provisions["article"]
    with pytest.raises(ValueError, match="nguồn|identity"):
        _snapshot_source_versions(articles, versions, provisions)
