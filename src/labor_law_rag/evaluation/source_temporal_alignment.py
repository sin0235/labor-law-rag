"""Nối temporal candidate gold với fragment nguồn trong index expand."""

from __future__ import annotations

import hashlib
import os
import re
from pathlib import Path, PurePosixPath

from labor_law_rag.retrieval.exact_reference import _load_exact_reference_index

from .cohort_sources import canonical, digest, strict_json
from .source_binding import _safe
from .source_gold import verify_source_gold
from .source_history_binding import _align_rows, _candidate, _source_text

_SHA256 = re.compile(r"^[0-9a-f]{64}$")
_INDEX_INPUT_NAMES = {"catalog.json", "logical_retrieval_units.jsonl", "run.json"}
_SYSTEM_PATHS = {
    "B0": "b0_articles",
    "C1": "logical_units",
}


def _project_path(path, root: Path, kind: str) -> Path:
    raw = Path(path)
    candidate = raw if raw.is_absolute() else root / raw
    candidate = Path(os.path.abspath(candidate))
    _safe(candidate)
    try:
        relative = candidate.relative_to(root)
    except ValueError as error:
        raise ValueError("Input nằm ngoài project_root") from error
    current = root
    for part in relative.parts:
        current = current / part
        if current.is_symlink():
            raise ValueError("Không nhận input đi qua symlink")
    try:
        resolved = candidate.resolve(strict=True)
        resolved.relative_to(root)
    except (OSError, ValueError) as error:
        raise ValueError("Input không tồn tại hoặc nằm ngoài project_root") from error
    if kind == "file" and not resolved.is_file():
        raise ValueError("Input phải là file thường")
    if kind == "dir" and not resolved.is_dir():
        raise ValueError("Input phải là thư mục")
    return resolved


def _file_hash(path: Path) -> str:
    checksum = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            checksum.update(block)
    return checksum.hexdigest()


def _jsonl(path: Path):
    with path.open("rb") as stream:
        for line in stream:
            if line.strip():
                yield strict_json(line)


def _relative(path: Path, root: Path) -> str:
    return path.relative_to(root).as_posix()


def _corpus_file(corpus: dict, corpus_path: Path, relative: str, root: Path):
    rel = PurePosixPath(relative)
    if rel.is_absolute() or "\\" in relative or any(part in {"", ".", ".."} for part in rel.parts):
        raise ValueError("Corpus file path phải là đường dẫn tương đối an toàn")
    files = corpus.get("files")
    entry = files.get(relative) if isinstance(files, dict) else None
    expected = entry.get("sha256") if isinstance(entry, dict) else None
    if not isinstance(expected, str) or not _SHA256.fullmatch(expected):
        raise ValueError(f"Corpus manifest thiếu SHA-256: {relative}")
    path = _project_path(corpus_path.parent / relative, root, "file")
    actual = _file_hash(path)
    if actual != expected:
        raise ValueError(f"Corpus input sai checksum: {relative}")
    return path, actual


def _validate_source_paths(assertions_path: Path, gold_manifest: dict, root: Path) -> None:
    expected = gold_manifest.get("files_sha256", {}).get("assertions.json")
    raw = assertions_path.read_bytes()
    if not isinstance(expected, str) or digest(raw) != expected:
        raise ValueError("Gold assertions sai checksum")
    assertions = strict_json(raw)
    sources = assertions.get("sources") if isinstance(assertions, dict) else None
    if not isinstance(sources, dict) or not sources:
        raise ValueError("Gold assertions thiếu source descriptors")
    for source in sources.values():
        if not isinstance(source, dict) or not isinstance(source.get("path"), str):
            raise TypeError("Source descriptor thiếu path")
        _project_path(source["path"], root, "file")


def _load_index(
    system: str, directory: Path, corpus: dict, corpus_path: Path, cutoff: str, root: Path
):
    metadata_dir = _project_path(directory, root, "dir")
    index_path = _project_path(metadata_dir / "index_manifest.json", root, "file")
    metadata_path = _project_path(metadata_dir / "metadata.jsonl", root, "file")
    _project_path(metadata_dir / "exact_reference_lookup.json", root, "file")
    index_raw = index_path.read_bytes()
    manifest = strict_json(index_raw)
    if (
        manifest.get("namespace") != "expand"
        or manifest.get("status") != "SUCCEEDED"
        or manifest.get("index_type") != "METADATA_EXACT"
        or manifest.get("snapshot_cutoff") != cutoff
    ):
        raise ValueError(f"{system} metadata index sai namespace hoặc cutoff")

    units_relative = f"{_SYSTEM_PATHS[system]}/logical_retrieval_units.jsonl"
    run_relative = f"{_SYSTEM_PATHS[system]}/run.json"
    corpus_relatives = {
        "catalog.json": "catalog/expanded.json",
        "logical_retrieval_units.jsonl": units_relative,
        "run.json": run_relative,
    }
    inputs = manifest.get("inputs")
    if not isinstance(inputs, dict) or set(inputs) != _INDEX_INPUT_NAMES:
        raise ValueError(f"{system} index inputs sai schema")
    resolved_inputs, corpus_input_hashes = {}, {}
    for name, relative in corpus_relatives.items():
        actual_path, corpus_sha256 = _corpus_file(corpus, corpus_path, relative, root)
        ref = inputs.get(name)
        if (
            not isinstance(ref, dict)
            or ref.get("sha256") != corpus_sha256
            or not isinstance(ref.get("path"), str)
        ):
            raise ValueError(f"{system} index không khớp corpus input: {relative}")
        resolved_inputs[name] = actual_path
        corpus_input_hashes[name] = {"path": relative, "sha256": corpus_sha256}

    catalog = strict_json(resolved_inputs["catalog.json"].read_bytes())
    run = strict_json(resolved_inputs["run.json"].read_bytes())
    units_path = resolved_inputs["logical_retrieval_units.jsonl"]
    units_sha256 = corpus_input_hashes["logical_retrieval_units.jsonl"]["sha256"]
    if (
        catalog.get("snapshot_cutoff") != cutoff
        or run.get("status") != "SUCCEEDED"
        or run.get("snapshot_cutoff") != cutoff
        or run.get("catalog_sha256") != corpus_input_hashes["catalog.json"]["sha256"]
        or run.get("output_sha256", {}).get("logical_retrieval_units.jsonl") != units_sha256
    ):
        raise ValueError(f"{system} catalog/run/unit lineage khác cutoff hoặc checksum")

    # Hash file corpus vừa kiểm phải đồng nhất với hash input trong index.
    rows, _lookup = _load_exact_reference_index(metadata_dir, "expand")
    strict_rows = list(_jsonl(metadata_path))
    if rows != strict_rows:
        raise ValueError(f"{system} metadata JSONL sai input shape")

    units, summaries = [], {}
    for unit in _jsonl(units_path):
        unit_id = unit.get("unit_id") if isinstance(unit, dict) else None
        if not isinstance(unit_id, str) or not unit_id or unit_id in summaries:
            raise ValueError(f"{system} logical unit thiếu hoặc trùng unit_id")
        if (
            unit.get("snapshot_cutoff") != cutoff
            or not isinstance(unit.get("source_entity_id"), str)
            or not isinstance(unit.get("content_hash"), str)
            or not isinstance(unit.get("provenance"), dict)
        ):
            raise ValueError(f"{system} logical unit sai schema hoặc cutoff")
        summaries[unit_id] = (
            unit.get("content_hash"),
            unit.get("source_entity_id"),
            digest(canonical(unit.get("provenance"))),
        )
        units.append(unit)
    for row_id, row in enumerate(rows):
        summary = summaries.get(row.get("unit_id"))
        if (
            row.get("row_id") != row_id
            or summary is None
            or row.get("content_hash") != summary[0]
            or row.get("source_entity_id") != summary[1]
            or digest(canonical(row.get("provenance"))) != summary[2]
        ):
            raise ValueError(f"{system} metadata/unit lineage không khớp")
    if len(rows) != len(summaries):
        raise ValueError(f"{system} metadata/unit count không khớp")
    return units, {
        "metadata_dir": _relative(metadata_dir, root),
        "index_manifest_sha256": digest(index_raw),
        "metadata_sha256": _file_hash(metadata_path),
        "logical_retrieval_units_sha256": units_sha256,
        "corpus_inputs": corpus_input_hashes,
    }


def build_temporal_alignment(
    gold_dir, dataset_dir, corpus_manifest, index_dirs, project_root
) -> dict:
    """Tạo source-fragment candidates từ temporal gold, không kết luận eligibility."""
    root_input = Path(project_root)
    if root_input.is_symlink():
        raise ValueError("project_root không được là symlink")
    root = root_input.resolve(strict=True)
    if not root.is_dir():
        raise ValueError("project_root phải là thư mục")
    _safe(root)
    gold = _project_path(gold_dir, root, "dir")
    dataset = _project_path(dataset_dir, root, "dir")
    corpus_path = _project_path(corpus_manifest, root, "file")
    dataset_manifest_path = _project_path(dataset / "manifest.json", root, "file")
    gold_manifest_path = _project_path(gold / "manifest.json", root, "file")
    clauses_path = _project_path(gold / "clauses.json", root, "file")
    labels_path = _project_path(gold / "labels.jsonl", root, "file")
    assertions_path = _project_path(gold / "assertions.json", root, "file")

    dataset_raw = dataset_manifest_path.read_bytes()
    dataset_manifest = strict_json(dataset_raw)
    gold_raw = gold_manifest_path.read_bytes()
    gold_manifest = strict_json(gold_raw)
    if (
        dataset_manifest.get("namespace") != "expand"
        or dataset_manifest.get("artifact_kind") != "AUTO_SOURCE_EVIDENCE_COHORT"
        or dataset_manifest.get("setting") != "TLCN_CORPUS_SOURCE_REFERENCE_STUDY"
        or gold_manifest.get("namespace") != "expand"
        or gold_manifest.get("artifact_kind") != "SOURCE_GROUNDED_GOLD_SUPPLEMENT"
        or gold_manifest.get("schema_version") != 2
        or gold_manifest.get("source_manifest_sha256") != digest(dataset_raw)
    ):
        raise ValueError("Gold không thuộc cohort nguồn expand đã khóa")
    if set(gold_manifest.get("files_sha256", {})) != {
        "assertions.json",
        "clauses.json",
        "labels.jsonl",
        "train_exclusions.jsonl",
    }:
        raise ValueError("Gold manifest sai danh sách payload")
    _project_path(gold / "train_exclusions.jsonl", root, "file")
    _validate_source_paths(assertions_path, gold_manifest, root)
    for name in ("labels.jsonl", "queries.jsonl"):
        _project_path(dataset / name, root, "file")
    verification = verify_source_gold(gold, dataset, root)
    if not isinstance(verification, dict) or verification.get("valid") is not True:
        raise ValueError("Source gold chưa được xác minh")

    corpus_raw = corpus_path.read_bytes()
    corpus = strict_json(corpus_raw)
    cutoff = corpus.get("snapshot_cutoff")
    if (
        corpus.get("namespace") != "expand"
        or not isinstance(cutoff, str)
        or not cutoff.strip()
        or not isinstance(index_dirs, dict)
        or set(index_dirs) != {"B0", "C1"}
    ):
        raise ValueError("Cần corpus expand và metadata index B0/C1")

    clauses = strict_json(clauses_path.read_bytes())
    labels = list(_jsonl(labels_path))
    if not isinstance(clauses, dict) or not isinstance(labels, list):
        raise TypeError("Gold clauses/labels sai schema")
    selected_ids, temporal_assertions = set(), 0
    for label in labels:
        issues = label.get("issues") if isinstance(label, dict) else None
        if not isinstance(issues, list):
            raise TypeError("Gold label thiếu issues")
        for issue in issues:
            checks = issue.get("temporal_applicability_gold") if isinstance(issue, dict) else None
            if not isinstance(checks, list):
                raise TypeError("Gold issue thiếu temporal_applicability_gold")
            for check in checks:
                clause_id = check.get("candidate_clause_id") if isinstance(check, dict) else None
                if not isinstance(clause_id, str) or clause_id not in clauses:
                    raise ValueError("Temporal gold candidate không có clause nguồn")
                selected_ids.add(clause_id)
                temporal_assertions += 1

    selected_clauses, source_texts, source_meta, fragments = {}, {}, {}, {}
    for clause_id in sorted(selected_ids):
        clause = clauses[clause_id]
        if not isinstance(clause, dict) or not isinstance(clause.get("source"), dict):
            raise TypeError("Gold clause thiếu source descriptor")
        _project_path(clause["source"].get("path", ""), root, "file")
        text, source = _source_text(clause, root)
        selected_clauses[clause_id] = clause
        source_texts[clause_id] = text
        source_meta[clause_id] = source
        fragments[clause_id] = {
            "text": text,
            "source_span": clause["source_span"],
            "source_span_sha256": digest(text.encode("utf-8")),
            "source": source,
        }

    rows_by_system, index_inputs = {}, {}
    for system in ("B0", "C1"):
        units, index_inputs[system] = _load_index(
            system, index_dirs[system], corpus, corpus_path, cutoff, root
        )
        rows_by_system[system] = [
            unit
            for unit in units
            if unit.get("unit_type") == "PROVISION_VERSION"
            and isinstance(unit.get("source_entity_id"), str)
            and isinstance(unit.get("content_hash"), str)
            and any(
                _candidate(system, unit, source_texts[key], source_meta[key])
                for key in selected_clauses
            )
        ]
    bindings = _align_rows(selected_clauses, rows_by_system, source_texts, source_meta)
    counts: dict[str, object] = {
        "clauses": len(selected_ids),
        "gold_temporal_assertions": temporal_assertions,
        "selected_candidate_clauses": len(selected_ids),
        "source_artifacts": len(
            {
                (
                    item["source"].get("artifact_id"),
                    item["source"]["path"],
                    item["source"]["sha256"],
                )
                for item in fragments.values()
            }
        ),
    }
    for system in ("B0", "C1"):
        counts[system] = {
            status: sum(row["status"] == status for row in bindings[system].values())
            for status in ("SINGLE", "AMBIGUOUS", "UNRESOLVED")
        }

    corpus_inputs = {}
    for system, index_input in index_inputs.items():
        for name, item in index_input["corpus_inputs"].items():
            corpus_inputs[item["path"]] = item["sha256"]
    package = Path(__file__).resolve().parents[1]
    dependencies = (
        "evaluation/source_history_binding.py",
        "evaluation/source_binding.py",
        "evaluation/source_gold.py",
        "evaluation/cohort_sources.py",
        "retrieval/exact_reference.py",
        "indexing/metadata.py",
        "parsing/source_text.py",
    )
    return {
        "schema_version": 1,
        "namespace": "expand",
        "artifact_kind": "SOURCE_TEMPORAL_VERSION_ALIGNMENT",
        "responsible_person": "Trần Phúc Toàn",
        "scope": "SOURCE_FRAGMENT_VERSION_CANDIDATES_NOT_ELIGIBILITY",
        "snapshot_cutoff": cutoff,
        "gold_dir": _relative(gold, root),
        "gold_manifest_sha256": digest(gold_raw),
        "gold_files_sha256": gold_manifest["files_sha256"],
        "source_cohort_dir": _relative(dataset, root),
        "source_cohort_manifest_sha256": digest(dataset_raw),
        "corpus_manifest_path": _relative(corpus_path, root),
        "corpus_manifest_sha256": digest(corpus_raw),
        "corpus_input_sha256": corpus_inputs,
        "index_inputs": index_inputs,
        "source_fragments": fragments,
        "clause_bindings": bindings,
        "counts": counts,
        "producer_code_sha256": digest(Path(__file__).read_bytes()),
        "dependency_code_sha256": {
            name: digest((package / name).read_bytes()) for name in dependencies
        },
    }
