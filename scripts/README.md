# Điểm vào CLI của TLCN

Chạy các lệnh dưới đây từ gốc repo. Với công cụ Python import từ `scripts`, dùng dạng module, ví dụ `python -m scripts.evaluation.score_original278_eval --help`. Phần nghiệp vụ dùng lại nằm trong [src/labor_law_rag](../src/labor_law_rag/). Tìm đúng corpus, checkpoint, split và receipt trước khi chạy lại một kết quả đã báo cáo.

| Công việc | Điểm vào |
| --- | --- |
| Thu thập và chuẩn hóa nguồn | [`acquisition/`](acquisition/) chứa crawler VBPL, crawler Q&A và bộ chuyển tài liệu Office giữ provenance. |
| Dựng corpus r9 và các tập train/dev/test | [`official_v2/`](official_v2/README.md) chứa [lệnh dựng từ nguồn](official_v2/corpus/build.sh), [ánh xạ unit](official_v2/corpus/remap_units.py), [tạo dữ liệu nhiều Điều](official_v2/dataset/mix_multi_syn.py) và [đóng gói train](official_v2/dataset/make_train_package.py). |
| Train và tạo index trên Kaggle | [`kaggle/`](kaggle/) chứa [trình dựng kernel train](kaggle/dense_training/build_kernels.py) và [trình đóng gói dense index B0](kaggle/prepare_dense_kaggle.py). |
| Đánh giá r9 | [Chuẩn bị ranking](official_v2/retrieval/prepare_combined.py), [chấm truy hồi](official_v2/retrieval/score_rankings.py), [chấm rerank](official_v2/rerank/score_rerank.py) và [đánh giá ngoài miền](official_v2/external/eval_external.py) đi cùng [quy trình đánh giá](../docs/EVAL_PROTOCOL.md). |
| Chẩn đoán nhãn và điều kiện truy xuất | [`diagnostics/`](diagnostics/) chứa hai CLI chỉ đọc để phân biệt thiếu Điều, thiếu unit và bị chặn ở điều kiện truy xuất. |
| Vận hành Lexi và sinh CSS | [Backend local](serving/run_local_demo.py), [CLI sinh theme](frontend/build_theme.py), [hướng dẫn GPU và web](../notebooks/serving/). |
| Đọc kết quả, vẽ đường huấn luyện | [`reporting/plot_training_curves.py`](reporting/plot_training_curves.py); đầu ra đã chọn cho báo cáo ở [`result/`](../result/). |
| Kiểm kê và ghi nhận trạng thái dự án | [`workspace/inventory_workspace.py`](workspace/inventory_workspace.py) kiểm kê cả file ignore. [`project_state.py`](workspace/project_state.py) cập nhật hai file trạng thái và sinh [CURRENT_STATE](../docs/ai/CURRENT_STATE.md). |

### Công cụ theo nhóm và đường dẫn ổn định

- [`corpus_tools/`](corpus_tools/) chứa chuyển đổi B0, sửa citation lineage, tái parse và các bản vá đồ thị/hiệu lực có receipt.
- [`evaluation/`](evaluation/) chứa công cụ audit nhãn, runner retrieval-only, hợp nhất shard và scorer panel/phép đo lịch sử.
- [`synthetic/`](synthetic/) chứa producer sinh câu một và nhiều Điều. [`serving/`](serving/) chứa backend Lexi local. [`kaggle/`](kaggle/) chứa công cụ đóng gói và nhập index/eval.
- Hai file thực giữ tại gốc là `score_panel.py` và `kaggle_qa_server.py` vì đường dẫn được ghim trong cấu hình panel và snapshot runtime. Chúng hiện cùng nhóm tại [cổng chấm panel](evaluation/score_panel.py) và [trình đóng gói QA Kaggle](kaggle/kaggle_qa_server.py).
- Bốn symlink ở gốc dành cho import của scorer lịch sử: `audit_eval_labels.py`, `score_version_panels.py`, `score_fair_native_eval.py` và `score_fair_temporal_eval.py`. Giữ chúng để các runner cũ tiếp tục import mà không đổi byte của scorer đã ghi checksum. Các lệnh vận hành hiện tại sử dụng đường dẫn theo nhóm.
- Runner rebuild corpus đã lưu còn import `derive_b0_from_c1_units.py` qua đường dẫn gốc. Symlink giữ đường dẫn đó và trỏ về `corpus_tools/`.

Các script tạo gói v49, dựng train tách Điều v51, chuyển review sang catalog cũ và phát hành Lexi trên Kaggle đời trước nằm trong [gói script lịch sử trên Drive](https://drive.google.com/file/d/12X5B5YKw9ItgeN9H-DomcOI9gyjOi860/view). [Manifest khôi phục](https://drive.google.com/file/d/1owGZZvbw-rmeD5pOnk0fQ0buId57fp4g/view) ghi đường dẫn gốc và SHA-256 từng file.
