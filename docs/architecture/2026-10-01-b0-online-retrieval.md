# Luồng retrieval online B0

Phạm vi phân công ngày 01/10/2026: Query compiler và luồng câu hỏi → exact-reference,
BM25, dense → weighted RRF → reranker cố định → context trong token budget.
Thiết kế theo proposal Mục 2.5–2.7 và 4.2; dừng ở context, chưa sinh câu trả lời.

## Hợp đồng

- `compile_query` dùng rule, regex và alias từ metadata đã kiểm tra. QueryPlan giữ
  từng yêu cầu pháp lý rõ ràng thành issue theo thứ tự câu hỏi, với span, vai trò
  căn cứ, tham chiếu được giới hạn theo issue, facts liên quan và mốc thời gian riêng.
  Ngày, số hiệu và tình tiết trích từ câu hỏi có character span nguyên bản; dữ kiện
  caller truyền riêng ghi nguồn request. Ngày sự kiện chỉ làm mốc áp dụng khi câu hỏi
  nêu rõ việc áp dụng pháp luật tại thời điểm sự kiện đó và có đúng một fact ngày phù hợp.
  Phân rã hoặc thời gian chưa xác định được giữ trong `unresolved_fields`; B0 tiếp tục
  dùng nguyên câu hỏi, không dùng issues để lọc hiệu lực, chọn nhánh chuyển tiếp hay
  bổ sung căn cứ pháp luật. Hợp đồng rule-first còn giới hạn ở các cue đã khai báo.
- `B0Pipeline` chỉ nhận corpus cửa sổ cấp Điều của `expand`, kiểm tra hash, row mapping,
  snapshot và loại unit. Ba kênh dùng cùng corpus; từng kênh collapse trước top-100,
  fusion dùng RRF `3:2:1`, hằng số 60 và tối đa 100 Điều-version.
- Reranker là `BAAI/bge-reranker-v2-m3`, revision
  `953dc6f6f85a1b2dbfca4c34a2796e7dde08d41e`, không fine-tune.
  Chấm mọi cửa sổ của các Điều trong fusion, lấy điểm lớn nhất cho Điều. Chuỗi vượt
  pair limit được chia phủ hết nội dung rồi max-pool; không cắt bỏ đuôi query.
- Đầu vào reranker chỉ chứa câu hỏi nguyên bản, số hiệu/tên văn bản, nhãn Điều và
  nội dung cửa sổ. Metadata thời gian, graph, nhãn đủ điều kiện và IDs phiên bản
  nằm trong audit, không được thêm vào passage hoặc context của generator.
- Context B0 chọn cửa sổ có điểm cao nhất của mỗi Điều theo thứ hạng phẳng.
  Cửa sổ không vừa budget được bỏ qua với reason, tiếp tục xét cửa sổ của Điều sau;
  không cắt nội dung. Evidence IDs trong context là IDs tuần tự không mang thông tin phiên bản.
  Token count tính trên toàn chuỗi đã render, gồm IDs và dấu phân cách.

## Tham số và giới hạn

`context_token_budget` phải truyền rõ. Tokenizer mặc định là tokenizer của
`Qwen/Qwen3-8B-AWQ`, revision `4da05a8edb55c6046cce958586c33b61da07bb79`.
Budget này chỉ dành cho chuỗi evidence context; caller của generator phải dành riêng
phần system prompt, câu hỏi và output. Kết quả retrieval không chứng nhận sufficiency.

Pair limit khởi tạo 1024 token và batch size 4 là tham số chạy kỹ thuật, được ghi vào
kết quả cùng model revision và input hashes. Đây chưa phải cấu hình benchmark đã khóa;
khi so sánh B0/C1/P1 phải dùng cùng reranker và các budget đã khóa theo dev protocol.
Query compiler rule-only ghi rõ phần chưa resolve; chưa dùng structured-output fallback
hoặc tự suy luận các vấn đề pháp lý. Không nâng kết quả thành câu trả lời đã xác minh.

## Kiểm chứng

Integration tests dùng corpus/index nhỏ có manifest thật, chỉ thay model inference và
tokenizer trong test. Kiểm tra exact-reference scope, ngày sự kiện, span, ba kênh và fusion,
tail coverage, max pooling, token budget cả chuỗi, metadata isolation và tampered lineage.
Smoke inference thật nếu runtime/model sẵn sàng được báo riêng với test mô phỏng.
Corpus active và packet review được giữ nguyên; không rebuild hoặc nới gate offline.

## Tương thích bundle đã promotion

Smoke active cho thấy manifest còn đường dẫn staging đã dọn. Resolver dùng chung cho
pipeline và dense B0 chỉ chuyển sang đường dẫn corpus active cố định khi đường dẫn
khai báo không tồn tại; phải khớp SHA units, SHA run, snapshot và run ID đã ghi.
Đường dẫn khai báo còn tồn tại nhưng sai hash phải dừng, không chuyển sang bản khác.
Runtime ghi cả đường dẫn khai báo và đường dẫn vật lý; manifest không bị sửa.

Một số header nguồn có số hiệu chứa khoảng trắng hoặc không có số hiệu. Metadata
parser hiện có không bảo đảm dựng lại nguyên dạng header từ `number` và `title`.
Pipeline giữ header gốc đã khóa hash, đối chiếu kết quả `_parse_header` với metadata,
và chỉ chấp nhận header hai dòng document/Điều. Không thêm số hiệu cho văn bản thiếu số.
Các trường hợp metadata mất chi tiết số hiệu vẫn là giới hạn của exact lookup hiện tại;
sửa parser và rebuild index là công việc riêng, không được suy rằng smoke đã giải quyết.
