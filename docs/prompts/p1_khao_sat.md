Đọc CLAUDE.md trước và tuân thủ nghiêm (đặc biệt mục 2, 5, 6, 11).

Nhiệm vụ: khảo sát toàn bộ repo và tạo file docs/00_project_map.md. Chưa viết báo cáo, chỉ ghi lại sự thật.

Thứ tự đọc: README (mục "Domain gate") → docs/proposal/Research_Proposal.md → docs/DATA_CARD.md → docs/team/PHAN_CONG_TRAIN_DENSE.md → pyproject.toml → src/labor_law_rag/ (ingestion, parsing, temporal, graph, retrieval, generation, training, evaluation, api) → các thư mục kết quả/báo cáo chạy (kể cả file nháp chưa commit).

Nếu tồn tại docs/00_overview_tu_nguoi_dung.md: đó là tóm tắt thứ cấp do sinh viên viết. Hãy đối chiếu từng khẳng định quan trọng với repo, đánh dấu ĐÚNG / SAI / KHÔNG XÁC MINH ĐƯỢC (kèm nguồn) trong một mục riêng.

File docs/00_project_map.md gồm:

1. TỔNG QUAN VÀ PHẠM VI: mục tiêu, bài toán F(q, t, I_q, c, D, G) → (A, E, P, S), domain gate (các nhóm HDLD_LIFECYCLE, BHTN_TERMINATION, BHXH_HDLD, BOUNDARY), phạm vi ngoài, cutoff snapshot, nguồn dữ liệu (11 nguồn/380 URL nếu xác minh được).
2. CÂY THƯ MỤC (tối đa 3 cấp) và vai trò từng module trong src/labor_law_rag/.
3. PIPELINE OFFLINE theo thứ tự thực thi: thu nguồn có checksum → parse Điều/Khoản/Điểm → phân loại domain → xác minh sửa đổi và quan hệ → dựng phiên bản và khoảng hiệu lực → typed graph → corpus B0/C1 → index → gói runtime. Mỗi bước ghi file/hàm phụ trách, input, output, và cách xử lý trạng thái UNKNOWN/CONFLICT.
4. PIPELINE RUNTIME CỦA B0 VÀ C1, trình bày song song để thấy khác biệt từng bước: đơn vị truy xuất, tách vấn đề, lọc hiệu lực, các kênh truy xuất (exact-reference, BM25, dense), weighted RRF (tham số), mở rộng qua graph (cách mở rộng, loại quan hệ, độ sâu), reranker, chọn tập bằng chứng. Phần sinh câu trả lời và NLI chỉ mô tả ngắn (ngoài phạm vi đánh giá).
5. DỮ LIỆU: corpus (số unit theo loại), dữ liệu train (nguồn, cách sinh, nhãn yếu), hard negative (N_LEX, N_STRUCT, N_TEMP, mask, lọc false negative), dữ liệu eval (các bộ, cách gán gold, kiểm tra rò rỉ), đường dẫn file và định dạng. So sánh số liệu với docs/DATA_CARD.md.
6. HUẤN LUYỆN DENSE: các mốc Q2 (C1-BM25, C1-mmBERT, C1, C1-AITeamVN, P1), lưới 2×2, cấu hình train (loss, GradCache, fp16, siêu tham số), checkpoint nào được chọn và theo tiêu chí nào/trên tập nào, phân công nhóm.
7. ĐÁNH GIÁ: scorer nào, metric nào, panel thống nhất, bootstrap ghép cặp, trạng thái đóng băng/duyệt scorer.
8. DANH SÁCH FILE KẾT QUẢ/LOG/BÁO CÁO hiện có (đường dẫn, mô tả ngắn, ngày sửa đổi nếu xem được).
9. MÂU THUẪN VÀ ĐIỂM CHƯA RÕ: ít nhất kiểm tra các điểm trong mục 6 của CLAUDE.md (15.732, 487, 143 vs 178, checkpoint P1), thêm mọi mâu thuẫn khác bạn thấy. Liệt kê câu hỏi cụ thể tôi cần trả lời, đặc biệt là LÝ DO thiết kế mà code không cho biết (vì sao RRF 3:2:1, cửa sổ 512 từ, chọn BGE-M3/mmBERT, v.v.).

Quy tắc: mọi nhận định kèm đường dẫn file (và dòng nếu được); không bịa; chỉ đọc, chỉ tạo docs/00_project_map.md; không chạy lại pipeline/train/scorer; không đọc .env hay khóa bí mật.

Khi xong, tóm tắt 10 dòng: bạn hiểu hệ thống thế nào và 5 điểm không chắc chắn nhất.
