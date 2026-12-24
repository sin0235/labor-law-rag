"""Chấm câu trả lời của nhiều cấu hình so với đáp án chính thức bằng model (26/11/2026).

Đây là chấm bằng model, không phải rà soát thủ công; đáp án chính thức là chuẩn so sánh. Model chấm khác model sinh và
không được biết câu trả lời thuộc cấu hình nào. Điểm: DUNG 1, MOT_PHAN 0,5, SAI và KHONG_TRA_LOI 0; thêm tỷ lệ SAI vì
trả lời sai tệ hơn không trả lời. Câu trả lời rỗng hoặc lỗi sinh được tính KHONG_TRA_LOI, không gọi model.
Chỉ so trên câu mọi cấu hình đều có; còn câu chưa chấm được thì dừng, không ghi bảng.
"""

from __future__ import annotations

import argparse
import collections
import json
import os
import re
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import httpx

from labor_law_rag.official.retrieval.combined import paired_diff, summarize

SCORE = {"DUNG": 1.0, "MOT_PHAN": 0.5, "SAI": 0.0, "KHONG_TRA_LOI": 0.0}
SYSTEM = """Bạn chấm câu trả lời pháp luật so với ĐÁP ÁN CHÍNH THỨC của cơ quan nhà nước cho cùng câu hỏi.
Chỉ dựa vào đáp án chính thức, không dùng kiến thức riêng. Chọn đúng một mức:
- DUNG: kết luận cho điều người hỏi cần biết khớp đáp án, không có khẳng định trái đáp án.
- MOT_PHAN: đúng một phần ý chính hoặc đúng nhưng thiếu ý quan trọng, không có kết luận trái đáp án.
- SAI: có kết luận hoặc quy định trái đáp án, hoặc trả lời sang vấn đề khác như thể đó là câu trả lời.
- KHONG_TRA_LOI: nói chưa đủ căn cứ và không đưa ra nội dung trả lời được ý nào.
Chỉ xuất JSON: {"verdict": "<mức>", "reason": "<tối đa 40 từ>"}"""


def _rows(path: Path):
    with path.open(encoding="utf-8") as handle:
        for line in handle:
            if line.strip():
                yield json.loads(line)


def _parse(reply: str) -> dict:
    match = re.search(r"\{.*\}", reply, re.DOTALL)
    value = json.loads(match.group(0)) if match else {}
    if value.get("verdict") not in SCORE:
        raise ValueError(f"phán quyết không hợp lệ: {reply[:80]}")
    return value


def main(argv: list[str] | None = None, transport: httpx.BaseTransport | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--run", action="append", required=True, help="tên=đường dẫn answers.jsonl")
    parser.add_argument("--base-url", default="http://localhost:20128/v1")
    parser.add_argument("--model", default="cx/gpt-6.1-terra")
    parser.add_argument("--workers", type=int, default=1)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    key = os.environ.get("LLM_API_KEY", "")
    if not key:
        raise SystemExit("thiếu LLM_API_KEY")
    runs = {}
    for item in args.run:
        name, path = item.split("=", 1)
        runs[name] = {r["query_id"]: r for r in _rows(Path(path))}  # dòng sau thay dòng trước
    ids = sorted(set.intersection(*(set(r) for r in runs.values())))
    official = {r["query_id"]: r.get("answer") for r in _rows(args.root / "qa.jsonl")}
    missing = [q for q in ids if not official.get(q)]
    if not ids or missing:
        raise SystemExit(f"không có câu chung hoặc thiếu đáp án chính thức: {missing[:3]}")

    args.out.mkdir(parents=True, exist_ok=True)
    log = args.out / "verdicts.jsonl"
    done = {(r["run"], r["query_id"]): r for r in _rows(log)} if log.exists() else {}
    client = httpx.Client(
        timeout=300, headers={"Authorization": f"Bearer {key}"}, transport=transport
    )
    lock = threading.Lock()

    def save(row: dict) -> None:
        with lock:
            done[row["run"], row["query_id"]] = row
            with log.open("a", encoding="utf-8") as sink:
                sink.write(json.dumps(row, ensure_ascii=False) + "\n")

    def work(task: tuple[str, str]) -> None:
        name, qid = task
        row = runs[name][qid]
        base = {"run": name, "query_id": qid}
        if row["status"] != "OK" or not (row.get("answer") or "").strip():
            save(base | {"verdict": "KHONG_TRA_LOI", "reason": row["status"]})
            return
        prompt = (
            f"CÂU HỎI:\n{row['question']}\n\nĐÁP ÁN CHÍNH THỨC:\n{official[qid]}\n\n"
            f"CÂU TRẢ LỜI CẦN CHẤM:\n{row['answer']}"
        )
        body = {
            "model": args.model,
            "messages": [
                {"role": "system", "content": SYSTEM},
                {"role": "user", "content": prompt},
            ],
        }
        try:
            response = client.post(f"{args.base_url.rstrip('/')}/chat/completions", json=body)
            response.raise_for_status()
            save(base | _parse(response.json()["choices"][0]["message"]["content"]))
        except (httpx.HTTPError, ValueError, KeyError, IndexError, TypeError) as error:
            print(f"{name} {qid} lỗi chấm: {type(error).__name__}", flush=True)

    todo = [(n, q) for n in runs for q in ids if (n, q) not in done]
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        list(pool.map(work, todo))
    left = sum((n, q) not in done for n in runs for q in ids)
    if left:
        raise SystemExit(f"còn {left} câu chưa chấm được, chạy lại để thử tiếp")

    values = {n: [SCORE[done[n, q]["verdict"]] for q in ids] for n in runs}
    wrong = {n: [float(done[n, q]["verdict"] == "SAI") for q in ids] for n in runs}
    first = next(iter(runs))
    summary = {
        "n": len(ids),
        "judge_model": args.model,
        "runs": {
            n: {
                "counts": dict(collections.Counter(done[n, q]["verdict"] for q in ids)),
                **summarize({"score": values[n], "wrong": wrong[n]}),
            }
            for n in runs
        },
        "pairs": {
            f"{n}:{first}": paired_diff(values[n], values[first]) for n in runs if n != first
        },
    }
    (args.out / "summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=1), "utf-8"
    )
    for n, item in summary["runs"].items():
        print(
            f"{n:18s} diem {item['score']['mean']:.4f} sai {item['wrong']['mean']:.4f} {item['counts']}"
        )
    for name, diff in summary["pairs"].items():
        print(name, {k: round(v, 4) for k, v in diff.items()})


if __name__ == "__main__":
    main()
