"""Sinh gói replay Q2 ngày đăng: support dataset chung và hai thư mục kernel (C1-BM25, C1-AITeamVN).

Chạy: python3 -I gen_pack.py. Không gọi mạng, không gửi gì lên Kaggle.
"""

import hashlib
import json
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parents[5]
HERE = Path(__file__).resolve().parent
EVAL = ROOT / "artifacts/runs/expand/eval_luna_2026-11-09"
FROZEN = ROOT / "artifacts/runs/expand/eval_luna_2026-11-07/results_b0_c1_q2_luna.jsonl"
AUDIT = ROOT / "data/processed/expand/evaluation/eval_freeze_2026-11-09_v3/label_audit.jsonl"
SELECTION = ROOT / "artifacts/reports/expand/current_verified_2026-11-08/selection_manifest.json"
SMOKE = (
    "official-qa:48bb546c50d0cef3e4ef",
    "official-qa:4660ebf67f76101f7492",
    "official-qa:a3e02a0bc3f597407d6b",
)
# C1-BM25 chỉ cần gói dữ liệu (llllluuuuu đọc được); C1-AITeamVN cần bundle kernel của phctontrn.
SYSTEMS = {"C1-BM25": "bm25", "C1-AITeamVN": "aiteamvn"}
ACCOUNTS = {"C1-BM25": "mefixbugswith", "C1-AITeamVN": "mefixbugswith"}


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


audit = {a["query_id"]: a for a in map(json.loads, AUDIT.open())}
primary = json.loads(SELECTION.read_text())["primary_query_ids"]
a_ids = [q for q in primary if all(g["gate_valid_at_publication"] for g in audit[q]["gold"])]
b_ids = [q for q, a in audit.items() if a["frame_v3"] == "REPLAY_AT_PUBLICATION"]
ids = sorted(set(a_ids) | set(b_ids))
assert len(a_ids) == 29 and len(b_ids) == 114 and len(ids) == 143
asof = {q: audit[q]["publication_date"] for q in ids}

support = HERE / "support"
shutil.rmtree(support, ignore_errors=True)
support.mkdir()
src = EVAL / "replay_a29/support"
for name in ("runtime_base.py", "graph_lineage_v49.tar.bin", "model_publication.json"):
    shutil.copy(src / name, support / name)
(support / "q2_asof.json").write_text(
    json.dumps(
        {
            "as_of": asof,
            "basis": "ngày đăng Q&A (proxy, không phải legal_as_of của vụ việc)",
            "schema": 1,
            "source": "eval_freeze_2026-11-09_v3/label_audit.jsonl; 29 câu CURRENT_VERIFIED qua cổng + 114 câu REPLAY_AT_PUBLICATION",
            "responsible_person": "Trần Phúc Toàn",
        },
        indent=1,
        ensure_ascii=False,
        sort_keys=True,
    )
)
files = {
    n: sha(support / n)
    for n in (
        "runtime_base.py",
        "graph_lineage_v49.tar.bin",
        "model_publication.json",
        "q2_asof.json",
    )
}
(support / "support_manifest.json").write_text(
    json.dumps(
        {"files": files, "responsible_person": "Trần Phúc Toàn"}, indent=1, ensure_ascii=False
    )
)
support_sha = sha(support / "support_manifest.json")
for account in sorted(set(ACCOUNTS.values())):
    folder = HERE / f"support_{account}"
    shutil.rmtree(folder, ignore_errors=True)
    shutil.copytree(support, folder)
    (folder / "dataset-metadata.json").write_text(
        json.dumps(
            {
                "id": f"{account}/tlcn-q2pub-support",
                "title": "TLCN q2 pub support",
                "licenses": [{"name": "other"}],
            }
        )
    )
shutil.rmtree(support)

expected = {s: {} for s in SYSTEMS}
for line in FROZEN.open():
    r = json.loads(line)
    if r["system"] in SYSTEMS and r["query_id"] in SMOKE:
        assert r["run_status"] == "COMPLETED"
        expected[r["system"]][r["query_id"]] = hashlib.sha256(
            json.dumps(r["retrieval"], sort_keys=True).encode()
        ).hexdigest()
assert all(len(v) == 3 for v in expected.values())

template = (HERE / "run_q2_pub.py").read_text()
base_meta = json.loads((EVAL / "replay_pub/kernel-metadata.json").read_text())
for system, tag in SYSTEMS.items():
    out = HERE / tag
    shutil.rmtree(out, ignore_errors=True)
    out.mkdir()
    code = (
        template.replace("__SYSTEM__", system)
        .replace("__SUPPORT_SHA__", support_sha)
        .replace("__SMOKE_EXPECTED__", json.dumps(expected[system], indent=4))
    )
    (out / "run_q2_pub.py").write_text(code)
    meta = dict(base_meta)
    account = ACCOUNTS[system]
    meta.update(
        id=f"{account}/tlcn-q2pub-{tag}", title=f"TLCN q2 pub {tag}", code_file="run_q2_pub.py"
    )
    meta["dataset_sources"] = ["phctontrn/vn-labor-law-rag-c1-v49", f"{account}/tlcn-q2pub-support"]
    meta["kernel_sources"] = ["phctontrn/tlcn-c1-dense-aiteamvn"] if system == "C1-AITeamVN" else []
    (out / "kernel-metadata.json").write_text(json.dumps(meta, indent=2))
print("support sha", support_sha, "queries", len(ids))
