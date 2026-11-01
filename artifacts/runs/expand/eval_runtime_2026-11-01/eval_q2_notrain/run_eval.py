"""Chạy hai mốc Q2 không cần train trên Kaggle GPU: C1-BM25 (khe dense rỗng) và C1-AITeamVN.

Cùng khung với eval_full/run_eval.py (cùng corpus, graph, reranker, budget, mốc 2026-09-04). Hai hệ thống chạy
tuần tự và giải phóng GPU giữa hai hệ thống để tránh OOM; B0 và C1 chuẩn nằm ở lượt eval_full.

Mặc định chỉ 178 câu PRIMARY_OFFICIAL_QA; đặt biến môi trường EVAL_LEGACY=1 để thêm hai panel phụ cũ.
Mỗi (system, query_id) ghi một dòng vào results.jsonl ngay khi xong; chạy lại trong cùng /kaggle/working
sẽ bỏ qua dòng đã có. Lỗi giữ nguyên thành RUN_FAILURE, không bỏ câu.
"""

import gzip
import json
import os
import shutil
import subprocess
import sys
import threading
import time
import traceback
from pathlib import Path

PACKAGES = [
    "numpy==2.0.2",
    "bm25s==0.3.11",
    "transformers==4.51.3",
    "sentence-transformers==5.7.0",
    "huggingface-hub==0.30.2",
]
PROJECT = Path(
    "/kaggle/temp/fair_eval_v30_provision_scope/project"
)  # path tuyệt đối đã ghi trong manifest index
C1_INDEX = "artifacts/indexes/expand/fair_eval_v48_data_repair/c1"
B0_INDEX = "artifacts/indexes/expand/fair_eval_rebuild_v31_stage3_20261024/b0"
GRAPH = "artifacts/runs/expand/fair_eval_2026-10-24_v31/original_278/review_repair_v48/prepared_data_native/graph"
AITEAMVN = {
    "name": "AITeamVN/Vietnamese_Embedding",
    "revision": "dea33aa1ab339f38d66ae0a40e6c40e0a9249568",
}
AS_OF = "2026-09-04"
BUDGET = 4096
OUT = Path("/kaggle/working/out")
STARTED = time.monotonic()
STATE = {"phase": "START", "done": 0, "failed": 0}


def log(stage, **fields):
    event = {"stage": stage, "elapsed_s": round(time.monotonic() - STARTED), **fields}
    print(json.dumps(event, ensure_ascii=False), flush=True)
    with (OUT / "progress.jsonl").open("a", encoding="utf-8") as stream:
        stream.write(json.dumps(event, ensure_ascii=False) + "\n")


def find_root():
    hits = [
        p.parent.parent
        for p in Path("/kaggle/input").rglob("MANIFEST.json")
        if p.parent.name == "corpus"
    ]
    if len(hits) != 1 or not (hits[0] / "runtime/code/src").is_dir():
        raise FileNotFoundError(f"không xác định được gói dữ liệu: {hits}")
    return hits[0]


def read_rows(path):
    with Path(path).open(encoding="utf-8") as stream:
        return [json.loads(line) for line in stream if line.strip()]


def compact(result, metadata_rows):
    """Chiếu kết quả thô sang khóa Điều (scorer đọc được ngay) và bỏ phần nặng.

    Bản đầy đủ nằm trong traces.jsonl.gz; một dòng C1 thô nặng khoảng 38 MB.
    """
    from labor_law_rag.evaluation.source_runtime import _retrieval_keys

    events = [
        {"stage": stage, "candidates": result.get(field, [])}
        for stage, field in (("RRF", "fused_candidates"), ("RERANKER", "reranked_candidates"))
    ]
    heavy = {
        "eligibility",
        "applicability",
        "evidence_packet",
        "channels",
        "fused_candidates",
        "reranked_candidates",
    }
    seeds = {r["source_entity_id"] for r in result.get("fused_candidates", [])}
    admitted = {r["source_entity_id"] for r in result.get("reranked_candidates", [])}
    slim = {k: v for k, v in result.items() if k not in heavy}
    slim["graph_added_source_ids"] = sorted(admitted - seeds)
    slim["seed_removed_source_ids"] = sorted(seeds - admitted)
    return slim, _retrieval_keys(events, metadata_rows)


def overlay(src, dst):
    shutil.copytree(src, dst, dirs_exist_ok=True)


def stage(root):
    """Dựng cây project đúng đường dẫn mà manifest các index đã ghi."""
    overlay(root / "corpus/data", PROJECT / "data")
    overlay(root / "corpus/artifacts", PROJECT / "artifacts")
    # GraphStore.load kiểm lineage từng file stage3 trong input_hashes và cần pyproject.toml để xác
    # định project_root; gói chỉ giữ một phần nên thu hẹp input_hashes về file có mặt. Ba file mapping
    # version (reconstruction, promotion, structure) bắt buộc phải còn: binding của edge HAS_VERSION
    # đối chiếu sha của chúng, thiếu thì C1 mất toàn bộ bước mở rộng identity sang version mà không báo lỗi.
    (PROJECT / "pyproject.toml").write_text("", encoding="utf-8")
    manifest = PROJECT / GRAPH / "manifest.json"
    graph = json.loads(manifest.read_text(encoding="utf-8"))
    kept = {k: v for k, v in graph["input_hashes"].items() if Path(k).is_file()}
    log("graph_lineage", declared=len(graph["input_hashes"]), kept=len(kept))
    for name in (
        "provision_versions.jsonl",
        "normative_provision_versions.jsonl",
        "structure_candidates.jsonl",
    ):
        if not any(k.endswith("/" + name) for k in kept):
            raise RuntimeError(
                f"Gói thiếu file mapping version {name}; edge HAS_VERSION sẽ bị loại"
            )
    graph["input_hashes"] = kept
    manifest.write_text(json.dumps(graph, ensure_ascii=False, indent=2), encoding="utf-8")
    overlay(root / "runtime/c1_index", PROJECT / C1_INDEX)  # thay bản PREPARED bằng bundle có dense


def load_queries(root):
    panels = [("PRIMARY_OFFICIAL_QA", root / "eval/primary_official_qa/queries.jsonl")]
    if os.environ.get("EVAL_LEGACY") == "1":
        panels += [
            ("LEGACY_FAIR_V32", root / "eval/legacy_fair_v32/queries.jsonl"),
            ("LEGACY_HOLDOUT_V1", root / "eval/legacy_holdout_v1/queries.jsonl"),
        ]
    rows = []
    for panel, path in panels:
        for line in path.open(encoding="utf-8"):
            if line.strip():
                row = json.loads(line)
                rows.append((panel, row["query_id"], row["question"]))
    return rows


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    stop = threading.Event()

    def heartbeat():
        while not stop.wait(60):
            (OUT / "heartbeat.json").write_text(
                json.dumps({**STATE, "elapsed_s": round(time.monotonic() - STARTED)})
            )

    threading.Thread(target=heartbeat, daemon=True).start()
    try:
        STATE["phase"] = "INSTALL"
        subprocess.run([sys.executable, "-m", "pip", "install", "-q", *PACKAGES], check=True)
        root = find_root()
        sys.path.insert(0, str(root / "runtime/code/src"))
        os.environ.update(USE_TF="0", USE_FLAX="0", TOKENIZERS_PARALLELISM="false")
        import torch

        if not torch.cuda.is_available():
            raise RuntimeError("eval chỉ chạy Kaggle GPU")
        log("env", gpus=[torch.cuda.get_device_name(i) for i in range(torch.cuda.device_count())])
        if torch.cuda.device_count() < 2:
            raise RuntimeError("cần T4 x2: push với --accelerator NvidiaTeslaT4")

        STATE["phase"] = "STAGE"
        stage(root)
        queries = load_queries(root)
        log("staged", queries=len(queries))

        graph_config = json.loads(
            (root / "runtime/config/c1_full.json").read_text(encoding="utf-8")
        )
        results = OUT / "results.jsonl"
        done = set()
        if results.exists():
            for line in results.open(encoding="utf-8"):
                row = json.loads(line)
                done.add((row["system"], row["query_id"]))

        def aiteamvn_bundle():
            hits = [
                p.parent
                for p in Path("/kaggle/input").rglob("provision_manifest.json")
                if p.parent.name == "c1_dense"
            ]
            if len(hits) != 1:
                raise FileNotFoundError(f"không xác định được bundle AITeamVN: {hits}")
            return hits[0]

        def load_c1(system):
            if system == "C1-BM25":
                return C1Pipeline(
                    PROJECT / C1_INDEX,
                    graph_dir=PROJECT / GRAPH,
                    graph_config=graph_config,
                    context_token_budget=BUDGET,
                    dense_enabled=False,
                )
            shutil.rmtree(PROJECT / C1_INDEX)  # thay bundle BGE-M3 bằng bundle AITeamVN
            shutil.copytree(aiteamvn_bundle(), PROJECT / C1_INDEX)
            return C1Pipeline(
                PROJECT / C1_INDEX,
                graph_dir=PROJECT / GRAPH,
                graph_config=graph_config,
                context_token_budget=BUDGET,
                dense_model=AITEAMVN,
            )

        import gc

        from labor_law_rag.retrieval.c1_pipeline import C1Pipeline

        STATE["phase"] = "RUN"
        with (
            results.open("a", encoding="utf-8") as sink,
            gzip.open(OUT / "traces.jsonl.gz", "at", encoding="utf-8", compresslevel=1) as traces,
        ):
            for system in ("C1-BM25", "C1-AITeamVN"):
                log("load", system=system)
                c1 = load_c1(system)
                metadata = read_rows(PROJECT / C1_INDEX / "metadata/metadata.jsonl")
                for i, (panel, qid, question) in enumerate(queries, 1):
                    if (system, qid) in done:
                        continue
                    t0 = time.monotonic()
                    row = {"panel": panel, "system": system, "query_id": qid}
                    try:
                        result = c1.retrieve(question, mode="full", legal_as_of=AS_OF)
                        traces.write(
                            json.dumps({**row, "result": result}, ensure_ascii=False, default=str)
                            + "\n"
                        )
                        slim, keys = compact(result, metadata)
                        row.update(run_status="COMPLETED", result=slim, retrieval=keys)
                        STATE["done"] += 1
                    except Exception as error:  # noqa: BLE001 - giữ lỗi trong mẫu số
                        row.update(
                            run_status="RUN_FAILURE",
                            error_type=type(error).__name__,
                            error=str(error),
                            traceback=traceback.format_exc(limit=6),
                            retrieval={"pre_rerank": [], "post_rerank": []},
                        )
                        STATE["failed"] += 1
                    row["latency_s"] = round(time.monotonic() - t0, 2)
                    sink.write(json.dumps(row, ensure_ascii=False, default=str) + "\n")
                    sink.flush()
                    log(
                        "query",
                        n=i,
                        of=len(queries),
                        system=system,
                        query_id=qid,
                        status=row["run_status"],
                        latency_s=row["latency_s"],
                    )
                del c1
                gc.collect()
                torch.cuda.empty_cache()
        STATE["phase"] = "FINISHED"
        (OUT / "completion_receipt.json").write_text(
            json.dumps(
                {
                    "status": "FINISHED",
                    "queries": len(queries),
                    "completed": STATE["done"],
                    "failed": STATE["failed"],
                    "as_of": AS_OF,
                    "budget": BUDGET,
                },
                indent=2,
            )
        )
    except BaseException:
        (OUT / "failure_receipt.json").write_text(
            json.dumps(
                {"status": "FAILED", "phase": STATE["phase"], "traceback": traceback.format_exc()},
                indent=2,
            )
        )
        raise
    finally:
        stop.set()


if __name__ == "__main__":
    main()
