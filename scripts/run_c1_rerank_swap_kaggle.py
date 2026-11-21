"""Runner Kaggle cho lượt chính thức đổi reranker (zerank-2) trên corpus rebuild v51, panel 143 câu @pub.

Hai hệ, mỗi hệ một kernel:
- `C1-GD1000-ZR2`: C1 full (`retrieve(mode="full")`) với `configs/retrieval/c1_full_graph_dense1000.json`
  (graph budget 1000, đuôi graph xếp theo dense, thứ tự theo điểm reranker) và reranker zerank-2.
- `C1-SEED200-ZR2`: đối chứng như `C1-SEED200` (RRF 1..200, không graph, nhánh seed) nhưng reranker zerank-2.
- `C1-GD1000-ENS`: như `C1-GD1000-ZR2` nhưng reranker gộp zerank-2 + Qwen3-Reranker-8B (tổng z-score). Trên
  2 T4: BGE-M3 dense và zerank-2 ở GPU 0, Qwen3-8B chia qua 2 GPU (`max_memory`); mỗi tiến trình cần cả 2 GPU.

Chạy bên trong project đã giải nén gói và phủ `src` (do kernel.py làm). Mỗi tiến trình một stage:
`smoke` (3 câu SMOKE, dừng nếu lệch parity) hoặc `shard i/n` (các câu còn lại, chia theo thứ tự panel).
`merge` hợp nhất theo (panel, system, query_id), kiểm đủ 143 câu không trùng và ghi completion receipt.

Parity (dừng khi lệch):
- 100 seed đầu của RRF phải trùng hash `fused_top` của lượt native Q1 (file `seed200_expected.json` đã khóa).
- Câu SMOKE: điểm zerank-2 khớp điểm lượt rà (`zerank2_smoke_scores.json`): lệch tối đa ≤ `SCORE_TOLERANCE`,
  lệch trung bình ≤ `SCORE_MEAN_TOLERANCE`. Với reranker gộp, kiểm từng thành viên: zerank-2 như trên và
  Qwen3-8B với điểm của kernel rà b/c (`qwen3_8b_smoke_scores.json`).
- Câu SMOKE của `C1-GD1000-ZR2` và `C1-GD1000-ENS`: pool 200 unit trùng pool của replay v3_dense (`gd1000_expected_pool.json`).
  Câu không phải SMOKE chỉ ghi lệch pool vào receipt, không dừng.
"""

import argparse
import gc
import hashlib
import importlib.util
import json
import os
import sys
import threading
import time
import traceback
from pathlib import Path

ROOT = Path("/home/sin235/Projects/TLCN")
TASK = ROOT / "artifacts/runs/expand/corpus_primary_rebuild_2026-11-14"
PAYLOAD = Path(os.environ.get("RS_PAYLOAD", "/kaggle/working/rs_payload"))
RERANKER = "zeroentropy/zerank-2-reranker"
QWEN3_8B = "Qwen/Qwen3-Reranker-8B"
ENSEMBLE = "ensemble/zerank-2+qwen3-reranker-8b"
# Trọng số fp16: zerank-2 khoảng 7,5 GiB, Qwen3-8B khoảng 15,3 GiB, BGE-M3 (fp32) khoảng 2,1 GiB ở cuda:0.
T4X2_PLACEMENT = {
    RERANKER: {"device": "cuda:0"},
    # Accelerate giữ chỗ cho lớp lớn nhất trên mỗi GPU, nên tổng giới hạn phải dư hơn 15,3 GiB trọng số.
    QWEN3_8B: {"device": "auto", "max_memory": {0: "3500MiB", 1: "13500MiB"}},
}
GD1000 = "configs/retrieval/c1_full_graph_dense1000.json"
SYSTEMS = {
    "C1-GD1000-ZR2": {"config": GD1000, "mode": "full", "reranker": RERANKER},
    "C1-SEED200-ZR2": {
        "config": "configs/retrieval/c1_full.json",
        "mode": "seed200",
        "reranker": RERANKER,
    },
    "C1-GD1000-ENS": {
        "config": GD1000,
        "mode": "full",
        "reranker": ENSEMBLE,
        "placement": T4X2_PLACEMENT,
    },
}
# Lượt rà chấm fp16 cả phép chiếu cuối và gom batch khác; đo trên Qwen3-Reranker-0.6B: lệch tối đa 0,07,
# trung bình 0,02 (252 cặp). Lỗi thật (sai prompt, sai token, sai cửa sổ) lệch nhiều bậc.
SCORE_TOLERANCE = 0.2
SCORE_MEAN_TOLERANCE = 0.05
BUDGET = 200


def load_runtime():
    spec = importlib.util.spec_from_file_location("rebuild_runtime", TASK / "runtime.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def sha_text(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def locked_json(name: str) -> dict:
    path = PAYLOAD / name
    want = json.loads((PAYLOAD / "payload_sha256.json").read_text())[name]
    if hashlib.sha256(path.read_bytes()).hexdigest() != want:
        raise ValueError(f"file payload sai checksum: {name}")
    return json.loads(path.read_text())


def panel_order(rt) -> tuple[dict, list[dict]]:
    plan = rt.read(TASK / "panel_config.json")
    queries = plan["queries"]
    if len(queries) != 143 or len({q["query_id"] for q in queries}) != 143:
        raise ValueError("panel phải giữ nguyên 143 câu")
    return plan, queries


def select(queries: list[dict], stage: str, smoke_ids) -> list[dict]:
    if stage == "smoke":
        return [q for q in queries if q["query_id"] in smoke_ids]
    i, n = map(int, stage.split("/"))
    rest = [q for q in queries if q["query_id"] not in smoke_ids]
    return [q for k, q in enumerate(rest) if k % n == i]


def build_engine(rt, system: str):
    from labor_law_rag.retrieval import c1_pipeline
    from labor_law_rag.retrieval.c1_pipeline import C1Pipeline
    from labor_law_rag.retrieval.dense import DenseRetriever

    spec = SYSTEMS[system]
    if c1_pipeline._PRE_RERANK_BUDGET != BUDGET:
        raise ValueError("code C1 không phải bản budget 200")
    if spec["mode"] == "seed200":
        from labor_law_rag.retrieval._ranking import rank_fusion_candidates

        def budgeted_rrf(exact_hits, dense_hits, bm25_hits, *, weights=(3.0, 2.0, 1.0), limit=100):
            if limit != 100:
                raise ValueError("C1 gọi RRF với limit khác 100; không còn khớp đối chứng")
            return rank_fusion_candidates(exact_hits, dense_hits, bm25_hits, weights=weights)[
                :BUDGET
            ]

        c1_pipeline.weighted_rrf = budgeted_rrf
    config = rt.read(ROOT / spec["config"])
    engine = C1Pipeline(
        rt.INDEX,
        graph_dir=rt.GRAPH,
        graph_config=config,
        context_token_budget=4096,
        dense_enabled=True,
        reranker_model=spec["reranker"],
        reranker_placement=spec.get("placement"),
    )
    if engine.dense is None:
        engine.dense = DenseRetriever(rt.INDEX / "dense", engine.metadata_dir)
    graph = engine._load_content_graph()
    count = sum(e.get("edge_type") == "HAS_VERSION" for e in graph.edges.values())
    if count != 25741 or len(graph.nodes) != 54704 or len(graph.edges) != 116563:
        raise ValueError("Graph khác corpus đã khóa hoặc mất proof edge HAS_VERSION")
    rt.log(
        "graph_verified",
        system=system,
        nodes=len(graph.nodes),
        edges=len(graph.edges),
        HAS_VERSION=count,
    )
    return engine, config


def run_query(engine, system: str, question: str, day: str):
    if SYSTEMS[system]["mode"] == "full":
        result = engine.retrieve(question, legal_as_of=day, mode="full")
        return result, result.get("fused_candidates") or []
    prep = engine._prepare_retrieval_inputs(
        question,
        mode="full",
        legal_as_of=day,
        legal_interval=None,
        case_facts=None,
        applicability_decisions=None,
        applicability_rules=None,
        document_aliases=None,
        query_time_context=None,
    )
    if prep["early_response"] is not None:
        return prep["early_response"], []
    channels, fused, fused_by_source = engine._run_channels_and_fusion(question, prep, mode="full")
    post = engine._prepare_post_rrf_stage(prep, channels, fused, fused_by_source, mode="seed")
    return engine._score_and_finalize(question, prep, channels, post, mode="seed"), fused


def evaluate(system: str, stage: str) -> None:
    if SYSTEMS[system]["reranker"] == ENSEMBLE:
        # Ba model cùng nằm trên 2 T4; giảm phân mảnh bộ nhớ (đặt trước khi import torch).
        os.environ.setdefault("PYTORCH_CUDA_ALLOC_CONF", "expandable_segments:True")
    rt = load_runtime()
    out = rt.OUT
    out.mkdir(parents=True, exist_ok=True)
    stop = threading.Event()

    def heartbeat():
        while not stop.wait(45):
            rt.write(
                "heartbeat.json", {**rt.STATE, "elapsed_s": round(time.monotonic() - rt.STARTED)}
            )

    threading.Thread(target=heartbeat, daemon=True).start()
    try:
        _evaluate(rt, out, system, stage)
    except BaseException:
        rt.write(
            "failure_receipt.json",
            {"status": "FAILED", **rt.STATE, "traceback": traceback.format_exc()},
        )
        raise
    finally:
        stop.set()


def _evaluate(rt, out: Path, system: str, stage: str) -> None:
    import torch

    expected = locked_json("seed200_expected.json")
    smoke_refs = {RERANKER: locked_json("zerank2_smoke_scores.json")}
    if SYSTEMS[system]["reranker"] == ENSEMBLE:
        smoke_refs[QWEN3_8B] = locked_json("qwen3_8b_smoke_scores.json")
    expected_pool = (
        locked_json("gd1000_expected_pool.json") if SYSTEMS[system]["config"] == GD1000 else {}
    )
    rt.STATE.update(phase="MODEL_CACHE", system=system, stage=stage)
    rt.cache_models()
    plan, queries = panel_order(rt)
    order = select(queries, stage, set(rt.SMOKE))
    records = {
        q["query_id"]: q
        for q in rt.rows(
            ROOT / "data/processed/expand/evaluation/official_qa_source_2026-11-01_v1/records.jsonl"
        )
    }
    engine, _ = build_engine(rt, system)
    metadata = rt.rows(engine.metadata_dir / "metadata.jsonl")
    by_row = {r["row_id"]: r for r in metadata}
    target = out / "results.jsonl"
    if target.exists():
        raise ValueError("không ghi đè output")
    parity = {
        "fused_checked": 0,
        "fused_prefix100_equal": 0,
        "pool_checked": 0,
        "pool_equal": 0,
        "pool_mismatch_ids": [],
        "score_pairs": 0,
        "score_max_abs_diff": 0.0,
        "score_order_equal": 0,
    }
    rt.STATE.update(phase="EVAL", total=len(order))
    with target.open("w") as sink:
        for index, item in enumerate(order, 1):
            qid, day = item["query_id"], item["legal_as_of"]
            record = {"panel": plan["panel"], "system": system, "query_id": qid, "legal_as_of": day}
            started = time.monotonic()
            try:
                question = records[qid]["question"]
                scores = engine.dense.score_rows(question)
                ranked = sorted(scores.items(), key=lambda pair: (-pair[1], pair[0]))[:100]
                record["dense_top"] = [
                    {
                        "row_id": rid,
                        "unit_id": by_row[rid]["unit_id"],
                        "source_entity_id": by_row[rid]["source_entity_id"],
                        "score": score,
                        "rank": rank,
                    }
                    for rank, (rid, score) in enumerate(ranked, 1)
                ]
                result, fused = run_query(engine, system, question, day)
                if fused:
                    parity["fused_checked"] += 1
                    got = "\n".join(c["source_entity_id"] for c in fused[:100])
                    if sha_text(got) != expected[qid]:
                        raise RuntimeError(f"PARITY_FAILED prefix100 fused_top {qid}")
                    parity["fused_prefix100_equal"] += 1
                reranked = result.get("reranked_candidates") or []
                if expected_pool and reranked:
                    parity["pool_checked"] += 1
                    pool = sorted(c["unit_id"] for c in reranked)
                    if sha_text("\n".join(pool)) == expected_pool[qid]["sha256"]:
                        parity["pool_equal"] += 1
                    elif qid in rt.SMOKE:
                        raise RuntimeError(
                            f"PARITY_FAILED pool khác replay v3_dense {qid} ({len(pool)} unit)"
                        )
                    else:
                        parity["pool_mismatch_ids"].append(qid)
                members = getattr(engine.reranker, "last_member_scores", None) or {}
                for name, refs in smoke_refs.items():
                    if qid not in refs:
                        continue
                    ref = refs[qid]
                    source = members.get(name) if members else None
                    if source is None:
                        source = {c["unit_id"]: c["reranker_score"] for c in reranked}
                    got = {u: score for u, score in source.items() if u in ref}
                    if not reranked or len(got) != len(reranked):
                        raise RuntimeError(
                            f"PARITY_FAILED điểm SMOKE {name} chỉ có {len(got)}/{len(reranked)} unit {qid}"
                        )
                    diff = max(abs(got[u] - ref[u]) for u in got)
                    mean = sum(abs(got[u] - ref[u]) for u in got) / len(got)
                    tag = "" if name == RERANKER else f"{name}:"
                    parity["score_pairs"] += len(got)
                    parity["score_max_abs_diff"] = max(parity["score_max_abs_diff"], diff)
                    parity["score_order_equal"] += sorted(
                        got, key=lambda u: (-got[u], u)
                    ) == sorted(got, key=lambda u: (-ref[u], u))
                    parity.setdefault("score_mean_abs_diff", {})[tag + qid] = round(mean, 5)
                    if diff > SCORE_TOLERANCE or mean > SCORE_MEAN_TOLERANCE:
                        raise RuntimeError(
                            f"PARITY_FAILED điểm {name} lệch tối đa {diff:.4f}, TB {mean:.4f} {qid}"
                        )
                slim, keys = rt.compact(result, metadata)
                fields = ("unit_id", "source_entity_id", "row_id", "score", "rank")
                record.update(
                    run_status="COMPLETED",
                    result=slim,
                    retrieval=keys,
                    fused_top=[
                        {k: h[k] for k in fields if k in h}
                        for h in result.get("fused_candidates") or []
                    ],
                    reranked_top=[
                        {k: h[k] for k in (*fields, "reranker_score") if k in h} for h in reranked
                    ],
                )
                if members:
                    # Điểm gốc của từng thành viên reranker gộp, để audit và tái lập phép gộp.
                    record["member_scores"] = {
                        name: {c["unit_id"]: by_unit[c["unit_id"]] for c in reranked}
                        for name, by_unit in members.items()
                    }
            except RuntimeError as error:
                if str(error).startswith("PARITY_FAILED"):
                    rt.receipt(
                        "parity_failure_receipt.json", query_id=qid, error=str(error), parity=parity
                    )
                    raise
                record.update(
                    run_status="RUN_FAILURE",
                    error_type=type(error).__name__,
                    error=str(error),
                    traceback=traceback.format_exc(),
                    retrieval={"pre_rerank": [], "post_rerank": []},
                )
                rt.STATE["failed"] += 1
            except Exception as error:  # noqa: BLE001 - giữ RUN_FAILURE trong mẫu số
                record.update(
                    run_status="RUN_FAILURE",
                    error_type=type(error).__name__,
                    error=str(error),
                    traceback=traceback.format_exc(),
                    retrieval={"pre_rerank": [], "post_rerank": []},
                )
                rt.STATE["failed"] += 1
            record["latency_s"] = time.monotonic() - started
            sink.write(json.dumps(record, ensure_ascii=False, allow_nan=False, default=str) + "\n")
            sink.flush()
            os.fsync(sink.fileno())
            rt.STATE["done"] += 1
            rt.log(
                "query",
                system=system,
                run_stage=stage,
                i=index,
                n=len(order),
                query_id=qid,
                status=record["run_status"],
                pool=len(record.get("reranked_top", [])),
                latency_s=round(record["latency_s"], 2),
                **{k: rt.STATE[k] for k in ("done", "failed")},
            )
    models = engine._models()
    del engine
    gc.collect()
    torch.cuda.empty_cache()
    if stage == "smoke" and (parity["fused_prefix100_equal"] != len(order) or rt.STATE["failed"]):
        rt.receipt("smoke_receipt.json", status="FAILED", parity=parity)
        raise RuntimeError("SMOKE không đạt, dừng trước full")
    rt.receipt(
        f"{'smoke' if stage == 'smoke' else 'shard'}_receipt.json",
        system=system,
        stage=stage,
        queries=len(order),
        failed=rt.STATE["failed"],
        parity=parity,
        models=models,
        torch=torch.__version__,
        runner_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
    )


def merge(system: str, parts: list[Path], out: Path) -> None:
    rt = load_runtime()
    plan, queries = panel_order(rt)
    rows, receipts = [], []
    for part in parts:
        rows += rt.rows(part / "results.jsonl")
        name = (
            "smoke_receipt.json" if (part / "smoke_receipt.json").exists() else "shard_receipt.json"
        )
        receipts.append(json.loads((part / name).read_text()))
    keys = [(r["panel"], r["system"], r["query_id"]) for r in rows]
    want = {(plan["panel"], system, q["query_id"]) for q in queries}
    if len(keys) != len(set(keys)) or set(keys) != want:
        raise ValueError(
            f"thiếu hoặc trùng lượt: {len(keys)} dòng, {len(set(keys))} khóa, cần {len(want)}"
        )
    rank = {q["query_id"]: i for i, q in enumerate(queries)}
    rows.sort(key=lambda r: rank[r["query_id"]])
    out.mkdir(parents=True, exist_ok=True)
    rt.OUT = out
    with (out / "results.jsonl").open("w") as sink:
        for row in rows:
            sink.write(json.dumps(row, ensure_ascii=False, allow_nan=False, default=str) + "\n")
    parity = {}
    for rec in receipts:
        for key, value in rec["parity"].items():
            if isinstance(value, list):
                parity[key] = parity.get(key, []) + value
            elif isinstance(value, dict):
                parity[key] = {**parity.get(key, {}), **value}
            elif key == "score_max_abs_diff":
                parity[key] = max(parity.get(key, 0.0), value)
            else:
                parity[key] = parity.get(key, 0) + value
    config = ROOT / SYSTEMS[system]["config"]
    rt.receipt(
        "completion_receipt.json",
        system=system,
        queries=len(rows),
        failed=sum(r["run_status"] != "COMPLETED" for r in rows),
        parity=parity,
        models=receipts[0]["models"],
        graph_config=str(config.relative_to(ROOT)),
        graph_config_sha256=hashlib.sha256(config.read_bytes()).hexdigest(),
        stages=[{k: rec.get(k) for k in ("stage", "queries", "failed")} for rec in receipts],
        torch=receipts[0]["torch"],
        code_overlay_sha256=os.environ.get("RS_CODE_SHA256"),
        code_git_head=os.environ.get("RS_GIT_HEAD"),
        runner_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
    )


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--system", required=True, choices=sorted(SYSTEMS))
    sub = parser.add_subparsers(dest="cmd", required=True)
    ev = sub.add_parser("eval")
    ev.add_argument("--stage", required=True, help="smoke hoặc i/n")
    mg = sub.add_parser("merge")
    mg.add_argument("--parts", nargs="+", required=True)
    mg.add_argument("--out", required=True)
    args = parser.parse_args()
    os.chdir(ROOT)
    if args.cmd == "eval":
        evaluate(args.system, args.stage)
    else:
        merge(args.system, [Path(p) for p in args.parts], Path(args.out))


if __name__ == "__main__":
    sys.exit(main())
