#!/usr/bin/env bash
# Dựng corpus v2 từ thư mục crawl vbpl và Q&A. Dùng: scripts/official_v2/corpus/build.sh <vbpl_crawl_dir> <qa_crawl_dir> <out_root> [gold_only]
# Biến IDS_FILE (tùy chọn): danh sách id mong đợi khác ids/ids.json, ví dụ hợp của Trung ương và Địa phương.
# Với `gold_only`: chỉ chạy lại từ bước gold (giữ documents, provisions, relations, qa).
set -euo pipefail
VBPL="$1"; QA="$2"; OUT="$3"; MODE="${4:-all}"
export PYTHONPATH=src
PY=python3
if [ "$MODE" != "gold_only" ]; then
  $PY -m labor_law_rag.official.documents --crawl-dir "$VBPL"/shard* --out "$OUT" --ids-file "${IDS_FILE:-$VBPL/ids/ids.json}" > /dev/null
  $PY -m labor_law_rag.official.provisions --documents "$OUT/documents.jsonl" --out "$OUT/provisions.jsonl"
  $PY -m labor_law_rag.official.relations_build --root "$OUT"
  $PY -m labor_law_rag.official.qa --crawl-dir "$QA" --out "$OUT"
fi
$PY -m labor_law_rag.official.gold --root "$OUT"
$PY -m labor_law_rag.official.units --root "$OUT"
$PY -m labor_law_rag.official.sparse --root "$OUT"
$PY -m labor_law_rag.official.split --root "$OUT"
$PY -m labor_law_rag.official.train_pairs --root "$OUT"
$PY -m labor_law_rag.official.external_train --root "$OUT" --repo .
$PY -m labor_law_rag.official.syn_seeds --root "$OUT"  # phải chạy sau split: hạt giống bỏ Điều dev, test của lượt chia này
if [ "$MODE" != "gold_only" ]; then  # bộ ngoài không phụ thuộc gold; gold_only không ghi đè để lượt đánh giá đang đọc không bị chen
  $PY -m labor_law_rag.official.external_alqac --v2 "$OUT" --out "$(dirname "$OUT")/external_alqac_$(basename "$OUT")"
fi
