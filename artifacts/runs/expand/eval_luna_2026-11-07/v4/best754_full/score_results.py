"""Chấm output đã đo trên đúng 158 ID; đối chứng dùng lại inference đóng băng."""

import importlib.util
import json
import math
import statistics
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
PROJECT = ROOT.parents[5]
PACKAGE = PROJECT / "tmp/release_work/release10"
EVAL = ROOT.parents[1]
SCORER = PROJECT / "artifacts/runs/expand/eval_freeze_c1_v49_2026-11-02/code/score_version_panels.py"
sys.path.insert(0, str(PACKAGE / "runtime/code/src"))
sys.path.insert(1, str(PROJECT))
from replay import sha  # noqa: E402


def rows(path):
    return [json.loads(line) for line in Path(path).read_text().splitlines() if line.strip()]


def main():
    target = ROOT / "output/out"
    receipt = json.loads((target / "completion_receipt.json").read_text())
    if receipt["status"] != "FINISHED" or receipt["queries"] != 158:
        raise ValueError("Eval chưa hoàn tất")
    for name in ("results.jsonl", "dense_only.jsonl", "trace_index.jsonl", "replay_assets.json.gz",
                 "replay_runtime_code.tar.gz", "selection158.json", "query_manifest.json"):
        if sha(target / name) != receipt["files"][name]:
            raise ValueError(f"Output khác receipt: {name}")
    selection = json.loads((target / "selection158.json").read_text())
    frozen = {r["query_id"]: r for r in selection["queries"]}
    predictions, dense, traces = (rows(target / name) for name in
                                  ("results.jsonl", "dense_only.jsonl", "trace_index.jsonl"))
    for collection in (predictions, dense, traces):
        keys = [(r["panel"], r["system"], r["query_id"]) for r in collection]
        if len(keys) != 158 or len(set(keys)) != 158 or {k[2] for k in keys} != set(frozen):
            raise ValueError("Thiếu/trùng ID trong output")
    for entry in traces:
        path = target / entry["path"]
        if not path.is_relative_to(target) or sha(path) != entry["sha256"]:
            raise ValueError("Trace thiếu hoặc sai checksum")
    if sha(SCORER) != "e6ea64d788230eeb5916c8c4ff6d2e818acc2214f070c1f132b55d1b47903931":
        raise ValueError("Scorer khác bản đóng băng")
    spec = importlib.util.spec_from_file_location("version_scorer", SCORER)
    scorer = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(scorer)
    source = EVAL / "results_b0_c1_q2_luna.jsonl"
    if sha(source) != "6431a169c7775c9f618cca5970ebf0390d43411190b45810f64a280671ea6609":
        raise ValueError("Output đối chứng đã thay đổi")
    old = [r for r in rows(source) if r["query_id"] in frozen]
    for row in predictions:
        row["system"] = "P1-luna-v4-step754"
    merged = old + predictions
    systems = tuple(dict.fromkeys(r["system"] for r in merged))
    labels = [r for r in rows(PACKAGE / "eval/primary_official_qa/labels.jsonl") if r["query_id"] in frozen]
    metadata = rows(PACKAGE / "corpus/artifacts/indexes/expand/fair_eval_v48_data_repair/c1/metadata/metadata.jsonl")
    summary, scored = scorer.score(merged, labels, scorer.article_ends(metadata),
                                   "PRIMARY_OFFICIAL_QA", "2026-09-04", frozen=frozen,
                                   systems=systems)
    gold = {r["query_id"]: set(r["source_article_keys"]) for r in labels}
    extras = []
    sources = [(r, {"dense_only": r["article_keys"]}) for r in dense]
    sources += [(r, {**r["retrieval"], "pre_rerank_admitted": r.get("retrieval_admitted", [])})
                for r in predictions]
    for row, stages in sources:
        qid = row["query_id"]
        for stage, checkpoint in stages.items():
            ranked = scorer._ranked_articles(checkpoint if row["run_status"] == "COMPLETED" else [])
            ranked = [x[1] if x else None for x in ranked]
            metrics = {}
            for cutoff in (1, 5, 10, 20, 50, 100):
                top = ranked[:cutoff]
                metrics[f"recall@{cutoff}"] = len(set(top) & gold[qid]) / len(gold[qid])
                metrics[f"mrr@{cutoff}"] = next((1 / i for i, x in enumerate(top, 1) if x in gold[qid]), 0.0)
                ideal = sum(1 / math.log2(i + 1) for i in range(1, min(cutoff, len(gold[qid])) + 1))
                metrics[f"binary_ndcg@{cutoff}"] = sum(1 / math.log2(i + 1) for i, x in enumerate(top, 1) if x in gold[qid]) / ideal
            extras.append({"query_id": qid, "stage": stage, "run_status": row["run_status"],
                           "group": frozen[qid]["current_detail"] or frozen[qid]["gold_epoch"],
                           "latency_s": row.get("latency_s"), "metrics": metrics})
    groups = {}
    for group in ("ALL_158", "CURRENT_VERIFIED", "STALE", "MIXED"):
        groups[group] = {}
        for stage in ("dense_only", "pre_rerank", "pre_rerank_admitted", "post_rerank"):
            members = [r for r in extras if r["stage"] == stage and (group == "ALL_158" or r["group"] == group)]
            metrics = {k: statistics.mean(r["metrics"][k] for r in members) for k in members[0]["metrics"]}
            groups[group][stage] = {"count": len(members), "failed": sum(r["run_status"] == "RUN_FAILURE" for r in members), **metrics}
    output = ROOT / "scored"
    output.mkdir(exist_ok=True)
    (output / "summary.json").write_text(json.dumps({"status": "SCORED", "model_calls": 0,
        "query_count": 158, "primary_count": 30, "frozen_scorer_sha256": sha(SCORER),
        "summary": summary, "extra_metrics": groups,
        "limitations": ["nDCG dùng relevance nhị phân cấp Điều, không phải nhãn graded/cấp version",
                        "STALE/MIXED là phân tích phụ; 30 CURRENT_VERIFIED là bảng chính",
                        "Dense thuần không temporal mask; pre_rerank là RRF; admitted là pool sau graph B_pre=100",
                        "Generation không chấm; score version cũ chỉ là proxy theo Điều"]}, ensure_ascii=False, indent=2))
    for name, collection in (("scored_queries.jsonl", scored), ("extra_metrics.jsonl", extras)):
        (output / name).write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in collection))
    print(json.dumps({"status": "SCORED", "primary_count": 30, "queries": 158}))


if __name__ == "__main__":
    main()
