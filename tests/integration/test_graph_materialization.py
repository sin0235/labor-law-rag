import hashlib
import json
from pathlib import Path

import pytest

from labor_law_rag.graph.materialize import GraphMaterializationError, main, materialize_graph

SNAPSHOT = "2026-09-04"
_GRAPH_STAGES = ("identity", "reconstruction", "promotion", "relation_intervals")


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _write_jsonl(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows))


def _write_stage(
    root: Path, stage: str, *, rows: dict[str, list[dict]], **run_fields: object
) -> None:
    stage_dir = root / stage
    output_hashes = {}
    for name, values in rows.items():
        output_path = stage_dir / name
        _write_jsonl(output_path, values)
        output_hashes[name] = _sha256(output_path)
    (stage_dir / "run.json").write_text(
        json.dumps(
            {
                "status": "SUCCEEDED",
                "snapshot_cutoff": SNAPSHOT,
                "catalog_sha256": "e" * 64,
                "output_sha256": output_hashes,
                **run_fields,
            },
            indent=2,
        )
        + "\n"
    )


def _write_normative_gate(input_root: Path, manifest_path: Path | None = None) -> None:
    root = input_root.parents[4]
    if manifest_path is None:
        manifest_path = root / "data/manifests/expand" / f"official_sources_{SNAPSHOT}.json"
    input_hashes = {manifest_path.relative_to(root).as_posix(): _sha256(manifest_path)}
    for stage in _GRAPH_STAGES:
        stage_dir = input_root / stage
        run_path = stage_dir / "run.json"
        run = json.loads(run_path.read_text())
        input_hashes[run_path.relative_to(root).as_posix()] = _sha256(run_path)
        for name in run["output_sha256"]:
            output_path = stage_dir / name
            input_hashes[output_path.relative_to(root).as_posix()] = _sha256(output_path)
    gate_dir = input_root / "normative_closure"
    gate_dir.mkdir(parents=True, exist_ok=True)
    gate_path = gate_dir / "normative_gate.json"
    gate = {
        "status": "READY",
        "snapshot_cutoff": SNAPSHOT,
        "catalog_sha256": "e" * 64,
        "review_decision_application": {
            "status": "APPLIED",
            "applied_cases": 0,
            "case_ids_sha256": hashlib.sha256(b"").hexdigest(),
            "by_case_type": {},
        },
        "input_hashes": dict(sorted(input_hashes.items())),
    }
    gate_path.write_text(json.dumps(gate) + "\n")
    (gate_dir / "run.json").write_text(
        json.dumps(
            {
                "status": "SUCCEEDED",
                "snapshot_cutoff": SNAPSHOT,
                "catalog_sha256": "e" * 64,
                "normative_gate_sha256": _sha256(gate_path),
                "input_hashes": gate["input_hashes"],
            }
        )
        + "\n"
    )


def _refresh_certificate(input_root: Path, manifest_path: Path | None = None) -> None:
    for stage in _GRAPH_STAGES:
        stage_dir = input_root / stage
        run_path = stage_dir / "run.json"
        run = json.loads(run_path.read_text())
        run["output_sha256"] = {name: _sha256(stage_dir / name) for name in run["output_sha256"]}
        run_path.write_text(json.dumps(run) + "\n")
    _write_normative_gate(input_root, manifest_path)


def _fixture(root: Path, *, candidate_relation: bool = False) -> None:
    _write_stage(
        root,
        "identity",
        rows={
            "documents.jsonl": [
                {
                    "document_id": "document:law-1",
                    "artifact_id": "artifact:1",
                    "number_normalized": "01/2026/QH15",
                    "title": "Luật mẫu",
                    "type_raw": "LAW",
                    "issuer_name_raw": "Quốc hội",
                    "issue_date": "2026-01-01",
                    "publication_date": "2026-01-02",
                    "language": "vi",
                    "identity_status": "VERIFIED",
                    "source_id": "VBPL",
                    "source_url": "https://example.test/law-1",
                    "retrieved_at": "2026-01-03T00:00:00+07:00",
                    "media_type": "text/html",
                    "sha256": "c" * 64,
                    "content_sha256": "a" * 64,
                }
            ]
        },
    )
    _write_stage(
        root,
        "reconstruction",
        rows={
            "provision_identities.jsonl": [
                {
                    "provision_id": "provision:article-1",
                    "document_id": "document:law-1",
                    "node_type": "ARTICLE",
                    "label_raw": "Điều 1",
                    "parent_id": None,
                    "path_raw": "ARTICLE:1",
                    "identity_status": "VERIFIED",
                },
                {
                    "provision_id": "provision:clause-1",
                    "document_id": "document:law-1",
                    "node_type": "CLAUSE",
                    "label_raw": "Khoản 1 Điều 1",
                    "parent_id": "provision:article-1",
                    "path_raw": "ARTICLE:1/CLAUSE:1",
                    "identity_status": "VERIFIED",
                },
            ],
            "provision_versions.jsonl": [
                {
                    "version_id": "provision-version:1",
                    "provision_id": "provision:clause-1",
                    "text_raw": "Nội dung cũ",
                    "text_normalized": "Nội dung cũ",
                    "content_hash": "b" * 64,
                    "artifact_id": "artifact:1",
                    "artifact_locator": "$.data[0]",
                }
            ],
        },
    )
    _write_stage(
        root,
        "promotion",
        rows={
            "normative_provision_versions.jsonl": [
                {
                    "version_id": "provision-version:1",
                    "provision_id": "provision:clause-1",
                    "text_raw": "Nội dung cũ",
                    "text_normalized": "Nội dung cũ",
                    "content_hash": "b" * 64,
                    "version_kind": "DIRECT_SOURCE",
                    "verification_status": "VERIFIED",
                    "normative_transition_eligible": True,
                    "evidence": [
                        {
                            "artifact_id": "artifact:1",
                            "artifact_locator": "$.data[0]",
                            "source_span_start": 0,
                            "source_span_end": 15,
                            "source_span_text": "Nội dung cũ",
                            "source_content_sha256": "a" * 64,
                        }
                    ],
                }
            ],
            "normative_legislative_actions.jsonl": [
                {
                    "action_id": "legislative-action:1",
                    "action_type": "AMEND",
                    "target_entity_type": "PROVISION_IDENTITY",
                    "target_entity_id": "provision:clause-1",
                    "creates_version_id": "provision-version:1",
                    "effective_date": "2026-01-01",
                    "effective_date_bound_state": "KNOWN",
                    "artifact_id": "artifact:1",
                    "artifact_locator": "$.data.action",
                    "source_span_start": 20,
                    "source_span_end": 35,
                    "source_span_text": "Sửa đổi Điều 1",
                    "source_content_hash": "a" * 64,
                    "verification_status": "VERIFIED",
                    "normative_graph_eligible": True,
                }
            ],
        },
    )
    _write_stage(
        root,
        "relation_intervals",
        rows={
            "normative_domain_relations.jsonl": [
                {
                    "relation_id": "domain-relation:1",
                    "source_entity_type": "PROVISION_VERSION",
                    "source_entity_id": "provision-version:1",
                    "target_entity_type": "PROVISION_IDENTITY",
                    "target_entity_id": "provision:article-1",
                    "relation_type": "REFERENCES",
                    "source_version_id": "provision-version:1",
                    "source_version_binding_status": "BOUND",
                    "valid_from": "2026-01-01",
                    "valid_to": None,
                    "start_bound_state": "KNOWN",
                    "end_bound_state": "OPEN_ENDED_VERIFIED",
                    "verification_status": "CANDIDATE" if candidate_relation else "VERIFIED",
                    "normative_graph_eligible": not candidate_relation,
                    "artifact_id": "artifact:1",
                    "artifact_locator": "$.data[1]",
                    "source_span_start": 40,
                    "source_span_end": 55,
                    "source_span_text": "theo Điều 1",
                    "source_content_hash": "a" * 64,
                }
            ]
        },
    )
    project_root = root.parents[4]
    manifest_path = project_root / "data/manifests/expand" / f"official_sources_{SNAPSHOT}.json"
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    manifest_path.write_text(
        json.dumps(
            {
                "snapshot_cutoff": SNAPSHOT,
                "status": "SUCCEEDED",
                "catalog_sha256": "e" * 64,
                "active_catalog_sha256": "e" * 64,
                "artifacts": [
                    {
                        "artifact_id": "artifact:1",
                        "source_id": "VBPL",
                        "source_url": "https://example.test/raw",
                        "retrieved_at": "2026-01-03T00:00:00+07:00",
                        "media_type": "text/html",
                        "sha256": "c" * 64,
                        "locator": "raw/law-1.html",
                    }
                ],
            }
        )
        + "\n"
    )
    _write_normative_gate(root, manifest_path)


def test_materialize_graph_emits_contract_and_adjacency(tmp_path: Path) -> None:
    input_root = tmp_path / "data/processed/expand" / SNAPSHOT / "offline"
    output_dir = tmp_path / "graph"
    _fixture(input_root)

    run = materialize_graph(input_root, output_dir, SNAPSHOT)

    assert run["status"] == "SUCCEEDED"
    nodes = [
        json.loads(line) for line in (output_dir / "graph_nodes.jsonl").read_text().splitlines()
    ]
    edges = [
        json.loads(line) for line in (output_dir / "graph_edges.jsonl").read_text().splitlines()
    ]
    assert {node["entity_type"] for node in nodes} >= {
        "SOURCE_ARTIFACT",
        "DOCUMENT",
        "PROVISION_IDENTITY",
        "PROVISION_VERSION",
        "LEGISLATIVE_ACTION",
    }
    assert {edge["edge_type"] for edge in edges} >= {
        "CONTAINS",
        "STRUCTURAL_PARENT",
        "HAS_VERSION",
        "ASSERTED_BY",
        "CREATES_VERSION",
        "REFERENCES",
    }
    assert all(edge["snapshot_id"] == "snapshot_2026-09-04" for edge in edges)
    assert all("edge_id" in edge and "source_entity_id" in edge for edge in edges)
    adjacency = [
        json.loads(line)
        for line in (output_dir / "adjacency_by_source.jsonl").read_text().splitlines()
    ]
    assert any(row["entity_id"] == "provision-version:1" for row in adjacency)


def test_candidate_relation_is_kept_in_ledger(tmp_path: Path) -> None:
    input_root = tmp_path / "data/processed/expand" / SNAPSHOT / "offline"
    output_dir = tmp_path / "graph"
    _fixture(input_root, candidate_relation=True)

    materialize_graph(input_root, output_dir, SNAPSHOT)

    edges = [
        json.loads(line) for line in (output_dir / "graph_edges.jsonl").read_text().splitlines()
    ]
    ledger = [
        json.loads(line)
        for line in (output_dir / "rejected_and_unresolved_ledger.jsonl").read_text().splitlines()
    ]
    assert not any(edge["edge_type"] == "REFERENCES" for edge in edges)
    assert any(row["reason"] == "NOT_NORMATIVE_ELIGIBLE" for row in ledger)


def test_temporal_source_status_can_be_verified_by_relation_interval_gate(tmp_path: Path) -> None:
    input_root = tmp_path / "data/processed/expand" / SNAPSHOT / "offline"
    output_dir = tmp_path / "graph"
    _fixture(input_root)
    relation_path = input_root / "relation_intervals" / "normative_domain_relations.jsonl"
    relation = json.loads(relation_path.read_text().splitlines()[0])
    relation.pop("verification_status")
    relation["source_verification_status"] = "SOURCE_SPAN_VERIFIED_TEMPORAL_UNRESOLVED"
    relation["temporal_verification_status"] = "VERIFIED_SOURCE_VERSION_INTERVAL"
    relation_path.write_text(json.dumps(relation) + "\n")
    _refresh_certificate(input_root)

    materialize_graph(input_root, output_dir, SNAPSHOT)

    edges = [
        json.loads(line) for line in (output_dir / "graph_edges.jsonl").read_text().splitlines()
    ]
    assert any(edge["edge_type"] == "REFERENCES" for edge in edges)


def test_normative_relation_without_source_hash_is_kept_in_ledger(tmp_path: Path) -> None:
    input_root = tmp_path / "data/processed/expand" / SNAPSHOT / "offline"
    output_dir = tmp_path / "graph"
    _fixture(input_root)
    relation_path = input_root / "relation_intervals" / "normative_domain_relations.jsonl"
    relation = json.loads(relation_path.read_text().splitlines()[0])
    relation.pop("source_content_hash")
    relation_path.write_text(json.dumps(relation) + "\n")
    _refresh_certificate(input_root)

    materialize_graph(input_root, output_dir, SNAPSHOT)

    edges = [
        json.loads(line) for line in (output_dir / "graph_edges.jsonl").read_text().splitlines()
    ]
    ledger = [
        json.loads(line)
        for line in (output_dir / "rejected_and_unresolved_ledger.jsonl").read_text().splitlines()
    ]
    assert not any(edge["edge_type"] == "REFERENCES" for edge in edges)
    assert any(row["reason"] == "EDGE_MISSING_PROVENANCE" for row in ledger)


def test_action_edge_without_source_hash_is_kept_in_ledger(tmp_path: Path) -> None:
    input_root = tmp_path / "data/processed/expand" / SNAPSHOT / "offline"
    output_dir = tmp_path / "graph"
    _fixture(input_root)
    action_path = input_root / "promotion" / "normative_legislative_actions.jsonl"
    action = json.loads(action_path.read_text().splitlines()[0])
    action.pop("source_content_hash")
    action_path.write_text(json.dumps(action) + "\n")
    _refresh_certificate(input_root)

    materialize_graph(input_root, output_dir, SNAPSHOT)

    edges = [
        json.loads(line) for line in (output_dir / "graph_edges.jsonl").read_text().splitlines()
    ]
    ledger = [
        json.loads(line)
        for line in (output_dir / "rejected_and_unresolved_ledger.jsonl").read_text().splitlines()
    ]
    assert not any(edge["edge_type"] == "AFFECTS" for edge in edges)
    assert any(row["reason"] == "EDGE_MISSING_PROVENANCE" for row in ledger)


def test_materialize_graph_rejects_invalid_certificate_before_output(tmp_path: Path) -> None:
    input_root = tmp_path / "data/processed/expand" / SNAPSHOT / "offline"
    output_dir = tmp_path / "graph"
    _fixture(input_root)
    gate_path = input_root / "normative_closure" / "normative_gate.json"
    gate = json.loads(gate_path.read_text())
    gate["catalog_sha256"] = "f" * 64
    gate_path.write_text(json.dumps(gate) + "\n")

    with pytest.raises(GraphMaterializationError, match="valid READY certificate"):
        materialize_graph(input_root, output_dir, SNAPSHOT)

    assert not output_dir.exists()


def test_materialize_graph_requires_applied_review_decision_binding(tmp_path: Path) -> None:
    input_root = tmp_path / "data/processed/expand" / SNAPSHOT / "offline"
    output_dir = tmp_path / "graph"
    _fixture(input_root)
    gate_dir = input_root / "normative_closure"
    gate_path = gate_dir / "normative_gate.json"
    gate = json.loads(gate_path.read_text())
    gate.pop("review_decision_application", None)
    gate_path.write_text(json.dumps(gate) + "\n")
    gate_run_path = gate_dir / "run.json"
    gate_run = json.loads(gate_run_path.read_text())
    gate_run["normative_gate_sha256"] = _sha256(gate_path)
    gate_run_path.write_text(json.dumps(gate_run) + "\n")

    with pytest.raises(GraphMaterializationError, match="review decision application"):
        materialize_graph(input_root, output_dir, SNAPSHOT)

    assert not output_dir.exists()


def test_materialize_graph_requires_normative_certificate_before_output(tmp_path: Path) -> None:
    input_root = tmp_path / "data/processed/expand" / SNAPSHOT / "offline"
    output_dir = tmp_path / "graph"
    _fixture(input_root)
    (input_root / "normative_closure" / "normative_gate.json").unlink()

    with pytest.raises(GraphMaterializationError, match="normative_gate"):
        materialize_graph(input_root, output_dir, SNAPSHOT)

    assert not output_dir.exists()


def test_normative_certificate_must_bind_every_graph_stage_run(tmp_path: Path) -> None:
    input_root = tmp_path / "data/processed/expand" / SNAPSHOT / "offline"
    output_dir = tmp_path / "graph"
    _fixture(input_root)
    gate_dir = input_root / "normative_closure"
    gate_path = gate_dir / "normative_gate.json"
    gate = json.loads(gate_path.read_text())
    identity_run = input_root / "identity" / "run.json"
    gate["input_hashes"].pop(identity_run.relative_to(tmp_path).as_posix())
    gate_path.write_text(json.dumps(gate) + "\n")
    gate_run_path = gate_dir / "run.json"
    gate_run = json.loads(gate_run_path.read_text())
    gate_run["normative_gate_sha256"] = _sha256(gate_path)
    gate_run["input_hashes"] = gate["input_hashes"]
    gate_run_path.write_text(json.dumps(gate_run) + "\n")

    with pytest.raises(GraphMaterializationError, match="not bound by normative_gate"):
        materialize_graph(input_root, output_dir, SNAPSHOT)

    assert not output_dir.exists()


def test_allow_partial_writes_an_audit_only_graph(tmp_path: Path) -> None:
    input_root = tmp_path / "data/processed/expand" / SNAPSHOT / "offline"
    output_dir = tmp_path / "graph"
    _fixture(input_root)
    gate_path = input_root / "normative_closure" / "normative_gate.json"
    gate_path.unlink()

    run = materialize_graph(input_root, output_dir, SNAPSHOT, allow_partial=True)

    assert run["status"] == "PARTIAL"
    assert run["graph_role"] == "AUDIT_ONLY"


def test_demo_only_materializes_verified_edges_without_normative_gate(tmp_path: Path) -> None:
    input_root = tmp_path / "data/processed/expand" / SNAPSHOT / "offline"
    output_dir = tmp_path / "graph"
    _fixture(input_root, candidate_relation=True)
    (input_root / "normative_closure" / "normative_gate.json").unlink()

    run = materialize_graph(input_root, output_dir, SNAPSHOT, demo_only=True)

    edges = [
        json.loads(line) for line in (output_dir / "graph_edges.jsonl").read_text().splitlines()
    ]
    nodes = [
        json.loads(line) for line in (output_dir / "graph_nodes.jsonl").read_text().splitlines()
    ]
    adjacency = [
        json.loads(line)
        for line in (output_dir / "adjacency_by_source.jsonl").read_text().splitlines()
    ]
    ledger = [
        json.loads(line)
        for line in (output_dir / "rejected_and_unresolved_ledger.jsonl").read_text().splitlines()
    ]
    assert run["status"] == "SUCCEEDED"
    assert run["graph_role"] == "DEMO_ONLY"
    assert "normative_graph_status" not in run
    assert run["demo_only"] is True
    assert nodes and all(node["demo_only"] is True for node in nodes)
    assert edges and all(edge["demo_only"] is True for edge in edges)
    assert all("normative_gold_eligible" not in edge for edge in edges)
    assert adjacency and all(row["demo_only"] is True for row in adjacency)
    assert all(edge["demo_only"] is True for row in adjacency for edge in row["edges"])
    assert not any(edge["edge_type"] == "REFERENCES" for edge in edges)
    assert any(
        row["reason"] == "NOT_NORMATIVE_ELIGIBLE" and row["demo_only"] is True for row in ledger
    )


def test_demo_only_still_rejects_stage_checksum_mismatch(tmp_path: Path) -> None:
    input_root = tmp_path / "data/processed/expand" / SNAPSHOT / "offline"
    output_dir = tmp_path / "graph"
    _fixture(input_root)
    (input_root / "normative_closure" / "normative_gate.json").unlink()
    relation_path = input_root / "relation_intervals" / "normative_domain_relations.jsonl"
    relation_path.write_text(relation_path.read_text() + "{}\n")

    with pytest.raises(GraphMaterializationError, match="output checksum mismatch"):
        materialize_graph(input_root, output_dir, SNAPSHOT, demo_only=True)

    assert not output_dir.exists()


def test_demo_only_does_not_overwrite_existing_normative_graph(tmp_path: Path) -> None:
    input_root = tmp_path / "data/processed/expand" / SNAPSHOT / "offline"
    output_dir = tmp_path / "graph"
    _fixture(input_root)
    materialize_graph(input_root, output_dir, SNAPSHOT)
    existing_run = (output_dir / "run.json").read_bytes()

    with pytest.raises(GraphMaterializationError, match="non-demo graph"):
        materialize_graph(input_root, output_dir, SNAPSHOT, demo_only=True)

    assert (output_dir / "run.json").read_bytes() == existing_run


def test_demo_only_cannot_be_combined_with_allow_partial(tmp_path: Path) -> None:
    input_root = tmp_path / "data/processed/expand" / SNAPSHOT / "offline"
    output_dir = tmp_path / "graph"
    _fixture(input_root)

    with pytest.raises(GraphMaterializationError, match="cannot be combined"):
        materialize_graph(input_root, output_dir, SNAPSHOT, allow_partial=True, demo_only=True)

    assert not output_dir.exists()


def test_materialize_graph_cli_accepts_demo_only_flag(tmp_path: Path, monkeypatch, capsys) -> None:
    input_root = tmp_path / "data/processed/expand" / SNAPSHOT / "offline"
    output_dir = tmp_path / "graph"
    _fixture(input_root)
    (input_root / "normative_closure" / "normative_gate.json").unlink()
    monkeypatch.setattr(
        "sys.argv",
        ["labor-law-materialize-graph", str(input_root), str(output_dir), SNAPSHOT, "--demo-only"],
    )

    main()

    assert json.loads(capsys.readouterr().out)["graph_role"] == "DEMO_ONLY"


def test_materialize_graph_is_deterministic(tmp_path: Path) -> None:
    input_root = tmp_path / "data/processed/expand" / SNAPSHOT / "offline"
    first_dir = tmp_path / "graph-1"
    second_dir = tmp_path / "graph-2"
    _fixture(input_root)

    materialize_graph(input_root, first_dir, SNAPSHOT)
    materialize_graph(input_root, second_dir, SNAPSHOT)

    for name in (
        "graph_nodes.jsonl",
        "graph_edges.jsonl",
        "adjacency_by_source.jsonl",
        "adjacency_by_target.jsonl",
        "rejected_and_unresolved_ledger.jsonl",
    ):
        assert (first_dir / name).read_bytes() == (second_dir / name).read_bytes()


def test_unresolved_endpoint_is_kept_in_ledger(tmp_path: Path) -> None:
    input_root = tmp_path / "data/processed/expand" / SNAPSHOT / "offline"
    output_dir = tmp_path / "graph"
    _fixture(input_root)
    relation_path = input_root / "relation_intervals" / "normative_domain_relations.jsonl"
    relation = json.loads(relation_path.read_text().splitlines()[0])
    relation["target_entity_id"] = "provision:missing"
    relation_path.write_text(json.dumps(relation) + "\n")
    _refresh_certificate(input_root)

    materialize_graph(input_root, output_dir, SNAPSHOT)

    ledger = [
        json.loads(line)
        for line in (output_dir / "rejected_and_unresolved_ledger.jsonl").read_text().splitlines()
    ]
    assert any(row["reason"] == "MISSING_ENDPOINT" for row in ledger)


def test_materialize_graph_rejects_mismatched_stage_snapshot(tmp_path: Path) -> None:
    input_root = tmp_path / "data/processed/expand" / SNAPSHOT / "offline"
    output_dir = tmp_path / "graph"
    _fixture(input_root)
    run_path = input_root / "identity" / "run.json"
    run = json.loads(run_path.read_text())
    run["snapshot_cutoff"] = "2026-09-03"
    run_path.write_text(json.dumps(run))
    _refresh_certificate(input_root)

    with pytest.raises(GraphMaterializationError, match="snapshot_cutoff"):
        materialize_graph(input_root, output_dir, SNAPSHOT)


def test_materialize_graph_rejects_manifest_catalog_mismatch(tmp_path: Path) -> None:
    input_root = tmp_path / "data/processed/expand" / SNAPSHOT / "offline"
    output_dir = tmp_path / "graph"
    manifest_path = tmp_path / "manifest.json"
    _fixture(input_root)
    manifest_path.write_text(
        json.dumps(
            {
                "snapshot_cutoff": SNAPSHOT,
                "status": "SUCCEEDED",
                "catalog_sha256": "d" * 64,
                "active_catalog_sha256": "d" * 64,
            }
        )
    )
    _write_normative_gate(input_root, manifest_path)

    with pytest.raises(GraphMaterializationError, match="catalog_sha256"):
        materialize_graph(input_root, output_dir, SNAPSHOT, manifest_path=manifest_path)


def test_materialize_graph_carries_manifest_and_evidence_provenance(tmp_path: Path) -> None:
    input_root = tmp_path / "data/processed/expand" / SNAPSHOT / "offline"
    output_dir = tmp_path / "graph"
    manifest_path = tmp_path / "manifest.json"
    _fixture(input_root)
    manifest_path.write_text(
        json.dumps(
            {
                "snapshot_cutoff": SNAPSHOT,
                "status": "SUCCEEDED",
                "catalog_sha256": "e" * 64,
                "active_catalog_sha256": "e" * 64,
                "artifacts": [
                    {
                        "artifact_id": "artifact:1",
                        "source_id": "VBPL",
                        "source_url": "https://example.test/raw",
                        "retrieved_at": "2026-01-03T00:00:00+07:00",
                        "media_type": "text/html",
                        "sha256": "c" * 64,
                        "locator": "raw/law-1.html",
                    }
                ],
            }
        )
    )
    _write_normative_gate(input_root, manifest_path)

    materialize_graph(input_root, output_dir, SNAPSHOT, manifest_path=manifest_path)

    graph_nodes = [
        json.loads(line) for line in (output_dir / "graph_nodes.jsonl").read_text().splitlines()
    ]
    graph_edges = [
        json.loads(line) for line in (output_dir / "graph_edges.jsonl").read_text().splitlines()
    ]
    artifact = next(node for node in graph_nodes if node["entity_type"] == "SOURCE_ARTIFACT")
    asserted_by = next(edge for edge in graph_edges if edge["edge_type"] == "ASSERTED_BY")
    assert artifact["source_url"] == "https://example.test/raw"
    assert asserted_by["artifact_locator"] == "$.data[0]"
    assert asserted_by["source_span_start"] == 0
    assert asserted_by["source_content_hash"] == "a" * 64


def test_incomplete_artifact_cannot_assert_normative_node(tmp_path: Path) -> None:
    input_root = tmp_path / "data/processed/expand" / SNAPSHOT / "offline"
    output_dir = tmp_path / "graph"
    _fixture(input_root)
    document_path = input_root / "identity" / "documents.jsonl"
    document = json.loads(document_path.read_text().splitlines()[0])
    document.pop("source_url")
    document_path.write_text(json.dumps(document) + "\n")
    manifest_path = tmp_path / "data/manifests/expand" / f"official_sources_{SNAPSHOT}.json"
    manifest = json.loads(manifest_path.read_text())
    manifest["artifacts"][0].pop("source_url")
    manifest_path.write_text(json.dumps(manifest) + "\n")
    _refresh_certificate(input_root)

    materialize_graph(input_root, output_dir, SNAPSHOT)

    edges = [
        json.loads(line) for line in (output_dir / "graph_edges.jsonl").read_text().splitlines()
    ]
    ledger = [
        json.loads(line)
        for line in (output_dir / "rejected_and_unresolved_ledger.jsonl").read_text().splitlines()
    ]
    assert not any(edge["edge_type"] == "ASSERTED_BY" for edge in edges)
    assert any(row["reason"] == "SOURCE_ARTIFACT_INCOMPLETE" for row in ledger)
