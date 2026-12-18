# Lexi demo

Lexi là phần demo chính của TLCN. Từ checkout này, chọn notebook tương ứng với kiến trúc đang thử.

| Phiên | Notebook | Gói và cấu hình |
| --- | --- | --- |
| Worker GPU riêng, backend chạy trên máy | [Worker Colab A100](lexi_gpu_a100_drive.ipynb) | Gói cố định `lexi-r9-p1-360-v1` và mã worker theo `worker_code/current.json`. [Kho gói Lexi](https://drive.google.com/drive/folders/1veIKL70RinbhTzTMO0x25dm2IXv8Fvws) |
| Worker demo Colab L4 | [Demo Colab v26](lexi_v26_colab_l4_tunnel.ipynb) | Gói r9 và overlay v26 theo cấu hình trong notebook. |

- [Frontend](../../frontend/) phục vụ giao diện hỏi đáp. [Trang quản trị](../../admin_dashboard/) có README và lệnh dựng riêng.
- [Khởi động backend](../../scripts/run_local_demo.py) đọc `--qa-config`. [Trình đóng gói demo r9](../../scripts/build_r9_web_demo.py) chuẩn bị đầu vào cho runtime.
- Các bản phát hành, receipt và công cụ publish worker đã có trên đĩa TLCN nằm ở `artifacts/runs/expand/web_demo_2026-12-14/`. Hướng dẫn cấu hình backend tách GPU nằm trong `drive_release/README.md` của lượt này.
- Bản [Colab v20–v25](../../notebooks/runtime/lexi/archive/colab/), [kernel Kaggle cũ](../../notebooks/runtime/lexi/archive/kaggle/) và [smoke v20](../../notebooks/testing/lexi/lexi_v20_smoke.ipynb) dùng để đối chiếu các lần phát hành.
