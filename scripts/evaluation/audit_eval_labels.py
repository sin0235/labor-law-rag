"""Kiểm nhãn eval theo hai mốc: snapshot và ngày đăng Q&A; ghi bản đóng băng mới, không sửa v2.

Gold của PRIMARY_OFFICIAL_QA là Điều mà đáp án nguồn trích dẫn (AUTO_SOURCE_DERIVED). Script này đối
chiếu từng Điều gold với interval của metadata C1 tại (a) mốc snapshot, như panel v2, và (b) ngày đăng
của Q&A (`publication_text`). Ngày đăng chỉ là bằng chứng về thời điểm trích dẫn, không phải `legal_as_of`
của vụ việc (`publication_is_legal_as_of=false` giữ nguyên). Không đổi nhãn v2 và không gọi mô hình.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
EVAL = ROOT / "data/processed/expand/evaluation"
FREEZE_V2 = EVAL / "eval_freeze_2026-11-02_v2/eval_set.jsonl"
SOURCE = EVAL / "official_qa_source_2026-11-01_v1"
METADATA = (
    ROOT
    / "tmp/release_work/release10/corpus/artifacts/indexes/expand/fair_eval_v48_data_repair/c1/metadata/metadata.jsonl"
)
OUT = EVAL / "eval_freeze_2026-11-09_v3"
SNAPSHOT = "2026-09-04"
# Units của index C1 v49: cổng `temporal_validity` dùng để chọn panel và chấm phải là cùng một chuẩn.
UNITS = ROOT / (
    "tmp/release_work/release10/corpus/data/processed/expand/2026-09-04/fair_eval_v48_data_repair/"
    "logical_units/logical_retrieval_units.jsonl"
)
UNITS_SHA256 = "03e73f258fbc2f534cf4f402f0d0c092935ad87cddc5f763ae4550a34571bbed"


def sha(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def rows(path: Path) -> list[dict]:
    return [
        json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()
    ]


def article_key(row: dict) -> str | None:
    number = (row.get("document") or {}).get("number")
    parts = [p for p in (row.get("structure") or {}).get("path", []) if p.startswith("ARTICLE:")]
    return f"{number}::article:{parts[0].split(':', 1)[1]}" if number and parts else None


def versions_by_article(
    metadata_rows: list[dict],
) -> dict[str, list[tuple[str | None, str | None]]]:
    """Chỉ PROVISION_VERSION có interval; valid_to là cận trên loại trừ, như scripts/score_version_panels.py."""
    out = defaultdict(list)
    for row in metadata_rows:
        key = article_key(row) if row.get("unit_type") == "PROVISION_VERSION" else None
        if key:
            interval = (row.get("temporal") or {}).get("legal_interval") or {}
            out[key].append((interval.get("valid_from"), interval.get("valid_to")))
    return out


def status_on(versions: list[tuple[str | None, str | None]] | None, day: str) -> str:
    """COVERS, ENDED (mọi version đã kết thúc), NOT_YET (mọi version chưa bắt đầu), UNKNOWN_START hoặc NO_VERSION."""
    if not versions:
        return "NO_VERSION"
    if any(
        start is not None and start <= day and (end is None or day < end) for start, end in versions
    ):
        return "COVERS"
    if any(start is None for start, _ in versions):
        return "UNKNOWN_START"
    if all(start is not None and start > day for start, _ in versions):
        return "NOT_YET"
    return "ENDED"


def publication_day(text: str | None) -> str | None:
    match = re.search(r"(\d{2})/(\d{2})/(\d{4})", text or "")
    return f"{match[3]}-{match[2]}-{match[1]}" if match else None


def frame(snapshot: list[str], publication: list[str]) -> str:
    """Khung chấm v3; không dùng output của hệ thống nào."""
    if all(s == "COVERS" for s in snapshot):
        return "SNAPSHOT_VALID"
    if all(p == "COVERS" for p in publication):
        return "REPLAY_AT_PUBLICATION"
    return "LABEL_REVIEW_NEEDED"


def audit(
    freeze: list[dict], labels: dict, records: dict, versions: dict, valid_at=None
) -> list[dict]:
    """`valid_at(ngày)` trả tập Điều có version mà `temporal_validity` là TRUE; thiếu thì chỉ dùng interval thô."""
    result = []
    for item in freeze:
        qid = item["query_id"]
        day = publication_day(records[qid].get("publication_text"))
        gold = item["source_article_keys"]
        snapshot = [status_on(versions.get(k), SNAPSHOT) for k in gold]
        publication = [
            status_on(versions.get(k), day) if day else "NO_PUBLICATION_DATE" for k in gold
        ]
        # Điều CURRENT của panel v2 phải là COVERS tại snapshot; kiểm lại để bắt lệch luật.
        v2_current = item["gold_epoch"] == "CURRENT"
        events = sorted(
            {m["date"] for m in labels[qid].get("question_time_mentions") or [] if m.get("date")}
        )
        verdict = frame(snapshot, publication)
        gate = None
        if valid_at is not None and day:
            gate = [k in valid_at(day) for k in gold]
            if verdict == "REPLAY_AT_PUBLICATION" and not all(gate):
                verdict = "LABEL_REVIEW_NEEDED"  # interval thô nói còn hiệu lực nhưng cổng C1 không cho vào retrieval
        result.append(
            {
                "query_id": qid,
                "panel_v2": item["gold_epoch"],
                "current_detail_v2": item["current_detail"],
                "publication_date": day,
                "publication_is_legal_as_of": records[qid].get("publication_is_legal_as_of"),
                "event_dates_in_question": events,
                "event_after_publication": bool(events and day and events[-1] > day),
                "gold": [
                    {
                        "article_key": k,
                        "at_snapshot": s,
                        "at_publication": p,
                        "gate_valid_at_publication": None if gate is None else g,
                    }
                    for k, s, p, g in zip(
                        gold, snapshot, publication, gate or [None] * len(gold), strict=True
                    )
                ],
                "frame_v3": verdict,
                "snapshot_consistent_with_v2": (frame(snapshot, publication) == "SNAPSHOT_VALID")
                == v2_current
                or not v2_current,
            }
        )
    return result


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, default=OUT)
    args = parser.parse_args()
    freeze = rows(FREEZE_V2)
    freeze = [r for r in freeze if r["set"] == "PRIMARY_OFFICIAL_QA"]
    labels = {
        r["query_id"]: r for r in rows(EVAL / "official_qa_source_2026-11-01_v1/labels.jsonl")
    }
    records = {r["query_id"]: r for r in rows(SOURCE / "records.jsonl")}
    versions = versions_by_article(rows(METADATA))
    if sha(UNITS) != UNITS_SHA256:
        raise ValueError("File units khác index C1 đã khóa")
    sys.path.insert(0, str(ROOT))
    sys.path.insert(1, str(ROOT / "src"))
    from scripts.score_version_panels import verified_articles

    valid_at = verified_articles(rows(METADATA), rows(UNITS), SNAPSHOT)
    audited = audit(freeze, labels, records, versions, valid_at)
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "label_audit.jsonl").write_text(
        "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in audited), encoding="utf-8"
    )
    table = Counter((r["panel_v2"], r["frame_v3"]) for r in audited)
    manifest = {
        "status": "AUTO_AUDIT_NOT_MANUAL_REVIEW",
        "responsible_person": "Trần Phúc Toàn",
        "supersedes": None,
        "freeze_v2_unchanged": True,
        "queries": len(audited),
        "snapshot": SNAPSHOT,
        "panel_v2_by_frame_v3": {f"{a}|{b}": n for (a, b), n in sorted(table.items())},
        "v2_current_not_valid_at_snapshot": sum(
            r["panel_v2"] == "CURRENT" and r["frame_v3"] != "SNAPSHOT_VALID" for r in audited
        ),
        "inputs": {
            "freeze_v2": [str(FREEZE_V2.relative_to(ROOT)), sha(FREEZE_V2)],
            "source_records": [
                str((SOURCE / "records.jsonl").relative_to(ROOT)),
                sha(SOURCE / "records.jsonl"),
            ],
            "source_labels": [
                str((SOURCE / "labels.jsonl").relative_to(ROOT)),
                sha(SOURCE / "labels.jsonl"),
            ],
            "metadata": [str(METADATA.relative_to(ROOT)), sha(METADATA)],
            "units": [str(UNITS.relative_to(ROOT)), UNITS_SHA256],
        },
        "event_after_publication": sum(r["event_after_publication"] for r in audited),
        "limits": [
            "Ngày đăng không phải legal_as_of của vụ việc; chỉ chứng minh Điều gold còn hiệu lực lúc trích dẫn",
            "valid_to là cận trên loại trừ; valid_to rỗng coi là chưa kết thúc, như scorer v2",
            "REPLAY_AT_PUBLICATION đòi mọi Điều gold hợp lệ theo interval thô và theo temporal_validity (cổng C1)",
            "Cấp Điều, chưa phân biệt từng version",
            "Đây là kiểm tự động theo interval corpus, không phải review thủ công",
        ],
    }
    (args.out / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(
        json.dumps(
            {"queries": len(audited), "panel_v2_by_frame_v3": manifest["panel_v2_by_frame_v3"]},
            ensure_ascii=False,
        )
    )


if __name__ == "__main__":
    main()
