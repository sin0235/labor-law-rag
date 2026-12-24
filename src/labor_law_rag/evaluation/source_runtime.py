"""Consumer cohort nguồn: input sạch, context thực và mẫu số giữ cả lỗi/abstain."""

from __future__ import annotations

import json
import logging
import re
from pathlib import Path
from threading import get_ident
from time import perf_counter

from labor_law_rag.generation.context import prompt_messages
from labor_law_rag.indexing.metadata import normalize_reference_key

from .cohort_sources import canonical, digest, strict_json
from .source_binding import _lookup, _safe


def load_source_queries(dataset_dir: Path) -> tuple[dict, list[dict]]:
    """Runtime chỉ đọc manifest và queries đã khóa, không đọc labels/records."""
    root = _safe(dataset_dir)
    manifest_path = _safe(root / "manifest.json")
    manifest = strict_json(manifest_path.read_bytes())
    if (manifest.get("namespace"), manifest.get("artifact_kind"), manifest.get("setting")) != (
        "expand",
        "AUTO_SOURCE_EVIDENCE_COHORT",
        "TLCN_CORPUS_SOURCE_REFERENCE_STUDY",
    ):
        raise ValueError("Cohort nguồn sai contract")
    path = _safe(root / "queries.jsonl")
    raw = path.read_bytes()
    if digest(raw) != manifest["files_sha256"]["queries.jsonl"]:
        raise ValueError("Input query sai checksum")
    queries = [strict_json(line) for line in raw.splitlines() if line.strip()]
    seen = set()
    for row in queries:
        if (
            set(row) != {"query_id", "question", "task_mode"}
            or row["task_mode"] != "NORMATIVE_QA"
            or any(
                not isinstance(row[k], str) or not row[k].strip() for k in ("query_id", "question")
            )
            or row["query_id"] in seen
        ):
            raise ValueError("Input query ngoài allowlist hoặc trùng ID")
        seen.add(row["query_id"])
    count = manifest["counts"]["queries"]
    if not queries or type(count) is not int or len(queries) != count:
        raise ValueError("Input cohort rỗng hoặc khác counts")
    return manifest, queries


def _select_execution_queries(queries, query_ids):
    if query_ids is None:
        return queries
    if (
        not isinstance(query_ids, list)
        or not query_ids
        or any(not isinstance(q, str) or not q.strip() for q in query_ids)
        or len(set(query_ids)) != len(query_ids)
        or not set(query_ids) <= {q["query_id"] for q in queries}
    ):
        raise ValueError("execution_query_ids phải là subset input không rỗng, không trùng")
    selected = set(query_ids)
    return [q for q in queries if q["query_id"] in selected]


def _selection_commitment(source_hash, queries_hash, query_ids):
    return {
        "namespace": "expand",
        "status": "QUERY_SELECTION_PRECOMMITTED",
        "source_manifest_sha256": source_hash,
        "queries_sha256": queries_hash,
        "execution_query_ids": query_ids,
        "code_sha256": digest(Path(__file__).read_bytes()),
    }


def _execution_queries(queries, manifest, receipt, run):
    """Chỉ nhận selection đã ghi trước inference; không suy selection từ output."""
    query_ids = receipt.get("execution_query_ids")
    if query_ids is None:
        if (
            "execution_selection_sha256" in receipt
            or "executed_query_count" in receipt
            or (Path(run) / "execution_selection.json").exists()
            or (Path(run) / "execution_selection.json").is_symlink()
        ):
            raise ValueError("Receipt thiếu execution selection")
        return queries
    selected = _select_execution_queries(queries, query_ids)
    raw = _safe(Path(run) / "execution_selection.json").read_bytes()
    if (
        query_ids != sorted(query_ids)
        or receipt.get("executed_query_count") != len(selected)
        or receipt.get("query_count") != len(queries)
        or digest(raw) != receipt.get("execution_selection_sha256")
        or strict_json(raw)
        != _selection_commitment(
            receipt.get("source_manifest_sha256"),
            manifest["files_sha256"]["queries.jsonl"],
            query_ids,
        )
        or receipt.get("code_sha256") != digest(Path(__file__).read_bytes())
    ):
        raise ValueError("Receipt execution selection khác precommit/input/code")
    return selected


class _Capture(logging.Handler):
    """Dùng hook QA hiện có; không thay input/context hoặc prompt của consumer."""

    def __init__(self):
        super().__init__(logging.DEBUG)
        self.thread_id = get_ident()
        self.events = []

    def emit(self, record):
        if record.thread == self.thread_id:
            event = strict_json(record.getMessage().encode())
            if not isinstance(event, dict):
                raise ValueError("QA trace phải là object")
            self.events.append(event)


def _prompt_messages_match(actual, expected):
    """Trace canonical đổi thứ tự khóa JSON; giữ nguyên mọi giá trị, mảng và chỉ dẫn."""
    if actual == expected:
        return True
    if not isinstance(actual, list) or len(actual) != len(expected):
        return False
    decoder = json.JSONDecoder()
    for observed, rendered in zip(actual, expected, strict=True):
        if (
            not isinstance(observed, dict)
            or set(observed) != {"role", "content"}
            or observed["role"] != rendered["role"]
        ):
            return False
        left, right = observed["content"], rendered["content"]
        if left == right:
            continue
        if rendered["role"] != "user" or not isinstance(left, str):
            return False
        start = right.find("{")
        if start < 0 or left[:start] != right[:start]:
            return False
        try:
            value, end = decoder.raw_decode(left[start:])
            _value, expected_end = decoder.raw_decode(right[start:])
            left_json, right_json = left[start : start + end], right[start : start + expected_end]
            if (
                not isinstance(value, dict)
                or left[start + end :] != right[start + expected_end :]
                or json.dumps(value, ensure_ascii=False, separators=(",", ":")) != left_json
                or canonical(strict_json(left_json.encode()))
                != canonical(strict_json(right_json.encode()))
            ):
                return False
        except (ValueError, TypeError):
            return False
    return True


def _context_rows(events):
    """Chỉ chiếu context khớp prompt của lần generation đã thực sự hoàn tất."""
    used, context, feedback, started, bound = {}, None, None, False, False
    for event in events:
        stage = event.get("stage")
        if stage == "GENERATOR_CONTEXT":
            context = event["context"]
            started, bound = False, False
        elif stage == "GENERATION_START":
            started, bound = True, False
            feedback = event.get("repair_feedback")
        elif stage == "MODEL_INPUT" and started:
            if context is None or not _prompt_messages_match(
                event["messages"],
                prompt_messages(
                    context, repair_feedback=feedback, output_token_budget=event["max_new_tokens"]
                ),
            ):
                raise ValueError("Context không khớp prompt thực của model")
            bound = True
        elif stage == "GENERATION_FINISH" and started:
            if not bound:
                raise ValueError("Generation thiếu binding prompt/context")
            used[digest(canonical(context))] = context
            started, bound = False, False
    rows = []
    for context_hash, value in used.items():
        for evidence in value["evidence"]:
            citation = evidence["citation"]
            locator = citation["locator"]
            articles = re.findall(
                r"(?:\bĐiều\s+|\bARTICLE:)(\d+[a-zđ]?)(?!\w)", locator, re.IGNORECASE
            )
            number = citation.get("document_number")
            article_key = (
                f"{normalize_reference_key(number).upper()}::article:{articles[0].casefold()}"
                if len(articles) == 1 and isinstance(number, str)
                else None
            )
            rows.append(
                {
                    "evidence_id": evidence["evidence_id"],
                    "article_key": article_key,
                    "text": evidence["text"],
                    "citation": citation,
                    "version_id": citation["version_id"],
                    "context_sha256": context_hash,
                }
            )
    return rows


def _retrieval_keys(events, metadata_rows):
    """Chiếu checkpoint qua metadata đã khóa; support unit giữ vị trí không có Điều."""
    unit_keys = {row["unit_id"]: None for row in metadata_rows}
    source_keys = {row["source_entity_id"]: set() for row in metadata_rows}
    units = {row["unit_id"]: row for row in metadata_rows}
    for reference, members in _lookup(metadata_rows).items():
        number, article = reference.split("::article:", 1)
        key = number.upper() + "::article:" + article
        for row in members:
            unit_keys[row["unit_id"]] = key
            source_keys[row["source_entity_id"]].add(key)
    result = {"pre_rerank": [], "post_rerank": []}
    stages = {"RRF": "pre_rerank", "RERANKER": "post_rerank"}
    for event in events:
        if event.get("stage") not in stages:
            continue
        keys = []
        for row in event["candidates"]:
            unit_id, source_id = row.get("unit_id"), row.get("source_entity_id")
            if unit_id is not None:
                if unit_id not in units or source_id != units[unit_id]["source_entity_id"]:
                    raise ValueError("Candidate không khớp unit/source metadata")
                key = unit_keys[unit_id]
            elif source_id in source_keys:
                values = source_keys[source_id]
                key = next(iter(values)) if len(values) == 1 else None
            else:
                raise ValueError("Candidate không có trong metadata")
            keys.append(key)
        result[stages[event["stage"]]] = keys
    return result


def run_source_queries(
    dataset_dir: Path,
    binding_path: Path,
    pipelines: dict,
    output_dir: Path,
    *,
    family_audit_dir: Path | None = None,
    execution_query_ids: list[str] | None = None,
) -> dict:
    """Tính trọn pipeline.run; thời gian khởi tạo do caller ghi riêng."""
    manifest, queries = load_source_queries(dataset_dir)
    execution_queries = _select_execution_queries(queries, execution_query_ids)
    selected_ids = (
        sorted(q["query_id"] for q in execution_queries)
        if execution_query_ids is not None
        else None
    )
    binding = strict_json(_safe(binding_path).read_bytes())
    if (
        binding.get("namespace") != "expand"
        or binding.get("status") != "LOCATOR_BINDING_AUDITED"
        or binding.get("source_manifest_sha256")
        != digest((Path(dataset_dir) / "manifest.json").read_bytes())
        or set(pipelines) != {"B0", "C1"}
    ):
        raise ValueError("Binding/input không khớp hoặc thiếu cặp B0/C1")
    commitment = None
    if family_audit_dir is not None:
        audit_raw = _safe(_safe(family_audit_dir) / "manifest.json").read_bytes()
        audit = strict_json(audit_raw)
        if (
            audit.get("namespace") != "expand"
            or audit.get("artifact_kind") != "SOURCE_GOLD_FAMILY_AUDIT"
            or audit.get("status") != "FAMILY_CLOSURE_AUDITED"
            or audit.get("source_manifest_sha256") != binding["source_manifest_sha256"]
            or audit.get("counts", {}).get("queries") != len(queries)
            or not isinstance(audit.get("gold_manifest_sha256"), str)
            or not re.fullmatch(r"[0-9a-f]{64}", audit["gold_manifest_sha256"])
        ):
            raise ValueError("Manifest family/gold không khớp input trước inference")
        commitment = {
            "family_audit_manifest_sha256": digest(audit_raw),
            "gold_manifest_sha256": audit["gold_manifest_sha256"],
            "scoring_code_sha256": {
                name: digest(Path(__file__).with_name(name).read_bytes())
                for name in ("source_scoring.py", "scoring.py", "source_evidence.py")
            },
        }
    metadata_rows = {}
    for system, pipeline in pipelines.items():
        metadata = _safe(pipeline.retriever.metadata_dir)
        raw_metadata = _safe(metadata / "metadata.jsonl").read_bytes()
        if (
            pipeline.system != system
            or pipeline.retriever.snapshot_cutoff != binding["snapshot_cutoff"]
            or digest(_safe(metadata / "index_manifest.json").read_bytes())
            != binding["index_inputs"][system]["index_manifest_sha256"]
            or digest(raw_metadata) != binding["index_inputs"][system]["metadata_sha256"]
        ):
            raise ValueError("Consumer không nạp đúng view corpus đã đối chiếu")
        metadata_rows[system] = [strict_json(line) for line in raw_metadata.splitlines()]
    models = [p.generator.model_info for p in pipelines.values()]
    if models[0] != models[1]:
        raise ValueError("B0/C1 phải dùng cùng generator/model revision")
    output = _safe(output_dir)
    output.mkdir(parents=True, exist_ok=False)
    selection_raw = None
    if selected_ids is not None:
        selection_raw = canonical(
            _selection_commitment(
                binding["source_manifest_sha256"],
                manifest["files_sha256"]["queries.jsonl"],
                selected_ids,
            )
        )
        with (output / "execution_selection.json").open("xb") as stream:
            stream.write(selection_raw)
    logger = logging.getLogger("labor_law_rag.qa_debug")
    old_level, old_disabled = logger.level, logger.disabled
    logger.setLevel(logging.DEBUG)
    logger.disabled = False
    prediction_path, trace_path = output / "predictions.jsonl", output / "consumer_trace.jsonl"
    completed, failed = 0, 0
    try:
        with prediction_path.open("xb") as predictions, trace_path.open("xb") as traces:
            for query in execution_queries:
                for system in ("B0", "C1"):
                    capture = _Capture()
                    logger.addHandler(capture)
                    started = perf_counter()
                    qa_trace = None
                    try:
                        result = pipelines[system].run(query["question"])
                        qa_trace = result.get("trace")
                        response = result["response"]
                        if not isinstance(response.get("answer"), str) or response.get(
                            "status"
                        ) not in {
                            "ANSWERED",
                            "PARTIAL",
                            "INSUFFICIENT_EVIDENCE",
                            "NEED_TIME_CLARIFICATION",
                            "NEED_CASE_FACT_CLARIFICATION",
                            "RUN_FAILURE",
                        }:
                            raise ValueError("QA response ngoài contract")
                        record = {
                            "query_id": query["query_id"],
                            "system": system,
                            "run_status": "RUN_FAILURE"
                            if response["status"] == "RUN_FAILURE"
                            else "COMPLETED",
                            "answer": response["answer"],
                            "status": response["status"],
                            "reason_code": response.get("reason_code"),
                            "abstained": response["status"] not in {"ANSWERED", "PARTIAL"},
                            "contexts": _context_rows(capture.events),
                            "retrieval": _retrieval_keys(capture.events, metadata_rows[system]),
                            "response": response,
                        }
                    except Exception as error:
                        logging.getLogger(__name__).exception(
                            "Không hoàn tất source query %s/%s", system, query["query_id"]
                        )
                        record = {
                            "query_id": query["query_id"],
                            "system": system,
                            "run_status": "RUN_FAILURE",
                            "answer": "",
                            "status": None,
                            "reason_code": "CONSUMER_EXECUTION_ERROR",
                            "abstained": True,
                            "contexts": [],
                            "retrieval": {"pre_rerank": [], "post_rerank": []},
                            "error": f"{type(error).__name__}: {error}",
                        }
                    finally:
                        logger.removeHandler(capture)
                    record["latency_seconds"] = perf_counter() - started
                    failed += record["run_status"] == "RUN_FAILURE"
                    completed += record["run_status"] == "COMPLETED"
                    predictions.write(canonical(record))
                    traces.write(
                        canonical(
                            {
                                "query_id": query["query_id"],
                                "system": system,
                                "events": capture.events,
                                "qa_trace": qa_trace,
                            }
                        )
                    )
                    predictions.flush()
                    traces.flush()
                    print(
                        json.dumps(
                            {
                                "namespace": "expand",
                                "phase": "QUERY_RESULT",
                                "query_id": query["query_id"],
                                "system": system,
                                "run_status": record["run_status"],
                                "status": record["status"],
                                "reason_code": record.get("reason_code"),
                                "abstained": record["abstained"],
                                "generator_output_received": (
                                    qa_trace.get("generator_output_received")
                                    if isinstance(qa_trace, dict)
                                    else None
                                ),
                                "latency_seconds": record["latency_seconds"],
                            },
                            ensure_ascii=False,
                        ),
                        flush=True,
                    )
    finally:
        logger.setLevel(old_level)
        logger.disabled = old_disabled
    if (
        selection_raw is not None
        and (output / "execution_selection.json").read_bytes() != selection_raw
    ):
        raise ValueError("Execution selection đã đổi trong khi chạy")
    receipt = {
        "schema_version": 1,
        "namespace": "expand",
        "scope": "SOURCE_REFERENCE_PAIRED_EVALUATION",
        "status": "CONSUMER_RUN_FINISHED",
        "query_count": len(queries),
        "prediction_count": completed + failed,
        "completed": completed,
        "failed": failed,
        "generator": models[0],
        "source_manifest_sha256": digest((Path(dataset_dir) / "manifest.json").read_bytes()),
        "queries_sha256": manifest["files_sha256"]["queries.jsonl"],
        "binding_sha256": digest(Path(binding_path).read_bytes()),
        "evaluation_label_commitment": commitment,
        "code_sha256": digest(Path(__file__).read_bytes()),
        "output_sha256": {p.name: digest(p.read_bytes()) for p in (prediction_path, trace_path)},
        "latency_scope": "PIPELINE_RUN_CALL",
        "runtime_activated": False,
        "normative_gold_certified": False,
        "responsible_person": "Trần Phúc Toàn",
    }
    if selected_ids is not None:
        assert selection_raw is not None
        receipt.update(
            execution_query_ids=selected_ids,
            executed_query_count=len(execution_queries),
            execution_selection_sha256=digest(selection_raw),
        )
    (output / "execution_receipt.json").write_bytes(canonical(receipt))
    return receipt


def main(argv=None):
    import argparse
    import json

    from labor_law_rag.api.service import QAService

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", type=Path, required=True)
    parser.add_argument("--binding", type=Path, required=True)
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--family-audit", type=Path)
    parser.add_argument("--execute-query-id", action="append")
    args = parser.parse_args(argv)
    started = perf_counter()
    service = QAService.from_config(args.config)
    initialization_seconds = perf_counter() - started
    receipt = run_source_queries(
        args.dataset,
        args.binding,
        {key.upper(): value for key, value in service.pipelines.items()},
        args.output_dir,
        family_audit_dir=args.family_audit,
        execution_query_ids=args.execute_query_id,
    )
    startup = {
        "namespace": "expand",
        "initialization_seconds": initialization_seconds,
        "config_sha256": digest(args.config.read_bytes()),
        "execution_receipt_sha256": digest(
            (args.output_dir / "execution_receipt.json").read_bytes()
        ),
    }
    with (args.output_dir / "initialization_receipt.json").open("xb") as stream:
        stream.write(canonical(startup))
    print(
        json.dumps(
            {key: receipt[key] for key in ("status", "query_count", "completed", "failed")},
            ensure_ascii=False,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
