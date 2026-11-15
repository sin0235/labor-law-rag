"""Đối chiếu positive bằng unit ID và nguyên văn; giữ split đã khóa, chưa đào negative."""

import json
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from prepare_release import CORPUS, ROOT, sha, write_json

OLD = (
    ROOT
    / "tmp/release_work/release10/corpus/data/processed/expand/2026-09-04/fair_eval_v48_data_repair/logical_units/logical_retrieval_units.jsonl"
)
PAIRS = (
    ROOT
    / "data/processed/expand/training/train_pairs_2026-11-14_qsplit_v4_extfix/train_pairs_qsplit_mixall_v4.jsonl"
)
OUT = ROOT / "data/processed/expand/training/rebuild_2026-11-14_v1"


def rows(path):
    with path.open() as handle:
        return [json.loads(line) for line in handle if line.strip()]


def main():
    old = {u["unit_id"]: u for u in rows(OLD)}
    new_path = CORPUS / "logical_units/logical_retrieval_units.jsonl"
    new = {u["unit_id"]: u for u in rows(new_path)}
    seeds, excluded = [], []
    source = rows(PAIRS)
    assert len({r["query_id"] for r in source}) == len(source)
    panel = json.loads((ROOT / "configs/evaluation/panel_unified_143_2026-11-13.json").read_text())
    panel_ids = {q["query_id"] for q in panel["queries"]}
    for row in source:
        assert row["query_id"] not in panel_ids, "Câu panel lọt vào train/dev"
        missing = [
            u for u in row["positives"] if u not in new or old[u]["text_raw"] != new[u]["text_raw"]
        ]
        if missing:
            if row["split"] != "train":
                raise ValueError(f"Không tự thu hẹp dev: {row['query_id']}")
            excluded.append(
                {
                    "query_id": row["query_id"],
                    "origin": row["origin"],
                    "reason": "POSITIVE_NOT_BYTE_IDENTICAL_IN_NEW_CORPUS",
                    "missing": [
                        {
                            "unit_id": u,
                            "source_entity_id": old[u]["source_entity_id"],
                            "provenance": old[u]["provenance"],
                        }
                        for u in missing
                    ],
                }
            )
            continue
        seeds.append({k: v for k, v in row.items() if k != "negatives"})
    OUT.mkdir(parents=True, exist_ok=True)
    target = OUT / "seeds.jsonl"
    payload = "".join(json.dumps(r, ensure_ascii=False, sort_keys=True) + "\n" for r in seeds)
    if target.exists() and target.read_text() != payload:
        raise ValueError("Không ghi đè seeds đã khóa")
    target.write_text(payload)
    write_json(
        OUT / "seed_receipt.json",
        {
            "namespace": "expand",
            "status": "POSITIVES_VERIFIED_NEGATIVES_PENDING",
            "responsible_person": "Trần Phúc Toàn",
            "inputs_sha256": {
                "source_pairs": sha(PAIRS),
                "old_units": sha(OLD),
                "new_units": sha(new_path),
            },
            "outputs_sha256": {"seeds.jsonl": sha(target)},
            "counts": dict(Counter(f"{r['split']}/{r['origin']}" for r in seeds)),
            "excluded_train_queries": excluded,
            "split_policy": "Giữ split từng query; không thêm câu benchmark; không sinh synthetic mới.",
            "negative_policy": "Đào lại N_LEX/N_STRUCT, loại biểu mẫu và lọc false negative; N_DENSE đào trong trainer.",
            "label_strength": "WEAK_TRAIN_LABEL",
        },
    )
    print(
        json.dumps(
            {
                "seeds": len(seeds),
                "excluded_train": len(excluded),
                "counts": dict(Counter(f"{r['split']}/{r['origin']}" for r in seeds)),
            }
        )
    )


if __name__ == "__main__":
    main()
