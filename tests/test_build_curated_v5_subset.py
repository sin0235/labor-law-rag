"""Kiểm tra script build_curated_v5_subset trên fixture nhỏ."""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import pytest


@pytest.fixture(scope="module")
def curated_mod():
    path = (
        Path(__file__).resolve().parents[1]
        / "artifacts/runs/expand/external_real_qa_2026-11-12/build_curated_v5_subset.py"
    )
    spec = importlib.util.spec_from_file_location("build_curated_v5_subset", path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules["build_curated_v5_subset"] = mod
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(scope="module")
def fix_v5_mod():
    path = (
        Path(__file__).resolve().parents[1]
        / "artifacts/runs/expand/external_real_qa_2026-11-12/fix_external_labels_v5.py"
    )
    spec = importlib.util.spec_from_file_location("fix_external_labels_v5", path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _long_text(seed_idx: int, words: int = 24) -> str:
    return " ".join(f"tu{seed_idx}_{i}" for i in range(words))


def _q14(prefix: str, extra: int = 12) -> str:
    tail = " ".join(f"dieu{i}" for i in range(extra))
    return f"{prefix} {tail}?"


def test_select_curated_external_filters_and_prioritizes(curated_mod, fix_v5_mod):
    """Kiểm tra đủ các bộ lọc chất lượng, giữ câu hợp lệ và ưu tiên khử trùng / cap."""
    u1, u2, u3, u_short = "u:1", "u:2", "u:3", "u:short"
    t1 = _long_text(1, 25)
    t2 = _long_text(2, 25)
    t3 = _long_text(3, 25)
    meta_article = {
        u1: "45/2019/QH14::article:10",
        u2: "45/2019/QH14::article:11",
        u3: "45/2019/QH14::article:12",
        u_short: "45/2019/QH14::article:13",
    }
    unit_words = {u1: 25, u2: 25, u3: 25, u_short: 10}
    unit_sh = {
        u1: fix_v5_mod.shingles6(t1),
        u2: fix_v5_mod.shingles6(t2),
        u3: fix_v5_mod.shingles6(t3),
        u_short: fix_v5_mod.shingles6(_long_text(4, 10)),
    }

    rows = [
        {
            "query_id": "bkai:no_qmark",
            "query": "Nguoi lao dong nghi viec theo quy dinh phap luat lao dong",
            "positives": [u1],
            "negatives": [u2],
            "split": "train",
            "origin": "EXTERNAL_QA",
        },
        {
            "query_id": "bkai:short_q",
            "query": "Nghi phep nam bao nhieu ngay?",
            "positives": [u1],
            "negatives": [u2],
            "split": "train",
            "origin": "EXTERNAL_QA",
        },
        {
            "query_id": "tvpl:seo_form",
            "query": _q14("Mẫu hợp đồng lao động thử việc"),
            "positives": [u1],
            "negatives": [u2],
            "split": "train",
            "origin": "EXTERNAL_QA",
        },
        {
            "query_id": "tvpl:mau_giao_ok",
            "query": _q14("Trẻ em mẫu giáo con người lao động được hỗ trợ gì"),
            "positives": [u1],
            "negatives": [u2],
            "split": "train",
            "origin": "EXTERNAL_QA",
        },
        {
            "query_id": "bkai:low_cov",
            "query": _q14("Hợp đồng lao động xác định thời hạn tối đa mấy tháng"),
            "positives": [u1],
            "negatives": [u2],
            "split": "train",
            "origin": "EXTERNAL_QA",
        },
        {
            "query_id": "bkai:short_unit",
            "query": _q14("Điều kiện hưởng bảo hiểm xã hội một lần mới nhất"),
            "positives": [u_short],
            "negatives": [u2],
            "split": "train",
            "origin": "EXTERNAL_QA",
        },
        {
            "query_id": "bkai:gt2_art",
            "query": _q14("Trách nhiệm của người sử dụng lao động khi chấm dứt"),
            "positives": [u1, u2, u3],
            "negatives": [u_short],
            "split": "train",
            "origin": "EXTERNAL_QA",
        },
        {
            "query_id": "bkai:tmpl_low",
            "query": _q14("Mức phạt vi phạm hợp đồng 15 triệu đồng xử lý ra sao"),
            "positives": [u1],
            "negatives": [u2],
            "split": "train",
            "origin": "EXTERNAL_QA",
        },
        {
            "query_id": "drill:tmpl_high",
            "query": _q14("Mức phạt vi phạm hợp đồng 30 triệu đồng xử lý ra sao"),
            "positives": [u1],
            "negatives": [u2],
            "split": "train",
            "origin": "EXTERNAL_QA",
        },
        {
            "query_id": "vle:cap_lower",
            "query": _q14("Thời gian báo trước khi đơn phương chấm dứt hợp đồng"),
            "positives": [u1],
            "negatives": [u2],
            "split": "train",
            "origin": "EXTERNAL_QA",
        },
    ]

    ext_meta = {
        "bkai:low_cov": {"min_passage_coverage": 0.75},
        "bkai:short_unit": {"min_passage_coverage": 1.0},
        "bkai:gt2_art": {"min_passage_coverage": 1.0},
        "bkai:tmpl_low": {"min_passage_coverage": 0.92},
        "tvpl:mau_giao_ok": {},
        "drill:tmpl_high": {},
        "vle:cap_lower": {"source_evidence": [{"source_coverage": 0.80}]},
    }
    tvpl_answers = {"tvpl:mau_giao_ok": t1 + " them noi dung giai thich"}

    selected, dropped, stats = curated_mod.select_curated_external(
        rows,
        meta_article=meta_article,
        unit_words=unit_words,
        unit_sh=unit_sh,
        ext_meta=ext_meta,
        tvpl_answers=tvpl_answers,
        shingle_fn=fix_v5_mod.shingles6,
        cap_per_article=2,
    )

    kept_ids = [r["query_id"] for r in selected]
    # Cả 3 dòng đạt lọc trên article:10 (`tvpl:mau_giao_ok`, `drill:tmpl_high`, `vle:cap_lower`);
    # cap=2 chỉ giữ 2 dòng có priority cao nhất: `tvpl:mau_giao_ok` (conf=1.0) và `drill:tmpl_high` (conf=1.0).
    assert set(kept_ids) == {"tvpl:mau_giao_ok", "drill:tmpl_high"}
    assert dropped["noise_seo_form"] == 1
    assert dropped["low_conf_bkai"] == 1
    assert dropped["template_dedup"] == 1
    assert dropped["article_cap"] == 1
    assert stats["distinct_articles"] == 1


def test_sample_stratified_synthetic_maximizes_article_coverage(curated_mod):
    """Lấy mẫu phân tầng theo vòng tròn phải phủ hết tối đa các Điều trước khi lặp."""
    meta_article = {"u1": "A1", "u2": "A2", "u3": "A3", "u4": "A4"}
    syn_rows = [
        {"query_id": "syn:a1_1", "positives": ["u1"]},
        {"query_id": "syn:a1_2", "positives": ["u1"]},
        {"query_id": "syn:a1_3", "positives": ["u1"]},
        {"query_id": "syn:a2_1", "positives": ["u2"]},
        {"query_id": "syn:a3_1", "positives": ["u3"]},
        {"query_id": "syn:a4_1", "positives": ["u4"]},
    ]
    picked, cov = curated_mod.sample_stratified_synthetic(
        syn_rows, meta_article=meta_article, target=4, seed=11
    )
    assert len(picked) == 4
    assert cov == 4


def test_end_to_end_cli_on_fixture(tmp_path: Path, curated_mod, fix_v5_mod):
    """Chạy đầy đủ main() trên fixture nhỏ và kiểm tra đầu ra + receipt."""
    u1_txt = _long_text(1, 25)
    u2_txt = _long_text(2, 25)
    units_p = tmp_path / "units.jsonl"
    meta_p = tmp_path / "meta.jsonl"
    ext_p = tmp_path / "external_pairs.jsonl"
    tvpl_p = tmp_path / "tvpl.jsonl"
    mix_p = tmp_path / "mixall.jsonl"
    out_dir = tmp_path / "out"

    def wjsonl(p: Path, items: list[dict]):
        p.write_text("".join(json.dumps(x, ensure_ascii=False) + "\n" for x in items), "utf-8")

    wjsonl(units_p, [{"unit_id": "u1", "text_raw": u1_txt}, {"unit_id": "u2", "text_raw": u2_txt}])
    wjsonl(
        meta_p,
        [
            {
                "unit_id": "u1",
                "document": {"number": "45/2019/QH14"},
                "structure": {"path": ["ARTICLE:1"]},
            },
            {
                "unit_id": "u2",
                "document": {"number": "45/2019/QH14"},
                "structure": {"path": ["ARTICLE:2"]},
            },
        ],
    )
    wjsonl(ext_p, [{"query_id": "bkai:1", "min_passage_coverage": 0.95}])
    wjsonl(tvpl_p, [])
    wjsonl(
        mix_p,
        [
            {
                "query_id": "official-qa:1",
                "query": "Câu hỏi chính thức 1 về hợp đồng?",
                "positives": ["u1"],
                "negatives": ["u2"],
                "split": "train",
                "origin": "OFFICIAL_QA",
            },
            {
                "query_id": "syn:1",
                "query": "Câu hỏi tổng hợp 1 về tiền lương?",
                "positives": ["u1"],
                "negatives": ["u2"],
                "split": "train",
                "origin": "SYNTHETIC",
            },
            {
                "query_id": "syn:2",
                "query": "Câu hỏi tổng hợp 2 về nghỉ phép?",
                "positives": ["u2"],
                "negatives": ["u1"],
                "split": "train",
                "origin": "SYNTHETIC",
            },
            {
                "query_id": "bkai:1",
                "query": _q14("Người lao động thử việc bao nhiêu ngày theo luật"),
                "positives": ["u1"],
                "negatives": ["u2"],
                "split": "train",
                "origin": "EXTERNAL_QA",
            },
            {
                "query_id": "official-qa:dev1",
                "query": "Câu hỏi dev chính thức?",
                "positives": ["u2"],
                "negatives": ["u1"],
                "split": "dev",
                "origin": "OFFICIAL_QA",
            },
            {
                "query_id": "syn:dev1",
                "query": "Câu hỏi dev tổng hợp?",
                "positives": ["u2"],
                "negatives": ["u1"],
                "split": "dev",
                "origin": "SYNTHETIC",
            },
        ],
    )

    curated_mod.main(
        [
            "--mixall",
            str(mix_p),
            "--units",
            str(units_p),
            "--metadata",
            str(meta_p),
            "--external-pairs",
            str(ext_p),
            "--tvpl",
            str(tvpl_p),
            "--panel",
            str(tmp_path / "missing_panel.json"),
            "--records",
            str(tmp_path / "missing_records.jsonl"),
            "--out-dir",
            str(out_dir),
            "--cap-per-article",
            "5",
            "--syn-target",
            "1",
            "--seed",
            "11",
            "--skip-pinned-sha",
        ]
    )

    out_pairs = out_dir / curated_mod.OUT_PAIRS_NAME
    receipt = json.loads((out_dir / curated_mod.OUT_RECEIPT_NAME).read_text("utf-8"))
    assert receipt["responsible_person"] == "Trần Phúc Toàn"
    assert receipt["output_counts"] == {
        "total": 5,
        "train_official_qa": 1,
        "train_synthetic": 1,
        "train_external_qa": 1,
        "dev_official_qa": 1,
        "dev_synthetic": 1,
    }
    assert fix_v5_mod.sha(out_pairs) == receipt["files_sha256"][curated_mod.OUT_PAIRS_NAME]
