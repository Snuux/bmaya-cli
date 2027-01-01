"""A small log the command line writes itself: a JSON record per line, the newest kept."""

import contextlib
import json
import os
from pathlib import Path
from typing import Any

from bmaya_cli.filelock import locked

KEPT = 2000
# Trimming rewrites the file, so it waits until this many lines have piled up over KEPT.
SLACK = 200
LOCK_SECONDS = 1.0


def append(target: Path, record: dict[str, Any]) -> None:
    line = json.dumps(record, ensure_ascii=False, separators=(",", ":")) + "\n"

    # A log that cannot be written must not change what the command says or how it exits.
    with contextlib.suppress(OSError, ValueError):
        target.parent.mkdir(parents=True, exist_ok=True)
        with locked(target.with_suffix(".lock"), LOCK_SECONDS):
            _append(target, line.encode("utf-8", errors="replace"))


def _append(target: Path, line: bytes) -> None:
    old = target.read_bytes() if target.exists() else b""
    # A process may have died in the middle of a line.
    if old and not old.endswith(b"\n"):
        line = b"\n" + line
    lines = (old + line).splitlines(keepends=True)
    if len(lines) <= KEPT + SLACK:
        with open(target, "ab") as handle:
            handle.write(line)
        return
    trimmed = target.with_suffix(".tmp")
    trimmed.write_bytes(b"".join(lines[-KEPT:]))
    os.replace(trimmed, target)
