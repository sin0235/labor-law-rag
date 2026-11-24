"""Chọn output phiên trước của `runner.py` (kernel train dense trên Kaggle)."""

import importlib.util
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

_PATH = (
    Path(__file__).resolve().parents[1] / "artifacts/runs/expand/train_dense_2026-11-03/runner.py"
)
# runner.py là mẫu: build_kernels.py thay bốn chỗ giữ chỗ trước khi đẩy lên Kaggle.
_SOURCE = (
    _PATH.read_text(encoding="utf-8")
    .replace("__RUN__", "{}")
    .replace("__PAYLOAD_SHA__", "")
    .replace("__PAYLOAD__", "")
    .replace("__COMMIT__", "")
)
_spec = importlib.util.spec_from_loader("train_runner", loader=None)
runner = importlib.util.module_from_spec(_spec)
exec(compile(_SOURCE, str(_PATH), "exec"), runner.__dict__)  # noqa: S102 - mẫu của repo


def _state(root: Path, run: str, name: str) -> Path:
    path = root / run / name
    path.mkdir(parents=True)
    (path / "trainer_state.json").write_text("{}", "utf-8")
    return root / run


def test_no_previous_output(tmp_path):
    assert runner.previous_output(tmp_path) is None


def test_pipeline_dev_without_source_qa_still_binds_extra_root(tmp_path, monkeypatch):
    """File chọn checkpoint không phụ thuộc việc bật dev chẩn đoán SOURCE_QA."""
    from labor_law_rag.training import config, dense

    calls = []
    monkeypatch.setattr(
        runner, "RUN", {"config": "cell.yaml", "seed": 11, "lr": 1e-5, "temperature": 0.05}
    )
    monkeypatch.setattr(runner, "OUT", tmp_path)
    monkeypatch.setattr(runner, "environment", dict)
    monkeypatch.setattr(runner, "previous_output", lambda **_: None)
    monkeypatch.setattr(runner, "publish", lambda *_: {})
    monkeypatch.setattr(runner, "find_extra_dev_root", lambda name: tmp_path / name)
    monkeypatch.setattr(
        config,
        "load_config",
        lambda _: (
            SimpleNamespace(
                data=SimpleNamespace(
                    extra_dev=None, pairs_extra=None, dev_pipeline="dev_pipeline.json"
                )
            ),
            {},
        ),
    )
    monkeypatch.setattr(dense, "main", lambda args: calls.append(args))
    runner.run_train()
    args = calls[0]
    assert args[args.index("--extra-dev-root") + 1] == str(tmp_path / "dev_pipeline.json")


def test_finds_last_and_last_old(tmp_path):
    first = _state(tmp_path / "a", "run", "last")
    assert runner.previous_output(tmp_path / "a") == first
    only_old = _state(tmp_path / "b", "run", "last.old")
    assert runner.previous_output(tmp_path / "b") == only_old


def test_last_and_last_old_in_same_run_are_one_output(tmp_path):
    run = _state(tmp_path, "run", "last")
    _state(tmp_path, "run", "last.old")  # ngắt sau rename, trước khi xóa bản cũ
    assert runner.previous_output(tmp_path) == run


def test_two_runs_are_refused(tmp_path):
    _state(tmp_path, "one", "last")
    _state(tmp_path, "two", "last")
    with pytest.raises(ValueError, match="nhiều hơn một"):
        runner.previous_output(tmp_path)


def test_resume_kernel_without_previous_output_stops():
    with pytest.raises(FileNotFoundError):
        runner.check_resume(None, True)


def test_first_session_with_stray_output_stops(tmp_path):
    with pytest.raises(ValueError):
        runner.check_resume(tmp_path, False)


def test_consistent_cases_pass(tmp_path):
    runner.check_resume(None, False)
    runner.check_resume(tmp_path, True)


# ---------------------------------------------------------------------------------------------
# publish: chép từ /kaggle/temp sang /kaggle/working khi trainer thoát


def _stage(root: Path, status: str | None, *, old=False) -> Path:
    stage = root / "stage"
    (stage / "best").mkdir(parents=True)
    (stage / "best" / "model.bin").write_bytes(b"b" * 10)
    (stage / "metrics.jsonl").write_text("{}\n", "utf-8")
    (stage / "receipt.json").write_text("{}", "utf-8")
    if status is not None:
        last = stage / ("last.old" if old else "last")
        (last / "model").mkdir(parents=True)
        (last / "model" / "w.bin").write_bytes(b"w" * 100)
        (last / "optimizer.pt").write_bytes(b"o" * 200)
        (last / "trainer_state.json").write_text(json.dumps({"status": status}), "utf-8")
    return stage


@pytest.mark.parametrize("status", ["COMPLETED", "EARLY_STOPPED"])
def test_publish_finished_run_keeps_only_state_of_last(tmp_path, status):
    final = tmp_path / "final"
    report = runner.publish(_stage(tmp_path, status), final)
    assert (final / "best/model.bin").read_bytes() == b"b" * 10
    assert (final / "metrics.jsonl").exists() and (final / "receipt.json").exists()
    assert [p.name for p in (final / "last").iterdir()] == ["trainer_state.json"]
    assert report["status"] == status and report["staged_bytes"]["last"] == 100 + 200 + len(
        json.dumps({"status": status})
    )


@pytest.mark.parametrize("status", ["RUNNING", "PAUSED", "MAX_STEPS"])
def test_publish_resumable_run_keeps_whole_last(tmp_path, status):
    final = tmp_path / "input" / "final"
    runner.publish(_stage(tmp_path, status), final)
    assert (final / "last/optimizer.pt").read_bytes() == b"o" * 200
    assert (final / "last/model/w.bin").exists() and (final / "best").is_dir()
    assert runner.previous_output(tmp_path / "input") == final


def test_publish_keeps_last_old_and_skips_partial_tmp(tmp_path):
    stage = _stage(tmp_path, "PAUSED", old=True)
    (stage / "last.tmp").mkdir()
    (stage / "last.tmp" / "half").write_text("x", "utf-8")
    final = tmp_path / "input" / "final"
    runner.publish(stage, final)
    assert (final / "last.old/trainer_state.json").exists()
    assert not (final / "last.tmp").exists() and not (final / "last").exists()
    assert runner.previous_output(tmp_path / "input") == final


def test_publish_without_checkpoint_or_stage(tmp_path):
    assert runner.publish(tmp_path / "missing", tmp_path / "final") == {}
    stage = _stage(tmp_path, None)  # trainer chết trước lần lưu đầu tiên
    runner.publish(stage, tmp_path / "final")
    assert not (tmp_path / "final" / "last").exists() and (tmp_path / "final/best").is_dir()


def test_publish_stops_when_disk_is_too_small_and_leaves_no_valid_last(tmp_path, monkeypatch):
    stage = _stage(tmp_path, "PAUSED")
    final = tmp_path / "final"
    monkeypatch.setattr(runner.shutil, "disk_usage", lambda _: type("U", (), {"free": 150})())
    with pytest.raises(OSError, match="không đủ chỗ chép last"):
        runner.publish(stage, final)
    assert (final / "best/model.bin").exists()  # best/ đã chép trước last/
    assert not (final / "last").exists()


def test_publish_copy_failure_never_leaves_valid_looking_last(tmp_path, monkeypatch):
    stage = _stage(tmp_path, "PAUSED")
    final = tmp_path / "final"

    def boom(src, dst, *args, **kwargs):
        Path(dst).mkdir()
        raise OSError("hết chỗ giữa chừng")

    monkeypatch.setattr(runner.shutil, "copytree", boom)
    with pytest.raises(OSError):
        runner.publish(stage, final)
    assert not (final / "last").exists()


def test_init_source_is_not_previous_output(tmp_path):
    init = _state(tmp_path / "init", "run", "last")
    assert runner.previous_output(tmp_path, exclude=init) is None
    own = _state(tmp_path / "own", "run", "last")
    assert runner.previous_output(tmp_path, exclude=init) == own


def test_bind_init_model_checks_sha_and_links(tmp_path):
    best = tmp_path / "input/src/run/best"
    (best / "1_Pooling").mkdir(parents=True)
    (best / "model.safetensors").write_bytes(b"w")
    (best / "1_Pooling/config.json").write_text("{}", "utf-8")
    files = {
        "model.safetensors": {"sha256": runner.sha_file(best / "model.safetensors")},
        "1_Pooling/config.json": {"sha256": runner.sha_file(best / "1_Pooling/config.json")},
    }
    spec = {"name": "owner/repo", "revision": "a" * 40, "files": files}
    cache = tmp_path / "hub"
    source = runner.bind_init_model(spec, root=tmp_path / "input", cache=cache)
    assert source == best.parent
    snap = cache / "models--owner--repo/snapshots" / ("a" * 40)
    assert (snap / "model.safetensors").read_bytes() == b"w"
    assert (cache / "models--owner--repo/refs/main").read_text() == "a" * 40
    bad = {**spec, "files": {"model.safetensors": {"sha256": "0" * 64}}}
    with pytest.raises(ValueError, match="khác bản HF"):
        runner.bind_init_model(bad, root=tmp_path / "input", cache=tmp_path / "hub2")


def test_build_kernels_slug_validation():
    """build_kernels phải kiểm tra slug <= 50 ký tự và xử lý resume theo --slug."""
    bk_path = _PATH.with_name("build_kernels.py")
    spec = importlib.util.spec_from_file_location("build_kernels", bk_path)
    bk = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(bk)

    assert bk._validated_slug("tlcn-mmbert-mix4k3k-v5-s11") == "tlcn-mmbert-mix4k3k-v5-s11"
    with pytest.raises(SystemExit, match="50 ký tự"):
        bk._validated_slug("a" * 51)
    assert bk.resume_slug("tlcn-mmbert-real-v5", "sangphanwpgg/tlcn-mmbert-real-v5") == (
        "tlcn-mmbert-real-v5-r2"
    )


def test_find_init_best_requires_exactly_one_best(tmp_path):
    with pytest.raises(FileNotFoundError):
        runner.find_init_best(tmp_path)
    best = tmp_path / "src-kernel/run/best"
    best.mkdir(parents=True)
    (best / "model.safetensors").write_bytes(b"x")
    assert runner.find_init_best(tmp_path) == best
    other = tmp_path / "other-kernel/run/best"
    other.mkdir(parents=True)
    (other / "model.safetensors").write_bytes(b"x")
    with pytest.raises(FileNotFoundError):
        runner.find_init_best(tmp_path)


def test_init_best_output_is_not_taken_as_previous_session(tmp_path):
    """Output của kernel nguồn có cả last/ và best/: loại khỏi phiên trước nhờ exclude."""
    run = _state(tmp_path, "src-kernel/run", "last")
    (run / "best").mkdir()
    (run / "best/model.safetensors").write_bytes(b"x")
    best = runner.find_init_best(tmp_path)
    assert runner.previous_output(tmp_path) == run
    assert runner.previous_output(tmp_path, exclude=best.parent) is None
