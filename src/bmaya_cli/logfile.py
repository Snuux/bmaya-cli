"""A small log the command line writes itself: a JSON record per line, the newest kept."""

import contextlib
import json
import os
import sys
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

KEPT = 2000
# Trimming rewrites the file, so it waits until this many lines have piled up over KEPT.
SLACK = 200
LOCK_SECONDS = 1.0
LOCK_POLL = 0.01


def append(target: Path, record: dict[str, Any]) -> None:
    line = json.dumps(record, ensure_ascii=False, separators=(",", ":")) + "\n"

    # A log that cannot be written must not change what the command says or how it exits.
    with contextlib.suppress(OSError, ValueError):
        target.parent.mkdir(parents=True, exist_ok=True)
        with _locked(target.with_suffix(".lock")):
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


@contextlib.contextmanager
def _locked(lock: Path) -> Iterator[None]:
    """One writer at a time; the system drops the lock of a process that dies."""
    with open(lock, "a+b") as handle:
        deadline = time.monotonic() + LOCK_SECONDS
        while True:
            try:
                _lock(handle.fileno(), True)
                break
            except OSError:
                if time.monotonic() >= deadline:
                    raise
                time.sleep(LOCK_POLL)
        try:
            yield
        finally:
            _lock(handle.fileno(), False)


def _lock(descriptor: int, take: bool) -> None:
    if sys.platform == "win32":
        import msvcrt

        os.lseek(descriptor, 0, os.SEEK_SET)
        msvcrt.locking(descriptor, msvcrt.LK_NBLCK if take else msvcrt.LK_UNLCK, 1)
    else:
        import fcntl

        fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB if take else fcntl.LOCK_UN)
