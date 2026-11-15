"""Sinh launcher đã ghim gói và payload cho từng giai đoạn chuyển corpus."""

import argparse
import base64
import hashlib
import io
import json
import sys
import tarfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from prepare_release import ROOT, RUN, sha


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=("preflight", "prepare", "eval"))
    parser.add_argument("--owner", default="phctontrn")
    parser.add_argument("--slug", required=True)
    parser.add_argument("--revision", type=int, default=1)
    parser.add_argument("--package", type=Path, default=RUN / "package_v3")
    parser.add_argument("--systems", nargs="+", default=["B0", "C1"])
    parser.add_argument("--preflight-receipt", type=Path)
    parser.add_argument("--preflight-kernel")
    args = parser.parse_args()
    out = RUN / f"{args.mode}_kernel_{args.slug}_v{args.revision}"
    out.mkdir(exist_ok=False)
    code = (RUN / "bootstrap.py").read_text()
    code = code.replace("__MANIFEST_SHA256__", sha(args.package / "PRIMARY_MANIFEST.json"))
    code = code.replace("__MODE__", args.mode)
    code = code.replace('"__SYSTEMS_JSON__"', repr(json.dumps(args.systems)))
    extras = {}
    if args.mode == "prepare":
        reference = (
            ROOT
            / "data/processed/expand/training/dev_pipeline_2026-11-13_v1/dev_pipeline_official_v1.json"
        )
        reference_ids = out / "dev_reference_ids.json"
        reference_ids.write_text(
            json.dumps(
                {
                    "source_sha256": sha(reference),
                    "queries": [
                        {"query_id": q["query_id"]}
                        for q in json.loads(reference.read_text())["queries"]
                    ],
                }
            )
        )
        labels = (
            ROOT / "data/processed/expand/evaluation/official_qa_source_2026-11-01_v1/labels.jsonl"
        )
        needed = {
            json.loads(line)["query_id"]
            for line in (
                ROOT / "data/processed/expand/training/rebuild_2026-11-14_v1/seeds.jsonl"
            ).open()
        }
        compact_quotes = out / "source_quotes.jsonl"
        with labels.open() as source, compact_quotes.open("w") as sink:
            for line in source:
                row = json.loads(line)
                if row["query_id"] in needed:
                    sink.write(
                        json.dumps(
                            {
                                "query_id": row["query_id"],
                                "source_quotes": [
                                    {"text": q["text"]} for q in row["source_quotes"]
                                ],
                            },
                            ensure_ascii=False,
                        )
                        + "\n"
                    )
        extras = {
            str((RUN / "prepare_data.py").relative_to(ROOT)): RUN / "prepare_data.py",
            str((RUN / "dev_pipeline_reference.json").relative_to(ROOT)): reference_ids,
            str((RUN / "source_quotes.jsonl").relative_to(ROOT)): compact_quotes,
        }
    if args.mode == "eval":
        if not args.preflight_receipt or ("B0" in args.systems and not args.preflight_kernel):
            raise ValueError("Eval cần receipt đã kiểm; B0 cần kernel preflight để nạp index")
        receipt = json.loads(args.preflight_receipt.read_text())
        if receipt["status"] != "PASSED" or receipt["package_manifest_sha256"] != sha(
            args.package / "PRIMARY_MANIFEST.json"
        ):
            raise ValueError("Preflight chưa PASSED hoặc chạy gói khác")
        code = code.replace("__PREFLIGHT_SHA256__", sha(args.preflight_receipt))
        if not args.preflight_kernel:
            extras[str((RUN / "preflight_receipt.json").relative_to(ROOT))] = args.preflight_receipt
        special = {"C1-BM25", "C1-AITeamVN", "P1", "C1-mmBERT"}
        if set(args.systems) <= special:
            extras[str((RUN / "evaluate_models.py").relative_to(ROOT))] = RUN / "evaluate_models.py"
        elif set(args.systems) - {"B0", "C1"}:
            raise ValueError("Tách kernel các mốc Q2 khỏi lượt B0/C1")
    if extras:
        buffer = io.BytesIO()
        with tarfile.open(fileobj=buffer, mode="w:gz") as archive:
            for name, path in extras.items():
                archive.add(path, arcname=name, recursive=False)
        content = buffer.getvalue()
        code = code.replace(
            'EXTRA_PAYLOAD = ""', f"EXTRA_PAYLOAD = {base64.b64encode(content).decode()!r}"
        )
        code = code.replace(
            'EXTRA_SHA256 = ""', f"EXTRA_SHA256 = {hashlib.sha256(content).hexdigest()!r}"
        )
    compile(code, str(out / "kernel.py"), "exec")
    if len(code.encode()) > 1_000_000:
        raise ValueError("Payload launcher quá lớn; dùng sidecar dataset thay vì nhúng")
    (out / "kernel.py").write_text(code)
    meta = json.loads((RUN / "preflight_kernel/kernel-metadata.json").read_text())
    meta.update(
        id=f"{args.owner}/{args.slug}",
        title=args.slug.replace("-", " "),
        kernel_sources=[args.preflight_kernel] if args.preflight_kernel else [],
    )
    (out / "kernel-metadata.json").write_text(json.dumps(meta, indent=2))
    (out / "source_receipt.json").write_text(
        json.dumps(
            {
                "mode": args.mode,
                "kernel_sha256": sha(out / "kernel.py"),
                "package_manifest_sha256": sha(args.package / "PRIMARY_MANIFEST.json"),
                "extra_files": {name: sha(path) for name, path in extras.items()},
                "responsible_person": "Trần Phúc Toàn",
            },
            indent=2,
        )
    )
    print(out.relative_to(ROOT))


if __name__ == "__main__":
    main()
