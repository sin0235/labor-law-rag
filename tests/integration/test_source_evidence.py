"""Fixture tự động chỉ kiểm phần mềm, không được tính thành query benchmark."""

import gzip
import json

import pytest

from labor_law_rag.evaluation.cohort_sources import canonical, digest
from labor_law_rag.evaluation.source_evidence import (
    build_source_evidence,
    derive_source_label,
    score_source_label,
    verify_source_evidence,
)
from labor_law_rag.evaluation.source_qa import extract_official_qa

URL = "https://baochinhphu.vn/fixture.htm"
HTML = (
    '<div class="detail-time">2026-10-17</div><div class="detail-sapo">'
    'Chấm dứt hợp đồng lao động ngày 1/3/2022.</div><div class="detail-content">'
    "<p>Tôi được trợ cấp không?</p><p>Về vấn đề này, cơ quan trả lời:</p>"
    "<p>Người lao động chấm dứt tại thời điểm ngày 1/3/2022 theo Điều 46 Bộ luật "
    "Lao động năm 2019 và Điều 8 Nghị định 145/2020/NĐ-CP.</p>"
    "<p>Quy định: “Phần trích dẫn cần có đủ chữ”. Mốc chỉ ở đáp án: 1/1/2030.</p></div>"
).encode()


def _descriptor(root, name, raw, url="https://source.example/catalog"):
    path = root / name
    path.write_bytes(raw)
    return {
        "path": str(path),
        "source_url": url,
        "revision": digest(raw),
        "sha256": digest(raw),
        "locator": name,
        "checked_at": "2026-10-17T00:00:00+00:00",
    }


def _read(path):
    return [json.loads(line) for line in path.read_text().splitlines() if line]


def _fixture(tmp_path):
    source = _descriptor(tmp_path, "qa.html", HTML, URL)
    catalog = tmp_path / "catalog.json"
    catalog.write_bytes(
        canonical(
            {
                "namespace": "expand",
                "records": [
                    {
                        "source_id": "official-qa:fixture",
                        "source_url": URL,
                        "checked_at": source["checked_at"],
                        "raw_artifact": source,
                        "decoded_html_sha256": digest(HTML),
                        "publication_text": "2026-10-17",
                    }
                ],
            }
        )
    )
    config = tmp_path / "config.json"
    config.write_bytes(
        canonical(
            {
                "namespace": "expand",
                "scope": {
                    "discovery_instruments": [],
                    "rules": [
                        {
                            "id": "contract",
                            "pattern": "hợp đồng",
                            "instruments": [],
                            "decision": "IN_SCOPE",
                            "topic": "CONTRACT",
                        }
                    ],
                },
            }
        )
    )
    docs = [{"title": "Bộ Luật lao động số 45/2019/QH14", "number_normalized": "45/2019/QH14"}]
    identity = _descriptor(tmp_path, "identity.jsonl", b"".join(canonical(r) for r in docs))
    return catalog, config, identity, docs


def test_source_boundary_removes_answer_publication_and_related_widget():
    result = extract_official_qa(gzip.compress(HTML), URL)
    assert (
        result["question"] == "Chấm dứt hợp đồng lao động ngày 1/3/2022.\nTôi được trợ cấp không?"
    )
    assert "2030" not in result["question"] and "2026" not in result["question"]
    assert "2030" in result["reference_answer"]
    widget = b'<div type="RelatedNewsBox"><p>other question</p></div>'
    assert (
        extract_official_qa(HTML.replace(b"<p>T", widget + b"<p>T", 1), URL)["question"]
        == result["question"]
    )
    layout = b'<div class="detail__cquestion">Q</div><div class="detail__reply">A</div>'
    assert extract_official_qa(layout, "https://chinhsachonline.chinhphu.vn/x")["question"] == "Q"


@pytest.mark.parametrize(
    "footer",
    [
        "Chinhphu.vn",
        "* Thông tin chuyên mục có giá trị tham khảo với người đọc, không dùng làm tài liệu trong tố tụng pháp luật.",
    ],
)
def test_trailing_publisher_block_has_separate_provenance_and_never_enters_qa(footer):
    base = HTML.decode()
    raw = (
        base[:-6] + '<div style="text-align:right">' + footer + "</div><p></p><br></div>"
    ).encode()
    parsed = extract_official_qa(raw, URL)
    expected = extract_official_qa(HTML, URL)
    assert parsed["question"] == expected["question"]
    assert parsed["reference_answer"].strip() == expected["reference_answer"].strip()
    assert parsed["non_answer_blocks"] == [
        {
            "locator": ".detail-content > div:nth-of-type(1)",
            "text": footer,
            "reason_code": "PUBLISHER_FOOTER",
            "text_sha256": digest(footer.encode()),
        }
    ]
    misplaced = HTML.replace(b"<p>T", ("<div>" + footer + "</div><p>T").encode(), 1)
    with pytest.raises(ValueError, match="Layout"):
        extract_official_qa(misplaced, URL)


def test_unknown_footer_text_still_blocks_intake():
    raw = HTML.decode()[:-6] + "<div>Nội dung pháp lý ngoài paragraph chưa được kiểm</div></div>"
    with pytest.raises(ValueError, match="Layout"):
        extract_official_qa(raw.encode(), URL)


@pytest.mark.parametrize(
    "raw,url",
    [
        (HTML, "https://unknown.example/x"),
        (HTML.replace("Về vấn đề này,".encode(), b"missing"), URL),
        (HTML.replace(b"</div>", b"</div><div class='detail-sapo'>duplicate</div>", 1), URL),
        (HTML.replace(b"<p>T", b"<h2>extra</h2><p>T", 1), URL),
    ],
)
def test_unknown_or_ambiguous_layout_is_rejected(raw, url):
    with pytest.raises(ValueError):
        extract_official_qa(raw, url)


def test_labels_are_automatic_and_keep_temporal_completeness_unknown(tmp_path):
    catalog, config, identity, _ = _fixture(tmp_path)
    out = tmp_path / "output"
    manifest = build_source_evidence(catalog, config, tmp_path, out, identity_source=identity)
    assert manifest["review_required"] is False
    assert manifest["normative_gold_certified"] is False
    assert not any("review" in p.name for p in out.iterdir())
    assert manifest["counts"]["queries"] == 1
    label = _read(out / "labels.jsonl")[0]
    assert label["label_origin"] == "AUTO_SOURCE_DERIVED"
    assert label["temporal_applicability_gold"] is None
    assert label["alternative_evidence_sets"] is None
    assert label["source_article_keys"] == ["145/2020/NĐ-CP::article:8", "45/2019/QH14::article:46"]
    assert [d["date"] for d in label["question_time_mentions"]] == ["2022-03-01"]
    assert len(label["source_time_links"]) == 1
    assert label["source_quotes"][0]["text"] == "Phần trích dẫn cần có đủ chữ"
    assert set(_read(out / "queries.jsonl")[0]) == {"query_id", "question", "task_mode"}
    assert verify_source_evidence(out, tmp_path)["valid"] is True
    with pytest.raises(FileExistsError):
        build_source_evidence(catalog, config, tmp_path, out, identity_source=identity)


def test_missing_catalog_only_blocks_alias_not_qa_or_explicit_number(tmp_path):
    catalog, config, _, _ = _fixture(tmp_path)
    out = tmp_path / "output"
    manifest = build_source_evidence(catalog, config, tmp_path, out)
    assert manifest["counts"]["QA"] == 1
    label = _read(out / "labels.jsonl")[0]
    assert label["source_article_keys"] == ["145/2020/NĐ-CP::article:8"]
    assert any(m["binding_status"] == "UNMAPPED_ALIAS" for m in label["article_mentions"])


def test_bare_citation_and_ambiguous_year_never_get_silent_mapping(tmp_path):
    _, _, _, docs = _fixture(tmp_path)
    docs += [{"title": "Bộ luật lao động năm 2019", "number_normalized": "99/2019/QH14"}]
    case = {
        "query_id": "q",
        "case_checksum": "fixture",
        "family_id": "f",
        "question": "Hỏi?",
        "reference_answer": "Điều 46 Bộ luật Lao động năm 2019.\nĐiều 136 Bộ luật Lao động.",
    }
    label = derive_source_label(case, docs)
    assert label["source_article_keys"] == []
    assert [m["binding_status"] for m in label["article_mentions"]] == [
        "AMBIGUOUS_ALIAS",
        "MISSING_EXPLICIT_INSTRUMENT",
    ]


def test_answer_citations_cannot_change_question_scope_and_alias_needs_title_prefix(tmp_path):
    catalog, config, _, docs = _fixture(tmp_path)
    cfg = json.loads(config.read_bytes())
    cfg["scope"]["rules"][0]["instruments"] = ["45/2019/QH14"]
    config.write_bytes(canonical(cfg))
    manifest = build_source_evidence(catalog, config, tmp_path, tmp_path / "output")
    assert manifest["counts"]["queries"] == 1
    case = {
        "query_id": "q",
        "case_checksum": "fixture",
        "family_id": "f",
        "question": "Hỏi?",
        "reference_answer": "Điều 46 Bộ luật Lao động năm 2019.",
    }
    docs += [
        {"title": "Nghị định hướng dẫn Bộ luật Lao động", "number_normalized": "99/2019/NĐ-CP"}
    ]
    assert derive_source_label(case, docs)["source_article_keys"] == ["45/2019/QH14::article:46"]


def test_invalid_dates_and_dates_only_in_answer_are_not_input_facts():
    case = {
        "query_id": "q",
        "case_checksum": "fixture",
        "family_id": "f",
        "question": "Ngày 31/2/2022 hỏi thế nào?",
        "reference_answer": "Ngày 1/1/2030.",
    }
    label = derive_source_label(case, [])
    assert label["question_time_mentions"] == []
    assert label["source_time_links"] == []


def test_article_lists_keep_all_explicit_ids_and_source_offsets(tmp_path):
    _, _, _, docs = _fixture(tmp_path)
    answer = "Căn cứ các Điều 34, 35 và 36 của Bộ luật Lao động năm 2019."
    case = {
        "query_id": "q",
        "case_checksum": "fixture",
        "family_id": "f",
        "question": "Hỏi hợp đồng?",
        "reference_answer": answer,
    }
    label = derive_source_label(case, docs)
    assert label["source_article_keys"] == [f"45/2019/QH14::article:{i}" for i in [34, 35, 36]]
    for span in label["article_mentions"]:
        assert answer[span["start"] : span["end"]] == span["text"]


@pytest.mark.parametrize("joiner,expected", [("và", True), ("hoặc", False)])
def test_joint_evidence_requires_source_assertion_and_all_cited_articles(
    tmp_path, joiner, expected
):
    _, _, _, docs = _fixture(tmp_path)
    answer = (
        "Việc chi trả thực hiện theo quy định tại Điều 46 Bộ luật Lao động năm 2019 "
        f"{joiner} Điều 8 Nghị định 145/2020/NĐ-CP."
    )
    case = {
        "query_id": "q",
        "case_checksum": "fixture",
        "family_id": "f",
        "question": "Hỏi hợp đồng?",
        "reference_answer": answer,
    }
    label = derive_source_label(case, docs)
    assert bool(label["source_joint_bases"]) is expected
    assert label["alternative_evidence_sets"] is None
    if expected:
        basis = label["source_joint_bases"][0]
        assert set(basis["required_article_keys"]) == {
            "45/2019/QH14::article:46",
            "145/2020/NĐ-CP::article:8",
        }
        span = basis["source_span"]
        assert answer[span["start"] : span["end"]] == span["text"]
        partial = {
            "run_status": "COMPLETED",
            "contexts": [{"article_key": "45/2019/QH14::article:46", "text": "Nguồn thực"}],
        }
        assert score_source_label(label, partial)["source_joint_basis_completion"] == 0
        partial["contexts"].append(
            {"article_key": "145/2020/NĐ-CP::article:8", "text": "Nguồn thực"}
        )
        assert score_source_label(label, partial)["source_joint_basis_completion"] == 1


def test_law_abbreviation_with_explicit_year_requires_unique_catalog_binding():
    case = {
        "query_id": "q",
        "case_checksum": "fixture",
        "family_id": "f",
        "question": "Hỏi hợp đồng?",
        "reference_answer": "Theo Điều 31 Luật BHXH năm 2014.",
    }
    documents = [
        {"title": "Luật Bảo hiểm xã hội số 58/2014/QH13", "number_normalized": "58/2014/QH13"}
    ]
    assert derive_source_label(case, documents)["source_article_keys"] == [
        "58/2014/QH13::article:31"
    ]
    assert derive_source_label(case, [])["source_article_keys"] == []


def test_source_missing_facts_signal_does_not_become_global_expected_status():
    case = {
        "query_id": "q",
        "case_checksum": "fixture",
        "family_id": "f",
        "question": "Hỏi?",
        "reference_answer": "Câu hỏi không có đầy đủ thông tin về hợp đồng.\nVề trợ cấp: được hưởng.",
    }
    label = derive_source_label(case, [])
    assert label["source_status_signals"][0]["issue_binding"] == "UNKNOWN"
    assert label["source_status_signals"][0]["assessment"] == "UNCONFIRMED"
    assert label["source_status_signals"][0]["warning_eligible"] is False
    assert "expected_status" not in label


@pytest.mark.parametrize(
    "answer,assessment,reason",
    [
        (
            "Nguồn trích: “Nếu không có đầy đủ thông tin về hợp đồng thì phải bổ sung”.",
            "EXCLUDED",
            "QUOTED_TEXT_NOT_CASE_FINDING",
        ),
        (
            "Nếu câu hỏi không có đầy đủ thông tin về hợp đồng thì phải bổ sung.",
            "EXCLUDED",
            "HYPOTHETICAL_NOT_CASE_FINDING",
        ),
        (
            "Không phải là câu hỏi không có đầy đủ thông tin về hợp đồng; dữ kiện đã rõ.",
            "EXCLUDED",
            "NEGATED_MISSING_INFORMATION_ASSERTION",
        ),
        (
            "Không có đầy đủ thông tin về hợp đồng.",
            "UNCONFIRMED",
            "NO_CORROBORATING_CONSEQUENCE_OR_ISSUE",
        ),
        (
            (
                "b) Không cung cấp hoặc cung cấp không đầy đủ thông tin về đóng bảo hiểm xã hội "
                "bắt buộc của người lao động khi người lao động hoặc tổ chức công đoàn yêu cầu."
            ),
            "EXCLUDED",
            "INFORMATION_DISCLOSURE_NOT_CASE_FINDING",
        ),
        (
            (
                "Câu hỏi không có đầy đủ thông tin về hợp đồng nên không đủ cơ sở để trả lời cụ thể; "
                "bạn đã cung cấp đầy đủ thông tin."
            ),
            "CONFLICT",
            "COUNTEREVIDENCE_REQUIRES_RESOLUTION",
        ),
    ],
)
def test_missing_information_counterexamples_never_create_warnings(answer, assessment, reason):
    case = {
        "query_id": "fixture",
        "case_checksum": "fixture",
        "family_id": "fixture",
        "question": "Tôi hỏi về hợp đồng?",
        "reference_answer": answer,
    }
    signal = derive_source_label(case, [])["source_status_signals"][0]
    assert signal["assessment"] == assessment
    assert signal["reason_code"] == reason
    assert signal["warning_eligible"] is False
    assert signal["expected_status_eligible"] is False
    assert answer[signal["start"] : signal["end"]] == signal["text"]


def test_source_limitation_is_corroborated_only_for_its_question_topic():
    question = "Tôi thử việc hai tháng. Tôi được trả BHXH và trợ cấp thôi việc không?"
    answer = (
        "Về BHXH, câu hỏi của bạn không có đầy đủ thông tin cần thiết về hợp đồng thử việc "
        "nên không đủ cơ sở để trả lời cụ thể.\nVề trợ cấp thôi việc: không được hưởng."
    )
    case = {
        "query_id": "q",
        "case_checksum": "fixture",
        "family_id": "fixture",
        "question": question,
        "reference_answer": answer,
    }
    label = derive_source_label(case, [])
    signal = label["source_status_signals"][0]
    assert signal["assessment"] == "CORROBORATED_SOURCE_LIMITATION"
    assert signal["missing_field"] == "hợp đồng thử việc"
    assert signal["issue_binding"] == "QUESTION_TOPIC_ANCHORED"
    assert "trợ cấp thôi việc" not in signal["source_paragraph_span"]["text"]
    assert signal["warning_eligible"] is False
    assert "expected_status" not in label
    for span in signal["question_topic_spans"]:
        assert question[span["start"] : span["end"]] == span["text"]
    for span in signal["source_consequence_spans"]:
        assert answer[span["start"] : span["end"]] == span["text"]


def test_information_disclosure_pattern_keeps_actual_question_limitation():
    case = {
        "query_id": "q",
        "case_checksum": "fixture",
        "family_id": "fixture",
        "question": "Tôi hỏi về loại hợp đồng nào?",
        "reference_answer": "Câu hỏi của bạn cung cấp không đầy đủ thông tin về loại hợp đồng "
        "nên không đủ cơ sở để trả lời cụ thể.",
    }
    signal = derive_source_label(case, [])["source_status_signals"][0]
    assert signal["assessment"] == "CORROBORATED_SOURCE_LIMITATION"
    assert signal["warning_eligible"] is False


def test_information_already_explicitly_supplied_is_counterevidence():
    question = "Loại hợp đồng: hợp đồng thử việc. Tôi được trả BHXH không?"
    answer = (
        "Câu hỏi của bạn không có đầy đủ thông tin về loại hợp đồng nên không đủ cơ sở "
        "để trả lời cụ thể."
    )
    case = {
        "query_id": "q",
        "case_checksum": "fixture",
        "family_id": "fixture",
        "question": question,
        "reference_answer": answer,
    }
    signal = derive_source_label(case, [])["source_status_signals"][0]
    assert signal["assessment"] == "CONFLICT"
    assert signal["counterevidence"]["question_supplied_field_spans"]
    assert signal["warning_eligible"] is False


def test_scoring_has_separate_denominators_and_does_not_claim_applicability(tmp_path):
    catalog, config, identity, _ = _fixture(tmp_path)
    out = tmp_path / "output"
    build_source_evidence(catalog, config, tmp_path, out, identity_source=identity)
    label = _read(out / "labels.jsonl")[0]
    pred = {
        "run_status": "COMPLETED",
        "contexts": [
            {"article_key": "45/2019/QH14::article:46", "text": label["source_quotes"][0]["text"]},
            {"article_key": "145/2020/NĐ-CP::article:8", "text": ""},
        ],
    }
    scores = score_source_label(label, pred)
    assert scores["source_citation_recall_context"] == 0.5
    assert scores["source_quote_exact_coverage"] == 1
    assert scores["source_date_instrument_concordance"] == 0.5
    assert "temporal_applicability" not in scores
    assert "complete_evidence_set" not in scores
    assert set(score_source_label(label, None).values()) == {0}
    assert set(score_source_label(label, {**pred, "run_status": "RUN_FAILURE"}).values()) == {0}
    label.update(source_article_keys=[], source_quotes=[], source_time_links=[])
    assert score_source_label(label, None) == {}


@pytest.mark.parametrize("filename", ["queries.jsonl", "labels.jsonl", "train_exclusions.jsonl"])
def test_payload_tamper_is_rejected(tmp_path, filename):
    catalog, config, identity, _ = _fixture(tmp_path)
    out = tmp_path / "output"
    build_source_evidence(catalog, config, tmp_path, out, identity_source=identity)
    (out / filename).write_bytes(b"{}\n")
    with pytest.raises(ValueError, match="checksum"):
        verify_source_evidence(out, tmp_path)


def test_rehashed_labels_still_have_to_match_the_source_algorithm(tmp_path):
    catalog, config, identity, _ = _fixture(tmp_path)
    out = tmp_path / "output"
    build_source_evidence(catalog, config, tmp_path, out, identity_source=identity)
    path = out / "labels.jsonl"
    row = _read(path)[0]
    row["source_article_keys"] = ["invented"]
    path.write_bytes(canonical(row))
    manifest = json.loads((out / "manifest.json").read_bytes())
    manifest["files_sha256"]["labels.jsonl"] = digest(path.read_bytes())
    (out / "manifest.json").write_bytes(canonical(manifest))
    with pytest.raises(ValueError, match="Nhãn/input"):
        verify_source_evidence(out, tmp_path)


def test_changed_raw_source_is_rejected_before_creation(tmp_path):
    catalog, config, _, _ = _fixture(tmp_path)
    (tmp_path / "qa.html").write_bytes(HTML + b"changed")
    with pytest.raises(ValueError, match="Checksum"):
        build_source_evidence(catalog, config, tmp_path, tmp_path / "output")
    assert not (tmp_path / "output").exists()


@pytest.mark.parametrize("same_answer", [True, False])
def test_duplicate_inputs_are_grouped_and_reference_conflicts_remain_in_ledger(
    tmp_path, same_answer
):
    import copy

    catalog, config, identity, _ = _fixture(tmp_path)
    payload = json.loads(catalog.read_bytes())
    duplicate = copy.deepcopy(payload["records"][0])
    duplicate["source_id"] = "official-qa:duplicate"
    duplicate["source_url"] += "?copy=1"
    if not same_answer:
        raw = HTML.replace(
            "Phần trích dẫn cần có đủ chữ".encode(), "Nội dung đáp án khác hoàn toàn".encode()
        )
        duplicate["raw_artifact"] = _descriptor(
            tmp_path, "changed_answer.html", raw, duplicate["source_url"]
        )
        duplicate["decoded_html_sha256"] = digest(raw)
    payload["records"].append(duplicate)
    catalog.write_bytes(canonical(payload))
    output = tmp_path / "output"
    manifest = build_source_evidence(catalog, config, tmp_path, output, identity_source=identity)
    assert manifest["counts"]["source_cases"] == 2
    assert manifest["counts"]["families"] == 1
    records = _read(output / "records.jsonl")
    if same_answer:
        assert manifest["counts"]["queries"] == 1
        assert sorted(r["disposition"] for r in records) == ["ALIAS", "SELECTED"]
    else:
        assert manifest["counts"]["queries"] == 0
        assert all(r["disposition"] == "REFERENCE_CONFLICT" for r in records)
    assert len(_read(output / "train_exclusions.jsonl")) == 2
    assert verify_source_evidence(output, tmp_path)["valid"] is True


def test_vle_missing_native_context_can_only_enter_declared_new_source_setting(tmp_path):
    catalog, config, identity, _ = _fixture(tmp_path)
    questions = {
        "id1": {
            "question": "Hợp đồng lao động chấm dứt thế nào?",
            "answer": "Đáp án kế thừa nguyên bản.",
            "contexts": {
                "0": {"Số hiệu:": "45/2019/QH14", "điều": "34", "content": "missing.json"}
            },
        }
    }
    questions["bad"] = {"question": "Hợp đồng lao động?", "answer": None, "contexts": {}}
    source = _descriptor(tmp_path, "vle.json", canonical(questions))
    value = json.loads(catalog.read_bytes())
    value["question_sources"] = [
        {
            "source_id": "vle",
            "format": "vilegalexperts",
            "revision": source["revision"],
            "questions": source,
        }
    ]
    catalog.write_bytes(canonical(value))
    out = tmp_path / "output"
    manifest = build_source_evidence(catalog, config, tmp_path, out, identity_source=identity)
    assert manifest["counts"]["queries"] == 2
    assert manifest["counts"]["source_cases"] == 3
    assert any(r["disposition"] == "QUARANTINED_SOURCE_LABEL" for r in _read(out / "records.jsonl"))
    assert manifest["setting"] == "TLCN_CORPUS_SOURCE_REFERENCE_STUDY"
    assert manifest["normative_gold_certified"] is False
    label = next(r for r in _read(out / "labels.jsonl") if r["provided_article_keys"])
    assert label["provided_article_keys"] == ["45/2019/QH14::article:34"]
    case = next(r for r in _read(out / "records.jsonl") if r.get("source_record_id") == "id1")
    assert case["native_content_equivalence"] == "NOT_ESTABLISHED"
    assert case["reference_answer"] == questions["id1"]["answer"]
    assert "missing.json" not in (out / "queries.jsonl").read_text()
    assert verify_source_evidence(out, tmp_path)["valid"] is True


def test_exposure_propagates_to_same_article_family_without_changing_labels(tmp_path):
    catalog, config, identity, _ = _fixture(tmp_path)
    inventory = {
        "schema_version": 1,
        "namespace": "expand",
        "complete": False,
        "records": [
            {
                "record_id": "known_case",
                "article_keys": ["45/2019/QH14::article:46"],
                "role": "TUNING",
            }
        ],
    }
    descriptor = _descriptor(tmp_path, "inventory.json", canonical(inventory))
    value = json.loads(config.read_bytes())
    value["training_inventory"] = descriptor
    config.write_bytes(canonical(value))
    out = tmp_path / "output"
    manifest = build_source_evidence(catalog, config, tmp_path, out, identity_source=identity)
    assert manifest["exposure_status"] == "AUDITED_DECLARED_INVENTORY"
    assert manifest["exposure_inventory_complete"] is False
    assert manifest["counts"]["development_exposed_queries"] == 1
    label = _read(out / "labels.jsonl")[0]
    assert label["evaluation_role"] == "DEVELOPMENT_EXPOSED"
    assert label["source_article_keys"] == ["145/2020/NĐ-CP::article:8", "45/2019/QH14::article:46"]
    assert _read(out / "groups.jsonl")[0]["exposure_matches"][0]["role"] == "TUNING"
    assert verify_source_evidence(out, tmp_path)["valid"] is True


@pytest.mark.parametrize("config_suffix", ["", "_v2"])
@pytest.mark.parametrize(
    "question,in_scope",
    [
        ("Công ty yêu cầu tôi ký hợp đồng lao động và đóng BHXH thế nào?", True),
        ("Tôi được hưởng trợ cấp thất nghiệp sau khi nghỉ việc không?", True),
        ("Doanh nghiệp có phải truy đóng BHXH cho người lao động không?", True),
        ("Ông Hòa đã đóng BHXH 21 năm, chết ngày 2/12/2012, chế độ thế nào?", False),
        ("Tôi là công chức, đóng BHXH và chuyển chức danh có được cộng lương không?", False),
        ("Tôi mua BHXH tự nguyện thì mức đóng hằng tháng bao nhiêu?", False),
        ("Bố mẹ có quyền chấm dứt việc nuôi con nuôi hay không?", False),
        ("Ký kết hợp đồng mua bán nhà cần công chứng không?", False),
    ],
)
def test_project_source_scope_does_not_expand_to_unrelated_insurance_or_contracts(
    question, in_scope, config_suffix
):
    from pathlib import Path

    from labor_law_rag.evaluation.cohort import _scope

    config = json.loads(
        (
            Path(__file__).resolve().parents[2]
            / f"configs/evaluation/expand_source_reference_2026-10-17{config_suffix}.json"
        ).read_bytes()
    )
    row = {"question": question, "instrument_ids": []}
    assert (_scope(row, config) == "IN_SCOPE_BY_RULE") is in_scope


@pytest.mark.parametrize(
    "question",
    [
        "Tôi đã làm hợp đồng lao động, nay trúng tuyển viên chức, thời gian cũ có được tính xếp lương không?",
        "Công ty tạm dừng do COVID-19, không đóng BHXH; tôi có được hỗ trợ theo Nghị quyết 116/NQ-CP không?",
    ],
)
def test_source_scope_keeps_overlap_with_public_service_or_exceptional_support_as_candidate(
    question,
):
    from pathlib import Path

    from labor_law_rag.evaluation.cohort import _scope

    config = json.loads(
        (
            Path(__file__).resolve().parents[2]
            / "configs/evaluation/expand_source_reference_2026-10-17_v2.json"
        ).read_bytes()
    )
    row = {"question": question, "instrument_ids": []}
    assert _scope(row, config) == "CANDIDATE"
    assert len(row["rule_ids"]) >= 2
