"""Tạo danh mục thu thập nguồn chính thức có thể kiểm toán từ ảnh chụp khởi tạo."""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path


class CatalogBuildError(ValueError):
    """Được phát sinh khi cấu hình phạm vi hoặc ảnh chụp khởi tạo không hợp lệ."""


def _required(config: dict, name: str, expected_type: type):
    value = config.get(name)
    if not isinstance(value, expected_type) or not value:
        raise CatalogBuildError(f"{name} must be a non-empty {expected_type.__name__}")
    return value


def _safe_key(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-")


def _load_config(path: str | Path) -> dict:
    try:
        config = json.loads(Path(path).read_text(encoding="utf-8"))
    except json.JSONDecodeError as error:
        raise CatalogBuildError(f"invalid JSON scope config: {path}") from error
    if config.get("schema_version") != 1:
        raise CatalogBuildError("unsupported scope config schema_version")
    for name, expected_type in (
        ("snapshot_cutoff", str),
        ("evaluation_start", str),
        ("bootstrap", dict),
        ("selection", dict),
        ("sources", dict),
    ):
        _required(config, name, expected_type)
    return config


def _connect_duckdb():
    try:
        import duckdb
    except ImportError as error:
        raise CatalogBuildError(
            "DuckDB is required; install the acquisition extra: pip install -e '.[acquisition]'"
        ) from error
    return duckdb.connect()


def _select_documents(config: dict) -> list[dict]:
    bootstrap = config["bootstrap"]
    metadata_path = Path(_required(bootstrap, "metadata_path", str))
    relationships_path = Path(_required(bootstrap, "relationships_path", str))
    for path in (metadata_path, relationships_path):
        if not path.is_file():
            raise CatalogBuildError(f"bootstrap file not found: {path}")

    selection = config["selection"]
    seed_ids = [str(value) for value in _required(selection, "seed_ids", list)]
    candidate_seed_ids = selection.get("candidate_seed_ids", [])
    if not isinstance(candidate_seed_ids, list) or not all(
        isinstance(value, (str, int)) for value in candidate_seed_ids
    ):
        raise CatalogBuildError("selection.candidate_seed_ids must be an array of IDs")
    candidate_seed_ids = [str(value) for value in candidate_seed_ids]
    if set(seed_ids) & set(candidate_seed_ids):
        raise CatalogBuildError("required and candidate seed IDs must not overlap")
    document_types = _required(selection, "document_types", list)
    relation_types = _required(selection, "relation_types", list)
    field_pattern = _required(selection, "field_pattern", str)
    title_pattern = _required(selection, "title_pattern", str)

    connection = _connect_duckdb()
    connection.execute("CREATE TEMP TABLE seed_ids(id VARCHAR)")
    connection.executemany("INSERT INTO seed_ids VALUES (?)", [(value,) for value in seed_ids])
    connection.execute("CREATE TEMP TABLE candidate_seed_ids(id VARCHAR)")
    if candidate_seed_ids:
        connection.executemany(
            "INSERT INTO candidate_seed_ids VALUES (?)", [(value,) for value in candidate_seed_ids]
        )
    connection.execute("CREATE TEMP TABLE document_types(value VARCHAR)")
    connection.executemany(
        "INSERT INTO document_types VALUES (?)", [(value,) for value in document_types]
    )
    connection.execute("CREATE TEMP TABLE relation_types(value VARCHAR)")
    connection.executemany(
        "INSERT INTO relation_types VALUES (?)", [(value,) for value in relation_types]
    )

    query = """
        WITH RECURSIVE issued_documents AS (
            SELECT m.*
            FROM read_parquet(?) AS m
            WHERE try_strptime(cast(m.ngay_ban_hanh AS VARCHAR), '%d/%m/%Y')
                  <= CAST(? AS DATE)
        ),
        cutoff_documents AS (
            SELECT *
            FROM issued_documents
            WHERE pham_vi IN ('Trung ương', 'Toàn quốc')
              AND loai_van_ban IN (SELECT value FROM document_types)
        ),
        eligible AS (
            SELECT *
            FROM cutoff_documents
            WHERE coalesce(
                    try_strptime(cast(ngay_het_hieu_luc AS VARCHAR), '%d/%m/%Y'),
                    DATE '9999-12-31'
                  ) >= CAST(? AS DATE)
        ),
        scope_matches AS (
            SELECT m.id, 'scope_metadata' AS selection_reason, NULL AS related_via
            FROM eligible AS m
            WHERE (
                    regexp_matches(lower(coalesce(m.linh_vuc, '')), ?)
                    OR regexp_matches(lower(coalesce(m.title, '')), ?)
                  )
        ),
        seeds AS (
            SELECT m.id, 'required_seed' AS selection_reason, NULL AS related_via
            FROM issued_documents AS m
            JOIN seed_ids AS s USING (id)
        ),
        candidate_seeds AS (
            SELECT m.id, 'candidate_seed' AS selection_reason, NULL AS related_via
            FROM issued_documents AS m
            JOIN candidate_seed_ids AS s USING (id)
        ),
        core AS (
            SELECT * FROM scope_matches
            UNION ALL
            SELECT * FROM seeds
            UNION ALL
            SELECT * FROM candidate_seeds
        ),
        edges AS (
            SELECT r.doc_id, r.other_doc_id, r.relationship
            FROM read_parquet(?) AS r
            JOIN relation_types AS allowed ON allowed.value = r.relationship
        ),
        closure(id) AS (
            SELECT DISTINCT id FROM core
            UNION
            SELECT CASE WHEN e.doc_id = c.id THEN e.other_doc_id ELSE e.doc_id END
            FROM closure AS c
            JOIN edges AS e ON e.doc_id = c.id OR e.other_doc_id = c.id
            JOIN eligible AS m
              ON m.id = CASE WHEN e.doc_id = c.id THEN e.other_doc_id ELSE e.doc_id END
        ),
        related AS (
            SELECT
                c.id,
                'relation_candidate' AS selection_reason,
                string_agg(DISTINCT e.relationship, ' | ' ORDER BY e.relationship) AS related_via
            FROM closure AS c
            JOIN edges AS e ON e.doc_id = c.id OR e.other_doc_id = c.id
            JOIN closure AS neighbor
              ON neighbor.id = CASE WHEN e.doc_id = c.id THEN e.other_doc_id ELSE e.doc_id END
            WHERE c.id NOT IN (SELECT id FROM core)
            GROUP BY c.id
        ),
        ranked AS (
            SELECT *, row_number() OVER (
                PARTITION BY id
                ORDER BY CASE selection_reason
                    WHEN 'required_seed' THEN 0
                    WHEN 'scope_metadata' THEN 1
                    WHEN 'candidate_seed' THEN 2
                    ELSE 3
                END
            ) AS priority
            FROM (
                SELECT * FROM core
                UNION ALL
                SELECT * FROM related
            )
        )
        SELECT
            m.id,
            m.so_ky_hieu,
            m.title,
            m.loai_van_ban,
            ranked.selection_reason,
            ranked.related_via
        FROM ranked
        JOIN read_parquet(?) AS m USING (id)
        WHERE ranked.priority = 1
        ORDER BY try_cast(m.id AS BIGINT) NULLS LAST, m.id
    """
    parameters = [
        metadata_path.as_posix(),
        config["snapshot_cutoff"],
        config["evaluation_start"],
        field_pattern,
        title_pattern,
        relationships_path.as_posix(),
        metadata_path.as_posix(),
    ]
    columns = [item[0] for item in connection.execute(query, parameters).description]
    return [dict(zip(columns, row, strict=True)) for row in connection.fetchall()]


def build_catalog(scope_path: str | Path, output_path: str | Path) -> dict:
    config = _load_config(scope_path)
    documents = _select_documents(config)
    unavailable_ids = config["selection"].get("vbpl_api_unavailable_ids", [])
    if not isinstance(unavailable_ids, list) or not all(
        isinstance(value, (str, int)) for value in unavailable_ids
    ):
        raise CatalogBuildError("selection.vbpl_api_unavailable_ids must be an array of IDs")
    unavailable_ids = {str(value) for value in unavailable_ids}
    documents = [item for item in documents if str(item["id"]) not in unavailable_ids]
    vbpl = config["sources"].get("vbpl")
    if not isinstance(vbpl, dict):
        raise CatalogBuildError("sources.vbpl must be an object")
    api_template = _required(vbpl, "document_api_template", str)

    artifacts = []
    for document in documents:
        document_id = str(document["id"])
        artifact = {
            "artifact_key": f"vbpl-{_safe_key(document_id)}-record",
            "source": "vbpl",
            "document_key": document["so_ky_hieu"] or document_id,
            "role": "official_record_with_fulltext",
            "selection_reason": document["selection_reason"],
            "selection_verification_status": "CANDIDATE",
            "url": api_template.format(document_id=document_id),
            "expected_media_types": ["application/json"],
            "min_bytes": 100,
            "required_json_paths": ["success", "statusCode", "data.id", "data.title"],
        }
        if document["related_via"]:
            artifact["related_via"] = document["related_via"]
        artifacts.append(artifact)

    artifacts.extend(config.get("static_artifacts", []))
    catalog = {
        "schema_version": 1,
        "snapshot_cutoff": config["snapshot_cutoff"],
        "selection_provenance": {
            "scope_config": Path(scope_path).as_posix(),
            "bootstrap_manifest": config["bootstrap"].get("manifest_path"),
            "bootstrap_revision": config["bootstrap"].get("revision"),
            "selected_vbpl_documents": len(documents),
            "vbpl_api_unavailable_ids": sorted(unavailable_ids),
            "selection_policy": (
                "scope metadata plus required and curated candidate seeds plus "
                "bidirectional fixed-point legal relation candidates"
            ),
            "verification_status": "CANDIDATE_ONLY",
            "normative_gold_eligible": False,
        },
        "sources": {
            name: {key: value for key, value in policy.items() if key != "document_api_template"}
            for name, policy in config["sources"].items()
        },
        "artifacts": artifacts,
    }
    output = Path(output_path)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(catalog, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return {
        "status": "BUILT",
        "output": output.as_posix(),
        "vbpl_documents": len(documents),
        "static_artifacts": len(config.get("static_artifacts", [])),
        "artifacts": len(artifacts),
    }


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("scope")
    parser.add_argument("output")
    args = parser.parse_args(argv)
    try:
        result = build_catalog(args.scope, args.output)
    except (OSError, ValueError) as error:
        parser.exit(1, f"error: {error}\n")
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
