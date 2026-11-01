"""Kiểm chứng domain sớm bằng fixture nguồn mới, không dùng corpus đã archive."""

import hashlib
import json
from pathlib import Path

import pytest

from labor_law_rag.cross_document import domain_scope as scope_module
from labor_law_rag.cross_document.adjudication import (
    AdjudicationError,
    build_review_queue,
    review_queue,
    verify_domain_processing_partition,
)
from labor_law_rag.cross_document.domain_scope import (
    build_domain_scope,
    build_provision_domain_scope,
    load_provision_domain_scope,
    provision_scope_main,
)
from labor_law_rag.temporal.reconciliation_gate import (
    ReconciliationGateError,
    _adjudication_counts,
)
from tests.integration.test_adjudication import _fixture, _write_jsonl


def _json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def _rows(path):
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def _save(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")


def _sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _fresh_sources(tmp_path, *, scenario="outside"):
    catalog, identity, legal, targets = _fixture(tmp_path)
    structure = tmp_path / "source-structure"
    relations = tmp_path / "relations"
    relations.mkdir()
    scope = tmp_path / "scope.json"
    _save(scope, {"schema_version": 2, "timezone": "Asia/Ho_Chi_Minh", "document_registry": []})
    value = _json(catalog)
    value["catalog_lineage"]["scope_config_sha256"] = _sha(scope)
    if scenario == "catalog_relation":
        value["artifacts"][1]["selection_reason"] = "relation_candidate"
    _save(catalog, value)
    documents = _rows(identity / "documents.jsonl")
    for document in documents:
        document["title"] = "Luật Doanh nghiệp"
        document.update(
            artifact_id="artifact:1",
            artifact_locator="$.data",
            content_sha256=hashlib.sha256("Bãi bỏ văn bản số 2.".encode()).hexdigest(),
        )
    if scenario == "unknown":
        documents[0]["title"] = "Tài liệu nguồn"
    if scenario in {"core", "boundary", "catalog_relation"}:
        documents[1]["title"] = "Bộ luật Lao động số 45/2019/QH14"
    if scenario == "conflict":
        documents[0]["identity_status"] = "CONFLICT"
    document_hash = _write_jsonl(identity / "documents.jsonl", documents)
    alias_hash = _write_jsonl(
        identity / "external_aliases.jsonl",
        [
            {"document_id": row["document_id"], "external_id": row["external_id"]}
            for row in documents
        ],
    )
    actions = _rows(legal / "legislative_action_candidates.jsonl")
    actions[0]["asserting_heading_text"] = "Bãi bỏ Nghị định số 2/2026/NĐ-CP"
    _write_jsonl(legal / "legislative_action_candidates.jsonl", actions)
    effectivity = _rows(legal / "effectivity_candidates.jsonl")
    if scenario == "addition":
        actions[0]["action_type"] = "ADD"
        _write_jsonl(legal / "legislative_action_candidates.jsonl", actions)
    if scenario == "unresolved":
        rows = _rows(targets / "action_target_candidates.jsonl")
        rows[0]["candidate_document_ids"] = []
        rows[0]["target_resolution_status"] = "UNRESOLVED"
        _write_jsonl(targets / "action_target_candidates.jsonl", rows)
    nodes = _rows(structure / "structure_candidates.jsonl")
    candidates = {item["asserting_node_candidate_id"]: item for item in actions + effectivity}
    for index, node in enumerate(nodes, 1):
        candidate = candidates[node["node_candidate_id"]]
        node.update(
            document_id=candidate["asserting_document_id"],
            parent_node_candidate_id=None,
            node_type="ARTICLE",
            label_raw="1",
            heading_text="Điều 1",
            node_order=index,
            structure_path=["ARTICLE:1"],
            source_content_sha256=node["direct_content_sha256"],
            direct_content_element_indexes=[index],
            source_element_indexes=[index],
            verification_status="CANDIDATE",
        )
    _write_jsonl(structure / "structure_candidates.jsonl", nodes)
    manifest_path = structure / "manifest.json"
    manifest = _json(manifest_path)
    manifest["snapshot_cutoff"] = value["snapshot_cutoff"]
    manifest["active_catalog_sha256"] = _sha(catalog)
    manifest["catalog_sha256"] = _sha(catalog)
    for artifact in manifest["artifacts"]:
        artifact.update(
            source_url="https://vbpl.example.test/fixture", media_type="application/json"
        )
    _save(manifest_path, manifest)
    relation_rows = []
    if scenario == "boundary":
        relation_rows = [{"source_document_id": "document:1", "target_document_id": "document:2"}]
    _write_jsonl(relations / "document_relation_candidates.jsonl", relation_rows)
    _write_jsonl(identity / "identity_conflicts.jsonl", [])
    _write_jsonl(
        structure / "document_parse_status.jsonl",
        [{"document_id": doc["document_id"], "parse_status": "PARSED"} for doc in documents],
    )
    for directory, counts in (
        (identity, {"identity_conflicts": 0}),
        (structure, {"documents_without_structure": 0, "documents_without_embedded_fulltext": 0}),
        (relations, {"unresolved_target": 0}),
        (legal, {"action_candidates": {actions[0]["action_type"]: 1}, "effectivity_candidates": 1}),
        (targets, {"action_candidates": 1}),
    ):
        run = _json(directory / "run.json") if (directory / "run.json").exists() else {}
        run.update(
            status="SUCCEEDED",
            catalog_sha256=_sha(catalog),
            scope_config_sha256=_sha(scope),
            snapshot_cutoff=value["snapshot_cutoff"],
            counts=counts,
            output_sha256={path.name: _sha(path) for path in directory.glob("*.jsonl")},
        )
        if directory == structure:
            run["input_identity_documents_sha256"] = document_hash
        if directory == relations:
            run["input_external_aliases_sha256"] = alias_hash
        if directory == structure:
            run["manifest_sha256"] = _sha(manifest_path)
        if directory == legal:
            run["input_structure_candidates_sha256"] = _sha(
                structure / "structure_candidates.jsonl"
            )
        if directory == targets:
            run["input_action_candidates_sha256"] = _sha(
                legal / "legislative_action_candidates.jsonl"
            )
        _save(directory / "run.json", run)
    if scenario != "unresolved":
        from labor_law_rag.cross_document.action_targets import resolve_action_targets

        resolve_action_targets(catalog, legal, identity, targets)
    return scope, catalog, identity, structure, relations, legal, targets


def _build(tmp_path, scenario="outside"):
    sources = _fresh_sources(tmp_path, scenario=scenario)
    scope, catalog, identity, structure, relations, legal, targets = sources
    early = tmp_path / "provision_scope"
    build_provision_domain_scope(scope, catalog, identity, structure, relations, early)
    queue = tmp_path / "adjudication"
    run = build_review_queue(catalog, identity, legal, targets, queue, provision_scope_dir=early)
    return sources, early, queue, run


@pytest.mark.parametrize(
    "scenario,kept,excluded",
    [
        ("outside", 0, 2),
        ("unknown", 2, 0),
        ("core", 2, 0),
        ("boundary", 2, 0),
        ("unresolved", 1, 1),
        ("addition", 2, 0),
        ("conflict", 2, 0),
        ("catalog_relation", 2, 0),
    ],
)
def test_early_scope_filters_only_proven_unneeded_candidates(tmp_path, scenario, kept, excluded):
    sources, early, queue, run = _build(tmp_path, scenario)
    assert len(_rows(queue / "priority_review_queue.jsonl")) == kept
    assert len(_rows(queue / "domain_processing_exclusions.jsonl")) == excluded
    assert sum(run["counts"]["domain_input_subjects"].values()) == kept + excluded == 2
    verify_domain_processing_partition(queue, run)
    review_queue(queue / "priority_review_queue.jsonl", tmp_path / "decisions", "Trần Phúc Toàn")
    load_provision_domain_scope(early, _sha(sources[1]))
    if scenario == "boundary":
        decisions = _rows(early / "provision_domain_decisions.jsonl")
        assert decisions[0]["domain_decision"] == "OUT_OF_SCOPE"
        assert not decisions[0]["labor_domain_eligible"]
        assert all(row["domain_decision"] != "BOUNDARY" for row in decisions)


def test_early_scope_cli_and_deterministic_rebuild_without_temporal_inputs(tmp_path):
    scope, catalog, identity, structure, relations, _, _ = _fresh_sources(tmp_path)
    first, second = tmp_path / "first", tmp_path / "second"
    run = build_provision_domain_scope(scope, catalog, identity, structure, relations, first)
    assert (
        provision_scope_main(
            [str(path) for path in (scope, catalog, identity, structure, relations, second)]
        )
        == 0
    )
    assert run["output_sha256"] == _json(second / "run.json")["output_sha256"]
    assert not (tmp_path / "reconstruction").exists()
    assert not (tmp_path / "promotion").exists()


@pytest.mark.parametrize("changed_classifier", [False, True])
def test_locked_scope_accepts_only_consumer_changes_from_verified_producer(
    tmp_path, changed_classifier
):
    scope, catalog, identity, structure, relations, _, _ = _fresh_sources(tmp_path)
    early = tmp_path / "early"
    run = build_provision_domain_scope(scope, catalog, identity, structure, relations, early)
    producer = tmp_path / "producer.py"
    source = Path(scope_module.__file__).read_text()
    source = source.replace(
        '"""Dựng quyết định domain theo provision, không dùng whole-document anchor."""',
        '"""Consumer cũ."""',
    )
    if changed_classifier:
        source = source.replace('"HDLD_LIFECYCLE"', '"CHANGED_CLUSTER"')
    producer.write_text(source)
    run["code_sha256"] = _sha(producer)
    _save(early / "run.json", run)
    with pytest.raises(ValueError, match="code/stage mismatch"):
        load_provision_domain_scope(early, _sha(catalog))
    if changed_classifier:
        with pytest.raises(ValueError, match="producer classifier mismatch"):
            load_provision_domain_scope(early, _sha(catalog), producer_code_path=producer)
    else:
        loaded = load_provision_domain_scope(early, _sha(catalog), producer_code_path=producer)
        assert loaded == run
        producer.write_text(source + "\n# Changed bytes\n")
        with pytest.raises(ValueError, match="producer code checksum mismatch"):
            load_provision_domain_scope(early, _sha(catalog), producer_code_path=producer)


@pytest.mark.parametrize("mutation", ["missing", "required", "unknown_id"])
def test_gate_rejects_rehashed_exclusion_partition(tmp_path, mutation):
    _, _, queue, run = _build(tmp_path, "core" if mutation == "required" else "outside")
    ledger = queue / "domain_processing_exclusions.jsonl"
    rows = _rows(ledger)
    if mutation == "missing":
        rows.pop()
    elif mutation == "required":
        kept = _rows(queue / "priority_review_queue.jsonl")
        rows.append(kept.pop(0) | {"exclusion_reason": "OUT_OF_SCOPE_NO_REQUIRED_DEPENDENCY"})
        run["output_sha256"]["priority_review_queue.jsonl"] = _write_jsonl(
            queue / "priority_review_queue.jsonl", kept
        )
    else:
        rows[0]["review_item_id"] = "invented"
    run["output_sha256"][ledger.name] = _write_jsonl(ledger, rows)
    _save(queue / "run.json", run)
    with pytest.raises(AdjudicationError, match="domain partition"):
        verify_domain_processing_partition(queue, run)


def test_early_scope_rejects_changed_source_and_duplicate_node(tmp_path):
    sources, early, _, _ = _build(tmp_path)
    structure = sources[3]
    nodes = _rows(structure / "structure_candidates.jsonl")
    nodes.append(nodes[0])
    _write_jsonl(structure / "structure_candidates.jsonl", nodes)
    with pytest.raises(ValueError, match="checksum"):
        load_provision_domain_scope(early, _sha(sources[1]))
    run = _json(structure / "run.json")
    run["output_sha256"]["structure_candidates.jsonl"] = _sha(
        structure / "structure_candidates.jsonl"
    )
    _save(structure / "run.json", run)
    with pytest.raises(ValueError, match="duplicate"):
        build_provision_domain_scope(*sources[:5], tmp_path / "duplicate")


def test_early_scope_does_not_label_sibling_from_composed_parent(tmp_path):
    scope, catalog, identity, structure, relations, _, _ = _fresh_sources(tmp_path)
    nodes = _rows(structure / "structure_candidates.jsonl")
    parent = nodes[0] | {"direct_content": "", "direct_content_sha256": None}
    children = []
    for index, text in enumerate(("Giao kết hợp đồng lao động", "Điều kiện hưởng lương hưu"), 1):
        children.append(
            parent
            | {
                "node_candidate_id": f"child:{index}",
                "node_type": "CLAUSE",
                "node_order": index + 1,
                "parent_node_candidate_id": parent["node_candidate_id"],
                "structure_path": ["ARTICLE:1", f"CLAUSE:{index}"],
                "direct_content": text,
                "direct_content_sha256": hashlib.sha256(text.encode()).hexdigest(),
            }
        )
    nodes = [parent, *children, nodes[1]]
    checksum = _write_jsonl(structure / "structure_candidates.jsonl", nodes)
    run = _json(structure / "run.json")
    run["output_sha256"]["structure_candidates.jsonl"] = checksum
    _save(structure / "run.json", run)
    early = tmp_path / "early"
    build_provision_domain_scope(scope, catalog, identity, structure, relations, early)
    rows = _rows(early / "provision_domain_decisions.jsonl")
    assert rows[1]["domain_decision"] == "HDLD_LIFECYCLE"
    assert rows[2]["domain_decision"] == "OUT_OF_SCOPE"
    assert rows[0]["domain_decision"] == "OUT_OF_SCOPE"


@pytest.mark.parametrize("scenario", ["outside", "core"])
def test_filtered_adjudication_gate_and_source_reconstruction_smoke(tmp_path, scenario):
    from labor_law_rag.chunking.logical_units import build_logical_units
    from labor_law_rag.cross_document.domain_relations import review_domain_relations
    from labor_law_rag.cross_document.provision_targets import resolve_provision_targets
    from labor_law_rag.temporal.domain_boundary import materialize_domain_boundary
    from labor_law_rag.temporal.promotion import promote_transitions
    from labor_law_rag.temporal.reconstruct import reconstruct
    from labor_law_rag.temporal.relation_intervals import build_relation_intervals
    from labor_law_rag.temporal.transitions import build_transition_candidates

    sources, early, queue, _ = _build(tmp_path, scenario)
    scope, catalog, identity, structure, relations, legal, targets = sources
    review_queue(queue / "priority_review_queue.jsonl", queue, "Trần Phúc Toàn")
    upstream = {
        key: _sha(path)
        for key, path in {
            "identity_documents": identity / "documents.jsonl",
            "structure_candidates": structure / "structure_candidates.jsonl",
            "relations": relations / "document_relation_candidates.jsonl",
            "actions": legal / "legislative_action_candidates.jsonl",
            "effectivity": legal / "effectivity_candidates.jsonl",
            "action_targets": targets / "action_target_candidates.jsonl",
        }.items()
    }
    counts, hashes = _adjudication_counts(queue, _sha(catalog), upstream)
    if scenario == "outside":
        assert counts["decisions"] == {}
    assert sum(counts["domain_excluded_subjects"].values()) == (2 if scenario == "outside" else 0)
    assert hashes["provision_scope_run_sha256"] == _sha(early / "run.json")
    reconstruction = tmp_path / "reconstruction"
    receipt = reconstruct(
        catalog, identity, structure, relations, legal, targets, queue, reconstruction
    )
    assert receipt["counts"]["provision_identities"] == 2
    if scenario == "outside":
        assert _rows(reconstruction / "legislative_actions.jsonl") == []
    assert all(
        row["snapshot_eligibility"] == "UNKNOWN"
        for row in _rows(reconstruction / "effectivity_intervals.jsonl")
    )
    provision_targets = tmp_path / "provision_targets"
    resolve_provision_targets(
        catalog, identity, structure, relations, legal, targets, queue, provision_targets
    )
    transitions = tmp_path / "transitions"
    build_transition_candidates(
        catalog,
        identity,
        structure,
        relations,
        legal,
        targets,
        queue,
        reconstruction,
        provision_targets,
        transitions,
    )
    promotion = tmp_path / "promotion"
    promote_transitions(queue, reconstruction, transitions, promotion)
    final = tmp_path / "domain_scope"
    build_domain_scope(scope, catalog, identity, queue, reconstruction, promotion, final)
    assert _rows(final / "provision_domain_decisions.jsonl") == _rows(
        early / "provision_domain_decisions.jsonl"
    )
    assert _rows(final / "domain_normative_legislative_actions.jsonl") == []
    domain_relations = tmp_path / "domain_relations"
    review_domain_relations(
        catalog, identity, relations, reconstruction, promotion, final, domain_relations
    )
    boundary = tmp_path / "domain_boundary"
    materialize_domain_boundary(
        catalog, identity, reconstruction, promotion, final, domain_relations, boundary
    )
    relation_intervals = tmp_path / "relation_intervals"
    build_relation_intervals(
        catalog, domain_relations, reconstruction, promotion, final, boundary, relation_intervals
    )
    logical = tmp_path / "logical_units"
    build_logical_units(
        catalog,
        structure / "manifest.json",
        identity,
        reconstruction,
        final,
        boundary,
        relation_intervals,
        logical,
        structure_dir=structure,
    )
    units = _rows(logical / "logical_retrieval_units.jsonl")
    # Metadata xác định chủ đề để giữ nội dung; snapshot eligibility vẫn UNKNOWN.
    assert len(units) == (1 if scenario == "core" else 0)
    assert all(row["normative_retrieval_eligible"] is False for row in units)
    upstream["relations"] = "a" * 64
    with pytest.raises(ReconciliationGateError, match="current gate sources"):
        _adjudication_counts(queue, _sha(catalog), upstream)
