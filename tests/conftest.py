from pathlib import Path

import pytest


@pytest.fixture(autouse=True)
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Every test, asking for it or not, keeps its state out of the real ~/.bmaya."""
    monkeypatch.setenv("BMAYA_HOME", str(tmp_path))
    return tmp_path
