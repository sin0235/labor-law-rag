import json

import pytest

from labor_law_rag.official.evaluation.evaluate import rrf
from labor_law_rag.official.retrieval.exact_reference import ExactReference


def _doc(i, valid_from, valid_to):
    return {
        "id": i,
        "number": "58/2010/QH12" if i == "1" else "129/2025/QH15",
        "doc_type": "Luật",
        "title": f"Luật Viên chức số {'58/2010/QH12' if i == '1' else '129/2025/QH15'}",
        "issue_date": "2010-11-15" if i == "1" else "2025-12-10",
        "valid_from": valid_from,
        "valid_to": valid_to,
        "end_known": True,
    }


@pytest.fixture
def root(tmp_path):
    docs = [_doc("1", "2012-04-01", "2026-07-01"), _doc("2", "2026-07-01", None)]
    (tmp_path / "documents.jsonl").write_text("\n".join(json.dumps(d) for d in docs), "utf-8")
    provisions = [
        {"doc_id": d["id"], "kind": "article", "label": label}
        for d in docs
        for label in ("32", "33")
    ]
    (tmp_path / "provisions.jsonl").write_text(
        "\n".join(json.dumps(p) for p in provisions), "utf-8"
    )
    units = [
        {
            "unit_id": f"{d['id']}:article:{label}#0",
            "provision_id": f"{d['id']}:article:{label}",
            "doc_id": d["id"],
            "valid_from": d["valid_from"],
            "valid_to": d["valid_to"],
        }
        for d in docs
        for label in ("32", "33")
    ]
    (tmp_path / "units.jsonl").write_text("\n".join(json.dumps(u) for u in units), "utf-8")
    return tmp_path


def test_temporal_picks_version_in_force_and_b0_picks_latest(root):
    exact = ExactReference(root)
    query = "Theo Điều 32 Luật Viên chức thì viên chức có quyền gì?"
    assert exact.refs(query, "2026-01-01", temporal=True) == ["1:32"]
    assert exact.refs(query, "2026-01-01", temporal=False) == ["2:32"]


def test_refs_keep_mention_order_drop_mask_and_return_empty_without_reference(root):
    exact = ExactReference(root)
    query = "Theo Điều 33 và Điều 32 Luật Viên chức số 58/2010/QH12 thì sao?"
    assert exact.refs(query, "2026-01-01", temporal=True) == ["1:33", "1:32"]
    assert exact.refs(query, "2026-01-01", temporal=True, mask=["1:33"]) == ["1:32"]
    assert (
        exact.refs("Viên chức nghỉ việc cần báo trước bao lâu?", "2026-01-01", temporal=True) == []
    )


def test_temporal_drops_article_without_live_unit(root):
    exact = ExactReference(root)
    query = "Theo Điều 32 Luật Viên chức số 129/2025/QH15 thì sao?"
    assert exact.refs(query, "2026-01-01", temporal=True) == []  # bản 2025 hiệu lực từ 2026-07-01
    assert exact.refs(query, "2026-01-01", temporal=False) == ["2:32"]


def test_weighted_rrf_default_equals_unweighted_and_weight_changes_order():
    a, b = ["x", "y"], ["y", "x"]
    assert rrf([a, b]) == rrf([a, b], weights=[1, 1])
    assert rrf([a, b], weights=[3, 1]) == ["x", "y"]
    assert rrf([a, b], weights=[1, 3]) == ["y", "x"]
    with pytest.raises(ValueError):
        rrf([a, b], weights=[1])


def test_split_pair_ignores_colon_inside_brackets():
    from scripts.official_v2.retrieval import score_rankings

    assert score_rankings.split_pair("c1lite-d10-e10+x[3:2:1]:b0+x[3:2:1]") == (
        "c1lite-d10-e10+x[3:2:1]",
        "b0+x[3:2:1]",
    )
    assert score_rankings.split_pair("p1_r8:base") == ("p1_r8", "base")


def test_extend_budget_keeps_head_then_groups_in_order():
    from labor_law_rag.official.retrieval.combined import amend_candidates, extend_budget

    ranked = [f"a{i}" for i in range(10)]
    out = extend_budget(ranked, [(["x", "a1", "y"], 2), (["z"], 1)], budget=6)
    assert out[:3] == ["a0", "a1", "a2"] and out[3:6] == ["x", "y", "z"]
    assert out[6:] == ["a3", "a4", "a5", "a6", "a7", "a8", "a9"]
    with pytest.raises(ValueError):
        extend_budget(ranked, [([], 7)], budget=6)
    links = {"a0": {"m", "a1"}, "a1": {"n"}}
    assert amend_candidates(ranked, links, seed_k=2) == ["m", "n"]
