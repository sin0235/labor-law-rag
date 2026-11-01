[Mục lục proposal](Research_Proposal.md)

# 1. MÔ TẢ BÀI TOÁN



## 1.1. Phát biểu bài toán

Retrieval-Augmented Generation (RAG) kết hợp mô hình ngôn ngữ sinh với một kho tri thức ngoài mô hình: hệ thống truy xuất bằng chứng liên quan rồi sử dụng bằng chứng đó để tạo câu trả lời [1]. Cách tiếp cận này phù hợp với hỏi đáp pháp luật vì câu trả lời cần dựa trên văn bản có thể kiểm tra được. Tuy nhiên, văn bản pháp luật không phải tập hợp các đoạn độc lập. Một quy phạm được đặt trong cây Phần–Chương–Mục–Điều–Khoản–Điểm, có thể dẫn chiếu sang quy phạm khác và có thể thay đổi hiệu lực qua nhiều lần sửa đổi, thay thế hoặc bãi bỏ.

Bài toán của đề tài là nghiên cứu hệ thống hỏi đáp trên một snapshot pháp luật lao động Việt Nam đã chốt phạm vi nguồn và thời điểm. Hệ thống hướng tới truy xuất đúng đơn vị quy phạm, tập hợp đủ căn cứ cho từng vấn đề, chọn phiên bản phù hợp với thời gian và tình tiết, rồi tạo câu trả lời có thể kiểm chứng. Phạm vi kết luận bị giới hạn bởi phần dữ liệu đã xác minh; thiếu căn cứ không được diễn giải thành việc quy định hoặc quyền lợi không tồn tại.

Biểu diễn cấu trúc, phiên bản và sự kiện thay đổi quy phạm có cơ sở từ SAT-Graph RAG [2]; temporal filtering trước xếp hạng được khảo sát trong LegalSearch-R1 [3]. Tuy nhiên, kiến trúc khái niệm hoặc kết quả trên hệ thống pháp luật khác chưa chứng minh hiệu quả trên corpus của đề tài. Đồ thị chỉ hỗ trợ kết nối căn cứ; nguồn chính thức và vị trí chứng minh trong nguồn (`source_span`) mới là cơ sở xác minh nội dung và quan hệ.

Đề tài phân biệt **thiết kế áp dụng pháp luật theo thời gian** với **thực nghiệm đọc nội dung một snapshot cố định**. Thiết kế C1/P1 hướng tới tập hợp căn cứ đã xác minh và xử lý trường hợp chưa đủ thông tin. Thực nghiệm chính chạy `NORMATIVE_QA` trên bộ câu hỏi sinh từ corpus của đề tài và chấm ở tầng truy xuất và bằng chứng: Điều gold, đúng hoặc sai phiên bản theo hiệu lực cấp văn bản, độ phủ tập bằng chứng. Thực nghiệm chưa đo tính đúng của applicability theo tình tiết, chuyển tiếp hoặc độ đầy đủ pháp lý của câu trả lời. Chất lượng câu trả lời sinh được đánh giá ở KLTN. Không mặc định việc kết hợp các cơ chế sẽ cải thiện chất lượng.

Dữ liệu train và evaluation chính được sinh từ corpus của đề tài: câu hỏi–đáp thật từ nguồn chính thức được nối về provision của corpus, và câu hỏi tổng hợp chỉ dùng cho train (mục 2.4.3). Bộ dữ liệu này là đóng góp chính, và được kiểm giá trị trên nhiều mô hình truy xuất thuộc các thế hệ khác nhau (mục 2.4.1, 2.4.5). ALQAC 2022 cung cấp corpus và nhãn retrieval/QA theo nội dung văn bản [16]; đề tài dùng nó làm benchmark ngoài để kiểm tra hợp lý, không phải nguồn train chính. ViLegalExperts [5] không được dùng: file QA tải được nhưng context của nhóm câu lao động đã kiểm bị thiếu. Phương án không tạo gold hoặc review output thủ công; panel đánh giá và metric chính được mô tả ở đầu chương 2.

## 1.2. Đầu vào và đầu ra của bài toán

Bài toán được xác định trên một kho văn bản pháp luật đã chốt phạm vi nguồn và thời điểm thu thập. Với câu hỏi của người dùng, thông tin thời gian và các tình tiết liên quan, hệ thống cần xác định vấn đề pháp lý, truy xuất căn cứ phù hợp, tập hợp bằng chứng và tạo câu trả lời có thể kiểm chứng.

Đối với tác vụ áp dụng pháp luật (`task_mode=NORMATIVE_QA`), biểu diễn bài toán là:

$$
F_{\theta}(q,t,I_q,c,D,G) \rightarrow (A,E,P,S)
$$

$F_{\theta}$ là quy trình xử lý của hệ thống với tham số mô hình $\theta$ và cấu hình đã khóa. Ký hiệu $\rightarrow$ biểu diễn ánh xạ từ input sang bộ output; không yêu cầu người dùng cung cấp mọi thành phần ở mỗi lượt hỏi.

| Ký hiệu | Nội dung và miền giá trị |
|---|---|
| $\theta$ | Tham số các mô hình sử dụng trong hệ thống; B0/C1 dùng dense chưa fine-tune, P1 thay tham số dense đã huấn luyện; các mốc C1-BM25 và C1-PhoBERT chỉ khác ở khe dense (mục 2.4.1) |
| $q$ | Chuỗi câu hỏi tiếng Việt không rỗng |
| $t$ | Ngày pháp lý theo dạng `YYYY-MM-DD`, dùng cho truy vấn tại một thời điểm |
| $I_q$ | Khoảng khảo sát lịch sử $[t_a,t_b)$, với hai biên ngày và $t_a<t_b$ |
| $c$ | Tập dữ kiện có tên và giá trị, như loại hợp đồng, ngày chấm dứt hoặc số tháng đóng bảo hiểm; có thể rỗng |
| $D$ | Corpus của một snapshot, chứa văn bản nguồn, identity/version và provenance |
| $G$ | Đồ thị của cùng snapshot, gồm node pháp lý và edge có loại, trạng thái xác minh cùng căn cứ nguồn |
| $A$ | Nội dung trả lời và các claim; khi chưa đủ căn cứ, trình bày phần cần làm rõ hoặc giới hạn trả lời |
| $E$ | Tập bằng chứng có ID và citation; có thể rỗng nếu chưa tìm được căn cứ hợp lệ |
| $P$ | Tập đường liên kết giữa bằng chứng; rỗng khi không cần hoặc chưa xác minh được path |
| $S$ | Một trong bốn trạng thái ở mục 1.2.3.e: `ANSWERED`, `NEED_TIME_CLARIFICATION`, `NEED_CASE_FACT_CLARIFICATION`, `INSUFFICIENT_EVIDENCE` |

Trong `NORMATIVE_QA`, một truy vấn chỉ sử dụng một trong hai thành phần $t$ và $I_q$; thành phần không dùng nhận giá trị rỗng. Thiếu mốc cần thiết dẫn đến yêu cầu làm rõ. $D$ và $G$ được runtime nạp sẵn; dữ kiện chưa cung cấp trong $c$ được giữ là chưa biết.

Quy ước loại trừ thời điểm/khoảng áp dụng cho mode của lượt hỏi. QueryPlan ghi thời gian riêng của từng issue khi người dùng nêu rõ nhiều mốc trong cùng mode; mốc chung chỉ làm mặc định, không tự thay ngày sự kiện. Việc dùng ngày sự kiện để xét áp dụng phải được giải thích bằng quy tắc có nguồn. Thiếu hoặc mâu thuẫn thời gian ảnh hưởng đáp án dẫn đến `NEED_TIME_CLARIFICATION`; thiếu hoặc mâu thuẫn tình tiết quyết định dẫn đến `NEED_CASE_FACT_CLARIFICATION`. Yêu cầu trộn lịch sử với áp dụng tại một thời điểm nhận `NEED_TIME_CLARIFICATION`, yêu cầu chọn mode cần xử lý trước hoặc tách thành hai lượt; không âm thầm chọn một nhánh hoặc bỏ một vấn đề. Bất định không ảnh hưởng đáp án không tạo yêu cầu làm rõ.

### 1.2.1. Đầu vào của người dùng



#### a. Câu hỏi pháp luật $q$

Câu hỏi $q$ là một yêu cầu bằng tiếng Việt về nội dung pháp luật thuộc phạm vi nghiên cứu: quan hệ lao động theo vòng đời hợp đồng lao động, bảo hiểm thất nghiệp gắn với mất việc hoặc chấm dứt hợp đồng, và nghĩa vụ bảo hiểm xã hội theo hợp đồng lao động. Nhóm thứ nhất gồm cả các nội dung phát sinh trong quá trình thực hiện hợp đồng: tiền lương, thời giờ làm việc và nghỉ ngơi, kỷ luật lao động và trách nhiệm vật chất, lao động đặc thù (lao động nữ và thai sản, lao động nước ngoài, lao động chưa thành niên) và quan hệ lao động tập thể (thỏa ước, đối thoại, tranh chấp). Quan hệ công vụ của cán bộ, công chức, viên chức và chế độ hưu trí, tử tuất, mai táng nằm ngoài phạm vi.

Câu hỏi có thể yêu cầu:

- Tra cứu nội dung của một quy định;
- Xác định quyền, nghĩa vụ hoặc điều kiện áp dụng;
- Giải thích cách áp dụng quy định vào một tình huống;
- Kết hợp căn cứ từ nhiều văn bản;
- So sánh các phiên bản hoặc tìm hiểu lịch sử thay đổi của quy định.

Một câu hỏi có thể chứa nhiều vấn đề pháp lý. Hệ thống cần nhận diện từng vấn đề để xác định căn cứ, dữ kiện và mốc thời gian tương ứng. Việc có chung một tình huống không có nghĩa mọi vấn đề đều áp dụng cùng một quy định hoặc cùng một mốc pháp lý.

Số hiệu văn bản, tên văn bản và vị trí Điều–Khoản–Điểm do người dùng cung cấp là thông tin phục vụ tra cứu. Những thông tin này cần được đối chiếu với corpus trước khi sử dụng làm trích dẫn.

#### b. Thời điểm pháp lý $t$ — `legal_as_of`

`legal_as_of` xác định thời điểm mà người dùng muốn xem xét quy định pháp luật áp dụng. Thành phần này được sử dụng cho câu hỏi tại một thời điểm cụ thể, bao gồm câu hỏi về pháp luật hiện hành hoặc pháp luật tại một thời điểm trong quá khứ.

Thời điểm pháp lý có thể được người dùng cung cấp trực tiếp hoặc được xác định từ một yêu cầu thời gian rõ ràng trong câu hỏi. Nếu chưa đủ thông tin để xác định, hệ thống phải yêu cầu làm rõ.

Cần phân biệt `legal_as_of` với:

- Ngày ban hành văn bản;
- Ngày văn bản có hiệu lực;
- Ngày hệ thống tải văn bản;
- Ngày xảy ra một sự kiện trong tình huống.

Các loại ngày trên có vai trò khác nhau. Ngày xảy ra sự kiện có thể là điều kiện quyết định việc áp dụng một quy định, nhưng không tự động thay thế thời điểm pháp lý của câu hỏi.

Việc lựa chọn quy định tại thời điểm $t$ phải xét cả hiệu lực thông thường và điều kiện áp dụng cho tình huống. Đối với trường hợp chuyển tiếp, phiên bản áp dụng có thể phụ thuộc vào dữ kiện của vụ việc, thay vì chỉ phụ thuộc vào việc văn bản nào đang có hiệu lực tại $t$.

#### c. Khoảng lịch sử $I_q$ — `legal_interval`

`legal_interval` xác định khoảng thời gian mà người dùng muốn khảo sát sự thay đổi của một quy định. Thành phần này được sử dụng cho câu hỏi về lịch sử sửa đổi, thay thế, bãi bỏ hoặc so sánh quy định qua các giai đoạn.

Đề tài biểu diễn $I_q=[t_a,t_b)$: $t_a$ là ngày bắt đầu được tính vào khoảng, $t_b$ là biên kết thúc không được tính vào khoảng, và $t_a<t_b$. Hai biên dùng dạng `YYYY-MM-DD`; quy ước này thống nhất với cách biểu diễn khoảng hiệu lực ở mục 2.3.3.

Trong trường hợp này, hệ thống cần xác định:

- Những phiên bản quy phạm liên quan đến khoảng khảo sát;
- Các mốc thay đổi giữa những phiên bản;
- Sự kiện lập pháp tạo ra hoặc chấm dứt phiên bản;
- Căn cứ nguồn chứng minh từng thay đổi.

Một phiên bản đã hết hiệu lực vẫn có thể là bằng chứng phù hợp cho câu hỏi lịch sử. Do đó, truy vấn lịch sử không được xử lý bằng cách chỉ giữ phiên bản áp dụng tại một ngày duy nhất.

`legal_as_of` và `legal_interval` loại trừ nhau. Nếu yêu cầu chưa xác định rõ cần xem xét pháp luật tại một thời điểm hay khảo sát lịch sử trong một khoảng, hệ thống phải làm rõ trước khi kết luận.

#### d. Tập dữ kiện $c$ — `case_facts`

`case_facts` chứa những tình tiết của tình huống cần thiết để xác định quy định áp dụng. Các dữ kiện được tổ chức thành các thành phần có tên, để hệ thống có thể chỉ rõ tình tiết nào đã được sử dụng trong từng nhận định.

Tùy câu hỏi, dữ kiện có thể gồm:


| Nhóm dữ kiện                      | Nội dung                                                                              |
| --------------------------------- | ------------------------------------------------------------------------------------- |
| Chủ thể                           | Người lao động, người sử dụng lao động và đặc điểm liên quan đến phạm vi áp dụng      |
| Quan hệ lao động                  | Loại hợp đồng, tình trạng thực hiện hợp đồng và sự kiện làm thay đổi quan hệ lao động |
| Sự kiện                           | Giao kết, sửa đổi, tạm hoãn, mất việc hoặc chấm dứt hợp đồng                          |
| Thời gian của sự kiện             | Ngày giao kết, chấm dứt, nộp hồ sơ hoặc những mốc khác có ý nghĩa đối với vấn đề      |
| Quá trình tham gia, đóng bảo hiểm | Thông tin cần thiết để xét nghĩa vụ hoặc điều kiện trong phạm vi câu hỏi              |
| Tình trạng hồ sơ, quyết định      | Việc đã nộp hồ sơ, đã có quyết định hoặc đang ở giai đoạn xử lý nào                   |


Không phải câu hỏi nào cũng cần đầy đủ các nhóm dữ kiện trên. Hệ thống chỉ yêu cầu bổ sung những dữ kiện có ảnh hưởng đến vấn đề đang xem xét.

Dữ kiện chưa được cung cấp phải được giữ ở trạng thái chưa biết. Hệ thống không được tự bổ sung tình tiết để làm cho một quy định trở nên áp dụng được. Khi thiếu tình tiết quyết định điều kiện áp dụng hoặc điều khoản chuyển tiếp, đầu ra phải thể hiện yêu cầu làm rõ.

### 1.2.2. Dữ liệu nền của hệ thống

Ngoài thông tin của từng lượt hỏi, bài toán sử dụng corpus $D$ và đồ thị $G$ được xây dựng trước. Đây là dữ liệu nền phục vụ truy xuất và kiểm chứng, không phải thông tin người dùng phải nhập ở mỗi lượt hỏi.

Quy trình chuẩn bị dữ liệu ở mục 2.1 nhận input nguồn mới và tạo corpus, index B0/C1 cùng gói runtime. Đầu ra chuẩn bị này được phân biệt với đầu ra $(A,E,P,S)$ của từng lượt hỏi; runtime sử dụng các artifact đã được bind với cùng snapshot để thực hiện các phương pháp đề xuất.

#### a. Corpus pháp luật $D$

Corpus $D$ là tập dữ liệu pháp luật đã được thu thập, chuẩn hóa và tổ chức theo snapshot nghiên cứu. Corpus cần cung cấp các thành phần sau:


| Thành phần                     | Vai trò                                                                   |
| ------------------------------ | ------------------------------------------------------------------------- |
| Văn bản nguồn                  | Lưu nội dung làm căn cứ kiểm chứng                                        |
| Thông tin nguồn gốc            | Xác định URL, thời điểm tải, vị trí nội dung và checksum của artifact     |
| Định danh văn bản              | Nhận diện văn bản và liên kết các bản nguồn tương ứng                     |
| Cấu trúc văn bản               | Xác định vị trí Phần–Chương–Mục–Điều–Khoản–Điểm và quan hệ cha–con        |
| Định danh quy phạm             | Theo dõi cùng một đơn vị quy phạm qua các thay đổi                        |
| Phiên bản quy phạm             | Biểu diễn nội dung của quy phạm ở từng giai đoạn                          |
| Thông tin thời gian            | Lưu khoảng hiệu lực, trạng thái xác minh của các biên và căn cứ liên quan |
| Điều kiện áp dụng, chuyển tiếp | Hỗ trợ xác định phiên bản phù hợp với thời gian và tình tiết              |
| Vị trí bằng chứng              | Liên kết nội dung được truy xuất với `source_span` trong artifact nguồn   |


`provision_identity` và `provision_version` phải được phân biệt. Thành phần thứ nhất xác định đơn vị quy phạm được theo dõi; thành phần thứ hai xác định một phiên bản nội dung của đơn vị đó. Việc hai đoạn có cùng tiêu đề hoặc cùng vị trí trình bày không đủ để kết luận chúng có cùng identity hoặc cùng version.

Các thuộc tính chưa xác minh phải được biểu diễn tường minh. Đặc biệt, thiếu ngày kết thúc không đồng nghĩa với việc đã xác minh quy phạm còn hiệu lực không giới hạn. Thông tin `UNKNOWN` hoặc `CONFLICT` không được chuyển thành kết luận chắc chắn để phục vụ trả lời.

Snapshot của corpus xác định phạm vi mà hệ thống có thể đưa ra kết luận. Hệ thống không được suy ra tình trạng pháp luật sau `snapshot_cutoff` chỉ từ dữ liệu đã thu thập trước đó.

#### b. Đồ thị pháp lý $G$

Đồ thị $G$ biểu diễn các đối tượng pháp lý và quan hệ giữa chúng, gồm:

- **Quan hệ cấu trúc:** liên kết văn bản với các đơn vị cấu thành và liên kết các cấp Điều–Khoản–Điểm;
- **Quan hệ liên văn bản:** dẫn chiếu, quy định chi tiết, hướng dẫn và các quan hệ cần thiết để kết nối căn cứ;
- **Quan hệ thay đổi quy phạm:** liên kết sự kiện sửa đổi, bổ sung, thay thế hoặc bãi bỏ với quy phạm và phiên bản chịu tác động;
- **Quan hệ với nguồn:** liên kết đối tượng và quan hệ pháp lý với artifact cùng vị trí chứng minh.

Đồ thị hỗ trợ phát hiện và kết nối những căn cứ mà truy xuất độc lập từng đoạn có thể bỏ sót. Tuy nhiên, một đường đi trên đồ thị chỉ được sử dụng làm bằng chứng pháp lý khi các quan hệ cần thiết đã được xác minh và có căn cứ nguồn.

Sự tồn tại của một node hoặc edge không tự chứng minh nội dung pháp lý. Các quan hệ ứng viên chưa xác minh cần được phân biệt với quan hệ `VERIFIED`.

### 1.2.3. Đầu ra của bài toán



#### a. Câu trả lời $A$

Câu trả lời trình bày kết quả xử lý các vấn đề pháp lý trong câu hỏi. Tùy nội dung yêu cầu, câu trả lời có thể gồm:

- Quy định liên quan;
- Điều kiện và phạm vi áp dụng;
- Phân tích dựa trên các tình tiết đã cung cấp;
- Kết luận trong phạm vi bằng chứng;
- Điểm chưa xác định và thông tin cần bổ sung.

Câu trả lời được tổ chức thành các nhận định, gọi là `claim`. Nhận định về quy định pháp luật phải gắn với bằng chứng; nhận định áp dụng vào tình huống phải chỉ ra cả căn cứ pháp luật và dữ kiện được sử dụng.

Mức độ khẳng định của câu trả lời phải phù hợp với mức độ đầy đủ của bằng chứng. Nếu chỉ đủ căn cứ cho một phần của câu hỏi, hệ thống phải thể hiện rõ phần đã xác định và phần còn thiếu.

Một câu trả lời gồm các claim đúng vẫn có thể thiếu điều kiện, ngoại lệ hoặc nghĩa vụ mà người dùng hỏi. Vì vậy, việc kiểm từng claim phải đi cùng kiểm tra các ý bắt buộc của từng vấn đề; không dùng riêng mức hỗ trợ các claim đã sinh để kết luận câu trả lời đầy đủ.

#### b. Tập bằng chứng $E$

$E$ là tập các đơn vị bằng chứng được sử dụng để hỗ trợ câu trả lời. Một bằng chứng cần xác định được:


| Thành phần                 | Ý nghĩa                                                                               |
| -------------------------- | ------------------------------------------------------------------------------------- |
| Định danh bằng chứng       | Cho phép liên kết claim với bằng chứng tương ứng                                      |
| Nội dung                   | Đoạn nguồn hỗ trợ nhận định                                                           |
| Văn bản và vị trí quy phạm | Xác định căn cứ thuộc văn bản, Điều, Khoản hoặc Điểm nào                              |
| Phiên bản                  | Xác định nội dung pháp luật được sử dụng                                              |
| Vị trí nguồn               | Truy ngược tới artifact và `source_span`                                              |
| Vai trò                    | Cho biết bằng chứng cung cấp quy tắc, định nghĩa, ngoại lệ, hướng dẫn hay chuyển tiếp |
| Căn cứ thời gian, áp dụng  | Giải thích việc chọn bằng chứng cho vấn đề đang xét                                   |


Tập bằng chứng cần đủ để hỗ trợ kết luận. Với câu hỏi liên văn bản, một đoạn chứa nội dung gần câu hỏi có thể chưa đủ nếu còn thiếu quy định về điều kiện, ngoại lệ hoặc hướng dẫn bắt buộc.

Cần phân biệt **căn cứ bổ sung bắt buộc** và **tập căn cứ thay thế hợp lệ**. Các căn cứ bắt buộc phải cùng hỗ trợ vấn đề tương ứng; những tập thay thế là các cách chứng minh khác nhau có thể được chấp nhận. Hệ thống không cần lấy hợp của mọi tập thay thế, nhưng phải hoàn thành ít nhất một tập hợp lệ cho mỗi vấn đề bắt buộc trước khi kết luận đủ bằng chứng.

Đối với câu hỏi áp dụng pháp luật tại một thời điểm, bằng chứng chuẩn tắc phải thỏa điều kiện:

$$
Eligible(v,t,c)=Verified(v)\land Applicability(v,t,c)
$$

Các ký hiệu được hiểu như sau:

| Ký hiệu | Ý nghĩa |
|---|---|
| $v$ | Một `provision_version`: nội dung của một quy phạm ở một giai đoạn, được nhận diện bằng version ID |
| $t$ | Ngày pháp lý cần xét cho vấn đề đang hỏi |
| $c$ | Các dữ kiện liên quan đến điều kiện áp dụng của vấn đề đó |
| $Verified(v)$ | Kiểm tra identity, nội dung và liên kết nguồn của phiên bản; nếu nội dung được tái dựng, các Action dùng để tái dựng cũng phải có căn cứ đã xác minh |
| $Applicability(v,t,c)$ | Kiểm tra phiên bản có áp dụng tại $t$ với dữ kiện $c$ hay không, sau khi xét hiệu lực thông thường, điều kiện áp dụng và quy định chuyển tiếp liên quan |
| $Eligible(v,t,c)$ | Quyết định phiên bản có được đưa vào truy xuất làm căn cứ pháp lý cho vấn đề đang xét hay không |

$Verified$, $Applicability$ và $Eligible$ nhận một trong ba giá trị logic:

- `TRUE`: đủ căn cứ xác nhận điều kiện đang kiểm tra;
- `FALSE`: có căn cứ xác nhận điều kiện không thỏa; với applicability, phải xét cả nhánh chuyển tiếp liên quan trước khi loại;
- `UNKNOWN`: chưa đủ căn cứ cho quyết định hoặc còn xung đột chưa giải quyết. Trạng thái dữ liệu `CONFLICT` được giữ trong hồ sơ; nếu runtime chưa kiểm đủ do giới hạn lookup thì ghi lý do giới hạn xử lý, không đổi trạng thái xác minh nguồn.

Ví dụ, nội dung khớp nguồn và căn cứ tái dựng hợp lệ cho $Verified(v)=\texttt{TRUE}$; nội dung bị chứng minh gắn sai identity cho `FALSE`; chưa đối chiếu được nguồn cho `UNKNOWN`. $Verified(v)=\texttt{TRUE}$ chưa xác nhận phiên bản áp dụng tại ngày hỏi: phần đó thuộc $Applicability(v,t,c)$.

Phép $\land$ là phép “và” theo logic ba giá trị, được tính bằng bảng sau:

| $Verified(v)$ \ $Applicability(v,t,c)$ | `TRUE` | `FALSE` | `UNKNOWN` |
|---|---|---|---|
| `TRUE` | `TRUE` | `FALSE` | `UNKNOWN` |
| `FALSE` | `FALSE` | `FALSE` | `FALSE` |
| `UNKNOWN` | `UNKNOWN` | `FALSE` | `UNKNOWN` |

Với provision làm căn cứ áp dụng cho tình huống, chỉ $Eligible=\texttt{TRUE}$ được vào normative retrieval. `FALSE` bị loại theo căn cứ đã có; `UNKNOWN` bị chặn và ghi rõ phần thiếu. Chẳng hạn, nội dung đã xác minh nhưng chưa đủ căn cứ thời gian cho applicability thì eligibility vẫn là `UNKNOWN`. Kết quả loại trừ không tự xác minh những thuộc tính còn chưa rõ của phiên bản.

Điều kiện này được đánh giá trên tập quy phạm thuộc domain hoặc boundary đã được xác minh. Với câu hỏi lịch sử, phiên bản và Action được chọn theo sự liên quan đến $I_q$; không yêu cầu mọi phiên bản còn áp dụng tại ngày cuối khoảng. Gate cho từng loại và vai trò bằng chứng được quy định tại mục 2.3.3.

#### c. Trích dẫn

Trích dẫn là phần trình bày căn cứ để người dùng kiểm tra câu trả lời. Mỗi trích dẫn cần xác định được văn bản, vị trí quy phạm, phiên bản và nguồn tương ứng với bằng chứng đã sử dụng.

Trích dẫn phải được tạo từ thông tin trong corpus và liên kết với claim cụ thể. Mô hình sinh không tự dựng số hiệu, locator, phiên bản hoặc URL.

Một trích dẫn có hình thức đúng vẫn có thể không hỗ trợ nhận định. Vì vậy, đầu ra cần bảo đảm cả khả năng truy ngược tới nguồn và sự phù hợp giữa nội dung nguồn với claim.

#### d. Đường bằng chứng $P$

$P$ biểu diễn chuỗi liên kết giữa các căn cứ khi câu trả lời cần nhiều bước. Mỗi bước cần xác định bằng chứng đầu, bằng chứng cuối, loại quan hệ và nguồn chứng minh quan hệ đó.

Đường bằng chứng giúp làm rõ vì sao một quy định được kết nối với định nghĩa, văn bản hướng dẫn, điều khoản chuyển tiếp hoặc phiên bản khác. Với câu hỏi lịch sử, đường bằng chứng còn có thể thể hiện sự kiện lập pháp dẫn đến thay đổi quy phạm.

Không phải câu hỏi nào cũng cần một đường liên văn bản. Khi một căn cứ độc lập đã đủ, hệ thống không cần tạo thêm đường đi. Khi đường đi là thành phần bắt buộc của lập luận, các bước cần thiết phải được xác minh.

#### e. Trạng thái xử lý $S$

Trạng thái xử lý cho biết hệ thống đã có đủ cơ sở trả lời hay cần thêm thông tin:


| Trạng thái                     | Điều kiện                                                                                     |
| ------------------------------ | --------------------------------------------------------------------------------------------- |
| `ANSWERED`                     | Có đủ thời gian, tình tiết và căn cứ đã xác minh cho mọi vấn đề bắt buộc trong phạm vi câu hỏi |
| `NEED_TIME_CLARIFICATION`      | Thiếu hoặc mâu thuẫn thời gian ảnh hưởng đáp án, hoặc chưa xác định được một mode thời gian hợp lệ cho lượt hỏi |
| `NEED_CASE_FACT_CLARIFICATION` | Thiếu hoặc mâu thuẫn tình tiết quyết định việc áp dụng quy định |
| `INSUFFICIENT_EVIDENCE`        | Chưa tập hợp được đủ căn cứ đã xác minh để kết luận; nguyên nhân thuộc nguồn/coverage hoặc giới hạn tìm và chọn bằng chứng |


Đầu ra chưa `ANSWERED` phải có `reason_code` và issue bị ảnh hưởng. Hai nhãn làm rõ phân biệt `MISSING_TIME`, `CONFLICTING_TIME`, `UNRESOLVED_TIME_MODE` và `MISSING_CASE_FACT`, `CONFLICTING_CASE_FACT`. Với `INSUFFICIENT_EVIDENCE`, lý do nguồn phân biệt thiếu/xung đột nguồn, hiệu lực chưa xác minh, chuyển tiếp chưa đủ căn cứ và thiếu coverage; lý do giới hạn xử lý dùng `LOOKUP_BUDGET_EXHAUSTED` hoặc `CONTEXT_SELECTION_INCOMPLETE`. Hết ngân sách không chứng minh nguồn pháp luật bị thiếu hoặc sai.

Yêu cầu nằm ngoài domain hoặc ngoài khoảng thời gian được snapshot bao phủ cũng phải nêu lý do giới hạn phạm vi dưới trạng thái này. Với câu hỏi nhiều vấn đề, hệ thống lưu phần đã giải quyết và phần còn thiếu; một claim đúng không đủ để gán toàn bộ câu hỏi là `ANSWERED`. Thiếu hoặc mâu thuẫn dữ kiện người dùng có thể giải quyết dẫn đến yêu cầu làm rõ; thiếu chứng cứ nguồn, xung đột nguồn hoặc chưa tìm/chọn đủ căn cứ dẫn đến thiếu bằng chứng. Khi có nhiều blocker đã xác định, ưu tiên giới hạn domain/coverage đã biết, rồi thiếu hoặc mâu thuẫn thời gian quyết định, tiếp theo là tình tiết quyết định, cuối cùng là thiếu/xung đột căn cứ. Thiếu thời gian không tự chứng minh câu hỏi ngoài coverage; mọi blocker vẫn được lưu.

Bốn giá trị $S$ mô tả kết quả xử lý pháp lý của một lượt hoàn tất. Lỗi nạp artifact/model hoặc timeout toàn lượt được trả bằng thông tin lỗi thực thi, không tự gán một $S$ pháp lý. Giới hạn số ứng viên, bước duyệt hoặc tổ hợp đã cấu hình có thể kết thúc bình thường với phần chưa giải quyết và lý do ngân sách. Lỗi thực thi được ghi riêng với trạng thái pháp lý của lượt hoàn tất.

Yêu cầu làm rõ phải chỉ ra thông tin cần bổ sung và vấn đề phụ thuộc vào thông tin đó. Trạng thái thiếu bằng chứng phải thể hiện giới hạn căn cứ hiện có, không được diễn giải thành kết luận rằng quyền, nghĩa vụ hoặc quy định được hỏi không tồn tại.

### 1.2.4. Quan hệ giữa các thành phần đầu ra

Các thành phần đầu ra phải nhất quán với nhau:

- Claim trong $A$ được hỗ trợ bởi bằng chứng trong $E$;
- Trích dẫn truy ngược được tới nguồn của bằng chứng;
- Đường $P$ giải thích những liên kết cần thiết giữa các căn cứ;
- Phiên bản được chọn phù hợp với loại truy vấn, thời gian và dữ kiện;
- Trạng thái $S$ phản ánh mức độ đầy đủ của toàn bộ căn cứ dùng để kết luận.

Mô tả trên là hợp đồng của hệ thống đề xuất C1/P1. Trong đối chứng, B0 sử dụng cùng câu hỏi và snapshot nhưng không dùng temporal eligibility, cấu trúc dưới Điều hoặc graph expansion; sự khác biệt này cần được giữ nguyên khi so sánh.

### 1.2.5. Hợp đồng đọc snapshot dùng cho benchmark ngoài

`task_mode` xác định **loại nhiệm vụ**, khác với mode thời gian `POINT_IN_TIME`/`CHANGE_HISTORY` bên trong `NORMATIVE_QA`. Với `SNAPSHOT_QA`, yêu cầu là trả lời theo nội dung corpus đã khóa, không xác nhận quy định đang áp dụng cho một vụ việc. Thiếu `legal_as_of` không tạo yêu cầu làm rõ thời gian trong tác vụ này; ngày và tình tiết vốn có trong câu hỏi vẫn được giữ nguyên.

| Thành phần | Hợp đồng `SNAPSHOT_QA` |
|---|---|
| Input từng câu | `query_id`, `question`, `task_mode=SNAPSHOT_QA`; `choices` chỉ có khi dataset cung cấp lựa chọn |
| Input chung của lượt chạy | `corpus_snapshot_id`, manifest nguồn/index/graph và cấu hình đã khóa; giống nhau giữa các phương pháp |
| Output QA | `answer` là phần trả lời trực tiếp; `explanation` và `citations` tách riêng; `answer_label` chỉ dùng cho đáp án rời rạc |
| Output retrieval | Danh sách entity có thứ hạng, score và khóa Điều nguồn ở từng checkpoint; giữ ID unit/window và span để audit |
| Trạng thái | `run_status=COMPLETED` hoặc `RUN_FAILURE`; thêm `abstained` và lý do khi không trả lời được. $S$ pháp lý ở mục 1.2.3.e không áp dụng, không gán `ANSWERED` từ việc hoàn tất chạy |
| Nhãn chấm | `reference_answer`, `relevant_articles` và metadata gold chỉ thuộc evaluator; không cấp cho compiler, retrieval, selector hoặc generator |

Snapshot không được chọn theo Điều đúng của từng câu. Mọi hệ thống tìm trên cùng toàn corpus đã khóa, gồm distractor; adapter chấm mới gộp unit/window về Điều. Citation phải trỏ tới nội dung thực trong snapshot, không tự dựng URL chính thức nếu dataset chỉ cung cấp file nguồn. Thời điểm tải hoặc năm phát hành dataset không được dùng thay `legal_as_of`.

Các điều kiện $Verified$ và $Applicability$ ở mục 1.2.3.b giữ nguyên cho **bằng chứng normative**. Đọc snapshot kiểm ID, nội dung và span trong bản nguồn của dataset; kết quả này không nâng trạng thái hiệu lực, không chứng nhận đáp án tham chiếu đúng luật hiện hành. Hai tác vụ có corpus manifest và hợp đồng output riêng; kết quả snapshot không được chuyển thành kết luận normative.

