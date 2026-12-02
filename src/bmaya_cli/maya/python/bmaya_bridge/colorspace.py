"""Colours as they look on screen (sRGB) and as a material stores them (the rendering space)."""

from __future__ import annotations

import re
from collections.abc import Sequence

from bmaya_bridge.errors import BridgeError

Color = tuple[float, float, float]
Matrix = tuple[Color, Color, Color]

RAW = "raw"
HEX = re.compile(r"#?([0-9a-fA-F]{6})")
FROM_LINEAR_SRGB: dict[str, Matrix] = {
    "ACEScg": (
        (0.6130974024, 0.3395231462, 0.0473794514),
        (0.0701937225, 0.9163538791, 0.0134523985),
        (0.0206155929, 0.1095697729, 0.8698146342),
    ),
    "scene-linear Rec.709-sRGB": ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0)),
}
TO_LINEAR_SRGB: dict[str, Matrix] = {
    "ACEScg": (
        (1.7050509927, -0.6217921207, -0.0832588720),
        (-0.1302564176, 1.1408047365, -0.0105483191),
        (-0.0240033568, -0.1289689760, 1.1529723328),
    ),
    "scene-linear Rec.709-sRGB": FROM_LINEAR_SRGB["scene-linear Rec.709-sRGB"],
}
COLOR_HINT = 'Give the colour as it looks on screen: "#c82828", or (r, g, b) from 0 to 1.'


def parse(value: object) -> Color:
    if isinstance(value, str):
        match = HEX.fullmatch(value.strip())
        if not match:
            raise BridgeError(f"Bad colour {value!r}.", hint=COLOR_HINT)
        digits = match.group(1)
        return (
            int(digits[0:2], 16) / 255,
            int(digits[2:4], 16) / 255,
            int(digits[4:6], 16) / 255,
        )
    try:
        channels = [float(channel) for channel in value]
    except (TypeError, ValueError):
        channels = []
    if len(channels) != 3 or not all(0.0 <= channel <= 1.0 for channel in channels):
        raise BridgeError(f"Bad colour {value!r}.", hint=COLOR_HINT)
    return (channels[0], channels[1], channels[2])


def decode(channel: float) -> float:
    if channel <= 0.04045:
        return channel / 12.92
    return ((channel + 0.055) / 1.055) ** 2.4


def encode(channel: float) -> float:
    channel = min(max(channel, 0.0), 1.0)
    if channel <= 0.0031308:
        return channel * 12.92
    return 1.055 * channel ** (1 / 2.4) - 0.055


def times(matrix: Matrix, color: Sequence[float]) -> Color:
    r, g, b = (sum(row[axis] * color[axis] for axis in range(3)) for row in matrix)
    return (r, g, b)


def matrix_for(table: dict[str, Matrix], space: str) -> Matrix:
    if space not in table:
        raise BridgeError(
            f"bmaya converts colours for the rendering spaces {', '.join(table)}, not '{space}'.",
            hint="Set the rendering space in Preferences > Color Management, or write the "
            "stored value with cmds.setAttr.",
        )
    return table[space]


def to_stored(screen: Color, space: str) -> Color:
    """`space` is the scene's rendering space, or RAW when colour management is off."""
    if space == RAW:
        return screen
    linear = [decode(channel) for channel in screen]
    return times(matrix_for(FROM_LINEAR_SRGB, space), linear)


def to_screen(stored: Sequence[float], space: str) -> Color:
    if space == RAW:
        r, g, b = (min(max(channel, 0.0), 1.0) for channel in stored)
        return (r, g, b)
    r, g, b = (encode(channel) for channel in times(matrix_for(TO_LINEAR_SRGB, space), stored))
    return (r, g, b)


def hex_color(color: Color) -> str:
    return "#" + "".join(f"{round(channel * 255):02x}" for channel in color)


def same_on_screen(first: Color, second: Color) -> bool:
    return all(abs(first[axis] - second[axis]) <= 1 / 255 + 1e-6 for axis in range(3))
