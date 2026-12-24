"""Chạy chẩn đoán B0/C1 tới evidence selection, không nạp model sinh câu trả lời."""

import argparse
import gzip
import hashlib
import json
import time
from pathlib import Path


def project_checkpoint(result, metadata_rows):
    """Dùng cùng phép chiếu metadata của scorer; giữ trace đầy đủ trong gzip."""
    from labor_law_rag.evaluation.source_runtime import _retrieval_keys

    events = [
        {"stage": stage, "candidates": result.get(field, [])}
        for stage, field in (("RRF", "fused_candidates"), ("RERANKER", "reranked_candidates"))
    ]
    retrieval = _retrieval_keys(events, metadata_rows)
    seeds = {r["source_entity_id"] for r in result.get("fused_candidates", [])}
    admitted = {r["source_entity_id"] for r in result.get("reranked_candidates", [])}
    compact = {
        key: value
        for key, value in result.items()
        if key
        not in {
            "eligibility",
            "applicability",
            "evidence_packet",
            "channels",
            "fused_candidates",
            "reranked_candidates",
        }
    }
    compact["candidate_counts"] = {
        "seed_sources": len(seeds),
        "admitted_sources": len(admitted),
        "graph_added_sources": len(admitted - seeds),
        "seed_removed_sources": len(seeds - admitted),
    }
    compact["graph_added_source_ids"] = sorted(admitted - seeds)
    compact["seed_removed_source_ids"] = sorted(seeds - admitted)
    return compact, retrieval


def score_checkpoints(rows, labels, query_ids):
    """Chấm Recall@10 theo scorer gốc; câu lỗi vẫn có điểm 0 trong mẫu số."""
    from labor_law_rag.evaluation.scoring import _gold_articles, _ranked_articles, _retrieval_scores

    if (
        not query_ids
        or len(query_ids) != len(set(query_ids))
        or any(qid not in labels for qid in query_ids)
    ):
        raise ValueError("Mẫu Recall@10 phải có ID unique và đủ nhãn nguồn")
    expected = {(system, qid) for system in ("B0", "C1") for qid in query_ids}
    if len(rows) != len(expected) or {(r["system"], r["query_id"]) for r in rows} != expected:
        raise ValueError("Checkpoint thiếu, trùng hoặc ngoài mẫu đã khóa")
    per_query, systems = [], {}
    for row in rows:
        gold = _gold_articles(labels[row["query_id"]]["source_article_keys"], None)
        item = {key: row[key] for key in ("system", "query_id", "run_status")}
        item["gold_article_keys"] = sorted(key for _, key in gold)
        for stage in ("pre_rerank", "post_rerank"):
            keys = (
                row.get("retrieval", {}).get(stage, []) if row["run_status"] == "COMPLETED" else []
            )
            recall, mrr = _retrieval_scores(keys, gold)
            item[f"article_recall_{stage}@10"] = recall
            item[f"mrr_{stage}@10"] = mrr
            ranked = _ranked_articles(keys)
            item[f"{stage}_top10"] = [key[1] if key is not None else None for key in ranked[:10]]
            item[f"{stage}_gold_in_pool"] = sorted(
                key for kind, key in gold & {k for k in ranked if k is not None}
            )
        item["gold_added_after_graph_admission"] = sorted(
            set(item["post_rerank_gold_in_pool"]) - set(item["pre_rerank_gold_in_pool"])
        )
        item["gold_lost_after_graph_admission"] = sorted(
            set(item["pre_rerank_gold_in_pool"]) - set(item["post_rerank_gold_in_pool"])
        )
        per_query.append(item)
    for system in ("B0", "C1"):
        members = [row for row in per_query if row["system"] == system]
        systems[system] = {}
        for metric in (
            "article_recall_pre_rerank@10",
            "article_recall_post_rerank@10",
            "mrr_pre_rerank@10",
            "mrr_post_rerank@10",
        ):
            values = [row[metric] for row in members if row[metric] is not None]
            systems[system][metric] = {
                "value": sum(values) / len(values) if values else None,
                "denominator": len(values),
            }
    return {
        "scope": "DEVELOPMENT_SAMPLE_NOT_FULL_BENCHMARK",
        "query_count": len(query_ids),
        "definition": "SOURCE_ARTICLE_MACRO_RECALL_TOP10_DISTINCT_ARTICLES",
        "generation_evaluated": False,
        "systems": systems,
        "per_query": per_query,
    }


def run_queries(pipelines, queries, output, contexts, history_window, metadata):
    """Ghi từng checkpoint; lỗi vẫn giữ nguyên trong mẫu số."""
    completed = failed = 0
    with (
        (output / "retrieval_results.jsonl").open("x") as stream,
        gzip.open(
            output / "retrieval_traces.jsonl.gz", "xt", encoding="utf-8", compresslevel=1
        ) as traces,
    ):
        for panel, query in queries:
            for system, pipeline in pipelines.items():
                key = {"panel": panel, "system": system, "query_id": query["query_id"]}
                print(json.dumps({"phase": "QUERY_STARTED", **key}), flush=True)
                started = time.perf_counter()
                options = {}
                if panel == "history":
                    options["legal_interval"] = history_window
                if system == "C1":
                    options["mode"] = "full"
                    if query["query_id"] in contexts:
                        options["query_time_context"] = contexts[query["query_id"]]
                result = None
                try:
                    result = pipeline.retrieve(query["question"], **options)
                    row = {**key, "run_status": "COMPLETED", "result": result}
                    completed += 1
                except Exception as error:  # noqa: BLE001 -- Giữ câu lỗi trong mẫu số của batch.
                    row = {
                        **key,
                        "run_status": "RUN_FAILURE",
                        "error_type": type(error).__name__,
                        "error": str(error),
                    }
                    failed += 1
                row.update(
                    latency_seconds=time.perf_counter() - started,
                    execution_mode="RETRIEVAL_ONLY",
                    generation_evaluated=False,
                )
                traces.write(json.dumps(row, ensure_ascii=False) + "\n")
                traces.flush()
                if row["run_status"] == "COMPLETED":
                    row["result"], row["retrieval"] = project_checkpoint(result, metadata[system])
                else:
                    row["retrieval"] = {"pre_rerank": [], "post_rerank": []}
                stream.write(json.dumps(row, ensure_ascii=False) + "\n")
                stream.flush()
                print(
                    json.dumps(
                        {
                            "phase": "QUERY_FINISHED",
                            **key,
                            "run_status": row["run_status"],
                            "latency_seconds": row["latency_seconds"],
                        }
                    ),
                    flush=True,
                )
    return {
        "execution_mode": "RETRIEVAL_ONLY",
        "completed": completed,
        "failed": failed,
        "generation_evaluated": False,
        "answer_metrics": "NOT_EVALUATED",
    }


def run(plan_path, root):
    """Dùng plan/snapshot và bộ đếm token cũ; chỉ bỏ generation và NLI."""
    args = argparse.Namespace(plan=Path(plan_path), root=Path(root))
    import torch

    from labor_law_rag.evaluation.source_runtime import load_source_queries
    from labor_law_rag.retrieval.b0_pipeline import B0Pipeline
    from labor_law_rag.retrieval.c1_pipeline import C1Pipeline

    if not torch.cuda.is_available():
        raise RuntimeError("Chạy inference retrieval trên Kaggle GPU")
    root = args.root.resolve()
    plan = json.loads(args.plan.read_bytes())
    if plan.get("execution_mode") != "RETRIEVAL_ONLY":
        raise ValueError("Plan phải khóa execution_mode=RETRIEVAL_ONLY")
    config_path = root / plan["paths"]["config"]
    config = json.loads(config_path.read_bytes())

    def path(name):
        value = Path(config[name])
        return value if value.is_absolute() else config_path.parent / value

    budget = config.get("context_token_budget", 4096)
    b0 = B0Pipeline(path("b0_index_dir"), context_token_budget=budget, device=config.get("device"))
    graph_path = path("graph_config_path")
    c1 = C1Pipeline(
        path("c1_index_dir"),
        device=config.get("device"),
        graph_dir=path("graph_dir"),
        graph_config_path=graph_path,
        graph_config=json.loads(graph_path.read_bytes()),
        context_token_budget=budget,
        context_tokenizer=b0.context_tokenizer,
    )
    c1.reranker = b0.reranker
    c1._load_content_graph()
    contexts = {}
    if plan.get("query_time_context"):
        spec = plan["query_time_context"]
        raw = (root / spec["path"]).read_bytes()
        if hashlib.sha256(raw).hexdigest() != spec["sha256"]:
            raise ValueError("Checksum bối cảnh thời gian sai")
        contexts = json.loads(raw)["contexts"]
    queries = []
    for panel, spec in plan["selection"]["panels"].items():
        if panel != "main" and not plan.get("include_supplementary", True):
            continue
        ids = (
            plan.get("main_execution_query_ids", spec["execution_query_ids"])
            if panel == "main"
            else spec["execution_query_ids"]
        )
        if len(ids) != len(set(ids)) or not set(ids) <= set(spec["execution_query_ids"]):
            raise ValueError("Selection trùng hoặc ngoài tập khóa")
        dataset = root / spec["dataset"] if "dataset" in spec else root / spec["gold"] / "cohort"
        by_id = {q["query_id"]: q for q in load_source_queries(dataset)[1]}
        queries.extend((panel, by_id[qid]) for qid in ids)
    output = root / plan["paths"]["output"]
    output.mkdir(parents=True, exist_ok=False)
    receipt = run_queries(
        {"B0": b0, "C1": c1},
        queries,
        output,
        contexts,
        plan["history_query_options"]["legal_interval"],
        {"B0": b0.metadata_rows, "C1": list(c1.metadata_by_row_id.values())},
    )
    scoring = plan["retrieval_scoring"]
    raw_labels = (root / scoring["labels_path"]).read_bytes()
    if hashlib.sha256(raw_labels).hexdigest() != scoring["labels_sha256"]:
        raise ValueError("Checksum nhãn Recall@10 sai")
    labels = {row["query_id"]: row for line in raw_labels.splitlines() if (row := json.loads(line))}
    with (output / "retrieval_results.jsonl").open() as stream:
        rows = [row for line in stream if (row := json.loads(line))["panel"] == "main"]
    scores = score_checkpoints(rows, labels, plan["main_execution_query_ids"])
    (output / "retrieval_scores.json").write_text(json.dumps(scores, ensure_ascii=False, indent=2))
    print(json.dumps({"phase": "RETRIEVAL_SCORES", "systems": scores["systems"]}), flush=True)
    with (output / "retrieval_results.jsonl").open("rb") as stream:
        results_hash = hashlib.file_digest(stream, "sha256").hexdigest()
    receipt.update(
        plan_sha256=hashlib.sha256(args.plan.read_bytes()).hexdigest(),
        code_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        results_sha256=results_hash,
    )
    receipt["outputs_sha256"] = {}
    for filename in (
        "retrieval_results.jsonl",
        "retrieval_traces.jsonl.gz",
        "retrieval_scores.json",
    ):
        with (output / filename).open("rb") as source:
            receipt["outputs_sha256"][filename] = hashlib.file_digest(source, "sha256").hexdigest()
    (output / "retrieval_receipt.json").write_text(json.dumps(receipt, indent=2))
    receipt["status"] = "RETRIEVAL_ONLY_DIAGNOSTIC_FINISHED"
    receipt["expected_native_calls"] = plan["expected_native_calls"]
    if receipt["completed"] + receipt["failed"] != plan["expected_native_calls"]:
        raise ValueError("Số checkpoint khác số lượt đã khóa")
    (output / "completion_receipt.json").write_text(json.dumps(receipt, indent=2))


def main():
    """Đọc đường dẫn gói chạy đã khóa từ CLI."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--plan", type=Path, required=True)
    parser.add_argument("--root", type=Path, required=True)
    args = parser.parse_args()
    run(args.plan, args.root)


if __name__ == "__main__":
    main()
