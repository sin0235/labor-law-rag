"""Kiểm thử bộ sinh câu hỏi tổng hợp nhiều Điều trên corpus v2 r7 (Task 1 & Task 2).

Bao phủ:
- chuẩn hóa khóa Điều UUID hoa/thường và nhãn có hậu tố `~k`;
- chia quota theo phần dư lớn nhất (hòa chọn bậc nhỏ) và áp trần theo số bộ phân biệt;
- dựng seed nhiều Điều từ `OFFICIAL_QA/train`, gộp provenance, loại holdout/alias/vượt `max_chars`,
  tính giao khoảng `anchor_range` từ `end_known` của `units.jsonl`;
- sinh một vòng duy nhất + chấm đủ nguồn + chấm bỏ từng Điều (`joint_conclusion`, `secondary_hidden`),
  lọc `source_span` (NFC + khoảng trắng + độ dài tối thiểu), lọc `in_force` tại `query_time`,
  cổng BM25 `dieu_phu_de`, resume theo `attempt_id`, và khử trùng nội bộ + `protected`.
"""

from __future__ import annotations

import json
from pathlib import Path

from labor_law_rag.official.retrieval.sparse import build as build_bm25
from scripts.synthetic import synthetic_multi_article as sma

CUTOFF = "2026-11-18"
UUID_LOWER = "04105210-9083-11f1-9bf5-878f1f38071a"
UUID_UPPER = UUID_LOWER.upper()


def _write_jsonl(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows),
        encoding="utf-8",
    )


def _make_unit(
    doc_id: str,
    label: str,
    text: str,
    *,
    part: int = 0,
    n_parts: int = 1,
    doc_number: str | None = None,
    valid_from: str = "2021-01-01",
    valid_to: str | None = None,
    end_known: bool = True,
    heading: str | None = None,
) -> dict:
    heading_text = heading or f"Quy định tại Điều {label}"
    num = doc_number or f"VB-{doc_id[:8]}"
    header = f"[DOCUMENT] {num} — Văn bản {num}\n[ARTICLE] Điều {label}. {heading_text}"
    return {
        "unit_id": f"{doc_id}:article:{label}#{part}",
        "provision_id": f"{doc_id}:article:{label}",
        "article_key": f"{num}::article:{label}",
        "kind": "article",
        "doc_id": doc_id,
        "doc_number": num,
        "doc_type": "Nghị định",
        "issue_date": valid_from,
        "valid_from": valid_from,
        "valid_to": valid_to,
        "eff_status": "HHL" if valid_to else ("CHL" if end_known else "HHL"),
        "end_known": end_known,
        "part": part,
        "n_parts": n_parts,
        "heading": heading_text,
        "text_raw": text,
        "retrieval_text": f"{header}\n{text}",
    }


def _make_doc(
    doc_id: str,
    *,
    number: str | None = None,
    title: str | None = None,
    valid_from: str = "2021-01-01",
    valid_to: str | None = None,
    end_known: bool = True,
) -> dict:
    num = number or f"VB-{doc_id[:8]}"
    return {
        "id": doc_id,
        "number": num,
        "title": title or f"Văn bản {num} về lao động và bảo hiểm",
        "doc_type": "Nghị định",
        "valid_from": valid_from,
        "valid_to": valid_to,
        "eff_status": "HHL" if valid_to else ("CHL" if end_known else "HHL"),
        "end_known": end_known,
    }


def _build_fixture_root(tmp_path: Path) -> Path:
    """Dựng corpus giả lập chuẩn cấu trúc r7 cho cả Task 1 và Task 2."""
    root = tmp_path / "r7"
    root.mkdir(parents=True, exist_ok=True)

    # Nhóm 1 (3 Điều, 2 câu hỏi trùng bộ -> gộp provenance; một Điều có 2 unit):
    # - doc1:1 có 2 unit (#0, #1), hiệu lực 2020-01-01 .. 2026-06-01 (exclusive)
    # - doc2:2 có 1 unit, hiệu lực 2021-03-01 .. None (end_known=True)
    # - doc3:3 có 1 unit, hiệu lực 2019-01-01 .. 2025-12-31 (exclusive)
    # => giao khoảng = ["2021-03-01", "2025-12-30"]
    #
    # Nhóm 2 (2 Điều, một Điều dùng UUID chữ thường, Điều còn lại end_known=False => anchor_range=None)
    # Nhóm 3 (2 Điều, có một Điều nằm trong cụm giữ ra 865 bằng dạng UUID chữ hoa -> phải bị loại)
    # Nhóm 4 (2 Điều, hai Điều là cặp tương đương trực tiếp trong article_equiv.jsonl -> phải bị loại)
    # Nhóm 5 (2 Điều, văn bản quá dài để kiểm lọc max_chars)
    # Thêm nhiều Điều nhiễu cho chỉ mục BM25 (tối thiểu > 15 Điều để kiểm top 10).
    docs = [
        _make_doc("100", valid_from="2020-01-01", valid_to="2026-06-01", end_known=True),
        _make_doc("200", valid_from="2021-03-01", valid_to=None, end_known=True),
        _make_doc("300", valid_from="2019-01-01", valid_to="2025-12-31", end_known=True),
        _make_doc(UUID_LOWER, valid_from="2020-01-01", valid_to=None, end_known=True),
        _make_doc("400", valid_from="2020-01-01", valid_to=None, end_known=False),
        _make_doc("500", valid_from="2020-01-01", valid_to=None, end_known=True),
        _make_doc("600", valid_from="2020-01-01", valid_to=None, end_known=True),
        _make_doc("700", valid_from="2020-01-01", valid_to=None, end_known=True),
        _make_doc("800", valid_from="2020-01-01", valid_to=None, end_known=True),
    ]
    for k in range(901, 920):
        docs.append(_make_doc(str(k), valid_from="2018-01-01", valid_to=None, end_known=True))

    units = [
        _make_unit(
            "100",
            "1",
            "Điều 1. Người lao động ký hợp đồng xác định thời hạn tại doanh nghiệp sản xuất được hưởng trợ cấp thôi việc khi chấm dứt hợp đồng hợp pháp.",
            part=0,
            n_parts=2,
            valid_from="2020-01-01",
            valid_to="2026-06-01",
            end_known=True,
            heading="Trợ cấp thôi việc cho người lao động ký hợp đồng",
        ),
        _make_unit(
            "100",
            "1",
            "Mức chi trả tính theo mỗi năm làm việc thực tế bằng nửa tháng tiền lương bình quân sáu tháng liền kề trước khi nghỉ.",
            part=1,
            n_parts=2,
            valid_from="2020-01-01",
            valid_to="2026-06-01",
            end_known=True,
            heading="Trợ cấp thôi việc cho người lao động ký hợp đồng",
        ),
        _make_unit(
            "200",
            "2",
            "Điều 2. Thời gian làm việc để tính trợ cấp thôi việc không bao gồm thời gian người lao động đã tham gia bảo hiểm thất nghiệp theo quy định pháp luật.",
            valid_from="2021-03-01",
            valid_to=None,
            end_known=True,
            heading="Khấu trừ thời gian tham gia quỹ thất nghiệp",
        ),
        _make_unit(
            "300",
            "3",
            "Điều 3. Tiền lương làm căn cứ tính trợ cấp là bình quân tiền lương theo hợp đồng của sáu tháng liền kề trước khi người lao động nghỉ việc và trừ thời gian nghỉ không hưởng lương.",
            valid_from="2019-01-01",
            valid_to="2025-12-31",
            end_known=True,
            heading="Xác định bình quân tiền lương làm căn cứ",
        ),
        _make_unit(
            UUID_LOWER,
            "12",
            "Điều 12. Lao động nữ mang thai từ tháng thứ bảy không phải làm việc ban đêm, không phải làm thêm giờ và được giảm một giờ làm việc mỗi ngày.",
            valid_from="2020-01-01",
            valid_to=None,
            end_known=True,
            heading="Bảo vệ thai sản đối với lao động nữ",
        ),
        _make_unit(
            "400",
            "4",
            "Điều 4. Khi chuyển sang làm công việc nhẹ hơn theo quy định thai sản, người lao động vẫn được giữ nguyên mức tiền lương theo hợp đồng lao động đang hưởng.",
            valid_from="2020-01-01",
            valid_to=None,
            end_known=False,
            heading="Tiền lương khi điều chuyển công việc nhẹ hơn",
        ),
        _make_unit(
            "500",
            "5",
            "Điều 5. Quy định giữ ra không được dùng để sinh câu hỏi huấn luyện trong bất kỳ trường hợp nào của tập train.",
            valid_from="2020-01-01",
            valid_to=None,
            end_known=True,
        ),
        _make_unit(
            "600",
            "6",
            "Điều 6. Quy định tương đương thứ nhất có cùng nội dung nghĩa vụ đóng bảo hiểm bắt buộc tại đơn vị sử dụng lao động.",
            valid_from="2020-01-01",
            valid_to=None,
            end_known=True,
        ),
        _make_unit(
            "700",
            "7",
            "Điều 7. Quy định tương đương thứ hai lặp lại nghĩa vụ đóng bảo hiểm bắt buộc tại đơn vị sử dụng lao động.",
            valid_from="2020-01-01",
            valid_to=None,
            end_known=True,
        ),
        _make_unit(
            "800",
            "8",
            "Điều 8. Nội dung dài quá trần quy định "
            + ("rất dài về an toàn vệ sinh lao động " * 40),
            valid_from="2020-01-01",
            valid_to=None,
            end_known=True,
        ),
        _make_unit(
            "800",
            "9",
            "Điều 9. Quy định bổ sung về xử phạt vi phạm quy trình khai báo tai nạn lao động tại nơi làm việc.",
            valid_from="2020-01-01",
            valid_to=None,
            end_known=True,
        ),
    ]
    for k in range(901, 920):
        units.append(
            _make_unit(
                str(k),
                "1",
                f"Điều 1. Quy định nhiễu số {k} về chế độ công nhân xưởng dệt làm việc nhiều năm khi rời xưởng nghỉ việc thì tính quyền lợi hưởng ra sao.",
                valid_from="2018-01-01",
                valid_to=None,
                end_known=True,
                heading=f"Quyền lợi công nhân xưởng dệt nhóm {k}",
            )
        )

    _write_jsonl(root / "documents.jsonl", docs)
    _write_jsonl(root / "units.jsonl", units)
    _write_jsonl(
        root / "article_equiv.jsonl",
        [{"a": "600:6", "b": "700:7"}],
    )
    (root / "split_articles.json").write_text(
        json.dumps({"seed": 20261118, "a_dev": ["500:5"], "a_test": []}, ensure_ascii=False),
        encoding="utf-8",
    )
    (root / "train_package" / "train").mkdir(parents=True, exist_ok=True)
    (root / "train_package" / "train" / "exclude_negative_articles.json").write_text(
        json.dumps(
            ["500::article:5", f"{UUID_UPPER}::article:99"],
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    # Câu OFFICIAL_QA train:
    # - 2 câu cùng trỏ bộ {100:1, 200:2, 300:3} => phải gộp thành 1 seed với cả 2 source_query_ids
    # - 1 câu trỏ {UUID_LOWER:12, 400:4} => anchor_range=None vì 400:4 có end_known=False
    # - 1 câu trỏ {100:1, 500:5} => loại vì 500:5 nằm trong cụm giữ ra
    # - 1 câu trỏ {600:6, 700:7} => loại vì cặp alias trực tiếp
    # - 1 câu trỏ {800:8, 800:9} => loại khi max_chars nhỏ hơn tổng độ dài của nó
    # - 1 câu đơn {100:1} => bỏ qua vì 1 Điều
    pairs = [
        {
            "query_id": "official-qa:q_dup_1",
            "query": "Hỏi gốc về trợ cấp thôi việc khi nghỉ việc ở công ty sản xuất năm 2023 thế nào?",
            "query_time": "2023-05-10",
            "origin": "OFFICIAL_QA",
            "split": "train",
            "positives": [
                "100:article:1#0",
                "100:article:1#1",
                "200:article:2#0",
                "300:article:3#0",
            ],
            "negatives": [],
        },
        {
            "query_id": "official-qa:q_dup_2",
            "query": "Cách tính tiền trợ cấp thôi việc sáu tháng liền kề trước khi nghỉ việc là sao?",
            "query_time": "2024-01-15",
            "origin": "OFFICIAL_QA",
            "split": "train",
            "positives": ["100:article:1#0", "200:article:2#0", "300:article:3#0"],
            "negatives": [],
        },
        {
            "query_id": "official-qa:q_uuid",
            "query": "Lao động nữ mang thai tháng thứ bảy chuyển việc nhẹ hơn thì lương tính sao?",
            "query_time": "2024-04-01",
            "origin": "OFFICIAL_QA",
            "split": "train",
            "positives": [f"{UUID_LOWER}:article:12#0", "400:article:4#0"],
            "negatives": [],
        },
        {
            "query_id": "official-qa:q_excl",
            "query": "Câu chạm Điều giữ ra không được thành seed",
            "query_time": "2024-01-01",
            "origin": "OFFICIAL_QA",
            "split": "train",
            "positives": ["100:article:1#0", "500:article:5#0"],
            "negatives": [],
        },
        {
            "query_id": "official-qa:q_equiv",
            "query": "Câu chạm hai Điều tương đương trực tiếp",
            "query_time": "2024-01-01",
            "origin": "OFFICIAL_QA",
            "split": "train",
            "positives": ["600:article:6#0", "700:article:7#0"],
            "negatives": [],
        },
        {
            "query_id": "official-qa:q_long",
            "query": "Câu nguồn quá dài vượt ngưỡng ký tự",
            "query_time": "2024-01-01",
            "origin": "OFFICIAL_QA",
            "split": "train",
            "positives": ["800:article:8#0", "800:article:9#0"],
            "negatives": [],
        },
        {
            "query_id": "official-qa:q_single",
            "query": "Câu một Điều không đưa vào seed nhiều Điều",
            "query_time": "2024-01-01",
            "origin": "OFFICIAL_QA",
            "split": "train",
            "positives": ["100:article:1#0"],
            "negatives": [],
        },
    ]
    _write_jsonl(root / "train_package" / "train" / "pairs.jsonl", pairs)

    # Các tập đánh giá protected (để test dedup và kiểm tra không lọt vào payload model)
    eval_sets = {
        "dev": [
            {
                "query_id": "eval:dev1",
                "query": "Câu hỏi riêng thuộc tập dev về thủ tục hưởng chế độ thai sản cho lao động tự do ở miền núi.",
            }
        ],
        "test": [
            {
                "query_id": "eval:test1",
                "query": "Câu hỏi riêng thuộc tập test về điều kiện hưởng lương hưu trước tuổi đối với công nhân hầm lò.",
            }
        ],
        "test_indist": [
            {
                "query_id": "eval:ti1",
                "query": "Câu hỏi riêng thuộc tập test_indist về bảo hiểm tai nạn lao động trên đường đi làm về nhà.",
            }
        ],
        "dev_b": [
            {
                "query_id": "eval:db1",
                "query": "Câu hỏi riêng thuộc tập dev_b về chế độ nghỉ dưỡng sức sau khi sinh mổ tại bệnh viện công lập.",
            }
        ],
        "test_b": [
            {
                "query_id": "eval:tb1",
                "query": "Câu hỏi riêng thuộc tập test_b về mức đóng bảo hiểm thất nghiệp của doanh nghiệp phần mềm.",
            }
        ],
        "eval_full": [
            {
                "query_id": "eval:ef1",
                "query": "Câu hỏi riêng thuộc tập eval_full về thời hiệu giải quyết tranh chấp lao động cá nhân tại tòa án.",
            }
        ],
    }
    for name, rows in eval_sets.items():
        _write_jsonl(root / "datasets" / f"{name}.jsonl", rows)

    build_bm25(root)
    return root


# ---------------------------------------------------------------------------------------------
# Task 1 tests
# ---------------------------------------------------------------------------------------------


def test_quota_r7():
    weights = {2: 260, 3: 77, 4: 17, 5: 8, 6: 2}
    assert sma.allocate_quota(100, weights) == {2: 71, 3: 21, 4: 5, 5: 2, 6: 1}
    assert sma.allocate_quota(895, weights) == {2: 639, 3: 189, 4: 42, 5: 20, 6: 5}

    # Kiểm tra quy tắc hòa số dư -> ưu tiên bậc nhỏ hơn
    tie_quota = sma.allocate_quota(1, {2: 1, 3: 1})
    assert tie_quota == {2: 1, 3: 0}

    # Trường hợp trần: bậc 5 có 8 bộ, bậc 6 có 2 bộ, bậc 4 có 15 bộ; bậc 2-3 đủ chỗ nhận phần dồn
    raw_895 = sma.allocate_quota(895, weights)
    capped, meta = sma.cap_quota(
        raw_895,
        available={2: 400, 3: 150, 4: 15, 5: 8, 6: 2},
        weights=weights,
    )
    assert capped[4] == 15 and capped[5] == 8 and capped[6] == 2
    assert sum(capped.values()) == 895
    assert capped == {2: 671, 3: 199, 4: 15, 5: 8, 6: 2}
    assert meta["shortfall"] == 0

    # Trường hợp trần trên sức chứa thực tế của r7 (204/73/15/8/2, tối đa 2 biến thể bậc 2-3)
    capped_r7, meta_r7 = sma.cap_quota(
        raw_895,
        available={2: 204, 3: 73, 4: 15, 5: 8, 6: 2},
        weights=weights,
    )
    assert capped_r7 == {2: 408, 3: 146, 4: 15, 5: 8, 6: 2}
    assert meta_r7["shortfall"] == 895 - 579


def test_article_key_normalization_uuid():
    expected = f"{UUID_LOWER}:12"
    assert sma.normalize_article_key(f"{UUID_LOWER}:12") == expected
    assert sma.normalize_article_key(f"{UUID_UPPER}:12") == expected
    assert sma.normalize_article_key(f"{UUID_UPPER}::article:12") == expected
    assert sma.normalize_article_key(f"{UUID_LOWER}::article:12") == expected
    assert sma.normalize_article_key(f"{UUID_UPPER}:article:12") == expected
    # Nhãn có hậu tố ~k hoặc chữ số La Mã giữ nguyên nhãn, chuẩn hóa doc_id chữ thường
    assert sma.normalize_article_key("162453:8~2") == "162453:8~2"
    assert sma.normalize_article_key("162453::article:8~2") == "162453:8~2"
    assert sma.normalize_article_key("101917::article:XXX") == "101917:XXX"


def test_build_seeds_preserves_groups_and_excludes_holdout(tmp_path):
    root = _build_fixture_root(tmp_path)
    out = tmp_path / "out_seeds"
    # max_chars=900 giữ nhóm 1 (3 Điều) và nhóm 2 (UUID + thiếu cận), loại nhóm 5 (> 900 chars)
    receipt = sma.build_seeds(root, out, max_chars=900)

    seeds = [
        json.loads(line)
        for line in (out / "seeds.jsonl").read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    assert len(seeds) == 2
    by_deg = {s["article_count"]: s for s in seeds}
    assert set(by_deg) == {2, 3}

    # Nhóm 3 Điều: giữ đủ 3 Điều, đủ 4 unit (100:1 có 2 unit), gộp cả 2 source_query_ids, tính giao khoảng
    s3 = by_deg[3]
    assert [a["article_key"] for a in s3["articles"]] == ["100:1", "200:2", "300:3"]
    assert s3["articles"][0]["unit_ids"] == ["100:article:1#0", "100:article:1#1"]
    assert s3["total_units"] == 4
    assert s3["source_query_ids"] == ["official-qa:q_dup_1", "official-qa:q_dup_2"]
    assert s3["anchor_range"] == ["2021-03-01", "2025-12-30"]

    # Nhóm 2 Điều (UUID + end_known=False ở Điều 400:4) => anchor_range phải là None
    s2 = by_deg[2]
    assert [a["article_key"] for a in s2["articles"]] == [f"{UUID_LOWER}:12", "400:4"]
    assert s2["anchor_range"] is None

    # Kiểm tra receipt ghi rõ loại holdout, alias, và bộ vượt max_chars (không cắt cụt âm thầm)
    disk_receipt = json.loads((out / "seed_receipt.json").read_text(encoding="utf-8"))
    assert disk_receipt["dropped_counts"]["excluded_article"] == 1
    assert disk_receipt["dropped_counts"]["equivalent_articles"] == 1
    assert disk_receipt["dropped_counts"]["exceeds_max_chars"] == 1
    assert any(
        d["reason"] == "exceeds_max_chars" and set(d["article_keys"]) == {"800:8", "800:9"}
        for d in disk_receipt["dropped_details"]
    )
    assert receipt["counts_after_filter_by_degree"] == {"2": 1, "3": 1}


# ---------------------------------------------------------------------------------------------
# Task 2 tests
# ---------------------------------------------------------------------------------------------


def _three_article_seed() -> dict:
    return {
        "seed_id": "mseed:test_3art",
        "article_count": 3,
        "articles": [
            {
                "article_key": "100:1",
                "doc_id": "100",
                "doc_number": "VB-100",
                "doc_title": "Văn bản 100",
                "label": "1",
                "heading": "Trợ cấp thôi việc cho người lao động ký hợp đồng",
                "structure": "[DOCUMENT] VB-100\n[ARTICLE] Điều 1.",
                "text": "Điều 1. Người lao động ký hợp đồng xác định thời hạn tại doanh nghiệp sản xuất được hưởng trợ cấp thôi việc khi chấm dứt hợp đồng hợp pháp. Mức chi trả tính theo mỗi năm làm việc thực tế bằng nửa tháng tiền lương bình quân sáu tháng liền kề trước khi nghỉ.",
                "unit_ids": ["100:article:1#0", "100:article:1#1"],
                "char_count": 250,
            },
            {
                "article_key": "200:2",
                "doc_id": "200",
                "doc_number": "VB-200",
                "doc_title": "Văn bản 200",
                "label": "2",
                "heading": "Khấu trừ thời gian tham gia quỹ thất nghiệp",
                "structure": "[DOCUMENT] VB-200\n[ARTICLE] Điều 2.",
                "text": "Điều 2. Thời gian làm việc để tính trợ cấp thôi việc không bao gồm thời gian người lao động đã tham gia bảo hiểm thất nghiệp theo quy định pháp luật.",
                "unit_ids": ["200:article:2#0"],
                "char_count": 155,
            },
            {
                "article_key": "300:3",
                "doc_id": "300",
                "doc_number": "VB-300",
                "doc_title": "Văn bản 300",
                "label": "3",
                "heading": "Xác định bình quân tiền lương làm căn cứ",
                "structure": "[DOCUMENT] VB-300\n[ARTICLE] Điều 3.",
                "text": "Điều 3. Tiền lương làm căn cứ tính trợ cấp là bình quân tiền lương theo hợp đồng của sáu tháng liền kề trước khi người lao động nghỉ việc và trừ thời gian nghỉ không hưởng lương.",
                "unit_ids": ["300:article:3#0"],
                "char_count": 182,
            },
        ],
        "total_chars": 587,
        "total_units": 4,
        "anchor_range": ["2021-03-01", "2025-12-30"],
        "latest_year": 2025,
        "source_query_ids": ["official-qa:q_dup_1"],
    }


def _gen_reply(
    query: str = "Tôi nghỉ việc sau nhiều năm ký hợp đồng tại xưởng sản xuất thì khoản tiền nhận được tính thế nào?",
    conclusion: str = "Khoản chi trả tính theo năm làm việc thực tế trừ giai đoạn đóng quỹ và nhân bình quân sáu tháng.",
    spans: dict[str, str] | None = None,
) -> str:
    default_spans = {
        "100:1": "được hưởng trợ cấp thôi việc khi chấm dứt hợp đồng hợp pháp",
        "200:2": "không bao gồm thời gian người lao động đã tham gia bảo hiểm thất nghiệp",
        "300:3": "bình quân tiền lương theo hợp đồng của sáu tháng liền kề trước khi người lao động nghỉ việc",
    }
    use_spans = spans or default_spans
    return json.dumps(
        {
            "skip": False,
            "query": query,
            "conclusion": conclusion,
            "primary_article": "100:1",
            "evidence": [
                {
                    "article_key": k,
                    "role": "chinh: căn cứ hưởng" if k == "100:1" else f"phu: điều kiện {k}",
                    "source_span": v,
                }
                for k, v in use_spans.items()
            ],
        },
        ensure_ascii=False,
    )


def test_joint_conclusion_required():
    seed = _three_article_seed()

    # Trường hợp 1: judge đủ nguồn báo không phải joint_conclusion (hai vế giải độc lập)
    def call_not_joint(model, messages, max_tokens):
        if model == "gen":
            return _gen_reply()
        return json.dumps(
            {
                "supported_with_all": True,
                "joint_conclusion": False,
                "secondary_hidden": True,
                "realistic": True,
                "leak": False,
                "reason": "Câu hỏi ghép hai vế độc lập.",
            }
        )

    r1 = sma.generate_attempt(seed, "att:1", call_not_joint, "gen", "judge")
    assert r1["status"] == "FAIL"
    assert r1["joint_conclusion"] is False
    assert r1["fail_reason"] == "JUDGE_NOT_JOINT"

    # Trường hợp 2: judge đủ nguồn OK, nhưng bỏ một Điều vẫn giữ được kết luận
    calls_count = [0]

    def call_redundant(model, messages, max_tokens):
        calls_count[0] += 1
        if model == "gen":
            return _gen_reply()
        if calls_count[0] == 2:
            return json.dumps(
                {
                    "supported_with_all": True,
                    "joint_conclusion": True,
                    "secondary_hidden": True,
                    "realistic": True,
                    "leak": False,
                    "reason": "Đạt đủ nguồn.",
                }
            )
        # Ở lượt bỏ Điều thứ hai (200:2), judge báo vẫn kết luận được mà không cần Điều đó
        user_txt = messages[-1]["content"]
        if "200:2" not in user_txt:
            return json.dumps({"supported": True, "reason": "Vẫn đủ căn cứ kết luận."})
        return json.dumps({"supported": False, "reason": "Thiếu căn cứ."})

    r2 = sma.generate_attempt(seed, "att:2", call_redundant, "gen", "judge")
    assert r2["status"] == "FAIL"
    assert r2["supported_with_all"] is True
    assert r2["supported_without"]["200:2"] is True
    assert r2["fail_reason"] == "JUDGE_SUPPORTED_WITHOUT_ARTICLE"

    # Trường hợp 3: đủ nguồn đạt, secondary_hidden=False => bị loại
    def call_exposed(model, messages, max_tokens):
        if model == "gen":
            return _gen_reply()
        return json.dumps(
            {
                "supported_with_all": True,
                "joint_conclusion": True,
                "secondary_hidden": False,
                "realistic": True,
                "leak": False,
                "reason": "Nêu thẳng chủ đề Điều phụ.",
            }
        )

    r3 = sma.generate_attempt(seed, "att:3", call_exposed, "gen", "judge")
    assert r3["status"] == "FAIL"
    assert r3["secondary_hidden"] is False

    # Trường hợp 4: đủ nguồn đạt và bỏ bất kỳ Điều nào đều False => OK
    idx = [0]

    def call_valid(model, messages, max_tokens):
        idx[0] += 1
        if model == "gen":
            return _gen_reply()
        if idx[0] == 2:
            return json.dumps(
                {
                    "supported_with_all": True,
                    "joint_conclusion": True,
                    "secondary_hidden": True,
                    "realistic": True,
                    "leak": False,
                    "reason": "Đạt toàn bộ.",
                }
            )
        return json.dumps(
            {"supported": False, "reason": "Thiếu Điều bị bỏ nên không kết luận được."}
        )

    r4 = sma.generate_attempt(seed, "att:4", call_valid, "gen", "judge")
    assert r4["status"] == "OK"
    assert r4["supported_with_all"] is True and r4["joint_conclusion"] is True
    assert r4["secondary_hidden"] is True
    assert r4["supported_without"] == {"100:1": False, "200:2": False, "300:3": False}
    assert r4["api_calls"] == 5  # 1 gen + 1 full judge + 3 leave-one-out


def test_source_span_and_date(tmp_path):
    root = _build_fixture_root(tmp_path)
    run = tmp_path / "run_span_date"
    run.mkdir(parents=True, exist_ok=True)
    seed = _three_article_seed()
    _write_jsonl(run / "seeds.jsonl", [seed])

    def make_ok_attempt(attempt_id, variant_index, query, anchor, spans):
        return {
            "attempt_id": attempt_id,
            "seed_id": seed["seed_id"],
            "variant_index": variant_index,
            "prompt_revision": sma.PROMPT_REVISION,
            "article_count": 3,
            "status": "OK",
            "query": query,
            "conclusion": "Kết luận thống nhất.",
            "primary_article": "100:1",
            "secondary_articles": ["200:2", "300:3"],
            "evidence": [
                {"article_key": k, "role": "chinh" if k == "100:1" else "phu", "source_span": v}
                for k, v in spans.items()
            ],
            "form": "KE_TINH_HUONG",
            "anchor": anchor,
            "hints": {},
            "supported_with_all": True,
            "joint_conclusion": True,
            "secondary_hidden": True,
            "realistic": True,
            "leak": False,
            "supported_without": {"100:1": False, "200:2": False, "300:3": False},
            "api_calls": 5,
            "model": "gen",
            "judge_model": "judge",
        }

    # Mẫu 1: Hợp lệ hoàn toàn, span có NFD + nhiều khoảng trắng/xuống dòng vẫn phải khớp sau chuẩn hóa
    nfd_span = "được   hưởng\ntrợ  cấp   thôi   việc   khi   chấm   dứt   hợp   đồng"
    # Mẫu 2: Span sai (không nằm trong nguồn)
    # Mẫu 3: Span quá ngắn (< MIN_SPAN_CHARS)
    # Mẫu 4: query_time = 2026-01-10 khiến Điều 300:3 (valid_to=2025-12-31) hết hiệu lực tại ngày hỏi!
    # Lưu ý câu hỏi khớp nhóm văn bản nhiễu để Điều phụ 200:2 & 300:3 nằm ngoài top 10 BM25
    valid_q = "Tháng 5/2023 công nhân xưởng dệt làm việc nhiều năm khi rời xưởng nghỉ việc thì tính quyền lợi hưởng ra sao?"
    expired_q = (
        "Tháng 1/2026 công nhân xưởng dệt làm việc nhiều năm khi rời xưởng nghỉ việc thì nhận gì?"
    )
    attempts = [
        make_ok_attempt(
            "att:ok_nfd",
            0,
            valid_q,
            "2023-05-10",
            {
                "100:1": nfd_span,
                "200:2": "không bao gồm thời gian người lao động đã tham gia bảo hiểm thất nghiệp",
                "300:3": "bình quân tiền lương theo hợp đồng của sáu tháng liền kề trước khi người lao động nghỉ việc",
            },
        ),
        make_ok_attempt(
            "att:bad_span",
            1,
            "Nếu công nhân xây dựng chấm dứt hợp đồng lao động đúng hạn thì chế độ thanh toán tính ra sao?",
            None,
            {
                "100:1": "đoạn trích bịa hoàn toàn không có trong điều luật này",
                "200:2": "không bao gồm thời gian người lao động đã tham gia bảo hiểm thất nghiệp",
                "300:3": "bình quân tiền lương theo hợp đồng của sáu tháng liền kề trước khi người lao động nghỉ việc",
            },
        ),
        make_ok_attempt(
            "att:short_span",
            2,
            "Công nhân cơ khí chuẩn bị chấm dứt hợp đồng có thời hạn cần biết quy định chi trả khoản nghỉ việc.",
            None,
            {
                "100:1": "trợ cấp thôi việc",  # quá ngắn
                "200:2": "không bao gồm thời gian người lao động đã tham gia bảo hiểm thất nghiệp",
                "300:3": "bình quân tiền lương theo hợp đồng của sáu tháng liền kề trước khi người lao động nghỉ việc",
            },
        ),
        make_ok_attempt(
            "att:expired_date",
            3,
            expired_q,
            "2026-01-10",
            {
                "100:1": "được hưởng trợ cấp thôi việc khi chấm dứt hợp đồng hợp pháp",
                "200:2": "không bao gồm thời gian người lao động đã tham gia bảo hiểm thất nghiệp",
                "300:3": "bình quân tiền lương theo hợp đồng của sáu tháng liền kề trước khi người lao động nghỉ việc",
            },
        ),
    ]
    _write_jsonl(run / "attempts.jsonl", attempts)

    report = sma.filter_candidates(root, run)
    accepted = [
        json.loads(line)
        for line in (run / "accepted.jsonl").read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    assert len(accepted) == 1
    assert accepted[0]["attempt_id"] == "att:ok_nfd"
    assert accepted[0]["query_time"] == "2023-05-10"
    assert accepted[0]["article_count"] == 3
    assert report["drop_reasons"]["INVALID_SOURCE_SPAN"] == 2
    assert (
        report["drop_reasons"].get("YEAR_AFTER_VALIDITY", 0)
        + report["drop_reasons"].get("ARTICLE_NOT_IN_FORCE", 0)
        >= 1
    )


def test_source_span_and_date_drops_inforce_expired_even_with_same_year(tmp_path):
    """Kiểm riêng trường hợp năm giống nhau (2025) nhưng ngày hỏi sau valid_to của một positive."""
    root = _build_fixture_root(tmp_path)
    run = tmp_path / "run_inforce"
    run.mkdir(parents=True, exist_ok=True)
    # 300:3 hết hiệu lực ngày 2025-12-31, trong cùng năm 2025 với anchor="2025-12-31" -> as_of < valid_to là False!
    seed = {**_three_article_seed(), "latest_year": 2025}
    _write_jsonl(run / "seeds.jsonl", [seed])
    _write_jsonl(
        run / "attempts.jsonl",
        [
            {
                "attempt_id": "att:exp_2025",
                "seed_id": seed["seed_id"],
                "variant_index": 0,
                "prompt_revision": sma.PROMPT_REVISION,
                "article_count": 3,
                "status": "OK",
                "query": "Tháng 12/2025 người làm hợp đồng ở xưởng dệt may muốn nghỉ việc thì nhận khoản gì?",
                "conclusion": "Kết luận.",
                "primary_article": "100:1",
                "secondary_articles": ["200:2", "300:3"],
                "evidence": [
                    {
                        "article_key": "100:1",
                        "role": "chinh",
                        "source_span": "được hưởng trợ cấp thôi việc khi chấm dứt hợp đồng hợp pháp",
                    },
                    {
                        "article_key": "200:2",
                        "role": "phu",
                        "source_span": "không bao gồm thời gian người lao động đã tham gia bảo hiểm thất nghiệp",
                    },
                    {
                        "article_key": "300:3",
                        "role": "phu",
                        "source_span": "bình quân tiền lương theo hợp đồng của sáu tháng liền kề trước khi người lao động nghỉ việc",
                    },
                ],
                "form": "NGAN",
                "anchor": "2025-12-31",
                "hints": {},
                "supported_with_all": True,
                "joint_conclusion": True,
                "secondary_hidden": True,
                "realistic": True,
                "leak": False,
                "supported_without": {"100:1": False, "200:2": False, "300:3": False},
                "api_calls": 5,
                "model": "gen",
                "judge_model": "judge",
            }
        ],
    )
    report = sma.filter_candidates(root, run)
    assert report["accepted_count"] == 0
    assert report["drop_reasons"]["ARTICLE_NOT_IN_FORCE"] == 1


def test_resume_keeps_completed_attempts(tmp_path):
    run = tmp_path / "run_resume"
    run.mkdir(parents=True, exist_ok=True)
    seed = _three_article_seed()
    _write_jsonl(run / "seeds.jsonl", [seed])
    queue = [
        {
            "attempt_id": "att:done_ok",
            "seed_id": seed["seed_id"],
            "variant_index": 0,
            "article_count": 3,
        },
        {
            "attempt_id": "att:was_err",
            "seed_id": seed["seed_id"],
            "variant_index": 1,
            "article_count": 3,
        },
        {
            "attempt_id": "att:new",
            "seed_id": seed["seed_id"],
            "variant_index": 2,
            "article_count": 3,
        },
    ]
    _write_jsonl(run / "pilot_queue.jsonl", queue)
    _write_jsonl(
        run / "attempts.jsonl",
        [
            {
                "attempt_id": "att:done_ok",
                "seed_id": seed["seed_id"],
                "variant_index": 0,
                "status": "OK",
            },
            {
                "attempt_id": "att:was_err",
                "seed_id": seed["seed_id"],
                "variant_index": 1,
                "status": "ERROR",
                "error_type": "HTTP_503",
            },
        ],
    )

    called_ids = []

    def fake_call(model, messages, max_tokens):
        if model == "gen":
            return _gen_reply()
        if "5 tiêu chí độc lập" in messages[-1]["content"]:
            return json.dumps(
                {
                    "supported_with_all": True,
                    "joint_conclusion": True,
                    "secondary_hidden": True,
                    "realistic": True,
                    "leak": False,
                    "reason": "ok",
                }
            )
        return json.dumps({"supported": False, "reason": "no"})

    # Theo dõi attempt nào được chạy lại qua wrapper hoặc kết quả run_generate
    summary = sma.run_generate(
        run,
        model="gen",
        judge_model="judge",
        call=fake_call,
        limit=3,
        workers=1,
        on_attempt=lambda att_id: called_ids.append(att_id),
    )
    assert called_ids == ["att:was_err", "att:new"]
    assert summary["resumed_skipped"] == 1
    assert summary["executed"] == 2
    rows = [
        json.loads(l)
        for l in (run / "attempts.jsonl").read_text(encoding="utf-8").splitlines()
        if l.strip()
    ]
    latest = {r["attempt_id"]: r for r in rows}
    assert latest["att:done_ok"]["status"] == "OK"
    assert latest["att:was_err"]["status"] != "ERROR"
    assert latest["att:new"]["status"] != "ERROR"


def test_dedup_checks_protected_and_internal_near_duplicates(tmp_path):
    root = _build_fixture_root(tmp_path)
    run = tmp_path / "run_dedup"
    run.mkdir(parents=True, exist_ok=True)
    seed = _three_article_seed()
    _write_jsonl(run / "seeds.jsonl", [seed])

    # 1. Xác nhận nội dung eval và source_query gốc không bao giờ lọt vào payload gửi cho model
    sent_payloads: list[str] = []

    def spy_call(model, messages, max_tokens):
        sent_payloads.extend(m["content"] for m in messages)
        if model == "gen":
            return _gen_reply()
        return json.dumps(
            {
                "supported_with_all": False,
                "joint_conclusion": False,
                "secondary_hidden": False,
                "realistic": True,
                "leak": False,
                "reason": "x",
            }
        )

    sma.generate_attempt(seed, "att:spy", spy_call, "gen", "judge")
    joined_payloads = "\n".join(sent_payloads)
    assert "Hỏi gốc về trợ cấp thôi việc" not in joined_payloads
    for eval_file in ("dev", "test", "test_indist", "dev_b", "test_b", "eval_full"):
        for r in (
            json.loads(l) for l in (root / "datasets" / f"{eval_file}.jsonl").open(encoding="utf-8")
        ):
            assert r["query"] not in joined_payloads

    # 2. Kiểm tra khử trùng nội bộ (gần trùng nhau giữa 2 câu mới), trùng câu train gốc, và gần trùng tập eval
    def make_ok(aid, vi, query, anchor=None):
        return {
            "attempt_id": aid,
            "seed_id": seed["seed_id"],
            "variant_index": vi,
            "prompt_revision": sma.PROMPT_REVISION,
            "article_count": 3,
            "status": "OK",
            "query": query,
            "conclusion": "Kết luận.",
            "primary_article": "100:1",
            "secondary_articles": ["200:2", "300:3"],
            "evidence": [
                {
                    "article_key": "100:1",
                    "role": "chinh",
                    "source_span": "được hưởng trợ cấp thôi việc khi chấm dứt hợp đồng hợp pháp",
                },
                {
                    "article_key": "200:2",
                    "role": "phu",
                    "source_span": "không bao gồm thời gian người lao động đã tham gia bảo hiểm thất nghiệp",
                },
                {
                    "article_key": "300:3",
                    "role": "phu",
                    "source_span": "bình quân tiền lương theo hợp đồng của sáu tháng liền kề trước khi người lao động nghỉ việc",
                },
            ],
            "form": "NGAN",
            "anchor": anchor,
            "hints": {},
            "supported_with_all": True,
            "joint_conclusion": True,
            "secondary_hidden": True,
            "realistic": True,
            "leak": False,
            "supported_without": {"100:1": False, "200:2": False, "300:3": False},
            "api_calls": 5,
            "model": "gen",
            "judge_model": "judge",
        }

    base_q = "Công nhân xưởng dệt làm việc nhiều năm khi rời xưởng nghỉ việc thì tính quyền lợi hưởng ra sao?"
    near_internal_q = "Công nhân xưởng dệt làm việc nhiều năm khi rời xưởng nghỉ việc thì tính quyền lợi hưởng ra sao ạ?"
    near_train_q = (
        "Hỏi gốc về trợ cấp thôi việc khi nghỉ việc ở công ty sản xuất năm 2023 thế nào ạ?"
    )
    near_devb_q = "Câu hỏi riêng thuộc tập dev_b về chế độ nghỉ dưỡng sức sau khi sinh mổ tại bệnh viện công lập ạ."
    near_evalfull_q = "Câu hỏi riêng thuộc tập eval_full về thời hiệu giải quyết tranh chấp lao động cá nhân tại tòa án ạ."

    _write_jsonl(
        run / "attempts.jsonl",
        [
            make_ok("att:keep", 0, base_q),
            make_ok("att:dup_int", 1, near_internal_q),
            make_ok("att:dup_train", 2, near_train_q, anchor="2023-05-10"),
            make_ok("att:dup_devb", 3, near_devb_q),
            make_ok("att:dup_ef", 4, near_evalfull_q),
        ],
    )

    report = sma.filter_candidates(root, run)
    accepted = [
        json.loads(line)
        for line in (run / "accepted.jsonl").read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    assert [a["attempt_id"] for a in accepted] == ["att:keep"]
    assert report["drop_reasons"]["NEAR_DUPLICATE_INTERNAL"] == 1
    assert report["drop_reasons"]["NEAR_DUPLICATE_PROTECTED"] == 3


def test_dieu_phu_de_gate_and_pilot_report(tmp_path):
    """Kiểm tra cổng độ khó BM25 `dieu_phu_de`, thống kê `pilot_report.json` và `pilot_sample20.md`."""
    root = _build_fixture_root(tmp_path)
    run = tmp_path / "run_bm25"
    run.mkdir(parents=True, exist_ok=True)
    seed = _three_article_seed()
    _write_jsonl(run / "seeds.jsonl", [seed])

    # Câu 1 nhắc rõ cụm từ khóa đặc trưng của Điều phụ 200:2 ("bảo hiểm thất nghiệp") & 300:3 ("sáu tháng liền kề") => rớt cổng dieu_phu_de
    # Câu 2 chỉ nhắc từ ngữ tự nhiên về hoàn cảnh xưởng may (không nhắc cụm BM25 của Điều phụ) => qua cổng dieu_phu_de
    q_easy_sec = "Người lao động tham gia bảo hiểm thất nghiệp có mức bình quân tiền lương theo hợp đồng sáu tháng liền kề khi nghỉ việc ra sao?"
    q_hard_sec = "Chị công nhân xưởng dệt sắp hết hợp đồng làm việc nhiều năm thì cách tính quyền lợi khi rời xưởng dựa vào yếu tố gì?"

    def mk(aid, vi, q):
        return {
            "attempt_id": aid,
            "seed_id": seed["seed_id"],
            "variant_index": vi,
            "prompt_revision": sma.PROMPT_REVISION,
            "article_count": 3,
            "status": "OK",
            "query": q,
            "conclusion": "Kết luận.",
            "primary_article": "100:1",
            "secondary_articles": ["200:2", "300:3"],
            "evidence": [
                {
                    "article_key": "100:1",
                    "role": "chinh",
                    "source_span": "được hưởng trợ cấp thôi việc khi chấm dứt hợp đồng hợp pháp",
                },
                {
                    "article_key": "200:2",
                    "role": "phu",
                    "source_span": "không bao gồm thời gian người lao động đã tham gia bảo hiểm thất nghiệp",
                },
                {
                    "article_key": "300:3",
                    "role": "phu",
                    "source_span": "bình quân tiền lương theo hợp đồng của sáu tháng liền kề trước khi người lao động nghỉ việc",
                },
            ],
            "form": "NGAN",
            "anchor": None,
            "hints": {},
            "supported_with_all": True,
            "joint_conclusion": True,
            "secondary_hidden": True,
            "realistic": True,
            "leak": False,
            "supported_without": {"100:1": False, "200:2": False, "300:3": False},
            "api_calls": 5,
            "model": "gen",
            "judge_model": "judge",
        }

    _write_jsonl(
        run / "attempts.jsonl", [mk("att:easy", 0, q_easy_sec), mk("att:hard", 1, q_hard_sec)]
    )
    report = sma.filter_candidates(root, run)
    assert report["drop_reasons"].get("dieu_phu_de") == 1
    assert report["accepted_count"] == 1
    assert (run / "pilot_report.json").exists()
    assert (run / "pilot_sample20.md").exists()
    sample_md = (run / "pilot_sample20.md").read_text(encoding="utf-8")
    assert q_hard_sec in sample_md
    assert "CHÍNH" in sample_md or "chính" in sample_md.lower()
    # Không tự chấm tiêu chí (c)
    assert report["acceptance_criteria"]["criterion_c"]["status"] == "PENDING_HUMAN_REVIEW"


def test_bm25_ranking_includes_non_article_units(tmp_path):
    """Unit loại section/whole vẫn phải được tính vào xếp hạng BM25 giống eval_retrieval/bm25_difficulty."""
    root = tmp_path / "r7_non_art"
    root.mkdir(parents=True, exist_ok=True)
    docs = [_make_doc("100"), _make_doc("200")]
    units = [
        _make_unit(
            "100",
            "1",
            "Điều 1. Người lao động làm ca đêm được trả thêm phụ cấp.",
            heading="Tiền lương làm ca đêm",
        ),
        _make_unit(
            "200",
            "2",
            "Điều 2. Bảo hiểm thất nghiệp loại trừ khoảng thời gian đã nhận trợ cấp một lần.",
            heading="Bảo hiểm thất nghiệp đặc thù",
        ),
    ]
    # 10 unit loại section/whole có chứa từ khóa "thất nghiệp một lần" đứng trên Điều 200:2
    for i in range(1, 12):
        doc_id = f"9{i:02d}"
        docs.append(_make_doc(doc_id))
        kind = "section" if i % 2 == 0 else "whole"
        lbl = f"{kind}:{i}"
        txt = f"Mục {i} quy định về bảo hiểm thất nghiệp một lần và thủ tục chi trả trợ cấp."
        units.append(
            {
                "unit_id": f"{doc_id}:{lbl}#0",
                "provision_id": f"{doc_id}:{lbl}",
                "article_key": f"VB-{doc_id}::{lbl}",
                "kind": kind,
                "doc_id": doc_id,
                "doc_number": f"VB-{doc_id}",
                "doc_type": "Thông tư",
                "issue_date": "2021-01-01",
                "valid_from": "2021-01-01",
                "valid_to": None,
                "eff_status": "CHL",
                "end_known": True,
                "part": 0,
                "n_parts": 1,
                "heading": txt,
                "text_raw": txt,
                "retrieval_text": f"[DOCUMENT] VB-{doc_id}\n{txt}",
            }
        )
    _write_jsonl(root / "documents.jsonl", docs)
    _write_jsonl(root / "units.jsonl", units)
    _write_jsonl(root / "article_equiv.jsonl", [])
    (root / "split_articles.json").write_text(
        json.dumps({"seed": 20261118, "a_dev": [], "a_test": []}), encoding="utf-8"
    )
    (root / "train_package" / "train").mkdir(parents=True, exist_ok=True)
    (root / "train_package" / "train" / "exclude_negative_articles.json").write_text(
        "[]", encoding="utf-8"
    )
    _write_jsonl(
        root / "train_package" / "train" / "pairs.jsonl",
        [
            {
                "query_id": "official-qa:q_bm25",
                "query": "Làm ca đêm có ảnh hưởng tới bảo hiểm thất nghiệp một lần không?",
                "query_time": "2023-01-01",
                "origin": "OFFICIAL_QA",
                "split": "train",
                "positives": ["100:article:1#0", "200:article:2#0"],
                "negatives": [],
            }
        ],
    )
    build_bm25(root)

    run = tmp_path / "run_non_art"
    sma.build_seeds(root, run)
    seed = json.loads((run / "seeds.jsonl").read_text(encoding="utf-8").splitlines()[0])
    _write_jsonl(
        run / "attempts.jsonl",
        [
            {
                "attempt_id": "att:non_art",
                "seed_id": seed["seed_id"],
                "variant_index": 0,
                "prompt_revision": sma.PROMPT_REVISION,
                "article_count": 2,
                "status": "OK",
                "query": "Tôi làm thêm ca đêm và muốn hỏi về bảo hiểm thất nghiệp một lần thủ tục chi trả ra sao?",
                "conclusion": "Kết luận.",
                "primary_article": "100:1",
                "secondary_articles": ["200:2"],
                "evidence": [
                    {
                        "article_key": "100:1",
                        "role": "chinh",
                        "source_span": "Người lao động làm ca đêm được trả thêm phụ cấp",
                    },
                    {
                        "article_key": "200:2",
                        "role": "phu",
                        "source_span": "Bảo hiểm thất nghiệp loại trừ khoảng thời gian đã nhận trợ cấp một lần",
                    },
                ],
                "form": "NGAN",
                "anchor": None,
                "hints": {},
                "supported_with_all": True,
                "joint_conclusion": True,
                "secondary_hidden": True,
                "realistic": True,
                "leak": False,
                "supported_without": {"100:1": False, "200:2": False},
                "api_calls": 4,
                "model": "gen",
                "judge_model": "judge",
            }
        ],
    )
    report = sma.filter_candidates(root, run)
    # 11 unit section/whole đứng trên 200:2 nên 200:2 phải đứng hạng >= 12 (> 10) và KHÔNG bị loại bởi dieu_phu_de
    assert report["accepted_count"] == 1
    acc = json.loads((run / "accepted.jsonl").read_text(encoding="utf-8").splitlines()[0])
    assert acc["bm25_rank"]["200:2"] > 10


def test_prompt_revisions_and_check_field():
    # Mặc định khôi phục đúng v2 khớp SHA256 của generate_manifest.json vòng 1, vẫn giữ v3 để tái lập
    assert sma.PROMPT_REVISION == "v2"
    assert sma.PROMPT_SHA256 == "d4086bf26ff8cc2c940239b482cbcd497fb2228246f344dad180339d3d874335"
    assert (
        sma.get_prompt_profile("v3")["sha256"]
        == "32e63907b824e7b7be63c65bf5ec3701501025d61e9fc3296f0b91c5c78add4c"
    )
    seed = _three_article_seed()
    for form in ("NGAN", "KE_TINH_HUONG", "XAC_NHAN", "THU_TUC"):
        p = {
            "form": form,
            "angle": sma.VARIANT_ANGLES[0],
            "hints": {"role": None, "sector": None, "place": None},
            "anchor": None,
            "examples": [],
        }
        prompt_v2 = sma.build_generation_prompt(seed, p, prompt_revision="v2")
        assert "QUY TẮC GIẤU ĐIỀU PHỤ" in prompt_v2
        assert "CẤM SUY DIỄN NGOÀI VĂN BẢN" not in prompt_v2

        prompt_v3 = sma.build_generation_prompt(seed, p, prompt_revision="v3")
        assert "hỏi 1 đến 2 ý liên quan" not in prompt_v3
        assert "CẤM SUY DIỄN NGOÀI VĂN BẢN" in prompt_v3

    # Kiểm tra parser hỗ trợ thêm trường `check` và vẫn tương thích JSON cũ không có `check`
    payload_with_check = json.dumps(
        {
            "skip": False,
            "check": "Đủ dữ kiện, mỗi Điều giữ một mắt xích, không suy diễn ngoài.",
            "query": "Tôi nghỉ việc sau nhiều năm thì khoản trợ cấp tính thế nào?",
            "conclusion": "Tính theo quy định kết hợp cả ba Điều.",
            "primary_article": "100:1",
            "evidence": [
                {"article_key": "100:1", "role": "chinh", "source_span": "x" * 25},
                {"article_key": "200:2", "role": "phu", "source_span": "y" * 25},
                {"article_key": "300:3", "role": "phu", "source_span": "z" * 25},
            ],
        },
        ensure_ascii=False,
    )
    parsed = sma._parse_generation_payload(payload_with_check, ["100:1", "200:2", "300:3"])
    assert parsed["gen_check"].startswith("Đủ dữ kiện")


def test_pilot2_queue_and_comparison_report(tmp_path):
    root = _build_fixture_root(tmp_path)
    seeds_path = tmp_path / "seeds_pool.jsonl"
    # Tạo 4 seed bậc 2 và 1 seed bậc 3 (seed bậc 2 có 2 cái đã dùng ở vòng 1, 2 cái chưa dùng)
    base_art = _three_article_seed()["articles"]
    pool_seeds = [
        {
            "seed_id": f"mseed:d2_{i}",
            "article_count": 2,
            "articles": base_art[:2],
            "total_chars": 400,
            "total_units": 3,
            "anchor_range": None,
            "latest_year": 2025,
            "source_query_ids": ["q1"],
        }
        for i in range(4)
    ] + [
        {
            "seed_id": "mseed:d3_0",
            "article_count": 3,
            "articles": base_art,
            "total_chars": 587,
            "total_units": 4,
            "anchor_range": ["2021-03-01", "2025-12-30"],
            "latest_year": 2025,
            "source_query_ids": ["q2"],
        }
    ]
    _write_jsonl(seeds_path, pool_seeds)

    prev_attempts = tmp_path / "prev_attempts.jsonl"
    _write_jsonl(
        prev_attempts,
        [
            {"attempt_id": "mseed:d2_0:v0:v2", "seed_id": "mseed:d2_0", "variant_index": 0},
            {"attempt_id": "mseed:d2_1:v0:v2", "seed_id": "mseed:d2_1", "variant_index": 0},
            {"attempt_id": "mseed:d3_0:v0:v2", "seed_id": "mseed:d3_0", "variant_index": 0},
        ],
    )

    # Nhánh 1: bậc 2 đủ seed chưa dùng (cần 2, có 2 fresh) -> chỉ chọn mseed:d2_2, mseed:d2_3;
    # bậc 3 hết seed mới (cần 1, 0 fresh) -> chọn mseed:d3_0 với variant_index=1
    out_q = tmp_path / "pilot2_q"
    weights_orig = sma.WEIGHTS.copy()
    try:
        sma.WEIGHTS.clear()
        sma.WEIGHTS.update({2: 2, 3: 1})
        receipt = sma.build_pilot2_queue(seeds_path, [prev_attempts], out_q, pilot_total=3)
    finally:
        sma.WEIGHTS.clear()
        sma.WEIGHTS.update(weights_orig)

    q_rows = [
        json.loads(l)
        for l in (out_q / "pilot_queue.jsonl").read_text(encoding="utf-8").splitlines()
        if l.strip()
    ]
    assert len(q_rows) == 3
    d2_picked = [r for r in q_rows if r["article_count"] == 2]
    d3_picked = [r for r in q_rows if r["article_count"] == 3]
    assert {r["seed_id"] for r in d2_picked} == {"mseed:d2_2", "mseed:d2_3"}
    assert all(r["variant_index"] == 0 and r["is_fresh_seed"] for r in d2_picked)
    assert d3_picked[0]["seed_id"] == "mseed:d3_0"
    assert d3_picked[0]["variant_index"] == 1
    assert d3_picked[0]["is_fresh_seed"] is False
    assert all(r["attempt_id"].endswith(f":{sma.PROMPT_REVISION}") for r in q_rows)
    assert receipt["fresh_seeds_by_degree"] == {"2": 2}
    assert receipt["reused_seeds_by_degree"] == {"3": 1}

    # Kiểm tra filter_candidates ghi pilot2_report.json, pilot2_sample20.md và comparison_with_pilot1
    p1_report = tmp_path / "p1_report.json"
    p1_report.write_text(
        json.dumps(
            {
                "attempts_total": 100,
                "accepted_count": 16,
                "pass_rate": 0.16,
                "total_api_calls": 233,
                "status_counts": {"BO_QUA": 18, "FAIL": 62, "OK": 20},
                "fail_subreasons": {"JUDGE_NOT_JOINT": 24, "JUDGE_UNSUPPORTED_WITH_ALL": 31},
                "drop_reasons": {"dieu_phu_de": 4},
                "by_degree": {"2": {"tried": 71, "accepted": 13, "pass_rate": 0.1831}},
                "bm25": {"pilot_pre_dieu_phu_de": {"best_excluded": {"sec_top10_rate": 0.0}}},
                "acceptance_criteria": {
                    "criterion_a": {"passed": False},
                    "criterion_b": {"passed": True},
                    "auto_criteria_passed": False,
                },
            }
        ),
        encoding="utf-8",
    )
    run2 = tmp_path / "run_p2"
    run2.mkdir(parents=True, exist_ok=True)
    seed3 = _three_article_seed()
    _write_jsonl(run2 / "seeds.jsonl", [seed3])
    _write_jsonl(
        run2 / "attempts.jsonl",
        [
            {
                "attempt_id": "att:p2_ok",
                "seed_id": seed3["seed_id"],
                "variant_index": 0,
                "prompt_revision": sma.PROMPT_REVISION,
                "article_count": 3,
                "status": "OK",
                "query": "Chị công nhân xưởng dệt sắp hết hợp đồng làm việc nhiều năm thì cách tính quyền lợi khi rời xưởng dựa vào yếu tố gì?",
                "conclusion": "Kết luận.",
                "primary_article": "100:1",
                "secondary_articles": ["200:2", "300:3"],
                "evidence": [
                    {
                        "article_key": "100:1",
                        "role": "chinh",
                        "source_span": "được hưởng trợ cấp thôi việc khi chấm dứt hợp đồng hợp pháp",
                    },
                    {
                        "article_key": "200:2",
                        "role": "phu",
                        "source_span": "không bao gồm thời gian người lao động đã tham gia bảo hiểm thất nghiệp",
                    },
                    {
                        "article_key": "300:3",
                        "role": "phu",
                        "source_span": "bình quân tiền lương theo hợp đồng của sáu tháng liền kề trước khi người lao động nghỉ việc",
                    },
                ],
                "form": "NGAN",
                "anchor": None,
                "hints": {},
                "supported_with_all": True,
                "joint_conclusion": True,
                "secondary_hidden": True,
                "realistic": True,
                "leak": False,
                "supported_without": {"100:1": False, "200:2": False, "300:3": False},
                "api_calls": 5,
                "model": "gen",
                "judge_model": "judge",
            }
        ],
    )
    rep2 = sma.filter_candidates(
        root,
        run2,
        report_filename="pilot2_report.json",
        sample_filename="pilot2_sample20.md",
        compare_report=p1_report,
    )
    assert (run2 / "pilot2_report.json").exists()
    assert (run2 / "pilot2_sample20.md").exists()
    assert rep2["acceptance_criteria"]["criterion_c"]["sample_file"] == str(
        run2 / "pilot2_sample20.md"
    )
    cmp = rep2["comparison_with_pilot1"]
    assert cmp["pilot1_accepted_count"] == 16
    assert cmp["pilot2_accepted_count"] == 1
    assert cmp["fail_subreasons"]["JUDGE_NOT_JOINT"] == {"pilot1": 24, "pilot2": 0, "delta": -24}


def test_full_queue_merge_and_final_caps(tmp_path):
    root = _build_fixture_root(tmp_path)
    base_art = _three_article_seed()["articles"]
    seeds_path = tmp_path / "full_seeds.jsonl"
    # 1 seed bậc 2 (6 biến thể: 0..5) và 2 seed bậc 4 (mỗi seed 3 biến thể: 0..2)
    seeds_data = [
        {
            "seed_id": "mseed:f_d2",
            "article_count": 2,
            "articles": base_art[:2],
            "total_chars": 400,
            "total_units": 3,
            "anchor_range": None,
            "latest_year": 2025,
            "source_query_ids": ["q1"],
        },
        {
            "seed_id": "mseed:f_d4a",
            "article_count": 4,
            "articles": base_art + [base_art[0]],  # fixture chỉ dùng cho queue & cap test
            "total_chars": 700,
            "total_units": 5,
            "anchor_range": None,
            "latest_year": 2025,
            "source_query_ids": ["q2"],
        },
        {
            "seed_id": "mseed:f_d4b",
            "article_count": 4,
            "articles": base_art + [base_art[1]],
            "total_chars": 700,
            "total_units": 5,
            "anchor_range": None,
            "latest_year": 2025,
            "source_query_ids": ["q3"],
        },
    ]
    _write_jsonl(seeds_path, seeds_data)

    # Vòng 1 đã xong mseed:f_d2:v0:v2 (OK) và mseed:f_d4a:v0:v2 (FAIL), còn mseed:f_d4b:v0:v2 bị ERROR -> phải giữ lại trong hàng đợi
    p1_attempts = tmp_path / "p1_attempts.jsonl"
    _write_jsonl(
        p1_attempts,
        [
            {
                "attempt_id": "mseed:f_d2:v0:v2",
                "seed_id": "mseed:f_d2",
                "variant_index": 0,
                "prompt_revision": "v2",
                "article_count": 2,
                "status": "OK",
                "api_calls": 4,
            },
            {
                "attempt_id": "mseed:f_d4a:v0:v2",
                "seed_id": "mseed:f_d4a",
                "variant_index": 0,
                "prompt_revision": "v2",
                "article_count": 4,
                "status": "FAIL",
                "fail_reason": "JUDGE_NOT_JOINT",
                "api_calls": 2,
            },
            {
                "attempt_id": "mseed:f_d4b:v0:v2",
                "seed_id": "mseed:f_d4b",
                "variant_index": 0,
                "prompt_revision": "v2",
                "article_count": 4,
                "status": "ERROR",
                "api_calls": 1,
            },
        ],
    )

    out_full = tmp_path / "full_run"
    q_receipt = sma.build_full_queue(seeds_path, [p1_attempts], out_full, prompt_revision="v2")
    # Tổng: 1*6 + 2*3 = 12; bỏ 2 lượt đã xong (f_d2:v0 và f_d4a:v0) -> còn 10 lượt
    assert q_receipt["total_combinations"] == 12
    assert q_receipt["excluded_done_attempts"] == 2
    assert q_receipt["queue_total"] == 10
    q_rows = [
        json.loads(l)
        for l in (out_full / "pilot_queue.jsonl").read_text(encoding="utf-8").splitlines()
        if l.strip()
    ]
    q_aids = {r["attempt_id"] for r in q_rows}
    assert "mseed:f_d2:v0:v2" not in q_aids
    assert "mseed:f_d4a:v0:v2" not in q_aids
    assert "mseed:f_d4b:v0:v2" in q_aids
    assert sum(1 for r in q_rows if r["seed_id"] == "mseed:f_d2") == 5  # v1..v5

    # Kiểm thử filter + gộp vòng 1 + khử gần trùng nội bộ ưu tiên vòng 1 + áp trần per-seed & trần bậc
    seed3 = _three_article_seed()
    seed2 = {
        "seed_id": "mseed:cap_d2",
        "article_count": 2,
        "articles": base_art[:2],
        "total_chars": 400,
        "total_units": 3,
        "anchor_range": None,
        "latest_year": 2025,
        "source_query_ids": ["q_d2"],
    }
    seed2_b = {
        **seed2,
        "seed_id": "mseed:cap_d2_b",
    }
    run_merge = tmp_path / "run_merge"
    run_merge.mkdir(parents=True, exist_ok=True)
    _write_jsonl(run_merge / "seeds.jsonl", [seed2, seed2_b, seed3])

    def mk_ok(aid, seed_obj, vi, q):
        arts = [a["article_key"] for a in seed_obj["articles"]]
        spans = {
            "100:1": "được hưởng trợ cấp thôi việc khi chấm dứt hợp đồng hợp pháp",
            "200:2": "không bao gồm thời gian người lao động đã tham gia bảo hiểm thất nghiệp",
            "300:3": "bình quân tiền lương theo hợp đồng của sáu tháng liền kề trước khi người lao động nghỉ việc",
        }
        return {
            "attempt_id": aid,
            "seed_id": seed_obj["seed_id"],
            "variant_index": vi,
            "prompt_revision": "v2",
            "article_count": seed_obj["article_count"],
            "status": "OK",
            "query": q,
            "conclusion": "Kết luận.",
            "primary_article": "100:1",
            "secondary_articles": arts[1:],
            "evidence": [
                {
                    "article_key": k,
                    "role": "chinh" if k == "100:1" else "phu",
                    "source_span": spans[k],
                }
                for k in arts
            ],
            "form": "NGAN",
            "anchor": None,
            "hints": {},
            "supported_with_all": True,
            "joint_conclusion": True,
            "secondary_hidden": True,
            "realistic": True,
            "leak": False,
            "supported_without": dict.fromkeys(arts, False),
            "api_calls": 4,
            "model": "gen",
            "judge_model": "judge",
        }

    p1_att = tmp_path / "p1_merge_attempts.jsonl"
    p1_acc = tmp_path / "p1_merge_accepted.jsonl"
    q_p1 = "Chị công nhân xưởng dệt làm việc nhiều năm sắp rời công ty thì tính quyền lợi hưởng ra sao?"
    _write_jsonl(p1_att, [mk_ok("mseed:cap_d2:v0:v2", seed2, 0, q_p1)])
    _write_jsonl(p1_acc, [{"attempt_id": "mseed:cap_d2:v0:v2"}])

    # Lô mới có:
    # - cap_d2 v1 gần trùng với vòng 1 -> bị loại NEAR_DUPLICATE_INTERNAL
    # - cap_d2 v2, v3 khác nội dung (nhắc bối cảnh "xưởng dệt" để 19 văn bản nhiễu đứng top 10 trên Điều phụ 200:2/300:3) ->
    #   per-seed bậc 2 tối đa 2 (giữ v0 vòng 1 + v2); v3 rớt CAPPED_PER_SEED
    # - cap_d2_b v0 khác nội dung -> tổng bậc 2 có 3 (v0 cap_d2, v0 cap_d2_b, v2 cap_d2); áp degree_caps[2]=2 -> v2 rớt CAPPED_BY_DEGREE_QUOTA
    # - seed3 v0 và v1 khác nội dung -> per-seed bậc 3 tối đa 2 nên giữ cả 2
    _write_jsonl(
        run_merge / "attempts.jsonl",
        [
            mk_ok("mseed:cap_d2:v1:v2", seed2, 1, q_p1 + " ạ"),
            mk_ok(
                "mseed:cap_d2:v2:v2",
                seed2,
                2,
                "Cô thợ may áo sơ mi tại xưởng dệt làm việc nhiều năm sắp hết hạn văn bản thỏa thuận thì khoản hỗ trợ tính thế nào?",
            ),
            mk_ok(
                "mseed:cap_d2:v3:v2",
                seed2,
                3,
                "Anh thợ sửa máy tại xưởng dệt làm việc nhiều năm ở ca đêm muốn biết khoản hỗ trợ lúc chia tay bạn bè.",
            ),
            mk_ok(
                "mseed:cap_d2_b:v0:v2",
                seed2_b,
                0,
                "Bác tổ trưởng vận hành xưởng dệt làm việc nhiều năm chuẩn bị kết thúc công việc sau mười mùa thu hoạch.",
            ),
            mk_ok(
                "mseed:test_3art:v0:v2",
                seed3,
                0,
                "Chị thủ kho nguyên liệu xưởng dệt làm việc nhiều năm sắp rời vị trí sau bảy năm công tác ở tỉnh.",
            ),
            mk_ok(
                "mseed:test_3art:v1:v2",
                seed3,
                1,
                "Anh kỹ thuật viên kéo sợi xưởng dệt làm việc nhiều năm chuẩn bị chuyển chỗ khác cần hỏi quyền lợi cá nhân.",
            ),
        ],
    )

    rep = sma.filter_candidates(
        root,
        run_merge,
        report_filename="full_report.json",
        extra_attempts=[p1_att],
        prioritize_accepted=[p1_acc],
        final_filename="final_accepted.jsonl",
        degree_caps={2: 2, 3: 5, 4: 15, 5: 8, 6: 2},
    )
    final_rows = [
        json.loads(l)
        for l in (run_merge / "final_accepted.jsonl").read_text(encoding="utf-8").splitlines()
        if l.strip()
    ]
    final_aids = {r["attempt_id"] for r in final_rows}
    # Vòng 1 luôn giữ, v1 gần trùng bị loại, v2 giữ qua per-seed nhưng rớt degree_caps[2]=2 (ưu tiên v0 của cap_d2 & cap_d2_b)
    assert "mseed:cap_d2:v0:v2" in final_aids
    assert "mseed:cap_d2_b:v0:v2" in final_aids
    assert "mseed:cap_d2:v2:v2" not in final_aids
    assert rep["drop_reasons"]["NEAR_DUPLICATE_INTERNAL"] == 1
    assert rep["drop_reasons"]["CAPPED_PER_SEED"] == 1
    assert rep["drop_reasons"]["CAPPED_BY_DEGREE_QUOTA"] == 1
    assert rep["reused_attempts_count"] == 1
    assert rep["new_attempts_count"] == 6
    assert rep["final_accepted_count"] == 4
    assert rep["final_counts_by_degree"]["2"] == 2
    assert rep["final_counts_by_degree"]["3"] == 2
