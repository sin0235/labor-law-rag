# Lexi demo

[Mở notebook GPU worker](lexi_gpu_worker.ipynb). Notebook mặc định chọn A100. Nếu Colab cấp L4, đặt `EXPECTED_GPU = "L4"` trước khi chạy. Notebook đọc gói `lexi-r9-p1-360-v1` và mã theo `worker_code/current.json`. Chế độ mặc định kiểm dense P1, Yuanbao và NLI rồi dừng. [Kho gói Lexi](https://drive.google.com/drive/folders/1veIKL70RinbhTzTMO0x25dm2IXv8Fvws)

Khi thử với backend, bật `OPEN_GPU_TUNNEL` trong notebook và dùng `lexi_backend_config.json` cho `--qa-config`. Backend xử lý hiệu lực, chọn căn cứ, gọi 9router và giữ SQLite. Hướng dẫn nối worker và cấu hình nằm trong `artifacts/runs/expand/web_demo_2026-12-14/drive_release/README.md` trên đĩa TLCN. [Lệnh chạy backend](../../scripts/run_local_demo.py) · [Frontend](../../frontend/) · [Admin](../../admin_dashboard/)

Colab v26 khởi động server ngay trong phiên Colab và lấy gói r9 qua Kaggle. Khi cần khôi phục đúng bản đó, lấy `web/lexi/lexi_v26_colab_l4_tunnel.ipynb` trong gói lưu. Gói cũng có bản gốc của notebook GPU worker với tên cũ. [Hai notebook gốc](https://drive.google.com/file/d/17wf8qmz6FeXnAdvlrYNSN6nxQB8kgcwc/view) · [Các bản phát hành trước](https://drive.google.com/file/d/19oGNyBR2bNdKdBxAWSVOJILflVKTjPLb/view)
