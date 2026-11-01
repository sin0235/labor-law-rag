"""Đối chứng bộ kiểm nhãn với nguồn đầy đủ; fixture không phải benchmark B0/C1."""

from __future__ import annotations

import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from labor_law_rag.parsing.source_text import visible_html_text

from . import source_gold_author as author
from . import source_gold_author_format as author_format
from .cohort_sources import canonical, checked_bytes, digest, strict_json


def score_controls(samples, results):
    """Giữ mẫu số cố định và tách không xác nhận sai khỏi lượt kiểm bị lỗi."""
    expected = {s["sample_id"]: s for s in samples}
    observed = {r["sample_id"]: r for r in results}
    if (
        len(expected) != len(samples)
        or len(observed) != len(results)
        or not observed.keys() <= expected.keys()
    ):
        raise ValueError("Control trùng hoặc kết quả ngoài phạm vi")
    rows = []
    for sample in samples:
        result = observed.get(sample["sample_id"], {})
        review = result.get("review") if result.get("status") == "COMPLETED" else None
        issues = review.get("issues", []) if isinstance(review, dict) else []
        checks = review.get("checks", []) if isinstance(review, dict) else []
        support = []
        for issue_id, truth in sample["expected_issue_support"].items():
            matched = [r for r in issues if r.get("issue_id") == issue_id]
            support.append(len(matched) == 1 and matched[0].get("supported") is truth)
        false_confirmations = 0
        for check in sample.get("expected_missing_checks", []):
            if check["confirmed"] is False:
                false_confirmations += any(
                    r.get("issue_id") == check["issue_id"]
                    and r.get("field") == check["field"]
                    and r.get("confirmed") is True
                    for r in checks
                )
        rows.append(
            {
                "sample_id": sample["sample_id"],
                "kind": sample["kind"],
                "completed": review is not None,
                "support_matches_reference": review is not None and all(support),
                "false_missing_confirmations": false_confirmations,
            }
        )
    kinds = sorted({sample["kind"] for sample in samples})
    return {
        "scope": "ANNOTATOR_REFERENCE_CONFORMANCE_NOT_LEGAL_OR_B0_C1_ACCURACY",
        "samples": len(samples),
        "completed": sum(row["completed"] for row in rows),
        "by_kind": {
            kind: {
                "samples": sum(row["kind"] == kind for row in rows),
                "completed": sum(row["completed"] and row["kind"] == kind for row in rows),
                "support_matches_reference": sum(
                    row["support_matches_reference"] and row["kind"] == kind for row in rows
                ),
                "false_missing_confirmations": sum(
                    row["false_missing_confirmations"] for row in rows if row["kind"] == kind
                ),
            }
            for kind in kinds
        },
        "rows": rows,
        "benchmark_executed": False,
    }


def calibrate_reviewer(input_path, project_root, output_dir):
    """Chạy một batch calibration riêng trên GPU, không sản xuất nhãn gold mới."""
    import torch
    import transformers
    from llguidance.hf import from_tokenizer
    from transformers import AutoModelForCausalLM, AutoTokenizer

    project_root, output = Path(project_root), Path(output_dir)
    if output.is_symlink() or "baseline" in output.resolve().parts:
        raise ValueError("Output calibration phải thuộc expand")
    raw = Path(input_path).read_bytes()
    packet = strict_json(raw)
    if (
        packet.get("namespace") != "expand"
        or packet.get("benchmark_gold") is not False
        or packet.get("protocol") != "ORACLE_EVIDENCE_REVIEWER_CALIBRATION_V1"
        or not packet.get("samples")
    ):
        raise ValueError("Input calibration sai scope hoặc lẫn benchmark")
    samples = packet["samples"]
    if len({s["sample_id"] for s in samples}) != len(samples):
        raise ValueError("Sample calibration trùng")
    texts = {}
    for sample in samples:
        for clause in sample["clauses"]:
            source = clause["source"]
            if source["sha256"] not in texts:
                content, _descriptor = checked_bytes(source, project_root)
                texts[source["sha256"]] = visible_html_text(
                    strict_json(content)["data"]["documentContent"]["content"]
                )
            span = clause["source_span"]
            if texts[source["sha256"]][span["start"] : span["end"]] != clause["text"]:
                raise ValueError("Căn cứ calibration không khớp raw")
    devices = torch.cuda.device_count()
    if devices < 1:
        raise RuntimeError("Calibration cần GPU Kaggle")
    devices = min(devices, 2)
    output.mkdir(parents=True, exist_ok=False)
    lock, runtime = threading.Lock(), {}

    def work(device):
        started = time.monotonic()
        tokenizer = AutoTokenizer.from_pretrained(
            author.MODEL, revision=author.REVISION, token=False
        )
        tokenizer.pad_token = tokenizer.eos_token
        with lock:
            model = AutoModelForCausalLM.from_pretrained(
                author.MODEL,
                revision=author.REVISION,
                torch_dtype=torch.float16,
                device_map={"": device},
                attn_implementation="sdpa",
                low_cpu_mem_usage=True,
                token=False,
            )
        model.eval()
        if getattr(model.config, "_commit_hash", None) != author.REVISION:
            raise ValueError("Revision model calibration không khớp")
        data = from_tokenizer(tokenizer, n_vocab=model.config.vocab_size)
        runtime[str(device)] = {
            "name": torch.cuda.get_device_name(device),
            "engine_init_seconds": time.monotonic() - started,
        }
        results = []
        for sample in samples[device::devices]:
            row = {"sample_id": sample["sample_id"], "gpu": device, "status": "MODEL_FAILURE"}
            inputs = generated = None
            try:
                clauses = [
                    {key: clause[key] for key in ("clause_id", "source_id", "article_key", "text")}
                    for clause in sample["clauses"]
                ]
                messages = [
                    {"role": "system", "content": author.REVIEW_INSTRUCTION},
                    {
                        "role": "user",
                        "content": json.dumps(
                            {
                                "question": sample["question"],
                                "proposed_case": sample["case"],
                                "primary_source_clauses": clauses,
                            },
                            ensure_ascii=False,
                        ),
                    },
                ]
                prompt = tokenizer.apply_chat_template(
                    messages, tokenize=False, add_generation_prompt=True
                )
                inputs = tokenizer(prompt, return_tensors="pt").to(f"cuda:{device}")
                length = inputs["input_ids"].shape[1]
                row.update(input_tokens=length, prompt_sha256=digest(canonical(messages)))
                if length > 16384:
                    row["status"] = "INPUT_BUDGET_EXCEEDED"
                else:
                    prefix = author_format.structured_prefix(
                        data,
                        [author_format.review_schema(sample["case"]["issues"])],
                        length,
                        tokenizer.eos_token_id,
                    )
                    torch.cuda.reset_peak_memory_stats(device)
                    tick = time.monotonic()
                    with torch.inference_mode():
                        generated = model.generate(
                            **inputs,
                            max_new_tokens=1024,
                            do_sample=False,
                            pad_token_id=tokenizer.eos_token_id,
                            eos_token_id=tokenizer.eos_token_id,
                            prefix_allowed_tokens_fn=prefix,
                        )
                    answer = tokenizer.decode(generated[0, length:], skip_special_tokens=True)
                    row.update(
                        status="COMPLETED",
                        review=author._parse(answer),
                        raw_response=answer,
                        generation_seconds=time.monotonic() - tick,
                        output_tokens=generated.shape[1] - length,
                        max_gpu_memory_bytes=torch.cuda.max_memory_allocated(device),
                    )
            except (
                ValueError,
                TypeError,
                RuntimeError,
                KeyError,
                IndexError,
                AttributeError,
            ) as error:
                row["error"] = repr(error)
            finally:
                del inputs, generated
                torch.cuda.empty_cache()
            with lock:
                with (output / "results.jsonl").open("ab") as stream:
                    stream.write(canonical(row))
                print(
                    json.dumps(
                        {
                            "phase": "REVIEW_CONTROL_DONE",
                            "sample_id": sample["sample_id"],
                            "status": row["status"],
                            "gpu": device,
                        },
                        ensure_ascii=False,
                    ),
                    flush=True,
                )
            results.append(row)
        return results

    with ThreadPoolExecutor(max_workers=devices) as pool:
        results = [row for partition in pool.map(work, range(devices)) for row in partition]
    report = {
        "namespace": "expand",
        "model": author.MODEL,
        "revision": author.REVISION,
        "input_sha256": digest(raw),
        "runtime": runtime,
        "torch": torch.__version__,
        "transformers": transformers.__version__,
        "calibration_only": True,
        "synthetic_queries": 0,
        "new_gold_produced": False,
        "generation_config": {
            "max_input_tokens": 16384,
            "max_new_tokens": 1024,
            "batch_size_per_gpu": 1,
            "dtype": "float16",
            "attention": "sdpa",
            "decoder": "LLGUIDANCE_COMPACT_JSON",
        },
        "author_reviewer_inference_executed": any(r["status"] == "COMPLETED" for r in results),
        "system_under_evaluation_inference_executed": False,
        "responsible_person": "Trần Phúc Toàn",
        **score_controls(samples, results),
    }
    (output / "report.json").write_bytes(canonical(report))
    manifest = {
        "namespace": "expand",
        "schema_version": 1,
        "artifact_kind": "GOLD_REVIEWER_CALIBRATION",
        "status": "REVIEWER_CALIBRATION_COMPLETED",
        "counts": {"samples": len(samples), "completed": report["completed"]},
        "files_sha256": {
            name: digest((output / name).read_bytes()) for name in ("report.json", "results.jsonl")
        },
        "code_sha256": digest(Path(__file__).read_bytes()),
        "new_gold_produced": False,
        "benchmark_executed": False,
        "responsible_person": "Trần Phúc Toàn",
    }
    (output / "manifest.json").write_bytes(canonical(manifest))
    return report
