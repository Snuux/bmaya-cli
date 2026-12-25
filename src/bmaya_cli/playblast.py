import argparse
import time
from pathlib import Path
from typing import Any

from bmaya_cli.commands import (
    EXIT_OK,
    EXIT_USAGE,
    CommandFailed,
    absolute,
    camera_param,
    emit,
    with_state,
)
from bmaya_cli.sequence import frame_rate, joined, output_for, render_all
from bmaya_cli.sessions import quoted


def output_kind(target: Path) -> str:
    suffix = target.suffix.lower()
    if suffix in (".gif", ".mp4"):
        return suffix[1:]
    if not suffix or target.is_dir():
        return "png"
    raise CommandFailed(
        f"bmaya playblast writes a .gif, an .mp4 or a folder of PNGs, not {suffix}.",
        hint="Name the output like walk.gif, walk.mp4 or walk_frames.",
        code=EXIT_USAGE,
        logged="playblast writes .gif, .mp4 or a folder",
    )


def motion_call(args: argparse.Namespace, target: Path, frames: list[float]) -> str:
    """The `bmaya motion` call that draws the frames just rendered on one sheet."""
    names = (args.fit or args.only or "ROOT").split(",")
    words = ["bmaya motion", *(quoted(name.strip()) for name in names if name.strip())]
    if args.clip:
        words.append(f"--clip {quoted(args.clip)}")
    elif args.frames:
        words.append(f"--frames={frames[0]:g}:{frames[1]:g}")
    sheet = target.with_name(f"{target.stem}_motion.png")
    return " ".join([*words, "-o", quoted(sheet.as_posix())])


def cmd_playblast(args: argparse.Namespace) -> int:
    target = Path(absolute(args.output))
    output = output_for(target, output_kind(target))
    params: dict[str, Any] = {
        "frames": args.frames,
        "clip": args.clip,
        "camera": camera_param(args.camera),
        "max_size": args.size[0],
        "aspect": args.aspect or args.size[1],
        "light": args.light,
        "trail": args.trail,
        "fit": args.fit,
        "only": args.only,
    }
    started = time.monotonic()
    replies = render_all(args, "render_frames", with_state(args, "render_frames", params), output)
    reply = replies[-1]
    result = joined(output, reply)
    result.update(
        {
            "frames": reply["total"],
            "range": reply["range"],
            "fps": round(frame_rate(reply), 3),
            "calls": len(replies),
            "seconds": round(time.monotonic() - started, 1),
        }
    )
    if reply.get("clip"):
        result["clip"] = reply["clip"]
    drawing = motion_call(args, target, reply["range"])
    result["next"] = (
        f"to judge the motion read it on one sheet: `{drawing}`; add --contacts FOOT_L,FOOT_R "
        "for the steps and --loop for a cycle"
    )
    emit(result)
    return EXIT_OK
