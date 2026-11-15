"""Khóa corpus rebuild v51, bảo toàn bytes và giữ bản active để rollback."""

import hashlib
import json
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT))

from labor_law_rag.corpus.export import STAGES, export_corpus, verify_corpus
from scripts.derive_b0_from_c1_units import derive_b0_from_c1_units

RUN = Path(__file__).resolve().parent
REB = ROOT / "data/interim/expand/2026-09-04/rebuild_2026-11-14"
CORPUS = ROOT / "data/processed/expand/2026-09-04/rebuild_primary_2026-11-14_v51"
SOURCE = ROOT / (
    "data/manifests/expand/step2_warning_resolution_2026-10-12/official_sources_2026-09-04.json"
)


def sha(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(value, ensure_ascii=False, indent=2) + "\n"
    if path.exists() and path.read_text() != text:
        raise ValueError(f"Không ghi đè artifact đã khóa: {path}")
    path.write_text(text)


def copy_verified(source, target):
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.exists():
        if sha(source) != sha(target):
            raise ValueError(f"Bản đích khác bytes nguồn: {target}")
    else:
        shutil.copy2(source, target)
    if sha(source) != sha(target):
        raise ValueError(f"Sao chép sai checksum: {target}")


def main():
    backup = RUN / "previous_pointers"
    for name in ("runtime_current.json", "content_indexes_current.json", "evaluation_current.json"):
        source = ROOT / "data/manifests/expand" / name
        if source.exists() and not (backup / name).exists():
            copy_verified(source, backup / name)
    for stage in STAGES:
        if stage == "b0_articles":
            continue
        if stage == "catalog":
            source = (
                ROOT
                / "data/interim/expand/2026-09-04/catalog/step2_warning_resolution_2026-10-12.json"
            )
            copy_verified(source, CORPUS / "catalog/expanded.json")
            continue
        origin = REB / stage
        if stage == "logical_units":
            origin = REB / "layer_v51/logical_units"
        for source in sorted(origin.iterdir()):
            if source.is_file():
                copy_verified(source, CORPUS / stage / source.name)
        if stage == "logical_units":
            copy_verified(
                REB / "layer_v49/logical_units/logical_unit_decisions.jsonl",
                CORPUS / stage / "logical_unit_decisions.jsonl",
            )
    if not (CORPUS / "b0_articles/run.json").exists():
        derive_b0_from_c1_units(CORPUS / "logical_units", CORPUS / "b0_articles")
    if not (CORPUS / "manifest.json").exists():
        export_corpus(ROOT, output_dir=CORPUS, source_manifest_path=SOURCE)
    manifest = verify_corpus(CORPUS)
    receipt = {
        "namespace": "expand",
        "status": "CORPUS_LOCKED_RUNTIME_PENDING",
        "snapshot_cutoff": "2026-09-04",
        "corpus_dir": str(CORPUS.relative_to(ROOT)),
        "corpus_manifest_sha256": sha(CORPUS / "manifest.json"),
        "units_sha256": sha(CORPUS / "logical_units/logical_retrieval_units.jsonl"),
        "code_commit": subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip(),
        "build_receipt_sha256": sha(
            ROOT / "artifacts/runs/expand/rebuild_2026-11-14_build/output/out/build_receipt.json"
        ),
        "selected_layer": "v51layer",
        "responsible_person": "Trần Phúc Toàn",
        "authorization": "Trần Phúc Toàn yêu cầu thực hiện toàn bộ lộ trình chuyển corpus chính trong chat ngày 14/11/2026",
        "runtime_activated": False,
        "benchmark_executed": False,
        "limitations": [
            "Không phải bản tái lập byte của v49/v51 cũ; không kế thừa số liệu benchmark cũ.",
            "Giữ UNKNOWN/CONFLICT và các giới hạn của overlay v51; không xác nhận pháp lý mới.",
            "Parser còn khác bản cũ ở 14 văn bản; chưa đối chiếu toàn bộ phần khác với nguồn gốc.",
            "B0 dẫn xuất cùng kho Điều C1, không lọc temporal và không graph expansion.",
        ],
        "previous_pointers": {p.name: sha(p) for p in sorted(backup.glob("*.json"))},
    }
    write_json(RUN / "release_receipt.json", receipt)
    print(
        json.dumps(
            {
                "status": receipt["status"],
                "corpus": receipt["corpus_dir"],
                "files": len(manifest["files"]),
                "units_sha256": receipt["units_sha256"],
            },
            ensure_ascii=False,
        )
    )


if __name__ == "__main__":
    main()
