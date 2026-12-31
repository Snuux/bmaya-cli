"""Rigs built in code for the checks of `rig --limits`: a limb with its controls, and a whole body
with IK arms and legs, FK fingers and spine."""

from __future__ import annotations

import body_sample
from checks_bend import build
from maya import cmds

Vec = tuple[float, float, float]


def place_of(node: str) -> Vec:
    return tuple(cmds.xform(node, query=True, worldSpace=True, translation=True))


def control(name: str, at: Vec, parent: str = "", locked: tuple[str, ...] = ()) -> str:
    """A curve in a group that carries its place, so its own channels are 0."""
    curve = cmds.circle(name=name, normal=(1, 0, 0), radius=4.0, constructionHistory=False)[0]
    group = cmds.group(curve, name=f"{name}_grp")
    cmds.xform(group, worldSpace=True, translation=at)
    if parent:
        cmds.parent(group, parent)
    for attr in locked:
        cmds.setAttr(f"{name}.{attr}", lock=True, keyable=False)
    return name


def ik_limb(top: str, end: str, pole_at: Vec, parent: str, name: str) -> None:
    """`NAME_ctrl` moves the end of the limb and turns it, `NAME_pole` points its bend."""
    handle = cmds.ikHandle(startJoint=top, endEffector=end, solver="ikRPsolver", name=f"{name}_ik")[
        0
    ]
    cmds.parent(handle, parent)
    scales = ("sx", "sy", "sz")
    goal = control(f"{name}_ctrl", place_of(end), parent, scales)
    pole = control(f"{name}_pole", pole_at, parent, (*scales, "rx", "ry", "rz"))
    cmds.pointConstraint(goal, handle)
    cmds.orientConstraint(goal, end, maintainOffset=True)
    cmds.poleVectorConstraint(pole, handle)


def fk(joint: str, parent: str, free: str = "r") -> str:
    """A control that turns a joint; with `free` "tr" it carries the joint along too."""
    locked = tuple(f"{kind}{axis}" for kind in "trs" if kind not in free for axis in "xyz")
    made = control(f"{joint}_ctrl", place_of(joint), parent, locked)
    if "t" in free:
        cmds.parentConstraint(made, joint, maintainOffset=True)
    else:
        cmds.orientConstraint(made, joint, maintainOffset=True)
    return made


def arm(pole_at: Vec = (45.0, 140.0, -60.0), hand_at: Vec = (75.0, 140.0, 0.0)) -> None:
    """A chest, a clavicle and an arm of about 30 and 28 with an IK control, unskinned."""
    cmds.file(new=True, force=True)
    cmds.group(empty=True, name="rig")
    cmds.select(clear=True)
    for name, at in (
        ("chest", (0, 130, 0)),
        ("clavicle", (4, 140, 0)),
        ("upperarm", (17, 140, 0)),
        ("forearm", (47, 140, -3)),
        ("hand", hand_at),
    ):
        cmds.joint(name=name, position=at)
    cmds.parent("chest", "rig")
    ik_limb("upperarm", "hand", pole_at, "rig", "arm")
    cmds.select(clear=True)


def skinned_twin() -> None:
    """Joints with a skin that follow the arm, as in a rig with separate IK joints."""
    over = "rig"
    names = []
    for joint in ("clavicle", "upperarm", "forearm", "hand"):
        cmds.select(clear=True)
        name = cmds.joint(name=f"skin_{joint}", position=place_of(joint))
        cmds.parent(name, over)
        cmds.parentConstraint(joint, name, maintainOffset=True)
        names.append(name)
        over = name
    cmds.polyCube(name="sleeve", width=60, height=6, depth=6, subdivisionsX=8)
    cmds.xform("sleeve", worldSpace=True, translation=(46, 140, 0))
    cmds.skinCluster(names, "sleeve", toSelectedBones=True)
    cmds.select(clear=True)


def stretch(top: str, middle: str, end: str, goal: str) -> None:
    """Both bones grow alike once the goal is further away than the limb is long."""
    ruler = cmds.createNode("distanceBetween")
    for plug, node in (("point1", top), ("point2", goal)):
        spot = cmds.spaceLocator(name=f"{node}_spot")[0]
        cmds.parent(spot, "rig")
        cmds.pointConstraint(node, spot)
        cmds.connectAttr(f"{spot}Shape.worldPosition[0]", f"{ruler}.{plug}")

    bones = [cmds.getAttr(f"{joint}.translate")[0] for joint in (middle, end)]
    length = sum(sum(value**2 for value in bone) ** 0.5 for bone in bones)
    grown = cmds.createNode("clamp")
    share = cmds.createNode("multiplyDivide")
    cmds.setAttr(f"{share}.operation", 2)
    cmds.connectAttr(f"{ruler}.distance", f"{share}.input1X")
    cmds.setAttr(f"{share}.input2X", length)
    cmds.connectAttr(f"{share}.outputX", f"{grown}.inputR")
    cmds.setAttr(f"{grown}.minR", 1.0)
    cmds.setAttr(f"{grown}.maxR", 10.0)
    for joint, bone in zip((middle, end), bones, strict=True):
        times = cmds.createNode("multiplyDivide")
        cmds.setAttr(f"{times}.input1", *bone)
        for axis in "XYZ":
            cmds.connectAttr(f"{grown}.outputR", f"{times}.input2{axis}")
        cmds.connectAttr(f"{times}.output", f"{joint}.translate")


def biped() -> None:
    """The body of the bend checks with a rig a game character has."""
    build(body_sample.body())
    cmds.group(empty=True, name="rig")
    cmds.parent("pelvis", "body", "rig")
    cog = control("cog_ctrl", place_of("pelvis"), "rig")
    cmds.parentConstraint(cog, "pelvis", maintainOffset=True)
    over = cog
    for joint in ("spine_01", "spine_02", "chest"):
        over = fk(joint, over)
    fk("head", fk("neck", over))
    for side in ("l", "r"):
        fk(f"clavicle_{side}", "chest_ctrl")
        x, y, z = place_of(f"lowerarm_{side}")
        ik_limb(f"upperarm_{side}", f"hand_{side}", (x, y, z - 50.0), "rig", f"arm_{side}")
        x, y, z = place_of(f"shin_{side}")
        ik_limb(f"thigh_{side}", f"foot_{side}", (x, y, z + 60.0), "rig", f"leg_{side}")
        fk(f"toe_{side}", f"leg_{side}_ctrl")
        for finger in ("index", "middle", "pinky", "thumb"):
            over = f"arm_{side}_ctrl"
            for number in (1, 2, 3):
                over = fk(f"{finger}_0{number}_{side}", over)
    cmds.select(clear=True)
