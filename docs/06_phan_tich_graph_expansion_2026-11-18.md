# Phân tích bước mở rộng graph của C1: vì sao gần như không mở rộng được gì

Ngày 18/11/2026, cập nhật 21/11/2026. Trạng thái: **nháp phân tích**, chưa được Toàn duyệt.
- **Mục 0–8 (18/11):** phân tích tĩnh. Không chạy lại pipeline, không train, không dùng GPU, không chấm lại bằng scorer. Mọi số đếm trực tiếp từ output đã có trên máy hoặc đọc từ code; số có gold chỉ lấy từ output notebook của Toàn (số nháp, gold overlay TEXTUAL+DATE, đợt v51).
- **Mục 9–15 (18–19/11):** thử nghiệm đo chỗ nghẽn, sửa và thay reranker, theo yêu cầu của Sáng. Các lượt này **có dùng GPU trên Kaggle** và tự chấm bằng script rà. Tất cả là **số nháp, thăm dò**, gold dựng lại 324 cặp (mục 9.2). Chưa có lượt chạy chính thức bằng pipeline thật và `score_panel.py`.

## Bảng theo dõi tiến độ

| # | Việc | Trạng thái | Kết quả chính | Mục |
|---|---|---|---|---|
| 1 | Phân tích tĩnh vì sao graph gần như không mở rộng | Xong 18/11 | 3 nguyên nhân: admission, đo trước graph, thiếu cạnh liên văn bản | 0–8 |
| 2 | Dựng replay hậu RRF tại máy trên corpus v51, kiểm parity | Xong 18/11 | Replay khớp lượt gốc trên 3 câu; điểm reranker lệch tối đa 1,9e-5 | 9 |
| 3 | Dựng lại gold theo câu, đo phễu gold của graph | Xong 18–19/11 | Trong 85 cặp gold ngoài RRF100 (C1-SEED200, BGE-M3), 53 bị cắt vì hết budget graph; Điều mới do graph thêm chỉ 0,7% là gold | 10 |
| 4 | Đo graph hiện tại so với không graph và SEED200 | Xong 19/11 | Graph hiện tại làm giảm recall@10 sau rerank (mmBERT −0,043, CI không chứa 0); phần hơn SEED200 đến từ RRF100, không đến từ graph | 10 |
| 5 | Sửa thử: nới budget graph, xếp đuôi graph theo BM25/dense/RRF | Xong 19/11 (Kaggle kernel v3) | Gold bị budget chặn giảm từ 53 xuống 5; recall@100 của pool tăng lên 0,851 (BM25), 0,870 (dense) | 11 |
| 6 | Sửa thử: chính sách xếp hạng sau rerank (`seed_articles_first`, `seed_top10`) | Xong 19/11 | `seed_top10` giữ nguyên top 10 của RRF100, vẫn giữ phần recall@100/complete@50 graph thêm | 11 |
| 7 | Đưa các tùy chọn vào `src` (mặc định không đổi), test | Xong, **chưa commit** | Ruff sạch; 133 passed, 34 xfailed; `srccheck` 6/6 câu cùng thứ tự với mô phỏng | 12 |
| 8 | Thay reranker, kernel a (6 model) | Xong 19/11 | Qwen3-Reranker-4B hơn bge-v2-m3 rõ: recall@10 +0,134, MRR@10 +0,218 trên pool SEED200 | 13 |
| 9 | Thay reranker, kernel b (zerank-2, Qwen3-8B) | Xong 19/11 (Qwen3-8B hết giờ, chấm được 48% số cặp) | Qwen3-8B cao nhất trên SEED200 (recall@10 0,702, +0,179 so với bge); zerank-2 + v3 `dense` + `score` cho recall@10 0,700, cả 4 chỉ số hơn mốc | 13.4 |
| 10 | Chạy chính thức bằng pipeline thật + `score_panel.py` | `C1-SEED200-ZR2` **xong** 20/11 12:32 (recall@10 0,669 so với bge 0,523, +0,147 CI không chứa 0); `C1-GD1000-ZR2` **xong** 13:21 (0,700 / 0,609 / 0,870 / 0,720; phần của graph so với SEED200-ZR2: cả 4 chỉ số tăng, CI không chứa 0). Lần 1 lỗi code log ở smoke, đẩy lại 10:38. Sáng đã duyệt | 2 kernel: `C1-GD1000-ZR2` và đối chứng `C1-SEED200-ZR2` | 16 |
| 11 | Gộp điểm zerank-2 + Qwen3-Reranker-8B (z-score) trên pool của lượt chính thức | Mô phỏng xong 21/11 (kernel rà `locnguyenwpgg/tlcn-rerank-swap-c` chấm 8.965 cặp còn thiếu); code gộp đã vào `src`. Lượt chính thức `C1-GD1000-ENS` (2 kernel acc1) **xong** 22/11, đủ 143 câu, 0 lỗi, smoke parity qua | Lượt chính thức pool GD1000: recall@10 0,733, MRR@10 0,659 (trùng số mô phỏng); so với zerank-2 một mình +0,033 / +0,050, CI không chứa 0 | 18 |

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

> Cập nhật 19/11: hai ý đầu của mục này đã có câu trả lời ở mục 10 (tỉ lệ gold trong Điều graph thêm; nguồn của phần hơn +0,039 so với SEED200). Ý thứ ba (quyết định trong từng lượt duyệt) đã đếm được bằng replay, xem mục 10.1. Giữ nguyên văn bên dưới để đối chiếu.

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

> Cập nhật 19/11: hướng thứ nhất (xếp ứng viên graph theo BM25/dense) đã thử ở mục 11. Hướng thứ ba được thay bằng tầng đo trên pool có graph trong replay (mục 9). Hướng thứ hai và thứ tư chưa làm.

---

# Phần II. Thử nghiệm đo, sửa graph và thay reranker (18–19/11/2026)

## 9. Cách làm và môi trường

### 9.1. Replay hậu RRF

Để đo graph mà không chạy lại toàn pipeline, nhóm dựng một replay hậu RRF:
- **Đầu vào:** lấy `fused_top` của lượt `C1-SEED200` (BGE-M3 chưa fine-tune, corpus `rebuild_primary_2026-11-14_v51`). 100 unit đầu chính là 100 seed RRF của C1, nên pool không graph (RRF100) và đối chứng SEED200 dùng chung một nguồn.
- **Chạy lại phần sau RRF bằng code `src`:** gọi `prepare_post_rrf` và `finish_post_rrf` trong `c1_pipeline.py`. Phần này gồm graph expansion, admission với trần 200 unit và rerank.
- **Có thể đổi:** config graph (`--set`, ví dụ budget, `graph_tail_order`, `graph_rank_policy`) và bảng điểm reranker.
- **Dữ liệu:** gói v51 lấy từ `phctontrn/tlcn-rebuild-20261114-pkg`, giải nén ở `.scratch/v51`. Thêm junction `D:\home\sin235\Projects\TLCN` trỏ vào đó vì manifest graph ghi đường dẫn POSIX tuyệt đối. Junction này cần xóa khi xong việc.
- **Lỗi đã gặp trên Windows:** bằng chứng `HAS_VERSION` tra `input_hashes` theo đường dẫn POSIX đã resolve. Nếu không thêm khóa bí danh thì mọi cạnh `HAS_VERSION` hỏng mà không báo lỗi, đúng kiểu lỗi đã ghi trong `AGENTS.md`. Đã thêm bí danh và kiểm lại trước khi đo.

**Parity (bắt buộc trước khi đo):**
- Replay 3 câu SMOKE khớp `fused_candidates` và chuỗi retrieval của lượt gốc.
- `B0Reranker` (bge-reranker-v2-m3) chạy lại cho điểm lệch tối đa 1,9e-5 so với `reranked_top` gốc, trên cả GPU local (RTX 4060) lẫn Kaggle (T4).

### 9.2. Gold và cách chấm

- **Gold:** gold gốc (`label_audit`) cộng overlay TEXTUAL/DATE, lọc theo tập Điều hợp lệ tại `legal_as_of`, giống cách làm của `score_panel.py`. Kết quả là **324 cặp** trên 143 câu.
- **Lệch so với `AGENTS.md`:** `AGENTS.md` ghi 325 cặp. Script dùng v51 thay cho `gold_reference` v48 (không có trên máy); nguyên nhân lệch 1 cặp chưa truy.
- **Metric:** gọi `score_query` của `panel_scoring.py`, cho 4 chỉ số recall@10, MRR@10, recall@100 và complete@50, tính ở cấp Điều.
- **Khoảng tin cậy:** bootstrap ghép cặp theo câu, 10.000 lần, seed 7. Kèm số câu thắng/thua.
- **Không thay `score_panel.py`:** số trong Phần II chỉ để định hướng.

### 9.3. Code và nơi chạy

| Thành phần | Vị trí | Commit? |
|---|---|---|
| Script rà: replay, phễu, policy, tạo cặp, chấm reranker, so reranker | `scripts/probe_graph_bottleneck.py` (lệnh `gold`, `replay`, `analyze`, `policy`, `rerank`, `dense`, `pairs`, `rerank-any`, `rrswap`, `srccheck`) | Không |
| Runner Kaggle graph | `scripts/probe_graph_kaggle.py` | Không |
| Runner Kaggle reranker | `scripts/probe_rerank_kaggle.py` | Không |
| Tùy chọn graph mới | `src/labor_law_rag/retrieval/{graph.py,evidence.py,c1_pipeline.py}` | Chưa (mục 12) |

**Các lượt Kaggle:** máy local hay tắt, nên các lượt nặng đều chạy trên Kaggle, tài khoản `locnguyenwpgg`.

| Lượt | Dataset (private) | Kernel | Kết quả |
|---|---|---|---|
| Graph | `locnguyenwpgg/tlcn-graph-probe-inputs-20261119` | `locnguyenwpgg/tlcn-graph-probe-v51` (bản v3) | COMPLETE 19/11, 2,07 giờ. Output tải về `.scratch/kaggle_out/graph_probe_v3/out/` |
| Reranker | `locnguyenwpgg/tlcn-rerank-swap-inputs-20261119` | `locnguyenwpgg/tlcn-rerank-swap-a` và `-b` | a: COMPLETE 19/11 sau 8,07 giờ. b: COMPLETE 19/11 sau 11,08 giờ |

Hai dataset tạo trên `locnguyenwpgg` chứ không trên `phctontrn` như `AGENTS.md` quy định. Đây là điểm lệch đã báo.

## 10. Đo chỗ nghẽn (có gold)

### 10.1. Phễu gold và quyết định duyệt graph (config hiện hành, budget 200)

Nguồn: `.scratch/kaggle_out/graph_probe_v3/out/report/{bge,mmbert}_base_analyze.txt`.

| Chỉ số (143 câu, 324 cặp gold) | BGE-M3 (seed của C1-SEED200) | C1-mmBERT real_v5 |
|---|---|---|
| Gold nằm trong RRF100 | 239 | 254 |
| Gold ngoài RRF100 | 85 | 70 |
| … graph có chạm tới nhưng bị cắt vì hết budget | **53** | **48** |
| … được graph đưa vào pool | 26 | 16 |
| Điều mới do graph đưa vào pool (tổng) | 3.917 | 3.755 |
| … trong đó là gold | 26 (0,66%) | 16 (0,43%) |
| Unit chỉ đến từ graph được nhận, theo loại đường | STRUCT 12.688, REF 1.305, DISCOVERY 307 | STRUCT 12.877, REF 1.275, DISCOVERY 148 |

Quyết định duyệt graph (BGE-M3, cộng trên mọi issue):

| Quyết định | Số lần |
|---|---|
| `DISCOVERY_ONLY` | 3,15 triệu |
| `ACCEPTED` | 2,52 triệu |
| `CYCLE_PREVENTED` | 1,88 triệu |
| `BUDGET_EXCEEDED` | 1,18 triệu |
| `RUNTIME_GATE/UNKNOWN_APPLICABILITY` | 0,60 triệu |

### 10.2. Graph hiện hành so với không graph và SEED200 (sau rerank, bge-v2-m3)

| Cấu hình | recall@10 | MRR@10 | recall@100 | complete@50 |
|---|---|---|---|---|
| C1-SEED200 (RRF 1–200, không graph) | 0,523 | 0,378 | 0,809 | 0,657 |
| RRF100, không graph | **0,582** | **0,407** | 0,763 | 0,580 |
| RRF100 + graph hiện hành (C1) | 0,561 | 0,392 | 0,834 | 0,685 |

Chênh lệch (CI 95% theo câu, thắng/thua):

| So sánh | Chỉ số | Chênh | CI 95% | Thắng/thua |
|---|---|---|---|---|
| Graph − không graph (BGE-M3) | recall@10 | −0,021 | [−0,055; +0,014] | 5/13 |
| Graph − không graph (BGE-M3) | recall@100 | +0,071 | [+0,043; +0,103] | |
| Graph − không graph (BGE-M3) | complete@50 | +0,105 | [+0,056; +0,161] | |
| Graph − không graph (C1-mmBERT real_v5) | recall@10 | **−0,043** | [−0,075; −0,016] | 1/12 |
| Graph − không graph (C1-mmBERT real_v5) | recall@100 | +0,043 | [+0,021; +0,070] | |
| Graph − không graph (C1-mmBERT real_v5) | complete@50 | +0,049 | [+0,014; +0,091] | |
| RRF100 không graph − SEED200 | recall@10 | **+0,059** | [+0,028; +0,095] | 17/2 |
| RRF100 không graph − SEED200 | recall@100 | −0,047 | | |
| RRF100 không graph − SEED200 | complete@50 | −0,077 | | |

### 10.3. Chỗ nghẽn

1. **Budget ứng viên trong graph (trần 200):** 53/85 cặp gold ngoài RRF100 đã được graph chạm tới nhưng bị `BUDGET_EXCEEDED` cắt trước khi thành ứng viên. Đây là chỗ nghẽn lớn nhất về độ phủ.
2. **Thứ tự nhận ứng viên graph không theo độ liên quan:** chỉ 0,4–0,7% Điều mới do graph thêm là gold. Phần còn lại là nhiễu cùng văn bản (mục 3.3).
3. **Nhiễu đó lọt vào top 10 sau rerank:** reranker chấm Điều graph cao ngang Điều seed, đẩy gold ra khỏi top 10. Vì vậy graph làm giảm recall@10, dù tăng recall@100 và complete@50.

### 10.4. Trả lời câu hỏi còn mở ở mục 3.7

C1 có graph hơn SEED200 +0,039 ở recall@10. Phần hơn này **không do graph**:
- Chỉ RRF100 không graph đã hơn SEED200 +0,059, CI không chứa 0.
- Graph còn kéo RRF100 xuống 0,021.

Như vậy RRF hạng 101–200 làm loãng top 10 của reranker. Điều này khớp với nhận định "nhiều khả năng" của Toàn ở `CURRENT_STATE.md:144`, giờ đã có số đo.

## 11. Sửa thử

### 11.1. Nới budget và xếp đuôi graph theo độ liên quan

Mọi biến thể đặt `expansion_candidate_budget = expansion_node_budget = max_paths = 1000`. Code cũ chặn mức trên 200, nên đã nâng trần lên `MAX_EXPANSION_BUDGET = 2000` (mục 12). Các biến thể khác nhau ở thứ tự nhận ứng viên chỉ đến từ graph vào các suất còn lại (`graph_tail_order`):

| Biến thể | Thứ tự đuôi graph | Gold bị budget chặn | Gold graph đưa vào pool | Điều mới graph thêm (độ chính xác gold) | recall@100 của pool |
|---|---|---|---|---|---|
| Hiện hành (budget 200) | `graph_rank` (thứ tự duyệt) | 53 | 26 | 3.917 (0,66%) | 0,834 |
| v4 `big_hash` | `graph_rank` | 5 | 26 | 8.936 (0,29%) | 0,835 |
| v1 `bm25` | BM25 trên câu hỏi | 5 | 34 | 5.106 (0,67%) | 0,851 |
| v3 `dense` | dense BGE-M3 | 5 | **35** | 3.459 (**1,01%**) | **0,870** |
| v2 `rrf` | RRF(BM25, dense) | 5 | 31 | 3.981 (0,78%) | 0,858 |

**Kết quả:**
- Nới budget gỡ được chỗ nghẽn 1: gold được graph chạm tới tăng từ 26 lên 74 trên 85 cặp ngoài RRF100.
- Thứ tự nhận quyết định có bao nhiêu gold vào được pool. Xếp theo dense hoặc BM25 cho pool tốt nhất.
- **Chưa gỡ được chỗ nghẽn 3:** với thứ tự thuần theo điểm reranker, recall@10 vẫn thấp hơn RRF100 không graph (v1 0,536, v3 0,537 so với 0,582).

### 11.2. Chính sách xếp hạng sau rerank (`graph_rank_policy`)

| Chính sách | Cách xếp |
|---|---|
| `score` | Hiện hành: thuần theo điểm reranker |
| `seed_articles_first` | Mọi Điều có seed xếp trước các Điều chỉ graph mới đưa vào |
| `seed_units_first` | Mọi unit seed xếp trước mọi unit graph |
| `seed_top10` (trong `src` là `seed_top_k`, k = 10) | 10 suất Điều đầu lấy từ seed theo điểm reranker; từ suất thứ 11 trở đi xếp mọi unit còn lại theo điểm |

Kết quả với bge-v2-m3 (nguồn: `.scratch/rerank_swap/policy_bge/*.txt`, kernel v3):

| Cấu hình | recall@10 | MRR@10 | recall@100 | complete@50 |
|---|---|---|---|---|
| C1-SEED200 (mốc hiện hành) | 0,523 | 0,378 | 0,809 | 0,657 |
| RRF100 không graph | 0,582 | 0,407 | 0,763 | 0,580 |
| Graph hiện hành, `score` | 0,561 | 0,392 | 0,834 | 0,685 |
| v1 `bm25`, `score` | 0,536 | 0,379 | 0,851 | 0,699 |
| v1 `bm25`, `seed_articles_first` | 0,573 | 0,397 | 0,851 | 0,664 |
| **v1 `bm25`, `seed_top10`** | **0,582** | **0,407** | **0,851** | **0,699** |
| v3 `dense`, `seed_top10` | 0,582 | 0,407 | 0,870 | 0,692 |
| v4 `big_hash`, `seed_top10` | 0,582 | 0,407 | 0,835 | 0,636 |

Chênh lệch có CI:

| So sánh | Chỉ số | Chênh | CI 95% | Thắng/thua |
|---|---|---|---|---|
| v1 `bm25` + `seed_top10` − SEED200 | recall@10 | +0,059 | [+0,027; +0,096] | 17/2 |
| v1 `bm25` + `seed_top10` − SEED200 | MRR@10 | +0,029 | [+0,013; +0,048] | |
| v1 `bm25` + `seed_top10` − SEED200 | recall@100 | +0,041 | [+0,016; +0,072] | 16/2 |
| v1 `bm25` + `seed_top10` − SEED200 | complete@50 | +0,042 | [0,000; +0,084] | 8/2 |
| v1 `bm25` + `seed_top10` − không graph | recall@10 | 0 | | |
| v1 `bm25` + `seed_top10` − không graph | recall@100 | +0,088 | [+0,056; +0,125] | 28/0 |
| v1 `bm25` + `seed_top10` − không graph | complete@50 | +0,119 | [+0,070; +0,175] | 17/0 |
| v3 `dense` + `seed_top10` − SEED200 | recall@100 | +0,061 | [+0,027; +0,097] | 20/4 |
| v3 `dense` + `seed_top10` − SEED200 | complete@50 | +0,035 | [−0,014; +0,084] | |

**Cách đọc:**
- `seed_top10` cho top 10 đúng bằng RRF100 không graph, nên recall@10 và MRR@10 bằng nhau. Graph chỉ tác động từ vị trí 11 trở đi.
- **Phần hơn SEED200 ở top 10 đến từ việc bỏ RRF 101–200, không đến từ graph.** Đóng góp của graph là recall@100 và complete@50: so với không graph tăng +0,088 và +0,119, không câu nào thua.
- `seed_articles_first` tốn complete@50 khoảng −0,03 so với `score`. `seed_top10` không tốn chỉ số này.
- Với C1-mmBERT real_v5, đã đo `seed_articles_first` trên v1 `bm25`: recall@10 0,594, bằng không graph (0,594); recall@100 +0,050 [+0,028; +0,077]; complete@50 +0,049 [+0,014; +0,091]. `seed_top10` chưa chạy cho mmBERT.

## 12. Thay đổi trong `src` (chưa commit, mặc định không đổi)

| File | Thay đổi |
|---|---|
| `graph.py`, `evidence.py` | Thêm hằng `MAX_EXPANSION_BUDGET = 2000`, thay trần cứng 200 của `expansion_candidate_budget` và `expansion_node_budget`. Config mặc định vẫn 200 |
| `c1_pipeline.py`, `_admit_full_candidates` | Tùy chọn `graph_tail_order`: `graph_rank` (mặc định, hành vi cũ), `bm25`, `dense`, `rrf`. Đuôi graph được xếp theo điểm kênh trên câu hỏi (RRF k = 60 khi gộp nhiều kênh) |
| `c1_pipeline.py`, `_score_and_finalize` | Tùy chọn `graph_rank_policy`: `score` (mặc định), `seed_articles_first`, `seed_top_k` (kèm `graph_seed_top_k`, mặc định 10, phải là số nguyên dương) |

**Kiểm tra:**
- `ruff check` và `ruff format --check` sạch trên `src`.
- `pytest tests/test_c1_*.py tests/integration/test_content_graph_semantics.py` (WSL `~/qa_probe_venv`): 133 passed, 34 xfailed.
- `srccheck` chạy code `src` với v1 `bm25` + `seed_top_k`: 6/6 câu cho cùng thứ tự với mô phỏng.

`configs/retrieval/c1_full.json` chưa đổi. Muốn bật thì nên thêm một config riêng; việc này cần Toàn quyết định.

## 13. Thay reranker

### 13.1. Cách làm

- **Rerank pointwise:** reranker chấm từng cặp (câu hỏi, unit) độc lập, nên chỉ cần chấm một lần mọi cặp xuất hiện trong các pool. Sau đó mô phỏng mọi cấu hình bằng cùng bảng điểm, không chạy lại graph.
- **Tập cặp:** `pairs_bge_all.jsonl.gz` có 68.347 cặp trên 5.525 unit, chia nhóm ưu tiên. Nhóm 0 là pool SEED200 (24.904 cặp); các nhóm sau là pool của từng biến thể graph.
- **Cửa sổ dài:** giống `B0Reranker`. `max_length` 1024, chồng lấp min(64, budget/4), lấy max qua các cửa sổ.
- **Kiểm trước khi chấm:**
  - bge-v2-m3 fp32 chạy lại phải khớp điểm gốc ≤ 1e-3; thực tế lệch 1,9e-5.
  - Mỗi model chạy thử fp16 trên 252 cặp; nếu ra NaN thì thử fp32 hoặc bỏ model.
- **Model:** đều giấy phép Apache-2.0, revision Hugging Face ghim ngày 19/11. jina-reranker v3 bị loại vì giấy phép CC-BY-NC và là reranker listwise.

| Khóa | Model | Cách tính điểm |
|---|---|---|
| bge-v2-m3 (hiện hành) | BAAI/bge-reranker-v2-m3 | logit seqcls |
| aiteamvn | AITeamVN/Vietnamese_Reranker | logit seqcls |
| viranker | namdp-ptit/ViRanker | logit seqcls |
| gte-ml | Alibaba-NLP/gte-multilingual-reranker-base | logit seqcls |
| qwen3-0.6b / qwen3-4b / qwen3-8b | Qwen/Qwen3-Reranker-{0.6B,4B,8B} | logit("yes") − logit("no"), template của model card, instruct riêng cho luật lao động |
| bge-gemma | BAAI/bge-reranker-v2-gemma | logit "Yes", prompt của model card |
| zerank-2 | zeroentropy/zerank-2-reranker | logit "Yes", template của model card |

### 13.2. Kết quả kernel a (đủ 68.347 cặp, fp16)

Nguồn: `.scratch/rerank_swap/rrswap/kernel_a.{txt,json}` (lệnh `rrswap`). Kiểm chứng: số của bge-v2-m3 khớp kernel v3 (SEED200 0,523; RRF100 0,582).

**Mỗi reranker xếp lại đúng pool SEED200:**

| Reranker | recall@10 | MRR@10 | complete@50 | Thời gian chấm (2 × T4) |
|---|---|---|---|---|
| bge-v2-m3 (hiện hành) | 0,523 | 0,378 | 0,657 | |
| **Qwen3-Reranker-4B** | **0,657** | **0,595** | 0,657 | 4,3 giờ |
| Qwen3-Reranker-0.6B | 0,571 | 0,480 | 0,643 | 0,9 giờ |
| AITeamVN | 0,482 | 0,406 | 0,629 | 0,3 giờ |
| bge-reranker-v2-gemma | 0,507 | 0,384 | 0,643 | 1,9 giờ |
| gte-multilingual | 0,465 | 0,301 | 0,622 | 0,2 giờ |
| ViRanker | 0,419 | 0,308 | 0,622 | 0,3 giờ |

**Chênh so với bge-v2-m3 trên cùng pool:**

| Reranker | Chỉ số | Chênh | CI 95% | Thắng/thua |
|---|---|---|---|---|
| Qwen3-Reranker-4B | recall@10 | **+0,134** | [+0,073; +0,196] | 43/13 |
| Qwen3-Reranker-4B | MRR@10 | **+0,218** | [+0,157; +0,281] | |
| Qwen3-Reranker-0.6B | recall@10 | +0,048 | [−0,018; +0,115] | |
| Qwen3-Reranker-0.6B | MRR@10 | +0,102 | [+0,040; +0,167] | |
| AITeamVN | recall@10 | −0,041 | [−0,097; +0,017] | |
| AITeamVN | MRR@10 | +0,028 | [−0,031; +0,088] | |
| bge-reranker-v2-gemma | recall@10 | −0,015 | [−0,067; +0,034] | |
| bge-reranker-v2-gemma | MRR@10 | +0,006 | [−0,045; +0,058] | |
| gte-multilingual | recall@10 | −0,058 | [−0,122; +0,005] | |
| gte-multilingual | MRR@10 | −0,077 | [−0,132; −0,021] | |
| ViRanker | recall@10 | −0,103 | [−0,157; −0,053] | |
| ViRanker | MRR@10 | −0,070 | [−0,108; −0,032] | |

Trên pool SEED200, recall@100 bằng nhau ở mọi reranker vì pool này có không quá 100 Điều.

**Qwen3-Reranker-4B ghép với graph** (so với mốc hiện hành SEED200 + bge-v2-m3):

| Cấu hình | recall@10 | MRR@10 | recall@100 | complete@50 |
|---|---|---|---|---|
| SEED200 + bge-v2-m3 (mốc) | 0,523 | 0,378 | 0,809 | 0,657 |
| SEED200 + Qwen3-4B | 0,657 | 0,595 | 0,809 | 0,657 |
| RRF100 không graph + Qwen3-4B | 0,664 | 0,591 | 0,763 | 0,580 |
| v1 `bm25` + `score` + Qwen3-4B | 0,659 | 0,598 | 0,851 | 0,720 |
| **v1 `bm25` + `seed_top10` + Qwen3-4B** | **0,664** | **0,591** | **0,851** | **0,720** |
| v3 `dense` + `seed_top10` + Qwen3-4B | 0,664 | 0,591 | 0,870 | 0,713 |

Chênh của v1 `bm25` + `seed_top10` + Qwen3-4B so với mốc:

| Chỉ số | Chênh | CI 95% | Thắng/thua |
|---|---|---|---|
| recall@10 | +0,141 | [+0,084; +0,201] | 39/9 |
| MRR@10 | +0,213 | [+0,153; +0,275] | |
| recall@100 | +0,041 | [+0,015; +0,072] | |
| complete@50 | +0,063 | [+0,021; +0,112] | |

Cả bốn chỉ số có CI không chứa 0. Với v3 `dense`: recall@100 +0,061 [+0,027; +0,099], complete@50 +0,056 [+0,007; +0,105].

**Nhận xét:**
- Qwen3-4B là reranker duy nhất hơn bge-v2-m3 rõ, và mức hơn giữ trên mọi pool:
  - RRF100: +0,082 recall@10;
  - pool có graph: +0,08 đến +0,12 recall@10.
- Với Qwen3-4B, graph thứ tự `score` gần bằng `seed_top10`: recall@10 0,659 so với 0,664. Nhiều khả năng reranker mạnh hơn lọc được nhiễu graph tốt hơn, nhưng chưa kiểm riêng.
- Reranker tiếng Việt (AITeamVN, ViRanker) và gte-multilingual không hơn bge-v2-m3.

### 13.3. Lưu ý về kết quả reranker

- **Điểm fp16 bị trùng:** điểm tính ở fp16 nên trùng nhau trong top 12 của pool SEED200 ở 38/143 câu (Qwen3-4B), 44 câu (Qwen3-0.6B), 50 câu (bge-gemma). Điểm trùng được phân thứ tự theo id. Mức hơn của Qwen3-4B lớn hơn nhiều so với nhiễu này, nhưng lượt chính thức nên tính điểm cuối ở fp32.
- **Chi phí:** Qwen3-4B mất 4,3 giờ cho 68.347 cặp trên 2 × T4, trong khi các reranker cỡ nhỏ (AITeamVN, ViRanker, gte) chỉ mất 0,2–0,3 giờ. Thời gian của bge-v2-m3 trên cùng tập cặp chưa đo, vì điểm bge lấy lại từ các lượt trước.

### 13.4. Kernel b (zerank-2, Qwen3-8B)

Kernel `locnguyenwpgg/tlcn-rerank-swap-b` COMPLETE 19/11 sau 11,08 giờ. Output: `.scratch/kaggle_out/rerank_swap_b/out/`. Kết quả so sánh: `.scratch/rerank_swap/rrswap/kernel_b_{zerank,q8_seed200,q8_v1}.{txt,json}`; các file json có điểm theo từng câu.

**Độ phủ:**
- **zerank-2:** đủ 68.347 cặp, fp16, mất 3,5 giờ trên 2 × T4.
- **Qwen3-8B:** hết giờ khi mới chấm 32.904 cặp. Model chia qua 2 GPU trong một tiến trình, chạy 7,4 giờ. Đủ pool SEED200 (nhóm 0, 24.904 cặp) và 8.000/9.195 cặp của pool v1 `bm25`. Vì vậy:
  - Qwen3-8B được so trên pool SEED200 với đủ 143 câu;
  - so trên pool v1 `bm25` chỉ được 123 câu đủ điểm;
  - pool dense chưa có.

**Trên pool SEED200, 143 câu:**

| Reranker | recall@10 | MRR@10 |
|---|---|---|
| bge-v2-m3 (hiện hành) | 0,523 | 0,378 |
| Qwen3-Reranker-4B | 0,657 | 0,595 |
| zerank-2 | 0,669 | 0,593 |
| **Qwen3-Reranker-8B** | **0,702** | **0,606** |

| So sánh | Chỉ số | Chênh | CI 95% | Thắng/thua |
|---|---|---|---|---|
| zerank-2 − bge | recall@10 | +0,147 | [+0,087; +0,209] | 44/9 |
| zerank-2 − bge | MRR@10 | +0,215 | [+0,150; +0,282] | |
| Qwen3-8B − bge | recall@10 | **+0,179** | [+0,121; +0,240] | 46/7 |
| Qwen3-8B − bge | MRR@10 | **+0,228** | [+0,169; +0,289] | |
| Qwen3-8B − Qwen3-4B | recall@10 | +0,046 | [+0,008; +0,088] | 19/8 |
| Qwen3-8B − Qwen3-4B | MRR@10 | +0,010 | CI chứa 0 | |
| Qwen3-8B − zerank-2 | recall@10 | +0,033 | [−0,001; +0,071] | 12/8 |
| zerank-2 − Qwen3-4B | recall@10 | +0,013 | [−0,028; +0,056] | |

Với reranker mạnh, thứ tự `score` trên pool có graph không còn làm hại top 10. Chênh so với RRF100 không graph của chính reranker đó:

| Reranker | Pool | recall@10 | CI 95% | MRR@10 | CI 95% |
|---|---|---|---|---|---|
| bge-v2-m3 | v1 `bm25` | −0,046 | [−0,082; −0,011] | | |
| Qwen3-4B | v1 `bm25` | −0,005 | [−0,041; +0,028] | | |
| Qwen3-4B | graph hiện hành | −0,046 | [−0,089; −0,005] | | |
| zerank-2 | v1 `bm25` | +0,025 | [−0,005; +0,057] | | |
| zerank-2 | v3 `dense` | +0,038 | [−0,001; +0,080] | +0,015 | [0,000; +0,033] |
| Qwen3-8B (123 câu) | v1 `bm25` | +0,027 | [−0,014; +0,070] | | |

Nếu dùng zerank-2 hoặc Qwen3-8B, `seed_top10` không còn cần thiết, và thứ tự `score` có xu hướng tốt hơn. CI vẫn chứa 0, nên đây chưa phải kết luận.

**Cấu hình tốt nhất đo được, zerank-2 + v3 `dense` + `score`** (143 câu): recall@10 0,700, MRR@10 0,611, recall@100 0,870, complete@50 0,720. So với mốc SEED200 + bge-v2-m3:

| Chỉ số | Chênh | CI 95% | Thắng/thua |
|---|---|---|---|
| recall@10 | +0,178 | [+0,114; +0,242] | 50/10 |
| MRR@10 | +0,233 | [+0,167; +0,300] | |
| recall@100 | +0,061 | [+0,027; +0,099] | |
| complete@50 | +0,063 | [+0,014; +0,119] | |

zerank-2 + v1 `bm25` + `score`: recall@10 0,687, chênh +0,165 [+0,103; +0,228] so với mốc.

Qwen3-8B + v1 `bm25` + `score`, trên 123 câu: recall@10 0,705, chênh +0,188 [+0,119; +0,259] so với mốc trên cùng 123 câu. Hơn zerank-2 cùng cấu hình +0,021 [−0,015; +0,061], CI chứa 0.

**Nhận xét:**
- Ba reranker LLM lớn đều hơn bge-v2-m3 rõ, mức +0,13 đến +0,18 recall@10:
  - Qwen3-8B cao nhất;
  - zerank-2 và Qwen3-4B ngang nhau.
- Qwen3-8B chỉ hơn Qwen3-4B rõ ở recall@10 (+0,046), và chưa phân biệt được với zerank-2. Trong khi đó Qwen3-8B chậm hơn nhiều: khoảng 4 lần thời gian cho mỗi cặp so với Qwen3-4B.
- zerank-2 là lựa chọn cân bằng: điểm ngang Qwen3-4B và chấm nhanh hơn (3,5 giờ so với 4,3 giờ cho 68.347 cặp).
- Giấy phép zerank-2 ghi trong registry là Apache-2.0 tại thời điểm ghim revision. Cần đọc lại model card trước khi dùng chính thức.

## 14. Kết luận tạm (thăm dò)

1. **Chỗ nghẽn của graph đã xác định được:**
   - budget ứng viên 200 làm mất 53/85 gold ngoài RRF100;
   - thứ tự nhận ứng viên graph không theo độ liên quan;
   - Điều graph thêm (độ chính xác gold dưới 1%) chen vào top 10 sau rerank.
2. **Cách làm cho graph dùng được:**
   - nới budget lên 1000 và xếp đuôi graph theo BM25 hoặc dense;
   - giữ top 10 từ seed (`seed_top10`).
   - Kết quả: graph không còn làm hại top 10, và thêm recall@100 (+0,088 đến +0,108) cùng complete@50 (+0,11 đến +0,12) so với không graph, CI không chứa 0.
3. **Phần cải thiện lớn nhất ở top 10 đến từ reranker,** không đến từ graph. Các reranker LLM (Qwen3-4B, zerank-2, Qwen3-8B) tăng recall@10 khoảng +0,13 đến +0,18 và MRR@10 khoảng +0,21 đến +0,23 so với bge-v2-m3.
4. **Với reranker mạnh, graph thứ tự `score` không còn làm hại top 10.** Với zerank-2 và Qwen3-8B, chênh so với không graph là +0,025 đến +0,038, nhưng CI vẫn chứa 0.
5. **Ứng viên cấu hình cho lượt chính thức:** v3 `dense` (budget 1000) + `score` + zerank-2.
   - Kết quả: recall@10 0,700, MRR@10 0,611, recall@100 0,870, complete@50 0,720; cả 4 chỉ số hơn mốc SEED200 + bge, CI không chứa 0.
   - Phương án dự phòng: Qwen3-8B (recall@10 cao nhất nhưng rất chậm), hoặc v1 `bm25` nếu không muốn đuôi graph phụ thuộc dense.
   - Với bge-v2-m3 hoặc Qwen3-4B thì nên dùng `seed_top_k`.

**Giới hạn (phải nêu cùng số):**
- Cấu hình, chính sách và reranker đều được chọn **sau khi đã xem kết quả**, trên cùng 143 câu. Không có tập kiểm độc lập, nên đây là thăm dò.
- recall@100 là chỉ số post hoc.
- Số do script rà tự chấm (gold dựng lại 324 cặp), chưa qua `score_panel.py`. Chưa chạy pipeline thật.
- Replay dùng seed của C1-SEED200 (BGE-M3 chưa fine-tune). Riêng C1-mmBERT real_v5 mới đo phễu và `seed_articles_first`.
- Đóng góp của graph chỉ là phần từ vị trí 11 trở đi. Không được viết "graph tăng recall@10".
- Dataset Kaggle tạo trên `locnguyenwpgg`, không trên `phctontrn` như `AGENTS.md` quy định.

## 15. Việc tiếp theo

- [x] Kernel b xong: tải cache, chạy `rrswap` cho zerank-2 và Qwen3-8B, điền mục 13.4 (20/11).
- [ ] Chốt reranker và cấu hình graph. Đề xuất: zerank-2 + v3 `dense` + `score` (mục 14).
- [ ] Đọc lại model card zerank-2 để kiểm giấy phép trước khi dùng chính thức.
- [x] Gộp zerank-2 + Qwen3-8B: chấm 8.965 cặp còn thiếu trên pool GD1000 và đo gộp điểm (21/11, mục 18).
- [ ] Hỏi trước khi chạy lượt chính thức bằng reranker gộp (mục 18.4).
- [ ] Kiểm lại cấu hình đã chọn trên một tập dev không thuộc 143 câu panel.
- [ ] Nếu cần so Qwen3-8B đầy đủ: chấm nốt 35.443 cặp còn thiếu, khoảng 8 giờ GPU (cần hỏi trước).
- [ ] Ước tính chi phí, rồi **hỏi trước** khi chạy lượt chính thức bằng pipeline thật trên 143 câu, chấm bằng `score_panel.py`. Gồm: thêm config riêng thay vì sửa `c1_full.json`; reranker mới trong `B0Reranker` và tính điểm cuối ở fp32.
- [ ] Chạy `seed_top10` cho C1-mmBERT real_v5 để kiểm hướng kết quả có giữ khi đổi dense.
- [ ] Toàn quyết định có đưa tùy chọn `src` vào code chính hay không; đến lúc đó vẫn không commit.
- [ ] Dọn: xóa junction `D:\home\sin235\Projects\TLCN`; các script rà vẫn không đưa lên repo.

## 16. Lượt chạy chính thức (20/11/2026, xong cả 2 kernel)

Sáng duyệt ngày 20/11: chạy trên acc1 (`sangphanwpgg`), kèm kernel đối chứng.

| Kernel | Hệ | Cấu hình |
|---|---|---|
| `sangphanwpgg/tlcn-c1-gd1000-zr2` | `C1-GD1000-ZR2` | C1 full (`retrieve(mode="full")`) với `configs/retrieval/c1_full_graph_dense1000.json`: budget graph 1000, `graph_tail_order=dense`, `graph_rank_policy=score`. Reranker zerank-2 |
| `sangphanwpgg/tlcn-c1-seed200-zr2` | `C1-SEED200-ZR2` | Như `C1-SEED200` (RRF 1..200, không graph, nhánh seed), chỉ thay reranker bằng zerank-2. Dùng để tách phần do reranker với phần do graph |

**Code:**
- `src/labor_law_rag/retrieval/llm_reranker.py` (lớp mới `LlmYesReranker`).
- `C1Pipeline(reranker_model=...)`, mặc định vẫn là bge-reranker-v2-m3.
- `scripts/run_c1_rerank_swap_kaggle.py` (runner) và `scripts/build_c1_rerank_swap_kernel.py` (dựng kernel).
- Test: `tests/test_llm_reranker.py`. Bộ test liên quan: 139 passed, 34 xfailed; Ruff sạch.
- Tất cả **chưa commit**.

**Dữ liệu và code trong kernel:**
- Dữ liệu là gói `phctontrn/tlcn-rebuild-20261114-pkg`, kernel kiểm manifest đã khóa `6db5bd8e…`.
- Code là `src` của cây làm việc (HEAD `f782932` cộng thay đổi chưa commit). Kernel phủ 24 file khác bản trong gói, rồi kiểm sha của toàn bộ 148 file `.py` (payload lần 1 `0e7fc0a3…`, lần 2 `39120a59…`).

**Cách chạy:**
- Smoke 3 câu SMOKE trước.
- Sau đó chia 140 câu còn lại thành 2 shard, mỗi shard một GPU.
- Merge theo (panel, system, query_id), ghi `completion_receipt.json` và `SHA256SUMS` ở `out/final/`.

**Parity (dừng khi lệch):**
- 100 seed đầu của RRF trùng hash `fused_top` của lượt native Q1, áp dụng cho mọi câu.
- Câu SMOKE: điểm zerank-2 khớp lượt rà (lệch tối đa ≤ 0,2, trung bình ≤ 0,05). Ngưỡng này đặt sau khi so `LlmYesReranker` với bộ chấm của bản rà trên Qwen3-Reranker-0.6B: 252 cặp, lệch tối đa 0,07, trung bình 0,02.
- Câu SMOKE của `C1-GD1000-ZR2`: pool 200 unit trùng pool của replay v3_dense. Câu khác chỉ ghi lệch pool vào receipt, không dừng.

**Lần đẩy 1 (version 1, 20/11 khoảng 01:16):** cả hai kernel ERROR ở smoke sau khoảng 11 phút.
- Nguyên nhân: lỗi code của runner, không phải do lệch parity. Lệnh `rt.log("query", ..., stage=stage)` trùng tên với tham số đầu của `runtime.log(stage, **fields)`, gây `TypeError: log() got multiple values for argument 'stage'`.
- Trước khi lỗi, kernel đã kiểm xong graph (54.704 node, 116.563 cạnh, 25.741 `HAS_VERSION`) và câu SMOKE đầu đã chạy hết retrieval, rerank và kiểm parity.
- Sửa: đổi khóa log thành `run_stage`.
- Log lỗi tải về `.scratch/official_run/dl_err/` (không đưa lên repo).

**Lần đẩy 2 (version 2, 20/11 10:38):** dựng lại kernel với payload `39120a59…`.

### 16.1. `C1-SEED200-ZR2`: COMPLETE (20/11 12:32, 1,91 giờ)

**Output:** `artifacts/runs/expand/rerank_swap_official_2026-11-20/C1-SEED200-ZR2/` (vùng ignore), gồm:
- `results.jsonl` và `completion_receipt.json`; `SHA256SUMS` kiểm khớp;
- thư mục `stages/` chứa receipt của smoke và 2 shard, `kernel_final.json`, `kernel.log`, `pip_freeze.txt`.

**Receipt:**
- 143/143 câu, 0 `RUN_FAILURE`;
- prefix 100 của RRF khớp 143/143;
- điểm zerank-2 trên 3 câu SMOKE (539 cặp) lệch tối đa 0,027, trung bình 0,005 đến 0,006 mỗi câu. Thứ tự không trùng tuyệt đối với bản rà, vì có các điểm gần bằng nhau;
- torch `2.11.0+cu130`, zerank-2 revision `5eae30d5…`, fp16 với head fp32.

**Kiểm pool:** so với lượt `C1-SEED200` (bge, `docs/reports/C1_seed200/results.jsonl`), `fused_top`, `pre_rerank` và tập unit đem rerank trùng nhau trên cả 143 câu. Vì vậy chênh lệch sau rerank chỉ do đổi reranker.

**Cách chấm:** `score_panel.py score` với config rebuild chưa chạy được trên máy này, vì config ghim hai input chưa có ở local:
- `scoring_inputs/B0.jsonl` (config đang ở trạng thái `DRAFT_AWAITING_NEW_NATIVE_B0_RESULTS`);
- bộ `gold_reference` v48.

Vì vậy số dưới đây chấm bằng đúng hàm `score_query` của `panel_scoring.py`, với gold của bản rà: gold gốc cộng overlay TEXTUAL/DATE qua cổng tại `legal_as_of`, gold_reference lấy v51 thay v48, tổng 324 cặp. CI là bootstrap ghép cặp theo câu, 10.000 lần, seed 7. Script chấm để ở scratchpad, không đưa lên repo; số liệu lưu ở `.scratch/official_run/score/seed200_zr2.json`.

**Bảng 16.1.** Sau rerank, 143 câu, gold rebuild 324 cặp, **bản nháp, chưa đóng băng**:

| Hệ | recall@10 | MRR@10 | recall@100 | complete@50 | temporal_invalid@10 |
|---|---|---|---|---|---|
| `C1-SEED200-ZR2` (pool SEED200, zerank-2) | **0,669** | **0,593** | 0,809 | 0,657 | 0,000 |
| `C1-SEED200` (pool SEED200, bge) | 0,523 | 0,378 | 0,809 | 0,657 | 0,000 |
| `C1-HYB` (native có graph, bge) | 0,518 | 0,392 | 0,923 | 0,678 | 0,000 |
| `C1-HYB-NG` (native không graph, bge) | 0,518 | 0,392 | 0,938 | 0,692 | 0,000 |

**Bảng 16.2.** Chênh lệch ghép cặp, sau rerank:

| Cặp | recall@10 | MRR@10 | recall@100 | complete@50 |
|---|---|---|---|---|
| ZR2 − `C1-SEED200` | +0,147 [+0,087; +0,209], thắng 44 / thua 9 | +0,215 [+0,150; +0,282] | 0 (cùng pool) | 0 |
| ZR2 − `C1-HYB` | +0,151 [+0,091; +0,213] | +0,200 [+0,131; +0,271] | −0,114 [−0,161; −0,072] | −0,021 [−0,091; +0,049] |
| ZR2 − `C1-HYB-NG` | +0,152 [+0,091; +0,214] | +0,201 [+0,132; +0,271] | −0,129 [−0,174; −0,089] | −0,035 [−0,098; +0,028] |

**Nhận xét:**
- Lượt chính thức cho đúng số của bản rà kernel b (`zerank-2|SEED200`: 0,6694 / 0,5931 / 0,8093 / 0,6573). Như vậy cách chấm lại điểm trên pool đã lưu (mục 13) không làm lệch kết quả.
- Trên cùng pool SEED200, đổi bge sang zerank-2 tăng recall@10 thêm 0,147 và MRR@10 thêm 0,215; CI của cả hai không chứa 0.
- So với hai lượt native (bge), zerank-2 trên pool SEED200 cao hơn ở top 10. Nhưng recall@100 thấp hơn rõ, vì pool SEED200 chỉ có 200 unit và không có graph. complete@50 có CI chứa 0, nên chưa kết luận được.
- Hai so sánh với lượt native cùng lúc đổi hai thứ (pool và reranker), nên chỉ dùng làm đối chiếu. So sánh tách riêng phần của graph là `C1-GD1000-ZR2` trừ `C1-SEED200-ZR2`, chờ kernel còn lại.

### 16.2. `C1-GD1000-ZR2`: COMPLETE (20/11 13:21, 2,73 giờ)

**Output:** `artifacts/runs/expand/rerank_swap_official_2026-11-20/C1-GD1000-ZR2/` (vùng ignore), bố cục như mục 16.1; `SHA256SUMS` kiểm khớp.

**Receipt:**
- 143/143 câu, 0 `RUN_FAILURE`;
- prefix 100 của RRF khớp 143/143;
- pool 200 unit trùng pool của replay v3_dense trên cả 143/143 câu. Phần kiểm này bắt buộc với 3 câu SMOKE; 140 câu còn lại không lệch câu nào;
- điểm zerank-2 trên 3 câu SMOKE (600 cặp) lệch tối đa 0,027;
- config graph `configs/retrieval/c1_full_graph_dense1000.json`.

Cách chấm như mục 16.1: `score_query` với gold rebuild 324 cặp, bootstrap ghép cặp theo câu, 10.000 lần, seed 7. Số liệu lưu ở `.scratch/official_run/score/gd1000_zr2.json`.

**Bảng 16.3.** Sau rerank, 143 câu, gold rebuild 324 cặp, **bản nháp, chưa đóng băng**:

| Hệ | recall@10 | MRR@10 | recall@100 | complete@50 | temporal_invalid@10 |
|---|---|---|---|---|---|
| `C1-GD1000-ZR2` (graph budget 1000, đuôi dense, zerank-2) | **0,700** | **0,609** | 0,870 | **0,720** | 0,000 |
| `C1-SEED200-ZR2` (không graph, zerank-2) | 0,669 | 0,593 | 0,809 | 0,657 | 0,000 |
| `C1-SEED200` (không graph, bge) | 0,523 | 0,378 | 0,809 | 0,657 | 0,000 |
| `C1-HYB` (native có graph, bge) | 0,518 | 0,392 | 0,923 | 0,678 | 0,000 |
| `C1-HYB-NG` (native không graph, bge) | 0,518 | 0,392 | 0,938 | 0,692 | 0,000 |

**Bảng 16.4.** Chênh lệch ghép cặp, sau rerank:

| Cặp | recall@10 | MRR@10 | recall@100 | complete@50 |
|---|---|---|---|---|
| GD1000 − SEED200, cùng zerank-2 (phần của graph) | +0,031 [+0,003; +0,064], thắng 9 / thua 3 | +0,016 [+0,005; +0,030] | +0,061 [+0,027; +0,099], thắng 20 / thua 4 | +0,063 [+0,014; +0,119], thắng 12 / thua 3 |
| GD1000 − `C1-SEED200` (bge), graph và reranker cùng đổi | +0,178 [+0,114; +0,242], thắng 50 / thua 10 | +0,231 [+0,165; +0,298] | +0,061 [+0,027; +0,099] | +0,063 [+0,014; +0,119] |
| GD1000 − `C1-HYB` | +0,182 [+0,117; +0,249] | +0,217 [+0,148; +0,287] | −0,053 [−0,091; −0,017] | +0,042 [−0,021; +0,105] |
| GD1000 − `C1-HYB-NG` | +0,182 [+0,118; +0,248] | +0,217 [+0,148; +0,288] | −0,068 [−0,104; −0,036] | +0,028 [−0,042; +0,098] |

**Nhận xét:**
- Lượt chính thức khớp bản rà (`zerank-2|bge_v3_dense/score`: 0,7003 / 0,6106 / 0,8699 / 0,7203) ở recall@10, recall@100 và complete@50. MRR@10 thấp hơn 0,002; nhiều khả năng do các điểm gần bằng nhau xếp khác thứ tự.
- **Phần đóng góp của graph** (cùng pool seed, cùng zerank-2, chỉ thêm graph budget 1000 với đuôi dense): cả 4 chỉ số tăng và CI đều không chứa 0. Mức tăng ở top 10 nhỏ (recall@10 +0,031, cận dưới CI +0,003). Mức tăng rõ hơn ở recall@100 (+0,061) và complete@50 (+0,063). Đây là lần đầu trong đợt rà mà graph cho lợi ích ở top 10 với CI không chứa 0, thay vì chỉ ngang hoặc kém lượt không graph.
- So với mốc `C1-SEED200` (bge), recall@10 tăng +0,178 và MRR@10 tăng +0,231. Phần lớn mức tăng ở top 10 đến từ reranker (+0,147, mục 16.1), phần của graph là +0,031.
- So với hai lượt native (bge): recall@10 và MRR@10 cao hơn rõ, nhưng recall@100 thấp hơn (−0,05 đến −0,07). Lý do là pool rerank của lượt native lớn hơn, không giới hạn ở 200 unit. complete@50 có CI chứa 0. Phép so này đổi nhiều thành phần cùng lúc nên chỉ để đối chiếu.
- temporal_invalid@10 bằng 0 ở mọi hệ.

**Giới hạn:**
- Gold rebuild là bản nháp; overlay TEXTUAL/DATE được sửa sau khi đã xem kết quả, và tầng DATE là nhãn yếu.
- Chưa chấm bằng `score_panel.py` chính thức, vì thiếu `B0.jsonl` và gold_reference v48 (mục 16.1).
- Cấu hình (budget 1000, đuôi dense, thứ tự `score`, zerank-2) được chọn sau khi xem kết quả rà trên chính 143 câu này, nên đây không phải đánh giá độc lập.
- Mới có 1 lượt cho mỗi hệ, chưa lặp lại.
- License của zerank-2 chưa kiểm trên model card.

## 17. Phối hợp với hướng của Toàn ngày 19/11 (ghi 20/11/2026)

Nguồn hướng của Toàn: lịch sử phiên chat 18-19/11 (máy Toàn hỏng, chưa push) và code khôi phục từ kernel Kaggle `n2min43`, ghi ở `docs/ai/KHOI_PHUC_2026-11-19.md` trên nhánh `sang/recover-toan-2026-11-19` (worktree `.scratch/recover-toan`). Các quyết định 19/11 chỉ có trong lịch sử chat, chưa có trong file nào, phải được Toàn xác nhận lại.

### 17.1. Chỗ trùng và chỗ lệch

| Hạng mục | Đợt rà graph (Phần II) | Hướng của Toàn 19/11 | Hệ quả |
|---|---|---|---|
| Code | `retrieval/` (`c1_pipeline.py`, `graph.py`, `evidence.py`, `llm_reranker.py`), `configs/retrieval/`, `scripts/` | `training/` (`dense.py`, `config.py`, `losses.py`, `mine_rerank.py`, `neg_candidates.py`), `configs/training/`, `runner.py` train | Không có file chung, ghép được mà không xung đột. |
| Reranker pipeline | zerank-2 (mục 13.4, 16) | Yuanbao-Reranker-4B; Yuanbao-0.6B chỉ để lọc negative | **Lệch**, xem 17.2. |
| Nơi chọn reranker | 143 câu (cũng là tập test) | Ban đầu "chọn trên dev"; sau đó chọn theo thi 627 cặp negative của câu train (nhãn gpt-6-luna) | Cả hai cách đều chưa phải chọn trên dev độc lập. |
| Corpus và tập đánh giá | v51, panel 143 | corpus `official_v2/2026-11-18_r4`: dev_b 400 câu, test_b 1.155 câu, eval_full 2.792 câu | Lợi ích graph mới đo trên v51; phải đo lại trên r4. |
| Graph trên r4 | | Gói train r4 trên Kaggle (`phctontrn/tlcn-train-v2-20261118`) có `corpus/graph_edges.jsonl` 0 byte | Chưa biết r4 đã dựng graph cho C1 chưa (gói train có thể không cần graph); cần Toàn xác nhận. |

### 17.2. Reranker: hai bằng chứng không phủ nhau

- Thi của Toàn (627 cặp, nhãn LLM; chỉ số "xếp positive trên negative không liên quan", riêng câu chính thức N_LEX / N_STRUCT): Yuanbao-4B 0,81 / 0,84; Qwen3-Reranker-4B 0,76 / 0,81; Yuanbao-8B 0,85 / 0,87; bge-reranker-v2-m3 0,54 / 0,60. Không có zerank-2. Số lấy từ lịch sử chat; output điểm còn ở `artifacts/runs/expand/recovery_kaggle_n2min43_2026-11-19/tlcn-reranker-bakeoff*/output/scores.jsonl`, nhưng nhãn LLM đã mất nên chưa tính lại được.
- Đợt rà của nhóm (143 câu, recall@10 sau rerank trên pool SEED200, mục 13): zerank-2 0,669; Qwen3-Reranker-4B 0,657; bge 0,523. Không có Yuanbao.
- Điểm chung duy nhất là Qwen3-Reranker-4B: cả hai bằng chứng đều xếp nó dưới lựa chọn của mình, nhưng chênh lệch nhỏ và hai thang đo khác nhau. Không suy ra được Yuanbao-4B hay zerank-2 tốt hơn.
- Hai bên thống nhất ở một điểm: bge-reranker-v2-m3 kém nhất, và reranker là nút thắt của top 10.
- Kỹ thuật: `LlmYesReranker` hiện chỉ có khuôn prompt của zerank-2 (câu hỏi ở `system`, token "Yes"). Yuanbao dùng khuôn Qwen3-Reranker (prompt "Judge whether…", token "yes"/"no"), có sẵn trong `training/mine_rerank.py` khôi phục. Muốn chạy Yuanbao-4B trong pipeline phải thêm khuôn này.

### 17.3. Đề xuất (chưa làm, cần duyệt)

1. Chọn reranker trên dev_b của r4 (400 câu, không phải tập test), so zerank-2 với Yuanbao-4B trên cùng pool. Cần: thêm khuôn Yuanbao vào `LlmYesReranker`; một job GPU encode corpus r4 bằng BGE-M3 gốc (corpus 211.895 window; kernel `tlcn-neg-candidates` đã encode được trong một phiên nhưng không lưu embedding); pool BM25 + dense cho 400 câu. Ước khoảng 40 nghìn cặp mỗi reranker ở độ sâu 100; tốc độ đo được trên T4 khoảng 3,3 cặp/giây với Yuanbao-4B (lịch sử chat), nên khoảng 3,5 giờ GPU mỗi reranker. Chưa đo cho zerank-2 trên r4.
2. Đo lại cấu hình graph (budget 1000, đuôi dense, thứ tự `score`) trên r4 sau khi Toàn xác nhận r4 có graph. Đến lúc đó, số ở mục 16 chỉ là kết quả trên v51.
3. Không ghi đè quyết định reranker của nhau trong `AGENTS.md` khi chưa có bước 1.

### 17.4. Đã làm (20/11/2026, Sáng đã duyệt)

- Nhánh khôi phục `sang/recover-toan-2026-11-19` đã push: 3 commit theo đúng 3 mốc của Toàn (`e4880d9`, `9665f62`, `ee596ba`; cây cuối khớp từng byte payload `ee596ba`) và 1 commit test viết lại (244 pass; 1 fail có sẵn trên nền `6ff1cd8`).
- `LlmYesReranker` có thêm khuôn `qwen3_yesno` cho Yuanbao-Reranker-4B và 0.6B (commit `7dfda8b`, nay trên `sang/reranker-devb-r4`); điểm Yuanbao = logit(yes) − logit(no), cùng thứ tự với xác suất mà bộ chấm của Toàn dùng. Khuôn prompt kiểm bằng test so nguyên văn với `mine_rerank.py`.
- Bước 1 của 17.3: `scripts/select_reranker_dev_b.py` (commit `2ef25af`) và bộ dựng kernel `scripts/build_select_reranker_kernel.py` (commit `87639cc`, sửa ở `1016dc6`). Kernel `n2min43/tlcn-select-reranker-devb-r4`:
  - version 1 (payload `91a96075…`) dừng sau khoảng 8 phút vì CUDA OOM khi BGE-M3 bắt đầu encode corpus r4: tiến trình dùng 14,5 GB trên GPU 0 nhưng PyTorch chỉ cấp 3,3 GB. Hàm encode và token mỗi lô (16384) giống kernel đào ứng viên của Toàn (đã chạy xong cùng corpus), nên nguyên nhân chưa xác định;
  - version 2 (commit `1016dc6`, payload `815c690b…`, đẩy 20/11 khoảng 22:00 giờ VN): tiến trình cha không khởi tạo CUDA, `PYTORCH_CUDA_ALLOC_CONF=expandable_segments:True`, token mỗi lô 8192, ghi bộ nhớ GPU trước và sau khi nạp model và encode vào `out/pool.log`. Cách làm (75 file `src` theo import bắc cầu) không đổi:
  - dev_b 400 câu, pool RRF k=60 của BM25 và BGE-M3 gốc, độ sâu 100, bỏ `mask_units`, không lọc hiệu lực theo thời gian;
  - smoke 3 câu mỗi reranker, rồi zerank-2 (cuda:0) song song Yuanbao-4B (cuda:1), sau đó bge-reranker-v2-m3;
  - chấm recall@10 và MRR@10 cấp Điều kiểu lọc, CI bootstrap ghép cặp 10.000 lần seed 7.
  - Chỉ `n2min43` đọc được gói r4 (`sangphanwpgg`, `locnguyenwpgg`, `minh0810` đều 403); quota `n2min43` còn 1,84 giờ lúc đẩy, làm mới 21/11 07:00 giờ VN.
  - version 3 (commit `c77be1d`, payload `b609d9da…`): nguyên nhân OOM của v1 và v2 là `bm25s` 0.3.11 import `jax`; ảnh Kaggle có `jax 0.11.1` kèm `jax-cuda13-plugin`, và JAX mặc định giữ trước 75% bộ nhớ GPU. Sửa bằng `JAX_PLATFORMS=cpu` và `XLA_PYTHON_CLIENT_PREALLOCATE=false` trong môi trường của job con, token mỗi lô 16384. COMPLETE sau 7,02 giờ (`receipt.json`); encode corpus mất 3.175,6 giây, GPU 0 còn trống 12,33 GB trước encode (`pool.log`).
- Tách nhánh (21/11/2026, theo yêu cầu của Sáng), cả hai đã push: `sang/graph-zerank-c1` = `fc3c001` (graph budget 1000, đuôi dense, zerank-2: phần đã làm tăng kết quả); `sang/reranker-devb-r4` = `c77be1d`, dựng trên nhánh graph (khuôn Yuanbao và job chọn reranker: `7dfda8b`, `2ef25af`, `87639cc`, `1016dc6`, `c77be1d`). `sang/nli-verifier` trả về `f782932` (trạng thái đã push).
- Bước 2 (đo lại graph trên r4) chờ Toàn xác nhận r4 có graph.

### 17.5. Kết quả chọn reranker trên dev_b r4 (kernel v3, 20/11/2026)

Nguồn: `artifacts/runs/expand/select_reranker_devb_r4_2026-11-20/output/out/score.json` (vùng ignore, `SHA256SUMS` cùng thư mục; source kernel ở `kernel/`). Dev_b 400 câu OFFICIAL_QA, cả 400 câu đều được chấm ở mọi hệ. Pool: RRF k=60 của BM25 và BGE-M3 gốc, độ sâu 100, không lọc hiệu lực theo thời gian. Chấm cấp Điều kiểu lọc (bỏ `mask_units`, nhận bản gần trùng qua `credit_units`). CI là bootstrap ghép cặp 10.000 lần, seed 7. Dev dùng để chọn, không phải test.

| Hệ | recall@10 | MRR@10 | recall@100 |
|---|---|---|---|
| RRF (trước rerank) | 0,262 | 0,144 | 0,481 |
| bge-reranker-v2-m3 | 0,328 | 0,169 | 0,481 |
| zerank-2 | 0,416 | 0,231 | 0,481 |
| Yuanbao-Reranker-4B | 0,421 | 0,261 | 0,481 |

recall@100 bằng nhau vì reranker chỉ đổi thứ tự trong pool 100. Đây là trần của mọi reranker trên pool này.

| Cặp (A − B) | recall@10: chênh lệch [CI 95%], thắng/thua | MRR@10: chênh lệch [CI 95%], thắng/thua |
|---|---|---|
| Yuanbao-4B − zerank-2 | +0,005 [−0,016; +0,026], 11/10 | +0,031 [+0,011; +0,051], 73/42 |
| bge − zerank-2 | −0,088 [−0,123; −0,054], 9/45 | −0,062 [−0,088; −0,037], 37/107 |
| bge − Yuanbao-4B | −0,093 [−0,128; −0,058], 8/46 | −0,092 [−0,120; −0,065], 32/108 |
| RRF − zerank-2 | −0,154 [−0,193; −0,115], 7/73 | −0,087 [−0,114; −0,061], 28/112 |

Quan sát:
- Ở recall@10, không phân biệt được Yuanbao-4B với zerank-2, vì CI chứa 0.
- Ở MRR@10, Yuanbao-4B hơn zerank-2 và CI không chứa 0. Đây là một lần so trên dev, 4 hệ.
- Cả hai đều hơn rõ bge-reranker-v2-m3 và RRF, cùng hướng với hai bằng chứng ở 17.2.

Kết quả này khớp với lựa chọn Yuanbao-4B của Toàn ngày 19/11 và không mâu thuẫn với zerank-2 ở mục 13 về top 10. Chưa đổi reranker của C1 trong code. Bước tiếp theo, nếu được duyệt, là chạy C1 với Yuanbao-4B trên r4, cùng lúc với việc đo graph ở bước 2.

Lỗi nhỏ của kernel: `progress.jsonl` lệch `SHA256SUMS` vì dòng `done` được ghi sau khi tính checksum. Bỏ dòng cuối thì khớp. Đã sửa thứ tự trong `scripts/build_select_reranker_kernel.py`; các file kết quả khác đều khớp checksum.

## 18. Gộp điểm zerank-2 + Qwen3-Reranker-8B (21/11/2026)

### 18.1. Gold mất ở đâu sau lượt chính thức

Đếm trên `C1-GD1000-ZR2`, gold rebuild 324 cặp, theo đúng cách gộp về Điều của scorer (`ranked`):

| Trạng thái của cặp gold | Số cặp |
|---|---|
| Nằm trong top 10 | 213 |
| Có trong pool 200 unit nhưng xếp ngoài top 10 | 61 (38 cặp ở hạng 11–20, 23 cặp ở hạng 21–50) |
| Không vào pool | 50 |

- Nếu reranker xếp hoàn hảo trên pool hiện tại, recall@10 lên được 0,870 (bằng recall@100 của pool); thực tế là 0,700. Phần còn hở phía rerank là khoảng 0,17.
- 50 cặp không vào pool đều không có trong dense top 100 hay RRF top 100. Theo phễu của bản rà v3_dense (cùng pool): trong 85 cặp gold ngoài RRF100, graph chạm tới 74 cặp nhưng chỉ nhận vào pool 35 cặp. Như vậy khoảng 39 cặp bị cắt ở bước nhận vào pool 200, còn 11 cặp graph không chạm tới.

### 18.2. Cách làm

- Gộp điểm bằng tổng z-score: với mỗi câu, điểm của từng reranker được chuẩn hóa (trừ trung bình, chia độ lệch chuẩn) trên chính pool của câu đó, rồi cộng với trọng số bằng nhau. Không có tham số nào được chỉnh.
- Điểm zerank-2 lấy từ `reranked_top` của hai lượt chính thức. Điểm Qwen3-8B lấy từ cache của kernel b (đủ pool SEED200), cộng 8.965 cặp còn thiếu của pool GD1000 do kernel rà `locnguyenwpgg/tlcn-rerank-swap-c` chấm ngày 21/11.
- Kernel c dùng lại dataset input và runner của kernel b (sha khớp manifest), không tạo dataset mới. Trước khi chấm, bge cho lại đúng điểm gốc, còn Qwen3-8B chấm lại 252 cặp smoke lệch tối đa 0,031 trên khoảng điểm 18,1 so với cache kernel b. Đủ 8.965/8.965 cặp, phần chấm mất 1,25 giờ trên 2 T4. Cache: `.scratch/kaggle_out/rerank_swap_c/out/cache/rr_qwen3-8b_gd1000.jsonl` (sha `3a921f95…`).
- Chấm bằng `score_query` với gold rebuild 324 cặp như mục 16. CI là bootstrap ghép cặp theo câu, 10.000 lần, seed 7. Script để ở scratchpad, không đưa lên repo.

### 18.3. Kết quả

**Bảng 18.1.** Sau rerank, 143 câu, gold rebuild 324 cặp, **bản nháp, chưa đóng băng**:

| Pool + reranker | recall@10 | MRR@10 | recall@100 | complete@50 |
|---|---|---|---|---|
| GD1000 + gộp z(zerank-2 + Qwen3-8B) | **0,733** | **0,659** | 0,870 | 0,720 |
| GD1000 + zerank-2 (lượt chính thức) | 0,700 | 0,609 | 0,870 | 0,720 |
| GD1000 + Qwen3-8B | 0,729 | 0,626 | 0,870 | 0,713 |
| GD1000 + gộp z(zerank-2 + Qwen3-4B) | 0,699 | 0,641 | 0,870 | 0,720 |
| SEED200 + gộp z(zerank-2 + Qwen3-8B) | 0,709 | 0,644 | 0,809 | 0,657 |
| SEED200 + zerank-2 (lượt chính thức) | 0,669 | 0,593 | 0,809 | 0,657 |
| SEED200 + bge (mốc `C1-SEED200`) | 0,523 | 0,378 | 0,809 | 0,657 |

**Bảng 18.2.** Chênh lệch ghép cặp:

| Cặp | recall@10 | MRR@10 | recall@100 | complete@50 |
|---|---|---|---|---|
| GD1000: gộp − zerank-2 | +0,033 [+0,008; +0,061], thắng 11 / thua 3 | +0,050 [+0,016; +0,085], thắng 30 / thua 16 | 0 | 0 |
| SEED200: gộp − zerank-2 | +0,039 [+0,011; +0,072], thắng 9 / thua 1 | +0,051 [+0,020; +0,085] | 0 | 0 |
| Phần của graph khi dùng gộp: GD1000 − SEED200 | +0,024 [−0,003; +0,055], thắng 8 / thua 2 | +0,015 [−0,005; +0,038] | +0,061 [+0,027; +0,099] | +0,063 [+0,014; +0,119] |
| GD1000 + gộp − `C1-SEED200` (bge) | +0,210 [+0,148; +0,275], thắng 54 / thua 7 | +0,281 [+0,217; +0,346] | +0,061 [+0,027; +0,099] | +0,063 [+0,014; +0,119] |

**Nhận xét:**
- Gộp zerank-2 với Qwen3-8B tăng recall@10 và MRR@10 so với zerank-2 một mình trên cả hai pool, CI không chứa 0. Hướng và độ lớn giống nhau ở hai pool (+0,033 và +0,039 recall@10).
- Qwen3-8B một mình trên pool GD1000 cho recall@10 0,729, nhưng CI so với zerank-2 chứa 0 (+0,029 [−0,008; +0,069]); MRR@10 của nó thấp hơn bản gộp rõ.
- Gộp với Qwen3-4B không tăng recall@10.
- recall@100 và complete@50 không đổi vì reranker chỉ xếp lại pool; hai chỉ số này do pool quyết định.
- Khi dùng reranker gộp, phần graph thêm vào ở top 10 nhỏ hơn và CI chứa 0 (+0,024). Phần graph thêm vào ở recall@100 và complete@50 giữ nguyên (CI không chứa 0). Tức là reranker mạnh hơn bù được một phần những gì graph đem vào top 10 khi chỉ dùng zerank-2.

**Giới hạn:**
- Số liệu này là mô phỏng xếp hạng trên pool đã lưu (điểm từ hai nguồn chấm khác nhau), chưa phải lượt chạy pipeline đầy đủ bằng reranker gộp.
- Cách gộp được chọn sau khi xem kết quả trên chính 143 câu (đã thử 5 cách gộp); không có tham số chỉnh nhưng vẫn là so sánh hậu kiểm.
- Gold rebuild là bản nháp (overlay sửa sau khi xem kết quả, tầng DATE là nhãn yếu); chưa chấm bằng `score_panel.py` chính thức (mục 16.1).

### 18.4. Code trong `src` (nhánh `sang/graph-zerank-c1`, đã commit `7025ee7`)

- `llm_reranker.py`:
  - `LlmYesReranker` nhận thêm loại `qwen3` (Qwen3-Reranker-8B, revision `77d193c7…`). Điểm là logit "yes" trừ logit "no", head fp32; prompt và cách ghép prefix / thân / suffix giống bản rà.
  - Thêm `device="auto"` và `max_memory` để chia model qua nhiều GPU.
  - Thêm `use_cache=False` khi chạy forward; không đổi điểm.
  - Thêm `zscore_fuse`, `EnsembleReranker` (tên `ensemble/zerank-2+qwen3-reranker-8b`) và `make_llm_reranker`.
- `c1_pipeline.py`: `reranker_model` nhận tên reranker gộp; thêm `reranker_placement` ({tên model: {device, max_memory}}). Mặc định vẫn là bge-reranker-v2-m3.
- Test: `tests/test_llm_reranker.py` thêm test template Qwen3, `zscore_fuse`, reranker gộp với model giả. Bộ test liên quan: 144 passed, 34 xfailed; Ruff sạch.
- Parity tại máy (RTX 4060) giữa loại `qwen3` trong `src` và bộ chấm của bản rà, trên Qwen3-Reranker-0.6B (cùng template, model nhỏ vì 8B không vừa GPU local): 252 cặp, lệch tối đa 0,066 trên khoảng điểm 17,2, trung bình 0,013, cùng thứ tự ở 12/14 câu. Mức lệch tương đương lần kiểm zerank-2 (mục 16).

**Chi phí nếu chạy chính thức bằng reranker gộp:**
- Theo log kernel b và c, Qwen3-8B chấm khoảng 1,2 đến 2 cặp mỗi giây trên 2 T4. Với pool 200 unit, mỗi câu tốn thêm khoảng 100 đến 160 giây, cộng với khoảng 120 giây của lượt GD1000-ZR2.
- zerank-2 (khoảng 8 GB fp16) và Qwen3-8B (khoảng 16 GB fp16) cùng nằm trên 2 T4 (2 × 15 GB) chỉ vừa sát. Phải đặt zerank-2 ở GPU 0 và chia Qwen3-8B qua 2 GPU bằng `max_memory`, nên **cần chạy thử smoke** để biết có đủ bộ nhớ hay không.
- Vì vậy một lượt 143 câu có thể vượt 10 giờ trên một kernel. Phải chia hai kernel (2 phiên GPU của một tài khoản), hoặc chạy theo kiểu replay sau rerank (chấm Qwen3-8B trên pool đã lưu như mục này).
- Đã chạy chính thức ngày 21–22/11 sau khi Sáng duyệt, xem mục 18.5.

### 18.5. Lượt chính thức `C1-GD1000-ENS` (21–22/11/2026, xong)

**Cách chạy:**
- Hai kernel trên acc1: `sangphanwpgg/tlcn-c1-gd1000-ens-0of2` và `-1of2`, đẩy 21/11 18:59, mỗi kernel một phiên 2 T4, mỗi kernel chạy một nửa panel.
- Cùng gói `phctontrn/tlcn-rebuild-20261114-pkg` (manifest `6db5bd8e…`), config `configs/retrieval/c1_full_graph_dense1000.json` (sha `23f9cb9e…`, trùng lượt GD1000-ZR2), code overlay `8dcc01a8…` tại commit `a9d0d4f`.
- Reranker là `ensemble/zerank-2+qwen3-reranker-8b`: zerank-2 ở GPU 0; Qwen3-8B chia qua 2 GPU với `max_memory` {0: 3500 MiB, 1: 13500 MiB}. Không có lỗi bộ nhớ.

**Kiểm tra:**
- Cả hai kernel chạy smoke 3 câu trước shard; smoke cho kết quả giống nhau ở hai kernel.
- Prefix 100 của `fused_candidates`: 143/143 câu khớp.
- Pool 200 unit: 143/143 câu khớp pool kỳ vọng của GD1000.
- Điểm từng thành viên so với điểm tham chiếu trên 1.200 cặp smoke: lệch tối đa 0,031. Lệch trung bình theo câu là 0,005 với zerank-2 và 0,005–0,007 với Qwen3-8B, đều trong ngưỡng (tối đa 0,2, trung bình 0,05).
- `SHA256SUMS` của từng shard kiểm OK.
- Merge theo `(panel, system, query_id)` tại máy bằng lệnh `merge` của runner: 143 câu, không trùng, 0 `RUN_FAILURE`.

**Thời gian:**
- Kernel 0of2 chạy 5,19 giờ, kernel 1of2 chạy 5,51 giờ.
- Mỗi câu mất trung bình 251 giây (từ 172 đến 422 giây), gồm cả hai reranker.

**Vị trí:**
- Kết quả: `artifacts/runs/expand/rerank_swap_official_2026-11-20/C1-GD1000-ENS/`, gồm `results.jsonl` (sha `20c5d52e…`), `completion_receipt.json`, `stages/` (receipt smoke và shard, log kernel, pip freeze) và `SHA256SUMS`.
- Điểm: `.scratch/official_run/score/gd1000_ens.json`.

**Bảng 18.3.** Sau rerank, 143 câu, gold rebuild 324 cặp, **bản nháp, chưa đóng băng**; chấm bằng `score_query` như mục 16:

| Hệ | recall@10 | MRR@10 | recall@100 | complete@50 |
|---|---|---|---|---|
| `C1-GD1000-ENS` (lượt chính thức) | **0,733** | **0,659** | 0,870 | 0,720 |
| `C1-GD1000-ZR2` | 0,700 | 0,609 | 0,870 | 0,720 |
| `C1-SEED200-ZR2` | 0,669 | 0,593 | 0,809 | 0,657 |
| `C1-SEED200` (bge) | 0,523 | 0,378 | 0,809 | 0,657 |

Tầng pre_rerank của `C1-GD1000-ENS` giống hệt `C1-GD1000-ZR2` (recall@10 0,481, recall@100 0,762), đúng như mong đợi vì chỉ thay reranker. `temporal_invalid@10` bằng 0 ở mọi hệ.

**Bảng 18.4.** Chênh lệch ghép cặp sau rerank, bootstrap theo câu, 10.000 lần, seed 7:

| Cặp | recall@10 | MRR@10 | recall@100 | complete@50 |
|---|---|---|---|---|
| ENS − GD1000-ZR2 | +0,033 [+0,008; +0,061], thắng 11 / thua 3 | +0,050 [+0,016; +0,085], thắng 30 / thua 16 | 0 | 0 |
| ENS − SEED200-ZR2 | +0,064 [+0,030; +0,103], thắng 15 / thua 1 | +0,066 [+0,029; +0,106], thắng 33 / thua 15 | +0,061 [+0,027; +0,099] | +0,063 [+0,014; +0,119] |
| ENS − `C1-SEED200` (bge) | +0,210 [+0,148; +0,275], thắng 54 / thua 7 | +0,281 [+0,217; +0,346], thắng 80 / thua 11 | +0,061 [+0,027; +0,099] | +0,063 [+0,014; +0,119] |

**Nhận xét:**
- Lượt chạy pipeline đầy đủ cho đúng số của mô phỏng ở mục 18.3, gồm cả số câu thắng/thua. Vì vậy kết quả mô phỏng không bị ảnh hưởng bởi việc lấy điểm từ hai nguồn chấm khác nhau.
- So với zerank-2 một mình trên cùng pool GD1000, reranker gộp tăng recall@10 và MRR@10, CI không chứa 0.
- So với đối chứng SEED200-ZR2, hệ GD1000 + reranker gộp tăng cả 4 chỉ số, CI không chứa 0. Phần tăng này gồm cả tác động của graph lẫn của reranker; tác động riêng của graph khi dùng reranker gộp ở top 10 vẫn là +0,024 với CI chứa 0 (mục 18.3, tính trên pool SEED200 của mô phỏng).

**Giới hạn (giữ như mục 18.3):**
- Cách gộp được chọn sau khi xem kết quả trên chính 143 câu, nên lượt chính thức chỉ xác nhận số mô phỏng, chưa phải kiểm độc lập. Cần một tập dev ngoài 143 câu để kiểm lại.
- Gold rebuild là bản nháp; chưa chấm bằng `score_panel.py` chính thức (thiếu `scoring_inputs/B0.jsonl` và gold_reference v48 tại máy, mục 16.1).
- Giấy phép của zerank-2 và Qwen3-8B: xem mục 18.7.
- Chi phí reranker gấp khoảng 2 lần so với GD1000-ZR2 (251 so với khoảng 120 giây mỗi câu).

### 18.6. Kiểm cách gộp z-score trên dev_b r4 (22/11/2026, không dùng GPU)

**Mục đích:** cách gộp z-score được chọn trên chính 143 câu. Mục này kiểm xem cách gộp có còn tăng điểm trên một tập độc lập không.

**Dữ liệu:**
- Dùng điểm đã lưu của kernel chọn reranker trên dev_b (mục 17.5): `rerank_zerank2.jsonl` và `rerank_yuanbao4b.jsonl`. Mỗi câu có 100 unit, mỗi unit có điểm.
- Trên dev_b chưa có điểm Qwen3-8B. Vì vậy mục này gộp zerank-2 với **Yuanbao-4B**, không phải đúng cặp của `C1-GD1000-ENS`. Mục này chỉ kiểm cách gộp, không kiểm được hệ ENS.
- Cách gộp giống mục 18.2: z-score theo từng câu trên pool 100 unit, cộng với trọng số bằng nhau, không có tham số nào được chỉnh.

**Cách chấm:**
- Gold là `positives` và `credit_units` của 400 câu `split=dev` trong `train/pairs.jsonl` của gói r4. Bản ở máy có FREEZE sha `b484b70f…` và `pairs.jsonl` sha `49b2743a…`, đều khớp FREEZE.
- Máy không có `corpus/metadata.jsonl` của r4. Vì vậy Điều được lấy từ `unit_id` (dạng `<văn bản>:article:<số>`) thay cho `article_key`. Cách gom này tái lập đúng `score.json` gốc của cả 4 hệ (RRF, bge, zerank-2, Yuanbao-4B), lệch 0,0 ở cả ba chỉ số.
- CI là bootstrap ghép cặp theo câu, 10.000 lần, seed 7.
- Script để ở scratchpad, không đưa lên repo. Kết quả ở `.scratch/devb_fuse/ens_zr2_yb4b.json`.

**Bảng 18.5.** Dev_b r4, 400 câu OFFICIAL_QA. Pool là RRF của BM25 và BGE-M3 gốc, độ sâu 100, không có graph, không lọc hiệu lực. Chấm cấp Điều kiểu lọc:

| Hệ | recall@10 | MRR@10 | recall@100 |
|---|---|---|---|
| zerank-2 | 0,416 | 0,231 | 0,481 |
| Yuanbao-4B | 0,421 | 0,261 | 0,481 |
| gộp z(zerank-2 + Yuanbao-4B) | **0,431** | **0,262** | 0,481 |

**Bảng 18.6.** Chênh lệch ghép cặp:

| Cặp | recall@10 | MRR@10 |
|---|---|---|
| gộp − zerank-2 | +0,015 [+0,000; +0,030], thắng 8 / thua 2 | +0,031 [+0,016; +0,047], thắng 67 / thua 25 |
| gộp − Yuanbao-4B | +0,010 [−0,005; +0,025], thắng 8 / thua 3 | +0,001 [−0,010; +0,012], thắng 37 / thua 31 |

**Nhận xét:**
- So với zerank-2 một mình, bản gộp tăng MRR@10 với CI không chứa 0. recall@10 tăng +0,015 nhưng cận dưới của CI đúng bằng 0, nên chưa kết luận được.
- So với Yuanbao-4B một mình, bản gộp không khác biệt rõ ở cả hai chỉ số. Phần tăng MRR@10 so với zerank-2 gần bằng phần tăng của riêng Yuanbao-4B (+0,031, mục 17.5).
- Hướng tăng so với zerank-2 cùng chiều với 143 câu (mục 18.5), nhưng nhỏ hơn: recall@10 +0,015 so với +0,033.
- Điều này chưa đủ để nói cách gộp tăng hơn reranker mạnh nhất trong cặp. Trên dev_b, gộp hai reranker chỉ ngang Yuanbao-4B một mình.

**Giới hạn:**
- Khác cặp thành viên: Yuanbao-4B thay cho Qwen3-8B.
- Khác pool so với panel 143 câu: không graph, không lọc thời gian, độ sâu 100 thay vì 200.
- Khác corpus: r4 thay cho v51.
- Muốn kiểm đúng hệ ENS trên dev_b phải chấm Qwen3-8B trên khoảng 40 nghìn cặp (mục 1b của đề xuất ngày 22/11: ước 6–9 giờ GPU, chỉ chạy được trên `n2min43`, cần duyệt).

### 18.7. Giấy phép của reranker (22/11/2026)

Thông tin đọc từ Hugging Face ngày 22/11/2026, gồm model card và API `api/models/...`:

| Model | Revision đang ghim | Giấy phép khai báo | Ghi chú |
|---|---|---|---|
| `zeroentropy/zerank-2-reranker` | `5eae30d5…` | `apache-2.0` | Revision ghim trùng commit `main` hiện tại, có tiêu đề "Relicense model under Apache 2.0 (#10)". Repo có file `LICENSE` là văn bản Apache 2.0 nguyên bản. README ghi "This model is licensed under the Apache License 2.0." và không có điều khoản phi thương mại hay chỉ dùng cho nghiên cứu. |
| `Qwen/Qwen3-Reranker-8B` | `77d193c7…` | `apache-2.0` | Revision ghim trùng commit `main`. Giấy phép chỉ khai báo trong metadata; repo không có file `LICENSE` và model card không có mục giấy phép. |
| `Yuanbao-Search/Yuanbao-Reranker-4B` | `da0c4ab6…` | `apache-2.0` | Kiểm ngày 22/11 sau lượt rà mục 18.8. Revision ghim trùng commit `main`. Giấy phép khai báo ở metadata API, front matter của README và badge; repo có file `LICENSE` là văn bản Apache 2.0 chuẩn và một file `NOTICE` (chưa mở). README không có điều khoản phi thương mại hay chỉ dùng cho nghiên cứu. Model gốc là `Qwen/Qwen3-4B`; chưa kiểm giấy phép của model gốc. |

Như vậy revision đang dùng của cả hai model đều khai báo Apache 2.0, cho phép dùng cho nghiên cứu và thương mại, kèm điều kiện giữ thông báo giấy phép. Chưa mở các revision cũ của zerank-2. Theo tiêu đề commit, trước commit `5eae30d` model có thể dùng giấy phép khác; điều này không ảnh hưởng vì receipt của các lượt chính thức (mục 16, 18.5) đều ghi revision `5eae30d`. Yuanbao-4B (thêm ngày 22/11) cũng khai báo Apache 2.0; model này chưa có trong pipeline của nhánh.

### 18.8. Yuanbao-4B trên pool của lượt chính thức (22/11/2026, Sáng duyệt)

**Mục đích:** trên dev_b, Yuanbao-4B một mình ngang bản gộp (mục 18.6). Mục này kiểm xem trên panel 143 câu Yuanbao-4B có thay được ENS không, vì nó chỉ cần một model 4B thay vì zerank-2 cộng Qwen3-8B.

**Cách làm:**
- Kernel rà `locnguyenwpgg/tlcn-rerank-swap-d` (acc2, 2 × T4, fp16) chấm Yuanbao-4B (`Yuanbao-Search/Yuanbao-Reranker-4B`, revision `da0c4ab6…`) trên đúng 36.392 cặp (câu, unit) của pool `C1-GD1000-ZR2` và `C1-SEED200-ZR2`.
- Khuôn prompt lấy từ source kernel dev_b; tại máy đã kiểm bản 0.6B cùng khuôn: token ids trùng hết, lệch điểm tối đa 0,016.
- Trước khi chấm, kernel kiểm parity bge-v2-m3 trên 252 cặp smoke (lệch tối đa 1,91e-05) và chạy smoke Yuanbao-4B (252 cặp, điểm từ −9,44 đến 10,37).
- Receipt `out/receipt_d.json`: status `done`, 36.392 dòng, 36.392 khóa không trùng, exit 0 cả hai shard, cache sha `3c89852a…`, probe sha `0078021d…`.
- Thời gian: kernel chạy từ 11:21 đến 14:11 (2,8 giờ). Bước chấm mất 2,70 giờ ở shard lớn (20.389 cặp) và 1,65 giờ ở shard nhỏ (16.003 cặp), tức khoảng 1,9–2,7 cặp/giây mỗi T4.
- Sau đó xếp lại pool đã lưu tại máy, không chạy lại pipeline. Chỉ thử ba biến thể đã nêu trước khi có điểm: Yuanbao-4B một mình, z(zerank-2 + Yuanbao-4B), z(Yuanbao-4B + Qwen3-8B). Cách gộp giống mục 18.2.
- Chấm bằng gold dựng lại (324 cặp, 143 câu), cấp Điều. CI là bootstrap ghép cặp theo câu, 10.000 lần, seed 7. Số liệu là bản nháp.
- Output tải về ở `.scratch/kaggle_out/rerank_swap_d/out/`, kết quả ở `.scratch/rerank_swap_d/ens_yb.json`. Script để ở scratchpad, không đưa lên repo.

**Bảng 18.7.** Post-rerank, 143 câu, gold dựng lại 324 cặp, bản nháp. Dòng ENS và ZR2 là lượt chính thức; các dòng khác là xếp lại pool đã lưu:

| Hệ | recall@10 | MRR@10 | recall@100 | complete@50 |
|---|---|---|---|---|
| GD1000-ENS (chính thức) | **0,733** | **0,659** | 0,870 | 0,720 |
| GD1000-ZR2 (chính thức) | 0,700 | 0,609 | 0,870 | 0,720 |
| GD1000-Yuanbao-4B | 0,715 | 0,632 | 0,870 | 0,713 |
| GD1000-z(zerank-2 + Yuanbao-4B) | 0,707 | 0,645 | 0,870 | 0,713 |
| GD1000-z(Yuanbao-4B + Qwen3-8B) | 0,729 | 0,648 | 0,870 | 0,713 |
| SEED200-ZR2 (chính thức) | 0,669 | 0,593 | 0,809 | 0,657 |
| SEED200-Yuanbao-4B | 0,705 | 0,629 | 0,809 | 0,657 |
| SEED200-bge (`C1-SEED200`) | 0,523 | 0,378 | 0,809 | 0,657 |

**Bảng 18.8.** Chênh lệch ghép cặp (khoảng tin cậy 95%, số câu thắng/thua):

| Cặp | recall@10 | MRR@10 | recall@100 | complete@50 |
|---|---|---|---|---|
| GD1000: Yuanbao-4B − ZR2 | +0,014 [−0,031; +0,060], 16/14 | +0,023 [−0,015; +0,061], 31/22 | 0 | −0,007 [−0,021; 0,000], 0/1 |
| GD1000: Yuanbao-4B − ENS | −0,019 [−0,058; +0,019], 7/13 | −0,027 [−0,065; +0,011], 20/27 | 0 | −0,007 [−0,021; 0,000], 0/1 |
| GD1000: z(ZR2 + YB4B) − ZR2 | +0,006 [−0,012; +0,028], 4/5 | **+0,036 [+0,006; +0,066]**, 26/11 | 0 | −0,007 [−0,021; 0,000], 0/1 |
| GD1000: z(ZR2 + YB4B) − YB4B | −0,008 [−0,049; +0,033], 9/12 | +0,012 [−0,011; +0,036], 18/12 | 0 | 0 |
| GD1000: z(YB4B + Q8B) − ENS | −0,005 [−0,031; +0,024], 6/9 | −0,010 [−0,036; +0,013], 17/20 | 0 | −0,007 [−0,021; 0,000], 0/1 |
| GD1000: z(YB4B + Q8B) − YB4B | +0,014 [−0,010; +0,042], 6/2 | +0,016 [−0,015; +0,047], 23/17 | 0 | 0 |
| Yuanbao-4B: GD1000 − SEED200 (hiệu ứng graph) | +0,010 [−0,017; +0,038], 7/5 | +0,003 [−0,008; +0,015], 7/6 | **+0,061 [+0,027; +0,099]**, 20/4 | **+0,056 [+0,007; +0,105]**, 11/3 |
| SEED200: Yuanbao-4B − ZR2 | +0,035 [−0,003; +0,077], 13/7 | +0,036 [−0,002; +0,074], 33/19 | 0 | 0 |

**Nhận xét:**
- Trên pool GD1000, Yuanbao-4B một mình (0,715 / 0,632) nằm giữa zerank-2 (0,700 / 0,609) và ENS (0,733 / 0,659). Cả hai chênh lệch đều có CI chứa 0, nên chưa phân biệt được Yuanbao-4B với zerank-2 hay với ENS.
- ENS vẫn có điểm cao nhất ở recall@10 và MRR@10. Không biến thể nào có Yuanbao-4B vượt ENS; z(Yuanbao-4B + Qwen3-8B) gần ENS nhất (−0,005 / −0,010, CI chứa 0).
- Gộp zerank-2 với Yuanbao-4B tăng MRR@10 so với zerank-2 (+0,036, CI không chứa 0), cùng chiều với dev_b (mục 18.6). recall@10 gần như không đổi (+0,006).
- Trên pool SEED200, Yuanbao-4B hơn zerank-2 khoảng +0,035 ở cả recall@10 và MRR@10, nhưng cận dưới CI hơi dưới 0 (−0,003 và −0,002).
- Hiệu ứng của graph giữ nguyên khi đổi reranker: với Yuanbao-4B, GD1000 hơn SEED200 ở recall@100 (+0,061) và complete@50 (+0,056), CI không chứa 0; recall@10 tăng nhẹ (+0,010) với CI chứa 0. Với zerank-2 (mục 16.2), recall@10 tăng +0,031 với CI không chứa 0.
- Mọi hệ có Yuanbao-4B trên pool GD1000 mất complete@50 ở đúng 1 câu so với ZR2 và ENS.
- Kết luận tạm: số liệu không đủ để thay ENS bằng Yuanbao-4B mà không mất điểm, cũng không đủ để nói Yuanbao-4B kém ENS. Nếu cần giảm chi phí rerank, Yuanbao-4B là lựa chọn đáng cân nhắc vì chỉ cần một model 4B; nếu ưu tiên điểm thì ENS vẫn là hệ có số cao nhất.

**Giới hạn:**
- Các dòng có Yuanbao-4B là xếp lại pool đã lưu, không phải lượt chạy chính thức. Với ENS, cách xếp lại này đã tái lập đúng lượt chính thức (mục 18.5). Yuanbao-4B chưa có trong code `src` của nhánh này.
- Yuanbao-4B được đưa vào thử sau khi đã xem kết quả dev_b; ba biến thể được cố định trước khi có điểm trên 143 câu, nhưng vẫn chấm trên cùng panel đã dùng để chọn ENS.
- Giấy phép của Yuanbao-4B là Apache 2.0 (mục 18.7); chưa mở file `NOTICE` và chưa kiểm giấy phép của model gốc `Qwen/Qwen3-4B`.
- Chưa đo thời gian của cả pipeline khi dùng Yuanbao-4B; tốc độ ở trên chỉ là tốc độ chấm cặp trong kernel rà (fp16, cửa sổ 1024 token), không so trực tiếp được với 251 giây mỗi câu của lượt ENS.
