"""Mở rộng family bằng gold lịch sử, giữ nguyên cohort và mọi nhóm đã khóa."""

from __future__ import annotations

import re
from pathlib import Path

from bs4 import BeautifulSoup

from labor_law_rag.parsing import source_text
from labor_law_rag.parsing.source_text import visible_html_text

from . import cohort, cohort_sources, dataset, source_families
from .cohort_sources import canonical, checked_bytes, digest, strict_json
from .source_families import _checked, _statistics, derive_family_closure, family_inputs


def _history_projection(labels, clauses, project_root):
    """Chiếu target/proof sang đầu vào closure; không tạo nhãn QA thay gold lịch sử."""
    projected, mapped, sources = [], {}, {}
    for key, clause in clauses.items():
        raw, descriptor = checked_bytes(clause["source"], project_root)
        sha = descriptor["sha256"]
        if sha not in sources:
            payload = strict_json(raw)
            html = payload["data"]["documentContent"]["content"]
            text = visible_html_text(html)
            headings = []
            for node in BeautifulSoup(html, "html.parser").find_all(["p", "h1", "h2", "h3"]):
                value = visible_html_text(str(node))
                match = re.match(r"Điều\s+(\d+[a-zđ]?)\.\s+", value, re.IGNORECASE)
                if match:
                    if text.count(value) != 1:
                        raise ValueError("Heading Điều lịch sử không duy nhất")
                    headings.append((match[1].casefold(), text.index(value)))
            sources[sha] = text, headings
        text, headings = sources[sha]
        span = clause["source_span"]
        if (
            not 0 <= span["start"] < span["end"] <= len(text)
            or text[span["start"] : span["end"]] != clause["text"]
        ):
            raise ValueError("Span lịch sử khác văn bản gốc")
        articles = [
            article
            for i, (article, start) in enumerate(headings)
            if start
            <= span["start"]
            < span["end"]
            <= (headings[i + 1][1] if i + 1 < len(headings) else len(text))
        ]
        number = clause["document_number"]
        # Văn bản không số chỉ nối bằng span nguồn, tránh gộp mọi văn bản "Không số".
        article_key = (
            number + "::article:" + articles[0]
            if len(articles) == 1 and number != "KHÔNG SỐ"
            else None
        )
        mapped["history:" + key] = {**clause, "article_key": article_key}
    for label in labels:
        issues = []
        for issue in label["issues"]:
            target, proof = set(), set(issue["scope_coverage_basis"])
            for stage in issue["stages"]:
                target.update(stage["rule_clause_ids"])
                proof.update(stage["start_basis"] + stage["end_basis"])
            for action in issue["actions"]:
                target.update(action["basis"])
                proof.update(action["effective_basis"])
            if not target or not target | proof <= clauses.keys():
                raise ValueError("Lịch sử thiếu target hoặc căn cứ")
            ids = sorted("history:" + key for key in target)
            issues.append(
                {
                    "alternative_evidence_sets": [[{"clause_id": key} for key in ids]],
                    "fact_requirements": [],
                    "temporal_applicability_gold": [
                        {
                            "candidate_clause_id": ids[0],
                            "basis": sorted("history:" + key for key in proof - target),
                        }
                    ],
                }
            )
        projected.append({"query_id": label["query_id"], "issues": issues})
    return projected, mapped


def history_family_inputs(dataset_dir, gold_dir, parent_family_dir, history_dir, project_root):
    """Đọc input đã khóa; chỉ closure toàn inventory mới cần chạy trên Kaggle."""
    args, lineage = family_inputs(dataset_dir, gold_dir)
    source_families.verify_family_audit(parent_family_dir, dataset_dir, gold_dir)
    parent, parent_hash, parent_files = _checked(
        parent_family_dir, "SOURCE_GOLD_FAMILY_AUDIT", ("groups.jsonl", "train_exclusions.jsonl")
    )
    if (
        parent["source_manifest_sha256"] != lineage["source_manifest_sha256"]
        or parent["gold_manifest_sha256"] != lineage["gold_manifest_sha256"]
    ):
        raise ValueError("Family cha khác cohort/gold đã khóa")
    _source, _sha, source_files = _checked(
        dataset_dir, "AUTO_SOURCE_EVIDENCE_COHORT", ("records.jsonl",)
    )
    history, history_hash, history_files = _checked(
        history_dir,
        "PRIMARY_SOURCE_HISTORY_GOLD",
        ("labels.jsonl", "clauses.json", "cohort/queries.jsonl"),
    )
    rows = lambda raw: [strict_json(line) for line in raw.splitlines()]
    records = rows(source_files["records.jsonl"])
    history_labels = rows(history_files["labels.jsonl"])
    queries = rows(history_files["cohort/queries.jsonl"])
    if (
        [r["query_id"] for r in history_labels] != [q["query_id"] for q in queries]
        or len(queries) != history["counts"]["queries"]
        or len({q["query_id"] for q in queries}) != len(queries)
    ):
        raise ValueError("Query lịch sử trùng hoặc khác nhãn")
    projected, clauses = _history_projection(
        history_labels, strict_json(history_files["clauses.json"]), project_root
    )
    if args[3].keys() & clauses.keys():
        raise ValueError("ID clause lịch sử trùng gold cha")
    groups, exclusions, labels, old_clauses, inventory, query_ids = args
    old_groups = rows(parent_files["groups.jsonl"])
    old_exclusions = rows(parent_files["train_exclusions.jsonl"])
    parent_by_id = {rid: g for g in old_groups for rid in g["record_ids"]}
    by_id = {r["query_id"]: r for r in exclusions}
    if (
        len(records) != len(by_id)
        or {r["query_id"] for r in records} != by_id.keys()
        or parent_by_id.keys() != by_id.keys()
        or {r["query_id"] for r in old_exclusions} != by_id.keys()
    ):
        raise ValueError("Inventory/family cha thiếu hoặc trùng record")
    minimal = [
        {
            "record_id": r["query_id"],
            "question": r["question"],
            "article_keys": by_id[r["query_id"]]["article_keys"],
            "context_ids": [
                *by_id[r["query_id"]]["context_ids"],
                "parent-family:" + parent_by_id[r["query_id"]]["family_id"],
            ],
        }
        for r in records
    ]
    records_by_id = {row["query_id"]: row for row in records}
    combined_labels = {row["query_id"]: row for row in labels}
    for query, label in zip(queries, projected, strict=True):
        rid = query["query_id"]
        source_label = next(r for r in history_labels if r["query_id"] == rid)
        if rid in by_id:
            original = records_by_id[rid]
            if query["question"] != original["question"] or source_label["question_source"][
                "source_url"
            ] != original.get("source", {}).get("source_url"):
                raise ValueError("Query lịch sử dùng ID cha nhưng khác câu hỏi hoặc nguồn")
            label["case_checksum"] = by_id[rid]["case_checksum"]
            old = combined_labels.get(rid)
            combined_labels[rid] = (
                {**old, "issues": [*old["issues"], *label["issues"]]} if old is not None else label
            )
            continue
        checksum = digest(canonical(query))
        label["case_checksum"] = checksum
        combined_labels[rid] = label
        context_ids = [source_label["question_source"]["source_url"]]
        exclusions.append(
            {
                "query_id": rid,
                "case_checksum": checksum,
                "article_keys": [],
                "context_ids": context_ids,
                "role": "PROTECTED_SOURCE_EVALUATION",
            }
        )
        minimal.append(
            {
                "record_id": rid,
                "question": query["question"],
                "article_keys": [],
                "context_ids": context_ids,
            }
        )
    # Các article/span chỉ dùng xác minh được bảo vệ sau closure, không làm cạnh family.
    groups, question_edges = cohort._groups(minimal, inventory)
    assignments = {rid: g["family_id"] for g in groups for rid in g["record_ids"]}
    for group in groups:
        previous = {
            parent_by_id[rid]["family_id"]: parent_by_id[rid]
            for rid in group["record_ids"]
            if rid in parent_by_id
        }
        group["exposed"] |= any(g["exposed"] for g in previous.values())
        group["exposure_matches"] += [m for g in previous.values() for m in g["exposure_matches"]]
    for row in exclusions:
        row["family_id"] = assignments[row["query_id"]]
    lineage.update(
        {
            "parent_family_manifest_sha256": parent_hash,
            "history_manifest_sha256": history_hash,
            "history_input_sha256": {name: digest(raw) for name, raw in history_files.items()},
            "source_records_sha256": digest(source_files["records.jsonl"]),
        }
    )
    return (
        (
            groups,
            exclusions,
            list(combined_labels.values()),
            {**old_clauses, **clauses},
            inventory,
            list(dict.fromkeys([*query_ids, *(q["query_id"] for q in queries)])),
        ),
        lineage,
        question_edges,
        old_exclusions,
    )


def _derive(args, question_edges, previous_exclusions):
    outputs = derive_family_closure(*args)
    previous = {row["query_id"]: row for row in previous_exclusions}
    for row in outputs["train_exclusions.jsonl"]:
        old = previous.get(row["query_id"], {})
        for key in ("article_keys", "context_ids"):
            row[key] = sorted(set(row[key]) | set(old.get(key, [])))
    outputs["question_edges.jsonl"] = [
        e for e in question_edges if not str(e.get("key", "")).startswith("parent-family:")
    ]
    return outputs


def _code_hashes():
    return {
        Path(path).name: digest(Path(path).read_bytes())
        for m in (cohort, cohort_sources, dataset, source_families, source_text)
        if (path := m.__file__) is not None
    }


def build_history_family_audit(
    dataset_dir, gold_dir, parent_family_dir, history_dir, project_root, output_dir
):
    """Tạo overlay family, không thay input/split benchmark đã đóng băng."""
    args, lineage, edges, previous = history_family_inputs(
        dataset_dir, gold_dir, parent_family_dir, history_dir, project_root
    )
    outputs = _derive(args, edges, previous)
    output = Path(output_dir)
    if output.is_symlink() or "baseline" in output.resolve().parts:
        raise ValueError("Output family phải thuộc expand")
    output.mkdir(parents=True, exist_ok=False)
    files = {}
    for name, rows in outputs.items():
        raw = b"".join(canonical(row) for row in rows)
        (output / name).write_bytes(raw)
        files[name] = digest(raw)
    manifest = {
        "schema_version": 1,
        "namespace": "expand",
        "artifact_kind": "HISTORY_FAMILY_EXTENSION_AUDIT",
        "status": "HISTORY_FAMILY_CLOSURE_AUDITED",
        **lineage,
        **_statistics(args, outputs),
        "files_sha256": files,
        "code_sha256": digest(Path(__file__).read_bytes()),
        "dependency_sha256": _code_hashes(),
        "family_independence": "NOT_CERTIFIED",
        "assignment_scope": "OVERLAY_FOR_NEW_PRECOMMITTED_RUNS",
        "benchmark_executed": False,
        "comprehensive_evaluation_ready": False,
        "manual_review_required": False,
        "responsible_person": "Trần Phúc Toàn",
    }
    (output / "manifest.json").write_bytes(canonical(manifest))
    return manifest


def verify_history_family_audit(
    output_dir, dataset_dir, gold_dir, parent_family_dir, history_dir, project_root
):
    """Tái tạo cả exposure/target closure, không chỉ kiểm checksum output."""
    args, lineage, edges, previous = history_family_inputs(
        dataset_dir, gold_dir, parent_family_dir, history_dir, project_root
    )
    expected = _derive(args, edges, previous)
    manifest, _hash, payloads = _checked(
        output_dir, "HISTORY_FAMILY_EXTENSION_AUDIT", tuple(expected)
    )
    if (
        any(manifest.get(key) != value for key, value in lineage.items())
        or manifest.get("code_sha256") != digest(Path(__file__).read_bytes())
        or manifest.get("dependency_sha256") != _code_hashes()
        or manifest.get("family_independence") != "NOT_CERTIFIED"
        or manifest.get("comprehensive_evaluation_ready") is not False
        or any(manifest.get(k) != v for k, v in _statistics(args, expected).items())
        or any(
            payloads[name] != b"".join(canonical(r) for r in rows)
            for name, rows in expected.items()
        )
    ):
        raise ValueError("Overlay lịch sử khác lineage hoặc closure tái tạo")
    return {"valid": True, "records": len(args[1]), "queries": len(args[-1])}
