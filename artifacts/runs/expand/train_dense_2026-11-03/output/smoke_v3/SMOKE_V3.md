# Smoke train lần 3 (03/11/2026): kiểm tra bản sửa lỗi lưu checkpoint

Hai kernel Kaggle, cùng code commit `9c5f336`, đều xong ở trạng thái `MAX_STEPS` (bước 120), không lỗi. Cấu hình giống hệt lần 2; chỉ khác code: `_save_model` trả model về chế độ train sau `model.save()` (xem `../vramdiag_v1/VRAMDIAG_V1.md`).

| Kernel (version 3) | Ô | lr | temperature | seed | Thời gian kernel (lần 2 → lần 3) |
|---|---|---|---|---|---|
| `sangphanwpgg/tlcn-smoke-c1-mmbert-dpr` | C1-mmBERT, `pairs_dpr` | 1e-4 | 0,05 | 11 | 3.949 → 4.178 giây |
| `sangphanwpgg/tlcn-smoke-p1-bge-m3-dpr` | P1 − dữ liệu đề xuất, `pairs_dpr` | 1e-5 | 0,02 | 11 | 7.016 → 7.640 giây |

File gốc của từng kernel nằm trong thư mục con cùng tên ô, giống lần 2. Checkpoint (`best/`, `last/`) không đưa vào git và lần này chưa tải file trọng số về; chỉ tải log, metrics và file cấu hình (`.scratch/kaggle_out/smoke_v3/`).

## Kết quả chính: VRAM của mmBERT về đúng mức memprobe

| VRAM đỉnh pha encode lại (GB) | Lần 2 | Lần 3 | Memprobe |
|---|---|---|---|
| mmBERT, trung vị | 10,64 | **6,11** | 6,10 |
| mmBERT, tối đa | 13,06 | **6,62** | 6,65 |
| BGE-M3, trung vị | 10,62 | 10,62 | 10,65 |
| BGE-M3, tối đa | 10,76 | 10,76 | 10,73 |

- Bước 116 của mmBERT (batch nặng nhất, 184.305 token thật) giờ dùng 6,62 GB thay vì 13,05 GB. Gradient checkpointing chạy suốt lượt train.
- BGE-M3 không đổi, đúng như dự kiến (lần 2 BGE-M3 đã ở chế độ train).
- Ô C1-mmBERT + dữ liệu đề xuất (`pairs`, batch nặng nhất 217.095 token, lớn hơn 18%) còn dư khoảng 7 GB so với 14,56 GB của T4, nên hết nguy cơ tràn VRAM đã ghi ở SMOKE_V2.md.

## Tiêu chí "ổn"

| Tiêu chí | C1-mmBERT | P1 (BGE-M3) |
|---|---|---|
| Không NaN/inf ở loss | đạt (0/120) | đạt (0/120) |
| Loss giảm (trung bình bước 1–10 → 91–120) | 5,35 → 0,68 | 1,66 → 0,55 |
| recall@10 dev OFFICIAL_QA ở bước 115 ≥ bước 0 | 0,024 → 0,146 | 0,134 → 0,268 |
| Lưu `best/` (bước 115) và `last/` (bước 120) kèm `trainer_state.json` | đạt | đạt |
| Bước bị GradScaler bỏ qua không tiến lịch lr | 3 bước bỏ qua (1, 19, 67), `lr_current` = 0,99806 × lr đỉnh, khớp 117 lần tiến lịch | 2 bước bỏ qua (2, 10), `lr_current` = 0,99709 × lr đỉnh, khớp 118 lần tiến lịch |

Cả hai lượt có warmup 115 bước và tổng 1.145 bước. Sau warmup, lr = lr đỉnh × (1 − (n − 115) / 1030) với n là số lần tiến lịch: n = 117 cho 0,998058, n = 118 cho 0,997087, khớp đúng hai giá trị trên.

## So sánh loss và dev với lần 2

| Bước | mmBERT loss (lần 2 / lần 3) | mmBERT top1_acc | BGE-M3 loss | BGE-M3 top1_acc |
|---|---|---|---|---|
| 1–10 | 5,346 / 5,348 | 0,031 / 0,031 | 1,657 / 1,657 | 0,514 / 0,514 |
| 31–60 | 1,202 / 1,171 | 0,658 / 0,666 | 0,801 / 0,787 | 0,751 / 0,753 |
| 91–120 | 0,680 / 0,683 | 0,771 / 0,781 | 0,568 / 0,555 | 0,803 / 0,808 |

| Dev ở bước 115 (lần 2 → lần 3) | recall@10 | recall@50 | recall@100 | MRR@10 |
|---|---|---|---|---|
| mmBERT OFFICIAL_QA (41 câu) | 0,200 → 0,146 | 0,298 → 0,305 | 0,444 → 0,420 | 0,118 → 0,130 |
| mmBERT SYNTHETIC (1.086 câu) | 0,598 → 0,610 | 0,827 → 0,834 | 0,897 → 0,903 | 0,341 → 0,344 |
| BGE-M3 OFFICIAL_QA | 0,293 → 0,268 | 0,366 → 0,390 | 0,439 → 0,463 | 0,191 → 0,170 |
| BGE-M3 SYNTHETIC | 0,726 → 0,729 | 0,923 → 0,923 | 0,963 → 0,963 | 0,436 → 0,435 |

- Hai lần chạy cùng seed nhưng không trùng từng bit. Loss bước 1–4 trùng, từ bước 5 lệch ở chữ số thứ tư (mmBERT 5,4226 / 5,4233; BGE-M3 1,6002 / 1,6005), và bước bị GradScaler bỏ qua khác nhau. Đây là do phép tính trên GPU không tất định giữa các lần chạy.
- Trên SYNTHETIC (1.086 câu) hai lần chạy chênh không quá 0,012. Trên OFFICIAL_QA (41 câu) chênh tới 0,054 (mmBERT recall@10), tức khoảng 2 câu. Với 41 câu, chênh lệch cỡ này nằm trong dao động giữa hai lần chạy, không phải tác động của bản sửa.
- Vì mọi dropout của mmBERT bằng 0, phép tính train giữa lần 2 và lần 3 giống nhau về toán học; bản sửa chỉ đổi lượng bộ nhớ.
- BGE-M3 recall@100 OFFICIAL_QA ở bước 115 là 0,463 (bước 0: 0,488; lần 2: 0,439). Vẫn mới 115 bước, chưa kết luận được.

## Thời gian

| | mmBERT lần 2 | mmBERT lần 3 | BGE-M3 lần 2 | BGE-M3 lần 3 |
|---|---|---|---|---|
| Giây/bước, trung vị | 26,1 | 28,2 | 48,8 | 53,0 |
| Giây/bước, tối đa | 40,6 | 43,8 | 69,2 | 75,5 |
| Encode không gradient, trung vị (giây) | 6,52 | 5,86 | 9,60 | 10,33 |
| Encode lại có gradient, trung vị (giây) | 19,24 | 22,09 | 38,80 | 42,34 |
| Đánh giá dev ở bước 115 (giây) | 296 | 266 | 433 | 474 |
| Lưu `best/` + `last/` sau đánh giá (giây) | 7,2 | 7,4 | 18,5 | 18,2 |

- BGE-M3 chạy cùng đường code như lần 2 nhưng chậm hơn khoảng 8% ở mọi pha, kể cả pha không gradient và đánh giá dev. Vậy máy Kaggle lần này chậm hơn, không phải do code.
- mmBERT: pha encode lại có gradient chậm hơn 15% vì giờ tính lại activation (gradient checkpointing), trong khi pha không gradient và đánh giá dev lại nhanh hơn. 28,2 giây/bước gần với memprobe (27,1 giây, cũng bật checkpointing).
- So với tốc độ dùng trong bảng ước tính giờ GPU của MEMPROBE_V1.md (27,1 và 49,7 giây/bước), lần này chậm hơn khoảng 4% (mmBERT) và 7% (BGE-M3). Nên cộng khoảng 10% dư khi chốt ngân sách.
