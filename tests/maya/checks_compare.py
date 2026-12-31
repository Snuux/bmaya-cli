from __future__ import annotations

from collections.abc import Callable
from typing import Any

import numpy as np
from harness import assert_read_only, call, expect_error, pixels_of
from maya import cmds

RADIUS = 5.0
BOTH_DENT = (1.8, 1.2, 4.5)
NEW_DENT = (-2.8, -1.5, 3.8)


def ball(name: str) -> str:
    return cmds.polySphere(
        name=name, radius=RADIUS, subdivisionsX=40, subdivisionsY=30, constructionHistory=False
    )[0]


def vertex_near(name: str, spot: tuple[float, float, float]) -> int:
    points = np.array(cmds.xform(name + ".vtx[*]", query=True, translation=True))
    gaps = np.linalg.norm(points.reshape(-1, 3) - np.array(spot), axis=1)
    return int(gaps.argmin())


def dent(name: str, spot: tuple[float, float, float]) -> int:
    vertex = vertex_near(name, spot)
    point = f"{name}.vtx[{vertex}]"
    x, y, z = cmds.xform(point, query=True, translation=True)
    cmds.move(x * 0.97, y * 0.97, z * 0.97, point, objectSpace=True)
    return vertex


def compare(name: str, other: str, **params: object) -> dict[str, Any]:
    options: dict[str, Any] = {"views": "front", "max_size": 900, **params}
    return assert_read_only("get_model_views", names=name, compare=other, **options)


def tile(path: str, column: int) -> np.ndarray:
    """The middle of one of the three tiles of the one view, without its label."""
    picture = pixels_of(path)
    return picture[60:250, column * 300 + 55 : column * 300 + 245]


def red(picture: np.ndarray) -> int:
    color = np.array((226, 38, 54))
    return int((np.abs(picture - color).max(axis=2) < 40).sum())


def check_compare_clay() -> str:
    new, source = ball("compare_new"), ball("compare_source")
    cmds.move(30, 0, 0, source)
    cmds.scale(1, 1, 0.4, source)
    try:
        reply = compare(new, source, style="clay")
        assert reply["style"] == "clay" and reply["compare"]["moved"] == [-30, 0, 0], reply
        assert "breaks" not in reply and "fitted" not in reply, reply
        for column in (0, 1):
            picture = tile(reply["path"], column)
            middle = picture[95, 95]
            assert np.ptp(middle) < 12 and 120 < middle.mean() < 235, (column, middle)
        tones = [
            len(np.unique(tile(reply["path"], column)[40:150, 95, 0] // 8)) for column in (0, 1)
        ]
        assert tones[0] > 4 and tones[1] < tones[0], f"the ball and the flattened one: {tones}"
        expect_error(
            "get_model_views",
            "parts, xray, silhouette, clay or zebra",
            names=new,
            compare=source,
            style="wire",
        )
        expect_error("get_model_views", "--row", names=new, compare=source, frames="1,2")
        expect_error(
            "get_model_views", "--shapes", names=new, compare=source, style="zebra", shapes=True
        )
    finally:
        cmds.delete(new, source)
    return "both sides in clay, the rest of the styles and rows refused"


def check_compare_zebra_breaks() -> str:
    new, source = ball("compare_new"), ball("compare_source")
    cmds.move(30, 0, 0, source)
    try:
        dent(source, BOTH_DENT)
        dent(new, BOTH_DENT)
        same = compare(new, source, style="zebra")
        assert same["breaks"]["total"] == 0, same["breaks"]
        assert same["compare"]["breaks"] == {"both": 1}, same["compare"]
        assert red(tile(same["path"], 0)) == 0, "a ring on a break both have"

        vertex = dent(new, NEW_DENT)
        reply = compare(new, source, style="zebra")
        assert reply["breaks"]["total"] == 1 and reply["compare"]["breaks"] == {"both": 1}, reply
        item = reply["breaks"]["items"][0]
        assert item["vertex"] == vertex and item["mesh"] == new and "row" not in item, item
        assert red(tile(reply["path"], 0)) > 30, "no ring on the new side"
        assert red(tile(reply["path"], 1)) == 0, "a ring on the source"

        stripes = [tile(reply["path"], column)[:, :, 1] for column in (0, 1)]
        for column, each in enumerate(stripes):
            assert each.min() < 70 and each.max() > 230, f"side {column} has no stripes"
    finally:
        cmds.delete(new, source)
    return "a dent of both is counted, a dent of the new one alone is listed and ringed"


def check_compare_mark() -> str:
    made = ball("compare_marked")
    try:
        dent(made, BOTH_DENT)
        call("diff_mesh", name=made, mark=True)
        dent(made, NEW_DENT)
        for style in ("clay", "zebra"):
            reply = compare(made, "mark", style=style)
            assert reply["compare"]["second"] == f"{made} (mark)", reply
            changed = np.abs(tile(reply["path"], 0) - tile(reply["path"], 1)).max(axis=2) > 10
            assert changed.sum() > 50, f"{style} draws the mark as the mesh is now"
        assert reply["breaks"]["total"] == 1, reply["breaks"]
        assert reply["compare"]["breaks"] == {"both": 1}, reply["compare"]

        cmds.polySoftEdge(made, angle=0, constructionHistory=False)
        cmds.select(clear=True)
        faceted = compare(made, "mark", style="clay")
        soft = np.abs(np.diff(tile(faceted["path"], 1)[95, 40:150, 0])).max()
        hard = np.abs(np.diff(tile(faceted["path"], 0)[95, 40:150, 0])).max()
        assert hard > soft + 4, f"the mark lost its soft edges: {soft} against {hard}"
    finally:
        cmds.delete(made)
    return "clay and zebra against the mark, which keeps its own normals"


def check_compare_in_place() -> str:
    """Two on each other stay; a strand that moves the box does not move the rest."""
    new, source = ball("compare_new"), ball("compare_source")
    try:
        tip = f"{new}.vtx[{vertex_near(new, (0.0, 0.0, 5.0))}]"
        cmds.move(0, 0, 3, tip, relative=True)
        stayed = compare(new, source, style="silhouette")
        assert "moved" not in stayed["compare"], stayed["compare"]
        assert stayed["compare"]["differ"]["front"] == 0, stayed["compare"]
        cmds.move(30, 0, 0, source)
        apart = compare(new, source, style="silhouette")
        assert apart["compare"]["moved"] == [-30, 0, 1.5], apart["compare"]
    finally:
        cmds.delete(new, source)
    return "two on each other stay, two apart are brought together"


def check_compare_dense() -> str:
    new = cmds.polySphere(name="compare_new", r=5, sx=12, sy=10, ch=False)[0]
    source = cmds.polySphere(name="compare_source", r=5, sx=200, sy=200, ch=False)[0]
    try:
        reply = compare(new, source, max_size=900)
        assert reply["note"] == f"edges left out on {source}: too dense for these tiles", reply
        dark = [int((tile(reply["path"], column).sum(axis=2) < 300).sum()) for column in (0, 1)]
        assert dark[0] > 1000 and dark[0] > 5 * dark[1], f"edges of the two sides: {dark}"
        many = compare(new, source, views="all", style="silhouette", max_size=900)
        assert many["width"] == 1800 and many["height"] < 1300, many
    finally:
        cmds.delete(new, source)
    return "the light mesh keeps its edges beside a dense one; eight views stay readable"


def check_compare_fit() -> str:
    new, source = ball("compare_new"), ball("compare_source")
    cmds.move(30, 0, 0, source)
    try:
        vertex = dent(new, NEW_DENT)
        zone = f"vtx:{vertex}"
        whole = compare(new, source, style="zebra")
        close = compare(new, source, style="zebra", fit=zone)
        assert close["fitted"] == zone, close
        assert np.abs(tile(close["path"], 0) - tile(whole["path"], 0)).mean() > 20, "not framed"
        assert red(tile(close["path"], 0)) > 30, "the ring left the close-up"
        assert red(tile(close["path"], 1)) == 0, "a ring on the source"

        cmds.scale(1, 1, 0.5, source)
        flat = compare(new, source, style="silhouette", views="top", fit=zone)
        wide = compare(new, source, style="silhouette", views="top")
        assert flat["compare"]["differ"]["top"] > 0.5, flat["compare"]
        assert 0.3 < wide["compare"]["differ"]["top"] < 0.7, wide["compare"]
        expect_error("get_model_views", "no_such", names=new, compare=source, fit="no_such")
    finally:
        cmds.delete(new, source)
    return "--fit frames the place of the first on both sides and the overlay"


def check_zone_near_a_vertex() -> str:
    from bmaya_bridge import zonespec
    from bmaya_bridge.handlers import _zone

    made = ball("zone_ball")
    try:
        shape = cmds.listRelatives(made, shapes=True, fullPath=True)[0]
        picked = _zone.vertices(shape, zonespec.parse(f"near:{made}.vtx[57]:0.01"))
        assert picked == [57], picked
    finally:
        cmds.delete(made)
    return "a ball around a vertex is centred on it, not on the object"


def check_near_point() -> str:
    """A ball around a point takes the same vertices as one around a vertex there."""
    made = ball("compare_near")
    cmds.move(7, 0, 0, made)
    try:
        vertex = vertex_near(made, NEW_DENT)
        where = cmds.xform(f"{made}.vtx[{vertex}]", query=True, worldSpace=True, translation=True)
        point = ",".join(f"{value:.4f}" for value in where)
        by_point = call("get_model_views", names=made, views="front", fit=f"near:{point}:2")
        by_vertex = call(
            "get_model_views", names=made, views="front", fit=f"near:{made}.vtx[{vertex}]:2"
        )
        assert by_point["size"] == by_vertex["size"] and by_point["size"][1] < 6, by_point
        many = "vtx:" + ",".join(str(number) for number in range(200))
        listed = call("get_model_views", names=made, views="front", fit=many)
        assert listed["fitted"] == "vtx:0,1,2,3,4,... (200 vertices)", listed["fitted"]
    finally:
        cmds.delete(made)
    return "near:X,Y,Z:R frames as near:vertex:R does; a long list is shortened in the reply"


def check_diff_span() -> str:
    """A spike on one strip, another strip close by that is all off: the spike stays narrow."""

    def strips(name: str) -> str:
        made = [
            cmds.polyPlane(w=40, h=1, sx=40, sy=2, ch=False, name=f"{name}{index}")[0]
            for index in range(2)
        ]
        cmds.move(0, 0, 1.5, made[1])
        return cmds.polyUnite(made, ch=False, name=name)[0]

    new, source = strips("span_new"), strips("span_source")
    try:
        cmds.polyTriangulate(source, ch=False)
        points = np.array(
            cmds.xform(source + ".vtx[*]", query=True, worldSpace=True, translation=True)
        ).reshape(-1, 3)
        far = [f"{source}.vtx[{number}]" for number in np.flatnonzero(points[:, 2] > 0.8)]
        cmds.move(0, 0.6, 0, far, relative=True)
        spike = int(np.linalg.norm(points - (0.0, 0.0, 0.0), axis=1).argmin())
        cmds.move(0, 1, 0, f"{source}.vtx[{spike}]", relative=True)

        reply = call("diff_mesh", name=new, against=source)
        worst = reply["worst"]["items"][0]
        assert abs(worst["distance"] - 1.0) < 0.05 and worst["from"] == source, worst
        assert worst["span"] < 4, worst
        assert f"is on {source}" in reply["issues"][0], reply["issues"]
    finally:
        cmds.delete(new, source)
    return "a spike beside a strip that is all off is reported as wide as the spike"


def check_worst_names_one_place() -> str:
    """`vertex_off` is how far the named vertex is from `at`, where the distance is measured."""
    new, source = ball("off_new"), ball("off_source")
    try:
        cmds.polyTriangulate(source, ch=False)
        dent = f"{source}.vtx[{vertex_near(source, NEW_DENT)}]"
        cmds.move(0, -1, 0, dent, relative=True)
        reply = call("diff_mesh", name=new, against=source)
        for row in reply["worst"]["items"]:
            vertex = cmds.xform(f"{new}.vtx[{row['vertex']}]", query=True, ws=True, t=True)
            apart = float(np.linalg.norm(np.subtract(vertex, row["at"])))
            assert abs(apart - row["vertex_off"]) < 0.02, (row, apart)
            said = f"vertex {row['vertex']}"
            said = f"{row['vertex_off']} cm from {said}" if row["vertex_off"] else f"at {said}"
            assert any(said in issue for issue in reply["issues"]), (said, reply["issues"])
    finally:
        cmds.delete(new, source)
    return "vertex_off is the gap between the vertex and the point measured"


def check_scene_sets() -> str:
    cube = cmds.polyCube(name="set_box", ch=False)[0]
    faces = cmds.sets(f"{cube}.f[0:2]", f"{cube}.f[5]", name="set_faces")
    both = cmds.sets([cube], name="set_objects")
    empty = cmds.sets(empty=True, name="set_empty")
    try:
        found = assert_read_only("get_scene_info", query="set_")["sets"]
        entries = {entry["name"]: entry for entry in found["items"]}
        assert found["total"] == 3 and set(entries) == {faces, both, empty}, found
        assert (entries[faces]["count"], entries[faces]["of"]) == (4, "faces"), entries
        assert entries[faces]["on"]["total"] == 1, entries
        assert (entries[both]["count"], entries[both]["of"]) == (1, "objects"), entries
        assert entries[empty]["count"] == 0 and "of" not in entries[empty], entries
        first = call("get_scene_info", limit=1)["sets"]
        assert first["shown"] == 1 and first["total"] >= 3, first
        names = [entry["name"] for entry in call("get_scene_info")["sets"]["items"]]
        assert not any("default" in name or "initial" in name for name in names), names
        assert "sets" not in call("get_scene_info", node_type="mesh")
    finally:
        cmds.delete(cube, faces, both, empty)
    return "the sets somebody made: count, kind, nodes; defaults and shading groups left out"


CHECKS: list[tuple[str, Callable[[], str]]] = [
    ("compare clay", check_compare_clay),
    ("compare zebra breaks", check_compare_zebra_breaks),
    ("compare mark styles", check_compare_mark),
    ("compare fit", check_compare_fit),
    ("compare in place", check_compare_in_place),
    ("compare dense", check_compare_dense),
    ("near point", check_near_point),
    ("diff span", check_diff_span),
    ("diff worst place", check_worst_names_one_place),
    ("scene sets", check_scene_sets),
    ("zone near vertex", check_zone_near_a_vertex),
]
