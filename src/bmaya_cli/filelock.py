"""A file that one process at a time holds; the system drops the lock of one that dies."""

import contextlib
import os
import sys
import time
from collections.abc import Iterator
from pathlib import Path

POLL = 0.01


@contextlib.contextmanager
def locked(lock: Path, seconds: float) -> Iterator[None]:
    """Waits up to `seconds` for the others, then raises TimeoutError."""
    with open(lock, "a+b") as handle:
        deadline = time.monotonic() + seconds
        while True:
            try:
                _lock(handle.fileno(), True)
                break
            except OSError as exc:
                if time.monotonic() >= deadline:
                    raise TimeoutError(f"{lock} is held by another process") from exc
                time.sleep(POLL)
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
