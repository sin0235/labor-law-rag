"""Wrapper Kaggle: lọc false negative cho candidates_qsplit_synall_v3.jsonl bằng fnfilter.py (cùng thư mục dataset phụ)."""

import subprocess
import sys
from pathlib import Path

UNITS_SUFFIX = "fair_eval_v48_data_repair/logical_units/logical_retrieval_units.jsonl"


def find(name, suffix=None):
    hits = [p for p in Path("/kaggle/input").rglob(Path(name).name) if p.is_file()]
    if suffix:
        hits = [p for p in hits if str(p).endswith(suffix)]
    if len(hits) != 1:
        raise FileNotFoundError(f"{name}: {hits}")
    return hits[0]


subprocess.run(
    [
        sys.executable,
        str(find("fnfilter.py", "tlcn-p1-qsplit-v3-20261112/fnfilter.py")),
        "--candidates",
        str(find("candidates_qsplit_synall_v3.jsonl")),
        "--units",
        str(find("logical_retrieval_units.jsonl", UNITS_SUFFIX)),
        "--output-dir",
        "/kaggle/working/out",
    ],
    check=True,
)
