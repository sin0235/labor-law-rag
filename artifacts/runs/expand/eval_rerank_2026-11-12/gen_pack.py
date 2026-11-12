"""Sinh kernel thử khe reranker trên panel thống nhất 143 câu (replay tại ngày đăng).

Đối chứng không train: thay `BAAI/bge-reranker-v2-m3` bằng `AITeamVN/Vietnamese_Reranker` (fine-tune từ chính model
đó, theo model card), giữ nguyên mọi thứ khác của khung C1 v49 (corpus, dense, fusion, graph, budget, chính sách cửa
sổ max_length/batch_size của reranker). Hai lượt: dense C1 (BGE-M3 gốc) và dense C1-AITeamVN.

Code kernel dẫn xuất từ `eval_luna_2026-11-09/q2_pub/run_q2_pub.py` bằng các phép thay chuỗi dưới đây (mỗi phép phải
khớp đúng một lần), dùng lại nguyên gói hỗ trợ `mefixbugswith/tlcn-q2pub-support` đã khóa checksum. 3 câu SMOKE chạy
với reranker GỐC và phải khớp chữ ký đóng băng trước khi đổi reranker.

Chạy: python3 -I gen_pack.py. Không gọi mạng, không gửi gì lên Kaggle.
"""

import hashlib
import json
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
HERE = Path(__file__).resolve().parent
Q2 = ROOT / "artifacts/runs/expand/eval_luna_2026-11-09/q2_pub"
FROZEN = ROOT / "artifacts/runs/expand/eval_luna_2026-11-07/results_b0_c1_q2_luna.jsonl"
ACCOUNT = "mefixbugswith"
RERANKER = {
    "name": "AITeamVN/Vietnamese_Reranker",
    "revision": "f536976248403314225d7fdfdbc87f0e9516a54e",
}
SUFFIX = "+RR-AITeamVN"
SYSTEMS = {"C1": "c1", "C1-AITeamVN": "aiteamvn"}

EDITS = [
    (
        'SYSTEM = "__SYSTEM__"\n',
        'SYSTEM = "__SYSTEM__"\nOUT_SYSTEM = SYSTEM + "__SUFFIX__"\nNEW_RERANKER = __RERANKER__\n',
    ),
    (
        'keep = ("unit_id", "source_entity_id", "row_id", "score", "rank")',
        'keep = ("unit_id", "source_entity_id", "row_id", "score", "rank", "reranker_score")',
    ),
    (
        """        elif SYSTEM == "C1-BM25":
            pipeline = C1Pipeline(base.PROJECT / base.C1_INDEX, graph_dir=base.PROJECT / base.GRAPH,
                                  graph_config=config, context_token_budget=base.BUDGET, dense_enabled=False)
""",
        """        elif SYSTEM == "C1":
            pipeline = C1Pipeline(base.PROJECT / base.C1_INDEX, graph_dir=base.PROJECT / base.GRAPH,
                                  graph_config=config, context_token_budget=base.BUDGET)
            if pipeline.dense is None:
                pipeline.dense = DenseRetriever(pipeline.index_dir / "dense", pipeline.metadata_dir)
""",
    ),
    (
        """        STATE["phase"] = "FULL_REPLAY"
""",
        """        # Đổi reranker sau khi parity với reranker gốc đã qua: chỉ đổi trọng số, giữ max_length/batch_size/cửa sổ.
        STATE["phase"] = "SWAP_RERANKER"
        import labor_law_rag.retrieval.c1_pipeline as c1_module
        import labor_law_rag.retrieval.reranker as reranker_module

        for module, names in ((c1_module, ("_RERANKER_NAME", "_RERANKER_REVISION")),
                              (reranker_module, ("_MODEL_NAME", "_MODEL_REVISION"))):
            for name in names:
                if not isinstance(getattr(module, name, None), str):
                    raise RuntimeError(f"Code đóng băng không có {module.__name__}.{name}; không đổi được reranker")
        old_info = dict(pipeline.reranker.model_info)
        pipeline.reranker = None
        gc.collect()
        torch.cuda.empty_cache()
        c1_module._RERANKER_NAME = reranker_module._MODEL_NAME = NEW_RERANKER["name"]
        c1_module._RERANKER_REVISION = reranker_module._MODEL_REVISION = NEW_RERANKER["revision"]
        pipeline.reranker = reranker_module.B0Reranker(
            device=pipeline.device, max_length=pipeline.reranker_max_length,
            batch_size=pipeline.reranker_batch_size)
        new_info = dict(pipeline.reranker.model_info)
        if new_info["name"] != NEW_RERANKER["name"] or new_info["revision"] != NEW_RERANKER["revision"]:
            raise RuntimeError("Reranker mới không nạp đúng model pin")
        log("reranker_swapped", old=old_info, new=new_info,
            base_model=getattr(pipeline.reranker.model.config, "_name_or_path", None))
        (OUT / "reranker_swap_receipt.json").write_text(json.dumps({"old": old_info, "new": new_info}, indent=2))

        STATE["phase"] = "FULL_REPLAY"
""",
    ),
    (
        'row = {"panel": panel, "system": SYSTEM, "query_id": qid, "legal_as_of": day}',
        (
            'row = {"panel": panel, "system": OUT_SYSTEM, "dense_system": SYSTEM, "reranker": NEW_RERANKER,\n'
            '                       "query_id": qid, "legal_as_of": day}'
        ),
    ),
    (
        "expected = {(p, SYSTEM, q) for p, q, _ in queries}",
        "expected = {(p, OUT_SYSTEM, q) for p, q, _ in queries}",
    ),
    (
        '"status": "FINISHED", "system": SYSTEM, "queries"',
        '"status": "FINISHED", "system": OUT_SYSTEM, "dense_system": SYSTEM, "reranker": NEW_RERANKER, "queries"',
    ),
]


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


support_sha = sha(Q2 / f"support_{ACCOUNT}/support_manifest.json")
smoke = json.loads((Q2 / f"support_{ACCOUNT}/q2_asof.json").read_text())
assert len(smoke["as_of"]) == 143
ref = (Q2 / "aiteamvn/run_q2_pub.py").read_text()
smoke_ids = [
    line.split('"')[1] for line in ref.splitlines() if line.strip().startswith('"official-qa:')
]
assert len(smoke_ids) == 3 and f'"{support_sha}"' in ref

expected = {s: {} for s in SYSTEMS}
for line in FROZEN.open():
    r = json.loads(line)
    if r["system"] in SYSTEMS and r["query_id"] in smoke_ids:
        assert r["run_status"] == "COMPLETED"
        expected[r["system"]][r["query_id"]] = hashlib.sha256(
            json.dumps(r["retrieval"], sort_keys=True).encode()
        ).hexdigest()
assert all(len(v) == 3 for v in expected.values())

template = (Q2 / "run_q2_pub.py").read_text()
for old, new in EDITS:
    assert template.count(old) == 1, old
    template = template.replace(old, new)
base_meta = json.loads((Q2 / "aiteamvn/kernel-metadata.json").read_text())
for system, tag in SYSTEMS.items():
    out = HERE / tag
    shutil.rmtree(out, ignore_errors=True)
    out.mkdir()
    code = (
        template.replace("__SYSTEM__", system)
        .replace("__SUFFIX__", SUFFIX)
        .replace("__RERANKER__", json.dumps(RERANKER))
        .replace("__SUPPORT_SHA__", support_sha)
        .replace("__SMOKE_EXPECTED__", json.dumps(expected[system], indent=4))
    )
    compile(code, f"{tag}/run_rr_pub.py", "exec")
    (out / "run_rr_pub.py").write_text(code)
    meta = dict(base_meta)
    meta.update(
        id=f"{ACCOUNT}/tlcn-rrpub-{tag}", title=f"TLCN rr pub {tag}", code_file="run_rr_pub.py"
    )
    meta["dataset_sources"] = [
        "phctontrn/vn-labor-law-rag-c1-v49",
        f"{ACCOUNT}/tlcn-q2pub-support",
    ]
    meta["kernel_sources"] = ["phctontrn/tlcn-c1-dense-aiteamvn"] if system == "C1-AITeamVN" else []
    (out / "kernel-metadata.json").write_text(json.dumps(meta, indent=2))
    print(system, tag, sha(out / "run_rr_pub.py")[:16], expected[system])
print("support sha", support_sha)
