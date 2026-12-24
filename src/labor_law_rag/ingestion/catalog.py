"""Tạo catalog SEED và EXPANDED có lineage kiểm toán được."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import tempfile
from collections import Counter
from datetime import date
from pathlib import Path

from labor_law_rag.ingestion.acquire import _normalize_document_key

_SEED_CLUSTERS = ("HDLD_LIFECYCLE", "BHTN_TERMINATION", "BHXH_HDLD")
_EXPANDED_CLUSTERS = frozenset((*_SEED_CLUSTERS, "BOUNDARY"))
_SHA256_RE = re.compile(r"[0-9a-f]{64}")


class CatalogBuildError(ValueError):
    """Được phát sinh khi đầu vào catalog không đáp ứng schema đã khóa."""


def _required(config: dict, name: str, expected_type: type):
    value = config.get(name)
    if not isinstance(value, expected_type) or not value:
        raise CatalogBuildError(f"{name} must be a non-empty {expected_type.__name__}")
    return value


def _safe_key(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-")


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as file:
        for chunk in iter(lambda: file.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _load_json(path: str | Path, label: str) -> tuple[dict, Path]:
    resolved = Path(path)
    try:
        value = json.loads(resolved.read_text(encoding="utf-8"))
    except json.JSONDecodeError as error:
        raise CatalogBuildError(f"invalid JSON {label}: {path}") from error
    if not isinstance(value, dict):
        raise CatalogBuildError(f"{label} must be an object")
    return value, resolved


def _connect_duckdb():
    try:
        import duckdb
    except ImportError as error:
        raise CatalogBuildError(
            "DuckDB is required; install the acquisition extra: pip install -e '.[acquisition]'"
        ) from error
    return duckdb.connect()


def _validate_bootstrap(config: dict) -> tuple[Path, Path]:
    bootstrap = _required(config, "bootstrap", dict)
    manifest_path = Path(_required(bootstrap, "manifest_path", str))
    revision = _required(bootstrap, "revision", str)
    metadata_path = Path(_required(bootstrap, "metadata_path", str))
    relationships_path = Path(_required(bootstrap, "relationships_path", str))
    manifest, _ = _load_json(manifest_path, "bootstrap manifest")
    if manifest.get("revision") != revision:
        raise CatalogBuildError("bootstrap manifest revision mismatch")
    files = manifest.get("files")
    if not isinstance(files, list):
        raise CatalogBuildError("bootstrap manifest files must be an array")

    for expected_path in (metadata_path,):
        if not expected_path.is_file():
            raise CatalogBuildError(f"bootstrap file not found: {expected_path}")
        matching = [
            item
            for item in files
            if isinstance(item, dict)
            and isinstance(item.get("path"), str)
            and Path(item["path"]).resolve() == expected_path.resolve()
        ]
        if len(matching) != 1:
            raise CatalogBuildError(f"bootstrap manifest path mismatch: {expected_path}")
        entry = matching[0]
        if entry.get("bytes") != expected_path.stat().st_size:
            raise CatalogBuildError(f"bootstrap manifest bytes mismatch: {expected_path}")
        expected_sha256 = entry.get("sha256")
        if not isinstance(expected_sha256, str) or not _SHA256_RE.fullmatch(expected_sha256):
            raise CatalogBuildError(f"invalid bootstrap manifest sha256: {expected_path}")
        if _sha256(expected_path) != expected_sha256:
            raise CatalogBuildError(f"bootstrap manifest sha256 mismatch: {expected_path}")
    return metadata_path, relationships_path


def _validate_patterns(selection: dict) -> dict[str, tuple[re.Pattern, re.Pattern]]:
    cluster_patterns = _required(selection, "cluster_patterns", dict)
    if set(cluster_patterns) != set(_SEED_CLUSTERS):
        raise CatalogBuildError("selection.cluster_patterns must define exactly three clusters")
    compiled = {}
    for cluster in _SEED_CLUSTERS:
        patterns = _required(cluster_patterns, cluster, dict)
        field_pattern = _required(patterns, "field_pattern", str)
        title_pattern = _required(patterns, "title_pattern", str)
        try:
            field_regex = re.compile(field_pattern, re.IGNORECASE)
            title_regex = re.compile(title_pattern, re.IGNORECASE)
        except re.error as error:
            raise CatalogBuildError(f"invalid regex for cluster {cluster}: {error}") from error
        compiled[cluster] = (field_regex, title_regex)
    return compiled


def _validate_registry(config: dict) -> list[dict]:
    registry = _required(config, "document_registry", list)
    seen_source_ids: set[str] = set()
    seen_document_keys: set[str] = set()
    for index, item in enumerate(registry):
        if not isinstance(item, dict):
            raise CatalogBuildError(f"document_registry[{index}] must be an object")
        for field in ("document_key", "source_id", "role"):
            _required(item, field, str)
        if "fulltext_artifact_key" in item:
            _required(item, "fulltext_artifact_key", str)
        clusters = _required(item, "domain_clusters", list)
        if not all(isinstance(cluster, str) and cluster in _SEED_CLUSTERS for cluster in clusters):
            raise CatalogBuildError(f"invalid document_registry[{index}].domain_clusters")
        if item["source_id"] in seen_source_ids or item["document_key"] in seen_document_keys:
            raise CatalogBuildError("duplicate stable document registry identity")
        seen_source_ids.add(item["source_id"])
        seen_document_keys.add(item["document_key"])
    return registry


def _load_scope(path: str | Path) -> tuple[dict, Path, Path]:
    config, _ = _load_json(path, "scope config")
    if config.get("schema_version") != 2:
        raise CatalogBuildError("unsupported scope config schema_version")
    for name, expected_type in (
        ("snapshot_cutoff", str),
        ("timezone", str),
        ("evaluation_start", str),
        ("selection", dict),
        ("sources", dict),
    ):
        _required(config, name, expected_type)
    if config["timezone"] != "Asia/Ho_Chi_Minh":
        raise CatalogBuildError("scope config timezone must be Asia/Ho_Chi_Minh")
    if date.fromisoformat(config["evaluation_start"]) > date.fromisoformat(
        config["snapshot_cutoff"]
    ):
        raise CatalogBuildError("evaluation_start must not exceed snapshot_cutoff")
    _validate_registry(config)
    _validate_patterns(config["selection"])
    metadata_path, relationships_path = _validate_bootstrap(config)
    return config, metadata_path, relationships_path


def _metadata_candidates(
    config: dict, metadata_path: Path, *, audit: list[dict] | None = None
) -> list[dict]:
    selection = config["selection"]
    document_types = _required(selection, "document_types", list)
    if not all(isinstance(value, str) and value for value in document_types):
        raise CatalogBuildError("selection.document_types must be a string array")
    patterns = _validate_patterns(selection)
    nexus_patterns = {}
    for cluster, spec in selection["cluster_patterns"].items():
        if "nexus_pattern" in spec:
            pattern = _required(spec, "nexus_pattern", str)
            try:
                nexus_patterns[cluster] = re.compile(pattern, re.IGNORECASE)
            except re.error as error:
                raise CatalogBuildError(f"invalid nexus_pattern: {cluster}") from error
    raw_excluded = selection.get("excluded_source_ids", [])
    if not isinstance(raw_excluded, list) or not all(
        isinstance(value, str) and value.strip() for value in raw_excluded
    ):
        raise CatalogBuildError("selection.excluded_source_ids must be a string array")
    excluded_source_ids = set(raw_excluded)
    registry_ids = {item["source_id"] for item in config.get("document_registry", [])}
    if conflict := (registry_ids & excluded_source_ids):
        raise CatalogBuildError(
            f"excluded_source_ids contains required seed registry id: {sorted(conflict)}"
        )
    connection = _connect_duckdb()
    try:
        columns = {
            row[0]
            for row in connection.execute(
                "DESCRIBE SELECT * FROM read_parquet(?)", [metadata_path.as_posix()]
            ).fetchall()
        }
        end_value = (
            "try_strptime(cast(ngay_het_hieu_luc AS VARCHAR), '%d/%m/%Y')::DATE"
            if "ngay_het_hieu_luc" in columns
            else "NULL::DATE"
        )
        rows = connection.execute(
            f"""
            WITH metadata AS (
                SELECT *,
                    try_strptime(cast(ngay_ban_hanh AS VARCHAR), '%d/%m/%Y')::DATE AS issued,
                    {end_value} AS ended
                FROM read_parquet(?)
            )
            SELECT cast(id AS VARCHAR), cast(so_ky_hieu AS VARCHAR),
                cast(title AS VARCHAR), cast(linh_vuc AS VARCHAR), issued, ended,
                CASE
                    WHEN issued > CAST(? AS DATE) THEN 'AFTER_CUTOFF'
                    WHEN lower(trim(pham_vi)) = 'địa phương' THEN 'LOCAL_SCOPE'
                    WHEN nullif(trim(loai_van_ban), '') IS NOT NULL
                        AND trim(loai_van_ban) NOT IN (SELECT unnest(?))
                        THEN 'UNSUPPORTED_TYPE'
                    WHEN pham_vi IS NULL OR lower(trim(pham_vi))
                        NOT IN ('trung ương', 'toàn quốc') THEN 'UNKNOWN_SCOPE'
                    WHEN nullif(trim(loai_van_ban), '') IS NULL THEN 'UNKNOWN_TYPE'
                    WHEN issued IS NULL THEN 'UNKNOWN_ISSUE_DATE'
                    ELSE 'ELIGIBLE'
                END AS sql_reason
            FROM metadata
            ORDER BY try_cast(id AS BIGINT) NULLS LAST, id
            """,
            [
                metadata_path.as_posix(),
                config["snapshot_cutoff"],
                document_types,
            ],
        ).fetchall()
    finally:
        connection.close()

    candidates = []
    evaluation_start = date.fromisoformat(config["evaluation_start"])
    references = [
        (re.compile(r"(?<!\w)" + re.escape(item["document_key"]) + r"(?!\w)", re.IGNORECASE), item)
        for item in config["document_registry"]
        if "/" in item["document_key"]
    ]
    for source_id, document_key, title, field, issued, ended, sql_reason in rows:
        title, field = " ".join((title or "").split()), " ".join((field or "").split())
        matches = {}
        reference_numbers = []
        decision, reason = "REJECTED", sql_reason
        if source_id in excluded_source_ids:
            decision, reason = "REJECTED", "EXCLUDED_SOURCE_ID"
        elif sql_reason not in {"AFTER_CUTOFF", "LOCAL_SCOPE", "UNSUPPORTED_TYPE"}:
            for cluster, (field_regex, title_regex) in patterns.items():
                channels = []
                if title_regex.search(title):
                    channels.append("title")
                if field_regex.search(field):
                    channels.append("field")
                if channels:
                    matches[cluster] = channels
            for pattern, anchor in references:
                if pattern.search(title):
                    reference_numbers.append(anchor["document_key"])
                    for cluster in anchor["domain_clusters"]:
                        channels = matches.setdefault(cluster, [])
                        if "registry_reference" not in channels:
                            channels.append("registry_reference")
            if not matches:
                reason = "NO_TOPIC_SIGNAL"
            elif (
                not source_id
                or not source_id.strip()
                or not document_key
                or not document_key.strip()
            ):
                decision, reason = "REVIEW_REQUIRED", "MISSING_IDENTITY"
            elif sql_reason != "ELIGIBLE":
                decision = "REVIEW_REQUIRED"
            elif not any(
                "registry_reference" in channels
                or cluster not in nexus_patterns
                or nexus_patterns[cluster].search(title)
                for cluster, channels in matches.items()
            ):
                decision, reason = "REVIEW_REQUIRED", "TOPIC_WITHOUT_DOMAIN_NEXUS"
            else:
                decision, reason = "CANDIDATE", "TOPIC_OR_REFERENCE"
        # Metadata chỉ định tuyến thu thập; không xác minh hiệu lực pháp lý.
        if ended and issued and issued <= ended < evaluation_start:
            decision, reason = "DEFERRED", "ENDED_BEFORE_EVALUATION"
        clusters = sorted(matches)
        if audit is not None:
            audit.append(
                {
                    "source_id": source_id,
                    "document_key": document_key,
                    "decision": decision,
                    "reason": reason,
                    "sql_reason": sql_reason,
                    "matched_fields": matches,
                    "reference_numbers": reference_numbers,
                    "predates_evaluation": issued < evaluation_start if issued else None,
                    "issued_date": issued.isoformat() if issued else None,
                    "metadata_end_date": ended.isoformat() if ended else None,
                }
            )
        if decision == "CANDIDATE":
            candidates.append(
                {
                    "source_id": source_id,
                    "document_key": document_key,
                    "domain_clusters": clusters,
                    "role": "official_record_candidate",
                    "selection_reason": "scope_metadata",
                }
            )
    return candidates


def _vbpl_artifact(document: dict, api_template: str, stage: str, status: str) -> dict:
    source_id = document["source_id"]
    artifact = {
        "artifact_key": f"vbpl-{_safe_key(source_id)}-record",
        "source": "vbpl",
        "source_id": source_id,
        "document_key": document["document_key"],
        "domain_clusters": sorted(set(document["domain_clusters"])),
        "catalog_stage": stage,
        "role": document["role"],
        "selection_reason": document["selection_reason"],
        "selection_verification_status": status,
        "url": api_template.format(document_id=source_id),
        "expected_media_types": ["application/json"],
        "min_bytes": 100,
        "required_json_paths": ["success", "statusCode", "data.id", "data.docNum"],
    }
    if companion_key := document.get("fulltext_artifact_key"):
        artifact["required_companion_artifact_key"] = companion_key
    return artifact


def _write_catalog(path: str | Path, catalog: dict) -> Path:
    output = Path(path)
    output.parent.mkdir(parents=True, exist_ok=True)
    if output.exists() and not output.is_file():
        raise CatalogBuildError(f"catalog output is not a regular file: {output}")
    temporary_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            "w", encoding="utf-8", dir=output.parent, delete=False
        ) as file:
            temporary_path = Path(file.name)
            json.dump(catalog, file, ensure_ascii=False, indent=2)
            file.write("\n")
            file.flush()
            os.fsync(file.fileno())
        temporary_path.replace(output)
        temporary_path = None
    finally:
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)
    return output


def build_seed_catalog(scope_path: str | Path, output_path: str | Path) -> dict:
    """Tạo catalog SEED từ registry ổn định và metadata candidate theo cụm."""

    config, metadata_path, _ = _load_scope(scope_path)
    vbpl = config["sources"].get("vbpl")
    if not isinstance(vbpl, dict):
        raise CatalogBuildError("sources.vbpl must be an object")
    api_template = _required(vbpl, "document_api_template", str)

    documents: dict[str, dict] = {}
    discovery_decisions: list[dict] = []
    for item in _metadata_candidates(config, metadata_path, audit=discovery_decisions):
        existing = documents.get(item["source_id"])
        if existing is not None and existing["document_key"] != item["document_key"]:
            raise CatalogBuildError(f"conflicting metadata identity: {item['source_id']}")
        documents[item["source_id"]] = item
    discovered_ids = set(documents)
    deferred = {
        row["source_id"]: row
        for row in discovery_decisions
        if row["reason"] == "ENDED_BEFORE_EVALUATION"
    }
    for item in _validate_registry(config):
        if item["source_id"] in deferred:
            if _normalize_document_key(item["document_key"]) != _normalize_document_key(
                deferred[item["source_id"]]["document_key"]
            ):
                raise CatalogBuildError(f"conflicting registry identity: {item['source_id']}")
            continue
        existing = documents.get(item["source_id"])
        if existing and existing["document_key"] != item["document_key"]:
            raise CatalogBuildError(
                f"conflicting document identity for source_id {item['source_id']}"
            )
        document = {
            "source_id": item["source_id"],
            "document_key": item["document_key"],
            "domain_clusters": sorted(
                set(item["domain_clusters"]) | set(existing["domain_clusters"] if existing else [])
            ),
            "role": item["role"],
            "selection_reason": "required_seed",
        }
        if companion_key := item.get("fulltext_artifact_key"):
            document["fulltext_artifact_key"] = companion_key
        documents[item["source_id"]] = document

    artifacts = [
        _vbpl_artifact(item, api_template, "SEED", "CANDIDATE") for item in documents.values()
    ]
    static_artifacts = config.get("static_artifacts", [])
    if not isinstance(static_artifacts, list):
        raise CatalogBuildError("static_artifacts must be an array")
    static_keys: set[str] = set()
    deferred_static = []
    deferred_numbers = {
        _normalize_document_key(row["document_key"])
        for row in deferred.values()
        if isinstance(row["document_key"], str) and "/" in row["document_key"]
    }
    for index, item in enumerate(static_artifacts):
        if not isinstance(item, dict):
            raise CatalogBuildError(f"static_artifacts[{index}] must be an object")
        artifact = dict(item)
        for field in ("artifact_key", "source", "source_id", "document_key", "role"):
            _required(artifact, field, str)
        if artifact["artifact_key"] in static_keys:
            raise CatalogBuildError("duplicate static artifact_key")
        static_keys.add(artifact["artifact_key"])
        clusters = _required(artifact, "domain_clusters", list)
        if not all(isinstance(cluster, str) and cluster in _SEED_CLUSTERS for cluster in clusters):
            raise CatalogBuildError(f"invalid static_artifacts[{index}].domain_clusters")
        if (
            artifact["source"] == "vbpl"
            and artifact["source_id"] in deferred
            and _normalize_document_key(artifact["document_key"])
            != _normalize_document_key(deferred[artifact["source_id"]]["document_key"])
        ):
            raise CatalogBuildError(f"conflicting static artifact: {artifact['artifact_key']}")
        if (
            artifact["source"] == "vbpl"
            and artifact["source_id"] in deferred
            or artifact["source"] != "vbpl"
            and _normalize_document_key(artifact["document_key"]) in deferred_numbers
        ):
            deferred_static.append(
                {
                    "artifact_key": artifact["artifact_key"],
                    "document_key": artifact["document_key"],
                    "reason": "ENDED_BEFORE_EVALUATION",
                }
            )
            continue
        artifact |= {
            "domain_clusters": sorted(set(clusters)),
            "catalog_stage": "SEED",
            "selection_reason": artifact.get("selection_reason", "static_seed"),
            "selection_verification_status": "CANDIDATE",
        }
        existing = next(
            (row for row in artifacts if row["artifact_key"] == artifact["artifact_key"]), None
        )
        if existing is not None:
            if any(
                existing[key] != artifact[key]
                for key in ("source", "source_id", "document_key", "url")
            ):
                raise CatalogBuildError(f"conflicting static artifact: {artifact['artifact_key']}")
            artifact["domain_clusters"] = sorted(
                set(existing["domain_clusters"]) | set(artifact["domain_clusters"])
            )
            existing.update(artifact)
        else:
            artifacts.append(artifact)
    artifacts.sort(key=lambda item: item["artifact_key"])
    if len({item["artifact_key"] for item in artifacts}) != len(artifacts):
        raise CatalogBuildError("duplicate artifact_key in seed catalog")

    catalog = {
        "schema_version": 2,
        "catalog_stage": "SEED",
        "snapshot_cutoff": config["snapshot_cutoff"],
        "evaluation_start": config["evaluation_start"],
        "catalog_lineage": {
            "scope_config_sha256": _sha256(Path(scope_path)),
            "builder_code_sha256": _sha256(Path(__file__)),
            "parent_catalog_sha256": None,
            "verified_relation_queue_sha256": None,
        },
        "sources": config["sources"],
        "artifacts": artifacts,
    }
    report_path = Path(output_path).with_suffix(".discovery.json")
    registry_ids = {item["source_id"] for item in config["document_registry"]}
    _write_catalog(
        report_path,
        {
            "schema_version": 1,
            "snapshot_cutoff": config["snapshot_cutoff"],
            "scope_config_sha256": catalog["catalog_lineage"]["scope_config_sha256"],
            "bootstrap_revision": config["bootstrap"]["revision"],
            "metadata_sha256": _sha256(metadata_path),
            "metadata_rows": len(discovery_decisions),
            "evaluation_start": config["evaluation_start"],
            "deferred_static_artifacts": deferred_static,
            "decision_counts": dict(Counter(row["decision"] for row in discovery_decisions)),
            "sql_reason_counts": dict(Counter(row["sql_reason"] for row in discovery_decisions)),
            "registry_overlap": len(discovered_ids & registry_ids),
            "registry_only_ids": sorted(registry_ids - discovered_ids),
            "new_discovery_ids": sorted(discovered_ids - registry_ids),
            "decisions": discovery_decisions,
        },
    )
    catalog["discovery_report"] = {"file": report_path.name, "sha256": _sha256(report_path)}
    output = _write_catalog(output_path, catalog)
    return {
        "status": "BUILT",
        "output": output.as_posix(),
        "vbpl_documents": len(documents),
        "static_artifacts": len(static_artifacts) - len(deferred_static),
        "artifacts": len(artifacts),
    }


def _load_seed_catalog(path: str | Path) -> tuple[dict, Path]:
    catalog, resolved = _load_json(path, "seed catalog")
    if catalog.get("schema_version") != 2 or catalog.get("catalog_stage") != "SEED":
        raise CatalogBuildError("parent catalog must be a schema v2 SEED catalog")
    _required(catalog, "snapshot_cutoff", str)
    sources = _required(catalog, "sources", dict)
    artifacts = _required(catalog, "artifacts", list)
    lineage = _required(catalog, "catalog_lineage", dict)
    scope_hash = lineage.get("scope_config_sha256")
    if not isinstance(scope_hash, str) or not _SHA256_RE.fullmatch(scope_hash):
        raise CatalogBuildError("invalid scope_config_sha256 in seed catalog")
    artifact_keys = set()
    for index, artifact in enumerate(artifacts):
        if not isinstance(artifact, dict):
            raise CatalogBuildError(f"seed catalog artifact {index} must be an object")
        for field in (
            "artifact_key",
            "source",
            "source_id",
            "document_key",
            "role",
            "selection_reason",
        ):
            try:
                _required(artifact, field, str)
            except CatalogBuildError as error:
                raise CatalogBuildError(
                    f"invalid seed catalog artifact {index}: {error}"
                ) from error
        if artifact["source"] not in sources:
            raise CatalogBuildError(f"invalid seed catalog artifact {index}: unknown source")
        if (
            artifact.get("catalog_stage") != "SEED"
            or artifact.get("selection_verification_status") != "CANDIDATE"
        ):
            raise CatalogBuildError(f"invalid seed catalog artifact {index}: stage/status mismatch")
        clusters = artifact.get("domain_clusters")
        if (
            not isinstance(clusters, list)
            or not clusters
            or not all(
                isinstance(cluster, str) and cluster in _SEED_CLUSTERS for cluster in clusters
            )
        ):
            raise CatalogBuildError(f"invalid seed catalog artifact {index}: domain_clusters")
        if artifact["artifact_key"] in artifact_keys:
            raise CatalogBuildError("duplicate seed catalog artifact_key")
        artifact_keys.add(artifact["artifact_key"])
    return catalog, resolved


def _load_relation_queue(
    path: str | Path, snapshot_cutoff: str, source_catalog_sha256: str
) -> tuple[dict, Path]:
    queue, resolved = _load_json(path, "verified relation queue")
    if queue.get("schema_version") != 1:
        raise CatalogBuildError("unsupported verified relation queue schema_version")
    if queue.get("snapshot_cutoff") != snapshot_cutoff:
        raise CatalogBuildError("verified relation queue snapshot_cutoff mismatch")
    queue_catalog_sha256 = queue.get("source_catalog_sha256")
    if not isinstance(queue_catalog_sha256, str) or not _SHA256_RE.fullmatch(queue_catalog_sha256):
        raise CatalogBuildError("verified relation queue source_catalog_sha256 is invalid")
    if queue_catalog_sha256 != source_catalog_sha256:
        raise CatalogBuildError("verified relation queue source_catalog_sha256 mismatch")
    relations = queue.get("relations")
    if not isinstance(relations, list):
        raise CatalogBuildError("verified relation queue relations must be an array")
    required_strings = (
        "relation_id",
        "relation_type",
        "source_document_key",
        "source_id",
        "target_document_key",
        "target_source_id",
        "verification_status",
    )
    for index, relation in enumerate(relations):
        if not isinstance(relation, dict):
            raise CatalogBuildError(f"relations[{index}] must be an object")
        for field in required_strings:
            if not isinstance(relation.get(field), str):
                raise CatalogBuildError(f"relations[{index}].{field} must be a string")
        clusters = relation.get("domain_clusters")
        if not isinstance(clusters, list) or not all(isinstance(item, str) for item in clusters):
            raise CatalogBuildError(f"relations[{index}].domain_clusters must be a string array")
        if not isinstance(relation.get("required_for_domain"), bool):
            raise CatalogBuildError(f"relations[{index}].required_for_domain must be a boolean")
        span = relation.get("source_span")
        if span is not None:
            if not isinstance(span, dict):
                raise CatalogBuildError(f"relations[{index}].source_span must be an object")
            for field in ("artifact_id", "locator", "text"):
                if not isinstance(span.get(field), str):
                    raise CatalogBuildError(
                        f"relations[{index}].source_span.{field} must be a string"
                    )
    return queue, resolved


def _eligible_relation(relation: dict, seed_identities: set[tuple[str, str]]) -> bool:
    return (
        relation["verification_status"] in {"CANDIDATE", "VERIFIED"}
        and relation["required_for_domain"] is True
        and any(
            (relation[id_field], _normalize_document_key(relation[key_field])) in seed_identities
            for id_field, key_field in (
                ("source_id", "source_document_key"),
                ("target_source_id", "target_document_key"),
            )
        )
        and all(
            relation[field].strip()
            for field in (
                "relation_id",
                "relation_type",
                "source_id",
                "source_document_key",
                "target_source_id",
                "target_document_key",
            )
        )
        and bool(relation["domain_clusters"])
        and all(cluster in _EXPANDED_CLUSTERS for cluster in relation["domain_clusters"])
    )


def build_expanded_catalog(
    seed_catalog_path: str | Path,
    verified_relation_queue_path: str | Path,
    output_path: str | Path,
) -> dict:
    """Chọn nguồn dependency một hop; không nâng nhãn xác minh quan hệ pháp lý."""

    seed, seed_path = _load_seed_catalog(seed_catalog_path)
    queue, queue_path = _load_relation_queue(
        verified_relation_queue_path,
        seed["snapshot_cutoff"],
        _sha256(seed_path),
    )
    vbpl = seed["sources"].get("vbpl")
    if not isinstance(vbpl, dict):
        raise CatalogBuildError("sources.vbpl must be an object")
    api_template = _required(vbpl, "document_api_template", str)

    artifacts = {}
    seed_identities = set()
    for item in seed["artifacts"]:
        if not isinstance(item, dict):
            raise CatalogBuildError("seed catalog artifact must be an object")
        artifact = dict(item)
        artifact["catalog_stage"] = "EXPANDED"
        artifact["selection_verification_status"] = "VERIFIED"
        artifacts[artifact["artifact_key"]] = artifact
        if artifact["source"] == "vbpl":
            seed_identities.add(
                (artifact["source_id"], _normalize_document_key(artifact["document_key"]))
            )

    added = 0
    for relation in queue["relations"]:
        if not _eligible_relation(relation, seed_identities):
            continue
        incoming = (
            relation["source_id"],
            _normalize_document_key(relation["source_document_key"]),
        ) not in seed_identities
        source_id = relation["source_id"] if incoming else relation["target_source_id"]
        document_key = (
            relation["source_document_key"] if incoming else relation["target_document_key"]
        )
        artifact_key = f"vbpl-{_safe_key(source_id)}-record"
        if artifact_key in artifacts:
            existing = artifacts[artifact_key]
            if (
                existing["source"] != "vbpl"
                or existing["source_id"] != source_id
                or _normalize_document_key(existing["document_key"])
                != _normalize_document_key(document_key)
            ):
                raise CatalogBuildError(
                    f"relation {relation['relation_id']}: conflicting target identity for {source_id}"
                )
            existing["domain_clusters"] = sorted(
                set(existing.get("domain_clusters", [])) | set(relation["domain_clusters"])
            )
            existing["selection_verification_status"] = "VERIFIED"
            existing.setdefault("collection_dependencies", []).append(dict(relation))
            continue
        artifacts[artifact_key] = _vbpl_artifact(
            {
                "source_id": source_id,
                "document_key": document_key,
                "domain_clusters": relation["domain_clusters"],
                "role": "official_relation_target",
                "selection_reason": (
                    "verified_relation"
                    if relation["verification_status"] == "VERIFIED"
                    else "relation_candidate"
                ),
            },
            api_template,
            "EXPANDED",
            "VERIFIED",
        )
        artifacts[artifact_key]["related_via"] = relation["relation_type"]
        artifacts[artifact_key]["collection_dependencies"] = [dict(relation)]
        added += 1

    catalog = {
        "schema_version": 2,
        "catalog_stage": "EXPANDED",
        "snapshot_cutoff": seed["snapshot_cutoff"],
        **({"evaluation_start": seed["evaluation_start"]} if "evaluation_start" in seed else {}),
        "catalog_lineage": {
            "scope_config_sha256": seed["catalog_lineage"]["scope_config_sha256"],
            "builder_code_sha256": _sha256(Path(__file__)),
            "parent_catalog_sha256": _sha256(seed_path),
            "verified_relation_queue_sha256": _sha256(queue_path),
        },
        "sources": seed["sources"],
        "artifacts": sorted(artifacts.values(), key=lambda item: item["artifact_key"]),
    }
    output = _write_catalog(output_path, catalog)
    return {
        "status": "BUILT",
        "output": output.as_posix(),
        "seed_artifacts": len(seed["artifacts"]),
        "added_relation_artifacts": added,
        "artifacts": len(artifacts),
    }


def build_catalog(scope_path: str | Path, output_path: str | Path) -> dict:
    """Alias trực tiếp cho bước SEED; không giữ behavior catalog v1."""

    return build_seed_catalog(scope_path, output_path)


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="command", required=True)
    seed = subparsers.add_parser("seed")
    seed.add_argument("scope")
    seed.add_argument("output")
    expand = subparsers.add_parser("expand")
    expand.add_argument("seed_catalog")
    expand.add_argument("verified_relation_queue")
    expand.add_argument("output")
    args = parser.parse_args(argv)
    try:
        if args.command == "seed":
            result = build_seed_catalog(args.scope, args.output)
        else:
            result = build_expanded_catalog(
                args.seed_catalog, args.verified_relation_queue, args.output
            )
    except (OSError, ValueError) as error:
        parser.exit(1, f"error: {error}\n")
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
