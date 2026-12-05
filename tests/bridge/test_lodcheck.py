import pytest
from bmaya_bridge import lodcheck
from bmaya_bridge.lodcheck import Level
from bmaya_bridge.projection import project


def test_levels_are_found_by_name() -> None:
    names = ["rock", "rock_LOD1", "rock_LOD3", "rock_LOD2", "rockface_LOD1", "rock_b_LOD1"]
    assert lodcheck.find_levels("rock", names) == ["rock_LOD1", "rock_LOD2", "rock_LOD3"]
    assert lodcheck.find_levels("rock_LOD0", names) == ["rock_LOD1", "rock_LOD2", "rock_LOD3"]
    assert lodcheck.find_levels("rock_LOD1", names) == ["rock_LOD2", "rock_LOD3"]
    trees = ["tree__lod1", "tree__leaves__lod1", "tree.lod2", "tree_lod2x"]
    assert lodcheck.find_levels("tree", trees) == ["tree__lod1", "tree.lod2"]
    assert lodcheck.find_levels("head_lod0", ["head_lod2", "head_lod4"]) == [
        "head_lod2",
        "head_lod4",
    ]
    assert lodcheck.first_level("Rock", ["rock_LOD2", "rock_LOD0", "stone_LOD0"]) == "rock_LOD0"
    assert lodcheck.first_level("rock", ["rock_body", "rock_lid"]) == ""


def test_new_levels_are_named_after_the_source() -> None:
    assert lodcheck.level_names("rock", 2) == ["rock_LOD1", "rock_LOD2"]
    assert lodcheck.level_names("head_lod0", 3) == ["head_lod1", "head_lod2", "head_lod3"]
    assert lodcheck.level_names("tree__Lod2", 1) == ["tree__Lod3"]


def test_budgets_fall_level_by_level() -> None:
    assert lodcheck.parse_budget("", "", "") == ("percent", [50.0, 25.0, 12.5])
    assert lodcheck.parse_budget("", "2000, 800", "") == ("tris", [2000.0, 800.0])
    screens = lodcheck.parse_budget("", "", "0.2,0.1")
    assert screens.label(1) == "screen 0.1"
    assert lodcheck.parse_budget("60,30", "", "").label(0) == "60%"
    for raw, message in (
        (("50", "100", ""), "do not go together"),
        (("50,60", "", ""), "smaller than the one before"),
        (("150,50", "", ""), "between 0 and 100"),
        (("", "", "1.5,0.5"), "up to 1"),
        (("", "x", ""), "not a list of numbers"),
    ):
        with pytest.raises(ValueError, match=message):
            lodcheck.parse_budget(*raw)
    assert lodcheck.parse_bones("4,2", 3) == [4, 2, 2]
    assert lodcheck.parse_bones("", 3) == []
    with pytest.raises(ValueError, match="from 1 to 8"):
        lodcheck.parse_bones("4,2,1,1", 3)


def test_the_ladder_picks_the_fewest_triangles_that_hold() -> None:
    shares = lodcheck.ladder_shares(1000)
    assert shares[0] == 0.9 and shares[-1] * 1000 >= 12 and shares[-1] * 0.8 * 1000 < 12
    shifts = [1, 3, 2, 6, 9, 20, 40]
    assert lodcheck.pick_from_ladder(shifts, [2.5, 6.0, 10.0, 0.5]) == [0, 3, 4, None]
    assert lodcheck.allowed_shift(0.1, 1024, 1.0) == pytest.approx(1024 / 108)


def test_views_point_from_the_model_to_the_camera() -> None:
    assert lodcheck.view_direction("front", z_up=False) == (0.0, 0.0, 1.0)
    assert lodcheck.view_direction("front", z_up=True) == (0.0, -1.0, 0.0)
    assert lodcheck.view_direction("top", z_up=True) == (0.0, 0.0, 1.0)
    corner = lodcheck.view_direction("back-left", z_up=False)
    assert corner == pytest.approx((-(3**-0.5), 3**-0.5, -(3**-0.5)))
    assert len(lodcheck.VIEWS) == 7
    assert lodcheck.parse_views("") == list(lodcheck.VIEWS)
    assert lodcheck.parse_views("Front, top,front") == ["front", "top"]
    with pytest.raises(ValueError, match="back, left and bottom show the same outlines"):
        lodcheck.parse_views("back")
    assert lodcheck.level_tag("|grp|rock_LOD2") == "lod2"
    assert lodcheck.level_tag("rock_low") == "rock_low"


def test_orthographic_views_frame_the_sphere() -> None:
    center = (10.0, 5.0, 0.0)
    front = lodcheck.ortho_view((0.0, 0.0, 1.0), (0.0, 1.0, 0.0), center, 2.0)
    assert project(center, front, 100, 100) == pytest.approx((50.0, 50.0))
    assert project((11.0, 5.0, 0.0), front, 100, 100) == pytest.approx((75.0, 50.0))
    assert project((10.0, 6.0, 0.0), front, 100, 100) == pytest.approx((50.0, 25.0))
    top = lodcheck.ortho_view((0.0, 1.0, 0.0), (0.0, 1.0, 0.0), center, 2.0)
    assert project((10.0, 5.0, -1.0), top, 100, 100) == pytest.approx((50.0, 25.0))
    assert project((11.0, 5.0, 0.0), top, 100, 100) == pytest.approx((75.0, 50.0))
    z_top = lodcheck.ortho_view((0.0, 0.0, 1.0), (0.0, 0.0, 1.0), (0.0, 0.0, 0.0), 2.0)
    assert project((0.0, 1.0, 0.0), z_top, 100, 100) == pytest.approx((50.0, 25.0))


def test_switch_size_scales_with_the_shift() -> None:
    assert lodcheck.switch_size(0, 1024, 1.0) == 1024
    assert lodcheck.switch_size(1, 1024, 1.0) == 1024
    assert lodcheck.switch_size(4, 1024, 1.0) == 256
    assert lodcheck.switch_size(4, 1024, 2.0) == 512
    assert lodcheck.switch_size(5000, 1024, 1.0) == 1


def level(name: str, tris: int, switch: int, **kwargs: object) -> Level:
    values = {
        "lost": 0.0,
        "added": 0.0,
        "worst": "front",
        "area": 400_000.0,
        "materials": 1,
        **kwargs,
    }
    return Level(name, tris, switch, **values)  # type: ignore[arg-type]


def test_a_good_chain_has_no_issues() -> None:
    chain = [level("a_lod1", 5000, 400), level("a_lod2", 1200, 160), level("a_lod3", 200, 64)]
    assert lodcheck.chain_issues("a", 20000, chain, 1024) == []


def test_chain_issues_name_what_to_change() -> None:
    chain = [
        level("a_lod1", 18000, 900, area=100_000.0),
        level("a_lod2", 15000, 850),
        level("a_lod3", 15000, 20),
        level("a_lod4", 100, 200, lost=0.05, added=0.01, worst="back", materials=3),
    ]
    issues = lodcheck.chain_issues("a", 20000, chain, 1024)
    assert "a_lod1 keeps 90% of the triangles of a: reduce it further or drop it" in issues
    assert "a_lod2 switches at 850 px, close to a_lod1 at 900 px: one of them does little" in (
        issues
    )
    assert "a_lod3 has 15000 triangles, no fewer than a_lod2" in issues
    assert any(
        text.startswith("a_lod3 differs from a until the model is under 20 px") for text in issues
    )
    assert (
        "a_lod4 is thinner than a: 5% of the outline area lost, 1% added (worst from back)"
        in issues
    )
    assert any(text.startswith("a_lod1 has ") and "px per triangle" in text for text in issues)
    assert issues[-1].startswith("a_lod4, the farthest level, still has 3 materials")
