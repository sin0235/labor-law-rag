Đọc CLAUDE.md và docs/00_project_map.md. Tuân thủ nghiêm mục 2, 5, 8, 11 của CLAUDE.md.

Nhiệm vụ: đọc các file kết quả/log/báo cáo đánh giá trong repo và tạo docs/01_results.md. Chưa viết báo cáo.

File gồm:

1. METRIC TRONG CODE
   - Tìm trong scorer/script đánh giá TẤT CẢ metric đang được tính (recall@10, MRR@10, complete@50, recall@100, temporal_invalid@10 và mọi metric khác nếu có).
   - Mỗi metric: định nghĩa theo code (file:dòng), tính theo từng câu rồi trung bình hay gộp toàn tập, cách xử lý câu có nhiều gold, cách tính temporal_invalid, "complete" nghĩa là gì (đủ toàn bộ gold hay một phần).
   - Nếu code khác công thức chuẩn thì chỉ rõ chỗ khác.

2. BẢNG KẾT QUẢ THEO HỆ THỐNG
   - B0, C1-BM25, C1, P1, C1-AITeamVN, C1-mmBERT và các ô của lưới 2×2 (mmBERT/BGE-M3 × DPR có mask/negative đề xuất): mọi metric, số câu, panel, file nguồn, thời điểm chạy, trạng thái (đã đóng băng hay nháp).
   - Với mỗi hệ thống có nhiều lần chạy, liệt kê tất cả và chỉ ra lần nào là bản chính thức; nếu không xác định được, hỏi tôi.
   - Ghi rõ số liệu trước rerank và sau rerank nếu có cả hai.

3. SO SÁNH CÓ KIỂM ĐỊNH
   - Chênh lệch ghép cặp kèm khoảng tin cậy bootstrap và số câu thắng/thua (C1 vs B0, C1 vs C1-BM25, P1 vs C1, P1 vs C1-AITeamVN...). Chỉ lấy số có trong file, không tự tính lại nếu chưa hỏi tôi.
   - Với mỗi so sánh, ghi theo đúng ranh giới repo: "kết luận được", "không kết luận được", hay "xu hướng/thăm dò".

4. PHÂN TÍCH THEO LOẠI CÂU HỎI
   - Kết quả theo CURRENT_VERIFIED / CURRENT_UNVERIFIED / STALE / MIXED và theo cụm câu hỏi (nếu có), kèm số câu mỗi nhóm. Nêu rõ nhóm nào quá nhỏ để diễn giải.

5. BỘ ALQAC 2022 VÀ CÁC BỘ EVAL KHÁC: kết quả và vai trò (kiểm tra hợp lý); mô tả bộ eval thứ ba nếu có.

6. THỐNG KÊ DỮ LIỆU VÀ CHỈ MỤC: số unit corpus theo loại, số node/edge/loại quan hệ của graph, số cửa sổ B0, số câu train/dev/eval, số hard negative theo loại, thời gian dựng và chi phí huấn luyện nếu có.

7. VÍ DỤ ĐỊNH TÍNH: 4-6 câu từ log (ít nhất 2 trường hợp C1 đúng mà B0 sai vì hiệu lực/cấu trúc, và 2 trường hợp C1 vẫn sai). Mỗi ví dụ: câu hỏi, gold, kết quả truy xuất thực tế, nguồn. Trích nguyên văn từ dữ liệu, không diễn đạt lại nội dung điều luật.

8. LỖI VÀ HẠN CHẾ QUAN SÁT ĐƯỢC: các kiểu lỗi thấy trong log kèm số lượng ví dụ và nguồn; phân biệt "quan sát được" với "suy đoán nguyên nhân". Liệt kê lại đầy đủ các giới hạn mà repo tự ghi.

9. KHOẢNG TRỐNG DỮ LIỆU: những thứ một chương kết quả đầy đủ cần nhưng repo chưa có (ví dụ C1-mmBERT chưa chấm ghép cặp, ablation theo từng thành phần của C1, đo độ trễ, nhiều seed). Đánh dấu [CHƯA CÓ DỮ LIỆU] và gợi ý cách bổ sung rẻ nhất (chỉ gợi ý, không chạy).

10. MÂU THUẪN: số liệu trong repo khác nhau giữa các file hoặc so với tóm tắt thứ cấp. Ghi cả hai và hỏi tôi.

Quy tắc: không ước đoán hay làm tròn; mỗi số kèm (nguồn: path:dòng); chỉ đọc, chỉ tạo docs/01_results.md; không chạy lại pipeline/train/scorer.

Khi xong, tóm tắt 10 dòng các kết quả chính và những điểm cần tôi xác nhận.
