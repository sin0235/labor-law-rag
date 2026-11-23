#!/usr/bin/env bash
# Sinh câu syn lô 2 (seed theo chủ đề, từ corpus r2): generate (tiếp tục được) -> filter theo split của r2 -> audit.
#   KEY_FILE=/đường/dẫn/khóa bash scripts/official_v2/syn_batch2.sh
# Lô 2 chọn bằng `synthetic_queries_v2.py pick-theme` (bảo hiểm xã hội, lao động, nội vụ; bỏ seed đã dùng ở lô 1).
set -euo pipefail
: "${KEY_FILE:?đặt KEY_FILE}"
export PYTHONPATH=src
R=data/processed/official_v2/2026-11-18_r2  # nơi có syn_seeds_batch2.jsonl
FR=${FILTER_ROOT:-data/processed/official_v2/2026-11-18_r3}  # corpus hiện hành để lọc (split, phạm vi)
O=${OUT_DIR:-artifacts/runs/expand/syn_v2_batch2_2026-11-18}
GEN=${GEN_MODEL:-ag/gemini-4-hydrogen-medium}
JUDGE=${JUDGE_MODEL:-ag/gemini-4-argon-high}
LIMIT=${LIMIT:-7443}
mkdir -p "$O"
finished=0
for attempt in 1 2 3 4 5 6; do
  if python3 scripts/synthetic_queries_v2.py generate --seeds "$R/syn_seeds_batch2.jsonl" --out-dir "$O/run" \
    --model "$GEN" --judge-model "$JUDGE" --examples "$FR/datasets/train.jsonl" --limit "$LIMIT" --workers "${WORKERS:-22}"; then
    finished=1
    break
  fi
  echo "lần $attempt thoát lỗi, chờ 180 giây rồi tiếp tục" >&2
  sleep 180
done
[ "$finished" = 1 ] || { echo 'generate không hoàn tất sau 6 lần, dừng trước filter' >&2; exit 1; }
python3 scripts/synthetic_queries_v2.py filter --run-dir "$O/run" --seeds "$R/syn_seeds_batch2.jsonl" \
  --protected "$FR/datasets/dev.jsonl:query" --protected "$FR/datasets/test.jsonl:query" \
  --protected "$FR/datasets/test_indist.jsonl:query" --root "$FR" --output-dir "$O/filtered"
python3 scripts/synthetic_queries_v2.py audit --synthetic "$O/filtered/synthetic_queries.jsonl" \
  --real "$FR/datasets/train.jsonl:query" --out "$O/audit.json"
