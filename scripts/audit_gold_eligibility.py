"""Phân loại Điều gold theo độ phủ corpus và cờ eligibility tĩnh; chỉ đọc, không đổi dữ liệu."""

from __future__ import annotations

import argparse
import hashlib
import json
from collections import Counter, defaultdict
from pathlib import Path

_CLASSES = ("ALL_ELIGIBLE", "PARTIAL", "BLOCKED_ALL", "NO_C1_UNITS", "MISSING_IN_CORPUS")
_UNREACHABLE = {"BLOCKED_ALL", "NO_C1_UNITS", "MISSING_IN_CORPUS"}


def _article_id(path):
    return next((part.partition(":")[2] for part in path if part.startswith("ARTICLE:")), None)


def audit(labels, versions, metadata):
    """Cờ `normative_retrieval_eligible` là cờ tĩnh, chưa phải gate theo từng câu hỏi."""
    version_keys = {
        f"{row['document_label'].split(' — ')[0].strip()}::article:{row['article_label'].partition(':')[2]}".casefold()
        for row in versions
        if row["article_label"].startswith("ARTICLE:")
    }
    units = defaultdict(list)
    for row in metadata:
        article = _article_id(row["structure"]["path"])
        if row["unit_type"] == "PROVISION_VERSION" and article is not None:
            units[f"{row['document']['number']}::article:{article}".casefold()].append(row)

    queries = {}
    for row in labels:
        keys = row.get("source_article_keys")
        if not isinstance(keys, list):
            raise TypeError("Label thiếu source_article_keys dạng danh sách")
        if row["query_id"] in queries:
            raise ValueError(f"query_id trùng: {row['query_id']}")
        queries[row["query_id"]] = keys

    per_article, reasons = {}, Counter()
    for key in sorted({key for keys in queries.values() for key in keys}):
        folded = key.casefold()
        rows = units.get(folded, [])
        eligible = sum(bool(row["normative_retrieval_eligible"]) for row in rows)
        if folded not in version_keys and not rows:
            label = "MISSING_IN_CORPUS"
        elif not rows:
            label = "NO_C1_UNITS"
        elif eligible == 0:
            label = "BLOCKED_ALL"
        else:
            label = "ALL_ELIGIBLE" if eligible == len(rows) else "PARTIAL"
        if label == "BLOCKED_ALL":
            reasons.update(row["temporal"].get("eligibility_reason") for row in rows)
        per_article[key] = {
            "classification": label,
            "c1_units": len(rows),
            "eligible_units": eligible,
            "in_b0_corpus": folded in version_keys,
        }

    unreachable = {key for key, row in per_article.items() if row["classification"] in _UNREACHABLE}
    return {
        "gate": "STATIC_FLAG_NOT_PER_QUERY_GATE",
        "queries_total": len(queries),
        "per_article": per_article,
        "article_counts": {
            name: sum(row["classification"] == name for row in per_article.values())
            for name in _CLASSES
        },
        "articles_missing_in_b0_corpus": sorted(
            key for key, row in per_article.items() if not row["in_b0_corpus"]
        ),
        "queries_with_unreachable_gold": sorted(
            qid for qid, keys in queries.items() if unreachable & set(keys)
        ),
        "queries_all_gold_unreachable": sorted(
            qid for qid, keys in queries.items() if keys and set(keys) <= unreachable
        ),
        "blocked_reasons": dict(reasons),
    }


def _jsonl(path):
    return [json.loads(line) for line in Path(path).read_text(encoding="utf-8").splitlines()]


def _sha(path):
    with Path(path).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("labels", "versions", "metadata"):
        parser.add_argument(f"--{name}", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    result = audit(_jsonl(args.labels), _jsonl(args.versions), _jsonl(args.metadata))
    result["inputs_sha256"] = {
        name: _sha(getattr(args, name)) for name in ("labels", "versions", "metadata")
    }
    args.output.mkdir(parents=True, exist_ok=False)
    (args.output / "audit.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return result


if __name__ == "__main__":
    main()
