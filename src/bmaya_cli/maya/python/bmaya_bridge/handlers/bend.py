from __future__ import annotations

from typing import Any

from bmaya_bridge import bendreport, bodyroles, helperjoints, motionlayout
from bmaya_bridge.errors import BridgeError
from bmaya_bridge.handlers import _bend, _bendsheet
from bmaya_bridge.handlers._common import (
    bool_param,
    display_name,
    few,
    int_param,
    listing,
    text_param,
    unit_per_cm,
)
from bmaya_bridge.handlers._motionsheet import write
from bmaya_bridge.handlers.mesh import transform_of
from bmaya_bridge.handlers.skin import report_meshes, skinned_mesh

WORST_SHOWN = 5
HOLDS = 1.5
"""A place no more than this many times worse than usual is good enough to leave: the finished skins
of three characters have places of 1.6 to 2.8."""
NAMES_SHOWN = 10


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
        image, pictured = _bendsheet.draw(measured, *told, width)
        result = {**write(image, "skin"), "pictured": pictured, **result}
    if save:
        result["saved"] = _bend.save(report, save)
    kinds = kinds_that_help(measured)
    if kinds:
        result["helpers"] = (
            f"weights alone do not keep the shape there: `bmaya skin {report.mesh} --helpers "
            f"{','.join(kinds)}` adds joints that do"
        )
    result["next"] = next_step(measured, worst, bool(save), old, worse)
    return result


def advised(measured: _bend.Measured, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The rows with what to do about each trouble in words, and the command where one helps."""
    out = []
    for row in rows:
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


def may_be_a_limb(body: bodyroles.Body) -> bool:
    """Whether a joint without a role is left that is not just the trunk over the known ones. A
    shirt has none: its skin knows no legs."""
    over = set()
    for joint in body.roles.values():
        while joint >= 0:
            over.add(joint)
            joint = body.joints[joint].parent
    return any(joint not in over for joint in body.unknown)


def next_step(
    measured: _bend.Measured,
    worst: list[dict[str, Any]],
    saved: bool,
    old: bendreport.Report | None,
    worse: list[dict[str, Any]],
) -> str:
    name, body = measured.report.mesh, measured.body
    bend = f"bmaya skin {name} --bend"
    if body.missing and may_be_a_limb(body):
        return f"`{bend} --role {body.missing[0]}=JOINT` names a joint that was not recognised."
    if not worst or (old and not worse and not saved):
        return f"`{bend} --save FILE` keeps these numbers for the next comparison."
    if worst[0]["score"] <= HOLDS and not worse:
        return (
            f"Nothing bends more than {HOLDS:g} times worse than usual, so the weights hold. Look "
            f"at the poses, `{bend} -o bends.png`, and save the scene."
        )
    # When no command helps the worst place, one may still help another.
    known = [row["fix"] for row in worst if "fix" in row]
    mend = known[0] if known else ""
    if "--fix" in mend or "--fold" in mend:
        return (
            f"`{mend}` gives the worst place it can mend new weights and tells how the poses "
            "changed; `bmaya undo` takes it back."
        )
    if "--helpers" in mend:
        return (
            f"`{mend}` adds joints that keep the shape there and follow by themselves; then "
            f"`{bend}` again. `bmaya undo` takes it back."
        )
    if not saved and not old:
        return f"`{bend} --save FILE` before you edit the weights, then `{bend} --against FILE`."
    if mend:
        return (
            f"`{mend}` gives the whole mesh new weights, those painted by hand too; then "
            f"`{bend} --against FILE`. `bmaya undo` takes it back."
        )
    verts = ",".join(map(str, worst[0]["verts"]))
    return f"`bmaya skin {name} --verts {verts}` prints the weights at the worst place."
