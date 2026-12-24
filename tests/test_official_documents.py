import gzip
import json

from labor_law_rag.official.corpus.documents import build


def _shard(tmp, name, rows, docs):
    folder = tmp / name
    (folder / "archive").mkdir(parents=True)
    (folder / "ledger.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
    for doc_id, data in docs.items():
        (folder / "archive" / f"{doc_id}.json.gz").write_bytes(
            gzip.compress(json.dumps({"data": data}).encode())
        )
    return folder


def test_build_merges_shards_prefers_non_failed_and_reports_missing(tmp_path):
    data = {
        "docNum": "1/2020/NĐ-CP",
        "effFrom": "2020-01-01T00:00:00",
        "effStatus": {"code": "CHL"},
        "documentMajors": [{"name": "Lao động"}],
        "hasContent": True,
        "references": [{"referenceType": 10, "targetDocument": {"id": "2", "docNum": "2/2019"}}],
    }
    s0 = _shard(
        tmp_path,
        "s0",
        [
            {"id": "a", "status": "FAILED"},
            {"id": "a", "status": "FOUND", "sha256": "x"},
            {"id": "b", "status": "NOT_FOUND"},
        ],
        {"a": data},
    )
    summary = build([s0], tmp_path / "out", expected_ids=["a", "b", "c"])
    assert summary["status"] == {"FOUND": 1, "NOT_FOUND": 1}
    assert summary["ids_without_final_row_count"] == 1
    assert summary["relation_type"] == {"AMENDS": 1} and summary["major"] == {"Lao động": 1}
    doc = json.loads((tmp_path / "out" / "documents.jsonl").read_text())
    assert doc["id"] == "a" and doc["valid_from"] == "2020-01-01" and doc["end_known"] is True


def test_has_text_falls_back_to_html_when_flag_is_wrong():
    from labor_law_rag.official.corpus.documents import has_text

    body = "<html><body><p>" + "Điều 1. Nội dung quy định. " * 40 + "</p></body></html>"
    assert has_text({"hasContent": True})
    assert has_text({"hasContent": False, "documentContent": {"content": body}})
    assert not has_text(
        {"hasContent": False, "documentContent": {"content": "<html><body></body></html>"}}
    )
    assert not has_text({"hasContent": False})
