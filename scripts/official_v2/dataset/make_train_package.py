"""Dựng gói dữ liệu train dense cho corpus v2 theo định dạng trainer (`FREEZE.json`, `train/pairs.jsonl`, `corpus/*`).

Gói gồm: câu train (chính thức, ngoài, syn) đã làm sạch negative; câu dev là `dev_b` (origin OFFICIAL_QA, chọn checkpoint theo
Recall@k cấp Điều của riêng dense, `mask_units` là các unit của Điều gold đã thấy bị bỏ khỏi xếp hạng khi đánh giá); units với
`context_header` và `retrieval_text` có đệm `[TEXT] ` như hợp đồng của `indexing.dense`; metadata và graph_edges xuất từ
`train_view` (không có cạnh REFERENCES VERIFIED nên mask in-batch dựa vào cùng Điều, trùng văn bản và bản sao VBHN).
Ghi `FREEZE.json` (sha256 từng tệp) và in sha của chính `FREEZE.json` để điền vào YAML (`data.freeze_sha256`).
Chạy từ gốc repo: python3 scripts/official_v2/dataset/make_train_package.py --root data/processed/official_v2/2026-11-18_r4
"""

import argparse
import collections
import hashlib
import json
from pathlib import Path


def sha(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def rows(path: Path) -> list[dict]:
    return [json.loads(x) for x in path.read_text("utf-8").splitlines() if x.strip()]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--out", type=Path)
    parser.add_argument(
        "--final",
        default="final",
        help="thư mục câu train trong datasets/ (vd final_denoised, 19/11/2026)",
    )
    parser.add_argument(
        "--rerank-scores",
        type=Path,
        nargs="*",
        help="scores_*.jsonl ({q, u, s}) của kernel chấm Yuanbao, gộp thành train/rerank_scores.jsonl",
    )
    parser.add_argument(
        "--exclude",
        nargs="*",
        default=[],
        choices=["train", "train_external", "train_syn"],
        help="tệp câu train bỏ khỏi gói (23/11/2026, Toàn: bỏ external)",
    )
    args = parser.parse_args()
    root = args.root
    out = args.out or root / "train_package"
    (out / "train").mkdir(parents=True, exist_ok=True)
    (out / "corpus").mkdir(parents=True, exist_ok=True)
    final, view = root / "datasets" / args.final, root / "train_view"

    by_article = collections.defaultdict(list)
    n_units = 0
    with (
        (root / "units.jsonl").open(encoding="utf-8") as src,
        (out / "corpus" / "logical_retrieval_units.jsonl").open("w", encoding="utf-8") as sink,
        (out / "corpus" / "validity.jsonl").open("w", encoding="utf-8") as valid_sink,
    ):
        for line in src:
            u = json.loads(line)
            # hiệu lực theo unit cho trainer (`data.validity`, 22/11/2026): lọc unit hết hiệu lực tại ngày hỏi
            valid_sink.write(
                json.dumps(
                    {
                        "unit_id": u["unit_id"],
                        "valid_from": u["valid_from"],
                        "valid_to": u["valid_to"],
                    }
                )
                + "\n"
            )
            by_article[f"{u['doc_id']}:{u['provision_id'].split(':', 2)[2]}"].append(u["unit_id"])
            body = u["text_raw"]
            text = u["retrieval_text"]
            if not text.endswith(body):
                raise SystemExit(f"retrieval_text không kết thúc bằng text_raw: {u['unit_id']}")
            header = text[: len(text) - len(body)].rstrip("\n")
            sink.write(
                json.dumps(
                    {
                        "unit_id": u["unit_id"],
                        "text_raw": body,
                        "context_header": header,
                        "retrieval_text": f"{header}\n[TEXT] {body}",
                    },
                    ensure_ascii=False,
                )
                + "\n"
            )
            n_units += 1

    origins = {"train": "OFFICIAL_QA", "train_external": "EXTERNAL_QA", "train_syn": "SYNTHETIC"}
    counts = collections.Counter()
    with (out / "train" / "pairs.jsonl").open("w", encoding="utf-8") as sink:
        for name, origin in origins.items():
            if name in args.exclude:
                counts[f"{name}_excluded"] = len(rows(final / f"{name}.jsonl"))
                continue
            for r in rows(final / f"{name}.jsonl"):
                sink.write(
                    json.dumps(
                        {
                            "query_id": r["query_id"],
                            "query": r["query"],
                            "query_time": r.get("query_time"),
                            "origin": origin,
                            "split": "train",
                            "positives": r["positives"],
                            "negatives": r["negatives"],
                            # có khi dữ liệu đã lọc false negative (denoise_negatives.py): không làm negative
                            **({"mask_units": r["mask_units"]} if r.get("mask_units") else {}),
                        },
                        ensure_ascii=False,
                    )
                    + "\n"
                )
                counts[name] += 1
        neighbors = collections.defaultdict(
            set
        )  # Điều gần trùng (cặp trực tiếp) để ghi nhận bản sao của gold khi chấm dev
        for pair in rows(root / "article_equiv.jsonl"):
            neighbors[pair["a"]].add(pair["b"])
            neighbors[pair["b"]].add(pair["a"])
        for r in rows(root / "datasets" / "dev_b.jsonl"):
            taken = set(r["gold"]) | set(r["mask"])
            credit = {}
            for g in (g for g in r["gold"] if by_article.get(g)):
                for alias in sorted(neighbors.get(g, set()) - taken):
                    for u in by_article.get(alias, []):
                        credit.setdefault(u, by_article[g][0])
            sink.write(
                json.dumps(
                    {
                        "query_id": r["query_id"],
                        "query": r["query"],
                        "query_time": r.get("query_time"),
                        "origin": "OFFICIAL_QA",
                        "split": "dev",
                        "positives": r["positives"],
                        "negatives": [],
                        "mask_units": [u for a in r["mask"] for u in by_article.get(a, [])],
                        "credit_units": credit,
                    },
                    ensure_ascii=False,
                )
                + "\n"
            )
            counts["dev_b"] += 1
    (out / "corpus" / "metadata.jsonl").write_bytes((view / "metadata.jsonl").read_bytes())
    (out / "corpus" / "graph_edges.jsonl").write_text("", encoding="utf-8")
    (out / "corpus" / "near_duplicates.jsonl").write_bytes(
        (root / "near_duplicates.jsonl").read_bytes()
    )
    extra_files = []
    if (
        args.rerank_scores
    ):  # cache điểm reranker cho lọc N_DENSE trong trainer (data.mine_rerank_cache)
        seen = set()
        with (out / "train" / "rerank_scores.jsonl").open("w", encoding="utf-8") as sink:
            for path in args.rerank_scores:
                for r in rows(path):
                    if (r["q"], r["u"]) not in seen:
                        seen.add((r["q"], r["u"]))
                        sink.write(json.dumps({"q": r["q"], "u": r["u"], "s": r["s"]}) + "\n")
        counts["rerank_scores"] = len(seen)
        extra_files.append("train/rerank_scores.jsonl")
    held = root / "datasets" / args.final / "exclude_negative_articles.json"
    if held.exists():  # Điều A_dev + A_test cấm làm negative (fix_train_v2.py apply)
        (out / "train" / "exclude_negative_articles.json").write_bytes(held.read_bytes())
        extra_files.append("train/exclude_negative_articles.json")
    files = {}
    for rel in (
        "train/pairs.jsonl",
        "corpus/logical_retrieval_units.jsonl",
        "corpus/metadata.jsonl",
        "corpus/graph_edges.jsonl",
        "corpus/near_duplicates.jsonl",
        "corpus/validity.jsonl",
        *extra_files,
    ):
        files[rel] = {"sha256": sha(out / rel), "bytes": (out / rel).stat().st_size}
    freeze = {
        "package": "tlcn-train-v2",
        "corpus_root": str(root),
        "units": n_units,
        "rows": dict(counts),
        "files": files,
    }
    (out / "FREEZE.json").write_text(
        json.dumps(freeze, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(
        json.dumps(
            {
                "out": str(out),
                "units": n_units,
                "rows": dict(counts),
                "freeze_sha256": sha(out / "FREEZE.json"),
            }
        )
    )


if __name__ == "__main__":
    main()
