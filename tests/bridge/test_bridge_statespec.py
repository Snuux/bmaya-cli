from __future__ import annotations

import pytest
from bmaya_bridge import statespec
from bmaya_bridge.errors import BridgeError


def test_values_are_numbers_vectors_switches_or_names() -> None:
    assert statespec.parse_sets(["thigh_l.rx=90", "hips.t = 0, 10.5, -1", "light.v=off"]) == [
        ("thigh_l.rx", 90.0),
        ("hips.t", [0.0, 10.5, -1.0]),
        ("light.v", False),
    ]
    assert statespec.parse_sets(["rig.mode=ik", "a.b=1,x"]) == [("rig.mode", "ik"), ("a.b", "1,x")]
    assert statespec.parse_sets(["body_bs.arm_up=1e-1"]) == [("body_bs.arm_up", 0.1)]


def test_a_plug_named_twice_keeps_its_last_value_and_first_place() -> None:
    sets = statespec.parse_sets(["a.x=1", "b.y=2", "a.x=3"])
    assert sets == [("a.x", 3.0), ("b.y", 2.0)]


@pytest.mark.parametrize("item", ["thigh", "thigh=1", ".rx=1", "thigh.=1", "thigh.rx=", "=1"])
def test_bad_items_explain_the_form(item: str) -> None:
    with pytest.raises(BridgeError) as info:
        statespec.parse_sets([item])
    assert "NODE.ATTR=VALUE" in info.value.hint
    assert item in info.value.message


def test_infinite_numbers_stay_text() -> None:
    assert statespec.parse_value("inf") == "inf"
    assert statespec.parse_value("nan") == "nan"


def test_row_labels_say_what_differs() -> None:
    both = ["chest_ctrl.rx=20 arm.rx=30", "arm.rx=60 chest_ctrl.rx=20"]
    assert statespec.row_labels(both) == ["arm.rx=30", "arm.rx=60"]
    assert statespec.row_labels(["", "arm.rx=60"]) == ["as is", "arm.rx=60"]
    # A row that holds nothing of its own would lose its name.
    assert statespec.row_labels(["a.rx=1", "a.rx=1 b.rx=2"]) == ["a.rx=1", "a.rx=1 b.rx=2"]
    assert statespec.row_labels(["a.rx=1"]) == ["a.rx=1"]


def test_a_long_row_label_keeps_both_ends() -> None:
    items = [f"spine_0{index}_ctrl.rx=30" for index in range(1, 7)]
    label = statespec.row_labels([" ".join(items)])[0]
    assert label == f"{items[0]} {items[1]} ... {items[-1]}"
    assert len(label) <= statespec.ROW_LABEL
