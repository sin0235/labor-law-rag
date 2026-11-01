# Trạng thái: Sáng (model)

Cập nhật 01/11/2026. Xác định từ code trong repo (`src/`, `scripts/`, `tests/`); không có báo cáo chạy Kaggle của phần này nên không suy ra kết quả.

## Đã có trong repo

- `C1Pipeline` nhận `dense_model {name, revision}` (commit `3b1cd60`): bundle provision và dense index ghi `model_name`, runtime từ chối khi bundle, dense manifest và spec lệch nhau; encoder khác BGE-M3 dùng `index_type=DENSE_SENTENCE_TRANSFORMER`; overlap window co theo `max_seq_length`. Có test mốc PhoBERT. Đây là tiền đề cho mục 2 và 3 bên dưới.
- Scorer cấp Điều có hai tầng `pre_rerank` và `post_rerank` cho B0 và C1 (`scripts/score_version_panels.py`).
- Data dùng chung đã đẩy lên Kaggle dataset private `llllluuuuu/tlcn-shared-corpus-v49` (cần được thêm làm collaborator).
- Hợp đồng dữ liệu train: `docs/TRAIN_PAIRS_CONTRACT.md`.

## Chưa thấy trong repo

- Báo cáo kiểm môi trường Kaggle cho tách từ (VnCoreNLP/RDRSegmenter, Java): chưa có (mốc M2).
- Trường `preprocessing` trong dense manifest và spec `dense_model`, kèm kiểm lệch: chưa có (không có `rdrsegmenter` hay `preprocessing` trong `src/`).
- Trainer InfoNCE: `src/labor_law_rag/training/` chưa tồn tại.
- Notebook Kaggle smoke train cho PhoBERT và BGE-M3: chưa có.
- Scorer hai tầng cho mọi mốc Q2 (C1-BM25, C1-PhoBERT, C1, P1): `SYSTEMS` trong scorer hiện cố định `("B0", "C1")`.

## Dữ liệu train từ Toàn

Chưa bàn giao `train_pairs.jsonl` thật (mốc M3). Đang chờ lượt sinh câu tổng hợp trên Kaggle xong. Trong lúc chờ dùng fixture giả theo schema trong hợp đồng.
