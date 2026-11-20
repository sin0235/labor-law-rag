"""Kiểm luồng pool -> rerank -> score của scripts/select_reranker_dev_b.py trên gói giả (không tải model)."""

import hashlib
import importlib.util
import json
from pathlib import Path

import pytest

pytest.importorskip("bm25s")

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "select_reranker_dev_b.py"


@pytest.fixture
def job(monkeypatch):
    spec = importlib.util.spec_from_file_location("select_reranker_dev_b", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _write_jsonl(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), "utf-8")


def _package(root: Path) -> str:
    words = ["lương", "hợp đồng", "thôi việc", "bảo hiểm", "nghỉ phép", "kỷ luật"]
    units, metadata = [], []
    for i, word in enumerate(words):
        uid = f"d:article:{i + 1}#0"
        units.append({"unit_id": uid, "retrieval_text": f"điều {i + 1} quy định về {word} {word}"})
        metadata.append(
            {
                "unit_id": uid,
                "source_entity_id": f"se{i}",
                "document": {"number": "45/2019/QH14"},
                "structure": {"path": [f"ARTICLE:{i + 1}"]},
                "unit_type": "PROVISION_VERSION",
            }
        )
    pairs = [
        {
            "query_id": "q1",
            "query": "hỏi về lương",
            "split": "dev",
            "origin": "OFFICIAL_QA",
            "positives": ["d:article:1#0"],
            "mask_units": ["d:article:2#0"],
            "credit_units": {},
        },
        {
            "query_id": "q2",
            "query": "hỏi về kỷ luật",
            "split": "dev",
            "origin": "OFFICIAL_QA",
            "positives": ["d:article:6#0"],
            "mask_units": [],
            "credit_units": {"d:article:5#0": "d:article:6#0"},
        },
        {
            "query_id": "t1",
            "query": "câu train",
            "split": "train",
            "origin": "OFFICIAL_QA",
            "positives": ["d:article:3#0"],
        },
    ]
    files = {
        "train/pairs.jsonl": pairs,
        "corpus/logical_retrieval_units.jsonl": units,
        "corpus/metadata.jsonl": metadata,
        "corpus/graph_edges.jsonl": [],
    }
    for rel, rows in files.items():
        _write_jsonl(root / rel, rows)
    freeze = {
        "files": {
            rel: {"sha256": hashlib.sha256((root / rel).read_bytes()).hexdigest()} for rel in files
        }
    }
    (root / "FREEZE.json").write_text(json.dumps(freeze), "utf-8")
    return hashlib.sha256((root / "FREEZE.json").read_bytes()).hexdigest()


class _Reranker:
    """Reranker giả: xếp unit có số Điều lớn lên trước."""

    def __init__(self):
        self.model_info = {"name": "fake"}

    def rerank(self, question, windows):
        assert all(set(w) == {"unit_id", "source_entity_id", "text"} for w in windows)
        ranked = sorted(windows, key=lambda w: -int(w["unit_id"].split(":")[2].split("#")[0]))
        return [{**w, "reranker_score": float(-i)} for i, w in enumerate(ranked)]


def test_pool_rerank_score_end_to_end(job, tmp_path, monkeypatch):
    root, out = tmp_path / "pkg", tmp_path / "out"
    monkeypatch.setattr(job, "FREEZE_SHA256", _package(root))
    monkeypatch.setattr(
        job,
        "dense_rankings",
        lambda units, queries, depth, budget: [
            [u["unit_id"] for u in reversed(units)] for _ in queries
        ],
    )
    monkeypatch.setattr(job, "load_reranker", lambda name, device: _Reranker())
    monkeypatch.setattr(job, "BOOTSTRAP", 200)
    common = ["--data-root", str(root), "--out", str(out)]
    job.main(["pool", *common, "--depth", "4"])
    pools = {p["query_id"]: p for p in job.read_jsonl(out / "pools.jsonl")}
    assert set(pools) == {"q1", "q2"}  # chỉ câu dev
    assert all(len(p["units"]) == 4 for p in pools.values())
    assert "d:article:2#0" not in pools["q1"]["units"]  # mask_units bị bỏ khỏi pool
    assert pools["q1"]["bm25"][0] == "d:article:1#0"
    job.main(["rerank", *common, "--model", "fake", "--tag", "fake", "--device", "cpu"])
    job.main(["rerank", *common, "--model", "fake", "--tag", "fake", "--device", "cpu"])
    assert len(job.read_jsonl(out / "rerank_fake.jsonl")) == 2  # chạy lại không ghi trùng
    job.main(["score", *common])
    report = json.loads((out / "score.json").read_text("utf-8"))
    assert report["queries_scored"] == 2 and set(report["systems"]) == {"RRF", "fake"}
    fake = report["systems"]["fake"]
    # q2: alias Điều 5 được tính là Điều 6 (gold) ở hạng 1; q1: gold Điều 1 đứng sau 3 Điều khác.
    assert fake["article_mrr@10"] == pytest.approx((1.0 + 1.0 / 4) / 2)
    pair = report["paired"]["RRF - fake"]["article_mrr@10"]
    assert pair["n"] == 2 and pair["wins"] + pair["losses"] <= 2


def test_refuses_changed_package(job, tmp_path, monkeypatch):
    root = tmp_path / "pkg"
    monkeypatch.setattr(job, "FREEZE_SHA256", _package(root))
    (root / "corpus/metadata.jsonl").write_text("{}\n", "utf-8")
    with pytest.raises(SystemExit, match="lệch sha256"):
        job.check_package(root)


def test_rrf_is_deterministic_on_ties(job):
    assert job.rrf([["a", "b"], ["b", "a"]]) == ["a", "b"]
    assert job.rrf([["x"], ["y", "x"]])[0] == "x"
