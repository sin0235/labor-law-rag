"""Chạy đánh giá panel 143 câu @pub cho P1 (real_v5 step 390) trên corpus rebuild v51 tại Kaggle."""

from __future__ import annotations

import argparse
import ctypes
import gc
import hashlib
import importlib.metadata
import json
import os
import shutil
import subprocess
import sys
import tarfile
import threading
import time
import traceback
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

# Ngăn JAX/XLA chiếm trước VRAM GPU khi import bm25s/transformers.
os.environ["JAX_PLATFORMS"] = "cpu"
os.environ["XLA_PYTHON_CLIENT_PREALLOCATE"] = "false"
os.environ["XLA_PYTHON_CLIENT_ALLOCATOR"] = "platform"
os.environ["TF_FORCE_GPU_ALLOW_GROWTH"] = "true"
os.environ["USE_TF"] = "0"
os.environ["USE_FLAX"] = "0"
os.environ["TOKENIZERS_PARALLELISM"] = "false"
os.environ["HF_HUB_DISABLE_IMPLICIT_TOKEN"] = "1"

PRIMARY_MANIFEST_SHA256 = "6db5bd8e8ca7f629ef1fbb630ed944a5731d6a00af355bcf076c34485f21508a"
BUNDLE_MANIFEST_SHA256 = "2a3007ff17b5933b58c538db49af11c69f3d215120dcb8f8e2f63d63e1ad6d22"
BUNDLE_MANIFEST_NAME = "P1_REAL_V5_BUNDLE_MANIFEST.json"
SMOKE_QUERY_IDS = (
    "official-qa:48bb546c50d0cef3e4ef",
    "official-qa:4660ebf67f76101f7492",
    "official-qa:a3e02a0bc3f597407d6b",
)

EXPECTED_UNITS_SHA = "be6f634c7eb89dd0ee17c165e3fba859cd6a3e8186808d7cc97a6b2b289e39f2"
EXPECTED_META_SHA = "56c8198b5ff05d202bbfd9e5dba682f11b7134330b2033e2363e8930d16d49fa"
RERANKER_NAME = "BAAI/bge-reranker-v2-m3"
RERANKER_REV = "953dc6f6f85a1b2dbfca4c34a2796e7dde08d41e"
QWEN_NAME = "Qwen/Qwen3-8B-AWQ"
QWEN_REV = "4da05a8edb55c6046cce958586c33b61da07bb79"

ROOT = Path("/home/sin235/Projects/TLCN")
TEMP_ROOT = Path("/kaggle/temp")
WORK_DIR = TEMP_ROOT / "p1_work"
HF_CACHE = TEMP_ROOT / "hf"
BEST_EXTRACT_DIR = TEMP_ROOT / "best_checkpoint"
OUT_DIR = Path("/kaggle/working/out")

os.environ["HF_HOME"] = str(HF_CACHE)
os.environ["HF_HUB_CACHE"] = str(HF_CACHE / "hub")

TARGET_INDEX_DIR = ROOT / "artifacts/indexes/expand/rebuild_primary_2026-11-14/P1/c1"
UNITS_PATH = (
    ROOT
    / "data/processed/expand/2026-09-04/rebuild_primary_2026-11-14_v51/logical_units/logical_retrieval_units.jsonl"
)
CATALOG_PATH = (
    ROOT / "data/processed/expand/2026-09-04/rebuild_primary_2026-11-14_v51/catalog/expanded.json"
)
BASELINE_META_PATH = (
    ROOT / "artifacts/indexes/expand/rebuild_2026-11-14_c1_v51layer/c1/metadata/metadata.jsonl"
)
GRAPH_DIR = ROOT / "artifacts/indexes/expand/rebuild_2026-11-14/graph_v51layer"
GRAPH_CFG_PATH = ROOT / "configs/retrieval/c1_full.json"
PANEL_CFG_PATH = ROOT / "configs/evaluation/panel_unified_143_rebuild_2026-11-14.json"
RECORDS_PATH = (
    ROOT / "data/processed/expand/evaluation/official_qa_source_2026-11-01_v1/records.jsonl"
)
PUBLICATION_PATH = ROOT / "artifacts/runs/expand/eval_p1_real_v5_2026-11-15/model_publication.json"

DENSE_SCORES_PATH = WORK_DIR / "dense_scores.npy"
DENSE_TOP_PATH = WORK_DIR / "dense_top.json"
RERANK_TASKS_PATH = WORK_DIR / "rerank_tasks.jsonl"
PREPARE_META_PATH = WORK_DIR / "prepare_meta.json"
RERANK_SCORES_PATH = WORK_DIR / "rerank_scores.jsonl"

SETUP_RECEIPT_PATH = OUT_DIR / "setup_and_cache_receipt.json"
INDEX_RECEIPT_PATH = OUT_DIR / "P1_index_receipt.json"
SMOKE_RECEIPT_PATH = OUT_DIR / "smoke_receipt.json"
DENSE_RECEIPT_PATH = OUT_DIR / "dense_receipt.json"
PREPARE_RECEIPT_PATH = OUT_DIR / "prepare_receipt.json"
RERANK_RECEIPT_PATH = OUT_DIR / "rerank_receipt.json"
COMPLETION_RECEIPT_PATH = OUT_DIR / "completion_receipt.json"

BULKY_RESULT_KEYS = {
    "eligibility",
    "applicability",
    "evidence_packet",
    "channels",
    "fused_candidates",
    "reranked_candidates",
}

STARTED = time.monotonic()

try:
    _LIBC = ctypes.CDLL("libc.so.6")
except OSError:
    _LIBC = None


def _malloc_trim() -> None:
    trim = getattr(_LIBC, "malloc_trim", None) if _LIBC is not None else None
    if trim is not None:
        trim(0)


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    with path.open("r", encoding="utf-8") as handle:
        return [json.loads(line) for line in handle if line.strip()]


def _write_json_atomic(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.tmp.{os.getpid()}")
    tmp.write_text(
        json.dumps(payload, indent=2, ensure_ascii=False, default=str) + "\n", encoding="utf-8"
    )
    os.replace(tmp, path)


def _log_event(stage: str, **fields: Any) -> None:
    event = {
        "stage": stage,
        "elapsed_s": round(time.monotonic() - STARTED, 1),
        "timestamp_utc": datetime.now(UTC).isoformat(),
        **fields,
    }
    print(json.dumps(event, ensure_ascii=False, default=str), flush=True)
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    with (OUT_DIR / "progress.jsonl").open("a", encoding="utf-8") as sink:
        sink.write(json.dumps(event, ensure_ascii=False, default=str) + "\n")


def _write_heartbeat(payload: dict[str, Any]) -> None:
    _write_json_atomic(OUT_DIR / "heartbeat.json", payload)


def _mem_mb(torch_mod=None) -> dict[str, float]:
    rss_kb = hwm_kb = 0
    for line in Path("/proc/self/status").read_text("utf-8").splitlines():
        if line.startswith("VmRSS:"):
            rss_kb = int(line.split()[1])
        elif line.startswith("VmHWM:"):
            hwm_kb = int(line.split()[1])
    cuda_peak_mb = 0.0
    if torch_mod is not None and torch_mod.cuda.is_available():
        cuda_peak_mb = round(torch_mod.cuda.max_memory_allocated() / (1024**2), 2)
    return {
        "vm_rss_mb": round(rss_kb / 1024, 2),
        "vm_hwm_mb": round(hwm_kb / 1024, 2),
        "cuda_peak_mb": cuda_peak_mb,
    }


def _safe_extract(archive: Path, dest: Path, *, mode: str) -> None:
    dest_resolved = dest.resolve()
    dest_resolved.mkdir(parents=True, exist_ok=True)
    with tarfile.open(archive, mode) as tf:
        members = tf.getmembers()
        for member in members:
            if not member.isfile() and not member.isdir():
                raise RuntimeError(
                    f"Không cho phép loại thành viên tar {member.type!r}: {member.name}"
                )
            target = (dest_resolved / member.name).resolve()
            if not (target == dest_resolved or str(target).startswith(str(dest_resolved) + "/")):
                raise RuntimeError(f"Đường dẫn tar không hợp lệ: {member.name}")
        tf.extractall(dest_resolved, members=members, filter="data")


def _verify_map_sha(base: Path, expected: dict[str, str | dict], label: str) -> None:
    missing, mismatched = [], []
    for rel, spec in sorted(expected.items()):
        want = spec["sha256"] if isinstance(spec, dict) else spec
        path = base / rel
        if not path.is_file():
            missing.append(rel)
            continue
        got = _sha256(path)
        if got != want:
            mismatched.append({"path": rel, "want": want, "got": got})
    if missing or mismatched:
        raise RuntimeError(
            f"Kiểm checksum {label} thất bại: missing={len(missing)} {missing[:5]}, "
            f"mismatched={len(mismatched)} {mismatched[:3]}"
        )


def _find_locked_file(filename: str, want_sha256: str) -> Path:
    seen: dict[Path, Path] = {}
    for cand in Path("/kaggle/input").rglob(filename):
        if _sha256(cand) == want_sha256:
            seen.setdefault(cand.resolve(), cand)
    candidates = list(seen.values())
    if len(candidates) != 1:
        raise RuntimeError(
            f"Cần đúng 1 tệp {filename} khớp SHA256 {want_sha256[:12]}, thấy {len(candidates)}"
        )
    return candidates[0]


def _verify_bundle_dir() -> tuple[Path, dict[str, Any]]:
    manifest_path = _find_locked_file(BUNDLE_MANIFEST_NAME, BUNDLE_MANIFEST_SHA256)
    bundle_dir = manifest_path.parent
    bundle_manifest = json.loads(manifest_path.read_text("utf-8"))
    _verify_map_sha(bundle_dir, bundle_manifest["files"], "real_v5 bundle")
    return bundle_dir, bundle_manifest


def _install_dependencies() -> dict[str, str | None]:
    pkgs = [
        "numpy==2.0.2",
        "bm25s==0.3.11",
        "sentence-transformers==5.7.0",
        "transformers==4.51.3",
        "huggingface-hub==0.30.2",
    ]
    subprocess.run([sys.executable, "-m", "pip", "install", "-q", *pkgs], check=True)
    out: dict[str, str | None] = {}
    for name in (
        "torch",
        "numpy",
        "bm25s",
        "sentence-transformers",
        "transformers",
        "huggingface-hub",
        "safetensors",
        "tokenizers",
    ):
        try:
            out[name] = importlib.metadata.version(name)
        except importlib.metadata.PackageNotFoundError:
            out[name] = None
    return out


def _offline_smoke_check(model_pub: dict[str, Any]) -> dict[str, Any]:
    code = f"""
import json, math, os, sys
os.environ["JAX_PLATFORMS"] = "cpu"
os.environ["XLA_PYTHON_CLIENT_PREALLOCATE"] = "false"
os.environ["HF_HUB_DISABLE_IMPLICIT_TOKEN"] = "1"
os.environ["HF_HOME"] = {str(HF_CACHE)!r}
os.environ["HF_HUB_CACHE"] = {str(HF_CACHE / "hub")!r}
os.environ["HF_HUB_OFFLINE"] = "1"
os.environ["TRANSFORMERS_OFFLINE"] = "1"
sys.path.insert(0, {str(ROOT / "src")!r})
import torch
from sentence_transformers import SentenceTransformer
from labor_law_rag.retrieval.reranker import B0Reranker
from labor_law_rag.retrieval.b0_pipeline import _load_context_tokenizer

assert torch.cuda.is_available(), "CUDA không khả dụng"
st = SentenceTransformer({model_pub["model"]["name"]!r}, revision={model_pub["model"]["revision"]!r})
emb = st.encode(["thời giờ làm việc bình thường"], normalize_embeddings=True)
assert emb.shape[1] == 1024 and all(math.isfinite(float(x)) for x in emb[0][:10])
max_seq = getattr(st, "max_seq_length", None)
del st
torch.cuda.empty_cache()

rr = B0Reranker(max_length=1024, batch_size=4)
ranked = rr.rerank("nghỉ phép năm", [{{"unit_id": "u1", "source_entity_id": "s1", "text": "Điều 113 Bộ luật Lao động quy định nghỉ hằng năm"}}])
assert len(ranked) == 1 and math.isfinite(float(ranked[0]["reranker_score"]))
rr_info = dict(rr.model_info)
del rr
torch.cuda.empty_cache()

tok = _load_context_tokenizer()
assert len(tok.encode("Bộ luật Lao động 2019")) > 0

print(json.dumps({{
    "cuda_device": torch.cuda.get_device_name(0),
    "cuda_count": torch.cuda.device_count(),
    "vram_total_gib": round(torch.cuda.get_device_properties(0).total_memory / (1024**3), 3),
    "p1_max_seq_length": max_seq,
    "reranker_info": rr_info,
    "qwen_tokenizer_cls": type(tok).__name__,
    "offline_verified": True,
}}))
"""
    proc = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=False)
    if proc.returncode != 0:
        raise RuntimeError(
            f"offline_smoke_check thất bại (rc={proc.returncode}):\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
        )
    return json.loads(proc.stdout.strip().splitlines()[-1])


# ---------- STAGE 0: SETUP & CACHE ----------


def run_setup_stage() -> None:
    _write_heartbeat(
        {"stage": "setup", "done": 0, "total": 1, "timestamp_utc": datetime.now(UTC).isoformat()}
    )
    primary_manifest_path = _find_locked_file("PRIMARY_MANIFEST.json", PRIMARY_MANIFEST_SHA256)
    primary_dir = primary_manifest_path.parent
    primary_manifest = json.loads(primary_manifest_path.read_text("utf-8"))
    bundle_dir, _ = _verify_bundle_dir()

    pkg_bin = primary_dir / "primary_release.tar.gz.bin"
    pkg_spec = primary_manifest["files"]["primary_release.tar.gz.bin"]
    if _sha256(pkg_bin) != pkg_spec["sha256"]:
        raise RuntimeError("SHA256 primary_release.tar.gz.bin không khớp PRIMARY_MANIFEST")

    overlay_manifest = json.loads((bundle_dir / "overlay_manifest.json").read_text("utf-8"))
    overlay_bin = bundle_dir / "overlay.tar.gz.bin"
    if _sha256(overlay_bin) != overlay_manifest["archive"]["sha256"]:
        raise RuntimeError("SHA256 overlay.tar.gz.bin không khớp overlay_manifest")

    marker = TEMP_ROOT / ".tlcn_v51_overlay_ready"
    marker_val = f"{pkg_spec['sha256']}:{overlay_manifest['archive']['sha256']}"
    reused_unpack = False
    if marker.is_file() and marker.read_text("utf-8").strip() == marker_val:
        _verify_map_sha(ROOT, overlay_manifest["files"], "overlay (cached)")
        reused_unpack = True
    else:
        if ROOT.exists():
            shutil.rmtree(ROOT)
        _safe_extract(pkg_bin, ROOT, mode="r:gz")
        _verify_map_sha(ROOT, primary_manifest["extracted_sha256"], "primary_release")
        _safe_extract(overlay_bin, ROOT, mode="r:gz")
        _verify_map_sha(ROOT, overlay_manifest["files"], "overlay")
        c1_cfg = json.loads((ROOT / "configs/retrieval/c1_full.json").read_text("utf-8"))
        if c1_cfg.get("max_physical_steps") != 16:
            raise RuntimeError(f"c1_full.json lệch max_physical_steps: {c1_cfg}")
        c1_src = (ROOT / "src/labor_law_rag/retrieval/c1_pipeline.py").read_text("utf-8")
        if "_PRE_RERANK_BUDGET = 200" not in c1_src:
            raise RuntimeError("c1_pipeline.py chưa dùng _PRE_RERANK_BUDGET = 200")
        TEMP_ROOT.mkdir(parents=True, exist_ok=True)
        marker.write_text(marker_val + "\n", encoding="utf-8")

    pkg_versions = _install_dependencies()

    model_pub = json.loads(PUBLICATION_PATH.read_text("utf-8"))
    if model_pub.get("status") != "VERIFIED" or not model_pub.get("private"):
        raise RuntimeError(f"model_publication không hợp lệ: {model_pub.get('status')}")

    if BEST_EXTRACT_DIR.exists():
        shutil.rmtree(BEST_EXTRACT_DIR)
    _safe_extract(bundle_dir / "best_checkpoint.tar.bin", BEST_EXTRACT_DIR, mode="r:")
    _verify_map_sha(BEST_EXTRACT_DIR, model_pub["files"], "real_v5 step 390 checkpoint")

    # Symlink checkpoint private từ dataset đã xác minh vào HF cache offline (không tải qua mạng).
    HF_CACHE.mkdir(parents=True, exist_ok=True)
    hub_dir = HF_CACHE / "hub"
    p1_name = model_pub["model"]["name"]
    p1_rev = model_pub["model"]["revision"]
    model_root = hub_dir / ("models--" + p1_name.replace("/", "--"))
    snap_dir = model_root / "snapshots" / p1_rev
    if snap_dir.exists():
        shutil.rmtree(snap_dir)
    for rel in model_pub["files"]:
        dest = snap_dir / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.symlink_to(BEST_EXTRACT_DIR / rel)
    (model_root / "refs").mkdir(parents=True, exist_ok=True)
    (model_root / "refs/main").write_text(p1_rev, encoding="utf-8")

    from huggingface_hub import snapshot_download

    os.environ.pop("HF_HUB_OFFLINE", None)
    os.environ.pop("TRANSFORMERS_OFFLINE", None)
    rerank_snap = snapshot_download(
        repo_id=RERANKER_NAME,
        revision=RERANKER_REV,
        cache_dir=str(hub_dir),
        ignore_patterns=["*.h5", "*.ot", "*.msgpack", "flax_model*", "tf_model*", "rust_model*"],
    )
    qwen_snap = snapshot_download(
        repo_id=QWEN_NAME,
        revision=QWEN_REV,
        cache_dir=str(hub_dir),
        allow_patterns=["*.json", "merges.txt", "vocab.json", "tokenizer.model"],
    )

    os.environ["HF_HUB_OFFLINE"] = "1"
    os.environ["TRANSFORMERS_OFFLINE"] = "1"
    offline_info = _offline_smoke_check(model_pub)

    receipt = {
        "schema_version": 1,
        "status": "READY",
        "reused_unpack": reused_unpack,
        "primary_files": len(primary_manifest["extracted_sha256"]),
        "overlay_files": len(overlay_manifest["files"]),
        "packages": pkg_versions,
        "model": model_pub["model"],
        "snapshots": {
            "p1_snapshot": str(snap_dir),
            "reranker_snapshot": str(rerank_snap),
            "qwen_snapshot": str(qwen_snap),
        },
        "offline_check": offline_info,
        "responsible_person": "Trần Phúc Toàn",
    }
    _write_json_atomic(SETUP_RECEIPT_PATH, receipt)
    _log_event("setup_done", offline_verified=True, cuda=offline_info["cuda_device"])


# ---------- STAGE 0.5: VERIFY PREBUILT P1 INDEX ----------


def _verify_built_index(model_spec: dict[str, str]) -> dict[str, Any]:
    import numpy as np

    prov_manifest = json.loads((TARGET_INDEX_DIR / "provision_manifest.json").read_text("utf-8"))
    for chan_spec in prov_manifest["channels"].values():
        chan_dir = TARGET_INDEX_DIR / chan_spec["path"]
        if _sha256(chan_dir / chan_spec["manifest"]) != chan_spec["manifest_sha256"]:
            raise RuntimeError(f"Sai checksum manifest kênh {chan_spec['path']}")
        _verify_map_sha(chan_dir, chan_spec["output_sha256"], f"index/{chan_spec['path']}")

    meta_sha = _sha256(TARGET_INDEX_DIR / "metadata/metadata.jsonl")
    base_meta_sha = _sha256(BASELINE_META_PATH)
    if meta_sha != EXPECTED_META_SHA or meta_sha != base_meta_sha:
        raise RuntimeError(
            f"Lệch metadata SHA256: got={meta_sha}, want={EXPECTED_META_SHA}, base={base_meta_sha}"
        )

    dense_manifest = json.loads((TARGET_INDEX_DIR / "dense/dense_manifest.json").read_text("utf-8"))
    if dense_manifest.get("status") != "SUCCEEDED":
        raise RuntimeError(f"dense_manifest status={dense_manifest.get('status')}")
    if dense_manifest.get("model") != model_spec:
        raise RuntimeError(
            f"dense_manifest model lệch: {dense_manifest.get('model')} != {model_spec}"
        )
    if (dense_manifest.get("counts") or {}).get("documents") != 26234:
        raise RuntimeError(f"Sai số documents: {dense_manifest.get('counts')}")
    if (prov_manifest.get("counts") or {}).get("units") != 26234:
        raise RuntimeError(f"Sai số units: {prov_manifest.get('counts')}")
    enc = dense_manifest.get("encoding") or {}
    if enc.get("max_seq_length") != 8192 or not enc.get("normalize_embeddings"):
        raise RuntimeError(f"Encoding dense bất thường: {enc}")

    emb_path = TARGET_INDEX_DIR / "dense/embeddings.npy"
    emb = np.load(emb_path, mmap_mode="r")
    if emb.ndim != 2 or emb.shape[0] < 26234 or emb.shape[1] != 1024:
        raise RuntimeError(f"Shape embeddings bất thường: {emb.shape}")
    if not bool(np.isfinite(emb).all()):
        raise RuntimeError("embeddings.npy chứa NaN hoặc Inf")

    return {
        "metadata_sha256": meta_sha,
        "dense_manifest": dense_manifest,
        "provision_manifest": prov_manifest,
        "embeddings_shape": list(emb.shape),
        "embeddings_sha256": _sha256(emb_path),
    }


def run_build_index_stage() -> None:
    """Dựng hoặc xác minh index C1 offline trên GPU Kaggle cho P1 real_v5 step 390."""
    os.environ["HF_HUB_OFFLINE"] = "1"
    os.environ["TRANSFORMERS_OFFLINE"] = "1"
    pub = json.loads(PUBLICATION_PATH.read_text("utf-8"))
    model_spec = {"name": pub["model"]["name"], "revision": pub["model"]["revision"]}
    units_sha = _sha256(UNITS_PATH)
    if units_sha != EXPECTED_UNITS_SHA:
        raise RuntimeError(f"Units SHA256 lệch: {units_sha} != {EXPECTED_UNITS_SHA}")

    started = time.monotonic()
    bundle_dir, _ = _verify_bundle_dir()
    prebuilt_archive = bundle_dir / "P1_index_c1.tar.gz.bin"
    if TARGET_INDEX_DIR.exists():
        shutil.rmtree(TARGET_INDEX_DIR)

    if prebuilt_archive.is_file():
        _safe_extract(prebuilt_archive, TARGET_INDEX_DIR, mode="r:gz")
        reused_bundle = True
    else:
        TARGET_INDEX_DIR.parent.mkdir(parents=True, exist_ok=True)
        if str(ROOT / "src") not in sys.path:
            sys.path.insert(0, str(ROOT / "src"))
        from labor_law_rag.indexing.provision import (
            complete_provision_indexes,
            prepare_provision_indexes,
        )

        reused_bundle = False
        hb_stop = threading.Event()

        def _hb_build() -> None:
            while not hb_stop.wait(45):
                _write_heartbeat(
                    {
                        "stage": "build_index",
                        "elapsed_s": round(time.monotonic() - started, 1),
                        "timestamp_utc": datetime.now(UTC).isoformat(),
                        **_mem_mb(),
                    }
                )

        threading.Thread(target=_hb_build, daemon=True).start()
        try:
            _log_event("build_index_prepare_start", units=UNITS_PATH.name)
            prepare_provision_indexes(
                UNITS_PATH,
                CATALOG_PATH,
                TARGET_INDEX_DIR,
                model_revision=model_spec["revision"],
                model_name=model_spec["name"],
            )
            _log_event("build_index_complete_start", model=model_spec["name"])
            complete_provision_indexes(
                UNITS_PATH,
                CATALOG_PATH,
                TARGET_INDEX_DIR,
                model_revision=model_spec["revision"],
                model_name=model_spec["name"],
            )
        finally:
            hb_stop.set()

    verified = _verify_built_index(model_spec)
    # Kiểm nạp thực sự bằng DenseRetriever (bao gồm tokenize/max_seq_length).
    if str(ROOT / "src") not in sys.path:
        sys.path.insert(0, str(ROOT / "src"))
    import torch

    from labor_law_rag.retrieval.dense import DenseRetriever

    dr = DenseRetriever(TARGET_INDEX_DIR / "dense", TARGET_INDEX_DIR / "metadata")
    if dr.model_name != model_spec["name"] or len(dr.metadata) != 26234:
        raise RuntimeError(f"DenseRetriever kiểm tra sai: {dr.model_name}, rows={len(dr.metadata)}")
    mem_info = _mem_mb(torch)
    del dr
    gc.collect()
    if torch.cuda.is_available():
        torch.cuda.empty_cache()

    receipt = {
        "schema_version": 1,
        "status": "SUCCEEDED",
        "system": "P1",
        "reused_from_verified_bundle": reused_bundle,
        "built_on_gpu": not reused_bundle,
        "elapsed_s": round(time.monotonic() - started, 3),
        "index_dir": str(TARGET_INDEX_DIR),
        "units_sha256": units_sha,
        "mem": mem_info,
        **verified,
        "responsible_person": "Trần Phúc Toàn",
    }
    _write_json_atomic(INDEX_RECEIPT_PATH, receipt)
    _log_event(
        "build_index_done",
        built_on_gpu=not reused_bundle,
        embeddings_shape=verified["embeddings_shape"],
        meta_sha=verified["metadata_sha256"][:12],
    )


def run_smoke_stage() -> None:
    """Kiểm chứng end-to-end 3 câu SMOKE với C1Pipeline đầy đủ (dense + graph + reranker + evidence)."""
    os.environ["HF_HUB_OFFLINE"] = "1"
    os.environ["TRANSFORMERS_OFFLINE"] = "1"
    if str(ROOT / "src") not in sys.path:
        sys.path.insert(0, str(ROOT / "src"))
    import torch

    setup_rec = json.loads(SETUP_RECEIPT_PATH.read_text("utf-8"))
    index_rec = json.loads(INDEX_RECEIPT_PATH.read_text("utf-8"))
    if setup_rec.get("status") != "READY" or index_rec.get("status") != "SUCCEEDED":
        raise RuntimeError("setup hoặc build_index chưa sẵn sàng trước smoke")

    pub, model_spec, queries, rec_by_id = _load_inputs()
    as_of_by_qid = {q["query_id"]: q["legal_as_of"] for q in queries}
    for qid in SMOKE_QUERY_IDS:
        if qid not in as_of_by_qid or qid not in rec_by_id:
            raise RuntimeError(f"Thiếu câu SMOKE {qid} trong panel hoặc records")

    started = time.monotonic()
    engine, graph_stats = _load_c1_no_models(model_spec)
    smoke_rows: list[dict[str, Any]] = []
    for idx, qid in enumerate(SMOKE_QUERY_IDS, 1):
        day = as_of_by_qid[qid]
        t0 = time.monotonic()
        res = engine.retrieve(rec_by_id[qid], mode="full", legal_as_of=day)
        fused = res.get("fused_candidates") or []
        reranked = res.get("reranked_candidates") or []
        ev = (res.get("generator_context") or {}).get("evidence") or []
        dense_meta = (res.get("models") or {}).get("dense") or {}
        if res.get("status") != "RETRIEVAL_COMPLETE" or not fused or not reranked or not ev:
            raise RuntimeError(
                f"SMOKE thất bại tại {qid}: status={res.get('status')}, "
                f"fused={len(fused)}, reranked={len(reranked)}, evidence={len(ev)}"
            )
        if dense_meta.get("name") != model_spec["name"] or dense_meta.get("revision") != model_spec["revision"]:
            raise RuntimeError(f"SMOKE sai model dense: {dense_meta} != {model_spec}")
        row = {
            "query_id": qid,
            "legal_as_of": day,
            "status": res["status"],
            "fused": len(fused),
            "reranked": len(reranked),
            "evidence_count": len(ev),
            "elapsed_s": round(time.monotonic() - t0, 3),
        }
        smoke_rows.append(row)
        _write_heartbeat({"stage": "smoke", "done": idx, "total": len(SMOKE_QUERY_IDS), **row})
        _log_event("smoke_query", done=idx, total=len(SMOKE_QUERY_IDS), **row)

    peak_mem = _mem_mb(torch)
    del engine
    gc.collect()
    if torch.cuda.is_available():
        torch.cuda.empty_cache()

    receipt = {
        "schema_version": 1,
        "status": "PASSED",
        "package_manifest_sha256": PRIMARY_MANIFEST_SHA256,
        "model": pub["model"],
        "step": pub["step"],
        "graph_stats": graph_stats,
        "queries": smoke_rows,
        "elapsed_s": round(time.monotonic() - started, 3),
        "peak_mem": peak_mem,
        "responsible_person": "Trần Phúc Toàn",
    }
    _write_json_atomic(SMOKE_RECEIPT_PATH, receipt)
    _log_event("smoke_done", queries=len(smoke_rows), has_version=graph_stats["has_version_edges"])


# ---------- HELPERS PIPELINE 4 GIAI ĐOẠN ----------


def _load_inputs() -> tuple[dict[str, Any], dict[str, str], list[dict[str, Any]], dict[str, str]]:
    pub = json.loads(PUBLICATION_PATH.read_text("utf-8"))
    model_spec = {"name": pub["model"]["name"], "revision": pub["model"]["revision"]}
    panel_cfg = json.loads(PANEL_CFG_PATH.read_text("utf-8"))
    queries = panel_cfg["queries"]
    if len(queries) != 143:
        raise RuntimeError(f"Panel phải có 143 câu, hiện có {len(queries)}")
    rec_by_id = {r["query_id"]: r["question"] for r in _read_jsonl(RECORDS_PATH)}
    return pub, model_spec, queries, rec_by_id


class _CapturedWindows(Exception):
    """Dừng C1Pipeline ngay trước reranker để thu danh sách windows cần chấm."""

    def __init__(self, windows: list[dict[str, Any]]):
        super().__init__("captured")
        self.windows = windows


class _PrecomputedDenseRetriever:
    """Phát lại điểm dense từ Stage 1 (bit-exact)."""

    def __init__(self, matrix, qid_to_row: dict[str, int], metadata: list[dict[str, Any]]):
        self._matrix = matrix
        self._qid_to_row = qid_to_row
        self.metadata = metadata
        self._current_idx: int | None = None

    def set_query(self, qid: str) -> None:
        self._current_idx = self._qid_to_row[qid]

    def retrieve(
        self, query: str, *, eligible_row_ids: set[int] | None = None, limit: int = 100
    ) -> list[dict[str, Any]]:
        import numpy as np

        from labor_law_rag.retrieval._ranking import (
            eligible_rows,
            rank_channel_hits,
            validate_limit,
        )
        from labor_law_rag.retrieval.dense import DenseRetrievalError

        validate_limit(limit, DenseRetrievalError)
        allowed = eligible_rows(eligible_row_ids, len(self.metadata), DenseRetrievalError)
        if not allowed or not isinstance(query, str) or not query.strip():
            return []
        if self._current_idx is None:
            raise RuntimeError("Chưa gọi set_query cho _PrecomputedDenseRetriever")
        vec = self._matrix[self._current_idx]
        scores: dict[int, float] = {}
        for rid in allowed:
            val = float(vec[rid])
            if np.isfinite(val):
                scores[int(rid)] = val
        return rank_channel_hits("dense", scores, self.metadata, limit)


class _CapturingReranker:
    """Thu question + windows ngay trước B0Reranker."""

    def __init__(self):
        from labor_law_rag.retrieval.c1_pipeline import _RERANKER_NAME, _RERANKER_REVISION

        self.model_info = {
            "name": _RERANKER_NAME,
            "revision": _RERANKER_REVISION,
            "max_length": 1024,
            "batch_size": 4,
            "device": "cuda",
        }

    def rerank(
        self, question: str, windows: list[dict[str, Any]], *, source_budget: int = 200
    ) -> list[dict[str, Any]]:
        raise _CapturedWindows(windows)


class _PrecomputedReranker:
    """Phát lại điểm B0Reranker thật đã chấm ở Stage 3 và kiểm parity windows."""

    def __init__(
        self,
        model_info: dict[str, Any],
        tasks_by_qid: dict[str, dict[str, Any]],
        scores_by_qid: dict[str, dict[str, float]],
    ):
        self.model_info = dict(model_info)
        self._tasks_by_qid = tasks_by_qid
        self._scores_by_qid = scores_by_qid
        self._current_qid: str | None = None

    def set_query(self, qid: str) -> None:
        self._current_qid = qid

    def rerank(
        self, question: str, windows: list[dict[str, Any]], *, source_budget: int = 200
    ) -> list[dict[str, Any]]:
        if self._current_qid is None or self._current_qid not in self._tasks_by_qid:
            raise RuntimeError(
                f"Parity lỗi: gọi reranker ở query {self._current_qid} không có trong rerank_tasks"
            )
        task = self._tasks_by_qid[self._current_qid]
        if question != task["question"]:
            raise RuntimeError(f"Parity question lệch tại {self._current_qid}")
        if [w["unit_id"] for w in windows] != [w["unit_id"] for w in task["windows"]]:
            raise RuntimeError(f"Parity windows lệch tại {self._current_qid}")
        scores = self._scores_by_qid[self._current_qid]
        ranked = [{**row, "reranker_score": float(scores[row["unit_id"]])} for row in windows]
        return sorted(
            ranked,
            key=lambda row: (-row["reranker_score"], row["source_entity_id"], row["unit_id"]),
        )


def _load_c1_no_models(model_spec: dict[str, str]):
    from labor_law_rag.retrieval.c1_pipeline import C1Pipeline

    graph_cfg = json.loads(GRAPH_CFG_PATH.read_text("utf-8"))
    if graph_cfg.get("max_physical_steps") != 16:
        raise RuntimeError(f"max_physical_steps không khớp 16: {graph_cfg}")
    engine = C1Pipeline(
        TARGET_INDEX_DIR,
        graph_dir=GRAPH_DIR,
        graph_config=graph_cfg,
        context_token_budget=4096,
        dense_enabled=True,
        dense_model=model_spec,
    )
    graph = engine._load_content_graph()
    node_cnt = len(graph.nodes)
    edge_cnt = len(graph.edges)
    has_ver_cnt = sum(1 for e in graph.edges.values() if e.get("edge_type") == "HAS_VERSION")
    if node_cnt != 54704 or edge_cnt != 116563 or has_ver_cnt != 25741:
        raise RuntimeError(
            f"Thống kê graph lệch v51: nodes={node_cnt}, edges={edge_cnt}, HAS_VERSION={has_ver_cnt}"
        )
    return engine, {"nodes": node_cnt, "edges": edge_cnt, "has_version_edges": has_ver_cnt}


# ---------- STAGE 1: DENSE PRECOMPUTE ----------


def run_dense_stage() -> None:
    os.environ["HF_HUB_OFFLINE"] = "1"
    os.environ["TRANSFORMERS_OFFLINE"] = "1"
    import numpy as np
    import torch

    from labor_law_rag.retrieval.dense import DenseRetriever

    _, model_spec, queries, rec_by_id = _load_inputs()
    WORK_DIR.mkdir(parents=True, exist_ok=True)
    started = time.monotonic()
    dense = DenseRetriever(TARGET_INDEX_DIR / "dense", TARGET_INDEX_DIR / "metadata")
    if dense.model_name != model_spec["name"]:
        raise RuntimeError(f"Dense model lệch: {dense.model_name} != {model_spec['name']}")
    n_rows = len(dense.metadata)
    meta_by_row = {int(r["row_id"]): r for r in dense.metadata}
    matrix = np.empty((len(queries), n_rows), dtype=np.float32)
    dense_top_map: dict[str, dict[str, Any]] = {}

    for idx, qspec in enumerate(queries):
        qid = qspec["query_id"]
        t0 = time.monotonic()
        scores = dense.score_rows(rec_by_id[qid])
        if len(scores) != n_rows:
            raise RuntimeError(f"Thiếu score dense ở {qid}: got={len(scores)}, want={n_rows}")
        vec = np.asarray([scores[rid] for rid in range(n_rows)], dtype=np.float32)
        if not bool(np.isfinite(vec).all()):
            raise RuntimeError(f"Dense score không hữu hạn ở {qid}")
        matrix[idx] = vec
        ranked = sorted(scores.items(), key=lambda kv: (-float(kv[1]), int(kv[0])))[:100]
        dense_top_map[qid] = {
            "dense_top": [
                {
                    "row_id": int(rid),
                    "unit_id": meta_by_row[int(rid)]["unit_id"],
                    "source_entity_id": meta_by_row[int(rid)]["source_entity_id"],
                    "score": float(sc),
                    "rank": rnk,
                }
                for rnk, (rid, sc) in enumerate(ranked, 1)
            ],
            "dense_s": round(time.monotonic() - t0, 4),
        }

    tmp_npy = DENSE_SCORES_PATH.with_name(f".{DENSE_SCORES_PATH.name}.tmp")
    with tmp_npy.open("wb") as handle:
        np.save(handle, matrix, allow_pickle=False)
    os.replace(tmp_npy, DENSE_SCORES_PATH)
    _write_json_atomic(DENSE_TOP_PATH, dense_top_map)

    receipt = {
        "schema_version": 1,
        "status": "SUCCEEDED",
        "model": model_spec,
        "shape": list(matrix.shape),
        "scores_sha256": _sha256(DENSE_SCORES_PATH),
        "dense_top_sha256": _sha256(DENSE_TOP_PATH),
        "elapsed_s": round(time.monotonic() - started, 3),
        "mem": _mem_mb(torch),
    }
    _write_json_atomic(DENSE_RECEIPT_PATH, receipt)
    _log_event(
        "dense_done", shape=receipt["shape"], elapsed_s=receipt["elapsed_s"], mem=receipt["mem"]
    )


# ---------- STAGE 2: PREPARE RERANK TASKS (CPU) ----------


def run_prepare_stage() -> None:
    os.environ["HF_HUB_OFFLINE"] = "1"
    os.environ["TRANSFORMERS_OFFLINE"] = "1"
    import numpy as np

    _, model_spec, queries, rec_by_id = _load_inputs()
    dense_rec = json.loads(DENSE_RECEIPT_PATH.read_text("utf-8"))
    if (
        dense_rec.get("status") != "SUCCEEDED"
        or _sha256(DENSE_SCORES_PATH) != dense_rec["scores_sha256"]
    ):
        raise RuntimeError("Thiếu hoặc lệch checksum dense_scores.npy")

    started = time.monotonic()
    matrix = np.load(DENSE_SCORES_PATH, mmap_mode="r")
    qid_to_row = {q["query_id"]: i for i, q in enumerate(queries)}
    engine, graph_stats = _load_c1_no_models(model_spec)
    metadata_rows = _read_jsonl(TARGET_INDEX_DIR / "metadata/metadata.jsonl")
    engine.dense = _PrecomputedDenseRetriever(matrix, qid_to_row, metadata_rows)
    engine.reranker = _CapturingReranker()

    meta_map: dict[str, dict[str, Any]] = {}
    tmp_tasks = RERANK_TASKS_PATH.with_name(f".{RERANK_TASKS_PATH.name}.tmp")
    with tmp_tasks.open("w", encoding="utf-8") as sink:
        for idx, qspec in enumerate(queries, 1):
            qid = qspec["query_id"]
            day = qspec["legal_as_of"]
            t0 = time.monotonic()
            engine.dense.set_query(qid)
            try:
                engine.retrieve(rec_by_id[qid], mode="full", legal_as_of=day)
                meta_map[qid] = {"needs_rerank": False, "prep_s": round(time.monotonic() - t0, 3)}
            except _CapturedWindows as cap:
                task = {
                    "query_id": qid,
                    "legal_as_of": day,
                    "question": rec_by_id[qid],
                    "windows": cap.windows,
                }
                sink.write(json.dumps(task, ensure_ascii=False) + "\n")
                sink.flush()
                meta_map[qid] = {
                    "needs_rerank": True,
                    "window_count": len(cap.windows),
                    "prep_s": round(time.monotonic() - t0, 3),
                }
            except Exception as exc:  # noqa: BLE001 — ghi nhận lỗi từng câu thay vì làm sập cả lô 143 câu
                meta_map[qid] = {
                    "needs_rerank": False,
                    "prep_error": f"{type(exc).__name__}: {exc}",
                    "prep_s": round(time.monotonic() - t0, 3),
                }
            gc.collect()
            _malloc_trim()
            if idx == 1 or idx % 20 == 0 or idx == len(queries):
                mem = _mem_mb()
                _write_heartbeat(
                    {"stage": "prepare", "done": idx, "total": len(queries), "query_id": qid, **mem}
                )
                _log_event("prepare_progress", done=idx, total=len(queries), query_id=qid, **mem)

    os.replace(tmp_tasks, RERANK_TASKS_PATH)
    _write_json_atomic(PREPARE_META_PATH, meta_map)
    receipt = {
        "schema_version": 1,
        "status": "SUCCEEDED",
        "total_queries": len(queries),
        "rerank_task_count": sum(1 for v in meta_map.values() if v["needs_rerank"]),
        "early_or_error_count": sum(1 for v in meta_map.values() if not v["needs_rerank"]),
        "graph_stats": graph_stats,
        "dense_scores_sha256": dense_rec["scores_sha256"],
        "tasks_sha256": _sha256(RERANK_TASKS_PATH),
        "elapsed_s": round(time.monotonic() - started, 3),
        "peak_mem": _mem_mb(),
    }
    _write_json_atomic(PREPARE_RECEIPT_PATH, receipt)
    _log_event(
        "prepare_done", rerank_tasks=receipt["rerank_task_count"], elapsed_s=receipt["elapsed_s"]
    )


# ---------- STAGE 3: GPU RERANKER IN BOUNDED CHUNKS ----------


def _load_existing_rerank_scores() -> dict[str, dict[str, Any]]:
    if not RERANK_SCORES_PATH.is_file():
        return {}
    existing: dict[str, dict[str, Any]] = {}
    for line in RERANK_SCORES_PATH.read_text("utf-8").splitlines():
        text = line.strip()
        if not text:
            continue
        row = json.loads(text)
        qid = row["query_id"]
        if qid in existing:
            raise RuntimeError(f"Trùng rerank score tại {qid}")
        existing[qid] = row
    return existing


def run_rerank_stage(max_new: int) -> None:
    os.environ["HF_HUB_OFFLINE"] = "1"
    os.environ["TRANSFORMERS_OFFLINE"] = "1"
    import torch

    from labor_law_rag.retrieval.reranker import B0Reranker

    tasks = _read_jsonl(RERANK_TASKS_PATH)
    total = len(tasks)
    existing = _load_existing_rerank_scores()
    pending = [t for t in tasks if t["query_id"] not in existing]
    if not pending:
        if not RERANK_RECEIPT_PATH.is_file():
            model_info = next(iter(existing.values()))["model_info"]
            receipt = {
                "schema_version": 1,
                "status": "SUCCEEDED",
                "total_tasks": total,
                "reranker_model_info": model_info,
                "scores_sha256": _sha256(RERANK_SCORES_PATH),
            }
            _write_json_atomic(RERANK_RECEIPT_PATH, receipt)
        return

    batch = pending[:max_new] if max_new > 0 else pending
    reranker = B0Reranker(max_length=1024, batch_size=4)
    model_info = dict(reranker.model_info)

    with RERANK_SCORES_PATH.open("a", encoding="utf-8") as sink:
        for i, task in enumerate(batch, 1):
            qid = task["query_id"]
            t0 = time.monotonic()
            ranked = reranker.rerank(task["question"], task["windows"], source_budget=200)
            row = {
                "query_id": qid,
                "model_info": model_info,
                "rerank_s": round(time.monotonic() - t0, 3),
                "scores": {r["unit_id"]: float(r["reranker_score"]) for r in ranked},
            }
            sink.write(json.dumps(row, ensure_ascii=False) + "\n")
            sink.flush()
            os.fsync(sink.fileno())
            existing[qid] = row

            del ranked
            gc.collect()
            if torch.cuda.is_available():
                torch.cuda.empty_cache()
            _malloc_trim()

            mem = _mem_mb(torch)
            hb = {
                "stage": "rerank",
                "done": len(existing),
                "total": total,
                "query_id": qid,
                "rerank_s": row["rerank_s"],
                "timestamp_utc": datetime.now(UTC).isoformat(),
                **mem,
            }
            _write_heartbeat(hb)
            if i == 1 or i % 10 == 0 or len(existing) == total or i == len(batch):
                _log_event(
                    "rerank_progress",
                    done=len(existing),
                    total=total,
                    query_id=qid,
                    rerank_s=row["rerank_s"],
                    **mem,
                )

    if len(existing) == total:
        receipt = {
            "schema_version": 1,
            "status": "SUCCEEDED",
            "total_tasks": total,
            "reranker_model_info": model_info,
            "scores_sha256": _sha256(RERANK_SCORES_PATH),
            "peak_mem": _mem_mb(torch),
        }
        _write_json_atomic(RERANK_RECEIPT_PATH, receipt)
        _log_event("rerank_done", total=total)


# ---------- STAGE 4: FINALIZE FULL C1 RESULTS (CPU) ----------


def _compact_full(res: dict[str, Any]) -> dict[str, Any]:
    out = {k: v for k, v in res.items() if k not in BULKY_RESULT_KEYS}
    if "stages" in out and isinstance(out["stages"], list):
        out["stages"] = [st["stage"] if isinstance(st, dict) else st for st in out["stages"]]
    return out


def _light_candidates(
    cands: list[dict[str, Any]], *, score_key: str, limit: int | None
) -> list[dict[str, Any]]:
    selected = cands if limit is None else cands[:limit]
    return [
        {
            "unit_id": row["unit_id"],
            "source_entity_id": row["source_entity_id"],
            "row_id": row["row_id"],
            score_key: float(row[score_key]),
            "rank": int(row.get("rank", idx)),
        }
        for idx, row in enumerate(selected, 1)
    ]


def _write_sha256sums(files: list[Path]) -> None:
    lines = [f"{_sha256(p)}  {p.name}" for p in files if p.is_file()]
    (OUT_DIR / "SHA256SUMS").write_text("\n".join(lines) + "\n", encoding="utf-8")


def run_finalize_stage(*, skip_smoke: bool) -> None:
    os.environ["HF_HUB_OFFLINE"] = "1"
    os.environ["TRANSFORMERS_OFFLINE"] = "1"
    import numpy as np

    from labor_law_rag.evaluation.source_runtime import _retrieval_keys

    pub, model_spec, queries, rec_by_id = _load_inputs()
    dense_rec = json.loads(DENSE_RECEIPT_PATH.read_text("utf-8"))
    prep_rec = json.loads(PREPARE_RECEIPT_PATH.read_text("utf-8"))
    rerank_rec = json.loads(RERANK_RECEIPT_PATH.read_text("utf-8"))
    smoke_rec = (
        json.loads(SMOKE_RECEIPT_PATH.read_text("utf-8"))
        if SMOKE_RECEIPT_PATH.is_file()
        else None
    )
    if (
        dense_rec.get("status") != "SUCCEEDED"
        or prep_rec.get("status") != "SUCCEEDED"
        or rerank_rec.get("status") != "SUCCEEDED"
    ):
        raise RuntimeError("Thiếu receipt hợp lệ từ các stage trước")
    if not skip_smoke and (smoke_rec is None or smoke_rec.get("status") != "PASSED"):
        raise RuntimeError("Thiếu smoke_receipt PASSED trước finalize")

    matrix = np.load(DENSE_SCORES_PATH, mmap_mode="r")
    dense_top_map = json.loads(DENSE_TOP_PATH.read_text("utf-8"))
    prep_meta = json.loads(PREPARE_META_PATH.read_text("utf-8"))
    tasks_by_qid = {r["query_id"]: r for r in _read_jsonl(RERANK_TASKS_PATH)}
    scores_rows = _read_jsonl(RERANK_SCORES_PATH)
    scores_by_qid = {r["query_id"]: r["scores"] for r in scores_rows}
    rerank_time_by_qid = {r["query_id"]: float(r["rerank_s"]) for r in scores_rows}
    if set(tasks_by_qid) != set(scores_by_qid):
        raise RuntimeError("rerank_scores.jsonl thiếu hoặc thừa câu so với rerank_tasks.jsonl")

    qid_to_row = {q["query_id"]: i for i, q in enumerate(queries)}
    engine, graph_stats = _load_c1_no_models(model_spec)
    metadata_rows = _read_jsonl(TARGET_INDEX_DIR / "metadata/metadata.jsonl")
    engine.dense = _PrecomputedDenseRetriever(matrix, qid_to_row, metadata_rows)
    engine.reranker = _PrecomputedReranker(
        rerank_rec["reranker_model_info"], tasks_by_qid, scores_by_qid
    )

    results_path = OUT_DIR / "results.jsonl"
    if results_path.exists():
        results_path.unlink()

    completed_cnt = failure_cnt = 0
    total = len(queries)
    run_started = time.monotonic()

    with results_path.open("w", encoding="utf-8") as res_f:
        for idx, qspec in enumerate(queries, 1):
            qid = qspec["query_id"]
            day = qspec["legal_as_of"]
            t0 = time.monotonic()
            engine.dense.set_query(qid)
            engine.reranker.set_query(qid)
            try:
                res = engine.retrieve(rec_by_id[qid], mode="full", legal_as_of=day)
                fused = res.get("fused_candidates", [])
                reranked = res.get("reranked_candidates", [])
                retrieval = _retrieval_keys(
                    [
                        {"stage": "RRF", "candidates": fused},
                        {"stage": "RERANKER", "candidates": reranked},
                    ],
                    metadata_rows,
                )
                fin_s = time.monotonic() - t0
                total_lat = round(
                    dense_top_map[qid]["dense_s"]
                    + prep_meta[qid]["prep_s"]
                    + rerank_time_by_qid.get(qid, 0.0)
                    + fin_s,
                    3,
                )
                row = {
                    "panel": "UNIFIED_AT_PUBLICATION",
                    "system": "P1",
                    "query_id": qid,
                    "legal_as_of": day,
                    "run_status": "COMPLETED",
                    "result": _compact_full(res),
                    "retrieval": retrieval,
                    "fused_top": _light_candidates(fused, score_key="score", limit=100),
                    "reranked_top": _light_candidates(
                        reranked, score_key="reranker_score", limit=None
                    ),
                    "dense_top": dense_top_map[qid]["dense_top"],
                    "latency_s": total_lat,
                }
                completed_cnt += 1
                del res, fused, reranked
            except Exception as exc:  # noqa: BLE001 — giữ RUN_FAILURE theo quy ước bảng điểm thay vì bỏ sót câu
                failure_cnt += 1
                row = {
                    "panel": "UNIFIED_AT_PUBLICATION",
                    "system": "P1",
                    "query_id": qid,
                    "legal_as_of": day,
                    "run_status": "RUN_FAILURE",
                    "error": f"{type(exc).__name__}: {exc}",
                    "result": {
                        "system": "C1",
                        "query_plan": {"legal_as_of": day},
                        "models": {
                            "dense": dict(engine.dense_model or {}),
                            "reranker": dict(rerank_rec["reranker_model_info"]),
                        },
                        "index_input_hashes": dict(engine.index_input_hashes or {}),
                        "graph_binding": dict(engine.graph_binding or {}),
                    },
                    "retrieval": {"pre_rerank": [], "post_rerank": []},
                    "fused_top": [],
                    "reranked_top": [],
                    "dense_top": dense_top_map[qid]["dense_top"],
                    "latency_s": round(time.monotonic() - t0, 3),
                }

            res_f.write(json.dumps(row, ensure_ascii=False) + "\n")
            res_f.flush()
            os.fsync(res_f.fileno())
            status_val = row["run_status"]
            res_status = (row.get("result") or {}).get("status")
            del row

            gc.collect()
            _malloc_trim()
            mem = _mem_mb()
            hb = {
                "stage": "finalize",
                "done": idx,
                "total": total,
                "completed": completed_cnt,
                "run_failures": failure_cnt,
                "query_id": qid,
                "run_status": status_val,
                "result_status": res_status,
                "timestamp_utc": datetime.now(UTC).isoformat(),
                **mem,
            }
            _write_heartbeat(hb)
            if idx == 1 or idx % 20 == 0 or status_val != "COMPLETED" or idx == total:
                _log_event(
                    "finalize_progress",
                    done=idx,
                    total=total,
                    completed=completed_cnt,
                    failures=failure_cnt,
                    **mem,
                )

    final_rows = _read_jsonl(results_path)
    final_ids = {r["query_id"] for r in final_rows}
    want_ids = {q["query_id"] for q in queries}
    if len(final_rows) != total or final_ids != want_ids:
        raise RuntimeError(
            f"Thiếu hoặc lệch queries: rows={len(final_rows)}, unique={len(final_ids)}, want={total}"
        )

    completion = {
        "schema_version": 1,
        "status": "FINISHED" if failure_cnt == 0 else "FINISHED_WITH_FAILURES",
        "panel": "UNIFIED_AT_PUBLICATION",
        "system": "P1",
        "platform": "kaggle_minh0810",
        "smoke_skipped_by_user": skip_smoke,
        "counts": {
            "total": total,
            "completed": sum(1 for r in final_rows if r["run_status"] == "COMPLETED"),
            "run_failures": sum(1 for r in final_rows if r["run_status"] == "RUN_FAILURE"),
        },
        "elapsed_s": round(time.monotonic() - run_started, 3),
        "peak_mem": _mem_mb(),
        "model": pub["model"],
        "source_kernel": pub["source_kernel"],
        "training_step": pub["step"],
        "graph_stats": graph_stats,
        "stage_receipts": {
            "setup": _sha256(SETUP_RECEIPT_PATH),
            "index": _sha256(INDEX_RECEIPT_PATH),
            "smoke": _sha256(SMOKE_RECEIPT_PATH) if SMOKE_RECEIPT_PATH.is_file() else None,
            "dense": dense_rec["scores_sha256"],
            "prepare": prep_rec["tasks_sha256"],
            "rerank": rerank_rec["scores_sha256"],
        },
        "caveat": "real_v5 step 390 train mix_real ANCE trên corpus v51; đánh giá unified 143 câu @pub với _PRE_RERANK_BUDGET=200",
        "results_sha256": _sha256(results_path),
        "panel_config_sha256": _sha256(PANEL_CFG_PATH),
        "responsible_person": "Trần Phúc Toàn",
    }
    _write_json_atomic(COMPLETION_RECEIPT_PATH, completion)

    _write_sha256sums(
        [
            results_path,
            COMPLETION_RECEIPT_PATH,
            INDEX_RECEIPT_PATH,
            SMOKE_RECEIPT_PATH,
            SETUP_RECEIPT_PATH,
            DENSE_RECEIPT_PATH,
            PREPARE_RECEIPT_PATH,
            RERANK_RECEIPT_PATH,
        ]
    )
    _log_event(
        "finalize_done",
        counts=completion["counts"],
        results_sha256=completion["results_sha256"][:12],
    )


# ---------- ORCHESTRATOR ----------


def _run_child(args: list[str], label: str) -> None:
    cmd = [sys.executable, "-u", __file__, *args]
    _log_event("subproc_start", label=label, args=args)
    rc = subprocess.run(cmd, check=False).returncode
    if rc != 0:
        raise RuntimeError(f"Giai đoạn {label} thất bại với rc={rc}")
    _log_event("subproc_end", label=label)


def run_all(*, skip_smoke: bool) -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    WORK_DIR.mkdir(parents=True, exist_ok=True)
    stop = threading.Event()

    def _keepalive() -> None:
        while not stop.wait(45):
            if (OUT_DIR / "heartbeat.json").is_file():
                continue
            _write_heartbeat(
                {"stage": "running", "elapsed_s": round(time.monotonic() - STARTED, 1)}
            )

    threading.Thread(target=_keepalive, daemon=True).start()
    try:
        _run_child(["--stage", "setup"], "setup")
        _run_child(["--stage", "build_index"], "build_index")
        if not skip_smoke:
            _run_child(["--stage", "smoke"], "smoke")
        _run_child(["--stage", "dense"], "dense")
        _run_child(["--stage", "prepare"], "prepare")
        chunk_idx = 0
        while not RERANK_RECEIPT_PATH.is_file():
            chunk_idx += 1
            if chunk_idx > 10:
                raise RuntimeError("Vượt quá số vòng rerank tối đa")
            _run_child(["--stage", "rerank", "--max-new", "40"], f"rerank_{chunk_idx}")
        fin_args = ["--stage", "finalize"]
        if skip_smoke:
            fin_args.append("--skip-smoke")
        _run_child(fin_args, "finalize")
    except BaseException:
        _write_json_atomic(
            OUT_DIR / "failure_receipt.json",
            {
                "status": "FAILED",
                "elapsed_s": round(time.monotonic() - STARTED, 1),
                "traceback": traceback.format_exc(),
            },
        )
        raise
    finally:
        stop.set()


def main() -> None:
    if str(ROOT / "src") not in sys.path and (ROOT / "src").is_dir():
        sys.path.insert(0, str(ROOT / "src"))
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--stage",
        choices=("all", "setup", "build_index", "smoke", "dense", "prepare", "rerank", "finalize"),
        default="all",
    )
    parser.add_argument("--max-new", type=int, default=40)
    parser.add_argument("--skip-smoke", action="store_true", default=False)
    args = parser.parse_args()

    if args.stage == "all":
        run_all(skip_smoke=args.skip_smoke)
    elif args.stage == "setup":
        run_setup_stage()
    elif args.stage == "build_index":
        run_build_index_stage()
    elif args.stage == "smoke":
        run_smoke_stage()
    elif args.stage == "dense":
        run_dense_stage()
    elif args.stage == "prepare":
        run_prepare_stage()
    elif args.stage == "rerank":
        run_rerank_stage(args.max_new)
    elif args.stage == "finalize":
        run_finalize_stage(skip_smoke=args.skip_smoke)


if __name__ == "__main__":
    main()
