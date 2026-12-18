"""Đóng gói GPU Worker Web Demo chuẩn 100% corpus v2 `2026-11-18_r9` cho Kaggle 2x Tesla T4.

Thành phần chuẩn (khớp AGENTS.md & CURRENT_STATE.md — bỏ hoàn toàn corpus v51 cũ):
- Corpus r9: `phctontrn/tlcn-train-v2-r9` (191.411 unit, validity.jsonl, FREEZE 090b0c96).
- BM25 + Đồ thị liên Điều + Metadata văn bản r9: `phctontrn/tlcn-r9-web-assets`.
- Dense encoder: P1 bước 360 (`phctontrn/tlcn-p1-v2r9ab-10ep-s11-lr1e5-t0p02/run/best`, cuda:0).
- Chỉ mục dense P1 r9 đã mã hóa sẵn (mmap fp16, nạp <1s):
  `phctontrn/tlcn-p1-r9-step360-dense-index-2xt4-cache-once`.
- Reranker: `Yuanbao-Search/Yuanbao-Reranker-4B` (rev `da0c4ab64803e04b91feaf5b472019bd2f369907`, cuda:1).
- Semantic verifier: `MoritzLaurer/mDeBERTa-v3-base-mnli-xnli` (cpu).
- Generator: 9router (Pro / Balance / Flash) + Cloudflare Named Tunnel riêng `gpu-lexi.sin-studio.tech`.
"""

from __future__ import annotations

import hashlib
import json
import stat
import zipfile
from datetime import UTC, datetime
from pathlib import Path

from scripts.kaggle_qa_server import (
    CLOUDFLARED_SHA256,
    CLOUDFLARED_VERSION,
    build_9router_generator_config,
    load_public_demo_env,
)

ROOT = Path(__file__).resolve().parents[1]
OUT_DIR = ROOT / "artifacts/runs/expand/web_demo_2026-11-28"

R9_CORPUS_DATASET = "phctontrn/tlcn-train-v2-r9"
R9_ASSETS_DATASET = "phctontrn/tlcn-r9-web-assets"
CODE_DATASET = "phctontrn/tlcn-web-demo-code"
ENV_DATASET = "phctontrn/tlcn-web-demo-env"
P1_CKPT_KERNEL = "phctontrn/tlcn-p1-v2r9ab-10ep-s11-lr1e5-t0p02"
P1_DENSE_INDEX_KERNEL = "phctontrn/tlcn-p1-r9-step360-dense-index-2xt4-cache-once"
KERNEL_ID = "phctontrn/tlcn-web-demo-lexi-c1-9router"

R9_UNITS_SHA256 = "5c86b7a95176e7b6b9abbb79fbf4cd3862b660ccc0d030a0d8e7bbb45361c990"
R9_VALIDITY_SHA256 = "7a8bf95bce7d3e631dc27b5e1d5f16a2bd803c5a122377ccd79806fd8084b7d9"
LEGAL_AS_OF_R9 = "2026-11-18"
SERVE_SECONDS = 41400  # 11,5 giờ phục vụ liên tục (dưới mốc cắt 12 giờ của Kaggle)


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _write_json(path: Path, obj: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


NOTEBOOK_TEMPLATE = r"""import hashlib
import json
import os
import queue
import re
import shutil
import subprocess
import sys
import tarfile
import threading
import time
import urllib.request
import zipfile
from datetime import datetime, timezone
from pathlib import Path

EXPECTED_OVERLAY_ZIP_SHA256 = "__OVERLAY_ZIP_SHA256__"
EXPECTED_R9_ASSETS_SHA256 = "__R9_ASSETS_SHA256__"
EXPECTED_R9_UNITS_SHA256 = "__R9_UNITS_SHA256__"
EXPECTED_R9_VALIDITY_SHA256 = "__R9_VALIDITY_SHA256__"
CLOUDFLARED_VERSION = "__CLOUDFLARED_VERSION__"
CLOUDFLARED_SHA256 = "__CLOUDFLARED_SHA256__"
LEGAL_AS_OF = "__LEGAL_AS_OF__"
SMOKE_QUESTION = "Người lao động làm việc đủ 12 tháng trong điều kiện bình thường được nghỉ hằng năm bao nhiêu ngày?"

PROJECT_ROOT = Path("/kaggle/working/tlcn")
ASSETS_DIR = Path("/kaggle/working/r9_assets")
RECEIPT_PATH = Path("/kaggle/working/web_qa_runtime_receipt.json")
API_LOG = Path("/kaggle/working/web_qa_api.log")

PACKAGES = [
    "transformers==4.57.6",
    "tokenizers==0.22.2",
    "sentence-transformers==5.7.0",
    "huggingface-hub==0.36.2",
    "bm25s==0.3.11",
    "fastapi==0.115.12",
    "uvicorn==0.34.0",
    "httpx==0.28.1",
    "beautifulsoup4==4.13.3",
    "pydantic==2.13.5",
    "pyyaml==6.0.3",
    "ftfy==6.3.1",
    "confusable-homoglyphs==3.3.1",
]

phase = "init"
public_url = None
api_process = None
tunnel_process = None
receipt = {
    "scope": "WEB_QA_DEMO_R9_P1_YUANBAO",
    "corpus": "2026-11-18_r9",
    "started_at": datetime.now(timezone.utc).isoformat(),
    "project_root": str(PROJECT_ROOT),
    "status": "RUNNING",
}


def report(message, **details):
    print(
        json.dumps(
            {"phase": phase, "message": message, "utc": datetime.now(timezone.utc).isoformat(), **details},
            ensure_ascii=False,
        ),
        flush=True,
    )


def sha256_file(path):
    h = hashlib.sha256()
    with Path(path).open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def find_input_file(filename, expected_sha=None):
    matches = sorted(Path("/kaggle/input").rglob(filename))
    for path in matches:
        if expected_sha is None or sha256_file(path) == expected_sha:
            return path
    raise RuntimeError(f"Không tìm thấy {filename} khớp checksum trong /kaggle/input (thấy {len(matches)} file)")


def load_runtime_env():
    # Nạp secret từ private dataset tlcn-web-demo-env; tuyệt đối không in giá trị ra stdout/log.
    loaded_keys = []
    for base in (Path("/kaggle/working"), Path("/kaggle/input")):
        if not base.is_dir():
            continue
        for name in ("demo.env", "runtime.env"):
            for env_file in sorted(base.rglob(name)):
                if not env_file.is_file():
                    continue
                for line in env_file.read_text(encoding="utf-8", errors="ignore").splitlines():
                    s = line.strip()
                    if not s or s.startswith("#") or "=" not in s:
                        continue
                    k, raw = s.split("=", 1)
                    k = k.strip()
                    v = raw.strip().strip('"').strip("'")
                    if k and v and not os.environ.get(k):
                        os.environ[k] = v
                        loaded_keys.append(k)
    if loaded_keys:
        report("Đã nạp biến môi trường từ file riêng tư", keys=sorted(set(loaded_keys)))


def install_packages():
    global phase
    phase = "install"
    os.environ["TOKENIZERS_PARALLELISM"] = "false"
    os.environ["JAX_PLATFORMS"] = "cpu"
    os.environ["PYTORCH_CUDA_ALLOC_CONF"] = "expandable_segments:True"
    report("Đang cài các gói runtime r9 trên môi trường PyTorch CUDA sẵn có của Kaggle")
    subprocess.run([sys.executable, "-m", "pip", "install", "-q", "--no-cache-dir", *PACKAGES], check=True)
    import torch

    assert torch.cuda.is_available(), "CUDA GPU required"
    devices = [{"name": torch.cuda.get_device_name(i)} for i in range(torch.cuda.device_count())]
    receipt["gpu"] = {"cuda": torch.version.cuda, "devices": devices}
    report("Môi trường Python + GPU đã sẵn sàng", gpu=receipt["gpu"])


def materialize_r9_workspace():
    global phase
    phase = "materialize"
    overlay_zip = find_input_file("code_overlay.zip.bin", EXPECTED_OVERLAY_ZIP_SHA256)
    assets_tar = find_input_file("r9_web_assets.tar.gz.bin", EXPECTED_R9_ASSETS_SHA256)

    # Tìm gói corpus r9 (FREEZE 090b0c96)
    r9_roots = [
        p.parent
        for p in Path("/kaggle/input").rglob("FREEZE.json")
        if (p.parent / "corpus/logical_retrieval_units.jsonl").is_file()
        and sha256_file(p.parent / "corpus/logical_retrieval_units.jsonl") == EXPECTED_R9_UNITS_SHA256
        and sha256_file(p.parent / "corpus/validity.jsonl") == EXPECTED_R9_VALIDITY_SHA256
    ]
    if len(r9_roots) != 1:
        raise RuntimeError(f"Cần đúng 1 gói corpus r9 khớp SHA, thấy: {r9_roots}")
    r9_corpus_root = r9_roots[0]

    # Tìm checkpoint P1 bước 360
    ckpt_weights = sorted(Path("/kaggle/input").rglob("best/model.safetensors"))
    if not ckpt_weights:
        raise RuntimeError("Không tìm thấy checkpoint P1 best/model.safetensors trong /kaggle/input")
    p1_ckpt_dir = ckpt_weights[0].parent

    # Tìm chỉ mục dense P1 r9 đã mã hóa sẵn (mmap <1s, không mã hóa lại!)
    p1_dense_dir = None
    for mf in sorted(Path("/kaggle/input").rglob("p1_r9_manifest.json")):
        try:
            cand = json.loads(mf.read_text(encoding="utf-8"))
            if (
                cand.get("units_sha256") == EXPECTED_R9_UNITS_SHA256
                and (mf.parent / "embeddings.npy").is_file()
                and (mf.parent / "window_unit_ids.npy").is_file()
                and (mf.parent / "unit_ids.json").is_file()
            ):
                p1_dense_dir = mf.parent
                receipt["p1_dense"] = {**cand, "reused_from": str(p1_dense_dir)}
                break
        except Exception:
            continue
    if p1_dense_dir is None:
        raise RuntimeError("Thiếu chỉ mục dense P1 r9 đóng băng (p1_r9_manifest.json + embeddings.npy)")

    if PROJECT_ROOT.exists():
        shutil.rmtree(PROJECT_ROOT)
    PROJECT_ROOT.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(overlay_zip, "r") as zf:
        zf.extractall(PROJECT_ROOT)

    if ASSETS_DIR.exists():
        shutil.rmtree(ASSETS_DIR)
    ASSETS_DIR.mkdir(parents=True, exist_ok=True)
    with tarfile.open(assets_tar, "r:gz") as tf:
        tf.extractall(ASSETS_DIR, filter="data")

    # Cập nhật đường dẫn tuyệt đối r9 vào web_qa_config.json
    import torch

    n_gpus = torch.cuda.device_count()
    cfg_path = PROJECT_ROOT / "web_qa_config.json"
    cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
    cfg["corpus_version"] = "r9"
    cfg["r9_corpus_root"] = str(r9_corpus_root)
    cfg["r9_assets_dir"] = str(ASSETS_DIR)
    cfg["p1_dense_dir"] = str(p1_dense_dir)
    cfg["p1_checkpoint_dir"] = str(p1_ckpt_dir)
    cfg["dense_device"] = "cuda:0"
    cfg["reranker_device"] = "cuda:1" if n_gpus >= 2 else "cuda:0"
    cfg_path.write_text(json.dumps(cfg, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    report(
        "Đã chuẩn bị xong không gian r9 (tái sử dụng chỉ mục dense P1 đóng băng, không mã hóa lại)",
        r9_corpus_root=str(r9_corpus_root),
        r9_assets_dir=str(ASSETS_DIR),
        p1_dense_dir=str(p1_dense_dir),
        p1_checkpoint_dir=str(p1_ckpt_dir),
        dense_device=cfg["dense_device"],
        reranker_device=cfg["reranker_device"],
    )
    return cfg_path, cfg


def get_json(url, timeout=15):
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
            "Accept": "application/json, text/html;q=0.9, */*;q=0.8",
        },
    )
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.status, r.read()


def wait_for_api(process):
    global phase
    phase = "health"
    deadline = time.monotonic() + 1200
    last_log = 0
    while time.monotonic() < deadline:
        if process.poll() is not None:
            tail = API_LOG.read_text(encoding="utf-8", errors="ignore")[-2500:] if API_LOG.exists() else ""
            raise RuntimeError("API dừng trước khi ready:\n" + tail)
        try:
            status, body = get_json("http://127.0.0.1:8000/api/health", timeout=5)
            health = json.loads(body)
            if status == 200 and health.get("status") == "ready":
                receipt["health"] = health
                report("API r9 đã ready", profiles=[p.get("id") for p in health.get("model_profiles", [])])
                return health
        except Exception:
            pass
        elapsed = int(1200 - (deadline - time.monotonic()))
        if elapsed - last_log >= 20:
            last_log = elapsed
            report("API đang nạp BM25 r9, P1 bước 360 (cuda:0), Yuanbao-Reranker-4B (cuda:1) và NLI...", elapsed_seconds=elapsed)
        time.sleep(4)
    raise TimeoutError("API không ready trong 1200 giây")


def start_tunnel(runtime_config):
    global phase, public_url, tunnel_process
    phase = "cloudflare"
    binary = Path("/kaggle/working/cloudflared")
    url = f"https://github.com/cloudflare/cloudflared/releases/download/{CLOUDFLARED_VERSION}/cloudflared-linux-amd64"
    report("Đang tải cloudflared bản ghim")
    with urllib.request.urlopen(url, timeout=120) as r, binary.open("wb") as out:
        shutil.copyfileobj(r, out)
    if sha256_file(binary) != CLOUDFLARED_SHA256:
        raise RuntimeError("cloudflared SHA-256 không khớp bản pin")
    binary.chmod(0o755)
    tunnel_token = (
        os.environ.get("CLOUDFLARE_GPU_TUNNEL_TOKEN", "").strip()
        or os.environ.get("CLOUDFLARE_TUNNEL_TOKEN", "").strip()
    )
    domain = (
        os.environ.get("GPU_DOMAIN_TUNEL", "").strip()
        or os.environ.get("DOMAIN_TUNEL", "").strip()
        or str(runtime_config.get("public_domain") or "").strip()
    )
    if tunnel_token and domain:
        report("Đang mở Cloudflare Named Tunnel", domain=domain)
        tunnel_env = os.environ.copy()
        tunnel_env["TUNNEL_TOKEN"] = tunnel_token
        tunnel_process = subprocess.Popen(
            [str(binary), "tunnel", "--no-autoupdate", "--protocol", "http2", "run", "--url", "http://127.0.0.1:8000"],
            env=tunnel_env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            bufsize=1,
        )
        lines = queue.Queue()
        threading.Thread(target=lambda: [lines.put(l.rstrip()) for l in tunnel_process.stdout], daemon=True).start()
        deadline = time.monotonic() + 120
        connected = False
        while time.monotonic() < deadline:
            if tunnel_process.poll() is not None:
                raise RuntimeError("cloudflared Named Tunnel dừng trước khi kết nối")
            try:
                line = lines.get(timeout=1)
                if "Registered tunnel connection" in line:
                    connected = True
                    break
            except queue.Empty:
                pass
        if not connected:
            raise TimeoutError("Named Tunnel chưa kết nối được sau 120 giây")
        public_url = (domain if domain.startswith(("https://", "http://")) else f"https://{domain}").rstrip("/")
        receipt["tunnel_mode"] = "named"
    else:
        raise RuntimeError("Thiếu CLOUDFLARE_GPU_TUNNEL_TOKEN hoặc GPU_DOMAIN_TUNEL trong tlcn-web-demo-env")
    receipt["public_url"] = public_url
    print("PUBLIC_WEB_URL=" + public_url, flush=True)
    report("GPU Worker r9 đã live", url=public_url)
    return time.monotonic()


def verify_public_and_smoke(expected_runtime_key):
    global phase
    phase = "verify"
    public_probe = {"url": public_url, "ok": False}
    for _ in range(4):
        try:
            st1, b1 = get_json(public_url + "/api/health", timeout=15)
            public_health = json.loads(b1)
            if (st1 == 200 and public_health.get("status") == "ready"
                    and public_health.get("qa_runtime_key") == expected_runtime_key):
                public_probe = {"url": public_url, "ok": True, "http": st1}
                break
        except Exception as exc:
            public_probe = {"url": public_url, "ok": False, "note": str(exc)}
        time.sleep(3)
    receipt["public_probe"] = public_probe
    report("Đang smoke 1 câu thật trên corpus r9 + P1 bước 360 + Yuanbao-Reranker-4B", public_probe=public_probe)
    req_body = json.dumps(
        {
            "question": SMOKE_QUESTION,
            "system": "c1",
            "legal_as_of": LEGAL_AS_OF,
            "case_facts": [],
            "model_profile": "balance",
        },
        ensure_ascii=False,
    ).encode("utf-8")
    smoke_headers = {"Content-Type": "application/json"}
    worker_tok = os.environ.get("GPU_WORKER_TOKEN", "").strip()
    if worker_tok:
        smoke_headers["X-Worker-Token"] = worker_tok
    req = urllib.request.Request("http://127.0.0.1:8000/api/ask", data=req_body, headers=smoke_headers, method="POST")
    with urllib.request.urlopen(req, timeout=180) as r:
        result = json.loads(r.read())
    receipt["smoke"] = {
        "status": result.get("status"),
        "model_profile": result.get("model_profile"),
        "citations_count": len(result.get("citations") or []),
        "answer_preview": (result.get("answer") or "")[:240],
    }
    report("Smoke QA r9 hoàn tất", **receipt["smoke"])


def run_all():
    global phase, api_process
    load_runtime_env()
    install_packages()
    config_path, runtime_config = materialize_r9_workspace()

    phase = "serve"
    env = os.environ.copy()
    env["PYTHONPATH"] = str(PROJECT_ROOT / "src")
    api_log_file = API_LOG.open("w", encoding="utf-8")
    api_process = subprocess.Popen(
        [sys.executable, "-m", "labor_law_rag.api.server", "--config", str(config_path), "--host", "127.0.0.1", "--port", "8000"],
        cwd=PROJECT_ROOT,
        env=env,
        stdout=api_log_file,
        stderr=subprocess.STDOUT,
    )
    health = wait_for_api(api_process)
    planner = health.get("models", {}).get("c1_retrieval", {}).get("query_planner")
    if planner != runtime_config["query_planner"] or not health.get("qa_runtime_key"):
        raise RuntimeError("Worker chưa nạp đúng chế độ lập kế hoạch của bản phát hành")
    started_serving = start_tunnel(runtime_config)
    verify_public_and_smoke(health["qa_runtime_key"])

    serve_seconds = int(runtime_config.get("serve_seconds", 41400))
    phase = "serving"
    RECEIPT_PATH.write_text(json.dumps(receipt, ensure_ascii=False, indent=2), encoding="utf-8")
    report("Đang phục vụ GPU Worker r9 liên tục", url=public_url, serve_seconds=serve_seconds)
    last_hb = time.monotonic()
    while time.monotonic() - started_serving < serve_seconds:
        if api_process.poll() is not None:
            raise RuntimeError("API dừng bất ngờ trong khi phục vụ; xem " + str(API_LOG))
        if tunnel_process.poll() is not None:
            raise RuntimeError("cloudflared dừng bất ngờ trong khi phục vụ")
        if time.monotonic() - last_hb >= 300:
            last_hb = time.monotonic()
            report("Heartbeat GPU Worker r9 đang hoạt động", url=public_url, elapsed_serve_s=int(last_hb - started_serving))
        time.sleep(10)
    receipt["status"] = "SUCCEEDED"


try:
    run_all()
except Exception as exc:
    receipt["status"] = "FAILED"
    receipt["error"] = str(exc)
    report("Lỗi thực thi GPU Worker r9", error=str(exc))
    raise
finally:
    for proc in (tunnel_process, api_process):
        if proc is not None and proc.poll() is None:
            proc.terminate()
    receipt["finished_at"] = datetime.now(timezone.utc).isoformat()
    RECEIPT_PATH.write_text(json.dumps(receipt, ensure_ascii=False, indent=2), encoding="utf-8")
"""


def main(output_dir: Path = OUT_DIR / "luna_release_candidate") -> None:
    public_env = load_public_demo_env(ROOT / ".env")
    generator_cfg = build_9router_generator_config(public_env)
    assets_manifest = json.loads(
        (OUT_DIR / "r9_assets_dataset" / "r9_assets_manifest.json").read_text(encoding="utf-8")
    )
    r9_assets_sha = assets_manifest["archive_sha256"]

    web_config = {
        "schema_version": 2,
        "corpus_version": "r9",
        "systems": ["c1"],
        "context_token_budget": 4096,
        "r9_context_token_budget": 6144,
        "query_planner": "luna",
        "bm25_weight": 1,
        "max_new_tokens": 3072,
        "dense_device": "cuda:0",
        "reranker_device": "cuda:1",
        "reranker_model": "Yuanbao-Search/Yuanbao-Reranker-4B",
        "reranker_revision": "da0c4ab64803e04b91feaf5b472019bd2f369907",
        "verifier_device": "cpu",
        "local_helper": {
            "enabled": "auto",
            "model": "Qwen/Qwen3-4B",
            "revision": "1cfa9a7208912126459214e8b04321603b3df60c",
            "fallback_bf16_model": "Qwen/Qwen3-1.7B",
            "fallback_bf16_revision": "70d244cc86ccca08cf5af4e1e306ecf908b1ad5e",
            "load_in_4bit": False,
        },
        "debug_log_path": "/kaggle/working/web_qa_debug.jsonl",
        "db_path": "/kaggle/working/lexi_demo.sqlite3",
        "public_domain": public_env.get("GPU_DOMAIN_TUNEL", "")
        or public_env.get("DOMAIN_TUNEL", ""),
        "serve_seconds": SERVE_SECONDS,
        "generator": generator_cfg,
    }
    config_bytes = (json.dumps(web_config, ensure_ascii=False, indent=2) + "\n").encode("utf-8")

    code_dataset_dir = output_dir / "code_dataset"
    kernel_dir = output_dir / "kernel"
    code_dataset_dir.mkdir(parents=True, exist_ok=True)
    kernel_dir.mkdir(parents=True, exist_ok=True)

    overlay_zip = code_dataset_dir / "code_overlay.zip.bin"
    included: list[dict] = []
    files_to_pack: list[Path] = []
    for path in sorted((ROOT / "src/labor_law_rag").rglob("*.py")):
        if "__pycache__" not in path.parts and path.is_file() and not path.is_symlink():
            files_to_pack.append(path)
    repeals_json = ROOT / "src/labor_law_rag/retrieval/verified_full_repeals.json"
    if repeals_json.is_file():
        files_to_pack.append(repeals_json)
    for path in sorted((ROOT / "frontend").rglob("*")):
        relative_parts = path.relative_to(ROOT / "frontend").parts
        if (
            path.is_file()
            and not path.is_symlink()
            and "admin" not in relative_parts
            and not any(part.startswith(".") for part in relative_parts)
        ):
            files_to_pack.append(path)
    files_to_pack.append(ROOT / "pyproject.toml")

    with zipfile.ZipFile(overlay_zip, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for path in files_to_pack:
            rel = path.relative_to(ROOT).as_posix()
            info = zipfile.ZipInfo(rel)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = (stat.S_IFREG | 0o644) << 16
            data = path.read_bytes()
            zf.writestr(info, data)
            included.append(
                {"path": rel, "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()}
            )
        info = zipfile.ZipInfo("web_qa_config.json")
        info.compress_type = zipfile.ZIP_DEFLATED
        info.external_attr = (stat.S_IFREG | 0o644) << 16
        zf.writestr(info, config_bytes)
        included.append(
            {
                "path": "web_qa_config.json",
                "bytes": len(config_bytes),
                "sha256": hashlib.sha256(config_bytes).hexdigest(),
            }
        )

    overlay_sha = _sha256(overlay_zip)
    manifest = {
        "schema_version": 2,
        "scope": "WEB_QA_DEMO_R9_P1_YUANBAO",
        "corpus": "2026-11-18_r9",
        "created_at": datetime.now(UTC).isoformat(),
        "r9_corpus_dataset": R9_CORPUS_DATASET,
        "r9_assets_dataset": R9_ASSETS_DATASET,
        "r9_assets_sha256": r9_assets_sha,
        "p1_ckpt_kernel": P1_CKPT_KERNEL,
        "p1_dense_index_kernel": P1_DENSE_INDEX_KERNEL,
        "overlay_zip": {
            "path": "code_overlay.zip.bin",
            "bytes": overlay_zip.stat().st_size,
            "sha256": overlay_sha,
        },
        "file_count": len(included),
        "runtime_config": web_config,
    }
    _write_json(code_dataset_dir / "overlay_manifest.json", manifest)
    _write_json(
        code_dataset_dir / "dataset-metadata.json",
        {
            "title": "TLCN Web Demo Code & Frontend (9router)",
            "id": CODE_DATASET,
            "licenses": [{"name": "other"}],
        },
    )

    cell_source = (
        NOTEBOOK_TEMPLATE.replace("__OVERLAY_ZIP_SHA256__", overlay_sha)
        .replace("__R9_ASSETS_SHA256__", r9_assets_sha)
        .replace("__R9_UNITS_SHA256__", R9_UNITS_SHA256)
        .replace("__R9_VALIDITY_SHA256__", R9_VALIDITY_SHA256)
        .replace("__CLOUDFLARED_VERSION__", CLOUDFLARED_VERSION)
        .replace("__CLOUDFLARED_SHA256__", CLOUDFLARED_SHA256)
        .replace("__LEGAL_AS_OF__", LEGAL_AS_OF_R9)
    )
    compile(cell_source, "tlcn-web-demo-lexi.ipynb", "exec")
    notebook = {
        "cells": [
            {
                "cell_type": "code",
                "execution_count": None,
                "id": "tlcn-web-demo-lexi-r9",
                "metadata": {},
                "outputs": [],
                "source": cell_source.splitlines(keepends=True),
            }
        ],
        "metadata": {
            "kernelspec": {"display_name": "Python 3", "language": "python", "name": "python3"},
            "language_info": {"name": "python", "version": "3.11"},
        },
        "nbformat": 4,
        "nbformat_minor": 5,
    }
    _write_json(kernel_dir / "tlcn-web-demo-lexi.ipynb", notebook)
    _write_json(
        kernel_dir / "kernel-metadata.json",
        {
            "id": KERNEL_ID,
            "title": "TLCN Web Demo Lexi (C1 + 9router)",
            "code_file": "tlcn-web-demo-lexi.ipynb",
            "language": "python",
            "kernel_type": "notebook",
            "is_private": True,
            "enable_gpu": True,
            "enable_tpu": False,
            "enable_internet": True,
            "machine_shape": "NvidiaTeslaT4",
            "dataset_sources": [R9_CORPUS_DATASET, R9_ASSETS_DATASET, CODE_DATASET, ENV_DATASET],
            "competition_sources": [],
            "kernel_sources": [P1_CKPT_KERNEL, P1_DENSE_INDEX_KERNEL],
            "model_sources": [],
        },
    )
    print(
        f"BUILT_R9_DEMO_OK overlay_bytes={overlay_zip.stat().st_size} overlay_sha256={overlay_sha} files={len(included)}"
    )


if __name__ == "__main__":
    main()
