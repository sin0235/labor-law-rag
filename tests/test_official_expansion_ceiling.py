"""Trần của nguồn bổ sung cùng văn bản (`scripts/official_v2/retrieval/expansion_ceiling.py`)."""

import importlib.util
import json
from pathlib import Path

import pytest

SCRIPT = (
    Path(__file__).resolve().parents[1]
    / "scripts"
    / "official_v2"
    / "retrieval"
    / "expansion_ceiling.py"
)
spec = importlib.util.spec_from_file_location("expansion_ceiling", SCRIPT)
assert spec is not None and spec.loader is not None
ceiling = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ceiling)


def _jsonl(path, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(r) + "\n" for r in rows), "utf-8")


def _unit(article, text, heading="", valid_to=None):
    doc, label = article.split(":")
    return {
        "unit_id": f"{doc}:article:{label}#0",
        "provision_id": f"{doc}:article:{label}",
        "doc_id": doc,
        "part": 0,
        "heading": heading,
        "text_raw": text,
        "valid_from": "2000-01-01",
        "valid_to": valid_to,
        "end_known": valid_to is not None,
    }


def test_counts_recovered_missed_gold_per_source(tmp_path):
    root = tmp_path / "corpus"
    _jsonl(
        root / "units.jsonl",
        [
            _unit("d:1", "xem Điều 2 Nghị định này và Điều 3 Nghị định này"),
            _unit("d:2", "hai"),
            _unit("d:3", "ba", valid_to="2001-01-01"),
            _unit("d:4", "bốn", heading="Giải thích từ ngữ"),
            _unit("d:5", "năm"),
        ],
    )
    _jsonl(
        root / "datasets" / "dev_b.jsonl",
        [
            {
                "query_id": "q",
                "query_time": "2020-01-01",
                "gold": ["d:1", "d:2", "d:3", "d:4", "d:5"],
                "mask": [],
            }
        ],
    )
    selected = tmp_path / "selected.jsonl"
    _jsonl(selected, [{"query_id": "q", "policy": "p", "articles": ["d:1"]}])
    ceiling.main(
        [
            "--root",
            str(root),
            "--selected",
            str(selected),
            "--policy",
            "p",
            "--anchors",
            "5",
            "--out",
            str(tmp_path / "out.json"),
        ]
    )
    out = json.loads((tmp_path / "out.json").read_text("utf-8"))
    assert out["missed_pairs"] == 4
    # d:3 hết hiệu lực tại ngày hỏi nên không được tính là tìm lại
    assert out["sources"]["reference"] == {
        "recovered": 1,
        "median_added": 1,
        "questions_completed": 0,
    }
    assert out["sources"]["definition"]["recovered"] == 1
    assert out["sources"]["transition"] == {
        "recovered": 0,
        "median_added": 0,
        "questions_completed": 0,
    }
    assert out["sources"]["all"]["recovered"] == 2
    assert out["sources"]["same_document"]["recovered"] == 3


@pytest.mark.parametrize(
    ("extra", "message"),
    [
        (["--set", "./test_b"], "tên tập"),
        (["--set", "test_b"], "test"),
        (["--anchors", "0"], "anchors"),
    ],
)
def test_rejects_test_set_and_non_positive_anchors(tmp_path, extra, message):
    argv = ["--root", str(tmp_path), "--selected", "x", "--policy", "p", "--out", "o", *extra]
    with pytest.raises(SystemExit, match=message):
        ceiling.main(argv)
