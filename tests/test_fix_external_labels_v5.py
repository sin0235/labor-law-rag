"""Kiểm tra script fix_external_labels_v5 trên fixture nhỏ cho đủ 5 nhóm lỗi + backfill."""

from __future__ import annotations

import csv
import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pytest


@pytest.fixture(scope="module")
def fix_v5():
    path = (
        Path(__file__).resolve().parents[1]
        / "artifacts/runs/expand/external_real_qa_2026-11-12/fix_external_labels_v5.py"
    )
    spec = importlib.util.spec_from_file_location("fix_external_labels_v5", path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _write_jsonl(path: Path, rows: list[dict]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows),
        encoding="utf-8",
    )
    return path


def test_clean_and_backfill_skips_pre_tail_rejected_and_masked_candidates(fix_v5):
    from labor_law_rag.evaluation import train_mining as tm

    base = (
        "Người lao động làm việc đủ mười hai tháng cho một người sử dụng lao động "
        "thì được nghỉ hằng năm hưởng nguyên lương theo hợp đồng."
    )
    punct = (
        "Người lao động làm việc đủ mười hai tháng cho một người sử dụng lao động; "
        "thì được nghỉ hằng năm, hưởng nguyên lương theo hợp đồng!"
    )

    def mk(uid, doc, art, text):
        return (
            {"unit_id": uid, "text_raw": text},
            {
                "unit_id": uid,
                "unit_type": "PROVISION_VERSION",
                "source_entity_id": f"v:{uid}",
                "document": {"number": doc, "title": "Luật"},
                "structure": {"path": [f"ARTICLE:{art}"]},
            },
        )

    items = [
        mk("pos", "45/2019/QH14", 113, base),
        mk("pos_sib", "45/2019/QH14", 113, "Khoản khác cùng điều 113"),
        mk("n_punct", "145/2020/NĐ-CP", 66, punct),
        mk("n_rejected95", "45/2019/QH14", 99, "Ứng viên bị loại ở 0.95 trước đó"),
        mk("n_kept", "45/2019/QH14", 105, "Thời giờ làm việc bình thường"),
        mk("n_tail_clean", "45/2019/QH14", 106, "Làm việc ban đêm"),
    ]
    view = tm.build_view([u for u, _ in items], [m for _, m in items], [])
    cand_pool = [
        {"unit_id": "n_punct", "type": "N_LEX"},
        {"unit_id": "n_rejected95", "type": "N_LEX"},
        {"unit_id": "n_kept", "type": "N_LEX"},
        {"unit_id": "pos_sib", "type": "N_LEX"},
        {"unit_id": "n_tail_clean", "type": "N_LEX"},
    ]
    row = {
        "query_id": "q1",
        "positives": ["pos"],
        "negatives": [
            {"unit_id": "n_punct", "type": "N_LEX"},
            {"unit_id": "n_kept", "type": "N_LEX"},
        ],
    }
    negs, n_rem, n_add = fix_v5.clean_and_backfill_negatives(row, ["pos"], view, cand_pool)
    assert (n_rem, n_add) == (1, 1)
    assert [n["unit_id"] for n in negs] == ["n_kept", "n_tail_clean"]


def test_fix_v5_end_to_end_on_all_five_bug_classes(tmp_path):
    root = tmp_path / "repo"
    script = (
        Path(__file__).resolve().parents[1]
        / "artifacts/runs/expand/external_real_qa_2026-11-12/fix_external_labels_v5.py"
    )
    base_txt = (
        "Người lao động làm việc đủ mười hai tháng cho một người sử dụng lao động "
        "thì được nghỉ hằng năm hưởng nguyên lương theo hợp đồng lao động."
    )
    vbhn_txt = (
        "Người lao động làm việc đủ mười hai tháng cho một người sử dụng lao động "
        "thì được nghỉ hằng năm hưởng nguyên lương theo hợp đồng lao"
    )
    punct_txt = base_txt.replace("động thì", "động, thì").rstrip(".") + "!"

    corpus = [
        ("u_bll_10", "45/2019/QH14", "Bộ luật Lao động số 45/2019/QH14", 10, base_txt),
        (
            "u_bll_11",
            "45/2019/QH14",
            "Bộ luật Lao động số 45/2019/QH14",
            11,
            "Quy định điều 11 BLLĐ.",
        ),
        (
            "u_vbhn_11",
            "5325/VBHN-BLĐTBXH",
            "Văn bản hợp nhất 5325",
            11,
            vbhn_txt + " Nội dung khác không phải điều mười.",
        ),
        (
            "u_bll_219",
            "45/2019/QH14",
            "Bộ luật Lao động số 45/2019/QH14",
            219,
            "Sửa đổi bổ sung Bộ luật Tố tụng dân sự.",
        ),
        (
            "u_bhxh_2",
            "58/2014/QH13",
            "Luật Bảo hiểm xã hội số 58/2014/QH13",
            2,
            "Đối tượng bảo hiểm.",
        ),
        (
            "u_bhxh_5",
            "58/2014/QH13",
            "Luật Bảo hiểm xã hội số 58/2014/QH13",
            5,
            "Nguyên tắc bảo hiểm.",
        ),
        (
            "u_ttds_32",
            "92/2015/QH13",
            "Bộ luật Tố tụng dân sự số 92/2015/QH13",
            32,
            "Thẩm quyền Tòa án.",
        ),
        ("u_nd_punct", "145/2020/NĐ-CP", "Nghị định 145", 66, punct_txt),
        (
            "u_neg_clean",
            "45/2019/QH14",
            "Bộ luật Lao động số 45/2019/QH14",
            99,
            "Tiền lương tối thiểu.",
        ),
        (
            "u_neg_backfill",
            "45/2019/QH14",
            "Bộ luật Lao động số 45/2019/QH14",
            98,
            "Chế độ trả lương.",
        ),
    ]
    units_path = _write_jsonl(
        root / "units.jsonl", [{"unit_id": u, "text_raw": t} for u, _, _, _, t in corpus]
    )
    meta_path = _write_jsonl(
        root / "meta.jsonl",
        [
            {
                "unit_id": u,
                "unit_type": "PROVISION_VERSION",
                "source_entity_id": f"v:{u}",
                "document": {"number": doc, "title": title},
                "structure": {"path": [f"ARTICLE:{art}"]},
            }
            for u, doc, title, art, _ in corpus
        ],
    )

    panel_path = root / "panel.json"
    panel_path.write_text(
        json.dumps({"queries": [{"query_id": "official-qa:p1"}]}),
        encoding="utf-8",
    )
    records_path = _write_jsonl(
        root / "records.jsonl",
        [
            {
                "query_id": "official-qa:p1",
                "question": "Người lao động nghỉ hằng năm bao nhiêu ngày?",
            }
        ],
    )

    tvpl_rows = [
        {
            "id": "good_url",
            "answer": "Xem https://ex.vn/99/2023/tb-abc. Theo Điều 10 Bộ luật Lao động 2019.",
        },
        {
            "id": "outdoc",
            "answer": "Căn cứ Công văn 5015/TB-LĐTBXH hướng dẫn thực hiện. Tham khảo Điều 10 Bộ luật Lao động 2019.",
        },
        {
            "id": "mixed_same_sent",
            "answer": "Theo Công văn 2725/BYT-KCB và Điều 10 Bộ luật Lao động 2019 thì được hưởng.",
        },
        {
            "id": "check_d_trim",
            "answer": "Theo Điều 10 Bộ luật Lao động 2019 và quy định tại Điều 2 Bộ luật Lao động 2019.",
        },
        {
            "id": "check_d_protect",
            "answer": (
                "Theo Điều 10 Bộ luật Lao động 2019 quy định chi tiết về quyền và nghĩa vụ của hai bên "
                "trong quan hệ lao động tại doanh nghiệp hiện nay. Đồng thời tại Điều 5 của Luật này. "
                "Lưu ý Điều 5 Luật Bảo hiểm xã hội năm 2014 (được sửa đổi bởi điểm a Điều 219 "
                "Bộ luật Lao động 2019) và Điều 32 Bộ luật Tố tụng dân sự 2015 vẫn giữ."
            ),
        },
        {"id": "dup_1", "answer": "Theo Điều 10 Bộ luật Lao động 2019."},
    ]
    _write_jsonl(
        root / "data/external/expand/2026-11-12/real_query_sources/tvpl_hoidap_200k/train.jsonl",
        tvpl_rows,
    )

    bkai_path = (
        root
        / "data/external/expand/2026-11-12/real_query_sources/bkai_legal_retrieval/extracted/corpus.csv"
    )
    bkai_path.parent.mkdir(parents=True, exist_ok=True)
    with bkai_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=["cid", "text"])
        writer.writeheader()
        writer.writerow(
            {
                "cid": 1001,
                "text": "Điều 10. Thời giờ nghỉ hằng năm của người lao động tại doanh nghiệp.",
            }
        )
        writer.writerow(
            {"cid": 1002, "text": "Hiệu lực thi hành của Nghị định 71/2023/NĐ-CP từ 2024."}
        )

    ext_rows = [
        {"query_id": "tvpl:good_url", "source_locator": {"id": "good_url"}},
        {"query_id": "tvpl:outdoc", "source_locator": {"id": "outdoc"}},
        {"query_id": "tvpl:mixed", "source_locator": {"id": "mixed_same_sent"}},
        {"query_id": "tvpl:check_d", "source_locator": {"id": "check_d_trim"}},
        {"query_id": "tvpl:protect", "source_locator": {"id": "check_d_protect"}},
        {"query_id": "tvpl:dup_a", "source_locator": {"id": "dup_1"}},
        {"query_id": "tvpl:dup_b", "source_locator": {"id": "dup_1"}},
        {"query_id": "tvpl:seo", "source_locator": {"id": "dup_1"}},
        {"query_id": "tvpl:short", "source_locator": {"id": "dup_1"}},
        {"query_id": "tvpl:ov", "source_locator": {"id": "dup_1"}},
        {"query_id": "bkai:bad_vbhn", "source_locator": {"cid": [1001]}},
        {"query_id": "bkai:eff_noise", "source_locator": {"cid": [1002]}},
    ]
    _write_jsonl(
        root / "data/processed/expand/training/external_real_qa_2026-11-12_v3/external_pairs.jsonl",
        ext_rows,
    )

    pairs_rows = [
        {
            "query_id": "tvpl:good_url",
            "query": "Quy định nghỉ hằng năm theo URL có trích đúng điều luật không?",
            "origin": "EXTERNAL_QA",
            "split": "train",
            "positives": ["u_bll_10"],
            "negatives": [
                {"unit_id": "u_nd_punct", "type": "N_LEX"},
                {"unit_id": "u_neg_clean", "type": "N_LEX"},
            ],
        },
        {
            "query_id": "tvpl:outdoc",
            "query": "Hướng dẫn thực hiện chính sách mới theo công văn ngoài hệ thống",
            "origin": "EXTERNAL_QA",
            "split": "train",
            "positives": ["u_bll_10"],
            "negatives": [],
        },
        {
            "query_id": "tvpl:mixed",
            "query": "Người lao động làm việc nặng nhọc được hưởng chế độ gì?",
            "origin": "EXTERNAL_QA",
            "split": "train",
            "positives": ["u_bll_10"],
            "negatives": [{"unit_id": "u_neg_clean", "type": "N_LEX"}],
        },
        {
            "query_id": "tvpl:check_d",
            "query": "Điều 2 Bộ luật Lao động quy định gì về hợp đồng và nghỉ phép?",
            "origin": "EXTERNAL_QA",
            "split": "train",
            "positives": ["u_bll_10", "u_bhxh_2"],
            "negatives": [{"unit_id": "u_neg_clean", "type": "N_LEX"}],
        },
        {
            "query_id": "tvpl:protect",
            "query": "Bảo hiểm xã hội theo Điều 5 có được giữ khi sửa đổi không?",
            "origin": "EXTERNAL_QA",
            "split": "train",
            "positives": ["u_bll_10", "u_bll_219", "u_bhxh_5", "u_ttds_32"],
            "negatives": [{"unit_id": "u_neg_clean", "type": "N_LEX"}],
        },
        {
            "query_id": "tvpl:dup_a",
            "query": "Hợp đồng thử việc tối đa bao lâu theo quy định?",
            "origin": "EXTERNAL_QA",
            "split": "train",
            "positives": ["u_bll_10", "u_bll_11"],
            "negatives": [{"unit_id": "u_neg_clean", "type": "N_LEX"}],
        },
        {
            "query_id": "tvpl:dup_b",
            "query": "Hợp đồng thử việc tối đa bao lâu theo quy định!",
            "origin": "EXTERNAL_QA",
            "split": "train",
            "positives": ["u_bll_10"],
            "negatives": [{"unit_id": "u_neg_clean", "type": "N_LEX"}],
        },
        {
            "query_id": "tvpl:seo",
            "query": "Tổng hợp lời chúc ngày nhà giáo hay nhất hiện nay",
            "origin": "EXTERNAL_QA",
            "split": "train",
            "positives": ["u_bll_10"],
            "negatives": [],
        },
        {
            "query_id": "tvpl:short",
            "query": "Công đoàn VN?",
            "origin": "EXTERNAL_QA",
            "split": "train",
            "positives": ["u_bll_10"],
            "negatives": [],
        },
        {
            "query_id": "tvpl:ov",
            "query": "Người lao động nghỉ hằng năm bao nhiêu ngày?",
            "origin": "EXTERNAL_QA",
            "split": "train",
            "positives": ["u_bll_10"],
            "negatives": [],
        },
        {
            "query_id": "bkai:bad_vbhn",
            "query": "Thời giờ nghỉ hằng năm của người lao động được tính như thế nào?",
            "origin": "EXTERNAL_QA",
            "split": "train",
            "positives": ["u_vbhn_11"],
            "negatives": [],
        },
        {
            "query_id": "bkai:eff_noise",
            "query": "Trợ cấp thôi việc cho người lao động tính như thế nào?",
            "origin": "EXTERNAL_QA",
            "split": "train",
            "positives": ["u_bll_10"],
            "negatives": [],
        },
        {
            "query_id": "syn:1",
            "query": "Câu hỏi tổng hợp giữ nguyên chỉ lọc negative",
            "origin": "SYNTHETIC",
            "split": "train",
            "positives": ["u_bll_10"],
            "negatives": [
                {"unit_id": "u_nd_punct", "type": "N_LEX"},
                {"unit_id": "u_neg_clean", "type": "N_LEX"},
            ],
        },
    ]
    pairs_path = _write_jsonl(root / "train_pairs_qsplit_mixall_v4.jsonl", pairs_rows)
    cands_path = _write_jsonl(
        root / "cands.jsonl",
        [
            {
                "query_id": "tvpl:good_url",
                "negative_candidates": [
                    {"unit_id": "u_nd_punct", "type": "N_LEX"},
                    {"unit_id": "u_neg_clean", "type": "N_LEX"},
                    {"unit_id": "u_neg_backfill", "type": "N_LEX"},
                ],
            },
            {
                "query_id": "syn:1",
                "negative_candidates": [
                    {"unit_id": "u_nd_punct", "type": "N_LEX"},
                    {"unit_id": "u_neg_clean", "type": "N_LEX"},
                    {"unit_id": "u_neg_backfill", "type": "N_LEX"},
                ],
            },
        ],
    )

    out_dir = tmp_path / "out_v5"
    proc = subprocess.run(
        [
            sys.executable,
            str(script),
            "--units",
            str(units_path),
            "--metadata",
            str(meta_path),
            "--pairs",
            str(pairs_path),
            "--out-dir",
            str(out_dir),
            "--data-root",
            str(root),
            "--panel",
            str(panel_path),
            "--records",
            str(records_path),
            "--cand-files",
            str(cands_path),
            "--skip-snapshot-hash-check",
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    assert proc.returncode == 0
    decisions = json.loads((out_dir / "decisions.json").read_text(encoding="utf-8"))
    assert decisions == {
        "bkai:bad_vbhn": "F3_BKAI_VBHN_ARTICLE_MISMATCH",
        "bkai:eff_noise": "BKAI_EFFECTIVE_DATE_NOISE",
        "tvpl:check_d": "KEEP_POSITIVES_TRIMMED",
        "tvpl:dup_a": "KEEP",
        "tvpl:dup_b": "INTERNAL_EXACT_DUP",
        "tvpl:good_url": "KEEP",
        "tvpl:mixed": "KEEP",
        "tvpl:outdoc": "OUTDOC_FIRST",
        "tvpl:ov": "PANEL_143_OVERLAP",
        "tvpl:protect": "KEEP",
        "tvpl:seo": "SEO_NOISE",
        "tvpl:short": "SHORT_QUERY",
    }
    rows_out = {
        r["query_id"]: r
        for r in (
            json.loads(x)
            for x in (out_dir / "train_pairs_qsplit_mixall_v5.jsonl")
            .read_text(encoding="utf-8")
            .splitlines()
        )
    }
    assert rows_out["tvpl:check_d"]["positives"] == ["u_bll_10"]
    assert rows_out["tvpl:protect"]["positives"] == [
        "u_bhxh_5",
        "u_bll_10",
        "u_bll_219",
        "u_ttds_32",
    ]
    assert [n["unit_id"] for n in rows_out["tvpl:good_url"]["negatives"]] == [
        "u_neg_clean",
        "u_neg_backfill",
    ]
    assert [n["unit_id"] for n in rows_out["syn:1"]["negatives"]] == [
        "u_neg_clean",
        "u_neg_backfill",
    ]
