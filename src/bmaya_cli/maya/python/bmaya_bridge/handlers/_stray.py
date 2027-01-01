"""What `bmaya skin` says about skin that follows a joint of another part of the body. The math
is in `bmaya_bridge.strayskin`."""

from __future__ import annotations

from typing import Any, NamedTuple

import maya.api.OpenMaya as om
import numpy as np
from maya import cmds

from bmaya_bridge import bodyposes, strayskin
from bmaya_bridge.bendcheck import Homes
from bmaya_bridge.handlers import _bend, _keep
from bmaya_bridge.handlers._common import dag_path, listing, rnd, unit_per_cm
from bmaya_bridge.handlers.mesh import name_alone

ROWS_SHOWN = 5
VERTS_SHOWN = 10
NAMED = 3


class Told(NamedTuple):
    rows: dict[str, Any]
    issue: str
    next: str


def report(cluster: str, shape: str) -> Told | None:
    """None when there is nothing to tell, or the skeleton is not that of a body."""
    points = _keep.rest_points(cluster, shape)
    mesh = om.MFnMesh(dag_path(shape))
    if len(points) != mesh.numVertices:
        return None
    rig = _bend.read_rig(cluster)
    body = _bend.find_body(rig, "")
    if not bodyposes.poses_of(body):
        return None

    bound = np.array(cmds.getAttr(cluster + ".geomMatrix")).reshape(4, 4)
    points = points @ bound[:3, :3] + bound[3, :3]
    counts, corners = mesh.getVertices()
    homes = Homes(body, points, np.array(counts), np.array(corners))
    found = strayskin.astray(homes, _bend.dense_weights(cluster, shape, rig, len(points)))
    if not found:
        return None

    name = name_alone(shape)
    names = [joint.name for joint in body.joints]
    rows = [
        {
            "joint": names[stray.joint],
            "near": names[stray.near],
            "verts": {"verts": stray.verts[:VERTS_SHOWN].tolist(), "total": len(stray.verts)},
            "most": rnd(stray.most, 2),
            "fix": f"bmaya skin {name} {stray.fix.flags(unit_per_cm())}",
        }
        for stray in found
    ]
    total = len(np.unique(np.concatenate([stray.verts for stray in found])))
    told = [f"{row['verts']['total']} near {row['near']} on {row['joint']}" for row in rows[:NAMED]]
    more = f", and {len(rows) - NAMED} more in `stray`" if len(rows) > NAMED else ""
    return Told(
        listing(rows, ROWS_SHOWN),
        f"{total} verts follow a joint of another part of the body: {', '.join(told)}{more}",
        f"`{rows[0]['fix']}` gives the first of that skin back to its own joints",
    )
