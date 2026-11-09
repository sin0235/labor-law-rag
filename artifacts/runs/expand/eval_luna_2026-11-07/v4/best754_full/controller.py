"""Gửi đúng một kernel; theo dõi, tải đủ trace, xác minh và chấm tự động."""

import fcntl
import json
import os
import re
import subprocess
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

from replay import sha

ROOT = Path(__file__).resolve().parent
PROJECT = ROOT.parents[5]
HANDLE = "luphuc/tlcn-eval-luna-v4-best754-full158"
DATASET = "luphuc/tlcn-v4-best754-eval-support"
MODEL_DATASET = "luphuc/tlcn-v4-step754-model"
STATE_PATH = ROOT / "controller_state.json"


def save(state):
    state["updated_at"] = datetime.now(UTC).isoformat()
    temp = STATE_PATH.with_suffix(".tmp")
    temp.write_text(json.dumps(state, ensure_ascii=False, indent=2))
    temp.replace(STATE_PATH)
    print(json.dumps(state, ensure_ascii=False), flush=True)


def cli(*args, timeout=600):
    token = (Path.home() / ".kaggle/access_token1").read_text().strip()
    for attempt in range(6):
        result = subprocess.run(["rtk", "kaggle", *args], cwd=PROJECT,
                                env={**os.environ, "KAGGLE_API_TOKEN": token},
                                capture_output=True, text=True, timeout=timeout)
        output = (result.stdout + result.stderr).replace(token, "[REDACTED]")
        # Lỗi introspect token của Kaggle là tạm thời; các lỗi khác vẫn dừng ngay.
        if not result.returncode or not ("_introspect_token" in output or "Max retries exceeded" in output):
            break
        time.sleep(30)
    if result.returncode:
        raise RuntimeError(f"Kaggle {args[:2]}: {output[-1500:]}")
    return output


def main():
    with (ROOT / "controller.lock").open("w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        state = json.loads(STATE_PATH.read_text()) if STATE_PATH.exists() else {"phase": "WAIT_DOWNLOAD"}
        try:
            while not (ROOT / "download_receipt.json").exists():
                state["phase"] = "WAIT_DOWNLOAD"
                model = ROOT / "publish_input/run/best/model.safetensors"
                state["model_bytes_present"] = model.stat().st_size if model.exists() else 0
                save(state)
                time.sleep(45)
            if not (ROOT / "support/model_publication.json").exists():
                state["phase"] = "HF_PUBLISH"
                save(state)
                subprocess.run([sys.executable, str(ROOT / "publish_model.py")], check=True,
                               cwd=PROJECT)
            if state.get("phase") in {"WAIT_DOWNLOAD", "HF_PUBLISH"}:
                support = ROOT / "support"
                files = {p.name: sha(p) for p in support.iterdir()
                         if p.is_file() and p.name not in {"support_manifest.json", "dataset-metadata.json"}}
                manifest = {"files": files, "responsible_person": "Trần Phúc Toàn"}
                (support / "support_manifest.json").write_text(json.dumps(manifest, indent=2))
                source = (ROOT / "run_eval.py").read_text()
                marker = "PENDING_SUPPORT_MANIFEST"
                digest = sha(support / "support_manifest.json")
                if marker in source:
                    source = source.replace(marker, digest)
                    (ROOT / "run_eval.py").write_text(source)
                elif digest not in source:
                    raise ValueError("Runner đã bind gói hỗ trợ khác")
                # Không upload source probe hoặc checkpoint vào dataset hỗ trợ.
                for path in [ROOT / "run_eval.py", *[support / name for name in files]]:
                    raw = path.read_bytes() if path.suffix != ".gz" else b""
                    if re.search(rb"hf_[a-zA-Z0-9]{20,}|KGAT_[a-zA-Z0-9_\-]{20,}", raw):
                        raise ValueError(f"Có credential trong file deploy: {path.name}")
                (support / "dataset-metadata.json").write_text(json.dumps({
                    "id": DATASET, "title": "TLCN V4 best754 eval support",
                    "licenses": [{"name": "other"}]}))
                state["phase"] = "SUPPORT_SUBMITTING"
                state["support_manifest_sha256"] = digest
                save(state)
                output = cli("datasets", "version", "-p", str(support), "-m", "Sửa so sánh replay tuple/list", "-r", "zip", "-q")
                state["support_created"] = DATASET in output or "created" in output.lower()
                state["phase"] = "SUPPORT_PROCESSING"
                save(state)
            if state["phase"] == "SUPPORT_SUBMITTING":
                raise RuntimeError("Lượt upload dataset trước chưa có receipt; cần kiểm remote trước khi gửi lại")
            if state["phase"] == "SUPPORT_PROCESSING":
                for _ in range(40):
                    try:
                        output = cli("datasets", "files", DATASET)
                    except RuntimeError:
                        output = ""
                    if "graph_lineage_v49.tar.bin" in output and "run_index.py" in output:
                        break
                    time.sleep(30)
                else:
                    raise RuntimeError("Dataset hỗ trợ chưa READY sau thời gian chờ")
                state["phase"] = "READY_TO_SUBMIT"
                save(state)
            if state["phase"] == "READY_TO_SUBMIT":
                config = cli("config", "view")
                if "luphuc" not in config:
                    raise ValueError("Sai tài khoản gửi eval")
                quota = cli("quota")
                (ROOT / "quota_before_push.txt").write_text(quota)
                quota_line = next(line for line in quota.splitlines() if line.lstrip().startswith("GPU"))
                if float(quota_line.split()[2].removesuffix("h")) < 6:
                    raise RuntimeError("Quota GPU còn dưới 6 giờ, chưa đủ biên cho index và eval")
                # Hai kernel gần nhất của tài khoản là lượt cũ; không dừng bất kỳ job nào.
                for handle in ("luphuc/tlcn-p1-luna-v4-sch2e5", "luphuc/tlcn-p1-luna-v4-sched"):
                    if any(word in cli("kernels", "status", handle) for word in ("RUNNING", "QUEUED")):
                        raise RuntimeError("Tài khoản có job đang chạy; cần kiểm số slot trước khi push")
                metadata = {"id": HANDLE, "title": "TLCN eval luna v4 best754 full158",
                            "code_file": "run_eval.py", "language": "python", "kernel_type": "script",
                            "is_private": True, "enable_gpu": True, "enable_tpu": False,
                            "enable_internet": True, "dataset_sources": [
                                "phctontrn/vn-labor-law-rag-c1-v49", DATASET, MODEL_DATASET, "luphuc/tlcn-v4-step754-index"],
                            "kernel_sources": [],
                            "competition_sources": [], "model_sources": [],
                            "docker_image": "gcr.io/kaggle-private-byod/python@sha256:de153e6d303881930c51286216393d56f56b26458d0661350305a1e8144eea01",
                            "machine_shape": "NvidiaTeslaT4"}
                (ROOT / "kernel-metadata.json").write_text(json.dumps(metadata, indent=2))
                state.update(phase="KERNEL_SUBMITTING", code_sha256=sha(ROOT / "run_eval.py"),
                             kernel=HANDLE, requested_timeout_s=41400)
                save(state)
                output = cli("kernels", "push", "-p", str(ROOT), "--accelerator", "NvidiaTeslaT4",
                             "--timeout", "41400")
                (ROOT / "push_receipt.txt").write_text(output)
                if "successfully pushed" not in output:
                    raise RuntimeError("Push chưa trả receipt; không gửi lại tự động")
                state["phase"] = "KERNEL_SUBMITTED"
                save(state)
            if state["phase"] == "KERNEL_SUBMITTING":
                raise RuntimeError("Lần push trước chưa có receipt; phải kiểm remote, không gửi trùng")
            if state["phase"] == "KERNEL_SUBMITTED":
                probe = ROOT / "remote_source"
                cli("kernels", "pull", HANDLE + "/3", "-p", str(probe), "-m")
                source = probe / (HANDLE.split("/")[-1] + ".py")
                if not source.exists():
                    paths = list(probe.glob("*.py"))
                    if len(paths) != 1:
                        raise ValueError("Không xác định được source remote")
                    source = paths[0]
                if sha(source) != state["code_sha256"]:
                    raise ValueError("Source remote khác source đã gửi")
                state["phase"] = "MONITORING"
                state["remote_source_verified"] = True
                save(state)
            while state["phase"] == "MONITORING":
                remote = cli("kernels", "status", HANDLE)
                match = re.search(r"KernelWorkerStatus\.(\w+)", remote)
                if not match:
                    raise ValueError("Không đọc được trạng thái remote")
                state["remote_status"] = match[1]
                save(state)
                if match[1] in {"ERROR", "CANCELLED", "CANCEL_ACKNOWLEDGED"}:
                    cli("kernels", "output", HANDLE + "/3", "-p", str(ROOT / "output"),
                        "--file-pattern", r"^out/|^index/(failure_receipt|completion_receipt|heartbeat)\.json$", timeout=3600)
                    raise RuntimeError(f"Kernel kết thúc với trạng thái {match[1]}")
                if match[1] == "COMPLETE":
                    state["phase"] = "DOWNLOADING_OUTPUT"
                    save(state)
                    break
                time.sleep(45)
            if state["phase"] == "DOWNLOADING_OUTPUT":
                cli("kernels", "output", HANDLE + "/3", "-p", str(ROOT / "output"),
                    "--file-pattern", r"^out/|^index/completion_receipt\.json$", timeout=3600)
                receipt = json.loads((ROOT / "output/out/completion_receipt.json").read_text())
                if receipt["code_sha256"] != state["code_sha256"]:
                    raise ValueError("Output không thuộc source đã gửi")
                state["phase"] = "SCORING"
                save(state)
            if state["phase"] == "SCORING":
                subprocess.run([sys.executable, str(ROOT / "score_results.py")], check=True, cwd=PROJECT)
                state["phase"] = "FINISHED"
                state["summary_sha256"] = sha(ROOT / "scored/summary.json")
                save(state)
        except BaseException as error:
            state.update(phase="FAILED", error_type=type(error).__name__, error=str(error))
            save(state)
            raise


if __name__ == "__main__":
    main()
