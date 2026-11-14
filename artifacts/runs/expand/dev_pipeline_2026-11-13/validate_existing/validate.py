"""Khóa dev pipeline_recall@10 của các checkpoint đã có dense index C1 (không train, không GPU).

Với mỗi câu của file dev pipeline: kênh dense tái lập `DenseRetriever.score_rows` của runtime C1 v49 đóng băng
(`tmp/release_work/release10/runtime/code/src`, dùng `_load_model` và `rank_channel_hits` của runtime) trên dense
index của checkpoint, chỉ trong row eligible tại ngày đăng; exact và BM25 lấy từ file; gộp và chấm bằng `training/pipeline_dev.py` (nạp theo đường dẫn file để không
lẫn package `labor_law_rag` của runtime). Chỉ encode 62 câu hỏi trên CPU; embedding corpus là output đã có của
kernel dựng index.

Chạy: .venv/bin/python -I validate.py --label X --dense-dir <index>/dense --metadata-dir <index>/metadata --out o.json
"""

import argparse
import hashlib
import importlib.util
import json
import sys
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[5]
RUNTIME_SRC = REPO / "tmp/release_work/release10/runtime/code/src"
PIPELINE = REPO / "data/processed/expand/training/dev_pipeline_2026-11-13_v1/dev_pipeline_official_v1.json"
PIPELINE_SHA256 = "eb24e501f8c645e6046307d2d4b86f1a0b91479e7833040ed42b08f827a29387"
PAIRS = REPO / "tmp/ds_qsplit_v3/train_pairs_qsplit_real_v3.jsonl"
PAIRS_SHA256 = "049addf6fa55239a7291bdd0b5fa24df0f4805d1cc00ebb91fb013038f51d731"


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--label", required=True)
    parser.add_argument("--dense-dir", type=Path, required=True)
    parser.add_argument("--metadata-dir", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    if sha(PIPELINE) != PIPELINE_SHA256 or sha(PAIRS) != PAIRS_SHA256:
        raise ValueError("file dev pipeline hoặc pairs khác bản đã ghim")

    spec = importlib.util.spec_from_file_location(
        "pipeline_dev", REPO / "src/labor_law_rag/training/pipeline_dev.py"
    )
    pd = importlib.util.module_from_spec(spec)
    sys.modules["pipeline_dev"] = pd  # dataclass cần module trong sys.modules
    spec.loader.exec_module(pd)
    sys.path.insert(0, str(RUNTIME_SRC))
    import numpy as np
    from labor_law_rag.indexing.dense import _load_model
    from labor_law_rag.retrieval._ranking import rank_channel_hits

    data = json.loads(PIPELINE.read_text(encoding="utf-8"))
    texts = {}
    for line in PAIRS.open(encoding="utf-8"):
        row = json.loads(line)
        if row["split"] == "dev" and row["origin"] == "OFFICIAL_QA":
            texts[row["query_id"]] = row["query"]
    metadata = [
        json.loads(line) for line in (args.metadata_dir / "metadata.jsonl").open(encoding="utf-8")
    ]
    source_key = {
        m["source_entity_id"]: data["unit_article_key"][m["unit_id"]] for m in metadata
    }
    started = time.time()
    # Như DenseRetriever.__init__/score_rows của runtime v49; bỏ riêng phép kiểm đường dẫn tuyệt đối /kaggle/temp
    # trong manifest (chỉ đúng trên Kaggle), giữ phép kiểm sha và thứ tự unit.
    manifest = json.loads((args.dense_dir / "dense_manifest.json").read_text(encoding="utf-8"))
    mapping = json.loads((args.dense_dir / "row_id_to_unit_id.json").read_text(encoding="utf-8"))
    meta_manifest = args.metadata_dir / "index_manifest.json"
    if (
        manifest["status"] != "SUCCEEDED"
        or manifest["inputs"]["metadata_index_manifest.json"]["sha256"] != sha(meta_manifest)
        or mapping["unit_ids"] != [m["unit_id"] for m in metadata]
        or mapping["row_ids"] != list(range(len(metadata)))
        or set(mapping["vector_row_ids"]) != set(range(len(metadata)))
        or manifest["encoding"]["normalize_embeddings"] is not True
    ):
        raise ValueError("dense index không khớp metadata")
    vector_row_ids = np.asarray(mapping["vector_row_ids"], dtype=np.int64)
    embeddings = np.load(args.dense_dir / "embeddings.npy", mmap_mode="r", allow_pickle=False)
    if embeddings.shape != (len(vector_row_ids), manifest["encoding"]["dimension"]):
        raise ValueError("embedding sai shape")
    model_name, revision = manifest["model"]["name"], manifest["model"]["revision"]
    model = _load_model(revision, model_name)
    if model.max_seq_length != manifest["encoding"]["max_seq_length"]:
        raise ValueError("max_seq_length khác dense manifest")

    all_rows = set(range(len(metadata)))

    def retrieve(text, eligible):
        vector = np.asarray(
            model.encode([text], show_progress_bar=False, convert_to_numpy=True, normalize_embeddings=True),
            dtype=np.float32,
        )
        vector[0] /= np.linalg.norm(vector[0])
        indices = np.flatnonzero(np.isin(vector_row_ids, np.fromiter(eligible, dtype=np.int64)))
        window_scores = embeddings[indices] @ vector[0]
        scores = {}
        for index, score in zip(indices, window_scores, strict=True):
            row = int(vector_row_ids[index])
            scores[row] = max(scores.get(row, -np.inf), float(score))
        return rank_channel_hits("dense", scores, metadata, 100)
    rows = []
    for q in data["queries"]:
        text = texts[q["query_id"]]
        if pd.text_sha256(text) != q["text_sha256"]:
            raise ValueError(f"câu hỏi khác lúc tiền tính: {q['query_id']}")
        exact = [tuple(x) for x in q["exact"]]
        bm25 = [tuple(x) for x in q["bm25"]]
        gold = frozenset(q["gold"])
        if q["eligible_row_ids"]:
            hits = retrieve(text, set(q["eligible_row_ids"]))
            dense = [(h["source_entity_id"], int(h["rank"])) for h in hits]
        else:
            dense = []
        fused = pd.fuse(exact, dense, bm25)
        # Thước đo kiểu khóa cũ của trainer: dense trên toàn corpus, không lọc hiệu lực, không fusion.
        unfiltered = [h["source_entity_id"] for h in retrieve(text, all_rows)]
        overlap = (
            len({s for s, _ in dense} & set(q["base_dense"])) / len(q["base_dense"])
            if q["base_dense"]
            else None
        )
        rows.append(
            {
                "query_id": q["query_id"],
                "pipeline_recall@10": pd.recall_at_10([source_key[s] for s in fused], gold),
                "dense_recall@10": pd.recall_at_10([source_key[s] for s, _ in dense], gold),
                "dense_recall@100": len({source_key[s] for s, _ in dense} & gold) / len(gold),
                "unfiltered_dense_recall@10": pd.recall_at_10([source_key[s] for s in unfiltered], gold),
                "c1_base_recall@10": pd.recall_at_10(q["base_pre_rerank_keys"], gold),
                "base_dense_overlap@100": overlap,
            }
        )

    def mean(name):
        values = [r[name] for r in rows if r[name] is not None]
        return sum(values) / len(values)

    summary = {
        "label": args.label,
        "model": {"name": model_name, "revision": revision},
        "n": len(rows),
        **{
            name: round(mean(name), 4)
            for name in (
                "pipeline_recall@10",
                "dense_recall@10",
                "dense_recall@100",
                "unfiltered_dense_recall@10",
                "c1_base_recall@10",
                "base_dense_overlap@100",
            )
        },
        "pipeline_gain_questions": round(
            sum(r["pipeline_recall@10"] - r["c1_base_recall@10"] for r in rows), 3
        ),
        "inputs_sha256": {
            "dev_pipeline": PIPELINE_SHA256,
            "embeddings": sha(args.dense_dir / "embeddings.npy"),
            "dense_manifest": sha(args.dense_dir / "dense_manifest.json"),
        },
        "code_sha256": sha(Path(__file__)),
        "elapsed_s": round(time.time() - started, 1),
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(
        json.dumps({"summary": summary, "queries": rows}, ensure_ascii=False, indent=1) + "\n",
        encoding="utf-8",
    )
    print(json.dumps(summary, ensure_ascii=False))


if __name__ == "__main__":
    main()
