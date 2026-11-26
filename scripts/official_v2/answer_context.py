"""Sinh câu trả lời từ selected evidence của corpus v2 qua API tương thích OpenAI (Luna 6 qua 9router).

Đầu vào là `selected.jsonl` của `eval_context.py`. Dùng chế độ `extract_then_answer` và bộ đọc đầu ra của
`generation/qa.py`; không chạy bộ kiểm NLI, nên mỗi dòng ghi `semantic_verification = NOT_RUN`: câu trả lời chưa được
kiểm là có được căn cứ hỗ trợ. API key đọc từ biến môi trường `LLM_API_KEY` hoặc `--key-file`, không ghi ra đầu ra.
Chỉ chạy tập phát triển; chạy lại sẽ bỏ qua câu đã `OK`.
"""

from __future__ import annotations

import argparse
import json
import os
import re
from pathlib import Path

import httpx

from labor_law_rag.generation.answer_layer import (
    ANSWER_LAYER_FORMAT,
    context_segments,
    excerpt_evidence,
    render_answer,
)
from labor_law_rag.generation.context import render_evidence_body
from labor_law_rag.generation.openai_compat import OpenAICompatGenerator
from labor_law_rag.generation.qa import (
    GenerationError,
    VerificationError,
    _parse_generator_output,
)
from labor_law_rag.official.generator_context import build_generator_context

last_context: dict | None = None  # cho kiểm thử đọc context vừa dựng


def segment_ids_of(context: dict) -> list[str]:
    return list(context_segments(context))


def _rows(path: Path):
    with path.open(encoding="utf-8") as handle:
        for line in handle:
            if line.strip():
                yield json.loads(line)


def _answer(generator, context: dict) -> dict:
    row: dict = {"status": "OK", "answer": None, "raw_output": None}
    try:
        row["raw_output"] = generator.generate(context)
        parsed = _parse_generator_output(
            row["raw_output"], context=context, expected_format=ANSWER_LAYER_FORMAT
        )
    except VerificationError as error:
        return row | {"status": "INVALID_OUTPUT", "error": str(error)}
    except GenerationError as error:
        return row | {"status": "GENERATION_ERROR", "error": str(error)}
    claims = parsed["claims"]
    used = list(dict.fromkeys(e for c in claims for e in c["evidence_ids"]))
    order = [r["evidence_id"] for r in context["evidence"] if r["evidence_id"] in used]
    segments = list(
        dict.fromkeys(s for c in claims for s in parsed["segments"]["by_claim"][c["claim_id"]])
    )
    citations = {r["evidence_id"]: r["citation"] for r in context["evidence"]}
    excerpts = {r["evidence_id"]: r["text"] for r in excerpt_evidence(segments, context)}
    return row | {
        "coverage": parsed.get("coverage"),
        "answer": render_answer(claims, order) if claims else "",
        "claims": claims,
        "citations": [
            {"number": n, **citations[e], "excerpt": excerpts[e]} for n, e in enumerate(order, 1)
        ],
    }


def main(argv: list[str] | None = None, transport: httpx.BaseTransport | None = None) -> None:
    global last_context
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--selected", type=Path, required=True)
    parser.add_argument("--policy", default="official")
    parser.add_argument("--set", default="dev_b")
    parser.add_argument("--limit", type=int, required=True, help="số câu đầu của tập")
    parser.add_argument("--base-url", default="http://localhost:20128/v1")
    parser.add_argument("--model", default="cx/gpt-6-luna")
    parser.add_argument("--key-file", type=Path)
    parser.add_argument("--max-new-tokens", type=int, default=2048)
    parser.add_argument("--count-qwen-tokens", action="store_true")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    if not re.fullmatch(r"[a-z0-9_]+", args.set) or args.set.startswith("test"):
        raise SystemExit(f"{args.set}: chỉ chạy tập phát triển, không chạy trên tập test")
    if args.limit <= 0:
        raise SystemExit("limit phải lớn hơn 0")
    if args.key_file:
        os.environ["LLM_API_KEY"] = args.key_file.read_text("utf-8").strip()

    questions = list(_rows(args.root / "datasets" / f"{args.set}.jsonl"))[: args.limit]
    selected = {
        r["query_id"]: r["unit_ids"] for r in _rows(args.selected) if r["policy"] == args.policy
    }
    if any(q["query_id"] not in selected for q in questions):
        raise SystemExit(f"thiếu context của policy {args.policy}")
    out = args.out / "answers.jsonl"
    done = {r["query_id"] for r in _rows(out) if r["status"] == "OK"} if out.exists() else set()
    todo = [q for q in questions if q["query_id"] not in done]

    needed = {u for q in todo for u in selected[q["query_id"]]}
    units = {u["unit_id"]: u for u in _rows(args.root / "units.jsonl") if u["unit_id"] in needed}
    if needed - units.keys():
        raise SystemExit(f"thiếu {len(needed - units.keys())} unit trong units.jsonl")
    documents = {d["id"]: d for d in _rows(args.root / "documents.jsonl")}
    generator = OpenAICompatGenerator(
        base_url=args.base_url,
        model=args.model,
        max_new_tokens=args.max_new_tokens,
        answer_mode="extract_then_answer",
        transport=transport,
    )
    args.out.mkdir(parents=True, exist_ok=True)
    for q in todo:
        chosen = [units[u] for u in selected[q["query_id"]]]
        context = build_generator_context(q["query"], q.get("query_time"), chosen, documents)
        last_context = context
        row = {
            "query_id": q["query_id"],
            "question": q["query"],
            "query_time": q.get("query_time"),
            **_answer(generator, context),
            "semantic_verification": "NOT_RUN",
            "n_evidence": len(chosen),
            # tỷ lệ Điều gold có trong context, chỉ để đọc kết quả; không đưa vào model
            "gold_in_context": len(
                set(q["gold"])
                & {f"{u['doc_id']}:{u['provision_id'].split(':', 2)[2]}" for u in chosen}
            )
            / len(q["gold"]),
            "evidence_body_chars": len(render_evidence_body(context["evidence"])),
            "model": args.model,
            "call": generator.last_call,
        }
        if args.count_qwen_tokens:
            row["evidence_qwen_tokens"] = generator.count_evidence_tokens(context)
        with out.open("a", encoding="utf-8") as sink:
            sink.write(json.dumps(row, ensure_ascii=False) + "\n")
        print(f"{q['query_id']} {row['status']} coverage={row.get('coverage')}", flush=True)


if __name__ == "__main__":
    main()
