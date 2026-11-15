"""Chạy post-RRF replay hai pha trên CPU cho 3 hệ họ C1 trên corpus rebuild v51.

Giai đoạn 1 (`prepare`): nạp `C1Pipeline` + `GraphStore` một lần, fork worker để chạy
`prepare_post_rrf` cho 429 lượt `(system, query_id)` từ `fused_top` đã kiểm SHA256
của lô `364ad5b`, lưu checkpoint nén gọn, xuất `rerank_tasks.jsonl` đã gộp trùng
theo `(query_id, unit_id)` và `smoke_parity_expected.json` để kiểm chéo trên GPU.

Giai đoạn 2 (`finalize`): nhận `reranker_scores.jsonl` từ phiên GPU Kaggle, fork
worker chạy `finish_post_rrf` (`select_c1_evidence` với tokenizer `Qwen/Qwen3-8B-AWQ`
và budget 4096), giữ nguyên `<=200` ứng viên sau rerank và xuất `out/results.jsonl`
kèm `completion_receipt.json` và `SHA256SUMS`.
"""

from __future__ import annotations

import argparse
import copy
import dataclasses
import gc
import gzip
import hashlib
import json
import math
import multiprocessing as mp
import os
import pickle
import sys
import time
from collections import defaultdict
from pathlib import Path
from types import MappingProxyType
from typing import Any

ROOT = Path("/home/sin235/Projects/TLCN")
sys.path[:0] = [str(ROOT), str(ROOT / "src")]

os.environ.setdefault("USE_TF", "0")
os.environ.setdefault("USE_FLAX", "0")
os.environ.setdefault("TOKENIZERS_PARALLELISM", "false")
os.environ.setdefault("XLA_PYTHON_CLIENT_PREALLOCATE", "false")

CORPUS = ROOT / "data/processed/expand/2026-09-04/rebuild_primary_2026-11-14_v51"
INDEX = ROOT / "artifacts/indexes/expand/rebuild_2026-11-14_c1_v51layer/c1"
GRAPH = ROOT / "artifacts/indexes/expand/rebuild_2026-11-14/graph_v51layer"
TASK = ROOT / "artifacts/runs/expand/corpus_primary_rebuild_2026-11-14"
DEFAULT_WORK_DIR = TASK / "replay_2026-11-15"
PANEL_PATH = TASK / "panel_config.json"
RECORDS_PATH = (
    ROOT / "data/processed/expand/evaluation/official_qa_source_2026-11-01_v1/records.jsonl"
)
GRAPH_CONFIG_PATH = ROOT / "configs/retrieval/c1_full.json"

SMOKE_QUERY_IDS = (
    "official-qa:48bb546c50d0cef3e4ef",
    "official-qa:4660ebf67f76101f7492",
    "official-qa:a3e02a0bc3f597407d6b",
)
SYSTEM_ORDER = ("C1", "C1-BM25", "C1-AITeamVN")
SOURCE_RESULTS = {
    "C1": TASK / "q1_v1_output/out/results.jsonl",
    "C1-BM25": TASK / "q2_bm25_v1_output/out/results.jsonl",
    "C1-AITeamVN": TASK / "q2_aiteamvn_v1_output/out/results.jsonl",
}
CONTEXT_TOKENIZER = {
    "name": "Qwen/Qwen3-8B-AWQ",
    "revision": "4da05a8edb55c6046cce958586c33b61da07bb79",
}
CONTEXT_TOKEN_BUDGET = 4096
EXPECTED_GRAPH = {"nodes": 54704, "edges": 116563, "HAS_VERSION": 25741}

# Biến toàn cục cấp tiến trình để dùng lại bộ nhớ read-only sau fork trên Linux.
_WORKER_PIPE: Any = None
_WORKER_METADATA: list[dict[str, Any]] = []
_WORKER_CHECKPOINT_DIR: Path | None = None
_WORKER_TASKS_BY_KEY: dict[tuple[str, str], dict[str, Any]] = {}
_WORKER_SCORES_BY_QID: dict[str, dict[str, float]] = {}
_WORKER_RERANKER_META: dict[str, Any] = {}
_WORKER_SOURCE_SHA: dict[str, str] = {}
_WORKER_TIER2_RECEIPT_SHA: str | None = None


def sha256_file(path: Path) -> str:
    """Tính SHA256 theo khối 1 MiB để đối soát lineage."""
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def read_json(path: Path) -> Any:
    """Đọc tệp JSON UTF-8."""
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path: Path, payload: Any) -> None:
    """Ghi tệp JSON an toàn theo mẫu `.tmp` -> rename."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.tmp.{os.getpid()}")
    tmp.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2, default=str) + "\n", encoding="utf-8"
    )
    os.replace(tmp, path)


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    """Đọc toàn bộ bản ghi từ tệp JSONL."""
    with path.open("r", encoding="utf-8") as handle:
        return [json.loads(line) for line in handle if line.strip()]


def qid_slug(query_id: str) -> str:
    """Chuyển `query_id` thành tên tệp an toàn không đụng ký tự `:`."""
    return query_id.replace(":", "__").replace("/", "_")


def checkpoint_path(checkpoint_dir: Path, system: str, query_id: str) -> Path:
    """Đường dẫn checkpoint nén cho cặp `(system, query_id)`."""
    return checkpoint_dir / system / f"{qid_slug(query_id)}.pkl.gz"


def _unproxy(obj: Any) -> Any:
    """Chuyển `MappingProxyType` lồng trong dataclass thành `dict` để pickle được."""
    if isinstance(obj, MappingProxyType):
        return {k: _unproxy(v) for k, v in obj.items()}
    if isinstance(obj, dict):
        return {k: _unproxy(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_unproxy(v) for v in obj]
    if isinstance(obj, tuple):
        return tuple(_unproxy(v) for v in obj)
    if dataclasses.is_dataclass(obj) and not isinstance(obj, type):
        return type(obj)(
            **{field.name: _unproxy(getattr(obj, field.name)) for field in dataclasses.fields(obj)}
        )
    return obj


def _strip_heavy_response(response: dict[str, Any] | None) -> dict[str, Any] | None:
    """Lược bỏ trường nặng không dùng sau `compact()` nếu `early_response` xuất hiện."""
    if response is None:
        return None
    stripped = dict(response)
    stripped["eligibility"] = {}
    stripped["applicability"] = {"source": "RULES", "rules_sha256": None, "evaluations": []}
    stripped["channels"] = {"exact_reference": [], "dense": [], "bm25": []}
    stripped.pop("evidence_packet", None)
    return stripped


def slim_prepared(prepared: dict[str, Any]) -> dict[str, Any]:
    """Đóng gói bản `prepared` gọn để lưu checkpoint mà vẫn giữ nguyên kết quả `finish_post_rrf`."""
    prep_slim = {
        k: v
        for k, v in prepared["prep"].items()
        if k not in ("graph", "eligibility", "applicability_decisions")
    }
    prep_slim["eligibility"] = {}
    prep_slim["graph"] = None
    post_rrf = dict(prepared["post_rrf"])
    post_rrf["early_response"] = _strip_heavy_response(post_rrf.get("early_response"))
    if post_rrf.get("eligibility_context") is not None:
        post_rrf["eligibility_context"] = _unproxy(post_rrf["eligibility_context"])
    return {
        "early_response": _strip_heavy_response(prepared.get("early_response")),
        "prep": prep_slim,
        "channels": prepared["channels"],
        "post_rrf": post_rrf,
        "windows": prepared["windows"],
        "admitted": prepared["admitted"],
    }


def _compact_full(
    result: dict[str, Any], metadata: list[dict[str, Any]]
) -> tuple[dict[str, Any], dict[str, list[str]]]:
    """Thu gọn bản ghi kết quả giống `runtime.compact`, giữ đủ `reranked_candidates` (<=200)."""
    from labor_law_rag.evaluation.source_runtime import _retrieval_keys

    events = [
        {"stage": stage, "candidates": result.get(key, [])}
        for stage, key in (("RRF", "fused_candidates"), ("RERANKER", "reranked_candidates"))
    ]
    heavy = {
        "eligibility",
        "applicability",
        "evidence_packet",
        "channels",
        "fused_candidates",
        "reranked_candidates",
    }
    return {k: v for k, v in result.items() if k not in heavy}, _retrieval_keys(events, metadata)


def _light_candidates(
    hits: list[dict[str, Any]] | None, *, limit: int | None = None
) -> list[dict[str, Any]]:
    """Giữ các trường định danh, hạng và điểm của candidate; không cắt ở 100 khi `limit=None`."""
    fields = ("unit_id", "source_entity_id", "row_id", "score", "reranker_score", "rank")
    rows = hits or []
    if limit is not None:
        rows = rows[:limit]
    return [{key: hit[key] for key in fields if key in hit} for hit in rows]


def _load_validated_inputs() -> tuple[
    dict[str, Any], dict[str, str], dict[str, dict[str, dict[str, Any]]], dict[str, str]
]:
    """Nạp và kiểm tra đủ 143 câu x 3 hệ từ kết quả `364ad5b` đã khóa."""
    panel = read_json(PANEL_PATH)
    panel_queries = panel["queries"]
    if len(panel_queries) != 143:
        raise ValueError(f"Panel phải có 143 câu, hiện thấy {len(panel_queries)}")
    expected_dates = {item["query_id"]: item["legal_as_of"] for item in panel_queries}
    if len(expected_dates) != 143:
        raise ValueError("Panel có query_id trùng lặp")

    records = {row["query_id"]: row["question"] for row in read_jsonl(RECORDS_PATH)}
    missing_q = set(expected_dates) - set(records)
    if missing_q:
        raise ValueError(f"records.jsonl thiếu câu hỏi: {sorted(missing_q)[:5]}")

    source_by_sys: dict[str, dict[str, dict[str, Any]]] = {}
    source_sha: dict[str, str] = {}
    for system in SYSTEM_ORDER:
        path = SOURCE_RESULTS[system]
        source_sha[system] = sha256_file(path)
        by_qid: dict[str, dict[str, Any]] = {}
        for row in read_jsonl(path):
            if row.get("system") != system:
                continue
            qid = row["query_id"]
            if qid in by_qid:
                raise ValueError(f"Trùng query_id trong nguồn {system}: {qid}")
            if row.get("run_status") != "COMPLETED":
                raise ValueError(f"Nguồn {system}/{qid} không COMPLETED: {row.get('run_status')}")
            if qid not in expected_dates or row.get("legal_as_of") != expected_dates[qid]:
                raise ValueError(f"Lệch legal_as_of ở nguồn {system}/{qid}")
            fused_top = row.get("fused_top")
            if not isinstance(fused_top, list) or len(fused_top) != 100:
                raise ValueError(f"fused_top của {system}/{qid} không đủ 100 phần tử")
            by_qid[qid] = row
        if set(by_qid) != set(expected_dates):
            raise ValueError(f"Nguồn {system} không khớp đúng 143 query_id của panel")
        source_by_sys[system] = by_qid

    return panel, records, source_by_sys, source_sha


def _build_pipeline(*, context_tokenizer: Any = None) -> Any:
    """Khởi tạo `C1Pipeline` trên `rebuild_primary_2026-11-14_v51` và kiểm chứng đồ thị v51."""
    from labor_law_rag.retrieval.c1_pipeline import C1Pipeline

    pipe = C1Pipeline(
        INDEX,
        graph_dir=GRAPH,
        graph_config=read_json(GRAPH_CONFIG_PATH),
        context_token_budget=CONTEXT_TOKEN_BUDGET,
        context_tokenizer=context_tokenizer,
        dense_enabled=False,
    )
    graph = pipe._load_content_graph()
    has_version_count = sum(edge.get("edge_type") == "HAS_VERSION" for edge in graph.edges.values())
    if (
        len(graph.nodes) != EXPECTED_GRAPH["nodes"]
        or len(graph.edges) != EXPECTED_GRAPH["edges"]
        or has_version_count != EXPECTED_GRAPH["HAS_VERSION"]
    ):
        raise ValueError(
            f"Graph không khớp bản khóa v51: nodes={len(graph.nodes)} edges={len(graph.edges)} HAS_VERSION={has_version_count}"
        )
    return pipe


def _admitted_metrics_and_summary(
    system: str,
    query_id: str,
    legal_as_of: str,
    prepared: dict[str, Any],
    elapsed_s: float,
    metadata: list[dict[str, Any]],
) -> dict[str, Any]:
    """Trích thống kê gọn từ `prepared` để kiểm tiến độ, `discovery_only` và pre-rerank coverage."""
    from labor_law_rag.evaluation.source_runtime import _retrieval_keys

    admitted = prepared.get("admitted") or []
    windows = prepared.get("windows") or []
    early = prepared.get("early_response")
    admitted_keys = _retrieval_keys([{"stage": "RRF", "candidates": admitted}], metadata)[
        "pre_rerank"
    ]
    issue_packets = (prepared.get("post_rrf") or {}).get("issue_packets") or []
    verified_paths_len = sum(len(pkt.get("paths") or []) for pkt in issue_packets)
    disc_paths_len = sum(len(pkt.get("discovery_paths") or []) for pkt in issue_packets)
    disc_only_ev_unit_ids = sorted(
        {
            ev["unit_id"]
            for pkt in issue_packets
            for ev in (pkt.get("evidence_nodes") or [])
            if ev.get("discovery_only") is True and "unit_id" in ev
        }
    )
    return {
        "system": system,
        "query_id": query_id,
        "legal_as_of": legal_as_of,
        "early_status": early.get("status") if isinstance(early, dict) else None,
        "early_reason_code": early.get("reason_code") if isinstance(early, dict) else None,
        "admitted_len": len(admitted),
        "window_len": len(windows),
        "disc_only_admitted_len": len(disc_only_ev_unit_ids),
        "verified_paths_len": verified_paths_len,
        "disc_paths_len": disc_paths_len,
        "admitted_unit_ids": [c["unit_id"] for c in admitted],
        "discovery_only_unit_ids": disc_only_ev_unit_ids,
        "window_unit_ids": [w["unit_id"] for w in windows],
        "admitted_keys": admitted_keys,
        "prepare_s": round(elapsed_s, 3),
    }


def _prepare_worker(task_key: tuple[str, str]) -> dict[str, Any]:
    """Worker chạy `prepare_post_rrf` cho một `(system, query_id)` và lưu checkpoint nén."""
    system, query_id = task_key
    item = _WORKER_TASKS_BY_KEY[task_key]
    ckpt = checkpoint_path(_WORKER_CHECKPOINT_DIR, system, query_id)
    if (
        item["resume"]
        and ckpt.exists()
        and ckpt.stat().st_size > 0
        and task_key in item["existing_summary"]
    ):
        return item["existing_summary"][task_key]

    started = time.monotonic()
    prepared = _WORKER_PIPE.prepare_post_rrf(
        item["question"],
        item["fused_top"],
        mode="full",
        legal_as_of=item["legal_as_of"],
    )
    elapsed_s = time.monotonic() - started
    slim = slim_prepared(prepared)

    ckpt.parent.mkdir(parents=True, exist_ok=True)
    tmp = ckpt.with_name(f".{ckpt.name}.tmp.{os.getpid()}")
    with gzip.open(tmp, "wb", compresslevel=3) as sink:
        pickle.dump(slim, sink, protocol=pickle.HIGHEST_PROTOCOL)
    os.replace(tmp, ckpt)

    summary = _admitted_metrics_and_summary(
        system,
        query_id,
        item["legal_as_of"],
        prepared,
        elapsed_s,
        _WORKER_METADATA,
    )
    del prepared, slim
    gc.collect()
    return summary


def _load_existing_summary(summary_path: Path) -> dict[tuple[str, str], dict[str, Any]]:
    """Đọc các dòng tóm tắt hợp lệ đã có khi `--resume`."""
    if not summary_path.exists():
        return {}
    out: dict[tuple[str, str], dict[str, Any]] = {}
    for row in read_jsonl(summary_path):
        out[(row["system"], row["query_id"])] = row
    return out


def _score_admitted_vs_baseline(
    summary_rows: list[dict[str, Any]],
    source_by_sys: dict[str, dict[str, dict[str, Any]]],
) -> dict[str, Any]:
    """Đo ngay Recall@100/@200 trên `admitted` pre-rerank theo đúng chuẩn `score_panel.py`."""
    from labor_law_rag.evaluation.panel_scoring import (
        ranked,
        score_query,
    )
    from labor_law_rag.evaluation.panel_scoring import (
        read_jsonl as read_eval_jsonl,
    )
    from scripts.audit_eval_labels import status_on, versions_by_article
    from scripts.score_version_panels import verified_articles

    eval_cfg_path = ROOT / "configs/evaluation/panel_unified_143_rebuild_2026-11-14.json"
    eval_cfg = read_json(eval_cfg_path)
    inputs = {k: ROOT / v["path"] for k, v in eval_cfg["inputs"].items()}
    metadata = read_eval_jsonl(inputs["metadata"])
    versions = versions_by_article(metadata)
    snapshot = eval_cfg["snapshot_cutoff"]
    valid_at = verified_articles(metadata, read_eval_jsonl(inputs["units"]), snapshot)
    gold_valid_at = (
        verified_articles(
            read_eval_jsonl(inputs["gold_reference_metadata"]),
            read_eval_jsonl(inputs["gold_reference_units"]),
            snapshot,
        )
        if {"gold_reference_metadata", "gold_reference_units"}.issubset(inputs)
        else valid_at
    )
    audit = {r["query_id"]: r for r in read_eval_jsonl(inputs["label_audit"])}
    extra = (
        {r["query_id"]: r["added"] for r in read_eval_jsonl(inputs["gold_overlay"])}
        if eval_cfg.get("gold_overlay_tiers")
        else {}
    )
    tiers = set(eval_cfg.get("gold_overlay_tiers") or [])
    day_of = {q["query_id"]: q["legal_as_of"] for q in eval_cfg["queries"]}
    gold_u: dict[str, set[str]] = {}
    for qid, day in day_of.items():
        gset = {g["article_key"] for g in audit[qid]["gold"]}
        for item in extra.get(qid, []):
            if (
                item["tier"] in tiers
                and item["in_corpus"]
                and item["article_key"] in gold_valid_at(day)
            ):
                gset.add(item["article_key"])
        gold_u[qid] = gset

    ids = sorted(day_of)
    by_sys_qid = {(row["system"], row["query_id"]): row for row in summary_rows}
    comparison: dict[str, Any] = {}
    for system in SYSTEM_ORDER:
        if not all((system, qid) in by_sys_qid for qid in ids):
            continue
        base_r100 = []
        adm_r100 = []
        adm_r200 = []
        adm_complete200 = []
        for qid in ids:
            day = day_of[qid]
            gset = gold_u[qid]
            vset = valid_at(day)
            base_keys = source_by_sys[system][qid]["retrieval"]["pre_rerank"]
            adm_keys = by_sys_qid[(system, qid)]["admitted_keys"]
            base_score = score_query(base_keys, gset, day, vset, versions, status_on)
            adm_score = score_query(adm_keys, gset, day, vset, versions, status_on)
            base_r100.append(base_score["recall100"])
            adm_r100.append(adm_score["recall100"])
            slots_200 = [k for k in ranked(adm_keys) if k is not None][:200]
            adm_r200.append(len(set(slots_200) & gset) / len(gset))
            adm_complete200.append(float(gset <= set(slots_200)))
        n = len(ids)
        comparison[system] = {
            "fused_pre_rerank_100": round(sum(base_r100) / n, 4),
            "admitted_top100_recall100": round(sum(adm_r100) / n, 4),
            "admitted_pool200_recall": round(sum(adm_r200) / n, 4),
            "admitted_pool200_complete": round(sum(adm_complete200) / n, 4),
        }
    return comparison


def run_prepare(args: argparse.Namespace) -> None:
    """Thực thi Giai đoạn 1 (`prepare`) trên CPU cho toàn bộ 429 lượt hoặc `--smoke-only`."""
    global _WORKER_PIPE, _WORKER_METADATA, _WORKER_CHECKPOINT_DIR, _WORKER_TASKS_BY_KEY

    work_dir = Path(args.work_dir)
    ckpt_dir = work_dir / "checkpoints"
    summary_path = work_dir / "prepare_summary.jsonl"
    work_dir.mkdir(parents=True, exist_ok=True)
    ckpt_dir.mkdir(parents=True, exist_ok=True)

    panel, records, source_by_sys, source_sha = _load_validated_inputs()
    query_order = [q["query_id"] for q in panel["queries"]]
    if args.smoke_only:
        query_order = list(SMOKE_QUERY_IDS)

    existing_summary = _load_existing_summary(summary_path) if args.resume else {}
    task_keys: list[tuple[str, str]] = []
    _WORKER_TASKS_BY_KEY = {}
    for system in SYSTEM_ORDER:
        for qid in query_order:
            src_row = source_by_sys[system][qid]
            key = (system, qid)
            task_keys.append(key)
            _WORKER_TASKS_BY_KEY[key] = {
                "question": records[qid],
                "legal_as_of": src_row["legal_as_of"],
                "fused_top": src_row["fused_top"],
                "resume": bool(args.resume),
                "existing_summary": existing_summary,
            }

    t_init = time.monotonic()
    _WORKER_PIPE = _build_pipeline(context_tokenizer=None)
    _WORKER_METADATA = read_jsonl(INDEX / "metadata/metadata.jsonl")
    _WORKER_CHECKPOINT_DIR = ckpt_dir
    init_s = time.monotonic() - t_init
    print(
        f"[prepare] pipeline + graph loaded in {init_s:.2f}s; tasks={len(task_keys)} workers={args.workers}",
        flush=True,
    )

    started = time.monotonic()
    results_map: dict[tuple[str, str], dict[str, Any]] = {}
    pending_keys = [
        key
        for key in task_keys
        if not (
            args.resume
            and key in existing_summary
            and checkpoint_path(ckpt_dir, *key).exists()
            and checkpoint_path(ckpt_dir, *key).stat().st_size > 0
        )
    ]
    for key in task_keys:
        if key not in pending_keys:
            results_map[key] = existing_summary[key]

    if not args.resume:
        summary_path.unlink(missing_ok=True)

    if pending_keys:
        print(
            f"[prepare] running {len(pending_keys)} pending tasks (cached={len(results_map)})...",
            flush=True,
        )
        with summary_path.open("a", encoding="utf-8") as live_sink:
            if args.workers <= 1:
                for idx, key in enumerate(pending_keys, start=1):
                    row = _prepare_worker(key)
                    results_map[key] = row
                    live_sink.write(json.dumps(row, ensure_ascii=False) + "\n")
                    live_sink.flush()
                    print(
                        f"[prepare] {idx}/{len(pending_keys)} {key[0]} {key[1]} "
                        f"adm={row['admitted_len']} win={row['window_len']} disc_adm={row['disc_only_admitted_len']} "
                        f"dt={row['prepare_s']}s",
                        flush=True,
                    )
            else:
                gc.collect()
                gc.freeze()
                ctx = mp.get_context("fork")
                with ctx.Pool(processes=args.workers, maxtasksperchild=20) as pool:
                    for idx, row in enumerate(
                        pool.imap_unordered(_prepare_worker, pending_keys), start=1
                    ):
                        key = (row["system"], row["query_id"])
                        results_map[key] = row
                        live_sink.write(json.dumps(row, ensure_ascii=False) + "\n")
                        live_sink.flush()
                        if idx % 10 == 0 or idx == len(pending_keys):
                            elapsed = time.monotonic() - started
                            print(
                                f"[prepare] {idx}/{len(pending_keys)} elapsed={elapsed:.1f}s "
                                f"last={row['system']}/{row['query_id']} adm={row['admitted_len']} "
                                f"disc_adm={row['disc_only_admitted_len']} dt={row['prepare_s']}s",
                                flush=True,
                            )
    else:
        print(f"[prepare] all {len(task_keys)} tasks already cached.", flush=True)

    ordered_summaries = [results_map[key] for key in task_keys]
    tmp_summary = summary_path.with_name(f".{summary_path.name}.tmp.{os.getpid()}")
    with tmp_summary.open("w", encoding="utf-8") as sink:
        for row in ordered_summaries:
            sink.write(json.dumps(row, ensure_ascii=False) + "\n")
    os.replace(tmp_summary, summary_path)

    # Xây rerank_tasks.jsonl đã gộp trùng theo union unit_id của từng query_id.
    unit_ids_by_qid: dict[str, set[str]] = defaultdict(set)
    raw_window_pairs = 0
    for row in ordered_summaries:
        wids = row["window_unit_ids"]
        raw_window_pairs += len(wids)
        unit_ids_by_qid[row["query_id"]].update(wids)

    rerank_tasks_path = work_dir / "rerank_tasks.jsonl"
    tmp_tasks = rerank_tasks_path.with_name(f".{rerank_tasks_path.name}.tmp.{os.getpid()}")
    unique_window_pairs = 0
    with tmp_tasks.open("w", encoding="utf-8") as sink:
        for qid in query_order:
            uids = sorted(unit_ids_by_qid[qid])
            unique_window_pairs += len(uids)
            sink.write(
                json.dumps(
                    {"query_id": qid, "question": records[qid], "unit_ids": uids},
                    ensure_ascii=False,
                )
                + "\n"
            )
    os.replace(tmp_tasks, rerank_tasks_path)

    # Xây smoke_parity_expected.json cho 3 câu SMOKE x 3 hệ.
    smoke_items = []
    for system in SYSTEM_ORDER:
        for qid in SMOKE_QUERY_IDS:
            if (system, qid) not in results_map:
                continue
            sum_row = results_map[(system, qid)]
            src_row = source_by_sys[system][qid]
            smoke_items.append(
                {
                    "system": system,
                    "query_id": qid,
                    "legal_as_of": src_row["legal_as_of"],
                    "question": records[qid],
                    "source_fused_top": src_row["fused_top"],
                    "expected_admitted_unit_ids": sum_row["admitted_unit_ids"],
                    "expected_discovery_only_unit_ids": sum_row["discovery_only_unit_ids"],
                    "expected_window_unit_ids": sum_row["window_unit_ids"],
                    "expected_early_status": sum_row["early_status"],
                }
            )
    write_json(work_dir / "smoke_parity_expected.json", {"smoke": smoke_items})

    early_stops = [row for row in ordered_summaries if row["early_status"] is not None]
    disc_only_queries = {
        row["query_id"] for row in ordered_summaries if row["disc_only_admitted_len"] > 0
    }
    pre_rerank_cmp = _score_admitted_vs_baseline(ordered_summaries, source_by_sys)
    receipt = {
        "status": "PREPARED",
        "smoke_only": bool(args.smoke_only),
        "graph_config_path": str(GRAPH_CONFIG_PATH),
        "graph_config_sha256": sha256_file(GRAPH_CONFIG_PATH),
        "source_results_sha256": source_sha,
        "runs": len(ordered_summaries),
        "unique_queries": len(query_order),
        "raw_rerank_pairs": raw_window_pairs,
        "unique_rerank_pairs": unique_window_pairs,
        "dedup_ratio": round(raw_window_pairs / unique_window_pairs, 3)
        if unique_window_pairs
        else None,
        "early_stop_count": len(early_stops),
        "early_stops": [
            {
                "system": r["system"],
                "query_id": r["query_id"],
                "status": r["early_status"],
                "reason": r["early_reason_code"],
            }
            for r in early_stops
        ],
        "discovery_only_admitted_runs": sum(
            1 for r in ordered_summaries if r["disc_only_admitted_len"] > 0
        ),
        "discovery_only_admitted_unique_queries": len(disc_only_queries),
        "total_elapsed_s": round(time.monotonic() - started, 2),
        "rerank_tasks_sha256": sha256_file(rerank_tasks_path),
        "smoke_parity_sha256": sha256_file(work_dir / "smoke_parity_expected.json"),
        "pre_rerank_admitted_vs_fused": pre_rerank_cmp,
    }
    write_json(work_dir / "prepare_receipt.json", receipt)
    print(json.dumps(receipt, ensure_ascii=False, indent=2), flush=True)


def _finalize_worker(task_key: tuple[str, str]) -> tuple[tuple[str, str], dict[str, Any]]:
    """Worker đọc checkpoint, chạy `finish_post_rrf` (`select_c1_evidence`) và dựng bản ghi output."""
    system, query_id = task_key
    item = _WORKER_TASKS_BY_KEY[task_key]
    src_row = item["source_row"]
    ckpt = checkpoint_path(_WORKER_CHECKPOINT_DIR, system, query_id)
    with gzip.open(ckpt, "rb") as handle:
        prepared = pickle.load(handle)
    prepared["prep"]["graph"] = _WORKER_PIPE._load_content_graph()
    scores_map = _WORKER_SCORES_BY_QID.get(query_id, {})

    started = time.monotonic()
    result = _WORKER_PIPE.finish_post_rrf(
        item["question"],
        prepared,
        mode="full",
        reranked_scores_by_unit_id=scores_map,
    )
    elapsed_s = time.monotonic() - started

    slim, post_keys_all = _compact_full(result, _WORKER_METADATA)
    # Khôi phục chính xác metadata dense và index_input_hashes từ lô 364ad5b của từng hệ.
    src_result = src_row["result"]
    slim["models"]["dense"] = copy.deepcopy(src_result["models"]["dense"])
    slim["models"]["reranker"] = copy.deepcopy(_WORKER_RERANKER_META)
    slim["index_input_hashes"] = copy.deepcopy(src_result["index_input_hashes"])
    slim["post_rrf_replay"] = {
        "source_results_sha256": _WORKER_SOURCE_SHA[system],
        "tier2_receipt_sha256": _WORKER_TIER2_RECEIPT_SHA,
        "graph_config": "configs/retrieval/c1_full.json",
    }

    record: dict[str, Any] = {
        "panel": src_row["panel"],
        "system": system,
        "query_id": query_id,
        "legal_as_of": src_row["legal_as_of"],
        "run_status": "COMPLETED",
        "result": slim,
        "retrieval": {
            "pre_rerank": copy.deepcopy(src_row["retrieval"]["pre_rerank"]),
            "post_rerank": post_keys_all["post_rerank"],
        },
        "fused_top": copy.deepcopy(src_row["fused_top"]),
        "reranked_top": _light_candidates(result.get("reranked_candidates"), limit=None),
        "latency_s": round(elapsed_s, 3),
    }
    if "dense_top" in src_row:
        record["dense_top"] = copy.deepcopy(src_row["dense_top"])
    return task_key, record


def run_finalize(args: argparse.Namespace) -> None:
    """Thực thi Giai đoạn 2 (`finalize`) sau khi đã có điểm reranker từ GPU Kaggle."""
    global _WORKER_PIPE, _WORKER_METADATA, _WORKER_CHECKPOINT_DIR, _WORKER_TASKS_BY_KEY
    global \
        _WORKER_SCORES_BY_QID, \
        _WORKER_RERANKER_META, \
        _WORKER_SOURCE_SHA, \
        _WORKER_TIER2_RECEIPT_SHA

    from transformers import AutoTokenizer

    work_dir = Path(args.work_dir)
    ckpt_dir = work_dir / "checkpoints"
    summary_rows = read_jsonl(work_dir / "prepare_summary.jsonl")
    panel, records, source_by_sys, source_sha = _load_validated_inputs()

    query_order = [q["query_id"] for q in panel["queries"]]
    if args.smoke_only:
        query_order = list(SMOKE_QUERY_IDS)

    expected_keys = {(system, qid) for system in SYSTEM_ORDER for qid in query_order}
    summary_by_key = {(r["system"], r["query_id"]): r for r in summary_rows}
    if not expected_keys.issubset(summary_by_key):
        missing = sorted(expected_keys - set(summary_by_key))
        raise ValueError(f"prepare_summary.jsonl thiếu {len(missing)} lượt: {missing[:5]}")

    scores_path = Path(args.rerank_scores)
    _WORKER_SCORES_BY_QID = {}
    for row in read_jsonl(scores_path):
        qid = row["query_id"]
        scores = row["scores"]
        if not isinstance(scores, dict):
            raise TypeError(f"scores không hợp lệ tại {qid}")
        cleaned: dict[str, float] = {}
        for uid, score in scores.items():
            val = float(score)
            if not math.isfinite(val):
                raise ValueError(f"Điểm rerank không hữu hạn tại {qid}/{uid}: {score}")
            cleaned[uid] = val
        _WORKER_SCORES_BY_QID[qid] = cleaned

    for key in expected_keys:
        wids = summary_by_key[key]["window_unit_ids"]
        if not wids:
            continue
        qscores = _WORKER_SCORES_BY_QID.get(key[1], {})
        missing_uids = [uid for uid in wids if uid not in qscores]
        if missing_uids:
            raise ValueError(f"Thiếu điểm rerank cho {key}: {missing_uids[:5]}")

    receipt_path = Path(args.rerank_receipt)
    tier2_receipt = read_json(receipt_path)
    reranker_meta = tier2_receipt.get("reranker_model_info")
    if (
        not isinstance(reranker_meta, dict)
        or reranker_meta.get("name") != "BAAI/bge-reranker-v2-m3"
    ):
        raise ValueError(f"reranker_model_info không hợp lệ trong {receipt_path}")

    _WORKER_RERANKER_META = reranker_meta
    _WORKER_SOURCE_SHA = source_sha
    _WORKER_TIER2_RECEIPT_SHA = sha256_file(receipt_path)
    _WORKER_CHECKPOINT_DIR = ckpt_dir
    _WORKER_TASKS_BY_KEY = {
        (system, qid): {
            "question": records[qid],
            "source_row": source_by_sys[system][qid],
        }
        for system in SYSTEM_ORDER
        for qid in query_order
    }

    t_init = time.monotonic()
    tok = AutoTokenizer.from_pretrained(
        CONTEXT_TOKENIZER["name"],
        revision=CONTEXT_TOKENIZER["revision"],
        local_files_only=True,
    )
    _WORKER_PIPE = _build_pipeline(context_tokenizer=tok)
    _WORKER_METADATA = read_jsonl(INDEX / "metadata/metadata.jsonl")
    print(f"[finalize] tokenizer + pipeline loaded in {time.monotonic() - t_init:.2f}s", flush=True)

    task_keys = [(system, qid) for system in SYSTEM_ORDER for qid in query_order]
    started = time.monotonic()
    finished: dict[tuple[str, str], dict[str, Any]] = {}
    if args.workers <= 1:
        for idx, key in enumerate(task_keys, start=1):
            res_key, rec = _finalize_worker(key)
            finished[res_key] = rec
            print(
                f"[finalize] {idx}/{len(task_keys)} {res_key[0]}/{res_key[1]} "
                f"status={rec['result']['status']} dt={rec['latency_s']}s",
                flush=True,
            )
    else:
        gc.collect()
        gc.freeze()
        ctx = mp.get_context("fork")
        with ctx.Pool(processes=args.workers, maxtasksperchild=20) as pool:
            for idx, (res_key, rec) in enumerate(
                pool.imap_unordered(_finalize_worker, task_keys), start=1
            ):
                finished[res_key] = rec
                if idx % 10 == 0 or idx == len(task_keys):
                    elapsed = time.monotonic() - started
                    print(
                        f"[finalize] {idx}/{len(task_keys)} elapsed={elapsed:.1f}s "
                        f"last={res_key[0]}/{res_key[1]} status={rec['result']['status']} dt={rec['latency_s']}s",
                        flush=True,
                    )

    out_dir = work_dir / ("smoke_out" if args.smoke_only else "out")
    out_dir.mkdir(parents=True, exist_ok=True)
    results_path = out_dir / "results.jsonl"
    tmp_results = results_path.with_name(f".{results_path.name}.tmp.{os.getpid()}")
    with tmp_results.open("w", encoding="utf-8") as sink:
        for key in task_keys:
            sink.write(
                json.dumps(finished[key], ensure_ascii=False, allow_nan=False, default=str) + "\n"
            )
    os.replace(tmp_results, results_path)

    status_counts: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    for key in task_keys:
        status_counts[key[0]][finished[key]["result"]["status"]] += 1

    completion = {
        "status": "FINISHED",
        "namespace": "expand",
        "responsible_person": "Trần Phúc Toàn",
        "systems": list(SYSTEM_ORDER),
        "queries": len(query_order),
        "runs": len(task_keys),
        "failed": 0,
        "status_counts_by_system": {sys_k: dict(cnts) for sys_k, cnts in status_counts.items()},
        "graph_config_sha256": sha256_file(GRAPH_CONFIG_PATH),
        "source_results_sha256": source_sha,
        "rerank_scores_sha256": sha256_file(scores_path),
        "tier2_receipt_sha256": _WORKER_TIER2_RECEIPT_SHA,
        "elapsed_s": round(time.monotonic() - started, 2),
        "results_sha256": sha256_file(results_path),
    }
    completion_path = out_dir / "completion_receipt.json"
    write_json(completion_path, completion)

    sha_lines = [
        f"{sha256_file(path)}  {path.name}\n"
        for path in sorted(out_dir.iterdir())
        if path.is_file() and path.name != "SHA256SUMS"
    ]
    (out_dir / "SHA256SUMS").write_text("".join(sha_lines), encoding="utf-8")
    gc.collect()
    print(json.dumps(completion, ensure_ascii=False, indent=2), flush=True)


def main() -> None:
    parser = argparse.ArgumentParser(description="Post-RRF replay hai pha trên CPU cho corpus v51.")
    parser.add_argument("--stage", choices=("prepare", "finalize"), required=True)
    parser.add_argument("--work-dir", default=str(DEFAULT_WORK_DIR))
    parser.add_argument("--workers", type=int, default=3)
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--smoke-only", action="store_true")
    parser.add_argument("--rerank-scores", default="")
    parser.add_argument("--rerank-receipt", default="")
    args = parser.parse_args()

    if args.stage == "prepare":
        run_prepare(args)
    else:
        if not args.rerank_scores or not args.rerank_receipt:
            parser.error("--stage finalize cần --rerank-scores và --rerank-receipt")
        run_finalize(args)


if __name__ == "__main__":
    main()
