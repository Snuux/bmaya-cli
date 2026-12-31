"""`bmaya export`: write FBX or glTF in Maya, then read the file back and check it."""

from __future__ import annotations

import argparse
import shutil
import time
from pathlib import Path
from typing import Any

from bmaya_cli.client import BridgeCommandError, BridgeConnectionError
from bmaya_cli.commands import (
    EXIT_ERROR,
    EXIT_OK,
    EXIT_RETRY,
    OLD_MODULE_HINT,
    CommandFailed,
    absolute,
    check_echoes,
    emit,
    forward,
    manager_for,
    note_autostart,
    timed_out,
    usage,
    with_state,
)
from bmaya_cli.modelfile import ReadBack, listing, read_back
from bmaya_cli.sessions import SessionManager

ISSUES_SHOWN = 40
WRITTEN_SHOWN = 200
ALL_NODES = "*"
FILE_ONLY_FLAGS = ("preset", "selection", "animation", "start", "end", "clips")
GLTF_SUFFIXES = (".glb", ".gltf")
FBX_ONLY_FLAGS = ("preset", "copy_textures")
MESH_SUFFIX = ".json"
# A data file is the meshes as they are: nothing about takes, presets or checks applies.
NOT_FOR_DATA = (*FBX_ONLY_FLAGS, *FILE_ONLY_FLAGS, "clip", "ignore_checks", "at", "with_values")
UDIM_TOKENS = ("<udim>", "<uvtile>", "<f>", "u<u>_v<v>")


def checked(reply: dict[str, Any], back: ReadBack) -> dict[str, Any]:
    """The reply with `written` and every issue: Maya's checks before writing, the file's after."""
    reply.pop("expected", None)
    issues = list(reply.pop("issues", []))
    reply["written"] = listing([back.written], WRITTEN_SHOWN)
    reply["issues"] = listing(issues + back.issues, ISSUES_SHOWN)
    return reply


def export_file(args: argparse.Namespace, params: dict[str, Any]) -> dict[str, Any]:
    """Exports, reads the file back and, when the keys came out at another frame rate, exports
    once more with Maya's FBX plugin reloaded."""
    manager = manager_for(args)
    try:
        session, reply = manager.call_session("export_fbx", params)
        back = read_back(reply["path"], reply.get("expected"))
        if back.stale_rate:
            manager.override = session.id
            reply = manager.call("export_fbx", {**params, "reload_fbx": True})
            back = read_back(reply["path"], reply.get("expected"))
    finally:
        note_autostart(manager)
    check_echoes("export_fbx", params, reply)
    return checked(reply, back)


def is_mesh_data(path: str) -> bool:
    return Path(path).suffix.lower() == MESH_SUFFIX


def is_gltf(path: str) -> bool:
    return Path(path).suffix.lower() in GLTF_SUFFIXES


def export_gltf(args: argparse.Namespace, params: dict[str, Any]) -> dict[str, Any]:
    """Exports through maya-glb-io and reads the file back."""
    manager = manager_for(args)
    try:
        reply = manager.call("export_gltf", params)
    finally:
        note_autostart(manager)
    check_echoes("export_gltf", params, reply)
    return checked(reply, read_back(reply["path"], reply.get("expected")))


def check_arguments(args: argparse.Namespace) -> None:
    if args.game_exporter:
        if args.path:
            raise usage(
                "Give FILE.fbx or --game-exporter, not both.",
                "--game-exporter writes to the paths set on the Game Exporter nodes.",
            )
        used = [flag for flag in FILE_ONLY_FLAGS if getattr(args, flag)]
        if args.names or args.with_values:
            raise usage(
                "Node names and --with cannot go with --game-exporter.",
                "The Game Exporter nodes carry their own sets; export named nodes to a FILE.",
            )
        if used:
            names = ", ".join("--" + flag for flag in used)
            raise usage(
                f"{names} cannot go with --game-exporter.",
                "The Game Exporter nodes carry their own preset, set and frames. --clip NAME "
                "narrows the export to one clip.",
            )
        return
    if not args.path:
        raise usage(
            "Give the file to write, or --game-exporter.",
            "bmaya export hero.fbx --preset godot, or bmaya export --game-exporter to export "
            "the way the scene's Game Exporter nodes are set up.",
        )
    if args.names and args.selection:
        raise usage(
            "Give node names or --selection, not both.",
            "Names right after FILE export those nodes; --selection exports what is selected.",
        )
    if is_mesh_data(args.path):
        flags = dict.fromkeys(flag for flag in NOT_FOR_DATA if flag != "selection")
        used = [flag for flag in flags if getattr(args, flag, None)]
        if used:
            names = ", ".join("--" + flag.replace("_values", "").replace("_", "-") for flag in used)
            raise usage(
                f"{names} cannot go with a .json mesh file.",
                "It holds meshes as data: name them after FILE.json, or pass --selection.",
            )
        return
    if is_gltf(args.path):
        used = [flag for flag in FBX_ONLY_FLAGS if getattr(args, flag)]
        if used:
            names = ", ".join("--" + flag.replace("_", "-") for flag in used)
            raise usage(
                f"{names} cannot go with a glTF file.",
                "glTF has no presets: it is Y-up, in metres, with textures embedded in .glb and "
                "copied next to .gltf.",
            )
        return
    if args.clips:
        raise usage(
            "--clips goes with a .glb or .gltf file.",
            "An FBX gets one take: export each clip with --clip NAME, or all of them with "
            "--game-exporter.",
        )
    if args.copy_textures:
        raise usage(
            "--copy-textures goes with --game-exporter.",
            "Drop it, or export with --game-exporter.",
        )


def is_tiled(path: str) -> bool:
    lowered = path.lower()
    return any(token in lowered for token in UDIM_TOKENS)


class TextureCopies:
    """Copies textures next to the files that use them, as the Game Exporter pipeline expects."""

    def __init__(self) -> None:
        self.claimed: dict[str, str] = {}
        self.copied: list[str] = []
        self.kept = 0
        self.issues: list[str] = []

    def place(self, job: dict[str, Any]) -> dict[str, str]:
        folder = Path(job["path"]).parent
        moves = {}
        for texture in job.get("textures", []):
            source = texture["path"]
            if texture.get("referenced"):
                self.issues.append(f"{texture['node']}: comes from a referenced file, not copied")
                continue
            if not source or is_tiled(source):
                self.issues.append(f"{texture['node']}: tiled or empty path '{source}', not copied")
                continue
            origin = Path(source)
            if not origin.is_file():
                self.issues.append(f"{texture['node']}: {source} does not exist, not copied")
                continue
            target = folder / origin.name
            key = target.as_posix().lower()
            if self.claimed.get(key, source) != source:
                self.issues.append(
                    f"{texture['node']}: {origin.name} is also the name of "
                    f"{self.claimed[key]}, not copied"
                )
                continue
            self.claimed[key] = source
            if target.resolve() != origin.resolve():
                if not target.is_file() or origin.stat().st_mtime > target.stat().st_mtime:
                    target.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(origin, target)
                    self.copied.append(target.as_posix())
                else:
                    self.kept += 1
            moves[texture["node"]] = target.as_posix()
        return moves


def stopped(
    job: dict[str, Any], written: list[dict[str, Any]], error: str, code: int
) -> CommandFailed:
    done = ", ".join(Path(item["path"]).name for item in written) or "none"
    if code == EXIT_RETRY:
        return CommandFailed(
            f"Maya is still writing {job['path']}; written before it: {done}.",
            hint="Do not resend. Wait until `bmaya sessions` shows the session idle, then export "
            "what is left with --clip NAME.",
            code=EXIT_RETRY,
        )
    hint = OLD_MODULE_HINT if "UnknownCommand" in error else f"Written before it: {done}."
    return CommandFailed(f"Game Exporter export stopped at {job['path']}: {error}", hint=hint)


def export_one(
    manager: SessionManager,
    job: dict[str, Any],
    params: dict[str, Any],
    written: list[dict[str, Any]],
) -> tuple[dict[str, Any], ReadBack]:
    try:
        reply = manager.call("export_game_file", params)
    except BridgeCommandError as error:
        code = EXIT_RETRY if timed_out(error) else EXIT_ERROR
        raise stopped(job, written, f"{error.type}: {error.message}", code) from error
    except BridgeConnectionError as error:
        code = EXIT_RETRY if timed_out(error) else EXIT_ERROR
        raise stopped(job, written, str(error), code) from error
    return reply, read_back(reply["path"], job["expected"])


def export_jobs(manager: SessionManager, plan: dict[str, Any], copy: bool) -> dict[str, Any]:
    written: list[dict[str, Any]] = []
    issues = list(plan["issues"])
    copies = TextureCopies()
    started = time.monotonic()
    for job in plan["jobs"]:
        moves = copies.place(job) if copy and job["kind"] == "model" else {}
        params = {
            "node": job["node"],
            "kind": job["kind"],
            "clip": job.get("clip", ""),
            "path": job["path"],
            "textures": moves,
        }
        reply, back = export_one(manager, job, params, written)
        if back.stale_rate:
            reply, back = export_one(manager, job, {**params, "reload_fbx": True}, written)
        entry = back.written
        for flag in ("retried", "reloaded"):
            if reply.get(flag):
                entry[flag] = True
        written.append(entry)
        name = Path(job["path"]).name
        issues += [f"{name}: {issue}" for issue in back.issues]
    result: dict[str, Any] = {
        "written": listing(written, WRITTEN_SHOWN),
        "skipped": plan["skipped"],
    }
    if copy:
        result["textures"] = {"copied": copies.copied, "kept": copies.kept}
    result["issues"] = listing(issues + copies.issues, ISSUES_SHOWN)
    result["calls"] = len(plan["jobs"]) + 1
    result["seconds"] = round(time.monotonic() - started, 1)
    return result


def export_game(args: argparse.Namespace) -> dict[str, Any]:
    node = "" if args.game_exporter == ALL_NODES else args.game_exporter
    params = {"node": node, "clip": args.clip, "ignore_checks": args.ignore_checks}
    manager = manager_for(args)
    try:
        session, plan = manager.call_session("plan_game_export", params)
        manager.override = session.id
        return export_jobs(manager, plan, args.copy_textures)
    finally:
        note_autostart(manager)


def cmd_export(args: argparse.Namespace) -> int:
    check_arguments(args)
    if args.game_exporter:
        emit(export_game(args))
        return EXIT_OK
    if is_mesh_data(args.path):
        data = {
            "path": absolute(args.path),
            "names": ",".join(args.names),
            "selection_only": args.selection,
        }
        return forward(args, "export_mesh", data)
    params = {
        "path": absolute(args.path),
        "names": ",".join(args.names),
        "preset": args.preset,
        "selection_only": args.selection,
        "animation": args.animation,
        "start": args.start,
        "end": args.end,
        "clip": args.clip,
        "ignore_checks": args.ignore_checks,
    }
    if is_gltf(args.path):
        params.pop("preset")
        params["clips"] = args.clips
        params = with_state(args, "export_gltf", params)
        emit(export_gltf(args, params))
        return EXIT_OK
    emit(export_file(args, with_state(args, "export_fbx", params)))
    return EXIT_OK
