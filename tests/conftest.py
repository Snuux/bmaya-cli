from pathlib import Path

import pytest
from bmaya_bridge import power

power.full_speed()


@pytest.fixture(autouse=True)
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Every test, asking for it or not, keeps out of the real ~/.bmaya and agent folders."""
    monkeypatch.setenv("BMAYA_HOME", str(tmp_path))
    monkeypatch.setattr(Path, "home", lambda: tmp_path / "user")
    monkeypatch.delenv("CLAUDE_CONFIG_DIR", raising=False)
    # Two labels in one agent session are one client, and the tests run in such a session.
    monkeypatch.delenv("CLAUDE_CODE_SESSION_ID", raising=False)
    return tmp_path
