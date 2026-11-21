"""Dựng thư mục kernel Kaggle cho `scripts/select_reranker_dev_b.py` (không đẩy kernel).

Payload là `git archive` của commit `--commit`: script chọn reranker và các file `src/labor_law_rag` mà nó import
bắc cầu (đọc AST), để vừa giới hạn 1 MB của source kernel. Kernel:
1. tìm gói `phctontrn/tlcn-train-v2-20261118` theo sha của FREEZE.json, script tự kiểm sha từng file;
2. `pool` một lần (GPU 0);
3. smoke 3 câu cho từng reranker, dừng nếu thiếu dòng hoặc điểm không hữu hạn;
4. chạy đủ: zerank-2 trên cuda:0 song song Yuanbao-Reranker-4B trên cuda:1; xong hai bản 4B mới chạy
   bge-reranker-v2-m3 trên cuda:0 (không chạy chung GPU với model 4B để tránh tràn 15 GB của T4); có hạn giờ;
5. `score`, receipt và SHA256SUMS trong /kaggle/working/out.

    python scripts/build_select_reranker_kernel.py --commit HEAD --owner <tài khoản> --out <thư mục>
"""

from __future__ import annotations

import argparse
import ast
import base64
import hashlib
import json
import re
import subprocess
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
SCRIPT = "scripts/select_reranker_dev_b.py"
DATASET = "phctontrn/tlcn-train-v2-20261118"
SLUG = "tlcn-select-reranker-devb-r4"
ROOT_MODULES = (
    "labor_law_rag.indexing.sparse",
    "labor_law_rag.indexing.dense",
    "labor_law_rag.training.config",
    "labor_law_rag.training.dense",
    "labor_law_rag.retrieval.reranker",
    "labor_law_rag.retrieval.llm_reranker",
    "labor_law_rag.evaluation.train_mining",
)
RERANKERS = (
    ("zerank2", "zeroentropy/zerank-2-reranker", "cuda:0"),
    ("yuanbao4b", "Yuanbao-Search/Yuanbao-Reranker-4B", "cuda:1"),
    ("bge", "bge", "cuda:0"),
)
PACKAGES = (
    "transformers==4.57.6",
    "tokenizers==0.22.2",
    "sentence-transformers==5.7.0",
    "huggingface-hub==0.36.2",
    "pydantic==2.13.5",
    "pyyaml==6.0.3",
    "bm25s==0.3.11",
    "accelerate==1.15.0",
)
BUDGET_HOURS = 11.0

KERNEL = r'''"""Kernel chọn reranker trên dev_b của corpus r4 (dựng bởi scripts/build_select_reranker_kernel.py)."""

import base64, hashlib, io, json, os, subprocess, sys, tarfile, threading, time
from pathlib import Path

PAYLOAD = "__PAYLOAD__"
PAYLOAD_SHA = "__PAYLOAD_SHA__"
CODE_COMMIT = "__COMMIT__"
FREEZE_SHA256 = "__FREEZE__"
PACKAGES = __PACKAGES__
RERANKERS = __RERANKERS__
BUDGET_HOURS = __BUDGET__
SMOKE = 3
# Token mỗi lô khi encode corpus, như kernel đào ứng viên của Toàn (đã encode xong cùng corpus). Lượt 2 thử 8192
# vẫn tràn bộ nhớ vì nguyên nhân là JAX (xem env ở `job`), không phải kích thước lô.
POOL_BUDGET = 16384
OUT = Path("/kaggle/working/out")
CODE = Path("/kaggle/temp/code")
START = time.time()
STATE = {"phase": "START"}


def log(stage, **fields):
    line = json.dumps({"stage": stage, "elapsed_s": round(time.time() - START, 1), **fields}, ensure_ascii=False)
    print(line, flush=True)
    with (OUT / "progress.jsonl").open("a", encoding="utf-8") as sink:
        sink.write(line + "\n")


def heartbeat():
    while True:
        (OUT / "heartbeat.json").write_text(json.dumps({"t": time.time(), **STATE}))
        time.sleep(60)


def sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def find_root():
    for path in Path("/kaggle/input").rglob("FREEZE.json"):
        if sha(path) == FREEZE_SHA256:
            return path.parent
    raise SystemExit("không tìm thấy gói có FREEZE.json đúng sha")


def prepare():
    raw = base64.b64decode(PAYLOAD)
    if hashlib.sha256(raw).hexdigest() != PAYLOAD_SHA:
        raise SystemExit("payload lệch sha")
    CODE.mkdir(parents=True, exist_ok=True)
    with tarfile.open(fileobj=io.BytesIO(raw), mode="r:gz") as tar:
        tar.extractall(CODE, filter="data")
    subprocess.run([sys.executable, "-m", "pip", "install", "-q", *PACKAGES], check=True)
    freeze = subprocess.run([sys.executable, "-m", "pip", "freeze"], capture_output=True, text=True, check=True)
    (OUT / "pip_freeze.txt").write_text(freeze.stdout)


def job(*args, gpu=None, logfile):
    env = dict(
        os.environ,
        PYTHONPATH=str(CODE / "src"),
        PYTHONUNBUFFERED="1",
        TOKENIZERS_PARALLELISM="false",
        # Gợi ý của chính thông báo OOM ở lượt 1 (bộ nhớ ngoài bộ cấp phát PyTorch chiếm phần lớn GPU 0).
        PYTORCH_CUDA_ALLOC_CONF="expandable_segments:True",
        # Nguyên nhân OOM (lượt 2 đo được: còn 3,53/14,56 GB trước khi nạp BGE-M3, PyTorch chưa cấp gì):
        # bm25s 0.3.11 import jax.lax (bm25s/selection.py), ảnh Kaggle có jax 0.11.1 + plugin CUDA, và JAX mặc
        # định chiếm sẵn 75% bộ nhớ GPU. Giữ JAX trên CPU.
        JAX_PLATFORMS="cpu",
        XLA_PYTHON_CLIENT_PREALLOCATE="false",
    )
    cmd = [sys.executable, str(CODE / "scripts/select_reranker_dev_b.py"), *args]
    sink = open(OUT / logfile, "a", encoding="utf-8")
    return subprocess.Popen(cmd, env=env, stdout=sink, stderr=subprocess.STDOUT), sink


def run(*args, logfile):
    proc, sink = job(*args, logfile=logfile)
    code = proc.wait()
    sink.close()
    if code != 0:
        log("failed", args=list(args), code=code, tail=(OUT / logfile).read_text()[-3000:])
        raise SystemExit(f"bước lỗi: {args[0]} (mã {code})")


def rows(path):
    return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x.strip()] if path.exists() else []


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    threading.Thread(target=heartbeat, daemon=True).start()
    STATE["phase"] = "PREPARE"
    prepare()
    root = find_root()
    log("env", root=str(root), commit=CODE_COMMIT, payload_sha256=PAYLOAD_SHA)
    # Không khởi tạo CUDA ở tiến trình cha (lượt 1 làm vậy và tràn bộ nhớ GPU 0 ở bước pool): đọc GPU bằng nvidia-smi.
    gpus = subprocess.run(
        ["nvidia-smi", "--query-gpu=name,memory.total,memory.used", "--format=csv,noheader"],
        capture_output=True, text=True, check=True,
    ).stdout.strip().splitlines()
    log("gpus", count=len(gpus), info=gpus)
    if len(gpus) < 2:
        raise SystemExit("cần 2 GPU")
    common = ["--data-root", str(root), "--out", str(OUT)]
    STATE["phase"] = "POOL"
    run("pool", *common, "--budget", str(POOL_BUDGET), logfile="pool.log")
    STATE["phase"] = "SMOKE"
    for tag, model, device in RERANKERS:
        run("rerank", *common, "--model", model, "--tag", tag, "--device", device, "--limit", str(SMOKE), logfile=f"rerank_{tag}.log")
        got = rows(OUT / f"rerank_{tag}.jsonl")
        bad = [r["query_id"] for r in got if not all(isinstance(s, float) and s == s and abs(s) != float("inf") for s in r["scores"])]
        if len(got) != SMOKE or bad:
            raise SystemExit(f"smoke {tag} lỗi: {len(got)} dòng, điểm lỗi {bad}")
        log("smoke_ok", tag=tag, seconds=[r["seconds"] for r in got])
    STATE["phase"] = "FULL"
    deadline = START + BUDGET_HOURS * 3600 - 20 * 60
    llm = [r for r in RERANKERS if r[1] != "bge"]
    procs = [
        (tag, *job("rerank", *common, "--model", model, "--tag", tag, "--device", device, "--deadline", str(deadline), logfile=f"rerank_{tag}.log"))
        for tag, model, device in llm
    ]
    while any(p.poll() is None for _, p, _ in procs):
        STATE["done"] = {tag: len(rows(OUT / f"rerank_{tag}.jsonl")) for tag, _, _ in RERANKERS}
        log("full_progress", **STATE["done"])
        time.sleep(300)
    for tag, proc, sink in procs:
        sink.close()
        if proc.returncode != 0:
            log("failed", tag=tag, code=proc.returncode, tail=(OUT / f"rerank_{tag}.log").read_text()[-3000:])
            raise SystemExit(f"rerank {tag} lỗi")
    for tag, model, device in [r for r in RERANKERS if r[1] == "bge"]:
        run("rerank", *common, "--model", model, "--tag", tag, "--device", device, "--deadline", str(deadline + 15 * 60), logfile=f"rerank_{tag}.log")
    STATE["phase"] = "SCORE"
    run("score", *common, logfile="score.log")
    receipt = {
        "status": "COMPLETED",
        "code_commit": CODE_COMMIT,
        "payload_sha256": PAYLOAD_SHA,
        "freeze_sha256": FREEZE_SHA256,
        "rerankers": RERANKERS,
        "rows": {tag: len(rows(OUT / f"rerank_{tag}.jsonl")) for tag, _, _ in RERANKERS},
        "hours": round((time.time() - START) / 3600, 2),
    }
    (OUT / "receipt.json").write_text(json.dumps(receipt, indent=2, ensure_ascii=False))
    # Ghi dòng "done" vào progress.jsonl trước khi tính SHA256SUMS: lượt v3 (20/11) ghi sau nên
    # progress.jsonl lệch checksum đúng một dòng cuối.
    STATE["phase"] = "DONE"
    log("done", **receipt)
    sums = [f"{sha(p)}  {p.relative_to(OUT).as_posix()}" for p in sorted(OUT.rglob("*")) if p.is_file() and p.name not in ("SHA256SUMS", "heartbeat.json")]
    (OUT / "SHA256SUMS").write_text("\n".join(sums) + "\n")


if __name__ == "__main__":
    main()
'''


def import_closure(commit: str) -> list[str]:
    """File `src/labor_law_rag` mà SCRIPT và ROOT_MODULES import bắc cầu, đọc AST tại `commit`."""

    def show(path: str) -> str | None:
        result = subprocess.run(
            ["git", "show", f"{commit}:{path}"],
            cwd=REPO,
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=False,  # file không có ở commit thì trả None
        )
        return result.stdout if result.returncode == 0 else None

    def module_file(name: str) -> str | None:
        base = "src/" + name.replace(".", "/")
        for path in (f"{base}/__init__.py", f"{base}.py"):
            if show(path) is not None:
                return path
        return None

    def imports(text: str, package: str) -> set[str]:
        out = set()
        for node in ast.walk(ast.parse(text)):
            if isinstance(node, ast.Import):
                out |= {a.name for a in node.names}
            elif isinstance(node, ast.ImportFrom):
                if node.level:
                    parts = package.split(".")[: len(package.split(".")) - node.level + 1]
                    base = ".".join(parts + ([node.module] if node.module else []))
                else:
                    base = node.module or ""
                out |= {base} | {f"{base}.{a.name}" for a in node.names}
        return {m for m in out if m.split(".")[0] == "labor_law_rag"}

    seen: set[str] = set()
    todo = [(SCRIPT, "__main__")] + [(module_file(m), m) for m in ROOT_MODULES]
    while todo:
        path, name = todo.pop()
        if path is None or path in seen:
            continue
        seen.add(path)
        package = name if path.endswith("__init__.py") else name.rpartition(".")[0]
        for mod in imports(show(path), package):
            parts = mod.split(".")
            for i in range(1, len(parts) + 1):
                sub = ".".join(parts[:i])
                found = module_file(sub)
                if found is not None and found not in seen:
                    todo.append((found, sub))
    return sorted(seen)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--commit", default="HEAD")
    parser.add_argument("--owner", required=True)
    parser.add_argument("--out", required=True)
    args = parser.parse_args()
    commit = subprocess.run(
        ["git", "rev-parse", args.commit], cwd=REPO, capture_output=True, text=True, check=True
    ).stdout.strip()
    files = import_closure(commit)
    archive = subprocess.run(
        ["git", "archive", "--format=tar.gz", commit, *files],
        cwd=REPO,
        capture_output=True,
        check=True,
    ).stdout
    script = subprocess.run(
        ["git", "show", f"{commit}:{SCRIPT}"],
        cwd=REPO,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
    ).stdout
    found = re.search(r'^FREEZE_SHA256 = "([0-9a-f]{64})"$', script, re.MULTILINE)
    if found is None:
        raise SystemExit(f"không đọc được FREEZE_SHA256 trong {SCRIPT}")
    freeze = found.group(1)
    text = (
        KERNEL.replace("__PAYLOAD__", base64.b64encode(archive).decode())
        .replace("__PAYLOAD_SHA__", hashlib.sha256(archive).hexdigest())
        .replace("__COMMIT__", commit)
        .replace("__FREEZE__", freeze)
        .replace("__PACKAGES__", repr(list(PACKAGES)))
        .replace("__RERANKERS__", repr([list(r) for r in RERANKERS]))
        .replace("__BUDGET__", repr(BUDGET_HOURS))
    )
    if len(text.encode()) >= 1_000_000:
        raise SystemExit(f"kernel {len(text.encode())} byte, vượt giới hạn 1 MB")
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    (out / "kernel.py").write_text(text, encoding="utf-8", newline="\n")
    metadata = {
        "id": f"{args.owner}/{SLUG}",
        "title": SLUG.replace("-", " "),
        "code_file": "kernel.py",
        "language": "python",
        "kernel_type": "script",
        "is_private": True,
        "enable_gpu": True,
        "enable_internet": True,
        "dataset_sources": [DATASET],
        "kernel_sources": [],
        "competition_sources": [],
        "machine_shape": "NvidiaTeslaT4",
    }
    (out / "kernel-metadata.json").write_text(json.dumps(metadata, indent=2), encoding="utf-8")
    print(
        json.dumps(
            {
                "commit": commit,
                "files": len(files),
                "kernel_bytes": len(text.encode()),
                "payload_sha256": hashlib.sha256(archive).hexdigest(),
            }
        )
    )


if __name__ == "__main__":
    main()
