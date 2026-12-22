"""Kiểm thử lineage bằng fixture tách biệt với smoke trên corpus thật."""

import hashlib
import json
from pathlib import Path

import pytest

from labor_law_rag.chunking.b0_units import B0ArticleError, _article_citation_provenance
from scripts.corpus_tools.repair_b0_citation_lineage import _rewrite_units


def _write_jsonl(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        "".join(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n" for row in rows),
        encoding="utf-8",
    )


def _citation_inputs(root: Path) -> tuple[dict, dict, dict, dict, dict]:
    artifact_rows = []
    catalog_rows = {}
    bindings = []
    version_sources = []
    urls = {
        "root": "https://vbpl.example.test/document/root",
        "amendment": "https://vbpl.example.test/document/amendment",
    }
    for label in ("root", "amendment"):
        artifact_id = f"artifact-{label}"
        artifact_key = f"vbpl-{label}"
        storage_path = f"data/raw/vbpl/2026-09-04/{label}.json"
        raw_path = root / storage_path
        raw_path.parent.mkdir(parents=True, exist_ok=True)
        raw_path.write_text(f"fixture source {label}\n", encoding="utf-8")
        checksum = hashlib.sha256(raw_path.read_bytes()).hexdigest()
        artifact_rows.append(
            {
                "artifact_id": artifact_id,
                "artifact_key": artifact_key,
                "source": "vbpl",
                "selection_verification_status": "VERIFIED",
                "source_url": urls[label],
                "resolved_url": urls[label],
                "sha256": checksum,
                "storage_path": storage_path,
                "role": "official_consolidated_text"
                if label == "root"
                else "official_record_with_fulltext",
            }
        )
        catalog_rows[artifact_key] = {
            "artifact_key": artifact_key,
            "source": "vbpl",
            "selection_verification_status": "VERIFIED",
            "url": urls[label],
        }
        bindings.append({"artifact_id": artifact_id})
        version_sources.append(
            {
                "artifact_id": artifact_id,
                "version_id": "article-v1" if label == "root" else "clause-v2",
                "node_type": "ARTICLE" if label == "root" else "CLAUSE",
                "artifact_locator": "$.article.3" if label == "root" else "$.article.3.clause",
                "source_element_indexes": [10, 11] if label == "root" else [12],
            }
        )
        if label == "amendment":
            version_sources.append(
                {
                    "artifact_id": artifact_id,
                    "version_id": "article-v1",
                    "node_type": "ARTICLE",
                    "artifact_locator": "$.article.3",
                    "source_element_indexes": [10, 11, 12],
                }
            )
    article = {
        "article_version_id": "article-v1",
        "content_origin": "SOURCE",
        "source_artifacts": bindings,
        "source_version_provenance": version_sources,
        "derivation_steps": [],
    }
    catalog_sources = {"vbpl": {"allowed_hosts": ["vbpl.example.test"]}}
    return (
        article,
        {row["artifact_id"]: row for row in artifact_rows},
        catalog_rows,
        catalog_sources,
        urls,
    )


def test_rewrite_b0_units_projects_verifier_fields_and_preserves_all_source_bindings(tmp_path):
    article, artifacts, catalog_artifacts, catalog_sources, urls = _citation_inputs(tmp_path)
    source_units = tmp_path / "source_units.jsonl"
    article_versions = tmp_path / "article_versions.jsonl"
    target_units = tmp_path / "staging/units/2026-09-04/logical_retrieval_units.jsonl"
    original = {
        "unit_id": "window-1",
        "source_entity_id": "article-v1",
        "version_id": "article-v1",
        "retrieval_text": "[DOCUMENT] Fixture\n[STRUCTURE] ARTICLE:3\n[TEXT] fixture content",
        "content_hash": hashlib.sha256(
            b"[DOCUMENT] Fixture\n[STRUCTURE] ARTICLE:3\n[TEXT] fixture content"
        ).hexdigest(),
        "provenance": {},
    }
    _write_jsonl(source_units, [original])
    _write_jsonl(article_versions, [article])

    result, verified_artifacts = _rewrite_units(
        source_units,
        article_versions,
        target_units,
        artifacts,
        catalog_artifacts,
        catalog_sources,
        "a" * 64,
        "b" * 64,
        tmp_path,
    )
    repaired = json.loads(target_units.read_text(encoding="utf-8"))
    provenance = repaired["provenance"]

    assert result["unit_count"] == result["populated_count"] == 1
    assert (
        result["retrieval_projection_sha256_before"] == result["retrieval_projection_sha256_after"]
    )
    assert {key: value for key, value in repaired.items() if key != "provenance"} == {
        key: value for key, value in original.items() if key != "provenance"
    }
    assert provenance["official_source_url"] == urls["root"]
    assert set(provenance["official_source_urls"]) == set(urls.values())
    assert {row["artifact_id"] for row in provenance["artifact_bindings"]} == set(artifacts)
    root_binding = next(
        row for row in provenance["artifact_bindings"] if row["artifact_id"] == "artifact-root"
    )
    assert provenance["artifact_id"] == root_binding["artifact_id"]
    assert provenance["artifact_sha256"] == root_binding["sha256"]
    assert provenance["artifact_locator"] == "$.article.3"
    assert root_binding["version_bindings"][0]["source_element_indexes"] == [10, 11]
    amendment_binding = next(
        row for row in provenance["artifact_bindings"] if row["artifact_id"] == "artifact-amendment"
    )
    assert {row["version_id"] for row in amendment_binding["version_bindings"]} == {
        "article-v1",
        "clause-v2",
    }
    assert set(verified_artifacts) == set(artifacts)


def test_article_citation_provenance_rejects_ambiguous_primary_locator(tmp_path):
    article, artifacts, catalog_artifacts, catalog_sources, _ = _citation_inputs(tmp_path)
    article["source_version_provenance"].append(
        {
            "artifact_id": "artifact-root",
            "version_id": "article-v1",
            "node_type": "ARTICLE",
            "artifact_locator": "$.article.other",
        }
    )

    with pytest.raises(B0ArticleError, match="artifact_locator duy nhất"):
        _article_citation_provenance(
            article,
            artifacts,
            catalog_artifacts,
            catalog_sources,
            "a" * 64,
            "b" * 64,
        )


def test_article_citation_provenance_rejects_url_not_bound_by_catalog(tmp_path):
    article, artifacts, catalog_artifacts, catalog_sources, _ = _citation_inputs(tmp_path)
    artifacts["artifact-root"]["source_url"] = "https://untrusted.example/law"

    with pytest.raises(B0ArticleError, match="URL artifact không khớp catalog"):
        _article_citation_provenance(
            article,
            artifacts,
            catalog_artifacts,
            catalog_sources,
            "a" * 64,
            "b" * 64,
        )


def test_citation_accepts_candidate_selection_with_bound_official_source(tmp_path):
    article, artifacts, catalog, sources, urls = _citation_inputs(tmp_path)
    for row in [*artifacts.values(), *catalog.values()]:
        row["selection_verification_status"] = "CANDIDATE"
    provenance = _article_citation_provenance(
        article, artifacts, catalog, sources, "a" * 64, "b" * 64
    )
    assert provenance["official_source_url"] == urls["root"]
    artifacts["artifact-root"]["source_url"] = "https://untrusted.example/law"
    with pytest.raises(B0ArticleError, match="URL artifact không khớp catalog"):
        _article_citation_provenance(article, artifacts, catalog, sources, "a" * 64, "b" * 64)


@pytest.mark.parametrize("parent_hash_valid", [False, True])
def test_citation_binds_derived_pdf_to_catalog_raw_parent(tmp_path, parent_hash_valid):
    article, artifacts, catalog, sources, _ = _citation_inputs(tmp_path)
    original = artifacts["artifact-root"]
    artifacts["artifact-original"] = original | {"artifact_id": "artifact-original"}
    artifacts["artifact-root"] = original | {
        "artifact_key": "vbpl-root-pdf",
        "sha256": "c" * 64,
        "storage_path": "data/interim/expand/office_companions/root.pdf",
        "derivation": {
            "source_artifact_id": "artifact-original",
            "source_sha256": original["sha256"] if parent_hash_valid else "d" * 64,
            "method": "libreoffice_pdf",
            "tool_version": "fixture",
        },
    }
    if not parent_hash_valid:
        with pytest.raises(B0ArticleError, match="lineage"):
            _article_citation_provenance(article, artifacts, catalog, sources, "a" * 64, "b" * 64)
        return
    provenance = _article_citation_provenance(
        article, artifacts, catalog, sources, "a" * 64, "b" * 64
    )
    assert {b["artifact_id"] for b in provenance["artifact_bindings"]} == set(artifacts)
    derived = next(
        b for b in provenance["artifact_bindings"] if b["artifact_id"] == "artifact-root"
    )
    assert derived["derivation"] == artifacts["artifact-root"]["derivation"]
    assert provenance["artifact_id"] == "artifact-root"
    assert provenance["artifact_locator"] == "$.article.3"
