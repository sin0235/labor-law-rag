#!/usr/bin/env bash
# Ghép dataset cuối của corpus v2: lọc syn theo split và phạm vi của corpus, ghép train_syn, làm sạch negative, lập MANIFEST.
# Dùng khi lô syn đã xong:  bash scripts/official_v2/finalize_dataset.sh  (mất khoảng 10 phút, chủ yếu dựng CorpusView)
# Đổi ROOT, BATCH1, BATCH2 bằng biến môi trường nếu cần; lô 2 chỉ vào khi đặt INCLUDE_BATCH2=1. Dừng với mã lỗi nếu MANIFEST có vi phạm rò rỉ.
set -euo pipefail
export PYTHONPATH=src
ROOT=${ROOT:-data/processed/official_v2/2026-11-18_r4}
BATCH1=${BATCH1:-artifacts/runs/expand/syn_v2_batch1_2026-11-18}
BATCH2=${BATCH2:-artifacts/runs/expand/syn_v2_batch2b_2026-11-18}
SEEDS1=${SEEDS1:-data/processed/official_v2/2026-11-18/syn_seeds_batch1.jsonl}
SEEDS2=${SEEDS2:-data/processed/official_v2/2026-11-18_r2/syn_seeds_batch2.jsonl}
FILTERED=()
PAIRS=("$BATCH1:$SEEDS1")
# Lô 2 chỉ ghép khi được yêu cầu rõ (INCLUDE_BATCH2=1) và đã chạy xong; kết quả dở dang không vào dataset (Toàn 18/11: "cất").
[ "${INCLUDE_BATCH2:-0}" = 1 ] && PAIRS+=("$BATCH2:$SEEDS2")
for pair in "${PAIRS[@]}"; do
  dir=${pair%%:*}; seeds=${pair##*:}
  [ -f "$dir/run/results.jsonl" ] || continue
  rm -rf "$dir/filtered_final"
  python3 scripts/synthetic_queries_v2.py filter --run-dir "$dir/run" --seeds "$seeds" \
    --protected "$ROOT/datasets/dev.jsonl:query" --protected "$ROOT/datasets/test.jsonl:query" \
    --protected "$ROOT/datasets/test_indist.jsonl:query" --root "$ROOT" --output-dir "$dir/filtered_final" > /dev/null
  FILTERED+=("$dir/filtered_final/synthetic_queries.jsonl")
done
python3 -m labor_law_rag.official.syn_train --root "$ROOT" --input "${FILTERED[@]}"
python3 -m labor_law_rag.official.train_view --root "$ROOT" --out "$ROOT/train_view" --cache
python3 scripts/official_v2/clean_negatives.py --root "$ROOT"
python3 -m labor_law_rag.official.eval_b --root "$ROOT"  # dev_b, test_b, eval_full (phụ thuộc train cuối để loại câu trùng gần)
python3 -m labor_law_rag.official.dataset_manifest --root "$ROOT"
