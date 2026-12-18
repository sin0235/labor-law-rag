# Notebook TLCN

| Việc | Điểm vào |
| --- | --- |
| Chuẩn bị corpus v2 và gói train | [`scripts/official_v2/build.sh`](../scripts/official_v2/build.sh), [`scripts/official_v2/make_train_package.py`](../scripts/official_v2/make_train_package.py) |
| Dựng dense index | [`data/dense_index.ipynb`](data/dense_index.ipynb). Dùng [`prepare_dense_kaggle.py`](../scripts/kaggle/prepare_dense_kaggle.py) để dựng gói Kaggle. |
| Huấn luyện dense | [Runner train](../artifacts/runs/expand/train_dense_2026-11-03/runner.py) và [cấu hình dense](../configs/training/dense/). Các lượt train hiện có chạy bằng runner hoặc kernel Python. |
| Đánh giá truy xuất | [`evaluation/`](evaluation/) cho notebook Colab đã thu thập. Corpus v2 dùng [`eval_retrieval.py`](../scripts/official_v2/eval_retrieval.py) theo cấu hình của lượt chạy. |
| Kiểm tra Lexi | [`testing/lexi/lexi_v20_smoke.ipynb`](testing/lexi/lexi_v20_smoke.ipynb) cho lượt kiểm tra khởi động v20. |
| Chạy GPU worker Lexi | [`runtime/lexi/`](runtime/lexi/) chứa notebook A100 và bản v26 cho L4. [Lịch sử Colab](runtime/lexi/archive/colab/) có các bản v20–v25. [Lịch sử Kaggle](runtime/lexi/archive/kaggle/) có các bản khôi phục và bản phát hành v20, v20b, v21–v26. |
| Dựng bảng và hình | [`reports/`](reports/) chứa báo cáo Q1 và Q2 của lượt `eval_c1_mmbert_real_v5_2026-11-17`. |

## Notebook đánh giá và phiên bản địa phương

- [`c1_article_dense_2026-11-16/`](evaluation/c1_article_dense_2026-11-16/) có notebook BGE-M3/AITeamVN trên Git. Bốn notebook P1 trên đĩa TLCN gồm [`run_p1_dense_colab`](evaluation/c1_article_dense_2026-11-16/run_p1_dense_colab.ipynb), [`run_p1_shard0_colab`](evaluation/c1_article_dense_2026-11-16/run_p1_shard0_colab.ipynb), [`run_p1_shard1_colab`](evaluation/c1_article_dense_2026-11-16/run_p1_shard1_colab.ipynb) và [`run_p1_merge_colab`](evaluation/c1_article_dense_2026-11-16/run_p1_merge_colab.ipynb). Chúng dùng overlay nhúng và được `.gitignore` giữ ở checkout cục bộ. Mở notebook trên runtime Colab theo hướng dẫn trong từng file.
- [`c1_hybrid_native_2026-11-16/`](evaluation/c1_hybrid_native_2026-11-16/) có notebook C1, C1-BM25, C1-AITeamVN và P1. [`executed_outputs_2026-11-16/`](evaluation/c1_hybrid_native_2026-11-16/executed_outputs_2026-11-16/) giữ hai bản đã chạy của C1 và C1-BM25.
- [`c1_seed200_control_2026-11-16/`](evaluation/c1_seed200_control_2026-11-16/) có notebook đối chứng C1-SEED200.
- Mã nguồn notebook Lexi trong Git lấy từ `artifacts/runs/expand/web_demo_2026-12-14/`. Các bản gốc, output của cell và cấu hình kernel của từng lượt vẫn ở đó. Hai bản khôi phục v19 và v20 dùng cùng mã cell nên cùng trỏ tới [`lexi_recovered_v19_v20.ipynb`](runtime/lexi/archive/kaggle/lexi_recovered_v19_v20.ipynb).

## Các phiên bản notebook trên tag

| Bản lưu | Notebook có phiên bản riêng trên tag |
| --- | --- |
| `archive/2026-12-18/sang/graph-zerank-c1` và `archive/2026-12-18/sang/reranker-devb-r4` | `run_hyb_p1_colab.ipynb`, `report_q1_b0_vs_c1.ipynb` và `report_q2_dense_slot.ipynb`. Hai tag dùng cùng phiên bản cho cả ba file. |
| `archive/2026-12-18/sang/recover-toan-2026-11-19` | `notebooks/evaluation/c1_hybrid_native_2026-11-16/run_hyb_p1_colab.ipynb`. |
| `archive/2026-12-18/tmp_brch` | `notebooks/kaggle/dense_index.ipynb`. |

Dùng `git show '<tag>:<đường-dẫn>'` để lấy phiên bản đúng. Hai báo cáo Q1/Q2 nằm dưới `notebooks/reports/eval_c1_mmbert_real_v5_2026-11-17/` trên tag.

## Thêm notebook

Đặt notebook mới theo công đoạn. Dùng thư mục `<lượt>_<YYYY-MM-DD>` nếu có nhiều notebook thuộc cùng một lượt chạy. Để payload, output và receipt cùng thư mục gốc của lượt chạy trong `artifacts/runs/expand/`. Khi đưa bản nguồn lên Git, giữ tên cấu hình và đường dẫn đầu vào cần cho người chạy, xóa output của cell và lấy credential qua cấu hình riêng.
