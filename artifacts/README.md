# Artifact TLCN

| Cần lưu | Vị trí |
| --- | --- |
| Index BM25, dense và đồ thị | `artifacts/indexes/expand/<phiên bản>/` |
| Checkpoint | `artifacts/models/expand/<lượt train>/` |
| Gói đầu vào, kernel đã dựng, log, ranking, điểm và receipt | `artifacts/runs/expand/<lượt>/` |
| Bảng tổng hợp và hình dựng từ kết quả | `artifacts/reports/expand/<lượt>/` |

Mã dùng lại nằm trong [`src/`](../src/) và [`scripts/`](../scripts/). Các script cạnh đầu ra của lượt đã đóng băng dùng để đối chiếu đúng phiên bản đã chạy. Chọn corpus và input theo manifest hoặc receipt của lượt.

Đường dẫn kết quả chính và gói cần cho việc chấm lại nằm trong [tài liệu báo cáo](../result/README.md). Log smoke test train cũ, quy trình v49/v51 cũ và notebook Lexi đời trước được giữ nguyên đường dẫn trong [gói lưu ngày 19/12](https://drive.google.com/file/d/19oGNyBR2bNdKdBxAWSVOJILflVKTjPLb/view).


## Kho Drive sau khi dọn bản cục bộ

[Thư mục lưu artifact cũ](https://drive.google.com/drive/folders/1u0Ns4LGreYF7kUdsAwPhjMAlKNv8Iinf) chứa [gói tar](https://drive.google.com/file/d/1LZ-HWHJNh_IdfxCCAjEvejreW8Ct34E_/view) và [manifest đường dẫn/SHA-256](https://drive.google.com/file/d/19mtbDd-uRt51o9BmkWNGWL8ke02AKINC/view). Gói giữ nguyên đường dẫn từ gốc repository. Nó chứa các lượt train/eval cũ, gói phát hành Lexi trước đây, staging, và manifest hoặc receipt của model/index v49/v51. Dùng danh sách thành viên để chọn đường dẫn cần khôi phục khi đọc tài liệu lịch sử.

Local giữ kết quả r9 phục vụ báo cáo, bằng chứng QA và corpus, tài sản backend Lexi, catalog SQLite và cơ sở dữ liệu runtime. Checkpoint và dense index GPU nằm trong [gói GPU phát hành](https://drive.google.com/file/d/1Vj9QhR0kG09E83uRxnrEIzFM8-DeFYyG/view). [Bảng ánh xạ phục hồi từng bản sao](runs/expand/web_demo_2026-12-14/drive_release/restore-artifact-copies.json) chỉ ra chính xác file hoặc thành viên tar cần lấy.
