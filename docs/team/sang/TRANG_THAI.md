# Trạng thái: Sáng (model)

Cập nhật 01/11/2026. Xác định từ code trong repo (`src/`, `scripts/`, `tests/`); không có báo cáo chạy Kaggle của phần này nên không suy ra kết quả.

## Đã có trong repo

- `C1Pipeline` nhận `dense_model {name, revision}` (commit `3b1cd60`): bundle provision và dense index ghi `model_name`, runtime từ chối khi bundle, dense manifest và spec lệch nhau; encoder khác BGE-M3 dùng `index_type=DENSE_SENTENCE_TRANSFORMER`; overlap window co theo `max_seq_length`. Có test mốc PhoBERT. Đây là tiền đề cho mục 2 và 3 bên dưới.
- Scorer cấp Điều có hai tầng `pre_rerank` và `post_rerank` cho B0 và C1 (`scripts/score_version_panels.py`).
- Một nguồn dữ liệu duy nhất cho Sáng: Kaggle dataset private `llllluuuuu/tlcn-shared-corpus-v49` (cần được thêm làm collaborator). Corpus ở `shared_corpus_v49/`, dữ liệu train ở `training/`; `training/CURRENT.json` chỉ bản active. Mọi thay đổi dữ liệu của Toàn được đẩy lên dataset này dưới dạng thư mục mới, không ghi đè bản cũ.
- Hợp đồng dữ liệu train: `docs/TRAIN_PAIRS_CONTRACT.md`.

## Chưa thấy trong repo

- Báo cáo kiểm môi trường Kaggle cho tách từ (VnCoreNLP/RDRSegmenter, Java): chưa có (mốc M2).
- Trường `preprocessing` trong dense manifest và spec `dense_model`, kèm kiểm lệch: chưa có (không có `rdrsegmenter` hay `preprocessing` trong `src/`).
- Trainer InfoNCE: `src/labor_law_rag/training/` chưa tồn tại.
- Notebook Kaggle smoke train cho PhoBERT và BGE-M3: chưa có.
- Scorer hai tầng cho mọi mốc Q2 (C1-BM25, C1-PhoBERT, C1, P1): `SYSTEMS` trong scorer hiện cố định `("B0", "C1")`.

## Dữ liệu train từ Toàn

Mốc M3 (bản v1) đã bàn giao ngày 01/11/2026, nằm trong dataset trên ở `training/train_pairs_2026-11-01_v1/`:

- `train_pairs.jsonl` sha256 `bc8e2e8409ab65e05e5b241ee121184f771d072dacb7cef4eb011a89e34a7d19`;
- `train_pairs_dpr.jsonl` sha256 `c3748b28d06e926ca5631d671d42c561ae71fd69be833cb2a820dc12effe4392`;
- `receipt.json` ghi sha256 đầu vào, cấu hình lọc false negative, số câu và số negative theo loại.

Mỗi file 14.836 câu (train/OFFICIAL_QA 146, dev/OFFICIAL_QA 41, dev/SYNTHETIC 766, train/SYNTHETIC 13.883). `train_pairs.jsonl` có 861 câu không còn negative sau lọc (không tham gia loss). N_TEMP chỉ có 150 negative trên 152 câu vì corpus chỉ có 167 identity nhiều version; vì vậy kết luận về N_TEMP trong so sánh P1 và DPR chỉ được nêu ở mức yếu.

Toàn đang sinh thêm câu hỏi cho các unit có N_TEMP và sẽ đẩy bản v2 thay v1 (cùng schema, cùng dev chính thức). Khi v2 lên, `training/CURRENT.json` đổi sang v2. Sáng có thể viết trainer và smoke train trên v1; chỉ chạy 4 ô chính thức trên bản active.
