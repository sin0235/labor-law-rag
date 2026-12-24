"""Khóa đầu vào, đối soát coverage và chạy harness so sánh B0–C1."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path

from labor_law_rag.retrieval.query_compiler import compile_query
from labor_law_rag.temporal.eligibility import query_plan_sha256

from .records import atomic_write, json_bytes, jsonl_bytes
from .retrieval_metrics import evaluate_ranked_retrieval

_SNAPSHOT = "2026-09-04"
_B0_DENSE_NAME = "BAAI/bge-m3"
_B0_DENSE_REVISION = "5617a9f61b028005a4858fdac845db406aefb181"
_RERANKER_NAME = "BAAI/bge-reranker-v2-m3"
_RERANKER_REVISION = "953dc6f6f85a1b2dbfca4c34a2796e7dde08d41e"
_CONTEXT_TOKENIZER = "Qwen/Qwen3-8B-AWQ"
_CONTEXT_TOKENIZER_REVISION = "4da05a8edb55c6046cce958586c33b61da07bb79"
_C1_GRAPH_ROLE = "CONTENT_QUERY_SCOPED"
_QUERY_FIELDS = {
    "query_id",
    "question",
    "legal_as_of",
    "legal_interval",
    "case_facts",
    "query_plan_sha256",
    "query_plan_source",
}
_FORBIDDEN_QUERY_FIELDS = {
    "expected",
    "expected_roles",
    "gold",
    "gold_evidence",
    "relevant_entities",
    "relevant_articles",
    "correct_versions",
    "complete_article_sets",
    "article_grades",
    "evidence_paths",
    "expected_paths",
    "answer_key",
}
_SHA256_RE = re.compile(r"^[a-f0-9]{64}$")


class ComparisonError(ValueError):
    """Lỗi binding hoặc contract trong harness so sánh."""

    def __init__(self, reason_code: str, detail: str):
        self.reason_code = reason_code
        super().__init__(f"{reason_code}: {detail}")


def _file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _canonical_json_sha256(value: object) -> str:
    encoded = json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _read_json(path: Path, label: str) -> dict:
    try:
        value = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise ComparisonError("INVALID_JSON", f"{label}: {error}") from error
    if not isinstance(value, dict):
        raise ComparisonError("INVALID_JSON_OBJECT", label)
    return value


def _read_jsonl(path: Path, label: str) -> list[dict]:
    rows = []
    try:
        with Path(path).open(encoding="utf-8") as stream:
            for number, line in enumerate(stream, 1):
                if not line.strip():
                    continue
                try:
                    row = json.loads(line)
                except json.JSONDecodeError as error:
                    raise ComparisonError("INVALID_JSONL", f"{label}:{number}: {error}") from error
                if not isinstance(row, dict):
                    raise ComparisonError("INVALID_JSONL_ROW", f"{label}:{number}")
                rows.append(row)
    except OSError as error:
        raise ComparisonError("MISSING_INPUT", f"{label}: {error}") from error
    return rows


def _required_sha(value: object, label: str) -> str:
    if not isinstance(value, str) or not _SHA256_RE.fullmatch(value):
        raise ComparisonError("INVALID_SHA256", label)
    return value


def _verify_outputs(base: Path, outputs: object, label: str) -> None:
    if not isinstance(outputs, dict) or not outputs:
        raise ComparisonError("MISSING_OUTPUT_HASHES", label)
    for relative, expected in outputs.items():
        if not isinstance(relative, str) or Path(relative).is_absolute():
            raise ComparisonError("INVALID_OUTPUT_PATH", f"{label}:{relative}")
        expected_hash = _required_sha(expected, f"{label}:{relative}")
        path = base / relative
        if not path.is_file() or _file_sha256(path) != expected_hash:
            raise ComparisonError("OUTPUT_HASH_MISMATCH", f"{label}:{relative}")


def _unit_source_ids(
    path: Path, *, required_type: str, allow_repeated_source_id: bool = False
) -> tuple[set[str], int]:
    values = set()
    row_count = 0
    for number, row in enumerate(_read_jsonl(path, path.name), 1):
        if row.get("unit_type") != required_type:
            continue
        row_count += 1
        entity_id = row.get("source_entity_id")
        if (
            not isinstance(entity_id, str)
            or not entity_id
            or (entity_id in values and not allow_repeated_source_id)
        ):
            raise ComparisonError("INVALID_OR_DUPLICATE_UNIT_ID", f"{path.name}:{number}")
        values.add(entity_id)
    return values, row_count


def _document_aliases_from_metadata(path: Path) -> dict[str, list[str]]:
    aliases: dict[str, set[str]] = {}
    for number, row in enumerate(_read_jsonl(path, path.name), 1):
        if row.get("unit_type") != "PROVISION_VERSION":
            continue
        document = row.get("document")
        if not isinstance(document, dict):
            continue
        document_number, title = document.get("number"), document.get("title")
        if document_number and title:
            if not isinstance(document_number, str) or not isinstance(title, str):
                raise ComparisonError("INVALID_DOCUMENT_ALIAS_SOURCE", f"{path.name}:{number}")
            aliases.setdefault(document_number, set()).add(title)
    return {number: sorted(titles) for number, titles in sorted(aliases.items())}


def _merge_document_aliases(*maps: Mapping[str, Sequence[str]]) -> dict[str, list[str]]:
    merged: dict[str, set[str]] = {}
    for aliases in maps:
        for number, titles in aliases.items():
            merged.setdefault(number, set()).update(titles)
    return {number: sorted(titles) for number, titles in sorted(merged.items())}


def _document_aliases_sha256(aliases: dict[str, list[str]]) -> str:
    try:
        from labor_law_rag.retrieval.query_compiler import document_aliases_sha256
    except ImportError as error:
        raise ComparisonError("DOCUMENT_ALIAS_HASH_HELPER_MISSING", str(error)) from error
    return document_aliases_sha256(aliases)


def _validate_shared_alias_binding(binding: dict, *, check_source: bool = True) -> dict:
    aliases = binding.get("shared_document_aliases")
    compiler = binding.get("query_compiler")
    if (
        not isinstance(aliases, dict)
        or not isinstance(aliases.get("map"), dict)
        or not isinstance(compiler, dict)
        or aliases.get("sha256") != compiler.get("document_aliases_sha256")
        or _document_aliases_sha256(aliases["map"]) != aliases.get("sha256")
    ):
        raise ComparisonError("SHARED_DOCUMENT_ALIASES_BINDING_MISMATCH", "binding receipt")
    source_path = compiler.get("source_path")
    source_hash = compiler.get("source_sha256")
    if check_source and (
        not isinstance(source_path, str)
        or not Path(source_path).is_file()
        or _file_sha256(Path(source_path)) != source_hash
    ):
        raise ComparisonError("QUERY_COMPILER_SOURCE_HASH_MISMATCH", str(source_path))
    return aliases["map"]


def _validate_frozen_binding_consistency(manifest: dict, binding: dict) -> dict:
    if manifest.get("common_source_binding") != binding.get("common_source_binding"):
        raise ComparisonError("FROZEN_COMMON_SOURCE_BINDING_MISMATCH", "frozen manifest")
    if manifest.get("systems") != {"b0": binding.get("b0"), "c1": binding.get("c1")}:
        raise ComparisonError("FROZEN_SYSTEM_BINDING_MISMATCH", "frozen manifest")
    if manifest.get("shared_document_aliases") != binding.get("shared_document_aliases"):
        raise ComparisonError("FROZEN_ALIAS_BINDING_MISMATCH", "frozen manifest")
    if manifest.get("query_compiler") != binding.get("query_compiler"):
        raise ComparisonError("FROZEN_QUERY_COMPILER_BINDING_MISMATCH", "frozen manifest")
    if manifest.get("c1_graph_binding") != binding.get("c1_graph_binding"):
        raise ComparisonError("FROZEN_C1_GRAPH_BINDING_MISMATCH", "frozen manifest")
    graph = binding.get("c1_graph_binding")
    if not isinstance(graph, dict):
        raise ComparisonError("C1_GRAPH_BINDING_MISSING", "binding receipt")
    graph_config = graph.get("config")
    if (
        not isinstance(graph_config, dict)
        or not isinstance(graph_config.get("path"), str)
        or not Path(graph_config["path"]).is_file()
        or _file_sha256(Path(graph_config["path"])) != graph_config.get("file_sha256")
        or _canonical_json_sha256(graph_config.get("values")) != graph_config.get("sha256")
    ):
        raise ComparisonError("C1_GRAPH_CONFIG_HASH_MISMATCH", "frozen binding")
    graph_dir = graph.get("graph_dir")
    if not isinstance(graph_dir, str):
        raise ComparisonError("C1_GRAPH_BINDING_MISSING", "graph_dir")
    project_root = next(
        (
            parent
            for parent in (Path(graph_dir), *Path(graph_dir).parents)
            if (parent / "pyproject.toml").is_file()
        ),
        None,
    )
    if project_root is None:
        raise ComparisonError("C1_GRAPH_PROJECT_ROOT_MISSING", graph_dir)
    current_graph = _verify_c1_graph(
        Path(graph_dir),
        project_root=project_root,
        config_path=Path(graph_config["path"]),
        logical_units_sha256=binding["common_source_binding"]["logical_units_sha256"],
    )
    if current_graph != graph:
        raise ComparisonError("C1_GRAPH_BINDING_STALE", graph_dir)
    frozen_models = manifest.get("model_and_budget_binding")
    expected_models = {
        **binding.get("models_and_budgets", {}),
        "context_token_budget": manifest.get("context_token_budget"),
        "context_token_budget_status": "FROZEN",
    }
    if frozen_models != expected_models:
        raise ComparisonError("FROZEN_MODEL_OR_BUDGET_BINDING_MISMATCH", "frozen manifest")
    if (
        type(manifest.get("context_token_budget")) is not int
        or manifest["context_token_budget"] <= 0
    ):
        raise ComparisonError("INVALID_CONTEXT_BUDGET", "frozen manifest")
    return _validate_shared_alias_binding(binding)


def _produce_applicability_rules_digest(rules: dict, binding: dict) -> str:
    """Kiểm tra rules theo producer đang dùng và trả digest policy chuẩn."""
    from labor_law_rag.temporal.applicability import produce_applicability

    units_binding = binding.get("c1", {}).get("logical_units")
    if not isinstance(units_binding, dict) or not isinstance(units_binding.get("path"), str):
        raise ComparisonError("C1_LOGICAL_UNITS_BINDING_MISSING", "applicability rules")
    units_path = Path(units_binding["path"]).resolve()
    if not units_path.is_file() or _file_sha256(units_path) != units_binding.get("sha256"):
        raise ComparisonError("C1_LOGICAL_UNITS_HASH_MISMATCH", units_path.as_posix())

    all_units = _read_jsonl(units_path, "C1 logical units for applicability rules")
    referenced_ids = set()
    policies = rules.get("policies") if isinstance(rules, dict) else None
    if isinstance(policies, list):
        for policy in policies:
            if not isinstance(policy, dict):
                continue
            target_id = policy.get("source_entity_id")
            if isinstance(target_id, str):
                referenced_ids.add(target_id)
            transitions = policy.get("transitions")
            if isinstance(transitions, list):
                referenced_ids.update(
                    branch["rule_version_id"]
                    for branch in transitions
                    if isinstance(branch, dict) and isinstance(branch.get("rule_version_id"), str)
                )
            spans = policy.get("source_spans")
            if isinstance(spans, list):
                referenced_ids.update(
                    span["source_entity_id"]
                    for span in spans
                    if isinstance(span, dict) and isinstance(span.get("source_entity_id"), str)
                )
    validation_units = [
        unit for unit in all_units if unit.get("source_entity_id") in referenced_ids
    ]
    validation_plan = {
        "issues": [
            {
                "issue_id": "applicability-rules-schema-validation",
                "time_basis": "LEGAL_AS_OF",
                "legal_as_of": binding["snapshot_cutoff"],
                "legal_interval": None,
                "case_fact_ids": [],
                "time_basis_fact_ids": [],
            }
        ],
        "case_facts": [],
    }
    try:
        produced = produce_applicability(
            validation_plan,
            validation_units,
            rules,
            snapshot_cutoff=binding["snapshot_cutoff"],
            units_sha256=units_binding["sha256"],
        )
    except (TypeError, ValueError, KeyError) as error:
        raise ComparisonError("APPLICABILITY_RULES_INVALID", str(error)) from error
    return _required_sha(produced.get("rules_sha256"), "applicability producer rules_sha256")


def _freeze_applicability_policy(
    binding: dict, applicability_rules_path: str | Path | None
) -> dict:
    if applicability_rules_path is None:
        return {"source": "AUTO_ORDINARY", "rules": None}
    path = Path(applicability_rules_path).resolve()
    rules = _read_json(path, "applicability rules")
    producer_hash = _produce_applicability_rules_digest(rules, binding)
    return {
        "source": "RULES",
        "rules": {
            "path": path.as_posix(),
            "file_sha256": _file_sha256(path),
            "rules_sha256": producer_hash,
        },
    }


def _load_frozen_applicability_policy(manifest: dict, binding: dict) -> tuple[dict, dict | None]:
    policy = manifest.get("applicability_policy_binding")
    if not isinstance(policy, dict):
        raise ComparisonError("FROZEN_APPLICABILITY_POLICY_MISSING", "manifest")
    if (
        set(policy) == {"source", "rules"}
        and policy.get("source") == "AUTO_ORDINARY"
        and policy.get("rules") is None
    ):
        return policy, None
    rules_binding = policy.get("rules")
    if (
        set(policy) != {"source", "rules"}
        or policy.get("source") != "RULES"
        or not isinstance(rules_binding, dict)
        or set(rules_binding) != {"path", "file_sha256", "rules_sha256"}
        or not isinstance(rules_binding.get("path"), str)
    ):
        raise ComparisonError("FROZEN_APPLICABILITY_POLICY_INVALID", "manifest")
    path = Path(rules_binding["path"]).resolve()
    if not path.is_file() or _file_sha256(path) != rules_binding.get("file_sha256"):
        raise ComparisonError("APPLICABILITY_RULES_FILE_HASH_MISMATCH", path.as_posix())
    rules = _read_json(path, "frozen applicability rules")
    producer_hash = _produce_applicability_rules_digest(rules, binding)
    if producer_hash != rules_binding.get("rules_sha256"):
        raise ComparisonError("APPLICABILITY_RULES_PRODUCER_HASH_MISMATCH", path.as_posix())
    return policy, rules


def _verify_b0(index_dir: Path, corpus_dir: Path, common_source: dict) -> dict:
    units_path = corpus_dir / "logical_retrieval_units.jsonl"
    run_path = corpus_dir / "run.json"
    coverage_path = corpus_dir / "source_coverage.jsonl"
    report_path = corpus_dir / "coverage_report.json"
    units_hash, run_hash, coverage_hash = map(_file_sha256, (units_path, run_path, coverage_path))
    run = _read_json(run_path, "B0 run")
    if run.get("status") != "SUCCEEDED" or run.get("snapshot_cutoff") != _SNAPSHOT:
        raise ComparisonError("B0_RUN_NOT_READY", "B0 run phải SUCCEEDED đúng snapshot")
    output_hashes = run.get("output_sha256")
    run_inputs = run.get("inputs")
    if not isinstance(output_hashes, dict):
        raise ComparisonError("B0_RUN_OUTPUT_HASHES_MISSING", "run.json")
    if not isinstance(run_inputs, dict) or (
        run_inputs.get("logical_retrieval_units.jsonl") != common_source["logical_units_sha256"]
        or run.get("logical_units_run_id") != common_source["logical_units_run_id"]
        or run.get("catalog_sha256") != common_source["catalog_sha256"]
    ):
        raise ComparisonError("B0_COMMON_SOURCE_BINDING_MISMATCH", "B0 run input vs C1 source")
    if (
        output_hashes.get("logical_retrieval_units.jsonl") != units_hash
        or output_hashes.get("source_coverage.jsonl") != coverage_hash
        or output_hashes.get("coverage_report.json") != _file_sha256(report_path)
    ):
        raise ComparisonError("B0_CORPUS_LINEAGE_MISMATCH", "run.json và corpus files")
    coverage_report = _read_json(report_path, "B0 coverage report")
    coverage_counts = coverage_report.get("counts")
    if (
        coverage_report.get("status") != "SUCCEEDED"
        or coverage_report.get("snapshot_cutoff") != _SNAPSHOT
        or not isinstance(coverage_counts, dict)
        or coverage_counts.get("logical_source_versions")
        != common_source["provision_version_count"]
        or coverage_counts.get("blocker_count") != 0
    ):
        raise ComparisonError("B0_COVERAGE_REPORT_LINEAGE_MISMATCH", "coverage report vs C1 units")

    manifests = {}
    manifest_paths = {
        "metadata": index_dir / "metadata" / "index_manifest.json",
        "sparse": index_dir / "sparse" / "sparse_manifest.json",
        "dense": index_dir / "dense" / "dense_manifest.json",
    }
    channel_objects = {}
    for channel, manifest_path in manifest_paths.items():
        manifest = _read_json(manifest_path, f"B0 {channel} manifest")
        units_input = (manifest.get("inputs") or {}).get("logical_retrieval_units.jsonl")
        if (
            manifest.get("status") != "SUCCEEDED"
            or manifest.get("namespace") != "expand"
            or manifest.get("snapshot_cutoff") != _SNAPSHOT
            or not isinstance(units_input, dict)
            or units_input.get("sha256") != units_hash
        ):
            raise ComparisonError("B0_CHANNEL_BINDING_MISMATCH", channel)
        if channel == "dense" and manifest.get("model") != {
            "embedding_dimension": 1024,
            "max_length": 8192,
            "name": _B0_DENSE_NAME,
            "normalization": "L2",
            "revision": _B0_DENSE_REVISION,
            "use_fp16": True,
        }:
            raise ComparisonError("B0_DENSE_MODEL_MISMATCH", channel)
        _verify_outputs(manifest_path.parent, manifest.get("output_sha256"), f"B0 {channel}")
        channel_objects[channel] = manifest
        manifests[channel] = {
            "path": manifest_path.resolve().as_posix(),
            "sha256": _file_sha256(manifest_path),
            "outputs": manifest.get("output_sha256"),
            "counts": manifest.get("counts"),
        }
    catalog = _read_json(manifest_paths["metadata"], "B0 metadata")
    catalog_input = (catalog.get("inputs") or {}).get("catalog.json")
    if not isinstance(catalog_input, dict) or catalog_input.get("sha256") != run.get(
        "catalog_sha256"
    ):
        raise ComparisonError("B0_CATALOG_BINDING_MISMATCH", "metadata index")
    metadata_inputs = catalog.get("inputs") or {}
    metadata_run = metadata_inputs.get("run.json")
    metadata_units = metadata_inputs.get("logical_retrieval_units.jsonl")
    sparse_inputs = channel_objects["sparse"].get("inputs") or {}
    dense_inputs = channel_objects["dense"].get("inputs") or {}
    sparse_metadata = sparse_inputs.get("metadata_index_manifest.json")
    if (
        not isinstance(metadata_run, dict)
        or metadata_run.get("sha256") != run_hash
        or not isinstance(metadata_units, dict)
        or metadata_units.get("sha256") != units_hash
        or not isinstance(sparse_metadata, dict)
        or sparse_metadata.get("sha256") != manifests["metadata"]["sha256"]
        or sparse_inputs.get("logical_retrieval_units.jsonl", {}).get("sha256") != units_hash
        or dense_inputs.get("logical_retrieval_units.jsonl", {}).get("sha256") != units_hash
        or dense_inputs.get("run.json", {}).get("sha256") != run_hash
        or dense_inputs.get("coverage_report.json", {}).get("sha256") != _file_sha256(report_path)
        or sparse_inputs.get("catalog_sha256") not in (None, run.get("catalog_sha256"))
    ):
        raise ComparisonError("B0_CHANNEL_CROSS_BINDING_MISMATCH", "metadata/sparse/dense")
    units, unit_rows = _unit_source_ids(
        units_path, required_type="PROVISION_VERSION", allow_repeated_source_id=True
    )
    run_counts = run.get("counts") or {}
    if (
        unit_rows != run_counts.get("retrieval_windows")
        or len(units) != run_counts.get("article_versions")
        or channel_objects["metadata"].get("counts", {}).get("metadata_rows") != unit_rows
        or channel_objects["sparse"].get("counts", {}).get("documents") != unit_rows
        or channel_objects["dense"].get("counts", {}).get("windows") != unit_rows
    ):
        raise ComparisonError("B0_UNIT_COUNTS_MISMATCH", "article IDs, windows và channel rows")
    return {
        "index_dir": index_dir.resolve().as_posix(),
        "snapshot_cutoff": _SNAPSHOT,
        "run": {
            "path": run_path.resolve().as_posix(),
            "sha256": run_hash,
            "status": run["status"],
            "b0_article_run_id": run.get("b0_article_run_id"),
            "logical_units_run_id": run.get("logical_units_run_id"),
            "catalog_sha256": run.get("catalog_sha256"),
        },
        "logical_units": {
            "path": units_path.resolve().as_posix(),
            "sha256": units_hash,
            "article_version_count": len(units),
            "window_row_count": unit_rows,
        },
        "source_coverage": {
            "path": coverage_path.resolve().as_posix(),
            "sha256": coverage_hash,
            "coverage_report_sha256": _file_sha256(report_path),
        },
        "channels": manifests,
        "document_aliases": _document_aliases_from_metadata(
            index_dir / "metadata" / "metadata.jsonl"
        ),
        "article_version_ids": units,
        "catalog_binding": {"sha256": catalog_input["sha256"]},
    }


def _verify_c1(index_dir: Path, expected_units_path: Path) -> dict:
    manifest_path = index_dir / "provision_manifest.json"
    manifest = _read_json(manifest_path, "C1 provision manifest")
    if (
        manifest.get("status") != "SUCCEEDED"
        or manifest.get("namespace") != "expand"
        or manifest.get("snapshot_cutoff") != _SNAPSHOT
        or manifest.get("model") != {"name": _B0_DENSE_NAME, "revision": _B0_DENSE_REVISION}
    ):
        raise ComparisonError("C1_BUNDLE_NOT_READY", "manifest, namespace, snapshot hoặc model")
    source = manifest.get("source")
    if not isinstance(source, dict):
        raise ComparisonError("C1_SOURCE_BINDING_MISSING", "source")
    units_input = source.get("logical_retrieval_units.jsonl")
    if (
        not isinstance(units_input, dict)
        or units_input.get("sha256") != _file_sha256(expected_units_path)
        or Path(str(units_input.get("path"))).resolve() != expected_units_path.resolve()
    ):
        raise ComparisonError("C1_UNITS_BINDING_MISMATCH", "logical units")
    run_input = source.get("run.json")
    if not isinstance(run_input, dict):
        raise ComparisonError("C1_RUN_BINDING_MISSING", "source.run.json")
    run_path = Path(str(run_input.get("path"))).resolve()
    if not run_path.is_file() or _file_sha256(run_path) != run_input.get("sha256"):
        raise ComparisonError("C1_RUN_HASH_MISMATCH", run_path.as_posix())
    source_run = _read_json(run_path, "C1 logical units run")
    if (
        source_run.get("status") != "SUCCEEDED"
        or source_run.get("logical_units_run_id") != run_input.get("run_id")
        or source_run.get("output_sha256", {}).get("logical_retrieval_units.jsonl")
        != units_input.get("sha256")
    ):
        raise ComparisonError("C1_RUN_UNITS_LINEAGE_MISMATCH", run_path.as_posix())
    catalog_input = source.get("catalog.json")
    catalog_path = Path(str(catalog_input.get("path"))) if isinstance(catalog_input, dict) else None
    if (
        not isinstance(catalog_input, dict)
        or catalog_input.get("sha256") != source_run.get("catalog_sha256")
        or catalog_path is None
        or not catalog_path.is_file()
        or _file_sha256(catalog_path) != catalog_input.get("sha256")
    ):
        raise ComparisonError("C1_CATALOG_BINDING_MISMATCH", "source.catalog.json")

    channels = manifest.get("channels")
    if not isinstance(channels, dict) or set(channels) != {"dense", "metadata", "sparse"}:
        raise ComparisonError("C1_CHANNELS_MISSING", "cần đủ dense/metadata/sparse")
    channel_receipts = {}
    channel_objects = {}
    for channel, descriptor in channels.items():
        if not isinstance(descriptor, dict):
            raise ComparisonError("C1_CHANNEL_DESCRIPTOR_INVALID", channel)
        channel_dir = index_dir / str(descriptor.get("path", ""))
        channel_manifest_path = channel_dir / str(descriptor.get("manifest", ""))
        if not channel_manifest_path.is_file() or _file_sha256(
            channel_manifest_path
        ) != descriptor.get("manifest_sha256"):
            raise ComparisonError("C1_CHANNEL_MANIFEST_HASH_MISMATCH", channel)
        channel_manifest = _read_json(channel_manifest_path, f"C1 {channel} channel")
        if (
            channel_manifest.get("status") != "SUCCEEDED"
            or channel_manifest.get("namespace") != "expand"
            or channel_manifest.get("snapshot_cutoff") != _SNAPSHOT
        ):
            raise ComparisonError("C1_CHANNEL_NOT_READY", channel)
        if channel_manifest.get("model", manifest.get("model")) not in (
            None,
            manifest.get("model"),
            {"name": _B0_DENSE_NAME, "revision": _B0_DENSE_REVISION},
        ):
            raise ComparisonError("C1_CHANNEL_MODEL_MISMATCH", channel)
        if channel_manifest.get("output_sha256") != descriptor.get("output_sha256"):
            raise ComparisonError("C1_CHANNEL_OUTPUT_DECLARATION_MISMATCH", channel)
        channel_inputs = channel_manifest.get("inputs") or {}
        unit_binding = channel_inputs.get("logical_retrieval_units.jsonl")
        if not isinstance(unit_binding, dict) or unit_binding.get("sha256") != units_input.get(
            "sha256"
        ):
            raise ComparisonError("C1_CHANNEL_UNIT_BINDING_MISMATCH", channel)
        _verify_outputs(channel_dir, descriptor.get("output_sha256"), f"C1 {channel}")
        channel_objects[channel] = channel_manifest
        channel_receipts[channel] = {
            "manifest_path": channel_manifest_path.resolve().as_posix(),
            "manifest_sha256": descriptor["manifest_sha256"],
            "outputs": descriptor["output_sha256"],
            "counts": descriptor.get("counts"),
        }
    metadata_inputs = channel_objects["metadata"].get("inputs") or {}
    sparse_inputs = channel_objects["sparse"].get("inputs") or {}
    dense_inputs = channel_objects["dense"].get("inputs") or {}
    for inputs, label in (
        (metadata_inputs, "metadata"),
        (sparse_inputs, "sparse"),
        (dense_inputs, "dense"),
    ):
        if inputs.get("catalog_sha256") not in (None, source_run.get("catalog_sha256")):
            raise ComparisonError("C1_CHANNEL_CATALOG_BINDING_MISMATCH", label)
    if (
        metadata_inputs.get("run.json", {}).get("sha256") != _file_sha256(run_path)
        or sparse_inputs.get("metadata_index_manifest.json", {}).get("sha256")
        != channel_receipts["metadata"]["manifest_sha256"]
        or dense_inputs.get("metadata_index_manifest.json", {}).get("sha256")
        != channel_receipts["metadata"]["manifest_sha256"]
    ):
        raise ComparisonError("C1_CHANNEL_CROSS_BINDING_MISMATCH", "metadata/sparse/dense")
    units, unit_rows = _unit_source_ids(expected_units_path, required_type="PROVISION_VERSION")
    expected_provisions = manifest.get("counts", {}).get("unit_types", {}).get("PROVISION_VERSION")
    if unit_rows != expected_provisions or len(units) != expected_provisions:
        raise ComparisonError("C1_UNIT_COUNTS_MISMATCH", "bundle counts vs logical units")
    return {
        "index_dir": index_dir.resolve().as_posix(),
        "manifest": {
            "path": manifest_path.resolve().as_posix(),
            "sha256": _file_sha256(manifest_path),
            "status": manifest["status"],
            "scope": manifest.get("scope"),
            "counts": manifest.get("counts"),
            "model": manifest.get("model"),
        },
        "logical_units": {
            "path": expected_units_path.resolve().as_posix(),
            "sha256": _file_sha256(expected_units_path),
            "logical_unit_count": manifest.get("counts", {}).get("units"),
            "provision_version_count": len(units),
        },
        "source_run": {
            "path": run_path.as_posix(),
            "sha256": _file_sha256(run_path),
            "run_id": source_run.get("logical_units_run_id"),
            "catalog_sha256": source_run.get("catalog_sha256"),
        },
        "channels": channel_receipts,
        "document_aliases": _document_aliases_from_metadata(
            index_dir / "metadata" / "metadata.jsonl"
        ),
        "provision_version_ids": units,
    }


def _coverage_reconciliation(b0_coverage_path: Path, b0_ids: set[str], c1_ids: set[str]) -> dict:
    rows = _read_jsonl(b0_coverage_path, "B0 source coverage")
    source_rows = {}
    status_counts: Counter[str] = Counter()
    membership_counts: Counter[str] = Counter()
    mapped_cardinality: Counter[int] = Counter()
    mapped_targets = set()
    mapped_source_ids = set()
    invalid_targets = set()
    for row in rows:
        source_id = row.get("source_version_id")
        if not isinstance(source_id, str) or not source_id or source_id in source_rows:
            raise ComparisonError("DUPLICATE_OR_INVALID_COVERAGE_SOURCE", str(source_id))
        source_rows[source_id] = row
        status_counts[str(row.get("status"))] += 1
        membership_counts[str(row.get("source_membership"))] += 1
        if row.get("status") == "MAPPED":
            article_ids = row.get("article_version_ids")
            if (
                not isinstance(article_ids, list)
                or not article_ids
                or any(not isinstance(item, str) or not item for item in article_ids)
            ):
                raise ComparisonError("MAPPED_COVERAGE_WITHOUT_TARGET", source_id)
            mapped_source_ids.add(source_id)
            mapped_cardinality[len(article_ids)] += 1
            mapped_targets.update(article_ids)
            invalid_targets.update(set(article_ids) - b0_ids)
    c1_coverage_ids = {
        source_id
        for source_id, row in source_rows.items()
        if row.get("source_membership") == "C1_P1_LOGICAL_UNITS"
    }
    if invalid_targets:
        raise ComparisonError("COVERAGE_TARGET_NOT_IN_B0", str(sorted(invalid_targets)[:3]))
    missing_c1 = c1_ids - c1_coverage_ids
    extra_c1 = c1_coverage_ids - c1_ids
    return {
        "coverage_row_count": len(rows),
        "status_counts": dict(sorted(status_counts.items())),
        "membership_counts": dict(sorted(membership_counts.items())),
        "c1_provision_version_count": len(c1_ids),
        "c1_source_coverage_id_count": len(c1_coverage_ids),
        "c1_provision_ids_missing_source_coverage": sorted(missing_c1),
        "source_coverage_ids_without_c1_provision": sorted(extra_c1),
        "mapped_c1_provision_count": len(mapped_source_ids),
        "mapped_b0_article_version_count": len(mapped_targets),
        "mapped_article_target_cardinality": {
            str(key): value for key, value in sorted(mapped_cardinality.items())
        },
        "exact_c1_provision_set_match": not missing_c1 and not extra_c1,
        "article_targets_in_current_b0_set": True,
        "query_impact": "NOT_ASSESSED_NO_FROZEN_GOLD_OR_RETRIEVAL_RUNS",
    }


def _verify_c1_graph(
    graph_dir: Path,
    *,
    project_root: Path,
    config_path: Path,
    logical_units_sha256: str,
) -> dict:
    config_path = config_path.resolve()
    if not config_path.is_file():
        raise ComparisonError("C1_GRAPH_CONFIG_MISSING", config_path.as_posix())
    config = _read_json(config_path, "C1 full retrieval config")
    graph_dir = graph_dir.resolve()
    manifest_path = graph_dir / "manifest.json"
    run_path = graph_dir / "run.json"
    if not manifest_path.exists() and not run_path.exists():
        return {
            "status": "GRAPH_BINDING_PENDING",
            "reason_code": "CONTENT_QUERY_GRAPH_ARTIFACT_NOT_AVAILABLE",
            "graph_dir": graph_dir.as_posix(),
            "config": {
                "path": config_path.as_posix(),
                "sha256": _canonical_json_sha256(config),
                "file_sha256": _file_sha256(config_path),
                "values": config,
            },
        }
    if not manifest_path.is_file() or not run_path.is_file():
        raise ComparisonError("C1_GRAPH_MANIFEST_OR_RUN_MISSING", graph_dir.as_posix())
    manifest = _read_json(manifest_path, "C1 content graph manifest")
    run = _read_json(run_path, "C1 content graph run")
    if manifest != run:
        raise ComparisonError("C1_GRAPH_MANIFEST_RUN_MISMATCH", graph_dir.as_posix())
    source_roots = manifest.get("source_roots")
    input_hashes = manifest.get("input_hashes")
    if (
        manifest.get("status") != "SUCCEEDED"
        or manifest.get("snapshot_cutoff") != _SNAPSHOT
        or manifest.get("graph_role") != _C1_GRAPH_ROLE
        or manifest.get("normative_graph_status") != "NOT_CERTIFIED"
        or manifest.get("logical_units_sha256") != logical_units_sha256
        or not isinstance(source_roots, list)
        or not isinstance(input_hashes, dict)
        or not input_hashes
        or not any(
            isinstance(source_root, str) and Path(source_root).resolve() == project_root.resolve()
            for source_root in source_roots
        )
    ):
        raise ComparisonError("C1_GRAPH_SOURCE_BINDING_MISMATCH", graph_dir.as_posix())
    for source_root in source_roots:
        if not isinstance(source_root, str) or not Path(source_root).is_absolute():
            raise ComparisonError("C1_GRAPH_SOURCE_ROOT_INVALID", str(source_root))
    resolved_roots = [Path(source_root).resolve() for source_root in source_roots]
    for source_path, expected_hash in input_hashes.items():
        path = Path(source_path)
        if (
            not path.is_absolute()
            or not any(path.resolve().is_relative_to(root) for root in resolved_roots)
            or not path.is_file()
            or not isinstance(expected_hash, str)
            or _file_sha256(path) != expected_hash
        ):
            raise ComparisonError("C1_GRAPH_INPUT_HASH_MISMATCH", str(source_path))
    outputs = manifest.get("output_sha256")
    _verify_outputs(graph_dir, outputs, "C1 content graph")
    return {
        "status": "VERIFIED_CONTENT_QUERY_GRAPH",
        "graph_role": _C1_GRAPH_ROLE,
        "normative_graph_status": "NOT_CERTIFIED",
        "snapshot_cutoff": _SNAPSHOT,
        "logical_units_sha256": logical_units_sha256,
        "graph_dir": graph_dir.as_posix(),
        "manifest": {"path": manifest_path.as_posix(), "sha256": _file_sha256(manifest_path)},
        "run": {"path": run_path.as_posix(), "sha256": _file_sha256(run_path)},
        "input_hashes": input_hashes,
        "output_sha256": outputs,
        "source_roots": source_roots,
        "config": {
            "path": config_path.as_posix(),
            "sha256": _canonical_json_sha256(config),
            "file_sha256": _file_sha256(config_path),
            "values": config,
        },
    }


def build_current_binding_receipt(
    project_root: str | Path,
    *,
    output_path: str | Path,
    b0_index_dir: str | Path | None = None,
    c1_index_dir: str | Path | None = None,
    c1_graph_dir: str | Path | None = None,
    c1_graph_config_path: str | Path | None = None,
) -> dict:
    """Xác minh binding hiện hành và ghi receipt mới, không mở hoặc tạo gold."""
    root = Path(project_root).resolve()
    b0_corpus = root / "data/interim/expand/b0_articles/2026-09-04/binary-scope-2026-10-01"
    c1_units = (
        root
        / "data/interim/expand/logical_units/2026-09-04/binary_scope_2026-10-01/logical_retrieval_units.jsonl"
    )
    b0_index = (
        Path(b0_index_dir)
        if b0_index_dir
        else root / "artifacts/indexes/expand/2026-09-04/b0/binary-scope-2026-10-01"
    )
    c1_index = (
        Path(c1_index_dir)
        if c1_index_dir
        else root / "artifacts/indexes/expand/2026-09-04/c1/binary-scope-2026-10-01"
    )
    c1_graph = (
        Path(c1_graph_dir)
        if c1_graph_dir
        else root / "artifacts/indexes/expand/2026-09-04/c1/binary-scope-2026-10-01-graph-r3"
    )
    c1_graph_config = (
        Path(c1_graph_config_path)
        if c1_graph_config_path
        else root / "configs/retrieval/c1_full.json"
    )
    c1 = _verify_c1(c1_index, c1_units)
    common_source = {
        "logical_units_sha256": c1["logical_units"]["sha256"],
        "logical_units_run_id": c1["source_run"]["run_id"],
        "logical_units_run_sha256": c1["source_run"]["sha256"],
        "catalog_sha256": c1["source_run"]["catalog_sha256"],
        "provision_version_count": c1["logical_units"]["provision_version_count"],
    }
    b0 = _verify_b0(b0_index, b0_corpus, common_source)
    graph = _verify_c1_graph(
        c1_graph,
        project_root=root,
        config_path=c1_graph_config,
        logical_units_sha256=common_source["logical_units_sha256"],
    )
    coverage = _coverage_reconciliation(
        Path(b0["source_coverage"]["path"]),
        set(b0["article_version_ids"]),
        set(c1["provision_version_ids"]),
    )
    shared_aliases = _merge_document_aliases(b0.pop("document_aliases"), c1.pop("document_aliases"))
    aliases_sha256 = _document_aliases_sha256(shared_aliases)
    b0.pop("article_version_ids")
    c1.pop("provision_version_ids")
    query_compiler_path = root / "src/labor_law_rag/retrieval/query_compiler.py"
    query_compiler_source_sha256 = _file_sha256(query_compiler_path)
    receipt = {
        "schema_version": "b0-c1-binding.v1",
        "status": "INDEX_BINDINGS_VERIFIED_AWAITING_FROZEN_BENCHMARK",
        "snapshot_cutoff": _SNAPSHOT,
        "common_source_binding": {
            "status": "VERIFIED_SAME_C1_LOGICAL_SOURCE",
            "logical_units_path": c1["logical_units"]["path"],
            "logical_units_sha256": common_source["logical_units_sha256"],
            "logical_units_run_id": common_source["logical_units_run_id"],
            "logical_units_run_sha256": common_source["logical_units_run_sha256"],
            "catalog_sha256": common_source["catalog_sha256"],
            "provision_version_count": common_source["provision_version_count"],
            "b0_run_input_sha256": common_source["logical_units_sha256"],
            "c1_bundle_source_sha256": common_source["logical_units_sha256"],
        },
        "shared_document_aliases": {
            "source": "UNION_OF_SHA_VERIFIED_B0_C1_PROVISION_METADATA",
            "map": shared_aliases,
            "sha256": aliases_sha256,
            "source_manifest_hashes": {
                "b0_metadata_manifest": b0["channels"]["metadata"]["sha256"],
                "c1_metadata_manifest": c1["channels"]["metadata"]["manifest_sha256"],
            },
        },
        "query_compiler": {
            "source_api": "labor_law_rag.retrieval.query_compiler.compile_query.v1",
            "source_path": query_compiler_path.resolve().as_posix(),
            "source_sha256": query_compiler_source_sha256,
            "document_aliases_sha256": aliases_sha256,
        },
        "c1_graph_binding": graph,
        "comparison_protocol": {
            "b0": "B0 article-level exact + BM25 + dense + RRF + fixed reranker + bounded context",
            "c1_formal": "FULL_C1 graph expansion before reranker, evidence packet and context projection",
            "c1_seed": "DIAGNOSTIC_ONLY_C1_SEED_NOT_FORMAL_COMPARISON",
            "same_raw_query_fields": [
                "question",
                "legal_as_of",
                "legal_interval",
                "case_facts",
            ],
            "query_plan_required_equal_and_frozen": True,
            "gold_isolated_from_retrieval_and_context": True,
            "cutoffs": [10, 50, 100],
            "coverage_gaps_keep_all_frozen_queries": True,
        },
        "models_and_budgets": {
            "dense": {"name": _B0_DENSE_NAME, "revision": _B0_DENSE_REVISION},
            "reranker": {"name": _RERANKER_NAME, "revision": _RERANKER_REVISION},
            "context_tokenizer": {
                "name": _CONTEXT_TOKENIZER,
                "revision": _CONTEXT_TOKENIZER_REVISION,
            },
            "per_channel_candidate_cap": 100,
            "fused_candidate_cap": 100,
            "reranker_max_length": 1024,
            "reranker_batch_size": 4,
            "context_token_budget": None,
            "context_token_budget_status": "MUST_BE_BOUND_BY_FROZEN_PROTOCOL_BEFORE_RUN",
        },
        "b0": {key: value for key, value in b0.items() if key != "article_version_ids"},
        "c1": {key: value for key, value in c1.items() if key != "provision_version_ids"},
        "coverage_reconciliation": coverage,
        "frozen_benchmark": {
            "status": "NOT_FOUND_IN_CURRENT_EXPAND_MANIFESTS_OR_REPORTS",
            "query_count": None,
            "query_sha256": None,
            "gold_sha256": None,
            "evidence_sha256": None,
            "human_review_receipt_sha256": None,
        },
        "formal_comparison": {
            "status": "NOT_COMPUTED",
            "reason_codes": [
                "NO_FROZEN_QUERYSET_AND_HUMAN_REVIEWED_GOLD",
                "FULL_C1_RUNTIME_OUTPUT_REQUIRED",
                "CONTEXT_TOKEN_BUDGET_NOT_BOUND",
                *(
                    [graph["reason_code"]]
                    if graph.get("status") != "VERIFIED_CONTENT_QUERY_GRAPH"
                    else []
                ),
            ],
            "old_2026_10_01_coverage_report_reused": False,
        },
    }
    target = Path(output_path).resolve()
    if target.exists():
        raise ComparisonError("OUTPUT_ALREADY_EXISTS", target.as_posix())
    atomic_write(target, json_bytes(receipt))
    receipt["receipt_path"] = target.as_posix()
    receipt["receipt_sha256"] = _file_sha256(target)
    return receipt


def _validate_query_rows(rows: list[dict]) -> list[dict]:
    seen = set()
    clean = []
    for index, row in enumerate(rows):
        extra = set(row) - _QUERY_FIELDS
        missing = {"query_id", "question", "query_plan_sha256", "query_plan_source"} - set(row)
        if extra or missing or _FORBIDDEN_QUERY_FIELDS.intersection(row):
            raise ComparisonError(
                "QUERY_GOLD_LEAKAGE_OR_SCHEMA_ERROR",
                f"row={index} extra={sorted(extra)} missing={sorted(missing)}",
            )
        query_id = row.get("query_id")
        if not isinstance(query_id, str) or not query_id or query_id in seen:
            raise ComparisonError("INVALID_OR_DUPLICATE_QUERY_ID", str(query_id))
        seen.add(query_id)
        if not isinstance(row.get("question"), str) or not row["question"].strip():
            raise ComparisonError("INVALID_QUERY_TEXT", query_id)
        _required_sha(row.get("query_plan_sha256"), f"{query_id}.query_plan_sha256")
        if (
            not isinstance(row.get("query_plan_source"), str)
            or not row["query_plan_source"].strip()
        ):
            raise ComparisonError("QUERY_PLAN_SOURCE_MISSING", query_id)
        if "legal_as_of" in row and "legal_interval" in row:
            raise ComparisonError("QUERY_HAS_TWO_LEGAL_TIME_INPUTS", query_id)
        if "case_facts" in row and not isinstance(row["case_facts"], list):
            raise ComparisonError("INVALID_CASE_FACTS", query_id)
        clean.append(row)
    if not clean:
        raise ComparisonError("EMPTY_QUERYSET", "frozen benchmark needs at least one query")
    return clean


def _validate_label_rows(rows: list[dict], query_ids: set[str], label: str) -> None:
    ids = [row.get("query_id") for row in rows]
    if any(not isinstance(value, str) or not value for value in ids) or len(set(ids)) != len(ids):
        raise ComparisonError("INVALID_LABEL_QUERY_IDS", label)
    if set(ids) != query_ids:
        raise ComparisonError(
            "QUERY_LABEL_SET_MISMATCH",
            f"{label}: missing={len(query_ids - set(ids))}, extra={len(set(ids) - query_ids)}",
        )


def _load_frozen_binding(manifest_path: Path, manifest: dict) -> tuple[dict, Path]:
    entry = manifest.get("binding_receipt")
    if not isinstance(entry, dict) or not isinstance(entry.get("path"), str):
        raise ComparisonError("FROZEN_BINDING_RECEIPT_MISSING", "binding_receipt")
    binding_path = Path(entry["path"]).resolve()
    if not binding_path.is_file() or _file_sha256(binding_path) != entry.get("sha256"):
        raise ComparisonError("FROZEN_BINDING_RECEIPT_HASH_MISMATCH", binding_path.as_posix())
    binding = _read_json(binding_path, "binding receipt")
    if binding.get("status") != "INDEX_BINDINGS_VERIFIED_AWAITING_FROZEN_BENCHMARK":
        raise ComparisonError("CURRENT_BINDING_NOT_VERIFIED", str(binding.get("status")))
    if binding.get("common_source_binding", {}).get("status") != "VERIFIED_SAME_C1_LOGICAL_SOURCE":
        raise ComparisonError("COMMON_SOURCE_BINDING_UNVERIFIED", binding_path.as_posix())
    if not binding.get("coverage_reconciliation", {}).get("exact_c1_provision_set_match"):
        raise ComparisonError("CURRENT_COVERAGE_BINDING_UNVERIFIED", binding_path.as_posix())
    if binding.get("snapshot_cutoff") != manifest.get("snapshot_cutoff"):
        raise ComparisonError("FROZEN_SNAPSHOT_MISMATCH", manifest_path.as_posix())
    _validate_frozen_binding_consistency(manifest, binding)
    return binding, binding_path


def _validate_live_coverage_binding(
    binding: dict,
    *,
    b0_coverage_path: Path,
    b0_units_path: Path,
    c1_units_path: Path,
) -> dict:
    expected = {
        "b0_source_coverage": (binding["b0"]["source_coverage"], b0_coverage_path),
        "b0_units": (binding["b0"]["logical_units"], b0_units_path),
        "c1_units": (binding["c1"]["logical_units"], c1_units_path),
    }
    verified = {}
    for name, (entry, actual_path) in expected.items():
        if (
            not isinstance(entry, dict)
            or Path(entry["path"]).resolve() != actual_path.resolve()
            or _file_sha256(actual_path) != entry.get("sha256")
        ):
            raise ComparisonError("COVERAGE_INPUT_BINDING_MISMATCH", name)
        verified[name] = {"path": actual_path.resolve().as_posix(), "sha256": entry["sha256"]}
    return verified


def freeze_comparison_inputs(
    *,
    binding_receipt_path: str | Path,
    query_path: str | Path,
    gold_path: str | Path,
    evidence_path: str | Path,
    review_receipt_path: str | Path,
    output_path: str | Path,
    context_token_budget: int,
    cutoffs: Sequence[int] = (10, 50, 100),
    applicability_rules_path: str | Path | None = None,
) -> dict:
    """Khóa hash query/gold/evidence và receipt review độc lập, không sao chép gold."""
    if type(context_token_budget) is not int or context_token_budget <= 0:
        raise ComparisonError("INVALID_CONTEXT_BUDGET", str(context_token_budget))
    if (
        not cutoffs
        or any(type(value) is not int or value < 1 for value in cutoffs)
        or len(set(cutoffs)) != len(cutoffs)
    ):
        raise ComparisonError("INVALID_CUTOFFS", str(cutoffs))
    binding_path = Path(binding_receipt_path).resolve()
    binding = _read_json(binding_path, "binding receipt")
    if binding.get("status") != "INDEX_BINDINGS_VERIFIED_AWAITING_FROZEN_BENCHMARK":
        raise ComparisonError("CURRENT_BINDING_NOT_VERIFIED", str(binding.get("status")))
    _validate_shared_alias_binding(binding)
    if binding.get("c1_graph_binding", {}).get("status") != "VERIFIED_CONTENT_QUERY_GRAPH":
        raise ComparisonError("C1_GRAPH_BINDING_NOT_READY", "freeze cần graph binding hiện hành")
    applicability_policy = _freeze_applicability_policy(binding, applicability_rules_path)
    query_file, gold_file, evidence_file = (
        Path(item).resolve()
        for item in (
            query_path,
            gold_path,
            evidence_path,
        )
    )
    review_file = Path(review_receipt_path).resolve()
    query_rows = _validate_query_rows(_read_jsonl(query_file, "queries"))
    query_compiler = binding.get("query_compiler")
    if not isinstance(query_compiler, dict) or any(
        row["query_plan_source"] != query_compiler.get("source_api") for row in query_rows
    ):
        raise ComparisonError("QUERY_PLAN_SOURCE_MISMATCH", "query compiler API must match binding")
    shared_alias_map = _validate_shared_alias_binding(binding)
    for row in query_rows:
        try:
            compiled = compile_query(**_raw_query_input(row), document_aliases=shared_alias_map)
            compiled_hash = query_plan_sha256(compiled)
        except (TypeError, ValueError) as error:
            raise ComparisonError("QUERY_PLAN_COMPILE_FAILED", row["query_id"]) from error
        if compiled_hash != row["query_plan_sha256"]:
            raise ComparisonError("FROZEN_QUERY_PLAN_HASH_MISMATCH", row["query_id"])
    query_ids = {row["query_id"] for row in query_rows}
    gold_rows = _read_jsonl(gold_file, "gold")
    evidence_rows = _read_jsonl(evidence_file, "evidence")
    _validate_label_rows(gold_rows, query_ids, "gold")
    _validate_label_rows(evidence_rows, query_ids, "evidence")
    query_hash, gold_hash, evidence_hash = map(_file_sha256, (query_file, gold_file, evidence_file))
    review = _read_json(review_file, "human review receipt")
    if (
        review.get("status") != "HUMAN_REVIEWED"
        or not isinstance(review.get("reviewer"), str)
        or not review["reviewer"].strip()
    ):
        raise ComparisonError("HUMAN_REVIEW_REQUIRED", "review receipt")
    reviewer_text = review["reviewer"].casefold()
    if any(token in reviewer_text for token in ("codex", "claude", "chatgpt", "gpt-", "agent")):
        raise ComparisonError("NON_HUMAN_REVIEWER", review["reviewer"])
    for key, expected in (
        ("queries_sha256", query_hash),
        ("gold_sha256", gold_hash),
        ("evidence_sha256", evidence_hash),
    ):
        if review.get(key) != expected:
            raise ComparisonError("REVIEW_RECEIPT_HASH_MISMATCH", key)
    if not isinstance(review.get("reviewed_at"), str) or not review["reviewed_at"].strip():
        raise ComparisonError("REVIEW_TIME_MISSING", "reviewed_at")
    if (
        not isinstance(review.get("protocol_version"), str)
        or not review["protocol_version"].strip()
    ):
        raise ComparisonError("REVIEW_PROTOCOL_MISSING", "protocol_version")

    manifest = {
        "schema_version": "b0-c1-frozen-comparison.v1",
        "status": "FROZEN_HUMAN_REVIEWED_INPUTS",
        "snapshot_cutoff": binding["snapshot_cutoff"],
        "binding_receipt": {
            "path": binding_path.as_posix(),
            "sha256": _file_sha256(binding_path),
        },
        "common_source_binding": binding["common_source_binding"],
        "shared_document_aliases": binding["shared_document_aliases"],
        "query_compiler": binding["query_compiler"],
        "c1_graph_binding": binding.get("c1_graph_binding"),
        "applicability_policy_binding": applicability_policy,
        "systems": {"b0": binding["b0"], "c1": binding["c1"]},
        "model_and_budget_binding": {
            **binding["models_and_budgets"],
            "context_token_budget": context_token_budget,
            "context_token_budget_status": "FROZEN",
        },
        "inputs": {
            "queries": {
                "path": query_file.as_posix(),
                "sha256": query_hash,
                "count": len(query_rows),
            },
            "gold": {"path": gold_file.as_posix(), "sha256": gold_hash, "count": len(gold_rows)},
            "evidence": {
                "path": evidence_file.as_posix(),
                "sha256": evidence_hash,
                "count": len(evidence_rows),
            },
            "review_receipt": {
                "path": review_file.as_posix(),
                "sha256": _file_sha256(review_file),
                "reviewer": review["reviewer"],
                "reviewed_at": review["reviewed_at"],
                "protocol_version": review["protocol_version"],
            },
        },
        "query_ids": [row["query_id"] for row in query_rows],
        "query_plan_source": sorted({row["query_plan_source"] for row in query_rows}),
        "cutoffs": list(cutoffs),
        "context_token_budget": context_token_budget,
        "gold_isolation": {
            "gold_or_evidence_passed_to_retrieval": False,
            "query_fields_passed": ["question", "legal_as_of", "legal_interval", "case_facts"],
        },
    }
    target = Path(output_path).resolve()
    if target.exists():
        raise ComparisonError("OUTPUT_ALREADY_EXISTS", target.as_posix())
    atomic_write(target, json_bytes(manifest))
    return {**manifest, "manifest_path": target.as_posix(), "manifest_sha256": _file_sha256(target)}


def join_frozen_coverage(
    *,
    frozen_manifest_path: str | Path,
    b0_coverage_path: str | Path,
    b0_units_path: str | Path,
    c1_units_path: str | Path,
    output_path: str | Path,
) -> dict:
    """Giữ mọi query/gold/evidence và ghi rõ trạng thái join thay vì xóa gap."""
    manifest_path = Path(frozen_manifest_path).resolve()
    manifest = _read_json(manifest_path, "frozen comparison manifest")
    if manifest.get("status") != "FROZEN_HUMAN_REVIEWED_INPUTS":
        raise ComparisonError("INPUTS_NOT_FROZEN", str(manifest.get("status")))
    binding, binding_path = _load_frozen_binding(manifest_path, manifest)
    bound_inputs = _validate_live_coverage_binding(
        binding,
        b0_coverage_path=Path(b0_coverage_path),
        b0_units_path=Path(b0_units_path),
        c1_units_path=Path(c1_units_path),
    )
    for name in ("queries", "gold", "evidence", "review_receipt"):
        entry = manifest.get("inputs", {}).get(name)
        if not isinstance(entry, dict) or _file_sha256(Path(entry["path"])) != entry.get("sha256"):
            raise ComparisonError("FROZEN_INPUT_HASH_MISMATCH", name)
    query_rows = _validate_query_rows(
        _read_jsonl(Path(manifest["inputs"]["queries"]["path"]), "queries")
    )
    gold_rows = _read_jsonl(Path(manifest["inputs"]["gold"]["path"]), "gold")
    evidence_rows = _read_jsonl(Path(manifest["inputs"]["evidence"]["path"]), "evidence")
    query_ids = {row["query_id"] for row in query_rows}
    _validate_label_rows(gold_rows, query_ids, "gold")
    _validate_label_rows(evidence_rows, query_ids, "evidence")
    coverage_rows = _read_jsonl(Path(b0_coverage_path), "B0 source coverage")
    coverage_by_id = {row["source_version_id"]: row for row in coverage_rows}
    if len(coverage_by_id) != len(coverage_rows):
        raise ComparisonError("DUPLICATE_COVERAGE_SOURCE", "source_coverage.jsonl")
    b0_ids, _ = _unit_source_ids(
        Path(b0_units_path), required_type="PROVISION_VERSION", allow_repeated_source_id=True
    )
    c1_ids, _ = _unit_source_ids(Path(c1_units_path), required_type="PROVISION_VERSION")
    query_gold = {row["query_id"]: row for row in gold_rows}
    query_evidence = {row["query_id"]: row for row in evidence_rows}
    joined = []
    gap_count = 0
    for query in query_rows:
        query_id = query["query_id"]
        gold = query_gold[query_id]
        evidence = query_evidence[query_id]
        refs = []
        for field in ("relevant_entities", "correct_versions"):
            entries = gold.get(field, [])
            if entries is not None and not isinstance(entries, list):
                raise ComparisonError("INVALID_GOLD_ENTITY_LIST", f"{query_id}.{field}")
            for item in entries or []:
                if (
                    not isinstance(item, dict)
                    or not isinstance(item.get("entity_type"), str)
                    or not isinstance(item.get("entity_id"), str)
                ):
                    raise ComparisonError("INVALID_TYPED_GOLD_ENTITY", f"{query_id}.{field}")
                refs.append(
                    {
                        "origin": field,
                        "entity_type": item["entity_type"],
                        "entity_id": item["entity_id"],
                    }
                )
        article_refs = gold.get("relevant_articles", [])
        if article_refs is not None and not isinstance(article_refs, list):
            raise ComparisonError("INVALID_GOLD_ARTICLE_LIST", query_id)
        for entity_id in article_refs or []:
            if not isinstance(entity_id, str):
                raise ComparisonError("INVALID_GOLD_ARTICLE_ID", query_id)
            refs.append(
                {
                    "origin": "relevant_articles",
                    "entity_type": "B0_ARTICLE_VERSION",
                    "entity_id": entity_id,
                }
            )
        article_grades = gold.get("article_grades")
        if article_grades is not None:
            if not isinstance(article_grades, dict):
                raise ComparisonError("INVALID_GOLD_ARTICLE_GRADES", query_id)
            for entity_id in article_grades:
                if not isinstance(entity_id, str) or not entity_id:
                    raise ComparisonError("INVALID_GOLD_ARTICLE_GRADE_ID", query_id)
                refs.append(
                    {
                        "origin": "article_grades",
                        "entity_type": "B0_ARTICLE_VERSION",
                        "entity_id": entity_id,
                    }
                )
        complete_sets = gold.get("complete_article_sets")
        if complete_sets is not None:
            if not isinstance(complete_sets, list):
                raise ComparisonError("INVALID_COMPLETE_ARTICLE_SETS", query_id)
            for set_index, alternative in enumerate(complete_sets):
                if not isinstance(alternative, list) or not alternative:
                    raise ComparisonError("INVALID_COMPLETE_ARTICLE_SET", f"{query_id}:{set_index}")
                for entity_id in alternative:
                    if not isinstance(entity_id, str) or not entity_id:
                        raise ComparisonError(
                            "INVALID_COMPLETE_ARTICLE_SET_ID", f"{query_id}:{set_index}"
                        )
                    refs.append(
                        {
                            "origin": f"complete_article_sets[{set_index}]",
                            "entity_type": "B0_ARTICLE_VERSION",
                            "entity_id": entity_id,
                        }
                    )
        path_refs = evidence.get("paths", [])
        evidence_refs = evidence.get("evidence_entities", [])
        if not isinstance(path_refs, list) or not isinstance(evidence_refs, list):
            raise ComparisonError("INVALID_EVIDENCE_REFERENCES", query_id)
        for item in evidence_refs:
            if (
                not isinstance(item, dict)
                or not isinstance(item.get("entity_type"), str)
                or not isinstance(item.get("entity_id"), str)
            ):
                raise ComparisonError("INVALID_EVIDENCE_ENTITY", query_id)
            refs.append(
                {
                    "origin": "evidence_entities",
                    "entity_type": item["entity_type"],
                    "entity_id": item["entity_id"],
                }
            )
        for path_index, path in enumerate(path_refs):
            if not isinstance(path, dict):
                raise ComparisonError("INVALID_EVIDENCE_PATH", f"{query_id}:{path_index}")
            node_refs = path.get("node_refs", [])
            if not isinstance(node_refs, list):
                raise ComparisonError("INVALID_EVIDENCE_PATH_NODES", f"{query_id}:{path_index}")
            for node_index, item in enumerate(node_refs):
                if (
                    not isinstance(item, dict)
                    or not isinstance(item.get("entity_type"), str)
                    or not isinstance(item.get("entity_id"), str)
                ):
                    raise ComparisonError(
                        "INVALID_EVIDENCE_PATH_NODE", f"{query_id}:{path_index}:{node_index}"
                    )
                refs.append(
                    {
                        "origin": f"evidence_paths[{path_index}].node_refs",
                        "entity_type": item["entity_type"],
                        "entity_id": item["entity_id"],
                    }
                )
        joined_refs = []
        for ref in refs:
            kind, entity_id = ref["entity_type"], ref["entity_id"]
            if kind in {"B0_ARTICLE_VERSION", "ARTICLE_VERSION"}:
                status = (
                    "B0_ARTICLE_PRESENT" if entity_id in b0_ids else "GOLD_ARTICLE_MISSING_FROM_B0"
                )
                mapping = [entity_id] if entity_id in b0_ids else []
            elif kind == "PROVISION_VERSION":
                row = coverage_by_id.get(entity_id)
                if row is None:
                    status, mapping = "NO_SOURCE_COVERAGE_ENTRY", []
                elif entity_id not in c1_ids:
                    status, mapping = "C1_PROVISION_ID_MISSING_FROM_CURRENT_UNITS", []
                else:
                    status = row.get("status", "INVALID_COVERAGE_STATUS")
                    mapping = row.get("article_version_ids", [])
            else:
                status, mapping = (
                    ("C1_PROVISION_VERSION_PRESENT_NO_B0_ARTICLE_MAP", [])
                    if entity_id in c1_ids
                    else ("NON_PROVISION_OR_UNMAPPED_ENTITY", [])
                )
            is_gap = status not in {"B0_ARTICLE_PRESENT", "MAPPED"}
            gap_count += int(is_gap)
            joined_refs.append(
                {**ref, "coverage_status": status, "b0_article_version_ids": mapping}
            )
        joined.append(
            {
                "query_id": query_id,
                "gold_reference_count": len(refs),
                "gold_references": joined_refs,
                "evidence_path_count": len(path_refs),
                "evidence_paths": path_refs,
                "evidence_path_ids": [item.get("path_id") for item in path_refs],
                "coverage_gap_count": sum(
                    ref["coverage_status"] not in {"B0_ARTICLE_PRESENT", "MAPPED"}
                    for ref in joined_refs
                ),
                "query_impact": "NOT_ASSESSED_RETRIEVAL_RESULTS_NOT_RUN",
            }
        )
    report = {
        "schema_version": "b0-c1-coverage-join.v1",
        "status": "COMPLETE_WITH_COVERAGE_GAPS" if gap_count else "COMPLETE_NO_GOLD_MAPPING_GAPS",
        "frozen_manifest": {
            "path": manifest_path.as_posix(),
            "sha256": _file_sha256(manifest_path),
        },
        "binding_receipt": {"path": binding_path.as_posix(), "sha256": _file_sha256(binding_path)},
        "coverage_input_hashes": {key: value["sha256"] for key, value in bound_inputs.items()},
        "frozen_input_hashes": {
            name: manifest["inputs"][name]["sha256"]
            for name in ("queries", "gold", "evidence", "review_receipt")
        },
        "query_count": len(joined),
        "query_denominator_preserved": len(joined) == len(query_rows),
        "gold_reference_count": sum(row["gold_reference_count"] for row in joined),
        "coverage_gap_count": gap_count,
        "metric_status": "NOT_COMPUTED_NO_RETRIEVAL_RESULTS",
        "queries": joined,
    }
    target = Path(output_path).resolve()
    if target.exists():
        raise ComparisonError("OUTPUT_ALREADY_EXISTS", target.as_posix())
    atomic_write(target, json_bytes(report))
    return {**report, "report_path": target.as_posix(), "report_sha256": _file_sha256(target)}


def _raw_query_input(row: Mapping) -> dict:
    return {
        key: row[key]
        for key in ("question", "legal_as_of", "legal_interval", "case_facts")
        if key in row
    }


def _plan_hash(result: Mapping, query_id: str) -> str:
    plan = result.get("query_plan")
    if not isinstance(plan, dict):
        raise ComparisonError("QUERY_PLAN_MISSING", query_id)
    try:
        return query_plan_sha256(plan)
    except (TypeError, ValueError) as error:
        raise ComparisonError("QUERY_PLAN_INVALID", query_id) from error


def validate_full_c1_result(result: Mapping, *, query_id: str) -> str:
    """Từ chối seed-only và cho phép kết thúc sớm hợp lệ trong full C1."""
    if result.get("system") != "C1" or result.get("scope") != "FULL_C1_RETRIEVAL":
        raise ComparisonError("C1_FULL_PIPELINE_REQUIRED", query_id)
    stages = result.get("stages")
    if not isinstance(stages, list):
        raise ComparisonError("C1_FULL_STAGE_TRACE_MISSING", query_id)
    required_order = ["GRAPH_EXPANSION", "RERANKER", "EVIDENCE_SELECTION", "CONTEXT_PROJECTION"]
    status = result.get("status")
    end_stage = result.get("end_stage")
    early_prefixes = {
        "QUERY_COMPILER": ["QUERY_COMPILER"],
        "ELIGIBILITY": ["QUERY_COMPILER", "ELIGIBILITY"],
        "CHANNELS": ["QUERY_COMPILER", "ELIGIBILITY", "CHANNELS"],
    }
    if end_stage in early_prefixes and status in {
        "NEED_TIME_CLARIFICATION",
        "NEED_CASE_FACT_CLARIFICATION",
        "INSUFFICIENT_EVIDENCE",
    }:
        if stages != early_prefixes[end_stage] or result.get("reranked_candidates") != []:
            raise ComparisonError("C1_EARLY_EXIT_INVALID", query_id)
        return "EARLY_EXIT"
    if status in {"NEED_TIME_CLARIFICATION", "NEED_CASE_FACT_CLARIFICATION"}:
        raise ComparisonError("C1_EARLY_EXIT_INVALID", query_id)
    positions = []
    for stage in required_order:
        try:
            positions.append(stages.index(stage))
        except ValueError as error:
            raise ComparisonError("C1_FULL_STAGE_MISSING", f"{query_id}:{stage}") from error
    if positions != sorted(positions) or len(set(positions)) != len(positions):
        raise ComparisonError("C1_FULL_STAGE_ORDER_INVALID", query_id)
    packet = result.get("evidence_packet")
    if not isinstance(packet, dict) or not isinstance(packet.get("issue_packets"), list):
        raise ComparisonError("C1_EVIDENCE_PACKET_MISSING", query_id)
    context = result.get("context", result.get("selection"))
    if not isinstance(context, dict):
        raise ComparisonError("C1_CONTEXT_PROJECTION_MISSING", query_id)
    used = context.get("token_count", context.get("used_tokens"))
    budget = context.get("token_budget")
    if type(used) is not int or type(budget) is not int or used < 0 or budget <= 0 or used > budget:
        raise ComparisonError("C1_CONTEXT_BUDGET_INVALID", query_id)
    if not isinstance(result.get("reranked_candidates"), list):
        raise ComparisonError("C1_RERANKED_CANDIDATES_MISSING", query_id)
    return "FULL_RESULT"


def _validate_dense_and_reranker_models(result: Mapping, budget: int, query_id: str) -> None:
    models = result.get("models")
    if not isinstance(models, dict):
        raise ComparisonError("MODEL_BINDING_MISSING", query_id)
    dense = models.get("dense")
    reranker = models.get("reranker")
    if not isinstance(dense, dict) or (
        dense.get("name") != _B0_DENSE_NAME or dense.get("revision") != _B0_DENSE_REVISION
    ):
        raise ComparisonError("DENSE_MODEL_BINDING_MISMATCH", query_id)
    if not isinstance(reranker, dict) or (
        reranker.get("name") != _RERANKER_NAME
        or reranker.get("revision") != _RERANKER_REVISION
        or reranker.get("max_length") != 1024
        or reranker.get("batch_size") != 4
    ):
        raise ComparisonError("RERANKER_BINDING_MISMATCH", query_id)
    actual_budget = result.get("context_token_budget", models.get("context_token_budget"))
    context = result.get("context")
    if actual_budget is None and isinstance(context, dict):
        actual_budget = context.get("token_budget")
    if actual_budget != budget:
        raise ComparisonError("CONTEXT_BUDGET_MISMATCH", query_id)


def _validate_b0_response_binding(
    result: Mapping, binding: dict, budget: int, aliases_sha256: str, query_id: str
) -> None:
    if result.get("system") != "B0" or result.get("snapshot_cutoff") != binding["snapshot_cutoff"]:
        raise ComparisonError("B0_RESULT_IDENTITY_MISMATCH", query_id)
    hashes = result.get("index_input_hashes")
    if not isinstance(hashes, dict):
        raise ComparisonError("B0_RESULT_BINDING_MISSING", query_id)
    expected = {
        "logical_retrieval_units_sha256": binding["b0"]["logical_units"]["sha256"],
        "run_json_sha256": binding["b0"]["run"]["sha256"],
        "coverage_report_sha256": binding["b0"]["source_coverage"]["coverage_report_sha256"],
        "metadata_index_manifest_sha256": binding["b0"]["channels"]["metadata"]["sha256"],
        "sparse_manifest_sha256": binding["b0"]["channels"]["sparse"]["sha256"],
        "dense_manifest_sha256": binding["b0"]["channels"]["dense"]["sha256"],
    }
    if any(hashes.get(key) != value for key, value in expected.items()):
        raise ComparisonError("B0_RESULT_INDEX_BINDING_MISMATCH", query_id)
    compiler = result.get("query_compiler")
    if not isinstance(compiler, dict) or compiler.get("document_aliases_sha256") != aliases_sha256:
        raise ComparisonError("B0_DOCUMENT_ALIASES_BINDING_MISMATCH", query_id)
    _validate_dense_and_reranker_models(result, budget, query_id)
    models = result["models"]
    tokenizer = models.get("context_tokenizer")
    if not isinstance(tokenizer, dict) or (
        tokenizer.get("name") != _CONTEXT_TOKENIZER
        or tokenizer.get("revision") != _CONTEXT_TOKENIZER_REVISION
        or models.get("context_token_budget") != budget
    ):
        raise ComparisonError("B0_CONTEXT_TOKENIZER_BINDING_MISMATCH", query_id)


def _validate_c1_response_binding(
    result: Mapping,
    binding: dict,
    budget: int,
    aliases_sha256: str,
    applicability_policy: Mapping,
    query_id: str,
) -> None:
    if result.get("snapshot_cutoff") != binding["snapshot_cutoff"]:
        raise ComparisonError("C1_RESULT_SNAPSHOT_MISMATCH", query_id)
    hashes = result.get("index_input_hashes")
    if not isinstance(hashes, dict):
        raise ComparisonError("C1_RESULT_BINDING_MISSING", query_id)
    expected_manifest = binding["c1"]["manifest"]["sha256"]
    expected_units = binding["c1"]["logical_units"]["sha256"]
    if (
        hashes.get("provision_manifest_sha256") != expected_manifest
        or hashes.get("logical_retrieval_units_sha256") != expected_units
    ):
        raise ComparisonError("C1_RESULT_INDEX_BINDING_MISMATCH", query_id)
    channel_hashes = hashes.get("channel_manifests")
    if not isinstance(channel_hashes, dict):
        raise ComparisonError("C1_RESULT_CHANNEL_BINDING_MISSING", query_id)
    for channel in ("dense", "metadata", "sparse"):
        current = channel_hashes.get(channel)
        expected = binding["c1"]["channels"][channel]["manifest_sha256"]
        if not isinstance(current, dict) or current.get("manifest_sha256") != expected:
            raise ComparisonError("C1_RESULT_CHANNEL_BINDING_MISMATCH", f"{query_id}:{channel}")
    expected_graph = binding.get("c1_graph_binding")
    actual_graph = result.get("graph_binding")
    if (
        not isinstance(expected_graph, dict)
        or expected_graph.get("status") != "VERIFIED_CONTENT_QUERY_GRAPH"
        or not isinstance(actual_graph, dict)
        or actual_graph.get("graph_role") != _C1_GRAPH_ROLE
        or actual_graph.get("normative_graph_status") != "NOT_CERTIFIED"
        or actual_graph.get("logical_units_sha256") != expected_graph.get("logical_units_sha256")
        or actual_graph.get("manifest_sha256") != expected_graph.get("manifest", {}).get("sha256")
        or actual_graph.get("config_sha256") != expected_graph.get("config", {}).get("sha256")
    ):
        raise ComparisonError("C1_RESULT_GRAPH_BINDING_MISMATCH", query_id)
    compiler = result.get("query_compiler")
    if not isinstance(compiler, dict) or compiler.get("document_aliases_sha256") != aliases_sha256:
        raise ComparisonError("C1_DOCUMENT_ALIASES_BINDING_MISMATCH", query_id)
    applicability = result.get("applicability")
    expected_source = applicability_policy.get("source")
    rules_binding = applicability_policy.get("rules")
    expected_rules_hash = (
        rules_binding.get("rules_sha256") if isinstance(rules_binding, dict) else None
    )
    if (
        not isinstance(applicability, dict)
        or applicability.get("source") != expected_source
        or applicability.get("rules_sha256") != expected_rules_hash
    ):
        raise ComparisonError("C1_APPLICABILITY_POLICY_BINDING_MISMATCH", query_id)
    _validate_dense_and_reranker_models(result, budget, query_id)
    models = result["models"]
    tokenizer = models.get("context_tokenizer")
    if not isinstance(tokenizer, dict) or (
        tokenizer.get("name") != _CONTEXT_TOKENIZER
        or tokenizer.get("revision") != _CONTEXT_TOKENIZER_REVISION
    ):
        raise ComparisonError("C1_CONTEXT_TOKENIZER_BINDING_MISMATCH", query_id)


def _metric_gold(gold: Mapping) -> dict:
    keys = (
        "relevant_articles",
        "article_grades",
        "ndcg_relevance_mode",
        "complete_article_sets",
    )
    return {key: gold[key] for key in keys if key in gold}


def _ranked_b0_articles(response: Mapping, b0_ids: set[str]) -> list[dict]:
    rows = response.get("reranked_candidates")
    if not isinstance(rows, list):
        raise ComparisonError("B0_RERANKED_CANDIDATES_MISSING", "B0 response")
    ranked = []
    for rank, row in enumerate(rows, 1):
        if not isinstance(row, dict):
            raise ComparisonError("B0_CANDIDATE_INVALID", str(rank))
        entity_id = row.get("source_entity_id")
        score = row.get("reranker_score")
        if (
            entity_id not in b0_ids
            or isinstance(score, bool)
            or not isinstance(score, (int, float))
        ):
            raise ComparisonError("B0_CANDIDATE_BINDING_INVALID", str(rank))
        ranked.append(
            {
                "rank": rank,
                "score": float(score),
                "entity_type": "B0_ARTICLE_VERSION",
                "entity_id": entity_id,
                "parent_article_version_id": entity_id,
            }
        )
    return ranked


def _ranked_c1_articles(
    response: Mapping, coverage_by_source: Mapping[str, dict], c1_ids: set[str]
) -> tuple[list[dict], list[dict]]:
    rows = response.get("reranked_candidates")
    if not isinstance(rows, list):
        raise ComparisonError("C1_RERANKED_CANDIDATES_MISSING", "C1 response")
    article_scores: dict[str, float] = {}
    gaps = []
    for rank, row in enumerate(rows, 1):
        if not isinstance(row, dict):
            raise ComparisonError("C1_CANDIDATE_INVALID", str(rank))
        entity_id = row.get("source_entity_id")
        score = row.get("reranker_score")
        if (
            entity_id not in c1_ids
            or isinstance(score, bool)
            or not isinstance(score, (int, float))
        ):
            raise ComparisonError("C1_CANDIDATE_BINDING_INVALID", str(rank))
        mapping = coverage_by_source.get(entity_id)
        if mapping is None:
            gaps.append(
                {"rank": rank, "source_entity_id": entity_id, "status": "NO_SOURCE_COVERAGE_ENTRY"}
            )
            continue
        if mapping.get("status") != "MAPPED":
            gaps.append(
                {
                    "rank": rank,
                    "source_entity_id": entity_id,
                    "status": mapping.get("status", "INVALID_COVERAGE_STATUS"),
                }
            )
            continue
        targets = mapping.get("article_version_ids")
        if not isinstance(targets, list) or not targets:
            gaps.append(
                {"rank": rank, "source_entity_id": entity_id, "status": "MAPPED_WITHOUT_TARGET"}
            )
            continue
        for article_id in targets:
            article_scores[article_id] = max(
                article_scores.get(article_id, float("-inf")), float(score)
            )
    ordered = sorted(article_scores.items(), key=lambda item: (-item[1], item[0]))
    ranked = [
        {
            "rank": index,
            "score": score,
            "entity_type": "B0_ARTICLE_VERSION",
            "entity_id": article_id,
            "parent_article_version_id": article_id,
        }
        for index, (article_id, score) in enumerate(ordered, 1)
    ]
    return ranked, gaps


def _uncomputed_metric(reason: str) -> dict:
    return {"status": "NOT_COMPUTED", "value": None, "reason": reason}


def _metric_value(metrics: dict, key: str, reason: str | None = None) -> dict:
    if reason:
        return _uncomputed_metric(reason)
    return metrics.get(key, _uncomputed_metric("METRIC_NOT_RETURNED"))


def _aggregate_metrics(rows: list[dict], system: str, cutoffs: Sequence[int]) -> dict:
    keys = [f"article_recall@{cutoff}" for cutoff in cutoffs] + [
        "article_mrr@10",
        "article_ndcg@10",
    ]
    per_query = [row["metrics"][system] for row in rows]
    result = {}
    for key in keys:
        values = [entry.get(key) for entry in per_query]
        if not values or any(
            not isinstance(item, dict) or item.get("status") != "COMPUTED" for item in values
        ):
            result[key] = _uncomputed_metric("INCOMPLETE_FROZEN_QUERY_DENOMINATOR")
        else:
            result[key] = {
                "status": "COMPUTED",
                "value": sum(float(item["value"]) for item in values) / len(values),
                "aggregation": "macro_mean_over_all_frozen_queries",
                "numerator": len(values),
                "denominator": len(rows),
            }
    return result


def run_paired_retrieval(
    *,
    frozen_manifest_path: str | Path,
    coverage_join_path: str | Path,
    b0_retrieve: Callable[..., dict],
    c1_full_retrieve: Callable[..., dict],
    output_results_path: str | Path,
    output_metrics_path: str | Path,
) -> dict:
    """Chạy hai consumer trên cùng query thô; chỉ mở gold sau khi lưu retrieval."""
    results_path = Path(output_results_path).resolve()
    metrics_path = Path(output_metrics_path).resolve()
    if results_path.exists() or metrics_path.exists():
        raise ComparisonError("OUTPUT_ALREADY_EXISTS", "paired result path")
    manifest_path = Path(frozen_manifest_path).resolve()
    manifest = _read_json(manifest_path, "frozen comparison manifest")
    if manifest.get("status") != "FROZEN_HUMAN_REVIEWED_INPUTS":
        raise ComparisonError("INPUTS_NOT_FROZEN", str(manifest.get("status")))
    binding, binding_path = _load_frozen_binding(manifest_path, manifest)
    if binding.get("c1_graph_binding", {}).get("status") != "VERIFIED_CONTENT_QUERY_GRAPH":
        raise ComparisonError("C1_GRAPH_BINDING_NOT_READY", "current receipt lacks verified graph")
    join_path = Path(coverage_join_path).resolve()
    coverage_join = _read_json(join_path, "frozen coverage join")
    if coverage_join.get("frozen_manifest", {}).get("sha256") != _file_sha256(
        manifest_path
    ) or coverage_join.get("binding_receipt", {}).get("sha256") != _file_sha256(binding_path):
        raise ComparisonError("COVERAGE_JOIN_BINDING_MISMATCH", join_path.as_posix())
    if (
        coverage_join.get("status")
        not in {
            "COMPLETE_WITH_COVERAGE_GAPS",
            "COMPLETE_NO_GOLD_MAPPING_GAPS",
        }
        or coverage_join.get("query_denominator_preserved") is not True
        or coverage_join.get("query_count")
        != manifest.get("inputs", {}).get("queries", {}).get("count")
        or coverage_join.get("frozen_input_hashes")
        != {
            name: manifest.get("inputs", {}).get(name, {}).get("sha256")
            for name in ("queries", "gold", "evidence", "review_receipt")
        }
    ):
        raise ComparisonError("COVERAGE_JOIN_DENOMINATOR_OR_INPUT_MISMATCH", join_path.as_posix())
    bound_inputs = _validate_live_coverage_binding(
        binding,
        b0_coverage_path=Path(binding["b0"]["source_coverage"]["path"]),
        b0_units_path=Path(binding["b0"]["logical_units"]["path"]),
        c1_units_path=Path(binding["c1"]["logical_units"]["path"]),
    )
    if coverage_join.get("coverage_input_hashes") != {
        key: value["sha256"] for key, value in bound_inputs.items()
    }:
        raise ComparisonError("COVERAGE_JOIN_INPUT_HASH_MISMATCH", join_path.as_posix())
    input_files = manifest.get("inputs", {})
    for name in ("queries", "gold", "evidence", "review_receipt"):
        entry = input_files.get(name)
        if not isinstance(entry, dict) or _file_sha256(Path(entry["path"])) != entry.get("sha256"):
            raise ComparisonError("FROZEN_INPUT_HASH_MISMATCH", name)
    query_rows = _validate_query_rows(_read_jsonl(Path(input_files["queries"]["path"]), "queries"))
    if len(query_rows) != input_files["queries"].get("count") or [
        row["query_id"] for row in query_rows
    ] != manifest.get("query_ids"):
        raise ComparisonError("FROZEN_QUERY_DENOMINATOR_MISMATCH", manifest_path.as_posix())
    join_queries = coverage_join.get("queries")
    query_ids = [row["query_id"] for row in query_rows]
    if (
        not isinstance(join_queries, list)
        or [row.get("query_id") for row in join_queries if isinstance(row, dict)] != query_ids
    ):
        raise ComparisonError("COVERAGE_JOIN_QUERY_SET_MISMATCH", join_path.as_posix())
    records = []
    budget = manifest.get("context_token_budget")
    if not isinstance(budget, int) or isinstance(budget, bool):
        raise ComparisonError("FROZEN_MANIFEST_INVALID", "context_token_budget")
    applicability_policy, applicability_rules = _load_frozen_applicability_policy(manifest, binding)
    shared_aliases = _validate_shared_alias_binding(binding)
    if manifest.get("query_compiler", {}).get("source_sha256") != binding.get(
        "query_compiler", {}
    ).get("source_sha256"):
        raise ComparisonError("FROZEN_QUERY_COMPILER_SOURCE_MISMATCH", manifest_path.as_posix())
    b0_ids, _ = _unit_source_ids(
        Path(binding["b0"]["logical_units"]["path"]),
        required_type="PROVISION_VERSION",
        allow_repeated_source_id=True,
    )
    c1_ids, _ = _unit_source_ids(
        Path(binding["c1"]["logical_units"]["path"]), required_type="PROVISION_VERSION"
    )
    coverage_rows = _read_jsonl(Path(binding["b0"]["source_coverage"]["path"]), "coverage")
    coverage_by_source = {
        row["source_version_id"]: row
        for row in coverage_rows
        if row.get("source_membership") == "C1_P1_LOGICAL_UNITS"
    }
    gold_rows = None
    evidence_rows = None
    for query in query_rows:
        raw_input = _raw_query_input(query)
        record = {
            "query_id": query["query_id"],
            "query_plan_sha256": query["query_plan_sha256"],
            "raw_query_sha256": hashlib.sha256(json_bytes(raw_input)).hexdigest(),
            "status": "ERROR",
            "b0": None,
            "c1": None,
            "error_reason_code": None,
        }
        try:
            b0 = b0_retrieve(**raw_input, document_aliases=shared_aliases)
            c1 = c1_full_retrieve(
                **raw_input,
                document_aliases=shared_aliases,
                applicability_rules=applicability_rules,
            )
            if not isinstance(b0, dict) or not isinstance(c1, dict):
                raise ComparisonError("PIPELINE_RESULT_INVALID", query["query_id"])
            early_status = validate_full_c1_result(c1, query_id=query["query_id"])
            _validate_b0_response_binding(
                b0,
                binding,
                budget,
                manifest["shared_document_aliases"]["sha256"],
                query["query_id"],
            )
            _validate_c1_response_binding(
                c1,
                binding,
                budget,
                manifest["shared_document_aliases"]["sha256"],
                applicability_policy,
                query["query_id"],
            )
            b0_hash = _plan_hash(b0, query["query_id"])
            c1_hash = _plan_hash(c1, query["query_id"])
            expected_hash = query["query_plan_sha256"]
            if b0_hash != expected_hash or c1_hash != expected_hash or b0_hash != c1_hash:
                raise ComparisonError("FROZEN_QUERY_PLAN_MISMATCH", query["query_id"])
            record.update(status="COMPLETE", c1_exit_status=early_status, b0=b0, c1=c1)
        except Exception as error:  # noqa: BLE001 - giữ query lỗi trong mẫu số frozen
            record["error_reason_code"] = (
                error.reason_code if isinstance(error, ComparisonError) else "PIPELINE_ERROR"
            )
            record["error_message"] = str(error)
        records.append(record)
    atomic_write(results_path, jsonl_bytes(records))
    results_hash = _file_sha256(results_path)

    # Gold và evidence chỉ được nạp sau khi retrieval đã hoàn thành và được khóa hash.
    gold_rows = _read_jsonl(Path(input_files["gold"]["path"]), "gold")
    evidence_rows = _read_jsonl(Path(input_files["evidence"]["path"]), "evidence")
    gold_by_id = {row["query_id"]: row for row in gold_rows}
    evidence_by_id = {row["query_id"]: row for row in evidence_rows}
    coverage_by_query = {row["query_id"]: row for row in join_queries}
    per_query = []
    all_system_rows = []
    for record in records:
        query_id = record["query_id"]
        gold = gold_by_id[query_id]
        evidence = evidence_by_id[query_id]
        joined_case = coverage_by_query.get(query_id)
        if joined_case is None:
            raise ComparisonError("COVERAGE_JOIN_QUERY_MISSING", query_id)
        metric_gold = _metric_gold(gold)
        reason_b0 = None
        reason_c1 = None
        b0_metrics = {}
        c1_metrics = {}
        c1_candidate_gaps = []
        if record["status"] != "COMPLETE":
            reason_b0 = reason_c1 = record["error_reason_code"] or "PIPELINE_ERROR"
        elif not metric_gold.get("relevant_articles"):
            reason_b0 = reason_c1 = "MISSING_ARTICLE_GOLD"
        else:
            relevant_articles = metric_gold["relevant_articles"]
            if any(article not in b0_ids for article in relevant_articles):
                reason_b0 = reason_c1 = "GOLD_ARTICLE_MISSING_FROM_BOUND_B0"
            try:
                b0_candidates = _ranked_b0_articles(record["b0"], b0_ids)
                b0_metrics = evaluate_ranked_retrieval(
                    b0_candidates, metric_gold, manifest["cutoffs"]
                )
            except ComparisonError as error:
                reason_b0 = error.reason_code
            try:
                c1_candidates, c1_candidate_gaps = _ranked_c1_articles(
                    record["c1"], coverage_by_source, c1_ids
                )
                if c1_candidate_gaps:
                    reason_c1 = "C1_CANDIDATE_COVERAGE_GAP"
                else:
                    c1_metrics = evaluate_ranked_retrieval(
                        c1_candidates, metric_gold, manifest["cutoffs"]
                    )
            except ComparisonError as error:
                reason_c1 = error.reason_code
        metric_keys = [f"article_recall@{cutoff}" for cutoff in manifest["cutoffs"]] + [
            "article_mrr@10",
            "article_ndcg@10",
        ]
        system_metrics = {
            "B0": {
                key: _metric_value(b0_metrics.get("metrics", {}), key, reason_b0)
                for key in metric_keys
            },
            "C1": {
                key: _metric_value(c1_metrics.get("metrics", {}), key, reason_c1)
                for key in metric_keys
            },
        }
        row = {
            "query_id": query_id,
            "pipeline_status": record["status"],
            "gold_reference_coverage_gap_count": joined_case.get("coverage_gap_count", 0),
            "c1_unmapped_candidate_count": len(c1_candidate_gaps),
            "c1_unmapped_candidates": c1_candidate_gaps,
            "evidence_path_count": len(evidence.get("paths", [])),
            "metrics": system_metrics,
            "metric_notes": {
                "scope": "ARTICLE_LEVEL_ONLY",
                "provision_level_cross_system_metrics": "NOT_COMPUTED_NO_B0_PROVISION_EQUIVALENT",
                "gold_reference_gaps_preserved": True,
            },
        }
        per_query.append(row)
        all_system_rows.append({"metrics": system_metrics})
    report = {
        "schema_version": "b0-c1-metrics.v1",
        "status": "COMPUTED"
        if all(
            metric["status"] == "COMPUTED"
            for row in per_query
            for system in row["metrics"].values()
            for metric in system.values()
        )
        else "INCOMPLETE_FROZEN_QUERY_DENOMINATOR",
        "frozen_manifest_sha256": _file_sha256(manifest_path),
        "binding_receipt_sha256": _file_sha256(binding_path),
        "coverage_join_sha256": _file_sha256(join_path),
        "retrieval_results": {"path": results_path.as_posix(), "sha256": results_hash},
        "query_count": len(records),
        "query_denominator_preserved": True,
        "gold_and_evidence_loaded_after_retrieval_write": True,
        "metric_scope": "B0_ARTICLE_VS_C1_ARTICLE_VIA_EXACT_SOURCE_COVERAGE_MAP",
        "applicability_policy_binding": applicability_policy,
        "aggregates": {
            system: _aggregate_metrics(all_system_rows, system, manifest["cutoffs"])
            for system in ("B0", "C1")
        },
        "per_query": per_query,
    }
    atomic_write(metrics_path, json_bytes(report))
    return {
        **report,
        "metrics_path": metrics_path.as_posix(),
        "metrics_sha256": _file_sha256(metrics_path),
    }


def _run_cli(
    *,
    frozen_manifest_path: Path,
    coverage_join_path: Path,
    output_results_path: Path,
    output_metrics_path: Path,
    device: str | None,
) -> dict:
    manifest_path = frozen_manifest_path.resolve()
    manifest = _read_json(manifest_path, "frozen comparison manifest")
    binding, _ = _load_frozen_binding(manifest_path, manifest)
    if binding.get("c1_graph_binding", {}).get("status") != "VERIFIED_CONTENT_QUERY_GRAPH":
        raise ComparisonError("C1_GRAPH_BINDING_NOT_READY", "run cần graph binding hiện hành")
    context_budget = manifest.get("context_token_budget")
    if not isinstance(context_budget, int) or isinstance(context_budget, bool):
        raise ComparisonError("FROZEN_MANIFEST_INVALID", "context_token_budget")
    graph_binding = binding["c1_graph_binding"]
    graph_config_path = Path(graph_binding["config"]["path"])
    graph_config = _read_json(graph_config_path, "C1 full retrieval config")
    if _canonical_json_sha256(graph_config) != graph_binding["config"]["sha256"]:
        raise ComparisonError("C1_GRAPH_CONFIG_HASH_MISMATCH", graph_config_path.as_posix())
    if Path(output_results_path).exists() or Path(output_metrics_path).exists():
        raise ComparisonError("OUTPUT_ALREADY_EXISTS", "paired result path")

    from labor_law_rag.retrieval.b0_pipeline import B0Pipeline
    from labor_law_rag.retrieval.c1_pipeline import C1Pipeline

    b0 = B0Pipeline(
        binding["b0"]["index_dir"],
        device=device,
        context_token_budget=context_budget,
    )
    c1 = C1Pipeline(
        binding["c1"]["index_dir"],
        device=device,
        graph_dir=graph_binding["graph_dir"],
        graph_config=graph_config,
        context_token_budget=context_budget,
    )
    return run_paired_retrieval(
        frozen_manifest_path=manifest_path,
        coverage_join_path=coverage_join_path,
        b0_retrieve=b0.retrieve,
        c1_full_retrieve=lambda **query: c1.retrieve(mode="full", **query),
        output_results_path=output_results_path,
        output_metrics_path=output_metrics_path,
    )


def _summary_json(**values: object) -> str:
    return json.dumps(values, ensure_ascii=False, sort_keys=True, allow_nan=False)


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="command", required=True)
    binding = subparsers.add_parser("binding", help="xác minh và khóa binding hiện hành")
    binding.add_argument("--project-root", type=Path, required=True)
    binding.add_argument("--output", type=Path, required=True)
    binding.add_argument("--c1-graph-dir", type=Path)
    binding.add_argument("--c1-graph-config", type=Path)

    freeze = subparsers.add_parser("freeze", help="đóng băng query, gold, evidence và review")
    freeze.add_argument("--binding-receipt", type=Path, required=True)
    freeze.add_argument("--queries", type=Path, required=True)
    freeze.add_argument("--gold", type=Path, required=True)
    freeze.add_argument("--evidence", type=Path, required=True)
    freeze.add_argument("--review-receipt", type=Path, required=True)
    freeze.add_argument(
        "--applicability-rules",
        type=Path,
        help="rules applicability đã review để truyền riêng cho C1",
    )
    freeze.add_argument("--context-token-budget", type=int, required=True)
    freeze.add_argument("--cutoffs", type=int, nargs="+", default=[10, 50, 100])
    freeze.add_argument("--output", type=Path, required=True)

    join = subparsers.add_parser("join", help="đối soát gold và evidence với coverage đã khóa")
    join.add_argument("--frozen-manifest", type=Path, required=True)
    join.add_argument("--output", type=Path, required=True)

    run = subparsers.add_parser("run", help="chạy B0 và FULL C1 với index/model đã khóa")
    run.add_argument("--frozen-manifest", type=Path, required=True)
    run.add_argument("--coverage-join", type=Path, required=True)
    run.add_argument("--output-results", type=Path, required=True)
    run.add_argument("--output-metrics", type=Path, required=True)
    run.add_argument("--device")

    args = parser.parse_args(argv)
    try:
        if args.command == "binding":
            result = build_current_binding_receipt(
                args.project_root,
                output_path=args.output,
                c1_graph_dir=args.c1_graph_dir,
                c1_graph_config_path=args.c1_graph_config,
            )
            summary = _summary_json(
                status=result["status"],
                receipt_path=result["receipt_path"],
                receipt_sha256=result["receipt_sha256"],
                c1_graph_status=result["c1_graph_binding"]["status"],
                alias_map_sha256=result["shared_document_aliases"]["sha256"],
            )
        elif args.command == "freeze":
            result = freeze_comparison_inputs(
                binding_receipt_path=args.binding_receipt,
                query_path=args.queries,
                gold_path=args.gold,
                evidence_path=args.evidence,
                review_receipt_path=args.review_receipt,
                applicability_rules_path=args.applicability_rules,
                context_token_budget=args.context_token_budget,
                cutoffs=args.cutoffs,
                output_path=args.output,
            )
            summary = _summary_json(
                status=result["status"],
                manifest_path=result["manifest_path"],
                manifest_sha256=result["manifest_sha256"],
                query_count=result["inputs"]["queries"]["count"],
            )
        elif args.command == "join":
            manifest_path = args.frozen_manifest.resolve()
            manifest = _read_json(manifest_path, "frozen comparison manifest")
            binding_receipt, _ = _load_frozen_binding(manifest_path, manifest)
            result = join_frozen_coverage(
                frozen_manifest_path=manifest_path,
                b0_coverage_path=binding_receipt["b0"]["source_coverage"]["path"],
                b0_units_path=binding_receipt["b0"]["logical_units"]["path"],
                c1_units_path=binding_receipt["c1"]["logical_units"]["path"],
                output_path=args.output,
            )
            summary = _summary_json(
                status=result["status"],
                report_path=result["report_path"],
                report_sha256=result["report_sha256"],
                query_count=result["query_count"],
                coverage_gap_count=result["coverage_gap_count"],
                metric_status=result["metric_status"],
            )
        elif args.command == "run":
            result = _run_cli(
                frozen_manifest_path=args.frozen_manifest,
                coverage_join_path=args.coverage_join,
                output_results_path=args.output_results,
                output_metrics_path=args.output_metrics,
                device=args.device,
            )
            summary = _summary_json(
                status=result["status"],
                metrics_path=result["metrics_path"],
                metrics_sha256=result["metrics_sha256"],
                retrieval_results=result["retrieval_results"],
                query_count=result["query_count"],
                query_denominator_preserved=result["query_denominator_preserved"],
                aggregates=result["aggregates"],
            )
        else:
            raise ComparisonError("UNKNOWN_COMMAND", args.command)
    except ComparisonError as error:
        parser.error(str(error))
    print(summary)


if __name__ == "__main__":
    main()
