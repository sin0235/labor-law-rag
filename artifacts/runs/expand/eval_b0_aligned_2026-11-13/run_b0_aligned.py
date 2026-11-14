"""Dựng index B0 trên corpus cấp Điều dẫn xuất từ C1 rồi chạy B0 trên panel thống nhất 143 câu (Colab GPU).

Corpus B0 lấy từ `scripts/derive_b0_from_c1_units.py` (cùng tập Điều-version với C1). Toàn bộ index (metadata, BM25,
dense BGE-M3) dựng một lần trong cùng đường dẫn mà B0Pipeline kiểm lineage. Mã chạy là `runtime/code/src` đã đóng băng
trong gói release9 (FREEZE.repo_commit). Kết quả không ghi đè B0 đóng băng; hệ thống được đặt tên `B0_ALIGNED`.

Mỗi câu ghi một dòng vào results.jsonl ngay khi xong; chạy lại sẽ bỏ qua câu đã có. Lỗi giữ thành RUN_FAILURE.
Dừng ngay nếu thiếu input lineage, lệch checksum, hoặc embedding của cửa sổ chung lệch embedding B0 đóng băng.
"""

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

PROJECT = Path(os.environ.get("B0_PROJECT", "/content/project"))
OUT = Path(os.environ.get("B0_OUT", "/content/out"))
HF_ROOT = Path(os.environ.get("B0_HF", "/content/hf"))
PLATFORM = os.environ.get("B0_PLATFORM", "Google Colab")
PACKAGE_MANIFEST_SHA256 = os.environ["PACKAGE_MANIFEST_SHA256"]
UNITS_DIR = PROJECT / "data/processed/expand/2026-09-04/b0_c1_aligned_2026-11-14/b0_articles"
CATALOG = PROJECT / "data/processed/expand/2026-09-04/b0_c1_aligned_2026-11-14/catalog/expanded.json"
INDEX = PROJECT / "artifacts/indexes/expand/b0_c1_aligned_2026-11-14/b0"
FROZEN_DENSE = PROJECT / "frozen_b0_dense"
QUERIES = PROJECT / "eval/queries_143.jsonl"
AS_OF = "2026-09-04"
BUDGET = 4096
TOP = 100
SYSTEM = "B0_ALIGNED"
STAGE = os.environ["STAGE"]  # build: dựng index (transformers tương thích FlagEmbedding); eval: chạy B0 (bản đã khóa 4.51.3)
if STAGE not in ("build", "eval"):
    raise SystemExit("STAGE phải là build hoặc eval")
BASE_ENCODER = ("BAAI/bge-m3", "5617a9f61b028005a4858fdac845db406aefb181", ["*.json", "*.model", "pytorch_model.bin"])
BASE_ENCODER_WEIGHTS_SHA256 = "b5e0ce3470abf5ef3831aa1bd5553b486803e83251590ab7ff35a117cf6aad38"
RERANKER = ("BAAI/bge-reranker-v2-m3", "953dc6f6f85a1b2dbfca4c34a2796e7dde08d41e", ["*.json", "*.model", "*.safetensors"])
CONTEXT_TOKENIZER = (
    "Qwen/Qwen3-8B-AWQ",
    "4da05a8edb55c6046cce958586c33b61da07bb79",
    ["*.json", "merges.txt", "vocab.json"],
)
MIN_SHARED_COSINE = 0.999
STARTED = time.monotonic()
STATE = {"phase": "START", "done": 0, "failed": 0}


def sha(path):
    digest = hashlib.sha256()
    with open(path, "rb") as stream:
        for block in iter(lambda: stream.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def log(stage, **fields):
    row = {"stage": stage, "elapsed_s": round(time.monotonic() - STARTED), **fields}
    print(json.dumps(row, ensure_ascii=False), flush=True)
    with (OUT / "progress.jsonl").open("a", encoding="utf-8") as stream:
        stream.write(json.dumps(row, ensure_ascii=False) + "\n")


def verify_package():
    manifest_path = PROJECT / "package_manifest.json"
    if sha(manifest_path) != PACKAGE_MANIFEST_SHA256:
        raise ValueError("package_manifest.json khác checksum đã khóa")
    files = json.loads(manifest_path.read_text())["files"]
    for name, digest in files.items():
        if Path(name).is_absolute() or ".." in Path(name).parts:
            raise ValueError(f"đường dẫn ngoài gói: {name}")
        if not (PROJECT / name).is_file() or sha(PROJECT / name) != digest:
            raise ValueError(f"gói thiếu hoặc lệch checksum: {name}")
    log("package_verified", files=len(files))


def cache_models():
    root = HF_ROOT / "hub"
    env = {"HF_HOME": str(root.parent), "HF_HUB_CACHE": str(root)}
    for name, revision, patterns in (BASE_ENCODER, RERANKER, CONTEXT_TOKENIZER):
        subprocess.run(
            [
                sys.executable,
                "-c",
                "import json,sys;from huggingface_hub import snapshot_download;"
                "snapshot_download(sys.argv[1],revision=sys.argv[2],allow_patterns=json.loads(sys.argv[3]))",
                name,
                revision,
                json.dumps(patterns),
            ],
            check=True,
            env={**os.environ, **env},
        )
    weights = root / "models--BAAI--bge-m3/snapshots" / BASE_ENCODER[1] / "pytorch_model.bin"
    if not weights.is_file() or sha(weights) != BASE_ENCODER_WEIGHTS_SHA256:
        raise ValueError("cache BGE-M3 thiếu hoặc sai checksum pytorch_model.bin")
    os.environ.update(env, HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1")


def build_indexes():
    import numpy as np
    import torch

    from labor_law_rag.indexing import b0_dense
    from labor_law_rag.indexing.metadata import build_metadata_index
    from labor_law_rag.indexing.sparse import build_sparse_index

    units = UNITS_DIR / "logical_retrieval_units.jsonl"
    if INDEX.exists():  # lượt trước dừng giữa chừng (chưa có dense_manifest): bỏ phần dở của chính lượt này
        shutil.rmtree(INDEX)
    INDEX.parent.mkdir(parents=True, exist_ok=True)
    t = time.monotonic()
    build_metadata_index(units, CATALOG, INDEX / "metadata", "expand")
    log("metadata_built", seconds=round(time.monotonic() - t))
    t = time.monotonic()
    build_sparse_index(units, INDEX / "metadata", INDEX / "sparse", "expand")
    log("sparse_built", seconds=round(time.monotonic() - t))

    bundle = PROJECT / "artifacts/runs/expand/b0_c1_aligned_2026-11-14/input_b0_manifest.json"
    git_sha = json.loads(bundle.read_text())["expected_git_sha"]
    t = time.monotonic()
    model, tokenizer, torch_module = b0_dense._load_model()
    b0_dense._build_dense_index(
        units,
        UNITS_DIR / "run.json",
        UNITS_DIR / "coverage_report.json",
        bundle,
        INDEX / "dense",
        namespace="expand",
        encoder=model,
        tokenizer=tokenizer,
        torch_module=torch_module,
        git_sha=git_sha,
    )
    log("dense_built", seconds=round(time.monotonic() - t))
    del model
    torch.cuda.empty_cache()

    # Đối chiếu embedding cửa sổ trùng (cùng unit_id, cùng văn bản) với B0 đóng băng để kiểm môi trường encode.
    old_ids = [json.loads(line)["unit_id"] for line in (FROZEN_DENSE / "row_id_to_unit_id.jsonl").open()]
    new_ids = [json.loads(line)["unit_id"] for line in (INDEX / "dense/row_id_to_unit_id.jsonl").open()]
    old = np.load(FROZEN_DENSE / "embeddings.npy")
    new = np.load(INDEX / "dense/embeddings.npy")
    old_row = {unit: i for i, unit in enumerate(old_ids)}
    pairs = [(old_row[unit], i) for i, unit in enumerate(new_ids) if unit in old_row]
    cosine = np.sum(old[[a for a, _ in pairs]] * new[[b for _, b in pairs]], axis=1)
    summary = {
        "shared_windows": len(pairs),
        "new_only_windows": len(new_ids) - len(pairs),
        "cosine_min": float(cosine.min()),
        "cosine_mean": float(cosine.mean()),
    }
    log("dense_parity_vs_frozen_b0", **summary)
    (OUT / "dense_parity_receipt.json").write_text(json.dumps(summary, indent=2))
    if summary["cosine_min"] < MIN_SHARED_COSINE:
        raise RuntimeError(f"embedding cửa sổ trùng lệch B0 đóng băng: {summary}")


def light(candidates):
    keep = ("unit_id", "source_entity_id", "row_id", "score", "rank")
    return [{k: c[k] for k in keep if k in c} for c in (candidates or [])[:TOP]]


def evaluate():
    from labor_law_rag.evaluation.source_runtime import _retrieval_keys
    from labor_law_rag.retrieval.b0_pipeline import B0Pipeline

    queries = [json.loads(line) for line in QUERIES.open(encoding="utf-8") if line.strip()]
    pipeline = B0Pipeline(INDEX, context_token_budget=BUDGET)
    metadata = [json.loads(line) for line in (INDEX / "metadata/metadata.jsonl").open(encoding="utf-8")]
    log("b0_ready", windows=len(metadata), reranker=pipeline.reranker.model_info)
    results = OUT / "results.jsonl"
    done = set()
    if results.exists():
        done = {json.loads(line)["query_id"] for line in results.open() if line.strip()}
    heavy = {"eligibility", "applicability", "evidence_packet", "channels", "fused_candidates", "reranked_candidates"}
    with results.open("a") as sink:
        for i, item in enumerate(queries, 1):
            qid = item["query_id"]
            if qid in done:
                continue
            row = {"panel": "UNIFIED_143", "system": SYSTEM, "query_id": qid, "legal_as_of": AS_OF}
            started = time.monotonic()
            try:
                result = pipeline.retrieve(item["question"], legal_as_of=AS_OF)
                events = [
                    {"stage": stage, "candidates": result.get(field, [])}
                    for stage, field in (("RRF", "fused_candidates"), ("RERANKER", "reranked_candidates"))
                ]
                slim = {k: v for k, v in result.items() if k not in heavy}
                row.update(
                    run_status="COMPLETED",
                    result=slim,
                    retrieval=_retrieval_keys(events, metadata),
                    fused_top=light(result.get("fused_candidates")),
                    reranked_top=light(result.get("reranked_candidates")),
                )
            except Exception as error:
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
            log("query", n=i, of=len(queries), query_id=qid, status=row["run_status"], latency_s=round(row["latency_s"], 2))
            if i <= 3 and STATE["failed"] >= 3:
                raise RuntimeError("3 câu đầu đều RUN_FAILURE; dừng sớm")
    rows = [json.loads(line) for line in results.open() if line.strip()]
    keys = [r["query_id"] for r in rows]
    if len(keys) != len(queries) or set(keys) != {q["query_id"] for q in queries}:
        raise ValueError("Thiếu hoặc trùng kết quả B0_ALIGNED")
    return len(queries)


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    stop = threading.Event()

    def heartbeat():
        while not stop.wait(60):
            log("heartbeat", **STATE)
            (OUT / "heartbeat.json").write_text(json.dumps(STATE))

    threading.Thread(target=heartbeat, daemon=True).start()
    try:
        os.environ.update(USE_TF="0", USE_FLAX="0", TOKENIZERS_PARALLELISM="false")
        STATE["phase"] = "VERIFY"
        verify_package()
        sys.path.insert(0, str(PROJECT / "runtime/code/src"))
        STATE["phase"] = "MODEL_CACHE"
        cache_models()
        import torch

        if not torch.cuda.is_available():
            raise RuntimeError("Cần GPU")
        log("env", torch=torch.__version__, gpu=torch.cuda.get_device_name(0))
        import transformers

        log("env_versions", run_stage=STAGE, transformers=transformers.__version__)
        if STAGE == "build":
            STATE["phase"] = "BUILD_INDEX"
            build_indexes()
            STATE["phase"] = "BUILD_FINISHED"
            log("build_finished", **STATE)
            return
        if not (INDEX / "dense/dense_manifest.json").is_file():
            raise RuntimeError("Chưa có index; chạy STAGE=build trước")
        STATE["phase"] = "EVAL"
        count = evaluate()
        STATE["phase"] = "FINISHED"
        (OUT / "completion_receipt.json").write_text(
            json.dumps(
                {
                    "status": "FINISHED",
                    "system": SYSTEM,
                    "queries": count,
                    "failed": STATE["failed"],
                    "package_manifest_sha256": PACKAGE_MANIFEST_SHA256,
                    "code_sha256": sha(__file__),
                    "runtime": {"torch": torch.__version__, "gpu": torch.cuda.get_device_name(0), "platform": PLATFORM},
                    "files": {p.name: sha(p) for p in OUT.iterdir() if p.is_file()},
                    "index_manifests": {
                        name: sha(INDEX / name)
                        for name in ("metadata/index_manifest.json", "sparse/sparse_manifest.json", "dense/dense_manifest.json")
                    },
                    "responsible_person": "Trần Phúc Toàn",
                },
                indent=2,
            )
        )
        log("finished", **STATE)
    except BaseException:
        (OUT / "failure_receipt.json").write_text(json.dumps({"status": "FAILED", **STATE, "traceback": traceback.format_exc()}, indent=2))
        raise
    finally:
        stop.set()


if __name__ == "__main__":
    main()
