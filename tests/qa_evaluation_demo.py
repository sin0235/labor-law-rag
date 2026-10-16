"""Reproducible step-5 product demo using explicitly synthetic test backends."""

from __future__ import annotations

import argparse
import json
from datetime import UTC, datetime
from pathlib import Path

from labor_law_rag.evaluation.qa_evaluation import run_evaluation
from labor_law_rag.evaluation.qa_metrics import GOLD_SCHEMA
from labor_law_rag.evaluation.qa_projection import project_record
from labor_law_rag.generation.qa import QAPipeline
from labor_law_rag.generation.replay import load_record
from tests.unit.test_c1_support_v2 import fixture
from tests.unit.test_evidence_qa_regressions import ControlledNLI
from tests.unit.test_qa_evaluation import labelled_case
from tests.unit.test_qa_replay import Generator, retrieval


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-root", type=Path, default=Path("artifacts/runs/qa-step5-demo"))
    args = parser.parse_args(argv)
    root = args.output_root / datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")
    root.mkdir(parents=True, exist_ok=False)
    cases, labels = [], []
    for name in (
        "supported",
        "history-neutral",
        "omitted-exception",
        "malformed-json",
        "generator-unavailable",
    ):
        history = name == "history-neutral"
        context, packet, output = fixture(history)
        # Expected outcomes are explicit synthetic oracles, never copied from NLI/response.
        label = labelled_case(history=history)
        label["case_id"] = name
        if name != "supported":
            label["decision"] = {
                "status": "INSUFFICIENT_EVIDENCE",
                "reason_code": "GENERATOR_UNAVAILABLE"
                if name == "generator-unavailable"
                else "UNSUPPORTED_CLAIM",
            }
        if name == "omitted-exception":
            output["claims"].pop()
            output["support_groups"].pop()
        if name == "malformed-json":
            output = "{bad json"
        pipeline = QAPipeline(
            None,
            system="C1",
            generator=Generator(
                output, failure="generator" if name == "generator-unavailable" else None
            ),
            semantic_verifier=ControlledNLI("neutral" if history else "entailment"),
        )
        receipt = root / "receipts" / name
        result = pipeline.run_from_retrieval(retrieval(context, packet), artifact_dir=receipt)
        _, data = load_record(receipt)
        obs = project_record(data)
        review = labelled_case(history=history, output_hash=obs["output_sha256"])["qa_review"]
        if name != "supported":
            review["answer_correct"] = False
            review["citations"] = []
        if history:
            review["claims"][1]["supported"] = False
            for claim in review["claims"]:
                claim["temporal_correct"] = True
        elif name == "omitted-exception":
            review["claims"].pop()
        elif name in {"malformed-json", "generator-unavailable"}:
            review["claims"] = []
        label["qa_review"] = review
        labels.append(label)
        cases.append(
            {
                "case_id": name,
                "system": "C1",
                "receipt": {
                    "directory": str(receipt.resolve()),
                    "manifest_sha256": result["trace"]["artifact_manifest"]["sha256"],
                },
            }
        )
    cases_path, gold_path = root / "cases.json", root / "gold.json"
    cases_path.write_text(json.dumps(cases, indent=2), encoding="utf-8")
    gold_path.write_text(
        json.dumps(
            {"schema": GOLD_SCHEMA, "evaluation_mode": "SYNTHETIC", "cases": labels}, indent=2
        ),
        encoding="utf-8",
    )
    run_dir, run = run_evaluation(cases, root / "evaluation", gold_path=gold_path)
    print(
        json.dumps(
            {
                "cases": str(cases_path),
                "gold": str(gold_path),
                "report": str(run_dir / "REPORT.md"),
                "status": run["status"],
            },
            indent=2,
        )
    )
    if (
        run["status"] != "SUCCEEDED"
        or run["summary"]["systems"]["C1"]["metrics"]["status_accuracy"]["macro_value"] != 1
        or run["summary"]["systems"]["C1"]["metrics"]["reason_accuracy"]["macro_value"] != 1
    ):
        raise SystemExit("synthetic demo did not match its independent decision oracle")


if __name__ == "__main__":
    main()
