"""Bodies and hands read from their shape: which end is which, and how sure."""

from __future__ import annotations

import numpy as np
import pytest
import scipy.sparse as sp
from bmaya_bridge.wrapping.landmarks import Reading, hints, match
from bmaya_bridge.wrapping.limbs import BANDS, Graph, tips
from bmaya_bridge.wrapping.mesh import Mesh, Points
from bmaya_bridge.wrapping.points import CHECK_BELOW
from scipy.spatial.transform import Rotation

from wrapping.body import BODY_HIGH, BODY_LOW, body_sdf, quads_to_mesh, surface_nets
from wrapping.heads_and_hands import FINGERS, curl, hand_sdf, head_sdf, mitten_sdf
from wrapping.stand_shapes import HAND, body_pose

HAND_LOW, HAND_HIGH = (np.array(corner) for corner in HAND)
NAMES = ("little", "ring", "middle", "index", "thumb")
TURN = Rotation.from_euler("xyz", (50.0, -70.0, 130.0), degrees=True).as_matrix()


def hand(cell: float = 0.004, sdf: object = hand_sdf) -> tuple[Points, Mesh]:
    points, quads = surface_nets(sdf, cell, HAND_LOW, HAND_HIGH)
    return points, quads_to_mesh(points, quads)


def fingertips() -> Points:
    """Where the fingers of the built hand end, in the order of NAMES."""
    ends = []
    for knuckle, tip, radius in FINGERS:
        axis = np.asarray(tip) - np.asarray(knuckle)
        ends.append(np.asarray(tip) + radius * axis / np.linalg.norm(axis))
    return np.array(ends)


def test_tips_are_the_peaks_that_stand_out() -> None:
    height = np.array([0.0, 5.0, 4.6, 5.2, 1.0, 9.0, 0.5])
    rows = np.arange(6)
    links = sp.coo_matrix((np.ones(6), (rows, rows + 1)), shape=(7, 7))
    links = (links + links.T).tocsr()
    flat = np.zeros((7, 3))
    graph = Graph(flat, np.arange(7), links, np.ones(7), np.arange(7), np.zeros(7, dtype=bool))

    found = tips(graph, height, least=2.0)

    assert [tip.node for tip in found] == [5, 3]
    assert found[1].saddle == 4
    assert found[1].drop == pytest.approx(4.2)


@pytest.mark.parametrize("mirrored", [False, True])
def test_a_hand_alone_names_its_fingers_from_the_thumb(mirrored: bool) -> None:
    points, mesh = hand()
    side = np.array([-1.0, 1.0, 1.0]) if mirrored else np.ones(3)
    triangles = mesh.triangles[:, ::-1] if mirrored else mesh.triangles
    turned = Mesh.of((points * side) @ TURN.T, triangles)

    found = Reading(turned).hands

    hand_length = 0.19
    for name, end in zip(NAMES, fingertips()):  # noqa: B905
        place = found.places[f"{name}_tip"]
        off = np.linalg.norm(turned.points[place.vertex] - (end * side) @ TURN.T)
        assert off < 0.03 * hand_length, name
        assert place.sure >= CHECK_BELOW, name
    assert found.places["wrist_thumb"].sure < CHECK_BELOW


def test_a_body_tells_left_from_right_whatever_the_axes() -> None:
    points, quads = surface_nets(body_sdf, 0.02, BODY_LOW, BODY_HIGH)
    turned = quads_to_mesh(points @ TURN.T, quads)

    found = Reading(turned).body

    at = {name: turned.points[place.vertex] @ TURN for name, place in found.places.items()}
    assert at["crown"][1] > 1.7
    assert at["toe_l"][0] > 0 > at["toe_r"][0]
    assert at["wrist_l"][0] > 0.4 and at["wrist_r"][0] < -0.4
    assert at["toe_l"][2] > at["heel_l"][2]
    assert at["knee_l"][1] > at["ankle_l"][1] > at["toe_l"][1]
    assert found.places["crown"].sure >= CHECK_BELOW


def test_an_arm_in_another_pose_has_its_places_on_the_same_side() -> None:
    """The arms of the target hang lower and turn about the shoulder: the outer side of an arm
    goes onto the outer side, and the two ends of a wrist lie across from each other."""
    case = body_pose()
    read, other = Reading(case.base), Reading(case.target)
    pairs = match(read, other, "body").pairs
    figure = other.figure
    assert figure is not None
    for side, arm in zip("lr", figure.arms, strict=True):
        for joint, band in (("wrist", arm.narrow), ("elbow", arm.joint), ("shoulder", BANDS - 1)):
            pair = pairs[f"{joint}_{side}"]
            middles = arm.cut.middles
            along = middles[max(band - 4, 0)] - middles[min(band + 4, BANDS - 1)]
            along /= np.linalg.norm(along)
            aside = [
                at - middles[band] - ((at - middles[band]) @ along) * along
                for at in (pair.target, case.answer[pair.base])
            ]
            cosine = aside[0] @ aside[1] / np.prod(np.linalg.norm(aside, axis=1))
            assert np.degrees(np.arccos(cosine)) < 20.0, f"{joint}_{side}"

    for hand in read.hands.hands.values():
        first, second = read.normals[hand.at(hand.wrist)]
        assert first @ second < -0.5, "both ends of the wrist lie on one side of it"


def test_a_head_reads_as_neither() -> None:
    points, quads = surface_nets(head_sdf, 0.01, np.full(3, -0.2), np.full(3, 0.2))
    reading = Reading(quads_to_mesh(points, quads))

    for kind in ("body", "hands"):
        with pytest.raises(ValueError, match="does not read|reads neither"):
            reading.find(kind)


def test_fingers_grown_together_are_named_and_pull_nothing() -> None:
    points, base = hand()
    _, target = hand(0.003, mitten_sdf((0, 1, 2, 3)))

    found = match(Reading(base), Reading(target), "hands")

    assert found.fused == ["index", "middle", "ring", "little"]
    assert [name for name in found.pairs if "_tip" in name] == ["thumb_tip"]
    assert 0 < len(found.between) < 0.3 * len(points)
    inside = mitten_sdf((0, 1, 2, 3))(points[found.between]) < -0.0005
    assert inside.mean() > 0.9
    webs = [Reading(base).find("hands").places[f"{name}_web"].vertex for name in NAMES[1:4]]
    assert np.isin(webs, found.between).all()
    assert np.isin(np.flatnonzero(points[:, 1] > 0.025), found.lumped).all()
    assert not np.isin(np.flatnonzero(points[:, 0] > 0.07), found.lumped).any()


def test_a_curled_finger_keeps_its_name() -> None:
    points, base = hand()
    fine, quads = surface_nets(hand_sdf, 0.003, HAND_LOW, HAND_HIGH)
    bent = (95.0, 100.0, 90.0, 1.0, 60.0)
    target = quads_to_mesh(curl(fine, bent), quads)

    found = match(Reading(base), Reading(target), "hands")

    ends, moved = curl(fingertips(), bent), curl(points, bent)
    for name, end in zip(NAMES, ends):  # noqa: B905
        pair = found.pairs[f"{name}_tip"]
        assert np.linalg.norm(pair.target - end) < 0.035 * 0.19, name
        assert np.linalg.norm(pair.target - moved[pair.base]) < 0.022 * 0.19, name


def test_only_a_hand_alone_leads_a_wrap_without_points() -> None:
    points, quads = surface_nets(body_sdf, 0.02, BODY_LOW, BODY_HIGH)
    body = quads_to_mesh(points, quads)
    _, base = hand()
    fine, quads = surface_nets(hand_sdf, 0.003, HAND_LOW, HAND_HIGH)
    target = quads_to_mesh(curl(fine, (30.0, 30.0, 30.0, 30.0, 20.0)), quads)

    assert hints(body, body).marks is None
    assert hints(base, body).marks is None
    led = hints(base, target)

    assert led.marks is not None and len(led.marks) == len(led.names) == 9
    assert not [name for name in led.names if name.startswith("wrist")]
