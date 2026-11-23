from __future__ import annotations

import pytest
from bmaya_bridge import zonespec
from bmaya_bridge.errors import BridgeError
from bmaya_bridge.zonespec import Zone


def test_every_kind_and_unions() -> None:
    assert zonespec.parse("thigh_l") == [Zone("joint", node="thigh_l")]
    assert zonespec.parse(" thigh_l>0.2 ") == [Zone("joint", node="thigh_l", share=0.2)]
    assert zonespec.parse("#3,0:2,2") == [Zone("ids", ids=(0, 1, 2, 3))]
    assert zonespec.parse("@rig:knee_l:5.5") == [Zone("near", node="rig:knee_l", radius=5.5)]
    assert [zone.kind for zone in zonespec.parse("a + #1 + @b:2")] == ["joint", "ids", "near"]
    assert zonespec.parse("") == []


@pytest.mark.parametrize(
    "spec", ["#", "#a", "#5:2", "@knee", "@:4", "@knee:0", "@knee:x", "a>0", "a>2", "a>nan", "a+"]
)
def test_bad_zones_explain_the_forms(spec: str) -> None:
    with pytest.raises(BridgeError) as info:
        zonespec.parse(spec)
    assert "#0:20,45" in info.value.hint
