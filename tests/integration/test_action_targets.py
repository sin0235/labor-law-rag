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


def test_matches_covers_legacy_and_inter_ministerial_formats():
    """Kiểm tra nhận dạng đầy đủ các định dạng số hiệu văn bản liên tịch và lịch sử."""
    numbers = {
        "148/2007/TTLT/BQP-BCA-BLĐTBXH": ["document:148"],
        "370/HĐBT": ["document:370"],
        "744/TTG": ["document:744"],
        "858/QĐ-TTG": ["document:858"],
        "215/QĐ": ["document:215"],
        "200/NQ-TVQH": ["document:200"],
        "14-LĐ/TT": ["document:14"],
    }
    issue_dates = {doc_id: None for ids in numbers.values() for doc_id in ids}
    documents = {doc_id: {} for ids in numbers.values() for doc_id in ids}

    samples = [
        (
            "Sửa đổi Thông tư liên tịch số 148/2007/TTLT/BQP-BCA-BLĐTBXH",
            "148/2007/TTLT/BQP-BCA-BLĐTBXH",
            ["document:148"],
        ),
        ("Bãi bỏ Quyết định số 370/HĐBT ngày 20 tháng 10 năm 1980", "370/HĐBT", ["document:370"]),
        ("Bãi bỏ Quyết định số 744/TTg", "744/TTG", ["document:744"]),
        ("Thay thế Quyết định số 858/QĐ-TTg", "858/QĐ-TTG", ["document:858"]),
        ("Sửa đổi Quyết định số 215/QĐ", "215/QĐ", ["document:215"]),
        ("Bãi bỏ Nghị quyết số 200/NQ-TVQH", "200/NQ-TVQH", ["document:200"]),
        ("Thay thế Thông tư số 14-LĐ/TT", "14-LĐ/TT", ["document:14"]),
    ]
    for text, expected_number, expected_ids in samples:
        matches = _matches(text, numbers, issue_dates, documents, "AMEND")
        assert len(matches) == 1, f"Không khớp đúng 1 match cho {text}"
        assert matches[0]["canonical_number_normalized"] == expected_number
        assert matches[0]["candidate_document_ids"] == expected_ids


def test_resolve_action_targets_prevents_collateral_demotion(tmp_path):
    """Kiểm tra hành vi không bị giáng cấp khi có cả văn bản trong và ngoài snapshot."""
    catalog_path, legal_dir, identity_dir = _fixture(tmp_path)
    output_dir = tmp_path / "collateral-action-targets"

    # Thêm action có cả số hiệu trong snapshot (145/2020/NĐ-CP) và ngoài snapshot (999/2026/NĐ-CP)
    actions_path = legal_dir / "legislative_action_candidates.jsonl"
    mixed_action = {
        "action_candidate_id": "action-mixed",
        "action_type": "AMEND",
        "asserting_document_id": "document:source",
        "source_context": "Sửa đổi Nghị định số 145/2020/NĐ-CP và Nghị định số 999/2026/NĐ-CP.",
    }
    actions_path.write_text(json.dumps(mixed_action) + "\n", encoding="utf-8")
    (legal_dir / "run.json").write_text(
        json.dumps(
            {
                "status": "SUCCEEDED",
                "catalog_sha256": hashlib.sha256(catalog_path.read_bytes()).hexdigest(),
                "output_sha256": {
                    actions_path.name: hashlib.sha256(actions_path.read_bytes()).hexdigest(),
                },
            }
        ),
        encoding="utf-8",
    )

    result = resolve_action_targets(catalog_path, legal_dir, identity_dir, output_dir)
    rows = [
        json.loads(line)
        for line in (output_dir / "action_target_candidates.jsonl").read_text().splitlines()
    ]

    assert result["counts"]["unique_exact_number"] == 1
    assert result["counts"]["no_snapshot_document_number"] == 0
    assert rows[0]["target_resolution_status"] == "CANDIDATE_UNIQUE_EXACT_NUMBER"
    assert rows[0]["candidate_document_ids"] == ["document:decree"]
    assert len(rows[0]["number_matches"]) == 2


def test_repeal_ignores_document_numbers_embedded_in_target_title():
    numbers = {
        "47/2015/TT-BLĐTXH": [],
        "05/2015/NĐ-CP": ["document:decree"],
    }
    issue_dates = {"document:decree": "2015-01-12"}
    documents = {"document:decree": {"number_normalized": "05/2015/NĐ-CP"}}

    matches = _matches(
        (
            "Bãi bỏ Điều 7 của Thông tư số 47/2015/TT-BLĐTXH hướng dẫn thực hiện "
            "Nghị định số 05/2015/NĐ-CP."
        ),
        numbers,
        issue_dates,
        documents,
        "REPEAL",
    )

    assert [match["number_raw"] for match in matches] == ["47/2015/TT-BLĐTXH"]
    assert matches[0]["candidate_document_ids"] == []


def test_matches_known_typo_alias_for_official_circular_number():
    numbers = {"47/2015/TT-BLĐTBXH": ["document:circular"]}
    issue_dates = {"document:circular": "2015-11-16"}
    documents = {"document:circular": {"number_normalized": "47/2015/TT-BLĐTBXH"}}

    matches = _matches(
        "Bãi bỏ Thông tư số 47/2015/TT-BLĐTXH ngày 16 tháng 11 năm 2015.",
        numbers,
        issue_dates,
        documents,
        "REPEAL",
    )

    assert matches[0]["canonical_number_normalized"] == "47/2015/TT-BLĐTBXH"
    assert matches[0]["candidate_document_ids"] == ["document:circular"]


def test_matches_official_labor_code_number_typo_with_explicit_basis():
    numbers = {"45/2019/QH14": ["document:labor-code"]}
    documents = {
        "document:labor-code": {
            "number_normalized": "45/2019/QH14",
            "title": "Bộ luật Lao động số 45/2019/QH14",
        }
    }

    matches = _matches(
        "Sửa đổi khoản 1 Điều 139 của Bộ luật Lao động số 49/2019/QH14 như sau",
        numbers,
        {},
        documents,
        "AMEND",
    )

    assert matches[0]["number_normalized"] == "49/2019/QH14"
    assert matches[0]["canonical_number_normalized"] == "45/2019/QH14"
    assert matches[0]["match_basis"] == "OFFICIAL_SOURCE_NUMBER_TYPO_CORRECTION"
    assert matches[0]["candidate_document_ids"] == ["document:labor-code"]


def test_repeal_preserves_conjoined_provisions_in_a_second_document():
    matches = _matches(
        "Bãi bỏ Điều 16 tại Nghị định số 68/2008/NĐ-CP và Điểm b Khoản 3 Điều 5 "
        "của Nghị định số 195/CP ngày 31 tháng 12 năm 1994.",
        {"68/2008/NĐ-CP": ["first"], "195/CP": ["second"]},
        {},
        {},
        "REPEAL",
    )
    assert [m["candidate_document_ids"] for m in matches] == [["first"], ["second"]]
