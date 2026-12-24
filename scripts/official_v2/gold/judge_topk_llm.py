"""Ước tính mức thiếu gold ở top-10 sau rerank bằng LLM (25/11/2026). Đây là chấm bằng mô hình, không phải rà soát thủ công.

Gold của corpus v2 chỉ gồm các Điều mà câu trả lời chính thức trích dẫn; một câu hỏi thường có thêm căn cứ đúng khác (văn bản gốc và văn bản sửa
đổi, luật và nghị định hướng dẫn). Script lấy mẫu ngẫu nhiên câu của một tập, gộp top-10 sau rerank của các hệ cho trước với mọi Điều gold, trộn
thứ tự và hỏi mô hình (không cho biết Điều nào là gold) xem từng Điều có phải căn cứ pháp lý trực tiếp cho kết luận của câu trả lời chính thức
không. Gold đóng vai trò đối chứng cho chính bộ chấm. Lệnh: `run` (gọi LLM, tiếp tục được) và `summarize`.
"""

from __future__ import annotations

import argparse
import collections
import concurrent.futures as cf
import importlib.util
import json
import os
import random
import re
import sys
import threading
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.append(str(Path(__file__).resolve().parents[1] / "rerank"))
import score_rerank as rr

SYSTEM = "Bạn là chuyên gia pháp luật Việt Nam, đánh giá căn cứ pháp lý một cách cẩn thận, chỉ dựa vào văn bản được cung cấp."
PROMPT = """CÂU HỎI (gửi ngày {date}):
\"\"\"{question}\"\"\"

CÂU TRẢ LỜI CHÍNH THỨC của cơ quan nhà nước:
\"\"\"{answer}\"\"\"

Dưới đây là {n} Điều luật do một hệ thống tìm kiếm đề xuất (thứ tự ngẫu nhiên, có thể có Điều đúng hoặc sai):
{items}

Với từng Điều, đánh giá Điều đó có phải CĂN CỨ PHÁP LÝ TRỰC TIẾP cho kết luận của câu trả lời chính thức đối với câu hỏi này không, bất kể câu trả lời
có trích dẫn Điều đó hay không:
- "can_cu": nội dung Điều quy định trực tiếp vấn đề được hỏi và hỗ trợ kết luận của câu trả lời (có thể dùng làm căn cứ trả lời).
- "lien_quan": cùng chủ đề nhưng không quy định trực tiếp điều được hỏi, hoặc không đủ để rút ra kết luận.
- "khong": không liên quan đến câu hỏi.
- "khong_chac": không đủ thông tin.
Chỉ trả về một dòng JSON: {{"items": [{{"k": 1, "verdict": "can_cu|lien_quan|khong|khong_chac", "reason": "một câu ngắn"}}]}}"""
ARTICLE_CHARS, ANSWER_CHARS, QUESTION_CHARS = 2500, 6000, 2000
VERDICTS = {"can_cu", "lien_quan", "khong", "khong_chac"}


def _rows(path: Path) -> list[dict]:
    return [json.loads(x) for x in path.read_text("utf-8").splitlines() if x.strip()]


def build_tasks(args) -> list[dict]:
    root = args.root
    pools = json.loads(args.pools.read_text("utf-8"))
    scores = rr.load_scores(args.scores)
    rows = _rows(root / "datasets" / f"{args.set}.jsonl")
    sample = random.Random(args.seed).sample(rows, args.n)
    qa = {r["query_id"]: r for r in _rows(root / "qa.jsonl")}
    docs = {d["id"]: d for d in _rows(root / "documents.jsonl")}
    tasks, need = [], set()
    for r in sample:
        q = r["query_id"]
        tops = {s: rr.rerank(pools[q][s], q, scores)[:10] for s in args.systems}
        arts = list(dict.fromkeys([a for s in args.systems for a in tops[s]] + list(r["gold"])))
        random.Random(f"{args.seed}:{q}").shuffle(arts)
        need |= {(a.split(":", 1)[0], a.split(":", 1)[1]) for a in arts}
        tasks.append(
            {
                "query_id": q,
                "query_time": r["query_time"],
                "gold": r["gold"],
                "tops": tops,
                "arts": arts,
            }
        )
    text = {}
    with (root / "provisions.jsonl").open(encoding="utf-8") as handle:
        for line in handle:
            p = json.loads(line)
            key = (p["doc_id"], p["label"])
            # Điều, hoặc phần/mục/toàn văn khi văn bản không chia Điều (nhãn như "II"); ưu tiên Điều nếu trùng nhãn
            if key in need and (key not in text or p["kind"] == "article"):
                text[key] = " ".join(p["text"].split())[:ARTICLE_CHARS]
    for t in tasks:
        q = qa[t["query_id"]]
        t["question"] = (q.get("question") or "")[:QUESTION_CHARS]
        t["answer"] = (q.get("answer") or "")[:ANSWER_CHARS]
        items = []
        for k, a in enumerate(t["arts"], 1):
            doc_id, label = a.split(":", 1)
            d = docs.get(doc_id, {})
            items.append(
                f"{k}. {d.get('number', '?')} ({(d.get('title') or '')[:140]}), hiệu lực {d.get('valid_from')} đến "
                f'{d.get("valid_to") or "nay"}, Điều {label}: "{text.get((doc_id, label), "")}"'
            )
        t["prompt"] = PROMPT.format(
            date=t["query_time"],
            question=t["question"],
            answer=t["answer"],
            n=len(items),
            items="\n".join(items),
        )
    return tasks


def parse(reply: str, n: int) -> list[dict]:
    found = re.search(r"\{.*\}", reply, re.DOTALL)
    if not found:
        raise ValueError("không có JSON")
    items = {int(x["k"]): x for x in json.loads(found.group(0)).get("items", [])}
    if set(items) != set(range(1, n + 1)):
        raise ValueError("thiếu hoặc thừa mục")
    if any(x.get("verdict") not in VERDICTS for x in items.values()):
        raise ValueError("verdict lạ")
    return [items[k] for k in range(1, n + 1)]


def cmd_run(args) -> None:
    tasks = build_tasks(args)
    args.out.mkdir(parents=True, exist_ok=True)
    res = args.out / "results.jsonl"
    done = {r["query_id"] for r in _rows(res) if r["status"] == "OK"} if res.exists() else set()
    todo = [t for t in tasks if t["query_id"] not in done]
    print(
        f"cần chấm {len(todo)} / {len(tasks)} câu, {sum(len(t['arts']) for t in todo)} Điều",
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

    def work(t):
        row = {k: t[k] for k in ("query_id", "query_time", "gold", "tops", "arts")}
        try:
            reply = call(
                args.model,
                [{"role": "system", "content": SYSTEM}, {"role": "user", "content": t["prompt"]}],
                6000,
            )
            row |= {"status": "OK", "verdicts": parse(reply, len(t["arts"]))}
        except Exception as error:  # noqa: BLE001 - ghi lỗi, chạy lại sẽ thử lại
            row |= {"status": "ERROR", "err": str(error)[:200]}
        with lock, res.open("a", encoding="utf-8") as sink:
            sink.write(json.dumps(row, ensure_ascii=False) + "\n")

    with cf.ThreadPoolExecutor(args.workers) as pool:
        list(pool.map(work, todo))
    last = {r["query_id"]: r for r in _rows(res)}
    print("xong", dict(collections.Counter(r["status"] for r in last.values())), flush=True)


def cmd_summarize(args) -> None:
    rows = [
        r
        for r in {r["query_id"]: r for r in _rows(args.out / "results.jsonl")}.values()
        if r["status"] == "OK"
    ]
    gold_v = collections.Counter()
    out = {"n_queries": len(rows), "systems": {}}
    for r in rows:
        v = {a: x["verdict"] for a, x in zip(r["arts"], r["verdicts"], strict=True)}
        for g in r["gold"]:
            gold_v[v[g]] += 1
    for s in next(iter(rows))["tops"]:
        c = collections.Counter()
        recall_strict = 0.0
        for r in rows:
            v = {a: x["verdict"] for a, x in zip(r["arts"], r["verdicts"], strict=True)}
            top, gold = r["tops"][s], set(r["gold"])
            non = [a for a in top if a not in gold]
            c["non_gold"] += len(non)
            for a in non:
                c[f"non_gold_{v[a]}"] += 1
            strict = any(a in gold for a in top)
            lenient = strict or any(v[a] == "can_cu" for a in non)
            c["success_strict"] += strict
            c["success_lenient"] += lenient
            recall_strict += sum(g in top for g in gold) / len(gold)
            c["can_cu_in_top10"] += sum(v[a] == "can_cu" for a in top)
        n = len(rows)
        out["systems"][s] = {
            "success@10 strict": c["success_strict"] / n,
            "success@10 tính cả căn cứ LLM": c["success_lenient"] / n,
            "R@10 strict": recall_strict / n,
            "Điều can_cu trong top-10 mỗi câu": c["can_cu_in_top10"] / n,
            "Điều không gold trong top-10": {
                k.removeprefix("non_gold_"): c[k] for k in c if k.startswith("non_gold")
            },
        }
    out["gold_verdicts"] = dict(gold_v)
    (args.out / "summary.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), "utf-8")
    print(json.dumps(out, ensure_ascii=False, indent=1))


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("command", choices=["run", "summarize"])
    p.add_argument("--root", type=Path, required=True)
    p.add_argument("--pools", type=Path)
    p.add_argument("--scores", nargs="+", type=Path)
    p.add_argument("--set", default="test_b")
    p.add_argument("--systems", nargs="+")
    p.add_argument("--n", type=int, default=100)
    p.add_argument("--seed", type=int, default=7)
    p.add_argument("--model", default="cx/gpt-6-luna")
    p.add_argument("--workers", type=int, default=6)
    p.add_argument("--out", type=Path, required=True)
    args = p.parse_args()
    (cmd_run if args.command == "run" else cmd_summarize)(args)


if __name__ == "__main__":
    main()
