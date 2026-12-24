# Công cụ corpus official v2 và thực nghiệm r9

| Cần làm | Thư mục | Lệnh thường dùng |
| --- | --- | --- |
| Dựng hoặc sửa corpus, ánh xạ unit | [corpus/](corpus/) | [build.sh](corpus/build.sh), [corpus_fixes.py](corpus/corpus_fixes.py), [remap_units.py](corpus/remap_units.py) |
| Chuẩn bị tập train, ghép synthetic, lọc negative | [dataset/](dataset/) | [fix_train_v2.py](dataset/fix_train_v2.py), [mix_multi_syn.py](dataset/mix_multi_syn.py), [make_train_package.py](dataset/make_train_package.py) |
| Embedding, truy hồi, hợp nhất và chấm Q1/Q2 | [retrieval/](retrieval/) | [prepare_combined.py](retrieval/prepare_combined.py), [rank_dense.py](retrieval/rank_dense.py), [score_rankings.py](retrieval/score_rankings.py) |
| Dựng pool, chạy reranker, ghép điểm và chấm | [rerank/](rerank/) | [build_rerank_pairs.py](rerank/build_rerank_pairs.py), [rerank_pairs.py](rerank/rerank_pairs.py), [score_rerank.py](rerank/score_rerank.py) |
| Rà gold, mở rộng nhãn và dựng mẫu review | [gold/](gold/) | [review_gold_llm.py](gold/review_gold_llm.py), [gold_ext_eval.py](gold/gold_ext_eval.py), [build_review_sample.py](gold/build_review_sample.py) |
| Chọn ngữ cảnh, sinh và chấm câu trả lời | [answers/](answers/) | [eval_context.py](answers/eval_context.py), [answer_context.py](answers/answer_context.py), [judge_answers.py](answers/judge_answers.py) |
| Đánh giá ngoài miền và chia việc CPU Kaggle | [external/](external/) | [prepare_vmteb.py](external/prepare_vmteb.py), [eval_external.py](external/eval_external.py), [kaggle_cpu_shards.py](external/kaggle_cpu_shards.py) |

Chạy CLI từ gốc repo để các đường dẫn dữ liệu mặc định trỏ đúng chỗ. Ví dụ xem tham số của scorer:

```bash
uv run --no-sync python scripts/official_v2/retrieval/score_rankings.py --help
```

Bốn liên kết ở thư mục gốc giữ đường dẫn cho artifact đã lưu. Transcript dựng r9 gọi `near_duplicates.py`, `article_equivalence.py` và `remap_units.py`. Các script lưới RRF đã lưu import `score_rankings.py` từ thư mục gốc. Nội dung bốn script này giữ nguyên byte.

Xem thêm [quy trình chấm](../../docs/EVAL_PROTOCOL.md) và [notebook phân tích](../../notebooks/README.md).
