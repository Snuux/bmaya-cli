"""What to do about each kind of problem a wrap reports: a command, or that none will help."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import numpy as np

if TYPE_CHECKING:
    from bmaya_bridge.wrapping.mesh import Points

FEW_FACES = 12
"""So many flipped faces at fingertips and toes are common and nothing to mend."""

PIN = (
    "pin it: `bmaya wrap {pair} --add spot=vtx:{vertex} -o pairs.png`, move the landing with "
    "--set spot=crop:U,V (or keep it with --accept spot), then wrap again"
)
FACING = (
    "facing the other way, --flip; another size, --scale; TARGET stood right already, --in-place"
)
ASIDE = "TARGET stands elsewhere, leave --in-place out"
OWN_POINT = (
    "{near} stands right there and may be the cause. Look: `bmaya wrap {pair} --points --only "
    "{near} -o pairs.png`. Not one place on BASE and on TARGET: move it with --set, or --remove "
    "it, and wrap again. Only then add another point."
)
BY_POINTS = ("flipped", "skewed", "uneven")
"""The kinds a point put in a wrong place causes itself."""
BESIDE = 0.05
"""A set point is named beside a problem within this share of BASE's diagonal: 9 cm on a body, the
width of a hand."""
ADVICE = {
    "loose": (
        "Much of BASE stays off TARGET: it was placed wrong, or the poses differ. Look at both: "
        "`bmaya wrap {pair} --points --show overview -o both.png`. {placing}; another pose, "
        "--add body or --add hands."
    ),
    "parts": (
        "BASE is made of separate parts and TARGET has no part of its own for most of them, so "
        "they were laid as pieces of one skin. Points do not help: wrap a BASE made as one "
        "shell, or cut TARGET into the same parts first."
    ),
    "coarse": (
        "TARGET has relief smaller than the polygons of BASE there: the vertices lie on it, the "
        "polygons between them cannot. Points do not help: subdivide BASE, or wrap onto a smoothed "
        "copy of TARGET."
    ),
    "folds": (
        "TARGET's folds are {width:g} wide there, from ridge to ridge, and BASE's polygons "
        "{polygon:g} across them. Points do not help, nor against the other problems there: cut "
        "the polygons of BASE across the folds {times} times finer (in a copy: "
        "`cmds.polySubdivideFacet(COPY, subdMethod=1, divisionsU={times}, divisionsV=1)`; when "
        "`bmaya views COPY --style wire` shows the new edges lying across the folds, not along "
        "them, V instead of U), and wrap the copy."
    ),
    "deep folds": (
        "TARGET's folds are {width:g} wide there, from ridge to ridge, and hold {surface:g} times "
        "the surface of BASE: too deep and narrow. Do not subdivide BASE, a finer one tears in "
        "them, and points do not help. Wrap onto a copy of TARGET smoothed until the folds are "
        "gone (`for _ in range(20): cmds.polyAverageVertex(COPY, iterations=10)`; its open ends "
        "draw back, so scale it back to its old length) and bake the folds into a normal map, or "
        "model folds in BASE first, as many as TARGET has."
    ),
    "mark": (
        "The wrap could not reach {marks}: the landing is off TARGET's skin or fights the points "
        "around it. `bmaya wrap {pair} --points -o pairs.png` shows it; move it with --set or "
        "drop it with --remove."
    ),
    "far": (
        "TARGET has nothing where these vertices are, or has it elsewhere. Elsewhere: {pin}. "
        "Nothing, as under the neck of a head cut off at the jaw: keep the part where it is on "
        "BASE with --hold, or in BASE's shape and moving along with --free, and a set of its faces."
    ),
    "edge": (
        "An open edge of BASE (a hem, a lip, a lid) stops beside the edge of TARGET it belongs to. "
        "Lead it with a line: two or three points along the edge on both meshes, joined with "
        "--line NAME=A,B,C (`bmaya guide wrap`, Points). BASE goes on past that edge, a longer "
        "neck or sleeve: --hold that part instead."
    ),
    "uncovered": (
        "TARGET goes on where BASE did not follow. A part of the shape: {pin}, at its end. "
        "Something BASE has no polygons for (hair, a prop, clothes): delete it from TARGET, or "
        "let it be."
    ),
    "flipped": (
        "A part of BASE went onto the wrong side of TARGET, or fingers went to the wrong ones. "
        "Find points by shape: `bmaya wrap {pair} --add body -o pairs.png` (--add hands for "
        "hands), check the names on the sheet, --accept all, then wrap again. Another place: "
        "{pin}."
    ),
    "few flipped": (
        "{faces} faces, most often in a crease too deep for the polygons of BASE: an armpit, under "
        "a big chest. Zoom in at `centre`; when one shows: {pin}, or relax these vertices by hand."
    ),
    "lining": (
        "TARGET has one side of this cloth only, and here the other side came through it or lost "
        "its thickness: a fold tighter than the cloth is thick. Points do not help: relax the "
        "inner side by hand there, make BASE thinner, or give TARGET an inner side."
    ),
    "skewed": (
        "The faces had to stretch one way. A feature landed beside its place: {pin}. All "
        "features are right: BASE is too coarse for the change here, points do not help, add "
        "loops to BASE."
    ),
    "uneven": (
        "Big faces next to small ones. A feature landed beside its place: {pin}. All features "
        "are right: the proportions differ this much, points do not help, relax the spot by hand."
    ),
}
"""By kind, the ones that cause the others first. INSTEAD are no kinds: what is said for
`coarse` or `flipped` when more is known."""
INSTEAD = ("folds", "deep folds", "few flipped")


def fixes(summary: dict[str, Any], pair: str, in_place: bool) -> list[dict[str, str]]:
    """One entry per kind of problem. `pair` is BASE, TARGET and how TARGET was placed, as the
    caller gave them."""
    problems = summary["problems"]
    faces = summary["quality"]["flipped"]
    folds = summary.get("folds", {})
    marks = [
        problem.get("point", "a point of a line")
        for problem in problems
        if problem["kind"] == "mark"
    ]

    out = []
    for kind in sorted({problem["kind"] for problem in problems}, key=list(ADVICE).index):
        worst = next(problem for problem in problems if problem["kind"] == kind)
        vertex = worst.get("worst", 0)
        entry = kind
        if kind == "flipped" and faces <= FEW_FACES:
            entry = "few flipped"
        if kind == "coarse" and folds:
            entry = "folds" if folds["times"] else "deep folds"
        near = [name for each in problems if each["kind"] == kind for name in each.get("near", [])]
        text = OWN_POINT if near else ADVICE[entry]
        do = text.format(
            near=",".join(dict.fromkeys(near)),
            pair=pair,
            pin=PIN.format(pair=pair, vertex=vertex),
            placing=ASIDE if in_place else FACING,
            marks=", ".join(dict.fromkeys(marks)),
            faces=faces,
            **folds,
        )
        out.append({"kind": kind, "do": do})
    return out


def name_near(problems: list[dict[str, Any]], spots: dict[str, Points], diagonal: float) -> None:
    """Names the set points beside each problem that a point in a wrong place causes; `spots` is
    where they are on the result."""
    for problem in problems:
        if problem["kind"] not in BY_POINTS:
            continue
        centre = np.array(problem["centre"])
        near = [
            name for name, at in spots.items() if np.linalg.norm(at - centre) < BESIDE * diagonal
        ]
        if near:
            problem["near"] = near


def stands(summary: dict[str, Any], pair: str) -> str:
    """Where the new mesh is, when TARGET was moved for the wrap and the two no longer meet."""
    if "mesh" not in summary or summary["stands_at"] == "target" or not summary["target_moved"]:
        return ""
    return (
        "The result stands at BASE, in BASE's size, not where TARGET is in the scene: "
        f"`bmaya wrap {pair} --on-target` puts it onto TARGET (to carry colors or textures over)."
    )
