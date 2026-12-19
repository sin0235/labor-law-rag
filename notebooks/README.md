# Quy trình thực nghiệm TLCN

Báo cáo dùng corpus v2 r9 ở `data/processed/official_v2/2026-11-18_r9/`. Tập `dev_b` dùng để chọn checkpoint. Q1 so sánh B0 với C1 trên `eval_full`. Q2 so sánh năm cấu hình trong khung C1 trên `test_b`. Đọc receipt trước khi chọn đầu vào. [Nguồn bảng và cách lấy lại các gói r9](../docs/final/README.md#nguồn-thực-nghiệm-của-báo-cáo)

| Công đoạn | Điểm vào |
| --- | --- |
| Dữ liệu | [Dựng corpus v2](../scripts/official_v2/build.sh), [đóng gói train](../scripts/official_v2/make_train_package.py). Để chấm lại báo cáo, dùng corpus và split đã chốt trên Drive. |
| Train | [Dựng kernel Kaggle](../scripts/kaggle/dense_training/build_kernels.py) từ [cấu hình P1 r9ab](../configs/training/dense/p1_bge_m3_v2_r9ab_10ep.yaml) hoặc [C1-mmBERT r9ab](../configs/training/dense/c1_mmbert_v2_r9ab_10ep.yaml). Hệ được báo cáo dùng P1 bước 360 và mmBERT bước 450. |
| Truy hồi và chấm | [Chuẩn bị ranking](../scripts/official_v2/prepare_combined.py), [xếp hạng dense](../scripts/official_v2/rank_dense.py), [chấm theo Điều](../scripts/official_v2/score_rankings.py), [chấm rerank](../scripts/official_v2/score_rerank.py). Xem [đường dẫn receipt và kết quả](../docs/final/README.md#nguồn-thực-nghiệm-của-báo-cáo). |
| Kiểm thử | [Test trong repo](../tests/) chạy qua pytest. Trình dựng kernel hỗ trợ `check`, `memprobe` và `vramdiag` khi cần kiểm môi trường GPU của gói cụ thể. |
| Lexi | [Demo và cấu hình GPU](../web/lexi/). |

Ví dụ dựng kernel P1 từ gói r9. Lệnh tạo mã kernel và metadata để kiểm trước khi gửi lên Kaggle.

```bash
uv run --no-sync python scripts/kaggle/dense_training/build_kernels.py train \
  --dataset phctontrn/tlcn-train-v2-r9 --owner phctontrn \
  --config p1_bge_m3_v2_r9ab_10ep.yaml --seed 11 --lr 1e-5 --temperature 0.02
```

Mã sinh ra mặc định nằm dưới `artifacts/runs/expand/kaggle_dense_kernels/`. Log, output và receipt của từng lần chạy theo [quy ước artifact](../artifacts/). Gắn credential từ môi trường đã chuẩn bị.

## Lượt chạy lịch sử

- [Danh mục 29 kernel Kaggle dạng `.py`](KAGGLE_KERNELS.md) giữ đường dẫn và nhiệm vụ của từng lượt. Notebook [dựng dense index B0](data/dense_index.ipynb) là đầu vào của [packager B0](../scripts/kaggle/prepare_dense_kaggle.py).
- [Gói ngày 19/12](https://drive.google.com/file/d/19oGNyBR2bNdKdBxAWSVOJILflVKTjPLb/view) có notebook Lexi đời trước, log test train, quy trình corpus cũ và tài liệu bàn giao train v49/v51. Chạy `tar --zstd -tf <gói>` để tra đường dẫn gốc.
- Các notebook đánh giá đối chứng đời trước nằm trong `notebook-doi-chung-cu.tar.zst`. Các tag `archive/2026-12-18/sang/{graph-zerank-c1,reranker-devb-r4,recover-toan-2026-11-19}` giữ các phiên bản `run_hyb_p1_colab.ipynb`. Tag `archive/2026-12-18/tmp_brch` giữ notebook dense index cũ. [Kho Drive và hướng dẫn khôi phục](https://drive.google.com/drive/folders/1fXjd3onZPT2JCKm7PU2Y4fY6S9qnaLi-)
