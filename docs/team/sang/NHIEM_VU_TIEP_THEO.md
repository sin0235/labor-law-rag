# Nhiệm vụ tiếp theo: Sáng (model)

Chi tiết và lý do nằm trong `docs/TRAIN_PAIRS_CONTRACT.md`. Phạm vi sửa: `src/labor_law_rag/indexing/`, `retrieval/dense.py`, `retrieval/c1_pipeline.py`, `src/labor_law_rag/training/` (mới), scorer hai tầng. Chỉ đọc: `evaluation/`, `cross_document/`, `temporal/`, `data/`. `pyproject.toml` chỉ đề xuất, Toàn duyệt.

1. Kiểm môi trường Kaggle (làm đầu tiên): VnCoreNLP/RDRSegmenter có chạy được không (cần Java), phiên bản cài, thời gian tách từ toàn corpus. Nếu không chạy được, báo Toàn quyết phương án thay thế. Mốc M2.
2. Tách từ cho PhoBERT: thêm trường `preprocessing` (ví dụ `rdrsegmenter@<version>` hoặc `null`) vào dense manifest và spec `dense_model`; builder index và encode query dùng cùng bước này; runtime từ chối khi lệch; BGE-M3 giữ `null`, manifest cũ không có trường hiểu là `null`; có test lệch.
3. Trainer InfoNCE (`src/labor_law_rag/training/dense.py`, dùng sentence-transformers đã có):
   - đọc `train/pairs.jsonl` hoặc `train/pairs_dpr.jsonl` và units trong `corpus/`; loss InfoNCE trung bình trên các positive;
   - mask in-batch bằng `labor_law_rag.evaluation.train_mining.in_batch_masked(view, positives, unit_id)`; dùng cùng luật cho mọi backbone và cả hai công thức dữ liệu;
   - unit dài hơn `max_seq_length`: chia window như lúc dựng index, điểm của unit là max qua các window (không chọn riêng một window);
   - câu không còn negative không tham gia loss;
   - chọn checkpoint theo recall trên dev; báo riêng dev chính thức (`OFFICIAL_QA`) và dev phụ tổng hợp (`SYNTHETIC`), không gộp;
   - receipt ghi sha256 input, cấu hình, seed, phiên bản thư viện, đường cong dev; test fixture giả nhỏ chạy CPU.
4. Notebook Kaggle smoke train: vài trăm bước cho mỗi backbone (PhoBERT, BGE-M3) trên fixture; kiểm loss giảm, lưu checkpoint, đẩy HF private lấy commit SHA, dựng index bằng `--model-name`, nạp qua `C1Pipeline(dense_model=...)`.
5. Scorer hai tầng cho mọi mốc Q2 dựa trên `scripts/score_version_panels.py` (mở `SYSTEMS` ra khỏi `("B0", "C1")`), có test; giữ panel `CURRENT_VERIFIED`/`CURRENT_UNVERIFIED` và đọc panel đóng băng qua `--frozen eval_set.jsonl --frozen-set PRIMARY_OFFICIAL_QA` để panel không đổi theo lần chạy (panel nằm ở `eval/panels.jsonl`, nhãn ở `eval/<tên tập>/labels.jsonl`; không dùng `eval/` để train, mining hay chọn checkpoint).

Dữ liệu từ Toàn (mốc M3, đã chốt): train pairs v2 (`train/pairs.jsonl`, `train/pairs_dpr.jsonl`, `train/receipt.json`) và bộ eval (`eval/`) trong dataset `phctontrn/vn-labor-law-rag-c1-v49` (Kaggle) hoặc `sin0235/vn-labor-law-rag-c1-v49` (Hugging Face); sha256 từng file trong `FREEZE.json`. Sau mục 3-4 xong, Toàn khóa ngân sách và chạy 4 ô x 3 seed.

Ràng buộc chung: không đưa credential vào notebook/log/output; GPU, model, embedding chạy trên Kaggle, local chỉ smoke test nhỏ; chỉ thao tác namespace `expand`.
