# Graph evidence evaluation M1

Đây là bộ khung chạy độc lập với dữ liệu tổng hợp. `graph.py` đọc snapshot có checksum, gọi `validate_graph` công khai của materializer, kiểm thêm endpoint/liên kết theo proposal A.6, rồi duyệt graph có ngân sách. `evidence.py` tạo packet nội bộ và kiểm lại text, provenance, snapshot, path. Adapter nhận hit đã có và logical units; runner chỉ dùng fixture. Không có index, model, QA bridge hoặc khẳng định đúng sai pháp luật trong M1.

## Contract đã triển khai

`QueryContext` là dict có `query_id`, `intent`, `snapshot_cutoff`, `graph_snapshot_id`, `legal_as_of` cho `LEGAL_STATE`, `required_evidence_roles`, `case_facts`, `issues`, `unresolved_fields`; có thể thêm `required_edge_chains` là các cặp edge type ngữ nghĩa đã có căn cứ trong query policy. Mỗi fact giữ `fact_id`, `text`, `input_span`; mỗi issue giữ `issue_id`, `evidence_role`, `time_basis`, `case_fact_ids`. Adapter kiểm tham chiếu fact. Profile khác `LEGAL_STATE` hoặc issue có time basis khác trả `UNSUPPORTED`.

`RetrievalInputAdapter.adapt(query, hits, units, graph_manifest, relation_mapping)` nhận hit kênh có `unit_id` hoặc hit fused có `channel_hits`. `source_entity_type` lấy từ logical unit, không suy từ ID. Tất cả unit trong một hit phải trỏ cùng cặp `(type, id)` và cùng snapshot. `unit_ids` được sắp thứ tự. Relation unit cần mapping tường minh `relation_id → {edge_id, snapshot_id, lineage_hash}`; hash phải bằng content hash của unit. Graph còn đối chiếu provenance của unit với edge. Nếu offline output không giữ đủ lineage, mapping bị từ chối.

`GraphStore.load(root, project_root=None)` cần `manifest.json` (fixture) hoặc `run.json` (materializer), `graph_nodes.jsonl`, `graph_edges.jsonl`. Nó kiểm checksum, role và endpoint trước khi duyệt. Với role `NORMATIVE`, manifest phải `SUCCEEDED`/`READY` và tất cả `input_hashes` phải trỏ file thật trong project root với SHA-256 khớp. Role `DEMO_ONLY` và `AUDIT_ONLY` được giữ nhãn, packet của chúng không thành `READY`.

`expand_from_seeds(graph, units, query, seeds, config)` trả candidates, ordered paths, decisions và budget trace. Config hiện dùng `max_hops` 1 hoặc 2, `max_nodes`, `candidate_budget` tối đa 100, `max_paths`, `max_physical_steps`, `policy_version`. Seed cũng chịu `max_nodes`. Hop ngữ nghĩa gồm nhóm relation/action; cạnh cấu trúc/truy nguồn chỉ tăng số bước vật lý. Hop 2 chỉ mở khi role bắt buộc còn thiếu hoặc query chỉ rõ chuỗi hai cạnh ngữ nghĩa qua `required_edge_chains`; không tự suy chuỗi từ graph. `SOURCE_ARTIFACT` là node truy vết cuối, không mở ngược sang provision khác. Khi đầy ngân sách, candidate graph phủ role còn thiếu có thể thay seed rank thấp nếu seed đó không là mắt xích path và không làm mất role duy nhất. Reranker vẫn là điểm tích hợp sau.

Role assignment là input tường minh `role_assignments` trong query fixture. Packet chỉ coi provision version có unit `VERIFIED`, đủ điều kiện thời gian, content hash và nguồn artifact/locator/hash/span đối chiếu được với graph là evidence có thể phủ role. Provenance dạng danh sách được kiểm từng nguồn; một provenance tổng hợp khai nhiều artifact nhưng chỉ một span bị loại. Action, artifact, document và identity được giữ ở path/diagnostic, không được dùng làm direct rule. Packet giữ `candidate_refs`; validator tính lại coverage/status, kiểm đường tới evidence mở rộng và ngân sách. `READY` nghĩa là các role bắt buộc có evidence theo contract fixture; không xác nhận nội dung pháp luật.

## Cách chạy bằng Python hệ thống

Trong PowerShell tại thư mục gốc dự án:

```powershell
$env:PYTHONPATH = 'src'
$env:PYTHONUTF8 = '1'
python -m labor_law_rag.evaluation.fixture_builder --output artifacts/runs/sang/fixtures/v1/inputs
python -m labor_law_rag.evaluation.runner --adapter fixture --fixtures artifacts/runs/sang/fixtures/v1/inputs --output-root artifacts/runs/sang/fixtures/v1/runs
```

Builder không ghi đè file đã khóa nếu nội dung khác. Khi thay fixture, chọn version output mới. `fixture_specs/expected.jsonl` là oracle viết riêng; builder chỉ sao chép nó. Runner chạy toàn bộ consumer trước khi mở expected, rồi ghi `records.jsonl`, `summary.json`, packet, trace, `REPORT.md`, `run.json` vào run ID mới. Run manifest có hash input/config/source/output. Các artifact đầy đủ ở `artifacts/runs/**` bị `.gitignore` bỏ qua; mã builder, oracle, mẫu packet/record và tài liệu nằm trong source để bàn giao.

Lỗi từng case sau khi tạo thư mục run vẫn tạo record; lỗi oracle trong giai đoạn chấm được ghi vào run `FAILED`. `stage_latency_ms` tách adapter/expansion/packet/evaluation/consumer, và `source_hashes` gồm cả `graph/materialize.py`. Run cũ không phản ánh mã hiện tại; các thay đổi sau review 27/09/2026 chưa được chạy lại kiểm thử hoặc probe.

Snapshot lỗi mẫu ở `inputs/malformed/wrong_has_version`: checksum vẫn đúng nhưng liên kết `HAS_VERSION` sai và loader phải trả `ENDPOINT_LINK_MISMATCH`. Runtime gate được thử riêng bằng cạnh injected trong test, không đưa cạnh hỏng vào graph snapshot hợp lệ.

## Giới hạn căn cứ hiện có

- Materializer có `VERSION_SUCCESSION` trong allowlist nhưng chưa phát sinh cạnh và envelope chưa lưu `derived_from_action_id`. Loader chỉ chấp nhận succession khi có Action verified với `ends_version_id` và `creates_version_id` khớp. Không tự tạo cạnh từ ngày.
- Một số edge property A.6 như `guidance_role`, `reference_kind`, `defined_term` hiện không được `_edge` của materializer giữ. Strict loader sẽ từ chối các relation edge thiếu property tương ứng; cần owner materializer cung cấp property có lineage trước khi nối graph thật.
- Provision temporal interval được lấy từ logical unit, không từ graph node. Open interval cần `OPEN_ENDED_VERIFIED` và `closure_verified_through` phủ ngày hỏi cùng snapshot. Thiếu dữ kiện thì loại có lý do.
- `CHANGE_HISTORY`, applicability/transition và QA bridge thuộc M2. Fixture chỉ kiểm logic và cách tính metric, không là gold corpus.
- Fixture hiện có hai case end-to-end: một `LEGAL_STATE`, một `UNSUPPORTED`. Test bổ sung cover snapshot lỗi, runtime injection, adapter, biên thời gian, packet tamper và oracle isolation. Chưa có benchmark cho 13 loại cạnh trên corpus thực.

## Phần chuẩn bị M2 và bàn giao để review tại máy

`retrieval_metrics.evaluate_ranked_retrieval(candidates, gold)` nhận **danh sách đã xếp hạng** và nhãn gold độc lập. Mỗi candidate cần `rank` liên tiếp từ 1, `score` hữu hạn, `entity_type`, `entity_id`; metric cấp Điều cần thêm `parent_article_version_id` lấy từ mapping upstream, không suy từ ID. Gold tùy chọn gồm `relevant_entities` (cặp type/ID), `relevant_articles` (Article-version ID), `correct_versions` (cặp type/ID), `complete_article_sets` (các alternative set Article-version) và `ndcg_relevance_mode` là `binary` hoặc `graded` cùng `article_grades` nếu graded. Thiếu gold hoặc mapping trả `NOT_COMPUTED` với lý do. Cấp Điều gộp theo điểm cao nhất của mỗi Article-version rồi xếp lại trước cutoff, đúng proposal mục 4.3. API này chưa nối index/corpus và chưa tạo benchmark score.

Ví dụ tối thiểu (ID là mô phỏng):

```python
from labor_law_rag.evaluation.retrieval_metrics import evaluate_ranked_retrieval

candidates = [{"rank": 1, "score": 0.8, "entity_type": "PROVISION_VERSION",
               "entity_id": "fixture:v1", "parent_article_version_id": "fixture:article:v1"}]
gold = {"relevant_entities": [{"entity_type": "PROVISION_VERSION", "entity_id": "fixture:v1"}],
        "relevant_articles": ["fixture:article:v1"],
        "correct_versions": [{"entity_type": "PROVISION_VERSION", "entity_id": "fixture:v1"}],
        "complete_article_sets": [["fixture:article:v1"]], "ndcg_relevance_mode": "binary"}
metrics = evaluate_ranked_retrieval(candidates, gold)
```

Runner từ đợt bàn giao này không gọi Git; `run.json.git` có giá trị `null` và lý do `DISABLED_FOR_LOCAL_REVIEW`. Mã nguồn và fixture tổng hợp có thể đóng gói tại chỗ, không dùng Git/GitHub:

```powershell
$env:PYTHONPATH = 'src'
python -m labor_law_rag.evaluation.handoff --fixtures artifacts/runs/sang/fixtures/v1/inputs --output artifacts/runs/sang/fixtures/v1/handoff/review_bundle_new.zip
```

ZIP chứa `HANDOFF_MANIFEST.json` với SHA-256 từng file và có file `.sha256` riêng cho toàn ZIP. ZIP không gồm run cũ; run có lệnh tái tạo ở trên và hash output trong `run.json` tương ứng. Sau khi sửa source hoặc fixture, dùng tên bundle mới để không ghi đè bản review cũ. Việc đưa các file vào hệ thống quản lý phiên bản để lại sau khi chủ dự án kiểm tra.

Chưa nối QA vì `qa.v1` yêu cầu `support_links` từ quan hệ upstream có lineage và response năm trường với claim/citation do consumer tạo; packet hiện không có các dữ kiện đó. Chưa chạy history/applicability vì chưa có policy/rule nguồn và gold tương ứng. Chưa chạy retrieval corpus thật vì chưa có registry, Article-version mapping và gold đã review trong phạm vi bàn giao này.
