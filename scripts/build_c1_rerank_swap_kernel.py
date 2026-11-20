"""Dựng thư mục kernel Kaggle cho lượt chính thức đổi reranker (xem `scripts/run_c1_rerank_swap_kaggle.py`).

Mỗi hệ một kernel tự chứa: `kernel.py` mang payload (code `src` của cây làm việc, config graph, runner, file
parity) dạng base64 kèm sha256; dữ liệu lấy từ gói `phctontrn/tlcn-rebuild-20261114-pkg` (kiểm manifest đã khóa).
Không đẩy kernel; chỉ ghi thư mục để người chạy tự `kaggle kernels push`.

    python scripts/build_c1_rerank_swap_kernel.py --refs <thư mục file parity> --out <thư mục kernels> \
        --owner <tài khoản Kaggle>
"""

import argparse
import base64
import hashlib
import io
import json
import subprocess
import tarfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
MANIFEST_SHA256 = "6db5bd8e8ca7f629ef1fbb630ed944a5731d6a00af355bcf076c34485f21508a"
PACKAGE = "phctontrn/tlcn-rebuild-20261114-pkg"
REFS = ("seed200_expected.json", "zerank2_smoke_scores.json", "gd1000_expected_pool.json")
REF_SHA256 = {
    "seed200_expected.json": "7de1d59d6e20244f97a7ae99217fd6cc1afdcab344149ae537d80e6638715740"
}
KERNELS = {
    "C1-GD1000-ZR2": "tlcn-c1-gd1000-zr2",
    "C1-SEED200-ZR2": "tlcn-c1-seed200-zr2",
}
EXTRA = ("configs/retrieval/c1_full_graph_dense1000.json", "configs/retrieval/c1_full.json")
RUNNER = "scripts/run_c1_rerank_swap_kaggle.py"

KERNEL_TEMPLATE = r'''"""Kernel lượt chính thức __SYSTEM__ (đổi reranker zerank-2): kiểm gói rebuild, phủ src, smoke, 2 shard, merge."""

import base64
import hashlib
import io
import json
import os
import shutil
import subprocess
import sys
import tarfile
import threading
import time
from pathlib import Path

SYSTEM = "__SYSTEM__"
MANIFEST_SHA256 = "__MANIFEST__"
PAYLOAD = "__PAYLOAD__"
PAYLOAD_SHA256 = "__PAYLOAD_SHA__"
GIT_HEAD = "__GIT_HEAD__"
ROOT = Path("/home/sin235/Projects/TLCN")
WORK = Path("/kaggle/working/rs_payload")
OUT = Path("/kaggle/working/out")
DEADLINE_H = 11.4
T0 = time.time()
STATE = {"system": SYSTEM, "stage": "start", "started_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}


def sha(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def safe_extract(archive, dest):
    for member in archive.getmembers():
        if not member.isfile() and not member.isdir():
            raise ValueError("Không cho phép link trong archive")
        if not (dest / member.name).resolve().is_relative_to(dest.resolve()):
            raise ValueError(f"Đường dẫn ngoài đích: {member.name}")
    archive.extractall(dest, filter="data")


def log(msg):
    line = f"[{time.strftime('%H:%M:%S', time.gmtime())}] {msg}"
    print(line, flush=True)
    with (OUT / "kernel.log").open("a") as sink:
        sink.write(line + "\n")


def heartbeat():
    while True:
        progress = {}
        for part in sorted(OUT.glob("*/progress.jsonl")):
            lines = part.read_text().splitlines()
            progress[part.parent.name] = json.loads(lines[-1]) if lines else None
        (OUT / "kernel_heartbeat.json").write_text(json.dumps(
            {**STATE, "elapsed_h": round((time.time() - T0) / 3600, 3), "progress": progress},
            ensure_ascii=False, indent=1, default=str))
        time.sleep(60)


def prepare():
    hits = [p for p in Path("/kaggle/input").rglob("PRIMARY_MANIFEST.json") if sha(p) == MANIFEST_SHA256]
    if len(hits) != 1:
        raise ValueError(f"Cần đúng một manifest đã khóa, thấy {len(hits)}")
    package, manifest = hits[0].parent, json.loads(hits[0].read_text())
    if ROOT.exists() and any(ROOT.iterdir()):
        raise ValueError("Thư mục project không trống")
    ROOT.mkdir(parents=True, exist_ok=True)
    for name, entry in manifest["files"].items():
        if sha(package / name) != entry["sha256"]:
            raise ValueError(f"Gói sai checksum: {name}")
        with tarfile.open(package / name) as archive:
            safe_extract(archive, ROOT)
    for name, digest in manifest["extracted_sha256"].items():
        if sha(ROOT / name) != digest:
            raise ValueError(f"File sau giải nén sai checksum: {name}")
    content = base64.b64decode(PAYLOAD)
    if hashlib.sha256(content).hexdigest() != PAYLOAD_SHA256:
        raise ValueError("Payload sai checksum")
    WORK.mkdir(parents=True, exist_ok=True)
    with tarfile.open(fileobj=io.BytesIO(content), mode="r:gz") as archive:
        safe_extract(archive, WORK)
    sums = json.loads((WORK / "payload_sha256.json").read_text())
    for name, digest in sums.items():
        if sha(WORK / name) != digest:
            raise ValueError(f"Thành phần payload sai checksum: {name}")
    # Phủ toàn bộ src của cây làm việc lên code trong gói rồi kiểm mọi .py khớp đúng manifest.
    tree = json.loads((WORK / "tree_sha256.json").read_text())
    for name in tree:
        if (WORK / "tree" / name).exists():
            (ROOT / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(WORK / "tree" / name, ROOT / name)
    for name in [n for n in tree if not n.startswith("src/labor_law_rag/")]:
        if sha(ROOT / name) != tree[name]:
            raise ValueError(f"file phụ sau khi phủ khác manifest: {name}")
    actual = {
        str(p.relative_to(ROOT)): sha(p)
        for p in (ROOT / "src/labor_law_rag").rglob("*.py")
        if "__pycache__" not in p.parts
    }
    py_tree = {k: v for k, v in tree.items() if k.startswith("src/labor_law_rag/")}
    if actual != py_tree:
        raise ValueError("src/labor_law_rag sau khi phủ khác manifest")
    log(f"PACKAGE_VERIFIED files={len(manifest['extracted_sha256'])} overlay={len(tree)} git_head={GIT_HEAD}")
    subprocess.run(
        [sys.executable, "-m", "pip", "install", "-q", "numpy==2.0.2", "bm25s==0.3.11",
         "sentence-transformers==5.7.0", "transformers==4.51.3", "huggingface-hub==0.30.2", "accelerate"],
        check=True,
    )
    freeze = subprocess.run([sys.executable, "-m", "pip", "freeze"], capture_output=True, text=True, check=True)
    (OUT / "pip_freeze.txt").write_text(freeze.stdout)
    from huggingface_hub import snapshot_download

    snapshot_download("zeroentropy/zerank-2-reranker", revision="5eae30d5ee3c6b2df2ef6d723bde45172d761c4c",
                      allow_patterns=["*.json", "*.safetensors", "*.txt", "*.model", "*.jinja"])
    log("zerank-2 đã tải")


def env(stage_dir, gpu):
    return {
        **os.environ,
        "PRIMARY_MANIFEST_SHA256": MANIFEST_SHA256,
        "PRIMARY_OUT": str(stage_dir),
        "RS_PAYLOAD": str(WORK),
        "RS_CODE_SHA256": PAYLOAD_SHA256,
        "RS_GIT_HEAD": GIT_HEAD,
        "CUDA_VISIBLE_DEVICES": str(gpu),
        "OMP_NUM_THREADS": "2",
        "MKL_NUM_THREADS": "2",
        "USE_TF": "0",
        "USE_FLAX": "0",
        "TOKENIZERS_PARALLELISM": "false",
        "PYTHONUNBUFFERED": "1",
        "PYTHONPATH": f"{ROOT}:{ROOT / 'src'}",
    }


def launch(stage, gpu):
    stage_dir = OUT / stage.replace("/", "of")
    stage_dir.mkdir(parents=True, exist_ok=True)
    sink = (stage_dir / "stdout.log").open("w")
    cmd = [sys.executable, str(WORK / "run_c1_rerank_swap_kaggle.py"), "--system", SYSTEM, "eval", "--stage", stage]
    return subprocess.Popen(cmd, stdout=sink, stderr=subprocess.STDOUT, cwd=ROOT, env=env(stage_dir, gpu)), sink


def wait_all(procs):
    deadline = T0 + DEADLINE_H * 3600
    while any(p.poll() is None for p, _ in procs):
        if time.time() > deadline:
            log("hết giờ, dừng các shard")
            for p, _ in procs:
                if p.poll() is None:
                    p.terminate()
            STATE["deadline_hit"] = True
            break
        time.sleep(30)
    for p, sink in procs:
        p.wait()
        sink.close()
    return [p.returncode for p, _ in procs]


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    threading.Thread(target=heartbeat, daemon=True).start()
    try:
        STATE["stage"] = "prepare"
        prepare()
        STATE["stage"] = "smoke"
        codes = wait_all([launch("smoke", 0)])
        log(f"smoke exit {codes}")
        if codes != [0]:
            raise RuntimeError("smoke không đạt; xem out/smoke")
        STATE["stage"] = "shards"
        codes = wait_all([launch("0/2", 0), launch("1/2", 1)])
        log(f"shard exit {codes}")
        if codes != [0, 0]:
            raise RuntimeError("shard lỗi hoặc hết giờ; kết quả từng dòng vẫn giữ trong out/0of2, out/1of2")
        STATE["stage"] = "merge"
        final = OUT / "final"
        subprocess.run(
            [sys.executable, str(WORK / "run_c1_rerank_swap_kaggle.py"), "--system", SYSTEM, "merge",
             "--parts", str(OUT / "smoke"), str(OUT / "0of2"), str(OUT / "1of2"), "--out", str(final)],
            check=True, cwd=ROOT, env=env(final, 0),
        )
        lines = [f"{sha(p)}  {p.name}" for p in sorted(final.iterdir()) if p.is_file() and p.name != "SHA256SUMS"]
        (final / "SHA256SUMS").write_text("\n".join(lines) + "\n")
        STATE["stage"] = "done"
        log(f"hoàn tất sau {(time.time() - T0) / 3600:.2f} giờ")
    except BaseException as error:
        STATE["stage"] = "failed"
        STATE["error"] = str(error)[:2000]
        log(f"LỖI: {error}")
        raise
    finally:
        (OUT / "kernel_final.json").write_text(json.dumps(
            {**STATE, "elapsed_h": round((time.time() - T0) / 3600, 3)}, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
'''


def lf_bytes(path: Path) -> bytes:
    return path.read_bytes().replace(b"\r\n", b"\n")


def build_payload(refs: Path, base: Path) -> tuple[bytes, str]:
    """Manifest gồm mọi .py của cây làm việc; chỉ nhúng file khác bản trong gói (`base` = gói đã giải nén)."""
    files: dict[str, bytes] = {}
    tree: dict[str, str] = {}
    names = [
        path.relative_to(REPO).as_posix()
        for path in sorted((REPO / "src/labor_law_rag").rglob("*.py"))
        if "__pycache__" not in path.parts
    ]
    for name in [*names, *EXTRA]:
        data = lf_bytes(REPO / name)
        tree[name] = hashlib.sha256(data).hexdigest()
        if not (base / name).exists() or lf_bytes(base / name) != data:
            files[f"tree/{name}"] = data
    print(f"overlay {sum(k.startswith('tree/') for k in files)}/{len(tree)} file")
    files["run_c1_rerank_swap_kaggle.py"] = lf_bytes(REPO / RUNNER)
    for name in REFS:
        files[name] = (refs / name).read_bytes()
        want = REF_SHA256.get(name)
        if want and hashlib.sha256(files[name]).hexdigest() != want:
            raise SystemExit(f"{name} khác bản đã khóa")
    files["tree_sha256.json"] = json.dumps(tree, sort_keys=True, indent=1).encode()
    sums = {
        name: hashlib.sha256(data).hexdigest()
        for name, data in files.items()
        if not name.startswith("tree/")
    }
    files["payload_sha256.json"] = json.dumps(sums, sort_keys=True, indent=1).encode()
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz", format=tarfile.PAX_FORMAT) as archive:
        for name, data in sorted(files.items()):
            info = tarfile.TarInfo(name)
            info.size = len(data)
            info.mtime = 0
            archive.addfile(info, io.BytesIO(data))
    content = buffer.getvalue()
    return content, hashlib.sha256(content).hexdigest()


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--refs", required=True)
    parser.add_argument("--out", required=True)
    parser.add_argument("--owner", required=True)
    parser.add_argument(
        "--base", required=True, help="gói rebuild đã giải nén, để chỉ nhúng file khác"
    )
    args = parser.parse_args()
    content, digest = build_payload(Path(args.refs), Path(args.base))
    head = subprocess.run(
        ["git", "rev-parse", "HEAD"], capture_output=True, text=True, check=True, cwd=REPO
    )
    dirty = subprocess.run(
        ["git", "status", "--porcelain", "src", "configs/retrieval", RUNNER],
        capture_output=True,
        text=True,
        check=True,
        cwd=REPO,
    ).stdout.strip()
    git_head = head.stdout.strip() + ("+dirty" if dirty else "")
    for system, slug in KERNELS.items():
        source = (
            KERNEL_TEMPLATE.replace("__SYSTEM__", system)
            .replace("__MANIFEST__", MANIFEST_SHA256)
            .replace("__PAYLOAD_SHA__", digest)
            .replace("__GIT_HEAD__", git_head)
            .replace("__PAYLOAD__", base64.b64encode(content).decode())
        )
        out = Path(args.out) / slug
        out.mkdir(parents=True, exist_ok=True)
        (out / "kernel.py").write_text(source, encoding="utf-8", newline="\n")
        meta = {
            "id": f"{args.owner}/{slug}",
            "title": slug,
            "code_file": "kernel.py",
            "language": "python",
            "kernel_type": "script",
            "is_private": True,
            "enable_gpu": True,
            "enable_internet": True,
            "dataset_sources": [PACKAGE],
            "competition_sources": [],
            "kernel_sources": [],
        }
        (out / "kernel-metadata.json").write_text(json.dumps(meta, indent=1), encoding="utf-8")
        size = (out / "kernel.py").stat().st_size
        print(f"{slug}: kernel.py {size} byte, payload sha {digest[:12]}, git {git_head}")
        if size >= 1_000_000:
            raise SystemExit("kernel.py vượt giới hạn 1 MB của Kaggle")


if __name__ == "__main__":
    main()
