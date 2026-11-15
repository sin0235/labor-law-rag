"""Kiểm mask và ba loại negative của train_mining trên corpus giả nhỏ."""

import pytest

from labor_law_rag.evaluation import train_mining as tm


def unit(uid, doc, path, text, version, valid_from="2020-01-01", valid_to=None):
    meta = {
        "unit_id": uid,
        "unit_type": "PROVISION_VERSION",
        "source_entity_id": version,
        "document": {"number": doc},
        "structure": {"path": path},
    }
    body = {
        "unit_id": uid,
        "text_raw": text,
        "snapshot_cutoff": "2026-09-04",
        "temporal": {"legal_interval": {"valid_from": valid_from, "valid_to": valid_to}},
    }
    return body, meta


def has_version(identity, version):
    return {"edge_type": "HAS_VERSION", "source_entity_id": identity, "target_entity_id": version}


@pytest.fixture
def view(monkeypatch):
    def fake_validity(unit, issue, *, snapshot_cutoff):
        interval = unit["temporal"]["legal_interval"]
        t = issue["legal_as_of"]
        inside = interval["valid_from"] <= t and (
            interval["valid_to"] is None or t < interval["valid_to"]
        )
        return (
            {"status": "TRUE", "reason_code": "WITHIN"}
            if inside
            else {"status": "FALSE", "reason_code": "OUTSIDE_EFFECTIVITY"}
        )

    monkeypatch.setattr(tm, "temporal_validity", fake_validity)
    rows = [
        unit(
            "pos",
            "45/2019/QH14",
            ["CHAPTER:I", "ARTICLE:1", "CLAUSE:1"],
            "tiền lương làm thêm giờ mới",
            "v1",
            valid_from="2021-01-01",
        ),
        unit(
            "old",
            "45/2019/QH14",
            ["CHAPTER:I", "ARTICLE:1", "CLAUSE:1"],
            "tiền lương làm thêm giờ cũ",
            "v0",
            valid_to="2021-01-01",
        ),
        unit(
            "same_art",
            "45/2019/QH14",
            ["CHAPTER:I", "ARTICLE:1", "CLAUSE:2"],
            "tiền lương ngày nghỉ",
            "v2",
        ),
        unit(
            "sib",
            "45/2019/QH14",
            ["CHAPTER:I", "ARTICLE:2", "CLAUSE:1"],
            "tiền lương ban đêm",
            "v3",
        ),
        unit("ref", "45/2019/QH14", ["CHAPTER:I", "ARTICLE:3"], "tiền lương theo điều 1", "v4"),
        unit(
            "other_ch", "45/2019/QH14", ["CHAPTER:II", "ARTICLE:9"], "tiền lương chương khác", "v5"
        ),
        unit("prot", "58/2014/QH13", ["ARTICLE:5"], "tiền lương đóng bảo hiểm", "v6"),
        unit("lex", "10/2012/QH13", ["ARTICLE:7"], "tiền lương làm thêm giờ", "v7"),
        unit("dup", "05/2015/ND-CP", ["ARTICLE:2"], "tiền lương đóng bảo hiểm", "v8"),
    ]
    edges = [
        has_version("id1", "v1"),
        has_version("id1", "v0"),
        has_version("id3", "v3"),
        {
            "edge_type": "REFERENCES",
            "verification_status": "VERIFIED",
            "source_entity_id": "v4",
            "target_entity_id": "id1",
        },
    ]
    return tm.build_view([r[0] for r in rows], [r[1] for r in rows], edges)


def test_mask_covers_article_reference_protected_and_quote(view):
    protected = tm.protect(view, {"58/2014/QH13::article:5"})
    assert protected == {"prot", "dup"}  # bản chép nguyên văn ở văn bản khác cũng bị bảo vệ
    mask = tm.build_mask(view, ["pos"], protected, ["tiền lương làm thêm giờ"])
    assert {"pos", "old", "same_art", "ref", "prot", "dup", "lex"} <= mask
    assert "sib" not in mask and "other_ch" not in mask


def test_in_batch_masked_same_article_text_or_relation(view):
    assert tm.in_batch_masked(view, ["pos"], "same_art")
    assert tm.in_batch_masked(view, ["pos"], "ref")
    assert tm.in_batch_masked(view, ["prot"], "dup")
    assert not tm.in_batch_masked(view, ["pos"], "sib")
    assert not tm.in_batch_masked(view, ["pos"], "lex")


def test_n_lex_skips_masked_and_zero_scores(view):
    scores = {"lex": 5.0, "sib": 3.0, "pos": 9.0, "other_ch": 0.0}
    assert tm.n_lex(scores, {"pos", "lex"}, 5) == ["sib"]


def test_n_struct_same_chapter_unrelated_only(view):
    scores = {u: 1.0 for u in view.units}
    mask = tm.build_mask(view, ["pos"], set(), [])
    assert tm.n_struct(view, ["pos"], scores, mask, 5) == ["sib"]


def test_n_temp_requires_time_and_outside_effectivity(view):
    assert tm.n_temp(view, ["pos"], None, set()) == []
    assert tm.n_temp(view, ["pos"], "2022-01-01", set()) == ["old"]
    assert tm.n_temp(view, ["pos"], "2019-01-01", set()) == []  # positive chưa có hiệu lực
    assert tm.temp_query_time(view, "pos") == "2021-01-01"
    assert tm.temp_query_time(view, "sib") is None


def test_article_key_matches_lookup_convention():
    assert tm.article_key(
        {"document": {"number": "145/2020/nđ-cp"}, "structure": {"path": ["ARTICLE:8"]}}
    ) == ("145/2020/NĐ-CP::article:8")
    assert (
        tm.article_key(
            {"document": {"number": "x"}, "structure": {"path": ["APPENDIX:1", "ARTICLE:1"]}}
        )
        is None
    )
    assert tm.article_key({"document": None, "structure": None}) is None


def test_dev_protection_closes_multi_article_positive_groups(view):
    selected = {view.article["pos"]}
    groups = [["prot", "sib"], ["pos", "prot"]]
    articles = tm.expand_article_groups(view, groups, selected)
    assert articles == {view.article[u] for u in ("pos", "prot", "sib")}
    assert selected == {view.article["pos"]}
    protected = tm.protect(view, articles)
    assert {"pos", "same_art", "prot", "sib", "dup"} <= protected
    assert "lex" not in protected
    assert tm.n_lex({"same_art": 10.0, "sib": 8.0, "lex": 1.0}, protected, 8) == ["lex"]
    assert tm.expand_article_groups(view, groups, set()) == set()


def test_mask_and_in_batch_cover_alnum_and_vbhn_equiv(monkeypatch):
    monkeypatch.setattr(
        tm,
        "temporal_validity",
        lambda *_args, **_kwargs: {"status": "FALSE", "reason_code": "OUTSIDE_EFFECTIVITY"},
    )
    base_text = (
        "Người lao động làm việc đủ mười hai tháng cho một người sử dụng lao động "
        "thì được nghỉ hằng năm hưởng nguyên lương theo hợp đồng lao động đã giao kết."
    )
    # VBHN sai khác 1 từ cuối (>= 90% shingle 6-gram trùng, >= 20 từ)
    vbhn_text = (
        "Người lao động làm việc đủ mười hai tháng cho một người sử dụng lao động "
        "thì được nghỉ hằng năm hưởng nguyên lương theo hợp đồng lao động đã giao"
    )
    # Khác dấu câu với bản gốc
    punct_text = (
        "Người lao động làm việc đủ mười hai tháng cho một người sử dụng lao động; "
        "thì được nghỉ hằng năm, hưởng nguyên lương theo hợp đồng lao động đã giao kết!"
    )
    diff_text = (
        "Thời giờ làm việc bình thường không quá tám giờ trong một ngày và không quá "
        "bốn mươi tám giờ trong một tuần đối với người lao động."
    )
    rows = [
        unit("base", "45/2019/QH14", ["ARTICLE:113"], base_text, "v1"),
        unit("vbhn", "5325/VBHN-BLĐTBXH", ["ARTICLE:10"], vbhn_text, "v2"),
        unit("punct", "145/2020/NĐ-CP", ["ARTICLE:66"], punct_text, "v3"),
        unit("diff", "45/2019/QH14", ["ARTICLE:105"], diff_text, "v4"),
    ]
    view = tm.build_view([r[0] for r in rows], [r[1] for r in rows], [])
    assert tm.same_text(view, "base", "punct")
    assert tm.same_text(view, "base", "vbhn")
    assert not tm.same_text(view, "base", "diff")
    assert {"base", "vbhn", "punct"} <= tm.build_mask(view, ["base"], set(), [])
    assert tm.protect(view, {"45/2019/QH14::article:113"}) == {"base", "vbhn", "punct"}
    assert tm.in_batch_masked(view, ["base"], "vbhn")
    assert tm.in_batch_masked(view, ["base"], "punct")
    assert not tm.in_batch_masked(view, ["base"], "diff")


def test_same_text_backward_compatible_with_minimal_view():
    minimal = tm.CorpusView(
        units={"a": {"unit_id": "a"}, "b": {"unit_id": "b"}},
        meta={"a": {"unit_id": "a"}, "b": {"unit_id": "b"}},
        text={"a": "cùng văn bản", "b": "cùng văn bản"},
    )
    assert tm.same_text(minimal, "a", "b")
    assert tm._text_peers(minimal, "a") == set()
