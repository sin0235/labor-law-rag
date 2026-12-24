"""Rà nhãn gold bằng LLM: với mỗi câu Q&A có gold đầy đủ, hỏi mô hình xem từng trích dẫn (văn bản, Điều) mà bộ trích tự động
rút ra có đúng là căn cứ câu trả lời viện dẫn không, và câu trả lời có viện dẫn Điều nào mà danh sách bỏ sót không.

Đây là rà bằng mô hình, không phải rà soát thủ công. Kết quả dùng để LOẠI câu nghi ngờ khỏi train và đánh giá, không dùng để
sửa nhãn. Lệnh:
  run        gọi LLM (cần KEY_FILE), ghi results.jsonl, tiếp tục được khi bị ngắt
  summarize  tổng hợp các lượt rà thành gold_review.json trong thư mục corpus (danh sách câu bị loại kèm lý do)
Chạy từ gốc repo với PYTHONPATH=src.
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

SYSTEM = "Bạn kiểm tra nhãn dữ liệu pháp luật Việt Nam một cách cẩn thận, chỉ dựa vào văn bản được cung cấp."
PROMPT = """Dưới đây là một câu hỏi gửi cổng Chính sách Online và câu trả lời chính thức của cơ quan nhà nước.

CÂU HỎI:
\"\"\"{question}\"\"\"

CÂU TRẢ LỜI:
\"\"\"{answer}\"\"\"

Một chương trình tự động đã rút ra các Điều luật mà câu trả lời viện dẫn làm căn cứ:
{items}

Với từng mục, cho biết câu trả lời có viện dẫn ĐÚNG Điều đó của ĐÚNG văn bản đó làm căn cứ trả lời hay không:
- "dung": câu trả lời viện dẫn đúng số Điều này của đúng văn bản này (kể cả khi chỉ nêu khoản, điểm thuộc Điều này).
- "sai": số Điều hoặc văn bản bị gán nhầm (ví dụ Điều thuộc văn bản khác, "Điều X của Thông tư này" bị gán cho văn bản khác,
  nhầm số), hoặc Điều chỉ xuất hiện bên trong đoạn trích nguyên văn của một văn bản khác.
- "khong_chac": không đủ thông tin để kết luận.
Sau đó liệt kê các Điều mà câu trả lời viện dẫn làm căn cứ nhưng KHÔNG có trong danh sách (ghi số hiệu hoặc tên văn bản và số Điều).
Chỉ trả về một dòng JSON:
{{"items": [{{"k": 1, "verdict": "dung|sai|khong_chac", "reason": "một câu ngắn"}}], "missing": [{{"document": "...", "article": "..."}}]}}"""
ANSWER_CHARS, QUESTION_CHARS, ARTICLE_CHARS = 7000, 2000, 260


def _load_call():
    spec = importlib.util.spec_from_file_location(
        "sq", Path(__file__).resolve().parents[2] / "synthetic" / "synthetic_queries_v2.py"
    )
    if spec is None or spec.loader is None:
        raise RuntimeError("Không thể nạp module synthetic_queries_v2")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.make_call


def _rows(path: Path) -> list[dict]:
    return [json.loads(x) for x in path.read_text("utf-8").splitlines() if x.strip()]


def build_tasks(root: Path) -> list[dict]:
    split = {r["query_id"]: r for r in _rows(root / "split.jsonl")}
    qa = {r["query_id"]: r for r in _rows(root / "qa.jsonl")}
    docs = {d["id"]: d for d in _rows(root / "documents.jsonl")}
    tasks, need = [], set()
    for r in _rows(root / "gold_candidates.jsonl"):
        s = split.get(r["query_id"])
        if not s or not s["complete"] or s["split"] == "drop" or r["query_id"] not in qa:
            continue
        cites = []
        for c in r["citations"]:
            if c["quoted"] or any(
                x["doc_id"] == c["doc_id"] and x["label"] == c["label"] for x in cites
            ):
                continue
            cites.append(c)
            need.add((c["doc_id"], c["label"]))
        tasks.append({"query_id": r["query_id"], "cites": cites})
    text = {}
    with (root / "provisions.jsonl").open(encoding="utf-8") as handle:
        for line in handle:
            p = json.loads(line)
            if p["kind"] == "article" and (p["doc_id"], p["label"]) in need:
                text[(p["doc_id"], p["label"])] = " ".join(p["text"].split())[:ARTICLE_CHARS]
    for t in tasks:
        q = qa[t["query_id"]]
        t["question"] = (q.get("question") or "")[:QUESTION_CHARS]
        t["answer"] = (q.get("answer") or "")[:ANSWER_CHARS]
        t["items"] = [
            {
                "k": i + 1,
                "doc_id": c["doc_id"],
                "label": c["label"],
                "doc": f"{docs[c['doc_id']]['number']} ({(docs[c['doc_id']].get('title') or '')[:160]})",
                "article_text": text.get((c["doc_id"], c["label"]), ""),
            }
            for i, c in enumerate(t["cites"])
        ]
    return tasks


def prompt(task: dict) -> str:
    items = "\n".join(
        f'{it["k"]}. Điều {it["label"]} của văn bản {it["doc"]}. Đầu Điều: "{it["article_text"]}"'
        for it in task["items"]
    )
    return PROMPT.format(question=task["question"], answer=task["answer"], items=items)


def parse(reply: str, n: int) -> dict:
    found = re.search(r"\{.*\}", reply, re.DOTALL)
    if not found:
        raise ValueError("không có JSON")
    data = json.loads(found.group(0))
    verdicts = {int(x["k"]): x for x in data.get("items", [])}
    if set(verdicts) != set(range(1, n + 1)):
        raise ValueError("thiếu hoặc thừa mục")
    for x in verdicts.values():
        if x.get("verdict") not in {"dung", "sai", "khong_chac"}:
            raise ValueError(f"verdict lạ: {x.get('verdict')!r}")
    return {"items": [verdicts[k] for k in range(1, n + 1)], "missing": data.get("missing") or []}


def cmd_run(args) -> None:
    tasks = build_tasks(args.root)
    out = args.out / args.model.replace("/", "_")
    out.mkdir(parents=True, exist_ok=True)
    res = out / "results.jsonl"
    done = {r["query_id"] for r in _rows(res) if r["status"] == "OK"} if res.exists() else set()
    only = set(json.loads(args.only.read_text("utf-8"))["exclude"]) if args.only else None
    todo = [
        t for t in tasks if t["query_id"] not in done and (only is None or t["query_id"] in only)
    ][: args.limit or None]
    print(f"cần rà {len(todo)} / {len(tasks)} câu", flush=True)
    call = _load_call()(
        os.environ.get("LLM_BASE", "http://localhost:20128/v1/chat/completions"),
        Path(os.environ["KEY_FILE"]).read_text().strip(),
    )
    lock, count = threading.Lock(), [0]

    def work(task):
        try:
            reply = call(
                args.model,
                [{"role": "system", "content": SYSTEM}, {"role": "user", "content": prompt(task)}],
                4000,
            )
            row = {"query_id": task["query_id"], "status": "OK", **parse(reply, len(task["items"]))}
        except Exception as error:  # noqa: BLE001 - ghi lỗi của câu, chạy lại sẽ thử lại
            row = {"query_id": task["query_id"], "status": "ERROR", "err": str(error)[:200]}
        row["items_ref"] = [{"doc_id": it["doc_id"], "label": it["label"]} for it in task["items"]]
        with lock:
            with res.open("a", encoding="utf-8") as sink:
                sink.write(json.dumps(row, ensure_ascii=False) + "\n")
            count[0] += 1
            if count[0] % 100 == 0:
                print(f"{count[0]}/{len(todo)}", flush=True)

    with cf.ThreadPoolExecutor(args.workers) as pool:
        list(pool.map(work, todo))
    last = {r["query_id"]: r for r in _rows(res)}
    print("xong", dict(collections.Counter(r["status"] for r in last.values())), flush=True)


def _flags(row: dict) -> list[str]:
    wrong = [x for x in row["items"] if x["verdict"] == "sai"]
    return (
        [f"sai {len(wrong)} trích dẫn ({wrong[0].get('reason', '')[:80]})"] if wrong else []
    ) + ([f"thiếu {len(row['missing'])} Điều"] if row["missing"] else [])


def cmd_summarize(args) -> None:
    """Lượt đầu (`--runs` đầu tiên) rà mọi câu; các lượt sau chỉ kiểm lại những câu lượt đầu đã đánh dấu.
    `exclude`: mọi lượt cùng đánh dấu, loại khỏi train và đánh giá. `exclude_eval`: lượt đầu đánh dấu nhưng có lượt sau
    không đồng ý, chỉ loại khỏi dev/test/eval (giữ ở train)."""
    runs = {}
    for path in args.runs:
        runs[path.parent.name] = {r["query_id"]: r for r in _rows(path) if r["status"] == "OK"}
    first, *rest = runs.values()
    names = list(runs)
    exclude, exclude_eval = {}, {}
    for qid, row in sorted(first.items()):
        why: dict[str, list[str] | None] = {names[0]: _flags(row)}
        for name, rows in zip(names[1:], rest, strict=True):
            why[name] = _flags(rows[qid]) if qid in rows else None
        if not why[names[0]]:
            continue
        agreed = all(v for v in why.values())
        (exclude if agreed else exclude_eval)[qid] = why
    report = {
        "method": "rà bằng LLM, không phải rà soát thủ công; câu nghi ngờ bị loại, nhãn không bị sửa",
        "runs": {name: len(rows) for name, rows in runs.items()},
        "excluded": len(exclude),
        "excluded_eval_only": len(exclude_eval),
        "exclude": exclude,
        "exclude_eval": exclude_eval,
    }
    (args.root / "gold_review.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=1) + "\n", encoding="utf-8"
    )
    print(
        json.dumps(
            {k: v for k, v in report.items() if not k.startswith("exclude")}, ensure_ascii=False
        )
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    sub = parser.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("run")
    p.add_argument("--root", type=Path, required=True)
    p.add_argument("--model", required=True)
    p.add_argument(
        "--out", type=Path, default=Path("artifacts/runs/expand/gold_review_llm_2026-11-18")
    )
    p.add_argument("--workers", type=int, default=12)
    p.add_argument(
        "--only", type=Path, help="gold_review.json: chỉ rà các câu nằm trong `exclude` của tệp này"
    )
    p.add_argument("--limit", type=int, default=0, help="chỉ rà N câu đầu (thử nhỏ)")
    p.set_defaults(func=cmd_run)
    p = sub.add_parser("summarize")
    p.add_argument("--root", type=Path, required=True)
    p.add_argument(
        "--runs", type=Path, nargs="+", required=True, help="các results.jsonl của từng mô hình"
    )
    p.set_defaults(func=cmd_summarize)
    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
