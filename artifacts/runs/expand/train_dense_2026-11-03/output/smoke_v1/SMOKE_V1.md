# Smoke train lần 1 (03/11/2026): log và thời gian

Hai kernel Kaggle, cùng code commit `77af35e`, chạy song song, đều lỗi **tràn VRAM** khi train.

| Kernel | Ô | lr | temperature | seed | Dừng dự kiến |
|---|---|---|---|---|---|
| `sangphanwpgg/tlcn-smoke-c1-mmbert-dpr` | C1-mmBERT, `pairs_dpr` | 1e-4 | 0,05 | 11 | bước 120 |
| `sangphanwpgg/tlcn-smoke-p1-bge-m3-dpr` | P1 − dữ liệu đề xuất, `pairs_dpr` | 1e-5 | 0,02 | 11 | bước 120 |

File gốc của từng kernel nằm trong thư mục con cùng tên ô:

| File | Nội dung |
|---|---|
| `progress.jsonl` | Các giai đoạn của runner (cài gói, tìm dữ liệu, môi trường, bắt đầu train) |
| `heartbeat.json` | Trạng thái ghi mỗi 60 giây (lần cuối trước khi lỗi) |
| `environment.json` | GPU, RAM, ổ đĩa, phiên bản thư viện, commit code |
| `metrics.jsonl` | Số liệu từng bước train và đánh giá dev (dạng dài, `time_s` tính từ lúc logger mở) |
| `config.json` | Config đã phân giải (YAML + giá trị chọn từ CLI) |
| `failure_receipt.json` | Lỗi và traceback |
| `kaggle.log` | Log đầy đủ của Kaggle (stdout, stderr) |

## Môi trường (cả hai kernel)

- 2 × Tesla T4, 14,56 GB mỗi GPU, capability 7.5; trainer chỉ dùng GPU 0.
- RAM 31,35 GB, 4 CPU.
- `/kaggle/working` trống 19,5 GB; `/kaggle/temp` trống 966 GB.
- torch 2.11.0+cu130, transformers 4.57.6, sentence-transformers 5.7.0.
- Dữ liệu mount ở `/kaggle/input/datasets/phctontrn/vn-labor-law-rag-c1-v49`.

## Dòng thời gian (giây tính từ lúc kernel bắt đầu)

| Mốc | C1-mmBERT | P1 (BGE-M3) |
|---|---|---|
| Cài gói xong, tìm thấy dữ liệu | 26 | 27 |
| Bắt đầu train | 37 | 38 |
| Xong nạp model, dựng window toàn corpus, đánh giá dev bước 0 | khoảng 301 (mất khoảng 264) | khoảng 491 (mất khoảng 453) |
| Bước 1 | **tràn VRAM, khoảng 425** | xong, khoảng 562 (68,7 giây/bước) |
| Bước 2 | | xong, khoảng 615 (52,5 giây/bước) |
| Bước 3 | | xong, khoảng 678 (63,2 giây/bước) |
| Bước 4 | | **tràn VRAM, khoảng 797** |

## Đánh giá dev bước 0 (chưa train)

| | recall@10 | recall@50 | recall@100 | MRR@10 |
|---|---|---|---|---|
| mmBERT, OFFICIAL_QA (41 câu) | 0,0244 | 0,0488 | 0,0488 | 0,0041 |
| mmBERT, SYNTHETIC (1.086 câu) | 0,0018 | 0,0226 | 0,0345 | 0,0003 |
| BGE-M3, OFFICIAL_QA | 0,1341 | 0,3537 | 0,4878 | 0,0692 |
| BGE-M3, SYNTHETIC | 0,4941 | 0,7494 | 0,8566 | 0,2486 |

mmBERT chưa train gần bằng 0: đúng dự kiến, vì mmBERT chỉ tiền huấn luyện MLM, chưa học truy xuất.

## Các bước train của BGE-M3

| Bước | loss | Giây | Optimizer | grad_norm | VRAM đỉnh (GB) | pos_cos | margin | top1_acc | in-batch neg/câu |
|---|---|---|---|---|---|---|---|---|---|
| 1 | 1,4528 | 68,7 | GradScaler bỏ qua (fp16 tràn số) | | 10,01 | 0,674 | 0,0038 | 0,500 | 240,8 |
| 2 | 1,6793 | 52,5 | GradScaler bỏ qua (fp16 tràn số) | | 10,01 | 0,655 | 0,0003 | 0,497 | 236,8 |
| 3 | 1,7497 | 63,2 | chạy, cấp trạng thái AdamW | 39,60 | 10,58 | 0,647 | −0,0031 | 0,464 | 245,7 |

- Mỗi câu có đúng 3 hard negative `N_LEX`, đúng hợp đồng ô DPR. In-batch negative bị mask khoảng 0,05%.
- lr warmup bắt đầu từ 0 (khoảng 1e-7 ở bước 2–3), nên loss 3 bước này chưa nói gì về chất lượng.
- Cả 3 batch: mỗi unit 1 window.

## Lỗi

**C1-mmBERT, bước 1.** `OutOfMemoryError`: cấp thêm 48 MB khi PyTorch đã cấp 14,24 GB, còn trống 10,8 MB.

```
training/dense.py:747 train
-> dense.py:339 backward_batch   (GradCache pha 3: encode lại có gradient)
-> dense.py:206 _forward
-> sentence_transformers transformer.py:1196
-> modeling_modernbert.py:869 -> :553 -> :528 compiled_mlp   (MLP qua torch.compile)
```

**P1 (BGE-M3), bước 4** (bước đầu tiên có trạng thái AdamW trong bộ nhớ). `OutOfMemoryError`: cấp thêm 128 MB khi PyTorch đã cấp 13,91 GB, còn trống 26,8 MB.

```
script.py:437 run_train -> dense.py:857 main -> :747 train
-> dense.py:340 backward_batch   (torch.dot(...).backward() ở pha 3)
-> torch/utils/checkpoint.py:1173 unpack_hook -> :1607 recompute_fn   (gradient checkpointing tính lại lớp)
-> modeling_xlm_roberta.py:544 -> :553 feed_forward_chunk -> :482 LayerNorm
```

## Cảnh báo khác trong log (không gây lỗi)

| Thông báo | Ý nghĩa |
|---|---|
| `Token indices sequence length is longer ... (13062 > 8192)` (mmBERT), `(11933 > 8192)` (BGE-M3) | Lúc đếm token toàn văn của unit trước khi chia window; chuỗi này không đưa vào model |
| `Could not find cuda drivers on your machine` | Thông báo của thư viện khác có sẵn trong image Kaggle; trainer vẫn dùng GPU (có số liệu VRAM) |
| `Not enough SMs to use max_autotune_gemm mode` (mmBERT) | torch.compile của ModernBERT trên T4 bỏ chế độ tự dò tối ưu |
| `lr_scheduler.step()` trước `optimizer.step()` (BGE-M3) | Khi GradScaler bỏ qua bước optimizer, trainer vẫn tiến lịch lr; sửa ở lần sau |

## Nhận định và bước tiếp

- Ngân sách GradCache 32.768 token chọn theo kernel `tlcn-dense-backbone-check` v2. Kernel đó đo bằng chuỗi giả **không padding**, tối đa 64 chuỗi, nên không đại diện cho batch thật. Batch thật có padding (kèm attention mask) và có thể gom hàng trăm chuỗi ngắn. Với BGE-M3, phần activation của mini-batch thật khoảng 6 GB, so với khoảng 0,8 GB ở kernel đo. Nguyên nhân cụ thể **chưa xác định**.
- Kernel `tlcn-dense-memprobe` (commit `26e7fe3`) đo lại bằng đúng `backward_batch` trên batch thật, trạng thái AdamW cấp sẵn, ngân sách 8192/16384/32768. Kernel cũng ghi tổng token mỗi batch của cả ô `dpr` và `proposed` để ước thời gian epoch. GradCache cho gradient giống hệt ở mọi ngân sách, nên ngân sách chỉ ảnh hưởng tốc độ.
- **Thời gian** (ước tính sơ bộ, chờ memprobe): BGE-M3 khoảng 60 giây/bước, tức khoảng 4 giờ/epoch (229 bước + 2 lần đánh giá) và khoảng 20 giờ cho một lượt 5 epoch. mmBERT chưa đo, ước khoảng 11 giờ/lượt. Lưới 24 lượt có thể lên tới khoảng 370 giờ GPU. Cần chốt ngân sách và hướng giảm.
