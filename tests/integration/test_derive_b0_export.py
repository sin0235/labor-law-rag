"""B0 dẫn xuất từ C1 phải qua toàn bộ kiểm tra của publisher `export_corpus`."""

import hashlib
import json

from labor_law_rag.corpus.export import export_corpus
from scripts.corpus_tools.derive_b0_from_c1_units import derive_b0_from_c1_units
from tests.integration.test_corpus_export import SNAPSHOT, _hash, _source


def _article_unit() -> dict:
    header = "[DOCUMENT] Luật mẫu 01/2020\n[STRUCTURE] DOCUMENT:d1 > ARTICLE:5"
    text = " ".join(f"w{index}" for index in range(600))
    return {
        "unit_id": "c1-a",
        "snapshot_cutoff": SNAPSHOT,
        "source_entity_type": "PROVISION_VERSION",
        "source_entity_id": "a",
        "unit_type": "PROVISION_VERSION",
        "context_header": header,
        "text_raw": text,
        "retrieval_text": f"{header}\n[TEXT] {text}",
        "verification_status": "VERIFIED",
        "normative_retrieval_eligible": True,
        "provenance": {"source": "a"},
    }


def test_derived_b0_is_accepted_by_export_corpus(tmp_path):
    source = _source(tmp_path)
    catalog = source / "catalog" / "expanded.json"
    manifest = tmp_path / "data/manifests/expand/augmented" / f"official_sources_{SNAPSHOT}.json"
    units_path = source / "logical_units" / "logical_retrieval_units.jsonl"
    units_path.write_text(json.dumps(_article_unit(), ensure_ascii=False) + "\n", encoding="utf-8")
    run_path = source / "logical_units" / "run.json"
    run = json.loads(run_path.read_text())
    run["output_sha256"] = {"logical_retrieval_units.jsonl": _hash(units_path)}
    run["schema_version"] = 2
    run["inputs"] = {"source_manifest.json": _hash(manifest)}
    run_path.write_text(json.dumps(run))

    b0_dir = source / "b0_articles"
    for path in b0_dir.iterdir():
        path.unlink()
    derived = derive_b0_from_c1_units(source / "logical_units", b0_dir)

    result = export_corpus(tmp_path)

    assert result["status"] == "EXPORTED_VERIFIED"
    assert derived["inputs"]["catalog.json"] == _hash(catalog)
    assert (
        derived["inputs"]["logical_retrieval_units.jsonl"]
        == hashlib.sha256(units_path.read_bytes()).hexdigest()
    )
    assert derived["inputs"]["source_manifest.json"] == _hash(manifest)
