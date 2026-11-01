"""Kiểm source-fragment temporal alignment trên fixture expand nhỏ."""

import hashlib
import json

import pytest

from labor_law_rag.evaluation import source_temporal_alignment as alignment
from labor_law_rag.evaluation.cohort_sources import canonical, digest
from labor_law_rag.evaluation.source_temporal_scoring import _validate_alignment
from labor_law_rag.parsing.source_text import visible_html_text


def _write(path, raw):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(raw)


def _unit(system, version, text, source, html):
    content_hash = digest(text.encode("utf-8"))
    common = {
        "unit_id": f"unit-{version}",
        "source_entity_id": version,
        "unit_type": "PROVISION_VERSION",
        "snapshot_cutoff": "2026-09-04",
        "content_hash": content_hash,
        "text_raw": text,
    }
    if system == "C1":
        common["provenance"] = {
            "artifact_id": source["artifact_id"],
            "artifact_sha256": source["sha256"],
            "source_content_hash": digest(html.encode("utf-8")),
            "source_locator": source["locator"],
            "storage_path": source["path"],
            "official_source_url": source["source_url"],
        }
        common["source_content_verification"] = {
            "status": "SOURCE_CONTENT_VERIFIED",
            "artifact_id": source["artifact_id"],
            "artifact_sha256": source["sha256"],
            "source_content_sha256": digest(html.encode("utf-8")),
            "source_locator": source["locator"],
        }
    else:
        common["provenance"] = {
            "artifact_bindings": [
                {
                    "artifact_id": source["artifact_id"],
                    "sha256": source["sha256"],
                    "storage_path": source["path"],
                    "source_url": source["source_url"],
                    "version_bindings": [
                        {
                            "version_id": version,
                            "artifact_locator": source["locator"],
                            "source_content_sha256": digest(html.encode("utf-8")),
                            "source_element_indexes": [0],
                        }
                    ],
                }
            ]
        }
    return common


def _build_fixture(root):
    dataset = root / "data/processed/expand/source-cohort"
    query = canonical({"query_id": "q1", "question": "Q?", "task_mode": "NORMATIVE_QA"})
    cohort_label = canonical({"query_id": "q1", "case_checksum": "case-1"})
    _write(dataset / "queries.jsonl", query)
    _write(dataset / "labels.jsonl", cohort_label)
    dataset_manifest = {
        "namespace": "expand",
        "artifact_kind": "AUTO_SOURCE_EVIDENCE_COHORT",
        "setting": "TLCN_CORPUS_SOURCE_REFERENCE_STUDY",
        "files_sha256": {
            "queries.jsonl": digest(query),
            "labels.jsonl": digest(cohort_label),
        },
    }
    dataset_raw = canonical(dataset_manifest)
    _write(dataset / "manifest.json", dataset_raw)

    html = "<p>1. Điều khoản A áp dụng.</p><p>2. Điều khoản B được giữ lại.</p><p>3. Không được chọn.</p>"
    visible_text = visible_html_text(html)
    source_path = "data/raw/expand/law.json"
    source_payload = canonical(
        {
            "success": True,
            "data": {"documentContent": {"content": html}},
        }
    )
    _write(root / source_path, source_payload)
    source = {
        "artifact_id": "law-artifact-1",
        "sha256": digest(source_payload),
        "source_url": "https://example.test/law",
        "revision": "fixture-r1",
        "checked_at": "2026-10-18T00:00:00+00:00",
        "locator": "$.data.documentContent.content",
        "path": source_path,
    }
    clause_texts = {
        "candidate-a": "1. Điều khoản A áp dụng.",
        "candidate-b": "2. Điều khoản B được giữ lại.",
        "not-temporal": "3. Không được chọn.",
    }
    clauses = {}
    for clause_id, text in clause_texts.items():
        start = visible_text.index(text)
        clauses[clause_id] = {
            "text": text,
            "source_span": {"start": start, "end": start + len(text)},
            "source": source,
        }
    label = {
        "query_id": "q1",
        "issues": [
            {
                "temporal_applicability_gold": [
                    {"candidate_clause_id": "candidate-a", "expected": "TRUE"},
                    {"candidate_clause_id": "candidate-b", "expected": "UNKNOWN"},
                ]
            }
        ],
    }
    gold = root / "data/processed/expand/primary-gold"
    assertions = canonical({"sources": {"law": source}})
    clauses_raw = canonical(clauses)
    labels_raw = canonical(label)
    exclusions = b""
    for name, raw in {
        "assertions.json": assertions,
        "clauses.json": clauses_raw,
        "labels.jsonl": labels_raw,
        "train_exclusions.jsonl": exclusions,
    }.items():
        _write(gold / name, raw)
    gold_manifest = {
        "schema_version": 2,
        "namespace": "expand",
        "artifact_kind": "SOURCE_GROUNDED_GOLD_SUPPLEMENT",
        "source_manifest_sha256": digest(dataset_raw),
        "files_sha256": {
            "assertions.json": digest(assertions),
            "clauses.json": digest(clauses_raw),
            "labels.jsonl": digest(labels_raw),
            "train_exclusions.jsonl": digest(exclusions),
        },
    }
    _write(gold / "manifest.json", canonical(gold_manifest))

    cutoff = "2026-09-04"
    corpus_dir = root / "data/processed/expand/corpus-fixture"
    catalog = canonical({"snapshot_cutoff": cutoff})
    catalog_path = corpus_dir / "catalog/expanded.json"
    _write(catalog_path, catalog)
    unit_rows = {
        "B0": [_unit("B0", "b0-version-a", clause_texts["candidate-a"], source, html)],
        "C1": [
            _unit("C1", "parent-version-a", clause_texts["candidate-a"], source, html),
            _unit("C1", "child-version-a", clause_texts["candidate-a"], source, html),
        ],
    }
    corpus_files = {"catalog/expanded.json": digest(catalog)}
    index_dirs = {}
    for system, units in unit_rows.items():
        relative = "b0_articles" if system == "B0" else "logical_units"
        units_raw = b"".join(canonical(unit) for unit in units)
        units_path = corpus_dir / relative / "logical_retrieval_units.jsonl"
        run = canonical(
            {
                "status": "SUCCEEDED",
                "snapshot_cutoff": cutoff,
                "catalog_sha256": digest(catalog),
                "output_sha256": {"logical_retrieval_units.jsonl": digest(units_raw)},
            }
        )
        run_path = corpus_dir / relative / "run.json"
        _write(units_path, units_raw)
        _write(run_path, run)
        corpus_files[f"{relative}/logical_retrieval_units.jsonl"] = digest(units_raw)
        corpus_files[f"{relative}/run.json"] = digest(run)

        metadata_dir = root / f"artifacts/indexes/expand/{system}/metadata"
        metadata_rows = [
            {
                "row_id": row_id,
                "unit_id": unit["unit_id"],
                "snapshot_cutoff": cutoff,
                "source_entity_type": "PROVISION_VERSION",
                "source_entity_id": unit["source_entity_id"],
                "unit_type": "PROVISION_VERSION",
                "document": None,
                "document_references": [],
                "structure": {"path": [], "path_text": ""},
                "verification_status": "SOURCE_VERIFIED",
                "normative_retrieval_eligible": False,
                "provenance": unit["provenance"],
                "temporal": {},
                "content_hash": unit["content_hash"],
            }
            for row_id, unit in enumerate(units)
        ]
        metadata_raw = b"".join(canonical(row) for row in metadata_rows)
        lookup = {
            "schema_version": 1,
            "index_type": "EXACT_REFERENCE",
            "namespace": "expand",
            "snapshot_cutoff": cutoff,
            "references": {
                "document_number": {},
                "structure_label": {},
                "structure_path": {},
                "document_structure": {},
            },
        }
        lookup_raw = canonical(lookup)
        _write(metadata_dir / "metadata.jsonl", metadata_raw)
        _write(metadata_dir / "exact_reference_lookup.json", lookup_raw)
        index_manifest = {
            "schema_version": 1,
            "status": "SUCCEEDED",
            "index_type": "METADATA_EXACT",
            "namespace": "expand",
            "snapshot_cutoff": cutoff,
            "inputs": {
                "catalog.json": {
                    "path": "/old-host/catalog/expanded.json",
                    "sha256": digest(catalog),
                },
                "logical_retrieval_units.jsonl": {
                    "path": "/home/sin235/Projects/TLCN/old-host/units.jsonl",
                    "sha256": digest(units_raw),
                },
                "run.json": {"path": "/old-host/run.json", "sha256": digest(run)},
            },
            "output_sha256": {
                "metadata.jsonl": digest(metadata_raw),
                "exact_reference_lookup.json": digest(lookup_raw),
            },
        }
        _write(metadata_dir / "index_manifest.json", canonical(index_manifest))
        index_dirs[system] = metadata_dir.relative_to(root)

    corpus_manifest = {
        "namespace": "expand",
        "snapshot_cutoff": cutoff,
        "files": {path: {"sha256": sha} for path, sha in corpus_files.items()},
    }
    corpus_manifest_path = corpus_dir / "manifest.json"
    _write(corpus_manifest_path, canonical(corpus_manifest))
    return {
        "gold": gold,
        "dataset": dataset,
        "corpus_manifest": corpus_manifest_path,
        "index_dirs": index_dirs,
        "source_path": root / source_path,
        "source": source,
        "clauses": clauses,
        "visible_text": visible_text,
        "unit_paths": {
            system: corpus_dir
            / ("b0_articles" if system == "B0" else "logical_units")
            / "logical_retrieval_units.jsonl"
            for system in unit_rows
        },
    }


@pytest.fixture
def tiny_inputs(tmp_path, monkeypatch):
    values = _build_fixture(tmp_path)
    monkeypatch.setattr(alignment, "verify_source_gold", lambda *_args: {"valid": True})
    return {**values, "root": tmp_path}


def _build(values):
    return alignment.build_temporal_alignment(
        values["gold"],
        values["dataset"],
        values["corpus_manifest"],
        values["index_dirs"],
        values["root"],
    )


def test_aligns_only_gold_candidates_and_keeps_ambiguity_and_unresolved(tiny_inputs):
    result = _build(tiny_inputs)

    assert result["artifact_kind"] == "SOURCE_TEMPORAL_VERSION_ALIGNMENT"
    assert result["scope"] == "SOURCE_FRAGMENT_VERSION_CANDIDATES_NOT_ELIGIBILITY"
    assert result["clause_bindings"]["B0"]["candidate-a"]["status"] == "SINGLE"
    assert result["clause_bindings"]["C1"]["candidate-a"]["status"] == "AMBIGUOUS"
    assert result["clause_bindings"]["C1"]["candidate-a"]["candidate_version_ids"] == [
        "child-version-a",
        "parent-version-a",
    ]
    assert result["clause_bindings"]["B0"]["candidate-b"]["status"] == "UNRESOLVED"
    assert result["clause_bindings"]["C1"]["candidate-b"]["status"] == "UNRESOLVED"
    assert "not-temporal" not in result["clause_bindings"]["B0"]
    assert "not-temporal" not in result["source_fragments"]
    assert _validate_alignment(result) == result["clause_bindings"]["C1"]
    assert result["counts"]["clauses"] == 2
    assert result["counts"]["gold_temporal_assertions"] == 2
    assert result["counts"]["B0"] == {"SINGLE": 1, "AMBIGUOUS": 0, "UNRESOLVED": 1}
    assert result["counts"]["C1"] == {"SINGLE": 0, "AMBIGUOUS": 1, "UNRESOLVED": 1}
    assert result["corpus_manifest_path"] == "data/processed/expand/corpus-fixture/manifest.json"
    assert result["index_inputs"]["B0"]["metadata_dir"] == "artifacts/indexes/expand/B0/metadata"
    assert result["index_inputs"]["B0"]["logical_retrieval_units_sha256"]
    assert (
        result["index_inputs"]["B0"]["corpus_inputs"]["logical_retrieval_units.jsonl"]["path"]
        == "b0_articles/logical_retrieval_units.jsonl"
    )


def test_fragment_output_pins_source_identity_path_and_exact_span_hash(tiny_inputs):
    result = _build(tiny_inputs)
    fragment = result["source_fragments"]["candidate-a"]
    expected_text = "1. Điều khoản A áp dụng."

    assert fragment["text"] == expected_text
    assert fragment["source"]["artifact_id"] == "law-artifact-1"
    assert fragment["source"]["path"] == "data/raw/expand/law.json"
    assert fragment["source"]["sha256"] == tiny_inputs["source"]["sha256"]
    assert fragment["source"]["source_url"] == "https://example.test/law"
    assert fragment["source_span"]["start"] == tiny_inputs["visible_text"].index(expected_text)
    assert (
        fragment["source_span_sha256"] == hashlib.sha256(expected_text.encode("utf-8")).hexdigest()
    )


def test_rejects_changed_corpus_units_and_raw_source_hash(tiny_inputs):
    unit_path = tiny_inputs["unit_paths"]["C1"]
    unit_path.write_bytes(unit_path.read_bytes() + b"\n")
    with pytest.raises(ValueError, match="Corpus input sai checksum"):
        _build(tiny_inputs)

    tiny_inputs["source_path"].write_bytes(tiny_inputs["source_path"].read_bytes() + b" ")
    with pytest.raises(ValueError, match="Checksum source không khớp"):
        _build_fixture_source_only(tiny_inputs)


def _build_fixture_source_only(values):
    # Gọi helper grounding trực tiếp để test checksum raw độc lập với gold verifier.
    clause = values["clauses"]["candidate-a"]
    return alignment._source_text(clause, values["root"])


def test_rejects_metadata_provenance_drift_against_actual_units(tiny_inputs):
    metadata_dir = tiny_inputs["root"] / tiny_inputs["index_dirs"]["B0"]
    metadata_path = metadata_dir / "metadata.jsonl"
    rows = [json.loads(line) for line in metadata_path.read_bytes().splitlines()]
    rows[0]["provenance"] = {"artifact_id": "changed-source"}
    metadata_raw = b"".join(canonical(row) for row in rows)
    metadata_path.write_bytes(metadata_raw)
    index_path = metadata_dir / "index_manifest.json"
    manifest = json.loads(index_path.read_bytes())
    manifest["output_sha256"]["metadata.jsonl"] = digest(metadata_raw)
    index_path.write_bytes(canonical(manifest))

    with pytest.raises(ValueError, match="metadata/unit lineage"):
        _build(tiny_inputs)


def test_rejects_metadata_symlink_and_outside_project_inputs(tiny_inputs):
    source_dir = tiny_inputs["root"] / tiny_inputs["index_dirs"]["B0"]
    link = tiny_inputs["root"] / "artifacts/indexes/expand/B0-metadata-link"
    link.symlink_to(source_dir, target_is_directory=True)
    with pytest.raises(ValueError, match="symlink"):
        _build({**tiny_inputs, "index_dirs": {**tiny_inputs["index_dirs"], "B0": link}})

    outside = tiny_inputs["root"].parent / "outside-metadata"
    outside.mkdir()
    with pytest.raises(ValueError, match="ngoài project_root"):
        _build({**tiny_inputs, "index_dirs": {**tiny_inputs["index_dirs"], "B0": outside}})

    baseline = tiny_inputs["root"] / "artifacts/indexes/baseline/B0/metadata"
    with pytest.raises(ValueError, match="baseline"):
        _build({**tiny_inputs, "index_dirs": {**tiny_inputs["index_dirs"], "B0": baseline}})
