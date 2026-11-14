#!/usr/bin/env bash
# Chờ kernel B0 v3 kết thúc để có phiên GPU trống, rồi đẩy kernel seed (không hủy, không đẩy trùng).
export KAGGLE_API_TOKEN="$(cat ~/.kaggle/access_token2)"
cd "$(dirname "$0")"
for i in $(seq 1 90); do
  s=$(kaggle kernels status phctontrn/tlcn-b0-aligned-eval 2>&1 | tail -1)
  echo "$(date +%H:%M) b0: $s"
  case "$s" in *COMPLETE*|*ERROR*|*CANCEL*) break;; esac
  sleep 60
done
for j in 1 2 3; do
  out=$(kaggle kernels push -p push 2>&1 | tail -2)
  echo "$(date +%H:%M) push: $out"
  case "$out" in *"successfully pushed"*) exit 0;; esac
  sleep 120
done
exit 1
