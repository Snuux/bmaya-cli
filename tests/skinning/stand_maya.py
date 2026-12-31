"""The weights that Maya's own ways of binding give the cases of the stand, each in a file
beside its case.

    mayapy stand_maya.py closest CASE.npz [CASE.npz ...]

The stand runs it so for the closest bones. `voxel` needs a graphics card and a Maya with a
window: a windowless one crashes in it. Such a Maya can stand on a desktop nobody sees, started
through `tests/maya/hidden_desktop.py`; in it `bmaya exec` puts this folder on `sys.path` and
calls `stand_maya.run("voxel", paths)` with the built cases from the `cache` of the stand. That
is needed again only when a case gets another shape.
"""

from __future__ import annotations

import os
import signal
import sys
import traceback
from pathlib import Path

import maya.api.OpenMaya as om
import maya.api.OpenMayaAnim as oma
import numpy as np
from maya import cmds

BUDGET = 4
VOXEL_BIND = 3
VOXELS = 256
FALLOFF = 0.2


def dag_path(name: str) -> om.MDagPath:
    return om.MSelectionList().add(name).getDagPath(0)


def build(case: dict[str, np.ndarray]) -> tuple[list[str], str]:
    cmds.file(new=True, force=True)
    joints = []
    for at in case["at"].tolist():
        cmds.select(clear=True)
        joints.append(cmds.joint(name=f"joint{len(joints)}", position=at))
    for joint, up in zip(joints, case["parents"].tolist()):  # noqa: B905
        if up >= 0:
            cmds.parent(joint, joints[up])

    points = om.MPointArray([om.MPoint(*point) for point in case["points"].tolist()])
    made = om.MFnMesh().create(points, case["counts"].tolist(), case["corners"].tolist())
    mesh = cmds.rename(om.MFnDagNode(made).name(), "body")
    cmds.sets(mesh, edit=True, forceElement="initialShadingGroup")
    return joints, mesh


def bind(method: str, joints: list[str], mesh: str) -> str:
    cluster = cmds.skinCluster(
        joints,
        mesh,
        toSelectedBones=True,
        bindMethod=0,
        maximumInfluences=BUDGET,
        obeyMaxInfluences=True,
        normalizeWeights=1,
    )[0]
    if method == "voxel":
        cmds.geomBind(
            cluster,
            bindMethod=VOXEL_BIND,
            falloff=FALLOFF,
            maxInfluences=BUDGET,
            geodesicVoxelParams=(VOXELS, True),
        )
    return cluster


def weights_of(cluster: str, mesh: str, joints: list[str]) -> np.ndarray:
    shape = cmds.listRelatives(mesh, shapes=True, noIntermediate=True)[0]
    fn = oma.MFnSkinCluster(om.MSelectionList().add(cluster).getDependNode(0))
    component = om.MFnSingleIndexedComponent()
    every = component.create(om.MFn.kMeshVertComponent)
    component.setCompleteData(cmds.polyEvaluate(mesh, vertex=True))
    flat, width = fn.getWeights(dag_path(shape), every)
    table = np.array(flat).reshape(-1, width)
    names = [path.partialPathName().split("|")[-1] for path in fn.influenceObjects()]
    out = np.zeros((len(table), len(joints)), np.float32)
    out[:, [joints.index(name) for name in names]] = table
    return out


def run(method: str, paths: list[Path]) -> None:
    for path in paths:
        with np.load(path) as held:
            case = dict(held)
        joints, mesh = build(case)
        weights = weights_of(bind(method, joints, mesh), mesh, joints)
        done = path.with_suffix(f".{method}.npz")
        np.savez_compressed(done, weights=weights, digest=case["digest"])
        print(done, flush=True)


if __name__ == "__main__":
    import maya.standalone

    maya.standalone.initialize()
    try:
        run(sys.argv[1], [Path(name) for name in sys.argv[2:]])
    except Exception:
        traceback.print_exc()
        sys.stderr.flush()
    # A mayapy that skinned something crashes on its way out, os._exit included, and its crash
    # window comes up on the desktop. Killed, it does not; the files say what was done.
    os.kill(os.getpid(), signal.SIGTERM)
