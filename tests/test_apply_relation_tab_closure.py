"""Chứng nhận đóng theo tab Lược đồ chỉ mở unit trực tiếp của văn bản đạt và phải qua gate Eligible."""

import hashlib

import pytest

from scripts.corpus_tools.apply_relation_tab_closure import BASIS, certified_documents, patch_unit

CUTOFF = "2026-09-04"
HEADER = (
    "[DOCUMENT] 12/2020/ND-CP — Nghị định\n[STRUCTURE] ARTICLE:1\n[UNIT_TYPE] PROVISION_VERSION\n"
    "[VALID_FROM] 2020-01-01\n[VALID_TO] UNKNOWN\n[START_BOUND_STATE] KNOWN\n[END_BOUND_STATE] UNKNOWN"
)


def _manifest_row(**changes):
    row = {
        "external_id": "111",
        "document_number": "12/2020/ND-CP",
        "url": "https://vbpl.vn/van-ban/chi-tiet/111?tabs=luoc-do",
        "retrieved_at": "2026-11-02T00:00:00Z",
        "sha256": "a" * 64,
        "status_on_page": "Còn hiệu lực",
        "incoming_partial_expiry": 0,
        "incoming_full_expiry": 0,
        "incoming_correction": 0,
        "incoming_suspension": 0,
        "incoming_pause_or_extension": 0,
        "rule_no_incoming": True,
    }
    return row | changes


def _unit(**changes):
    text = HEADER + "\n[STRUCTURAL_CONTEXT]\nĐiều 1"
    unit = {
        "unit_id": "u1",
        "unit_type": "PROVISION_VERSION",
        "snapshot_cutoff": CUTOFF,
        "context_header": HEADER,
        "retrieval_text": text,
        "content_hash": hashlib.sha256(text.encode()).hexdigest(),
        "normative_retrieval_eligible": False,
        "provenance": {"artifact_key": "vbpl-111-record", "artifact_id": "art-1"},
        "temporal": {
            "legal_interval": {
                "valid_from": "2020-01-01",
                "valid_to": None,
                "start_bound_state": "KNOWN",
                "end_bound_state": "UNKNOWN",
                "verification_status": "PARTIAL_START_VERIFIED_END_UNKNOWN",
            },
            "normative_temporal_query_eligible": False,
            "blocking_transition_candidate_ids": [],
        },
    }
    return unit | changes


def _docs(**changes):
    return certified_documents({"documents": [_manifest_row(**changes)]})


def test_patch_rewrites_header_hash_and_closure_fields():
    patched = patch_unit(_unit(), _docs(), "m" * 64, CUTOFF)
    assert patched is not None
    assert patched["temporal"]["closure_basis"] == BASIS
    assert "[VALID_TO] OPEN_ENDED_VERIFIED" in patched["retrieval_text"]
    assert patched["retrieval_text"].endswith("Điều 1")
    assert patched["content_hash"] == hashlib.sha256(patched["retrieval_text"].encode()).hexdigest()
    assert patched["context_header"].endswith("[END_BOUND_STATE] OPEN_ENDED_VERIFIED")
    assert patched["normative_retrieval_eligible"] is True
    assert patched["temporal"]["normative_temporal_query_eligible"] is True
    assert patched["temporal"]["closure_verified_through"] == CUTOFF


@pytest.mark.parametrize(
    "unit",
    [
        _unit(provenance={"artifact_key": "vbpl-999-record", "artifact_id": "art-9"}),
        _unit(provenance={"artifact_key": "amending-doc", "artifact_id": "art-2"}),
        _unit(unit_type="LEGISLATIVE_ACTION"),
    ],
)
def test_units_outside_the_certified_scope_are_left_alone(unit):
    assert patch_unit(unit, _docs(), "m" * 64, CUTOFF) is None


def test_conflict_and_known_intervals_are_not_opened():
    unit = _unit()
    unit["temporal"]["legal_interval"]["verification_status"] = "CONFLICT"
    assert patch_unit(unit, _docs(), "m" * 64, CUTOFF) is None


def test_inconsistent_manifest_row_is_rejected():
    with pytest.raises(ValueError):
        _docs(incoming_full_expiry=1)


def test_document_number_mismatch_stops_the_run():
    with pytest.raises(ValueError):
        patch_unit(_unit(), _docs(document_number="99/2000/ND-CP"), "m" * 64, CUTOFF)
