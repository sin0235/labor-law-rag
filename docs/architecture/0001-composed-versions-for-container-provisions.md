# ADR-0001: Phiên bản tổng hợp cho node quy phạm dạng container

- Trạng thái: ĐỀ XUẤT
- Ngày: 2026-08-10
- Ảnh chứng: reconstruction `2026-08-04-v8`, transitions `2026-08-04-v11`

## Bối cảnh

`BLOCKED_BASE_VERSION_MISSING_OR_MULTIPLE` là blocker chain đơn lẻ lớn nhất:
**7.487 / 29.060 ứng viên chuyển tiếp (25,8%)**. Trước đây blocker này chưa được
truy nguyên, và tên của nó gợi ý hai nguyên nhân khả dĩ: thiếu base version,
hoặc có nhiều base version.

Đọc code cho thấy nhánh "nhiều" là **không thể xảy ra**:

1. `reconstruct._provision_id()` là `_stable_id("provision", node_candidate_id)`,
   nên ánh xạ node → provision là đơn ánh.
2. `reconstruct.reconstruct()` duyệt `structure_candidates.jsonl` đúng một lần và
   ghi **tối đa một** dòng vào `provision_versions.jsonl` cho mỗi node.
3. Nếu `node.direct_content` rỗng, vòng lặp `continue` và **không ghi version nào**;
   node chỉ được đếm vào `provision_identities_without_direct_content`.
4. Trong `transitions.build_transition_candidates()`, `base_versions[provision_id]`
   được nạp từ chính file đó, nên độ dài luôn là 0 hoặc 1.

Do đó `len(versions) != 1` tương đương chính xác với `len(versions) == 0`, tức là:

> **Node quy phạm bị nhắm tới không có `direct_content` riêng.**

Đây là node dạng container — điển hình là một `Điều` mà toàn bộ nội dung nằm ở các
`khoản`/`điểm` con, hoặc một tiêu đề chương/mục. Ảnh chụp reconstruction v8 xác nhận
quy mô: **236.140 / 2.038.193 provision identity (11,6%) không có `direct_content`**,
và chỉ 1.802.053 node sinh ra được version.

Điều này cũng giải thích `TARGET_HAS_CHILDREN_REQUIRES_STRUCTURAL_REPARSE` (5.758).
Hai blocker lớn nhất của tầng chuyển tiếp là **cùng một hiện tượng** nhìn từ hai phía:
phía content thấy "target có node con", phía chain thấy "target không có base version".
Tổng cộng khoảng **14.000 ứng viên** phụ thuộc vào một quyết định thiết kế duy nhất.

## Quyết định

Cho phép `reconstruct` sinh **phiên bản tổng hợp** cho node container:

- Khi `direct_content` rỗng nhưng node có hậu duệ mang nội dung, ghép nội dung của
  các hậu duệ theo `node_order` theo thứ tự duyệt trước (pre-order).
- Ghi version với `version_kind: "SOURCE_COMPOSED_FROM_DESCENDANTS_CANDIDATE"`,
  **tách bạch** với `SOURCE_SNAPSHOT_CANDIDATE` hiện có.
- Bổ sung provenance bắt buộc: `composed_from_provision_ids` (theo đúng thứ tự ghép)
  và `composed_descendant_count`.
- `content_hash` tính trên văn bản đã ghép; `source_content_sha256` giữ nguyên của
  artifact gốc để gate đối chiếu không bị phá vỡ.
- Version tổng hợp **không** đủ tư cách gold: giữ `normative_gold_eligible: false`.

Nguyên tắc fail-closed được giữ nguyên: không suy diễn nội dung mới, chỉ ghép lại
văn bản đã được parse từ cùng một artifact đã xác minh checksum.

## Hệ quả

Tích cực:

- Mọi node container có base version → gỡ toàn bộ 7.487 `BLOCKED_BASE_VERSION_MISSING_OR_MULTIPLE`
  khỏi nhánh chặn (chúng sẽ chuyển sang trạng thái chain thật, có thể ready hoặc
  chặn vì lý do khác).
- Cung cấp vật liệu để xử lý 5.758 `TARGET_HAS_CHILDREN_REQUIRES_STRUCTURAL_REPARSE`
  mà không cần viết lại structural parser.
- Sửa cả tên blocker gây hiểu nhầm: nhánh `MULTIPLE` nên bị loại bỏ hoặc chuyển
  thành assertion, vì nó không thể đạt tới.

Chi phí và rủi ro:

- `provision_versions.jsonl` (1,83 GB) và `effectivity_intervals.jsonl` (837 MB) sẽ
  tăng đáng kể do văn bản bị lưu lặp ở cả cha lẫn con. Cần đo trước khi chạy toàn bộ.
- Toàn bộ checksum hạ nguồn bị vô hiệu → bắt buộc chạy lại chuỗi từ `reconstruct`
  trở đi và cấp version run mới cho mọi stage.
- File review thủ công hiện có (`configs/reconciliation/*.json`) tham chiếu
  `source_version_content_hash`; các hash này sẽ đổi cho node container.
- `reconstruct` hiện duyệt một lần theo dòng. Việc ghép hậu duệ cần cây con, nên
  phải chuyển sang hai lượt hoặc dùng chỉ mục trên đĩa (`_disk_jsonl_index`) để
  tránh giữ 2 triệu node trong RAM.

## Phương án đã cân nhắc

- **Viết lại structural parser để node cha giữ luôn nội dung con.** Bị loại: rủi ro
  hồi quy trên toàn bộ 19.274 văn bản đã parse, trong khi lợi ích tương đương.
- **Ghép tại tầng `transitions` thay vì `reconstruct`.** Bị loại: base version là
  khái niệm thuộc ảnh chụp reconstruction; ghép ở hạ nguồn sẽ khiến hai stage bất đồng
  về việc một provision có version hay không.
- **Bỏ qua node container.** Bị loại: đây chính là các `Điều` mà văn bản sửa đổi nhắm
  tới nhiều nhất.

## Bước xác minh

1. Đo kích thước đầu ra tăng thêm trên một tập mẫu trước khi chạy toàn bộ.
2. So sánh `counts` của transitions với baseline `2026-08-04-v11` (bảng dưới) trên
   cùng bộ input checksum, giống cách đã làm cho `_assembled_direct_content`.

| Chỉ số baseline v11 | Giá trị |
| --- | --- |
| `chain_status:BLOCKED_BASE_VERSION_MISSING_OR_MULTIPLE` | 7.487 |
| `content_status:TARGET_HAS_CHILDREN_REQUIRES_STRUCTURAL_REPARSE` | 5.758 |
| `chain_status:CHAIN_READY_REPLACEMENT` | 3.399 |
| `chain_status:CHAIN_READY_REPEAL` | 542 |

## Bổ sung sau khi chạy thử E2E (2026-08-10)

Bản ADR đầu tiên giả định sai rằng chỉ cần có phiên bản nền tổng hợp là gỡ được
`BLOCKED_BASE_VERSION_MISSING_OR_MULTIPLE`. Chạy thử đầu – cuối cho thấy không phải:
trạng thái nội dung được quyết định **trước** trạng thái chuỗi, nên các sự kiện đó
đơn giản chuyển sang `BLOCKED_UNSUPPORTED_EVENT` với lý do
`TARGET_HAS_CHILDREN_REQUIRES_STRUCTURAL_REPARSE`, lợi ích ròng gần bằng không.

Hai điều chỉnh bắt buộc đi kèm:

1. **Gỡ hai rào nội dung, nhưng có điều kiện.**
   `TARGET_HAS_CHILDREN_REQUIRES_STRUCTURAL_REPARSE` và
   `ARTICLE_REQUIRES_STRUCTURAL_REPARSE` chỉ được bỏ khi provision đích có đúng một
   phiên bản nền và phiên bản đó thuộc loại tổng hợp. Khi phiên bản nền chỉ là
   `direct_content` của node cha (ví dụ khoản có câu dẫn riêng rồi mới tới các điểm),
   các node con vẫn nằm ngoài phạm vi và rào được giữ nguyên.

2. **Văn bản tổng hợp của Điều phải kèm tiêu đề.**
   Trích dẫn thay thế toàn điều luôn bắt đầu bằng `Điều N. <tiêu đề>`. Nếu văn bản
   tổng hợp chỉ gồm hậu duệ thì hai bên không cùng thang đo và
   `CHAIN_NO_CONTENT_CHANGE` sẽ không bao giờ kích hoạt được. Vì vậy ARTICLE được
   tổng hợp kèm `heading_text`, còn CLAUSE/POINT thì không – đúng với việc nhánh thay
   thế khoản/điểm đã cắt bỏ nhãn đầu dòng.

Rủi ro phải canh: **không bao giờ** tổng hợp cho node đã có `direct_content` riêng.
Làm vậy sẽ tạo hai phiên bản cho cùng một provision, khiến nhánh `MULTIPLE` lần đầu
tiên trở nên khả thi và chặn toàn bộ chuỗi. Đã có test hồi quy cho ràng buộc này.

Chỉ số đo lường mới: `composed_base_version_unlocked` trong `run.json` của transitions.
