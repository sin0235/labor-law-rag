"""Trích ứng viên cấu trúc bảo thủ từ toàn văn HTML VBPL đã xác minh."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import tempfile
import uuid
from datetime import UTC, datetime
from html.parser import HTMLParser
from pathlib import Path

from labor_law_rag.ingestion.acquire import load_catalog
from labor_law_rag.parsing.vbpl import _sha256, _stable_id, _text, _verified_artifacts, _write_line


class StructureParsingError(ValueError):
    """Ứng viên đã giải quyết hoặc toàn văn nguồn không thể xác minh."""


_CLASS_TYPES = {
    "prov-part": "PART",
    "prov-chapter": "CHAPTER",
    "prov-section": "SECTION",
    "prov-subsection": "SUBSECTION",
    "prov-article": "ARTICLE",
    "prov-clause": "CLAUSE",
    "prov-point": "POINT",
    "prov-appendix": "APPENDIX",
}
_RANKS = {
    "PART": 0,
    "APPENDIX": 0,
    "CHAPTER": 1,
    "SECTION": 2,
    "SUBSECTION": 3,
    "ARTICLE": 4,
    "CLAUSE": 5,
    "POINT": 6,
}
_HEADING_PATTERNS = {
    "PART": re.compile(r"^PHẦN\s+([IVXLCDM]+|\d+)\b\s*(.*)$", re.IGNORECASE),
    "CHAPTER": re.compile(r"^CHƯƠNG\s+([IVXLCDM]+|\d+)\b\s*(.*)$", re.IGNORECASE),
    "SECTION": re.compile(r"^MỤC\s+([IVXLCDM]+|\d+)\b\s*(.*)$", re.IGNORECASE),
    "SUBSECTION": re.compile(r"^TIỂU\s+MỤC\s+([IVXLCDM]+|\d+)\b\s*(.*)$", re.IGNORECASE),
    "ARTICLE": re.compile(r"^ĐIỀU\s+(\d+[A-ZĐ]?)\s*[.:]?\s*(.*)$", re.IGNORECASE),
    "CLAUSE": re.compile(r"^(\d+[A-ZĐ]?)\.\s*(.*)$", re.IGNORECASE),
    "POINT": re.compile(r"^([A-ZĐ])\)\s*(.*)$", re.IGNORECASE),
    "APPENDIX": re.compile(r"^PHỤ\s+LỤC\s*(.*)$", re.IGNORECASE),
}


class _HtmlElements(HTMLParser):
    """Chỉ giữ phần tử dạng đoạn và lớp cấu trúc VBPL của chúng."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.elements: list[dict] = []
        self.current: dict | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attributes = dict(attrs)
        classes = set((attributes.get("class") or "").split())
        structural = next((item for item in _CLASS_TYPES if item in classes), None)
        if tag == "br" and self.current is not None:
            self.current["pieces"].append("\n")
            return
        if tag in {"p", "li"} or structural:
            self._finish()
            self.current = {
                "index": len(self.elements),
                "tag": tag,
                "classes": classes,
                "html_id": attributes.get("id"),
                "pieces": [],
            }

    def handle_endtag(self, tag: str) -> None:
        if self.current is not None and tag == self.current["tag"]:
            self._finish()

    def handle_data(self, data: str) -> None:
        if self.current is not None:
            self.current["pieces"].append(data)

    def close(self) -> None:
        super().close()
        self._finish()

    def _finish(self) -> None:
        if self.current is None:
            return
        text = _text("".join(self.current["pieces"]))
        if text:
            self.elements.append(
                {
                    "index": self.current["index"],
                    "classes": self.current["classes"],
                    "html_id": self.current["html_id"],
                    "text": text,
                }
            )
        self.current = None


def _utc_now() -> str:
    return datetime.now(UTC).isoformat()


def _identity_documents(identity_dir: Path, catalog_sha256: str) -> tuple[dict, list[dict]]:
    run_path = identity_dir / "run.json"
    document_path = identity_dir / "documents.jsonl"
    try:
        run = json.loads(run_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as error:
        raise StructureParsingError(f"invalid identity run: {run_path}") from error
    if not isinstance(run, dict):
        raise StructureParsingError(f"invalid identity run: {run_path}")
    expected_sha256 = run.get("output_sha256", {}).get("documents.jsonl")
    if (
        run.get("status") != "SUCCEEDED"
        or run.get("catalog_sha256") != catalog_sha256
        or not isinstance(expected_sha256, str)
        or not document_path.is_file()
        or _sha256(document_path) != expected_sha256
    ):
        raise StructureParsingError("identity documents are not a verified catalog-matching output")

    documents = []
    with document_path.open(encoding="utf-8") as file:
        for line_number, line in enumerate(file, 1):
            try:
                document = json.loads(line)
            except json.JSONDecodeError as error:
                raise StructureParsingError(
                    f"invalid identity document JSON at {document_path}:{line_number}"
                ) from error
            if not isinstance(document, dict) or not all(
                isinstance(document.get(field), str)
                for field in ("document_candidate_id", "document_id", "artifact_id")
            ):
                raise StructureParsingError(
                    f"identity document fields are required at {document_path}:{line_number}"
                )
            documents.append(document)
    return run, documents


def _heading(kind: str, text: str) -> tuple[str | None, str | None]:
    match = _HEADING_PATTERNS[kind].match(text)
    if not match:
        return None, None
    if kind == "APPENDIX":
        return "PHỤ LỤC", _text(match.group(1))
    return _text(match.group(1)), _text(match.group(2))


def _fallback_heading(text: str) -> tuple[str, str | None, str | None] | None:
    for kind in _HEADING_PATTERNS:
        label, trailing = _heading(kind, text)
        if label is not None:
            return kind, label, trailing
    return None


def _class_type(classes: set[str]) -> str | None:
    return next((kind for name, kind in _CLASS_TYPES.items() if name in classes), None)


def _append_content(node: dict, text: str, index: int) -> None:
    node["direct_parts"].append(text)
    node["direct_element_indexes"].append(index)


def _parse_html(document: dict, content: str) -> tuple[list[dict], dict]:
    parser = _HtmlElements()
    parser.feed(content)
    parser.close()
    stack: list[dict] = []
    nodes: list[dict] = []
    unattached = 0
    class_nodes = 0
    fallback_nodes = 0
    corrupt_tail_start = None

    for element in parser.elements:
        text = element["text"]
        if text.count("�") >= 3 and re.search(r"['\"]>", text[:80]):
            corrupt_tail_start = element["index"]
            break
        kind = _class_type(element["classes"])
        source = "VBPL_HTML_CLASS" if kind else None
        label = trailing = None
        if kind:
            label, trailing = _heading(kind, element["text"])
            class_nodes += 1
        elif "prov-content" not in element["classes"]:
            fallback = _fallback_heading(element["text"])
            if fallback:
                kind, label, trailing = fallback
                source = "TEXT_FALLBACK"
                fallback_nodes += 1

        if kind:
            if (
                kind in {"PART", "CHAPTER", "SECTION", "SUBSECTION", "APPENDIX"}
                and label is None
                and stack
                and stack[-1]["node_type"] == kind
            ):
                stack[-1]["heading_text"] = _text(f"{stack[-1]['heading_text']} {element['text']}")
                stack[-1]["source_element_indexes"].append(element["index"])
                continue
            while stack and _RANKS[stack[-1]["node_type"]] >= _RANKS[kind]:
                stack.pop()
            parent = stack[-1] if stack else None
            node = {
                "node_candidate_id": _stable_id(
                    "provision-candidate",
                    document["document_id"],
                    document["artifact_id"],
                    document.get("content_sha256"),
                    element["index"],
                    kind,
                ),
                "document_id": document["document_id"],
                "document_candidate_id": document["document_candidate_id"],
                "identity_status": document.get("identity_status"),
                "parent_node_candidate_id": parent["node_candidate_id"] if parent else None,
                "node_type": kind,
                "label_raw": label,
                "heading_text": element["text"],
                "node_order": len(nodes) + 1,
                "structure_path": (parent["structure_path"] if parent else [])
                + [f"{kind}:{label or len(nodes) + 1}"],
                "artifact_id": document["artifact_id"],
                "source_content_sha256": document.get("content_sha256"),
                "source_locator": (
                    f"{document.get('content_locator')}.html_elements[{element['index']}]"
                ),
                "source_element_indexes": [element["index"]],
                "html_id": element["html_id"],
                "parser": source,
                "verification_status": "CANDIDATE",
                "direct_parts": [],
                "direct_element_indexes": [],
            }
            if kind in {"CLAUSE", "POINT"} and trailing:
                _append_content(node, trailing, element["index"])
            nodes.append(node)
            stack.append(node)
            continue

        if stack:
            _append_content(stack[-1], element["text"], element["index"])
        else:
            unattached += 1

    output = []
    for node in nodes:
        direct_content = _text(" ".join(node.pop("direct_parts")))
        direct_indexes = node.pop("direct_element_indexes")
        output.append(
            node
            | {
                "direct_content": direct_content,
                "direct_content_sha256": hashlib.sha256(direct_content.encode()).hexdigest()
                if direct_content
                else None,
                "direct_content_element_indexes": direct_indexes,
            }
        )
    status = (
        "PARSED_MIXED"
        if class_nodes and fallback_nodes
        else "PARSED_CLASSIFIED"
        if class_nodes
        else "PARSED_FALLBACK"
        if fallback_nodes
        else "NO_STRUCTURE"
    )
    return output, {
        "parse_status": status,
        "elements": len(parser.elements),
        "nodes": len(output),
        "unattached_elements": unattached,
        "corrupt_tail_start_element": corrupt_tail_start,
        "discarded_corrupt_tail_elements": (
            len(parser.elements) - corrupt_tail_start if corrupt_tail_start is not None else 0
        ),
    }


def parse_structure(
    catalog_path: str | Path,
    manifest_path: str | Path,
    identity_dir: str | Path,
    output_dir: str | Path,
) -> dict:
    """Trích ứng viên cấu trúc mà không khẳng định định danh hoặc hiệu lực pháp lý."""

    catalog, catalog_sha256 = load_catalog(catalog_path)
    identity_dir = Path(identity_dir)
    identity_run, documents = _identity_documents(identity_dir, catalog_sha256)
    manifest_path = Path(manifest_path)
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if manifest.get("snapshot_cutoff") != catalog["snapshot_cutoff"]:
        raise StructureParsingError("catalog and manifest snapshot_cutoff differ")
    records = {
        record["artifact_id"]: record
        for _, record in _verified_artifacts(catalog, manifest, catalog_sha256)
    }

    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    names = ("document_parse_status.jsonl", "structure_candidates.jsonl")
    temporary_paths: dict[str, Path] = {}
    files = {}
    counts = {
        "documents": len(documents),
        "documents_with_embedded_fulltext": 0,
        "documents_parsed": 0,
        "documents_without_structure": 0,
        "documents_without_embedded_fulltext": 0,
        "structure_candidates": 0,
    }
    started_at = _utc_now()
    structure_run_id = str(uuid.uuid4())

    try:
        for name in names:
            file = tempfile.NamedTemporaryFile(  # noqa: SIM115 - được đóng trong khối finally
                "w", encoding="utf-8", dir=output_dir, delete=False
            )
            files[name] = file
            temporary_paths[name] = Path(file.name)

        for document in documents:
            if not document.get("has_embedded_fulltext"):
                counts["documents_without_embedded_fulltext"] += 1
                _write_line(
                    files["document_parse_status.jsonl"],
                    {
                        "document_id": document["document_id"],
                        "document_candidate_id": document["document_candidate_id"],
                        "artifact_id": document["artifact_id"],
                        "parse_status": "NO_EMBEDDED_FULLTEXT",
                        "verification_status": "CANDIDATE",
                    },
                )
                continue
            record = records.get(document["artifact_id"])
            if not record:
                raise StructureParsingError(
                    f"verified VBPL artifact is missing: {document['artifact_id']}"
                )
            payload = json.loads(Path(record["storage_path"]).read_text(encoding="utf-8"))
            content = ((payload.get("data") or {}).get("documentContent") or {}).get("content")
            if not isinstance(content, str) or not content.strip():
                raise StructureParsingError(
                    f"embedded fulltext changed or is missing: {document['artifact_id']}"
                )
            if hashlib.sha256(content.encode()).hexdigest() != document.get("content_sha256"):
                raise StructureParsingError(
                    f"embedded fulltext hash differs: {document['artifact_id']}"
                )
            nodes, detail = _parse_html(document, content)
            counts["documents_with_embedded_fulltext"] += 1
            if nodes:
                counts["documents_parsed"] += 1
            else:
                counts["documents_without_structure"] += 1
            counts["structure_candidates"] += len(nodes)
            _write_line(
                files["document_parse_status.jsonl"],
                {
                    "document_id": document["document_id"],
                    "document_candidate_id": document["document_candidate_id"],
                    "artifact_id": document["artifact_id"],
                    "source_content_sha256": document.get("content_sha256"),
                    "verification_status": "CANDIDATE",
                }
                | detail,
            )
            for node in nodes:
                _write_line(files["structure_candidates.jsonl"], node)

        for file in files.values():
            file.flush()
            os.fsync(file.fileno())
            file.close()
        files.clear()
        for name, temporary_path in temporary_paths.items():
            temporary_path.replace(output_dir / name)
    finally:
        for file in files.values():
            file.close()
        for path in temporary_paths.values():
            if path.exists():
                path.unlink()

    output_sha256 = {name: _sha256(output_dir / name) for name in names}
    run = {
        "schema_version": 1,
        "structure_run_id": structure_run_id,
        "snapshot_cutoff": catalog["snapshot_cutoff"],
        "catalog_path": Path(catalog_path).as_posix(),
        "catalog_sha256": catalog_sha256,
        "manifest_path": manifest_path.as_posix(),
        "identity_dir": identity_dir.as_posix(),
        "input_identity_run_id": identity_run.get("identity_run_id"),
        "input_identity_documents_sha256": identity_run["output_sha256"]["documents.jsonl"],
        "started_at": started_at,
        "ended_at": _utc_now(),
        "status": "SUCCEEDED",
        "counts": counts,
        "output_sha256": output_sha256,
    }
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=output_dir, delete=False) as file:
        json.dump(run, file, ensure_ascii=False, indent=2)
        file.write("\n")
        file.flush()
        os.fsync(file.fileno())
        temporary_run = Path(file.name)
    temporary_run.replace(output_dir / "run.json")
    return run


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("catalog")
    parser.add_argument("manifest")
    parser.add_argument("identity_dir")
    parser.add_argument("output_dir")
    args = parser.parse_args(argv)
    try:
        result = parse_structure(args.catalog, args.manifest, args.identity_dir, args.output_dir)
    except (OSError, ValueError) as error:
        parser.exit(1, f"error: {error}\n")
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
