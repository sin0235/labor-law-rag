"""Đẩy các kernel Kaggle đã dựng sẵn ngay khi tài khoản có quyền đọc dữ liệu và còn chỗ phiên GPU (25/11/2026).

Mỗi vòng thử `kaggle kernels push` cho từng kernel chưa đẩy; lỗi "Maximum batch GPU session count" hoặc không có quyền đọc dataset thì để vòng sau.
Dừng khi mọi kernel đã đẩy. Trạng thái ở `--state`. Token lấy từ ~/.kaggle/access_tokenN theo `--owners` (tên:số), không in ra.
  python push_when_ready.py --kernels kernel/a kernel/b --owners luphuc:1 minh0810:5 --state state.json
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import time
from pathlib import Path


def push(folder: Path, token: str) -> tuple[bool, str]:
    done = subprocess.run(
        ["kaggle", "kernels", "push", "-p", str(folder)],
        env=dict(os.environ, KAGGLE_API_TOKEN=token),
        capture_output=True,
        text=True,
        timeout=300,
        check=False,
    )
    text = (done.stdout + done.stderr).strip().replace("\n", " ")
    return "successfully pushed" in text, text[-160:]


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--kernels", nargs="+", type=Path, required=True)
    p.add_argument("--owners", nargs="+", required=True, help="tên:số của access_tokenN")
    p.add_argument("--state", type=Path, required=True)
    p.add_argument("--every", type=int, default=300)
    p.add_argument("--max-hours", type=float, default=12)
    args = p.parse_args()
    tokens = {
        n: (Path.home() / f".kaggle/access_token{i}").read_text().strip()
        for n, _, i in (o.partition(":") for o in args.owners)
    }
    state = json.loads(args.state.read_text()) if args.state.exists() else {}
    end = time.time() + args.max_hours * 3600
    while time.time() < end:
        for folder in args.kernels:
            meta = json.loads((folder / "kernel-metadata.json").read_text())
            slug = meta["id"]
            if state.get(slug, {}).get("pushed"):
                continue
            ok, tail = push(folder, tokens[slug.split("/")[0]])
            state[slug] = {"pushed": ok, "last": time.strftime("%H:%M"), "tail": tail}
            print(
                time.strftime("%H:%M:%S"),
                slug,
                "ĐÃ ĐẨY" if ok else "chờ: " + tail[-100:],
                flush=True,
            )
            args.state.write_text(json.dumps(state, ensure_ascii=False, indent=1))
        if all(
            state.get(json.loads((f / "kernel-metadata.json").read_text())["id"], {}).get("pushed")
            for f in args.kernels
        ):
            print("xong: mọi kernel đã đẩy", flush=True)
            return
        time.sleep(args.every)


if __name__ == "__main__":
    main()
