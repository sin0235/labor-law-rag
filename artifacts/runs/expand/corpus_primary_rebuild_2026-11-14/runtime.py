"""Kiểm B0/C1 trên đúng gói rebuild; chạy từng giai đoạn có receipt, không tự gửi job."""

import argparse
import gc
import gzip
import hashlib
import json
import os
import sys
import tarfile
import threading
import time
import traceback
from pathlib import Path

ROOT = Path("/home/sin235/Projects/TLCN")
OUT = Path(os.environ.get("PRIMARY_OUT", "/kaggle/working/out"))
CORPUS = ROOT / "data/processed/expand/2026-09-04/rebuild_primary_2026-11-14_v51"
INDEX = ROOT / "artifacts/indexes/expand/rebuild_2026-11-14_c1_v51layer/c1"
GRAPH = ROOT / "artifacts/indexes/expand/rebuild_2026-11-14/graph_v51layer"
B0_INDEX = ROOT / "artifacts/indexes/expand/rebuild_primary_2026-11-14/b0"
TASK = ROOT / "artifacts/runs/expand/corpus_primary_rebuild_2026-11-14"
SMOKE = (
    "official-qa:48bb546c50d0cef3e4ef",
    "official-qa:4660ebf67f76101f7492",
    "official-qa:a3e02a0bc3f597407d6b",
)
MODEL = {"name": "BAAI/bge-m3", "revision": "5617a9f61b028005a4858fdac845db406aefb181"}
STARTED = time.monotonic()
STATE = {"phase": "START", "done": 0, "failed": 0}
sys.path[:0] = [str(ROOT), str(ROOT / "src")]
os.environ.update(
    USE_TF="0", USE_FLAX="0", TOKENIZERS_PARALLELISM="false", XLA_PYTHON_CLIENT_PREALLOCATE="false"
)


def sha(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def read(path):
    return json.loads(Path(path).read_text())


def rows(path):
    with Path(path).open() as handle:
        return [json.loads(line) for line in handle if line.strip()]


def write(name, value):
    (OUT / name).write_text(json.dumps(value, ensure_ascii=False, indent=2, default=str) + "\n")


def log(stage, **fields):
    event = {"stage": stage, "elapsed_s": round(time.monotonic() - STARTED), **fields}
    print(json.dumps(event, ensure_ascii=False, default=str), flush=True)
    with (OUT / "progress.jsonl").open("a") as sink:
        sink.write(json.dumps(event, ensure_ascii=False, default=str) + "\n")


def receipt(name, **fields):
    write(
        name,
        {
            "status": "FINISHED",
            "namespace": "expand",
            "package_manifest_sha256": os.environ["PRIMARY_MANIFEST_SHA256"],
            "units_sha256": sha(CORPUS / "logical_units/logical_retrieval_units.jsonl"),
            "code_sha256": sha(__file__),
            "responsible_person": "Trần Phúc Toàn",
            **fields,
            "files": {
                p.name: sha(p)
                for p in OUT.iterdir()
                if p.is_file() and p.name not in ("progress.jsonl", "heartbeat.json", name)
            },
        },
    )


def cache_models():
    from huggingface_hub import snapshot_download

    pins = [
        (MODEL["name"], MODEL["revision"], ["*.json", "*.model", "pytorch_model.bin"]),
        (
            "BAAI/bge-reranker-v2-m3",
            "953dc6f6f85a1b2dbfca4c34a2796e7dde08d41e",
            ["*.json", "*.model", "*.safetensors"],
        ),
        (
            "Qwen/Qwen3-8B-AWQ",
            "4da05a8edb55c6046cce958586c33b61da07bb79",
            ["*.json", "merges.txt", "vocab.json"],
        ),
    ]
    for model, revision, patterns in pins:
        path = snapshot_download(model, revision=revision, allow_patterns=patterns)
        if model == MODEL["name"] and (
            sha(Path(path) / "pytorch_model.bin")
            != "b5e0ce3470abf5ef3831aa1bd5553b486803e83251590ab7ff35a117cf6aad38"
        ):
            raise ValueError("Trọng số BGE-M3 khác bản khóa")
    os.environ.update(HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1")


def build_b0():
    from labor_law_rag.indexing import b0_dense
    from labor_law_rag.indexing.metadata import build_metadata_index
    from labor_law_rag.indexing.sparse import build_sparse_index

    cache_models()
    units = CORPUS / "b0_articles/logical_retrieval_units.jsonl"
    catalog = CORPUS / "catalog/expanded.json"
    build_metadata_index(units, catalog, B0_INDEX / "metadata", "expand")
    build_sparse_index(units, B0_INDEX / "metadata", B0_INDEX / "sparse", "expand")
    log("b0_sparse_ready")
    encoder, tokenizer, torch = b0_dense._load_model()
    bundle = TASK / "input_b0_manifest.json"
    result = b0_dense._build_dense_index(
        units,
        units.with_name("run.json"),
        units.with_name("coverage_report.json"),
        bundle,
        B0_INDEX / "dense",
        namespace="expand",
        encoder=encoder,
        tokenizer=tokenizer,
        torch_module=torch,
        git_sha=read(bundle)["expected_git_sha"],
    )
    with tarfile.open(OUT / "b0_index.tar.gz", "w:gz") as archive:
        archive.add(B0_INDEX, arcname=str(B0_INDEX.relative_to(ROOT)))
    receipt("b0_build_receipt.json", counts=result["counts"], model=result["model"])


def compact(result, metadata):
    from labor_law_rag.evaluation.source_runtime import _retrieval_keys

    events = [
        {"stage": s, "candidates": result.get(k, [])}
        for s, k in (("RRF", "fused_candidates"), ("RERANKER", "reranked_candidates"))
    ]
    heavy = {
        "eligibility",
        "applicability",
        "evidence_packet",
        "channels",
        "fused_candidates",
        "reranked_candidates",
    }
    return {k: v for k, v in result.items() if k not in heavy}, _retrieval_keys(events, metadata)


def light(hits):
    fields = ("unit_id", "source_entity_id", "row_id", "score", "rank")
    return [{k: h[k] for k in fields if k in h} for h in (hits or [])[:100]]


def pipeline(system):
    from labor_law_rag.retrieval.b0_pipeline import B0Pipeline
    from labor_law_rag.retrieval.c1_pipeline import C1Pipeline
    from labor_law_rag.retrieval.dense import DenseRetriever

    if system == "B0":
        return B0Pipeline(B0_INDEX, context_token_budget=4096)
    model = None
    index = INDEX
    if system == "C1-AITeamVN":
        model = {
            "name": "AITeamVN/Vietnamese_Embedding",
            "revision": "dea33aa1ab339f38d66ae0a40e6c40e0a9249568",
        }
        index = ROOT / "artifacts/indexes/expand/rebuild_primary_2026-11-14/aiteamvn/c1"
    if system in ("P1", "C1-mmBERT"):
        model = read(TASK / f"{system}_publication.json")["model"]
        index = ROOT / f"artifacts/indexes/expand/rebuild_primary_2026-11-14/{system}/c1"
    result = C1Pipeline(
        index,
        graph_dir=GRAPH,
        graph_config=read(ROOT / "configs/retrieval/c1_full.json"),
        context_token_budget=4096,
        dense_enabled=system != "C1-BM25",
        dense_model=model,
    )
    if system != "C1-BM25" and result.dense is None:
        result.dense = DenseRetriever(index / "dense", result.metadata_dir)
    graph = result._load_content_graph()
    count = sum(e.get("edge_type") == "HAS_VERSION" for e in graph.edges.values())
    if count != 25741 or len(graph.nodes) != 54704 or len(graph.edges) != 116563:
        raise ValueError("Graph khác corpus đã khóa hoặc mất proof edge HAS_VERSION")
    log(
        "graph_verified",
        system=system,
        nodes=len(graph.nodes),
        edges=len(graph.edges),
        HAS_VERSION=count,
    )
    return result


def preflight():
    import torch

    if not torch.cuda.is_available() or torch.cuda.device_count() < 2:
        raise RuntimeError("Preflight cần T4 x2")
    cache_models()
    records = {
        q["query_id"]: q
        for q in rows(
            ROOT / "data/processed/expand/evaluation/official_qa_source_2026-11-01_v1/records.jsonl"
        )
    }
    audit = {
        q["query_id"]: q
        for q in rows(
            ROOT / "data/processed/expand/evaluation/eval_freeze_2026-11-09_v3/label_audit.jsonl"
        )
    }
    checked = []
    with gzip.open(OUT / "preflight_traces.jsonl.gz", "wt") as traces:
        for system in ("B0", "C1"):
            engine = pipeline(system)
            metadata = rows((B0_INDEX if system == "B0" else INDEX) / "metadata/metadata.jsonl")
            for qid in SMOKE:
                day = audit[qid]["publication_date"]
                result = engine.retrieve(
                    records[qid]["question"],
                    legal_as_of=day,
                    **({} if system == "B0" else {"mode": "full"}),
                )
                if not result.get("fused_candidates") or not result.get("reranked_candidates"):
                    raise RuntimeError(f"Không có retrieval/reranker trace: {system}/{qid}")
                if system == "C1" and not result.get("graph_binding"):
                    raise RuntimeError("Thiếu graph_binding của C1 full")
                _, keys = compact(result, metadata)
                item = {
                    "system": system,
                    "query_id": qid,
                    "legal_as_of": day,
                    "status": result["status"],
                    "fused": len(result["fused_candidates"]),
                    "reranked": len(result["reranked_candidates"]),
                    "retrieval": keys,
                }
                checked.append(item)
                traces.write(
                    json.dumps({**item, "result": result}, ensure_ascii=False, default=str) + "\n"
                )
                log("smoke_query", **{k: v for k, v in item.items() if k != "retrieval"})
            del engine
            gc.collect()
            torch.cuda.empty_cache()
    receipt(
        "preflight_receipt.json",
        status="PASSED",
        queries=checked,
        graph={"nodes": 54704, "edges": 116563, "HAS_VERSION": 25741},
        torch=torch.__version__,
    )


def evaluate(systems):
    import torch

    cache_models()
    plan = read(TASK / "panel_config.json")
    records = {
        q["query_id"]: q
        for q in rows(
            ROOT / "data/processed/expand/evaluation/official_qa_source_2026-11-01_v1/records.jsonl"
        )
    }
    ids = [q["query_id"] for q in plan["queries"]]
    if len(ids) != 143 or len(set(ids)) != 143:
        raise ValueError("Panel phải giữ nguyên 143 câu")
    target = OUT / "results.jsonl"
    if target.exists():
        raise ValueError("Không ghi đè hoặc chạy trùng output")
    with target.open("w") as sink:
        for system in systems:
            engine = pipeline(system)
            metadata = rows(engine.metadata_dir / "metadata.jsonl")
            by_row = {r["row_id"]: r for r in metadata}
            for item in plan["queries"]:
                qid, day = item["query_id"], item["legal_as_of"]
                record = {
                    "panel": plan["panel"],
                    "system": system,
                    "query_id": qid,
                    "legal_as_of": day,
                }
                started = time.monotonic()
                try:
                    question = records[qid]["question"]
                    if system != "B0" and engine.dense is not None:
                        scores = engine.dense.score_rows(question)
                        ranked = sorted(scores.items(), key=lambda pair: (-pair[1], pair[0]))[:100]
                        record["dense_top"] = [
                            {
                                "row_id": rid,
                                "unit_id": by_row[rid]["unit_id"],
                                "source_entity_id": by_row[rid]["source_entity_id"],
                                "score": score,
                                "rank": rank,
                            }
                            for rank, (rid, score) in enumerate(ranked, 1)
                        ]
                    result = engine.retrieve(
                        question, legal_as_of=day, **({} if system == "B0" else {"mode": "full"})
                    )
                    slim, keys = compact(result, metadata)
                    record.update(
                        run_status="COMPLETED",
                        result=slim,
                        retrieval=keys,
                        fused_top=light(result.get("fused_candidates")),
                        reranked_top=light(result.get("reranked_candidates")),
                    )
                except Exception as error:  # noqa: BLE001 - giữ RUN_FAILURE trong mẫu số
                    record.update(
                        run_status="RUN_FAILURE",
                        error_type=type(error).__name__,
                        error=str(error),
                        traceback=traceback.format_exc(),
                        retrieval={"pre_rerank": [], "post_rerank": []},
                    )
                    STATE["failed"] += 1
                record["latency_s"] = time.monotonic() - started
                sink.write(
                    json.dumps(record, ensure_ascii=False, allow_nan=False, default=str) + "\n"
                )
                sink.flush()
                os.fsync(sink.fileno())
                STATE["done"] += 1
                log(
                    "query",
                    system=system,
                    query_id=qid,
                    status=record["run_status"],
                    latency_s=round(record["latency_s"], 2),
                    **STATE,
                )
            del engine
            gc.collect()
            torch.cuda.empty_cache()
    observed = rows(target)
    expected = {(system, qid) for system in systems for qid in ids}
    if (
        len(observed) != len(expected)
        or {(r["system"], r["query_id"]) for r in observed} != expected
    ):
        raise ValueError("Thiếu hoặc trùng lượt eval")
    receipt(
        "completion_receipt.json",
        systems=systems,
        queries=143,
        runs=len(observed),
        failed=STATE["failed"],
    )


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("stage", choices=("b0-build", "preflight", "eval"))
    parser.add_argument("--systems", nargs="+", default=["B0", "C1"])
    args = parser.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    stop = threading.Event()

    def heartbeat():
        while not stop.wait(45):
            write("heartbeat.json", {**STATE, "elapsed_s": round(time.monotonic() - STARTED)})

    threading.Thread(target=heartbeat, daemon=True).start()
    try:
        os.chdir(ROOT)
        STATE["phase"] = args.stage
        {"b0-build": build_b0, "preflight": preflight, "eval": lambda: evaluate(args.systems)}[
            args.stage
        ]()
    except BaseException:
        write(
            "failure_receipt.json",
            {"status": "FAILED", **STATE, "traceback": traceback.format_exc()},
        )
        raise
    finally:
        stop.set()


if __name__ == "__main__":
    main()
