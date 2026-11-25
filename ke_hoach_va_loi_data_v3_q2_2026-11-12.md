# Kế hoạch vá lỗi dữ liệu train v3 và Q2 (bản trình Toàn duyệt)

Người soạn: Sáng. Ngày: 12/11/2026. Trạng thái: **chờ Toàn duyệt mục 5**.

Phạm vi số liệu: đếm trực tiếp trên `pairs_luna_v2.jsonl` (bộ v3, sha256 `fd2dc2cf...`, dataset `llllluuuuu/tlcn-dev-extra-source-qa-20261105`), corpus v49 (`logical_retrieval_units.jsonl`, sha256 `03e73f25...`, khớp receipt v3) và gói `freeze_dense_rerank_143_v1/` của Toàn. Không đọc `eval/`. Số 143 câu là nháp (`PRELIMINARY_UNFROZEN_SCORER`).

## 1. Tóm tắt một trang

1. **C1-mmBERT chưa từng train trên v3.** Mọi lượt C1-mmBERT trên bộ luna (`c1_mmbert_luna_nd`, `c1_mmbert_v3_b64`, `c1_mmbert_v3_b128`, `diag_mmbert_v3_lin2`, kể cả hai checkpoint t0,02 đã eval 143 câu) ghim `pairs_luna_dense.jsonl` (có N_DENSE, tức v4 đã bỏ). Chữ "v3" trong tên cấu hình là gọi nhầm. Hiện chưa có cặp P1 và C1-mmBERT cùng dữ liệu.
2. **Q2 có hai nút thắt.** (A) dense không đưa gold lên top 10: P1 v3 chỉ ngang BGE-M3 gốc ở tầng dense; (B) gold đã vào pool nhưng sau rerank không lên top 10: recall@100 khác nhau mà recall@10 sau rerank dồn về 0,57 đến 0,58. Vá dữ liệu chỉ gỡ được A; B cần chẩn đoán trên trace (mục 4).
3. **Lỗi lớn nhất của v3 đã tìm ra nguyên nhân (giai đoạn 0 đã làm):** 24,5% N_LEX là biểu mẫu phụ lục và dòng chữ ký, trong khi biểu mẫu chỉ chiếm 3,2% corpus và 0% positive train. Model học được "biểu mẫu không phải đáp án", gần như không học phân biệt các Điều gần nghĩa.
4. **Đề xuất:** bắt buộc train lại C1-mmBERT trên v3 (mốc cùng dữ liệu với P1); nếu Toàn duyệt, dựng v3.1 (bỏ biểu mẫu khỏi N_LEX, trần tái dùng negative, bỏ N_TEMP, lọc phạm vi, lọc round-trip) và train thêm một lượt để đo tác dụng của bản vá.

## 2. Bằng chứng

### 2.1. Hai nút thắt (panel 143 câu, ngày đăng Q&A, nháp)

| Nút thắt | Số liệu | Thuộc về |
|---|---|---|
| A. Dense không đưa gold lên top 10 | dense_only recall@10: BGE-M3 gốc 0,286; P1 0,279; hiệu P1 - C1 -0,008, CI95 [-0,083; 0,068] | dữ liệu train |
| B. Gold vào pool nhưng không lên top 10 | recall@100 sau rerank: C1 0,786; P1 0,858; AITeamVN 0,870. recall@10 sau rerank: 0,575; 0,567; 0,579 | khung C1 (fusion, bộ lọc thời gian, reranker) |

Kể cả dense mạnh hơn rõ (AITeamVN hơn C1 0,083 recall@10 ở tầng dense, CI95 [0,016; 0,149]) cũng không tăng recall@10 sau rerank. Đây là quan sát; nguyên nhân của B mới là giả thuyết.

### 2.2. Lỗi của v3

| Mã | Vấn đề | Bằng chứng trên v3 | Mức |
|---|---|---|---|
| L1 | **N_LEX là biểu mẫu và unit dồn cục** | 6.756/27.626 N_LEX (24,5%) là unit phụ lục/biểu mẫu (corpus 3,2%, positive train 0%); 1.583 câu train có N_LEX toàn là biểu mẫu. Một unit dùng 1.183 lần; 10 unit đầu chiếm 20,5% N_LEX; 3.470 câu dính ít nhất một trong 10 unit này. Top 30 hub: 15 biểu mẫu (ví dụ phụ lục `15/2023/TT-BLĐTBXH`, `3305/VBHN-BLĐTBXH`, các dòng "Người viết đơn (Ký và ghi rõ họ tên)" 10 đến 13 từ), phần còn lại là Điều rất dài (trung vị 450 từ so với 47 từ của corpus) hoặc văn bản ngoài lõi (Luật Doanh nghiệp: chia, tách doanh nghiệp) | nghiêm trọng |
| L2 | Gần như toàn câu tổng hợp, dev tổng hợp không đại diện | 10.360/10.460 câu train là tổng hợp. Dev tổng hợp cao hơn dev thật 4 đến 8 lần recall@10 (số của các lượt train trên v4, cần đo lại trên v3). Độ phủ từ của câu hỏi trong positive gần như giống nhau giữa câu tổng hợp và câu thật (trung vị 0,304 so với 0,321 ở train; dev thật 0,243), nên chênh lệch không đến từ rò rỉ từ vựng đơn thuần | nặng |
| L3 | Câu bị ép dài, theo khuôn | 40 đến 114 từ, không câu tổng hợp nào dưới 40; 1.167 câu mở đầu "Tháng trước," | trung bình |
| L4 | Câu ngoài phạm vi | ước lượng theo từ khóa: lương hưu 354, tử tuất/mai táng 49, lao động nước ngoài 278, công chức/viên chức 28, hỏi về hiệu lực/bãi bỏ 72 | trung bình |
| L5 | Không lọc round-trip | bộ lọc hiện có chỉ lọc hình thức; bài tham khảo 12 (Stage 3) bỏ câu mà BGE-M3 không tìm lại đoạn gốc trong top 40 | trung bình |
| L6 | N_TEMP còn sót và mâu thuẫn | đã quyết bỏ N_TEMP nhưng file còn 128; trainer không đưa `query_time` vào model (`src/labor_law_rag/training/dense.py:180`) nên N_TEMP thành nhãn ngược nhau | trung bình |
| L7 | Chọn checkpoint nhiễu | dev thật 85 câu (một câu khoảng 1,2 điểm recall@10); chạy lặp cùng cấu hình lệch tới 0,081 | trung bình |
| L8 | Lỗi nhỏ | 306 câu train không còn negative; 117 câu thiếu "?"; 5 câu không NFC | nhỏ |

Ghi chú v4 (không cần vá): `fnfilter.py` (blob `3ab5196`) ghi ngưỡng N_DENSE 1,0 vào receipt nhưng code dùng 0,95.

## 3. Các bước

Nguyên tắc chung: không sửa dataset của Toàn và luphuc; bộ vá là dataset riêng có receipt và sha256; giữ corpus v49 và split train/dev theo Điều; không dùng `eval/` hay ViLegalExperts để lọc, đào negative hay chọn checkpoint; code trên nhánh `sang/c1-mmbert-train`.

### Bước 0. Chuẩn bị (đã xong 12/11)

- Đã tải units v49 (sha khớp receipt v3) và đo L1, L2 ở bảng 2.2.
- **Thiếu:** `candidates.jsonl` mà v3 dùng (sha256 `15587b05...` trong receipt v3). File trên dataset v49 là bản của v2 (sha256 `535fdca9...`, 14.463 câu tổng hợp), không dùng được cho v3. Cần Toàn gửi file này để làm bước 2.2.

### Bước 1. Train lại C1-mmBERT trên v3 (bắt buộc)

- 1.1. Ô cấu hình mới (tên đề xuất `c1_mmbert_v3real_b128.yaml`): `pairs_luna_v2.jsonl`, sha256 `fd2dc2cf...`; các khóa khác như `c1_mmbert_v3_b128.yaml` (b128, t0,02, seed 11); bỏ `dev_log` ViLegalExperts. Không sửa ô cũ, chỉ thêm ghi chú "train trên v4".
- 1.2. Train một lượt: 6 đến 11 giờ trên 2 x T4.
- 1.3. Eval 143 câu bằng `eval143v3_template.py` (parity C1-BM25 đã MATCHED, khoảng 2,5 giờ), gửi trace để Toàn chấm bằng `score_replay.py`.

### Bước 2. Dựng v3.1 (nếu Toàn duyệt; khoảng 3 giờ CPU cộng 2 giờ T4)

| Việc | Sửa gì | Kiểm |
|---|---|---|
| 2.1 (L1) | Loại unit phụ lục/biểu mẫu (`APPENDIX`/`FORM` trong cấu trúc) khỏi N_LEX | 0 biểu mẫu trong N_LEX |
| 2.2 (L1) | Trần số lần một unit làm negative trên toàn train (đề xuất 20); vượt trần thì lấy ứng viên kế tiếp từ `candidates.jsonl` của v3 | top 1 không quá trần; số unit khác nhau tăng |
| 2.3 (L6) | Bỏ toàn bộ N_TEMP | 0 N_TEMP |
| 2.4 (L4) | Lọc câu tổng hợp theo phạm vi: rule `pension_benefit` của scope v2 (đang áp cho câu thật) cộng danh sách văn bản ngoài phạm vi | in 50 câu bị loại để kiểm tay |
| 2.5 (L5) | Lọc round-trip bằng BGE-M3 gốc (revision `5617a9f6...`), bỏ câu có positive ngoài top 40 | báo tỉ lệ bị loại theo văn bản |
| 2.6 (L8) | Chuẩn hóa NFC; bổ sung negative cho câu bị hết negative sau 2.1 đến 2.3 | assert NFC; báo số câu không còn negative |

Lưu ý thiên lệch của 2.5: lọc bằng BGE-M3 giữ câu mà BGE-M3 vốn tìm được, có thể có lợi cho P1 hơn mmBERT. Ghi rõ trong báo cáo; nếu cần, chạy thêm bản lọc bằng BM25 để so.

Đầu ra: dataset private `tlcn-train-v3p1` (tài khoản 2 hoặc 3), kèm bảng so với v3 theo các chỉ số ở 2.2.

### Bước 3. Chọn checkpoint

- Chọn theo dev thật (OFFICIAL_QA, 85 câu): recall@10 rồi MRR@10; dev tổng hợp chỉ ghi log, bỏ khỏi khóa chọn.
- Báo dao động giữa hai lần eval liền kề để Toàn chốt lại `min_delta` (0,005 hiện là lựa chọn tạm của nhóm).

### Bước 4. Train trên v3.1 (nếu kịp)

C1-mmBERT trên v3.1, cùng cấu hình bước 1, để đo tác dụng riêng của bản vá (cùng backbone, chỉ đổi dữ liệu). P1 trên v3.1 là phần của Toàn, quyết riêng.

## 4. Chẩn đoán nút thắt B (đề nghị Toàn chạy; cần gold, không tốn GPU)

Tính từ trace sẵn có:

1. Với gold có trong pool: phân bố hạng trước và sau rerank (1 đến 10, 11 đến 30, 31 đến 100).
2. Rerank giả định hoàn hảo: recall@10 nếu gold trong pool luôn lên đầu, tức trần của từng hệ dense.
3. Câu có gold ở hạng 11 đến 100 sau rerank: loại unit đang chiếm top 10 (cùng văn bản khác Điều, phiên bản khác, khác văn bản).
4. Số gold của dense bị bộ lọc thời gian loại, so P1 với C1.

## 5. Cần Toàn duyệt

| # | Nội dung | Đề xuất của Sáng | Toàn chọn |
|---|---|---|---|
| 1 | Train lại C1-mmBERT trên v3 (bước 1) | Đồng ý, làm ngay | |
| 2 | Có dựng v3.1 không (bước 2), hay chỉ ghi L1 đến L8 vào phần giới hạn | Dựng v3.1 | |
| 3 | Loại biểu mẫu khỏi N_LEX (2.1) | Đồng ý | |
| 4 | Trần tái dùng negative (2.2) | 20 | |
| 5 | Gửi `candidates.jsonl` của v3 (sha256 `15587b05...`) | Cần cho 2.2 | |
| 6 | Lọc round-trip (2.5): BGE-M3, BM25 hay cả hai | BGE-M3, ghi rõ thiên lệch | |
| 7 | Chốt metric và tiêu chí (bên dưới) trước khi chạy | Đồng ý | |
| 8 | Toàn chạy chẩn đoán nút B (mục 4) | Song song với bước 1 | |

Metric và tiêu chí đề xuất (chốt trước khi chạy, vì kết quả hiện tại đã được xem):

- Panel: 143 câu chấm theo ngày đăng Q&A.
- Metric chính: recall@10 và MRR@10 ở dense_only và post_rerank; complete@50 ở post_rerank. recall@100 chỉ là chỉ số thăm dò.
- So sánh chính: C1-mmBERT v3 với P1 (cùng dữ liệu, khác backbone); C1-mmBERT v3.1 với C1-mmBERT v3 (cùng backbone, đổi dữ liệu). Bootstrap ghép cặp, báo CI theo câu và theo cụm.
- Chỉ nói "hơn" khi CI95 theo câu không chứa 0; ngược lại ghi "không phân biệt được".

## 6. Thứ tự và thời gian

| Thứ tự | Việc | Người | Thời gian | GPU |
|---|---|---|---|---|
| 1 | Duyệt mục 5 | Toàn | | |
| 2 | Bước 1 (train lại C1-mmBERT trên v3) | Sáng | 6 đến 11 giờ | 1 phiên 2 x T4 |
| 3 | Chẩn đoán nút B (mục 4) | Toàn | song song | không |
| 4 | Bước 2, 3 (dựng v3.1) | Sáng | khoảng 1 ngày | 1 phiên T4 |
| 5 | Bước 4 (train trên v3.1) | Sáng | 6 đến 11 giờ | 1 phiên 2 x T4 |
| 6 | Eval 143 câu và chấm | Sáng chạy, Toàn chấm | khoảng 2,5 giờ mỗi checkpoint | 1 phiên T4 |

Nếu không kịp bước 4: báo C1-mmBERT trên v3 cạnh P1, ghi L1 đến L8 và hai nút thắt ở 2.1 vào phần giới hạn.

## 7. Chưa xác minh

- Tỉ lệ dev tổng hợp so với dev thật trên đúng v3 (số hiện có là của lượt train trên v4).
- Số câu ngoài phạm vi ở L4 là ước lượng theo từ khóa.
- Gold eval có chứa unit biểu mẫu hay không (không đọc `eval/`); nếu có, việc loại biểu mẫu khỏi N_LEX cần Toàn xem lại.
- Model sinh câu v3 là GPT 6 Luna; repo chưa có phiên bản, tham số, prompt và code sinh câu.
