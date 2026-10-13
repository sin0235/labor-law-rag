"""The restored retrieval and QA modules must form an importable runtime."""

import importlib
import tomllib
from pathlib import Path

import pytest


@pytest.mark.parametrize(
    "command",
    [
        "labor-law-build-dense-index",
        "labor-law-build-b0-dense-index",
        "labor-law-verify-dense-index",
        "labor-law-verify-b0-dense-index",
        "labor-law-build-provision-indexes",
        "labor-law-retrieve-b0",
        "labor-law-retrieve-c1",
        "labor-law-answer",
    ],
)
def test_retrieval_qa_entrypoint_can_load_without_model_backends(command):
    project_path = Path(__file__).resolve().parents[2] / "pyproject.toml"
    project = tomllib.loads(project_path.read_text(encoding="utf-8"))
    module_name, function_name = project["project"]["scripts"][command].split(":")
    module = importlib.import_module(module_name)
    assert callable(getattr(module, function_name))
