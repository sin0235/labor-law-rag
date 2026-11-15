# 00 — Bản đồ dự án (khảo sát, chỉ ghi sự thật)

Ngày khảo sát: 2026-11-11. Nhánh: `sang/c1-mmbert-train` (HEAD `a883ff9`).

**Cách khảo sát:**
- Chỉ đọc file. Không chạy pipeline, train hay scorer. Không đọc `.env`.
- Mọi nhận định đều kèm nguồn `path:dòng`, hoặc `path` (mục ...) khi trích cả một đoạn.

**Quy ước trạng thái số liệu:**
- **[NHÁP]**: chưa đóng băng hoặc scorer chưa được duyệt.
- **[ĐÓNG BĂNG]**: file tự ghi là đã khóa.

**Giới hạn của lần khảo sát này: dữ liệu và kết quả gốc không có trên máy.**
- `data/processed/` không tồn tại (thư mục `data/` chỉ có `external/`, `manifests/`).
- `artifacts/reports/` không tồn tại.
- Các file `results*.jsonl` do `source_manifest.json` liệt kê cũng không có trong `artifacts/runs/expand/eval_luna_2026-11-07/`.
- Hệ quả: số liệu corpus, train và eval chỉ đối chiếu được giữa các tài liệu với nhau (DATA_CARD, proposal, báo cáo của nhóm, gói đóng băng 143 câu). Mình không đếm lại được trực tiếp trên dữ liệu.

---

## 1. TỔNG QUAN VÀ PHẠM VI

### 1.1. Đề tài và mục tiêu

**Đề tài:** "Nghiên cứu và xây dựng hệ thống hỏi đáp pháp luật lao động Việt Nam dựa trên RAG hỗ trợ phân tích cấu trúc, liên văn bản và hiệu lực thời gian". Tiểu luận chuyên ngành, ngành Trí tuệ nhân tạo. (nguồn: `docs/proposal/Research_Proposal.md:5-15`)

**Bài toán:** hỏi đáp trên một snapshot đã chốt nguồn và mốc thời gian. Hệ thống cần truy xuất đúng đơn vị quy phạm, gom đủ căn cứ, chọn đúng phiên bản theo thời gian và tình tiết, rồi sinh câu trả lời kiểm chứng được. Khi thiếu căn cứ, hệ thống không được kết luận rằng quyền hoặc quy định đó không tồn tại. (nguồn: `docs/proposal/Research_Proposal_01_problem.md` mục 1.1, dòng 10-16)

**Đóng góp chính** do proposal tự nêu: bộ dữ liệu train và eval sinh từ corpus của đề tài. (nguồn: `Research_Proposal_01_problem.md:17`)

**Hai câu hỏi thực nghiệm:**
- **Q1:** so B0 với C1, cùng dùng BGE-M3 chưa fine-tune. Phép so đo cả gói cấu trúc, graph, temporal và chọn bằng chứng.
- **Q2:** giữ nguyên C1, chỉ thay khe dense (C1-BM25, C1-mmBERT, C1, C1-AITeamVN, P1).
- (nguồn: `Research_Proposal_02_pipeline_b0.md` đầu chương 2, dòng 3-14)

**Phạm vi đánh giá:** TLCN chỉ chấm ở tầng truy xuất và bằng chứng. Generator vẫn chạy để kiểm trace, nhưng đầu ra sinh chưa được chấm; phần đó thuộc KLTN. (nguồn: `Research_Proposal_02_pipeline_b0.md:7`; `Research_Proposal_01_problem.md:15`)

### 1.2. Bài toán F(q, t, I_q, c, D, G) → (A, E, P, S)

Nguồn: `Research_Proposal_01_problem.md:26-45`.

**Đầu vào:**

| Ký hiệu | Ý nghĩa |
|---|---|
| q | Câu hỏi tiếng Việt |
| t | `legal_as_of`: thời điểm pháp lý cần xét |
| I_q = [t_a, t_b) | `legal_interval`: khoảng lịch sử cần khảo sát; loại trừ với t |
| c | `case_facts`: tình tiết; thiếu thì giữ là chưa biết |
| D | Corpus của snapshot |
| G | Typed graph của cùng snapshot |

**Đầu ra:**

| Ký hiệu | Ý nghĩa |
|---|---|
| A | Câu trả lời, gồm các claim |
| E | Tập bằng chứng có ID và citation |
| P | Đường liên kết giữa các bằng chứng |
| S | Một trong bốn trạng thái: `ANSWERED`, `NEED_TIME_CLARIFICATION`, `NEED_CASE_FACT_CLARIFICATION`, `INSUFFICIENT_EVIDENCE` (nguồn: `Research_Proposal_01_problem.md:264-270`) |

**Điều kiện dùng bằng chứng:** `Eligible(v,t,c) = Verified(v) ∧ Applicability(v,t,c)`, tính theo logic ba giá trị TRUE/FALSE/UNKNOWN. Chỉ bằng chứng có giá trị TRUE mới được dùng cho normative retrieval. (nguồn: `Research_Proposal_01_problem.md:210-240`)

**Hai loại tác vụ:**
- `NORMATIVE_QA`: tác vụ chính, như mô tả ở trên.
- `SNAPSHOT_QA`: chỉ đọc nội dung corpus đã khóa, dùng cho benchmark ngoài ALQAC.
- (nguồn: `Research_Proposal_01_problem.md` mục 1.2.5)

### 1.3. Domain gate

Nguồn: `README.md:772-779`; định nghĩa trong code: `src/labor_law_rag/cross_document/domain_scope.py` ("Gate provision-level cho ba cụm domain pháp luật đã khóa").

| Nhóm | Nội dung |
|---|---|
| `HDLD_LIFECYCLE` | Giao kết, thực hiện, sửa đổi, tạm hoãn, mất việc và chấm dứt HĐLĐ |
| `BHTN_TERMINATION` | Điều kiện, hồ sơ, mức, thời gian và quá trình hưởng BHTN phát sinh từ mất việc hoặc chấm dứt HĐLĐ |
| `BHXH_HDLD` | Đối tượng, trách nhiệm đóng, căn cứ và thời gian đóng, xác nhận, chốt và bảo lưu BHXH gắn với HĐLĐ |
| `BOUNDARY` | Endpoint được chứng minh là cần thiết bằng relation/action `VERIFIED` |

**Nhóm HĐLĐ còn bao gồm:** tiền lương, thời giờ làm việc và nghỉ ngơi, kỷ luật và trách nhiệm vật chất, lao động đặc thù, quan hệ lao động tập thể. (nguồn: `Research_Proposal_01_problem.md:55`)

**Ngoài phạm vi:**
- Quan hệ công vụ của cán bộ, công chức, viên chức; hưu trí, tử tuất, mai táng. (nguồn: `Research_Proposal_01_problem.md:55`)
- Lương hưu. Câu lương hưu bị loại khỏi train bằng rule `pension_benefit`, loại đúng 8 câu. (nguồn: `docs/team/toan/TRANG_THAI.md` mục "Duyệt luật hợp đồng train")
- Cụm lao động nước ngoài (NĐ 152/2020, 70/2023, 219/2025): chưa thu thập đủ, đã hoãn. (nguồn: `docs/DATA_CARD.md` mục Corpus)

### 1.4. Snapshot và nguồn dữ liệu

**Mốc thời gian:**
- `snapshot_cutoff` = 2026-09-04. (nguồn: `docs/DATA_CARD.md` mục Corpus; `src/labor_law_rag/retrieval/c1_pipeline.py:65` `_SNAPSHOT = "2026-09-04"`)
- Cửa sổ thu thập bắt đầu từ `evaluation_start` = 2013-01-01. Văn bản trước 2013 vẫn được giữ nếu khoảng hiệu lực còn chồng lên cửa sổ, hoặc chưa rõ ngày kết thúc. (nguồn: `README.md:73-78`)

**Nguồn:** `catalog/expanded.json` liệt kê 11 nguồn: vbpl, congbao, vanban.chinhphu, moit, phapdien, baohiemxahoi, các nguồn phụ, và một nguồn thứ cấp `ts24_secondary`. Các unit trỏ tới 380 URL nguồn; cả 11 nguồn đều ghi `license: not_declared`. (nguồn: `docs/DATA_CARD.md` mục Corpus)
- **KHÔNG XÁC MINH ĐƯỢC tại máy:** không có `catalog/expanded.json` hay units trong workspace để đếm lại 11 nguồn và 380 URL. Hai con số này chỉ có trong DATA_CARD.

---

## 2. CÂY THƯ MỤC (tối đa 3 cấp) VÀ VAI TRÒ MODULE

### 2.1. Cây thư mục

```text
labor-law-rag/
├── README.md, pyproject.toml, uv.lock, CLAUDE.md
├── configs/
│   ├── acquisition/      # scope domain, quyết định gap nguồn
│   ├── evaluation/       # cohort, discovery, source evidence
│   ├── reconciliation/   # alias endpoint
│   ├── retrieval/        # c1_full.json (giới hạn graph)
│   ├── temporal/         # action coverage
│   └── training/dense/   # base.yaml + YAML từng ô train
├── contracts/qa/v1/      # hợp đồng QA, fixture, validator
├── data/
│   ├── external/         # dataset bổ trợ
│   └── manifests/        # manifest/checksum (expand/, snapshot dataset ngoài)
├── docs/
│   ├── proposal/         # proposal 01..04 + references
│   ├── architecture/     # ADR và thiết kế từng thành phần
│   ├── reports/          # báo cáo tổng kết 29/10, protocol eval
│   ├── team/             # phân công, trạng thái Toàn/Sáng
│   ├── references/papers/ # tài liệu nghiên cứu (markdown, xlsx)
│   └── prompts/          # p1_khao_sat.md, p2_ket_qua.md
├── frontend/             # index.html, document.html, static/{css,js,fonts,img}
├── scripts/              # chấm điểm, đóng băng eval, gói Kaggle, audit nhãn
├── src/labor_law_rag/    # mã nguồn (xem 2.2)
├── tests/                # unit + integration (pytest)
├── artifacts/runs/expand/ # code kernel Kaggle và log train/eval (xem mục 8)
├── freeze_dense_rerank_143_v1/ # gói đóng băng kết quả 143 câu (chưa commit)
└── .scratch/, tmp/, .worktrees/ # vùng làm việc cục bộ
```

(nguồn: `git ls-files` và `ls` tại HEAD; `.github/workflows/python-app.yml` là CI)

### 2.2. Vai trò từng module trong `src/labor_law_rag/`

Vai trò lấy từ docstring đầu file. Số trong ngoặc là số dòng.

| Module | File chính | Vai trò |
|---|---|---|
| `ingestion/` | `catalog.py`(789), `acquire.py`(1437) | Tạo catalog SEED và EXPANDED có lineage; thu thập file nguồn chính thức bất biến theo catalog |
| `parsing/` | `vbpl.py`(435), `identity.py`(833), `structure.py`(1857), `source_text.py`(1549) | Trích xuất VBPL; phân giải định danh văn bản; trích cấu trúc Điều/Khoản/Điểm từ HTML VBPL đã xác minh |
| `cross_document/` | `relation_candidates.py`, `legal_candidates.py`, `action_targets.py`, `provision_targets.py`, `domain_scope.py`, `domain_relations.py`, `adjudication.py`, `source_coverage.py`, `source_verification.py`, `provision_references.py` | Quan hệ liên văn bản ứng viên; Action và đích tác động; gate domain cấp provision; đối soát coverage nguồn; rà soát theo quy tắc |
| `temporal/` | `reconstruct.py`, `transitions.py`, `promotion.py`, `action_coverage.py`, `relation_intervals.py`, `domain_boundary.py`, `eligibility.py`, `applicability.py`, `reconciliation_gate.py`(4367), `normative_closure.py`, `offline_state.py`, các file `*review*` | Tái dựng phiên bản; chuyển tiếp tiền nhiệm/kế nhiệm; thăng hạng chuyển tiếp đã xác minh; domain boundary; eligibility và applicability lúc truy vấn; gate và chứng nhận corpus; audit trạng thái |
| `chunking/` | `logical_units.py`(1237), `b0_units.py`(2309) | Logical unit cho C1; cửa sổ Điều-version cho B0 |
| `indexing/` | `metadata.py`, `sparse.py`, `dense.py`, `b0_dense.py`, `provision.py` | Index metadata/exact-reference, BM25, dense; bundle index cấp provision |
| `graph/` | `materialize.py`(3199), `schema.py` | Materialize typed graph từ output offline đã kiểm; khai báo kiểu endpoint của từng cạnh |
| `retrieval/` | `query_compiler.py`(2399), `exact_reference.py`, `bm25.py`, `dense.py`, `_ranking.py`, `graph.py`(2846), `reranker.py`, `c1_evidence.py`(1510), `evidence.py`, `b0_pipeline.py`, `c1_pipeline.py`(1814), `c1_snapshot.py` | QueryPlan bằng quy tắc xác định; các kênh truy xuất; weighted RRF; mở rộng graph có giới hạn; reranker; chọn bằng chứng; pipeline B0 và C1 |
| `generation/` | `qa.py`(1136), `verifier.py`(1025), `citations.py`, `context.py`, `calibration.py`, `excerpts.py` | Sinh và kiểm câu trả lời; kiểm citation và NLI; hiệu chỉnh NLI |
| `training/` | `dense.py`(1219), `losses.py`, `config.py`, `lr_control.py`, `metrics_log.py` | Trainer InfoNCE cho khe dense (C1-mmBERT, P1); loss có mask; đọc config YAML |
| `evaluation/` | `train_mining.py`, `scoring.py`, `dataset.py`, `cohort.py`, `runtime.py`, `b0_c1_comparison.py`, `retrieval_metrics.py`, `source_*.py` | Mining negative; dựng dataset/cohort eval; chấm điểm; so B0–C1 |
| `api/` | `server.py`, `service.py`, `catalog.py`, `source_document.py` | Backend FastAPI phục vụ web B0/C1 |
| `corpus/` | `export.py`, `completed.py` | Xác minh và công bố corpus tại chỗ |
| `config/`, `diff/`, `viewer/` | chỉ có `__init__.py` | Rỗng |

---

## 3. PIPELINE OFFLINE (theo thứ tự thực thi)

**Nguồn chung:**
- Thứ tự các bước: `README.md:216-231`; `Research_Proposal_02_pipeline_b0.md` mục 2.1.2 (từ dòng 67).
- Tên lệnh CLI: `pyproject.toml` `[project.scripts]`.

**Quy tắc chung cho UNKNOWN/CONFLICT:**
- Các trạng thái này được giữ fail-closed, không suy thành kết luận. (nguồn: `README.md:464-472`)
- Pipeline không có bước review thủ công bắt buộc; phần chưa xác minh không được dùng cho kết luận normative. (nguồn: `Research_Proposal_02_pipeline_b0.md` mục 2.1.2, Bước 4)

**Bước 1. Thu nguồn có checksum**
- File/lệnh: `ingestion/catalog.py` (`labor-law-build-catalog seed|expand`), `ingestion/acquire.py` (`labor-law-acquire`), `cross_document/source_coverage.py`, `parsing/vbpl.py` (`labor-law-extract-vbpl`).
- Input: scope `configs/acquisition/labor_law_scope_2026-09-04.json`; metadata bootstrap đã kiểm SHA.
- Output:
  - raw `data/raw/<source>/<cutoff>/` giữ nguyên byte;
  - manifest schema v3 (catalog hash, checksum, URL, trạng thái `SUCCEEDED`, `PARTIAL` hoặc `INTERRUPTED`);
  - `collection_gaps.jsonl`.
- UNKNOWN/CONFLICT: metadata thiếu ngày, phạm vi hoặc loại thì ghi `REVIEW_REQUIRED`, không tự thêm vào catalog. Xung đột định danh chặn build.
- (nguồn: `README.md:71-214`)

**Bước 2. Parse Điều/Khoản/Điểm và định danh**
- File/lệnh: `parsing/identity.py` (`labor-law-resolve-identity`), `parsing/structure.py` (`labor-law-parse-structure`). Fallback PDF dùng Poppler `pdftohtml` (`README.md:68-69`).
- Output: cấu trúc có ID và source span, giữ cả `chapeau`.
- UNKNOWN/CONFLICT: cùng tiêu đề hoặc cùng số Điều chưa đủ để merge identity. Phần chưa parse chắc chắn thì giữ ở cấp Điều.
- (nguồn: `Research_Proposal_02_pipeline_b0.md` mục 2.1.2, Bước 2)

**Bước 3. Phân loại domain**
- File/lệnh: `cross_document/domain_scope.py` (`labor-law-build-provision-domain-scope`, `labor-law-build-domain-scope`), `cross_document/adjudication.py`.
- Output:
  - quyết định domain cấp provision kèm `domain_decision_reason`;
  - `source_dependency_candidates.jsonl`;
  - `domain_processing_exclusions.jsonl` (gate kiểm candidate = queue + exclusions).
- UNKNOWN/CONFLICT: `UNKNOWN`, đích chưa resolve, `ADD` và phụ thuộc trực tiếp đều vẫn được xử lý tiếp. Không có từ khóa không đủ là lý do để loại.
- (nguồn: `README.md:233-288`)

**Bước 4. Xác minh sửa đổi và quan hệ**
- File/lệnh: `cross_document/relation_candidates.py`, `legal_candidates.py`, `action_targets.py`, `provision_targets.py`, `domain_relations.py`.
- Output: Action/relation `VERIFIED` có source span; các relation `CANDIDATE` nằm riêng.
- UNKNOWN/CONFLICT: relation `CANDIDATE` không được dùng làm căn cứ. `CONFLICT` và endpoint không nối seed thì không được thêm. Hết ngân sách sinh record chưa giải quyết.
- (nguồn: `README.md:127-131, 474-499`; `Research_Proposal_02_pipeline_b0.md` mục 2.1.2, Bước 4)

**Bước 5. Dựng phiên bản và khoảng hiệu lực**
- File/lệnh: `temporal/reconstruct.py` (`labor-law-reconstruct`), `transitions.py`, `promotion.py`, `action_coverage.py`, `relation_intervals.py`, `domain_boundary.py`.
- Output: `provision_version` cùng interval và trạng thái từng biên; `b0_legislative_actions.jsonl`, `b0_provision_versions.jsonl`.
- UNKNOWN/CONFLICT:
  - Thiếu ngày kết thúc không tạo khoảng open-ended đã xác minh.
  - Văn bản "Còn hiệu lực" không tự chứng nhận biên mở của từng provision; version thiếu chứng cứ đóng thì giữ `UNKNOWN` và không eligible cho C1/P1.
  - Nhiều Action cùng ngày mà không rõ thứ tự thì giữ xung đột.
- (nguồn: `README.md:272-280, 454-472`; `Research_Proposal_02_pipeline_b0.md` mục 2.1.2, Bước 5)

**Bước 6. Typed graph**
- File/lệnh: `graph/materialize.py` (`labor-law-materialize-graph`). Kiểu cạnh khai báo ở `graph/schema.py:3-17`.
- Output: `graph_edges.jsonl` (chỉ cạnh `VERIFIED` có endpoint và provenance); `rejected_and_unresolved_ledger.jsonl`.
- UNKNOWN/CONFLICT: candidate, `UNKNOWN`, `CONFLICT` nằm trong ledger. `--demo-only` tạo graph không dùng cho normative.
- (nguồn: `README.md:290-324`)

**Bước 7. Corpus B0 và C1**
- File/lệnh: `chunking/b0_units.py` (`labor-law-build-b0-articles`), `chunking/logical_units.py` (`labor-law-build-logical-units`).
- Output:
  - B0: Điều-version đầy đủ, cửa sổ 512 từ chồng 64 từ (`chunking/b0_units.py:21-22`).
  - C1: logical unit cấp Khoản/Điểm, kèm `normative_retrieval_eligible`.
- UNKNOWN/CONFLICT: B0 chỉ được dùng khi `run.json` có `status=SUCCEEDED`; nếu `BLOCKED` thì giữ blocker. Unit C1 có nội dung đã xác minh nhưng chưa rõ thời gian vẫn được index; eligibility tính lúc truy vấn.
- (nguồn: `README.md:501-522, 468-472`)

**Bước 8. Index**
- File/lệnh: `indexing/metadata.py`, `sparse.py`, `b0_dense.py`, `provision.py` (`labor-law-build-provision-indexes`, có `--prepare-only` và `--finalize-only`).
- Output: ba kênh metadata/exact, BM25, dense; manifest khóa model revision.
- Dense C1 chia window theo `max_seq_length` của model, overlap `min(256, max_seq_length//4)`. (nguồn: `src/labor_law_rag/indexing/dense.py:28, 172-176`)
- Lệnh từ chối ghi đè thư mục run đã có.
- (nguồn: `README.md:524-700`)

**Bước 9. Gói runtime**
- File/lệnh: `corpus/export.py` (`labor-law-export-corpus`), `scripts/kaggle_qa_server.py`, `scripts/kaggle_provision_index.py`.
- Manifest: `data/manifests/expand/runtime_current.json` (pointer runtime) và `content_indexes_current.json` (pointer corpus/index/graph).
- `EXPORTED_VERIFIED` chỉ xác nhận toàn vẹn kỹ thuật, không xác nhận hiệu lực pháp lý.
- (nguồn: `README.md:33-37, 789-819`)

**Gói đóng băng thực tế dùng cho train và eval:** snapshot "C1 v49", với `FREEZE.json` ghi sha256 từng file, trên Kaggle `phctontrn/vn-labor-law-rag-c1-v49` và HF `sin0235/vn-labor-law-rag-c1-v49` (cả hai private). (nguồn: `docs/DATA_CARD.md`; `docs/team/toan/TRANG_THAI.md` mục "Đã bàn giao")

---

## 4. PIPELINE RUNTIME CỦA B0 VÀ C1 (so song song)

**Nguồn chung:**
- B0: `Research_Proposal_02_pipeline_b0.md` mục 2.2 (từ dòng 223); `src/labor_law_rag/retrieval/b0_pipeline.py`.
- C1: `Research_Proposal_03_c1.md` mục 2.3; `src/labor_law_rag/retrieval/c1_pipeline.py:1230-1700`.

| Bước | B0 (baseline) | C1 (đề xuất) |
|---|---|---|
| Đơn vị truy xuất | Điều-version; cửa sổ structure-blind 512 từ, chồng 64 từ (`chunking/b0_units.py:21-22`) | Logical unit cấp Khoản/Điểm (cấp Điều nếu không có đơn vị con), kèm structural context; Action/relation có span là unit riêng |
| Tách vấn đề | Không. QueryPlan chỉ để audit; ngày và tình tiết vào prompt nhưng không dùng để lọc (`README.md:623-627`) | `compile_query` theo rule và regex (`retrieval/query_compiler.py:1` "quy tắc xác định"; tách mệnh đề và issue ở `:159-160`) |
| Lọc hiệu lực | Không có temporal filter | Tính eligibility trước mọi kênh; chỉ `eligible_row_ids` được truyền vào exact/BM25/dense (`c1_pipeline.py:1456-1475`). Không còn version nào eligible thì trả `INSUFFICIENT_EVIDENCE` mà không gọi encoder (`README.md:724-725`) |
| Kênh exact-reference | Có | Có, `limit=100` (`c1_pipeline.py:1457-1463`) |
| Kênh BM25 | Có (`bm25s`) | Có, `limit=100` (`c1_pipeline.py:1464-1466`) |
| Kênh dense | BGE-M3 chưa fine-tune (`indexing/b0_dense.py`) | BGE-M3 `5617a9f6…` (`c1_pipeline.py:66-67`); các mốc Q2 thay ở đây; C1-BM25 tắt kênh này (`dense_enabled`) |
| Gộp cửa sổ | Lấy max theo Điều-version trong từng kênh trước RRF | Gộp window về unit |
| Weighted RRF | Trọng số exact:dense:BM25 = 3:2:1, k=60, tối đa 100 (`retrieval/_ranking.py:10-11, 89`) | Như B0 (`c1_pipeline.py:1488-1494`) |
| Mở rộng graph | Không | Có (chi tiết dưới bảng) |
| Pool trước rerank | `B_pre=100` Điều-version | `B_pre=100` provision version (`c1_pipeline.py:78`, kiểm ở `:1557-1558`) |
| Reranker | `BAAI/bge-reranker-v2-m3` `953dc6f6…`, tối đa 100 nguồn (`retrieval/reranker.py:13-15`) | Như B0 (`c1_pipeline.py:68-69`) |
| Chọn bằng chứng | Lấy window theo thứ hạng, bỏ span trùng, thêm khi còn token budget (`README.md:625-627`) | Chọn theo vai trò, issue, đường đi và ngân sách token, có quay lui giới hạn `_MAX_SELECTION_STATES = 256` (`retrieval/c1_evidence.py:1, 58`) |
| Tokenizer đếm context | `Qwen/Qwen3-8B-AWQ` `4da05a8e…` (`b0_pipeline.py:36-37`) | Như B0 (`c1_pipeline.py:76-77`) |
| Context budget | Bắt buộc truyền; README ví dụ 4096 | 4096 trong lượt eval C1-mmBERT (`bao_toan_2026-11-05.md` mục 8.1) |

**Mở rộng graph của C1:**
- **Giới hạn** (`configs/retrieval/c1_full.json`): `max_hops=2`, `max_nodes=100`, `candidate_budget=100`, `expansion_node_budget=200`, `max_paths=200`, `max_physical_steps=4`, `max_nodes_examined=2000`, `max_edges_examined=10000`.
- **Loại node:** `SOURCE_ARTIFACT`, `DOCUMENT`, `PROVISION_IDENTITY`, `PROVISION_VERSION`, `LEGISLATIVE_ACTION` (`retrieval/graph.py:34-36`).
- **Loại cạnh:** `CONTAINS`, `STRUCTURAL_PARENT`, `HAS_VERSION`, `ASSERTED_BY`, `AFFECTS`, `CREATES_VERSION`, `ENDS_VERSION`, `VERSION_SUCCESSION`, `REFERENCES`, `DETAILS_OR_GUIDES`, `DEFINES_OR_EXPLAINS`, `LEGAL_BASIS`, `CONSOLIDATES` (`graph/schema.py:3-17`).
- **Cách duyệt** (`retrieval/graph.py:88-126`):
  - Chỉ đi qua các cạnh mà vai trò bằng chứng của issue yêu cầu.
  - Chiều INCOMING chỉ cho phép một tập cạnh nhất định.
  - `LEGAL_BASIS` và `CONSOLIDATES` chỉ dùng làm ngữ cảnh.
- Mở rộng xong thì kiểm eligibility lại cho từng endpoint. (nguồn: `README.md:734-736`)

**Phần sinh câu trả lời** (chỉ mô tả, ngoài phạm vi đánh giá):
- Generator `Qwen/Qwen3-32B-AWQ` chạy qua `transformers` (`generation/qa.py:231-235`); `llguidance==1.3.0` ràng buộc schema lúc sinh; greedy decoding, seed 42.
- Chỉ C1 có NLI verifier `MoritzLaurer/mDeBERTa-v3-base-mnli-xnli` (`generation/verifier.py:17`), hiệu chỉnh trên `uitnlp/ViANLI` (`generation/calibration.py:166, 220`), kèm một lần repair.
- B0 sinh đúng một lần.
- Web: FastAPI và uvicorn trên Kaggle, mở ra ngoài qua Cloudflare Tunnel.
- (nguồn: `README.md:7-39`)

---

## 5. DỮ LIỆU

### 5.1. Corpus (C1 v49)

Nguồn: `docs/DATA_CARD.md` mục Corpus. **[ĐÓNG BĂNG 01/11/2026]**

**Quy mô:**
- 26.103 unit: 25.623 `PROVISION_VERSION`, 273 `LEGISLATIVE_ACTION`, 207 `RELATION_SUMMARY`.
- Units sha256 `03e73f25…`. Hash này khớp `units_sha256` trong `freeze_dense_rerank_143_v1/.../source_manifest.json`.

**Trạng thái xác minh:**

| Trạng thái | Số unit |
|---|---|
| `CANDIDATE_TRANSITION_UNRESOLVED` | 25.447 |
| `VERIFIED_LEGISLATIVE_TRANSITION` | 449 |
| `SOURCE_SPAN_VERIFIED_TEMPORAL_UNRESOLVED` | 207 |

**Hiệu lực:**
- 13.525 phiên bản có `valid_to`; 12.098 phiên bản chưa có.
- `valid_from` trải từ 1961-11-23 đến 2026-07-01.
- Chỉ 167 identity có hơn một phiên bản.

**Index đi kèm:**
- B0: 4.060 Điều, 4.994 cửa sổ.
- Dense C1: BGE-M3, 26.107 vector.
- Đường dẫn trong gói: `corpus/` (units, metadata, BM25, graph), `runtime/` (code, index C1 đủ dense, index B0).

**Ghi chú về tái lập:** chạy lại stage3 tạo lại đúng 26.103 `unit_id`, nhưng 5.768 unit khác `retrieval_text`. Vì vậy bản trong gói là bản đóng băng.

**KHÔNG XÁC MINH ĐƯỢC tại máy:** không có file units để đếm lại.

### 5.2. Dữ liệu train

**Bộ v2.** Mô tả trong DATA_CARD. (nguồn: `docs/DATA_CARD.md` mục Train pairs; `docs/team/sang/TRANG_THAI.md` mục "Dữ liệu train từ Toàn")

**Nguồn câu hỏi:**
- Q&A chính thức từ chinhsachonline.chinhphu.vn. Pool có 486 câu đủ điều kiện, split thành 178 EVAL / 252 TRAIN / 56 bỏ. (nguồn: `docs/team/toan/TRANG_THAI.md` mục "Đã xong")
- Câu tổng hợp do Qwen3-14B-AWQ sinh (revision `31c69efc…`, vLLM 0.32.0, temperature 0,7) từ 15.845 seed, cộng 8 câu cho mỗi seed trong 162 seed có thể sinh N_TEMP. Sau lọc còn 15.710 câu.

**Cơ cấu `pairs.jsonl` (mỗi file 15.732 câu):**

| Nhóm | Số câu |
|---|---|
| train, OFFICIAL_QA | 142 |
| dev, OFFICIAL_QA | 41 |
| train, SYNTHETIC | 14.463 |
| dev, SYNTHETIC | 1.086 |

- Train = 14.605 câu (`configs/training/dense/base.yaml`, comment ở khóa `eval.every_steps`: "14.605 câu train / 64").

**Nhãn yếu:** mọi positive là `WEAK_TRAIN_LABEL`.
- Với Q&A chính thức: positive được chọn bằng `QUOTE_ANCHOR` hoặc `ANSWER_OVERLAP` (độ phủ trigram), cộng mọi unit cùng văn bản.
- Với câu tổng hợp: positive là unit seed.

**Bộ v3 / "luna".** P1 bước 812 và các lượt mmBERT v3 train trên bộ này; DATA_CARD **không mô tả** nó.
- File `pairs_luna_dense.jsonl`: 11.315 câu, có thêm loại negative `N_DENSE`; nằm trên dataset `llllluuuuu/tlcn-dev-extra-source-qa-20261105`.
- File `pairs_luna_v2.jsonl`: cùng câu, không có N_DENSE.
- Dev phụ `dev_source_qa.jsonl`: 88 câu lấy từ **ViLegalExperts**, đánh dấu `DEV_ONLY_CHECKPOINT_SELECTION_NOT_TRAIN_NOT_BENCHMARK`.
- Dev chính thức: 85 câu OFFICIAL; dev tổng hợp: 770 câu.
- Câu tổng hợp được sinh lại toàn bộ.
- (nguồn: `bao_toan_train_lan2_c1_mmbert_luna_nd_s11_dev_kernel_v1_2026-11-08.md:9-58`; `configs/training/dense/c1_mmbert_luna_nd.yaml:2, 16`; `configs/training/dense/base.yaml`, comment ở khóa `data.extra_root`)

### 5.3. Hard negative

**Định nghĩa** (nguồn: `docs/DATA_CARD.md` mục Train pairs; `src/labor_law_rag/evaluation/train_mining.py:1-20`; proposal `Research_Proposal_04_p1.md:89-115`):

| Loại | Định nghĩa |
|---|---|
| `N_LEX` | BM25 thứ hạng cao nhất, sau mask |
| `N_STRUCT` | Cùng văn bản, cùng Chương, khác Điều, không có quan hệ cấu trúc hoặc dẫn chiếu với positive; xếp theo BM25 |
| `N_TEMP` | Cùng identity, khác văn bản, không hiệu lực tại `query_time` |

**Mask chung loại:** cùng Điều positive, tổ tiên hoặc hậu duệ cấu trúc, dẫn chiếu `VERIFIED`, Điều được bảo vệ (eval/dev), và văn bản trùng sau chuẩn hóa.

**Lọc false negative:**
- Dùng BGE-M3 zero-shot, loại negative có cos ≥ 0,95 × cos lớn nhất của positive. N_TEMP được miễn.
- Sau lọc giữ tối đa 3 N_LEX, 2 N_STRUCT, 2 N_TEMP.
- Code: `artifacts/runs/expand/synthetic_qa_2026-11-01/fnfilter/fnfilter.py:21` (`RATIO = 0.95`).

**Số lượng trong `pairs.jsonl` (v2):**
- N_LEX 37.531, N_STRUCT 20.539, N_TEMP 1.028 (trên 1.017 câu train).
- 861 câu không còn negative nào và không tham gia loss.

**Bộ đối chứng `pairs_dpr.jsonl`:** mỗi câu 3 N_LEX, không lọc false negative.

### 5.4. Dữ liệu eval

**Ba bộ, tổng 487 câu = 178 + 176 + 133.** (nguồn: `docs/DATA_CARD.md` mục Bộ eval) **[ĐÓNG BĂNG v2, 02/11/2026]**
- `primary_official_qa`: 178 câu, chia panel CURRENT 50 (30 VERIFIED, 20 UNVERIFIED), MIXED 11, STALE 117.
- `legacy_fair_v32`: 176 câu, chỉ báo phụ vì đã lộ cho phát triển C1.
- `legacy_holdout_v1`: 133 câu, chỉ báo phụ vì cùng lý do.

**Gán gold:** cấp Điều, `AUTO_SOURCE_DERIVED` (Điều mà đáp án nguồn trích lúc đăng). (nguồn: `Research_Proposal_02_pipeline_b0.md:20`)

**Kiểm rò rỉ:**
- Bảo vệ ở cấp văn bản.
- Câu train gần trùng câu eval/dev (Jaccard trigram ký tự ≥ 0,90) bị bỏ.
- Giao giữa 126 Điều gold eval và Điều positive train bằng 0.
- Script dừng bằng assert nếu vi phạm.
- Giới hạn tự ghi: cả 178 câu nằm trong Điều của hai panel cũ, tức Điều đã lộ cho phát triển C1.
- (nguồn: `docs/DATA_CARD.md` mục Kiểm soát rò rỉ)

**ALQAC 2022:** benchmark ngoài, 4 văn bản, 1.377 Điều. Trên 62 câu, mọi biến thể đều đạt recall@10 = 1,0. (nguồn: `Research_Proposal_02_pipeline_b0.md:30, 213-215`)

**Panel thống nhất 143 câu:** xem mục 7 và mục 9.

### 5.5. Định dạng file

**Train pair:**

```json
{"query_id": "str", "query": "str", "query_time": "YYYY-MM-DD hoặc null", "split": "train | dev",
 "family_id": "str", "origin": "OFFICIAL_QA | SYNTHETIC", "positives": ["unit_id"],
 "negatives": [{"unit_id": "str", "type": "N_LEX | N_STRUCT | N_TEMP"}]}
```

- Hợp đồng chi tiết: `docs/TRAIN_PAIRS_CONTRACT.md`. (nguồn: `docs/DATA_CARD.md` mục Train pairs)
- Eval: `queries.jsonl` (`query_id`, `question`, `task_mode`) và `labels.jsonl` (`source_article_keys`, `source_quotes`…). Panel ở `eval/panels.jsonl`.

### 5.6. So với DATA_CARD

- Các số corpus, train v2 và eval trong proposal, `docs/team/*/TRANG_THAI.md` đều khớp DATA_CARD.
- Khác biệt: DATA_CARD chỉ mô tả train v2. Bộ v3/luna, dùng cho P1 trong bảng chính, không có trong DATA_CARD. Xem mục 9.

---

## 6. HUẤN LUYỆN DENSE

### 6.1. Các mốc Q2

Nguồn: `Research_Proposal_04_p1.md:13-19`.

| Mốc | Khe dense | Train |
|---|---|---|
| C1-BM25 | Rỗng | Không |
| C1-mmBERT | `jhu-clsp/mmBERT-base` `c5955035…`, mean pooling, `max_seq_length` 8192 | Bắt buộc, công thức "DPR có mask" |
| C1 | BGE-M3 gốc | Không |
| C1-AITeamVN | `AITeamVN/Vietnamese_Embedding`, dùng nguyên checkpoint | Không |
| P1 | BGE-M3 `5617a9f6…`, CLS pooling, 8192 | Bắt buộc, negative đề xuất |

- Nguồn cấu hình: `configs/training/dense/p1_bge_m3_proposed.yaml`, `c1_mmbert_v3_b128.yaml`.

### 6.2. Lưới 2×2

Nguồn: `Research_Proposal_04_p1.md:160-167`.

| | DPR có mask (`pairs_dpr.jsonl`) | Negative đề xuất (`pairs.jsonl`) |
|---|---|---|
| mmBERT | C1-mmBERT (`c1_mmbert_dpr.yaml`) | C1-mmBERT + dữ liệu đề xuất (`c1_mmbert_proposed.yaml`) |
| BGE-M3 | P1 − dữ liệu đề xuất (`p1_bge_m3_dpr.yaml`) | P1 (`p1_bge_m3_proposed.yaml`) |

- Ablation N_TEMP: `p1_bge_m3_no_ntemp.yaml`.
- **[CHƯA CÓ DỮ LIỆU]** Repo chưa có kết quả eval cho cả 4 ô.

### 6.3. Cấu hình train

Nguồn: `configs/training/dense/base.yaml`; `src/labor_law_rag/training/dense.py:1-20, 282, 387`; `losses.py:115-138`.

**Loss:**
- InfoNCE lấy trung bình trên các positive, mask negative theo từng câu: `logits = scores / temperature` (`losses.py:138`).
- Công thức: `Research_Proposal_04_p1.md:121-141`.

**Kỹ thuật bộ nhớ:**
- GradCache theo kiểu `CachedLossMixin` của sentence-transformers, mini-batch 8192 token.
- Gradient checkpointing; precision fp16; attention `sdpa`.

**Optimizer và lịch:**
- AdamW (β1 0,9, β2 0,999, ε 1e-8), weight decay 0,01, max_grad_norm 1,0.
- Warmup 115 bước, sau đó lr giữ hằng.

**Siêu tham số:**
- batch 64 câu.
- lr: BGE-M3 1e-5, mmBERT 8e-5.
- temperature: {0,02; 0,05}.
- seed: {11, 22, 33}.
- Không đặt trần epoch; dừng sớm sau 6 lần eval không cải thiện (patience 6), `min_delta` 0,005. File ghi rõ 0,005 là giá trị "TẠM THỜI, chưa có căn cứ đo".
- Eval dev mỗi 58 bước; ngân sách 11 giờ.

**Biến thể v3 mmBERT:** batch 128, warmup 58 bước, eval mỗi 29 bước. (nguồn: `configs/training/dense/c1_mmbert_v3_b128.yaml`)

### 6.4. Chọn checkpoint

**Luật đã khóa:** `select_by` = recall@10 trên dev OFFICIAL_QA; hòa thì xét MRR OFFICIAL_QA, rồi recall@10 SYNTHETIC; vẫn hòa thì lấy checkpoint ít bước hơn. (nguồn: `configs/training/dense/base.yaml`, khóa `eval.select_by`)

**P1 trong bảng chính:**
- Mô hình `sin0235/tlcn-p1-bge-m3-luna-v3-s11-step812`, bước 812, kernel `llllluuuuu/tlcn-p1-luna-v3-s11-r3/1`. (nguồn: `artifacts/runs/expand/eval_luna_2026-11-07/v3/best812_full/support/model_publication.json`)
- `publish_model.py:19-21` kiểm `state["best"]["step"] == 812`, tức đây là checkpoint `best/` mà trainer tự chọn theo dev.
- Proposal ghi "chọn theo dev trước khi chạy eval". (nguồn: `Research_Proposal_04_p1.md:152`; `Research_Proposal_02_pipeline_b0.md:22`)
- Dev dùng để chọn là dev của bộ v3, không phải 41 câu dev v2.
- **[CẦN BỔ SUNG]** Repo không có YAML train P1 v3, cũng không có log `trainer_state` của lượt này. Vì vậy chưa xác minh được: temperature, dev nào (85 OFFICIAL, hay có cả SOURCE_QA), và luật `select_by` cụ thể.

**C1-mmBERT bộ v2** (`c1_mmbert_proposed`, 3 seed):
- Theo dev, temperature 0,05 được chọn.
- OFFICIAL recall@10 dev: 0,207 ± 0,044.
- `best/` của từng seed: bước 522, 290 và 58.
- (nguồn: `bao_toan_2026-11-05.md` mục 7)

### 6.5. Phân công

Nguồn: `docs/team/PHAN_CONG_TRAIN_DENSE.md` mục 1.
- **Toàn:** train P1, ô DPR của BGE-M3, ablation N_TEMP; khóa ngân sách; chấm điểm; đóng băng dữ liệu; kết luận Q2.
- **Sáng:** train C1-mmBERT và ô DPR của mmBERT; trainer, loader và test CPU trong `training/`.
- **Cả hai:** mỗi người tự dựng bundle C1 và chạy eval cho checkpoint của mình.

---

## 7. ĐÁNH GIÁ

### 7.1. Scorer của bảng chính

- File: `artifacts/runs/expand/eval_luna_2026-11-09/replay_pub/score_replay.py`, sha256 `9ebbc659…`.
- Trạng thái scorer tự ghi: `PRELIMINARY_UNFROZEN_SCORER`. **[NHÁP]**
- (nguồn: `freeze_dense_rerank_143_v1/freeze_dense_rerank_143_v1/source_manifest.json`)

**Các scorer cũ:**
- `scripts/score_version_panels.py` và `scripts/score_paired_by_query.py`, dùng cho panel 30/178 câu ở mốc snapshot.
- Hai scorer này có thêm `correct_version_at_1` và `wrong_version_at_10`. (nguồn: `Research_Proposal_02_pipeline_b0.md:24`)

### 7.2. Định nghĩa metric

Nguồn: `score_replay.py:90-108`, header ở `:1-16`.

| Metric | Định nghĩa |
|---|---|
| `recall10` | \|{Điều trong 10 slot đầu} ∩ gold\| / \|gold\|. Unit không có Điều vẫn chiếm một slot (`ranked`, `:71-80`). Đây là điểm khác với recall chuẩn |
| `recall100` | Tính trên danh sách Điều đã bỏ None |
| `mrr10` | 1/rank của gold đầu tiên trong 10 slot |
| `complete50` | 1 nếu **mọi** Điều gold nằm trong top 50 Điều, ngược lại 0. Đây là chỉ số nhị phân theo câu |
| `temporal_invalid10` | Tỷ lệ Điều trong top 10 có trạng thái ENDED hoặc NOT_YET tại mốc chấm; UNVERIFIED báo riêng |

- Metric chấm ở cấp Điều, chưa phân biệt version.
- `temporal_invalid10` khác định nghĩa với `wrong_version_at_10` đóng băng. (`score_replay.py:11`)

### 7.3. Panel

Nguồn: `freeze_dense_rerank_143_v1/.../summary.json` khóa `checks`; `Research_Proposal_02_pipeline_b0.md:20-22`.

**`UNIFIED_AT_PUBLICATION`: 143 câu, 9 cụm family.**
- Thành phần: 30 câu panel A trừ 1 câu bị loại tại cổng, cộng 114 câu panel B (replay tại ngày đăng).
- Câu bị loại: `official-qa:0ca7c45e12b101da6914`, ngày đăng 2026-09-11, tức sau snapshot.
- Vai trò của panel A: 20 câu `DEVELOPMENT_EXPOSED`, 10 câu `NO_MATCH_DECLARED_INVENTORY`.

**Các panel khác:**
- `UNIFIED_clean_no_event_after_publication`: 138 câu, bỏ 5 câu có mốc sự kiện sau ngày đăng.
- `A_snapshot_reference_frozen`: 30 câu, chỉ để tham chiếu, không so số với bảng 143.

**Mốc chấm:**
- Mọi hệ thống họ C1 chạy với `legal_as_of` bằng ngày đăng Q&A. Đây chỉ là proxy, chưa phải ngày áp dụng của vụ việc.
- B0 dùng lượt đóng băng vì B0 không lọc thời gian.
- B0 được chấm cùng mốc t_q với C1 trên từng câu để ghép cặp.

### 7.4. Thống kê

- Bootstrap 10.000 lần, hạt giống 7, ghép cặp theo câu. (`score_replay.py:111-135`)
- CI báo ở ba mức: theo câu, theo `split_family_id` (9 cụm, gần như suy biến), và theo Điều gold nhỏ nhất của câu (40 cụm).
- Ước lượng điểm là trung bình gộp trên mọi câu của các cụm được lấy lại.

### 7.5. Kết quả trên 143 câu [NHÁP, đóng băng artifact để bàn giao, scorer chưa duyệt]

Nguồn: `summary.json`. Khớp với `Research_Proposal_04_p1.md:177-195`.

**Sau rerank:**

| Hệ thống | recall@10 | MRR@10 | complete@50 | recall@100 | temporal_invalid@10 |
|---|---|---|---|---|---|
| B0 | 0,2477 | 0,1452 | 0,4406 | 0,6195 | 0,5042 |
| C1-BM25 | 0,447 | 0,3155 | 0,5385 | 0,6125 | 0 |
| C1 | 0,5746 | 0,3592 | 0,7203 | 0,7861 | 0 |
| P1 (v3 bước 812) | 0,567 | 0,3531 | 0,8042 | 0,8584 | 0 |
| C1-AITeamVN | 0,5793 | 0,3505 | 0,8182 | 0,87 | 0 |

- Proposal làm tròn 3 chữ số; các số khớp `Research_Proposal_04_p1.md:189-195`.

**Hiệu số ghép cặp, theo câu** (khóa `paired`):

| So sánh | Metric (tầng) | Hiệu | CI95 | Thắng/Thua |
|---|---|---|---|---|
| C1 − B0 | recall@10 (sau rerank) | +0,3269 | [0,2599; 0,3957] | 62/0 |
| C1 − B0 | MRR@10 (sau rerank) | +0,214 | [0,1678; 0,262] | 79/0 |
| C1 − B0 | complete@50 (sau rerank) | +0,2797 | [0,2028; 0,3566] | 41/1 |
| C1-BM25 − C1 | recall@10 (sau rerank) | −0,1276 | [−0,19; −0,0688] | 5/28 |
| P1 − C1 | recall@100 (trước rerank) | +0,0653 | [0,0152; 0,1189] | 17/5 |
| P1 − C1 | recall@100 (sau rerank) | +0,0723 | [0,021; 0,1282] | 18/5 |
| P1 − C1 | recall@10 (sau rerank) | −0,0076 | [−0,0495; 0,035] | 7/10 |
| P1 − C1 | complete@50 (sau rerank) | +0,0839 | CI theo câu [0,021; 0,1469]; CI theo Điều gold [0,0; 0,1581] | 17/5 |
| P1 − C1-AITeamVN | recall@10 (sau rerank) | −0,0122 | [−0,0548; 0,0291] | 7/11 |

- Với P1 − C1 recall@100 trước rerank: CI theo Điều gold là [0,0; 0,1264], chạm 0.

**Ranh giới kết luận repo tự đặt** (`Research_Proposal_04_p1.md:199-212`):
- **Được kết luận:**
  - C1 hơn B0.
  - Khe dense có giá trị: C1-BM25 kém C1.
  - Fine-tune mở rộng recall@100, nhưng đây là chỉ số post hoc.
- **Không được kết luận:**
  - P1 hơn C1 ở top 10.
  - complete@50 của P1 so với C1 (chỉ là xu hướng).
  - Phân biệt P1 với C1-AITeamVN.

**C1-mmBERT:** chưa có trong bảng 143 câu.

---

## 8. FILE KẾT QUẢ / LOG / BÁO CÁO HIỆN CÓ

Ngày lấy theo mtime trên đĩa.

### 8.1. Gói kết quả chính

| Đường dẫn | Mô tả | Ngày |
|---|---|---|
| `freeze_dense_rerank_143_v1/freeze_dense_rerank_143_v1/summary.json` | Ba panel (143, 138, 30); metric và CI ghép cặp; `checks`; `limits`. Chưa commit, chỉ đọc | 2026-11-09 |
| `.../dense_pre_post_143.json` | Bảng 143 câu theo ba tầng: dense_only, trước rerank, sau rerank | 2026-11-09 |
| `.../source_manifest.json`, `freeze_receipt.json`, `HANDOFF_vi.md` | Checksum đầu vào và scorer; `FROZEN_FOR_HANDOFF`; ghi chú bàn giao | 2026-11-09 |

### 8.2. Báo cáo nháp ở thư mục gốc (chưa commit)

| Đường dẫn | Mô tả | Ngày |
|---|---|---|
| `bao_toan_2026-11-05.md` | Báo Toàn phần mmBERT: kết quả train v2 3 seed (dev); eval thử C1-mmBERT s11 trên 178 câu | 2026-11-07 |
| `bao_toan_eval_lan1_c1_mmbert_proposed_s11_t0p05_test_kernel_v3_2026-11-07.md` | Eval C1-mmBERT s11 t0,05 theo panel, trước và sau rerank (chưa ghép cặp) | 2026-11-09 |
| `bao_toan_train_lan2_c1_mmbert_luna_nd_s11_dev_kernel_v1_2026-11-08.md` | Train mmBERT trên bộ luna có N_DENSE; mô tả bộ v3/luna | 2026-11-08 |
| `bao_toan_train_v3_c1_mmbert_b64_s11_dev_kernel_v1_2026-11-09.md` | Train mmBERT v3, batch 64 (dev) | 2026-11-09 |
| `bao_toan_train_v3_c1_mmbert_b128_s11_dev_kernel_v1_2026-11-09.md` | Train mmBERT v3, batch 128 (dev) | 2026-11-09 |
| `bao_toan_phan_tich_warmup_bao_hoa_v3_b64_b128_s11_2026-11-09.md` | Phân tích warmup và bão hòa của b64/b128 | 2026-11-09 |
| `plan.md`, `plan_cong_viec.md`, `plan_sang_trien_khai.md`, `quyet_dinh_toan_2026-11-02.md` | Kế hoạch và quyết định | 01–04/11 |

### 8.3. Thư mục `artifacts/runs/expand/` (có commit)

| Đường dẫn | Mô tả | Ngày |
|---|---|---|
| `train_dense_2026-11-03/output/` | Smoke v1–v3, memprobe, vramdiag, resume_r2, tf_version_check, backbone_check (`report.json`, `metrics.jsonl`, `kaggle.log`, các file `*.md`) | 2026-11-04 |
| `eval_luna_2026-11-07/v3/best812_full/` | Code kernel eval P1 bước 812 trên 158 câu (`selection158.json`, `model_publication.json`). **Không có `output/`** | 2026-11-09 |
| `eval_luna_2026-11-09/{replay_pub,replay_a29,q2_pub}/` | Code replay tại ngày đăng, scorer `score_replay.py`, kernel BM25/AITeamVN | 2026-11-09 |
| `eval_c1_mmbert_2026-11-07/` | `build_kernel.py`, `run_eval.py` của eval C1-mmBERT | 2026-11-07 |
| `eval_runtime_2026-11-01/` | Kernel dựng dense C1 và AITeamVN; `eval_full`, `eval_q2_notrain` | 2026-11-02 |
| `official_qa_pool_2026-11-01/`, `synthetic_qa_2026-11-01/` | Code dựng pool QA, split, seed, sinh câu, fnfilter | 02–09/11 |
| `wseg_check_2026-11-02/` | Kiểm tách từ (chỉ thấy trong `ls`) | 2026-11-02 |

### 8.4. Tài liệu trong `docs/`

| Đường dẫn | Mô tả | Ngày |
|---|---|---|
| `docs/reports/Bao_cao_tong_ket_ket_qua_2026-10-29.md`, `Giai_dap_chuyen_sau_...`, `Tong_ket_va_cau_hoi_phan_bien_...` | Báo cáo tổng kết cũ, trước khi chốt dữ liệu ngày 01/11 | 2026-10-29 |
| `docs/reports/expand/evaluation_protocol.md`, `temporal_evidence_gold_protocol_2026-10-17.md` | Protocol đánh giá | 2026-11-02 |

### 8.5. Không có trên máy nhưng được tham chiếu

- `artifacts/reports/expand/eval_unified_2026-11-09/multi_v13.json`: proposal tham chiếu ở `Research_Proposal_04_p1.md:214`. Gói freeze ghi `recomputed_summary_matches_multi_v13: true`.
- `artifacts/reports/expand/current_verified_2026-11-08/`.
- `data/processed/expand/evaluation/eval_freeze_2026-11-0{2,9}_v{2,3}/`.
- `tmp/eval_out/`: `docs/team/toan/TRANG_THAI.md` ghi là ngoài Git.
- `artifacts/runs/expand/eval_freeze_c1_v49_2026-11-02/`.
- `.scratch/kaggle_out/`: log cục bộ của Sáng, chưa liệt kê chi tiết.

---

## 9. MÂU THUẪN VÀ ĐIỂM CHƯA RÕ

### 9.1. Bốn điểm CLAUDE.md mục 6 yêu cầu kiểm

1. **15.732 câu là train hay train + dev?**
   - **Đã rõ: train + dev**, và đây là số của bộ **v2**.
   - Phép cộng: 142 + 41 + 14.463 + 1.086 = 15.732 câu mỗi file. (`docs/DATA_CARD.md` mục Train pairs)
   - Train riêng là 14.605 (`configs/training/dense/base.yaml`, comment ở khóa `eval.every_steps`).
   - Lưu ý: P1 trong bảng chính train trên bộ v3/luna (11.315 câu), không phải bộ v2 (xem 9.2.a).

2. **487 câu eval gồm những bộ nào?**
   - **Đã rõ:** 487 = 178 (`primary_official_qa`) + 176 (`legacy_fair_v32`) + 133 (`legacy_holdout_v1`). (`docs/DATA_CARD.md` dòng tóm tắt tiếng Anh và mục Bộ eval)
   - ALQAC (62 câu) **không** nằm trong 487. Giả thuyết "178 + ALQAC 62 + bộ thứ ba" trong CLAUDE.md mục 6 là không đúng.

3. **Vì sao 143 câu so với 178?**
   - Panel thống nhất = 29 câu CURRENT_VERIFIED (30 trừ 1 câu có ngày đăng 2026-09-11, sau snapshot) + 114 câu `REPLAY_AT_PUBLICATION`. (`summary.json` khóa `checks`; `Research_Proposal_02_pipeline_b0.md:22`)
   - 114 câu replay gồm 107 câu STALE và 7 câu MIXED có mọi Điều gold còn hiệu lực tại ngày đăng. (`Research_Proposal_02_pipeline_b0.md:20`)
   - Phần bị loại: 178 − 143 = 35 câu:
     - 20 câu CURRENT_UNVERIFIED (16 trong số đó có gold `end_bound=UNKNOWN`, C1 không thể truy xuất được);
     - 1 câu CURRENT_VERIFIED bị loại tại cổng;
     - 14 câu (10 STALE, 4 MIXED) có Điều gold không hợp lệ tại ngày đăng, cần xem lại.
   - Phép cộng 20 + 1 + 14 = 35 là mình tự cộng từ các số repo ghi. **[CẦN BỔ SUNG]** Xác nhận danh sách loại chính thức trong `eval_freeze_2026-11-09_v3/label_audit.jsonl`; file này không có trên máy.

4. **Checkpoint P1 bước 812 chọn theo tiêu chí nào, trên tập nào?**
   - Là `best/` do trainer tự chọn theo dev trong lúc train. (`publish_model.py:19-21`; `Research_Proposal_04_p1.md:152`)
   - Repo không có YAML train và log của lượt P1 v3, nên **không xác minh được** dev nào và luật `select_by` nào đã được dùng.
   - Nguy cơ rò rỉ trực tiếp thấp, vì dev và eval tách Điều (`docs/DATA_CARD.md` mục Kiểm soát rò rỉ). Nhưng:
     - `summary.json` khóa `limits` ghi "Checkpoint P1 bước 580 (đã báo cáo) và bước 812/754 (chọn theo dev) cùng được liệt kê", tức có ít nhất ba checkpoint P1 từng xuất hiện;
     - quyết định chọn bảng 143 câu được đưa ra sau khi đã xem kết quả (`Research_Proposal_04_p1.md:212`).

### 9.2. Mâu thuẫn và điểm chưa rõ khác

a. **DATA_CARD không khớp dữ liệu train của P1 trong bảng chính.**
- DATA_CARD và proposal mô tả bộ v2 (15.732 câu, 3 loại negative).
- P1 bước 812 tên là "luna-v3"; bộ v3/luna có 11.315 câu và thêm loại negative `N_DENSE` mà proposal 2.4.3 không nêu. (`bao_toan_train_lan2_...md:21-22, 51`)

b. **ViLegalExperts.**
- Proposal ghi ViLegalExperts "không được dùng" (`Research_Proposal_01_problem.md:17`; `Research_Proposal_04_p1.md:115`).
- Bộ v3 lại có `dev_source_qa.jsonl` gồm 88 câu từ ViLegalExperts, dùng cho chọn checkpoint (`bao_toan_train_lan2_...md:23`).
- Cần biết nhóm này có tham gia chọn P1 bước 812 hay không.

c. **Số "11.389 cặp tổng hợp".**
- Proposal ghi con số này (`Research_Proposal_04_p1.md:171`).
- Mình không tìm thấy 11.389 ở bất kỳ tài liệu dữ liệu nào. Các số có trong repo là 14.463 (v2) và 11.315 câu (v3, gồm cả OFFICIAL).

d. **Hai bộ metric chính khác nhau.**
- `Research_Proposal_02_pipeline_b0.md:24` nêu chỉ số chính là `correct_version_at_1`, `mrr_at_10`, `article_recall_at_10`, `complete_evidence_recall_at_50`, `wrong_version_at_10`.
- Bảng 143 câu dùng `recall10`, `mrr10`, `complete50`, `recall100`, `temporal_invalid10`: không có `correct_version_at_1`, và chấm ở cấp Điều.
- Cần chốt bộ nào là chính thức cho báo cáo.

e. **Số hop của graph.**
- Proposal ghi "một hop là cấu hình khởi tạo; hop thứ hai được dùng khi cần" (`Research_Proposal_03_c1.md:94`).
- Config chạy thật là `max_hops: 2` (`configs/retrieval/c1_full.json`).
- Có thể không mâu thuẫn, nếu hop 2 chỉ mở có điều kiện. Cần đọc kỹ `retrieval/graph.py:expand_from_seeds` để xác nhận.

f. **recall@100 của P1 lấy ở tầng nào.**
- Proposal báo 0,065, CI [0,015; 0,119]: khớp tầng **trước rerank**.
- Sau rerank là 0,0723.
- Proposal không ghi rõ tầng; CI theo Điều gold của tầng trước rerank chạm 0.

g. **`fnfilter.py` có thể đã khác bản đã chạy.**
- DATA_CARD ghi `fnfilter.py` là đúng file đã chạy (sha khớp receipt).
- Bản trong repo hiện có logic `N_DENSE` (`fnfilter.py:22-25, 51`), mtime 2026-11-09, nên có thể đã khác bản đã chạy cho v2. **[CẦN BỔ SUNG: kiểm sha]**

h. **Proposal tham chiếu file không có trong workspace.**
- `artifacts/reports/...`, `data/processed/.../eval_freeze_*`.
- Chỉ đối chiếu gián tiếp được qua gói freeze 143 câu.

i. **Trạng thái C1-mmBERT.**
- Có eval thử 1 seed trên bộ v2 (`bao_toan_eval_lan1_...md`) và nhiều lượt train v3 (dev).
- Chưa có lượt replay tại ngày đăng, chưa vào bảng 143 câu, chưa chấm ghép cặp.

j. **Đơn vị chọn trong tóm tắt bảng 143 câu.**
- `summary.json` khóa `limits` ghi "115/116 câu panel B cùng một family", trong khi panel B có 114 câu.
- Proposal dòng 22 cũng ghi "115 trong 116 câu panel replay".
- Chưa rõ 116 và 114 lệch nhau vì sao; có thể do 2 câu bị loại sau đó. **[CẦN BỔ SUNG]**

### 9.3. Câu hỏi cần bạn trả lời (lý do thiết kế code không cho biết)

1. **RRF 3:2:1, k=60.** Proposal chỉ ghi 3:2:1 lấy theo LegalSearch-R1, còn k=60 theo Cormack và cộng sự, và "chưa được xem là tối ưu" (`Research_Proposal_02_pipeline_b0.md:278-295`). Có khảo sát trên dev không? Nếu không, ghi là cấu hình khởi tạo.
2. **Cửa sổ B0 512 từ, chồng 64 từ.** Không tìm thấy lý do. **[CẦN BỔ SUNG: lý do thiết kế]**
3. **`B_pre=100`.** Proposal dẫn DRiLL [15], đồng thời nói "chưa chứng minh cutoff tối ưu". Còn lý do nào khác?
4. **Chọn BGE-M3 làm encoder gốc.** Proposal chỉ ghi "có cơ sở từ nghiên cứu đa ngôn ngữ [8]". Có lý do khác không, ví dụ 8192 token, đa ngôn ngữ, được FlagEmbedding hỗ trợ?
5. **Chọn mmBERT thay PhoBERT.** Đã có lý do đo được: 62,2% unit không chia được window với PhoBERT (`Research_Proposal_04_p1.md:23`). Vì sao không chọn `xlm-roberta-base`, vốn chỉ được ghi là dự phòng?
6. **Ngưỡng lọc false negative 0,95; giới hạn 3/2/2 negative mỗi loại.** Proposal nói ngưỡng "chọn trên dev rồi khóa", nhưng repo không có bằng chứng đã chọn trên dev.
7. **Patience 6 và `min_delta` 0,005.** Base.yaml tự ghi là "không có căn cứ công bố" và "tạm thời". Có muốn ghi điều này vào báo cáo không?
8. **Bộ v3/luna.** Vì sao làm bộ mới, vì sao thêm N_DENSE, vì sao dùng ViLegalExperts cho dev? Báo cáo nên mô tả v2 hay v3 là bộ dữ liệu đóng góp chính?
9. **P1 bước 812.** Chọn trên dev nào: 85 OFFICIAL, có SOURCE_QA không? Temperature bao nhiêu? Vì sao bảng cũ dùng bước 580?
10. **Context budget 4096 token, tokenizer Qwen3-8B dùng cho đếm context trong khi generator là 32B.** Lý do?
11. **Bảng chính 143 câu thay panel 30 câu.** Lý do chuyển đổi (quyết định 09/11/2026) đã ghi trong proposal. Nhóm có muốn báo cả hai bảng không?
12. **Đường dẫn file lý thuyết, `docs/references.md`, `docs/outline.md`, `docs/rubric.md`.** Cả bốn hiện **không tồn tại** trong repo.

### 9.4. Tóm tắt thứ cấp `docs/00_overview_tu_nguoi_dung.md`

**Không áp dụng:** file này không tồn tại trong repo (kiểm ngày 2026-11-11).
