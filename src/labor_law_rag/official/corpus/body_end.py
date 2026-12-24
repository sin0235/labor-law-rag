"""Cắt phần nằm sau thân văn bản (nơi nhận, chữ ký, phụ lục, biểu mẫu) khỏi Điều cuối (23/11/2026).

Parser cũ không nhận ra chỗ hết thân văn bản nên mọi đoạn sau Điều cuối (danh sách nơi nhận, phụ lục, biểu mẫu) bị dồn vào
Điều đó: ví dụ Điều 8 Thông tư 12/2022/TT-BNV có 1.320 unit, đo trên r7 có 2.109 provision dính phần này. Dấu hiệu:

- `Nơi nhận:` đứng riêng hoặc theo sau là danh sách gạch đầu dòng: luôn là hết thân văn bản (không bắt "Nơi nhận hồ sơ:");
- dòng tiêu đề phụ lục hoặc biểu mẫu (`PHỤ LỤC I`, `Mẫu số 01`, `Biểu số 02/BC`): chỉ cắt khi provision là cuối dãy Điều
  (provision kế tiếp không phải Điều thường nối tiếp), vì giữa thân văn bản có thể nhắc phụ lục.

Các Điều đứng sau (nhãn `~2`, ví dụ Quy chế ban hành kèm theo Quyết định) được giữ, vì đó có thể là nội dung quy phạm.
Phần bị cắt giữ ở dòng `kind=appendix` (nguồn không mất), `units.build` không đưa vào corpus truy hồi. Archive crawl gốc
không còn trên máy nên `trim_provisions` sửa thẳng `provisions.jsonl`; `provisions.build` gọi cùng `trim_doc_rows`.
"""

from __future__ import annotations

import argparse
import collections
import json
import re
from pathlib import Path

# "Nơi nhận:" kèm chỗ trống hay ghi chú biểu mẫu ("Nơi nhận: ………", "Nơi nhận: (Chức danh, ký...)") cũng là hết thân văn bản (23/11/2026,
# rà r8: 51 unit còn sót); "Nơi nhận hồ sơ: Sở Nội vụ" (chữ cái sau dấu hai chấm) vẫn là câu trong thân văn bản
RECIPIENTS = re.compile(r"^Nơi nhận\s*:?\s*(?:[-–].*)?$|^Nơi nhận\s*:\s*[^\sA-Za-zÀ-ỹ].*$")
# chỉ áp ở provision cuối dãy Điều: tiêu đề phụ lục/biểu mẫu/danh mục, khối chữ ký, quốc hiệu của văn bản kèm theo
ANNEX = re.compile(
    r"^(?:PHỤ LỤC|PHỤ BIỂU|MẪU SỐ|BIỂU SỐ)\b.{0,200}$"
    r"|^(?:Phụ lục|Phụ biểu|Mẫu số|Biểu số)\s+(?:số\s+)?[IVXLCDM\d]+[\w/.\-]*\s*(?:[:.\-–(].{0,200})?$"
    r"|^(?:DANH MỤC|CHƯƠNG TRÌNH|BIỂU MẪU)(?:\s+[A-ZÀ-Ỹ,\-–]+)*\s*$"
    r"|^(?:KT|TM|TL|TUQ|Q)\.\s*[A-ZÀ-Ỹ]{2,}"
    r"|^(?:KT|TM|TL|TUQ)\.\s*\S.{0,60}$"  # "TM. Chính phủ", "KT. B Ộ TR ƯỞ NG" (chữ vỡ cách)
    r"|^\(?Đã ký\)?"
    r"|^.{0,80}\(\s*[Đđ]ã ký\s*\).{0,60}$"  # "CHỦ TỊCH QUỐC HỘI (Đã ký) Nguyễn Thị Kim Ngân"
    r"|^(?:BỘ TRƯỞNG|THỨ TRƯỞNG|THỦ TƯỚNG|PHÓ THỦ TƯỚNG|CHỦ TỊCH|CHỦ NHIỆM|TỔNG GIÁM ĐỐC|CHÁNH ÁN|VIỆN TRƯỞNG)"
    r"(?:\s+[A-ZÀ-Ỹ]+){0,6}(?:\s+[A-ZÀ-Ỹ][a-zà-ỹ]+){0,5}\s*$"  # chức danh, có thể kèm họ tên
    r"|^CỘNG H[OÒ]À XÃ HỘI CHỦ NGHĨA VIỆT NAM"
    r"|^\(\s*(?:[Bb]an hành\s+)?[Kk]èm theo"
)


def is_recipients(line: str) -> bool:
    return bool(RECIPIENTS.match(line.strip()))


def is_annex(line: str) -> bool:
    return bool(ANNEX.match(line.strip()))


def _cut_lines(lines: list[str], last_in_run: bool, start: int = 0) -> int | None:
    """Chỉ số dòng đầu tiên (từ `start`) thuộc phần sau thân văn bản, None nếu không có."""
    for i in range(start, len(lines)):
        if is_recipients(lines[i]) or (last_in_run and is_annex(lines[i])):
            return i
    return None


def _half_line(lines: list[str]) -> int:
    """Dòng chứa điểm giữa văn bản (theo ký tự): văn bản `whole` mở đầu bằng quốc hiệu, tên cơ quan nên chỉ cắt ở nửa sau."""
    total, seen = sum(len(x) + 1 for x in lines), 0
    for i, line in enumerate(lines):
        seen += len(line) + 1
        if seen * 2 >= total:
            return i + 1
    return len(lines)


def trim_row(row: dict, last_in_run: bool) -> tuple[dict, int]:
    """Bản provision đã cắt và số ký tự bị bỏ. Giữ đúng cách dựng `text` của `structure.article_text`."""
    text = row["text"]
    if not row.get("clauses"):
        lines = text.split("\n")
        start = _half_line(lines[1:]) if row["kind"] == "whole" else 0
        cut = _cut_lines(lines[1:], last_in_run, start)  # dòng đầu là tiêu đề Điều/mục
        if cut is None:
            return row, 0
        new = "\n".join(lines[: cut + 1]).rstrip()
        return {**row, "text": new}, len(text) - len(new)
    clause_lines = []
    for clause in row["clauses"]:
        clause_lines.append(f"{clause['label']}. {clause['text']}")
        clause_lines += [f"{p['label']}) {p['text']}" for p in clause["points"]]
    body = "\n".join(clause_lines)
    head = text[: len(text) - len(body)].rstrip("\n") if body and text.endswith(body) else None
    if head is None:
        raise ValueError(f"text không khớp clauses: {row['provision_id']}")
    head_lines = head.split("\n")
    cut = _cut_lines(head_lines[1:], last_in_run)
    if cut is not None:  # dấu hiệu nằm ở phần dẫn trước khoản 1: bỏ mọi khoản
        new_text = "\n".join(head_lines[: cut + 1]).rstrip()
        return {**row, "text": new_text, "clauses": []}, len(text) - len(new_text)
    clauses = []
    for clause in row["clauses"]:
        lines = clause["text"].split("\n")
        cut = _cut_lines(lines[1:], last_in_run)
        if cut is not None:
            clauses.append({**clause, "text": "\n".join(lines[: cut + 1]).rstrip(), "points": []})
            break
        points, stop = [], False
        for point in clause["points"]:
            plines = point["text"].split("\n")
            pcut = _cut_lines(plines[1:], last_in_run)
            if pcut is not None:
                points.append({**point, "text": "\n".join(plines[: pcut + 1]).rstrip()})
                stop = True
                break
            points.append(point)
        clauses.append({**clause, "points": points})
        if stop:
            break
    if clauses == row["clauses"]:
        return row, 0
    rendered = []
    for clause in clauses:
        rendered.append(f"{clause['label']}. {clause['text']}")
        rendered += [f"{p['label']}) {p['text']}" for p in clause["points"]]
    new_text = "\n".join([head, *rendered])
    return {**row, "text": new_text, "clauses": clauses}, len(text) - len(new_text)


def _continues(row: dict, nxt: dict | None) -> bool:
    """Provision kế tiếp là Điều thường nối tiếp trong cùng văn bản (không phải nhãn lặp `~n`)."""
    return (
        nxt is not None
        and nxt["doc_id"] == row["doc_id"]
        and nxt["kind"] == row["kind"]
        and "~" not in nxt["label"]
        and "~" not in row["label"]
    )


def trim_doc_rows(rows: list[dict]) -> tuple[list[dict], collections.Counter]:
    """Cắt từng provision của MỘT văn bản (đúng thứ tự xuất hiện); phần bị cắt thành dòng `appendix` đứng ngay sau, để
    giữ nguồn mà `units.build` không đưa vào corpus truy hồi."""
    out, stats = [], collections.Counter()
    for i, row in enumerate(rows):
        nxt = rows[i + 1] if i + 1 < len(rows) else None
        new, removed = trim_row(row, last_in_run=not _continues(row, nxt))
        out.append(new)
        if removed:
            stats["provisions_trimmed"] += 1
            stats["chars_removed"] += removed
            stats[f"trimmed_{row['kind']}"] += 1
            label = f"{row['kind']}-{row['label']}"
            out.append(
                {
                    "kind": "appendix",
                    "provision_id": f"{row['doc_id']}:appendix:{label}",
                    "article_key": f"{row['doc_number']}::appendix:{label}",
                    "doc_id": row["doc_id"],
                    "doc_number": row["doc_number"],
                    "label": label,
                    "heading": "",
                    "chapter": None,
                    "section": None,
                    "text": row["text"][len(new["text"]) :].strip("\n"),
                    "clauses": [],
                    "trimmed_from": row["provision_id"],
                }
            )
    return out, stats


def retrim_doc_rows(rows: list[dict]) -> tuple[list[dict], collections.Counter]:
    """Lượt cắt bổ sung trên provision ĐÃ qua `trim_doc_rows` (r8 -> r9, 23/11/2026, luật mới của RECIPIENTS/ANNEX).

    Bỏ qua dòng `appendix` khi xét Điều kế tiếp (nếu không mọi Điều đã cắt đều thành "cuối dãy" và bị cắt oan). Phần cắt
    thêm được nối vào ĐẦU dòng appendix của chính Điều đó (hoặc tạo dòng mới), nên văn bản gốc vẫn khôi phục được."""
    body = [r for r in rows if r["kind"] != "appendix"]
    appendix = {r["trimmed_from"]: r for r in rows if r["kind"] == "appendix"}
    out, stats = [], collections.Counter()
    for i, row in enumerate(body):
        nxt = body[i + 1] if i + 1 < len(body) else None
        new, removed = trim_row(row, last_in_run=not _continues(row, nxt))
        out.append(new)
        old = appendix.pop(row["provision_id"], None)
        if removed:
            stats["retrimmed"] += 1
            stats["chars_removed"] += removed
            stats[f"retrimmed_{row['kind']}"] += 1
            extra = row["text"][len(new["text"]) :].strip("\n")
            if old is not None:
                old = {**old, "text": f"{extra}\n{old['text']}"}
            else:
                label = f"{row['kind']}-{row['label']}"
                old = {
                    "kind": "appendix",
                    "provision_id": f"{row['doc_id']}:appendix:{label}",
                    "article_key": f"{row['doc_number']}::appendix:{label}",
                    "doc_id": row["doc_id"],
                    "doc_number": row["doc_number"],
                    "label": label,
                    "heading": "",
                    "chapter": None,
                    "section": None,
                    "text": extra,
                    "clauses": [],
                    "trimmed_from": row["provision_id"],
                }
        if old is not None:
            out.append(old)
    if appendix:
        raise ValueError(f"dòng appendix không có provision gốc: {sorted(appendix)[:3]}")
    return out, stats


def retrim_provisions(src: Path, out: Path) -> dict:
    """Áp `retrim_doc_rows` cho `provisions.jsonl` đã cắt một lần (cùng cách đọc theo văn bản như `trim_provisions`)."""
    stats = collections.Counter()
    seen: set[str] = set()

    def flush(group: list[dict], sink) -> None:
        if not group:
            return
        if group[0]["doc_id"] in seen:
            raise ValueError(f"dòng của văn bản {group[0]['doc_id']} không liền nhau")
        seen.add(group[0]["doc_id"])
        rows, part = retrim_doc_rows(group)
        stats.update(part)
        stats["rows_in"] += len(group)
        for row in rows:
            sink.write(json.dumps(row, ensure_ascii=False) + "\n")

    with src.open(encoding="utf-8") as handle, out.open("w", encoding="utf-8") as sink:
        group: list[dict] = []
        for line in handle:
            if not line.strip():
                continue
            row = json.loads(line)
            if group and row["doc_id"] != group[0]["doc_id"]:
                flush(group, sink)
                group = []
            group.append(row)
        flush(group, sink)
    summary = dict(stats)
    out.with_suffix(".retrim_summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return summary


def trim_provisions(src: Path, out: Path) -> dict:
    """Áp `trim_doc_rows` cho `provisions.jsonl` đã có (các dòng của một văn bản nằm liền nhau, đúng thứ tự)."""
    stats = collections.Counter()
    seen_docs: set[str] = set()

    def flush(group: list[dict], sink) -> None:
        if not group:
            return
        if group[0]["doc_id"] in seen_docs:
            raise ValueError(f"dòng của văn bản {group[0]['doc_id']} không liền nhau")
        seen_docs.add(group[0]["doc_id"])
        rows, part = trim_doc_rows(group)
        stats.update(part)
        stats["provisions"] += len(group)
        for row in rows:
            sink.write(json.dumps(row, ensure_ascii=False) + "\n")

    with src.open(encoding="utf-8") as handle, out.open("w", encoding="utf-8") as sink:
        group: list[dict] = []
        for line in handle:
            if not line.strip():
                continue
            row = json.loads(line)
            if group and row["doc_id"] != group[0]["doc_id"]:
                flush(group, sink)
                group = []
            group.append(row)
        flush(group, sink)
    summary = dict(stats)
    out.with_suffix(".trim_summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return summary


def main() -> None:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--src", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument(
        "--retrim", action="store_true", help="lượt cắt bổ sung trên provisions đã cắt một lần"
    )
    args = parser.parse_args()
    if args.src.resolve() == args.out.resolve():
        raise SystemExit("--out phải khác --src (không ghi đè nguồn)")
    run = retrim_provisions if args.retrim else trim_provisions
    print(json.dumps(run(args.src, args.out), ensure_ascii=False))


if __name__ == "__main__":
    main()
