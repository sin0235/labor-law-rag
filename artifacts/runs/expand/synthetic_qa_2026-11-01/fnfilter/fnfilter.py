"""Lọc false negative bằng BGE-M3 zero-shot (cùng revision với C1 v49) và xuất train_pairs.jsonl theo hợp đồng M1.

Negative bị loại nếu cosine(query, negative) >= RATIO * max cosine(query, positive) (TopK-PercPos 95% của
NV-Retriever). N_TEMP được miễn: nó cố ý gần trùng chữ với positive, và tính hợp lệ đến từ interval VERIFIED
chứ không từ điểm thấp; nếu lọc thì mọi N_TEMP đều bị loại (mẫu 01/11/2026: 4/4). Sau lọc giữ tối đa
KEEP[type] negative mỗi loại theo thứ tự mining (BM25 giảm dần). Câu không còn negative vẫn ghi ra với
negatives rỗng; trainer bỏ khỏi loss theo proposal (mẫu thiếu negative không tham gia loss).
Kèm train_pairs_dpr.jsonl cho cột "negative kiểu DPR" của lưới 2 x 2 (proposal 2.4.5): cùng câu, cùng positive,
negative chỉ là KEEP["N_LEX"] N_LEX đầu bảng BM25 sau mask, không lọc false negative, không N_STRUCT/N_TEMP.
Chạy trên Kaggle GPU; local chỉ dùng --limit nhỏ để smoke test.
"""

import argparse
import hashlib
import json
import time
from collections import Counter
from pathlib import Path

MODEL = {"name": "BAAI/bge-m3", "revision": "5617a9f61b028005a4858fdac845db406aefb181"}
RATIO = 0.95
# Ngưỡng riêng theo loại (mặc định RATIO). N_DENSE: láng giềng dense hầu hết vượt hoặc sát positive, nên 0,95 chỉ còn
# ~0,6 negative/câu; 1,0 chỉ loại negative vượt positive (xem --ratio-dense).
RATIO_BY_TYPE = {}
DENSE_RATIO = RATIO  # ngưỡng riêng cho N_DENSE; mặc định bằng RATIO, ghi đè bằng --dense-ratio
KEEP = {"N_LEX": 3, "N_STRUCT": 2, "N_TEMP": 2, "N_DENSE": 3}
DPR_N_LEX = 3  # cột DPR của lưới 2 x 2 cố định, không đổi theo --keep
FIELDS = ("query_id", "query", "query_time", "split", "family_id", "origin", "positives")


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def rows(path):
    return [json.loads(line) for line in open(path, encoding="utf-8") if line.strip()]


def log(stage, **fields):
    print(
        json.dumps({"t": time.strftime("%H:%M:%S"), "stage": stage, **fields}, ensure_ascii=False),
        flush=True,
    )


def select(candidate, scores):
    """scores: unit_id -> cosine với query. Trả negative đã lọc và số bị loại."""
    best = max(scores[p] for p in candidate["positives"])
    kept, dropped, per_type = [], 0, Counter()
    for neg in candidate["negative_candidates"]:
        ratio = DENSE_RATIO if neg["type"] == "N_DENSE" else RATIO
        if neg["type"] != "N_TEMP" and scores[neg["unit_id"]] >= ratio * best:
            dropped += 1
        elif per_type[neg["type"]] < KEEP[neg["type"]]:
            per_type[neg["type"]] += 1
            kept.append(neg)
    return kept, dropped


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--candidates", type=Path, required=True)
    parser.add_argument("--units", type=Path, required=True, help="units chứa retrieval_text")
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument(
        "--keep",
        help="ghi đè số negative giữ mỗi loại, ví dụ N_LEX=1,N_STRUCT=2,N_TEMP=2,N_DENSE=8",
    )
    parser.add_argument(
        "--dense-ratio",
        type=float,
        help="ngưỡng false negative riêng cho N_DENSE (mặc định bằng RATIO); thấp hơn nghĩa là lọc chặt hơn",
    )
    parser.add_argument(
        "--ratio-dense", type=float, help="ngưỡng ratio riêng cho N_DENSE (mặc định dùng RATIO)"
    )
    parser.add_argument("--limit", type=int)
    parser.add_argument("--batch-size", type=int, default=16)
    args = parser.parse_args()
    from sentence_transformers import SentenceTransformer

    global DENSE_RATIO
    if args.dense_ratio is not None:
        DENSE_RATIO = args.dense_ratio
    if args.keep:
        override = {k: int(v) for k, v in (item.split("=") for item in args.keep.split(","))}
        if override.keys() != KEEP.keys():
            raise ValueError(f"--keep phải nêu đủ các loại {sorted(KEEP)}")
        KEEP.update(override)
    if args.ratio_dense is not None:
        RATIO_BY_TYPE["N_DENSE"] = args.ratio_dense
    candidates = rows(args.candidates)[: args.limit]
    needed = {
        u
        for c in candidates
        for u in c["positives"] + [n["unit_id"] for n in c["negative_candidates"]]
    }
    texts = {r["unit_id"]: r["retrieval_text"] for r in rows(args.units) if r["unit_id"] in needed}
    missing = needed - texts.keys()
    if missing:
        raise ValueError(f"Thiếu {len(missing)} unit")
    log("load_model", **MODEL, queries=len(candidates), units=len(texts))
    model = SentenceTransformer(MODEL["name"], revision=MODEL["revision"])
    if model.device.type == "cuda":
        model.half()
    unit_ids = sorted(texts)
    unit_vec = model.encode(
        [texts[u] for u in unit_ids],
        batch_size=args.batch_size,
        normalize_embeddings=True,
        convert_to_tensor=True,
        show_progress_bar=False,
    )
    log("units_encoded", n=len(unit_ids))
    query_vec = model.encode(
        [c["query"] for c in candidates],
        batch_size=64,
        normalize_embeddings=True,
        convert_to_tensor=True,
        show_progress_bar=False,
    )
    index = {u: i for i, u in enumerate(unit_ids)}
    out, dpr, dropped_total = [], [], 0
    for qi, cand in enumerate(candidates):
        ids = cand["positives"] + [n["unit_id"] for n in cand["negative_candidates"]]
        sims = (unit_vec[[index[u] for u in ids]] @ query_vec[qi]).float().cpu().tolist()
        kept, dropped = select(cand, dict(zip(ids, sims)))
        dropped_total += dropped
        out.append({k: cand[k] for k in FIELDS} | {"negatives": kept})
        lex = [n for n in cand["negative_candidates"] if n["type"] == "N_LEX"][:DPR_N_LEX]
        dpr.append({k: cand[k] for k in FIELDS} | {"negatives": lex})
        if qi % 2000 == 0:
            log("progress", done=qi, total=len(candidates))

    args.output_dir.mkdir(parents=True, exist_ok=False)
    payload = "".join(json.dumps(x, ensure_ascii=False, sort_keys=True) + "\n" for x in out)
    (args.output_dir / "train_pairs.jsonl").write_text(payload, encoding="utf-8")
    payload_dpr = "".join(json.dumps(x, ensure_ascii=False, sort_keys=True) + "\n" for x in dpr)
    (args.output_dir / "train_pairs_dpr.jsonl").write_text(payload_dpr, encoding="utf-8")
    import sentence_transformers
    import torch

    receipt = {
        "schema_version": 1,
        "namespace": "expand",
        "artifact_kind": "TRAIN_PAIRS",
        "contract": "docs/plans/plan.md#hop-dong-train_pairs (duyệt 01/11/2026)",
        "label_strength": "WEAK_TRAIN_LABEL",
        "false_negative_filter": {
            "model": MODEL,
            "ratio": RATIO,
            "ratio_by_type": RATIO_BY_TYPE,
            "dense_ratio": DENSE_RATIO,
            "keep": KEEP,
            "exempt": ["N_TEMP"],
        },
        "counts": {
            "queries": dict(Counter(f"{x['split']}/{x['origin']}" for x in out)),
            "negatives": dict(Counter(n["type"] for x in out for n in x["negatives"])),
            "dropped_as_false_negative": dropped_total,
            "queries_without_negative": sum(not x["negatives"] for x in out),
            "queries_with_time": sum(x["query_time"] is not None for x in out),
        },
        "inputs_sha256": {"candidates.jsonl": sha(args.candidates), "units": sha(args.units)},
        "outputs_sha256": {
            "train_pairs.jsonl": hashlib.sha256(payload.encode()).hexdigest(),
            "train_pairs_dpr.jsonl": hashlib.sha256(payload_dpr.encode()).hexdigest(),
        },
        "recipes": {
            "train_pairs.jsonl": "PROPOSED",
            "train_pairs_dpr.jsonl": "DPR_INBATCH_PLUS_N_LEX",
        },
        "code_sha256": sha(__file__),
        "versions": {
            "torch": torch.__version__,
            "sentence_transformers": sentence_transformers.__version__,
        },
        "device": str(model.device),
        "limit": args.limit,
        "responsible_person": "Trần Phúc Toàn",
    }
    (args.output_dir / "receipt.json").write_text(
        json.dumps(receipt, ensure_ascii=False, indent=2) + "\n"
    )
    log("finished", **receipt["counts"])


if __name__ == "__main__":
    main()
