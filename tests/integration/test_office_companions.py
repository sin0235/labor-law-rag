import hashlib
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from scripts.acquisition import convert_office_companions as conversion


def _fixture(tmp_path, monkeypatch):
    records = []
    for source_id, number, suffix, body in (
        ("78399", "82-2008-tt-btc", "doc", bytes.fromhex("d0cf11e0a1b11ae1") + b"official"),
        ("2693", "58-tc-hcsn", "rtf", b"{\\rtf1 official}"),
    ):
        path = tmp_path / "data/raw/chinhphu/2026-09-04" / f"{number}.{suffix}"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(body)
        records.append(
            {
                "artifact_id": f"raw-{source_id}",
                "artifact_key": f"chinhphu-{number}-{suffix}",
                "source": "chinhphu",
                "source_id": source_id,
                "document_key": "82/2008/TT-BTC" if suffix == "doc" else "58-TC/HCSN",
                "catalog_stage": "EXPANDED",
                "selection_verification_status": "VERIFIED",
                "role": "official_companion_fulltext",
                "source_url": f"https://datafiles.chinhphu.vn/{number}.{suffix}",
                "resolved_url": f"https://datafiles.chinhphu.vn/{number}.{suffix}",
                "locator": f"https://vanban.chinhphu.vn/?docid={source_id}",
                "retrieved_at": "2026-09-04T01:02:03+00:00",
                "http_status": 200,
                "media_type": "application/msword" if suffix == "doc" else "text/rtf",
                "storage_path": path.relative_to(tmp_path).as_posix(),
                "sha256": hashlib.sha256(body).hexdigest(),
                "byte_size": len(body),
                "validation": {"status": "PASSED"},
                "quality_status": "PASSED",
            }
        )
    manifest = {
        "schema_version": 3,
        "status": "SUCCEEDED",
        "snapshot_cutoff": "2026-09-04",
        "catalog_sha256": "a" * 64,
        "active_catalog_sha256": "a" * 64,
        "timezone": "Asia/Ho_Chi_Minh",
        "processing_runs": [],
        "fetch_runs": [],
        "artifacts": records,
    }
    manifest_path = tmp_path / "data/manifests/expand/augmented/official_sources_2026-09-04.json"
    manifest_path.parent.mkdir(parents=True)
    manifest_path.write_text(json.dumps(manifest))
    # Bản cũ giúp test chạy tới hành vi ghi PDF của script trước khi sửa.
    old_manifest = tmp_path / "data/manifests/official_sources_2026-09-04.json"
    old_manifest.write_text(json.dumps(manifest))
    scope = tmp_path / "configs/acquisition/labor_law_scope_2026-09-04.json"
    scope.parent.mkdir(parents=True)
    scope.write_text(json.dumps({"static_artifacts": [], "document_registry": []}))
    cache = tmp_path / ".cache/office_convert"
    cache.mkdir(parents=True)
    for name, record in zip(("80638_tt82btc.doc", "2693_tt58btc.rtf"), records):
        (cache / name).write_bytes((tmp_path / record["storage_path"]).read_bytes())

    subprocess_run = conversion.subprocess.run

    def fake_libreoffice(args, **kwargs):
        if args[0] != "libreoffice":
            return subprocess_run(args, **kwargs)
        if "--version" in args:
            return SimpleNamespace(stdout="LibreOffice test\n")
        source = Path(args[args.index("--outdir") - 1])
        output = Path(args[args.index("--outdir") + 1])
        suffix = ".txt" if args[args.index("--convert-to") + 1].startswith("txt") else ".pdf"
        (output / (source.stem + suffix)).write_bytes(
            "I- NỘI DUNG\n1. Quy định".encode() if suffix == ".txt" else b"%PDF-1.7\nconverted"
        )
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr(conversion.subprocess, "run", fake_libreoffice)
    return manifest_path, scope, records


def test_conversion_preserves_raw_and_records_real_derivation(tmp_path, monkeypatch):
    manifest_path, scope_path, originals = _fixture(tmp_path, monkeypatch)
    scope_before = scope_path.read_bytes()

    result = conversion.run_conversion(tmp_path)

    manifest = json.loads(manifest_path.read_text())
    derived = [r for r in manifest["artifacts"] if r.get("derivation")]
    assert len(derived) == 2
    assert scope_path.read_bytes() == scope_before
    for original, record in zip(originals, derived):
        assert original in manifest["artifacts"]
        assert (tmp_path / original["storage_path"]).is_file()
        assert record["storage_path"].startswith("data/interim/expand/2026-09-04/")
        assert record["derivation"]["source_artifact_id"] == original["artifact_id"]
        assert record["derivation"]["source_sha256"] == original["sha256"]
        assert record["retrieved_at"] == original["retrieved_at"]
        assert "http_status" not in record
        assert "reviewer" not in record
    receipt = json.loads(Path(result["provenance_file"]).read_text())
    assert receipt["source_manifest_sha256"]
    assert receipt["conversions"] == derived


def test_conversion_rejects_changed_raw_before_publishing(tmp_path, monkeypatch):
    manifest_path, _, originals = _fixture(tmp_path, monkeypatch)
    before = manifest_path.read_bytes()
    (tmp_path / originals[0]["storage_path"]).write_bytes(b"changed")

    with pytest.raises(ValueError, match="checksum"):
        conversion.run_conversion(tmp_path)

    assert manifest_path.read_bytes() == before


def test_conversion_processes_available_office_source_without_requiring_other_documents(
    tmp_path, monkeypatch
):
    manifest_path, _, originals = _fixture(tmp_path, monkeypatch)
    manifest = json.loads(manifest_path.read_text())
    manifest["artifacts"] = [originals[0]]
    manifest_path.write_text(json.dumps(manifest))
    result = conversion.run_conversion(tmp_path)
    assert len(result["conversions"]) == 1
    assert (
        result["conversions"][0]["derivation"]["source_artifact_id"] == originals[0]["artifact_id"]
    )


def test_conversion_binds_current_catalog_without_rewriting_original_acquisition(
    tmp_path, monkeypatch
):
    manifest_path, _, _ = _fixture(tmp_path, monkeypatch)
    manifest = json.loads(manifest_path.read_text())
    for record in manifest["artifacts"]:
        record["catalog_sha256"] = "b" * 64
    manifest_path.write_text(json.dumps(manifest))

    result = conversion.run_conversion(tmp_path)

    assert all(record["catalog_sha256"] == "a" * 64 for record in result["conversions"])
    originals = [
        record
        for record in json.loads(manifest_path.read_text())["artifacts"]
        if not record.get("derivation")
    ]
    assert all(record["catalog_sha256"] == "b" * 64 for record in originals)


def test_conversion_accepts_new_companion_and_preserves_previous_receipt(tmp_path, monkeypatch):
    manifest_path, _, originals = _fixture(tmp_path, monkeypatch)
    manifest = json.loads(manifest_path.read_text())
    manifest["artifacts"] = [
        originals[0] | {"artifact_key": "chinhphu-06-2008-tt-bldtbxh-original-doc"}
    ]
    manifest_path.write_text(json.dumps(manifest))
    old = tmp_path / "data/interim/expand/2026-09-04/office_companions/run.json"
    old.parent.mkdir(parents=True)
    old.write_text("previous receipt")
    result = conversion.run_conversion(tmp_path, manifest_path=manifest_path)
    assert len(result["conversions"]) == 1
    assert old.read_text() == "previous receipt"
    assert (
        result["conversions"][0]["derivation"]["source_artifact_id"] == originals[0]["artifact_id"]
    )


@pytest.mark.parametrize(
    "plain_text, expected_text",
    [
        ("§iÒu 77. Quy ®Þnh.", "Điều 77. Quy định."),
        ("Điều 77. Quy định.", "Điều 77. Quy định."),
    ],
)
def test_tcvn3_rtf_is_detected_by_source_font_and_text_not_document_key(
    tmp_path, monkeypatch, plain_text, expected_text
):
    manifest_path, _, originals = _fixture(tmp_path, monkeypatch)
    original = originals[1] | {"artifact_key": "chinhphu-60-2003-nd-cp-original-rtf"}
    source = tmp_path / original["storage_path"]
    source.write_bytes(b"{\\rtf1 {\\fonttbl .VnTime;}}")
    original.update(
        sha256=hashlib.sha256(source.read_bytes()).hexdigest(), byte_size=source.stat().st_size
    )
    manifest = json.loads(manifest_path.read_text())
    manifest["artifacts"] = [original]
    manifest_path.write_text(json.dumps(manifest))
    previous = conversion.subprocess.run
    captured = []

    def fake_libreoffice(args, **kwargs):
        result = previous(args, **kwargs)
        if args[0] == "libreoffice" and "--convert-to" in args:
            source = Path(args[args.index("--outdir") - 1])
            output = Path(args[args.index("--outdir") + 1])
            if args[args.index("--convert-to") + 1] == "fodt":
                font = ".VnTime" if "§" in plain_text else "Liberation Serif"
                (output / (source.stem + ".fodt")).write_text(
                    '<office:document xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0" '
                    'xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0" '
                    'xmlns:style="urn:oasis:names:tc:opendocument:xmlns:style:1.0" '
                    'xmlns:fo="urn:oasis:names:tc:opendocument:xmlns:xsl-fo-compatible:1.0">'
                    '<style:style style:name="P"><style:text-properties '
                    f'fo:font-family="{font}"/></style:style><office:body>'
                    f'<text:p text:style-name="P">{plain_text}</text:p>'
                    "</office:body></office:document>"
                )
            elif source.suffix == ".fodt":
                captured.append(source.read_text())
        return result

    monkeypatch.setattr(conversion.subprocess, "run", fake_libreoffice)
    result = conversion.run_conversion(tmp_path, manifest_path=manifest_path)
    assert result["conversions"][0]["derivation"]["method"] == (
        "TCVN3_FODT_TO_UNICODE_LIBREOFFICE_HEADLESS_CONVERSION"
    )
    assert source.read_bytes() == b"{\\rtf1 {\\fonttbl .VnTime;}}"
    assert len(captured) == 1 and expected_text in captured[0]


def test_fodt_conversion_preserves_bold_fields_and_unicode_runs(tmp_path):
    path = tmp_path / "source.fodt"
    path.write_text("""<office:document
        xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0"
        xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0"
        xmlns:style="urn:oasis:names:tc:opendocument:xmlns:style:1.0"
        xmlns:fo="urn:oasis:names:tc:opendocument:xmlns:xsl-fo-compatible:1.0"
        xmlns:field="urn:openoffice:names:experimental:ooo-ms-interop:xmlns:field:1.0">
        <style:style style:name="Standard"><style:text-properties
          style:font-name=".VnTime" fo:font-family=".VnTime"/></style:style>
        <style:style style:name="P" style:parent-style-name="Standard"/>
        <style:style style:name="B"><style:text-properties fo:font-weight="bold"/></style:style>
        <style:style style:name="H"><style:text-properties style:font-name=".VnTimeH"/></style:style>
        <style:style style:name="U"><style:text-properties style:font-name="Liberation Serif"/></style:style>
        <office:body><text:p text:style-name="P"><text:span text:style-name="B">§iÒu 77.</text:span>
          <text:span text:style-name="H">nghÞ ®Þnh</text:span>
          <text:span text:style-name="U">Có hiệu lực</text:span>
          <field:fieldmark><field:param field:name="Dropdown_ListEntry" field:value="N§-CP"/>
          <field:param field:name="Dropdown_Selected" field:value="1"/></field:fieldmark>
        </text:p></office:body></office:document>""")
    conversion.convert_tcvn3_fodt(path)
    text = path.read_text()
    assert "Điều 77." in text and "NGHỊ ĐỊNH" in text and "Có hiệu lực" in text
    assert 'field:value="NĐ-CP"' in text and 'field:value="1"' in text
    assert 'fo:font-weight="bold"' in text and 'fo:font-family="Liberation Serif"' in text
