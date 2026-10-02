# Hợp đồng QueryPlan theo issue

`compile_query` phân rã câu hỏi bằng quy tắc xác định, không gọi LLM. Issue được đánh
số ổn định theo thứ tự xuất hiện và giữ `source_span` chính xác trong câu hỏi. Tham
chiếu văn bản, quy định và `case_fact_ids` được gắn theo phạm vi issue; tham chiếu và
facts ở phần ngữ cảnh đứng trước yêu cầu đầu được chia sẻ. Facts trong phần ngữ cảnh
nằm giữa hai issue chỉ gắn với issue theo sau. Fact thuộc một issue không được tự động
chuyển sang issue khác.

Tách tại dấu câu kết thúc câu hỏi/phân đoạn hoặc khi hai vế có cue yêu cầu pháp lý độc
lập, gồm cặp điều kiện–thủ tục. Không tách phép liệt kê Điều, ngày tháng hay chủ thể.
Một câu hỏi hỗn hợp giữ một issue với nhiều `required_evidence_roles`; nếu cue cho thấy
có thể có nhiều yêu cầu nhưng chưa đủ căn cứ chia, giữ một issue và ghi
`ISSUE_DECOMPOSITION_UNRESOLVED`. Câu chỉ kể tình tiết không tự sinh issue.

`evidence_role` chỉ lấy từ cue trực tiếp: `DEFINITION_SCOPE`, `CONDITION_EXCEPTION`,
`TRANSITION`, `DETAIL_GUIDANCE`, `PROCEDURE_BENEFIT`; mọi issue đều yêu cầu
`DIRECT_RULE`. Không suy vai trò chỉ từ domain hoặc việc nhắc văn bản pháp luật.
`legal_concepts` hiện để trống nếu chưa có cue vững.

Mốc thời gian trong từng issue có cấu trúc ở `legal_as_of` hoặc `legal_interval`,
`time_basis_source`, `time_basis_source_spans` và `time_basis_fact_ids`; chuỗi
`time_basis` được giữ để tương thích. Thời gian caller là mặc định cho issue chưa có
mốc riêng và vẫn kiểm tra xung đột với thời gian tường minh trong câu hỏi. Mốc ở phần
ngữ cảnh đầu câu được chia sẻ; mốc ngữ cảnh nằm giữa hai yêu cầu chỉ gắn với yêu cầu
theo sau và có thể thay mốc mặc định đầu câu. Mốc nằm trong một issue không lan sang
yêu cầu sau. Mốc local không rõ, sai ngày hoặc xung đột giữ issue đó ở `UNRESOLVED`,
không bị ngày hợp lệ khác che khuất. Thời gian khác nhau giữa các issue không tạo xung
đột toàn câu; khi đó
`legal_as_of`/`legal_interval` cấp QueryPlan để trống.

Ngày ký, chấm dứt hoặc nộp hồ sơ chỉ là `case_fact`. Chỉ cue rõ như “áp dụng pháp luật
tại thời điểm ký hợp đồng” mới chọn fact ngày theo loại sự kiện; thiếu hoặc có nhiều
facts phù hợp thì issue unresolved. Ngày ở mệnh đề điều kiện hoặc sự kiện bị phủ định
không xác nhận fact đã xảy ra. Cụm “tại ngày” trong yêu cầu pháp lý thủ tục/điều kiện
được giữ làm mốc áp dụng khi không có chủ thể thực hiện sự kiện; ngày khác không tự
thành mốc pháp lý. Không suy nhánh chuyển tiếp, luật áp dụng hay ngày hiện tại. Cách
phân rã và cue sự kiện là rule-first, giới hạn ở các mẫu đã triển khai; phần không hỗ
trợ cần được giữ unresolved và mở rộng bằng bằng chứng riêng.

B0 vẫn nhận nguyên `question` và dùng các tham chiếu toàn cục đã trích như trước. Nó
không dùng issues để lọc thời gian hoặc thay đổi tập căn cứ.
