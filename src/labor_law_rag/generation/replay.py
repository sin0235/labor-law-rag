"""Immutable QA receipts and offline replay of recorded model calls.

Replay reruns the QA policy, binding checks and citation renderer, never retrieval
or inference. Checksums establish integrity relative to a trusted manifest; they
are not signatures or a new certification of the upstream graph/corpus.
"""

from __future__ import annotations

import copy
import hashlib
import json
import math
import platform
import re
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from types import SimpleNamespace

SCHEMA = "qa-replay.v1"
STAGES = (
    "RETRIEVAL",
    "CONTEXT_BINDING",
    "TOKEN_COUNT",
    "GENERATION",
    "CLAIM_BINDING",
    "SEMANTIC_SUPPORT",
    "ANSWER_COMPLETENESS",
    "RESPONSE",
)
ARTIFACTS = (
    "request",
    "retrieval_result",
    "b0_registry",
    "context",
    "packet",
    "prompt",
    "raw_output",
    "parsed_output",
    "claims",
    "support_groups",
    "generator_calls",
    "nli_calls",
    "runtime",
    "result",
    "exception",
)


class ReplayError(ValueError):
    """A receipt is incomplete, altered, incompatible, or cannot be reproduced."""


def _portable(value):
    # Invalid backend scores must still be recordable without emitting JSON NaN.
    if isinstance(value, float) and not math.isfinite(value):
        return {"__qa_nonfinite_float__": repr(value)}
    if isinstance(value, dict):
        return {k: _portable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_portable(v) for v in value]
    return value


def _restore(value):
    if isinstance(value, dict):
        if set(value) == {"__qa_nonfinite_float__"}:
            if value["__qa_nonfinite_float__"] not in {"nan", "inf", "-inf"}:
                raise ReplayError("invalid nonfinite diagnostic")
            return float(value["__qa_nonfinite_float__"])
        return {k: _restore(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_restore(v) for v in value]
    return value


def json_bytes(value) -> bytes:
    return json.dumps(
        _portable(value),
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    ).encode("utf-8")


def source_hashes() -> dict:
    root = Path(__file__).resolve().parents[1]
    names = [p.relative_to(root).as_posix() for p in (root / "generation").glob("*.py")]
    names += [
        "retrieval/query_compiler.py",
        "retrieval/c1_evidence.py",
        "retrieval/c1_pipeline.py",
        "retrieval/evidence.py",
        "retrieval/graph.py",
        "retrieval/snapshot_validation.py",
        "temporal/eligibility.py",
        "temporal/interval_coverage.py",
        "indexing/metadata.py",
    ]
    return {name: hashlib.sha256((root / name).read_bytes()).hexdigest() for name in sorted(names)}


def _versions() -> dict:
    result = {"python": platform.python_version()}
    for package in ("torch", "transformers", "autoawq", "tokenizers", "sentence-transformers"):
        try:
            result[package] = version(package)
        except PackageNotFoundError:
            result[package] = None
    return result


class QARecord:
    def __init__(self, system, budget, generator, nli, request):
        from labor_law_rag.generation.verifier import _THRESHOLD_POLICY

        self.data = dict.fromkeys(ARTIFACTS)
        self.put("request", request)
        self.data["generator_calls"] = []
        self.data["nli_calls"] = []
        self.put(
            "runtime",
            {
                "system": system,
                "evidence_token_budget": budget,
                "generator_model_before": getattr(generator, "model_info", None),
                "nli_model_before": getattr(nli, "model_info", None),
                "threshold_policy": _THRESHOLD_POLICY,
                "prompt_serialization": "canonical-json-v1",
                "source_hashes": source_hashes(),
                "environment": _versions(),
            },
        )
        self.stages = {name: {"status": "NOT_RUN", "reason": None} for name in STAGES}
        self.current = None

    def put(self, name, value):
        self.data[name] = copy.deepcopy(value)

    def start(self, name):
        if self.current is not None:
            self.stages[self.current] = {"status": "SUCCEEDED", "reason": None}
        self.current = name

    def finish(self, result=None, error=None):
        reason = None
        if error is not None:
            reason = type(error).__name__ + ": " + str(error)
            self.put("exception", {"type": type(error).__name__, "message": str(error)})
        elif result is not None and result["response"]["status"] == "INSUFFICIENT_EVIDENCE":
            reason = result["response"].get("reason_code")
        if self.current is not None:
            # An intentional retrieval abstention is a completed retrieval decision.
            failed = error is not None or (reason is not None and self.current != "RETRIEVAL")
            self.stages[self.current] = {
                "status": "FAILED" if failed else "SUCCEEDED",
                "reason": reason,
            }
        if result is not None:
            result["trace"]["stages"] = copy.deepcopy(self.stages)
            self.put("result", result)

    def save(self, directory) -> dict:
        root = Path(directory)
        root.mkdir(parents=True, exist_ok=False)
        objects = root / "objects"
        objects.mkdir()
        refs = {}
        for name, value in self.data.items():
            if value is None:
                refs[name] = None
                continue
            payload = json_bytes(value)
            checksum = hashlib.sha256(payload).hexdigest()
            path = objects / f"{checksum}.json"
            if not path.exists():
                with path.open("xb") as stream:
                    stream.write(payload)
            refs[name] = {"path": f"objects/{checksum}.json", "sha256": checksum}
        manifest = {
            "schema": SCHEMA,
            "mode": "RECORDED_SCORE_REPLAY",
            "artifacts": refs,
            "stages": self.stages,
            "source_hashes": self.data["runtime"]["source_hashes"],
            "trust_boundary": "FROZEN_RETRIEVAL_OUTPUT_NOT_GRAPH_REEXECUTION",
        }
        payload = json_bytes(manifest)
        with (root / "manifest.json").open("xb") as stream:
            stream.write(payload)
        checksum = hashlib.sha256(payload).hexdigest()
        with (root / "manifest.sha256").open("x", encoding="ascii") as stream:
            stream.write(checksum + "\n")
        return {"path": str(root / "manifest.json"), "sha256": checksum}


class RecordingBackend:
    def __init__(self, backend, calls):
        self.backend, self.calls = backend, calls

    @property
    def model_info(self):
        return copy.deepcopy(getattr(self.backend, "model_info", None))

    def _call(self, method, inputs):
        call = {"method": method, "inputs": copy.deepcopy(inputs), "output": None, "error": None}
        self.calls.append(call)
        try:
            value = (
                getattr(self.backend, method)(inputs["context"])
                if method != "score"
                else getattr(self.backend, method)(**inputs)
            )
            # Mirror the validator's attribute lookup, including missing fields,
            # so malformed adapter results still reach the QA abstention gate.
            call["output"] = copy.deepcopy(
                {
                    name: getattr(value, name, None)
                    for name in ("label", "scores", "windows", "coverage")
                }
                if method == "score"
                else value
            )
            return value
        except Exception as error:
            call["error"] = {"type": type(error).__name__, "message": str(error)}
            raise
        finally:
            call["model_info_after"] = self.model_info

    def count_evidence_tokens(self, context):
        # Existing adapters may name this positional argument differently.
        return self._call("count_evidence_tokens", {"context": context})

    def generate(self, context):
        return self._call("generate", {"context": context})

    def score(self, premise, hypothesis, *, context=""):
        return self._call(
            "score", {"premise": premise, "hypothesis": hypothesis, "context": context}
        )


class ReplayBackend:
    def __init__(self, calls, model_info):
        self.calls, self.model_info, self.position = calls, model_info, 0

    def _call(self, method, inputs):
        from labor_law_rag.generation.context import GeneratorContextError
        from labor_law_rag.generation.qa import GenerationError, PromptBudgetError
        from labor_law_rag.generation.verifier import NLIUnavailable, NLIVerdict, VerificationError

        if self.position >= len(self.calls):
            raise ReplayError("replay requested an unrecorded backend call")
        call = self.calls[self.position]
        self.position += 1
        if call["method"] != method or json_bytes(call["inputs"]) != json_bytes(inputs):
            raise ReplayError("recorded backend input differs from recomputed input")
        self.model_info = copy.deepcopy(call["model_info_after"])
        if call["error"] is not None:
            types = {
                c.__name__: c
                for c in (
                    GenerationError,
                    PromptBudgetError,
                    GeneratorContextError,
                    NLIUnavailable,
                    VerificationError,
                    AttributeError,
                    TypeError,
                    ValueError,
                    RuntimeError,
                    OSError,
                )
            }
            kind = types.get(call["error"]["type"])
            if kind is None:
                raise ReplayError("unsupported recorded backend exception")
            raise kind(call["error"]["message"])
        value = copy.deepcopy(call["output"])
        return NLIVerdict(**value) if method == "score" else value

    def count_evidence_tokens(self, context):
        return self._call("count_evidence_tokens", {"context": context})

    def generate(self, context):
        return self._call("generate", {"context": context})

    def score(self, premise, hypothesis, *, context=""):
        return self._call(
            "score", {"premise": premise, "hypothesis": hypothesis, "context": context}
        )


def load_record(directory, *, expected_manifest_sha256=None):
    root = Path(directory).resolve()
    try:
        payload = (root / "manifest.json").read_bytes()
        expected = expected_manifest_sha256 or (root / "manifest.sha256").read_text().strip()
        if hashlib.sha256(payload).hexdigest() != expected:
            raise ReplayError("manifest checksum mismatch")
        manifest = json.loads(payload)
        if not isinstance(manifest, dict) or set(manifest) != {
            "schema",
            "mode",
            "artifacts",
            "stages",
            "source_hashes",
            "trust_boundary",
        }:
            raise ReplayError("invalid manifest schema")
        if manifest["schema"] != SCHEMA or manifest["mode"] != "RECORDED_SCORE_REPLAY":
            raise ReplayError("unsupported replay schema/mode")
        if manifest.get("source_hashes") != source_hashes():
            raise ReplayError("source hashes differ; use the recorded code revision")
        refs = manifest["artifacts"]
        if not isinstance(refs, dict) or set(refs) != set(ARTIFACTS):
            raise ReplayError("invalid artifact inventory")
        data = {}
        for name, ref in refs.items():
            if ref is None:
                data[name] = None
                continue
            if not isinstance(ref, dict) or set(ref) != {"path", "sha256"}:
                raise ReplayError("invalid artifact reference")
            checksum = ref["sha256"]
            if not isinstance(checksum, str) or not re.fullmatch(r"[a-f0-9]{64}", checksum):
                raise ReplayError("invalid artifact checksum")
            if ref["path"] != f"objects/{checksum}.json":
                raise ReplayError("invalid artifact path")
            path = (root / ref["path"]).resolve()
            if not path.is_relative_to(root):
                raise ReplayError("artifact escapes receipt directory")
            content = path.read_bytes()
            if hashlib.sha256(content).hexdigest() != checksum:
                raise ReplayError(f"artifact checksum mismatch: {name}")
            data[name] = _restore(json.loads(content))
        if not isinstance(data["runtime"], dict) or set(data["runtime"]) != {
            "system",
            "evidence_token_budget",
            "generator_model_before",
            "nli_model_before",
            "threshold_policy",
            "prompt_serialization",
            "source_hashes",
            "environment",
        }:
            raise ReplayError("invalid runtime schema")
        if data["runtime"]["source_hashes"] != manifest["source_hashes"]:
            raise ReplayError("runtime/source manifest mismatch")
        for key in ("generator_calls", "nli_calls"):
            if not isinstance(data[key], list):
                raise ReplayError("missing backend call inventory")
            for call in data[key]:
                if not isinstance(call, dict) or set(call) != {
                    "method",
                    "inputs",
                    "output",
                    "error",
                    "model_info_after",
                }:
                    raise ReplayError("invalid backend call record")
        return manifest, data
    except (OSError, KeyError, TypeError, json.JSONDecodeError) as error:
        raise ReplayError(f"invalid or incomplete QA receipt: {error}") from error


def replay(directory, *, expected_manifest_sha256=None) -> dict:
    from labor_law_rag.generation.qa import QAPipeline
    from labor_law_rag.generation.verifier import _THRESHOLD_POLICY

    manifest, data = load_record(directory, expected_manifest_sha256=expected_manifest_sha256)
    if data["result"] is None:
        raise ReplayError("execution exception retained for diagnosis; no QA decision to replay")
    runtime = data["runtime"]
    if (
        runtime["threshold_policy"] != _THRESHOLD_POLICY
        or runtime["prompt_serialization"] != "canonical-json-v1"
    ):
        raise ReplayError("threshold/prompt policy mismatch")
    generator = ReplayBackend(data["generator_calls"], runtime["generator_model_before"])
    nli = ReplayBackend(data["nli_calls"], runtime["nli_model_before"])
    retriever = SimpleNamespace(**(data["b0_registry"] or {}))
    pipeline = QAPipeline(
        retriever,
        system=runtime["system"],
        generator=generator,
        semantic_verifier=nli,
        evidence_token_budget=runtime["evidence_token_budget"],
    )
    record = QARecord(
        runtime["system"], runtime["evidence_token_budget"], generator, nli, data["request"]
    )
    result = pipeline._run_captured(data["retrieval_result"], record)
    if generator.position != len(generator.calls) or nli.position != len(nli.calls):
        raise ReplayError("unused recorded backend calls")
    for name in ARTIFACTS:
        if name == "runtime":  # Replay host may differ; source/policy are checked above.
            continue
        if json_bytes(record.data[name]) != json_bytes(data[name]):
            raise ReplayError(f"recomputed artifact differs: {name}")
    if record.stages != manifest["stages"]:
        raise ReplayError("stage ledger mismatch")
    return {"status": "REPLAY_MATCH", "mode": "RECORDED_SCORE_REPLAY", **result}


def main(argv=None):
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--manifest-sha256")
    args = parser.parse_args(argv)
    try:
        result = replay(args.directory, expected_manifest_sha256=args.manifest_sha256)
    except ReplayError as error:
        parser.error(str(error))
    print(json.dumps(result, ensure_ascii=False, sort_keys=True, allow_nan=False))


if __name__ == "__main__":
    main()
