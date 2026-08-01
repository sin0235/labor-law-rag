Cấu trúc repository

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
│   ├── experiments/             # Thiết kế/thuyết minh thí nghiệm
│   └── references/
│       └── papers/              # Paper và tài liệu tham khảo phục vụ nghiên cứu
│           ├── pdf/             # Bản PDF nguồn
│           └── markdown/        # Bản trích xuất/chuyển ngữ để tra cứu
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