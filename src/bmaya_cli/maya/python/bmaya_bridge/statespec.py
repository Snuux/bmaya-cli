from __future__ import annotations

import math

from bmaya_bridge.errors import BridgeError

SET_HINT = (
    "Write each as NODE.ATTR=VALUE: thigh_l.rx=90, hips.t=0,10,0 for the three values of a "
    "vector, body_blendShape.arm_up=1, a light's .visibility=off, an enum by its name."
)
WORDS = {"true": True, "on": True, "yes": True, "false": False, "off": False, "no": False}


def number(text: str) -> float | None:
    try:
        value = float(text)
    except ValueError:
        return None
    return value if math.isfinite(value) else None


def parse_value(text: str) -> bool | float | str | list[float]:
    word = WORDS.get(text.lower())
    if word is not None:
        return word
    single = number(text)
    if single is not None:
        return single
    if "," in text:
        parts = [number(part.strip()) for part in text.split(",")]
        if all(part is not None for part in parts):
            return [float(part) for part in parts if part is not None]
    return text


def parse_sets(items: list[str]) -> list[tuple[str, object]]:
    """`--with` items in order; a plug named twice keeps its last value at its first place."""
    order: list[str] = []
    values: dict[str, object] = {}
    for item in items:
        plug, equals, text = item.partition("=")
        plug = plug.strip()
        text = text.strip()
        node, dot, attr = plug.partition(".")
        if not equals or not dot or not node or not attr or not text:
            raise BridgeError(f"Bad --with '{item}'.", hint=SET_HINT)
        if plug not in values:
            order.append(plug)
        values[plug] = parse_value(text)
    return [(plug, values[plug]) for plug in order]


def parse_row(text: str) -> list[tuple[str, object]]:
    """One `--row`: `--with` items separated by spaces; an empty row is the scene as it is."""
    return parse_sets(text.split())
