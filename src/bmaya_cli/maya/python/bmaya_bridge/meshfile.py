"""The mesh data file: its shape and the checks a file passes before it reaches a scene. No maya
import; `bmaya guide code` shows the format to whoever reads or writes one."""

from __future__ import annotations

import json
import math
from typing import Any, TypeVar

from bmaya_bridge.errors import BridgeError
from bmaya_bridge.skeleton import CM_PER_UNIT

FORMAT = "bmaya-mesh"
VERSION = 1
SPACE = "object; world = [x y z 1] @ matrix, the 4x4 matrix row by row"
AXES = ("y", "z")
HINT = (
    "Write the file with `bmaya export FILE.json MESH` and keep its shape; "
    "`bmaya guide code` shows it."
)


def single(value: float) -> float:
    """The shortest-enough decimal that reads back as the same 32-bit float, as Maya keeps one."""
    return float(f"{value:.9g}") + 0.0


def bad(where: str, why: str) -> BridgeError:
    return BridgeError(f"Bad mesh file: {where} {why}.", hint=HINT)


Kind = TypeVar("Kind")


def of_type(value: object, kind: type[Kind], where: str) -> Kind:
    if not isinstance(value, kind):
        names = {dict: "an object", list: "a list", str: "a string", bool: "true or false"}
        raise bad(where, f"is not {names[kind]}")
    return value


def number(value: object, where: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise bad(where, "is not a finite number")
    return float(value)


def numbers(value: object, size: int, where: str) -> list[float]:
    found = of_type(value, list, where)
    if len(found) != size:
        raise bad(where, f"holds {len(found)} numbers instead of {size}")
    return [number(item, where) for item in found]


def index(value: object, count: int, where: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value < count:
        raise bad(where, f"is {value!r}, not a number from 0 to {count - 1}")
    return value


def name_of(entry: dict[str, Any], where: str) -> str:
    name = of_type(entry.get("name"), str, f"{where}.name")
    if not name.strip():
        raise bad(f"{where}.name", "is empty")
    return name


def unique(names: list[str], where: str) -> None:
    seen: set[str] = set()
    for name in names:
        if name in seen:
            raise bad(where, f"names '{name}' twice")
        seen.add(name)


def check_faces(mesh: dict[str, Any], count: int, where: str) -> list[list[int]]:
    faces = of_type(mesh.get("faces"), list, f"{where}.faces")
    if not faces:
        raise bad(f"{where}.faces", "holds no face")
    for at, face in enumerate(faces):
        spot = f"{where}.faces[{at}]"
        of_type(face, list, spot)
        if len(face) < 3:
            raise bad(spot, "has fewer than 3 corners")
        for vertex in face:
            index(vertex, count, spot)
        if len(set(face)) != len(face):
            raise bad(spot, "names a vertex twice")
    return faces


def check_uv_sets(mesh: dict[str, Any], faces: list[list[int]], where: str) -> None:
    sets = of_type(mesh.get("uv_sets"), list, f"{where}.uv_sets")
    names = []
    for at, entry in enumerate(sets):
        spot = f"{where}.uv_sets[{at}]"
        of_type(entry, dict, spot)
        names.append(name_of(entry, spot))
        uvs = of_type(entry.get("uvs"), list, f"{spot}.uvs")
        for uv in uvs:
            numbers(uv, 2, f"{spot}.uvs")
        corners = of_type(entry.get("faces"), list, f"{spot}.faces")
        if len(corners) != len(faces):
            raise bad(f"{spot}.faces", f"lists {len(corners)} faces, the mesh has {len(faces)}")
        for face, ids in enumerate(corners):
            of_type(ids, list, f"{spot}.faces[{face}]")
            if ids and len(ids) != len(faces[face]):
                raise bad(f"{spot}.faces[{face}]", "needs a UV per corner of the face, or none")
            for uv in ids:
                index(uv, len(uvs), f"{spot}.faces[{face}]")
    unique(names, f"{where}.uv_sets")
    current = mesh.get("uv_current")
    if names and current not in names:
        raise bad(f"{where}.uv_current", f"is {current!r}, not one of the UV sets")


def check_edges(mesh: dict[str, Any], faces: list[list[int]], where: str) -> None:
    edges = {frozenset((face[at - 1], vertex)) for face in faces for at, vertex in enumerate(face)}
    hard = of_type(mesh.get("hard_edges"), list, f"{where}.hard_edges")
    for at, pair in enumerate(hard):
        spot = f"{where}.hard_edges[{at}]"
        if not isinstance(pair, list) or len(pair) != 2 or frozenset(pair) not in edges:
            raise bad(spot, f"is {pair!r}, not the two vertices of an edge")


def check_materials(mesh: dict[str, Any], faces: list[list[int]], where: str) -> None:
    materials = of_type(mesh.get("materials"), list, f"{where}.materials")
    for at, entry in enumerate(materials):
        spot = f"{where}.materials[{at}]"
        of_type(entry, dict, spot)
        name_of(entry, spot)
        if "color" in entry:
            color = numbers(entry["color"], 3, f"{spot}.color")
            if not all(0.0 <= channel <= 1.0 for channel in color):
                raise bad(f"{spot}.color", "goes outside 0 to 1")
        of_type(entry.get("texture", ""), str, f"{spot}.texture")
    used = of_type(mesh.get("face_materials"), list, f"{where}.face_materials")
    if len(used) != len(faces):
        raise bad(f"{where}.face_materials", f"lists {len(used)} faces, the mesh has {len(faces)}")
    for at, value in enumerate(used):
        if value != -1:
            index(value, len(materials), f"{where}.face_materials[{at}]")


def check_blend_shapes(mesh: dict[str, Any], count: int, where: str) -> None:
    nodes = of_type(mesh.get("blend_shapes"), list, f"{where}.blend_shapes")
    for at, node in enumerate(nodes):
        spot = f"{where}.blend_shapes[{at}]"
        of_type(node, dict, spot)
        of_type(node.get("node"), str, f"{spot}.node")
        targets = of_type(node.get("targets"), list, f"{spot}.targets")
        names = []
        for place, target in enumerate(targets):
            here = f"{spot}.targets[{place}]"
            of_type(target, dict, here)
            names.append(name_of(target, here))
            number(target.get("weight"), f"{here}.weight")
            verts = of_type(target.get("verts"), list, f"{here}.verts")
            offsets = of_type(target.get("offsets"), list, f"{here}.offsets")
            if len(verts) != len(offsets):
                raise bad(here, f"has {len(verts)} verts and {len(offsets)} offsets")
            for vertex in verts:
                index(vertex, count, f"{here}.verts")
            if len(set(verts)) != len(verts):
                raise bad(f"{here}.verts", "names a vertex twice")
            for offset in offsets:
                numbers(offset, 3, f"{here}.offsets")
        unique(names, f"{spot}.targets")


def check(data: object) -> dict[str, Any]:
    """The whole file, or a BridgeError that names the first thing wrong in it."""
    data = of_type(data, dict, "the file")
    if data.get("format") != FORMAT:
        raise bad("format", f"is {data.get('format')!r}, not '{FORMAT}'")
    if data.get("version") != VERSION:
        raise bad("version", f"is {data.get('version')!r}; this bmaya reads {VERSION}")
    if data.get("unit") not in CM_PER_UNIT:
        raise bad("unit", f"is {data.get('unit')!r}, not one of {', '.join(CM_PER_UNIT)}")
    if data.get("up") not in AXES:
        raise bad("up", f"is {data.get('up')!r}, not y or z")
    meshes = of_type(data.get("meshes"), list, "meshes")
    if not meshes:
        raise bad("meshes", "holds no mesh")
    for at, mesh in enumerate(meshes):
        where = f"meshes[{at}]"
        of_type(mesh, dict, where)
        name_of(mesh, where)
        numbers(mesh.get("matrix"), 16, f"{where}.matrix")
        points = of_type(mesh.get("points"), list, f"{where}.points")
        for point in points:
            numbers(point, 3, f"{where}.points")
        faces = check_faces(mesh, len(points), where)
        check_uv_sets(mesh, faces, where)
        check_edges(mesh, faces, where)
        check_materials(mesh, faces, where)
        check_blend_shapes(mesh, len(points), where)
    return data


def load(path: str) -> dict[str, Any]:
    try:
        with open(path, encoding="utf-8-sig") as handle:
            data = json.load(handle)
    except OSError as exc:
        raise BridgeError(f"Cannot read {path}: {exc.strerror}.", hint="Check the path.") from exc
    except ValueError as exc:
        raise BridgeError(f"Bad mesh file: not JSON ({exc}).", hint=HINT) from exc
    return check(data)
