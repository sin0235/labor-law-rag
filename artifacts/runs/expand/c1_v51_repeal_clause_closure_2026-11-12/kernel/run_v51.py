"""Dựng index C1 v51 (đóng hiệu lực theo điều khoản bãi bỏ) và replay panel 143 câu tại ngày đăng, trên Kaggle GPU.

Nhánh song song: bảng chính vẫn là C1 v49. Trình tự, dừng ngay khi lệch:
1. Kiểm gói v49 theo FREEZE và gói v51 theo V51_MANIFEST (sha khóa trong code), dựng cây project v49 đủ lineage.
2. Parity: C1 v49 chạy 3 câu SMOKE tại snapshot phải khớp chữ ký đã đóng băng (runtime giống lượt chính).
3. Chồng units v51, dựng lại metadata, BM25 và dense BGE-M3; đúng 729 unit đổi content_hash, đúng 678 unit chuyển
   sang đủ điều kiện; vector dense của unit không đổi phải gần trùng v49.
4. Chồng 3 file graph v51; GraphStore tự đối chiếu input_hashes; kiểm số edge HAS_VERSION.
5. Replay C1 và C1-BM25 trên 143 câu với legal_as_of là ngày đăng (proxy có nhãn). Mỗi lượt ghi ngay; lỗi giữ
   thành RUN_FAILURE. Xuất index v51 kèm receipt để các mốc Q2 khác dùng sau.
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

# Lượt v4 ngày 12/11: trước parity, process cha đã giữ 11,03 GiB GPU 0 ngoài PyTorch (đúng 75% của 14,56 GiB,
# mức JAX/XLA hoặc TensorFlow tự giữ trước khi được import). Tắt giữ trước trước mọi import nặng; process con kế thừa.
os.environ.update(
    XLA_PYTHON_CLIENT_PREALLOCATE="false",
    XLA_PYTHON_CLIENT_ALLOCATOR="platform",
    TF_FORCE_GPU_ALLOW_GROWTH="true",
)

V51_MANIFEST_SHA256 = "1fd55650ee970f8ec7451cb84f400110a7e92c3e6080f88e8cd593c78cae3330"
MODEL = {"name": "BAAI/bge-m3", "revision": "5617a9f61b028005a4858fdac845db406aefb181"}
CORPUS = "data/processed/expand/2026-09-04/fair_eval_v48_data_repair"
EXPECTED_PATCHED = 729
EXPECTED_FLIPPED = 678
SYSTEMS = ("C1", "C1-BM25")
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


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    stop = threading.Event()

    def heartbeat():
        while not stop.wait(60):
            log("heartbeat", **STATE)
            (OUT / "heartbeat.json").write_text(json.dumps(STATE))

    threading.Thread(target=heartbeat, daemon=True).start()
    try:
        hits = list(Path("/kaggle/input").rglob("V51_MANIFEST.json"))
        if len(hits) != 1 or file_sha(hits[0]) != V51_MANIFEST_SHA256:
            raise ValueError("Thiếu, trùng hoặc sai gói v51")
        delta = hits[0].parent
        v51 = json.loads(hits[0].read_text(encoding="utf-8"))
        for name, entry in v51["files"].items():
            if Path(name).name != name:
                raise ValueError("Gói v51 chỉ gồm file phẳng")
            if file_sha(delta / name) != entry["sha256"]:
                raise ValueError(f"Gói v51 sai checksum: {name}")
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
        import numpy as np
        import torch

        if not torch.cuda.is_available() or torch.cuda.device_count() < 2:
            raise RuntimeError("Cần Kaggle T4 x2")
        log(
            "env",
            torch=torch.__version__,
            gpu=torch.cuda.get_device_name(0),
            free_gib=[round(torch.cuda.mem_get_info(i)[0] / 2**30, 2) for i in range(2)],
        )
        STATE["phase"] = "STAGE_V49"
        base.stage(root)
        config = json.loads((root / "runtime/config/c1_full.json").read_text())
        index_dir = base.PROJECT / base.C1_INDEX
        graph_dir = base.PROJECT / base.GRAPH
        units_dir = base.PROJECT / CORPUS / "logical_units"
        units_path = units_dir / "logical_retrieval_units.jsonl"
        if file_sha(units_path) != v51["base_units_sha256"]:
            raise ValueError("units của gói nền không phải v49")

        from labor_law_rag.indexing.provision import (
            complete_provision_indexes,
            prepare_provision_indexes,
        )
        from labor_law_rag.retrieval import dense as dense_module
        from labor_law_rag.retrieval.c1_pipeline import C1Pipeline
        from labor_law_rag.retrieval.dense import DenseRetriever

        def make(system):
            pipeline = C1Pipeline(
                index_dir,
                graph_dir=graph_dir,
                graph_config=config,
                context_token_budget=base.BUDGET,
                **({"dense_enabled": False} if system == "C1-BM25" else {}),
            )
            if system == "C1" and pipeline.dense is None:
                pipeline.dense = DenseRetriever(pipeline.index_dir / "dense", pipeline.metadata_dir)
            return pipeline

        def release():
            # Caller phải bỏ tham chiếu (pipeline = None) trước; del tham số ở đây không giải phóng
            # đối tượng mà main còn giữ (lượt v2 ngày 12/11 OOM vì lý do này).
            gc.collect()
            dense_module._load_model.cache_clear()
            torch.cuda.empty_cache()

        STATE["phase"] = "PARITY_V49"
        # Parity chạy ở process con: lượt v3 ngày 12/11 cho thấy giải phóng trong cùng process vẫn để lại
        # khoảng 13,5 GiB trên GPU 0, nên encoder v51 không nạp được. Process con thoát thì GPU được trả lại.
        old_meta_rows = base.read_rows(index_dir / "metadata/metadata.jsonl")
        subprocess.run(
            [sys.executable, __file__, "--parity"],
            check=True,
            env={
                **os.environ,
                "V51_PARITY_ARGS": json.dumps(
                    {
                        "delta": str(delta),
                        "src": str(root / "runtime/code/src"),
                        "config": str(root / "runtime/config/c1_full.json"),
                        "queries": {q: by_id[q][2] for q in base.SMOKE_IDS},
                    }
                ),
            },
        )
        parity_receipt = json.loads((OUT / "parity_receipt.json").read_text())
        if parity_receipt.get("status") != "PASSED":
            raise RuntimeError("Process con parity v49 không ghi PASSED")
        # Lượt v2 OOM khi nạp encoder v51 dù PyTorch chỉ giữ 3,49 GiB; đo lại trước khi encode.
        free_b, total_b = torch.cuda.mem_get_info()
        smi = subprocess.run(
            ["nvidia-smi", "--query-compute-apps=pid,used_memory", "--format=csv"],
            capture_output=True,
            text=True,
            check=False,
        ).stdout
        log(
            "gpu_after_release",
            free_gib=round(free_b / 2**30, 2),
            total_gib=round(total_b / 2**30, 2),
            torch_allocated_gib=round(torch.cuda.memory_allocated() / 2**30, 2),
            nvidia_smi=smi,
        )
        if free_b < 8 * 2**30:
            raise RuntimeError("GPU chưa được giải phóng sau parity v49; dừng trước khi encode")

        STATE["phase"] = "OVERLAY_UNITS"
        old_index = Path("/kaggle/temp/c1_index_v49")
        shutil.move(str(index_dir), str(old_index))
        for name in ("logical_retrieval_units.jsonl", "run.json"):
            shutil.copyfile(delta / f"units__{name}", units_dir / name)
        if file_sha(units_path) != v51["units_sha256"]:
            raise ValueError("units sau overlay không phải v51")
        catalog = base.PROJECT / CORPUS / "catalog/expanded.json"
        STATE["phase"] = "PREPARE_INDEX"
        bundle = prepare_provision_indexes(
            units_path,
            catalog,
            index_dir,
            model_revision=MODEL["revision"],
            model_name=MODEL["name"],
        )
        log("prepared", status=bundle["status"], counts=bundle["counts"])
        old_meta = {r["unit_id"]: r for r in old_meta_rows}
        new_meta = {r["unit_id"]: r for r in base.read_rows(index_dir / "metadata/metadata.jsonl")}
        if old_meta.keys() != new_meta.keys():
            raise ValueError("tập unit_id lệch v49")
        changed = {
            u for u in new_meta if new_meta[u]["content_hash"] != old_meta[u]["content_hash"]
        }
        flipped = sum(
            1
            for u in changed
            if new_meta[u]["normative_retrieval_eligible"] is True
            and old_meta[u]["normative_retrieval_eligible"] is False
        )
        other = sum(
            1
            for u in new_meta
            if u not in changed
            and new_meta[u]["normative_retrieval_eligible"]
            != old_meta[u]["normative_retrieval_eligible"]
        )
        log(
            "metadata_compared",
            changed=len(changed),
            flipped=flipped,
            other_eligibility_changes=other,
        )
        if len(changed) != EXPECTED_PATCHED or flipped != EXPECTED_FLIPPED or other:
            raise ValueError("metadata v51 không khớp số unit đã vá")
        STATE["phase"] = "ENCODE"
        done = complete_provision_indexes(
            units_path,
            catalog,
            index_dir,
            model_revision=MODEL["revision"],
            model_name=MODEL["name"],
        )
        log("encode_done", status=done["status"], counts=done["counts"])
        if done["status"] != "SUCCEEDED":
            raise RuntimeError(f"bundle không SUCCEEDED: {done['status']}")
        old_map = json.loads(
            (old_index / "dense/row_id_to_unit_id.json").read_text(encoding="utf-8")
        )
        new_map = json.loads(
            (index_dir / "dense/row_id_to_unit_id.json").read_text(encoding="utf-8")
        )
        old_vec = np.load(old_index / "dense/embeddings.npy")
        new_vec = np.load(index_dir / "dense/embeddings.npy")

        def index_of(mapping):
            found = {}
            for vector_row, row in enumerate(mapping["vector_row_ids"]):
                found.setdefault(mapping["unit_ids"][row], []).append(vector_row)
            return found

        a, b = index_of(old_map), index_of(new_map)
        cosines = []
        for unit, old_rows in a.items():
            if unit in changed or unit not in b or len(old_rows) != 1 or len(b[unit]) != 1:
                continue
            x, y = old_vec[old_rows[0]].astype("float64"), new_vec[b[unit][0]].astype("float64")
            cosines.append(float(x @ y / (np.linalg.norm(x) * np.linalg.norm(y))))
        cos = np.array(cosines)
        dense_check = {
            "compared_units": len(cos),
            "min_cosine": float(cos.min()),
            "mean_cosine": float(cos.mean()),
            "below_0.999": int((cos < 0.999).sum()),
        }
        log("dense_compared", **dense_check)
        if dense_check["below_0.999"]:
            raise RuntimeError("dense của unit không đổi lệch v49; encoder không tái lập")
        del old_vec, new_vec
        dense_module._load_model.cache_clear()
        gc.collect()
        torch.cuda.empty_cache()

        STATE["phase"] = "OVERLAY_GRAPH"
        for name in ("graph_nodes.jsonl", "manifest.json", "run.json"):
            shutil.copyfile(delta / f"graph__{name}", graph_dir / name)
        if (
            json.loads((graph_dir / "manifest.json").read_text())["logical_units_sha256"]
            != v51["units_sha256"]
        ):
            raise ValueError("graph không gắn với units v51")

        STATE["phase"] = "EXPORT_INDEX"
        export = OUT / "c1_v51"
        shutil.copytree(index_dir, export)
        index_files = {
            str(p.relative_to(export)): {"sha256": file_sha(p), "bytes": p.stat().st_size}
            for p in sorted(export.rglob("*"))
            if p.is_file()
        }
        (OUT / "index_receipt.json").write_text(
            json.dumps(
                {
                    "status": "FINISHED",
                    "model": MODEL,
                    "counts": done["counts"],
                    "units_sha256": v51["units_sha256"],
                    "patched_units": len(changed),
                    "flipped_eligible": flipped,
                    "dense_vs_v49": dense_check,
                    "files": index_files,
                    "responsible_person": "Trần Phúc Toàn",
                },
                ensure_ascii=False,
                indent=2,
            )
        )

        STATE["phase"] = "FULL_REPLAY"
        metadata = base.read_rows(index_dir / "metadata/metadata.jsonl")
        by_row = {r["row_id"]: r for r in metadata}
        results_path = OUT / "results.jsonl"
        if results_path.exists():
            raise RuntimeError("Output đã tồn tại; không ghi trùng")
        graph_stats = {}
        with (
            results_path.open("w") as sink,
            gzip.open(OUT / "smoke_traces.jsonl.gz", "wt", encoding="utf-8") as traces,
        ):
            for system in SYSTEMS:
                pipeline = make(system)
                graph_stats[system] = base.check_graph(pipeline)
                log("system_ready", system=system, **graph_stats[system])
                failed_here = 0
                for i, (panel, qid, question) in enumerate(queries, 1):
                    day = asof[qid]
                    row = {
                        "panel": panel,
                        "system": system,
                        "query_id": qid,
                        "legal_as_of": day,
                        "corpus": "C1_V51_REPEAL_CLAUSE_CLOSURE",
                    }
                    started = time.monotonic()
                    try:
                        if getattr(pipeline, "dense", None) is not None:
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
                                    {"system": system, "query_id": qid, "result": result},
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
                        failed_here += 1
                    row["latency_s"] = time.monotonic() - started
                    sink.write(
                        json.dumps(row, ensure_ascii=False, allow_nan=False, default=str) + "\n"
                    )
                    sink.flush()
                    os.fsync(sink.fileno())
                    STATE["done"] += 1
                    STATE["failed"] += int(row["run_status"] == "RUN_FAILURE")
                    log(
                        "query",
                        system=system,
                        n=i,
                        of=len(queries),
                        query_id=qid,
                        as_of=day,
                        status=row["run_status"],
                        latency_s=round(row["latency_s"], 2),
                    )
                    if i <= 3 and failed_here:
                        raise RuntimeError(
                            f"Câu đầu của {system} RUN_FAILURE; dừng sớm: {row.get('error')}"
                        )
                pipeline = None
                release()
        rows = base.read_rows(results_path)
        keys = [(r["panel"], r["system"], r["query_id"]) for r in rows]
        expected = {(p, s, q) for s in SYSTEMS for p, q, _ in queries}
        if len(keys) != len(expected) or set(keys) != expected:
            raise ValueError("Thiếu hoặc trùng kết quả replay")
        STATE["phase"] = "FINISHED"
        (OUT / "completion_receipt.json").write_text(
            json.dumps(
                {
                    "status": "FINISHED",
                    "corpus": "C1_V51_REPEAL_CLAUSE_CLOSURE",
                    "systems": list(SYSTEMS),
                    "queries": len(queries),
                    "runs": len(rows),
                    "failed": STATE["failed"],
                    "graph": graph_stats,
                    "package_freeze_sha256": base.FREEZE_SHA256,
                    "v51_manifest_sha256": V51_MANIFEST_SHA256,
                    "units_sha256": v51["units_sha256"],
                    "code_sha256": file_sha(__file__),
                    "files": {p.name: file_sha(p) for p in OUT.iterdir() if p.is_file()},
                    "responsible_person": "Trần Phúc Toàn",
                },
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
    args = json.loads(os.environ["V51_PARITY_ARGS"])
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
