"""`bmaya uv NAME ... --pack`: the UV shells of one or several meshes laid into one square."""

from __future__ import annotations

import math
import time
from collections.abc import Sequence
from typing import Any, NamedTuple

from maya import cmds

from bmaya_bridge import packing, softrender, uvcheck
from bmaya_bridge.errors import BridgeError
from bmaya_bridge.handlers import _images, _uvwrite
from bmaya_bridge.handlers._common import (
    bool_param,
    display_name,
    few,
    float_param,
    hex_color,
    int_param,
    listing,
    rnd,
    select_only,
    text_param,
    undo_off,
)
from bmaya_bridge.handlers._sampling import up_index
from bmaya_bridge.handlers.mesh import target_meshes, transform_of
from bmaya_bridge.handlers.uv import (
    SHEET,
    Measured,
    file_nodes,
    layout_tile,
    measured,
    overlap_faces,
    pick_set,
    read_layout,
    refuse_too_many,
    shell_densities,
    texture_size,
    uv_report,
)
from bmaya_bridge.uvcheck import Layout, Shell, Vec

# The gap in texels on a texture up to PADDING_SIZE; a larger one keeps the same share.
PADDING = 4.0
PADDING_SIZE = 1024
MOST_PADDING = 1.0 / 32.0
SHORT_BY = 0.05
MESHES_SHOWN = 30
NAMES_SHOWN = 8
LOW_COVERAGE = 0.4
LONG = 0.9
MUCH_PADDING = 0.25
STACK_SIZE = 256
# With more of its surface than this on shells without UV area, a mesh has no layout to pack.
MOST_COLLAPSED = 0.5


class Target(NamedTuple):
    """One mesh to pack; `layout` has the points of its rest shape as they stand in the scene."""

    shape: str
    name: str
    base: _uvwrite.Base
    layout: Layout


def read_target(shape: str, wanted: str) -> Target:
    name = display_name(transform_of(shape))
    _uvwrite.refuse_unfit(shape, name)
    uv_set = pick_set(shape, wanted)
    base = _uvwrite.base_of(shape, uv_set)
    layout = read_layout(shape, uv_set, _uvwrite.mesh_at(base.entry), world=True)
    if not any(layout.face_uvs):
        raise BridgeError(
            f"'{name}' has no UVs in {uv_set}.",
            hint=f"Unwrap it first: bmaya uv {name} --unwrap --set {uv_set}.",
        )
    if not all(math.isfinite(u) and math.isfinite(v) for u, v in layout.uvs):
        raise BridgeError(
            f"Some UVs of '{name}' are not numbers.",
            hint=f"Make a new layout: bmaya uv {name} --unwrap --set {uv_set}.",
        )
    return Target(shape, name, base, layout)


def chosen_shapes(names: str) -> list[str]:
    """The meshes under the names, one of each set of instances: those share their UVs."""
    shapes = target_meshes(names)[0] if names else []
    if not shapes:
        raise BridgeError("No mesh to pack.", hint="bmaya uv NAME --pack -o layout.png")
    first: dict[str, str] = {}
    for shape in shapes:
        first.setdefault(cmds.ls(shape, uuid=True)[0], shape)
    return list(first.values())


def factors_of(items: Sequence[str], targets: list[Target]) -> list[dict[int, float]]:
    """How much longer each shell is asked to be, by mesh and shell number."""
    factors: list[dict[int, float]] = [{} for _ in targets]
    names = few([target.name for target in targets], NAMES_SHOWN)
    for item in items:
        scale = packing.parse_scale(item)
        picked = list(range(len(targets)))
        if scale.mesh:
            ids = {cmds.ls(shape, uuid=True)[0] for shape in target_meshes(scale.mesh)[0]}
            picked = [
                at
                for at, target in enumerate(targets)
                if cmds.ls(target.shape, uuid=True)[0] in ids
            ]
            if not picked:
                raise BridgeError(
                    f"--scale {item}: '{scale.mesh}' is not one of the meshes to pack.",
                    hint=f"They are: {names}.",
                )
        if scale.shell is not None and len(picked) > 1:
            raise BridgeError(
                f"--scale {item}: shell {scale.shell} of which mesh?",
                hint=f"Name it, like {targets[picked[0]].name}:{scale.shell}={scale.factor:g}. "
                f"The meshes are: {names}.",
            )
        for at in picked:
            count = len(uvcheck.shell_faces(targets[at].layout.face_uvs))
            if scale.shell is not None and scale.shell >= count:
                raise BridgeError(
                    f"--scale {item}: '{targets[at].name}' has no shell {scale.shell}.",
                    hint=f"Its shells are 0 to {count - 1}: bmaya uv {targets[at].name} lists "
                    "them with their boxes.",
                )
            shells = range(count) if scale.shell is None else [scale.shell]
            for shell in shells:
                factors[at][shell] = factors[at].get(shell, 1.0) * scale.factor
    return factors


def padding_of(params: dict[str, Any], size: int) -> float:
    asked = float_param(params, "padding")
    if asked is None:
        return min(PADDING * max(1.0, size / PADDING_SIZE), MOST_PADDING * size)
    if not asked > 0.0:
        raise BridgeError(
            f"--padding {asked:g} leaves no gap between the shells.",
            hint="Give the texels between them, more than 0: --padding 4.",
        )
    return asked


def up_of(params: dict[str, Any]) -> Vec | None:
    if not bool_param(params, "upright"):
        return None
    return (0.0, 0.0, 1.0) if up_index() == 2 else (0.0, 1.0, 0.0)


def laid_out(
    layouts: list[Layout],
    size: int,
    padding: float,
    up: Vec | None,
    factors: Sequence[dict[int, float]] = (),
) -> packing.Packed:
    packed = packing.pack(layouts, padding / size, factors, up)
    if packed is None:
        count = sum(len(uvcheck.shell_faces(layout.face_uvs)) for layout in layouts)
        raise BridgeError(
            f"{count} shells with {padding:g} texels between them do not fit on a texture of "
            f"{size}.",
            hint="Give a larger --size or a smaller --padding. The old layout is as it was.",
        )
    return packed


def refuse_collapsed(targets: list[Target], packed: packing.Packed) -> None:
    for at, target in enumerate(targets):
        lost = {shell for mesh, shell in packed.collapsed if mesh == at}
        areas = [shell.area for shell in shells_of(target.layout)] if lost else []
        if sum(areas[shell] for shell in lost) > MOST_COLLAPSED * sum(areas):
            raise BridgeError(
                f"The shells of '{target.name}' are points or lines in UV, as for a palette "
                "texture: there is nothing to pack, and a pack would lose the colors.",
                hint=f"For a layout to paint on: bmaya uv {target.name} --unwrap "
                f"--set {target.layout.uv_set}.",
            )


def shell_name(name: str, shell: int) -> str:
    return f"shell {shell} of '{name}'"


def pack_issues(
    packed: packing.Packed, names: list[str], padding: float, gap: float | None
) -> list[str]:
    issues = []
    if gap is not None and gap < padding - SHORT_BY:
        issues.append(f"shells are {rnd(gap, 2)} texels apart, not the {padding:g} asked for")
    if packed.collapsed:
        at, shell = packed.collapsed[0]
        issues.append(
            f"{len(packed.collapsed)} shells have no area in UV, {shell_name(names[at], shell)} "
            f"for one: bmaya uv {names[at]} --unwrap makes a new layout"
        )
    return issues


def held_back(
    layouts: list[Layout], names: list[str], size: int, padding: float, coverage: float
) -> str:
    """What keeps the shells small when most of the square stays empty."""
    if coverage >= LOW_COVERAGE:
        return ""
    sides = []
    for name, layout in zip(names, layouts, strict=True):
        for index, shell in enumerate(shells_of(layout)):
            left, low, right, high = shell.box
            sides.append((max(right - left, high - low), shell_name(name, index)))
    longest, which = max(sides)
    border = sum(
        math.dist(layout.uvs[one], layout.uvs[two])
        for layout in layouts
        for one, two in uvcheck.border_segments(layout.face_uvs)
    )
    share = f"only {100.0 * coverage:.0f}% of the square is covered"
    if longest > LONG:
        return (
            f"{share}: {which} is as long as the whole square, so nothing can grow. Seams across "
            "it would help"
        )
    if border * padding / size / 2.0 > MUCH_PADDING:
        return (
            f"{share}: the padding takes much of the rest. A larger --size or a smaller "
            "--padding leaves more to the shells"
        )
    return ""


def shells_of(layout: Layout) -> list[Shell]:
    return uvcheck.shells(layout.uvs, layout.face_uvs, layout.points, layout.face_points)


def stacked(layout: Layout) -> list[tuple[int, int]]:
    """The pairs of shells that lie on each other."""
    uvs, faces = layout.uvs, layout.face_uvs
    if not uvcheck.overlap_share(uvs, faces):
        return []
    used = [uvs[uv] for ids in faces for uv in ids]
    left, low = min(u for u, _ in used), min(v for _, v in used)
    wide = max(max(u for u, _ in used) - left, max(v for _, v in used) - low)
    inside = [((u - left) / wide, (v - low) / wide) for u, v in uvs]
    owner = [0] * len(faces)
    for shell, members in enumerate(uvcheck.shell_faces(faces)):
        for face in members:
            owner[face] = shell
    pairs = uvcheck.raster(inside, faces, owner, STACK_SIZE).pairs
    return sorted((one, two) for one, two in pairs if one != two)


def stacked_issue(targets: list[Target]) -> list[str]:
    """Shells that lay on each other, which a mirrored half or a repeated part may want."""
    count = 0
    example = ""
    for target in targets:
        pairs = stacked(target.layout)
        if pairs:
            count += len({shell for pair in pairs for shell in pair})
            one, two = pairs[0]
            example = example or f"shells {one} and {two} of '{target.name}'"
    if not count:
        return []
    return [
        f"{count} shells lay on others of their mesh before ({example} for one) and have places "
        "of their own now: `bmaya undo` if they were meant to share"
    ]


def packed_summary(
    meshes: int,
    islands: int,
    density: float,
    coverage: float,
    gap: float | None,
    size: int,
    seconds: float,
) -> dict[str, Any]:
    return {
        "meshes": meshes,
        "islands": islands,
        "density": rnd(density, 2),
        "coverage": rnd(coverage, 4),
        "padding": rnd(gap, 2) if gap is not None else None,
        "size": size,
        "seconds": seconds,
    }


def least(*gaps: float | None) -> float | None:
    return min((gap for gap in gaps if gap is not None), default=None)


def joined(layouts: list[Layout]) -> Layout:
    whole = Layout("", [], [], [], [])
    for layout in layouts:
        uv, point = len(whole.uvs), len(whole.points)
        whole.face_uvs.extend([uv + each for each in ids] for ids in layout.face_uvs)
        whole.face_points.extend([point + each for each in ids] for ids in layout.face_points)
        whole.uvs.extend(layout.uvs)
        whole.points.extend(layout.points)
    return whole


def draw_joined(
    layouts: list[Layout], names: list[str], whole: Layout, found: Measured, tile: int
) -> dict[str, Any]:
    """The square with a color per mesh, and their names under it."""
    starts = []
    count = 0
    for layout in layouts:
        starts.append(count)
        count += len(layout.face_uvs)
    colors = []
    for shell in found.shells:
        mesh = sum(1 for start in starts if start <= shell.faces[0]) - 1
        colors.append(softrender.part_color(mesh))
    canvas = int(math.sqrt(len(found.raster.owner)))
    overlaps = overlap_faces(found.raster, whole, canvas)
    image = layout_tile(whole, found, colors, overlaps, tile, "")
    legend = [
        {"name": name, "color": hex_color(softrender.part_color(index))}
        for index, name in enumerate(names[:MESHES_SHOWN])
    ]
    if len(names) > MESHES_SHOWN:
        legend.append({"name": f"and {len(names) - MESHES_SHOWN} more", "color": ""})
    path = _images.new_image_path("uv")
    footer = _images.legend_strip(legend, tile, tile)
    width, height = _images.compose_sheet([("", image)], 1, (tile, tile), path, footer)
    return {"path": path, "width": width, "height": height}


def joint_report(
    params: dict[str, Any],
    targets: list[Target],
    layouts: list[Layout],
    size: int,
    padding: float,
    packed: packing.Packed,
    seconds: float,
) -> dict[str, Any]:
    whole = joined(layouts)
    found = measured(whole, size, max(uvcheck.PADDING_CAP, 2.0 * padding))
    gap = least(found.between, found.edge)
    names = [target.name for target in targets]
    meshes = []
    bare = []
    for name, layout in zip(names, layouts, strict=True):
        shells = shells_of(layout)
        meshes.append(
            {
                "name": name,
                "set": layout.uv_set,
                "shells": len(shells),
                "density": shell_densities(shells, size),
                "hash": uvcheck.fingerprint(layout.uvs, layout.face_uvs),
            }
        )
        if not all(layout.face_uvs):
            bare.append(name)
    issues = []
    if bare:
        without = sum(1 for ids in whole.face_uvs if not ids)
        issues.append(f"{without} faces have no UVs, in {few(bare, NAMES_SHOWN)}")
    if found.overlap:
        issues.append(uvcheck.overlap_issue(found.overlap))
    result = {
        "meshes": listing(meshes, MESHES_SHOWN),
        "overlap": found.overlap,
        "unit": cmds.currentUnit(query=True, linear=True),
        "packed": packed_summary(
            len(targets), len(found.shells), packed.scale * size, found.coverage, gap, size, seconds
        ),
        "issues": issues + pack_issues(packed, names, padding, gap),
    }
    if params.get("image"):
        tile = int_param(params, "max_size", SHEET, 400, 4000)
        result.update(draw_joined(layouts, names, whole, found, tile))
    return result


def pack_uv(params: dict[str, Any]) -> dict[str, Any]:
    started = time.perf_counter()
    shapes = chosen_shapes(text_param(params, "names"))
    refuse_too_many(*shapes)
    targets = [read_target(shape, text_param(params, "uv_set")) for shape in shapes]
    size = int_param(params, "size", 0, 16, 8192) or max(
        texture_size(file_nodes(shape)) for shape in shapes
    )
    padding = padding_of(params, size)
    factors = factors_of(params.get("scale") or [], targets)
    before = stacked_issue(targets)
    packed = laid_out([target.layout for target in targets], size, padding, up_of(params), factors)
    refuse_collapsed(targets, packed)

    selection = cmds.ls(selection=True, long=True) or []
    _uvwrite.write_layouts(
        [
            _uvwrite.Rewrite(
                target.shape, target.base, target.layout.uv_set, uvs, target.layout.face_uvs
            )
            for target, uvs in zip(targets, packed.uvs, strict=True)
        ]
    )
    seconds = round(time.perf_counter() - started, 2)
    layouts = [
        target.layout._replace(uvs=uvs) for target, uvs in zip(targets, packed.uvs, strict=True)
    ]
    with undo_off():
        # A polyMapCut node adds its edges to the selection when it first runs.
        select_only(selection)
        if len(targets) > 1:
            report = joint_report(params, targets, layouts, size, padding, packed, seconds)
        else:
            report = one_report(params, targets[0], layouts[0], size, padding, packed, seconds)
    names = [target.name for target in targets]
    limit = held_back(layouts, names, size, padding, report["packed"]["coverage"])
    report["issues"] += [*before, limit] if limit else before
    return report


def one_report(
    params: dict[str, Any],
    target: Target,
    layout: Layout,
    size: int,
    padding: float,
    packed: packing.Packed,
    seconds: float,
) -> dict[str, Any]:
    asked = {"name": target.shape, "uv_set": layout.uv_set, "size": size, "padding": padding}
    report = uv_report({**params, **asked}, _uvwrite.mesh_at(target.base.entry))
    gap = least(report["padding"]["between"], report["padding"]["edge"])
    coverage = report["coverage"]
    report["packed"] = packed_summary(
        1, report["shells"]["total"], packed.scale * size, coverage, gap, size, seconds
    )
    report["issues"] += pack_issues(packed, [target.name], padding, gap)
    return report
