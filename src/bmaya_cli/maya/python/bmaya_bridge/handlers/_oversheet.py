"""The sheet of `bmaya skin SHIRT --bend --over BODY -o`: the body in light clay with its clothes
in dark, whole and close by, in the poses where it comes through them the deepest."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, NamedTuple

import numpy as np
from maya import cmds

from bmaya_bridge import bendview, bodyposes, surfacegap
from bmaya_bridge.handlers import _gapsheet
from bmaya_bridge.handlers._common import unit_per_cm
from bmaya_bridge.handlers._heat import Painted

if TYPE_CHECKING:
    from bmaya_bridge.bodyroles import Body
    from bmaya_bridge.skinning.through import Clothes, Pose

DRAWN = 4
CLOTH = 0.55
"""How light the cloth is beside the skin."""
TILTS = (0.0, 30.0, -30.0, 60.0)
SPOTS = 40


class Spot(NamedTuple):
    """The deepest vertices of the body at one of its places, in the pose where they are deepest."""

    place: str
    pose: str
    depth: float
    verts: np.ndarray


class Posed(NamedTuple):
    skin: np.ndarray
    cloth: np.ndarray
    found: Pose


def deepness(clothes: Clothes, posed: Posed) -> np.ndarray:
    """How deep the clothes are under each vertex of the body where somebody can see it."""
    out = np.zeros(len(posed.skin))
    skin, cloth = posed.found
    np.maximum.at(out, skin.verts[~skin.hidden], skin.depths[~skin.hidden])
    np.maximum.at(out, clothes.skin_by(cloth.verts[~cloth.hidden]), cloth.depths[~cloth.hidden])
    return out


def best_eye(body: Body, meshes: list[Painted], verts: np.ndarray) -> bendview.Eye:
    """The eye that looks straight at most of what came through and has nothing before it."""
    skin = surfacegap.Mesh(*meshes[0][:2])
    points, normals = skin.points[verts], surfacegap.point_normals(skin)[verts]
    every = _gapsheet.joined(meshes)

    def worth(eye: bendview.Eye) -> float:
        straight = float((normals @ eye.toward).clip(0.0).mean())
        return straight and straight * surfacegap.seen_from(eye.toward, every, points)

    return max(bendview.eyes_round(body, TILTS), key=worth)


def draw(
    body: Body, clothes: Clothes, poses: dict[str, Posed], spots: list[Spot], longest: int
) -> dict[str, Any]:
    """A column per place; with nothing through, the poses that ask most of a skin."""
    unit = cmds.currentUnit(query=True, linear=True)
    largest = max((spot.depth for spot in spots), default=0.0)

    def dressed(pose: str) -> list[Painted]:
        posed = poses[pose]
        shares = deepness(clothes, posed) / largest if largest else None
        return [
            Painted(posed.skin, clothes.body.triangles, shares),
            Painted(posed.cloth, clothes.whole - len(posed.skin), None, CLOTH),
        ]

    figures, close = [], []
    for number, spot in enumerate(spots[:DRAWN], start=1):
        meshes = dressed(spot.pose)
        whole = _gapsheet.box_of(meshes)
        points = meshes[0].points[spot.verts[:SPOTS]]
        box = _gapsheet.box_around(points, 0.0, whole)
        eye = best_eye(body, meshes, spot.verts[:SPOTS])
        rings = [_gapsheet.Ring(points[0], str(number))]
        title = f"{number}  {spot.place}, {bodyposes.with_degrees(spot.pose)}"
        depth = f"{_gapsheet.short(spot.depth * unit_per_cm())} {unit} through"
        figures.append(_gapsheet.Picture(meshes, whole, eye, title, depth, rings))
        close.append(_gapsheet.Picture(meshes, box, eye, f"{number}  close by", "", []))
    if not spots:
        for pose in [pose for pose in bodyposes.DEEPEST if pose in poses][:DRAWN]:
            meshes = dressed(pose)
            whole = _gapsheet.box_of(meshes)
            title = bodyposes.with_degrees(pose)
            figures.append(
                _gapsheet.Picture(meshes, whole, "front", title, "nothing comes through", [])
            )
    legend = _gapsheet.heat_legend(largest * unit_per_cm(), "skin")
    return _gapsheet.draw("over", [*figures, *close], len(figures), longest, legend)
