"""Suy quan hệ giữa văn bản từ nội dung cho mọi văn bản có nội dung, ghi `relations.jsonl` (thay tệp rỗng của `references`)."""

from __future__ import annotations

import argparse
import collections
import gzip
import json
import multiprocessing
from pathlib import Path

from .text_relations import Index, text_relations

_INDEX: Index | None = None


def _work(doc: dict) -> tuple[list[dict], str | None]:
    try:
        assert _INDEX is not None
        data = json.loads(gzip.decompress(Path(doc["archive"]).read_bytes()))["data"]
        content = (data.get("documentContent") or {}).get("content") or ""
        return text_relations(doc, content, _INDEX), None
    except Exception as error:  # noqa: BLE001 - ghi lỗi theo văn bản, không dừng cả lượt
        return [], f"{type(error).__name__}: {error}"[:100]


def build(root: Path, processes: int = 10) -> dict:
    global _INDEX
    with (root / "documents.jsonl").open(encoding="utf-8") as handle:
        docs = [json.loads(line) for line in handle]
    _INDEX = Index(docs)
    todo = [d for d in docs if d["has_content"]]
    counts, errors = collections.Counter(), collections.Counter()
    context = multiprocessing.get_context(
        "fork"
    )  # forkserver (mặc định 3.14) không thừa hưởng _INDEX
    with (
        context.Pool(processes) as pool,
        (root / "relations.jsonl").open("w", encoding="utf-8") as sink,
    ):
        for edges, error in pool.imap_unordered(_work, todo, chunksize=64):
            if error:
                errors[error] += 1
            for edge in edges:
                counts[edge["type"]] += 1
                sink.write(json.dumps(edge, ensure_ascii=False) + "\n")
    return {
        "docs": len(todo),
        "edges": sum(counts.values()),
        "by_type": dict(counts),
        "errors": sum(errors.values()),
        "error_samples": errors.most_common(3),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--processes", type=int, default=10)
    args = parser.parse_args()
    print(json.dumps(build(args.root, args.processes), ensure_ascii=False))


if __name__ == "__main__":
    main()
