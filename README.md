# Hệ thống hỏi đáp pháp luật lao động Việt Nam dựa trên RAG

[Đề cương nghiên cứu](docs/proposal/Research_Proposal_TLCN_RAG_Luat_Lao_Dong_Final.md)

> **Tên tiếng Anh:** Research and Development of a Vietnamese Labor-Law Question Answering System using Structure-, Cross-Document-, and Temporality-Aware RAG

Đây là repository phục vụ **tiểu luận chuyên ngành** về xây dựng hệ thống hỏi đáp pháp luật lao động Việt Nam bằng Retrieval-Augmented Generation (RAG). Hệ thống hướng tới việc truy xuất và trả lời có căn cứ, đồng thời nhận biết:

- **Cấu trúc văn bản:** phần, chương, mục, điều, khoản, điểm và phụ lục;
- **Quan hệ liên văn bản:** văn bản hướng dẫn, viện dẫn, sửa đổi, bổ sung, thay thế hoặc bãi bỏ;
- **Hiệu lực thời gian:** ngày ban hành, ngày có hiệu lực, thời điểm hết hiệu lực và phiên bản quy định phù hợp với thời điểm được hỏi.

> Repository hiện ở giai đoạn khởi tạo. Dataset pháp luật sẽ được bổ sung và phân tích ở giai đoạn tiếp theo.

## 1. Mục tiêu nghiên cứu

1. Xây dựng quy trình thu thập, chuẩn hóa và biểu diễn văn bản pháp luật lao động Việt Nam.
2. Đề xuất chiến lược phân đoạn dữ liệu bảo toàn cấu trúc pháp lý và ngữ cảnh phân cấp.
3. Mô hình hóa các quan hệ viện dẫn và thay đổi hiệu lực giữa nhiều văn bản.
4. Truy xuất đúng quy định áp dụng tại thời điểm của câu hỏi.
5. Sinh câu trả lời tiếng Việt có trích dẫn nguồn, có khả năng từ chối khi thiếu căn cứ.
6. Đánh giá riêng chất lượng truy xuất, chất lượng câu trả lời và độ chính xác của trích dẫn.

## 2. Câu hỏi nghiên cứu dự kiến

- Phân đoạn theo cấu trúc pháp lý có cải thiện retrieval so với chia đoạn theo số token hay không?
- Khai thác quan hệ viện dẫn giữa các văn bản ảnh hưởng thế nào đến độ đầy đủ của bằng chứng?
- Lọc và xếp hạng theo hiệu lực thời gian giúp giảm câu trả lời dựa trên quy định lỗi thời ở mức nào?
- Khi kết hợp cả ba tín hiệu, chất lượng câu trả lời và trích dẫn thay đổi ra sao?

## 3. Kiến trúc dự kiến

```mermaid
flowchart LR
    A["Văn bản pháp luật gốc"] --> B["Thu thập & chuẩn hóa"]
    B --> C["Phân tích cấu trúc"]
    C --> D["Trích xuất quan hệ liên văn bản"]
    D --> E["Chuẩn hóa hiệu lực thời gian"]
    E --> F["Chunking nhận biết cấu trúc"]
    F --> G["Chỉ mục lexical / vector / graph"]
    Q["Câu hỏi + thời điểm áp dụng"] --> H["Phân tích truy vấn"]
    H --> I["Hybrid retrieval & reranking"]
    G --> I
    I --> J["Mở rộng bằng chứng liên quan"]
    J --> K["LLM sinh câu trả lời có trích dẫn"]
    K --> L["Kiểm tra căn cứ & hiệu lực"]
```

Luồng xử lý được chia thành hai phần:

- **Offline:** ingestion → parsing → liên kết văn bản → chuẩn hóa thời gian → chunking → indexing.
- **Online:** phân tích câu hỏi → truy xuất lai → lọc theo thời gian → mở rộng liên kết → rerank → sinh và kiểm tra câu trả lời.

## 4. Cấu trúc repository

```text
TLCN/
├── benchmarks/                  # Gold benchmark, guideline và split được version hóa
├── configs/                     # Cấu hình pipeline và thí nghiệm
├── data/
│   ├── manifests/               # Inventory nguồn, checksum và corpus snapshot
│   ├── raw/                     # Dữ liệu gốc, không chỉnh sửa
│   ├── external/                # Dữ liệu bổ trợ từ nguồn bên ngoài
│   ├── interim/                 # Dữ liệu đang chuẩn hóa/phân tích
│   └── processed/               # Corpus, chunks và relations sẵn sàng sử dụng
├── docs/
│   ├── proposal/                # Đề cương, phạm vi và câu hỏi nghiên cứu
│   ├── architecture/            # ADR, thiết kế hệ thống và schema
│   └── experiments/             # Thiết kế/thuyết minh thí nghiệm
├── notebooks/                   # EDA và thử nghiệm có đánh số
├── scripts/                     # Điểm chạy cho các tác vụ offline/CLI
├── src/labor_law_rag/
│   ├── config/                  # Đọc và kiểm tra cấu hình
│   ├── ingestion/               # Nạp dữ liệu từ các nguồn
│   ├── parsing/                 # Tách cấu trúc điều/khoản/điểm
│   ├── cross_document/          # Trích xuất và duyệt liên kết văn bản
│   ├── temporal/                # Biểu diễn và suy luận hiệu lực
│   ├── chunking/                # Chiến lược phân đoạn văn bản
│   ├── indexing/                # Xây dựng các chỉ mục
│   ├── retrieval/               # Retrieval, filtering và reranking
│   ├── generation/              # Prompting, sinh đáp án và trích dẫn
│   ├── evaluation/              # Metrics và evaluation harness
│   └── api/                     # Giao diện phục vụ hệ thống
├── tests/
│   ├── unit/                    # Kiểm thử đơn vị
│   ├── integration/             # Kiểm thử pipeline
│   └── fixtures/                # Mẫu văn bản nhỏ dùng cho test
├── artifacts/
│   ├── indexes/                 # Chỉ mục sinh ra (không commit)
│   ├── models/                  # Model/checkpoint cục bộ (không commit)
│   ├── reports/                 # Báo cáo và hình biểu diễn tổng hợp
│   └── runs/                    # Config, metrics và prediction theo từng run
├── .env.example
├── .gitignore
├── pyproject.toml
└── README.md
```

## 5. Quy ước dữ liệu

### 5.1. Phân tầng dữ liệu

- `data/manifests/`: inventory nguồn, URL, thời điểm tải, checksum, giấy phép và định danh snapshot.
- `data/raw/`: bản sao nguyên trạng từ nguồn; không sửa thủ công và không ghi đè.
- `data/external/`: ontology, danh mục cơ quan, từ điển viết tắt hoặc dữ liệu hỗ trợ.
- `data/interim/`: kết quả OCR, HTML đã làm sạch, JSON được parse nhưng chưa kiểm định.
- `data/processed/`: corpus chuẩn hóa, chunks và relations sinh theo từng snapshot.
- `benchmarks/`: guideline, gold annotation và split đánh giá được quản lý độc lập với corpus sinh tự động.
- `artifacts/runs/`: đầu ra từng lần chạy, gồm cấu hình đã resolve, metrics và predictions.

Các tệp dữ liệu lớn hoặc có ràng buộc bản quyền **không được commit trực tiếp vào Git**. Mỗi corpus snapshot phải truy ngược được về manifest và phiên bản pipeline. Gold benchmark chỉ được commit khi giấy phép nguồn cho phép; nếu không, commit manifest và script tái dựng.

### 5.2. Metadata tối thiểu cho một văn bản

```json
{
  "document_id": "stable-internal-id",
  "document_number": "45/2019/QH14",
  "document_type": "bo_luat",
  "title": "Bộ luật Lao động",
  "issuing_authority": "Quốc hội",
  "issued_date": "2019-11-20",
  "effective_from": "2021-01-01",
  "effective_to": null,
  "status": "in_force",
  "source_url": "https://...",
  "retrieved_at": "YYYY-MM-DD",
  "checksum": "sha256:..."
}
```

Mỗi đơn vị nội dung sau khi parse cần thêm đường dẫn cấu trúc (`chapter`, `section`, `article`, `clause`, `point`), nội dung nguyên văn và định danh cha/con. Quan hệ liên văn bản cần lưu loại quan hệ, nguồn, đích, phạm vi bị tác động và khoảng hiệu lực nếu xác định được.

## 6. Thiết kế thí nghiệm

Baseline và các biến thể nên được đánh giá trên cùng một tập câu hỏi:

| Hệ thống | Cấu trúc | Liên văn bản | Thời gian |
|---|:---:|:---:|:---:|
| Token-chunk RAG baseline | Không | Không | Không |
| Structure-aware RAG | Có | Không | Không |
| Structure + cross-document RAG | Có | Có | Không |
| Full proposed system | Có | Có | Có |

Nhóm chỉ số dự kiến:

- **Retrieval:** Recall@k, Precision@k, MRR, nDCG và khả năng lấy đủ tập điều khoản làm căn cứ.
- **Answer:** correctness, completeness, faithfulness và mức hữu ích.
- **Citation:** citation precision/recall, entailment và độ chính xác của điều–khoản–điểm.
- **Temporal:** tỷ lệ chọn đúng phiên bản/quy định tại thời điểm được hỏi.
- **System:** latency, chi phí và tỷ lệ từ chối hợp lý.

## 7. Bắt đầu phát triển

Yêu cầu đề xuất: Python 3.11 trở lên.

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -e ".[dev]"
pytest
```

Các thư viện phục vụ LLM, embedding, vector database và graph database sẽ được chọn sau bước khảo sát dataset và thiết kế baseline; việc này giúp tránh phụ thuộc sớm vào một framework cụ thể.

## 8. Quy ước triển khai

- Code tái sử dụng đặt trong `src/`; notebook chỉ dùng cho khám phá và báo cáo nhanh.
- Tất cả thí nghiệm phải có cấu hình, seed, phiên bản corpus và kết quả có thể truy vết.
- Mọi câu trả lời của hệ thống phải chỉ rõ nguồn văn bản và đơn vị cấu trúc được dùng làm căn cứ.
- Không xem mô hình là nguồn pháp lý; hệ thống phải ưu tiên bằng chứng truy xuất được và nêu rõ khi không đủ căn cứ.
- Khi câu hỏi có yếu tố thời gian nhưng không nêu mốc, hệ thống phải làm rõ hoặc công bố mốc thời gian mặc định.

## 9. Lộ trình dự kiến

1. Khảo sát nguồn và lập data manifest.
2. Phân tích chất lượng/định dạng dataset, xây dựng schema chuẩn.
3. Xây parser cấu trúc và kiểm thử trên tập văn bản đại diện.
4. Xây temporal model và đồ thị liên kết văn bản.
5. Xây baseline RAG, sau đó thêm lần lượt ba cơ chế nhận biết.
6. Xây benchmark câu hỏi và thực hiện ablation study.
7. Hoàn thiện API/demo, báo cáo kết quả và giới hạn nghiên cứu.

## 10. Trạng thái hiện tại

- [x] Khởi tạo cấu trúc repository.
- [x] Xác định ranh giới các mô-đun nghiên cứu.
- [ ] Nạp và kiểm kê dataset.
- [ ] Chốt schema dữ liệu sau EDA.
- [ ] Xây dựng baseline và bộ đánh giá.

