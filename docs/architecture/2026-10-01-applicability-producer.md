# Producer Applicability theo policy và metadata chính thức

## Trạng thái

Đặc tả triển khai cho C1. Policy là tùy chọn cho temporal ordinary thông thường; policy đã review
điều khiển predicate theo case facts và các nhánh transition.

## Quyết định

`temporal.applicability.produce_applicability` tạo `applicability_decisions` theo từng cặp
`issue_id`–`source_entity_id` để `temporal.eligibility.materialize_eligibility` kiểm tra trước
scoring. Khi có policy, producer áp dụng predicate theo case facts và nhánh transition đã review.
Khi không có policy, ordinary vẫn có thể được quyết định từ interval provision đã xác minh hoặc
metadata trạng thái chính thức tại đúng ngày điểm; thiếu policy tự nó không chặn ordinary. Receipt
bind namespace `expand`, snapshot cutoff, hash QueryPlan và hash logical units; producer trả hash
canonical policy (nếu có) cùng trace quyết định để audit, không tạo hoặc sửa metadata reviewer.

Interval đã xác minh là căn cứ mặc định cho query ordinary và `HISTORY`: ngày điểm được xét theo
`[valid_from, valid_to)`, còn query lịch sử xét overlap với interval. Khi `valid_to=UNKNOWN`,
metadata “Còn hiệu lực” chỉ có thể hỗ trợ ordinary tại một ngày điểm, không chứng minh interval mở
hoặc lịch sử. Căn cứ metadata phải gắn `role=NORMATIVE_DOCUMENT`, `bound_scope=DOCUMENT`,
`ordinary_metadata_blocked=false`, đúng canonical `document_id`, có source locator và SHA-256 riêng
cho artifact assertion, và interval target không được `CONFLICT`. Cửa sổ điểm gồm cả hai đầu:

```text
max(valid_from, DATE(data.updatedDate)) <= legal_as_of <= min(DATE(observed_at), snapshot_cutoff)
```

Artifact status có thể khác artifact chứa nội dung provision (ví dụ PDF), nhưng phải được bind riêng
bằng canonical document identity, locator và checksum nguồn tương ứng. `data.updatedDate` là mốc
revision nguồn suy luận từ field metadata để giới hạn cửa sổ status point-in-time; nó không chứng
minh status pháp lý bắt đầu từ ngày đó, không phải ngày hiệu lực và không phải `retrieved_at`. Biên
kết thúc version đã xác minh luôn thắng trạng thái cấp văn bản “Còn hiệu lực”. Assertion chính thức
mâu thuẫn trong cùng canonical document/scope không được tự chọn; giữ decision ở `UNKNOWN`.
“Hết hiệu lực toàn bộ” chỉ cho kết luận âm tại ngày điểm đủ căn cứ, không tạo `valid_to` giả. “Hết
hiệu lực một phần” không loại toàn văn bản/provision nếu chưa có liên kết xác định tới provision bị
ảnh hưởng. Conflict hoặc thiếu proof giữ decision ở `UNKNOWN`. Policy tường minh điều khiển
predicate/transition và không bị metadata fallback bỏ qua.

Khi cung cấp policy, policy khai báo coverage theo ngày, trạng thái rà soát transition, điều kiện
ordinary, các nhánh transition có cửa sổ áp dụng riêng, reviewer, thời điểm review và source proofs.
Mỗi nhánh transition gắn một `PROVISION_VERSION` đã xác minh, có provenance khớp artifact, locator
và content hash. Cửa sổ nhánh dùng hai đầu bao gồm; nhánh ngoài cửa sổ không đọc case facts. Không
lọc rule version theo `Active`: policy đã review quyết định khoảng áp dụng, còn source identity,
provenance và cờ eligibility tường minh vẫn phải hợp lệ.

## Hợp đồng đầu vào

API nhận `produce_applicability(query_plan, units, applicability_rules, *, snapshot_cutoff,
units_sha256)` và trả đúng ba trường: `receipt`, `rules_sha256` và `evaluations`. `receipt` là
envelope decision đã bind hash mà consumer dùng; `rules_sha256` là hash canonical của envelope
policy hoặc `null` nếu không có policy; `evaluations` ghi kết quả audit theo policy–issue–version.

Envelope `applicability_rules` có đúng các trường `schema_version=1`, `namespace="expand"`,
`snapshot_cutoff`, `logical_units_sha256` và `policies[]`. Hash logical units và snapshot phải
khớp với lần chạy. Mỗi policy có đúng `policy_id`, `source_entity_id`, `verification_status`,
`reviewer`, `decided_at`, `coverage`, `ordinary_conditions`, `transitions` và `source_spans`.
Hiện tại mỗi target `source_entity_id` chỉ được có một policy; `policy_id` cũng phải duy nhất.
`verification_status` nhận `VERIFIED`, `CANDIDATE`, `UNKNOWN`, `CONFLICT` hoặc `REJECTED`;
chỉ `VERIFIED` mới cho phép quyết định dứt khoát. `decided_at` phải là timestamp ISO có timezone.

`coverage` bắt buộc có `start`, `end` và `transition_review`, có thể thêm
`effectivity_review="VERIFIED_QUERY_WINDOW"`. Ngày đầu/cuối bao gồm cả ngày đó và coverage phải
nằm trong snapshot. `transition_review` nhận `COMPLETE`, `UNKNOWN` hoặc `CONFLICT`; hai trạng thái
cuối giữ quyết định từ policy ở `UNKNOWN`. Đây là đánh giá mức đầy đủ của nhánh transition, không
chứng nhận hiệu lực liên tục của version. `effectivity_review` là claim riêng của người review rằng
đúng `source_entity_id` có hiệu lực trên toàn cửa sổ hữu hạn đã nêu. Đây là đường tùy chọn cho query
nằm trọn trong cửa sổ khi interval chưa đủ; không phải điều kiện chung cho ordinary và không phải
đường duy nhất cho `HISTORY`, vì interval đã xác minh vẫn cho phép xét overlap. Metadata “Còn hiệu
lực” chỉ có thể hỗ trợ ordinary tại ngày điểm theo cửa sổ nguồn ở trên; không suy ra claim window
từ trạng thái cấp văn bản. Claim window cần `transition_review=COMPLETE`, ngày bắt đầu coverage
không sớm hơn `valid_from` đã biết, interval không `CONFLICT`, và source proof của chính target
version. Nó không áp dụng cho version có biên cuối đã biết, query ngoài coverage, role nguồn không
chuẩn tắc, hoặc explicit disable upstream. Policy có thể không có điều kiện hay nhánh transition;
danh sách rỗng nghĩa là không thêm điều kiện loại trừ.

Khi policy `VERIFIED` tạo quyết định `TRUE` ordinary hoặc `HISTORY` trong cửa sổ trên, receipt có
thể mang thêm `reviewed_coverage` gồm `policy_id`, `reviewer`, `decided_at`, `start`, `end`,
`transition_review` và `effectivity_review`. Các decision legacy vẫn dùng schema cũ. Consumer
kiểm tra timestamp, khoảng ngày hữu hạn không vượt snapshot, hash QueryPlan/logical units và source
proof bind đúng target; ordinary cần ngày truy vấn nằm trong cửa sổ, HISTORY cần toàn bộ query
interval nằm trong cửa sổ. Biên interval gốc vẫn giữ `UNKNOWN`; receipt không đổi interval thành
`OPEN_ENDED_VERIFIED`. Transition với biên cuối `UNKNOWN` vẫn giữ `UNKNOWN`.

Predicate có đúng `fact_type`, `value_type`, `operator` và `value`. `value_type` là `DATE`,
`NUMBER`, `STRING` hoặc `BOOLEAN`; `operator` là `EQ`, `IN`, `LT`, `LE`, `GT` hoặc `GE`. `IN`
nhận list không rỗng gồm các giá trị cùng kiểu. `STRING` và `BOOLEAN` chỉ hỗ trợ `EQ`/`IN`;
`DATE` phải là ngày ISO hợp lệ và `NUMBER` phải hữu hạn, không nhận boolean. Mỗi nhánh trong
`transitions[]` có đúng `rule_version_id`, `outcome`, `legal_interval` và `conditions`; outcome
nhận `APPLY` hoặc `EXCLUDE`, còn hai đầu `legal_interval` bao gồm ngày đó, nằm trong coverage.

Mỗi phần tử `source_spans[]` dùng schema proof của consumer: `source_entity_id`, `artifact_id`,
`artifact_sha256`, `source_locator`, `source_content_hash`, cùng `source_span` tùy chọn có đúng
`start`, `end`, `text`. Danh sách proof phải bind target và mọi rule version được tham chiếu; các
proof phải khớp provenance của logical unit. Thiếu policy tự nó không phải lý do chặn ordinary;
producer không tự suy ra rằng mọi điều kiện pháp lý đã được mô hình hóa khi policy vắng mặt. Temporal
bound, official metadata point proof, applicability evidence, hoặc predicate/transition đã khai báo
nhưng chưa được verify mà còn unresolved vẫn giữ decision ở `UNKNOWN`. Schema sai, hash sai, ID
target/rule không tồn tại hoặc proof khai báo nhưng không khớp provenance ném `ApplicabilityError`.

Ví dụ dưới đây chỉ minh họa envelope, chưa phải policy đã review để nạp vào corpus:

```json
{
  "schema_version": 1,
  "namespace": "expand",
  "snapshot_cutoff": "2026-09-04",
  "logical_units_sha256": "<sha256-logical-units>",
  "policies": [
    {
      "policy_id": "<reviewed-policy-id>",
      "source_entity_id": "<provision-version-id>",
      "verification_status": "VERIFIED",
      "reviewer": "<human-reviewer>",
      "decided_at": "2026-10-01T12:00:00+07:00",
      "coverage": {
        "start": "2020-01-01",
        "end": "2026-09-04",
        "transition_review": "COMPLETE",
        "effectivity_review": "VERIFIED_QUERY_WINDOW"
      },
      "ordinary_conditions": [],
      "transitions": [],
      "source_spans": [
        {
          "source_entity_id": "<provision-version-id>",
          "artifact_id": "<artifact-id>",
          "artifact_sha256": "<artifact-sha256>",
          "source_locator": "<source-locator>",
          "source_content_hash": "<source-content-hash>"
        }
      ]
    }
  ]
}
```

Predicate chỉ đọc fact IDs được gắn vào issue hiện tại. Một predicate thiếu fact hoặc có giá trị
không đúng kiểu trả `UNKNOWN`; nhiều giá trị cùng kiểu mâu thuẫn cũng trả `UNKNOWN`. Điều kiện
trong một danh sách được kết hợp bằng AND ba trị, trong đó `FALSE` thắng `UNKNOWN`. Nếu có bất kỳ
nhánh chuyển tiếp nào `UNKNOWN`, toàn quyết định chuyển tiếp là `UNKNOWN`; các nhánh `APPLY` và
`EXCLUDE` cùng đúng tạo `UNKNOWN/TRANSITION_CONFLICT`. Khi không có nhánh chuyển tiếp đúng, điều
kiện thông thường kết hợp với khoảng hiệu lực nửa mở. `HISTORY` chỉ dùng giao khoảng với interval
đã xác minh, không áp điều kiện sự kiện thông thường.

## Ranh giới bằng chứng

Producer không đọc văn bản để diễn giải pháp luật, không sinh policy từ nhãn offline hoặc cờ
eligibility, không tạo record review, không mở rộng hiệu lực version và không dùng LLM hay regex
để chọn nhánh pháp lý. Policy review chịu trách nhiệm cho predicate/transition; metadata chính thức
chỉ cấp chứng cứ trạng thái tại một ngày điểm qua provenance/hash và các kiểm tra scope ở trên.
Không yêu cầu blanket manual review hay normative certificate cho mỗi ordinary query; thiếu
artifact/proof, time/fact cần thiết, coverage áp dụng hoặc có conflict vẫn giữ decision ở `UNKNOWN`.
Kiểm tra hash xác nhận binding và mốc revision, không tự chứng nhận nội dung pháp lý hay làm mất
xung đột.

## Hệ quả

`TRUE` và `FALSE` có thể đến từ interval đã xác minh, metadata chính thức đủ điều kiện tại ngày điểm,
hoặc policy verified cho predicate/transition; consumer vẫn tái kiểm tra receipt và materialize mask
theo issue. Producer không thay thế temporal eligibility gate, không biến `UNKNOWN`/`CONFLICT`
thành interval open-ended và không cấp normative certificate. Test dùng fixture tổng hợp để kiểm tra
hợp đồng, không tạo policy Applicability cho corpus active.
