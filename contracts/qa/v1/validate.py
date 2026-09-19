"""Offline structural, reference, provenance and temporal QA verifier."""

from __future__ import annotations

import argparse
import json
import re
from datetime import date
from itertools import pairwise
from pathlib import Path

try:
    from .loader import cases
except ImportError:  # direct CLI invocation
    from loader import cases


STATUSES = {
    "ANSWERED",
    "INSUFFICIENT_EVIDENCE",
    "TEMPORAL_UNCERTAIN",
    "CONFLICTING_EVIDENCE",
    "OUT_OF_SCOPE",
}
UNIT_TYPES = {"PROVISION_VERSION", "LEGISLATIVE_ACTION", "RELATION_SUMMARY"}
ROLES = {
    "PROVISION_VERSION": "RULE",
    "LEGISLATIVE_ACTION": "ACTION",
    "RELATION_SUMMARY": "RELATION",
}
# Values are taken from logical_units.py, promotion.py and relation_intervals.py.
# They are deliberately narrow while the upstream adapter remains unconfirmed.
SOURCE_STATUSES = {
    "PROVISION_VERSION": {"VERIFIED_LEGISLATIVE_TRANSITION"},
    "LEGISLATIVE_ACTION": {"VERIFIED_LEGISLATIVE_TRANSITION"},
    "RELATION_SUMMARY": {"VERIFIED", "VERIFIED_ACTION_BACKED_RELATION"},
}
INTERVAL_STATUSES = {
    "VERIFIED_BOUNDED",
    "VERIFIED_BOUNDED_OFFICIAL_DOCUMENT_EXPIRY",
    "VERIFIED_BOUNDED_REVIEWED_SOURCE_REPLACEMENT",
    "OPEN_ENDED_VERIFIED",
}
LINK_TYPES = {"AMENDS", "REFERENCES", "DETAILS_OR_GUIDES"}
MARKER = re.compile(r"\[([1-9][0-9]*)\]")
RESPONSE_FIELDS = {"answer", "evidence", "citations", "evidence_path", "status"}


def _day(value: object) -> date | None:
    if not isinstance(value, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        return None
    try:
        result = date.fromisoformat(value)
    except ValueError:
        return None
    return result if result.isoformat() == value else None


def _code(errors: list[str], value: str) -> None:
    if value not in errors:
        errors.append(value)


def _object(value: object) -> dict:
    return value if isinstance(value, dict) else {}


def _array(value: object) -> list:
    return value if isinstance(value, list) else []


def _nonempty(value: object) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _unique(rows: list, key: str) -> bool:
    values = [_object(row).get(key) for row in rows]
    return all(_nonempty(value) for value in values) and len(values) == len(set(values))


def _fields(value: object, required: str, *, exact: bool = False) -> bool:
    keys = set(required.split())
    return isinstance(value, dict) and (set(value) == keys if exact else keys <= set(value))


def _provenance_shape(value: object) -> bool:
    # Missing/null source values are valid diagnostic input, never invented.
    return isinstance(value, dict) and all(
        value.get(k) is None or isinstance(value[k], str)
        for k in (
            "artifact_id",
            "source_locator",
            "official_source_url",
            "artifact_sha256",
            "content_origin",
        )
    )


def _temporal_shape(value: object, kind: str) -> bool:
    if not _fields(value, "legal_interval"):
        return False
    for key in ("closure_verified_through", "event_date", "effective_date"):
        if value.get(key) is not None and _day(value[key]) is None:
            return False
    interval = value["legal_interval"]
    if kind == "LEGISLATIVE_ACTION":
        if not _fields(value, "event_date effective_date effective_date_bound_state"):
            return False
        if not _nonempty(value["effective_date_bound_state"]):
            return False
        if interval is None:
            return True
    if not _fields(
        interval, "valid_from valid_to start_bound_state end_bound_state verification_status"
    ):
        return False
    return all(
        interval[k] is None or _day(interval[k]) is not None for k in ("valid_from", "valid_to")
    ) and all(
        _nonempty(interval[k])
        for k in ("start_bound_state", "end_bound_state", "verification_status")
    )


def validate_input(case: dict) -> list[str]:
    errors: list[str] = []
    if not isinstance(case, dict) or case.get("contract_version") != "qa.v1":
        return ["INPUT_SHAPE"]
    if not all(key in case for key in ("request", "retrieved_units", "support_links")):
        return ["INPUT_SHAPE"]
    request = _object(case["request"])
    units = case["retrieved_units"]
    links = case["support_links"]
    if (
        not _fields(case["request"], "question legal_as_of snapshot_cutoff", exact=True)
        or not _nonempty(request.get("question"))
        or not isinstance(units, list)
        or not isinstance(links, list)
        or _day(request.get("snapshot_cutoff")) is None
        or (request.get("legal_as_of") is not None and _day(request.get("legal_as_of")) is None)
    ):
        _code(errors, "INPUT_SHAPE")
    if not isinstance(units, list) or not _unique(units, "unit_id"):
        _code(errors, "INPUT_SHAPE")
    unit_ids = {
        _object(unit).get("unit_id")
        for unit in _array(units)
        if _nonempty(_object(unit).get("unit_id"))
    }
    for unit in _array(units):
        unit = _object(unit)
        provenance = _object(unit.get("provenance"))
        if (
            not isinstance(unit.get("unit_type"), str)
            or unit.get("unit_type") not in UNIT_TYPES
            or not _nonempty(unit.get("source_entity_id"))
            or not _nonempty(unit.get("text_raw"))
            or not _nonempty(unit.get("verification_status"))
            or not isinstance(unit.get("normative_retrieval_eligible"), bool)
            or not _provenance_shape(unit.get("provenance"))
            or not _temporal_shape(unit.get("temporal"), unit.get("unit_type"))
            or any(
                provenance.get(key) is not None and not isinstance(provenance.get(key), str)
                for key in ("artifact_id", "source_locator", "official_source_url")
            )
        ):
            _code(errors, "INPUT_SHAPE")
        if unit.get("snapshot_cutoff") != request.get("snapshot_cutoff"):
            _code(errors, "SNAPSHOT_MISMATCH")
    for link in _array(links):
        link = _object(link)
        source = next(
            (u for u in _array(units) if _object(u).get("unit_id") == link.get("from_unit_id")),
            None,
        )
        target = next(
            (u for u in _array(units) if _object(u).get("unit_id") == link.get("to_unit_id")), None
        )
        if (
            not _fields(link, "from_unit_id to_unit_id relation", exact=True)
            or not isinstance(link.get("from_unit_id"), str)
            or link.get("from_unit_id") not in unit_ids
            or not isinstance(link.get("to_unit_id"), str)
            or link.get("to_unit_id") not in unit_ids
            or not isinstance(link.get("relation"), str)
            or link.get("relation") not in LINK_TYPES
            or link.get("from_unit_id") == link.get("to_unit_id")
            or (
                link.get("relation") == "AMENDS"
                and (
                    _object(source).get("unit_type") != "LEGISLATIVE_ACTION"
                    or _object(target).get("unit_type") != "PROVISION_VERSION"
                )
            )
            or (
                link.get("relation") in {"REFERENCES", "DETAILS_OR_GUIDES"}
                and (
                    _object(source).get("unit_type") != "RELATION_SUMMARY"
                    or _object(target).get("unit_type") != "PROVISION_VERSION"
                )
            )
        ):
            _code(errors, "INPUT_SHAPE")
    return errors


def _temporal_ok(unit: dict, legal_as_of: date, cutoff: date) -> bool:
    if legal_as_of > cutoff:
        return False
    temporal = _object(unit.get("temporal"))
    if unit.get("unit_type") == "LEGISLATIVE_ACTION":
        effective = _day(temporal.get("effective_date"))
        return (
            temporal.get("legal_interval") is None
            and temporal.get("effective_date_bound_state") == "KNOWN"
            and effective is not None
            and effective <= legal_as_of
        )
    interval = _object(temporal.get("legal_interval"))
    start = _day(interval.get("valid_from"))
    end = _day(interval.get("valid_to"))
    if (
        start is None
        or interval.get("start_bound_state") != "KNOWN"
        or interval.get("verification_status")
        not in (
            SOURCE_STATUSES["RELATION_SUMMARY"]
            if unit.get("unit_type") == "RELATION_SUMMARY"
            else INTERVAL_STATUSES
        )
        or legal_as_of < start
    ):
        return False
    if interval.get("end_bound_state") == "KNOWN":
        return (
            interval.get("verification_status") != "OPEN_ENDED_VERIFIED"
            and end is not None
            and start < end
            and legal_as_of < end
        )
    if interval.get("end_bound_state") == "OPEN_ENDED_VERIFIED":
        closure = temporal.get("closure_verified_through")
        return (
            interval.get("valid_to") is None
            and interval.get("verification_status") == "OPEN_ENDED_VERIFIED"
            and (closure is None or (_day(closure) is not None and legal_as_of <= _day(closure)))
        )
    return False


def _source_ok(unit: dict) -> bool:
    provenance = _object(unit.get("provenance"))
    return (
        unit.get("normative_retrieval_eligible") is True
        and isinstance(unit.get("unit_type"), str)
        and isinstance(unit.get("verification_status"), str)
        and unit.get("verification_status") in SOURCE_STATUSES.get(unit.get("unit_type"), set())
        and _nonempty(provenance.get("artifact_id"))
        and _nonempty(provenance.get("source_locator"))
        and (
            provenance.get("official_source_url") is None
            or _nonempty(provenance.get("official_source_url"))
        )
    )


def validate_response(case: dict, response: object) -> list[str]:
    errors = validate_input(case)
    if errors:
        return errors
    if not isinstance(response, dict) or set(response) != RESPONSE_FIELDS:
        return ["RESPONSE_SHAPE"]
    answer = response["answer"]
    evidence = response["evidence"]
    citations = response["citations"]
    paths = response["evidence_path"]
    status = response["status"]
    if (
        not isinstance(status, str)
        or status not in STATUSES
        or not isinstance(evidence, list)
        or not isinstance(citations, list)
        or not isinstance(paths, list)
        or (answer is not None and not _nonempty(answer))
    ):
        return ["RESPONSE_SHAPE"]
    if status == "ANSWERED":
        if not _nonempty(answer) or not evidence or not citations or not paths:
            _code(errors, "STATUS_SHAPE")
    elif answer is not None or citations or paths or (status == "OUT_OF_SCOPE" and evidence):
        _code(errors, "STATUS_SHAPE")
    for ev in evidence:
        if not _fields(
            ev,
            "evidence_id unit_id unit_type source_entity_id excerpt verification_status normative_retrieval_eligible provenance temporal",
            exact=True,
        ):
            return ["RESPONSE_SHAPE"]
        if (
            not all(
                _nonempty(ev[k])
                for k in (
                    "evidence_id",
                    "unit_id",
                    "unit_type",
                    "source_entity_id",
                    "excerpt",
                    "verification_status",
                )
            )
            or type(ev["normative_retrieval_eligible"]) is not bool
            or not _provenance_shape(ev["provenance"])
            or not _temporal_shape(ev["temporal"], ev["unit_type"])
        ):
            return ["RESPONSE_SHAPE"]
    for cit in citations:
        if not _fields(
            cit,
            "citation_id marker evidence_ids label source_locator official_source_url",
            exact=True,
        ):
            return ["RESPONSE_SHAPE"]
    for path in paths:
        if not _fields(path, "claim_id claim_text steps citation_ids", exact=True):
            return ["RESPONSE_SHAPE"]
        if not isinstance(path["steps"], list):
            return ["PATH_MISMATCH"]
        for step in path["steps"]:
            if (
                not _fields(step, "order role evidence_id", exact=True)
                or type(step["order"]) is not int
            ):
                return ["PATH_MISMATCH"]
    if not all(
        _unique(rows, key)
        for rows, key in (
            (evidence, "evidence_id"),
            (citations, "citation_id"),
            (paths, "claim_id"),
        )
    ):
        return ["REFERENCE_MISMATCH"]
    units = {_object(unit)["unit_id"]: unit for unit in case["retrieved_units"]}
    ev_by_id = {_object(ev).get("evidence_id"): _object(ev) for ev in evidence}
    cit_by_id = {_object(cit).get("citation_id"): _object(cit) for cit in citations}
    day = _day(case["request"].get("legal_as_of"))
    cutoff = _day(case["request"]["snapshot_cutoff"])
    for ev in evidence:
        ev = _object(ev)
        unit_id = ev.get("unit_id")
        unit = units.get(unit_id) if isinstance(unit_id, str) else None
        if unit is None:
            _code(errors, "REFERENCE_MISMATCH")
            continue
        for key in (
            "unit_type",
            "source_entity_id",
            "verification_status",
            "normative_retrieval_eligible",
            "provenance",
            "temporal",
        ):
            if ev.get(key) != unit.get(key):
                _code(errors, "EVIDENCE_METADATA_MISMATCH")
        if not _nonempty(ev.get("excerpt")) or ev["excerpt"] not in unit["text_raw"]:
            _code(errors, "EXCERPT_MISMATCH")
        if status == "ANSWERED":
            if not _source_ok(unit):
                _code(errors, "SOURCE_MISMATCH")
            if day is None or cutoff is None or not _temporal_ok(unit, day, cutoff):
                _code(errors, "TEMPORAL_MISMATCH")
    markers = []
    for citation in citations:
        citation = _object(citation)
        marker = citation.get("marker")
        markers.append(marker)
        ids = citation.get("evidence_ids")
        if not isinstance(marker, str) or MARKER.fullmatch(marker) is None:
            _code(errors, "CITATION_MISMATCH")
        if (
            not isinstance(ids, list)
            or not ids
            or any(not isinstance(ev_id, str) or ev_id not in ev_by_id for ev_id in ids)
        ):
            _code(errors, "CITATION_MISMATCH")
            continue
        source_fields = ("artifact_id", "source_locator", "official_source_url")
        sources = [
            tuple(_object(ev_by_id[ev_id].get("provenance")).get(k) for k in source_fields)
            for ev_id in ids
        ]
        if any(
            any(value is not None and not isinstance(value, str) for value in source)
            for source in sources
        ):
            _code(errors, "SOURCE_MISMATCH")
            continue
        if len(set(sources)) != 1:
            _code(errors, "SOURCE_MISMATCH")
        else:
            _, locator, url = sources[0]
            if (
                citation.get("source_locator") != locator
                or citation.get("official_source_url") != url
            ):
                _code(errors, "SOURCE_MISMATCH")
        if not _nonempty(citation.get("label")):
            _code(errors, "CITATION_MISMATCH")
    if (
        any(not isinstance(marker, str) for marker in markers)
        or len(markers) != len(set(markers))
        or (
            isinstance(answer, str)
            and sorted(MARKER.findall(answer))
            != sorted(
                marker[1:-1]
                for marker in markers
                if isinstance(marker, str) and MARKER.fullmatch(marker)
            )
        )
    ):
        _code(errors, "CITATION_MISMATCH")
    used_evidence: set[str] = set()
    used_citations: set[str] = set()
    links = {(x["from_unit_id"], x["to_unit_id"], x["relation"]) for x in case["support_links"]}
    for path in paths:
        path = _object(path)
        claim = path.get("claim_text")
        steps = path.get("steps")
        ids = path.get("citation_ids")
        if (
            not _nonempty(claim)
            or not isinstance(steps, list)
            or not steps
            or not isinstance(ids, list)
            or not ids
        ):
            _code(errors, "PATH_MISMATCH")
            continue
        if not isinstance(answer, str) or answer.count(claim) != 1:
            _code(errors, "UNSUPPORTED_CLAIM")
        path_evs: set[str] = set()
        path_units: list[dict] = []
        for order, step in enumerate(steps, 1):
            step = _object(step)
            step_id = step.get("evidence_id")
            ev = ev_by_id.get(step_id) if isinstance(step_id, str) else None
            if step.get("order") != order or ev is None:
                _code(errors, "PATH_MISMATCH")
                continue
            unit = units.get(ev.get("unit_id"))
            if unit is None or step.get("role") != ROLES.get(unit.get("unit_type")):
                _code(errors, "PATH_MISMATCH")
            else:
                path_units.append(unit)
            path_evs.add(step["evidence_id"])
        if not any(unit.get("unit_type") == "PROVISION_VERSION" for unit in path_units):
            _code(errors, "PATH_MISMATCH")
        if len(path_units) > 1:
            for left, right in pairwise(path_units):
                if not any(a == left["unit_id"] and b == right["unit_id"] for a, b, _ in links):
                    _code(errors, "SUPPORT_LINK_MISMATCH")
        cited_evs: set[str] = set()
        for cid in ids:
            cit = cit_by_id.get(cid) if isinstance(cid, str) else None
            if cit is None or cid in used_citations:
                _code(errors, "CITATION_MISMATCH")
                continue
            used_citations.add(cid)
            cited_evs.update(
                ev_id for ev_id in _array(cit.get("evidence_ids")) if isinstance(ev_id, str)
            )
            if isinstance(answer, str) and _nonempty(claim) and isinstance(cit.get("marker"), str):
                suffix = answer.split(claim, 1)[-1]
                if re.match(r"^[.!?:;]?\s*" + re.escape(cit["marker"]), suffix) is None:
                    # Multiple markers after the same claim may have intervening markers.
                    head = re.match(r"^[.!?:;]?\s*(?:\[[1-9][0-9]*\]\s*)+", suffix)
                    if head is None or cit["marker"] not in head.group():
                        _code(errors, "CITATION_MISMATCH")
        if path_evs != cited_evs:
            _code(errors, "PATH_MISMATCH")
        used_evidence.update(path_evs)
    if status == "ANSWERED" and (
        used_evidence != set(ev_by_id) or used_citations != set(cit_by_id)
    ):
        _code(errors, "PATH_MISMATCH")
    if status == "ANSWERED" and isinstance(answer, str):
        # This is a conservative shape check. Fixture assertions cover semantic facts separately.
        cleaned = answer
        for path in paths:
            claim = _object(path).get("claim_text")
            if _nonempty(claim):
                cleaned = cleaned.replace(claim, "", 1)
        cleaned = MARKER.sub("", cleaned)
        if re.sub(r"[\s.,;:!?]+", "", cleaned):
            _code(errors, "UNSUPPORTED_CLAIM")
    return errors


def verdict(errors: list[str]) -> dict:
    return {"verdict": "FAIL" if errors else "PASS", "error_codes": errors}


def check_semantics(response: dict, assertions: list[dict]) -> dict:
    """Run fixture-authored string assertions, never a general legal verifier."""
    answer = _object(response).get("answer")
    failed = []
    for index, assertion in enumerate(assertions):
        assertion = _object(assertion)
        kind = assertion.get("kind")
        phrase = assertion.get("text")
        if kind == "contains":
            passed = isinstance(answer, str) and isinstance(phrase, str) and phrase in answer
        elif kind == "not_contains":
            passed = isinstance(phrase, str) and (
                answer is None or (isinstance(answer, str) and phrase not in answer)
            )
        elif kind == "status":
            passed = _object(response).get("status") == phrase
        else:
            passed = False
        if not passed:
            failed.append(index)
    return {"verdict": "FAIL" if failed else "PASS", "failed_assertions": failed}


def validate_fixture(case: dict) -> list[str]:
    if (
        not _fields(
            case,
            "contract_version case_id description request retrieved_units support_links expected",
        )
        or not _nonempty(case["case_id"])
        or not _nonempty(case["description"])
        or not isinstance(case["expected"], dict)
    ):
        return ["FIXTURE_SHAPE"]
    if set(case) - {
        "contract_version",
        "case_id",
        "description",
        "request",
        "retrieved_units",
        "support_links",
        "expected",
        "candidate_response",
    }:
        return ["FIXTURE_SHAPE"]
    errors = validate_input(case)
    expected = _object(case.get("expected"))
    if errors:
        if (
            expected.get("input_validation") != verdict(errors)
            or set(expected) != {"input_validation"}
            or "candidate_response" in case
        ):
            return ["FIXTURE_EXPECTATION_MISMATCH"]
        return []
    required = {"qa_response", "qa_response_verifier", "semantic_assertions"}
    if "candidate_response" in case:
        required |= {"candidate_response_verifier", "candidate_semantic_verdict"}
    if not required <= set(expected) or set(expected) - (required | {"scenario"}):
        return ["FIXTURE_SHAPE"]
    if "scenario" in expected and not isinstance(expected["scenario"], dict):
        return ["FIXTURE_SHAPE"]
    assertions = expected["semantic_assertions"]
    if (
        not isinstance(assertions, list)
        or not assertions
        or any(
            not _fields(a, "kind text", exact=True)
            or not isinstance(a["kind"], str)
            or a["kind"] not in {"contains", "not_contains", "status"}
            or not _nonempty(a["text"])
            for a in assertions
        )
    ):
        return ["FIXTURE_SHAPE"]
    response = expected.get("qa_response")
    if response is None or expected.get("qa_response_verifier") != verdict(
        validate_response(case, response)
    ):
        return ["FIXTURE_EXPECTATION_MISMATCH"]
    if validate_response(case, response):
        return ["FIXTURE_REFERENCE_INVALID"]
    assertions = expected.get("semantic_assertions", [])
    if (
        not isinstance(assertions, list)
        or check_semantics(response, assertions)["verdict"] != "PASS"
    ):
        return ["FIXTURE_REFERENCE_INVALID"]
    if "candidate_response" in case:
        actual = verdict(validate_response(case, case["candidate_response"]))
        if expected.get("candidate_response_verifier") != actual:
            return ["FIXTURE_EXPECTATION_MISMATCH"]
        if "candidate_semantic_verdict" in expected and (
            check_semantics(case["candidate_response"], assertions)["verdict"]
            != expected["candidate_semantic_verdict"]
        ):
            return ["FIXTURE_EXPECTATION_MISMATCH"]
    return []


def main() -> int:
    parser = argparse.ArgumentParser(description="Validate qa.v1 synthetic fixtures")
    parser.add_argument("--fixtures", type=Path, default=Path(__file__).parent / "fixtures")
    args = parser.parse_args()
    failed = 0
    for case in cases(args.fixtures):
        errors = validate_fixture(case)
        print(json.dumps({"case_id": case.get("case_id"), "errors": errors}, ensure_ascii=False))
        failed += bool(errors)
    print(f"{failed} fixture(s) failed")
    return int(bool(failed))


if __name__ == "__main__":
    raise SystemExit(main())
