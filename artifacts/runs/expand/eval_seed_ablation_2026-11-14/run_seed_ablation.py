"""Ablation thang thành phần Q1: C1 chế độ seed với temporal gate tắt và bật, panel thống nhất 143 câu.

Hai hệ thống dùng cùng gói C1 v49 đóng băng (corpus, index, reranker, budget), chỉ khác công tắc `temporal_gate`:
  C1-SEED-NOGATE  mode=seed, temporal_gate=False  (đơn vị provision version + ngữ cảnh cấu trúc, không lọc thời gian)
  C1-SEED-GATE    mode=seed, temporal_gate=True   (thêm lọc hiệu lực theo legal_as_of)
Cả hai dừng trước graph expansion và chọn evidence (không cần graph), nên unit hỗ trợ cần graph bị loại ở cả hai.
Hiệu C1 full trừ C1-SEED-GATE gộp tác dụng của graph, unit hỗ trợ và chọn evidence.

Preflight: C1 full tại snapshot trên 3 câu SMOKE phải khớp chữ ký retrieval đã đóng băng của C1 trước khi chạy
seed. Seed chưa có chữ ký đóng băng, nên không có parity cho riêng seed. legal_as_of là ngày đăng Q&A (proxy có nhãn).
Mỗi lượt ghi results.jsonl ngay khi xong; lỗi giữ thành RUN_FAILURE, không bỏ câu.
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

SUPPORT_MANIFEST_SHA256 = "85578bf18c1ecffc43670ed66376fc98fba40825d88c14ee45dcc3cbc9ac38a6"
# Gói đóng băng (release9) chưa có công tắc temporal_gate. Bản dùng ở đây là c1_pipeline.py của repo (commit 40f1601),
# khác bản đóng băng chỉ ở công tắc đó; hành vi mặc định (gate bật) được kiểm bằng parity C1 full trên 3 câu SMOKE.
FROZEN_C1_PIPELINE_SHA256 = "7d67bc803b6007acced5cf4d7b7946a26d0aca95f0ba04b2b944730f074d8a38"
GATE_C1_PIPELINE_SHA256 = "1396b9192f7ac36367e13b33e2e50b0f33caca32eb396f29adfabb957dde55c2"
SYSTEMS = (("C1-SEED-GATE", True), ("C1-SEED-NOGATE", False))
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
        frozen_file = root / "runtime/code/src/labor_law_rag/retrieval/c1_pipeline.py"
        if file_sha(frozen_file) != FROZEN_C1_PIPELINE_SHA256:
            raise ValueError("c1_pipeline.py trong gói khác bản release9 đã ghi")
        if file_sha(support / "c1_pipeline_temporal_gate.py") != GATE_C1_PIPELINE_SHA256:
            raise ValueError("c1_pipeline có temporal_gate khác checksum đã khóa")
        patched = Path("/kaggle/temp/code_src")
        shutil.copytree(root / "runtime/code/src", patched)
        shutil.copyfile(
            support / "c1_pipeline_temporal_gate.py", patched / "labor_law_rag/retrieval/c1_pipeline.py"
        )
        sys.path.insert(0, str(patched))
        log("code_overlay", frozen_sha256=FROZEN_C1_PIPELINE_SHA256, gate_sha256=GATE_C1_PIPELINE_SHA256)
        asof = json.loads((support / "q2_asof.json").read_text())["as_of"]
        all_queries = base.load_queries(root)
        by_id = {q: (p, q, text) for p, q, text in all_queries}
        queries = sorted((by_id[q] for q in asof), key=lambda r: r[1])
        if len(queries) != len(asof) or len(asof) != 143:
            raise ValueError("Danh sách replay không khớp 143 ID đã khóa")
        shutil.copyfile(support / "q2_asof.json", OUT / "q2_asof.json")
        import torch

        if not torch.cuda.is_available() or torch.cuda.device_count() < 2:
            raise RuntimeError("Cần Kaggle T4 x2")
        log("env", torch=torch.__version__, systems=[s for s, _ in SYSTEMS])
        STATE["phase"] = "STAGE"
        base.stage(root)
        config = json.loads((root / "runtime/config/c1_full.json").read_text())

        from labor_law_rag.retrieval.c1_pipeline import C1Pipeline
        from labor_law_rag.retrieval.dense import DenseRetriever

        metadata = base.read_rows(base.PROJECT / base.C1_INDEX / "metadata/metadata.jsonl")
        smoke = [by_id[q] for q in base.SMOKE_IDS]
        results_path = OUT / "results.jsonl"
        if results_path.exists():
            raise RuntimeError("Output đã tồn tại; không ghi trùng")
        shared = {}
        statuses = {}
        with results_path.open("w") as sink:
            for system, gate in SYSTEMS:
                pipeline = C1Pipeline(
                    base.PROJECT / base.C1_INDEX,
                    graph_dir=base.PROJECT / base.GRAPH,
                    graph_config=config,
                    context_token_budget=base.BUDGET,
                    temporal_gate=gate,
                )
                if pipeline.dense is None:
                    pipeline.dense = shared.get("dense") or DenseRetriever(
                        pipeline.index_dir / "dense", pipeline.metadata_dir
                    )
                if shared.get("reranker") is not None:
                    pipeline.reranker = shared["reranker"]
                if system == "C1-SEED-GATE":
                    STATE["phase"] = "PARITY_C1_FULL"
                    log("system_ready", system=system, **base.check_graph(pipeline))
                    parity = []
                    for _, qid, question in smoke:
                        result = pipeline.retrieve(question, mode="full", legal_as_of=base.AS_OF)
                        _, keys = base.compact(result, metadata)
                        signature = hashlib.sha256(
                            json.dumps(keys, sort_keys=True).encode()
                        ).hexdigest()
                        expected = base.BASELINE_EXPECTED["C1"][qid]
                        parity.append({"query_id": qid, "signature": signature, "expected": expected})
                        log("parity_query", query_id=qid, matched=signature == expected)
                        if signature != expected:
                            raise RuntimeError(f"Parity C1 full khác lượt đóng băng: {qid}")
                    (OUT / "parity_receipt.json").write_text(
                        json.dumps({"status": "PASSED", "queries": parity}, indent=2)
                    )
                STATE["phase"] = f"REPLAY_{system}"
                statuses[system] = {}
                first_failures = 0
                for i, (panel, qid, question) in enumerate(queries, 1):
                    day = asof[qid]
                    row = {"panel": panel, "system": system, "query_id": qid, "legal_as_of": day}
                    started = time.monotonic()
                    try:
                        result = pipeline.retrieve(question, mode="seed", legal_as_of=day)
                        slim, keys = base.compact(result, metadata)
                        status = result.get("status")
                        statuses[system][status] = statuses[system].get(status, 0) + 1
                        row.update(
                            run_status="COMPLETED",
                            seed_status=status,
                            result=slim,
                            retrieval=keys,
                            fused_top=light(result.get("fused_candidates")),
                            reranked_top=light(result.get("reranked_candidates")),
                        )
                    except Exception as error:  # noqa: BLE001 - giữ lỗi trong mẫu số
                        row.update(
                            run_status="RUN_FAILURE",
                            error_type=type(error).__name__,
                            error=str(error),
                            traceback=traceback.format_exc(),
                            retrieval={"pre_rerank": [], "post_rerank": []},
                        )
                    row["latency_s"] = time.monotonic() - started
                    sink.write(json.dumps(row, ensure_ascii=False, allow_nan=False, default=str) + "\n")
                    sink.flush()
                    os.fsync(sink.fileno())
                    STATE["done"] += 1
                    failed = row["run_status"] == "RUN_FAILURE"
                    STATE["failed"] += int(failed)
                    first_failures = first_failures + int(failed) if i <= 3 else first_failures
                    log("query", system=system, n=i, of=len(queries), query_id=qid, as_of=day,
                        status=row["run_status"], seed_status=row.get("seed_status"),
                        latency_s=round(row["latency_s"], 2))
                    if i <= 3 and first_failures >= 3:
                        raise RuntimeError(f"3 câu đầu đều RUN_FAILURE; dừng sớm: {system}")
                shared["dense"] = pipeline.dense
                shared["reranker"] = pipeline.reranker
                log("system_done", system=system, seed_status_counts=statuses[system])
                del pipeline
                gc.collect()
                torch.cuda.empty_cache()
        rows = base.read_rows(results_path)
        keys = [(r["panel"], r["system"], r["query_id"]) for r in rows]
        expected = {(p, s, q) for s, _ in SYSTEMS for p, q, _ in queries}
        if len(keys) != len(expected) or set(keys) != expected:
            raise ValueError("Thiếu hoặc trùng kết quả replay")
        STATE["phase"] = "FINISHED"
        (OUT / "completion_receipt.json").write_text(json.dumps({
            "status": "FINISHED", "systems": [s for s, _ in SYSTEMS], "queries": len(queries),
            "runs": len(rows), "failed": STATE["failed"], "seed_status_counts": statuses,
            "package_freeze_sha256": base.FREEZE_SHA256, "code_sha256": file_sha(__file__),
            "support_manifest_sha256": SUPPORT_MANIFEST_SHA256,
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
