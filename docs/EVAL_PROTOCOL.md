# Quy trình đánh giá corpus v2 r9

Báo cáo dùng `data/processed/official_v2/2026-11-18_r9/`. Dùng `dev_b` để chọn checkpoint. Q1 so sánh B0 và C1 trên `eval_full`. Q2 so các cấu hình trong khung C1 trên `test_b`. [Nguồn bảng, receipt và gói Drive](../result/README.md#nguồn-thực-nghiệm-của-báo-cáo)

## Trước khi chạy

- Lấy đúng corpus, split, model hoặc checkpoint và mã theo receipt của từng lượt. `runtime_current.json` dùng để chọn runtime theo phạm vi ghi trong manifest. Dùng receipt r9 để chọn đầu vào cho các bảng báo cáo.
- Kiểm một mẫu từ truy hồi đến căn cứ với đúng gói sẽ chạy. Đối chiếu index, đồ thị và số edge `HAS_VERSION` khi cấu hình dùng đồ thị. Dừng nếu thiếu đầu vào dùng để đối chiếu lineage.
- Chỉ chia shard khi cần vì thời gian chạy. Chốt danh sách câu và hệ của từng shard trước khi chạy. Kiểm tình trạng phiên Kaggle trước khi gửi.

## Xếp hạng và chấm

- Dùng [`official/ranking.py`](../src/labor_law_rag/official/retrieval/ranking.py) để lọc đơn vị hết hiệu lực tại ngày hỏi và bỏ Điều bị `mask`. Độ sâu `k` đếm theo Điều phân biệt. Cấu hình B0 truyền `filter_validity=False` tường minh.
- Chấm ranking của Q1 và Q2 bằng [`score_rankings.py`](../scripts/official_v2/retrieval/score_rankings.py) với lệnh trong receipt tương ứng. Khi chấm sau rerank, dùng đúng pool, điểm và cách xử lý hòa điểm của lượt ghi trong receipt. [Mã chấm rerank](../scripts/official_v2/rerank/score_rerank.py)
- Ghi tiến độ và heartbeat. Giữ lượt lỗi là `RUN_FAILURE`. Khi ghép, kiểm đủ khóa `(panel, system, query_id)`, phát hiện khóa trùng và kiểm các shard dùng cùng đầu vào.
- Lưu kết quả và receipt dưới `artifacts/runs/expand/<lượt>/`. Kết quả dùng trong bảng báo cáo kèm `SHA256SUMS` ở bước đóng gói. Khi báo chênh lệch, giữ khoảng tin cậy và ghi rõ lựa chọn được đưa ra sau khi xem kết quả.

## Panel lịch sử

Panel 143 câu dùng [cấu hình đóng băng](../configs/evaluation/panel_unified_143_2026-11-13.json) và [`score_panel.py`](../scripts/score_panel.py). Lấy đúng phiên bản runner và kết quả trong kho lưu theo đường dẫn ban đầu. [Quy trình panel 143 đã lưu trong Git](https://github.com/sin0235/labor-law-rag/blob/ad3a2d170dfd85bc2eae045a332b51533255e162/docs/ai/EVAL_PROTOCOL.md) · [Kho thử nghiệm lịch sử](https://drive.google.com/drive/folders/1fXjd3onZPT2JCKm7PU2Y4fY6S9qnaLi-)
