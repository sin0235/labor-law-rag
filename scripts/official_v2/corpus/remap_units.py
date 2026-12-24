"""Ánh xạ dữ liệu train/đánh giá từ unit của corpus cũ sang unit của corpus mới khi chỉ đổi cách chia Điều (22/11/2026).

Hai corpus phải có cùng provision và cùng văn bản Điều (chỉ khác ranh giới phần): kiểm bằng cách bỏ mọi khoảng trắng rồi so
nối các phần. Luật ánh xạ:
- positive, mask_units: tính lại theo Điều (mọi unit mới của các Điều chứa unit cũ), vì cả hai vốn là tập theo Điều;
  mask_units không chứa negative của chính câu;
- negative: mỗi unit cũ -> unit mới cùng Điều chồng nhiều ký tự nhất (giữ loại và quyết định lọc đã có), bỏ trùng;
- tập đánh giá (`gold` là khóa Điều): positives = mọi unit mới của gold; giữ định dạng chuỗi JSON nếu tệp gốc dùng chuỗi;
- metadata của train_view: dòng của unit mới lấy từ một unit cũ cùng provision (chỉ đổi unit_id).
Không sửa corpus cũ.

  PYTHONPATH=src python3 scripts/official_v2/remap_units.py --old R5 --new R6 \
      --train-dir datasets/final_fix_tv --eval dev_b test_b eval_full dev test test_indist
"""

import argparse
import collections
import json
from pathlib import Path


def rows(path):
    with open(path, encoding="utf-8") as h:
        for line in h:
            if line.strip():
                yield json.loads(line)


def art(uid):
    doc, _, rest = uid.split(":", 2)
    return f"{doc}:{rest.split('#')[0].split(':')[-1]}"


def load_parts(root):
    parts = collections.defaultdict(list)  # provision_id -> [(part, unit_id, text)]
    for u in rows(root / "units.jsonl"):
        parts[u["provision_id"]].append((u["part"], u["unit_id"], u["text_raw"]))
    return {k: sorted(v) for k, v in parts.items()}


def spans(parts):
    out, pos = [], 0
    for _, uid, text in parts:
        n = len("".join(text.split()))
        out.append((uid, pos, pos + n))
        pos += n
    return out


def build_map(old_parts, new_parts, allow_trim=False):
    """`allow_trim` (23/11/2026, r7 -> r8: cắt phần sau thân văn bản và giữ câu dẫn khi chia Điều): văn bản Điều được
    phép khác; mỗi unit cũ ánh xạ sang unit mới cùng Điều có nhiều từ chung nhất, None nếu dưới nửa số từ của unit cũ còn
    trong unit đó (phần bị cắt, bỏ khỏi negative)."""
    if set(old_parts) != set(new_parts):
        raise SystemExit("hai corpus khác tập provision")
    mapping, changed = {}, 0
    for pid, old in old_parts.items():
        new = new_parts[pid]
        if [t for _, _, t in old] != [t for _, _, t in new]:
            changed += 1
        if allow_trim:
            new_words = [(uid, collections.Counter(t.split())) for _, uid, t in new]
            for _, uid, text in old:
                words = collections.Counter(text.split())
                total = sum(words.values()) or 1
                best_uid, best = max(
                    ((nu, sum((words & nw).values())) for nu, nw in new_words),
                    key=lambda x: (x[1], x[0] == uid),
                )
                mapping[uid] = best_uid if best * 2 >= total else None
            continue
        if "".join("".join(t.split()) for _, _, t in old) != "".join(
            "".join(t.split()) for _, _, t in new
        ):
            raise SystemExit(f"văn bản Điều khác nhau ngoài khoảng trắng: {pid}")
        new_spans = spans(new)
        for uid, a, b in spans(old):
            best = max(new_spans, key=lambda s: (min(b, s[2]) - max(a, s[1]), -s[1]))
            mapping[uid] = best[0]
    return mapping, changed


def main():
    ap = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    ap.add_argument("--old", type=Path, required=True)
    ap.add_argument("--new", type=Path, required=True)
    ap.add_argument(
        "--train-dir",
        required=True,
        help="thư mục câu train trong datasets/ (vd datasets/final_fix_tv)",
    )
    ap.add_argument("--eval", nargs="*", default=[])
    ap.add_argument(
        "--allow-trim", action="store_true", help="corpus mới cắt phần cuối Điều (body_end)"
    )
    args = ap.parse_args()
    old_parts, new_parts = load_parts(args.old), load_parts(args.new)
    mapping, changed = build_map(old_parts, new_parts, args.allow_trim)
    units_of = collections.defaultdict(list)
    for parts in new_parts.values():
        for _, uid, _ in parts:
            units_of[art(uid)].append(uid)
    stats = collections.Counter(provisions_changed=changed, units_old=len(mapping))

    def by_articles(units):
        out = []
        for a in dict.fromkeys(art(u) for u in units):
            out.extend(units_of[a])
        return out

    src, dst = args.old / args.train_dir, args.new / args.train_dir
    dst.mkdir(parents=True, exist_ok=True)
    for path in sorted(src.glob("*.jsonl")):
        with (dst / path.name).open("w", encoding="utf-8") as sink:
            for r in rows(path):
                r = dict(r)
                r["positives"] = by_articles(r["positives"])
                if "negatives" in r:
                    seen, negs = set(), []
                    for n in r["negatives"]:
                        u = mapping[n["unit_id"]]
                        if u is None:
                            stats["negatives_in_trimmed_part"] += 1
                            continue
                        if u in seen or u in r["positives"]:
                            stats["negatives_merged_or_dropped"] += 1
                            continue
                        seen.add(u)
                        negs.append({**n, "unit_id": u})
                    r["negatives"] = negs
                if r.get("mask_units"):
                    # mask theo Điều nhưng không che negative đã giữ của chính câu: gói cũ có Điều vừa có unit bị che,
                    # vừa có unit là negative luna xác nhận; mở rộng cả Điều sẽ che luôn negative đó (trainer từ chối)
                    keep = set(r["positives"]) | {n["unit_id"] for n in r.get("negatives", ())}
                    r["mask_units"] = [u for u in by_articles(r["mask_units"]) if u not in keep]
                stats[f"rows:{path.name}"] += 1
                sink.write(json.dumps(r, ensure_ascii=False) + "\n")
    for path in sorted(
        src.glob("*.json")
    ):  # tệp theo Điều (exclude_negative_articles.json): chép nguyên
        (dst / path.name).write_bytes(path.read_bytes())
    for name in args.eval:
        with (args.new / "datasets" / f"{name}.jsonl").open("w", encoding="utf-8") as sink:
            for r in rows(args.old / "datasets" / f"{name}.jsonl"):
                r = dict(r)
                pos = [u for g in r["gold"] for u in units_of.get(g, [])]
                r["positives"] = json.dumps(pos) if isinstance(r.get("positives"), str) else pos
                stats[f"eval:{name}"] += 1
                sink.write(json.dumps(r, ensure_ascii=False) + "\n")
    meta_src = {}
    for m in rows(args.old / "train_view" / "metadata.jsonl"):
        meta_src.setdefault(m["source_entity_id"], m)
    (args.new / "train_view").mkdir(exist_ok=True)
    with (args.new / "train_view" / "metadata.jsonl").open("w", encoding="utf-8") as sink:
        for u in rows(args.new / "units.jsonl"):
            m = meta_src[u["provision_id"]]
            sink.write(json.dumps({**m, "unit_id": u["unit_id"]}, ensure_ascii=False) + "\n")
            stats["metadata_rows"] += 1
    print(json.dumps(dict(stats), ensure_ascii=False))


if __name__ == "__main__":
    main()
