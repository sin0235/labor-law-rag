# Hợp thức hóa interim expand và phát hành lại B0 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Chốt một lineage `expand/2026-09-04` có nguồn hợp lệ, giữ nguyên 791 quyết định review A, phát hành lại corpus B0 và ba index cùng checksum, rồi dọn output tạm có thể tái tạo mà không mất bằng chứng.

**Architecture:** Dùng manifest nguồn augmented hiện hành làm mốc kiểm toán, truy ngược đến producer đầu tiên có input khác checksum, sửa tại owner và dựng lại chuỗi phụ thuộc trong một thư mục `tmp` mới. Kiểm packet review và toàn bộ index trước khi chuyển một bộ artifact nhất quán vào đường dẫn active; lưu bộ cũ và nhật ký để rollback. Không thêm orchestration CLI công khai.

**Tech Stack:** Python >=3.11, các CLI hiện có trong `pyproject.toml`, SHA-256, pytest, Ruff, Kaggle GPU cho BGE-M3.

**Spec:** `docs/architecture/2026-09-25-expand-data-flow-audit-plan.md`, `docs/architecture/2026-09-25-offline-gate-lifecycle-design.md`, `docs/DOUBLE_REVIEW_MANUAL_REVIEW_RULES.md`, và yêu cầu bảo toàn review A trong hội thoại.

## Quyết định phạm vi bổ sung (2026-09-26)

Theo [ADR-2026-09-26](ADR-2026-09-26-b0-no-main-article-scope.md), snapshot này loại source versions thuộc toàn bộ văn bản không có ARTICLE chính khỏi comparison universe của cả B0, C1 và P1; coverage ghi reason `DOCUMENT_HAS_NO_MAIN_ARTICLE_STRUCTURE`. Logical units C1/P1 vẫn được giữ cho retrieval/audit, nhưng primary metrics phải áp dụng cùng exclusion ledger. Khoản/Điểm thiếu ARTICLE ancestor trong văn bản có ARTICLE chính vẫn là blocker; không dựng ARTICLE giả.

## Global Constraints

- Chỉ xử lý namespace `expand`, snapshot `2026-09-04`; B0 không dùng temporal eligibility, C1/P1 vẫn phải fail-closed với `UNKNOWN`/`CONFLICT`.
- Catalog active: `data/interim/expand/catalog/2026-09-04/augmented/expanded.json` (SHA-256 `c687459c...`). Manifest active: `data/manifests/expand/augmented/official_sources_2026-09-04.json` (SHA-256 tại lúc khảo sát `0ce17585...`, 1.154 artifact). Đọc lại hash lúc thực thi.
- Raw artifact bất biến. Mọi nguồn mới phải có bản ghi manifest và checksum mới; không sửa JSONL generated, `run.json`, reviewer CSV hoặc master tại chỗ.
- Packet active: `data/interim/expand/double_review/2026-09-04/lineage_repair_2026-09-25/`. Giữ nguyên nội dung quyết định A và mọi `case_checksum`; bảo vệ cả công việc B nếu B bắt đầu trong lúc triển khai. Không tự điền B.
- Worktree hiện dirty; không `git reset`, `git clean`, force-add dữ liệu ignored, ghi đè thay đổi của người dùng hoặc force-push. Code dùng để dựng bản cuối phải có commit/patch snapshot truy vết được; GPU notebook phải chạy đúng commit đã khóa. `run-id` trong đường dẫn bên dưới là UUID4 tạo đúng một lần khi bắt đầu lượt thực thi.
- B0 có thể phát hành trước khi reviewer B hoàn tất nếu packet vẫn tương thích. Không cấp certificate normative, graph chuẩn hay công bố C1/P1 từ packet chưa reconcile.

## Review Focus

1. Cùng `artifact_key` nhưng byte SHA khác: giữ cả hai raw, đối chiếu source/revision/locator và chặn việc chọn một bản chỉ theo timestamp (Task 1).
2. Input của một case A đổi: không tự carry-forward quyết định; lập danh sách đúng các case bị ảnh hưởng và giữ nguyên packet A cũ (Task 2).
3. Source version có ancestor ARTICLE duy nhất được map. Container không phải ARTICLE, hậu duệ APPENDIX, và source version thuộc văn bản không có ARTICLE chính đã được ADR duyệt được ghi `OUTSIDE_ARTICLE_SCOPE` trong ledger. Khoản/Điểm ngoài phụ lục trong văn bản có ARTICLE chính mà thiếu ancestor phải thành blocker (Task 3).
4. Chỉ thay dense hoặc sai một trong ba SHA của bundle B0: metadata/BM25/dense không được coi là một release dùng được (Task 4–5).
5. `tmp` chứa raw byte hoặc output Kaggle duy nhất: cleanup phải giữ bản đó hoặc lưu vào archive có checksum trước khi xóa (Task 6).

## Số liệu mốc cần giải thích

| Hạng mục | Active hiện tại | Bản E2E/v9 |
|---|---:|---:|
| Manifest nguồn | `3b1db7...` trong B0/logical units (lineage 716 artifact) | `1efa83...` (1.154 artifact); manifest augmented active hiện là `0ce175...` |
| B0 source versions / Điều-version / windows | 26.585 / 5.335 / 6.602 | 26.575 / 5.335 / 6.602 |
| B0 windows SHA | `864984...` | `82acdf...` |
| Dense | receipt v7, khớp `864984...` | output v9 đã tải, khớp `82acdf...` |

Giữa hai manifest augmented 1.154 artifact: cùng 1.154 `artifact_key`, nhưng 112 key khác byte SHA, 438 artifact ID chỉ có ở mỗi phía và 716 artifact ID chung có `storage_path` khác. HEAD local lúc khảo sát là `6744bf65...`, còn dense v9 ghi commit `16265c4d...`; worktree có sửa đổi chưa commit nên code provenance phải được khóa lại trước rebuild. Tất cả 791 dòng A tham chiếu artifact SHA có trong cả hai manifest; 112 nguồn khác byte không chứa artifact SHA của dòng A. Điều này bảo vệ review A ở bước đầu, nhưng vẫn phải kiểm `case_checksum` và cột input của từng case sau rebuild.

Run điều phối gốc của E2E vẫn ghi `FAILED` tại parse structure; các stage cuối và dense v9 thành công riêng. Không dùng thư mục E2E như một release hoàn chỉnh.

Diff B0 hiện đo được: 16 source-version ID chỉ ở active, 6 chỉ ở E2E; 2.089 reason của record chung đổi từ `NO_ARTICLE_ANCESTOR` sang loại cụ thể, không đổi status; 24 ánh xạ Điều-version đổi; 2 article-version ID và 20 window ID thay thế. 5.333 Điều-version chung có content hash và danh sách source version bằng nhau; 6.582 cửa sổ chung có `retrieval_text` bằng nhau. Các số này là danh sách audit, không phải lý do tự động chọn E2E.

## Artifact và owner

- **Nguồn:** manifest augmented và raw theo `storage_path` của nó; `ingestion/catalog` chỉ sửa khi chứng minh nguồn hoặc manifest sai.
- **Corpus:** các stage từ extraction/identity/structure đến `reconstruction`, `promotion`, `domain_scope`, `domain_boundary`, `relation_intervals`, `logical_units`, `b0_articles`; chỉ sửa code của producer đầu tiên tạo lỗi. Các file có thể liên quan: `src/labor_law_rag/parsing/structure.py`, `src/labor_law_rag/temporal/reconstruct.py`, `src/labor_law_rag/cross_document/domain_scope.py`, `src/labor_law_rag/chunking/logical_units.py`, `src/labor_law_rag/chunking/b0_units.py` và test integration tương ứng.
- **Review:** packet A/B, master và raw evidence chỉ đọc; nếu cần lineage wrapper mới, tạo packet mới và báo cáo carry-forward, không sửa packet active tại chỗ.
- **Index:** `src/labor_law_rag/indexing/{metadata,sparse,dense}.py` và retrieval readers chỉ sửa nếu phát hiện trust-boundary check thiếu; ưu tiên dùng CLI/validator hiện có. Tạo `notebooks/kaggle_b0_dense.ipynb` từ wrapper E2E đã loại mọi output/token vì repo hiện chưa có notebook Kaggle; notebook chỉ clone code, cài dependency và gọi CLI.
- **Output mới:** `tmp/expand-interim-promotion-<run-id>/`; báo cáo cuối tại `artifacts/reports/expand/2026-09-04/interim_promotion/<run-id>/`. Nếu cần điều phối cutover, dùng script một lần `tmp/expand-interim-promotion-<run-id>/promote.py` với stdlib, không đăng ký CLI công khai. Dữ liệu và index vẫn nằm trong vùng Git ignore.

### Task 1: Khóa bằng chứng và chốt manifest nguồn

- [ ] Ghi `git rev-parse HEAD`, `git status --short`, diff của file task-owned, danh sách untracked, SHA của catalog, hai manifest, toàn bộ `run.json` active, B0/index, ZIP v9, packet A/B/master vào `inventory.json` trong run mới. Hash A cần giữ tại lúc khảo sát là `4866d284...` ở packet lineage repair; master `5b719358...`; case-set `482aa801...`.
- [ ] Kiểm 100% `storage_path`, byte SHA, catalog SHA và source metadata của 1.154 artifact trong manifest active. Ghi 112 key khác byte giữa active và E2E vào `source_diff.csv` cùng URL, revision, locator, cả hai SHA, content/extraction diff và quyết định có căn cứ.
- [ ] Kiểm 438 ID thay thế và 716 path thay đổi bằng khóa `artifact_key` + source identity; không đồng nhất record theo tiêu đề. Giữ bản raw của cả hai phía. Nếu manifest active sai, tạo manifest revision mới qua producer với audit trail; không sửa raw hoặc manifest hiện hành tại chỗ.
- [ ] Kết thúc Task 1 khi đã có đúng một manifest nguồn được chọn cho lần rebuild, tất cả artifact của nó đọc được và khớp SHA. Các nguồn còn tranh chấp ở trạng thái chưa xác minh, không đi vào path cần `VERIFIED`.

### Task 2: Chứng minh review A còn hiệu lực

- [ ] Đọc `docs/DOUBLE_REVIEW_MANUAL_REVIEW_RULES.md` và protocol packet active trước bất kỳ thao tác review. Sao lưu nguyên byte A/B/master cùng checksum trong archive chỉ đọc; không coi file `reviewer_A.csv` ở root hoặc `reviewer_A copy.csv` là packet active.
- [ ] Dựng candidate pre-review gate/master trong `tmp` từ manifest đã chọn. Join cả 791 case bằng `review_case_id`, tạo packet candidate theo code hiện hành rồi so `case_checksum` và toàn bộ cột input, `artifact_sha256`, locator/span, `allowed_decisions` với packet active. Xác minh byte SHA của artifact thực tế cho mọi case, không dùng output E2E làm evidence review.
- [ ] Nếu 791 case và input không đổi, giữ packet active và A nguyên byte; nếu chỉ wrapper lineage đổi, tạo migration record mới cùng phép so 791/791 và carry-forward chính xác review cells sang packet mới, không sửa bản cũ. Nếu case nào đổi evidence/checksum, lập `review_delta.csv` chỉ gồm các case đó; quyết định A cũ vẫn được lưu, nhưng case thay đổi không được tự xác nhận lại.
- [ ] Đọc lại trạng thái B ngay trước cutover; bảo toàn mọi review B đã được người thứ hai thực hiện. B đang 0/791 trong migration record khảo sát; không giả định số đó còn đúng lúc triển khai. Không seal normative snapshot khi double-review chưa reconcile.

### Task 3: Sửa owner và dựng corpus trong thư mục mới

- [ ] Lập producer → consumer inventory từ `run.json` theo kế hoạch audit; tìm stage đầu tiên có input SHA khác manifest/candidate canonical. Active `logical_units` và B0 hiện ghi `source_manifest.json=3b1db7...`, vì vậy tối thiểu hai stage này cần thay; nếu mismatch bắt đầu sớm hơn thì rebuild chuỗi từ producer đó.
- [ ] Khóa code dùng để rebuild: lấy đúng thay đổi task-owned, kể cả file untracked cần thiết, từ dirty worktree vào worktree/commit riêng; commit các file cần cho corpus/index và notebook wrapper trước lần build cuối. Không đưa các xóa/sửa tài liệu, `full_review.xls`, review CSV hoặc file ngoài task vào commit. Nếu cần Kaggle clone `main`, fetch/rebase và push fast-forward, kiểm remote SHA đúng commit; không force-push.
- [ ] Nếu audit phát hiện bug, viết một test tái hiện ở owner rồi sửa: ancestor Điều, document identity, source provenance, Action, hoặc scope/temporal. Kiểm 42 blocker của lượt E2E đầu bằng source path thật; `NO_ARTICLE_ANCESTOR` ngoài các loại exclusion hợp lệ phải fail-closed. Áp dụng exclusion được ADR duyệt cho toàn bộ văn bản không có ARTICLE chính; giữ exclusion ledger có document/source ID và path, và loại cùng tập khỏi primary comparison universe B0/C1/P1. Không đổi `UNKNOWN` thành open-ended hay dựng ARTICLE để qua gate.
- [ ] Chạy lại các CLI hiện có trong README/`pyproject.toml` theo DAG, từ producer đầu tiên bị ảnh hưởng đến `logical_units` và `labor-law-build-b0-articles`; mỗi output stage ghi vào thư mục mới dưới run root. Sau mỗi stage kiểm `SUCCEEDED`, input/output SHA, snapshot, catalog và manifest. Không trộn stage active với stage temp khác lineage.
- [ ] B0 gate: `blocker_count=0`, mọi source version có đúng một coverage outcome và reason, các derivation/source element indexes truy được, cửa sổ 512 từ chồng 64 phủ toàn Điều, `retrieval_text` chỉ có DOCUMENT/ARTICLE/TEXT. So lại 16+6 ID, 24 mapping, 2 article ID, 20 window ID và exclusion ledger với mốc; ghi riêng 54 văn bản tạo 908 Khoản/Điểm blocker ban đầu. Coverage cuối ghi 1.065 source versions theo reason `DOCUMENT_HAS_NO_MAIN_ARTICLE_STRUCTURE` trên 62 identity `document_id`/61 số hiệu văn bản; 22 trong số đó là version bị map nhầm trước đây ở ba văn bản chỉ có ARTICLE dưới `APPENDIX`. Xác nhận primary comparison universe B0/C1/P1 áp dụng cùng exclusion. Mọi delta mới có record và source span. Rerun cùng input phải byte-identical với các file nội dung, bỏ qua run ID/timestamp.

### Task 4: Dựng và xác minh đủ ba kênh B0

- [ ] Chạy `labor-law-build-metadata-index` rồi `labor-law-build-sparse-index` trên đúng `logical_retrieval_units.jsonl` B0 mới, output dưới run root. Cả hai manifest phải ghi cùng SHA cửa sổ, đúng `expand/2026-09-04`, số row/document bằng số cửa sổ B0 và đọc lại được bằng retriever thật.
- [ ] Đóng gói đúng B0 `run.json`, `coverage_report.json`, windows và `input_manifest.json` có checksum; upload Kaggle Dataset riêng tư. Notebook trung gian trong repo clone commit đã khóa bằng `GIT_ASKPASS`, cài `.[dense]`, gọi CLI và đóng gói output; kiểm JSON notebook và quét output không có token. Preflight Kaggle Internet/GPU/secret `GH_TOKEN`, rồi push kernel, theo dõi status và tải đúng version/output vào run root. Nếu secret service lỗi như run v10 thì dừng, không chuyển CPU hay công bố artifact dở dang.
- [ ] V9 hiện là artifact chẩn đoán. Chỉ tái sử dụng nếu toàn bộ input SHA trong dense manifest (windows, B0 run, coverage, input manifest), model revision, mapping và code provenance khớp bản cuối. Với manifest hiện hành `0ce175...` và v9 `1efa83...`, dự trù chạy Kaggle lại; không sửa receipt v7 để giả v9 là output active.
- [ ] Kiểm ZIP, SHA từng file, ma trận `N × 1024` `float32` hữu hạn và L2≈1, unit/article mapping N hàng, model revision `5617a9f61b028005a4858fdac845db406aefb181`, git SHA và thời gian GPU. Nạp exact/BM25/dense, thử truy vấn, collapse từng kênh về Điều-version bằng điểm cửa sổ cao nhất rồi mới weighted RRF 3:2:1.

### Task 5: Promote có rollback

- [ ] Lập `promotion_manifest.json`: danh sách **chính xác** các stage thay đổi và `artifacts/indexes/expand/2026-09-04/b0/{metadata,sparse,dense}`, source/target path, byte SHA cũ/mới, run ID và dependency. Kiểm mọi manifest mới trỏ đến cùng corpus; packet A/B/master không nằm trong danh sách ghi.
- [ ] Sao lưu nguyên thư mục active bị thay vào `artifacts/runs/expand/2026-09-04/interim_promotion/<run-id>/rollback/`, cùng `rollback_manifest.json`. Viết `promote.py` tối giản dùng `pathlib`, `hashlib`, `json`, `os.replace` cho danh sách path cố định trong manifest; kiểm đủ dung lượng và chạy dry-run/mô phỏng lỗi giữa chừng trên bản disposable để chứng minh khôi phục được. Không dùng `rsync --delete` hoặc copy cả cây `data/interim/expand`.
- [ ] Dừng reader trong thời gian chuyển. Trước mỗi rename cùng filesystem theo thứ tự producer → consumer, ghi và fsync intent vào journal; sau rename ghi completed. Nếu process dừng giữa chừng, đối chiếu path/hash với journal rồi đảo ngược các bước đã thực hiện và khôi phục toàn bộ. Chỉ gắn receipt kernel version thật sau khi ba index và B0 đã kiểm lại tại đường dẫn active.
- [ ] Cold-load artifact active và chạy audit trạng thái `labor-law-audit-offline-state`. Đối chiếu SHA A/B/master, case-set, raw, catalog/manifest trước-sau; B0/index `READY` chỉ cho nhánh B0. Ghi rõ `WAITING_FOR_REVIEWER_B`/normative chưa seal nếu B chưa xong. Nếu gate thất bại, rollback ngay và lưu failure report.

### Task 6: Dọn file tạm theo danh sách có chứng cứ

- [ ] Sinh `cleanup_inventory.csv` cho từng file/dir dự kiến dọn: path, size, SHA, producer, file nào tham chiếu, bản archive tương đương và action `KEEP`, `QUARANTINE` hoặc `DELETE`. So byte SHA của raw E2E; giữ lại mọi byte duy nhất trong 112 source khác biệt trước khi xóa một phần của E2E 1,9 GB.
- [ ] Sau khi release mới và rollback được xác minh, dọn đúng đường dẫn generated không còn tham chiếu: thư mục `tmp/expand-data-flow-audit-2026-09-25.oIYI6d` đang rỗng; log kiểm v9 riêng thực chất chứa lỗi của run sau nếu thông tin đó đã được lưu đúng version; output B0 lỗi/duplicate logs nếu đã giữ blocker ledger và SHA. Giữ ZIP/output v9 hoặc archive có checksum để tránh lãng phí lần GPU.
- [ ] Bảo vệ toàn bộ `data/raw`, manifest, packet/master, `tmp/pdfs` chưa phân loại và `reviewer_A copy.csv` vì SHA khác. File `reviewer_A.csv` ở repo root trùng SHA với A ở packet cũ (`65c210...`), nhưng khác A của packet active (`4866d...`): chỉ chuyển bản root vào quarantine sau khi chứng minh không có consumer và đã lưu backup, không xóa packet A.
- [ ] Ghi `cleanup_receipt.json` với path đã xóa, byte thu hồi, hash archive, thời điểm và kết quả kiểm protected hashes không đổi. Không dùng glob xóa toàn bộ `tmp` hoặc `git clean`.

### Task 7: Nghiệm thu và báo cáo

- [ ] Nếu sửa code, chạy test integration liên quan trước/sau rồi `rtk .venv/bin/python -m pytest`, `rtk .venv/bin/python -m ruff check .`, `rtk .venv/bin/python -m ruff format --check .`; báo số liệu thật. Chạy lại kiểm checksum/row mapping/cold-load trên artifact active dù không sửa code.
- [ ] Cập nhật README/trạng thái tiến độ nếu đang dẫn đến lineage hoặc kernel version cũ. Báo manifest/catalog SHA cuối, stage đầu tiên đã rebuild, số source/Điều/windows, 0 blocker và ledger exclusion, review A 791 case được giữ, trạng thái B, ba index/receipt Kaggle version, thời gian GPU, chênh lệch với bộ cũ, khả năng rollback và byte đã dọn. Nêu riêng các UNKNOWN temporal còn lại cho C1/P1; không biến chúng thành B0 blocker.
- [ ] Mốc tuần 6 (25/09–01/10): ưu tiên Task 1–3 và phát hành B0 nếu 112 nguồn khác byte được giải thích. Nếu cần quyết định pháp lý mới cho nguồn, giữ bản active làm rollback và chuyển đúng record sang hàng đợi tuần 7; không làm chậm review B bằng cách bắt review A lại toàn bộ.
