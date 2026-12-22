"""Vá chồng ngày hết hiệu lực theo điều khoản bãi bỏ có trong corpus lên logical units C1 v49, không chạy lại stage3.

Căn cứ là câu chữ của điều khoản bãi bỏ (unit nguồn trong chính corpus, có provenance và checksum), theo danh sách luật
vá ở `configs/temporal/repeal_clause_closure_2026-11-12.json` do Trần Phúc Toàn quyết định ngày 12/11/2026. Trường
trạng thái của bản ghi VBPL (tải 2026-09-04) có thể ghi khác ("Còn hiệu lực", "Hết hiệu lực một phần", hoặc ngày hết
hiệu lực của cả văn bản muộn hơn); giá trị đó được đọc từ bản raw và ghi vào `closure_evidence.vbpl_record` của từng
unit để mâu thuẫn nguồn không bị che.

Chỉ đổi unit PROVISION_VERSION của văn bản đích nằm trong phạm vi luật vá:
- end UNKNOWN (`PARTIAL_START_VERIFIED_END_UNKNOWN`, `VERIFIED_START_END_UNKNOWN`), start KNOWN trước mốc, không có
  blocking transition: đặt `valid_to` = mốc, end KNOWN, `VERIFIED_BOUNDED`, đủ điều kiện truy vấn theo thời gian.
- đã bounded với `valid_to` muộn hơn mốc: rút `valid_to` về mốc. Cờ đủ điều kiện của nhóm này giữ nguyên, nên unit đang bị chặn
  vì lý do khác vẫn bị chặn.
Unit đã kết thúc trước hoặc đúng mốc, unit CONFLICT, unit bắt đầu từ mốc trở đi và unit có blocking transition giữ
nguyên. Header `retrieval_text`/`context_header` có `[VALID_TO]`/`[END_BOUND_STATE]` nên được sửa và `content_hash`
tính lại. Mọi dòng khác giữ nguyên từng byte. Index, metadata và graph phải dựng lại từ output; script này không làm.
"""

import argparse
import hashlib
import json
import re
import shutil
from collections import Counter
from datetime import UTC, date, datetime
from pathlib import Path

_DOCUMENT = re.compile(r"\[DOCUMENT\] (.+?) — ")
_STRUCTURE = re.compile(r"^\[STRUCTURE\] (.+)$", re.MULTILINE)
_UNKNOWN_END = {"PARTIAL_START_VERIFIED_END_UNKNOWN", "VERIFIED_START_END_UNKNOWN"}
_BOUNDED = {"VERIFIED_BOUNDED", "VERIFIED_BOUNDED_OFFICIAL_DOCUMENT_EXPIRY"}
SOURCE = "REPEAL_CLAUSE_SOURCE_UNIT_IN_CORPUS"


def sha_bytes(data):
    return hashlib.sha256(data).hexdigest()


def sha_file(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def document_of(unit):
    match = _DOCUMENT.match(unit.get("retrieval_text") or "")
    return match.group(1) if match else None


def structure_of(unit):
    match = _STRUCTURE.search(unit.get("context_header") or unit.get("retrieval_text") or "")
    return match.group(1).split(" > ") if match else []


def _ends_with(path, suffix):
    return len(path) >= len(suffix) and path[-len(suffix) :] == suffix


def in_scope(unit, rule):
    """Unit thuộc văn bản đích và phạm vi cấu trúc của luật vá."""
    if unit.get("unit_type") != "PROVISION_VERSION" or document_of(unit) != rule["target_document"]:
        return False
    if rule["scope"] == "WHOLE_DOCUMENT":
        return True
    if rule["scope"] != "STRUCTURE":
        raise ValueError(f"scope không hỗ trợ: {rule['scope']}")
    path = set(structure_of(unit))
    return any(set(tokens) <= path for tokens in rule["target_structure_any"])


def rule_for(unit, rules):
    """Luật vá áp cho unit: trong các luật cùng văn bản đích có unit thuộc phạm vi, lấy luật có mốc sớm nhất."""
    matched = [rule for rule in rules if in_scope(unit, rule)]
    return min(matched, key=lambda r: (r["cutoff"], r["rule_id"])) if matched else None


def resolve_sources(units, rules):
    """rule_id -> bằng chứng nguồn; dừng nếu điều khoản bãi bỏ không còn đúng như luật vá mô tả."""
    wanted = {}
    for rule in rules:
        date.fromisoformat(rule["cutoff"])
        for key in ("source_structure_suffix", "source_parent_structure_suffix"):
            if key in rule:
                wanted.setdefault((rule["source_document"], tuple(rule[key])), [])
    for unit in units:
        if unit.get("unit_type") != "PROVISION_VERSION":
            continue
        number, path = document_of(unit), structure_of(unit)
        for (doc, suffix), found in wanted.items():
            if number == doc and _ends_with(path, list(suffix)):
                found.append(unit)
    evidence = {}
    for rule in rules:

        def one(key, phrases, rule=rule):
            found = wanted[(rule["source_document"], tuple(rule[key]))]
            texts = {u["text_raw"] for u in found}
            if not found or len(texts) != 1:
                raise ValueError(f"{rule['rule_id']}: cần đúng một nội dung nguồn cho {rule[key]}")
            if any(phrase not in found[0]["text_raw"] for phrase in phrases):
                raise ValueError(f"{rule['rule_id']}: câu chữ nguồn không khớp luật vá")
            return found

        found = one("source_structure_suffix", rule["source_text_must_contain"])
        if "source_parent_structure_suffix" in rule:
            one("source_parent_structure_suffix", rule["parent_text_must_contain"])
        starts = {u["temporal"]["legal_interval"].get("valid_from") for u in found}
        if starts != {rule["cutoff"]}:
            raise ValueError(
                f"{rule['rule_id']}: mốc {rule['cutoff']} khác ngày hiệu lực nguồn {starts}"
            )
        unit = min(found, key=lambda u: u["unit_id"])
        provenance = unit.get("provenance") or {}
        evidence[rule["rule_id"]] = {
            "source_unit_id": unit["unit_id"],
            "source_document": rule["source_document"],
            "source_structure": structure_of(unit),
            "source_text_sha256": sha_bytes(unit["text_raw"].encode("utf-8")),
            "source_artifact_id": provenance.get("artifact_id"),
            "source_artifact_sha256": provenance.get("artifact_sha256"),
            "source_official_url": provenance.get("official_source_url"),
            "source_locator": provenance.get("source_locator"),
        }
    return evidence


def vbpl_record(unit, root, cache):
    """Trạng thái của bản ghi VBPL gốc của unit đích, để ghi mâu thuẫn nguồn; thiếu raw thì dừng."""
    provenance = unit.get("provenance") or {}
    path = provenance.get("storage_path")
    if not path:
        raise ValueError(f"unit đích thiếu storage_path: {unit['unit_id']}")
    if path not in cache:
        raw = Path(root) / path
        if sha_file(raw) != provenance.get("artifact_sha256"):
            raise ValueError(f"raw VBPL lệch checksum: {path}")
        if not raw.read_bytes().lstrip().startswith(b"{"):
            # Unit dựng từ nguồn khác (ví dụ PDF Công báo) không có trường trạng thái VBPL để đối chiếu.
            cache[path] = {
                "storage_path": path,
                "artifact_sha256": provenance["artifact_sha256"],
                "vbpl_status_available": False,
            }
            return cache[path]
        data = json.loads(raw.read_text(encoding="utf-8"))["data"]
        status = data.get("effStatus")
        cache[path] = {
            "storage_path": path,
            "artifact_sha256": provenance["artifact_sha256"],
            "doc_num": data.get("docNum"),
            "eff_status": status.get("name") if isinstance(status, dict) else status,
            "eff_to": data.get("effTo"),
        }
    return cache[path]


def _set_line(text, label, value):
    pattern = re.compile(rf"^\[{label}\] .+$", re.MULTILINE)
    if len(pattern.findall(text)) != 1:
        raise ValueError(f"header không có đúng một dòng [{label}]")
    return pattern.sub(f"[{label}] {value}", text)


def patch_unit(unit, rule, evidence, record, basis, rules_sha256):
    """Trả (unit đã vá, loại thay đổi) hoặc (None, lý do giữ nguyên)."""
    temporal = unit["temporal"]
    interval = temporal["legal_interval"]
    cutoff, start = rule["cutoff"], interval.get("valid_from")
    status, end_state, end = (
        interval.get("verification_status"),
        interval.get("end_bound_state"),
        interval.get("valid_to"),
    )
    if interval.get("start_bound_state") != "KNOWN" or not isinstance(start, str):
        return None, "START_NOT_KNOWN"
    if start >= cutoff:
        return None, "STARTS_AT_OR_AFTER_CUTOFF"
    if temporal.get("blocking_transition_candidate_ids"):
        return None, "BLOCKING_TRANSITION"
    if end_state == "UNKNOWN" and end is None and status in _UNKNOWN_END:
        change = "UNKNOWN_END_CLOSED"
    elif end_state == "KNOWN" and isinstance(end, str) and status in _BOUNDED:
        if end <= cutoff:
            return None, "ALREADY_ENDS_BY_CUTOFF"
        change = "BOUNDED_END_SHORTENED"
    else:
        return None, f"STATUS_NOT_PATCHABLE:{status}"
    patched = json.loads(json.dumps(unit))
    for field in ("retrieval_text", "context_header"):
        if field in patched:
            patched[field] = _set_line(
                _set_line(patched[field], "VALID_TO", cutoff), "END_BOUND_STATE", "KNOWN"
            )
    patched["content_hash"] = sha_bytes(patched["retrieval_text"].encode("utf-8"))
    patched["temporal"]["legal_interval"] |= {
        "valid_to": cutoff,
        "end_bound_state": "KNOWN",
        "verification_status": "VERIFIED_BOUNDED",
    }
    certificate = "repeal-clause:" + sha_bytes(
        "|".join((basis, rule["rule_id"], evidence["source_text_sha256"], rules_sha256)).encode()
    )
    patched["temporal"] |= {
        "end_bound_source": SOURCE,
        "end_bound_artifact_id": evidence["source_artifact_id"],
        "end_bound_artifact_locator": evidence["source_locator"],
        "closure_basis": basis,
        "closure_certificate_id": certificate,
        "closure_evidence": {
            "rule_id": rule["rule_id"],
            "rules_sha256": rules_sha256,
            "change": change,
            "previous_interval": {
                "valid_to": end,
                "end_bound_state": end_state,
                "verification_status": status,
            },
            "repeal_clause": evidence,
            "vbpl_record": record,
            "source_conflict": (
                record["eff_to"] is None or record["eff_to"][:10] != cutoff
                if record.get("vbpl_status_available", True)
                else None
            ),
        },
    }
    # Chỉ unit bị chặn vì end UNKNOWN mới được mở; unit đã bounded giữ nguyên cờ (kể cả cờ chặn chưa rõ lý do).
    if change == "UNKNOWN_END_CLOSED":
        patched["temporal"]["normative_temporal_query_eligible"] = True
        patched["normative_retrieval_eligible"] = True
    return patched, change


def apply(units_path, rules_path, output_dir, catalog_path, raw_root):
    units_path, rules_path, output_dir = Path(units_path), Path(rules_path), Path(output_dir)
    run = json.loads((units_path.parent / "run.json").read_text(encoding="utf-8"))
    units_sha = sha_file(units_path)
    if run["output_sha256"]["logical_retrieval_units.jsonl"] != units_sha:
        raise ValueError("units đầu vào không khớp run.json")
    spec = json.loads(rules_path.read_text(encoding="utf-8"))
    rules, basis, rules_sha = spec["rules"], spec["basis"], sha_file(rules_path)
    if len({r["rule_id"] for r in rules}) != len(rules):
        raise ValueError("rule_id bị lặp trong luật vá")
    if output_dir.exists():
        raise FileExistsError(output_dir)
    with units_path.open(encoding="utf-8") as source:
        evidence = resolve_sources((json.loads(line) for line in source), rules)
    by_target = {}
    for rule in rules:
        by_target.setdefault(rule["target_document"], []).append(rule)

    (output_dir / "logical_units").mkdir(parents=True)
    (output_dir / "catalog").mkdir()
    shutil.copyfile(catalog_path, output_dir / "catalog/expanded.json")
    out_path = output_dir / "logical_units/logical_retrieval_units.jsonl"
    patched_ids, cache = [], {}
    counts = {r["rule_id"]: Counter() for r in rules}
    with (
        units_path.open(encoding="utf-8") as source,
        out_path.open("w", encoding="utf-8") as target,
    ):
        for line in source:
            unit = json.loads(line)
            rule = rule_for(unit, by_target.get(document_of(unit), []))
            if rule is None:
                target.write(line)
                continue
            patched, outcome = patch_unit(
                unit,
                rule,
                evidence[rule["rule_id"]],
                vbpl_record(unit, raw_root, cache),
                basis,
                rules_sha,
            )
            counts[rule["rule_id"]][outcome] += 1
            if patched is None:
                target.write(line)
            else:
                patched_ids.append(patched["unit_id"])
                target.write(json.dumps(patched, ensure_ascii=False, sort_keys=False) + "\n")
    for rule in rules:
        if not any(
            k in ("UNKNOWN_END_CLOSED", "BOUNDED_END_SHORTENED") for k in counts[rule["rule_id"]]
        ):
            raise ValueError(f"{rule['rule_id']}: không unit nào được vá")
    out_run = json.loads(json.dumps(run))
    out_run["output_sha256"]["logical_retrieval_units.jsonl"] = sha_file(out_path)
    out_run["repeal_clause_closure"] = {
        "basis": basis,
        "decided_by": spec["decided_by"],
        "decided_at": spec["decided_at"],
        "input_units_sha256": units_sha,
        "input_run_sha256": sha_file(units_path.parent / "run.json"),
        "rules_sha256": rules_sha,
        "script_sha256": sha_file(__file__),
        "patched_units": len(patched_ids),
        "patched_unit_ids_sha256": sha_bytes("\n".join(sorted(patched_ids)).encode()),
        "by_rule": {rule_id: dict(counter) for rule_id, counter in counts.items()},
        "vbpl_records": sorted(cache.values(), key=lambda r: r["storage_path"]),
        "limits": spec["limits"],
        "applied_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "responsible_person": "Trần Phúc Toàn",
    }
    (output_dir / "logical_units/run.json").write_text(
        json.dumps(out_run, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return out_run["repeal_clause_closure"]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--units", required=True)
    parser.add_argument("--rules", required=True)
    parser.add_argument("--catalog", required=True)
    parser.add_argument(
        "--raw-root", required=True, help="thư mục gốc chứa data/raw/... theo storage_path"
    )
    parser.add_argument("--output-dir", required=True)
    args = parser.parse_args()
    result = apply(args.units, args.rules, args.output_dir, args.catalog, args.raw_root)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
