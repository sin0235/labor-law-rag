"""Dựng ứng viên A3: phép biến đổi mẫu, chọn unit theo độ hạt/loại, đọc corpus và catalog."""

import json
import random

import pytest

from labor_law_rag.evaluation import nli_legal_candidates as cand


def test_segments_drop_heading_lead_in_and_list_items():
    text = (
        "Điều 5. Nghỉ hằng năm 1. Người lao động được nghỉ hằng năm 12 ngày làm việc trong điều kiện "
        "bình thường. 2. Hồ sơ gồm các giấy tờ sau đây: a) Đơn đề nghị của người lao động gửi cơ quan; "
        "b) Bản sao hợp đồng lao động đã giao kết."
    )
    assert cand.segments(text) == [
        "Người lao động được nghỉ hằng năm 12 ngày làm việc trong điều kiện bình thường."
    ]


def test_number_change_skips_dates_and_keeps_thousand_separators():
    res = cand.number_change(
        "Từ ngày 01 tháng 7 năm 2021, người lao động được nghỉ 12 ngày mỗi năm."
    )
    assert res is not None
    out, detail = res
    assert out.endswith("nghỉ 18 ngày mỗi năm.") and "ngày 01 tháng 7" in out
    assert detail == {"from": "12 ngày", "to": "18 ngày"}
    res2 = cand.number_change("Phạt tiền từ 2.000.000 đồng đến 5.000.000 đồng đối với hành vi này.")
    assert res2 is not None
    out, _ = res2
    assert out.startswith("Phạt tiền từ 3.000.000 đồng")
    assert cand.number_change("Theo quy định tại Điều 36 của Bộ luật này.") is None


def test_negation_skips_negated_and_procedural_modals():
    res = cand.negation(
        "Việc này được quy định tại Điều 3, người lao động không được nghỉ và phải báo."
    )
    assert res is not None
    out, _ = res
    assert out.endswith("và không phải báo.")
    res2 = cand.negation("Được hưởng trợ cấp thôi việc theo quy định.")
    assert res2 is not None
    out, _ = res2
    assert out == "Không được hưởng trợ cấp thôi việc theo quy định."
    assert cand.negation("Người lao động không được tự ý bỏ việc.") is None


def test_actor_swap_and_omit_exception():
    res = cand.actor_swap("Người sử dụng lao động phải trả lương cho người lao động.")
    assert res is not None
    out, _ = res
    assert out == "Người lao động phải trả lương cho người sử dụng lao động."
    assert cand.actor_swap("Cơ quan bảo hiểm xã hội giải quyết hồ sơ.") is None
    res2 = cand.omit_exception(
        "Thời gian thương lượng không được quá 90 ngày, trừ trường hợp các bên có thỏa thuận khác."
    )
    assert res2 is not None
    out, detail = res2
    assert out == "Thời gian thương lượng không được quá 90 ngày."
    assert detail == {"removed": "trừ trường hợp các bên có thỏa thuận khác"}
    res3 = cand.omit_exception(
        "Trừ trường hợp luật có quy định khác, người lao động được nghỉ việc riêng có hưởng lương."
    )
    assert res3 is not None
    out, _ = res3
    assert out == "Người lao động được nghỉ việc riêng có hưởng lương."


def _unit(uid, level, text, doc="10/2020/QH14", cluster="HDLD_LIFECYCLE"):
    return {
        "unit_id": uid,
        "source_entity_id": f"pv-{uid}",
        "text": text,
        "level": level,
        "clusters": [cluster],
        "citation": {
            "document_number": doc,
            "title": "Luật thử",
            "locator": f"{level}:{uid}",
            "version_id": f"pv-{uid}",
        },
    }


EXCEPTION_TEXT = "Người lao động được nghỉ 12 ngày mỗi năm, trừ trường hợp hai bên có thỏa thuận khác về ngày nghỉ."
PLAIN_TEXT = "Người sử dụng lao động phải trả lương đúng hạn cho người lao động hằng tháng."


def test_select_and_build_respect_granularity_quota_and_manual_paraphrase():
    units = [
        _unit("a1", "ARTICLE", EXCEPTION_TEXT),
        _unit("a2", "ARTICLE", PLAIN_TEXT + " " + PLAIN_TEXT.replace("hằng tháng", "mỗi kỳ")),
        _unit("c1", "CLAUSE", EXCEPTION_TEXT.replace("12", "14")),
        _unit("c2", "CLAUSE", PLAIN_TEXT, doc="20/2021/NĐ-CP"),
        _unit("p1", "POINT", PLAIN_TEXT.replace("đúng hạn", "đủ")),
        _unit("long", "ARTICLE", PLAIN_TEXT.replace("đúng hạn", "kịp thời")),
    ]
    tokens = {"a1": 600, "a2": 700, "c1": 40, "c2": 30, "p1": 20, "long": 5000}
    by_text = {u["text"]: tokens[u["unit_id"]] for u in units}
    picked = cand.select_units(
        units,
        by_text.__getitem__,
        quotas={"EXCEPTION": 1, "CUE": 0, "PLAIN": 1},
        rng=random.Random(0),
    )
    assert {u["unit_id"]: (u["granularity"], u["kind"]) for u in picked} == {
        "a1": ("ARTICLE_MULTI_WINDOW", "EXCEPTION"),
        "a2": ("ARTICLE_MULTI_WINDOW", "PLAIN"),
        "c1": ("CLAUSE", "EXCEPTION"),
        "c2": ("CLAUSE", "PLAIN"),
    }
    rows = cand.build_candidates(picked, units, random.Random(0))
    a1 = {r["candidate_type"]: r for r in rows if r["unit_id"] == "a1"}
    assert set(a1) == set(cand.CANDIDATE_TYPES)
    assert (
        a1["PARAPHRASE_SAME"]["hypothesis"] == ""
        and a1["PARAPHRASE_SAME"]["needs_manual_hypothesis"]
    )
    assert all(r["label"] is None and r["legal_risk"] is None for r in rows)
    # NOT_MENTIONED chỉ lấy câu từ Khoản của văn bản khác cùng cụm.
    mentioned = [r for r in rows if r["candidate_type"] == "NOT_MENTIONED"]
    assert mentioned and all(
        r["transform"]["from_citation"]["document_number"] != r["citation"]["document_number"]
        for r in mentioned
    )
    assert len({r["uid"] for r in rows}) == len(rows)


def test_select_rejects_bad_quotas():
    with pytest.raises(cand.CandidateError):
        cand.select_units([], len, quotas={"EXCEPTION": 1}, rng=random.Random(0))


def test_load_units_filters_eligible_core_and_dedups(tmp_path):
    catalog = tmp_path / "catalog.json"
    catalog.write_text(
        json.dumps(
            {
                "artifacts": [
                    {"artifact_key": "core", "domain_clusters": ["BHXH_HDLD"]},
                    {"artifact_key": "other", "domain_clusters": ["OUT_OF_SCOPE"]},
                ]
            }
        ),
        encoding="utf-8",
    )

    def meta(uid, key, eligible=True, number: str | None = "58/2014/QH13"):
        return {
            "unit_id": uid,
            "unit_type": "PROVISION_VERSION",
            "normative_retrieval_eligible": eligible,
            "provenance": {"artifact_key": key},
            "source_entity_id": f"pv-{uid}",
            "document": {"number": number, "title": "Luật BHXH"},
            "structure": {"path": ["ARTICLE:1", "CLAUSE:2"], "path_text": "ARTICLE:1 > CLAUSE:2"},
        }

    metadata = tmp_path / "metadata.jsonl"
    metadata.write_text(
        "\n".join(
            json.dumps(m)
            for m in (
                meta("u1", "core", number=None),
                meta("u2", "core"),
                meta("u3", "other"),
                meta("u4", "core", eligible=False),
            )
        ),
        encoding="utf-8",
    )
    units = tmp_path / "units.jsonl"
    units.write_text(
        "\n".join(
            json.dumps({"unit_id": uid, "text_raw": text})
            for uid, text in (
                ("u1", "Người lao động được hưởng chế độ."),
                ("u2", "người lao động  được hưởng chế độ."),
                ("u3", "Câu ngoài phạm vi."),
                ("u4", "Câu không eligible."),
            )
        ),
        encoding="utf-8",
    )
    (unit,) = cand.load_units(metadata, units, catalog)
    assert unit["unit_id"] == "u1" and unit["level"] == "CLAUSE"
    assert unit["clusters"] == ["BHXH_HDLD"] and unit["citation"]["document_number"] == ""
