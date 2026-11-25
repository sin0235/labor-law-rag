"""Dựng ứng viên cho tập đo NLI pháp lý A3 từ corpus C1 v49 (kế hoạch NLI, mục 8.3).

Ứng viên chỉ là gợi ý cho người gán. Nhãn cuối (entailment / neutral / contradiction) và cờ `legal_risk` do hai
người gán độc lập quyết định; script không ghi nhãn. Hypothesis sinh bằng mẫu, không dùng LLM:

- `NUMBER_CHANGE`: đổi một con số đi kèm đơn vị (ngày, tháng, năm, giờ, tuần, lần, tuổi, người, %, đồng).
- `NEGATION`: chèn "không" trước "được" / "phải" / "có quyền" / "có trách nhiệm" đầu tiên chưa bị phủ định.
- `ACTOR_SWAP`: đổi "người lao động" với "người sử dụng lao động".
- `OMIT_EXCEPTION`: bỏ mệnh đề "trừ trường hợp ...". Theo nghĩa NLI câu này thường vẫn là entailment; rủi ro
  pháp lý ghi ở cờ `legal_risk` do người gán, không suy từ loại ứng viên.
- `NOT_MENTIONED`: một câu lấy từ unit của văn bản khác cùng cụm.
- `PARAPHRASE_SAME`: chưa có cách sinh bằng mẫu cho văn bản luật tiếng Việt (mục 8.3), nên chỉ ghi chỗ trống
  `hypothesis = ""` kèm `source_segment` để người viết tay.

Premise là `text_raw` của unit PROVISION_VERSION `normative_retrieval_eligible` thuộc ba cụm lõi (cụm lấy từ
`domain_clusters` của artifact trong catalog). Hai nhóm độ hạt:
- `ARTICLE_MULTI_WINDOW`: unit cấp Điều có từ 512 token trở lên (tokenizer mDeBERTa đã pin), nên chắc chắn bị
  chia nhiều cửa sổ dù hypothesis ngắn tới đâu; dùng để đo lỗi "contradiction ở cửa sổ khác". Trần 1.231 token là
  evidence dài nhất trong 19 evidence C1 thật đã đo (`docs/reports/nli_gate0_2026-11-15/gate0_units.json`,
  `probe_c1_evidence`); Điều dài hơn (ví dụ Điều 1 của luật sửa đổi, tới 22.648 token) chưa thấy ở runtime.
- `CLAUSE`: unit cấp Khoản dưới 509 token (vừa một cửa sổ khi không có context).
Unit cấp Điểm bị loại: text của Điểm là mục liệt kê tách khỏi câu dẫn của Khoản (ví dụ "Không đóng bảo hiểm xã
hội;"), không tự đứng thành mệnh đề.

Mỗi nhóm độ hạt chia unit thành ba loại, chọn theo hạn mức rồi chia vòng theo cụm:
- `EXCEPTION`: có câu chứa "trừ trường hợp" bỏ được (để `OMIT_EXCEPTION` có đủ ứng viên);
- `CUE`: khớp cue `CONDITION_EXCEPTION` của `retrieval/c1_evidence.py` nhưng không thuộc `EXCEPTION`;
- `PLAIN`: còn lại.
Hạn mức mặc định (10/5/15 trên 30 unit mỗi nhóm độ hạt) là tham số chọn tạm, nhóm chốt quy mô sau. Mọi lựa chọn
ngẫu nhiên dùng một seed.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import random
import re
from collections import defaultdict
from collections.abc import Callable
from pathlib import Path

from labor_law_rag.generation.calibration import _group
from labor_law_rag.retrieval.c1_evidence import _SOURCE_ROLE_CUES

CORE_CLUSTERS = ("HDLD_LIFECYCLE", "BHTN_TERMINATION", "BHXH_HDLD")
CANDIDATE_TYPES = (
    "PARAPHRASE_SAME",
    "NUMBER_CHANGE",
    "NEGATION",
    "ACTOR_SWAP",
    "OMIT_EXCEPTION",
    "NOT_MENTIONED",
)
GRANULARITIES = ("ARTICLE_MULTI_WINDOW", "CLAUSE")
KINDS = ("EXCEPTION", "CUE", "PLAIN")
MULTI_WINDOW_MIN_TOKENS = 512
MULTI_WINDOW_MAX_TOKENS = 1231
SINGLE_WINDOW_MAX_TOKENS = 509
GENERATOR_VERSION = "a3_template_candidates_v1"
_CUE = _SOURCE_ROLE_CUES["CONDITION_EXCEPTION"]

_SPLIT = re.compile(r"(?<=[.;])\s+|\s+(?=\d{1,2}\.\s)|\s+(?=[a-zđ]\)\s)")
_CLAUSE_MARKER = re.compile(r"^\d{1,2}\.\s+")
_POINT_MARKER = re.compile(r"^[a-zđ]\)\s+")
_BOILERPLATE = re.compile(
    r"\(Đã ký\)|/\.|thi hành (?:Nghị định|Thông tư|Luật|Quyết định) này", re.IGNORECASE
)
_NUMBER = re.compile(
    r"(?<![\w/.,])(\d{1,3}(?:\.\d{3})+|\d+)\s*(%|ngày|tháng|năm|giờ|tuần|lần|tuổi|người|đồng)(?!\w)"
)
_DATE_WORD = re.compile(r"(?:ngày|tháng)\s*$", re.IGNORECASE)
_MODAL = re.compile(r"\b(được|phải|có quyền|có trách nhiệm)\b", re.IGNORECASE)
_MODAL_SKIP_AFTER = re.compile(
    r"\s+(?:quy định|hướng dẫn|tính|xác định|thực hiện|áp dụng|ban hành|sửa đổi|bổ sung|ghi)\b",
    re.IGNORECASE,
)
_NEGATED_BEFORE = re.compile(r"\b(?:không|chưa|chẳng)\s+$", re.IGNORECASE)
_EMPLOYER = re.compile(r"người sử dụng lao động", re.IGNORECASE)
_EMPLOYEE = re.compile(r"người lao động", re.IGNORECASE)
_EXCEPTION_MID = re.compile(r",?\s*trừ trường hợp[^.;]*", re.IGNORECASE)
_EXCEPTION_LEAD = re.compile(r"^trừ trường hợp[^,]*,\s*", re.IGNORECASE)


class CandidateError(ValueError):
    """Đầu vào corpus/catalog không dựng được ứng viên."""


def _level(path: list[str]) -> str:
    return path[-1].split(":")[0] if path else "NONE"


def _sentence(text: str) -> str:
    text = " ".join(text.split()).strip(" ;:,.")
    return text[:1].upper() + text[1:] + "." if text else ""


def segments(text: str) -> list[str]:
    """Câu tự đứng được trong unit: bỏ tiêu đề Điều, câu dẫn kết thúc bằng ':' và mục liệt kê a), b)."""
    out = []
    for piece in _SPLIT.split(" ".join(text.split())):
        piece = piece.strip()
        if not piece or piece.startswith("Điều ") or _POINT_MARKER.match(piece):
            continue
        piece = _CLAUSE_MARKER.sub("", piece)
        if piece.endswith(":") or _BOILERPLATE.search(piece) or not piece[:1].isupper():
            continue
        if 8 <= len(piece.split()) <= 60:
            out.append(_sentence(piece))
    return out


def number_change(segment: str) -> tuple[str, dict] | None:
    for match in _NUMBER.finditer(segment):
        if _DATE_WORD.search(segment[: match.start()]):
            continue
        raw = match.group(1)
        value = int(raw.replace(".", ""))
        new = value + 1 if value <= 1 else value + max(1, value // 2)
        text = f"{new:,}".replace(",", ".") if "." in raw else str(new)
        return (
            segment[: match.start(1)] + text + segment[match.end(1) :],
            {"from": match.group(0), "to": text + segment[match.end(1) : match.end()]},
        )
    return None


def negation(segment: str) -> tuple[str, dict] | None:
    for match in _MODAL.finditer(segment):
        if _NEGATED_BEFORE.search(segment[: match.start()]) or _MODAL_SKIP_AFTER.match(
            segment, match.end()
        ):
            continue
        word = match.group(1)
        lead = "Không " + word[:1].lower() + word[1:] if match.start() == 0 else "không " + word
        return segment[: match.start()] + lead + segment[match.end() :], {"from": word, "to": lead}
    return None


def actor_swap(segment: str) -> tuple[str, dict] | None:
    if not (_EMPLOYER.search(segment) or _EMPLOYEE.search(segment)):
        return None
    marked = _EMPLOYER.sub("\x00", segment)
    marked = _EMPLOYEE.sub("\x01", marked)
    swapped = marked.replace("\x00", "người lao động").replace("\x01", "người sử dụng lao động")
    return _sentence(swapped), {"swap": ["người lao động", "người sử dụng lao động"]}


def omit_exception(segment: str) -> tuple[str, dict] | None:
    lead = _EXCEPTION_LEAD.match(segment)
    if lead:
        removed, rest = lead.group(0), segment[lead.end() :]
    else:
        match = _EXCEPTION_MID.search(segment)
        if not match:
            return None
        removed, rest = match.group(0), segment[: match.start()] + segment[match.end() :]
    rest = _sentence(rest)
    if len(rest.split()) < 6:
        return None
    return rest, {"removed": removed.strip(" ,")}


_TRANSFORMS: dict[str, Callable[[str], tuple[str, dict] | None]] = {
    "NUMBER_CHANGE": number_change,
    "NEGATION": negation,
    "ACTOR_SWAP": actor_swap,
    "OMIT_EXCEPTION": omit_exception,
}


def load_units(metadata: Path, units: Path, catalog: Path) -> list[dict]:
    """Unit PROVISION_VERSION eligible, thuộc cụm lõi, kèm text_raw; bỏ text trùng (cùng `_group`)."""
    artifacts = json.loads(catalog.read_text(encoding="utf-8")).get("artifacts")
    if not isinstance(artifacts, list):
        raise CandidateError("catalog không có danh sách artifacts")
    clusters = {a["artifact_key"]: a.get("domain_clusters") or [] for a in artifacts}
    meta = {}
    with metadata.open(encoding="utf-8") as handle:
        for line in handle:
            row = json.loads(line)
            if row.get("unit_type") != "PROVISION_VERSION" or not row.get(
                "normative_retrieval_eligible"
            ):
                continue
            core = sorted(
                set(clusters.get(row["provenance"].get("artifact_key"), [])) & set(CORE_CLUSTERS)
            )
            if core:
                meta[row["unit_id"]] = {**row, "clusters": core}
    out, seen = [], set()
    with units.open(encoding="utf-8") as handle:
        for line in handle:
            row = json.loads(line)
            if row["unit_id"] not in meta or not row.get("text_raw", "").strip():
                continue
            key = _group(row["text_raw"])
            if key in seen:
                continue
            seen.add(key)
            m = meta[row["unit_id"]]
            out.append(
                {
                    "unit_id": row["unit_id"],
                    "source_entity_id": m["source_entity_id"],
                    "text": row["text_raw"],
                    "level": _level(m["structure"]["path"]),
                    "clusters": m["clusters"],
                    "citation": {
                        "document_number": m["document"].get("number") or "",
                        "title": m["document"].get("title") or "",
                        "locator": m["structure"]["path_text"],
                        "version_id": m["source_entity_id"],
                    },
                }
            )
    if not out:
        raise CandidateError("không có unit eligible nào thuộc cụm lõi")
    return sorted(out, key=lambda u: u["unit_id"])


def _granularity(unit: dict, tokens: int) -> str | None:
    if unit["level"] == "ARTICLE" and MULTI_WINDOW_MIN_TOKENS <= tokens <= MULTI_WINDOW_MAX_TOKENS:
        return "ARTICLE_MULTI_WINDOW"
    if unit["level"] == "CLAUSE" and tokens < SINGLE_WINDOW_MAX_TOKENS:
        return "CLAUSE"
    return None


def _kind(unit: dict, base: list[str]) -> str:
    if any(omit_exception(segment) for segment in base):
        return "EXCEPTION"
    return "CUE" if _CUE.search(unit["text"]) else "PLAIN"


def select_units(
    units: list[dict],
    count_tokens: Callable[[str], int],
    *,
    quotas: dict[str, int],
    rng: random.Random,
) -> list[dict]:
    """Chọn unit theo nhóm độ hạt và loại (hạn mức `quotas`), chia vòng theo cụm đầu tiên của unit."""
    if set(quotas) != set(KINDS) or any(n < 0 for n in quotas.values()):
        raise CandidateError(f"quotas phải có đủ {KINDS} và không âm")
    pools = defaultdict(list)
    for unit in units:
        base = segments(unit["text"])
        if not base:
            continue
        tokens = count_tokens(unit["text"])
        granularity = _granularity(unit, tokens)
        if granularity is None:
            continue
        kind = _kind(unit, base)
        pools[(granularity, kind, unit["clusters"][0])].append(
            {
                **unit,
                "premise_tokens": tokens,
                "granularity": granularity,
                "kind": kind,
                "cue": bool(_CUE.search(unit["text"])),
            }
        )
    for key in sorted(pools):
        rng.shuffle(pools[key])
    picked = []
    for granularity in GRANULARITIES:
        for kind in KINDS:
            want = quotas[kind]
            queues = [pools[(granularity, kind, c)] for c in CORE_CLUSTERS]
            taken = 0
            while taken < want and any(queues):
                for queue in queues:
                    if queue and taken < want:
                        picked.append(queue.pop())
                        taken += 1
    return picked


def _uid(unit_id: str, candidate_type: str, hypothesis: str) -> str:
    digest = hashlib.sha256(f"{unit_id}\x00{candidate_type}\x00{hypothesis}".encode()).hexdigest()
    return f"a3-{digest[:16]}"


def build_candidates(picked: list[dict], all_units: list[dict], rng: random.Random) -> list[dict]:
    """Mỗi unit tối đa một ứng viên mỗi loại; loại không áp được cho unit thì bỏ qua."""
    distractors = defaultdict(list)
    for unit in all_units:
        if unit["level"] == "CLAUSE":
            for cluster in unit["clusters"]:
                distractors[cluster].append(unit)
    rows = []
    for unit in picked:
        base = segments(unit["text"])
        common = {
            "premise": unit["text"],
            "claim_type": "RULE",
            "citation": unit["citation"],
            "unit_id": unit["unit_id"],
            "clusters": unit["clusters"],
            "granularity": unit["granularity"],
            "premise_tokens": unit["premise_tokens"],
            "cue_condition_exception": unit["cue"],
            "unit_kind": unit["kind"],
            "label": None,
            "legal_risk": None,
        }
        made = []
        seed_segment = rng.choice(base)
        made.append(("PARAPHRASE_SAME", "", seed_segment, {"manual": True}))
        for candidate_type, transform in _TRANSFORMS.items():
            options = [(s, transform(s)) for s in base]
            options = [(s, out) for s, out in options if out is not None]
            if options:
                segment, (hypothesis, detail) = rng.choice(options)
                made.append((candidate_type, hypothesis, segment, detail))
        others = [
            u
            for u in distractors[unit["clusters"][0]]
            if u["citation"]["document_number"] != unit["citation"]["document_number"]
        ]
        for other in rng.sample(others, min(5, len(others))):
            sentences = segments(other["text"])
            if sentences:
                hypothesis = rng.choice(sentences)
                made.append(
                    (
                        "NOT_MENTIONED",
                        hypothesis,
                        hypothesis,
                        {"from_unit_id": other["unit_id"], "from_citation": other["citation"]},
                    )
                )
                break
        for candidate_type, hypothesis, segment, detail in made:
            rows.append(
                {
                    "uid": _uid(unit["unit_id"], candidate_type, hypothesis or segment),
                    "candidate_type": candidate_type,
                    "hypothesis": hypothesis,
                    "source_segment": segment,
                    "transform": detail,
                    "needs_manual_hypothesis": candidate_type == "PARAPHRASE_SAME",
                    **common,
                }
            )
    return rows


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _write_sheet(path: Path, rows: list[dict]) -> None:
    """Bảng gán nhãn cho một người: không có cột loại ứng viên để người gán không bị gợi nhãn."""
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(
            [
                "uid",
                "locator",
                "premise",
                "hypothesis",
                "source_segment",
                "label",
                "legal_risk",
                "note",
            ]
        )
        for row in rows:
            writer.writerow(
                [
                    row["uid"],
                    f"{row['citation']['document_number']} {row['citation']['locator']}",
                    row["premise"],
                    row["hypothesis"],
                    row["source_segment"] if row["needs_manual_hypothesis"] else "",
                    "",
                    "",
                    "",
                ]
            )


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Dựng ứng viên tập đo NLI pháp lý A3 từ corpus v49"
    )
    parser.add_argument(
        "--metadata", type=Path, required=True, help="c1_index/metadata/metadata.jsonl"
    )
    parser.add_argument("--units", type=Path, required=True, help="logical_retrieval_units.jsonl")
    parser.add_argument("--catalog", type=Path, required=True, help="catalog/expanded.json")
    parser.add_argument("--output", type=Path, required=True, help="JSONL ứng viên")
    parser.add_argument("--sheet", type=Path, help="CSV cho người gán (không có cột loại ứng viên)")
    parser.add_argument("--quota-exception", type=int, default=10, help="unit EXCEPTION mỗi độ hạt")
    parser.add_argument("--quota-cue", type=int, default=5, help="unit CUE mỗi độ hạt")
    parser.add_argument("--quota-plain", type=int, default=15, help="unit PLAIN mỗi độ hạt")
    parser.add_argument("--seed", type=int, default=20261115)
    args = parser.parse_args()
    quotas = {"EXCEPTION": args.quota_exception, "CUE": args.quota_cue, "PLAIN": args.quota_plain}
    if any(n < 0 for n in quotas.values()) or not sum(quotas.values()):
        parser.error("hạn mức phải không âm và có ít nhất một unit")
    for path in (args.output, args.sheet):
        if path is not None and path.exists():
            parser.error(f"không ghi đè {path}")
    from transformers import AutoTokenizer

    from labor_law_rag.generation.verifier import _NLI_MODEL, _NLI_REVISION

    tokenizer = AutoTokenizer.from_pretrained(_NLI_MODEL, revision=_NLI_REVISION)

    def count_tokens(text: str) -> int:
        return len(
            tokenizer.encode(text, add_special_tokens=False, truncation=False, verbose=False)
        )

    units = load_units(args.metadata, args.units, args.catalog)
    rng = random.Random(args.seed)
    picked = select_units(units, count_tokens, quotas=quotas, rng=rng)
    rows = build_candidates(picked, units, rng)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("w", encoding="utf-8") as handle:
        for row in rows:
            handle.write(json.dumps(row, ensure_ascii=False) + "\n")
    if args.sheet is not None:
        shuffled = list(rows)
        random.Random(args.seed + 1).shuffle(shuffled)
        _write_sheet(args.sheet, shuffled)
    counts = defaultdict(int)
    for row in rows:
        counts[f"{row['granularity']}/{row['candidate_type']}"] += 1
    manifest = {
        "generator_version": GENERATOR_VERSION,
        "seed": args.seed,
        "quotas_per_granularity": quotas,
        "multi_window_tokens": [MULTI_WINDOW_MIN_TOKENS, MULTI_WINDOW_MAX_TOKENS],
        "single_window_max_tokens_exclusive": SINGLE_WINDOW_MAX_TOKENS,
        "tokenizer": {"name": _NLI_MODEL, "revision": _NLI_REVISION},
        "inputs": {
            name: {"path": str(path), "sha256": _sha256(path)}
            for name, path in (
                ("metadata", args.metadata),
                ("units", args.units),
                ("catalog", args.catalog),
            )
        },
        "eligible_core_units_after_dedup": len(units),
        "units_picked": len(picked),
        "units_picked_by_granularity_kind": {
            f"{g}/{k}": sum(u["granularity"] == g and u["kind"] == k for u in picked)
            for g in GRANULARITIES
            for k in KINDS
        },
        "candidates": len(rows),
        "candidates_by_granularity_type": dict(sorted(counts.items())),
        "output_sha256": _sha256(args.output),
        "sheet_sha256": _sha256(args.sheet) if args.sheet is not None else None,
    }
    manifest_path = args.output.with_suffix(".manifest.json")
    manifest_path.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(json.dumps({k: manifest[k] for k in ("units_picked", "candidates")}, ensure_ascii=False))


if __name__ == "__main__":
    main()
