import ast
import base64
import hashlib
import io
import json
import subprocess
import sys
import zipfile

import pytest

from scripts.kaggle import kaggle_evaluation
from scripts.kaggle.kaggle_evaluation import (
    prepare_cohort_job,
    prepare_dataset_job,
    prepare_family_audit_job,
    prepare_gold_author_job,
    prepare_source_evidence_job,
)


def test_dataset_slug_limit_is_checked_before_packaging_or_writing(tmp_path):
    output = tmp_path / "too-long"
    with pytest.raises(ValueError, match="Dataset slug Kaggle"):
        kaggle_evaluation._prepare_job(
            {}, output, kernel_id="user/" + "a" * 44, family_audit_config="job.json"
        )
    assert not output.exists()


def test_family_job_preserves_frozen_bytes_and_uses_private_cpu_transport(tmp_path):
    from tests.integration.test_source_families import _io_fixture

    dataset, gold = _io_fixture(tmp_path)
    output = tmp_path / "job"
    receipt = prepare_family_audit_job(dataset, gold, output, kernel_id="testuser/family-audit")
    metadata = json.loads((output / "kernel-metadata.json").read_bytes())
    assert metadata["is_private"] is True and metadata["enable_gpu"] is False
    assert metadata["enable_internet"] is False
    assert receipt["input_dataset"] == "testuser/family-audit-inputs"
    tree = ast.parse((output / "run_dataset.py").read_text())
    config = next(
        n.value.value
        for n in tree.body
        if isinstance(n, ast.Assign)
        and isinstance(n.targets[0], ast.Name)
        and n.targets[0].id == "FAMILY_AUDIT_CONFIG"
        and isinstance(n.value, ast.Constant)
    )
    assert config == "configs/evaluation/family_audit_job.json"
    with zipfile.ZipFile(output / "dataset/cohort_payload.bin") as archive:
        assert (
            archive.read("data/processed/expand/evaluation/family_source/manifest.json")
            == (dataset / "manifest.json").read_bytes()
        )
        assert not any("raw/" in name or "credential" in name for name in archive.namelist())
    assert not (output / "evaluation_dataset.zip").exists()


def test_family_worker_executes_the_packaged_small_fixture(tmp_path):
    from tests.integration.test_source_families import _io_fixture

    dataset, gold = _io_fixture(tmp_path)
    job = tmp_path / "job"
    prepare_family_audit_job(dataset, gold, job, kernel_id="testuser/family-audit")
    working = tmp_path / "working"
    working.mkdir()
    code = (
        (job / "run_dataset.py")
        .read_text()
        .replace("/kaggle/working", str(working))
        .replace("/kaggle/input", str(job / "dataset"))
    )
    worker = tmp_path / "worker.py"
    worker.write_text(code)
    result = subprocess.run(
        [sys.executable, str(worker)], capture_output=True, text=True, check=False, timeout=30
    )
    assert result.returncode == 0, result.stderr
    receipt = json.loads((working / "evaluation_dataset_execution.json").read_bytes())
    assert receipt["status"] == "SOURCE_GOLD_FAMILIES_AUDITED"
    assert receipt["verification"] == {"valid": True, "queries": 1, "records": 1}
    assert receipt["manifest"]["comprehensive_evaluation_ready"] is False
    assert not (working / "evaluation_project").exists()


def test_history_family_worker_preserves_gold_and_executes_small_fixture(tmp_path, monkeypatch):
    from labor_law_rag.evaluation.cohort_sources import canonical, digest
    from labor_law_rag.evaluation.source_families import build_family_audit
    from labor_law_rag.evaluation.source_gold import build_source_gold
    from labor_law_rag.evaluation.source_history import build_history_gold
    from tests.integration.test_source_families import _io_fixture
    from tests.integration.test_source_history import _fixture as history_fixture

    dataset, first_gold = _io_fixture(tmp_path)
    manifest = json.loads((dataset / "manifest.json").read_bytes())
    records = canonical({"query_id": "q", "question": "Câu hỏi fixture cha."})
    (dataset / "records.jsonl").write_bytes(records)
    manifest["files_sha256"]["records.jsonl"] = digest(records)
    (dataset / "manifest.json").write_bytes(canonical(manifest))
    pack = json.loads((first_gold / "assertions.json").read_bytes())
    pack["source_manifest_sha256"] = digest((dataset / "manifest.json").read_bytes())
    pack_path = tmp_path / "parent_pack.json"
    pack_path.write_bytes(canonical(pack))
    gold = tmp_path / "gold"
    build_source_gold(dataset, pack_path, tmp_path, gold)
    parent = tmp_path / "family"
    build_family_audit(dataset, gold, parent)
    history_pack = history_fixture(tmp_path)
    raw_dir = tmp_path / "data/raw/vbpl/fixture"
    raw_dir.mkdir(parents=True)
    for source in history_pack["sources"].values():
        path = raw_dir / (source["sha256"] + ".json")
        path.write_bytes((tmp_path / source["path"]).read_bytes())
        source["path"] = str(path.relative_to(tmp_path))
    history_pack_path = tmp_path / "history_pack.json"
    history_pack_path.write_bytes(canonical(history_pack))
    history = tmp_path / "history"
    build_history_gold(history_pack_path, tmp_path, history)
    project = kaggle_evaluation.ROOT
    names = ["pyproject.toml", "docs/reports/expand/evaluation_protocol.md"]
    names += [str(p.relative_to(project)) for p in (project / "src/labor_law_rag").rglob("*.py")]
    for name in names:
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes((project / name).read_bytes())
    monkeypatch.setattr(kaggle_evaluation, "ROOT", tmp_path)
    job = tmp_path / "job"
    before = (history / "manifest.json").read_bytes()
    receipt = kaggle_evaluation.prepare_history_family_audit_job(
        dataset, gold, parent, history, job, kernel_id="testuser/history-family"
    )
    metadata = json.loads((job / "kernel-metadata.json").read_bytes())
    assert metadata["is_private"] and not metadata["enable_gpu"]
    assert not metadata["enable_internet"]
    with zipfile.ZipFile(job / "dataset/cohort_payload.bin") as archive:
        assert set(archive.namelist()) == set(receipt["files_sha256"])
        assert (
            archive.read("data/processed/expand/evaluation/family_history/manifest.json") == before
        )
        assert not any("credential" in name or "baseline" in name for name in archive.namelist())
    working = tmp_path / "working"
    working.mkdir()
    worker = tmp_path / "worker.py"
    worker.write_text(
        (job / "run_dataset.py")
        .read_text()
        .replace("/kaggle/working", str(working))
        .replace("/kaggle/input", str(job / "dataset"))
    )
    result = subprocess.run(
        [sys.executable, str(worker)], capture_output=True, text=True, check=False, timeout=30
    )
    assert result.returncode == 0, result.stderr
    report = json.loads((working / "evaluation_dataset_execution.json").read_bytes())
    assert report["manifest"]["artifact_kind"] == "HISTORY_FAMILY_EXTENSION_AUDIT"
    assert report["verification"] == {"valid": True, "queries": 2, "records": 2}
    assert report["manifest"]["family_independence"] == "NOT_CERTIFIED"
    assert (history / "manifest.json").read_bytes() == before


def test_dataset_job_is_private_and_packages_only_declared_inputs(tmp_path):
    source = tmp_path / "source"
    source.mkdir()
    rows = []
    for name in ("law.json", "question.json"):
        data = b"[]"
        (source / name).write_bytes(data)
        rows.append({"locator": name, "sha256": hashlib.sha256(data).hexdigest()})
    (source / "receipt.json").write_text(json.dumps({"files": rows}))
    (source / "credential.txt").write_text("must-not-be-packaged")
    destination = tmp_path / "job"

    receipt = prepare_dataset_job(source, destination, kernel_id="testuser/test-dataset")

    metadata = json.loads((destination / "kernel-metadata.json").read_text())
    assert metadata["title"] == "test dataset"
    assert metadata["is_private"] is True
    assert metadata["enable_gpu"] is False
    tree = ast.parse((destination / "run_dataset.py").read_text())
    encoded = next(
        ast.literal_eval(node.value)
        for node in tree.body
        if isinstance(node, ast.Assign)
        and any(isinstance(target, ast.Name) and target.id == "PAYLOAD" for target in node.targets)
    )
    with zipfile.ZipFile(io.BytesIO(base64.b64decode(encoded))) as archive:
        names = archive.namelist()
    assert "data/external/expand/alqac_2022/law.json" in names
    assert not any("credential" in name or name.endswith(".env") for name in names)
    assert receipt["runtime_activated"] is False
    assert receipt["benchmark_executed"] is False
    with pytest.raises(FileExistsError):
        prepare_dataset_job(source, destination, kernel_id="testuser/test-dataset")


def test_dataset_job_rejects_changed_source_before_creating_output(tmp_path):
    source = tmp_path / "source"
    source.mkdir()
    (source / "law.json").write_text("[]")
    (source / "question.json").write_text("[]")
    (source / "receipt.json").write_text(
        json.dumps({"files": [{"locator": "law.json", "sha256": "0" * 64}]})
    )
    destination = tmp_path / "job"

    with pytest.raises(ValueError, match="checksum"):
        prepare_dataset_job(source, destination, kernel_id="testuser/test-dataset")
    assert not destination.exists()


def test_cohort_job_is_deterministic_private_and_runs_packaged_code(tmp_path):
    from tests.integration.test_evaluation_cohort import _fixture

    config, _ = _fixture(tmp_path / "source")
    (config.parent / "credential.env").write_text("must-not-be-packaged")
    destination, second = tmp_path / "job", tmp_path / "second"
    receipt = prepare_cohort_job(config, destination, kernel_id="testuser/test-cohort")
    prepare_cohort_job(config, second, kernel_id="testuser/test-cohort")
    assert {
        str(p.relative_to(destination)): p.read_bytes()
        for p in destination.rglob("*")
        if p.is_file()
    } == {str(p.relative_to(second)): p.read_bytes() for p in second.rglob("*") if p.is_file()}
    metadata = json.loads((destination / "kernel-metadata.json").read_text())
    assert metadata["title"] == "test cohort"
    assert metadata["is_private"] is True
    assert metadata["enable_gpu"] is False
    assert metadata["enable_internet"] is False
    assert metadata["dataset_sources"] == ["testuser/test-cohort-inputs"]
    assert (destination / "dataset/cohort_payload.bin").is_file()
    assert (destination / "run_dataset.py").stat().st_size < 20000
    assert receipt["original_config_sha256"] == hashlib.sha256(config.read_bytes()).hexdigest()
    assert not any("credential" in name for name in receipt["files_sha256"])
    assert "src/labor_law_rag/evaluation/cohort.py" in receipt["files_sha256"]
    assert (
        receipt["transport_config_sha256"]
        == receipt["files_sha256"]["configs/evaluation/cohort.json"]
    )
    working = tmp_path / "working"
    working.mkdir()
    worker = destination / "run_dataset.py"
    worker.write_text(
        worker.read_text()
        .replace("/kaggle/working", str(working))
        .replace("/kaggle/input", str(destination / "dataset"))
    )
    completed = subprocess.run(
        [sys.executable, str(worker)],
        capture_output=True,
        text=True,
        check=False,
        timeout=30,
    )
    assert completed.returncode == 0, completed.stderr
    execution = json.loads((working / "evaluation_dataset_execution.json").read_text())
    assert execution["status"] == "EVALUATION_DATASET_FROZEN_VERIFIED"
    assert execution["verification"]["valid"] is True
    assert execution["manifest"]["schema_version"] == 2
    assert execution["manifest"]["counts"]["queries"] == 3
    assert execution["original_config_sha256"] == receipt["original_config_sha256"]
    assert execution["input_files_sha256"] == receipt["files_sha256"]
    assert execution["runtime"]["python"]
    archive_path = working / "evaluation_dataset.zip"
    assert execution["archive_sha256"] == hashlib.sha256(archive_path.read_bytes()).hexdigest()
    with zipfile.ZipFile(archive_path) as archive:
        assert {
            name: hashlib.sha256(archive.read(name)).hexdigest() for name in archive.namelist()
        } == execution["output_files_sha256"]
    assert not (working / "evaluation_project").exists()
    with pytest.raises(FileExistsError):
        prepare_cohort_job(config, destination, kernel_id="testuser/test-cohort")


def test_cohort_packaging_rejects_changed_input_before_creating_output(tmp_path):
    from tests.integration.test_evaluation_cohort import _fixture

    config, _ = _fixture(tmp_path / "source")
    (config.parent / "law.json").write_text("[]")
    destination = tmp_path / "job"
    with pytest.raises(ValueError, match="Checksum"):
        prepare_cohort_job(config, destination, kernel_id="testuser/test-cohort")
    assert not destination.exists()


def test_source_reference_job_runs_packaged_code_and_keeps_inputs_private(tmp_path):
    from tests.integration.test_evaluation_cohort import _fixture as cohort_fixture
    from tests.integration.test_source_evidence import _fixture as source_fixture

    source_root = tmp_path / "source"
    source_root.mkdir()
    catalog, source_config, identity, _ = source_fixture(source_root)
    config, value = cohort_fixture(tmp_path / "cohort")
    value["scope"]["rules"] = json.loads(source_config.read_bytes())["scope"]["rules"]
    config.write_text(json.dumps(value))
    identity_path = tmp_path / "identity_source.json"
    identity_path.write_text(json.dumps(identity))
    destination = tmp_path / "job"
    receipt = prepare_source_evidence_job(
        catalog, config, identity_path, destination, kernel_id="testuser/source-reference"
    )
    metadata = json.loads((destination / "kernel-metadata.json").read_bytes())
    assert metadata["is_private"] is True
    assert metadata["dataset_sources"] == ["testuser/source-reference-inputs"]
    assert not any(
        "credential" in name or name.endswith(".env") for name in receipt["files_sha256"]
    )
    working = tmp_path / "working"
    working.mkdir()
    worker = destination / "run_dataset.py"
    worker.write_text(
        worker.read_text()
        .replace("/kaggle/working", str(working))
        .replace("/kaggle/input", str(destination / "dataset"))
    )
    completed = subprocess.run(
        [sys.executable, str(worker)], capture_output=True, text=True, check=False, timeout=30
    )
    assert completed.returncode == 0, completed.stderr
    execution = json.loads((working / "evaluation_dataset_execution.json").read_bytes())
    assert execution["status"] == "SOURCE_REFERENCE_DATASET_VERIFIED"
    assert execution["verification"]["valid"] is True
    assert execution["manifest"]["counts"]["queries"] == 1
    assert execution["manifest"]["review_required"] is False
    assert (
        execution["source_reference_job"]["original_catalog_sha256"]
        == hashlib.sha256(catalog.read_bytes()).hexdigest()
    )
    assert execution["runtime"]["beautifulsoup4"]


def test_source_reference_transport_rejects_changed_raw_before_output(tmp_path):
    from tests.integration.test_evaluation_cohort import _fixture as cohort_fixture
    from tests.integration.test_source_evidence import _fixture as source_fixture

    catalog, _, identity, _ = source_fixture(tmp_path)
    config, _ = cohort_fixture(tmp_path / "cohort")
    identity_path = tmp_path / "identity_source.json"
    identity_path.write_text(json.dumps(identity))
    (tmp_path / "qa.html").write_text("changed raw")
    with pytest.raises(ValueError, match="Checksum"):
        prepare_source_evidence_job(
            catalog, config, identity_path, tmp_path / "job", kernel_id="testuser/source-reference"
        )
    assert not (tmp_path / "job").exists()


def test_source_transport_packages_vle_and_declared_inventory_only(tmp_path):
    from tests.integration.test_evaluation_cohort import _fixture as cohort_fixture
    from tests.integration.test_source_evidence import _descriptor
    from tests.integration.test_source_evidence import _fixture as source_fixture

    catalog, _, identity, _ = source_fixture(tmp_path)
    config, value = cohort_fixture(tmp_path / "cohort")
    descriptor = _descriptor(
        tmp_path, "questions.json", b'{"q":{"question":"H?","answer":"A","contexts":{}}}'
    )
    payload = json.loads(catalog.read_bytes())
    payload["question_sources"] = [
        {
            "source_id": "vle",
            "format": "vilegalexperts",
            "revision": descriptor["revision"],
            "questions": descriptor,
        }
    ]
    catalog.write_text(json.dumps(payload))
    value["training_inventory"] = _descriptor(
        tmp_path,
        "inventory.json",
        b'{"schema_version":1,"namespace":"expand","complete":false,"records":[]}',
    )
    config.write_text(json.dumps(value))
    identity_path = tmp_path / "identity_source.json"
    identity_path.write_text(json.dumps(identity))
    receipt = prepare_source_evidence_job(
        catalog, config, identity_path, tmp_path / "job", kernel_id="testuser/combined-source"
    )
    assert descriptor["sha256"] in receipt["files_sha256"].values()
    assert value["training_inventory"]["sha256"] in receipt["files_sha256"].values()
    assert not any(name.endswith(".env") for name in receipt["files_sha256"])


def test_gold_author_job_packages_only_verified_inputs_for_private_gpu(tmp_path, monkeypatch):
    project = tmp_path / "project"
    package = project / "src/labor_law_rag"
    evaluation = package / "evaluation"
    evaluation.mkdir(parents=True)
    (package / "__init__.py").write_text("")
    (evaluation / "__init__.py").write_text("")
    (evaluation / "dataset.py").write_text("")
    (evaluation / "source_gold_author.py").write_text("# fixture author\n")
    (package / "baseline").mkdir()
    (package / "baseline/secret.py").write_text("must not be packaged\n")
    (project / "pyproject.toml").write_text("[project]\n")
    protocol = project / "docs/reports/expand/evaluation_protocol.md"
    protocol.parent.mkdir(parents=True)
    protocol.write_text("fixture\n")
    monkeypatch.setattr(kaggle_evaluation, "ROOT", project)

    def write_pack(directory, values, names):
        directory.mkdir()
        hashes = {}
        for name in names:
            data = values[name]
            (directory / name).write_bytes(data)
            if name != "manifest.json":
                hashes[name] = hashlib.sha256(data).hexdigest()
        manifest = json.dumps({"namespace": "expand", "files_sha256": hashes}).encode()
        (directory / "manifest.json").write_bytes(manifest)

    dataset_dir = tmp_path / "dataset"
    dataset_names = (
        "manifest.json",
        "queries.jsonl",
        "labels.jsonl",
        "groups.jsonl",
        "train_exclusions.jsonl",
        "exposure_inventory.json",
    )
    write_pack(
        dataset_dir,
        {name: b"{}\n" for name in dataset_names},
        dataset_names,
    )
    seed_dir = tmp_path / "seed"
    seed_names = (
        "manifest.json",
        "assertions.json",
        "clauses.json",
        "labels.jsonl",
        "train_exclusions.jsonl",
    )

    raw_dir = project / "data/raw/vbpl"
    raw_dir.mkdir(parents=True)
    raw = b'{"success":true}'
    (raw_dir / "legal.json").write_bytes(raw)
    seed_raw = b'{"success":true,"data":{"docNum":"seed"}}'
    (raw_dir / "seed-only.json").write_bytes(seed_raw)
    seed_source = {
        "path": "data/raw/vbpl/seed-only.json",
        "sha256": hashlib.sha256(seed_raw).hexdigest(),
        "revision": hashlib.sha256(seed_raw).hexdigest(),
        "source_url": "https://example.test/seed",
        "checked_at": "2026-10-17T00:00:00+00:00",
        "locator": "$.data.documentContent.content",
    }
    seed_values = {name: b"{}\n" for name in seed_names}
    seed_values["assertions.json"] = json.dumps(
        {
            "schema_version": 2,
            "namespace": "expand",
            "sources": {"civil": seed_source},
            "clauses": {},
            "cases": [],
        }
    ).encode()
    write_pack(seed_dir, seed_values, seed_names)
    manifest = {
        "artifacts": [
            {
                "artifact_id": "ok",
                "source_id": "legal-1",
                "document_key": "1/2026/QH15",
                "source": "vbpl",
                "media_type": "application/json",
                "quality_status": "PASSED",
                "validation": {"status": "PASSED"},
                "storage_path": "data/raw/vbpl/legal.json",
                "sha256": hashlib.sha256(raw).hexdigest(),
                "source_url": "https://example.test/legal",
                "retrieved_at": "2026-10-17T00:00:00Z",
                "locator": "https://example.test/legal",
            },
            {
                "artifact_id": "wrong-source",
                "source": "other",
                "media_type": "application/json",
                "quality_status": "PASSED",
                "validation": {"status": "PASSED"},
            },
            {
                "artifact_id": "wrong-quality",
                "source": "vbpl",
                "media_type": "application/json",
                "quality_status": "FAILED",
                "validation": {"status": "PASSED"},
            },
        ]
    }
    official_manifest = tmp_path / "official.json"
    official_manifest.write_text(json.dumps(manifest))
    output = tmp_path / "job"

    receipt = prepare_gold_author_job(
        dataset_dir,
        official_manifest,
        seed_dir,
        output,
        kernel_id="testuser/gold-author",
    )

    metadata = json.loads((output / "kernel-metadata.json").read_bytes())
    assert metadata["is_private"] is True
    assert metadata["enable_gpu"] is True
    assert metadata["enable_internet"] is True
    assert metadata["dataset_sources"] == ["testuser/gold-author-inputs"]
    assert receipt["scope"] == "PRIVATE_GOLD_AUTHORING_TRANSPORT"
    assert "src/labor_law_rag/evaluation/source_gold_author.py" in receipt["files_sha256"]
    assert not any("baseline" in name for name in receipt["files_sha256"])
    worker = (output / "run_dataset.py").read_text()
    assert "bm25s==0.3.11" in worker and "llguidance==1.3.0" in worker
    assert "XLA_PYTHON_CLIENT_PREALLOCATE" in worker
    tree = ast.parse((output / "run_dataset.py").read_text())
    constants = {
        node.targets[0].id: ast.literal_eval(node.value)
        for node in tree.body
        if isinstance(node, ast.Assign)
        and isinstance(node.targets[0], ast.Name)
        and node.targets[0].id in {"GOLD_AUTHOR_CONFIG", "PAYLOAD"}
    }
    assert constants["GOLD_AUTHOR_CONFIG"] == "configs/evaluation/gold_author_job.json"
    with zipfile.ZipFile(output / "dataset/cohort_payload.bin") as archive:
        names = set(archive.namelist())
        catalog = json.loads(archive.read("configs/evaluation/gold_author_source_catalog.json"))
        assert len(catalog["sources"]) == 2
        official = next(
            source for source in catalog["sources"].values() if source["source_id"] == "legal-1"
        )
        seed = next(
            source for source in catalog["sources"].values() if source["source_id"] == "civil"
        )
        assert official["locator"] == "$.data.documentContent.content"
        assert official["original_locator"] == "https://example.test/legal"
        assert archive.read(official["path"]) == raw
        assert archive.read(seed["path"]) == seed_raw
        assert "data/processed/expand/evaluation/gold_author_seed/assertions.json" in names
        assert "data/processed/expand/evaluation/gold_author_source_dataset/queries.jsonl" in names
        assert (
            "data/processed/expand/evaluation/gold_author_source_dataset/records.jsonl" not in names
        )
        assert "src/labor_law_rag/baseline/secret.py" not in names
        packaged_seed = json.loads(
            archive.read("data/processed/expand/evaluation/gold_author_seed/assertions.json")
        )
        assert list(packaged_seed["sources"]) == ["civil"]

    (raw_dir / "legal.json").write_bytes(b"tampered")
    changed_output = tmp_path / "changed-job"
    with pytest.raises(ValueError, match="checksum"):
        prepare_gold_author_job(
            dataset_dir,
            official_manifest,
            seed_dir,
            changed_output,
            kernel_id="testuser/gold-author",
        )
    assert not changed_output.exists()


def _canonical_bytes(value):
    return (
        json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
        + b"\n"
    )


def test_temporal_alignment_transport_keeps_panels_private_and_dispatches_without_inference(
    tmp_path, monkeypatch
):
    import shutil

    from labor_law_rag.evaluation import source_gold

    project, dataset, pack_path, _raw = _source_assertions_fixture(tmp_path)
    dataset_in_project = project / "data/processed/expand/source"
    shutil.copytree(dataset, dataset_in_project)
    gold = project / "data/processed/expand/gold"
    gold.mkdir()
    (gold / "assertions.json").write_bytes(pack_path.read_bytes())
    (gold / "manifest.json").write_bytes(
        _canonical_bytes(
            {
                "files_sha256": {
                    "assertions.json": hashlib.sha256(pack_path.read_bytes()).hexdigest(),
                }
            }
        )
    )
    corpus = project / "data/processed/expand/corpus"
    corpus.mkdir()
    files = {}
    for name in (
        "catalog/expanded.json",
        "b0_articles/logical_retrieval_units.jsonl",
        "b0_articles/run.json",
        "logical_units/logical_retrieval_units.jsonl",
        "logical_units/run.json",
    ):
        target = corpus / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(b"{}\n")
        files[name] = {"sha256": hashlib.sha256(target.read_bytes()).hexdigest()}
    (corpus / "manifest.json").write_bytes(
        _canonical_bytes({"namespace": "expand", "files": files})
    )
    indexes = {}
    for system in ("B0", "C1"):
        folder = project / "artifacts/indexes/expand" / system
        folder.mkdir(parents=True)
        for name in ("index_manifest.json", "metadata.jsonl", "exact_reference_lookup.json"):
            (folder / name).write_bytes(b"{}\n")
        indexes[system] = folder
    fake = project / "src/labor_law_rag/evaluation/source_temporal_alignment.py"
    fake.write_text(
        "def build_temporal_alignment(gold,dataset,corpus,indexes,root):\n"
        "    assert gold.is_dir() and dataset.is_dir() and corpus.is_file()\n"
        "    assert set(indexes)=={'B0','C1'}\n"
        "    return {'artifact_kind':'SOURCE_TEMPORAL_VERSION_ALIGNMENT','counts':{'clauses':1}}\n"
    )
    fake.with_name("source_binding.py").write_text(
        "def audit_source_binding(dataset,corpus,indexes,output):\n"
        "    assert all(path.is_dir() for path in indexes.values())\n"
        "    output.write_text('{}')\n"
    )
    monkeypatch.setattr(kaggle_evaluation, "ROOT", project)
    monkeypatch.setattr(source_gold, "verify_source_gold", lambda *_args: {"valid": True})
    output = tmp_path / "temporal-job"
    receipt = kaggle_evaluation.prepare_temporal_alignment_job(
        {"primary": (dataset_in_project, gold), "challenge": (dataset_in_project, gold)},
        corpus / "manifest.json",
        indexes,
        output,
        kernel_id="testuser/temporal-alignment",
    )
    metadata = json.loads((output / "kernel-metadata.json").read_bytes())
    assert metadata["is_private"] is True and metadata["enable_gpu"] is False
    assert metadata["enable_internet"] is True
    assert receipt["input_dataset"] == "testuser/temporal-alignment-inputs"
    assert not any(name.endswith("records.jsonl") for name in receipt["files_sha256"])
    working = tmp_path / "temporal-working"
    working.mkdir()
    worker = tmp_path / "temporal-worker.py"
    worker.write_text(
        (output / "run_dataset.py")
        .read_text()
        .replace("/kaggle/working", str(working))
        .replace("/kaggle/input", str(output / "dataset"))
    )
    result = subprocess.run(
        [sys.executable, str(worker)], capture_output=True, text=True, timeout=30, check=False
    )
    assert result.returncode == 0, result.stderr
    execution = json.loads((working / "evaluation_dataset_execution.json").read_bytes())
    assert execution["status"] == "SOURCE_TEMPORAL_ALIGNMENTS_VERIFIED"
    assert execution["verification"] == {"valid": True, "panels": 2}
    assert execution["inference_executed"] is False and execution["benchmark_executed"] is False
    with zipfile.ZipFile(working / "evaluation_dataset.zip") as archive:
        assert set(archive.namelist()) == {
            "manifest.json",
            "primary.json",
            "challenge.json",
            "primary_binding.json",
            "challenge_binding.json",
        }
    with pytest.raises(ValueError, match="checksum"):
        (corpus / "catalog/expanded.json").write_bytes(b"changed")
        kaggle_evaluation.prepare_temporal_alignment_job(
            {"primary": (dataset_in_project, gold)},
            corpus / "manifest.json",
            indexes,
            tmp_path / "changed-job",
            kernel_id="testuser/changed",
        )
    assert not (tmp_path / "changed-job").exists()


def _source_assertions_fixture(tmp_path):
    canonical = _canonical_bytes

    def digest(raw):
        return hashlib.sha256(raw).hexdigest()

    project = tmp_path / "project"
    package = project / "src/labor_law_rag"
    evaluation = package / "evaluation"
    evaluation.mkdir(parents=True)
    (package / "__init__.py").write_text("")
    (evaluation / "__init__.py").write_text("")
    (evaluation / "dataset.py").write_text("# dataset fixture\n")
    (project / "pyproject.toml").write_text("[project]\n")
    protocol = project / "docs/reports/expand/evaluation_protocol.md"
    protocol.parent.mkdir(parents=True)
    protocol.write_text("protocol fixture\n")
    for relative in (
        "evaluation/cohort_sources.py",
        "evaluation/source_binding.py",
        "evaluation/source_evidence.py",
        "evaluation/source_runtime.py",
        "indexing/metadata.py",
        "parsing/source_text.py",
    ):
        path = package / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f"# {relative}\n")
    (evaluation / "source_gold.py").write_text(
        "from pathlib import Path\n"
        "def build_source_gold(dataset, pack, project, output):\n"
        "    output.mkdir()\n"
        "    (output / 'manifest.json').write_text('{\\\"artifact_kind\\\":\\\"SOURCE_GROUNDED_GOLD_SUPPLEMENT\\\"}')\n"
        "    (output / 'assertions.json').write_bytes(Path(pack).read_bytes())\n"
        "def verify_source_gold(output, dataset, project):\n"
        "    assert (output / 'manifest.json').is_file()\n"
        "    return {'valid': True}\n"
    )
    (evaluation / "source_families.py").write_text(
        "from pathlib import Path\n"
        "def build_family_audit(dataset, gold, output):\n"
        "    assert (gold / 'manifest.json').is_file()\n"
        "    output.mkdir()\n"
        "    (output / 'manifest.json').write_text('{\\\"artifact_kind\\\":\\\"SOURCE_GOLD_FAMILY_AUDIT\\\"}')\n"
        "    (output / 'groups.jsonl').write_text('{}\\\\n')\n"
        "def verify_family_audit(output, dataset, gold):\n"
        "    assert (output / 'groups.jsonl').is_file()\n"
        "    return {'valid': True}\n"
    )

    dataset = tmp_path / "cohort"
    dataset.mkdir()
    names = (
        "queries.jsonl",
        "labels.jsonl",
        "groups.jsonl",
        "train_exclusions.jsonl",
        "exposure_inventory.json",
    )
    for name in names:
        (dataset / name).write_bytes(b"{}\n")
    manifest = {
        "namespace": "expand",
        "artifact_kind": "AUTO_SOURCE_EVIDENCE_COHORT",
        "files_sha256": {name: digest((dataset / name).read_bytes()) for name in names},
    }
    manifest_raw = canonical(manifest)
    (dataset / "manifest.json").write_bytes(manifest_raw)

    raw = canonical(
        {
            "success": True,
            "data": {
                "docNum": "fixture/2026/QH15",
                "documentContent": {"content": "<p>Điều 1. Nội dung nguồn.</p>"},
            },
        }
    )
    source = project / "data/raw/vbpl/fixture.json"
    source.parent.mkdir(parents=True)
    source.write_bytes(raw)
    pack = {
        "schema_version": 2,
        "namespace": "expand",
        "source_manifest_sha256": digest(manifest_raw),
        "sources": {
            "fixture": {
                "path": str(source),
                "sha256": digest(raw),
                "revision": digest(raw),
                "locator": "$.data.documentContent.content",
                "source_url": "https://vbpl.vn/fixture",
                "checked_at": "2026-10-17T00:00:00+00:00",
            }
        },
        "clauses": {},
        "cases": [],
    }
    pack_path = tmp_path / "assertions.json"
    pack_path.write_bytes(canonical(pack))
    return project, dataset, pack_path, raw


def test_source_assertions_job_runs_cpu_worker_and_archives_both_outputs(tmp_path, monkeypatch):
    project, dataset, pack_path, raw = _source_assertions_fixture(tmp_path)
    monkeypatch.setattr(kaggle_evaluation, "ROOT", project)
    output = tmp_path / "job"

    receipt = kaggle_evaluation.prepare_source_assertions_job(
        dataset, pack_path, output, kernel_id="testuser/source-assertions"
    )

    metadata = json.loads((output / "kernel-metadata.json").read_bytes())
    assert metadata["is_private"] is True
    assert metadata["enable_gpu"] is False
    assert metadata["enable_internet"] is True
    assert receipt["input_dataset"] == "testuser/source-assertions-inputs"
    tree = ast.parse((output / "run_dataset.py").read_text())
    config = next(
        node.value.value
        for node in tree.body
        if isinstance(node, ast.Assign)
        and isinstance(node.targets[0], ast.Name)
        and node.targets[0].id == "SOURCE_GOLD_ASSERTIONS_CONFIG"
        and isinstance(node.value, ast.Constant)
    )
    assert config == "configs/evaluation/source_gold_assertions_job.json"
    with zipfile.ZipFile(output / "dataset/cohort_payload.bin") as archive:
        names = set(archive.namelist())
        target = "data/processed/expand/evaluation/source_assertions"
        assert {
            name.removeprefix(target + "/") for name in names if name.startswith(target + "/")
        } == {
            "manifest.json",
            "queries.jsonl",
            "labels.jsonl",
            "groups.jsonl",
            "train_exclusions.jsonl",
            "exposure_inventory.json",
            "assertions.json",
        }
        packaged_pack = json.loads(archive.read(target + "/assertions.json"))
        assert (
            packaged_pack["source_manifest_sha256"]
            == hashlib.sha256(archive.read(target + "/manifest.json")).hexdigest()
        )
        assert archive.read("data/raw/vbpl/fixture.json") == raw
        assert {
            "src/labor_law_rag/evaluation/source_gold.py",
            "src/labor_law_rag/evaluation/source_families.py",
            "src/labor_law_rag/evaluation/cohort_sources.py",
            "src/labor_law_rag/evaluation/source_binding.py",
            "src/labor_law_rag/evaluation/source_evidence.py",
            "src/labor_law_rag/evaluation/source_runtime.py",
            "src/labor_law_rag/indexing/metadata.py",
            "src/labor_law_rag/parsing/source_text.py",
            "docs/reports/expand/evaluation_protocol.md",
        } <= names

    working = tmp_path / "working"
    working.mkdir()
    worker = tmp_path / "worker.py"
    worker.write_text(
        (output / "run_dataset.py")
        .read_text()
        .replace("/kaggle/working", str(working))
        .replace("/kaggle/input", str(output / "dataset"))
    )
    result = subprocess.run(
        [sys.executable, str(worker)], capture_output=True, text=True, check=False, timeout=30
    )
    assert result.returncode == 0, result.stderr
    report = json.loads((working / "evaluation_dataset_execution.json").read_bytes())
    assert report["status"] == "SOURCE_GOLD_ASSERTIONS_FROZEN_AND_FAMILIES_AUDITED"
    assert report["source_gold_verification"] == {"valid": True}
    assert report["family_verification"] == {"valid": True}
    assert report["inference_executed"] is False
    assert report["semantic_certification"] is False
    assert not (working / "gold_author_install.log").exists()
    assert report["runtime"]["bm25s"]
    for name, hash_key in (
        ("evaluation_dataset.zip", "archive_sha256"),
        ("gold_family_audit.zip", "gold_family_audit_archive_sha256"),
    ):
        archive = working / name
        assert hashlib.sha256(archive.read_bytes()).hexdigest() == report[hash_key]
    with zipfile.ZipFile(working / "evaluation_dataset.zip") as archive:
        assertions = json.loads(archive.read("assertions.json"))
        assert assertions["sources"]["fixture"]["path"] == "data/raw/vbpl/fixture.json"
        assert (
            assertions["source_manifest_sha256"]
            == hashlib.sha256((dataset / "manifest.json").read_bytes()).hexdigest()
        )
    with zipfile.ZipFile(working / "gold_family_audit.zip") as archive:
        assert "groups.jsonl" in archive.namelist()


@pytest.mark.parametrize(
    "mutation",
    [
        "cohort_checksum",
        "cohort_kind",
        "pack_schema",
        "pack_kind",
        "parent_hash",
        "source_checksum",
        "pack_duplicate_key",
        "manifest_duplicate_key",
    ],
)
def test_source_assertions_job_rejects_unbound_or_invalid_inputs(tmp_path, monkeypatch, mutation):
    project, dataset, pack_path, _raw = _source_assertions_fixture(tmp_path)
    monkeypatch.setattr(kaggle_evaluation, "ROOT", project)
    manifest_path = dataset / "manifest.json"
    manifest = json.loads(manifest_path.read_bytes())
    pack = json.loads(pack_path.read_bytes())
    if mutation == "cohort_checksum":
        (dataset / "queries.jsonl").write_bytes(b"tampered\n")
    elif mutation == "cohort_kind":
        manifest["artifact_kind"] = "OTHER_COHORT"
        manifest_path.write_bytes(_canonical_bytes(manifest))
    elif mutation == "pack_schema":
        pack["schema_version"] = 1
        pack_path.write_bytes(_canonical_bytes(pack))
    elif mutation == "pack_kind":
        pack["artifact_kind"] = "OTHER_ASSERTIONS"
        pack_path.write_bytes(_canonical_bytes(pack))
    elif mutation == "parent_hash":
        pack["source_manifest_sha256"] = "0" * 64
        pack_path.write_bytes(_canonical_bytes(pack))
    elif mutation == "source_checksum":
        (project / "data/raw/vbpl/fixture.json").write_bytes(b"tampered")
    elif mutation == "pack_duplicate_key":
        pack_path.write_bytes(pack_path.read_bytes().rstrip()[:-1] + b',"namespace":"expand"}\n')
    elif mutation == "manifest_duplicate_key":
        manifest_path.write_bytes(
            manifest_path.read_bytes().rstrip()[:-1] + b',"namespace":"expand"}\n'
        )
    output = tmp_path / "invalid-job"

    with pytest.raises((ValueError, TypeError)):
        kaggle_evaluation.prepare_source_assertions_job(
            dataset, pack_path, output, kernel_id="testuser/source-assertions"
        )
    assert not output.exists()


@pytest.mark.parametrize("wrong_source", [False, True])
def test_source_assertions_job_transports_parent_protection_into_worker(
    tmp_path, monkeypatch, wrong_source
):
    project, dataset, pack_path, _raw = _source_assertions_fixture(tmp_path)
    monkeypatch.setattr(kaggle_evaluation, "ROOT", project)
    parent = tmp_path / "parent"
    parent.mkdir()
    payloads = {
        "groups.jsonl": b'{"family_id":"old-protection"}\n',
        "train_exclusions.jsonl": b'{"context_ids":["old-span"]}\n',
    }
    for name, raw in payloads.items():
        (parent / name).write_bytes(raw)
    manifest = {
        "namespace": "expand",
        "artifact_kind": "SOURCE_GOLD_FAMILY_AUDIT",
        "source_manifest_sha256": (
            "0" * 64
            if wrong_source
            else hashlib.sha256((dataset / "manifest.json").read_bytes()).hexdigest()
        ),
        "files_sha256": {n: hashlib.sha256(v).hexdigest() for n, v in payloads.items()},
    }
    (parent / "manifest.json").write_bytes(_canonical_bytes(manifest))
    family_code = project / "src/labor_law_rag/evaluation/source_families.py"
    family_code.write_text(
        "def build_family_audit(dataset,gold,output,*,parent_family_dir):\n"
        "    assert (gold/'manifest.json').is_file()\n"
        "    output.mkdir()\n"
        "    (output/'manifest.json').write_text('{\"artifact_kind\":\"SOURCE_GOLD_FAMILY_AUDIT\"}')\n"
        "    for name in ('manifest.json','groups.jsonl','train_exclusions.jsonl'):\n"
        "        (output/('parent_'+name)).write_bytes((parent_family_dir/name).read_bytes())\n"
        "def verify_family_audit(output,dataset,gold):\n"
        "    assert (output/'parent_train_exclusions.jsonl').is_file()\n"
        "    return {'valid':True}\n"
    )
    output = tmp_path / "parent-job"
    if wrong_source:
        with pytest.raises(ValueError, match="Family cha khác cohort"):
            kaggle_evaluation.prepare_source_assertions_job(
                dataset,
                pack_path,
                output,
                kernel_id="testuser/parent-gold",
                parent_family_dir=parent,
            )
        assert not output.exists()
        return
    kaggle_evaluation.prepare_source_assertions_job(
        dataset, pack_path, output, kernel_id="testuser/parent-gold", parent_family_dir=parent
    )
    working = tmp_path / "parent-working"
    working.mkdir()
    worker = tmp_path / "parent-worker.py"
    worker.write_text(
        (output / "run_dataset.py")
        .read_text()
        .replace("/kaggle/working", str(working))
        .replace("/kaggle/input", str(output / "dataset"))
    )
    result = subprocess.run(
        [sys.executable, str(worker)], capture_output=True, text=True, timeout=30, check=False
    )
    assert result.returncode == 0, result.stderr
    execution = json.loads((working / "evaluation_dataset_execution.json").read_bytes())
    assert execution["status"] == "SOURCE_GOLD_ASSERTIONS_FROZEN_AND_FAMILIES_AUDITED"
    assert (
        execution["source_gold_assertions_job"]["parent_family_manifest_sha256"]
        == hashlib.sha256((parent / "manifest.json").read_bytes()).hexdigest()
    )
    with zipfile.ZipFile(working / "gold_family_audit.zip") as archive:
        for name in ("manifest.json", "groups.jsonl", "train_exclusions.jsonl"):
            assert archive.read("parent_" + name) == (parent / name).read_bytes()


def test_source_assertions_transport_imports_native_producers_in_isolated_process(
    tmp_path, monkeypatch
):
    project, dataset, pack_path, _raw = _source_assertions_fixture(tmp_path)
    source = kaggle_evaluation.ROOT
    for path in (source / "src/labor_law_rag").rglob("*.py"):
        relative = path.relative_to(source)
        if "baseline" in relative.parts:
            continue
        target = project / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(path.read_bytes())
    monkeypatch.setattr(kaggle_evaluation, "ROOT", project)
    output = tmp_path / "job"
    kaggle_evaluation.prepare_source_assertions_job(
        dataset, pack_path, output, kernel_id="testuser/native-source-imports"
    )
    isolated = tmp_path / "isolated"
    with zipfile.ZipFile(output / "dataset/cohort_payload.bin") as archive:
        archive.extractall(isolated)
    code = (
        "import sys;sys.path.insert(0,sys.argv[1]);"
        "from labor_law_rag.evaluation.source_gold import _dependencies;"
        "from labor_law_rag.evaluation.source_families import build_family_audit;"
        "assert set(_dependencies())=={'evaluation/cohort_sources.py',"
        "'evaluation/source_binding.py','evaluation/source_evidence.py',"
        "'evaluation/source_runtime.py','evaluation/source_pdf.py','evaluation/source_docx.py',"
        "'indexing/metadata.py','parsing/source_text.py','parsing/structure.py'}"
    )
    result = subprocess.run(
        [sys.executable, "-I", "-c", code, str(isolated / "src")],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert result.returncode == 0, result.stderr
