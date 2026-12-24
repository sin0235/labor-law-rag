"""Sửa dữ liệu train v2 theo rà soát ngày 19/11/2026 (Toàn: "fix hết đi"); rà bằng mô hình, không phải rà soát thủ công.

Lệnh (chạy từ gốc repo với PYTHONPATH=src):
  cap       chọn câu ngoài giữ lại: mỗi Điều gold tối đa `--cap` câu (thứ tự cố định theo băm query_id), ghi external_keep.json
  review    LLM chấm Điều gold của câu ngoài đã giữ có trả lời được câu hỏi không (cần KEY_FILE), ghi external_review.jsonl
  apply     ghi datasets/<out>/{train,train_external,train_syn}.jsonl từ datasets/<src>/ (mặc định final_denoised):
            - câu ngoài: chỉ giữ câu trong external_keep.json và mọi Điều gold được LLM chấm "dung" hoặc "mot_phan";
            - mọi tập: bỏ negative thuộc Điều A_dev hoặc A_test (test không lọt vào mining), bỏ unit đó khỏi mask_units;
            - câu có `query_time` (chính thức, phần syn có ngày): bỏ positive và negative không còn hiệu lực tại ngày đó
              (test_b chỉ chấm gold còn hiệu lực, C1 lọc hiệu lực trước khi xếp hạng; 22/11/2026 thêm negative và syn,
              trước đó chỉ positive của câu chính thức); câu hết positive thì bỏ;
            ghi kèm exclude_negative_articles.json (A_dev cộng A_test) cho trainer (`data.negative_exclude_articles`).
"""

import argparse
import collections
import concurrent.futures as cf
import hashlib
import importlib.util
import json
import os
import re
import threading
from pathlib import Path

from labor_law_rag.official.corpus.validity import in_force

NAMES = ("train", "train_external", "train_syn")
ARTICLE_CHARS = 3000
PROMPT = """Bạn kiểm tra nhãn dữ liệu huấn luyện mô hình truy xuất văn bản pháp luật Việt Nam.

CÂU HỎI:
\"\"\"{query}\"\"\"

ĐIỀU LUẬT ĐƯỢC GÁN LÀ CĂN CỨ TRẢ LỜI ({doc}, Điều {label}):
\"\"\"{text}\"\"\"

Điều luật này có phải là căn cứ để trả lời câu hỏi không?
- "dung": Điều này trả lời được câu hỏi hoặc là căn cứ chính để trả lời.
- "mot_phan": liên quan trực tiếp, là một phần căn cứ, nhưng chưa đủ để trả lời.
- "khong": không trả lời được câu hỏi (gán nhầm Điều, nhầm văn bản, chỉ cùng lĩnh vực).
Chỉ trả về một dòng JSON: {{"verdict": "dung|mot_phan|khong", "reason": "một câu ngắn"}}"""


def rows(path: Path):
    with path.open(encoding="utf-8") as handle:
        for line in handle:
            if line.strip():
                yield json.loads(line)


def article(uid: str) -> str:
    doc, _, rest = uid.split(":", 2)
    return f"{doc}:{rest.split('#')[0]}"


def order_key(qid: str) -> str:
    return hashlib.sha256(qid.encode()).hexdigest()


def cmd_cap(args) -> None:
    src = args.root / "datasets" / args.src / "train_external.jsonl"
    count, keep, dropped = collections.Counter(), [], 0
    for r in sorted(rows(src), key=lambda r: order_key(r["query_id"])):
        if any(count[g] >= args.cap for g in r["gold"]):
            dropped += 1
            continue
        count.update(r["gold"])
        keep.append(r["query_id"])
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "external_keep.json").write_text(
        json.dumps({"cap": args.cap, "keep": sorted(keep)}, ensure_ascii=False), encoding="utf-8"
    )
    print(
        json.dumps(
            {
                "cap": args.cap,
                "kept": len(keep),
                "dropped": dropped,
                "max_per_article": max(count.values()),
            }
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


def cmd_review(args) -> None:
    keep = set(json.loads((args.out / "external_keep.json").read_text("utf-8"))["keep"])
    src = args.root / "datasets" / args.src / "train_external.jsonl"
    tasks = [
        {"query_id": r["query_id"], "query": r["query"], "article": g}
        for r in rows(src)
        if r["query_id"] in keep
        for g in r["gold"]
    ]
    res = args.out / "external_review.jsonl"
    done = (
        {(r["query_id"], r["article"]) for r in rows(res) if r["status"] == "OK"}
        if res.exists()
        else set()
    )
    todo = [t for t in tasks if (t["query_id"], t["article"]) not in done]
    print(f"cần chấm {len(todo)} / {len(tasks)}", flush=True)
    need = {t["article"] for t in todo}
    docs = {d["id"]: d for d in rows(args.root / "documents.jsonl")}
    parts = collections.defaultdict(list)
    with (args.root / "units.jsonl").open(encoding="utf-8") as handle:
        for line in handle:
            i = line.find('"unit_id": "')
            uid = line[i + 12 : line.find('"', i + 12)]
            if article(uid) in need:
                parts[article(uid)].append((uid, " ".join(json.loads(line)["text_raw"].split())))
    text = {a: " ".join(t for _, t in sorted(v))[:ARTICLE_CHARS] for a, v in parts.items()}
    call = _load_call()(
        os.environ.get("LLM_BASE", "http://localhost:20128/v1/chat/completions"),
        Path(os.environ["KEY_FILE"]).read_text().strip(),
    )
    lock, count = threading.Lock(), [0]

    def work(t):
        doc_id, label = t["article"].split(":", 1)
        d = docs.get(doc_id) or {}
        prompt = PROMPT.format(
            query=t["query"],
            doc=d.get("number", doc_id),
            label=label,
            text=text.get(t["article"], ""),
        )
        try:
            reply = call(args.model, [{"role": "user", "content": prompt}], 2000)
            match = re.search(r"\{.*\}", reply, re.DOTALL)
            if match is None:
                raise ValueError("không tìm thấy JSON trong phản hồi")
            v = json.loads(match.group(0))
            if v.get("verdict") not in {"dung", "mot_phan", "khong"}:
                raise ValueError(f"verdict lạ: {v.get('verdict')!r}")
            out = {
                **t,
                "status": "OK",
                "verdict": v["verdict"],
                "reason": v.get("reason", ""),
                "model": args.model,
            }
        except Exception as error:  # noqa: BLE001 - ghi lỗi, chạy lại sẽ thử lại
            out = {**t, "status": "ERROR", "err": str(error)[:200], "model": args.model}
        with lock:
            with res.open("a", encoding="utf-8") as sink:
                sink.write(json.dumps(out, ensure_ascii=False) + "\n")
            count[0] += 1
            if count[0] % 200 == 0:
                print(f"{count[0]}/{len(todo)}", flush=True)

    with cf.ThreadPoolExecutor(args.workers) as pool:
        list(pool.map(work, todo))
    last = {(r["query_id"], r["article"]): r for r in rows(res)}
    print(
        "xong",
        dict(collections.Counter(r.get("verdict", r["status"]) for r in last.values())),
        flush=True,
    )


def cmd_apply(args) -> None:
    split = json.loads((args.root / "split_articles.json").read_text("utf-8"))
    held = set(split["a_dev"]) | set(split["a_test"])
    keep = set(json.loads((args.out / "external_keep.json").read_text("utf-8"))["keep"])
    verdict = {}
    for r in rows(args.out / "external_review.jsonl"):
        if r["status"] == "OK":
            verdict[(r["query_id"], r["article"])] = r["verdict"]
    validity = {}
    with (args.root / "units.jsonl").open(encoding="utf-8") as handle:
        for line in handle:
            u = json.loads(line)
            validity[u["unit_id"]] = {k: u[k] for k in ("valid_from", "valid_to", "end_known")}
    out_dir = args.root / "datasets" / args.dataset_name
    out_dir.mkdir(parents=True, exist_ok=True)
    summary = {}
    for name in NAMES:
        stats = collections.Counter()
        with (out_dir / f"{name}.jsonl").open("w", encoding="utf-8") as sink:
            for r in rows(args.root / "datasets" / args.src / f"{name}.jsonl"):
                stats["rows_in"] += 1
                if name == "train_external":
                    if r["query_id"] not in keep:
                        stats["drop_cap"] += 1
                        continue
                    v = [verdict.get((r["query_id"], g)) for g in r["gold"]]
                    if None in v:
                        raise SystemExit(
                            f"chưa có nhãn LLM cho gold của {r['query_id']}; chạy review trước"
                        )
                    if "khong" in v:
                        stats["drop_gold_khong"] += 1
                        continue
                positives, when = r["positives"], r.get("query_time")
                if when:
                    live = [p for p in positives if in_force(validity[p], when)]
                    stats["positives_dropped_not_live"] += len(positives) - len(live)
                    if not live:
                        stats["drop_no_live_positive"] += 1
                        continue
                    positives = live
                negatives = [n for n in r["negatives"] if article(n["unit_id"]) not in held]
                stats["negatives_dropped_heldout"] += len(r["negatives"]) - len(negatives)
                if when:
                    alive = [n for n in negatives if in_force(validity[n["unit_id"]], when)]
                    stats["negatives_dropped_not_live"] += len(negatives) - len(alive)
                    negatives = alive
                mask = [u for u in r.get("mask_units", []) if article(u) not in held]
                stats["rows_out"] += 1
                stats["rows_without_hard_negative"] += not negatives
                sink.write(
                    json.dumps(
                        {**r, "positives": positives, "negatives": negatives, "mask_units": mask},
                        ensure_ascii=False,
                    )
                    + "\n"
                )
        summary[name] = dict(sorted(stats.items()))
    # khóa Điều theo đúng `evaluation/train_mining.article_key` của trainer (`SỐ HIỆU VIẾT HOA::article:nhãn`; số hiệu
    # trong gói trùng mã văn bản), cho data.negative_exclude_articles. Bản đầu (22/11) quên viết hoa nên 26 khóa của văn
    # bản mã UUID không khớp corpus và trainer dừng khi nạp.
    keys = sorted(f"{a.split(':', 1)[0].upper()}::article:{a.split(':', 1)[1]}" for a in held)
    (out_dir / "exclude_negative_articles.json").write_text(
        json.dumps(keys, ensure_ascii=False), encoding="utf-8"
    )
    summary["method"] = (
        "rà bằng mô hình (LLM), không phải rà soát thủ công; gold không bị sửa, chỉ loại câu"
    )
    (out_dir / "fix.summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=1) + "\n", encoding="utf-8"
    )
    print(json.dumps(summary, ensure_ascii=False))


def main() -> None:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    sub = parser.add_subparsers(dest="cmd", required=True)
    for name, func in (("cap", cmd_cap), ("review", cmd_review), ("apply", cmd_apply)):
        p = sub.add_parser(name)
        p.add_argument("--root", type=Path, required=True)
        p.add_argument("--out", type=Path, required=True, help="thư mục làm việc")
        p.add_argument(
            "--src", default="final_denoised", help="thư mục câu train nguồn trong datasets/"
        )
        p.set_defaults(func=func)
        if name == "cap":
            p.add_argument("--cap", type=int, default=20)
        if name == "review":
            p.add_argument("--model", default="ag/gemini-3.8-flash-high")
            p.add_argument("--workers", type=int, default=24)
        if name == "apply":
            p.add_argument("--dataset-name", default="final_fix")
    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
