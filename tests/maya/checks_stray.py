"""`bmaya skin`: skin that follows a joint of another part of the body, and the command that
gives it back."""

from __future__ import annotations

import shlex

import body_sample
import numpy as np
from body_sample import Sample
from checks_bend import build, set_weights
from harness import assert_read_only, call
from maya import cmds

from bmaya_cli import cli


def near_the_hand(sample: Sample) -> Sample:
    """The outer side of both thighs goes half with the hand of its side."""
    for side, sign in (("_l", 1.0), ("_r", -1.0)):
        offsets = body_sample.off_joint(sample, f"thigh{side}")
        outer = (np.linalg.norm(offsets, axis=1) < 16.0) & (sign * offsets[:, 0] > 5.0)
        sample = body_sample.given_to(sample, side, outer * 0.5, {f"hand{side}": 1.0})
    return sample


def check_stray_skin_and_its_fix() -> str:
    build(body_sample.body())
    healthy = assert_read_only("get_skin_info", names="body")
    assert "stray" not in healthy["meshes"][0] and "next" not in healthy, healthy
    assert not healthy["meshes"][0]["issues"], healthy

    set_weights(near_the_hand(body_sample.body()))
    found = assert_read_only("get_skin_info", names="body")
    entry = found["meshes"][0]
    rows = entry["stray"]["items"]
    assert {(row["joint"], row["near"]) for row in rows} >= {
        ("hand_l", "thigh_l"),
        ("hand_r", "thigh_r"),
    }, rows
    issue = next(text for text in entry["issues"] if "another part of the body" in text)
    assert f"near {rows[0]['near']} on {rows[0]['joint']}" in issue, entry["issues"]
    assert f"`{rows[0]['fix']}`" in found["next"], found["next"]

    for row in rows:
        given = cli.build_parser().parse_args(shlex.split(row["fix"])[1:])
        call(
            "fix_skin",
            name=given.names[0],
            zone=given.fix,
            grow=given.grow,
            bones=given.bones,
        )
    after = call("get_skin_info", names="body")
    assert "stray" not in after["meshes"][0] and "next" not in after, after["meshes"][0]
    return f"{issue}; {rows[0]['fix']}"


def check_stray_needs_a_body() -> str:
    """A rope follows its joints, however far they are."""
    cmds.file(new=True, force=True)
    mesh = cmds.polyCylinder(height=40, radius=1, sy=20, name="rope")[0]
    joints = [cmds.joint(name=f"rope_{n}", position=(0, 10 * n - 20, 0)) for n in range(5)]
    cmds.skinCluster(joints, mesh, toSelectedBones=True)
    cmds.skinPercent(
        cmds.ls(type="skinCluster")[0], f"{mesh}.vtx[0:40]", transformValue=[("rope_4", 1)]
    )
    found = assert_read_only("get_skin_info", names=mesh)
    assert "stray" not in found["meshes"][0], found
    return "a rope is left alone"


CHECKS = [
    ("skin_info stray", check_stray_skin_and_its_fix),
    ("skin_info stray, no body", check_stray_needs_a_body),
]
