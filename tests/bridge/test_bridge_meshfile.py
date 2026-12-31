from __future__ import annotations

import copy
import struct
from collections.abc import Callable
from typing import Any

import pytest
from bmaya_bridge import meshfile
from bmaya_bridge.errors import BridgeError

QUAD: dict[str, Any] = {
    "format": "bmaya-mesh",
    "version": 1,
    "unit": "cm",
    "up": "y",
    "meshes": [
        {
            "name": "quad",
            "matrix": [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1],
            "points": [[0, 0, 0], [1, 0, 0], [1, 1, 0], [0, 1, 0]],
            "faces": [[0, 1, 2, 3]],
            "uv_sets": [{"name": "map1", "uvs": [[0, 0]], "faces": [[0, 0, 0, 0]]}],
            "uv_current": "map1",
            "hard_edges": [[0, 3]],
            "materials": [{"name": "red", "color": [1, 0, 0]}],
            "face_materials": [0],
            "blend_shapes": [
                {
                    "node": "bs",
                    "targets": [
                        {"name": "up", "weight": 0.5, "verts": [2], "offsets": [[0, 1, 0]]}
                    ],
                }
            ],
        }
    ],
}

Change = Callable[[dict[str, Any]], object]
BROKEN: list[tuple[str, Change]] = [
    ("faces[0] has fewer", lambda mesh: mesh["faces"].__setitem__(0, [0, 1])),
    ("faces[0] names a vertex twice", lambda mesh: mesh["faces"].__setitem__(0, [0, 1, 1])),
    ("faces[0] is 4", lambda mesh: mesh["faces"].__setitem__(0, [0, 1, 4])),
    ("points is not a finite", lambda mesh: mesh["points"][0].__setitem__(0, float("nan"))),
    ("points holds 2", lambda mesh: mesh["points"][0].pop()),
    ("needs a UV per corner", lambda mesh: mesh["uv_sets"][0]["faces"][0].pop()),
    ("uv_current", lambda mesh: mesh.update(uv_current="other")),
    ("hard_edges[0]", lambda mesh: mesh["hard_edges"].__setitem__(0, [0, 2])),
    ("face_materials[0]", lambda mesh: mesh["face_materials"].__setitem__(0, 1)),
    ("color goes outside", lambda mesh: mesh["materials"][0].update(color=[2, 0, 0])),
    ("1 offsets", lambda mesh: mesh["blend_shapes"][0]["targets"][0].update(verts=[1, 2])),
    ("matrix", lambda mesh: mesh.pop("matrix")),
]


def test_a_whole_file_passes() -> None:
    assert meshfile.check(copy.deepcopy(QUAD)) == QUAD


@pytest.mark.parametrize(("said", "change"), BROKEN, ids=[said for said, _ in BROKEN])
def test_a_broken_mesh_names_its_place(said: str, change: Change) -> None:
    data = copy.deepcopy(QUAD)
    change(data["meshes"][0])
    with pytest.raises(BridgeError) as caught:
        meshfile.check(data)
    assert said in caught.value.message, caught.value.message


@pytest.mark.parametrize("value", [0.1, -1234.5678, 1e-7, 100000.015625, 3.0])
def test_nine_digits_keep_a_single_precision_float(value: float) -> None:
    held = struct.unpack("f", struct.pack("f", value))[0]
    written = meshfile.single(held)
    assert struct.unpack("f", struct.pack("f", written))[0] == held
