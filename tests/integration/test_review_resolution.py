import hashlib
import json
from pathlib import Path

import pytest

from labor_law_rag.temporal.normative_closure import _REVIEW_APPLICATION_OUTPUTS
from labor_law_rag.temporal.review_resolution import (
    CASE_OWNERS,
    STATUS_CONTRACTS,
    TERMINAL_DECISIONS,
    ReviewResolutionError,
    load_resolution,
)


def _write_resolution_fixture(tmp_path: Path, *, mutation: str | None = None) -> Path:
    resolution_dir = tmp_path / "resolution"
    resolution_dir.mkdir()
    path = resolution_dir / "review_resolution.jsonl"
    row = {
        "review_case_id": "CASE-1",
        "case_type": "TRANSITION_CHAIN",
        "case_checksum": "a" * 64,
        "final_decision": "KEEP_UNKNOWN",
        "decision_basis": "Bằng chứng chưa đủ để mở đường normative.",
        "decided_at": "2026-09-25T10:00:00+00:00",
        "reviewers": ["Trần Phúc Toàn"],
    }
    rows = [row]
    if mutation == "duplicate":
        rows.append(dict(row))
    if mutation == "unknown_type":
        rows[0] = {**row, "case_type": "UNKNOWN_CASE"}
    path.write_text(
        "".join(json.dumps(value, ensure_ascii=False) + "\n" for value in rows),
        encoding="utf-8",
    )
    output_hash = hashlib.sha256(path.read_bytes()).hexdigest()
    run = {
        "status": "SUCCEEDED",
        "snapshot_cutoff": "2026-09-04",
        "catalog_sha256": "a" * 64,
        "counts": {
            "pending_cases": 0,
            "unresolved_disagreements": 0,
            "expansion_required": 0,
        },
        "output_sha256": {path.name: output_hash},
    }
    if mutation == "wrong_hash":
        run["output_sha256"][path.name] = "b" * 64
    if mutation == "wrong_snapshot":
        run["snapshot_cutoff"] = "2026-09-05"
    (resolution_dir / "run.json").write_text(json.dumps(run), encoding="utf-8")
    return path


def test_every_review_case_has_one_owner_and_terminal_decision():
    expected = {
        "ADJUDICATION_CONFLICT",
        "ADJUDICATION_SOURCE_GAP",
        "BASE_RULE_AUDIT",
        "PROVISION_TARGET",
        "RECONSTRUCTION_END_BOUND",
        "TRANSITION_CHAIN",
        "TRANSITION_PROMOTION",
        "DOMAIN_TRANSITION",
        "DOMAIN_SCOPE",
        "DOMAIN_SCOPE_END_BOUND",
        "BOUNDARY_END_BOUND",
        "DOMAIN_RELATION_SOURCE",
        "RELATION_TEMPORAL",
        "SOURCE_COVERAGE",
    }
    assert set(CASE_OWNERS) == expected
    assert set(TERMINAL_DECISIONS) == expected
    assert all(isinstance(owner, str) and owner for owner in CASE_OWNERS.values())
    assert all(decisions for decisions in TERMINAL_DECISIONS.values())
    assert all(
        contract.owner and contract.terminal_values for contract in STATUS_CONTRACTS.values()
    )


def test_closure_application_mapping_uses_the_single_owner_registry():
    assert set(_REVIEW_APPLICATION_OUTPUTS) == set(CASE_OWNERS)
    assert all(
        CASE_OWNERS[case_type] == stage
        for case_type, (stage, _) in _REVIEW_APPLICATION_OUTPUTS.items()
    )


@pytest.mark.parametrize("mutation", ["duplicate", "unknown_type", "wrong_hash", "wrong_snapshot"])
def test_resolution_loader_rejects_untrusted_bundle(tmp_path: Path, mutation: str):
    path = _write_resolution_fixture(tmp_path, mutation=mutation)
    with pytest.raises(ReviewResolutionError):
        load_resolution(path, snapshot_cutoff="2026-09-04", catalog_sha256="a" * 64)
