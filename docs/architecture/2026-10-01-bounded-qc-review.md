# ADR: QC theo nguyên nhân và ngân sách hữu hạn

- Ngày quyết định: 01/10/2026.
- Phạm vi: vận hành QC `expand`, đợt double review A hiện tại và điều kiện nghiệm thu corpus TLCN.
- Căn cứ quyết định: Trần Phúc Toàn yêu cầu thay cơ chế mở rộng liên tiếp và
  tiếp tục hoàn tất công việc với điểm dừng rõ ràng.
- Chính sách áp dụng: [QC_BOUNDED_REVIEW_POLICY.md](../QC_BOUNDED_REVIEW_POLICY.md).

## Bối cảnh

Protocol packet hiện tại yêu cầu review 100% stratum khi mẫu QC xác nhận lỗi
upstream. Stratum là nhóm lấy mẫu theo trạng thái/rule, có thể chứa nhiều
nguyên nhân khác nhau. Dùng nó làm phạm vi bắt buộc cho mọi lỗi làm phát sinh
công việc không gắn với consumer hoặc nguyên nhân cần sửa.

Ledger hiện tại ghi re-audit A 916/916 đã hoàn tất. Expansion
`ADJUDICATION::660aab442141a207` đã có 225/225 member review; trong 28 cờ của
220 report mới, 24 cờ được sửa sau khi kiểm đúng tọa độ `direct_content`, bốn
finding mới vẫn mở, cùng finding identity của seed order 624. Ba mươi QC seed
receipt tiếp theo đã hoàn tất. Cơ chế cũ dự kiến phát sinh thêm sáu population,
tổng 681 member, chưa được giao agent.

## Quyết định

Thay automatic full-stratum review bằng cohort finding cố định, phân tích
nguyên nhân, quét tất định để khoanh ảnh hưởng, sửa tại producer và một lượt
kiểm tra xác nhận có giới hạn. Một nguyên nhân có tối đa 20 record chẩn đoán
và 20 record kiểm tra sau sửa; toàn đợt tối đa 100 record thủ công mới.

Kết thúc audit và đóng finding là hai mốc khác nhau. Finding chưa sửa được
chuyển `DEFERRED_BLOCKED`, với phạm vi nghi vấn và điều kiện đóng. Lỗi mới
không tự tạo chuỗi wave tiếp theo. Giữ nguyên mọi review/receipt đã có; chỉ
record thay đổi căn cứ hoặc có mâu thuẫn cần phân định mới cần xem lại.

## Hệ quả và giới hạn

Sáu population 681 member vẫn được lưu làm mẫu số kiểm kê và nguồn triage;
không tính chúng là 681 record đã review hay 681 assignment bắt buộc.
Các trạng thái lịch sử được bảo toàn, còn dispatch và thống kê dùng chính
sách mới. Packet CSV và protocol đã khóa không được viết lại để che lịch sử.

Chính sách này không bảo đảm tỷ lệ lỗi toàn population và không mở gate
normative. Khi phạm vi lỗi chưa rõ, consumer liên quan phải giữ chặn phạm vi
nghi vấn. Điều kiện căn cứ, checksum/lineage, double review, reconciliation,
ba domain, benchmark và B0/C1/P1 không được miễn trừ. Sửa upstream là công việc
tiếp theo theo owner và phạm vi được phân công; ADR không tự sửa artifact.

## Điều chỉnh corpus theo chỉ đạo tiếp theo ngày 01/10/2026

Trần Phúc Toàn yêu cầu sửa proposal khi điều kiện không hợp lý, cho phép loại
dữ liệu không cần dùng và phản đối biến toàn kho thành nghĩa vụ review full.
Yêu cầu cũ ở Mục 3.4 và 4.10 về full closure toàn bộ danh mục quy phạm ba domain
được thay bằng danh mục sử dụng hữu hạn, gồm quy phạm, nhóm vấn đề, thời gian
và phụ thuộc cần thiết. Ba domain, câu hỏi nghiên cứu, B0/C1/P1, benchmark/split,
metric chính, 12 ablation và sáu perturbation giữ nguyên. Kết luận chỉ có giá
trị trong coverage được công bố; mở rộng ngoài danh mục TLCN chuyển sang KLTN.

Kiểm kê live của master hiện tại có 21.098 hàng, trong đó 751 hàng
`requires_user_decision=true`, 20.347 hàng false và 20.016 hàng
`DEFERRED_COVERAGE_GAP`. Packet gồm 751 critical, 8 QC và 157 base-rule sample,
tổng 916 hàng. Vì vậy số hàng master không phải khối lượng manual review.
Số liệu này mô tả revision hiện tại, không chứng nhận relevance của từng hàng
critical; code gán critical theo loại/trạng thái vẫn cần đối chiếu phụ thuộc.

Dữ liệu trùng đã chứng minh, ngoài phạm vi có căn cứ, candidate bị bác và gap
không có phụ thuộc được đưa ra khỏi tập sử dụng bằng output/ledger dẫn xuất;
giữ raw, ID/checksum và lịch sử review. Chưa biết relevance thì giữ deferred,
không tự gán `OUT_OF_SCOPE` hay bác nội dung pháp lý. Lỗi kỹ thuật chung được
sửa tại producer, không giao hai người đọc lại nguồn cho mọi hàng bị lỗi.
Gold pháp lý và packet được chọn vẫn có review độc lập/reconciliation.

Gate được đánh giá theo input và consumer phụ thuộc. `NOT_READY` toàn snapshot
không chứng minh mọi consumer đều bị chặn; phần unresolved không được dùng
để kết luận phụ thuộc. Loại dữ liệu làm thiếu căn cứ của benchmark đã khóa phải
được tính thành coverage failure/abstention trên cùng mẫu số, không loại câu
khó hay chọn corpus theo kết quả test. Chính sách chọn corpus chung cho
B0/C1/P1 không được làm B0 có temporal eligibility hoặc graph.

Theo chỉ đạo tiếp theo, code reconciliation/gate đã bỏ trạng thái tự động
`EXPANSION_REQUIRED`: check bất thường hoặc nhãn khác được giữ là diagnostic,
không sinh assignment 100% stratum. Nhãn base-rule chưa `VERIFIED` đơn thuần
không tự chứng minh upstream sai. Gate vẫn cần hai reviewer và phân xử ca bất
đồng; hoàn tất packet không cấp chứng nhận normative. Các field expansion cũ
được giữ với tập rỗng để consumer đọc được; run cũ có expansion vẫn giữ nguyên
và không tự được cấp trạng thái hoàn tất.

Gate cho record đã có quyết định loại/deferred không còn đòi locator/span đạt
điều kiện promotion. Hash artifact, URL, checksum/lineage và enum check vẫn
được đối chiếu. Khi áp dụng quyết định loại, gate bác nếu bất kỳ row matched
nào vẫn có eligibility normative=true. Như vậy loại trừ phải thực thi ở owner;
sửa gate không tự loại dữ liệu active và không nâng nhãn chưa biết.

Chưa chốt danh mục ID sử dụng mới và chưa xóa/loại hàng ở artifact active.
Đợt review A và các receipt QC đã nhận kết thúc; không giao thêm population
681 record hoặc mở lại verdict cũ. Finding chưa sửa giữ trong remediation
ledger, không phải hàng đợi review vô hạn. Những thay đổi dữ liệu/lineage tiếp
theo phải nằm trong một revision riêng; chỉ đạo hiện tại giữ dữ liệu nguyên trạng.
