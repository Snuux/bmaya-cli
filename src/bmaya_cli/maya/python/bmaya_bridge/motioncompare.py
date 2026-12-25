"""A clip against the clips named as its samples: what `bmaya motion --against` says and draws.
Pure Python: no maya import.

A sample is read at the frames of the clip: a cycle at the same phase, anything else as long
after its start. On the clip's own skeleton its angles are counted from the clip's rest pose, so
a pose that is off all the time shows; on another skeleton 0 means another pose, so the means
are lined up. With several samples the clip is held against the range they leave between them.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Hashable, Iterable
from statistics import fmean, median
from typing import Any, NamedTuple, TypeVar

from bmaya_bridge.errors import BridgeError
from bmaya_bridge.jointmotion import flexed, rotate, speeds, steady, tilt_of, times, unescaped
from bmaya_bridge.motioncheck import Setup, conjugate, index_runs, multiply, turn
from bmaya_bridge.motionreport import (
    CURVE_DIGITS,
    FRAME_DIGITS,
    Contact,
    Joint,
    Report,
    contact_numbers,
    cycle_numbers,
    joint_entry,
    joint_numbers,
    shown,
)
from bmaya_bridge.skeleton import CM_PER_UNIT, Vec, length, length_digits, listing, rounded, sub

LIMIT = 20
NAMED = 5
SAME_BONE = 0.02
"""How far apart, as a share of their length, two bones of one skeleton can be."""
SAME_TURN = 0.01
MOMENT = 1e-6
FIRST_FRAME = "first frame"
PARTS = 8
"""In how many steps a frame is tried when cycles are lined up by a landing."""
DOUBT = 2.0
"""How many times closer a place beside the landing has to bring the curves to be taken: then it
is one motion at another speed, whose landing was told a part of a frame off."""
SLACK = {
    "min": (1.0, 0.0),
    "max": (1.0, 0.0),
    "peak_speed": (5.0, 0.05),
    "share": (0.03, 0.0),
    "slide": (0.0, 0.1),
    "frames": (0.0, 0.02),
    "seconds": (0.0, 0.02),
    "stride": (0.0, 0.02),
    "stride_to_leg": (0.0, 0.02),
}
"""How far a number can be past the samples and still count as theirs: in its own unit, and as a
share of theirs. The larger of the two holds."""

T = TypeVar("T")


class Sample(NamedTuple):
    name: str
    report: Report


class Timing(NamedTuple):
    """`places` holds per frame of the clip, as far as the sample lasts, the frames of the sample
    that go with it: one, or in a cycle of another number of strides one in each of them, and
    their mean counts."""

    lined_up: str
    places: list[list[float]]


class Band(NamedTuple):
    """The lowest, the middle and the highest of the samples at each frame of the clip, up to the
    end of the longest."""

    low: list[float]
    middle: list[float]
    high: list[float]


class Aligned(NamedTuple):
    """How one sample was laid over the clip. `joints` and `contacts` go with those of the clip,
    None for one without a pair; `shifts` say what was added to the angles on another skeleton."""

    sample: Sample
    same_skeleton: bool
    timing: Timing
    joints: list[Joint | None]
    shifts: list[float]
    contacts: list[Contact | None]
    unpaired: list[str]
    unused: list[str]


class JointMatch(NamedTuple):
    """A joint of the clip with its pairs. `shifts` holds None for a sample that has no pair or
    was not shifted."""

    joint: Joint
    numbers: list[dict[str, float]]
    names: list[str]
    shifts: list[float | None]
    angle: Band
    speed: Band


class ContactMatch(NamedTuple):
    """A contact of the clip with its pairs; `planted` lists the frames of the clip at which it
    stands in at least half of the samples, `lengths` is how many decimals its lengths have."""

    contact: Contact
    numbers: list[dict[str, float]]
    lengths: int
    planted: list[tuple[float, float]]


class Comparison(NamedTuple):
    """`joints` and `contacts` go with those of the clip, None for one no sample has."""

    aligned: list[Aligned]
    joints: list[JointMatch | None]
    contacts: list[ContactMatch | None]

    @property
    def names(self) -> list[str]:
        return [aligned.sample.name for aligned in self.aligned]


def compare(report: Report, samples: list[Sample]) -> Comparison:
    aligned = [align(report, sample) for sample in samples]
    joints = [match_joint(report, aligned, index) for index in range(len(report.joints))]
    contacts = [match_contact(report, aligned, index) for index in range(len(report.contacts))]
    return Comparison(aligned, joints, contacts)


def in_order(compared: Comparison, order: list[int]) -> Comparison:
    """The comparison for a clip whose joints were put in another order."""
    aligned = [
        each._replace(
            joints=[each.joints[index] for index in order],
            shifts=[each.shifts[index] for index in order],
        )
        for each in compared.aligned
    ]
    return compared._replace(aligned=aligned, joints=[compared.joints[index] for index in order])


def align(report: Report, sample: Sample) -> Aligned:
    other = sample.report
    if report.loop != other.loop:
        with_loop, without = (
            ("This clip", sample.name) if report.loop else (sample.name, "this one")
        )
        raise BridgeError(
            f"{with_loop} was measured with --loop and {without} without it.",
            hint="Measure both the same way: save the sample again with the --loop of this call.",
        )
    found = paired(report.joints, other.joints, [joint_name, bare_joint, joint_place])
    if not any(found):
        theirs = ", ".join(joint.name for joint in other.joints[:NAMED]) or "none"
        raise BridgeError(
            f"No joint measured here has a pair in {sample.name}.",
            hint=f"Its joints: {theirs}. Measure the same ones in both: --contacts for the legs, "
            "or --joints A,B.",
        )
    contacts = paired(
        report.contacts,
        other.contacts,
        [lambda c: c.name, lambda c: bare(c.name), lambda c: c.side],
    )

    how = skeleton_of(report, other, found)
    joints = found
    if how:
        joints = [
            recounted(joint, pair, other, how) if pair else None
            for joint, pair in zip(report.joints, found, strict=True)
        ]
    fits = [
        (fit(report, other, joints, timing, bool(how)), doubt)
        for timing, doubt in timings(report, other, contacts)
    ]
    (timing, shifts, _), _ = min(fits, key=lambda entry: entry[0][2] * entry[1])

    names = [*report.joints, *report.contacts]
    taken = {id(pair) for pair in [*found, *contacts] if pair}
    return Aligned(
        sample,
        bool(how),
        timing,
        [moved(joint, by) if joint else None for joint, by in zip(joints, shifts, strict=True)],
        shifts,
        contacts,
        unique_names(
            item for item, pair in zip(names, [*found, *contacts], strict=True) if not pair
        ),
        unique_names(item for item in [*other.joints, *other.contacts] if id(item) not in taken),
    )


def unique_names(items: Iterable[Joint | Contact]) -> list[str]:
    return list(dict.fromkeys(item.name for item in items))


def bare(name: str) -> str:
    """A name without its group and its namespace, as it was before an FBX escaped it."""
    return unescaped(name.rsplit("|", 1)[-1].rsplit(":", 1)[-1])


def joint_name(joint: Joint) -> Hashable:
    return joint.kind, joint.name


def bare_joint(joint: Joint) -> Hashable:
    return joint.kind, bare(joint.name)


def joint_place(joint: Joint) -> Hashable:
    return (joint.kind, joint.side, joint.place) if joint.place else None


def paired(ours: list[T], theirs: list[T], keys: list[Callable[[T], Hashable]]) -> list[T | None]:
    """The one of theirs that goes with each of ours: by the first key both have only once."""
    found: list[T | None] = [None] * len(ours)
    free = list(theirs)
    for key in keys:
        here = Counter(key(item) for item, pair in zip(ours, found, strict=True) if pair is None)
        there = Counter(key(item) for item in free)
        by_key = {key(item): item for item in free}
        for index, item in enumerate(ours):
            value = key(item)
            if found[index] is None and value and here[value] == there[value] == 1:
                found[index] = by_key[value]
        free = [item for item in free if not any(item is pair for pair in found)]
    return found


def skeleton_of(report: Report, other: Report, pairs: list[Joint | None]) -> str:
    """What shows that the sample is on the clip's own skeleton, "" when it is on another:
    "rest" for the same rest pose, whatever way the joints are oriented, "bones" for the same
    bones in the axes of the same joints, whatever pose they rest in. A built rest pose comes
    from the clip, so there only the bones tell."""
    both = [(a, b) for a, b in zip(report.joints, pairs, strict=True) if b]
    in_axes = []
    at_rest = []
    for ours, theirs in both:
        ends = (
            (ours.zero.above, theirs.zero.above, ours.zero.parent, theirs.zero.parent),
            (ours.zero.below, theirs.zero.below, ours.zero.own, theirs.zero.own),
        )
        for here, there, held, their_held in ends:
            if here is not None and there is not None:
                in_axes.append((here, there))
                at_rest.append((rotate(held, here), rotate(their_held, there)))

    if report.up != other.up:
        return ""
    if not in_axes:
        named_alike = all(bare(ours.name) == bare(theirs.name) for ours, theirs in both)
        return "bones" if named_alike else ""
    if "built" not in (report.rest, other.rest) and same_bones(at_rest):
        return "rest"
    return "bones" if same_bones(in_axes) else ""


def same_bones(pairs: list[tuple[Vec, Vec]]) -> bool:
    """Whether the bones point the same way and are as long, but for the size of the whole."""
    ours = sum(length(here) for here, _ in pairs)
    theirs = sum(length(there) for _, there in pairs)
    if not ours or not theirs:
        return ours == theirs
    scale = theirs / ours
    return all(
        length(sub(times(here, scale), there))
        <= SAME_BONE * max(scale * length(here), length(there)) + MOMENT
        for here, there in pairs
    )


def recounted(joint: Joint, pair: Joint, other: Report, how: str) -> Joint:
    """The sample's joint with its angle counted as the clip's is: from the same rest pose and
    about the same axis."""
    ours, theirs = joint.zero, pair.zero
    turns = pair.turn
    same_pose = how == "rest" or (
        turn(ours.own, theirs.own) < SAME_TURN and turn(ours.parent, theirs.parent) < SAME_TURN
    )
    if same_pose and length(sub(joint.axis, pair.axis)) < SAME_BONE * SAME_TURN:
        return pair
    if not same_pose:
        onto_own = multiply(theirs.own, conjugate(ours.own))
        turns = [multiply(spin, onto_own) for spin in turns]
        up = 2 if other.up == "z" else 1
        if joint.kind == "ground":
            turns = [tilt_of(spin, up) for spin in turns]
        else:
            onto_parent = multiply(ours.parent, conjugate(theirs.parent))
            turns = [multiply(onto_parent, spin) for spin in turns]

    turns = steady(turns)
    angles = flexed(turns, joint.axis, ours.hung)
    setup = Setup(other.frames, [(0, len(other.frames) - 1)], 1.0, 1.0, 1, other.fps)
    swing = [round(value, CURVE_DIGITS) for value in speeds(angles, setup, other.loop)]
    return pair._replace(
        axis=joint.axis,
        angle=[round(value, CURVE_DIGITS) for value in angles],
        speed=swing,
        turn=turns,
        zero=ours,
    )


def moved(joint: Joint, by: float) -> Joint:
    if not by:
        return joint
    return joint._replace(angle=[round(value + by, CURVE_DIGITS) for value in joint.angle])


def timings(
    report: Report, other: Report, contacts: list[Contact | None]
) -> list[tuple[Timing, float]]:
    """How the sample can go with the clip, and by what its distance counts more. Cycles go by
    the phase, from the landing of the first contact both have. Those of one length may be one
    clip before and after a change, which can move a landing by a frame, so they may go frame by
    frame too. In others a landing is known to within a frame, so places up to a frame away are
    tried as well."""
    if report.cycle is None or other.cycle is None:
        return [(Timing(FIRST_FRAME, by_seconds(report, other)), 1.0)]

    found = []
    as_long = abs(seconds(report) - seconds(other)) < MOMENT
    landed = common_landing(report, other, contacts)
    if landed is None or as_long:
        found.append((Timing(FIRST_FRAME, by_phase(report, other, 0.0)), 1.0))
    if landed:
        name, ours, theirs = landed
        ahead = theirs / other.cycle.frames - ours / report.cycle.frames
        frame = max(
            (each.frames[1] - each.frames[0]) / each.cycle.frames for each in (report, other)
        )
        parts = [0] if as_long else sorted(range(-PARTS, PARTS + 1), key=abs)
        found += [
            (
                Timing(f"{name} lands", by_phase(report, other, ahead + frame * part / PARTS)),
                DOUBT if part else 1.0,
            )
            for part in parts
        ]
    return found


def seconds(report: Report) -> float:
    return (report.frames[-1] - report.frames[0]) / report.fps


def by_seconds(report: Report, other: Report) -> list[list[float]]:
    rate = other.fps / report.fps
    places = [other.frames[0] + (at - report.frames[0]) * rate for at in report.frames]
    last = other.frames[-1]
    return [[min(place, last)] for place in places if place <= last + MOMENT]


def by_phase(report: Report, other: Report, ahead: float) -> list[list[float]]:
    """`ahead` says how many strides after its start the sample is where the clip starts."""
    assert report.cycle and other.cycle
    gone = [(at - report.frames[0]) / report.cycle.frames + ahead for at in report.frames]
    count, own_count = (
        round((each.frames[-1] - each.frames[0]) / each.cycle.frames) for each in (other, report)
    )
    if count == own_count:
        strides = [[around(at, count)] for at in gone]
    else:
        strides = [[around(at, 1) + stride for stride in range(count)] for at in gone]
    return [[other.frames[0] + at * other.cycle.frames for at in places] for places in strides]


def around(at: float, count: int) -> float:
    """A place in strides within the `count` there are; the end is not the start again."""
    return min(max(at, 0.0), count) if -MOMENT <= at <= count + MOMENT else at % count


def common_landing(
    report: Report, other: Report, contacts: list[Contact | None]
) -> tuple[str, float, float] | None:
    """The first contact that lands in both, and how long after the start it does in each."""
    for contact, pair in zip(report.contacts, contacts, strict=True):
        if pair is None:
            continue
        ours, theirs = landing(report, contact), landing(other, pair)
        if ours is not None and theirs is not None:
            return contact.name, ours, theirs
    return None


def landing(report: Report, contact: Contact) -> float | None:
    """When the contact first lands in a cycle, in frames from its start. One that stands at both
    ends of the clip goes on through the seam and lands later."""
    stances = contact.planted
    first, last = report.frames[0], report.frames[-1]
    if stances and stances[0][0] == first and stances[-1][1] == last:
        stances = stances[1:]
    return stances[0][0] - first if stances else None


def read(values: list[float], frames: list[float], timing: Timing) -> list[float]:
    """The sample's values at the frames of the clip."""
    step = frames[1] - frames[0]

    def value_at(place: float) -> float:
        at = (place - frames[0]) / step
        index = min(int(at + MOMENT), len(frames) - 2)
        share = at - index
        return values[index] + share * (values[index + 1] - values[index])

    return [fmean(value_at(place) for place in places) for places in timing.places]


def fit(
    report: Report, other: Report, joints: list[Joint | None], timing: Timing, same_skeleton: bool
) -> tuple[Timing, list[float], float]:
    """The timing, what to add to the angles of each joint, and how far they are from the clip
    then on average. On one skeleton only whole turns are added: they change no pose."""
    shifts = []
    off = []
    for joint, pair in zip(report.joints, joints, strict=True):
        if pair is None:
            shifts.append(0.0)
            continue
        theirs = read(pair.angle, other.frames, timing)
        gaps = [ours - value for ours, value in zip(joint.angle, theirs, strict=False)]
        by = fmean(gaps[:-1] if report.cycle else gaps)
        if same_skeleton:
            by = 360.0 * round(by / 360.0)
        shifts.append(by)
        off.append(fmean(abs(gap - by) for gap in gaps))
    return timing, shifts, fmean(off)


def band(curves: list[list[float]]) -> Band:
    columns = [
        [curve[index] for curve in curves if index < len(curve)]
        for index in range(max(len(curve) for curve in curves))
    ]
    return Band(
        [min(column) for column in columns],
        [median(column) for column in columns],
        [max(column) for column in columns],
    )


def match_joint(report: Report, aligned: list[Aligned], index: int) -> JointMatch | None:
    pairs = [(each, each.joints[index]) for each in aligned]
    known = [(each, joint) for each, joint in pairs if joint]
    if not known:
        return None
    return JointMatch(
        report.joints[index],
        [joint_numbers(joint, each.sample.report.frames) for each, joint in known],
        [joint.name if joint else "" for _, joint in pairs],
        [None if each.same_skeleton or not joint else each.shifts[index] for each, joint in pairs],
        band([read(joint.angle, each.sample.report.frames, each.timing) for each, joint in known]),
        band([read(joint.speed, each.sample.report.frames, each.timing) for each, joint in known]),
    )


def match_contact(report: Report, aligned: list[Aligned], index: int) -> ContactMatch | None:
    known = [(each, each.contacts[index]) for each in aligned if each.contacts[index]]
    if not known:
        return None

    def stands(contact: Contact, at: float) -> bool:
        return any(first - MOMENT <= at <= last + MOMENT for first, last in contact.planted)

    down: list[list[bool]] = [[] for _ in report.frames]
    for each, contact in known:
        for found, places in zip(down, each.timing.places, strict=False):
            found += [stands(contact, place) for place in places]
    standing = [at for at, found in enumerate(down) if found and 2 * sum(found) >= len(found)]
    frames = report.frames
    return ContactMatch(
        report.contacts[index],
        [contact_numbers(contact) for _, contact in known],
        length_digits(CM_PER_UNIT[report.unit]),
        [(frames[run[0]], frames[run[-1]]) for run in index_runs(standing)],
    )


def against(
    own: dict[str, float], samples: list[dict[str, float]], alone: bool, lengths: int = 2
) -> dict[str, Any]:
    """The numbers of the samples beside those of the clip: one of a sample that is `alone`,
    else the lowest and the highest, and the names of those the clip is out of."""
    lowest = {}
    highest = {}
    outside = []
    for name, (least, share) in SLACK.items():
        values = [numbers[name] for numbers in samples if name in numbers]
        if name not in own or not values:
            continue
        low, high = lowest[name], highest[name] = min(values), max(values)
        room = max(least, share * max(abs(low), abs(high)))
        if not low - room <= own[name] <= high + room:
            outside.append(name)
    ranges = shown(lowest, lengths)
    if not alone:
        ranges = {name: [low, shown(highest, lengths)[name]] for name, low in ranges.items()}
    return {"sample": ranges, **({"outside": outside} if outside else {})}


def departures(values: list[float], samples: Band) -> list[float]:
    """Per frame how far the clip is above the samples, or below them when negative; 0 between
    the lowest and the highest."""
    found = []
    for value, low, high in zip(values, samples.low, samples.high, strict=False):
        found.append(max(value - high, 0.0) or min(value - low, 0.0))
    return found


def joint_against(match: JointMatch, frames: list[float], alone: bool) -> dict[str, Any]:
    """Where the angle of a joint is furthest from the samples, by how much it is off on average,
    and the numbers of the samples."""
    joint = match.joint
    own = joint_entry(joint, frames)
    off = departures(joint.angle, match.angle)
    worst = max(range(len(off)), key=lambda index: abs(off[index]))
    entry = {"name": own["name"], "against": own["against"], "off": rounded(off[worst], 1)}
    if entry["off"]:
        entry["at"] = rounded(frames[worst], FRAME_DIGITS)
    entry["mean"] = rounded(fmean(abs(value) for value in off), 1)

    names = [name for name in match.names if name]
    if any(bare(name) != bare(joint.name) for name in names):
        entry["pair"] = names[0] if alone else match.names
    if any(shift is not None for shift in match.shifts):
        shifts = [None if shift is None else rounded(shift, 1) for shift in match.shifts]
        entry["shift"] = shifts[0] if alone else shifts
    return {**entry, **against(joint_numbers(joint, frames), match.numbers, alone)}


def contact_against(match: ContactMatch, alone: bool) -> dict[str, Any]:
    entry = against(contact_numbers(match.contact), match.numbers, alone, match.lengths)
    entry["sample"]["planted"] = [
        [rounded(first, FRAME_DIGITS), rounded(last, FRAME_DIGITS)] for first, last in match.planted
    ]
    return entry


def cycle_against(report: Report, compared: Comparison) -> dict[str, Any]:
    assert report.cycle
    others = [aligned.sample.report for aligned in compared.aligned]
    samples = [cycle_numbers(other.cycle, bool(other.contacts)) for other in others if other.cycle]
    own = cycle_numbers(report.cycle, bool(report.contacts))
    digits = length_digits(CM_PER_UNIT[report.unit])
    return against(own, samples, len(compared.aligned) == 1, digits)


def sample_entry(aligned: Aligned, report: Report) -> dict[str, Any]:
    name, other = aligned.sample
    entry: dict[str, Any] = {"name": name}
    if other.clip and other.clip != name:
        entry["clip"] = other.clip
    entry["range"] = [rounded(at, FRAME_DIGITS) for at in (other.frames[0], other.frames[-1])]
    entry["skeleton"] = "same" if aligned.same_skeleton else "other"
    entry["lined_up"] = aligned.timing.lined_up
    lasts = len(aligned.timing.places)
    if lasts < len(report.frames):
        entry["to"] = rounded(report.frames[lasts - 1], FRAME_DIGITS)
    if aligned.unpaired:
        entry["no_pair"] = listing(aligned.unpaired, LIMIT)
    if aligned.unused:
        entry["not_here"] = listing(aligned.unused, LIMIT)
    return entry


def summary(report: Report, compared: Comparison) -> dict[str, Any]:
    """What the reply says: the samples and how each was laid over the clip, the joints from the
    one that is furthest off, the contacts by name and the cycle."""
    alone = len(compared.aligned) == 1
    entries = [
        joint_against(match, report.frames, alone) for match in compared.joints if match is not None
    ]
    entries.sort(key=lambda entry: -abs(entry["off"]))
    out: dict[str, Any] = {
        "samples": [sample_entry(aligned, report) for aligned in compared.aligned],
        "joints": listing(entries, LIMIT),
    }
    contacts = {
        match.contact.name: contact_against(match, alone) for match in compared.contacts if match
    }
    if contacts:
        out["contacts"] = contacts
    if report.cycle:
        out["cycle"] = cycle_against(report, compared)
    return out
