"""`bmaya motion`: the numbers of a clip, the sheet that shows them and the film of the sheet."""

import argparse
import time
from pathlib import Path
from typing import Any

from bmaya_cli.commands import EXIT_OK, absolute, emit, forward_image, usage, with_state
from bmaya_cli.sequence import frame_rate, joined, output_for, render_all

FILMS = (".mp4", ".gif")
CHUNK_KEYS = ("total", "offset", "rendered", "last_frame", "ms_per_frame", "width", "height")
"""What the reply says of its own chunk of frames, not of the motion."""
SAID_ONCE = ("save", "values", "attrs")


def cmd_motion(args: argparse.Namespace) -> int:
    if args.size and not args.output:
        raise usage("--size goes with -o.", "bmaya motion root --clip walk -o walk.png --size 2880")
    if args.shown_at and not args.output:
        raise usage(
            "--at goes with -o: it picks the frame the sheet shows the character in.",
            "bmaya motion root --clip walk -o walk.png --at 12",
        )
    film = Path(args.output).suffix.lower() in FILMS
    if args.shown_at and film:
        raise usage(
            "--at goes with a sheet: a film shows every frame.",
            f"bmaya motion root --clip walk -o {Path(args.output).stem}.png --at {args.shown_at}",
        )
    if args.save and Path(args.save).suffix.lower() not in (".json", ".csv"):
        raise usage(
            "--save writes .json or .csv.",
            "walk.json holds the whole report, walk.csv one row per frame.",
        )
    against = [name.strip() for name in args.against.split(",") if name.strip()]
    if any(name.lower().endswith(".csv") for name in against):
        raise usage(
            "--against reads the .json that --save writes, not the .csv.",
            "bmaya motion root --clip walk --save before.json",
        )
    params = {
        "names": ",".join(args.names),
        "frames": args.frames,
        "clip": args.clip,
        "loop": args.loop,
        "contacts": args.contacts,
        "ground": args.ground,
        "values": args.values,
        "attrs": args.attrs,
        "joints": args.joints,
        "save": absolute(args.save) if args.save else "",
        "against": ",".join(
            absolute(name) if name.lower().endswith(".json") else name for name in against
        ),
        "image": bool(args.output) and not film,
        "at": args.shown_at,
        "max_size": args.size,
    }
    if film:
        return film_of(args, params)
    return forward_image(args, "get_motion", params)


def film_of(args: argparse.Namespace, params: dict[str, Any]) -> int:
    """The sheet once per frame with the character moving on it, and the numbers of the motion."""
    target = Path(absolute(args.output))
    output = output_for(target, target.suffix.lower()[1:])
    started = time.monotonic()
    params = with_state(args, "get_motion", params)
    replies = render_all(args, "get_motion", params, output, SAID_ONCE)
    result = {name: value for name, value in replies[0].items() if name not in CHUNK_KEYS}
    result.update(joined(output, replies[-1]))
    result["film"] = {
        "frames": replies[-1]["total"],
        "fps": round(frame_rate(replies[-1]), 3),
        "calls": len(replies),
        "seconds": round(time.monotonic() - started, 1),
    }
    result["next"] = (
        "the film is for the user; read the motion yourself on one sheet: the same call with "
        f"-o {target.stem}.png"
    )
    emit(result)
    return EXIT_OK
