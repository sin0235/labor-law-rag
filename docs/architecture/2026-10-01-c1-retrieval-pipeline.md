# C1 seed retrieval pipeline

Phạm vi triển khai ngày 01/10/2026: QueryPlan → applicability/temporal eligibility →
exact-reference, BM25 và dense → weighted RRF → reranker cố định. Kết quả dừng ở ranked logical
candidates (`end_stage=RERANKER`). Đây là một phần của C1; chưa phải luồng C1 đầy đủ theo proposal.

## Đầu vào và ranh giới

Pipeline chỉ nạp bundle provision-level `expand` có `status=SUCCEEDED`, snapshot `2026-09-04`, đủ
metadata/exact, sparse BM25 và dense. Loader kiểm tra `provision_manifest.json`, input/output
checksums, `run.json`, catalog, model revision, dense vector/window counts và row/vector mappings.
Các row trong metadata phải giữ cùng thứ tự với logical units. Bundle `PREPARED`, index B0 hoặc
lineage không khớp đều bị từ chối. Pipeline chỉ đọc bundle, không dựng lại hay sửa index.

`temporal.applicability.produce_applicability` tạo receipt từ interval provision đã xác minh,
metadata trạng thái chính thức tại ngày điểm, và policy khi policy được cung cấp để điều khiển
predicate theo case facts hoặc transition; consumer `temporal.eligibility.materialize_eligibility`
kiểm tra receipt trước scoring. Producer không tự xác định rằng query đã bao phủ mọi điều kiện pháp lý.
Rules envelope có `schema_version=1`, `namespace=expand`, `snapshot_cutoff`,
`logical_units_sha256` và `policies`. Nếu có policy, mỗi policy bind `policy_id`, `source_entity_id`, trạng thái
review, người review, thời điểm quyết định, coverage interval/review state, điều kiện ordinary,
transition branches và source proofs. Policy tùy chọn cho ordinary theo ngày; thiếu policy không tự
đẩy unit vào `UNKNOWN` nếu interval hoặc official point metadata đủ căn cứ.

Receipt do producer tạo có `schema_version=1`,
`namespace=expand`, `snapshot_cutoff`, `query_plan_sha256`, `logical_units_sha256` và các quyết định
theo cặp issue–`source_entity_id`. Mỗi quyết định phải bind `time_basis`, case facts, rule-version
IDs và source-span provenance. Chỉ row `PROVISION_VERSION` có kết quả `TRUE` đi vào retrieval mask.
Interval đã xác minh quyết định ordinary point và `HISTORY` overlap mặc định; metadata “Còn hiệu
lực” có thể quyết định ordinary tại một ngày điểm khi `valid_to=UNKNOWN` và mọi kiểm tra
source-window, scope, identity, locator, checksum và provenance đạt. Thiếu policy tự nó không phải
blocker chung cho ordinary; producer không tự phát hiện đầy đủ các điều kiện pháp lý chưa được mô hình
hóa. Các predicate/transition có khai báo nhưng chưa được xác định vẫn ở `UNKNOWN`. Có thể
truyền receipt review trực tiếp qua `applicability_decisions` thay cho rules; hai dạng input loại trừ
nhau. Pipeline không dùng cờ `normative_retrieval_eligible` của unit để thay receipt và không diễn
giải nội dung pháp luật.

Producer chỉ thực thi các predicate đã được review; nó không tự trích quy tắc, chấm semantic
applicability hay chứng nhận corpus. Predicate thiếu/không rõ hoặc transition đã khai báo nhưng
chưa được xác định vẫn cho `UNKNOWN`; thiếu policy tự nó không phải lý do chặn ordinary và producer
không tự suy ra rằng mọi điều kiện pháp lý đã được mô hình hóa khi policy vắng mặt. Metadata point
chỉ được dùng cho ordinary khi status assertion từ nguồn chính thức có artifact SHA và locator riêng, bind cùng canonical `document_id`, có
`role=NORMATIVE_DOCUMENT`, `bound_scope=DOCUMENT`, `ordinary_metadata_blocked=false`, interval không
`CONFLICT`, và query nằm trong cửa sổ bao gồm hai đầu:

```text
max(valid_from, DATE(data.updatedDate)) <= legal_as_of <= min(DATE(observed_at), snapshot_cutoff)
```

`data.updatedDate` là mốc revision nguồn suy luận từ field metadata để giới hạn cửa sổ status
point-in-time; nó không chứng minh status pháp lý bắt đầu từ ngày đó, không phải ngày hiệu lực;
`retrieved_at` vẫn là thời điểm tải. Metadata status có thể nằm ở artifact khác với artifact nội dung
PDF, miễn checksum, locator và canonical document identity được bind riêng. Biên kết thúc provision
đã xác minh thắng status cấp văn bản. Assertion chính thức mâu thuẫn trong cùng canonical
document/scope không được tự chọn, và “Hết hiệu lực một phần” không loại toàn văn bản/provision nếu
chưa có liên kết xác định tới provision bị ảnh hưởng; giữ kết quả `UNKNOWN` khi không giải quyết
được conflict hoặc proof. “Hết hiệu lực toàn bộ” có thể cho `FALSE` tại ngày điểm đủ căn cứ nhưng
không tạo ngày `valid_to` giả. Consumer bind source
locator/checksum/content hash với provenance đã lưu trong logical unit và metadata snapshot; đây là
kiểm tra binding, không phải tải lại nguồn. Semantics predicates/transition do policy review chịu
trách nhiệm; consumer không active-filter rule versions. Schema rules, toán tử predicate và diễn giải audit reason được mô tả
trong [`docs/architecture/2026-10-01-applicability-producer.md`](docs/architecture/2026-10-01-applicability-producer.md).

Query lịch sử theo `legal_interval` dùng overlap với interval đã xác minh mà không cần policy. Nếu
biên chưa rõ, cửa sổ hữu hạn đã review có thể là ngoại lệ tùy chọn khi toàn bộ query interval nằm
trong cửa sổ; metadata point không tự chứng minh lịch sử. Thiếu policy tự nó không chặn ordinary
vốn có căn cứ interval/metadata. Temporal bound, source proof hoặc applicability còn unresolved vẫn
được giữ `UNKNOWN`/`INSUFFICIENT_EVIDENCE` theo reason cụ thể. Mốc thời gian thiếu trả
`NEED_TIME_CLARIFICATION`. Rules dùng trong integration tests là fixture kiểm soát, không đại diện
policy hay quyết định pháp lý của corpus active.

Receipt có schema khép kín; ví dụ dưới đây minh họa một dòng quyết định. Hash và ID trong ví dụ là
placeholder, không dùng làm receipt thật:

```json
{
  "schema_version": 1,
  "namespace": "expand",
  "snapshot_cutoff": "2026-09-04",
  "query_plan_sha256": "<64-hex-query-plan-sha256>",
  "logical_units_sha256": "<64-hex-logical-units-sha256>",
  "decisions": [
    {
      "issue_id": "issue-1",
      "source_entity_id": "<provision-version-id>",
      "status": "TRUE",
      "basis": "ORDINARY",
      "time_basis": "<exact-issue-time-basis>",
      "case_fact_ids": [],
      "rule_version_ids": [],
      "source_spans": [
        {
          "source_entity_id": "<provision-version-id>",
          "artifact_id": "<artifact-id>",
          "artifact_sha256": "<64-hex-artifact-sha256>",
          "source_locator": "<stored-source-locator>",
          "source_content_hash": "<64-hex-source-content-hash>"
        }
      ],
      "reason_code": "<reviewed-reason-code>"
    }
  ]
}
```

`status` nhận `TRUE`, `FALSE` hoặc `UNKNOWN`; `basis` nhận `ORDINARY`, `TRANSITION` hoặc
`HISTORY`. Mỗi quyết định phải khớp `issue_id`, `source_entity_id` và chuỗi `time_basis` chính xác;
`case_fact_ids` phải là tập con của fact IDs thuộc issue và chứa mọi `time_basis_fact_ids` đã dùng.
`TRANSITION` cần `rule_version_ids` cùng proof cho rule versions; các basis khác để danh sách rule
rỗng. Mỗi proof bắt buộc có `source_entity_id`, `artifact_id`, `artifact_sha256`, `source_locator`
và `source_content_hash`; `source_span` gồm `start`, `end`, `text` là tùy chọn. Consumer chỉ kiểm
binding này với provenance đã lưu trong unit. Nó không tải nguồn chính thức lần nữa và không xác
minh mới tính đúng của nội dung hay kết luận review. Producer applicability chịu trách nhiệm cho
ngữ nghĩa pháp lý và thời gian của target/rule; pipeline không diễn giải lại luật hoặc tự active-filter
rule versions.

`query_plan_sha256` được tạo bằng
`labor_law_rag.temporal.eligibility.query_plan_sha256(query_plan)` trên đúng QueryPlan gửi vào
consumer. Output `eligibility` trả lại `query_plan_sha256` và `logical_units_sha256` để đối chiếu.
Lệnh CLI không tự sinh receipt và không có cờ để bỏ qua các hash này.

## Luồng truy vấn

1. `compile_query` giữ nguyên câu hỏi, issue, span, thời gian và phạm vi facts. Mâu thuẫn giữa thời
   gian caller và câu hỏi là lỗi input. Issue thiếu thời gian trả `NEED_TIME_CLARIFICATION`; event
   selector thiếu hoặc mơ hồ dữ kiện trả `NEED_CASE_FACT_CLARIFICATION`. Phân rã issue chưa hỗ trợ
   cũng yêu cầu làm rõ.
2. Eligibility được materialize trước mọi điểm retrieval. Các row `TRUE` được hợp thành union mask;
   `issue_ids_by_row_id` đi cùng từng hit và candidate để giữ phạm vi issue. Nếu mask rỗng, pipeline
   dừng với `INSUFFICIENT_EVIDENCE`.
3. Exact-reference dùng global explicit references của QueryPlan nhưng giới hạn vào union mask;
   phạm vi tham chiếu theo issue vẫn được giữ trong QueryPlan. BM25 và dense nhận cùng
   `eligible_row_ids` và cùng câu hỏi gốc trước khi scoring. Mỗi channel trả tối đa 100
   `source_entity_id`; hit ngoài mask hoặc sai row/unit/source mapping bị từ chối.
4. Weighted RRF dùng thứ tự exact:dense:BM25 `3:2:1`, hằng số 60, tối đa 100
   `source_entity_id`. Mỗi source entity ánh xạ tới một logical provision unit; pipeline không
   collapse theo Điều và không mở rộng sang cửa sổ B0.
5. Reranker dùng `BAAI/bge-reranker-v2-m3`, revision
   `953dc6f6f85a1b2dbfca4c34a2796e7dde08d41e`, cùng cấu hình `max_length=1024`, `batch_size=4`
   theo mặc định. Nó nhận câu hỏi gốc và `retrieval_text` đầy đủ của tối đa 100 C1 logical units.
   Pipeline kiểm tra tập unit IDs, source IDs, nội dung và điểm hữu hạn trước khi trả thứ hạng.

Dense dùng `BAAI/bge-m3`, revision `5617a9f61b028005a4858fdac845db406aefb181`. Hai model inference
chỉ được nạp khi đã có true eligibility mask; reranker chỉ được nạp khi RRF có candidate. Kết quả
bao gồm decision audit, per-channel hits, fused/reranked candidates, source provenance bindings,
model settings và các hash input/index.

## Ý nghĩa trạng thái

`RETRIEVAL_COMPLETE` chỉ xác nhận đã xếp hạng được logical candidates. Trạng thái này không xác nhận
đủ căn cứ, tính đúng của áp dụng pháp luật, normative readiness hoặc chất lượng câu trả lời.
`normative_snapshot_status` luôn là `NOT_CERTIFIED`, `scope` là `SEED_RETRIEVAL`, và output không
có answer hoặc `EvidencePacketInternal`. Graph expansion, evidence-set selection, generation,
citation rendering, verification và benchmark vẫn thuộc phần việc downstream.

Kiểm chứng bằng `tests/integration/test_c1_pipeline.py`: dùng metadata/BM25/vector index thật trên
fixture nhỏ, controlled eligibility receipts và inference doubles. Các ca phủ fail-closed khi thiếu
receipt, temporal ordering, union theo issue, mask channel, row/provenance binding, giới hạn 100,
reranker output tamper, bundle lineage và JSON CLI. Không dùng corpus active để tạo positive
eligibility test.
