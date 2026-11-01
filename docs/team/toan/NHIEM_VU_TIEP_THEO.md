# Nhiệm vụ tiếp theo: Trần Phúc Toàn (dữ liệu)

Thứ tự ưu tiên. Mốc theo bảng M1-M4 của hợp đồng (`docs/TRAIN_PAIRS_CONTRACT.md`).

1. Thu hồi và cấp lại token GitHub trong `gh.env` (việc của người, không phải của code).
2. Thêm mốc dữ liệu: hoàn tất bản v2 (đã đẩy lên dataset duy nhất). Mọi thay đổi dữ liệu cho Sáng chỉ đi qua dataset này: dựng lại gói bằng `scripts/build_training_release.py` (có `FREEZE.json` mới) và đẩy cả Kaggle lẫn Hugging Face; khi đẩy Kaggle dùng `kaggle datasets version --dir-mode zip` (chế độ skip bỏ thư mục con).
3. Bộ eval chính đã đóng băng (`eval_freeze_2026-11-01_v1`). Việc còn lại: tính MDE từ lượt chạy thử trên bộ này (chưa có phương sai ghép cặp) và cho scorer mọi mốc Q2 đọc `--frozen`.
4. Quyết định còn chờ Toàn:
   - (đã chốt 01/11/2026: bảng chính CURRENT 51 câu, báo kèm VERIFIED và UNVERIFIED);
   - bake-off backbone dense trên dev (BGE-M3, Vietnamese_Embedding, Qwen3-Embedding-0.6B, multilingual-e5-large), nếu muốn thêm mốc tham chiếu; không đổi định nghĩa C1/P1 khi chưa quyết;
   - cấu hình đo `N_TEMP` khi không có gate (`SNAPSHOT_QA` hay ablation mới).
5. Duyệt lại các luật thêm sau hợp đồng (mask in-batch, dev phụ tổng hợp, loại câu lương hưu, bảo vệ cấp văn bản) trong `docs/TRAIN_PAIRS_CONTRACT.md`.
6. Khóa ngân sách train (3 seed, cùng ngân sách cho 4 ô) sau M3, rồi cho Sáng chạy GĐ5.
7. Trước mỗi full eval với code/runtime mới: chạy mẫu nhỏ B0 và C1 trên đúng snapshot/model Kaggle, chia hai shard.
8. Thẻ dữ liệu cho paper (kế hoạch 3.5).

Ngoài phạm vi hiện tại: mở rộng corpus (hoãn sang KLTN nếu kịp).
