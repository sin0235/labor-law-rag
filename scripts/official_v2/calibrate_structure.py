"""So bộ bóc Điều mới với cấu trúc cũ (v51) trên các văn bản có ở cả hai."""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
import collections
import glob
import json
import sys

sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "src"))
import score_panel as sp

from labor_law_rag.official.structure import parse_articles

legacy = collections.defaultdict(set)
for line in (
    Path(
        str(
            ROOT
            / "artifacts/indexes/expand/rebuild_2026-11-14_c1_v51layer/c1/metadata/metadata.jsonl"
        )
    )
    .read_text(encoding="utf-8")
    .splitlines()
):
    r = json.loads(line)
    k = sp._article_key(r)
    if k and "::article:" in k:
        num, label = k.split("::article:")
        legacy[num].add(label)
rows = []
skip = collections.Counter()
raws = []
for f in glob.glob(str(ROOT / "data/raw/vbpl/*/*.json")):
    d = json.loads(Path(f).read_text(encoding="utf-8")).get("data") or {}
    if d.get("docNum") in legacy:
        raws.append(d)
count = collections.Counter(d["docNum"] for d in raws)
seen = set()
dup_labels = 0
for d in raws:
    num = d["docNum"]
    if num in seen:
        continue
    seen.add(num)
    html = (d.get("documentContent") or {}).get("content") or ""
    if count[num] > 1:
        skip["số hiệu trùng nhiều bản raw"] += 1
        continue
    if len(html) < 400 or "<p" not in html and "<div" not in html:
        skip["nội dung rỗng"] += 1
        continue
    arts = parse_articles(html)
    labels = [a["label"] for a in arts]
    dup_labels += len(labels) - len(set(labels))
    mine = set(labels)
    old = legacy[num]
    rows.append((num, len(old), len(mine), len(old & mine)))
print("bỏ qua:", dict(skip), "| nhãn Điều lặp trong cùng văn bản:", dup_labels)
exact = sum(1 for _, o, m, i in rows if o == m == i)
to = sum(r[1] for r in rows)
tm = sum(r[2] for r in rows)
ti = sum(r[3] for r in rows)
print("văn bản chung:", len(rows), "| khớp tuyệt đối tập Điều:", exact)
print(
    "Điều cũ:",
    to,
    "| Điều mới:",
    tm,
    "| giao:",
    ti,
    "| recall",
    round(ti / to, 3),
    "| precision",
    round(ti / tm, 3),
)
worst = sorted(rows, key=lambda r: -(r[1] - r[3]))[:8]
print("văn bản lệch nhiều nhất (số hiệu, cũ, mới, giao):", worst)
