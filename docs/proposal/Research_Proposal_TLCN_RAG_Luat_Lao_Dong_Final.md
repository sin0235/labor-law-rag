**TRƯỜNG ĐẠI HỌC CÔNG NGHỆ KỸ THUẬT TP. HỒ CHÍ MINH**

**KHOA CÔNG NGHỆ THÔNG TIN**

**RESEARCH PROPOSAL**

**TIỂU LUẬN CHUYÊN NGÀNH**

**NGHIÊN CỨU VÀ XÂY DỰNG HỆ THỐNG HỎI ĐÁP PHÁP LUẬT LAO ĐỘNG VIỆT NAM DỰA TRÊN RAG NHẬN BIẾT CẤU TRÚC, LIÊN VĂN BẢN VÀ HIỆU LỰC THỜI GIAN**

*Research and Development of a Vietnamese Labor-Law Question Answering System using Structure-, Cross-Document-, and Temporality-Aware RAG*

> Sinh viên/Nhóm thực hiện: ............................................................
>
> Giảng viên hướng dẫn: .................................................................
>
> Chuyên ngành: Trí tuệ nhân tạo

TP. Hồ Chí Minh, 07/2026

## MỤC LỤC

- [1. GIỚI THIỆU](#1-giới-thiệu)
  - [1.1. Bối cảnh và vấn đề thực tiễn](#11-bối-cảnh-và-vấn-đề-thực-tiễn)
  - [1.2. Lý do lựa chọn đề tài](#12-lý-do-lựa-chọn-đề-tài)
  - [1.3. Ý nghĩa của đề tài](#13-ý-nghĩa-của-đề-tài)
- [2. MÔ TẢ BÀI TOÁN](#2-mô-tả-bài-toán)
  - [2.1. Phát biểu bài toán](#21-phát-biểu-bài-toán)
  - [2.2. Đầu vào và đầu ra của bài toán](#22-đầu-vào-và-đầu-ra-của-bài-toán)
  - [2.3. Ví dụ minh họa](#23-ví-dụ-minh-họa)
- [3. MỤC TIÊU, ĐỐI TƯỢNG VÀ PHẠM VI NGHIÊN CỨU](#3-mục-tiêu-đối-tượng-và-phạm-vi-nghiên-cứu)
  - [3.1. Mục tiêu nghiên cứu](#31-mục-tiêu-nghiên-cứu)
  - [3.2. Đối tượng nghiên cứu](#32-đối-tượng-nghiên-cứu)
  - [3.3. Phạm vi nghiên cứu](#33-phạm-vi-nghiên-cứu)
  - [3.4. Câu hỏi nghiên cứu dự kiến](#34-câu-hỏi-nghiên-cứu-dự-kiến)
- [4. DỮ LIỆU DỰ KIẾN SỬ DỤNG](#4-dữ-liệu-dự-kiến-sử-dụng)
  - [4.1. Nguồn dữ liệu](#41-nguồn-dữ-liệu)
  - [4.2. Đặc điểm và quy mô dự kiến](#42-đặc-điểm-và-quy-mô-dự-kiến)
  - [4.3. Mục đích sử dụng dữ liệu](#43-mục-đích-sử-dụng-dữ-liệu)
- [5. TỔNG QUAN NGHIÊN CỨU LIÊN QUAN](#5-tổng-quan-nghiên-cứu-liên-quan)
  - [5.1. Các nghiên cứu và phương pháp liên quan](#51-các-nghiên-cứu-và-phương-pháp-liên-quan)
  - [5.2. Tình hình nghiên cứu đối với tiếng Việt](#52-tình-hình-nghiên-cứu-đối-với-tiếng-việt)
  - [5.3. Hạn chế và khoảng trống nghiên cứu](#53-hạn-chế-và-khoảng-trống-nghiên-cứu)
- [6. HƯỚNG TIẾP CẬN VÀ ĐÁNH GIÁ DỰ KIẾN](#6-hướng-tiếp-cận-và-đánh-giá-dự-kiến)
  - [6.1. Hướng tiếp cận](#61-hướng-tiếp-cận)
  - [6.2. Baseline/phương pháp so sánh dự kiến](#62-baselinephương-pháp-so-sánh-dự-kiến)
  - [6.3. Phương pháp đánh giá dự kiến](#63-phương-pháp-đánh-giá-dự-kiến)
- [7. KẾT QUẢ VÀ ĐÓNG GÓP DỰ KIẾN](#7-kết-quả-và-đóng-góp-dự-kiến)
  - [7.1. Kết quả dự kiến](#71-kết-quả-dự-kiến)
  - [7.2. Đóng góp dự kiến](#72-đóng-góp-dự-kiến)
- [TÀI LIỆU THAM KHẢO](#tài-liệu-tham-khảo)

# 1. GIỚI THIỆU
## 1.1. Bối cảnh và vấn đề thực tiễn
Retrieval-Augmented Generation (RAG) kết hợp mô hình sinh với một kho tri thức ngoài mô hình để truy xuất bằng chứng trước khi sinh câu trả lời. Cách tiếp cận này được đề xuất như một cơ chế kết hợp bộ nhớ tham số và phi tham số cho các tác vụ cần tri thức, đồng thời tạo điều kiện truy vết nguồn thông tin thay vì chỉ dựa vào tri thức đã được mã hóa trong trọng số mô hình. Trong hỏi–đáp pháp luật, khả năng truy xuất và dẫn nguồn đặc biệt quan trọng vì chất lượng câu trả lời phụ thuộc trực tiếp vào việc lựa chọn đúng văn bản và đúng quy phạm làm căn cứ. [1]

Văn bản quy phạm pháp luật có cấu trúc phân cấp, mạng lưới dẫn chiếu và lịch sử thay đổi theo sửa đổi, thay thế hoặc bãi bỏ. Công trình SAT-Graph RAG đã mô hình hóa tính phân cấp và tính diachronic của pháp luật thông qua các phiên bản của quy phạm; TaxFlow đưa temporal validity filtering vào pipeline truy xuất luật thuế; các nghiên cứu gần đây về statute-centric QA tiếp tục cho thấy bằng chứng pháp lý thường phân tán trong cấu trúc văn bản và chất lượng evidence ảnh hưởng trực tiếp đến độ an toàn của câu trả lời. [14]–[16]

Bối cảnh tiếng Việt cho thấy vấn đề này đã trở nên đủ rõ để nghiên cứu định lượng. VLQA công bố 3.129 bộ ba câu hỏi–điều luật–câu trả lời trên 59.636 điều luật thuộc 27 miền; corpus của VLQA bảo toàn một phần cấu trúc tài liệu nhưng chủ động loại các điều đã bị bãi bỏ và loại mẫu dựa trên văn bản lỗi thời để bảo đảm tính hiện hành. DRILL 2025 là shared task về Article Retrieval; bản mở rộng năm 2026 cho biết hơn 50 đội tham gia và error analysis ghi nhận khó khăn với ngữ cảnh rất dài và temporal relations. ViLegalLM tiếp tục cung cấp các mô hình tiếng Việt pháp lý được continual pretraining trên corpus 16 GB. [5]–[7]

Từ đặc trưng của dữ liệu pháp luật, đề tài tập trung vào độ tin cậy của tầng truy xuất bằng chứng. Một hệ thống có thể tìm được đoạn văn rất gần với câu hỏi về mặt ngữ nghĩa nhưng thuộc phiên bản pháp lý khác thời điểm, thiếu điều khoản được dẫn chiếu hoặc lựa chọn sai mức Điều/Khoản/Điểm. Những sai lệch này có thể truyền sang bước sinh và tạo ra câu trả lời trôi chảy nhưng sai với snapshot pháp luật mà câu hỏi yêu cầu. Vì vậy, trọng tâm nghiên cứu là truy xuất đúng quy phạm, đúng quan hệ liên văn bản và đúng phiên bản có giá trị tại thời điểm tham chiếu.

## 1.2. Lý do lựa chọn đề tài
Pháp luật lao động Việt Nam được lựa chọn làm miền thực nghiệm vì hội tụ đồng thời ba đặc điểm phù hợp với mục tiêu nghiên cứu: hệ thống văn bản có cấu trúc phân cấp rõ; nhiều quy định được triển khai và dẫn chiếu giữa Bộ luật Lao động, Luật Việc làm, Luật Bảo hiểm xã hội, Luật An toàn, vệ sinh lao động, Luật Công đoàn và các văn bản hướng dẫn; đồng thời miền này có các giai đoạn chuyển đổi pháp luật gần đây đủ rõ để xây dựng các tình huống point-in-time. Việc tập trung vào một miền giúp bảo đảm khả năng tái dựng phiên bản ở cấp quy phạm, kiểm chứng quan hệ sửa đổi và xây dựng gold evidence có chất lượng.

Các văn bản lõi cho thấy nhiều mốc chuyển đổi và sửa đổi đan xen. Bộ luật Lao động 45/2019/QH14 có hiệu lực từ 01/01/2021, thay thế Bộ luật Lao động 10/2012/QH13 và sau đó tiếp tục được sửa đổi/bãi bỏ một phần. Luật Bảo hiểm xã hội 41/2024/QH15 có hiệu lực từ 01/07/2025, thay thế Luật 58/2014/QH13, nhưng bản luật nền cũng tiếp tục được sửa đổi; Công báo năm 2026 đã công bố Văn bản hợp nhất 19/VBHN-VPQH để hợp nhất Luật 41/2024/QH15 với các luật sửa đổi. Luật Việc làm 74/2025/QH15 có hiệu lực từ 01/01/2026 và chứa điều khoản hiệu lực, chuyển tiếp. Luật Công đoàn 50/2024/QH15 có hiệu lực từ 01/07/2025 và ngay trong năm 2025 đã được sửa đổi bởi Luật 97/2025/QH15. Luật An toàn, vệ sinh lao động 84/2015/QH13 cũng đã bị bãi bỏ một phần từ 01/07/2025. Chính sự tồn tại của các lớp sửa đổi này làm cho bài toán cần mô hình provision version thay vì coi mỗi luật là một văn bản bất biến. [21]–[29], [34], [35]

Lựa chọn này có cơ sở dữ liệu khả thi. Cơ sở dữ liệu quốc gia về văn bản pháp luật (VBPL) cung cấp toàn văn, thuộc tính, lịch sử, văn bản liên quan và lược đồ ở cấp văn bản; Bộ Pháp điển được pháp luật xác định là kết quả rà soát, tập hợp và sắp xếp các quy phạm trung ương đang còn hiệu lực, hiện được công bố theo 45 chủ đề và 271 đề mục. Hai nguồn có vai trò bổ sung: VBPL hỗ trợ truy vết lịch sử và provenance ở cấp văn bản, trong khi Bộ Pháp điển hỗ trợ đối chiếu cấu trúc và trạng thái hiện hành. Nghiên cứu sẽ chuẩn hóa các nguồn này thành biểu diễn provision-level phục vụ truy xuất theo thời gian. [30]–[33]

Quá trình đối chiếu nguồn cho thấy metadata pháp lý cần được quản lý kèm provenance và cơ chế kiểm chứng chéo. Chẳng hạn, đối với Luật Bảo hiểm xã hội 41/2024/QH15, hệ sinh thái văn bản năm 2026 bao gồm văn bản hợp nhất và các văn bản tiếp tục viện dẫn luật làm căn cứ. Do đó, nghiên cứu dự kiến xác lập trạng thái và khoảng hiệu lực của từng provision version bằng cách đối chiếu văn bản gốc, văn bản sửa đổi/hợp nhất, lịch sử trên VBPL và nguồn công báo khi cần, thay vì chỉ dựa vào một trường metadata đơn lẻ. [33], [34], [36]

**Bảng 1. Các mốc pháp lý lõi tạo điều kiện cho nghiên cứu theo thời gian**

| **Nhóm văn bản** | **Thế hệ trước**              | **Thế hệ hiện hành trong snapshot**                                                                                             | **Ý nghĩa đối với nghiên cứu**                                                                                                               |
|------------------|-------------------------------|---------------------------------------------------------------------------------------------------------------------------------|----------------------------------------------------------------------------------------------------------------------------------------------|
| Quan hệ lao động | Bộ luật Lao động 10/2012/QH13 | Bộ luật Lao động 45/2019/QH14, hiệu lực 01/01/2021; đã được sửa đổi/bổ sung và bãi bỏ một phần trong các năm sau.               | Tạo truy vấn lịch sử trước/sau 01/01/2021 và kiểm tra nhầm lẫn phiên bản.                                                                    |
| Việc làm/BHTN    | Luật Việc làm 38/2013/QH13    | Luật Việc làm 74/2025/QH15, hiệu lực 01/01/2026                                                                                 | Có điều khoản chuyển tiếp; phù hợp để xây dựng các cặp câu hỏi trước/sau 01/01/2026 và đánh giá truy xuất quy định BHTN theo thời điểm.      |
| Bảo hiểm xã hội  | Luật BHXH 58/2014/QH13        | Luật BHXH 41/2024/QH15, hiệu lực 01/07/2025; cần dùng trạng thái đã sửa đổi/hợp nhất tại snapshot (VBHN 19/VBHN-VPQH năm 2026). | Tạo chuỗi phiên bản 2014 → 2024 → các sửa đổi 2025–2026; đồng thời hỗ trợ kiểm thử quy trình đối chiếu provenance từ nhiều nguồn chính thức. |
| Công đoàn        | Luật Công đoàn 12/2012/QH13   | Luật Công đoàn 50/2024/QH15, hiệu lực 01/07/2025; được sửa đổi bởi Luật 97/2025/QH15 có hiệu lực cùng ngày.                     | Tạo trường hợp sửa đổi gần thời điểm có hiệu lực và kiểm tra version reconstruction.                                                         |
| ATVSLĐ           | —                             | Luật 84/2015/QH13, hiệu lực 01/07/2016; bị bãi bỏ một phần từ 01/07/2025.                                                       | Bổ sung nhánh tai nạn/bệnh nghề nghiệp và quan hệ sửa đổi liên luật với BHXH.                                                                |

## 1.3. Ý nghĩa của đề tài
Về mặt khoa học, đề tài kiểm tra hai giả thuyết cốt lõi có thể đo lường: thứ nhất, đưa thời điểm truy vấn và cấu trúc phiên bản vào retrieval có thể giảm lỗi chọn sai phiên bản trong khi duy trì khả năng thu hồi bằng chứng hợp lệ; thứ hai, khai thác cấu trúc và quan hệ liên văn bản có thể cải thiện khả năng lấy đủ chuỗi bằng chứng cho các câu hỏi cross-document. Nghiên cứu kế thừa nền tảng GraphRAG pháp lý, temporal legal graph và temporal filtering, sau đó tập trung vào việc hiện thực hóa và đánh giá có kiểm soát trong miền pháp luật lao động Việt Nam. [9]–[17]

Về mặt tài nguyên, nếu thực hiện thành công, nghiên cứu có thể tạo một corpus phiên bản hóa quy mô có kiểm soát cho pháp luật lao động, trong đó mỗi đơn vị quy phạm gắn provenance, khoảng hiệu lực và quan hệ rõ ràng. Giá trị cốt lõi của tài nguyên nằm ở độ chính xác của mapping giữa provision identity và provision version, bởi đây là điều kiện để đánh giá point-in-time retrieval một cách tái lập.

Về mặt ứng dụng, sản phẩm hướng tới hỗ trợ tra cứu thông tin pháp luật lao động có căn cứ, hiển thị rõ thời điểm áp dụng, trích dẫn và provenance của bằng chứng. Cơ chế citation, provenance và abstention được tích hợp để hệ thống có thể yêu cầu làm rõ thời điểm hoặc thông báo chưa đủ căn cứ trong những trường hợp evidence chưa đáp ứng ngưỡng tin cậy. Hướng đánh giá kết hợp retrieval, attribution và abstention phù hợp với xu hướng gần đây của statute-centric Legal QA. [16], [18]

# 2. MÔ TẢ BÀI TOÁN
## 2.1. Phát biểu bài toán
Cho câu hỏi tiếng Việt q thuộc phạm vi nghiên cứu, thời điểm tham chiếu t, corpus pháp luật D và biểu diễn cấu trúc–phiên bản–quan hệ G, mục tiêu của hệ thống là truy xuất tập bằng chứng E đáp ứng đồng thời relevance, temporal eligibility và yêu cầu cấu trúc/liên văn bản; sau đó sinh câu trả lời A được ràng buộc bởi E và trả kèm provenance path P cùng trạng thái S.

*F(q, t, D, G) → (A, E, P, S)*

Trong đó, E là tập các provision version có định danh pháp lý rõ ràng; P mô tả đường bằng chứng có thể kiểm chứng, chẳng hạn Khoản A REFERENCES Khoản B hoặc phiên bản V2 REPLACES V1; S biểu diễn trạng thái xử lý như ANSWERED, INSUFFICIENT_EVIDENCE hoặc NEED_TIME_CLARIFICATION. Cấu trúc đầu ra này cho phép người dùng và người đánh giá truy vết trực tiếp từ câu trả lời về căn cứ pháp lý được sử dụng.

Mô hình thời gian của đề tài sử dụng hai lớp thông tin. Lớp thứ nhất là temporal eligibility của provision version, được biểu diễn bằng khoảng hiệu lực. Lớp thứ hai là các điều kiện áp dụng đặc biệt như quy định chuyển tiếp, hiệu lực trở về trước, tạm ngưng hiệu lực hoặc thời điểm phát sinh sự kiện. Các trường hợp thuộc lớp thứ hai được gắn thêm event_time hoặc transition_case để hệ thống có thể xử lý bằng rule/annotation chuyên biệt.

*Active(u,t) = 1 nếu valid_from(u) ≤ t \< valid_to(u); ngược lại Active(u,t) = 0.*

Đối với quy định chuyển tiếp hoặc trường hợp cần thêm thời điểm sự kiện, benchmark sẽ lưu event_time hoặc nhãn transition_case. Những trường hợp này được đánh giá riêng nhằm phân biệt năng lực truy xuất theo khoảng hiệu lực với năng lực xử lý điều kiện chuyển tiếp của quy phạm.

## 2.2. Đầu vào và đầu ra của bài toán
Đầu vào trực tuyến tối thiểu là (q,t). Trong benchmark, t được cung cấp dưới dạng ngày YYYY-MM-DD nhằm tách lỗi temporal parsing khỏi lỗi retrieval. Trong prototype, nếu câu hỏi dùng từ như “hiện nay”, t có thể được chuẩn hóa thành ngày snapshot của corpus; nếu câu hỏi phụ thuộc thời gian nhưng không xác định được mốc, hệ thống yêu cầu người dùng bổ sung. Trường event_time là tùy chọn đối với câu hỏi có điều khoản chuyển tiếp.

**Bảng 2. Schema đầu vào/đầu ra dự kiến**

| **Thành phần** | **Kiểu**  | **Ý nghĩa**                                                                |
|----------------|-----------|----------------------------------------------------------------------------|
| question       | text      | Câu hỏi tiếng Việt trong phạm vi pháp luật lao động được nghiên cứu.       |
| query_time     | date      | Mốc thời gian mà hệ thống phải lựa chọn phiên bản quy phạm.                |
| event_time     | date/null | Mốc phát sinh sự kiện pháp lý, chỉ dùng khi transition rule cần phân biệt. |
| answer         | text      | Câu trả lời chỉ tổng hợp từ evidence được chọn.                            |
| citations      | list      | Văn bản, Điều/Khoản/Điểm và version/provenance tương ứng.                  |
| evidence_path  | list      | Các cạnh quan hệ có thể kiểm tra như REFERENCES, AMENDS, REPLACES.         |
| status         | enum      | ANSWERED / ABSTAIN / NEED_TIME.                                            |

## 2.3. Ví dụ minh họa
Một ví dụ quan trọng đến từ Luật Việc làm 74/2025/QH15. Văn bản này có hiệu lực từ 01/01/2026; Điều 54 xác định hiệu lực và việc chấm dứt hiệu lực của Luật Việc làm 38/2013/QH13 theo các ngoại lệ chuyển tiếp, còn Điều 55 quy định các trường hợp chuyển tiếp. Vì vậy, câu hỏi “hồ sơ về chế độ bảo hiểm thất nghiệp được nộp trước 01/01/2026 nhưng đến thời điểm luật mới có hiệu lực vẫn chưa có quyết định thì xử lý theo quy định nào?” đòi hỏi hệ thống nhận biết đồng thời thời điểm, điều khoản chuyển tiếp và trạng thái của hồ sơ, thay vì chỉ lựa chọn văn bản hiện hành tại ngày trả lời. [23], [24]

Ví dụ này cho thấy benchmark cần tách hai lớp đánh giá. Với temporal-validity subset, gold evidence được xác định bởi query_time và khoảng hiệu lực rõ ràng. Với transition subset, gold annotation bổ sung event_time và transition provision. Cách tổ chức này cho phép đánh giá riêng năng lực chọn đúng phiên bản theo thời gian và năng lực xử lý điều khoản chuyển tiếp, từ đó phản ánh chính xác phạm vi của từng thành phần trong hệ thống.

# 3. MỤC TIÊU, ĐỐI TƯỢNG VÀ PHẠM VI NGHIÊN CỨU
## 3.1. Mục tiêu nghiên cứu
Mục tiêu tổng quát là nghiên cứu và xây dựng một pipeline hỏi–đáp pháp luật lao động Việt Nam trong đó retrieval nhận biết cấu trúc quy phạm, quan hệ liên văn bản và thời gian, sau đó đánh giá có kiểm soát xem các thành phần này cải thiện retrieval/citation theo đúng phiên bản hay không so với các baseline không nhận biết thời gian.

Các mục tiêu cụ thể được tổ chức theo thứ tự phụ thuộc để bảo đảm tính liên kết giữa dữ liệu, retrieval, generation và evaluation:

- Xây dựng corpus nghiên cứu có provenance từ nguồn chính thức, tách cấu trúc Điều/Khoản/Điểm và tái dựng provision versions cho các họ luật lõi cùng văn bản sửa đổi/thay thế trực tiếp.

- Xây dựng các baseline sparse, dense, hybrid và reranking trên cùng snapshot corpus; đánh giá thêm granularity Điều so với Khoản thay vì mặc định Khoản luôn tốt hơn.

- Đề xuất và kiểm nghiệm temporal eligibility filtering kết hợp graph expansion có kiểm soát cho câu hỏi point-in-time và cross-document.

- Xây gold benchmark có query_time, exact provision version và một tập con transition/cross-document; đánh giá retrieval, citation/version correctness và answer correctness.

- Xây prototype end-to-end với generator cố định và cơ chế abstention để kiểm tra tác động của chất lượng evidence tới câu trả lời. Fine-tuning retriever bằng temporal hard negatives được xem là mục tiêu mở rộng khi dữ liệu và thời gian cho phép.

## 3.2. Đối tượng nghiên cứu
Đối tượng nghiên cứu chính là quá trình truy xuất và tổng hợp bằng chứng từ văn bản quy phạm pháp luật tiếng Việt có cấu trúc phân cấp và thay đổi theo thời gian. Đơn vị phân tích gồm document, provision identity, provision version và relation. Mô hình ngôn ngữ sinh đóng vai trò downstream được giữ tương đối ổn định để đo tác động của retrieval; trọng tâm kỹ thuật và thực nghiệm của đề tài nằm ở representation, retrieval, evidence selection và evaluation.

Ở góc độ phương pháp, các biến can thiệp chính là granularity của đơn vị truy xuất, temporal filtering và graph expansion/reranking. Các biến đầu ra là độ phủ gold evidence, tỷ lệ chọn sai phiên bản, chất lượng citation và độ đúng câu trả lời. Cấu trúc này cho phép thực hiện ablation có ý nghĩa thay vì chỉ so một “hệ thống tổng hợp” với một RAG đơn giản.

## 3.3. Phạm vi nghiên cứu
Phạm vi nội dung được định nghĩa là Bộ luật Lao động và các quy định trung ương liên kết trực tiếp đến quan hệ lao động, việc làm/bảo hiểm thất nghiệp, bảo hiểm xã hội, an toàn vệ sinh lao động và công đoàn. Corpus tập trung vào các văn bản lõi, văn bản sửa đổi/thay thế và các nghị định, thông tư có quan hệ trực tiếp với các nhóm này, qua đó hình thành một miền pháp luật lao động đủ rộng cho cross-document QA nhưng vẫn kiểm soát được annotation và provenance.

Corpus lõi dự kiến gồm các họ văn bản ở Bảng 1 cùng các nghị định, thông tư được dẫn chiếu hoặc quy định chi tiết, với điều kiện có nguồn chính thức và provenance rõ ràng. Giai đoạn đầu tập trung vào văn bản trung ương; văn bản địa phương, án lệ, bản án và nội dung tư vấn thương mại chỉ được dùng như nguồn tham khảo ngoài gold legal status khi phù hợp. Snapshot dữ liệu dự kiến được đóng băng ở một ngày được ghi trong manifest corpus, ban đầu là 30/07/2026, để mọi thực nghiệm sử dụng cùng trạng thái dữ liệu.

Về thời gian lịch sử, corpus ưu tiên giai đoạn từ các thế hệ luật tiền nhiệm còn cần cho đối chiếu, xấp xỉ 2013/2015, đến snapshot 2026. Phạm vi này đủ để hình thành các cặp trước/sau sửa đổi và các câu hỏi lịch sử có ý nghĩa. Các trường hợp hồi tố, tạm ngưng hiệu lực, hiệu lực một phần hoặc chuyển tiếp phức tạp được đưa vào gold set khi có thể xác minh bằng văn bản chính thức và reviewer pháp lý.

## 3.4. Câu hỏi nghiên cứu dự kiến
RQ1. Trên các câu hỏi có mốc thời gian rõ ràng, các baseline không nhận biết phiên bản phát sinh lỗi wrong-version ở mức nào, và temporal eligibility filtering giảm lỗi này đến đâu trong khi vẫn bảo toàn gold active evidence recall?

RQ2. Structure-aware indexing và graph expansion có kiểm soát có cải thiện complete evidence retrieval cho câu hỏi cần nhiều Điều/Khoản hoặc nhiều văn bản so với flat article retrieval hay không?

RQ3. Khi giữ generator và prompt cố định, cải thiện evidence retrieval có làm tăng exact citation/version accuracy và answer correctness, đồng thời giảm stale/wrong-version claims hay không?

RQ4 (mở rộng). Temporal hard-negative training, trong đó phiên bản cũ/mới tương đồng ngữ nghĩa nhưng sai thời điểm được dùng làm negative, có giúp retriever/reranker phân biệt các provision versions tốt hơn không? RQ4 chỉ thực hiện sau khi RQ1–RQ3 và gold data đã ổn định.

# 4. DỮ LIỆU DỰ KIẾN SỬ DỤNG
## 4.1. Nguồn dữ liệu
Nguồn chính để xây corpus là các nguồn pháp lý chính thức và được đối chiếu chéo. VBPL được dùng để lấy toàn văn, metadata cấp văn bản, lịch sử và các liên kết văn bản; Cổng Hệ thống văn bản của Chính phủ/Công báo điện tử được dùng để đối chiếu bản ký, văn bản hợp nhất và mốc hiệu lực của các luật lõi. Bộ Pháp điển được dùng như nguồn cross-check cho tập quy phạm trung ương đang còn hiệu lực tại trạng thái hiện hành. Pháp lệnh 03/2012/UBTVQH13 định nghĩa pháp điển là việc rà soát, tập hợp và sắp xếp các quy phạm còn hiệu lực trong văn bản trung ương, vì vậy Bộ Pháp điển đặc biệt hữu ích cho current-state validation. Gold label được xác lập bằng cách đối chiếu metadata với văn bản gốc, văn bản sửa đổi/hợp nhất và provenance tương ứng. [21]–[36]

Các dataset học thuật hiện có được sử dụng ở vai trò bổ trợ cho model initialization, seed questions và external evaluation tùy khả năng truy cập và license. VLQA có thể cung cấp câu hỏi seed/current-law retrieval khi tài nguyên phát hành cho phép; DRILL phù hợp cho external article-retrieval comparison; ViLegalLM cung cấp model/corpus/checkpoint; ViLegalNLI hỗ trợ thử nghiệm entailment/citation support; VLegal-Bench cung cấp benchmark tham chiếu về cấu trúc và temporal reasoning. Việc sử dụng từng nguồn sẽ tuân theo tài nguyên công bố thực tế và điều khoản sử dụng tại thời điểm triển khai. [5]–[9]

## 4.2. Đặc điểm và quy mô dự kiến
Quy mô corpus sẽ được xác định bằng inventory theo phạm vi miền: thu thập toàn bộ các phiên bản cần thiết của các họ luật lõi, các văn bản sửa đổi/thay thế trực tiếp để phục hồi lịch sử quy phạm, sau đó bổ sung các văn bản hướng dẫn có liên kết rõ và provenance được xác minh. Kết quả pilot sẽ báo cáo số document, provision identity, provision version và relation thực tế, từ đó chốt quy mô triển khai phù hợp với nguồn lực annotation.

Đối với benchmark gold, mục tiêu thiết kế ban đầu là khoảng 300–500 câu hỏi được review thủ công, phục vụ đánh giá chất lượng retrieval và QA. Kích thước cuối cùng sẽ được điều chỉnh sau pilot theo chi phí annotation và độ phủ các strata: current, historical, temporal contrast, cross-document, transition và abstention. Synthetic queries, nếu được sử dụng để huấn luyện retriever, sẽ được quản lý như một training resource riêng biệt với held-out gold test; nghiên cứu trước tại Việt Nam cho thấy synthetic query generation kết hợp contrastive learning và hard negatives là hướng khả thi cho legal retrieval. [20]

**Bảng 3. Mô hình dữ liệu nghiên cứu dự kiến**

| **Bảng/đối tượng** | **Trường chính**                                                                      | **Vai trò**                                                                        |
|--------------------|---------------------------------------------------------------------------------------|------------------------------------------------------------------------------------|
| document           | doc_id, số ký hiệu, loại VB, cơ quan, issued/effective dates, source URL              | Provenance và metadata cấp văn bản.                                                |
| provision_identity | provision_id, level, article/clause/point, parent, normalized path                    | Định danh ổn định của vị trí quy phạm qua nhiều phiên bản.                         |
| provision_version  | version_id, provision_id, text, valid_from, valid_to, source span, review_status      | Đơn vị retrieval theo thời điểm; lưu riêng từng phiên bản để hỗ trợ historical QA. |
| relation           | src_version, dst, type, interval, asserted_in, provenance_span, review_status         | Cạnh REFERENCES, AMENDS, REPLACES, REPEALS và cạnh triển khai được xác minh.       |
| qa_gold            | qid, question, query_time, event_time, gold_versions, evidence_path, answer, category | Tập đánh giá point-in-time và multi-evidence.                                      |

Một điểm thiết kế quan trọng là tách provision identity khỏi provision version. Provision identity lưu “đường pháp lý” ổn định của Điều/Khoản/Điểm; provision version lưu nội dung cụ thể cùng khoảng thời gian hiệu lực. Cách tách này tương thích với tư tưởng Work/Expression của SAT-Graph RAG và được giản lược thành schema có thể kiểm chứng, phù hợp với mục tiêu thí nghiệm của đề tài. [14]

## 4.3. Mục đích sử dụng dữ liệu
Corpus chính thức được dùng cho ba mục đích: (i) tạo chỉ mục BM25/dense và graph cho retrieval; (ii) xây gold provision versions/relations cho benchmark; và (iii) cung cấp evidence có provenance cho generator. Các dữ liệu học thuật hiện hữu được khai thác theo đúng vai trò của chúng, chẳng hạn khởi tạo model, huấn luyện bổ trợ, tạo seed questions hoặc external evaluation. VLQA, với current-law expert annotation, được sử dụng như nguồn đối chiếu và benchmark nền thay vì thay thế cho gold historical version của đề tài. [5]

Quy trình dữ liệu dự kiến gồm: inventory và khóa snapshot; chuẩn hóa định danh văn bản; parse cấu trúc; trích candidate relations bằng rule/regex và metadata; tái dựng version; human audit; sau đó xây benchmark. LLM có thể hỗ trợ phát hiện candidate relation hoặc paraphrase câu hỏi, còn relation pháp lý và gold evidence được xác lập dựa trên source span, provenance và bước kiểm tra của reviewer.

# 5. TỔNG QUAN NGHIÊN CỨU LIÊN QUAN
## 5.1. Các nghiên cứu và phương pháp liên quan
Nền tảng IR của đề tài gồm BM25 cho sparse retrieval, dense passage retrieval cho semantic matching và Reciprocal Rank Fusion (RRF) để hợp nhất các ranked list không cùng thang điểm. BM25 là mô hình xác suất kinh điển; DPR chứng minh khả năng học dual-encoder dense retrieval cho open-domain QA; RRF là phương pháp fusion dựa trên thứ hạng. Các phương pháp này tạo thành bộ baseline và các mô-đun nền cho thiết kế thực nghiệm. [2]–[4]

Trong Legal QA quốc tế, COLIEE là một lineage quan trọng cho statute retrieval và entailment. COLIEE 2025 có Task 3 về retrieval điều luật từ Japanese Civil Code và Task 4 về entailment/QA dựa trên các điều truy xuất; test Task 3 có cả câu hỏi cần một, hai và ba điều luật, cho thấy multi-evidence retrieval là một bài toán chuẩn hóa trong legal IR. [19]

Các công trình gần đây làm rõ ba hướng sát đề tài. SAT-Graph RAG mô hình hóa cấu trúc phân cấp, versioning và provenance của legal norms; TaxFlow triển khai dense–sparse retrieval kèm temporal validity filtering trong luật thuế Ấn Độ; SearchFireSafety đánh giá structure-aware retrieval và hành vi abstain khi bằng chứng statutory bị thiếu; LegalGraphRAG đưa hierarchical legal graph và multi-agent evidence verification vào legal reasoning. Những kết quả này tạo nền tảng trực tiếp cho thiết kế structure-aware, temporal-aware và evidence-grounded của đề tài. [14]–[17]

AQuAECHR cung cấp một benchmark attributed QA trong lĩnh vực ECHR, nhấn mạnh việc câu trả lời phải liên kết tới nguồn. Dù là case-law thay vì statute law, công trình có giá trị phương pháp cho việc tách answer quality khỏi attribution quality. Điều này phù hợp với thiết kế đánh giá của đề tài: exact citation và evidence support phải được chấm độc lập với độ trôi chảy của câu trả lời. [18]

## 5.2. Tình hình nghiên cứu đối với tiếng Việt
VLQA là nguồn trực tiếp nhất cho Vietnamese statutory QA. Dataset gồm 3.129 câu hỏi thực tế và 59.636 điều luật; “Labor and Wages” có 2.440 điều. Corpus dùng Điều làm đơn vị retrieval, bảo toàn cấu trúc document/part/section/chapter và áp dụng expert review để bảo đảm căn cứ “valid and current”. Khoảng 25% dữ liệu được tác giả gán nhóm multi-article reading, tạo nền tham chiếu hữu ích cho cross-reference và multi-evidence retrieval. Đề tài kế thừa nền current-law này và bổ sung query_time, historical provision version cùng exact versioned citations cho point-in-time evaluation. [5]

DRILL 2025/2026 tập trung trực tiếp vào Article Retrieval. Các hệ thống tham gia chủ yếu theo kiến trúc multi-stage retrieve–rerank; bản phân tích mở rộng ghi nhận temporal relations là một failure mode cùng với ngữ cảnh rất dài. Kết quả này tạo cơ sở để đưa lỗi temporal vào evaluation. Do DRILL chủ yếu đánh giá ở Article-level, proposal sẽ kiểm chứng thực nghiệm mức Khoản và biểu diễn phân cấp bằng ablation thay vì giả định trước granularity tối ưu. [6]

ViLegalLM cho thấy hạ tầng model pháp luật tiếng Việt đã phát triển: ViLegalBERT và các ViLegalQwen được continual pretraining trên corpus pháp luật 16 GB, kèm synthetic datasets và hard-negative mining. ViLegalNLI cung cấp 42.012 cặp premise–hypothesis từ văn bản pháp luật chính thức cho entailment/non-entailment. Các nguồn này làm tăng tính khả thi của retriever, reranker và verifier, đồng thời cho phép đề tài tập trung nguồn lực vào dữ liệu phiên bản hóa, retrieval và đánh giá thay vì xây dựng một nền tảng ngôn ngữ lớn từ đầu. [7], [8]

VLegal-Bench mở rộng bức tranh nghiên cứu tiếng Việt ở khía cạnh cấu trúc và thời gian. Benchmark gồm 10.450 mẫu expert-verified, có Legal Schema Recall để kiểm tra quan hệ phân cấp và temporal; error analysis ghi nhận temporal-direction confusion, recency blindness và lỗi granularity. Phần agentic RAG của công trình sử dụng metadata như enactment/amendment status và temporal filtering để ưu tiên văn bản phù hợp tại reference time. Đồng thời, limitation về tính tĩnh của benchmark gợi mở nhu cầu đối với các thiết lập point-in-time có gold provision version và snapshot được quản lý chặt chẽ. [9]

Ở lớp knowledge representation, nghiên cứu ontology/linked data của Ngo và cộng sự xây mô hình ontology knowledge map cho kho văn bản pháp luật Việt Nam và nêu trực tiếp vấn đề văn bản sau có thể thay đổi hoặc vô hiệu văn bản trước. Nguyen và cộng sự đã xây intelligent search system cho resume và labor law, trong đó có ngữ cảnh trợ cấp thất nghiệp. SBV-LawGraph 2026 kết hợp sparse–dense retrieval, reranking và relationship retrieval trên knowledge graph của văn bản Ngân hàng Nhà nước. Một nghiên cứu khác năm 2026 áp dụng Graph-RAG cùng self-reflection cho Vietnamese labor-law QA. Các công trình này xác lập nền tảng quan trọng cho việc tiếp tục nghiên cứu retrieval nhận biết phiên bản, liên văn bản và thời điểm trong miền lao động. [10]–[13]

**Bảng 4. Đối chiếu các công trình gần nhất với khoảng trống của đề tài**

| **Công trình**         | Đóng góp liên quan                                                                                   | Liên hệ với đề tài                                                                                                                                                     |
|------------------------|------------------------------------------------------------------------------------------------------|------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| VLQA [5]             | Real-world Vietnamese LQA; expert validation; article retrieval; current-law corpus.                 | Cung cấp nền QA và article-level gold; đề tài mở rộng theo hướng query_time, historical provision version và version-aware citation.                                   |
| DRILL [6]            | Vietnamese Article Retrieval; multi-stage retrieve–rerank; phân tích temporal-relations errors.      | Cung cấp baseline article retrieval và bằng chứng về temporal failure; đề tài phát triển provision version reconstruction và wrong-version evaluation.                 |
| VLegal-Bench [9]     | Temporal/hierarchical schema tasks; historical versions trong KG; agentic RAG có temporal filtering. | Cung cấp schema/historical KG và temporal-aware agentic retrieval; đề tài tập trung vào labor-law point-in-time evidence retrieval và version-aware citation ablation. |
| SBV-LawGraph [12]    | Hybrid retrieval + legal KG relations cho văn bản SBV.                                               | Cung cấp kiến trúc hybrid + KG retrieval trong pháp luật Việt Nam; đề tài chuyển trọng tâm sang query-time historical version retrieval của pháp luật lao động.        |
| Labor Graph-RAG [13] | Graph-RAG + self-reflection để giảm hallucination trong câu hỏi luật lao động.                       | Cung cấp hướng Graph-RAG + self-reflection cho luật lao động; đề tài bổ sung trọng tâm versioned evidence retrieval và date-anchored evaluation.                       |
| SAT-Graph RAG [14]   | Formal hierarchical/temporal legal graph và deterministic primitives.                                | Cung cấp mô hình hierarchical/temporal legal graph; đề tài hiện thực hóa và đánh giá thực nghiệm trên Vietnamese labor-law benchmark với exact version metrics.        |
| TaxFlow [15]         | Hybrid legal RAG có temporal validity filtering.                                                     | Cung cấp temporal validity filtering; đề tài mở rộng đánh giá wrong-version/false-exclusion kết hợp cross-document graph trong bối cảnh Việt Nam.                      |

## 5.3. Hạn chế và khoảng trống nghiên cứu
Từ tổng quan tài liệu, đề tài tập trung vào giao điểm của bốn thành phần có ý nghĩa trực tiếp đối với hỏi–đáp pháp luật lao động: biểu diễn quy phạm theo phiên bản có provenance; truy xuất theo mốc thời gian ở cấp provision; khai thác quan hệ liên văn bản; và đánh giá version-aware bằng gold evidence. Khoảng trống nghiên cứu được định vị ở nhu cầu tích hợp các thành phần này trong một thiết lập thực nghiệm thống nhất cho Vietnamese labor-law QA, với query_time, exact provision version, cross-document evidence path và các chỉ số đánh giá riêng cho lỗi phiên bản.

Trên cơ sở đó, nghiên cứu dự kiến xây dựng corpus được phiên bản hóa ở cấp quy phạm và gắn provenance; thiết kế các câu hỏi temporal có query_time cùng gold provision version; đánh giá retrieval đồng thời theo relevance, khả năng chọn đúng phiên bản và mức độ thu hồi đầy đủ chuỗi bằng chứng; đồng thời xây dựng hệ thống end-to-end trả về câu trả lời kèm exact versioned citations. Thiết lập này tạo điều kiện kiểm chứng định lượng tác động của cấu trúc, quan hệ liên văn bản và hiệu lực thời gian trong một miền pháp luật cụ thể.

Cơ sở cho hướng nghiên cứu đến từ các kết quả đã công bố: VLegal-Bench ghi nhận recency blindness và temporal-relation errors; VLQA nhấn mạnh current-law expert validation; DRILL xác định temporal relations là một failure mode; trong khi SAT-Graph RAG, TaxFlow và các nghiên cứu structure-aware statutory QA cho thấy versioning, temporal filtering và evidence structure có ảnh hưởng trực tiếp đến chất lượng legal retrieval. Đề tài kế thừa các kết quả này để xây dựng một evaluation setup có kiểm soát cho miền pháp luật lao động Việt Nam. [5], [6], [9], [14]–[16]

# 6. HƯỚNG TIẾP CẬN VÀ ĐÁNH GIÁ DỰ KIẾN
## 6.1. Hướng tiếp cận
Hệ thống được chia thành pha offline và online. Pha offline tạo substrate dữ liệu: thu thập văn bản chính thức; chuẩn hóa số ký hiệu và nguồn; parse cấu trúc; trích relation candidate; tái dựng provision versions; audit; tạo sparse/dense indexes và graph. Pha online nhận q,t; xác định candidate universe theo temporal eligibility; chạy hybrid retrieval; mở rộng graph khi cần; rerank; đóng gói evidence; sinh câu trả lời; sau đó kiểm tra citation và quyết định ANSWERED hay abstain.

```mermaid
flowchart LR
    Q["Câu hỏi q + mốc thời gian t"] --> P["Chuẩn hóa truy vấn & temporal parsing"]
    P --> T["Temporal eligibility trên provision versions"]
    T --> H["Hybrid retrieval: BM25 + Dense + RRF"]
    H --> R["Rerank + chọn bằng chứng"]
    R --> G["Graph expansion: REFERENCES / AMENDS / ..."]
    G --> C["Context có provenance"]
    C --> L["Generator cố định + citation"]
    L --> V["Verify / Abstain → Answer + Evidence"]
    G --> T
    H --> G

    OFF["Kho dữ liệu offline: văn bản chính thức → Điều/Khoản/Điểm → provision identity/version → quan hệ có provenance"]
```

*Hình 1. Pipeline nghiên cứu dự kiến. Temporal validity được áp trên provision versions; graph expansion và generation chỉ làm việc trên evidence có provenance.*

Ở tầng cấu trúc, Article-level được dùng làm baseline vì VLQA và DRILL chủ yếu sử dụng Điều làm đơn vị retrieval. Khoản được chọn làm candidate primary granularity và được kiểm chứng bằng ablation giữa ba thiết lập: Article; Clause/Khoản; và hierarchical context, trong đó hệ thống truy xuất Khoản nhưng mang theo tiêu đề/ngữ cảnh Điều cha. Điểm được tách thành node riêng khi có sửa đổi, dẫn chiếu trực tiếp hoặc khi gold question yêu cầu mức hạt mịn này. [5], [6]

Ở tầng temporal, mỗi version được gắn valid_from/valid_to dựa trên nguồn đã kiểm chứng hoặc nhãn uncertainty. Nghiên cứu dự kiến so sánh pre-filter trước semantic ranking với post-retrieval temporal masking để đo trade-off giữa recall, độ chính xác phiên bản và chi phí xử lý. Các transition cases được quản lý bằng rule/annotation riêng để phản ánh đúng các điều kiện vượt ra ngoài khoảng hiệu lực đơn giản.

Ở tầng retrieval, BM25 và dense retriever chạy song song; ranked list được hợp nhất bằng RRF để xử lý khác biệt giữa các thang điểm. Top candidates được mở rộng 1-hop theo REFERENCES và các relation có ý nghĩa trực tiếp; 2-hop được kích hoạt theo điều kiện để kiểm soát graph explosion. Cross-encoder hoặc instruction reranker xếp hạng lại dựa trên question, candidate text, legal path, query_time và relation context. Model cụ thể được lựa chọn trên dev set theo cùng một protocol đánh giá. [2]–[4]

Ở tầng generation, cùng một generator và prompt template được giữ cố định giữa các phương pháp retrieval chính nhằm kiểm soát biến thực nghiệm. Prompt yêu cầu câu trả lời dựa trên evidence và kèm citation chính xác; khi evidence chưa đủ hoặc còn xung đột chưa được resolve, hệ thống kích hoạt abstention. ViLegalNLI có thể được thử như một evidence-support verifier bổ trợ, trong khi held-out evaluation cuối sử dụng annotation và human review. [8], [16], [18]

Fine-tuning retriever bằng temporal hard negatives là nhánh mở rộng của phương pháp. Positive là version gold tại thời điểm t; negative có thể là phiên bản cùng provision identity nhưng đã hết hoặc chưa có hiệu lực tại t, hoặc một Khoản gần nghĩa nhưng không hỗ trợ câu hỏi. Hướng synthetic queries và hard-negative mining đã cho kết quả tích cực trong Vietnamese legal retrieval; đề tài sẽ kiểm tra liệu bổ sung yếu tố thời gian vào hard-negative construction có cải thiện khả năng phân biệt các phiên bản gần nghĩa hay không. [20]

## 6.2. Baseline/phương pháp so sánh dự kiến
**Bảng 5. Các baseline và biến thể thực nghiệm**

| **Mã**       | **Phương pháp**                                            | **Mục đích so sánh**                                                      |
|--------------|------------------------------------------------------------|---------------------------------------------------------------------------|
| B0           | BM25 – Article level                                       | Sparse lexical baseline; kiểm tra exact legal terms/numbers.              |
| B1           | Dense – Article level                                      | Semantic baseline.                                                        |
| B2           | Hybrid BM25 + Dense + RRF                                  | Hybrid retrieval baseline để đo lợi ích của lexical + semantic fusion.    |
| B3           | B2 + reranker                                              | Đo lợi ích reranking trước khi thêm cấu trúc/thời gian.                   |
| B4           | Structure-aware retrieval (Article/Khoản ablation)         | Đo tác động của granularity và hierarchy.                                 |
| B5           | Structure + graph expansion (temporal-naïve)               | Đo đóng góp của cross-document graph trước khi thêm temporal eligibility. |
| P1           | Structure + graph + temporal eligibility + reranking       | Phương pháp chính của đề tài.                                             |
| P2, tùy chọn | P1 + retriever/reranker huấn luyện temporal hard negatives | Kiểm tra RQ4 nếu dữ liệu và thời gian cho phép.                           |

Mọi baseline sử dụng cùng snapshot corpus, cùng split benchmark và, khi đánh giá end-to-end, cùng generator. Thiết kế này giúp quy chênh lệch kết quả về các thành phần retrieval, structure và temporal module. Với graph ablation, nghiên cứu báo cáo đồng thời mức cải thiện trên multi-hop subset cùng precision và latency để đánh giá đầy đủ trade-off của graph expansion.

## 6.3. Phương pháp đánh giá dự kiến
Đánh giá bắt đầu từ chất lượng dữ liệu vì độ tin cậy của temporal retrieval phụ thuộc trực tiếp vào cấu trúc, quan hệ và metadata thời gian. Trước khi đánh giá retrieval, một tập audit được xây dựng để chấm việc tách Điều/Khoản/Điểm, valid_from/valid_to và relation extraction. Relation extraction được báo cáo bằng Precision/Recall/F1 trên tập gán nhãn thủ công; metadata thời gian được báo cáo bằng exact field agreement và tỷ lệ uncertainty. Các chỉ số retrieval và generation sau đó được diễn giải trên nền substrate đã được kiểm chứng này.

**Bảng 6. Nhóm chỉ số đánh giá dự kiến**

| **Tầng**       | **Chỉ số chính**                                                                                                  | **Giải thích**                                                                             |
|----------------|-------------------------------------------------------------------------------------------------------------------|--------------------------------------------------------------------------------------------|
| Dữ liệu        | Segmentation accuracy/F1; temporal-field exact accuracy; relation P/R/F1                                          | Kiểm tra chất lượng graph/version substrate.                                               |
| IR chung       | Recall@k, MRR@k, nDCG@k                                                                                           | So sánh relevance ranking với literature IR.                                               |
| Multi-evidence | All-gold-hit / complete evidence recall; multi-hop recall                                                         | Một query chỉ thành công khi lấy đủ tập bằng chứng cần thiết.                              |
| Temporal       | Wrong-Version Retrieval Rate; Active-Version Accuracy@1; Temporal Violation Rate@k; Gold Active Evidence Recall@k | Đo đồng thời khả năng chọn đúng phiên bản và khả năng giữ lại đầy đủ gold active evidence. |
| Graph          | Reference-chain coverage; relation-aware gain                                                                     | Đo giá trị của graph expansion trên subset cross-document.                                 |
| Generation     | Answer correctness; citation exactness; citation support; wrong-version claim rate                                | Tách nội dung câu trả lời khỏi citation/version correctness.                               |
| Abstention     | Precision/Recall hoặc selective risk–coverage                                                                     | Đánh giá khả năng nhận diện các trường hợp thiếu bằng chứng hoặc mơ hồ về thời điểm.       |

Đối với temporal retrieval, đánh giá cần đồng thời đo hai chiều: khả năng loại bằng chứng sai phiên bản và khả năng giữ lại đầy đủ gold evidence hợp lệ. Vì vậy, ngoài Temporal Violation Rate, nghiên cứu sử dụng Gold Active Evidence Recall và false-exclusion rate. Trên temporal contrast pairs, cùng một vấn đề được hỏi tại t1 và t2; hệ thống phải chọn đúng version/citation tương ứng, qua đó kiểm tra mức độ nhạy thực sự của retrieval đối với thời gian.

Đối với human evaluation, held-out test dự kiến được hai người gán nhãn độc lập khi nguồn lực cho phép, sau đó adjudication bởi reviewer có năng lực pháp lý. Checklist tối thiểu gồm: answer correctness; citation tồn tại; citation đúng Article/Khoản/Điểm và version; evidence có hỗ trợ trực tiếp mệnh đề chính; và abstention có phù hợp hay không. Báo cáo agreement bằng Cohen’s kappa cho nhãn phân loại hoặc exact agreement cho citation/version; LLM-as-a-judge chỉ được dùng như metric phụ.

Để tăng độ tin cậy của kết luận, các phép so sánh chính dự kiến kèm khoảng tin cậy bằng paired bootstrap trên query-level metrics. Với các outcome nhị phân theo từng câu như citation đúng/sai hoặc answer đúng/sai, McNemar test có thể được sử dụng cho các cặp hệ thống. Kết luận về giả thuyết nghiên cứu sẽ dựa trên kết quả held-out test, độ bất định thống kê và phân tích lỗi.

**Bảng 7. Kiểm tra tính logic giữa câu hỏi nghiên cứu, dữ liệu, phương pháp và đánh giá**

| **RQ**     | **Dữ liệu cần**                                    | **Biến can thiệp**                             | **Chỉ số chính**                                                     |
|------------|----------------------------------------------------|------------------------------------------------|----------------------------------------------------------------------|
| RQ1        | Temporal/current contrast, gold provision versions | Temporal-naïve vs temporal eligibility         | Wrong-Version Rate; Gold Active Evidence Recall; AVA@1               |
| RQ2        | Cross-article/cross-document gold evidence paths   | Flat vs structure-aware vs graph expansion     | Complete Evidence Recall; Multi-hop Recall; nDCG                     |
| RQ3        | Held-out QA có answer + exact citations            | Giữ generator cố định, thay evidence pipeline  | Answer correctness; citation exactness/support; wrong-version claims |
| RQ4 (opt.) | Synthetic/curated temporal hard-negative pairs     | Base retriever vs temporal-hard-negative tuned | Version discrimination; retrieval metrics trên temporal subset       |

# 7. KẾT QUẢ VÀ ĐÓNG GÓP DỰ KIẾN
## 7.1. Kết quả dự kiến
Kết quả thứ nhất là một corpus nghiên cứu pháp luật lao động có snapshot và provenance rõ ràng, chứa cấu trúc phân cấp, provision identities, provision versions và các quan hệ đã được audit. Quy mô cuối cùng được xác định sau bước inventory; tiêu chí ưu tiên là độ chính xác của version mapping, relation và provenance để bảo đảm khả năng tái lập thực nghiệm.

Kết quả thứ hai là một benchmark point-in-time được gán query_time và exact evidence version, có các strata current, historical, cross-document, temporal contrast, transition và abstention. Mục tiêu ban đầu 300–500 gold items là kế hoạch nguồn lực; số cuối cùng có thể thay đổi sau pilot và phải công bố rõ guideline, review status và snapshot date.

Kết quả thứ ba là bộ baseline tái lập và pipeline P1 được đánh giá theo RQ1–RQ3. Thực nghiệm dự kiến làm rõ mức cải thiện và trade-off của temporal filtering đối với wrong-version retrieval và active-evidence recall, cũng như tác động của graph expansion đối với multi-evidence retrieval, precision và latency.

Kết quả thứ tư là prototype QA trả về answer, exact citations, as-of date, provenance/evidence path và trạng thái abstention. Prototype đóng vai trò minh họa khả năng tích hợp các thành phần nghiên cứu thành một hệ thống tra cứu có thể kiểm chứng bằng nguồn.

## 7.2. Đóng góp dự kiến
Đóng góp dữ liệu/biểu diễn dự kiến là cách tổ chức một tập pháp luật lao động Việt Nam thành provision identity và provision version có provenance, phục vụ trực tiếp point-in-time retrieval. Phần này kế thừa tư tưởng versioned legal graph quốc tế nhưng cung cấp một implementation/evaluation substrate cho miền tiếng Việt cụ thể.

Đóng góp phương pháp dự kiến là một pipeline retrieval tích hợp biểu diễn cấu trúc, controlled graph expansion, temporal eligibility và reranking trong một protocol thực nghiệm thống nhất. Giá trị phương pháp được xác lập thông qua ablation trên cùng snapshot corpus và cùng benchmark, qua đó định lượng riêng ảnh hưởng của granularity, graph relations, temporal constraints và reranking đối với retrieval pháp luật lao động.

Đóng góp benchmark/evaluation dự kiến là tập câu hỏi có date-anchored gold evidence cùng bộ metric version-aware và error taxonomy cho các lỗi stale evidence, not-yet-effective evidence, missing cross-reference, wrong granularity, transition-rule miss và unsupported synthesis. Việc báo cáo đồng thời wrong-version rate và false-exclusion rate giúp đánh giá cân bằng giữa độ chính xác thời gian và khả năng thu hồi bằng chứng.

Đóng góp thực nghiệm dự kiến là bằng chứng định lượng về tác động của structure, graph và temporality đối với Vietnamese Legal QA trong các nhóm current, historical, cross-document và temporal contrast. Nếu nguồn lực cho phép, nhánh RQ4 sẽ bổ sung đánh giá temporal hard-negative learning như một mở rộng của retriever/reranker.

Tính khả thi của đề tài được đánh giá ở mức tốt nhờ sự tồn tại của nguồn văn bản pháp luật chính thức, benchmark tiếng Việt và các mô hình pháp lý có thể kế thừa. Trọng tâm nguồn lực nằm ở tái dựng sửa đổi một phần, xử lý transition rules và kiểm chứng annotation. Phạm vi văn bản trung ương, snapshot cố định, relation extraction theo hướng rule-first kết hợp human audit và lộ trình ưu tiên corpus/version substrate → retrieval/evaluation → generation giúp kiểm soát khối lượng công việc ở mức phù hợp với TLCN có độ sâu tương đương khóa luận.

# TÀI LIỆU THAM KHẢO
[1] P. Lewis et al., “Retrieval-Augmented Generation for Knowledge-Intensive NLP Tasks,” in Advances in Neural Information Processing Systems 33, 2020, pp. 9459–9474. [https://proceedings.neurips.cc/paper/2020/hash/6b493230205f780e1bc26945df7481e5-Abstract.html](https://proceedings.neurips.cc/paper/2020/hash/6b493230205f780e1bc26945df7481e5-Abstract.html)

[2] S. Robertson and H. Zaragoza, “The Probabilistic Relevance Framework: BM25 and Beyond,” Foundations and Trends in Information Retrieval, 2009. doi: 10.1561/1500000019. [https://doi.org/10.1561/1500000019](https://doi.org/10.1561/1500000019)

[3] V. Karpukhin et al., “Dense Passage Retrieval for Open-Domain Question Answering,” in Proc. EMNLP, 2020, pp. 6769–6781. doi: 10.18653/v1/2020.emnlp-main.550. [https://aclanthology.org/2020.emnlp-main.550/](https://aclanthology.org/2020.emnlp-main.550/)

[4] G. V. Cormack, C. L. A. Clarke, and S. Büttcher, “Reciprocal Rank Fusion Outperforms Condorcet and Individual Rank Learning Methods,” in Proc. SIGIR, 2009, pp. 758–759. doi: 10.1145/1571941.1572114. [https://doi.org/10.1145/1571941.1572114](https://doi.org/10.1145/1571941.1572114)

[5] T.-M. Nguyen et al., “VLQA: The First Comprehensive, Large, and High-Quality Vietnamese Dataset for Legal Question Answering,” arXiv:2507.19995, 2025. [https://arxiv.org/abs/2507.19995](https://arxiv.org/abs/2507.19995)

[6] T.-H.-Y. Vuong et al., “DRILL Shared Task 2025: The Challenge of Deep Retrieval in the Expansive Legal Landscape,” Proc. VLSP 2025, pp. 113–119, 2025; extended analysis in VNU Journal of Science: Computer Science and Communication Engineering, 2026, doi: 10.25073/2588-1086/vnucsce.6463. [https://doi.org/10.25073/2588-1086/vnucsce.6463](https://doi.org/10.25073/2588-1086/vnucsce.6463)

[7] T.-P. Nguyen, Q.-N. Nguyen, and M.-T. Nguyen, “ViLegalLM: Language Models for Vietnamese Legal Text,” Findings of ACL 2026, pp. 36136–36150. doi: 10.18653/v1/2026.findings-acl.1801. [https://aclanthology.org/2026.findings-acl.1801/](https://aclanthology.org/2026.findings-acl.1801/)

[8] N. T.-H. Duong, M. N. Ho, T. V. Huynh, and K. V. Nguyen, “ViLegalNLI: Natural Language Inference for Vietnamese Legal Texts,” arXiv:2605.00116, 2026. [https://arxiv.org/abs/2605.00116](https://arxiv.org/abs/2605.00116)

[9] N. T. Dong et al., “VLegal-Bench: Cognitively Grounded Benchmark for Vietnamese Legal Reasoning of Large Language Models,” arXiv:2512.14554, 2025. [https://arxiv.org/abs/2512.14554](https://arxiv.org/abs/2512.14554)

[10] H. Nguyen et al., “Intelligent Search System for Resume and Labor Law,” PeerJ Computer Science, vol. 10, e1786, 2024. doi: 10.7717/peerj-cs.1786. [https://doi.org/10.7717/peerj-cs.1786](https://doi.org/10.7717/peerj-cs.1786)

[11] H. Q. Ngo, H. D. Nguyen, and N.-A. Le-Khac, “Ontology Knowledge Map Approach Towards Building Linked Data for Vietnamese Legal Applications,” Vietnam Journal of Computer Science, vol. 11, no. 2, pp. 323–342, 2024. doi: 10.1142/S2196888824500015. [https://doi.org/10.1142/S2196888824500015](https://doi.org/10.1142/S2196888824500015)

[12] K. Phan, X.-B. Le, and T. Quan, “SBV-LawGraph: A Hybrid RAG Approach Integrating Knowledge Graph for the State Bank of Vietnam Legal Documents,” in Intelligent Information and Database Systems (ACIIDS 2026), pp. 235–250. doi: 10.1007/978-981-92-0071-9_16. [https://doi.org/10.1007/978-981-92-0071-9_16](https://doi.org/10.1007/978-981-92-0071-9_16)

[13] T. V. Pham et al., “A Self-Reflection Mechanism for Reducing Hallucination in Vietnamese Legal Question Answering Systems,” Scientific Journal of Computer Science, vol. 2, no. 1, pp. 72–80, 2026. doi: 10.64539/sjcs.v2i1.2026.380. [https://doi.org/10.64539/sjcs.v2i1.2026.380](https://doi.org/10.64539/sjcs.v2i1.2026.380)

[14] H. de Martim, “An Ontology-Driven Graph RAG for Legal Norms: A Hierarchical, Temporal, and Deterministic Approach,” Legal Knowledge and Information Systems, 2026. doi: 10.3233/FAIA251598. [https://doi.org/10.3233/FAIA251598](https://doi.org/10.3233/FAIA251598)

[15] V. R. Karna et al., “A Hybrid RAG-LLaMA Framework for Scalable and Accurate Interpretation of Legal Texts,” Applied Artificial Intelligence, vol. 40, no. 1, Art. 2626097, 2026. doi: 10.1080/08839514.2026.2626097. [https://doi.org/10.1080/08839514.2026.2626097](https://doi.org/10.1080/08839514.2026.2626097)

[16] K. Chae et al., “Evaluating Structure-Aware Retrieval and Safety in Statute-Centric Legal QA,” in Proc. ACL 2026, pp. 45553–45573. doi: 10.18653/v1/2026.acl-long.2112. [https://aclanthology.org/2026.acl-long.2112/](https://aclanthology.org/2026.acl-long.2112/)

[17] Z. Chen et al., “LegalGraphRAG: Multi-Agent Graph Retrieval-Augmented Generation for Reliable Legal Reasoning,” in Proc. ACL 2026, pp. 37455–37484. doi: 10.18653/v1/2026.acl-long.1738. [https://aclanthology.org/2026.acl-long.1738/](https://aclanthology.org/2026.acl-long.1738/)

[18] K. Q. Weidinger, S. T.y.s.s, O. Ichim, and M. Grabmair, “AQuAECHR: Attributed Question Answering for European Court of Human Rights,” Findings of ACL 2025, pp. 1418–1447. doi: 10.18653/v1/2025.findings-acl.74. [https://aclanthology.org/2025.findings-acl.74/](https://aclanthology.org/2025.findings-acl.74/)

[19] R. Goebel et al., “The COLIEE 2025 Competition on Legal Information Extraction and Entailment: Overview, Discussion, and Dataset Expansion,” The Review of Socionetwork Strategies, vol. 20, pp. 183–213, 2026. doi: 10.1007/s12626-026-00199-9. [https://doi.org/10.1007/s12626-026-00199-9](https://doi.org/10.1007/s12626-026-00199-9)

[20] S. Pham Tien, H. Nguyen Doan, A. Nguyen Dai, and S. Dinh Viet, “Improving Vietnamese Legal Document Retrieval using Synthetic Data,” in Proc. SOICT 2024, Communications in Computer and Information Science, 2025, pp. 378–393. doi: 10.1007/978-981-96-4291-5_31. [https://doi.org/10.1007/978-981-96-4291-5_31](https://doi.org/10.1007/978-981-96-4291-5_31)

[21] Quốc hội, Bộ luật Lao động số 45/2019/QH14, ban hành ngày 20/11/2019, hiệu lực từ 01/01/2021. Cổng Hệ thống văn bản Chính phủ. [https://vanban.chinhphu.vn/?pageid=27160&docid=198540](https://vanban.chinhphu.vn/?pageid=27160&docid=198540)

[22] Quốc hội, Bộ luật Lao động số 10/2012/QH13, ban hành ngày 18/06/2012, hiệu lực từ 01/05/2013. Cổng Hệ thống văn bản Chính phủ. [https://vanban.chinhphu.vn/?pageid=27160&docid=163542](https://vanban.chinhphu.vn/?pageid=27160&docid=163542)

[23] Quốc hội, Luật Việc làm số 74/2025/QH15, ban hành ngày 16/06/2025, hiệu lực từ 01/01/2026. Cổng Hệ thống văn bản Chính phủ. [https://vanban.chinhphu.vn/?classid=1&docid=214560&pageid=27160&typegroupid=3](https://vanban.chinhphu.vn/?classid=1&docid=214560&pageid=27160&typegroupid=3)

[24] Quốc hội, Luật Việc làm số 38/2013/QH13, ban hành ngày 16/11/2013, hiệu lực từ 01/01/2015. Cổng Hệ thống văn bản Chính phủ. [https://vanban.chinhphu.vn/?pageid=27160&docid=171410](https://vanban.chinhphu.vn/?pageid=27160&docid=171410)

[25] Quốc hội, Luật Bảo hiểm xã hội số 41/2024/QH15, ban hành ngày 29/06/2024, hiệu lực từ 01/07/2025. Cổng Hệ thống văn bản Chính phủ. [https://vanban.chinhphu.vn/?pageid=27160&docid=211199](https://vanban.chinhphu.vn/?pageid=27160&docid=211199)

[26] Quốc hội, Luật Bảo hiểm xã hội số 58/2014/QH13, ban hành ngày 20/11/2014, hiệu lực từ 01/01/2016. Cổng Hệ thống văn bản Chính phủ. [https://vanban.chinhphu.vn/?classid=1&docid=178127&pageid=27160&typegroupid=3](https://vanban.chinhphu.vn/?classid=1&docid=178127&pageid=27160&typegroupid=3)

[27] Quốc hội, Luật An toàn, vệ sinh lao động số 84/2015/QH13, ban hành ngày 25/06/2015, hiệu lực từ 01/07/2016. Cổng Hệ thống văn bản Chính phủ. [https://vanban.chinhphu.vn/?pageid=27160&docid=180606](https://vanban.chinhphu.vn/?pageid=27160&docid=180606)

[28] Quốc hội, Luật Công đoàn số 50/2024/QH15, ban hành ngày 27/11/2024, hiệu lực từ 01/07/2025. Cổng Hệ thống văn bản Chính phủ. https://vanban.chinhphu.vn/?classid=1&docid=212478&pageid=27160&typegroupid=3

[29] Quốc hội, Luật Công đoàn số 12/2012/QH13, ban hành ngày 20/06/2012, hiệu lực từ 01/01/2013. Cổng Hệ thống văn bản Chính phủ. [https://vanban.chinhphu.vn/?pageid=27160&docid=163545](https://vanban.chinhphu.vn/?pageid=27160&docid=163545)

[30] Văn phòng Quốc hội, Văn bản hợp nhất số 54/VBHN-VPQH ngày 11/08/2025, hợp nhất Luật Ban hành văn bản quy phạm pháp luật 64/2025/QH15 và Luật sửa đổi 87/2025/QH15. CSDL quốc gia về văn bản pháp luật. [https://vbpl.vn/TW/Pages/vbpq-thuoctinh-hopnhat.aspx?ItemID=182331&View=0](https://vbpl.vn/TW/Pages/vbpq-thuoctinh-hopnhat.aspx?ItemID=182331&View=0)

[31] Ủy ban Thường vụ Quốc hội, Pháp lệnh số 03/2012/UBTVQH13 về pháp điển hệ thống quy phạm pháp luật, hiệu lực từ 01/07/2013. [https://vbpl.vn/TW/Pages/ivbpq-thuoctinh.aspx?ItemID=27573&Keyword=](https://vbpl.vn/TW/Pages/ivbpq-thuoctinh.aspx?ItemID=27573&Keyword=)

[32] Bộ Tư pháp, “Hướng dẫn tra cứu, sử dụng Bộ Pháp điển Việt Nam,” Cổng thông tin điện tử Pháp điển; Bộ Pháp điển gồm 45 chủ đề và 271 đề mục. [https://phapdien.moj.gov.vn/qt/tintuc/Pages/huong-dan-su-dung-bo-phap-dien.aspx?ItemID=4](https://phapdien.moj.gov.vn/qt/tintuc/Pages/huong-dan-su-dung-bo-phap-dien.aspx?ItemID=4)

[33] Bộ Tư pháp, Cơ sở dữ liệu quốc gia về văn bản pháp luật (VBPL), nguồn tra cứu toàn văn, thuộc tính, lịch sử, văn bản liên quan và lược đồ. Truy cập 30/07/2026. [https://vbpl.vn/](https://vbpl.vn/)

[34] Văn phòng Quốc hội, Văn bản hợp nhất số 19/VBHN-VPQH ngày 12/02/2026 hợp nhất Luật Bảo hiểm xã hội số 41/2024/QH15 và các luật sửa đổi, bổ sung. Công báo điện tử, Công báo số 133/2026. https://congbao.chinhphu.vn/van-ban/van-ban-hop-nhat-so-19-vbhn-vpqh-468972.htm

[35] Quốc hội, Luật số 97/2025/QH15 sửa đổi, bổ sung một số điều của Luật Mặt trận Tổ quốc Việt Nam, Luật Công đoàn, Luật Thanh niên và Luật Thực hiện dân chủ ở cơ sở, ban hành 27/06/2025, hiệu lực 01/07/2025. Cổng Hệ thống văn bản Chính phủ. https://vanban.chinhphu.vn/?docid=214586&orggroupid=1&pageid=27160

[36] Chính phủ, Nghị định số 85/2026/NĐ-CP ngày 25/03/2026 về bảo hiểm hưu trí bổ sung, hiệu lực 10/05/2026; văn bản căn cứ Luật Bảo hiểm xã hội số 41/2024/QH15. Cổng Hệ thống văn bản Chính phủ. https://vanban.chinhphu.vn/?docid=217328&orggroupid=2&pageid=27160
