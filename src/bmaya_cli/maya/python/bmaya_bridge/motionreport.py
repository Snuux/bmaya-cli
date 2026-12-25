"""A clip's motion as plain data: what `bmaya motion` measures, saves, draws and compares.

Pure Python: no maya import. Lengths are scene units, angles degrees, times frames; every list
"per frame" is as long as `Report.frames`.
"""

from __future__ import annotations

from typing import Any, NamedTuple

FORMAT = "bmaya-motion"
VERSION = 1

Quat = tuple[float, float, float, float]
Vec = tuple[float, float, float]


class Joint(NamedTuple):
    """One measured angle. `kind` is "joint" for a joint against its parent, 0 at the rest pose,
    or "ground" for the tilt of a contact against the ground, 0 as it stands at rest.

    `turn` is the whole rotation from rest per frame, in the world axes of the rest pose, so it
    does not depend on how the joint is oriented; `angle` is its part about `axis`."""

    name: str
    parent: str
    side: str
    kind: str
    axis: Vec
    angle: list[float]
    speed: list[float]
    turn: list[Quat]


class Leg(NamedTuple):
    """The chain down to a contact seen from the side: `points` holds per frame one
    (along, up) pair per node of `names`, `along` the way the character travels. A cycle in
    place gets the travel its planted feet imply."""

    names: list[str]
    length: float
    points: list[list[tuple[float, float]]]


class Contact(NamedTuple):
    """A node that touches the ground. `planted` lists [first, last] frames of each stance,
    `share` the part of the time it stands, `slide` per frame how far it is from where that
    stance began (0 in the air)."""

    name: str
    side: str
    height: list[float]
    planted: list[tuple[float, float]]
    share: float
    slide: list[float]
    leg: Leg | None


class Cycle(NamedTuple):
    """One stride of a cycle. `phase` per frame runs 0 to 1 from the moment the first contact
    lands."""

    frames: float
    seconds: float
    stride: float
    leg: float
    phase: list[float]


class Report(NamedTuple):
    scene: str
    clip: str
    unit: str
    up: str
    fps: float
    frames: list[float]
    loop: bool
    joints: list[Joint]
    contacts: list[Contact]
    cycle: Cycle | None
    issues: list[dict[str, Any]]


def to_dict(report: Report) -> dict[str, Any]:
    data = report._asdict()
    data["joints"] = [joint._asdict() for joint in report.joints]
    data["contacts"] = [
        {**contact._asdict(), "leg": contact.leg._asdict() if contact.leg else None}
        for contact in report.contacts
    ]
    data["cycle"] = report.cycle._asdict() if report.cycle else None
    return {"format": FORMAT, "version": VERSION, **data}


def from_dict(data: dict[str, Any]) -> Report:
    """The report in `data`; ValueError says why it is not one."""
    if not isinstance(data, dict) or data.get("format") != FORMAT:
        raise ValueError("it is not a file `bmaya motion --save` wrote")
    if data.get("version") != VERSION:
        raise ValueError(f"it has version {data.get('version')}, this bmaya reads {VERSION}")
    try:
        fields = {name: data[name] for name in Report._fields}
        fields["joints"] = [Joint(**joint) for joint in data["joints"]]
        fields["contacts"] = [
            Contact(**{**contact, "leg": Leg(**contact["leg"]) if contact["leg"] else None})
            for contact in data["contacts"]
        ]
        fields["cycle"] = Cycle(**data["cycle"]) if data["cycle"] else None
    except (KeyError, TypeError) as exc:
        raise ValueError(f"it is damaged: {exc}") from exc
    return Report(**fields)
