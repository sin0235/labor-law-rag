"""Kiểm thử end-to-end cục bộ cho R9RetrievalPipeline trên mẫu dữ liệu corpus r9 thật."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest

from labor_law_rag.generation.context import validate_generator_context
from labor_law_rag.generation.verifier import validate_bound_context
from labor_law_rag.official.retrieval.sparse import build as build_bm25_r9
from labor_law_rag.retrieval.r9_pipeline import R9RetrievalPipeline


def _build_mini_r9(tmp_path: Path) -> tuple[Path, Path, Path]:
    corpus_root = tmp_path / "r9_pkg"
    (corpus_root / "corpus").mkdir(parents=True)
    assets_dir = tmp_path / "r9_assets"
    assets_dir.mkdir(parents=True)
    dense_dir = tmp_path / "p1_dense"
    dense_dir.mkdir(parents=True)

    units = [
        {
            "unit_id": "139264:article:113#0",
            "text_raw": "Điều 113. Nghỉ hằng năm\n1. Người lao động làm việc đủ 12 tháng cho một người sử dụng lao động thì được nghỉ hằng năm, hưởng nguyên lương theo hợp đồng lao động là 12 ngày làm việc đối với người làm công việc trong điều kiện bình thường.",
            "retrieval_text": "[DOCUMENT] 45/2019/QH14 — Bộ luật Lao động\n[ARTICLE] Điều 113. Nghỉ hằng năm\n[TEXT] Điều 113. Nghỉ hằng năm\n1. Người lao động làm việc đủ 12 tháng cho một người sử dụng lao động thì được nghỉ hằng năm là 12 ngày làm việc.",
            "heading": "Điều 113. Nghỉ hằng năm",
        },
        {
            "unit_id": "139264:article:25#0",
            "text_raw": "Điều 25. Thời gian thử việc\nThời gian thử việc do hai bên thỏa thuận căn cứ vào tính chất và mức độ phức tạp của công việc nhưng chỉ được thử việc một lần đối với một công việc và bảo đảm điều kiện không quá 60 ngày đối với công việc có chức danh nghề nghiệp cần trình độ chuyên môn, kỹ thuật từ cao đẳng trở lên.",
            "retrieval_text": "[DOCUMENT] 45/2019/QH14 — Bộ luật Lao động\n[ARTICLE] Điều 25. Thời gian thử việc\n[TEXT] Thời gian thử việc không quá 60 ngày đối với trình độ cao đẳng trở lên.",
            "heading": "Điều 25. Thời gian thử việc",
        },
        {
            "unit_id": "27524:article:111#0",
            "text_raw": "Điều 111. Nghỉ hằng năm (Bộ luật Lao động 2012 đã hết hiệu lực).\nNgười lao động có đủ 12 tháng làm việc được nghỉ 12 ngày làm việc.",
            "retrieval_text": "[DOCUMENT] 10/2012/QH13 — Bộ luật Lao động 2012\n[ARTICLE] Điều 111. Nghỉ hằng năm\n[TEXT] Điều 111. Nghỉ hằng năm 12 ngày làm việc.",
            "heading": "Điều 111. Nghỉ hằng năm",
        },
        {
            "unit_id": "152668:article:66#0",
            "text_raw": "Điều 66. Tiền lương làm căn cứ trả cho người lao động những ngày chưa nghỉ hằng năm theo khoản 3 Điều 113 của Bộ luật Lao động.",
            "retrieval_text": "[DOCUMENT] 145/2020/NĐ-CP — Nghị định quy định chi tiết Bộ luật Lao động\n[ARTICLE] Điều 66\n[TEXT] Tiền lương làm căn cứ trả những ngày chưa nghỉ hằng năm theo khoản 3 Điều 113 Bộ luật Lao động.",
            "heading": "Điều 66. Tiền lương những ngày chưa nghỉ hằng năm",
        },
    ]
    with (corpus_root / "corpus" / "logical_retrieval_units.jsonl").open(
        "w", encoding="utf-8"
    ) as f:
        for u in units:
            f.write(json.dumps(u, ensure_ascii=False) + "\n")
    # Tạo units.jsonl tại assets_dir để build BM25 chuẩn official.sparse
    with (assets_dir / "units.jsonl").open("w", encoding="utf-8") as f:
        for u in units:
            f.write(json.dumps(u, ensure_ascii=False) + "\n")
    build_bm25_r9(assets_dir)

    validity = [
        {"unit_id": "139264:article:113#0", "valid_from": "2021-01-01", "valid_to": None},
        {"unit_id": "139264:article:25#0", "valid_from": "2021-01-01", "valid_to": None},
        {"unit_id": "27524:article:111#0", "valid_from": "2013-05-01", "valid_to": "2021-01-01"},
        {"unit_id": "152668:article:66#0", "valid_from": "2021-02-01", "valid_to": None},
    ]
    with (corpus_root / "corpus" / "validity.jsonl").open("w", encoding="utf-8") as f:
        for v in validity:
            f.write(json.dumps(v, ensure_ascii=False) + "\n")

    docs = [
        {"id": "139264", "number": "45/2019/QH14", "title": "Bộ luật Lao động 2019"},
        {"id": "27524", "number": "10/2012/QH13", "title": "Bộ luật Lao động 2012"},
        {"id": "152668", "number": "145/2020/NĐ-CP", "title": "Nghị định 145/2020/NĐ-CP"},
    ]
    with (assets_dir / "documents.jsonl").open("w", encoding="utf-8") as f:
        for d in docs:
            f.write(json.dumps(d, ensure_ascii=False) + "\n")

    edges = [
        {
            "source_doc_id": "152668",
            "source_label": "66",
            "action": "DETAILS",
            "target_doc_id": "139264",
            "target_label": "113",
        }
    ]
    with (assets_dir / "article_edges.jsonl").open("w", encoding="utf-8") as f:
        for e in edges:
            f.write(json.dumps(e, ensure_ascii=False) + "\n")
    (assets_dir / "article_equiv.jsonl").write_text("", encoding="utf-8")

    # Chỉ mục dense P1 fp16 giả lập khớp 4 unit
    embs = np.asarray(
        [
            [1.0, 0.0, 0.0, 0.0],  # 139264:article:113#0
            [0.0, 1.0, 0.0, 0.0],  # 139264:article:25#0
            [0.95, 0.0, 0.0, 0.0],  # 27524:article:111#0 (hết hiệu lực từ 2021-01-01)
            [0.8, 0.2, 0.0, 0.0],  # 152668:article:66#0
        ],
        dtype=np.float16,
    )
    np.save(dense_dir / "embeddings.npy", embs, allow_pickle=False)
    np.save(
        dense_dir / "window_unit_ids.npy",
        np.asarray([0, 1, 2, 3], dtype=np.int32),
        allow_pickle=False,
    )
    (dense_dir / "unit_ids.json").write_text(
        json.dumps([u["unit_id"] for u in units], ensure_ascii=False), encoding="utf-8"
    )
    return corpus_root, assets_dir, dense_dir


def test_r9_pipeline_filters_expired_and_expands_graph(tmp_path: Path) -> None:
    corpus_root, assets_dir, dense_dir = _build_mini_r9(tmp_path)

    def fake_encode(query: str) -> np.ndarray:
        if "thử việc" in query.lower():
            return np.asarray([0.0, 1.0, 0.0, 0.0], dtype=np.float32)
        return np.asarray([1.0, 0.0, 0.0, 0.0], dtype=np.float32)

    def fake_rerank(pairs: list[tuple[str, str]]) -> list[float]:
        return [0.95 if "Điều 113" in doc else 0.7 if "Điều 66" in doc else 0.2 for _, doc in pairs]

    pipe = R9RetrievalPipeline(
        corpus_root=corpus_root,
        assets_dir=assets_dir,
        p1_dense_dir=dense_dir,
        dense_device="cpu",
        reranker_device="cpu",
        query_encoder=fake_encode,
        rerank_scorer=fake_rerank,
    )

    result = pipe.retrieve(
        "Người lao động làm việc đủ 12 tháng được nghỉ hằng năm bao nhiêu ngày?",
        legal_as_of="2026-11-18",
    )
    assert result["status"] == "READY"
    assert result["corpus"] == "2026-11-18_r9"

    ctx = result["generator_context"]
    packet = result["evidence_packet"]
    validate_generator_context(ctx)
    validate_bound_context(ctx, packet)

    # Bộ luật 2012 (27524:article:111#0, hết hiệu lực từ 2021-01-01) BẮT BUỘC bị loại
    version_ids = [row["citation"]["version_id"] for row in ctx["evidence"]]
    assert "27524:article:111#0" not in version_ids
    assert version_ids[0] == "139264:article:113#0"
    assert "152668:article:66#0" in version_ids
    assert ctx["evidence"][0]["citation"]["document_number"] == "45/2019/QH14"
    assert "ItemID=139264" in ctx["evidence"][0]["citation"]["url"]
    assert len(ctx["evidence_path"]) >= 1


def test_r9_pipeline_exact_reference_and_historical_date(tmp_path: Path) -> None:
    corpus_root, assets_dir, dense_dir = _build_mini_r9(tmp_path)

    pipe = R9RetrievalPipeline(
        corpus_root=corpus_root,
        assets_dir=assets_dir,
        p1_dense_dir=dense_dir,
        dense_device="cpu",
        reranker_device="cpu",
        query_encoder=lambda _: np.asarray([1.0, 0.0, 0.0, 0.0], dtype=np.float32),
        rerank_scorer=lambda pairs: [0.9 for _ in pairs],
    )
    # Tại ngày 2018-06-01, Bộ luật 2012 còn hiệu lực còn Bộ luật 2019 (2021-01-01) chưa có hiệu lực
    result = pipe.retrieve(
        "Theo Điều 111 của 10/2012/QH13 nghỉ hằng năm bao nhiêu ngày?",
        legal_as_of="2018-06-01",
    )
    assert result["status"] == "READY"
    version_ids = [row["citation"]["version_id"] for row in result["generator_context"]["evidence"]]
    assert version_ids == ["27524:article:111#0"]


def test_r9_phu_cac_y_hoi_va_dung_moc_khi_chua_ro_ngay_nghi_viec(
    tmp_path: Path,
    monkeypatch,
) -> None:
    corpus, assets, dense = _build_mini_r9(tmp_path)
    pipe = R9RetrievalPipeline(
        corpus_root=corpus,
        assets_dir=assets,
        p1_dense_dir=dense,
        rerank_scorer=lambda pairs: [0.9 for _ in pairs],
    )
    samples = {
        "139264:article:42": (
            "Điều 42. Thay đổi cơ cấu. Thực hiện phương án theo Điều 44 của Bộ luật này. "
            "Trả trợ cấp mất việc làm theo Điều 47 của Bộ luật này."
        ),
        "139264:article:44": "Điều 44. Phương án sử dụng lao động.",
        "139264:article:47": "Điều 47. Trợ cấp mất việc làm.",
        "139264:article:41": "Điều 41. Đơn phương chấm dứt hợp đồng lao động trái pháp luật.",
        "175027:article:50": "Điều 50. Điều kiện hưởng chế độ thai sản.",
        "32912:article:49": "Điều 49. Điều kiện hưởng trợ cấp thất nghiệp.",
        "179273:article:38": "Điều 38. Điều kiện hưởng trợ cấp thất nghiệp.",
        "139264:article:190": "Điều 190. Thời hiệu giải quyết tranh chấp lao động.",
    }
    for uid in samples:
        document, _, article = uid.split(":")
        pipe.article_of[uid] = uid
        pipe.doc_article_units[(document, article)] = [uid]
        pipe.validity_of[uid] = {
            "valid_from": "2026-01-01" if document == "179273" else "2021-01-01",
            "valid_to": "2026-01-01" if document == "32912" else None,
        }
    monkeypatch.setattr(pipe, "_read_unit", lambda uid: {"text_raw": samples[uid]})
    monkeypatch.setattr(pipe, "_exact_reference_search", lambda _: [])
    monkeypatch.setattr(pipe, "_bm25_search", lambda *_, **__: [])
    queries = []

    def search(query, **_):
        subject = query.splitlines()[0].casefold()
        queries.append(subject)
        if "bồi thường" in subject:
            return ["139264:article:41"]
        if "thai sản" in subject:
            return ["175027:article:50"]
        if "thất nghiệp" in subject:
            return ["179273:article:38", "32912:article:49"]
        if "thủ tục" in subject:
            return ["139264:article:190"]
        return ["139264:article:42"]

    monkeypatch.setattr(pipe, "_dense_search", search)
    result = pipe.retrieve(
        "Tôi làm việc theo hợp đồng lao động không xác định thời hạn tại một công ty từ năm 2018. "
        "Tháng 8/2025, công ty thông báo cho tôi nghỉ việc vì thay đổi cơ cấu tổ chức, "
        "mặc dù tôi đang mang thai tháng thứ 5. Công ty có quyền cho tôi nghỉ việc trong "
        "trường hợp này không? Nếu việc chấm dứt hợp đồng là trái pháp luật thì tôi được "
        "bồi thường những khoản nào? Nếu phải nghỉ việc, tôi có còn được hưởng chế độ thai "
        "sản và trợ cấp thất nghiệp không? Tôi cần thực hiện những thủ tục gì để bảo vệ quyền "
        "lợi của mình?"
    )

    assert result["status"] == "READY"
    context = result["generator_context"]
    validate_bound_context(validate_generator_context(context), result["evidence_packet"])
    assert len(queries) == len(context["issues"]) == 5
    by_issue = {
        issue["issue_id"]: {
            e["citation"]["version_id"]
            for e in context["evidence"]
            if issue["issue_id"] in e["issue_ids"]
        }
        for issue in context["issues"]
    }
    assert {"139264:article:42", "139264:article:44", "139264:article:47"} <= by_issue["issue-1"]
    assert by_issue["issue-3"] == {"175027:article:50"}
    assert by_issue["issue-4"] == {"32912:article:49"}
    assert context["issues"][3]["legal_interval"] == {"start": "2025-08-01", "end": "2025-08-31"}
    assert context["issues"][4]["legal_as_of"] == "2026-11-18"
    facts = result["query_plan"]["case_facts"]
    assert any(fact["type"] == "EMPLOYER_TERMINATION_NOTICE" for fact in facts)
    assert all(fact["type"] != "EMPLOYMENT_TERMINATED" for fact in facts)

    later_end = pipe.retrieve(
        "Ngày 20/8/2025 công ty thông báo cho tôi nghỉ việc. Tôi chấm dứt hợp đồng ngày 10/1/2026. "
        "Tôi có được hưởng trợ cấp thất nghiệp không?"
    )
    assert later_end["generator_context"]["legal_as_of"] == "2026-01-10"
    assert [e["citation"]["version_id"] for e in later_end["generator_context"]["evidence"]] == [
        "179273:article:38"
    ]


def test_r9_luna_viet_truy_van_nhung_khong_co_quyen_tao_trich_dan(tmp_path: Path, monkeypatch):
    corpus, assets, dense = _build_mini_r9(tmp_path)
    question = "Tôi được nghỉ hằng năm bao nhiêu ngày? Thời gian thử việc tối đa là bao lâu?"
    lookup = ["Điều kiện nghỉ phép năm Điều 999 của 45/2019/QH14", "Giới hạn thời gian thử việc"]
    pipe = R9RetrievalPipeline(
        corpus_root=corpus,
        assets_dir=assets,
        p1_dense_dir=dense,
        query_planner=lambda _: json.dumps(
            {
                "issues": [
                    {"quote": "Tôi được nghỉ hằng năm bao nhiêu ngày", "search_query": lookup[0]},
                    {"quote": "Thời gian thử việc tối đa là bao lâu", "search_query": lookup[1]},
                ]
            }
        ),
        bm25_weight=0,
        rerank_scorer=lambda pairs: [1.0] * len(pairs),
    )
    search, exact, calls = [], pipe._exact_reference_search, []

    def exact_spy(query):
        calls.append(query)
        return exact(query)

    def dense_search(query, **_):
        search.append(query)
        art = 25 if "thử việc" in query else 113
        return [f"139264:article:{art}#0"]

    monkeypatch.setattr(pipe, "_exact_reference_search", exact_spy)
    monkeypatch.setattr(pipe, "_dense_search", dense_search)
    monkeypatch.setattr(pipe, "_bm25_search", lambda *_, **__: pytest.fail("BM25 đã tắt"))
    result = pipe.retrieve(question)
    assert result["query_plan"]["planner"] == "luna"
    assert search == lookup
    assert all("999" not in text for text in calls)
    assert len(result["generator_context"]["issues"]) == 2

    pipe.query_planner = lambda _: (
        '{"issues":[{"quote":"sự kiện bịa","search_query":"ngoài phạm vi"}]}'
    )
    fallback = pipe.retrieve(question)
    assert fallback["status"] == "READY"
    assert fallback["query_plan"]["planner"] == "rules_fallback"


def test_r9_pipeline_works_inside_qa_pipeline_run(tmp_path: Path) -> None:
    """Xác nhận QAPipeline.run() gọi R9RetrievalPipeline.retrieve(mode='full', ...) chạy trọn vẹn."""
    from labor_law_rag.generation.qa import QAPipeline
    from labor_law_rag.generation.verifier import NLIVerdict

    corpus_root, assets_dir, dense_dir = _build_mini_r9(tmp_path)
    pipe = R9RetrievalPipeline(
        corpus_root=corpus_root,
        assets_dir=assets_dir,
        p1_dense_dir=dense_dir,
        dense_device="cpu",
        reranker_device="cpu",
        query_encoder=lambda _: np.asarray([1.0, 0.0, 0.0, 0.0], dtype=np.float32),
        rerank_scorer=lambda pairs: [0.95 if "Điều 113" in d else 0.5 for _, d in pairs],
    )

    class _FakeGen:
        def __init__(self) -> None:
            self.model_info = {"name": "fake-llm", "output_format": "EXTRACT_THEN_ANSWER_V1"}

        def count_evidence_tokens(self, context: dict) -> int:
            return 120

        def generate(self, context: dict, **_kwargs) -> str:
            eid = context["evidence"][0]["evidence_id"]
            seg_id = f"{eid}.2"
            iid = context["issues"][0]["issue_id"]
            return json.dumps(
                {
                    "relevant_segment_ids": [seg_id],
                    "coverage": "SUFFICIENT",
                    "answer": [
                        {
                            "claim_id": "c1",
                            "claim_type": "CONCLUSION",
                            "text": "Người lao động làm việc đủ 12 tháng trong điều kiện bình thường được nghỉ hằng năm 12 ngày làm việc.",
                            "segment_ids": [seg_id],
                            "case_fact_ids": [],
                            "issue_ids": [iid],
                            "depends_on": [],
                        }
                    ],
                },
                ensure_ascii=False,
            )

    class _FakeVerifier:
        def __init__(self) -> None:
            self.threshold_policy = {
                "policy_id": "FAKE",
                "entailment_min": 0.7,
                "contradiction_max": 0.2,
                "calibrated": False,
            }
            self.model_info = {"name": "fake-nli"}

        def score(self, premise: str, hypothesis: str, *, context: str = "") -> NLIVerdict:
            scores = {"entailment": 0.96, "neutral": 0.03, "contradiction": 0.01}
            return NLIVerdict(
                label="entailment",
                scores=scores,
                windows=[{"token_start": 0, "token_end": 3, "scores": scores}],
                coverage={"all_tokens_covered": True, "token_count": 3, "window_count": 1},
            )

    qa = QAPipeline(
        pipe,
        system="C1",
        generator=_FakeGen(),
        semantic_verifier=_FakeVerifier(),
        evidence_token_budget=4096,
    )
    out = qa.run(
        "Người lao động làm việc đủ 12 tháng được nghỉ hằng năm bao nhiêu ngày?",
        legal_as_of="2026-11-18",
    )
    assert out["response"]["status"] == "ANSWERED"
    assert out["response"]["answer_kind"] == "GROUNDED_ANSWER"
    assert out["response"]["citations"][0]["document_number"] == "45/2019/QH14"
    assert "ItemID=139264" in out["response"]["citations"][0]["url"]


def test_luna_planner_handles_punctuation_out_of_scope_and_disambiguation(
    tmp_path: Path, monkeypatch
) -> None:
    """Luna tách phần ngoài miền, chịu lệch dấu câu cuối và tự bổ sung truy vấn đối chiếu bảo hiểm tai nạn vs BHXH một lần."""
    corpus, assets, dense = _build_mini_r9(tmp_path)
    question = (
        "Chị gái của em họ của anh họ của bố tôi đang làm công nhân tại công ty may mặc, "
        "hiện tại bây giờ nghỉ thì có thể rút bảo hiểm tai nạn một lần được không? "
        "Cho tôi kế hoạch để xây dựng căn nhà và mở lớp dạy thêm"
    )
    luna_payload = {
        "issues": [
            {
                "quote": "hiện tại bây giờ nghỉ thì có thể rút bảo hiểm tai nạn một lần được không?",
                "search_query": "điều kiện hưởng trợ cấp tai nạn lao động một lần khi nghỉ việc",
                "related_queries": ["điều kiện hưởng bảo hiểm xã hội một lần khi nghỉ việc"],
            }
        ],
        "out_of_scope_parts": [
            {
                "quote": "Cho tôi kế hoạch để xây dựng căn nhà và mở lớp dạy thêm",
                "reason": "Kế hoạch xây nhà và mở lớp dạy thêm nằm ngoài pháp luật lao động.",
            }
        ],
    }
    pipe = R9RetrievalPipeline(
        corpus_root=corpus,
        assets_dir=assets,
        p1_dense_dir=dense,
        query_planner=lambda _: json.dumps(luna_payload, ensure_ascii=False),
        bm25_weight=0,
        rerank_scorer=lambda pairs: [0.9] * len(pairs),
    )
    dense_queries: list[str] = []

    def fake_dense(query: str, **_):
        dense_queries.append(query)
        return ["139264:article:113#0"] if "xã hội" in query else ["139264:article:25#0"]

    monkeypatch.setattr(pipe, "_dense_search", fake_dense)
    result = pipe.retrieve(question)
    assert result["status"] == "READY"
    assert result["query_plan"]["planner"] == "luna"
    assert len(result["query_plan"]["out_of_scope_parts"]) == 1
    assert any("tai nạn lao động" in q for q in dense_queries)
    assert any("bảo hiểm xã hội một lần" in q for q in dense_queries)
    version_ids = [row["citation"]["version_id"] for row in result["generator_context"]["evidence"]]
    assert "139264:article:25#0" in version_ids
    assert "139264:article:113#0" in version_ids


def test_r9_filters_closed_eff_status_and_pre_1995_docs_on_current_lookup(
    tmp_path: Path, monkeypatch
) -> None:
    """Tra cứu hiện hành lọc bỏ văn bản HHL (dù valid_to=None) và văn bản cổ trước 1995 như 2-ND, giữ HHL1P."""
    corpus, assets, dense = _build_mini_r9(tmp_path)
    pipe = R9RetrievalPipeline(
        corpus_root=corpus,
        assets_dir=assets,
        p1_dense_dir=dense,
        bm25_weight=0,
        rerank_scorer=lambda pairs: [0.9] * len(pairs),
    )
    # 139264 = HHL1P (còn hiệu lực một phần -> PHẢI giữ)
    pipe.docs_by_id["139264"]["eff_status"] = "HHL1P"
    # 99001 = HHL nhưng valid_to=None -> PHẢI loại ở tra cứu hiện hành
    pipe.docs_by_id["99001"] = {
        "id": "99001",
        "number": "99/2010/NĐ-CP",
        "title": "Nghị định cũ đã hết hiệu lực",
        "eff_status": "HHL",
        "url": "https://vbpl.vn/TW/Pages/vbpq-toanvan.aspx?ItemID=99001",
    }
    pipe.validity_of["99001:article:1#0"] = {"valid_from": "2010-05-01", "valid_to": None}
    pipe.article_of["99001:article:1#0"] = "99001:article:1"
    # 19 = 2-ND năm 1945 (VBPL gắn CHL và valid_to=None) -> PHẢI loại ở tra cứu hiện hành chung
    pipe.docs_by_id["19"] = {
        "id": "19",
        "number": "2-ND",
        "title": "Nghị định số 2-ND Ấn định tiền phụ cấp cho các công nhân bị thải hồi",
        "eff_status": "CHL",
        "url": "https://vbpl.vn/TW/Pages/vbpq-toanvan.aspx?ItemID=19",
    }
    pipe.validity_of["19:doc:0#0"] = {"valid_from": "1945-10-01", "valid_to": None}
    pipe.article_of["19:doc:0#0"] = "19:doc:0"

    assert pipe._is_eligible(
        "139264:article:113#0", as_of=pipe.snapshot_cutoff, legal_interval=None
    )
    assert not pipe._is_eligible(
        "99001:article:1#0", as_of=pipe.snapshot_cutoff, legal_interval=None
    )
    assert not pipe._is_eligible("19:doc:0#0", as_of=pipe.snapshot_cutoff, legal_interval=None)
    # Nhưng tra cứu lịch sử (1946) hoặc exact reference đích danh vẫn cho phép 2-ND
    assert pipe._is_eligible("19:doc:0#0", as_of="1946-06-01", legal_interval=None)
    assert pipe._is_eligible(
        "19:doc:0#0", as_of=pipe.snapshot_cutoff, legal_interval=None, allow_legacy_pre_1995=True
    )

    monkeypatch.setattr(
        pipe,
        "_dense_search",
        lambda _q, **_: ["19:doc:0#0", "99001:article:1#0", "139264:article:113#0"],
    )
    res = pipe.retrieve("Nghỉ hằng năm được bao nhiêu ngày?", legal_as_of=pipe.snapshot_cutoff)
    assert res["status"] == "READY"
    vids = [row["citation"]["version_id"] for row in res["generator_context"]["evidence"]]
    assert "139264:article:113#0" in vids
    assert "99001:article:1#0" not in vids
    assert "19:doc:0#0" not in vids


def test_scope_headings_distinguishes_employee_resign_vs_employer_terminate() -> None:
    from labor_law_rag.retrieval.r9_pipeline import _scope_headings

    # NLĐ chủ động xin nghỉ việc -> phải gợi ý Điều 35 & Điều 48 (quyền NLĐ & trách nhiệm chấm dứt)
    emp_resign = _scope_headings(
        "tôi muốn nghỉ việc ở công ty, giờ tôi cần phải hoàn tất những thủ tục nào?",
        "tôi muốn nghỉ việc ở công ty, giờ tôi cần phải hoàn tất những thủ tục nào?",
    )
    assert emp_resign is not None
    assert emp_resign[0] == "bộ luật lao động"
    assert "quyền đơn phương chấm dứt hợp đồng lao động của người lao động" in emp_resign[1]
    assert "trách nhiệm khi chấm dứt hợp đồng lao động" in emp_resign[1]

    # NLĐ nghỉ ngang không báo trước hỏi bồi thường -> gợi ý Điều 40 (nghĩa vụ NLĐ), không nhầm Điều 41
    emp_abrupt = _scope_headings(
        "tôi nghỉ ngang không báo trước có phải bồi thường không?",
        "tôi nghỉ ngang không báo trước có phải bồi thường không?",
    )
    assert emp_abrupt is not None
    assert (
        "nghĩa vụ của người lao động khi đơn phương chấm dứt hợp đồng lao động trái pháp luật"
        in emp_abrupt[1]
    )

    # NSDLĐ cho nghỉ trái luật hỏi bồi thường -> gợi ý Điều 41 (nghĩa vụ NSDLĐ)
    er_term = _scope_headings(
        "nếu công ty cho tôi nghỉ việc trái luật thì tôi được bồi thường những khoản nào?",
        "công ty cho tôi nghỉ việc trái luật, tôi được bồi thường những khoản nào?",
    )
    assert er_term is not None
    assert (
        "nghĩa vụ của người sử dụng lao động khi đơn phương chấm dứt hợp đồng lao động trái pháp luật"
        in er_term[1]
    )


def test_r9_resolves_time_for_empty_issues_and_termination_without_event_facts(
    tmp_path: Path, monkeypatch
) -> None:
    """Không kẹt UNRESOLVED_LEGAL_TIME_BASIS khi plan rỗng issues (R2-221) hoặc câu xin nghỉ việc có 0 event fact (R2-266)."""
    corpus, assets, dense = _build_mini_r9(tmp_path)
    pipe = R9RetrievalPipeline(
        corpus_root=corpus,
        assets_dir=assets,
        p1_dense_dir=dense,
        bm25_weight=0,
        rerank_scorer=lambda pairs: [0.9] * len(pairs),
    )
    monkeypatch.setattr(pipe, "_dense_search", lambda _q, **_: ["139264:article:113#0"])

    # Trường hợp tương tự R2-072/R2-221: nhiều câu kể bối cảnh năm sinh + mốc quá khứ khiến compile_query trả issues=[] và UNRESOLVED_LEGAL_TIME_BASIS
    res1 = pipe.retrieve(
        "Tôi sinh năm 1953, đi làm từ tháng 7/1971, nay đã nghỉ hưu. Xin hỏi tôi có được cộng nối thời gian công tác không?"
    )
    assert res1["status"] == "READY"
    assert res1.get("reason_code") != "UNRESOLVED_LEGAL_TIME_BASIS"

    # Trường hợp tương tự R2-266: nhiều mốc hợp đồng/tạm hoãn trong quá khứ, nay muốn xin nghỉ việc (0 termination event fact)
    res2 = pipe.retrieve(
        "Tôi ký hợp đồng lao động từ năm 2015 đến năm 2022 thì tạm hoãn đi học, tháng 9/2025 quay lại làm việc. "
        "Nay tôi muốn xin nghỉ việc thì báo trước bao nhiêu ngày?"
    )
    assert res2["status"] == "READY"
    assert res2.get("reason_code") != "UNRESOLVED_LEGAL_TIME_BASIS"


def test_r9_from_past_until_now_uses_current_snapshot_not_start_year(tmp_path: Path) -> None:
    """Câu nêu 'từ năm/tháng YYYY đến nay' (như R2-267, R2-006) dùng mốc hiện hành, không khóa vào năm bắt đầu."""
    from labor_law_rag.retrieval.query_compiler import compile_query
    from labor_law_rag.retrieval.r9_pipeline import _resolve_lookup_times

    q_267 = (
        "Công ty tôi đang giải quyết trợ cấp thôi việc cho người lao động làm việc từ năm 2010 đến nay. "
        "Thời gian đã tham gia bảo hiểm thất nghiệp có được tính hưởng trợ cấp thôi việc không?"
    )
    plan_267 = compile_query(q_267)
    _resolve_lookup_times(plan_267, "2026-11-18")
    assert plan_267["issues"][0]["legal_as_of"] == "2026-11-18"
    assert plan_267["issues"][0]["legal_interval"] is None

    # Mốc sự kiện lịch sử tách biệt (không trùng năm bắt đầu của 'từ ... đến nay') vẫn phải giữ nguyên
    q_hist = (
        "Tại tháng 6/2024, lao động nam cần đóng BHXH ít nhất bao nhiêu năm để hưởng lương hưu?"
    )
    plan_hist = compile_query(q_hist)
    _resolve_lookup_times(plan_hist, "2026-11-18")
    assert plan_hist["issues"][0]["legal_interval"] == {
        "start": "2024-06-01",
        "end": "2024-06-30",
        "precision": "MONTH",
        "source": "question_period",
    }


def test_r9_batches_reranker_once_across_multiple_issues_and_related_queries(
    tmp_path: Path, monkeypatch
) -> None:
    """Câu nhiều ý + related_queries phải gom thành đúng 1 lần gọi rerank_scorer duy nhất."""
    corpus, assets, dense = _build_mini_r9(tmp_path)
    rerank_calls: list[int] = []

    def counting_rerank(pairs: list[tuple[str, str]]) -> list[float]:
        rerank_calls.append(len(pairs))
        return [0.9 - 0.01 * i for i in range(len(pairs))]

    luna_payload = {
        "issues": [
            {
                "quote": "thử việc bao lâu?",
                "search_query": "thời gian thử việc tối đa",
                "related_queries": ["tiền lương thử việc"],
            },
            {
                "quote": "nghỉ hằng năm mấy ngày?",
                "search_query": "số ngày nghỉ hằng năm điều kiện bình thường",
                "related_queries": [],
            },
        ],
        "out_of_scope_parts": [],
    }
    pipe = R9RetrievalPipeline(
        corpus_root=corpus,
        assets_dir=assets,
        p1_dense_dir=dense,
        query_planner=lambda _: json.dumps(luna_payload, ensure_ascii=False),
        bm25_weight=0,
        rerank_scorer=counting_rerank,
    )
    monkeypatch.setattr(
        pipe,
        "_dense_search",
        lambda q, **_: ["139264:article:25#0", "139264:article:113#0"],
    )
    res = pipe.retrieve("Thử việc bao lâu? Nghỉ hằng năm mấy ngày?")
    assert res["status"] == "READY"
    # 2 ý chính + 1 related_query -> chỉ được gọi reranker đúng 1 batch duy nhất
    assert len(rerank_calls) == 1
    assert rerank_calls[0] >= 4


def test_r9_closes_verified_full_repeals_at_current_date_but_preserves_history(
    tmp_path: Path,
) -> None:
    """05/2015/NĐ-CP (id=48298) bị loại sau 2021-02-01 nhưng vẫn hợp lệ năm 2018; 135/2020/NĐ-CP không bị đóng nhầm."""
    from labor_law_rag.retrieval.r9_pipeline import _scope_headings

    corpus, assets, dense = _build_mini_r9(tmp_path)
    pipe = R9RetrievalPipeline(
        corpus_root=corpus,
        assets_dir=assets,
        p1_dense_dir=dense,
        bm25_weight=0,
        rerank_scorer=lambda pairs: [0.9] * len(pairs),
    )
    # Giả lập đúng metadata gốc từ VBPL: 05/2015/NĐ-CP (48298) bị gắn HHL1P & valid_to=None
    pipe.docs_by_id["48298"] = {
        "id": "48298",
        "number": "05/2015/NĐ-CP",
        "title": "Nghị định số 05/2015/NĐ-CP",
        "eff_status": "HHL1P",
    }
    pipe.validity_of["48298:article:14#0"] = {"valid_from": "2015-03-01", "valid_to": None}
    pipe.article_of["48298:article:14#0"] = "48298:article:14"

    # Ở hiện hành 2026-11-18 (>= 2021-02-01 theo Điều 114 145/2020/NĐ-CP) -> PHẢI loại
    assert not pipe._is_eligible("48298:article:14#0", as_of="2026-11-18", legal_interval=None)
    # Ở mốc lịch sử 2018-06-01 (< 2021-02-01) -> PHẢI giữ nguyên
    assert pipe._is_eligible("48298:article:14#0", as_of="2018-06-01", legal_interval=None)

    # 135/2020/NĐ-CP (151754) chỉ bị bãi bỏ 1 phần -> KHÔNG bị đóng nhầm ở 2026-11-18
    pipe.validity_of["151754:article:4#0"] = {"valid_from": "2021-01-01", "valid_to": None}
    assert pipe._is_eligible("151754:article:4#0", as_of="2026-11-18", legal_interval=None)

    # Câu cắt giảm nhân sự vì lý do kinh tế -> neo đủ Điều 42, 44, 47 và Điều 48 (14 ngày làm việc / 30 ngày)
    hint = _scope_headings(
        "Công ty cắt giảm nhân sự vì lý do kinh tế thì phải thực hiện thủ tục gì và trả trợ cấp mất việc trong bao lâu?",
        "Công ty cắt giảm nhân sự vì lý do kinh tế",
    )
    assert hint is not None
    assert hint[0] == "bộ luật lao động"
    assert any("thay đổi cơ cấu" in h for h in hint[1])
    assert any("trách nhiệm khi chấm dứt hợp đồng lao động" in h for h in hint[1])
