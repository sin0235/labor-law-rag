"""Shard A29: replay C1 và P1 (v3 step 812) với legal_as_of là ngày đăng Q&A của từng câu.

Chỉ 29 câu CURRENT_VERIFIED qua cổng temporal_validity tại ngày đăng (bổ sung cho 116 câu B của replay_pub; hợp nhất theo
(panel, system, query_id)). Cùng code, gói C1 v49 và checkpoint với replay_pub.
Ngày đăng là proxy có nhãn, không phải legal_as_of của vụ việc. B0 không lọc thời gian nên giữ kết quả đã
đóng băng. Mỗi lượt ghi results.jsonl ngay khi xong; lỗi giữ thành RUN_FAILURE, không bỏ câu.
"""

import gc
import hashlib
import json
import os
import shutil
import subprocess
import sys
import threading
import time
import traceback
from pathlib import Path

OUT = Path("/kaggle/working/out")
STARTED = time.monotonic()
STATE = {"phase": "START", "done": 0, "failed": 0}
SUPPORT_MANIFEST_SHA256 = "f9178929d9341e4e59030076e1f9396a2df209f4e77d0f764cc05b67831190ba"
TOP = 100


def log(stage, **fields):
    row = {"stage": stage, "elapsed_s": round(time.monotonic() - STARTED), **fields}
    print(json.dumps(row, ensure_ascii=False), flush=True)
    with (OUT / "progress.jsonl").open("a") as stream:
        stream.write(json.dumps(row, ensure_ascii=False) + "\n")


def light(candidates):
    keep = ("unit_id", "source_entity_id", "row_id", "score", "rank")
    return [{k: c[k] for k in keep if k in c} for c in (candidates or [])[:TOP]]


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    stop = threading.Event()

    def heartbeat():
        while not stop.wait(60):
            log("heartbeat", **STATE)
            (OUT / "heartbeat.json").write_text(json.dumps(STATE))

    threading.Thread(target=heartbeat, daemon=True).start()
    try:
        hits = list(Path("/kaggle/input").rglob("support_manifest.json"))
        if len(hits) != 1:
            raise ValueError("Thiếu hoặc trùng gói hỗ trợ replay")
        if hashlib.sha256(hits[0].read_bytes()).hexdigest() != SUPPORT_MANIFEST_SHA256:
            raise ValueError("Gói hỗ trợ khác manifest đã khóa")
        support = hits[0].parent
        for name, digest in json.loads(hits[0].read_text())["files"].items():
            if Path(name).is_absolute() or ".." in Path(name).parts:
                raise ValueError("Đường dẫn hỗ trợ ngoài gói")
            if hashlib.sha256((support / name).read_bytes()).hexdigest() != digest:
                raise ValueError(f"Gói hỗ trợ sai checksum: {name}")
        sys.path.insert(0, str(support))
        import runtime_base as base
        from common import cache_model, publication
        from replay import sha

        receipt = publication()
        base.P1_MODEL = receipt["model"]
        base.P1_NAME = base.P1_MODEL["name"]
        base.P1_SHA = base.P1_MODEL["revision"]
        base.OUT = OUT
        base.log = log
        STATE["phase"] = "INSTALL"
        subprocess.run([sys.executable, "-m", "pip", "install", "-q", *base.PACKAGES], check=True)
        os.environ.update(USE_TF="0", USE_FLAX="0", TOKENIZERS_PARALLELISM="false")
        root = base.find_root()
        base.verify_package(root)
        sys.path.insert(0, str(root / "runtime/code/src"))
        asof_doc = json.loads((support / "replay_asof.json").read_text())
        asof = asof_doc["as_of"]
        all_queries = base.load_queries(root)
        queries = sorted((r for r in all_queries if r[1] in asof), key=lambda r: r[1])
        if len(queries) != len(asof) or len(asof) != 29:
            raise ValueError("Danh sách replay không khớp 29 ID đã khóa")
        shutil.copyfile(support / "replay_asof.json", OUT / "replay_asof.json")
        (OUT / "query_manifest.json").write_text(json.dumps({
            "model": base.P1_MODEL, "package_freeze_sha256": base.FREEZE_SHA256,
            "replay_asof_sha256": sha(support / "replay_asof.json"),
            "keys": [[p, s, q] for s in ("C1", "P1") for p, q, _ in queries]}, indent=2))
        STATE["phase"] = "MODEL_CACHE"
        cache_model(prefetch=[base.RERANKER, base.CONTEXT_TOKENIZER, base.BASE_ENCODER])
        import torch

        if not torch.cuda.is_available() or torch.cuda.device_count() < 2:
            raise RuntimeError("Cần Kaggle T4 x2")
        log("env", model=base.P1_MODEL, torch=torch.__version__)
        indexes = [p.parent for p in Path("/kaggle/input").rglob("completion_receipt.json")
                   if (p.parent / "c1_dense").is_dir()]
        if len(indexes) != 1:
            raise ValueError(f"Cần đúng một index P1: {len(indexes)}")
        index = indexes[0] / "c1_dense"
        idx_receipt = json.loads((indexes[0] / "completion_receipt.json").read_text())
        if (idx_receipt["model"] != base.P1_MODEL or idx_receipt["status"] != "FINISHED"
                or idx_receipt["package_freeze_sha256"] != base.FREEZE_SHA256
                or idx_receipt["counts"]["units"] != 26103):
            raise ValueError("Index không khớp checkpoint hoặc freeze")
        for name, entry in idx_receipt["files"].items():
            if sha(index / name) != entry["sha256"]:
                raise ValueError(f"Index khác receipt: {name}")
        STATE["phase"] = "NATIVE_PREFLIGHT"
        base.download_lineage()
        base.stage(root)
        config = json.loads((root / "runtime/config/c1_full.json").read_text())
        base.native_preflight(root, config, all_queries)  # parity B0/C1 tại snapshot với bản đã đóng băng
        from labor_law_rag.retrieval import dense as dense_module

        dense_module._load_model.cache_clear()
        gc.collect()
        torch.cuda.empty_cache()

        from labor_law_rag.retrieval.c1_pipeline import C1Pipeline
        from labor_law_rag.retrieval.dense import DenseRetriever
        from labor_law_rag.retrieval.reranker import B0Reranker

        metadata = base.read_rows(base.PROJECT / base.C1_INDEX / "metadata/metadata.jsonl")
        results_path = OUT / "results.jsonl"
        if results_path.exists():
            raise RuntimeError("Output đã tồn tại; không ghi trùng")
        STATE["phase"] = "FULL_REPLAY"
        with results_path.open("w") as sink:
            for system in ("C1", "P1"):
                if system == "P1":
                    shutil.rmtree(base.PROJECT / base.C1_INDEX)
                    shutil.copytree(index, base.PROJECT / base.C1_INDEX)
                    metadata = base.read_rows(base.PROJECT / base.C1_INDEX / "metadata/metadata.jsonl")
                pipeline = C1Pipeline(
                    base.PROJECT / base.C1_INDEX, graph_dir=base.PROJECT / base.GRAPH, graph_config=config,
                    context_token_budget=base.BUDGET,
                    **({"dense_model": base.P1_MODEL} if system == "P1" else {}))
                # C1Pipeline tạo dense lười trong retrieve; dựng sớm bằng cùng lệnh để đo dense thuần trước.
                if pipeline.dense is None:
                    pipeline.dense = DenseRetriever(pipeline.index_dir / "dense", pipeline.metadata_dir)
                if system == "P1":
                    pipeline.reranker = B0Reranker(device=pipeline.device, max_length=pipeline.reranker_max_length,
                                                   batch_size=pipeline.reranker_batch_size)
                by_row = {r["row_id"]: r for r in metadata}
                log("system_ready", system=system, **base.check_graph(pipeline))
                for i, (panel, qid, question) in enumerate(queries, 1):
                    day = asof[qid]
                    row = {"panel": panel, "system": system, "query_id": qid, "legal_as_of": day}
                    started = time.monotonic()
                    try:
                        scores = pipeline.dense.score_rows(question)
                        ranked = sorted(scores.items(), key=lambda pair: (-pair[1], pair[0]))
                        dense = [{"row_id": rid, "unit_id": by_row[rid]["unit_id"],
                                  "source_entity_id": by_row[rid]["source_entity_id"],
                                  "score": score, "rank": j} for j, (rid, score) in enumerate(ranked[:TOP], 1)]
                        result = pipeline.retrieve(question, mode="full", legal_as_of=day)
                        slim, keys = base.compact(result, metadata)
                        row.update(run_status="COMPLETED", result=slim, retrieval=keys, dense_top=dense,
                                   fused_top=light(result.get("fused_candidates")),
                                   reranked_top=light(result.get("reranked_candidates")))
                    except Exception as error:
                        row.update(run_status="RUN_FAILURE", error_type=type(error).__name__,
                                   error=str(error), traceback=traceback.format_exc(),
                                   retrieval={"pre_rerank": [], "post_rerank": []})
                    row["latency_s"] = time.monotonic() - started
                    sink.write(json.dumps(row, ensure_ascii=False, allow_nan=False, default=str) + "\n")
                    sink.flush()
                    os.fsync(sink.fileno())
                    STATE["done"] += 1
                    STATE["failed"] += int(row["run_status"] == "RUN_FAILURE")
                    log("query", system=system, n=i, of=len(queries), query_id=qid, as_of=day,
                        status=row["run_status"], latency_s=round(row["latency_s"], 2))
                    if i <= 3 and system == "C1" and STATE["failed"] >= 3:
                        raise RuntimeError("3 câu đầu đều RUN_FAILURE; dừng sớm")
                del pipeline
                gc.collect()
                dense_module._load_model.cache_clear()
                torch.cuda.empty_cache()
        rows = base.read_rows(results_path)
        keys = [(r["panel"], r["system"], r["query_id"]) for r in rows]
        expected = {(p, s, q) for s in ("C1", "P1") for p, q, _ in queries}
        if len(keys) != len(expected) or set(keys) != expected:
            raise ValueError("Thiếu hoặc trùng kết quả replay")
        STATE["phase"] = "FINISHED"
        (OUT / "completion_receipt.json").write_text(json.dumps({
            "status": "FINISHED", "model": base.P1_MODEL, "queries": len(queries), "systems": ["C1", "P1"],
            "runs": len(rows), "failed": STATE["failed"], "package_freeze_sha256": base.FREEZE_SHA256,
            "code_sha256": sha(__file__), "support_manifest_sha256": SUPPORT_MANIFEST_SHA256,
            "files": {p.name: sha(p) for p in OUT.iterdir() if p.is_file()},
            "responsible_person": "Trần Phúc Toàn"}, indent=2))
        log("finished", **STATE)
    except BaseException:
        (OUT / "failure_receipt.json").write_text(json.dumps({
            "status": "FAILED", **STATE, "traceback": traceback.format_exc()}, indent=2))
        raise
    finally:
        stop.set()


if __name__ == "__main__":
    main()
