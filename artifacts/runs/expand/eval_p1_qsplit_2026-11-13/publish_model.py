"""Đăng best checkpoint đã tải từ kernel train lên HF private; credential chỉ đọc ở tiến trình local.

Ghi model_publication.json cạnh thư mục input; kernel eval nhúng receipt này và bind checkpoint theo sha256.
"""

import argparse
import hashlib
import json
from pathlib import Path

from huggingface_hub import HfApi


def sha(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--input", type=Path, required=True, help="thư mục chứa run/best và run/last"
    )
    parser.add_argument("--repo", required=True)
    parser.add_argument("--source-kernel", required=True)
    args = parser.parse_args()
    source = args.input / "run/best"
    state_path = args.input / "run/last/trainer_state.json"
    if list(args.input.rglob("*.kaggle-partial")):
        raise ValueError("Tải checkpoint chưa xong")
    state = json.loads(state_path.read_text())
    step = state["best"]["step"]
    files = {
        str(p.relative_to(source)): {"sha256": sha(p), "bytes": p.stat().st_size}
        for p in sorted(source.rglob("*"))
        if p.is_file()
    }
    if "model.safetensors" not in files:
        raise ValueError("Thiếu model.safetensors")
    api = HfApi(token=(Path.home() / ".cache/huggingface/token").read_text().strip())
    api.create_repo(args.repo, private=True, exist_ok=True)
    info = api.upload_folder(
        repo_id=args.repo,
        folder_path=source,
        commit_message=f"Lưu best bước {step} của {args.source_kernel} để eval panel 143",
        allow_patterns=list(files),
    )
    remote = api.model_info(args.repo, revision=info.oid, files_metadata=True)
    weights = next(s for s in remote.siblings if s.rfilename == "model.safetensors")
    if not remote.private or weights.lfs.sha256 != files["model.safetensors"]["sha256"]:
        raise ValueError("HF model không khớp best checkpoint")
    receipt = {
        "status": "VERIFIED",
        "model": {"name": args.repo, "revision": info.oid},
        "step": step,
        "best_metric": state["best"],
        "source_kernel": args.source_kernel,
        "training_state_sha256": sha(state_path),
        "files": files,
        "private": True,
        "responsible_person": "Trần Phúc Toàn",
    }
    out = args.input.parent / "model_publication.json"
    out.write_text(json.dumps(receipt, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps({"status": "VERIFIED", "model": receipt["model"], "step": step}), flush=True)


if __name__ == "__main__":
    main()
