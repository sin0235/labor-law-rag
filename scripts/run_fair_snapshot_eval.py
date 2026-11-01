"""Chạy mẫu/hai shard B0 và C1-Snapshot từ release nguồn đã khóa trên Kaggle."""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path


def sha256(path):
    with Path(path).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


# Tên variant -> (system, công tắc ablation của SnapshotPipeline).
VARIANTS = {
    "B0": ("B0", {}),
    "B0_NOPRIORITY": ("B0", {"b0_priority": False}),
    "C1": ("C1", {}),
    "C1_NOGRAPH": ("C1", {"graph_expansion": False}),
}


def build_pipelines(index, variants, pipeline_class):
    """Mỗi variant một pipeline cùng budget; variant lạ hoặc trùng bị từ chối."""
    if len(set(variants)) != len(variants) or not set(variants) <= VARIANTS.keys():
        raise ValueError("Variant không hợp lệ hoặc trùng")
    return {
        name: pipeline_class(
            index, VARIANTS[name][0], context_token_budget=4096, **VARIANTS[name][1]
        )
        for name in variants
    }


def run(root: Path, selection_name: str, variants=("B0", "C1")):
    """Không đọc gold; lưu checkpoint và trace đủ để scorer độc lập chạy sau."""
    if selection_name not in {"sample", "a", "b"}:
        raise ValueError("Selection phải là sample/a/b")
    variants = tuple(variants)
    output = Path("/kaggle/working") / f"fair_native_v31_{selection_name}"
    output.mkdir(exist_ok=False)
    started = time.monotonic()
    state = {"phase": "DEPENDENCIES", "completed": 0, "failed": 0}
    stop = threading.Event()

    def report(phase, **details):
        state["phase"] = phase
        event = {"phase": phase, "elapsed_seconds": time.monotonic() - started, **details}
        print(json.dumps(event, ensure_ascii=False), flush=True)
        with (output / "progress.jsonl").open("a") as stream:
            stream.write(json.dumps(event, ensure_ascii=False) + "\n")

    def heartbeat():
        while not stop.wait(45):
            event = {**state, "elapsed_seconds": time.monotonic() - started}
            (output / "heartbeat.json").write_text(json.dumps(event))
            print(json.dumps({"phase": "HEARTBEAT", **event}), flush=True)

    threading.Thread(target=heartbeat, daemon=True).start()
    try:
        packages = [
            "numpy==2.0.2",
            "bm25s==0.3.11",
            "beautifulsoup4==4.15.0",
            "transformers==4.51.3",
            "sentence-transformers==5.7.0",
            "huggingface-hub==0.30.2",
            "llguidance==1.3.0",
            "openpyxl==3.1.5",
            "wrapt==1.17.3",
            "datasets==3.5.0",
        ]
        with (output / "dependencies.log").open("w") as log:
            subprocess.run(
                [sys.executable, "-m", "pip", "install", "-q", *packages],
                check=True,
                stdout=log,
                stderr=subprocess.STDOUT,
                timeout=1800,
            )
        os.environ.update(
            USE_TF="0",
            USE_FLAX="0",
            TOKENIZERS_PARALLELISM="false",
            HF_HUB_DOWNLOAD_TIMEOUT="180",
            HF_HUB_ETAG_TIMEOUT="60",
        )
        sys.path.insert(0, str(root / "src"))
        import awq  # noqa: F401 -- Kiểm dependency generator trước khi chạy retrieval.
        import sentence_transformers
        import torch
        import transformers

        from labor_law_rag.evaluation.runtime import SnapshotPipeline

        if not torch.cuda.is_available():
            raise RuntimeError("Inference chỉ chạy Kaggle GPU")
        manifest = json.loads((root / "release/manifest.json").read_bytes())
        if (
            manifest["artifact_kind"] != "FAIR_NATIVE_SNAPSHOT_EVALUATION"
            or manifest["task_mode"] != "SNAPSHOT_QA"
        ):
            raise ValueError("Release sai tác vụ")
        for name in ("queries.jsonl", "selection.json"):
            if sha256(root / "release" / name) != manifest["files_sha256"][name]:
                raise ValueError(f"Input không khớp release: {name}")
        selection = json.loads((root / "release/selection.json").read_bytes())
        ids = (
            selection["sample_query_ids"]
            if selection_name == "sample"
            else selection["shards"][selection_name]
        )
        queries = {
            q["query_id"]: q
            for q in (json.loads(line) for line in (root / "release/queries.jsonl").open())
        }
        if len(ids) != len(set(ids)) or not set(ids) <= queries.keys():
            raise ValueError("Selection không khép kín")
        index = root / "index"
        if sha256(index / "index_manifest.json") != manifest["index_manifest_sha256"]:
            raise ValueError("Index khác corpus đã khóa")
        report("LOAD_B0_C1", query_count=len(ids), gpu=torch.cuda.get_device_name(0))
        pipelines = build_pipelines(index, variants, SnapshotPipeline)
        rows = []
        with (
            (output / "retrieval_results.jsonl").open("x") as checkpoints,
            (output / "retrieval_traces.jsonl").open("x") as traces,
        ):
            for qid in ids:
                for variant, pipeline in pipelines.items():
                    system = VARIANTS[variant][0]
                    report("QUERY_STARTED", query_id=qid, system=system, variant=variant)
                    t0 = time.monotonic()
                    row = {
                        "panel": "native_content",
                        "query_id": qid,
                        "system": system,
                        "variant": variant,
                        "system_variant": ("C1-Snapshot" if variant == "C1" else variant),
                        "task_mode": "SNAPSHOT_QA",
                        "generation_evaluated": False,
                    }
                    try:
                        retrieval = pipeline.retrieve(queries[qid]["question"])
                        details = pipeline._last_retrieval_details
                        if not all(
                            isinstance(retrieval.get(stage), list)
                            for stage in ("pre_rerank", "post_rerank", "context")
                        ):
                            raise ValueError("Thiếu checkpoint retrieval/context")
                        if len(details["fused_candidates"]) > 100:
                            raise ValueError("B_pre vượt 100")
                        row.update(run_status="COMPLETED", retrieval=retrieval)
                        trace = {
                            **row,
                            "details": details,
                            "stage_timings": pipeline._stage_timings,
                        }
                        state["completed"] += 1
                    except Exception as error:  # noqa: BLE001 -- Giữ lỗi trong mẫu số.
                        row.update(
                            run_status="RUN_FAILURE",
                            error_type=type(error).__name__,
                            error=str(error),
                            retrieval={"pre_rerank": [], "post_rerank": [], "context": []},
                        )
                        trace = dict(row)
                        state["failed"] += 1
                    row["latency_seconds"] = time.monotonic() - t0
                    trace["latency_seconds"] = row["latency_seconds"]
                    checkpoints.write(json.dumps(row, ensure_ascii=False) + "\n")
                    checkpoints.flush()
                    traces.write(json.dumps(trace, ensure_ascii=False) + "\n")
                    traces.flush()
                    rows.append(row)
                    report(
                        "QUERY_FINISHED",
                        query_id=qid,
                        system=system,
                        variant=variant,
                        run_status=row["run_status"],
                        latency_seconds=row["latency_seconds"],
                    )
        expected = {(variant, qid) for variant in pipelines for qid in ids}
        if len(rows) != len(expected) or {(r["variant"], r["query_id"]) for r in rows} != expected:
            raise ValueError("Checkpoint thiếu hoặc trùng")
        generation_checks = []
        if selection_name == "sample":
            for qid in (ids[0], ids[-1]):
                for variant, pipeline in pipelines.items():
                    system = VARIANTS[variant][0]
                    report("GENERATION_PREFLIGHT", query_id=qid, system=system, variant=variant)
                    prediction = pipeline.run(queries[qid])
                    check = {"prediction": prediction, "receipt": pipeline.last_receipt}
                    generation_checks.append(check)
                    with (output / "generation_preflight.jsonl").open("a") as stream:
                        stream.write(json.dumps(check, ensure_ascii=False) + "\n")
                    if (
                        prediction["run_status"] != "COMPLETED"
                        or not prediction["retrieval"]["context"]
                        or not pipeline.last_receipt["stage_timings"].get("generation_seconds")
                    ):
                        raise RuntimeError(f"Mẫu chưa qua generation: {system}/{qid}")
        receipt = {
            "status": "FINISHED",
            "namespace": "expand",
            "selection": selection_name,
            "query_ids": ids,
            "variants": list(variants),
            "expected_calls": len(expected),
            **state,
            "task_mode": "SNAPSHOT_QA",
            "generation_evaluated": False,
            "generation_preflight_calls": len(generation_checks),
            "release_manifest_sha256": sha256(root / "release/manifest.json"),
            "index_manifest_sha256": sha256(index / "index_manifest.json"),
            "worker_code_sha256": sha256(Path(__file__)),
            "runtime": {
                "torch": torch.__version__,
                "transformers": transformers.__version__,
                "sentence_transformers": sentence_transformers.__version__,
                "gpu": torch.cuda.get_device_name(0),
            },
            "output_sha256": {
                name: sha256(output / name)
                for name in ("retrieval_results.jsonl", "retrieval_traces.jsonl")
            },
            "elapsed_seconds": time.monotonic() - started,
            "responsible_person": "Trần Phúc Toàn",
        }
        (output / "completion_receipt.json").write_text(
            json.dumps(receipt, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        report("FINISHED", completed=state["completed"], failed=state["failed"])
    except Exception as error:
        (output / "failure_receipt.json").write_text(
            json.dumps(
                {
                    "status": "FAILED",
                    **state,
                    "error_type": type(error).__name__,
                    "error": str(error),
                    "elapsed_seconds": time.monotonic() - started,
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        raise
    finally:
        stop.set()


def isolated_run(root: Path, selection_name: str, variants=("B0", "C1")):
    """Dùng lại stack QA đã kiểm trên Kaggle, tách package notebook nền."""
    environment = Path("/kaggle/temp/fair_native_v31_env")
    python = environment / "bin/python"
    if Path(sys.prefix) == environment:
        run(root, selection_name)
        return
    stop = threading.Event()
    state = {"phase": "BOOTSTRAP", "status": "RUNNING", "selection": selection_name}
    status_path = Path("/kaggle/working/bootstrap_receipt.json")

    def heartbeat():
        while not stop.wait(45):
            print(json.dumps(state), flush=True)
            status_path.write_text(json.dumps(state))

    threading.Thread(target=heartbeat, daemon=True).start()
    try:
        print(json.dumps(state), flush=True)
        subprocess.run(
            [sys.executable, "-m", "venv", "--without-pip", str(environment)], check=True
        )
        pip = [sys.executable, "-m", "pip", "--python", str(python), "install", "-q"]
        subprocess.run([*pip, "pip==25.0.1", "wrapt==1.17.3"], check=True, timeout=300)
        subprocess.run(
            [*pip, "--index-url", "https://download.pytorch.org/whl/cu124", "torch==2.6.0"],
            check=True,
            timeout=1800,
        )
        subprocess.run(
            [
                *pip,
                "autoawq==0.2.9",
                "accelerate==1.6.0",
                "sentencepiece==0.2.0",
                "safetensors==0.5.3",
                "setuptools==75.8.0",
                "wheel==0.45.1",
            ],
            check=True,
            timeout=1800,
        )
        state["phase"] = "WORKER"
        # Cùng interpreter và package cho mẫu lẫn hai shard.
        source = (
            "import runpy,sys; from pathlib import Path; "
            "runpy.run_path(sys.argv[1])['run'](Path(sys.argv[2]),sys.argv[3],"
            "sys.argv[4].split(','))"
        )
        subprocess.run(
            [
                str(python),
                "-c",
                source,
                str(Path(__file__)),
                str(root),
                selection_name,
                ",".join(variants),
            ],
            check=True,
        )
        state["status"] = "FINISHED"
    except Exception as error:
        state.update(status="FAILED", error_type=type(error).__name__, error=str(error))
        raise
    finally:
        stop.set()
        status_path.write_text(json.dumps(state, indent=2))
