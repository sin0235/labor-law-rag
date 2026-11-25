import json
import pickle
import sys
from collections import Counter, defaultdict
from pathlib import Path

G = pickle.loads(Path(sys.argv[1]).read_bytes())
N = G["N"]
E = G["E"]
ver2id = {}
id2doc = {}
parent = {}
refs = defaultdict(set)
rrefs = defaultdict(set)
for eid, t, st, s, tt, tg, eb, ng, rid in E:
    if t == "HAS_VERSION":
        ver2id[tg] = s
    elif t == "CONTAINS":
        id2doc[tg] = s
    elif t == "STRUCTURAL_PARENT":
        parent[s] = tg
    elif t == "REFERENCES":
        refs[s].add(tg)
        rrefs[tg].add(s)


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


def classify(v, seedv, seedi, seedanc, seedart, seedref, seeddoc):
    i = ver2id.get(v)
    if i is None:
        return "NOT_IN_GRAPH"
    a = anc(i)
    if i in seedi:
        return "A_same_identity"
    if i in seedanc or set(a) & seedi or article_of(i) in seedart:
        return "B_same_article"
    if v in seedref or i in seedref or set(a) & seedref:
        return "D_references"
    if id2doc.get(i) in seeddoc:
        return "C_same_document"
    return "E_other_document"


with open(sys.argv[2], encoding="utf-8") as fh:
    rows = [json.loads(line) for line in fh]
u10 = Counter()
new10 = Counter()
u10_q = Counter()
for r in rows:
    F = {x["unit_id"] for x in r["fused_top"]}
    seedv = {x["source_entity_id"] for x in r["fused_top"]}
    seedi = {ver2id.get(v) for v in seedv} - {None}
    seedanc = set().union(*[set(anc(i)) for i in seedi])
    seedart = {article_of(i) for i in seedi} - {None}
    seedref = set().union(*[refs.get(v, set()) | rrefs.get(v, set()) for v in seedv])
    seeddoc = {id2doc.get(i) for i in seedi} - {None}
    preA = {a for a in r["retrieval"]["pre_rerank"] if a}
    seen = []
    qcls = set()
    for x, a in zip(r["reranked_top"], r["retrieval"]["post_rerank"]):
        if a is not None and a not in seen:
            seen.append(a)
            first = True
        else:
            first = False
        if len(seen) > 10:
            break
        if x["unit_id"] in F:
            continue
        k = classify(x["source_entity_id"], seedv, seedi, seedanc, seedart, seedref, seeddoc)
        u10[k] += 1
        qcls.add(k)
        if first and a not in preA:
            new10[k] += 1
    for k in qcls:
        u10_q[k] += 1
print("graph units inside post top-10 Dieu window, by class:", dict(u10))
print("  queries having such unit:", dict(u10_q))
print(
    "NEW Dieu (not in RRF100) brought into post top-10, by class:",
    dict(new10),
    " total",
    sum(new10.values()),
)
