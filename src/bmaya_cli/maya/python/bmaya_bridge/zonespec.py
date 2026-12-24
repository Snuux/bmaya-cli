"""Zones: a part of a mesh named in one string, the same in every command.

thigh_l          the vertices thigh_l and the joints below it move by half or more
thigh_l=0.2      the same with another share
vtx:0:20,45      these vertex numbers (ranges include both ends)
near:knee_l:5    within 5 scene units of where knee_l is
a+b              every vertex of a or b

No character in these means anything to bash or PowerShell, so they need no quotes.
"""

from __future__ import annotations

from typing import NamedTuple

from bmaya_bridge.errors import BridgeError
from bmaya_bridge.statespec import number

ZONE_HINT = (
    "A zone is a joint (thigh_l, or thigh_l=0.2 for another weight share), vertex numbers "
    "(vtx:0:20,45), a ball around a node (near:knee_l:5, radius in scene units), or several "
    "joined with + (thigh_l+butt_l)."
)
DEFAULT_SHARE = 0.5
IDS = "vtx:"
NEAR = "near:"
MAX_IDS = 10_000_000


class Zone(NamedTuple):
    kind: str
    node: str = ""
    share: float = DEFAULT_SHARE
    radius: float = 0.0
    ids: tuple[int, ...] = ()


def bad(text: str, why: str = "") -> BridgeError:
    return BridgeError(f"Bad zone '{text}'{': ' + why if why else ''}.", hint=ZONE_HINT)


def finite(text: str, whole: str) -> float:
    value = number(text)
    if value is None:
        raise bad(whole)
    return value


def parse_ids(text: str) -> tuple[int, ...]:
    """The numbers in `0:20,45`; ValueError says what is wrong with the text."""
    found: list[int] = []
    for item in text.split(","):
        first, colon, last = item.strip().partition(":")
        if not first.isdigit() or (colon and not last.isdigit()):
            raise ValueError("numbers are 12 or a range 0:20")
        low = int(first)
        high = int(last) if colon else low
        if high < low:
            raise ValueError(f"{item} runs backwards")
        if len(found) + high - low > MAX_IDS:
            raise ValueError("too many numbers")
        found.extend(range(low, high + 1))
    return tuple(sorted(set(found)))


def parse_one(text: str, whole: str) -> Zone:
    if not text:
        raise bad(whole)
    if text.startswith(IDS):
        try:
            return Zone("ids", ids=parse_ids(text[len(IDS) :]))
        except ValueError as exc:
            raise bad(whole, str(exc)) from exc
    if text.startswith(NEAR):
        node, colon, radius = text[len(NEAR) :].rpartition(":")
        if not colon or not node:
            raise bad(whole, "a ball is near:NODE:RADIUS")
        size = finite(radius, whole)
        if size <= 0:
            raise bad(whole, "the radius must be above 0")
        return Zone("near", node=node, radius=size)
    node, mark, share = text.partition("=")
    if mark:
        value = finite(share, whole)
        if not 0 < value <= 1:
            raise bad(whole, "the share is above 0 and at most 1")
        return Zone("joint", node=node, share=value)
    return Zone("joint", node=node)


def is_zone(text: str) -> bool:
    """Whether a --fit text is a zone rather than node names."""
    return any(mark in text for mark in "=+") or text.startswith((IDS, NEAR))


def parse(text: str) -> list[Zone]:
    """The zones of one spec; an empty spec is no zone."""
    text = text.strip()
    if not text:
        return []
    return [parse_one(part.strip(), text) for part in text.split("+")]
