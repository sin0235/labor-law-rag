"""Offline preflight and recorded C1 smoke runs; never certify legal correctness."""

from __future__ import annotations

import argparse
import copy
import json
import logging
import os
import platform
import re
import subprocess
import time
import tomllib
import uuid
from datetime import UTC, datetime
from importlib import metadata
from pathlib import Path

from labor_law_rag.generation.qa import QAPipeline, Qwen3AWQGenerator
from labor_law_rag.generation.replay import json_bytes, load_record, replay
from labor_law_rag.generation.verifier import TransformersNLI

from .qa_evaluation import _read_json
from .records import atomic_write, sha256

SCHEMA = "qa-smoke.v1"
logger = logging.getLogger(__name__)
INFERENCE_CATEGORIES = {
    "point_date",
    "effectivity_before",
    "effectivity_on",
    "condition_exception",
    "history",
}
CATEGORIES = INFERENCE_CATEGORIES | {"missing_facts", "insufficient_evidence"}


def validate_cases(value):
    if not isinstance(value, dict) or set(value) != {"schema", "cases"}:
        raise ValueError("smoke input needs schema and cases; keep review labels separate")
    if value["schema"] != SCHEMA or not isinstance(value["cases"], list) or not value["cases"]:
        raise ValueError("invalid smoke schema or empty cases")
    seen = set()
    for case in value["cases"]:
        if not isinstance(case, dict) or set(case) != {
            "case_id",
            "category",
            "question",
            "query_options",
            "requires_inference",
        }:
            raise ValueError("invalid smoke case fields")
        if (
            not isinstance(case["case_id"], str)
            or not case["case_id"].strip()
            or case["case_id"] in seen
            or not isinstance(case["category"], str)
            or case["category"] not in CATEGORIES
            or not isinstance(case["question"], str)
            or not case["question"].strip()
            or type(case["requires_inference"]) is not bool
        ):
            raise ValueError("invalid or duplicate smoke case identity")
        seen.add(case["case_id"])
        options = case["query_options"]
        if not isinstance(options, dict) or set(options) - {
            "legal_as_of",
            "legal_interval",
            "case_facts",
            "applicability_rules",
            "applicability_decisions",
        }:
            raise ValueError("invalid query_options; output paths and labels are not query input")
        if (
            options.get("applicability_rules") is not None
            and options.get("applicability_decisions") is not None
        ):
            raise ValueError("supply rules or decisions, not both")
        if case["category"] in INFERENCE_CATEGORIES and not case["requires_inference"]:
            raise ValueError("positive smoke categories require generation and NLI")
    return copy.deepcopy(value["cases"])


def _requirement_name(requirement):
    return re.match(r"[A-Za-z0-9_.-]+", requirement)[0]


def _query_plans(cases, document_aliases=None):
    """Compile plans for audit; only runtime aliases match what C1 actually executes."""
    from labor_law_rag.retrieval.query_compiler import compile_query, document_aliases_sha256

    aliases_sha256 = (
        document_aliases_sha256(document_aliases) if document_aliases is not None else None
    )
    return [
        {
            "case_id": case["case_id"],
            "compiled_with": "RUNTIME_DOCUMENT_ALIASES"
            if document_aliases is not None
            else "PRELIMINARY_WITHOUT_DOCUMENT_ALIASES",
            "document_aliases_sha256": aliases_sha256,
            "query_plan": compile_query(
                case["question"],
                document_aliases=document_aliases,
                **{
                    k: v
                    for k, v in case["query_options"].items()
                    if k in {"legal_as_of", "legal_interval", "case_facts"}
                },
            ),
        }
        for case in cases
    ]


# Generator-side budget overflow is an intended abstention, not a broken backend.
_HANDLED_BACKEND_ERRORS = {"PromptBudgetError"}


def _row_status(row, case):
    if row["error"] or row.get("receipt_error") or row.get("backend_errors"):
        return "FAILED"
    if case["requires_inference"] and not (row["generation_completed"] and row["nli_completed"]):
        return "INCOMPLETE"
    return "EXECUTED_PENDING_REVIEW"


def _cache_root(*, transformers=True):
    # Match the legacy Transformers override as well as Hugging Face Hub defaults.
    fallback = Path(os.environ.get("XDG_CACHE_HOME", str(Path.home() / ".cache"))) / "huggingface"
    home = Path(os.environ.get("HF_HOME", str(fallback)))
    return Path(
        (os.environ.get("TRANSFORMERS_CACHE") if transformers else None)
        or os.environ.get("HF_HUB_CACHE")
        or os.environ.get("HUGGINGFACE_HUB_CACHE")
        or home / "hub"
    )


def _snapshot_inventory(cache, model):
    root = cache / ("models--" + model["name"].replace("/", "--")) / "snapshots" / model["revision"]
    missing = []
    for name in ("config.json", "tokenizer_config.json"):
        if not (root / name).is_file() or not (root / name).stat().st_size:
            missing.append(name)
    if not any(
        (root / n).is_file() and (root / n).stat().st_size
        for n in ("tokenizer.json", "spm.model", "sentencepiece.bpe.model")
    ):
        missing.append("tokenizer vocabulary")
    indexes = [
        root / name for name in ("model.safetensors.index.json", "pytorch_model.bin.index.json")
    ]
    weights = [root / name for name in ("model.safetensors", "pytorch_model.bin")]
    if not any(path.is_file() and path.stat().st_size for path in weights):
        index = next((path for path in indexes if path.is_file()), None)
        if index is None:
            missing.append("model weights")
        else:
            try:
                mapping = _read_json(index)["weight_map"]
                if not isinstance(mapping, dict) or not mapping:
                    raise ValueError("empty weight map")
                for name in set(mapping.values()):
                    if (
                        not isinstance(name, str)
                        or Path(name).is_absolute()
                        or ".." in Path(name).parts
                    ):
                        raise ValueError("invalid shard path")
                    path = root / name
                    if not path.is_file() or not path.stat().st_size:
                        missing.append(name)
            except (OSError, KeyError, TypeError, ValueError) as error:
                missing.append(f"invalid weights index: {error}")
    return dict(
        model,
        directory=str(root),
        missing=missing,
        status="MISSING" if missing else "PRESENT_UNVERIFIED",
    )


def preflight(*, project_file, index_dir, graph_dir, graph_config):
    """Inventory only. Existing runtime loaders remain the checksum/lineage gates."""
    report = {
        "schema": SCHEMA,
        "python": platform.python_version(),
        "platform": platform.platform(),
        "packages": [],
        "files": [],
        "models": [],
        "blockers": [],
        "limitations": [
            "File presence does not certify index lineage or model weights.",
            "CUDA/backend compatibility and peak memory require actual execution.",
            "No legal correctness labels have been reviewed by this command.",
        ],
    }
    project = tomllib.loads(Path(project_file).read_text(encoding="utf-8"))["project"]
    report["project_file_sha256"] = sha256(Path(project_file))
    requirements = (
        project["optional-dependencies"]["generation"] + project["optional-dependencies"]["dense"]
    )
    # Keep the declared bm25s range instead of checking presence only.
    requirements += [r for r in project["dependencies"] if _requirement_name(r) == "bm25s"]
    try:
        from packaging.requirements import InvalidRequirement, Requirement
        from packaging.version import InvalidVersion
    except ImportError:
        Requirement = None
        report["blockers"].append("cannot check version specifiers: packaging is not installed")
    for requirement in requirements:
        name = _requirement_name(requirement)
        try:
            installed = metadata.version(name)
        except metadata.PackageNotFoundError:
            installed = None
        check, valid = "UNCHECKED", False
        if Requirement is not None:
            try:
                specifier = Requirement(requirement).specifier
                check = (
                    "EXACT_PIN"
                    if any(item.operator in {"==", "==="} for item in specifier)
                    else "VERSION_RANGE"
                    if specifier
                    else "PRESENCE_ONLY"
                )
                valid = installed is not None and specifier.contains(installed, prereleases=True)
            except (InvalidRequirement, InvalidVersion):
                check = "INVALID_SPECIFIER_OR_VERSION"
        report["packages"].append(
            {"requirement": requirement, "installed": installed, "check": check}
        )
        if not valid:
            report["blockers"].append(f"dependency missing or version mismatch: {requirement}")
    graph_manifest = Path(graph_dir) / "manifest.json"
    if not graph_manifest.is_file():
        graph_manifest = Path(graph_dir) / "run.json"
    for path in (
        Path(index_dir) / "provision_manifest.json",
        graph_manifest,
        Path(graph_dir) / "graph_nodes.jsonl",
        Path(graph_dir) / "graph_edges.jsonl",
        Path(graph_config),
    ):
        present = path.is_file()
        report["files"].append(
            {
                "path": str(path.resolve()),
                "present": present,
                "sha256": sha256(path) if present else None,
            }
        )
        if not present:
            report["blockers"].append(f"missing input: {path}")
    try:
        from labor_law_rag.retrieval.c1_pipeline import (
            _DENSE_NAME,
            _DENSE_REVISION,
            _RERANKER_NAME,
            _RERANKER_REVISION,
        )

        models = [
            Qwen3AWQGenerator().model_info,
            TransformersNLI().model_info,
            {"name": _DENSE_NAME, "revision": _DENSE_REVISION},
            {"name": _RERANKER_NAME, "revision": _RERANKER_REVISION},
        ]
        cache = _cache_root()
        report["cache_root"] = str(cache)
        for model in models:
            model_cache = _cache_root(transformers=model["name"] != _DENSE_NAME)
            row = _snapshot_inventory(model_cache, {k: model[k] for k in ("name", "revision")})
            report["models"].append(row)
            if row["missing"]:
                report["blockers"].append(f"incomplete pinned cache: {model['name']}")
    except (ImportError, OSError) as error:
        report["blockers"].append(f"cannot inspect runtime/cache: {error}")
    try:
        gpu = subprocess.run(
            [
                "nvidia-smi",
                "--query-gpu=name,memory.total,memory.free,driver_version",
                "--format=csv,noheader,nounits",
            ],
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
        )
        report["gpu"] = {"returncode": gpu.returncode, "inventory": gpu.stdout.strip()}
    except (OSError, subprocess.TimeoutExpired) as error:
        report["gpu"] = {"error": str(error)}
    report["status"] = "BLOCKED" if report["blockers"] else "INVENTORY_COMPLETE"
    return report


def _make_pipeline(args, graph_config):
    from labor_law_rag.retrieval.c1_pipeline import C1Pipeline

    return QAPipeline(
        C1Pipeline(
            args.index_dir,
            graph_dir=args.graph_dir,
            graph_config=graph_config,
            graph_config_path=args.graph_config,
            context_token_budget=args.token_budget,
            device=args.retrieval_device,
            reranker_batch_size=1,
        ),
        system="C1",
        generator=Qwen3AWQGenerator(max_new_tokens=args.max_new_tokens),
        semantic_verifier=TransformersNLI(device=args.verifier_device),
        evidence_token_budget=args.token_budget,
    )


def execute_cases(pipeline, cases, run_dir):
    """Use live retrieval and replay each receipt; persist failures and continue."""
    records, evaluation_cases = [], []
    for index, case in enumerate(cases):
        started = time.perf_counter()
        receipt = run_dir / "receipts" / f"case_{index:04d}"
        row = {
            "case_id": case["case_id"],
            "category": case["category"],
            "error": None,
            "generation_completed": False,
            "nli_completed": False,
            "replay": "NOT_RUN",
            "review_status": "PENDING",
            "response": None,
        }
        result = None
        try:
            result = pipeline.run(
                case["question"], artifact_dir=receipt, **copy.deepcopy(case["query_options"])
            )
            row["response"] = result["response"]
        except Exception as error:
            logger.exception("Smoke execution failed for %s", case["case_id"])
            row["error"] = {"type": type(error).__name__, "message": str(error)}
        row["pipeline_ms"] = (time.perf_counter() - started) * 1000
        # Keep every attempt in the evaluator ledger. An unavailable checksum must
        # fail receipt verification, even if a manifest becomes readable later.
        ref = {"directory": str(receipt.resolve()), "manifest_sha256": "UNAVAILABLE"}
        row["receipt"] = ref
        try:
            # On failure QAPipeline.run drops the save() result, so use the checksum
            # sidecar written by that same save(); never re-hash the manifest itself.
            if result is not None:
                # Returned in memory by save(), so it is trusted before verification.
                checksum = result["trace"]["artifact_manifest"]["sha256"]
                ref["manifest_sha256"] = checksum
            else:
                checksum = (receipt / "manifest.sha256").read_text(encoding="ascii").strip()
            _, data = load_record(receipt, expected_manifest_sha256=checksum)
            ref["manifest_sha256"] = checksum
            row["models"] = {
                key: data["runtime"][key] for key in ("generator_model_before", "nli_model_before")
            }
            calls = data["generator_calls"] + data["nli_calls"]
            row["backend_errors"] = [
                c["error"]
                for c in calls
                if c["error"] and c["error"]["type"] not in _HANDLED_BACKEND_ERRORS
            ]
            row["handled_backend_errors"] = [
                c["error"]
                for c in calls
                if c["error"] and c["error"]["type"] in _HANDLED_BACKEND_ERRORS
            ]
            row["generation_completed"] = any(
                c["method"] == "generate" and c["error"] is None for c in data["generator_calls"]
            )
            row["nli_completed"] = bool(data["nli_calls"]) and all(
                c["error"] is None for c in data["nli_calls"]
            )
            if data["result"] is not None:
                row["replay"] = replay(receipt, expected_manifest_sha256=checksum)["status"]
            else:
                row["replay"] = "EXCEPTION_RECEIPT_ONLY"
        except Exception as error:
            logger.exception("Smoke receipt check failed for %s", case["case_id"])
            row["receipt_error"] = {"type": type(error).__name__, "message": str(error)}
        evaluation_cases.append({"case_id": case["case_id"], "system": "C1", "receipt": ref})
        row["status"] = _row_status(row, case)
        records.append(row)
        # Save progress after each case, including errors; never reread a gold file here.
        atomic_write(run_dir / "records.jsonl", b"".join(json_bytes(r) + b"\n" for r in records))
        atomic_write(run_dir / "evaluation_cases.json", json_bytes(evaluation_cases))
    covered = {r["category"] for r in records if r["status"] == "EXECUTED_PENDING_REVIEW"}
    missing = sorted(CATEGORIES - covered)
    status = (
        "FAILED"
        if any(r["status"] == "FAILED" for r in records)
        else (
            "INCOMPLETE"
            if missing or any(r["status"] == "INCOMPLETE" for r in records)
            else "EXECUTED_PENDING_REVIEW"
        )
    )
    return {
        "status": status,
        "records": records,
        "missing_categories": missing,
        "legal_quality": "NOT_EVALUATED",
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cases", type=Path, required=True)
    parser.add_argument("--index-dir", type=Path, required=True)
    parser.add_argument("--graph-dir", type=Path, required=True)
    parser.add_argument("--graph-config", type=Path, default=Path("configs/retrieval/c1_full.json"))
    parser.add_argument("--project-file", type=Path, default=Path("pyproject.toml"))
    parser.add_argument("--output-root", type=Path, default=Path("artifacts/runs/qa-step6-smoke"))
    parser.add_argument(
        "--run", action="store_true", help="Execute real C1/Qwen/NLI after preflight"
    )
    parser.add_argument("--token-budget", type=int, default=4096)
    parser.add_argument("--max-new-tokens", type=int, default=1024)
    parser.add_argument(
        "--retrieval-device", default="cpu", help="Reranker device; dense uses its loader default"
    )
    parser.add_argument("--verifier-device", default="cpu")
    args = parser.parse_args(argv)
    if args.token_budget <= 0 or args.max_new_tokens <= 0:
        parser.error("token limits must be positive")
    try:
        cases_input = _read_json(args.cases)
        cases = validate_cases(cases_input)
        graph_config = _read_json(args.graph_config)
        if not isinstance(graph_config, dict):
            raise TypeError("graph config must be an object")
    except (OSError, TypeError, ValueError) as error:
        parser.error(str(error))
    run_dir = args.output_root.resolve() / (
        datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ") + "-" + uuid.uuid4().hex[:8]
    )
    run_dir.mkdir(parents=True, exist_ok=False)
    atomic_write(run_dir / "inputs.json", json_bytes(cases_input))
    atomic_write(run_dir / "graph_config.json", json_bytes(graph_config))
    summary = {
        "schema": SCHEMA,
        "status": "FAILED",
        "legal_quality": "NOT_EVALUATED",
        "settings": {k: str(v) if isinstance(v, Path) else v for k, v in vars(args).items()},
        "source_sha256": sha256(Path(__file__)),
        "inputs_sha256": sha256(run_dir / "inputs.json"),
        "graph_config_sha256": sha256(run_dir / "graph_config.json"),
    }
    try:
        # Standalone CLI: set before preflight can import any backend modules.
        os.environ["HF_HUB_OFFLINE"] = "1"
        os.environ["TRANSFORMERS_OFFLINE"] = "1"
        atomic_write(run_dir / "query_plans.json", json_bytes(_query_plans(cases)))
        inventory = preflight(
            project_file=args.project_file,
            index_dir=args.index_dir,
            graph_dir=args.graph_dir,
            graph_config=args.graph_config,
        )
        atomic_write(run_dir / "preflight.json", json_bytes(inventory))
        if inventory["blockers"]:
            summary.update(status="BLOCKED", blockers=inventory["blockers"])
        elif not args.run:
            summary["status"] = "PREFLIGHT_ONLY"
        else:
            started = time.perf_counter()
            pipeline = _make_pipeline(args, graph_config)
            summary["initialization_ms"] = (time.perf_counter() - started) * 1000
            aliases = getattr(pipeline.retriever, "document_aliases", None)
            if aliases is not None:
                # Replace the preliminary plans with the aliases C1 compiles against.
                atomic_write(run_dir / "query_plans.json", json_bytes(_query_plans(cases, aliases)))
            summary.update(execute_cases(pipeline, cases, run_dir))
    except Exception as error:
        logger.exception("Smoke setup failed")
        summary["error"] = {"type": type(error).__name__, "message": str(error)}
    atomic_write(run_dir / "run.json", json_bytes(summary))
    atomic_write(
        run_dir / "REPORT.md",
        (
            f"# C1 smoke: {summary['status']}\n\n"
            "Legal quality: NOT_EVALUATED. Review every answer against independent source labels.\n\n"
            "See preflight.json for dependencies/cache, run.json for settings and timings, "
            "records.jsonl for case outcomes and evaluation_cases.json for replay/scoring inputs.\n"
            + "\n".join(f"- {item}" for item in summary.get("blockers", []))
            + "\n"
        ).encode("utf-8"),
    )
    print(
        json.dumps(
            {"status": summary["status"], "report": str(run_dir / "REPORT.md")}, ensure_ascii=False
        )
    )
    if summary["status"] in {"BLOCKED", "FAILED", "INCOMPLETE"}:
        raise SystemExit(2)


if __name__ == "__main__":
    main()
