# Architecture Decision Records

Mỗi ADR ghi lại một quyết định thiết kế có ảnh hưởng tới hợp đồng dữ liệu giữa các
stage của pipeline, kèm bằng chứng định lượng từ run cụ thể và bước xác minh để đo
lại sau khi triển khai.

| ADR | Tiêu đề | Trạng thái |
| --- | --- | --- |
| [0001](0001-composed-versions-for-container-provisions.md) | Phiên bản tổng hợp cho node quy phạm dạng container | ĐỀ XUẤT |
| [0002](0002-open-as-of-snapshot-end-bound.md) | Tách `OPEN_AS_OF_SNAPSHOT` khỏi `UNKNOWN` cho biên kết thúc | ĐỀ XUẤT |

## Quy ước

- Đánh số tuần tự, bốn chữ số.
- Trạng thái: `ĐỀ XUẤT` → `ĐÃ CHẤP NHẬN` → `ĐÃ THAY THẾ` / `TỪ CHỐI`.
- Mọi con số phải trích từ `run.json` của một run có version cụ thể, không ước lượng.
- Mọi ADR đề xuất thay đổi hợp đồng dữ liệu phải nêu rõ những stage hạ nguồn nào bị
  vô hiệu checksum và phải chạy lại.
