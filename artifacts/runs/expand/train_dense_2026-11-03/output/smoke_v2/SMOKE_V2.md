# Smoke train lần 2 (03/11/2026): cả hai pipeline chạy hết 120 bước

Hai kernel Kaggle, cùng code commit `577870e`, đều xong ở trạng thái `MAX_STEPS` (bước 120), không lỗi.

| Kernel (version 2) | Ô | lr | temperature | seed | Thời gian kernel |
|---|---|---|---|---|---|
| `sangphanwpgg/tlcn-smoke-c1-mmbert-dpr` | C1-mmBERT, `pairs_dpr` | 1e-4 | 0,05 | 11 | 3.949 giây (66 phút) |
| `sangphanwpgg/tlcn-smoke-p1-bge-m3-dpr` | P1 − dữ liệu đề xuất, `pairs_dpr` | 1e-5 | 0,02 | 11 | 7.016 giây (117 phút) |

So với lần 1:
- Ngân sách GradCache giảm từ 32.768 xuống 8192 token.
- Đánh giá dev encode 16.384 token mỗi batch.
- Lịch lr không tiến khi GradScaler bỏ qua bước optimizer.

File gốc của từng kernel nằm trong thư mục con cùng tên ô, giống lần 1. Lần này không có `failure_receipt.json`, và có thêm hai file:
- `receipt.json`: sha256 của dữ liệu và metrics, đường cong dev, config đã phân giải.
- `trainer_state.json`: trạng thái của `last/`, dùng để resume.

Checkpoint (`best/`, `last/`) không đưa vào git. Bản tải về nằm ở `.scratch/kaggle_out/smoke_v2/`.

## Tiêu chí "ổn"

| Tiêu chí | C1-mmBERT | P1 (BGE-M3) |
|---|---|---|
| Không NaN/inf ở loss | đạt (0/120) | đạt (0/120) |
| Loss giảm | 5,35 → 0,68 | 1,66 → 0,57 |
| recall@10 dev OFFICIAL_QA ở bước 115 ≥ bước 0 | 0,024 → **0,200** | 0,134 → **0,293** |
| Lưu `best/` (bước 115) và `last/` (bước 120) kèm `trainer_state.json` | đạt | đạt |
| Bước bị GradScaler bỏ qua không tiến lịch lr | 3 bước bỏ qua (1, 19, 34). `lr_current` = 0,998 × lr đỉnh, khớp 117 lần tiến lịch. | 3 bước bỏ qua (2, 10, 78). Khớp như bên trái. |

Ghi chú: loss là trung bình theo từng nhóm bước. Cột trái là bước 1–10, cột phải là bước 91–120.

## Loss và chỉ số train theo nhóm bước

| Bước | mmBERT loss | mmBERT top1_acc | mmBERT margin | BGE-M3 loss | BGE-M3 top1_acc | BGE-M3 margin |
|---|---|---|---|---|---|---|
| 1–10 | 5,346 | 0,031 | −0,037 | 1,657 | 0,514 | 0,001 |
| 11–30 | 3,989 | 0,276 | −0,023 | 1,341 | 0,595 | 0,013 |
| 31–60 | 1,202 | 0,658 | 0,039 | 0,801 | 0,751 | 0,039 |
| 61–90 | 0,754 | 0,771 | 0,088 | 0,641 | 0,787 | 0,048 |
| 91–120 | 0,680 | 0,771 | 0,095 | 0,568 | 0,803 | 0,056 |

- grad_norm trước clip, trung vị: mmBERT 13,4 (tối đa 34,9); BGE-M3 22,3 (tối đa 50,1). Ngưỡng clip là 1,0.
- Mỗi câu có đúng 3 hard negative `N_LEX`. Khoảng 242 in-batch negative mỗi câu, mask khoảng 0,06%.

## Đánh giá dev

| | recall@10 | recall@50 | recall@100 | MRR@10 |
|---|---|---|---|---|
| mmBERT OFFICIAL_QA (41 câu), bước 0 → 115 | 0,024 → 0,200 | 0,049 → 0,298 | 0,049 → 0,444 | 0,004 → 0,118 |
| mmBERT SYNTHETIC (1.086 câu), bước 0 → 115 | 0,002 → 0,598 | 0,023 → 0,827 | 0,035 → 0,897 | 0,000 → 0,341 |
| BGE-M3 OFFICIAL_QA, bước 0 → 115 | 0,134 → 0,293 | 0,354 → 0,366 | **0,488 → 0,439** | 0,069 → 0,191 |
| BGE-M3 SYNTHETIC, bước 0 → 115 | 0,494 → 0,726 | 0,749 → 0,923 | 0,857 → 0,963 | 0,249 → 0,436 |

- BGE-M3 recall@100 OFFICIAL_QA giảm 0,049, tức 2 trên 41 câu. Mới 115 bước (lr còn ở cuối warmup), nên chưa kết luận được.
- Một lần đánh giá dev ở bước 115 mất 296 giây (mmBERT) và 433 giây (BGE-M3). Số này khớp với ước tính của MEMPROBE_V1.md (284 và 439 giây).
- Sau lần đánh giá dev ở bước 115, lưu `best/` và `last/` mất khoảng 7 giây (mmBERT) và 19 giây (BGE-M3). Thời gian này tính từ dòng dev cuối trong log đến lúc bắt đầu bước 116.

## Thời gian và VRAM mỗi bước (ngân sách GradCache 8192)

| | mmBERT train | mmBERT memprobe | BGE-M3 train | BGE-M3 memprobe |
|---|---|---|---|---|
| Giây/bước, trung vị | 26,1 | 27,1 | 48,8 | 49,7 |
| Giây/bước, tối đa | 40,6 | | 69,2 | |
| VRAM đỉnh, trung vị (GB) | 10,64 | 6,10 | 10,62 | 10,65 |
| VRAM đỉnh, tối đa (GB) | **13,06** | 6,65 | 10,76 | 10,73 |

- Tốc độ khớp memprobe, nên bảng ước tính giờ GPU trong MEMPROBE_V1.md vẫn dùng được.
- Dung lượng checkpoint. mmBERT: `best/` 1,26 GB; `last/` 3,72 GB (model 1,23 GB + `optimizer.pt` 2,46 GB). BGE-M3: `best/` 2,29 GB; `last/` 6,82 GB (model 2,27 GB + `optimizer.pt` 4,53 GB). `/kaggle/working` có 19,5 GB trống.

## Vấn đề mở: VRAM của mmBERT khi train cao gấp đôi memprobe

Cùng một batch, bước 116 của lượt train trùng batch "nặng nhất" của memprobe:
- 184.305 token thật, 194.783 token sau padding, 27 mini-batch.
- Đỉnh pha encode gần như bằng nhau: 4,89 GB khi train, 4,88 GB ở memprobe.
- Đỉnh pha encode lại có gradient khác nhau: **13,05 GB** khi train, 6,65 GB ở memprobe.

BGE-M3 không có chênh lệch này: 10,72 GB khi train, 10,73 GB ở memprobe. VRAM của mmBERT không tăng dần theo bước (đỉnh mỗi khối 20 bước từ 12,97 đến 13,06 GB), nên không phải rò bộ nhớ.

Những điều đã kiểm được:
- ModernBERT trong transformers 4.57.6 chạy MLP qua `@torch.compile(dynamic=True)` (`modeling_modernbert.py:528`). XLM-RoBERTa (BGE-M3) không dùng compile.
- Lượt train đánh giá dev ở bước 0 (`model.eval()`, không gradient, toàn corpus) trước bước 1. Memprobe không làm bước này.

Nguyên nhân **chưa xác định**. Lượt `pairs_dpr` còn dư 1,5 GB. Ô C1-mmBERT + dữ liệu đề xuất (`pairs`) có batch nặng nhất 217.095 token, lớn hơn 18%, nên có nguy cơ tràn VRAM.

**Cập nhật (kernel `tlcn-mmbert-vramdiag`, xem `../vramdiag_v1/VRAMDIAG_V1.md`):** đã xác định nguyên nhân. `model.save()` sinh model card bằng `encode`, và `encode` chuyển model sang eval, làm tắt gradient checkpointing của mmBERT từ bước 1. Compile và đánh giá dev trước không phải nguyên nhân.
