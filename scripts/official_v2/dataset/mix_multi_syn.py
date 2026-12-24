"""Trộn câu syn nhiều Điều vào câu train của corpus r8 (23/11/2026, plan `2026-11-22-syn-nhieu-dieu-r7-plan.md` Task 3).

Ba lệnh, chạy từ gốc repo với PYTHONPATH=src:
- `build`: câu đạt (`final_accepted.jsonl`, positive theo unit r7) -> positive là mọi unit r8 còn hiệu lực tại `query_time` của
  các Điều gold (câu có Điều mất hết unit sống bị bỏ); negative tĩnh dựng bằng BM25 r8 như `official.syn_train`: N_LEX 8
  unit ngoài văn bản gold, N_STRUCT 4 unit Điều khác cùng văn bản gold; bỏ unit hết hiệu lực, unit thuộc cụm Điều giữ ra
  (`exclude_negative_articles.json`), unit gần trùng positive (`near_duplicates.jsonl`) và Điều tương đương gold
  (`article_equiv.jsonl`). Ghi `rows.jsonl` và `judge_tasks.jsonl`.
- `judge`: LLM chấm từng cặp (câu, negative tĩnh) bằng đúng `PROMPT` của `denoise_negatives.py` (cùng tiêu chí đã dùng cho
  negative câu chính thức); có resume, khóa đọc từ file ở KEY_FILE, không in khóa.
- `apply`: negative "dung"/"mot_phan" bỏ khỏi negative và che cả Điều (`mask_units`), như `denoise_negatives.py apply`;
  thay đúng số câu syn MỘT Điều của `datasets/<src>/train_syn.jsonl` bằng câu mới (chọn theo băm query_id, cố định), ghi
  `datasets/<dst>/` (chép `train.jsonl`, `train_external.jsonl`, `exclude_negative_articles.json`).
"""

from __future__ import annotations

import argparse
import collections
import concurrent.futures as cf
import hashlib
import importlib.util
import json
import os
import re
import shutil
import threading
from pathlib import Path

from labor_law_rag.official.corpus.validity import in_force
from labor_law_rag.official.retrieval.sparse import load, query_tokens, rank_by_query

UNIT_CHARS, GOLD_CHARS = 1800, 3600


def rows(path: Path):
    with path.open(encoding="utf-8") as handle:
        for line in handle:
            if line.strip():
                yield json.loads(line)


def article(uid: str) -> str:
    doc, _, rest = uid.split(":", 2)
    return f"{doc}:{rest.split('#')[0].split(':')[-1]}"


def held_key(art: str) -> str:
    doc, label = art.split(":", 1)
    return f"{doc.upper()}::article:{label}"


def _module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Không thể nạp module {name} từ {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def cmd_build(args) -> None:
    root = args.root
    units, by_art, by_doc = {}, collections.defaultdict(list), collections.defaultdict(list)
    for u in rows(root / "units.jsonl"):
        a = article(u["unit_id"])
        units[u["unit_id"]] = {k: u[k] for k in ("valid_from", "valid_to")}
        by_art[a].append(u["unit_id"])
        by_doc[u["doc_id"]].append((u["unit_id"], a))
    held = set(
        json.loads((root / "datasets" / args.src / "exclude_negative_articles.json").read_text())
    )
    group, members = {}, collections.defaultdict(set)
    for r in rows(root / "near_duplicates.jsonl"):
        group[r["unit_id"]] = r["group"]
        members[r["group"]].add(r["unit_id"])
    equiv = collections.defaultdict(set)
    for r in rows(root / "article_equiv.jsonl"):
        equiv[r["a"]].add(r["b"])
        equiv[r["b"]].add(r["a"])
    retriever, ids = load(root)
    row_of = {uid: i for i, uid in enumerate(ids)}
    args.out.mkdir(parents=True, exist_ok=True)
    stats = collections.Counter()
    with (
        (args.out / "rows.jsonl").open("w", encoding="utf-8") as sink,
        (args.out / "judge_tasks.jsonl").open("w", encoding="utf-8") as task_sink,
    ):
        for r in rows(args.accepted):
            stats["in"] += 1
            when = r.get("query_time")

            def live(uid, when=when):
                return not when or in_force(units[uid], when)

            gold = sorted({article(u) for u in r["positives"]})
            positives = [u for a in gold for u in by_art.get(a, []) if live(u)]
            if any(not any(live(u) for u in by_art.get(a, [])) for a in gold):
                stats["gold_without_live_unit"] += 1
                continue
            if any(held_key(a) in held for a in gold):
                stats["gold_in_heldout_cluster"] += 1
                continue
            banned_arts = set(gold) | {e for a in gold for e in equiv[a]}
            banned_units = {m for u in positives if u in group for m in members[group[u]]}

            def ok(uid, banned_arts=banned_arts, banned_units=banned_units, live=live):
                a = article(uid)
                return (
                    live(uid)
                    and a not in banned_arts
                    and held_key(a) not in held
                    and uid not in banned_units
                )

            gold_docs = {a.split(":")[0] for a in gold}
            res, _ = retriever.retrieve(
                query_tokens(retriever, [r["query"]]), k=2000, show_progress=False
            )
            lex = []
            for i in res[0]:
                uid = ids[int(i)]
                if uid.split(":", 1)[0] in gold_docs or not ok(uid):
                    continue
                lex.append(uid)
                if len(lex) == 8:
                    break
            struct = [u for d in gold_docs for u, _ in by_doc.get(d, []) if ok(u)]
            struct = rank_by_query(retriever, row_of, r["query"], struct)[:4]
            negatives = [{"type": "N_LEX", "unit_id": u} for u in lex] + [
                {"type": "N_STRUCT", "unit_id": u} for u in struct
            ]
            row = {
                "query_id": r["query_id"],
                "query": r["query"],
                "query_time": when,
                "origin": "SYNTHETIC",
                "split": "train",
                "gold": gold,
                "positives": positives,
                "negatives": negatives,
                "seed_id": r.get("seed_id"),
                "form": r.get("form"),
                "article_count": len(gold),
            }
            sink.write(json.dumps(row, ensure_ascii=False) + "\n")
            for n in negatives:
                task_sink.write(
                    json.dumps({"query_id": r["query_id"], "negative": n["unit_id"]}) + "\n"
                )
            stats["kept"] += 1
            stats[f"bac_{len(gold)}"] += 1
            stats["negatives"] += len(negatives)
    (args.out / "build.summary.json").write_text(json.dumps(dict(stats), ensure_ascii=False) + "\n")
    print(json.dumps(dict(stats), ensure_ascii=False))


def cmd_judge(args) -> None:
    scripts = Path(__file__).resolve().parents[2]
    prompt = _module("dn", Path(__file__).resolve().with_name("denoise_negatives.py")).PROMPT
    sq = _module("sq", scripts / "synthetic" / "synthetic_queries_v2.py")
    tasks = list(rows(args.out / "judge_tasks.jsonl"))
    res = args.out / "judged.jsonl"
    done = (
        {(r["query_id"], r["negative"]) for r in rows(res) if r["status"] == "OK"}
        if res.exists()
        else set()
    )
    todo = [t for t in tasks if (t["query_id"], t["negative"]) not in done]
    print(f"cần chấm {len(todo)} / {len(tasks)}", flush=True)
    by_q = {r["query_id"]: r for r in rows(args.out / "rows.jsonl")}
    docs = {d["id"]: d for d in rows(args.root / "documents.jsonl")}
    need = {t["negative"] for t in todo} | {u for r in by_q.values() for u in r["positives"]}
    text = {}
    for u in rows(args.root / "units.jsonl"):
        if u["unit_id"] in need:
            d = docs.get(u["doc_id"]) or {}
            text[u["unit_id"]] = (
                f"[{d.get('number', '')} - {(d.get('title') or '')[:160]}] "
                f"{' '.join(u['text_raw'].split())[:UNIT_CHARS]}"
            )

    def gold_text(r):
        first = {}
        for u in r["positives"]:
            first.setdefault(article(u), u)
        per = GOLD_CHARS // max(len(first), 1)
        return "\n---\n".join(text[u][:per] for u in first.values())

    gate = sq.Gate(args.workers)
    call = sq.make_call(
        os.environ.get("LLM_BASE", "http://localhost:20128/v1/chat/completions"),
        Path(os.environ["KEY_FILE"]).read_text().strip(),
        gate,
    )
    lock, count = threading.Lock(), [0]

    def work(t):
        r = by_q[t["query_id"]]
        try:
            reply = call(
                args.model,
                [
                    {
                        "role": "user",
                        "content": prompt.format(
                            time=r.get("query_time") or "không rõ",
                            query=r["query"],
                            answer="",
                            gold=gold_text(r),
                            cand=text[t["negative"]],
                        ),
                    }
                ],
                2000,
            )
            match = re.search(r"\{.*\}", reply, re.DOTALL)
            if match is None:
                raise ValueError("không tìm thấy JSON trong phản hồi")
            x = json.loads(match.group(0))
            if x.get("verdict") not in {"dung", "mot_phan", "khong"}:
                raise ValueError(f"verdict lạ: {x.get('verdict')!r}")
            out = {**t, "status": "OK", "verdict": x["verdict"], "reason": x.get("reason", "")}
        except Exception as error:  # noqa: BLE001 - ghi lỗi của cặp, chạy lại sẽ thử lại
            out = {**t, "status": "ERROR", "err": str(error)[:200]}
        out["model"] = args.model
        with lock:
            with res.open("a", encoding="utf-8") as sink:
                sink.write(json.dumps(out, ensure_ascii=False) + "\n")
            count[0] += 1
            if count[0] % 500 == 0:
                print(f"{count[0]}/{len(todo)}", flush=True)

    with cf.ThreadPoolExecutor(args.workers) as pool:
        list(pool.map(work, todo))
    last = {(r["query_id"], r["negative"]): r for r in rows(res)}
    print("xong", dict(collections.Counter(r["status"] for r in last.values())), flush=True)


def cmd_apply(args) -> None:
    root = args.root
    by_art = collections.defaultdict(list)
    for u in rows(root / "units.jsonl"):
        by_art[article(u["unit_id"])].append(u["unit_id"])
    verdict = {
        (r["query_id"], r["negative"]): r["verdict"]
        for r in rows(args.out / "judged.jsonl")
        if r["status"] == "OK"
    }
    new_rows, stats = [], collections.Counter()
    for r in rows(args.out / "rows.jsonl"):
        missing = [n for n in r["negatives"] if (r["query_id"], n["unit_id"]) not in verdict]
        if missing:
            raise SystemExit(
                f"{r['query_id']}: còn {len(missing)} negative chưa chấm, chạy judge lại"
            )
        kept, masked = [], set()
        for n in r["negatives"]:
            v = verdict[(r["query_id"], n["unit_id"])]
            stats[f"{n['type']}:{v}"] += 1
            (kept.append(n) if v == "khong" else masked.add(article(n["unit_id"])))
        masked -= set(r["gold"])
        kept_ids = {n["unit_id"] for n in kept}
        mask = sorted(u for a in masked for u in by_art[a] if u not in kept_ids)
        if set(mask) & set(r["positives"]):
            raise SystemExit(f"mask trùng positive ở {r['query_id']}")
        stats["rows_with_mask"] += bool(mask)
        stats["rows_without_negative"] += not kept
        new_rows.append({**r, "negatives": kept, "mask_units": mask})
    src, dst = root / "datasets" / args.src, root / "datasets" / args.dst
    dst.mkdir(parents=True, exist_ok=True)
    for name in ("train.jsonl", "train_external.jsonl", "exclude_negative_articles.json"):
        shutil.copyfile(src / name, dst / name)
    syn = list(rows(src / "train_syn.jsonl"))
    single = [r for r in syn if len({article(u) for u in r["positives"]}) == 1]
    order = sorted(single, key=lambda r: hashlib.sha256(r["query_id"].encode()).hexdigest())
    # --add (23/11/2026, Toàn đưa lô syn 2b vào, chấp nhận off:syn xuống khoảng 33:67): cộng thêm, không thay câu nào
    drop = set() if args.add else {r["query_id"] for r in order[: len(new_rows)]}
    if not args.add and len(drop) < len(new_rows):
        raise SystemExit("không đủ câu syn một Điều để thay")
    existing = {r["query_id"] for r in syn}
    clash = existing & {r["query_id"] for r in new_rows}
    if clash:
        raise SystemExit(f"trùng query_id với syn cũ: {sorted(clash)[:3]}")
    with (dst / "train_syn.jsonl").open("w", encoding="utf-8") as sink:
        for r in syn:
            if r["query_id"] not in drop:
                sink.write(json.dumps(r, ensure_ascii=False) + "\n")
        for r in new_rows:
            sink.write(json.dumps(r, ensure_ascii=False) + "\n")
    stats.update(
        syn_before=len(syn),
        replaced_single=len(drop),
        added=len(new_rows),
        syn_after=len(syn) - len(drop) + len(new_rows),
    )
    summary = dict(sorted(stats.items())) | {
        "replaced_query_ids_sha256": hashlib.sha256("\n".join(sorted(drop)).encode()).hexdigest(),
        "judge": "LLM chấm từng negative tĩnh (prompt denoise_negatives.PROMPT); rà bằng mô hình, không phải thủ công",
    }
    (dst / "mix.summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=1) + "\n")
    (dst / "replaced_single_syn.json").write_text(json.dumps(sorted(drop)) + "\n")
    print(json.dumps(summary, ensure_ascii=False))


def main() -> None:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    sub = parser.add_subparsers(dest="cmd", required=True)
    for name in ("build", "judge", "apply"):
        p = sub.add_parser(name)
        p.add_argument("--root", type=Path, required=True)
        p.add_argument("--out", type=Path, required=True, help="thư mục staging")
        p.add_argument("--src", default="final_fix_tv")
    sub.choices["build"].add_argument("--accepted", type=Path, required=True)
    sub.choices["judge"].add_argument("--model", default="cx/gpt-6-luna")
    sub.choices["judge"].add_argument("--workers", type=int, default=8)
    sub.choices["apply"].add_argument("--dst", default="final_r8_multi")
    sub.choices["apply"].add_argument(
        "--add", action="store_true", help="cộng câu mới vào syn thay vì thay câu syn một Điều"
    )
    args = parser.parse_args()
    {"build": cmd_build, "judge": cmd_judge, "apply": cmd_apply}[args.cmd](args)


if __name__ == "__main__":
    main()
