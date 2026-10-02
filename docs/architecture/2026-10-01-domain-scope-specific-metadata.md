# Phân loại chủ đề ngoài phạm vi từ metadata chính thức

Ngày: 01/10/2026. Phạm vi: `expand/2026-09-04`, ba cụm HĐLĐ, BHTN gắn với chấm dứt HĐLĐ và BHXH gắn với vòng đời HĐLĐ.

## Lỗi và cách sửa

Trong 112.659 provision của `domain_scope/remediation_2026-09-26_v3`, có 8.276 `UNKNOWN`. Nhánh nhận diện chủ đề ngoài phạm vi đã biết các nhóm y tế, đầu tư quỹ, tài chính, giao dịch điện tử và quản lý nghiệp vụ, nhưng từ khóa BHXH/BHTN chung trong tiêu đề lại phủ quyết nhánh loại. Vì vậy, nhiều provision thuần quản lý quỹ hoặc y tế bị giữ `UNKNOWN` dù metadata đủ để phân loại chủ đề.

`domain_scope.py` bổ sung lượt cuối cho chủ đề cụ thể đã có trong classifier, sau khi xét nội dung và kế thừa ngữ cảnh ancestor. Chỉ xét provision còn `UNKNOWN`, có nội dung, không có trạng thái version `UNKNOWN/CONFLICT`. Không loại khi classifier tìm được tín hiệu trong scope hoặc tiêu đề có tín hiệu lao động mạnh. Nhánh fallback cũ và các provision đã vào scope giữ nguyên. Đây là quyết định phạm vi truy hồi, không xác minh hiệu lực, Action hay benchmark gold.

## Kết quả replay

Dùng đúng input đóng băng của stage cũ và ghi sibling mới:
`data/interim/expand/domain_scope/2026-09-04/official_metadata_scope_2026-10-01`.

| Quyết định | Trước | Sau |
| --- | ---: | ---: |
| `OUT_OF_SCOPE` | 77.218 | 80.569 |
| `UNKNOWN` | 8.276 | 4.925 |
| Ba cụm trong scope | 27.165 | 27.165 |

Đối chiếu đủ 112.659 ID: chỉ 3.351 dòng đổi `UNKNOWN → OUT_OF_SCOPE`; chỉ ba trường `domain_decision`, `domain_cluster`, `domain_decision_basis` đổi. `labor_domain_eligible=False` giữ nguyên. Tập provision eligible có chênh lệch 0; sáu output domain còn lại khớp SHA byte-for-byte. Hai `run.json` đều khớp checksum output. SHA quyết định cũ: `e9301d51b8dce5cbd2344142d374256c5555b941c7e6284f2621c6da30b8c18f`; mới: `202dee08eaa79785048c586783c52c3015a4fb4c54f57cc3c56ea9b2cec7ccab`.

Trong nhóm cũ, 243 provision không có version/nội dung; 8.033 có version và đều mang trạng thái `CANDIDATE_TRANSITION_UNRESOLVED`. Vì vậy, không giải thích số lượng này bằng xung đột hiệu lực hay yêu cầu review thủ công toàn bộ. Phần chưa phân loại được vẫn có nhãn `UNKNOWN` để truy vết và bị loại khỏi tập eligible.

## Consumer và giới hạn

Không version thuộc nhóm 8.276 `UNKNOWN` cũ có mặt trong 26.587 provision units của C1 hiện hành. B0 có hai Article-root `UNKNOWN` thuộc Điều 31 của Nghị định 05/2015/NĐ-CP và VBHN 4753/VBHN-BLĐTBXH; mỗi Điều chứa Khoản 1 đã trong scope. B0 lấy toàn Điều theo thiết kế, nên không áp bộ lọc provision của C1 vào các windows này.

Stage mới chưa thay input lineage của C1/B0, không ghi đè stage cũ hoặc resample packet review. C1 hiện hành dùng reconstruction mới và scope snapshot cũ; replay này dùng reconstruction cũ đúng theo lineage của scope. Khi nối stage mới vào một lần build consumer, phải ghi checksum input mới và kiểm tra tương thích IDs; không sửa tay hash của consumer đã đóng băng. Riêng input logical SHA của B0 cũ không tìm thấy file nguồn trong các artifact `expand` hiện có, nên kiểm tra B0 ở đây chỉ xác nhận cấu trúc output, chưa tái kiểm đầy đủ input lineage.

Kiểm chứng: 915 test toàn repository pass; `ruff check .` pass; Ruff format hai file code/test thay đổi pass. Regression kiểm tra chủ đề quản lý quỹ bị loại, nội dung đóng BHXH của người sử dụng lao động và child có ancestor trong scope được giữ, còn nội dung rỗng, tín hiệu chưa rõ và xung đột không bị ép nhãn.
