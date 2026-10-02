import ast
import hashlib
import json
import os
import subprocess
import sys
import zipfile
from pathlib import Path
from types import SimpleNamespace

import pytest

from scripts import import_provision_kaggle as kaggle_import
from scripts import kaggle_provision_index as helper
from tests.integration.test_provision_index import _provision_fixture


def _repo_fixture(tmp_path):
    repo_root = tmp_path / "repo"
    units_path, catalog_path, _ = _provision_fixture(repo_root)
    units = [
        json.loads(line)
        for line in units_path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    units[0]["provenance"]["artifact_id"] = "11111111-1111-4111-8111-111111111111"
    units_path = (
        repo_root / "data/interim/expand/logical_units/2026-09-04/"
        "remediation_2026-09-26_v4/logical_retrieval_units.jsonl"
    )
    units_path.parent.mkdir(parents=True)
    units_path.write_text(
        "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in units),
        encoding="utf-8",
    )
    units_sha = hashlib.sha256(units_path.read_bytes()).hexdigest()
    run_path = units_path.parent / "run.json"
    run = json.loads(
        (repo_root / "data/interim/expand/logical_units/2026-09-04/logical_retrieval_units.jsonl")
        .parent.joinpath("run.json")
        .read_text(encoding="utf-8")
    )
    run["logical_units_run_id"] = "8974484b-ada5-427d-8a17-6b258aa2b9f0"
    run["output_sha256"]["logical_retrieval_units.jsonl"] = units_sha
    helper._write_json(run_path, run)
    target_catalog = repo_root / "data/interim/expand/catalog/2026-09-04/augmented/expanded.json"
    target_catalog.parent.mkdir(parents=True)
    target_catalog.write_bytes(catalog_path.read_bytes())

    (repo_root / "README.md").write_text("Readme fixture\n", encoding="utf-8")
    (repo_root / "pyproject.toml").write_text("[project]\nname='fixture'\n", encoding="utf-8")
    (repo_root / "src/labor_law_rag").mkdir(parents=True)
    (repo_root / "src/labor_law_rag/__init__.py").write_text("", encoding="utf-8")
    (repo_root / "src/labor_law_rag/index.py").write_text("VALUE = 1\n", encoding="utf-8")
    (repo_root / "reviewer_A.csv").write_text("do-not-ship\n", encoding="utf-8")
    (repo_root / "tmp/review.json").parent.mkdir(parents=True)
    (repo_root / "tmp/review.json").write_text("do-not-ship\n", encoding="utf-8")

    input_dir = repo_root / "artifacts/runs/expand/2026-09-04/c1_kaggle/2026-10-01/input"
    kernel_dir = repo_root / "artifacts/runs/expand/2026-09-04/c1_kaggle/2026-10-01/kernel"
    input_dir.mkdir(parents=True)
    kernel_dir.mkdir(parents=True)
    helper._write_json(
        input_dir / "dataset-metadata.json",
        {
            "title": "INSERT_TITLE_HERE",
            "id": "phctontrn/INSERT_SLUG_HERE",
            "licenses": [{"name": "CC0-1.0"}],
        },
    )
    helper._write_json(
        kernel_dir / "kernel-metadata.json",
        {
            "id": "phctontrn/INSERT_KERNEL_SLUG_HERE",
            "title": "INSERT_TITLE_HERE",
            "code_file": "INSERT_CODE_FILE_PATH_HERE",
            "language": "python",
            "kernel_type": "notebook",
            "is_private": "true",
            "enable_gpu": "false",
            "enable_tpu": "false",
            "enable_internet": "true",
            "machine_shape": "",
            "dataset_sources": [],
            "competition_sources": [],
            "kernel_sources": [],
            "model_sources": [],
        },
    )
    return repo_root, input_dir, kernel_dir


def test_prepare_packages_only_pinned_inputs_and_notebook_is_clean(tmp_path):
    repo_root, input_dir, kernel_dir = _repo_fixture(tmp_path)

    manifest = helper.build_input_bundle(
        repo_root,
        input_dir,
        source_local_git_sha="6744bf65458fe9fa15a3ee5ba1a076deb9759bef",
    )
    checked, manifest_sha = helper.verify_input_bundle(input_dir, repo_root)
    notebook_path, metadata_path = helper.build_notebook(
        kernel_dir, input_dir / "input_manifest.json"
    )

    assert checked == manifest
    assert len(manifest_sha) == 64
    assert manifest["base_git_sha"] == helper.BASE_GIT_SHA
    assert manifest["model_revision"] == helper.MODEL_REVISION
    assert manifest["counts"]["units"] == 4
    assert manifest["counts"]["unit_types"] == {
        "LEGISLATIVE_ACTION": 1,
        "PROVISION_VERSION": 2,
        "RELATION_SUMMARY": 1,
    }
    assert manifest["source_run_uuid"] == "8974484b-ada5-427d-8a17-6b258aa2b9f0"
    assert manifest["source_uuids"] == ["11111111-1111-4111-8111-111111111111"]
    assert set(manifest["source_sha256"]) == {
        "logical_retrieval_units.jsonl",
        "run.json",
        "catalog.json",
    }
    assert manifest["source_bundle_sha256"] == manifest["source_bundle"]["sha256"]
    assert manifest["code_snapshot_sha256"] == manifest["code_snapshot"]["sha256"]
    assert manifest["scope"] == "CONTENT_INDEX"
    assert manifest["normative_snapshot_status"] == "NOT_CERTIFIED"

    with zipfile.ZipFile(input_dir / "source_bundle.zip") as archive:
        assert set(archive.namelist()) == {path.as_posix() for path in helper._SOURCE_PATHS}
    with zipfile.ZipFile(input_dir / "code_snapshot.zip") as archive:
        names = set(archive.namelist())
        assert names == set(manifest["code_files"])
        assert "reviewer_A.csv" not in names
        assert "tmp/review.json" not in names

    dataset_metadata = json.loads((input_dir / "dataset-metadata.json").read_text(encoding="utf-8"))
    assert dataset_metadata["id"] == helper.INPUT_DATASET_ID
    assert 6 <= len(dataset_metadata["title"]) <= 50
    assert dataset_metadata["licenses"] == [{"name": "other"}]
    kernel_metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
    assert kernel_metadata["id"] == helper.KERNEL_ID
    assert kernel_metadata["dataset_sources"] == [helper.INPUT_DATASET_ID]
    assert kernel_metadata["enable_gpu"] is True
    assert kernel_metadata["is_private"] is True
    assert 6 <= len(kernel_metadata["title"]) <= 50
    notebook = json.loads(notebook_path.read_text(encoding="utf-8"))
    assert all(
        cell["outputs"] == [] and cell["execution_count"] is None for cell in notebook["cells"]
    )
    cell_source = "".join(notebook["cells"][0]["source"])
    assert helper._sha256_file(input_dir / "input_manifest.json") in cell_source
    assert 'get_secret("gh-token")' not in cell_source
    assert "UserSecretsClient" not in cell_source
    assert "_clone_exact_commit" not in cell_source
    assert "rev-parse" not in cell_source
    assert "base_git_sha_provenance" in cell_source
    assert "EXPECTED_INPUT_MANIFEST_SHA256" in cell_source
    assert 'Path("/kaggle/input").rglob("input_manifest.json")' in cell_source
    assert cell_source.index("_sha256_file(manifest_path) !=") < cell_source.index(
        "json.loads(manifest_path"
    )
    assert cell_source.index("if code_hashes !=") < cell_source.index("repo_dir.mkdir()")
    assert 'repo_dir = Path("/kaggle/working/repo")' in cell_source
    compile(cell_source, notebook_path.name, "exec")


def test_prepare_roundtrips_a_new_logical_units_stage(tmp_path):
    repo_root, input_dir, kernel_dir = _repo_fixture(tmp_path)
    old_units_path = repo_root / helper._SOURCE_PATHS[0]
    old_run_path = repo_root / helper._SOURCE_PATHS[1]
    units_path = (
        repo_root / "data/interim/expand/logical_units/2026-09-04/"
        "binary_scope_2026-10-01/logical_retrieval_units.jsonl"
    )
    units_path.parent.mkdir(parents=True)
    units_path.write_bytes(old_units_path.read_bytes())
    run = json.loads(old_run_path.read_text(encoding="utf-8"))
    run["logical_units_run_id"] = "3c63aefd-17c8-47a8-8a3d-6e092dcdaec4"
    helper._write_json(units_path.parent / "run.json", run)
    catalog_path = repo_root / helper._SOURCE_PATHS[2]

    manifest = helper.build_input_bundle(
        repo_root,
        input_dir,
        source_local_git_sha="6744bf65458fe9fa15a3ee5ba1a076deb9759bef",
        units_path=units_path,
        catalog_path=catalog_path,
    )
    checked, _ = helper.verify_input_bundle(
        input_dir, repo_root, units_path=units_path, catalog_path=catalog_path
    )
    imported = kaggle_import._load_input_state(
        input_dir / "input_manifest.json", units_path, catalog_path
    )
    notebook_path, _ = helper.build_notebook(kernel_dir, input_dir / "input_manifest.json")

    new_units_name = units_path.relative_to(repo_root).as_posix()
    new_run_name = (units_path.parent / "run.json").relative_to(repo_root).as_posix()
    assert checked == manifest
    assert imported[0] == manifest
    assert imported[1]["logical_units_run_id"] == run["logical_units_run_id"]
    assert set(manifest["source_files"]) == {
        new_units_name,
        new_run_name,
        helper._SOURCE_PATHS[2].as_posix(),
    }
    assert manifest["source_run_uuid"] == run["logical_units_run_id"]
    with zipfile.ZipFile(input_dir / "source_bundle.zip") as archive:
        assert set(archive.namelist()) == set(manifest["source_files"])
    cell_source = "".join(json.loads(notebook_path.read_text())["cells"][0]["source"])
    assert new_units_name in cell_source
    assert "remediation_2026-09-26_v4/logical_retrieval_units.jsonl" not in cell_source
    compile(cell_source, notebook_path.name, "exec")


def test_source_path_rejects_outside_repository_and_symlinks(tmp_path):
    repo_root, _, _ = _repo_fixture(tmp_path)
    with pytest.raises(helper.TransferError, match="repository"):
        helper._collect_source_state(
            repo_root, units_path=tmp_path / "outside/logical_retrieval_units.jsonl"
        )

    symlink_path = (
        repo_root / "data/interim/expand/logical_units/2026-09-04/"
        "binary_scope_2026-10-01/logical_retrieval_units.jsonl"
    )
    symlink_path.parent.mkdir(parents=True)
    symlink_path.symlink_to(repo_root / helper._SOURCE_PATHS[0])
    with pytest.raises(helper.TransferError, match="symbolic link"):
        helper._collect_source_state(repo_root, units_path=symlink_path)


@pytest.mark.parametrize(
    "member_name, symlink", [("../escape.txt", False), ("/escape.txt", False), ("safe/link", True)]
)
def test_safe_extract_rejects_traversal_absolute_and_symlink_before_writing(
    tmp_path, member_name, symlink
):
    archive_path = tmp_path / "unsafe.zip"
    target_dir = tmp_path / "extracted"
    with zipfile.ZipFile(archive_path, "w") as archive:
        info = zipfile.ZipInfo(member_name)
        if symlink:
            info.external_attr = 0o120777 << 16
        archive.writestr(info, "outside")

    with pytest.raises(ValueError):
        helper.safe_extract_zip(archive_path, target_dir)
    assert not target_dir.exists()
    assert not (tmp_path / "escape.txt").exists()


def test_input_manifest_rejects_tampered_data_or_code_archive(tmp_path):
    repo_root, input_dir, _ = _repo_fixture(tmp_path)
    helper.build_input_bundle(
        repo_root,
        input_dir,
        source_local_git_sha="6744bf65458fe9fa15a3ee5ba1a076deb9759bef",
    )
    code_archive = input_dir / "code_snapshot.zip"
    code_archive.write_bytes(code_archive.read_bytes() + b"tampered")

    with pytest.raises(helper.TransferError, match="archive checksum"):
        helper.verify_input_bundle(input_dir, repo_root)

    code_archive.write_bytes(code_archive.read_bytes()[:-8])
    units_path = repo_root / helper._SOURCE_PATHS[0]
    units_path.write_bytes(units_path.read_bytes() + b"\n")
    with pytest.raises(ValueError):
        helper.verify_input_bundle(input_dir, repo_root)


def test_clone_helper_uses_fake_askpass_without_exposing_secret(tmp_path):
    secret = "fixture-secret-never-print"
    calls = []

    def fake_run(command, **kwargs):
        environment = kwargs["env"]
        assert secret not in " ".join(command)
        assert environment["TLCN_GH_TOKEN"] == secret
        askpass = Path(environment["GIT_ASKPASS"])
        helper_source = askpass.read_text(encoding="utf-8")
        assert "TLCN_GH_TOKEN" in helper_source
        assert secret not in helper_source
        calls.append((list(command), askpass, environment.copy(), kwargs))
        output = helper.BASE_GIT_SHA if command[-2:] == ["rev-parse", "HEAD"] else ""
        return SimpleNamespace(stdout=output)

    helper._clone_exact_commit(
        tmp_path / "clone",
        helper.BASE_GIT_SHA,
        secret,
        run=fake_run,
    )
    assert len(calls) == 4
    assert all(item[3]["check"] is True for item in calls)
    assert all(secret not in repr(item[0]) for item in calls)
    assert all(not item[1].exists() for item in calls)
    assert all(secret not in item[2].get("GIT_ASKPASS", "") for item in calls)
    assert calls[0][0][3:5] == ["clone", "--no-checkout"]


def test_native_extracted_payload_checks_members_and_embedded_runtime_globals(tmp_path):
    repo_root, input_dir, kernel_dir = _repo_fixture(tmp_path)
    manifest = helper.build_input_bundle(
        repo_root,
        input_dir,
        source_local_git_sha="6744bf65458fe9fa15a3ee5ba1a076deb9759bef",
    )
    notebook_path, _ = helper.build_notebook(kernel_dir, input_dir / "input_manifest.json")
    cell_source = "".join(json.loads(notebook_path.read_text())["cells"][0]["source"])
    definitions = cell_source.split("start = time.monotonic()", maxsplit=1)[0]
    namespace = {}
    # Thực thi các helper stdlib được nhúng trong notebook để bắt lỗi thiếu global.
    exec(compile(definitions, notebook_path.name, "exec"), namespace)  # noqa: S102

    mounted = tmp_path / "kaggle-input"
    mounted.mkdir()
    (mounted / "input_manifest.json").write_bytes((input_dir / "input_manifest.json").read_bytes())
    source_tree = mounted / "source_bundle"
    code_tree = mounted / "code_snapshot"
    helper.safe_extract_zip(input_dir / "source_bundle.zip", source_tree, manifest["source_files"])
    helper.safe_extract_zip(input_dir / "code_snapshot.zip", code_tree, manifest["code_files"])

    source_stage = mounted / "stage-source"
    code_stage = mounted / "stage-code"
    source_hashes = namespace["_copy_verified_tree"](
        source_tree, source_stage, manifest["source_files"]
    )
    code_hashes = namespace["_copy_verified_tree"](code_tree, code_stage, manifest["code_files"])
    assert source_hashes == {
        name: item["sha256"] for name, item in manifest["source_files"].items()
    }
    assert code_hashes == {name: item["sha256"] for name, item in manifest["code_files"].items()}

    tampered = code_tree / "src/labor_law_rag/index.py"
    tampered.write_text("VALUE = 2\n", encoding="utf-8")
    with pytest.raises(namespace["TransferError"], match="checksum payload sai"):
        namespace["_copy_verified_tree"](
            code_tree, mounted / "stage-tampered", manifest["code_files"]
        )
    assert not (mounted / "stage-tampered").exists()

    symlink_tree = mounted / "symlink-code"
    helper.shutil.copytree(code_tree, symlink_tree)
    outside_src = mounted / "outside-src"
    helper.shutil.copytree(symlink_tree / "src", outside_src)
    helper.shutil.rmtree(symlink_tree / "src")
    (symlink_tree / "src").symlink_to(outside_src, target_is_directory=True)
    with pytest.raises(namespace["TransferError"], match="symlink"):
        namespace["_copy_verified_tree"](
            symlink_tree, mounted / "stage-symlink", manifest["code_files"]
        )
    assert not (mounted / "stage-symlink").exists()

    assert 'input_layout = "native_extracted"' in cell_source
    assert '"archive_sha256_verified": input_layout == "zip_archive"' in cell_source
    assert '"member_validation": member_validation' in cell_source


def test_runtime_bootstrap_imports_provision_from_verified_src_in_clean_python(tmp_path):
    repo_root = tmp_path / "repo"
    module_path = repo_root / "src/labor_law_rag/indexing/provision.py"
    module_path.parent.mkdir(parents=True)
    (module_path.parents[1] / "__init__.py").write_text("", encoding="utf-8")
    (module_path.parent / "__init__.py").write_text("", encoding="utf-8")
    module_path.write_text("SOURCE_MARKER = 'verified-src-layout'\n", encoding="utf-8")
    cell_source = helper._runtime_cell("a" * 64)
    syntax_tree = ast.parse(cell_source)
    bootstrap_nodes = [
        node
        for node in syntax_tree.body
        if isinstance(node, ast.FunctionDef) and node.name == "_import_verified_provision_module"
    ]
    assert len(bootstrap_nodes) == 1
    bootstrap_source = ast.get_source_segment(cell_source, bootstrap_nodes[0])
    child_source = "\n".join(
        (
            "import importlib",
            "import sys",
            "from pathlib import Path",
            bootstrap_source,
            f"module = _import_verified_provision_module(Path({str(repo_root)!r}))",
            "print(Path(module.__file__).resolve())",
        )
    )

    result = subprocess.run(
        [sys.executable, "-S", "-c", child_source],
        cwd=tmp_path,
        env={"PATH": os.environ.get("PATH", "")},
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == module_path.resolve().as_posix()
