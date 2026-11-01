"""Chiếu results.jsonl thô của kernel eval_full sang checkpoint cấp Điều cho score_version_panels.py.

Kernel lưu nguyên output của retrieve() trong trường `retrieval`; scorer cần `retrieval.pre_rerank`,
`retrieval.post_rerank` (khóa Điều) và `result` (query_plan, status). Dùng đúng phép chiếu của
scripts.evaluate_retrieval_only; dòng RUN_FAILURE giữ nguyên với checkpoint rỗng.
"""

import argparse
import json
from pathlib import Path

from scripts.evaluate_retrieval_only import project_checkpoint


def read_rows(path):
    return [json.loads(line) for line in Path(path).open(encoding="utf-8") if line.strip()]


def project(rows, metadata):
    out = []
    for row in rows:
        row = dict(row)
        if row["run_status"] == "COMPLETED":
            row["result"], row["retrieval"] = project_checkpoint(
                row["retrieval"], metadata[row["system"]]
            )
        else:
            row["retrieval"] = {"pre_rerank": [], "post_rerank": []}
        out.append(row)
    return out


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--results", type=Path, required=True)
    parser.add_argument("--b0-metadata", type=Path, required=True)
    parser.add_argument("--c1-metadata", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    metadata = {"B0": read_rows(args.b0_metadata), "C1": read_rows(args.c1_metadata)}
    rows = project(read_rows(args.results), metadata)
    with args.output.open("x", encoding="utf-8") as stream:
        for row in rows:
            stream.write(json.dumps(row, ensure_ascii=False) + "\n")
    failed = sum(r["run_status"] != "COMPLETED" for r in rows)
    print(json.dumps({"rows": len(rows), "run_failure": failed}))


if __name__ == "__main__":
    main()
