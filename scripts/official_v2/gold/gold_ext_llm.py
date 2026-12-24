"""Bộ gold mở rộng cho test_b bằng LLM (25/11/2026, Toàn duyệt: chấm bằng terra). Đây là chấm bằng mô hình, không phải rà soát thủ công.

Ứng viên của mỗi câu: Điều gold cộng top-10 trước và sau rerank của các hệ có pool rerank và top-10 của các hệ chỉ có xếp hạng (`--extra`). Mỗi câu
được trộn thứ tự rồi chia thành lô tối đa `--batch` Điều, mỗi lô một request (cùng prompt và thang phán quyết với `judge_topk_llm.py`); mô hình không
biết Điều nào là gold, gold dùng làm đối chứng cho bộ chấm. Lệnh:
  build      dựng candidates.jsonl
  run        gọi LLM theo lô, tiếp tục được; `--limit-requests` để chạy thử; `--priority` đưa các câu của một tệp kết quả lên trước
  summarize  thống kê phán quyết, đối chứng gold, độ khớp với một lượt chấm khác (`--compare`)
"""

from __future__ import annotations

import argparse
import collections
import concurrent.futures as cf
import importlib.util
import json
import os
import random
import sys
import threading
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.append(str(Path(__file__).resolve().parents[1] / "retrieval"))
sys.path.append(str(Path(__file__).resolve().parents[1] / "rerank"))
import judge_topk_llm as jt
import score_rankings as sr
import score_rerank as rr

from labor_law_rag.official.retrieval.exact_reference import ExactReference


def _rows(path: Path) -> list[dict]:
    return [json.loads(x) for x in path.read_text("utf-8").splitlines() if x.strip()]


def cmd_build(args) -> None:
    pools = json.loads(args.pools.read_text("utf-8"))
    scores = rr.load_scores(args.scores)
    dense = {
        t: sr.read_rankings(Path(p)) for t, _, p in (e.partition("=") for e in args.extra_dense)
    }
    q1 = sr.Q1(graph=sr.GraphContext(args.root), exact=ExactReference(args.root), q2=tuple(dense))
    bm25 = sr.read_rankings(args.bm25)
    out = []
    for r in _rows(args.root / "datasets" / f"{args.set}.jsonl"):
        q = r["query_id"]
        sources = collections.defaultdict(set)
        for g in r["gold"]:
            sources[g].add("gold")
        for s, pool in pools[q].items():
            for a in pool[:10]:
                sources[a].add(f"{s}/pre")
            for a in rr.rerank(pool, q, scores)[:10]:
                sources[a].add(f"{s}/post")
        runs = sr.make_runs(r, bm25, dense, q1)
        for t in dense:
            for a in runs[f"c1x[{t}]"][:10]:
                sources[a].add(f"c1x[{t}]/pre")
        out.append(
            {
                "query_id": q,
                "query_time": r["query_time"],
                "gold": r["gold"],
                "candidates": sorted(sources),
                "sources": {a: sorted(v) for a, v in sources.items()},
            }
        )
    args.out.mkdir(parents=True, exist_ok=True)
    with (args.out / "candidates.jsonl").open("w", encoding="utf-8") as sink:
        for row in out:
            sink.write(json.dumps(row, ensure_ascii=False) + "\n")
    print(json.dumps({"queries": len(out), "candidates": sum(len(r["candidates"]) for r in out)}))


def requests(args) -> list[dict]:
    cands = _rows(args.out / "candidates.jsonl")
    order = [r["query_id"] for r in cands]
    if args.priority:
        first = list(dict.fromkeys(r["query_id"] for r in _rows(args.priority)))
        order = first + [q for q in order if q not in set(first)]
    by_q = {r["query_id"]: r for r in cands}
    qa = {r["query_id"]: r for r in _rows(args.root / "qa.jsonl")}
    docs = {d["id"]: d for d in _rows(args.root / "documents.jsonl")}
    need = {tuple(a.split(":", 1)) for r in cands for a in r["candidates"]}
    text = {}
    with (args.root / "provisions.jsonl").open(encoding="utf-8") as handle:
        for line in handle:
            p = json.loads(line)
            key = (p["doc_id"], p["label"])
            if key in need and (key not in text or p["kind"] == "article"):
                text[key] = " ".join(p["text"].split())[: jt.ARTICLE_CHARS]
    reqs = []
    for q in order:
        r = by_q[q]
        arts = list(r["candidates"])
        random.Random(f"{args.seed}:{q}").shuffle(arts)
        for i in range(0, len(arts), args.batch):
            chunk = arts[i : i + args.batch]
            items = []
            for k, a in enumerate(chunk, 1):
                doc_id, label = a.split(":", 1)
                d = docs.get(doc_id, {})
                items.append(
                    f"{k}. {d.get('number', '?')} ({(d.get('title') or '')[:140]}), hiệu lực {d.get('valid_from')} đến "
                    f'{d.get("valid_to") or "nay"}, Điều {label}: "{text.get((doc_id, label), "")}"'
                )
            prompt = jt.PROMPT.format(
                date=r["query_time"],
                question=(qa[q].get("question") or "")[: jt.QUESTION_CHARS],
                answer=(qa[q].get("answer") or "")[: jt.ANSWER_CHARS],
                n=len(items),
                items="\n".join(items),
            )
            reqs.append(
                {
                    "request_id": f"{q}#{i // args.batch}",
                    "query_id": q,
                    "arts": chunk,
                    "prompt": prompt,
                }
            )
    return reqs


def cmd_run(args) -> None:
    reqs = requests(args)
    res = args.out / f"results_{args.model.replace('/', '_')}.jsonl"
    done = {r["request_id"] for r in _rows(res) if r["status"] == "OK"} if res.exists() else set()
    todo = [r for r in reqs if r["request_id"] not in done][: args.limit_requests or None]
    print(
        f"cần {len(todo)} / {len(reqs)} request, {sum(len(r['arts']) for r in todo)} Điều",
        flush=True,
    )
    spec = importlib.util.spec_from_file_location(
        "sq", Path(__file__).resolve().parents[2] / "synthetic" / "synthetic_queries_v2.py"
    )
    if spec is None or spec.loader is None:
        raise RuntimeError("Không thể nạp module synthetic_queries_v2")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    call = module.make_call(
        os.environ.get("LLM_BASE", "http://localhost:20128/v1/chat/completions"),
        Path(os.environ["KEY_FILE"]).read_text().strip(),
    )
    lock = threading.Lock()

    def work(req):
        row = {"request_id": req["request_id"], "query_id": req["query_id"], "arts": req["arts"]}
        try:
            reply = call(
                args.model,
                [
                    {"role": "system", "content": jt.SYSTEM},
                    {"role": "user", "content": req["prompt"]},
                ],
                6000,
            )
            row |= {"status": "OK", "verdicts": jt.parse(reply, len(req["arts"]))}
        except Exception as error:  # noqa: BLE001 - ghi lỗi, chạy lại sẽ thử lại
            row |= {"status": "ERROR", "err": str(error)[:200]}
        with lock, res.open("a", encoding="utf-8") as sink:
            sink.write(json.dumps(row, ensure_ascii=False) + "\n")

    with cf.ThreadPoolExecutor(args.workers) as pool:
        list(pool.map(work, todo))
    last = {r["request_id"]: r for r in _rows(res)}
    print("xong", dict(collections.Counter(r["status"] for r in last.values())), flush=True)


def verdicts_of(path: Path) -> dict[tuple[str, str], str]:
    out = {}
    for r in {r.get("request_id", r["query_id"]): r for r in _rows(path)}.values():
        if r["status"] == "OK":
            for a, v in zip(r["arts"], r["verdicts"], strict=True):
                out[(r["query_id"], a)] = v["verdict"]
    return out


def cmd_summarize(args) -> None:
    res = args.out / f"results_{args.model.replace('/', '_')}.jsonl"
    v = verdicts_of(res)
    gold = {r["query_id"]: set(r["gold"]) for r in _rows(args.out / "candidates.jsonl")}
    g = collections.Counter(x for (q, a), x in v.items() if a in gold[q])
    ng = collections.Counter(x for (q, a), x in v.items() if a not in gold[q])
    out = {
        "judged": len(v),
        "queries": len({q for q, _ in v}),
        "gold": dict(g),
        "non_gold": dict(ng),
    }
    if args.compare:
        other = jt_verdicts(args.compare)
        both = [k for k in v if k in other]
        agree = sum(v[k] == other[k] for k in both)
        bin_agree = sum((v[k] == "can_cu") == (other[k] == "can_cu") for k in both)
        out["compare"] = {
            "overlap": len(both),
            "agree_4": agree / len(both) if both else None,
            "agree_can_cu": bin_agree / len(both) if both else None,
            "matrix": dict(collections.Counter(f"{v[k]}|{other[k]}" for k in both)),
        }
    print(json.dumps(out, ensure_ascii=False, indent=1))


def jt_verdicts(path: Path) -> dict[tuple[str, str], str]:
    out = {}
    for r in _rows(path):
        if r["status"] == "OK":
            for a, x in zip(r["arts"], r["verdicts"], strict=True):
                out[(r["query_id"], a)] = x["verdict"]
    return out


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("command", choices=["build", "run", "summarize"])
    p.add_argument("--root", type=Path, required=True)
    p.add_argument("--set", default="test_b")
    p.add_argument("--pools", type=Path)
    p.add_argument("--scores", nargs="+", type=Path)
    p.add_argument("--bm25", type=Path)
    p.add_argument(
        "--extra-dense",
        nargs="*",
        default=[],
        help="tag=dense_rankings: hệ chỉ có xếp hạng (c1x[tag], trước rerank)",
    )
    p.add_argument("--batch", type=int, default=12)
    p.add_argument("--seed", type=int, default=7)
    p.add_argument("--priority", type=Path)
    p.add_argument("--limit-requests", type=int)
    p.add_argument("--model", default="cx/gpt-6.1-terra")
    p.add_argument("--workers", type=int, default=8)
    p.add_argument("--compare", type=Path)
    p.add_argument("--out", type=Path, required=True)
    args = p.parse_args()
    {"build": cmd_build, "run": cmd_run, "summarize": cmd_summarize}[args.command](args)


if __name__ == "__main__":
    main()
