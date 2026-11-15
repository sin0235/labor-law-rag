"""Đối chứng B0 budget200: cùng corpus/kênh/model, giữ B0-100 gốc để kiểm parity."""

import json
import os
import sys
import threading
import time
import traceback
from pathlib import Path

ROOT = Path("/home/sin235/Projects/TLCN")
TASK = ROOT / "artifacts/runs/expand/corpus_primary_rebuild_2026-11-14"
OUT = Path("/kaggle/working/out")
sys.path[:0] = [str(TASK), str(ROOT / "src")]
import runtime as base

STATE = {"phase": "START", "done": 0, "failed": 0, "total": 143}


def light(hits):
    return [
        {
            k: h[k]
            for k in ("unit_id", "source_entity_id", "rank", "score", "reranker_score")
            if k in h
        }
        for h in hits
    ]


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    stop = threading.Event()

    def heartbeat():
        while not stop.wait(30):
            base.write("heartbeat.json", STATE)
            base.log("heartbeat", **STATE)

    worker = threading.Thread(target=heartbeat, daemon=True)
    worker.start()
    try:
        from labor_law_rag.retrieval.b0_pipeline import B0Pipeline

        STATE["phase"] = "CACHE_MODELS"
        base.cache_models()
        plan = base.read(TASK / "panel_config.json")
        reference = base.read(TASK / "b0_budget200_reference.json")
        questions = {
            r["query_id"]: r["question"]
            for r in base.rows(
                ROOT
                / "data/processed/expand/evaluation/official_qa_source_2026-11-01_v1/records.jsonl"
            )
        }
        dates = {r["query_id"]: r["legal_as_of"] for r in plan["queries"]}
        assert len(dates) == len(plan["queries"]) == 143
        engine = B0Pipeline(base.B0_INDEX, context_token_budget=4096, candidate_budget=200)
        metadata = base.rows(engine.metadata_dir / "metadata.jsonl")
        checks, smoke_cache = [], {}
        STATE["phase"] = "SMOKE_BASELINE100_AND_BUDGET200"
        for qid in base.SMOKE:
            engine.candidate_budget = 100
            old = engine.retrieve(questions[qid], legal_as_of=dates[qid])
            _, old_keys = base.compact(old, metadata)
            expected = reference["smoke"][qid]
            if old_keys != expected["retrieval"]:
                raise ValueError(f"B0-100 không khớp chuỗi retrieval native đã khóa: {qid}")
            source_ids = [c["source_entity_id"] for c in old["fused_candidates"]]
            if source_ids != expected["fused_source_ids"]:
                raise ValueError(f"B0-100 không khớp fused candidates: {qid}")
            engine.candidate_budget = 200
            started = time.monotonic()
            result = engine.retrieve(questions[qid], legal_as_of=dates[qid])
            assert [c["source_entity_id"] for c in result["fused_candidates"][:100]] == source_ids
            assert len(result["fused_candidates"]) <= 200 and result["reranked_candidates"]
            smoke_cache[qid] = (result, time.monotonic() - started)
            checks.append(
                {
                    "query_id": qid,
                    "baseline100_parity": True,
                    "budget200": len(result["fused_candidates"]),
                    "status": result["status"],
                }
            )
            base.log("smoke", **checks[-1])
        base.write(
            "budget_preflight_receipt.json",
            {
                "status": "PASSED",
                "queries": checks,
                "source_native_results_sha256": reference["source_results_sha256"],
            },
        )
        STATE["phase"] = "FULL_B0_200"
        path = OUT / "results.jsonl"
        with path.open("x") as sink:
            for query in plan["queries"]:
                qid, day = query["query_id"], query["legal_as_of"]
                row = {
                    "panel": plan["panel"],
                    "system": "B0-200",
                    "query_id": qid,
                    "legal_as_of": day,
                }
                started = time.monotonic()
                try:
                    result, elapsed = (
                        smoke_cache.pop(qid)
                        if qid in smoke_cache
                        else (engine.retrieve(questions[qid], legal_as_of=day), None)
                    )
                    slim, retrieval = base.compact(result, metadata)
                    row.update(
                        run_status="COMPLETED",
                        result=slim,
                        retrieval=retrieval,
                        fused_top=light(result["fused_candidates"]),
                        reranked_top=light(result["reranked_candidates"]),
                    )
                except Exception as error:  # noqa: BLE001 - giữ RUN_FAILURE trong mẫu số
                    elapsed = None
                    STATE["failed"] += 1
                    row.update(
                        run_status="RUN_FAILURE",
                        error=repr(error),
                        traceback=traceback.format_exc(),
                        retrieval={"pre_rerank": [], "post_rerank": []},
                    )
                row["latency_s"] = elapsed if elapsed is not None else time.monotonic() - started
                sink.write(json.dumps(row, ensure_ascii=False, allow_nan=False) + "\n")
                sink.flush()
                os.fsync(sink.fileno())
                STATE["done"] += 1
                base.log("query", query_id=qid, status=row["run_status"], **STATE)
        STATE["phase"] = "FINISHED"
        stop.set()
        worker.join(timeout=2)
        base.write("heartbeat.json", STATE)
        base.receipt(
            "completion_receipt.json",
            systems=["B0-200"],
            queries=143,
            runs=143,
            failed=STATE["failed"],
            candidate_budget=200,
            channel_limit=100,
            source_native_results_sha256=reference["source_results_sha256"],
            runner_sha256=base.sha(__file__),
            extra_sha256=os.environ["PRIMARY_EXTRA_SHA256"],
        )
        (OUT / "SHA256SUMS").write_text(
            "".join(
                f"{base.sha(p)}  {p.name}\n"
                for p in sorted(OUT.iterdir())
                if p.is_file() and p.name != "SHA256SUMS"
            )
        )
    except BaseException:
        base.write(
            "failure_receipt.json",
            {"status": "FAILED", **STATE, "traceback": traceback.format_exc()},
        )
        raise
    finally:
        stop.set()
        worker.join(timeout=2)


if __name__ == "__main__":
    main()
