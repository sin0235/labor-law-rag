import hashlib
import importlib.util
import io
import json
import zipfile
from pathlib import Path

import pytest

IMPORTER_PATH = (
    Path(__file__).resolve().parents[1]
    / "artifacts/runs/expand"
    / "comprehensive_dataset_2026-10-17/import_gold_batch_colab_v6.py"
)
if not IMPORTER_PATH.is_file():
    pytest.skip(
        "Importer của lượt chạy nằm trong artifact local không tái phân phối",
        allow_module_level=True,
    )
SPEC = importlib.util.spec_from_file_location("gold_batch_intake_importer", IMPORTER_PATH)
assert SPEC is not None and SPEC.loader is not None
IMPORTER = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(IMPORTER)
BACKEND_ENVIRONMENT = {
    "USE_TF": "0",
    "USE_FLAX": "0",
    "XLA_PYTHON_CLIENT_PREALLOCATE": "false",
}


def _sha(data):
    return hashlib.sha256(data).hexdigest()


def _write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value), encoding="utf-8")


def _make_run(tmp_path, monkeypatch, platform):
    root = tmp_path / "workspace"
    root.mkdir()
    monkeypatch.setattr(IMPORTER, "ROOT", root)
    source = b"nguon-phap-ly-fixture"
    source_path = root / "data/raw/source.json"
    source_path.parent.mkdir(parents=True)
    source_path.write_bytes(source)
    catalog = json.dumps(
        {"sources": {"fixture": {"path": "data/raw/source.json", "sha256": _sha(source)}}}
    ).encode()
    files = {
        "configs/evaluation/gold_author_source_catalog.json": catalog,
        "configs/evaluation/gold_author_job.json": b"{}",
    }
    files_sha256 = {name: _sha(raw) for name, raw in files.items()}
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for name, raw in files.items():
            archive.writestr(name, raw)
    payload_raw = buffer.getvalue()

    job = root / "job"
    download = root / "download"
    job.mkdir()
    download.mkdir()
    if platform == "kaggle":
        worker_raw = b"# %% [code]\nworker-code\n"
        payload = job / "dataset/cohort_payload.bin"
    else:
        worker_raw = b"worker-code\n"
        payload = root / "data/interim/cohort_payload.bin"
    payload.parent.mkdir(parents=True, exist_ok=True)
    payload.write_bytes(payload_raw)
    (job / "run_dataset.py").write_bytes(worker_raw)
    worker_sha256 = _sha(worker_raw.removeprefix(b"# %% [code]\n"))
    expected = {
        "worker_sha256": worker_sha256,
        "payload_sha256": _sha(payload_raw),
        "files_sha256": files_sha256,
    }
    receipt = {
        "status": "SOURCE_GOLD_AUTHORED_AND_FAMILIES_AUDITED",
        "worker_sha256": worker_sha256,
        "input_files_sha256": files_sha256,
        "runtime": {"backend_environment": BACKEND_ENVIRONMENT.copy()},
    }
    if platform == "colab":
        expected.update(
            {
                "payload_path": str(payload),
                "execution_platform": "colab",
                "colab_session": "fixture-session",
                "runtime_environment": BACKEND_ENVIRONMENT.copy(),
                "source_worker_sha256": _sha(b"source worker"),
            }
        )
        receipt.update(
            {
                "execution_platform": "colab",
                "colab_session": "fixture-session",
                "source_worker_sha256": expected["source_worker_sha256"],
            }
        )
        submission_path = download / "launch.json"
        submission = {
            "execution_platform": "colab",
            "session": "fixture-session",
            "worker_sha256": worker_sha256,
            "payload_sha256": expected["payload_sha256"],
        }
    else:
        expected.update(
            {
                "kernel": "luphuc/tlcn-eval-gold-batch-20261017",
                "input_dataset": IMPORTER.KAGGLE_INPUT_DATASET,
            }
        )
        _write_json(
            job / "dataset_submission_receipt.json",
            {
                "returncode": 0,
                "output": "Upload successful: cohort_payload.bin",
            },
        )
        _write_json(
            job / "dataset_status.json",
            {
                "returncode": 0,
                "output": json.dumps({"status": "ready", "current_version_number": 3}),
            },
        )
        submission_path = job / "kernel_submission_receipt.json"
        submission = {
            "returncode": 0,
            "kernel_version": 9,
            "dataset_version": 3,
            "worker_sha256": worker_sha256,
            "output": "Kernel version 9 successfully pushed",
        }
        _write_json(
            job / "remote_source_verification.json",
            {
                "returncode": 0,
                "remote_code_matches": True,
                "local_worker_sha256": worker_sha256,
                "remote_worker_sha256": worker_sha256,
            },
        )

    _write_json(job / "input_receipt.json", expected)
    _write_json(download / "evaluation_dataset_execution.json", receipt)
    _write_json(submission_path, submission)
    return {
        "platform": platform,
        "job": job,
        "download": download,
        "payload": payload,
        "expected": expected,
        "receipt": receipt,
        "submission": submission,
    }


def _validate(run):
    return IMPORTER._validate_execution(run["platform"], run["job"], run["download"])


@pytest.mark.parametrize("platform", ["colab", "kaggle"])
def test_accepts_matching_platform_receipts_and_hashes(tmp_path, monkeypatch, platform):
    run = _make_run(tmp_path, monkeypatch, platform)

    expected, receipt, payload, _submission_path, _submission = _validate(run)

    assert expected == run["expected"]
    assert receipt == run["receipt"]
    assert payload == run["payload"]


@pytest.mark.parametrize(
    ("fixture_platform", "claimed_platform"),
    [
        ("colab", "kaggle"),
        ("kaggle", "colab"),
    ],
)
def test_rejects_cross_platform_receipt_mixing(
    tmp_path, monkeypatch, fixture_platform, claimed_platform
):
    run = _make_run(tmp_path, monkeypatch, fixture_platform)

    with pytest.raises((AssertionError, KeyError)):
        IMPORTER._validate_execution(claimed_platform, run["job"], run["download"])


def test_rejects_changed_worker_hash(tmp_path, monkeypatch):
    run = _make_run(tmp_path, monkeypatch, "kaggle")
    worker = run["job"] / "run_dataset.py"
    worker.write_bytes(worker.read_bytes() + b"tamper")

    with pytest.raises(AssertionError):
        _validate(run)


def test_rejects_kernel_submission_worker_hash_mismatch(tmp_path, monkeypatch):
    run = _make_run(tmp_path, monkeypatch, "kaggle")
    run["submission"]["worker_sha256"] = "0" * 64
    _write_json(run["job"] / "kernel_submission_receipt.json", run["submission"])

    with pytest.raises(AssertionError):
        _validate(run)


def test_rejects_remote_source_worker_hash_mismatch(tmp_path, monkeypatch):
    run = _make_run(tmp_path, monkeypatch, "kaggle")
    remote_path = run["job"] / "remote_source_verification.json"
    remote = json.loads(remote_path.read_text())
    remote["remote_worker_sha256"] = "0" * 64
    _write_json(remote_path, remote)

    with pytest.raises(AssertionError):
        _validate(run)


def test_rejects_changed_payload_hash(tmp_path, monkeypatch):
    run = _make_run(tmp_path, monkeypatch, "kaggle")
    run["payload"].write_bytes(run["payload"].read_bytes() + b"tamper")

    with pytest.raises(AssertionError):
        _validate(run)


def test_rejects_symlinked_kaggle_payload(tmp_path, monkeypatch):
    run = _make_run(tmp_path, monkeypatch, "kaggle")
    payload = run["payload"]
    external = payload.with_name("external-payload.bin")
    external.write_bytes(payload.read_bytes())
    payload.unlink()
    payload.symlink_to(external)

    with pytest.raises(AssertionError):
        _validate(run)


def test_rejects_mismatched_per_file_hash(tmp_path, monkeypatch):
    run = _make_run(tmp_path, monkeypatch, "kaggle")
    name = "configs/evaluation/gold_author_job.json"
    run["expected"]["files_sha256"][name] = "0" * 64
    run["receipt"]["input_files_sha256"] = run["expected"]["files_sha256"]
    _write_json(run["job"] / "input_receipt.json", run["expected"])
    _write_json(run["download"] / "evaluation_dataset_execution.json", run["receipt"])

    with pytest.raises(AssertionError):
        _validate(run)


def test_rejects_catalog_source_hash_mismatch(tmp_path, monkeypatch):
    run = _make_run(tmp_path, monkeypatch, "kaggle")
    (IMPORTER.ROOT / "data/raw/source.json").write_bytes(b"changed source")

    with pytest.raises(AssertionError):
        _validate(run)


@pytest.mark.parametrize(
    "key",
    [
        "payload_path",
        "execution_platform",
        "colab_session",
        "source_worker_sha256",
    ],
)
def test_rejects_colab_fields_in_kaggle_input_receipt(tmp_path, monkeypatch, key):
    run = _make_run(tmp_path, monkeypatch, "kaggle")
    run["expected"][key] = "colab"
    _write_json(run["job"] / "input_receipt.json", run["expected"])

    with pytest.raises(AssertionError):
        _validate(run)


@pytest.mark.parametrize(
    "field,value",
    [
        ("runtime", {"backend_environment": {**BACKEND_ENVIRONMENT, "USE_TF": "1"}}),
        ("kernel_version", 8),
        ("dataset_version", 2),
        ("output", "Kernel push failed"),
    ],
)
def test_rejects_wrong_kaggle_runtime_or_submission_version(tmp_path, monkeypatch, field, value):
    run = _make_run(tmp_path, monkeypatch, "kaggle")
    if field == "runtime":
        run["receipt"][field] = value
        _write_json(run["download"] / "evaluation_dataset_execution.json", run["receipt"])
    elif field == "output":
        run["submission"][field] = value
        _write_json(run["job"] / "kernel_submission_receipt.json", run["submission"])
    else:
        run["submission"][field] = value
        _write_json(run["job"] / "kernel_submission_receipt.json", run["submission"])

    with pytest.raises(AssertionError):
        _validate(run)


@pytest.mark.parametrize(
    ("name", "value"),
    [
        (
            "dataset_status.json",
            {
                "returncode": 0,
                "output": json.dumps({"status": "ready", "current_version_number": 2}),
            },
        ),
        ("dataset_submission_receipt.json", {"returncode": 1, "output": "Upload failed"}),
    ],
)
def test_rejects_wrong_kaggle_input_dataset_receipt(tmp_path, monkeypatch, name, value):
    run = _make_run(tmp_path, monkeypatch, "kaggle")
    _write_json(run["job"] / name, value)

    with pytest.raises(AssertionError):
        _validate(run)


def test_cli_kaggle_selects_kaggle_v9_paths(monkeypatch):
    selected = []
    monkeypatch.setattr(IMPORTER, "import_run", lambda **kwargs: selected.append(kwargs))

    IMPORTER.main(["--platform", "kaggle"])

    assert selected == [{"platform": "kaggle"}]
    assert IMPORTER.PLATFORM_PATHS["kaggle"] == (
        IMPORTER.RUN / "gold_batch_gpu_kernel_v7",
        IMPORTER.RUN / "gold_batch_gpu_output_v7",
        "kaggle_v9",
    )


def test_cli_defaults_to_colab_v6_paths(monkeypatch):
    selected = []
    monkeypatch.setattr(IMPORTER, "import_run", lambda **kwargs: selected.append(kwargs))

    IMPORTER.main([])

    assert selected == [{"platform": "colab"}]
    assert IMPORTER.PLATFORM_PATHS["colab"] == (
        IMPORTER.RUN / "gold_batch_colab_v6",
        IMPORTER.RUN / "gold_batch_colab_output_v6",
        "colab_v6",
    )
