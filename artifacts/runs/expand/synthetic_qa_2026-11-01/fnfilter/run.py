"""Wrapper Kaggle: tìm input bằng rglob rồi chạy fnfilter.py (cùng thư mục code) trên GPU."""

import subprocess
import sys
from pathlib import Path


def find(name):
    hits = list(Path("/kaggle/input").rglob(name))
    if len(hits) != 1:
        raise FileNotFoundError(f"{name}: {hits}")
    return hits[0]


code = find("fnfilter.py")
subprocess.run(
    [
        sys.executable,
        str(code),
        "--candidates",
        str(find("candidates.jsonl")),
        "--units",
        str(find("logical_retrieval_units.jsonl")),
        "--output-dir",
        "/kaggle/working/out",
    ],
    check=True,
)
