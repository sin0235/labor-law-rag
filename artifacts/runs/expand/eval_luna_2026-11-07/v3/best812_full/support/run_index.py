"""Dùng producer index đã chạy thành công, chỉ đổi checkpoint đã khóa."""

from pathlib import Path

import index_base
from common import cache_model, publication

receipt = publication()
index_base.MODEL = receipt["model"]
index_base.P1_NAME = receipt["model"]["name"]
index_base.P1_SHA = receipt["model"]["revision"]
index_base.P1_WEIGHTS_SHA256 = receipt["files"]["model.safetensors"]["sha256"]
index_base.OUT = Path("/kaggle/working/index")
index_base.use_offline_hf_cache = cache_model
index_base.main()
