# Notebook TLCN

| Việc | Điểm vào |
| --- | --- |
| Tái lập kết quả trong báo cáo | [Nguồn bảng và hình chính](../docs/final/README.md#nguồn-thực-nghiệm-của-báo-cáo) |
| Chuẩn bị corpus v2 và gói train | [`build.sh`](../scripts/official_v2/build.sh) và [`make_train_package.py`](../scripts/official_v2/make_train_package.py) |
| Dựng dense index | [`data/dense_index.ipynb`](data/dense_index.ipynb) và [`prepare_dense_kaggle.py`](../scripts/kaggle/prepare_dense_kaggle.py) |
| Huấn luyện dense | [Runner](../artifacts/runs/expand/train_dense_2026-11-03/runner.py) và [cấu hình](../configs/training/dense/) |
| Đánh giá corpus v2 | [`eval_retrieval.py`](../scripts/official_v2/eval_retrieval.py) và [danh mục kernel Kaggle](KAGGLE_KERNELS.md) |
| Chạy và kiểm tra Lexi | [Điểm vào demo](../web/lexi/) và [smoke Kaggle v20](testing/lexi/lexi_v20_smoke.ipynb) |

## Bản chạy lịch sử

Các notebook đánh giá `c1_article_dense_2026-11-16`, `c1_hybrid_native_2026-11-16`, `c1_seed200_control_2026-11-16` và báo cáo `eval_c1_mmbert_real_v5_2026-11-17` nằm trong gói `notebook-doi-chung-cu.tar.zst`. Gói giữ đường dẫn gốc, gồm cả notebook P1 có overlay nhúng và hai bản native đã chạy. [Kho lưu và hướng dẫn khôi phục](https://drive.google.com/drive/folders/1fXjd3onZPT2JCKm7PU2Y4fY6S9qnaLi-)

Các tag `archive/2026-12-18/sang/graph-zerank-c1` và `archive/2026-12-18/sang/reranker-devb-r4` giữ phiên bản riêng của `run_hyb_p1_colab.ipynb` và hai báo cáo Q1/Q2. Tag `archive/2026-12-18/sang/recover-toan-2026-11-19` giữ một phiên bản khác của `run_hyb_p1_colab.ipynb`. Tag `archive/2026-12-18/tmp_brch` giữ bản cũ của `notebooks/kaggle/dense_index.ipynb`.

Đặt notebook mới theo công đoạn. Output, gói dữ liệu và receipt nằm trong `artifacts/runs/expand/<lượt>/`. Bản nguồn trong Git dùng cấu hình xác thực bên ngoài file.
