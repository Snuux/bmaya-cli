"""A clip's motion as plain data: what `bmaya motion` measures, saves, draws and compares.

Pure Python: no maya import. Lengths are scene units, angles degrees, times frames; every list
"per frame" is as long as `Report.frames`.
"""

from __future__ import annotations

import re
from typing import Any, NamedTuple

from bmaya_bridge.skeleton import CM_PER_UNIT, length_digits, rounded

FORMAT = "bmaya-motion"
VERSION = 2
CURVE_DIGITS = 4
FRAME_DIGITS = 3
DIGITS = {
    "min": 1,
    "max": 1,
    "peak_speed": 0,
    "peak_at": FRAME_DIGITS,
    "share": 2,
    "frames": FRAME_DIGITS,
    "seconds": 3,
    "stride_to_leg": 2,
}
"""Decimals of the numbers of an entry; the others are lengths."""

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
    """`rest` says which pose the angles count from: "bind", "zero" or "built", or several of
    them, as in "bind, zero", when the joints are on more than one skeleton."""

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


def entry_digits(unit: str) -> int:
    """Decimals an entry shows of a length."""
    return length_digits(CM_PER_UNIT[unit])


def curve_digits(unit: str) -> int:
    """Decimals of a curve of lengths: two more than an entry shows."""
    return entry_digits(unit) + 2


def rounds(values: list[float], digits: int) -> list[float]:
    return [round(value, digits) for value in values]


def settled(report: Report) -> Report:
    """The report with its curves rounded once, so that the reply, the sheet and the saved files
    all count from the same numbers."""
    fine = curve_digits(report.unit)
    return report._replace(
        joints=[
            joint._replace(
                angle=rounds(joint.angle, CURVE_DIGITS), speed=rounds(joint.speed, CURVE_DIGITS)
            )
            for joint in report.joints
        ],
        contacts=[
            contact._replace(height=rounds(contact.height, fine), slide=rounds(contact.slide, fine))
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


def joint_numbers(joint: Joint, frames: list[float]) -> dict[str, float]:
    fastest = max(range(len(frames)), key=lambda index: abs(joint.speed[index]))
    return {
        "min": min(joint.angle),
        "max": max(joint.angle),
        "peak_speed": abs(joint.speed[fastest]),
        "peak_at": frames[fastest],
    }


def contact_numbers(contact: Contact) -> dict[str, float]:
    return {"share": contact.share, "slide": max(contact.slide)}


def cycle_numbers(cycle: Cycle, stands: bool) -> dict[str, float]:
    """The numbers of a cycle; `stands` says that something in it touches the ground."""
    numbers = {"frames": cycle.frames, "seconds": cycle.seconds}
    if cycle.stride or stands:
        numbers["stride"] = cycle.stride
    if cycle.leg:
        numbers["leg"] = cycle.leg
        numbers["stride_to_leg"] = cycle.stride / cycle.leg
    return numbers


def shown(numbers: dict[str, float], lengths: int) -> dict[str, Any]:
    """The numbers as they go out; `lengths` is how many decimals a length has."""
    return {name: rounded(value, DIGITS.get(name, lengths)) for name, value in numbers.items()}


def joint_entry(joint: Joint, frames: list[float]) -> dict[str, Any]:
    return {
        "name": joint.name,
        "against": "ground" if joint.kind == "ground" else joint.parent or "world",
        **shown(joint_numbers(joint, frames), 2),
    }


def contact_entry(contact: Contact, unit: str) -> dict[str, Any]:
    return {
        "planted": [
            [rounded(first, FRAME_DIGITS), rounded(last, FRAME_DIGITS)]
            for first, last in contact.planted
        ],
        **shown(contact_numbers(contact), entry_digits(unit)),
    }


def cycle_entry(cycle: Cycle, stands: bool, unit: str) -> dict[str, Any]:
    return shown(cycle_numbers(cycle, stands), entry_digits(unit))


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
        "time_s": rounds(
            [(at - report.frames[0]) / report.fps for at in report.frames], CURVE_DIGITS
        ),
    }
    if report.cycle:
        columns["phase"] = rounds(report.cycle.phase, CURVE_DIGITS)
    fine = curve_digits(report.unit)
    for joint in report.joints:
        name = column(joint.name) + ("_ground" if joint.kind == "ground" else "")
        columns[f"{name}_deg"] = rounds(joint.angle, CURVE_DIGITS)
        columns[f"{name}_deg_s"] = rounds(joint.speed, CURVE_DIGITS)
    for contact in report.contacts:
        name = column(contact.name)
        columns[f"{name}_height_{report.unit}"] = rounds(contact.height, fine)
        columns[f"{name}_slide_{report.unit}"] = rounds(contact.slide, fine)
        columns[f"{name}_planted"] = [
            int(any(first <= at <= last for first, last in contact.planted)) for at in report.frames
        ]
    rows = zip(*columns.values(), strict=True)
    return [list(columns), *(list(row) for row in rows)]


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
