"""A clip's motion as plain data: what `bmaya motion` measures, saves, draws and compares.

Pure Python: no maya import. Lengths are scene units, angles degrees, times frames; every list
"per frame" is as long as `Report.frames`.
"""

from __future__ import annotations

import re
from typing import Any, NamedTuple

from bmaya_bridge.skeleton import rounded

FORMAT = "bmaya-motion"
VERSION = 2
CURVE_DIGITS = 4
FRAME_DIGITS = 3

Quat = tuple[float, float, float, float]
Vec = tuple[float, float, float]


class Zero(NamedTuple):
    """The pose an angle counts from, for counting another clip from it: how the joint and its
    parent are turned in the world at rest, and the turn `hung` that lays a limb hanging down
    where it is at rest. `above` leads from the parent to the joint and `below` on to the next
    one, each in the axes of the node it starts from; None for what is no bone of a fixed length."""

    own: Quat
    parent: Quat
    hung: Quat
    above: Vec | None
    below: Vec | None


class Joint(NamedTuple):
    """One measured angle. `kind` is "joint" for a joint against its parent, 0 at the rest pose,
    or "ground" for the tilt of a contact against the ground, 0 as it stands at rest.

    `turn` is the whole rotation from rest per frame, in the world axes of the rest pose, so it
    does not depend on how the joint is oriented; `angle` is its part about `axis`. `place` tells
    which joint of an arm or a leg it is on any skeleton: "leg 1" is a knee, "" is neither."""

    name: str
    parent: str
    side: str
    kind: str
    axis: Vec
    angle: list[float]
    speed: list[float]
    turn: list[Quat]
    place: str
    zero: Zero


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
    """`rest` says which pose the angles count from: "bind", "zero" or "built"."""

    scene: str
    clip: str
    unit: str
    up: str
    fps: float
    frames: list[float]
    loop: bool
    rest: str
    joints: list[Joint]
    contacts: list[Contact]
    cycle: Cycle | None
    issues: list[dict[str, Any]]


def settled(report: Report) -> Report:
    """The report with its curves rounded once, so that the reply, the sheet and the saved files
    all count from the same numbers."""

    def rounds(values: list[float]) -> list[float]:
        return [round(value, CURVE_DIGITS) for value in values]

    return report._replace(
        joints=[
            joint._replace(angle=rounds(joint.angle), speed=rounds(joint.speed))
            for joint in report.joints
        ],
        contacts=[
            contact._replace(height=rounds(contact.height), slide=rounds(contact.slide))
            for contact in report.contacts
        ],
    )


def in_unit(report: Report, unit: str, factor: float) -> Report:
    """The report with its lengths in another unit, `factor` of them in one of its own."""
    cycle = report.cycle
    if cycle:
        cycle = cycle._replace(stride=cycle.stride * factor, leg=cycle.leg * factor)
    contacts = [
        contact._replace(
            height=[value * factor for value in contact.height],
            slide=[value * factor for value in contact.slide],
        )
        for contact in report.contacts
    ]
    return report._replace(unit=unit, contacts=contacts, cycle=cycle)


def joint_entry(joint: Joint, frames: list[float]) -> dict[str, Any]:
    fastest = max(range(len(frames)), key=lambda index: abs(joint.speed[index]))
    return {
        "name": joint.name,
        "against": "ground" if joint.kind == "ground" else joint.parent or "world",
        "min": rounded(min(joint.angle), 1),
        "max": rounded(max(joint.angle), 1),
        "peak_speed": rounded(abs(joint.speed[fastest]), 0),
        "peak_at": rounded(frames[fastest], FRAME_DIGITS),
    }


def contact_entry(contact: Contact) -> dict[str, Any]:
    return {
        "planted": [
            [rounded(first, FRAME_DIGITS), rounded(last, FRAME_DIGITS)]
            for first, last in contact.planted
        ],
        "share": rounded(contact.share, 2),
        "slide": rounded(max(contact.slide), 2),
    }


def cycle_entry(cycle: Cycle, stands: bool) -> dict[str, Any]:
    """The numbers of a cycle; `stands` says that something in it touches the ground."""
    entry = {
        "frames": rounded(cycle.frames, FRAME_DIGITS),
        "seconds": rounded(cycle.seconds, 3),
    }
    if cycle.stride or stands:
        entry["stride"] = rounded(cycle.stride, 2)
    if cycle.leg:
        entry["leg"] = rounded(cycle.leg, 2)
        entry["stride_to_leg"] = rounded(cycle.stride / cycle.leg, 2)
    return entry


def to_dict(report: Report) -> dict[str, Any]:
    data = report._asdict()
    data["joints"] = [{**joint._asdict(), "zero": joint.zero._asdict()} for joint in report.joints]
    data["contacts"] = [
        {**contact._asdict(), "leg": contact.leg._asdict() if contact.leg else None}
        for contact in report.contacts
    ]
    data["cycle"] = report.cycle._asdict() if report.cycle else None
    return {"format": FORMAT, "version": VERSION, **data}


def column(name: str) -> str:
    return re.sub(r"\W+", "_", name).strip("_")


def table(report: Report) -> list[list[str | float]]:
    """A header and one row per frame, each column with its unit in its name."""
    columns: dict[str, list[float]] = {
        "frame": report.frames,
        "time_s": [(at - report.frames[0]) / report.fps for at in report.frames],
    }
    if report.cycle:
        columns["phase"] = report.cycle.phase
    for joint in report.joints:
        name = column(joint.name) + ("_ground" if joint.kind == "ground" else "")
        columns[f"{name}_deg"] = joint.angle
        columns[f"{name}_deg_s"] = joint.speed
    for contact in report.contacts:
        name = column(contact.name)
        columns[f"{name}_height_{report.unit}"] = contact.height
        columns[f"{name}_slide_{report.unit}"] = contact.slide
        columns[f"{name}_planted"] = [
            int(any(first <= at <= last for first, last in contact.planted)) for at in report.frames
        ]
    rows = zip(*columns.values(), strict=True)
    return [list(columns), *([round(value, CURVE_DIGITS) for value in row] for row in rows)]


def from_dict(data: dict[str, Any]) -> Report:
    """The report in `data`; ValueError says why it is not one."""
    if not isinstance(data, dict) or data.get("format") != FORMAT:
        raise ValueError("it is not a file `bmaya motion --save` wrote")
    if data.get("version") != VERSION:
        raise ValueError(f"it has version {data.get('version')}, this bmaya reads {VERSION}")
    try:
        fields = {name: data[name] for name in Report._fields}
        fields["joints"] = [
            Joint(**{**joint, "zero": Zero(**joint["zero"])}) for joint in data["joints"]
        ]
        fields["contacts"] = [
            Contact(**{**contact, "leg": Leg(**contact["leg"]) if contact["leg"] else None})
            for contact in data["contacts"]
        ]
        fields["cycle"] = Cycle(**data["cycle"]) if data["cycle"] else None
    except (KeyError, TypeError) as exc:
        raise ValueError(f"it is damaged: {exc}") from exc

    report = Report(**fields)
    curves = [
        values for joint in report.joints for values in (joint.angle, joint.speed, joint.turn)
    ]
    curves += [values for contact in report.contacts for values in (contact.height, contact.slide)]
    curves += [report.cycle.phase] if report.cycle else []
    if len(report.frames) < 2 or any(len(values) != len(report.frames) for values in curves):
        raise ValueError("it is damaged: its lists are not as long as its frames")
    return report
