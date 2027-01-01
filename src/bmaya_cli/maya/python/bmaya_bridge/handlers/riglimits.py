"""`bmaya rig --limits`: every control of a limb taken past the reach of the limb and back, what
came apart, what jumped, and the scene as it was."""

from __future__ import annotations

import contextlib
import time
from collections.abc import Iterator
from typing import Any, NamedTuple

import numpy as np
from maya import cmds

from bmaya_bridge import riglimits
from bmaya_bridge.errors import BridgeError
from bmaya_bridge.handlers import _drivers, _rigcheck, _riglimbs, _rigsheet, _state
from bmaya_bridge.handlers._common import (
    bool_param,
    cm_per_unit,
    display_name,
    few,
    int_param,
    listing,
    resolve,
    rnd,
    scene_kept,
    text_param,
)
from bmaya_bridge.handlers._riglimbs import BODY, FK, IK, LOOSE, POLE, Control, Finder
from bmaya_bridge.handlers._rigtrip import (
    Tested,
    Trouble,
    is_turn,
    joint_name,
    measured,
    test_control,
)
from bmaya_bridge.handlers.rig import scope_of
from bmaya_bridge.riglimits import JUMP, NOT_BACK, PULLED
from bmaya_bridge.skinweights import other_side

WORST_SHOWN = 10
CONTROLS_SHOWN = 60
NAMES_SHOWN = 10
ISSUES_SHOWN = 5
SCAN_SECONDS = 40.0
LIMB_BONES = _riglimbs.LIMB_BONES
LONG = 0.35
"""Fingers are left out of the sheet of a sound rig: what is this much shorter than the legs."""
CROSSING = 6.0
"""Degrees between a limb and the line to its pole at which the pole is what turns it over."""


class Survey(NamedTuple):
    tested: list[Tested]
    left: dict[str, list[str]]
    loose: list[tuple[str, int, int]]
    unchecked: list[dict[str, str]]
    off: list[str]
    untested: list[dict[str, Any]]


@contextlib.contextmanager
def rig_kept() -> Iterator[None]:
    keying = cmds.autoKeyframe(query=True, state=True)
    cmds.autoKeyframe(state=False)
    try:
        with scene_kept(), _state.solved_kept():
            yield
    finally:
        cmds.autoKeyframe(state=keying)


def survey(root: str, named: str, deadline: float) -> tuple[Survey, Finder]:
    skeleton = _riglimbs.read_skeleton()
    if not skeleton.paths:
        raise BridgeError(
            "There are no joints in the scene, so there is no limb to test.",
            hint="`bmaya rig` lists the controls and what they drive.",
        )
    handles, off = _riglimbs.read_handles(root)
    finder = Finder(skeleton, handles)
    asked = _riglimbs.named_controls(named) if named else []
    paths = asked or _riglimbs.control_paths(root)
    found = Survey([], {}, [], [], off, [])
    steered: set[str] = set()
    test_all(paths, finder, handles, found, steered, bool(asked), deadline)
    if not asked:
        test_all(
            _riglimbs.without_control(handles, steered),
            finder,
            handles,
            found,
            steered,
            False,
            deadline,
        )
        found.untested.extend(untested(found.tested, finder))
    return found, finder


def untested(tested: list[Tested], finder: Finder) -> list[dict[str, Any]]:
    """Limbs whose end no tested control took along: those of the IK handles, and the other side
    of the limbs that were tested."""
    paths = finder.skeleton.paths
    index_of = {display_name(path): index for index, path in enumerate(paths)}
    covered = [set(run) for each in tested for run in each.part.runs if run[-1] in each.part.moved]
    twins = []
    for run in covered:
        names = [display_name(paths[joint]) for joint in sorted(run)]
        twin = [index_of.get(other_side(name), -1) for name in names]
        if -1 not in twin and run.isdisjoint(twin):
            twins.append(twin)
    found = []
    for chain in [*finder.chains, *twins]:
        if any(len(run.intersection(chain)) >= LIMB_BONES for run in covered):
            continue
        covered.append(set(chain))
        entry: dict[str, Any] = {
            "limb": f"{display_name(paths[chain[0]])} > {display_name(paths[chain[-1]])}"
        }
        handle = finder.handles.get(chain[0])
        if handle and handle.drivers:
            entry["controls"] = [display_name(path) for path in handle.drivers]
        found.append(entry)
    return found


def places_of(handles: list[_riglimbs.Handle]) -> dict[str, np.ndarray]:
    nodes = [path for handle in handles for path in (handle.path, *handle.poles)]
    return {path: _riglimbs.place_of(path) for path in nodes}


def test_all(
    paths: list[str],
    finder: Finder,
    handles: list[_riglimbs.Handle],
    found: Survey,
    steered: set[str],
    asked: bool,
    deadline: float,
) -> None:
    for path in paths:
        name = display_name(path)
        if time.perf_counter() > deadline:
            found.unchecked.append({"name": name, "why": f"no time left after {SCAN_SECONDS:g} s"})
            continue
        if not any(_riglimbs.free_channels(path)):
            continue
        try:
            with _riglimbs.lifted(path) as control:
                steered.update(moved_nodes(control, handles, finder.size))
                part = finder.part_of(control, asked)
                if part.carried[0] >= 0:
                    found.loose.append((name, *part.carried))
                if part.limb is None:
                    if part.kind != LOOSE:
                        found.left.setdefault(part.kind, []).append(name)
                    continue
                found.tested.append(test_control(control, part, finder))
        except BridgeError as error:
            found.unchecked.append({"name": name, "why": error.message})


def moved_nodes(control: Control, handles: list[_riglimbs.Handle], size: float) -> set[str]:
    """The handles and poles this control takes along."""
    still = places_of(handles)
    moved = set()
    for way in control.ways().values():
        control.set(way(_riglimbs.NUDGE * size))
        now = places_of(handles)
        moved |= {
            path
            for path, at in now.items()
            if np.linalg.norm(at - still[path]) > _riglimbs.MOVED * size
        }
    control.set({})
    return moved


def check_rig_limits(params: dict[str, Any]) -> dict[str, Any]:
    started = time.perf_counter()
    limit = int_param(params, "limit", WORST_SHOWN, 1, 1000)
    longest = int_param(params, "max_size", 1600, 400, 4000)
    name = text_param(params, "root")
    root = resolve(name) if name else ""

    result: dict[str, Any] = {}
    with rig_kept():
        found, finder = survey(root, text_param(params, "controls"), started + SCAN_SECONDS)
        if not found.tested and not found.loose:
            raise nothing_to_test(name, found)
        troubles = sorted(
            (trouble for tested in found.tested for trouble in tested.troubles),
            key=lambda each: -each.rank,
        )
        if bool_param(params, "image"):
            if not found.tested:
                raise BridgeError(
                    f"Nothing bends here, so there is no picture. "
                    f"{loose_issues(found.loose, finder)[0]}.",
                    hint=f"{call_of(name)} without -o prints the whole reply.",
                )
            result.update(_rigsheet.draw(troubles, limbs_shown(found.tested), finder, longest))
    rows = [worst_row(trouble, finder) for trouble in troubles]
    if root:
        result["root"] = display_name(root)
    issues = [said(trouble, row) for trouble, row in zip(troubles, rows, strict=True)]
    loops = _rigcheck.looped_ends(set(scope_of(root)) if root else set())
    issues = loops + issues[:ISSUES_SHOWN] + loose_issues(found.loose, finder)
    result["ok"] = not issues and not found.unchecked and not found.untested
    result["issues"] = issues
    result["next"] = next_step(name, rows, bool_param(params, "image"), found)
    result["worst"] = listing(rows, limit)
    tested = sorted(found.tested, key=lambda each: -max((t.rank for t in each.troubles), default=0))
    result["controls"] = listing([control_row(each, finder) for each in tested], CONTROLS_SHOWN)
    if found.left:
        result["skipped"] = {
            kind: listing(names, NAMES_SHOWN) for kind, names in sorted(found.left.items())
        }
    aside = {
        joint: max(tested.aside.get(joint, 0.0) for tested in found.tested)
        for tested in found.tested
        for joint in tested.aside
    }
    if aside:
        names = sorted(aside, key=lambda joint: -aside[joint])
        most = measured(max(aside.values()))
        shown = listing(
            [display_name(finder.skeleton.paths[joint]) for joint in names], NAMES_SHOWN
        )
        result["aside"] = {"most": most, **shown}
    if found.untested:
        result["untested"] = listing(found.untested, NAMES_SHOWN)
    if found.off:
        result["note"] = "; ".join([off_note(found.off), *filter(None, [result.get("note")])])
    if found.unchecked:
        result["unchecked"] = listing(found.unchecked, NAMES_SHOWN)
    result["unit"] = cmds.currentUnit(query=True, linear=True)
    result["seconds"] = rnd(time.perf_counter() - started, 1)
    return result


def nothing_to_test(name: str, found: Survey) -> BridgeError:
    where = f" under {name}" if name else ""
    if found.unchecked:
        first = found.unchecked[0]
        return BridgeError(
            f"No control{where} could be moved. {first['name']}: {first['why']}",
            hint="Name others with --controls A,B; `bmaya rig` lists them.",
        )
    if found.off:
        return BridgeError(
            f"No control{where} moves a limb as the rig stands: {off_note(found.off)}",
            hint="`bmaya rig ROOT --limits --with arm_ctrl.ik=1` holds a switch while it tests.",
        )
    idle = found.left.get(_riglimbs.IDLE)
    if idle:
        return BridgeError(
            f"The controls{where} move no joint: {few(idle, NAMES_SHOWN)}.",
            hint=f"`bmaya object {idle[0]}` shows what is connected to one of them.",
        )
    return BridgeError(
        f"No control of a limb{where}: no curve, keyed transform or IK handle there moves two "
        "bones or more.",
        hint="Bare joints cannot come apart by being turned. Name what drives them, or the joints "
        "themselves: bmaya rig ROOT --limits --controls A,B.",
    )


def off_note(handles: list[str]) -> str:
    return (
        f"IK is off on {few(handles, NAMES_SHOWN)}, so what it does was not tested; "
        "`bmaya rig` lists the switch, --with holds it on"
    )


def limbs_shown(tested: list[Tested]) -> list[Trouble]:
    """The furthest state of the long limbs, one control for each, those that carry it first."""
    kinds = (IK, FK, POLE)
    best: dict[int, Trouble] = {}
    for each in sorted(tested, key=lambda one: kinds.index(one.part.kind)):
        if each.furthest:
            top = each.part.joints[each.part.limb.chains[0][0]]
            best.setdefault(top, each.furthest)
    found = sorted(best.values(), key=lambda each: -each.part.limb.length)
    return [each for each in found if each.part.limb.length > LONG * found[0].part.limb.length]


def held_text(trouble: Trouble) -> list[str]:
    """The `--with` items that put the control where the find was made."""
    items = []
    values = trouble.trail[-1]
    per_unit = cm_per_unit()
    path = trouble.control
    for kind, short, scale in (("translate", "t", 1.0 / per_unit), ("rotate", "r", 0.0)):
        moved = [axis for axis in "XYZ" if kind + axis in values]
        if not moved:
            continue
        # The values the control has now are those it had before the test.
        now = {axis: float(cmds.getAttr(f"{path}.{kind}{axis}")) for axis in moved}
        for axis in moved:
            step = values[kind + axis]
            now[axis] += step * scale if kind == "translate" else float(np.degrees(step))
        if len(moved) == 3:
            text = ",".join(f"{rnd(now[axis])}" for axis in moved)
            items.append(f"{trouble.name}.{short}={text}")
        else:
            items += [f"{trouble.name}.{short}{axis.lower()}={rnd(now[axis])}" for axis in moved]
    return items


def worst_row(trouble: Trouble, finder: Finder) -> dict[str, Any]:
    find, part = trouble.find, trouble.part
    turn = is_turn(trouble.direction)
    row: dict[str, Any] = {
        "control": trouble.name,
        "direction": trouble.direction,
        "what": find.what,
        "joint": joint_name(part, find.joint, finder),
    }
    over = int(part.limb.parents[find.joint])
    if over >= 0:
        row["parent"] = joint_name(part, over, finder)
    row["size"] = measured(find.size)
    bone = float(np.linalg.norm(part.limb.sockets[find.joint]))
    if bone > riglimits.LEAST_PULL * part.limb.length:
        row["share"] = rnd(find.size / bone, 2)
    if find.what != PULLED and find.degrees >= 1.0:
        row["degrees"] = rnd(find.degrees, 1)
    row["at"] = measured(find.offset, turn)
    if find.what == JUMP:
        row["step"] = measured(find.step, turn)
    if find.what == PULLED:
        row["from"] = measured(find.start, turn)
    why = cause(trouble, finder)
    if why:
        row["why"] = why
    if trouble.others:
        row["also"] = trouble.others
    row["with"] = held_text(trouble)
    return row


def cause(trouble: Trouble, finder: Finder) -> str:
    """What moved the joint, where the scene says so."""
    find, part = trouble.find, trouble.part
    path = finder.skeleton.paths[part.joints[find.joint]]
    if find.what == PULLED:
        driver = _drivers.driver_of(path, "translate")
        return f"moved by {driver}" if driver else ""
    pole = crossed_pole(trouble, finder)
    if pole:
        return f"the limb crosses the line to its pole {pole}"
    top = part.joints[part.limb.chains[0][0]]
    handle = finder.handles.get(top)
    if handle:
        for channel in ("twist", "poleVector"):
            driver = _drivers.driver_of(handle.path, channel)
            if driver and "poleVectorConstraint" not in driver:
                return f"{channel} of {display_name(handle.path)} is set by {driver}"
    over = int(part.limb.parents[find.joint])
    for joint in (path, finder.skeleton.paths[part.joints[over]] if over >= 0 else ""):
        driver = _drivers.driver_of(joint, "rotate") if joint else ""
        if driver:
            return f"{display_name(joint)} is turned by {driver}"
    return ""


def crossed_pole(trouble: Trouble, finder: Finder) -> str:
    if trouble.find.what != JUMP or trouble.part.kind == POLE:
        return ""
    now, part = trouble.find.now, trouble.part
    chain = part.limb.chains[0]
    path = finder.pole_of(part.joints[chain[0]])
    if not path:
        return ""
    limb = now.at[chain[-1]] - now.at[chain[0]]
    angle = riglimits.angle(limb, _riglimbs.place_of(path) - now.at[chain[0]])
    return display_name(path) if min(angle, 180.0 - angle) < CROSSING else ""


def said(trouble: Trouble, row: dict[str, Any]) -> str:
    unit = cmds.currentUnit(query=True, linear=True)
    along = "degrees" if is_turn(trouble.direction) else unit
    at = f"{row['at']} {along}"
    size = f"{row['size']} {unit}"
    if row["what"] == PULLED:
        share = f" ({row['share'] * 100:.0f}% of the bone)" if "share" in row else ""
        text = f"{row['joint']} leaves {row['parent']} by {size}{share} at {at}"
    else:
        turned = row.get("degrees", 0) >= riglimits.LEAST_TURN_DRIFT
        far = trouble.find.size >= riglimits.LEAST_DRIFT * trouble.part.limb.length
        off = [size] if far or not turned else []
        if turned:
            off.append(f"{row['degrees']} degrees")
        off = " and ".join(off)
        if row["what"] == NOT_BACK:
            text = f"{row['joint']} comes back {off} off its way out at {at}"
        else:
            text = f"{row['joint']} jumps {off} in a step of {row['step']} {along} at {at}"
    why = f"; {row['why']}" if "why" in row else ""
    return f"{row['control']} {row['direction']}: {text}{why}"


def loose_issues(loose: list[tuple[str, int, int]], finder: Finder) -> list[str]:
    if not loose:
        return []
    names = [
        f"{name} takes {display_name(finder.skeleton.paths[joint])} off "
        f"{display_name(finder.skeleton.paths[over])}"
        for name, joint, over in loose
    ]
    return [
        f"{few(names, ISSUES_SHOWN)} when it is moved: lock its translate, unless the limb is "
        "meant to come off"
    ]


def control_row(tested: Tested, finder: Finder) -> dict[str, Any]:
    part = tested.part
    chain = part.limb.chains[0]
    sizes = {trouble.find.what: trouble.find.size for trouble in tested.troubles}
    paths = finder.skeleton.paths
    limbs = [f"{display_name(paths[run[0]])} > {display_name(paths[run[-1]])}" for run in part.runs]
    row: dict[str, Any] = {
        "name": tested.name,
        "kind": part.kind if len(limbs) == 1 else BODY,
        "limb": f"{joint_name(part, chain[0], finder)} > {joint_name(part, chain[-1], finder)}",
        "length": measured(part.limb.length),
        "pulled": measured(tested.pull),
        "jump": measured(sizes.get(JUMP, 0.0)),
    }
    if len(limbs) > 1:
        row["limbs"] = limbs
    if NOT_BACK in sizes:
        row["not_back"] = measured(sizes[NOT_BACK])
    if tested.stretch != 1.0:
        row["stretch"] = rnd(tested.stretch, 2)
    return row


def call_of(name: str) -> str:
    return " ".join(["bmaya rig", *([name] if name else []), "--limits"])


def next_step(name: str, rows: list[dict[str, Any]], drawn: bool, found: Survey) -> str:
    call = call_of(name)
    if found.unchecked and "no time" in found.unchecked[0]["why"]:
        rest = ",".join(each["name"] for each in found.unchecked)
        return f"`{call} --controls {rest}` tests the controls there was no time for."
    known = [name for each in found.untested for name in each.get("controls", [])]
    if known:
        rest = ",".join(dict.fromkeys(known))
        return f"`{call} --controls {rest}` tests the limbs that are `untested`."
    if not drawn:
        what = "draws the worst places" if rows else "draws the furthest state of every limb"
        return f"`{call} -o limits.png` {what}."
    if not rows:
        return "Look at the picture: the limbs are at the end of their reach on it."
    held = " ".join(f"--with {item}" for item in rows[0]["with"])
    joint = rows[0]["joint"]
    return (
        f"`bmaya object {joint}` shows what drives the joint; "
        f"`bmaya shot {held} --fit {joint} -o worst.png` looks at the worst place again."
    )
