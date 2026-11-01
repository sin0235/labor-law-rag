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
- Bộ eval đã đóng băng (01/11/2026): `data/processed/expand/evaluation/eval_freeze_2026-11-01_v1/` (`eval_set.jsonl` + `manifest.json`, dựng bằng `scripts/freeze_eval_set.py`). Bộ chính cho Q1/Q2: 178 câu Q&A chính thức. Panel tính tại mốc 2026-09-04, độc lập với output hệ thống: CURRENT 51 (CURRENT_VERIFIED 30, CURRENT_UNVERIFIED 21), MIXED 12, STALE 115. Bảng chính là CURRENT (51 câu) và luôn báo kèm hai phần VERIFIED/UNVERIFIED; STALE và MIXED là panel phụ. Hai panel cũ (fair v32 176 câu, holdout 133 câu) chỉ báo phụ vì đã lộ cho phát triển C1.
- Scorer có thêm panel `CURRENT_VERIFIED`/`CURRENT_UNVERIFIED` (`scripts/score_version_panels.py --units`).
- `scripts/kaggle_provision_index.py` đã bỏ `UserSecretsClient`, lấy token từ `gh.env`.

## Đã bàn giao (M3, bản v2 active)

- Sinh câu tổng hợp xong (14.809 câu), sinh thêm 966 câu cho 162 seed N_TEMP (kernel `tlcn-synth-qa-ntemp`), lọc false negative xong trên Kaggle. Bản v2 ở `data/processed/expand/training/train_pairs_2026-11-01_v2/` (15.732 câu, N_TEMP 1.028 negative trên 1.017 câu train, kernel không có RUN_FAILURE), đã chốt và đẩy vào gói duy nhất `phctontrn/vn-labor-law-rag-c1-v49` trên Kaggle (private) và `sin0235/vn-labor-law-rag-c1-v49` trên Hugging Face (private); hai nơi từng có nội dung giống hệt (nay Kaggle có thêm `runtime/`), `FREEZE.json` ghi sha256 từng file; gói gồm `corpus/`, `train/` (v2) và `eval/` (bộ chính 178 câu và hai panel cũ, kèm gold nên private); v1 không nằm trong gói. Gói dựng bằng `scripts/build_training_release.py`; thẻ dữ liệu `docs/DATA_CARD.md`.

- Chốt corpus và dataset (01/11/2026): một gói duy nhất (corpus C1 v49, train v2, eval đóng băng, seed, `fnfilter.py`) trên Kaggle `phctontrn/vn-labor-law-rag-c1-v49` và Hugging Face `sin0235/vn-labor-law-rag-c1-v49`, private, `FREEZE.json` ghi sha256 từng file. Kích thước 52/52 file khớp trên Kaggle; sha256 đầy đủ khớp trên HF. Kernel sinh câu và lọc false negative đã đổi sang tài khoản `phctontrn` nhưng chưa chạy lại.

## Đang chạy trên Kaggle (01/11/2026, chưa có kết quả)

- Gói duy nhất đã thêm `runtime/` (code theo commit, index C1 đủ dense BGE-M3, index B0 và nguồn B0, cấu hình graph C1) ở phiên bản mới của `phctontrn/vn-labor-law-rag-c1-v49`; bản Hugging Face chưa đồng bộ `runtime/`.
- `tlcn-eval-full` (T4 x2): B0 và C1 trong một notebook trên 178 câu PRIMARY, checkpoint từng câu, giữ `RUN_FAILURE`; `results.jsonl` đã chiếu sang khóa Điều, trace đầy đủ ở `traces.jsonl.gz`.
- `tlcn-eval-q2-notrain` (T4 x2): hai mốc Q2 không cần train, `C1-BM25` (khe dense rỗng) và `C1-AITeamVN` (nguyên checkpoint `AITeamVN/Vietnamese_Embedding`, revision `dea33aa1ab339f38d66ae0a40e6c40e0a9249568`), dùng bundle dựng bởi `tlcn-c1-dense-aiteamvn` (đã xong, 26.103 unit, 26.107 vector).
- Chấm: `score_version_panels.py --systems` rồi `score_paired_by_query.py --group CURRENT`.
- Giới hạn đã biết: gói không có 61 trong 67 file lineage stage3 của graph C1 (giữ 6, gồm ba file mapping version bắt buộc cho edge `HAS_VERSION`), nên runner thu hẹp `input_hashes` trong bản chép graph và dừng nếu thiếu ba file đó. Lượt eval đầu chạy khi gói chưa có ba file nên mất toàn bộ edge `HAS_VERSION` của C1 và đã bị bỏ (checksum nodes, edges, ledger của graph vẫn được kiểm); chạy lại stage3 từ stage2 v48 tái tạo đúng units B0 nhưng 5.768 trong 26.103 unit C1 khác `retrieval_text`, nên giữ bản đóng băng v49 (xem `docs/DATA_CARD.md`).

## Số liệu cần nhớ

- Eval mới 178 câu: 51 CURRENT (30 VERIFIED, 21 UNVERIFIED), 12 MIXED, 115 STALE (quy tắc panel của `score_version_panels.py`, mốc 2026-09-04).
- Mở rộng corpus lao động nước ngoài (152/2020, 70/2023, 219/2025) đã hoãn, ghi chú ở `docs/plans/` cục bộ (không nằm trong Git).

## Rủi ro mở

- Câu synthetic mới chỉ chạy end-to-end trên mẫu 56 câu; chưa chạy trên đầu ra full.
- Dev chính thức chỉ 41 câu; dev phụ là dữ liệu tổng hợp.
- Interval UNKNOWN (valid_to rỗng) bị scorer coi là chưa kết thúc; 21 câu CURRENT chỉ nhờ điều này.
- Token GitHub trong `gh.env` từng hiện trong log phiên làm việc; cần thu hồi và cấp lại.
