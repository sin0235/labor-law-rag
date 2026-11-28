"""Theo dõi kernel rerank trên Kaggle, tải output khi xong và đẩy kernel chờ lên tài khoản có slot (25/11/2026).

Mỗi vòng: đọc trạng thái các kernel theo dõi; kernel COMPLETE chưa tải thì tải file kết quả (`--file-pattern`) vào `output_<slug>/`;
kernel ERROR chỉ ghi log. Kernel chờ (`--pending`, thư mục build đã có) được đẩy lên tài khoản đầu tiên trong `--owners` có dưới 2 phiên
(theo trạng thái các kernel theo dõi) và còn quota GPU hơn `--min-quota` giờ; bản sao dùng id mới, bản chờ cũ ở tài khoản khác bị xóa sau khi
bản mới đã được nhận. Thoát khi mọi kernel trong `--exit-when` đã COMPLETE và tải xong (hoặc ERROR), hoặc quá `--max-hours`.
Token lấy từ ~/.kaggle/access_tokenN theo `--owners` (tên:số), không in ra.
  python watch_dispatch.py --base DIR --track owner/slug ... --pending slug@owner_hiện_tại ... --owners luphuc:1 minh0810:5 n2min43:6 \
      --exit-when owner/slug ... --log watch.log
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import time
from pathlib import Path

ACTIVE = ("QUEUED", "RUNNING")


def kaggle(token: Path, *args: str, cwd: Path | None = None) -> str:
    env = {**os.environ, "KAGGLE_API_TOKEN": token.read_text().strip()}
    done = subprocess.run(
        ["kaggle", *args],
        env=env,
        cwd=cwd,
        capture_output=True,
        text=True,
        timeout=600,
        check=False,
    )
    return (done.stdout + done.stderr).strip()


def status(token: Path, kernel: str) -> str:
    out = kaggle(token, "kernels", "status", kernel)
    match = re.search(r"KernelWorkerStatus\.(\w+)", out)
    return match.group(1) if match else "UNKNOWN"


def gpu_remaining(token: Path) -> float:
    for line in kaggle(token, "quota").splitlines():
        if line.startswith("GPU"):
            return float(line.split()[2].rstrip("h"))
    return 0.0


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--base", type=Path, required=True, help="thư mục chứa kernel/ và nơi ghi output_<slug>/"
    )
    parser.add_argument(
        "--track",
        nargs="+",
        default=[],
        help="owner/slug đang chạy hoặc chờ, theo dõi và tải khi xong",
    )
    parser.add_argument(
        "--pending",
        nargs="*",
        default=[],
        help="slug@owner: kernel đang chờ ở owner đó, thư mục build kernel/<slug>",
    )
    parser.add_argument(
        "--owners", nargs="+", required=True, help="tên:số của access_tokenN, theo thứ tự ưu tiên"
    )
    parser.add_argument(
        "--exit-when", nargs="+", default=[], help="owner/slug: thoát khi mọi kernel này xong"
    )
    parser.add_argument(
        "--file-pattern", default=r"(scores_w.*\.jsonl|progress\.jsonl|rerank\.log|.*\.log)"
    )
    parser.add_argument("--min-quota", type=float, default=0.5)
    parser.add_argument("--every", type=int, default=300)
    parser.add_argument("--max-hours", type=float, default=14)
    parser.add_argument("--log", type=Path, required=True)
    args = parser.parse_args()
    tokens = {
        n: Path.home() / ".kaggle" / f"access_token{i}"
        for n, _, i in (o.partition(":") for o in args.owners)
    }
    # token của chủ kernel đang chờ (có thể ngoài --owners)
    extra = {
        "mefixbugswith": 4,
        "luphuc": 1,
        "minh0810": 5,
        "n2min43": 6,
        "llllluuuuu": 3,
        "phctontrn": 2,
    }
    for name, idx in extra.items():
        tokens.setdefault(name, Path.home() / ".kaggle" / f"access_token{idx}")
    tracked = dict.fromkeys(args.track, "UNKNOWN")
    downloaded: set[str] = set()
    pending = {}
    for item in args.pending:
        slug, _, owner = item.partition("@")
        pending[slug] = owner
        tracked[f"{owner}/{slug}"] = "UNKNOWN"
    started = time.time()

    def log(msg: str) -> None:
        line = f"{time.strftime('%H:%M:%S')} {msg}"
        print(line, flush=True)
        with args.log.open("a", encoding="utf-8") as sink:
            sink.write(line + "\n")

    while True:
        for kernel in list(tracked):
            owner, slug = kernel.split("/")
            new = status(tokens[owner], kernel)
            if new != tracked[kernel]:
                log(f"{kernel}: {tracked[kernel]} -> {new}")
            tracked[kernel] = new
            if new == "COMPLETE" and kernel not in downloaded:
                out = args.base / f"output_{slug}"
                out.mkdir(parents=True, exist_ok=True)
                kaggle(
                    tokens[owner],
                    "kernels",
                    "output",
                    kernel,
                    "-p",
                    str(out),
                    "--file-pattern",
                    args.file_pattern,
                )
                files = sorted(p.name for p in out.rglob("*") if p.is_file())
                downloaded.add(kernel)
                log(f"{kernel}: đã tải {len(files)} tệp vào {out.name}")
        # đẩy kernel chờ lên tài khoản có slot
        for slug, current in list(pending.items()):
            for name, token in tokens.items():
                if name not in {o.partition(":")[0] for o in args.owners}:
                    continue
                busy = sum(
                    1 for k, s in tracked.items() if k.startswith(name + "/") and s in ACTIVE
                )
                if busy >= 2 or gpu_remaining(token) < args.min_quota:
                    continue
                src = args.base / "kernel" / slug
                dst = args.base / "kernel" / f"{slug}-{name}"
                if dst.exists():
                    shutil.rmtree(dst)
                shutil.copytree(src, dst)
                meta = json.loads((dst / "kernel-metadata.json").read_text("utf-8"))
                meta["id"] = f"{name}/{slug}"
                (dst / "kernel-metadata.json").write_text(
                    json.dumps(meta, indent=2, ensure_ascii=False), "utf-8"
                )
                result = kaggle(token, "kernels", "push", "-p", ".", cwd=dst).splitlines()[-1][:140]
                log(f"đẩy {slug} lên {name}: {result}")
                if "successfully pushed" in result:
                    tracked[f"{name}/{slug}"] = "QUEUED"
                    if current != name:
                        log(
                            f"xóa bản chờ {current}/{slug}: "
                            + kaggle(
                                tokens[current], "kernels", "delete", "-y", f"{current}/{slug}"
                            ).splitlines()[-1][:100]
                        )
                        tracked.pop(f"{current}/{slug}", None)
                    del pending[slug]
                    break
        done = args.exit_when and all(
            tracked.get(k) in ("COMPLETE", "ERROR")
            and (tracked.get(k) == "ERROR" or k in downloaded)
            for k in args.exit_when
        )
        if done:
            log("mọi kernel trong --exit-when đã xong: thoát")
            break
        if time.time() - started > args.max_hours * 3600:
            log("quá thời gian tối đa: thoát")
            break
        time.sleep(args.every)


if __name__ == "__main__":
    main()
