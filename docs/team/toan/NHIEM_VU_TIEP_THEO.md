# Nhiệm vụ tiếp theo: Trần Phúc Toàn (dữ liệu)

Thứ tự ưu tiên. Mốc theo bảng M1-M4 của hợp đồng (`docs/TRAIN_PAIRS_CONTRACT.md`).

1. Thu hồi và cấp lại token GitHub trong `gh.env` (việc của người, không phải của code).
2. Gói dữ liệu đã chốt ngày 01/11/2026 (`FREEZE.json`, `repo_commit` 5f06995): một dataset gồm `corpus/`, `train/`, `eval/`, `train/seeds/`, `train/lineage/fnfilter.py`. Kaggle `phctontrn/vn-labor-law-rag-c1-v49` và Hugging Face `sin0235/vn-labor-law-rag-c1-v49`, cả hai private. Thay đổi dữ liệu sau này chỉ đi qua dataset này: dựng lại bằng `scripts/build_training_release.py`, đẩy Kaggle bằng `kaggle datasets version --dir-mode zip` (không dùng `metadata --update`, xem cảnh báo public) và đẩy cả HF. Các dataset hạ tầng v48 của tài khoản cũ `llllluuuuu` không đưa vào gói.
3. Bộ eval chính đã đóng băng (`eval_freeze_2026-11-02_v2`, nằm trong gói tại `eval/`; thay v1 do sửa quy tắc ENDED, xem `docs/DATA_CARD.md`). MDE đã có bản proxy (`eval/mde_proxy.json`); cần tính lại từ lượt chạy thử B0/C1 trên đúng bộ này. Scorer mọi mốc Q2 phải đọc `--frozen`.
4. Quyết định còn chờ Toàn:
   - (đã chốt 01/11/2026: bảng chính là panel CURRENT, báo kèm VERIFIED và UNVERIFIED; số câu là 50 sau khi sửa quy tắc ENDED ngày 02/11/2026);
   - bake-off backbone dense trên dev (BGE-M3, Vietnamese_Embedding, Qwen3-Embedding-0.6B, multilingual-e5-large), nếu muốn thêm mốc tham chiếu; không đổi định nghĩa C1/P1 khi chưa quyết;
   - cấu hình đo `N_TEMP` khi không có gate (`SNAPSHOT_QA` hay ablation mới).
5. Duyệt lại các luật thêm sau hợp đồng (mask in-batch, dev phụ tổng hợp, loại câu lương hưu, bảo vệ cấp văn bản) trong `docs/TRAIN_PAIRS_CONTRACT.md`.
6. Khóa ngân sách train (3 seed, cùng ngân sách cho 4 ô) sau M3, rồi cho Sáng chạy GĐ5. Toàn đã duyệt (02/11/2026) `max_seq_length = 8192` dùng chung cho train và index của `C1-mmBERT`. Phép kiểm T4 (02/11/2026) cho thấy mmBERT fine-tune đầy đủ fp16 chạy được và vừa bộ nhớ đến 8192 token khi bật gradient checkpointing; ở 2048 còn 3 unit văn bản cũ không chia được window (dựng index sẽ dừng), ở 8192 không còn unit nào. Không cần phương án dự phòng `FacebookAI/xlm-roberta-base`.
6a. Chuyển lại cho Sáng: mốc đã đổi từ `C1-PhoBERT` sang `C1-mmBERT`, bỏ nhiệm vụ tách từ; đừng sửa `indexing/dense.py` để cắt header riêng cho một model; cấp quyền đọc dataset Kaggle/HF qua giao diện web (CLI không cấp được).
6b. Dọn và lưu trữ sau khi gác v50: quyết định giữ hay xóa `tmp/eval_out/v50_current/out/traces.jsonl.gz` (700 MB, kết quả nhỏ đã lưu ở `artifacts/runs/expand/v50_relation_tab_closure_shelved_2026-11-02/`); nhánh `fix/giai-alias-theo-hieu-luc` đang đi trước `origin/main` và chưa push, chưa PR.
7. Trước mỗi full eval với code/runtime mới: chạy mẫu nhỏ B0 và C1 trên đúng snapshot/model Kaggle, chia hai shard.
8. Thẻ dữ liệu cho paper (kế hoạch 3.5).

Ngoài phạm vi hiện tại: mở rộng corpus (hoãn sang KLTN nếu kịp).
