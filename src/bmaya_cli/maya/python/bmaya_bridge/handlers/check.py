"""`bmaya skin MESH --check`: what would spoil the skin, said before it is made, and with `--mend`
its joints moved to their places."""

from __future__ import annotations

from typing import Any, NamedTuple

from maya import cmds

from bmaya_bridge.bindcheck import Finding
from bmaya_bridge.errors import BridgeError
from bmaya_bridge.handlers import _bindcheck, _scipy
from bmaya_bridge.handlers._bindcheck import Look
from bmaya_bridge.handlers._common import (
    bool_param,
    display_name,
    few,
    int_param,
    listing,
    rnd,
    rnd_list,
    split_names,
    text_param,
    unit_per_cm,
)
from bmaya_bridge.handlers._skin import bind_pose, clusters_of
from bmaya_bridge.handlers._standins import rest_matrices
from bmaya_bridge.handlers.bind import AUTO, at_bind, joints_to_bind, skeleton_of, to_skip
from bmaya_bridge.handlers.bones import blocked, keyed
from bmaya_bridge.handlers.mesh import single_mesh, transform_of
from bmaya_bridge.handlers.rig import ik_chains
from bmaya_bridge.handlers.skin import skinned_mesh

FOUND_SHOWN = 10
MOVED_SHOWN = 30
NAMES_SHOWN = 5


class Checked(NamedTuple):
    """`root` is "" when the caller named none. `posed`: the mesh has a skin and does not stand at
    its bind pose."""

    seen: Look
    joints: list[str]
    root: str
    skinned: bool
    posed: bool


def checked(params: dict[str, Any]) -> Checked:
    name = text_param(params, "name")
    root = text_param(params, "root")
    shape = single_mesh(name)
    cluster = skinned_mesh(name)[1] if clusters_of(shape) else ""
    joints, spare = joints_to_bind(name, root, cluster, "--check")
    idle = spare | to_skip(joints, spare, split_names(text_param(params, "skip")))
    points, own = at_bind(name, shape, cluster, joints, idle)
    posed = bool(cluster and bind_pose(cluster))
    if posed and idle:
        # Such a joint may move with a stand-in of the skin and not with its parent.
        _scipy.load(("skinning.bones",), "bmaya skin --check of a posed skeleton")
        rest = skeleton_of(joints, own, idle, points)[2]
    else:
        rest = rest_matrices(joints, own, {})
    seen = _bindcheck.look(shape, joints, rest, idle, points, text_param(params, "role"))
    return Checked(seen, joints, root if root != AUTO else "", bool(cluster), posed)


def check_skin(params: dict[str, Any]) -> dict[str, Any]:
    limit = int_param(params, "limit", FOUND_SHOWN, 1, 1000)
    found = checked(params)
    seen = found.seen
    image = bool_param(params, "image")
    if image and found.posed:
        raise BridgeError(
            f"'{seen.name}' is posed, and the check looks at its bind pose: a picture of one with "
            "the joints of the other would mislead.",
            hint=f"bmaya bones {seen.name} --bind puts it there; without -o the check needs no "
            "pose.",
        )
    result: dict[str, Any] = {
        "name": seen.name,
        "joints": len(found.joints),
        "issues": _bindcheck.sentences(seen),
        "worst": listing(_bindcheck.rows(seen), limit),
        "next": next_step(found, params),
    }
    notes = notes_of(seen, found.posed)
    if notes:
        result["notes"] = notes
    if image:
        result.update(_bindcheck.draw(seen, int_param(params, "max_size", 1600, 400, 2000)))
    return result


def mend_joints(params: dict[str, Any]) -> dict[str, Any]:
    """Every joint the check has a place for goes there; what hangs below it stays."""
    before = checked(params)
    wrong = {one.joint: one for one in before.seen.found if "to" in one.data}
    result: dict[str, Any] = {"name": before.seen.name}
    if wrong:
        refuse_bound(before, [before.joints[index] for index in wrong])
        refuse_keyed(before, [before.joints[index] for index in wrong])
        moved, skipped = place(before, wrong)
        result["moved"] = listing(moved, MOVED_SHOWN)
        if skipped:
            result["skipped"] = listing(skipped, MOVED_SHOWN)
        after = checked(params)
    else:
        result["moved"] = listing([], MOVED_SHOWN)
        after = before
    result["issues"] = _bindcheck.sentences(after.seen)
    stuck = wrong and not result["moved"]["total"]
    result["next"] = (
        "move the control or the node that holds each joint of `skipped`, then check again"
        if stuck
        else next_step(after, params)
    )
    return result


def carried(joint: str) -> list[str]:
    """What hangs right below a joint and has to stay where it is."""
    return cmds.listRelatives(joint, children=True, type="transform", fullPath=True) or []


def refuse_bound(found: Checked, joints: list[str]) -> None:
    clusters = {
        cluster
        for joint in joints
        for cluster in cmds.listConnections(f"{joint}.worldMatrix", type="skinCluster") or []
    }
    shapes = {
        shape
        for cluster in clusters
        for shape in cmds.skinCluster(cluster, query=True, geometry=True) or []
    }
    name = found.seen.name
    held = sorted({display_name(transform_of(shape)) for shape in shapes})
    if found.skinned and name not in held:
        held.insert(0, name)
    if not held:
        return
    line = f"cmds.skinCluster('{held[0]}', edit=True, unbind=True)"
    raise BridgeError(
        f"These joints already move {few(held, NAMES_SHOWN)}: the skin would go along with them.",
        hint=f'When its weights may go: `bmaya exec "{line}"`, then --mend and `bmaya skin '
        f"{name} --bind`. To keep them, first `bmaya skin {held[0]} --save "
        "w.json`, and after --mend load them instead of the bind: --load w.json.",
    )


def refuse_keyed(found: Checked, joints: list[str]) -> None:
    with_keys = [
        display_name(node) for joint in joints for node in (joint, *carried(joint)) if keyed(node)
    ]
    if with_keys:
        raise BridgeError(
            f"{few(with_keys, NAMES_SHOWN)} have keys: the next frame would put them back.",
            hint="Mend the skeleton in its scene without the animation. When these keys may go: "
            f'`bmaya exec "cmds.cutKey({with_keys[:NAMES_SHOWN]})"`, then again.',
        )


def place(
    found: Checked, wrong: dict[int, Finding]
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    chains = ik_chains()
    moved, skipped = [], []
    # The joints come parents first, so no later move takes a mended one along.
    for index in sorted(wrong):
        joint, one = found.joints[index], wrong[index]
        name = found.seen.bench.name(index)
        handle = chains.get(joint) or chains.get(joint.rpartition("|")[0])
        why = f"IK handle {handle} holds its chain" if handle else ""
        for node in (joint, *carried(joint)):
            held = blocked(node, ("translate",))
            if held and not why:
                why = held if node == joint else f"{display_name(node)} below it: {held}"
        if why:
            skipped.append({"joint": name, "why": why})
            continue
        to = _bindcheck.in_units(one.data["to"])
        cmds.move(*to, joint, worldSpace=True, absolute=True, preserveChildPosition=True)
        off = rnd(one.data["off"] * unit_per_cm(), 3)
        moved.append({"joint": name, "off": off, "to": rnd_list(to, 3)})
    return moved, skipped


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


def next_step(found: Checked, params: dict[str, Any]) -> str:
    seen, name = found.seen, found.seen.name
    if not seen.found:
        if found.skinned:
            return f"`bmaya skin {name} --bend` measures how the skin it has bends"
        return " ".join(filter(None, [f"`bmaya skin {name} --bind", found.root])) + "`"
    movable = [one for one in seen.found if "to" in one.data]
    if movable:
        return moving(found, movable, params)
    worst = seen.found[0]
    if worst.issue == "normals":
        return f"`bmaya cleanup {name}` turns the normals outward"
    if worst.issue == "loops":
        return adding_loops(seen, worst)
    if worst.issue == "one place":
        joint = seen.bench.name(worst.joint)
        return f"move one of the two away, or bind with `--skip {joint}`: then it holds no flesh"
    return f"`bmaya audit {name} --symmetry x` counts the vertices without a twin"


def moving(found: Checked, movable: list[Finding], params: dict[str, Any]) -> str:
    """The joints first: a loop or a side is judged only at joints that stand well."""
    name = found.seen.name
    if not found.skinned:
        given = [found.root]
        for key in ("skip", "role"):
            if text_param(params, key):
                given.append(f"--{key} {text_param(params, key)}")
        call = " ".join(filter(None, [f"bmaya skin {name} --check", *given, "--mend"]))
        count = (
            "the joint to its place"
            if len(movable) == 1
            else f"{len(movable)} joints to their places"
        )
        return (
            f"`{call}` moves {count}, the `to` in `worst`; what hangs below stays, and `bmaya "
            "undo` takes it back"
        )
    joint = found.seen.bench.name(movable[0].joint)
    x, y, z = (rnd(value, 3) for value in _bindcheck.in_units(movable[0].data["to"]))
    said = (
        f"`bmaya exec \"cmds.move({x}, {y}, {z}, '{joint}', worldSpace=True, "
        'preserveChildPosition=True)"` moves the worst one and leaves its children where they '
        "are; every joint in `worst` has its place in `to`, move them all"
    )
    if found.posed:
        said = f"`bmaya bones {name} --bind` first, then {said}"
    return (
        f"{said}. The mesh has a skin: after the moves `bmaya skin {name} --rebind "
        f"--keep-shape`, then `bmaya skin {name} --bind` for new weights"
    )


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
