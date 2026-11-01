# Nhiệm vụ tiếp theo: Trần Phúc Toàn (dữ liệu)

Thứ tự ưu tiên. Mốc theo bảng M1-M4 của hợp đồng (`docs/TRAIN_PAIRS_CONTRACT.md`).

1. Thu hồi và cấp lại token GitHub trong `gh.env` (việc của người, không phải của code).
2. Bản v2 của dữ liệu train (thêm câu cho unit có N_TEMP):
   - khi kernel `llllluuuuu/tlcn-synth-qa-ntemp` xong: tải output, chạy `filter_synthetic.py`, ghép với `synthetic_queries` cũ;
   - chạy `build_candidates.py`, cập nhật dataset `tlcn-train-candidates-2026-11-01`, chạy kernel `tlcn-train-pairs-fnfilter`;
   - kiểm schema và receipt, đẩy thư mục mới vào `training/` của dataset `tlcn-shared-corpus-v49` và đổi `training/CURRENT.json`.
   Mọi thay đổi dữ liệu cho Sáng chỉ đi qua dataset này.
3. Đóng băng bộ eval chính cho Q1/Q2: manifest có danh sách câu, checksum, mẫu số chấm; ghi rõ báo cáo cả `CURRENT_VERIFIED` và `CURRENT_UNVERIFIED`.
4. Quyết định còn chờ Toàn:
   - có coi interval UNKNOWN là "chưa kết thúc" cho bảng chính CURRENT hay chỉ dùng `CURRENT_VERIFIED`;
   - bake-off backbone dense trên dev (BGE-M3, Vietnamese_Embedding, Qwen3-Embedding-0.6B, multilingual-e5-large), nếu muốn thêm mốc tham chiếu; không đổi định nghĩa C1/P1 khi chưa quyết;
   - cấu hình đo `N_TEMP` khi không có gate (`SNAPSHOT_QA` hay ablation mới).
5. Duyệt lại các luật thêm sau hợp đồng (mask in-batch, dev phụ tổng hợp, loại câu lương hưu, bảo vệ cấp văn bản) trong `docs/TRAIN_PAIRS_CONTRACT.md`.
6. Khóa ngân sách train (3 seed, cùng ngân sách cho 4 ô) sau M3, rồi cho Sáng chạy GĐ5.
7. Trước mỗi full eval với code/runtime mới: chạy mẫu nhỏ B0 và C1 trên đúng snapshot/model Kaggle, chia hai shard.
8. Thẻ dữ liệu cho paper (kế hoạch 3.5).

Ngoài phạm vi hiện tại: mở rộng corpus (hoãn sang KLTN nếu kịp).
