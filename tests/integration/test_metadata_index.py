import hashlib
import json
from pathlib import Path

import pytest

from labor_law_rag.indexing.metadata import MetadataIndexError, build_metadata_index


def _write_json(path: Path, value: object) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False) + "\n", encoding="utf-8")
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _write_units(path: Path, rows: list[dict]) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows),
        encoding="utf-8",
    )
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _unit(unit_id: str, header: str, *, unit_type: str = "PROVISION_VERSION") -> dict:
    retrieval_text = f"{header}\n[TEXT] Nội dung"
    return {
        "unit_id": unit_id,
        "snapshot_cutoff": "2026-09-04",
        "source_entity_type": unit_type,
        "source_entity_id": f"entity-{unit_id}",
        "unit_type": unit_type,
        "context_header": header,
        "text_raw": "Nội dung",
        "retrieval_text": retrieval_text,
        "content_hash": hashlib.sha256(retrieval_text.encode("utf-8")).hexdigest(),
        "verification_status": "VERIFIED",
        "normative_retrieval_eligible": True,
        "normative_gold_eligible": False,
        "provenance": {"artifact_id": "artifact-1", "source_locator": "$.data"},
        "temporal": {"legal_interval": {"valid_from": "2026-01-01"}},
    }


def _fixture(tmp_path: Path) -> tuple[Path, Path, Path, list[dict]]:
    units_path = (
        tmp_path
        / "data/processed/expand/2026-09-04/offline/logical_units"
        / "logical_retrieval_units.jsonl"
    )
    catalog_path = tmp_path / "data/processed/expand/2026-09-04/offline/catalog" / "expanded.json"
    output_dir = tmp_path / "artifacts" / "indexes" / "expand" / "2026-09-04" / "metadata"
    rows = [
        _unit(
            "unit-b",
            "[DOCUMENT] 45/2013/NĐ-CP — Nghị định mẫu\n[STRUCTURE] ARTICLE:10 > CLAUSE:2 > POINT:a\n[UNIT_TYPE] PROVISION_VERSION",
        ),
        _unit(
            "unit-a",
            "[SOURCE] 45/2013/NĐ-CP — Nghị định mẫu\n[TARGET] 12/2020/TT-BLĐTBXH — Thông tư mẫu\n[UNIT_TYPE] RELATION_SUMMARY",
            unit_type="RELATION_SUMMARY",
        ),
    ]
    units_sha = _write_units(units_path, rows)
    catalog_sha = _write_json(catalog_path, {"schema_version": 2, "snapshot_cutoff": "2026-09-04"})
    _write_json(
        units_path.parent / "run.json",
        {
            "schema_version": 2,
            "status": "SUCCEEDED",
            "snapshot_cutoff": "2026-09-04",
            "catalog_sha256": catalog_sha,
            "output_sha256": {"logical_retrieval_units.jsonl": units_sha},
        },
    )
    return units_path, catalog_path, output_dir, rows


def test_build_metadata_index_creates_deterministic_metadata_and_exact_lookup(tmp_path):
    units_path, catalog_path, output_dir, _ = _fixture(tmp_path)

    result = build_metadata_index(units_path, catalog_path, output_dir, "expand")

    metadata = [
        json.loads(line)
        for line in (output_dir / "metadata.jsonl").read_text(encoding="utf-8").splitlines()
    ]
    lookup = json.loads((output_dir / "exact_reference_lookup.json").read_text(encoding="utf-8"))
    assert [row["unit_id"] for row in metadata] == ["unit-a", "unit-b"]
    assert [row["row_id"] for row in metadata] == [0, 1]
    assert metadata[1]["structure"]["path"] == ["ARTICLE:10", "CLAUSE:2", "POINT:a"]
    assert lookup["references"]["document_number"]["45/2013/nđ-cp"] == [0, 1]
    assert lookup["references"]["structure_label"]["point:a"] == [1]
    assert lookup["references"]["document_structure"][
        "45/2013/nđ-cp::article:10>clause:2>point:a"
    ] == [1]
    assert result["counts"]["metadata_rows"] == 2


def test_build_metadata_index_rejects_stale_units_checksum(tmp_path):
    units_path, catalog_path, output_dir, _ = _fixture(tmp_path)
    run_path = units_path.parent / "run.json"
    run = json.loads(run_path.read_text(encoding="utf-8"))
    run["output_sha256"]["logical_retrieval_units.jsonl"] = "0" * 64
    _write_json(run_path, run)

    with pytest.raises(MetadataIndexError, match="logical_retrieval_units.jsonl"):
        build_metadata_index(units_path, catalog_path, output_dir, "expand")


def test_metadata_output_cannot_contain_corpus_input(tmp_path):
    units_path, catalog_path, _, _ = _fixture(tmp_path)
    before = units_path.read_bytes()
    with pytest.raises(MetadataIndexError, match="bao chứa input"):
        build_metadata_index(units_path, catalog_path, units_path.parent, "expand")
    assert units_path.read_bytes() == before


def test_build_metadata_index_accepts_legacy_document_number_formats(tmp_path):
    units_path, catalog_path, output_dir, _ = _fixture(tmp_path)
    rows = [
        _unit("legacy-165", "[DOCUMENT] 165/HĐBT — Nghị định mẫu\n[STRUCTURE] ARTICLE:1"),
        _unit("legacy-12", "[DOCUMENT] 12/CP — Nghị định mẫu\n[STRUCTURE] ARTICLE:2"),
        _unit("legacy-06", "[DOCUMENT] 06/TT-LĐTBXH — Thông tư mẫu\n[STRUCTURE] ARTICLE:3"),
    ]
    units_sha = _write_units(units_path, rows)
    run_path = units_path.parent / "run.json"
    run = json.loads(run_path.read_text(encoding="utf-8"))
    run["output_sha256"]["logical_retrieval_units.jsonl"] = units_sha
    _write_json(run_path, run)

    build_metadata_index(units_path, catalog_path, output_dir, "expand")

    metadata = [
        json.loads(line)
        for line in (output_dir / "metadata.jsonl").read_text(encoding="utf-8").splitlines()
    ]
    row_ids = {row["unit_id"]: row["row_id"] for row in metadata}
    lookup = json.loads((output_dir / "exact_reference_lookup.json").read_text(encoding="utf-8"))
    document_numbers = lookup["references"]["document_number"]
    assert document_numbers["165/hđbt"] == [row_ids["legacy-165"]]
    assert document_numbers["12/cp"] == [row_ids["legacy-12"]]
    assert document_numbers["06/tt-lđtbxh"] == [row_ids["legacy-06"]]


def test_build_metadata_index_splits_space_separated_structure_header(tmp_path):
    units_path, catalog_path, output_dir, _ = _fixture(tmp_path)
    rows = [
        _unit(
            "space-structure",
            "[DOCUMENT] 45/2013/NĐ-CP\n[STRUCTURE] CHAPTER:III SECTION:1 ARTICLE:10",
        )
    ]
    units_sha = _write_units(units_path, rows)
    run_path = units_path.parent / "run.json"
    run = json.loads(run_path.read_text(encoding="utf-8"))
    run["output_sha256"]["logical_retrieval_units.jsonl"] = units_sha
    _write_json(run_path, run)

    build_metadata_index(units_path, catalog_path, output_dir, "expand")

    lookup = json.loads((output_dir / "exact_reference_lookup.json").read_text(encoding="utf-8"))
    assert lookup["references"]["structure_label"]["article:10"] == [0]
    assert lookup["references"]["structure_path"]["chapter:iii>section:1>article:10"] == [0]


@pytest.mark.parametrize(
    ("separator", "form"),
    [
        (" > ", "FORM:MẪU 01"),
        (" ", "FORM:MẪU 01"),
        (" > ", "FORM:PHẦN II: MẪU 01"),
    ],
)
def test_metadata_preserves_multiword_structure_labels_and_distinct_appendices(
    tmp_path, separator, form
):
    units_path, catalog_path, output_dir, _ = _fixture(tmp_path)
    paths = [[f"APPENDIX:PHỤ LỤC {letter}", form, "ARTICLE:7"] for letter in ("A", "B")]
    rows = [
        _unit(f"unit-{i}", "[DOCUMENT] 45/2013/NĐ-CP\n[STRUCTURE] " + separator.join(path))
        for i, path in enumerate(paths)
    ]
    units_sha = _write_units(units_path, rows)
    run_path = units_path.parent / "run.json"
    run = json.loads(run_path.read_text(encoding="utf-8"))
    run["output_sha256"]["logical_retrieval_units.jsonl"] = units_sha
    _write_json(run_path, run)

    build_metadata_index(units_path, catalog_path, output_dir, "expand")

    metadata = [
        json.loads(line) for line in (output_dir / "metadata.jsonl").read_text().splitlines()
    ]
    lookup = json.loads((output_dir / "exact_reference_lookup.json").read_text())
    assert [row["structure"]["path"] for row in metadata] == paths
    for i, path in enumerate(paths):
        key = ">".join(path).casefold()
        assert lookup["references"]["structure_path"][key] == [i]
        assert lookup["references"]["document_structure"]["45/2013/nđ-cp::" + key] == [i]


def test_build_metadata_index_deduplicates_same_document_source_and_target(tmp_path):
    units_path, catalog_path, output_dir, _ = _fixture(tmp_path)
    rows = [
        _unit(
            "same-document-relation",
            "[SOURCE] 45/2013/NĐ-CP\n[TARGET] 45/2013/NĐ-CP\n[UNIT_TYPE] RELATION_SUMMARY",
            unit_type="RELATION_SUMMARY",
        )
    ]
    units_sha = _write_units(units_path, rows)
    run_path = units_path.parent / "run.json"
    run = json.loads(run_path.read_text(encoding="utf-8"))
    run["output_sha256"]["logical_retrieval_units.jsonl"] = units_sha
    _write_json(run_path, run)

    build_metadata_index(units_path, catalog_path, output_dir, "expand")

    lookup = json.loads((output_dir / "exact_reference_lookup.json").read_text(encoding="utf-8"))
    assert lookup["references"]["document_number"]["45/2013/nđ-cp"] == [0]


def test_build_metadata_index_rejects_non_expand_namespace(tmp_path):
    units_path, _, output_dir, _ = _fixture(tmp_path)
    catalog_path = tmp_path / "data/processed/expand/2026-09-04/offline/catalog" / "expanded.json"
    _write_json(catalog_path, {"schema_version": 2, "snapshot_cutoff": "2026-09-04"})

    with pytest.raises(MetadataIndexError, match="namespace không hợp lệ"):
        build_metadata_index(units_path, catalog_path, output_dir, "baseline")


def test_build_metadata_index_rejects_invalid_unit_schema(tmp_path):
    units_path, catalog_path, output_dir, rows = _fixture(tmp_path)
    rows[0].pop("provenance")
    units_sha = _write_units(units_path, rows)
    run_path = units_path.parent / "run.json"
    run = json.loads(run_path.read_text(encoding="utf-8"))
    run["output_sha256"]["logical_retrieval_units.jsonl"] = units_sha
    _write_json(run_path, run)

    with pytest.raises(MetadataIndexError, match="schema"):
        build_metadata_index(units_path, catalog_path, output_dir, "expand")
