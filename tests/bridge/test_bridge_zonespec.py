from __future__ import annotations

import pytest
from bmaya_bridge import zonespec
from bmaya_bridge.errors import BridgeError
from bmaya_bridge.zonespec import Zone


def test_every_kind_and_unions() -> None:
    assert zonespec.parse("thigh_l") == [Zone("joint", node="thigh_l")]
    assert zonespec.parse(" thigh_l=0.2 ") == [Zone("joint", node="thigh_l", share=0.2)]
    assert zonespec.parse("vtx:3,0:2,2") == [Zone("ids", ids=(0, 1, 2, 3))]
    assert zonespec.parse("near:rig:knee_l:5.5") == [Zone("near", node="rig:knee_l", radius=5.5)]
    kinds = [zone.kind for zone in zonespec.parse("a + vtx:1 + near:b:2")]
    assert kinds == ["joint", "ids", "near"]
    assert zonespec.parse("") == []
    assert zonespec.parse("near:-1,90.5,0:2") == [Zone("near", radius=2.0, point=(-1.0, 90.5, 0.0))]


def test_zones_tell_from_node_names() -> None:
    for text in ("a=0.2", "a+b", "vtx:1", "near:a:2"):
        assert zonespec.is_zone(text), text
    for text in ("thigh_l", "thigh_l,knee_l", "rig:thigh_l"):
        assert not zonespec.is_zone(text), text


@pytest.mark.parametrize(
    "spec",
    ["vtx:", "vtx:a", "vtx:5:2", "near:knee", "near::4", "near:knee:0", "near:knee:x", "near:1,2:3"]
    + ["a=0", "a=2", "a=nan", "a+"],
)
def test_bad_zones_explain_the_forms(spec: str) -> None:
    with pytest.raises(BridgeError) as info:
        zonespec.parse(spec)
    assert "vtx:0:20,45" in info.value.hint


def test_a_long_list_comes_back_short() -> None:
    many = "vtx:" + ",".join(str(number) for number in range(1000))
    assert zonespec.brief(many) == "vtx:0,1,2,3,4,... (1000 vertices)"
    assert zonespec.brief("near:knee_l:5+" + many).startswith("near:knee_l:5+vtx:0,1,")
    names = ",".join(f"body_part_{number}" for number in range(30))
    assert zonespec.brief(names).endswith("... (30 names)")
    assert zonespec.brief("vtx:0:999") == "vtx:0:999"
