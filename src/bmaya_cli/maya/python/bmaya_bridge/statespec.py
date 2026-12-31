from __future__ import annotations

import math

from bmaya_bridge.errors import BridgeError

SET_HINT = (
    "Write each as NODE.ATTR=VALUE: thigh_l.rx=90, hips.t=0,10,0 for the three values of a "
    "vector, body_blendShape.arm_up=1, a light's .visibility=off, an enum by its name."
)
ROW_LABEL = 72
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


def row_labels(texts: list[str]) -> list[str]:
    """What tells the rows of one sheet apart: without the items all of them hold, and cut in the
    middle, so that the first control keeps its name."""
    rows = [text.split() for text in texts]
    shared = set(rows[0]).intersection(*rows[1:]) if len(rows) > 1 else set()
    own = [[item for item in row if item not in shared] for row in rows]
    if not all(own):
        own = rows
    return [cut_middle(" ".join(row) or "as is") for row in own]


def cut_middle(text: str) -> str:
    """Whole items go from the middle: half a number would read as another one."""
    items = text.split()
    kept = len(items)
    while len(text) > ROW_LABEL and kept > 2:
        kept -= 1
        text = " ".join([*items[: (kept + 1) // 2], "...", *items[-(kept // 2) :]])
    return text


def parse_row(text: str) -> list[tuple[str, object]]:
    """One `--row`: `--with` items separated by spaces; an empty row is the scene as it is."""
    return parse_sets(text.split())
