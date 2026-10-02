import json

from labor_law_rag.temporal.action_coverage import (
    _unresolved_scope,
    build_action_coverage,
)


def _write_jsonl(path, rows):
    path.write_text(
        "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows),
        encoding="utf-8",
    )


def test_action_coverage_keeps_add_out_of_affected_versions(tmp_path):
    identity = tmp_path / "identity"
    reconstruction = tmp_path / "reconstruction"
    targets = tmp_path / "targets"
    for directory in (identity, reconstruction, targets):
        directory.mkdir()
    config = tmp_path / "config.json"
    config.write_text(
        json.dumps(
            {
                "snapshot_cutoff": "2026-09-04",
                "target_document_numbers": ["145/2020/NĐ-CP"],
                "excluded_action_candidate_ids": {"action-historical": "historical note"},
            }
        ),
        encoding="utf-8",
    )
    _write_jsonl(
        identity / "documents.jsonl",
        [
            {
                "document_id": "doc-145",
                "number_normalized": "145/2020/NĐ-CP",
                "effectivity_status_raw": "Hết hiệu lực một phần",
                "artifact_id": "artifact-145",
                "is_canonical": True,
            }
        ],
    )
    _write_jsonl(
        reconstruction / "provision_versions.jsonl",
        [
            {"version_id": "version-amended", "provision_id": "provision-amended"},
            {"version_id": "version-anchor", "provision_id": "provision-anchor"},
        ],
    )
    _write_jsonl(
        targets / "action_provision_targets.jsonl",
        [
            {
                "source_action_candidate_id": "action-amend",
                "target_document_id": "doc-145",
                "action_type": "AMEND",
                "resolution_status": "EXACT_UNIQUE",
                "candidate_provision_ids": ["provision-amended"],
                "complete_scope_keys": [["ARTICLE:4", "CLAUSE:2"]],
                "artifact_id": "artifact-amend",
            },
            {
                "source_action_candidate_id": "action-add",
                "target_document_id": "doc-145",
                "action_type": "ADD",
                "resolution_status": "EXACT_UNIQUE",
                "addition_anchor_status": "EXACT_ANCHOR_MATCH",
                "candidate_provision_ids": ["provision-anchor"],
                "complete_scope_keys": [["ARTICLE:4", "CLAUSE:4"]],
                "artifact_id": "artifact-add",
            },
            {
                "source_action_candidate_id": "action-historical",
                "target_document_id": "doc-145",
                "action_type": "AMEND",
                "resolution_status": "NO_EXACT_PROVISION_REFERENCE",
                "candidate_provision_ids": [],
                "artifact_id": "artifact-history",
            },
        ],
    )

    run = build_action_coverage(
        identity,
        reconstruction,
        targets,
        tmp_path / "action_coverage.jsonl",
        config,
        "2026-09-04",
    )

    row = json.loads((tmp_path / "action_coverage.jsonl").read_text(encoding="utf-8"))
    assert run["counts"]["coverage_status:COMPLETE"] == 1
    assert row["coverage_status"] == "COMPLETE"
    assert row["verified_action_ids"] == ["action-add", "action-amend"]
    assert row["affected_version_ids"] == ["version-amended"]
    assert row["excluded_action_candidate_ids"] == {"action-historical": "historical note"}

    _write_jsonl(targets / "action_provision_targets.jsonl", [])
    build_action_coverage(
        identity,
        reconstruction,
        targets,
        tmp_path / "without_actions" / "action_coverage.jsonl",
        config,
        "2026-09-04",
    )
    no_actions = json.loads(
        (tmp_path / "without_actions" / "action_coverage.jsonl").read_text(encoding="utf-8")
    )
    assert no_actions["coverage_status"] == "INCOMPLETE"
    assert no_actions["coverage_reason_code"] == "NO_VERIFIED_ACTION_COVERAGE"

    _write_jsonl(
        targets / "action_provision_targets.jsonl",
        [
            {
                "source_action_candidate_id": "action-add",
                "target_document_id": "doc-145",
                "action_type": "ADD",
                "resolution_status": "EXACT_UNIQUE",
                "addition_anchor_status": "EXACT_ANCHOR_MATCH",
                "candidate_provision_ids": ["provision-anchor"],
                "artifact_id": "artifact-add",
            }
        ],
    )
    build_action_coverage(
        identity,
        reconstruction,
        targets,
        tmp_path / "add_only" / "action_coverage.jsonl",
        config,
        "2026-09-04",
    )
    add_only = json.loads(
        (tmp_path / "add_only" / "action_coverage.jsonl").read_text(encoding="utf-8")
    )
    assert add_only["coverage_status"] == "INCOMPLETE"
    assert add_only["coverage_reason_code"] == "NO_AFFECTED_VERSION_COVERAGE"


def test_action_coverage_marks_descendant_versions_under_full_scope(tmp_path):
    identity = tmp_path / "identity"
    reconstruction = tmp_path / "reconstruction"
    targets = tmp_path / "targets"
    for directory in (identity, reconstruction, targets):
        directory.mkdir()
    config = tmp_path / "config.json"
    config.write_text(
        json.dumps(
            {
                "snapshot_cutoff": "2026-09-04",
                "target_document_numbers": ["08/2020/TT-BLĐTBXH"],
                "excluded_action_candidate_ids": {},
            }
        ),
        encoding="utf-8",
    )
    _write_jsonl(
        identity / "documents.jsonl",
        [
            {
                "document_id": "doc-08",
                "number_normalized": "08/2020/TT-BLĐTBXH",
                "effectivity_status_raw": "Hết hiệu lực một phần",
                "artifact_id": "artifact-08",
                "is_canonical": True,
            },
            {
                "document_id": "doc-other",
                "number_normalized": "09/2020/TT-BLĐTBXH",
                "effectivity_status_raw": "Hết hiệu lực một phần",
                "artifact_id": "artifact-other",
                "is_canonical": True,
            },
        ],
    )
    _write_jsonl(
        reconstruction / "provision_identities.jsonl",
        [
            {
                "provision_id": "article-6",
                "document_id": "doc-08",
                "path_raw": ["CHAPTER:I", "ARTICLE:6"],
            },
            {
                "provision_id": "clause-6-1",
                "document_id": "doc-08",
                "path_raw": ["CHAPTER:I", "ARTICLE:6", "CLAUSE:1"],
            },
            {
                "provision_id": "other-article-6",
                "document_id": "doc-other",
                "path_raw": ["CHAPTER:I", "ARTICLE:6"],
            },
        ],
    )
    _write_jsonl(
        reconstruction / "provision_versions.jsonl",
        [
            {"version_id": "version-article-6", "provision_id": "article-6"},
            {"version_id": "version-clause-6-1", "provision_id": "clause-6-1"},
            {"version_id": "version-other-article-6", "provision_id": "other-article-6"},
        ],
    )
    _write_jsonl(
        targets / "action_provision_targets.jsonl",
        [
            {
                "source_action_candidate_id": "action-repeal",
                "target_document_id": "doc-08",
                "action_type": "REPEAL",
                "resolution_status": "EXACT_UNIQUE",
                "candidate_provision_ids": ["article-6"],
                "complete_scope_keys": [["ARTICLE:6"]],
                "artifact_id": "artifact-repeal",
            }
        ],
    )

    build_action_coverage(
        identity,
        reconstruction,
        targets,
        tmp_path / "action_coverage.jsonl",
        config,
        "2026-09-04",
    )

    row = json.loads((tmp_path / "action_coverage.jsonl").read_text(encoding="utf-8"))
    assert row["affected_version_ids"] == ["version-article-6", "version-clause-6-1"]


def test_unresolved_scope_blocks_provision_and_composed_ancestor_only():
    provision_scopes = {
        "article-1": ("doc-1", ("ARTICLE:1",)),
        "clause-1": ("doc-1", ("ARTICLE:1", "CLAUSE:1")),
        "clause-2": ("doc-1", ("ARTICLE:1", "CLAUSE:2")),
    }
    version_rows = [
        {"version_id": "version-clause-1", "provision_id": "clause-1"},
        {"version_id": "version-clause-2", "provision_id": "clause-2"},
        {
            "version_id": "version-article-1",
            "version_kind": "SOURCE_COMPOSED_FROM_DESCENDANTS_CANDIDATE",
            "composed_from_provision_ids": ["clause-1", "clause-2"],
        },
    ]
    row = {
        "source_action_candidate_id": "action-ambiguous",
        "reference_scope_complete": True,
        "target_references_raw": ["Khoản 1 Điều 1"],
        "complete_scope_keys": [["ARTICLE:1", "CLAUSE:1"]],
        "parsed_references": [
            {
                "reference_raw": "Khoản 1 Điều 1",
                "structure_key": ["ARTICLE:1", "CLAUSE:1"],
                "candidate_provision_ids": ["clause-1"],
            }
        ],
        "candidate_provision_ids": ["clause-1"],
    }

    scope = _unresolved_scope(
        row,
        "doc-1",
        provision_scopes,
        {
            ("doc-1", ("ARTICLE:1", "CLAUSE:1")): ["version-clause-1"],
        },
        version_rows,
    )

    assert scope["blocked_version_ids"] == ["version-article-1", "version-clause-1"]
    assert (
        _unresolved_scope(
            row | {"reference_scope_complete": False},
            "doc-1",
            provision_scopes,
            {},
            version_rows,
        )
        is None
    )


def test_action_coverage_records_missing_partial_document_as_gap(tmp_path):
    identity = tmp_path / "identity"
    reconstruction = tmp_path / "reconstruction"
    targets = tmp_path / "targets"
    for directory in (identity, reconstruction, targets):
        directory.mkdir()
    (identity / "documents.jsonl").write_text("", encoding="utf-8")
    (reconstruction / "provision_versions.jsonl").write_text("", encoding="utf-8")
    (targets / "action_provision_targets.jsonl").write_text("", encoding="utf-8")
    config = tmp_path / "config.json"
    config.write_text(
        json.dumps(
            {
                "snapshot_cutoff": "2026-09-04",
                "target_document_numbers": ["45/2019/QH14"],
                "excluded_action_candidate_ids": {},
            }
        ),
        encoding="utf-8",
    )

    output = tmp_path / "out.jsonl"
    build_action_coverage(identity, reconstruction, targets, output, config, "2026-09-04")
    run = json.loads((output.parent / "action_coverage_run.json").read_text(encoding="utf-8"))
    assert output.read_text(encoding="utf-8") == ""
    assert run["counts"]["coverage_gaps"] == 1
    assert run["coverage_gaps"]["45/2019/QH14"]["reason_code"] == (
        "NO_CANONICAL_DOCUMENT_IN_SNAPSHOT"
    )
