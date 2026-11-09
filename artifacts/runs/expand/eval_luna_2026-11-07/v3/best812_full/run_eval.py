"""Eval V3 best 812: dense thuần, trước/sau rerank, trace có thể replay."""

import gzip
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tarfile
import threading
import time
import traceback
from pathlib import Path

OUT = Path("/kaggle/working/out")
STARTED = time.monotonic()
STATE = {"phase": "START", "done": 0, "failed": 0}
SUPPORT_MANIFEST_SHA256 = "e9e78e5997d1050befe43e001694466cffd9bd47c7c389b4dcbf2c3f0ef81b25"


def log(stage, **fields):
    row = {"stage": stage, "elapsed_s": round(time.monotonic() - STARTED), **fields}
    print(json.dumps(row, ensure_ascii=False), flush=True)
    with (OUT / "progress.jsonl").open("a") as stream:
        stream.write(json.dumps(row, ensure_ascii=False) + "\n")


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
            raise ValueError("Thiếu hoặc trùng gói hỗ trợ eval")
        manifest_path = hits[0]
        if hashlib.sha256(manifest_path.read_bytes()).hexdigest() != SUPPORT_MANIFEST_SHA256:
            raise ValueError("Gói hỗ trợ khác manifest đã khóa")
        support = manifest_path.parent
        manifest = json.loads(manifest_path.read_text())
        for name, digest in manifest["files"].items():
            if Path(name).is_absolute() or ".." in Path(name).parts:
                raise ValueError("Đường dẫn hỗ trợ ngoài gói")
            if hashlib.sha256((support / name).read_bytes()).hexdigest() != digest:
                raise ValueError(f"Gói hỗ trợ sai checksum: {name}")
        sys.path.insert(0, str(support))
        import runtime_base as base
        from common import cache_model, publication
        from replay import Capture, read_gzip, save_assets, sha, verify_roundtrip, write_gzip

        model_receipt = publication()
        base.P1_MODEL = model_receipt["model"]
        base.P1_NAME = base.P1_MODEL["name"]
        base.P1_SHA = base.P1_MODEL["revision"]
        base.P1_WEIGHTS_SHA256 = model_receipt["files"]["model.safetensors"]["sha256"]
        base.OUT = OUT
        base.log = log
        STATE["phase"] = "INSTALL"
        log("install", packages=base.PACKAGES)
        subprocess.run([sys.executable, "-m", "pip", "install", "-q", *base.PACKAGES],
                       check=True)
        os.environ.update(USE_TF="0", USE_FLAX="0", TOKENIZERS_PARALLELISM="false")
        root = base.find_root()
        base.verify_package(root)
        sys.path.insert(0, str(root / "runtime/code/src"))
        selection = json.loads((support / "selection158.json").read_text())
        selected = {r["query_id"] for r in selection["queries"]}
        queries = [r for r in base.load_queries(root) if r[1] in selected]
        if len(queries) != 158 or {r[1] for r in queries} != selected:
            raise ValueError("Danh sách inference không đúng 158 ID đã khóa")
        queries.sort(key=lambda row: row[1] not in base.SMOKE_IDS)
        shutil.copyfile(support / "selection158.json", OUT / "selection158.json")
        query_manifest = {"model": base.P1_MODEL, "package_freeze_sha256": base.FREEZE_SHA256,
                          "queries_sha256": sha(root / "eval/primary_official_qa/queries.jsonl"),
                          "selection_sha256": sha(support / "selection158.json"),
                          "keys": [[p, "P1", q] for p, q, _ in queries]}
        (OUT / "query_manifest.json").write_text(json.dumps(query_manifest, indent=2))
        STATE["phase"] = "MODEL_CACHE"
        cache_model(prefetch=[base.RERANKER, base.CONTEXT_TOKENIZER, base.BASE_ENCODER])
        import torch

        if not torch.cuda.is_available() or torch.cuda.device_count() < 2:
            raise RuntimeError("Cần Kaggle T4 x2")
        log("env", model=base.P1_MODEL, torch=torch.__version__,
            gpus=[torch.cuda.get_device_name(i) for i in range(torch.cuda.device_count())])
        STATE["phase"] = "INDEX"
        log("index_start", reason="Checkpoint 812 khác 580; cần embedding tương ứng")
        reused = [p.parent for p in Path("/kaggle/input").rglob("completion_receipt.json")
                  if (p.parent / "c1_dense").is_dir()]
        if len(reused) > 1:
            raise ValueError("Có nhiều index dùng lại; không chọn ngẫu nhiên")
        if reused:
            log("index_reused", path=str(reused[0]))
            index = reused[0] / "c1_dense"
        else:
            subprocess.run([sys.executable, str(support / "run_index.py")], check=True)
            index = Path("/kaggle/working/index/c1_dense")
        receipt = json.loads((index.parent / "completion_receipt.json").read_text())
        if (receipt["model"] != base.P1_MODEL or receipt["status"] != "FINISHED"
                or receipt["package_freeze_sha256"] != base.FREEZE_SHA256
                or receipt["counts"]["units"] != 26103):
            raise ValueError("Index không khớp checkpoint hoặc freeze")
        for name, entry in receipt["files"].items():
            if sha(index / name) != entry["sha256"]:
                raise ValueError(f"Index khác receipt: {name}")
        STATE["phase"] = "NATIVE_PREFLIGHT"
        base.download_lineage()
        base.stage(root)
        config = json.loads((root / "runtime/config/c1_full.json").read_text())
        base.native_preflight(root, config, queries)
        # Encoder zero-shot của preflight nằm trong lru_cache; giải phóng trước khi nạp checkpoint P1.
        import gc

        from labor_law_rag.retrieval import dense as _dense_module
        _dense_module._load_model.cache_clear()
        gc.collect()
        torch.cuda.empty_cache()
        log("gpu_memory_after_preflight", free_total=[list(torch.cuda.mem_get_info(i)) for i in range(torch.cuda.device_count())])

        from labor_law_rag.evaluation.source_runtime import _retrieval_keys
        from labor_law_rag.retrieval.c1_pipeline import C1Pipeline
        from labor_law_rag.retrieval.dense import DenseRetriever
        from labor_law_rag.retrieval.reranker import B0Reranker

        shutil.rmtree(base.PROJECT / base.C1_INDEX)
        shutil.copytree(index, base.PROJECT / base.C1_INDEX)
        c1 = C1Pipeline(base.PROJECT / base.C1_INDEX, graph_dir=base.PROJECT / base.GRAPH,
                        graph_config=config, context_token_budget=base.BUDGET,
                        dense_model=base.P1_MODEL)
        log("p1_graph_verified", **base.check_graph(c1))
        c1.dense = DenseRetriever(c1.index_dir / "dense", c1.metadata_dir)
        c1.reranker = B0Reranker(device=c1.device, max_length=c1.reranker_max_length,
                                  batch_size=c1.reranker_batch_size)
        capture = Capture(c1)
        assets_path = OUT / "replay_assets.json.gz"
        assets_receipt = save_assets(c1, assets_path, {
            "model": base.P1_MODEL, "freeze_sha256": base.FREEZE_SHA256,
            "support_manifest_sha256": SUPPORT_MANIFEST_SHA256,
            "c1_pipeline_sha256": sha(root / "runtime/code/src/labor_law_rag/retrieval/c1_pipeline.py"),
        })
        with tarfile.open(OUT / "replay_runtime_code.tar.gz", "w:gz") as archive:
            archive.dereference = True
            archive.add(root / "runtime/code/src", arcname="src")
            for name in ("replay.py", "model_publication.json", "selection158.json"):
                archive.add(support / name, arcname=name)
            cache = Path(os.environ["HF_HUB_CACHE"])
            folder = cache / "models--Qwen--Qwen3-8B-AWQ" / "snapshots" / base.CONTEXT_TOKENIZER[1]
            archive.add(folder, arcname="context_tokenizer", recursive=True)
        metadata = base.read_rows(c1.metadata_dir / "metadata.jsonl")
        metadata_by_row = {r["row_id"]: r for r in metadata}
        STATE["phase"] = "P1_PREFLIGHT"
        results_path = OUT / "results.jsonl"
        dense_path = OUT / "dense_only.jsonl"
        trace_index = OUT / "trace_index.jsonl"
        if any(p.exists() for p in (results_path, dense_path, trace_index)):
            raise RuntimeError("Output đã tồn tại; cần đối soát trước khi resume, không ghi trùng")
        roundtrip_ids = []
        with results_path.open("w") as results, dense_path.open("w") as dense_sink, trace_index.open("w") as index_sink:
            for i, (panel, qid, question) in enumerate(queries, 1):
                key = {"panel": panel, "system": "P1", "query_id": qid}
                row = dict(key)
                dense_row = dict(key)
                capture.clear()
                result, dense_scores = None, []
                started = time.monotonic()
                try:
                    # Không temporal mask/fusion/graph/reranker cho phép đo dense thuần.
                    t0 = time.monotonic()
                    scores = c1.dense.score_rows(question)
                    dense_scores = sorted(scores.items(), key=lambda pair: (-pair[1], pair[0]))
                    hits = [{"row_id": rid, "unit_id": metadata_by_row[rid]["unit_id"],
                             "source_entity_id": metadata_by_row[rid]["source_entity_id"],
                             "score": score, "rank": j}
                            for j, (rid, score) in enumerate(dense_scores, 1)]
                    keys = _retrieval_keys([{"stage": "RRF", "candidates": hits}], metadata)
                    dense_row.update(run_status="COMPLETED", article_keys=keys["pre_rerank"],
                                     candidates=hits[:100], latency_s=time.monotonic() - t0)
                except Exception as error:
                    dense_row.update(run_status="RUN_FAILURE", error_type=type(error).__name__,
                                     error=str(error), article_keys=[])
                pipeline_started = time.monotonic()
                try:
                    result = c1.retrieve(question, mode="full", legal_as_of=base.AS_OF)
                    if i <= len(base.SMOKE_IDS) and (not capture.inputs or not capture.selection_inputs):
                        raise RuntimeError("Mẫu P1 thiếu biên reranker/selector")
                    slim, keys = base.compact(result, metadata)
                    row.update(run_status="COMPLETED", result=slim, retrieval=keys)
                    row["retrieval_admitted"] = _retrieval_keys([
                        {"stage": "RRF", "candidates": capture.inputs["windows"]}
                    ], metadata)["pre_rerank"] if capture.inputs else []
                except Exception as error:
                    row.update(run_status="RUN_FAILURE", error_type=type(error).__name__,
                               error=str(error), traceback=traceback.format_exc(),
                               retrieval={"pre_rerank": [], "post_rerank": []})
                row["latency_s"] = time.monotonic() - pipeline_started
                trace = {**key, **capture.record(result), "question": question,
                         "dense_row_scores": dense_scores, "dense_result": dense_row,
                         "pipeline_result": row, "assets_sha256": assets_receipt["sha256"]}
                trace_path = OUT / "traces" / (hashlib.sha256(qid.encode()).hexdigest() + ".json.gz")
                saved = write_gzip(trace_path, trace)
                if i <= len(base.SMOKE_IDS) and row["run_status"] == "COMPLETED":
                    verify_roundtrip(read_gzip(assets_path), read_gzip(trace_path))
                    roundtrip_ids.append(qid)
                saved.update(**key, path=str(trace_path.relative_to(OUT)),
                             replay_status=trace["replay_status"],
                             candidates=len(capture.inputs["windows"]) if capture.inputs else 0,
                             run_status=row["run_status"])
                for stream, value in ((dense_sink, dense_row), (results, row), (index_sink, saved)):
                    stream.write(json.dumps(value, ensure_ascii=False, allow_nan=False) + "\n")
                    stream.flush()
                    os.fsync(stream.fileno())
                STATE["done"] += 1
                STATE["failed"] += int(row["run_status"] == "RUN_FAILURE")
                log("query", n=i, of=158, query_id=qid, status=row["run_status"],
                    dense_status=dense_row["run_status"], trace_sha256=saved["sha256"],
                    latency_s=round(time.monotonic() - started, 2))
                if i <= len(base.SMOKE_IDS) and (row["run_status"] != "COMPLETED" or dense_row["run_status"] != "COMPLETED"):
                    raise RuntimeError("P1 preflight thất bại; dừng trước full eval")
                if i == len(base.SMOKE_IDS):
                    (OUT / "p1_runtime_receipt.json").write_text(json.dumps({
                        "status": "PASSED", "graph": base.check_graph(c1),
                        "replay_roundtrip_ids": roundtrip_ids, "model": base.P1_MODEL}))
                    STATE["phase"] = "FULL_EVAL"
                    log("p1_preflight_passed", replay_roundtrip=len(roundtrip_ids))
        rows = base.read_rows(results_path)
        dense_rows = base.read_rows(dense_path)
        traces = base.read_rows(trace_index)
        expected = {(p, "P1", q) for p, q, _ in queries}
        for collection in (rows, dense_rows, traces):
            keys = [(r["panel"], r["system"], r["query_id"]) for r in collection]
            if len(keys) != 158 or set(keys) != expected:
                raise ValueError("Thiếu/trùng kết quả hoặc trace")
        for entry in traces:
            if sha(OUT / entry["path"]) != entry["sha256"]:
                raise ValueError("Trace lệch checksum sau khi ghi")
        STATE["phase"] = "FINISHED"
        receipt = {"status": "FINISHED", "model": base.P1_MODEL, "queries": 158,
                   "completed": 158 - STATE["failed"], "failed": STATE["failed"],
                   "dense_failed": sum(r["run_status"] == "RUN_FAILURE" for r in dense_rows),
                   "package_freeze_sha256": base.FREEZE_SHA256, "code_sha256": sha(__file__),
                   "support_manifest_sha256": SUPPORT_MANIFEST_SHA256,
                   "replay_roundtrip_ids": roundtrip_ids,
                   "files": {p.name: sha(p) for p in OUT.iterdir() if p.is_file()},
                   "responsible_person": "Trần Phúc Toàn"}
        (OUT / "completion_receipt.json").write_text(json.dumps(receipt, indent=2))
        log("finished", **STATE)
    except BaseException:
        (OUT / "failure_receipt.json").write_text(json.dumps({
            "status": "FAILED", **STATE, "traceback": traceback.format_exc()}, indent=2))
        raise
    finally:
        stop.set()


if __name__ == "__main__":
    main()
