"""Dựng khe dense nếu cần, smoke đúng hệ thống rồi mới chạy panel đã khóa."""

import argparse
import gc
import gzip
import json
import os
import sys
import tarfile
import threading
import time
import traceback
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import runtime as rt


def prepare_index(system):
    from labor_law_rag.indexing.provision import (
        complete_provision_indexes,
        prepare_provision_indexes,
    )

    if system == "C1-BM25":
        return
    if system == "C1-AITeamVN":
        model = {
            "name": "AITeamVN/Vietnamese_Embedding",
            "revision": "dea33aa1ab339f38d66ae0a40e6c40e0a9249568",
        }
        label = "aiteamvn"
    elif system in ("P1", "C1-mmBERT"):
        model = rt.read(rt.TASK / f"{system}_publication.json")["model"]
        label = system
    else:
        raise ValueError(f"Hệ thống chưa có profile: {system}")
    units = rt.CORPUS / "logical_units/logical_retrieval_units.jsonl"
    catalog = rt.CORPUS / "catalog/expanded.json"
    target = rt.ROOT / f"artifacts/indexes/expand/rebuild_primary_2026-11-14/{label}/c1"
    args = {"model_name": model["name"], "model_revision": model["revision"]}
    # Chỉ mở mạng trong lúc nạp checkpoint đã ghim; không đọc credential từ notebook.
    os.environ.pop("HF_HUB_OFFLINE", None)
    os.environ.pop("TRANSFORMERS_OFFLINE", None)
    prepared = prepare_provision_indexes(units, catalog, target, **args)
    if prepared["status"] != "PREPARED":
        raise ValueError("Index chưa PREPARED")
    done = complete_provision_indexes(units, catalog, target, **args)
    if done["status"] != "SUCCEEDED":
        raise ValueError("Index chưa SUCCEEDED")
    expected = rt.sha(rt.INDEX / "metadata/metadata.jsonl")
    if rt.sha(target / "metadata/metadata.jsonl") != expected:
        raise ValueError("Metadata thay đổi khi chỉ thay khe dense")
    with tarfile.open(rt.OUT / f"{system}_index.tar.gz", "w:gz") as archive:
        archive.add(target, arcname=str(target.relative_to(rt.ROOT)))
    rt.write(
        f"{system}_index_receipt.json",
        {
            "status": "FINISHED",
            "model": model,
            "units_sha256": rt.sha(units),
            "metadata_sha256": expected,
            "counts": done["counts"],
        },
    )
    os.environ.update(HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1")


def smoke(system):
    import torch

    records = {
        r["query_id"]: r
        for r in rt.rows(
            rt.ROOT
            / "data/processed/expand/evaluation/official_qa_source_2026-11-01_v1/records.jsonl"
        )
    }
    audit = {
        r["query_id"]: r
        for r in rt.rows(
            rt.ROOT / "data/processed/expand/evaluation/eval_freeze_2026-11-09_v3/label_audit.jsonl"
        )
    }
    engine = rt.pipeline(system)
    checks = []
    with gzip.open(rt.OUT / f"{system}_smoke_traces.jsonl.gz", "wt") as sink:
        for qid in rt.SMOKE:
            result = engine.retrieve(
                records[qid]["question"], mode="full", legal_as_of=audit[qid]["publication_date"]
            )
            if (
                not result.get("fused_candidates")
                or not result.get("reranked_candidates")
                or not result.get("graph_binding")
            ):
                raise ValueError(f"Smoke không đủ trace: {system}/{qid}")
            sink.write(
                json.dumps({"query_id": qid, "result": result}, ensure_ascii=False, default=str)
                + "\n"
            )
            checks.append(
                {
                    "query_id": qid,
                    "status": result["status"],
                    "fused": len(result["fused_candidates"]),
                    "reranked": len(result["reranked_candidates"]),
                }
            )
            rt.log("system_smoke", system=system, query_id=qid, status=result["status"])
    rt.write(
        f"{system}_smoke_receipt.json",
        {
            "status": "PASSED",
            "queries": checks,
            "package_manifest_sha256": os.environ["PRIMARY_MANIFEST_SHA256"],
        },
    )
    del engine
    gc.collect()
    torch.cuda.empty_cache()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--systems", nargs="+", required=True)
    args = parser.parse_args()
    rt.OUT.mkdir(parents=True, exist_ok=True)
    stop = threading.Event()

    def heartbeat():
        while not stop.wait(45):
            rt.write(
                "heartbeat.json", {**rt.STATE, "elapsed_s": round(time.monotonic() - rt.STARTED)}
            )

    threading.Thread(target=heartbeat, daemon=True).start()
    try:
        os.chdir(rt.ROOT)
        rt.cache_models()
        for system in args.systems:
            rt.STATE["phase"] = f"INDEX_{system}"
            prepare_index(system)
            rt.STATE["phase"] = f"SMOKE_{system}"
            smoke(system)
        rt.STATE["phase"] = "FULL_EVAL"
        rt.evaluate(args.systems)
        rt.receipt(
            "model_eval_receipt.json",
            code_sha256=rt.sha(__file__),
            extra_payload_sha256=os.environ["PRIMARY_EXTRA_SHA256"],
        )
    except BaseException:
        rt.write(
            "failure_receipt.json",
            {"status": "FAILED", **rt.STATE, "traceback": traceback.format_exc()},
        )
        raise
    finally:
        stop.set()


if __name__ == "__main__":
    main()
