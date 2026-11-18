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
sp_dir = Counter()
for eid, t, st, s, tt, tg, eb, ng, rid in E:
    if t == "HAS_VERSION":
        ver2id[tg] = s
    elif t == "CONTAINS":
        id2doc[tg] = s
    elif t == "STRUCTURAL_PARENT":
        ps, pt = N.get(s, {}).get("path") or [], N.get(tg, {}).get("path") or []
        if len(pt) < len(ps) and ps[: len(pt)] == pt:
            parent[s] = tg
            sp_dir["src=child"] += 1
        elif len(ps) < len(pt) and pt[: len(ps)] == ps:
            parent[tg] = s
            sp_dir["src=parent"] += 1
        else:
            sp_dir["unclear"] += 1
    elif t == "REFERENCES":
        refs[s].add(tg)
        rrefs[tg].add(s)
print("STRUCTURAL_PARENT direction:", sp_dir)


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
cls_tot = Counter()
per_q = []
for r in rows:
    F = {x["unit_id"] for x in r["fused_top"]}
    seedv = {x["source_entity_id"] for x in r["fused_top"]}
    seedi = {ver2id.get(v) for v in seedv} - {None}
    seedanc = set()
    for i in seedi:
        seedanc.update(anc(i))
    seeddesc_roots = seedi
    seeddoc = {id2doc.get(i) for i in seedi} - {None}
    seedart = {article_of(i) for i in seedi} - {None}
    seedref = set()
    for v in seedv:
        seedref |= refs.get(v, set()) | rrefs.get(v, set())
    c = Counter()
    for x in r["reranked_top"]:
        if x["unit_id"] in F:
            continue
        v = x["source_entity_id"]
        i = ver2id.get(v)
        if i is None:
            c["NOT_IN_V49_GRAPH"] += 1
            continue
        a = anc(i)
        if i in seedi:
            k = "A_same_identity_other_version"
        elif i in seedanc:
            k = "B1_ancestor_of_seed (Dieu/Khoan cha)"
        elif set(a) & seedi:
            k = "B2_descendant_of_seed (Khoan/Diem con)"
        elif article_of(i) in seedart:
            k = "B3_same_article_other_branch"
        elif v in seedref or i in seedref or (set(a) & seedref):
            k = "D_REFERENCES_neighbor"
        elif id2doc.get(i) in seeddoc:
            k = "C_same_document_other_article"
        else:
            k = "E_other_document"
        c[k] += 1
    cls_tot.update(c)
    per_q.append(c)
tot = sum(cls_tot.values())
for k, v in sorted(cls_tot.items()):
    print(f"{k:45s} {v:6d} {100 * v / tot:5.1f}%  q>0={sum(1 for c in per_q if c[k])}")
