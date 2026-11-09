"""Fixture dùng output 580 để kiểm scorer 158 câu; không tạo kết quả benchmark mới."""

import importlib.util
import json
from pathlib import Path


def test_rescore_keeps_158_ids_and_30_primary(tmp_path, monkeypatch):
    spec = importlib.util.spec_from_file_location("score_results", Path(__file__).with_name("score_results.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    from replay import sha

    original_root = module.ROOT
    selection_path = original_root / "support/selection158.json"
    selection = json.loads(selection_path.read_text())
    ids = {r["query_id"] for r in selection["queries"]}
    old = module.rows(module.EVAL / "results_b0_c1_q2_luna.jsonl")
    predictions = [dict(r, system="P1") for r in old
                   if r["query_id"] in ids and r["system"] == "P1-luna-v4-step580"]
    assert len(predictions) == 158
    target = tmp_path / "output/out"
    target.mkdir(parents=True)
    (target / "traces").mkdir()
    traces = []
    dense = []
    for i, row in enumerate(predictions):
        path = target / f"traces/{i}.json.gz"
        path.write_bytes(b"fixture")
        traces.append({"panel": row["panel"], "system": "P1", "query_id": row["query_id"],
                       "path": f"traces/{i}.json.gz", "sha256": sha(path)})
        dense.append({"panel": row["panel"], "system": "P1", "query_id": row["query_id"],
                      "run_status": row["run_status"], "article_keys": row["retrieval"]["pre_rerank"]})
    for name, values in (("results.jsonl", predictions), ("dense_only.jsonl", dense), ("trace_index.jsonl", traces)):
        (target / name).write_text("".join(json.dumps(r) + "\n" for r in values))
    (target / "selection158.json").write_text(selection_path.read_text())
    for name in ("replay_assets.json.gz", "replay_runtime_code.tar.gz", "query_manifest.json"):
        (target / name).write_bytes(b"fixture")
    files = {p.name: sha(p) for p in target.iterdir() if p.is_file()}
    (target / "completion_receipt.json").write_text(json.dumps({
        "status": "FINISHED", "queries": 158, "files": files}))
    monkeypatch.setattr(module, "ROOT", tmp_path)
    module.main()
    summary = json.loads((tmp_path / "scored/summary.json").read_text())
    assert summary["summary"]["ALL"]["query_count"] == 158
    assert summary["summary"]["CURRENT_VERIFIED"]["query_count"] == 30
    assert "CURRENT_UNVERIFIED" not in summary["summary"]
    for stage in ("pre_rerank", "post_rerank"):
        for values in summary["summary"]["CURRENT_VERIFIED"][stage].values():
            assert values["P1-luna-v4-step754"] == values["P1-luna-v4-step580"]
