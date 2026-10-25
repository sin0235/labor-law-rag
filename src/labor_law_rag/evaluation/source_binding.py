"""Đối chiếu locator Điều nguồn với hai view của cùng corpus, chưa tạo gold version."""

from __future__ import annotations

import argparse
import json
from collections import defaultdict
from pathlib import Path

from labor_law_rag.indexing.metadata import normalize_reference_key
from labor_law_rag.retrieval.exact_reference import _load_exact_reference_index

from .cohort_sources import canonical, digest, strict_json


def _safe(path):
    path = Path(path)
    if "baseline" in path.resolve().parts or path.is_symlink():
        raise ValueError("Chỉ đọc artifact expand, không nhận symlink/baseline")
    return path


def _reference_key(number, article):
    return normalize_reference_key(number) + "::article:" + str(article).strip().casefold()


def _lookup(rows):
    result = defaultdict(list)
    for row in rows:
        if row.get("unit_type") != "PROVISION_VERSION":
            continue
        path = row.get("structure", {}).get("path", [])
        # Điều trong biểu mẫu/phụ lục có namespace riêng, không phải Điều của văn bản.
        if any(isinstance(part, str) and part.startswith("APPENDIX:") for part in path):
            continue
        number = row.get("document", {}).get("number")
        articles = [
            v.split(":", 1)[1]
            for v in path
            if isinstance(v, str) and v.startswith("ARTICLE:")
        ]
        if not number or len(articles) != 1:
            continue
        result[_reference_key(number, articles[0])].append(
            {
                "unit_id": row["unit_id"],
                "source_entity_id": row["source_entity_id"],
                "verification_status": row.get("verification_status"),
                "normative_retrieval_eligible": row.get("normative_retrieval_eligible"),
            }
        )
    return result


def audit_source_binding(
    dataset_dir: Path, corpus_manifest: Path, index_dirs: dict[str, Path], output_path: Path
) -> dict:
    """Kiểm hash nguồn/index rồi giữ cả căn cứ không có locator trong từng view."""
    dataset = _safe(dataset_dir)
    source = strict_json(_safe(dataset / "manifest.json").read_bytes())
    if (
        source.get("namespace") != "expand"
        or source.get("artifact_kind") != "AUTO_SOURCE_EVIDENCE_COHORT"
    ):
        raise ValueError("Cohort nguồn sai namespace/kind")
    payloads = {}
    for name in ("labels.jsonl", "queries.jsonl"):
        raw = _safe(dataset / name).read_bytes()
        if digest(raw) != source["files_sha256"][name]:
            raise ValueError("Payload nguồn sai checksum")
        payloads[name] = [strict_json(line) for line in raw.splitlines() if line.strip()]
    labels, queries = payloads["labels.jsonl"], payloads["queries.jsonl"]
    if len({r["query_id"] for r in labels}) != len(labels) or [r["query_id"] for r in labels] != [
        r["query_id"] for r in queries
    ]:
        raise ValueError("ID query/label không khớp hoặc trùng")
    corpus_path = _safe(corpus_manifest)
    corpus = strict_json(corpus_path.read_bytes())
    if corpus.get("namespace") != "expand" or set(index_dirs) != {"B0", "C1"}:
        raise ValueError("Cần corpus expand và đúng hai view B0/C1")
    views, inputs = {}, {}
    for system, directory in index_dirs.items():
        directory = _safe(directory)
        manifest = strict_json(_safe(directory / "index_manifest.json").read_bytes())
        if (
            manifest.get("namespace") != "expand"
            or manifest["snapshot_cutoff"] != corpus["snapshot_cutoff"]
        ):
            raise ValueError("Index khác namespace/cutoff của corpus")
        prefix = "b0_articles" if system == "B0" else "logical_units"
        for name, relative in {
            "catalog.json": "catalog/expanded.json",
            "logical_retrieval_units.jsonl": prefix + "/logical_retrieval_units.jsonl",
            "run.json": prefix + "/run.json",
        }.items():
            expected = corpus["files"][relative]["sha256"]
            if (
                manifest["inputs"][name]["sha256"] != expected
                or digest(_safe(corpus_path.parent / relative).read_bytes()) != expected
            ):
                raise ValueError(f"{system} không thuộc corpus chung: {relative}")
        rows, _unused_lookup = _load_exact_reference_index(directory, "expand")
        views[system] = _lookup(rows)
        inputs[system] = {
            "metadata_dir": str(directory),
            "index_manifest_sha256": digest((directory / "index_manifest.json").read_bytes()),
            "metadata_sha256": manifest["output_sha256"]["metadata.jsonl"],
        }
    per_query, unique, pair_hits = [], {}, {"B0": 0, "C1": 0}
    for label in labels:
        references = []
        for reference in label["source_article_keys"]:
            number, article = reference.split("::article:", 1)
            key = _reference_key(number, article)
            bound = {system: views[system].get(key, []) for system in ("B0", "C1")}
            entry = {
                "source_article_key": reference,
                "normalized_key": key,
                "candidate_units": bound,
                "version_equivalence": "NOT_ESTABLISHED",
                "applicability": "NOT_EVALUATED",
            }
            references.append(entry)
            unique[key] = entry
            for system in pair_hits:
                pair_hits[system] += bool(bound[system])
        per_query.append({"query_id": label["query_id"], "references": references})
    pairs = sum(len(r["references"]) for r in per_query)
    result = {
        "schema_version": 1,
        "namespace": "expand",
        "status": "LOCATOR_BINDING_AUDITED",
        "mapping_semantics": "DOCUMENT_ARTICLE_LOCATOR_ONLY_NOT_VERSION_OR_APPLICABILITY_GOLD",
        "source_manifest_sha256": digest((dataset / "manifest.json").read_bytes()),
        "corpus_manifest_sha256": digest(corpus_path.read_bytes()),
        "snapshot_cutoff": corpus["snapshot_cutoff"],
        "index_inputs": inputs,
        "code_sha256": digest(Path(__file__).read_bytes()),
        "counts": {
            "queries": len(labels),
            "reference_queries": sum(bool(r["references"]) for r in per_query),
            "reference_pairs": pairs,
            "unique_reference_keys": len(unique),
        },
        "inventory_coverage": {
            system: {
                "present_pairs": pair_hits[system],
                "total_pairs": pairs,
                "present_unique_keys": sum(
                    bool(r["candidate_units"][system]) for r in unique.values()
                ),
                "total_unique_keys": len(unique),
            }
            for system in ("B0", "C1")
        },
        "per_query": per_query,
        "not_a_retrieval_score": True,
        "normative_gold_certified": False,
        "benchmark_executed": False,
        "responsible_person": "Trần Phúc Toàn",
    }
    path = _safe(output_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("xb") as stream:
        stream.write(canonical(result))
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", type=Path, required=True)
    parser.add_argument("--corpus-manifest", type=Path, required=True)
    parser.add_argument("--b0-metadata", type=Path, required=True)
    parser.add_argument("--c1-metadata", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    result = audit_source_binding(
        args.dataset,
        args.corpus_manifest,
        {"B0": args.b0_metadata, "C1": args.c1_metadata},
        args.output,
    )
    print(
        json.dumps(
            {k: v for k, v in result.items() if k not in {"per_query", "index_inputs"}},
            ensure_ascii=False,
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
