"""Chạy kiểm chéo 3/3 SMOKE và GPU B0Reranker gộp trùng (Tier 2) trên Kaggle."""

from __future__ import annotations

import gc
import gzip
import hashlib
import json
import os
import sys
import threading
import time
import traceback
from pathlib import Path
from typing import Any

ROOT = Path("/home/sin235/Projects/TLCN")
OUT = Path(os.environ.get("PRIMARY_OUT", "/kaggle/working/out"))
CORPUS = ROOT / "data/processed/expand/2026-09-04/rebuild_primary_2026-11-14_v51"
INDEX = ROOT / "artifacts/indexes/expand/rebuild_2026-11-14_c1_v51layer/c1"
GRAPH = ROOT / "artifacts/indexes/expand/rebuild_2026-11-14/graph_v51layer"
TASK = ROOT / "artifacts/runs/expand/corpus_primary_rebuild_2026-11-14"
REPLAY_DIR = TASK / "replay_2026-11-15"

sys.path[:0] = [str(ROOT), str(ROOT / "src")]
os.environ.update(
    USE_TF="0",
    USE_FLAX="0",
    TOKENIZERS_PARALLELISM="false",
    XLA_PYTHON_CLIENT_PREALLOCATE="false",
)

STARTED = time.monotonic()
STATE: dict[str, Any] = {"phase": "START", "done": 0, "total": 143}

BGE_M3 = {"name": "BAAI/bge-m3", "revision": "5617a9f61b028005a4858fdac845db406aefb181"}
AITEAMVN = {
    "name": "AITeamVN/Vietnamese_Embedding",
    "revision": "dea33aa1ab339f38d66ae0a40e6c40e0a9249568",
}
RERANKER = {
    "name": "BAAI/bge-reranker-v2-m3",
    "revision": "953dc6f6f85a1b2dbfca4c34a2796e7dde08d41e",
}
CONTEXT_TOK = {
    "name": "Qwen/Qwen3-8B-AWQ",
    "revision": "4da05a8edb55c6046cce958586c33b61da07bb79",
}
EXPECTED_BGE_M3_BIN_SHA = "b5e0ce3470abf5ef3831aa1bd5553b486803e83251590ab7ff35a117cf6aad38"


def sha256_file(path: Path) -> str:
    """Tính SHA256 theo khối 1 MiB."""
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def read_json(path: Path) -> Any:
    """Đọc tệp JSON UTF-8."""
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(name: str, payload: Any) -> None:
    """Ghi tệp JSON trong thư mục `OUT`."""
    (OUT / name).write_text(
        json.dumps(payload, ensure_ascii=False, indent=2, default=str) + "\n",
        encoding="utf-8",
    )


def log(stage: str, **fields: Any) -> None:
    """Ghi sự kiện có dấu thời gian ra stdout và `progress.jsonl`."""
    event = {"stage": stage, "elapsed_s": round(time.monotonic() - STARTED, 1), **fields}
    print(json.dumps(event, ensure_ascii=False, default=str), flush=True)
    with (OUT / "progress.jsonl").open("a", encoding="utf-8") as sink:
        sink.write(json.dumps(event, ensure_ascii=False, default=str) + "\n")


def cache_models() -> None:
    """Tải trước toàn bộ checkpoint đã ghim revision rồi chuyển sang chế độ offline."""
    from huggingface_hub import snapshot_download

    pins = [
        (BGE_M3["name"], BGE_M3["revision"], ["*.json", "*.model", "pytorch_model.bin"]),
        (AITEAMVN["name"], AITEAMVN["revision"], None),
        (RERANKER["name"], RERANKER["revision"], ["*.json", "*.model", "*.safetensors"]),
        (CONTEXT_TOK["name"], CONTEXT_TOK["revision"], ["*.json", "merges.txt", "vocab.json"]),
    ]
    for model_name, revision, patterns in pins:
        kwargs: dict[str, Any] = {"revision": revision}
        if patterns is not None:
            kwargs["allow_patterns"] = patterns
        path = snapshot_download(model_name, **kwargs)
        if (
            model_name == BGE_M3["name"]
            and sha256_file(Path(path) / "pytorch_model.bin") != EXPECTED_BGE_M3_BIN_SHA
        ):
            raise ValueError("Trọng số BGE-M3 khác bản khóa")
        log("cached_model", model=model_name, revision=revision)
    os.environ.update(HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1")


def build_engine(system: str) -> Any:
    """Khởi tạo `C1Pipeline` theo đúng cấu hình hệ thống của lô `364ad5b` + `c1_full.json`."""
    from labor_law_rag.retrieval.c1_pipeline import C1Pipeline
    from labor_law_rag.retrieval.dense import DenseRetriever

    model = None
    index = INDEX
    if system == "C1-AITeamVN":
        model = dict(AITEAMVN)
        index = ROOT / "artifacts/indexes/expand/rebuild_primary_2026-11-14/aiteamvn/c1"
    engine = C1Pipeline(
        index,
        graph_dir=GRAPH,
        graph_config=read_json(ROOT / "configs/retrieval/c1_full.json"),
        context_token_budget=4096,
        dense_enabled=system != "C1-BM25",
        dense_model=model,
    )
    if system != "C1-BM25" and engine.dense is None:
        engine.dense = DenseRetriever(index / "dense", engine.metadata_dir)
    graph = engine._load_content_graph()
    has_version_count = sum(edge.get("edge_type") == "HAS_VERSION" for edge in graph.edges.values())
    if len(graph.nodes) != 54704 or len(graph.edges) != 116563 or has_version_count != 25741:
        raise ValueError("Graph khác bản khóa v51 hoặc mất edge HAS_VERSION")
    log(
        "engine_ready",
        system=system,
        nodes=len(graph.nodes),
        edges=len(graph.edges),
        HAS_VERSION=has_version_count,
    )
    return engine


def decode_rerank_tasks() -> tuple[list[dict[str, Any]], str]:
    """Giải nén `rerank_tasks_compact.json.gz` -> `rerank_tasks.jsonl` và kiểm SHA256."""
    compact_payload = json.loads(
        gzip.decompress((REPLAY_DIR / "rerank_tasks_compact.json.gz").read_bytes()).decode("utf-8")
    )
    expected_sha = compact_payload["expected_rerank_tasks_sha256"]
    row_to_uid: dict[int, str] = {}
    with (INDEX / "metadata/metadata.jsonl").open("r", encoding="utf-8") as handle:
        for line in handle:
            if not line.strip():
                continue
            row = json.loads(line)
            row_to_uid[int(row["row_id"])] = row["unit_id"]

    decoded_tasks: list[dict[str, Any]] = []
    decoded_path = OUT / "rerank_tasks_decoded.jsonl"
    with decoded_path.open("w", encoding="utf-8") as sink:
        for item in compact_payload["tasks"]:
            uids = sorted(row_to_uid[int(rid)] for rid in item["row_ids"])
            record = {"query_id": item["query_id"], "question": item["question"], "unit_ids": uids}
            sink.write(json.dumps(record, ensure_ascii=False) + "\n")
            decoded_tasks.append(record)
    actual_sha = sha256_file(decoded_path)
    if actual_sha != expected_sha:
        raise ValueError(f"Lệch SHA256 rerank_tasks sau giải nén: {actual_sha} != {expected_sha}")
    log("rerank_tasks_verified", queries=len(decoded_tasks), sha256=actual_sha)
    return decoded_tasks, actual_sha


def run_smoke_parity() -> dict[tuple[str, str], dict[str, Any]]:
    """Chạy đầy đủ end-to-end 3 câu SMOKE x 3 hệ để đối chiếu `fused_top` và `windows`."""
    import torch

    smoke_spec = read_json(REPLAY_DIR / "smoke_parity_expected.json")["smoke"]
    by_system: dict[str, list[dict[str, Any]]] = {}
    for item in smoke_spec:
        by_system.setdefault(item["system"], []).append(item)

    full_scores: dict[tuple[str, str], dict[str, Any]] = {}
    smoke_checks: list[dict[str, Any]] = []
    for system in ("C1", "C1-BM25", "C1-AITeamVN"):
        items = by_system.get(system, [])
        if not items:
            continue
        engine = build_engine(system)
        for item in items:
            qid = item["query_id"]
            res = engine.retrieve(
                item["question"],
                mode="full",
                legal_as_of=item["legal_as_of"],
            )
            got_fused = [c["unit_id"] for c in (res.get("fused_candidates") or [])[:100]]
            exp_fused = [c["unit_id"] for c in item["source_fused_top"]]
            fused_exact = got_fused == exp_fused

            got_windows = sorted(c["unit_id"] for c in (res.get("reranked_candidates") or []))
            exp_windows = sorted(item["expected_window_unit_ids"])
            windows_exact = got_windows == exp_windows

            disc_only_ev = sum(
                1
                for ev in (res.get("generator_context") or {}).get("evidence", [])
                if ev.get("discovery_only")
            )
            check = {
                "system": system,
                "query_id": qid,
                "status": res.get("status"),
                "fused_exact": fused_exact,
                "fused_overlap_100": len(set(got_fused) & set(exp_fused)),
                "windows_exact": windows_exact,
                "window_count": len(got_windows),
                "disc_only_ev_count": disc_only_ev,
            }
            smoke_checks.append(check)
            log("smoke_parity", **check)
            if not windows_exact:
                raise ValueError(
                    f"Lệch window parity trên GPU SMOKE {system}/{qid}: "
                    f"missing={len(set(exp_windows) - set(got_windows))} "
                    f"extra={len(set(got_windows) - set(exp_windows))}"
                )
            if not fused_exact:
                diff_idx = [i for i, (a, b) in enumerate(zip(got_fused, exp_fused)) if a != b][:5]
                raise ValueError(
                    f"Lệch fused_top trên GPU SMOKE {system}/{qid} (overlap={check['fused_overlap_100']}, first_diff_idx={diff_idx})"
                )
            full_scores[(system, qid)] = {
                "scores": {
                    c["unit_id"]: float(c["reranker_score"]) for c in res["reranked_candidates"]
                },
                "checks": check,
                "native_order": [c["unit_id"] for c in res["reranked_candidates"]],
                "source_by_unit": {
                    c["unit_id"]: c["source_entity_id"] for c in res["reranked_candidates"]
                },
            }
        del engine
        gc.collect()
        torch.cuda.empty_cache()

    write_json(
        "smoke_parity_receipt.json",
        {"status": "PRE_RERANK_PASSED", "queries": smoke_checks},
    )
    return full_scores


def run_dedup_reranker(
    tasks: list[dict[str, Any]],
    full_smoke_scores: dict[tuple[str, str], dict[str, Any]],
    tasks_sha256: str,
) -> None:
    """Chấm `B0Reranker` gộp trùng theo `(query_id, union unit_ids)` cho toàn bộ 143 câu."""
    import torch

    from labor_law_rag.retrieval.reranker import B0Reranker

    if not torch.cuda.is_available():
        raise RuntimeError("Tier 2 B0Reranker yêu cầu GPU CUDA")

    units_by_id: dict[str, tuple[str, str]] = {}
    units_path = CORPUS / "logical_units/logical_retrieval_units.jsonl"
    with units_path.open("r", encoding="utf-8") as handle:
        for line in handle:
            if not line.strip():
                continue
            unit = json.loads(line)
            units_by_id[unit["unit_id"]] = (unit["source_entity_id"], unit["retrieval_text"])

    reranker = B0Reranker(max_length=1024, batch_size=4)
    STATE["total"] = len(tasks)
    scores_by_qid: dict[str, dict[str, float]] = {}
    out_path = OUT / "reranker_scores.jsonl"
    smoke_qids = {qid for _system, qid in full_smoke_scores}
    ordered_tasks = sorted(
        tasks, key=lambda item: (item["query_id"] not in smoke_qids, item["query_id"])
    )
    with out_path.open("w", encoding="utf-8") as sink:
        for idx, item in enumerate(ordered_tasks, start=1):
            qid = item["query_id"]
            uids = item["unit_ids"]
            t_q = time.monotonic()
            if uids:
                windows = [
                    {
                        "unit_id": uid,
                        "source_entity_id": units_by_id[uid][0],
                        "text": units_by_id[uid][1],
                    }
                    for uid in uids
                ]
                ranked = reranker.rerank(
                    item["question"],
                    windows,
                    source_budget=len(windows),
                )
                q_scores = {row["unit_id"]: float(row["reranker_score"]) for row in ranked}
            else:
                q_scores = {}
            # Kiểm đủ SMOKE trước khi chấm phần còn lại của panel.
            for (system, smoke_qid), entry in full_smoke_scores.items():
                if smoke_qid != qid:
                    continue
                max_diff = max(
                    (abs(q_scores[uid] - value) for uid, value in entry["scores"].items()),
                    default=0.0,
                )
                got_order = sorted(
                    entry["scores"],
                    key=lambda uid: (-q_scores[uid], entry["source_by_unit"][uid], uid),
                )
                if max_diff > 5e-3 or got_order != entry["native_order"]:
                    raise ValueError(
                        f"Parity rerank thất bại trước full panel: {system}/{qid}, max_diff={max_diff}"
                    )
            scores_by_qid[qid] = q_scores
            sink.write(
                json.dumps(
                    {"query_id": qid, "count": len(q_scores), "scores": q_scores},
                    ensure_ascii=False,
                    allow_nan=False,
                )
                + "\n"
            )
            sink.flush()
            os.fsync(sink.fileno())
            STATE["done"] = idx
            if idx <= 5 or idx % 10 == 0 or idx == len(tasks):
                log(
                    "rerank_query",
                    idx=idx,
                    total=len(tasks),
                    query_id=qid,
                    units=len(uids),
                    dt=round(time.monotonic() - t_q, 2),
                )

    # Đối chiếu điểm giữa full retrieve trên SMOKE và dedup B0Reranker.
    smoke_score_diffs: list[dict[str, Any]] = []
    max_global_diff = 0.0
    for (system, qid), entry in full_smoke_scores.items():
        dedup_map = scores_by_qid[qid]
        diffs = [abs(dedup_map[uid] - val) for uid, val in entry["scores"].items()]
        max_diff = max(diffs) if diffs else 0.0
        max_global_diff = max(max_global_diff, max_diff)
        smoke_score_diffs.append({"system": system, "query_id": qid, "max_abs_diff": max_diff})
        if max_diff > 5e-3:
            raise ValueError(f"Điểm dedup lệch quá ngưỡng ở {system}/{qid}: max_diff={max_diff}")
        # Cùng tập và điểm gần nhau vẫn có thể đảo hạng. Parity phải giữ cả chuỗi.
        dedup_order = sorted(
            entry["scores"], key=lambda uid: (-dedup_map[uid], entry["source_by_unit"][uid], uid)
        )
        if dedup_order != entry["native_order"]:
            raise ValueError(f"Thứ tự rerank dedup khác native ở {system}/{qid}")
        smoke_score_diffs[-1]["rerank_order_exact"] = True

    smoke_receipt = read_json(OUT / "smoke_parity_receipt.json")
    smoke_receipt["status"] = "PASSED"
    smoke_receipt["max_score_abs_diff"] = max_global_diff
    smoke_receipt["score_diffs"] = smoke_score_diffs
    write_json("smoke_parity_receipt.json", smoke_receipt)

    out_files = {
        path.name: sha256_file(path)
        for path in sorted(OUT.iterdir())
        if path.is_file()
        and path.name
        not in ("progress.jsonl", "heartbeat.json", "completion_receipt.json", "SHA256SUMS")
    }
    completion = {
        "status": "FINISHED",
        "namespace": "expand",
        "responsible_person": "Trần Phúc Toàn",
        "package_manifest_sha256": os.environ["PRIMARY_MANIFEST_SHA256"],
        "extra_payload_sha256": os.environ["PRIMARY_EXTRA_SHA256"],
        "rerank_tasks_sha256": tasks_sha256,
        "units_sha256": sha256_file(units_path),
        "code_sha256": sha256_file(Path(__file__)),
        "queries": len(tasks),
        "total_scored_pairs": sum(len(v) for v in scores_by_qid.values()),
        "reranker_model_info": reranker.model_info,
        "smoke_max_score_abs_diff": max_global_diff,
        "elapsed_s": round(time.monotonic() - STARTED, 2),
        "files": out_files,
    }
    write_json("completion_receipt.json", completion)
    sha_lines = [
        f"{sha256_file(path)}  {path.name}\n"
        for path in sorted(OUT.iterdir())
        if path.is_file() and path.name != "SHA256SUMS"
    ]
    (OUT / "SHA256SUMS").write_text("".join(sha_lines), encoding="utf-8")
    log("completed", total_scored_pairs=completion["total_scored_pairs"], max_diff=max_global_diff)


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    stop = threading.Event()

    def heartbeat() -> None:
        while not stop.wait(45):
            write_json("heartbeat.json", {**STATE, "elapsed_s": round(time.monotonic() - STARTED)})

    threading.Thread(target=heartbeat, daemon=True).start()
    try:
        os.chdir(ROOT)
        STATE["phase"] = "CACHE_MODELS"
        cache_models()
        STATE["phase"] = "DECODE_TASKS"
        tasks, tasks_sha256 = decode_rerank_tasks()
        STATE["phase"] = "SMOKE_PARITY"
        full_smoke_scores = run_smoke_parity()
        STATE["phase"] = "DEDUP_RERANK"
        run_dedup_reranker(tasks, full_smoke_scores, tasks_sha256)
    except BaseException:
        write_json(
            "failure_receipt.json",
            {"status": "FAILED", **STATE, "traceback": traceback.format_exc()},
        )
        raise
    finally:
        stop.set()


if __name__ == "__main__":
    main()
