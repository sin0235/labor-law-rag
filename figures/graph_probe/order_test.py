import json
import pickle
import statistics as S
import sys
from collections import Counter, defaultdict
from pathlib import Path

G = pickle.loads(Path(sys.argv[1]).read_bytes())
N = G["N"]
E = G["E"]
ver2id = {}
id2doc = {}
parent = {}
doc_contains = defaultdict(list)
id_versions = defaultdict(list)
for eid, t, st, s, tt, tg, eb, ng, rid in E:
    if t == "HAS_VERSION":
        ver2id[tg] = s
        id_versions[s].append(tg)
    elif t == "CONTAINS":
        id2doc[tg] = s
        doc_contains[s].append((eid, tg))
    elif t == "STRUCTURAL_PARENT":
        parent[s] = tg
for d in doc_contains:
    doc_contains[d].sort()
pos = {}
for d, lst in doc_contains.items():
    for k, (eid, i) in enumerate(lst):
        pos[i] = (k, len(lst))


def anc(i):
    out = []
    while i in parent and len(out) < 20:
        i = parent[i]
        out.append(i)
    return out


def article_of(i):
    p = N.get(i, {}).get("path") or []
    k = [j for j, x in enumerate(p) if str(x).startswith("ARTICLE:")]
    return (id2doc.get(i), tuple(p[: k[0] + 1])) if k else None


with open(sys.argv[2], encoding="utf-8") as fh:
    rows = [json.loads(line) for line in fh]
pct_admit = []
pct_seed = []
maxpct = []
for r in rows:
    F = {x["unit_id"] for x in r["fused_top"]}
    seedv = [x["source_entity_id"] for x in r["fused_top"]]
    seedi = {ver2id.get(v) for v in seedv} - {None}
    seedanc = set().union(*[set(anc(i)) for i in seedi]) if seedi else set()
    seedart = {article_of(i) for i in seedi} - {None}
    q = []
    for x in r["reranked_top"]:
        if x["unit_id"] in F:
            continue
        i = ver2id.get(x["source_entity_id"])
        if (
            i is None
            or i in seedi
            or i in seedanc
            or set(anc(i)) & seedi
            or article_of(i) in seedart
        ):
            continue
        if id2doc.get(i) in {id2doc.get(j) for j in seedi} and i in pos:
            k, n = pos[i]
            q.append(k / n)
    for i in seedi:
        if i in pos:
            k, n = pos[i]
            pct_seed.append(k / n)
    if q:
        pct_admit.extend(q)
        maxpct.append(max(q))


def hist(x):
    b = Counter(min(int(v * 10), 9) for v in x)
    return [round(100 * b[i] / len(x), 1) for i in range(10)]


print("C-class admitted: n=", len(pct_admit), " percentile-decile histogram (%):", hist(pct_admit))
print("   median percentile", round(S.median(pct_admit), 3))
print(
    "seeds (for comparison) decile histogram (%):",
    hist(pct_seed),
    " median",
    round(S.median(pct_seed), 3),
)
print(
    "per-query max percentile of admitted C: p50",
    round(S.median(maxpct), 3),
    " p90",
    round(sorted(maxpct)[int(0.9 * len(maxpct))], 3),
)
