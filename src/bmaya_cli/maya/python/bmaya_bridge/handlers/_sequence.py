"""One chunk of a long sequence of pictures. The command line asks for chunk after chunk, so that
no call takes longer than it may.
"""

from __future__ import annotations

import os
import time
from collections.abc import Callable
from typing import TYPE_CHECKING, Any, NamedTuple

from bmaya_bridge.errors import BridgeError
from bmaya_bridge.handlers._common import frame, int_param, text_param

if TYPE_CHECKING:
    from PySide6.QtGui import QImage

CHUNK_SECONDS = 30.0
MAX_SEQUENCE = 1500
CHUNK_DEFAULT = 12
CHUNK_MAX = 120
PNG_QUALITY = 80
"""Lossless whatever it is: a tenth larger than at Qt's default, in half the time."""

Paint = Callable[[int, str], "QImage"]
"""Makes the picture of the frame at a place in the whole range; a renderer that needs a file may
write to the path the picture goes to."""


class Chunk(NamedTuple):
    """The frames of the whole range, and the places of the first and past the last one to draw
    now. `deadline` is a time of `time.perf_counter`."""

    frames: list[float]
    first: int
    end: int
    folder: str
    deadline: float


def deadline() -> float:
    return time.perf_counter() + CHUNK_SECONDS


def chunk_of(params: dict[str, Any], frames: list[float], until: float) -> Chunk:
    if len(frames) > MAX_SEQUENCE:
        raise BridgeError(
            f"{len(frames)} frames to render; the most is {MAX_SEQUENCE}.",
            hint="Use a step (--frames 0:3000:2) or a shorter range.",
        )
    offset = int_param(params, "offset", 0, 0, len(frames))
    count = int_param(params, "count", CHUNK_DEFAULT, 1, CHUNK_MAX)
    folder = text_param(params, "folder")
    if not os.path.isabs(folder):
        raise BridgeError(
            f"The frames need an absolute folder, got {folder!r}.",
            hint="Use `bmaya playblast OUT` or `bmaya motion ... -o FILE.mp4`, which pick it.",
        )
    if offset == len(frames):
        raise BridgeError(
            f"Offset {offset} is past the last of {len(frames)} frames.",
            hint="Start again from offset 0.",
        )
    os.makedirs(folder, exist_ok=True)
    end = min(offset + count, len(frames))
    return Chunk(frames, offset, end, folder.replace("\\", "/"), until)


def write_chunk(chunk: Chunk, paint: Paint) -> dict[str, Any]:
    """Writes frame_NNNNN.png per frame, numbered by place in the whole range.

    Stops early once the deadline has passed, after at least one frame.
    """
    started = time.perf_counter()
    width = height = written = 0
    for place in range(chunk.first, chunk.end):
        if written and time.perf_counter() > chunk.deadline:
            break
        path = f"{chunk.folder}/frame_{place:05d}.png"
        image = paint(place, path)
        if not image.save(path, "PNG", PNG_QUALITY):
            raise BridgeError(f"Could not write frame {frame(chunk.frames[place])} to {path}.")
        width, height = image.width(), image.height()
        written += 1
    spent = (time.perf_counter() - started) * 1000.0
    return {
        "total": len(chunk.frames),
        "offset": chunk.first,
        "rendered": written,
        "last_frame": frame(chunk.frames[chunk.first + written - 1]),
        "width": width,
        "height": height,
        "ms_per_frame": int(spent / written),
    }
