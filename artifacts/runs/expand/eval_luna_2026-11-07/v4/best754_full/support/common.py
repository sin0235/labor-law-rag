"""Nạp checkpoint best từ input Kaggle, bind với bản HF có checksum giống hệt."""

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

from replay import sha

HERE = Path(__file__).resolve().parent


def publication():
    receipt = json.loads((HERE / "model_publication.json").read_text())
    if receipt["status"] != "VERIFIED" or receipt["step"] != 754:
        raise ValueError("Checkpoint chưa có receipt HF đã xác minh bước 754")
    return receipt


def cache_model(prefetch=()):
    receipt = publication()
    hits = [p.parent for p in Path("/kaggle/input").rglob("model.safetensors")
            if p.parent.name in {"best", "tlcn-v4-step754-model"}]
    if len(hits) != 1:
        raise ValueError(f"Cần đúng một best model từ kernel nguồn: {len(hits)}")
    source = hits[0]
    root = Path("/kaggle/temp/hf/hub")
    folder = root / ("models--" + receipt["model"]["name"].replace("/", "--"))
    target = folder / "snapshots" / receipt["model"]["revision"]
    target.mkdir(parents=True, exist_ok=True)
    for name, entry in receipt["files"].items():
        path = source / name
        if not path.is_file() or sha(path) != entry["sha256"]:
            raise ValueError(f"Best checkpoint không khớp HF receipt: {name}")
        dest = target / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        if not dest.exists():
            # Input Kaggle chỉ đọc; liên kết giữ đúng bytes và không nhân đôi trọng số.
            dest.symlink_to(path)
    (folder / "refs").mkdir(exist_ok=True)
    (folder / "refs/main").write_text(receipt["model"]["revision"])
    env = {"HF_HOME": str(root.parent), "HF_HUB_CACHE": str(root)}
    for name, revision, patterns in prefetch:
        child = {**os.environ, **env}
        child.pop("HF_HUB_OFFLINE", None)
        child.pop("TRANSFORMERS_OFFLINE", None)
        subprocess.run([sys.executable, "-c",
                        "import json,sys;from huggingface_hub import snapshot_download;"
                        "snapshot_download(sys.argv[1],revision=sys.argv[2],"
                        "allow_patterns=json.loads(sys.argv[3]))",
                        name, revision, json.dumps(patterns)], check=True, env=child)
    os.environ.update(env, HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1")
    return target
