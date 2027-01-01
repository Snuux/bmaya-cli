"""Which skin the joints of a face get from a bind."""

from __future__ import annotations

import body_sample
import numpy as np
import pytest
from bmaya_bridge import facejoints
from bmaya_bridge.bodyroles import Body

BODY = body_sample.roles(body_sample.body())
HEAD = BODY.roles["head"]
EYE = np.add(BODY.joints[HEAD].at, (3.0, 8.0, 8.0))


def face_of(*names: str) -> Body:
    """The body with these joints under the head, one chain of them for "jaw>chin"."""
    joints = list(BODY.joints)
    for name in names:
        over = HEAD
        for one in name.split(">"):
            joints.append(joints[0]._replace(name=one, path=one, parent=over, at=tuple(EYE)))
            over = len(joints) - 1
    return BODY._replace(joints=joints)


@pytest.mark.parametrize(
    ("names", "last"),
    [(["eye_l", "Jaw_M"], ["eye_l", "Jaw_M"]), (["jaw>chin"], ["chin"]), (["ear_l", "hair"], [])],
)
def test_the_last_joints_of_a_face_are_known(names: list[str], last: list[str]) -> None:
    body = face_of(*names)
    assert [body.joints[index].name for index in facejoints.last_of_face(body)] == last


def test_an_eye_gets_the_ball_round_it_and_not_the_skull() -> None:
    body = face_of("eye_l")
    eye = len(body.joints) - 1
    corners = np.array([[x, y, z] for x in (-1, 1) for y in (-1, 1) for z in (-1, 1)], float)
    edges = np.array(
        [(a, b) for a in range(8) for b in range(8) if (corners[a] != corners[b]).sum() == 1]
    )
    points = np.concatenate([8.0 * corners + EYE, corners + EYE, corners + EYE + 5.0])

    found = facejoints.pieces(
        body, [eye], points, np.concatenate([edges + 8 * i for i in range(3)])
    )

    assert found.keys() == {eye} and found[eye].tolist() == list(range(8, 16))
