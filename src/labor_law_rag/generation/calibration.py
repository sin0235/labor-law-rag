"""Hiệu chỉnh xác suất/ngưỡng NLI trên development tiếng Việt, không nạp benchmark."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import unicodedata
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path

LABELS = {"entailment", "neutral", "contradiction"}


def _group(premise: str) -> str:
    text = " ".join(unicodedata.normalize("NFC", premise).casefold().split())
    return hashlib.sha256(text.encode()).hexdigest()


def split_rows(rows: list[dict]) -> tuple[list[dict], list[dict]]:
    """Khóa nhóm premise trước inference; không để cùng nguồn vào hai tập."""
    fit, holdout, seen = [], [], {}
    for row in rows:
        if (
            not isinstance(row, dict)
            or row.get("label") not in LABELS
            or any(
                not isinstance(row.get(k), str) or not row[k].strip()
                for k in ("uid", "premise", "hypothesis")
            )
        ):
            raise ValueError("development NLI sai schema")
        key = (_group(row["premise"]), " ".join(row["hypothesis"].casefold().split()))
        if key in seen:
            if seen[key] != row["label"]:
                raise ValueError("development có cùng cặp nhưng nhãn xung đột")
            continue
        seen[key] = row["label"]
        target = fit if int(key[0][:8], 16) % 10 < 7 else holdout
        target.append(row)
    for values in (fit, holdout):
        counts = Counter(row["label"] for row in values)
        if set(counts) != LABELS or min(counts.values()) < 20:
            raise ValueError("development chưa đủ ba nhãn ở mỗi partition")
    return fit, holdout


def scaled_scores(scores: dict, temperature: float) -> dict:
    """Temperature scaling không thay trọng số hoặc thứ tự logits."""
    logits = {k: math.log(max(v, 1e-12)) / temperature for k, v in scores.items()}
    peak = max(logits.values())
    exps = {k: math.exp(v - peak) for k, v in logits.items()}
    total = sum(exps.values())
    return {k: v / total for k, v in exps.items()}


def _nll(rows: list[dict], temperature: float) -> float:
    return -sum(
        math.log(max(scaled_scores(row["scores"], temperature)[row["label"]], 1e-12))
        for row in rows
    ) / len(rows)


def support_metrics(rows: list[dict], entailment: float, contradiction: float) -> dict:
    """Đo admission claim với cùng phép kiểm entailment/contradiction của runtime."""
    tp = fp = fn = tn = 0
    for row in rows:
        predicted = (
            row["scores"]["entailment"] >= entailment
            and row["scores"]["contradiction"] < contradiction
        )
        positive = row["label"] == "entailment"
        tp += predicted and positive
        fp += predicted and not positive
        fn += not predicted and positive
        tn += not predicted and not positive
    precision = tp / (tp + fp) if tp + fp else 0.0
    recall = tp / (tp + fn) if tp + fn else 0.0
    f05 = 1.25 * tp / (1.25 * tp + 0.25 * fn + fp) if tp else 0.0
    return {
        "tp": tp,
        "fp": fp,
        "fn": fn,
        "tn": tn,
        "precision": precision,
        "recall": recall,
        "f05": f05,
    }


def fit_policy(fit: list[dict], holdout: list[dict]) -> dict:
    """Fit chỉ trên fit partition; holdout chỉ đo sau khi khóa tham số."""
    for rows in (fit, holdout):
        for row in rows:
            scores = row.get("scores")
            if (
                not isinstance(scores, dict)
                or set(scores) != LABELS
                or any(
                    type(v) not in (int, float) or not math.isfinite(v) or not 0 <= v <= 1
                    for v in scores.values()
                )
                or abs(sum(scores.values()) - 1.0) > 1e-4
            ):
                raise ValueError("NLI calibration nhận scores không hợp lệ")
    temperature = min(
        (0.5 + i * 0.05 for i in range(71)), key=lambda t: (_nll(fit, t), abs(t - 1.0))
    )
    scaled = [{**r, "scores": scaled_scores(r["scores"], temperature)} for r in fit]
    candidates = []
    for e in (0.7 + i * 0.005 for i in range(60)):
        for c in (0.02 + i * 0.01 for i in range(19)):
            metrics = support_metrics(scaled, e, c)
            candidates.append((metrics["f05"], metrics["precision"], metrics["recall"], e, -c))
    _, _, _, entailment, neg_contradiction = max(candidates)
    policy = {
        "policy_id": "VIANLI_DEV_TEMPERATURE_F05_V1",
        "calibrated": True,
        "purpose": "claim_support_signal",
        "temperature": temperature,
        "entailment_min": entailment,
        "contradiction_max": -neg_contradiction,
        "calibration_scope": "VIETNAMESE_GENERAL_NLI_DEVELOPMENT",
    }
    validation = [{**r, "scores": scaled_scores(r["scores"], temperature)} for r in holdout]
    report = {
        "policy": policy,
        "fit": {
            "count": len(fit),
            "nll_before": _nll(fit, 1.0),
            "nll_after": _nll(fit, temperature),
        },
        "holdout": {
            "count": len(holdout),
            "nll_before": _nll(holdout, 1.0),
            "nll_after": _nll(holdout, temperature),
            "support_before": support_metrics(holdout, 0.7, 0.2),
            "support_after": support_metrics(validation, entailment, -neg_contradiction),
        },
    }
    check = report["holdout"]
    before, after = check["support_before"], check["support_after"]
    reasons = []
    if check["nll_after"] > check["nll_before"]:
        reasons.append("HOLDOUT_NLL_REGRESSION")
    if after["precision"] < before["precision"] or after["f05"] < before["f05"]:
        reasons.append("HOLDOUT_SUPPORT_REGRESSION")
    if not after["tp"]:
        reasons.append("NO_SUPPORTED_POSITIVE")
    report["acceptance"] = {"accepted": not reasons, "reason_codes": reasons}
    return report


def load_calibration(path: str | Path) -> tuple[dict, str]:
    """Chỉ nhận artifact đã chạy thật, cùng model/revision và có holdout độc lập."""
    from labor_law_rag.generation.verifier import _NLI_MODEL, _NLI_REVISION

    data = Path(path).read_bytes()
    artifact = json.loads(data)
    if (
        artifact.get("status") != "CALIBRATED"
        or artifact.get("model", {}).get("name") != _NLI_MODEL
        or artifact.get("model", {}).get("revision") != _NLI_REVISION
        or artifact.get("source", {}).get("dataset") != "uitnlp/ViANLI"
        or artifact.get("source", {}).get("split") != "development"
        or len(artifact.get("source", {}).get("sha256", "")) != 64
    ):
        raise ValueError("artifact NLI calibration sai model/source hoặc chưa hoàn tất")
    fit, holdout = artifact["samples"]["fit"], artifact["samples"]["holdout"]
    replay_fit, replay_holdout = split_rows(fit + holdout)
    if (
        len(replay_fit) != len(fit)
        or len(replay_holdout) != len(holdout)
        or {r["uid"] for r in replay_fit} != {r["uid"] for r in fit}
        or {r["uid"] for r in replay_holdout} != {r["uid"] for r in holdout}
        or fit_policy(fit, holdout) != artifact["calibration"]
    ):
        raise ValueError("artifact NLI calibration sai partition hoặc tham số không replay được")
    if not artifact["calibration"]["acceptance"]["accepted"]:
        raise ValueError("artifact NLI calibration không đạt kiểm tra holdout")
    return artifact["calibration"]["policy"], hashlib.sha256(data).hexdigest()


def main() -> None:
    parser = argparse.ArgumentParser(description="Hiệu chỉnh NLI development trên GPU Kaggle")
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--device", default="cuda:0")
    args = parser.parse_args()
    import torch

    from labor_law_rag.generation.verifier import TransformersNLI

    if not torch.cuda.is_available():
        parser.error("calibration inference phải chạy trên GPU Kaggle")
    if args.output.exists():
        parser.error("không ghi đè artifact calibration hiện có")
    source = args.input.read_bytes()
    rows = [json.loads(line) for line in source.decode().split("\n") if line.strip()]
    fit, holdout = split_rows(rows)
    nli = TransformersNLI(device=args.device)
    for i, row in enumerate(fit + holdout):
        verdict = nli.score(row["premise"], row["hypothesis"])
        if len(verdict.windows) != 1:
            raise ValueError("nhãn whole-premise không được dùng làm nhãn từng cửa sổ")
        row["scores"] = verdict.scores
        if i % 100 == 0:
            print(
                json.dumps({"calibration_scored": i + 1, "total": len(fit) + len(holdout)}),
                flush=True,
            )
    calibration = fit_policy(fit, holdout)
    artifact = {
        "status": "CALIBRATED" if calibration["acceptance"]["accepted"] else "REJECTED",
        "created_at": datetime.now(UTC).isoformat(),
        "model": nli.model_info,
        "source": {
            "dataset": "uitnlp/ViANLI",
            "split": "development",
            "revision": "0fec8d6ecb043a61c609f9b51f80401fdf1e84d3",
            "sha256": hashlib.sha256(source).hexdigest(),
        },
        "samples": {"fit": fit, "holdout": holdout},
        "calibration": calibration,
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(artifact, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(
        "NLI_CALIBRATION="
        + json.dumps(
            {
                "policy": calibration["policy"],
                "fit": calibration["fit"],
                "holdout": calibration["holdout"],
                "acceptance": calibration["acceptance"],
                "sha256": hashlib.sha256(args.output.read_bytes()).hexdigest(),
            },
            ensure_ascii=False,
        ),
        flush=True,
    )
    if artifact["status"] != "CALIBRATED":
        parser.exit(1, "NLI calibration bị từ chối bởi holdout; không dùng cho runtime\n")
    load_calibration(args.output)


if __name__ == "__main__":
    main()
