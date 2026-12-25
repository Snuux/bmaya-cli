"""Frames that Maya writes in several calls, joined into a film by ffmpeg: what `playblast` and
`motion -o FILE.mp4` share."""

import argparse
import os
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any, NamedTuple

from bmaya_cli.client import BridgeCommandError, BridgeConnectionError
from bmaya_cli.commands import (
    EXIT_RETRY,
    CommandFailed,
    check_echoes,
    manager_for,
    note_autostart,
    timed_out,
)
from bmaya_cli.sessions import bmaya_home

FIRST_CHUNK = 12
CHUNK_MIN = 4
CHUNK_MAX = 120
CHUNK_BUDGET_MS = 20000
FFMPEG_SECONDS = 600
WORK_DIR = "playblast"
WORK_KEPT = 5
GIF_FILTER = (
    "split[a][b];[a]palettegen=stats_mode=diff[p];"
    "[b][p]paletteuse=dither=bayer:bayer_scale=5:diff_mode=rectangle"
)


class Output(NamedTuple):
    """Where the frames go and what becomes of them: `kind` is gif, mp4 or png, the last one a
    folder of frames. Without `ffmpeg` a film stays a folder of frames beside its name."""

    target: Path
    kind: str
    folder: Path
    ffmpeg: str | None


def output_for(target: Path, kind: str) -> Output:
    ffmpeg = shutil.which("ffmpeg") if kind != "png" else None
    if kind == "png":
        folder = fresh_folder(target)
    elif ffmpeg:
        folder = work_folder(target)
    else:
        folder = fresh_folder(target.with_name(target.stem + "_frames"))
    return Output(target, kind, folder, ffmpeg)


def fresh_folder(folder: Path) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    for old in folder.glob("frame_*.png"):
        old.unlink(missing_ok=True)
    return folder


def work_folder(target: Path) -> Path:
    """A folder for frames that only live until ffmpeg has joined them."""
    root = bmaya_home() / WORK_DIR
    root.mkdir(parents=True, exist_ok=True)
    old = sorted((path for path in root.iterdir() if path.is_dir()), key=os.path.getmtime)
    for stale in old[: max(0, len(old) - WORK_KEPT + 1)]:
        shutil.rmtree(stale, ignore_errors=True)
    return fresh_folder(root / f"{target.stem}-{time.strftime('%Y%m%d-%H%M%S')}-{os.getpid()}")


def next_count(ms_per_frame: float) -> int:
    return max(CHUNK_MIN, min(CHUNK_MAX, int(CHUNK_BUDGET_MS / max(ms_per_frame, 1.0))))


def render_all(
    args: argparse.Namespace,
    command: str,
    params: dict[str, Any],
    output: Output,
    first_only: tuple[str, ...] = (),
) -> list[dict[str, Any]]:
    """Asks for the frames chunk after chunk, all of one session. Returns the replies; the
    parameters in `first_only` go with the first call alone."""
    params = {**params, "folder": output.folder.as_posix(), "offset": 0, "count": FIRST_CHUNK}
    manager = manager_for(args)
    replies = []
    try:
        while True:
            session, reply = manager.call_session(command, params)
            check_echoes(command, params, reply)
            manager.override = session.id
            replies.append(reply)
            params["offset"] += reply["rendered"]
            if params["offset"] >= reply["total"]:
                return replies
            params["count"] = next_count(reply["ms_per_frame"])
            for name in first_only:
                params.pop(name, None)
    except (BridgeCommandError, BridgeConnectionError) as error:
        if timed_out(error):
            raise still_rendering(output.folder, params["offset"]) from error
        raise
    finally:
        note_autostart(manager)


def still_rendering(folder: Path, done: int) -> CommandFailed:
    return CommandFailed(
        f"Maya is still rendering the frames after the first {done}; those are in "
        f"{folder.as_posix()}.",
        hint="Do not resend. Wait until `bmaya sessions` shows the session idle, then run "
        "again with a smaller --size or a shorter range.",
        code=EXIT_RETRY,
    )


def joined(output: Output, reply: dict[str, Any]) -> dict[str, Any]:
    """Makes the film of the frames. Returns where it is, or where the frames are."""
    size = {"width": reply["width"], "height": reply["height"]}
    if output.ffmpeg:
        output.target.parent.mkdir(parents=True, exist_ok=True)
        encode(ffmpeg_command(output, frame_rate(reply)), output.folder)
        shutil.rmtree(output.folder, ignore_errors=True)
        return {"path": output.target.as_posix(), "format": output.kind, **size}

    result = {"path": output.folder.as_posix(), "format": "png", **size}
    if output.kind != "png":
        result["encoded"] = False
        result["note"] = (
            "ffmpeg is not on PATH, so the frames were kept as PNGs. Install ffmpeg and run "
            f"the same command again to get {output.target.as_posix()}."
        )
    return result


def frame_rate(reply: dict[str, Any]) -> float:
    return reply["fps"] / (reply["step"] or 1)


def ffmpeg_command(output: Output, rate: float) -> list[str]:
    assert output.ffmpeg
    if output.kind == "gif":
        encoding = ["-vf", GIF_FILTER, "-loop", "0"]
    else:
        encoding = [
            "-vf",
            "pad=ceil(iw/2)*2:ceil(ih/2)*2",
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            "-crf",
            "18",
            "-movflags",
            "+faststart",
        ]
    source = str(output.folder / "frame_%05d.png")
    head = [output.ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-framerate", f"{rate:g}"]
    return [*head, "-i", source, *encoding, str(output.target)]


def encode(command: list[str], folder: Path) -> None:
    try:
        done = subprocess.run(
            command,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=FFMPEG_SECONDS,
        )
    except subprocess.TimeoutExpired as exc:
        raise CommandFailed(
            "ffmpeg did not finish in 10 minutes.", hint=f"The frames are in {folder.as_posix()}."
        ) from exc
    if done.returncode != 0:
        lines = done.stderr.strip().splitlines() or ["no message"]
        raise CommandFailed(
            f"ffmpeg failed: {lines[-1]}", hint=f"The frames are in {folder.as_posix()}."
        )
