"""Nối đoạn gold lịch sử với version nguồn đã kiểm chứng trong snapshot index."""

from __future__ import annotations

import re
from collections import defaultdict
from pathlib import Path

from labor_law_rag.parsing.source_text import visible_html_text
from labor_law_rag.parsing.structure import _heading, _HtmlElements

from .cohort_sources import canonical, checked_bytes, digest, normalized, strict_json
from .source_binding import _safe
from .source_pdf import PDF_SOURCE_FORMATS, check_pdf_span, load_pdf_source
from .source_scoring import _span_covered


def _load(path):
    return strict_json(_safe(path).read_bytes())


def _check_hash(raw, expected, label):
    actual = digest(raw)
    if actual != expected:
        raise ValueError(f"{label} sai checksum")
    return actual


def _file_hash(path):
    import hashlib

    checksum = hashlib.sha256()
    with _safe(path).open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            checksum.update(block)
    return checksum.hexdigest()


def _jsonl(path):
    with _safe(path).open("rb") as stream:
        for line in stream:
            if line.strip():
                yield strict_json(line)


def _project(text, unit_text, article_heading=None, block_projection=None):
    """Chỉ đổi separator hoặc tiêu đề đã chứng minh từ cấu trúc nguồn."""
    if normalized(text) in normalized(unit_text):
        return text
    match = re.match(r"^(\d+)-(?=\s)", text)
    projected = f"{match[1]}." + text[match.end() :] if match else text
    if normalized(projected) in normalized(unit_text):
        return projected
    if article_heading and text.startswith(article_heading + " "):
        body = text[len(article_heading) :].lstrip()
        if body and normalized(body) in normalized(unit_text):
            return body
    if block_projection:
        projected = block_projection["text"]
        if normalized(projected) in normalized(unit_text):
            return projected
        if article_heading and projected.startswith(article_heading + " "):
            body = projected[len(article_heading) :].lstrip()
            if body and normalized(body) in normalized(unit_text):
                return body
    return None


def _source_text(clause, project_root):
    pdf = None
    html: str | None = None
    if clause["source"].get("source_format") in PDF_SOURCE_FORMATS:
        pdf = load_pdf_source(clause["source"], project_root)
        text, content_hash = pdf["text"], pdf["source_content_sha256"]
    else:
        raw, _ = checked_bytes(clause["source"], Path(project_root))
        payload = strict_json(raw)
        html = (payload.get("data", {}).get("documentContent") or {}).get("content")
        if payload.get("success") is not True or not isinstance(html, str):
            raise ValueError("Nguồn gold thiếu toàn văn đã kiểm")
        text, content_hash = visible_html_text(html), digest(html.encode())
    span = clause["source_span"]
    if (
        not isinstance(span, dict)
        or not isinstance(span.get("start"), int)
        or not isinstance(span.get("end"), int)
        or span["start"] < 0
        or span["end"] <= span["start"]
        or span["end"] > len(text)
        or text[span["start"] : span["end"]] != clause["text"]
    ):
        raise ValueError("Span gold không khớp chính xác văn bản nguồn")
    if pdf is not None:
        check_pdf_span(pdf, span["start"], span["end"])
    article_heading = None
    block_projection = None
    fragment = text[span["start"] : span["end"]]
    if pdf is None and html is not None:
        parser = _HtmlElements()
        parser.feed(html)
        parser.close()
        headings = [
            row["text"]
            for row in parser.elements
            if _heading("ARTICLE", row["text"])[0]
            and fragment.startswith(row["text"] + " ")
            and text.count(row["text"]) == 1
            and text.find(row["text"]) == span["start"]
        ]
        if len(headings) == 1:
            article_heading = headings[0]
        # Chỉ thêm khoảng trắng tại đầu block HTML duy nhất đang dính block trước.
        separators = sorted(
            {
                text.find(row["text"])
                for row in parser.elements
                if text.count(row["text"]) == 1
                and span["start"] < text.find(row["text"]) < span["end"]
                and not text[text.find(row["text"]) - 1].isspace()
            }
        )
        if separators:
            projected = fragment
            for offset in reversed(separators):
                relative = offset - span["start"]
                projected = projected[:relative] + " " + projected[relative:]
            block_projection = {"text": projected, "separator_source_offsets": separators}
    return text[span["start"] : span["end"]], {
        "artifact_id": clause["source"].get("artifact_id"),
        "sha256": clause["source"]["sha256"],
        "source_content_sha256": content_hash,
        "locator": clause["source"]["locator"],
        "path": clause["source"]["path"],
        "source_url": clause["source"]["source_url"],
        "article_heading": article_heading,
        "block_projection": block_projection,
    }


def _candidate(system, unit, text, source):
    provenance = unit.get("provenance")
    if not isinstance(provenance, dict):
        return None
    if system == "C1":
        if provenance.get("artifact_sha256") != source["sha256"]:
            return None
        verification = unit.get("source_content_verification")
        if (
            not isinstance(verification, dict)
            or verification.get("status") != "SOURCE_CONTENT_VERIFIED"
        ):
            return None
        if (
            verification.get("artifact_id") != provenance.get("artifact_id")
            or verification.get("artifact_sha256") != provenance.get("artifact_sha256")
            or verification.get("source_content_sha256") != provenance.get("source_content_hash")
            or not isinstance(verification.get("source_locator"), str)
            or not verification["source_locator"]
            or verification.get("source_locator") != provenance.get("source_locator")
        ):
            return None
        if (
            not isinstance(provenance.get("artifact_id"), str)
            or not provenance["artifact_id"]
            or (
                source.get("artifact_id") is not None
                and provenance["artifact_id"] != source["artifact_id"]
            )
            or provenance.get("storage_path") != source["path"]
            or provenance.get("official_source_url") != source["source_url"]
            or provenance.get("source_content_hash") != source.get("source_content_sha256")
        ):
            return None
        projected = _project(
            text,
            unit.get("text_raw", ""),
            source.get("article_heading"),
            source.get("block_projection"),
        )
        if projected is None:
            return None
        return (
            unit["source_entity_id"],
            projected,
            {
                "unit_id": unit["unit_id"],
                "source_entity_id": unit["source_entity_id"],
                "artifact_id": provenance["artifact_id"],
                "artifact_sha256": provenance["artifact_sha256"],
                "source_content_sha256": provenance["source_content_hash"],
                "artifact_locator": provenance.get("artifact_locator"),
            },
        )
    bindings = provenance.get("artifact_bindings", [])
    if not isinstance(bindings, list):
        return None
    witnesses = [
        (artifact, entry)
        for artifact in bindings
        if isinstance(artifact, dict)
        if isinstance(artifact.get("artifact_id"), str)
        and artifact["artifact_id"]
        and (source.get("artifact_id") is None or artifact["artifact_id"] == source["artifact_id"])
        and artifact.get("sha256") == source["sha256"]
        and artifact.get("storage_path") == source["path"]
        and (artifact.get("official_source_url") or artifact.get("source_url"))
        == source["source_url"]
        for entry in artifact.get("version_bindings", [])
        if isinstance(entry, dict)
        if entry.get("version_id") == unit.get("source_entity_id")
        and entry.get("source_content_sha256") == source.get("source_content_sha256")
        and isinstance(entry.get("artifact_locator"), str)
        and entry["artifact_locator"]
        and isinstance(entry.get("source_element_indexes"), list)
        and entry["source_element_indexes"]
    ]
    if len(witnesses) != 1:
        return None
    projected = _project(
        text,
        unit.get("text_raw", ""),
        source.get("article_heading"),
        source.get("block_projection"),
    )
    if projected is None:
        return None
    artifact, witness = witnesses[0]
    return (
        unit["source_entity_id"],
        projected,
        {
            "unit_id": unit["unit_id"],
            "source_entity_id": unit["source_entity_id"],
            "artifact_id": artifact["artifact_id"],
            "artifact_sha256": source["sha256"],
            "source_content_sha256": witness["source_content_sha256"],
            "artifact_locator": witness["artifact_locator"],
            "source_element_indexes": witness["source_element_indexes"],
        },
    )


def _align_rows(clauses, rows_by_system, sources, source_meta):
    """Tạo candidate từ unit đã được kiểm; không suy tính hiệu lực hoặc độ sâu."""
    result = {system: {} for system in ("B0", "C1")}
    for clause_id in clauses:
        raw_text = sources[clause_id]
        source = source_meta[clause_id]
        for system, units in rows_by_system.items():
            candidates = defaultdict(list)
            for unit in units:
                if (
                    unit.get("unit_type") != "PROVISION_VERSION"
                    or not isinstance(unit.get("source_entity_id"), str)
                    or not isinstance(unit.get("content_hash"), str)
                ):
                    continue
                candidate = _candidate(system, unit, raw_text, source)
                if candidate:
                    version_id, projected, witness = candidate
                    if (
                        source.get("block_projection")
                        and _project(
                            raw_text, unit.get("text_raw", ""), source.get("article_heading")
                        )
                        is None
                    ):
                        witness = {
                            **witness,
                            "text_projection": {
                                "method": "SOURCE_HTML_BLOCK_SEPARATORS",
                                "separator_source_offsets": source["block_projection"][
                                    "separator_source_offsets"
                                ],
                                "article_heading": source.get("article_heading"),
                                "original_text_sha256": digest(raw_text.encode()),
                                "projected_text_sha256": digest(projected.encode()),
                            },
                        }
                    elif source.get("article_heading") and projected != raw_text:
                        witness = {
                            **witness,
                            "text_projection": {
                                "method": "SOURCE_ARTICLE_HEADING_OMITTED",
                                "article_heading": source["article_heading"],
                                "original_text_sha256": digest(raw_text.encode()),
                                "projected_text_sha256": digest(projected.encode()),
                            },
                        }
                    candidates[version_id].append((projected, witness))
            # Giữ cách nối cũ khi unit đã chứa nguyên span, tránh thêm ứng viên do bỏ tiêu đề.
            if (source.get("article_heading") or source.get("block_projection")) and any(
                projected == raw_text for values in candidates.values() for projected, _ in values
            ):
                candidates = {
                    version: [(text, witness) for text, witness in values if text == raw_text]
                    for version, values in candidates.items()
                    if any(text == raw_text for text, _ in values)
                }
            versions = sorted(candidates)
            status = (
                "UNRESOLVED" if not versions else "SINGLE" if len(versions) == 1 else "AMBIGUOUS"
            )
            selected = candidates[versions[0]][0] if status == "SINGLE" else (None, None)
            result[system][clause_id] = {
                "status": status,
                "candidate_version_ids": versions,
                "projected_text": selected[0],
                "unit_provenance_witness": selected[1],
            }
    return result


def build_history_alignment(gold_dir, binding_path, project_root) -> dict:
    """Kiểm tra input khóa, rồi nối clause gold theo artifact và version witness."""
    root, gold_dir, binding_path = Path(project_root), _safe(gold_dir), _safe(binding_path)
    manifest_raw = _safe(gold_dir / "manifest.json").read_bytes()
    manifest = strict_json(manifest_raw)
    binding_raw = binding_path.read_bytes()
    binding = strict_json(binding_raw)
    from .source_history import verify_history_gold

    verify_history_gold(gold_dir, root)
    if binding.get("namespace") != "expand" or binding.get("status") != "LOCATOR_BINDING_AUDITED":
        raise ValueError("Binding nguồn sai namespace hoặc trạng thái")
    if binding.get("code_sha256") != digest(
        (Path(__file__).with_name("source_binding.py")).read_bytes()
    ):
        raise ValueError("Binding sai checksum code")
    if binding.get("source_manifest_sha256") != manifest["files_sha256"]["cohort/manifest.json"]:
        raise ValueError("Binding không thuộc input lịch sử đã khóa")
    clauses = _load(gold_dir / "clauses.json")
    if not isinstance(clauses, dict) or not clauses:
        raise ValueError("Gold không có clauses")
    source_results = {key: _source_text(clause, root) for key, clause in clauses.items()}
    source_texts = {key: value[0] for key, value in source_results.items()}
    source_meta = {key: value[1] for key, value in source_results.items()}
    corpus_path = binding.get("corpus_manifest_path")
    if not isinstance(corpus_path, str) or not corpus_path:
        raise ValueError("Binding phải pin path của corpus manifest")
    corpus_manifest_path = _safe(root / corpus_path)
    corpus_manifest_path.resolve().relative_to(root.resolve())
    corpus = _load(corpus_manifest_path)
    if (
        _check_hash(
            corpus_manifest_path.read_bytes(),
            binding.get("corpus_manifest_sha256"),
            "Corpus manifest",
        )
        != binding.get("corpus_manifest_sha256")
        or corpus.get("namespace") != "expand"
        or corpus.get("snapshot_cutoff") != binding.get("snapshot_cutoff")
    ):
        raise ValueError("Corpus hoặc cutoff khác binding đã khóa")
    rows_by_system, input_hashes = {}, {}
    for system in ("B0", "C1"):
        pinned = binding["index_inputs"][system]
        metadata_dir = _safe(root / pinned["metadata_dir"])
        metadata_dir.resolve().relative_to(root.resolve())
        index_manifest_path = _safe(metadata_dir / "index_manifest.json")
        index_raw = index_manifest_path.read_bytes()
        index_manifest = strict_json(index_raw)
        metadata_path = _safe(metadata_dir / "metadata.jsonl")
        metadata_sha256 = _file_hash(metadata_path)
        if (
            _check_hash(index_raw, pinned["index_manifest_sha256"], f"{system} index manifest")
            != pinned["index_manifest_sha256"]
            or metadata_sha256 != pinned["metadata_sha256"]
            or index_manifest.get("output_sha256", {}).get("metadata.jsonl")
            != pinned["metadata_sha256"]
            or index_manifest.get("namespace") != "expand"
            or index_manifest.get("snapshot_cutoff") != binding["snapshot_cutoff"]
        ):
            raise ValueError(f"{system} metadata/index khác hash hoặc cutoff đã pin")
        units_ref = index_manifest.get("inputs", {}).get("logical_retrieval_units.jsonl", {})
        units_path = _safe(units_ref.get("path", ""))
        if not units_path.is_absolute():
            raise ValueError("Index units phải ghi path tuyệt đối trong project")
        try:
            units_path.resolve().relative_to(root.resolve())
        except ValueError as error:
            raise ValueError("Index units nằm ngoài project") from error
        units_hash = _file_hash(units_path)
        if units_hash != units_ref.get("sha256"):
            raise ValueError(f"{system} logical units sai checksum")
        summaries, matched = {}, []
        for unit in _jsonl(units_path):
            unit_id = unit.get("unit_id")
            if not isinstance(unit_id, str) or unit_id in summaries:
                raise ValueError(f"{system} unit_id thiếu hoặc trùng")
            summaries[unit_id] = (
                unit.get("content_hash"),
                unit.get("source_entity_id"),
                digest(canonical(unit.get("provenance"))),
            )
            if any(
                _candidate(system, unit, source_texts[key], source_meta[key]) for key in clauses
            ):
                matched.append(unit)
        metadata_count = 0
        for metadata_count, row in enumerate(_jsonl(metadata_path), 1):
            expected_row_id = metadata_count - 1
            summary = summaries.get(row.get("unit_id"))
            if (
                row.get("row_id") != expected_row_id
                or summary is None
                or row.get("content_hash") != summary[0]
                or row.get("source_entity_id") != summary[1]
                or digest(canonical(row.get("provenance"))) != summary[2]
            ):
                raise ValueError(f"{system} metadata/unit lineage không khớp")
        if metadata_count != len(summaries):
            raise ValueError(f"{system} metadata/unit count không khớp")
        rows_by_system[system] = matched
        input_hashes[system] = {
            "index_manifest_sha256": digest(index_raw),
            "metadata_sha256": metadata_sha256,
            "logical_retrieval_units_sha256": units_hash,
        }
    return {
        "namespace": "expand",
        "schema_version": 1,
        "artifact_kind": "HISTORY_SOURCE_VERSION_ALIGNMENT",
        "responsible_person": "Trần Phúc Toàn",
        "scope": "SOURCE_FRAGMENT_VERSION_CANDIDATES_NOT_ELIGIBILITY",
        "snapshot_cutoff": binding["snapshot_cutoff"],
        "gold_manifest_sha256": digest(manifest_raw),
        "gold_files_sha256": manifest["files_sha256"],
        "binding_sha256": digest(binding_raw),
        "binding_code_sha256": binding["code_sha256"],
        "corpus_manifest_path": corpus_path,
        "corpus_manifest_sha256": binding["corpus_manifest_sha256"],
        "index_inputs": input_hashes,
        "clause_bindings": _align_rows(clauses, rows_by_system, source_texts, source_meta),
    }


def covered_history_clause(clause, contexts, alignment_for_clause) -> bool:
    """Chỉ chấm span trong context đúng version của binding singleton."""
    if alignment_for_clause.get("status") != "SINGLE":
        return False
    version = alignment_for_clause["candidate_version_ids"][0]
    projected = alignment_for_clause["projected_text"]
    matched = [row for row in contexts if row.get("version_id") == version]
    if not matched:
        return False
    projected_clause = {**clause, "text": projected}
    if _span_covered(projected_clause, matched):
        return True
    return any(
        row.get("citation", {}).get("document_number") is None
        and normalized(projected) in normalized(row.get("text", ""))
        for row in matched
    )
