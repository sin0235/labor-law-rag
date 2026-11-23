"""Đóng gói dữ liệu và dựng notebook Colab chạy embedding corpus v2 và đánh giá (dev, test, test_indist, ALQAC) trên GPU.

Chạy từ gốc repo: python scripts/official_v2/make_colab_pack.py
Đầu ra: pack_v2_eval.tar.gz, SHA256SUMS, run_v2_embed_eval_colab.ipynb (cùng thư mục). Chép gói lên Drive
MyDrive/TLCN/colab_v2_eval_2026-11-18/ rồi mở notebook trong VS Code hoặc Colab.
"""

import hashlib
import json
import tarfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "artifacts/runs/expand/colab_v2_eval_2026-11-18"
V2 = ROOT / "data/processed/official_v2/2026-11-18"
EXT = ROOT / "data/processed/official_v2/external_alqac_2026-11-18"
MODELS = [  # (tên, id, revision đã xác minh 18/11/2026, tiền tố truy vấn, tiền tố tài liệu)
    ("bge-m3", "BAAI/bge-m3", "5617a9f61b028005a4858fdac845db406aefb181", "", ""),
    (
        "aiteamvn",
        "AITeamVN/Vietnamese_Embedding",
        "dea33aa1ab339f38d66ae0a40e6c40e0a9249568",
        "",
        "",
    ),
    (
        "qwen3-0.6b",
        "Qwen/Qwen3-Embedding-0.6B",
        "97b0c614be4d77ee51c0cef4e5f07c00f9eb65b3",
        "Instruct: Given a Vietnamese legal question, retrieve the legal articles that answer it\nQuery: ",
        "",
    ),
    (
        "harrier-0.6b",
        "microsoft/harrier-oss-v1-0.6b",
        "f9b9dc8d367d443f2479d27aa5d8d2850c0774ee",
        "Instruct: Given a Vietnamese legal question, retrieve the legal articles that answer it\nQuery: ",
        "",
    ),
    (
        "mE5-large",
        "intfloat/multilingual-e5-large",
        "3d7cfbdacd47fdda877c5cd8a79fbcc4f2a574f3",
        "query: ",
        "passage: ",
    ),
]


def pack() -> str:
    path = OUT / "pack_v2_eval.tar.gz"
    with tarfile.open(path, "w:gz") as tar:
        for name in ("units.jsonl", "relations.jsonl"):
            tar.add(V2 / name, arcname=f"v2/{name}")
        tar.add(V2 / "index", arcname="v2/index")
        for name in ("dev", "test", "test_indist"):
            tar.add(V2 / "datasets" / f"{name}.jsonl", arcname=f"v2/datasets/{name}.jsonl")
        tar.add(EXT, arcname="external_alqac")
        for script in ("embed_units.py", "eval_retrieval.py", "eval_external.py"):
            tar.add(ROOT / "scripts/official_v2" / script, arcname=f"code/scripts/{script}")
        tar.add(
            ROOT / "src/labor_law_rag/__init__.py", arcname="code/src/labor_law_rag/__init__.py"
        )
        for f in sorted((ROOT / "src/labor_law_rag/official").glob("*.py")):
            tar.add(f, arcname=f"code/src/labor_law_rag/official/{f.name}")
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    (OUT / "SHA256SUMS").write_text(f"{digest}  pack_v2_eval.tar.gz\n", encoding="utf-8")
    return digest


def cell(kind: str, source: str) -> dict:
    base = {"cell_type": kind, "metadata": {}, "source": source.splitlines(keepends=True)}
    return base | ({"outputs": [], "execution_count": None} if kind == "code" else {})


def notebook(digest: str) -> None:
    models = json.dumps(MODELS, ensure_ascii=False, indent=1)
    cells = [
        cell(
            "markdown",
            "# Embedding corpus v2 và đánh giá truy hồi (GPU)\n\nChạy từng ô theo thứ tự. Kết quả và embedding được sao lưu lên Drive sau mỗi model; chạy lại cùng ô thì tiếp tục từ shard đã có.\n",
        ),
        cell(
            "code",
            f'''from google.colab import drive
drive.mount("/content/drive")
import hashlib, os, subprocess
DRIVE = "/content/drive/MyDrive/TLCN/colab_v2_eval_2026-11-18"
PACK = f"{{DRIVE}}/pack_v2_eval.tar.gz"
EXPECT = "{digest}"
h = hashlib.sha256()
with open(PACK, "rb") as f:
    for block in iter(lambda: f.read(1 << 20), b""):
        h.update(block)
assert h.hexdigest() == EXPECT, "gói trên Drive không khớp gói đã dựng"
os.makedirs("/content/work", exist_ok=True)
subprocess.run(["tar", "xzf", PACK, "-C", "/content/work"], check=True)
print("đã giải nén", os.listdir("/content/work"))
''',
        ),
        cell(
            "code",
            """!pip install -q "sentence-transformers>=5" bm25s
import torch
print("GPU:", torch.cuda.get_device_name(0) if torch.cuda.is_available() else "KHÔNG CÓ GPU")
assert torch.cuda.is_available()
""",
        ),
        cell(
            "code",
            f'''import json, os, subprocess, sys, shutil
MODELS = json.loads(r"""{models}""")
W = "/content/work"
ENV = dict(os.environ, PYTHONPATH=f"{{W}}/code/src")
OUT = f"{{DRIVE}}/out"
os.makedirs(OUT, exist_ok=True)

def run(cmd, log=None):
    print("$", " ".join(cmd)[:200], flush=True)
    proc = subprocess.run(cmd, env=ENV, capture_output=True, text=True)
    print(proc.stdout[-1500:])
    if proc.returncode:
        print(proc.stderr[-3000:])
        raise SystemExit(proc.returncode)
    if log:
        open(log, "w").write(proc.stdout)

for name, model_id, rev, qprefix, dprefix in MODELS:
    emb = f"/content/emb/{{name}}"
    done = f"{{OUT}}/{{name}}/emb_done"
    os.makedirs(f"{{OUT}}/{{name}}", exist_ok=True)
    if os.path.exists(f"{{OUT}}/{{name}}/retrieval_v2.txt"):
        print("bỏ qua", name, "(đã có kết quả)")
        continue
    # 1) Embedding corpus v2 (lưu shard; sao lưu lên Drive để phiên sau không mất)
    if os.path.isdir(f"{{OUT}}/{{name}}/emb"):
        shutil.copytree(f"{{OUT}}/{{name}}/emb", emb, dirs_exist_ok=True)
    run(["python", f"{{W}}/code/scripts/embed_units.py", "--units", f"{{W}}/v2/units.jsonl", "--out", emb,
         "--model", model_id, "--revision", rev, "--max-len", "512", "--query-prefix", qprefix, "--doc-prefix", dprefix])
    shutil.copytree(emb, f"{{OUT}}/{{name}}/emb", dirs_exist_ok=True)
    # 2) Đánh giá dev, test, test_indist (BM25, dense, lai, kèm mở rộng đồ thị)
    run(["python", f"{{W}}/code/scripts/eval_retrieval.py", "--root", f"{{W}}/v2", "--emb", emb, "--model", model_id,
         "--revision", rev, "--query-prefix", qprefix, "--graph-docs", "20"], log=f"{{OUT}}/{{name}}/retrieval_v2.txt")
''',
        ),
        cell(
            "code",
            """# 3) Bộ ngoài ALQAC (BM25, từng model, lai) kèm khoảng tin cậy
names = [m[0] for m in MODELS]
run(["python", f"{W}/code/scripts/eval_external.py", "--data", f"{W}/external_alqac", "--out", f"{OUT}/external_alqac",
     "--models", *names, "--device", "cuda"])
print(open(f"{OUT}/external_alqac/results.json").read()[:3000])
""",
        ),
    ]
    nb = {
        "cells": cells,
        "metadata": {
            "kernelspec": {"display_name": "Python 3", "language": "python", "name": "python3"},
            "accelerator": "GPU",
        },
        "nbformat": 4,
        "nbformat_minor": 5,
    }
    (OUT / "run_v2_embed_eval_colab.ipynb").write_text(
        json.dumps(nb, ensure_ascii=False, indent=1), encoding="utf-8"
    )


if __name__ == "__main__":
    digest = pack()
    notebook(digest)
    print("sha256 gói:", digest)
