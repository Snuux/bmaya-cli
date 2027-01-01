"""Joints of a face as a bind sees them: an eye, a jaw, a brow. They stand in the skull and have no
bone that runs on, so nothing tells which skin is theirs: the head keeps it, and a joint gets only
a piece of the mesh that is round it, an eyeball. No maya import.
"""

from __future__ import annotations

import re

import numpy as np

from bmaya_bridge import sections
from bmaya_bridge.bodyroles import Body, words

FACE = re.compile(
    r"eye|jaw|mandible|brow|cheek|nose|nostril|tongue|teeth|mouth|\bchin\b|\blips?\b|\blids?\b"
)
CENTRED = 0.5
"""How far from the middle of its piece a joint may stand, as a share of the radius of that."""
SMALL = 0.5
"""A piece of a face is no larger than this share of the way from the head joint."""


def last_of_face(body: Body) -> list[int]:
    """The joints of the face with no other joint under them."""
    head = body.roles.get("head")
    parents = [joint.parent for joint in body.joints]
    found = []
    for index, joint in enumerate(body.joints):
        over = joint.parent
        while over >= 0 and over != head:
            over = parents[over]
        if over >= 0 and index not in parents and FACE.search(words(joint.name)):
            found.append(index)
    return found


def pieces(
    body: Body, joints: list[int], points: np.ndarray, edges: np.ndarray
) -> dict[int, np.ndarray]:
    """The vertices of the separate piece of the mesh that lies round each joint; `edges` are
    pairs of vertices."""
    shell = sections.joined(edges, len(points))
    _, which, counts = np.unique(shell, return_inverse=True, return_counts=True)
    middles = np.stack([np.bincount(which, points[:, axis]) for axis in range(3)], axis=1)
    middles /= counts[:, None]
    away = np.linalg.norm(points - middles[which], axis=1)
    radii = np.bincount(which, away) / counts

    found = {}
    skull = np.array(body.joints[body.roles["head"]].at) if joints else np.zeros(3)
    for joint in joints:
        at = np.array(body.joints[joint].at)
        gaps = np.linalg.norm(middles - at, axis=1)
        round_it = gaps < CENTRED * radii
        round_it &= radii < SMALL * np.linalg.norm(at - skull)
        if round_it.any():
            nearest = np.where(round_it, gaps, np.inf).argmin()
            found[joint] = np.flatnonzero(which == nearest)
    return found
