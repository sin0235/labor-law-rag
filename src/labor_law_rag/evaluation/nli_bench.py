"""Chấm cặp (premise, hypothesis, label) bằng NLI đã pin, lưu điểm từng cửa sổ ở temperature 1.

Hai layout:
- `calibration`: gọi `TransformersNLI.score(premise, hypothesis)` không context, giống `calibration.main`.
- `runtime`: dựng một GeneratorContext C1 tối thiểu (một issue, một evidence) rồi gọi đúng
  `validate_claims` và `verify_claim_support` của runtime, để có chuỗi nối context, metadata citation và phép
  gộp cửa sổ như khi trả lời thật. Không tự viết lại phép gộp.

Ghi chú từ audit kế hoạch (docs/reports/nghien_cuu_va_ke_hoach_nli_2026-11-15.md, mục 8.2):
- Claim C1 phải có `issue_ids`; nếu thiếu, `validate_claims` từ chối. Chỉ gọi `verify_claim_support` thì
  claim thiếu issue vẫn SUPPORTED mà không chấm cặp nào, nên bench luôn chạy `validate_claims` trước và kiểm
  `nli_pair_count == 1`.
- Không dựng claim QUOTE và không truyền `original_claim_texts`, để không đi đường `SOURCE_TEXT_IDENTITY`.
- Chế độ không metadata: citation có `document_number`, `title`, `locator` rỗng (trường rỗng bị bỏ khỏi context).
- Điểm phải ở temperature 1: không nạp `calibration_path`, vì `score()` tự scale khi policy có temperature.

Chạy thật cần GPU; test dùng NLI giả.
"""

from __future__ import annotations

import argparse
import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path

from labor_law_rag.generation.calibration import LABELS
from labor_law_rag.generation.verifier import (
    NLIUnavailable,
    VerificationError,
    validate_claims,
    verify_claim_support,
)

LAYOUTS = ("calibration", "runtime")
CLAIM_TYPES = {"RULE", "CONCLUSION", "LIMITATION"}
_ISSUE_ID = "issue-1"
_EVIDENCE_ID = "E1"


class NLIBenchError(ValueError):
    """File cặp NLI hoặc NLI truyền vào không hợp lệ cho bench."""


def load_pairs(path: Path) -> tuple[list[dict], str]:
    data = path.read_bytes()
    rows, seen = [], set()
    for number, line in enumerate(data.decode("utf-8").splitlines(), 1):
        if not line.strip():
            continue
        row = json.loads(line)
        if (
            not isinstance(row, dict)
            or row.get("label") not in LABELS
            or any(
                not isinstance(row.get(key), str) or not row[key].strip()
                for key in ("uid", "premise", "hypothesis")
            )
            or row.get("claim_type", "RULE") not in CLAIM_TYPES
            or not isinstance(row.get("citation", {}), dict)
        ):
            raise NLIBenchError(f"dòng {number} sai schema cặp NLI")
        if row["uid"] in seen:
            raise NLIBenchError(f"uid trùng: {row['uid']}")
        seen.add(row["uid"])
        rows.append(row)
    if not rows:
        raise NLIBenchError("file cặp NLI rỗng")
    return rows, hashlib.sha256(data).hexdigest()


def runtime_context(row: dict, *, with_metadata: bool) -> tuple[dict, dict]:
    """GeneratorContext C1 tối thiểu và claim một issue, một evidence cho cặp này."""
    source = row.get("citation", {}) if with_metadata else {}
    citation = {
        "document_number": source.get("document_number", "") if with_metadata else "",
        "title": source.get("title", "") if with_metadata else "",
        "locator": source.get("locator", "") if with_metadata else "",
        "version_id": source.get("version_id", "bench"),
        "url": source.get("url", "https://bench.invalid/"),
    }
    context = {
        "schema_version": 1,
        "system": "C1",
        "question": row.get("question", row["hypothesis"]),
        "case_facts": [],
        "issues": [
            {
                "issue_id": _ISSUE_ID,
                "text": row.get("question", row["hypothesis"]),
                "evidence_role": "DIRECT_RULE",
                "required_evidence_roles": ["DIRECT_RULE"],
                "case_fact_ids": [],
            }
        ],
        "evidence_path": [],
        "evidence": [
            {
                "evidence_id": _EVIDENCE_ID,
                "text": row["premise"],
                "roles": ["DIRECT_RULE"],
                "issue_ids": [_ISSUE_ID],
                "citation": citation,
            }
        ],
    }
    claim = {
        "claim_id": "C",
        "claim_type": row.get("claim_type", "RULE"),
        "text": row["hypothesis"],
        "evidence_ids": [_EVIDENCE_ID],
        "case_fact_ids": [],
        "issue_ids": [_ISSUE_ID],
        "depends_on": [],
    }
    return context, claim


def _check_temperature_one(nli) -> None:
    policy = getattr(nli, "threshold_policy", {}) or {}
    if policy.get("temperature", 1.0) != 1.0:
        raise NLIBenchError("NLI đang nạp policy có temperature; bench phải chấm ở temperature 1")


def _window_rows(windows: list[dict]) -> list[dict]:
    return [
        {key: window[key] for key in ("token_start", "token_end", "scores") if key in window}
        for window in windows
    ]


def score_row(row: dict, nli, *, layout: str, with_metadata: bool = True) -> dict:
    """Chấm một cặp theo layout; lỗi NLI (ví dụ hypothesis quá dài) ghi vào `error`, không dừng cả lượt."""
    base = {
        "uid": row["uid"],
        "label": row["label"],
        "premise": row["premise"],
        "hypothesis": row["hypothesis"],
        "layout": layout,
        "metadata": None if layout == "calibration" else ("with" if with_metadata else "without"),
        "temperature": 1.0,
    }
    try:
        if layout == "calibration":
            verdict = nli.score(row["premise"], row["hypothesis"])
            windows = verdict.windows
            extra = {"coverage": verdict.coverage}
        elif layout == "runtime":
            context, claim = runtime_context(row, with_metadata=with_metadata)
            cleaned = validate_claims([claim], context)
            result = verify_claim_support(cleaned, context, nli)
            if result["nli_pair_count"] != 1:
                raise NLIBenchError(
                    f"{row['uid']}: runtime chấm {result['nli_pair_count']} cặp, cần 1"
                )
            evidence_verdict = result["claims"][0]["evidence_verdicts"][0]
            windows = evidence_verdict["windows"]
            extra = {
                "coverage": evidence_verdict["coverage"],
                "runtime_verdict": result["claims"][0]["verdict"],
                "runtime_policy_id": result["policy"].get("policy_id"),
            }
        else:
            raise NLIBenchError(f"layout không hỗ trợ: {layout}")
    except (NLIUnavailable, VerificationError) as error:
        return {**base, "error": f"{type(error).__name__}: {error}"}
    return {**base, "windows": _window_rows(windows), **extra}


def run(
    rows: list[dict], nli, *, layouts: tuple[str, ...], metadata: tuple[bool, ...]
) -> list[dict]:
    _check_temperature_one(nli)
    out = []
    for row in rows:
        for layout in layouts:
            if layout == "calibration":
                out.append(score_row(row, nli, layout=layout))
            else:
                out.extend(
                    score_row(row, nli, layout=layout, with_metadata=flag) for flag in metadata
                )
    return out


def main() -> None:
    parser = argparse.ArgumentParser(description="Chấm cặp NLI theo layout hiệu chỉnh và runtime")
    parser.add_argument(
        "--input", type=Path, required=True, help="JSONL: uid, premise, hypothesis, label"
    )
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--layouts", default="calibration,runtime")
    parser.add_argument("--metadata", default="with,without", help="with, without hoặc cả hai")
    parser.add_argument("--device", default="cuda:0")
    args = parser.parse_args()
    layouts = tuple(item for item in args.layouts.split(",") if item)
    metadata = tuple(
        {"with": True, "without": False}[item] for item in args.metadata.split(",") if item
    )
    if not layouts or set(layouts) - set(LAYOUTS) or ("runtime" in layouts and not metadata):
        parser.error("layouts/metadata không hợp lệ")
    if args.output.exists():
        parser.error("không ghi đè file bench hiện có")
    from labor_law_rag.generation.verifier import TransformersNLI

    rows, input_sha256 = load_pairs(args.input)
    nli = TransformersNLI(device=args.device)
    scored = run(rows, nli, layouts=layouts, metadata=metadata)
    header = {
        "record": "NLI_BENCH_HEADER",
        "created_at": datetime.now(UTC).isoformat(),
        "input": str(args.input),
        "input_sha256": input_sha256,
        "pairs": len(rows),
        "layouts": list(layouts),
        "metadata": ["with" if flag else "without" for flag in metadata],
        "model": nli.model_info,
        "temperature": 1.0,
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("w", encoding="utf-8") as handle:
        for record in [header, *scored]:
            handle.write(json.dumps(record, ensure_ascii=False) + "\n")
    print(
        json.dumps(
            {
                "pairs": len(rows),
                "records": len(scored),
                "errors": sum("error" in r for r in scored),
            },
            ensure_ascii=False,
        )
    )


if __name__ == "__main__":
    main()
