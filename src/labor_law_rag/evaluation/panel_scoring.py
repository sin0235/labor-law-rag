"""Chấm panel retrieval cấp Điều có kiểm tính đủ, trùng lượt và lineage (CLI: `scripts/score_panel.py`).

Định nghĩa metric và bootstrap giữ đúng `artifacts/runs/expand/eval_luna_2026-11-09/replay_pub/score_replay.py` (nguồn
của bảng Q1/Q2 `multi_textual_date.json`) để số cũ tái lập được; phần thêm là các phép kiểm mà scorer cũ bỏ qua:
- trùng `(system, query_id)` giữa các file hoặc shard là lỗi (scorer cũ để dòng sau đè dòng trước);
- hệ thống thiếu câu của panel là lỗi (scorer cũ lặng lẽ thu mẫu số và so cặp trên phần giao);
- `RUN_FAILURE` tính 0 ở mọi metric trong bảng chính, mẫu số luôn là cỡ panel (scorer cũ bỏ câu lỗi khỏi trung bình);
- mọi dòng của một hệ thống phải cùng model dense, reranker, units và graph (không ghép các phiên bản khác nhau);
- `legal_as_of` của lượt chạy phải trùng mốc chấm đã ghim của câu.

Metric (cấp Điều; danh sách unit được quy về khóa Điều, đơn vị không có Điều chiếm một vị trí như bản đóng băng):
- `recall10`: tỉ lệ Điều gold có trong 10 vị trí đầu.
- `recall100`: độ phủ của cả danh sách (pool 100 unit, khoảng 35-53 Điều), không phải recall trong 100 Điều; post hoc.
- `mrr10`: nghịch đảo hạng của Điều gold đầu tiên trong 10 vị trí đầu.
- `complete50`: 1 khi mọi Điều gold nằm trong 50 Điều đầu.
- `temporal_invalid10`, `ended10`, `not_yet10`, `unverified10`: tỉ lệ trong 10 Điều đầu theo trạng thái hiệu lực tại mốc
  chấm (`temporal_invalid10` = ENDED + NOT_YET; không cùng định nghĩa `wrong_version_at_10` đóng băng).
"""

from __future__ import annotations

import json
import random
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable, Mapping
from pathlib import Path

METRICS = (
    "recall10",
    "recall100",
    "mrr10",
    "complete50",
    "temporal_invalid10",
    "ended10",
    "not_yet10",
    "unverified10",
)
PAIRED_METRICS = ("recall10", "recall100", "mrr10", "complete50", "temporal_invalid10")
STAGES = ("pre_rerank", "post_rerank")
DENSE = "dense_only"
CLUSTERINGS = ("query", "split_family", "gold_component", "gold_article")


class PanelScoringError(ValueError):
    """Đầu vào chấm không đủ hoặc không nhất quán; dừng thay vì cho ra bảng sai lặng lẽ."""


def ranked(keys: Iterable[str | None] | None) -> list[str | None]:
    """Bỏ Điều lặp, giữ thứ tự; đơn vị không có Điều (None) giữ một vị trí như `_ranked_articles` của scoring.py."""
    seen, out = set(), []
    for key in keys or []:
        if key is None:
            out.append(None)
        elif key not in seen:
            seen.add(key)
            out.append(key)
    return out


def classify(key: str, day: str, valid: set[str], versions: Mapping, status_on: Callable) -> str:
    if key in valid:
        return "VALID"
    state = status_on(versions.get(key), day)
    return state if state in ("ENDED", "NOT_YET") else "UNVERIFIED"


def score_query(
    keys: Iterable[str | None] | None,
    gold: set[str],
    day: str,
    valid: set[str],
    versions: Mapping,
    status_on: Callable,
) -> dict[str, float]:
    """Metric của một lượt; `keys` rỗng (lượt lỗi) cho 0 ở mọi metric."""
    if not gold:
        raise PanelScoringError("câu không có gold")
    slots = ranked(keys)
    articles = [k for k in slots if k is not None]
    top = articles[:10]
    states = [classify(k, day, valid, versions, status_on) for k in top]

    def share(wanted):
        return sum(s in wanted for s in states) / len(top) if top else 0.0

    return {
        "recall10": len({k for k in slots[:10] if k is not None} & gold) / len(gold),
        "recall100": len(set(articles[:100]) & gold) / len(gold),
        "mrr10": next((1 / (i + 1) for i, k in enumerate(slots[:10]) if k in gold), 0.0),
        "complete50": float(gold <= set(articles[:50])),
        "temporal_invalid10": share({"ENDED", "NOT_YET"}),
        "ended10": share({"ENDED"}),
        "not_yet10": share({"NOT_YET"}),
        "unverified10": share({"UNVERIFIED"}),
    }


def merge_results(
    sources: Iterable[tuple[str, Iterable[dict], Callable[[dict], str | None]]],
) -> dict:
    """Gộp các file kết quả theo `(system, query_id)`.

    `sources` là các bộ (nhãn nguồn, dòng, hàm đặt tên hệ thống; trả None để bỏ dòng). Trùng khóa là lỗi, kể cả khi
    hai dòng giống nhau, vì chạy trùng nghĩa là danh sách câu của các shard chưa được khóa trước khi chạy.
    """
    done: dict[str, dict[str, dict]] = defaultdict(dict)
    failed: dict[str, dict[str, dict]] = defaultdict(dict)
    origin: dict[tuple[str, str], str] = {}
    duplicates = []
    for label, rows, name_of in sources:
        for row in rows:
            name = name_of(row)
            if name is None:
                continue
            key = (name, row["query_id"])
            if key in origin:
                duplicates.append(f"{name} {row['query_id']} ({origin[key]} và {label})")
                continue
            origin[key] = label
            if row.get("run_status") == "COMPLETED":
                done[name][row["query_id"]] = row
            else:
                failed[name][row["query_id"]] = row
    if duplicates:
        raise PanelScoringError(
            f"trùng lượt (system, query_id): {duplicates[:10]} (tổng {len(duplicates)})"
        )
    return {"done": dict(done), "failed": dict(failed)}


def lineage_signature(row: dict) -> tuple:
    """Định danh phiên bản của một lượt: model dense, reranker, units và graph mà lượt đó thực sự dùng."""
    result = row.get("result") or {}
    models = result.get("models") or {}
    dense, reranker = models.get("dense") or {}, models.get("reranker") or {}
    graph = result.get("graph_binding") or {}
    hashes = result.get("index_input_hashes") or {}
    return (
        dense.get("name"),
        dense.get("revision"),
        reranker.get("name"),
        reranker.get("revision"),
        hashes.get("logical_retrieval_units_sha256"),
        graph.get("manifest_sha256"),
        graph.get("logical_units_sha256"),
    )


SIGNATURE_FIELDS = (
    "dense_name",
    "dense_revision",
    "reranker_name",
    "reranker_revision",
    "units_sha256",
    "graph_manifest_sha256",
    "graph_units_sha256",
)


def check_lineage(done: Mapping[str, Mapping[str, dict]], expected_units: str | None) -> dict:
    """Mỗi hệ thống phải có đúng một chữ ký lineage; units (nếu lượt có ghi) phải là units đã ghim."""
    report, errors = {}, []
    for system, rows in sorted(done.items()):
        signatures = Counter(lineage_signature(row) for row in rows.values())
        if len(signatures) != 1:
            errors.append(
                f"{system}: {len(signatures)} chữ ký lineage khác nhau {list(signatures.items())[:3]}"
            )
            continue
        signature = dict(zip(SIGNATURE_FIELDS, next(iter(signatures)), strict=True))
        for field in ("units_sha256", "graph_units_sha256"):
            if expected_units and signature[field] not in (None, expected_units):
                errors.append(
                    f"{system}: {field} {signature[field]} khác units đã ghim {expected_units}"
                )
        report[system] = signature
    if errors:
        raise PanelScoringError("lineage không nhất quán: " + "; ".join(errors))
    return report


def check_completeness(
    panel_ids: Iterable[str], merged: dict, required: Iterable[str], allow_incomplete: bool = False
) -> dict:
    """Số câu của panel không có lượt nào (thiếu) và có lượt lỗi theo hệ thống; thiếu là lỗi trừ khi cho phép rõ."""
    ids = set(panel_ids)
    systems = set(merged["done"]) | set(merged["failed"]) | set(required)
    report, errors = {}, []
    for system in sorted(systems):
        done = set(merged["done"].get(system, {})) & ids
        failed = set(merged["failed"].get(system, {})) & ids
        missing = sorted(ids - done - failed)
        report[system] = {
            "completed": len(done),
            "run_failures": len(failed),
            "missing": len(missing),
        }
        if missing and (system in set(required) or not allow_incomplete):
            errors.append(f"{system} thiếu {len(missing)} câu, ví dụ {missing[:3]}")
    if errors:
        raise PanelScoringError("panel chưa đủ lượt: " + "; ".join(errors))
    return report


def check_legal_as_of(merged: dict, day_of: Mapping[str, str], systems: Iterable[str]) -> None:
    """Lượt của hệ thống chạy tại ngày đăng phải dùng đúng mốc đã ghim (cả trường ngoài lẫn `query_plan`)."""
    errors = []
    for system in systems:
        for bucket in ("done", "failed"):
            for qid, row in merged[bucket].get(system, {}).items():
                if qid not in day_of:
                    continue
                plan = ((row.get("result") or {}).get("query_plan") or {}).get("legal_as_of")
                for value in (row.get("legal_as_of"), plan):
                    if value is not None and value != day_of[qid]:
                        errors.append(f"{system} {qid}: {value} khác mốc {day_of[qid]}")
                        break
    if errors:
        raise PanelScoringError(f"legal_as_of lệch mốc chấm: {errors[:10]} (tổng {len(errors)})")


def bootstrap(
    a: Mapping, b: Mapping, metric: str, family: Mapping, n: int = 10000, seed: int = 7
) -> dict:
    """Bootstrap theo cụm cho hiệu a - b; giữ đúng thứ tự cụm và hạt giống của scorer cũ để tái lập CI."""
    ids = sorted(set(a) & set(b))
    clusters = defaultdict(list)
    for q in ids:
        clusters[family[q]].append(a[q][metric] - b[q][metric])
    groups = list(clusters.values())
    rng = random.Random(seed)
    means = []
    for _ in range(n):
        picked = [rng.choice(groups) for _ in groups]
        count = sum(len(g) for g in picked)
        means.append(sum(sum(g) for g in picked) / count)
    means.sort()
    diffs = [x for g in groups for x in g]
    return {
        "mean": round(sum(diffs) / len(diffs), 4),
        "ci95_cluster": [round(means[int(0.025 * n)], 4), round(means[int(0.975 * n)], 4)],
        "wins": sum(d > 0 for d in diffs),
        "losses": sum(d < 0 for d in diffs),
        "n": len(ids),
        "clusters": len(groups),
    }


def mean_ci(
    values: Mapping[str, float], family: Mapping, n: int = 10000, seed: int = 7
) -> list[float]:
    """CI 95% của trung bình một hệ thống, bootstrap theo cụm (cùng cách lấy mẫu như `bootstrap`)."""
    clusters = defaultdict(list)
    for q in sorted(values):
        clusters[family[q]].append(values[q])
    groups = list(clusters.values())
    rng = random.Random(seed)
    means = []
    for _ in range(n):
        picked = [rng.choice(groups) for _ in groups]
        means.append(sum(sum(g) for g in picked) / sum(len(g) for g in picked))
    means.sort()
    return [round(means[int(0.025 * n)], 4), round(means[int(0.975 * n)], 4)]


def gold_components(ids: Iterable[str], gold: Mapping[str, set[str]]) -> dict[str, tuple]:
    """Cụm bootstrap: các câu chung ít nhất một Điều gold (trực tiếp hoặc bắc cầu) thuộc cùng một cụm."""
    parent: dict = {}

    def find(x):
        while parent.setdefault(x, x) != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    ids = list(ids)
    for q in ids:
        for key in gold[q]:
            parent[find(("q", q))] = find(("a", key))
    return {q: find(("q", q)) for q in ids}


def read_jsonl(path: Path) -> list[dict]:
    with Path(path).open(encoding="utf-8") as handle:
        return [json.loads(line) for line in handle if line.strip()]
