"""Chọn seed có thể sinh N_TEMP (identity có version khác chữ, t = valid_from) từ seeds.jsonl đã dựng.

Cùng điều kiện với build_candidates (tm.temp_query_time trên positive đầu tiên), nên câu sinh thêm từ các seed
này đều có query_time và N_TEMP khi vào build_candidates. Không chứa query hay gold.
"""

import argparse
import hashlib
import json
from collections import Counter
from pathlib import Path

from labor_law_rag.evaluation import train_mining as tm

HERE = Path(__file__).resolve().parent
UNITS_SHA = "03e73f258fbc2f534cf4f402f0d0c092935ad87cddc5f763ae4550a34571bbed"
META_SHA = "8d561bb1a29bbb1b2a5e92f97b84123501c35ea4b4ef42f42e97ee2be9762b1b"


def rows(path):
    return [json.loads(line) for line in open(path, encoding="utf-8") if line.strip()]


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def main():
    parser = argparse.ArgumentParser()
    for name in ("units", "metadata", "graph-edges"):
        parser.add_argument(f"--{name}", type=Path, required=True)
    args = parser.parse_args()
    if sha(args.units) != UNITS_SHA or sha(args.metadata) != META_SHA:
        raise ValueError("Units/metadata không khớp snapshot C1 v49")
    view = tm.build_view(rows(args.units), rows(args.metadata), rows(args.graph_edges))
    seeds = [
        s for s in rows(HERE / "seeds/seeds.jsonl") if tm.temp_query_time(view, s["unit_ids"][0])
    ]
    out = HERE / "seeds_ntemp"
    out.mkdir(exist_ok=True)
    payload = "".join(json.dumps(s, ensure_ascii=False, sort_keys=True) + "\n" for s in seeds)
    (out / "seeds_ntemp.jsonl").write_text(payload, encoding="utf-8")
    (out / "dataset-metadata.json").write_text(
        json.dumps(
            {
                "title": "TLCN synth seeds ntemp",
                "id": "llllluuuuu/tlcn-synth-seeds-ntemp-2026-11-01",
                "licenses": [{"name": "other"}],
            },
            indent=1,
        )
    )
    print(
        json.dumps(
            {"seeds": len(seeds), "unit_ids_per_seed": Counter(len(s["unit_ids"]) for s in seeds)}
        )
    )


if __name__ == "__main__":
    main()
