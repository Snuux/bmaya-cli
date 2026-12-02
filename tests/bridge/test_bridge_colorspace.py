from __future__ import annotations

import pytest
from bmaya_bridge import colorspace
from bmaya_bridge.errors import BridgeError

ACES = "ACEScg"
LINEAR = "scene-linear Rec.709-sRGB"


def pixels(color: colorspace.Color) -> list[float]:
    return [channel * 255 for channel in color]


def test_colours_parse_from_hex_or_zero_to_one() -> None:
    assert colorspace.parse("#c82828") == (200 / 255, 40 / 255, 40 / 255)
    assert colorspace.parse("C82828") == colorspace.parse("#c82828")
    assert colorspace.parse([0.5, 0, 1]) == (0.5, 0.0, 1.0)


@pytest.mark.parametrize("value", ["#c8282", "red", (200, 40, 40), (0.5, 0.5), None])
def test_bad_colours_say_how_to_give_one(value: object) -> None:
    with pytest.raises(BridgeError) as info:
        colorspace.parse(value)
    assert "#c82828" in info.value.hint


def test_screen_colour_is_stored_in_the_rendering_space() -> None:
    # Stored values measured to give pixels (200, 40, 40) and 128 in an unlit shot.
    red = colorspace.to_stored(colorspace.parse("#c82828"), ACES)
    assert red == pytest.approx((0.3623, 0.0603, 0.0327), abs=1e-4)
    assert colorspace.to_stored(colorspace.parse("#c82828"), LINEAR) == pytest.approx(
        (0.5776, 0.0212, 0.0212), abs=1e-4
    )
    grey = colorspace.to_stored(colorspace.parse("#808080"), ACES)
    assert grey == pytest.approx((0.2159,) * 3, abs=1e-4)
    assert colorspace.to_stored((0.5, 0.5, 0.5), colorspace.RAW) == (0.5, 0.5, 0.5)


def test_stored_colour_comes_back_as_the_pixel_an_unlit_shot_shows() -> None:
    # Pixels measured in Maya 2027 for lamberts in an ACEScg scene.
    assert pixels(colorspace.to_screen((0.5, 0.5, 0.5), ACES)) == pytest.approx([187.5] * 3, abs=1)
    assert pixels(colorspace.to_screen((0.8, 0.1, 0.1), ACES)) == pytest.approx(
        [255, 23, 81], abs=1
    )
    assert pixels(colorspace.to_screen((0.5776, 0.0212, 0.0212), ACES)) == pytest.approx(
        [252, 0, 22], abs=1
    )
    assert pixels(colorspace.to_screen((0.3623, 0.0603, 0.0327), LINEAR)) == pytest.approx(
        [162, 69, 51], abs=1
    )
    assert pixels(colorspace.to_screen((0.3623, 0.0603, 0.0327), colorspace.RAW)) == pytest.approx(
        [92, 15, 8], abs=1
    )


@pytest.mark.parametrize("space", [ACES, LINEAR, colorspace.RAW])
def test_screen_colours_go_there_and_back(space: str) -> None:
    for text in ("#c82828", "#1a9980", "#808080", "#000000", "#ffffff"):
        stored = colorspace.to_stored(colorspace.parse(text), space)
        assert colorspace.hex_color(colorspace.to_screen(stored, space)) == text


def test_other_rendering_spaces_are_refused() -> None:
    with pytest.raises(BridgeError) as info:
        colorspace.to_stored((0.5, 0.5, 0.5), "scene-linear Rec.2020")
    assert "ACEScg" in info.value.message


def test_same_on_screen_allows_one_step_of_255() -> None:
    grey = colorspace.parse("#808080")
    assert colorspace.same_on_screen(grey, colorspace.parse("#818080"))
    assert not colorspace.same_on_screen(grey, colorspace.parse("#828080"))
