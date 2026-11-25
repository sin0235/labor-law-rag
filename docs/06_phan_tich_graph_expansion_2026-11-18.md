# Phân tích bước mở rộng graph của C1: vì sao gần như không mở rộng được gì

Ngày 18/11/2026. Trạng thái: **nháp phân tích**, chưa được Toàn duyệt. Không chạy lại pipeline, không train, không dùng GPU, không chấm lại bằng scorer. Mọi số dưới đây đếm trực tiếp từ output đã có trên máy hoặc đọc từ code; số có gold chỉ lấy từ output notebook của Toàn (số nháp, gold overlay TEXTUAL+DATE, đợt v51).

## 0. Trả lời ngắn

"Graph gần như không mở rộng được gì" có ba nguyên nhân tách biệt. Mỗi nguyên nhân dưới đây đều đã kiểm bằng dữ liệu hoặc bằng code; mục 6 liệt kê giả thuyết đã bác, mục 7 liệt kê phần chưa kiểm được.

1. **Ở bảng 13/11 (corpus v49, `B_pre=100`), graph bị chặn ở bước nhận ứng viên (admission), không phải ở bước duyệt graph.**
   - Admission giới hạn 100 unit, đúng bằng số seed RRF. Seed được nhận theo hạng RRF trước, ứng viên graph xếp sau.
   - Đo được: graph thêm tổng cộng 69 unit trên 143 câu (lượt b128: 75 unit), nhiều nhất 1 unit mỗi câu. Lần nào thêm cũng đẩy ra đúng seed hạng 100.
2. **Ở đợt v51 (`_PRE_RERANK_BUDGET=200`, chế độ `seed_fusion=unit`), graph có lấp đủ 100 suất mỗi câu.** Nhưng:
   - **Vô hình ở `pre_rerank`:** `pre_rerank` lấy ở stage RRF, trước `GRAPH_EXPANSION`, nên graph không thể tác động vào số đo tầng này.
   - **Gần nửa số suất không thêm Điều mới:** 47,8% suất rơi vào chính các Điều đã có. 33,4% là Điều khác cùng văn bản, đi vòng qua node DOCUMENT với 0 bước quan hệ pháp lý. Chỉ 14,3% đi qua `REFERENCES`.
   - **Không có điểm liên quan:** bước mở rộng không chấm độ liên quan với câu hỏi.
   - **So với đối chứng cùng ngân sách:** đối chứng `C1-SEED200` lấp 100 suất bằng RRF hạng 101–200 thay cho graph. So với nó, C1 có graph kém hơn ở recall@100 trước rerank, nhưng sau rerank lại hơn ở recall@10, CI không chứa 0 (mục 3.7). Nguyên nhân của phần hơn này chưa được tách.
3. **Graph gần như không có cạnh liên văn bản để đi.**
   - Trong graph, `DETAILS_OR_GUIDES = 0`, `LEGAL_BASIS = 0`, `DEFINES_OR_EXPLAINS = 0`, `CONSOLIDATES = 0`.
   - Từ 245 ứng viên "hướng dẫn/quy định chi tiết", không cạnh nào vào được graph. 605 quan hệ "căn cứ" đã xác minh nguồn cũng bị loại hết, vì không gắn được với một phiên bản điều khoản nguồn.

Với `C1-HYB` (hệ "C1" trong notebook Q1), code trên `origin/main` cho thấy 100 suất còn lại bị phần mở rộng RRF cấp Điều chiếm trước graph. Vì vậy ablation graph ở đó cho chênh lệch gần 0. Đã đo trực tiếp từ `results.jsonl` (mục 4.0): graph chỉ chen được trung bình 8,9 unit mỗi câu, thay chỗ cho đúng chừng ấy Điều mở rộng, và recall sau rerank không đổi (mọi CI chứa 0).

## 1. Dữ liệu và cách kiểm

| Đầu vào | Vị trí | Ghi chú |
|---|---|---|
| Output đợt v51 (C1-mmBERT real_v5 bước 117, 143 câu @pub) | `artifacts/runs/expand/eval_c1_mmbert_real_v5_2026-11-17/output/out/results.jsonl` | sha256 `e6c48d36…`, khớp `results_sha256` trong `completion_receipt.json`; code `09bf54b`; graph lúc chạy 54.704 node, 116.563 cạnh, 25.741 `HAS_VERSION` |
| Output lượt 13/11 (corpus v49) | `.scratch/kaggle_out/eval143_v3_b64_s11_t0p02_acc1/out/results.jsonl` (sha256 `56978dd9…`) và `…b128_s11_t0p02_acc3/…` | config graph `c1-full-query-scoped-v2` (config_sha256 `42b3a4b6…`) |
| Graph v49 | `.scratch/qa_probe/v49/corpus/artifacts/runs/expand/fair_eval_2026-10-24_v31/original_278/review_repair_v48/prepared_data_native/graph/` | 54.536 node, 115.179 cạnh; kèm `rejected_and_unresolved_ledger.jsonl` |
| Lineage quan hệ v49 | `.scratch/kaggle_out/v51_review/data/graph_lineage_v49.tar.bin` (thư mục `domain_relations/`, `relation_intervals/`) | |
| Notebook Q1 | `report_q1_b0_vs_c1.ipynb`, cell 12 | số ablation graph của `C1-HYB` và `C1-HYB-NG` |

**Giới hạn của cách kiểm:**
- Graph và units của corpus `rebuild_primary_2026-11-14_v51` không có trên máy, nên phân tích quan hệ của đợt v51 dùng graph v49 làm xấp xỉ. Bản rebuild nhiều hơn 168 node, 1.384 cạnh và 93 `HAS_VERSION`. 99,8% ID của output v51 có mặt trong graph v49 (14.265/14.300 seed, 14.287/14.300 unit graph thêm).
- Không có gold theo câu trên máy (`label_audit.jsonl`, `rebound_labels.jsonl` đều vắng). Vì vậy chưa biết các Điều mà graph thêm vào có phải Điều gold không: `[CHƯA CÓ DỮ LIỆU]`.
- Code hiện tại (HEAD) trùng từng byte với code `09bf54b` của đợt v51 ở `graph.py`, `c1_pipeline.py`, `c1_evidence.py` và `c1_full.json`, kiểm bằng `git show … | sha256sum`. SHA khác trên đĩa chỉ do CRLF.

Script kiểm nằm ở `figures/graph_probe/`:
- `compact_graph.py`: đọc graph dạng stream thành pickle gọn.
- `classify.py`: phân loại unit graph thêm vào.
- `order_test.py`: kiểm giả thuyết thứ tự theo `edge_id`.
- `top10_class.py`: phân loại unit graph lọt vào top 10 sau rerank.

Chạy bằng `.venv/Scripts/python.exe -I`; mọi lệnh chỉ đọc file.

## 2. Bảng 13/11: graph bị chặn ở admission

**Cơ chế (code):**
- RRF lấy `limit=100` (`src/labor_law_rag/retrieval/c1_pipeline.py:1563`). Seed của graph là các ứng viên RRF có trong graph và hợp lệ với issue (`c1_pipeline.py:765-808`).
- Sau graph, `_admit_full_candidates` nhận ứng viên theo thứ tự sau (`c1_pipeline.py:1081-1169`):
  1. Điều được hỏi trực tiếp.
  2. Nhóm path hoặc unit làm tăng độ phủ vai trò bằng chứng còn thiếu, tức `gain > 0`.
  3. `seed_tail`: mọi ứng viên có `fusion_rank`, theo hạng RRF.
  4. `graph_tail`: ứng viên chỉ đến từ graph.
- Trần là `_PRE_RERANK_BUDGET`. Trần này bằng 100 cho tới commit `574e4c6` ngày 15/11/2026 (`git log -G "^_PRE_RERANK_BUDGET = "`).
- Khi `DIRECT_RULE` đã được một seed phủ thì `gain = 0`. Từ đó 100 seed lấp kín 100 suất và `graph_tail` không còn chỗ.

**Số đo (lượt b64, corpus v49):**
- Graph thêm 69 unit trên 143 câu, mỗi câu nhiều nhất 1 unit.
- Mỗi lần thêm, đúng 1 seed bị đẩy ra, và cả 69 lần đều là seed hạng RRF 100.
- 62/69 unit thêm vào là Điều/Khoản cha hoặc con của seed.
- Lượt b128: 75 unit, cùng mẫu hình.

Config graph lúc đó (`c1-full-query-scoped-v2`) cho phép tới 200 ứng viên graph. Vậy chỗ nghẽn không nằm ở bước duyệt graph mà ở admission.

## 3. Đợt v51 (`seed_fusion=unit`, `B_pre=200`): graph lấp đủ suất nhưng không giúp được số đo

### 3.1. Graph có lấp đủ 100 suất

Trên cả 143 câu, pool sau graph có đúng 200 unit. Trong đó 100 unit RRF được giữ nguyên, không unit nào bị loại, và 100 unit đến từ graph (min = max = 100). Trần 200 là nơi cắt.

### 3.2. `pre_rerank` đo trước graph

- **Code:** `pre_rerank` là danh sách của stage `RRF`, `post_rerank` là của stage `RERANKER` (`src/labor_law_rag/evaluation/source_runtime.py:228-229`). Thứ tự stage là `RRF → GRAPH_EXPANSION → RERANKER`.
- **Dữ liệu:** 14.300/14.300 vị trí của `pre_rerank` khớp đúng thứ tự `fused_top`, tức danh sách RRF.
- **Hệ quả:** graph không thể tác động vào bất kỳ chỉ số nào ở tầng `pre_rerank`. Notebook Q1 cho chênh `C1 − C1 không graph` ở tầng này bằng 0,000 ở mọi chỉ số (0/0 câu) là đúng theo cấu trúc đo, không phải kết quả thực nghiệm về graph.

### 3.3. Graph thêm loại unit nào

Phân loại 14.300 unit graph thêm vào theo quan hệ với seed của chính câu đó (graph v49; `figures/graph_probe/classify.py`):

| Nhóm | Số unit | Tỉ lệ | Có thêm Điều mới ở cấp chấm? |
|---|---|---|---|
| Điều/Khoản cha của seed | 1.799 | 12,6% | Không |
| Khoản/Điểm con của seed | 4.261 | 29,8% | Không |
| Nhánh khác trong cùng Điều | 773 | 5,4% | Không |
| Nối trực tiếp qua `REFERENCES` | 2.044 | 14,3% | Có thể |
| Điều khác cùng văn bản | 4.774 | 33,4% | Có |
| Văn bản khác | 636 | 4,4% | Có |

Ở cấp Điều, mỗi câu được thêm trung bình 26,3 Điều mới (median 27) so với 100 unit RRF, phần lớn trong cùng văn bản: trung bình chỉ 1,8 văn bản mới mỗi câu.

Đường đi "Điều khác cùng văn bản" là chuỗi sau:

`VERSION ←HAS_VERSION← IDENTITY ←CONTAINS← DOCUMENT →CONTAINS→ IDENTITY →HAS_VERSION→ VERSION`

Chuỗi này dài 4 cạnh vật lý nhưng 0 bước ngữ nghĩa, vì không cạnh nào thuộc `SEMANTIC_EDGES` (`graph.py:51-61`), nên không bị `max_hops=2` chặn. Cạnh `CONTAINS` được đi ngược từ IDENTITY lên DOCUMENT nhờ ngoại lệ của chế độ content (`graph.py:106-108`).

### 3.4. Mở rộng không dùng độ liên quan

- Trong `expand_from_seeds`, ứng viên graph nhận `rank: None` (`graph.py:2813-2822`) và không có bước chấm điểm nào theo câu hỏi.
- Seed được đưa vào danh sách ứng viên trước (`graph.py:2479-2503`), sau đó duyệt theo chiều rộng (BFS).
- Danh sách kề được sắp theo `edge_id` (`graph.py:1398-1399`), mà `edge_id` là chuỗi hex sha256.
- Khi đủ 200 ứng viên, phần còn lại bị `BUDGET_EXCEEDED` (`graph.py:2694-2747`).

Ứng viên nào lấy được suất vì thế do vị trí trong cấu trúc graph quyết định, không do mức liên quan tới câu hỏi. Thứ tự chính xác giữa các Điều cùng văn bản chưa xác định được (xem mục 6).

### 3.5. Sau rerank

Unit graph lọt vào cửa sổ 10 Điều đầu sau rerank (`figures/graph_probe/top10_class.py`):
- 437 unit cùng Điều với seed (122 câu);
- 143 unit Điều khác cùng văn bản (72 câu);
- 44 unit qua `REFERENCES` (26 câu);
- 27 unit từ văn bản khác (14 câu).

Số Điều mới (không có trong 100 unit RRF) lọt vào top 10 là 157 trên 143 câu, tức 1,098 Điều mỗi câu. Con số này khớp `post_top10_articles_not_in_rrf_pool.mean = 1,0979` trong `trace_summary.json`. Nguồn của 157 Điều:
- 114 (73%) từ nhóm cùng văn bản;
- 29 (18%) từ `REFERENCES`;
- 12 từ văn bản khác;
- 2 từ nhóm cùng Điều.

Chưa biết bao nhiêu trong 157 Điều này là gold: `[CHƯA CÓ DỮ LIỆU]`.

### 3.6. Path bằng chứng cuối cùng

Trong 181 path ở `generator_context.evidence_path` (119/143 câu có ít nhất 1 path):
- 167 path (92%) chỉ gồm cạnh cấu trúc:
  - 97 path `HAS_VERSION → STRUCTURAL_PARENT → HAS_VERSION`;
  - 70 path `HAS_VERSION → CONTAINS → CONTAINS → HAS_VERSION`.
- 14 path có cạnh ngữ nghĩa, và tất cả là `REFERENCES`.
- Không path nào đi qua `DETAILS_OR_GUIDES`, `AFFECTS`, `ENDS_VERSION` hay `VERSION_SUCCESSION`.

### 3.7. Đối chứng cùng ngân sách `C1-SEED200` (số của Toàn, bổ sung 18/11 sau khi kéo code)

Nguồn: `docs/ai/CURRENT_STATE.md:144` và `:146`. Đây là số nháp, scorer chưa đóng băng, gold gốc + TEXTUAL/DATE. Report nằm ở `artifacts/reports/expand/c1_seed200_control_2026-11-16/panel_143_seed200.json`; file này không có trên máy nên chưa đối chiếu được.

**Cách dựng:** `C1-SEED200` dùng cùng eligibility, kênh, RRF và reranker với C1 rebuild, nhưng không có graph. Pool của nó là RRF hạng 1..200, rerank với ngân sách 200. Do đó đây là đối chứng trực tiếp cho câu hỏi "100 suất cho graph hay 100 suất cho RRF hạng 101–200".

| Tầng | Chỉ số | C1 (graph lấp 100 suất) | C1-SEED200 | C1 − SEED200 [CI theo câu] |
|---|---|---|---|---|
| Trước rerank | recall@10 | 0,478 | 0,478 | 0 (cùng 100 seed đầu) |
| Trước rerank | recall@100 | 0,759 | 0,806 | −0,047 [−0,074; −0,025], 0 thắng / 15 thua |
| Trước rerank | complete@50 | 0,573 | 0,636 | −0,063 [−0,105; −0,028] |
| Sau rerank | recall@10 | 0,561 | 0,523 | +0,039 [+0,012; +0,072], 9 thắng / 2 thua |
| Sau rerank | MRR@10 | 0,392 | 0,378 | +0,014 [+0,001; +0,028] |
| Sau rerank | recall@100 | 0,830 | 0,806 | +0,024 [−0,010; +0,061] |
| Sau rerank | complete@50 | 0,678 | 0,650 | +0,028 [−0,028; +0,084] |

**Cách đọc:**
- Ở tầng trước rerank, graph không thêm được recall@100 so với việc lấy thêm 100 hạng RRF. Hàng "trước rerank" của C1 vẫn là danh sách RRF 100 (mục 3.2); SEED200 hơn vì danh sách RRF của nó dài hơn.
- Sau rerank, C1 hơn ở recall@10 và CI không chứa 0.
- Toàn ghi đây "nhiều khả năng do reranker bị 101–200 seed loãng top 10 hơn là do graph thêm Điều đúng (chưa tách; không chạy đối chứng seed 100 cùng reranker 200 với graph tắt)" (`CURRENT_STATE.md:144`), và "chưa nghiên cứu vì sao graph tăng recall@10 sau rerank" (`:146`).
- Mục 3.5 cho thấy graph mang 157 Điều mới vào top 10. Muốn biết phần hơn +0,039 đến từ đâu cần gold theo câu: với 9 câu thắng, Điều gold mới vào top 10 là do graph thêm vào hay do bị đẩy lên vì vắng Điều hạng 101–200. Việc này đếm offline từ `results.jsonl` và gold, không cần chấm lại.

## 4. `C1-HYB` (hệ "C1" của notebook Q1): suất lại bị chiếm trước graph

### 4.0. Đo trực tiếp (bổ sung 18/11)

Sáng cung cấp ba file:
- `docs/reports/C1_hybrid_native_graph/results.jsonl` (sha256 `dc536a6f…`, hệ `C1-HYB`, scope `FULL_C1_RETRIEVAL`);
- `docs/reports/C1_hybrid_native_nograph/results.jsonl` (`3c8b44e8…`, `C1-HYB-NG`, scope `SEED_RETRIEVAL`);
- `docs/reports/C1_seed200/results.jsonl` (`cac5d577…`, khớp receipt ở `CURRENT_STATE.md:144`).

Cả ba file đều đủ 143/143 câu, `COMPLETED`, dùng `BAAI/bge-m3` và units `be6f634c…`.

**Số đo trên 143 câu:**
- **Đầu vào giống hệt nhau:** hai lượt HYB có `fused_top` và `pre_rerank` trùng nhau 143/143 câu.
- **Pool của lượt tắt graph:** đúng bằng 100 seed cộng 100 Điều mở rộng (143/143).
- **Lượt có graph:** pool khác lượt tắt graph ở 143/143 câu. Graph nhận thêm unit chỉ đến từ graph trung bình 8,9 mỗi câu (min 2, median 9, max 18, tổng 1.274). Mỗi câu bị đẩy ra đúng chừng ấy Điều mở rộng; không seed nào bị đẩy ra.
- **Hạng của Điều mở rộng bị đẩy ra:** rải đều khắp hạng 101–200 (hạng 101: 25 lần, 102: 33, …, 200: 11), không tập trung ở các hạng cuối.
- **Top 10 sau rerank:** danh sách 10 Điều đầu khác lượt tắt graph ở 49/143 câu, nhưng chênh recall@10 chỉ +0,001 [−0,012; 0,013] (notebook Q1 cell 12).

**Vì sao Điều mở rộng bị đẩy ra ở mọi hạng (code, khớp dữ liệu):**
- `fused_by_source` chỉ chứa 100 seed; phần mở rộng nằm riêng ở `prep["seed_extension"]` (`c1_pipeline.py`, hàm dựng RRF ở chế độ hybrid, trên nhánh hiện tại và `origin/main` như nhau).
- Khi graph đi tới một Điều mở rộng, `_full_candidate_pool` tạo dòng cho nó với `fusion_rank = None`, vì Điều đó không có trong `fused_by_source` (`c1_pipeline.py:900-912`).
- Vòng nạp phần mở rộng gặp `if source_id in full_pool: continue` nên bỏ qua và không gán lại hạng 101–200 (`origin/main:c1_pipeline.py:1844-1846`).
- Điều đó vì vậy rơi xuống `graph_tail`, xếp sau mọi Điều mở rộng mà graph không chạm tới, rồi bị cắt ở trần 200. Còn các unit chỉ đến từ graph thì vào sớm hơn qua nhóm path hoặc nhóm vai trò có `gain > 0`.
- Nói cách khác: một Điều mở rộng càng được graph "xác nhận" thì càng dễ bị loại. Mình chưa rõ đây là chủ đích thiết kế hay lỗi; cần Toàn xác nhận. Ảnh hưởng đo được trên recall@100 sau rerank là −0,015 [−0,035; 0,006] (2 thắng / 10 thua), CI chứa 0.

### 4.1. Suy từ code (viết trước khi có results)

- **Code:** chế độ `seed_fusion=hybrid` (commit `817e90d`, PR #60, có trên `origin/main`, chưa có trên nhánh hiện tại) giữ 100 seed RRF cấp unit. Ngoài ra nó thêm tối đa 100 Điều chưa có trong seed, lấy từ RRF cấp Điều trên kênh sâu, xếp hạng 101..200.
- **Thứ tự admission:** các ứng viên mở rộng này được đưa vào pool với `fusion_rank` 101..200 (`origin/main:src/labor_law_rag/retrieval/c1_pipeline.py:1844-1862`), nên chúng thuộc `seed_tail` và đứng trước mọi ứng viên chỉ đến từ graph.
- **Hệ quả:** 100 seed cộng 100 mở rộng là kín 200 suất. Graph quay lại tình trạng như mục 2, chỉ chen được qua các nhóm có `gain > 0` về vai trò bằng chứng.
- **Số notebook** (Q1 cell 12, nháp, gold overlay, đợt v51), `C1-HYB` trừ `C1-HYB-NG` sau rerank:
  - recall@10: +0,001 [−0,012; 0,013], 4 câu thắng / 3 câu thua;
  - recall@100: −0,015 [−0,035; 0,006], 2/10;
  - MRR@10: +0,001 [−0,003; 0,004], 7/2;
  - complete@50: −0,014 [−0,056; 0,028], 4/6.
  - Mọi CI chứa 0. Hướng số khớp với cơ chế trên: graph chỉ đổi được rất ít unit, và khi đổi thì thay chỗ các Điều mở rộng có hạng cuối.
- **Định nghĩa `C1-HYB-NG`** (bổ sung 18/11): là lượt `graph=off` "đối chứng không graph trên cùng pool hybrid, nhánh `seed` hậu RRF" (`docs/ai/CURRENT_STATE.md:161`). Notebook chạy nằm ở `notebooks/evaluation/c1_hybrid_native_2026-11-16/`.
- **Còn thiếu:** `results.jsonl` và receipt của hai lượt này: `[CẦN BỔ SUNG]`.

## 5. Gốc dữ liệu: graph thiếu cạnh liên văn bản

**Phân bố cạnh của graph v49** (`graph/manifest.json`, mục `counts`):
- Cạnh cấu trúc và provenance chiếm khoảng 90% tổng số 115.179 cạnh: `CONTAINS` 26.839, `ASSERTED_BY` 25.921, `HAS_VERSION` 25.648, `STRUCTURAL_PARENT` 25.176.
- Cạnh tham chiếu và thời gian: `REFERENCES` 5.190, `ENDS_VERSION` 5.789, `AFFECTS` 273, `CREATES_VERSION` 176, `VERSION_SUCCESSION` 167.
- Cạnh quan hệ liên văn bản: `DETAILS_OR_GUIDES = 0`, `DEFINES_OR_EXPLAINS = 0`, `LEGAL_BASIS = 0`, `CONSOLIDATES = 0`.

**Phễu quan hệ văn bản** (lineage v49):

| Loại | Ứng viên (`domain_relation_decisions`) | Đã xác minh nguồn (`source_verified_domain_relations`) | Qua tầng khoảng hiệu lực (`normative_domain_relations`) | Cạnh trong graph |
|---|---|---|---|---|
| DETAILS_OR_GUIDES | 245 (139 thiếu source span, 83 bị sửa loại) | 16 | 2 | 0 (2 bị loại vì `RELATION_ENDPOINT_OR_BINDING_MISSING`) |
| LEGAL_BASIS | 730 | 605 | 0 | 0 |
| REFERENCES (cấp văn bản) | 335 | 860 | 205 | 204, trỏ tới DOCUMENT |

**Lý do loại, kiểm từ dữ liệu:**
- **Không gắn được phiên bản nguồn:**
  - 603/605 quan hệ `LEGAL_BASIS` có `source_version_binding_status = NO_SOURCE_VERSION_MATCH`. Bằng chứng của chúng nằm ở phần "Căn cứ" đầu văn bản (`DOCUMENT_PREAMBLE…`), không thuộc phiên bản điều khoản nào.
  - Tầng materialize đòi quan hệ có source span đã xác minh, khoảng hiệu lực `VERIFIED_SOURCE_VERSION_INTERVAL`, mốc bắt đầu `KNOWN` và mốc kết thúc `KNOWN` hoặc `OPEN_ENDED_VERIFIED` (`src/labor_law_rag/graph/materialize.py:1603-1620`).
  - 309/860 quan hệ `REFERENCES` cấp văn bản cũng có `NO_SOURCE_VERSION_MATCH`.
- **Mọi quan hệ là DOCUMENT → DOCUMENT:** cả 7.468 quan hệ đã xác minh đều ở cấp văn bản, không có quan hệ cấp điều khoản.
- **Tham chiếu cấp điều khoản:** có 4.986 cạnh `REFERENCES` tới `PROVISION_IDENTITY`, nhưng 3.234/5.190 cạnh `REFERENCES` (62%) là tham chiếu trong cùng văn bản. Ledger ghi 2.015 tham chiếu bị loại:
  - `REFERENCE_PROVISION_NOT_UNIQUE` 1.001;
  - `REFERENCE_DOCUMENT_SCOPE_UNRESOLVED` 923;
  - `REFERENCE_DOCUMENT_NOT_UNIQUE` 91.

**Hai cổng ở runtime, kể cả khi có cạnh:**
- `LEGAL_BASIS` và `CONSOLIDATES` là cạnh ngữ cảnh cuối đường, không được dùng làm cầu nối sang quy định khác (`graph.py:85`, `:2540`).
- `DETAILS_OR_GUIDES` chỉ được đi khi câu hỏi yêu cầu vai trò `DETAIL_GUIDANCE` (`graph.py:121-128`). Bộ biên dịch câu hỏi chỉ gán vai trò này cho 3/143 câu. Phân bố vai trò được yêu cầu: `DIRECT_RULE` 143, `PROCEDURE_BENEFIT` 75, `CONDITION_EXCEPTION` 7, `DETAIL_GUIDANCE` 3.

## 6. Giả thuyết đã kiểm và bác

1. **"Trần 200 ứng viên của graph là chỗ nghẽn ở bảng 13/11": bác.** Config v2 đã cho 200 ứng viên graph; chỗ nghẽn là admission ở trần 100 (mục 2).
2. **"Ứng viên cùng văn bản được nhận theo đúng thứ tự `edge_id` của cạnh `CONTAINS`, tức lấp suất theo tiền tố hash": bác.** Phân vị của 6.700 unit cùng văn bản được nhận trong danh sách `CONTAINS` của văn bản phân bố gần đều: median 0,468, mỗi nhóm thập phân 7,6–12,1%, giống phân bố của chính seed (median 0,497). Vậy thứ tự `edge_id` không phải yếu tố quyết định. Rất có thể bộ lọc hợp lệ theo issue và thời điểm (`unit_reasons`) chọn trước, nhưng chưa kiểm được vì cần chạy lại bước graph trên đúng corpus.
3. **"Admission chọn ứng viên graph theo hash `source_id` (nhánh `graph_tail`)": bác** ở mức tổng thể. Ký tự hex đầu của unit graph được nhận phân bố đều (657–1.148 mỗi ký tự, không lệch về phía nhỏ).

## 6b. Đối chiếu với chẩn đoán graph của Toàn (14/11, corpus v49)

`docs/ai/CURRENT_STATE.md` (có trong Git từ commit `162f655`, đọc sau khi kéo code ngày 18/11) ghi các đợt audit graph trên v49 ở dòng 42, 45, 87, 100, 106, 110 và 112. Các kết luận trùng với tài liệu này:
- **Admission nạp seed trước graph:** graph chỉ vào được khi nhóm vai trò đẩy ra đúng 1 seed (pub: 64/116 câu thêm 1, 52 câu thêm 0) (`:45`).
- **Graph v49 không có cạnh ngữ nghĩa ngoài `REFERENCES`:** 62% `REFERENCES` là tự dẫn chiếu trong cùng văn bản, và 2.015 dẫn chiếu bị loại (`:45`).
- **Cận trên về gold:**
  - 81/325 cặp gold nằm ngoài pool 100.
  - Graph thực tế sinh ứng viên cho 5 cặp trong số đó, nhưng admission loại cả 5.
  - 76 cặp còn lại không thành ứng viên theo policy, gate hoặc budget (`:100`).
  - Mật độ gold trong láng giềng `REFERENCES` mới là 0,6%, còn ở đuôi seed hạng 81–100 là 3,7%. Vì vậy mở chỗ cho graph mà không chấm điểm sẽ làm loãng pool (`:45`).
- **Về budget:**
  - 57/57 câu chạm `max_paths=200`.
  - 52/57 câu gặp `LOOKUP_BUDGET_EXHAUSTED`.
  - Budget dùng chung khiến 25/35 issue phía sau bắt đầu khi đã hết 2.000 node.
  - `max_physical_steps=4` chặn một đường 5 bước có thật (`:106`, `:112`).
  - Những phát hiện này khớp với thay đổi ở config v3 (16 bước, 10.000 node) và việc mỗi issue có budget riêng (`c1_pipeline.py:811-815`).

**Điểm mới của tài liệu này so với ghi chú của Toàn:**
- phân loại 100 suất graph của đợt v51 (mục 3.3);
- bằng chứng `pre_rerank` khớp RRF 14.300/14.300 (mục 3.2);
- phễu giải thích vì sao `DETAILS_OR_GUIDES` và `LEGAL_BASIS` bằng 0. Toàn ghi "Chưa truy vì sao DETAILS_OR_GUIDES bằng 0 dù `domain_relations.py` có nhận diện" (`:45`).

Các gói `graph_root_cause_2026-11-14/` và `loss_attribution_2026-11-14/` không có trên máy này.

## 7. Chưa kiểm được, cần bổ sung

- **Điều do graph thêm có phải gold không:** `[CHƯA CÓ DỮ LIỆU]`. Cần `label_audit.jsonl` và `rebound_labels.jsonl`. Khi có gold, đếm offline được (không cần chấm lại): trong 157 Điều mới vào top 10, bao nhiêu là gold; trong 26 Điều mới mỗi câu ở pool, bao nhiêu là gold.
- **Nguồn của phần hơn +0,039 sau rerank so với SEED200** (mục 3.7): chưa tách. Cần `results.jsonl` của `C1-SEED200` và của C1 native (`replay_2026-11-15`), cùng với gold.
- **Quyết định trong từng lượt duyệt** (`decisions`: `BUDGET_EXCEEDED`, `RUNTIME_GATE`, `DISCOVERY_ONLY`…): output không lưu, nên muốn đếm phải chạy lại riêng bước graph (CPU) trên đúng corpus rebuild v51. Hiện máy không có corpus này, và RAM trống khoảng 2 GB. Chưa chạy; cần Sáng/Toàn cho phép và cung cấp gói.
- **Lý do thiết kế** (vì sao seed được ưu tiên trước ứng viên graph, vì sao `pre_rerank` đo ở RRF): `[CẦN BỔ SUNG: lý do thiết kế]`. `EVAL_PROTOCOL.md:54` chỉ ghi "Cột chính Q2 là `pre_rerank`".

## 8. Hệ quả khi viết báo cáo

- **Không được viết "graph không có tác dụng".** Số liệu chỉ cho phép nói:
  - ở bảng 13/11, graph gần như không được nhận vào pool do giới hạn ngân sách;
  - ở `pre_rerank`, graph nằm ngoài phạm vi đo;
  - ở ablation cùng ngân sách 200 của `C1-HYB`, sau rerank chưa thấy khác biệt (mọi CI chứa 0);
  - so với `C1-SEED200`, C1 native có graph hơn ở recall@10 sau rerank (+0,039, CI không chứa 0) nhưng kém ở recall@100 trước rerank. Chưa được quy phần hơn này cho việc graph thêm Điều đúng.
- **Không quy kết lợi ích của C1 so với B0 cho graph** (Q1). Ở `pre_rerank` graph không tham gia; lợi thế C1 ở tầng này đến từ các thành phần khác trong khung, nhưng cũng không tách được thành phần nào khi chưa có ablation riêng.
- **Nêu thành giới hạn:**
  - graph hiện chủ yếu mã hóa cấu trúc văn bản;
  - quan hệ "hướng dẫn/quy định chi tiết" và "căn cứ" chưa vào được graph vì không qua được cổng xác minh nguồn và hiệu lực;
  - tham chiếu liên văn bản cấp điều khoản còn ít và nhiều cái không phân giải được.
- **Các hướng thử offline tiếp theo** (chưa làm, cần hỏi trước):
  - xếp hạng ứng viên graph theo điểm dense hoặc BM25 thay cho thứ tự duyệt;
  - giới hạn suất cho nhóm "cùng văn bản";
  - thêm một tầng đo sau admission (pool có graph) trước rerank, việc này cần chấm lại;
  - đưa quan hệ `LEGAL_BASIS` và `DETAILS_OR_GUIDES` cấp văn bản vào làm cạnh ngữ cảnh, việc này thuộc thiết kế, Toàn quyết định.
