# Hợp đồng dữ liệu train `train/pairs.jsonl`

Hợp đồng giữa người làm dữ liệu (Trần Phúc Toàn) và người làm model (Sáng). Schema và luật nền được Trần Phúc Toàn duyệt ngày 01/11/2026. Các luật mask in-batch, dev phụ tổng hợp, loại câu lương hưu và bảo vệ cấp văn bản được thêm sau đó theo ủy quyền "chọn hướng tốt nhất"; Trần Phúc Toàn đã duyệt cả bốn luật ngày 03/11/2026.

## Nơi lấy dữ liệu (không nằm trong Git)

- Một dataset duy nhất cho người làm model: Kaggle private `phctontrn/vn-labor-law-rag-c1-v49` và bản giống hệt trên Hugging Face private `sin0235/vn-labor-law-rag-c1-v49`. Corpus (units, sparse, graph của snapshot C1 v49) nằm ở `corpus/`; `FREEZE.json` ghi sha256 từng file; thẻ dữ liệu: `docs/DATA_CARD.md`.
- `train/pairs.jsonl`, `train/pairs_dpr.jsonl` và `train/receipt.json` (tên cũ: `train_pairs.jsonl`, `train_pairs_dpr.jsonl`): cùng dataset trên; bộ đánh giá nằm ở `eval/` của cùng gói. sha256 từng file nằm trong `FREEZE.json`. Không đưa vào repo.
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
- Bàn giao hai file cùng câu, cùng positive, cùng split (lưới 2 x 2, proposal 2.4.5): `train/pairs.jsonl` (negative đề xuất: `N_LEX`/`N_STRUCT`/`N_TEMP`, lọc false negative) và `train/pairs_dpr.jsonl` (chỉ `N_LEX`, không lọc; gọi là cột "DPR có mask" vì in-batch negative vẫn qua mask). Bốn lượt train = {mmBERT, BGE-M3} x {hai file}, cùng ngân sách tinh chỉnh và 3 seed.
- Mask in-batch (cả hai công thức, mọi backbone): item của câu khác trong batch không được làm negative của câu hiện tại nếu `labor_law_rag.evaluation.train_mining.in_batch_masked(view, positives, unit_id)` trả True (cùng Điều, trùng văn bản chuẩn hóa, hoặc quan hệ cấu trúc/dẫn chiếu VERIFIED với positive). Positive đã loại unit trùng văn bản với Điều eval/dev (`protect`); câu hết positive không vào train.
- Dev: `split=dev` gồm dev chính thức (`origin=OFFICIAL_QA`, tín hiệu chọn checkpoint chính, cỡ nhỏ) và dev phụ tổng hợp (`origin=SYNTHETIC`, khoảng 5% Điều có câu tổng hợp, tách rời Điều với train). Báo hai chỉ số dev riêng, không gộp; không dùng dev để chọn giữa C1-mmBERT và P1 ngoài early stopping cùng luật cho mọi lượt. Câu Q&A chính thức về lương hưu (rule `pension_benefit` của scope v2) không vào train.
- Luật chung cho mọi backbone khi unit dài hơn `max_seq_length` (trên 26.103 unit v49, mmBERT cần chia window cho 91 unit ở 2048 token và 490 unit ở 1024 token; PhoBERT 256 token có 18.959 unit dài hơn giới hạn, đã bị thay): chia window như lúc dựng index; điểm của một unit (positive hoặc negative) = max qua các window của nó, khớp cách gộp lúc suy luận. Không chọn riêng một window làm positive.
- Nếu cần đổi schema thì hai người thống nhất trước. Người đổi phải sửa fixture của Sáng trong cùng commit.

## Luật loss và giới hạn khi diễn giải (02/11/2026; bốn luật mask in-batch, dev phụ, loại câu lương hưu, bảo vệ cấp văn bản đã duyệt 03/11/2026; phần còn lại chờ Trần Phúc Toàn xem lại)

Cài đặt nằm ở `src/labor_law_rag/training/losses.py`; kiểm trên batch thật (64 câu, `in_batch_masked` thật) cho thấy mỗi câu có khoảng 279 in-batch negative so với khoảng 3,5 hard negative.

- Mọi câu train tham gia loss, kể cả 784 câu (5,4%) của `train/pairs.jsonl` không còn hard negative sau lọc: chúng dùng in-batch negative sau mask. Cả hai công thức dùng đúng cùng tập 14.605 câu train, nên lưới 2 x 2 không lệch tập câu. Chỉ câu không còn negative nào bị bỏ.
- Temperature lưới {0,02; 0,05} cho cả hai backbone (BGE-M3 gốc huấn luyện với giá trị nhỏ; chưa kiểm nguồn nên để dev quyết).
- Train gồm 99,0% câu `SYNTHETIC` (14.463 trên 14.605), 142 câu `OFFICIAL_QA`. Loss không đặt trọng số theo `origin`; mọi báo cáo tách `origin`. Dev chính thức chỉ 41 câu nên nhiễu, cần báo khoảng tin cậy.
- Hai công thức khác nhau không chỉ ở loại negative: `pairs.jsonl` có trung bình 3,8 hard negative mỗi câu (0 đến 7), `pairs_dpr.jsonl` luôn 3. Khác biệt có thể một phần do số negative; logger ghi `neg_count/<loại>` để tách.
- Số in-batch negative mỗi câu cũng khác giữa hai công thức (đo 03/11/2026, batch 64 câu: 286,3 với `pairs.jsonl` so với 241,3 với `pairs_dpr.jsonl`) vì pool batch gồm cả hard negative của câu khác, và `pairs.jsonl` có thêm `N_STRUCT`/`N_TEMP`. Đây là biến nhiễu thứ hai của lưới 2 x 2, cần nêu cùng chênh lệch số hard negative. Mask in-batch chỉ loại khoảng 0,07% item với batch ngẫu nhiên.
- Lọc false negative loại 63.460 trên 122.558 ứng viên (52%), ngưỡng 0,95 theo điểm BGE-M3 gốc; negative còn lại là những cái BGE-M3 vốn xếp thấp hơn, nên P1 ít học được các cặp khó nhất. Đây là đánh đổi có chủ ý.
- `N_TEMP` chỉ 1.028 negative trên 1.017 câu (khoảng 7% câu train); hiệu ứng lên recall nhỏ và khó đo, temporal hard filter của C1 vẫn quyết định hiệu lực.
- Điểm unit nhiều window lấy max: gradient chỉ qua window cao nhất, nên positive có thể được kéo bằng window không chứa căn cứ. Logger ghi `windows_per_unit` và `split_unit_frac`.

