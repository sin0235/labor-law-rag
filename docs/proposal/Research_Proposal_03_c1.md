[Mục lục proposal](Research_Proposal.md)

## 2.3. C1 — RAG có cấu trúc, liên văn bản và thời gian

### 2.3.1. Ý tưởng

Trong `NORMATIVE_QA`, C1 nhận corpus provision versions, index và typed graph được chuẩn bị từ quy trình chung ở mục 2.1. Phương pháp thay đơn vị cấp Điều của B0 bằng **provision versions**, giữ ngữ cảnh cấu trúc và sử dụng điều kiện thời gian trước scoring. Từ các ứng viên truy xuất ban đầu, đồ thị có kiểu được dùng để bổ sung căn cứ liên văn bản. Kết quả cuối được lựa chọn thành một tập bằng chứng phục vụ từng vấn đề trong câu hỏi.

Dense retriever của C1 vẫn là BGE-M3 chưa fine-tune. Ở luồng normative, khác biệt B0–C1 phản ánh tác động của cả nhóm cơ chế cấu trúc–graph–temporal và chọn tập bằng chứng; đóng góp riêng của từng cơ chế cần được xác định qua ablation.

### 2.3.2. Sơ đồ phương pháp normative

```mermaid
flowchart TD
    Q["Câu hỏi, thời gian pháp lý và case facts"]
    P["QueryPlan ứng viên: issues, thời gian, dữ kiện và tham chiếu"]
    Z["Lookup rule, coverage, blocker và xác lập yêu cầu bằng chứng có nguồn"]
    E["Gate bằng chứng theo loại, issue, vai trò và thời gian"]
    H["Yêu cầu làm rõ hoặc báo thiếu căn cứ"]
    U["Corpus/index C1 từ mục 2.1: provision versions kèm structural context"]
    X["Exact-reference"]
    B["BM25"]
    D["Dense BGE-M3 chưa fine-tune"]
    F["Weighted RRF"]
    V["Typed graph đã xác minh từ mục 2.1"]
    T["Typed graph expansion — tổng B_pre=100"]
    R["Reranker cố định"]
    S["Selector quay lui có giới hạn; kiểm đủ và token trên context thực"]
    G["Generator cố định, citation renderer và verifier"]
    A["Câu trả lời, bằng chứng, evidence path và trạng thái"]

    Q --> P --> Z --> E
    E -->|"Thiếu thông tin quyết định"| H
    E --> X
    E --> B
    E --> D
    U --> X
    U --> B
    U --> D
    X --> F
    B --> F
    D --> F
    V --> T
    F --> T --> R --> S
    S -->|"Thiếu căn cứ bắt buộc"| H
    S -->|"Đủ căn cứ"| G --> A
    H --> A
```

### 2.3.3. Quy trình xử lý

**Bước 1 — Xác định vấn đề và yêu cầu bằng chứng.** Query compiler phân tích intent, thời gian pháp lý, case facts và tham chiếu được nêu trong câu hỏi. Mỗi vấn đề có `issue_id`, mốc áp dụng và các dữ kiện liên quan. Một câu hỏi có nhiều nghĩa vụ hoặc sự kiện không bị ép về một mốc duy nhất. Thiếu/mâu thuẫn thời gian hoặc tình tiết ảnh hưởng đáp án, hoặc chưa chọn được một mode thời gian cho lượt hỏi, thì yêu cầu làm rõ theo mục 1.2.3.e.

QueryPlan lưu cho mỗi issue: phần câu hỏi tương ứng, intent, thời điểm/khoảng đã resolve, `case_fact_ids`, tham chiếu ứng viên và các yêu cầu bằng chứng được hoàn thiện qua lookup. Mỗi yêu cầu mô tả nội dung cần chứng minh, vai trò, nguồn xác lập yêu cầu, dependency phải cùng hiện diện và nhánh căn cứ thay thế đã xác minh. Yêu cầu được tạo từ quy tắc áp dụng và quan hệ có nguồn trong snapshot; compiler chỉ nhận diện vấn đề ứng viên, không lấy kiến thức mô hình hoặc gold để tự xác nhận danh sách căn cứ đầy đủ. Khi chưa ánh xạ được issue vào phạm vi yêu cầu đã kiểm chứng, hệ thống ghi giới hạn và không gán `ANSWERED` cho issue đó. Đây là điều kiện đầy đủ trong coverage công bố, không phải chứng minh đã xét mọi quy định ngoài snapshot.

Để biết tình tiết nào cần làm rõ, hệ thống có thể tra cứu quy tắc hoặc nguồn ứng viên trong phạm vi domain trước khi đủ điều kiện trả lời. Đây là bước tìm thông tin phục vụ xác minh, tách khỏi normative retrieval: ứng viên chưa đủ căn cứ không được chuyển sang generator để kết luận pháp lý. Quy tắc áp dụng phải có source span, trạng thái xác minh, phạm vi thời gian và danh sách dữ kiện cần kiểm; compiler không tự tạo quy tắc hoặc xác nhận hiệu lực từ kiến thức của mô hình. Thiếu tình tiết có thể bổ sung dẫn đến yêu cầu làm rõ; thiếu nguồn xác minh dẫn đến `INSUFFICIENT_EVIDENCE`.

Lookup dùng ánh xạ rule–identity/version–loại vấn đề và tham chiếu đã resolve; tìm nội dung chỉ đề xuất thêm rule ứng viên. Với entity đang xét, runtime kiểm các rule có thể tác động tới issue và blocker đi kèm trong coverage; nhánh được loại khỏi quyết định phải có căn cứ về phạm vi hoặc điều kiện không thỏa. Xác minh từng rule và kiểm đủ nhánh là hai kết quả riêng: cutoff tìm kiếm không được coi là đã kiểm hết nhánh. Thiếu nguồn hoặc rule liên quan chưa xác minh giữ applicability `UNKNOWN` với lý do nguồn; chưa đọc đủ do giới hạn lookup giữ `UNKNOWN` với `LOOKUP_BUDGET_EXHAUSTED`. Hai trường hợp không sửa nhãn nguồn đã lưu và không mặc định áp dụng theo interval. Các issue độc lập tiếp tục được xử lý; trạng thái chung theo quy ước mục 1.2.3.e và giữ phần đã giải quyết.

**Bước 2 — Xác định tập bằng chứng được phép dùng trước truy xuất.** Với provision làm căn cứ áp dụng cho tình huống, C1 tính $Eligible(v,t,c)$ theo định nghĩa và bảng logic ở mục 1.2.3.b. $v$ là phiên bản ứng viên; $t$ và các dữ kiện trong $c$ được lấy cho từng issue từ QueryPlan. Chỉ quyết định `TRUE` được đưa vào normative retrieval. Khi hợp các tập, phiên bản được giữ nếu có ít nhất một issue cho kết quả `TRUE`, đồng thời lưu đúng ánh xạ phiên bản–issue–vai trò.

Hiệu lực thông thường được kiểm tra theo khoảng $[valid\_from,valid\_to)$: `valid_from` là ngày bắt đầu được tính vào khoảng, `valid_to` là ngày kết thúc không được tính vào khoảng. Khi cả hai biên đã biết, điều kiện thời gian là $valid\_from\le t<valid\_to$. Biên kết thúc $+\infty$ chỉ được dùng khi có chứng cứ open-ended đã xác minh; giá trị ngày rỗng trong dữ liệu không tự mang nghĩa này. Nếu thiếu biên, runtime chỉ có thể dùng phạm vi hữu hạn đã được chứng minh dưới đây hoặc quy tắc chuyển tiếp có căn cứ; thiếu chứng cứ cần thiết vẫn giữ applicability `UNKNOWN`.

Mọi quyết định chỉ có giá trị trong phạm vi thời gian và coverage nguồn đã công bố của snapshot, không vượt `snapshot_cutoff`. Khi nguồn và đối soát các tác động liên quan chứng minh version có hiệu lực trong đoạn hữu hạn $[a,b)$, hệ thống lưu riêng đoạn đã kiểm chứng, version, source span, căn cứ đối soát và các điều kiện giới hạn. Với $a\le t<b$, đoạn này có thể thỏa thành phần thời gian dù ngày kết thúc pháp lý chưa biết; runtime vẫn kiểm điều kiện tình huống, chuyển tiếp và blocker trước khi kết luận $Applicability=\texttt{TRUE}$. Danh mục đã tải, ngày tải hoặc việc chưa tìm thấy lệnh bãi bỏ không đủ để xác lập đoạn đã kiểm chứng. Không gán $b$ thành ngày hết hiệu lực, không đổi ngày kết thúc chưa biết thành $+\infty$; ngoài đoạn đó giữ `UNKNOWN` nếu không có chứng cứ độc lập cho `TRUE` hoặc `FALSE`. Đánh giá tách nguyên nhân bị chặn do thời gian, nguồn, tình tiết và chuyển tiếp.

Với chuyển tiếp, hệ thống dùng quy tắc đã xác minh cùng case facts để chọn phiên bản. Kết quả ngoài khoảng hiệu lực thông thường chưa đủ để loại phiên bản cũ nếu quy tắc chuyển tiếp vẫn bảo lưu việc áp dụng cho tình huống đó. $Applicability$ chỉ kết luận `FALSE` sau khi xét các nhánh liên quan.

Đối với `CHANGE_HISTORY`, tập ứng viên gồm các phiên bản và quan hệ liên quan đến `legal_interval`, cùng Action giải thích sự thay đổi. Căn cứ lịch sử không bị buộc phải còn áp dụng tại ngày cuối khoảng, nhưng nội dung, thời gian liên quan và đường thay đổi dùng để kết luận vẫn phải có chứng cứ đã xác minh. Phần lịch sử chưa dựng đủ được trình bày là thiếu coverage.

Nhánh lịch sử dùng điều kiện riêng: nội dung/lineage đã xác minh, version có khoảng đã kiểm chứng giao với $I_q$ hoặc Action có mốc thay đổi trong khoảng; endpoint ngoài khoảng chỉ được giữ để giải thích sự kiện đó. Path nối Action với version được tạo, thay đổi hoặc kết thúc; chỉ yêu cầu endpoint trước/sau tồn tại tương ứng loại thao tác. Mốc hoặc mắt xích cần thiết chưa rõ tạo thiếu coverage cho issue lịch sử, không tắt toàn bộ gate. Ngày của Action giải thích chuyển tiếp được giữ theo vai trò căn cứ; không buộc nguồn giải thích phải là phiên bản áp dụng thông thường tại ngày hỏi.

Gate được tính theo entity–issue–vai trò, không áp công thức dành cho provision lên mọi loại bằng chứng:

| Loại và vai trò bằng chứng | Điều kiện cho phép sử dụng |
|---|---|
| Provision để kết luận áp dụng cho tình huống | $Eligible(v,t,c)=\texttt{TRUE}$ cho đúng issue |
| Version để mô tả lịch sử | Identity/nội dung/lineage đã xác minh; có thời gian giao khoảng hỏi hoặc là endpoint cần thiết của sự kiện trong khoảng, với căn cứ thời gian tương ứng |
| Action để chứng minh thay đổi hoặc chuyển tiếp | Loại thao tác, target, span và liên kết cần thiết đã xác minh; ngày/điều kiện tác động đủ cho nhận định đang chứng minh |
| Relation để nối các căn cứ | Loại, chiều, endpoint và source span đã xác minh; thỏa thời gian/điều kiện theo vai trò của quan hệ và gate của endpoint theo vai trò được dùng |
| Ancestor/chapeau làm context của unit | Span và quan hệ cha–con đã xác minh, tương thích phiên bản; nếu dùng để kết luận pháp lý độc lập thì chịu gate provision tương ứng |

Mỗi quyết định giữ căn cứ, blocker và kết quả `TRUE`/`FALSE`/`UNKNOWN`. Chỉ `TRUE` cho vai trò đang xét mới được vào tập bằng chứng. Cùng ánh xạ này được kiểm trước scoring, khi thêm node/cạnh qua graph và khi gắn evidence vào claim; `UNKNOWN` chặn vai trò/issue tương ứng. Tra cứu ứng viên để xác minh ở bước 1 không cấp quyền đưa chúng vào bằng chứng. Nguồn lịch sử hoặc Action không bị ép qua gate áp dụng hiện tại, nhưng cũng không được bỏ qua xác minh nguồn, thời gian và liên kết cần thiết.

Một unit cha chứa nguyên văn phần con có biên thời gian chưa rõ hoặc chuỗi chuyển tiếp chưa giải quyết không được dùng để đi vòng qua `UNKNOWN` của phần con. Temporal owner đối chiếu quan hệ ancestor theo đường cấu trúc, cùng artifact/checksum nội dung nguồn và phần text thực sự bị chứa; parent đang `TRUE` được giữ `UNKNOWN/UNRESOLVED_CONTAINED_PROVISION` cho issue chịu ảnh hưởng. Không lan blocker từ sibling, version lịch sử `FALSE`, artifact khác hoặc text không nằm trong parent.

**Bước 3 — Truy xuất ở cấp quy phạm.** Khoản và Điểm được biểu diễn thành unit độc lập, kèm tiêu đề và đường cấu trúc của các cấp cha. Điều không có đơn vị con được giữ ở cấp Điều. Unit dài được chia thành cửa sổ rồi gộp về logical unit trước fusion.

Ngữ cảnh cấu trúc còn phải giữ phần dẫn nhập quy định chủ thể hoặc điều kiện chung (`chapeau`) khi đơn vị con phụ thuộc vào nó; đường tiêu đề không thay thế phần nội dung này. Các span được ghép phải truy ngược tới nguồn và tương thích phiên bản, không ghép một Điểm với phần cha ở giai đoạn khác. Việc giữ đủ điều kiện/ngoại lệ được đánh giá trên bằng chứng cần thiết, không chỉ trên độ đầy đủ của cây cấu trúc.

Exact-reference, BM25 và dense áp dụng tập được phép dùng theo loại–issue–vai trò ở bước 2 trước scoring. Không lấy top-k toàn corpus rồi mới loại phiên bản sai, vì ứng viên đúng có thể đã bị đẩy khỏi tập được giữ. Ba danh sách được hợp nhất bằng cùng weighted RRF của B0.

**Bước 4 — Bổ sung căn cứ qua đồ thị có kiểu.** Graph expansion bắt đầu từ seed và tham chiếu đã resolve. Loại cạnh được duyệt phụ thuộc vào intent và vai trò bằng chứng còn thiếu. Chỉ quan hệ `VERIFIED` có source span và endpoint xác định được mới được dùng làm đường căn cứ; điều kiện thời gian hoặc applicability cần thiết được kiểm tra tại từng bước.

Một hop là cấu hình khởi tạo; hop thứ hai được dùng khi cần hoàn thành chuỗi căn cứ trực tiếp hoặc bổ sung vai trò bắt buộc. Số hop là giới hạn tìm kiếm cần khảo sát trên dev, không phải định nghĩa đủ căn cứ. Một reference đã xác minh cũng chưa chứng minh target bắt buộc cho mọi câu hỏi; việc chọn target còn phụ thuộc issue và vai trò bằng chứng.

Ứng viên bổ sung thay seed điểm thấp khi cần để tổng ứng viên trước reranker không vượt `B_pre=100`. Hệ thống lưu seed bị thay, node được thêm, cạnh và lý do mở rộng; nếu budget làm mất mắt xích bắt buộc thì không được kết luận đã đủ. Chi phí xét cạnh/node trước khi cắt về `B_pre` ứng viên cũng được đo, vì giới hạn đầu ra này không tự giới hạn toàn bộ công việc duyệt graph.

Expansion giữ seed làm điểm nối cho từng issue và ghép các căn cứ bổ sung bắt buộc thành nhóm; bổ sung nhóm hoàn chỉnh trước khi lấy thêm ứng viên chỉ tăng relevance. Chỉ thay seed khi vẫn còn căn cứ cho issue của seed đó và không phá nhóm/path bắt buộc đang giữ. Ưu tiên yêu cầu chưa được phủ theo thứ tự issue trong QueryPlan, nhóm có ít entity bổ sung hơn, rồi điểm RRF của seed và ID ổn định; chính sách này là cấu hình khởi tạo cần khảo sát trên dev. Chưa giữ được nhóm/path bắt buộc do giới hạn hop, node/cạnh hoặc `B_pre` thì ghi `LOOKUP_BUDGET_EXHAUSTED`, stage và issue bị ảnh hưởng; không suy không tồn tại tổ hợp phù hợp hay nguồn bị thiếu. Các giới hạn công việc được khóa cùng cấu hình; timeout thực thi toàn lượt được ghi riêng là lỗi chạy.

`B_pre` đếm các entity bằng chứng phân biệt thực sự chuyển sang reranker: provision unit hoặc unit Action/relation có text nguồn riêng. Các node tổ chức graph không có text bằng chứng không chiếm một entity; span chứng minh relation được đưa vào context phải có evidence ID và được tính vào pool/token budget. Ancestor/chapeau ghép trong unit chỉ tính token, không thêm entity trừ khi được chọn làm căn cứ độc lập. Mỗi bằng chứng và path giữ ánh xạ issue–vai trò; version đủ điều kiện cho một issue không được dùng cho issue khác chưa thỏa gate.

**Bước 5 — Xếp hạng và chọn tập bằng chứng.** Bước này mô tả selector theo issue của luồng normative. Thực nghiệm trên corpus v2 dùng selector cấp Điều ở mục 2.3.6. Reranker cố định xếp hạng ứng viên. Selector chọn bằng chứng theo điểm liên quan, nội dung bổ sung, vai trò còn thiếu, khả năng hoàn thành path và mức trùng lặp. Các vai trò gồm quy định trực tiếp, định nghĩa/phạm vi, điều kiện/ngoại lệ, chuyển tiếp, hướng dẫn và thủ tục/quyền lợi.

Role phải tương thích với chế độ được hỏi: khi query và nguồn đều nêu rõ loại trợ cấp nhưng hai tập loại không giao nhau, nguồn không nhận role định tuyến cho issue đó. Ví dụ trợ cấp thôi việc hoặc mất việc làm không thay thế trợ cấp thất nghiệp. Quy tắc này không tự loại đoạn con chỉ vì nó không lặp tên chế độ, và không ép nhiều chế độ được hỏi cùng xuất hiện trong một unit.

Phủ đủ tên vai trò chưa chứng minh câu hỏi đã được giải quyết đầy đủ. Selector còn phải xét phạm vi nội dung của từng căn cứ trong cùng token budget. Thiếu một mắt xích bắt buộc dẫn đến `INSUFFICIENT_EVIDENCE`; generator không dùng kiến thức tham số để bù phần thiếu.

Mỗi tham chiếu Điều/Khoản/Điểm đã resolve và được hỏi trực tiếp là một yêu cầu riêng. Bằng chứng mang cùng vai trò nhưng thuộc quy định khác không thay thế yêu cầu đó. Nếu corpus có unit chứa toàn bộ target, selector phải giữ đủ target ấy; không chọn một unit con chỉ để ép vừa budget rồi coi đã trả lời cả Điều. Nếu không có unit cha, yêu cầu phủ các nhánh con tối thiểu còn cần cho issue; nhánh được temporal owner xác định `FALSE` được loại khỏi yêu cầu, còn nhánh `UNKNOWN` chưa được coi là đã phủ. Các version cùng path là lựa chọn theo eligibility và khoảng thời gian đã kiểm, không mặc định mọi version lịch sử phải cùng xuất hiện. Với câu hỏi lịch sử, các phiên bản được chọn còn phải phủ khoảng thời gian cần giải thích. Các kiểm tra này xác nhận phạm vi đã lấy từ corpus, chưa chứng minh đã tìm đủ mọi quy định liên quan ngoài các yêu cầu đã xác lập.

Reranker dùng cùng quy tắc window và gộp điểm của B0; span điều kiện/chapeau cần thiết được giữ trong biểu diễn unit. Selector chọn một nhóm căn cứ đầy đủ cho mỗi issue, trong đó có thể có các nhánh thay thế đã xác minh. Nội dung và dependency được kiểm trên span thực, không trên tên vai trò hoặc số node. Điểm nhánh là điểm reranker nhỏ nhất của các entity bắt buộc trong nhánh; thứ tự thử là điểm cao hơn, ít token hơn rồi ID ổn định, theo thứ tự issue trong QueryPlan.

Selector dùng quay lui có giới hạn: nếu nhánh đang chọn làm issue sau không vừa context, thử nhánh thay thế và lùi về lựa chọn trước đó, thay vì kết luận thiếu căn cứ ngay sau lượt chọn tham lam. Chấp nhận tổ hợp đầu tiên đủ mọi issue và vừa ngân sách theo thứ tự thử đã khóa; không tuyên bố tối ưu toàn cục. Nếu chưa tìm được tổ hợp đầy đủ trong số trạng thái tìm kiếm cho phép, trả phần đã chứng minh với `CONTEXT_SELECTION_INCOMPLETE`, ghi issue còn thiếu, số trạng thái đã xét và việc đã duyệt hết các tổ hợp trong pool hay đã chạm giới hạn. Kết quả này không chứng minh nguồn thiếu hoặc mọi tổ hợp ngoài pool đều bất khả thi. Giới hạn và thứ tự thử được chọn trên dev, khóa và dùng chung cho C1 và các mốc Q2; log đủ nhánh để tái lập. Việc thử lại selector diễn ra trước generator, không dùng lượt repair câu trả lời.

Ngân sách được kiểm trên hợp span đã bỏ trùng của tổ hợp, gồm citation, điều kiện/giới hạn và định dạng thực đưa vào prompt, bằng tokenizer generator; dành đủ chỗ cho phần input còn lại và output. Không cộng máy móc token riêng từng nhánh khi chúng dùng chung span, cũng không cắt lẻ span bắt buộc để ép vừa budget. Kiểm lại token, yêu cầu của mọi issue và path trên context cuối; nếu render làm vượt budget thì quay lại selector trong cùng giới hạn tìm kiếm. Thiếu nguồn/coverage hoặc bị gate chặn giữ lý do tương ứng; chưa chọn đủ context giữ `CONTEXT_SELECTION_INCOMPLETE`; thiếu/mâu thuẫn thời gian hoặc tình tiết quyết định dẫn đến yêu cầu làm rõ. Generator chỉ nhận phần có căn cứ và danh sách phần chưa giải quyết, không được biến kết quả một phần thành `ANSWERED` cho toàn query.

Selector phân biệt những căn cứ phải cùng xuất hiện với các tập thay thế hợp lệ, theo mục 1.2.3.b. Đánh giá ghi riêng căn cứ không có trong corpus, bị eligibility chặn, không được retrieval và đã retrieval nhưng bị selector bỏ. Cách tách này tránh quy mọi thiếu sót cho generator hoặc coi một tập nhiều node là tự động đầy đủ. LegalBench-RAG [11] minh họa nhãn ở mức đoạn nguồn chi tiết; nhãn Điều của dataset ngoài chưa xác nhận đủ phiên bản, điều kiện hoặc vai trò pháp lý.

**Bước 6 — Sinh và kiểm chứng câu trả lời.** Generator nhận tập bằng chứng đã chọn và tạo các claim gắn `evidence_ids`, `case_fact_ids` cùng quan hệ phụ thuộc. Citation renderer lấy số hiệu, locator, phiên bản và URL từ corpus. Verifier tách kiểm tra ID/span/phiên bản/path dựa trên dữ liệu đã xác minh khỏi đánh giá nội dung bằng mô hình. Nhãn question–context sufficiency trong ViLegalLM-NLI không tự huấn luyện được phép kiểm entailment của claim; mô hình và ngưỡng cần dữ liệu đúng loại nhãn, dev độc lập và kiểm tra trên domain lao động.

Một lần repair bằng cùng evidence và case facts được cho phép. Repair không tự retrieval hoặc bù căn cứ thiếu; nếu vẫn thiếu thì hệ thống yêu cầu làm rõ hoặc abstain theo nguyên nhân. Đánh giá trước/sau repair dùng cùng output ban đầu, tính trên toàn bộ tập đánh giá và ghi cả trường hợp sửa làm xấu câu trả lời.

Verifier còn kiểm claim có dùng đúng evidence cho issue của mình, dựa trên context thực đã gửi và các yêu cầu bằng chứng đã xác lập. Claim được NLI hỗ trợ nhưng bỏ sót một yêu cầu bắt buộc vẫn chưa đủ để trả `ANSWERED`. Repair không được bỏ một issue hoặc điều kiện để làm output vượt kiểm tra; sau repair kiểm lại claim, dependency và coverage trên cùng tập input. Nhãn tham chiếu chỉ do bộ chấm độc lập sử dụng, không đưa vào runtime.

Ánh xạ được kiểm theo bộ `(evidence_id, issue_id, role)` có nguồn; hợp các tập issue và role riêng rẽ không cấp quyền cho mọi cặp trong tích Descartes. Output một phần vẫn phải dùng đúng ánh xạ này. `QUOTE` được kiểm bằng đối chiếu nguyên văn với corpus và được trình bày là `SOURCE_EXCERPTS`. Khi câu hỏi yêu cầu áp dụng cho tình huống, các trích dẫn ấy chỉ là phần căn cứ, giữ `PARTIAL` nếu chưa kiểm được suy luận áp dụng; nhãn `SUFFICIENT` do generator báo không thay thế bước kiểm này. Receipt phân biệt hỗ trợ claim, tính hợp lệ của nguồn/path và sự đầy đủ của câu trả lời. `READY`/`RETRIEVAL_COMPLETE` xác nhận hoàn tất các kiểm tra retrieval đã công bố; chứng nhận nguồn không đồng nghĩa chứng nhận kết luận pháp lý hay đủ mọi điều kiện/ngoại lệ.

Triển khai generator hiện hành dùng `SOURCE_SELECTION_THEN_CORPUS_QUOTATIONS_V1`: model chọn nguồn và coverage, renderer tạo trích dẫn `QUOTE`. Đường kiểm `RULE`/`APPLY` trong verifier và test không có nghĩa model đã sinh hoặc kiểm chứng suy luận áp dụng trong lượt chạy này. Trace ghi `nli_pair_count=0` khi chỉ dùng đồng nhất văn bản nguồn; chạy model NLI riêng để chẩn đoán không thay thế proof của câu trả lời. Trong TLCN, đầu ra của bước 6 được ghi trace để kiểm luồng đầu-cuối nhưng chưa được chấm. Verifier NLI, đối chứng trước/sau repair và chất lượng câu trả lời thuộc KLTN.

ALCE [12] phân biệt chất lượng citation với correctness; nghiên cứu về attribution [13] còn chỉ ra citation hỗ trợ claim chưa chứng minh mô hình thực sự dựa vào nguồn đó. Nghiên cứu gần đây về hỏi đáp luật lao động Việt Nam [14] cũng ghi nhận correction chủ yếu cải thiện citation trong thiết lập khảo sát, không bảo đảm cải thiện mọi chiều chất lượng. Do đó, verifier là một cơ chế cần đánh giá độc lập, không phải chứng nhận tự động cho độ đúng và đầy đủ của câu trả lời.

### 2.3.4. C1-Snapshot — biến thể cho benchmark ngoài

C1-Snapshot dùng cùng biểu diễn unit, structural context, fusion, graph expansion, reranker, selector và generator của C1 trong phạm vi nguồn dataset. Các thay đổi theo hợp đồng đọc nội dung là:

1. **Compiler:** tách vấn đề và tham chiếu để chọn context/graph; giữ ngày/tình tiết đã nêu, không yêu cầu điền ngày pháp lý chỉ để đọc snapshot. Query cho BM25/dense giữ nguyên toàn câu hỏi theo serializer chung; không dùng câu viết lại theo issue khi chưa có nhãn train tương ứng.
2. **Tập được truy xuất:** unit có ID, nội dung/span đối chiếu được với file nguồn; không tính $Applicability(v,t,c)$ vì tác vụ không xác nhận áp dụng. Đây là tập của tác vụ riêng, không phải tắt gate trong luồng normative.
3. **Graph và selector:** chỉ dùng cấu trúc/dẫn chiếu đã kiểm từ text. Chapeau theo unit và target trực tiếp cần để hiểu dẫn chiếu được giữ thành nhóm khi có căn cứ; không dùng gold để tạo nhóm hoặc chứng nhận đủ mọi ngoại lệ pháp lý. Mở rộng, rerank và render giữ `B_pre=100` cùng token budget chung.
4. **Output:** sinh `answer` ngắn, giải thích/citation riêng theo mục 1.2.5. Verifier kiểm claim trên context thực cùng ID/span và giới hạn đọc nguồn; repair tối đa một lần với cùng evidence. Không dùng nhãn evaluator, không gán trạng thái pháp lý $S$.

Luồng online là **input snapshot → compiler → kiểm content/span → exact-reference + BM25 + dense → fusion/graph → rerank → chọn context → sinh/kiểm output snapshot**. B0 nhận cùng input, corpus, schema trả lời và budget nhưng giữ pipeline cấp Điều không graph/verifier nội dung; các mốc Q2 chỉ thay dense của C1-Snapshot. So C1-Snapshot–B0 đo cả gói cấu trúc/graph/selector/verifier, không riêng từng thành phần. Muốn quy tác động cho graph hoặc repair cần ablation cùng input và cấu hình còn lại.

Kết quả theo nhãn Điều không chứng minh tìm đúng Khoản/Điểm, đầy đủ evidence set hoặc đúng phiên bản. Kết quả trả lời theo snapshot không chứng minh tính đúng luật hiện hành, temporal eligibility hoặc chuyển tiếp. Các giới hạn này được giữ trong báo cáo, không đổi tên C1-Snapshot thành C1 đầy đủ.

### 2.3.5. Thiết kế đồ thị dùng chung cho C1 và các mốc Q2

#### a. Mục tiêu và phạm vi dữ liệu

Đồ thị nối đơn vị nội dung với cấu trúc, tham chiếu và nguồn chứng minh để bổ sung context mà retrieval từng đoạn có thể bỏ sót. C1 và mọi mốc Q2 sử dụng **cùng graph** trong cùng `task_mode`; thay khe dense không tạo hoặc đổi cạnh. B0 không sử dụng graph. Tách identity–version và biểu diễn sự kiện thay đổi bằng Action tham khảo SAT-Graph RAG [2]. LegalGraphRAG [19] cung cấp thực nghiệm về biểu diễn nhiều mức và kiểm chứng từ nguồn, nhưng sử dụng cả case, luật và diễn giải; kết quả đó chưa chứng minh graph của đề tài sẽ cải thiện trên corpus lao động.

**Graph của thực nghiệm chính là graph normative dựng từ corpus của đề tài.** Theo manifest graph của snapshot C1 v49 (`review_repair_v48/prepared_data_native/graph`, cùng `logical_units_sha256` với index C1), graph có 54.536 node (26.839 `PROVISION_IDENTITY`, 25.648 `PROVISION_VERSION`, 273 `LEGISLATIVE_ACTION`, 591 `DOCUMENT`, 1.185 `SOURCE_ARTIFACT`) và 115.179 cạnh, trong đó 204 cạnh quan hệ liên văn bản và 4.986 cạnh dẫn chiếu giữa provision. Các loại `DETAILS_OR_GUIDES`, `DEFINES_OR_EXPLAINS`, `LEGAL_BASIS` và `CONSOLIDATES` hiện có 0 cạnh. Vì số cạnh liên văn bản nhỏ, đóng góp của graph liên văn bản phải được đo riêng, không suy từ quy mô graph. Với ALQAC 2022 (benchmark ngoài), `law.json` có 4 văn bản, 1.377 Điều, mỗi Điều chỉ có `id` và `text`; file không cung cấp version history, Action, interval hoặc nhãn edge. Vì vậy graph của benchmark này chỉ gồm cấu trúc parse chắc chắn và dẫn chiếu resolve được trong chính corpus. Các node/cạnh normative chỉ được tạo khi có nguồn và thuộc tính xác minh theo mục 2.1.2. Mô hình sinh có thể đề xuất candidate, nhưng không tự nâng chúng thành `VERIFIED`. Không dựng cạnh từ đáp án, qrels, query test, similarity embedding hoặc việc hai quy định xuất hiện cùng trong câu trả lời.

#### b. Node, identity và biểu diễn nội dung

| Node | Nội dung và khóa | Có trong graph Snapshot? |
|---|---|---|
| `SOURCE_ARTIFACT` | Bản nguồn bất biến, URL/revision, thời điểm tải, checksum; span là locator/thuộc tính, không cần một node cho mỗi đoạn | Có, trỏ tới file dataset và JSON pointer cùng offset trong chuỗi nguồn |
| `DOCUMENT` | Văn bản được nhận diện trong corpus; khóa gồm snapshot nguồn và `law_id`, số hiệu không tự bảo đảm identity toàn cục | Có; không tự gán ngày áp dụng cho bản dataset |
| `SNAPSHOT_UNIT` | Đơn vị Điều/Khoản/Điểm hoặc đoạn không đánh số; ID gắn source checksum, `law_id`, `article_id`, đường cấu trúc và span đã kiểm | Có; node riêng thể hiện nội dung quan sát được, không giả thành legal version |
| `PROVISION_IDENTITY` | Quy phạm được nhận diện ổn định qua các thay đổi có căn cứ; dùng `provision_identity` của corpus normative | Chỉ trong gói normative |
| `PROVISION_VERSION` | Một trạng thái nội dung của identity, có span/lineage; thông tin thời gian và trạng thái xác minh lưu riêng | Chỉ trong gói normative; hiệu lực chưa rõ giữ nguyên trạng thái |
| `LEGISLATIVE_ACTION` | Sự kiện sửa đổi, bổ sung, thay thế, bãi bỏ hoặc tác động khác; ghi loại thao tác, target, span và thời gian đã xác minh | Chỉ trong gói normative |

Tên `SNAPSHOT_UNIT` là phân biệt đề xuất ở mức thiết kế, không tuyên bố schema/runtime đã hỗ trợ. Node tổ chức cây không cần trở thành một entity retrieval riêng; `unit_id` ánh xạ node nội dung với logical unit trong index. Window là cách mã hóa/chấm một unit, không là quy phạm mới và không tạo edge pháp lý riêng. `chapeau` lưu bằng span và quan hệ cha–con: không cần node “điều kiện” do mô hình tự suy. Tình tiết người dùng và QueryPlan thuộc lượt hỏi, không ghi vào graph corpus như sự thật nguồn.

Các cấp Phần–Chương–Mục chỉ được tạo nếu bản nguồn thực sự giữ chúng. ALQAC chỉ có danh sách Điều và text; không dùng tri thức ngoài file để dựng lại các cấp thiếu. Nhãn không chắc chắn, đoạn tiếp nối không đánh số hoặc cấu trúc OCR lỗi được giữ trong unit Điều/đoạn nguồn và ledger, không ép thành Khoản/Điểm giả. Nhãn locator lặp ở các Điều hoặc văn bản khác nhau không làm merge node.

#### c. Cạnh, chiều và điều kiện tạo

Đồ thị là **directed typed multigraph**: nhiều quan hệ hoặc span chứng minh khác nhau có thể nối cùng hai node. Mỗi edge giữ `edge_id`, loại, endpoint, chiều, source span, trạng thái xác minh và phạm vi sử dụng. Không gộp mất nguồn chỉ vì endpoint trùng; cạnh tương đương hoàn toàn được bỏ trùng khi cả loại, endpoint, span và điều kiện trùng.

| Cạnh và chiều lưu | Căn cứ tạo | Chính sách sử dụng |
|---|---|---|
| `CONTAINS`: document → root unit/identity | Thành viên thuộc văn bản trong source; root ở cấp có trong nguồn | Định vị thành viên; không lấy toàn bộ Điều của văn bản vào pool |
| `STRUCTURAL_PARENT`: parent → child | Đường cấu trúc và span cha–con đã đối chiếu | Lấy ancestor/chapeau hoặc ánh xạ nội dung của target chứa unit con; không mặc định lấy mọi sibling hoặc descendant của seed |
| `ASSERTED_BY`: content/Action → source artifact | Locator, offset và lineage đối chiếu được | Audit/citation; không dùng artifact như cầu nối tới mọi node cùng nguồn |
| `REFERENCES`: đơn vị chứa dẫn chiếu → target | Text nêu reference, span của reference và target resolve duy nhất ở độ hạt nguồn cho phép | Mở rộng có chọn lọc; dẫn chiếu không tự là hướng dẫn, ngoại lệ hoặc quan hệ sửa đổi |
| `HAS_VERSION`: identity → version | Lineage cùng identity đã xác minh | Normative; lựa chọn version qua gate theo issue/role, không mở mọi version để rerank |
| `AFFECTS`: Action → document/identity | Lệnh và phạm vi target xác định | Normative; chứng minh đối tượng bị tác động, chưa đủ xác định trước/sau |
| `CREATES_VERSION`/`ENDS_VERSION`: Action → version | Thao tác và endpoint tương ứng có nguồn | Normative; thêm/bãi bỏ không bị buộc phải có cả version trước và sau |
| `VERSION_SUCCESSION`: version trước → version sau | Cùng identity và chuỗi Action/lineage chứng minh chuyển đổi | Normative; cạnh dẫn xuất giữ Action chứng minh, không tạo chỉ từ thứ tự ngày |
| `DETAILS_OR_GUIDES`, `DEFINES_OR_EXPLAINS`: đơn vị giải thích → quy phạm đích | Nội dung chứng minh loại quan hệ, target và span; điều kiện áp dụng được giữ riêng | Normative; generic reference chưa đủ sinh các cạnh có nghĩa mạnh hơn |
| `LEGAL_BASIS`, `CONSOLIDATES`: nguồn/văn bản → văn bản đích | Nội dung nguồn và đúng nghĩa của quan hệ | Normative; không nhân thành cạnh giữa mọi Điều của hai văn bản |

Hai mode dùng schema có kiểu endpoint tương ứng: cấu trúc/dẫn chiếu Snapshot nối `SNAPSHOT_UNIT`, còn normative dùng identity/version/Action. Parent trên identity biểu diễn tổ chức; khi ghép nội dung phải có membership của **đúng version hoặc trạng thái nguồn**, không ghép ancestor từ một giai đoạn khác. Các cạnh provenance chỉ chứng minh liên kết nguồn, không chứng nhận diễn giải pháp lý hoặc hiệu lực. Offset dùng chỉ số ký tự và khoảng nửa mở `[start,end)` trong chuỗi nguồn được chỉ bởi locator; text chuẩn hóa phải giữ mapping trở về chuỗi đó, không dùng offset byte thay offset ký tự.

Reference normative trỏ tới identity khi nguồn không chỉ rõ version; runtime bind endpoint nội dung bằng gate của mục 2.3.3. Nhiều version ứng viên chưa được giải quyết không được chọn theo ngày mới nhất. Trong Snapshot, reference chỉ trỏ tới unit của bản nguồn hiện có; nếu corpus có nhiều target khả dĩ thì ghi mơ hồ. Dẫn chiếu “Bộ luật này”, “Điều này”, “khoản này” cần resolve theo văn bản và scope chứa reference; không tìm số Điều trên toàn corpus rồi chọn kết quả đầu. Một câu liệt kê nhiều Khoản/Điểm tạo tập target có chung span và group, không âm thầm giữ riêng target đầu tiên.

Resolve endpoint được phân biệt với lấy đủ nội dung target. Nếu target là Điều/Khoản chứa nhiều unit con, corpus cung cấp ánh xạ target → các evidence unit và span context trong đúng version/trạng thái nguồn, gồm chapeau và đoạn không đánh số cần thiết. Runtime chọn nhóm theo nội dung cần chứng minh của issue và phạm vi dẫn chiếu; trong normative, mỗi unit chịu gate theo vai trò và việc loại nhánh phải có căn cứ đã xác minh. Khi chưa có căn cứ thu hẹp phạm vi nội dung cần đọc, giữ toàn bộ phần target được dẫn chiếu, không bỏ unit con chỉ vì điểm relevance thấp. Snapshot chỉ xác định phần cần đọc từ câu hỏi và text nguồn, không suy applicability. Ánh xạ thiếu, nhánh chưa rõ hoặc budget không giữ được nhóm cần thiết phải ghi nhóm chưa hoàn chỉnh cùng nguyên nhân; resolve đúng node tổ chức chưa chứng minh đủ bằng chứng. Reference vẫn trỏ tới target được nguồn nêu, không nhân thành các cạnh dẫn chiếu trực tiếp tới mọi unit con.

Nếu chỉ resolve được Điều còn Khoản/Điểm chưa rõ, có thể giữ Điều làm **candidate tra cứu thô** với locator đích chưa giải quyết; không công bố đã nối đúng đơn vị con hoặc nhóm bắt buộc đã hoàn chỉnh. “Theo quy định của Chính phủ” hoặc “pháp luật về bảo hiểm xã hội” không chỉ rõ văn bản thì giữ unresolved reference; không tự chọn một nghị định/Điều gần nghĩa. Khi reference nằm trong chapeau, cạnh thuộc đơn vị thực chứa span; unit con có thể đi qua ancestor context để đọc nó, không sao chép reference thành một cạnh được khẳng định riêng cho mọi con.

Trạng thái được xác lập theo thuộc tính: cấu trúc và reference Snapshot `VERIFIED` nghĩa là text/locator/target đã kiểm, **không có nghĩa eligibility `TRUE`**. Normative còn phải đạt xác minh ngữ nghĩa, thời gian và điều kiện theo vai trò. Hồ sơ candidate, `UNKNOWN`, `CONFLICT`, rejected và target ngoài corpus nằm trong ledger bind với graph; không dựng một placeholder version có vẻ hợp lệ để vượt gate. Blocker chỉ chặn consumer/issue/role bị tác động.

#### d. Dựng graph offline và bàn giao

Quy trình bắt đầu sau parse và phân luồng phạm vi ở mục 2.1: **corpus đã chốt → ánh xạ node/source → cạnh cấu trúc → trích candidate reference/relation/Action → resolve và kiểm thuộc tính → graph được phép dùng + ledger → kiểm/đóng gói**. Nhánh Snapshot giữ toàn bộ corpus đối chứng ở mục 2.1.6, không loại distractor theo gold; nhánh normative chỉ dựng view C1 từ domain/dependency đã xác minh, không kéo phần chỉ phục vụ B0 vào boundary C1.

```mermaid
flowchart LR
    D["Corpus và span đã chốt"] --> N["Node và ánh xạ ID nguồn"]
    N --> S["Cha-con và reference candidates"]
    S --> V["Kiểm span, scope, endpoint và thuộc tính"]
    V --> G["Graph Snapshot: cấu trúc và dẫn chiếu đạt điều kiện"]
    V --> L["Ledger: thiếu target, mơ hồ, xung đột"]
    A["Action, version và relation có nguồn normative"] --> V
    V --> T["Graph normative: thuộc tính đã xác minh"]
    G --> P["Kiểm invariant, adjacency và manifest theo mode"]
    T --> P
    L --> P
```

Đầu ra gồm `graph_nodes.jsonl`, `graph_edges.jsonl`, adjacency theo source và target, ledger chưa giải quyết, cùng manifest/receipt. Edge giữ span chứng minh trực tiếp hoặc lineage đối chiếu được; span của quan hệ được dùng làm căn cứ có thể ánh xạ tới một evidence unit riêng, không cần thêm node Relation chỉ để nhân bản text. Adjacency là index của cùng edges, không là tập quan hệ mới; tra theo node ID với offset/index hoặc trang có giới hạn, không quét toàn bộ file graph cho mỗi query. Module `cross_document` sở hữu quan hệ và resolve target, `temporal` sở hữu interval/applicability và phép gate; graph giữ ID cùng lineage để gọi đúng dữ liệu, không tự tính một bản hiệu lực khác. `generation` chỉ đọc evidence/path đã chọn. Tìm bằng reverse adjacency không đảo nghĩa của edge; ví dụ tra nguồn đang trỏ tới một Điều vẫn là duyệt ngược `REFERENCES`, không biến Điều đó thành nguồn dẫn chiếu.

Manifest ghi source/corpus hash, mode, schema/config/code revision, parser/resolver revision, số node/edge theo loại và trạng thái, lỗi cùng phạm vi coverage. Node/edge không chứa bản text độc lập dễ lệch corpus: text và citation lấy qua cùng ID/span. Trước bàn giao phải kiểm endpoint có thật và đúng kiểu, parent không tạo chu trình, mỗi child có parent duy nhất trong trạng thái nguồn tương ứng, span không vượt chuỗi nguồn, lineage/version compatible và adjacency khớp edge gốc. Ánh xạ target chứa unit con phải resolve về ID/span thật, giữ đúng membership và đối soát phần nội dung đã ánh xạ hoặc còn thiếu; không dùng riêng chapeau thay toàn bộ target. Reference cycles được phép tồn tại; invariant chu trình của cây không áp cho toàn graph. Không mặc định cần graph database riêng: adjacency/index đủ cho quy mô và phép duyệt giới hạn hiện tại; backend được chọn sau khi đo kích thước/latency, không thay hợp đồng nguồn.

#### e. Mở rộng online và kiểm soát chi phí

Từ seed và issue, graph trước hết bổ sung ancestor/chapeau có nguồn. Cạnh liên quy định chỉ được xét nếu phù hợp intent và phần nội dung cần tìm; cấu trúc không phải tín hiệu mọi hàng xóm đều relevant. Hướng duyệt được khóa theo loại cạnh: Snapshot ưu tiên reference đi ra; normative có thể tra ngược nguồn hướng dẫn hoặc Action tác động khi issue yêu cầu. Không duyệt vô hướng toàn graph, không lan qua artifact/document hub để đưa mọi Điều vào reranker.

Mỗi bước ghi `seed_id`, `issue_id`, vai trò, edge và hướng duyệt, endpoint được bind, kết quả gate và lý do thêm/loại. Ancestor phải được kiểm trong cùng trạng thái nội dung; version và relation normative chịu gate của mục 2.3.3. Node chỉ làm routing không cấp quyền dùng text của nó cho claim. Path lưu chứng cứ cho từng cạnh; một path hợp lệ chưa tự chứng minh đó là căn cứ bắt buộc cho mọi query. Nhãn dependency bắt buộc chỉ được xác lập khi nguồn thực chứng minh sự phụ thuộc, không lấy sự tồn tại của `REFERENCES` làm nhãn đủ bằng chứng.

Giới hạn công việc tách khỏi pool `B_pre=100`: `max_hops`, `max_nodes_examined`, `max_edges_examined`, giới hạn bước vật lý và số path được ghi vào cấu hình và dùng chung cho C1 và các mốc Q2. Giá trị khởi tạo cần được khảo sát trên dev trước khi khóa thực nghiệm. Bộ đếm node/edge áp cho **toàn query**, gồm các issue; cạnh bị từ chối hoặc xét lại trên path khác vẫn tiêu tốn công việc. Danh sách kề được sắp thứ tự khi nạp graph; traversal đọc dần trong ngân sách, không sắp lại toàn neighborhood cho mỗi state. Dedup evidence theo ID. Visited state giữ seed, entity, chuỗi cạnh và giao thời gian của path trong issue hiện tại; state trùng được bỏ qua và không quay lại một node đã có trong cùng path. Những path khác có nguồn vẫn được giữ trong giới hạn công việc. Cách này giữ ràng buộc path và thời gian, không tuyên bố tối thiểu hóa số lần xét cạnh. Chuỗi cạnh bắt buộc phải khớp đúng thứ tự từng bước; chỉ cùng chứa tên loại cạnh chưa tạo thành chuỗi hợp lệ.

Một hop và tối đa hop thứ hai giữ cấu hình khởi tạo ở mục 2.3.3. Quy ước hop là một lần nối hai đơn vị nội dung bằng dependency/reference được phép: `REFERENCES` hoặc quan hệ giải thích/hướng dẫn tính một hop; việc lấy ancestor/chapeau, tra nguồn hay bind identity–version tính công việc routing, không thêm hop dependency. Trong nhánh lịch sử, đi từ version qua cùng một Action tới version liên quan tính một bước dependency; chỉ đi khi vai trò lịch sử cho phép và path có nguồn. Routing không đặt lại số hop hoặc cấp quyền mở thêm dependency ngoài giới hạn; ánh xạ nội dung của target chứa unit con tuân theo quy tắc dưới đây. Budget node/edge vẫn tính chi phí routing và resolve, không chỉ node có text. Chưa có bằng chứng để chốt số node/edge cụ thể là tối ưu. Budget dùng để khống chế công việc, không bảo đảm graph tìm được mọi căn cứ cần thiết. Giữ/thay seed và nhóm/path tuân theo mục 2.3.3; mọi entity có text chuyển reranker đều tính vào `B_pre`, mọi span render tính token.

Lấy các unit con để đọc target chứa chúng là ánh xạ nội dung trong phạm vi target của cùng hop, không cấp thêm quyền duyệt reference của unit con vượt `max_hops`. Path giữ cạnh dẫn chiếu gốc và chuỗi membership tới unit được lấy. Mỗi unit con được thêm chịu ngân sách công việc toàn query và tính vào `B_pre` nếu chuyển reranker; chapeau ghép chỉ tính token theo mục 2.3.3. Việc đọc membership vẫn tính node/edge, không nạp toàn subtree trước khi kiểm budget.

Hết budget khi còn nhánh cần thiết ghi `LOOKUP_BUDGET_EXHAUSTED` cùng stage/issue/counter; không kết luận target không tồn tại hoặc nguồn thiếu. Unresolved reference ghi lý do từ offline; applicability chưa rõ giữ `UNKNOWN`; hai nguyên nhân không gộp với hết ngân sách. Phần Snapshot trả giới hạn đọc nội dung theo mục 1.2.5, không gán trạng thái pháp lý normative cho lỗi graph.

#### f. Minh họa bằng nội dung nguồn và cách đánh giá

Trong `45/2019/QH14` của bản ALQAC đã tải, điểm b khoản 2 Điều 35 chứa dẫn chiếu **“khoản 4 Điều 97 của Bộ luật này”**. Nếu parser đối chiếu được các unit tương ứng, graph Snapshot nối unit chứa reference tới khoản 4 Điều 97, giữ span của cụm dẫn chiếu và chapeau khoản 2 Điều 35. Target tồn tại trong `law.json`; minh họa này chưa phải graph đã build hoặc kết luận luật đang áp dụng. Câu “Chính phủ quy định chi tiết Điều này” tại khoản 4 Điều 46 chưa chỉ rõ nghị định đích, nên không sinh cạnh tới một nghị định ngoài corpus.

```mermaid
flowchart LR
    S["Unit: điểm b khoản 2 Điều 35"] -->|"STRUCTURAL_PARENT: tra ngược"| H["Context: chapeau khoản 2 Điều 35"]
    S -->|"REFERENCES: span rõ, target cần kiểm"| T["Unit: khoản 4 Điều 97"]
    S -->|"ASSERTED_BY"| A["law.json: pointer và offset nguồn"]
    T -->|"ASSERTED_BY"| A
```

Sơ đồ hiển thị hướng lookup khi lấy ancestor; chiều lưu `STRUCTURAL_PARENT` vẫn là parent → child. Đây là minh họa dựng từ corpus, không từ gold. Group context giữ nguồn/reference span và target khi query thực sự cần hiểu trường hợp được dẫn chiếu; không nạp mọi reference khác trong Điều 35 cho mọi câu hỏi.

Trong cùng nguồn, Điều 41 dẫn tới khoản 2 Điều 36; các thời hạn báo trước nằm ở các Điểm bên dưới khoản này. Đọc target phải giữ chapeau và các Điểm cần cho nội dung đang hỏi, không chỉ node Khoản hoặc phần dẫn nhập. Đây là case kiểm ánh xạ target chứa unit con, không phải xác nhận quy định áp dụng cho một vụ việc. Case kiểm visited dùng `max_hops=2`: nếu đã tới `T` qua `S→A→T`, lần tới qua `S→T` phải cho phép xét `T→U` trong ngân sách còn lại; thứ tự duyệt không được làm mất đường hợp lệ `S→T→U` chỉ vì state từng được thăm ở độ sâu lớn hơn.

Kiểm graph tách **toàn vẹn cơ chế** khỏi **hiệu quả retrieval**. Báo số cạnh cấu trúc/reference đạt điều kiện, target thiếu/mơ hồ, phân phối bậc, node/edge đã xét và budget exhaustion. Không gọi tỷ lệ resolve hoặc kiểm span là precision/recall quan hệ khi chưa có edge gold độc lập. Để đo đóng góp của graph, dùng ablation phụ **C1 đầy đủ so với cùng pipeline tắt graph expansion**, trên panel chính của `NORMATIVE_QA`. Ablation giữ nguyên retrieval, ancestor/chapeau, reranker, selector và ngân sách; nó không thay đối chiếu chính. Ablation này đã chạy trên ALQAC (Track S, 29/10/2026) nhưng không cho kết luận: cả bốn biến thể đều đạt recall@10 và context recall bằng 1.0. So sánh các chỉ số chính của mục 2 ở hai tầng trước và sau rerank, kèm presence trong context và latency. Thay đổi đầu vào của selector vẫn là hệ quả của expansion và cần được ghi nhận.

Nếu chỉ dựng được cây cấu trúc thì không tuyên bố hiệu quả liên văn bản. Nếu các references đạt điều kiện đều nội văn bản, báo đúng phạm vi đó. Nhãn Điều có thể không ghi target phụ nên recall theo qrels không đánh giá đầy đủ lợi ích dependency; phải đọc cùng QA và chi phí, giữ giới hạn về power của tập đánh giá nhỏ. Thiết kế normative được kiểm bằng invariant/case có nguồn khi dữ liệu cho phép, không suy chất lượng temporal graph từ điểm Snapshot.


### 2.3.6. Chọn bằng chứng cấp Điều trên corpus v2

Mục này là thiết kế chính thức của bước chọn bằng chứng cho thực nghiệm trên corpus v2, chốt ngày 26/11/2026 theo quyết định của Trần Phúc Toàn. Pipeline v2 không tạo issue, vai trò bằng chứng hay đường dẫn đã xác minh, nên selector theo issue ở bước 5 mục 2.3.3 không được dùng và các kết quả dưới đây không đánh giá selector đó.

#### a. Quy trình

Đầu vào là pool tối đa 100 Điều đã xếp lại theo reranker, mỗi Điều mang đúng unit đại diện đã được chấm. Điều bị mask khi chấm được bỏ trước khi chọn. Selector duyệt các Điều theo điểm giảm dần và đưa vào context nếu tổng số token chưa vượt ngân sách 4.096. Một Điều vượt ngân sách được bỏ qua và selector xét tiếp Điều sau. Điều tương đương với một Điều đã chọn theo bảng `article_equiv.jsonl` cũng được bỏ qua.

Với 15 Điều đầu của xếp hạng, khi một Điều trong số đó có mặt trong context, selector thử thêm ngay các Điều cùng văn bản được nó viện dẫn. Viện dẫn chỉ được nhận khi câu chữ nói rõ văn bản hiện tại bằng cụm tên loại văn bản kèm chữ "này" trên cùng dòng, và nằm ngoài ngoặc kép để tránh lấy nhầm số Điều của văn bản bị sửa đổi hoặc văn bản được trích. Điều được viện dẫn phải còn unit hiệu lực tại ngày hỏi và không bị mask. Nếu Điều đó đã có trong pool thì giữ unit đã được rerank chấm, nếu không thì lấy unit đầu tiên còn hiệu lực. Việc mở rộng không bắc cầu sang viện dẫn của Điều được bổ sung nằm ngoài 15 Điều đầu.

Selector không đọc nhãn gold và không tự xác lập hiệu lực. Mã nguồn nằm ở `src/labor_law_rag/official/evidence.py`, `selection.py` và `context_expand.py`, cấu hình khóa là hằng `OFFICIAL`.

#### b. Chỉ số

Chỉ số phụ của bước này gồm tỷ lệ câu có đủ mọi Điều gold trong context và recall cấp Điều của context, đo ở cùng ngân sách token. Số Điều trong context thay đổi theo câu nên hai chỉ số này không thay cho Recall@k của bảng chính. Chỉ số được thêm sau khi nhóm đã xem các bảng truy xuất và rerank. Baseline là lấy theo thứ hạng và dừng ở Điều đầu tiên làm vượt ngân sách. Token đếm bằng tokenizer `BAAI/bge-m3` trên `retrieval_text` của unit, chưa tính phần định dạng của prompt và chưa dùng tokenizer của generator. Chỉ số đo việc đưa căn cứ vào context, không đo chất lượng câu trả lời.

#### c. Chọn cấu hình

Cấu hình được chọn trên `dev_b` (400 câu) của hệ C1 dùng dense chưa fine-tune. Các biến thể đã thử gồm bỏ qua Điều quá ngân sách, khử tương đương và mở rộng viện dẫn với 1, 3, 5, 10, 15, 20, 30, 50 Điều đầu. Tỷ lệ đủ gold tăng từ 0,5375 ở baseline lên 0,5600 và không tăng thêm từ 10 Điều đầu. Mốc 15 được lấy vì là mốc nhỏ nhất đạt recall cao nhất, 0,5742. Hai nguồn bổ sung khác là Điều giải thích từ ngữ và điều khoản chuyển tiếp không được dùng, vì khi lấy 5 Điều đầu làm điểm nối, mỗi nguồn chỉ chứa thêm 1 trong 209 cặp gold còn thiếu ở top-10, so với 12 của viện dẫn.

#### d. Kết quả trên test

`test_b` (1.155 câu) được chấm một lượt sau khi khóa cấu hình, chỉ với baseline và selector chính thức, cùng một selector cho mọi hệ. Hiệu là selector trừ baseline, khoảng tin cậy 95% bootstrap ghép cặp theo câu.

| Hệ | Đủ gold, baseline | Đủ gold, selector | Hiệu [CI 95%] |
|---|---|---|---|
| B0 | 0,4026 | 0,4303 | +0,0277 [+0,0156; +0,0407] |
| C1-BM25 | 0,4156 | 0,4381 | +0,0225 [+0,0095; +0,0346] |
| C1 | 0,4987 | 0,5307 | +0,0320 [+0,0182; +0,0459] |
| C1-AITeamVN | 0,5195 | 0,5411 | +0,0216 [+0,0087; +0,0355] |
| C1-mmBERT | 0,5541 | 0,5584 | +0,0043 [-0,0095; +0,0190] |
| P1 | 0,5567 | 0,5714 | +0,0147 [+0,0000; +0,0294] |

Selector tăng rõ tỷ lệ đủ gold ở B0, C1-BM25, C1 và C1-AITeamVN. Ở P1 cận dưới đúng bằng 0, ở C1-mmBERT khoảng tin cậy chứa 0, nên không kết luận selector hơn baseline ở hai hệ này. Với cùng selector, C1 hơn B0 0,1004 [+0,0831; +0,1169], P1 hơn C1 0,0407 [+0,0260; +0,0571], còn C1-mmBERT trừ P1 là -0,0130 [-0,0277; +0,0017] nên chưa phân biệt được hai mốc này.

Giới hạn cần nêu khi dẫn các số trên gồm một lượt huấn luyện cho mỗi mốc fine-tune, một reranker, unit đại diện cho mỗi Điều và gold chỉ gồm Điều được câu trả lời chính thức trích dẫn. Trích viện dẫn dựa trên mẫu chữ; một mẫu 40 Điều đã được đọc đối chiếu ở phiên bản luật trước khi thêm điều kiện ngoặc kép và cùng dòng, phiên bản cuối chưa được đọc lại. Selector chưa được nối vào generator. Đầu ra và checksum ở `artifacts/runs/expand/selected_evidence_2026-11-26/r9/`.
