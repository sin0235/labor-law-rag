"""Đánh giá truy hồi trên bộ ngoài ALQAC bằng BM25 và các model embedding (CPU được; corpus ALQAC chỉ 2 đến 3,4 nghìn Điều).

Mỗi model được ghim revision (sha lấy từ API Hugging Face lúc chạy, ghi vào kết quả). Embedding lưu cache theo
(model, corpus) để chạy lại không phải mã hóa lại. Báo Recall@1/5/10/100 và MRR@10 kèm khoảng tin cậy 95% bootstrap theo
câu (2.000 lần). Hệ lai là RRF của BM25 và dense. Chỉ đo cấp truy hồi; ALQAC không có ngày áp dụng.
"""

import argparse
import json
import random
import sys
import urllib.request
from pathlib import Path

import bm25s
import numpy as np

# Tìm src trong repo hoặc gói Colab có bố cục code/scripts/.
for _parent in Path(__file__).resolve().parents:
    if (_parent / "src" / "labor_law_rag").is_dir():
        sys.path.insert(0, str(_parent / "src"))
        break
from labor_law_rag.official.evaluation.evaluate import bootstrap_ci, metrics, rrf

TOKENIZER = {"lower": True, "token_pattern": r"(?u)\b\w+\b", "stopwords": None}
INSTRUCT = "Instruct: Given a Vietnamese legal question, retrieve the legal articles that answer it\nQuery: "
MODELS = {
    "bge-m3": ("BAAI/bge-m3", "", ""),
    "aiteamvn": ("AITeamVN/Vietnamese_Embedding", "", ""),
    "mE5-large": ("intfloat/multilingual-e5-large", "query: ", "passage: "),
    "qwen3-0.6b": ("Qwen/Qwen3-Embedding-0.6B", INSTRUCT, ""),
    "harrier-0.6b": ("microsoft/harrier-oss-v1-0.6b", INSTRUCT, ""),
    # model fine-tune: embedding tính trước bằng kaggle_cpu_shards.py (cache emb_/qemb_), không nạp lại ở đây
    "p1_r9_step360": ("local:p1_r9_step360", "", ""),
    "mmbert_r9_step450": ("local:mmbert_r9_step450", "", ""),
}
SETS = {
    "alqac2023_public": "2023",
    "alqac2023_private": "2023",
    "alqac2024_public": "2024",
    "alqac2024_private": "2024",
    "alqac2025_private": "2025",
    "alqac2025_train": "2025",
}


def load_jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]


def revision(model_id: str) -> str:
    with urllib.request.urlopen(f"https://huggingface.co/api/models/{model_id}", timeout=30) as r:
        return json.load(r)["sha"]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--data", type=Path, required=True, help="thư mục external_alqac_* hoặc external_vmteb_*"
    )
    parser.add_argument("--dataset", choices=["alqac", "vmteb"], default="alqac")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--models", nargs="+", default=list(MODELS))
    parser.add_argument("--max-len", type=int, default=512)
    parser.add_argument("--device", default="cpu")
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    if (
        args.dataset == "vmteb"
    ):  # 25/11/2026: corpus 62.643 Điều, một tập câu hỏi (có cờ dup_alqac theo câu)
        sets, files = {"vmteb": "all"}, {"all": "corpus_VMTEB_all.jsonl"}
    else:
        sets, files = SETS, {y: f"corpus_ALQAC_{y}.jsonl" for y in ("2023", "2024", "2025")}
    corpus = {y: load_jsonl(args.data / name) for y, name in files.items()}
    # corpus có cùng (khóa, văn bản) dùng chung chỉ mục và embedding (2023 và 2024 có thể trùng nội dung)
    signature = {y: tuple((u["key"], u["text"]) for u in units) for y, units in corpus.items()}
    canon = {y: next(c for c in corpus if signature[c] == signature[y]) for y in corpus}
    queries = {name: load_jsonl(args.data / f"queries_{name}.jsonl") for name in sets}
    rng = random.Random(7)
    bm25_cache = {}
    for year, units in corpus.items():
        if canon[year] != year:
            continue
        tokens = bm25s.tokenize([u["text"] for u in units], show_progress=False, **TOKENIZER)
        retriever = bm25s.BM25(method="lucene")
        retriever.index(tokens, show_progress=False)
        bm25_cache[year] = retriever
    results, per_query = {}, {}

    def bm25_rank(year, text):
        qt = bm25s.tokenize([text], show_progress=False, return_ids=False, **TOKENIZER)
        res, _ = bm25_cache[canon[year]].retrieve(
            qt, k=min(100, len(corpus[year])), show_progress=False
        )
        return [int(i) for i in res[0]]

    plans = {"bm25": None} | {m: MODELS[m] for m in args.models}
    for name, plan in plans.items():
        dense, info = {}, {}
        model = None
        qprefix = ""
        load_model = None
        if plan:
            from sentence_transformers import SentenceTransformer  # chỉ import khi cần

            model_id, qprefix, dprefix = plan
            sha = "local" if model_id.startswith("local:") else revision(model_id)
            info = {"model": model_id, "revision": sha, "max_len": args.max_len}

            def _load_model(model_id=model_id, sha=sha):
                m = SentenceTransformer(model_id, revision=sha, device=args.device)
                m.max_seq_length = args.max_len
                return m

            load_model = _load_model

            for year, units in corpus.items():
                if canon[year] != year:
                    continue
                cache = args.out / f"emb_{name}_{year}.npy"
                if cache.exists():
                    matrix = np.load(cache)
                else:
                    model = model or load_model()
                    matrix = model.encode(
                        [dprefix + u["text"] for u in units],
                        batch_size=16,
                        normalize_embeddings=True,
                    )
                    np.save(cache, matrix.astype(np.float32))
                dense[year] = matrix
        for set_name, qs in queries.items():
            year = sets[set_name]
            keys = [u["key"] for u in corpus[year]]
            gold = [set(q["gold"]) for q in qs]
            if plan:
                qcache = (
                    args.out / f"qemb_{name}_{set_name}.npy"
                )  # embedding câu hỏi tính sẵn (kernel CPU hoặc GPU)
                if qcache.exists():
                    qv = np.load(qcache)
                else:
                    if load_model is None:
                        raise RuntimeError("Thiếu hàm nạp model cho chế độ dense")
                    model = model or load_model()
                    qv = model.encode(
                        [qprefix + q["query"] for q in qs], batch_size=32, normalize_embeddings=True
                    )
                    np.save(qcache, qv.astype(np.float32))
                order = [list(np.argsort(-(dense[canon[year]] @ v))[:100]) for v in qv]
                runs = {name: order}
                runs[name + "+bm25"] = [
                    rrf([o, bm25_rank(year, q["query"])]) for o, q in zip(order, qs)
                ]
            else:
                runs = {"bm25": [bm25_rank(year, q["query"]) for q in qs]}
            for run_name, ranks in runs.items():
                m = metrics([[keys[int(i)] for i in r] for r in ranks], gold)
                per_query.setdefault(set_name, {})[
                    run_name
                ] = {  # giá trị theo câu, để tính hiệu ghép cặp
                    "query_id": [q["query_id"] for q in qs],
                    "dup_alqac": [bool(q.get("dup_alqac")) for q in qs],
                    **{k: [round(x, 6) for x in v] for k, v in m.items()},
                }
                results.setdefault(set_name, {})[run_name] = (
                    {
                        k: dict(
                            zip(("mean", "lo", "hi"), (round(x, 4) for x in bootstrap_ci(v, rng)))
                        )
                        for k, v in m.items()
                    }
                    | {"n": len(qs)}
                    | info
                )
        (args.out / "results.json").write_text(
            json.dumps(results, ensure_ascii=False, indent=1), encoding="utf-8"
        )
        (args.out / "per_query.json").write_text(json.dumps(per_query), encoding="utf-8")
        print("xong", name, flush=True)


if __name__ == "__main__":
    main()
