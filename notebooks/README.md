# Notebook

| Thư mục | Nội dung |
|---|---|
| `kaggle/` | Notebook Kaggle tracked trong git (`dense_index.ipynb`) |
| `evaluation/` | Notebook chạy đánh giá trên Colab/Kaggle, mỗi lượt một thư mục theo tên lượt chạy |
| `reports/` | Notebook dựng báo cáo, bảng, hình từ kết quả đã chấm |

Chi tiết `evaluation/`
- `c1_article_dense_2026-11-16/`: dense BGE-M3/P1/AITeamVN gộp theo Điều (`run_p1_dense`, `run_p1_shard0/1`, `run_p1_merge`, `run_bge_aiteamvn_dense`).
- `c1_hybrid_native_2026-11-16/`: C1 hybrid native (`run_hyb_c1`, `_bm25`, `_aiteamvn`, `_p1`) và bản đã chạy ở `executed_outputs_2026-11-16/`.
- `c1_seed200_control_2026-11-16/`: đối chứng C1-SEED200.
- `reports/eval_c1_mmbert_real_v5_2026-11-17/`: báo cáo Q1 (B0 so với C1) và Q2 (khe dense).

Ghi chú
- Notebook mới đặt đúng thư mục theo loại ở trên, tên thư mục con theo `<lượt>_<YYYY-MM-DD>`.
- Các notebook này sinh bởi `make_notebooks.py` / `build_packs.py` nằm trong `artifacts/runs/expand/<lượt>/`; chạy lại script sẽ ghi vào thư mục gốc đó, cần chép sang đây.
- Kết quả, gói dữ liệu và receipt vẫn ở `artifacts/runs/expand/<lượt>/`. Notebook không chứa credential.
