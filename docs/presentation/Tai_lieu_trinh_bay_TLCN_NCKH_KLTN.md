# TÀI LIỆU TRÌNH BÀY ĐỊNH HƯỚNG ĐỀ TÀI

**Tên đề tài:** Nghiên cứu và xây dựng hệ thống hỏi đáp pháp luật lao động Việt Nam dựa trên RAG nhận biết cấu trúc, liên văn bản và hiệu lực thời gian

**Định hướng:** TLCN → NCKH → KLTN

**Thời gian thực hiện TLCN:** 15 tuần

**Trạng thái:** Đề cương đã nộp nhưng chưa được duyệt chính thức; nhóm tiếp tục giữ nguyên phạm vi hiện tại và sẽ điều chỉnh khi có ý kiến chính thức của GVHD hoặc hội đồng.

## 1. Giới thiệu đề tài

Retrieval-Augmented Generation (RAG) là hướng tiếp cận kết hợp mô hình ngôn ngữ với một kho tri thức bên ngoài. Khi nhận câu hỏi, hệ thống không chỉ dựa vào kiến thức đã được mã hóa trong mô hình mà còn tìm kiếm các tài liệu liên quan, đưa chúng vào ngữ cảnh và sử dụng chúng làm căn cứ để tạo câu trả lời. Đặc điểm này phù hợp với lĩnh vực pháp luật vì thông tin pháp lý cần được cập nhật, truy vết nguồn và kiểm chứng thay vì chỉ tạo ra một câu trả lời trôi chảy.

Tuy nhiên, áp dụng RAG cho pháp luật khó hơn truy xuất tài liệu thông thường. Văn bản pháp luật được tổ chức theo cấu trúc Phần–Chương–Mục–Điều–Khoản–Điểm; một quy định có thể phụ thuộc vào định nghĩa ở điều khác, được hướng dẫn bởi nghị định hoặc thông tư, hoặc bị sửa đổi, thay thế, bãi bỏ theo từng thời điểm. Vì vậy, hai đoạn văn gần giống nhau về ngữ nghĩa chưa chắc có cùng phạm vi áp dụng và cùng hiệu lực. Một hệ thống chỉ dựa vào từ khóa hoặc độ tương đồng ngữ nghĩa có thể tìm đúng chủ đề nhưng sai Khoản, bỏ sót văn bản liên quan, hoặc sử dụng một phiên bản đã hết hiệu lực. Khi bằng chứng đầu vào sai hoặc thiếu, mô hình sinh vẫn có thể tạo ra câu trả lời nghe hợp lý nhưng không đúng căn cứ pháp lý.

Pháp luật lao động Việt Nam được lựa chọn vì miền này có nhiều thế hệ văn bản cùng tồn tại trong dữ liệu lịch sử và có nhiều quan hệ sửa đổi, thay thế, hướng dẫn, dẫn chiếu và chuyển tiếp. Phạm vi đề tài gồm tám nhóm nội dung: quan hệ lao động; việc làm và bảo hiểm thất nghiệp; bảo hiểm xã hội; công đoàn; an toàn, vệ sinh lao động; thanh tra, xử phạt và biện pháp khắc phục hậu quả trong các lĩnh vực thuộc phạm vi; người lao động Việt Nam đi làm việc ở nước ngoài theo hợp đồng; học nghề, tập nghề và giáo dục nghề nghiệp liên quan trực tiếp đến lao động hoặc việc làm. Corpus cốt lõi tập trung vào văn bản quy phạm pháp luật trung ương, áp dụng toàn quốc, với giai đoạn đánh giá chính từ ngày 01/01/2013 đến thời điểm chốt snapshot. Văn bản ngoài miền chỉ được đưa vào khi là căn cứ bắt buộc của một đường dẫn pháp lý.

Dữ liệu được thu thập và đối soát từ tam giác nguồn chính thức gồm Cơ sở dữ liệu quốc gia về văn bản pháp luật (VBPL), Công báo điện tử và Bộ Pháp điển điện tử. Không nguồn nào được mặc định là đúng cho mọi trường dữ liệu. Mỗi artifact phải lưu URL, thời điểm tải, locator và checksum; các thông tin về hiệu lực hoặc quan hệ pháp lý chỉ được sử dụng làm căn cứ sau khi đối soát. Trạng thái `UNKNOWN` hoặc `CONFLICT` không được tự động suy thành có hiệu lực, còn candidate relation hoặc legislative Action không được nâng thành `VERIFIED` khi thiếu source span.

**Phạm vi corpus được quản lý theo ba tầng:**

| Tầng dữ liệu | Nội dung | Mục đích sử dụng |
|---|---|---|
| **A — Core normative closure** | Tám nhóm domain; mọi văn bản làm thay đổi nội dung hoặc hiệu lực; văn bản quy định chi tiết và hướng dẫn trực tiếp | Lưu raw toàn văn, chuẩn hóa các provision versions và giải quyết quan hệ hiệu lực trước khi tạo benchmark gold |
| **B — Boundary evidence** | Quy phạm ngoài domain nhưng bắt buộc cho evidence path, chẳng hạn một số quy định về BHYT, tố tụng dân sự, phá sản, bình đẳng giới, trẻ em, người khuyết tật, xuất nhập cảnh, thuế hoặc điều ước quốc tế | Lưu toàn văn để truy vết nhưng chỉ index quy phạm đích và ngữ cảnh cần thiết; mỗi trường hợp phải ghi `inclusion_reason` |
| **C — Auxiliary/non-gold** | Văn bản địa phương, công văn, Q&A, án lệ/bản án, quyết định cá biệt, hợp đồng, thỏa ước và tài liệu giải thích | Chỉ dùng để phân tích truy vấn hoặc external evaluation khi được công bố rõ; không làm normative gold |

Ranh giới trên giúp corpus mở rộng theo nội dung quy phạm và đường quan hệ pháp lý thay vì theo một whitelist tên văn bản hoặc trường “lĩnh vực”. Phạm vi không mặc nhiên bao gồm toàn bộ chế độ của cán bộ, công chức, viên chức, lực lượng vũ trang hoặc mọi văn bản có từ khóa “lao động”. Quan hệ “căn cứ” chung cũng không tự động kéo toàn bộ văn bản đích vào index. Về thời gian, đề tài đánh giá chính từ ngày 01/01/2013 đến `snapshot_cutoff`, nhưng vẫn thu văn bản tiền nhiệm khi còn hiệu lực hoặc cần giải thích điều khoản chuyển tiếp. Văn bản được ban hành trước cutoff nhưng có hiệu lực sau cutoff được lưu để biểu diễn trạng thái tương lai và tạo temporal hard negative, không được dùng như quy phạm đang áp dụng tại snapshot.

**Dữ liệu được tổ chức thành ba lớp kỹ thuật và một lớp benchmark tách biệt:**

| Lớp | Thành phần | Dùng để làm gì? |
|---|---|---|
| Raw | Artifact chính thức bất biến, metadata HTTP, URL, locator và checksum | Chứng minh provenance, đối soát và phát hiện thay đổi nguồn |
| Normalized | Document identity, cây quy phạm, provision version, interval, Action, relation, assertion và adjudication | Tạo frozen corpus snapshot và xác định evidence đủ điều kiện |
| Derived | Retrieval units, BM25/dense index, graph adjacency, training examples và hard-negative pools | Chạy B0/C1/P1 và huấn luyện retriever P1 |
| Benchmark gold | Câu hỏi, thời điểm/khoảng thời gian, case facts, evidence set, path, status và reason code | Đánh giá trên split đã khóa; không trộn với synthetic hoặc train-only data |

**Các dataset thứ cấp chỉ hỗ trợ từng công đoạn cụ thể, không thay thế corpus chính thức:**

| Dataset | Mục đích sử dụng | Giới hạn bắt buộc |
|---|---|---|
| `th1nhng0/vietnamese-legal-documents` | Bootstrap metadata, HTML, Điều và quan hệ document-level; khám phá candidate và mở rộng catalog | Phải ánh xạ rồi đối soát lại với nguồn chính thức; schema số Điều không biểu diễn đầy đủ Điều có hậu tố, Khoản/Điểm, đoạn không đánh số, bảng hoặc phụ lục; không dùng trực tiếp làm schema/version gold |
| `WeDev-VLSP/legal-corpus` và `WeDev-VLSP/train` (DRILL) | External baseline, query seed và đối chứng retrieval cấp Điều | Không thay corpus chung của B0/C1/P1; native ID chỉ là `external_alias`; `relevant_laws` không được nâng thành gold temporal |
| `nguyenlab/ALQAC` | Query seed và baseline nội bộ sau khi entity-link về `document_id`/`provision_identity` | Dataset card chưa tuyên bố license nên không tái phân phối; `law_id` hoặc `article_id` cục bộ không phải định danh pháp lý chuẩn |
| `ntphuc149/ViLegalNLI` | Warm-start phụ trợ cho claim verifier sau làm sạch | Snapshot có 7.660 train và 150 validation, trong đó 148/150 validation trùng chính xác train; phải deduplicate và group-split theo `context`; không làm ground truth citation hoặc temporal validity |
| VLQA và VMTEB-ALQAC retrieval | External evaluation retrieval cấp Điều sau khi xác minh mapping | Không thay benchmark temporal–inter-document vì thiếu version history, `legal_as_of`, multi-hop gold và abstention |
| `CMC-OPENAI/VLegal-Bench` | Chỉ xem xét cho external evaluation nếu lấy được bản phát hành | Hiện chưa sử dụng; phải xác minh schema và license trước, không phải dependency của đề tài |
| `ntphuc149/ViLegalText` | Không dùng trong kế hoạch chính | Chỉ xem xét continual pretraining nếu error analysis sau P1 chứng minh retriever còn thiếu dữ liệu miền nghiêm trọng |
| Synthetic queries và typed hard negatives | Fine-tune P1 và tăng coverage cho các tình huống historical, transition hoặc scope-confusion | Chỉ tạo từ train split sau khi khóa split; giữ nguồn và rule sinh; tuyệt đối không đi vào benchmark gold |

Như vậy, corpus do đề tài dựng từ nguồn chính thức là dữ liệu duy nhất được dùng cho retrieval B0/C1/P1 và benchmark gold sau quality gate. Dataset ngoài chỉ đóng vai trò bootstrap, query seed, training phụ trợ, baseline hoặc external evaluation theo đúng giới hạn nêu trên. Dữ liệu gated hoặc chưa có license rõ ràng chỉ được dùng nội bộ theo điều kiện của chủ sở hữu.

Khoảng trống mà đề tài tập trung giải quyết là xây dựng một thiết lập nghiên cứu thống nhất trong đó hệ thống nhận biết đồng thời cấu trúc quy phạm, quan hệ liên văn bản và hiệu lực thời gian. Đề tài phân biệt `provision_identity`, tức vị trí pháp lý ổn định của một Điều/Khoản/Điểm, với `provision_version`, tức nội dung của vị trí đó tại một giai đoạn cụ thể. Graph được dùng để đề xuất các căn cứ liên quan, nhưng chỉ artifact và source span chính thức mới chứng minh một quan hệ hoặc một phiên bản. Trọng tâm khoa học không phải là tạo thêm một chatbot pháp luật, mà là kiểm chứng liệu cách biểu diễn và truy xuất này có giúp hệ thống lấy đúng quy phạm, đúng phiên bản, đủ chuỗi căn cứ và tạo câu trả lời có thể kiểm tra tốt hơn flat RAG hay không.

Prototype của đề tài chỉ hỗ trợ tra cứu và kiểm chứng trong phạm vi corpus đã công bố. Hệ thống không dự đoán phán quyết, không tự động giải quyết tranh chấp, không thẩm định hợp đồng hoàn chỉnh và không thay thế tư vấn của chuyên gia pháp lý.

## 2. Mục tiêu nghiên cứu

Mục tiêu tổng quát của đề tài là nghiên cứu và xây dựng một hệ thống hỏi đáp pháp luật lao động Việt Nam có khả năng truy xuất đúng cấp quy phạm, đúng quan hệ liên văn bản và đúng hiệu lực tại thời điểm được hỏi; câu trả lời phải gắn với bằng chứng có thể truy vết, đồng thời hệ thống phải biết yêu cầu bổ sung thông tin hoặc từ chối trả lời khi dữ liệu chưa đủ chắc chắn.

Để đạt mục tiêu tổng quát, nghiên cứu thực hiện bốn mục tiêu cụ thể. Thứ nhất, xây dựng và mô hình hóa corpus pháp luật lao động Việt Nam có cấu trúc Điều–Khoản–Điểm, provenance, quan hệ liên văn bản và các phiên bản theo thời gian. Corpus không chỉ lưu văn bản hiện hành mà còn phải thể hiện được văn bản tiền nhiệm, hành vi sửa đổi hoặc bãi bỏ, khoảng hiệu lực và điều khoản chuyển tiếp cần thiết để trả lời câu hỏi lịch sử.

Thứ hai, nghiên cứu pipeline retrieval kết hợp exact-reference, BM25, dense retrieval, weighted RRF, temporal eligibility, typed graph expansion, cross-encoder reranking và evidence-set selection. Mục tiêu retrieval không dừng ở việc lấy một đoạn văn gần nghĩa nhất mà phải thu hồi được tập bằng chứng đầy đủ, đúng phiên bản và đúng vai trò pháp lý đối với từng loại câu hỏi.

Thứ ba, fine-tune một bi-encoder retriever bằng contrastive learning. Dữ liệu huấn luyện gồm các cặp query–`retrieval_unit` và bốn loại hard negative: semantic negative gần nghĩa nhưng sai vấn đề; structural negative ở Điều/Khoản/Điểm lân cận nhưng sai phạm vi; relational negative gần trong graph nhưng không thuộc đường căn cứ hợp lệ; temporal negative là phiên bản cũ hoặc tương lai của cùng quy phạm. Truy vấn tổng hợp chỉ được sinh từ train split sau khi khóa split và không được đưa vào benchmark gold.

Thứ tư, xây dựng benchmark temporal–inter-document để đánh giá riêng từng tầng của hệ thống. Việc đánh giá bao gồm độ chính xác của query compiler và temporal eligibility, Recall/MRR/nDCG của retrieval, khả năng lấy đủ evidence set, độ đúng phiên bản, độ đầy đủ đường quan hệ, độ đúng câu trả lời, unsupported claim rate, citation correctness, khả năng abstain và chi phí vận hành. Phạm vi thực nghiệm giữ nguyên ba hệ thống chính B0/C1/P1, 12 cấu hình ablation/diagnostic và 6 phép thử perturbation đã quy định trong đề cương.

Ba câu hỏi nghiên cứu chính tương ứng là: C1 có cải thiện khả năng lấy đúng và đủ bằng chứng so với B0 nhờ cấu trúc–graph–thời gian hay không; P1 có cải thiện retrieval so với C1 nhờ fine-tuning bằng typed hard negatives hay không; và claim-bound generation, canonical citation cùng verification có giảm claim không được hỗ trợ hoặc citation sai phiên bản hay không. Các câu hỏi này giúp tách đóng góp của dữ liệu, retrieval và generation thay vì chỉ báo cáo một điểm end-to-end chung.

## 3. Xác định bài toán

Đầu vào của hệ thống là câu hỏi pháp luật lao động bằng tiếng Việt `q`, thời điểm pháp lý cần xem xét `t` (`legal_as_of`) hoặc một khoảng thời gian pháp lý, tập dữ kiện vụ việc `c` (`case_facts`), corpus pháp luật `D` và graph cấu trúc–liên văn bản–thời gian `G`. Đầu ra gồm câu trả lời `A`, tập bằng chứng `E`, đường provenance `P` và trạng thái xử lý `S`:

$$
F_{\theta}(q,t,c,D,G) \rightarrow (A,E,P,S)
$$

Trong đó, `D` chứa văn bản gốc, metadata và source span; `G` chứa cây cấu trúc, `provision_identity`, `provision_version`, legislative Action và typed relation; `E` là các retrieval units thực sự hỗ trợ câu trả lời; `P` mô tả đường liên kết từ claim đến quy phạm và nguồn pháp lý; `S` nhận một trong bốn giá trị `ANSWERED`, `INSUFFICIENT_EVIDENCE`, `NEED_TIME_CLARIFICATION` hoặc `NEED_CASE_FACT_CLARIFICATION`. `reason_code` được trả thêm khi cần giải thích nguyên nhân thiếu căn cứ, chẳng hạn xung đột nguồn, hiệu lực chưa được kiểm chứng, điều khoản chuyển tiếp chưa được hỗ trợ hoặc corpus chưa bao phủ thời điểm được hỏi.

Một kết quả đúng phải thỏa đồng thời năm yêu cầu. Bằng chứng phải liên quan trực tiếp đến vấn đề được hỏi; phải được chọn ở đúng cấp Điều/Khoản/Điểm và giữ đủ ngữ cảnh cấu trúc; phải bao gồm các quy phạm dẫn chiếu, định nghĩa, hướng dẫn hoặc chuyển tiếp bắt buộc; phiên bản phải đủ điều kiện áp dụng tại thời điểm và theo dữ kiện vụ việc; mọi claim và citation phải truy ngược được đến evidence, source span và artifact chính thức. Nếu thiếu thời điểm pháp lý, hệ thống không được tự chọn luật hiện hành mà phải yêu cầu làm rõ. Nếu việc áp dụng phụ thuộc dữ kiện như ngày giao kết, ngày xảy ra sự kiện hoặc ngày nộp hồ sơ mà câu hỏi chưa cung cấp, hệ thống phải yêu cầu bổ sung `case_facts`. Nếu interval còn `UNKNOWN/CONFLICT` hoặc evidence chưa đủ, hệ thống phải abstain.

Bài toán tổng quát được chia thành bốn bài toán thành phần liên kết với nhau. Pha xây dựng corpus phải nhận diện đúng văn bản, tách cây cấu trúc, dựng version, khoảng hiệu lực, Action, relation và provenance. Pha retrieval phải lọc tập version đủ điều kiện trước khi chấm điểm, kết hợp sparse và dense retrieval, mở rộng graph có kiểm soát rồi chọn một evidence set đủ vai trò. Pha fine-tuning phải giúp retriever phân biệt các unit rất gần nhau nhưng sai cấu trúc, quan hệ hoặc thời gian mà không tạo false negative. Pha sinh và kiểm chứng phải buộc mỗi claim chọn đúng `evidence_ids`, render citation từ corpus thay vì để model tự viết, rồi loại hoặc sửa một lần những claim không được bằng chứng hỗ trợ.

Để kiểm chứng đóng góp, đề tài sử dụng đúng ba hệ thống. B0 là flat hybrid RAG baseline, dùng exact-reference, BM25, BGE-M3 chưa fine-tune và RRF trên đơn vị cấp Điều; B0 không dùng temporal eligibility, cấu trúc dưới Điều hoặc graph expansion. C1 dùng provision versions, temporal hard filter, structural context, typed graph expansion và evidence-set selection nhưng vẫn dùng dense retriever chưa fine-tune. P1 giữ nguyên toàn bộ C1 và chỉ thay dense retriever bằng bi-encoder đã fine-tune với typed hard negatives. Ba hệ thống dùng chung corpus snapshot, query/test set, fusion, candidate/context budget, cross-encoder reranker và generator. Vì vậy, chênh lệch `B0 → C1` phản ánh đóng góp của legal-aware retrieval stack, còn chênh lệch `C1 → P1` phản ánh riêng đóng góp của retriever adaptation.

Reranker và generator không được fine-tune riêng cho P1. B0 phải dùng exhaustive structure-blind windows để phủ hết Điều dài, tránh tạo một baseline yếu do truncation. Chỉ các edge `VERIFIED` mới được duyệt trong graph; endpoint sau graph expansion phải được kiểm tra lại eligibility. Những ràng buộc này giúp kết quả thực nghiệm phản ánh đúng cơ chế đang được nghiên cứu thay vì lợi thế do thay đổi đồng thời nhiều thành phần.

## 4. Flow xử lý khái quát

Hệ thống gồm hai pha nối tiếp: pha offline xây dựng nền dữ liệu và pha online tiếp nhận câu hỏi, truy xuất bằng chứng rồi sinh câu trả lời. Flow khái quát của phương pháp đầy đủ C1/P1 được mô tả như sau:

```mermaid
flowchart TD
    subgraph OFF["Pha offline"]
        S["VBPL + Công báo + Bộ Pháp điển"] --> A["Raw artifact + URL + locator + checksum"]
        A --> SA["Source assertions: giữ raw + normalized value"]
        SA --> I["Giải quyết document identity"]
        I --> ST["Tách cây Điều/Khoản/Điểm"]
        ST --> CG["Candidate Action/relation + source span"]
        CG --> RC["Reconcile + adjudication"]
        RC --> VR["Reconstruct version + interval + condition"]
        VR --> QG{"Quality gate"}
        QG -->|"VERIFIED"| FS["Frozen corpus snapshot"]
        QG -->|"UNKNOWN/CONFLICT"| MR["Thẩm tra hoặc loại khỏi normative gold"]
        FS --> RU["Retrieval units + BM25/dense index + graph"]
        FS --> SP["Khóa version/action family split"]
        SP --> TR["Train-only pool + synthetic + hard negatives"]
        SP --> BE["Dev + sealed benchmark gold"]
        TR --> FT["Contrastive fine-tuning cho P1"]
        FT --> RU
    end

    subgraph ON["Pha online C1/P1"]
        Q["Question + legal time + case facts"] --> QC["Query compiler"]
        QC --> TE["Temporal eligibility"]
        TE --> EX["Exact-reference"]
        TE --> BM["BM25"]
        TE --> DE["Dense retrieval"]
        EX --> RRF["Weighted RRF"]
        BM --> RRF
        DE --> RRF
        RRF --> GE["Typed graph expansion"]
        GE --> RR["Fixed cross-encoder reranker"]
        RR --> ES["Evidence-set selector"]
        ES --> EP["EvidencePacketInternal"]
        EP --> GC["System-specific GeneratorContext"]
        GC --> GEN["Claim-bound generator"]
        GEN --> CR["Canonical citation renderer"]
        CR --> VE["Deterministic + semantic verifier"]
        VE --> OUT["Answer + evidence + citations + path + status"]
    end

    RU --> TE
```

**Hướng xử lý nguồn pháp lý chính thức gồm mười bước có gate rõ ràng:**

| Bước | Cách xử lý | Điều kiện đầu ra |
|---|---|---|
| 1. Khóa acquisition cutoff | Chốt `snapshot_cutoff`, tải artifact từ ba nguồn, lưu HTTP metadata, kích thước và SHA-256 | Artifact lỗi/thiếu được quarantine; raw cũ không bị ghi đè |
| 2. Trích source assertions | Trích riêng metadata của từng nguồn, chuẩn hóa ngày, số/ký hiệu, loại và cơ quan nhưng vẫn giữ giá trị raw | Mọi giá trị normalized truy ngược được đến `artifact_id` và locator |
| 3. Giải quyết identity | Ghép alias từ VBPL, Công báo, Pháp điển và dataset ngoài về `document_id` | Match chưa chắc giữ `CANDIDATE`; không merge chỉ vì trùng tiêu đề |
| 4. Phân tích cấu trúc | Tách Phần/Chương/Mục/Điều/Khoản/Điểm, bảng và phụ lục; fallback HTML/DOC → PDF/OCR khi cần | Kiểm tra parent, thứ tự, nhãn khuyết/trùng và Điều có hậu tố |
| 5. Tạo graph candidates | Trích candidate Action/relation, asserting provision, target và affected span | Thiếu source span thì không được nâng thành `VERIFIED` |
| 6. Tái dựng version | Chỉ áp dụng Action đã kiểm chứng để tạo/chấm dứt version, interval và temporal condition | Không có hai version cùng identity đồng thời eligible nếu thiếu căn cứ |
| 7. Đối soát | So bản gốc, Công báo, VBHN và Pháp điển; ghi `adjudication` khi nguồn mâu thuẫn | `UNKNOWN/CONFLICT` không thành `OPEN_ENDED` và không đi vào gold |
| 8. Đóng và khóa snapshot | Chạy legal-effect/delegation closure, gán scope ở cấp provision và giải quyết quality gate | Chỉ snapshot bất biến đã đạt gate mới sinh derived artifacts |
| 9. Tạo dữ liệu dẫn xuất | Sinh retrieval units, BM25/dense index và adjacency graph cho B0/C1/P1 | Mọi artifact ghi `snapshot_id`, config hash và code revision |
| 10. Khóa split, train và benchmark | Group-split theo version/action family; seal test trước model selection | Synthetic chỉ vào train; gold gán nhãn độc lập và kiểm tra leakage |

**Dataset thứ cấp đi qua các nhánh xử lý riêng, không được nhập thẳng vào normative corpus:**

| Nhánh | Chuỗi xử lý | Đầu ra được phép |
|---|---|---|
| Bootstrap catalog | Dataset ngoài → đọc native metadata/relations → tạo candidate → entity-link về `document_id`/`provision_identity` → kiểm chứng lại trên nguồn chính thức | Candidate selection và `external_alias`; chỉ entity qua gate mới vào snapshot |
| Query seed/identity-level training | DRILL, ALQAC hoặc câu hỏi có sẵn → kiểm tra license/overlap → entity linking → xác minh mức nhãn → gán `IDENTITY_AUX` khi chưa đủ căn cứ version | Query seed, external baseline hoặc auxiliary training; không tự tạo temporal label |
| Verifier warm-start | ViLegalNLI → deduplicate → group-split theo `context` → kiểm tra leakage → warm-start | Chỉ checkpoint phụ trợ cho semantic verifier; không tạo citation/time gold |
| Synthetic và hard negatives | Khóa family split trước → chỉ sinh từ train families → kiểm tra span, thời gian, duplicate và false negative → gắn source/rule/quality status | `SYNTHETIC_UNIT` và typed-negative pool cho P1; không đi vào dev/test/gold |
| External evaluation | VLQA, VMTEB hoặc dataset đủ điều kiện → xác minh schema/license/mapping → chạy tách khỏi main benchmark | Bảng external results riêng; không thay kết luận B0/C1/P1 trên benchmark của đề tài |

Khi cập nhật dữ liệu, pipeline so sánh checksum và identity để chỉ tái xử lý artifact cùng subgraph bị ảnh hưởng. Mỗi lần cập nhật tạo snapshot và run manifest mới; raw cũ, assertions và audit trail được giữ lại để truy vết hoặc rollback, không sửa đè lịch sử.

Điểm kiểm soát cốt lõi của pha offline là không đồng nhất “đã tải”, “đã chuẩn hóa”, “đã tạo candidate” và “đã đủ điều kiện pháp lý”. Hoàn tất acquisition chưa có nghĩa corpus đã đạt closure; entity linking từ dataset ngoài cũng không thay thế đối soát nguồn chính thức. Chỉ sau khi khóa snapshot và version/action family split, pipeline mới tạo training pool, benchmark và index. Cách xử lý này ngăn candidate lọt vào gold, ngăn synthetic/test leakage và bảo đảm mọi kết quả B0/C1/P1 dùng cùng một trạng thái dữ liệu có thể tái lập.

Ở pha online, query compiler tách intent, `legal_as_of` hoặc `legal_interval`, các tham chiếu văn bản và `case_facts`. Đối với C1/P1, temporal eligibility lọc cứng các version trước mọi BM25 hoặc dense scoring. Exact-reference, BM25 và dense retrieval chạy trên tập đủ điều kiện rồi được hợp nhất bằng weighted RRF với tỷ lệ khởi tạo `w_exact:w_dense:w_BM25 = 3:2:1`. Typed graph expansion chỉ duyệt edge đã kiểm chứng và kiểm tra lại hiệu lực ở mỗi endpoint. Fixed cross-encoder reranker xếp hạng candidate, sau đó evidence-set selector chọn tập căn cứ đủ vai trò trong giới hạn context.

`EvidencePacketInternal` là nguồn dữ liệu chung cho audit, citation renderer, verifier và evaluation. Generator chỉ nhận phần context mà hệ thống tương ứng được phép sử dụng và tạo các claim gắn với `evidence_ids`; model không tự viết số hiệu hoặc locator. Citation renderer lấy thông tin chuẩn từ corpus. Deterministic verifier kiểm tra ID, số, ngày, locator, version và path; semantic verifier hỗ trợ đánh giá claim–evidence support. Nếu claim vẫn không đạt sau tối đa một lần sửa với cùng evidence, claim phải bị loại hoặc hệ thống trả `INSUFFICIENT_EVIDENCE`.

B0 chạy một nhánh đối chứng riêng trên Article versions, không dùng temporal filter, graph, evidence roles hoặc metadata thời gian trong retrieval/generator. B0 vẫn giữ mapping nội bộ đến version và source span để audit và chấm điểm, nhưng mapping này không được làm rò rỉ tín hiệu legal-aware vào baseline.

Tại thời điểm chuẩn bị tài liệu, repository đã có các entry point cho phần lớn pipeline offline từ thu thập, parsing, relation/Action processing đến temporal reconciliation và logical retrieval-unit construction. Các package online `indexing`, `retrieval`, `generation`, `evaluation` và `api` vẫn là phần kiến trúc đích chưa có implementation vận hành tương ứng. Vì vậy, flow trên mô tả đầy đủ hệ thống cần hoàn thành, không phải tuyên bố toàn bộ hệ thống đã chạy end-to-end.

## 5. Dự kiến đầu ra

Đầu ra thứ nhất là bộ dữ liệu nguồn có provenance, gồm manifest nguồn chính thức, raw artifact bất biến, URL, thời điểm tải, revision nếu có, locator, checksum và trạng thái xử lý. Mục tiêu của lớp này là chứng minh mỗi thông tin trong corpus được lấy từ đâu và có thể phát hiện khi nguồn thay đổi. Việc phân phối lại raw file phụ thuộc điều khoản sử dụng của từng nguồn; nếu không được phép, nhóm chỉ công bố manifest, mã thu thập/chuyển đổi và định danh nguồn cần thiết để tái lập.

Đầu ra thứ hai là frozen corpus snapshot đã chuẩn hóa. Snapshot gồm document identity, cây `provision_identity`, các `provision_version`, `effectivity_interval`, `temporal_condition`, legislative Action, typed relation, assertion, adjudication và provenance. Mỗi snapshot phải có `snapshot_cutoff`, schema version, code revision và data hash. Dữ liệu `UNKNOWN`, `CONFLICT`, candidate hoặc bootstrap vẫn được giữ để audit nhưng không được trình bày như normative evidence hoặc benchmark gold.

Đầu ra thứ ba là các artifact phục vụ retrieval và huấn luyện: retrieval units có cấu trúc, BM25 index, dense index, adjacency graph, query–positive pairs, typed hard-negative pools và checkpoint P1. B0, C1 và P1 phải có config và run manifest riêng nhưng sử dụng chung các thành phần đã khóa theo protocol. Mỗi model/index cần ghi revision, seed, data hash, index hash, cấu hình tokenizer, context budget và chi phí chạy để có thể tái lập kết quả.

Đầu ra thứ tư là benchmark hỏi đáp tiếng Việt có yếu tố thời gian và liên văn bản. Mỗi mẫu lưu câu hỏi, thời điểm hoặc khoảng thời gian pháp lý, dữ kiện vụ việc, gold evidence set, đường quan hệ, gold status và reason code khi cần. Train/dev/test được chia theo version/action family để tránh leakage. Test được khóa trước khi sinh truy vấn tổng hợp hoặc mining hard negative. Các mẫu temporal/inter-document được hai thành viên gán nhãn độc lập và GVHD phân xử bất đồng theo protocol của đề cương.

Đầu ra thứ năm là prototype hỏi đáp có hợp đồng đầu ra gồm `answer`, `evidence[]`, `citations[]`, `evidence_path[]`, `legal_as_of`, `status` và `reason_code` khi `status=INSUFFICIENT_EVIDENCE`. Citation phải tồn tại trong evidence packet, đúng số hiệu và Điều/Khoản/Điểm, đồng thời đúng version theo loại câu hỏi. Khi thiếu mốc thời gian, thiếu dữ kiện hoặc thiếu căn cứ, prototype phải yêu cầu làm rõ hoặc abstain thay vì sử dụng kiến thức tham số để điền khoảng trống.

Đầu ra thứ sáu là bộ kết quả thực nghiệm và báo cáo nghiên cứu. Báo cáo gồm so sánh B0/C1/P1, 12 ablation/diagnostic, 6 perturbation tests, kết quả oracle-evidence và end-to-end, confidence interval, annotation agreement, error analysis và failure taxonomy. Các metric phải tách lỗi query compiler, eligibility, retrieval, graph, evidence selection, generation, citation và verification; không dùng một chỉ số bề mặt duy nhất để tuyên bố toàn hệ thống tốt hơn.

Sản phẩm cuối của TLCN vì vậy không chỉ là phần mềm demo mà là một gói nghiên cứu có dữ liệu được truy vết, protocol có thể tái lập, baseline và phương pháp chính có thể so sánh, benchmark có quality gate, prototype có cơ chế an toàn và báo cáo nêu rõ giới hạn. Kết quả chỉ có giá trị trong phạm vi snapshot và nguồn đã công bố, không được diễn giải thành bảo đảm tư vấn pháp lý đầy đủ.

## 6. Định hướng nhiệm vụ: TLCN → NCKH → KLTN

Nhóm lựa chọn định hướng liên tục **TLCN → NCKH → KLTN (Khóa luận tốt nghiệp)**. Ba giai đoạn sử dụng chung một câu hỏi nghiên cứu, corpus, benchmark, code và protocol; kết quả của giai đoạn trước trở thành đầu vào đã được kiểm chứng cho giai đoạn sau. Đây không phải ba đề tài tách rời và cũng không phải phương án chuyển các hạng mục khó của TLCN sang giai đoạn tiếp theo.

Trong giai đoạn TLCN, nhóm giữ nguyên phạm vi đề cương đã nộp: tám nhóm nội dung pháp luật, ba hệ thống B0/C1/P1, contrastive fine-tuning, benchmark đa tầng, 12 ablation/diagnostic và 6 phép thử perturbation. Mục tiêu của 15 tuần là hoàn thành một nghiên cứu có thể kiểm chứng từ frozen snapshot đến prototype và báo cáo kết quả. Kế hoạch dự kiến gồm: tuần 1–2 khóa protocol, hoàn thiện đối soát và snapshot/split; tuần 3 pilot model/config và dựng B0; tuần 4–6 hoàn thiện C1; tuần 7–9 tạo training data và huấn luyện P1; tuần 10–11 hoàn thiện generation, citation và verification; tuần 12–14 chạy so sánh chính, ablation, perturbation và phân tích lỗi; tuần 15 hoàn thiện báo cáo, slide, demo và artifact manifest. Rủi ro tiến độ lớn nhất là legal-effect/delegation closure, khối lượng thẩm tra thủ công và chi phí chạy nhiều seed. Nhóm kiểm tra tiến độ ở cuối tuần 6 và tuần 8; nếu cần thay đổi phạm vi thì phải có quyết định rõ ràng của GVHD, không tự cắt ngầm trong code hoặc báo cáo.

Trong giai đoạn NCKH, nhóm sẽ chọn một đóng góp có kết quả thực nghiệm rõ nhất từ TLCN để phát triển thành công bố khoa học. Hướng ưu tiên có thể là constraint-first temporal legal retrieval, typed hard negatives cho retriever, evidence-set retrieval có verified path hoặc claim-bound canonical citation. Hướng cụ thể chỉ được chọn sau khi có sealed-test result, confidence interval, ablation và error analysis; nhóm không chọn sẵn một kết luận rồi điều chỉnh thí nghiệm để phù hợp. Đầu ra dự kiến là bản thảo bài báo, gói tái lập, benchmark/model card có thể công bố theo license và phân tích sâu hơn trên nhóm lỗi liên quan. Việc nộp hoặc công bố bài báo là mục tiêu nghiên cứu, không được trình bày như kết quả đã được bảo đảm.

Trong giai đoạn KLTN, nhóm kế thừa phương pháp và artifact ổn định từ TLCN/NCKH để hoàn thiện hệ thống ở mức vận hành. Phần việc dự kiến gồm tự động hóa cập nhật snapshot mà không ghi đè dữ liệu cũ, hoàn thiện indexing/retrieval/generation/API/UI, tối ưu latency và tài nguyên, quản lý model/data/index version, giám sát provenance, thiết kế quy trình phản hồi khi nguồn thay đổi và đánh giá với người dùng hoặc chuyên gia nếu được phê duyệt. KLTN có thể mở rộng độ bao phủ hoặc quy mô đánh giá, nhưng mọi mở rộng phải giữ nguyên nguyên tắc không biến dữ liệu chưa kiểm chứng thành căn cứ và không để dữ liệu test rò rỉ vào training.

Chuỗi artifact được kế thừa theo nguyên tắc: TLCN tạo snapshot, benchmark, B0/C1/P1, prototype và kết quả kiểm chứng; NCKH cô đọng đóng góp có bằng chứng thành công bố và phản biện khoa học; KLTN sử dụng code, dữ liệu, protocol và phản hồi đó để xây dựng một hệ thống hoàn thiện hơn. Mỗi giai đoạn tạo snapshot và run manifest mới thay vì ghi đè artifact cũ, nhờ đó kết quả có thể truy vết và so sánh qua thời gian.

Định hướng này phù hợp vì vừa bảo đảm TLCN có một bài toán nghiên cứu độc lập và đầy đủ, vừa tạo nền tảng cho NCKH mà không phải xây lại dữ liệu, đồng thời cung cấp cơ sở kỹ thuật đã được kiểm chứng để phát triển thành KLTN. Giá trị dài hạn của đề tài nằm ở sự liên tục giữa dữ liệu pháp lý có provenance, phương pháp retrieval có thể quy trách nhiệm, kết quả khoa học có thể tái lập và một prototype an toàn có thể tiếp tục hoàn thiện.
