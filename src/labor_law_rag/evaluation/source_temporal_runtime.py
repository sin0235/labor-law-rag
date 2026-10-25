"""Khóa nhãn, alignment và code trước khi gọi consumer B0/C1 dùng chung."""

from pathlib import Path

from .cohort_sources import canonical, digest, strict_json
from .source_binding import _safe
from .source_runtime import run_source_queries
from .source_temporal_scoring import _validate_alignment


def run_temporal_queries(
    dataset_dir,
    binding_path,
    alignment_path,
    pipelines,
    output_dir,
    *,
    family_audit_dir,
    scoring_query_ids=None,
    execution_query_ids=None,
):
    """Ghi precommit trước inference; giữ receipt và hành vi consumer gốc."""
    dataset, alignment_path, output = map(_safe, (dataset_dir, alignment_path, output_dir))
    if output.exists():
        raise FileExistsError(output)
    alignment_raw = alignment_path.read_bytes()
    alignment = strict_json(alignment_raw)
    _validate_alignment(alignment)
    source_hash = digest((dataset / "manifest.json").read_bytes())
    binding = strict_json(_safe(binding_path).read_bytes())
    family_raw = (_safe(family_audit_dir) / "manifest.json").read_bytes()
    family = strict_json(family_raw)
    if (
        alignment.get("source_cohort_manifest_sha256") != source_hash
        or family.get("source_manifest_sha256") != source_hash
        or family.get("gold_manifest_sha256") != alignment.get("gold_manifest_sha256")
        or binding.get("source_manifest_sha256") != source_hash
        or binding.get("corpus_manifest_sha256") != alignment.get("corpus_manifest_sha256")
    ):
        raise ValueError("Alignment, family và consumer không cùng cohort/gold/corpus")
    for system in ("B0", "C1"):
        for key in ("index_manifest_sha256", "metadata_sha256"):
            if alignment["index_inputs"][system][key] != binding["index_inputs"][system][key]:
                raise ValueError("Alignment không thuộc hai view consumer đã khóa")
    if scoring_query_ids is not None or execution_query_ids is not None:
        from .source_runtime import _select_execution_queries, load_source_queries

        _manifest, queries = load_source_queries(dataset)
        if execution_query_ids is not None:
            execution_query_ids = sorted(
                q["query_id"] for q in _select_execution_queries(queries, execution_query_ids)
            )
            if scoring_query_ids is None:
                scoring_query_ids = list(execution_query_ids)
        if (
            not isinstance(scoring_query_ids, list)
            or not scoring_query_ids
            or any(not isinstance(q, str) or not q for q in scoring_query_ids)
            or len(set(scoring_query_ids)) != len(scoring_query_ids)
            or not set(scoring_query_ids) <= {q["query_id"] for q in queries}
        ):
            raise ValueError("Danh sách query chấm phải là subset input không rỗng, không trùng")
        scoring_query_ids = sorted(scoring_query_ids)
        if execution_query_ids is not None and not set(scoring_query_ids) <= set(
            execution_query_ids
        ):
            raise ValueError("scoring_query_ids phải nằm trong execution_query_ids đã khóa")
    package = Path(__file__).resolve().parents[1]
    precommit = {
        "namespace": "expand",
        "status": "TEMPORAL_LABELS_AND_ALIGNMENT_PRECOMMITTED",
        "source_manifest_sha256": source_hash,
        "gold_manifest_sha256": alignment["gold_manifest_sha256"],
        "family_manifest_sha256": digest(family_raw),
        "alignment_sha256": digest(alignment_raw),
        "scoring_code_sha256": digest(
            Path(__file__).with_name("source_temporal_scoring.py").read_bytes()
        ),
        "runtime_code_sha256": digest((package / "temporal/eligibility.py").read_bytes()),
        "wrapper_code_sha256": digest(Path(__file__).read_bytes()),
        "scoring_query_ids": scoring_query_ids,
        "execution_query_ids": execution_query_ids,
        "responsible_person": "Trần Phúc Toàn",
    }
    output.parent.mkdir(parents=True, exist_ok=True)
    pending = output.with_name(output.name + ".temporal_precommit.json")
    with pending.open("xb") as stream:
        stream.write(canonical(precommit))
    receipt = run_source_queries(
        dataset,
        binding_path,
        pipelines,
        output,
        family_audit_dir=family_audit_dir,
        **({"execution_query_ids": execution_query_ids} if execution_query_ids is not None else {}),
    )
    if (
        digest(alignment_path.read_bytes()) != precommit["alignment_sha256"]
        or digest((_safe(family_audit_dir) / "manifest.json").read_bytes())
        != precommit["family_manifest_sha256"]
        or digest((package / "temporal/eligibility.py").read_bytes())
        != precommit["runtime_code_sha256"]
        or digest(Path(__file__).read_bytes()) != precommit["wrapper_code_sha256"]
        or digest(Path(__file__).with_name("source_temporal_scoring.py").read_bytes())
        != precommit["scoring_code_sha256"]
    ):
        raise ValueError("Input/code temporal đã đổi trong khi chạy")
    target = output / "temporal_precommit.json"
    if target.exists() or target.is_symlink():
        raise FileExistsError(target)
    pending.rename(target)
    result = {
        "namespace": "expand",
        "status": "TEMPORAL_PRECOMMITTED_CONSUMER_RUN_FINISHED",
        "precommit_sha256": digest(target.read_bytes()),
        "consumer_execution_receipt_sha256": digest(
            (output / "execution_receipt.json").read_bytes()
        ),
        "producer_code_sha256": digest(Path(__file__).read_bytes()),
        "consumer_status": receipt["status"],
        "responsible_person": "Trần Phúc Toàn",
    }
    with (output / "temporal_execution_receipt.json").open("xb") as stream:
        stream.write(canonical(result))
    return result


def main(argv=None):
    import argparse
    import json
    from time import perf_counter

    from labor_law_rag.api.service import QAService

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", type=Path, required=True)
    parser.add_argument("--binding", type=Path, required=True)
    parser.add_argument("--alignment", type=Path, required=True)
    parser.add_argument("--family-audit", type=Path, required=True)
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--score-query-id", action="append")
    parser.add_argument("--execute-query-id", action="append")
    args = parser.parse_args(argv)
    started = perf_counter()
    service = QAService.from_config(args.config)
    initialization_seconds = perf_counter() - started
    result = run_temporal_queries(
        args.dataset,
        args.binding,
        args.alignment,
        {key.upper(): value for key, value in service.pipelines.items()},
        args.output_dir,
        family_audit_dir=args.family_audit,
        scoring_query_ids=args.score_query_id,
        execution_query_ids=args.execute_query_id,
    )
    with (args.output_dir / "initialization_receipt.json").open("xb") as stream:
        stream.write(
            canonical(
                {
                    "namespace": "expand",
                    "initialization_seconds": initialization_seconds,
                    "config_sha256": digest(args.config.read_bytes()),
                    "execution_receipt_sha256": digest(
                        (args.output_dir / "execution_receipt.json").read_bytes()
                    ),
                }
            )
        )
    print(json.dumps(result, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
