"""Chấm câu trả lời so đáp án chính thức bằng model (`scripts/official_v2/answers/judge_answers.py`)."""

import importlib.util
import json
from pathlib import Path

import httpx
import pytest

SCRIPT = (
    Path(__file__).resolve().parents[1] / "scripts" / "official_v2" / "answers" / "judge_answers.py"
)
spec = importlib.util.spec_from_file_location("judge_answers", SCRIPT)
assert spec is not None and spec.loader is not None
judge = importlib.util.module_from_spec(spec)
spec.loader.exec_module(judge)


def _jsonl(path, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(r) + "\n" for r in rows), "utf-8")


def _fixture(tmp_path):
    root = tmp_path / "corpus"
    _jsonl(root / "qa.jsonl", [{"query_id": q, "answer": f"đáp án {q}"} for q in ("q1", "q2")])
    runs = []
    for name, answers in (("a", {"q1": "trả lời", "q2": ""}), ("b", {"q1": "khác", "q2": "y"})):
        path = tmp_path / name / "answers.jsonl"
        _jsonl(
            path,
            [
                {"query_id": q, "question": f"hỏi {q}", "status": "OK", "answer": text}
                for q, text in answers.items()
            ],
        )
        runs += ["--run", f"{name}={path}"]
    return ["--root", str(root), *runs, "--out", str(tmp_path / "out")]


def _transport(reply, seen):
    def handle(request):
        seen.append(json.loads(request.content))
        return httpx.Response(200, json={"choices": [{"message": {"content": reply}}]})

    return httpx.MockTransport(handle)


def test_empty_answer_scored_without_call_and_summary_paired(tmp_path, monkeypatch):
    monkeypatch.setenv("LLM_API_KEY", "k")
    seen = []
    judge.main(_fixture(tmp_path), transport=_transport('{"verdict": "DUNG"}', seen))
    assert len(seen) == 3  # câu trả lời rỗng không gọi model
    out = json.loads((tmp_path / "out" / "summary.json").read_text("utf-8"))
    assert out["n"] == 2
    assert out["runs"]["a"]["counts"] == {"DUNG": 1, "KHONG_TRA_LOI": 1}
    assert out["runs"]["a"]["score"]["mean"] == 0.5
    assert out["runs"]["b"]["score"]["mean"] == 1.0
    assert out["pairs"]["b:a"]["diff"] == 0.5
    sent = json.dumps(seen[0], ensure_ascii=False)
    assert "đáp án q1" in sent and '"a"' not in seen[0]["messages"][1]["content"]


def test_bad_verdict_stops_without_summary(tmp_path, monkeypatch):
    monkeypatch.setenv("LLM_API_KEY", "k")
    with pytest.raises(SystemExit, match="chưa chấm"):
        judge.main(_fixture(tmp_path), transport=_transport("linh tinh", []))
    assert not (tmp_path / "out" / "summary.json").exists()
