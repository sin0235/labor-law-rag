"""Ghi số liệu huấn luyện dạng dài (JSONL) để vẽ biểu đồ sau này, kèm config và receipt.

Mỗi dòng của `metrics.jsonl`: `{"step", "split", "name", "value", "origin"?, "epoch"?, "time_s"}`.
Tên chỉ số thống nhất (khớp `losses.py` và `scripts/reporting/plot_training_curves.py`):
- `split="train"`: `loss`, `loss` kèm `origin`, `lr`, `temperature`, `grad_norm`, `step_time_s`, `pos_cos`,
  `neg_cos/<loại>`, `neg_mass/<loại>`, `neg_count/<loại>`, `margin`, `top1_acc`, `frac_zero_hard`,
  `inbatch_masked_frac`, `windows_per_unit`, `split_unit_frac`.
- `split="dev"`: `recall@<k>`, `mrr` kèm `origin` (`OFFICIAL_QA` và `SYNTHETIC` luôn riêng), và `selected`
  (1.0 tại bước được chọn làm checkpoint).
Giá trị không hữu hạn làm dừng chạy: run đã phân kỳ thì không ghi tiếp như bình thường.
"""

from __future__ import annotations

import hashlib
import json
import math
import platform
import time
from datetime import UTC, datetime
from importlib import metadata
from pathlib import Path
from typing import Self

LIBRARIES = ("torch", "sentence-transformers", "transformers", "numpy")
SPLITS = {"train", "dev"}


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


class MetricsLogger:
    def __init__(self, out_dir: Path):
        self.out_dir = Path(out_dir)
        self.out_dir.mkdir(parents=True, exist_ok=True)
        self.path = self.out_dir / "metrics.jsonl"
        self._started = time.monotonic()
        self._stream = self.path.open("a", encoding="utf-8")
        self._dev: list[dict] = []

    def log(
        self,
        step: int,
        split: str,
        values: dict[str, float],
        *,
        origin: str | None = None,
        epoch: float | None = None,
    ) -> None:
        if split not in SPLITS:
            raise ValueError(f"split phải thuộc {sorted(SPLITS)}")
        for name, value in values.items():
            if not math.isfinite(value):
                raise ValueError(f"Giá trị không hữu hạn tại bước {step}: {name}={value}")
            row = {
                "step": int(step),
                "split": split,
                "name": name,
                "value": float(value),
                "time_s": round(time.monotonic() - self._started, 3),
            }
            if origin is not None:
                row["origin"] = origin
            if epoch is not None:
                row["epoch"] = epoch
            self._stream.write(json.dumps(row, ensure_ascii=False) + "\n")
            if split == "dev":
                self._dev.append(
                    {k: row[k] for k in ("step", "name", "value") + (("origin",) if origin else ())}
                )
        self._stream.flush()

    def log_config(self, config: dict) -> None:
        (self.out_dir / "config.json").write_text(
            json.dumps(config, ensure_ascii=False, indent=2, default=str) + "\n", encoding="utf-8"
        )

    def write_receipt(self, inputs: dict[str, Path], seed: int, extra: dict | None = None) -> dict:
        """Receipt: sha256 đầu vào, seed, phiên bản thư viện, đường cong dev và sha256 của metrics."""
        self._stream.flush()
        versions = {}
        for name in LIBRARIES:
            try:
                versions[name] = metadata.version(name)
            except metadata.PackageNotFoundError:
                versions[name] = None
        receipt = {
            "created_at": datetime.now(UTC).isoformat(timespec="seconds"),
            "seed": seed,
            "inputs_sha256": {name: _sha256(Path(p)) for name, p in sorted(inputs.items())},
            "python": platform.python_version(),
            "versions": versions,
            "metrics_sha256": _sha256(self.path),
            "metrics_rows": sum(1 for _ in self.path.open(encoding="utf-8")),
            "dev_curve": self._dev,
        }
        if extra:
            receipt["extra"] = extra
        (self.out_dir / "receipt.json").write_text(
            json.dumps(receipt, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        return receipt

    def close(self) -> None:
        self._stream.close()

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *exc) -> None:
        self.close()
