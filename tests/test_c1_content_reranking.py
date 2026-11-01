"""Chấm cửa sổ nguồn; giữ source, budget và context dùng ở bước sau."""

from copy import deepcopy
from types import SimpleNamespace

import pytest

from labor_law_rag.retrieval import c1_content


def source_unit():
    return {
        "unit_id": "unit",
        "source_entity_id": "version",
        "text_raw": "Điều kiện riêng.",
        "retrieval_text": "[DOCUMENT] 1/2020/X — Nguồn\n[UNIT_TYPE] PROVISION_VERSION\n"
        "[STRUCTURAL_CONTEXT]\nĐiều 3. Phạm vi\n[TEXT] Điều kiện riêng.",
        "structural_context_sources": [{"text": "Điều 3. Phạm vi"}],
        "provenance": {"artifact_id": "source"},
    }


def context_frames(text, uid="unit"):
    return [
        {"text": text, "word_start": 0, "word_end": len(text.split()), "provider_unit_ids": [uid]}
    ]


def test_short_target_cannot_override_source_window_relevance():
    units = {
        sid: {**source_unit(), "unit_id": uid, "source_entity_id": sid}
        for sid, uid in (("relevant", "u1"), ("irrelevant", "u2"))
    }
    originals = [
        {"unit_id": unit["unit_id"], "source_entity_id": sid, "text": f"Context đầy đủ của {sid}"}
        for sid, unit in units.items()
    ]
    frames = {row["unit_id"]: context_frames(row["text"], row["unit_id"]) for row in originals}

    def rerank(_question, inputs):
        return [
            {
                **row,
                "reranker_score": (
                    20.0
                    if row["unit_id"].startswith("content-target")
                    and row["source_entity_id"] == "irrelevant"
                    else 2.0
                    if row["source_entity_id"] == "relevant"
                    else 1.0
                ),
            }
            for row in inputs
        ]

    actual = c1_content.rerank_content_windows(
        SimpleNamespace(rerank=rerank), "Hỏi", originals, units, frames
    )
    assert [row["source_entity_id"] for row in actual] == ["relevant", "irrelevant"]
    assert [row["reranker_score"] for row in actual] == [2.0, 1.0]
    assert all(set(row["reranker_input_views"]) == {"context"} for row in actual)


def test_source_window_scores_without_losing_source_context():
    unit = source_unit()
    before = deepcopy(unit)
    original = {"unit_id": "unit", "source_entity_id": "version", "text": "Toàn bộ context nguồn."}
    seen = []

    def rerank(question, windows):
        assert question == "Điều kiện là gì?"
        assert len({r["source_entity_id"] for r in windows}) == 1
        seen.extend(windows)
        return [
            {**r, "reranker_score": 3.0 if r["unit_id"].startswith("content-target") else -1.0}
            for r in windows
        ]

    result = c1_content.rerank_content_windows(
        SimpleNamespace(rerank=rerank),
        "Điều kiện là gì?",
        [original],
        {"version": unit},
        {"unit": context_frames(original["text"])},
    )
    assert len(seen) == 1 and len(result) == 1
    assert result[0]["unit_id"] == "unit"
    assert result[0]["source_entity_id"] == "version"
    assert result[0]["text"] == original["text"]
    assert result[0]["reranker_score"] == -1.0
    assert result[0]["reranker_best_view"] == "context"
    assert set(result[0]["reranker_input_views"]) == {"context"}
    assert unit == before


@pytest.mark.parametrize(
    "tamper", ["unit_id", "source_entity_id", "text", "reranker_score", "missing"]
)
def test_source_window_rejects_corrupted_model_result(tamper):
    unit = source_unit()
    original = {"unit_id": "unit", "source_entity_id": "version", "text": "Context"}

    def rerank(question, windows):
        result = [{**r, "reranker_score": 1.0} for r in windows]
        if tamper == "missing":
            return result[:-1]
        result[-1][tamper] = float("nan") if tamper == "reranker_score" else "changed"
        return result

    with pytest.raises(ValueError, match="mapping/text|thiếu hoặc thừa"):
        c1_content.rerank_content_windows(
            SimpleNamespace(rerank=rerank),
            "Hỏi",
            [original],
            {"version": unit},
            {"unit": context_frames(original["text"])},
        )


@pytest.mark.parametrize("duplicate_frame", [False, True])
def test_source_windows_deduplicate_identical_frames_and_keep_source_budget(duplicate_frame):
    units = {
        f"v{i}": {**source_unit(), "unit_id": f"u{i}", "source_entity_id": f"v{i}"}
        for i in range(100)
    }
    windows = [
        {"unit_id": u["unit_id"], "source_entity_id": sid, "text": "Context nguồn"}
        for sid, u in units.items()
    ]

    def rerank(question, inputs):
        assert len(inputs) == 100
        assert len({r["source_entity_id"] for r in inputs}) == 100
        return [{**r, "reranker_score": 1.0} for r in inputs]

    result = c1_content.rerank_content_windows(
        SimpleNamespace(rerank=rerank),
        "Hỏi",
        windows,
        units,
        {
            row["unit_id"]: context_frames(row["text"], row["unit_id"])
            * (2 if duplicate_frame else 1)
            for row in windows
        },
    )
    assert len(result) == 100
    assert all(set(row["reranker_input_views"]) == {"context"} for row in result)
    assert all(
        len(row["reranker_context_window_scores"]) == (2 if duplicate_frame else 1)
        for row in result
    )


def test_canonical_windows_cover_full_source_and_preserve_original_context():
    body = "Điều 3. " + " ".join(f"từ{i}" for i in range(1200))
    document = "[DOCUMENT] 1/2020/X — Nguồn"
    original = {
        "unit_id": "child",
        "source_entity_id": "version-child",
        "text": (
            document
            + "\n[UNIT_TYPE] PROVISION_VERSION\n[TEXT] TÊN CHƯƠNG\n\n"
            + document
            + "\n[VALID_TO] UNKNOWN\n[TEXT] "
            + body
        ),
    }
    metadata = {
        uid: {
            "unit_id": uid,
            "source_entity_id": sid,
            "provenance": {"artifact_id": "source"},
            "structure": {"path": path},
        }
        for uid, sid, path in (
            ("chapter", "vc", ["CHAPTER:I"]),
            ("article", "va", ["CHAPTER:I", "ARTICLE:3"]),
            ("child", "version-child", ["CHAPTER:I", "ARTICLE:3", "CLAUSE:2"]),
        )
    }
    before = deepcopy(original)
    frames = c1_content.canonical_content_windows(original, ["chapter", "article"], metadata)
    assert len(frames) == 3
    words = body.split()
    covered = set()
    for frame in frames:
        assert frame["text"] == (
            document
            + "\n[STRUCTURE] ARTICLE:3\n[TEXT] "
            + " ".join(words[frame["word_start"] : frame["word_end"]])
        )
        assert frame["provider_unit_ids"] == ["article"]
        assert frame["word_end"] - frame["word_start"] <= 512
        covered.update(range(frame["word_start"], frame["word_end"]))
    assert covered == set(range(len(words))) and original == before


def test_canonical_windows_reject_cross_artifact_context():
    original = {
        "unit_id": "child",
        "source_entity_id": "vc",
        "text": ("[DOCUMENT] 1/2020/X — Nguồn\n[TEXT] Nội dung."),
    }
    metadata = {
        "child": {"source_entity_id": "vc", "provenance": {"artifact_id": "source"}},
        "parent": {"provenance": {"artifact_id": "other"}, "structure": {"path": ["ARTICLE:3"]}},
    }
    with pytest.raises(ValueError, match="artifact"):
        c1_content.canonical_content_windows(original, ["parent"], metadata)


def test_canonical_windows_reject_other_article_in_same_artifact():
    original = {
        "unit_id": "child",
        "source_entity_id": "vc",
        "text": ("[DOCUMENT] 1/2020/X — Nguồn\n[TEXT] Nội dung."),
    }
    metadata = {
        "child": {
            "source_entity_id": "vc",
            "provenance": {"artifact_id": "source"},
            "structure": {"path": ["ARTICLE:3", "CLAUSE:2"]},
        },
        "parent": {"provenance": {"artifact_id": "source"}, "structure": {"path": ["ARTICLE:4"]}},
    }
    with pytest.raises(ValueError, match="ancestor"):
        c1_content.canonical_content_windows(original, ["parent"], metadata)


@pytest.mark.parametrize("outer_path", [["APPENDIX:V"], ["APPENDIX:V", "FORM:1027"]])
def test_canonical_article_in_attachment_keeps_its_source_scope(outer_path):
    document = "[DOCUMENT] 1/2020/X — Nguồn"
    path = [*outer_path, "ARTICLE:7"]
    original = {
        "unit_id": "child",
        "source_entity_id": "vc",
        "text": document + "\n[TEXT] Điều 7. Điều khoản của mẫu hợp đồng.",
    }
    metadata = {
        "child": {
            "source_entity_id": "vc",
            "provenance": {"artifact_id": "a"},
            "structure": {"path": [*path, "CLAUSE:1"]},
        },
        "article": {"provenance": {"artifact_id": "a"}, "structure": {"path": path}},
    }
    frames = c1_content.canonical_content_windows(original, ["article"], metadata)
    assert frames[0]["text"] == (
        document
        + "\n[STRUCTURE] "
        + " > ".join(path)
        + "\n[TEXT] Điều 7. Điều khoản của mẫu hợp đồng."
    )
    assert frames[0]["provider_unit_ids"] == ["article"]


def test_max_context_window_keeps_source_owner_and_full_context():
    unit = source_unit()
    original = {"unit_id": "unit", "source_entity_id": "version", "text": "Toàn bộ context."}
    frames = context_frames("Cửa sổ đầu") + context_frames("Cửa sổ cuối")

    def rerank(_question, inputs):
        return [
            {**row, "reranker_score": 8.0 if row["text"] == "Cửa sổ cuối" else -2.0}
            for row in inputs
        ]

    result = c1_content.rerank_content_windows(
        SimpleNamespace(rerank=rerank), "Hỏi", [original], {"version": unit}, {"unit": frames}
    )
    assert len(result) == 1 and result[0]["reranker_score"] == 8.0
    assert result[0]["unit_id"] == "unit" and result[0]["source_entity_id"] == "version"
    assert result[0]["text"] == original["text"]
    assert result[0]["reranker_input_views"]["context"]["text"] == "Cửa sổ cuối"
    assert len(result[0]["reranker_context_window_scores"]) == 2
