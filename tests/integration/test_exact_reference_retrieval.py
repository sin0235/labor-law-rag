import json

import pytest

from labor_law_rag.indexing.metadata import build_metadata_index
from labor_law_rag.retrieval import collapse_b0_window_hits
from labor_law_rag.retrieval.exact_reference import (
    ExactReferenceError,
    retrieve_exact_reference_seeds,
)
from tests.integration.test_metadata_index import (
    _fixture,
    _unit,
    _write_json,
    _write_units,
)


def _query_plan() -> dict:
    return {
        "explicit_document_refs": [{"number": "45/2013/NĐ-CP"}],
        "explicit_provision_refs": [],
    }


def test_ambiguous_provision_scope_is_not_an_exact_seed(tmp_path):
    metadata_dir = _build_exact_fixture(tmp_path)
    span = {"start": 0, "end": 7, "text": "Điều 10"}
    plan = {
        "explicit_document_refs": [],
        "explicit_provision_refs": [
            {"document_number": None, "path": ["ARTICLE:10"], "source_span": span}
        ],
        "unresolved_fields": [
            {"field": "document_number", "reason": "AMBIGUOUS_PROVISION_SCOPE", "source_span": span}
        ],
    }
    assert retrieve_exact_reference_seeds(plan, metadata_dir) == []
    plan["unresolved_fields"] = []
    assert retrieve_exact_reference_seeds(plan, metadata_dir)


@pytest.mark.parametrize("unresolved", [None, {}, ["bad"]])
def test_exact_reference_rejects_malformed_unresolved_fields(tmp_path, unresolved):
    plan = {**_query_plan(), "unresolved_fields": unresolved}
    with pytest.raises(ExactReferenceError, match="unresolved_fields"):
        retrieve_exact_reference_seeds(plan, _build_exact_fixture(tmp_path))


def _build_exact_fixture(tmp_path):
    units_path, catalog_path, metadata_dir, _ = _fixture(tmp_path)
    rows = [
        _unit(
            "article-10",
            "[DOCUMENT] 45/2013/NĐ-CP\n[STRUCTURE] ARTICLE:10",
        ),
        _unit(
            "clause-2",
            "[DOCUMENT] 45/2013/NĐ-CP\n[STRUCTURE] ARTICLE:10 > CLAUSE:2",
        ),
        _unit(
            "point-a",
            "[DOCUMENT] 45/2013/NĐ-CP\n[STRUCTURE] ARTICLE:10 > CLAUSE:2 > POINT:a",
        ),
    ]
    units_sha = _write_units(units_path, rows)
    run_path = units_path.parent / "run.json"
    run = json.loads(run_path.read_text(encoding="utf-8"))
    run["output_sha256"]["logical_retrieval_units.jsonl"] = units_sha
    _write_json(run_path, run)
    build_metadata_index(units_path, catalog_path, metadata_dir, "expand")
    return metadata_dir


def _build_b0_window_exact_fixture(tmp_path):
    units_path, catalog_path, metadata_dir, _ = _fixture(tmp_path)
    rows = [
        _unit("window-0", "[DOCUMENT] 45/2013/NĐ-CP\n[STRUCTURE] ARTICLE:10"),
        _unit("window-1", "[DOCUMENT] 45/2013/NĐ-CP\n[STRUCTURE] ARTICLE:10"),
    ]
    for row in rows:
        row["source_entity_id"] = "article-version-10"
    units_sha = _write_units(units_path, rows)
    run_path = units_path.parent / "run.json"
    run = json.loads(run_path.read_text(encoding="utf-8"))
    run["output_sha256"]["logical_retrieval_units.jsonl"] = units_sha
    _write_json(run_path, run)
    build_metadata_index(units_path, catalog_path, metadata_dir, "expand")
    return metadata_dir


def _build_b0_article_only_exact_fixture(tmp_path):
    units_path, catalog_path, metadata_dir, _ = _fixture(tmp_path)
    rows = [
        _unit(
            "article-10",
            "[DOCUMENT] 45/2013/NĐ-CP\n[STRUCTURE] ARTICLE:10",
        )
    ]
    units_sha = _write_units(units_path, rows)
    run_path = units_path.parent / "run.json"
    run = json.loads(run_path.read_text(encoding="utf-8"))
    run["output_sha256"]["logical_retrieval_units.jsonl"] = units_sha
    _write_json(run_path, run)
    build_metadata_index(units_path, catalog_path, metadata_dir, "expand")
    return metadata_dir


def test_exact_retrieval_rejects_tampered_metadata_checksum(tmp_path):
    units_path, catalog_path, metadata_dir, _ = _fixture(tmp_path)
    build_metadata_index(units_path, catalog_path, metadata_dir, "expand")
    with (metadata_dir / "metadata.jsonl").open("a", encoding="utf-8") as handle:
        handle.write("{}\n")

    with pytest.raises(ExactReferenceError, match="checksum metadata.jsonl"):
        retrieve_exact_reference_seeds(_query_plan(), metadata_dir, namespace="expand")


def test_exact_retrieval_rejects_lookup_row_outside_metadata(tmp_path):
    units_path, catalog_path, metadata_dir, _ = _fixture(tmp_path)
    build_metadata_index(units_path, catalog_path, metadata_dir, "expand")
    lookup_path = metadata_dir / "exact_reference_lookup.json"
    lookup = json.loads(lookup_path.read_text(encoding="utf-8"))
    lookup["references"]["document_number"]["45/2013/nđ-cp"] = [999]
    _write_json(lookup_path, lookup)
    manifest_path = metadata_dir / "index_manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    from labor_law_rag.indexing.metadata import _sha256

    manifest["output_sha256"]["exact_reference_lookup.json"] = _sha256(lookup_path)
    _write_json(manifest_path, manifest)

    with pytest.raises(ExactReferenceError, match="row_id ngoài metadata"):
        retrieve_exact_reference_seeds(_query_plan(), metadata_dir, namespace="expand")


def test_exact_retrieval_ranks_full_path_before_descendant_match(tmp_path):
    metadata_dir = _build_exact_fixture(tmp_path)
    query_plan = {
        "explicit_document_refs": [],
        "explicit_provision_refs": [
            {
                "document_number": "45/2013/NĐ-CP",
                "path": ["ARTICLE:10", "CLAUSE:2"],
            }
        ],
    }

    seeds = retrieve_exact_reference_seeds(query_plan, metadata_dir, namespace="expand")

    assert [seed["unit_id"] for seed in seeds[:2]] == ["clause-2", "point-a"]
    assert seeds[0]["score"] > seeds[1]["score"]
    assert seeds[0]["channel"] == "exact_reference"
    assert seeds[0]["rank"] == 1


@pytest.mark.parametrize(
    "table", ["document_number", "structure_label", "structure_path", "document_structure"]
)
def test_exact_retrieval_rejects_rehashed_lookup_not_matching_metadata(tmp_path, table):
    metadata_dir = _build_exact_fixture(tmp_path)
    lookup_path = metadata_dir / "exact_reference_lookup.json"
    lookup = json.loads(lookup_path.read_text())
    index = lookup["references"][table]
    if table == "document_number":
        index["văn bản khác"] = index.pop(next(iter(index)))
    else:
        key = next(key for key, row_ids in index.items() if len(row_ids) < 3)
        index[key] = sorted(set(index[key]) | (set(range(3)) - set(index[key])))
    _write_json(lookup_path, lookup)
    from labor_law_rag.indexing.metadata import _sha256

    manifest_path = metadata_dir / "index_manifest.json"
    manifest = json.loads(manifest_path.read_text())
    manifest["output_sha256"]["exact_reference_lookup.json"] = _sha256(lookup_path)
    _write_json(manifest_path, manifest)
    with pytest.raises(ExactReferenceError, match="không khớp tài liệu/cấu trúc"):
        retrieve_exact_reference_seeds(_query_plan(), metadata_dir)


def test_exact_retrieval_falls_back_to_article_for_b0_nested_reference(tmp_path):
    metadata_dir = _build_b0_article_only_exact_fixture(tmp_path)
    query_plan = {
        "explicit_document_refs": [],
        "explicit_provision_refs": [
            {
                "document_number": "45/2013/NĐ-CP",
                "path": ["ARTICLE:10", "CLAUSE:2"],
            }
        ],
    }

    seeds = retrieve_exact_reference_seeds(query_plan, metadata_dir, namespace="expand")

    assert [seed["unit_id"] for seed in seeds] == ["article-10"]


def test_exact_retrieval_deduplicates_overlapping_references(tmp_path):
    metadata_dir = _build_exact_fixture(tmp_path)
    query_plan = {
        "explicit_document_refs": [{"number": "45/2013/NĐ-CP"}],
        "explicit_provision_refs": [{"document_number": "45/2013/NĐ-CP", "path": ["ARTICLE:10"]}],
    }

    seeds = retrieve_exact_reference_seeds(query_plan, metadata_dir, namespace="expand")

    assert len({seed["row_id"] for seed in seeds}) == len(seeds)
    article = next(seed for seed in seeds if seed["unit_id"] == "article-10")
    assert len(article["matched_reference_keys"]) == 2


@pytest.mark.parametrize(
    "paths,allowed,expected",
    [
        ([["ARTICLE:10"]], None, {"article-10-v0", "article-10-v1"}),
        ([["ARTICLE:99"]], None, set()),
        ([], None, {"article-10-v0", "article-10-v1", "article-11"}),
        ([["ARTICLE:10", "CLAUSE:2"]], None, {"article-10-v0", "article-10-v1"}),
        ([["ARTICLE:10"], ["ARTICLE:11"]], None, {"article-10-v0", "article-10-v1", "article-11"}),
        ([["ARTICLE:10"]], {2}, set()),
    ],
)
def test_qualified_provision_does_not_expand_its_document(tmp_path, paths, allowed, expected):
    units_path, catalog_path, metadata_dir, _ = _fixture(tmp_path)
    rows = [
        _unit("article-10-v0", "[DOCUMENT] 45/2013/NĐ-CP\n[STRUCTURE] ARTICLE:10"),
        _unit("article-10-v1", "[DOCUMENT] 45/2013/NĐ-CP\n[STRUCTURE] ARTICLE:10"),
        _unit("article-11", "[DOCUMENT] 45/2013/NĐ-CP\n[STRUCTURE] ARTICLE:11"),
    ]
    digest = _write_units(units_path, rows)
    run_path = units_path.parent / "run.json"
    run = json.loads(run_path.read_text())
    run["output_sha256"]["logical_retrieval_units.jsonl"] = digest
    _write_json(run_path, run)
    build_metadata_index(units_path, catalog_path, metadata_dir, "expand")
    plan = {
        "explicit_document_refs": [{"number": "45/2013/NĐ-CP"}],
        "explicit_provision_refs": [
            {"document_number": "45/2013/nđ-cp", "path": path} for path in paths
        ],
    }
    seeds = retrieve_exact_reference_seeds(plan, metadata_dir, eligible_row_ids=allowed)
    assert {row["unit_id"] for row in seeds} == expected
    assert all("document:45/2013/nđ-cp" in row["matched_reference_keys"] for row in seeds)


def test_exact_retrieval_filters_temporal_rows_before_ranking(tmp_path):
    metadata_dir = _build_exact_fixture(tmp_path)
    query_plan = {
        "explicit_document_refs": [{"number": "45/2013/NĐ-CP"}],
        "explicit_provision_refs": [],
    }

    seeds = retrieve_exact_reference_seeds(
        query_plan,
        metadata_dir,
        namespace="expand",
        eligible_row_ids={1},
    )

    assert [seed["row_id"] for seed in seeds] == [1]


def test_exact_retrieval_returns_empty_for_query_without_explicit_refs(tmp_path):
    metadata_dir = _build_exact_fixture(tmp_path)

    assert (
        retrieve_exact_reference_seeds(
            {"explicit_document_refs": [], "explicit_provision_refs": []},
            metadata_dir,
            namespace="expand",
        )
        == []
    )


@pytest.mark.parametrize("limit", [0, 101, True])
def test_exact_retrieval_rejects_invalid_limit(tmp_path, limit):
    metadata_dir = _build_exact_fixture(tmp_path)
    with pytest.raises(ExactReferenceError, match="limit"):
        retrieve_exact_reference_seeds(_query_plan(), metadata_dir, namespace="expand", limit=limit)


def test_exact_seeds_are_compatible_with_b0_window_collapse(tmp_path):
    metadata_dir = _build_b0_window_exact_fixture(tmp_path)
    seeds = retrieve_exact_reference_seeds(
        {
            "explicit_document_refs": [],
            "explicit_provision_refs": [
                {"document_number": "45/2013/NĐ-CP", "path": ["ARTICLE:10"]}
            ],
        },
        metadata_dir,
        namespace="expand",
    )

    collapsed = collapse_b0_window_hits(seeds)

    assert collapsed == [
        {
            "source_entity_id": "article-version-10",
            "score": seeds[0]["score"],
            "best_window_unit_id": min(seed["unit_id"] for seed in seeds),
        }
    ]


def test_exact_retrieval_limit_keeps_one_window_per_article_version(tmp_path):
    units_path, catalog_path, metadata_dir, _ = _fixture(tmp_path)
    rows = [
        _unit("article-10-window-0", "[DOCUMENT] 45/2013/NĐ-CP\n[STRUCTURE] ARTICLE:10"),
        _unit("article-10-window-1", "[DOCUMENT] 45/2013/NĐ-CP\n[STRUCTURE] ARTICLE:10"),
        _unit("article-11-window-0", "[DOCUMENT] 45/2013/NĐ-CP\n[STRUCTURE] ARTICLE:11"),
    ]
    rows[0]["source_entity_id"] = rows[1]["source_entity_id"] = "article-version-10"
    rows[2]["source_entity_id"] = "article-version-11"
    units_sha = _write_units(units_path, rows)
    run_path = units_path.parent / "run.json"
    run = json.loads(run_path.read_text(encoding="utf-8"))
    run["output_sha256"]["logical_retrieval_units.jsonl"] = units_sha
    _write_json(run_path, run)
    build_metadata_index(units_path, catalog_path, metadata_dir, "expand")

    seeds = retrieve_exact_reference_seeds(_query_plan(), metadata_dir, namespace="expand", limit=2)

    assert {seed["source_entity_id"] for seed in seeds} == {
        "article-version-10",
        "article-version-11",
    }
    assert seeds[0]["unit_id"] == "article-10-window-0"
