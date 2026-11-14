# Graph evidence evaluation M1

Đây là bộ khung chạy độc lập với dữ liệu tổng hợp. `graph.py` đọc snapshot có checksum, gọi validator độc lập trong `retrieval/snapshot_validation.py`, kiểm thêm endpoint/liên kết theo proposal A.6, rồi duyệt graph có ngân sách. Không phụ thuộc import materializer offline. `evidence.py` tạo packet nội bộ và kiểm lại text, provenance, snapshot, path. Runner nhận hits giả lập hoặc packet JSON có sẵn. Không có index, model, QA bridge hoặc khẳng định đúng sai pháp luật trong M1.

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

Lỗi từng case sau khi tạo thư mục run vẫn tạo record; lỗi oracle trong giai đoạn chấm được ghi vào run `FAILED`. Packet/trace gắn với chỉ số bản ghi; case trùng ID luôn giữ `ERROR / INVALID_CASE_ID`, kể cả khi oracle khai báo lỗi đó. `stage_latency_ms` ghi các stage đã thực thi; kiểm tra traversal của packet hai hop được tính trong stage validation. `source_hashes` gồm các module retrieval/evaluation và validator snapshot. Kết quả chạy lại ngày 01/10/2026 nằm trong `KE_HOACH_GRAPH_EVIDENCE_EVALUATION.md` tại root dự án.

## Đọc packet JSON có sẵn

`PacketInputAdapter.adapt(path, units, graph)` đọc packet, kiểm schema version, query, snapshot, graph role, evidence và từng cạnh trong path. Adapter không nhận expected. Chế độ CLI dùng `cases.jsonl` để xác định thứ tự `case_000.json`, `case_001.json`, ...; query và budget phải khớp case đã khóa. Các trường hits vẫn thuộc envelope fixture nhưng không được dùng để chạy retrieval/traversal khi replay.

```powershell
$env:PYTHONPATH = 'src'
python -m labor_law_rag.evaluation.runner --adapter packet --fixtures artifacts/runs/implementation_20261001/inputs_v2 --packets artifacts/runs/implementation_20261001/runs/20261001T081042358347Z-a6f56cd5/packets --output-root artifacts/runs/implementation_20261001/runs
```

Mỗi lần chạy tạo thư mục mới, có `records.jsonl`, `summary.json`, `run.json`, `REPORT.md`, packets và traces cho case đánh giá được. Manifest giữ hash packet đầu vào, graph/unit/oracle/config/source/output. Packet lỗi tạo record ERROR và case sau vẫn được xử lý. Fixture mới dùng thư mục/version mới vì các input cũ được khóa checksum.

Policy `LEGAL_STATE` dùng chung giữa traversal và packet validator: guidance/definition chỉ mở khi role tương ứng được yêu cầu hoặc nằm trong chuỗi cạnh tường minh; reverse traversal có allow-list. `LEGAL_BASIS`/`CONSOLIDATES` chỉ đến context cuối path, không được mở tiếp tới quy phạm của văn bản căn cứ. Relation có interval phải có biên KNOWN; biên mở cần chứng nhận closure tới snapshot. Packet validator kiểm lại eligibility/thời gian của edge và endpoint version, chu trình, context terminal và budget. Vai trò evidence vẫn là input có trách nhiệm từ query policy, không được tự suy ra tính đúng pháp lý.

Packet chứa path hai hop phải có `traversal_seeds`: bản sao danh sách seed trước traversal, gồm cả seed bị loại hoặc thay thế bởi budget. Validator chạy lại `expand_from_seeds` với query, registry, graph và budget của packet, rồi đối chiếu toàn bộ ordered paths và candidates. Nhờ vậy, điều kiện thiếu role được kiểm tại đúng thời điểm mở hop, không suy từ coverage cuối hoặc tin diagnostics. Packet hai hop cũ thiếu seed phải được tạo lại; packet tối đa một hop vẫn tương thích. Seed do producer cung cấp vẫn là ranh giới tin cậy, chưa được chứng nhận bởi hits độc lập.

Nguồn evidence phải có ít nhất một cạnh `ASSERTED_BY` vừa `VERIFIED`, vừa `normative_graph_eligible=true`, vừa khớp locator/hash cho mỗi provenance entry có cạnh truy nguồn. Cạnh bị từ chối không được thay bằng fallback `artifact_id` của node. Chỉ khi không có cạnh truy nguồn, graph không phải `NORMATIVE` mới giữ fallback node artifact hiện có; graph `NORMATIVE` luôn yêu cầu cạnh truy nguồn.

Snapshot lỗi mẫu ở `inputs/malformed/wrong_has_version`: checksum vẫn đúng nhưng liên kết `HAS_VERSION` sai và loader phải trả `ENDPOINT_LINK_MISMATCH`. Runtime gate được thử riêng bằng cạnh injected trong test, không đưa cạnh hỏng vào graph snapshot hợp lệ.

## Giới hạn căn cứ hiện có

- Workspace ban đầu thiếu mã materializer. Đợt sửa này tách validator nhận snapshot, không triển khai lại pipeline materialize offline. Loader chỉ chấp nhận succession khi có Action verified với `ends_version_id`, `creates_version_id` khớp và `derived_from_action_id`; không tự tạo cạnh từ ngày.
- Owner materializer cần cung cấp property A.6 như `guidance_role`, `reference_kind`, `defined_term`, interval/closure và lineage trước khi nối graph thật. Chưa chứng nhận toàn bộ schema offline/graph thật chỉ bằng fixture M1.
- Provision temporal interval được lấy từ logical unit, không từ graph node. Open interval cần `OPEN_ENDED_VERIFIED` và `closure_verified_through` phủ ngày hỏi cùng snapshot. Thiếu dữ kiện thì loại có lý do.
- `CHANGE_HISTORY`, applicability/transition và QA bridge thuộc M2. Fixture chỉ kiểm logic và cách tính metric, không là gold corpus.
- Fixture hiện có hai case end-to-end: một `LEGAL_STATE`, một `UNSUPPORTED`. Test bổ sung cover snapshot lỗi, runtime injection, adapter, biên thời gian, packet tamper và oracle isolation. Chưa có benchmark cho 13 loại cạnh trên corpus thực.

## Phần chuẩn bị M2 và bàn giao để review tại máy

`retrieval_metrics.evaluate_ranked_retrieval(candidates, gold)` nhận **danh sách đã xếp hạng** và nhãn gold độc lập. Mỗi candidate cần `rank` liên tiếp từ 1, `score` hữu hạn, `entity_type`, `entity_id`; metric cấp Điều cần thêm `parent_article_version_id` lấy từ mapping upstream, không suy từ ID. Gold tùy chọn gồm `relevant_entities` (cặp type/ID), `relevant_articles` (Article-version ID), `correct_versions` (cặp type/ID), `complete_article_sets` (các alternative set Article-version) và `ndcg_relevance_mode` là `binary` hoặc `graded` cùng `article_grades` nếu graded. Thiếu gold hoặc mapping trả `NOT_COMPUTED` với lý do. Cấp Điều gộp theo điểm cao nhất của mỗi Article-version rồi xếp lại trước cutoff, đúng proposal mục 4.3. API này chưa nối index/corpus và chưa tạo benchmark score.

Ví dụ tối thiểu (ID là mô phỏng):

```python
from labor_law_rag.evaluation.retrieval_metrics import evaluate_ranked_retrieval

candidates = [
    {
        "rank": 1,
        "score": 0.8,
        "entity_type": "PROVISION_VERSION",
        "entity_id": "fixture:v1",
        "parent_article_version_id": "fixture:article:v1",
    }
]
gold = {
    "relevant_entities": [{"entity_type": "PROVISION_VERSION", "entity_id": "fixture:v1"}],
    "relevant_articles": ["fixture:article:v1"],
    "correct_versions": [{"entity_type": "PROVISION_VERSION", "entity_id": "fixture:v1"}],
    "complete_article_sets": [["fixture:article:v1"]],
    "ndcg_relevance_mode": "binary",
}
metrics = evaluate_ranked_retrieval(candidates, gold)
```

Runner từ đợt bàn giao này không gọi Git; `run.json.git` có giá trị `null` và lý do `DISABLED_FOR_LOCAL_REVIEW`. Mã nguồn và fixture tổng hợp có thể đóng gói tại chỗ, không dùng Git/GitHub:

```powershell
$env:PYTHONPATH = 'src'
python -m labor_law_rag.evaluation.handoff --fixtures artifacts/runs/sang/fixtures/v1/inputs --output artifacts/runs/sang/fixtures/v1/handoff/review_bundle_new.zip
```

ZIP chứa `HANDOFF_MANIFEST.json` với SHA-256 từng file và có file `.sha256` riêng cho toàn ZIP. ZIP không gồm run cũ; run có lệnh tái tạo ở trên và hash output trong `run.json` tương ứng. Sau khi sửa source hoặc fixture, dùng tên bundle mới để không ghi đè bản review cũ. Việc đưa các file vào hệ thống quản lý phiên bản để lại sau khi chủ dự án kiểm tra.

Chưa nối QA vì `qa.v1` yêu cầu `support_links` từ quan hệ upstream có lineage và response năm trường với claim/citation do consumer tạo; packet hiện không có các dữ kiện đó. Chưa chạy history/applicability vì chưa có policy/rule nguồn và gold tương ứng. Chưa chạy retrieval corpus thật vì chưa có registry, Article-version mapping và gold đã review trong phạm vi bàn giao này.

## Chấm panel thống nhất Q1/Q2 (`panel_scoring.py`, `scripts/score_panel.py`)

Bảng chính Q1/Q2 chấm bằng `scripts/score_panel.py score` theo config đã ghim
`configs/evaluation/panel_unified_143_2026-11-13.json` (143 câu, mốc `legal_as_of` từng câu, `split_family_id`, sha256
mọi input, overlay gold TEXTUAL + DATE). Không gọi trực tiếp `score_replay.py` cho bảng mới; file đó giữ để tái lập report
cũ. Metric, gold overlay và bootstrap giữ đúng định nghĩa của `score_replay.py`; bản mới dừng ngay khi:

- một input đã ghim khác sha256;
- một `(system, query_id)` xuất hiện hai lần trong các file kết quả (shard chạy trùng);
- một hệ thống thiếu câu của panel (hệ thống trong `required_systems` hoặc `--require` luôn bắt buộc; hệ thống khác chỉ
  được bỏ khỏi bảng khi có `--allow-incomplete`, report ghi `INCOMPLETE_SYSTEMS_EXCLUDED`);
- các lượt của một hệ thống khác model dense, reranker, units hoặc graph manifest, hoặc units khác bản đã ghim;
- `legal_as_of` (trường ngoài hoặc `query_plan`) của một lượt `@pub` khác mốc đã ghim;
- gold gốc của một câu không qua cổng `temporal_validity` tại mốc, hoặc chỉ một phần lượt có `dense_top`.

`RUN_FAILURE` tính 0 ở mọi metric, mẫu số luôn là cỡ panel; `completed_only` chỉ để đối chiếu. Report ghi sha của code,
config, input và file kết quả, cùng lệnh đã chạy. Ba stage (`pre_rerank` là cột chính của Q2, `post_rerank`,
`dense_only`), tám metric, CI bootstrap 10.000 lần hạt giống 7 cho mọi cặp theo bốn kiểu cụm: câu, `split_family_id`,
cụm Điều gold bắc cầu (`gold_component`) và Điều gold nhỏ nhất (`gold_article`). `cluster_diagnostics` của mỗi panel
ghi số cụm và tỉ lệ câu của cụm lớn nhất; trên panel 143 câu với gold có overlay, `split_family_id` (9 cụm) và
`gold_component` (một cụm 130/143 câu) suy biến, nên CI theo câu là CI báo cáo (mức lạc quan, nêu rõ) và `gold_article`
(44 cụm) là độ nhạy. `--system-ci` thêm CI cho trung bình từng hệ thống theo câu và theo `gold_article`.
`--legacy-gold-article-ci` chỉ xuất ba kiểu cụm như report trước tối 11/11 để tái lập.
