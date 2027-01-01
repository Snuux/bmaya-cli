"""`bmaya skin --bend -o`: the sheet says what the reply and the file say, its words stay off each
other, and drawing it leaves the scene alone."""

from __future__ import annotations

import json
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from itertools import combinations
from typing import NamedTuple
from unittest import mock

import body_sample
import numpy as np
from bmaya_bridge import bendreport, bodyposes
from bmaya_bridge.handlers import _bendstage, _board
from bmaya_bridge.motionlayout import HEIGHT, WIDTH, fixed
from checks_bend import bend, build, set_weights
from harness import WORK_DIR, expect_error, pixels_of
from maya import cmds

LONG = "Hero:Character_Deformation_{}_with_a_long_name_BIND"


class Word(NamedTuple):
    text: str
    left: float
    top: float
    right: float
    bottom: float


@contextmanager
def words_written() -> Iterator[list[Word]]:
    """Every text on the sheet and the box its letters take."""
    found: list[Word] = []
    write = _board.Board.text

    def written(
        board: _board.Board,
        x: float,
        baseline: float,
        text: str,
        size: int = _board.SMALL,
        color: _board.Color = _board.MUTED,
        bold: bool = False,
        align: str = "left",
        room: float = 0.0,
    ) -> float:
        width = write(board, x, baseline, text, size, color, bold, align, room)
        left = x - {"left": 0.0, "middle": width / 2.0, "right": width}[align]
        found.append(Word(text, left, baseline - 0.72 * size, left + width, baseline + 0.2 * size))
        return width

    with mock.patch.object(_board.Board, "text", written):
        yield found


def assert_apart(words: list[Word]) -> None:
    shown = [word for word in words if word.text]
    for one, other in combinations(shown, 2):
        across = min(one.right, other.right) - max(one.left, other.left)
        down = min(one.bottom, other.bottom) - max(one.top, other.top)
        assert across <= 0.5 or down <= 0.5, f"one text covers another: {one} {other}"
    for word in shown:
        assert word.left >= 0 and word.right <= WIDTH, word
        assert word.top >= 0 and word.bottom <= HEIGHT, word


def spoiled() -> body_sample.Sample:
    return body_sample.torn_armpit(body_sample.swollen_knee(body_sample.body()))


def following(texts: list[str], place: str, count: int) -> list[str]:
    """The cells of a place in the table: they are written right after its name."""
    at = texts.index(place, texts.index("Place"))
    return texts[at + 1 : at + 1 + count]


def check_the_sheet_says_the_same() -> str:
    build(spoiled())
    cmds.file(modified=False)
    plain = bend(limit=100)
    file = str(WORK_DIR / "sheet.json")
    with words_written() as words:
        told = bend(limit=100, image=True, save=file)
    assert not cmds.file(query=True, modified=True), "-o marked the scene modified"
    size = told.pop("width"), told.pop("height")
    pixels = pixels_of(told.pop("path"))
    assert size == (1920, 1080) and pixels.shape == (1080, 1920, 3)
    pictured = told.pop("pictured")
    drawn = told.pop("drawn")
    told.pop("saved")
    assert {**told, "next": ""} == {**plain, "next": ""}, "-o changed the numbers of the reply"

    texts = [word.text for word in words]
    rows = told["worst"]["items"]
    assert [row["n"] for row in rows] == list(range(1, len(rows) + 1)), rows
    assert pictured[0] == 1 and set(pictured) <= {row["n"] for row in rows}, pictured
    assert {row["pose"] for row in drawn} <= {row["pose"] for row in rows}, drawn
    bad = sum(row["score"] > bendreport.HOLDS for row in rows)
    listed = sum(row["score"] > 1.0 for row in rows)
    badge = next(text for text in texts if "usual" in text and "trouble" in text)
    assert badge.startswith(f"{listed} trouble"), (listed, badge)
    assert bad == listed or f"{bad} of them over 1.5" in badge, (bad, badge)
    turns = [row for row in rows if row["pose"] in bodyposes.TURNS]
    assert turns and all(row["degrees"] for row in turns), rows
    listed = [row for row in turns if _bendstage.words(row) in texts]
    assert listed and all(f"{row['pose']} {row['degrees']}°" in texts for row in listed), listed
    for row in rows:
        assert ("advice" in row) == (row["score"] > 1.0), row
        assert "advice" in row or "fix" not in row, row
    for row in rows[:4]:
        assert str(row["n"]) in texts and _bendstage.words(row) in texts, row
        measure = bendreport.measure_of(row)
        assert fixed(row[measure], bendreport.DIGITS[measure]) in _bendstage.words(row), row
        assert all(f"{share:.0%}" in texts for share in row["bones"].values()), row

    with open(file, encoding="utf-8") as handle:
        kept = bendreport.from_dict(json.load(handle))
    assert bendreport.place_rows(kept) == told["places"], "the file and the reply differ"
    for row in told["places"]:
        names = [name for name in ("volume", *bendreport.COLUMNS[1:], "twist") if name in row]
        names = list(dict.fromkeys(["score", *names]))
        cells = [cell for cell in following(texts, row["place"], 6) if cell != "–"]
        wanted = [fixed(row[name], bendreport.DIGITS[name]) for name in names]
        assert cells[: len(wanted)] == wanted, (row, cells)

    first = next(row for row in rows if row["n"] == pictured[0])
    assert first["advice"] in texts, (first["advice"], texts)
    red = (pixels[:, :, 0].astype(int) - pixels[:, :, 2] > 90)[100:600, 28:1350]
    assert red.mean() > 0.002, f"no bad skin in color on the bodies: {red.mean()}"
    return f"{len(rows)} troubles and {len(told['places'])} places agree, {pictured} drawn"


def check_the_sheet_compares() -> str:
    build(spoiled())
    file = str(WORK_DIR / "before_sheet.json")
    bend(save=file)
    set_weights(body_sample.torn_armpit(body_sample.body()))
    with words_written() as words:
        found = bend(against=file, image=True, limit=100)
    assert_apart(words)
    texts = [word.text for word in words]
    against = found["against"]
    assert "Troubles that got better" in texts, texts
    assert ("Got worse than usual" in texts) == bool(against["worse"]["total"]), texts
    within = against["better"]["within_usual"]
    assert any(text.endswith(f"and {within} within usual") for text in texts), (within, texts)
    knee = next(row for row in found["places"] if "knee_l" in (row["place"], row.get("also")))
    cells = following(texts, knee["place"], 12)
    assert cells[:2] == [fixed(knee["score"], 1), fixed(knee["was"]["score"], 1)], (knee, cells)
    better = found["against"]["better"]["items"][0]
    at = texts.index(better["measure"], texts.index("Troubles that got better"))
    digits = bendreport.DIGITS[better["measure"]]
    said = texts[at + 1 : at + 3]
    assert said == [fixed(better["was"], digits), f"→  {fixed(better['now'], digits)}"], said
    row = next(row for row in found["worst"]["items"] if "was" in row)
    assert f"was {fixed(row['was'], bendreport.DIGITS[bendreport.measure_of(row)])}" in (
        _bendstage.words(row)
    )
    return f"{better['place']} {better['measure']} {better['was']} to {better['now']}"


def check_long_names_stay_apart() -> str:
    sample = spoiled()
    longer = {name: LONG.format(name).replace("Hero:", "") for name in sample.names}
    build(body_sample.renamed(sample, longer))
    cmds.namespace(add="Hero")
    for name in longer.values():
        cmds.rename(name, f"Hero:{name}")
    with words_written() as words:
        found = bend(image=True, max_size=2880)
    assert (found["width"], found["height"]) == (2880, 1620), found["width"]
    assert_apart(words)
    texts = [word.text for word in words]
    guilty = next(iter(found["worst"]["items"][0]["bones"]))
    own = next(name for name in sample.names if LONG.format(name) == guilty)
    assert own in texts, (own, "is cut or has the part all names share")
    assert any("Hero:Character_Deformation_" in text for text in texts), "the footer is silent"
    return f"{len(texts)} texts apart, {own} is readable"


def check_a_good_skin_gets_a_sheet() -> str:
    """Nothing to mend, so it stands in its deepest poses, and the sheet and the reply say so by
    one rule."""
    build(body_sample.fingerless(body_sample.body()))
    with words_written() as words, mock.patch.object(bendreport, "HOLDS", 9.0):
        found = bend(image=True, limit=100)
    assert max(row["score"] for row in found["worst"]["items"]) < 9.0
    assert_apart(words)
    assert np.ptp(pixels_of(found["path"])) > 100
    poses = [row["pose"] for row in found["drawn"]]
    assert poses == ["arm_up", "elbow_140", "squat", "knee_140"], poses
    texts = [word.text for word in words]
    assert "holds: nothing over 9× usual" in texts, texts[:4]
    assert "Nothing bends more than 9 times" in found["next"], found["next"]
    return f"{found['worst']['total']} troubles, {poses}"


def check_the_poses_asked_for() -> str:
    build(body_sample.body())
    with words_written() as words:
        found = bend(image=True, poses="leg_side, fist", limit=100)
    assert_apart(words)
    shown = found["drawn"]
    assert list(dict.fromkeys(row["pose"] for row in shown)) == ["leg_side", "fist"], shown
    texts = [word.text for word in words]
    assert texts.count("Within usual") == sum(row["score"] <= 1.0 for row in shown), shown
    by_number = {row["n"]: row for row in found["worst"]["items"]}
    for number in found["pictured"]:
        assert by_number[number]["score"] > 1.0, by_number[number]
        assert by_number[number]["pose"] in ("leg_side", "fist"), by_number[number]
    expect_error("get_skin_bend", "arm_up, arm_side", name="body", poses="squad", image=True)
    return ", ".join(f"{row['place']} in {row['pose']} {row['score']}" for row in shown)


CHECKS: list[tuple[str, Callable[[], str]]] = [
    ("bend sheet says the same", check_the_sheet_says_the_same),
    ("bend sheet compares", check_the_sheet_compares),
    ("bend sheet long names", check_long_names_stay_apart),
    ("bend sheet of a good skin", check_a_good_skin_gets_a_sheet),
    ("bend sheet poses", check_the_poses_asked_for),
]
