"""Đo rút trích dẫn mới so với gold cũ (label_audit, 178 câu) và protection keys cũ (1.801 câu)."""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
import collections
import json
import sys

sys.path.insert(0, str(ROOT / "src"))
from labor_law_rag.official.citations import CitationIndex

D = str(ROOT / "data/processed/official_v2/2026-11-18/")
docs = [
    json.loads(line)
    for line in Path(D + "documents.jsonl").read_text(encoding="utf-8").splitlines()
]
labels = collections.defaultdict(set)
for line in Path(D + "provisions.jsonl").read_text(encoding="utf-8").splitlines():
    r = json.loads(line)
    if r["kind"] == "article" and "~" not in r["label"]:
        labels[r["doc_id"]].add(r["label"])
index = CitationIndex(docs, labels)
qa = {}
for line in Path(D + "qa.jsonl").read_text(encoding="utf-8").splitlines():
    r = json.loads(line)
    if r["parse_status"] == "OK":
        qa[r["query_id"]] = r
gold = {}
for line in (
    Path(str(ROOT / "data/processed/expand/evaluation/eval_freeze_2026-11-09_v3/label_audit.jsonl"))
    .read_text(encoding="utf-8")
    .splitlines()
):
    r = json.loads(line)
    gold[r["query_id"]] = {g["article_key"] for g in r["gold"]}
prot = {}
for line in (
    Path(
        str(
            ROOT / "data/processed/expand/evaluation/official_qa_source_2026-11-01_v1/records.jsonl"
        )
    )
    .read_text(encoding="utf-8")
    .splitlines()
):
    r = json.loads(line)
    if r.get("protection_article_keys"):
        prot[r["query_id"]] = set(r["protection_article_keys"])
pred, pred_all, ures = {}, {}, {}
for qid, r in qa.items():
    cites, unres = index.extract(r["answer"], r["publication_date"])
    ures[qid] = unres
    pred_all[qid] = {c["article_key"] for c in cites}
    pred[qid] = {c["article_key"] for c in cites if not c["quoted"]}


def score(truth, name):
    ids = [q for q in truth if q in qa]
    tp = sum(len(truth[q] & pred[q]) for q in ids)
    tn = sum(len(truth[q]) for q in ids)
    pn = sum(len(pred[q]) for q in ids)
    full = sum(truth[q] <= pred[q] for q in ids)
    nonempty = sum(bool(pred[q]) for q in ids)
    print(
        f"{name}: câu {len(ids)} | gold {tn} | suy ra {pn} | trúng {tp} | recall {tp / tn:.3f} | precision {tp / pn:.3f} | câu đủ gold {full} | câu có kết quả {nonempty}"
    )
    return ids


ids = score(gold, "label_audit (không tính Điều trong trích dẫn nguyên văn)")
score(prot, "protection_keys")
save = pred
pred = pred_all
score(gold, "label_audit (tính cả trích dẫn nguyên văn)")
pred = save
n = sum(1 for q in qa if pred[q])
print(
    "trên mọi Q&A:",
    len(qa),
    "| câu có ít nhất một Điều trích:",
    n,
    "| tổng Điều:",
    sum(len(v) for v in pred.values()),
)
miss = [
    (q, sorted(gold[q] - pred[q])[:2], sorted(pred[q] - gold[q])[:2])
    for q in ids
    if gold[q] - pred[q]
][:4]
for m in miss:
    print("thiếu:", m)

complete = [q for q in qa if pred[q] and not ures[q]]
print(
    "câu có ít nhất một Điều trích:",
    sum(bool(pred[q]) for q in qa),
    "| câu gold đầy đủ (không có trích dẫn chưa giải được):",
    len(complete),
)
print("lý do chưa giải được:", collections.Counter(u["reason"] for q in qa for u in ures[q]))
cg = [q for q in complete if q in gold]
print(
    "câu đầy đủ có trong label_audit:",
    len(cg),
    "| trong đó gold cũ ⊆ suy ra:",
    sum(gold[q] <= pred[q] for q in cg),
    "| suy ra == gold cũ:",
    sum(gold[q] == pred[q] for q in cg),
)
