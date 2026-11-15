"""Kiểm output chuẩn bị dữ liệu, khóa gói train/dev và sinh bốn kernel theo kế hoạch đã đăng ký."""

import argparse
import ast
import base64
import copy
import hashlib
import importlib.util
import io
import json
import subprocess
import sys
import tarfile
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))
from prepare_release import CORPUS, ROOT, RUN, copy_verified, sha, write_json


def rows(path):
    with Path(path).open() as handle:
        return [json.loads(line) for line in handle if line.strip()]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--prepared-out", type=Path, required=True)
    parser.add_argument("--prepare-kernel", type=Path, required=True)
    args = parser.parse_args()
    prepared = args.prepared_out.resolve()
    receipt = json.loads((prepared / "prepare_receipt.json").read_text())
    plan = json.loads((RUN / "TRAINING_PLAN.json").read_text())
    source = json.loads((args.prepare_kernel / "source_receipt.json").read_text())
    if sha(args.prepare_kernel / "kernel.py") != source["kernel_sha256"]:
        raise ValueError("Launcher chuẩn bị dữ liệu khác bản đã khóa")
    constants = {
        node.targets[0].id: ast.literal_eval(node.value)
        for node in ast.parse((args.prepare_kernel / "kernel.py").read_text()).body
        if isinstance(node, ast.Assign)
        and len(node.targets) == 1
        and isinstance(node.targets[0], ast.Name)
        and node.targets[0].id == "EXTRA_SHA256"
    }
    helper_name = str((RUN / "prepare_data.py").relative_to(ROOT))
    if (
        receipt["code_sha256"] != source["extra_files"][helper_name]
        or receipt["extra_payload_sha256"] != constants["EXTRA_SHA256"]
    ):
        raise ValueError("Output được tạo bởi code/payload khác launcher đã gửi")
    if receipt["status"] != "FINISHED" or receipt["units_sha256"] != plan["corpus_units_sha256"]:
        raise ValueError("Dữ liệu chưa hoàn tất hoặc khác corpus đã đăng ký")
    for name, digest in receipt["files"].items():
        if sha(prepared / name) != digest:
            raise ValueError(f"Output chuẩn bị dữ liệu sai checksum: {name}")
    frozen_launch = RUN / "training_launch_manifest.json"
    if frozen_launch.exists():
        launch = json.loads(frozen_launch.read_text())
        code_manifest = json.loads((RUN / "training_code_manifest.json").read_text())
        if launch["training_plan_sha256"] != sha(RUN / "TRAINING_PLAN.json"):
            raise ValueError("Kế hoạch thay đổi sau khi khóa kernel")
        for name, digest in code_manifest["files"].items():
            if sha(ROOT / name) != digest:
                raise ValueError(f"Code/config thay đổi sau khi khóa: {name}")
        for cell in launch["cells"]:
            path = RUN / "train_kernels" / f"{cell['backbone']}_{cell['recipe']}" / "kernel.py"
            if sha(path) != cell["kernel_sha256"]:
                raise ValueError("Kernel đã khóa khác checksum")
        print(json.dumps({"status": "FROZEN_KERNELS_REUSED", "cells": launch["cells"]}))
        return
    destination = ROOT / "data/processed/expand/training/rebuild_2026-11-14_v1"
    seeds = rows(destination / "seeds.jsonl")
    if sha(destination / "seeds.jsonl") != plan["source_seeds_sha256"]:
        raise ValueError("Seeds thay đổi sau khi đăng ký")
    expected = {r["query_id"]: r for r in seeds}
    mix = rows(prepared / "pairs_mixall.jsonl")
    if len(mix) != len(expected) or {r["query_id"] for r in mix} != set(expected):
        raise ValueError("Thiếu hoặc trùng câu trong file pairs")
    units_path = CORPUS / "logical_units/logical_retrieval_units.jsonl"
    unit_ids = {u["unit_id"] for u in rows(units_path)}
    for row in mix:
        if {k: v for k, v in row.items() if k != "negatives"} != expected[row["query_id"]]:
            raise ValueError(f"Câu/split/positive thay đổi trong mining: {row['query_id']}")
        if not {n["unit_id"] for n in row["negatives"]} <= unit_ids:
            raise ValueError("Negative không có trong corpus chính")
    real = rows(prepared / "pairs_real.jsonl")
    if real != [r for r in mix if r["origin"] != "SYNTHETIC"]:
        raise ValueError("Hai công thức không dùng cùng câu thật và negative")
    for recipe in ("real", "mixall"):
        copy_verified(
            prepared / f"pairs_{recipe}.jsonl", destination / f"train_pairs_{recipe}.jsonl"
        )
    dev = json.loads((prepared / "dev_pipeline.json").read_text())
    reference_path = (
        ROOT
        / "data/processed/expand/training/dev_pipeline_2026-11-13_v1/dev_pipeline_official_v1.json"
    )
    reference = {r["query_id"]: r for r in json.loads(reference_path.read_text())["queries"]}
    reference_binding = json.loads((args.prepare_kernel / "dev_reference_ids.json").read_text())
    if reference_binding["source_sha256"] != sha(reference_path):
        raise ValueError("Dev reference thay đổi so với lúc dựng launcher")
    labels_path = (
        ROOT / "data/processed/expand/evaluation/official_qa_source_2026-11-01_v1/labels.jsonl"
    )
    quote_projection = [
        {
            "query_id": r["query_id"],
            "source_quotes": [{"text": q["text"]} for q in r["source_quotes"]],
        }
        for r in rows(labels_path)
        if r["query_id"] in expected
    ]
    if quote_projection != rows(args.prepare_kernel / "source_quotes.jsonl"):
        raise ValueError("Source quote không tái lập được từ nguồn gốc")
    if len(dev["queries"]) != len(reference) or {r["query_id"] for r in dev["queries"]} != set(
        reference
    ):
        raise ValueError("Không tự thay danh sách dev dùng chọn checkpoint")
    gold_diffs = []
    for query in dev["queries"]:
        old = reference[query["query_id"]]
        if query["text_sha256"] != old["text_sha256"] or query["legal_as_of"] != old["legal_as_of"]:
            raise ValueError("Câu hỏi/ngày dev lệch bản đã khóa")
        if query["gold"] != old["gold"]:
            gold_diffs.append(
                {
                    "query_id": query["query_id"],
                    "captured_gold": query["gold"],
                    "frozen_gold": old["gold"],
                }
            )
        query["gold"] = old["gold"]
    write_json(destination / "dev_pipeline.json", dev)
    metadata_path = (
        ROOT / "artifacts/indexes/expand/rebuild_2026-11-14_c1_v51layer/c1/metadata/metadata.jsonl"
    )
    metadata = {r["unit_id"]: r for r in rows(metadata_path)}
    from labor_law_rag.training.pipeline_dev import load_dev_pipeline

    load_dev_pipeline(
        destination / "dev_pipeline.json",
        sorted(unit_ids),
        metadata,
        {r["query_id"]: r["query"] for r in seeds if r["split"] == "dev"},
    )
    write_json(
        destination / "finalization_receipt.json",
        {
            "namespace": "expand",
            "status": "TRAIN_DEV_VERIFIED",
            "responsible_person": "Trần Phúc Toàn",
            "prepare_receipt_path": str((prepared / "prepare_receipt.json").relative_to(ROOT)),
            "prepare_receipt_sha256": sha(prepared / "prepare_receipt.json"),
            "training_plan_sha256": sha(RUN / "TRAINING_PLAN.json"),
            "dev_gold_reference_sha256": sha(reference_path),
            "source_quotes_parent_sha256": sha(labels_path),
            "prepare_launcher_sha256": source["kernel_sha256"],
            "dev_gold_restored_from_frozen_reference": gold_diffs,
            "output_sha256": {
                p.name: sha(p)
                for p in (
                    destination / "train_pairs_real.jsonl",
                    destination / "train_pairs_mixall.jsonl",
                    destination / "dev_pipeline.json",
                )
            },
        },
    )
    bundle = RUN / "training_release/rebuild_primary_train"
    copies = {
        "corpus/logical_units.jsonl": units_path,
        "corpus/metadata.jsonl": metadata_path,
        "corpus/graph_edges.jsonl": ROOT
        / "artifacts/indexes/expand/rebuild_2026-11-14/graph_v51layer/graph_edges.jsonl",
        "train/pairs.jsonl": destination / "train_pairs_real.jsonl",
        "train/pairs_mixall.jsonl": destination / "train_pairs_mixall.jsonl",
        "dev_pipeline.json": destination / "dev_pipeline.json",
    }
    for name, source in copies.items():
        copy_verified(source, bundle / name)
    freeze = {
        "schema_version": 1,
        "namespace": "expand",
        "snapshot_cutoff": "2026-09-04",
        "scope": "TRAIN_DEV_ONLY",
        "corpus_manifest_sha256": sha(CORPUS / "manifest.json"),
        "producer_receipt_sha256": sha(destination / "finalization_receipt.json"),
        "files": {
            name: {"sha256": sha(bundle / name), "bytes": (bundle / name).stat().st_size}
            for name in copies
        },
        "responsible_person": "Trần Phúc Toàn",
    }
    write_json(bundle / "FREEZE.json", freeze)
    configs = []
    for backbone, model in plan["models"].items():
        for recipe in plan["recipes"]:
            name = f"rebuild_{backbone}_{recipe}_20261114.yaml"
            config = {
                "extends": "base.yaml",
                "model": {k: model[k] for k in ("name", "revision", "pooling")}
                | {"max_seq_length": 8192},
                "seeds": [11],
                "search": {"lr": [model["lr"]], "temperature": [model["temperature"]]},
                "data": {
                    "root": "/kaggle/input/datasets/phctontrn/tlcn-rebuild-20261114-pkg/rebuild_primary_train",
                    "freeze": "FREEZE.json",
                    "freeze_sha256": sha(bundle / "FREEZE.json"),
                    "units": "corpus/logical_units.jsonl",
                    "metadata": "corpus/metadata.jsonl",
                    "graph_edges": "corpus/graph_edges.jsonl",
                    "pairs": "train/pairs.jsonl"
                    if recipe == "real"
                    else "train/pairs_mixall.jsonl",
                    "positive_level": "article",
                    "article_sibling_order": "relevance",
                    "article_sibling_min_ratio": 0.5,
                    "official_train_repeat": 4,
                    "extra_dev": None,
                    "extra_dev_sha256": None,
                    "extra_dev_root": None,
                    "pairs_extra": None,
                    "pairs_extra_sha256": None,
                    "dev_pipeline": "dev_pipeline.json",
                    "dev_pipeline_sha256": sha(bundle / "dev_pipeline.json"),
                    "mine_dense_keep": 4,
                    "mine_dense_top_k": 64,
                    "mine_dense_ratio": 0.95,
                },
                "train": {
                    "warmup_steps": None,
                    "warmup_epochs": 0.1,
                    "early_stopping_min_delta": 0.0,
                },
                "eval": {
                    "every_steps": None,
                    "evals_per_epoch": 4,
                    "select_metric": "pipeline_recall@10",
                    "select_origin": "OFFICIAL_QA",
                    "select_level": "article",
                    "select_k": 10,
                },
                "output_dir": f"/kaggle/working/rebuild_{backbone}_{recipe}",
            }
            path = ROOT / "configs/training/dense" / name
            text = (
                "# Corpus rebuild v51; câu hỏi/split/gold dev giữ bản khóa, negative dựng lại. Kế hoạch ở TRAINING_PLAN.json.\n"
                + yaml.safe_dump(config, allow_unicode=True, sort_keys=False)
            )
            if path.exists() and path.read_text() != text:
                raise ValueError(f"Không ghi đè config đã khóa: {name}")
            path.write_text(text)
            from labor_law_rag.training.config import resolve_run
            from labor_law_rag.training.dense import verified_inputs

            run, _ = resolve_run(
                path,
                seed=11,
                lr=model["lr"],
                temperature=model["temperature"],
                data_root=str(bundle),
                extra_dev_root=str(bundle),
            )
            verified_inputs(run)
            configs.append((backbone, recipe, name, model))
    builder_path = ROOT / "artifacts/runs/expand/train_dense_2026-11-03/build_kernels.py"
    spec = importlib.util.spec_from_file_location("existing_kernel_builder", builder_path)
    builder = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(builder)
    commit = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()
    files = (
        builder._imported_files(commit)
        + ["configs/training/dense/base.yaml"]
        + [f"configs/training/dense/{name}" for _, _, name, _ in configs]
    )
    code_lineage = {
        "base_commit": commit,
        "files": {name: sha(ROOT / name) for name in files},
        "responsible_person": "Trần Phúc Toàn",
    }
    write_json(RUN / "training_code_manifest.json", code_lineage)
    data = io.BytesIO()
    with tarfile.open(fileobj=data, mode="w:gz") as archive:
        for name in sorted(files):
            archive.add(ROOT / name, arcname=name, recursive=False)
        archive.add(
            RUN / "training_code_manifest.json", arcname="code_lineage.json", recursive=False
        )
    payload = data.getvalue()
    payload_sha = hashlib.sha256(payload).hexdigest()
    template = (ROOT / "artifacts/runs/expand/train_dense_2026-11-03/runner.py").read_text()
    metadata_template = json.loads((RUN / "preflight_kernel/kernel-metadata.json").read_text())
    cells = []
    for backbone, recipe, name, model in configs:
        owner = "phctontrn" if backbone == "bge_m3" else "luphuc"
        slug = f"tlcn-rebuild-{backbone.replace('_', '-')}-{recipe}-s11"
        target = RUN / "train_kernels" / f"{backbone}_{recipe}"
        target.mkdir(parents=True, exist_ok=True)
        cell = {
            "mode": "train",
            "config": name,
            "seed": 11,
            "lr": model["lr"],
            "temperature": model["temperature"],
            "max_steps": None,
            "time_budget_hours": 11.0,
        }
        code = (
            template.replace("__RUN__", json.dumps(cell))
            .replace("__PAYLOAD_SHA__", payload_sha)
            .replace("__PAYLOAD__", base64.b64encode(payload).decode())
            .replace("__COMMIT__", commit)
        )
        if len(code.encode()) > builder.SOURCE_LIMIT:
            raise ValueError("Kernel vượt giới hạn kích thước source")
        compile(code, str(target / "kernel.py"), "exec")
        (target / "kernel.py").write_text(code)
        metadata = copy.deepcopy(metadata_template)
        metadata.update(
            id=f"{owner}/{slug}",
            title=slug.replace("-", " "),
            code_file="kernel.py",
            kernel_sources=[],
        )
        (target / "kernel-metadata.json").write_text(json.dumps(metadata, indent=2))
        cells.append(
            {
                "backbone": backbone,
                "recipe": recipe,
                "kernel": metadata["id"],
                "config": name,
                "kernel_sha256": sha(target / "kernel.py"),
            }
        )
    archive_path = RUN / "training_release/rebuild_primary_train.tar.gz"
    if not archive_path.exists():
        with tarfile.open(archive_path, "w:gz", compresslevel=1) as archive:
            archive.add(bundle, arcname="rebuild_primary_train")
    package = ROOT / "artifacts/runs/expand/rebuild_2026-11-14_build/package"
    copy_verified(archive_path, package / archive_path.name)
    write_json(
        RUN / "training_launch_manifest.json",
        {
            "namespace": "expand",
            "status": "READY_NOT_SUBMITTED",
            "responsible_person": "Trần Phúc Toàn",
            "training_plan_sha256": sha(RUN / "TRAINING_PLAN.json"),
            "freeze_sha256": sha(bundle / "FREEZE.json"),
            "training_archive_sha256": sha(archive_path),
            "code_payload_sha256": payload_sha,
            "code_manifest_sha256": sha(RUN / "training_code_manifest.json"),
            "runner_sha256": sha(ROOT / "artifacts/runs/expand/train_dense_2026-11-03/runner.py"),
            "cells": cells,
        },
    )
    print(json.dumps({"status": "READY_NOT_SUBMITTED", "cells": cells}, ensure_ascii=False))


if __name__ == "__main__":
    main()
