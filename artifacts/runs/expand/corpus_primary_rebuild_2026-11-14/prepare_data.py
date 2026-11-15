"""Dựng lại dev pipeline và negative trên corpus mới; giữ câu hỏi và split đã khóa."""

import json
import re
import sys
import threading
import time
import traceback
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import runtime as rt

SEEDS = rt.ROOT / "data/processed/expand/training/rebuild_2026-11-14_v1/seeds.jsonl"


class Captured(Exception):
    """Dừng sau khi thu kênh retrieval, trước graph và reranker."""


def article_keys(metadata):
    from labor_law_rag.evaluation.source_runtime import _retrieval_keys

    keys = _retrieval_keys([{"stage": "RRF", "candidates": metadata}], metadata)["pre_rerank"]
    return {r["unit_id"]: key for r, key in zip(metadata, keys, strict=True)}


def build_dev(engine, seeds, metadata, units):
    import labor_law_rag.retrieval.c1_pipeline as cp
    from labor_law_rag.evaluation.source_runtime import _retrieval_keys
    from labor_law_rag.training.pipeline_dev import SCHEMA, text_sha256
    from scripts.score_version_panels import verified_articles

    reference = rt.TASK / "dev_pipeline_reference.json"
    expected = {r["query_id"] for r in rt.read(reference)["queries"]}
    labels = {
        r["query_id"]: r
        for r in rt.rows(
            rt.ROOT
            / "data/processed/expand/evaluation/label_rebinding_2026-11-11_v1/rebound_labels.jsonl"
        )
    }
    valid_at = verified_articles(metadata, units, "2026-09-04")
    key_by_unit = article_keys(metadata)
    capture = {}
    rrf, bm25 = cp.weighted_rrf, engine.bm25.retrieve

    def bm25_spy(question, *, eligible_row_ids=None, limit=100):
        capture["eligible_row_ids"] = sorted(eligible_row_ids)
        return bm25(question, eligible_row_ids=eligible_row_ids, limit=limit)

    def rrf_spy(exact_hits, dense_hits, bm25_hits, **kwargs):
        fused = rrf(exact_hits, dense_hits, bm25_hits, **kwargs)
        capture.update(
            exact=rt.light(exact_hits),
            dense=rt.light(dense_hits),
            bm25=rt.light(bm25_hits),
            fused=rt.light(fused),
        )
        raise Captured

    cp.weighted_rrf, engine.bm25.retrieve = rrf_spy, bm25_spy
    out, audit = [], []
    try:
        for seed in seeds:
            if seed["origin"] != "OFFICIAL_QA" or seed["split"] != "dev":
                continue
            qid = seed["query_id"]
            if qid not in expected:
                audit.append({"query_id": qid, "excluded_reason": "OUTSIDE_LOCKED_DEV"})
                rt.log("dev_query", query_id=qid, status="SKIPPED", excluded="OUTSIDE_LOCKED_DEV")
                continue
            label = labels[qid]
            day = label["publication_date"]
            capture.clear()
            record = {"query_id": qid, "legal_as_of": day}
            try:
                result = engine.retrieve(seed["query"], mode="full", legal_as_of=day)
                record.update(status="ENDED_BEFORE_RRF", reason_code=result.get("reason_code"))
            except Captured:
                record.update(status="CAPTURED", **capture)
            except Exception as error:  # noqa: BLE001 - giữ lỗi trong receipt, không tự thu hẹp dev
                record.update(status="RUN_FAILURE", error=f"{type(error).__name__}: {error}")
            original = set(label["original_article_keys"])
            valid = valid_at(day)
            gold = original | {
                r["article_key"]
                for r in label["added"]
                if r["tier"] in ("TEXTUAL", "DATE") and r["in_corpus"] and r["article_key"] in valid
            }
            reason = None
            if record["status"] == "RUN_FAILURE":
                reason = "RUN_FAILURE"
            elif not original <= valid:
                reason = "ORIGINAL_GOLD_NOT_VALID"
            elif not gold:
                reason = "EMPTY_GOLD"
            if reason:
                audit.append({**record, "excluded_reason": reason})
            else:
                captured = record["status"] == "CAPTURED"
                keys = _retrieval_keys(
                    [{"stage": "RRF", "candidates": record.get("fused", [])}], metadata
                )["pre_rerank"]
                out.append(
                    {
                        "query_id": qid,
                        "text_sha256": text_sha256(seed["query"]),
                        "legal_as_of": day,
                        "eligible_row_ids": record["eligible_row_ids"] if captured else [],
                        "exact": [
                            [r["source_entity_id"], r["rank"]] for r in record.get("exact", [])
                        ],
                        "bm25": [
                            [r["source_entity_id"], r["rank"]] for r in record.get("bm25", [])
                        ],
                        "gold": sorted(gold),
                        "base_dense": [r["source_entity_id"] for r in record.get("dense", [])],
                        "base_pre_rerank_keys": keys,
                    }
                )
                audit.append({"query_id": qid, "status": record["status"], "gold": len(gold)})
            rt.log("dev_query", query_id=qid, status=record["status"], excluded=reason)
    finally:
        cp.weighted_rrf, engine.bm25.retrieve = rrf, bm25
    if {r["query_id"] for r in out} != expected:
        rt.write(
            "dev_mismatch.json",
            {
                "audit": audit,
                "expected": sorted(expected),
                "observed": sorted(r["query_id"] for r in out),
            },
        )
        raise ValueError("Dev thay đổi danh sách; dừng trước train để kiểm nguyên nhân")
    rt.write(
        "dev_pipeline.json", {"schema": SCHEMA, "unit_article_key": key_by_unit, "queries": out}
    )
    rt.write(
        "dev_receipt.json",
        {
            "status": "FINISHED",
            "queries": len(out),
            "source_dev_queries": 77,
            "query_ids_preserved": True,
            "dev_reference_sha256": rt.sha(reference),
            "audit": audit,
            "dev_pipeline_sha256": rt.sha(rt.OUT / "dev_pipeline.json"),
        },
    )
    return key_by_unit


def mine(engine, seeds, metadata, units):
    import numpy as np

    from labor_law_rag.evaluation import train_mining as tm

    view = tm.build_view(units, metadata, rt.rows(rt.GRAPH / "graph_edges.jsonl"))
    form_kinds = {"APPENDIX", "FORM", "FORM_FIELD", "FORM_PART", "FORM_OPTION"}
    signature = re.compile(r"\(\s*[Kk]ý[^)]{0,40}(họ tên|họ và tên)[^)]*\)")
    meta_by_unit = {r["unit_id"]: r for r in metadata}
    forms = {
        u["unit_id"]
        for u in units
        if any(
            p.split(":", 1)[0] in form_kinds
            for p in meta_by_unit[u["unit_id"]]["structure"]["path"]
        )
        or signature.search(u["text_raw"])
    }
    labels = rt.rows(rt.TASK / "source_quotes.jsonl")
    quotes = {r["query_id"]: [q["text"] for q in r["source_quotes"]] for r in labels}
    out = []
    with (rt.OUT / "candidates.jsonl").open("w") as sink:
        for i, seed in enumerate(seeds, 1):
            scores = {
                metadata[row]["unit_id"]: value
                for row, value in engine.bm25.score_rows(seed["query"]).items()
            }
            mask = (
                tm.build_mask(view, seed["positives"], set(), quotes.get(seed["query_id"], []))
                | forms
            )
            candidates = [{"unit_id": u, "type": "N_LEX"} for u in tm.n_lex(scores, mask, 24)]
            candidates += [
                {"unit_id": u, "type": "N_STRUCT"}
                for u in tm.n_struct(view, seed["positives"], scores, mask, 4)
            ]
            candidates += [
                {"unit_id": u, "type": "N_TEMP"}
                for u in tm.n_temp(view, seed["positives"], seed["query_time"], set())
                if u not in forms
            ]
            seen = set()
            unique = []
            for candidate in candidates:
                if candidate["unit_id"] not in seen:
                    seen.add(candidate["unit_id"])
                    unique.append(candidate)
            row = {**seed, "negative_candidates": unique}
            out.append(row)
            sink.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")
            if i % 500 == 0:
                sink.flush()
                rt.log("mining", done=i, of=len(seeds))
    dense = engine.dense
    queries = dense.model.encode(
        [r["query"] for r in seeds],
        batch_size=4,
        normalize_embeddings=True,
        convert_to_numpy=True,
        show_progress_bar=False,
    )
    if not np.isfinite(queries).all():
        raise ValueError("Query embedding có NaN/Inf")
    vector_index = defaultdict(list)
    for vector, row in enumerate(dense.vector_row_ids):
        vector_index[metadata[int(row)]["unit_id"]].append(vector)
    keep = {"N_LEX": 3, "N_STRUCT": 2, "N_TEMP": 2}
    final, dropped, dropped_equiv = [], 0, 0
    with (rt.OUT / "pairs_mixall.jsonl").open("w") as sink:
        for qi, row in enumerate(out):
            ids = row["positives"] + [n["unit_id"] for n in row["negative_candidates"]]
            scores = {
                u: float(np.max(dense.embeddings[vector_index[u]] @ queries[qi])) for u in ids
            }
            best = max(scores[u] for u in row["positives"])
            counts, negatives = Counter(), []
            for negative in row["negative_candidates"]:
                kind = negative["type"]
                uid = negative["unit_id"]
                if any(tm.same_text(view, uid, p) for p in row["positives"]):
                    dropped_equiv += 1
                elif kind != "N_TEMP" and scores[uid] >= 0.95 * best:
                    dropped += 1
                elif counts[kind] < keep[kind]:
                    negatives.append(negative)
                    counts[kind] += 1
            result = {**seeds[qi], "negatives": negatives}
            final.append(result)
            sink.write(json.dumps(result, ensure_ascii=False, sort_keys=True) + "\n")
    real = [r for r in final if r["origin"] != "SYNTHETIC"]
    (rt.OUT / "pairs_real.jsonl").write_text(
        "".join(json.dumps(r, ensure_ascii=False, sort_keys=True) + "\n" for r in real)
    )
    rt.write(
        "pairs_receipt.json",
        {
            "status": "FINISHED",
            "namespace": "expand",
            "responsible_person": "Trần Phúc Toàn",
            "input_seeds_sha256": rt.sha(SEEDS),
            "units_sha256": rt.sha(rt.CORPUS / "logical_units/logical_retrieval_units.jsonl"),
            "metadata_sha256": rt.sha(rt.INDEX / "metadata/metadata.jsonl"),
            "dense_manifest_sha256": rt.sha(rt.INDEX / "dense/dense_manifest.json"),
            "graph_manifest_sha256": rt.sha(rt.GRAPH / "manifest.json"),
            "false_negative_filter": {
                "model": rt.MODEL,
                "ratio": 0.95,
                "keep": keep,
                "exempt": ["N_TEMP"],
                "embedding_source": "VERIFIED_RUNTIME_INDEX_MAX_OVER_WINDOWS",
            },
            "counts": dict(Counter(f"{r['split']}/{r['origin']}" for r in final)),
            "dropped_false_negative": dropped,
            "dropped_text_equiv": dropped_equiv,
            "outputs_sha256": {
                name: rt.sha(rt.OUT / name)
                for name in ("pairs_real.jsonl", "pairs_mixall.jsonl", "candidates.jsonl")
            },
        },
    )


def main():
    rt.OUT.mkdir(parents=True, exist_ok=True)
    stop = threading.Event()

    def heartbeat():
        while not stop.wait(45):
            rt.write(
                "heartbeat.json", {**rt.STATE, "elapsed_s": round(time.monotonic() - rt.STARTED)}
            )

    threading.Thread(target=heartbeat, daemon=True).start()
    try:
        import os

        os.chdir(rt.ROOT)
        rt.cache_models()
        rt.STATE["phase"] = "LOAD"
        engine = rt.pipeline("C1")
        seeds = rt.rows(SEEDS)
        metadata = rt.rows(rt.INDEX / "metadata/metadata.jsonl")
        units = rt.rows(rt.CORPUS / "logical_units/logical_retrieval_units.jsonl")
        assert [m["row_id"] for m in metadata] == list(range(len(metadata)))
        assert len({r["query_id"] for r in seeds}) == len(seeds)
        unit_ids = {u["unit_id"] for u in units}
        assert all(set(r["positives"]) <= unit_ids for r in seeds)
        rt.STATE["phase"] = "DEV_PIPELINE"
        build_dev(engine, seeds, metadata, units)
        rt.STATE["phase"] = "MINING"
        mine(engine, seeds, metadata, units)
        rt.receipt(
            "prepare_receipt.json",
            seeds=len(seeds),
            dev_queries=62,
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
