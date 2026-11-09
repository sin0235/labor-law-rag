"""Đăng bản best đã tải lên HF private; credential chỉ đọc ở tiến trình local."""

import json
from pathlib import Path

from huggingface_hub import HfApi

from replay import sha

ROOT = Path(__file__).resolve().parent
MODEL = "sin0235/tlcn-p1-bge-m3-luna-v4-s11-step754"


def main():
    source = ROOT / "publish_input/run/best"
    download = json.loads((ROOT / "download_receipt.json").read_text())
    state_path = ROOT.parent / "resume_r4_output/run/last/trainer_state.json"
    state = json.loads(state_path.read_text())
    if (download["status"] != "VERIFIED" or download["step"] != 754
            or state["status"] != "EARLY_STOPPED" or state["best"]["step"] != 754):
        raise ValueError("Input không phải best 754 của V4 đã dừng")
    for name, entry in download["files"].items():
        if sha(source / name) != entry["sha256"]:
            raise ValueError(f"Model tải về đã đổi: {name}")
    if list(source.rglob("*.kaggle-partial")):
        raise ValueError("Tải checkpoint chưa xong")
    api = HfApi(token=(Path.home() / ".cache/huggingface/token").read_text().strip())
    api.create_repo(MODEL, private=True, exist_ok=True)
    info = api.upload_folder(repo_id=MODEL, folder_path=source,
                             commit_message="Lưu best V4 seed 11 bước 754 để eval C1 v49",
                             allow_patterns=list(download["files"]))
    remote = api.model_info(MODEL, revision=info.oid, files_metadata=True)
    weights = next(s for s in remote.siblings if s.rfilename == "model.safetensors")
    if not remote.private or weights.lfs.sha256 != download["files"]["model.safetensors"]["sha256"]:
        raise ValueError("HF model không khớp best checkpoint")
    receipt = {"status": "VERIFIED", "model": {"name": MODEL, "revision": info.oid},
               "step": 754, "source_kernel": download["source_kernel"],
               "training_state_sha256": sha(state_path), "training_resume_key": state["resume_key"],
               "files": download["files"], "private": True,
               "responsible_person": "Trần Phúc Toàn"}
    (ROOT / "support/model_publication.json").write_text(json.dumps(receipt, ensure_ascii=False, indent=2))
    print(json.dumps({"status": "VERIFIED", "model": receipt["model"]}), flush=True)


if __name__ == "__main__":
    main()
