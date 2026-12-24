# Mã xử lý dữ liệu official

| Công đoạn | Nhóm | Điểm vào |
| --- | --- | --- |
| Dựng corpus | [corpus/](corpus/) | [Danh mục](corpus/documents.py), [bóc cấu trúc](corpus/structure.py), [dựng provision](corpus/provisions.py), [dựng unit](corpus/units.py), [hiệu lực](corpus/validity.py) |
| Viện dẫn và quan hệ pháp luật | [legal_relations/](legal_relations/) | [Viện dẫn](legal_relations/citations.py), [quan hệ từ văn bản](legal_relations/relations_build.py), [lược đồ chính thức](legal_relations/relations_official.py), [tác động cấp Điều](legal_relations/amendments.py) |
| Xử lý Q&A và tập train/dev/test | [dataset/](dataset/) | [Tách Q&A](dataset/qa.py), [tạo gold](dataset/gold.py), [chia tập](dataset/split.py), [panel B](dataset/eval_b.py), [cặp train](dataset/train_pairs.py) |
| Truy hồi và tạo ranking | [retrieval/](retrieval/) | [Chỉ mục BM25](retrieval/sparse.py), [exact reference](retrieval/exact_reference.py), [đồ thị mở rộng](retrieval/graph.py), [lọc và gộp Điều](retrieval/ranking.py) |
| Chọn căn cứ và dựng ngữ cảnh | [evidence_selection/](evidence_selection/) | [Chọn evidence](evidence_selection/evidence.py), [mở rộng ngữ cảnh](evidence_selection/context_expand.py), [ngữ cảnh sinh](evidence_selection/generator_context.py) |
| Đo kết quả | [evaluation/](evaluation/) | [Chỉ số truy hồi](evaluation/evaluate.py), [chấm ngữ cảnh](evaluation/context_eval.py) |

Đường dẫn trong bảng dùng để mở file. Tên import và lệnh chạy giữ dạng `labor_law_rag.official.<module>`, ví dụ `from labor_law_rag.official.documents import latest_rows` và `python -m labor_law_rag.official.documents --help`.

Các lệnh điều phối nằm trong [scripts/official_v2](../../../scripts/official_v2/README.md).
