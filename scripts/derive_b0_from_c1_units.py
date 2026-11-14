"""Dẫn xuất corpus B0 từ đơn vị cấp Điều của C1 để B0 và C1 cùng một nguồn nội dung.

B0 hiện hành dựng từ phạm vi domain scope (`build_b0_articles`) nên khác tập Điều-version của C1. Script này lấy
mọi PROVISION_VERSION cấp Điều của `logical_retrieval_units.jsonl` (C1), chia cửa sổ theo từ bằng đúng hàm của
`b0_units` và ghi `logical_retrieval_units.jsonl`, `coverage_report.json`, `run.json` theo khuôn B0 hiện hành.
`run.json` gắn cùng `logical_units_run_id` và sha units với C1 để qua kiểm tra nhất quán B0/C1 của `corpus/export.py`.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import uuid
from pathlib import Path

from labor_law_rag.chunking.b0_units import (
    _WINDOW_OVERLAP,
    _WINDOW_WORDS,
    _json_line,
    _stable_id,
    _window_slices,
)
from labor_law_rag.indexing.metadata import _load_verified_run, _parse_header, _sha256

_DOCUMENT = "[DOCUMENT] "


class DeriveB0Error(ValueError):
    """Lỗi đầu vào hoặc đầu ra khi dẫn xuất B0 từ C1."""


def _b0_rows(unit: dict, snapshot: str) -> list[dict]:
    """Các cửa sổ B0 của một đơn vị C1 cấp Điều; `[]` nếu đơn vị không phải Điều-version."""
    if unit.get("unit_type") != "PROVISION_VERSION":
        return []
    _, _, structure = _parse_header(unit["context_header"])
    path = structure["path"]
    if not path or not path[-1].startswith("ARTICLE:"):
        return []
    label = next(
        line[len(_DOCUMENT) :]
        for line in unit["context_header"].splitlines()
        if line.startswith(_DOCUMENT)
    )
    header = f"{_DOCUMENT}{label}\n[STRUCTURE] {path[-1]}"
    total_words = len(unit["text_raw"].split())
    rows = []
    for index, window in enumerate(_window_slices(unit["text_raw"])):
        retrieval_text = f"{header}\n[TEXT] {window['text']}"
        rows.append(
            {
                "unit_id": _stable_id(
                    "b0-window",
                    unit["source_entity_id"],
                    index,
                    window["word_start"],
                    window["word_end"],
                    hashlib.sha256(window["text"].encode("utf-8")).hexdigest(),
                ),
                "snapshot_cutoff": snapshot,
                "version_id": unit["source_entity_id"],
                "source_entity_type": "PROVISION_VERSION",
                "source_entity_id": unit["source_entity_id"],
                "unit_type": "PROVISION_VERSION",
                "context_header": header,
                "text_raw": window["text"],
                "retrieval_text": retrieval_text,
                "content_hash": hashlib.sha256(retrieval_text.encode("utf-8")).hexdigest(),
                "verification_status": "B0_SOURCE_BOUND_CONTENT",
                "normative_retrieval_eligible": False,
                "provenance": unit["provenance"],
                "temporal": {},
                "window_index": index,
                "word_start": window["word_start"],
                "word_end": window["word_end"],
                "total_words": total_words,
            }
        )
    return rows


def derive_b0_from_c1_units(logical_units_dir: str | Path, output_dir: str | Path) -> dict:
    units_path = Path(logical_units_dir) / "logical_retrieval_units.jsonl"
    output = Path(output_dir)
    if output.resolve().parts.count("expand") != 1:
        raise DeriveB0Error(f"namespace của output phải là expand: {output}")
    if output.exists() and any(output.iterdir()):
        raise DeriveB0Error(f"output đã tồn tại và không rỗng, không ghi đè: {output}")
    try:
        run, snapshot, units_sha = _load_verified_run(units_path)
    except ValueError as error:
        raise DeriveB0Error(str(error)) from error
    catalog_sha = run.get("catalog_sha256")
    logical_run_id = run.get("logical_units_run_id")
    source_manifest_sha = (run.get("inputs") or {}).get("source_manifest.json")
    if (
        not isinstance(catalog_sha, str)
        or not isinstance(logical_run_id, str)
        or not isinstance(source_manifest_sha, str)
    ):
        raise DeriveB0Error(
            "run.json của C1 thiếu catalog_sha256, logical_units_run_id hoặc inputs.source_manifest.json"
        )

    output.mkdir(parents=True, exist_ok=True)
    article_ids, windows, source_versions = set(), 0, 0
    with (
        (units_path).open(encoding="utf-8") as source,
        (output / "logical_retrieval_units.jsonl").open("w", encoding="utf-8") as target,
    ):
        for line in source:
            unit = json.loads(line)
            source_versions += unit.get("unit_type") == "PROVISION_VERSION"
            for row in _b0_rows(unit, snapshot):
                target.write(_json_line(row))
                article_ids.add(row["source_entity_id"])
                windows += 1
    counts = {
        "logical_source_versions": source_versions,
        "article_versions": len(article_ids),
        "retrieval_windows": windows,
        "source_versions_outside_article_scope": source_versions - len(article_ids),
        "blocker_count": 0,
    }
    report = {
        "schema_version": 1,
        "status": "SUCCEEDED",
        "snapshot_cutoff": snapshot,
        "derivation": {
            "basis": "C1_ARTICLE_LEVEL_PROVISION_VERSIONS",
            "c1_logical_units_run_id": logical_run_id,
            "c1_logical_retrieval_units_sha256": units_sha,
            "temporal_eligibility_filter_applied": False,
            "graph_expansion_applied": False,
        },
        "counts": counts,
    }
    (output / "coverage_report.json").write_text(_json_line(report), encoding="utf-8")
    run_out = {
        "schema_version": 2,
        "logical_units_run_id": logical_run_id,
        "b0_article_run_id": str(
            uuid.uuid5(uuid.NAMESPACE_URL, f"{units_sha}:{_WINDOW_WORDS}:{_WINDOW_OVERLAP}")
        ),
        "status": "SUCCEEDED",
        "snapshot_cutoff": snapshot,
        "catalog_sha256": catalog_sha,
        "inputs": {
            "catalog.json": catalog_sha,
            "logical_retrieval_units.jsonl": units_sha,
            "source_manifest.json": source_manifest_sha,
        },
        "counts": counts,
        "window_words": _WINDOW_WORDS,
        "window_overlap_words": _WINDOW_OVERLAP,
        "output_sha256": {
            name: _sha256(output / name)
            for name in ("logical_retrieval_units.jsonl", "coverage_report.json")
        },
    }
    (output / "run.json").write_text(_json_line(run_out), encoding="utf-8")
    return run_out


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("logical_units_dir", help="thư mục logical_units của C1 (có run.json)")
    parser.add_argument("output_dir", help="thư mục b0_articles mới, namespace expand")
    args = parser.parse_args(argv)
    try:
        result = derive_b0_from_c1_units(args.logical_units_dir, args.output_dir)
    except (OSError, ValueError) as error:
        parser.exit(1, f"error: {error}\n")
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
