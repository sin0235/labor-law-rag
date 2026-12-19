# Chính sách QC có giới hạn — expand

Hiệu lực vận hành từ 01/10/2026 theo chỉ đạo của Trần Phúc Toàn. Quyết định
và lý do nằm ở `docs/architecture/2026-10-01-bounded-qc-review.md` trong
[gói tài liệu lịch sử](https://drive.google.com/file/d/1qhUIZbrGUuf935dwIRnqjt-5UvMcwhay/view).
Chính sách này thay yêu cầu **tự động review 100% stratum sau mỗi lỗi** trong
protocol packet `expand/2026-09-04`. Packet đã khóa vẫn được giữ nguyên để
truy vết; ledger phải ghi rõ phiên bản chính sách đang áp dụng.

## Mục đích và phạm vi

QC kiểm tra chất lượng của khâu tạo dữ liệu và quyết định rule. Một finding
phải dẫn đến xử lý nguyên nhân, phạm vi ảnh hưởng và consumer chịu tác động.
Số record được review không phải điều kiện duy nhất để đóng finding.

Một check `FAIL/INSUFFICIENT`, một nhãn `REJECTED/NEEDS_SOURCE/CONFLICT`, hoặc
một timestamp thiếu chưa tự chứng minh lỗi upstream. Phải có bằng chứng nguồn
hoặc phép tái hiện tại producer. Sai hệ tọa độ trong report là lỗi review;
mâu thuẫn nội dung nguồn, sai identity/binding, sai chủ thể hành động và mất
provenance tại producer được ghi thành finding riêng theo bằng chứng.

## Xử lý theo nguyên nhân

Trước khi thêm assignment, áp dụng phân luồng và tiêu chí loại trừ tại
[Mục 3.4 của đề cương tại thời điểm chốt quy trình](https://github.com/sin0235/labor-law-rag/blob/9fb8cf97bd4aad77672af85336ff57a0dbc612e2/docs/proposal/Research_Proposal.md#34-tầng-dữ-liệu-và-normative-closure).
Kho thu thập/master không phải danh mục bắt buộc review. Dữ liệu ngoài phạm vi
có căn cứ, candidate bị bác, trùng đã chứng minh và gap chưa có phụ thuộc cần
thiết được đưa khỏi tập sử dụng hoặc giữ deferred bằng lineage/ledger; không
giao lại source review chỉ để làm sạch kho. Giữ raw và nhãn chưa biết; không
tự biến thiếu relevance thành quyết định pháp lý `OUT_OF_SCOPE`. Việc loại
căn cứ cần cho benchmark đã khóa phải hiện thành coverage failure trên cùng
mẫu số. Danh mục sử dụng và phụ thuộc phải được chốt trước sealed test.

1. **Khóa cohort hiện tại.** Lưu các finding, receipt, checksum và revision
   nguồn đã có. Record có verdict hợp lệ trên cùng input/evidence được tái
   sử dụng. Chỉ xem lại phần thay đổi hoặc mâu thuẫn chưa giải quyết.
2. **Gom finding cùng cơ chế lỗi.** Dùng producer, predicate tái hiện và
   consumer bị ảnh hưởng để xác định cùng nguyên nhân. Cùng nhãn hoặc cùng
   stratum lấy mẫu chưa đủ để gộp. Nhóm mới chỉ là giả thuyết cho tới khi có
   phép tái hiện; không tự relabel các member theo tên nhóm.
3. **Khoanh tập ảnh hưởng bằng kiểm tra tất định.** Có thể quét toàn bộ
   population để tìm thiếu SHA/span, offset bằng 0 bị mất, endpoint sai hoặc
   hàng do cùng nhánh producer tạo. Đây là kiểm tra dữ liệu/code, không phải
   kết luận pháp lý thủ công cho mọi hàng khớp predicate.
4. **Sửa tại owner của nguyên nhân.** Sau sửa, rebuild đúng output phụ thuộc
   trong một revision riêng, giữ nguồn gốc và bản trước. Không ghi đè raw
   artifact hay worksheet đã khóa. Lỗi chỉ tại một nguồn/target được xử lý
   tại nguồn/target đó; không tự mở rộng mọi stratum có chung tên rule.
5. **Giữ chặn đúng phạm vi còn nghi vấn.** Nếu chưa khoanh được tập ảnh hưởng,
   phạm vi nghi vấn là toàn stratum/producer tương ứng cho consumer phụ thuộc.
   Nó chỉ được dùng lại sau khi có bằng chứng đóng finding. Ghi ledger không
   tự thay thế việc thực thi gate ở consumer.

## Trần công việc và điểm dừng

Đợt hiện tại bắt đầu từ cohort finding đã có khi chính sách được áp dụng:

- Mỗi nguyên nhân có tối đa **một lượt chẩn đoán bổ sung**, không quá 20 record,
  và **một lượt kiểm tra sau sửa**, không quá 20 record.
- Tổng số record thủ công mới của toàn đợt không quá **100**, kể cả các lượt
  trên. Mỗi assignment vẫn chứa đúng một record; concurrency không làm tăng
  ngân sách này. Các review đã hoàn tất được giữ lại và không tính thành việc
  phải giao lại.
- Chỉ giao record cần phân định nguyên nhân hoặc kiểm chứng bản sửa. Quét
  tất định không sử dụng ngân sách record thủ công. Mẫu sau sửa được khóa bằng
  hash trước khi giao, có ca lỗi gốc và đại diện các nhánh bị ảnh hưởng; không
  lựa chọn theo kết quả mong muốn.
- Finding mới cùng nguyên nhân được thêm vào ticket hiện có. Finding mới khác
  nguyên nhân được ghi và chặn phạm vi ảnh hưởng; nó **không tự sinh wave
  review mới** trong đợt này. Muốn vượt trần hoặc mở đợt khác phải là một phân
  công mới có mục tiêu và ngân sách rõ ràng.
- Sau lượt kiểm tra sau sửa, kết thúc bằng `RESOLVED` hoặc
  `DEFERRED_BLOCKED`. Nếu kiểm tra còn lỗi, giữ chặn và ghi điều kiện đóng;
  không lặp lấy mẫu cho tới khi tình cờ hết lỗi.

Các con số trên là ngân sách vận hành của TLCN, không phải ngưỡng chấp nhận
lỗi hay chứng minh thống kê về toàn population. Muốn ước lượng tỷ lệ lỗi phải
có thiết kế lấy mẫu, mẫu số, khoảng tin cậy và báo cáo riêng.

## Điều kiện hoàn tất

**Đợt audit thủ công** kết thúc khi cohort đã khóa có receipt hợp lệ hoặc
trạng thái unresolved rõ ràng, từng finding có owner, phạm vi ảnh hưởng hoặc
phạm vi nghi vấn, hướng xử lý và điều kiện đóng. Có thể hoàn tất audit trong
khi remediation vẫn mở; không gọi các hàng chưa review là đã review.

**Một finding** chỉ được đóng `RESOLVED` khi bản sửa/loại trừ có căn cứ đã được
thực thi ở output và consumer phụ thuộc, lineage đã khớp, và kiểm tra xác nhận
đạt. `DEFERRED_BLOCKED` là điểm dừng công việc của đợt, không phải bằng chứng
finding đã được giải quyết.

**Gate normative/benchmark** vẫn yêu cầu căn cứ pháp lý, eligibility, hai
reviewer độc lập và reconciliation theo phạm vi sử dụng. Không nâng
`UNKNOWN/CONFLICT`, không nới gate để đạt trần thời gian. Ba domain và thiết
kế B0/C1/P1 được giữ nguyên; coverage gap phải báo rõ cùng tác động đến các
câu hỏi/quy phạm phụ thuộc.

## Timestamp và khôi phục tiến độ

Thiếu timestamp không hủy nội dung review đã có. Khôi phục thời điểm từ event
thực tế có hash liên kết; nếu không có event, để timestamp thiếu và ghi trạng
thái metadata unresolved. Không bịa thời điểm và không tự giao lại source
review chỉ để tạo một timestamp mới. Worksheet chỉ nhận timestamp hợp lệ khi
đủ điều kiện provenance của worksheet.

Sau compact đọc chính sách này, `PLAN.md`, `state.json` và các receipt đã khóa.
Lấy trạng thái task từ ledger/agent live; không giao lại record có receipt
hợp lệ, không dùng trạng thái wave lịch sử làm số agent đang chạy.
