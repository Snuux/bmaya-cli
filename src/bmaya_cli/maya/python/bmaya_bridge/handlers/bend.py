from __future__ import annotations

from typing import Any

from bmaya_bridge import bendreport, motionlayout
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
    worst = bendreport.problem_rows(report, old)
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
        result["against"] = {
            "path": against,
            **changes,
            "better": listing(changes["better"], limit),
            "worse": listing(worse, limit),
        }
    if bool_param(params, "image"):
        told = (worst, result["places"], changes, old, against)
        image, pictured = _bendsheet.draw(measured, *told, width)
        result = {**write(image, "skin"), "pictured": pictured, **result}
    if save:
        result["saved"] = _bend.save(report, save)
    result["next"] = next_step(measured, worst, bool(save), old, worse)
    return result


def next_step(
    measured: _bend.Measured,
    worst: list[dict[str, Any]],
    saved: bool,
    old: bendreport.Report | None,
    worse: list[dict[str, Any]],
) -> str:
    name, missing = measured.report.mesh, measured.body.missing
    bend = f"bmaya skin {name} --bend"
    if missing:
        return f"`{bend} --role {missing[0]}=JOINT` names a joint that was not recognised."
    if not worst or (old and not worse and not saved):
        return f"`{bend} --save FILE` keeps these numbers for the next comparison."
    if worst[0]["issue"] in bendreport.MENDED and "spot" in worst[0]:
        place = worst[0]["place"]
        zone = f"{place}:{worst[0]['spot']}"
        grow = round(measured.skin.radius[place] * unit_per_cm(), 1)
        return (
            f"`bmaya skin {name} --fix {zone} --grow {grow} --bones J,J` gives the worst place new "
            "weights from the skin round it. Name the joints that may pull it; without --bones it "
            "lists those that hold the skin there."
        )
    if not saved and not old:
        return f"`{bend} --save FILE` before you edit the weights, then `{bend} --against FILE`."
    verts = ",".join(map(str, worst[0]["verts"]))
    return f"`bmaya skin {name} --verts {verts}` prints the weights at the worst place."
