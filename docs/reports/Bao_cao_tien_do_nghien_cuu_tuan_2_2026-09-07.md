# BÁO CÁO TIẾN ĐỘ NGHIÊN CỨU TUẦN 2

## Hệ thống hỏi đáp pháp luật lao động Việt Nam dựa trên RAG nhận biết cấu trúc, liên văn bản và hiệu lực thời gian

- **Sinh viên thực hiện:** Trần Phúc Toàn và Phan Đình Sáng
- **Giảng viên hướng dẫn:** ThS. Đoàn Minh Trí
- **Mốc báo cáo:** Tuần 2, cập nhật đến ngày 07/09/2026
- **Ảnh chụp dữ liệu được kiểm tra:** `2026-09-04`
- **Nhánh Git:** `dev`

> Báo cáo tập trung vào phần xây dựng kho dữ liệu offline trong hai tuần đầu. Các trạng thái `SUCCEEDED`, `VERIFIED`, `UNKNOWN` và `BLOCKED_FOR_RECONCILIATION` được giữ nguyên theo kết quả chạy thực tế; không xem một bước chạy xong là toàn bộ dữ liệu đã sẵn sàng cho nghiên cứu.

## 1. Tóm tắt kết quả

Đến ngày 07/09/2026, nhóm đã hoàn thiện phần triển khai đến hết chặng 3 của pipeline offline: từ tệp nguồn, trích xuất và phân tích văn bản đến tạo, giải quyết và thẩm định ứng viên. Chặng 4 và chặng 5 đã có mã nguồn và một số lần chạy thử, nhưng chưa hoàn thiện và chưa được nghiệm thu. Toàn bộ kết quả đều có lệnh chạy, checksum và kiểm thử tự động ở mức tương ứng.

Kết quả chính:

- Dữ liệu mở rộng có **163 tệp nguồn cho 126 văn bản**; 163/163 tệp chuẩn có SHA-256 khớp tệp trên đĩa.
- Đã trích xuất **952 bản ghi thông tin nguồn**, **1.138 bản ghi quan hệ** và **130 bản ghi tệp đính kèm**.
- Đã phân tích **34.488 nút cấu trúc**; 124/126 văn bản đã được phân tích, trong đó 5 văn bản phải dùng PDF đi kèm và 2 văn bản còn `NO_STRUCTURE`.
- Đã tạo **659 ứng viên hành vi lập pháp**, **99 ứng viên mốc hiệu lực** và hàng đợi thẩm định 166 mục.
- Kết quả thẩm định hiện có **152 `VERIFIED`**, **8 `REJECTED`** và **6 `NEEDS_SOURCE`**.
- Bộ kiểm thử hiện tại đạt **225 kiểm thử**, `ruff check .` và `ruff format --check .` đều đạt.

Kết quả chưa đạt:

- Cổng đối soát vẫn là `BLOCKED_FOR_RECONCILIATION`; ảnh chụp chuẩn tắc là `NOT_READY` và `normative_gold_eligible=false`.
- Một số kết quả hạ nguồn chưa cùng chuỗi truy nguyên với danh mục mở rộng: báo cáo độ phủ nguồn vẫn là kết quả của danh mục gốc, gói rà soát chưa tạo lại và đơn vị truy xuất logic còn mang mã băm danh mục cũ.
- Các gói `indexing`, `retrieval`, `generation`, `evaluation`, `api` và `config` mới chỉ có khung ban đầu, chưa có mã nguồn vận hành.
- Chưa có kết quả chạy thật của B0, C1, P1, benchmark, huấn luyện mô hình hoặc hệ thống hỏi đáp trực tuyến.

**Kết luận:** Hai tuần đầu đã hoàn thiện đến chặng 3, đủ để chứng minh phần thu thập, chuẩn hóa và tạo ứng viên đã chạy được. Chặng 4 và 5 còn dang dở nên chưa thể đóng kho dữ liệu pháp lý, tạo benchmark hoặc báo cáo kết quả RAG.

## 2. Phạm vi và kế hoạch hai tuần đầu

Đề tài vẫn giữ ba cụm nghiệp vụ:

1. `HDLD_LIFECYCLE`: giao kết, thực hiện, sửa đổi, tạm hoãn, mất việc và chấm dứt hợp đồng lao động.
2. `BHTN_TERMINATION`: điều kiện, hồ sơ, mức, thời gian và thủ tục hưởng bảo hiểm thất nghiệp gắn với mất việc hoặc chấm dứt hợp đồng lao động.
3. `BHXH_HDLD`: đối tượng, trách nhiệm đóng, căn cứ đóng, xác nhận, chốt và bảo lưu bảo hiểm xã hội gắn với vòng đời hợp đồng lao động.

Theo kế hoạch 15 tuần, tuần 1 tập trung tạo đầu vào chính thức gồm phạm vi, danh mục, tệp nguồn, checksum và thông tin truy vết. Tuần 2 tập trung chạy thử việc trích xuất, định danh văn bản, phân tích cấu trúc, tạo ứng viên quan hệ và lập hàng đợi rà soát. Hai tuần đầu chưa đặt mục tiêu tạo dữ liệu benchmark vàng, hard negative, chỉ mục hay mô hình.

### Các nội dung cần thống nhất trước khi triển khai tiếp

**Bài toán:** Với câu hỏi pháp luật `q`, một thời điểm `legal_as_of` hoặc một khoảng lịch sử `legal_interval`, các tình tiết vụ việc `case_facts`, kho dữ liệu `D` và đồ thị pháp lý `G`, hệ thống phải tìm tập bằng chứng `E`, đường bằng chứng `P`, câu trả lời `A` và trạng thái `S`:

```
F(q, legal_as_of | legal_interval, case_facts, D, G)
  → (answer, evidence, evidence_path, status)
```

`legal_as_of` và `legal_interval` không dùng đồng thời. Các ngày giao kết, sửa đổi, tạm hoãn, mất việc, chấm dứt hợp đồng, nộp hồ sơ BHTN hoặc tham gia BHXH là `case_facts`; không tự động coi các ngày này là thời điểm pháp luật cần áp dụng. Bốn dạng câu hỏi chính cần giữ là `LEGAL_STATE`, `CHANGE_HISTORY`, `INTERDOCUMENT_APPLICATION` và `APPLICABILITY_WITH_FACTS`.

**Đầu vào cần chốt:**

| Nhóm | Nội dung |
|---|---|
| Câu hỏi | Nội dung câu hỏi, ý định hỏi, số hiệu văn bản/Điều/Khoản/Điểm được nêu trực tiếp và khái niệm pháp lý liên quan |
| Thời gian | Một ngày `legal_as_of` hoặc một khoảng `legal_interval`; nếu thiếu thì phải yêu cầu làm rõ |
| Tình tiết | Các dữ kiện của vụ việc có thể quyết định điều kiện áp dụng hoặc điều khoản chuyển tiếp |
| Kho pháp luật | Ảnh chụp đã khóa, gồm tệp nguồn, văn bản, định danh quy phạm, phiên bản, khoảng hiệu lực và quan hệ đã xác minh |
| Dữ liệu P1 | Đơn vị truy xuất, tập dương, tập được bảo vệ, bốn nhóm hard negative và thông tin truy vết của từng bản ghi |

**Đầu ra cần chốt:**

- Ở chặng 4: `provision_identity`, `provision_version`, `effectivity_interval`, `legislative_action`, quan hệ pháp lý, nhãn domain, source span và trạng thái bằng chứng.
- Ở chặng 5: mỗi `retrieval_unit` phải gắn với đúng một `PROVISION_VERSION`, `LEGISLATIVE_ACTION` hoặc bản tóm tắt quan hệ đã xác minh; giữ số hiệu, cây Điều/Khoản/Điểm, thời gian và đường nguồn.
- Ở hệ thống hoàn chỉnh: `answer`, `evidence[]`, `citations[]`, `evidence_path[]`, `legal_as_of` hoặc `legal_interval`, `status`; `reason_code` bắt buộc khi `status=INSUFFICIENT_EVIDENCE`.
- `status` chỉ gồm `ANSWERED`, `INSUFFICIENT_EVIDENCE`, `NEED_TIME_CLARIFICATION` và `NEED_CASE_FACT_CLARIFICATION`. Thiếu thời gian, tình tiết hoặc căn cứ thì hỏi lại hoặc từ chối có lý do, không tự chọn phiên bản mới nhất.

**Mô hình đồ thị pháp lý cần thống nhất:** Đồ thị được xem là một directed temporal multigraph `G=(V,E)`. Nghĩa là đồ thị có hướng, có thông tin thời gian và có thể có nhiều cạnh khác loại nối cùng một cặp node. Thứ tự dựng dữ liệu là:

```
SOURCE_ARTIFACT
  → DOCUMENT
  → PROVISION_IDENTITY
  → PROVISION_VERSION
  → LEGISLATIVE_ACTION
  → các quan hệ pháp lý đã xác minh
  → VERSION_SUCCESSION và retrieval_unit dẫn xuất
```

#### Các node

| Node | Vai trò | Thuộc tính chính |
|---|---|---|
| `SOURCE_ARTIFACT` | Tệp nguồn chính thức và dấu vết thu thập bất biến | `artifact_id`, `source_id`, `source_url`, `retrieved_at`, `media_type`, `byte_size`, `sha256`, `snapshot_id` |
| `DOCUMENT` | Định danh của một văn bản pháp luật | `document_id`, `official_number`, `title`, `document_type`, `issuer`, `issue_date`, `publication_date`, `jurisdiction`, `canonical_artifact_id`, `snapshot_id` |
| `PROVISION_IDENTITY` | Vị trí pháp lý ổn định trong cây văn bản | `provision_id`, `document_id`, `structural_type`, `label`, `structural_key`, `parent_id`, `path`, `display_order`, `scope`, `snapshot_id` |
| `PROVISION_VERSION` | Nội dung của một quy phạm trong một giai đoạn | `version_id`, `provision_id`, `text_raw`, `text_normalized`, `content_hash`, `valid_from`, `valid_to`, trạng thái biên thời gian, `artifact_id`, `artifact_locator`, `source_span`, `verification_status`, `snapshot_id` |
| `LEGISLATIVE_ACTION` | Sự kiện làm phát sinh, sửa đổi, tạm dừng, tiếp tục hoặc chấm dứt một version | `action_id`, `action_type`, `effective_date`, `effective_condition`, `target_type`, `target_id`, `creates_version_id`, `ends_version_id`, `asserted_by_provision_id`, `asserted_by_version_id`, `artifact_id`, `artifact_locator`, `source_span`, `verification_status`, `snapshot_id` |

`structural_type` của `PROVISION_IDENTITY` gồm `PART`, `CHAPTER`, `SECTION`, `ARTICLE`, `CLAUSE`, `POINT` hoặc `UNNUMBERED`. `action_type` gồm `ADD`, `AMEND`, `REPLACE`, `REPEAL`, `SUSPEND`, `RESUME` và `CORRECT`.

#### Các cạnh

| Cạnh | Nguồn → đích | Ý nghĩa và thuộc tính riêng |
|---|---|---|
| `CONTAINS` | `DOCUMENT` → `PROVISION_IDENTITY` | Văn bản chứa quy phạm; giữ `display_order` |
| `STRUCTURAL_PARENT` | Quy phạm con → quy phạm cha | Khôi phục cây cấu trúc; giữ `path_depth`, `display_order`, không tạo chu trình |
| `HAS_VERSION` | `PROVISION_IDENTITY` → `PROVISION_VERSION` | Nối một vị trí ổn định với các nội dung theo từng giai đoạn; kiểm tra `provision_id` |
| `ASSERTED_BY` | `PROVISION_VERSION` hoặc `LEGISLATIVE_ACTION` → `SOURCE_ARTIFACT` | Truy nguồn; giữ `assertion_role`, locator và đoạn nguồn |
| `AFFECTS` | `LEGISLATIVE_ACTION` → `DOCUMENT` hoặc `PROVISION_IDENTITY` | Cho biết Action tác động vào văn bản hay quy phạm nào; giữ `target_scope` |
| `CREATES_VERSION` | `LEGISLATIVE_ACTION` → version mới | Action tạo version; `causal_role=CREATE` |
| `ENDS_VERSION` | `LEGISLATIVE_ACTION` → version cũ | Action kết thúc version; `causal_role=END` |
| `VERSION_SUCCESSION` | Version trước → version sau | Cạnh dẫn xuất từ Action đã xác minh; bắt buộc có `derived_from_action_id` |
| `REFERENCES` | Version nguồn → `DOCUMENT`, `PROVISION_IDENTITY` hoặc `PROVISION_VERSION` | Dẫn chiếu trực tiếp; giữ `reference_text`, `reference_kind` |
| `DETAILS_OR_GUIDES` | Version nguồn → quy phạm được quy định chi tiết/hướng dẫn | Theo chuỗi Luật–Nghị định–Thông tư; giữ `guidance_role` |
| `DEFINES_OR_EXPLAINS` | Version nguồn → quy phạm được định nghĩa/giải thích | Giữ `defined_term`, `definition_scope`; không tạo node `LEGAL_CONCEPT` riêng |
| `LEGAL_BASIS` | `DOCUMENT` hoặc version nguồn → `DOCUMENT` đích | Ghi căn cứ ban hành; giữ `basis_kind`, chủ yếu phục vụ truy nguồn |
| `CONSOLIDATES` | Văn bản hợp nhất → văn bản gốc | Theo dõi việc hợp nhất; giữ `consolidation_role`, `incorporated_until`, không tạo quy phạm mới |

#### Thuộc tính chung và logic kiểm tra cạnh

Mọi cạnh có một gói thuộc tính chung gồm `edge_id`, `edge_type`, loại và ID của node nguồn/đích, `source_version_id` nếu quan hệ xuất phát từ nội dung quy phạm, `source_version_binding_status`, `valid_from`, `valid_to`, trạng thái biên đầu/cuối, `verification_status`, `normative_graph_eligible`, `normative_gold_eligible`, thông tin artifact/locator/source span, `source_content_hash` và `snapshot_id`.

**Bốn loại hard negative cần thống nhất:** Các hard negative chỉ được tạo sau khi khóa split và kho dữ liệu; phải là đơn vị thật trong corpus, không phải đoạn do mô hình tự sinh. `UNKNOWN` hoặc `CONFLICT` không được biến thành negative.

| Loại | Cách lấy | Vì sao dễ nhầm nhưng phải loại |
|---|---|---|
| `SEMANTIC` | Ứng viên đứng cao theo BM25 hoặc `BAAI/bge-m3`, nhưng nằm ngoài tập dương | Cùng chủ đề hoặc từ vựng nhưng không có căn cứ trực tiếp và không giải quyết ý định hỏi |
| `STRUCTURAL` | Khoản/Điểm cùng Điều, cùng cấp cha hoặc vùng cấu trúc lân cận | Gần về vị trí nhưng sai cấp, sai chủ thể, sai điều kiện hoặc chỉ là phần ngữ cảnh chưa đủ |
| `RELATIONAL` | Nút gần đường bằng chứng đã xác minh, cùng loại đích hoặc có cạnh khác vai trò | Có liên hệ trong đồ thị nhưng không nằm trên đường bằng chứng đầy đủ cần cho câu hỏi |
| `TEMPORAL` | Phiên bản cùng `provision_identity` hoặc gần ranh giới của một hành vi lập pháp | Có `Eligible=FALSE` tại ngày/khoảng hỏi và có khoảng hiệu lực đã xác minh |

Nếu một ứng viên có nhiều đặc tính, loại chính dùng thứ tự `TEMPORAL → RELATIONAL → STRUCTURAL → SEMANTIC`; các nhãn phụ vẫn được giữ. Chỉ đưa vào `training_examples` khi qua kiểm tra không phải dữ liệu dương thay thế, không hoàn thành đường bằng chứng và có căn cứ giải thích rõ.

**Domain cần giữ:** Phạm vi chính vẫn là `HDLD_LIFECYCLE`, `BHTN_TERMINATION` và `BHXH_HDLD`. Quy phạm trực tiếp thuộc ba cụm là tầng chính; quy phạm sửa đổi, chuyển tiếp, định nghĩa, quy định chi tiết, hướng dẫn hoặc dẫn chiếu trực tiếp là tầng hỗ trợ. Dữ liệu truy vấn, dữ liệu tổng hợp và dữ liệu ngoài chỉ là tầng phụ trợ. `UNKNOWN`, `CONFLICT`, đích chưa giải quyết và quan hệ thiếu source span không được dùng làm bằng chứng chuẩn tắc, dữ liệu vàng hoặc hard negative temporal.

**Các văn bản trọng tâm cần thống nhất:**

| Cụm | Văn bản trọng tâm theo đề cương |
|---|---|
| Vòng đời HĐLĐ | Bộ luật Lao động 2012, Bộ luật Lao động 2019, Nghị định 145/2020/NĐ-CP |
| BHTN | Luật Việc làm 2013, Luật Việc làm 2025, Nghị định 28/2015/NĐ-CP, Nghị định 61/2020/NĐ-CP, Thông tư 28/2015/TT-BLĐTBXH, Thông tư 15/2023/TT-BLĐTBXH, Nghị định 374/2025/NĐ-CP |
| BHXH gắn với HĐLĐ | Luật BHXH 2014, Luật BHXH 2024, Nghị định 115/2015/NĐ-CP, Nghị định 158/2025/NĐ-CP |

Danh sách trên là tập văn bản trọng tâm theo đề cương, không thay thế việc kiểm tra tệp thực tế trong ảnh chụp. Văn bản tiền nhiệm, văn bản hiện hành, văn bản hợp nhất và văn bản hướng dẫn phải giữ quan hệ cùng nguồn; văn bản hợp nhất là một tệp nguồn và quan hệ `CONSOLIDATES`, không tự tạo một quy phạm mới.

## 3. Pipeline offline theo 5 chặng

Trong phạm vi báo cáo này, phần đã hoàn thiện được xác nhận đến hết chặng 3. Chặng 4 và chặng 5 được trình bày để cho thấy nhóm đã triển khai thử những gì, kết quả đang ở đâu và vì sao chưa thể coi là hoàn thành.

### Chặng 1 — Chốt phạm vi, danh mục và tệp nguồn

**Đã làm:** Nhóm chốt ba cụm nghiên cứu, mốc dữ liệu `2026-09-04`, quy ước thư mục và cách ghi thông tin truy vết. `labor-law-build-catalog` tạo danh mục nguồn; `labor-law-acquire` tải và lưu tệp theo ảnh chụp, mã tệp, URL và checksum.

**Kết quả:**

- Danh mục gốc có 101 tệp; sau khi mở rộng theo hàng đợi quan hệ đã xác minh, danh mục đang dùng có 163 tệp cho 126 văn bản.
- Manifest chính thức dùng schema 3, trạng thái `SUCCEEDED`, mã băm danh mục bắt đầu bằng `10114...`.
- Cơ cấu nguồn gồm 126 tệp VBPL, 25 tệp Công báo điện tử, 10 tệp từ Cổng thông tin Chính phủ, 1 tệp nguồn dự phòng và 1 tệp Bộ Pháp điển.
- 163/163 tệp chuẩn trong manifest tồn tại và khớp SHA-256.

### Chặng 2 — Trích xuất, định danh và tách cấu trúc văn bản

**Đã làm:** `labor-law-extract-vbpl` đọc tệp nguồn chính thức và ghi các thông tin có vị trí trích dẫn. `labor-law-resolve-identity` đối chiếu số hiệu, loại văn bản, cơ quan, ngày ban hành, tiêu đề và bí danh. `labor-law-parse-structure` tách cây Phần/Chương/Mục/Điều/Khoản/Điểm; với văn bản thiếu toàn văn nhúng, quy trình kiểm tra PDF đi kèm đã được liên kết rõ ràng.

**Kết quả:**

- Trích xuất được 952 bản ghi thông tin nguồn, 1.138 bản ghi quan hệ và 130 bản ghi tệp đính kèm.
- Định danh được 126 văn bản, tạo 126 bí danh ngoài và phát hiện 0 xung đột định danh; 37 trường hợp vẫn được giữ là ứng viên bí danh tĩnh.
- Tạo 34.488 nút cấu trúc; 124/126 văn bản đã được phân tích.
- 121 văn bản có toàn văn nhúng; 5 văn bản dùng PDF đi kèm; 2 văn bản `07/2003/TT-BLĐTBXH` và `02/2001/TT-BLĐTBXH` còn `NO_STRUCTURE`.

### Chặng 3 — Tạo ứng viên, giải quyết đích và thẩm định

**Đã làm:** Từ thông tin quan hệ và cấu trúc, pipeline tạo các ứng viên `AMEND`, `ADD`, `REPEAL`, `REPLACE`, ứng viên mốc hiệu lực, đích văn bản và đích quy phạm. Các ứng viên được đưa qua cổng kiểm tra bằng chứng; thiếu đoạn trích nguồn hoặc thiếu đích trực tiếp thì giữ nguyên trạng thái chưa chắc chắn.

**Kết quả:**

- Có 659 ứng viên hành vi lập pháp: 437 `AMEND`, 82 `ADD`, 111 `REPEAL` và 29 `REPLACE`.
- Có 99 ứng viên mốc hiệu lực.
- Trong 1.138 quan hệ ban đầu, 638 đích đã giải quyết được và 500 đích chưa giải quyết được.
- 167 ứng viên hành vi khớp duy nhất theo số hiệu; 334 chưa có số hiệu đích chính xác; 55 số hiệu đích chưa có trong ảnh chụp; 4 trường hợp có nhiều khả năng khớp.
- Ở cấp quy phạm, 71 đích khớp duy nhất; 54 đích còn chưa rõ hoặc chưa khớp.
- Hàng đợi thẩm định có 166 mục: 152 `VERIFIED`, 8 `REJECTED`, 6 `NEEDS_SOURCE`.
- Trong 6 mục `NEEDS_SOURCE`, 1 mục thiếu đích trực tiếp và 5 mục có ngày hiệu lực không xuất hiện trực tiếp trong đoạn nguồn.

### Chặng 4 — Tái dựng phiên bản, hiệu lực, phạm vi và quan hệ pháp lý — CHƯA HOÀN THIỆN

**Đã triển khai bước đầu:** `temporal/reconstruct.py` dựng thử định danh quy phạm, phiên bản và khoảng hiệu lực từ cấu trúc cùng các quyết định của chặng 3. `transitions.py` và `promotion.py` kiểm tra thử các chuyển tiếp. Sau đó `domain_scope.py`, `domain_relations.py`, `domain_boundary.py` và `relation_intervals.py` phân loại thử phạm vi ba cụm, quan hệ nội bộ/vùng biên và khoảng thời gian của quan hệ.

**Kết quả trung gian:**

- Tạo 34.488 định danh quy phạm, 33.365 phiên bản quy phạm, 33.365 khoảng hiệu lực thô và 4.184 ứng viên phiên bản ghép.
- Ở mức kết quả trung gian, đã ghi nhận 17 phiên bản quy phạm, 36 khoảng hiệu lực và 19 hành vi/cạnh đồ thị.
- Có 11 chuyển tiếp đủ điều kiện thuộc phạm vi lao động, 3 chuyển tiếp được rà soát là ngoài phạm vi và 5 chuyển tiếp chưa đủ đường nguồn để kết luận; 87 ứng viên chuyển tiếp bị chặn.
- Trong 34.488 nút, có 5.191 quy phạm thuộc ba cụm, 3.800 quy phạm ngoài phạm vi và 25.497 quy phạm còn `UNKNOWN`.
- Có 945 quyết định quan hệ trong phạm vi; 428 được xác minh theo nguồn, 517 còn `UNREVIEWED`. Rà soát khoảng thời gian của quan hệ còn 131 mục.
- Các nhóm 131 mục còn lại có chồng lấp: một số cần đi qua đường hành vi lập pháp, một số cần gắn với hành vi đã xác minh, một số thiếu phiên bản nguồn hoặc thiếu mốc bắt đầu/kết thúc.

**Đánh giá:** Chặng 4 mới chứng minh được cách dựng các lớp dữ liệu pháp lý và phát hiện các điểm thiếu bằng chứng; chưa khép được đường bằng chứng. `normative_domain_relations.jsonl` hiện chỉ có 1 dòng và vẫn ở trạng thái đóng thời gian chưa đầy đủ; chưa được dùng làm dữ liệu vàng. Vì vậy, chặng 4 chưa được tính là hoàn thành.

### Chặng 5 — Tạo đơn vị truy xuất và đối soát toàn chuỗi — CHƯA HOÀN THIỆN

**Đã triển khai bước đầu:** `chunking/logical_units.py` đã có mã nguồn và kiểm thử tích hợp. Bước cuối `labor-law-check-reconciliation` đã có cơ chế kiểm tra mã băm danh mục, checksum, cấu trúc, đích quan hệ, bằng chứng nguồn, khoảng hiệu lực, phạm vi và quan hệ trước khi cho phép tạo ảnh chụp chuẩn tắc.

**Kết quả trung gian:**

- Lần chạy đơn vị truy xuất gần nhất có 17 đơn vị được giữ lại: 10 đơn vị hành vi lập pháp và 7 đơn vị phiên bản quy phạm; 4 đơn vị bị loại vì `EXCLUDED_TEMPORAL_UNKNOWN`.
- Lần chạy này mang mã băm danh mục `ddd5...`, không khớp danh mục mở rộng hiện tại `10114...`; vì vậy chưa được xem là đơn vị truy xuất của ảnh chụp hiện hành.
- Cổng đối soát hiện trả:

  ```
  status                  = BLOCKED_FOR_RECONCILIATION
  normative_snapshot      = NOT_READY
  normative_gold_eligible = false
  ```

**Các nhóm điểm chặn chính:** Cổng đang ghi nhận 18 nhóm điểm chặn, tập trung vào 7 thiếu cấu trúc/toàn văn, 500 đích quan hệ chưa giải quyết, 54 đích quy phạm chưa rõ, 6 mục thiếu nguồn trực tiếp, các mốc hiệu lực `UNKNOWN`, 1.138 quan hệ mới dừng ở ứng viên, 25.497 quy phạm chưa chốt phạm vi, 517 quan hệ chưa rà soát và 131 quan hệ chưa khép thời gian. Các số lượng này có thể chồng lấp giữa các nhóm, không cộng lại thành một tổng số lỗi độc lập.

**Đánh giá:** Cổng đối soát đã chứng minh được cơ chế chặn an toàn: thiếu căn cứ thì giữ `UNKNOWN` hoặc đưa vào hàng đợi, không tự biến thành khoảng hiệu lực mở và không đưa vào dữ liệu vàng. Tuy nhiên, đơn vị truy xuất hiện chưa chạy theo mã băm danh mục mở rộng và cổng vẫn `BLOCKED_FOR_RECONCILIATION`; vì vậy chặng 5 chưa hoàn thành.

## 4. Đối chiếu với kế hoạch tuần 1 và tuần 2

| Giai đoạn | Kế hoạch | Đã thực hiện và kết quả | Đánh giá |
|---|---|---|---|
| Tuần 1, 21–27/08 | Chốt phạm vi, mốc dữ liệu, danh mục, tệp nguồn, checksum, môi trường và tiêu chí nghiệm thu | Đã chốt ba cụm, tạo catalog/manifest, lưu tệp nguồn theo ảnh chụp và checksum; môi trường cùng các lệnh chính đã chạy được | **Đạt phần nền tảng**; độ phủ nguồn chưa khép |
| Tuần 2, 28/08–03/09, chốt lần chạy ngày 04/09 | Chạy thử việc trích xuất, định danh, cấu trúc, quan hệ và lập hàng đợi rà soát | Đã hoàn thiện phần triển khai đến chặng 3; kết quả kiểm tra hiện tại trên danh mục mở rộng là 126 văn bản, 34.488 nút, 659 ứng viên hành vi, 99 ứng viên hiệu lực và 166 mục thẩm định | **Đạt phần triển khai đến chặng 3**; chặng 4–5 chưa nghiệm thu |
| Sau mốc chốt đến 07/09 | Không thuộc mục tiêu nghiệm thu tuần 2; chỉ xử lý tiếp các điểm phát hiện trong rà soát | Mở rộng danh mục từ 101 lên 163 tệp, chạy lại nhiều chặng theo mã băm `10114...`, kiểm tra lại các điểm chặn và chuỗi truy nguyên | **Có tiến triển**, nhưng chưa đồng bộ độ phủ nguồn, gói rà soát và đơn vị truy xuất |

### Cách triển khai thực tế

Mỗi chặng là một lệnh Python riêng, nhận dữ liệu và checksum của chặng trước, ghi kết quả vào thư mục theo ảnh chụp `2026-09-04`, đồng thời tạo `run.json` gồm trạng thái, mã lần chạy, mã băm đầu vào, mã băm đầu ra và các bộ đếm. Luồng tổng quát là:

```
tệp nguồn
→ danh mục và manifest
→ thông tin nguồn, quan hệ
→ định danh văn bản
→ cây cấu trúc Điều/Khoản/Điểm
→ ứng viên hành vi, hiệu lực, quan hệ
→ giải quyết đích và thẩm định
→ phiên bản, khoảng hiệu lực, chuyển tiếp
→ phạm vi và quan hệ theo thời gian
→ đơn vị truy xuất
→ cổng đối soát
```

Khi thiếu đoạn trích, đích, mốc thời gian hoặc có xung đột, pipeline không tự đoán. Kết quả được giữ ở `UNKNOWN`, `NEEDS_SOURCE`, `UNRESOLVED` hoặc đưa vào hàng đợi rà soát.

## 5. Mức độ hoàn thành và việc cần làm tiếp

### Đã làm được

- Có nền tảng thu thập nguồn, manifest, checksum và thông tin truy vết.
- Đã hoàn thiện phần triển khai đến hết chặng 3: trích xuất, định danh, phân tích cấu trúc, tạo ứng viên, giải quyết đích và thẩm định.
- Có khung cổng đối soát theo cơ chế chặn khi thiếu bằng chứng (`fail-closed`).
- Có kiểm thử tự động và kết quả chạy trung gian cho ảnh chụp `2026-09-04`.

### Đang xử lý

- Hoàn thiện chặng 4: khép phiên bản, khoảng hiệu lực, chuyển tiếp, phạm vi và quan hệ pháp lý; các kết quả hiện có mới là kết quả trung gian.
- Hoàn thiện chặng 5: tạo lại đơn vị truy xuất theo đúng danh mục mở rộng và đưa toàn bộ chuỗi qua cổng đối soát.
- Tạo lại báo cáo độ phủ nguồn theo danh mục mở rộng.
- Xử lý 6 mục `NEEDS_SOURCE` và 500 đích quan hệ chưa giải quyết nếu tìm được nguồn chính thức trực tiếp.
- Bổ sung hoặc xác nhận cấu trúc cho 7 trường hợp còn thiếu.
- Tạo lại gói rà soát theo mã băm danh mục `10114...` trước khi rà soát 517 quan hệ trong phạm vi và 131 quan hệ theo thời gian.
- Chạy lại đơn vị truy xuất sau khi các chặng hạ nguồn cùng dùng một mã băm danh mục.
- Chỉ đóng ảnh chụp chuẩn tắc sau khi cổng đối soát đạt.

### Chưa triển khai

- `indexing`, `retrieval`, `generation`, `evaluation`, `api` và `config` vận hành.
- B0, C1, P1, benchmark, chia tập cố định, hard negative và contrastive fine-tuning.
- Bộ sinh, bộ dựng trích dẫn, bộ kiểm tra câu trả lời, API, 12 ablation và 6 perturbation.

Do các hạng mục trên chưa có mã nguồn và chưa chạy, hiện chưa thể báo cáo điểm retrieval, độ đúng câu trả lời, độ đúng trích dẫn hoặc so sánh B0–C1–P1.
