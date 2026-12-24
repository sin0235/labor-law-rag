"""Lập và áp phần sửa corpus v2 r6 -> r7 (22/11/2026, Toàn duyệt qua câu hỏi chọn):
- loại văn bản loại "Bản dịch văn bản" (bản dịch tiếng Anh, không gold) và "Văn bản hợp nhất" (chép lại luật gốc, không có
  ngày hết hiệu lực), như luật đã loại "Văn bản hệ thống hóa";
- nhóm văn bản nạp trùng (cùng số hiệu, loại, tiêu đề chuẩn hóa) có >= 90% unit gần trùng hai chiều: giữ một bản (bản được
  gold đánh giá dùng nhiều nhất, rồi positive train, rồi bản có ngày hết hiệu lực, rồi id nhỏ), bản kia bỏ và ánh xạ sang
  bản giữ theo cùng nhãn Điều; hai bản lệch hiệu lực thì bản giữ lấy ngày hết hiệu lực sớm nhất có ghi (ghi CONFLICT);
- cụm giữ ra: Điều A_dev/A_test, bản ánh xạ của chúng và Điều gần trùng (article_equiv) của chúng không được là positive
  hay negative của câu train.

  plan  --root R6 --out corpus_fixes.json
  apply --old R6 --new R7 --fixes corpus_fixes.json --train-dir datasets/final_fix_tv --eval ...
"""

import argparse
import collections
import json
import re
import unicodedata
from pathlib import Path

DROP_TYPES = ("Bản dịch văn bản", "Văn bản hợp nhất")


def rows(path):
    with open(path, encoding="utf-8") as h:
        for line in h:
            if line.strip():
                yield json.loads(line)


def art(uid):
    doc, _, rest = uid.split(":", 2)
    return f"{doc}:{rest.split('#')[0].split(':')[-1]}"


def nnum(s):
    return re.sub(r"\s+", "", unicodedata.normalize("NFC", s or "")).upper()


def ntitle(s):
    return re.sub(r"\W+", "", unicodedata.normalize("NFC", s or "").lower())


def cmd_plan(args):
    root = args.root
    docs = {d["id"]: d for d in rows(root / "documents.jsonl")}
    units = collections.defaultdict(list)
    for u in rows(root / "units.jsonl"):
        units[u["doc_id"]].append(u["unit_id"])
    grp = {r["unit_id"]: r["group"] for r in rows(root / "near_duplicates.jsonl")}
    drop_types = {d: docs[d]["doc_type"] for d in units if docs[d]["doc_type"] in DROP_TYPES}
    use_eval, use_train = collections.Counter(), collections.Counter()
    for path in (root / "datasets").glob("*.jsonl"):
        for r in rows(path):
            for g in r.get("gold", []):
                use_eval[g.split(":")[0]] += 1
    for path in (root / args.train_dir).glob("*.jsonl"):
        for r in rows(path):
            for d in {u.split(":")[0] for u in r["positives"]}:
                use_train[d] += 1
    groups = collections.defaultdict(list)
    for d in units:
        if d not in drop_types:
            groups[(nnum(docs[d]["number"]), docs[d]["doc_type"], ntitle(docs[d]["title"]))].append(
                d
            )

    def share(a, b):
        gb = {grp.get(u) for u in units[b]} - {None}
        return sum(grp.get(u) in gb for u in units[a]) / max(len(units[a]), 1)

    dedup, overrides, skipped = {}, {}, []
    for key, ids in groups.items():
        if len(ids) != 2:
            if len(ids) > 2:
                skipped.append([key[0], ids, "nhóm > 2 bản, không gộp"])
            continue
        a, b = ids
        s = min(share(a, b), share(b, a))
        if s < 0.9:
            skipped.append([key[0], ids, f"trùng {s:.2f} < 0,9"])
            continue
        keep = max(
            ids,
            key=lambda d: (
                use_eval[d],
                use_train[d],
                docs[d]["valid_to"] is not None,
                -int(re.sub(r"\D", "", d) or 0),
            ),
        )
        drop = b if keep == a else a
        dedup[drop] = keep
        ends = [docs[d]["valid_to"] for d in ids if docs[d]["valid_to"]]
        starts = [docs[d]["valid_from"] for d in ids if docs[d]["valid_from"]]
        if (
            len({docs[d]["valid_to"] for d in ids}) > 1
            or len({docs[d]["valid_from"] for d in ids}) > 1
        ):
            overrides[keep] = {
                "valid_from": max(starts) if starts else None,
                "valid_to": min(ends) if ends else None,
                "note": "CONFLICT giữa hai bản nạp trùng: "
                + "; ".join(
                    f"{d}: {docs[d]['valid_from']}..{docs[d]['valid_to']} ({docs[d].get('eff_status')})"
                    for d in ids
                ),
            }
    out = {
        "drop_doc_types": list(DROP_TYPES),
        "drop_docs_by_type": drop_types,
        "dedup": dedup,
        "validity_override": overrides,
        "skipped_groups": skipped,
        "stats": {
            "drop_by_type": dict(collections.Counter(drop_types.values())),
            "dedup_groups": len(dedup),
            "validity_conflicts": len(overrides),
            "units_removed": sum(len(units[d]) for d in list(drop_types) + list(dedup)),
        },
    }
    args.out.write_text(json.dumps(out, ensure_ascii=False, indent=1))
    print(json.dumps(out["stats"], ensure_ascii=False))


def cmd_apply(args):
    old, new = args.old, args.new
    fixes = json.loads(args.fixes.read_text(encoding="utf-8"))
    dropped_types, dedup = set(fixes["drop_docs_by_type"]), fixes["dedup"]
    import sys

    sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "src"))
    from labor_law_rag.official.corpus.validity import in_force

    new_units, units_of, valid = set(), collections.defaultdict(list), {}
    for u in rows(new / "units.jsonl"):
        new_units.add(u["unit_id"])
        units_of[art(u["unit_id"])].append(u["unit_id"])
        valid[u["unit_id"]] = {k: u[k] for k in ("valid_from", "valid_to", "end_known")}

    def live(uid, when):  # cùng luật fix_train_v2: câu có ngày hỏi chỉ nhận unit còn hiệu lực
        return not when or in_force(valid[uid], when)

    grp = {r["unit_id"]: r["group"] for r in rows(old / "near_duplicates.jsonl")}
    text_old = {}
    for u in rows(old / "units.jsonl"):
        if u["doc_id"] in dedup:
            text_old[u["unit_id"]] = u["text_raw"]
    text_new = {}
    keep_docs = set(dedup.values())
    for u in rows(new / "units.jsonl"):
        if u["doc_id"] in keep_docs:
            text_new[u["unit_id"]] = u["text_raw"]
    stats = collections.Counter()

    def map_unit(uid):
        doc = uid.split(":", 1)[0]
        if doc in dropped_types:
            return None
        if doc not in dedup:
            return uid if uid in new_units else None
        cand = dedup[doc] + uid[len(doc) :]
        same = cand in text_new and (
            text_new[cand] == text_old.get(uid)
            or (grp.get(uid) is not None and grp.get(uid) == grp.get(cand))
        )
        stats["dedup_unit_mapped" if same else "dedup_unit_unmapped"] += 1
        return cand if same else None

    def map_art(a):
        doc = a.split(":", 1)[0]
        if doc in dropped_types:
            return None
        if doc in dedup:
            a = dedup[doc] + a[len(doc) :]
        return a if units_of.get(a) else None

    split = json.loads((old / "split_articles.json").read_text(encoding="utf-8"))
    a_dev = sorted({m for a in split["a_dev"] if (m := map_art(a))})
    a_test = sorted({m for a in split["a_test"] if (m := map_art(a))})
    stats["a_dev"], stats["a_test"] = len(a_dev), len(a_test)
    (new / "split_articles.json").write_text(
        json.dumps({**split, "a_dev": a_dev, "a_test": a_test}, ensure_ascii=False)
    )
    eq = collections.defaultdict(set)
    for p in rows(old / "article_equiv.jsonl"):
        a, b = map_art(p["a"]), map_art(p["b"])
        if a and b and a != b:
            eq[a].add(b)
            eq[b].add(a)
    held = set(a_dev) | set(a_test)
    cluster = held | {e for a in held for e in eq[a]}
    stats["held"], stats["held_cluster"] = len(held), len(cluster)
    # câu train
    official_train = set()
    src, dst = old / args.train_dir, new / args.train_dir
    dst.mkdir(parents=True, exist_ok=True)
    for path in sorted(src.glob("*.jsonl")):
        with (dst / path.name).open("w", encoding="utf-8") as sink:
            for r in rows(path):
                pos = [map_unit(u) for u in r["positives"]]
                if None in pos:
                    stats[f"{path.name}:drop_positive_removed"] += 1
                    continue
                when = r.get("query_time")
                alive = [u for u in pos if live(u, when)]
                if len(alive) != len(pos):
                    stats[f"{path.name}:positives_dropped_not_live"] += len(pos) - len(alive)
                    if not alive:
                        stats[f"{path.name}:drop_no_live_positive"] += 1
                        continue
                    pos = alive
                pos_arts = {art(u) for u in pos}
                if pos_arts & cluster:
                    stats[f"{path.name}:drop_positive_in_held_cluster"] += 1
                    continue
                negs, seen = [], set()
                for n in r["negatives"]:
                    u = map_unit(n["unit_id"])
                    if (
                        u is None
                        or u in seen
                        or art(u) in pos_arts
                        or art(u) in cluster
                        or not live(u, when)
                    ):
                        stats[f"{path.name}:negative_dropped"] += 1
                        continue
                    seen.add(u)
                    negs.append({**n, "unit_id": u})
                keep = set(pos) | seen
                mask = [m for u in r.get("mask_units", []) if (m := map_unit(u)) and m not in keep]
                out = {**r, "positives": pos, "negatives": negs}
                if "gold" in r:
                    out["gold"] = sorted(pos_arts)
                if r.get("mask_units") is not None:
                    out["mask_units"] = list(dict.fromkeys(mask))
                sink.write(json.dumps(out, ensure_ascii=False) + "\n")
                stats[f"{path.name}:rows"] += 1
                if path.name == "train.jsonl":
                    official_train.add(r["query_id"])
    # tập đánh giá: ánh xạ gold và mask theo Điều
    (new / "datasets").mkdir(exist_ok=True)
    for name in args.eval:
        with (new / "datasets" / f"{name}.jsonl").open("w", encoding="utf-8") as sink:
            for r in rows(old / "datasets" / f"{name}.jsonl"):
                gold = list(dict.fromkeys(m for g in r["gold"] if (m := map_art(g))))
                mapped_mask = [map_art(g) for g in r.get("mask", [])]
                mask = [m for m in dict.fromkeys(mapped_mask) if m and m not in gold]
                if len(gold) != len(r["gold"]) or len(mask) != len(r.get("mask", [])):
                    stats[f"eval:{name}:keys_changed"] += 1
                when = r.get("query_time")
                dead = [g for g in gold if not any(live(u, when) for u in units_of[g])]
                if dead:  # hiệu lực đã sửa (bản nạp trùng lệch hiệu lực): gold hết hiệu lực tại ngày hỏi không chấm
                    stats[f"eval:{name}:gold_not_live"] += len(dead)
                    gold = [g for g in gold if g not in dead]
                if not gold:
                    stats[f"eval:{name}:dropped_no_gold"] += 1
                    continue
                pos = [u for g in gold for u in units_of[g]]
                out = {
                    **r,
                    "gold": gold,
                    "mask": mask,
                    "n_gold_total": len(gold) + len(mask) + len(dead),
                }
                if "in_train" in r:
                    out["in_train"] = r["query_id"] in official_train
                if dead:
                    out["gold_not_live"] = dead
                out["positives"] = json.dumps(pos) if isinstance(r.get("positives"), str) else pos
                sink.write(json.dumps(out, ensure_ascii=False) + "\n")
                stats[f"eval:{name}"] += 1
    keys = sorted(f"{a.split(':', 1)[0].upper()}::article:{a.split(':', 1)[1]}" for a in cluster)
    (dst / "exclude_negative_articles.json").write_text(json.dumps(keys, ensure_ascii=False))
    for path in src.glob("*.json"):
        if path.name != "exclude_negative_articles.json":
            (dst / path.name).write_bytes(path.read_bytes())
    # metadata train_view: unit của r7 (id giữ nguyên với văn bản không đổi)
    (new / "train_view").mkdir(exist_ok=True)
    meta = {m["unit_id"]: m for m in rows(old / "train_view" / "metadata.jsonl")}
    with (new / "train_view" / "metadata.jsonl").open("w", encoding="utf-8") as sink:
        for u in rows(new / "units.jsonl"):
            sink.write(json.dumps(meta[u["unit_id"]], ensure_ascii=False) + "\n")
    print(json.dumps(dict(sorted(stats.items())), ensure_ascii=False))


def main():
    ap = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("plan")
    p.add_argument("--root", type=Path, required=True)
    p.add_argument("--train-dir", default="datasets/final_fix_tv")
    p.add_argument("--out", type=Path, required=True)
    p.set_defaults(func=cmd_plan)
    p = sub.add_parser("apply")
    p.add_argument("--old", type=Path, required=True)
    p.add_argument("--new", type=Path, required=True)
    p.add_argument("--fixes", type=Path, required=True)
    p.add_argument("--train-dir", default="datasets/final_fix_tv")
    p.add_argument("--eval", nargs="*", default=[])
    p.set_defaults(func=cmd_apply)
    args = ap.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
