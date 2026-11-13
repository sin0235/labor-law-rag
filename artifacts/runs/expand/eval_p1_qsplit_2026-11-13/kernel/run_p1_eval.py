"""Chạy P1 (dense BGE-M3 fine-tune theo thiết kế tách câu hỏi) đúng một lần trên panel 143 câu tại ngày đăng.

Checkpoint được chọn trước bằng dev OFFICIAL recall@10 cấp Điều, không nhìn panel. Trình tự, dừng ngay khi lệch:
1. Kiểm gói v49 theo FREEZE và gói hỗ trợ v51 theo V51_MANIFEST (chỉ dùng runtime_base, q2_asof, graph lineage),
   dựng cây project v49 đủ lineage. Không chồng units hay graph v51: bảng chính là v49.
2. Bind checkpoint best từ output kernel train (kernel_sources) vào cache HF theo sha256 của bản HF private.
3. Parity: C1 v49 chạy 3 câu SMOKE tại snapshot phải khớp chữ ký đã đóng băng (process con).
4. Dựng lại bundle C1 v49 với model P1: metadata phải trùng sha v49, rồi encode dense.
5. Replay P1 trên 143 câu với legal_as_of là ngày đăng. Mỗi lượt ghi ngay; lỗi giữ thành RUN_FAILURE.
"""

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

os.environ.update(
    XLA_PYTHON_CLIENT_PREALLOCATE="false",
    XLA_PYTHON_CLIENT_ALLOCATOR="platform",
    TF_FORCE_GPU_ALLOW_GROWTH="true",
)

V51_MANIFEST_SHA256 = "1fd55650ee970f8ec7451cb84f400110a7e92c3e6080f88e8cd593c78cae3330"
# Điền từ model_publication.json của checkpoint đã chọn (publish_model.py) trước khi push.
PUBLICATION = None
SYSTEM = "P1"
CORPUS = "data/processed/expand/2026-09-04/fair_eval_v48_data_repair"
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
    keep = ("unit_id", "source_entity_id", "row_id", "score", "rank")
    return [{k: c[k] for k in keep if k in c} for c in (candidates or [])[:TOP]]


def file_sha(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def bind_model(base):
    """Liên kết best checkpoint từ input vào cache HF; mọi file phải khớp sha của bản HF private."""
    hits = [
        p.parent
        for p in Path("/kaggle/input").rglob("model.safetensors")
        if p.parent.name == "best"
    ]
    if len(hits) != 1:
        raise ValueError(f"Cần đúng một best model từ kernel train: {len(hits)}")
    source = hits[0]
    model = PUBLICATION["model"]
    root = Path("/kaggle/temp/hf/hub")
    folder = root / ("models--" + model["name"].replace("/", "--"))
    target = folder / "snapshots" / model["revision"]
    for name, entry in PUBLICATION["files"].items():
        path = source / name
        if not path.is_file() or file_sha(path) != entry["sha256"]:
            raise ValueError(f"Best checkpoint không khớp bản HF: {name}")
        dest = target / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.symlink_to(path)
    (folder / "refs").mkdir(parents=True, exist_ok=True)
    (folder / "refs/main").write_text(model["revision"])
    env = {"HF_HOME": str(root.parent), "HF_HUB_CACHE": str(root)}
    for name, revision, patterns in (base.RERANKER, base.CONTEXT_TOKENIZER, base.BASE_ENCODER):
        child = {**os.environ, **env}
        child.pop("HF_HUB_OFFLINE", None)
        child.pop("TRANSFORMERS_OFFLINE", None)
        subprocess.run(
            [
                sys.executable,
                "-c",
                (
                    "import json,sys;from huggingface_hub import snapshot_download;"
                    "snapshot_download(sys.argv[1],revision=sys.argv[2],"
                    "allow_patterns=json.loads(sys.argv[3]))"
                ),
                name,
                revision,
                json.dumps(patterns),
            ],
            check=True,
            env=child,
        )
    weights = root / "models--BAAI--bge-m3/snapshots" / base.BASE_ENCODER[1] / "pytorch_model.bin"
    if file_sha(weights) != base.BASE_ENCODER_WEIGHTS_SHA256:
        raise ValueError("cache BGE-M3 gốc sai checksum")
    os.environ.update(env, HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1")
    return str(source)


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    stop = threading.Event()

    def heartbeat():
        while not stop.wait(60):
            log("heartbeat", **STATE)
            (OUT / "heartbeat.json").write_text(json.dumps(STATE))

    threading.Thread(target=heartbeat, daemon=True).start()
    try:
        if not PUBLICATION or PUBLICATION.get("status") != "VERIFIED":
            raise ValueError("Chưa điền receipt HF đã xác minh của checkpoint")
        (OUT / "model_publication.json").write_text(
            json.dumps(PUBLICATION, ensure_ascii=False, indent=2)
        )
        hits = list(Path("/kaggle/input").rglob("V51_MANIFEST.json"))
        if len(hits) != 1 or file_sha(hits[0]) != V51_MANIFEST_SHA256:
            raise ValueError("Thiếu, trùng hoặc sai gói hỗ trợ")
        delta = hits[0].parent
        v51 = json.loads(hits[0].read_text(encoding="utf-8"))
        for name in ("runtime_base.py", "q2_asof.json", "graph_lineage_v49.tar.bin"):
            if file_sha(delta / name) != v51["files"][name]["sha256"]:
                raise ValueError(f"Gói hỗ trợ sai checksum: {name}")
        sys.path.insert(0, str(delta))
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
        asof = json.loads((delta / "q2_asof.json").read_text())["as_of"]
        by_id = {q: (p, q, text) for p, q, text in base.load_queries(root)}
        queries = sorted((by_id[q] for q in asof), key=lambda r: r[1])
        if len(queries) != 143:
            raise ValueError("Danh sách replay không khớp 143 ID đã khóa")
        shutil.copyfile(delta / "q2_asof.json", OUT / "q2_asof.json")
        STATE["phase"] = "MODEL_CACHE"
        log("model_bound", model=PUBLICATION["model"], source=bind_model(base))
        import torch

        if not torch.cuda.is_available() or torch.cuda.device_count() < 2:
            raise RuntimeError("Cần Kaggle T4 x2")
        log(
            "env",
            torch=torch.__version__,
            gpu=torch.cuda.get_device_name(0),
            free_gib=[round(torch.cuda.mem_get_info(i)[0] / 2**30, 2) for i in range(2)],
        )
        from sentence_transformers import SentenceTransformer

        model = PUBLICATION["model"]
        probe = SentenceTransformer(model["name"], revision=model["revision"], device="cpu")
        if probe.max_seq_length != 8192:
            raise ValueError(f"max_seq_length của P1 là {probe.max_seq_length}, kỳ vọng 8192")
        log("model_check", max_seq_length=probe.max_seq_length)
        del probe

        STATE["phase"] = "STAGE_V49"
        base.stage(root)
        config = json.loads((root / "runtime/config/c1_full.json").read_text())
        index_dir = base.PROJECT / base.C1_INDEX
        graph_dir = base.PROJECT / base.GRAPH
        units_path = base.PROJECT / CORPUS / "logical_units/logical_retrieval_units.jsonl"
        if file_sha(units_path) != v51["base_units_sha256"]:
            raise ValueError("units của gói nền không phải v49")
        v49_metadata_sha = file_sha(index_dir / "metadata/metadata.jsonl")

        STATE["phase"] = "PARITY_V49"
        subprocess.run(
            [sys.executable, __file__, "--parity"],
            check=True,
            env={
                **os.environ,
                "P1_PARITY_ARGS": json.dumps(
                    {
                        "delta": str(delta),
                        "src": str(root / "runtime/code/src"),
                        "config": str(root / "runtime/config/c1_full.json"),
                        "queries": {q: by_id[q][2] for q in base.SMOKE_IDS},
                    }
                ),
            },
        )
        if json.loads((OUT / "parity_receipt.json").read_text()).get("status") != "PASSED":
            raise RuntimeError("Process con parity v49 không ghi PASSED")
        free_b, _ = torch.cuda.mem_get_info()
        log("gpu_after_parity", free_gib=round(free_b / 2**30, 2))
        if free_b < 8 * 2**30:
            raise RuntimeError("GPU chưa được giải phóng sau parity; dừng trước khi encode")

        from labor_law_rag.indexing.provision import (
            complete_provision_indexes,
            prepare_provision_indexes,
        )
        from labor_law_rag.retrieval.c1_pipeline import C1Pipeline
        from labor_law_rag.retrieval.dense import DenseRetriever

        STATE["phase"] = "PREPARE_INDEX"
        shutil.move(str(index_dir), "/kaggle/temp/c1_index_v49")
        catalog = base.PROJECT / CORPUS / "catalog/expanded.json"
        bundle = prepare_provision_indexes(
            units_path,
            catalog,
            index_dir,
            model_revision=model["revision"],
            model_name=model["name"],
        )
        log("prepared", status=bundle["status"], counts=bundle["counts"])
        if file_sha(index_dir / "metadata/metadata.jsonl") != v49_metadata_sha:
            raise ValueError("metadata dựng với P1 lệch v49")
        STATE["phase"] = "ENCODE"
        done = complete_provision_indexes(
            units_path,
            catalog,
            index_dir,
            model_revision=model["revision"],
            model_name=model["name"],
        )
        log("encode_done", status=done["status"], counts=done["counts"])
        if done["status"] != "SUCCEEDED":
            raise RuntimeError(f"bundle không SUCCEEDED: {done['status']}")
        export = OUT / "c1_p1_index"
        shutil.copytree(index_dir, export)
        (OUT / "index_receipt.json").write_text(
            json.dumps(
                {
                    "status": "FINISHED",
                    "model": model,
                    "counts": done["counts"],
                    "metadata_sha256": v49_metadata_sha,
                    "units_sha256": v51["base_units_sha256"],
                    "files": {
                        str(p.relative_to(export)): {
                            "sha256": file_sha(p),
                            "bytes": p.stat().st_size,
                        }
                        for p in sorted(export.rglob("*"))
                        if p.is_file()
                    },
                    "responsible_person": "Trần Phúc Toàn",
                },
                ensure_ascii=False,
                indent=2,
            )
        )

        STATE["phase"] = "FULL_REPLAY"
        pipeline = C1Pipeline(
            index_dir,
            graph_dir=graph_dir,
            graph_config=config,
            context_token_budget=base.BUDGET,
            dense_model=model,
        )
        if pipeline.dense is None:
            pipeline.dense = DenseRetriever(pipeline.index_dir / "dense", pipeline.metadata_dir)
        graph_stats = base.check_graph(pipeline)
        log("system_ready", system=SYSTEM, **graph_stats)
        metadata = base.read_rows(index_dir / "metadata/metadata.jsonl")
        by_row = {r["row_id"]: r for r in metadata}
        results_path = OUT / "results.jsonl"
        if results_path.exists():
            raise RuntimeError("Output đã tồn tại; không ghi trùng")
        with (
            results_path.open("w") as sink,
            gzip.open(OUT / "smoke_traces.jsonl.gz", "wt", encoding="utf-8") as traces,
        ):
            for i, (panel, qid, question) in enumerate(queries, 1):
                day = asof[qid]
                row = {"panel": panel, "system": SYSTEM, "query_id": qid, "legal_as_of": day}
                started = time.monotonic()
                try:
                    scores = pipeline.dense.score_rows(question)
                    ranked = sorted(scores.items(), key=lambda pair: (-pair[1], pair[0]))
                    row["dense_top"] = [
                        {
                            "row_id": rid,
                            "unit_id": by_row[rid]["unit_id"],
                            "source_entity_id": by_row[rid]["source_entity_id"],
                            "score": score,
                            "rank": j,
                        }
                        for j, (rid, score) in enumerate(ranked[:TOP], 1)
                    ]
                    result = pipeline.retrieve(question, mode="full", legal_as_of=day)
                    if i <= 3:
                        if not result.get("fused_candidates") or not result.get(
                            "reranked_candidates"
                        ):
                            raise RuntimeError("thiếu trace retrieval ở câu đầu")
                        traces.write(
                            json.dumps(
                                {"system": SYSTEM, "query_id": qid, "result": result},
                                ensure_ascii=False,
                                default=str,
                            )
                            + "\n"
                        )
                    slim, keys = base.compact(result, metadata)
                    row.update(
                        run_status="COMPLETED",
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
                STATE["failed"] += int(row["run_status"] == "RUN_FAILURE")
                log(
                    "query",
                    n=i,
                    of=len(queries),
                    query_id=qid,
                    as_of=day,
                    status=row["run_status"],
                    latency_s=round(row["latency_s"], 2),
                )
                if i <= 3 and STATE["failed"]:
                    raise RuntimeError(f"Câu đầu RUN_FAILURE; dừng sớm: {row.get('error')}")
        rows = base.read_rows(results_path)
        keys = [(r["panel"], r["system"], r["query_id"]) for r in rows]
        expected = {(p, SYSTEM, q) for p, q, _ in queries}
        if len(keys) != len(expected) or set(keys) != expected:
            raise ValueError("Thiếu hoặc trùng kết quả replay")
        STATE["phase"] = "FINISHED"
        (OUT / "completion_receipt.json").write_text(
            json.dumps(
                {
                    "status": "FINISHED",
                    "system": SYSTEM,
                    "model": model,
                    "step": PUBLICATION["step"],
                    "source_kernel": PUBLICATION["source_kernel"],
                    "queries": len(queries),
                    "runs": len(rows),
                    "failed": STATE["failed"],
                    "graph": graph_stats,
                    "package_freeze_sha256": base.FREEZE_SHA256,
                    "v51_manifest_sha256": V51_MANIFEST_SHA256,
                    "code_sha256": file_sha(__file__),
                    "files": {p.name: file_sha(p) for p in OUT.iterdir() if p.is_file()},
                    "responsible_person": "Trần Phúc Toàn",
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        log("finished", **STATE)
    except BaseException:
        (OUT / "failure_receipt.json").write_text(
            json.dumps({"status": "FAILED", **STATE, "traceback": traceback.format_exc()}, indent=2)
        )
        raise
    finally:
        stop.set()


def parity_child():
    """Chạy trong process con: C1 v49 trả đúng chữ ký đã đóng băng trên 3 câu SMOKE."""
    args = json.loads(os.environ["P1_PARITY_ARGS"])
    sys.path.insert(0, args["delta"])
    sys.path.insert(0, args["src"])
    import runtime_base as base

    base.OUT = OUT
    base.log = log
    from labor_law_rag.retrieval.c1_pipeline import C1Pipeline
    from labor_law_rag.retrieval.dense import DenseRetriever

    index_dir = base.PROJECT / base.C1_INDEX
    pipeline = C1Pipeline(
        index_dir,
        graph_dir=base.PROJECT / base.GRAPH,
        graph_config=json.loads(Path(args["config"]).read_text()),
        context_token_budget=base.BUDGET,
    )
    if pipeline.dense is None:
        pipeline.dense = DenseRetriever(pipeline.index_dir / "dense", pipeline.metadata_dir)
    log("v49_ready", **base.check_graph(pipeline))
    meta_rows = base.read_rows(index_dir / "metadata/metadata.jsonl")
    parity = []
    for qid in base.SMOKE_IDS:
        result = pipeline.retrieve(args["queries"][qid], mode="full", legal_as_of=base.AS_OF)
        _, keys = base.compact(result, meta_rows)
        signature = hashlib.sha256(json.dumps(keys, sort_keys=True).encode()).hexdigest()
        expected = base.BASELINE_EXPECTED["C1"][qid]
        parity.append({"query_id": qid, "signature": signature, "expected": expected})
        log("parity_query", query_id=qid, matched=signature == expected)
        if signature != expected:
            raise RuntimeError(f"Parity v49 khác lượt đóng băng: {qid}")
    (OUT / "parity_receipt.json").write_text(
        json.dumps({"status": "PASSED", "queries": parity}, indent=2)
    )


if __name__ == "__main__":
    if sys.argv[1:] == ["--parity"]:
        parity_child()
    else:
        main()
