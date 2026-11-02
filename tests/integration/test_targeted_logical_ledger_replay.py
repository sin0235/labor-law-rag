"""Kiểm tra driver đối chiếu ledger chỉ đọc logical corpus mới."""

from __future__ import annotations

import hashlib
import importlib.util
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = (
    ROOT / "artifacts/runs/expand/ledger_minimize_2026-10-13/" / "targeted_logical_ledger_replay.py"
)
if not SCRIPT.exists():
    pytest.skip(
        "driver nằm ở artifacts/runs (ngoài Git, không có trong CI)", allow_module_level=True
    )
SPEC = importlib.util.spec_from_file_location("targeted_logical_ledger_replay", SCRIPT)
assert SPEC is not None and SPEC.loader is not None
REPLAY = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(REPLAY)


def _ledger() -> list[dict]:
    counts = {
        "RELATION_SOURCE_OR_TIME_PROOF_MISSING": 63,
        "UPSTREAM_TRANSITION_CHAIN_UNRESOLVED": 28,
        "ASSERTED_BY_SOURCE_CONTENT_UNVERIFIED": 14,
        "ACTION_SOURCE_BINDING_UNRESOLVED": 7,
        "ADDED_IDENTITY_BINDING_UNRESOLVED": 3,
        "VERSION_IDENTITY_MISSING": 3,
        "RELATION_ENDPOINT_OR_BINDING_MISSING": 2,
    }
    rows = []
    for reason, count in counts.items():
        for index in range(count):
            row = {"reason": reason, "record_id": f"{reason}:{index}"}
            if reason == "ASSERTED_BY_SOURCE_CONTENT_UNVERIFIED" and index == 0:
                row["unit_id"] = "logical-unit:proof"
            rows.append(row)
    return rows


def _corpus(root: Path, unit: dict) -> None:
    logical_path = root / "logical_units/logical_retrieval_units.jsonl"
    logical_path.parent.mkdir(parents=True)
    data = (json.dumps(unit, ensure_ascii=False) + "\n").encode("utf-8")
    logical_path.write_bytes(data)
    (root / "manifest.json").write_text(
        json.dumps(
            {
                "schema_version": "expand-corpus.v2",
                "namespace": "expand",
                "snapshot_cutoff": "2026-09-04",
                "status": "EXPORTED_VERIFIED",
                "publication_semantics": "BYTE_PRESERVING_EXPORT_NOT_LEGAL_CERTIFICATION",
                "files": {
                    "logical_units/logical_retrieval_units.jsonl": {
                        "sha256": hashlib.sha256(data).hexdigest(),
                        "size_bytes": len(data),
                    }
                },
            }
        ),
        encoding="utf-8",
    )


def _verified_unit() -> dict:
    text = "Điều 1. Nội dung nguồn."
    text_hash = hashlib.sha256(text.encode("utf-8")).hexdigest()
    return {
        "unit_id": "logical-unit:proof",
        "source_entity_type": "PROVISION_VERSION",
        "source_entity_id": "provision-version:source",
        "text_raw": text,
        "provenance": {
            "artifact_id": "artifact:source",
            "artifact_sha256": "a" * 64,
            "source_content_hash": "b" * 64,
            "source_locator": "$.html[0]",
        },
        "source_content_verification": {
            "status": "SOURCE_CONTENT_VERIFIED",
            "artifact_id": "artifact:source",
            "artifact_sha256": "a" * 64,
            "source_content_sha256": "b" * 64,
            "version_content_sha256": text_hash,
            "source_locator": "$.html[0]",
            "source_element_indexes": [0],
            "verification_basis": "VALIDATED_STRUCTURE_STAGE_BINDING",
        },
        "temporal": {"blocking_transition_candidate_ids": []},
    }


def test_targeted_replay_checks_fresh_manifest_and_keeps_scope_logical_only(tmp_path):
    corpus = tmp_path / "offline"
    _corpus(corpus, _verified_unit())
    ledger_path = tmp_path / "ledger.jsonl"
    ledger_path.write_text("".join(json.dumps(row) + "\n" for row in _ledger()), encoding="utf-8")

    result = REPLAY.replay_logical_ledger(corpus, ledger_path)

    assert result["summary"]["ledger_rows"] == 120
    assert result["summary"]["fresh_logical_units"] == 1
    assert result["summary"]["logical_units"]["manifest_file_count"] == 1
    assert result["summary"]["graph_replay_performed"] is False
    assert result["summary"]["labels_promoted"] == 0
    proof_row = next(
        row
        for row in result["rows"]
        if row["historical_record"].get("unit_id") == "logical-unit:proof"
    )
    assert proof_row["logical_evidence_status"] == "PROOF_SELF_CONSISTENT_WITH_UNIT"
    assert proof_row["fresh_logical_unit_evidence"]["source_content_proof_status"] == (
        "SOURCE_CONTENT_VERIFIED"
    )
    assert (
        proof_row["fresh_logical_unit_evidence"]["text_raw_sha256"]
        == hashlib.sha256(_verified_unit()["text_raw"].encode("utf-8")).hexdigest()
    )
    assert all(row["graph_replay_performed"] is False for row in result["rows"])


def test_targeted_replay_fails_closed_on_logical_member_checksum_change(tmp_path):
    corpus = tmp_path / "offline"
    _corpus(corpus, _verified_unit())
    member = corpus / "logical_units/logical_retrieval_units.jsonl"
    member.write_text(member.read_text(encoding="utf-8") + "{}\n", encoding="utf-8")
    ledger_path = tmp_path / "ledger.jsonl"
    ledger_path.write_text("".join(json.dumps(row) + "\n" for row in _ledger()), encoding="utf-8")

    with pytest.raises(ValueError, match="logical member checksum mismatch"):
        REPLAY.replay_logical_ledger(corpus, ledger_path)


def test_targeted_replay_does_not_fall_back_when_final_corpus_is_missing(tmp_path):
    ledger_path = tmp_path / "ledger.jsonl"
    ledger_path.write_text("".join(json.dumps(row) + "\n" for row in _ledger()), encoding="utf-8")

    with pytest.raises(ValueError, match="final corpus chưa sẵn"):
        REPLAY.replay_logical_ledger(tmp_path / "missing-final", ledger_path)
