"""Execute frozen B0/C1 QA or replay receipts, persist ALL outputs, then open gold."""

from __future__ import annotations

import argparse
import copy
import json
import logging
import platform
import time
import uuid
from datetime import UTC, datetime
from pathlib import Path

from labor_law_rag.generation.replay import json_bytes, load_record, replay

from .qa_metrics import evaluate_observation, qa_metrics, summarize, validate_gold
from .qa_projection import output_sha256, project_record
from .records import atomic_write, sha256

SCHEMA = "evidence-qa-evaluation.v1"
logger = logging.getLogger(__name__)


def _read_json(path):
    def reject_duplicates(pairs):
        value = {}
        for key, item in pairs:
            if key in value:
                raise ValueError(f"duplicate JSON key: {key}")
            value[key] = item
        return value

    def reject_constant(value):
        raise ValueError(f"nonfinite JSON constant: {value}")

    return json.loads(
        Path(path).read_text(encoding="utf-8"),
        object_pairs_hook=reject_duplicates,
        parse_constant=reject_constant,
    )


def _empty_observation(system, error):
    return {
        "system": system,
        "output_sha256": output_sha256(None),
        "response": {},
        "claims": [],
        "trace": {},
        "evidence": [],
        "paths": [],
        "projected_paths": [],
        "selection": {},
        "tokens": None,
        "token_budget": None,
        "retrieval": {},
        "execution_error": error,
        "mapping_error": "EXECUTION_ERROR",
    }


def _check_cases(cases):
    if not isinstance(cases, list) or not cases:
        raise ValueError("cases must be a nonempty list")
    seen = set()
    for case in cases:
        if not isinstance(case, dict) or set(case) - {
            "case_id",
            "system",
            "retrieval_result",
            "receipt",
            "article_mapping",
            "confidence",
        }:
            raise ValueError("invalid execution envelope; labels belong only in gold")
        if (
            not isinstance(case.get("case_id"), str)
            or not case["case_id"]
            or case.get("system") not in {"B0", "C1"}
        ):
            raise ValueError("invalid case identity")
        key = (case["case_id"], case["system"])
        if key in seen:
            raise ValueError("duplicate execution case/system")
        seen.add(key)
        if ("receipt" in case) == ("retrieval_result" in case):
            raise ValueError("supply exactly one of receipt or retrieval_result")
        if "receipt" in case:
            receipt = case["receipt"]
            if (
                not isinstance(receipt, dict)
                or set(receipt) != {"directory", "manifest_sha256"}
                or not all(isinstance(v, str) and v for v in receipt.values())
            ):
                raise ValueError("receipt needs directory and trusted manifest_sha256")
        mapping = case.get("article_mapping", {})
        if not isinstance(mapping, dict) or any(
            not isinstance(k, str) or not k or not isinstance(v, str) or not v
            for k, v in mapping.items()
        ):
            raise ValueError(
                "article_mapping must explicitly map source IDs to Article-version IDs"
            )


def _comparison_binding(data):
    runtime = data["runtime"]
    binding = {
        key: copy.deepcopy(runtime[key])
        for key in (
            "evidence_token_budget",
            "generator_model_before",
            "nli_model_before",
            "threshold_policy",
            "prompt_serialization",
        )
    } | {"query_plan": copy.deepcopy((data.get("retrieval_result") or {}).get("query_plan"))}
    # Qwen exposes this derived config value only after loading its tokenizer.
    # Model/tokenizer revisions and all execution settings still have to match.
    if isinstance(binding["generator_model_before"], dict):
        binding["generator_model_before"].pop("max_position_embeddings", None)
    return binding


def run_evaluation(
    cases: list[dict],
    output_root: Path,
    *,
    gold_path: Path | None = None,
    pipelines: dict | None = None,
    evaluation_mode: str = "SYNTHETIC",
) -> tuple[Path, dict]:
    """Pipelines receive ONLY their frozen retrieval result; gold is opened after persistence.

    The live entry point uses existing QAPipeline.run_from_retrieval. Receipt mode
    verifies replay with no retrieval/tokenizer/model execution. Gold may be absent
    on the first run; output_sha256 then supports an independent review and rescore.
    """
    _check_cases(cases)
    if evaluation_mode not in {"SYNTHETIC", "REVIEWED"}:
        raise ValueError("invalid evaluation mode")
    cases = copy.deepcopy(cases)
    run_id = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ") + "-" + uuid.uuid4().hex[:8]
    run_dir = Path(output_root).resolve() / run_id
    run_dir.mkdir(parents=True, exist_ok=False)
    atomic_write(run_dir / "inputs.json", json_bytes(cases))
    records, observations, bindings = [], [], {}
    for index, case in enumerate(cases):
        started = time.perf_counter()
        name = f"case_{index:04d}"
        record = {
            "case_id": case["case_id"],
            "system": case["system"],
            "confidence": case.get("confidence"),
            "execution_error": None,
            "evaluation_error": None,
            "receipt": None,
        }
        data = None
        try:
            if "receipt" in case:
                source = case["receipt"]
                root = Path(source["directory"])
                manifest, data = load_record(
                    root, expected_manifest_sha256=source["manifest_sha256"]
                )
                if data["runtime"]["system"] != case["system"]:
                    raise ValueError("receipt system mismatch")
                if data["result"] is not None:
                    replay(root, expected_manifest_sha256=source["manifest_sha256"])
                elif data.get("exception") is None:
                    raise ValueError("receipt missing both result and exception")
                # Retain local copies of source receipts to make the evaluation self-contained.
                target = run_dir / "receipts" / name
                target.mkdir(parents=True)
                atomic_write(target / "manifest.json", (root / "manifest.json").read_bytes())
                atomic_write(
                    target / "manifest.sha256", (source["manifest_sha256"] + "\n").encode("ascii")
                )
                for ref in manifest["artifacts"].values():
                    if ref is not None:
                        atomic_write(target / ref["path"], (root / ref["path"]).read_bytes())
                _, data = load_record(target, expected_manifest_sha256=source["manifest_sha256"])
            else:
                target = run_dir / "receipts" / name
                try:
                    (pipelines or {})[case["system"]].run_from_retrieval(
                        copy.deepcopy(case["retrieval_result"]), artifact_dir=target
                    )
                except Exception:
                    # QA writes an exception receipt before re-raising backend failures.
                    if not (target / "manifest.json").is_file():
                        raise
                _, data = load_record(target)
                if data["runtime"]["system"] != case["system"]:
                    raise ValueError("pipeline system mismatch")
                if json_bytes(data["retrieval_result"]) != json_bytes(case["retrieval_result"]):
                    raise ValueError("QA did not use the frozen retrieval result")
            record["receipt"] = {
                "directory": target.relative_to(run_dir).as_posix(),
                "manifest_sha256": sha256(target / "manifest.json"),
            }
            observation = project_record(data)
            record["execution_error"] = data.get("exception")
            bindings[(case["case_id"], case["system"])] = _comparison_binding(data)
        except Exception as error:
            logger.exception(
                "QA evaluation execution failed for %s/%s", case["case_id"], case["system"]
            )
            record["execution_error"] = {"type": type(error).__name__, "message": str(error)}
            observation = _empty_observation(case["system"], record["execution_error"])
        record["execution_ms"] = (time.perf_counter() - started) * 1000
        record["output_sha256"] = observation["output_sha256"]
        record["output_path"] = f"outputs/{name}.json"
        atomic_write(
            run_dir / record["output_path"],
            json_bytes({"observation": observation, "record": record}),
        )
        records.append(record)
        observations.append(observation)
    # This durable ledger is a strict barrier: no label file has been opened or hashed yet.
    atomic_write(run_dir / "execution.jsonl", b"".join(json_bytes(r) + b"\n" for r in records))
    gold_hash, gold_error, gold_by_key = None, None, {}
    if gold_path is not None:
        try:
            gold = _read_json(gold_path)
            gold_by_key = validate_gold(gold)
            if gold["evaluation_mode"] != evaluation_mode:
                raise ValueError("gold/run evaluation_mode mismatch")
            input_keys = {(c["case_id"], c["system"]) for c in cases}
            if set(gold_by_key) - input_keys:
                raise ValueError("gold has cases outside the frozen execution ledger")
            atomic_write(run_dir / "gold.json", json_bytes(gold))
            gold_hash = sha256(run_dir / "gold.json")
        except Exception as error:
            logger.exception("Invalid evaluation gold")
            gold_error = {"type": type(error).__name__, "message": str(error)}
            gold_by_key = {}
    for case, record, observation in zip(cases, records, observations, strict=True):
        key = (case["case_id"], case["system"])
        other = (case["case_id"], "B0" if case["system"] == "C1" else "C1")
        record["paired_comparable"] = (
            key in bindings
            and other in bindings
            and bindings[key] == bindings[other]
            and bool(bindings[key]["generator_model_before"])
            and bool(bindings[key]["nli_model_before"])
            and bool(bindings[key]["query_plan"])
        )
        record["paired_requirements_comparable"] = (
            record["paired_comparable"]
            and key in gold_by_key
            and other in gold_by_key
            and gold_by_key[key].get("requirements") is not None
            and gold_by_key[key].get("requirements") == gold_by_key[other].get("requirements")
        )
        record["gold_status"] = (
            "INVALID" if gold_error else "PRESENT" if key in gold_by_key else "MISSING"
        )
        labels = gold_by_key.get(key, {})
        try:
            record.update(evaluate_observation(observation, labels, case.get("article_mapping")))
        except Exception as error:
            logger.exception("QA scoring failed for %s/%s", case["case_id"], case["system"])
            record.update(
                evaluate_observation(
                    _empty_observation(case["system"], observation["execution_error"]), {}, {}
                )
            )
            record["status"] = observation["response"].get("status", "ERROR")
            record["metrics"].update(qa_metrics(observation, {}))
            record["evaluation_error"] = {"type": type(error).__name__, "message": str(error)}
        if gold_error:
            record["evaluation_error"] = gold_error
    summary = summarize(records)
    status = (
        "FAILED"
        if any(r["execution_error"] or r["evaluation_error"] for r in records)
        else "SUCCEEDED"
    )
    atomic_write(run_dir / "records.jsonl", b"".join(json_bytes(r) + b"\n" for r in records))
    atomic_write(run_dir / "summary.json", json_bytes(summary))
    lines = [
        "# Evidence and QA evaluation",
        "",
        f"Run: `{run_id}`. Status: **{status}**.",
        f"Mode: **{evaluation_mode}**. Records: {len(records)}.",
        "",
        "SYNTHETIC runs check software logic; they do not measure legal accuracy.",
        "Missing labels/mappings remain NOT_COMPUTED; all queries remain in the ledger.",
        "",
        "| Case | System | Status | Layer | Reason |",
        "|---|---|---|---|---|",
    ]
    for record in records:
        cells = [
            record["case_id"],
            record["system"],
            record["status"],
            record["decision_layer"],
            record.get("reason_code") or "",
        ]
        lines.append(
            "| " + " | ".join(str(v).replace("|", "\\|").replace("\n", " ") for v in cells) + " |"
        )
    lines += ["", "| System | Metric | Macro value | Eligible / total |", "|---|---|---|---|"]
    for system, values in summary["systems"].items():
        for metric in (
            "complete_evidence_in_budget",
            "generated_claim_support",
            "generated_requirement_recall",
            "answer_requirement_recall",
            "citation_correctness",
            "citation_completeness",
            "status_accuracy",
        ):
            item = values["metrics"][metric]
            value = "NOT_COMPUTED" if item["macro_value"] is None else f"{item['macro_value']:.4f}"
            lines.append(
                f"| {system} | {metric} | {value} | {item['eligible_queries']} / {item['total_queries']} |"
            )
    lines += [
        "",
        "Per-query numerators/denominators and diagnostics: `records.jsonl`.",
        "Per-system aggregates, paired deltas and risk–coverage: `summary.json`.",
        "Output hashes for independent annotation: `execution.jsonl`.",
        "Receipt replay uses the exact recorded QA source revision.",
    ]
    atomic_write(run_dir / "REPORT.md", ("\n".join(lines) + "\n").encode("utf-8"))
    source_root = Path(__file__).parent
    run = {
        "schema": SCHEMA,
        "run_id": run_id,
        "status": status,
        "evaluation_mode": evaluation_mode,
        "python": platform.python_version(),
        "gold_sha256": gold_hash,
        "gold_error": gold_error,
        "source_hashes": {p.name: sha256(p) for p in sorted(source_root.glob("*.py"))},
        "summary": summary,
        "output_hashes": {
            p.relative_to(run_dir).as_posix(): sha256(p)
            for p in sorted(run_dir.rglob("*"))
            if p.is_file()
        },
    }
    atomic_write(run_dir / "run.json", json_bytes(run))
    return run_dir, run


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cases", type=Path, required=True, help="JSON list of receipt cases")
    parser.add_argument("--gold", type=Path)
    parser.add_argument("--output-root", type=Path, required=True)
    parser.add_argument("--evaluation-mode", choices=["SYNTHETIC", "REVIEWED"], default="SYNTHETIC")
    args = parser.parse_args(argv)
    try:
        cases = _read_json(args.cases)
        _check_cases(cases)
        if any("receipt" not in case for case in cases):
            raise ValueError(
                "CLI accepts receipts; use run_evaluation(pipelines=...) for frozen execution"
            )
        for case in cases:
            path = Path(case["receipt"]["directory"])
            if not path.is_absolute():
                case["receipt"]["directory"] = str((args.cases.parent / path).resolve())
        directory, run = run_evaluation(
            cases, args.output_root, gold_path=args.gold, evaluation_mode=args.evaluation_mode
        )
    except (OSError, ValueError, TypeError) as error:
        parser.error(str(error))
    print(json.dumps({"run_dir": str(directory), "status": run["status"]}))
    if run["status"] != "SUCCEEDED":
        raise SystemExit(1)


if __name__ == "__main__":
    main()
