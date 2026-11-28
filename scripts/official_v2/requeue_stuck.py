"""Canh các kernel Kaggle: kernel nào ở trạng thái QUEUED quá `--max-queued` giây thì xóa và đẩy lại (25/11/2026).

Theo yêu cầu của Trần Phúc Toàn: không để kernel treo hàng đợi. Mỗi kernel có thư mục đã dựng sẵn (kernel-metadata.json có `id` là
<owner>/<slug>); token lấy từ ~/.kaggle/access_tokenN theo `--owners` (tên:số), không in ra. Mỗi kernel đẩy lại tối đa `--max-retries` lần
để không lặp vô hạn khi hàng đợi thật sự dài. Kernel RUNNING, COMPLETE, ERROR không bị đụng. Dừng khi mọi kernel đã RUNNING/COMPLETE/ERROR
hoặc hết số lần thử.
  python requeue_stuck.py --kernels kernel/a kernel/b --owners minh0810:5 mefixbugswith:4 --log requeue.log
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import time
from pathlib import Path


def run(token_file: Path, *args: str, cwd: Path | None = None) -> str:
    env = {**os.environ, "KAGGLE_API_TOKEN": token_file.read_text().strip()}
    out = subprocess.run(
        ["kaggle", *args], env=env, cwd=cwd, capture_output=True, text=True, check=False
    )
    return (out.stdout + out.stderr).strip()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--kernels", nargs="+", type=Path, required=True)
    parser.add_argument("--owners", nargs="+", required=True, help="tên:số của access_tokenN")
    parser.add_argument("--max-queued", type=int, default=300)
    parser.add_argument("--max-retries", type=int, default=6)
    parser.add_argument("--every", type=int, default=60)
    parser.add_argument("--log", type=Path, required=True)
    args = parser.parse_args()
    tokens = {
        n: Path.home() / ".kaggle" / f"access_token{i}"
        for n, _, i in (o.partition(":") for o in args.owners)
    }
    items = []
    for d in args.kernels:
        kid = json.loads((d / "kernel-metadata.json").read_text("utf-8"))["id"]
        items.append(
            {
                "dir": d,
                "id": kid,
                "token": tokens[kid.split("/")[0]],
                "since": None,
                "retries": 0,
                "done": False,
            }
        )

    def log(msg: str) -> None:
        line = f"{time.strftime('%H:%M:%S')} {msg}"
        print(line, flush=True)
        with args.log.open("a", encoding="utf-8") as f:
            f.write(line + "\n")

    while not all(i["done"] for i in items):
        for i in items:
            if i["done"]:
                continue
            status = run(i["token"], "kernels", "status", i["id"]).rsplit(".", 1)[-1].strip('"')
            if status != "QUEUED":
                i["since"] = None
                if status in ("RUNNING", "COMPLETE", "ERROR", "CANCEL_ACKNOWLEDGED"):
                    i["done"] = True
                    log(f"{i['id']} {status}: không canh nữa")
                continue
            now = time.time()
            i["since"] = i["since"] or now
            if now - i["since"] < args.max_queued:
                continue
            if i["retries"] >= args.max_retries:
                i["done"] = True
                log(f"{i['id']} QUEUED quá {args.max_retries} lần đẩy lại: dừng canh")
                continue
            log(
                f"{i['id']} QUEUED {int(now - i['since'])}s: xóa và đẩy lại (lần {i['retries'] + 1})"
            )
            log(
                "  xóa: "
                + run(i["token"], "kernels", "delete", "-y", i["id"]).splitlines()[-1][:160]
            )
            time.sleep(5)
            log(
                "  đẩy: "
                + run(i["token"], "kernels", "push", "-p", ".", cwd=i["dir"]).splitlines()[-1][:160]
            )
            i["retries"] += 1
            i["since"] = None
        time.sleep(args.every)


if __name__ == "__main__":
    main()
