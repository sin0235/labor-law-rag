# Kế hoạch bổ sung notebook r9

Mục tiêu là mở trực tiếp một bản ghi, lần được đến nguồn và code xử lý, rồi dùng kết quả thật để trả lời câu hỏi khi bảo vệ. Hiện có tám notebook phân tích trong [mục lục](README.md#phân-tích-dữ-liệu-r9), cộng notebook dựng dense index B0 và notebook GPU worker Lexi. Giữ số 01–08 và thêm 09–23 dưới `notebooks/analysis/r9/`. Các notebook 09–23 đã được tạo và có liên kết trong [mục lục](README.md#phân-tích-dữ-liệu-r9). Các bảng dưới đây ghi phạm vi dự kiến và mục đích của từng file.

## Thứ tự làm

| Đợt | Notebook | Mục tiêu |
| --- | --- | --- |
| 1 | 09–13 | Demo corpus và dataset từ raw đến gói train, với một ví dụ thật ở từng nhánh. |
| 2 | 14–19 | Giải thích version, graph và toàn bộ đường đi từ checkpoint đến điểm retrieval/rerank. |
| 3 | 20–23 | Đối chiếu gold mở rộng, độ nhạy RRF, benchmark ngoài và kết quả end-to-end. |

## Đợt 1 · Corpus và dataset

| Notebook | Đầu vào | Nội dung và đầu ra khi mở |
| --- | --- | --- |
| `09-nguon-raw-den-unit-r9` | Ledger trong `data/raw/vbpl/r9_archive/`, bản nguồn mà ledger trỏ tới, `documents.jsonl`, `provisions.jsonl`, `units.jsonl`, log và report corpus audit. | Chọn một Điều thật có các cấp con. Hiện URL, locator và đoạn nguồn; đặt cạnh đoạn đã làm sạch, provision và unit xuất cuối. Mỗi bước ghi lệnh hoặc hàm, trường đổi và lý do giữ/cắt. Vẽ số lượng theo chặng có số đếm trong artifact. Đánh dấu đoạn transcript thiếu và phần đối chiếu được từ output. Bổ trợ notebook 01 bằng truy vết từng phép biến đổi. |
| `10-qa-den-gold-r9` | Ledger Chính sách Online, `qa.jsonl`, `gold_candidates.jsonl`, tập r9 và đầu ra review còn lưu. | Lấy một câu có viện dẫn thật. Hiện câu/đáp gốc → viện dẫn tách được → các Điều ứng viên → gold đóng băng; giải thích điều kiện giữ/loại từng ứng viên có bằng chứng. Hiện thêm trường hợp mơ hồ nếu artifact giữ quyết định. Bảng cuối ghi nguồn của từng nhãn và bước tiêu thụ. |
| `11-truy-vet-train-dev-test-r9` | `split.jsonl`, `datasets/dev_b.jsonl`, `datasets/test_b.jsonl`, `datasets/eval_full.jsonl`, train trong gói khớp receipt. | Chọn ba query ID thật, mỗi ID đại diện train, dev, test. Chiếu bản ghi trước và sau split, keys, nhãn và lý do giữ/loại ghi nhận được. Với test, hiện một ranking nhỏ trước/sau áp dụng mask và tính lại một điểm bằng scorer. Notebook 07 giữ thống kê giao tập; notebook này minh họa từng quyết định. |
| `12-synthetic-tu-seed-den-train-r9` | `train_syn.jsonl` theo receipt gói train, output synthetic ở `artifacts/runs/expand/`, code nhóm `scripts/synthetic/`. | Theo một câu synthetic từ unit seed qua sinh, kiểm/gom và đóng gói; với từng bước hiện câu, positive, nhãn và điều kiện. Chọn thêm mẫu nhiều Điều nếu lần nối được. Đếm tỷ trọng theo nhánh từ đúng tập đầu vào và kiểm khóa nối với split đã khóa. |
| `13-positive-negative-va-goi-train-r9` | Train official/syn, `train/pairs.jsonl` và corpus của gói khớp receipt; `clean_negatives.py`, `denoise_negatives.py`, `make_train_package.py`. | Mở một query thật và cạnh nhau các đoạn positive, `N_LEX`, `N_STRUCT`, `N_DENSE` có trong gói. Giải thích vì sao đoạn lọt vào pool, bằng chứng cho việc giữ/gỡ, trainer đọc trường nào, official repeat ảnh hưởng số lượt thế nào. Vẽ phân bố số negative theo query và nhóm. Mẫu bị gỡ cần có trace đầu vào/đầu ra đối chiếu. |

## Đợt 2 · Graph, checkpoint và đánh giá chính

| Notebook | Đầu vào | Nội dung và đầu ra khi mở |
| --- | --- | --- |
| `14-version-dieu-va-eligibility-r9` | `provisions.jsonl`, `provision_expiry_flags.jsonl`, validity của bundle, temporal code đang dùng và receipt snapshot. | Chọn một provision identity có các version. Vẽ mốc thời gian, mở text diff và căn cứ trạng thái; thử ngày trước, tại và sau mốc qua logic hiện có. Hiện đầu vào và kết quả gate theo từng version, kể cả ca UNKNOWN/CONFLICT nếu có bản ghi. Bổ trợ notebook 03 bằng bảng quyết định tại từng ngày. |
| `15-graph-tu-canh-den-evidence-r9` | `relations_official.jsonl`, `article_edges.jsonl`, runtime bundle hoặc trace graph phù hợp. | Chọn một cạnh có locator. Vẽ đồ thị con có hướng với ID, loại cạnh, trạng thái và source span nếu có. Với trace ghi đủ, lần từ seed qua mở rộng và gate đến evidence giữ/loại. Nếu chỉ có snapshot, phần thực thi chỉ minh họa logic qua code trên mẫu và ghi rõ thiếu trace lịch sử. |
| `16-chon-checkpoint-tren-dev-b` | `result/checkpoint/manifest.json`, README checkpoint, configs r9ab và log/metric dev có lineage tương ứng. | Lập bảng backbone, gói train, seed, bước và metric dùng để chọn. Đối chiếu P1 bước 360, mmBERT bước 450 với receipt. Vẽ metric theo bước khi có lịch sử đủ; nếu chỉ có một điểm, hiện điểm và phần log thiếu. |
| `17-q1-b0-c1-tren-eval-full` | `result/ket_qua/q1_2026-11-24/`, điểm rerank trên `eval_full`, per-query Q1 nếu cùng receipt. | Khôi phục các dòng Bảng 4.1–4.3, vẽ Recall theo k. Chọn câu hai hệ cho kết quả khác nhau và mở ranking/gold nếu có. Hiện `in_train` để người xem hiểu phạm vi `eval_full`; dùng scorer và quy tắc của lượt đã chốt. |
| `18-q2-nam-cau-hinh-tren-test-b` | Q2 `with_mmbert/results.json`, per-query tương ứng, receipt checkpoint, `test_b` và kết quả rerank trên test. | So năm cấu hình trong khung C1. Đối chiếu bảng đơn kênh, hợp nhất và rerank theo receipt. Vẽ điểm theo k và chênh lệch theo cặp câu khi có đủ dữ liệu; ghim query ID thật để thấy thứ hạng gold thay đổi. Hiện CI từ lượt chấm hoặc tính bằng phương pháp gốc khi đủ đầu vào. |
| `19-tu-ung-vien-qua-rrf-den-rerank` | Ranking thành phần, pool, điểm rerank và scorer phù hợp cùng một panel. Tra đường dẫn qua TRACE trong gói bàn giao nếu thiếu local. | Dùng hai câu thật có gold tăng và tụt thứ hạng nếu tìm được. Hiện thứ hạng từng kênh → đóng góp RRF → vị trí trong pool → điểm reranker → Điều sau mask/lọc/gộp unit. Vẽ đường đi của gold; phân biệt mất trước pool với đã vào pool nhưng tụt sau rerank. |

## Đợt 3 · Phụ lục và demo hệ thống

| Notebook | Đầu vào | Nội dung và đầu ra khi mở |
| --- | --- | --- |
| `20-gold-goc-va-gold-mo-rong` | Kết quả `score_maxpool_2026-11-26/`, gói review 206 và bản ghi kết quả bổ sung có cùng ID. | Dùng một câu có thay đổi tập Điều được công nhận, đặt hai bộ gold cạnh nhau và tính tác động trên cùng ranking. Đối chiếu Bảng 4.23–4.24. Notebook 08 giữ phần đồng thuận reviewer; notebook này đo tác động của thay đổi gold lên điểm. |
| `21-do-nhay-trong-so-rrf` | `final_results_mega.json`, plan và receipt shard từ thư mục RRF. | Lập bảng tham số và số cấu hình có dữ liệu, vẽ heatmap cho lát cắt giữ cố định các tham số còn lại. Đối chiếu Bảng 4.25/Hình 4.7, ghi thứ tự thời gian chọn cấu hình và đọc CI cùng chênh lệch. |
| `22-doi-chung-ngoai-mien` | Kết quả ALQAC và VMTEB đã chấm trong `result/ket_qua/`. | Lập bảng theo tập con và hệ, hiện mẫu số từng tập, tính weighted aggregate ALQAC và đối chiếu Bảng 4.26. Dùng số liệu tổng hợp của ALQAC theo quy định nguồn; ghi rõ khác biệt task và thước đo khi đối chiếu VMTEB. |
| `23-demo-lexi-tu-query-den-trich-dan` | `artifacts/runs/expand/e2e_audit_2026-12-14/`, bundle web r9, cấu hình và trace đúng lượt. | Mở một câu trả lời có trích dẫn và một ca thiếu bằng chứng hoặc bị loại nếu có. Dựng sơ đồ question → retrieval → graph/temporal → evidence → answer từ trường thực sự được ghi. Liên kết từng citation đến văn bản hoặc provision version nếu trace đủ; hiện vùng trống khi thiếu bước trung gian. |

## Chọn input và nghiệm thu

- Xác nhận biến thể dataset/gói train bằng receipt trước khi lấy mẫu. Cây local có nhiều nhánh `final_*` và `train_package_*`. Các file cần để tái chấm và hướng dẫn khôi phục nằm trong [mục kết quả](../result/README.md#nguồn-thực-nghiệm-của-báo-cáo).
- Mỗi notebook bắt đầu bằng câu giảng viên có thể hỏi, sau đó là bảng input gồm đường dẫn, lượt chạy và khóa nối được dùng. Mỗi phép xử lý có một mẫu thật ngay dưới quy tắc theo thứ tự đầu vào → điều kiện → đầu ra → nơi dùng tiếp, kèm path và ID hoặc số dòng artifact. Mẫu dùng nhiều notebook có cùng ID khi nối được bằng khóa; nếu không, ghi ID mới và phạm vi ví dụ.
- Mỗi notebook có một phần demo ngắn, bảng/biểu đồ có đơn vị và mẫu số, và cell kiểm được một chỉ tiêu hoặc một bản ghi. Với phần thiếu receipt, log hoặc dữ liệu từng câu, ghi nguồn còn thiếu và phạm vi dẫn chứng đã có; chỉ công bố kết quả cho phần đối chiếu được.
- Dùng Jupyter với kernel Python của repo. Chạy lại từ kernel sạch bằng artifact đã lưu, kiểm cả đường dẫn thiếu dữ liệu và đối chiếu số với scorer/receipt. Phân tích mặc định dùng CPU và mẫu nhỏ; tác vụ dựng lại index hoặc inference toàn bộ nằm ngoài đợt này.
- Khi nghiệm thu xong mỗi notebook, gắn liên kết vào [mục lục notebook](README.md). Bằng chứng gốc vẫn tra từ `data/`, `result/` và `artifacts/`. Notebook lưu phần trích và biểu đồ phục vụ demo.

## Phạm vi của bản đã tạo

- Notebook 09–13 đối chiếu bản ghi thật. Notebook 11 đặt thứ tự unit để thử riêng mask bằng scorer. Notebook 13 giải thích nhãn nguồn dựa trên gói đã đóng băng; lý do gỡ từng ứng viên cần trace lọc tương ứng.
- Notebook 14 kiểm hai cận của interval trên một Điều thật. Notebook 03 minh họa định danh version bằng fixture. Muốn đối chiếu nhiều version trên cùng identity cần node và cạnh phiên bản của runtime phù hợp. Notebook 15 vẽ hai đầu của cạnh sửa đổi thật; để xác nhận đường mở rộng đã chạy trên một query cần trace của lượt đó.
- Notebook 16 đối chiếu bước đã chốt với điểm dev; cần lịch sử metric của trainer để vẽ đường cong chọn bước. Notebook 17–18 có điểm per-query, còn thứ hạng từng unit và điểm reranker theo ứng viên cần đầu vào từ gói bàn giao. Notebook 19 hiện đối chiếu pre/post ở mức tổng hợp. Notebook 21 vẽ lát cắt các cấu hình tóm tắt k=60; phần lưới đầy đủ cần output shard.
- Notebook 20 đối chiếu điểm gold mở rộng và mở mẫu phiếu review. Notebook 23 hiện citation và chuỗi stage đã lưu; bản ghi audit dùng để demo cũng có cờ lỗi và ca thiếu bằng chứng.

## Phân tích sâu bổ sung

Các notebook 24–27 lần lượt đọc quy trình chọn RRF, phân rã Q1, phân rã Q2 và hiệu ứng rerank. [Mục lục phân tích sâu](README.md#phân-tích-sâu-kết-quả-và-chọn-rrf).
