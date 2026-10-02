"""Four small offline consumers of the same qa.v1 fixtures."""

from __future__ import annotations

import argparse
import copy
import json
import sys
from pathlib import Path

try:
    from ..loader import cases, consumer_input
    from ..validate import check_semantics, validate_input, validate_response, verdict
except ImportError:  # direct CLI invocation
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from loader import cases, consumer_input
    from validate import check_semantics, validate_input, validate_response, verdict


def generate_direct(input_data: dict) -> dict:
    """Deterministic stub for one direct provision; no expected data or model access."""
    units = input_data["retrieved_units"]
    if len(units) != 1 or units[0]["unit_type"] != "PROVISION_VERSION":
        raise ValueError("direct stub supports exactly one provision")
    unit = units[0]
    claim = unit["text_raw"].rstrip(".")
    provenance = unit["provenance"]
    return {
        "answer": f"{claim} [1]",
        "evidence": [
            {
                "evidence_id": "ev-1",
                "unit_id": unit["unit_id"],
                "unit_type": unit["unit_type"],
                "source_entity_id": unit["source_entity_id"],
                "excerpt": unit["text_raw"],
                "verification_status": unit["verification_status"],
                "normative_retrieval_eligible": unit["normative_retrieval_eligible"],
                "provenance": copy.deepcopy(provenance),
                "temporal": copy.deepcopy(unit["temporal"]),
            }
        ],
        "citations": [
            {
                "citation_id": "cit-1",
                "marker": "[1]",
                "evidence_ids": ["ev-1"],
                "label": "Nguồn mô phỏng",
                "source_locator": provenance.get("source_locator"),
                "official_source_url": provenance.get("official_source_url"),
            }
        ],
        "evidence_path": [
            {
                "claim_id": "cl-1",
                "claim_text": claim,
                "steps": [{"order": 1, "role": "RULE", "evidence_id": "ev-1"}],
                "citation_ids": ["cit-1"],
            }
        ],
        "status": "ANSWERED",
    }


def render_citations(input_data: dict, response: dict) -> list[dict]:
    if validate_response({"contract_version": "qa.v1", **input_data}, response):
        raise ValueError("response failed citation verification")
    return [
        {
            "marker": cit["marker"],
            "label": cit["label"],
            "source_locator": cit["source_locator"],
            "official_source_url": cit["official_source_url"],
        }
        for cit in response["citations"]
    ]


def evaluate(case: dict, response: dict, *, candidate: bool = False) -> dict:
    """The evaluator alone receives fixture expectations."""
    expected = case["expected"]
    structural = verdict(validate_response(case, response))
    semantic = check_semantics(response, expected.get("semantic_assertions", []))
    key = "candidate_response" if candidate else "qa_response"
    status_matches = response.get("status") == (
        case[key]["status"] if candidate else expected[key]["status"]
    )
    structural_matches = structural == expected[key + "_verifier"]
    semantic_matches = semantic["verdict"] == (
        expected["candidate_semantic_verdict"] if candidate else "PASS"
    )
    return {
        "case_id": case["case_id"],
        "status_matches": status_matches,
        "structural": structural,
        "fixture_semantic": semantic,
        "structural_matches": structural_matches,
        "semantic_matches": semantic_matches,
        "passed": status_matches and structural_matches and semantic_matches,
    }


def run_all() -> list[dict]:
    reports = []
    for item in cases():
        if "qa_response" not in item["expected"]:
            actual = verdict(validate_input(item))
            reports.append(
                {
                    "case_id": item["case_id"],
                    "input_validation_only": True,
                    "input_validation": actual,
                    "passed": actual == item["expected"]["input_validation"],
                }
            )
            continue
        input_data = consumer_input(item)
        response = item["expected"]["qa_response"]
        report = evaluate(item, response)
        report["citations_rendered"] = len(render_citations(input_data, response))
        if item["case_id"] == "direct_answer":
            generated = generate_direct(input_data)
            report["generated"] = evaluate(item, generated)
            report["passed"] &= report["generated"]["passed"]
        if "candidate_response" in item:
            report["candidate"] = evaluate(item, item["candidate_response"], candidate=True)
            report["passed"] &= report["candidate"]["passed"]
        reports.append(report)
    return reports


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--all", action="store_true", help="run all fixture consumers")
    args = parser.parse_args()
    if not args.all:
        parser.error("use --all")
    reports = run_all()
    for report in reports:
        print(json.dumps(report, ensure_ascii=False))
    return 0 if reports and all(report["passed"] for report in reports) else 1


if __name__ == "__main__":
    raise SystemExit(main())
