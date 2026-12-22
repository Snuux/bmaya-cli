"""Meshes, skeleton, animations and textures of a glTF 2.0 file (.gltf or .glb)."""

from __future__ import annotations

import base64
import json
import struct
from pathlib import Path
from typing import Any

from bmaya_cli.contents import (
    WEIGHT_EPSILON,
    Contents,
    Joint,
    Layout,
    Mesh,
    ModelFileError,
    Take,
    Texture,
    flat_triangles,
    shared_gap,
)
from bmaya_cli.matrix import (
    Matrix,
    column_major,
    identity,
    inverse_affine,
    multiply,
    position_and_axes,
    quaternion,
    scaling,
    translation,
)

GLB_MAGIC = b"glTF"
JSON_CHUNK = 0x4E4F534A
BIN_CHUNK = 0x004E4942
COMPONENTS = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4, "MAT2": 4, "MAT3": 9, "MAT4": 16}
COMPONENT_TYPES = {
    5120: ("b", 127.0),
    5121: ("B", 255.0),
    5122: ("h", 32767.0),
    5123: ("H", 65535.0),
    5125: ("I", 0.0),
    5126: ("f", 0.0),
}
TRIANGLES = 4
MESHOPT = ("EXT_meshopt_compression", "KHR_meshopt_compression")
TEXTURE_SLOTS = (
    ("pbrMetallicRoughness", "baseColorTexture"),
    ("pbrMetallicRoughness", "metallicRoughnessTexture"),
    ("", "normalTexture"),
    ("", "occlusionTexture"),
    ("", "emissiveTexture"),
)


class GltfError(ModelFileError):
    pass


class Buffers:
    def __init__(self, doc: dict[str, Any], folder: Path, glb_bin: bytes | None) -> None:
        self.doc = doc
        self.folder = folder
        self.glb_bin = glb_bin
        self.loaded: dict[int, bytes | None] = {}

    def buffer(self, index: int) -> bytes | None:
        if index not in self.loaded:
            self.loaded[index] = self.load(index)
        return self.loaded[index]

    def load(self, index: int) -> bytes | None:
        entry = self.doc.get("buffers", [])[index]
        uri = entry.get("uri")
        if uri is None:
            return self.glb_bin
        if uri.startswith("data:"):
            return base64.b64decode(uri.split(",", 1)[1])
        path = self.folder / uri
        return path.read_bytes() if path.is_file() else None

    def items(self, accessor_index: int) -> tuple[bytes, struct.Struct, int, int] | None:
        """The buffer, the item layout, the stride and the first byte of an accessor."""
        accessors = self.doc.get("accessors", [])
        if not 0 <= accessor_index < len(accessors):
            return None
        accessor = accessors[accessor_index]
        if "bufferView" not in accessor or "sparse" in accessor:
            return None
        view = self.doc["bufferViews"][accessor["bufferView"]]
        data = self.buffer(view["buffer"])
        if data is None:
            return None
        code, _ = COMPONENT_TYPES[accessor["componentType"]]
        item = struct.Struct("<" + code * COMPONENTS[accessor["type"]])
        stride = view.get("byteStride") or item.size
        return data, item, stride, view.get("byteOffset", 0) + accessor.get("byteOffset", 0)

    def read(self, accessor_index: int) -> list[list[float]] | None:
        found = self.items(accessor_index)
        if found is None:
            return None
        data, item, stride, start = found
        accessor = self.doc["accessors"][accessor_index]
        scale = COMPONENT_TYPES[accessor["componentType"]][1]
        normalized = accessor.get("normalized", False) and scale
        out = []
        for i in range(accessor["count"]):
            values = item.unpack_from(data, start + i * stride)
            out.append([v / scale for v in values] if normalized else list(values))
        return out

    def raw(self, accessor_index: int) -> list[bytes] | None:
        """Each item's bytes: two vertices are the same when all their attributes' bytes are."""
        found = self.items(accessor_index)
        if found is None:
            return None
        data, item, stride, start = found
        count = self.doc["accessors"][accessor_index]["count"]
        size = item.size
        return [data[at : at + size] for at in range(start, start + count * stride, stride)]


def split_glb(data: bytes) -> tuple[dict[str, Any], bytes | None]:
    if len(data) < 20:
        raise GltfError("The GLB file ends inside its header.", "Export it again.")
    _, version, _ = struct.unpack_from("<4sII", data, 0)
    if version != 2:
        raise GltfError(f"GLB version {version} is not read; only glTF 2.0 is.")
    doc: dict[str, Any] | None = None
    binary = None
    at = 12
    while at + 8 <= len(data):
        size, kind = struct.unpack_from("<II", data, at)
        chunk = data[at + 8 : at + 8 + size]
        if kind == JSON_CHUNK:
            doc = json.loads(chunk)
        elif kind == BIN_CHUNK:
            binary = chunk
        at += 8 + size
    if doc is None:
        raise GltfError("The GLB file has no JSON chunk.", "Export it again.")
    return doc, binary


def node_matrix(node: dict[str, Any]) -> Matrix:
    if "matrix" in node:
        return column_major(node["matrix"])
    t = node.get("translation", [0.0, 0.0, 0.0])
    r = node.get("rotation", [0.0, 0.0, 0.0, 1.0])
    s = node.get("scale", [1.0, 1.0, 1.0])
    m = multiply(translation((t[0], t[1], t[2])), quaternion(r[0], r[1], r[2], r[3]))
    return multiply(m, scaling((s[0], s[1], s[2])))


def world_matrices(doc: dict[str, Any]) -> dict[int, Matrix]:
    nodes = doc.get("nodes", [])
    parent = {}
    for index, node in enumerate(nodes):
        for kid in node.get("children", []):
            parent[kid] = index
    out: dict[int, Matrix] = {}

    def world(index: int) -> Matrix:
        if index not in out:
            base = world(parent[index]) if index in parent else identity()
            out[index] = multiply(base, node_matrix(nodes[index]))
        return out[index]

    for index in range(len(nodes)):
        world(index)
    return out


def node_name(doc: dict[str, Any], index: int) -> str:
    return doc["nodes"][index].get("name", f"node{index}")


def read_meshes(doc: dict[str, Any], buffers: Buffers) -> list[Mesh]:
    out = []
    materials = doc.get("materials", [])
    skins = doc.get("skins", [])
    for index, node in enumerate(doc.get("nodes", [])):
        if "mesh" not in node:
            continue
        mesh = doc["meshes"][node["mesh"]]
        verts = 0
        tris = 0
        distinct = 0
        flat: int | None = 0
        uv_sets: list[str] = []
        color_sets: list[str] = []
        names: list[str] = []
        unweighted = 0
        for primitive in mesh.get("primitives", []):
            attributes = primitive.get("attributes", {})
            count = (
                doc["accessors"][attributes["POSITION"]]["count"] if "POSITION" in attributes else 0
            )
            verts += count
            distinct += distinct_vertices(buffers, attributes, count)
            if primitive.get("mode", TRIANGLES) == TRIANGLES:
                if "indices" in primitive:
                    tris += doc["accessors"][primitive["indices"]]["count"] // 3
                else:
                    tris += count // 3
                shaded = flat_of(buffers, primitive, count)
                flat = None if flat is None or shaded is None else flat + shaded
            for key in sorted(attributes):
                if key.startswith("TEXCOORD_") and key not in uv_sets:
                    uv_sets.append(key)
                if key.startswith("COLOR_") and key not in color_sets:
                    color_sets.append(key)
            material = primitive.get("material")
            if material is not None and 0 <= material < len(materials):
                name = materials[material].get("name", f"material{material}")
                if name not in names:
                    names.append(name)
            if "skin" in node and "WEIGHTS_0" in attributes:
                weights = buffers.read(attributes["WEIGHTS_0"])
                if weights is not None:
                    unweighted += sum(1 for row in weights if sum(row) < WEIGHT_EPSILON)
        influences = len(skins[node["skin"]].get("joints", [])) if "skin" in node else 0
        name = node.get("name") or mesh.get("name") or f"node{index}"
        out.append(
            Mesh(
                name,
                verts,
                tris,
                tris,
                uv_sets,
                names,
                influences,
                unweighted,
                distinct,
                flat,
                color_sets,
            )
        )
    return out


def distinct_vertices(buffers: Buffers, attributes: dict[str, int], count: int) -> int:
    """Vertices left once equal ones are merged. Tangents are left out: an engine that gets
    none computes its own, and one per triangle would keep every copy apart."""
    columns = [buffers.raw(index) for key, index in sorted(attributes.items()) if key != "TANGENT"]
    if not columns or any(column is None for column in columns):
        return count
    return len(set(zip(*columns, strict=False)))


def flat_of(buffers: Buffers, primitive: dict[str, Any], count: int) -> int | None:
    attributes = primitive["attributes"]
    normals = buffers.read(attributes["NORMAL"]) if "NORMAL" in attributes else None
    if normals is None:
        return None
    if "indices" in primitive:
        order = [int(row[0]) for row in buffers.read(primitive["indices"]) or []]
    else:
        order = list(range(count))
    corners = [normals[index] for index in order[: len(order) - len(order) % 3]]
    return flat_triangles([3] * (len(corners) // 3), corners)


def read_skeleton(doc: dict[str, Any], buffers: Buffers) -> tuple[list[Joint], str]:
    skins = doc.get("skins", [])
    if not skins:
        return [], ""
    worlds = world_matrices(doc)
    bind: dict[int, Matrix] = {}
    for skin in skins:
        if "inverseBindMatrices" not in skin:
            continue
        rows = buffers.read(skin["inverseBindMatrices"])
        if rows is None:
            continue
        for joint, values in zip(skin["joints"], rows, strict=False):
            bind.setdefault(joint, inverse_affine(column_major(values)))
    members: list[int] = []
    for skin in skins:
        for joint in skin.get("joints", []):
            if joint not in members:
                members.append(joint)
    parent = {}
    for index, node in enumerate(doc.get("nodes", [])):
        for kid in node.get("children", []):
            parent[kid] = index
    order: list[int] = []

    def joint_above(index: int) -> int | None:
        """The nearest joint above, past nodes the skin does not list."""
        up = parent.get(index)
        seen = set()
        while up is not None and up not in members and up not in seen:
            seen.add(up)
            up = parent.get(up)
        return up if up in members else None

    def joints_under(index: int) -> list[int]:
        found = []
        for kid in doc["nodes"][index].get("children", []):
            if kid in members:
                found.append(kid)
            else:
                found.extend(joints_under(kid))
        return found

    def visit(index: int) -> None:
        order.append(index)
        for kid in joints_under(index):
            visit(kid)

    for joint in members:
        if joint_above(joint) is None:
            visit(joint)
    out = []
    for joint in order:
        at, axes = position_and_axes(bind.get(joint, worlds[joint]))
        up = joint_above(joint)
        out.append(
            Joint(node_name(doc, joint), node_name(doc, up) if up is not None else "", at, axes)
        )
    if all(joint in bind for joint in order):
        return out, "bind_pose"
    return out, "mixed" if bind else "nodes"


def read_takes(doc: dict[str, Any], buffers: Buffers) -> list[Take]:
    out = []
    for index, animation in enumerate(doc.get("animations", [])):
        samplers = animation.get("samplers", [])
        first: float | None = None
        last: float | None = None
        gaps: dict[float, int] = {}
        targets = set()
        for channel in animation.get("channels", []):
            target = channel.get("target", {})
            if "node" in target:
                targets.add(target["node"])
            sampler = samplers[channel["sampler"]]
            accessor = doc["accessors"][sampler["input"]]
            if "min" in accessor and "max" in accessor:
                low, high = accessor["min"][0], accessor["max"][0]
                first = low if first is None else min(first, low)
                last = high if last is None else max(last, high)
            times = buffers.read(sampler["input"])
            if times:
                for a, b in zip(times, times[1:], strict=False):
                    gap = round(b[0] - a[0], 6)
                    if gap > 0:
                        gaps[gap] = gaps.get(gap, 0) + 1
        step = shared_gap(gaps)
        keys = (first, last) if first is not None and last is not None else None
        name = animation.get("name", f"animation{index}")
        seconds = keys or (0.0, 0.0)
        out.append(
            Take(name, seconds, len(animation.get("channels", [])), len(targets), keys, step)
        )
    return out


def rate_of(takes: list[Take]) -> float | None:
    """A glTF has no frame rate: the step every take's keys sit on stands in for it."""
    step = shared_gap({round(take.key_step, 6): 1 for take in takes if take.key_step})
    return round(1.0 / step, 3) if step else None


def read_textures(doc: dict[str, Any], folder: Path) -> list[Texture]:
    textures = doc.get("textures", [])
    images = doc.get("images", [])
    out = []
    for material in doc.get("materials", []):
        for group, slot in TEXTURE_SLOTS:
            holder = material.get(group, {}) if group else material
            info = holder.get(slot)
            if not info or not 0 <= info.get("index", -1) < len(textures):
                continue
            source = textures[info["index"]].get("source")
            if source is None or not 0 <= source < len(images):
                continue
            image = images[source]
            uri = image.get("uri", "")
            if not uri or uri.startswith("data:"):
                path = image.get("name", "")
                found = "embedded"
            else:
                path = uri
                found = "relative" if (folder / uri).is_file() else ""
            out.append(Texture(material.get("name", ""), slot, path, found))
    return out


def meshopt_needed(doc: dict[str, Any], has_bin: bool) -> str:
    """The meshopt extension a file cannot be read without, or "". A file that only lists it
    as used carries the plain data in a fallback buffer."""
    buffers = doc.get("buffers", [])
    for name in MESHOPT:
        if name in doc.get("extensionsRequired", []):
            return name
        for view in doc.get("bufferViews", []):
            if name not in view.get("extensions", {}):
                continue
            index = view["buffer"]
            if "uri" not in buffers[index] and not (index == 0 and has_bin):
                return name
    return ""


def load(data: bytes) -> tuple[dict[str, Any], bytes | None]:
    """The JSON document and the GLB binary chunk, if any, of a glTF 2.0 file."""
    if data[:4] == GLB_MAGIC:
        doc, binary = split_glb(data)
    else:
        try:
            doc = json.loads(data)
        except ValueError as error:
            raise GltfError(f"This .gltf file is not valid JSON: {error}") from error
        binary = None
    version = str(doc.get("asset", {}).get("version", ""))
    if not version.startswith("2"):
        raise GltfError(f"glTF version {version or '?'} is not read; only glTF 2.0 is.")
    meshopt = meshopt_needed(doc, binary is not None)
    if meshopt:
        raise GltfError(
            f"This file is compressed with {meshopt}, which is not read.",
            "Get the file without meshopt compression: export it again, or run gltfpack on "
            "the source without -c or -cc.",
        )
    return doc, binary


def read_gltf(path: str | Path) -> Contents:
    file = Path(path)
    data = file.read_bytes()
    doc, binary = load(data)
    version = str(doc["asset"]["version"])
    buffers = Buffers(doc, file.parent, binary)
    joints, joints_from = read_skeleton(doc, buffers)
    takes = read_takes(doc, buffers)
    fps = rate_of(takes)
    return Contents(
        path=file.resolve().as_posix(),
        format="glb" if data[:4] == GLB_MAGIC else "gltf",
        version=version,
        size=len(data),
        unit="m",
        unit_scale=100.0,
        up="y",
        fps=fps,
        fps_from="keys" if fps else "",
        meshes=read_meshes(doc, buffers),
        joints=joints,
        joints_from=joints_from,
        takes=takes,
        textures=read_textures(doc, file.parent),
    )


def read_gltf_layouts(path: str | Path) -> list[Layout]:
    """TEXCOORD_0 of every mesh as triangles. glTF counts v from the top; Maya from the
    bottom, so v is turned over."""
    file = Path(path)
    doc, binary = load(file.read_bytes())
    buffers = Buffers(doc, file.parent, binary)
    out = []
    for index, node in enumerate(doc.get("nodes", [])):
        if "mesh" not in node:
            continue
        mesh = doc["meshes"][node["mesh"]]
        uvs: list[tuple[float, float]] = []
        faces: list[list[int]] = []
        for primitive in mesh.get("primitives", []):
            attributes = primitive.get("attributes", {})
            if "TEXCOORD_0" not in attributes or primitive.get("mode", TRIANGLES) != TRIANGLES:
                continue
            coords = buffers.read(attributes["TEXCOORD_0"])
            if coords is None:
                continue
            base = len(uvs)
            uvs.extend((row[0], 1.0 - row[1]) for row in coords)
            if "indices" in primitive:
                order = [int(row[0]) for row in buffers.read(primitive["indices"]) or []]
            else:
                order = list(range(len(coords)))
            for start in range(0, len(order) - 2, 3):
                faces.append(
                    [base + order[start], base + order[start + 1], base + order[start + 2]]
                )
        if not faces:
            continue
        name = node.get("name") or mesh.get("name") or f"node{index}"
        out.append(Layout(name, uvs, faces, "TEXCOORD_0"))
    return out
