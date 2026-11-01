import hashlib
import json
from pathlib import Path

import pytest

from labor_law_rag.cross_document.legal_candidates import (
    LegalCandidateError,
    _context,
    _is_direct_action,
    _source,
    _target_references,
    extract_legal_candidates,
)
from tests.integration.catalog_fixture import catalog_v2


def test_candidate_locator_points_to_line_containing_full_span():
    content = "Hiệu lực thi hành Nghị định này có hiệu lực."
    start = content.index("Nghị định")
    node = {
        "node_candidate_id": "node-1",
        "direct_content": content,
        "source_locator": "pdf.pages[4].lines[3]",
        "direct_content_segments": [
            {"start": 0, "end": start - 1, "locator": "pdf.pages[4].lines[3]"},
            {"start": start, "end": len(content), "locator": "pdf.pages[4].lines[4]"},
        ],
    }

    candidate = _source(node, start, len(content), content, 0, len(content), [])

    assert candidate["artifact_locator"] == "pdf.pages[4].lines[4]"


def test_target_references_stop_before_replacement_content():
    from labor_law_rag.cross_document.provision_targets import _reference_paths

    source = (
        "Sửa đổi điểm a khoản 1 Điều 6 như sau: “a) Tiền lương giờ thực trả của ngày "
        "làm việc bình thường được xác định trên cơ sở tiền lương thực trả theo công việc "
        "đang làm của tháng mà người lao động làm thêm giờ chia cho số giờ thực tế làm "
        "việc trong tháng (điều kiện lao động, môi trường lao động bình thường và không "
        "kể số giờ làm thêm).”"
    )
    references, complete = _reference_paths(_target_references(source))
    assert complete
    assert [r["structure_key"] for r in references] == [["ARTICLE:6", "CLAUSE:1", "POINT:a"]]
    assert _target_references("Thay cụm từ “cũ” bằng “mới” tại khoản 2 Điều 8") == [
        "khoản 2 Điều 8"
    ]
    assert _target_references('Bãi bỏ quy định: "Nội dung bị bãi bỏ” tại khoản 9 Điều 4') == [
        "khoản 9 Điều 4"
    ]
    assert _target_references('" 23-Khoản 3 Điều 107 được sửa đổi như sau: "3. Nội dung mới') == [
        "Khoản 3 Điều 107 được sửa đổi"
    ]


def test_context_preserves_decimal_structural_labels():
    text = "Sửa đổi số thứ tự 3.2 của Phụ lục I như sau: Nội dung mới. Câu sau."
    context, start, end = _context(text, 0, len("Sửa đổi"))
    assert context == "Sửa đổi số thứ tự 3.2 của Phụ lục I như sau: Nội dung mới."
    assert text[start:end] == context


def test_target_reference_preserves_decimal_point_and_stops_at_sentence():
    text = "Sửa đổi tiết a điểm 1.3 khoản 1 mục II như sau: Nội dung mới. Điều 9 khác."
    assert _target_references(text) == ["tiết a điểm 1.3 khoản 1 mục II"]


def test_historical_passive_amendment_is_not_a_new_action():
    text = (
        "Các chính sách theo quy định tại Điều 9, 10, 11 của Nghị định số 81/CP "
        "đã được sửa đổi, bổ sung như sau:"
    )
    assert not _is_direct_action("AMEND", text, text.index("sửa đổi"), ())
    current = "Khoản 3 (đã được sửa đổi tại Nghị định số 01/2025/NĐ-CP) được sửa đổi như sau:"
    assert not _is_direct_action("AMEND", current, current.index("sửa đổi"), ())
    assert _is_direct_action("AMEND", current, current.rindex("sửa đổi"), ())


def test_text_replacement_keeps_semicolon_target_list_without_next_action():
    text = (
        'Thay thế cụm từ "cũ" bằng "mới" quy định tại Điều 35 của Luật số 83/2015/QH13; '
        "Điều 74 của Luật số 92/2015/QH13; Điều 19 của Luật số 25/2018/QH14; "
        "Bãi bỏ Điều 2 của Luật khác."
    )
    context, start, end = _context(text, 0, len("Thay thế"))
    assert "25/2018/QH14" in context and "Bãi bỏ" not in context
    assert text[start:end] == context
    other, _, _ = _context(text, text.index("Bãi bỏ"), text.index("Bãi bỏ") + len("Bãi bỏ"))
    assert other == "Bãi bỏ Điều 2 của Luật khác."


def test_compound_repeal_keeps_replace_but_not_quoted_action():
    text = 'Bãi bỏ, thay thế một số từ tại Điều 2: "thay thế thiết bị".'
    assert _is_direct_action("REPLACE", text, text.index("thay thế"), ())
    assert not _is_direct_action("REPLACE", text, text.rindex("thay thế"), ())


def _jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def test_missing_parent_is_rejected_instead_of_using_path(tmp_path):
    catalog, structure = _fixture(tmp_path)
    path = structure / "structure_candidates.jsonl"
    node = _jsonl(path)[0]
    node["parent_node_candidate_id"] = "missing-parent"
    path.write_text(json.dumps(node) + "\n", encoding="utf-8")
    run_path = structure / "run.json"
    run = json.loads(run_path.read_text())
    run["output_sha256"][path.name] = hashlib.sha256(path.read_bytes()).hexdigest()
    run_path.write_text(json.dumps(run), encoding="utf-8")
    with pytest.raises(LegalCandidateError, match="parent"):
        extract_legal_candidates(catalog, structure, tmp_path / "out")


def test_numeric_relative_anchor_is_not_publication_date(tmp_path):
    catalog, structure = _fixture(tmp_path)
    path = structure / "structure_candidates.jsonl"
    node = _jsonl(path)[0]
    node["direct_content"] = "Nghị định này có hiệu lực sau 15 ngày kể từ ngày 01/01/2026."
    node["direct_content_sha256"] = hashlib.sha256(node["direct_content"].encode()).hexdigest()
    path.write_text(json.dumps(node) + "\n", encoding="utf-8")
    run_path = structure / "run.json"
    run = json.loads(run_path.read_text())
    run["output_sha256"][path.name] = hashlib.sha256(path.read_bytes()).hexdigest()
    run_path.write_text(json.dumps(run), encoding="utf-8")
    extract_legal_candidates(catalog, structure, tmp_path / "out")
    row = _jsonl(tmp_path / "out/effectivity_candidates.jsonl")[0]
    assert row["date_resolution_status"] == "RELATIVE_OFFSET_EXPLICIT_DATE_UNRESOLVED"
    assert row["date_normalized_candidate"] is None


def _fixture(tmp_path: Path, document_key: str = "01/2026/TT-TEST") -> tuple[Path, Path]:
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
            {
                "artifact_key": "vbpl-1-record",
                "source": "vbpl",
                "document_key": document_key,
                "url": "https://vbpl.example.test/1",
            }
        ],
    }
    catalog_path.write_text(json.dumps(catalog_v2(catalog)), encoding="utf-8")
    content = (
        "Sửa đổi, bổ sung Điều 4 của Luật A. "
        "Điều này có hiệu lực thi hành từ ngày 01 tháng 01 năm 2026."
    )
    node = {
        "node_candidate_id": "provision-candidate:one",
        "document_id": "document:one",
        "document_candidate_id": "vbpl:1",
        "identity_status": "UNIQUE_NUMBER",
        "artifact_id": "artifact-1",
        "source_locator": "$.data.documentContent.content.html_elements[1]",
        "direct_content": content,
        "direct_content_sha256": hashlib.sha256(content.encode()).hexdigest(),
    }
    structure_dir = tmp_path / "structure"
    structure_dir.mkdir()
    nodes_path = structure_dir / "structure_candidates.jsonl"
    nodes_path.write_text(json.dumps(node) + "\n", encoding="utf-8")
    (structure_dir / "run.json").write_text(
        json.dumps(
            {
                "status": "SUCCEEDED",
                "structure_run_id": "structure-run",
                "catalog_sha256": hashlib.sha256(catalog_path.read_bytes()).hexdigest(),
                "output_sha256": {
                    "structure_candidates.jsonl": hashlib.sha256(
                        nodes_path.read_bytes()
                    ).hexdigest()
                },
            }
        ),
        encoding="utf-8",
    )
    return catalog_path, structure_dir


def test_extract_legal_candidates_keeps_spans_and_never_marks_them_verified(tmp_path):
    catalog_path, structure_dir = _fixture(tmp_path)
    output_dir = tmp_path / "legal-candidates"

    result = extract_legal_candidates(catalog_path, structure_dir, output_dir)

    actions = _jsonl(output_dir / "legislative_action_candidates.jsonl")
    effectivity = _jsonl(output_dir / "effectivity_candidates.jsonl")
    assert result["counts"] == {
        "structure_nodes": 1,
        "vbhn_structure_nodes_skipped": 0,
        "action_candidates": {"AMEND": 1},
        "discarded_action_matches": {"ADD": 1},
        "effectivity_candidates": 1,
        "discarded_effectivity_matches": 0,
    }
    assert [item["action_type"] for item in actions] == ["AMEND"]
    assert all(item["verification_status"] == "CANDIDATE" for item in actions)
    assert actions[0]["source_span_text"].casefold() in {"sửa đổi", "bổ sung"}
    assert "Điều 4 của Luật A" in actions[0]["target_references_raw"]
    assert effectivity[0]["date_normalized_candidate"] == "2026-01-01"
    assert effectivity[0]["date_resolution_status"] == "DATE_PARSED"
    assert effectivity[0]["effectivity_subject_kind"] == "PROVISION"
    assert effectivity[0]["verification_status"] == "CANDIDATE"


def test_extract_legal_candidates_rejects_changed_structure_input(tmp_path):
    catalog_path, structure_dir = _fixture(tmp_path)
    with (structure_dir / "structure_candidates.jsonl").open("a", encoding="utf-8") as file:
        file.write("{}\n")

    with pytest.raises(LegalCandidateError, match="structure candidates"):
        extract_legal_candidates(catalog_path, structure_dir, tmp_path / "legal-candidates")


def test_extract_legal_candidates_ignores_action_words_inside_new_content(tmp_path):
    catalog_path, structure_dir = _fixture(tmp_path)
    content = (
        "Khoản 3 (đã được sửa đổi tại Nghị định số 01/2025/NĐ-CP) được sửa đổi, bổ sung "
        'như sau: "Thanh tra hướng dẫn các bên sửa đổi, bổ sung hợp đồng cho phù hợp."'
    )
    nodes_path = structure_dir / "structure_candidates.jsonl"
    node = json.loads(nodes_path.read_text(encoding="utf-8"))
    node["direct_content"] = content
    node["direct_content_sha256"] = hashlib.sha256(content.encode()).hexdigest()
    nodes_path.write_text(json.dumps(node) + "\n", encoding="utf-8")
    run_path = structure_dir / "run.json"
    run = json.loads(run_path.read_text(encoding="utf-8"))
    run["output_sha256"][nodes_path.name] = hashlib.sha256(nodes_path.read_bytes()).hexdigest()
    run_path.write_text(json.dumps(run), encoding="utf-8")

    output_dir = tmp_path / "nested-action"
    extract_legal_candidates(catalog_path, structure_dir, output_dir)

    actions = _jsonl(output_dir / "legislative_action_candidates.jsonl")
    assert [(item["action_type"], item["source_span_start"]) for item in actions] == [
        ("AMEND", content.index("sửa đổi", content.index(") được")))
    ]
    assert (
        content[actions[0]["source_context_start"] : actions[0]["source_context_end"]]
        == actions[0]["source_context"]
    )


def test_extract_legal_candidates_keeps_ancestor_headings(tmp_path):
    catalog_path, structure_dir = _fixture(tmp_path)
    nodes_path = structure_dir / "structure_candidates.jsonl"
    child = json.loads(nodes_path.read_text(encoding="utf-8"))
    parent = child | {
        "node_candidate_id": "provision-candidate:parent",
        "node_type": "ARTICLE",
        "label_raw": "2",
        "heading_text": "Điều 2. Sửa đổi Nghị định số 117/2020/NĐ-CP",
        "structure_path": ["ARTICLE:2"],
        "direct_content": None,
        "direct_content_sha256": None,
    }
    child |= {
        "parent_node_candidate_id": parent["node_candidate_id"],
        "node_type": "CLAUSE",
        "label_raw": "1",
        "heading_text": "1. Sửa đổi Điều 12 như sau:",
        "structure_path": ["ARTICLE:2", "CLAUSE:1"],
    }
    nodes_path.write_text(
        "".join(json.dumps(node) + "\n" for node in (parent, child)), encoding="utf-8"
    )
    run_path = structure_dir / "run.json"
    run = json.loads(run_path.read_text(encoding="utf-8"))
    run["output_sha256"][nodes_path.name] = hashlib.sha256(nodes_path.read_bytes()).hexdigest()
    run_path.write_text(json.dumps(run), encoding="utf-8")

    output_dir = tmp_path / "with-ancestors"
    extract_legal_candidates(catalog_path, structure_dir, output_dir)

    actions = _jsonl(output_dir / "legislative_action_candidates.jsonl")
    assert actions[0]["ancestor_context"] == [
        {
            "node_candidate_id": "provision-candidate:parent",
            "node_type": "ARTICLE",
            "label_raw": "2",
            "heading_text": "Điều 2. Sửa đổi Nghị định số 117/2020/NĐ-CP",
            "source_locator": child["source_locator"],
        }
    ]


def test_extract_legal_candidates_filters_reviewed_false_positive_classes(tmp_path):
    catalog_path, structure_dir = _fixture(tmp_path)
    content = (
        "Bảo hiểm hưu trí bổ sung. "
        "Thuốc thay thế được cấp tại cơ sở điều trị. "
        "Trường hợp hồ sơ sửa đổi, bổ sung thì cơ quan yêu cầu hoàn thiện. "
        "Bổ sung các điều kiện để bảo quản hàng hóa. "
        "Sửa đổi nội dung thông tin. "
        "Sửa đổi, bổ sung các nội dung trong Điều lệ công ty liên quan đến quyền và nghĩa vụ "
        "của thành viên, Hội đồng thành viên. "
        "Thay thế người lao động trong thời gian nghỉ thai sản. "
        "Đính chính thông tin sai lệch trong hồ sơ. "
        "Quyết định của Tòa án có hiệu lực kể từ ngày ban hành. "
        "Bãi bỏ Điều 3. "
        "Thông tư này thay thế Thông tư số 01/2020/TT-TEST. "
        "Thông tư này có hiệu lực từ ngày 01 tháng 02 năm 2026. "
        "Nghị định nói trên có hiệu lực kể từ ngày ban hành (11-11-1955)."
    )
    nodes_path = structure_dir / "structure_candidates.jsonl"
    node = json.loads(nodes_path.read_text(encoding="utf-8"))
    node["direct_content"] = content
    node["direct_content_sha256"] = hashlib.sha256(content.encode()).hexdigest()
    nodes_path.write_text(json.dumps(node) + "\n", encoding="utf-8")
    run_path = structure_dir / "run.json"
    run = json.loads(run_path.read_text(encoding="utf-8"))
    run["output_sha256"][nodes_path.name] = hashlib.sha256(nodes_path.read_bytes()).hexdigest()
    run_path.write_text(json.dumps(run), encoding="utf-8")

    output_dir = tmp_path / "filtered"
    result = extract_legal_candidates(catalog_path, structure_dir, output_dir)

    actions = _jsonl(output_dir / "legislative_action_candidates.jsonl")
    effectivity = _jsonl(output_dir / "effectivity_candidates.jsonl")
    assert [item["action_type"] for item in actions] == ["REPLACE", "REPEAL"]
    assert [
        (
            item["date_normalized_candidate"],
            item["date_resolution_status"],
            item["effectivity_subject_scope"],
        )
        for item in effectivity
    ] == [
        ("2026-02-01", "DATE_PARSED", "ASSERTING_DOCUMENT"),
        ("1955-11-11", "DATE_PARSED_FROM_CONTEXT", "REFERENCED_DOCUMENT"),
    ]
    assert result["counts"]["discarded_action_matches"] == {
        "ADD": 4,
        "AMEND": 3,
        "REPLACE": 2,
        "CORRECT": 1,
    }
    assert result["counts"]["discarded_effectivity_matches"] == 1


def test_extract_legal_candidates_covers_official_amendment_grammar(tmp_path):
    catalog_path, structure_dir = _fixture(tmp_path)
    content = (
        'Sửa đổi, bổ sung đoạn đầu điểm b khoản 1 như sau: "b) Nội dung mới". '
        "Bổ sung, bãi bỏ một số từ, cụm từ, khoản của Nghị định số "
        "78/2025/NĐ-CP. "
        "Bãi bỏ, thay thế một số từ, cụm từ, khoản của Nghị định số "
        "79/2025/NĐ-CP. "
        'Bổ sung điểm a1 vào sau điểm a khoản 2 như sau: "a1) Nội dung mới". '
        "Sửa đổi số thứ tự 3.2 của Phụ lục số 01 như sau: Nội dung mới. "
        'Điều 19 được bổ sung như sau: "Điều 19. Nội dung mới". '
        'Các chữ "Hội đồng Nhà nước" được sửa đổi thành các chữ '
        '"Ủy ban Thường vụ Quốc hội". '
        'Bỏ cụm từ "không còn phù hợp" tại tiết a khoản 1. '
        "Khoản 4 được bãi bỏ. "
        "Mục 1 không áp dụng khi nước được bỏ đi sau khi sử dụng. "
        "Điều 12 tiếp tục có hiệu lực cho đến khi được bãi bỏ. "
        "Khoản 5 chưa được bãi bỏ. "
        "Bổ sung đoạn đường kết nối khu công nghiệp. "
        "Sửa đổi quy định nội bộ. "
        "Hủy bỏ chương trình và xóa bỏ nội dung thông tin."
    )
    nodes_path = structure_dir / "structure_candidates.jsonl"
    node = json.loads(nodes_path.read_text(encoding="utf-8"))
    node["direct_content"] = content
    node["direct_content_sha256"] = hashlib.sha256(content.encode()).hexdigest()
    nodes_path.write_text(json.dumps(node) + "\n", encoding="utf-8")
    run_path = structure_dir / "run.json"
    run = json.loads(run_path.read_text(encoding="utf-8"))
    run["output_sha256"][nodes_path.name] = hashlib.sha256(nodes_path.read_bytes()).hexdigest()
    run_path.write_text(json.dumps(run), encoding="utf-8")

    output_dir = tmp_path / "official-amendment-grammar"
    extract_legal_candidates(catalog_path, structure_dir, output_dir)

    actions = _jsonl(output_dir / "legislative_action_candidates.jsonl")
    assert sorted(
        (item["action_type"], item["source_context"].split(maxsplit=1)[0]) for item in actions
    ) == [
        ("ADD", "Bổ"),
        ("ADD", "Bổ"),
        ("ADD", "Điều"),
        ("AMEND", "Các"),
        ("AMEND", "Sửa"),
        ("AMEND", "Sửa"),
        ("REPEAL", "Bãi"),
        ("REPEAL", "Bỏ"),
        ("REPEAL", "Bổ"),
        ("REPEAL", "Khoản"),
        ("REPLACE", "Bãi"),
    ]


def test_extract_effectivity_keeps_relative_offsets_for_source_review(tmp_path):
    catalog_path, structure_dir = _fixture(tmp_path)
    content = (
        "Thông tư này có hiệu lực sau 15 ngày kể từ ngày ký. "
        "Quyết định này có hiệu lực từ ngày ký ban hành. "
        "Nghị định này có hiệu lực thi hành sau bốn mươi lăm (45) ngày, "
        "kể từ ngày đăng Công báo. "
        "Thông tư này có hiệu lực sau mười lăm ngày (15 ngày) kể từ ngày ký. "
        "Thông tư liên tịch này có hiệu lực từ ngày 01 tháng 03 năm 2026. "
        "Nghị quyết liên tịch này có hiệu lực từ ngày ký ban hành. "
        "Nghịđịnh này có hiệu lực từ ngày 02 tháng 03 năm 2026. "
        "Thông tư này có hiệu lực thi hành sau 45 (bốn mươi lăm) ngày kể từ ngày ký. "
        "Nghị quyết này có hiệu lực từ ngày được thông qua. "
        "Luật này có hiệu lực từ ngày 01 / 05 /2013. "
        "Thông tư này có hiệu lực kể ngày 15 tháng 02 năm 2026. "
        "Nghị định này có hiệu lực từ 01 tháng 04 năm 2026. "
        "Nghị quyết này có hiệu lực từ năm ngân sách 2027. "
        "Quyết định này có hiệu lực ngay. "
        "Nghị định này có hiệu lực kể từ ngày Luật Đất đai có hiệu lực thi hành. "
        "Khoản 2 Điều 3 Thông tư này có hiệu lực từ ngày 01 tháng 06 năm 2026. "
        "Chế độ quy định trong Thông tư này có hiệu lực từ ngày 02 tháng 06 năm 2026. "
        "III- ĐIỀU KHOẢN THI HÀNH 1- Thông tư này có hiệu lực từ ngày 03 tháng 06 năm 2026. "
        "Trước ngày Nghị định này có hiệu lực thi hành sau đó mới phát hiện vi phạm. "
        "Hợp đồng có hiệu lực sau 15 ngày kể từ ngày ký."
    )
    nodes_path = structure_dir / "structure_candidates.jsonl"
    node = json.loads(nodes_path.read_text(encoding="utf-8"))
    node["direct_content"] = content
    node["direct_content_sha256"] = hashlib.sha256(content.encode()).hexdigest()
    nodes_path.write_text(json.dumps(node) + "\n", encoding="utf-8")
    run_path = structure_dir / "run.json"
    run = json.loads(run_path.read_text(encoding="utf-8"))
    run["output_sha256"][nodes_path.name] = hashlib.sha256(nodes_path.read_bytes()).hexdigest()
    run_path.write_text(json.dumps(run), encoding="utf-8")

    output_dir = tmp_path / "relative-effectivity"
    result = extract_legal_candidates(catalog_path, structure_dir, output_dir)

    candidates = _jsonl(output_dir / "effectivity_candidates.jsonl")
    assert [
        (
            item["date_resolution_status"],
            item["relative_offset_days"],
            item["relative_anchor_raw"],
            item["effectivity_subject_kind"],
        )
        for item in candidates
    ] == [
        ("RELATIVE_OFFSET_UNRESOLVED", 15, "ký", "DOCUMENT"),
        ("RELATIVE_DATE_UNRESOLVED", None, None, "DOCUMENT"),
        (
            "RELATIVE_OFFSET_PUBLICATION_DATE_UNRESOLVED",
            45,
            "đăng Công báo",
            "DOCUMENT",
        ),
        ("RELATIVE_OFFSET_UNRESOLVED", 15, "ký", "DOCUMENT"),
        ("DATE_PARSED", None, None, "DOCUMENT"),
        ("RELATIVE_DATE_UNRESOLVED", None, None, "DOCUMENT"),
        ("DATE_PARSED", None, None, "DOCUMENT"),
        ("RELATIVE_OFFSET_UNRESOLVED", 45, "ký", "DOCUMENT"),
        ("RELATIVE_DATE_UNRESOLVED", None, None, "DOCUMENT"),
        ("DATE_PARSED", None, None, "DOCUMENT"),
        ("DATE_PARSED", None, None, "DOCUMENT"),
        ("DATE_PARSED", None, None, "DOCUMENT"),
        ("YEAR_ONLY_UNRESOLVED", None, None, "DOCUMENT"),
        ("RELATIVE_IMMEDIATE_UNRESOLVED", None, None, "DOCUMENT"),
        ("EFFECTIVITY_EXPRESSION_UNPARSED", None, None, "DOCUMENT"),
        ("DATE_PARSED", None, None, "PROVISION"),
        ("DATE_PARSED", None, None, "PROVISION"),
        ("DATE_PARSED", None, None, "DOCUMENT"),
    ]
    assert result["counts"]["discarded_effectivity_matches"] == 1


def test_extract_effectivity_accepts_repeated_ke_date_typo(tmp_path):
    catalog_path, structure_dir = _fixture(tmp_path)
    content = "Thông tư này có hiệu lực kể ngày kể từ ngày 01 tháng 01 năm 2009."
    nodes_path = structure_dir / "structure_candidates.jsonl"
    node = json.loads(nodes_path.read_text(encoding="utf-8"))
    node["direct_content"] = content
    node["direct_content_sha256"] = hashlib.sha256(content.encode()).hexdigest()
    nodes_path.write_text(json.dumps(node) + "\n", encoding="utf-8")
    run_path = structure_dir / "run.json"
    run = json.loads(run_path.read_text(encoding="utf-8"))
    run["output_sha256"][nodes_path.name] = hashlib.sha256(nodes_path.read_bytes()).hexdigest()
    run_path.write_text(json.dumps(run), encoding="utf-8")

    output_dir = tmp_path / "repeated-ke-date"
    extract_legal_candidates(catalog_path, structure_dir, output_dir)

    candidates = _jsonl(output_dir / "effectivity_candidates.jsonl")
    assert len(candidates) == 1
    assert candidates[0]["date_resolution_status"] == "DATE_PARSED"
    assert candidates[0]["date_normalized_candidate"] == "2009-01-01"


def test_extract_legal_candidates_rejects_operational_policy_and_meta_rules(tmp_path):
    catalog_path, structure_dir = _fixture(tmp_path)
    nodes_path = structure_dir / "structure_candidates.jsonl"
    base = json.loads(nodes_path.read_text(encoding="utf-8"))
    false_content = (
        "Bổ sung, sửa đổi nội dung chứng chỉ kiểm định viên; "
        "Sửa đổi, bổ sung danh mục nguyên liệu, vật tư khi cần thiết. "
        "Sửa đổi, bổ sung bảng giá đất khi cần thiết. "
        "Sửa đổi các nội dung sau đây của phép bay: đường hàng không. "
        "Bổ sung nội dung đổi giấy chứng nhận vào máy vi tính. "
        "Sửa đổi, bổ sung các quy định để đẩy nhanh tiến độ thực hiện. "
        "Bãi bỏ những quy định không phản ánh đúng thực tiễn, có chi phí thực hiện cao. "
        "b) Mẫu đơn tại khoản 2 Điều 30 có các thông tin đã có trong cơ sở dữ liệu thì "
        "các thông tin này được thay thế bằng mã số định danh cá nhân."
    )
    meta_content = "Bãi bỏ toàn bộ hoặc một phần văn bản."
    true_content = 'Sửa đổi, bổ sung điểm a khoản 1 như sau: "a) Nội dung mới".'
    rows = [
        base
        | {
            "node_candidate_id": "provision-candidate:false",
            "direct_content": false_content,
            "direct_content_sha256": hashlib.sha256(false_content.encode()).hexdigest(),
        },
        base
        | {
            "node_candidate_id": "provision-candidate:meta",
            "heading_text": "Điều 38. Hình thức xử lý văn bản quy phạm pháp luật",
            "direct_content": meta_content,
            "direct_content_sha256": hashlib.sha256(meta_content.encode()).hexdigest(),
        },
        base
        | {
            "node_candidate_id": "provision-candidate:true",
            "heading_text": "Điều 1. Sửa đổi, bổ sung một số điều",
            "direct_content": true_content,
            "direct_content_sha256": hashlib.sha256(true_content.encode()).hexdigest(),
        },
    ]
    nodes_path.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")
    run_path = structure_dir / "run.json"
    run = json.loads(run_path.read_text(encoding="utf-8"))
    run["output_sha256"][nodes_path.name] = hashlib.sha256(nodes_path.read_bytes()).hexdigest()
    run_path.write_text(json.dumps(run), encoding="utf-8")

    output_dir = tmp_path / "reviewed-false-positive-classes"
    extract_legal_candidates(catalog_path, structure_dir, output_dir)

    actions = _jsonl(output_dir / "legislative_action_candidates.jsonl")
    assert [(item["action_type"], item["source_context"]) for item in actions] == [
        ("AMEND", true_content)
    ]


def test_extract_legal_candidates_recovers_legacy_and_suspension_grammar(tmp_path):
    catalog_path, structure_dir = _fixture(tmp_path)
    content = (
        'Bổ sung khoản a mục 1 như sau: "a) Nội dung mới". '
        'Bổ sung thêm Điều 1A mới như sau: "Điều 1A. Nội dung mới". '
        "Bổ sung thêm Tiết 3. "
        'Điều 3 được sửa đổi, bổ sung: "Điều 3. Nội dung mới". '
        'Điểm c(viii) khoản 1 được sửa đổi, bổ sung như sau: "viii) Nội dung mới". '
        'Điều 27 được bổ sung khoản 3 như sau: "3. Nội dung mới". '
        "Bãi bỏ: Điểm a Khoản 1 Điều 4. "
        "Bỏ hình phạt tử hình ở các điều 111 và 139. "
        "Sửa đổi mức định lượng tối thiểu quy định tại khoản 1 Điều 3 như sau. "
        "Sửa đổi ví dụ tại điểm 1. "
        'Sửa đổi, bổ sung khoản (15) như sau: "(15) Nội dung mới". '
        "b) Sửa đổi và bãi bỏ một số điểm của khoản 2. "
        '3) Bổ sung Chương IVA vào sau Chương IV như sau: "Chương IVA". '
        "4) Thay thế Biểu số 120 bằng Biểu số 121. "
        'Thay thế đoạn "nội dung cũ" thành "nội dung mới" tại khoản 1 Điều 2. '
        "Ngưng hiệu lực thi hành Khoản 1 Điều 1 của Thông tư số 13/2015/TT-TEST. "
        "Các quy định liên quan đến chứng nhận an toàn chịu lực tại Điều 43 của "
        "Nghị định số 71/2010/NĐ-CP và quy định hướng dẫn chi tiết tại văn bản có "
        "liên quan được bãi bỏ kể từ ngày Nghị định này có hiệu lực. "
        "Nội dung quy định về Giấy phép đầu tư tại các văn bản hướng dẫn được thay thế "
        "tương ứng bằng Giấy chứng nhận đăng ký đầu tư. "
        "Khoản 10 Điều 1 được thực hiện khi quy định tại Điều 18 được bãi bỏ. "
        "Đình chỉ hiệu lực giấy phép hoạt động. "
        "Đình chỉ hiệu lực của quyết định chỉ định. "
        "Từ khi niêm yết danh sách cử tri, người dân được bổ sung tên vào danh sách. "
        "Mẫu số 03 Danh sách nhà thuốc được bổ sung thêm vào chuỗi nhà thuốc. "
        "Sửa đổi hoặc rút hồ sơ dự thầu theo quy định tại khoản 1 Điều 3. "
        "Sửa đổi hợp đồng theo quy định tại khoản 2 Điều 4. "
        "5) Bổ sung kinh phí hoạt động."
    )
    nodes_path = structure_dir / "structure_candidates.jsonl"
    node = json.loads(nodes_path.read_text(encoding="utf-8"))
    node["direct_content"] = content
    node["direct_content_sha256"] = hashlib.sha256(content.encode()).hexdigest()
    nodes_path.write_text(json.dumps(node) + "\n", encoding="utf-8")
    run_path = structure_dir / "run.json"
    run = json.loads(run_path.read_text(encoding="utf-8"))
    run["output_sha256"][nodes_path.name] = hashlib.sha256(nodes_path.read_bytes()).hexdigest()
    run_path.write_text(json.dumps(run), encoding="utf-8")

    output_dir = tmp_path / "legacy-and-suspension-grammar"
    extract_legal_candidates(catalog_path, structure_dir, output_dir)

    actions = _jsonl(output_dir / "legislative_action_candidates.jsonl")
    assert [item["action_type"] for item in actions] == [
        "ADD",
        "ADD",
        "ADD",
        "ADD",
        "ADD",
        "AMEND",
        "AMEND",
        "AMEND",
        "AMEND",
        "AMEND",
        "AMEND",
        "REPLACE",
        "REPLACE",
        "REPLACE",
        "REPEAL",
        "REPEAL",
        "REPEAL",
        "REPEAL",
        "SUSPEND",
    ]


def test_extract_legal_candidates_defers_vbhn_notes_to_reconciliation(tmp_path):
    catalog_path, structure_dir = _fixture(tmp_path, "01/VBHN-BNV")
    output_dir = tmp_path / "vbhn-filtered"

    result = extract_legal_candidates(catalog_path, structure_dir, output_dir)

    assert _jsonl(output_dir / "legislative_action_candidates.jsonl") == []
    assert _jsonl(output_dir / "effectivity_candidates.jsonl") == []
    assert result["counts"]["vbhn_structure_nodes_skipped"] == 1


def test_extract_legal_candidates_tolerates_drafting_typos_in_effectivity(tmp_path):
    """Kiểm tra nhận dạng mốc hiệu lực khi văn bản nguồn có lỗi chính tả lập quy."""
    catalog_path, structure_dir = _fixture(tmp_path)
    nodes_path = structure_dir / "structure_candidates.jsonl"

    nodes = [
        {
            "node_candidate_id": "node:1",
            "document_id": "document:one",
            "document_candidate_id": "vbpl:1",
            "identity_status": "UNIQUE_NUMBER",
            "artifact_id": "artifact-1",
            "source_locator": "$.data.p1",
            "direct_content": "Thông tư này có hiệu lực thi hành sau 45, kể từ ngày ký ban hành.",
            "direct_content_sha256": hashlib.sha256(
                "Thông tư này có hiệu lực thi hành sau 45, kể từ ngày ký ban hành.".encode()
            ).hexdigest(),
        },
        {
            "node_candidate_id": "node:2",
            "document_id": "document:one",
            "document_candidate_id": "vbpl:1",
            "identity_status": "UNIQUE_NUMBER",
            "artifact_id": "artifact-1",
            "source_locator": "$.data.p2",
            "direct_content": "Nghị định này có hiệu lực thi hành sau ngày 15 ngày, kể từ ngày đăng Công báo.",
            "direct_content_sha256": hashlib.sha256(
                "Nghị định này có hiệu lực thi hành sau ngày 15 ngày, kể từ ngày đăng Công báo.".encode()
            ).hexdigest(),
        },
        {
            "node_candidate_id": "node:3",
            "document_id": "document:one",
            "document_candidate_id": "vbpl:1",
            "identity_status": "UNIQUE_NUMBER",
            "artifact_id": "artifact-1",
            "source_locator": "$.data.p3",
            "direct_content": "Luật này có hiệu lực thi hành từ ngày 01 tháng 01 ngày 2012.",
            "direct_content_sha256": hashlib.sha256(
                "Luật này có hiệu lực thi hành từ ngày 01 tháng 01 ngày 2012.".encode()
            ).hexdigest(),
        },
    ]
    nodes_path.write_text("".join(json.dumps(n) + "\n" for n in nodes), encoding="utf-8")
    run_path = structure_dir / "run.json"
    run = json.loads(run_path.read_text())
    run["output_sha256"][nodes_path.name] = hashlib.sha256(nodes_path.read_bytes()).hexdigest()
    run_path.write_text(json.dumps(run), encoding="utf-8")

    output_dir = tmp_path / "typo-effectivity"
    extract_legal_candidates(catalog_path, structure_dir, output_dir)
    effectivities = _jsonl(output_dir / "effectivity_candidates.jsonl")

    assert len(effectivities) == 3
    # Ca 1: sau 45, kể từ ngày ký ban hành
    assert effectivities[0]["relative_offset_days"] == 45
    assert effectivities[0]["relative_anchor_raw"] == "ký ban hành"
    assert effectivities[0]["date_resolution_status"] == "RELATIVE_OFFSET_UNRESOLVED"

    # Ca 2: sau ngày 15 ngày, kể từ ngày đăng Công báo
    assert effectivities[1]["relative_offset_days"] == 15
    assert effectivities[1]["relative_anchor_raw"] == "đăng Công báo"
    assert (
        effectivities[1]["date_resolution_status"] == "RELATIVE_OFFSET_PUBLICATION_DATE_UNRESOLVED"
    )

    # Ca 3: từ ngày 01 tháng 01 ngày 2012
    assert effectivities[2]["date_normalized_candidate"] == "2012-01-01"
    assert effectivities[2]["date_resolution_status"] == "DATE_PARSED"


def test_effectivity_keeps_source_offsets_when_co_hieu_is_joined():
    from labor_law_rag.cross_document.legal_candidates import (
        _EFFECTIVITY_PATTERN,
        _effectivity_subject,
    )

    text = "Luật này cóhiệu lực thi hành kể từ ngày 01 tháng 01 năm 2003."
    match = _EFFECTIVITY_PATTERN.search(text)
    assert match is not None
    assert match["date"] == "01 tháng 01 năm 2003"
    assert text[match.start() : match.end()] == match.group()
    assert _effectivity_subject(text, match.group()) is not None


def test_document_cessation_is_action_but_subject_and_negation_are_preserved():
    from labor_law_rag.cross_document.legal_candidates import _is_direct_action

    for text, expected in [
        ("Nghị định số 38/2022/NĐ-CP hết hiệu lực kể từ ngày 01 tháng 7 năm 2024.", True),
        ("Thông tư hướng dẫn Nghị định số 145/2004/NĐ-CP hết hiệu lực.", False),
        ("Nghị định số 38/2022/NĐ-CP chưa hết hiệu lực.", False),
        ("Hợp đồng lao động hết hiệu lực.", False),
    ]:
        assert _is_direct_action("REPEAL", text, text.index("hết hiệu lực"), ()) is expected


@pytest.mark.parametrize(
    "text",
    [
        "Kể từ ngày Nghị định này có hiệu lực thi hành, các Nghị định sau đây hết hiệu lực thi hành:",
        "Các văn bản sau đây hết hiệu lực kể từ ngày Thông tư này có hiệu lực thi hành:",
    ],
)
def test_document_cessation_list_binds_parent_verb_and_child_source_segments(tmp_path, text):
    catalog, structure = _fixture(tmp_path)
    nodes_path = structure / "structure_candidates.jsonl"
    parent = _jsonl(nodes_path)[0]
    parent |= {
        "node_candidate_id": "parent",
        "node_type": "CLAUSE",
        "label_raw": "2",
        "heading_text": text,
        "structure_path": ["ARTICLE:2", "CLAUSE:2"],
        "parent_node_candidate_id": None,
        "direct_content": text,
        "direct_content_sha256": hashlib.sha256(text.encode()).hexdigest(),
    }
    child_text = "Nghị định số 01/2020/NĐ-CP quy định chi tiết Nghị định số 99/2019/NĐ-CP;"
    child = parent | {
        "node_candidate_id": "child",
        "node_type": "POINT",
        "label_raw": "a",
        "heading_text": child_text,
        "structure_path": ["ARTICLE:2", "CLAUSE:2", "POINT:a"],
        "parent_node_candidate_id": "parent",
        "source_locator": "$.data.documentContent.content.html_elements[2]",
        "direct_content": child_text,
        "direct_content_sha256": hashlib.sha256(child_text.encode()).hexdigest(),
        "direct_content_segments": [
            {
                "start": 0,
                "end": len(child_text),
                "locator": "$.data.documentContent.content.html_elements[2]",
                "source_start": 0,
                "source_end": len(child_text),
            }
        ],
    }
    nodes_path.write_text(json.dumps(parent) + "\n" + json.dumps(child) + "\n")
    run_path = structure / "run.json"
    run = json.loads(run_path.read_text())
    run["output_sha256"][nodes_path.name] = hashlib.sha256(nodes_path.read_bytes()).hexdigest()
    run_path.write_text(json.dumps(run))
    output = tmp_path / "list-actions"
    extract_legal_candidates(catalog, structure, output)
    actions = _jsonl(output / "legislative_action_candidates.jsonl")
    assert len(actions) == 1
    action = actions[0]
    assert action["document_list_operation"] is True
    assert action["asserting_node_candidate_id"] == "parent"
    assert action["source_list_item_node_candidate_id"] == "child"
    assert action["source_span_text"] == (
        "hết hiệu lực" if text.startswith("Các văn bản") else "hết hiệu lực thi hành"
    )
    assert action["source_context"] == text + " " + child_text
    assert action["source_context_segments"][-1]["locator"] == child["source_locator"]
    from labor_law_rag.cross_document.action_targets import _matches

    docs = {
        "old": {"number_normalized": "01/2020/NĐ-CP"},
        "nested": {"number_normalized": "99/2019/NĐ-CP"},
    }
    matches = _matches(
        action["source_context"],
        {"01/2020/NĐ-CP": ["old"], "99/2019/NĐ-CP": ["nested"]},
        {},
        docs,
        "REPEAL",
        document_list_operation=True,
    )
    assert [row["number_raw"] for row in matches] == ["01/2020/NĐ-CP"]


def test_article_amendment_header_does_not_hide_body_action_at_source_segment(tmp_path):
    catalog, structure = _fixture(tmp_path)
    path = structure / "structure_candidates.jsonl"
    node = _jsonl(path)[0]
    heading = "Sửa đổi, bổ sung Luật Phí và lệ phí số 97/2015/QH13"
    body = (
        "Bổ sung số thứ tự 36 và 37 vào sau số thứ tự 35 mục III phần B của Phụ lục số 01 như sau:"
    )
    content = heading + " " + body
    node |= {
        "node_type": "ARTICLE",
        "heading_text": "Điều 53. " + heading,
        "direct_content": content,
        "direct_content_sha256": hashlib.sha256(content.encode()).hexdigest(),
        "direct_content_segments": [
            {
                "start": 0,
                "end": len(heading),
                "locator": "html[0]",
                "source_start": 0,
                "source_end": len(heading),
            },
            {
                "start": len(heading) + 1,
                "end": len(content),
                "locator": "html[1]",
                "source_start": 0,
                "source_end": len(body),
            },
        ],
    }
    path.write_text(json.dumps(node) + "\n")
    receipt_path = structure / "run.json"
    receipt = json.loads(receipt_path.read_text())
    receipt["output_sha256"][path.name] = hashlib.sha256(path.read_bytes()).hexdigest()
    receipt_path.write_text(json.dumps(receipt))
    extract_legal_candidates(catalog, structure, tmp_path / "out")
    actions = _jsonl(tmp_path / "out/legislative_action_candidates.jsonl")
    assert [(a["action_type"], a["source_context"]) for a in actions] == [("ADD", body)]
    assert actions[0]["artifact_locator"] == "html[1]"
    assert content[actions[0]["source_context_start"] : actions[0]["source_context_end"]] == body
