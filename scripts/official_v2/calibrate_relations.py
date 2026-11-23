"""Đo quan hệ suy từ nội dung so với quan hệ chính thức của 1.111 văn bản cũ (chuẩn = `references` cũ)."""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
import collections
import glob
import json
import sys

sys.path.insert(0, str(ROOT / "src"))
from labor_law_rag.official.relations import document_relations
from labor_law_rag.official.text_relations import Index, text_relations

DOCS = sys.argv[1]
docs = [json.loads(line) for line in Path(DOCS).read_text(encoding="utf-8").splitlines()]
by_id = {d["id"]: d for d in docs}
index = Index(docs)
truth, pred, content = {}, {}, {}
for f in glob.glob(str(ROOT / "data/raw/vbpl/*/*.json")):
    data = json.loads(Path(f).read_text(encoding="utf-8")).get("data") or {}
    sid = str(data.get("id"))
    if sid not in by_id or not data.get("references"):
        continue
    for e in document_relations(sid, data):
        if e["target_id"] in by_id:  # chỉ tính đích mà văn bản đó có trong chỉ mục
            truth.setdefault(sid, set()).add((e["target_id"], e["type"]))
    html = (data.get("documentContent") or {}).get("content") or ""
    content[sid] = html
for sid, html in content.items():
    for e in text_relations(by_id[sid], html, index):
        pred.setdefault(sid, set()).add((e["target_id"], e["type"], e["part"]))
srcs = set(truth) | set(pred)
T = {(s, t) for s, v in truth.items() for t, _ in v}
P = {(s, t) for s, v in pred.items() for t, _, _ in v}
out = {"nguồn có quan hệ chính thức": len(truth), "cặp chính thức": len(T), "cặp suy ra": len(P)}
out["cặp (bỏ qua loại): precision"] = round(len(T & P) / len(P), 3) if P else None
out["cặp (bỏ qua loại): recall"] = round(len(T & P) / len(T), 3) if T else None
types = collections.defaultdict(lambda: [0, 0, 0])
for s, v in truth.items():
    for t, ty in v:
        types[ty][0] += 1
        types[ty][2] += any(t == pt and ty == pty for pt, pty, _ in pred.get(s, ()))
for s, v in pred.items():
    for t, ty, part in v:
        types[ty][1] += 1
out["theo loại (chính thức, suy ra, trúng cả loại)"] = {k: v for k, v in sorted(types.items())}
byp = collections.Counter()
hit = collections.Counter()
for s, v in pred.items():
    for t, ty, part in v:
        byp[(ty, part)] += 1
        hit[(ty, part)] += (s, t) in T
out["precision cặp theo (loại, vị trí)"] = {
    f"{k[0]}/{k[1]}": [byp[k], round(hit[k] / byp[k], 2)] for k in sorted(byp)
}
print(json.dumps(out, ensure_ascii=False, indent=1))
