from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from tests.support import CAPTURES


@pytest.fixture(params=CAPTURES, ids=lambda path: path.stem)
def capture_path(request: pytest.FixtureRequest) -> Path:
    path: Path = request.param
    return path


@pytest.fixture
def capture(capture_path: Path) -> dict[str, Any]:
    data: dict[str, Any] = json.loads(capture_path.read_text())
    return data
