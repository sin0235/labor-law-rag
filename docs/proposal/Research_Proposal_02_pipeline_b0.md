[Mục lục proposal](Research_Proposal.md)

# 2. PHƯƠNG PHÁP ĐỀ XUẤT

Đề tài xây dựng hai hệ thống, **B0 — Flat hybrid RAG** và **C1 — Structure–graph–temporal RAG**, rồi khảo sát khe dense của C1 qua các mốc **C1-BM25**, **C1-mmBERT**, **C1** (BGE-M3 chưa fine-tune, tham chiếu), **C1-AITeamVN** (embedding tiếng Việt có sẵn, đối chứng) và **P1** (BGE-M3 được contrastive fine-tune). B0–C1 trả lời câu hỏi Q1; các mốc khe dense trả lời câu hỏi Q2. Hai câu hỏi được trình bày ngay dưới đây.

Mọi hệ thống và mốc sử dụng cùng snapshot nguồn, tập câu hỏi đánh giá, cấu hình fusion, ngân sách ứng viên trước reranker **`B_pre=100`** dùng chung, ngân sách context, reranker `BAAI/bge-reranker-v2-m3` và generator `Qwen/Qwen3-32B-AWQ`. `B_pre` đếm các source entity phân biệt sau khi gộp cửa sổ và bổ sung graph; B0 đếm Điều-version, C1 và các mốc Q2 đếm các đơn vị bằng chứng của mình. Số cửa sổ dùng để chấm điểm một source entity có thể lớn hơn một. Ngân sách context là số token tối đa dành cho bằng chứng đưa vào generator, được dùng chung giữa mọi hệ thống.

Các khác biệt nằm ở cách biểu diễn và truy xuất căn cứ; các mốc Q2 chỉ thay khe dense của C1. Cấu hình được khóa trước khi đánh giá test; chỉ tuning bằng dev độc lập. Trong TLCN, so sánh chính chấm ở tầng truy xuất và bằng chứng. Generator vẫn chạy với cùng cấu hình để kiểm trace đầu-cuối, nhưng đầu ra sinh chưa được chấm; phần đó thuộc KLTN.

Thực nghiệm trả lời hai câu hỏi tách biệt, không trộn trong cùng một phép so:

- **Q1 — giá trị của khung:** B0 so với C1, cùng BGE-M3 chưa fine-tune. Phép so đo cả gói cấu trúc–graph–temporal–evidence selection, như mô tả ở trên.
- **Q2 — đóng góp của dense retriever và dữ liệu huấn luyện trong cùng khung C1:** mọi thành phần của C1 giữ cố định, chỉ thay **khe dense** theo ba thế hệ phương pháp, cùng hai hàng tham chiếu (mục 2.4.1). Mốc truyền thống **C1-BM25** để khe dense rỗng, chỉ còn exact-reference và BM25. Mốc học sâu **C1-mmBERT** là bi-encoder mmBERT-base fine-tune theo công thức SBERT/DPR từ backbone chỉ tiền huấn luyện MLM. Mốc đề xuất là **P1**. Hàng tham chiếu **C1** dùng BGE-M3 chưa fine-tune. Đối chứng **C1-AITeamVN** dùng nguyên checkpoint `AITeamVN/Vietnamese_Embedding`, đã được tác giả thích nghi tiếng Việt, không huấn luyện thêm trong đề tài. C1-mmBERT và P1 bắt buộc được fine-tune trên dữ liệu sinh từ corpus của đề tài; không dùng encoder chưa huấn luyện thay cho hai mốc này.

Temporal gate và các bước sau fusion đóng vai trò như bộ giải mã dùng chung: chúng bảo đảm đầu ra chỉ gồm căn cứ đủ điều kiện, bất kể khe dense chứa mô hình nào. Vì vậy chênh lệch giữa các mốc của Q2 quy được về khe dense và dữ liệu huấn luyện. Thực nghiệm chính chạy `NORMATIVE_QA` trên bộ câu hỏi sinh từ corpus của đề tài, dùng **`CURRENT_VERIFIED` làm panel chính** cho cả Q1 và Q2. Một câu thuộc panel này khi gold được phân loại `CURRENT` và mỗi Điều gold có ít nhất một version mà hàm `temporal_validity` trả `TRUE` tại mốc tra cứu. Điều kiện này xác nhận phạm vi temporal mà scorer kiểm tra; nó không chứng nhận gold đã được review pháp lý đầy đủ hoặc hệ thống đã trả đúng version.[^current-verified]

Trong bản đóng băng `eval_freeze_2026-11-02_v2`, `PRIMARY_OFFICIAL_QA` có 178 câu: 30 `CURRENT_VERIFIED`, 20 `CURRENT_UNVERIFIED`, 117 `STALE` và 11 `MIXED`. Bảng chính chỉ dùng cùng danh sách 30 query ID đã khóa cho mọi mô hình và cả hai tầng trước/sau rerank. Loại 20 câu `CURRENT_UNVERIFIED` khỏi bảng chính; các câu này cùng `STALE` và `MIXED` được giữ trong output gốc để đối soát hoặc phân tích phụ. Việc chọn câu dựa trên nhãn panel đóng băng, không dựa trên điểm hay lỗi của từng mô hình; `RUN_FAILURE` trong 30 câu vẫn thuộc mẫu số. Phạm vi báo cáo này được Trần Phúc Toàn chốt ngày 08/11/2026 sau khi đã xem kết quả, nên không được mô tả là một test mới chưa quan sát.[^current-verified]

Kiểm nhãn ngày 09/11/2026 (`eval_freeze_2026-11-09_v3`, kiểm tự động theo interval corpus, không phải review thủ công) làm rõ ý nghĩa của các panel phụ. Gold của `PRIMARY_OFFICIAL_QA` là Điều mà đáp án nguồn trích dẫn lúc đăng (`AUTO_SOURCE_DERIVED`); ngày đăng không phải `legal_as_of` của vụ việc. Trong 117 câu `STALE`, 107 câu có mọi Điều gold còn hiệu lực tại ngày đăng và không Điều nào còn hiệu lực tại mốc snapshot 2026-09-04; ở 7 trong 11 câu `MIXED`, mọi Điều gold còn hiệu lực tại ngày đăng; 14 câu (10 `STALE`, 4 `MIXED`) có Điều gold chưa hợp lệ ngay tại ngày đăng hoặc không qua cổng `temporal_validity` của C1, và cần xem lại riêng. Điều kiện "còn hiệu lực" của panel replay dùng cùng cổng `temporal_validity` với panel `CURRENT_VERIFIED`, không chỉ interval thô (interval thô coi `valid_to` rỗng là còn hiệu lực). Vì mọi lượt chạy dùng `legal_as_of = 2026-09-04` kể cả câu nêu ngày trong câu hỏi, `STALE` là hệ quả của mốc tra cứu chứ không phản ánh chất lượng truy xuất: các hệ C1 loại Điều đã hết hiệu lực theo thiết kế nên recall theo gold cũ bằng 0, còn B0 không có temporal filter được điểm khi trả Điều cũ (`wrong_version_at_10` của B0 trên `STALE` là 0,54 trước rerank và 0,59 sau rerank, tính từ `scored_queries.jsonl` chính thức của lượt eval v3 bước 812). Hai panel `CURRENT` và `STALE` được chia theo đúng điều kiện mà temporal gate dùng, nên recall trên `STALE` và trên tổng 158 câu không được dùng để so B0 với C1. Panel `CURRENT_VERIFIED` không đo giá trị của temporal gate. Kiểm tra giá trị temporal cần panel replay tại ngày đăng, chạy với `legal_as_of` riêng cho từng câu và ghi rõ đó là proxy, chưa chạy tại thời điểm viết đoạn này.[^label-audit]

Chuẩn chấm cho các bảng đa panel (bản nháp, chưa đóng băng, chưa được Trần Phúc Toàn duyệt): mốc chấm của mỗi câu là `query_plan.legal_as_of` mà lượt C1-họ thực sự dùng, và B0 được chấm cùng mốc của C1 cùng câu để ghép cặp; Điều hợp lệ là Điều có version mà `temporal_validity` trả TRUE tại mốc đó; Điều không hợp lệ được tách `ENDED`, `NOT_YET` và `UNVERIFIED`. `temporal_invalid10` (ENDED cộng NOT_YET tại mốc chấm) không cùng định nghĩa với `wrong_version_at_10` đóng băng (chỉ ENDED tại snapshot), nên hai số không được so với nhau. Khoảng tin cậy bootstrap báo ở ba mức (theo câu, theo `split_family_id`, theo Điều gold nhỏ nhất của câu) vì `split_family_id` quá thô: 115 trong 116 câu panel replay và 166 trong 178 câu của bộ cùng một family. Panel chính 30 câu có hạn chế không sửa được bằng cách chấm: 20 câu thuộc `DEVELOPMENT_EXPOSED`, gold chỉ gồm 2 văn bản và 22 Điều, gần như không có văn bản 2025, và panel được chọn bằng cổng của C1 nên thiên về C1 khi so với B0. Checkpoint P1 của bảng thống nhất là v3 bước 812, chọn theo dev trước khi chạy eval, khác bước 580 của bảng đã báo cáo; các checkpoint v3 khác và v4 không đưa vào bảng (quyết định ngày 09/11/2026). Bảng thống nhất (quyết định ngày 09/11/2026, bản nháp) gộp 29 câu `CURRENT_VERIFIED` qua cổng `temporal_validity` tại ngày đăng với 114 câu `REPLAY_AT_PUBLICATION` thành 143 câu; mọi hệ thống họ C1 chạy với `legal_as_of` bằng ngày đăng, B0 dùng lượt đóng băng vì không lọc thời gian. Một câu của panel chính (ngày đăng 2026-09-11, sau snapshot) bị loại vì cổng không xác nhận được hiệu lực, nên mẫu số của bảng này là 29 chứ không phải 30 câu của panel đã chốt ngày 08/11. Bảng thống nhất 143 câu là bảng chính của Q1 và Q2 (quyết định ngày 09/11/2026, thay quyết định ngày 08/11/2026 về 30 câu; mẫu số 29 cộng 114, báo rõ khác với 30). Bảng panel chính ở mốc snapshot được giữ làm tham chiếu và không so số trực tiếp với bảng thống nhất. Số liệu và giới hạn xem mục 2.4.6. Điểm dense riêng (dense only) không phụ thuộc ngày nên lấy từ `dense_top` của lượt replay.[^label-audit]

Chỉ số chính gồm `correct_version_at_1`, `mrr_at_10`, `article_recall_at_10`, `complete_evidence_recall_at_50` và `wrong_version_at_10`. Hiệu lực hiện được xét ở cấp văn bản; sửa đổi cấp Điều chưa được phản ánh. Cấu hình C1 của bảng chính là C1 v49. Với panel 30 câu, báo cỡ mẫu và khoảng tin cậy; giữ giới hạn gold cấp Điều và không suy thành chứng nhận đầy đủ về phiên bản pháp luật.[^current-verified]

[^label-audit]: Bằng chứng nội bộ, tách khỏi danh mục tài liệu công bố: `scripts/audit_eval_labels.py` ghi `data/processed/expand/evaluation/eval_freeze_2026-11-09_v3/label_audit.jsonl` và `manifest.json` (checksum đầu vào, bảng `panel_v2` theo `frame_v3`). Số liệu lấy từ interval `temporal.legal_interval` của metadata C1 v49 và `publication_text` trong `official_qa_source_2026-11-01_v1/records.jsonl`; `publication_is_legal_as_of` giữ `false`. Chỉ số `wrong_version_at_10` của B0 lấy từ `artifacts/runs/expand/eval_luna_2026-11-07/v3/best812_full/scored/scored_queries.jsonl` (lượt chấm chính thức, 158/158 trace đã kiểm checksum).

[^current-verified]: Bằng chứng nội bộ, tách khỏi danh mục tài liệu công bố: [sổ đối chiếu panel và số liệu](../../artifacts/reports/expand/current_verified_2026-11-08/README.md), [manifest khóa query ID và checksum](../../artifacts/reports/expand/current_verified_2026-11-08/selection_manifest.json). Membership lấy từ `tmp/release_work/release10/eval/panels.jsonl`; định nghĩa kiểm tra tại `artifacts/runs/expand/eval_freeze_c1_v49_2026-11-02/code/score_version_panels.py`, hàm `verified_articles` và `score`. Output đóng băng 178 câu được giữ nguyên.

ALQAC 2022 chạy theo hợp đồng `SNAPSHOT_QA` (mục 1.2.5, 2.1.6, 2.3.4) và chỉ là benchmark ngoài để kiểm tra hợp lý. Trên 62 câu đã chạy, mọi biến thể B0/C1 đều đạt recall@10 bằng 1.0, nên bộ này không phân biệt được các hệ thống.

| Thành phần online | B0 | C1 | Các mốc Q2 (C1-BM25, C1-mmBERT, C1-AITeamVN, P1) |
|---|---|---|---|
| Input người dùng, fusion, `B_pre`, reranker, generator và context budget | Dùng chung | Dùng chung | Dùng chung |
| Structural context, graph và selector theo issue | Không dùng | Có | Giữ C1 |
| Temporal eligibility | Không dùng | Có trong `NORMATIVE_QA`; không xét applicability trong `SNAPSHOT_QA` | Giữ đúng tác vụ của C1 |
| Citation renderer và kiểm ID/span của nội dung thực đã đưa vào prompt | Có | Có | Giữ C1 |
| Verifier nội dung và một lần repair bằng cùng evidence | Không dùng trong đối chứng chính | Có | Giữ C1 |
| Dense retriever | BGE-M3 chưa fine-tune | BGE-M3 chưa fine-tune | Rỗng (C1-BM25); mmBERT-base đã fine-tune (C1-mmBERT); checkpoint AITeamVN công bố (C1-AITeamVN); BGE-M3 đã fine-tune (P1) |

Kiểm citation của B0 chỉ kiểm nguồn và nội dung hiện diện, không dùng applicability hoặc graph để sửa câu trả lời. Do khác cả cách chọn bằng chứng và verifier/repair, đối chiếu B0–C1 đo cả gói phương pháp. Đối chứng trước/sau verifier-repair trên cùng output ban đầu tách phần tác động này; đối chứng đó thuộc phần đánh giá tầng sinh ở KLTN.

Các nhãn `RULE`, `APPLICATION`, `CONCLUSION`, `LIMITATION` mô tả claim để audit; bản thân nhãn không chứng minh nội dung đúng. B0 không từ chối toàn bộ đầu ra chỉ vì claim bị phân loại thành `APPLICATION` nhưng thiếu fact hoặc chuỗi `RULE` tiền đề; B0 vẫn kiểm schema, ID tham chiếu, citation nguồn và dependency không có chu trình. C1/P1 kiểm binding fact, tiền đề, issue và nội dung theo hợp đồng riêng. Các phương pháp đều phải giữ đúng điều kiện đồng thời/thay thế và ngoại lệ của nguồn; có thể trình bày nhiều trường hợp trong cùng claim khi phù hợp, không bắt buộc tách mọi nhánh chỉ vì có từ “hoặc”.

Thông tin người dùng được giữ như nhau giữa mọi hệ thống: câu hỏi, thời điểm hoặc khoảng khảo sát và các tình tiết đã cung cấp. Khi chuyển thành input văn bản cho mô hình, các trường này dùng cùng quy ước biểu diễn; thiếu dữ kiện được giữ là chưa biết. B0 không được cấp metadata eligibility/graph do hệ thống xác lập, nhưng vẫn nhận mốc thời gian và tình tiết người dùng nêu. C1 và các mốc Q2 dùng cùng query compiler, cách biểu diễn query/unit và chính sách truy xuất.

Ngân sách 100 entity không đồng nghĩa cùng số token hoặc cùng chi phí tính toán do B0 và C1 khác độ hạt. Thực nghiệm cần báo số cửa sổ được chấm, token bằng chứng và latency bên cạnh kết quả chất lượng. BGE-M3 là encoder khởi tạo có cơ sở từ nghiên cứu đa ngôn ngữ [8]; lựa chọn này và các cấu hình fusion/window/hop chưa được xem là tối ưu trên corpus lao động.

`B_pre=100` giới hạn tổng entity sau fusion và graph, không phải 100 entity cho mỗi nhánh graph. DRiLL của Hieu và Do [15] dùng BM25 + BGE-M3 lấy 100 Điều trước reranker, nhưng chưa chứng minh cutoff tối ưu trên corpus lao động. Đề tài giữ mốc 100 thống nhất với hợp đồng runtime; các khảo sát budget khác chỉ là ablation riêng, không thay cấu hình giữa các hệ thống trong so sánh chính.

## 2.1. Quy trình chuẩn bị dữ liệu và runtime dùng chung

Pipeline offline chuyển văn bản nguồn thành dữ liệu có thể truy xuất: **nguồn → cấu trúc và provenance → phạm vi domain/dependency → phiên bản và quan hệ đã xác minh → corpus B0/C1 → index → gói runtime**. Mục này thiết kế quy trình xây dựng từ input của lần nghiên cứu mới, kết thúc ở các artifact sẵn sàng được nạp. Các mục 2.1.1–2.1.5 mô tả pipeline normative; nhánh đọc corpus dataset cho benchmark ngoài nằm ở mục 2.1.6. Các mục 2.2–2.4 trình bày phương pháp sử dụng chúng để xử lý câu hỏi.

### 2.1.1. Input của pipeline offline

| Input | Nội dung và vai trò |
|---|---|
| Cấu hình phạm vi | Ba nhóm domain đã xác định ở mục 1.2; `snapshot_cutoff` và phạm vi thời gian cần bao phủ |
| Danh mục nguồn | Nguồn chính thức, thông tin nhận diện văn bản lõi, văn bản tiền nhiệm và nguồn sửa đổi/hướng dẫn cần kiểm tra |
| Văn bản nguồn | HTML/PDF hoặc bản nguồn đã lưu của lần xây dựng mới, kèm URL, thời điểm tải và checksum; thiếu nguồn thì thu thập bổ sung |
| Metadata và quan hệ ứng viên | Gợi ý văn bản cần lấy, tham chiếu và target cần resolve; chưa thay thế nội dung nguồn hoặc xác nhận hiệu lực |
| Cấu hình xử lý | Quy tắc parse, domain, version/relation; cấu hình window, tokenizer, embedding model và index, kèm revision để tái lập |

Input được kiểm kê trước khi xử lý. Bản nguồn đã lưu được dùng khi provenance và checksum hợp lệ; một phiên bản nguồn khác tạo artifact mới. Corpus, index, graph và kết quả đã archive không được dùng làm output kế thừa cho lần xây dựng này. Dataset câu hỏi, triplet và NLI phục vụ huấn luyện tại mục 2.4 và đánh giá theo panel ở đầu chương này; chúng không xác lập nội dung hoặc hiệu lực của corpus pháp luật.

### 2.1.2. Pipeline xử lý văn bản pháp luật

```mermaid
flowchart TD
    I["Input: phạm vi, cutoff, danh mục và văn bản nguồn"]
    A["1. Kiểm nguồn và lưu raw cùng provenance"]
    P["2. Parse cấu trúc, định danh và ánh xạ source span"]
    D["3. Phân luồng domain và dependency, gồm phần cần dựng toàn Điều B0"]
    L["Ledger loại trừ hoặc chưa giải quyết; giữ raw"]
    V["4. Xác minh Action, target và dependency cần thiết"]
    T["5. Tạo provision versions, khoảng thời gian và quy tắc áp dụng"]
    S["6. Đối soát corpus, typed graph, quy tắc và blocker theo consumer"]
    B0["Corpus B0: toàn Điều-version, structure-blind windows"]
    C1["Corpus C1: logical units, structural context và graph"]
    X0["Index exact-reference, BM25 và dense B0"]
    X1["Index exact-reference, BM25 và dense C1"]
    R["7. Đóng gói và kiểm khả năng nạp runtime B0/C1"]
    O["8. Công bố snapshot cùng manifest và phạm vi sử dụng"]

    I --> A --> P --> D
    D -->|"Lõi, dependency pháp lý/nội dung B0 hoặc chưa rõ"| V
    D -->|"Ngoài phạm vi có căn cứ"| L
    V -->|"Thiếu nguồn; chỉ bổ sung phần cần thiết"| A
    V -->|"Có căn cứ để dựng; lưu phần còn thiếu"| T
    V -->|"Chưa resolve hoặc hết ngân sách"| L
    T -->|"Xuất hiện nội dung mới cần phân loại"| D
    T --> S
    S -->|"Dependency cần bổ sung; còn ngân sách"| V
    S -->|"Blocker chưa giải quyết; ghi consumer"| L
    S -->|"Xuất phần đạt điều kiện, ghi giới hạn"| B0
    S -->|"Xuất phần đạt điều kiện, ghi giới hạn"| C1
    B0 --> X0 --> R
    C1 --> X1 --> R
    L -.-> R
    R --> O
```

**Bước 1 — Kiểm nguồn và lưu raw.** Đối chiếu danh mục với artifact đầu vào, kiểm checksum và thu thập đúng phần còn thiếu. Mỗi artifact ghi URL, thời điểm tải, locator, định dạng và checksum. Raw được giữ nguyên; chuẩn hóa hay tái dựng nội dung ở bước sau phải trỏ về bản nguồn này. Đầu ra là tập nguồn có provenance cùng danh sách thiếu hoặc xung đột nguồn.

Coverage nguồn ghi danh mục đã kiểm, phạm vi văn bản/quy phạm, khoảng thời gian đã đối soát và nguồn hoặc target còn thiếu. `snapshot_cutoff` là giới hạn nghiên cứu, không tự chứng minh danh mục nguồn đầy đủ. Ngày tải không thay ngày pháp lý; nguồn chứa thay đổi sau cutoff phải tách các thay đổi đó khỏi trạng thái được tái dựng trong snapshot. Kết luận về biên hiệu lực và dependency chỉ có giá trị trong coverage đã kiểm.

**Bước 2 — Parse cấu trúc và định danh.** Trích xuất nội dung, nhận diện Phần–Chương–Mục–Điều–Khoản–Điểm, quan hệ cha–con và các đoạn không đánh số. Giữ ánh xạ từ text chuẩn hóa về locator/source span trong HTML/PDF, bao gồm phần dẫn nhập quy định điều kiện chung (`chapeau`). Resolve định danh văn bản và `provision_identity`; cùng tiêu đề hoặc số Điều chưa đủ để merge identity. Đầu ra là cấu trúc có ID và span nguồn, chưa được coi là một tập phiên bản đã xác minh hiệu lực.

**Bước 3 — Phân luồng domain trước xử lý sâu.** Dùng nội dung ở bước 2 cùng metadata để phân loại từng quy phạm; một Khoản thuộc domain không làm mọi Khoản trong Điều cùng thuộc domain. Đồng thời quét nhẹ tham chiếu, lệnh sửa đổi/bổ sung/bãi bỏ, định nghĩa và chuyển tiếp để nhận diện dependency ứng viên. Chưa xác minh toàn bộ Action hoặc dựng toàn bộ lịch sử ở bước này.

Hàng đợi được chia thành bốn nhóm: lõi domain; dependency cần xác minh; chưa rõ/xung đột; ngoài phạm vi có căn cứ. Ba nhóm đầu được giữ cho xử lý phù hợp, nhóm cuối dừng xử lý sâu và ghi lý do loại. Nguồn ngoài domain nhưng có thể tác động vào quy phạm lõi vẫn được giữ ở vai trò dependency. Không có từ khóa hoặc chưa resolve được target không đủ để loại. Mỗi quyết định có ID, span và căn cứ; thay đổi quyết định lưu lịch sử, raw không bị xóa. Đầu ra là hàng đợi đã thu hẹp phạm vi trước các bước tốn công xác minh và tái dựng.

Dependency được ghi theo consumer: căn cứ pháp lý cho C1 và phần nội dung cần dựng toàn Điều-version cho B0. Vai trò giữ nội dung B0 được ghi riêng với nhãn domain/boundary; một record có thể phục vụ cả hai consumer. Khi một Khoản thuộc domain, các Khoản còn lại và Action tác động vào chúng được giữ đủ để dựng Điều tương ứng, dù chỉ phục vụ B0. Quét tác động xét cả lệnh từ nguồn khác trỏ vào quy phạm được giữ, không chỉ tham chiếu đi ra từ quy phạm lõi. Chỉ dừng xử lý sâu khi đã có căn cứ loại và không còn consumer cần phần đó; ngân sách vòng bổ sung được cấu hình, ghi vào receipt và khóa trước lượt chạy.

**Bước 4 — Xác minh Action và dependency.** Trên hàng đợi được giữ, đối chiếu source span để xác định lệnh thay đổi, target, endpoint và loại quan hệ liên văn bản. Chỉ Action/relation `VERIFIED` có căn cứ nguồn được dùng để tái dựng hoặc làm đường bằng chứng. Relation candidate chưa được nâng thành căn cứ chỉ vì tồn tại trong metadata hoặc graph.

Dependency pháp lý đã xác minh tạo domain boundary: phần nguồn ngoài lõi cần để giải thích, áp dụng hoặc theo dõi thay đổi của quy phạm được chọn. Phần chỉ cần để dựng toàn Điều B0 không tự thuộc boundary của C1. Thiếu target/span thì bổ sung đúng nguồn, quay lại bước 1–3 cho phần mới rồi xác minh tiếp. Vòng bổ sung theo dõi ID và checksum đã xử lý, target đang chờ, lý do mở nguồn và ngân sách công việc để tránh lặp. Hết ngân sách hoặc còn xung đột tạo record chưa giải quyết, không tự xác nhận ngoài domain hay quan hệ đúng. Domain boundary được hình thành từ bước này và cập nhật khi có chứng cứ mới; việc kiểm domain đã diễn ra ở bước 3.

`VERIFIED` được xác lập riêng cho từng thuộc tính; locator hoặc checksum hợp lệ chỉ chứng minh liên kết nguồn, không tự xác minh diễn giải pháp lý:

| Đối tượng | Điều kiện xác minh |
|---|---|
| Identity và nội dung version | Đối chiếu định danh, toàn bộ span nội dung và phép chuẩn hóa với nguồn; bản tái dựng có đủ lineage của các thao tác |
| Action | Nguồn chứng minh loại thao tác, target, phần bị tác động và điều kiện; ngày tác động được xác minh riêng |
| Interval | Mỗi biên có căn cứ và phạm vi đã đối soát; thiếu căn cứ kết thúc không tự xác lập open-ended |
| Đoạn thời gian đã kiểm chứng | Có chứng cứ version có hiệu lực trong đoạn hữu hạn và đối soát tác động liên quan; lưu riêng với biên hiệu lực pháp lý và danh mục coverage nguồn |
| Relation | Loại, chiều, endpoint và nội dung quan hệ được nguồn chứng minh; applicability của quan hệ được kiểm riêng khi cần |
| Quy tắc áp dụng/chuyển tiếp | Nội dung, điều kiện và kết quả nhánh biểu diễn đúng nguồn, gắn đúng version/issue, dữ kiện cần kiểm và phạm vi thời gian |

Xác minh một quy tắc khác với xác nhận đã xét đủ các nhánh có thể ảnh hưởng quyết định. Quy tắc A đã đúng nguồn vẫn giữ `VERIFIED` khi quy tắc B chưa resolve. Runtime chỉ kết luận applicability khi đã kiểm các nhánh liên quan tới issue, thời gian và tình tiết hiện tại trong coverage công bố. B chưa rõ vẫn chặn nếu có thể thay đổi kết quả; chỉ bỏ qua khi có căn cứ xác nhận B không liên quan hoặc điều kiện kích hoạt B không thỏa. Không suy sự không liên quan từ việc tìm kiếm chưa thấy B.

Kiểm tự động đối chiếu nguồn và áp dụng quy tắc xác định; nhiều cách diễn giải, sai khác giữa nguồn hoặc target mơ hồ giữ `UNKNOWN`/`CONFLICT` cùng lý do và consumer bị ảnh hưởng. Phương án hiện tại không có bước review/gán nhãn thủ công bắt buộc: phần chưa xác minh không được dùng cho kết luận normative, phần độc lập đạt điều kiện vẫn được xuất. Receipt ghi đúng phép kiểm tự động, căn cứ và revision; trách nhiệm nghiên cứu thuộc Trần Phúc Toàn.

**Bước 5 — Tạo phiên bản và thông tin thời gian.** Từ nội dung gốc và Action đã xác minh, tạo `provision_version` cho mỗi trạng thái nội dung, giữ riêng với `provision_identity`. Phiên bản tái dựng ghi các span và Action tạo ra nó; không ghép các đơn vị cha–con thuộc những giai đoạn không tương thích. Nội dung được bổ sung hoặc thay đổi phải quay lại phân luồng nếu chưa xác định được domain/dependency.

Mỗi thao tác sửa, thêm hoặc bỏ nội dung có target và span xác định; tái dựng ghi ánh xạ từng phần kết quả về span gốc hoặc Action tạo ra phần đó. Đổi số, chuyển vị trí, tách hoặc hợp quy phạm cần ánh xạ identity có căn cứ, không suy từ locator mới. Khi nhiều Action cùng ngày mà nguồn chưa xác định được thứ tự hoặc phạm vi kết hợp, giữ xung đột thay vì chọn theo thứ tự file. Điều-version của B0 được xác định từ tập phiên bản con cùng tồn tại và phần dẫn nhập tương ứng; chưa dựng được toàn Điều thì ghi blocker cho B0, không chặn unit C1 độc lập đã đủ căn cứ.

Lưu khoảng thời gian cùng trạng thái và nguồn chứng minh từng biên; thiếu ngày kết thúc không tạo khoảng open-ended đã xác minh. Nếu chỉ chứng minh được hiệu lực trong đoạn hữu hạn, lưu đoạn đó cùng version, source span, căn cứ đối soát và điều kiện giới hạn, tách khỏi ngày kết thúc pháp lý chưa biết; gate sử dụng đoạn này được quy định tại mục 2.3.3. Quy tắc áp dụng/chuyển tiếp ghi điều kiện, dữ kiện cần kiểm và source span, giữ `UNKNOWN`/`CONFLICT` ở thuộc tính chưa xác minh. Offline chuẩn bị nội dung, thông tin thời gian và quy tắc để runtime tính $Eligible(v,t,c)$ ở mục 1.2.3.b; không chọn trước một phiên bản cho mọi câu hỏi hay suy applicability khi chưa có $t,c$. Câu hỏi lịch sử cần giữ các phiên bản và Action liên quan tới khoảng khảo sát.

Quy tắc được xuất thành dữ liệu có thể đánh giá: `rule_id`, version/identity đích, loại vấn đề và vai trò, source span, trạng thái xác minh, coverage, các `required_case_facts`, biểu thức điều kiện và kết quả nhánh áp dụng. Biểu thức dùng dữ kiện có kiểu cùng phép so sánh ngày/số/giá trị, thuộc tập và kết hợp logic ba giá trị; không thực thi mã tùy ý hoặc để LLM tự hoàn thiện điều kiện. Thiếu dữ kiện ảnh hưởng kết quả giữ `UNKNOWN`; nhánh chưa resolve không được coi là `FALSE`. Nhánh thông thường và chuyển tiếp được xét cùng nhau; thiếu hoặc xung đột nhánh cần thiết không được che bằng một interval có vẻ hợp lệ.

**Bước 6 — Đối soát và chốt corpus chung.** Kiểm tra ID, span, liên kết phiên bản–nguồn, quan hệ cha–con, target của Action, khoảng thời gian và dependency bắt buộc. Tạo typed graph từ các node và quan hệ tương ứng; quan hệ ứng viên/chưa xác minh nằm trong hồ sơ xử lý, tách khỏi graph được dùng làm đường căn cứ. Graph sử dụng lại cùng ID và provenance của corpus, không tạo một bản diễn giải pháp lý độc lập.

Snapshot chung giữ đơn vị có identity, nội dung và provenance đã xác minh nếu thuộc domain/boundary đã xác minh hoặc có vai trò giữ nội dung B0 đã được đối soát với Điều cần dựng. C1 chỉ nhận phần domain/boundary; phần chỉ phục vụ B0 được dùng dựng toàn Điều, không tự trở thành căn cứ C1. Nhãn domain chưa rõ được giữ nguyên ngay cả khi vai trò nội dung B0 đã đủ căn cứ; nội dung chưa xác minh vẫn ở ledger, không được ghép như phần đã đạt. Trạng thái thời gian chưa rõ được lưu tường minh và kiểm theo consumer. Dependency thiếu phải ghi quy phạm/vai trò và consumer bị ảnh hưởng; phần độc lập đạt điều kiện có thể được xuất với giới hạn đã công bố. Không dùng đáp án test để bổ sung nguồn, chọn phiên bản hoặc quyết định loại. Đầu ra là snapshot corpus chung và graph cùng coverage, provenance và danh sách giới hạn.

Ledger được bind và nạp cùng runtime. Mỗi blocker ghi ID, entity hoặc tập target ứng viên bị ảnh hưởng, vai trò dependency, khoảng thời gian, lớp quyết định bị ảnh hưởng (`CONTENT`, `APPLICABILITY`, `EVIDENCE_COMPLETENESS`), consumer và lý do. Target chưa resolve phải giữ tập phạm vi có thể bị tác động dựa trên nguồn, không ghi tập rỗng để bỏ qua blocker. C1/P1 tra blocker theo issue–entity–thời gian–vai trò: lỗi nội dung chặn bằng chứng tương ứng; thiếu căn cứ áp dụng giữ applicability `UNKNOWN`; thiếu dependency bắt buộc chặn kết luận đầy đủ của issue. B0 chỉ chịu kiểm nội dung/toàn vẹn Điều của view B0, không dùng ledger applicability hoặc dependency pháp lý để lọc retrieval hay sửa đáp án. Blocker của B0 hoặc ngoài phạm vi issue không chặn phần C1 độc lập. Quy tắc áp dụng, yêu cầu dependency và ledger dùng chung ID với corpus/graph và được kiểm checksum như index.

Thiết kế identity–version–Action và việc truy nguyên thay đổi tham khảo SAT-Graph RAG [2]; công trình này là kiến trúc khái niệm có case study, không chứng minh pipeline trên dữ liệu của đề tài đã chạy đúng. Phân luồng domain sớm phải đối soát phần giữ/loại/chưa giải quyết và giữ dependency cần thiết cho từng consumer.

### 2.1.3. Tạo corpus riêng cho B0 và C1

Từ snapshot chung, tạo hai cách biểu diễn phục vụ đối chứng. Cùng nguồn và ánh xạ phiên bản không có nghĩa hai hệ thống phải dùng cùng độ hạt retrieval.

| Thành phần | Corpus B0 | Corpus C1 |
|---|---|---|
| Đơn vị retrieval | Điều-version; window chỉ là phần văn bản của Điều | Logical unit cấp Khoản/Điểm; cấp Điều khi không có đơn vị con; Action/relation có span được biểu diễn riêng khi cần làm bằng chứng |
| Nội dung | Toàn bộ Điều tương ứng, kể cả đoạn lân cận ngoài phần domain được chọn; không cắt thành các đoạn thuận lợi cho test | Nội dung unit cùng tiêu đề, `chapeau` và phần cha cần thiết, tương thích phiên bản |
| Window | Phủ toàn Điều bằng structure-blind windows, không dùng ranh giới dưới Điều | Chia unit dài thành window, giữ ánh xạ về unit và span nguồn |
| Thời gian | Giữ version/provenance để audit; không cấp eligibility do hệ thống xác lập cho retrieval/reranker/generator | Lưu interval, trạng thái xác minh và quy tắc để tính eligibility theo từng issue online |
| Graph | Không cung cấp graph cho pipeline B0 | Dùng typed graph đã xác minh để mở rộng và chọn tập căn cứ |

B0 lấy toàn Điều-version từ nguồn hoặc bản tái dựng có lineage hợp lệ, không ghép các mảnh phiên bản tùy ý. C1 giữ các unit thuộc domain/boundary đã xác minh; phần cha cần để hiểu unit là context có nguồn, không tự làm mọi đơn vị lân cận trở thành căn cứ thuộc domain. Các quyết định chưa giải quyết của pipeline chung được giữ để audit, không bị xóa để tạo corpus có vẻ đầy đủ.

Cả hai corpus giữ các phiên bản trong coverage đã công bố, không chỉ phiên bản đang áp dụng tại một ngày mặc định. Một unit có nội dung đã xác minh nhưng thời gian chưa rõ có thể được lập index nội dung; với provision dùng để kết luận áp dụng cho tình huống, C1 chỉ đưa vào normative retrieval khi $Eligible(v,t,c)=\texttt{TRUE}$. Lịch sử, Action/relation và context cấu trúc dùng gate theo loại và vai trò ở mục 2.3.3. B0 giữ khác biệt không có temporal filter như mục 2.2.

### 2.1.4. Xây index và đóng gói runtime

**Bước 7 — Xây index và đóng gói runtime.** Sau khi corpus được chốt, xây riêng cho mỗi cách biểu diễn:

- **Index exact-reference:** ánh xạ số hiệu và locator sang entity/version ID, không merge các phiên bản chỉ vì dùng chung số Điều.
- **Index BM25:** lập chỉ mục text retrieval và giữ ánh xạ window–entity–source span.
- **Dense index:** mã hóa window bằng encoder của khe dense với tokenizer/model revision đã khóa. B0 và C1 dùng BGE-M3 chưa fine-tune; các mốc Q2 dùng encoder riêng, còn C1-BM25 không có dense index; mỗi vector phải resolve về đúng window và entity của corpus.

Graph C1 bind với snapshot và ID corpus C1. Index có thể chứa nhiều phiên bản và thông tin trạng thái; mặt nạ eligibility theo thời gian/tình tiết được tính online, không cố định theo một câu hỏi dev/test. Việc gộp window, fusion, reranking và chọn context thuộc pipeline online ở mục 2.2–2.3. `B_pre=100` giới hạn pool online trước reranker, không giới hạn số văn bản, phiên bản hay vector phải xử lý offline.

Gói runtime B0/C1 ghi corpus/index/graph sử dụng, checksum, code/config revision, model/tokenizer revision và dependency cần nạp. B0 nạp corpus/index B0; C1 nạp corpus/index C1 cùng graph và dữ liệu applicability. Model weights có thể là dependency được tham chiếu theo revision và kiểm tra khi nạp; không cần nhân bản toàn bộ trọng số chỉ để ghi lineage. GPU, embedding và graph toàn corpus được thực hiện trên Kaggle; local phục vụ chuẩn bị và kiểm tra nhỏ.

Các mốc Q2 dùng lại corpus, BM25, exact-reference, graph và cấu hình runtime C1. Sau huấn luyện tại mục 2.4, C1-mmBERT và P1 thay dense model, tạo lại embedding/index tương ứng và cập nhật manifest với tên model và commit revision; C1-AITeamVN cũng dựng embedding/index riêng từ checkpoint công bố và khóa model/tokenizer revision, nhưng không qua bước huấn luyện; C1-BM25 không nạp dense index. Fine-tune không làm thay đổi nội dung hoặc hiệu lực của corpus.

### 2.1.5. Kiểm đầu ra và bàn giao cho pipeline online

**Bước 8 — Kiểm tra và công bố snapshot.** Đối chiếu từng đầu ra với hợp đồng sử dụng trước khi chọn bản active:

| Đầu ra | Điều kiện kiểm trước khi bàn giao |
|---|---|
| Corpus chung và corpus B0/C1 | Snapshot, ID, nội dung và span truy nguyên được; biểu diễn B0/C1 khớp quy tắc mục 2.1.3; công bố coverage và thuộc tính chưa xác minh |
| Index B0/C1 | Checksum khớp corpus; mọi row/vector resolve được về đúng entity/window; đúng tokenizer/model revision và độ hạt retrieval |
| Graph C1, dữ liệu thời gian và yêu cầu bằng chứng | Endpoint và rule/dependency resolve về đúng entity; quan hệ/quy tắc dùng làm căn cứ có trạng thái `VERIFIED` và span; phần chưa rõ giữ nguyên trạng thái |
| Gói runtime và manifest | Bind đúng các artifact trên, nạp được dependency đã khóa và chạy smoke test nhỏ để kiểm lookup, row mapping, citation locator |
| Ledger xử lý | Bind cùng release; đối soát phần giữ/loại/chưa giải quyết; blocker tra được theo entity, thời gian, lớp quyết định và consumer |

Smoke test bàn giao kiểm fixture nhỏ có nguồn: biên interval và đoạn thời gian hữu hạn đã kiểm chứng; danh mục nguồn đơn thuần không vượt gate; nội dung đúng nhưng applicability `UNKNOWN`; chuyển tiếp giữ phiên bản cũ; quy tắc đã xác minh đi cùng nhánh chưa resolve có/không ảnh hưởng issue; nội dung chỉ phục vụ B0 không lọt sang C1; toàn Điều B0 chưa dựng đủ không chặn unit C1 độc lập; Action lịch sử và chapeau chịu đúng gate theo vai trò; blocker chỉ ảnh hưởng một issue; lookup thiếu quy tắc; path mất do budget; và model revision của query/index khe dense không khớp. Kiểm nhãn còn bao gồm thiếu/mâu thuẫn dữ kiện quyết định, mode thời gian trộn, bất định không ảnh hưởng đáp án, giới hạn tìm kiếm và lỗi timeout toàn lượt.

Fixture selector kiểm nhánh thay thế, span dùng chung và token sau render. Ví dụ, với ngân sách 1.000 token và chi phí đã tính đủ phần render: issue thứ nhất có nhánh A 700 token điểm 0,9 hoặc B 400 token điểm 0,8; issue thứ hai cần C 600 token, các span không trùng nhau. Selector phải lùi từ A để tìm B+C khi giới hạn tìm kiếm đủ, thay vì từ chối ngay vì A+C vượt budget. Hết giới hạn phải ghi đúng lý do, không đổi nhãn nguồn hoặc gold. Các fixture kiểm bất biến, không dùng gold test để chọn cấu hình. Gói đã xuất được kiểm lại trước khi cập nhật pointer active; không sửa artifact đang được runtime phục vụ. Một lượt hỏi dùng cùng một release, tránh trộn corpus/index/graph/rule/ledger giữa các lần công bố.

Corpus được lưu tại `data/processed/expand/`; index, model và gói chạy nằm trong `artifacts/{indexes,models,runs}/` theo namespace `expand`. Raw và các bản trung gian lần lượt ở `data/raw/` và `data/interim/`; báo cáo kiểm tra ở `artifacts/reports/`. Manifest/pointer xác định bản active; receipt của từng producer ghi hash input/output cùng cấu hình và revision. Các vị trí này là thiết kế lưu trữ, không phải tuyên bố đã có artifact mới trên đĩa.

Chỉ công bố snapshot sau khi các điều kiện tương ứng được kiểm tra; việc bàn giao giữ nguyên giới hạn nguồn và blocker còn lại. Kiểm checksum/nạp artifact chứng minh tính nhất quán kỹ thuật, không tự chứng nhận hiệu lực pháp luật hay benchmark gold. Corpus không bắt buộc review thủ công A/B toàn bộ; đánh giá dùng nhãn tự động `AUTO_SOURCE_DERIVED` theo panel ở đầu chương này. Khi runtime được nạp, input chuyển sang câu hỏi, thời gian và tình tiết của người dùng; từ đó thực hiện B0, C1 hoặc một mốc Q2 như các mục tiếp theo.

Các lớp nhãn được giữ riêng xuyên suốt offline, runtime và đánh giá:

| Lớp quyết định | Đối tượng và phạm vi của kết quả |
|---|---|
| Toàn vẹn kỹ thuật | Hash, ID mapping và khả năng nạp artifact; không xác lập nội dung pháp lý |
| Giữ dữ liệu và consumer | Domain/boundary hoặc nội dung toàn Điều B0; không tự xác lập eligibility |
| Xác minh nguồn | Thuộc tính cụ thể của version, Action, relation, thời gian hoặc rule; `VERIFIED` không đồng nghĩa đủ mọi nhánh |
| Gate runtime | Entity–issue–vai trò với thời gian/tình tiết hiện tại; kết quả ba giá trị và lý do, không ghi đè nhãn nguồn |
| Đủ bằng chứng | Các yêu cầu/path trên context thực; tách thiếu nguồn, bị gate chặn và giới hạn tìm/chọn |
| Kết quả lượt hỏi | Hoàn tất với một trong bốn $S$, hoặc lỗi thực thi riêng; timeout không giả thành kết luận thiếu nguồn |
| Gold | Nhãn độc lập từ input và snapshot theo protocol; retrieval/selector thất bại không đổi gold |

### 2.1.6. Chuẩn bị snapshot từ corpus dataset

Benchmark ngoài dùng **bản tải mới có revision/checksum**, bắt đầu từ `law.json` và giữ toàn bộ 4 văn bản, 1.377 Điều của ALQAC 2022. `question.json` được tách thành input câu hỏi và nhãn evaluator trước khi build; không dùng gold để cắt corpus hoặc bổ sung đúng Điều cho từng câu. Nguồn dataset được lưu tại `data/external/expand/`; corpus và index mới giữ namespace `expand`, không kế thừa artifact đã archive.

Luồng chuẩn bị là **file nguồn → kiểm schema/ID/checksum → parse cấu trúc và span → hai view B0/C1-Snapshot → index/graph → runtime manifest**. B0 giữ toàn Điều với structure-blind windows; C1-Snapshot giữ unit dưới Điều và chapeau/ancestor từ cùng nội dung. Nhãn domain chỉ ghi phạm vi câu hỏi nghiên cứu; không loại distractor khỏi corpus đối chứng. Chỗ không parse chắc chắn giữ unit Điều, không tự tạo Khoản/Điểm.

Graph chỉ chứa quan hệ cha–con và dẫn chiếu mà text nguồn chứng minh, có span, loại/chiều và target resolve duy nhất trong snapshot. Thiết kế node, cạnh, quy trình dựng và giới hạn mở rộng được quy định ở mục 2.3.5. Không suy cạnh hướng dẫn, sửa đổi, chuyển tiếp hoặc hiệu lực từ metadata hay đáp án. Dẫn chiếu chưa resolve được ghi ledger và không dùng mở rộng. Nếu không có cạnh liên văn bản đạt điều kiện, công bố graph chỉ có phần cấu trúc; không tuyên bố đã khảo sát hiệu quả graph liên văn bản.

ID của đơn vị dataset gắn với checksum nguồn; nó không tự là `provision_version` đã tái dựng lịch sử. Manifest ghi `task_mode=SNAPSHOT_QA` và phạm vi đọc nội dung. Nhánh này không đòi dựng interval/Action để đọc văn bản, nhưng vẫn kiểm content/span, mapping index và model revision. Gói normative riêng vẫn phải qua các bước xác minh ở mục 2.1.2; metadata thiếu không được điền giả để nạp gói snapshot như một release normative.

## 2.2. B0 — Flat hybrid RAG cấp Điều

### 2.2.1. Ý tưởng

B0 nhận corpus cấp Điều và index được chuẩn bị từ quy trình chung ở mục 2.1, rồi kết hợp tra cứu tham chiếu chính xác, BM25 và dense retrieval trên các đơn vị cấp Điều-version. Phương pháp này là đối chứng để xác định mức đóng góp của cấu trúc dưới Điều, quan hệ liên văn bản và điều kiện thời gian khi bổ sung chúng vào C1.

B0 dùng BGE-M3 chưa fine-tune. Toàn bộ nội dung của mỗi Điều được phủ bằng các cửa sổ văn bản không dựa vào ranh giới Khoản/Điểm, gọi là **structure-blind windows**. Cách biểu diễn này tránh bỏ phần cuối Điều dài, đồng thời giữ B0 ở cấp Điều: các cửa sổ không trở thành quy phạm độc lập.

### 2.2.2. Sơ đồ phương pháp

```mermaid
flowchart TD
    Q["Câu hỏi, thời gian và tình tiết do người dùng cung cấp"]
    W["Corpus/index B0 từ mục 2.1: Điều-version với structure-blind windows"]
    X["Exact-reference"]
    B["BM25"]
    D["Dense BGE-M3 chưa fine-tune"]
    C["Gộp kết quả cửa sổ về Điều-version trong từng kênh"]
    F["Weighted RRF — tổng B_pre=100"]
    R["Reranker cố định"]
    K["Chọn context theo thứ hạng và token budget"]
    G["Generator cố định"]
    A["Câu trả lời và citation từ corpus"]

    Q --> X
    Q --> B
    Q --> D
    W --> X
    W --> B
    W --> D
    X --> C
    B --> C
    D --> C
    C --> F --> R --> K --> G --> A
```

### 2.2.3. Quy trình xử lý

**Bước 1 — Truy xuất qua ba kênh.** Exact-reference tìm Điều tương ứng khi câu hỏi có số hiệu hoặc locator. BM25 tìm theo từ vựng và thuật ngữ. Dense retrieval tính độ tương đồng giữa embedding câu hỏi và các cửa sổ bằng BGE-M3. Không có tham chiếu tường minh thì kênh exact-reference rỗng; BM25 và dense vẫn hoạt động.

**Bước 2 — Gộp cửa sổ về Điều-version.** Trong từng kênh, kết quả của các cửa sổ thuộc cùng Điều-version được gộp trước khi áp giới hạn ứng viên và fusion. Nhờ đó, một Điều dài không chiếm nhiều vị trí chỉ vì được chia thành nhiều cửa sổ.

Với BM25 và dense, điểm của Điều-version $u$ là điểm cao nhất trong tập cửa sổ $W(u)$ của Điều đó:

$$
score_r(u)=\max_{\omega\in W(u)}score_r(\omega)
$$

$r$ là kênh đang xét, $\omega$ là một cửa sổ, và $score_r(\omega)$ là điểm do kênh đó tính. Phép $\max$ lấy giá trị lớn nhất, không cộng điểm theo số cửa sổ. Mỗi kênh xếp hạng các Điều-version theo điểm đã gộp; exact-reference resolve trực tiếp tham chiếu về Điều-version tương ứng.

Gộp bằng điểm lớn nhất tránh một Điều chiếm nhiều vị trí, nhưng Điều nhiều cửa sổ vẫn có nhiều cơ hội nhận score cao. Thực nghiệm cần phân tích kết quả theo độ dài Điều và số cửa sổ; không mặc định phép gộp này đã loại mọi thiên lệch độ dài.

**Bước 3 — Hợp nhất thứ hạng.** Các danh sách được hợp nhất bằng weighted Reciprocal Rank Fusion:

$$
S_{RRF}(u)=\sum_{r:u\in L_r}\frac{w_r}{k_{RRF}+rank_r(u)},\qquad k_{RRF}=60
$$

| Ký hiệu | Ý nghĩa và giá trị |
|---|---|
| $u$ | Đơn vị retrieval sau khi gộp cửa sổ; ở B0 là Điều-version |
| $r$ | Một trong ba kênh `exact-reference`, `dense`, `BM25` |
| $L_r$ | Danh sách ứng viên phân biệt được giữ từ kênh $r$, theo thứ hạng của kênh đó |
| $rank_r(u)$ | Vị trí của $u$ trong $L_r$, nhận số nguyên từ 1 đến độ dài danh sách |
| $w_r$ | Trọng số dương của kênh; cấu hình khởi tạo lần lượt là 3, 2, 1 |
| $k_{RRF}$ | Hằng số làm giảm chênh lệch đóng góp giữa các vị trí đầu bảng, cố định ở 60 |
| $S_{RRF}(u)$ | Tổng điểm fusion không âm; điểm cao hơn được xếp trước |

Phép $\sum$ chỉ cộng các kênh có $u\in L_r$; kênh không tìm được $u$ đóng góp 0. Ví dụ, $u$ đứng thứ 2 ở dense, thứ 5 ở BM25 và không có trong exact-reference thì điểm là $2/(60+2)+1/(60+5)\approx0.04764$. RRF kết hợp thứ hạng thay cho các điểm retrieval khác thang đo. Công thức không trọng số và lựa chọn $k=60$ được trình bày trong Cormack, Clarke và Büttcher [9]; đề tài sử dụng biến thể có trọng số.

Tỷ lệ khởi tạo là $w_{exact}:w_{dense}:w_{BM25}=3:2:1$, chưa được xem là hệ số tối ưu của corpus. Mỗi kênh giữ tối đa 100 source entity phân biệt sau gộp cửa sổ (Điều-version ở B0, logical unit ở C1/P1); exact-reference chỉ trả các entity thực sự resolve được, có thể rỗng. Fusion giữ tối đa `B_pre=100` entity tổng cộng; graph của C1/P1 dùng cùng giới hạn cuối trước reranker. Giới hạn 100 của từng kênh và giới hạn tổng pool sau fusion/graph là hai giới hạn khác nhau; cả hai được giữ cố định trong so sánh chính. Cấu hình fusion và ngân sách cuối được dùng chung cho mọi hệ thống.

LegalSearch-R1 [3] dùng tỷ lệ 3:2:1 cho keyword matching, dense và BM25 trong luật Trung Quốc; kênh keyword của công trình này không đồng nhất với exact-reference của đề tài. Vì vậy, đây chỉ là cấu hình tham khảo ban đầu. Trọng số và kích thước cửa sổ cần được khảo sát trên dev, cùng một quy trình chọn cấu hình cho mọi hệ thống. Các nghiên cứu retrieval tiếng Việt như ViDRILL [10] hỗ trợ việc khảo sát retrieval, cửa sổ và reranking, không xác lập trước cấu hình tối ưu của B0.

**Bước 4 — Xếp hạng và tạo câu trả lời.** Cross-encoder cố định xếp hạng lại ứng viên. Context được lấy theo thứ hạng trong ngân sách token chung, rồi đưa cho generator. Citation được resolve từ các bằng chứng đã chọn về thông tin trong corpus.

Reranker chấm toàn bộ window hợp lệ của các entity trong pool, gộp bằng điểm cao nhất và phá hòa bằng ID ổn định. Window được tạo theo tokenizer và giới hạn input của từng model; không âm thầm cắt phần cuối để vừa giới hạn. B0 lấy window theo thứ hạng, bỏ span trùng và thêm nguyên window khi còn token budget. Cấu hình độ dài/overlap, cách gộp điểm và phá hòa được dùng cùng quy ước cho C1/P1; khác biệt chọn context theo vai trò chỉ thuộc C1/P1. Số cặp query–window thực sự được chấm phải ghi lại, không suy chi phí từ số entity.

B0 không lọc phiên bản theo temporal eligibility, không dùng ancestor context dưới Điều và không mở rộng qua graph. Metadata hiệu lực hoặc graph do pipeline xác lập không được đưa vào retrieval, reranking hay prompt sinh; metadata phiên bản được giữ ngoài prompt để audit và chấm điểm. Giới hạn này không loại ngày tháng vốn có trong văn bản nguồn hoặc thông tin thời gian người dùng đã cung cấp. B0 có thể tìm được Điều gần nghĩa nhưng thiếu căn cứ hoặc chọn sai phiên bản; mức độ và nguyên nhân của các lỗi này phải được đo khi so sánh với C1.

