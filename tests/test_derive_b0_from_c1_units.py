import hashlib
import json

import pytest

from scripts.corpus_tools.derive_b0_from_c1_units import DeriveB0Error, derive_b0_from_c1_units

_SNAPSHOT = "2026-09-04"


def _unit(entity: str, path: str, words: int, unit_type: str = "PROVISION_VERSION") -> dict:
    text = " ".join(f"w{entity}{index}" for index in range(words))
    header = f"[DOCUMENT] Luật mẫu 01/2020\n[STRUCTURE] DOCUMENT:d1 > {path}"
    return {
        "unit_id": f"c1-{entity}",
        "snapshot_cutoff": _SNAPSHOT,
        "source_entity_type": unit_type,
        "source_entity_id": entity,
        "unit_type": unit_type,
        "context_header": header,
        "text_raw": text,
        "retrieval_text": f"{header}\n[TEXT] {text}",
        "verification_status": "VERIFIED",
        "normative_retrieval_eligible": True,
        "provenance": {"source": entity},
    }


def _write_c1(root, units: list[dict]):
    directory = root / "expand" / "logical_units"
    directory.mkdir(parents=True)
    units_path = directory / "logical_retrieval_units.jsonl"
    units_path.write_text(
        "".join(json.dumps(unit, ensure_ascii=False) + "\n" for unit in units), encoding="utf-8"
    )
    run = {
        "schema_version": 2,
        "status": "SUCCEEDED",
        "snapshot_cutoff": _SNAPSHOT,
        "catalog_sha256": "c" * 64,
        "logical_units_run_id": "run-c1",
        "inputs": {"source_manifest.json": "s" * 64},
        "output_sha256": {
            "logical_retrieval_units.jsonl": hashlib.sha256(units_path.read_bytes()).hexdigest()
        },
    }
    (directory / "run.json").write_text(json.dumps(run), encoding="utf-8")
    return directory


def test_derive_keeps_only_article_level_versions_and_binds_c1_lineage(tmp_path):
    source = _write_c1(
        tmp_path / "in",
        [
            _unit("long", "ARTICLE:5", 600),
            _unit("short", "ARTICLE:6", 10),
            _unit("clause", "ARTICLE:5 > CLAUSE:1", 10),
            _unit("rel", "ARTICLE:7", 10, unit_type="RELATION"),
        ],
    )
    output = tmp_path / "out" / "expand" / "b0_articles"

    run = derive_b0_from_c1_units(source, output)

    rows = [
        json.loads(line)
        for line in (output / "logical_retrieval_units.jsonl").read_text("utf-8").splitlines()
    ]
    assert [(row["source_entity_id"], row["window_index"]) for row in rows] == [
        ("long", 0),
        ("long", 1),
        ("short", 0),
    ]
    assert rows[0]["context_header"] == "[DOCUMENT] Luật mẫu 01/2020\n[STRUCTURE] ARTICLE:5"
    assert rows[0]["retrieval_text"] == f"{rows[0]['context_header']}\n[TEXT] {rows[0]['text_raw']}"
    assert rows[0]["word_end"] - rows[1]["word_start"] == 64
    assert all(row["total_words"] == (600 if row["version_id"] == "long" else 10) for row in rows)
    assert all(
        row["normative_retrieval_eligible"] is False and row["temporal"] == {} for row in rows
    )
    assert run["logical_units_run_id"] == "run-c1"
    assert run["inputs"]["source_manifest.json"] == "s" * 64
    assert run["counts"] == {
        "logical_source_versions": 3,
        "article_versions": 2,
        "retrieval_windows": 3,
        "source_versions_outside_article_scope": 1,
        "blocker_count": 0,
    }
    assert (
        run["output_sha256"]["logical_retrieval_units.jsonl"]
        == hashlib.sha256((output / "logical_retrieval_units.jsonl").read_bytes()).hexdigest()
    )


def test_derive_is_deterministic(tmp_path):
    source = _write_c1(tmp_path / "in", [_unit("a", "ARTICLE:1", 700)])
    first = derive_b0_from_c1_units(source, tmp_path / "x" / "expand" / "b0")
    second = derive_b0_from_c1_units(source, tmp_path / "y" / "expand" / "b0")
    assert first == second


def test_derive_refuses_to_overwrite_or_wrong_namespace(tmp_path):
    source = _write_c1(tmp_path / "in", [_unit("a", "ARTICLE:1", 10)])
    output = tmp_path / "out" / "expand" / "b0"
    derive_b0_from_c1_units(source, output)
    with pytest.raises(DeriveB0Error, match="không ghi đè"):
        derive_b0_from_c1_units(source, output)
    with pytest.raises(DeriveB0Error, match="namespace"):
        derive_b0_from_c1_units(source, tmp_path / "out" / "other")


def test_derive_requires_source_manifest_binding(tmp_path):
    source = _write_c1(tmp_path / "in", [_unit("a", "ARTICLE:1", 10)])
    run_path = source / "run.json"
    run = json.loads(run_path.read_text())
    del run["inputs"]
    run_path.write_text(json.dumps(run))
    with pytest.raises(DeriveB0Error, match="source_manifest"):
        derive_b0_from_c1_units(source, tmp_path / "out" / "expand" / "b0")
