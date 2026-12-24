# Quy trình thực nghiệm TLCN

Báo cáo dùng corpus v2 r9 ở `data/processed/official_v2/2026-11-18_r9/`. Tập `dev_b` dùng để chọn checkpoint. Q1 so sánh B0 với C1 trên `eval_full`. Q2 so sánh năm cấu hình trong khung C1 trên `test_b`. Đọc receipt trước khi chọn đầu vào. [Nguồn bảng và cách lấy lại các gói r9](../result/README.md#nguồn-thực-nghiệm-của-báo-cáo)

| Công đoạn | Điểm vào |
| --- | --- |
| Dữ liệu | [Dựng corpus v2](../scripts/official_v2/corpus/build.sh), [đóng gói train](../scripts/official_v2/dataset/make_train_package.py). Để chấm lại báo cáo, dùng corpus và split đã chốt trên Drive. |
| Train | [Dựng kernel Kaggle](../scripts/kaggle/dense_training/build_kernels.py) từ [cấu hình P1 r9ab](../configs/training/dense/p1_bge_m3_v2_r9ab_10ep.yaml) hoặc [C1-mmBERT r9ab](../configs/training/dense/c1_mmbert_v2_r9ab_10ep.yaml). Hệ được báo cáo dùng P1 bước 360 và mmBERT bước 450. |
| Truy hồi và chấm | [Chuẩn bị ranking](../scripts/official_v2/retrieval/prepare_combined.py), [xếp hạng dense](../scripts/official_v2/retrieval/rank_dense.py), [chấm theo Điều](../scripts/official_v2/retrieval/score_rankings.py), [chấm rerank](../scripts/official_v2/rerank/score_rerank.py). Xem [đường dẫn receipt và kết quả](../result/README.md#nguồn-thực-nghiệm-của-báo-cáo). |
| Kiểm thử | [Test trong repo](../tests/) chạy qua pytest. Trình dựng kernel hỗ trợ `check`, `memprobe` và `vramdiag` khi cần kiểm môi trường GPU của gói cụ thể. |
| Lexi | [Vận hành web và cấu hình GPU](serving/). |

Ví dụ dựng kernel P1 từ gói r9. Lệnh tạo mã kernel và metadata để kiểm trước khi gửi lên Kaggle.

```bash
uv run --no-sync python scripts/kaggle/dense_training/build_kernels.py train \
  --dataset phctontrn/tlcn-train-v2-r9 --owner phctontrn \
  --config p1_bge_m3_v2_r9ab_10ep.yaml --seed 11 --lr 1e-5 --temperature 0.02
```

Mã sinh ra mặc định nằm dưới `artifacts/runs/expand/kaggle_dense_kernels/`. Log, output và receipt của từng lần chạy theo [quy ước artifact](../artifacts/). Gắn credential từ môi trường đã chuẩn bị.

## Phân tích dữ liệu r9

[Kế hoạch bổ sung notebook phân tích và demo r9](KE_HOACH_NOTEBOOK_R9.md).

| Notebook | Nội dung |
| --- | --- |
| [01 · Corpus](analysis/r9/01-phan-tich-corpus-r9.ipynb) | Chặng xử lý, độ dài unit và mẫu bóc Điều. |
| [02 · Dataset](analysis/r9/02-phan-tich-dataset-r9.ipynb) | Phân bố train, dev, test và synthetic. |
| [03 · Đồ thị](analysis/r9/03-phan-tich-do-thi-va-phien-ban-dieu-r9.ipynb) | Cạnh sửa đổi r9 và mẫu provision version C1. |
| [04 · Từ điển](analysis/r9/04-phan-tich-luoc-do-du-lieu-r9.ipynb) | Lược đồ, khóa nối và nhãn trong JSONL. |
| [05 · Bản ghi mẫu](analysis/r9/05-phan-tich-ban-ghi-mau-r9.ipynb) | Đọc nguồn, provision, unit, QA và các bản ghi từng tập. |
| [06 · Nội dung gần trùng và sai Điều](analysis/r9/06-phan-tich-noi-dung-gan-trung-va-sai-dieu.ipynb) | Đối chiếu văn bản, điều kiện ngày, strict, credited và negative cùng chủ đề. |
| [07 · Giao tập và mask](analysis/r9/07-phan-tich-giao-tap-va-mask-r9.ipynb) | Đếm giao theo câu và Điều, đối chiếu mask từ bản ghi. |
| [08 · Rà nhãn thủ công](analysis/r9/08-phan-tich-ra-nhan-thu-cong-r9.ipynb) | Phân tích 206 cặp, bảy lần đổi nhãn và độ đồng thuận v1/v2. |
| [09 · Từ HTML nguồn đến unit r9](analysis/r9/09-nguon-raw-den-unit-r9.ipynb) | Một Điều trong HTML được giữ cấu trúc thế nào, rồi đổi thành đoạn mà bộ truy hồi đọc ra sao? |
| [10 · Từ câu hỏi nguồn đến gold r9](analysis/r9/10-qa-den-gold-r9.ipynb) | Một viện dẫn đi vào gold bằng khóa nào? Mẫu dùng cùng câu Bằng khen với notebook 11. |
| [11 · Ba bản ghi train, dev và test](analysis/r9/11-truy-vet-train-dev-test-r9.ipynb) | [Quy tắc từ split đến panel](../docs/reports/TLCN-bao-cao-du-lieu-cau-hoi-QA-v2-r9.md). Dùng một ID cố định cho mỗi nhánh. |
| [12 · Seed synthetic đến gói train](analysis/r9/12-synthetic-tu-seed-den-train-r9.ipynb) | Một mẫu lô 2b được giữ ở multi2 và một mẫu nhiều Điều xuất hiện ở cả hai bản. So từng nhánh để giải thích khác biệt giữa dataset và gói trainer. |
| [13 · Positive, negative và gói trainer](analysis/r9/13-positive-negative-va-goi-train-r9.ipynb) | Phân biệt nhãn ứng viên do nguồn mining gán với quyết định nhiễu. Dò lại chính các đoạn đã được đưa vào gói multi3. |
| [14 · Hiệu lực quanh mốc kết thúc](analysis/r9/14-version-dieu-va-eligibility-r9.ipynb) | Chạy luật thời gian của scorer corpus v2 trên một Điều thật có hai cận. Xem notebook 03 để đối chiếu định danh version của C1. |
| [15 · Cạnh đồ thị đến hai đầu Điều](analysis/r9/15-graph-tu-canh-den-evidence-r9.ipynb) | Đọc cạnh sửa đổi thật và truy ngược hai đầu về corpus. Cạnh snapshot và trace hệ thống có phạm vi chứng minh khác nhau. |
| [16 · Checkpoint và điểm dev](analysis/r9/16-chon-checkpoint-tren-dev-b.ipynb) | Đối chiếu checkpoint đã khóa và điểm dev trong receipt chấm Q2. Các điểm tổng hợp không cung cấp đường cong theo step của cả lượt train. |
| [17 · Q1 trên eval_full](analysis/r9/17-q1-b0-c1-tren-eval-full.ipynb) | Mở điểm đã chấm và truy lại ít nhất một query ID mà các hệ cho điểm khác nhau. |
| [18 · Q2 trên test_b](analysis/r9/18-q2-nam-cau-hinh-tren-test-b.ipynb) | Mở điểm đã chấm và truy lại ít nhất một query ID mà các hệ cho điểm khác nhau. |
| [19 · Từ pool đến rerank](analysis/r9/19-tu-ung-vien-qua-rrf-den-rerank.ipynb) | Đối chiếu chênh lệch pre/post trong scorer đã chốt. Ranking thành phần và score từng ứng viên cần gói bàn giao để lần hoàn chỉnh từng câu. |
| [20 · Chấm với hai bộ gold](analysis/r9/20-gold-goc-va-gold-mo-rong.ipynb) | So cùng hệ và chế độ max-pool khi mở rộng gold. Notebook 08 trình bày quyết định của người rà. |
| [21 · Độ nhạy của RRF](analysis/r9/21-do-nhay-trong-so-rrf.ipynb) | Xem các cấu hình tóm tắt trên cùng k=60 của artifact. Hàng kết quả lưu cặp khoảng bất định khi có. |
| [22 · ALQAC và VMTEB](analysis/r9/22-doi-chung-ngoai-mien.ipynb) | Đọc kết quả tổng hợp đã chấm. ALQAC được tổng hợp có trọng số theo mẫu số từng tập con. |
| [23 · Lexi từ câu hỏi đến trích dẫn](analysis/r9/23-demo-lexi-tu-query-den-trich-dan.ipynb) | Mở bản ghi trả lời thật từ audit web và so với một lượt thiếu evidence. |

## Phân tích sâu kết quả và chọn RRF

| Notebook | Nội dung |
| --- | --- |
| [24 · Chọn cấu hình RRF](analysis/r9/24-chon-cau-hinh-rrf-r9.ipynb) | Lưới trọng số và k, mốc 3:2:1, đỉnh và vùng gần đỉnh trên dev, ổn định qua 5 fold, paired CI trên test. |
| [25 · Q1 theo câu và nhóm](analysis/r9/25-ket-qua-q1-theo-cau-va-nhom.ipynb) | Số câu tăng, giảm, hòa theo độ sâu; nhóm một/nhiều Điều và cờ in_train; ví dụ thật. |
| [26 · Q2 theo câu và nhóm](analysis/r9/26-ket-qua-q2-theo-cau-va-nhom.ipynb) | So P1 với mmBERT, mmBERT với C1; phân rã theo độ sâu và số Điều, mở mẫu gold/mask. |
| [27 · Hiệu ứng rerank](analysis/r9/27-hieu-ung-rerank-theo-do-sau-va-nhom.ipynb) | Chênh lệch và CI theo độ sâu; đóng góp của từng nhóm câu trên eval_full và test_b. |

Mở [notebook GPU worker của web Lexi](serving/lexi-colab-gpu-worker.ipynb) từ nhóm notebook vận hành. Hướng dẫn cấu hình web nằm tại [web Lexi](serving/).

Xem [quy trình đánh giá r9](../docs/EVAL_PROTOCOL.md).

## Lượt chạy lịch sử

- Notebook [dựng dense index B0](data/dense_index.ipynb) là đầu vào của [packager B0](../scripts/kaggle/prepare_dense_kaggle.py).
- [Gói ngày 19/12](https://drive.google.com/file/d/19oGNyBR2bNdKdBxAWSVOJILflVKTjPLb/view) có notebook Lexi đời trước, log test train, quy trình corpus cũ và tài liệu bàn giao train v49/v51. Chạy `tar --zstd -tf <gói>` để tra đường dẫn gốc.
- Các notebook đánh giá đối chứng đời trước nằm trong `notebook-doi-chung-cu.tar.zst`. Các tag `archive/2026-12-18/sang/{graph-zerank-c1,reranker-devb-r4,recover-toan-2026-11-19}` giữ các phiên bản `run_hyb_p1_colab.ipynb`. Tag `archive/2026-12-18/tmp_brch` giữ notebook dense index cũ. [Kho Drive và hướng dẫn khôi phục](https://drive.google.com/drive/folders/1fXjd3onZPT2JCKm7PU2Y4fY6S9qnaLi-)
