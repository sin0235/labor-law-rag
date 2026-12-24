"""Replay offline quyết định SUPPORTED của NLI từ điểm từng cửa sổ đã lưu, không chạy lại model.

Đầu vào là file JSONL do `nli_bench` ghi: mỗi dòng là một cặp (premise, hypothesis, label) đã chấm ở
temperature 1, kèm điểm từng cửa sổ. Module này áp policy (ngưỡng, temperature) và quy tắc contradiction,
rồi đo precision/recall/F0,5 của SUPPORTED, AUROC theo entailment lớn nhất, CI bootstrap theo nhóm premise.

Hai quy tắc contradiction:
- `ANY_WINDOW`: runtime hiện tại (`verifier.py`, `verify_claim_support`): bất kỳ cửa sổ nào có
  contradiction >= ngưỡng thì claim fail.
- `DOMINATES_MAX_ENTAILMENT`: bản sửa của overlay v36 (worktree `port/v36-review-fixes`, `verifier.py:912-925`):
  max contradiction và max entailment lấy trên mọi cửa sổ của mọi evidence của claim; claim fail khi
  max contradiction >= ngưỡng và >= max entailment.

Support giống runtime cho claim một issue: có ít nhất một cửa sổ entailment >= entailment_min. Bench chỉ dựng
claim một issue, một evidence (`nli_bench.runtime_context`), nên phép này khớp `supported_issues` của runtime.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import random
from collections import defaultdict
from pathlib import Path

from labor_law_rag.generation.calibration import LABELS, _group, scaled_scores, split_rows

CONTRADICTION_RULES = ("ANY_WINDOW", "DOMINATES_MAX_ENTAILMENT")
DIAGNOSTIC_POLICY = {
    "policy_id": "MDEBERTA_XNLI_DIAGNOSTIC_V1",
    "entailment_min": 0.70,
    "contradiction_max": 0.20,
    "temperature": 1.0,
}


class NLIRulesError(ValueError):
    """File bench hoặc policy không hợp lệ để replay."""


def _windows(row: dict) -> list[dict]:
    windows = row.get("windows")
    if not isinstance(windows, list) or not windows:
        raise NLIRulesError(f"dòng {row.get('uid')} không có cửa sổ đã chấm")
    for window in windows:
        scores = window.get("scores") if isinstance(window, dict) else None
        if (
            not isinstance(scores, dict)
            or set(scores) != LABELS
            or any(
                type(v) not in (int, float) or not math.isfinite(v) or not 0 <= v <= 1
                for v in scores.values()
            )
            or abs(sum(scores.values()) - 1.0) > 1e-4
        ):
            raise NLIRulesError(f"dòng {row.get('uid')} có điểm cửa sổ không hợp lệ")
    return windows


def decide(windows: list[dict], policy: dict, rule: str) -> dict:
    """Quyết định một claim từ cửa sổ của mọi evidence của nó (đã gộp thành một danh sách)."""
    if rule not in CONTRADICTION_RULES:
        raise NLIRulesError(f"quy tắc contradiction không hỗ trợ: {rule}")
    temperature = float(policy.get("temperature", 1.0))
    scores = [
        scaled_scores(window["scores"], temperature) if temperature != 1.0 else window["scores"]
        for window in windows
    ]
    max_entailment = max(score["entailment"] for score in scores)
    max_contradiction = max(score["contradiction"] for score in scores)
    support = max_entailment >= policy["entailment_min"]
    if rule == "ANY_WINDOW":
        contradiction = max_contradiction >= policy["contradiction_max"]
    else:
        contradiction = (
            max_contradiction >= policy["contradiction_max"] and max_contradiction >= max_entailment
        )
    return {
        "supported": support and not contradiction,
        "support": support,
        "contradiction": contradiction,
        "max_entailment": max_entailment,
        "max_contradiction": max_contradiction,
    }


def _counts(rows: list[dict]) -> dict:
    tp = sum(row["supported"] and row["label"] == "entailment" for row in rows)
    fp = sum(row["supported"] and row["label"] != "entailment" for row in rows)
    fn = sum(not row["supported"] and row["label"] == "entailment" for row in rows)
    tn = len(rows) - tp - fp - fn
    return {"tp": tp, "fp": fp, "fn": fn, "tn": tn}


def support_metrics(rows: list[dict]) -> dict:
    """Cùng công thức `calibration.support_metrics`; dương tính là nhãn entailment."""
    counts = _counts(rows)
    tp, fp, fn = counts["tp"], counts["fp"], counts["fn"]
    return {
        **counts,
        "precision": tp / (tp + fp) if tp + fp else 0.0,
        "recall": tp / (tp + fn) if tp + fn else 0.0,
        "f05": 1.25 * tp / (1.25 * tp + 0.25 * fn + fp) if tp else 0.0,
    }


def auroc(rows: list[dict]) -> float | None:
    """AUROC của max entailment (sau temperature) với nhãn entailment; hòa tính 0,5."""
    positives = [row["max_entailment"] for row in rows if row["label"] == "entailment"]
    negatives = [row["max_entailment"] for row in rows if row["label"] != "entailment"]
    if not positives or not negatives:
        return None
    wins = sum((p > n) + 0.5 * (p == n) for p in positives for n in negatives)
    return wins / (len(positives) * len(negatives))


def bootstrap_ci(rows: list[dict], *, n: int = 10000, seed: int = 7) -> dict:
    """CI 95% theo cụm premise (cùng cách lấy mẫu của `panel_scoring.bootstrap`)."""
    clusters = defaultdict(list)
    for row in rows:
        clusters[_group(row["premise"])].append(row)
    groups = [clusters[key] for key in sorted(clusters)]
    rng = random.Random(seed)
    samples = {"precision": [], "recall": [], "f05": []}
    for _ in range(n):
        picked = [row for _ in groups for row in rng.choice(groups)]
        metrics = support_metrics(picked)
        for key, values in samples.items():
            values.append(metrics[key])
    result: dict[str, object] = {"n_resamples": n, "seed": seed, "clusters": len(groups)}
    for key, values in samples.items():
        values.sort()
        result[key] = [values[int(0.025 * n)], values[min(n - 1, int(0.975 * n))]]
    return result


def replay(rows: list[dict], policy: dict, rule: str) -> list[dict]:
    """Áp policy và quy tắc lên từng dòng; dòng lỗi (không có cửa sổ) bị loại và đếm riêng."""
    for key in ("entailment_min", "contradiction_max"):
        value = policy.get(key)
        if not isinstance(value, (int, float)) or isinstance(value, bool) or not 0 <= value <= 1:
            raise NLIRulesError(f"policy thiếu {key} hợp lệ")
    decided = []
    for row in rows:
        if row.get("error"):
            continue
        if row.get("label") not in LABELS:
            raise NLIRulesError(f"dòng {row.get('uid')} có nhãn ngoài {sorted(LABELS)}")
        if row.get("temperature", 1.0) != 1.0:
            raise NLIRulesError("điểm đã scale sẵn; replay sẽ scale hai lần")
        decided.append({**row, **decide(_windows(row), policy, rule)})
    return decided


def report(rows: list[dict], policy: dict, rule: str, *, n_bootstrap: int = 10000) -> dict:
    decided = replay(rows, policy, rule)
    if not decided:
        raise NLIRulesError("không có dòng nào chấm được")
    window_counts = defaultdict(int)
    for row in decided:
        window_counts[len(row["windows"])] += 1
    return {
        "policy": dict(policy),
        "contradiction_rule": rule,
        "rows_scored": len(decided),
        "rows_error": sum(1 for row in rows if row.get("error")),
        "labels": {
            label: sum(row["label"] == label for row in decided) for label in sorted(LABELS)
        },
        "window_count_distribution": dict(sorted(window_counts.items())),
        "support": support_metrics(decided),
        "auroc_max_entailment": auroc(decided),
        "ci95_cluster": bootstrap_ci(decided, n=n_bootstrap),
    }


def load_bench(path: Path) -> tuple[dict, list[dict]]:
    lines = [line for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    if not lines:
        raise NLIRulesError("file bench rỗng")
    header = json.loads(lines[0])
    if header.get("record") != "NLI_BENCH_HEADER":
        raise NLIRulesError("dòng đầu không phải header của nli_bench")
    return header, [json.loads(line) for line in lines[1:]]


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Replay offline policy và quy tắc NLI trên điểm đã lưu"
    )
    parser.add_argument("--input", type=Path, required=True, help="JSONL do nli_bench ghi")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--layout", required=True, help="layout trong file bench, ví dụ runtime")
    parser.add_argument("--metadata", choices=("with", "without"), default="with")
    parser.add_argument("--rule", choices=CONTRADICTION_RULES, default="ANY_WINDOW")
    parser.add_argument(
        "--policy", type=Path, help="artifact CALIBRATED; bỏ trống là policy chẩn đoán"
    )
    parser.add_argument("--partition", choices=("all", "fit", "holdout"), default="all")
    parser.add_argument("--n-bootstrap", type=int, default=10000)
    args = parser.parse_args()
    if args.output.exists():
        parser.error("không ghi đè kết quả replay hiện có")
    header, rows = load_bench(args.input)
    rows = [
        row
        for row in rows
        if row.get("layout") == args.layout
        and (args.layout == "calibration" or row.get("metadata") == args.metadata)
    ]
    if args.partition != "all":
        fit, holdout = split_rows(
            [{key: row[key] for key in ("uid", "premise", "hypothesis", "label")} for row in rows]
        )
        keep = {row["uid"] for row in (fit if args.partition == "fit" else holdout)}
        rows = [row for row in rows if row["uid"] in keep]
    policy, policy_sha256 = dict(DIAGNOSTIC_POLICY), None
    if args.policy is not None:
        from labor_law_rag.generation.calibration import load_calibration

        policy, policy_sha256 = load_calibration(args.policy)
    result = {
        "bench_sha256": hashlib.sha256(args.input.read_bytes()).hexdigest(),
        "bench_header": header,
        "layout": args.layout,
        "metadata": None if args.layout == "calibration" else args.metadata,
        "partition": args.partition,
        "policy_sha256": policy_sha256,
        **report(rows, policy, args.rule, n_bootstrap=args.n_bootstrap),
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(
        json.dumps(
            {k: result[k] for k in ("rows_scored", "rows_error", "support")}, ensure_ascii=False
        )
    )


if __name__ == "__main__":
    main()
