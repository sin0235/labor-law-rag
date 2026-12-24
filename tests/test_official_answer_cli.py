"""CLI sinh câu trả lời từ selected evidence (`scripts/official_v2/answers/answer_context.py`)."""

import importlib.util
import json
from pathlib import Path

import httpx
import pytest

SCRIPT = (
    Path(__file__).resolve().parents[1]
    / "scripts"
    / "official_v2"
    / "answers"
    / "answer_context.py"
)
spec = importlib.util.spec_from_file_location("answer_context", SCRIPT)
assert spec is not None and spec.loader is not None
answer_context = importlib.util.module_from_spec(spec)
spec.loader.exec_module(answer_context)


def _jsonl(path, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(r) + "\n" for r in rows), "utf-8")


def _fixture(tmp_path):
    root = tmp_path / "corpus"
    _jsonl(
        root / "datasets" / "dev_b.jsonl",
        [
            {"query_id": q, "query": f"Hỏi {q}?", "query_time": "2024-01-01", "gold": ["1:2"]}
            for q in ("q1", "q2")
        ],
    )
    _jsonl(root / "documents.jsonl", [{"id": "1", "number": "1/NĐ-CP", "title": "Nghị định 1"}])
    _jsonl(
        root / "units.jsonl",
        [
            {
                "unit_id": "1:article:2#0",
                "provision_id": "1:article:2",
                "doc_id": "1",
                "kind": "article",
                "part": 0,
                "n_parts": 1,
                "retrieval_text": "Điều 2. Người lao động được nghỉ 12 ngày làm việc.",
            }
        ],
    )
    selected = tmp_path / "selected.jsonl"
    _jsonl(
        selected,
        [
            {"query_id": q, "policy": "official", "unit_ids": ["1:article:2#0"]}
            for q in ("q1", "q2")
        ],
    )
    return [
        "--root",
        str(root),
        "--selected",
        str(selected),
        "--limit",
        "1",
        "--base-url",
        "http://local/v1",
        "--out",
        str(tmp_path / "out"),
    ]


def _transport(content, seen):
    def handle(request):
        seen.append(json.loads(request.content))
        return httpx.Response(
            200,
            json={
                "model": "m",
                "choices": [{"message": {"content": content}, "finish_reason": "stop"}],
            },
        )

    return httpx.MockTransport(handle)


def _rows(tmp_path):
    text = (tmp_path / "out" / "answers.jsonl").read_text("utf-8")
    return [json.loads(line) for line in text.splitlines()]


def test_writes_answer_with_citations_and_respects_limit(tmp_path, monkeypatch):
    monkeypatch.setenv("LLM_API_KEY", "bi-mat-gia")
    seen = []
    content = json.dumps(
        {
            "relevant_segment_ids": ["E1.S1"],
            "coverage": "SUFFICIENT",
            "answer": [
                {
                    "claim_id": "C1",
                    "claim_type": "CONCLUSION",
                    "segment_ids": ["E1.S1"],
                    "issue_ids": [],
                    "case_fact_ids": [],
                    "depends_on": [],
                    "text": "Được nghỉ 12 ngày làm việc.",
                }
            ],
        }
    )
    # lượt dò để lấy ID đoạn theo đúng context thật
    answer_context.main(_fixture(tmp_path), transport=_transport("{}", []))
    first = answer_context.segment_ids_of(answer_context.last_context)[0]
    (tmp_path / "out" / "answers.jsonl").unlink()
    answer_context.main(
        _fixture(tmp_path), transport=_transport(content.replace("E1.S1", first), seen)
    )
    rows = _rows(tmp_path)
    assert len(rows) == 1 and len(seen) == 1
    row = rows[0]
    assert row["status"] == "OK"
    assert row["answer"] == "Được nghỉ 12 ngày làm việc [1]."
    assert row["citations"][0]["locator"] == "Điều 2"
    assert row["citations"][0]["url"].endswith("--1")
    assert row["gold_in_context"] == 1.0
    assert row["semantic_verification"] == "NOT_RUN"
    assert "bi-mat-gia" not in (tmp_path / "out" / "answers.jsonl").read_text("utf-8")


def test_invalid_output_is_recorded_not_hidden(tmp_path, monkeypatch):
    monkeypatch.setenv("LLM_API_KEY", "k")
    answer_context.main(_fixture(tmp_path), transport=_transport("không phải JSON", []))
    row = _rows(tmp_path)[0]
    assert row["status"] == "INVALID_OUTPUT"
    assert row["answer"] is None and row["raw_output"] == "không phải JSON"


def test_failed_question_is_retried_and_test_set_rejected(tmp_path, monkeypatch):
    monkeypatch.setenv("LLM_API_KEY", "k")
    seen = []
    argv = _fixture(tmp_path)
    answer_context.main(argv, transport=_transport("x", seen))
    answer_context.main(argv, transport=_transport("x", seen))
    assert len(seen) == 2  # câu chưa OK được gọi lại
    with pytest.raises(SystemExit, match="test"):
        answer_context.main([*argv, "--set", "test_b"], transport=_transport("x", seen))


def test_sample_is_seeded_and_test_set_needs_flag(tmp_path, monkeypatch):
    monkeypatch.setenv("LLM_API_KEY", "k")
    argv = _fixture(tmp_path)
    picked = []
    for name in ("a", "b"):
        run = [*argv[:-1], str(tmp_path / name), "--sample", "7"]
        answer_context.main(run, transport=_transport("x", []))
        lines = (tmp_path / name / "answers.jsonl").read_text("utf-8").splitlines()
        picked.append([json.loads(x)["query_id"] for x in lines])
    assert picked[0] == picked[1] and len(picked[0]) == 1
    data = tmp_path / "corpus" / "datasets"
    (data / "test_b.jsonl").write_text((data / "dev_b.jsonl").read_text("utf-8"), "utf-8")
    answer_context.main(
        [*argv, "--set", "test_b", "--allow-test", "--workers", "2", "--limit", "2"],
        transport=_transport("x", []),
    )
    assert len(_rows(tmp_path)) == 2


def test_direct_prompt_cites_only_context_evidence(tmp_path, monkeypatch):
    monkeypatch.setenv("LLM_API_KEY", "k")
    seen = []
    good = json.dumps(
        {"coverage": "SUFFICIENT", "answer": "Được nghỉ 12 ngày [E1].", "evidence_ids": ["E1"]}
    )
    argv = [*_fixture(tmp_path), "--prompt", "direct", "--reasoning-effort", "high"]
    answer_context.main(argv, transport=_transport(good, seen))
    row = _rows(tmp_path)[0]
    assert row["status"] == "OK" and row["answer"] == "Được nghỉ 12 ngày [E1]."
    assert row["citations"][0]["evidence_id"] == "E1"
    assert row["citations"][0]["locator"] == "Điều 2"
    assert seen[0]["reasoning_effort"] == "high"
    assert "Điều 2. Người lao động" in seen[0]["messages"][1]["content"]


@pytest.mark.parametrize(
    "reply",
    [
        {"coverage": "SUFFICIENT", "answer": "x [E9].", "evidence_ids": ["E1"]},
        {"coverage": "SUFFICIENT", "answer": "x", "evidence_ids": ["E9"]},
        {"coverage": "SUFFICIENT", "answer": "x", "evidence_ids": []},
        {"coverage": "KHAC", "answer": "x", "evidence_ids": ["E1"]},
        {"coverage": "INSUFFICIENT", "answer": "", "evidence_ids": []},
    ],
)
def test_direct_prompt_rejects_invented_citations(tmp_path, monkeypatch, reply):
    monkeypatch.setenv("LLM_API_KEY", "k")
    argv = [*_fixture(tmp_path), "--prompt", "direct"]
    answer_context.main(argv, transport=_transport(json.dumps(reply), []))
    assert _rows(tmp_path)[0]["status"] == "INVALID_OUTPUT"


def test_insufficient_answer_states_it_without_citation(tmp_path, monkeypatch):
    monkeypatch.setenv("LLM_API_KEY", "k")
    reply = {"coverage": "INSUFFICIENT", "answer": "Chưa đủ căn cứ để trả lời.", "evidence_ids": []}
    argv = [*_fixture(tmp_path), "--prompt", "direct"]
    answer_context.main(argv, transport=_transport(json.dumps(reply), []))
    row = _rows(tmp_path)[0]
    assert row["status"] == "OK" and row["answer"] == "Chưa đủ căn cứ để trả lời."
    assert row["citations"] == []


def test_direct_prompt_requires_partial_answers_and_polite_style(tmp_path):
    from labor_law_rag.official.evidence_selection.direct_answer import (
        PROMPT_VERSION,
        direct_messages,
    )

    context = {"question": "Q?", "evidence": []}
    system = direct_messages(context)[0]["content"]
    assert PROMPT_VERSION == "direct_answer_v2"
    assert "chưa đủ căn cứ" in system and "trả lời được phần nào" in system
    assert "lịch sự" in system


def test_ids_file_restricts_questions(tmp_path, monkeypatch):
    monkeypatch.setenv("LLM_API_KEY", "k")
    ids = tmp_path / "ids.json"
    ids.write_text(json.dumps(["q2"]), "utf-8")
    argv = _fixture(tmp_path)
    argv[argv.index("--limit") + 1] = "5"
    answer_context.main([*argv, "--ids", str(ids)], transport=_transport("x", []))
    assert [row["query_id"] for row in _rows(tmp_path)] == ["q2"]
