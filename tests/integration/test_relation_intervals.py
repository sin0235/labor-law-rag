import hashlib
import inspect
import json
from pathlib import Path

import pytest

from labor_law_rag.temporal import relation_intervals
from labor_law_rag.temporal.relation_intervals import (
    _classify,
    _load_reviews,
    build_relation_intervals,
)


def test_relation_intervals_accepts_shared_review_resolution_path():
    assert "review_resolution_path" in inspect.signature(build_relation_intervals).parameters


@pytest.mark.parametrize(
    "change",
    [
        {},
        {"valid_to": "2025-02-01"},
        {"source_external_id": "other"},
        {"ending_span_sha256": "bad"},
    ],
)
def test_cessation_interval_binds_identity_date_and_exact_raw(tmp_path, change):
    from labor_law_rag.temporal.relation_intervals import _official_cessation_interval

    text = "Nghị định số 122/2015/NĐ-CP hết hiệu lực kể từ ngày Nghị định này có hiệu lực thi hành."
    start = tmp_path / "start.json"
    end = tmp_path / "end.json"
    _write_json(start, {"data": {"id": "old", "docNum": "122/2015/NĐ-CP", "effFrom": "2016-01-01"}})
    _write_json(
        end,
        {
            "data": {
                "id": "new",
                "effFrom": "2017-01-01",
                "documentContent": {"content": "<p>" + text + "</p>"},
            }
        },
    )
    manifest = {
        key: {
            "artifact_id": key,
            "storage_path": str(path),
            "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
        }
        for key, path in (("old", start), ("new", end))
    }
    review = {
        "interval_artifact_key": "old",
        "ending_artifact_key": "new",
        "source_external_id": "old",
        "ending_external_id": "new",
        "source_document_number": "122/2015/NĐ-CP",
        "valid_from": "2016-01-01",
        "valid_to": "2017-01-01",
        "ending_artifact_locator": "$.data.documentContent.content.html_elements[0]",
        "ending_span_sha256": hashlib.sha256(text.encode()).hexdigest(),
    }
    if change:
        with pytest.raises(ValueError):
            _official_cessation_interval(
                review | change, {"artifact_id": "old"}, {"artifact_id": "old"}, manifest
            )
    else:
        _official_cessation_interval(
            review, {"artifact_id": "old"}, {"artifact_id": "old"}, manifest
        )


def test_verified_source_dates_do_not_hide_unresolved_transition_chain():
    relation = {"relation_type": "REFERENCES", "source_version_id": "version-1"}
    interval = {
        "valid_from": "2025-01-01",
        "valid_to": "2026-01-01",
        "start_bound_state": "KNOWN",
        "end_bound_state": "KNOWN",
    }
    assert _classify(relation, ([interval], "RECONSTRUCTION")) == "VERIFIED_SOURCE_VERSION_INTERVAL"
    assert (
        _classify(
            relation,
            ([interval | {"blocking_transition_candidate_ids": ["blocked-1"]}], "RECONSTRUCTION"),
        )
        == "SOURCE_VERSION_TRANSITION_CHAIN_UNRESOLVED"
    )


from tests.integration.catalog_fixture import catalog_v2


def test_official_document_interval_cannot_promote_causal_relation(tmp_path, monkeypatch):
    payload = {
        "data": {
            "effFrom": "2020-01-01T00:00:00",
            "effTo": "2025-01-01T00:00:00",
            "effStatus": {"name": "Hết hiệu lực toàn bộ"},
        }
    }
    artifact = tmp_path / "source.json"
    digest = _write_json(artifact, payload)
    monkeypatch.setattr(
        relation_intervals,
        "_manifest_records",
        lambda *_: {
            "source": {
                "artifact_id": "artifact",
                "storage_path": str(artifact),
                "sha256": digest,
                "source_url": "https://vbpl.vn/source",
                "locator": "$.data",
            }
        },
    )
    review = {
        "relation_id": "causal",
        "source_version_id": "version",
        "source_version_content_hash": "hash",
        "relation_temporal_decision": "NEEDS_VERIFIED_ACTION_BINDING",
        "decision_status": "VERIFIED_DIRECT_OFFICIAL_SOURCE_INTERVAL",
        "checked_artifact_keys": ["source"],
        "review_basis": "Ngày cấp văn bản không thay thế binding Action.",
        "interval_artifact_key": "source",
        "valid_from": "2020-01-01",
        "valid_to": "2025-01-01",
        "effectivity_status_value": "Hết hiệu lực toàn bộ",
        "start_bound_locator": "$.data.effFrom",
        "end_bound_locator": "$.data.effTo",
        "effectivity_status_locator": "$.data.effStatus.name",
        "start_bound_raw_value": payload["data"]["effFrom"],
        "end_bound_raw_value": payload["data"]["effTo"],
    }
    path = tmp_path / "review.json"
    _write_json(
        path,
        {
            "schema_version": 2,
            "catalog_sha256": "catalog",
            "snapshot_cutoff": "2026-08-04",
            "reviewed_at": "2026-08-10T00:00:00+00:00",
            "normative_graph_eligible": False,
            "reviews": [review],
        },
    )
    with pytest.raises(ValueError, match="causal.*Action"):
        _load_reviews(
            path,
            tmp_path / "manifest.json",
            {"snapshot_cutoff": "2026-08-04"},
            "catalog",
            {"version": {"content_hash": "hash"}},
            {"causal": {"artifact_id": "artifact", "relation_type": "AMENDS"}},
        )


def test_reference_outside_domain_does_not_require_end_bound():
    relation = {"relation_type": "REFERENCES", "source_version_id": "version"}
    interval = {
        "start_bound_state": "KNOWN",
        "valid_from": "2020-01-01",
        "end_bound_state": "UNKNOWN",
    }
    outside = {"domain_decision": "OUT_OF_SCOPE", "labor_domain_eligible": False}
    assert (
        _classify(relation, ([interval], "RECONSTRUCTION"), outside)
        == "NON_OPERATIVE_PROVENANCE_RELATION"
    )
    assert (
        _classify(
            relation, ([interval], "RECONSTRUCTION"), outside | {"domain_decision": "UNKNOWN"}
        )
        == "SOURCE_VERSION_END_UNKNOWN"
    )
    assert (
        _classify(relation | {"relation_type": "REPEALS"}, None, outside)
        == "NEEDS_VERIFIED_ACTION_BINDING"
    )


def _write_json(path: Path, value: object) -> str:
    path.write_text(json.dumps(value, ensure_ascii=False) + "\n", encoding="utf-8")
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _write_jsonl(path: Path, rows: list[dict]) -> str:
    path.write_text(
        "".join(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n" for row in rows),
        encoding="utf-8",
    )
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _rows(path: Path) -> list[dict]:
    return [
        json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()
    ]


def _fixture(tmp_path: Path) -> dict[str, Path]:
    catalog = tmp_path / "catalog.json"
    catalog_sha = _write_json(
        catalog,
        catalog_v2(
            {
                "schema_version": 1,
                "snapshot_cutoff": "2026-08-04",
                "sources": {
                    "vbpl": {
                        "source_url": "https://vbpl.vn/",
                        "access": "public",
                        "license": "not_declared",
                        "allowed_hosts": ["vbpl.vn"],
                        "limitations": [],
                    }
                },
                "artifacts": [
                    {
                        "artifact_key": "vbpl-test-record",
                        "source": "vbpl",
                        "url": "https://vbpl.vn/test",
                    }
                ],
            }
        ),
    )
    directories = {
        name: tmp_path / name
        for name in ("relations", "reconstruction", "promotion", "scope", "boundary", "out")
    }
    for directory in directories.values():
        directory.mkdir()

    relations = [
        {
            "relation_id": "relation-reference-known",
            "source_entity_type": "DOCUMENT",
            "source_entity_id": "document-source",
            "target_entity_type": "DOCUMENT",
            "target_entity_id": "document-target",
            "relation_type": "REFERENCES",
            "source_version_id": "version-known",
            "source_version_content_hash": "hash-known",
            "verification_status": "SOURCE_SPAN_VERIFIED_TEMPORAL_UNRESOLVED",
            "normative_graph_eligible": False,
            "normative_gold_eligible": False,
        },
        {
            "relation_id": "relation-amend",
            "relation_type": "AMENDS",
            "source_version_id": "version-known",
            "source_version_content_hash": "hash-known",
            "verification_status": "SOURCE_SPAN_VERIFIED_TEMPORAL_UNRESOLVED",
            "normative_graph_eligible": False,
            "normative_gold_eligible": False,
        },
        {
            "relation_id": "relation-action",
            "relation_type": "REPEALS",
            "verified_action_id": "action-1",
            "verification_status": "VERIFIED_ACTION_BACKED_RELATION",
            "normative_graph_eligible": False,
            "normative_gold_eligible": False,
        },
        {
            "relation_id": "relation-reference-unknown",
            "relation_type": "REFERENCES",
            "source_version_id": "version-unknown",
            "source_version_content_hash": "hash-unknown",
            "verification_status": "SOURCE_SPAN_VERIFIED_TEMPORAL_UNRESOLVED",
            "normative_graph_eligible": False,
            "normative_gold_eligible": False,
        },
        {
            "relation_id": "relation-no-version",
            "relation_type": "DETAILS_OR_GUIDES",
            "verification_status": "SOURCE_SPAN_VERIFIED_TEMPORAL_UNRESOLVED",
            "normative_graph_eligible": False,
            "normative_gold_eligible": False,
        },
    ]
    relation_sha = _write_jsonl(
        directories["relations"] / "source_verified_domain_relations.jsonl", relations
    )
    _write_json(
        directories["relations"] / "run.json",
        {
            "status": "SUCCEEDED",
            "catalog_sha256": catalog_sha,
            "snapshot_cutoff": "2026-08-04",
            "inputs": {},
            "output_sha256": {"source_verified_domain_relations.jsonl": relation_sha},
        },
    )

    versions = [
        {"version_id": "version-known", "content_hash": "hash-known"},
        {"version_id": "version-unknown", "content_hash": "hash-unknown"},
    ]
    reconstruction_intervals = [
        {
            "interval_id": "base-known",
            "version_id": "version-known",
            "valid_from": None,
            "valid_to": None,
            "start_bound_state": "UNKNOWN",
            "end_bound_state": "UNKNOWN",
        },
        {
            "interval_id": "base-unknown",
            "version_id": "version-unknown",
            "valid_from": None,
            "valid_to": None,
            "start_bound_state": "UNKNOWN",
            "end_bound_state": "UNKNOWN",
        },
    ]
    reconstruction_sha = _write_jsonl(
        directories["reconstruction"] / "effectivity_intervals.jsonl",
        reconstruction_intervals,
    )
    versions_sha = _write_jsonl(
        directories["reconstruction"] / "provision_versions.jsonl", versions
    )
    relation_run_path = directories["relations"] / "run.json"
    relation_run = json.loads(relation_run_path.read_text())
    relation_run["inputs"]["reconstruction_provision_versions.jsonl"] = versions_sha
    _write_json(relation_run_path, relation_run)
    _write_json(
        directories["reconstruction"] / "run.json",
        {
            "status": "SUCCEEDED",
            "catalog_sha256": catalog_sha,
            "snapshot_cutoff": "2026-08-04",
            "inputs": {},
            "output_sha256": {
                "effectivity_intervals.jsonl": reconstruction_sha,
                "provision_versions.jsonl": versions_sha,
            },
        },
    )

    promoted = [
        {
            "interval_id": "promoted-known",
            "version_id": "version-known",
            "valid_from": "2020-01-01",
            "valid_to": "2025-01-01",
            "start_bound_state": "KNOWN",
            "end_bound_state": "KNOWN",
        },
        {
            "interval_id": "promoted-unknown",
            "version_id": "version-unknown",
            "valid_from": "2020-01-01",
            "valid_to": None,
            "start_bound_state": "KNOWN",
            "end_bound_state": "UNKNOWN",
        },
    ]
    promotion_sha = _write_jsonl(
        directories["promotion"] / "normative_effectivity_intervals.jsonl", promoted
    )
    _write_json(
        directories["promotion"] / "run.json",
        {
            "status": "SUCCEEDED",
            "catalog_sha256": catalog_sha,
            "snapshot_cutoff": "2026-08-04",
            "inputs": {"reconstruction_effectivity_intervals.jsonl": reconstruction_sha},
            "output_sha256": {"normative_effectivity_intervals.jsonl": promotion_sha},
        },
    )

    scope_sha = _write_jsonl(
        directories["scope"] / "domain_normative_effectivity_intervals.jsonl", promoted
    )
    scope_provisions_sha = _write_jsonl(
        directories["scope"] / "provision_domain_decisions.jsonl", []
    )
    _write_json(
        directories["scope"] / "run.json",
        {
            "status": "SUCCEEDED",
            "catalog_sha256": catalog_sha,
            "snapshot_cutoff": "2026-08-04",
            "inputs": {"promotion_normative_effectivity_intervals.jsonl": promotion_sha},
            "output_sha256": {
                "domain_normative_effectivity_intervals.jsonl": scope_sha,
                "provision_domain_decisions.jsonl": scope_provisions_sha,
            },
        },
    )
    boundary_sha = _write_jsonl(
        directories["boundary"] / "boundary_normative_effectivity_intervals.jsonl", []
    )
    domain_temporal_sha = _write_jsonl(
        directories["boundary"] / "domain_temporal_effectivity_intervals.jsonl", promoted
    )
    boundary_provisions_sha = _write_jsonl(
        directories["boundary"] / "boundary_provision_domain_decisions.jsonl", []
    )
    _write_json(
        directories["boundary"] / "run.json",
        {
            "status": "SUCCEEDED",
            "catalog_sha256": catalog_sha,
            "snapshot_cutoff": "2026-08-04",
            "inputs": {
                "promotion_normative_effectivity_intervals.jsonl": promotion_sha,
                "domain_scope_normative_intervals.jsonl": scope_sha,
                "domain_source_verified_relations.jsonl": relation_sha,
            },
            "output_sha256": {
                "boundary_normative_effectivity_intervals.jsonl": boundary_sha,
                "domain_temporal_effectivity_intervals.jsonl": domain_temporal_sha,
                "boundary_provision_domain_decisions.jsonl": boundary_provisions_sha,
            },
        },
    )
    return {"catalog": catalog, **directories}


def _build(paths: dict[str, Path]) -> dict:
    return build_relation_intervals(
        paths["catalog"],
        paths["relations"],
        paths["reconstruction"],
        paths["promotion"],
        paths["scope"],
        paths["boundary"],
        paths["out"],
    )


def test_relation_intervals_fail_closed_and_do_not_copy_target_interval(tmp_path):
    paths = _fixture(tmp_path)
    run = _build(paths)
    decisions = {
        row["relation_id"]: row for row in _rows(paths["out"] / "relation_interval_decisions.jsonl")
    }

    assert run["counts"]["relation_interval_decisions"] == 5
    assert run["counts"]["normative_domain_relations"] == 1
    known = decisions["relation-reference-known"]
    assert known["relation_temporal_decision"] == "VERIFIED_SOURCE_VERSION_INTERVAL"
    assert (known["valid_from"], known["valid_to"]) == ("2020-01-01", "2025-01-01")
    assert known["normative_graph_eligible"] is True
    assert decisions["relation-amend"]["relation_temporal_decision"] == (
        "NEEDS_VERIFIED_ACTION_BINDING"
    )
    assert decisions["relation-action"]["relation_temporal_decision"] == "ACTION_PATH_ONLY"
    assert decisions["relation-reference-unknown"]["relation_temporal_decision"] == (
        "SOURCE_VERSION_END_UNKNOWN"
    )
    assert decisions["relation-no-version"]["relation_temporal_decision"] == (
        "NON_OPERATIVE_PROVENANCE_RELATION"
    )
    assert all(
        row["normative_graph_eligible"] is False
        for key, row in decisions.items()
        if key != "relation-reference-known"
    )


def test_transition_chain_queue_preserves_known_bounds_and_blocking_ids(tmp_path):
    paths = _fixture(tmp_path)
    interval_path = paths["boundary"] / "domain_temporal_effectivity_intervals.jsonl"
    intervals = _rows(interval_path)
    intervals[0]["blocking_transition_candidate_ids"] = ["blocked-1", "blocked-2"]
    digest = _write_jsonl(interval_path, intervals)
    run_path = paths["boundary"] / "run.json"
    boundary_run = json.loads(run_path.read_text())
    boundary_run["output_sha256"][interval_path.name] = digest
    _write_json(run_path, boundary_run)

    run = _build(paths)
    queue = {
        row["relation_id"]: row
        for row in _rows(paths["out"] / "relation_temporal_review_queue.jsonl")
    }
    blocked = queue["relation-reference-known"]
    assert blocked["relation_temporal_decision"] == "SOURCE_VERSION_TRANSITION_CHAIN_UNRESOLVED"
    assert blocked["review_status"] == "UNREVIEWED"
    assert blocked["manual_review_priority"] == "HIGH"
    assert blocked["manual_review_focus"] == "RESOLVE_SOURCE_TRANSITION_CHAIN"
    assert blocked["blocking_transition_candidate_ids"] == ["blocked-1", "blocked-2"]
    assert blocked["source_interval_start_bound_state"] == "KNOWN"
    assert blocked["source_interval_end_bound_state"] == "KNOWN"
    assert blocked["valid_from"] is None and blocked["valid_to"] is None
    assert blocked["normative_graph_eligible"] is False
    assert run["counts"]["normative_domain_relations"] == 0
    assert queue["relation-reference-unknown"]["relation_temporal_decision"] == (
        "SOURCE_VERSION_END_UNKNOWN"
    )


def test_relation_intervals_reject_stale_checksum_and_duplicate_relation(tmp_path):
    paths = _fixture(tmp_path)
    relation_path = paths["relations"] / "source_verified_domain_relations.jsonl"
    relation_path.write_text(relation_path.read_text(encoding="utf-8") + "\n", encoding="utf-8")
    with pytest.raises(ValueError, match="unverified input"):
        _build(paths)

    rows = _rows(relation_path)
    rows = [row for row in rows if row]
    rows.append(rows[0])
    checksum = _write_jsonl(relation_path, rows)
    relation_run_path = paths["relations"] / "run.json"
    relation_run = json.loads(relation_run_path.read_text(encoding="utf-8"))
    relation_run["output_sha256"]["source_verified_domain_relations.jsonl"] = checksum
    _write_json(relation_run_path, relation_run)
    boundary_run_path = paths["boundary"] / "run.json"
    boundary_run = json.loads(boundary_run_path.read_text(encoding="utf-8"))
    boundary_run["inputs"]["domain_source_verified_relations.jsonl"] = checksum
    _write_json(boundary_run_path, boundary_run)
    with pytest.raises(ValueError, match="source relation có relation_id thiếu hoặc trùng"):
        _build(paths)


def test_relation_intervals_reject_stale_source_version_binding(tmp_path):
    paths = _fixture(tmp_path)
    relation_path = paths["relations"] / "source_verified_domain_relations.jsonl"
    rows = _rows(relation_path)
    rows[0]["source_version_content_hash"] = "stale-hash"
    checksum = _write_jsonl(relation_path, rows)

    relation_run_path = paths["relations"] / "run.json"
    relation_run = json.loads(relation_run_path.read_text(encoding="utf-8"))
    relation_run["output_sha256"]["source_verified_domain_relations.jsonl"] = checksum
    _write_json(relation_run_path, relation_run)

    boundary_run_path = paths["boundary"] / "run.json"
    boundary_run = json.loads(boundary_run_path.read_text(encoding="utf-8"))
    boundary_run["inputs"]["domain_source_verified_relations.jsonl"] = checksum
    _write_json(boundary_run_path, boundary_run)

    with pytest.raises(ValueError, match="source version binding không khớp"):
        _build(paths)


def test_relation_intervals_only_retain_bound_versions(tmp_path, monkeypatch):
    paths = _fixture(tmp_path)
    calls = []
    original = relation_intervals._load_selected

    def tracked_load(path, key, selected=None):
        calls.append((Path(path).name, key, selected))
        return original(path, key, selected)

    monkeypatch.setattr(relation_intervals, "_load_selected", tracked_load)
    _build(paths)

    selected_calls = [
        selected
        for name, key, selected in calls
        if key == "version_id" and name.endswith("effectivity_intervals.jsonl")
    ]
    assert selected_calls
    assert all(selected == {"version-known", "version-unknown"} for selected in selected_calls)


def test_multiple_or_conflicting_source_intervals_remain_ineligible():
    relation = {
        "relation_id": "relation-1",
        "relation_type": "REFERENCES",
        "source_version_id": "version-1",
        "verification_status": "SOURCE_SPAN_VERIFIED_TEMPORAL_UNRESOLVED",
    }
    multiple = (
        [
            {
                "valid_from": "2020-01-01",
                "valid_to": "2021-01-01",
                "start_bound_state": "KNOWN",
                "end_bound_state": "KNOWN",
            },
            {
                "valid_from": "2022-01-01",
                "valid_to": None,
                "start_bound_state": "KNOWN",
                "end_bound_state": "UNKNOWN",
            },
        ],
        "TRANSITION_PROMOTION",
    )
    conflict = (
        [
            {
                "valid_from": None,
                "valid_to": None,
                "start_bound_state": "CONFLICT",
                "end_bound_state": "UNKNOWN",
            }
        ],
        "RECONSTRUCTION",
    )

    assert _classify(relation, multiple) == "SOURCE_VERSION_INTERVAL_CONFLICT"
    assert _classify(relation, conflict) == "SOURCE_VERSION_INTERVAL_CONFLICT"


def test_schema_v2_can_audit_relation_without_source_version(tmp_path, monkeypatch):
    artifact = tmp_path / "source.json"
    artifact.write_text("{}", encoding="utf-8")
    artifact_sha = hashlib.sha256(artifact.read_bytes()).hexdigest()
    monkeypatch.setattr(
        relation_intervals,
        "_manifest_records",
        lambda *_: {
            "vbpl-source-record": {
                "artifact_id": "artifact-source",
                "storage_path": str(artifact),
                "sha256": artifact_sha,
                "source_url": "https://vbpl.vn/source",
                "locator": "$.data",
            }
        },
    )
    reviews = tmp_path / "reviews.json"
    _write_json(
        reviews,
        {
            "schema_version": 2,
            "snapshot_cutoff": "2026-08-04",
            "catalog_sha256": "catalog-sha",
            "reviewed_at": "2026-08-10T00:00:00+00:00",
            "normative_graph_eligible": False,
            "normative_gold_eligible": False,
            "reviews": [
                {
                    "relation_id": "relation-no-version",
                    "source_version_id": None,
                    "source_version_content_hash": None,
                    "relation_temporal_decision": "NO_SOURCE_VERSION_BINDING",
                    "decision_status": "REVIEWED_NO_DIRECT_INTERVAL_FOUND",
                    "checked_artifact_keys": ["vbpl-source-record"],
                    "review_basis": "Đã kiểm tra nguồn nhưng chưa có binding duy nhất.",
                }
            ],
        },
    )

    loaded = _load_reviews(
        reviews,
        tmp_path / "manifest.json",
        {
            "snapshot_cutoff": "2026-08-04",
            "artifacts": [
                {
                    "artifact_key": "vbpl-source-record",
                    "url": "https://vbpl.vn/source",
                }
            ],
        },
        "catalog-sha",
        {},
        {"relation-no-version": {"artifact_id": "artifact-source"}},
    )

    assert loaded["relation-no-version"]["source_version_id"] is None


def test_provenance_relations_without_source_version_are_non_operative():
    for relation_type in ("REFERENCES", "DETAILS_OR_GUIDES"):
        assert _classify({"relation_type": relation_type}, None) == (
            "NON_OPERATIVE_PROVENANCE_RELATION"
        )
