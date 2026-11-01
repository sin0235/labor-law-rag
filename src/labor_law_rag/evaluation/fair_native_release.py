"""Khóa dữ liệu có nhãn nguồn trước inference; không dùng output để chọn câu."""

from __future__ import annotations

import argparse
import json
import tempfile
from collections import Counter
from pathlib import Path

from .cohort_sources import canonical, digest, normalized
from .dataset import _question_components

LAW = "45/2019/QH14"


def select_questions(records, source_audit=None):
    """Giữ câu thuộc corpus nguồn và quyết định chất lượng đã khóa riêng."""
    queries, labels, ledger, seen = [], [], [], set()
    source_audit = source_audit or {}
    for index, row in enumerate(records):
        qid = row.get("id")
        if not isinstance(qid, str) or not qid or qid in seen:
            raise ValueError("query_id thiếu hoặc trùng")
        seen.add(qid)
        refs = row.get("relevant_articles")
        if (
            not isinstance(refs, list)
            or not refs
            or any(
                not isinstance(ref, dict)
                or not ref.get("law_id")
                or not str(ref.get("article_id", "")).strip()
                for ref in refs
            )
        ):
            raise ValueError("Record nguồn thiếu nhãn Điều")
        if any(not isinstance(row.get(k), str) or not row[k].strip() for k in ("text", "answer")):
            raise ValueError("Record nguồn thiếu câu hỏi hoặc đáp án")
        decision = source_audit.get(qid, {})
        in_scope = any(ref["law_id"] == LAW for ref in refs)
        reason = decision.get("reason") if in_scope else "OUTSIDE_NATIVE_LABOR_SCOPE"
        disposition = (
            "QUALITY_LEDGER"
            if reason and in_scope
            else ("MAIN" if in_scope else "OUTSIDE_NATIVE_LABOR_SCOPE")
        )
        ledger.append(
            {
                "query_id": qid,
                "source_locator": f"#/{index}",
                "disposition": disposition,
                "reason": reason,
                "source_record_sha256": digest(canonical(row)),
            }
        )
        if disposition != "MAIN":
            continue
        queries.append({"query_id": qid, "question": row["text"], "task_mode": "SNAPSHOT_QA"})
        labels.append(
            {
                "query_id": qid,
                "references": [row["answer"]],
                "relevant_articles": sorted(
                    {f"{ref['law_id']}::article:{ref['article_id']}" for ref in refs}
                ),
            }
        )
    if set(source_audit) - seen:
        raise ValueError("Audit chất lượng chứa query_id không có trong nguồn")
    return queries, labels, ledger


def split_shards(groups):
    """Chia tải cân bằng, không chia một family và không thay đổi split đánh giá."""
    shards = {"a": [], "b": []}
    seen = set()
    for group in sorted(groups, key=lambda x: (-len(x["query_ids"]), x["family_id"])):
        ids = group["query_ids"]
        if not ids or len(ids) != len(set(ids)) or seen.intersection(ids):
            raise ValueError("Family rỗng hoặc query trùng")
        seen.update(ids)
        target = min(shards, key=lambda name: (len(shards[name]), name))
        shards[target].extend(ids)
    return {key: sorted(value) for key, value in shards.items()}


def build_release(source_dir, original_dataset, index_dir, audit_path, output_dir):
    """Kế thừa corpus/index đã kiểm hash, tạo query/gold/ledger mới bất biến."""
    source_dir, original_dataset, index_dir, output_dir = map(
        Path, (source_dir, original_dataset, index_dir, output_dir)
    )
    if output_dir.exists():
        raise FileExistsError(output_dir)
    if any(
        "baseline" in path.resolve().parts
        for path in (source_dir, original_dataset, index_dir, output_dir)
    ):
        raise ValueError("Chỉ làm việc namespace expand")
    parent = json.loads((original_dataset / "manifest.json").read_bytes())
    source_hashes = {}
    sources = {}
    for name in ("law.json", "question.json"):
        raw = (source_dir / name).read_bytes()
        source_hashes[name] = digest(raw)
        source = parent["sources"][name]
        if source_hashes[name] != source["sha256"]:
            raise ValueError(f"Nguồn khác checksum đã xác minh: {name}")
        sources[name] = source
    index_manifest = json.loads((index_dir / "index_manifest.json").read_bytes())
    if index_manifest["snapshot_id"] != parent["corpus_snapshot_id"]:
        raise ValueError("Index không thuộc corpus nguồn")
    for name in ("articles.jsonl", "units.jsonl", "edges.jsonl"):
        if digest((index_dir / name).read_bytes()) != parent["output_sha256"][name]:
            raise ValueError(f"Corpus index khác nguồn: {name}")
    records = json.loads((source_dir / "question.json").read_bytes())
    audit_raw = Path(audit_path).read_bytes()
    audit = json.loads(audit_raw)
    if audit["source_question_sha256"] != source_hashes["question.json"]:
        raise ValueError("Audit không bind đúng câu hỏi nguồn")
    queries, labels, ledger = select_questions(records, audit["excluded"])
    article_rows = [
        json.loads(line) for line in (index_dir / "articles.jsonl").read_bytes().splitlines()
    ]
    article_keys = {row["article_key"] for row in article_rows}
    if any(not set(label["relevant_articles"]) <= article_keys for label in labels):
        raise ValueError("Gold nguồn không có trong corpus chung")
    by_id = {label["query_id"]: label for label in labels}
    families = _question_components(
        [
            {
                "query_id": row["query_id"],
                "normalized_question": normalized(row["question"]),
                "positive_article_keys": by_id[row["query_id"]]["relevant_articles"],
            }
            for row in queries
        ]
    )
    old_split = json.loads((original_dataset / "split_manifest.json").read_bytes())
    old_roles = {row["query_id"]: row["assignment"] for row in old_split["question_index"]}
    groups = []
    for members in families:
        ids = sorted(row["query_id"] for row in members)
        groups.append(
            {
                "family_id": "native-family:" + digest(canonical(ids))[:20],
                "query_ids": ids,
                "training_excluded_query_ids": ids,
                "previous_assignments": {qid: old_roles[qid] for qid in ids},
                "independent_holdout_certified": False,
            }
        )
    shards = split_shards(groups)
    preferred = ["q-124", "q-129", "q-153", "q-257", "q-262", "q-267", "q-272", "q-275"]
    selected = {row["query_id"] for row in queries}
    sample = [qid for qid in preferred if qid in selected]
    if not sample:
        sample = sorted(selected)[: min(8, len(selected))]
    payloads = {
        "queries.jsonl": b"".join(canonical(row) for row in queries),
        "labels.jsonl": b"".join(canonical(row) for row in labels),
        "source_ledger.jsonl": b"".join(canonical(row) for row in ledger),
        "families.jsonl": b"".join(canonical(row) for row in groups),
        "selection.json": canonical(
            {"sample_query_ids": sample, "shards": shards, "full_query_ids": sorted(selected)}
        ),
        "quality_audit.json": audit_raw,
    }
    manifest = {
        "schema_version": 1,
        "namespace": "expand",
        "artifact_kind": "FAIR_NATIVE_SNAPSHOT_EVALUATION",
        "status": "FROZEN",
        "task_mode": "SNAPSHOT_QA",
        "system_variants": ["B0", "C1-Snapshot"],
        "selection_basis": "SOURCE_SCOPE_AND_PREINFERENCE_QUESTION_QUALITY_NOT_SYSTEM_OUTPUT",
        "query_count": len(queries),
        "family_count": len(groups),
        "source_ledger_counts": dict(Counter(row["disposition"] for row in ledger)),
        "sources": sources,
        "corpus_snapshot_id": parent["corpus_snapshot_id"],
        "index_manifest_sha256": digest((index_dir / "index_manifest.json").read_bytes()),
        "quality_audit_sha256": digest(audit_raw),
        "files_sha256": {name: digest(raw) for name, raw in payloads.items()},
        "source_release_split": "PUBLIC_TRAINING_RELEASE_NOT_OFFICIAL_TEST",
        "independent_holdout_certified": False,
        "normative_temporal_gold": False,
        "legacy_278_results_used_for_selection": False,
        "code_sha256": digest(Path(__file__).read_bytes()),
        "responsible_person": "Trần Phúc Toàn",
    }
    output_dir.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".fair-native-", dir=output_dir.parent) as tmp:
        stage = Path(tmp) / "release"
        stage.mkdir()
        for name, raw in payloads.items():
            (stage / name).write_bytes(raw)
        (stage / "manifest.json").write_bytes(canonical(manifest))
        if output_dir.exists():
            raise FileExistsError(output_dir)
        stage.rename(output_dir)
    return manifest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("source-dir", "original-dataset", "index-dir", "audit-path", "output-dir"):
        parser.add_argument("--" + name, type=Path, required=True)
    args = parser.parse_args()
    manifest = build_release(
        args.source_dir, args.original_dataset, args.index_dir, args.audit_path, args.output_dir
    )
    print(json.dumps(manifest, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
