"""Kiểm các phép chặn của panel_scoring: mỗi test ứng với một lỗi eval đã gặp hoặc scorer cũ để lọt."""

import pytest

from labor_law_rag.evaluation.panel_scoring import (
    PanelScoringError,
    bootstrap,
    check_completeness,
    check_legal_as_of,
    check_lineage,
    gold_components,
    mean_ci,
    merge_results,
    ranked,
    score_query,
)


def status_on(versions, day):
    return (versions or {}).get(day, "UNKNOWN_START")


def row(
    system, qid, status="COMPLETED", day="2024-01-01", dense="BAAI/bge-m3", rev="r1", units="u1"
):
    return {
        "system": system,
        "query_id": qid,
        "run_status": status,
        "legal_as_of": day,
        "result": {
            "query_plan": {"legal_as_of": day},
            "models": {
                "dense": {"name": dense, "revision": rev},
                "reranker": {"name": "rr", "revision": "x"},
            },
            "index_input_hashes": {"logical_retrieval_units_sha256": units},
            "graph_binding": {"manifest_sha256": "g1", "logical_units_sha256": units},
        },
        "retrieval": {"pre_rerank": ["A::1"], "post_rerank": ["A::1"]},
    }


def test_ranked_drops_repeats_and_keeps_unit_without_article():
    assert ranked(["A", "A", None, "B", None, "A"]) == ["A", None, "B", None]


def test_score_query_metrics_follow_frozen_definitions():
    keys = [None] * 9 + ["G1"] + ["X"] * 40 + ["G2"]
    got = score_query(keys, {"G1", "G2"}, "2024-01-01", {"G1", "G2", "X"}, {}, status_on)
    assert got["recall10"] == 0.5  # đơn vị không có Điều vẫn chiếm vị trí trong 10 đầu
    assert got["mrr10"] == pytest.approx(1 / 10)
    assert got["recall100"] == 1.0
    assert got["complete50"] == 1.0  # chỉ đếm Điều, bỏ None: G2 đứng thứ 3 trong danh sách Điều
    assert got["temporal_invalid10"] == 0.0


def test_failed_run_scores_zero_everywhere():
    got = score_query([], {"G"}, "2024-01-01", {"G"}, {}, status_on)
    assert all(value == 0.0 for value in got.values())


def test_query_without_gold_is_an_error():
    with pytest.raises(PanelScoringError):
        score_query(["A"], set(), "2024-01-01", set(), {}, status_on)


def test_temporal_states_split_ended_not_yet_unverified():
    versions = {"E": {"2024-01-01": "ENDED"}, "N": {"2024-01-01": "NOT_YET"}}
    got = score_query(["E", "N", "U", "V"], {"V"}, "2024-01-01", {"V"}, versions, status_on)
    assert (got["ended10"], got["not_yet10"], got["unverified10"]) == (0.25, 0.25, 0.25)
    assert got["temporal_invalid10"] == 0.5


def test_duplicate_runs_across_shards_are_rejected():
    sources = [
        ("shard1", [row("C1", "q1")], lambda r: r["system"] + "@pub"),
        ("shard2", [row("C1", "q1")], lambda r: r["system"] + "@pub"),
    ]
    with pytest.raises(PanelScoringError, match="trùng lượt"):
        merge_results(sources)


def test_failed_runs_are_kept_separately_not_dropped():
    merged = merge_results(
        [("a", [row("C1", "q1"), row("C1", "q2", status="RUN_FAILURE")], lambda r: r["system"])]
    )
    assert set(merged["done"]["C1"]) == {"q1"}
    assert set(merged["failed"]["C1"]) == {"q2"}
    report = check_completeness(["q1", "q2"], merged, ["C1"])
    assert report["C1"] == {"completed": 1, "run_failures": 1, "missing": 0}


def test_missing_queries_fail_completeness():
    merged = merge_results([("a", [row("C1", "q1")], lambda r: r["system"])])
    with pytest.raises(PanelScoringError, match="thiếu 1 câu"):
        check_completeness(["q1", "q2"], merged, ["C1"])
    merged = merge_results([("a", [row("C1", "q1"), row("X", "q1")], lambda r: r["system"])])
    with pytest.raises(PanelScoringError):
        check_completeness(["q1", "q2"], merged, [], allow_incomplete=False)
    report = check_completeness(["q1"], merged, ["C1"], allow_incomplete=True)
    assert report["X"]["missing"] == 0


def test_mixed_model_versions_in_one_system_are_rejected():
    done = {"P1@pub": {"q1": row("P1", "q1", rev="r1"), "q2": row("P1", "q2", rev="r2")}}
    with pytest.raises(PanelScoringError, match="chữ ký lineage"):
        check_lineage(done, "u1")


def test_units_other_than_pinned_are_rejected():
    done = {"C1@pub": {"q1": row("C1", "q1", units="u2")}}
    with pytest.raises(PanelScoringError, match="units đã ghim"):
        check_lineage(done, "u1")
    assert (
        check_lineage({"C1@pub": {"q1": row("C1", "q1")}}, "u1")["C1@pub"]["dense_revision"] == "r1"
    )


def test_legal_as_of_must_match_pinned_day():
    merged = merge_results([("a", [row("C1", "q1", day="2024-02-02")], lambda r: r["system"])])
    with pytest.raises(PanelScoringError, match="legal_as_of"):
        check_legal_as_of(merged, {"q1": "2024-01-01"}, ["C1"])
    check_legal_as_of(merged, {"q1": "2024-02-02"}, ["C1"])


def test_gold_components_join_queries_sharing_gold_transitively():
    comp = gold_components(
        ["a", "b", "c", "d"], {"a": {"X"}, "b": {"X", "Y"}, "c": {"Y"}, "d": {"Z"}}
    )
    assert comp["a"] == comp["b"] == comp["c"] != comp["d"]


def test_bootstrap_is_deterministic_and_reports_counts():
    a = {f"q{i}": {"m": float(i % 2)} for i in range(20)}
    b = {f"q{i}": {"m": 0.0} for i in range(20)}
    family = {q: q for q in a}
    first = bootstrap(a, b, "m", family, n=500, seed=7)
    assert first == bootstrap(a, b, "m", family, n=500, seed=7)
    assert (first["mean"], first["wins"], first["losses"], first["n"]) == (0.5, 10, 0, 20)
    low, high = first["ci95_cluster"]
    assert low <= 0.5 <= high
    low, high = mean_ci({q: v["m"] for q, v in a.items()}, family, n=500)
    assert low <= 0.5 <= high
