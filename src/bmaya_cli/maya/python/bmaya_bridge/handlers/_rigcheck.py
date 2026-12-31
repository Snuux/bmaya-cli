"""What is wrong with a rig by the way it is connected, without moving it."""

from __future__ import annotations

from maya import cmds

from bmaya_bridge.handlers import _drivers
from bmaya_bridge.handlers._common import display_name


def looped_ends(touched: set[str]) -> list[str]:
    """Ends of IK chains that a constraint moves: the handle turns the bones by where the end is,
    the constraint puts the end by where the bones are. Maya finds no cycle there and gives another
    pose each time. `touched` are the nodes that matter, all of them when it is empty."""
    found = []
    for handle in cmds.ls(type="ikHandle", long=True) or []:
        effector = cmds.ikHandle(handle, query=True, endEffector=True)
        ends = cmds.listConnections(effector + ".translateX", source=True, type="joint") or []
        for end in cmds.ls(ends[:1], long=True):
            chain = cmds.ls(cmds.ikHandle(handle, query=True, jointList=True) or [], long=True)
            if touched and touched.isdisjoint([handle, end, *chain]):
                continue
            driver = _drivers.describe(end + ".translateX")
            if not driver or driver["kind"] != "constraint":
                continue
            name = display_name(end)
            found.append(
                f"{name} is the end of the IK handle {display_name(handle)} and {driver['node']} "
                f"({driver['type']}) moves it as well: each waits for the other, so its pose "
                f"changes with every evaluation. Hold {name} with an orientConstraint"
            )
    return found
