import json
import struct
from pathlib import Path
from typing import Any

import pytest

from bmaya_cli.contents import Contents, ModelFileError
from bmaya_cli.gltfcontents import read_gltf


def identity_with(x: float, y: float, z: float) -> list[float]:
    return [1.0, 0, 0, 0, 0, 1.0, 0, 0, 0, 0, 1.0, 0, x, y, z, 1.0]


def packed(fmt: str, rows: list[list[float]]) -> bytes:
    return b"".join(struct.pack("<" + fmt, *row) for row in rows)


def model() -> tuple[dict[str, Any], bytes]:
    blobs = [
        packed("fff", [[0, 0, 0], [1, 0, 0], [0, 1, 0], [1, 1, 0]]),
        packed("H", [[0], [1], [2], [2], [1], [3]]),
        packed("ffff", [[1, 0, 0, 0], [0.5, 0.5, 0, 0], [0, 0, 0, 0], [0, 1, 0, 0]]),
        packed("f" * 16, [identity_with(0, 0, 0), identity_with(0, -2, 0)]),
        packed("f", [[0.0], [1 / 30], [2 / 30]]),
        packed("ffff", [[0, 0, 0, 1]] * 3),
    ]
    views = []
    data = b""
    for blob in blobs:
        views.append({"buffer": 0, "byteOffset": len(data), "byteLength": len(blob)})
        data += blob
    accessors = [
        {"bufferView": 0, "componentType": 5126, "count": 4, "type": "VEC3"},
        {"bufferView": 1, "componentType": 5123, "count": 6, "type": "SCALAR"},
        {"bufferView": 2, "componentType": 5126, "count": 4, "type": "VEC4"},
        {"bufferView": 3, "componentType": 5126, "count": 2, "type": "MAT4"},
        {
            "bufferView": 4,
            "componentType": 5126,
            "count": 3,
            "type": "SCALAR",
            "min": [0.0],
            "max": [2 / 30],
        },
        {"bufferView": 5, "componentType": 5126, "count": 3, "type": "VEC4"},
    ]
    doc = {
        "asset": {"version": "2.0"},
        "nodes": [
            {"name": "card", "mesh": 0, "skin": 0},
            {"name": "root", "children": [2], "translation": [0, 0, 0]},
            {"name": "tip", "translation": [0, 2, 0]},
        ],
        "meshes": [
            {
                "name": "card_mesh",
                "primitives": [
                    {
                        "attributes": {"POSITION": 0, "TEXCOORD_0": 0, "WEIGHTS_0": 2},
                        "indices": 1,
                        "material": 0,
                    }
                ],
            }
        ],
        "skins": [{"joints": [1, 2], "inverseBindMatrices": 3}],
        "animations": [
            {
                "name": "wave",
                "samplers": [{"input": 4, "output": 5}],
                "channels": [{"sampler": 0, "target": {"node": 2, "path": "rotation"}}],
            }
        ],
        "materials": [
            {"name": "paint", "pbrMetallicRoughness": {"baseColorTexture": {"index": 0}}}
        ],
        "textures": [{"source": 0}],
        "images": [{"uri": "paint.png"}],
        "accessors": accessors,
        "bufferViews": views,
        "buffers": [{"byteLength": len(data)}],
    }
    return doc, data


def glb(doc: dict[str, Any], data: bytes) -> bytes:
    text = json.dumps(doc).encode()
    text += b" " * (-len(text) % 4)
    data += b"\x00" * (-len(data) % 4)
    body = (
        struct.pack("<II", len(text), 0x4E4F534A)
        + text
        + struct.pack("<II", len(data), 0x004E4942)
        + data
    )
    return struct.pack("<4sII", b"glTF", 2, 12 + len(body)) + body


def check(contents: Contents) -> None:
    (mesh,) = contents.meshes
    assert (mesh.name, mesh.verts, mesh.tris, mesh.uv_sets) == ("card", 4, 2, ["TEXCOORD_0"])
    assert (mesh.materials, mesh.influences, mesh.unweighted) == (["paint"], 2, 1)
    assert [(j.name, j.parent, j.at) for j in contents.joints] == [
        ("root", "", (0.0, 0.0, 0.0)),
        ("tip", "root", (0.0, 2.0, 0.0)),
    ]
    assert contents.joints_from == "bind_pose"
    (take,) = contents.takes
    assert (take.name, take.curves, take.animated) == ("wave", 1, 1)
    assert take.seconds == pytest.approx((0.0, 2 / 30))
    assert contents.fps == 30.0
    assert (contents.unit, contents.up) == ("m", "y")


def test_reads_a_glb(tmp_path: Path) -> None:
    doc, data = model()
    path = tmp_path / "card.glb"
    path.write_bytes(glb(doc, data))
    contents = read_gltf(path)
    check(contents)
    assert contents.format == "glb"
    assert contents.textures[0].found == ""
    (tmp_path / "paint.png").write_bytes(b"png")
    assert read_gltf(path).textures[0].found == "relative"


def test_reads_a_gltf_with_an_outside_buffer(tmp_path: Path) -> None:
    doc, data = model()
    doc["buffers"][0]["uri"] = "card.bin"
    (tmp_path / "card.bin").write_bytes(data)
    path = tmp_path / "card.gltf"
    path.write_text(json.dumps(doc))
    contents = read_gltf(path)
    check(contents)
    assert contents.format == "gltf"


def test_joint_positions_fall_back_to_nodes_without_a_buffer(tmp_path: Path) -> None:
    doc, _ = model()
    doc["buffers"][0]["uri"] = "missing.bin"
    path = tmp_path / "card.gltf"
    path.write_text(json.dumps(doc))
    contents = read_gltf(path)
    assert contents.joints_from == "nodes"
    assert contents.joints[1].at == (0.0, 2.0, 0.0)


@pytest.mark.parametrize("name", ["EXT_meshopt_compression", "KHR_meshopt_compression"])
def test_a_required_meshopt_file_is_refused_by_name(tmp_path: Path, name: str) -> None:
    doc, data = model()
    doc["extensionsUsed"] = doc["extensionsRequired"] = [name]
    path = tmp_path / "packed.glb"
    path.write_bytes(glb(doc, data))
    with pytest.raises(ModelFileError, match=name):
        read_gltf(path)


def meshopt_model(tmp_path: Path, fallback: dict[str, Any]) -> Path:
    """The model with its first view compressed and `fallback` as the plain data's buffer."""
    doc, data = model()
    doc["extensionsUsed"] = ["EXT_meshopt_compression"]
    doc["buffers"].append({"byteLength": len(data), **fallback})
    for view in doc["bufferViews"]:
        view["buffer"] = 1
    doc["bufferViews"][0]["extensions"] = {"EXT_meshopt_compression": {"buffer": 0}}
    (tmp_path / "plain.bin").write_bytes(data)
    path = tmp_path / "packed.glb"
    path.write_bytes(glb(doc, data))
    return path


def test_a_meshopt_file_with_a_fallback_buffer_is_read(tmp_path: Path) -> None:
    check(read_gltf(meshopt_model(tmp_path, {"uri": "plain.bin"})))


def test_a_meshopt_file_without_fallback_data_is_refused(tmp_path: Path) -> None:
    with pytest.raises(ModelFileError, match="EXT_meshopt_compression"):
        read_gltf(meshopt_model(tmp_path, {}))


def test_refuses_gltf_1(tmp_path: Path) -> None:
    path = tmp_path / "old.gltf"
    path.write_text(json.dumps({"asset": {"version": "1.0"}}))
    with pytest.raises(ModelFileError, match="2.0"):
        read_gltf(path)


def test_a_joint_under_a_plain_node_hangs_under_the_joint_above(tmp_path: Path) -> None:
    doc, _ = model()
    doc["buffers"][0]["uri"] = "missing.bin"
    doc["nodes"][1]["children"] = [3]
    doc["nodes"].append({"name": "gap", "children": [2], "translation": [0, 1, 0]})
    path = tmp_path / "gap.gltf"
    path.write_text(json.dumps(doc))
    joints = read_gltf(path).joints
    assert [(joint.name, joint.parent) for joint in joints] == [("root", ""), ("tip", "root")]
    assert joints[1].at == (0.0, 3.0, 0.0)


def test_layout_turns_v_over_and_lists_triangles(tmp_path: Path) -> None:
    from bmaya_cli.gltfcontents import read_gltf_layouts

    doc, data = model()
    path = tmp_path / "card.glb"
    path.write_bytes(glb(doc, data))
    layout = read_gltf_layouts(path)[0]
    assert layout.mesh == "card"
    assert layout.faces == [[0, 1, 2], [2, 1, 3]]
    assert layout.uvs[0] == (0.0, 1.0) and layout.uvs[3] == (1.0, 0.0)


def test_layout_leaves_out_a_mesh_without_uvs(tmp_path: Path) -> None:
    from bmaya_cli.gltfcontents import read_gltf_layouts

    doc, data = model()
    for mesh in doc["meshes"]:
        for primitive in mesh["primitives"]:
            primitive["attributes"].pop("TEXCOORD_0", None)
    path = tmp_path / "bare.glb"
    path.write_bytes(glb(doc, data))
    assert read_gltf_layouts(path) == []


def test_normals_colours_and_repeated_vertices(tmp_path: Path) -> None:
    corners = [[0, 0, 0], [1, 0, 0], [0, 1, 0], [0, 1, 0], [1, 0, 0], [1, 1, 0]]
    blobs = [
        packed("fff", corners),
        packed("fff", [[0, 0, 1]] * 5 + [[0, 0.6, 0.8]]),
        packed("ffff", [[1, 1, 1, 1]] * 6),
        packed("ffff", [[float(i), 0, 0, 1] for i in range(6)]),
    ]
    views = []
    data = b""
    for blob in blobs:
        views.append({"buffer": 0, "byteOffset": len(data), "byteLength": len(blob)})
        data += blob
    kinds = ["VEC3", "VEC3", "VEC4", "VEC4"]
    accessors = [
        {"bufferView": i, "componentType": 5126, "count": 6, "type": kind}
        for i, kind in enumerate(kinds)
    ]
    attributes = {"POSITION": 0, "NORMAL": 1, "COLOR_0": 2, "TANGENT": 3}
    doc = {
        "asset": {"version": "2.0"},
        "nodes": [{"name": "card", "mesh": 0}],
        "meshes": [{"primitives": [{"attributes": attributes}]}],
        "accessors": accessors,
        "bufferViews": views,
        "buffers": [{"byteLength": len(data)}],
    }
    path = tmp_path / "card.glb"
    path.write_bytes(glb(doc, data))
    (card,) = read_gltf(path).meshes
    assert (card.verts, card.distinct, card.tris, card.flat) == (6, 4, 2, 1)
    assert card.color_sets == ["COLOR_0"]
    doc, data = model()
    path.write_bytes(glb(doc, data))
    (bare,) = read_gltf(path).meshes
    assert (bare.flat, bare.color_sets, bare.distinct) == (None, [], 4)
