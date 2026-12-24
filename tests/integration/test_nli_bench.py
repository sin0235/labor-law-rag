"""Bench NLI và replay quy tắc: chấm theo layout runtime thật, replay không cần model."""

import json
import subprocess
import sys
from types import SimpleNamespace
from typing import Any, ClassVar

import pytest

from labor_law_rag.evaluation import nli_bench, nli_rules
from labor_law_rag.generation.verifier import NLIUnavailable, NLIVerdict


def _scores(entailment, contradiction):
    return {
        "entailment": entailment,
        "neutral": round(1.0 - entailment - contradiction, 6),
        "contradiction": contradiction,
    }


def _verdict(windows):
    mean = {k: sum(w[k] for w in windows) / len(windows) for k in windows[0]}
    return NLIVerdict(
        label=max(mean, key=mean.__getitem__),
        scores=mean,
        windows=[
            {"token_start": i * 2, "token_end": i * 2 + 3, "scores": scores}
            for i, scores in enumerate(windows)
        ],
        coverage={
            "all_tokens_covered": True,
            "token_count": len(windows) * 2 + 1,
            "window_count": len(windows),
        },
    )


class FakeNLI:
    """Trả điểm theo hypothesis; ghi lại context runtime đã nối vào premise."""

    _DEFAULT_THRESHOLD_POLICY: ClassVar[dict[str, Any]] = {
        "policy_id": "MDEBERTA_XNLI_DIAGNOSTIC_V1",
        "entailment_min": 0.7,
        "contradiction_max": 0.2,
    }
    model_info: ClassVar[dict] = {
        "name": "fake",
        "revision": "0",
        "policy": _DEFAULT_THRESHOLD_POLICY,
    }

    def __init__(self, table):
        self.table = table
        self.calls = []
        self.threshold_policy: dict[str, Any] = dict(self._DEFAULT_THRESHOLD_POLICY)

    def score(self, premise, hypothesis, *, context=""):
        self.calls.append({"premise": premise, "hypothesis": hypothesis, "context": context})
        if hypothesis == "quá dài":
            raise NLIUnavailable("facts/hypothesis tự vượt giới hạn token NLI")
        return _verdict(self.table[hypothesis])


def _pair(uid, hypothesis, label, premise="Điều 1. Người lao động được nghỉ 12 ngày."):
    return {
        "uid": uid,
        "premise": premise,
        "hypothesis": hypothesis,
        "label": label,
        "citation": {
            "document_number": "45/2019/QH14",
            "title": "Bộ luật Lao động",
            "locator": "Điều 1",
        },
    }


def test_runtime_layout_goes_through_verifier_with_and_without_metadata():
    nli = FakeNLI({"đúng": [_scores(0.9, 0.05)]})
    rows = nli_bench.run(
        [_pair("p1", "đúng", "entailment")], nli, layouts=("runtime",), metadata=(True, False)
    )
    assert [row["metadata"] for row in rows] == ["with", "without"]
    assert all(row["runtime_verdict"] == "SUPPORTED" and len(row["windows"]) == 1 for row in rows)
    with_meta, without_meta = nli.calls
    assert "document_number=45/2019/QH14" in with_meta["context"]
    assert without_meta["context"] == ""
    assert with_meta["premise"] == without_meta["premise"] == rows[0]["premise"]


def test_calibration_layout_scores_without_context():
    nli = FakeNLI({"đúng": [_scores(0.9, 0.05)]})
    (row,) = nli_bench.run(
        [_pair("p1", "đúng", "entailment")], nli, layouts=("calibration",), metadata=()
    )
    assert row["layout"] == "calibration" and row["metadata"] is None
    assert nli.calls[0]["context"] == ""


def test_nli_error_is_recorded_not_raised():
    nli = FakeNLI({})
    (row,) = nli_bench.run(
        [_pair("p1", "quá dài", "neutral")], nli, layouts=("runtime",), metadata=(True,)
    )
    assert row["error"].startswith("NLIUnavailable") and "windows" not in row


def test_bench_refuses_temperature_scaled_nli():
    nli = FakeNLI({})
    nli.threshold_policy = {**nli.threshold_policy, "temperature": 1.3}
    with pytest.raises(nli_bench.NLIBenchError, match="temperature 1"):
        nli_bench.run(
            [_pair("p1", "đúng", "entailment")], nli, layouts=("runtime",), metadata=(True,)
        )


def test_load_pairs_rejects_quote_and_application_claims(tmp_path):
    for claim_type in ("QUOTE", "APPLICATION"):
        path = tmp_path / f"{claim_type}.jsonl"
        path.write_text(json.dumps({**_pair("p1", "x", "entailment"), "claim_type": claim_type}))
        with pytest.raises(nli_bench.NLIBenchError, match="schema"):
            nli_bench.load_pairs(path)


def _bench_row(uid, label, windows, premise=None):
    return {
        "uid": uid,
        "label": label,
        "premise": premise or f"premise {uid}",
        "hypothesis": f"h {uid}",
        "layout": "runtime",
        "metadata": "with",
        "temperature": 1.0,
        "windows": [{"scores": scores} for scores in windows],
    }


def test_contradiction_rules_differ_only_when_another_window_entails():
    # Cửa sổ 1 entail mạnh, cửa sổ 2 có contradiction vượt ngưỡng nhưng thấp hơn entailment tốt nhất.
    windows = [_scores(0.9, 0.02), _scores(0.3, 0.25)]
    policy = nli_rules.DIAGNOSTIC_POLICY
    assert (
        nli_rules.decide([{"scores": s} for s in windows], policy, "ANY_WINDOW")["supported"]
        is False
    )
    assert (
        nli_rules.decide([{"scores": s} for s in windows], policy, "DOMINATES_MAX_ENTAILMENT")[
            "supported"
        ]
        is True
    )
    dominated = [_scores(0.75, 0.05), _scores(0.1, 0.8)]
    assert (
        nli_rules.decide([{"scores": s} for s in dominated], policy, "DOMINATES_MAX_ENTAILMENT")[
            "supported"
        ]
        is False
    )


def test_replay_matches_runtime_verdict_for_diagnostic_policy():
    table = {
        "a": [_scores(0.9, 0.02), _scores(0.3, 0.25)],
        "b": [_scores(0.8, 0.05)],
        "c": [_scores(0.5, 0.1)],
    }
    nli = FakeNLI(table)
    pairs = [_pair(h, h, "entailment") for h in table]
    rows = nli_bench.run(pairs, nli, layouts=("runtime",), metadata=(True,))
    decided = nli_rules.replay(rows, nli_rules.DIAGNOSTIC_POLICY, "ANY_WINDOW")
    assert (
        [row["supported"] for row in decided]
        == [row["runtime_verdict"] == "SUPPORTED" for row in rows]
        == [False, True, False]
    )


def test_metrics_auroc_and_errors_are_counted():
    rows = [
        _bench_row("tp", "entailment", [_scores(0.9, 0.01)]),
        _bench_row("fn", "entailment", [_scores(0.6, 0.01)]),
        _bench_row("fp", "neutral", [_scores(0.8, 0.01)]),
        _bench_row("tn", "contradiction", [_scores(0.1, 0.8)]),
        {"uid": "err", "label": "neutral", "layout": "runtime", "error": "NLIUnavailable: x"},
    ]
    result = nli_rules.report(rows, nli_rules.DIAGNOSTIC_POLICY, "ANY_WINDOW", n_bootstrap=200)
    assert result["rows_scored"] == 4 and result["rows_error"] == 1
    assert {k: result["support"][k] for k in ("tp", "fp", "fn", "tn")} == {
        "tp": 1,
        "fp": 1,
        "fn": 1,
        "tn": 1,
    }
    assert result["support"]["precision"] == 0.5 and result["support"]["recall"] == 0.5
    # Điểm max entailment: dương 0,9 và 0,6; âm 0,8 và 0,1 -> 3 trong 4 cặp xếp đúng.
    assert result["auroc_max_entailment"] == 0.75
    assert result["ci95_cluster"]["clusters"] == 4


def test_temperature_policy_is_applied_once_and_prescaled_rows_are_rejected():
    row = _bench_row("x", "entailment", [_scores(0.72, 0.02)])
    hot = {**nli_rules.DIAGNOSTIC_POLICY, "temperature": 2.0}
    assert nli_rules.replay([row], nli_rules.DIAGNOSTIC_POLICY, "ANY_WINDOW")[0]["supported"]
    assert not nli_rules.replay([row], hot, "ANY_WINDOW")[0]["supported"]
    with pytest.raises(nli_rules.NLIRulesError, match="hai lần"):
        nli_rules.replay([{**row, "temperature": 1.5}], hot, "ANY_WINDOW")


def test_rules_cli_writes_report_and_refuses_overwrite(tmp_path):
    bench = tmp_path / "bench.jsonl"
    rows = [
        _bench_row("1", "entailment", [_scores(0.9, 0.01)]),
        _bench_row("2", "neutral", [_scores(0.2, 0.01)]),
    ]
    bench.write_text(
        "\n".join(json.dumps(r) for r in [{"record": "NLI_BENCH_HEADER"}, *rows]) + "\n",
        encoding="utf-8",
    )
    out = tmp_path / "replay.json"
    command = [
        sys.executable,
        "-m",
        "labor_law_rag.evaluation.nli_rules",
        "--input",
        str(bench),
        "--output",
        str(out),
        "--layout",
        "runtime",
        "--n-bootstrap",
        "100",
    ]
    subprocess.run(command, check=True, capture_output=True)
    result = json.loads(out.read_text(encoding="utf-8"))
    assert result["rows_scored"] == 2 and result["support"]["precision"] == 1.0
    assert result["contradiction_rule"] == "ANY_WINDOW" and result["policy_sha256"] is None
    again = subprocess.run(command, capture_output=True, check=False)
    assert again.returncode != 0


def test_runtime_context_never_takes_source_identity_path():
    nli = FakeNLI({"Điều 1. Người lao động được nghỉ 12 ngày.": [_scores(0.95, 0.01)]})
    pair = _pair("same", "Điều 1. Người lao động được nghỉ 12 ngày.", "entailment")
    (row,) = nli_bench.run([pair], nli, layouts=("runtime",), metadata=(True,))
    assert len(nli.calls) == 1 and row["runtime_verdict"] == "SUPPORTED"


def test_fake_nli_namespace_without_policy_is_accepted():
    nli = SimpleNamespace(score=FakeNLI({"đúng": [_scores(0.9, 0.0)]}).score, model_info={})
    (row,) = nli_bench.run(
        [_pair("p", "đúng", "entailment")], nli, layouts=("runtime",), metadata=(True,)
    )
    assert row["runtime_policy_id"] == "MDEBERTA_XNLI_DIAGNOSTIC_V1"
