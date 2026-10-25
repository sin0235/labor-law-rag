"""Khóa lịch sử có nguồn và chấm độ phủ căn cứ; không suy full eligibility."""

from __future__ import annotations

import argparse
import re
from datetime import date
from itertools import pairwise
from pathlib import Path

from labor_law_rag.indexing.metadata import normalize_reference_key
from labor_law_rag.parsing.source_text import visible_html_text

from .cohort_sources import canonical, checked_bytes, digest, strict_json
from .source_binding import _safe
from .source_evidence import _dates
from .source_gold import _ids, _span
from .source_pdf import PDF_SOURCE_FORMATS, check_pdf_span, load_pdf_source
from .source_runtime import _context_rows, load_source_queries, run_source_queries


def _code_hashes():
    package = Path(__file__).resolve().parents[1]
    names = [
        "evaluation/" + name + ".py"
        for name in (
            "source_history",
            "source_history_scoring",
            "source_history_binding",
            "source_gold",
            "source_evidence",
            "source_scoring",
            "source_runtime",
            "cohort_sources",
        )
    ]
    names += ["parsing/source_text.py", "generation/context.py"]
    names += ["evaluation/source_pdf.py", "evaluation/source_docx.py", "parsing/structure.py"]
    return {name: digest((package / name).read_bytes()) for name in names}


def _date_basis(value, basis, clauses):
    if not isinstance(value, str) or date.fromisoformat(value).isoformat() != value:
        raise ValueError("Ngày lịch sử sai định dạng")
    _ids(basis, clauses)
    dates = {d["date"] for key in basis for d in _dates(clauses[key]["text"])}
    for key in basis:
        for day, month, year in re.findall(
            r"ngày\s+(\d{1,2})\s+tháng\s+(\d{1,2})\s+năm\s+((?:19|20)\d{2})",
            clauses[key]["text"],
            re.IGNORECASE,
        ):
            dates.add(date(int(year), int(month), int(day)).isoformat())
    if value not in dates:
        raise ValueError("Ngày không có trong căn cứ thời gian đã trích")


def _derive(pack, project_root):
    if (
        set(pack) != {"schema_version", "namespace", "sources", "clauses", "cases"}
        or pack["schema_version"] != 1
        or pack["namespace"] != "expand"
    ):
        raise ValueError("Pack lịch sử sai schema")
    sources = {}
    for key, spec in pack["sources"].items():
        if spec.get("source_format") in PDF_SOURCE_FORMATS:
            pdf = load_pdf_source(spec, project_root)
            sources[key] = {**pdf, "document_number": pdf["number"]}
            continue
        raw, descriptor = checked_bytes(spec, project_root)
        if spec["locator"] != "$.data.documentContent.content":
            raise ValueError("Chỉ nhận toàn văn VBPL gốc")
        payload = strict_json(raw)
        data = payload.get("data", {})
        html = (data.get("documentContent") or {}).get("content")
        if (
            payload.get("success") is not True
            or not isinstance(html, str)
            or not data.get("docNum")
        ):
            raise ValueError("Văn bản lịch sử thiếu identity hoặc toàn văn")
        sources[key] = {
            "source": descriptor,
            "text": visible_html_text(html),
            "document_number": normalize_reference_key(data["docNum"]).upper(),
        }
    clauses = {}
    for key, row in pack["clauses"].items():
        if set(row) != {"source_id", "text"} or row["source_id"] not in sources:
            raise ValueError("Đoạn lịch sử thiếu nguồn hoặc sai schema")
        source = sources[row["source_id"]]
        span = _span(source["text"], row["text"])
        if source["source"].get("source_format") in PDF_SOURCE_FORMATS:
            check_pdf_span(source, span["start"], span["end"])
        clauses[key] = {
            **row,
            "article_key": None,
            "document_number": source["document_number"],
            "source_span": span,
            "source": source["source"],
            "locator_scope": "PRIMARY_TEXT_SPAN_NO_ARTICLE_VERSION_ALIGNMENT",
        }
    if not clauses or not isinstance(pack["cases"], list) or not pack["cases"]:
        raise ValueError("Pack lịch sử rỗng")
    labels, queries, seen = [], [], set()
    for case in pack["cases"]:
        if (
            set(case) != {"query_id", "question_source", "issue_coverage", "issues"}
            or case["issue_coverage"] not in {"PARTIAL", "COMPLETE"}
            or not isinstance(case["query_id"], str)
            or not case["query_id"].strip()
            or case["query_id"] in seen
        ):
            raise ValueError("Ca lịch sử sai schema hoặc trùng ID")
        seen.add(case["query_id"])
        raw, question_source = checked_bytes(case["question_source"], project_root)
        published = strict_json(raw)
        if (
            question_source["locator"] != "$.question"
            or published.get("namespace") != "expand"
            or published.get("question_origin") != "PUBLISHED_QA_TEXT_VERBATIM"
            or published.get("source_url") != question_source["source_url"]
        ):
            raise ValueError("Câu hỏi phải có provenance nguyên văn từ nguồn đã xuất bản")
        question = published["question"]
        if not isinstance(question, str) or not question.strip():
            raise ValueError("Câu hỏi lịch sử rỗng")
        issues, issue_ids = [], set()
        for issue in case["issues"]:
            if (
                set(issue)
                != {
                    "issue_id",
                    "question_text",
                    "intent",
                    "rationale",
                    "stages",
                    "actions",
                    "scope_coverage_basis",
                }
                or issue["intent"] != "CHANGE_HISTORY"
                or not isinstance(issue["issue_id"], str)
                or not issue["issue_id"].strip()
                or issue["issue_id"] in issue_ids
                or not isinstance(issue["rationale"], str)
                or not issue["rationale"].strip()
            ):
                raise ValueError("Issue lịch sử sai schema hoặc trùng ID")
            issue_ids.add(issue["issue_id"])
            if issue["scope_coverage_basis"]:
                _ids(issue["scope_coverage_basis"], clauses)
            elif issue["scope_coverage_basis"] != []:
                raise ValueError("Căn cứ phạm vi lịch sử phải là list")
            bound = {**issue, "question_span": _span(question, issue["question_text"])}
            stages, stage_ids = issue["stages"], set()
            if not isinstance(stages, list) or len(stages) < 2:
                raise ValueError("Lịch sử cần ít nhất hai giai đoạn có nguồn")
            for stage in stages:
                if (
                    set(stage)
                    != {
                        "stage_id",
                        "identity_source_id",
                        "rule_clause_ids",
                        "start_date",
                        "start_basis",
                        "end_date",
                        "end_status",
                        "end_basis",
                    }
                    or not isinstance(stage["stage_id"], str)
                    or not stage["stage_id"].strip()
                    or stage["stage_id"] in stage_ids
                    or stage["identity_source_id"] not in sources
                ):
                    raise ValueError("Giai đoạn lịch sử sai schema hoặc identity")
                stage_ids.add(stage["stage_id"])
                _ids(stage["rule_clause_ids"], clauses)
                _date_basis(stage["start_date"], stage["start_basis"], clauses)
                if stage["end_date"] is None:
                    if stage["end_status"] != "UNKNOWN" or stage["end_basis"] != []:
                        raise ValueError("Chưa biết cận cuối phải giữ UNKNOWN, không là vô hạn")
                else:
                    if (
                        stage["end_status"] != "SOURCE_SUPPORTED"
                        or stage["start_date"] >= stage["end_date"]
                    ):
                        raise ValueError("Cận cuối lịch sử sai thứ tự hoặc trạng thái")
                    _date_basis(stage["end_date"], stage["end_basis"], clauses)
            if any(left["end_date"] != right["start_date"] for left, right in pairwise(stages)):
                raise ValueError("Chuỗi lịch sử có khoảng hở hoặc chồng lấn")
            actions, action_ids = issue["actions"], set()
            if not isinstance(actions, list) or len(actions) != len(stages) - 1:
                raise ValueError("Thiếu Action nối từng cặp giai đoạn")
            for action, before, after in zip(actions, stages[:-1], stages[1:], strict=True):
                if (
                    set(action)
                    != {
                        "action_id",
                        "before_stage_id",
                        "after_stage_id",
                        "operation",
                        "basis",
                        "effective_date",
                        "effective_basis",
                        "target_document",
                        "target_scope",
                        "target_locator",
                    }
                    or not isinstance(action["action_id"], str)
                    or not action["action_id"].strip()
                    or action["action_id"] in action_ids
                    or action["before_stage_id"] != before["stage_id"]
                    or action["after_stage_id"] != after["stage_id"]
                    or action["operation"] not in {"AMENDS", "REPEALS"}
                    or action["target_scope"] not in {"ARTICLE", "DOCUMENT"}
                    or action["target_document"] != before["identity_source_id"]
                    or action["effective_date"] != after["start_date"]
                ):
                    raise ValueError("Action sai schema, đích hoặc giai đoạn")
                action_ids.add(action["action_id"])
                _ids(action["basis"], clauses)
                _date_basis(action["effective_date"], action["effective_basis"], clauses)
                operative = " ".join(clauses[key]["text"].casefold() for key in action["basis"])
                marker = "sửa đổi" if action["operation"] == "AMENDS" else "hết hiệu lực"
                if marker not in operative:
                    raise ValueError("Action thiếu phát biểu sửa đổi/hết hiệu lực trong nguồn")
                locator = action["target_locator"]
                if (
                    not isinstance(locator, str)
                    or not locator.strip()
                    or not any(locator in clauses[key]["text"] for key in action["basis"])
                ):
                    raise ValueError("Đích Action không có trong đoạn nguồn")
                if (
                    action["operation"] == "AMENDS"
                    and before["identity_source_id"] != after["identity_source_id"]
                ):
                    raise ValueError("Sửa đổi không tự tạo identity khác")
            issues.append(bound)
        if not issues:
            raise ValueError("Ca lịch sử không có issue")
        queries.append(
            {"query_id": case["query_id"], "question": question, "task_mode": "NORMATIVE_QA"}
        )
        labels.append(
            {
                "query_id": case["query_id"],
                "family_id": digest(question_source["source_url"].encode()),
                "evaluation_role": "PROTECTED_HISTORY_PENDING_FAMILY_EXPOSURE_AUDIT",
                "issue_coverage": case["issue_coverage"],
                "issues": issues,
                "question_source": question_source,
                "label_origin": "SOURCE_GROUNDED_ANNOTATION",
            }
        )
    return clauses, labels, queries


def _payloads(pack, project_root):
    clauses, labels, queries = _derive(pack, project_root)
    source_bytes = b"".join(canonical(row) for row in queries)
    input_labels = b"".join(
        canonical({"query_id": row["query_id"], "source_article_keys": []}) for row in queries
    )
    cohort = {
        "schema_version": 1,
        "namespace": "expand",
        "artifact_kind": "AUTO_SOURCE_EVIDENCE_COHORT",
        "setting": "TLCN_CORPUS_SOURCE_REFERENCE_STUDY",
        "variant": "HISTORY_INPUT_ONLY",
        "status": "HISTORY_INPUT_VIEW_FROZEN",
        "counts": {"queries": len(queries)},
        "files_sha256": {
            "queries.jsonl": digest(source_bytes),
            "labels.jsonl": digest(input_labels),
        },
    }
    exclusions = [
        {
            "query_id": row["query_id"],
            "family_id": row["family_id"],
            "role": "PROTECTED_SOURCE_EVALUATION",
            "question_sha256": digest(q["question"].encode()),
            "source_artifacts_sha256": sorted({c["source"]["sha256"] for c in clauses.values()}),
            "source_urls": sorted({c["source"]["source_url"] for c in clauses.values()}),
        }
        for row, q in zip(labels, queries, strict=True)
    ]
    return {
        "assertions.json": canonical(pack),
        "clauses.json": canonical(clauses),
        "labels.jsonl": b"".join(canonical(row) for row in labels),
        "train_exclusions.jsonl": b"".join(canonical(row) for row in exclusions),
        "cohort/manifest.json": canonical(cohort),
        "cohort/queries.jsonl": source_bytes,
        "cohort/labels.jsonl": input_labels,
    }, {
        "queries": len(queries),
        "issues": sum(len(r["issues"]) for r in labels),
        "stages": sum(len(i["stages"]) for r in labels for i in r["issues"]),
        "actions": sum(len(i["actions"]) for r in labels for i in r["issues"]),
        "clauses": len(clauses),
    }


def build_history_gold(pack_path, project_root, output_dir):
    """Khóa input thật và annotation; không sửa gold v2 hay con trỏ hiện hành."""
    pack = strict_json(_safe(pack_path).read_bytes())
    payloads, counts = _payloads(pack, project_root)
    output = _safe(output_dir)
    output.mkdir(parents=True, exist_ok=False)
    for name, raw in payloads.items():
        path = output / name
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("xb") as stream:
            stream.write(raw)
    manifest = {
        "schema_version": 1,
        "namespace": "expand",
        "artifact_kind": "PRIMARY_SOURCE_HISTORY_GOLD",
        "status": "PRIMARY_HISTORY_SPANS_GROUNDED",
        "counts": counts,
        "files_sha256": {name: digest(raw) for name, raw in payloads.items()},
        "code_sha256": _code_hashes(),
        "normative_gold_certified": False,
        "family_independence": "NOT_CERTIFIED",
        "comprehensive_evaluation_ready": False,
        "manual_review_required": False,
        "benchmark_executed": False,
        "responsible_person": "Trần Phúc Toàn",
    }
    (output / "manifest.json").write_bytes(canonical(manifest))
    return manifest


def verify_history_gold(output_dir, project_root):
    """Tái đối chiếu câu hỏi, nguồn gốc, ngày và toàn bộ payload trước khi chấm."""
    output = _safe(output_dir)
    manifest = strict_json(_safe(output / "manifest.json").read_bytes())
    if (
        manifest.get("namespace") != "expand"
        or manifest.get("artifact_kind") != "PRIMARY_SOURCE_HISTORY_GOLD"
        or manifest.get("code_sha256") != _code_hashes()
        or manifest.get("schema_version") != 1
    ):
        raise ValueError("Manifest lịch sử khác contract/code đã khóa")
    pack = strict_json(_safe(output / "assertions.json").read_bytes())
    expected, counts = _payloads(pack, project_root)
    if manifest["counts"] != counts or manifest["files_sha256"] != {
        k: digest(v) for k, v in expected.items()
    }:
        raise ValueError("Counts hoặc hash lịch sử không tái tạo được")
    for name, raw in expected.items():
        if _safe(output / name).read_bytes() != raw:
            raise ValueError("Payload lịch sử khác nguồn đã khóa")
    if any(
        manifest.get(k) is not False
        for k in (
            "normative_gold_certified",
            "comprehensive_evaluation_ready",
            "manual_review_required",
            "benchmark_executed",
        )
    ):
        raise ValueError("Manifest tự nâng mức chứng nhận lịch sử")
    return {"valid": True, **counts, "semantic_certification": False}


def _commitment(gold_dir):
    gold = _safe(gold_dir)
    manifest = strict_json(_safe(gold / "manifest.json").read_bytes())
    cohort, _queries = load_source_queries(gold / "cohort")
    if (
        manifest.get("artifact_kind") != "PRIMARY_SOURCE_HISTORY_GOLD"
        or manifest.get("code_sha256") != _code_hashes()
        or manifest["files_sha256"]["cohort/queries.jsonl"]
        != cohort["files_sha256"]["queries.jsonl"]
    ):
        raise ValueError("Gold/input/code lịch sử không khớp trước inference")
    return {
        "gold_manifest_sha256": digest((gold / "manifest.json").read_bytes()),
        "cohort_manifest_sha256": digest((gold / "cohort/manifest.json").read_bytes()),
        "code_sha256": _code_hashes(),
    }


def run_history_queries(
    gold_dir, binding_path, pipelines, output_dir, *, source_alignment_path=None
):
    """Chỉ manifest/input vào runner chung; không cấp nhãn lịch sử cho B0/C1."""
    output = _safe(output_dir)
    commitment = _commitment(gold_dir)
    binding_raw = _safe(binding_path).read_bytes()
    commitment["binding_sha256"] = digest(binding_raw)
    if source_alignment_path is not None:
        alignment_raw = _safe(source_alignment_path).read_bytes()
        alignment = strict_json(alignment_raw)
        gold_manifest = strict_json(_safe(Path(gold_dir) / "manifest.json").read_bytes())
        binding = strict_json(binding_raw)
        by_system = alignment.get("clause_bindings", {})
        if (
            alignment.get("namespace") != "expand"
            or alignment.get("schema_version") != 1
            or alignment.get("artifact_kind") != "HISTORY_SOURCE_VERSION_ALIGNMENT"
            or alignment.get("scope") != "SOURCE_FRAGMENT_VERSION_CANDIDATES_NOT_ELIGIBILITY"
            or alignment.get("gold_manifest_sha256") != commitment["gold_manifest_sha256"]
            or alignment.get("gold_files_sha256") != gold_manifest["files_sha256"]
            or alignment.get("binding_sha256") != commitment["binding_sha256"]
            or set(by_system) != {"B0", "C1"}
            or any(len(rows) != gold_manifest["counts"]["clauses"] for rows in by_system.values())
            or by_system["B0"].keys() != by_system["C1"].keys()
        ):
            raise ValueError("Alignment nguồn/version khác gold hoặc index binding trước inference")
        for system, rows in by_system.items():
            for key in ("index_manifest_sha256", "metadata_sha256"):
                expected_hash = binding.get("index_inputs", {}).get(system, {}).get(key)
                if (
                    not isinstance(expected_hash, str)
                    or not re.fullmatch(r"[a-f0-9]{64}", expected_hash)
                    or alignment.get("index_inputs", {}).get(system, {}).get(key) != expected_hash
                ):
                    raise ValueError("Alignment khác metadata/index đã khóa")
            for row in rows.values():
                versions = row.get("candidate_version_ids")
                status = row.get("status")
                if (
                    not isinstance(versions, list)
                    or not all(isinstance(v, str) and v for v in versions)
                    or len(set(versions)) != len(versions)
                    or status not in {"SINGLE", "AMBIGUOUS", "UNRESOLVED"}
                    or (
                        status == "SINGLE" and (len(versions) != 1 or not row.get("projected_text"))
                    )
                    or (status == "AMBIGUOUS" and len(versions) < 2)
                    or (status == "UNRESOLVED" and versions)
                ):
                    raise ValueError("Alignment candidate/status không nhất quán")
        commitment["source_alignment_sha256"] = digest(alignment_raw)
        with output.with_name(output.name + ".history_source_alignment.json").open("xb") as stream:
            stream.write(alignment_raw)
        with output.with_name(output.name + ".history_binding.json").open("xb") as stream:
            stream.write(binding_raw)
    precommit = output.with_name(output.name + ".history_commitment.json")
    with precommit.open("xb") as stream:
        stream.write(canonical(commitment))
    return run_source_queries(Path(gold_dir) / "cohort", binding_path, pipelines, output)


def score_history_run(gold_dir, run_dir, project_root):
    """Chấm context đã gắn prompt thật, giữ cả lỗi và abstain trong mẫu số."""
    from .source_history_scoring import score_history_evidence

    verification = verify_history_gold(gold_dir, project_root)
    gold, run = _safe(gold_dir), _safe(run_dir)
    commitment = strict_json(
        _safe(run.with_name(run.name + ".history_commitment.json")).read_bytes()
    )
    expected = _commitment(gold)
    receipt = strict_json(_safe(run / "execution_receipt.json").read_bytes())
    expected["binding_sha256"] = receipt["binding_sha256"]
    alignment = None
    if "source_alignment_sha256" in commitment:
        from .source_history_binding import build_history_alignment

        alignment_raw = _safe(
            run.with_name(run.name + ".history_source_alignment.json")
        ).read_bytes()
        binding_copy = _safe(run.with_name(run.name + ".history_binding.json"))
        if digest(binding_copy.read_bytes()) != expected["binding_sha256"]:
            raise ValueError("Index binding lịch sử khác bản đã khóa trước inference")
        alignment = build_history_alignment(gold, binding_copy, project_root)
        if canonical(alignment) != alignment_raw:
            raise ValueError("Không tái tạo được alignment nguồn/version từ input đã khóa")
        expected["source_alignment_sha256"] = digest(alignment_raw)
    if (
        commitment != expected
        or receipt.get("status") != "CONSUMER_RUN_FINISHED"
        or receipt.get("source_manifest_sha256") != expected["cohort_manifest_sha256"]
        or receipt.get("code_sha256")
        != digest(Path(__file__).with_name("source_runtime.py").read_bytes())
    ):
        raise ValueError("Run khác input, binding hoặc commitment trước inference")
    for name in ("predictions.jsonl", "consumer_trace.jsonl"):
        if digest(_safe(run / name).read_bytes()) != receipt["output_sha256"][name]:
            raise ValueError("Output lịch sử sai checksum")
    predictions = [
        strict_json(line) for line in (run / "predictions.jsonl").read_bytes().splitlines()
    ]
    traces = {}
    _cohort, queries = load_source_queries(gold / "cohort")
    questions = {q["query_id"]: q["question"] for q in queries}
    for line in (run / "consumer_trace.jsonl").read_bytes().splitlines():
        row = strict_json(line)
        key = (row["system"], row["query_id"])
        if key in traces or key[0] not in {"B0", "C1"} or key[1] not in questions:
            raise ValueError("Trace lịch sử trùng key hoặc ngoài cohort")
        for event in row["events"]:
            if event.get("stage") == "GENERATOR_CONTEXT":
                context = event["context"]
                if context.get("question") != questions[key[1]] or context.get("system") != key[0]:
                    raise ValueError("Context lịch sử trộn input hoặc system")
            if (
                event.get("stage") == "QUERY_PLAN"
                and event.get("query_plan", {}).get("question") != questions[key[1]]
            ):
                raise ValueError("QueryPlan lịch sử trộn input")
        traces[key] = row["events"]
    for row in predictions:
        key = (row["system"], row["query_id"])
        if key not in traces:
            raise ValueError("Prediction lịch sử không có trace")
        if row["run_status"] == "COMPLETED" and row["contexts"] != _context_rows(traces[key]):
            raise ValueError("Context lịch sử không khớp prompt thực")
    labels = [strict_json(line) for line in (gold / "labels.jsonl").read_bytes().splitlines()]
    return {
        "verification": verification,
        "gold_manifest_sha256": expected["gold_manifest_sha256"],
        **score_history_evidence(
            labels,
            strict_json((gold / "clauses.json").read_bytes()),
            predictions,
            source_alignment=alignment,
        ),
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("build", "verify", "run", "score"))
    parser.add_argument("--gold-dir", required=True, type=Path)
    parser.add_argument("--pack", type=Path)
    parser.add_argument("--project-root", type=Path, default=Path.cwd())
    parser.add_argument("--run-dir", type=Path)
    parser.add_argument("--binding", type=Path)
    parser.add_argument("--source-alignment", type=Path)
    parser.add_argument("--config", type=Path)
    args = parser.parse_args(argv)
    if args.action == "build":
        if args.pack is None:
            parser.error("build cần --pack")
        result = build_history_gold(args.pack, args.project_root, args.gold_dir)
    elif args.action == "verify":
        result = verify_history_gold(args.gold_dir, args.project_root)
    elif args.action == "score":
        if args.run_dir is None:
            parser.error("score cần --run-dir")
        result = score_history_run(args.gold_dir, args.run_dir, args.project_root)
    else:
        if args.binding is None or args.config is None or args.run_dir is None:
            parser.error("run cần --binding, --config và --run-dir")
        from labor_law_rag.api.service import QAService

        service = QAService.from_config(args.config)
        result = run_history_queries(
            args.gold_dir,
            args.binding,
            {k.upper(): v for k, v in service.pipelines.items()},
            args.run_dir,
            source_alignment_path=args.source_alignment,
        )
    print(canonical(result).decode().strip())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
