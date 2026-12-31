"""The bmaya skills in the folders where agents look for skills (agentskills.io)."""

import hashlib
import os
import re
from collections.abc import Sequence
from pathlib import Path
from typing import NamedTuple

PACKAGED = Path(__file__).resolve().parent / "skills"
TOOL = "bmaya"
CRAFT = "bmaya-craft"
NAMES = (TOOL, CRAFT)
CLAUDE_ENV = "CLAUDE_CONFIG_DIR"

SHARED = ("Codex, Cursor, Gemini CLI, Copilot, OpenCode and most others", ".agents")
# Agents that read only a folder of their own. It is there when the agent is.
OWN = (
    ("Claude Code", ".claude"),
    ("Antigravity", ".gemini/config"),
    ("Continue", ".continue"),
    ("Hermes", ".hermes"),
    ("OpenClaw", ".openclaw"),
    ("Trae", ".trae"),
)

MISSING = "missing"
CURRENT = "current"
OUTDATED = "outdated"
CHANGED = "changed"

# In every copy: the checksum tells an old copy of ours from one a person has changed.
STAMP = 'metadata:\n  installed-by: bmaya install --agents\n  checksum: "{}"\n'
STAMPED = re.compile(re.escape(STAMP).replace(re.escape("{}"), "([0-9a-f]+)"))
FRONT_MATTER_END = "\n---\n"


class Place(NamedTuple):
    agents: str
    skills: Path

    def file(self, name: str) -> Path:
        return self.skills / name / "SKILL.md"

    def files(self) -> list[Path]:
        return [self.file(name) for name in NAMES]


def known_places() -> list[Place]:
    """The shared folder, and the own folder of every agent found on this machine."""
    home = Path.home()
    found = [Place(SHARED[0], home / SHARED[1] / "skills")]
    for agents, folder in OWN:
        own = home / folder
        if folder == ".claude" and os.environ.get(CLAUDE_ENV):
            own = Path(os.environ[CLAUDE_ENV])
        if own.is_dir():
            found.append(Place(agents, own / "skills"))
    return found


def places_of(folders: Sequence[Path]) -> list[Place]:
    if not folders:
        return known_places()
    return [Place("", folder.expanduser().resolve()) for folder in folders]


def packaged_text(name: str) -> str:
    return (PACKAGED / name / "SKILL.md").read_text(encoding="utf-8")


def name_of(file: Path) -> str:
    return file.parent.name


def checksum(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:12]


def stamped(text: str) -> str:
    return text.replace(
        FRONT_MATTER_END, "\n" + STAMP.format(checksum(text)) + FRONT_MATTER_END[1:], 1
    )


def state_of(file: Path) -> str:
    try:
        text = file.read_text(encoding="utf-8", errors="replace")
    except FileNotFoundError:
        return MISSING
    stamp = STAMPED.search(text)
    bare = STAMPED.sub("", text)
    if bare == packaged_text(name_of(file)):
        return CURRENT
    if stamp and stamp[1] == checksum(bare):
        return OUTDATED
    return CHANGED


def put(file: Path) -> Path | None:
    """Writes the skill. A copy that a person has changed is renamed first; returns its new name."""
    kept = None
    if state_of(file) == CHANGED:
        kept = free_name(file)
        file.rename(kept)
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(stamped(packaged_text(name_of(file))), encoding="utf-8", newline="\n")
    return kept


def free_name(file: Path) -> Path:
    kept = file.with_name(file.name + ".old")
    number = 2
    while kept.exists():
        kept = file.with_name(f"{file.name}.old{number}")
        number += 1
    return kept


def remove(file: Path) -> None:
    file.unlink()
    folder = file.parent
    if not folder.is_symlink() and not any(folder.iterdir()):
        folder.rmdir()
