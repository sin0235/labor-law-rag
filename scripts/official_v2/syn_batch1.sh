#!/usr/bin/env bash
# Sinh câu syn lô 1 cho corpus v2: generate (gọi API, tiếp tục được nếu bị ngắt) -> filter -> audit.
# Cần: KEY_FILE trỏ tới file chứa khóa proxy (không đưa khóa vào repo hay log). Chạy từ gốc repo.
#   KEY_FILE=/đường/dẫn/khóa bash scripts/official_v2/syn_batch1.sh
# Chọn model theo lượt thử 100 hạt giống 18/11: sinh bằng hydrogen-medium, chấm bằng argon-high (khác model sinh).
set -euo pipefail
: "${KEY_FILE:?đặt KEY_FILE}"
export PYTHONPATH=src
R=data/processed/official_v2/2026-11-18
O=artifacts/runs/expand/syn_v2_batch1_2026-11-18
GEN=${GEN_MODEL:-ag/gemini-4-hydrogen-medium}
JUDGE=${JUDGE_MODEL:-ag/gemini-4-argon-high}
LIMIT=${LIMIT:-8500}
mkdir -p "$O"
# Thử lại: `generate` tiếp tục từ results.jsonl và chạy lại seed ERROR; thoát mã 3 khi 40 lỗi liên tiếp (proxy hỏng) thì
# chờ rồi chạy tiếp, tối đa 6 lần, đến khi không còn seed ERROR hoặc chưa chạy.
finished=0
for attempt in 1 2 3 4 5 6; do
  if python3 scripts/synthetic_queries_v2.py generate --seeds "$R/syn_seeds_batch1.jsonl" --out-dir "$O/run" \
    --model "$GEN" --judge-model "$JUDGE" --examples "$R/datasets/train.jsonl" --limit "$LIMIT" --workers "${WORKERS:-16}"; then
    finished=1
    break
  fi
  echo "lần $attempt thoát lỗi, chờ 180 giây rồi tiếp tục" >&2
  sleep 180
done
[ "$finished" = 1 ] || { echo 'generate không hoàn tất sau 6 lần, dừng trước filter' >&2; exit 1; }
python3 scripts/synthetic_queries_v2.py filter --run-dir "$O/run" --seeds "$R/syn_seeds_batch1.jsonl" \
  --protected "$R/datasets/dev.jsonl:query" --protected "$R/datasets/test.jsonl:query" \
  --protected "$R/datasets/test_indist.jsonl:query" --exclude-articles "$R/exclude_articles.json" \
  --output-dir "$O/filtered"
python3 scripts/synthetic_queries_v2.py audit --synthetic "$O/filtered/synthetic_queries.jsonl" \
  --real "$R/datasets/train.jsonl:query" --out "$O/audit.json"
