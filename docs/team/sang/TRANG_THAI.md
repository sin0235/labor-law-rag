# Trạng thái: Sáng (model)

Cập nhật 01/11/2026. Xác định từ code trong repo (`src/`, `scripts/`, `tests/`); không có báo cáo chạy Kaggle của phần này nên không suy ra kết quả.

## Đã có trong repo

- `C1Pipeline` nhận `dense_model {name, revision}` (commit `3b1cd60`): bundle provision và dense index ghi `model_name`, runtime từ chối khi bundle, dense manifest và spec lệch nhau; encoder khác BGE-M3 dùng `index_type=DENSE_SENTENCE_TRANSFORMER`; overlap window co theo `max_seq_length`. Có test mốc PhoBERT. Đây là tiền đề cho mục 2 và 3 bên dưới.
- Scorer cấp Điều có hai tầng `pre_rerank` và `post_rerank` cho B0 và C1 (`scripts/score_version_panels.py`).
- Một nguồn dữ liệu duy nhất cho Sáng: dataset `phctontrn/vn-labor-law-rag-c1-v49` trên Kaggle (private) và `sin0235/vn-labor-law-rag-c1-v49` trên Hugging Face (private); hai nơi có nội dung giống hệt, `FREEZE.json` ghi sha256 từng file (Sáng cần được thêm làm collaborator trên Kaggle hoặc được cấp quyền đọc trên Hugging Face). Gói có `corpus/`, `train/` và `eval/` (cả bộ đánh giá kèm gold, nên gói để private), thẻ dữ liệu ở `README.md`. Mọi thay đổi dữ liệu của Toàn được đẩy lên đúng dataset này; bản mới có `FREEZE.json` mới.
- Hợp đồng dữ liệu train: `docs/TRAIN_PAIRS_CONTRACT.md`.
- Scorer nhận danh sách hệ thống qua `--systems` (mặc định `B0,C1`, có test) và `score_paired_by_query.py --group` cho bootstrap ghép cặp theo panel (01/11/2026). Kernel mẫu dựng bundle C1 với model khác và chạy eval nằm ở `artifacts/runs/expand/eval_runtime_2026-11-01/` (`build_c1_dense_aiteamvn`, `eval_q2_notrain`); chưa có kết quả chạy. Mốc `C1-BM25` và `C1-AITeamVN` không cần train nên Toàn chạy, không thuộc phần của Sáng.

## Chưa thấy trong repo

- Báo cáo kiểm môi trường Kaggle cho tách từ (VnCoreNLP/RDRSegmenter, Java): chưa có (mốc M2).
- Trường `preprocessing` trong dense manifest và spec `dense_model`, kèm kiểm lệch: chưa có (không có `rdrsegmenter` hay `preprocessing` trong `src/`).
- Trainer InfoNCE (`training/dense.py`): chưa có. Đã có sẵn `training/losses.py` (loss có mask, test CPU) và `training/metrics_log.py` (logger, receipt) do Toàn viết; Sáng nối vào trainer.
- Notebook Kaggle smoke train cho PhoBERT và BGE-M3: chưa có.

## Dữ liệu train từ Toàn

Mốc M3 đã bàn giao. Bản chốt là v2 (01/11/2026), nằm trong dataset trên ở `train/`. Bản v1 đã bị thay thế và không có trong gói.

- `train/pairs.jsonl` (tên cũ `train_pairs.jsonl`) sha256 `19f1f3d27e617b8441532b7a4ee04a1ef5acc73d0a29a0d06466eb5d0bedbcd3`;
- `train/pairs_dpr.jsonl` (tên cũ `train_pairs_dpr.jsonl`) sha256 `4741e49d8b3689d3dbdfe3c6b2b8d7ef35991aee60625f225169a8988d0033c1`;
- `train/receipt.json` ghi sha256 đầu vào, cấu hình lọc false negative, số câu và số negative theo loại.

Mỗi file 15.732 câu: train/OFFICIAL_QA 142, dev/OFFICIAL_QA 41, dev/SYNTHETIC 1.086, train/SYNTHETIC 14.463. `train/pairs.jsonl` có N_LEX 37.531, N_STRUCT 20.539, N_TEMP 1.028 (trên 1.017 câu train); 861 câu không còn negative sau lọc (không tham gia loss). `train_pairs_dpr.jsonl` có 3 N_LEX cho mọi câu.

So với v1 (đã bỏ): thêm câu hỏi cho 162 seed có thể sinh N_TEMP, nên N_TEMP tăng từ 150 lên 1.028 negative (khoảng 7% câu train). Dev chính thức giữ nguyên 41 câu; dev phụ tổng hợp tăng từ 766 lên 1.086 câu, mọi câu dev v1 vẫn là dev ở v2. 4 câu train chính thức bị bỏ vì gần trùng câu dev mới. Corpus chỉ có 167 identity nhiều version, nên N_TEMP vẫn tập trung ở khoảng 160 unit; kết luận về N_TEMP trong so sánh P1 và DPR chỉ nên nêu ở mức thận trọng. Số dev trên v1 và v2 không so sánh trực tiếp với nhau.
