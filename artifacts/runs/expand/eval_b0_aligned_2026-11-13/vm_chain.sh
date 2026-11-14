#!/usr/bin/env bash
# Chạy trên VM Colab (cần PACKAGE_MANIFEST_SHA256). Dựng hai venv, build index (transformers 4.57.1, tương thích
# FlagEmbedding), rồi eval B0 (transformers 4.51.3 như lượt đóng băng). Tạo /content/out/DONE khi xong.
set -ex
export PYTHONUNBUFFERED=1
cd /content
pip install -q uv
[ -x /content/py311/bin/python ] || {
  uv venv --python 3.11 /content/py311
  uv pip install --python /content/py311/bin/python -q numpy==2.0.2 bm25s==0.3.11 transformers==4.51.3 sentence-transformers==5.7.0 huggingface-hub==0.30.2 torch==2.6.0
}
[ -x /content/py311b/bin/python ] || {
  uv venv --python 3.11 /content/py311b
  uv pip install --python /content/py311b/bin/python -q numpy==2.0.2 bm25s==0.3.11 transformers==4.57.1 sentence-transformers==5.7.0 "huggingface-hub>=0.34,<1.0" FlagEmbedding==1.4.2 torch==2.6.0
}
rm -rf /content/project /content/out && mkdir -p /content/out
tar -xzf b0_aligned_pkg.tar.gz
cd /content/project
STAGE=build /content/py311b/bin/python run_b0_aligned.py > /content/out/stdout_build.log 2>&1
STAGE=eval /content/py311/bin/python run_b0_aligned.py > /content/out/stdout_eval.log 2>&1
touch /content/out/DONE
