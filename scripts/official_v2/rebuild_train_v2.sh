#!/usr/bin/env bash
# Dựng lại phần train của corpus v2 sau khi đổi luật negative (N_STRUCT khó nhất, lọc gần trùng), rồi ghép dataset và gói train.
# Không đổi split, dev, test, test_indist (kiểm sha trước và sau). Dùng: bash scripts/official_v2/rebuild_train_v2.sh
set -euo pipefail
export PYTHONPATH=src
ROOT=${ROOT:-data/processed/official_v2/2026-11-18_r4}
python3 -m labor_law_rag.official.train_pairs --root "$ROOT"
python3 -m labor_law_rag.official.external_train --root "$ROOT" --repo .
python3 scripts/official_v2/near_duplicates.py --root "$ROOT"
python3 scripts/official_v2/article_equivalence.py --root "$ROOT"
ROOT="$ROOT" bash scripts/official_v2/finalize_dataset.sh
python3 scripts/official_v2/make_train_package.py --root "$ROOT"
