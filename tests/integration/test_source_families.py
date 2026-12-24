"""Ca nhỏ kiểm closure family, không phải câu hỏi đánh giá thật."""

import copy
import json
import shutil
from typing import Any

import pytest

from labor_law_rag.evaluation.cohort_sources import canonical, digest
from labor_law_rag.evaluation.source_families import (
    _validate_parent_partition,
    build_family_audit,
    derive_family_closure,
    verify_family_audit,
)


def test_parent_partition_covers_inventory_beyond_selected_queries():
    groups, exclusions, _labels, _clauses, _inventory, _queries = _fixture()
    _validate_parent_partition(
        groups,
        exclusions,
        ["a"],
        groups,
        exclusions,
        "f" * 64,
        {"source_manifest_sha256": "f" * 64},
    )
    with pytest.raises(ValueError, match="thiếu/trùng query"):
        _validate_parent_partition(
            groups,
            exclusions,
            ["outside"],
            groups,
            exclusions,
            "f" * 64,
            {"source_manifest_sha256": "f" * 64},
        )


def _io_fixture(tmp_path):
    from labor_law_rag.evaluation.source_gold import build_source_gold
    from tests.integration.test_source_gold import _fixture as gold_fixture

    dataset, pack_path, pack = gold_fixture(tmp_path)
    manifest = json.loads((dataset / "manifest.json").read_bytes())
    outputs = {
        "groups.jsonl": canonical(
            {"family_id": "f", "record_ids": ["q"], "exposed": False, "exposure_matches": []}
        ),
        "train_exclusions.jsonl": canonical(
            {
                "query_id": "q",
                "family_id": "f",
                "case_checksum": "c" * 64,
                "article_keys": ["38/2022/NĐ-CP::article:1"],
                "context_ids": ["qa:q"],
                "role": "PROTECTED_SOURCE_EVALUATION",
            }
        ),
        "exposure_inventory.json": canonical({"complete": False, "records": []}),
    }
    for name, raw in outputs.items():
        (dataset / name).write_bytes(raw)
        manifest["files_sha256"][name] = digest(raw)
    (dataset / "manifest.json").write_bytes(canonical(manifest))
    pack["source_manifest_sha256"] = digest((dataset / "manifest.json").read_bytes())
    pack_path.write_bytes(canonical(pack))
    gold = tmp_path / "expand" / "gold"
    build_source_gold(dataset, pack_path, tmp_path, gold)
    return dataset, gold


def _fixture() -> tuple[
    list[dict[str, Any]],
    list[dict[str, Any]],
    list[dict[str, Any]],
    dict[str, dict[str, Any]],
    dict[str, Any],
    list[str],
]:
    exclusions: list[dict[str, Any]] = [
        {
            "query_id": q,
            "family_id": "old-" + q,
            "case_checksum": q * 64,
            "article_keys": [article],
            "context_ids": ["qa:" + q],
            "role": "PROTECTED_SOURCE_EVALUATION",
        }
        for q, article in [
            ("a", "LAW::article:1"),
            ("b", "LAW::article:2"),
            ("c", "LAW::article:3"),
        ]
    ]
    groups = [
        {
            "family_id": "old-" + row["query_id"],
            "record_ids": [row["query_id"]],
            "exposed": row["query_id"] == "b",
            "exposure_matches": [
                {"record_id": "b", "inventory_index": 0, "kind": "EXACT_QUERY", "role": "DEV"}
            ]
            if row["query_id"] == "b"
            else [],
        }
        for row in exclusions
    ]
    clauses: dict[str, dict[str, Any]] = {
        key: {
            "article_key": article,
            "source": {"source_url": "https://vbpl.vn/shared-law", "sha256": "f" * 64},
            "source_span": {"start": index * 10, "end": index * 10 + 5},
        }
        for index, (key, article) in enumerate(
            [("target", "LAW::article:2"), ("proof_only", "LAW::article:3")]
        )
    }
    labels: list[dict[str, Any]] = [
        {
            "query_id": "a",
            "case_checksum": "a" * 64,
            "issues": [
                {
                    "alternative_evidence_sets": [[{"clause_id": "target", "role": "DIRECT_RULE"}]],
                    "fact_requirements": [],
                    "temporal_applicability_gold": [
                        {"candidate_clause_id": "target", "basis": ["proof_only"]}
                    ],
                }
            ],
        }
    ]
    inventory: dict[str, Any] = {
        "complete": False,
        "records": [{"role": "DEV", "question": "Đã dùng phát triển"}],
    }
    return groups, exclusions, labels, clauses, inventory, ["a", "b", "c"]


def _parent_fixture(tmp_path):
    dataset = tmp_path / "expand" / "source"
    dataset.mkdir(parents=True)
    old_span = f"gold-span:{'f' * 64}:0:5"
    queries = [{"query_id": q, "question": "Q " + q} for q in ("q1", "q2")]
    exclusions = [
        {
            "query_id": "q1",
            "family_id": "source-q1",
            "case_checksum": "a" * 64,
            "article_keys": ["BASE::article:1"],
            "context_ids": ["qa:q1", "source:q1"],
            "role": "PROTECTED_SOURCE_EVALUATION",
        },
        {
            "query_id": "q2",
            "family_id": "source-q2",
            "case_checksum": "b" * 64,
            "article_keys": ["BASE::article:2"],
            "context_ids": ["qa:q2", "source:q2"],
            "role": "PROTECTED_SOURCE_EVALUATION",
        },
    ]
    groups = [
        {
            "family_id": row["family_id"],
            "record_ids": [row["query_id"]],
            "exposed": False,
            "exposure_matches": [],
        }
        for row in exclusions
    ]
    inventory = {
        "complete": False,
        "records": [{"role": "TRAIN", "context_ids": [old_span]}],
    }
    source_payloads = {
        "groups.jsonl": b"".join(canonical(row) for row in groups),
        "train_exclusions.jsonl": b"".join(canonical(row) for row in exclusions),
        "queries.jsonl": b"".join(canonical(row) for row in queries),
        "exposure_inventory.json": canonical(inventory),
    }
    for name, raw in source_payloads.items():
        (dataset / name).write_bytes(raw)
    source_manifest = {
        "namespace": "expand",
        "artifact_kind": "AUTO_SOURCE_EVIDENCE_COHORT",
        "counts": {"queries": 2},
        "files_sha256": {name: digest(raw) for name, raw in source_payloads.items()},
    }
    (dataset / "manifest.json").write_bytes(canonical(source_manifest))
    source_hash = digest((dataset / "manifest.json").read_bytes())

    clauses = {
        "old": {
            "article_key": None,
            "source": {"source_url": "https://example.test/law", "sha256": "f" * 64},
            "source_span": {"start": 0, "end": 5},
        },
        "new": {
            "article_key": None,
            "source": {"source_url": "https://example.test/law", "sha256": "f" * 64},
            "source_span": {"start": 10, "end": 15},
        },
        "other": {
            "article_key": None,
            "source": {"source_url": "https://example.test/law", "sha256": "e" * 64},
            "source_span": {"start": 20, "end": 25},
        },
        "proof": {
            "article_key": "SHARED::article:7",
            "source": {"source_url": "https://example.test/law", "sha256": "e" * 64},
            "source_span": {"start": 30, "end": 35},
        },
        "shared_target": {
            "article_key": "SHARED::article:7",
            "source": {"source_url": "https://example.test/law", "sha256": "e" * 64},
            "source_span": {"start": 40, "end": 45},
        },
    }

    def write_gold(folder, q1_target, q2_target, *, old_proof):
        folder.mkdir()
        q1_issue = {
            "alternative_evidence_sets": [[{"clause_id": q1_target, "role": "DIRECT_RULE"}]],
            "fact_requirements": [],
            "temporal_applicability_gold": [],
        }
        if old_proof:
            q1_issue["temporal_applicability_gold"] = [
                {"candidate_clause_id": "old", "basis": ["proof"]}
            ]
        labels = [
            {"query_id": "q1", "case_checksum": "a" * 64, "issues": [q1_issue]},
            {
                "query_id": "q2",
                "case_checksum": "b" * 64,
                "issues": [
                    {
                        "alternative_evidence_sets": [
                            [{"clause_id": q2_target, "role": "DIRECT_RULE"}]
                        ],
                        "fact_requirements": [],
                        "temporal_applicability_gold": [],
                    }
                ],
            },
        ]
        payloads = {
            "labels.jsonl": b"".join(canonical(row) for row in labels),
            "clauses.json": canonical(clauses),
        }
        for name, raw in payloads.items():
            (folder / name).write_bytes(raw)
        manifest = {
            "namespace": "expand",
            "artifact_kind": "SOURCE_GROUNDED_GOLD_SUPPLEMENT",
            "source_manifest_sha256": source_hash,
            "counts": {"queries": 2},
            "files_sha256": {name: digest(raw) for name, raw in payloads.items()},
        }
        (folder / "manifest.json").write_bytes(canonical(manifest))

    gold_v4, gold_v5 = tmp_path / "expand" / "gold-v4", tmp_path / "expand" / "gold-v5"
    gold_v4.parent.mkdir(exist_ok=True)
    write_gold(gold_v4, "old", "other", old_proof=True)
    write_gold(gold_v5, "new", "shared_target", old_proof=False)
    return dataset, gold_v4, gold_v5, old_span


def test_target_article_joins_families_and_propagates_exposure_without_using_proof_only_source():
    result = derive_family_closure(*_fixture())
    roles = {r["query_id"]: r for r in result["query_roles.jsonl"]}
    assert roles["a"]["family_id"] == roles["b"]["family_id"]
    assert roles["a"]["evaluation_role"] == "DEVELOPMENT_EXPOSED"
    assert roles["c"]["family_id"] != roles["a"]["family_id"]
    assert roles["c"]["evaluation_role"] == "NO_MATCH_DECLARED_INVENTORY"
    protected = {r["query_id"]: r for r in result["train_exclusions.jsonl"]}
    assert "LAW::article:3" in protected["a"]["article_keys"]
    assert "https://vbpl.vn/shared-law" not in protected["a"]["context_ids"]
    assert result["gold_ledger.jsonl"][0]["verification_only_article_keys"] == ["LAW::article:3"]


def test_new_target_matches_inventory_even_without_a_matching_base_record():
    groups, exclusions, labels, clauses, inventory, queries = _fixture()
    inventory["records"].append({"role": "MINING", "article_keys": ["NEW::article:9"]})
    clauses["target"]["article_key"] = "NEW::article:9"
    result = derive_family_closure(groups, exclusions, labels, clauses, inventory, queries)
    row = next(r for r in result["query_roles.jsonl"] if r["query_id"] == "a")
    assert row["evaluation_role"] == "DEVELOPMENT_EXPOSED"
    assert any(
        m["kind"] == "GOLD_TARGET_ARTICLE"
        for g in result["groups.jsonl"]
        for m in g["exposure_matches"]
    )


@pytest.mark.parametrize(
    "mutation", ["checksum", "missing_member", "duplicate_group", "unknown_query"]
)
def test_invalid_parent_or_gold_cannot_remove_or_reassign_records(mutation):
    groups, exclusions, labels, clauses, inventory, queries = copy.deepcopy(_fixture())
    if mutation == "checksum":
        labels[0]["case_checksum"] = "0" * 64
    if mutation == "missing_member":
        groups.pop()
    if mutation == "duplicate_group":
        groups.append(groups[0])
    if mutation == "unknown_query":
        queries.append("absent")
    with pytest.raises(ValueError):
        derive_family_closure(groups, exclusions, labels, clauses, inventory, queries)


def test_no_gold_target_change_preserves_the_existing_partition():
    groups, exclusions, labels, clauses, inventory, queries = _fixture()
    clauses["target"]["article_key"] = "LAW::article:1"
    result = derive_family_closure(groups, exclusions, labels, clauses, inventory, queries)
    assert len(result["groups.jsonl"]) == 3
    assert {tuple(g["record_ids"]) for g in result["groups.jsonl"]} == {("a",), ("b",), ("c",)}


def test_unarticled_targets_group_by_overlapping_source_span_and_keep_training_protection():
    groups, exclusions, labels, clauses, inventory, queries = copy.deepcopy(_fixture())
    clauses["target"]["article_key"] = None
    clauses["overlap"] = {**clauses["target"], "source_span": {"start": 4, "end": 9}}
    second = copy.deepcopy(labels[0])
    second.update(query_id="c", case_checksum="c" * 64)
    second["issues"][0]["alternative_evidence_sets"][0][0]["clause_id"] = "overlap"
    second["issues"][0]["temporal_applicability_gold"] = []
    labels.append(second)
    result = derive_family_closure(groups, exclusions, labels, clauses, inventory, queries)
    roles = {r["query_id"]: r for r in result["query_roles.jsonl"]}
    assert roles["a"]["family_id"] == roles["c"]["family_id"]
    assert roles["a"]["family_id"] != roles["b"]["family_id"]
    assert roles["a"]["evaluation_role"] == "NO_MATCH_DECLARED_INVENTORY"
    assert result["additional_edges.jsonl"][0]["kind"] == "GOLD_TARGET_SOURCE_SPAN"
    protected = {r["query_id"]: r for r in result["train_exclusions.jsonl"]}
    assert None not in protected["a"]["article_keys"]
    assert "gold-span:" + "f" * 64 + ":0:5" in protected["a"]["context_ids"]


@pytest.mark.parametrize("overlap", [False, True])
def test_source_span_inventory_match_checks_overlap_not_whole_source_url(overlap):
    groups, exclusions, labels, clauses, inventory, queries = copy.deepcopy(_fixture())
    clauses["target"]["article_key"] = None
    start, end = (3, 8) if overlap else (5, 8)
    inventory["records"].append(
        {"role": "TRAIN", "context_ids": [f"gold-span:{'f' * 64}:{start}:{end}"]}
    )
    result = derive_family_closure(groups, exclusions, labels, clauses, inventory, queries)
    row = next(r for r in result["query_roles.jsonl"] if r["query_id"] == "a")
    assert (row["evaluation_role"] == "DEVELOPMENT_EXPOSED") is overlap


def test_frozen_audit_replays_and_rejects_modified_counts_or_payload(tmp_path):
    dataset, gold = _io_fixture(tmp_path)
    output = tmp_path / "expand" / "audit"
    manifest = build_family_audit(dataset, gold, output)
    assert manifest["counts"]["records"] == 1
    assert set(manifest["files_sha256"]) == {
        "groups.jsonl",
        "query_roles.jsonl",
        "train_exclusions.jsonl",
        "gold_ledger.jsonl",
        "additional_edges.jsonl",
    }
    assert verify_family_audit(output, dataset, gold)["valid"] is True
    with pytest.raises(FileExistsError):
        build_family_audit(dataset, gold, output)
    manifest["counts"]["queries"] = 10000
    (output / "manifest.json").write_bytes(canonical(manifest))
    with pytest.raises(ValueError):
        verify_family_audit(output, dataset, gold)


def test_parent_snapshot_preserves_old_protection_and_does_not_create_proof_only_edges(tmp_path):
    dataset, gold_v4, gold_v5, old_span = _parent_fixture(tmp_path)
    parent = tmp_path / "expand" / "family-v4"
    build_family_audit(dataset, gold_v4, parent)
    parent_manifest_raw = (parent / "manifest.json").read_bytes()
    parent_groups_raw = (parent / "groups.jsonl").read_bytes()
    parent_exclusions_raw = (parent / "train_exclusions.jsonl").read_bytes()

    output = tmp_path / "expand" / "family-v5"
    manifest = build_family_audit(dataset, gold_v5, output, parent_family_dir=parent)
    assert manifest["counts"]["newly_exposed_queries"] == 0
    assert manifest["parent_family_manifest_sha256"] == digest(parent_manifest_raw)
    assert manifest["parent_input_sha256"] == {
        "groups.jsonl": digest(parent_groups_raw),
        "train_exclusions.jsonl": digest(parent_exclusions_raw),
    }
    assert (output / "parent_manifest.json").read_bytes() == parent_manifest_raw
    assert (output / "parent_groups.jsonl").read_bytes() == parent_groups_raw
    assert (output / "parent_train_exclusions.jsonl").read_bytes() == parent_exclusions_raw

    parent_groups = [json.loads(line) for line in parent_groups_raw.splitlines()]
    current_groups = [
        json.loads(line) for line in (output / "groups.jsonl").read_bytes().splitlines()
    ]
    assert {tuple(row["record_ids"]) for row in current_groups} == {
        tuple(row["record_ids"]) for row in parent_groups
    }
    exclusions = {
        row["query_id"]: row
        for row in map(json.loads, (output / "train_exclusions.jsonl").read_bytes().splitlines())
    }
    assert old_span in exclusions["q1"]["context_ids"]
    assert f"gold-span:{'f' * 64}:10:15" in exclusions["q1"]["context_ids"]
    assert "SHARED::article:7" in exclusions["q1"]["article_keys"]
    assert exclusions["q1"]["role"] == "PROTECTED_SOURCE_EVALUATION"
    roles = {
        row["query_id"]: row
        for row in map(json.loads, (output / "query_roles.jsonl").read_bytes().splitlines())
    }
    assert roles["q1"]["evaluation_role"] == "DEVELOPMENT_EXPOSED"
    assert roles["q1"]["previous_evaluation_role"] == "DEVELOPMENT_EXPOSED"
    assert roles["q2"]["evaluation_role"] == "NO_MATCH_DECLARED_INVENTORY"
    assert roles["q1"]["family_id"] != roles["q2"]["family_id"]
    assert not any(
        edge["kind"] == "GOLD_TARGET_ARTICLE"
        for edge in map(json.loads, (output / "additional_edges.jsonl").read_bytes().splitlines())
    )

    without_parent = tmp_path / "expand" / "family-v5-without-parent"
    build_family_audit(dataset, gold_v5, without_parent)
    current_q1 = next(
        row
        for row in map(
            json.loads, (without_parent / "train_exclusions.jsonl").read_bytes().splitlines()
        )
        if row["query_id"] == "q1"
    )
    assert old_span not in current_q1["context_ids"]

    relocated = tmp_path / "relocated" / "family-v5"
    relocated.parent.mkdir()
    shutil.copytree(output, relocated)
    shutil.rmtree(parent)
    assert verify_family_audit(relocated, dataset, gold_v5)["valid"] is True

    tampered = tmp_path / "relocated" / "tampered"
    shutil.copytree(relocated, tampered)
    with (tampered / "parent_groups.jsonl").open("ab") as stream:
        stream.write(b"tampered\n")
    with pytest.raises(ValueError, match="checksum"):
        verify_family_audit(tampered, dataset, gold_v5)

    linked = tmp_path / "relocated" / "linked"
    shutil.copytree(relocated, linked)
    snapshot = linked / "parent_groups.jsonl"
    target = tmp_path / "parent_groups_copy.jsonl"
    target.write_bytes(snapshot.read_bytes())
    snapshot.unlink()
    snapshot.symlink_to(target)
    with pytest.raises(ValueError, match="symlink"):
        verify_family_audit(linked, dataset, gold_v5)


@pytest.mark.parametrize(
    "mutation", ["wrong_source", "altered_case", "truncated", "lost_protection"]
)
def test_parent_family_must_match_source_and_preserve_its_complete_protections(tmp_path, mutation):
    dataset, gold_v4, gold_v5, _old_span = _parent_fixture(tmp_path)
    parent = tmp_path / "expand" / "family-v4"
    build_family_audit(dataset, gold_v4, parent)
    manifest = json.loads((parent / "manifest.json").read_bytes())
    groups = [json.loads(line) for line in (parent / "groups.jsonl").read_bytes().splitlines()]
    exclusions = [
        json.loads(line) for line in (parent / "train_exclusions.jsonl").read_bytes().splitlines()
    ]
    if mutation == "wrong_source":
        manifest["source_manifest_sha256"] = "0" * 64
    elif mutation == "altered_case":
        next(row for row in exclusions if row["query_id"] == "q1")["case_checksum"] = "0" * 64
    elif mutation == "truncated":
        groups = [row for row in groups if "q2" not in row["record_ids"]]
        exclusions = [row for row in exclusions if row["query_id"] != "q2"]
    else:
        next(row for row in exclusions if row["query_id"] == "q1")["article_keys"].remove(
            "BASE::article:1"
        )
    for name, rows in (("groups.jsonl", groups), ("train_exclusions.jsonl", exclusions)):
        raw = b"".join(canonical(row) for row in rows)
        (parent / name).write_bytes(raw)
        manifest["files_sha256"][name] = digest(raw)
    (parent / "manifest.json").write_bytes(canonical(manifest))
    with pytest.raises(ValueError):
        build_family_audit(
            dataset, gold_v5, tmp_path / "expand" / "rejected", parent_family_dir=parent
        )
