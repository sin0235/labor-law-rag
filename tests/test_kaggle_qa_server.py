import ast
import hashlib
import json
import zipfile
from datetime import datetime, timezone
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from urllib.parse import urlsplit

import pytest

from scripts import kaggle_qa_server as server


def test_root_defaults_to_script_checkout():
    assert server.ROOT == Path(server.__file__).resolve().parents[1]


def test_overlays_cover_generation_modules_imported_by_overlaid_code():
    # Gói web QA chép OVERLAYS đè lên snapshot cũ: module generation mới mà thiếu trong danh sách thì
    # import lỗi trên Kaggle. citations.py đã có từ trước và lấy theo snapshot.
    from_snapshot = {"src/labor_law_rag/generation/citations.py"}
    pending: list[str] = list(server.OVERLAYS)
    seen: set[str] = set(pending)
    while pending:
        tree = ast.parse((server.ROOT / pending.pop()).read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if not isinstance(node, ast.ImportFrom) or not node.module:
                continue
            if not node.module.startswith("labor_law_rag.generation"):
                continue
            for module in [node.module, *(f"{node.module}.{alias.name}" for alias in node.names)]:
                path = f"src/{module.replace('.', '/')}.py"
                if path not in seen and (server.ROOT / path).is_file():
                    seen.add(path)
                    pending.append(path)
    generation = {path for path in seen if path.startswith("src/labor_law_rag/generation/")}
    assert generation - set(server.OVERLAYS) - from_snapshot == set()


def _offline_bundle_fixture(tmp_path, monkeypatch):
    root = tmp_path / "current-checkout"
    root.mkdir()
    corpus_dir = "data/processed/expand/2026-09-04/offline-fixture"
    b0_dir = "artifacts/indexes/expand/fixture/b0"
    c1_dir = "artifacts/indexes/expand/fixture/c1"
    graph_dir = "artifacts/indexes/expand/fixture/graph"
    import_receipt = "artifacts/reports/expand/fixture/import_receipt.json"
    verification_receipt = "artifacts/reports/expand/fixture/verification_receipt.json"

    def write_json(relative, value):
        path = root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(value, sort_keys=True) + "\n", encoding="utf-8")
        return path

    def digest(path):
        return hashlib.sha256(path.read_bytes()).hexdigest()

    write_json(f"{corpus_dir}/manifest.json", {"fixture": True})
    selected = {"b0_index_dir": b0_dir, "c1_index_dir": c1_dir, "graph_dir": graph_dir}
    for directory in (b0_dir, c1_dir, graph_dir):
        path = root / directory
        path.mkdir(parents=True)
        write_json(f"{directory}/manifest.json", {"inputs": {}})
        (path / "payload.bin").write_bytes(b"small fixture")
    write_json(f"{graph_dir}/run.json", {"inputs": {}})

    for relative in set(server.OVERLAYS) | {
        "src/labor_law_rag/__init__.py",
        "scripts/kaggle_qa_server.py",
        "pyproject.toml",
        "frontend/index.html",
        "configs/retrieval/c1_full.json",
    }:
        path = root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("fixture hiện hành\n", encoding="utf-8")

    corpus_manifest = root / corpus_dir / "manifest.json"
    c1_relative = c1_dir
    graph_relative = graph_dir
    import_path = write_json(
        import_receipt,
        {
            "namespace": "expand",
            "snapshot_cutoff": "2026-09-04",
            "corpus_dir": corpus_dir,
            "corpus_manifest_sha256": digest(corpus_manifest),
            "c1_index_dir": c1_relative,
            "graph_dir": graph_relative,
        },
    )
    verification_path = write_json(
        verification_receipt,
        {
            "namespace": "expand",
            "snapshot_cutoff": "2026-09-04",
            "corpus_manifest_sha256": digest(corpus_manifest),
            "c1_index_dir": c1_relative,
            "graph_dir": graph_relative,
        },
    )
    pointer_value = {
        "schema_version": 1,
        "namespace": "expand",
        "scope": "OFFLINE_CONTENT_ARTIFACT_SELECTION",
        "snapshot_cutoff": "2026-09-04",
        "corpus_dir": corpus_dir,
        "corpus_manifest_sha256": digest(corpus_manifest),
        **selected,
        "receipt_path": import_receipt,
        "receipt_sha256": digest(import_path),
        "runtime_activated": False,
        "consumer_verification_receipt_path": verification_receipt,
        "consumer_verification_receipt_sha256": digest(verification_path),
    }
    pointer_path = write_json("data/manifests/expand/content_indexes_current.json", pointer_value)
    monkeypatch.setattr(server, "ROOT", root)
    monkeypatch.setattr(server, "CONTENT_POINTER", pointer_path)
    monkeypatch.setattr(
        server, "RUNTIME_POINTER", root / "data/manifests/expand/runtime_current.json"
    )
    monkeypatch.setattr(server, "GRAPH_CONFIG", root / "configs/retrieval/c1_full.json")
    return root, pointer_value


def _verified_snapshot_fixture(root):
    paths = {Path(path) for path in server.OVERLAYS}
    paths.update(
        {
            Path("scripts/kaggle_qa_server.py"),
            Path("pyproject.toml"),
            server.GRAPH_CONFIG.relative_to(root),
        }
    )
    paths.update(
        path.relative_to(root) for path in (root / "frontend").rglob("*") if path.is_file()
    )
    return {
        "files": {
            path.as_posix(): {
                "sha256": hashlib.sha256((root / path).read_bytes()).hexdigest(),
                "bytes": (root / path).stat().st_size,
            }
            for path in sorted(paths)
        }
    }


def test_collect_bundle_uses_current_root_and_pointer_selected_c1(tmp_path, monkeypatch):
    root, pointer = _offline_bundle_fixture(tmp_path, monkeypatch)

    def unexpected_b0_validation(_path):
        raise AssertionError("B0 semantic validator must not run in the C1 packager")

    monkeypatch.setattr(server, "_validate_b0_citations", unexpected_b0_validation)
    files, lineage = server.collect_bundle()

    for key in (
        "data/manifests/expand/content_indexes_current.json",
        "data/processed/expand/2026-09-04/offline-fixture/manifest.json",
        pointer["receipt_path"],
        pointer["consumer_verification_receipt_path"],
    ):
        assert key in files
    assert lineage["config"]["c1_index_dir"] == pointer["c1_index_dir"]
    assert lineage["config"]["graph_dir"] == pointer["graph_dir"]
    assert lineage["config"]["catalog_pointer_path"] == (
        "data/manifests/expand/content_indexes_current.json"
    )
    assert lineage["config"]["graph_config_path"] == "configs/retrieval/c1_full.json"
    assert lineage["config"]["max_new_tokens"] == 2048
    assert "systems" not in lineage["config"]
    assert lineage["source_project_roots"] == [root.as_posix()]
    assert lineage["scope"] == "OFFLINE_C1_CANDIDATE"
    assert lineage["runtime_activated"] is False
    assert lineage["runtime_pointer"] is None
    expected_snapshot = {
        path.relative_to(root).as_posix() for path in (root / "src/labor_law_rag").rglob("*.py")
    } | {"configs/retrieval/c1_full.json"}
    assert set(lineage["snapshot_manifest"]["files"]) == expected_snapshot
    assert lineage["snapshot_manifest"]["files"]["src/labor_law_rag/generation/excerpts.py"]
    assert lineage["snapshot_manifest"]["files"]["src/labor_law_rag/temporal/support_evidence.py"]
    assert lineage["snapshot_manifest"]["files"]["src/labor_law_rag/temporal/interval_coverage.py"]
    assert "configs/retrieval/c1_full.json" in lineage["snapshot_manifest"]["files"]
    assert server.KAGGLE_PROJECT_ROOT == "/kaggle/working/tlcn"
    assert (root / pointer["c1_index_dir"] / "payload.bin").is_file()


def test_collect_c1_only_does_not_require_another_index(tmp_path, monkeypatch):
    import shutil

    root, pointer = _offline_bundle_fixture(tmp_path, monkeypatch)
    shutil.rmtree(root / pointer["b0_index_dir"])
    files, lineage = server.collect_bundle(c1_only=True)
    assert lineage["config"]["systems"] == ["c1"]
    assert lineage["config"]["max_new_tokens"] == 896
    assert "b0_index_dir" not in lineage["config"]
    assert not any(name.startswith(pointer["b0_index_dir"]) for name in files)
    assert lineage["config"]["c1_index_dir"] == pointer["c1_index_dir"]
    assert lineage["source_project_roots"] == [root.as_posix()]


@pytest.mark.parametrize(
    "tamper",
    [
        None,
        "receipt_hash",
        "binding",
        "policy_hash",
        "policy_binding",
        "runtime_parameters",
        "overlay",
    ],
)
def test_active_c1_runtime_requires_bound_receipt_and_policy(tmp_path, monkeypatch, tamper):
    root, content = _offline_bundle_fixture(tmp_path, monkeypatch)
    verification_path = root / "artifacts/reports/expand/fixture/runtime.json"
    policy = root / "artifacts/models/expand/fixture/policy.json"
    policy.parent.mkdir(parents=True)
    policy.write_text("{}")
    runtime_parameters = {
        "systems": ["c1"],
        "context_token_budget": 4096,
        "max_new_tokens": 896,
        "device": "cuda:1",
        "verifier_device": "cpu",
    }
    verification = {
        "namespace": "expand",
        "snapshot_cutoff": "2026-09-04",
        "status": "C1_RUNTIME_VERIFIED",
        "systems": ["c1"],
        "code_snapshot_manifest_sha256": "a" * 64,
        "c1_index_dir": content["c1_index_dir"],
        "graph_dir": content["graph_dir"],
        "verifier_policy_sha256": hashlib.sha256(policy.read_bytes()).hexdigest(),
        "runtime_parameters": runtime_parameters,
    }
    if tamper == "binding":
        verification["graph_dir"] = "artifacts/indexes/expand/other/graph"
    elif tamper == "policy_binding":
        verification["verifier_policy_sha256"] = "0" * 64
    elif tamper == "runtime_parameters":
        verification["runtime_parameters"] = {**runtime_parameters, "max_new_tokens": 2048}
    verification_path.write_text(json.dumps(verification))
    pointer = {
        "systems": ["c1"],
        "runtime_activated": True,
        "manifest_sha256": "a" * 64,
        "verification_receipt_path": verification_path.relative_to(root).as_posix(),
        "verification_receipt_sha256": server._sha256(verification_path),
        "verifier_policy_path": policy.relative_to(root).as_posix(),
        "verifier_policy_sha256": server._sha256(policy),
    }
    if tamper == "receipt_hash":
        verification_path.write_text("tampered")
    if tamper == "policy_hash":
        pointer.pop("verifier_policy_sha256")
    snapshot_manifest = _verified_snapshot_fixture(root)
    if tamper == "overlay":
        (root / server.OVERLAYS[0]).write_text("changed after snapshot\n")
    server.RUNTIME_POINTER.write_text(json.dumps(pointer))
    monkeypatch.setattr(
        server,
        "_verify_runtime_snapshot",
        lambda _files: (pointer, snapshot_manifest, root / "snapshot"),
    )
    if tamper is not None:
        with pytest.raises(server.PackageError, match="SHA-256|không khớp|snapshot"):
            server.collect_bundle()
    else:
        files, lineage = server.collect_bundle()
        assert lineage["runtime_activated"] is True and lineage["scope"] == "C1_RUNTIME"
        assert lineage["config"]["systems"] == ["c1"]
        assert lineage["config"]["max_new_tokens"] == 896
        assert lineage["config"]["verifier_policy_path"] == pointer["verifier_policy_path"]
        assert pointer["verification_receipt_path"] in files
        assert pointer["verifier_policy_path"] in files


def test_notebook_c1_only_health_and_smoke_follow_runtime_config():
    tree = ast.parse(server._notebook_source("a" * 64, ["/home/example/Projects/TLCN"]))
    names = {"configured_systems", "health_ready", "smoke_questions_for"}
    functions: list[ast.stmt] = [
        node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name in names
    ]
    namespace: dict[str, Any] = {"SMOKE_QUESTION_CATALOG": {"b0": "Câu hỏi B0", "c1": "Câu hỏi C1"}}
    exec(  # noqa: S102
        compile(ast.Module(body=functions, type_ignores=[]), "notebook_systems", "exec"), namespace
    )

    c1_systems = namespace["configured_systems"]({"runtime_config": {"systems": ["c1"]}})
    assert c1_systems == ["c1"]
    assert namespace["health_ready"]({"status": "ready", "systems": ["c1"]}, c1_systems)
    assert not namespace["health_ready"]({"status": "ready", "systems": ["b0", "c1"]}, c1_systems)
    assert namespace["smoke_questions_for"](c1_systems) == {"c1": "Câu hỏi C1"}

    dual_systems = namespace["configured_systems"]({})
    assert dual_systems == ["b0", "c1"]
    assert namespace["health_ready"]({"status": "ready", "systems": ["b0", "c1"]}, dual_systems)
    assert set(namespace["smoke_questions_for"](dual_systems)) == {"b0", "c1"}


def test_notebook_installs_safe_source_project_alias_without_changing_payload(tmp_path):
    project_root = tmp_path / "kaggle" / "working" / "tlcn"
    project_root.mkdir(parents=True)
    payload = project_root / "data" / "manifests" / "expand" / "content.json"
    payload.parent.mkdir(parents=True)
    payload.write_bytes(b"\x00bound payload\xff\n")
    source_root = tmp_path / "home" / "sin235" / "Projects" / "TLCN"
    source_roots = [source_root.as_posix()]
    tree = ast.parse(server._notebook_source("a" * 64, source_roots))
    functions: list[ast.stmt] = [
        node
        for node in tree.body
        if isinstance(node, ast.FunctionDef)
        and node.name in {"validate_source_project_roots", "install_source_project_aliases"}
    ]
    namespace = {
        "Path": Path,
        "PROJECT_ROOT": project_root,
        "EXPECTED_SOURCE_PROJECT_ROOTS": source_roots,
    }
    exec(compile(ast.Module(body=functions, type_ignores=[]), "notebook_alias", "exec"), namespace)  # noqa: S102

    namespace["install_source_project_aliases"](source_roots)

    assert source_root.is_symlink()
    assert source_root.resolve() == project_root.resolve()
    assert (
        source_root / payload.relative_to(project_root)
    ).read_bytes() == b"\x00bound payload\xff\n"
    namespace["install_source_project_aliases"](source_roots)


@pytest.mark.parametrize(
    "source_roots",
    [["relative/TLCN"], ["/tmp/project/../unexpected/TLCN"], ["/tmp/unexpected/TLCN"]],
)
def test_notebook_rejects_invalid_or_unexpected_source_project_roots(tmp_path, source_roots):
    expected_roots = [(tmp_path / "allowed" / "TLCN").as_posix()]
    tree = ast.parse(server._notebook_source("a" * 64, expected_roots))
    functions: list[ast.stmt] = [
        node
        for node in tree.body
        if isinstance(node, ast.FunctionDef)
        and node.name in {"validate_source_project_roots", "install_source_project_aliases"}
    ]
    namespace = {
        "Path": Path,
        "PROJECT_ROOT": tmp_path / "kaggle" / "working" / "tlcn",
        "EXPECTED_SOURCE_PROJECT_ROOTS": expected_roots,
    }
    exec(  # noqa: S102
        compile(ast.Module(body=functions, type_ignores=[]), "notebook_alias_invalid", "exec"),
        namespace,
    )

    with pytest.raises(RuntimeError, match="root|đường dẫn|allowlist"):
        namespace["validate_source_project_roots"](source_roots)


def test_notebook_does_not_replace_existing_source_alias_to_other_path(tmp_path):
    project_root = tmp_path / "kaggle" / "working" / "tlcn"
    project_root.mkdir(parents=True)
    source_root = tmp_path / "home" / "sin235" / "Projects" / "TLCN"
    source_root.parent.mkdir(parents=True)
    source_root.mkdir()
    sentinel = source_root / "keep.bin"
    sentinel.write_bytes(b"existing path")
    source_roots = [source_root.as_posix()]
    tree = ast.parse(server._notebook_source("a" * 64, source_roots))
    functions: list[ast.stmt] = [
        node
        for node in tree.body
        if isinstance(node, ast.FunctionDef)
        and node.name in {"validate_source_project_roots", "install_source_project_aliases"}
    ]
    namespace = {
        "Path": Path,
        "PROJECT_ROOT": project_root,
        "EXPECTED_SOURCE_PROJECT_ROOTS": source_roots,
    }
    exec(  # noqa: S102
        compile(ast.Module(body=functions, type_ignores=[]), "notebook_alias_existing", "exec"),
        namespace,
    )

    with pytest.raises(RuntimeError, match="existing|đã tồn tại|khác"):
        namespace["install_source_project_aliases"](source_roots)
    assert sentinel.read_bytes() == b"existing path"


@pytest.mark.parametrize(
    "relative",
    [
        "data/processed/expand/2026-09-04/offline-fixture/manifest.json",
        "artifacts/reports/expand/fixture/import_receipt.json",
        "artifacts/reports/expand/fixture/verification_receipt.json",
    ],
)
def test_content_pointer_rejects_tampered_hashes(tmp_path, monkeypatch, relative):
    root, _pointer = _offline_bundle_fixture(tmp_path, monkeypatch)
    (root / relative).write_text("tampered\n", encoding="utf-8")

    with pytest.raises(server.PackageError, match="SHA-256"):
        server.collect_bundle()


def test_declared_expand_interim_input_is_allowed_only_with_matching_hash(tmp_path, monkeypatch):
    root = tmp_path / "project"
    relative = Path(
        "data/interim/expand/2026-09-04/primary_boundary_known_2026-10-13"
        "/transitions/addition_version_candidates.jsonl"
    )
    source = root / relative
    source.parent.mkdir(parents=True)
    source.write_bytes(b'{"candidate":"fixture"}\n')
    monkeypatch.setattr(server, "ROOT", root)
    digest = hashlib.sha256(source.read_bytes()).hexdigest()
    manifest = {"input_hashes": {relative.as_posix(): digest}}

    files = {}
    assert server._add_declared_inputs(files, manifest, "graph_run") == [source]
    assert files[relative.as_posix()]["sha256"] == digest

    with pytest.raises(server.PackageError, match="SHA-256"):
        server._add_declared_inputs(
            {}, {"input_hashes": {relative.as_posix(): "0" * 64}}, "graph_run"
        )

    outside_expand = Path("data/interim/other/undeclared_scope.jsonl")
    with pytest.raises(server.PackageError, match="allowlist"):
        server._add_declared_inputs(
            {}, {"input_hashes": {outside_expand.as_posix(): digest}}, "graph_run"
        )


@pytest.mark.parametrize("field", ["c1_index_dir", "graph_dir"])
def test_content_pointer_rejects_path_escape(tmp_path, monkeypatch, field):
    root, pointer = _offline_bundle_fixture(tmp_path, monkeypatch)
    pointer[field] = "../outside/index"
    (root / "data/manifests/expand/content_indexes_current.json").write_text(
        json.dumps(pointer), encoding="utf-8"
    )

    with pytest.raises(server.PackageError, match="canonical|allowlist"):
        server.collect_bundle()


@pytest.mark.parametrize("field", ["c1_index_dir", "graph_dir"])
def test_content_pointer_rejects_wrong_index_root(tmp_path, monkeypatch, field):
    root, pointer = _offline_bundle_fixture(tmp_path, monkeypatch)
    pointer[field] = "data/processed/expand/fixture/not-an-index"
    (root / "data/manifests/expand/content_indexes_current.json").write_text(
        json.dumps(pointer), encoding="utf-8"
    )

    with pytest.raises(server.PackageError, match="allowlist"):
        server.collect_bundle()


def test_content_pointer_rejects_symlink_index_path(tmp_path, monkeypatch):
    root, pointer = _offline_bundle_fixture(tmp_path, monkeypatch)
    link = root / "artifacts/indexes/expand/fixture/c1_link"
    link.symlink_to(root / pointer["c1_index_dir"], target_is_directory=True)
    pointer["c1_index_dir"] = link.relative_to(root).as_posix()
    (root / "data/manifests/expand/content_indexes_current.json").write_text(
        json.dumps(pointer), encoding="utf-8"
    )

    with pytest.raises(server.PackageError, match="symlink"):
        server.collect_bundle()


def test_runtime_snapshot_still_rejects_manifest_hash_mismatch(tmp_path, monkeypatch):
    root = tmp_path / "runtime-project"
    manifest_path = root / "data/manifests/expand/code_manifest.json"
    snapshot_path = root / "data/manifests/expand/snapshots/current"
    manifest_path.parent.mkdir(parents=True)
    snapshot_path.mkdir(parents=True)
    runtime_pointer = root / "data/manifests/expand/runtime_current.json"
    runtime_pointer.write_text(
        json.dumps(
            {
                "namespace": "expand",
                "snapshot_cutoff": "2026-09-04",
                "manifest_path": "data/manifests/expand/code_manifest.json",
                "code_snapshot": "data/manifests/expand/snapshots/current",
                "manifest_sha256": "0" * 64,
            }
        ),
        encoding="utf-8",
    )
    manifest_path.write_text('{"files": {"x.py": {}}}\n', encoding="utf-8")
    monkeypatch.setattr(server, "ROOT", root)
    monkeypatch.setattr(server, "RUNTIME_POINTER", runtime_pointer)

    with pytest.raises(server.PackageError, match="không khớp SHA-256"):
        server._verify_runtime_snapshot({})


def test_runtime_receipt_binds_full_debug_log_hash(tmp_path):
    debug_path = tmp_path / "debug.jsonl"
    debug_path.write_text('{"stage":"RESPONSE"}\n')
    receipt_path = tmp_path / "receipt.json"
    tree = ast.parse(server.NOTEBOOK_CELL)
    functions: list[ast.stmt] = [
        node
        for node in tree.body
        if isinstance(node, ast.FunctionDef)
        and node.name in {"sha256_stream", "sha256_file", "save_receipt"}
    ]
    namespace = {
        "hashlib": hashlib,
        "json": json,
        "Path": type(tmp_path),
        "datetime": datetime,
        "timezone": timezone,
        "receipt": {},
        "DEBUG_LOG": debug_path,
        "RECEIPT_PATH": receipt_path,
    }
    exec(compile(ast.Module(body=functions, type_ignores=[]), "receipt", "exec"), namespace)  # noqa: S102
    namespace["save_receipt"]("SERVING")
    receipt = json.loads(receipt_path.read_text())
    assert receipt["debug_log"]["sha256"] == hashlib.sha256(debug_path.read_bytes()).hexdigest()


def test_b0_citation_gate_rejects_units_without_provenance(tmp_path, monkeypatch):
    monkeypatch.setattr(server, "ROOT", tmp_path)
    index = tmp_path / "b0"
    (index / "metadata").mkdir(parents=True)
    units = tmp_path / "logical_retrieval_units.jsonl"
    units.write_text(
        json.dumps({"unit_id": "u1", "version_id": "v1", "provenance": {}}) + "\n",
        encoding="utf-8",
    )
    (index / "metadata/index_manifest.json").write_text(
        json.dumps(
            {
                "inputs": {
                    "logical_retrieval_units.jsonl": {
                        "path": str(units),
                        "sha256": hashlib.sha256(units.read_bytes()).hexdigest(),
                    }
                }
            }
        ),
        encoding="utf-8",
    )
    (index / "metadata/metadata.jsonl").write_text(
        json.dumps(
            {
                "unit_id": "u1",
                "source_entity_id": "v1",
                "document": {"title": "Văn bản"},
                "structure": {"path": ["ARTICLE:36"]},
            }
        )
        + "\n",
        encoding="utf-8",
    )

    with pytest.raises(server.PackageError, match="citation source-grounded"):
        server._validate_b0_citations(index)

    # URL có thật vẫn chưa đủ nếu thiếu binding artifact mà verifier cần.
    incomplete = {
        "unit_id": "u1",
        "source_entity_id": "v1",
        "version_id": "v1",
        "provenance": {"official_source_url": "https://vbpl.vn/van-ban/1"},
    }
    units.write_text(json.dumps(incomplete) + "\n", encoding="utf-8")
    with pytest.raises(server.PackageError, match="citation source-grounded"):
        server._validate_b0_citations(index)
    incomplete["provenance"].update(
        artifact_id="source-1", artifact_sha256="a" * 64, artifact_locator="$.content[1]"
    )
    units.write_text(json.dumps(incomplete) + "\n", encoding="utf-8")
    assert server._validate_b0_citations(index)["units"] == 1


def test_build_package_hashes_generated_config_and_writes_upload_files(tmp_path, monkeypatch):
    root = tmp_path / "project"
    root.mkdir()
    source = root / "src/labor_law_rag/__init__.py"
    source.parent.mkdir(parents=True)
    source.write_text("__version__ = 'test'\n", encoding="utf-8")
    pointer = root / "data/manifests/expand/runtime_current.json"
    pointer.parent.mkdir(parents=True)
    pointer.write_text("{}\n", encoding="utf-8")
    run_root = root / "artifacts/runs/expand/web_qa_2026-10-03"
    run_root.parent.mkdir(parents=True)

    monkeypatch.setattr(server, "ROOT", root)
    monkeypatch.setattr(server, "RUN_ROOT", run_root)
    monkeypatch.setattr(server, "RUNTIME_POINTER", pointer)
    digest = hashlib.sha256(source.read_bytes()).hexdigest()
    files = {
        "src/labor_law_rag/__init__.py": {
            "path": "src/labor_law_rag/__init__.py",
            "source_path": "src/labor_law_rag/__init__.py",
            "sha256": digest,
            "bytes": source.stat().st_size,
            "origin": "verified_runtime_snapshot",
            "origins": ["verified_runtime_snapshot"],
        }
    }
    lineage = {
        "scope": "OFFLINE_C1_CANDIDATE",
        "runtime_activated": False,
        "content_pointer_sha256": "c" * 64,
        "runtime_pointer": None,
        "runtime_pointer_sha256": None,
        "source_project_roots": [root.as_posix()],
        "snapshot_manifest": {
            "schema_version": 1,
            "scope": "OFFLINE_C1_CANDIDATE",
            "files": {
                "src/labor_law_rag/__init__.py": {"sha256": digest, "bytes": source.stat().st_size}
            },
        },
        "b0_index_dir": "data/processed/expand/2026-09-04/indexes/b0",
        "b0_citation_audit": {"units": 1},
        "config": {
            "b0_index_dir": "data/processed/expand/2026-09-04/indexes/b0",
            "c1_index_dir": "data/processed/expand/2026-09-04/indexes/c1",
            "graph_dir": "data/processed/expand/2026-09-04/graph",
            "catalog_pointer_path": "data/manifests/expand/content_indexes_current.json",
        },
    }
    lineage["code_snapshot_manifest_sha256"] = hashlib.sha256(
        server._json_bytes(lineage["snapshot_manifest"])
    ).hexdigest()
    monkeypatch.setattr(server, "collect_bundle", lambda _index: (files, lineage))

    def forbid_payload_copy(*_args, **_kwargs):
        raise AssertionError("Không nhân đôi payload trong lúc công bố package")

    monkeypatch.setattr(server.shutil, "copytree", forbid_payload_copy)

    assert server._package_output_path(None) == run_root / "package"
    output = server.build_package(root / "unused")
    bundle_manifest_path = output / "dataset/bundle_manifest.json"
    bundle_manifest = json.loads(bundle_manifest_path.read_text(encoding="utf-8"))
    notebook_path = output / "kernel/tlcn-web-qa-2026-10-03.ipynb"
    notebook = json.loads(notebook_path.read_text(encoding="utf-8"))
    cell = "".join(notebook["cells"][0]["source"])

    assert (output / "dataset/dataset-metadata.json").is_file()
    dataset_metadata = json.loads(
        (output / "dataset/dataset-metadata.json").read_text(encoding="utf-8")
    )
    kernel_metadata = json.loads(
        (output / "kernel/kernel-metadata.json").read_text(encoding="utf-8")
    )
    assert kernel_metadata["id"] == "phctontrn/tlcn-web-qa-b0-c1"
    assert dataset_metadata["id"] == server.DATASET_ID
    assert bundle_manifest["scope"] == "WEB_QA"
    assert bundle_manifest["lineage"]["scope"] == "OFFLINE_C1_CANDIDATE"
    assert bundle_manifest["lineage"]["runtime_activated"] is False
    assert bundle_manifest["lineage"]["source_project_roots"] == [root.as_posix()]
    assert bundle_manifest["lineage"]["input_hashes"] == {}
    assert "web_qa_config.json" in {row["path"] for row in bundle_manifest["files"]}
    assert (
        bundle_manifest["archive"]["sha256"]
        == hashlib.sha256((output / "dataset/payload.zip").read_bytes()).hexdigest()
    )
    with zipfile.ZipFile(output / "dataset/payload.zip") as archive:
        assert "web_qa_config.json" in archive.namelist()
        assert "code_snapshot_manifest.json" in archive.namelist()
        generated_config = json.loads(archive.read("web_qa_config.json"))
        assert generated_config["catalog_pointer_path"] == (
            "data/manifests/expand/content_indexes_current.json"
        )
        assert (
            hashlib.sha256(archive.read("code_snapshot_manifest.json")).hexdigest()
            == bundle_manifest["lineage"]["code_snapshot_manifest_sha256"]
        )
    assert root.as_posix() in cell
    compile(cell, notebook_path.name, "exec")

    c1_lineage = {**lineage, "config": {**lineage["config"], "systems": ["c1"]}}
    monkeypatch.setattr(server, "collect_bundle", lambda _index: (files, c1_lineage))
    c1_output = server.build_package(
        root / "unused", root / "artifacts/runs/expand/c1_runtime/package"
    )
    c1_dataset = json.loads(
        (c1_output / "dataset/dataset-metadata.json").read_text(encoding="utf-8")
    )
    c1_kernel = json.loads((c1_output / "kernel/kernel-metadata.json").read_text(encoding="utf-8"))
    assert c1_dataset["id"] == "phctontrn/tlcn-c1-runtime-20261016-input"
    assert c1_dataset["title"] == "TLCN C1 runtime private input"
    assert c1_kernel["id"] == "phctontrn/tlcn-c1-runtime-20261016"
    assert c1_kernel["title"] == "TLCN C1 runtime"
    assert c1_kernel["is_private"] is True
    assert c1_kernel["dataset_sources"] == [c1_dataset["id"]]

    monkeypatch.setattr(server, "collect_bundle", lambda _index: (files, lineage))

    output_dir = root / "artifacts/runs/expand/web_qa_retry/package"
    retry_output = server.build_package(root / "unused", output_dir)
    assert retry_output == output_dir
    with pytest.raises(server.PackageError, match="Không ghi đè package đã có"):
        server.build_package(root / "unused", output_dir)


def test_package_output_must_be_a_new_expand_run(tmp_path, monkeypatch):
    root = tmp_path / "project"
    root.mkdir()
    monkeypatch.setattr(server, "ROOT", root)
    monkeypatch.setattr(
        server,
        "RUN_ROOT",
        root / "artifacts/runs/expand/web_qa_2026-10-03",
    )

    with pytest.raises(server.PackageError, match="package output phải là"):
        server._package_output_path(root / "artifacts/reports/expand/package")
    with pytest.raises(server.PackageError, match="package output phải là"):
        server._package_output_path(root / "data/processed/expand/2026-09-04/runs/new/package")


def test_bootstrap_checks_pins_in_an_isolated_interpreter(tmp_path):
    versions = {
        "torch": "2.6.0+cu124",
        "transformers": "4.51.3",
        "llguidance": "1.3.0",
        "autoawq": "0.2.9",
        "accelerate": "1.6.0",
        "sentencepiece": "0.2.0",
        "safetensors": "0.5.3",
        "huggingface-hub": "0.30.2",
        "sentence-transformers": "5.7.0",
        "fastapi": "0.115.12",
        "uvicorn": "0.34.2",
        "pydantic": "2.11.5",
        "protobuf": "5.29.5",
        "numpy": "2.0.2",
        "scipy": "1.16.3",
        "scikit-learn": "1.6.1",
        "bm25s": "0.3.11",
        "setuptools": "75.8.0",
        "wheel": "0.45.1",
    }
    runtime_python = tmp_path / "runtime/bin/python"
    commands = []

    def run(command, **_options):
        commands.append(command)
        if "-c" in command:
            compile(command[-2], "hardware_probe", "exec")
            names = json.loads(command[-1])
            result = {
                "packages": {name: versions[name] for name in names},
                "gpu": {"cuda": "12.4", "devices": [{"name": "Tesla T4"}] * 2},
            }
            return SimpleNamespace(stdout=json.dumps(result))
        return SimpleNamespace(stdout="")

    tree = ast.parse(server._notebook_source("b" * 64, ["/home/example/Projects/TLCN"]))
    functions: list[ast.stmt] = [
        node
        for node in tree.body
        if isinstance(node, ast.FunctionDef) and node.name in {"install_dependencies", "run_pip"}
    ]
    namespace = {
        "receipt": {},
        "subprocess": SimpleNamespace(run=run),
        "sys": SimpleNamespace(executable="/base/python"),
        "RUNTIME_PYTHON": runtime_python,
        "json": json,
        "report": lambda *_arguments, **_details: None,
    }
    # Chỉ chạy hai hàm của repo với subprocess giả trong test, không cài package hay nạp GPU.
    exec(  # noqa: S102
        compile(ast.Module(body=functions, type_ignores=[]), "bootstrap", "exec"), namespace
    )
    namespace["install_dependencies"]()
    assert commands[0] == [
        "/base/python",
        "-m",
        "venv",
        "--without-pip",
        str(runtime_python.parent.parent),
    ]
    assert "--system-site-packages" not in commands[0]
    assert all(
        command[:7]
        == [
            "/base/python",
            "-I",
            "-m",
            "pip",
            "--python",
            str(runtime_python),
            "--require-virtualenv",
        ]
        for command in commands[1:-1]
    )
    assert commands[-1][0] == str(runtime_python) and "-I" in commands[-1]
    assert namespace["receipt"]["runtime_packages"] == versions
    assert namespace["receipt"]["runtime_python"] == str(runtime_python)
    assert len(namespace["receipt"]["gpu"]["devices"]) == 2
    versions["pydantic"] = "2.0.0"
    with pytest.raises(RuntimeError, match="pydantic"):
        namespace["install_dependencies"]()


def test_smoke_accepts_query_abstention_but_rejects_broken_contract(tmp_path, capsys):
    result = {
        "system": "B0",
        "status": "INSUFFICIENT_EVIDENCE",
        "reason_code": "UNSUPPORTED_CLAIM",
        "answer": "Chưa đủ căn cứ",
        "evidence": [],
        "citations": [],
        "evidence_path": [],
    }

    class _FakeResponse(BytesIO):
        status: int = 200

    def open_response(*args, **kwargs):
        return _FakeResponse(json.dumps(result).encode())

    tree = ast.parse(server.NOTEBOOK_CELL)
    node = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "ask_local")
    namespace = {
        "json": json,
        "hashlib": hashlib,
        "urlsplit": urlsplit,
        "receipt": {},
        "API_LOG": tmp_path / "api.log",
        "DEBUG_LOG": tmp_path / "debug.jsonl",
        "sha256_file": lambda path: hashlib.sha256(path.read_bytes()).hexdigest(),
        "Path": lambda _name: tmp_path / "response.json",
        "SMOKE_QUESTIONS": {"b0": "Câu hỏi"},
        "LEGAL_AS_OF": "2026-09-04",
        "urllib": SimpleNamespace(
            request=SimpleNamespace(Request=lambda *a, **k: None, urlopen=open_response)
        ),
    }
    exec(compile(ast.Module(body=[node], type_ignores=[]), "smoke", "exec"), namespace)  # noqa: S102
    ask = namespace["ask_local"]
    assert ask("b0", "Câu hỏi")["status"] == "INSUFFICIENT_EVIDENCE"
    result.update(status="RUN_FAILURE", reason_code="GENERATOR_UNAVAILABLE")
    with pytest.raises(RuntimeError, match="lỗi thực thi.*GENERATOR_UNAVAILABLE"):
        ask("b0", "Câu hỏi")
    result["status"] = "ANSWERED"
    with pytest.raises(RuntimeError, match="thiếu citation"):
        ask("b0", "Câu hỏi")
    result["citations"] = [{"source_url": "https://vbpl.vn/source"}]
    namespace["DEBUG_LOG"].write_text(
        json.dumps({"system": "B0", "stage": "MODEL_OUTPUT", "raw_output": "fixture"}) + "\n"
    )
    assert ask("b0", "Câu hỏi")["citation_count"] == 1
    assert "QA_DEBUG_EVENT=" in capsys.readouterr().out
    result.update(
        status="PARTIAL",
        reason_code="PARTIAL_EVIDENCE",
        coverage="PARTIAL",
        answer="Một phần câu trả lời có căn cứ.",
        evidence=[
            {
                "evidence_id": "E1",
                "text": "Nguồn",
                "source_window": {"word_start": 12, "word_end": 13, "total_words": 28},
            }
        ],
    )
    partial = ask("b0", "Câu hỏi")
    assert partial["status"] == "PARTIAL"
    assert partial["citation_count"] == 1
    saved = json.loads((tmp_path / "response.json").read_text())
    assert saved["response"]["coverage"] == "PARTIAL"
    assert saved["response"]["reason_code"] == "PARTIAL_EVIDENCE"
    assert saved["response"]["evidence"][0]["source_window"] == {
        "word_start": 12,
        "word_end": 13,
        "total_words": 28,
    }

    result["answer"] = "  "
    with pytest.raises(RuntimeError, match="thiếu citation"):
        ask("b0", "Câu hỏi")
    result["answer"] = "Một phần câu trả lời có căn cứ."
    result["citations"] = []
    with pytest.raises(RuntimeError, match="thiếu citation"):
        ask("b0", "Câu hỏi")
    result["citations"] = [{"source_url": "https://vbpl.vn/source"}]
    result["coverage"] = "SUFFICIENT"
    with pytest.raises(RuntimeError, match="output contract"):
        ask("b0", "Câu hỏi")
    result["coverage"] = "PARTIAL"
    result["reason_code"] = "UNKNOWN"
    with pytest.raises(RuntimeError, match="output contract"):
        ask("b0", "Câu hỏi")
    result["status"] = "SUCCEEDED"
    with pytest.raises(RuntimeError, match="output contract"):
        ask("b0", "Câu hỏi")
