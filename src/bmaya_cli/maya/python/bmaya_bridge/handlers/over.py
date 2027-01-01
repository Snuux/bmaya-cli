"""`bmaya skin SHIRT --bend --over BODY`: where the body comes through its clothes in the
extreme poses. The math is in `bmaya_bridge.skinning.through`."""

from __future__ import annotations

import time
from typing import TYPE_CHECKING, Any, NamedTuple

import maya.api.OpenMaya as om
import numpy as np
from maya import cmds

from bmaya_bridge import bendcheck, bodyposes, bodyroles
from bmaya_bridge.errors import BridgeError
from bmaya_bridge.handlers import _bend, _keep, _oversheet, _scipy, _shapenodes
from bmaya_bridge.handlers._common import (
    bool_param,
    cm_per_unit,
    dag_path,
    display_name,
    int_param,
    listing,
    rnd,
    text_param,
)
from bmaya_bridge.handlers._dress import mesh_of
from bmaya_bridge.handlers._skin import influence_names
from bmaya_bridge.handlers.mesh import transform_of
from bmaya_bridge.handlers.skin import skinned_mesh

if TYPE_CHECKING:
    from bmaya_bridge.skinning.through import Clothes, Pose

WORST_SHOWN = 5
VERTS_SHOWN = 10
SHALLOW = 0.005
"""Pushing the cloth out by up to this share of the body's size still looks like the same cloth."""


class Came(NamedTuple):
    """What came through at one place of the body in one pose, the deepest vertices first."""

    place: str
    pose: str
    depth: float
    body: list[int]
    cloth: list[int]


def check_clothes(params: dict[str, Any]) -> dict[str, Any]:
    started = time.perf_counter()
    limit = int_param(params, "limit", WORST_SHOWN, 1, 1000)
    shape, cluster = skinned_mesh(text_param(params, "name"))
    body_shape, body_cluster = skinned_mesh(text_param(params, "over"))
    name, over = (display_name(transform_of(path)) for path in (shape, body_shape))
    if shape == body_shape:
        raise BridgeError(
            "--over names the body under the clothes, not the clothes themselves.",
            hint=f"bmaya skin SHIRT --bend --over {over}",
        )
    if not set(influence_names(cluster)) & set(influence_names(body_cluster)):
        raise BridgeError(
            f"'{name}' and '{over}' share no joint, so the poses of the one do not move the other.",
            hint=f"`bmaya skin {name} --copy-from {over}` puts the clothes on the body's joints.",
        )
    _scipy.load(("skinning.through",), "bmaya skin --bend --over")
    from bmaya_bridge.skinning.through import Clothes

    rig = _bend.read_rig(body_cluster)
    body = _bend.find_body(rig, text_param(params, "role"))
    poses = bodyposes.poses_of(body)
    if not poses:
        raise _bend.no_limbs()
    seen: dict[str, _oversheet.Posed] = {}
    bare, worn = _bend.Posed(body_cluster, body_shape), _bend.Posed(cluster, shape)
    with _bend.staged(rig, body, poses) as stage:
        skin_points, cloth_points = bare.points(), worn.points()
        clothes = Clothes(
            mesh_of(body_shape, skin_points, False), mesh_of(shape, cloth_points, False)
        )
        if not len(clothes.skin_under.verts) and not len(clothes.cloth_over.verts):
            raise BridgeError(
                f"'{name}' does not lie over the skin of '{over}' at the bind pose.",
                hint="Both have to be bound where the clothes are worn. `bmaya views "
                f"{over} {name}` shows them.",
            )
        for pose in poses:
            stage.take(pose)
            points = bare.points(), worn.points()
            seen[pose.name] = _oversheet.Posed(*points, clothes.look(*points))

    skin = split_skin(body, body_shape, skin_points)
    came = [
        row for pose, posed in seen.items() for row in rows_of(skin, clothes, pose, posed.found)
    ]
    worst = worst_places(skin, clothes, came)
    at_rest = sum(map(len, clothes.at_rest))
    folded = {
        pose: sum(int(part.hidden.sum()) for part in posed.found) for pose, posed in seen.items()
    }
    result: dict[str, Any] = {
        "name": name,
        "over": over,
        "ok": not worst,
        "issues": issues_of(over, name, worst, at_rest),
        "next": carry_shapes(name, over)
        if worst and _shapenodes.shapes_to_carry(body_shape, shape)
        else next_step(
            name, over, worst, at_rest, SHALLOW * clothes.size, _keep.read(cluster, shape).held
        ),
        "worst": listing(list(map(_bend.with_degrees, worst)), limit),
        "watched": {
            "body": len(clothes.skin_under.verts),
            "cloth": len(clothes.cloth_over.verts),
        },
        "poses": len(poses),
        "unit": cmds.currentUnit(query=True, linear=True),
    }
    if at_rest:
        on_skin, on_cloth = clothes.at_rest
        result["at_rest"] = {
            "body": some(on_skin.tolist()),
            "cloth": some(on_cloth.tolist()),
        }
    if any(folded.values()):
        result["note"] = (
            f"Up to {max(folded.values())} vertices a pose come through where nobody can see it, "
            "in a fold or under other cloth; they are not in the list."
        )
    if body.missing:
        result["missing"] = body.missing
    if bool_param(params, "image"):
        longest = int_param(params, "max_size", 1920, 400, 4000)
        result.update(_oversheet.draw(body, clothes, seen, spots_of(clothes, came, worst), longest))
    result["seconds"] = rnd(time.perf_counter() - started, 1)
    return result


def split_skin(body: bodyroles.Body, shape: str, points: np.ndarray) -> bendcheck.Skin:
    counts, corners = om.MFnMesh(dag_path(shape)).getVertices()
    return bendcheck.Skin(body, points, np.array(counts), np.array(corners))


def rows_of(skin: bendcheck.Skin, clothes: Clothes, pose: str, found: Pose) -> list[Came]:
    """One row per place of the body where something came through in the open."""
    parts = []
    for part, spots in (
        (found.skin, found.skin.verts),
        (found.cloth, clothes.skin_by(found.cloth.verts)),
    ):
        order = np.argsort(-part.depths, kind="stable")
        order = order[~part.hidden[order]]
        parts.append((part.verts[order], part.depths[order], skin.place_at[spots[order]]))
    rows = []
    for index in np.unique(np.concatenate([parts[0][2], parts[1][2]])).tolist():
        verts = [own[places == index].tolist() for own, _, places in parts]
        depth = max(float(deep[places == index].max(initial=0.0)) for _, deep, places in parts)
        rows.append(Came(bendcheck.PLACES[index], pose, depth, *verts))
    return rows


def worst_places(skin: bendcheck.Skin, clothes: Clothes, came: list[Came]) -> list[dict[str, Any]]:
    """The deepest pose of every place, the deepest place first."""
    per_unit = cm_per_unit()
    out = []
    for place in {row.place for row in came}:
        own = sorted((row for row in came if row.place == place), key=lambda row: -row.depth)
        first = own[0]
        row: dict[str, Any] = {"place": place}
        if (
            first.body
            and place in skin.places
            and (side := bendcheck.spot(skin, place, first.body))
        ):
            row["spot"] = side
        row.update(pose=first.pose, depth=rnd(first.depth / per_unit))
        if first.body:
            row["body"] = some(first.body)
        if first.cloth:
            row["cloth"] = some(first.cloth)
        else:
            row["cloth_near"] = clothes.cloth_by(first.body[:VERTS_SHOWN])
        if len(own) > 1:
            row["also_in"] = listing([other.pose for other in own[1:]], WORST_SHOWN)
        out.append(row)
    return sorted(out, key=lambda row: (-row["depth"], row["place"]))


def spots_of(
    clothes: Clothes, came: list[Came], worst: list[dict[str, Any]]
) -> list[_oversheet.Spot]:
    """The rows of `worst` for the picture, with what lies under the cloth that sank."""
    rows = {(row.place, row.pose): row for row in came}
    out = []
    for told in worst:
        row = rows[told["place"], told["pose"]]
        verts = row.body or clothes.skin_by(np.array(row.cloth)).tolist()
        out.append(_oversheet.Spot(row.place, row.pose, row.depth, np.array(verts)))
    return out


def some(verts: list[int]) -> dict[str, Any]:
    return {"verts": verts[:VERTS_SHOWN], "total": len(verts)}


def issues_of(over: str, name: str, worst: list[dict[str, Any]], at_rest: int) -> list[str]:
    out = []
    if worst:
        first = worst[0]
        places = f"{len(worst)} places" if len(worst) > 1 else "one place"
        out.append(
            f"{over} comes through {name} at {places}, the deepest at {first['place']} in the "
            f"pose {first['pose']}: {first['depth']}."
        )
    if at_rest:
        out.append(
            f"{at_rest} vertices are through at rest already; `worst` leaves them out (`at_rest`)."
        )
    return out


def carry_shapes(name: str, over: str) -> str:
    return (
        f"{over} has shapes for its poses and {name} has not: `bmaya transfer {over} {name} "
        "--follow` gives them to it, driven by those of the body. Then run this again."
    )


def next_step(
    name: str,
    over: str,
    worst: list[dict[str, Any]],
    at_rest: int,
    shallow: float,
    by_hand: np.ndarray,
) -> str:
    move = (
        f'in `bmaya exec` take `xyz = bm.points("{name}", bind=True)`, move the cloth away from '
        f'the skin and write it back with `bm.set_points("{name}", xyz, bind=True)`'
    )
    if not worst:
        if at_rest:
            return f"The cloth of `at_rest` is under the skin before any pose: {move}."
        return f"`bmaya skin {name} --bend` measures how the clothes themselves bend."
    hide = (
        f"where {name} always covers the skin, delete the faces of {over} round `body` in the copy "
        "for the game"
    )
    first = worst[0]
    if first["depth"] * cm_per_unit() <= shallow:
        return (
            f"The clothes move with the body and lie too close at `{first['place']}`: {hide}. Or "
            f"{move}, by a little more than the `depth`; that helps where the skin swells, in a "
            "crease the cloth only folds deeper. Then run this again."
        )
    near = first["cloth"]["verts"] if "cloth" in first else first["cloth_near"]
    verts = ",".join(map(str, near))
    painted = (
        " (it was painted by hand and stays as it is without `--free all` or `--free ZONE`)"
        if by_hand[near].any()
        else ""
    )
    return (
        f"The clothes do not move with the body at `{first['place']}`: "
        f"`bmaya skin {name} --copy-from {over}` makes their weights anew, "
        f"`bmaya skin {name} --fix vtx:{verts} --grow D --bones J,J` mends the place"
        f"{painted}; or, {hide}. Then run this again."
    )
