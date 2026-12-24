"""Kiểm ranh giới nguồn và đối chứng; không chạy model hoặc tạo câu eval giả."""

import copy

import pytest

from labor_law_rag.evaluation.cohort_sources import canonical, digest, strict_json
from labor_law_rag.evaluation.source_gold_author import (
    _bank,
    _candidates,
    _case_pack,
    _countercheck,
    _discovery,
    _parse,
    _prompt_keys,
    _review,
)
from tests.integration.test_source_gold import _fixture


def test_author_bank_freezes_only_primary_spans_and_rejects_invented_ids(tmp_path):
    dataset, pack_path, pack = _fixture(tmp_path)
    sources, clauses, gaps = _bank({"sources": pack["sources"]}, tmp_path)
    assert not gaps and len(clauses) == 2
    assert {row["article_key"] for row in clauses.values()} == {
        "38/2022/NĐ-CP::article:1",
        "38/2022/NĐ-CP::article:2",
    }
    query = strict_json((dataset / "queries.jsonl").read_bytes())
    parent = strict_json((dataset / "labels.jsonl").read_bytes())
    case = pack["cases"][0]
    value = {
        "status": "ANNOTATED",
        "issue_coverage": case["issue_coverage"],
        "issues": copy.deepcopy(case["issues"]),
    }
    derived = _case_pack(
        value,
        query,
        parent,
        pack["sources"],
        pack["clauses"],
        digest((dataset / "manifest.json").read_bytes()),
        dataset,
        tmp_path,
    )
    assert derived is not None
    assert derived["cases"] == [case]
    value["issues"][0]["alternative_evidence_sets"][0][0]["clause_id"] = "invented"
    with pytest.raises(KeyError):
        _case_pack(
            value,
            query,
            parent,
            sources,
            clauses,
            pack["source_manifest_sha256"],
            dataset,
            tmp_path,
        )
    assert pack_path.is_file()


def test_author_bank_does_not_attach_appendix_or_template_articles_to_main_law(tmp_path):
    _dataset, _path, pack = _fixture(tmp_path)
    source = next(iter(pack["sources"].values()))
    path = tmp_path / source["path"]
    payload = strict_json(path.read_bytes())
    payload["data"]["documentContent"]["content"] += (
        "<p>Nội dung Điều có dẫn Phụ lục I.</p><h4>Phụ lục I</h4>"
        "<p>Điều 99. Điều khoản trong mẫu hợp đồng.</p><p>Chỉ có trong phụ lục.</p>"
    )
    path.write_bytes(canonical(payload))
    source["sha256"] = digest(path.read_bytes())
    _sources, clauses, gaps = _bank({"sources": pack["sources"]}, tmp_path)
    assert any("có dẫn Phụ lục I" in c["text"] for c in clauses.values())
    assert all(
        "Điều 99" not in c["text"] and "Chỉ có trong phụ lục" not in c["text"]
        for c in clauses.values()
    )
    assert any(g["reason"] == "APPENDIX_LOCATOR_NOT_SUPPORTED" for g in gaps)


def test_author_rejects_legacy_bank_clause_that_labels_appendix_as_last_article(tmp_path):
    dataset, _path, pack = _fixture(tmp_path)
    source_id, source = next(iter(pack["sources"].items()))
    path = tmp_path / source["path"]
    payload = strict_json(path.read_bytes())
    payload["data"]["documentContent"]["content"] += (
        "<p>Phụ lục I</p><p>Nội dung chỉ thuộc phụ lục.</p>"
    )
    path.write_bytes(canonical(payload))
    source["sha256"] = digest(path.read_bytes())
    pack["clauses"]["annex"] = {
        "source_id": source_id,
        "article_key": "38/2022/NĐ-CP::article:2",
        "text": "Nội dung chỉ thuộc phụ lục.",
    }
    case = copy.deepcopy(pack["cases"][0])
    case["issues"][0]["alternative_evidence_sets"][0].append(
        {"clause_id": "annex", "role": "DIRECT_RULE"}
    )
    query = strict_json((dataset / "queries.jsonl").read_bytes())
    parent = strict_json((dataset / "labels.jsonl").read_bytes())
    with pytest.raises(ValueError, match="phụ lục không được gán"):
        _case_pack(
            {
                "status": "ANNOTATED",
                "issue_coverage": case["issue_coverage"],
                "issues": case["issues"],
            },
            query,
            parent,
            pack["sources"],
            pack["clauses"],
            pack["source_manifest_sha256"],
            dataset,
            tmp_path,
        )


@pytest.mark.parametrize(
    "checks",
    [
        None,
        [],
        [{"issue_id": "i", "field": "f", "confirmed": False}],
        [{"issue_id": "i", "field": "f", "confirmed": "true"}],
        [{"issue_id": "i", "field": "f", "confirmed": True}] * 2,
    ],
)
def test_unconfirmed_missing_fact_is_unknown_not_negative(checks):
    fact = {"field": "f", "state": "MISSING", "rationale": "Cần đối chứng."}
    case = {"issues": [{"issue_id": "i", "fact_requirements": [fact]}]}
    _countercheck(case, {"checks": checks})
    assert fact["state"] == "UNKNOWN"


def test_countercheck_requires_matching_issue_and_field():
    fact = {"field": "f", "state": "MISSING", "rationale": "Có hai nhánh nguồn."}
    case = {"issues": [{"issue_id": "i", "fact_requirements": [fact]}]}
    _countercheck(
        case,
        {
            "checks": [
                {
                    "issue_id": "i",
                    "field": "f",
                    "confirmed": True,
                    "rationale": "Hai nhánh đổi kết quả theo căn cứ gốc.",
                }
            ]
        },
    )
    assert fact["state"] == "MISSING"
    with pytest.raises(ValueError, match="trùng key"):
        _parse('{"status":"SOURCE_GAP","status":"ANNOTATED"}')


def test_author_rejects_a_sufficient_set_containing_only_a_list_introduction(tmp_path):
    dataset, _path, pack = _fixture(tmp_path)
    query = strict_json((dataset / "queries.jsonl").read_bytes())
    parent = strict_json((dataset / "labels.jsonl").read_bytes())
    clauses = copy.deepcopy(pack["clauses"])
    clauses["a"]["text"] = "Hồ sơ bao gồm:"
    issues = copy.deepcopy(pack["cases"][0]["issues"])
    issues[0]["alternative_evidence_sets"] = [[{"clause_id": "a", "role": "DIRECT_RULE"}]]
    value = {"status": "ANNOTATED", "issue_coverage": "COMPLETE", "issues": issues}
    with pytest.raises(ValueError, match="chapeau mở danh sách"):
        _case_pack(
            value,
            query,
            parent,
            pack["sources"],
            clauses,
            pack["source_manifest_sha256"],
            dataset,
            tmp_path,
        )


def test_candidate_budget_retains_distinct_question_fact():
    """Không để nhiều đoạn chung đẩy mất quy định về một tình tiết riêng."""
    clauses = {
        f"c{i:02}": {
            "source_id": "s",
            "article_key": "LAW::article:8",
            "text": "Trợ cấp thôi việc khi chấm dứt hợp đồng lao động. " * 3,
        }
        for i in range(28)
    }
    clauses["trial"] = {
        "source_id": "s",
        "article_key": "LAW::article:8",
        "text": "Thời gian thử việc được tính trong thời gian làm việc thực tế.",
    }
    for i in range(20):
        clauses[f"temporal{i}"] = {
            "source_id": "s",
            "article_key": "LAW::article:99",
            "text": f"Hiệu lực thi hành và chuyển tiếp trường hợp {i}.",
        }
    keys = _candidates(
        "Chấm dứt hợp đồng lao động có tính thời gian thử việc để trả trợ cấp thôi việc không?",
        {"source_article_keys": ["LAW::article:8"]},
        clauses,
        _discovery(clauses),
    )
    assert "trial" in keys[:24]
    assert len(keys) == len(set(keys))


def test_source_support_review_keeps_only_confirmed_issues_and_unknown_facts():
    case = {
        "issue_coverage": "COMPLETE",
        "issues": [
            {"issue_id": "i1", "fact_requirements": []},
            {
                "issue_id": "i2",
                "fact_requirements": [
                    {"field": "f", "state": "MISSING", "rationale": "Cần đối chứng."}
                ],
            },
        ],
    }
    response = {
        "issues": [
            {"issue_id": "i1", "supported": False, "rationale": "Nguồn không hỗ trợ issue này."},
            {
                "issue_id": "i2",
                "supported": True,
                "rationale": "Nguồn hỗ trợ quy tắc có điều kiện.",
            },
        ],
        "checks": [],
        "coverage_confirmed": False,
    }
    assert _review(case, response)
    assert case["issue_coverage"] == "PARTIAL"
    assert [i["issue_id"] for i in case["issues"]] == ["i2"]
    assert case["issues"][0]["fact_requirements"][0]["state"] == "UNKNOWN"
    assert not _review(case, {"issues": response["issues"] * 2, "coverage_confirmed": True})


def test_candidates_cover_each_cited_article_before_repeating_one_article():
    clauses = {
        f"dominant{i}": {
            "source_id": "s",
            "article_key": "LAW::article:1",
            "text": "Hợp đồng lao động và trợ cấp thôi việc.",
        }
        for i in range(40)
    }
    references = ["LAW::article:1"]
    for i in range(2, 12):
        key = f"article{i}"
        references.append("LAW::article:" + str(i))
        clauses[key] = {
            "source_id": "s",
            "article_key": references[-1],
            "text": f"Điều kiện khác thứ {i}.",
        }
    keys = _candidates(
        "Hợp đồng lao động và trợ cấp thôi việc?",
        {"source_article_keys": references},
        clauses,
        _discovery(clauses),
    )
    assert {clauses[key]["article_key"] for key in keys[:11]} == set(references)


def test_rule_lookup_prioritizes_cited_body_over_unrequested_effectivity():
    clauses = {
        f"body{i:02}": {
            "source_id": "s",
            "article_key": "LAW::article:1",
            "text": f"Hợp đồng lao động có điều kiện thứ {i}.",
        }
        for i in range(24)
    }
    for i in range(12):
        clauses[f"time{i:02}"] = {
            "source_id": "s",
            "article_key": "LAW::article:99",
            "text": f"Hiệu lực thi hành và chuyển tiếp số {i}.",
        }
    keys = _candidates(
        "Hợp đồng lao động có điều kiện nào?",
        {"source_article_keys": ["LAW::article:1"]},
        clauses,
        _discovery(clauses),
    )
    assert all(key.startswith("body") for key in keys[:24])
    dated = _candidates(
        "Hợp đồng lao động tại năm 2020 có điều kiện nào?",
        {"source_article_keys": ["LAW::article:1"]},
        clauses,
        _discovery(clauses),
    )
    assert any(key.startswith("time") for key in dated[:24])


def test_prompt_budget_can_include_more_than_24_short_paragraphs():
    class Tokenizer:
        def apply_chat_template(self, messages, *, return_dict=True, **_kwargs):
            tokens = range(sum(len(message["content"]) for message in messages))
            return {"input_ids": tokens, "attention_mask": tokens} if return_dict else tokens

    clauses = {f"c{i}": {"text": f"Quy định ngắn {i}."} for i in range(100)}
    tokenizer = Tokenizer()
    keys = _prompt_keys("Câu hỏi ngắn?", list(clauses), clauses, tokenizer)
    from labor_law_rag.evaluation.source_gold_author import _messages

    assert len(keys) > 24
    assert (
        len(
            tokenizer.apply_chat_template(
                _messages("Câu hỏi ngắn?", keys, clauses), return_dict=False
            )
        )
        <= 7900
    )
    assert (
        len(
            tokenizer.apply_chat_template(
                _messages("Câu hỏi ngắn?", list(clauses)[: len(keys) + 1], clauses),
                return_dict=False,
            )
        )
        > 7900
    )


def test_source_quotes_only_prioritize_literal_matches_in_cited_articles():
    clauses = {
        f"common{i}": {
            "source_id": "s",
            "article_key": "LAW::article:8",
            "text": "Trợ cấp thôi việc khi chấm dứt hợp đồng lao động.",
        }
        for i in range(35)
    }
    quote = "Thời gian thử việc được tính trong thời gian làm việc thực tế."
    clauses["quoted"] = {"source_id": "s", "article_key": "LAW::article:8", "text": quote}
    clauses["other"] = {"source_id": "other", "article_key": "OTHER::article:1", "text": quote}
    parent = {
        "source_article_keys": ["LAW::article:8"],
        "source_quotes": [{"origin": "SOURCE_EXPLICIT_QUOTATION", "text": quote}],
    }
    keys = _candidates(
        "Trợ cấp thôi việc khi chấm dứt hợp đồng lao động thế nào?",
        parent,
        clauses,
        _discovery(clauses),
    )
    assert keys[0] == "quoted"
    assert "other" not in keys[:2]
    assert clauses["quoted"]["text"] == quote


def test_related_article_keeps_short_conditions_before_unrelated_source():
    clauses = {
        "seed": {"source_id": "s", "article_key": "LAW::article:1", "text": "Sửa đổi hợp đồng."},
        "lead": {
            "source_id": "s",
            "article_key": "LAW::article:2",
            "text": "Phụ lục hợp đồng lao động.",
        },
        "condition": {"source_id": "s", "article_key": "LAW::article:2", "text": "b) Đi học;"},
        "other": {
            "source_id": "other",
            "article_key": "OTHER::article:2",
            "text": "Phụ lục hợp đồng lao động tăng lương và thời gian báo trước.",
        },
    }
    keys = _candidates(
        "Phụ lục hợp đồng lao động tăng lương có cần báo trước không?",
        {"source_article_keys": ["LAW::article:1"]},
        clauses,
        _discovery(clauses),
    )
    assert keys.index("lead") < keys.index("condition") < keys.index("other")


def test_prompt_budget_never_clips_a_long_source_paragraph():
    class Tokenizer:
        def apply_chat_template(self, messages, **_kwargs):
            return range(sum(len(message["content"]) for message in messages))

    clauses = {"long": {"text": "Nguyên văn không được cắt. " * 1000}}
    assert _prompt_keys("Câu hỏi?", ["long"], clauses, Tokenizer()) == []
    with pytest.raises(ValueError, match="trước khi chọn căn cứ"):
        _prompt_keys("Câu hỏi quá dài. " * 1000, [], clauses, Tokenizer())


def test_bank_keeps_original_paragraphs_without_character_windows(tmp_path):
    _dataset, _pack_path, pack = _fixture(tmp_path)
    source = pack["sources"]["s"]
    path = tmp_path / "expand" / "law.json"
    payload = strict_json(path.read_bytes())
    first = "1. Điều kiện riêng thứ nhất. " + "Nguyên văn dài phải giữ đủ. " * 200
    second = "2. Điều kiện khác không được ép vào cùng tập bằng chứng."
    payload["data"]["documentContent"]["content"] = (
        "<p>Điều 1. Các điều kiện.</p><p>" + first + "</p><p>" + second + "</p>"
        "<p>Điều 2. Quy định khác.</p>"
    )
    path.write_bytes(canonical(payload))
    source["sha256"] = source["revision"] = digest(path.read_bytes())
    _sources, clauses, gaps = _bank({"sources": {"s": source}}, tmp_path)
    assert not gaps
    article = [
        r["text"] for r in clauses.values() if r["article_key"] == "38/2022/NĐ-CP::article:1"
    ]
    assert article == ["Điều 1. Các điều kiện.", first.strip(), second]


def test_future_outcome_guidance_and_negative_countercheck_keep_unknown():
    from labor_law_rag.evaluation.source_gold_author import REVIEW_INSTRUCTION, _messages

    prompt = _messages("Sau khi nghỉ việc tôi muốn hưởng trợ cấp thì sao?", [], {})[0]["content"]
    assert "không đòi người hỏi biết trước kết quả" in prompt
    assert "không phải dữ kiện quá khứ còn thiếu" in REVIEW_INSTRUCTION
    fact = {"field": "post_filing_outcome", "state": "MISSING", "rationale": "Kế hoạch nộp hồ sơ."}
    case = {"issues": [{"issue_id": "future_plan", "fact_requirements": [fact]}]}
    _countercheck(
        case,
        {
            "checks": [
                {
                    "issue_id": "future_plan",
                    "field": "post_filing_outcome",
                    "confirmed": False,
                    "rationale": "Sự kiện chưa xảy ra.",
                }
            ]
        },
    )
    assert fact["state"] == "UNKNOWN"
