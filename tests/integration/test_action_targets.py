import hashlib
import json
from pathlib import Path

import pytest

from labor_law_rag.cross_document.action_targets import (
    ActionTargetError,
    _matches,
    resolve_action_targets,
)
from tests.integration.catalog_fixture import catalog_v2


def test_action_target_identity_anchor_requires_one_exact_title_or_type():
    numbers = {"03/2007/QH12": ["document:law", "document:resolution"]}
    issue_dates = {"document:law": None, "document:resolution": None}
    documents = {
        "document:law": {
            "title": "Luật Phòng, chống bệnh truyền nhiễm số 03/2007/QH12",
            "type_raw": "Luật",
            "issuer_name_raw": "Quốc hội",
        },
        "document:resolution": {
            "title": "Nghị quyết số 03/2007/QH12 về quốc phòng và an ninh",
            "type_raw": "Nghị quyết",
            "issuer_name_raw": "Ủy ban Thường vụ Quốc hội",
        },
    }

    exact_title = _matches(
        "Sửa đổi Luật Phòng, chống bệnh truyền nhiễm số 03/2007/QH12.",
        numbers,
        issue_dates,
        documents,
        "AMEND",
    )[0]
    exact_type = _matches(
        "Sửa đổi Luật số 03/2007/QH12.",
        numbers,
        issue_dates,
        documents,
        "AMEND",
    )[0]

    assert exact_title["candidate_document_ids"] == ["document:law"]
    assert exact_title["match_basis"] == "EXACT_NUMBER_AND_SOURCE_TITLE"
    assert exact_type["candidate_document_ids"] == ["document:law"]
    assert exact_type["match_basis"] == "EXACT_NUMBER_AND_SOURCE_DOCUMENT_TYPE"

    exact_issuer = _matches(
        "Sửa đổi văn bản số 03/2007/QH12 của Quốc hội.",
        numbers,
        issue_dates,
        documents,
        "AMEND",
    )[0]
    assert exact_issuer["candidate_document_ids"] == ["document:law"]
    assert exact_issuer["match_basis"] == "EXACT_NUMBER_AND_SOURCE_ISSUER"

    ambiguous = _matches(
        "Sửa đổi văn bản số 03/2007/QH12.",
        numbers,
        issue_dates,
        documents,
        "AMEND",
    )[0]
    assert ambiguous["match_status"] == "AMBIGUOUS_EXACT_NUMBER"


def _fixture(tmp_path: Path) -> tuple[Path, Path, Path]:
    catalog_path = tmp_path / "catalog.json"
    catalog = {
        "schema_version": 1,
        "snapshot_cutoff": "2026-08-04",
        "sources": {
            "vbpl": {
                "source_url": "https://vbpl.example.test/",
                "access": "public_ungated",
                "license": "not_declared",
                "revision": None,
                "limitations": ["Test source."],
                "allowed_hosts": ["vbpl.example.test"],
            }
        },
        "artifacts": [
            {"artifact_key": "vbpl-1", "source": "vbpl", "url": "https://vbpl.example.test/1"}
        ],
    }
    catalog_path.write_text(json.dumps(catalog_v2(catalog)), encoding="utf-8")
    catalog_sha256 = hashlib.sha256(catalog_path.read_bytes()).hexdigest()
    legal_dir = tmp_path / "legal-candidates"
    legal_dir.mkdir()
    actions_path = legal_dir / "legislative_action_candidates.jsonl"
    actions = [
        {
            "action_candidate_id": "action-1",
            "action_type": "REPEAL",
            "asserting_document_id": "document:source",
            "source_context": "Bãi bỏ Nghị định số 145/2020/NĐ-CP.",
            "ancestor_context": [
                {
                    "node_candidate_id": "node:unrelated-parent",
                    "heading_text": "Điều 1. Sửa đổi Nghị định số 117/2020/NĐ-CP",
                }
            ],
        },
        {
            "action_candidate_id": "action-2",
            "action_type": "AMEND",
            "asserting_document_id": "document:source",
            "source_context": "Sửa đổi Luật số 45/2019/QH14.",
            "ancestor_context": [
                {
                    "node_candidate_id": "node:dated-parent",
                    "heading_text": (
                        "Điều 1. Sửa đổi Luật số 45/2019/QH14 ngày 20 tháng 11 năm 2019"
                    ),
                }
            ],
        },
        {
            "action_candidate_id": "action-3",
            "action_type": "ADD",
            "asserting_document_id": "document:source",
            "source_context": "Bổ sung quy định này.",
            "ancestor_context": [
                {
                    "node_candidate_id": "node:parent",
                    "heading_text": (
                        "Điều 2. Sửa đổi Nghị định số 117/2020/NĐ-CP quy định chi tiết "
                        "Luật số 45/2019/QH14"
                    ),
                }
            ],
        },
        {
            "action_candidate_id": "action-4",
            "action_type": "REPLACE",
            "asserting_document_id": "document:source",
            "source_context": (
                "Thay thế cụm từ tại Điều 4 (được sửa đổi bởi Nghị định số 145/2020/NĐ-CP)."
            ),
        },
        {
            "action_candidate_id": "action-5",
            "action_type": "AMEND",
            "asserting_document_id": "document:source",
            "source_context": (
                "Sửa đổi Điều 4 (đã được sửa đổi tại Nghị định số 145/2020/NĐ-CP) "
                "như sau: áp dụng Luật số 45/2019/QH14."
            ),
        },
        {
            "action_candidate_id": "action-6",
            "action_type": "REPLACE",
            "asserting_document_id": "document:source",
            "source_context": (
                "Thông tư này thay thế Luật số 45/2019/QH14 hướng dẫn Nghị định số 145/2020/NĐ-CP."
            ),
        },
        {
            "action_candidate_id": "action-7",
            "action_type": "REPLACE",
            "asserting_document_id": "document:source",
            "source_context": (
                "Thông tư này thay thế Nghị định số 145/2020/NĐ-CP và Luật số 45/2019/QH14."
            ),
        },
        {
            "action_candidate_id": "action-8",
            "action_type": "REPEAL",
            "asserting_document_id": "document:source",
            "source_context": (
                "Bãi bỏ Điều 1 Nghị định số 145/2020/NĐ-CP đã được sửa đổi, "
                "bổ sung một số điều theo Luật số 45/2019/QH14."
            ),
        },
        {
            "action_candidate_id": "action-9",
            "action_type": "REPLACE",
            "asserting_document_id": "document:source",
            "source_context": (
                "Thông tư này thay thế Nghị định số 145/2020/NĐ-CP và Nghị định số 117/2020/NĐ-CP."
            ),
        },
        {
            "action_candidate_id": "action-10",
            "action_type": "REPEAL",
            "asserting_document_id": "document:source",
            "source_context": "Bãi bỏ Nghị định số 999/2026/NĐ-CP.",
        },
    ]
    actions_path.write_text("".join(json.dumps(item) + "\n" for item in actions), encoding="utf-8")
    (legal_dir / "run.json").write_text(
        json.dumps(
            {
                "status": "SUCCEEDED",
                "catalog_sha256": catalog_sha256,
                "output_sha256": {
                    "legislative_action_candidates.jsonl": hashlib.sha256(
                        actions_path.read_bytes()
                    ).hexdigest()
                },
            }
        ),
        encoding="utf-8",
    )
    identity_dir = tmp_path / "identity"
    identity_dir.mkdir()
    documents_path = identity_dir / "documents.jsonl"
    documents = [
        {"document_id": "document:decree", "number_normalized": "145/2020/NĐ-CP"},
        {
            "document_id": "document:law-one",
            "number_normalized": "45/2019/QH14",
            "issue_date": "2019-11-20",
        },
        {
            "document_id": "document:law-two",
            "number_normalized": "45/2019/QH14",
            "issue_date": "2020-01-01",
        },
        {"document_id": "document:health", "number_normalized": "117/2020/NĐ-CP"},
    ]
    documents_path.write_text(
        "".join(json.dumps(item) + "\n" for item in documents), encoding="utf-8"
    )
    (identity_dir / "run.json").write_text(
        json.dumps(
            {
                "status": "SUCCEEDED",
                "catalog_sha256": catalog_sha256,
                "output_sha256": {
                    "documents.jsonl": hashlib.sha256(documents_path.read_bytes()).hexdigest()
                },
            }
        ),
        encoding="utf-8",
    )
    return catalog_path, legal_dir, identity_dir


def _relations_fixture(tmp_path: Path, catalog_path: Path) -> Path:
    relations_dir = tmp_path / "relations"
    relations_dir.mkdir()
    relations_path = relations_dir / "document_relation_candidates.jsonl"
    relations = [
        {
            "assertion_id": "relation-1",
            "source_document_id": "document:source",
            "target_document_id": "document:decree",
            "relation_type_raw": 10,
            "endpoint_resolution_status": "RESOLVED_EXTERNAL_ALIAS",
        },
        {
            "assertion_id": "relation-2",
            "source_document_id": "document:source",
            "target_document_id": "document:decree",
            "relation_type_raw": 10,
            "endpoint_resolution_status": "RESOLVED_EXTERNAL_ALIAS",
        },
    ]
    relations_path.write_text(
        "".join(json.dumps(item) + "\n" for item in relations), encoding="utf-8"
    )
    (relations_dir / "run.json").write_text(
        json.dumps(
            {
                "status": "SUCCEEDED",
                "catalog_sha256": hashlib.sha256(catalog_path.read_bytes()).hexdigest(),
                "output_sha256": {
                    relations_path.name: hashlib.sha256(relations_path.read_bytes()).hexdigest()
                },
            }
        ),
        encoding="utf-8",
    )
    return relations_dir


def test_resolve_action_targets_uses_only_exact_document_numbers(tmp_path):
    catalog_path, legal_dir, identity_dir = _fixture(tmp_path)
    output_dir = tmp_path / "action-targets"

    result = resolve_action_targets(catalog_path, legal_dir, identity_dir, output_dir)

    rows = [
        json.loads(line)
        for line in (output_dir / "action_target_candidates.jsonl").read_text().splitlines()
    ]
    assert result["counts"] == {
        "action_candidates": 10,
        "no_exact_document_number": 2,
        "no_snapshot_document_number": 1,
        "unique_exact_number": 4,
        "unique_official_modification_relation": 0,
        "ambiguous_exact_number": 2,
        "multiple_unique_exact_numbers": 1,
    }
    assert rows[0]["candidate_document_ids"] == ["document:decree"]
    assert rows[0]["target_resolution_status"] == "CANDIDATE_UNIQUE_EXACT_NUMBER"
    assert rows[1]["candidate_document_ids"] == ["document:law-one"]
    assert rows[1]["number_matches"][0]["match_basis"] == ("EXACT_NUMBER_AND_SOURCE_ISSUE_DATE")
    assert rows[1]["target_resolution_status"] == "CANDIDATE_UNIQUE_EXACT_NUMBER"
    assert rows[2]["candidate_document_ids"] == ["document:health"]
    assert rows[2]["target_resolution_status"] == "CANDIDATE_UNIQUE_EXACT_NUMBER"
    assert rows[3]["target_resolution_status"] == "NO_EXACT_DOCUMENT_NUMBER"
    assert rows[4]["target_resolution_status"] == "NO_EXACT_DOCUMENT_NUMBER"
    assert rows[5]["target_resolution_status"] == "AMBIGUOUS_EXACT_NUMBER"
    assert rows[6]["target_resolution_status"] == "AMBIGUOUS_EXACT_NUMBER"
    assert rows[7]["target_resolution_status"] == "CANDIDATE_UNIQUE_EXACT_NUMBER"
    assert rows[8]["target_resolution_status"] == "CANDIDATE_MULTIPLE_UNIQUE_EXACT_NUMBERS"
    assert rows[9]["target_resolution_status"] == "NO_SNAPSHOT_DOCUMENT_NUMBER"
    assert all(row["verification_status"] == "CANDIDATE" for row in rows)


def test_resolve_action_targets_uses_unique_official_modification_relation(tmp_path):
    catalog_path, legal_dir, identity_dir = _fixture(tmp_path)
    relations_dir = _relations_fixture(tmp_path, catalog_path)
    output_dir = tmp_path / "action-targets-with-relations"

    result = resolve_action_targets(
        catalog_path, legal_dir, identity_dir, output_dir, relations_dir
    )

    rows = [
        json.loads(line)
        for line in (output_dir / "action_target_candidates.jsonl").read_text().splitlines()
    ]
    assert result["counts"]["unique_official_modification_relation"] == 1
    assert result["counts"]["no_exact_document_number"] == 1
    assert rows[4]["target_resolution_status"] == (
        "CANDIDATE_UNIQUE_OFFICIAL_MODIFICATION_RELATION"
    )
    assert rows[4]["candidate_document_ids"] == ["document:decree"]
    assert rows[4]["relation_assertion_ids"] == ["relation-1", "relation-2"]
    assert rows[4]["target_resolution_basis"] == "VBPL_REFERENCE_TYPE_10_UNIQUE_TARGET"


def test_resolve_action_targets_uses_official_asserting_title_for_exact_target(tmp_path):
    catalog_path, legal_dir, identity_dir = _fixture(tmp_path)
    actions_path = legal_dir / "legislative_action_candidates.jsonl"
    actions = [json.loads(line) for line in actions_path.read_text().splitlines()]
    actions.append(
        {
            "action_candidate_id": "action-title",
            "action_type": "ADD",
            "asserting_document_id": "document:source",
            "source_context": "Bổ sung khoản 8.",
            "ancestor_context": [],
        }
    )
    actions_path.write_text("".join(json.dumps(item) + "\n" for item in actions), encoding="utf-8")
    legal_run = json.loads((legal_dir / "run.json").read_text())
    legal_run["output_sha256"][actions_path.name] = hashlib.sha256(
        actions_path.read_bytes()
    ).hexdigest()
    (legal_dir / "run.json").write_text(json.dumps(legal_run), encoding="utf-8")

    documents_path = identity_dir / "documents.jsonl"
    documents = [json.loads(line) for line in documents_path.read_text().splitlines()]
    documents.append(
        {
            "document_id": "document:source",
            "number_normalized": "19/2008/TT-BLĐTBXH",
            "title": (
                "Thông tư số 19/2008/TT-BLĐTBXH sửa đổi, bổ sung Nghị định số 145/2020/NĐ-CP"
            ),
            "artifact_id": "artifact:source",
            "artifact_locator": "$.data",
            "identity_status": "UNIQUE_NUMBER",
        }
    )
    documents_path.write_text(
        "".join(json.dumps(item) + "\n" for item in documents), encoding="utf-8"
    )
    identity_run = json.loads((identity_dir / "run.json").read_text())
    identity_run["output_sha256"][documents_path.name] = hashlib.sha256(
        documents_path.read_bytes()
    ).hexdigest()
    (identity_dir / "run.json").write_text(json.dumps(identity_run), encoding="utf-8")

    output_dir = tmp_path / "action-targets-with-title"
    resolve_action_targets(catalog_path, legal_dir, identity_dir, output_dir)
    rows = [
        json.loads(line)
        for line in (output_dir / "action_target_candidates.jsonl").read_text().splitlines()
    ]
    title_row = next(row for row in rows if row["action_candidate_id"] == "action-title")

    assert title_row["candidate_document_ids"] == ["document:decree"]
    assert title_row["target_resolution_status"] == "CANDIDATE_UNIQUE_EXACT_NUMBER"
    assert title_row["target_resolution_basis"] == "ASSERTING_DOCUMENT_TITLE_EXACT_NUMBER"
    assert title_row["target_resolution_evidence"]["kind"] == "ASSERTING_DOCUMENT_TITLE"


def test_resolve_action_targets_reads_asserting_heading_for_target(tmp_path):
    catalog_path, legal_dir, identity_dir = _fixture(tmp_path)
    actions_path = legal_dir / "legislative_action_candidates.jsonl"
    actions = [json.loads(line) for line in actions_path.read_text().splitlines()]
    actions.append(
        {
            "action_candidate_id": "action-heading",
            "action_type": "AMEND",
            "asserting_document_id": "document:source",
            "source_context": "Sửa đổi khoản 1.",
            "asserting_heading_text": "Điều 1. Sửa đổi Nghị định số 145/2020/NĐ-CP",
            "ancestor_context": [],
        }
    )
    actions_path.write_text("".join(json.dumps(item) + "\n" for item in actions), encoding="utf-8")
    legal_run = json.loads((legal_dir / "run.json").read_text())
    legal_run["output_sha256"][actions_path.name] = hashlib.sha256(
        actions_path.read_bytes()
    ).hexdigest()
    (legal_dir / "run.json").write_text(json.dumps(legal_run), encoding="utf-8")

    output_dir = tmp_path / "action-targets-with-heading"
    resolve_action_targets(catalog_path, legal_dir, identity_dir, output_dir)
    rows = [
        json.loads(line)
        for line in (output_dir / "action_target_candidates.jsonl").read_text().splitlines()
    ]
    heading_row = next(row for row in rows if row["action_candidate_id"] == "action-heading")
    assert heading_row["candidate_document_ids"] == ["document:decree"]
    assert heading_row["target_resolution_status"] == "CANDIDATE_UNIQUE_EXACT_NUMBER"


def test_matches_explicit_historical_document_number_aliases():
    numbers = {
        "198-CP": ["document:198"],
        "06/TT-LĐTBXH": ["document:06"],
    }
    issue_dates = {"document:198": "1994-12-31", "document:06": "1995-04-04"}
    documents = {
        "document:198": {"number_normalized": "198-CP"},
        "document:06": {"number_normalized": "06/TT-LĐTBXH"},
    }
    old_decree = _matches(
        "thay thế Nghị định số 198/CP ngày 31 tháng 12 năm 1994",
        numbers,
        issue_dates,
        documents,
        "REPLACE",
    )
    old_circular = _matches(
        "thay thế Thông tư số 06/LĐ-TBXH-TT ngày 04 tháng 4 năm 1995",
        numbers,
        issue_dates,
        documents,
        "REPLACE",
    )
    assert old_decree[0]["candidate_document_ids"] == ["document:198"]
    assert old_circular[0]["candidate_document_ids"] == ["document:06"]
    assert old_circular[0]["canonical_number_normalized"] == "06/TT-LĐTBXH"


def test_matches_legacy_labor_document_number_alias():
    numbers = {"12/2001/TT-BLĐTBXH": ["document:12"]}
    issue_dates = {"document:12": "2001-12-19"}
    documents = {
        "document:12": {"number_normalized": "12/2001/TT-BLĐTBXH"},
    }

    matches = _matches(
        "bãi bỏ Thông tư số 12/2001/BLĐTBXH-TT ngày 19 tháng 12 năm 2001",
        numbers,
        issue_dates,
        documents,
        "REPEAL",
    )

    assert matches[0]["candidate_document_ids"] == ["document:12"]
    assert matches[0]["canonical_number_normalized"] == "12/2001/TT-BLĐTBXH"


def test_resolve_action_targets_rejects_changed_action_candidates(tmp_path):
    catalog_path, legal_dir, identity_dir = _fixture(tmp_path)
    with (legal_dir / "legislative_action_candidates.jsonl").open("a", encoding="utf-8") as file:
        file.write("{}\n")

    with pytest.raises(ActionTargetError, match="action candidates"):
        resolve_action_targets(catalog_path, legal_dir, identity_dir, tmp_path / "action-targets")
