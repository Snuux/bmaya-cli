"""`bmaya skin MESH --check`: what would spoil the skin, said before it is made."""

from __future__ import annotations

from typing import Any

from bmaya_bridge.bindcheck import Finding
from bmaya_bridge.errors import BridgeError
from bmaya_bridge.handlers import _bindcheck, _scipy
from bmaya_bridge.handlers._bindcheck import MISPLACED, Look
from bmaya_bridge.handlers._common import (
    bool_param,
    few,
    int_param,
    listing,
    rnd,
    split_names,
    text_param,
)
from bmaya_bridge.handlers._skin import bind_pose, clusters_of
from bmaya_bridge.handlers._standins import rest_matrices
from bmaya_bridge.handlers.bind import AUTO, at_bind, joints_to_bind, skeleton_of, to_skip
from bmaya_bridge.handlers.mesh import single_mesh
from bmaya_bridge.handlers.skin import skinned_mesh

FOUND_SHOWN = 10
NAMES_SHOWN = 5


def check_skin(params: dict[str, Any]) -> dict[str, Any]:
    name = text_param(params, "name")
    limit = int_param(params, "limit", FOUND_SHOWN, 1, 1000)
    root = text_param(params, "root")
    shape = single_mesh(name)
    cluster = skinned_mesh(name)[1] if clusters_of(shape) else ""
    joints, spare = joints_to_bind(name, root, cluster, "--check")
    idle = spare | to_skip(joints, spare, split_names(text_param(params, "skip")))
    points, own = at_bind(name, shape, cluster, joints, idle)
    posed = bool(cluster and bind_pose(cluster))
    image = bool_param(params, "image")
    if image and posed:
        raise BridgeError(
            f"'{name}' is posed, and the check looks at its bind pose: a picture of one with the "
            "joints of the other would mislead.",
            hint=f"bmaya bones {name} --bind puts it there; without -o the check needs no pose.",
        )

    if posed and idle:
        # Such a joint may move with a stand-in of the skin and not with its parent.
        _scipy.load(("skinning.bones",), "bmaya skin --check of a posed skeleton")
        rest = skeleton_of(joints, own, idle, points)[2]
    else:
        rest = rest_matrices(joints, own, {})
    seen = _bindcheck.look(shape, joints, rest, idle, points, text_param(params, "role"))
    result: dict[str, Any] = {
        "name": seen.name,
        "joints": len(joints),
        "issues": _bindcheck.sentences(seen),
        "worst": listing(_bindcheck.rows(seen), limit),
        "next": next_step(seen, root, bool(cluster), posed),
    }
    notes = notes_of(seen, posed)
    if notes:
        result["notes"] = notes
    if image:
        result.update(_bindcheck.draw(seen, int_param(params, "max_size", 1600, 400, 2000)))
    return result


def notes_of(seen: Look, posed: bool) -> list[str]:
    notes = list(seen.bench.notes)
    if posed:
        notes.append("the skeleton is posed; every place here is that of its bind pose")
    body = seen.body
    if not body.roles:
        notes.append(
            "no arms or legs were recognised, so only normals and sides were checked; "
            "--role names joints"
        )
    elif body.missing:
        notes.append(f"not recognised and not checked: {few(body.missing, NAMES_SHOWN)}")
    return notes


def next_step(seen: Look, root: str, skinned: bool, posed: bool) -> str:
    name = seen.name
    under = root if root and root != AUTO else ""
    if not seen.found:
        if skinned:
            return f"`bmaya skin {name} --bend` measures how the skin it has bends"
        return " ".join(filter(None, [f"`bmaya skin {name} --bind", under])) + "`"
    worst = seen.found[0]
    if worst.issue in MISPLACED or "to" in worst.data:
        return moving(seen, worst, skinned, posed)
    if worst.issue == "normals":
        return f"`bmaya cleanup {name}` turns the normals outward"
    if worst.issue == "loops":
        return adding_loops(seen, worst)
    if worst.issue == "one place":
        joint = seen.bench.name(worst.joint)
        return f"move one of the two away, or bind with `--skip {joint}`: then it holds no flesh"
    return f"`bmaya audit {name} --symmetry x` counts the vertices without a twin"


def moving(seen: Look, worst: Finding, skinned: bool, posed: bool) -> str:
    joint = seen.bench.name(worst.joint)
    x, y, z = (rnd(value, 3) for value in _bindcheck.in_units(worst.data["to"]))
    said = (
        f"`bmaya exec \"cmds.move({x}, {y}, {z}, '{joint}', worldSpace=True, "
        'preserveChildPosition=True)"` moves the worst one and leaves its children where they '
        "are; every joint in `worst` has its place in `to`, move them all before the bind"
    )
    if posed:
        said = f"`bmaya bones {seen.name} --bind` first, then {said}"
    if skinned:
        said += (
            f". The mesh has a skin: after the moves `bmaya skin {seen.name} --rebind "
            f"--keep-shape`, then `bmaya skin {seen.name} --bind` for new weights"
        )
    return said


def adding_loops(seen: Look, worst: Finding) -> str:
    joint = seen.bench.name(worst.joint)
    if "loops_at" in worst.data:
        return (
            f"the mesh has three close loops at `loops_at`, not at {joint}: slide them to the "
            "joint, or move the joint there if that is where the limb bends"
        )
    edge = _bindcheck.row(seen, worst, _bindcheck.edge_numbers(seen.shape, [worst.ring]))["edges"]
    if not edge:
        return f"add edge loops at {joint}: three across the bend are the least"
    ring = f"cmds.polySelect('{seen.name}', edgeRing={edge[0]}, noSelection=True)"
    return (
        f"`bmaya exec \"cmds.polySplitRing(['{seen.name}.e[%d]' % e for e in {ring}], "
        f'splitType=1, weight=0.5)"` adds a loop at {joint}; put them on both sides of it until '
        "three cross the bend"
    )
