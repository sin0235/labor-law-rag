import json

from labor_law_rag.temporal.action_coverage import build_action_coverage, scoped_action_coverage


def test_scoped_coverage_keeps_unresolved_addition_on_its_known_ancestor():
    coverage = {
        "document_id": "doc",
        "coverage_certificate_id": "original",
        "coverage_reason_code": "UNRESOLVED_ACTION_TARGETS",
        "coverage_status": "INCOMPLETE",
        "unresolved_action_candidate_ids": ["parent", "add"],
    }
    add = {
        "source_action_candidate_id": "add",
        "target_document_id": "doc",
        "action_type": "ADD",
        "resolution_status": "PARTIAL_EXACT_MATCH",
        "candidate_provision_ids": ["clause"],
        "parsed_references": [
            {"structure_key": ["ARTICLE:2", "CLAUSE:1"], "candidate_provision_ids": ["clause"]}
        ],
    }
    parent = {
        "source_action_candidate_id": "parent",
        "target_document_id": "doc",
        "target_scope_kind": "AGGREGATE_CONTEXT",
        "unresolved_child_action_candidate_ids": ["add"],
    }
    provision = {"provision_id": "untouched", "path_raw": ["CHAPTER:II", "ARTICLE:8", "CLAUSE:2"]}
    result = scoped_action_coverage(coverage, provision, [parent, add], "targets-hash")
    assert result is not None
    assert result["coverage_status"] == "COMPLETE"
    assert coverage["coverage_status"] == "INCOMPLETE"
    assert result["closure_scope_proof"]["unresolved_action_scope_paths"] == {
        "add": [["ARTICLE:2", "CLAUSE:1"]]
    }
    assert (
        scoped_action_coverage(
            coverage, provision | {"path_raw": ["ARTICLE:2"]}, [parent, add], "hash"
        )
        is None
    )

    assert scoped_action_coverage(coverage, provision, [parent], "hash") is None
    assert (
        scoped_action_coverage(
            coverage, provision, [parent, add | {"action_type": "AMEND"}], "hash"
        )
        is None
    )
    assert (
        scoped_action_coverage(
            coverage,
            provision,
            [parent | {"unresolved_child_action_candidate_ids": ["parent"]}, add],
            "hash",
        )
        is None
    )


def test_scoped_coverage_keeps_missing_structure_on_explicit_target_paths():
    coverage = {
        "document_id": "doc",
        "coverage_certificate_id": "original",
        "coverage_reason_code": "UNRESOLVED_ACTION_TARGETS",
        "unresolved_action_candidate_ids": ["amend"],
    }
    action = {
        "source_action_candidate_id": "amend",
        "target_document_id": "doc",
        "action_type": "AMEND",
        "resolution_status": "NO_STRUCTURE_MATCH",
        "explicit_scope_keys": [["ARTICLE:7a"]],
        "parsed_references": [{"structure_key": ["ARTICLE:7a"]}],
    }
    version = {"provision_id": "other", "path_raw": ["ARTICLE:45", "CLAUSE:3"]}
    scoped = scoped_action_coverage(coverage, version, [action], "hash")
    assert scoped is not None
    assert scoped["coverage_status"] == "COMPLETE"
    assert (
        scoped_action_coverage(coverage, version | {"path_raw": ["ARTICLE:7a"]}, [action], "hash")
        is None
    )
    assert (
        scoped_action_coverage(coverage, version, [action | {"explicit_scope_keys": []}], "hash")
        is None
    )
    assert (
        scoped_action_coverage(
            coverage, version, [action | {"explicit_scope_keys": [["ARTICLE:8"]]}], "hash"
        )
        is None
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


def test_unmaterialized_action_with_exact_disjoint_scope_does_not_block_core_version():
    coverage = {
        "document_id": "doc",
        "coverage_status": "INCOMPLETE",
        "coverage_reason_code": "UNRESOLVED_ACTION_TARGETS",
        "coverage_certificate_id": "cert",
        "unresolved_action_candidate_ids": ["outside"],
    }
    provision = {"provision_id": "core", "path_raw": ["PART:1", "CHAPTER:III", "ARTICLE:32"]}
    scope = ["ARTICLE:74", "CLAUSE:2", "POINT:b"]
    mapping = {
        "source_action_candidate_id": "outside",
        "target_document_id": "doc",
        "action_type": "REPLACE",
        "resolution_status": "EXACT_UNIQUE",
        "reference_scope_complete": True,
        "complete_scope_keys": [scope],
        "parsed_references": [{"structure_key": scope}],
    }
    certificate = scoped_action_coverage(coverage, provision, [mapping], "targets-hash")
    assert certificate is not None
    assert certificate["coverage_status"] == "COMPLETE"
    assert certificate["closure_scope_proof"]["unresolved_action_scope_paths"] == {
        "outside": [scope]
    }
    assert coverage["coverage_status"] == "INCOMPLETE"
    assert (
        scoped_action_coverage(
            coverage, provision, [mapping | {"reference_scope_complete": False}], "hash"
        )
        is None
    )
    assert (
        scoped_action_coverage(coverage, provision, [mapping | {"complete_scope_keys": []}], "hash")
        is None
    )
    overlap = mapping | {
        "complete_scope_keys": [["ARTICLE:32"]],
        "parsed_references": [{"structure_key": ["ARTICLE:32"]}],
    }
    assert scoped_action_coverage(coverage, provision, [overlap], "hash") is None
