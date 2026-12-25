"""A made-up walk as a motion report, for tests and for looking at the sheet without Maya."""

from __future__ import annotations

import math

from bmaya_bridge.motionreport import Contact, Cycle, Joint, Leg, Quat, Report, Vec, Zero

FRAMES = 32
FPS = 30.0
STRIDE = 130.0
THIGH = 42.0
SHIN = 41.0
FOOT = 16.0
STANCE = 0.6
SIDE = (1.0, 0.0, 0.0)
STILL = (0.0, 0.0, 0.0, 1.0)
BONES: dict[str, tuple[str, Vec, Vec]] = {
    "thigh": ("leg 0", (9.0, -4.0, 0.0), (0.0, -THIGH, 0.0)),
    "calf": ("leg 1", (0.0, -THIGH, 0.0), (0.0, -SHIN, 0.0)),
    "foot": ("leg 2", (0.0, -SHIN, 0.0), (0.0, -4.0, FOOT)),
    "upperarm": ("arm 0", (12.0, 0.0, 0.0), (28.0, 0.0, 0.0)),
    "lowerarm": ("arm 1", (28.0, 0.0, 0.0), (26.0, 0.0, 0.0)),
}
"""Which joint of a limb each is, the bone it hangs on and the bone after it."""


def wave(phase: float, mean: float, *terms: tuple[float, float]) -> float:
    return mean + sum(
        size * math.cos(2.0 * math.pi * ((index + 1) * phase - at))
        for index, (size, at) in enumerate(terms)
    )


def hip(phase: float) -> float:
    return wave(phase, 8.0, (20.0, 0.95), (3.0, 0.4))


def knee(phase: float) -> float:
    return wave(phase, 26.0, (18.0, 0.68), (15.0, 0.45))


def tilt(phase: float) -> float:
    return wave(phase, 12.0, (25.0, 0.62), (13.0, 0.35))


def about_side(angle: float) -> Quat:
    half = math.radians(angle) / 2.0
    return (math.sin(half), 0.0, 0.0, math.cos(half))


def joint(name: str, parent: str, kind: str, angles: list[float]) -> Joint:
    count = len(angles) - 1
    place, above, below = BONES[name.rsplit("_", 1)[0]]
    zero = Zero(STILL, STILL, STILL, above, below)
    speeds = [
        (angles[(index + 1) % count] - angles[(index - 1) % count]) * FPS / 2.0
        for index in range(count + 1)
    ]
    side = name.rsplit("_", 1)[-1]
    turns = [about_side(angle) for angle in angles]
    return Joint(name, parent, side, kind, SIDE, angles, speeds, turns, place, zero)


def leg_points(phase: float, travelled: float) -> list[tuple[float, float]]:
    def down(start: tuple[float, float], length: float, pitch: float) -> tuple[float, float]:
        turned = math.radians(pitch)
        return start[0] + length * math.sin(turned), start[1] - length * math.cos(turned)

    top = (travelled, THIGH + SHIN + 4.0)
    middle = down(top, THIGH, hip(phase))
    ankle = down(middle, SHIN, hip(phase) - knee(phase))
    toe = down(ankle, FOOT, 90.0 - tilt(phase))
    return [top, middle, ankle, toe]


def stances(count: int, landed: float = 0.0) -> list[tuple[float, float]]:
    """The frames a foot stands that lands `landed` of a stride after the start."""
    end = landed + STANCE
    if end <= 1.0:
        return [(float(round(landed * count)), float(int(end * count)))]
    return [(0.0, float(int((end - 1.0) * count))), (float(round(landed * count)), float(count))]


def walk(clip: str = "walk", knee_scale: float = 1.0, count: int = FRAMES) -> Report:
    """One stride of `count` frames that starts as the left foot lands."""
    frames = [float(index) for index in range(count + 1)]
    joints: list[Joint] = []
    contacts: list[Contact] = []
    for side, offset in (("l", 0.0), ("r", 0.5)):
        phases = [(at / count + offset) % 1.0 for at in frames]
        knees = [knee_scale * knee(phase) for phase in phases]
        joints += [
            joint(f"thigh_{side}", "pelvis", "joint", [hip(phase) for phase in phases]),
            joint(f"calf_{side}", f"thigh_{side}", "joint", knees),
            joint(f"foot_{side}", "", "ground", [tilt(phase) for phase in phases]),
        ]
        points = [
            leg_points(phase, STRIDE * at / count) for phase, at in zip(phases, frames, strict=True)
        ]
        names = [f"thigh_{side}", f"calf_{side}", f"foot_{side}", f"ball_{side}"]
        contacts.append(
            Contact(
                f"foot_{side}",
                side,
                [node[2][1] for node in points],
                stances(count) if side == "l" else stances(count, 0.5),
                STANCE,
                [1.5 * phase / STANCE if phase < STANCE else 0.0 for phase in phases],
                Leg(names, THIGH + SHIN, points),
            )
        )
    cycle = Cycle(float(count), count / FPS, STRIDE, THIGH + SHIN, [at / count for at in frames])
    issues = [
        {"type": "pop", "node": "calf_l", "frames": [21, 22], "turn": 38.5, "usual": 6.1},
        {"type": "foot_slide", "node": "foot_l", "frames": [4, 9], "slide": 1.5, "speed": 0.4},
        {"type": "loop_pose", "node": "thigh_r", "frames": [0, 32], "move": 0.9, "turn": 3.2},
    ]
    return Report(
        "walk.ma", clip, "cm", "y", FPS, frames, True, "zero", joints, contacts, cycle, issues
    )


def punch() -> Report:
    """A clip with no cycle and nothing on the ground."""
    frames = [float(index) for index in range(100, 125)]
    reach = [90.0 * math.exp(-(((at - 110.0) / 4.0) ** 2)) for at in frames]
    names = ("upperarm_r", "clavicle_r"), ("lowerarm_r", "upperarm_r")
    joints = [joint(name, parent, "joint", reach) for name, parent in names]
    return Report("fight.ma", "punch", "cm", "y", FPS, frames, False, "zero", joints, [], None, [])
