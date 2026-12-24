import math
import random
from collections.abc import Sequence

import pytest
from bmaya_bridge import packing, uvcheck
from bmaya_bridge.errors import BridgeError
from bmaya_bridge.uvcheck import UV, Layout, Vec

SIZE = 1024
GAP = 4 / SIZE
CROSS = [(1, 0), (2, 0), (2, 1), (3, 1), (3, 2), (2, 2), (2, 4), (1, 4), (1, 2), (0, 2), (0, 1)]
CROSS += [(1, 1)]


def turned(spot: UV, degrees: float) -> UV:
    return packing.turned(spot, math.radians(degrees))


def sheet(shapes: Sequence[Sequence[UV]], turn: float = 0.0, squeeze: bool = True) -> Layout:
    """Each outline is one face standing in the XY plane, its UVs turned and of another size."""
    uvs: list[UV] = []
    points: list[Vec] = []
    faces = []
    for index, shape in enumerate(shapes):
        size = 0.1 + 0.07 * (index % 4) if squeeze else 1.0
        faces.append(list(range(len(uvs), len(uvs) + len(shape))))
        for spot in shape:
            u, v = turned(spot, turn * (index + 1))
            uvs.append((u * size, v * size))
            points.append((spot[0], spot[1], float(index)))
    return Layout("map1", uvs, faces, points, faces)


def box(width: float, height: float) -> list[UV]:
    return [(0.0, 0.0), (width, 0.0), (width, height), (0.0, height)]


def gaps(layouts: Sequence[Layout], packed: packing.Packed) -> tuple[float, float]:
    """The narrowest gap between two shells and to the edge of the square, in texels."""
    uvs: list[UV] = []
    faces = []
    shell_of = []
    count = 0
    for layout, moved in zip(layouts, packed.uvs, strict=True):
        first = len(uvs)
        uvs += moved
        for members in uvcheck.shell_faces(layout.face_uvs):
            faces += [[first + uv for uv in layout.face_uvs[face]] for face in members]
            shell_of += [count] * len(members)
            count += 1
    assert uvcheck.raster(uvs, faces, shell_of, 512).pairs == set()
    owner = {uv: shell for ids, shell in zip(faces, shell_of, strict=True) for uv in ids}
    between, edge = uvcheck.padding(uvs, faces, owner, SIZE, 100.0)
    assert edge is not None
    return math.inf if between is None else between, edge


def densities(layout: Layout) -> list[float]:
    return [math.sqrt(shell.uv_area / shell.area) for shell in shells([layout])]


def shells(layouts: Sequence[Layout]) -> list[uvcheck.Shell]:
    return [
        shell
        for layout in layouts
        for shell in uvcheck.shells(layout.uvs, layout.face_uvs, layout.points, layout.face_points)
    ]


def leans(uvs: Sequence[UV]) -> list[float]:
    """How many degrees each side of an outline is off U and V."""
    found = []
    for index, (u, v) in enumerate(uvs):
        angle = math.degrees(math.atan2(v - uvs[index - 1][1], u - uvs[index - 1][0])) % 90
        found.append(min(angle, 90 - angle))
    return found


def packed(
    layouts: Sequence[Layout], gap: float = GAP, **options: object
) -> tuple[packing.Packed, list[Layout]]:
    done = packing.pack(layouts, gap, **options)  # type: ignore[arg-type]
    assert done is not None
    return done, [layout._replace(uvs=uvs) for layout, uvs in zip(layouts, done.uvs, strict=True)]


def test_shells_get_one_density_a_gap_and_straight_sides() -> None:
    chance = random.Random(7)
    boxes = [box(chance.uniform(0.2, 3.0), chance.uniform(0.2, 3.0)) for _ in range(30)]
    layouts = [sheet(boxes[:20], turn=23.0), sheet(boxes[20:], turn=71.0)]
    done, new = packed(layouts)
    assert min(gaps(layouts, done)) >= 4.0
    found = [each for layout in new for each in densities(layout)]
    assert max(found) - min(found) < 1e-9 and abs(found[0] - done.scale) < 1e-9
    assert sum(shell.uv_area for shell in shells(new)) > 0.75
    for layout in new:
        for ids in layout.face_uvs:
            assert max(leans([layout.uvs[uv] for uv in ids])) < 1e-6


@pytest.mark.parametrize("texels", [0.5, 4, 30, 90])
def test_the_gap_asked_for_is_held(texels: float) -> None:
    layout = sheet([CROSS, box(2, 2), box(5, 0.3), CROSS, box(0.1, 0.1)], turn=17.0)
    done, _ = packed([layout], texels / SIZE)
    between, edge = gaps([layout], done)
    assert min(between, edge) >= texels - 1e-6
    assert edge < texels + 4


def test_more_padding_than_the_square_holds_does_not_fit() -> None:
    assert packing.pack([sheet([box(1, 1)] * 9)], 0.3) is None


def test_factors_change_the_length_of_the_shells_named() -> None:
    layout = sheet([box(1, 2), box(1, 1), box(2, 2)], turn=5.0)
    done, (new, other) = packed([layout, layout], factors=[{1: 2.0}, {0: 0.5, 1: 0.5, 2: 0.5}])
    assert [round(each / done.scale, 6) for each in densities(new)] == [1, 2, 1]
    assert [round(each / done.scale, 6) for each in densities(other)] == [0.5] * 3


@pytest.mark.parametrize("turn", [0.0, 12.0, 45.0, 80.0])
def test_a_cross_comes_out_straight(turn: float) -> None:
    _, (new,) = packed([sheet([CROSS], turn=turn)])
    assert max(leans(new.uvs)) < 1e-6


def test_a_shell_without_straight_sides_takes_the_smallest_box() -> None:
    egg = [(3 * math.cos(at / 40 * math.tau), math.sin(at / 40 * math.tau)) for at in range(40)]
    _, (new,) = packed([sheet([egg], turn=33.0)])
    wide, high = (max(axis) - min(axis) for axis in zip(*new.uvs, strict=True))
    assert abs(max(wide, high) / min(wide, high) - 3.0) < 0.05


@pytest.mark.parametrize("turn", [0.0, 90.0, 178.0, 260.0])
def test_upright_keeps_the_top_of_the_model_on_top(turn: float) -> None:
    layout = sheet([box(3, 1), CROSS, box(1, 2)], turn=turn)
    done, (new,) = packed([layout], up=(0.0, 1.0, 0.0))
    for ids in new.face_uvs:
        for index, uv in enumerate(ids):
            rise = new.points[uv][1] - new.points[ids[index - 1]][1]
            assert abs(new.uvs[uv][1] - new.uvs[ids[index - 1]][1] - rise * done.scale) < 1e-9
    assert min(gaps([layout], done)) >= 4.0


@pytest.mark.parametrize("quarters", range(4))
def test_a_box_unfolded_around_its_corners_stands_on_its_lower_side(quarters: int) -> None:
    """Three walls climb one way and the fourth the other, on UVs that are stretched."""
    walls = {
        (1, 0): [(0, 0, 1), (1, 0, 1), (1, 1, 1), (0, 1, 1)],
        (2, 0): [(1, 0, 1), (1, 0, 0), (1, 1, 0), (1, 1, 1)],
        (0, 0): [(0, 0, 0), (0, 0, 1), (0, 1, 1), (0, 1, 0)],
        (1, 1): [(0, 1, 1), (1, 1, 1), (1, 1, 0), (0, 1, 0)],
        (1, 2): [(0, 1, 0), (1, 1, 0), (1, 0, 0), (0, 0, 0)],
        (1, 3): [(0, 0, 0), (1, 0, 0), (1, 0, 1), (0, 0, 1)],
    }
    numbers: dict[UV, int] = {}
    face_uvs = []
    for column, row in walls:
        cell = [(column + u, row + v) for u, v in box(1, 1)]
        face_uvs.append([numbers.setdefault(spot, len(numbers)) for spot in cell])
    uvs = [packing.quarter((u / 3, v / 4), quarters) for u, v in numbers]
    points = [spot for wall in walls.values() for spot in wall]
    face_points = [list(range(face * 4, face * 4 + 4)) for face in range(6)]
    layout = Layout("map1", uvs, face_uvs, points, face_points)
    _, (new,) = packed([layout], up=(0.0, 1.0, 0.0))
    low, _, _, high = (new.uvs[uv] for uv in new.face_uvs[0])
    assert high[1] - low[1] > 0.1 and abs(high[0] - low[0]) < 1e-9


def test_a_shell_seen_from_above_has_no_upper_end() -> None:
    layout = sheet([box(3, 1)], turn=20.0)
    assert packing.up_turn(layout, [0], (0.0, 0.0, 1.0))[1] < 1e-9
    _, (new,) = packed([layout], up=(0.0, 0.0, 1.0))
    assert max(leans(new.uvs)) < 1e-6


def test_a_fold_and_a_mirrored_shell_leave_no_hole_in_their_ground() -> None:
    folded = [(0.0, 0.0), (2.0, 0.0), (2.0, 1.0), (0.0, 1.0), (0.5, 0.0), (0.5, 1.0)]
    ground = packing.outline(folded, [[0, 1, 2, 3], [1, 4, 5, 2]])
    mirrored = packing.outline(folded, [[3, 2, 1, 0]])
    plain = packing.outline(folded, [[0, 1, 2, 3]])
    rows = [packing.mask_of(lines, 30.0, 0, 0.5).rows for lines in (ground, mirrored, plain)]
    assert rows[0] == rows[1] == rows[2] == [(1 << 61) - 1] * 31


def test_a_spike_without_area_does_not_shrink_the_rest() -> None:
    plain = Layout("map1", box(1, 1), [[0, 1, 2, 3]], [(*spot, 0.0) for spot in box(1, 1)], [])
    plain = plain._replace(face_points=plain.face_uvs)
    spiked = plain._replace(
        uvs=[*plain.uvs, (90.0, 40.0)],
        face_uvs=[[0, 1, 2, 3], [1, 4, 2]],
        points=[*plain.points, (1.0, 0.5, 0.0)],
        face_points=[[0, 1, 2, 3], [1, 4, 2]],
    )
    (alone, _), (done, (new,)) = packed([plain]), packed([spiked])
    assert abs(done.scale - alone.scale) < 1e-9
    assert new.uvs[4] in (new.uvs[1], new.uvs[2])


def test_shells_without_area_are_named_and_get_a_place() -> None:
    lost = sheet([box(1, 1), box(1, 1)])
    lost = lost._replace(uvs=lost.uvs[:4] + [(5.0, 5.0)] * 4)
    done, (new,) = packed([lost])
    assert done.collapsed == [(0, 1)]
    assert all(0.0 <= each <= 1.0 for uv in new.uvs for each in uv)
    line = Layout("map1", [(0, 0), (9, 0), (4, 0)], [[0, 1, 2]], [(0, 0, 0)] * 3, [[0, 1, 2]])
    done, (_, flat) = packed([sheet([box(1, 1)]), line])
    assert done.collapsed == [] and done.scale > 0.9
    assert all(0.0 <= each <= 1.0 for uv in flat.uvs for each in uv)


def test_shell_numbers_do_not_depend_on_the_uvs() -> None:
    layout = sheet([box(1, 1), box(3, 3), box(2, 2)])
    _, (new,) = packed([layout], factors=[{2: 3.0}])
    for each in (layout, new):
        assert [shell.faces for shell in shells([each])] == [[0], [1], [2]]


def test_scale_items_name_a_mesh_a_shell_or_both() -> None:
    assert packing.parse_scale("head=1.5") == ("head", None, 1.5)
    assert packing.parse_scale("3=2") == ("", 3, 2.0)
    assert packing.parse_scale("rig:head:3=.5") == ("rig:head", 3, 0.5)
    assert packing.parse_scale("rig:head=2") == ("rig:head", None, 2.0)
    for bad in ("", "3", "head", "head=", "=2", "head=0", "head=-1", "head=nan", "head=inf"):
        with pytest.raises(BridgeError) as caught:
            packing.parse_scale(bad)
        assert "head:3=2" in caught.value.hint
