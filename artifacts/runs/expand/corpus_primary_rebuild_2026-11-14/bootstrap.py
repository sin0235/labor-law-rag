"""Giải nén và kiểm toàn bộ gói trước khi chạy; tách process build B0 khỏi runtime eval."""

import base64
import hashlib
import io
import json
import os
import subprocess
import sys
import tarfile
from pathlib import Path

MANIFEST_SHA256 = "__MANIFEST_SHA256__"
MODE = "__MODE__"
SYSTEMS = json.loads("__SYSTEMS_JSON__")
EXTRA_PAYLOAD = ""
EXTRA_SHA256 = ""
ROOT = Path("/home/sin235/Projects/TLCN")
OUT = Path("/kaggle/working/out")


def sha(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    hits = list(Path("/kaggle/input").rglob("PRIMARY_MANIFEST.json"))
    matches = [p for p in hits if sha(p) == MANIFEST_SHA256]
    if len(matches) != 1:
        raise ValueError(f"Cần đúng một manifest đã khóa, thấy {len(matches)}")
    package = matches[0].parent
    manifest = json.loads(matches[0].read_text())
    if ROOT.exists() and any(ROOT.iterdir()):
        raise ValueError("Thư mục project không trống")
    ROOT.mkdir(parents=True, exist_ok=True)
    for name, entry in manifest["files"].items():
        if sha(package / name) != entry["sha256"]:
            raise ValueError(f"Gói sai checksum: {name}")
        with tarfile.open(package / name) as archive:
            for member in archive.getmembers():
                if not member.isfile() and not member.isdir():
                    raise ValueError("Không cho phép link trong archive")
                target = (ROOT / member.name).resolve()
                if not target.is_relative_to(ROOT):
                    raise ValueError(f"Đường dẫn ngoài project: {member.name}")
            archive.extractall(ROOT, filter="data")
    for name, digest in manifest["extracted_sha256"].items():
        if sha(ROOT / name) != digest:
            raise ValueError(f"File sau giải nén sai checksum: {name}")
    if EXTRA_PAYLOAD:
        content = base64.b64decode(EXTRA_PAYLOAD)
        if hashlib.sha256(content).hexdigest() != EXTRA_SHA256:
            raise ValueError("Payload bổ sung sai checksum")
        with tarfile.open(fileobj=io.BytesIO(content)) as archive:
            for member in archive.getmembers():
                target = (ROOT / member.name).resolve()
                if not target.is_relative_to(ROOT) or not member.isfile() or target.exists():
                    raise ValueError(f"Payload ghi đè hoặc vượt project: {member.name}")
            archive.extractall(ROOT, filter="data")
    print(
        json.dumps(
            {
                "stage": "PACKAGE_VERIFIED",
                "files": len(manifest["extracted_sha256"]),
                "graph_input_hash_count": manifest["graph_input_hash_count"],
            }
        ),
        flush=True,
    )
    env = {
        **os.environ,
        "PRIMARY_MANIFEST_SHA256": MANIFEST_SHA256,
        "USE_TF": "0",
        "USE_FLAX": "0",
        "TOKENIZERS_PARALLELISM": "false",
        "XLA_PYTHON_CLIENT_PREALLOCATE": "false",
        "PRIMARY_EXTRA_SHA256": EXTRA_SHA256,
    }
    script = ROOT / "artifacts/runs/expand/corpus_primary_rebuild_2026-11-14/runtime.py"
    base = ["numpy==2.0.2", "bm25s==0.3.11", "sentence-transformers==5.7.0"]
    if MODE == "preflight":
        subprocess.run(
            [
                sys.executable,
                "-m",
                "pip",
                "install",
                "-q",
                *base,
                "transformers==4.57.1",
                "huggingface-hub>=0.34,<1.0",
                "FlagEmbedding==1.4.2",
            ],
            check=True,
        )
        subprocess.run([sys.executable, str(script), "b0-build"], check=True, env=env)
    elif MODE == "eval":
        expected = os.environ.get("PRIMARY_PREFLIGHT_SHA256", "__PREFLIGHT_SHA256__")
        receipt_candidates = list(Path("/kaggle/input").rglob("preflight_receipt.json"))
        local_receipt = script.with_name("preflight_receipt.json")
        if local_receipt.is_file():
            receipt_candidates.append(local_receipt)
        receipts = [p for p in receipt_candidates if sha(p) == expected]
        if len(receipts) != 1 or json.loads(receipts[0].read_text()).get("status") != "PASSED":
            raise ValueError("Thiếu preflight PASSED của đúng gói trước full eval")
        if json.loads(receipts[0].read_text())["package_manifest_sha256"] != MANIFEST_SHA256:
            raise ValueError("Preflight chạy gói khác")
        if "B0" in SYSTEMS:
            archive_path = receipts[0].parent / "b0_index.tar.gz"
            receipt = json.loads(receipts[0].read_text())
            if sha(archive_path) != receipt["files"]["b0_index.tar.gz"]:
                raise ValueError("B0 index khác preflight")
            with tarfile.open(archive_path) as archive:
                archive.extractall(ROOT, filter="data")
    subprocess.run(
        [
            sys.executable,
            "-m",
            "pip",
            "install",
            "-q",
            *base,
            "transformers==4.51.3",
            "huggingface-hub==0.30.2",
        ],
        check=True,
    )
    if MODE == "prepare":
        args = [sys.executable, str(script.with_name("prepare_data.py"))]
    elif MODE in ("preflight", "eval"):
        args = [sys.executable, str(script), "preflight" if MODE == "preflight" else "eval"]
    else:
        raise ValueError(f"Giai đoạn không hỗ trợ: {MODE}")
    if MODE == "eval":
        if script.with_name("evaluate_models.py").is_file():
            args = [sys.executable, str(script.with_name("evaluate_models.py"))]
        args += ["--systems", *SYSTEMS]
    subprocess.run(args, check=True, env=env)


if __name__ == "__main__":
    main()
