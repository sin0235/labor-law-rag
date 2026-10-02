"""Keep evaluation test artifacts inside the runner's allowed project root."""

from pathlib import Path
from uuid import uuid4

import pytest


@pytest.fixture
def tmp_path():
    root = Path(__file__).resolve().parents[4]
    path = root / "artifacts" / "runs" / "evaluation_tests" / uuid4().hex
    path.mkdir(parents=True)
    # Retain independent run manifests and failed-case inputs for local review.
    return path
