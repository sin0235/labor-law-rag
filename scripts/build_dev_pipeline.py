"""Dựng file dev pipeline cho khóa chọn checkpoint `pipeline_recall@10` (`training/pipeline_dev.py`).

Đầu vào là output kernel CPU `tlcn-dev-pipeline-precompute-v1`: với mỗi câu dev OFFICIAL, runtime C1 v49 chạy tại ngày
đăng Q&A và bị chặn ngay ở `weighted_rrf` để lấy ba kênh exact, dense (BGE-M3 gốc), BM25 và tập row eligible. Script
kiểm rồi ghi:
- kernel đọc đúng metadata index C1 v49 và cùng câu dev, ngày đăng với file pairs;
- ba câu SMOKE (mốc snapshot) cho danh sách trước rerank trùng lượt C1 đóng băng `results_b0_c1_q2_luna.jsonl`;
- gold dev theo đúng luật panel thống nhất của `score_replay.py`: câu chỉ được giữ khi mọi Điều gold gốc qua cổng
  `temporal_validity` tại ngày đăng; gold = gold gốc + overlay rebinding tầng TEXTUAL và DATE có trong corpus và qua
  cổng (gold chính thức Toàn chốt 13/11/2026).
Câu C1 không tới RRF xử lý như `score_replay.py`: lượt RUN_FAILURE không vào trung bình (liệt kê trong receipt);
lượt C1 dừng trước RRF (từ chối, ví dụ UNKNOWN_APPLICABILITY) vẫn tính, danh sách rỗng nên recall@10 = 0 với mọi dense.
Câu dev OFFICIAL có thể không có gold gốc mà chỉ có nhãn overlay (khác panel, nơi mọi câu có gold gốc); câu như vậy
vẫn giữ nếu gold chính thức sau cổng khác rỗng và được liệt kê; câu gold rỗng sau cổng bị loại và liệt kê.
"""

import argparse
import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(1, str(ROOT / "src"))

from labor_law_rag.evaluation.source_runtime import _retrieval_keys
from labor_law_rag.training.pipeline_dev import SCHEMA, text_sha256
from scripts.audit_eval_labels import METADATA, SNAPSHOT, rows
from scripts.score_version_panels import verified_articles

UNITS = ROOT / (
    "tmp/release_work/release10/corpus/data/processed/expand/2026-09-04/fair_eval_v48_data_repair/"
    "logical_units/logical_retrieval_units.jsonl"
)
UNITS_SHA256 = "03e73f258fbc2f534cf4f402f0d0c092935ad87cddc5f763ae4550a34571bbed"
LABELS = (
    ROOT / "data/processed/expand/evaluation/label_rebinding_2026-11-11_v1/rebound_labels.jsonl"
)
LABELS_SHA256_PREFIX = "3e99c3af"
FROZEN = ROOT / "artifacts/runs/expand/eval_luna_2026-11-07/results_b0_c1_q2_luna.jsonl"
TIERS = ("TEXTUAL", "DATE")


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def pairs_dev(path: Path) -> dict[str, dict]:
    out = {}
    for line in path.open(encoding="utf-8"):
        row = json.loads(line)
        if row["split"] == "dev" and row["origin"] == "OFFICIAL_QA":
            out[row["query_id"]] = row
    return out


def channel(hits: list[dict]) -> list[list]:
    return [[h["source_entity_id"], int(h["rank"])] for h in hits]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--kernel-out", type=Path, required=True)
    parser.add_argument(
        "--pairs", type=Path, required=True, help="file pairs có dev OFFICIAL của ô train"
    )
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()

    if sha(UNITS) != UNITS_SHA256:
        raise ValueError("File units khác index C1 v49 đã khóa")
    labels_sha = sha(LABELS)
    if not labels_sha.startswith(LABELS_SHA256_PREFIX):
        raise ValueError("Overlay rebinding khác bản gold chính thức 13/11")
    receipt = json.loads((args.kernel_out / "receipt.json").read_text(encoding="utf-8"))
    if receipt.get("status") != "FINISHED" or receipt["metadata_sha256"] != sha(METADATA):
        raise ValueError("Kernel chưa xong hoặc không đọc cùng metadata index C1 v49")
    metadata = rows(METADATA)
    unit_key = json.loads(
        (args.kernel_out / "article_key_by_unit.json").read_text(encoding="utf-8")
    )
    expected = _retrieval_keys(
        [
            {
                "stage": "RRF",
                "candidates": [
                    {"unit_id": r["unit_id"], "source_entity_id": r["source_entity_id"]}
                    for r in metadata
                ],
            }
        ],
        metadata,
    )["pre_rerank"]
    if unit_key != {r["unit_id"]: k for r, k in zip(metadata, expected, strict=True)}:
        raise ValueError("Khóa Điều theo unit của kernel khác _retrieval_keys cục bộ")

    channels = [json.loads(line) for line in (args.kernel_out / "dev_channels.jsonl").open()]
    if len({(r["group"], r["query_id"]) for r in channels}) != len(channels):
        raise ValueError("Kernel ghi trùng câu")

    # Parity: danh sách trước rerank của kernel với lượt C1 đóng băng (mốc snapshot).
    smoke = {r["query_id"]: r for r in channels if r["group"] == "SMOKE"}
    frozen = {}
    for line in FROZEN.open(encoding="utf-8"):
        row = json.loads(line)
        if row["system"] == "C1" and row["query_id"] in smoke:
            frozen[row["query_id"]] = row["retrieval"]["pre_rerank"]
    parity = []
    for qid, row in sorted(smoke.items()):
        if row["status"] != "CAPTURED" or qid not in frozen:
            raise ValueError(f"Câu SMOKE không đối chiếu được: {qid} {row['status']}")
        same = row["pre_rerank_keys"] == frozen[qid]
        parity.append({"query_id": qid, "legal_as_of": row["legal_as_of"], "identical": same})
        if not same:
            raise ValueError(f"Danh sách trước rerank khác lượt C1 đóng băng: {qid}")

    dev = pairs_dev(args.pairs)
    labels = {r["query_id"]: r for r in map(json.loads, LABELS.open(encoding="utf-8"))}
    runs = {r["query_id"]: r for r in channels if r["group"] == "DEV_OFFICIAL"}
    if set(runs) != set(dev):
        raise ValueError("Câu dev của kernel khác dev OFFICIAL của file pairs")
    statuses = {r["status"] for r in runs.values()}
    if statuses - {"CAPTURED", "ENDED_BEFORE_RRF", "RUN_FAILURE"}:
        raise ValueError(f"Trạng thái kernel lạ: {sorted(statuses)}")
    run_failures = [
        {"query_id": q, "error": r["error"]}
        for q, r in sorted(runs.items())
        if r["status"] == "RUN_FAILURE"
    ]
    ended = [
        {"query_id": q, "reason_code": r.get("reason_code")}
        for q, r in sorted(runs.items())
        if r["status"] == "ENDED_BEFORE_RRF"
    ]

    valid_at = verified_articles(metadata, rows(UNITS), SNAPSHOT)
    corpus_keys = {k for k in unit_key.values() if k is not None}
    queries, excluded, added, dropped_gate = [], [], 0, 0
    empty_gold, date_only = [], []
    for qid in sorted(dev):
        run, label = runs[qid], labels[qid]
        if run["status"] == "RUN_FAILURE":
            continue
        day = label["publication_date"]
        if run["legal_as_of"] != day:
            raise ValueError(f"Kernel chạy {qid} ở {run['legal_as_of']}, ngày đăng {day}")
        original = set(label["original_article_keys"])
        labelled = original | {
            item["article_key"]
            for item in label["added"]
            if item["tier"] in TIERS and item["in_corpus"]
        }
        positive_keys = {unit_key[u] for u in dev[qid]["positives"]} - {None}
        if not positive_keys or not positive_keys <= labelled:
            raise ValueError(f"Điều của positive dev {qid} ngoài gold gốc + overlay TEXTUAL/DATE")
        if not original <= corpus_keys:
            raise ValueError(f"Gold gốc của {qid} không có trong corpus")
        valid = valid_at(day)
        if not original <= valid:
            excluded.append(
                {"query_id": qid, "legal_as_of": day, "not_valid": sorted(original - valid)}
            )
            continue
        gold = set(original)
        for item in label["added"]:
            if item["tier"] in TIERS and item["in_corpus"]:
                if item["article_key"] in valid:
                    added += item["article_key"] not in gold
                    gold.add(item["article_key"])
                else:
                    dropped_gate += 1
        if not gold:
            empty_gold.append({"query_id": qid, "legal_as_of": day})
            continue
        if not original:
            date_only.append(qid)
        captured = run["status"] == "CAPTURED"
        queries.append(
            {
                "query_id": qid,
                "text_sha256": text_sha256(dev[qid]["query"]),
                "legal_as_of": day,
                "eligible_row_ids": run["eligible_row_ids"] if captured else [],
                "exact": channel(run["exact"]) if captured else [],
                "bm25": channel(run["bm25"]) if captured else [],
                "gold": sorted(gold),
                "base_dense": [h["source_entity_id"] for h in run["dense"]] if captured else [],
                "base_pre_rerank_keys": run["pre_rerank_keys"] if captured else [],
            }
        )
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(
        json.dumps(
            {"schema": SCHEMA, "unit_article_key": unit_key, "queries": queries},
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    kept = {q["query_id"] for q in queries}
    report = {
        "output": args.out.name,
        "output_sha256": sha(args.out),
        "queries": len(queries),
        "excluded_gate": excluded,
        "excluded_run_failure": run_failures,
        "excluded_empty_gold": empty_gold,
        "gold_only_from_overlay": date_only,
        "ended_before_rrf_scored_zero": [e for e in ended if e["query_id"] in kept],
        "gold_pairs_original": sum(
            len(labels[q["query_id"]]["original_article_keys"]) for q in queries
        ),
        "gold_pairs": sum(len(q["gold"]) for q in queries),
        "overlay_added": added,
        "overlay_dropped_gate": dropped_gate,
        "smoke_parity": parity,
        "inputs_sha256": {
            "pairs": sha(args.pairs),
            "labels": labels_sha,
            "metadata": receipt["metadata_sha256"],
            "units": UNITS_SHA256,
            "kernel_dev_channels": sha(args.kernel_out / "dev_channels.jsonl"),
            "kernel_receipt": sha(args.kernel_out / "receipt.json"),
        },
        "kernel_receipt": receipt,
        "builder_sha256": sha(Path(__file__)),
        "responsible": "Trần Phúc Toàn",
    }
    receipt_path = args.out.with_name(args.out.stem + ".receipt.json")
    receipt_path.write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(json.dumps({k: report[k] for k in report if k != "kernel_receipt"}, ensure_ascii=False))


if __name__ == "__main__":
    main()
