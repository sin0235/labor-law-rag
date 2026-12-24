"""Tầng extract_then_answer: tách đoạn, schema, parse, NLI trên đoạn trích và fallback về đoạn trích nguyên văn."""

import hashlib
import json
from types import SimpleNamespace

import pytest

from labor_law_rag.generation import answer_layer
from labor_law_rag.generation.answer_layer import (
    ANSWER_LAYER_FORMAT,
    AnswerOutputError,
    answer_output_schema,
    answer_prompt_messages,
    context_segments,
    excerpt_evidence,
    fallback_segments,
    order_layer_evidence,
    parse_answer_output,
    render_answer,
    segment_text,
)
from labor_law_rag.generation.citations import build_b0_context
from labor_law_rag.generation.qa import InvalidGeneratorJSON, QAPipeline, _decode_generator_json
from labor_law_rag.generation.verifier import NLIVerdict
from labor_law_rag.temporal.eligibility import query_plan_sha256

# Nguyên văn evidence C1 của câu th-07 (`docs/reports/answer_style_2026-11-15/baseline_source_selection.jsonl`).
ARTICLE = (
    "Điều 25. Thời gian thử việc Thời gian thử việc do hai bên thỏa thuận căn cứ vào tính chất và mức độ "
    "phức tạp của công việc nhưng chỉ được thử việc một lần đối với một công việc và bảo đảm điều kiện sau "
    "đây: 1. Không quá 180 ngày đối với công việc của người quản lý doanh nghiệp theo quy định của Luật Doanh "
    "nghiệp, Luật Quản lý, sử dụng vốn nhà nước đầu tư vào sản xuất, kinh doanh tại doanh nghiệp; 2. Không quá "
    "60 ngày đối với công việc có chức danh nghề nghiệp cần trình độ chuyên môn, kỹ thuật từ cao đẳng trở lên; "
    "3. Không quá 30 ngày đối với công việc có chức danh nghề nghiệp cần trình độ chuyên môn, kỹ thuật trung "
    "cấp, công nhân kỹ thuật, nhân viên nghiệp vụ; 4. Không quá 06 ngày làm việc đối với công việc khác."
)


def test_segments_cover_text_and_bind_clauses_to_lead_in():
    segments = segment_text(ARTICLE)
    assert [ARTICLE[row["start"] : row["end"]] for row in segments] == [
        row["text"] for row in segments
    ]
    assert " ".join(row["text"] for row in segments) == ARTICLE
    assert len(segments) == 5
    assert segments[0]["text"].endswith("sau đây:")
    assert [row["lead_in"] for row in segments] == [None, 0, 0, 0, 0]
    assert segments[2]["text"].startswith("2. Không quá 60 ngày")


def test_heading_without_punctuation_is_root_lead_in():
    text = (
        "Điều 9. Nghĩa vụ của bên fixture khi chấm dứt trái quy định 1. Phải nhận lại người làm việc "
        "theo thỏa thuận đã ký. Trường hợp không còn vị trí thì hai bên thương lượng sửa đổi thỏa thuận. "
        "2. Trường hợp người làm việc không muốn tiếp tục thì được nhận thêm một khoản tiền."
    )
    segments = segment_text(text)
    assert segments[0]["text"] == "Điều 9. Nghĩa vụ của bên fixture khi chấm dứt trái quy định"
    assert segments[1]["text"].startswith("1. Phải nhận lại")
    assert [row["lead_in"] for row in segments] == [None, 0, 1, 0]


def _context(system="C1"):
    issue_ids = [] if system == "B0" else ["I1"]
    return {
        "schema_version": 1,
        "system": system,
        "question": "Công ty bắt tôi thử việc 3 tháng cho vị trí nhân viên văn phòng có đúng không?",
        "legal_as_of": "2026-09-04",
        "case_facts": [],
        "issues": [
            {
                "issue_id": issue_id,
                "text": "Thời gian thử việc",
                "evidence_role": "DIRECT_RULE",
                "required_evidence_roles": ["DIRECT_RULE"],
                "time_basis": "EXPLICIT_QUERY_DATE",
                "case_fact_ids": [],
            }
            for issue_id in issue_ids
        ],
        "evidence_path": [],
        "evidence": [
            {
                "evidence_id": "E1",
                "text": ARTICLE,
                **({} if system == "B0" else {"roles": ["DIRECT_RULE"], "issue_ids": issue_ids}),
                "citation": {
                    "document_number": "01/TEST",
                    "title": "Nguồn fixture",
                    "locator": "Điều 25",
                    "version_id": "v-E1",
                    "url": "https://vbpl.example.test/1",
                },
            }
        ],
    }


def _sentence(claim_id, claim_type, text, segment_ids, issue_ids=("I1",)):
    return {
        "claim_id": claim_id,
        "claim_type": claim_type,
        "text": text,
        "segment_ids": list(segment_ids),
        "case_fact_ids": [],
        "issue_ids": list(issue_ids),
        "depends_on": [],
    }


def test_schema_and_prompt_expose_segment_ids_not_raw_text():
    context = _context()
    answered, abstained = answer_output_schema(context)["oneOf"]
    ids = answered["properties"]["relevant_segment_ids"]["items"]["enum"]
    assert ids == ["E1.1", "E1.2", "E1.3", "E1.4", "E1.5"]
    sentence = answered["properties"]["answer"]["items"]["properties"]
    # Đoạn dẫn không tính giới hạn 3 đoạn nội dung, nên schema chặn tổng ở mức rộng hơn.
    assert sentence["segment_ids"]["maxItems"] == 6
    assert "evidence_ids" not in sentence
    assert abstained["properties"]["coverage"] == {"const": "INSUFFICIENT"}
    system, user = answer_prompt_messages(context)
    payload = json.loads(user["content"])
    assert "text" not in payload["evidence"][0]
    assert payload["evidence"][0]["segments"][2]["segment_id"] == "E1.3"
    assert "relevant_segment_ids" in system["content"]


def test_parse_derives_evidence_ids_and_merges_unselected_segments():
    context = _context()
    output = {
        "relevant_segment_ids": ["E1.3", "E1.4"],
        "coverage": "SUFFICIENT",
        "answer": [_sentence("c1", "CONCLUSION", "Mức tối đa là 30 ngày.", ["E1.4"])],
    }
    parsed = parse_answer_output(output, context)
    assert parsed["claims"][0]["evidence_ids"] == ["E1"]
    assert "segment_ids" not in parsed["claims"][0]
    assert parsed["segments"]["by_claim"] == {"c1": ["E1.4"]}
    assert "added_to_relevant" not in parsed["segments"]
    # Lỗi B0 th-11 lượt v1: câu trỏ đoạn hợp lệ nhưng ngoài relevant_segment_ids; nay đoạn được gộp vào danh sách.
    output["answer"][0]["segment_ids"] = ["E1.5"]
    parsed = parse_answer_output(output, context)
    assert parsed["segments"]["relevant"] == ["E1.3", "E1.4", "E1.5"]
    assert parsed["segments"]["added_to_relevant"] == ["E1.5"]
    # ID đoạn không có trong context bị bỏ khỏi relevant_segment_ids, không làm hỏng cả đầu ra.
    output["relevant_segment_ids"] = ["E1.3", "E9.9", "E1.3"]
    parsed = parse_answer_output(output, context)
    assert parsed["segments"]["ignored_segment_ids"] == ["E9.9"]
    assert parsed["segments"]["relevant"] == ["E1.3", "E1.5"]
    assert set(context_segments(context)) == {f"E1.{index}" for index in range(1, 6)}


def test_lead_in_does_not_count_and_too_many_segments_keeps_selection():
    context = _context()
    # Lỗi C1 th-03 lượt v1: câu trỏ câu dẫn cùng 3 mức; câu dẫn không tính vào giới hạn 3 đoạn.
    output = {
        "relevant_segment_ids": ["E1.2", "E1.3", "E1.4"],
        "coverage": "SUFFICIENT",
        "answer": [
            _sentence("c1", "CONCLUSION", "Có ba mức.", ["E1.1", "E1.2", "E1.3", "E1.4"]),
        ],
    }
    assert parse_answer_output(output, context)["segments"]["by_claim"]["c1"][0] == "E1.1"
    # Lỗi B0 th-12 lượt v1: 4 đoạn nội dung; vẫn lỗi, nhưng lỗi mang theo các đoạn đã chọn để lùi về trích.
    output["answer"][0]["segment_ids"] = ["E1.2", "E1.3", "E1.4", "E1.5"]
    with pytest.raises(AnswerOutputError, match="4 đoạn nội dung") as error:
        parse_answer_output(output, context)
    assert error.value.relevant_segment_ids == ["E1.2", "E1.3", "E1.4"]


NESTED = (
    "Điều 36. Quyền chấm dứt của bên fixture 1. Bên A có quyền chấm dứt thỏa thuận trong trường hợp sau đây: "
    "a) Bên B thường xuyên không hoàn thành công việc theo thỏa thuận đã ký; "
    "b) Bên B bị ốm đau đã điều trị trong thời gian dài mà chưa hồi phục; "
    "2. Khi chấm dứt trong trường hợp tại khoản 1, bên A phải báo trước cho bên B như sau: "
    "a) Ít nhất 45 ngày đối với thỏa thuận không xác định thời hạn; "
    "b) Ít nhất 30 ngày đối với thỏa thuận xác định thời hạn. Thời hạn báo trước tính theo ngày làm việc."
)


def test_bare_lead_in_brings_its_points():
    context = _context()
    context["evidence"][0]["text"] = NESTED
    # Chọn riêng câu dẫn của Khoản 2 (lỗi th-03 lượt 2): kèm hai Điểm và câu tiếp của Điểm b, không kèm Khoản 1.
    excerpt = excerpt_evidence(["E1.5"], context)[0]
    assert excerpt["segment_ids"] == ["E1.1", "E1.5", "E1.6", "E1.7", "E1.8"]
    assert "45 ngày" in excerpt["text"] and "30 ngày" in excerpt["text"]
    assert "ốm đau" not in excerpt["text"]
    # Đã chọn một Điểm của câu dẫn thì không kèm Điểm còn lại.
    excerpt = excerpt_evidence(["E1.5", "E1.6"], context)[0]
    assert excerpt["segment_ids"] == ["E1.1", "E1.5", "E1.6"]
    assert "30 ngày" not in excerpt["text"]
    # Fixture Điều 25: tiêu đề kết thúc bằng câu dẫn, chọn riêng nó thì ra đủ 4 mức, không có dấu lược.
    assert excerpt_evidence(["E1.1"], _context())[0]["text"] == ARTICLE


def _pipeline(outputs, nli_fail, system="C1"):
    """Dựng QAPipeline như fixture repair: retriever, context C1 có receipt, generator và NLI giả."""
    unit = {
        "unit_id": "u1",
        "source_entity_id": "v1",
        "version_id": "v1",
        "text_raw": ARTICLE,
        "retrieval_text": ARTICLE,
        "content_hash": hashlib.sha256(ARTICLE.encode()).hexdigest(),
        "provenance": {
            "official_source_url": "https://vbpl.example.test/document/1",
            "artifact_id": "fixture-source",
            "artifact_sha256": "a" * 64,
            "artifact_locator": "$.text",
        },
    }
    retrieval = {
        "system": "B0",
        "status": "RETRIEVAL_COMPLETE",
        "query_plan": {"question": "Câu hỏi fixture", "case_facts": []},
        "context": {
            "status": "READY",
            "selected_windows": [{"evidence_id": "E1", "unit_id": "u1"}],
            "generator_context": {
                "evidence": [{"evidence_id": "E1", "text": ARTICLE}],
                "text": "[E1]\n" + ARTICLE,
            },
        },
    }
    retriever = SimpleNamespace(
        retrieve=lambda *_args, **_kwargs: retrieval,
        units_by_id={"u1": unit},
        metadata_rows=[
            {
                "unit_id": "u1",
                "source_entity_id": "v1",
                "document": {"number": "01/TEST", "title": "Văn bản fixture"},
                "structure": {"path": ["ARTICLE:25"]},
            }
        ],
    )
    if system == "C1":
        context, packet = build_b0_context(retrieval, retriever)
        issue = {
            "issue_id": "I1",
            "text": "Câu hỏi fixture",
            "evidence_role": "DIRECT_RULE",
            "required_evidence_roles": ["DIRECT_RULE"],
            "time_basis": "EXPLICIT_QUERY_DATE",
            "legal_as_of": "2026-09-04",
            "case_fact_ids": [],
        }
        context.update(system="C1", legal_as_of="2026-09-04", issues=[issue])
        context["evidence"][0].update(roles=["DIRECT_RULE"], issue_ids=["I1"])
        plan = {**retrieval["query_plan"], "legal_as_of": "2026-09-04", "issues": [issue]}
        packet.update(system="C1", query_plan=plan, generator_context=context)
        packet["evidence_nodes"][0].update(issue_id="I1", roles=["DIRECT_RULE"])
        packet["eligibility_receipt"] = {
            "query_plan_sha256": query_plan_sha256(plan),
            "logical_units_sha256": "a" * 64,
            "decisions": [{"issue_id": "I1", "source_entity_id": "v1", "status": "TRUE"}],
        }
        retrieval.update(
            system="C1", query_plan=plan, generator_context=context, evidence_packet=packet
        )
    calls = {"generate": [], "premises": []}

    def generate(_context, *, repair_feedback=None):
        calls["generate"].append(repair_feedback)
        return json.dumps(outputs[min(len(calls["generate"]), len(outputs)) - 1])

    def score(premise, _hypothesis, **_kwargs):
        calls["premises"].append(premise)
        scores = {
            "entailment": 0.01 if nli_fail else 0.99,
            "neutral": 0.99 if nli_fail else 0.01,
            "contradiction": 0.0,
        }
        return NLIVerdict(
            label="neutral" if nli_fail else "entailment",
            scores=scores,
            windows=[{"token_start": 0, "token_end": 3, "scores": scores}],
            coverage={"all_tokens_covered": True, "token_count": 3, "window_count": 1},
        )

    pipeline = QAPipeline(
        retriever,
        system=system,
        generator=SimpleNamespace(
            generate=generate,
            count_evidence_tokens=lambda _ctx: 10,
            model_info={"output_format": ANSWER_LAYER_FORMAT},
        ),
        semantic_verifier=SimpleNamespace(score=score, model_info={}),
    )
    return pipeline, calls


def _output(issue_ids=("I1",)):
    return {
        "relevant_segment_ids": ["E1.3", "E1.4"],
        "coverage": "SUFFICIENT",
        "answer": [
            _sentence(
                "c1",
                "CONCLUSION",
                "Nếu là công việc cần trình độ trung cấp hoặc nhân viên nghiệp vụ thì thử việc không "
                "quá 30 ngày.",
                ["E1.4"],
                issue_ids,
            ),
            _sentence(
                "c2",
                "RULE",
                "Công việc cần trình độ từ cao đẳng trở lên thì thử việc không quá 60 ngày.",
                ["E1.3"],
                issue_ids,
            ),
        ],
    }


def test_c1_answer_is_prose_with_markers_and_nli_uses_only_cited_segments():
    pipeline, calls = _pipeline([_output()], nli_fail=False)
    result = pipeline.run("Câu hỏi fixture")
    response = result["response"]
    assert response["status"] == "ANSWERED"
    assert response["answer_kind"] == "GROUNDED_ANSWER"
    assert response["answer"].startswith("Nếu là công việc cần trình độ trung cấp")
    assert "30 ngày [1]." in response["answer"]
    # Căn cứ chỉ còn đoạn dẫn và hai Khoản được trỏ, không phải cả Điều.
    excerpt = response["evidence"][0]["text"]
    assert excerpt.startswith("Điều 25. Thời gian thử việc") and excerpt.endswith(" …")
    assert "180 ngày" not in excerpt and "06 ngày" not in excerpt
    assert "60 ngày" in excerpt and "30 ngày" in excerpt
    # NLI chấm câu c1 với đoạn dẫn + Khoản 3, không với Khoản 2 hay cả Điều.
    assert len(calls["premises"]) == 2
    assert "30 ngày" in calls["premises"][0] and "60 ngày" not in calls["premises"][0]
    assert all(premise != ARTICLE for premise in calls["premises"])
    verdict = result["trace"]["verification"]["claims"][0]["evidence_verdicts"][0]
    assert verdict["premise_kind"] == "SEGMENT_EXCERPT"
    assert response["evidence_certification"]["nli_premise"] == "SEGMENT_EXCERPT"
    # Trace giữ nguyên văn premise đã đưa vào NLI, khớp premise_sha256, để dựng lại cặp khi gán nhãn.
    verdicts = [
        row
        for claim in result["trace"]["verification"]["claims"]
        for row in claim["evidence_verdicts"]
    ]
    assert [row["premise_text"] for row in verdicts] == calls["premises"]
    for row in verdicts:
        assert row["premise_sha256"] == hashlib.sha256(row["premise_text"].encode()).hexdigest()


def test_premise_text_stays_out_of_repair_feedback():
    # Premise chỉ ghi vào trace; feedback gửi lại generator ở lượt sửa giữ nguyên các trường cũ.
    pipeline, calls = _pipeline([_output(), _output()], nli_fail=True)
    pipeline.run("Câu hỏi fixture")
    feedback = [call for call in calls["generate"] if call is not None]
    assert feedback, "lượt sửa phải có feedback để kiểm"
    allowed = {"evidence_id", "proof_kind", "max_entailment", "max_contradiction"}
    for call in feedback:
        for claim in call["failed_claims"]:
            for evidence in claim["evidence"]:
                assert set(evidence) <= allowed


def test_c1_falls_back_to_verbatim_segments_when_sentences_fail_twice():
    pipeline, calls = _pipeline([_output()], nli_fail=True)
    result = pipeline.run("Câu hỏi fixture")
    response = result["response"]
    assert len(calls["generate"]) == 2
    assert "previous_output" in calls["generate"][1]
    assert response["status"] == "PARTIAL"
    assert response["reason_code"] == "ANSWER_NOT_VERIFIED_EXCERPTS_ONLY"
    assert response["answer_kind"] == "SOURCE_EXCERPTS"
    assert "evidence_certification" not in response
    assert "Nếu là công việc" not in response["answer"]
    assert "Không quá 30 ngày" in response["answer"] and "180 ngày" not in response["answer"]
    assert result["trace"]["answer_fallback"]["segment_ids"] == ["E1.1", "E1.3", "E1.4"]
    assert [row["evidence_id"] for row in response["citations"]] == ["E1"]


def test_b0_answer_is_rendered_without_nli():
    pipeline, calls = _pipeline([_output(issue_ids=())], nli_fail=True, system="B0")
    response = pipeline.run("Câu hỏi fixture")["response"]
    assert calls["premises"] == []
    assert response["answer_kind"] == "GROUNDED_ANSWER"
    assert response["status"] == "ANSWERED"
    assert "[1]" in response["answer"]


def test_b0_partial_parse_falls_back_to_selected_excerpts():
    # B0 chỉ có một lượt sinh; v1 trả INVALID_GENERATOR_CLAIMS khi một câu sai, nay trả các đoạn đã chọn.
    output = _output(issue_ids=())
    output["answer"][1]["segment_ids"] = ["E1.2", "E1.3", "E1.4", "E1.5"]
    pipeline, calls = _pipeline([output], nli_fail=False, system="B0")
    result = pipeline.run("Câu hỏi fixture")
    response = result["response"]
    assert len(calls["generate"]) == 1
    assert response["status"] == "PARTIAL"
    assert response["reason_code"] == "ANSWER_NOT_VERIFIED_EXCERPTS_ONLY"
    assert response["answer_kind"] == "SOURCE_EXCERPTS"
    assert "Nếu là công việc" not in response["answer"]
    assert result["trace"]["answer_fallback"]["reason_code"] == "INVALID_GENERATOR_CLAIMS"
    # Đoạn được câu hợp lệ (c1) trỏ đứng trước các đoạn chọn còn lại.
    assert result["trace"]["generation_attempts"][0]["partial_segment_ids"] == ["E1.4", "E1.3"]


# Điều fixture có 14 Khoản ngắn để thử danh sách đoạn dài hơn MAX_RELEVANT_SEGMENTS.
MANY = "Điều 30. Quy định fixture có rất nhiều khoản ngắn " + " ".join(
    f"{index}. Nội dung khoản số {index} của văn bản fixture này." for index in range(1, 15)
)


def test_relevant_over_limit_is_recorded_not_rejected():
    # Lỗi B0 th-02 lượt 1 và th-12 lượt 2 của replay v2: 15 và 13 đoạn làm hỏng cả đầu ra.
    context = _context()
    context["evidence"][0]["text"] = MANY
    relevant = [f"E1.{index}" for index in range(2, 16)]
    output = {
        "relevant_segment_ids": relevant,
        "coverage": "PARTIAL",
        "answer": [_sentence("c1", "CONCLUSION", "Có khoản số 5.", ["E1.6"])],
    }
    segments = parse_answer_output(output, context)["segments"]
    assert segments["relevant_over_limit"] == 14
    assert segments["relevant"] == relevant
    assert segments["fallback_order"][:2] == ["E1.6", "E1.2"]


def test_fallback_keeps_priority_order_within_character_budget():
    context = _context()
    context["evidence"][0]["text"] = MANY
    order = ["E1.6", "E1.2", "E1.3", "E1.4"]
    budget = sum(len(row["text"]) for row in excerpt_evidence(["E1.6", "E1.2"], context))
    kept, omitted = fallback_segments(order, context, max_chars=budget)
    assert kept == ["E1.6", "E1.2"]
    assert omitted == ["E1.3", "E1.4"]
    # Đoạn đầu luôn được giữ, kể cả khi một mình nó đã vượt ngân sách.
    assert fallback_segments(order, context, max_chars=1) == (["E1.6"], ["E1.2", "E1.3", "E1.4"])


def test_fallback_puts_content_segments_before_bare_lead_ins():
    # C1 th-03 v2.1: câu dẫn đứng đầu kéo theo mọi Điểm, làm các đoạn nội dung khác bị bỏ.
    context = _context()
    context["evidence"][0]["text"] = NESTED
    budget = sum(len(row["text"]) for row in excerpt_evidence(["E1.6"], context))
    kept, omitted = fallback_segments(["E1.2", "E1.6"], context, max_chars=budget)
    # Điểm a của Khoản 2 (kèm câu dẫn của nó) được giữ; câu dẫn Khoản 1 với hai Điểm bị bỏ vì hết ngân sách.
    assert kept == ["E1.6"] and omitted == ["E1.2"]


def test_long_lead_in_is_not_expanded_past_point_budget(monkeypatch):
    # C1 th-10 của replay v2.2: câu dẫn 932 ký tự kéo theo khoảng 10 Điểm vào phần căn cứ và premise NLI.
    context = _context()
    context["evidence"][0]["text"] = NESTED
    assert excerpt_evidence(["E1.5"], context)[0]["segment_ids"][-1] == "E1.8"
    monkeypatch.setattr(answer_layer, "MAX_LEAD_IN_POINTS_CHARS", 10)
    excerpt = excerpt_evidence(["E1.5"], context)[0]
    assert excerpt["segment_ids"] == ["E1.1", "E1.5"]
    assert "45 ngày" not in excerpt["text"]


def test_path_only_evidence_goes_last_and_shows_citation_only():
    # C1 th-09 của replay v2.2: E3 chỉ có qua evidence_path, từng hiện nguyên văn 8.334 ký tự.
    ordered, citation_only = order_layer_evidence(["E1", "E2", "E3"], {"E1", "E3"})
    assert ordered == ["E1", "E3", "E2"] and citation_only == {"E2"}
    assert (
        render_answer(
            [{"claim_type": "CONCLUSION", "text": "Câu fixture.", "evidence_ids": ["E3"]}], ordered
        )
        == "Câu fixture [2]."
    )


def test_render_answer_formats_multiple_rules_and_limitations_clearly():
    rendered = render_answer(
        [
            {
                "claim_type": "CONCLUSION",
                "text": "Có quyền đơn phương chấm dứt.",
                "evidence_ids": ["E1"],
            },
            {"claim_type": "RULE", "text": "Báo trước ít nhất 45 ngày.", "evidence_ids": ["E1"]},
            {"claim_type": "RULE", "text": "Báo trước ít nhất 30 ngày.", "evidence_ids": ["E1"]},
            {
                "claim_type": "RULE",
                "text": "Báo trước ít nhất 03 ngày làm việc.",
                "evidence_ids": ["E1"],
            },
            {
                "claim_type": "LIMITATION",
                "text": "Một số trường hợp không cần báo trước.",
                "evidence_ids": ["E2"],
            },
        ],
        ["E1", "E2"],
    )
    assert rendered == (
        "Có quyền đơn phương chấm dứt [1]. "
        "Báo trước ít nhất 45 ngày [1]. "
        "Báo trước ít nhất 30 ngày [1]. "
        "Báo trước ít nhất 03 ngày làm việc [1]. "
        "Một số trường hợp không cần báo trước [2]."
    )


def test_render_answer_groups_by_issue_and_only_lists_when_requested():
    claims = [
        {
            "claim_type": "RULE",
            "text": "Điều kiện thứ hai.",
            "evidence_ids": ["E2"],
            "issue_ids": ["I2"],
        },
        {
            "claim_type": "CONCLUSION",
            "text": "Trả lời ý đầu.",
            "evidence_ids": ["E1"],
            "issue_ids": ["I1"],
        },
        {
            "claim_type": "RULE",
            "text": "Điều kiện thứ nhất.",
            "evidence_ids": ["E2"],
            "issue_ids": ["I2"],
        },
    ]
    assert render_answer(claims, ["E1", "E2"], issue_order=["I1", "I2"]) == (
        "Trả lời ý đầu [1].\n\nĐiều kiện thứ hai [2]. Điều kiện thứ nhất [2]."
    )
    assert "\n- Điều kiện thứ nhất [2]." in render_answer(
        claims, ["E1", "E2"], issue_order=["I1", "I2"], question="Liệt kê các điều kiện."
    )


def test_json_decoder_ignores_trailing_closing_brackets_only():
    # C1 th-01 lượt 2 của replay v2: object hoàn chỉnh kèm `]}` thừa ở cả hai lượt sinh. Chỉ nới cho tầng
    # extract_then_answer; mặc định vẫn từ chối `]` như test_complete_claim_json_accepts_only_redundant_closing_suffix.
    raw = '{"coverage":"PARTIAL"}]}'
    assert _decode_generator_json(raw, allow_trailing_brackets=True) == {"coverage": "PARTIAL"}
    with pytest.raises(InvalidGeneratorJSON):
        _decode_generator_json(raw)
    with pytest.raises(InvalidGeneratorJSON):
        _decode_generator_json('{"coverage":"PARTIAL"} thêm chữ', allow_trailing_brackets=True)
    # Qua pipeline: B0 nhận đầu ra có `]}` thừa vẫn ra câu trả lời.
    pipeline, _calls = _pipeline([_output(issue_ids=())], nli_fail=False, system="B0")
    pipeline.generator.generate = lambda context, **_kwargs: (
        json.dumps(_output(issue_ids=())) + "]}"
    )
    assert pipeline.run("Câu hỏi fixture")["response"]["status"] == "ANSWERED"


def test_c1_salvages_validation_quirks_and_truncated_json_before_falling_back_to_excerpts():
    """C1 cứu các câu hợp lệ khi 1 câu vượt giới hạn segment hoặc JSON bị cắt ngang token thay vì bung SOURCE_EXCERPTS."""
    from labor_law_rag.generation.qa import OutputTruncatedError

    # 1. Một câu trỏ 4 đoạn nội dung (>3) nhưng các đoạn đều có thật trong context -> C1 cắt mềm về 3 đoạn, vẫn chạy NLI.
    over_seg = _output()
    over_seg["answer"][1]["segment_ids"] = ["E1.2", "E1.3", "E1.4", "E1.5"]
    pipeline, calls = _pipeline([over_seg], nli_fail=False, system="C1")
    result = pipeline.run("Câu hỏi fixture")
    assert len(calls["generate"]) == 1
    assert len(calls["premises"]) == 2
    assert result["response"]["answer_kind"] == "GROUNDED_ANSWER"
    assert result["response"]["status"] == "PARTIAL"
    assert "Nếu là công việc cần trình độ trung cấp" in result["response"]["answer"]

    # 2. JSON bị cắt ngang (OutputTruncatedError) sau khi đã sinh xong 1 câu hoàn chỉnh -> cứu câu đó, vẫn chạy NLI.
    truncated_raw = (
        '{"relevant_segment_ids":["E1.3","E1.4"],"coverage":"SUFFICIENT","answer":['
        + json.dumps(
            _sentence(
                "c1",
                "CONCLUSION",
                "Nếu là công việc cần trình độ trung cấp thì thử việc không quá 30 ngày.",
                ["E1.4"],
            ),
            ensure_ascii=False,
        )
        + ',{"claim_id":"c2","claim_type":"RULE","text":"Đang viết dở bị cắt'
    )
    pipeline_trunc, calls_trunc = _pipeline([_output()], nli_fail=False, system="C1")

    def truncated_generate(context, *, repair_feedback=None, on_text=None):
        calls_trunc["generate"].append(repair_feedback)
        raise OutputTruncatedError(truncated_raw)

    pipeline_trunc.generator.generate = truncated_generate
    res_trunc = pipeline_trunc.run("Câu hỏi fixture")
    assert res_trunc["response"]["answer_kind"] == "GROUNDED_ANSWER"
    assert res_trunc["response"]["status"] == "PARTIAL"
    assert len(calls_trunc["premises"]) == 1
    assert "30 ngày [1]." in res_trunc["response"]["answer"]
