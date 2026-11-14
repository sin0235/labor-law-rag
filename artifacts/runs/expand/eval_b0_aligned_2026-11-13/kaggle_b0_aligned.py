"""Kernel Kaggle: dựng index B0 trên corpus căn chỉnh theo C1 rồi chạy B0 trên panel 143 câu.

Chỉ điều phối: giải nén gói từ /kaggle/input, dựng hai venv (build với transformers 4.57.1 tương thích FlagEmbedding,
eval với transformers 4.51.3 như lượt đóng băng), chạy `run_b0_aligned.py` hai giai đoạn, ghi log và heartbeat.
Kết quả ở /kaggle/working/out (results.jsonl, progress.jsonl, *_receipt.json, log từng giai đoạn).
"""

import hashlib
import json
import os
import shutil
import subprocess
import sys
import tarfile
import threading
import time
from pathlib import Path

PACKAGE_MANIFEST_SHA256 = "868d4250ed9061abe0cc21570eb6c3cb3d2ae1e1fee4cdb4055bf5dc9f9b43f0"
OUT = Path("/kaggle/working/out")
WORK = Path("/kaggle/temp")
PROJECT = WORK / "project"
STARTED = time.monotonic()
STATE = {"phase": "START"}


def log(stage, **fields):
    row = {"stage": stage, "elapsed_s": round(time.monotonic() - STARTED), **fields}
    print(json.dumps(row, ensure_ascii=False), flush=True)
    with (OUT / "kernel_progress.jsonl").open("a", encoding="utf-8") as stream:
        stream.write(json.dumps(row, ensure_ascii=False) + "\n")


def run(cmd, **kwargs):
    log("run", cmd=cmd if isinstance(cmd, str) else " ".join(cmd)[:200])
    subprocess.run(cmd, check=True, shell=isinstance(cmd, str), **kwargs)


def make_venv(path, packages):
    if (path / "bin/python").exists():
        return
    run([sys.executable, "-m", "pip", "install", "-q", "uv"])
    run([sys.executable, "-m", "uv", "venv", "--python", "3.11", str(path)])
    run([sys.executable, "-m", "uv", "pip", "install", "--python", str(path / "bin/python"), "-q", *packages])


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    stop = threading.Event()

    def heartbeat():
        while not stop.wait(60):
            progress = OUT / "progress.jsonl"
            last = progress.read_text().splitlines()[-1] if progress.exists() and progress.stat().st_size else ""
            (OUT / "kernel_heartbeat.json").write_text(
                json.dumps({**STATE, "elapsed_s": round(time.monotonic() - STARTED), "last_runner_event": last})
            )

    threading.Thread(target=heartbeat, daemon=True).start()
    try:
        log("env", python=sys.version.split()[0], kernel_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest())
        listing = sorted(str(q) for q in Path("/kaggle/input").rglob("*") if q.is_file())[:20]
        log("input_listing", files=listing)
        STATE["phase"] = "EXTRACT"
        if PROJECT.exists():
            shutil.rmtree(PROJECT)
        archives = list(Path("/kaggle/input").rglob("b0_aligned_pkg.tar.gz"))
        folders = [q.parent for q in Path("/kaggle/input").rglob("package_manifest.json") if q.parent.name == "project"]
        if len(archives) == 1 and not folders:
            with tarfile.open(archives[0]) as archive:
                for member in archive:
                    if Path(member.name).is_absolute() or ".." in Path(member.name).parts:
                        raise ValueError(f"mục ngoài gói: {member.name}")
                archive.extractall(WORK, filter="data")
        elif len(folders) == 1 and not archives:  # Kaggle có thể tự giải nén gói khi tạo dataset
            shutil.copytree(folders[0], PROJECT)
        else:
            raise ValueError(f"Cần đúng một gói B0: tar={len(archives)} thư mục={len(folders)}")
        STATE["phase"] = "VENV"
        base = ["numpy==2.0.2", "bm25s==0.3.11", "sentence-transformers==5.7.0", "torch==2.6.0"]
        make_venv(WORK / "py_eval", [*base, "transformers==4.51.3", "huggingface-hub==0.30.2"])
        make_venv(WORK / "py_build", [*base, "transformers==4.57.1", "huggingface-hub>=0.34,<1.0", "FlagEmbedding==1.4.2"])
        env = {
            **os.environ,
            "PYTHONUNBUFFERED": "1",
            "PACKAGE_MANIFEST_SHA256": PACKAGE_MANIFEST_SHA256,
            "B0_PROJECT": str(PROJECT),
            "B0_OUT": str(OUT),
            "B0_HF": str(WORK / "hf"),
            "B0_PLATFORM": "Kaggle",
        }
        for stage, venv in (("build", "py_build"), ("eval", "py_eval")):
            STATE["phase"] = stage.upper()
            with (OUT / f"stdout_{stage}.log").open("w") as sink:
                result = subprocess.run(
                    [str(WORK / venv / "bin/python"), "run_b0_aligned.py"],
                    cwd=PROJECT,
                    env={**env, "STAGE": stage},
                    stdout=sink,
                    stderr=subprocess.STDOUT,
                )
            log("stage_exit", run_stage=stage, code=result.returncode)
            if result.returncode:
                raise RuntimeError(f"giai đoạn {stage} thất bại; xem stdout_{stage}.log và failure_receipt.json")
        STATE["phase"] = "FINISHED"
        log("finished")
    except BaseException:
        STATE["phase"] = "FAILED"
        log("failed")
        raise
    finally:
        stop.set()


if __name__ == "__main__":
    main()
