"""Xếp hạng dense cho chấm test gộp (23/11/2026): mã hóa corpus một lần cho mỗi model rồi xếp hạng mọi câu theo lô trên GPU.

Dùng đúng hàm của trainer (`training.dense`: `build_corpus`, `encode_corpus` chia corpus cho mọi GPU trong `--devices`,
`unit_score_chunks` gộp window theo max) nên embedding giống lúc chấm dev trong train. Với mỗi câu lấy top `UNIT_DEPTH` unit thô,
bỏ unit hết hiệu lực tại ngày hỏi rồi gộp theo Điều (`official.combined.rank_articles`); mask áp sau, theo từng tập, ở
`score_rankings.py`. Thay vòng cũ trong `eval_retrieval.py` (mỗi câu một lần mã hóa, nhân ma trận fp16 trên CPU 0,46 giây và
`argsort` toàn bộ).

Ghi vào `--out`: `dense_rankings_<tag>.jsonl.gz` ({query_id, articles}) và `meta_<tag>.json` (lineage, thời gian).
`--models tag=đường_dẫn_thư_mục_model` (nhiều lần) hoặc `tag=hf` để dùng model gốc `--model` ở `--revision`.

  PYTHONPATH=src python scripts/official_v2/retrieval/rank_dense.py --corpus-root <gói có corpus/> --queries queries.jsonl \
      --models p1_r8=/kaggle/input/.../best base=hf --devices cuda:0 cuda:1 --out out/
"""

import argparse
import contextlib
import gc
import gzip
import hashlib
import json
import time
from pathlib import Path

import torch

from labor_law_rag.official.retrieval.combined import (
    UNIT_DEPTH,
    article_key,
    rank_articles,
    unit_set_sha256,
)
from labor_law_rag.training import dense as D
from labor_law_rag.training.config import ModelSpec


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def load_inputs(corpus_root: Path, queries_path: Path):
    units = D._read_jsonl(corpus_root / "corpus" / "logical_retrieval_units.jsonl")
    validity_of = {
        r["unit_id"]: {"valid_from": r["valid_from"], "valid_to": r["valid_to"]}
        for r in D._read_jsonl(corpus_root / "corpus" / "validity.jsonl")
    }
    missing = [u["unit_id"] for u in units if u["unit_id"] not in validity_of]
    if missing:
        raise SystemExit(f"{len(missing)} unit thiếu hiệu lực, vd {missing[:3]}")
    article_of = {u["unit_id"]: article_key(u["unit_id"]) for u in units}
    queries = [json.loads(line) for line in queries_path.read_text("utf-8").splitlines() if line]
    return units, article_of, validity_of, queries


def rank_one_model(
    spec: ModelSpec,
    model_path: str | None,
    tag: str,
    units,
    article_of,
    validity_of,
    queries,
    devices: list[str],
    budget: int,
    out: Path,
    filter_validity: bool = True,
    emit_unfiltered: bool = False,
) -> dict:
    started = time.time()
    device = torch.device(devices[0])
    amp = torch.float16 if device.type == "cuda" else None
    model = D._load_model(spec, devices[0], path=model_path)
    model.max_seq_length = spec.max_seq_length
    model.eval()
    corpus = D.build_corpus(units, model.tokenizer, spec.max_seq_length)
    helpers = D.make_encode_helpers(model, devices[1:])
    t0 = time.time()
    encoded = D.encode_corpus(model, corpus, device, amp, budget, helpers)
    encode_s = time.time() - t0
    texts = [q["query"] for q in queries]
    lengths = [D._token_count(model.tokenizer, t) for t in texts]
    too_long = sum(n > spec.max_seq_length for n in lengths)
    if too_long:
        raise SystemExit(f"{too_long} câu dài hơn max_seq_length {spec.max_seq_length}")
    t0 = time.time()
    n_articles = 0
    # `emit_unfiltered`: cùng top unit, thêm bản không lọc hiệu lực (`<tag>_nofilter`) cho B0, không mã hóa lại
    with contextlib.ExitStack() as stack:
        sink = stack.enter_context(
            gzip.open(out / f"dense_rankings_{tag}.jsonl.gz", "wt", encoding="utf-8")
        )
        plain = (
            stack.enter_context(
                gzip.open(out / f"dense_rankings_{tag}_nofilter.jsonl.gz", "wt", encoding="utf-8")
            )
            if emit_unfiltered
            else None
        )
        for start, scores in D.unit_score_chunks(
            model, corpus, encoded, texts, lengths, device, amp, budget
        ):
            top = scores.topk(min(UNIT_DEPTH, scores.shape[1]), dim=1).indices.cpu().tolist()
            for j, row in enumerate(top):
                q = queries[start + j]
                unit_ids = [corpus.unit_ids[i] for i in row]
                articles = rank_articles(
                    unit_ids, article_of, validity_of, q["query_time"], filter_validity
                )
                n_articles += len(articles)
                sink.write(json.dumps({"query_id": q["query_id"], "articles": articles}) + "\n")
                if plain:
                    every = rank_articles(unit_ids, article_of, validity_of, q["query_time"], False)
                    plain.write(json.dumps({"query_id": q["query_id"], "articles": every}) + "\n")
    rank_s = time.time() - t0
    weights = Path(model_path) / "model.safetensors" if model_path else None
    meta = {
        "tag": tag,
        "model_path": model_path,
        "model_sha256": sha256(weights) if weights and weights.is_file() else None,
        "base_model": spec.name,
        "base_revision": spec.revision,
        "devices": devices,
        "units": len(corpus.unit_ids),
        "unit_set_sha256": unit_set_sha256(corpus.unit_ids),
        "filter_validity": filter_validity,
        "windows": len(corpus.window_texts),
        "queries": len(queries),
        "mean_articles_per_query": n_articles / max(1, len(queries)),
        "unit_depth": UNIT_DEPTH,
        "seconds": {
            "encode_corpus": round(encode_s, 1),
            "rank_queries": round(rank_s, 1),
            "total": round(time.time() - started, 1),
        },
    }
    (out / f"meta_{tag}.json").write_text(json.dumps(meta, ensure_ascii=False, indent=1), "utf-8")
    del model, helpers, encoded
    gc.collect()
    if torch.cuda.is_available():
        torch.cuda.empty_cache()
    return meta


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--corpus-root", type=Path, required=True)
    parser.add_argument("--queries", type=Path, required=True)
    parser.add_argument("--models", nargs="+", required=True, help="tag=thư_mục_model hoặc tag=hf")
    parser.add_argument("--model", default="BAAI/bge-m3")
    parser.add_argument("--revision", default="5617a9f61b028005a4858fdac845db406aefb181")
    parser.add_argument("--pooling", default="cls")
    parser.add_argument("--max-seq-length", type=int, default=8192)
    parser.add_argument("--devices", nargs="+", default=["cuda:0", "cuda:1"])
    parser.add_argument("--budget", type=int, default=16384)
    parser.add_argument(
        "--no-validity-filter",
        action="store_true",
        help="không bỏ unit hết hiệu lực (B0); ghi vào meta",
    )
    parser.add_argument(
        "--emit-unfiltered",
        action="store_true",
        help="ghi thêm dense_rankings_<tag>_nofilter (không lọc hiệu lực) cho B0 của Q1",
    )
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    args.out.mkdir(parents=True, exist_ok=True)
    units, article_of, validity_of, queries = load_inputs(args.corpus_root, args.queries)
    spec = ModelSpec(
        name=args.model,
        revision=args.revision,
        pooling=args.pooling,
        max_seq_length=args.max_seq_length,
        attn_implementation="sdpa",
    )
    lineage = {
        "corpus_freeze_sha256": sha256(args.corpus_root / "FREEZE.json")
        if (args.corpus_root / "FREEZE.json").is_file()
        else None,
        "queries_sha256": sha256(args.queries),
    }
    for entry in args.models:
        tag, _, path = entry.partition("=")
        meta = rank_one_model(
            spec,
            None if path in ("", "hf") else path,
            tag,
            units,
            article_of,
            validity_of,
            queries,
            args.devices,
            args.budget,
            args.out,
            not args.no_validity_filter,
            args.emit_unfiltered,
        )
        meta.update(lineage)
        (args.out / f"meta_{tag}.json").write_text(
            json.dumps(meta, ensure_ascii=False, indent=1), "utf-8"
        )
        if args.emit_unfiltered:
            plain_meta = meta | {"tag": f"{tag}_nofilter", "filter_validity": False}
            (args.out / f"meta_{tag}_nofilter.json").write_text(
                json.dumps(plain_meta, ensure_ascii=False, indent=1), "utf-8"
            )
        print(json.dumps({"stage": "model_done", **meta["seconds"], "tag": tag}), flush=True)


if __name__ == "__main__":
    main()
