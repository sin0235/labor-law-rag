"""Replay C1-BM25 hoặc C1-AITeamVN với legal_as_of là ngày đăng Q&A của từng câu (panel thống nhất 143 câu).

SYSTEM do bộ sinh gói điền. Cùng khung C1 v49 (corpus, graph, reranker, budget) với lượt đóng băng. Trước khi chạy 143 câu,
3 câu SMOKE chạy tại snapshot và phải khớp chữ ký retrieval đã đóng băng của đúng hệ thống này; lệch thì dừng.
Ngày đăng là proxy có nhãn, không phải legal_as_of của vụ việc. Mỗi lượt ghi results.jsonl ngay khi xong; lỗi giữ
thành RUN_FAILURE, không bỏ câu. C1-AITeamVN lưu thêm dense_top (điểm dense không phụ thuộc ngày).
"""

import gc
import gzip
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

SYSTEM = "C1-AITeamVN"
OUT_SYSTEM = SYSTEM + "+RR-AITeamVN"
NEW_RERANKER = {"name": "AITeamVN/Vietnamese_Reranker", "revision": "f536976248403314225d7fdfdbc87f0e9516a54e"}
SUPPORT_MANIFEST_SHA256 = "f1232bd3897141abef5d31e66b286d7a8793f782061c863406945a3cd120276d"
SMOKE_EXPECTED = {
    "official-qa:48bb546c50d0cef3e4ef": "ff1a6b8e4a45b95839db71daf621b0e44e052f8d0e5b6dfb219a3d43e83b81b0",
    "official-qa:4660ebf67f76101f7492": "8618104cb65d4db290481c081a6f8c38fee147030f3b8b341d2a7f8cad9fb136",
    "official-qa:a3e02a0bc3f597407d6b": "6597ab565262fb90e9fad1e2e1155dcb4352e06fb60c2ed9b0c0627388de18ee"
}
AITEAMVN = {"name": "AITeamVN/Vietnamese_Embedding", "revision": "dea33aa1ab339f38d66ae0a40e6c40e0a9249568"}
OUT = Path("/kaggle/working/out")
STARTED = time.monotonic()
STATE = {"phase": "START", "done": 0, "failed": 0}
TOP = 100


def log(stage, **fields):
    row = {"stage": stage, "elapsed_s": round(time.monotonic() - STARTED), **fields}
    print(json.dumps(row, ensure_ascii=False), flush=True)
    with (OUT / "progress.jsonl").open("a") as stream:
        stream.write(json.dumps(row, ensure_ascii=False) + "\n")


def light(candidates):
    keep = ("unit_id", "source_entity_id", "row_id", "score", "rank", "reranker_score")
    return [{k: c[k] for k in keep if k in c} for c in (candidates or [])[:TOP]]


def file_sha(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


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
            raise ValueError("Thiếu hoặc trùng gói hỗ trợ")
        if file_sha(hits[0]) != SUPPORT_MANIFEST_SHA256:
            raise ValueError("Gói hỗ trợ khác manifest đã khóa")
        support = hits[0].parent
        for name, digest in json.loads(hits[0].read_text())["files"].items():
            if Path(name).is_absolute() or ".." in Path(name).parts:
                raise ValueError("Đường dẫn hỗ trợ ngoài gói")
            if file_sha(support / name) != digest:
                raise ValueError(f"Gói hỗ trợ sai checksum: {name}")
        sys.path.insert(0, str(support))
        import runtime_base as base

        base.OUT = OUT
        base.log = log
        STATE["phase"] = "INSTALL"
        subprocess.run([sys.executable, "-m", "pip", "install", "-q", *base.PACKAGES], check=True)
        os.environ.update(USE_TF="0", USE_FLAX="0", TOKENIZERS_PARALLELISM="false")
        root = base.find_root()
        base.verify_package(root)
        base.download_lineage()
        sys.path.insert(0, str(root / "runtime/code/src"))
        asof_doc = json.loads((support / "q2_asof.json").read_text())
        asof = asof_doc["as_of"]
        all_queries = base.load_queries(root)
        by_id = {q: (p, q, text) for p, q, text in all_queries}
        smoke = [by_id[q] for q in SMOKE_EXPECTED]
        queries = sorted((by_id[q] for q in asof), key=lambda r: r[1])
        if len(queries) != len(asof) or len(asof) != 143:
            raise ValueError("Danh sách replay không khớp 143 ID đã khóa")
        shutil.copyfile(support / "q2_asof.json", OUT / "q2_asof.json")
        import torch

        if not torch.cuda.is_available() or torch.cuda.device_count() < 2:
            raise RuntimeError("Cần Kaggle T4 x2")
        log("env", system=SYSTEM, torch=torch.__version__)
        STATE["phase"] = "STAGE"
        base.stage(root)
        config = json.loads((root / "runtime/config/c1_full.json").read_text())

        from labor_law_rag.retrieval.c1_pipeline import C1Pipeline
        from labor_law_rag.retrieval.dense import DenseRetriever

        if SYSTEM == "C1-AITeamVN":
            bundles = [p.parent for p in Path("/kaggle/input").rglob("provision_manifest.json")
                       if p.parent.name == "c1_dense"]
            if len(bundles) != 1:
                raise FileNotFoundError(f"Cần đúng một bundle AITeamVN: {len(bundles)}")
            bundle_manifest = json.loads((bundles[0] / "provision_manifest.json").read_text())
            log("bundle", model=bundle_manifest.get("model"), status=bundle_manifest.get("status"))
            shutil.rmtree(base.PROJECT / base.C1_INDEX)
            shutil.copytree(bundles[0], base.PROJECT / base.C1_INDEX)
            pipeline = C1Pipeline(base.PROJECT / base.C1_INDEX, graph_dir=base.PROJECT / base.GRAPH,
                                  graph_config=config, context_token_budget=base.BUDGET, dense_model=AITEAMVN)
            if pipeline.dense is None:
                pipeline.dense = DenseRetriever(pipeline.index_dir / "dense", pipeline.metadata_dir)
        elif SYSTEM == "C1":
            pipeline = C1Pipeline(base.PROJECT / base.C1_INDEX, graph_dir=base.PROJECT / base.GRAPH,
                                  graph_config=config, context_token_budget=base.BUDGET)
            if pipeline.dense is None:
                pipeline.dense = DenseRetriever(pipeline.index_dir / "dense", pipeline.metadata_dir)
        else:
            raise ValueError(f"Hệ thống không hỗ trợ: {SYSTEM}")
        log("system_ready", system=SYSTEM, **base.check_graph(pipeline))
        metadata = base.read_rows(base.PROJECT / base.C1_INDEX / "metadata/metadata.jsonl")
        by_row = {r["row_id"]: r for r in metadata}

        STATE["phase"] = "PARITY"
        parity = []
        with gzip.open(OUT / "parity_traces.jsonl.gz", "wt", encoding="utf-8") as traces:
            for panel, qid, question in smoke:
                result = pipeline.retrieve(question, mode="full", legal_as_of=base.AS_OF)
                traces.write(json.dumps({"query_id": qid, "result": result}, ensure_ascii=False, default=str) + "\n")
                _, keys = base.compact(result, metadata)
                signature = hashlib.sha256(json.dumps(keys, sort_keys=True).encode()).hexdigest()
                parity.append({"query_id": qid, "signature": signature, "expected": SMOKE_EXPECTED[qid]})
                log("parity_query", system=SYSTEM, query_id=qid, matched=signature == SMOKE_EXPECTED[qid])
                if signature != SMOKE_EXPECTED[qid]:
                    raise RuntimeError(f"Parity khác lượt đóng băng: {SYSTEM}/{qid}")
        (OUT / "parity_receipt.json").write_text(json.dumps({"status": "PASSED", "queries": parity}, indent=2))

        # Đổi reranker sau khi parity với reranker gốc đã qua: chỉ đổi trọng số, giữ max_length/batch_size/cửa sổ.
        STATE["phase"] = "SWAP_RERANKER"
        import labor_law_rag.retrieval.c1_pipeline as c1_module
        import labor_law_rag.retrieval.reranker as reranker_module

        for module, names in ((c1_module, ("_RERANKER_NAME", "_RERANKER_REVISION")),
                              (reranker_module, ("_MODEL_NAME", "_MODEL_REVISION"))):
            for name in names:
                if not isinstance(getattr(module, name, None), str):
                    raise RuntimeError(f"Code đóng băng không có {module.__name__}.{name}; không đổi được reranker")
        old_info = dict(pipeline.reranker.model_info)
        pipeline.reranker = None
        gc.collect()
        torch.cuda.empty_cache()
        c1_module._RERANKER_NAME = reranker_module._MODEL_NAME = NEW_RERANKER["name"]
        c1_module._RERANKER_REVISION = reranker_module._MODEL_REVISION = NEW_RERANKER["revision"]
        pipeline.reranker = reranker_module.B0Reranker(
            device=pipeline.device, max_length=pipeline.reranker_max_length,
            batch_size=pipeline.reranker_batch_size)
        new_info = dict(pipeline.reranker.model_info)
        if new_info["name"] != NEW_RERANKER["name"] or new_info["revision"] != NEW_RERANKER["revision"]:
            raise RuntimeError("Reranker mới không nạp đúng model pin")
        log("reranker_swapped", old=old_info, new=new_info,
            base_model=getattr(pipeline.reranker.model.config, "_name_or_path", None))
        (OUT / "reranker_swap_receipt.json").write_text(json.dumps({"old": old_info, "new": new_info}, indent=2))

        STATE["phase"] = "FULL_REPLAY"
        results_path = OUT / "results.jsonl"
        if results_path.exists():
            raise RuntimeError("Output đã tồn tại; không ghi trùng")
        with results_path.open("w") as sink:
            for i, (panel, qid, question) in enumerate(queries, 1):
                day = asof[qid]
                row = {"panel": panel, "system": OUT_SYSTEM, "dense_system": SYSTEM, "reranker": NEW_RERANKER,
                       "query_id": qid, "legal_as_of": day}
                started = time.monotonic()
                try:
                    if getattr(pipeline, "dense", None) is not None:
                        scores = pipeline.dense.score_rows(question)
                        ranked = sorted(scores.items(), key=lambda pair: (-pair[1], pair[0]))
                        row["dense_top"] = [
                            {"row_id": rid, "unit_id": by_row[rid]["unit_id"],
                             "source_entity_id": by_row[rid]["source_entity_id"], "score": score, "rank": j}
                            for j, (rid, score) in enumerate(ranked[:TOP], 1)]
                    result = pipeline.retrieve(question, mode="full", legal_as_of=day)
                    slim, keys = base.compact(result, metadata)
                    row.update(run_status="COMPLETED", result=slim, retrieval=keys,
                               fused_top=light(result.get("fused_candidates")),
                               reranked_top=light(result.get("reranked_candidates")))
                except Exception as error:  # noqa: BLE001 - giữ lỗi trong mẫu số
                    row.update(run_status="RUN_FAILURE", error_type=type(error).__name__, error=str(error),
                               traceback=traceback.format_exc(), retrieval={"pre_rerank": [], "post_rerank": []})
                row["latency_s"] = time.monotonic() - started
                sink.write(json.dumps(row, ensure_ascii=False, allow_nan=False, default=str) + "\n")
                sink.flush()
                os.fsync(sink.fileno())
                STATE["done"] += 1
                STATE["failed"] += int(row["run_status"] == "RUN_FAILURE")
                log("query", system=SYSTEM, n=i, of=len(queries), query_id=qid, as_of=day,
                    status=row["run_status"], latency_s=round(row["latency_s"], 2))
                if i <= 3 and STATE["failed"] >= 3:
                    raise RuntimeError("3 câu đầu đều RUN_FAILURE; dừng sớm")
        del pipeline
        gc.collect()
        torch.cuda.empty_cache()
        rows = base.read_rows(results_path)
        keys = [(r["panel"], r["system"], r["query_id"]) for r in rows]
        expected = {(p, OUT_SYSTEM, q) for p, q, _ in queries}
        if len(keys) != len(expected) or set(keys) != expected:
            raise ValueError("Thiếu hoặc trùng kết quả replay")
        STATE["phase"] = "FINISHED"
        (OUT / "completion_receipt.json").write_text(json.dumps({
            "status": "FINISHED", "system": OUT_SYSTEM, "dense_system": SYSTEM, "reranker": NEW_RERANKER, "queries": len(queries), "runs": len(rows),
            "failed": STATE["failed"], "package_freeze_sha256": base.FREEZE_SHA256,
            "code_sha256": file_sha(__file__), "support_manifest_sha256": SUPPORT_MANIFEST_SHA256,
            "files": {p.name: file_sha(p) for p in OUT.iterdir() if p.is_file()},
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
