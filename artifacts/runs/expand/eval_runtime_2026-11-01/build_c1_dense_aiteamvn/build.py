"""Dựng bundle C1 v49 đầy đủ với dense của AITeamVN/Vietnamese_Embedding (mốc C1-AITeamVN, không train).

Giống build_c1_dense/build.py nhưng bundle bind model nên phải prepare lại metadata và BM25 với model này,
rồi mới complete dense. Xuất cả bundle (metadata, sparse, dense, provision_manifest.json).

Input: dataset `vn-labor-law-rag-c1-v49` (corpus/ ở trạng thái PREPARED: metadata + BM25; runtime/code là
snapshot code theo commit). Chép đúng các file nguồn ra đường dẫn tuyệt đối mà provision_manifest.json đã ghi
(để không sửa manifest), gọi complete_provision_indexes, rồi xuất dense/ và provision_manifest.json mới.
Log giai đoạn, heartbeat và receipt nằm trong /kaggle/working/out; lỗi được ghi failure_receipt, không nuốt.
"""

import hashlib
import json
import shutil
import subprocess
import sys
import threading
import time
import traceback
from pathlib import Path

PACKAGES = [
    "numpy==2.0.2",
    "bm25s==0.3.11",
    "transformers==4.51.3",
    "sentence-transformers==5.7.0",
    "huggingface-hub==0.30.2",
]
MODEL = {
    "name": "AITeamVN/Vietnamese_Embedding",
    "revision": "dea33aa1ab339f38d66ae0a40e6c40e0a9249568",
}
BASE_MODEL = {"name": "BAAI/bge-m3", "revision": "5617a9f61b028005a4858fdac845db406aefb181"}
METADATA_SHA = "8d561bb1a29bbb1b2a5e92f97b84123501c35ea4b4ef42f42e97ee2be9762b1b"
INDEX = "artifacts/indexes/expand/fair_eval_v48_data_repair/c1"
CORPUS = "data/processed/expand/2026-09-04/fair_eval_v48_data_repair"
OUT = Path("/kaggle/working/out")
STARTED = time.monotonic()


def sha(path):
    digest = hashlib.sha256()
    with open(path, "rb") as stream:
        for block in iter(lambda: stream.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def log(stage, **fields):
    event = {"stage": stage, "elapsed_s": round(time.monotonic() - STARTED), **fields}
    print(json.dumps(event, ensure_ascii=False), flush=True)
    with (OUT / "progress.jsonl").open("a", encoding="utf-8") as stream:
        stream.write(json.dumps(event, ensure_ascii=False) + "\n")


def find_root():
    hits = [
        p.parent.parent
        for p in Path("/kaggle/input").rglob("MANIFEST.json")
        if p.parent.name == "corpus"
    ]
    if len(hits) != 1 or not (hits[0] / "runtime/code/src").is_dir():
        raise FileNotFoundError(f"không xác định được gói dữ liệu: {hits}")
    return hits[0]


def stage_sources(root, manifest):
    """Đặt nguồn tại đúng path đã ghi trong manifest, kiểm sha256 trước và sau khi chép."""
    placed = {}
    for name, src_rel in (
        ("logical_retrieval_units.jsonl", f"{CORPUS}/logical_units/logical_retrieval_units.jsonl"),
        ("run.json", f"{CORPUS}/logical_units/run.json"),
        ("catalog.json", f"{CORPUS}/catalog/expanded.json"),
    ):
        entry = manifest["source"][name]
        source = root / "corpus" / src_rel
        if sha(source) != entry["sha256"]:
            raise ValueError(f"nguồn lệch checksum manifest: {name}")
        target = Path(entry["path"])
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, target)
        if sha(target) != entry["sha256"]:
            raise ValueError(f"chép lệch checksum: {name}")
        placed[name] = target
    return placed


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    stop = threading.Event()
    state = {"phase": "START"}

    def heartbeat():
        while not stop.wait(60):
            (OUT / "heartbeat.json").write_text(
                json.dumps({**state, "elapsed_s": round(time.monotonic() - STARTED)})
            )

    threading.Thread(target=heartbeat, daemon=True).start()
    try:
        state["phase"] = "INSTALL"
        log("install", packages=PACKAGES)
        subprocess.run([sys.executable, "-m", "pip", "install", "-q", *PACKAGES], check=True)
        root = find_root()
        sys.path.insert(0, str(root / "runtime/code/src"))
        import torch

        if not torch.cuda.is_available():
            raise RuntimeError("dựng dense chỉ chạy trên Kaggle GPU")
        log("env", gpu=torch.cuda.get_device_name(0), torch=torch.__version__)

        from labor_law_rag.indexing.provision import (
            complete_provision_indexes,
            prepare_provision_indexes,
        )

        state["phase"] = "STAGE_INPUTS"
        index_src = root / "corpus" / INDEX
        manifest = json.loads((index_src / "provision_manifest.json").read_text(encoding="utf-8"))
        if manifest["status"] != "PREPARED" or manifest["model"] != BASE_MODEL:
            raise ValueError("bundle không ở trạng thái PREPARED hoặc khác model đã khóa")
        placed = stage_sources(root, manifest)
        # Manifest các channel ghi path tuyệt đối của bundle; thư mục làm việc phải trùng đúng path đó.
        sparse = json.loads((index_src / "sparse/sparse_manifest.json").read_text(encoding="utf-8"))
        work = Path(sparse["inputs"]["metadata_index_manifest.json"]["path"]).parent.parent
        if not work.as_posix().endswith(INDEX) or not work.is_relative_to("/kaggle/temp"):
            raise ValueError(f"path bundle ngoài dự kiến: {work}")
        prepare_provision_indexes(
            placed["logical_retrieval_units.jsonl"],
            placed["catalog.json"],
            work,
            model_revision=MODEL["revision"],
            model_name=MODEL["name"],
        )
        if sha(work / "metadata/metadata.jsonl") != METADATA_SHA:
            raise ValueError("metadata.jsonl lệch snapshot C1 v49")

        state["phase"] = "ENCODE"
        log("encode_start", units=manifest["counts"]["units"])
        bundle = complete_provision_indexes(
            placed["logical_retrieval_units.jsonl"],
            placed["catalog.json"],
            work,
            model_revision=MODEL["revision"],
            model_name=MODEL["name"],
        )
        log("encode_done", status=bundle["status"], counts=bundle["counts"])
        if bundle["status"] != "SUCCEEDED":
            raise RuntimeError(f"bundle không SUCCEEDED: {bundle['status']}")

        state["phase"] = "EXPORT"
        export = OUT / "c1_dense"
        shutil.copytree(work, export)
        files = {
            str(p.relative_to(export)): {"sha256": sha(p), "bytes": p.stat().st_size}
            for p in sorted(export.rglob("*"))
            if p.is_file()
        }
        (OUT / "completion_receipt.json").write_text(
            json.dumps(
                {
                    "status": "FINISHED",
                    "model": MODEL,
                    "counts": bundle["counts"],
                    "units_sha256": manifest["source"]["logical_retrieval_units.jsonl"]["sha256"],
                    "metadata_sha256": METADATA_SHA,
                    "code_sha256": sha(__file__),
                    "package_freeze_sha256": sha(root / "FREEZE.json"),
                    "runtime": {"torch": torch.__version__, "gpu": torch.cuda.get_device_name(0)},
                    "files": files,
                    "elapsed_s": round(time.monotonic() - STARTED),
                    "responsible_person": "Trần Phúc Toàn",
                },
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )
        state["phase"] = "FINISHED"
        log("finished")
    except Exception as error:
        (OUT / "failure_receipt.json").write_text(
            json.dumps(
                {
                    "status": "FAILED",
                    "phase": state["phase"],
                    "error_type": type(error).__name__,
                    "error": str(error),
                    "traceback": traceback.format_exc()[-6000:],
                },
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )
        raise
    finally:
        stop.set()


if __name__ == "__main__":
    main()
