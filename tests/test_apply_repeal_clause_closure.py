"""Đóng hiệu lực theo điều khoản bãi bỏ chỉ đổi unit trong phạm vi luật vá và giữ dấu vết mâu thuẫn với VBPL."""

import hashlib
import json

import pytest

from scripts.corpus_tools.apply_repeal_clause_closure import (
    apply,
    in_scope,
    patch_unit,
    resolve_sources,
    rule_for,
    vbpl_record,
)

CUTOFF = "2021-02-01"
BASIS = "REPEAL_CLAUSE_IN_CORPUS_OVER_VBPL_STATUS"
RULE = {
    "rule_id": "r1",
    "source_document": "145/2020/NĐ-CP",
    "source_structure_suffix": ["ARTICLE:114", "CLAUSE:2", "POINT:b"],
    "source_text_must_contain": ["05/2015/NĐ-CP"],
    "source_parent_structure_suffix": ["ARTICLE:114", "CLAUSE:2"],
    "parent_text_must_contain": ["hết hiệu lực thi hành"],
    "cutoff": CUTOFF,
    "target_document": "05/2015/NĐ-CP",
    "scope": "WHOLE_DOCUMENT",
}
EVIDENCE = {
    "source_unit_id": "src",
    "source_text_sha256": "b" * 64,
    "source_artifact_id": "art-src",
    "source_locator": "$.x[1]",
}
RECORD = {
    "storage_path": "raw.json",
    "artifact_sha256": "c" * 64,
    "eff_status": "Còn hiệu lực",
    "eff_to": None,
}


def _unit(
    unit_id="u1",
    document="05/2015/NĐ-CP",
    structure="CHAPTER:IV > ARTICLE:21",
    valid_from="2015-03-01",
    valid_to=None,
    status="PARTIAL_START_VERIFIED_END_UNKNOWN",
    text="Điều 21",
    provenance=None,
):
    end_state = "KNOWN" if valid_to else "UNKNOWN"
    header = (
        f"[DOCUMENT] {document} — Văn bản\n[STRUCTURE] {structure}\n[UNIT_TYPE] PROVISION_VERSION\n"
        f"[VALID_FROM] {valid_from}\n[VALID_TO] {valid_to or 'UNKNOWN'}\n[START_BOUND_STATE] KNOWN\n"
        f"[END_BOUND_STATE] {end_state}"
    )
    retrieval = header + "\n[TEXT] " + text
    return {
        "unit_id": unit_id,
        "unit_type": "PROVISION_VERSION",
        "context_header": header,
        "retrieval_text": retrieval,
        "text_raw": text,
        "content_hash": hashlib.sha256(retrieval.encode()).hexdigest(),
        "normative_retrieval_eligible": bool(valid_to),
        "provenance": provenance or {},
        "temporal": {
            "legal_interval": {
                "valid_from": valid_from,
                "valid_to": valid_to,
                "start_bound_state": "KNOWN",
                "end_bound_state": end_state,
                "verification_status": status,
            },
            "normative_temporal_query_eligible": bool(valid_to),
            "blocking_transition_candidate_ids": [],
        },
    }


def _patch(unit, rule=RULE):
    return patch_unit(unit, rule, EVIDENCE, RECORD, BASIS, "d" * 64)


def test_unknown_end_is_closed_with_evidence_and_header_rewritten():
    patched, change = _patch(_unit())
    assert change == "UNKNOWN_END_CLOSED"
    assert patched is not None
    interval = patched["temporal"]["legal_interval"]
    assert (interval["valid_to"], interval["end_bound_state"]) == (CUTOFF, "KNOWN")
    assert interval["verification_status"] == "VERIFIED_BOUNDED"
    assert f"[VALID_TO] {CUTOFF}\n" in patched["retrieval_text"]
    assert patched["context_header"].endswith("[END_BOUND_STATE] KNOWN")
    assert patched["retrieval_text"].endswith("[TEXT] Điều 21")
    assert patched["content_hash"] == hashlib.sha256(patched["retrieval_text"].encode()).hexdigest()
    assert patched["normative_retrieval_eligible"] is True
    evidence = patched["temporal"]["closure_evidence"]
    assert evidence["source_conflict"] is True
    assert evidence["vbpl_record"]["eff_status"] == "Còn hiệu lực"
    assert evidence["previous_interval"]["valid_to"] is None


def test_bounded_end_after_cutoff_is_shortened_and_earlier_end_is_kept():
    late = _unit(valid_to="2022-01-01", status="VERIFIED_BOUNDED")
    patched, change = _patch(late)
    assert change == "BOUNDED_END_SHORTENED"
    assert patched is not None
    assert patched["temporal"]["legal_interval"]["valid_to"] == CUTOFF
    assert patched["normative_retrieval_eligible"] is True
    blocked = _unit(valid_to="2022-01-01", status="VERIFIED_BOUNDED")
    blocked["normative_retrieval_eligible"] = False
    blocked["temporal"]["normative_temporal_query_eligible"] = False
    patched, _ = _patch(blocked)
    assert patched is not None
    assert patched["normative_retrieval_eligible"] is False
    assert patched["temporal"]["normative_temporal_query_eligible"] is False
    early = _unit(valid_to="2018-12-15", status="VERIFIED_BOUNDED")
    assert _patch(early) == (None, "ALREADY_ENDS_BY_CUTOFF")


def test_conflict_blocking_and_late_start_units_are_left_alone():
    assert _patch(_unit(status="CONFLICT"))[0] is None
    blocked = _unit()
    blocked["temporal"]["blocking_transition_candidate_ids"] = ["t1"]
    assert _patch(blocked) == (None, "BLOCKING_TRANSITION")
    assert _patch(_unit(valid_from=CUTOFF)) == (None, "STARTS_AT_OR_AFTER_CUTOFF")


def test_structure_scope_only_matches_listed_branches():
    rule = RULE | {
        "target_document": "71/2006/QH11",
        "scope": "STRUCTURE",
        "target_structure_any": [["CHAPTER:V"], ["CHAPTER:VI", "SECTION:3"], ["ARTICLE:125"]],
    }
    assert in_scope(
        _unit(document="71/2006/QH11", structure="CHAPTER:V > ARTICLE:81 > CLAUSE:1"), rule
    )
    assert in_scope(_unit(document="71/2006/QH11", structure="CHAPTER:VIII > ARTICLE:125"), rule)
    assert not in_scope(
        _unit(document="71/2006/QH11", structure="CHAPTER:VI > SECTION:1 > ARTICLE:90"), rule
    )
    assert not in_scope(_unit(document="05/2015/NĐ-CP", structure="CHAPTER:V > ARTICLE:1"), rule)


def _sources(point_text="Nghị định số 05/2015/NĐ-CP ngày 12 tháng 01 năm 2015", valid_from=CUTOFF):
    return [
        _unit(
            "p",
            "145/2020/NĐ-CP",
            "CHAPTER:XI > ARTICLE:114 > CLAUSE:2",
            valid_from,
            text="Kể từ ngày Nghị định này có hiệu lực thi hành, các văn bản sau hết hiệu lực thi hành:",
        ),
        _unit(
            "s",
            "145/2020/NĐ-CP",
            "CHAPTER:XI > ARTICLE:114 > CLAUSE:2 > POINT:b",
            valid_from,
            text=point_text,
        ),
    ]


def test_non_vbpl_raw_records_missing_status_instead_of_conflict(tmp_path):
    raw = tmp_path / "data/raw/congbao/x.bin"
    raw.parent.mkdir(parents=True)
    raw.write_bytes(b"%PDF-1.4")
    provenance = {
        "storage_path": "data/raw/congbao/x.bin",
        "artifact_sha256": hashlib.sha256(raw.read_bytes()).hexdigest(),
    }
    record = vbpl_record(_unit(provenance=provenance), tmp_path, {})
    assert record["vbpl_status_available"] is False
    patched, _ = patch_unit(_unit(), RULE, EVIDENCE, record, BASIS, "d" * 64)
    assert patched is not None
    assert patched["temporal"]["closure_evidence"]["source_conflict"] is None


def test_earliest_in_scope_rule_wins_when_target_document_repeats():
    clause = RULE | {
        "rule_id": "r0",
        "cutoff": "2018-12-15",
        "scope": "STRUCTURE",
        "target_structure_any": [["ARTICLE:14", "CLAUSE:5"]],
    }
    rules = [RULE, clause]
    assert rule_for(_unit(structure="CHAPTER:III > ARTICLE:14 > CLAUSE:5"), rules) is clause
    assert rule_for(_unit(structure="CHAPTER:III > ARTICLE:14 > CLAUSE:4"), rules) is RULE
    assert rule_for(_unit(document="99/2019/NĐ-CP"), []) is None


def test_source_clause_must_match_text_and_effective_date():
    assert resolve_sources(_sources(), [RULE])["r1"]["source_unit_id"] == "s"
    with pytest.raises(ValueError, match="câu chữ"):
        resolve_sources(_sources(point_text="Nghị định số 44/2013/NĐ-CP"), [RULE])
    with pytest.raises(ValueError, match="mốc"):
        resolve_sources(_sources(valid_from="2021-01-01"), [RULE])
    with pytest.raises(ValueError, match="đúng một"):
        resolve_sources(_sources()[:1], [RULE])


def test_apply_copies_other_lines_bytewise_and_records_lineage(tmp_path):
    raw = tmp_path / "raw.json"
    raw.write_text(
        json.dumps(
            {
                "data": {
                    "docNum": "05/2015/NĐ-CP",
                    "effStatus": {"name": "Còn hiệu lực"},
                    "effTo": None,
                }
            }
        ),
        encoding="utf-8",
    )
    provenance = {
        "storage_path": "raw.json",
        "artifact_sha256": hashlib.sha256(raw.read_bytes()).hexdigest(),
    }
    units = [*_sources(), _unit("t", provenance=provenance), _unit("o", document="99/2019/NĐ-CP")]
    source_dir = tmp_path / "in"
    source_dir.mkdir()
    units_path = source_dir / "logical_retrieval_units.jsonl"
    # sort_keys khác thứ tự ghi của script để kiểm dòng không vá được chép nguyên byte.
    units_path.write_text(
        "".join(json.dumps(u, ensure_ascii=False, sort_keys=True) + "\n" for u in units),
        encoding="utf-8",
    )
    digest = hashlib.sha256(units_path.read_bytes()).hexdigest()
    (source_dir / "run.json").write_text(
        json.dumps({"output_sha256": {"logical_retrieval_units.jsonl": digest}}), encoding="utf-8"
    )
    catalog = tmp_path / "expanded.json"
    catalog.write_text("{}", encoding="utf-8")
    rules = tmp_path / "rules.json"
    rules.write_text(
        json.dumps(
            {
                "basis": BASIS,
                "decided_by": "Trần Phúc Toàn",
                "decided_at": "2026-11-12",
                "limits": [],
                "rules": [RULE],
            }
        ),
        encoding="utf-8",
    )
    out = tmp_path / "out"
    result = apply(units_path, rules, out, catalog, tmp_path)
    assert result["patched_units"] == 1
    assert result["by_rule"] == {"r1": {"UNKNOWN_END_CLOSED": 1}}
    assert result["vbpl_records"][0]["eff_status"] == "Còn hiệu lực"
    before = units_path.read_text(encoding="utf-8").splitlines()
    after = (
        (out / "logical_units/logical_retrieval_units.jsonl")
        .read_text(encoding="utf-8")
        .splitlines()
    )
    assert [a == b for a, b in zip(before, after, strict=True)] == [True, True, False, True]
    run = json.loads((out / "logical_units/run.json").read_text(encoding="utf-8"))
    assert run["repeal_clause_closure"]["input_units_sha256"] == digest
    assert run["repeal_clause_closure"]["responsible_person"] == "Trần Phúc Toàn"
    with pytest.raises(FileExistsError):
        apply(units_path, rules, out, catalog, tmp_path)
