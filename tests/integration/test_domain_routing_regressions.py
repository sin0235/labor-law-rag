"""Hồi quy nhãn domain, dependency và consumer B0 bằng fixture expand nhỏ."""

import hashlib

import pytest

from labor_law_rag.chunking.b0_units import B0ArticleError, build_b0_articles
from labor_law_rag.cross_document.adjudication import build_review_queue
from labor_law_rag.cross_document.domain_relations import _decision, review_domain_relations
from labor_law_rag.cross_document.domain_scope import (
    _action_target_domain,
    build_domain_scope,
    build_provision_domain_scope,
    scope_processing_documents,
)
from labor_law_rag.temporal.reconciliation_gate import (
    ReconciliationGateError,
    _verified_domain_scope,
)
from tests.integration.test_adjudication import _write_jsonl
from tests.integration.test_b0_units import _b0_fixture, _write_json, _write_rows
from tests.integration.test_provision_domain_scope import (
    _fresh_sources,
    _json,
    _rows,
    _save,
    _sha,
)


def _source_texts(sources, texts):
    """Đổi nội dung fixture và ràng buộc lại producer receipt."""
    _, _, _, structure, _, legal, _ = sources
    nodes = _rows(structure / "structure_candidates.jsonl")
    for node, text in zip(nodes, texts, strict=True):
        node.update(
            direct_content=text, direct_content_sha256=hashlib.sha256(text.encode()).hexdigest()
        )
    checksum = _write_jsonl(structure / "structure_candidates.jsonl", nodes)
    run = _json(structure / "run.json")
    run["output_sha256"]["structure_candidates.jsonl"] = checksum
    _save(structure / "run.json", run)
    run = _json(legal / "run.json")
    run["input_structure_candidates_sha256"] = checksum
    _save(legal / "run.json", run)


def test_labor_metadata_does_not_override_explicit_commercial_contract(tmp_path):
    sources = _fresh_sources(tmp_path, scenario="core")
    _source_texts(sources, ["Quy định về vốn.", "Giao kết hợp đồng mua bán trái phiếu"])
    early = tmp_path / "early"
    build_provision_domain_scope(*sources[:5], early)
    row = _rows(early / "provision_domain_decisions.jsonl")[1]
    assert row["domain_decision"] == "OUT_OF_SCOPE"
    assert row["labor_domain_eligible"] is False
    assert scope_processing_documents(early)["document:2"]["processing_required"] is False


@pytest.mark.parametrize("number", ["45/2019/QH14", "999/2025/QH15"])
def test_body_reference_retains_dependency_without_metadata_relation(tmp_path, number):
    sources = _fresh_sources(tmp_path, scenario="core")
    _source_texts(
        sources, ["Quy định về vốn.", f"Giao kết hợp đồng lao động theo Luật số {number}."]
    )
    documents = _rows(sources[2] / "documents.jsonl")
    documents[0]["number_normalized"] = "45/2019/QH14"
    checksum = _write_jsonl(sources[2] / "documents.jsonl", documents)
    for directory in (sources[2], sources[3]):
        run = _json(directory / "run.json")
        if directory == sources[2]:
            run["output_sha256"]["documents.jsonl"] = checksum
        else:
            run["input_identity_documents_sha256"] = checksum
        _save(directory / "run.json", run)
    early = tmp_path / "early"
    build_provision_domain_scope(*sources[:5], early)
    candidates = _rows(early / "source_dependency_candidates.jsonl")
    assert len(candidates) == 1
    assert candidates[0]["verification_status"] == "CANDIDATE"
    assert candidates[0]["target_number_raw"] == number
    if number == "45/2019/QH14":
        assert scope_processing_documents(early)["document:1"]["processing_required"] is True
    else:
        assert candidates[0]["target_document_id"] is None


def test_unresolved_reference_in_excluded_topic_does_not_activate_all_documents(tmp_path):
    sources = _fresh_sources(tmp_path)
    _source_texts(
        sources,
        ["Theo Luật số 999/2025/QH15 về vốn doanh nghiệp.", "Điều kiện hưởng lương hưu BHXH."],
    )
    early = tmp_path / "early"
    build_provision_domain_scope(*sources[:5], early)
    assert not any(row["processing_required"] for row in scope_processing_documents(early).values())
    candidate = _rows(early / "source_dependency_candidates.jsonl")[0]
    assert candidate["target_document_id"] is None
    assert candidate["verification_status"] == "CANDIDATE"


@pytest.mark.parametrize("same_article,kept", [(False, 0), (True, 2)])
def test_action_routing_uses_source_article_and_preserves_b0_siblings(tmp_path, same_article, kept):
    sources = _fresh_sources(tmp_path)
    nodes = _rows(sources[3] / "structure_candidates.jsonl")
    root = nodes[0]
    text = "Nguyên tắc giao kết hợp đồng lao động"
    core = root | {
        "node_candidate_id": "core-sibling",
        "node_order": 2,
        "parent_node_candidate_id": root["node_candidate_id"] if same_article else None,
        "node_type": "CLAUSE" if same_article else "ARTICLE",
        "structure_path": ["ARTICLE:1", "CLAUSE:2"] if same_article else ["ARTICLE:2"],
        "heading_text": "Khoản 2" if same_article else "Điều 2",
        "direct_content": text,
        "direct_content_sha256": hashlib.sha256(text.encode()).hexdigest(),
    }
    checksum = _write_jsonl(sources[3] / "structure_candidates.jsonl", [root, core, nodes[1]])
    for directory in (sources[3], sources[5]):
        run = _json(directory / "run.json")
        if directory == sources[3]:
            run["output_sha256"]["structure_candidates.jsonl"] = checksum
        else:
            run["input_structure_candidates_sha256"] = checksum
        _save(directory / "run.json", run)
    early, queue = tmp_path / "early", tmp_path / "queue"
    build_provision_domain_scope(*sources[:5], early)
    run = build_review_queue(
        sources[1], sources[2], sources[5], sources[6], queue, provision_scope_dir=early
    )
    assert len(_rows(queue / "priority_review_queue.jsonl")) == kept
    assert len(_rows(queue / "domain_processing_exclusions.jsonl")) == 2 - kept
    from labor_law_rag.cross_document.adjudication import verify_domain_processing_partition

    verify_domain_processing_partition(queue, run)


def _final_fixture(tmp_path, *, target="outside", successor="Điều kiện hưởng lương hưu"):
    sources = _fresh_sources(tmp_path, scenario="core")
    _source_texts(sources, ["Quy định về vốn.", "Giao kết hợp đồng lao động"])
    early = tmp_path / "early"
    build_provision_domain_scope(*sources[:5], early)
    queue = tmp_path / "queue"
    build_review_queue(
        sources[1], sources[2], sources[5], sources[6], queue, provision_scope_dir=early
    )
    decisions = _rows(early / "provision_domain_decisions.jsonl")
    core = decisions[1]["provision_id"]
    outside = "fixture-sibling"
    provisions = [
        {
            k: r[k]
            for k in (
                "provision_id",
                "document_id",
                "parent_id",
                "path_raw",
                "node_type",
                "source_node_candidate_id",
            )
        }
        for r in decisions
    ]
    provisions.append(
        {
            "provision_id": outside,
            "document_id": "document:2",
            "parent_id": core,
            "node_type": "CLAUSE",
            "path_raw": ["ARTICLE:1", "CLAUSE:2"],
        }
    )
    # Sibling được parse và phân loại độc lập; chưa phải căn cứ C1.
    nodes = _rows(sources[3] / "structure_candidates.jsonl")
    node = nodes[1] | {
        "node_candidate_id": "fixture-sibling-node",
        "parent_node_candidate_id": nodes[1]["node_candidate_id"],
        "node_type": "CLAUSE",
        "structure_path": ["ARTICLE:1", "CLAUSE:2"],
        "direct_content": "Điều kiện hưởng lương hưu",
        "direct_content_sha256": hashlib.sha256("Điều kiện hưởng lương hưu".encode()).hexdigest(),
    }
    from labor_law_rag.parsing.vbpl import _stable_id

    outside = _stable_id("provision", node["node_candidate_id"])
    provisions[-1]["provision_id"] = outside
    provisions[-1]["source_node_candidate_id"] = node["node_candidate_id"]
    _write_jsonl(sources[3] / "structure_candidates.jsonl", [*nodes, node])
    sr = _json(sources[3] / "run.json")
    sr["output_sha256"]["structure_candidates.jsonl"] = _sha(
        sources[3] / "structure_candidates.jsonl"
    )
    _save(sources[3] / "run.json", sr)
    lr = _json(sources[5] / "run.json")
    lr["input_structure_candidates_sha256"] = sr["output_sha256"]["structure_candidates.jsonl"]
    _save(sources[5] / "run.json", lr)
    build_provision_domain_scope(*sources[:5], early)
    build_review_queue(
        sources[1], sources[2], sources[5], sources[6], queue, provision_scope_dir=early
    )
    pid = core if target == "core" else outside
    text = "Giao kết hợp đồng lao động" if target == "core" else "Điều kiện hưởng lương hưu"
    versions = [
        {
            "version_id": vid,
            "provision_id": p,
            "text_normalized": t,
            "content_hash": hashlib.sha256(t.encode()).hexdigest(),
            "verification_status": "VERIFIED_LEGISLATIVE_TRANSITION",
            "normative_transition_eligible": True,
            "artifact_id": "artifact:1",
            "artifact_locator": "$.data",
            "source_element_indexes": [1],
        }
        for vid, p, t in (
            ("core-base", core, "Giao kết hợp đồng lao động"),
            ("old", pid, text),
            ("new", pid, successor),
        )
    ]
    action = {
        "action_id": "fixture-action",
        "transition_candidate_id": "fixture-transition",
        "action_type": "AMEND",
        "creates_version_id": "new",
        "ends_version_id": "old",
        "asserted_by_provision_id": decisions[0]["provision_id"],
        "target_entity_type": "DOCUMENT",
        "target_entity_id": "document:2",
        "verification_status": "VERIFIED_LEGISLATIVE_TRANSITION",
        "normative_transition_eligible": True,
        "normative_graph_eligible": True,
        "effective_date": "2025-01-01",
        "effective_date_bound_state": "KNOWN",
        "artifact_id": "artifact:1",
        "artifact_locator": "$.data",
        "source_span_start": 0,
        "source_span_end": 1,
    }
    reconstruction, promotion = tmp_path / "reconstruction", tmp_path / "promotion"
    for directory, payload in (
        (
            reconstruction,
            {
                "provision_identities.jsonl": provisions,
                "provision_versions.jsonl": versions[:2],
                "legislative_actions.jsonl": [],
            },
        ),
        (
            promotion,
            {
                "normative_legislative_actions.jsonl": [action],
                "normative_provision_versions.jsonl": versions,
                "normative_effectivity_intervals.jsonl": [
                    {"version_id": r["version_id"], "normative_transition_eligible": True}
                    for r in versions
                ],
                "transition_promotion_decisions.jsonl": [],
            },
        ),
    ):
        directory.mkdir()
        outputs = {name: _write_jsonl(directory / name, rows) for name, rows in payload.items()}
        _save(
            directory / "run.json",
            {
                "status": "SUCCEEDED",
                "snapshot_cutoff": _json(sources[1])["snapshot_cutoff"],
                "catalog_sha256": _sha(sources[1]),
                "scope_config_sha256": _sha(sources[0]),
                "output_sha256": outputs,
            },
        )
    receipt = _json(reconstruction / "run.json")
    receipt["inputs"] = {
        "identity_documents": _sha(sources[2] / "documents.jsonl"),
        "relations": _sha(sources[4] / "document_relation_candidates.jsonl"),
    }
    _save(reconstruction / "run.json", receipt)
    promoted = _json(promotion / "run.json")
    promoted["inputs"] = {
        "reconstruction_" + name: receipt["output_sha256"][name]
        for name in (
            "provision_identities.jsonl",
            "provision_versions.jsonl",
            "legislative_actions.jsonl",
        )
    }
    _save(promotion / "run.json", promoted)
    return sources, queue, reconstruction, promotion, core


def test_final_scope_retains_b0_sibling_actions_without_c1_boundary(tmp_path):
    sources, queue, reconstruction, promotion, _ = _final_fixture(tmp_path)
    final = tmp_path / "final"
    build_domain_scope(sources[0], sources[1], sources[2], queue, reconstruction, promotion, final)
    assert _rows(final / "domain_normative_legislative_actions.jsonl") == []
    actions = _rows(final / "b0_legislative_actions.jsonl")
    assert [r["action_id"] for r in actions] == ["fixture-action"]
    assert actions[0]["labor_domain_eligible"] is False
    assert actions[0]["b0_content_required"] is True
    assert {r["version_id"] for r in _rows(final / "b0_provision_versions.jsonl")} >= {"old", "new"}


def test_action_keeps_core_predecessor_when_successor_leaves_domain():
    versions = {
        "old": {"text_normalized": "Giao kết hợp đồng lao động"},
        "new": {"text_normalized": "Điều kiện hưởng lương hưu"},
    }
    assert (
        _action_target_domain({"creates_version_id": "new", "ends_version_id": "old"}, versions)
        == "HDLD_LIFECYCLE"
    )


def test_unknown_action_on_core_identity_enters_boundary_verification(tmp_path):
    sources, queue, reconstruction, promotion, _ = _final_fixture(
        tmp_path, target="core", successor="Nội dung cần đối chiếu"
    )
    versions = _rows(promotion / "normative_provision_versions.jsonl")
    for row in versions:
        # Bất định phải đến từ trạng thái nguồn, không phải việc thiếu từ khóa.
        row["verification_status"] = "UNKNOWN"
        if row["version_id"] == "old":
            row["text_normalized"] = "Nội dung cần đối chiếu"
            row["content_hash"] = hashlib.sha256(row["text_normalized"].encode()).hexdigest()
    _write_jsonl(promotion / "normative_provision_versions.jsonl", versions)
    run = _json(promotion / "run.json")
    run["output_sha256"]["normative_provision_versions.jsonl"] = _sha(
        promotion / "normative_provision_versions.jsonl"
    )
    _save(promotion / "run.json", run)
    final = tmp_path / "final"
    build_domain_scope(sources[0], sources[1], sources[2], queue, reconstruction, promotion, final)
    row = _rows(final / "promoted_transition_domain_decisions.jsonl")[0]
    assert row["domain_decision"] == "DEFERRED_BOUNDARY_PENDING_VERIFIED_RELATION"
    assert row["labor_domain_eligible"] is False
    relations = tmp_path / "domain_relations"
    review_domain_relations(
        sources[1], sources[2], sources[4], reconstruction, promotion, final, relations
    )
    assert [
        r["action_id"] for r in _rows(relations / "deferred_transition_relation_decisions.jsonl")
    ] == ["fixture-action"]


@pytest.mark.parametrize("case_type", ["DOMAIN_SCOPE", "DOMAIN_TRANSITION"])
def test_resolution_recomputes_exports_and_passes_domain_gate(tmp_path, case_type):
    sources, queue, reconstruction, promotion, core = _final_fixture(
        tmp_path, target="core", successor="Giao kết hợp đồng lao động"
    )
    resolution_dir = tmp_path / "resolution"
    resolution_dir.mkdir()
    resolution = resolution_dir / "review_resolution.jsonl"
    decision = (
        "OUT_OF_SCOPE" if case_type == "DOMAIN_SCOPE" else "OUT_OF_SCOPE_TARGET_PROVISION_REVIEWED"
    )
    case_id = core if case_type == "DOMAIN_SCOPE" else "fixture-action"
    digest = _write_jsonl(
        resolution,
        [
            {
                "review_case_id": f"{case_type}:{case_id}",
                "case_type": case_type,
                "case_checksum": "b" * 64,
                "final_decision": decision,
                "decision_basis": "Fixture quyết định ngoài phạm vi.",
                "decided_at": "2026-09-25T10:00:00+00:00",
                "reviewers": ["Trần Phúc Toàn"],
                "requires_upstream_validation": True,
            }
        ],
    )
    _save(
        resolution_dir / "run.json",
        {
            "status": "SUCCEEDED",
            "snapshot_cutoff": _json(sources[1])["snapshot_cutoff"],
            "catalog_sha256": _sha(sources[1]),
            "counts": {"pending_cases": 0, "unresolved_disagreements": 0, "expansion_required": 0},
            "output_sha256": {resolution.name: digest},
        },
    )
    final = tmp_path / "final"
    run = build_domain_scope(
        sources[0],
        sources[1],
        sources[2],
        queue,
        reconstruction,
        promotion,
        final,
        review_resolution_path=resolution,
    )
    assert _rows(final / "domain_normative_legislative_actions.jsonl") == []
    if case_type == "DOMAIN_SCOPE":
        assert _rows(final / "domain_normative_provision_versions.jsonl") == []
        assert _rows(final / "domain_documents.jsonl") == []
    else:
        assert not {"old", "new"}.intersection(
            r["version_id"] for r in _rows(final / "domain_normative_provision_versions.jsonl")
        )
    _verified_domain_scope(final, _sha(sources[1]), run["inputs"])
    ledger_name = (
        "provision_domain_decisions.jsonl"
        if case_type == "DOMAIN_SCOPE"
        else "promoted_transition_domain_decisions.jsonl"
    )
    ledger = _rows(final / ledger_name)
    next(row for row in ledger if row.get("case_type") == case_type)["case_checksum"] = "c" * 64
    run["output_sha256"][ledger_name] = _write_jsonl(final / ledger_name, ledger)
    _save(final / "run.json", run)
    with pytest.raises(ReconciliationGateError, match="resolution marker"):
        _verified_domain_scope(final, _sha(sources[1]), run["inputs"])


def test_unresolved_endpoint_remains_pending_even_with_non_labor_title():
    assert _decision(
        {
            "endpoint_resolution_status": "UNRESOLVED_EXTERNAL_ALIAS",
            "target_title_raw": "Luật Doanh nghiệp",
            "relation_type_raw": 3,
        },
        [{"context_relation_type": "LEGAL_BASIS"}],
        [],
    ) == ("NEEDS_ENDPOINT", False, None)


def _retained_b0_fixture(tmp_path):
    inputs, output = _b0_fixture(tmp_path)
    scope, boundary, logical = inputs[4:]
    action = _rows(scope / "domain_normative_legislative_actions.jsonl")[0]
    action.update(labor_domain_eligible=False, b0_content_required=True)
    versions_by_id = {
        row["version_id"]: row
        for row in _rows(inputs[3] / "provision_versions.jsonl")
        + _rows(boundary / "domain_temporal_provision_versions.jsonl")
    }
    versions = [versions_by_id[action[key]] for key in ("creates_version_id", "ends_version_id")]
    outputs = {
        "domain_normative_legislative_actions.jsonl": _write_rows(
            scope / "domain_normative_legislative_actions.jsonl", []
        ),
        "b0_legislative_actions.jsonl": _write_rows(
            scope / "b0_legislative_actions.jsonl", [action]
        ),
        "b0_provision_versions.jsonl": _write_rows(scope / "b0_provision_versions.jsonl", versions),
    }
    scope_run = _json(scope / "run.json")
    scope_run["output_sha256"].update(outputs)
    _write_json(scope / "run.json", scope_run)
    boundary_run = _json(boundary / "run.json")
    boundary_run["inputs"]["domain_scope_normative_actions.jsonl"] = outputs[
        "domain_normative_legislative_actions.jsonl"
    ]
    _write_json(boundary / "run.json", boundary_run)
    logical_run = _json(logical / "run.json")
    logical_run["inputs"]["domain_scope_actions.jsonl"] = outputs[
        "domain_normative_legislative_actions.jsonl"
    ]
    logical_run["output_sha256"]["logical_retrieval_units.jsonl"] = _write_rows(
        logical / "logical_retrieval_units.jsonl",
        [
            r
            for r in _rows(logical / "logical_retrieval_units.jsonl")
            if r["source_entity_id"] == "clause-v2"
        ],
    )
    _write_json(logical / "run.json", logical_run)
    return inputs, output, outputs


def test_b0_consumes_sibling_retention_without_domain_action(tmp_path):
    inputs, output, outputs = _retained_b0_fixture(tmp_path)
    run = build_b0_articles(*inputs, output)
    assert run["status"] == "SUCCEEDED"
    assert {r["text_raw"] for r in _rows(output / "b0_article_versions.jsonl")} == {
        "Điều 1. Nội dung. 1. Cũ. 2. Giữ lại.",
        "Điều 1. Nội dung. 1. Mới. 2. Giữ lại.",
    }
    assert run["inputs"]["b0_scope_actions.jsonl"] == outputs["b0_legislative_actions.jsonl"]


@pytest.mark.parametrize("number", ["45/2019/QH14", "999/2025/QH15"])
def test_body_dependency_reaches_relation_queue_without_becoming_normative(tmp_path, number):
    sources, queue, reconstruction, promotion, _ = _final_fixture(tmp_path)
    documents = _rows(sources[2] / "documents.jsonl")
    documents[0]["number_normalized"] = "45/2019/QH14"
    checksum = _write_jsonl(sources[2] / "documents.jsonl", documents)
    identity_run = _json(sources[2] / "run.json")
    identity_run["output_sha256"]["documents.jsonl"] = checksum
    _save(sources[2] / "run.json", identity_run)
    structure_run = _json(sources[3] / "run.json")
    structure_run["input_identity_documents_sha256"] = checksum
    _save(sources[3] / "run.json", structure_run)
    _source_texts(
        sources,
        [
            "Quy định về vốn.",
            f"Giao kết hợp đồng lao động theo Luật số {number}.",
            "Điều kiện hưởng lương hưu",
        ],
    )
    early = tmp_path / "early"
    build_provision_domain_scope(*sources[:5], early)
    build_review_queue(
        sources[1], sources[2], sources[5], sources[6], queue, provision_scope_dir=early
    )
    final = tmp_path / "final"
    scope_run = build_domain_scope(
        sources[0], sources[1], sources[2], queue, reconstruction, promotion, final
    )
    receipt = _json(reconstruction / "run.json")
    receipt["inputs"]["identity_documents"] = checksum
    _save(reconstruction / "run.json", receipt)
    _verified_domain_scope(final, _sha(sources[1]), scope_run["inputs"])
    relations = tmp_path / "domain_relations"
    run = review_domain_relations(
        sources[1], sources[2], sources[4], reconstruction, promotion, final, relations
    )
    pending = _rows(relations / "priority_relation_review_queue.jsonl")
    assert len(pending) == 1
    assert pending[0]["relation_review_decision"] == (
        "NEEDS_ACTION_OR_TYPE_SOURCE" if number == "45/2019/QH14" else "NEEDS_ENDPOINT"
    )
    assert pending[0]["normative_graph_eligible"] is False
    assert _rows(relations / "source_verified_domain_relations.jsonl") == []
    assert run["inputs"]["source_dependency_candidates.jsonl"] == _sha(
        final / "source_dependency_candidates.jsonl"
    )
    (final / "source_dependency_candidates.jsonl").write_text("", encoding="utf-8")
    with pytest.raises(ValueError, match="unverified input"):
        review_domain_relations(
            sources[1], sources[2], sources[4], reconstruction, promotion, final, relations
        )


@pytest.mark.parametrize("name", ["b0_legislative_actions.jsonl", "b0_provision_versions.jsonl"])
def test_b0_requires_schema3_outputs_and_checksums(tmp_path, name):
    inputs, output, _ = _retained_b0_fixture(tmp_path)
    scope = inputs[4]
    run = _json(scope / "run.json")
    run["schema_version"] = 3
    _save(scope / "run.json", run)
    (scope / name).write_text("", encoding="utf-8")
    with pytest.raises(ValueError, match="unverified input"):
        build_b0_articles(*inputs, output)
    del run["output_sha256"][name]
    _save(scope / "run.json", run)
    with pytest.raises(ValueError, match="unverified input"):
        build_b0_articles(*inputs, output)


def test_b0_rejects_unverified_retention_flag(tmp_path):
    inputs, output, _ = _retained_b0_fixture(tmp_path)
    scope = inputs[4]
    actions = _rows(scope / "b0_legislative_actions.jsonl")
    actions[0]["verification_status"] = "CANDIDATE"
    run = _json(scope / "run.json")
    run["output_sha256"]["b0_legislative_actions.jsonl"] = _write_jsonl(
        scope / "b0_legislative_actions.jsonl", actions
    )
    _save(scope / "run.json", run)
    with pytest.raises(B0ArticleError, match="chưa được xác minh"):
        build_b0_articles(*inputs, output)


def test_domain_gate_requires_closed_b0_endpoints(tmp_path):
    sources, queue, reconstruction, promotion, _ = _final_fixture(tmp_path)
    final = tmp_path / "final"
    run = build_domain_scope(
        sources[0], sources[1], sources[2], queue, reconstruction, promotion, final
    )
    _verified_domain_scope(final, _sha(sources[1]), run["inputs"])
    run["output_sha256"]["b0_provision_versions.jsonl"] = _write_jsonl(
        final / "b0_provision_versions.jsonl", []
    )
    run["counts"]["b0_provision_versions"] = 0
    _save(final / "run.json", run)
    with pytest.raises(ReconciliationGateError, match="endpoints.*closed"):
        _verified_domain_scope(final, _sha(sources[1]), run["inputs"])


def test_b0_requires_closed_scope_endpoints(tmp_path):
    inputs, output, _ = _retained_b0_fixture(tmp_path)
    scope = inputs[4]
    run = _json(scope / "run.json")
    run["output_sha256"]["b0_provision_versions.jsonl"] = _write_jsonl(
        scope / "b0_provision_versions.jsonl", []
    )
    _save(scope / "run.json", run)
    with pytest.raises(B0ArticleError, match="endpoint"):
        build_b0_articles(*inputs, output)


def test_b0_merges_boundary_policy_without_hiding_action_conflict(tmp_path):
    from labor_law_rag.chunking.b0_units import _load_actions

    scope, boundary = tmp_path / "b0_legislative_actions.jsonl", tmp_path / "boundary_actions.jsonl"
    action = {
        "action_id": "action",
        "creates_version_id": "new",
        "ends_version_id": "old",
        "verification_status": "VERIFIED_LEGISLATIVE_TRANSITION",
        "normative_transition_eligible": True,
        "artifact_id": "source",
        "b0_content_required": True,
        "labor_domain_eligible": False,
        "domain_decision": "DEFERRED_BOUNDARY_PENDING_VERIFIED_RELATION",
    }
    _write_jsonl(scope, [action])
    boundary_action = action | {
        "labor_domain_eligible": True,
        "domain_decision": "IN_SCOPE_VERIFIED_RELATION_PATH",
        "verified_relation_id": "relation",
    }
    _write_jsonl(boundary, [boundary_action])
    actions, conflicts = _load_actions((scope, boundary))
    assert len(actions) == 1
    assert conflicts == set()
    _write_jsonl(boundary, [boundary_action | {"artifact_id": "different-source"}])
    assert _load_actions((scope, boundary)) == ([], {"action"})
