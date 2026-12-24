import ast
import hashlib
import json
import subprocess
import sys
from pathlib import Path

_SCRIPT = Path(__file__).parents[2] / "scripts/kaggle/prepare_dense_kaggle.py"
_NOTEBOOK = Path(__file__).parents[2] / "notebooks/data/dense_index.ipynb"
_GIT_SHA = "a" * 40


def _write_b0_input(path: Path, *, blockers: int = 0) -> None:
    path.mkdir(parents=True)
    units = path / "windows.jsonl"
    units.write_text(
        json.dumps(
            {"unit_id": "window-1", "source_entity_id": "article-1", "retrieval_text": "text"}
        )
        + "\n",
        encoding="utf-8",
    )
    coverage = path / "coverage.json"
    coverage.write_text(
        json.dumps(
            {
                "status": "SUCCEEDED" if blockers == 0 else "BLOCKED",
                "counts": {"blocker_count": blockers},
            }
        ),
        encoding="utf-8",
    )
    (path / "run.json").write_text(
        json.dumps(
            {
                "schema_version": 2,
                "status": "SUCCEEDED",
                "snapshot_cutoff": "2026-09-04",
                "output_sha256": {
                    units.name: hashlib.sha256(units.read_bytes()).hexdigest(),
                    coverage.name: hashlib.sha256(coverage.read_bytes()).hexdigest(),
                },
            }
        ),
        encoding="utf-8",
    )


def test_kaggle_notebook_finds_manifest_in_nested_dataset_mount(tmp_path):
    input_root = tmp_path / "input"
    manifest = (
        input_root
        / "datasets"
        / "phctontrn"
        / "tlcn-b0-dense-input-2026-09-04"
        / "input_manifest.json"
    )
    manifest.parent.mkdir(parents=True)
    manifest.touch()

    notebook = json.loads(_NOTEBOOK.read_text(encoding="utf-8"))
    source = "\n".join(
        line for cell in notebook["cells"] if cell["cell_type"] == "code" for line in cell["source"]
    )
    module = ast.parse(source)
    assignment = next(
        node
        for node in ast.walk(module)
        if isinstance(node, ast.Assign)
        and any(
            isinstance(target, ast.Name) and target.id == "manifest_paths"
            for target in node.targets
        )
    )
    assert isinstance(assignment.value, ast.Call)
    discovery = assignment.value.args[0]
    assert isinstance(discovery, ast.Call)
    assert isinstance(discovery.func, ast.Attribute)
    assert isinstance(discovery.func.value, ast.Call)
    matches = list(getattr(input_root, discovery.func.attr)(ast.literal_eval(discovery.args[0])))

    assert matches == [manifest]


def test_prepare_private_kaggle_dataset_checks_b0_gate_and_lineage(tmp_path):
    input_dir = tmp_path / "data" / "interim" / "expand" / "b0"
    output_dir = tmp_path / "dataset"
    _write_b0_input(input_dir)

    result = subprocess.run(
        [
            sys.executable,
            str(_SCRIPT),
            "dataset",
            str(input_dir),
            str(output_dir),
            "--dataset-id",
            "owner/tlcn-b0-input",
            "--git-sha",
            _GIT_SHA,
            "--units-name",
            "windows.jsonl",
            "--coverage-name",
            "coverage.json",
        ],
        check=False,
        text=True,
        capture_output=True,
    )

    assert result.returncode == 0, result.stderr
    bundle = json.loads((output_dir / "input_manifest.json").read_text(encoding="utf-8"))
    dataset = json.loads((output_dir / "dataset-metadata.json").read_text(encoding="utf-8"))
    assert bundle["expected_git_sha"] == _GIT_SHA
    assert bundle["snapshot_cutoff"] == "2026-09-04"
    assert dataset["id"] == "owner/tlcn-b0-input"
    assert dataset["licenses"] == [{"name": "other"}]
    assert (output_dir / "windows.jsonl").is_file()


def test_prepare_private_kaggle_dataset_accepts_checked_promotion_run_input(tmp_path):
    input_dir = (
        tmp_path
        / "tmp"
        / "expand-interim-promotion-94e89c93-a911-414a-80c0-ee33f939562a"
        / "expand"
        / "b0_articles"
        / "2026-09-04"
    )
    output_dir = tmp_path / "dataset"
    _write_b0_input(input_dir)

    result = subprocess.run(
        [
            sys.executable,
            str(_SCRIPT),
            "dataset",
            str(input_dir),
            str(output_dir),
            "--dataset-id",
            "owner/tlcn-b0-input",
            "--git-sha",
            _GIT_SHA,
            "--units-name",
            "windows.jsonl",
            "--coverage-name",
            "coverage.json",
        ],
        check=False,
        cwd=tmp_path,
        text=True,
        capture_output=True,
    )

    assert result.returncode == 0, result.stderr
    manifest = json.loads((output_dir / "input_manifest.json").read_text(encoding="utf-8"))
    assert (
        manifest["input_sha256"]["windows.jsonl"]
        == hashlib.sha256((input_dir / "windows.jsonl").read_bytes()).hexdigest()
    )


def test_prepare_kaggle_dataset_rejects_blocked_coverage(tmp_path):
    input_dir = tmp_path / "data" / "interim" / "expand" / "b0"
    output_dir = tmp_path / "dataset"
    _write_b0_input(input_dir, blockers=1)

    result = subprocess.run(
        [
            sys.executable,
            str(_SCRIPT),
            "dataset",
            str(input_dir),
            str(output_dir),
            "--dataset-id",
            "owner/tlcn-b0-input",
            "--git-sha",
            _GIT_SHA,
            "--units-name",
            "windows.jsonl",
            "--coverage-name",
            "coverage.json",
        ],
        check=False,
        text=True,
        capture_output=True,
    )

    assert result.returncode != 0
    assert "coverage gate" in result.stderr
    assert not output_dir.exists()


def test_prepare_kaggle_dataset_rejects_non_expand_namespace(tmp_path):
    input_dir = tmp_path / "data" / "interim" / "baseline" / "b0"
    output_dir = tmp_path / "dataset"
    _write_b0_input(input_dir)

    result = subprocess.run(
        [
            sys.executable,
            str(_SCRIPT),
            "dataset",
            str(input_dir),
            str(output_dir),
            "--dataset-id",
            "owner/tlcn-b0-input",
            "--git-sha",
            _GIT_SHA,
            "--units-name",
            "windows.jsonl",
            "--coverage-name",
            "coverage.json",
        ],
        check=False,
        text=True,
        capture_output=True,
    )

    assert result.returncode != 0
    assert "namespace data/interim/expand" in result.stderr
    assert not output_dir.exists()


def test_prepare_kernel_sets_private_gpu_and_dataset_metadata(tmp_path):
    output_dir = tmp_path / "kernel"

    result = subprocess.run(
        [
            sys.executable,
            str(_SCRIPT),
            "kernel",
            str(output_dir),
            "--dataset-id",
            "owner/tlcn-b0-input",
            "--kernel-id",
            "owner/tlcn-b0-index",
        ],
        check=False,
        text=True,
        capture_output=True,
    )

    assert result.returncode == 0, result.stderr
    metadata = json.loads((output_dir / "kernel-metadata.json").read_text(encoding="utf-8"))
    assert metadata["is_private"] == "true"
    assert metadata["enable_gpu"] == "true"
    assert metadata["enable_internet"] == "true"
    assert metadata["machine_shape"] == "NvidiaTeslaT4"
    assert metadata["dataset_sources"] == ["owner/tlcn-b0-input"]
    assert (output_dir / "dense_index.ipynb").is_file()
