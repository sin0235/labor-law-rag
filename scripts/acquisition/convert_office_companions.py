"""Chuyển đổi tệp .doc và .rtf từ nguồn chính thức sang PDF kèm lưu vết provenance."""

import argparse
import hashlib
import json
import os
import re
import subprocess
import tempfile
import uuid
from datetime import UTC, datetime
from pathlib import Path
from xml.dom import minidom

from labor_law_rag.ingestion.acquire import _git_state, _load_manifest, _write_manifest

TCVN3 = [
    "Aµ",
    "A¸",
    "¢",
    "A·",
    "EÌ",
    "EÐ",
    "£",
    "I×",
    "IÝ",
    "Oß",
    "Oã",
    "¤",
    "Oâ",
    "Uï",
    "Uó",
    "Yý",
    "µ",
    "¸",
    "©",
    "·",
    "Ì",
    "Ð",
    "ª",
    "×",
    "Ý",
    "ß",
    "ã",
    "«",
    "â",
    "ï",
    "ó",
    "ý",
    "¡",
    "¨",
    "§",
    "®",
    "IÜ",
    "Ü",
    "Uò",
    "ò",
    "¥",
    "¬",
    "¦",
    "\xad",
    "A¹",
    "¹",
    "A¶",
    "¶",
    "¢Ê",
    "Ê",
    "¢Ç",
    "Ç",
    "¢È",
    "È",
    "¢É",
    "É",
    "¢Ë",
    "Ë",
    "¡¾",
    "¾",
    "¡»",
    "»",
    "¡¼",
    "¼",
    "¡½",
    "½",
    "¡Æ",
    "Æ",
    "EÑ",
    "Ñ",
    "EÎ",
    "Î",
    "EÏ",
    "Ï",
    "£Õ",
    "Õ",
    "£Ò",
    "Ò",
    "£Ó",
    "Ó",
    "£Ô",
    "Ô",
    "£Ö",
    "Ö",
    "IØ",
    "Ø",
    "IÞ",
    "Þ",
    "Oä",
    "ä",
    "Oá",
    "á",
    "¤è",
    "è",
    "¤å",
    "å",
    "¤æ",
    "æ",
    "¤ç",
    "ç",
    "¤é",
    "é",
    "¥í",
    "í",
    "¥ê",
    "ê",
    "¥ë",
    "ë",
    "¥ì",
    "ì",
    "¥î",
    "î",
    "Uô",
    "ô",
    "Uñ",
    "ñ",
    "¦ø",
    "ø",
    "¦õ",
    "õ",
    "¦ö",
    "ö",
    "¦÷",
    "÷",
    "¦ù",
    "ù",
    "Yú",
    "ú",
    "Yþ",
    "þ",
    "Yû",
    "û",
    "Yü",
    "ü",
]

UNICODE = [
    "À",
    "Á",
    "Â",
    "Ã",
    "È",
    "É",
    "Ê",
    "Ì",
    "Í",
    "Ò",
    "Ó",
    "Ô",
    "Õ",
    "Ù",
    "Ú",
    "Ý",
    "à",
    "á",
    "â",
    "ã",
    "è",
    "é",
    "ê",
    "ì",
    "í",
    "ò",
    "ó",
    "ô",
    "õ",
    "ù",
    "ú",
    "ý",
    "Ă",
    "ă",
    "Đ",
    "đ",
    "Ĩ",
    "ĩ",
    "Ũ",
    "ũ",
    "Ơ",
    "ơ",
    "Ư",
    "ư",
    "Ạ",
    "ạ",
    "Ả",
    "ả",
    "Ấ",
    "ấ",
    "Ầ",
    "ầ",
    "Ẩ",
    "ẩ",
    "Ẫ",
    "ẫ",
    "Ậ",
    "ậ",
    "Ắ",
    "ắ",
    "Ằ",
    "ằ",
    "Ẳ",
    "ẳ",
    "Ẵ",
    "ẵ",
    "Ặ",
    "ặ",
    "Ẹ",
    "ẹ",
    "Ẻ",
    "ẻ",
    "Ẽ",
    "ẽ",
    "Ế",
    "ế",
    "Ề",
    "ề",
    "Ể",
    "ể",
    "Ễ",
    "ễ",
    "Ệ",
    "ệ",
    "Ỉ",
    "ỉ",
    "Ị",
    "ị",
    "Ọ",
    "ọ",
    "Ỏ",
    "ỏ",
    "Ố",
    "ố",
    "Ồ",
    "ồ",
    "Ổ",
    "ổ",
    "Ỗ",
    "ỗ",
    "Ộ",
    "ộ",
    "Ớ",
    "ớ",
    "Ờ",
    "ờ",
    "Ở",
    "ở",
    "Ỡ",
    "ỡ",
    "Ợ",
    "ợ",
    "Ụ",
    "ụ",
    "Ủ",
    "ủ",
    "Ứ",
    "ứ",
    "Ừ",
    "ừ",
    "Ử",
    "ử",
    "Ữ",
    "ữ",
    "Ự",
    "ự",
    "Ỳ",
    "ỳ",
    "Ỵ",
    "ỵ",
    "Ỷ",
    "ỷ",
    "Ỹ",
    "ỹ",
]

_MAPPING = dict(zip(TCVN3, UNICODE))
_TCVN_PATTERN = re.compile(
    "|".join(re.escape(k) for k in sorted(_MAPPING.keys(), key=len, reverse=True))
)


def tcvn3_to_unicode(text: str) -> str:
    """Chuyển đổi xâu ký tự TCVN3 sang Unicode dựng sẵn."""
    return _TCVN_PATTERN.sub(lambda m: _MAPPING[m.group(0)], text)


def convert_tcvn3_fodt(path: Path) -> None:
    """Đổi bảng mã theo font từng run, giữ style và giá trị trường của bản Office."""
    document = minidom.parse(str(path))
    style_ns = "urn:oasis:names:tc:opendocument:xmlns:style:1.0"
    text_ns = "urn:oasis:names:tc:opendocument:xmlns:text:1.0"
    fo_ns = "urn:oasis:names:tc:opendocument:xmlns:xsl-fo-compatible:1.0"
    styles = {
        node.getAttributeNS(style_ns, "name"): node
        for node in document.getElementsByTagNameNS(style_ns, "style")
    }

    def font_for_style(name, visited=None):
        visited = set() if visited is None else visited
        if name not in styles or name in visited:
            return None
        visited.add(name)
        style = styles[name]
        properties = style.getElementsByTagNameNS(style_ns, "text-properties")
        if properties:
            font = properties[0].getAttributeNS(style_ns, "font-name") or properties[
                0
            ].getAttributeNS(fo_ns, "font-family")
            if font:
                return font.strip("'\"")
        return font_for_style(style.getAttributeNS(style_ns, "parent-style-name"), visited)

    def convert(value, font):
        if not font or not re.match(r"\.?Vn", font):
            return value
        value = tcvn3_to_unicode(value)
        return value.upper() if font.endswith("H") else value

    def walk(node, inherited_font=None):
        font = inherited_font
        if node.nodeType == node.ELEMENT_NODE:
            font = font_for_style(node.getAttributeNS(text_ns, "style-name")) or font
            if node.localName == "param" and node.getAttributeNS(node.namespaceURI, "name") == (
                "Dropdown_ListEntry"
            ):
                node.setAttributeNS(
                    node.namespaceURI,
                    node.prefix + ":value",
                    convert(node.getAttributeNS(node.namespaceURI, "value"), font),
                )
        elif node.nodeType == node.TEXT_NODE:
            node.data = convert(node.data, font)
        for child in node.childNodes:
            walk(child, font)

    walk(document)
    # Font Unicode thay font glyph cũ; các thuộc tính bold, cỡ chữ và bố cục giữ nguyên.
    for node in document.getElementsByTagName("*"):
        for namespace in (fo_ns, "urn:oasis:names:tc:opendocument:xmlns:svg-compatible:1.0"):
            if re.match(r"['\"]?\.?Vn", node.getAttributeNS(namespace, "font-family")):
                attribute = node.getAttributeNodeNS(namespace, "font-family")
                if attribute is not None:
                    attribute.value = "Liberation Serif"
    path.write_text(document.toxml(), encoding="utf-8")


def file_sha256(path: Path) -> str:
    """Tính mã băm SHA-256 của tệp."""
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def run_conversion(
    project_root: Path,
    snapshot_cutoff: str = "2026-09-04",
    *,
    manifest_path: Path | None = None,
) -> dict:
    """Chuẩn hóa raw Office đã thu thập; ghi PDF dẫn xuất và receipt cùng output."""
    project_root = Path(project_root).resolve()
    explicit_manifest = manifest_path is not None
    manifest_path = manifest_path or (
        project_root
        / "data/manifests/expand/augmented"
        / f"official_sources_{snapshot_cutoff}.json"
    )
    manifest = _load_manifest(manifest_path, snapshot_cutoff)
    source_manifest_sha256 = file_sha256(manifest_path)
    output_dir = project_root / "data/interim/expand" / snapshot_cutoff / "office_companions"
    if explicit_manifest:
        output_dir /= source_manifest_sha256[:12]
    sources = []
    for source in manifest["artifacts"]:
        path = project_root / source["storage_path"]
        if source.get("derivation") or path.suffix.lower() not in {".doc", ".rtf"}:
            continue
        if source.get("quality_status") != "PASSED":
            raise ValueError(
                f"original raw source must be acquired first: {source['artifact_key']}"
            )
        if file_sha256(path) != source["sha256"] or path.stat().st_size != source["byte_size"]:
            raise ValueError(
                f"original raw checksum or byte_size mismatch: {source['artifact_key']}"
            )
        sources.append((source, path))

    tool_version = (
        subprocess.run(
            ["libreoffice", "--version"], check=True, capture_output=True, text=True
        ).stdout.strip()
        if sources
        else None
    )
    output_dir.mkdir(parents=True, exist_ok=True)
    derived = []
    with tempfile.TemporaryDirectory(prefix=".convert-", dir=output_dir) as directory:
        work_dir = Path(directory)
        for source, source_path in sources:
            method = "LIBREOFFICE_HEADLESS_CONVERSION"
            conversion_input = source_path
            legacy_58 = source["artifact_key"] == "chinhphu-58-tc-hcsn-rtf"
            tcvn3_font = source_path.suffix.lower() == ".rtf" and b".Vn" in source_path.read_bytes()
            if tcvn3_font and not legacy_58:
                subprocess.run(
                    [
                        "libreoffice",
                        "--headless",
                        "--convert-to",
                        "fodt",
                        str(source_path),
                        "--outdir",
                        str(work_dir),
                    ],
                    check=True,
                )
                conversion_input = work_dir / f"{source_path.stem}.fodt"
                convert_tcvn3_fodt(conversion_input)
                method = "TCVN3_FODT_TO_UNICODE_LIBREOFFICE_HEADLESS_CONVERSION"
            elif legacy_58:
                subprocess.run(
                    [
                        "libreoffice",
                        "--headless",
                        "--convert-to",
                        "txt:Text",
                        str(source_path),
                        "--outdir",
                        str(work_dir),
                    ],
                    check=True,
                )
                text = (work_dir / f"{source_path.stem}.txt").read_text(encoding="utf-8")
                # Font cũ có thể chỉ nằm trong style không dùng; kiểm chữ trước khi chuyển mã.
                if legacy_58 or re.search(r"(?:§iÒu|®iÒu|chÝnh|CH.?¬NG)", text, re.IGNORECASE):
                    text = tcvn3_to_unicode(text)
                    lines = [line.strip() for line in text.splitlines()]
                    text = "\n".join(
                        line.upper() if re.match(r"^[IVXLCDM]+\s*[-.]", line) else line
                        for line in lines
                    )
                    conversion_input = work_dir / "unicode.txt"
                    conversion_input.write_text(text, encoding="utf-8")
                    method = "TCVN3_TO_UNICODE_LIBREOFFICE_HEADLESS_CONVERSION"
            subprocess.run(
                [
                    "libreoffice",
                    "--headless",
                    "--convert-to",
                    "pdf:writer_pdf_Export",
                    str(conversion_input),
                    "--outdir",
                    str(work_dir),
                ],
                check=True,
            )
            pdf = work_dir / f"{conversion_input.stem}.pdf"
            with pdf.open("rb") as file:
                if file.read(5) != b"%PDF-":
                    raise ValueError(f"conversion did not produce a PDF: {source['artifact_key']}")
            digest = file_sha256(pdf)
            key = source["artifact_key"].rsplit("-", 1)[0] + "-pdf"
            destination = output_dir / f"{key}__{digest[:12]}.pdf"
            if destination.exists():
                if file_sha256(destination) != digest:
                    raise ValueError(f"existing derived PDF checksum mismatch: {destination}")
            else:
                pdf.replace(destination)
            record = {
                field: value
                for field, value in source.items()
                if field not in {"http_status", "http_metadata", "run_id", "artifact_spec_sha256"}
            }
            record.update(
                {
                    "artifact_id": str(
                        uuid.uuid5(uuid.NAMESPACE_URL, source["artifact_id"] + digest)
                    ),
                    "artifact_key": key,
                    "role": "derived_companion_fulltext",
                    "catalog_sha256": manifest["active_catalog_sha256"],
                    "media_type": "application/pdf",
                    "storage_path": destination.relative_to(project_root).as_posix(),
                    "sha256": digest,
                    "byte_size": destination.stat().st_size,
                    "derivation": {
                        "source_artifact_id": source["artifact_id"],
                        "source_sha256": source["sha256"],
                        "method": method,
                        "tool_version": tool_version,
                    },
                }
            )
            derived.append(record)

    code_commit, code_dirty = _git_state()
    receipt = {
        "schema_version": 1,
        "snapshot_cutoff": snapshot_cutoff,
        "status": "SUCCEEDED",
        "generated_at": datetime.now(UTC).isoformat(),
        "source_manifest_sha256": source_manifest_sha256,
        "source_manifest_path": str(manifest_path),
        "converter_sha256": file_sha256(Path(__file__)),
        "code_commit": code_commit,
        "code_dirty": code_dirty,
        "conversions": derived,
    }
    receipt_path = output_dir / "run.json"
    temporary_path = None
    try:
        with tempfile.NamedTemporaryFile(
            "w", dir=output_dir, encoding="utf-8", delete=False
        ) as file:
            temporary_path = Path(file.name)
            json.dump(receipt, file, ensure_ascii=False, indent=2)
            file.write("\n")
            file.flush()
            os.fsync(file.fileno())
        temporary_path.replace(receipt_path)
    finally:
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)
    derived_keys = {record["artifact_key"] for record in derived}
    manifest["artifacts"] = [
        record for record in manifest["artifacts"] if record["artifact_key"] not in derived_keys
    ] + derived
    _write_manifest(manifest_path, manifest)
    return {"status": "SUCCEEDED", "conversions": derived, "provenance_file": str(receipt_path)}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path)
    parser.add_argument("--snapshot-cutoff", default="2026-09-04")
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[2]
    res = run_conversion(root, args.snapshot_cutoff, manifest_path=args.manifest)
    print(json.dumps(res, indent=2, ensure_ascii=False))
