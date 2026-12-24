"""Lọc false negative của tập train v2 bằng Yuanbao-Reranker-0.6B rồi LLM (quyết định của Trần Phúc Toàn ngày 19/11/2026).

Đầu vào: `candidates.jsonl` (kernel đào ứng viên: dense top-k BGE-M3 gốc + negative tĩnh của từng câu train) và các
`scores_*.jsonl` (kernel chấm cặp Yuanbao-0.6B). Luật, ngưỡng `--threshold` (mặc định 0,95, chọn trên 417 cặp có nhãn LLM:
mọi cặp "dung" có điểm >= 0,984):
- negative tĩnh (N_LEX, N_STRUCT) điểm < ngưỡng: giữ;
- negative tĩnh điểm >= ngưỡng: LLM chấm; "khong" giữ, "dung"/"mot_phan" bỏ khỏi negative và cho mọi unit của Điều đó vào
  `mask_units` (không làm in-batch negative, không bị đào làm N_DENSE);
- ứng viên chỉ đến từ dense có điểm >= ngưỡng: cho mọi unit của Điều vào `mask_units`, không gọi LLM.
Đây là rà bằng mô hình, không phải rà soát thủ công; positive và gold không đổi.

Lệnh (chạy từ gốc repo với PYTHONPATH=src):
  select  ghi judge_tasks.jsonl (negative tĩnh cần LLM chấm)
  judge   gọi LLM (cần KEY_FILE), ghi judged.jsonl, chạy tiếp được; `--group N` chấm tối đa N ứng viên của một câu mỗi lượt
  apply   ghi datasets/<out>/{train,train_external,train_syn}.jsonl kèm mask_units và summary
"""

import argparse
import collections
import concurrent.futures as cf
import importlib.util
import json
import os
import re
import threading
from pathlib import Path

NAMES = ("train", "train_external", "train_syn")
STATIC = ("N_LEX", "N_STRUCT")
UNIT_CHARS, ANSWER_CHARS = 1800, 3500
PROMPT = """Bạn kiểm tra dữ liệu huấn luyện mô hình truy xuất văn bản pháp luật Việt Nam.

CÂU HỎI (thời điểm hỏi: {time}):
\"\"\"{query}\"\"\"
{answer}
ĐOẠN CĂN CỨ ĐÚNG (gold):
\"\"\"{gold}\"\"\"

ĐOẠN ỨNG VIÊN (đang được dùng làm ví dụ SAI, tức negative):
\"\"\"{cand}\"\"\"

Đoạn ứng viên có phải cũng là căn cứ để trả lời câu hỏi không?
- "dung": đoạn ứng viên tự nó trả lời được câu hỏi hoặc quy định cùng nội dung với đoạn gold (ví dụ văn bản hướng dẫn, văn bản
  chép lại, văn bản khác quy định cùng vấn đề). Dùng nó làm ví dụ sai là sai nhãn.
- "mot_phan": liên quan trực tiếp, người trả lời có thể viện dẫn kèm theo, nhưng không đủ thay đoạn gold.
- "khong": không trả lời được câu hỏi (chỉ trùng từ ngữ hoặc cùng lĩnh vực).
Chỉ trả về một dòng JSON: {{"verdict": "dung|mot_phan|khong", "reason": "một câu ngắn"}}"""
# Chấm theo nhóm (22/11/2026): mọi ứng viên của một câu trong một lượt gọi, cùng tiêu chí với PROMPT; proxy giới hạn theo số
# lượt gọi nên gộp giảm khoảng 4 lần số lượt. Độ khớp với chấm từng cặp đo trên mẫu đã chấm trước khi dùng (judge/calib_*).
PROMPT_GROUP = """Bạn kiểm tra dữ liệu huấn luyện mô hình truy xuất văn bản pháp luật Việt Nam.

CÂU HỎI (thời điểm hỏi: {time}):
\"\"\"{query}\"\"\"
{answer}
ĐOẠN CĂN CỨ ĐÚNG (gold):
\"\"\"{gold}\"\"\"

Dưới đây là {n} ĐOẠN ỨNG VIÊN, mỗi đoạn đang được dùng làm ví dụ SAI (negative). Chấm TỪNG đoạn độc lập với các đoạn khác.
{cands}

Với mỗi đoạn ứng viên: đoạn đó có phải cũng là căn cứ để trả lời câu hỏi không?
- "dung": đoạn ứng viên tự nó trả lời được câu hỏi hoặc quy định cùng nội dung với đoạn gold (ví dụ văn bản hướng dẫn, văn bản
  chép lại, văn bản khác quy định cùng vấn đề). Dùng nó làm ví dụ sai là sai nhãn.
- "mot_phan": liên quan trực tiếp, người trả lời có thể viện dẫn kèm theo, nhưng không đủ thay đoạn gold.
- "khong": không trả lời được câu hỏi (chỉ trùng từ ngữ hoặc cùng lĩnh vực).
Chỉ trả về một JSON: {{"items": [{{"id": 1, "verdict": "dung|mot_phan|khong", "reason": "một câu ngắn"}}, ...]}} gồm đúng {n} mục, id từ 1 đến {n}."""


def rows(path: Path):
    with path.open(encoding="utf-8") as handle:
        for line in handle:
            if line.strip():
                yield json.loads(line)


def article(uid: str) -> str:
    doc, _, rest = uid.split(":", 2)
    return f"{doc}:{rest.split('#')[0]}"


def load_scores(paths: list[Path]) -> dict[tuple[str, str], float]:
    return {(r["q"], r["u"]): r["s"] for p in paths for r in rows(p)}


def train_rows(root: Path) -> dict[str, tuple[str, dict]]:
    return {
        r["query_id"]: (name, r)
        for name in NAMES
        for r in rows(root / "datasets" / "final" / f"{name}.jsonl")
    }


def cmd_select(args) -> None:
    scores = load_scores(args.scores)
    train = train_rows(args.root)
    tasks, stats = [], collections.Counter()
    for c in rows(args.candidates):
        name, r = train[c["query_id"]]
        for n in r["negatives"]:
            if n["type"] not in STATIC:
                continue
            s = scores[(r["query_id"], n["unit_id"])]  # thiếu điểm là lỗi: kernel chấm phải phủ hết
            stats[f"{name}:{n['type']}:total"] += 1
            if s >= args.threshold:
                stats[f"{name}:{n['type']}:to_llm"] += 1
                tasks.append(
                    {
                        "query_id": r["query_id"],
                        "set": name,
                        "type": n["type"],
                        "negative": n["unit_id"],
                        "positive": r["positives"][0],
                        "score": s,
                    }
                )
    args.out.mkdir(parents=True, exist_ok=True)
    with (args.out / "judge_tasks.jsonl").open("w", encoding="utf-8") as sink:
        for t in tasks:
            sink.write(json.dumps(t, ensure_ascii=False) + "\n")
    print(
        json.dumps(
            {"threshold": args.threshold, "tasks": len(tasks), **dict(sorted(stats.items()))},
            ensure_ascii=False,
        )
    )


def _load_call():
    spec = importlib.util.spec_from_file_location(
        "sq", Path(__file__).resolve().parents[2] / "synthetic" / "synthetic_queries_v2.py"
    )
    if spec is None or spec.loader is None:
        raise RuntimeError("Không thể nạp module synthetic_queries_v2")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.make_call


def cmd_judge(args) -> None:
    tasks = list(rows(args.out / args.tasks))
    res = args.out / args.res
    done = (
        {(r["query_id"], r["negative"]) for r in rows(res) if r["status"] == "OK"}
        if res.exists()
        else set()
    )
    todo = [t for t in tasks if (t["query_id"], t["negative"]) not in done][: args.limit or None]
    print(f"cần chấm {len(todo)} / {len(tasks)}", flush=True)
    train = train_rows(args.root)
    qa = {r["query_id"]: r for r in rows(args.root / "qa.jsonl")}
    docs = {d["id"]: d for d in rows(args.root / "documents.jsonl")}
    need = {t["negative"] for t in todo} | {t["positive"] for t in todo}
    text = {}
    with (args.root / "units.jsonl").open(encoding="utf-8") as handle:
        for line in handle:
            i = line.find('"unit_id": "')
            uid = line[i + 12 : line.find('"', i + 12)]
            if uid in need:
                u = json.loads(line)
                d = docs.get(u["doc_id"]) or {}
                text[uid] = (
                    f"[{d.get('number', '')} - {(d.get('title') or '')[:160]}] {' '.join(u['text_raw'].split())[:UNIT_CHARS]}"
                )
    call = _load_call()(
        os.environ.get("LLM_BASE", "http://localhost:20128/v1/chat/completions"),
        Path(os.environ["KEY_FILE"]).read_text().strip(),
    )
    lock, count = threading.Lock(), [0]

    def context(t):
        _, r = train[t["query_id"]]
        q = qa.get(t["query_id"])
        answer = (
            f'\nCÂU TRẢ LỜI CHÍNH THỨC:\n"""{q["answer"][:ANSWER_CHARS]}"""\n'
            if q and q.get("answer")
            else ""
        )
        return {
            "time": r.get("query_time") or "không rõ",
            "query": r["query"],
            "answer": answer,
            "gold": text[t["positive"]],
        }

    def work(group):
        try:
            if args.group <= 1:
                prompt = PROMPT.format(**context(group[0]), cand=text[group[0]["negative"]])
                reply = call(args.model, [{"role": "user", "content": prompt}], 2000)
                match = re.search(r"\{.*\}", reply, re.DOTALL)
                if match is None:
                    raise ValueError("không tìm thấy JSON trong phản hồi")
                items = [json.loads(match.group(0))]
            else:
                cands = "\n".join(
                    f'[ỨNG VIÊN {i}]\n"""{text[t["negative"]]}"""' for i, t in enumerate(group, 1)
                )
                prompt = PROMPT_GROUP.format(**context(group[0]), n=len(group), cands=cands)
                reply = call(
                    args.model, [{"role": "user", "content": prompt}], 1500 + 600 * len(group)
                )
                match = re.search(r"\{.*\}", reply, re.DOTALL)
                if match is None:
                    raise ValueError("không tìm thấy JSON trong phản hồi")
                items = json.loads(match.group(0))["items"]
                if [int(x.get("id", 0)) for x in items] != list(range(1, len(group) + 1)):
                    raise ValueError(f"id lệch: {[x.get('id') for x in items]}")
            for x in items:
                if x.get("verdict") not in {"dung", "mot_phan", "khong"}:
                    raise ValueError(f"verdict lạ: {x.get('verdict')!r}")
            mode = {"mode": "group", "group_size": len(group)} if args.group > 1 else {}
            outs = [
                {
                    **t,
                    "status": "OK",
                    "verdict": x["verdict"],
                    "reason": x.get("reason", ""),
                    "model": args.model,
                    **mode,
                }
                for t, x in zip(group, items, strict=True)
            ]
        except Exception as error:  # noqa: BLE001 - ghi lỗi của cặp, chạy lại sẽ thử lại
            outs = [
                {**t, "status": "ERROR", "err": str(error)[:200], "model": args.model}
                for t in group
            ]
        with lock:
            with res.open("a", encoding="utf-8") as sink:
                for out in outs:
                    sink.write(json.dumps(out, ensure_ascii=False) + "\n")
            before, count[0] = count[0], count[0] + len(outs)
            if count[0] // 500 > before // 500:
                print(f"{count[0]}/{len(todo)}", flush=True)

    by_query = collections.defaultdict(list)
    for t in todo:
        by_query[t["query_id"]].append(t)
    size = max(args.group, 1)
    groups = [v[i : i + size] for v in by_query.values() for i in range(0, len(v), size)]
    with cf.ThreadPoolExecutor(args.workers) as pool:
        list(pool.map(work, groups))
    last = {(r["query_id"], r["negative"]): r for r in rows(res)}
    print("xong", dict(collections.Counter(r["status"] for r in last.values())), flush=True)


def cmd_apply(args) -> None:
    scores = load_scores(args.scores)
    by_article = collections.defaultdict(list)
    with (args.root / "units.jsonl").open(encoding="utf-8") as handle:
        for line in handle:
            i = line.find('"unit_id": "')
            uid = line[i + 12 : line.find('"', i + 12)]
            by_article[article(uid)].append(uid)
    verdict = {}
    for r in rows(args.out / "judged.jsonl"):
        if r["status"] == "OK":
            verdict[(r["query_id"], r["negative"])] = r["verdict"]
    task_set = {
        (t["query_id"], t["negative"]): t["set"] for t in rows(args.out / "judge_tasks.jsonl")
    }
    tasks = set(task_set)
    # --unjudged-masked (22/11/2026, Toàn chọn khi hạn mức luna làm phần syn quá chậm): cặp của tập này chưa có nhãn LLM
    # thì coi là false negative như "dung"/"mot_phan" (bỏ khỏi negative, che cả Điều); tập khác vẫn phải đủ nhãn.
    allowed = set(args.unjudged_masked or ())
    missing = {k for k in tasks - set(verdict) if task_set[k] not in allowed}
    if missing:
        raise SystemExit(f"còn {len(missing)} cặp chưa có nhãn LLM; chạy lại judge trước khi apply")
    for k in tasks - set(verdict):
        verdict[k] = "chua_cham_che"
    cands = {c["query_id"]: c for c in rows(args.candidates)}
    mined = json.loads(args.mined.read_text("utf-8"))["negatives"] if args.mined else {}
    out_dir = args.root / "datasets" / args.dataset_name
    out_dir.mkdir(parents=True, exist_ok=True)
    summary = {}
    for name in NAMES:
        stats = collections.Counter()
        with (out_dir / f"{name}.jsonl").open("w", encoding="utf-8") as sink:
            for r in rows(args.root / "datasets" / "final" / f"{name}.jsonl"):
                qid = r["query_id"]
                gold_arts = {article(u) for u in r["positives"]}
                masked_arts, kept = set(), []
                for n in r["negatives"]:
                    key = (qid, n["unit_id"])
                    v = verdict.get(key) if key in tasks else "khong"
                    stats[f"{n['type']}:{v}"] += 1
                    if v == "khong":
                        kept.append(n)
                    else:
                        masked_arts.add(article(n["unit_id"]))
                static_ids = {n["unit_id"] for n in r["negatives"]}
                for c in cands[qid]["candidates"]:
                    if (
                        c["unit_id"] not in static_ids
                        and scores[(qid, c["unit_id"])] >= args.threshold
                    ):
                        masked_arts.add(article(c["unit_id"]))
                        stats["dense_masked"] += 1
                # N_DENSE mà một lượt P1 đã đào (--mined): cũng che nếu điểm >= ngưỡng (19/11: 16% của câu ngoài là dung)
                for x in mined.get(qid, ()):
                    if (
                        x["unit_id"] not in static_ids
                        and scores[(qid, x["unit_id"])] >= args.threshold
                    ):
                        masked_arts.add(article(x["unit_id"]))
                        stats["mined_masked"] += 1
                masked_arts -= gold_arts
                kept_ids = {n["unit_id"] for n in kept}
                mask = sorted(u for a in masked_arts for u in by_article[a] if u not in kept_ids)
                if set(mask) & set(r["positives"]):
                    raise SystemExit(f"mask trùng positive ở {qid}")
                stats["rows"] += 1
                stats["rows_with_mask"] += bool(mask)
                stats["mask_units"] += len(mask)
                stats["negatives_kept"] += len(kept)
                stats["rows_without_hard_negative"] += not kept
                sink.write(
                    json.dumps({**r, "negatives": kept, "mask_units": mask}, ensure_ascii=False)
                    + "\n"
                )
        summary[name] = dict(sorted(stats.items()))
    summary["threshold"] = args.threshold
    summary["unjudged_masked_sets"] = sorted(allowed)
    summary["method"] = (
        "Yuanbao-Reranker-0.6B lọc trước, LLM chấm negative tĩnh trên ngưỡng; rà bằng mô hình, không phải thủ công"
    )
    (out_dir / "denoise.summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=1) + "\n", encoding="utf-8"
    )
    print(json.dumps(summary, ensure_ascii=False))


def main() -> None:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    sub = parser.add_subparsers(dest="cmd", required=True)
    for name, func in (("select", cmd_select), ("judge", cmd_judge), ("apply", cmd_apply)):
        p = sub.add_parser(name)
        p.add_argument("--root", type=Path, required=True)
        p.add_argument(
            "--out",
            type=Path,
            required=True,
            help="thư mục làm việc (judge_tasks.jsonl, judged.jsonl)",
        )
        p.add_argument("--threshold", type=float, default=0.95)
        p.set_defaults(func=func)
        if name in ("select", "apply"):
            p.add_argument("--candidates", type=Path, required=True)
            p.add_argument("--scores", type=Path, nargs="+", required=True)
        if name == "judge":
            # Toàn đổi từ hydrogen-xhigh (19/11/2026, hydrogen trả 503 "No capacity")
            p.add_argument("--model", default="ag/gemini-3.8-flash-high")
            p.add_argument("--workers", type=int, default=16)
            p.add_argument("--limit", type=int, default=0)
            p.add_argument(
                "--group",
                type=int,
                default=1,
                help="số ứng viên tối đa của một câu trong một lượt gọi",
            )
            p.add_argument("--tasks", default="judge_tasks.jsonl")
            p.add_argument("--res", default="judged.jsonl")
        if name == "apply":
            p.add_argument("--dataset-name", default="final_denoised")
            p.add_argument(
                "--mined",
                type=Path,
                help="mined_negatives.json của một lượt train (N_DENSE đã đào)",
            )
            p.add_argument(
                "--unjudged-masked",
                nargs="*",
                choices=NAMES,
                help="tập mà cặp chưa có nhãn LLM được coi là false negative (che), không chặn apply",
            )
    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
