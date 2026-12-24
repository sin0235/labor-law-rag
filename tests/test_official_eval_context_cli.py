"""CLI chọn và chấm context trên đầu ra rerank (`scripts/official_v2/answers/eval_context.py`)."""

import importlib.util
import json
from pathlib import Path

import pytest

SCRIPT = (
    Path(__file__).resolve().parents[1] / "scripts" / "official_v2" / "answers" / "eval_context.py"
)
spec = importlib.util.spec_from_file_location("eval_context", SCRIPT)
assert spec is not None and spec.loader is not None
eval_context = importlib.util.module_from_spec(spec)
spec.loader.exec_module(eval_context)


def _jsonl(path, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(r) + "\n" for r in rows), "utf-8")


def _unit(article, text, raw=""):
    doc, label = article.split(":")
    return {
        "unit_id": f"{article}#0",
        "provision_id": f"{doc}:article:{label}",
        "doc_id": doc,
        "part": 0,
        "heading": "",
        "text_raw": raw,
        "retrieval_text": text,
        "valid_from": "2000-01-01",
        "valid_to": None,
    }


def _fixture(tmp_path, set_name="dev_b"):
    root = tmp_path / "corpus"
    _jsonl(
        root / "datasets" / f"{set_name}.jsonl",
        [{"query_id": "q1", "gold": ["d:3"], "mask": ["d:9"], "stratum": "single"}],
    )
    texts = {"d:1": "một hai ba", "d:2": "một hai ba bốn năm", "d:3": "một", "d:9": "che"}
    _jsonl(root / "units.jsonl", [_unit(a, t) for a, t in texts.items()])
    _jsonl(root / "article_equiv.jsonl", [])
    pools = tmp_path / "pools.json"
    pools.write_text(json.dumps({"q1": {"s": ["d:9", "d:1", "d:2", "d:3"]}}), "utf-8")
    scores = tmp_path / "scores.jsonl"
    _jsonl(
        scores,
        [
            {"query_id": "q1", "article": a, "unit_id": f"{a}#0", "score": s}
            for a, s in [("d:1", 0.9), ("d:2", 0.8), ("d:3", 0.7), ("d:9", 1.0)]
        ],
    )
    return [
        "--root",
        str(root),
        "--pools",
        str(pools),
        "--scores",
        str(scores),
        "--system",
        "s",
        "--set",
        set_name,
        "--budget",
        "4",
        "--out",
        str(tmp_path / "out"),
    ]


def _run(argv):
    eval_context.main(argv, count_tokens=lambda text: len(text.split()))


def _selected(tmp_path):
    lines = (tmp_path / "out" / "selected.jsonl").read_text("utf-8").splitlines()
    return {row["policy"]: row for row in map(json.loads, lines)}


def test_end_to_end_writes_results_and_selected(tmp_path):
    _run(_fixture(tmp_path))
    results = json.loads((tmp_path / "out" / "results.json").read_text("utf-8"))
    assert results["overall"]["prefix"]["complete"]["mean"] == 0.0
    assert results["overall"]["greedy"]["complete"]["mean"] == 1.0
    assert results["pairs"]["greedy:prefix"]["complete"]["diff"] == 1.0
    assert results["config"]["budget"] == 4
    assert set(results["config"]["sha256"]) == {
        "pools",
        "scores",
        "dataset",
        "units",
        "article_equiv",
    }
    rows = _selected(tmp_path)
    assert rows["greedy"]["articles"] == ["d:1", "d:3"]
    assert rows["greedy"]["unit_ids"] == ["d:1#0", "d:3#0"]
    assert rows["greedy"]["token_count"] == 4


def test_masked_article_never_selected(tmp_path):
    _run(_fixture(tmp_path))
    assert all("d:9" not in row["articles"] for row in _selected(tmp_path).values())


def test_test_split_requires_flag(tmp_path):
    argv = _fixture(tmp_path, "test_b")
    with pytest.raises(SystemExit, match="allow-test"):
        _run(argv)
    _run([*argv, "--allow-test"])


def test_conflicting_unit_per_article_stops(tmp_path):
    argv = _fixture(tmp_path)
    with (tmp_path / "scores.jsonl").open("a", encoding="utf-8") as handle:
        row = {"query_id": "q1", "article": "d:1", "unit_id": "d:1#1", "score": 0.1}
        handle.write(json.dumps(row) + "\n")
    with pytest.raises(SystemExit, match="trùng"):
        _run(argv)


def test_missing_system_stops(tmp_path):
    argv = _fixture(tmp_path)
    argv[argv.index("--system") + 1] = "khac"
    with pytest.raises(SystemExit, match="khac"):
        _run(argv)


def test_missing_unit_text_stops(tmp_path):
    argv = _fixture(tmp_path)
    _jsonl(tmp_path / "corpus" / "units.jsonl", [_unit("d:1", "x")])
    with pytest.raises(SystemExit, match="unit"):
        _run(argv)


def test_reference_policy_adds_cited_article(tmp_path):
    argv = _fixture(tmp_path)
    texts = {"d:1": "một hai ba", "d:2": "một hai ba bốn năm", "d:3": "một", "d:9": "che"}
    raw = {"d:1": "xem Điều 4 Nghị định này"}
    units = [_unit(a, t, raw.get(a, "")) for a, t in {**texts, "d:4": "x"}.items()]
    _jsonl(tmp_path / "corpus" / "units.jsonl", units)
    _run(argv)
    row = _selected(tmp_path)["greedy_dedupe_ref1"]
    assert row["articles"] == ["d:1", "d:4"]
    assert row["referenced"] == ["d:4"]
    assert row["token_count"] == 4


@pytest.mark.parametrize("name", ["./test_b", "../datasets/test_b", "TEST_B"])
def test_set_name_cannot_bypass_test_guard(tmp_path, name):
    argv = _fixture(tmp_path, "test_b")
    argv[argv.index("--set") + 1] = name
    with pytest.raises(SystemExit):
        _run(argv)


def test_test_split_scores_only_baseline_and_official(tmp_path):
    _run([*_fixture(tmp_path, "test_b"), "--allow-test"])
    results = json.loads((tmp_path / "out" / "results.json").read_text("utf-8"))
    assert set(results["overall"]) == {"prefix", "official", "answering"}
    assert set(_selected(tmp_path)) == {"prefix", "official", "answering"}


def test_ignore_mask_keeps_masked_article_for_answering(tmp_path):
    _run([*_fixture(tmp_path), "--ignore-mask"])
    assert _selected(tmp_path)["official"]["articles"][0] == "d:9"
    results = json.loads((tmp_path / "out" / "results.json").read_text("utf-8"))
    assert results["config"]["ignore_mask"] is True


def test_full_articles_beyond_reference_depth_are_loaded(tmp_path):
    argv = _fixture(tmp_path)
    arts = [f"d{i}:1" for i in range(60)]
    units = [{**_unit(a, "x"), "unit_id": f"{a}#{p}", "part": p} for a in arts for p in (0, 1)]
    _jsonl(tmp_path / "corpus" / "units.jsonl", units)
    (tmp_path / "pools.json").write_text(json.dumps({"q1": {"s": arts}}), "utf-8")
    _jsonl(
        tmp_path / "scores.jsonl",
        [
            {"query_id": "q1", "article": a, "unit_id": f"{a}#0", "score": 100 - i}
            for i, a in enumerate(arts)
        ],
    )
    argv[argv.index("--budget") + 1] = "1000"
    _run(argv)
    assert len(_selected(tmp_path)["official_full100"]["unit_ids"]) == 120
