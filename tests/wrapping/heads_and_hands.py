"""A hand with four fingers and a thumb, and a head with sockets, nose, ears and a mouth pocket.

Signed distances to mesh with `body.surface_nets`, and the known maps that change them.
Meters, Y up. The hand's fingers point up and its palm faces +Z; the head faces +Z.
"""

from __future__ import annotations

import numpy as np
from numpy.typing import NDArray

from wrapping.body import Points, Sdf, capsule, smin, smooth

# (knuckle, tip, radius); the thumb is the last one.
FINGERS = [
    ((-0.036, -0.004, 0.0), (-0.055, 0.058, 0.0), 0.0075),
    ((-0.012, 0.0, 0.0), (-0.018, 0.078, 0.0), 0.0085),
    ((0.012, 0.0, 0.0), (0.018, 0.086, 0.0), 0.0085),
    ((0.036, -0.004, 0.0), (0.054, 0.074, 0.0), 0.0085),
    ((0.05, -0.05, 0.004), (0.095, -0.005, 0.008), 0.0095),
]
WRIST = ((0.0, -0.1, 0.0), (0.0, -0.3, 0.0), 0.024)
BEND_FROM = 0.012
"""Where past the knuckle a finger starts to bend, clear of the skin between the fingers."""


def hand_sdf(p: Points) -> Points:
    d = capsule(p, *WRIST)
    for knuckle, _, _ in FINGERS[:4]:
        d = smin(d, capsule(p, (0.3 * knuckle[0], -0.09, 0.0), knuckle, 0.0125), 0.012)
    d = smin(d, capsule(p, (0.012, -0.09, 0.0), FINGERS[4][0], 0.013), 0.012)
    for knuckle, tip, radius in FINGERS:
        d = smin(d, capsule(p, knuckle, tip, radius), 0.004)
    return d


def arm_sdf(p: Points) -> Points:
    """The hand on its arm, and the arm on a torso."""
    d = smin(hand_sdf(p), capsule(p, (0.0, -0.2, 0.0), (0.0, -0.7, 0.0), 0.036), 0.03)
    return smin(d, capsule(p, (-0.06, -0.8, 0.0), (0.06, -0.8, 0.0), 0.12), 0.05)


def curl(p: Points, degrees: tuple[float, ...]) -> Points:
    """Roll every finger onto a circle toward the palm, by its own angle from root to tip."""
    away = np.stack([capsule(p, *finger) for finger in FINGERS])
    nearest = away.argmin(axis=0)
    out = p.copy()
    for i, (knuckle, tip, _) in enumerate(FINGERS):
        axis = np.asarray(tip) - np.asarray(knuckle)
        length = np.linalg.norm(axis) - BEND_FROM
        axis = axis / np.linalg.norm(axis)
        up = np.array([0.0, 0.0, 1.0]) - axis[2] * axis
        up /= np.linalg.norm(up)

        rel = p - knuckle
        along = rel @ axis - BEND_FROM
        mine = (nearest == i) & (along > 0)
        height = rel[mine] @ up
        across = rel[mine] - np.outer(along[mine] + BEND_FROM, axis) - np.outer(height, up)
        kappa = np.radians(degrees[i]) / length
        turn = kappa * along[mine]
        radius = 1.0 / kappa - height
        forward = BEND_FROM + radius * np.sin(turn)
        raised = 1.0 / kappa - radius * np.cos(turn)
        out[mine] = knuckle + across + np.outer(forward, axis) + np.outer(raised, up)
    return out


def _finger_of(p: Points) -> tuple[Points, list[Points]]:
    """The finger nearest to every point, and how far along each finger it lies past its bend."""
    nearest = np.stack([capsule(p, *finger) for finger in FINGERS]).argmin(axis=0)
    along = []
    for knuckle, tip, _ in FINGERS:
        axis = np.asarray(tip) - np.asarray(knuckle)
        along.append((p - knuckle) @ axis / np.linalg.norm(axis) - BEND_FROM)
    return nearest, along


PRESSED = 0.0185
"""How far apart the tips of two fingers pressed together are: their width and half a millimeter."""
LEAN_OVER = 0.012
"""The length of a finger, past its bend, on which it turns aside."""


def press(p: Points) -> Points:
    """Lean the four fingers together until they lie side by side, a hair apart.

    A finger turns as a whole. Moved aside along x it gets sheared, up to 1.75 at the outer ones:
    that is no pose of a hand, and a net that keeps its shape then fails for being right.
    """
    nearest, along = _finger_of(p)
    out = p.copy()
    for i, (knuckle, tip, _) in enumerate(FINGERS[:4]):
        axis = np.asarray(tip) - np.asarray(knuckle)
        length = np.linalg.norm(axis)
        axis = axis / length
        side = np.array([axis[1], -axis[0], 0.0])
        pivot = BEND_FROM + 0.5 * LEAN_OVER
        reach = (i - 1.5) * PRESSED - knuckle[0] - pivot * axis[0]
        lean = np.arcsin(reach / (length - pivot)) - np.arcsin(axis[0])

        mine = (nearest == i) & (along[i] > 0)
        rel = p[mine] - knuckle
        turning = np.minimum(along[i][mine], LEAN_OVER)
        beyond = along[i][mine] - turning
        turn = lean * turning / LEAN_OVER
        radius = LEAN_OVER / lean - rel @ side
        forward = BEND_FROM + radius * np.sin(turn) + beyond * np.cos(turn)
        across = LEAN_OVER / lean - radius * np.cos(turn) + beyond * np.sin(turn)
        out[mine] = knuckle + np.outer(forward, axis) + np.outer(across, side)
        out[mine, 2] = p[mine, 2]
    return out


def mitten_sdf(fused: tuple[int, ...]) -> Sdf:
    """The hand with the fingers `fused` (neighbours in FINGERS) grown into one lump."""

    def sdf(p: Points) -> Points:
        d = hand_sdf(p)
        for one, other in zip(fused, fused[1:]):  # noqa: B905
            for share in np.linspace(0.0, 1.0, 9)[1:-1]:
                ends = [
                    (1 - share) * np.asarray(FINGERS[one][k])
                    + share * np.asarray(FINGERS[other][k])
                    for k in (0, 1)
                ]
                radius = (1 - share) * FINGERS[one][2] + share * FINGERS[other][2]
                d = np.minimum(d, capsule(p, ends[0], ends[1], radius))
        return d

    return sdf


def between_fingers(p: Points, fused: tuple[int, ...]) -> NDArray[np.bool_]:
    """The points of the hand's skin that lie inside the lump of `mitten_sdf`."""
    return np.asarray(mitten_sdf(fused)(p) < -0.001)


MOUTH_Y = -0.045
MOUTH_HALF = 0.024
MOUTH = [(MOUTH_HALF, MOUTH_Y, 0.077), (0.0, -0.05, 0.085), (0.0, -0.04, 0.085)]
"""Its corner, the lower and the upper lip."""
FEATURES = [
    (0.0, -0.012, 0.108),
    (0.0, 0.02, 0.088),
    (0.0165, 0.022, 0.08),
    (0.05, 0.022, 0.066),
    (0.032, 0.039, 0.078),
    (0.032, 0.005, 0.078),
    (0.078, -0.018, -0.02),
    (0.088, 0.038, -0.03),
    (0.0, -0.1, 0.066),
]
"""The tip and the root of the nose, an eye all round, the ends of an ear, the chin."""


def head_sdf(p: Points, mouth: bool = True, shut: bool = False) -> Points:
    """A head with a nose, ears and a chin. Its eyes are bowls with nothing in them, or `shut` and
    smoothed over, a low mound with no edge."""
    x = np.abs(p[:, 0])
    q = np.stack([x, p[:, 1], p[:, 2]], axis=1)
    d = capsule(q, (0.0, 0.055, -0.03), (0.0, 0.05, 0.0), 0.08)
    d = smin(d, capsule(q, (0.0, -0.01, 0.02), (0.0, -0.05, 0.03), 0.055), 0.04)
    d = smin(d, capsule(q, (0.0, -0.085, 0.055), (0.012, -0.083, 0.052), 0.02), 0.03)
    d = smin(d, capsule(q, (0.0, -0.06, -0.03), (0.0, -0.4, -0.05), 0.05), 0.03)
    d = smin(d, capsule(q, (0.0, 0.02, 0.078), (0.0, -0.012, 0.097), 0.01), 0.012)
    d = smin(d, capsule(q, (0.082, 0.03, -0.03), (0.076, -0.008, -0.02), 0.01), 0.006)
    if shut:
        d = smin(d, np.linalg.norm(q - [0.032, 0.022, 0.067], axis=1) - 0.016, 0.012)
    else:
        d = np.maximum(d, 0.017 - np.linalg.norm(q - [0.032, 0.022, 0.079], axis=1))
    if mouth:
        d = np.maximum(d, -_mouth_sdf(q))
    return d


def bust_sdf(p: Points) -> Points:
    """The head on its shoulders and torso."""
    d = smin(head_sdf(p), capsule(p, (-0.18, -0.26, -0.05), (0.18, -0.26, -0.05), 0.06), 0.05)
    return smin(d, capsule(p, (0.0, -0.36, -0.04), (0.0, -0.6, -0.04), 0.13), 0.06)


def _mouth_sdf(q: Points) -> Points:
    """The pocket behind the lips and the slit that leads to it."""
    pocket = capsule(q, (0.0, MOUTH_Y, 0.045), (0.014, MOUTH_Y, 0.04), 0.014)
    slit = np.maximum(q[:, 0] - MOUTH_HALF, np.abs(q[:, 1] - MOUTH_Y) - 0.0045)
    return np.minimum(pocket, np.maximum(slit, 0.045 - q[:, 2]))


def open_mouth(p: Points, drop: float) -> Points:
    """The lower lip and the jaw go down by `drop`; the corners of the mouth stretch."""
    front = smooth((p[:, 2] + 0.03) / 0.06)
    # between the lips only air stretches; past the corners the cheek takes the whole move
    height = 0.008 + 0.06 * smooth((np.abs(p[:, 0]) - 0.012) / 0.016)
    lower = smooth((MOUTH_Y + 0.5 * height - p[:, 1]) / height)
    neck = smooth((p[:, 1] + 0.17) / 0.06)
    out = p.copy()
    out[:, 1] -= drop * front * lower * neck
    return out


def other_head(p: Points) -> Points:
    """A longer skull, a wider jaw, a bigger nose and eyes set farther apart."""
    x, y, z = p.T
    jaw = smooth((0.01 - y) / 0.05) * smooth((y + 0.15) / 0.06)
    top = smooth((y - 0.04) / 0.06)
    eyes = np.exp(-(((y - 0.022) / 0.03) ** 2) - ((z - 0.075) / 0.04) ** 2)
    nose = np.exp(-((x / 0.018) ** 2) - ((y + 0.005) / 0.025) ** 2 - ((z - 0.1) / 0.03) ** 2)
    wide = x * (1.0 + 0.25 * jaw - 0.08 * top + 0.12 * eyes)
    high = y + 0.15 * np.maximum(y - 0.05, 0.0) ** 2 / 0.05 - 0.004 * nose
    deep = z * (1.0 + 0.06 * jaw) + 0.014 * nose
    return np.stack([wide, high, deep], axis=1)
