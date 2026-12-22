# Trang quản trị Lexi

Trang `/admin/` hiển thị tổng quan, người dùng, cuộc trò chuyện và trạng thái hệ thống. Gateway Lexi xác thực phiên và kiểm tra quyền quản trị khi xử lý các API tại `/api/admin/`.

## Chạy cục bộ

Chạy từ thư mục gốc của dự án.

```bash
rtk pnpm --dir admin_dashboard install --frozen-lockfile
rtk pnpm --dir admin_dashboard build
rtk .venv/bin/python scripts/serving/run_local_demo.py --host localhost
```

Mở `http://localhost:8000/admin/` và đăng nhập bằng tài khoản có quyền quản trị. Gateway ưu tiên `frontend/admin` nếu có bản đã đóng gói, sau đó tìm bản build trong `admin_dashboard/out`. Giao diện gọi các API của Lexi trên cùng tên miền và cổng với gateway.

Mã nguồn dùng mẫu Next.js Admin Dashboard Starter của Kiranism theo giấy phép [MIT](LICENSE).
