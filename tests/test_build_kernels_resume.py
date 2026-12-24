"""Slug kernel phiên resume của `build_kernels.py` (train dense trên Kaggle)."""

import importlib.util
import json
import types
from pathlib import Path

import pytest

_PATH = Path(__file__).resolve().parents[1] / "scripts/kaggle/dense_training/build_kernels.py"
_spec = importlib.util.spec_from_file_location("build_kernels", _PATH)
assert _spec is not None and _spec.loader is not None
build_kernels = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(build_kernels)

BASE = "tlcn-p1-bge-m3-dpr-s11-lr1e-05-t0p02"


def test_first_resume_gets_new_slug():
    assert build_kernels.resume_slug(BASE, f"sangphanwpgg/{BASE}") == f"{BASE}-r2"


def test_later_resume_counts_up():
    assert build_kernels.resume_slug(BASE, f"sangphanwpgg/{BASE}-r2") == f"{BASE}-r3"
    assert build_kernels.resume_slug(BASE, f"sangphanwpgg/{BASE}-r9") == f"{BASE}-r10"


def test_resume_slug_never_equals_source():
    for source in (BASE, f"{BASE}-r2", f"{BASE}-r3"):
        assert build_kernels.resume_slug(BASE, f"owner/{source}") != source


@pytest.mark.parametrize(
    "source",
    [
        "sangphanwpgg/tlcn-p1-bge-m3-dpr-s22-lr1e-05-t0p02",  # seed khác
        "sangphanwpgg/tlcn-c1-mmbert-dpr-s11-lr1e-05-t0p02",  # ô khác
        f"sangphanwpgg/{BASE}-x2",
        BASE,  # thiếu owner
        f"a/b/{BASE}",
    ],
)
def test_resume_from_other_run_refused(source):
    with pytest.raises(SystemExit):
        build_kernels.resume_slug(BASE, source)


def test_resume_slug_fits_kaggle_length():
    # Slug dài nhất của lưới: ô dữ liệu đề xuất, lr 5e-05.
    longest = "tlcn-c1-mmbert-proposed-s33-lr5e-05-t0p05"
    assert len(build_kernels.resume_slug(longest, f"o/{longest}-r9")) < 50


def _args(resume_kernel=None):
    return types.SimpleNamespace(
        config="c1_mmbert_dpr.yaml",
        seed=11,
        lr=1e-4,
        temperature=0.05,
        max_steps=None,
        time_budget_hours=None,
        resume_kernel=resume_kernel,
    )


def test_train_run_expects_resume_only_for_resume_kernel():
    assert build_kernels.train_run(_args())["expect_resume"] is False
    assert build_kernels.train_run(_args(f"sangphanwpgg/{BASE}"))["expect_resume"] is True


def test_train_run_carries_init_model(tmp_path):
    receipt = {
        "status": "VERIFIED",
        "model": {"name": "owner/repo", "revision": "b" * 40},
        "files": {"model.safetensors": {"sha256": "c" * 64, "bytes": 1}},
    }
    path = tmp_path / "model_publication.json"
    path.write_text(json.dumps(receipt), "utf-8")
    args = _args()
    args.init_publication = path
    init = build_kernels.train_run(args)["init_model"]
    assert init == {
        "name": "owner/repo",
        "revision": "b" * 40,
        "files": {"model.safetensors": {"sha256": "c" * 64}},
    }
    assert build_kernels.train_run(_args())["init_model"] is None
