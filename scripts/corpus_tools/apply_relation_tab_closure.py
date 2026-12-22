"""Vá chồng chứng nhận đóng (phương án B) lên logical units C1 v49, không chạy lại stage3.

Văn bản "Còn hiệu lực" mà tab Lược đồ VBPL không có quan hệ đến nào (hết hiệu lực một phần/toàn bộ, đính
chính, đình chỉ, tạm ngưng) thì các provision version lấy trực tiếp từ bản ghi VBPL của chính văn bản đó
được coi là OPEN_ENDED_VERIFIED tại snapshot. Đọc ngày 2026-11-02, muộn hơn snapshot: quan hệ phát sinh
sau snapshot chỉ làm văn bản bị loại thêm, không làm đủ điều kiện thêm.
Chỉ đổi unit PROVISION_VERSION đang PARTIAL_START_VERIFIED_END_UNKNOWN; header retrieval_text có
[VALID_TO]/[END_BOUND_STATE] nên được sửa theo đúng cách unit OPEN_ENDED_VERIFIED hiện có và content_hash
được tính lại. Mọi dòng khác giữ nguyên từng byte.
"""

import argparse
import hashlib
import json
import re
import shutil
from datetime import UTC, datetime
from pathlib import Path

BASIS = "OFFICIAL_RELATION_TAB_NO_INCOMING_THROUGH_READ_DATE"
SOURCE = "VBPL_OFFICIAL_EFFECTIVITY_STATUS_ASSERTION"
LOCATOR = "$.data.effStatus.name"
_DOCUMENT = re.compile(r"\[DOCUMENT\] (.+?) — ")
_RECORD = re.compile(r"^vbpl-(.+)-record$")


def sha_bytes(data):
    return hashlib.sha256(data).hexdigest()


def sha_file(path):
    return sha_bytes(Path(path).read_bytes())


def certified_documents(manifest):
    """external_id -> dòng manifest; chỉ văn bản đạt quy tắc và tab khớp checksum đã lưu."""
    result = {}
    for row in manifest["documents"]:
        if not row["rule_no_incoming"]:
            continue
        counts = (
            row["incoming_partial_expiry"],
            row["incoming_full_expiry"],
            row["incoming_correction"],
            row["incoming_suspension"],
            row["incoming_pause_or_extension"],
        )
        if row["status_on_page"] != "Còn hiệu lực" or any(counts):
            raise ValueError(f"manifest tự mâu thuẫn: {row['external_id']}")
        result[row["external_id"]] = row
    return result


def _replace_line(text, label):
    """Đổi đúng một dòng header `[label] UNKNOWN` (dòng cuối của context_header không có xuống dòng)."""
    pattern = re.compile(rf"^\[{label}\] UNKNOWN$", re.MULTILINE)
    if len(pattern.findall(text)) != 1:
        raise ValueError(f"header không có đúng một dòng [{label}] UNKNOWN")
    return pattern.sub(f"[{label}] OPEN_ENDED_VERIFIED", text)


def patch_unit(unit, documents, manifest_sha256, snapshot_cutoff):
    """Trả unit đã vá, hoặc None nếu unit không thuộc phạm vi chứng nhận."""
    if unit.get("unit_type") != "PROVISION_VERSION":
        return None
    temporal = unit["temporal"]
    interval = temporal["legal_interval"]
    provenance = unit.get("provenance") or {}
    record = _RECORD.match(provenance.get("artifact_key") or "")
    row = documents.get(record.group(1)) if record else None
    if (
        row is None
        or interval.get("end_bound_state") != "UNKNOWN"
        or interval.get("verification_status") != "PARTIAL_START_VERIFIED_END_UNKNOWN"
        or interval.get("start_bound_state") != "KNOWN"
        or interval.get("valid_to") is not None
        or not isinstance(interval.get("valid_from"), str)
        or interval["valid_from"] >= snapshot_cutoff
        or temporal.get("blocking_transition_candidate_ids")
        or temporal.get("normative_temporal_query_eligible") is not False
        or unit.get("snapshot_cutoff") != snapshot_cutoff
        or not isinstance(provenance.get("artifact_id"), str)
    ):
        return None
    header = _DOCUMENT.match(unit["retrieval_text"])
    if header is None or header.group(1) != row["document_number"]:
        raise ValueError(f"số hiệu trong header lệch manifest: {unit['unit_id']}")
    certificate = "relation-tab:" + sha_bytes(
        "|".join(
            (BASIS, row["external_id"], row["sha256"], manifest_sha256, snapshot_cutoff)
        ).encode()
    )
    patched = json.loads(json.dumps(unit))
    for field in ("retrieval_text", "context_header"):
        if field in patched:
            patched[field] = _replace_line(
                _replace_line(patched[field], "VALID_TO"), "END_BOUND_STATE"
            )
    patched["content_hash"] = sha_bytes(patched["retrieval_text"].encode("utf-8"))
    patched["temporal"]["legal_interval"] |= {
        "end_bound_state": "OPEN_ENDED_VERIFIED",
        "verification_status": "OPEN_ENDED_VERIFIED",
    }
    patched["temporal"] |= {
        "end_bound_source": SOURCE,
        "end_bound_artifact_id": provenance["artifact_id"],
        "end_bound_artifact_locator": LOCATOR,
        "closure_basis": BASIS,
        "closure_verified_through": snapshot_cutoff,
        "closure_certificate_id": certificate,
        "closure_evidence": {
            "url": row["url"],
            "retrieved_at": row["retrieved_at"],
            "sha256": row["sha256"],
            "manifest_sha256": manifest_sha256,
        },
        "normative_temporal_query_eligible": True,
    }
    patched["normative_retrieval_eligible"] = True
    return patched


def apply(units_path, manifest_path, output_dir, catalog_path):
    units_path, manifest_path, output_dir = Path(units_path), Path(manifest_path), Path(output_dir)
    run = json.loads((units_path.parent / "run.json").read_text(encoding="utf-8"))
    units_sha = sha_file(units_path)
    if run["output_sha256"]["logical_retrieval_units.jsonl"] != units_sha:
        raise ValueError("units đầu vào không khớp run.json")
    cutoff = run["snapshot_cutoff"]
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest_sha = sha_file(manifest_path)
    documents = certified_documents(manifest)
    for row in documents.values():  # tab đã lưu phải khớp checksum trong manifest
        if sha_file(manifest_path.parent / row["storage_path"]) != row["sha256"]:
            raise ValueError(f"tab lệch checksum: {row['external_id']}")
    if output_dir.exists():
        raise FileExistsError(output_dir)
    (output_dir / "logical_units").mkdir(parents=True)
    (output_dir / "catalog").mkdir()
    shutil.copyfile(catalog_path, output_dir / "catalog/expanded.json")
    patched_ids = []
    out_path = output_dir / "logical_units/logical_retrieval_units.jsonl"
    with (
        units_path.open(encoding="utf-8") as source,
        out_path.open("w", encoding="utf-8") as target,
    ):
        for line in source:
            patched = patch_unit(json.loads(line), documents, manifest_sha, cutoff)
            if patched is None:
                target.write(line)
            else:
                patched_ids.append(patched["unit_id"])
                target.write(json.dumps(patched, ensure_ascii=False, sort_keys=False) + "\n")
    out_run = json.loads(json.dumps(run))
    out_run["output_sha256"]["logical_retrieval_units.jsonl"] = sha_file(out_path)
    out_run["relation_tab_closure"] = {
        "basis": BASIS,
        "input_units_sha256": units_sha,
        "input_run_sha256": sha_file(units_path.parent / "run.json"),
        "manifest_sha256": manifest_sha,
        "script_sha256": sha_file(__file__),
        "patched_units": len(patched_ids),
        "patched_unit_ids_sha256": sha_bytes("\n".join(sorted(patched_ids)).encode()),
        "certified_documents": len(documents),
        "applied_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "responsible_person": "Trần Phúc Toàn",
    }
    (output_dir / "logical_units/run.json").write_text(
        json.dumps(out_run, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return out_run["relation_tab_closure"]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--units", required=True)
    parser.add_argument("--manifest", required=True)
    parser.add_argument("--catalog", required=True)
    parser.add_argument("--output-dir", required=True)
    args = parser.parse_args()
    print(
        json.dumps(
            apply(args.units, args.manifest, args.output_dir, args.catalog),
            ensure_ascii=False,
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
