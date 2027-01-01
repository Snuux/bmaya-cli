from __future__ import annotations

from typing import Any

from maya import cmds

from bmaya_bridge import bendadvice, bendreport, bodyposes, bodyroles, helperjoints, motionlayout
from bmaya_bridge.errors import BridgeError
from bmaya_bridge.handlers import _bend, _bendsheet, _keep
from bmaya_bridge.handlers._common import (
    bool_param,
    display_name,
    few,
    int_param,
    listing,
    split_names,
    text_param,
    unit_per_cm,
)
from bmaya_bridge.handlers._motionsheet import write
from bmaya_bridge.handlers.mesh import transform_of
from bmaya_bridge.handlers.skin import report_meshes, skinned_mesh

WORST_SHOWN = 5
NAMES_SHOWN = 10
OWN = 0.5
"""A joint with this much of a vertex holds skin of its own."""
LINEAR = 0
TURNED_OVER = (120, 150)
"""How far a hand rolls against the forearm when it turns over, in degrees."""
WRUNG = 0.7
BOUND = "--bind"
"""How the step of a bind begins in the record on a skin."""


def bend_mesh(name: str) -> tuple[str, str]:
    if name:
        return skinned_mesh(name)
    shapes, _ = report_meshes("")
    if len(shapes) > 1:
        names = few([display_name(transform_of(shape)) for shape in shapes], NAMES_SHOWN)
        raise BridgeError(
            f"--bend measures one mesh, and {len(shapes)} are skinned: {names}.",
            hint="Name the one: bmaya skin MESH --bend.",
        )
    return skinned_mesh(shapes[0])


def get_skin_bend(params: dict[str, Any]) -> dict[str, Any]:
    limit = int_param(params, "limit", WORST_SHOWN, 1, 1000)
    save = text_param(params, "save")
    against = text_param(params, "against")
    width = int_param(params, "max_size", motionlayout.WIDTH, 1280, 3840)
    shape, cluster = bend_mesh(text_param(params, "name"))
    old = _bend.read(against) if against else None

    measured = _bend.measure(cluster, shape, text_param(params, "role"))
    report = measured.report
    made = _keep.report(cluster, shape)
    if any(line.startswith(BOUND) for line in made.get("steps", [])):
        measured = measured._replace(advice=advice_once_bound(measured))
    poses = named_poses(measured, split_names(text_param(params, "poses")))
    worst = advised(measured, bendreport.problem_rows(report, old))
    result = {
        "name": report.mesh,
        "skin": cluster,
        "verts": report.verts,
        "poses": len(report.poses),
        "joints": _bend.joints_told(measured),
        "places": bendreport.place_rows(report, old),
        "worst": listing(worst, limit),
    }
    worse: list[dict[str, Any]] = []
    changes = None
    if old:
        changes = bendreport.compare(old, report)
        worse = changes["worse"]
        result["against"] = {"path": against, **_bend.changes_told(changes, limit)}
    if bool_param(params, "image"):
        told = (worst, result["places"], changes, old, against)
        image, pictured, drawn = _bendsheet.draw(measured, *told, poses, width)
        result = {**write(image, "skin"), "pictured": pictured, **result}
        result["drawn"] = list(map(_bend.with_degrees, drawn))
    if save:
        result["saved"] = _bend.save(report, save)
    helpers = what_helpers_do(measured, cluster)
    if helpers:
        result["helpers"] = helpers
    result["next"] = next_step(measured, worst, bool(save), old, worse, made, helpers)
    return result


def advice_once_bound(measured: _bend.Measured) -> dict[tuple[str, str], bendadvice.Advice]:
    poses = {(problem.place, problem.issue): problem.pose for problem in measured.report.problems}
    return {
        key: bendadvice.once_bound(advice, *key, poses[key])
        for key, advice in measured.advice.items()
    }


def named_poses(measured: _bend.Measured, names: list[str]) -> list[str]:
    known = list(dict.fromkeys(cell.pose for cell in measured.cells))
    strange = [name for name in names if name not in known]
    if strange:
        raise BridgeError(
            f"No pose is called {few(strange, NAMES_SHOWN)}.",
            hint=f"This body takes: {', '.join(known)}.",
        )
    return list(dict.fromkeys(names))


def advised(measured: _bend.Measured, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The rows with what to do about each trouble in words, and the command where one helps.
    What is no worse than usual gets none: an edit there spoils a good skin."""
    out = []
    for row in map(_bend.with_degrees, rows):
        if row["score"] <= 1.0:
            out.append(row)
            continue
        advice = measured.advice[row["place"], row["issue"]]
        row = {**row, "advice": advice.text()}
        flags = advice.flags(unit_per_cm())
        if flags:
            row["fix"] = f"bmaya skin {measured.report.mesh} {flags}"
        out.append(row)
    return out


def kinds_that_help(measured: _bend.Measured) -> list[str]:
    """What one call of --helpers can add for all the limbs whose advice asks for it."""
    flag = "--helpers "
    asked = {
        advice.command.removeprefix(flag)
        for advice in measured.advice.values()
        if advice.command.startswith(flag)
    }
    return [kind for kind in helperjoints.KINDS if kind in asked]


def what_helpers_do(measured: _bend.Measured, cluster: str) -> str:
    """Which helper joints would mend something, and what a hand that turns over does to a wrist
    without them: no pose of a hand-made skin rolls it so far, so no score tells."""
    call = f"`bmaya skin {measured.report.mesh} --helpers"
    kinds = kinds_that_help(measured)
    told = []
    if kinds:
        told.append(
            f"Weights alone do not keep the volume at every place: {call} {','.join(kinds)}` adds "
            "joints that do."
        )
    missing = _bend.no_helper_at(measured.skin)
    sides = [side for side in bodyroles.SIDES if f"twist_forearm_{side}_1" in missing]
    if not sides or cmds.getAttr(f"{cluster}.skinningMethod") != LINEAR:
        return " ".join(told)

    def kept(degrees: float) -> float:
        left = [
            helperjoints.left_of_wrist(measured.skin, measured.weights, side, degrees)
            for side in sides
        ]
        return min(left)

    if kept(TURNED_OVER[-1]) < WRUNG:
        tried = round(bodyposes.TURNS["forearm_roll_in"])
        past = " and ".join(f"at {degrees} {kept(degrees):.0%}" for degrees in TURNED_OVER)
        told.append(
            f"The poses roll a hand by {tried} degrees, where a wrist keeps {kept(tried):.0%} of "
            f"its thickness; {past}. Do the hands turn over in the game? "
            + (
                "The twist joints hold that."
                if helperjoints.TWIST in kinds
                else f"Then {call} {helperjoints.WRIST}`."
            )
        )
    return " ".join(told)


def may_be_a_limb(measured: _bend.Measured) -> bool:
    """Whether a joint without a role is left that holds skin of this mesh and is not just the
    trunk over the known ones. A shirt has none, though its hem may feel the neck."""
    body = measured.body
    over = set()
    for joint in body.roles.values():
        while joint >= 0:
            over.add(joint)
            joint = body.joints[joint].parent
    owns = measured.weights.max(axis=0) >= OWN
    return any(joint not in over and owns[joint] for joint in body.unknown)


def what_a_bind_changes(by_hand: dict[str, Any] | None) -> str:
    if by_hand is None:
        return (
            "every vertex new weights, one painted by hand too, for bmaya cannot tell which "
            "those are here: ask the user first"
        )
    if by_hand["verts"]:
        return f"the mesh new weights but for the {by_hand['verts']} vertices painted by hand"
    return "the whole mesh new weights"


def when_done(fix: str) -> int:
    return 2 if "--shape" in fix else 1 if "--helpers" in fix else 0


def next_step(
    measured: _bend.Measured,
    worst: list[dict[str, Any]],
    saved: bool,
    old: bendreport.Report | None,
    worse: list[dict[str, Any]],
    keeping: dict[str, Any],
    helpers: str,
) -> str:
    """`keeping` is what `_keep.report` tells of the hand work in the skin."""
    name, body = measured.report.mesh, measured.body
    bend = f"bmaya skin {name} --bend"
    if body.missing and may_be_a_limb(measured):
        return f"`{bend} --role {body.missing[0]}=JOINT` names a joint that was not recognised."
    if not worst or (old and not worse and not saved):
        return f"`{bend} --save FILE` keeps these numbers for the next comparison."
    if not bendreport.to_mend(worst) and not worse:
        return (
            f"Nothing bends more than {bendreport.HOLDS:g} times worse than usual, so the weights "
            f"hold. Look at the deepest poses, `{bend} -o bends.png`, others with `--poses "
            "fist,leg_front`, and save the scene."
            + (" Read `helpers` too: it says what weights alone do not hold." if helpers else "")
        )
    # When no command helps the worst place, one may still help another. Helpers are made for
    # finished weights and shapes for both, so these wait for the rest.
    known = [row["fix"] for row in worst if "fix" in row]
    mend = min(known, key=when_done, default="")
    if "--fix" in mend or "--fold" in mend:
        return (
            f"`{mend}` gives the worst place it can mend new weights and tells how the poses "
            "changed; `bmaya undo` takes it back."
        )
    if "--helpers" in mend:
        return (
            f"`{mend}` adds joints that keep the volume there and follow by themselves; then "
            f"`{bend}` again. `bmaya undo` takes it back."
        )
    if "--shape" in mend:
        return (
            f"`{mend}` makes a blend shape that gives the skin its volume back in that pose, last, "
            f"when the weights are done; then `{bend}` again. `bmaya undo` takes it back."
        )
    if not saved and not old:
        return f"`{bend} --save FILE` before you edit the weights, then `{bend} --against FILE`."
    if mend:
        return (
            f"`{mend}` gives {what_a_bind_changes(keeping['by_hand'])}; then "
            f"`{bend} --against FILE`. `bmaya undo` takes it back."
        )
    verts = ",".join(map(str, worst[0]["verts"]))
    return f"`bmaya skin {name} --verts {verts}` prints the weights at the worst place."
