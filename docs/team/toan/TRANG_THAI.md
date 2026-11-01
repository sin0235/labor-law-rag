# Trạng thái: Trần Phúc Toàn (dữ liệu)

Cập nhật 01/11/2026. Trạng thái xác định từ code, manifest và receipt trong repo; phần chạy trên Kaggle ghi rõ chưa có kết quả.

## Đã xong

- Pool Q&A chính thức `official_qa_pool_2026-11-01_v1`: 486 câu đủ điều kiện (`artifacts/runs/expand/official_qa_pool_2026-11-01/build_pool.py`).
- Split v2 (Điều tách rời, ép Điều của hai panel cũ về eval): 178 EVAL / 252 TRAIN / 56 bỏ (`split_pool.py`).
- Đầu vào train v2 (`build_train_inputs.py`): positive theo distant supervision (WEAK_TRAIN_LABEL), 165 train / 41 dev trước khi lọc thêm.
- Seed câu tổng hợp: 15.845 seed từ corpus C1 v49, ngoài Điều eval/dev (`build_seeds.py`). Generator đã chọn: Qwen3-14B-AWQ.
- Mining negative `N_LEX`/`N_STRUCT`/`N_TEMP` trong `src/labor_law_rag/evaluation/train_mining.py` (có test), lọc false negative BGE-M3 zero-shot ngưỡng 0,95 trong `fnfilter/`.
- Đã vá lỗ hổng rò rỉ: bảo vệ cấp văn bản (`protect`), guard không trùng/gần trùng câu eval, loại 8 câu lương hưu khỏi train (rule `pension_benefit` của scope v2), dev phụ tổng hợp khoảng 5% Điều. Sau vá trên mẫu: train official 155, dev official 41.
- Hợp đồng dữ liệu cho Sáng: `docs/TRAIN_PAIRS_CONTRACT.md`.
- Scorer có thêm panel `CURRENT_VERIFIED`/`CURRENT_UNVERIFIED` (`scripts/score_version_panels.py --units`).
- `scripts/kaggle_provision_index.py` đã bỏ `UserSecretsClient`, lấy token từ `gh.env`.

## Đã bàn giao (M3, bản v1)

- Sinh câu tổng hợp xong (14.809 câu giữ lại), lọc false negative xong trên Kaggle. Bản v1 ở `data/processed/expand/training/train_pairs_2026-11-01_v1/` (14.836 câu, N_TEMP 150 negative trên 152 câu), đã đẩy vào dataset duy nhất `llllluuuuu/tlcn-shared-corpus-v49`, thư mục `training/`, kèm `training/CURRENT.json`.

## Đang chạy

- Kernel `llllluuuuu/tlcn-synth-qa-ntemp`: sinh 8 câu cho mỗi trong 162 seed có thể sinh N_TEMP (`build_seeds_ntemp.py`, `kernel_ntemp/`). Mục đích: tăng số câu có N_TEMP. Sau khi xong: lọc, ghép với câu đã có, dựng lại candidates, chạy lại fnfilter, đẩy bản v2 thay v1.

## Số liệu cần nhớ

- Eval mới 178 câu: 51 CURRENT (30 VERIFIED, 21 UNVERIFIED), 12 MIXED, 115 STALE (quy tắc panel của `score_version_panels.py`, mốc 2026-09-04).
- Mở rộng corpus lao động nước ngoài (152/2020, 70/2023, 219/2025) đã hoãn, ghi chú ở `docs/plans/` cục bộ (không nằm trong Git).

## Rủi ro mở

- Câu synthetic mới chỉ chạy end-to-end trên mẫu 56 câu; chưa chạy trên đầu ra full.
- Dev chính thức chỉ 41 câu; dev phụ là dữ liệu tổng hợp.
- Interval UNKNOWN (valid_to rỗng) bị scorer coi là chưa kết thúc; 21 câu CURRENT chỉ nhờ điều này.
- Token GitHub trong `gh.env` từng hiện trong log phiên làm việc; cần thu hồi và cấp lại.
