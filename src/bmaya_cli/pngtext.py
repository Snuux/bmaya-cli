"""A JSON block in a PNG's iTXt chunk, written and read with the standard library."""

import json
import struct
import zlib
from pathlib import Path
from typing import Any

SIGNATURE = b"\x89PNG\r\n\x1a\n"
KEY = b"bmaya"


def chunk(kind: bytes, body: bytes) -> bytes:
    return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))


def stamp(path: Path, data: dict[str, Any]) -> None:
    """Puts the block right after the header chunk."""
    raw = path.read_bytes()
    header_end = 8 + 12 + struct.unpack(">I", raw[8:12])[0]
    text = json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    # Keyword, then no compression, method 0, no language tag, no translated keyword.
    body = KEY + b"\x00\x00\x00\x00\x00" + text
    path.write_bytes(raw[:header_end] + chunk(b"iTXt", body) + raw[header_end:])


def size(path: Path) -> tuple[int, int]:
    """Width and height, from the header chunk."""
    with path.open("rb") as file:
        width, height = struct.unpack(">II", file.read(24)[16:])
    return width, height


def read(path: Path) -> dict[str, Any] | None:
    raw = path.read_bytes()
    if not raw.startswith(SIGNATURE):
        return None
    position = 8
    while position + 8 <= len(raw):
        length = struct.unpack(">I", raw[position : position + 4])[0]
        kind = raw[position + 4 : position + 8]
        body = raw[position + 8 : position + 8 + length]
        if kind == b"iTXt" and body.startswith(KEY + b"\x00"):
            return json.loads(body.split(b"\x00", 5)[-1].decode("utf-8"))
        position += 12 + length
    return None
