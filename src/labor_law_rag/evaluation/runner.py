"""Fixture M1 runner with separate oracle loading and isolated run directories."""

from __future__ import annotations

import argparse
import hashlib
import json
import logging
import sys
import time
import uuid
from datetime import UTC, datetime
from pathlib import Path

from labor_law_rag.retrieval.evidence import build_packet
from labor_law_rag.retrieval.graph import GraphInputError, GraphStore, expand_from_seeds

from .adapters import FixtureInputAdapter, PacketInputAdapter
from .metrics import case_metrics, evaluate, summarize
from .records import atomic_write, json_bytes, jsonl_bytes, sha256

logger = logging.getLogger(__name__)


def _read_jsonl(path: Path) -> list[dict]:
    rows = []
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if line.strip():
            row = json.loads(line)
            if not isinstance(row, dict):
                raise GraphInputError("INVALID_JSONL", f"{path.name}:{number}")
            rows.append(row)
    return rows


def _record_error(record: dict, exc: Exception, stage: str) -> None:
    record["outcome"] = "ERROR"
    record["error_type"] = type(exc).__name__
    record["error_reason_code"] = (
        exc.reason_code if isinstance(exc, GraphInputError) else "PIPELINE_ERROR"
    )
    record["error_message"] = str(exc)
    record["decision_stage"] = stage
    record["decisions"] = [{"stage": stage, "reason_code": record["error_reason_code"]}]


def run_fixture(
    fixtures: Path, output_root: Path, *, packet_dir: Path | None = None
) -> tuple[Path, dict]:
    fixtures = Path(fixtures).resolve()
    output_root = Path(output_root).resolve()
    project_root = Path(__file__).resolve().parents[3]
    if not output_root.is_relative_to(project_root):
        raise GraphInputError("INVALID_OUTPUT_PATH", "output must be inside project root")
    if output_root == fixtures or fixtures in output_root.parents:
        raise GraphInputError("INVALID_OUTPUT_PATH", "run output must be outside fixture inputs")
    if packet_dir is not None:
        packet_dir = Path(packet_dir).resolve()
        if (
            not packet_dir.is_dir()
            or output_root == packet_dir
            or packet_dir in output_root.parents
        ):
            raise GraphInputError(
                "INVALID_OUTPUT_PATH", "packet input directory must exist and be separate"
            )
    graph = GraphStore.load(fixtures)
    files = (
        "graph_nodes.jsonl",
        "graph_edges.jsonl",
        "units.jsonl",
        "cases.jsonl",
        "expected.jsonl",
    )
    hashes = graph.manifest["output_sha256"]
    for name in files:
        if hashes.get(name) != sha256(fixtures / name):
            raise GraphInputError("CHECKSUM_MISMATCH", name)
    units, cases = _read_jsonl(fixtures / "units.jsonl"), _read_jsonl(fixtures / "cases.jsonl")
    run_id = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ") + "-" + uuid.uuid4().hex[:8]
    run_dir = output_root / run_id
    run_dir.mkdir(parents=True, exist_ok=False)
    if packet_dir is None:
        fixture_adapter: FixtureInputAdapter | None = FixtureInputAdapter()
        packet_adapter: PacketInputAdapter | None = None
        adapter_name = fixture_adapter.name
    else:
        fixture_adapter = None
        packet_adapter = PacketInputAdapter()
        adapter_name = packet_adapter.name
    packet_hashes = {}
    records = []
    packets: dict[int, dict] = {}
    traces: dict[int, dict] = {}
    seen_case_ids: set[str] = set()
    # Expected is opened only after the consumer pipeline has produced every packet.
    for index, case in enumerate(cases):
        started = time.perf_counter()
        case_id = case.get("case_id")
        if not isinstance(case_id, str) or not case_id:
            case_id = f"invalid-case-{index:03d}"
        raw_query = case.get("query")
        query_input = raw_query if isinstance(raw_query, dict) else {}
        record = {
            "schema_version": "graph-evidence.m1",
            "run_id": run_id,
            "case_id": case_id,
            "evaluation_mode": graph.manifest.get("evaluation_mode"),
            "adapter_name": adapter_name,
            "query_id": query_input.get("query_id"),
            "intent": query_input.get("intent"),
            "snapshot_cutoff": graph.manifest["snapshot_cutoff"],
            "graph_snapshot_id": graph.manifest["graph_snapshot_id"],
            "input_hashes": {name: hashes[name] for name in files},
            "config_hash": None,
            "policy_version": None,
            "pipeline_version": "graph-evidence.m1",
            "seed_ids": [],
            "expanded_ids": [],
            "selected_evidence_ids": [],
            "path_ids": [],
            "packet_status": None,
            "decision_stage": None,
            "rejected_reason_codes": [],
            "expected_checks": None,
            "actual_checks": None,
            "check_results": None,
            "outcome": "ERROR",
            "error_type": None,
            "error_reason_code": None,
            "error_message": None,
            "metrics": None,
            "metric_denominators": None,
            "stage_latency_ms": {},
            "output_paths": {},
        }
        stage = "CASE_SCHEMA"
        stage_started = None
        try:
            if case.get("case_id") != case_id or case_id in seen_case_ids:
                raise GraphInputError("INVALID_CASE_ID", case_id)
            seen_case_ids.add(case_id)
            if not isinstance(case.get("config"), dict):
                raise GraphInputError("MISSING_CONFIG", case_id)
            if not isinstance(case.get("query"), dict) or not isinstance(case.get("hits"), list):
                raise GraphInputError("INVALID_CASE", "query/hits")
            record["config_hash"] = hashlib.sha256(json_bytes(case["config"])).hexdigest()
            record["policy_version"] = case["config"].get("policy_version", "m1")
            stage = "ADAPTER"
            stage_started = time.perf_counter()
            if fixture_adapter is not None:
                query, seeds, registry = fixture_adapter.adapt_case(case, units, graph.manifest)
                record["stage_latency_ms"]["adapter"] = round(
                    (time.perf_counter() - stage_started) * 1000, 3
                )
                record["seed_ids"] = [seed["source_entity_id"] for seed in seeds]
                stage = "TRAVERSAL"
                stage_started = time.perf_counter()
                expansion = expand_from_seeds(graph, registry, query, seeds, case["config"])
                record["stage_latency_ms"]["expansion"] = round(
                    (time.perf_counter() - stage_started) * 1000, 3
                )
                stage = "PACKET"
                stage_started = time.perf_counter()
                packet = build_packet(graph, registry, query, expansion)
                record["stage_latency_ms"]["packet"] = round(
                    (time.perf_counter() - stage_started) * 1000, 3
                )
            else:
                assert packet_adapter is not None and packet_dir is not None
                path = packet_dir / f"case_{index:03d}.json"
                packet_hashes[path.name] = sha256(path)
                record["input_hashes"]["packet"] = packet_hashes[path.name]
                packet = packet_adapter.adapt(path, units, graph)
                if packet["query_context"] != case["query"]:
                    raise GraphInputError("PACKET_QUERY_MISMATCH", case_id)
                if packet["status"] != "UNSUPPORTED" and any(
                    packet["budget"].get(key) != value for key, value in case["config"].items()
                ):
                    raise GraphInputError("INVALID_PACKET_BUDGET", "case config")
                record["stage_latency_ms"]["adapter"] = round(
                    (time.perf_counter() - stage_started) * 1000, 3
                )
                record["seed_ids"] = [
                    row["entity_id"] for row in packet["candidate_refs"] if row["origin"] == "SEED"
                ]
                expansion = {
                    "status": "UNSUPPORTED" if packet["status"] == "UNSUPPORTED" else "OK",
                    "candidates": packet["candidate_refs"],
                    "decisions": packet["diagnostics"],
                    "paths": packet["paths"],
                    "source": "PACKET_REPLAY",
                }
            packets[index] = packet
            traces[index] = expansion
            record["expanded_ids"] = [row["entity_id"] for row in expansion["candidates"]]
            record["selected_evidence_ids"] = [
                row["evidence_id"] for row in packet["evidence_nodes"]
            ]
            record["path_ids"] = [row["path_id"] for row in packet["paths"]]
            record["packet_status"] = packet["status"]
            record["decisions"] = expansion.get("decisions", [])
            record["rejected_reason_codes"] = sorted(
                {
                    row["reason_code"]
                    for row in record["decisions"]
                    if row["reason_code"] != "ACCEPTED"
                }
            )
            record["decision_stage"] = (
                ("PACKET_VALIDATION" if packet_dir is not None else "TRAVERSAL")
                if expansion["status"] == "OK"
                else "PROFILE"
            )
        except Exception as exc:
            logger.exception("Consumer failed for case %s at stage %s", case_id, stage)
            _record_error(record, exc, stage)
            if stage_started is not None and stage in {"ADAPTER", "TRAVERSAL", "PACKET"}:
                key = {"ADAPTER": "adapter", "TRAVERSAL": "expansion", "PACKET": "packet"}[stage]
                record["stage_latency_ms"].setdefault(
                    key, round((time.perf_counter() - stage_started) * 1000, 3)
                )
        record["stage_latency_ms"]["consumer"] = round((time.perf_counter() - started) * 1000, 3)
        records.append(record)
    try:
        expected_rows = _read_jsonl(fixtures / "expected.jsonl")
        expected = {row["case_id"]: row for row in expected_rows}
        if len(expected) != len(expected_rows) or set(expected) != {
            row["case_id"] for row in records
        }:
            raise GraphInputError("INVALID_ORACLE", "case IDs")
        for index, record in enumerate(records):
            case_id = record["case_id"]
            oracle = expected[case_id]
            record["expected_checks"] = oracle
            if record["error_reason_code"] == "INVALID_CASE_ID":
                continue
            if index not in packets:
                if "error_reason_code" in oracle:
                    matched = record["error_reason_code"] == oracle["error_reason_code"]
                    record["actual_checks"] = {"error_reason_code": record["error_reason_code"]}
                    record["check_results"] = {"error_reason_code": matched}
                    record["outcome"] = "PASS" if matched else "FAIL"
                continue
            stage_started = time.perf_counter()
            try:
                packet = packets[index]
                actual, checks, outcome = evaluate(packet, oracle)
                record["actual_checks"] = actual
                record["check_results"] = checks
                record["outcome"] = outcome
                record["metrics"] = case_metrics(packet, oracle)
                record["metric_denominators"] = {
                    key: value["denominator"]
                    for key, value in record["metrics"].items()
                    if isinstance(value, dict) and "denominator" in value
                }
                safe_name = f"case_{index:03d}"
                packet_path = run_dir / "packets" / f"{safe_name}.json"
                trace_path = run_dir / "traces" / f"{safe_name}.json"
                atomic_write(packet_path, json_bytes(packet))
                atomic_write(trace_path, json_bytes(traces[index]))
                record["output_paths"] = {
                    "packet": packet_path.relative_to(run_dir).as_posix(),
                    "trace": trace_path.relative_to(run_dir).as_posix(),
                }
                record["stage_latency_ms"]["evaluation"] = round(
                    (time.perf_counter() - stage_started) * 1000, 3
                )
            except Exception as exc:
                logger.exception("Evaluation failed for case %s", case_id)
                _record_error(record, exc, "EVALUATION")
                record["stage_latency_ms"]["evaluation"] = round(
                    (time.perf_counter() - stage_started) * 1000, 3
                )
    except Exception as exc:
        logger.exception("Oracle evaluation failed")
        for record in records:
            if record["outcome"] == "ERROR":
                record["oracle_error"] = {"type": type(exc).__name__, "message": str(exc)}
            else:
                _record_error(record, exc, "EVALUATION")
    summary = summarize(records)
    atomic_write(run_dir / "records.jsonl", jsonl_bytes(records))
    atomic_write(run_dir / "summary.json", json_bytes(summary))
    run_status = (
        "SUCCEEDED"
        if not summary["outcomes"]["FAIL"] and not summary["outcomes"]["ERROR"]
        else "FAILED"
    )
    accepted = next(
        (
            step
            for packet in packets.values()
            for path in packet.get("paths", [])
            for step in path["steps"]
        ),
        None,
    )
    rejected = next(
        (
            decision
            for trace in traces.values()
            for decision in trace.get("decisions", [])
            if decision.get("reason_code") != "ACCEPTED"
        ),
        None,
    )
    accepted_text = (
        f"`{accepted['edge_id']}` ({accepted['edge_type']}, {accepted['traversal_direction']})"
        if accepted
        else "không có"
    )
    rejected_text = (
        f"`{rejected.get('edge_id')}` → `{rejected['reason_code']}`" if rejected else "không có"
    )
    report = (
        f"# Tổng kết chạy fixture\n\nRun ID: `{run_id}`. Trạng thái: `{run_status}`.\n\n"
        f"## Thành phần đã chạy trong run này\n\nAdapter `{adapter_name}`; GraphStore, kiểm tra evidence packet và evaluation runner. "
        "Profile được thực thi: `LEGAL_STATE` tại một ngày.\n\n"
        "## Căn cứ và quyết định thiết kế\n\nĐối chiếu endpoint theo proposal A.6 và gọi "
        "validator snapshot độc lập; dùng interval từ logical unit và roles tường minh. "
        "Hop ngữ nghĩa tách số bước vật lý; config từng case nằm trong `cases.jsonl`.\n\n"
        "## Kiểm tra của lần chạy này\n\n"
        f"PASS {summary['outcomes']['PASS']}; FAIL {summary['outcomes']['FAIL']}; "
        f"ERROR {summary['outcomes']['ERROR']}; SKIPPED_UNSUPPORTED {summary['outcomes']['SKIPPED_UNSUPPORTED']}. "
        "Input/config/source/output SHA-256 và môi trường ghi trong `run.json`; "
        "decision và metric ghi trong `records.jsonl`/`summary.json`.\n\n"
        f"Ví dụ path được nhận: {accepted_text}. Ví dụ cạnh bị loại: {rejected_text}.\n\n"
        "## Giới hạn\n\nDữ liệu `SYNTHETIC` chỉ kiểm logic pipeline, không là benchmark pháp lý. "
        "History, applicability, retrieval thật và QA bridge thuộc M2; relation edge thật cần property A.6 và lineage từ upstream.\n"
    )
    atomic_write(run_dir / "REPORT.md", report.encode("utf-8"))
    source_root = Path(__file__).resolve().parents[1]
    source_files = sorted((source_root / "retrieval").glob("*.py"))
    source_files += sorted((source_root / "evaluation").glob("*.py"))
    run = {
        "schema_version": "graph-evidence.m1",
        "run_id": run_id,
        "status": run_status,
        "evaluation_mode": graph.manifest.get("evaluation_mode"),
        "graph_role": graph.manifest["graph_role"],
        "adapter_name": adapter_name,
        "packet_input_hashes": packet_hashes,
        "graph_snapshot_id": graph.manifest["graph_snapshot_id"],
        "input_hashes": {name: sha256(fixtures / name) for name in (*files, "manifest.json")},
        "config_hashes": {row["case_id"]: row["config_hash"] for row in records},
        "source_hashes": {
            path.relative_to(source_root).as_posix(): sha256(path) for path in source_files
        },
        "git": {
            "revision": None,
            "dirty": None,
            "status_available": False,
            "reason": "DISABLED_FOR_LOCAL_REVIEW",
        },
        "python": sys.version,
        "summary": summary,
        "output_hashes": {
            path.relative_to(run_dir).as_posix(): sha256(path)
            for path in sorted(run_dir.rglob("*"))
            if path.is_file()
        },
    }
    atomic_write(run_dir / "run.json", json_bytes(run))
    return run_dir, run


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--adapter", choices=["fixture", "packet"], default="fixture")
    parser.add_argument(
        "--packets", type=Path, help="Directory with case_000.json etc., ordered as cases.jsonl"
    )
    parser.add_argument("--fixtures", type=Path, required=True)
    parser.add_argument("--output-root", type=Path, required=True)
    args = parser.parse_args()
    if (args.adapter == "packet") != (args.packets is not None):
        parser.error("--adapter packet requires --packets; fixture does not use --packets")
    try:
        run_dir, run = run_fixture(args.fixtures, args.output_root, packet_dir=args.packets)
    except (GraphInputError, ValueError, OSError) as exc:
        parser.error(str(exc))
    print(
        json.dumps(
            {"run_dir": str(run_dir), "status": run["status"], "summary": run["summary"]},
            ensure_ascii=False,
            indent=2,
        )
    )
    if run["status"] != "SUCCEEDED":
        raise SystemExit(1)


if __name__ == "__main__":
    main()
