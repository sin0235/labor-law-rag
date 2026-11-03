# Đo bộ nhớ và thời gian train trên batch thật (kernel `tlcn-dense-memprobe` v1, 03/11/2026)

- Code commit `564adfe`. GPU Tesla T4, 14,56 GB; trainer dùng GPU 0. Kernel chạy 742 giây.
- Kernel chạy đúng `backward_batch` của trainer (GradCache, fp16, gradient checkpointing) trên batch thật của epoch 0 (seed 11, 64 câu/batch).
- Trạng thái AdamW được cấp sẵn, nên số đo là trạng thái ổn định giữa lượt train.
- Mỗi ngân sách đo 2 batch: batch có tổng token lớn nhất, và batch trung vị.
- File gốc: `report.json`, `progress.jsonl`, `kaggle.log`.

## Bộ nhớ đỉnh (GB) theo ngân sách GradCache (token/mini-batch)

| Ngân sách | mmBERT nặng nhất | mmBERT trung vị | BGE-M3 nặng nhất | BGE-M3 trung vị |
|---|---|---|---|---|
| Nền (model + AdamW) | 3,49 | | 6,36 | |
| **8192** | **6,65** | **6,10** | **10,73** | **10,65** |
| 16384 | 8,08 | 7,07 | 11,92 | 12,39 |
| 32768 | 10,98 | 9,34 | **tràn** (mini-batch 91 chuỗi × 358 token) | (không đo) |

- Đỉnh phụ thuộc hình dạng mini-batch (số chuỗi × độ dài), không chỉ phụ thuộc tổng token. Ví dụ BGE-M3 ở 16384: batch trung vị có đỉnh cao hơn batch nặng nhất.
- Pha encode không gradient đạt tối đa 8,74 GB (BGE-M3, 16384, đã gồm nền).

## Thời gian một bước (giây)

| Ngân sách | mmBERT nặng nhất | mmBERT trung vị | BGE-M3 nặng nhất | BGE-M3 trung vị |
|---|---|---|---|---|
| **8192** | 63,2* | **27,1** | **68,0** | **49,7** |
| 16384 | 46,6 | 28,9 | 72,5 | 61,7 |
| 32768 | 58,8 | 36,8 | tràn | |

\* Lần chạy đầu tiên của mmBERT có thêm thời gian torch.compile (pha encode 21,1 giây so với 5,4 giây ở batch sau).

8192 nhanh nhất, vì mini-batch nhỏ thì ít padding hơn. Ví dụ BGE-M3 trung vị: 149.599 token sau padding ở 8192, so với 165.448 ở 16384.

**Chọn:**
- `train.gradcache_mini_batch_tokens = 8192` cho cả hai backbone: an toàn nhất (BGE-M3 còn trống 3,8 GB) và nhanh nhất.
- `eval.batch_tokens = 16384`: mức encode không gradient lớn nhất đã đo được khi có trạng thái AdamW.

## Token mỗi batch (epoch 0, 229 batch × 64 câu)

| Ô | Trung vị | Lớn nhất | Tổng một epoch |
|---|---|---|---|
| C1-mmBERT (`pairs_dpr`) | 149.954 | 184.305 | 34.652.174 |
| C1-mmBERT + dữ liệu đề xuất (`pairs`) | 173.861 | 217.095 | 39.709.834 |
| P1 − dữ liệu đề xuất (BGE-M3, `pairs_dpr`) | 137.760 | 169.171 | 31.728.898 |
| P1 (BGE-M3, `pairs`) | 158.938 | 198.729 | 36.322.445 |

## Ước tính thời gian train

Cách tính:
- Train mỗi epoch = tổng token của epoch × (giây/token của batch trung vị ở ngân sách 8192). Tốc độ: mmBERT 1,80e-4 giây/token, BGE-M3 3,61e-4 giây/token.
- Cộng 2 lần đánh giá dev mỗi epoch. Thời gian một lần lấy theo encode toàn corpus ở kernel `tlcn-dense-backbone-check` v2: mmBERT 284 giây, BGE-M3 439 giây.
- **Chưa tính** thời gian lưu `last/` và `best/` sau mỗi lần đánh giá, và khoảng 5 phút nạp lại mỗi khi resume sang phiên mới. Early stopping có thể làm lượt ngắn hơn.

| Ô | Giờ/epoch | 1 lượt × 5 epoch | 1 lượt × 3 epoch |
|---|---|---|---|
| C1-mmBERT | 1,89 | 9,5 | 5,7 |
| C1-mmBERT + dữ liệu đề xuất | 2,15 | 10,7 | 6,4 |
| P1 − dữ liệu đề xuất | 3,42 | 17,1 | 10,3 |
| P1 | 3,89 | 19,4 | 11,7 |

Tổng giờ GPU cho cả lưới (4 ô):

| Số lượt mỗi ô | Tối đa 5 epoch | Tối đa 3 epoch |
|---|---|---|
| 6 lượt (4 cấu hình × 1 seed + 2 seed thêm, như hiện tại) | **khoảng 341 giờ** | khoảng 205 giờ |
| 4 lượt (2 cấu hình × 1 seed + 2 seed thêm) | khoảng 227 giờ | khoảng 137 giờ |

Một lượt BGE-M3 5 epoch (17–19 giờ) cần 2 phiên Kaggle 12 giờ; trainer đã có resume cho trường hợp này.
