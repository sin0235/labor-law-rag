"""Kiểm tra consumer giữ nhãn nguồn, endpoint cũ và biên temporal đã khóa."""

import hashlib
import json

import pytest

from labor_law_rag.cross_document import domain_relations, domain_scope
from labor_law_rag.temporal import processing_scope
from labor_law_rag.temporal.promotion import _index_action_endpoints, _require_inputs


def _write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value), encoding="utf-8")
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _stage(path, rows, inputs=None):
    path.mkdir()
    hashes = {}
    for name, values in rows.items():
        file = path / name
        file.write_text("".join(json.dumps(row) + "\n" for row in values), encoding="utf-8")
        hashes[name] = hashlib.sha256(file.read_bytes()).hexdigest()
    _write(
        path / "run.json",
        {
            "status": "SUCCEEDED",
            "catalog_sha256": "catalog",
            "scope_config_sha256": "a" * 64,
            "inputs": inputs or {},
            "output_sha256": hashes,
        },
    )
    return hashes


@pytest.fixture
def scoped_consumer(tmp_path, monkeypatch):
    dirs = {
        name: tmp_path / name
        for name in [
            "identity",
            "queue",
            "reconstruction",
            "promotion",
            "early",
            "processing",
            "out",
        ]
    }
    documents = [{"document_id": name, "is_canonical": True} for name in ["core", "outside"]]
    identity_hashes = _stage(dirs["identity"], {"documents.jsonl": documents})
    provisions = [
        {
            "provision_id": "p",
            "document_id": "core",
            "source_node_candidate_id": "n",
            "path_raw": ["ARTICLE:1"],
            "parent_id": None,
        },
        {
            "provision_id": "s",
            "document_id": "outside",
            "source_node_candidate_id": "ns",
            "path_raw": ["ARTICLE:2"],
            "parent_id": None,
            "temporal_evidence_role": "ACTION_SOURCE_CONTEXT",
        },
    ]
    early_rows = [
        row
        | {
            "domain_decision": "HDLD_LIFECYCLE" if row["provision_id"] == "p" else "OUT_OF_SCOPE",
            "domain_context": "",
            "labor_domain_eligible": row["provision_id"] == "p",
        }
        for row in provisions
    ]
    early_rows.append(
        {
            "provision_id": "excluded",
            "source_node_candidate_id": "excluded-node",
            "domain_decision": "OUT_OF_SCOPE",
            "labor_domain_eligible": False,
        }
    )
    _stage(
        dirs["early"],
        {"provision_domain_decisions.jsonl": early_rows, "source_dependency_candidates.jsonl": []},
    )
    early_sha = hashlib.sha256((dirs["early"] / "run.json").read_bytes()).hexdigest()
    binding_sha = _write(dirs["processing"] / "run.json", {})
    _stage(
        dirs["queue"],
        {"priority_review_queue.jsonl": []},
        {"provision_scope_run_sha256": early_sha},
    )
    version = {
        "version_id": "old",
        "provision_id": "p",
        "text_normalized": "Thi hành",
        "version_kind": "SOURCE_SNAPSHOT_CANDIDATE",
    }
    rec_hashes = _stage(
        dirs["reconstruction"],
        {
            "provision_identities.jsonl": provisions,
            "provision_versions.jsonl": [version],
            "legislative_actions.jsonl": [],
        },
        {"temporal_processing_scope": {"path": str(dirs["processing"]), "sha256": binding_sha}},
    )
    action = {
        "action_id": "repeal",
        "asserted_by_provision_id": "s",
        "action_type": "REPEAL",
        "target_entity_type": "DOCUMENT",
        "target_entity_id": "core",
        "ends_version_id": "old",
        "creates_version_id": None,
        "verification_status": "VERIFIED_LEGISLATIVE_TRANSITION",
    }
    interval = {
        "version_id": "old",
        "interval_id": "ended",
        "valid_from": "2000-01-01",
        "valid_to": "2020-01-01",
        "start_bound_state": "KNOWN",
        "end_bound_state": "KNOWN",
    }
    _stage(
        dirs["promotion"],
        {
            "normative_legislative_actions.jsonl": [action],
            "normative_provision_versions.jsonl": [],
            "normative_effectivity_intervals.jsonl": [interval],
            "transition_promotion_decisions.jsonl": [],
        },
        {f"reconstruction_{key}": digest for key, digest in rec_hashes.items()},
    )
    monkeypatch.setattr(domain_scope, "_scope_hash", lambda _: ({}, "a" * 64))
    monkeypatch.setattr(
        domain_scope,
        "load_catalog",
        lambda _: (
            {
                "snapshot_cutoff": "2026-09-04",
                "catalog_lineage": {"scope_config_sha256": "a" * 64},
                "artifacts": [],
            },
            "catalog",
        ),
    )
    monkeypatch.setattr(
        domain_scope,
        "load_provision_domain_scope",
        lambda *_, **__: {
            "inputs": {"identity_documents": {"sha256": identity_hashes["documents.jsonl"]}}
        },
    )
    monkeypatch.setattr(
        processing_scope,
        "load_processing_scope",
        lambda *_, **__: {
            "node_ids": {"n", "ns"},
            "context_only_node_ids": {"ns"},
        },
    )
    return dirs, early_rows


def _build(dirs):
    return domain_scope.build_domain_scope(
        "scope",
        "catalog",
        dirs["identity"],
        dirs["queue"],
        dirs["reconstruction"],
        dirs["promotion"],
        dirs["out"],
        provision_scope_dir=dirs["early"],
    )


def test_scoped_domain_reuses_labels_and_keeps_repealed_endpoint(scoped_consumer):
    dirs, early_rows = scoped_consumer
    run = _build(dirs)

    def rows(name):
        return [json.loads(line) for line in (dirs["out"] / name).read_text().splitlines()]

    assert rows("provision_domain_decisions.jsonl") == early_rows[:2]
    assert [row["version_id"] for row in rows("domain_normative_provision_versions.jsonl")] == [
        "old"
    ]
    assert rows("domain_normative_effectivity_intervals.jsonl")[0]["valid_to"] == "2020-01-01"
    assert [row["action_id"] for row in rows("domain_normative_legislative_actions.jsonl")] == [
        "repeal"
    ]
    assert [row["document_id"] for row in rows("domain_documents.jsonl")] == ["core"]
    assert run["inputs"]["temporal_processing_scope"]["path"] == str(dirs["processing"])


def test_scoped_domain_rejects_changed_processing_binding(scoped_consumer):
    dirs, _ = scoped_consumer
    _write(dirs["processing"] / "run.json", {"changed": True})
    with pytest.raises(ValueError, match="processing.*checksum"):
        _build(dirs)


def test_scoped_domain_rejects_missing_expected_identity(scoped_consumer):
    dirs, _ = scoped_consumer
    path = dirs["reconstruction"] / "provision_identities.jsonl"
    path.write_text(path.read_text().splitlines()[0] + "\n")
    run_path = dirs["reconstruction"] / "run.json"
    run = json.loads(run_path.read_text())
    run["output_sha256"][path.name] = hashlib.sha256(path.read_bytes()).hexdigest()
    _write(run_path, run)
    promotion_path = dirs["promotion"] / "run.json"
    promotion = json.loads(promotion_path.read_text())
    promotion["inputs"]["reconstruction_provision_identities.jsonl"] = run["output_sha256"][
        path.name
    ]
    _write(promotion_path, promotion)
    with pytest.raises(ValueError, match="identities do not match"):
        _build(dirs)


@pytest.mark.parametrize("inputs", [{}, {"versions": "old-run"}])
def test_domain_lineage_rejects_missing_or_stale_input(inputs):
    with pytest.raises(ValueError, match="dependency checksum mismatch"):
        _require_inputs({"inputs": inputs}, {"versions": "new-run"}, "consumer")


def test_action_endpoints_reject_duplicate_transition():
    action = {"action_id": "repeal", "ends_version_id": "old", "creates_version_id": None}
    with pytest.raises(ValueError, match="endpoint Action trùng"):
        _index_action_endpoints([action, action], "promotion")


@pytest.mark.parametrize("endpoint_ids", [["old"], ["old", "old2"]])
def test_relations_keep_in_scope_repeal_path_without_metadata_candidate(
    scoped_consumer, monkeypatch, endpoint_ids
):
    dirs, _ = scoped_consumer
    if len(endpoint_ids) > 1:
        rec = json.loads((dirs["reconstruction"] / "run.json").read_text())
        version_path = dirs["reconstruction"] / "provision_versions.jsonl"
        version = json.loads(version_path.read_text())
        version_path.write_text(
            "".join(json.dumps(version | {"version_id": key}) + "\n" for key in endpoint_ids)
        )
        rec["output_sha256"][version_path.name] = hashlib.sha256(
            version_path.read_bytes()
        ).hexdigest()
        _write(dirs["reconstruction"] / "run.json", rec)
        promotion = json.loads((dirs["promotion"] / "run.json").read_text())
        for name, field in [
            ("normative_legislative_actions.jsonl", "ends_version_id"),
            ("normative_effectivity_intervals.jsonl", "version_id"),
        ]:
            path = dirs["promotion"] / name
            row = json.loads(path.read_text())
            path.write_text("".join(json.dumps(row | {field: key}) + "\n" for key in endpoint_ids))
            promotion["output_sha256"][name] = hashlib.sha256(path.read_bytes()).hexdigest()
        promotion["inputs"]["reconstruction_provision_versions.jsonl"] = rec["output_sha256"][
            version_path.name
        ]
        _write(dirs["promotion"] / "run.json", promotion)
    _build(dirs)
    relation_dir = dirs["out"].parent / "candidates"
    hashes = _stage(relation_dir, {"document_relation_candidates.jsonl": []})
    rec_path = dirs["reconstruction"] / "run.json"
    run = json.loads(rec_path.read_text())
    run["inputs"].update(
        {
            "identity_documents": hashlib.sha256(
                (dirs["identity"] / "documents.jsonl").read_bytes()
            ).hexdigest(),
            "relations": hashes["document_relation_candidates.jsonl"],
        }
    )
    _write(rec_path, run)
    monkeypatch.setattr(domain_relations, "load_catalog", domain_scope.load_catalog)
    output = dirs["out"].parent / "reviewed_relations"
    domain_relations.review_domain_relations(
        "catalog",
        dirs["identity"],
        relation_dir,
        dirs["reconstruction"],
        dirs["promotion"],
        dirs["out"],
        output,
    )
    relations = [
        json.loads(line)
        for line in (output / "source_verified_domain_relations.jsonl").read_text().splitlines()
    ]
    assert len(relations) == len(endpoint_ids)
    assert len({row["relation_id"] for row in relations}) == len(endpoint_ids)
    assert {row["ends_version_id"] for row in relations} == set(endpoint_ids)
    for relation in relations:
        assert relation["verified_action_id"] == "repeal"
        assert relation["source_entity_id"] == "outside"
        assert relation["target_entity_id"] == "core"
        assert relation["normative_graph_eligible"] is False
