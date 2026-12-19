# Artifact TLCN

| Cần lưu | Vị trí |
| --- | --- |
| Index BM25, dense và đồ thị | `artifacts/indexes/expand/<phiên bản>/` |
| Checkpoint | `artifacts/models/expand/<lượt train>/` |
| Gói đầu vào, kernel đã dựng, log, ranking, điểm và receipt | `artifacts/runs/expand/<lượt>/` |
| Bảng tổng hợp và hình dựng từ kết quả | `artifacts/reports/expand/<lượt>/` |

Mã dùng lại nằm trong [`src/`](../src/) và [`scripts/`](../scripts/). Các script cạnh đầu ra của lượt đã đóng băng dùng để đối chiếu đúng phiên bản đã chạy. Chọn corpus và input theo manifest hoặc receipt của lượt.

Đường dẫn kết quả chính và gói cần cho việc chấm lại nằm trong [tài liệu báo cáo](../docs/final/README.md). Log smoke test train cũ, quy trình v49/v51 cũ và notebook Lexi đời trước được giữ nguyên đường dẫn trong [gói lưu ngày 19/12](https://drive.google.com/file/d/19oGNyBR2bNdKdBxAWSVOJILflVKTjPLb/view).
