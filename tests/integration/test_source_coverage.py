import hashlib
import json
from zipfile import ZipFile

from labor_law_rag.cross_document.source_coverage import _TOPICS, build_source_coverage


def _source(host):
    return {
        "source_url": f"https://{host}/",
        "access": "public_ungated",
        "license": "not_declared",
        "revision": None,
        "limitations": ["Test source."],
        "allowed_hosts": [host],
    }


def _record(key, source, path, document_key=None):
    return {
        "artifact_key": key,
        "source": source,
        "document_key": document_key,
        "quality_status": "PASSED",
        "storage_path": path.as_posix(),
        "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
    }


def test_source_coverage_prefers_phapdien_then_exact_official_fallback(tmp_path):
    phapdien_zip = tmp_path / "phapdien.zip"
    with ZipFile(phapdien_zip, "w") as archive:
        for index, (code, title) in enumerate(_TOPICS.items()):
            citation = ""
            if code == "20.2":
                citation = (
                    "<p class='pGhiChu'><a href='https://vbpl.vn/TW/Pages/"
                    "vbpq-toanvan.aspx?ItemID=10'>Bộ luật số 45/2019/QH14</a></p>"
                )
            archive.writestr(
                f"demuc/{index}.html", f"<h3>Đề mục {code}<br />{title}</h3>{citation}"
            )

    congbao_pdf = tmp_path / "congbao.pdf"
    congbao_pdf.write_bytes(b"%PDF-official")
    ambiguous_pdf = tmp_path / "ambiguous.pdf"
    ambiguous_pdf.write_bytes(b"%PDF-ambiguous")
    phapluat_json = tmp_path / "phapluat.json"
    phapluat_json.write_text('{"success":true,"data":{"docGUId":"20"}}', encoding="utf-8")

    vbpl = [
        {
            "artifact_key": f"vbpl-{document_id}-record",
            "source": "vbpl",
            "document_key": number,
            "selection_reason": reason,
            "selection_verification_status": "CANDIDATE",
            "url": f"https://vbpl.test/api/doc/{document_id}",
        }
        for document_id, number, reason in (
            ("10", "45/2019/QH14", "required_seed"),
            ("20", "74/2014/QH13", "required_seed"),
            ("21", "74/2014/QH13", "relation_candidate"),
            ("30", "158/2025/NĐ-CP", "scope_metadata"),
        )
    ]
    primary = {
        "schema_version": 1,
        "snapshot_cutoff": "2026-08-04",
        "sources": {
            "vbpl": _source("vbpl.test"),
            "phapdien": _source("phapdien.test"),
            "congbao": _source("congbao.test"),
        },
        "artifacts": vbpl
        + [
            {
                "artifact_key": "phapdien-snapshot",
                "source": "phapdien",
                "url": "https://phapdien.test/snapshot.zip",
            },
            {
                "artifact_key": "congbao-158",
                "source": "congbao",
                "document_key": "158/2025/NĐ-CP",
                "url": "https://congbao.test/158.pdf",
            },
            {
                "artifact_key": "congbao-74",
                "source": "congbao",
                "document_key": "74/2014/QH13",
                "url": "https://congbao.test/74.pdf",
            },
        ],
    }
    primary_path = tmp_path / "primary.json"
    primary_path.write_text(json.dumps(primary), encoding="utf-8")
    primary_manifest = tmp_path / "primary-manifest.json"
    primary_manifest.write_text(
        json.dumps(
            {
                "snapshot_cutoff": "2026-08-04",
                "artifacts": [
                    _record("phapdien-snapshot", "phapdien", phapdien_zip),
                    _record("congbao-158", "congbao", congbao_pdf, "158/2025/NĐ-CP"),
                    _record("congbao-74", "congbao", ambiguous_pdf, "74/2014/QH13"),
                ],
            }
        ),
        encoding="utf-8",
    )

    supplemental = {
        "schema_version": 1,
        "snapshot_cutoff": "2026-08-04",
        "sources": {"phapluat": _source("phapluat.test")},
        "artifacts": [
            {
                "artifact_key": "phapluat-20",
                "source": "phapluat",
                "document_key": "74/2014/QH13",
                "url": "https://phapluat.test/detail?docGUId=20&tabName=tomtat",
            }
        ],
    }
    supplemental_path = tmp_path / "supplemental.json"
    supplemental_path.write_text(json.dumps(supplemental), encoding="utf-8")
    supplemental_manifest = tmp_path / "supplemental-manifest.json"
    supplemental_manifest.write_text(
        json.dumps(
            {
                "snapshot_cutoff": "2026-08-04",
                "artifacts": [_record("phapluat-20", "phapluat", phapluat_json, "74/2014/QH13")],
            }
        ),
        encoding="utf-8",
    )

    output_dir = tmp_path / "output"
    report = build_source_coverage(
        primary_path,
        primary_manifest,
        output_dir,
        supplemental_catalog_path=supplemental_path,
        supplemental_manifest_path=supplemental_manifest,
    )
    rows = {
        row["document_id"]: row
        for row in map(
            json.loads, (output_dir / "document_source_coverage.jsonl").read_text().splitlines()
        )
    }

    assert rows["10"]["source_coverage_status"] == "DIRECT_OFFICIAL_CORROBORATION"
    assert rows["20"]["source_coverage_status"] == "OFFICIAL_FALLBACK_ONLY"
    assert rows["21"]["source_coverage_status"] == "UNRESOLVED"
    assert rows["30"]["source_coverage_status"] == "DIRECT_OFFICIAL_CORROBORATION"
    assert all(not row["normative_gold_eligible"] for row in rows.values())
    assert report["coverage_status_counts"] == {
        "DIRECT_OFFICIAL_CORROBORATION": 2,
        "OFFICIAL_FALLBACK_ONLY": 1,
        "UNRESOLVED": 1,
    }
    assert report["ambiguous_secondary_artifacts"] == ["congbao-74"]
    assert report["selection_coverage_status"] == "PRIORITY_SCOPE_FULLY_SOURCE_BACKED"
    assert report["priority_scope_artifacts"] == 3
    assert report["priority_scope_unresolved"] == 0
    fallback_catalog = json.loads((output_dir / "official_fallback_catalog.json").read_text())
    assert [item["artifact_key"] for item in fallback_catalog["artifacts"]] == ["phapluat-20"]
    assert (
        sum(topic["source_status"] == "EMPTY_OFFICIAL_TOPIC" for topic in report["phapdien_topics"])
        == 7
    )

    full_output_dir = tmp_path / "full-output"
    full_report = build_source_coverage(
        primary_path,
        primary_manifest,
        full_output_dir,
        supplemental_catalog_path=supplemental_path,
        supplemental_manifest_path=supplemental_manifest,
        include_relation_fallbacks=True,
    )
    full_catalog = json.loads((full_output_dir / "official_fallback_catalog.json").read_text())
    assert [item["artifact_key"] for item in full_catalog["artifacts"]] == [
        "phapluat-20",
        "phapluat-21-detail",
    ]
    assert full_report["include_relation_fallbacks"] is True
