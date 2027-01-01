"""`bmaya skin --bind`: the body of the skinning tests, bound in a real Maya."""

from __future__ import annotations

import contextlib
from collections.abc import Callable, Iterator
from typing import Any

import maya.api.OpenMaya as om
import numpy as np
from harness import assert_read_only, call, expect_error
from maya import cmds

BODY = "bind_body"
ROOT = "bt_hips"
METRE = 100.0
ARM_L = [f"bt_{bone}_l" for bone in ("arm", "forearm", "hand", "front", "middle", "back", "thumb")]


def points(name: str) -> np.ndarray:
    path = om.MSelectionList().add(name).getDagPath(0)
    return np.array([list(p)[:3] for p in om.MFnMesh(path).getPoints(om.MSpace.kWorld)])


def make_mesh(name: str, spots: np.ndarray, faces: list[tuple[int, ...]]) -> str:
    made = cmds.createNode("transform", name=name)
    parent = om.MSelectionList().add(made).getDependNode(0)
    om.MFnMesh().create(
        [om.MPoint(*spot) for spot in spots],
        [len(face) for face in faces],
        [int(corner) for face in faces for corner in face],
        parent=parent,
    )
    return made


def make_joints(names: list[str], parents: np.ndarray, places: np.ndarray) -> None:
    for name, place in zip(names, places, strict=True):
        cmds.select(clear=True)
        cmds.joint(name=name, position=place.tolist())
    for name, up in zip(names, parents, strict=True):
        if up >= 0:
            cmds.parent(name, names[up])
    cmds.select(clear=True)


@contextlib.contextmanager
def body() -> Iterator[dict[str, np.ndarray]]:
    """The figure with its arms 4 mm off the hips, and what a game skeleton has besides bones:
    a twist joint, a tip and a weapon."""
    from bmaya_bridge import scipypath

    scipypath.add_scipy(cmds.internalVar(userAppDir=True))
    from skinning.figure import CLOSE, figure, parts, skeleton

    before = set(cmds.ls(long=True))
    try:
        mesh, quads = figure(CLOSE)
        bones = skeleton(CLOSE)
        make_mesh(BODY, mesh.points * METRE, quads)
        names = [f"bt_{name}" for name in bones.names]
        make_joints(names, bones.parents, bones.at * METRE)
        at = dict(zip(names, bones.at * METRE, strict=True))
        for name, up, place in (
            ("bt_twist_l", "bt_arm_l", (at["bt_arm_l"] + at["bt_forearm_l"]) / 2),
            ("bt_weapon_r", "bt_hand_r", at["bt_hand_r"] + [-40, 0, 0]),
            ("bt_crown", "bt_head", at["bt_head"] + [4, 19, 0]),
        ):
            cmds.select(up)
            cmds.joint(name=name, position=place.tolist())
        cmds.setKeyframe("bt_shin_l", attribute="rotateX", time=1, value=0)
        cmds.setKeyframe("bt_shin_l", attribute="rotateX", time=10, value=60)
        cmds.select("persp")
        yield parts()
    finally:
        cmds.currentTime(1)
        cmds.delete([node for node in (BODY, ROOT) if cmds.objExists(node)])
        left = [n for n in set(cmds.ls(long=True)) - before if cmds.objExists(n)]
        cmds.delete([node for node in left if cmds.nodeType(node) in ("dagPose", "objectSet")])


def weights(cluster: str) -> tuple[list[str], np.ndarray]:
    from bmaya_bridge.handlers._skin import read_skin

    shape = cmds.skinCluster(cluster, query=True, geometry=True)[0]
    rows = read_skin(cluster, shape).rows
    names = sorted({joint for row in rows for joint in row})
    return names, np.array([[row.get(joint, 0.0) for joint in names] for row in rows])


def stand() -> dict[str, Any]:
    joints = cmds.ls(ROOT, dagObjects=True, type="joint")
    keys = cmds.keyframe("bt_shin_l", attribute="rotateX", query=True, valueChange=True)
    return {
        "places": {joint: cmds.getAttr(joint + ".worldMatrix[0]") for joint in joints},
        "keys": keys,
        "time": cmds.currentTime(query=True),
        "selection": cmds.ls(selection=True, long=True),
    }


def check_bind_skin() -> str:
    with body() as part:
        nodes, stood, rest = set(cmds.ls(long=True)), stand(), points(BODY)
        cmds.flushUndo()
        reply = call("bind_skin", name=BODY, root=ROOT)
        cluster = reply["skin"]
        assert reply["bound"] == cluster == f"{BODY}_skin", reply
        assert reply["changed"] == len(rest) and reply["issues"] == [], reply
        assert reply["helpers"]["items"] == ["bt_twist_l"], reply
        assert reply["outside"]["items"] == ["bt_weapon_r"], reply
        assert reply["ends"]["items"] == ["bt_crown"], reply
        assert reply["unreached"]["total"] <= 1, reply
        assert "views bind_body --style weights --joint " in reply["next"], reply
        assert "`bmaya skin bind_body --bend -o bends.png`" in reply["next"], reply
        assert stand() == stood, "the bind moved the skeleton, its keys, the time or the selection"
        assert abs(points(BODY) - rest).max() < 1e-4, "the bind moved the mesh"
        new = {cmds.nodeType(node) for node in set(cmds.ls(long=True)) - nodes}
        assert new <= {"skinCluster", "dagPose", "mesh"}, f"left behind: {new}"

        names, held = weights(cluster)
        assert set(cmds.skinCluster(cluster, query=True, influence=True)) == set(names)
        assert abs(held.sum(1) - 1).max() < 1e-6 and (held > 0).sum(1).max() <= 4
        arm = held[:, [names.index(joint) for joint in ARM_L]].sum(1)
        assert arm[part["leg_l"]].max() < 0.01 and arm[part["trunk"]].max() < 0.05, "arm"
        assert arm[part["arm_l"]].min() > 0.95, arm[part["arm_l"]].min()

        cmds.undo()
        assert set(cmds.ls(long=True)) == nodes, "one undo left nodes behind"
        cmds.redo()
        assert abs(weights(cluster)[1] - held).max() < 1e-9, "redo lost the weights"
        again = check_bind_again(cluster, names, held)
    return f"{len(names)} joints, {reply['seconds']} s, one undo; {again}"


def check_bind_again(cluster: str, names: list[str], held: np.ndarray) -> str:
    cmds.currentTime(10)
    try:
        cmds.skinPercent(cluster, f"{BODY}.vtx[*]", transformValue=[(ROOT, 1.0)])
        stood = stand()
        reply = call("bind_skin", name=BODY, root="auto", free="all")
        assert "bound" not in reply and reply["skin"] == cluster, reply
        assert stand() == stood, "the new weights moved the skeleton"
        assert weights(cluster)[0] == names
        assert abs(weights(cluster)[1] - held).max() < 1e-4, "the first bind had other weights"
        expect_error("bind_skin", "bones bind_body --bind", name=BODY, root=ROOT)

        cmds.currentTime(1)
        fewer = call("bind_skin", name=BODY, root="auto", skip="bt_thumb_l,bt_toes_r", max=2)
        left, now = weights(cluster)
        assert set(names) - set(left) == {"bt_thumb_l", "bt_toes_r"}, left
        assert fewer["after"]["most_per_vertex"] == 2 == (now > 0).sum(1).max(), fewer
        assert abs(now.sum(1) - 1).max() < 1e-6
    finally:
        cmds.currentTime(1)
    return "a posed skin gets the same weights at its bind pose; --skip and --max"


def check_bind_twin_names() -> str:
    with body():
        for joint in ("bt_shin_l", "bt_shin_r"):
            cmds.rename(joint, "bt_knee")
        reply = call("bind_skin", name=BODY, root=ROOT)
        assert '--joint "bt_thigh_' in reply["next"], reply["next"]
        assert '|bt_knee" --with "bt_thigh_' in reply["next"], reply["next"]
    return "twin joint names are written with their parent in the next command"


def check_bind_doubles() -> str:
    """A rig that skins what follows the arm instead of the arm itself, in a pose."""
    with body():
        first = call("bind_skin", name=BODY, root=ROOT)["skin"]
        names, held = weights(first)
        cmds.delete(first)
        doubles = {"bt_a_half": "bt_arm_l", "bt_b_whole": "bt_arm_l", "bt_lower": "bt_forearm_l"}
        for name, main in doubles.items():  # by name alone the half would win
            cmds.select(cmds.listRelatives(main, parent=True)[0])
            place = cmds.xform(main, query=True, worldSpace=True, translation=True)
            cmds.joint(name=name, position=place)
        cmds.connectAttr("bt_arm_l.rotate", "bt_b_whole.rotate")
        cmds.connectAttr("bt_forearm_l.rotate", "bt_lower.rotate")
        half = cmds.createNode("multiplyDivide", name="bt_halves")
        cmds.setAttr(half + ".input2", 0.5, 0.5, 0.5)
        cmds.connectAttr("bt_arm_l.rotate", half + ".input1")
        cmds.connectAttr(half + ".output", "bt_a_half.rotate")
        cmds.setKeyframe("bt_arm_l", attribute="rotateZ", time=1, value=0)
        cmds.setKeyframe("bt_arm_l", attribute="rotateZ", time=10, value=70)
        cmds.setKeyframe(ROOT, attribute="translateZ", time=1)
        cmds.setKeyframe(ROOT, attribute="translateZ", time=10, value=300)
        joints = sorted(cmds.ls(ROOT, dagObjects=True, type="joint", long=True))
        placed = places(joints)

        others = [name for name in names if name not in doubles.values()]
        for skinned in ([*others, *doubles], [name for name in others if name != ROOT]):
            cluster = cmds.skinCluster(*skinned, BODY, toSelectedBones=True)[0]
            cmds.currentTime(10)
            stood, links = stand(), cmds.listConnections("bt_arm_l", plugs=True, connections=True)
            reply = call("bind_skin", name=BODY, root="auto")
            assert stand() == stood, "the bind moved the rig"
            assert cmds.listConnections("bt_arm_l", plugs=True, connections=True) == links
            if "bt_lower" in skinned:
                taken = {"bt_arm_l": "bt_b_whole", "bt_forearm_l": "bt_lower"}
                told = [f"{double} for {main}" for main, double in taken.items()]
                assert reply["stand_ins"]["items"] == told, reply
                assert "bt_a_half" in reply["helpers"]["items"] and reply["issues"] == [], reply
                checked = assert_read_only("check_skin", name=BODY)
                assert checked["issues"] == [], checked
                found, now = weights(cluster)
                mine = [taken.get(name, name) for name in names]
                assert sorted(mine) == found, found
                check_rest_places(cluster, joints, placed, taken)
                off = abs(now[:, [found.index(name) for name in mine]] - held).max()
                assert off < 1e-4, f"the double holds other flesh than the arm: {off}"
                expect_error("bind_skin", "without ROOT needs no bind pose", name=BODY, root=ROOT)
            else:
                told = " ".join(reply["issues"])
                assert "bt_arm_l, bt_forearm_l: the skeleton runs through" in told, reply
                assert f"{ROOT}: the skeleton runs through" in told, reply
            cmds.currentTime(1)
            cmds.delete(cluster)
        cmds.delete(half)
    return "the double that turns with the arm holds it, as the arm would; without one it is told"


def places(joints: list[str]) -> np.ndarray:
    return np.array([cmds.xform(j, query=True, worldSpace=True, translation=True) for j in joints])


def check_rest_places(
    cluster: str, joints: list[str], placed: np.ndarray, taken: dict[str, str]
) -> None:
    """The joints the skin does not know get their places back, in any pose."""
    from bmaya_bridge.handlers._standins import rest_matrices
    from bmaya_bridge.handlers.bones import bind_pre_matrices

    full = {path.rpartition("|")[2]: path for path in joints}
    own = {path: pre.inverse() for path, _, pre in bind_pre_matrices(cluster)}
    del own[full[ROOT]]
    assert abs(places(joints) - placed).max() > 100, "the rig stands where it was bound"
    rest = rest_matrices(joints, own, {full[main]: full[double] for main, double in taken.items()})
    found = np.array([list(rest[joint])[12:15] for joint in joints])
    off = abs(found - placed).max(1)
    assert off.max() < 1e-3, f"{joints[int(off.argmax())]} is {off.max()} cm off its place"


def check_bind_idle() -> str:
    from bmaya_bridge import scipypath

    scipypath.add_scipy(cmds.internalVar(userAppDir=True))
    from bmaya_bridge.handlers.bind import left_out
    from bmaya_bridge.skinning.binding import Bound
    from bmaya_bridge.skinning.bones import Holding, Skeleton

    names = ["hips", "crowded", "tip", "spare"]
    skeleton = Skeleton(names, np.array([-1, 0, 0, 0]), np.zeros((4, 3)), frozenset({3}))
    holding = Holding(np.zeros(1, int), np.zeros(4), ends=["tip"])
    bound = Bound(np.array([[1.0, 0, 0, 0]]), np.zeros(0, int), holding)
    out = left_out(bound, skeleton, {}, bound.weights, [])
    assert out["idle"]["items"] == ["crowded"] and set(out) == {"ends", "idle"}, out
    return "a joint without weight that no other list explains is named"


def check_bind_without_the_plugin() -> str:
    from bmaya_bridge.handlers import bind

    def refused() -> None:
        raise RuntimeError("the plug-in was refused")

    with body():
        nodes, loader = set(cmds.ls(long=True)), bind.load_undoable
        bind.load_undoable = refused
        try:
            call("bind_skin", name=BODY, root=ROOT)
        except RuntimeError:
            assert set(cmds.ls(long=True)) == nodes, "a failed bind left nodes behind"
        else:
            raise AssertionError("the bind went on without its plug-in")
        finally:
            bind.load_undoable = loader
    return "nothing left in the scene when the undo plug-in is refused"


def check_bind_refusals() -> str:
    made = [cmds.polyPlane(name="bind_sheet")[0], cmds.polyCube(name="bind_box")[0]]
    try:
        for number, x in enumerate((0, 50)):
            cmds.select(clear=True)
            made.append(cmds.joint(name=f"bind_far{number}", position=(x, 20, 0)))
            cmds.joint(name=f"bind_farther{number}", position=(x, 30, 0))
        expect_error("bind_skin", "--copy-from", name="bind_sheet", root="bind_far0")
        expect_error("bind_skin", "runs inside", name="bind_box", root="bind_far0")
        expect_error("bind_skin", "--bind ", name="bind_box", root="auto")
        expect_error("bind_skin", "bmaya bones", name="bind_box", root="bind_sheet")
        expect_error(
            "bind_skin", "weapon_r,eye_l", name="bind_box", root="bind_far0", skip="bind_far1"
        )
        expect_error(
            "bind_skin", "fewer", name="bind_box", root="bind_farther0", skip="bind_farther0"
        )
        assert not cmds.ls("bind_*", type="skinCluster"), "a refusal left a skin"
    finally:
        cmds.delete(made)
    return "flat sheet, bones far away, several skeletons, no joints, strangers in --skip"


CHECKS: list[tuple[str, Callable[[], str]]] = [
    ("bind_skin", check_bind_skin),
    ("bind_twin_names", check_bind_twin_names),
    ("bind_doubles", check_bind_doubles),
    ("bind_idle", check_bind_idle),
    ("bind_without_plugin", check_bind_without_the_plugin),
    ("bind_refusals", check_bind_refusals),
]
