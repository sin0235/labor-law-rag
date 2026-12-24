"""Đào lại negative phải giữ positive, bỏ biểu mẫu và lọc false negative trên index mới."""

import importlib.util
import json
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest


@pytest.fixture
def preparation():
    path = (
        Path(__file__).resolve().parents[1]
        / "artifacts/runs/expand/corpus_primary_rebuild_2026-11-14/prepare_data.py"
    )
    spec = importlib.util.spec_from_file_location("rebuild_preparation", path)
    assert spec is not None and spec.loader is not None
    preparation = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(preparation)
    return preparation


@pytest.mark.parametrize("case", ["extra", "missing", "failure", "invalid_gold"])
def test_dev_uses_locked_membership_and_rejects_missing_or_failed_queries(
    preparation, tmp_path, monkeypatch, case
):
    import labor_law_rag.retrieval.c1_pipeline as cp
    from scripts import score_version_panels

    monkeypatch.setattr(preparation.rt, "OUT", tmp_path)
    monkeypatch.setattr(preparation.rt, "read", lambda _: {"queries": [{"query_id": "locked"}]})
    monkeypatch.setattr(preparation.rt, "sha", lambda _: "sha")
    monkeypatch.setattr(preparation, "article_keys", lambda _: {})
    labels = [
        {
            "query_id": q,
            "publication_date": "2020-01-01",
            "original_article_keys": ["A"],
            "added": [],
        }
        for q in ("locked", "extra")
    ]
    monkeypatch.setattr(preparation.rt, "rows", lambda _: labels)
    monkeypatch.setattr(
        score_version_panels,
        "verified_articles",
        lambda *_: lambda _: set() if case == "invalid_gold" else {"A"},
    )
    original_rrf = cp.weighted_rrf
    bm25 = SimpleNamespace(retrieve=lambda *_args, **_kwargs: [])
    original_bm25 = bm25.retrieve
    called = []

    def retrieve(query, **_kwargs):
        called.append(query)
        if case == "failure" and query == "locked":
            raise RuntimeError("lỗi retrieval")
        bm25.retrieve(query, eligible_row_ids=[])
        cp.weighted_rrf([], [], [])

    seeds = [
        {"query_id": q, "query": q, "origin": "OFFICIAL_QA", "split": "dev"}
        for q in (("extra",) if case == "missing" else ("locked", "extra"))
    ]
    engine = SimpleNamespace(retrieve=retrieve, bm25=bm25)
    if case == "extra":
        preparation.build_dev(engine, seeds, [], [])
        result = json.loads((tmp_path / "dev_pipeline.json").read_text())
        assert [r["query_id"] for r in result["queries"]] == ["locked"]
        assert called == ["locked"]
        receipt = json.loads((tmp_path / "dev_receipt.json").read_text())
        assert {r["query_id"]: r.get("excluded_reason") for r in receipt["audit"]} == {
            "locked": None,
            "extra": "OUTSIDE_LOCKED_DEV",
        }
    else:
        with pytest.raises(ValueError, match="Dev thay đổi danh sách"):
            preparation.build_dev(engine, seeds, [], [])
        assert not (tmp_path / "dev_pipeline.json").exists()
    assert cp.weighted_rrf is original_rrf
    assert bm25.retrieve is original_bm25


def test_rebuilt_negatives_exclude_forms_and_near_positive(preparation, tmp_path, monkeypatch):
    monkeypatch.setattr(preparation.rt, "OUT", tmp_path)
    monkeypatch.setattr(preparation.rt, "rows", lambda _: [])
    monkeypatch.setattr(preparation.rt, "sha", lambda _: "sha")
    metadata = []
    units = []
    for index, uid in enumerate(("positive", "near", "far", "form")):
        metadata.append(
            {
                "row_id": index,
                "unit_id": uid,
                "source_entity_id": f"v:{uid}",
                "unit_type": "PROVISION_VERSION",
                "document": {"number": "1/2024/QH15"},
                "structure": {
                    "path": ["CHAPTER:I", f"ARTICLE:{index + 1}"]
                    if uid != "form"
                    else ["APPENDIX:1", "FORM:1"]
                },
            }
        )
        units.append({"unit_id": uid, "text_raw": f"nội dung {uid}"})
    engine = SimpleNamespace(
        bm25=SimpleNamespace(score_rows=lambda _: {0: 10.0, 1: 9.0, 2: 8.0, 3: 100.0}),
        dense=SimpleNamespace(
            model=SimpleNamespace(encode=lambda *_args, **_kwargs: np.array([[1.0, 0.0]])),
            vector_row_ids=np.array([0, 1, 2, 3]),
            embeddings=np.array([[1.0, 0.0], [0.99, 0.14], [0.90, 0.43], [0.0, 1.0]]),
        ),
    )
    seed = {
        "query_id": "q1",
        "query": "câu hỏi",
        "query_time": None,
        "split": "train",
        "family_id": "f1",
        "origin": "OFFICIAL_QA",
        "positives": ["positive"],
    }
    preparation.mine(engine, [seed], metadata, units)
    result = json.loads((tmp_path / "pairs_real.jsonl").read_text())
    assert result["positives"] == ["positive"]
    assert result["negatives"] == [{"unit_id": "far", "type": "N_LEX"}]


def test_rebuilt_negatives_exclude_alnum_and_vbhn_equiv(preparation, tmp_path, monkeypatch):
    monkeypatch.setattr(preparation.rt, "OUT", tmp_path)
    monkeypatch.setattr(preparation.rt, "rows", lambda _: [])
    monkeypatch.setattr(preparation.rt, "sha", lambda _: "sha")
    base = (
        "Người lao động làm việc đủ mười hai tháng cho một người sử dụng lao động "
        "thì được nghỉ hằng năm hưởng nguyên lương theo hợp đồng."
    )
    punct = (
        "Người lao động làm việc đủ mười hai tháng cho một người sử dụng lao động; "
        "thì được nghỉ hằng năm, hưởng nguyên lương theo hợp đồng!"
    )
    vbhn = (
        "Người lao động làm việc đủ mười hai tháng cho một người sử dụng lao động "
        "thì được nghỉ hằng năm hưởng nguyên lương theo hợp"
    )
    other = "Thời giờ làm việc bình thường không quá tám giờ trong một ngày."
    docs = [
        ("pos", "45/2019/QH14", "Bộ luật Lao động", 113, base),
        ("punct", "145/2020/NĐ-CP", "Nghị định 145", 66, punct),
        ("vbhn", "5325/VBHN-BLĐTBXH", "Văn bản hợp nhất", 10, vbhn),
        ("far", "45/2019/QH14", "Bộ luật Lao động", 105, other),
    ]
    metadata = [
        {
            "row_id": i,
            "unit_id": uid,
            "source_entity_id": f"v:{uid}",
            "unit_type": "PROVISION_VERSION",
            "document": {"number": doc, "title": title},
            "structure": {"path": ["CHAPTER:I", f"ARTICLE:{art}"]},
        }
        for i, (uid, doc, title, art, _) in enumerate(docs)
    ]
    units = [{"unit_id": uid, "text_raw": txt} for uid, _, _, _, txt in docs]
    engine = SimpleNamespace(
        bm25=SimpleNamespace(score_rows=lambda _: {0: 10.0, 1: 9.0, 2: 8.5, 3: 5.0}),
        dense=SimpleNamespace(
            model=SimpleNamespace(encode=lambda *_args, **_kwargs: np.array([[1.0, 0.0]])),
            vector_row_ids=np.array([0, 1, 2, 3]),
            embeddings=np.array([[1.0, 0.0], [0.5, 0.8], [0.5, 0.8], [0.1, 0.99]]),
        ),
    )
    seed = {
        "query_id": "q_equiv",
        "query": "nghỉ hằng năm",
        "query_time": None,
        "split": "train",
        "family_id": "f1",
        "origin": "OFFICIAL_QA",
        "positives": ["pos"],
    }
    preparation.mine(engine, [seed], metadata, units)
    result = json.loads((tmp_path / "pairs_real.jsonl").read_text())
    assert result["negatives"] == [{"unit_id": "far", "type": "N_LEX"}]
