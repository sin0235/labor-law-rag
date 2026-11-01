import hashlib
import importlib.util
import io
import json
import tarfile
from pathlib import Path

RUNNER_PATH = (
    Path(__file__).parents[1]
    / "artifacts/runs/expand/comprehensive_dataset_2026-10-17/"
    "fair_eval_rebuild_v30/stage3/kernel/run_stage3.py"
)
SPEC = importlib.util.spec_from_file_location("stage3_runner", RUNNER_PATH)
stage3_runner = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(stage3_runner)


def _add_file(archive, name, content):
    member = tarfile.TarInfo(name)
    member.size = len(content)
    archive.addfile(member, io.BytesIO(content))


def _stage2_archive(path, *, unexpected_directory=False):
    contents = {
        "output/action_targets/action_target_candidates.jsonl": b"{}\n",
        "output/action_targets/run.json": b'{"status":"ok"}\n',
        "output/cpu_stage2_receipt.json": b'{"status":"SUCCEEDED"}\n',
        "output/heartbeat.json": b'{"phase":"COMPLETE"}\n',
    }
    with tarfile.open(path, "w:gz") as archive:
        for name in ("output", "output/action_targets"):
            directory = tarfile.TarInfo(name)
            directory.type = tarfile.DIRTYPE
            archive.addfile(directory)
        if unexpected_directory:
            directory = tarfile.TarInfo("output/unexpected")
            directory.type = tarfile.DIRTYPE
            archive.addfile(directory)
        for name, content in contents.items():
            _add_file(archive, name, content)
    return contents


def test_stage2_output_accepts_declared_parent_directories(tmp_path):
    archive_path = tmp_path / "stage2.tar.gz"
    contents = _stage2_archive(archive_path)
    expected = {
        name.removeprefix("output/"): hashlib.sha256(content).hexdigest()
        for name, content in contents.items()
        if name not in {"output/cpu_stage2_receipt.json", "output/heartbeat.json"}
    }
    output_root = tmp_path / "output"

    stage3_runner.extract_stage2_output(
        archive_path,
        {"output_sha256": expected},
        output_root,
        hashlib.sha256(archive_path.read_bytes()).hexdigest(),
    )

    for name, content in contents.items():
        assert (output_root / name.removeprefix("output/")).read_bytes() == content


def test_stage2_output_rejects_unexpected_directories(tmp_path):
    archive_path = tmp_path / "stage2.tar.gz"
    contents = _stage2_archive(archive_path, unexpected_directory=True)
    expected = {
        name.removeprefix("output/"): hashlib.sha256(content).hexdigest()
        for name, content in contents.items()
        if name not in {"output/cpu_stage2_receipt.json", "output/heartbeat.json"}
    }

    try:
        stage3_runner.extract_stage2_output(
            archive_path,
            {"output_sha256": expected},
            tmp_path / "output",
            hashlib.sha256(archive_path.read_bytes()).hexdigest(),
        )
    except stage3_runner.Stage3Error as error:
        assert "entry lạ trong archive stage2" in str(error)
    else:
        raise AssertionError("directory ngoài cấu trúc file được khai báo phải bị từ chối")


def test_stage3_uses_structure_rebuilt_from_stage2(tmp_path):
    previous = tmp_path / "previous"
    stage2 = tmp_path / "stage2"
    output = tmp_path / "corpus"
    (previous / "catalog").mkdir(parents=True)
    (previous / "identity").mkdir()
    (previous / "structure").mkdir()
    (stage2 / "source_structure").mkdir(parents=True)
    (previous / "catalog/expanded.json").write_text('{"snapshot_cutoff":"2026-09-04"}')
    (previous / "identity/documents.jsonl").write_text('{"id":"identity"}\n')
    (previous / "structure/structure_candidates.jsonl").write_text('{"id":"stale"}\n')
    candidates = stage2 / "source_structure/structure_candidates.jsonl"
    parse_status = stage2 / "source_structure/document_parse_status.jsonl"
    candidates.write_text('{"id":"stage2"}\n')
    parse_status.write_text('{"status":"parsed"}\n')
    run = {
        "status": "SUCCEEDED",
        "catalog_sha256": hashlib.sha256((previous / "catalog/expanded.json").read_bytes()).hexdigest(),
        "output_sha256": {
            candidates.name: hashlib.sha256(candidates.read_bytes()).hexdigest(),
            parse_status.name: hashlib.sha256(parse_status.read_bytes()).hexdigest(),
        },
    }
    (stage2 / "source_structure/run.json").write_text(json.dumps(run))

    stage3_runner._copy_stage3_source_views(previous, stage2, output)

    assert (output / "structure/structure_candidates.jsonl").read_text() == '{"id":"stage2"}\n'
    assert (output / "structure/document_parse_status.jsonl").read_text() == '{"status":"parsed"}\n'
    assert (output / "identity/documents.jsonl").read_text() == '{"id":"identity"}\n'


def test_stage3_transition_sources_match_stage2_adjudication_lineage(tmp_path):
    base = tmp_path / "interim"
    stage2 = tmp_path / "stage2"

    sources = stage3_runner._stage3_transition_sources(base, stage2)

    assert sources["legal"] == stage2 / "legal_candidates"
    assert sources["action_targets"] == stage2 / "action_targets"
    assert sources["relations"] == base / "step3_domain_context_verified_2026-10-12/relations"


def test_stage3_provision_scope_matches_stage2_adjudication_binding(tmp_path):
    stage2 = tmp_path / "stage2"
    scope = stage2 / "provision_scope"
    scope.mkdir(parents=True)
    (scope / "provision_domain_decisions.jsonl").write_text('{"decision":"VERIFIED"}\n')
    run = scope / "run.json"
    run.write_text('{"status":"SUCCEEDED"}\n')
    adjudication = stage2 / "adjudication"
    adjudication.mkdir()
    (adjudication / "run.json").write_text(json.dumps({"inputs": {
        "provision_scope_run_sha256": hashlib.sha256(run.read_bytes()).hexdigest()
    }}))

    assert stage3_runner._stage3_provision_scope(stage2) == scope
    (scope / "run.json").write_text('{"status":"UNKNOWN"}\n')
    try:
        stage3_runner._stage3_provision_scope(stage2)
    except stage3_runner.Stage3Error as error:
        assert "adjudication" in str(error)
    else:
        raise AssertionError("Scope không khớp adjudication phải bị từ chối")
