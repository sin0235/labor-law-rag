# NGHIÊN CỨU VÀ XÂY DỰNG HỆ THỐNG HỎI ĐÁP PHÁP LUẬT LAO ĐỘNG VIỆT NAM

## RAG nhận biết cấu trúc, liên văn bản và hiệu lực thời gian

**Định hướng:** TLCN → NCKH → KLTN

**Thời gian TLCN:** 15 tuần

**Trạng thái:** Đề cương đã nộp, chưa được duyệt chính thức

---

# 1. Giới thiệu đề tài

- RAG truy xuất tài liệu làm bằng chứng trước khi mô hình sinh câu trả lời.
- Phù hợp với pháp luật vì thông tin cần cập nhật, dẫn nguồn và kiểm chứng.
- Câu trả lời đúng chủ đề chưa đủ: phải đúng quy phạm, đúng phiên bản và đủ căn cứ.
- Trọng tâm nghiên cứu không chỉ là chatbot, mà là chất lượng retrieval và grounding pháp lý.

> **Câu hỏi trung tâm:** Biểu diễn cấu trúc–liên văn bản–thời gian có giúp RAG pháp luật trả lời đáng tin cậy hơn flat RAG không?

---

# 2. Vấn đề nghiên cứu

RAG pháp luật có ba nhóm lỗi chính:

1. **Sai cấu trúc:** tìm đúng Điều nhưng sai Khoản/Điểm hoặc thiếu ngữ cảnh.
2. **Thiếu liên văn bản:** bỏ sót định nghĩa, văn bản hướng dẫn hoặc quy phạm được dẫn chiếu.
3. **Sai thời gian:** dùng phiên bản hết hiệu lực, chưa có hiệu lực hoặc không thỏa điều khoản chuyển tiếp.

Hậu quả: mô hình vẫn có thể sinh câu trả lời trôi chảy nhưng sai căn cứ pháp lý.

---

# 3. Phạm vi domain pháp luật lao động

| Nhóm nội dung đã chốt | Thế hệ văn bản trụ cột |
|---|---|
| Quan hệ lao động | Bộ luật Lao động 2012 và 2019 |
| Việc làm, bảo hiểm thất nghiệp | Luật Việc làm 2013 và 2025 |
| Bảo hiểm xã hội | Luật Bảo hiểm xã hội 2014 và 2024 |
| Công đoàn | Luật Công đoàn 2012 và 2024 |
| An toàn, vệ sinh lao động | Luật An toàn, vệ sinh lao động 2015 và văn bản sửa đổi |
| Thanh tra, xử phạt, khắc phục hậu quả | Chỉ hành vi thuộc các lĩnh vực đã xác định |
| Người lao động Việt Nam làm việc ở nước ngoài | Luật 2006 và 2020 |
| Học nghề, giáo dục nghề nghiệp | Luật 2014 và 2025; chỉ phần gắn trực tiếp với lao động/việc làm |

Corpus mở rộng theo quan hệ pháp lý, không theo whitelist tên văn bản hoặc nhãn “lĩnh vực”.

---

# 4. Ranh giới corpus đã chốt

| Tầng | Dữ liệu | Cách sử dụng |
|---|---|---|
| **A — Core normative closure** | Tám nhóm domain; văn bản sửa đổi, thay thế, quy định chi tiết và hướng dẫn trực tiếp | Lưu raw toàn văn; chuẩn hóa version; giải quyết hiệu lực trước khi tạo gold |
| **B — Boundary evidence** | Quy phạm ngoài miền nhưng bắt buộc cho evidence path | Chỉ index quy phạm đích và ngữ cảnh cần thiết; ghi `inclusion_reason` |
| **C — Auxiliary/non-gold** | Văn bản địa phương, công văn, Q&A, bản án, quyết định cá biệt, hợp đồng, tài liệu giải thích | Chỉ phân tích truy vấn hoặc external evaluation; không làm normative gold |

- Không mặc nhiên thu toàn bộ chế độ công chức, viên chức, lực lượng vũ trang.
- Không kéo toàn bộ văn bản đích vào index chỉ vì có quan hệ “căn cứ”.

---

# 5. Phạm vi và vai trò dữ liệu chính thức

**Thời gian**

- Giai đoạn đánh giá chính: 01/01/2013 → `snapshot_cutoff`.
- Thu thêm văn bản tiền nhiệm khi còn hiệu lực hoặc cần giải thích chuyển tiếp.
- Văn bản ban hành trước cutoff nhưng chưa có hiệu lực vẫn được lưu, nhưng chỉ làm future-version candidate/temporal negative.

**Tam giác nguồn**

- **VBPL:** metadata, toàn văn và candidate relations.
- **Công báo điện tử:** kiểm chứng bản công bố và publication trail.
- **Bộ Pháp điển:** đối chiếu cấu trúc, nguồn và liên kết ở phần đã cập nhật.

Không nguồn nào là ground truth cho mọi trường; chỉ dữ liệu đã đối soát mới vào normative path.

---

# 6. Dataset dùng để bootstrap, seed và baseline

| Dataset | Dùng để làm gì? | Không được dùng làm gì? |
|---|---|---|
| Corpus chính thức do đề tài xây dựng | Retrieval B0/C1/P1 và benchmark gold sau quality gate | Không dùng candidate/`UNKNOWN`/`CONFLICT` như gold |
| `th1nhng0/vietnamese-legal-documents` | Bootstrap metadata, HTML, Điều và relation candidates; khám phá catalog | Không thay nguồn chính thức; không dùng trực tiếp làm schema/version gold |
| `WeDev-VLSP/legal-corpus`, `WeDev-VLSP/train` (DRILL) | External baseline, query seed và đối chứng retrieval cấp Điều | Không thay corpus chung của B0/C1/P1; `relevant_laws` không phải temporal gold |
| `nguyenlab/ALQAC` | Query seed/baseline nội bộ sau entity linking | Không tái phân phối khi dataset card chưa có license; ID cục bộ không phải ID pháp lý chuẩn |

Mọi native ID từ dataset ngoài chỉ được giữ như `external_alias` sau khi mapping.

---

# 7. Dataset phụ trợ và external evaluation

| Dataset | Vai trò và giới hạn |
|---|---|
| `ntphuc149/ViLegalNLI` | Chỉ warm-start claim verifier sau deduplicate và group-split theo `context`; không làm ground truth citation/temporal validity; split gốc bị trùng 148/150 mẫu validation |
| VLQA và VMTEB-ALQAC retrieval | External evaluation cấp Điều sau khi xác minh mapping; không thay benchmark temporal–inter-document của đề tài |
| `CMC-OPENAI/VLegal-Bench` | Chưa dùng; chỉ thêm khi truy cập được release và xác minh schema/license |
| `ntphuc149/ViLegalText` | Không thuộc kế hoạch chính; chỉ xem xét nếu error analysis cho thấy thiếu dữ liệu miền |
| Synthetic queries + typed hard negatives | Chỉ tạo từ train split sau khi khóa split; dùng fine-tune P1; tuyệt đối không vào benchmark gold |

Nguyên tắc: dataset ngoài hỗ trợ nghiên cứu, không thay thế căn cứ pháp lý chính thức.

---

# 8. Mục tiêu nghiên cứu

1. Xây dựng corpus có cấu trúc Điều–Khoản–Điểm, provenance và phiên bản theo thời gian.
2. Kết hợp exact-reference, BM25, dense retrieval, temporal eligibility, typed graph, RRF và reranking.
3. Fine-tune bi-encoder bằng contrastive learning với bốn loại hard negative:
   - semantic;
   - structural;
   - relational;
   - temporal.
4. Xây dựng benchmark temporal–inter-document để đánh giá retrieval, answer, citation và abstention.

---

# 9. Xác định bài toán

$$
F_{\theta}(q,t,c,D,G) \rightarrow (A,E,P,S)
$$

**Đầu vào**

- `q`: câu hỏi pháp luật lao động.
- `t`: thời điểm hoặc khoảng thời gian pháp lý.
- `c`: dữ kiện vụ việc.
- `D`, `G`: corpus và graph cấu trúc–liên văn bản–thời gian.

**Đầu ra:** câu trả lời `A`, evidence `E`, provenance path `P`, trạng thái `S`.

---

# 10. Khi nào hệ thống được phép trả lời?

Một kết quả đúng phải đồng thời:

- liên quan trực tiếp đến câu hỏi;
- đúng cấp Điều/Khoản/Điểm;
- đủ chuỗi căn cứ liên văn bản;
- đúng version tại thời điểm và theo dữ kiện vụ việc;
- truy vết được đến source span và artifact chính thức.

**Trạng thái:** `ANSWERED`, `INSUFFICIENT_EVIDENCE`, `NEED_TIME_CLARIFICATION`, `NEED_CASE_FACT_CLARIFICATION`.

`UNKNOWN` hoặc `CONFLICT` không được tự động suy thành hợp lệ.

---

# 11. Flow offline: xây dựng nền dữ liệu

```mermaid
flowchart TD
    S["VBPL + Công báo + Pháp điển"] --> A["Raw artifact + checksum"]
    A --> X["Giữ source assertions"]
    X --> I["Resolve identity + parse structure"]
    I --> C["Candidate Action/relation + source span"]
    C --> J["Reconcile + adjudication"]
    J --> V["Reconstruct version + interval + condition"]
    V --> G{"Scope + closure + quality gates"}
    G -->|"VERIFIED"| F["Frozen snapshot"]
    G -->|"UNKNOWN/CONFLICT"| M["Review hoặc loại khỏi gold"]
    F --> R["Retrieval units + indexes + graph"]
    F --> SP["Version/action family split"]
    SP --> T["Train-only + synthetic + hard negatives"]
    SP --> B["Dev + sealed benchmark gold"]
```

- Raw bất biến; mọi normalized value truy ngược được artifact và locator.
- Candidate không tự trở thành version, interval hoặc graph edge `VERIFIED`.
- Chỉ snapshot qua gate mới được dùng tạo index, training data và benchmark.

---

# 12. Hướng xử lý dataset thứ cấp

| Nhánh | Xử lý | Đầu ra được phép |
|---|---|---|
| Bootstrap | Native metadata/relation → candidate → entity linking → đối soát nguồn chính thức | Catalog candidate, `external_alias` |
| Query seed/training phụ trợ | License + overlap check → entity linking → xác minh mức nhãn → family split | Query seed, external baseline, `IDENTITY_AUX` |
| ViLegalNLI | Deduplicate → group-split theo `context` → leakage check | Warm-start semantic verifier |
| External evaluation | Schema/license/mapping check → chạy tách main benchmark | External result table riêng |

Synthetic queries và typed hard negatives chỉ sinh từ train families sau khi khóa split; không đi vào dev/test/gold.

---

# 13. Flow online: hỏi đáp dựa trên bằng chứng

```mermaid
flowchart LR
    Q["Question + time + facts"] --> C["Query compiler"]
    C --> E["Temporal eligibility"]
    E --> H["Exact + BM25 + dense"]
    H --> F["Weighted RRF"]
    F --> G["Typed graph expansion"]
    G --> R["Fixed reranker"]
    R --> S["Evidence-set selector"]
    S --> P["Evidence packet"]
    P --> A["Claim-bound generator"]
    A --> V["Citation renderer + verifier"]
    V --> O["Answer + evidence + path + status"]
```

- Temporal eligibility chạy trước scoring đối với C1/P1.
- Graph chỉ duyệt edge `VERIFIED` và kiểm tra lại endpoint.
- Generator chọn `evidence_ids`; citation được render từ corpus.

---

# 14. Thiết kế so sánh B0 – C1 – P1

| Hệ thống | Thành phần chính | Mục đích |
|---|---|---|
| **B0** | Flat hybrid RAG ở cấp Điều; không temporal filter hoặc graph | Baseline đủ mạnh |
| **C1** | Version + structure + temporal filter + typed graph + evidence selector | Đo legal-aware retrieval stack |
| **P1** | Giữ nguyên C1, chỉ thay dense retriever bằng bi-encoder fine-tune | Đo retriever adaptation |

**Giữ cố định:** corpus, split, fusion, budget, reranker và generator.

- `B0 → C1`: đóng góp của cấu trúc–graph–thời gian.
- `C1 → P1`: đóng góp của contrastive fine-tuning.

---

# 15. Dự kiến đầu ra

1. Manifest và raw artifact có URL, locator, thời điểm tải và checksum.
2. Frozen corpus snapshot gồm document, provision version, interval, Action, relation và provenance.
3. Retrieval units, BM25/dense indexes, graph, typed hard-negative pools và checkpoint P1.
4. Benchmark temporal–inter-document có gold evidence, path, status và reason code.
5. Prototype trả về:
   - `answer`, `evidence[]`, `citations[]`, `evidence_path[]`;
   - `legal_as_of`, `status`, `reason_code` khi cần.
6. Báo cáo B0/C1/P1, 12 ablation/diagnostic, 6 perturbation tests và phân tích lỗi.

---

# 16. Định hướng TLCN → NCKH → KLTN

```mermaid
flowchart LR
    T["TLCN<br/>Kiểm chứng phương pháp"]
    N["NCKH<br/>Cô đọng đóng góp khoa học"]
    K["KLTN<br/>Hoàn thiện hệ thống"]
    T -->|"snapshot + benchmark + B0/C1/P1"| N
    N -->|"kết quả + phản biện"| K
    T -->|"code + dữ liệu + protocol"| K
```

- **TLCN:** hoàn thành đầy đủ phạm vi đề cương và kiểm chứng H1–H3.
- **NCKH:** chọn đóng góp có bằng chứng rõ nhất để phát triển thành bài báo.
- **KLTN:** hoàn thiện pipeline cập nhật, API/UI, hiệu năng và đánh giá vận hành.

Ba giai đoạn kế thừa cùng artifact, không phải ba đề tài tách rời.

---

# 17. Kế hoạch TLCN trong 15 tuần

| Thời gian | Trọng tâm |
|---|---|
| Tuần 1–2 | Khóa protocol, snapshot và split |
| Tuần 3 | Pilot model/config và dựng B0 |
| Tuần 4–6 | Hoàn thiện C1 |
| Tuần 7–9 | Tạo training data và huấn luyện P1 |
| Tuần 10–11 | Generation, citation và verification |
| Tuần 12–14 | So sánh, ablation, perturbation và phân tích lỗi |
| Tuần 15 | Báo cáo, slide, demo và artifact manifest |

**Checkpoint tiến độ:** cuối tuần 6 và tuần 8.

---

# 18. Rủi ro và nguyên tắc kiểm soát

**Rủi ro chính**

- Legal-effect/delegation closure chưa hoàn tất.
- Khối lượng thẩm tra thủ công lớn.
- Chi phí chạy nhiều seed, ablation và perturbation.

**Kiểm soát**

- Chỉ dữ liệu qua gate mới vào normative evidence và benchmark gold.
- Khóa split/protocol trước sealed test.
- Nếu cần đổi phạm vi, phải có quyết định rõ ràng của GVHD; không tự cắt ngầm.

---

# 19. Kết luận và định hướng đề xuất

- Đề tài kiểm chứng RAG pháp luật ở ba chiều: **cấu trúc – liên văn bản – thời gian**.
- Kết quả không chỉ là demo, mà là corpus, benchmark, mô hình và protocol có thể tái lập.
- Nhóm xác định hướng phát triển: **TLCN → NCKH → KLTN**.
- TLCN tạo nền tảng và bằng chứng; NCKH tạo công bố; KLTN hoàn thiện khả năng vận hành.

> Nhóm mong muốn GVHD định hướng sớm các mốc đánh giá và trọng tâm NCKH/KLTN để bảo đảm tính liên tục của đề tài.
