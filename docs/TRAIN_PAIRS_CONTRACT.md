# Hợp đồng dữ liệu train `train_pairs.jsonl`

Hợp đồng giữa người làm dữ liệu (Trần Phúc Toàn) và người làm model (Sáng). Schema và luật nền được Trần Phúc Toàn duyệt ngày 01/11/2026. Các luật mask in-batch, dev phụ tổng hợp, loại câu lương hưu và bảo vệ cấp văn bản được thêm sau đó theo ủy quyền "chọn hướng tốt nhất" và chờ Trần Phúc Toàn xem lại.

## Nơi lấy dữ liệu (không nằm trong Git)

- Một dataset duy nhất cho người làm model: Kaggle private `phctontrn/vn-labor-law-rag-c1-v49` và bản giống hệt trên Hugging Face private `sin0235/vn-labor-law-rag-c1-v49`. Corpus (units, sparse, graph của snapshot C1 v49) nằm ở `corpus/`; `FREEZE.json` ghi sha256 từng file; thẻ dữ liệu: `docs/DATA_CARD.md`.
- `train_pairs.jsonl`, `train_pairs_dpr.jsonl` và receipt: cùng dataset trên, thư mục `training/<tên bản>/`; `training/CURRENT.json` chỉ bản active (hiện là `train_pairs_2026-11-01_v2`). Bản mới ghi thư mục mới, không ghi đè. sha256 nằm trong receipt. Không đưa vào repo.
- Code tạo dữ liệu (nằm trong Git): `artifacts/runs/expand/official_qa_pool_2026-11-01/` (pool, split, `build_train_inputs.py`), `artifacts/runs/expand/synthetic_qa_2026-11-01/` (`build_seeds.py`, `kernel_full/gen.py`, `filter_synthetic.py`, `build_candidates.py`, `fnfilter/`), `src/labor_law_rag/evaluation/train_mining.py` (mask, `protect`, `in_batch_masked`, ba loại negative).

## Hợp đồng

Mỗi dòng là một câu hỏi:

```json
{
  "query_id": "str, duy nhất",
  "query": "str, văn bản gốc chưa tách từ",
  "query_time": "YYYY-MM-DD hoặc null",
  "split": "train | dev",
  "family_id": "str, dùng cho group split",
  "origin": "OFFICIAL_QA | SYNTHETIC",
  "positives": ["unit_id", "..."],
  "negatives": [{"unit_id": "str", "type": "N_LEX | N_STRUCT | N_TEMP"}]
}
```

- `unit_id` và văn bản lấy từ units của provision bundle (`unit_id`, `retrieval_text`), cùng snapshot với index C1. Trainer nạp text theo `unit_id`, không chép text vào file này.
- Kèm theo file là receipt: sha256 của file, sha256 units, code revision, số câu theo split/origin, số negative theo loại và số mẫu bị loại theo lý do.
- `positives` có thể nhiều phần tử, vì loss là InfoNCE trung bình trên các positive.
- Bàn giao hai file cùng câu, cùng positive, cùng split (lưới 2 x 2, proposal 2.4.5): `train_pairs.jsonl` (negative đề xuất: `N_LEX`/`N_STRUCT`/`N_TEMP`, lọc false negative) và `train_pairs_dpr.jsonl` (chỉ `N_LEX`, không lọc). Bốn lượt train = {PhoBERT, BGE-M3} x {hai file}, cùng ngân sách tinh chỉnh và 3 seed.
- Mask in-batch (cả hai công thức, mọi backbone): item của câu khác trong batch không được làm negative của câu hiện tại nếu `labor_law_rag.evaluation.train_mining.in_batch_masked(view, positives, unit_id)` trả True (cùng Điều, trùng văn bản chuẩn hóa, hoặc quan hệ cấu trúc/dẫn chiếu VERIFIED với positive). Positive đã loại unit trùng văn bản với Điều eval/dev (`protect`); câu hết positive không vào train.
- Dev: `split=dev` gồm dev chính thức (`origin=OFFICIAL_QA`, tín hiệu chọn checkpoint chính, cỡ nhỏ) và dev phụ tổng hợp (`origin=SYNTHETIC`, khoảng 5% Điều có câu tổng hợp, tách rời Điều với train). Báo hai chỉ số dev riêng, không gộp; không dùng dev để chọn giữa C1-PhoBERT và P1 ngoài early stopping cùng luật cho mọi lượt. Câu Q&A chính thức về lương hưu (rule `pension_benefit` của scope v2) không vào train.
- Luật chung cho mọi backbone khi unit dài hơn `max_seq_length` (PhoBERT gặp khoảng 16% unit): chia window như lúc dựng index; điểm của một unit (positive hoặc negative) = max qua các window của nó, khớp cách gộp lúc suy luận. Không chọn riêng một window làm positive.
- Nếu cần đổi schema thì hai người thống nhất trước. Người đổi phải sửa fixture của Sáng trong cùng commit.
