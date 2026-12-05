"""LOD checks as data: the views a level is drawn from, how small on screen it has to be
before it cannot be told from the source, and what to say about a chain of levels.
Pure Python: no maya import."""

from __future__ import annotations

import math
import re
from collections.abc import Sequence
from typing import NamedTuple

from bmaya_bridge.projection import Vec, View

# `screen` is a share of a 1080 pixel tall screen: Unreal's screen size, Unity's transition
# height.
SCREEN = 1080
# An orthographic outline seen from the back is the one from the front, mirrored, so the
# three sides and the four upper corners of a cube cover all fourteen views; the corners
# look down at 35 degrees.
DIRECTIONS: dict[str, Vec] = {
    "front": (0.0, 0.0, 1.0),
    "right": (1.0, 0.0, 0.0),
    "top": (0.0, 1.0, 0.0),
    "front-left": (-1.0, 1.0, 1.0),
    "front-right": (1.0, 1.0, 1.0),
    "back-left": (-1.0, 1.0, -1.0),
    "back-right": (1.0, 1.0, -1.0),
}
VIEWS = tuple(DIRECTIONS)
VIEW_HINT = (
    "Views are front, right, top, front-left, front-right, back-left and back-right; back, "
    "left and bottom show the same outlines mirrored."
)

# A level that keeps more than this share of the triangles of the level before saves little.
SAVES_LITTLE = 0.7
# A level whose switch size is above this share of the one before switches too soon after it.
CLOSE_SWITCH = 0.8
# Fewer pixels than this per triangle facing the camera, at the switch size, is too dense.
DENSE = 10.0
# Outline area lost, as a share of the source's, that counts as thinner when little is added.
THIN = 0.01
# Below this switch size in pixels a level only ever shows as a speck.
SPECK = 24

LOD_NAME = re.compile(
    r"^(?P<base>.+?)(?P<sep>[_.\-]{1,2})(?P<word>lod)(?P<number>\d+)$", re.IGNORECASE
)

# Levels made when no budget is given: each keeps half the triangles of the one before.
HALVES = (50.0, 25.0, 12.5)
MOST_LEVELS = 8
# A shift under this many pixels at the reference size is within the measuring noise.
FINEST_SHIFT = 2.0
# The shares of the source's triangles tried when levels are made for sizes on screen.
LADDER_START = 0.9
LADDER_STEP = 0.8
LADDER_FEWEST = 12
BUDGET_HINT = (
    "Give one list, each level smaller than the one before: --percent 50,25,12 (the default), "
    "--tris 2000,800,300, or --screens 0.2,0.1,0.05 for the share of a 1080 screen each "
    "level must hold from."
)


class Budget(NamedTuple):
    """What the levels to make are asked to be: `percent` or `tris` of the source each, or
    `screen`, the size on screen each must hold from."""

    kind: str
    values: list[float]

    def label(self, index: int) -> str:
        value = self.values[index]
        if self.kind == "percent":
            return f"{value:g}%"
        if self.kind == "tris":
            return f"{value:g} tris"
        return f"screen {value:g}"


class Level(NamedTuple):
    """What the check found for one level, in the order the levels switch."""

    name: str
    tris: int
    switch: int
    lost: float
    added: float
    worst: str
    area: float
    materials: int


def view_direction(name: str, z_up: bool) -> Vec:
    """From the model towards the camera, for a Y-up scene or, as Maya turns its views, a
    Z-up one."""
    x, y, z = unit(DIRECTIONS[name])
    return (x, -z, y) if z_up else (x, y, z)


def parse_views(raw: str) -> list[str]:
    if not raw:
        return list(VIEWS)
    names = [name.strip().lower() for name in raw.split(",") if name.strip()]
    unknown = [name for name in names if name not in VIEWS]
    if unknown:
        raise ValueError(f"Unknown view {unknown[0]}. {VIEW_HINT}")
    return list(dict.fromkeys(names))


def cross(a: Vec, b: Vec) -> Vec:
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def dot(a: Vec, b: Vec) -> float:
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def unit(a: Vec) -> Vec:
    length = math.sqrt(dot(a, a))
    return (a[0] / length, a[1] / length, a[2] / length)


def ortho_view(direction: Vec, up: Vec, center: Vec, half: float) -> View:
    """An orthographic camera on the line from `center` along `direction`, looking back at
    it, whose picture is 2 * half wide and tall. `up` is the scene's up axis; looking along
    it, the picture's top is towards the back."""
    behind = unit(direction)
    if abs(dot(behind, up)) > 0.99:
        back = (0.0, 0.0, -1.0) if up[1] else (0.0, 1.0, 0.0)
        up = back if dot(behind, up) > 0 else (-back[0], -back[1], -back[2])
    side = unit(cross(up, behind))
    above = cross(behind, side)
    distance = half * 4.0
    eye = (
        center[0] + behind[0] * distance,
        center[1] + behind[1] * distance,
        center[2] + behind[2] * distance,
    )
    inverse = [0.0] * 16
    for column, axis in enumerate((side, above, behind)):
        for row in range(3):
            inverse[row * 4 + column] = axis[row]
        inverse[12 + column] = -dot(eye, axis)
    inverse[15] = 1.0
    return View(tuple(inverse), -half, half, -half, half, True, 0.0)


def switch_size(shift: int, reference: int, limit: float) -> int:
    """The largest size on screen, in pixels across the source's bounding sphere, at which an
    outline `shift` pixels off at `reference` pixels stays within `limit` pixels."""
    if shift <= limit:
        return reference
    return max(1, int(reference * limit / shift))


def facing_density(level: Level, reference: int) -> float:
    """Pixels per triangle that faces the camera, at the switch size: about half of a closed
    mesh's triangles face it."""
    if not level.tris:
        return math.inf
    area = level.area * (level.switch / float(reference)) ** 2
    return area / (level.tris / 2.0)


def find_levels(source: str, names: Sequence[str]) -> list[str]:
    """The names that are LODs of `source` by name, lowest number first: `rock` or `rock_LOD0`
    finds `rock_LOD1`; `tree__lod1` and `tree.lod2` work as well."""
    found = LOD_NAME.match(source)
    base = found["base"] if found else source
    after = int(found["number"]) if found else 0
    return [name for number, name in numbered(base, names) if number > after]


def level_names(source: str, count: int) -> list[str]:
    """Names for `count` new levels of `source`: `rock_lod0` gives `rock_lod1`, `rock_lod2`;
    a name without a level number gets `_LOD1` and on."""
    found = LOD_NAME.match(source)
    if found:
        stem = found["base"] + found["sep"] + found["word"]
        first = int(found["number"]) + 1
    else:
        stem, first = source + "_LOD", 1
    return [f"{stem}{number}" for number in range(first, first + count)]


def parse_budget(percent: str, tris: str, screens: str) -> Budget:
    """The one budget given, as falling values; the default halves the triangles per level."""
    given = [
        (kind, raw)
        for kind, raw in (("percent", percent), ("tris", tris), ("screen", screens))
        if raw.strip()
    ]
    if len(given) > 1:
        raise ValueError("--percent, --tris and --screens do not go together.")
    if not given:
        return Budget("percent", list(HALVES))
    kind, raw = given[0]
    flag = "--screens" if kind == "screen" else f"--{kind}"
    try:
        values = [float(part) for part in raw.split(",") if part.strip()]
    except ValueError:
        raise ValueError(f"{flag} {raw} is not a list of numbers.") from None
    if not values or len(values) > MOST_LEVELS:
        raise ValueError(f"{flag} lists from 1 to {MOST_LEVELS} levels.")
    if any(later >= earlier for earlier, later in zip(values, values[1:], strict=False)):
        raise ValueError(f"{flag} {raw}: each level must be smaller than the one before.")
    low, high = {"percent": (0.0, 100.0), "tris": (3.0, math.inf), "screen": (0.0, 1.0)}[kind]
    if not all(low < value < high or (kind == "screen" and value == 1.0) for value in values):
        bounds = {
            "percent": "between 0 and 100",
            "tris": "at least 4",
            "screen": "above 0 and up to 1",
        }
        raise ValueError(f"{flag} {raw}: each value is {bounds[kind]}.")
    return Budget(kind, values)


def parse_bones(raw: str, count: int) -> list[int]:
    """Most joints per vertex for each of `count` levels; the last value goes on for the rest."""
    if not raw.strip():
        return []
    try:
        values = [int(part) for part in raw.split(",") if part.strip()]
    except ValueError:
        raise ValueError(f"--bones {raw} is not a list of whole numbers.") from None
    if not values or len(values) > count or not all(1 <= value <= 8 for value in values):
        raise ValueError(f"--bones {raw}: one to {count} values, each from 1 to 8.")
    return values + [values[-1]] * (count - len(values))


def allowed_shift(screen: float, reference: int, limit: float) -> float:
    """The largest shift at `reference` pixels that holds a level from `screen` down."""
    return reference * limit / (screen * SCREEN)


def ladder_shares(tris: int) -> list[float]:
    """Shares of the source's triangles to try, falling, down to a few triangles."""
    shares = []
    share = LADDER_START
    while share * tris >= LADDER_FEWEST:
        shares.append(share)
        share *= LADDER_STEP
    return shares


def pick_from_ladder(shifts: Sequence[int], bounds: Sequence[float]) -> list[int | None]:
    """For each bound, the last rung of the ladder (shares falling) whose shift, and every
    shift before it, stays within the bound; None when the first rung already strays. The
    running maximum smooths out a rung that happens to measure better than a richer one."""
    picks: list[int | None] = []
    for bound in bounds:
        best = None
        worst = 0
        for index, shift in enumerate(shifts):
            worst = max(worst, shift)
            if worst > bound:
                break
            best = index
        picks.append(best)
    return picks


def first_level(group: str, names: Sequence[str]) -> str:
    """The lowest level of a group's own chain: `rock` over `rock_LOD0` to `rock_LOD3` gives
    `rock_LOD0`; empty when none of the names is one."""
    found = numbered(group, names)
    return found[0][1] if found else ""


def numbered(base: str, names: Sequence[str]) -> list[tuple[int, str]]:
    """The names that are levels of `base`, with their numbers, lowest first."""
    found = []
    for name in names:
        match = LOD_NAME.match(name)
        if match and match["base"].lower() == base.lower():
            found.append((int(match["number"]), name))
    return sorted(found)


def level_tag(name: str) -> str:
    """`lod2` of `rock_lod2`, for labels; the name itself when it has no LOD number."""
    found = LOD_NAME.match(name.rsplit("|", 1)[-1])
    return f"lod{found['number']}" if found else name.rsplit("|", 1)[-1]


def pct(share: float) -> str:
    return f"{share * 100:.0f}%"


def chain_issues(
    source: str, source_tris: int, levels: Sequence[Level], reference: int
) -> list[str]:
    """What to change in a chain of levels, each against the one before it."""
    issues = []
    before_name, before_tris, before_switch = source, source_tris, reference
    for level in levels:
        name = level.name
        if level.tris >= before_tris:
            issues.append(f"{name} has {level.tris} triangles, no fewer than {before_name}")
        elif level.tris > before_tris * SAVES_LITTLE:
            issues.append(
                f"{name} keeps {pct(level.tris / float(before_tris))} of the triangles of "
                f"{before_name}: reduce it further or drop it"
            )
        if level.switch <= SPECK:
            issues.append(
                f"{name} differs from {source} until the model is under {level.switch} px: "
                f"it only stands in for a speck (worst from {level.worst})"
            )
        elif before_name != source and level.switch > before_switch * CLOSE_SWITCH:
            issues.append(
                f"{name} switches at {level.switch} px, close to {before_name} at "
                f"{before_switch} px: one of them does little"
            )
        if level.lost >= THIN and level.lost > 2 * level.added:
            issues.append(
                f"{name} is thinner than {source}: {pct(level.lost)} of the outline area lost, "
                f"{pct(level.added)} added (worst from {level.worst})"
            )
        density = facing_density(level, reference)
        if level.switch > SPECK and density < DENSE:
            issues.append(
                f"{name} has {density:.0f} px per triangle at its switch size: it could lose "
                "more triangles"
            )
        before_name, before_tris, before_switch = name, level.tris, level.switch
    if levels and levels[-1].materials > 1:
        last = levels[-1]
        issues.append(
            f"{last.name}, the farthest level, still has {last.materials} materials, a draw call "
            "each: merged into one they cost less far away"
        )
    return issues
