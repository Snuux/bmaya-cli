import argparse
import json
import math
import os
import re
import shutil
import sys
import time
from pathlib import Path
from typing import Any

from bmaya_cli import __version__, pngtext
from bmaya_cli.client import BridgeCommandError, BridgeConnectionError
from bmaya_cli.contents import ModelFileError
from bmaya_cli.exechints import hints
from bmaya_cli.execkinds import kinds
from bmaya_cli.identity import client_label, sanitize
from bmaya_cli.launch import GUI, HEADLESS, OFF, Launcher, autostart_mode
from bmaya_cli.processes import pid_alive
from bmaya_cli.replies import lead_first
from bmaya_cli.sessions import MayaStarting, Session, SessionError, SessionManager, bmaya_home
from bmaya_cli.state import StateStore

EXIT_OK = 0
EXIT_ERROR = 1
EXIT_USAGE = 2
EXIT_RETRY = 3

START_WAIT = 120.0
STOP_WAIT = 20.0
# A Maya with a window took 4 to 15 seconds to quit.
WINDOW_STOP_WAIT = 60.0
STOP_POLL = 0.2
SHOTS_DIR = "shots"
SHOTS_KEPT = 30
SHEET_POSES = 4

OLD_MODULE_HINT = (
    "The Maya module is older than this bmaya: run `bmaya install` and restart that Maya."
)

# Must mirror bmaya_bridge.errors.BRIDGE_ERROR_TYPES, which this package cannot import.
# Any other type is a Python exception raised in Maya.
BRIDGE_ERROR_TYPES = frozenset(
    {"BridgeError", "Timeout", "Unauthorized", "UnknownCommand", "BadRequest"}
)


class CommandFailed(Exception):
    def __init__(
        self, message: str, hint: str = "", code: int = EXIT_ERROR, logged: str | None = ""
    ) -> None:
        """`logged` is what logs/refused.log may hold, so a literal with nothing the caller
        typed; None leaves the failure out."""
        super().__init__(message)
        self.message = message
        self.hint = hint
        self.code = code
        self.logged = logged


MANAGERS: list[SessionManager] = []


def confirm_late() -> None:
    """A reply that outran the bridge is dropped there only once it has been printed."""
    sys.stdout.flush()
    while MANAGERS:
        MANAGERS.pop().confirm_late()


def emit(value: object) -> None:
    print(json.dumps(lead_first(value), separators=(",", ":"), ensure_ascii=False))
    confirm_late()


def report(message: str, hint: str = "", code: int = EXIT_ERROR) -> int:
    print(f"error: {message}", file=sys.stderr)
    if hint:
        print(f"hint: {hint}", file=sys.stderr)
    confirm_late()
    return code


def report_failure(error: Exception, args: argparse.Namespace) -> int | None:
    """Exit code for a failure the caller can act on; None for a bug that needs its traceback."""
    from bmaya_cli.refusals import note_failure

    note_failure(args, error, sent=any(manager.sent for manager in MANAGERS))
    if isinstance(error, CommandFailed):
        return report(error.message, error.hint, error.code)
    if isinstance(error, ModelFileError):
        return report(error.message, error.hint)
    if isinstance(error, BridgeCommandError):
        return report_command_error(error)
    if isinstance(error, MayaStarting):
        return report(str(error), code=EXIT_RETRY)
    if isinstance(error, BridgeConnectionError):
        return report(str(error), code=EXIT_RETRY if timed_out(error) else EXIT_ERROR)
    if isinstance(error, (SessionError, OSError)):
        return report(str(error))
    return None


def timed_out(error: Exception) -> bool:
    """A timed-out command keeps running in Maya, so the caller must wait, not resend."""
    if isinstance(error, BridgeCommandError):
        return error.type == "Timeout"
    return isinstance(error, BridgeConnectionError) and error.timed_out


def report_command_error(error: BridgeCommandError) -> int:
    message = error.message
    if error.type not in BRIDGE_ERROR_TYPES:
        message = f"{error.type}: {message}"
    hint = OLD_MODULE_HINT if error.type == "UnknownCommand" else error.hint
    code = EXIT_RETRY if timed_out(error) else EXIT_ERROR
    report(message, hint, code)
    if error.stdout:
        print("printed before the error:", file=sys.stderr)
        print(error.stdout.rstrip("\n"), file=sys.stderr)
    return code


def label_of(args: argparse.Namespace) -> str:
    return sanitize(getattr(args, "client", "") or "") or client_label()


def manager_for(args: argparse.Namespace, autostart: bool = True) -> SessionManager:
    home = bmaya_home()
    label = label_of(args)
    store = StateStore(home, label)
    store.prune()
    launcher = None
    mode = autostart_mode() if autostart else OFF
    if mode != OFF:
        launcher = Launcher(home, mode)
    manager = SessionManager(
        home,
        label,
        launcher=launcher,
        store=store,
        override=getattr(args, "session", "") or "",
        deadline=getattr(args, "started", time.monotonic()) + getattr(args, "wait", 0),
        reply_wait=getattr(args, "wait", None),
        uses=getattr(args, "uses", None),
    )
    MANAGERS.append(manager)
    return manager


def note_autostart(manager: SessionManager) -> None:
    started = manager.autostarted
    if started is not None:
        # Nothing stops this Maya by itself, so whoever caused it has to be told.
        print(
            f"note: no Maya was running, so session {started.id} was started without a "
            "window. It runs until `bmaya stop`.",
            file=sys.stderr,
        )


STATEFUL = frozenset(
    {
        "get_object_info",
        "get_viewport_screenshot",
        "render_frames",
        "get_model_views",
        "audit_mesh",
        "diff_mesh",
        "save_skin_poses",
        "check_lods",
        "get_motion",
        "get_topology",
        "get_uv",
        "get_skin_info",
        "check_rig_limits",
        "export_fbx",
        "export_gltf",
    }
)


def with_state(args: argparse.Namespace, command: str, params: dict[str, Any]) -> dict[str, Any]:
    at = getattr(args, "at", "") or ""
    sets = getattr(args, "with_values", None) or []
    if not at and not sets:
        return params
    if command not in STATEFUL:
        raise usage(
            "--at and --with work only with reports, not with an edit or a save.",
            "Leave them out, or set the values with `bmaya exec` first.",
        )
    return {**params, "state": {"at": at, "set": sets}}


# A parameter the bridge answers with a key of its own; an older bridge ignores the
# parameter and leaves the key out, which would pass off an unchanged result as the asked one.
ECHOES = (
    ("state", "state", "--at/--with"),
    ("rows", "rows", "--row"),
    ("shapes", "shapes", "--shapes"),
    ("zone", "zone", "--zone"),
    ("only", "only", "--only"),
    ("namespace", "namespace", "--namespace"),
    ("joints", "joints", "--joints"),
    ("save", "saved", "--save"),
    ("at", "at", "--at"),
)


def check_echoes(command: str, params: dict[str, Any], result: dict[str, Any]) -> None:
    missing = [flag for key, echo, flag in ECHOES if params.get(key) and echo not in result]
    if command == "get_model_views" and params.get("fit") and "fitted" not in result:
        missing.append("--fit")
    if command == "get_model_views" and "compare" not in result:
        if (params.get("frames") or params.get("clip")) and "rows" not in result:
            missing.append("--frames/--clip")
    if command == "get_motion" and params["image"] and "path" not in result:
        missing.append("-o")
    if command == "get_motion" and params.get("folder") and "rendered" not in result:
        missing.append("-o FILE.mp4")
    if command == "get_motion" and params["against"] and "against" not in result:
        missing.append("--against")
    if command == "audit_mesh" and params["inside"] and "inside" not in result:
        missing.append("--inside")
    if command == "diff_mesh" and result.get("topology_changed") and "--zone" in missing:
        missing.remove("--zone")
    if missing:
        raise CommandFailed(
            f"This Maya runs an older bmaya bridge, which ignored {', '.join(missing)}: the "
            "result would not show what was asked.",
            hint="Run `bmaya install`, then restart that Maya (or `bmaya stop` a Maya without "
            "a window and run the command again).",
        )


def call_session(
    args: argparse.Namespace, command: str, params: dict[str, Any]
) -> tuple[Session, dict[str, Any]]:
    params = with_state(args, command, params)
    manager = manager_for(args)
    manager.picture = late_delivery(args, command, params)
    try:
        session, result = manager.call_session(command, params)
    finally:
        note_autostart(manager)
    check_echoes(command, params, result)
    return session, result


# The reply of these always names a temporary picture; other commands draw one when the
# parameter `image` asks. A `path` in any other reply is a file Maya wrote where it was told.
ALWAYS_DRAWN = frozenset(
    {"get_viewport_screenshot", "get_model_views", "make_lods", "check_lods", "plot_animation"}
)


def late_delivery(
    args: argparse.Namespace, command: str, params: dict[str, Any]
) -> dict[str, object] | None:
    """What `bmaya wait` needs to put a late picture where this call asked."""
    if command not in ALWAYS_DRAWN and not params.get("image"):
        return None
    return {
        "output": absolute(args.output) if args.output else "",
        "command": args.command,
        "with_values": getattr(args, "with_values", None) or [],
    }


def call(args: argparse.Namespace, command: str, params: dict[str, Any]) -> dict[str, Any]:
    return call_session(args, command, params)[1]


def forward(args: argparse.Namespace, command: str, params: dict[str, Any]) -> int:
    emit(call(args, command, params))
    return EXIT_OK


def absolute(path: str) -> str:
    """Maya has its own working directory, so a relative path must be resolved here."""
    return str(Path(path).expanduser().resolve()).replace("\\", "/")


def cmd_scene(args: argparse.Namespace) -> int:
    if args.textures is not None:
        return scene_textures(args)
    if args.missing or args.old or args.new:
        raise usage(
            "--missing, --from and --to go with --textures.", "bmaya scene --textures --missing"
        )
    params = {
        "query": args.query,
        "node_type": args.type,
        "limit": args.limit,
        "materials": args.materials,
    }
    return forward(args, "get_scene_info", params)


def scene_textures(args: argparse.Namespace) -> int:
    if args.query:
        raise usage(
            "--query filters nodes, not textures.",
            'Name the texture nodes: bmaya scene --textures "wall_*"',
        )
    names = ",".join(args.textures)
    if not args.new:
        if args.old:
            raise usage("--from needs --to.", "bmaya scene --textures --from C:/old --to C:/new")
        params = {"names": names, "missing": args.missing, "limit": args.limit}
        return forward(args, "get_textures", params)
    if args.missing:
        raise usage("--missing only lists; it does not go with --to.", "")
    if not (args.old or names):
        raise usage("--to needs --from or node names.", "bmaya scene --textures NODE --to FILE")
    params = {"names": names, "old": args.old, "new": absolute(args.new), "limit": args.limit}
    return forward(args, "edit_textures", params)


def cmd_object(args: argparse.Namespace) -> int:
    names = [part.strip() for name in args.names for part in name.split(",") if part.strip()]
    if len(names) > 1 or any(sign in name for name in names for sign in "*?"):
        params = {"names": names, "limit": args.limit}
    else:
        params = {"name": names[0] if names else ""}
    return forward(args, "get_object_info", params)


def read_code(args: argparse.Namespace) -> str:
    if args.file and args.code:
        raise usage("Pass the code or -f FILE, not both.", "")
    if args.file:
        try:
            return Path(args.file).read_text(encoding="utf-8-sig")
        except OSError as exc:
            raise CommandFailed(
                f"Cannot read {args.file}: {exc}", logged="cannot read the -f file"
            ) from exc
    if args.code and args.code != "-":
        return args.code
    if sys.stdin is None or sys.stdin.isatty():
        raise usage(
            "No code to run.",
            "Pass it as an argument, with -f FILE, or pipe it in: bmaya exec < script.py",
        )
    code = sys.stdin.read().lstrip("﻿")
    if not code.strip():
        raise usage(
            "stdin was empty, so there is no code to run: whatever was piped in printed nothing.",
            "Run that command on its own to see why, or pass the code with -f FILE.",
        )
    return code


def cmd_exec(args: argparse.Namespace) -> int:
    code = read_code(args)
    args.uses += [f"exec: {kind}" for kind in kinds(code)]
    session, result = call_session(args, "execute_maya_code", {"code": code})
    emit(result)
    note_ready_command(args, session, code)
    return EXIT_OK


def note_ready_command(args: argparse.Namespace, session: Session, code: str) -> None:
    """One line on stderr when the script did what a command does, once per kind and Maya."""
    notes = dict(hints(code))
    if not notes:
        return
    kind = StateStore(bmaya_home(), label_of(args)).tell(session.id, list(notes))
    if kind is not None:
        print(f"note: {notes[kind]}", file=sys.stderr)


def shot_target(output: str) -> Path:
    if output:
        return Path(absolute(output))
    folder = bmaya_home() / SHOTS_DIR
    folder.mkdir(parents=True, exist_ok=True)
    old = sorted(folder.glob("*.png"), key=lambda path: path.stat().st_mtime)
    for path in old[: max(0, len(old) - SHOTS_KEPT + 1)]:
        path.unlink(missing_ok=True)
    name = f"shot-{time.strftime('%Y%m%d-%H%M%S')}-{os.getpid()}"
    target = folder / f"{name}.png"
    number = 1
    while target.exists():
        number += 1
        target = folder / f"{name}-{number}.png"
    return target


PICTURE_KEYS = ("frames", "unit", "up", "camera", "light", "view")


def picture_block(args: argparse.Namespace, scene: str, reply: dict[str, Any]) -> dict[str, Any]:
    """What a picture remembers of how it was taken. Pictures get shared, so no folders."""
    block = {"tool": f"bmaya {__version__}", "command": args.command, "scene": scene}
    block.update((key, reply[key]) for key in PICTURE_KEYS if key in reply)
    items = getattr(args, "with_values", None) or []
    held = [item for item in items if "/" not in item and "\\" not in item]
    if held:
        block["with"] = held
    return block


def deliver_png(args: argparse.Namespace, session: Session, reply: dict[str, Any]) -> None:
    """Moves the PNG Maya wrote to its temp folder where the caller asked, notes in it how it
    was taken, then prints the reply."""
    target = shot_target(args.output)
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(reply["path"], target)
    except OSError as exc:
        raise CommandFailed(
            f"The image was made but could not be written to {target}: {exc}",
            hint=f"It is still in {reply['path']}.",
        ) from exc
    pngtext.stamp(target, picture_block(args, session.scene_name, reply))
    reply["path"] = target.as_posix()
    emit(reply)


CAMERA_NAME = re.compile(r"[\w:|]*")
PLACE_HINT = (
    'Write --camera "at=X,Y,Z to=X,Y,Z fov=DEGREES" (fov is the horizontal angle, default '
    'about 54) or "at=X,Y,Z to=X,Y,Z width=SIZE" for an orthographic view; at, to, fov and '
    "width are the keys."
)


def picture_camera(path: str) -> dict[str, Any]:
    """The camera a bmaya picture was taken with, placed again by position and rotation."""
    try:
        block = pngtext.read(Path(path))
    except OSError as exc:
        raise CommandFailed(
            f"Cannot read {path}: {exc}", code=EXIT_USAGE, logged="cannot read the --camera picture"
        ) from exc
    camera = (block or {}).get("camera")
    if not camera:
        raise usage(
            f"{path} holds no camera: only a `bmaya shot` picture does.",
            "Pass a camera name or a place instead: " + PLACE_HINT,
            logged="the --camera picture holds no camera",
        )
    place = {"at": camera["position"], "to": camera["target"], "rotation": camera["rotation"]}
    for key in ("fov", "width", "near", "far"):
        if key in camera:
            place[key] = camera[key]
    return place


def camera_param(raw: str) -> str | dict[str, Any]:
    """A camera name, a picture to take the camera of, or with `=` a place:
    `at=95,70,95 to=0,8,0 fov=50` (or `width=40`)."""
    if raw.lower().endswith(".png"):
        return picture_camera(raw)
    if "=" not in raw:
        if not CAMERA_NAME.fullmatch(raw):
            raise usage(
                f"'{raw}' is neither the name of a camera nor a place.",
                PLACE_HINT,
                logged="--camera is neither a name nor a place",
            )
        return raw
    place: dict[str, Any] = {}
    for word in raw.split():
        key, _, text = word.partition("=")
        try:
            numbers = [float(part) for part in text.split(",")]
        except ValueError:
            numbers = []
        size = 3 if key in ("at", "to") else 1
        known = key in ("at", "to", "fov", "width") and key not in place
        if not known or len(numbers) != size or not all(map(math.isfinite, numbers)):
            raise usage(
                f"Bad --camera word '{word}'.",
                PLACE_HINT,
                logged="bad --camera word",
            )
        place[key] = numbers if size == 3 else numbers[0]
    if "at" not in place or "to" not in place:
        raise usage("A --camera place needs both at= and to=.", PLACE_HINT)
    if "fov" in place and "width" in place:
        raise usage("A --camera place takes fov= or width=, not both.", PLACE_HINT)
    if place["at"] == place["to"]:
        raise usage("--camera at= and to= are the same point.", PLACE_HINT)
    if not 0 < place.get("fov", 1) < 180 or place.get("width", 1) <= 0:
        raise usage("fov is between 0 and 180 degrees, width above 0.", PLACE_HINT)
    return place


def cmd_shot(args: argparse.Namespace) -> int:
    longest, shape = args.size
    params = {
        "max_size": longest,
        "camera": camera_param(args.camera),
        "frames": args.frames,
        "clip": args.clip,
        "aspect": args.aspect or shape,
        "light": args.light,
        "trail": args.trail,
        "fit": args.fit,
        "only": args.only,
    }
    deliver_png(args, *call_session(args, "get_viewport_screenshot", params))
    return EXIT_OK


def cmd_views(args: argparse.Namespace) -> int:
    params = {
        "names": ",".join(args.names),
        "views": args.views,
        "style": args.style,
        "joint": args.joint,
        "no_wire": args.no_wire,
        "section": args.section,
        "light": args.light,
        "max_size": args.size[0],
        "compare": args.compare,
        "rows": args.row,
        "shapes": args.shapes,
        "frames": args.frames,
        "clip": args.clip,
        "fit": args.fit,
    }
    deliver_png(args, *call_session(args, "get_model_views", params))
    return EXIT_OK


MAKE_ONLY = ("percent", "tris", "screens", "bones", "replace")


def cmd_lod(args: argparse.Namespace) -> int:
    params = {"name": args.name, "views": args.views, "limit": args.limit, "max_size": args.size}
    if args.make:
        if args.levels:
            raise usage(
                "--make names the levels itself.",
                f"bmaya lod {args.name} --make; leave --make out to check levels by name.",
            )
        params.update((name, getattr(args, name)) for name in MAKE_ONLY)
        deliver_png(args, *call_session(args, "make_lods", params))
        return EXIT_OK
    given = [f"--{name}" for name in MAKE_ONLY if getattr(args, name)]
    if given:
        raise usage(f"{', '.join(given)} go with --make.", f"bmaya lod {args.name} --make ...")
    params["levels"] = ",".join(args.levels)
    deliver_png(args, *call_session(args, "check_lods", params))
    return EXIT_OK


def cmd_audit(args: argparse.Namespace) -> int:
    params = {
        "names": ",".join(args.names),
        "symmetry": args.symmetry,
        "inside": args.inside,
    }
    return forward(args, "audit_mesh", params)


POSE_FILE = ".npz"


def cmd_diff(args: argparse.Namespace) -> int:
    if args.save or args.against.lower().endswith(POSE_FILE):
        return diff_scenes(args)
    if args.frames or args.clip or args.row:
        raise usage(
            "--frames, --clip and --row go with --save FILE.npz.",
            "bmaya diff --clip walk --save before.npz",
        )
    if not args.name:
        raise usage(
            "Which mesh?",
            "bmaya diff NAME, or bmaya diff --against FILE.npz for every mesh of a saved scene",
        )
    if (args.views or args.size) and not args.output:
        raise usage("--views and --size go with -o.", f"bmaya diff {args.name} -o moved.png")
    if args.mark and args.output:
        raise usage(
            "-o draws the change after the edit, not the mark.",
            f"bmaya diff {args.name} --mark, edit, then bmaya diff {args.name} -o moved.png",
        )
    params = {
        "name": args.name,
        "mark": args.mark,
        "against": args.against,
        "image": bool(args.output),
        "views": args.views,
        "max_size": args.size,
        "zone": args.zone,
        "limit": args.limit,
    }
    if args.mark and args.zone:
        raise usage(
            "--zone reads the moves after the edit, not the mark.",
            f"bmaya diff {args.name} --zone ZONE",
        )
    return forward_image(args, "diff_mesh", params)


def diff_scenes(args: argparse.Namespace) -> int:
    """`--save` keeps the skin of this scene over its poses, `--against FILE.npz` looks at the same
    poses here."""
    if args.mark or args.zone or args.views:
        raise usage(
            "--mark, --zone and --views are for one mesh of this scene, not for a file of poses.",
            "bmaya diff --against before.npz -o worst.png",
        )
    if not args.save:
        if args.frames or args.clip or args.row or args.at or args.with_values:
            raise usage(
                "The frames and poses come from the file.",
                f"bmaya diff --against {args.against} -o worst.png",
            )
        params = {
            "names": args.name,
            "path": absolute(args.against),
            "limit": args.limit,
            "image": bool(args.output),
            "max_size": args.size,
        }
        return forward_image(args, "compare_skin_poses", params)
    if args.against or args.output or args.size or args.limit:
        raise usage(
            "--save only writes the file; compare in the other scene.",
            f"bmaya diff --against {args.save} -o worst.png",
        )
    if not args.save.lower().endswith(POSE_FILE):
        raise usage("--save writes a .npz file.", "bmaya diff --save before.npz")
    params = {
        "names": args.name,
        "path": absolute(args.save),
        "frames": args.frames,
        "clip": args.clip,
        "poses": args.row,
    }
    return forward(args, "save_skin_poses", params)


def cmd_topo(args: argparse.Namespace) -> int:
    if (args.views or args.size or args.tubes) and not args.output:
        raise usage(
            "--views, --size and --tubes go with -o.", f"bmaya topo {args.name} -o loops.png"
        )
    params = {
        "name": args.name,
        "ids": args.ids,
        "gap": args.gap,
        "limit": args.limit,
        "image": bool(args.output),
        "views": args.views,
        "max_size": args.size,
        "tubes": args.tubes,
    }
    return forward_image(args, "get_topology", params)


def forward_image(args: argparse.Namespace, command: str, params: dict[str, Any]) -> int:
    """JSON on stdout, or with -o the PNG Maya drew moved there; a reply without one is JSON."""
    if not args.output:
        return forward(args, command, params)
    session, result = call_session(args, command, params)
    if "path" not in result:
        emit(result)
        return EXIT_OK
    deliver_png(args, session, result)
    return EXIT_OK


MODEL_SUFFIXES = (".fbx", ".glb", ".gltf")


def read_seams(spec: str) -> str | list[Any]:
    """The list out of a .json file; any other text goes to Maya as it is."""
    if not spec.lower().endswith(".json"):
        return spec
    try:
        found = json.loads(Path(spec).expanduser().read_text(encoding="utf-8-sig"))
    except OSError as exc:
        raise CommandFailed(
            f"Cannot read {spec}: {exc}", logged="cannot read the --seams file"
        ) from exc
    except ValueError as exc:
        raise CommandFailed(
            f"{spec} is not JSON: {exc}", logged="the --seams file is not JSON"
        ) from exc
    if not isinstance(found, list):
        raise CommandFailed(
            f"{spec} holds no list.",
            hint="Write edge numbers or [vertex, vertex] pairs: [12, 15, 20] or [[0, 1], [1, 5]].",
            logged="the --seams file holds no list",
        )
    return found


def unwrap(args: argparse.Namespace) -> int:
    name = args.names[0]
    if args.bake or args.texture or args.against:
        raise usage(
            "--unwrap takes no --bake, --texture or --against.",
            f"Unwrap first, then check in a second call: bmaya uv {name}",
        )
    if args.scale:
        raise usage(
            "--scale goes with --pack: before the unwrap no shell has a number.",
            f"Unwrap first, then: bmaya uv {name} --pack --scale 3=2",
        )
    params = {
        "name": name,
        "seams": read_seams(args.seams),
        "uv_set": args.uv_set,
        "size": args.size,
        "padding": args.padding,
        "upright": args.upright,
        "image": bool(args.output),
    }
    return forward_image(args, "unwrap_uv", params)


def pack(args: argparse.Namespace) -> int:
    names = " ".join(args.names)
    if args.unwrap or args.bake or args.texture or args.against:
        raise usage(
            "--pack takes no --unwrap, --bake, --texture or --against.",
            f"One thing a call: bmaya uv {names} --pack (--unwrap packs by itself).",
        )
    params = {
        "names": ",".join(args.names),
        "uv_set": args.uv_set,
        "size": args.size,
        "padding": args.padding,
        "scale": args.scale,
        "upright": args.upright,
        "image": bool(args.output),
    }
    return forward_image(args, "pack_uv", params)


def refuse_stray_uv_options(args: argparse.Namespace) -> None:
    name = args.names[0]
    if len(args.names) > 1 and not args.pack:
        raise usage(
            "Several meshes only go with --pack.",
            f"bmaya uv {' '.join(args.names)} --pack puts them into one square; a report, "
            "--unwrap and --bake take one mesh a call.",
        )
    if args.seams and not args.unwrap:
        raise usage("--seams goes with --unwrap.", f"bmaya uv {name} --unwrap --seams auto")
    if args.pose and not args.bake:
        raise usage("--pose goes with --bake.", f"bmaya uv {name} --bake position -o maps")
    packing = args.padding is not None or args.scale or args.upright
    if packing and not (args.pack or args.unwrap):
        raise usage(
            "--padding, --scale and --upright go with --pack.",
            f"bmaya uv {name} --pack --padding 8",
        )
    if args.padding is not None and not 0 < args.padding < math.inf:
        raise usage("--padding is a number of texels, more than 0.", "--padding 4")


def cmd_uv(args: argparse.Namespace) -> int:
    refuse_stray_uv_options(args)
    if args.pack:
        return pack(args)
    if args.unwrap:
        return unwrap(args)
    name = args.names[0]
    if args.bake:
        if not args.output:
            raise usage(
                "--bake writes into a folder: name it with -o.",
                f"bmaya uv {name} --bake position,normal -o maps",
            )
        if args.texture or args.against:
            raise usage(
                "--bake takes no --texture or --against.",
                f"bmaya uv {name} --bake position -o maps",
            )
        params = {
            "name": name,
            "maps": args.bake,
            "size": args.size,
            "uv_set": args.uv_set,
            "pose": args.pose,
            "folder": absolute(args.output),
        }
        return forward(args, "bake_uv", params)
    params: dict[str, Any] = {
        "name": name,
        "uv_set": args.uv_set,
        "size": args.size,
        "textures": [absolute(path) for path in args.texture],
        "image": bool(args.output),
    }
    if args.against:
        if args.against.lower().endswith(MODEL_SUFFIXES):
            from bmaya_cli.modelfile import read_layout

            params["against"] = read_layout(absolute(args.against), name, args.uv_set)
        else:
            params["against_mesh"] = args.against
    return forward_image(args, "get_uv", params)


def cmd_remesh(args: argparse.Namespace) -> int:
    params = {
        "name": args.name,
        "to": args.to,
        "edge": args.edge,
        "faces": args.faces,
        "keep_hard_edges": args.keep_hard_edges,
    }
    return forward(args, "remesh_mesh", params)


def cmd_reduce(args: argparse.Namespace) -> int:
    params = {
        "name": args.name,
        "tris": args.tris,
        "percent": args.percent,
        "keep_borders": args.keep_borders,
        "keep_uvs": args.keep_uvs,
        "keep_hard_edges": args.keep_hard_edges,
        "keep_quads": args.keep_quads,
    }
    return forward(args, "reduce_mesh", params)


def cmd_cleanup(args: argparse.Namespace) -> int:
    params = {"name": args.name, "merge": args.merge, "ngons": args.ngons}
    return forward(args, "cleanup_mesh", params)


def cmd_ao(args: argparse.Namespace) -> int:
    params = {
        "names": ",".join(args.names),
        "by": args.by,
        "reach": args.reach,
        "rays": args.rays,
        "set": args.color_set,
        "limit": args.limit,
    }
    return forward(args, "bake_occlusion", params)


def cmd_anim(args: argparse.Namespace) -> int:
    if not args.plot:
        if args.frames or args.clip or args.attrs or args.output:
            raise usage(
                "--frames, --clip, --attrs and -o go with --plot.",
                "bmaya anim NAME --plot -o curves.png",
            )
        return forward(args, "get_animation_info", {"name": args.name})
    if not args.name:
        raise usage("--plot needs the node to plot.", "bmaya anim hand_r_ctrl --plot -o curves.png")
    params = {
        "name": args.name,
        "attrs": args.attrs,
        "frames": args.frames,
        "clip": args.clip,
        "max_size": args.size,
    }
    deliver_png(args, *call_session(args, "plot_animation", params))
    return EXIT_OK


def cmd_rig(args: argparse.Namespace) -> int:
    if not args.limits:
        held = args.at or args.with_values
        if args.controls or args.size or args.output or held:
            raise usage(
                "--controls, --size, --at, --with and -o go with --limits.",
                "bmaya rig ROOT --limits -o limits.png",
            )
        return forward(args, "get_rig_info", {"root": args.root, "limit": args.limit})
    params = {
        "root": args.root,
        "controls": args.controls,
        "limit": args.limit,
        "image": bool(args.output),
        "max_size": args.size,
    }
    if not args.output:
        return forward(args, "check_rig_limits", params)
    deliver_png(args, *call_session(args, "check_rig_limits", params))
    return EXIT_OK


def usage(message: str, hint: str, logged: str = "") -> CommandFailed:
    """`message` is logged as it stands: pass `logged` when it holds what the caller typed."""
    return CommandFailed(message, hint=hint, code=EXIT_USAGE, logged=logged or message)


def skin_fix(args: argparse.Namespace, name: str) -> int:
    if not args.fix:
        raise usage(
            "--bones, --grow and --pin go with --fix.",
            f"bmaya skin {name} --fix shoulder_l:under --bones JOINT,JOINT --grow 6",
        )
    others = (
        args.bind,
        args.skip,
        args.bend,
        args.helpers,
        args.against,
        args.rebind,
        args.keep_shape,
        args.load,
        args.save,
        args.copy_from,
        args.rename,
        args.prune,
        args.normalize,
        args.verts,
        args.output,
        args.size,
    )
    if any(others):
        raise usage(
            "--fix takes only --bones, --grow, --pin, --free, --mirror, --max, --role and --limit.",
            f"Run the rest in a call of its own, for example: bmaya skin {name} --bend",
        )
    if len(args.names) != 1:
        raise usage(
            "--fix works on one mesh.",
            "Name it: bmaya skin body --fix shoulder_l:under --bones JOINT,JOINT",
        )
    params = {
        "name": name,
        "zone": args.fix,
        "bones": args.bones,
        "grow": args.grow,
        "pin": args.pin,
        "free": args.free,
        "mirror": args.mirror,
        "max": args.max,
        "role": args.role,
        "limit": args.limit,
    }
    return forward(args, "fix_skin", params)


def skin_fold(args: argparse.Namespace, name: str) -> int:
    if not args.fold:
        raise usage(
            "--width, --inside and --shift go with --fold.",
            f"bmaya skin {name} --fold knee_l --width 1,1",
        )
    numbers = {"width": args.width, "inside": args.inside, "shift": args.shift}
    changing = any(numbers.values())
    others = (
        args.bind,
        args.skip,
        args.bend,
        args.helpers,
        args.against,
        args.fix,
        args.bones,
        args.grow,
        args.pin,
        args.rebind,
        args.keep_shape,
        args.load,
        args.save,
        args.copy_from,
        args.rename,
        args.prune,
        args.normalize,
        args.verts,
        args.output,
        args.size,
    )
    if any(others):
        raise usage(
            "--fold takes only --width, --inside, --shift, --free, --mirror, --max, --role and "
            "--limit.",
            f"Run the rest in a call of its own, for example: bmaya skin {name} --bend",
        )
    if (args.mirror or args.max or args.free) and not changing:
        raise usage(
            "--fold without numbers only reads; --mirror, --max and --free go with an edit.",
            f"bmaya skin {name} --fold {args.fold} --width 1,1 --mirror x",
        )
    if len(args.names) != 1:
        raise usage("--fold works on one mesh.", "Name it: bmaya skin body --fold knee_l")
    params = {"name": name, "joint": args.fold, "role": args.role, "limit": args.limit}
    if not changing:
        return forward(args, "get_skin_fold", params)
    edit = {"mirror": args.mirror, "max": args.max, "free": args.free}
    return forward(args, "fold_skin", {**params, **numbers, **edit})


def skin_shape(args: argparse.Namespace, name: str, others: list[Any]) -> int:
    if any(others):
        raise usage(
            "--shape takes only --mirror, --role and --limit.",
            f"Run the rest in a call of its own, for example: bmaya skin {name} --bend",
        )
    if len(args.names) != 1:
        raise usage("--shape works on one mesh.", "Name it: bmaya skin body --shape knee_l")
    params = {
        "name": name,
        "shape": args.shape,
        "mirror": args.mirror,
        "role": args.role,
        "limit": args.limit,
    }
    return forward(args, "shape_skin", params)


def skin_replay(args: argparse.Namespace, name: str, others: list[Any]) -> int:
    if any(others) or len(args.names) != 1:
        raise usage(
            "--replay works on one mesh and takes no other flag.",
            "bmaya skin body_new --replay body",
        )
    source = "" if args.replay == "auto" else args.replay
    return forward(args, "replay_skin", {"name": name, "source": source})


def skin_free(args: argparse.Namespace, name: str, others: list[Any]) -> int:
    if any(others) or len(args.names) != 1:
        raise usage(
            "--free goes with --bind, --fix, --fold or --helpers, or alone with one mesh.",
            f"bmaya skin {name} --free shoulder_l, or bmaya skin {name} --bind ROOT --free all",
        )
    return forward(args, "free_skin", {"name": name, "zone": args.free})


def skin_bend(args: argparse.Namespace, name: str, editing: bool) -> int:
    others = (args.bind, args.skip, args.rebind, args.keep_shape, args.verts, args.max, args.rename)
    if editing or any(others):
        raise usage(
            "--bend takes only --role, --save, --against, --over, --limit, -o, --poses, --size.",
            f"Edit the weights in a call of their own, then: bmaya skin {name} --bend",
        )
    if len(args.names) > 1:
        raise usage("--bend measures one mesh.", f"Name it: bmaya skin {name} --bend")
    if args.size and not args.output:
        raise usage("--size goes with -o.", f"bmaya skin {name} --bend -o bends.png --size 2880")
    if args.over:
        if args.save or args.against or args.poses:
            raise usage(
                "--over does not go with --save, --against and --poses; with -o it draws the "
                "poses where the body comes through.",
                f"bmaya skin {name} --bend --over {args.over}",
            )
        if not args.names:
            raise usage("--over needs the clothes named.", "bmaya skin shirt --bend --over body")
        params = {"name": name, "over": args.over, "role": args.role, "limit": args.limit}
        params |= {"image": bool(args.output), "max_size": args.size}
        return forward_image(args, "check_clothes", params)
    if args.poses and not args.output:
        raise usage(
            "--poses says what the sheet shows and goes with -o; all poses are measured anyway.",
            f"bmaya skin {name} --bend --poses {args.poses} -o poses.png",
        )
    if len(args.poses.split(",")) > SHEET_POSES:
        raise usage("One sheet has room for four poses.", "Make a second sheet for the rest.")
    params = {
        "name": "".join(args.names),
        "role": args.role,
        "save": absolute(args.save) if args.save else "",
        "against": absolute(args.against) if args.against else "",
        "poses": args.poses,
        "limit": args.limit,
        "image": bool(args.output),
        "max_size": args.size,
    }
    return forward_image(args, "get_skin_bend", params)


def skin_check(args: argparse.Namespace, name: str, editing: bool) -> int:
    others = (args.bend, args.rebind, args.keep_shape, args.verts, args.max, args.rename, args.size)
    others += (args.fix, args.bones, args.grow, args.pin, args.against, args.helpers)
    others += (args.fold, args.width, args.inside, args.shift)
    if editing or any(others):
        raise usage(
            "--check takes only --mend, --skip, --role, --limit and -o.",
            f"Check first, then bind in a call of its own: bmaya skin {name} --bind ROOT",
        )
    if len(args.names) != 1:
        raise usage("--check looks at one mesh.", "Name it: bmaya skin body --check hips")
    params = {"name": name, "root": args.check, "skip": args.skip, "role": args.role}
    if args.mend:
        if args.output or args.limit:
            raise usage(
                "--mend takes only --skip and --role.",
                f"See the joints before or after it: bmaya skin {name} --check {args.check} "
                "-o joints.png",
            )
        return forward(args, "mend_joints", params)
    params = {**params, "limit": args.limit, "image": bool(args.output)}
    return forward_image(args, "check_skin", params)


def skin_helpers(args: argparse.Namespace, name: str, editing: bool) -> int:
    others = (args.bend, args.rebind, args.keep_shape, args.verts, args.limit, args.rename)
    others += (args.save, args.bind, args.skip, args.against, args.output, args.size)
    if editing or any(others):
        raise usage(
            "--helpers takes only --free, --role and --max.",
            f"Run the rest in a call of its own, for example: bmaya skin {name} --bend",
        )
    if len(args.names) != 1:
        raise usage(
            "--helpers works on one mesh.", "Name it first: bmaya skin body --helpers elbow,twist"
        )
    if args.helpers == "off" and (args.free or args.max or args.role):
        raise usage("--helpers off takes no other flag.", f"bmaya skin {name} --helpers off")
    params = {
        "name": name,
        "kinds": args.helpers,
        "role": args.role,
        "max": args.max,
        "free": args.free,
    }
    return forward(args, "helper_joints", params)


def cmd_skin(args: argparse.Namespace) -> int:
    changes = (args.load, args.copy_from, args.prune, args.normalize)
    editing = bool(args.mirror or any(changes))
    name = args.names[0] if args.names else "MESH"
    if args.shape:
        others = [*changes, args.verts, args.save, args.rebind, args.keep_shape, args.skip]
        others += [args.bend, args.rename, args.max, args.against, args.output, args.bones]
        others += [args.grow, args.pin, args.width, args.inside, args.shift, args.check]
        others += [args.replay, args.free, args.bind, args.fix, args.fold]
        return skin_shape(args, name, others)
    others = [args.verts, args.limit, args.save, args.rebind, args.keep_shape, args.skip, args.bend]
    others += [args.rename, args.max, args.role, args.against, args.output, args.bones, args.grow]
    others += [args.pin, args.width, args.inside, args.shift, args.check, args.hard, args.over]
    others.append(editing)
    if args.poses and not args.bend:
        raise usage(
            "--poses goes with --bend -o.",
            f"bmaya skin {name} --bend --poses squat,elbow_140 -o poses.png",
        )
    if args.mend and not args.check:
        raise usage("--mend goes with --check.", f"bmaya skin {name} --check ROOT --mend")
    if args.replay:
        return skin_replay(
            args, name, [*others, args.free, args.bind, args.fix, args.fold, args.helpers]
        )
    if args.free and not (args.bind or args.fix or args.fold or args.helpers):
        return skin_free(args, name, others)
    if args.hard and not args.copy_from:
        raise usage("--hard goes with --copy-from.", f"bmaya skin {name} --copy-from BODY")
    if args.over and not args.bend:
        raise usage("--over goes with --bend.", f"bmaya skin {name} --bend --over {args.over}")
    if args.check:
        return skin_check(args, name, editing)
    if args.fold or args.width or args.inside or args.shift:
        return skin_fold(args, name)
    if args.fix or args.bones or args.grow or args.pin:
        return skin_fix(args, name)
    if args.helpers:
        return skin_helpers(args, name, editing)
    if args.bend:
        return skin_bend(args, name, editing)
    if args.role or args.against:
        raise usage(
            "--role and --against go with --bend.", f"bmaya skin {name} --bend --against FILE"
        )
    if args.output or args.size:
        raise usage(
            "-o goes with --bend, where --size fits too, or with --check.",
            f"bmaya skin {name} --bend -o bends.png, or for weights in color: "
            f"bmaya views {name} --style influence -o weights.png",
        )
    if args.keep_shape and not args.rebind:
        raise usage("--keep-shape goes with --rebind.", f"bmaya skin {name} --rebind --keep-shape")
    if args.rebind:
        others = (args.bind, args.skip, args.save, args.verts, args.limit, args.max, args.rename)
        if editing or any(others):
            raise usage(
                "--rebind takes no other flag but --keep-shape.",
                f"Rebind first, then edit in a second call: bmaya skin {name} --rebind",
            )
        if not args.names:
            raise usage("--rebind needs the meshes to rebind.", "bmaya skin hand_r --rebind")
        params = {"names": ",".join(args.names), "keep_shape": args.keep_shape}
        return forward(args, "rebind_skin", params)
    if args.skip and not args.bind:
        raise usage("--skip goes with --bind.", f"bmaya skin {name} --bind hips --skip weapon_r")
    if args.bind:
        return bind_skin(args, name, editing)
    if (editing or args.save) and len(args.names) != 1:
        raise usage(
            "--save and the edits work on one mesh.", f"Name it: bmaya skin {name} --save w.json"
        )
    if (editing or args.save) and (args.verts or args.limit):
        raise usage("--verts and --limit go with the report.", f"bmaya skin {name} --verts 0:20")
    if args.save and (editing or args.max):
        raise usage(
            "--save writes the weights as they are; it takes no other flag.",
            f"Save first, then edit in a second call: bmaya skin {name} --prune.",
        )
    if args.rename and not (args.load or args.copy_from):
        raise usage(
            "--rename maps the joint names of --load or --copy-from.",
            f'bmaya skin {name} --load weights.json --rename "{{}}_r"',
        )
    if args.mirror and args.load:
        raise usage(
            "--mirror does not go with --load.",
            f"Load first, then mirror: bmaya skin {name} --mirror +x.",
        )
    if args.save:
        params = {"name": name, "path": absolute(args.save)}
        return forward(args, "save_skin_weights", params)
    if editing:
        params = {
            "name": name,
            "load": absolute(args.load) if args.load else "",
            "copy_from": args.copy_from,
            "hard": args.hard,
            "mirror": args.mirror,
            "rename": args.rename,
            "prune": args.prune,
            "normalize": args.normalize,
            "max": args.max,
        }
        return forward(args, "edit_skin", params)
    params = {
        "names": ",".join(args.names),
        "max": args.max,
        "verts": args.verts,
        "limit": args.limit,
    }
    return forward(args, "get_skin_info", params)


def bind_skin(args: argparse.Namespace, name: str, editing: bool) -> int:
    if len(args.names) != 1:
        raise usage("--bind works on one mesh.", f"Name it first: bmaya skin {name} --bind hips")
    if editing or args.save or args.verts or args.limit or args.rename:
        raise usage(
            "--bind takes no other flag but --skip, --max and --free.",
            f"Bind first, then edit in a second call: bmaya skin {name} --bind hips",
        )
    params = {
        "name": name,
        "root": args.bind,
        "skip": args.skip,
        "max": args.max,
        "free": args.free,
    }
    return forward(args, "bind_skin", params)


def file_skeleton(path: str) -> dict[str, Any]:
    """The joints of a model file, read here because the readers live in the command line."""
    from bmaya_cli.modelfile import read

    contents = read(absolute(path))
    if not contents.joints:
        raise CommandFailed(
            f"{Path(path).name} has no skeleton.",
            hint=f"`bmaya inspect {path}` shows what the file holds.",
            logged="the --against file has no skeleton",
        )
    return {
        "path": contents.path,
        "unit_scale": contents.unit_scale,
        "joints": [
            {
                "name": joint.name,
                "parent": joint.parent,
                "at": list(joint.at),
                "axes": [list(axis) for axis in joint.axes],
            }
            for joint in contents.joints
        ],
    }


def cmd_bones(args: argparse.Namespace) -> int:
    report = args.against or args.axes or args.limit or args.mirror or args.rename
    if args.bind:
        if report or args.orient or args.up:
            raise usage(
                "--bind moves the joints; it takes no other flag.",
                "Pose first, then look: bmaya bones ROOT --axes",
            )
        return forward(args, "set_pose", {"names": ",".join(args.names)})
    if args.up and not args.orient:
        raise usage("--up goes with --orient.", "bmaya bones arm_r --orient xy --up z")
    if args.orient:
        if report:
            raise usage(
                "--orient changes the joints; it takes no report flag but --up.",
                "Orient first, then look: bmaya bones ROOT --axes",
            )
        params = {"names": ",".join(args.names), "orient": args.orient, "up": args.up}
        return forward(args, "orient_joints", params)
    if args.rename and not args.against:
        raise usage(
            "--rename maps the joint names of --against FILE.",
            'bmaya bones hand_r --against hands.glb --rename "{}_r"',
        )
    params: dict[str, Any] = {
        "names": ",".join(args.names),
        "axes": args.axes,
        "limit": args.limit,
        "mirror": args.mirror,
        "rename": args.rename,
    }
    if args.against:
        params["against"] = file_skeleton(args.against)
    return forward(args, "get_bones", params)


def cmd_clip(args: argparse.Namespace) -> int:
    edits = [
        flag
        for flag, on in (("--add", args.add), ("--set", args.set), ("--remove", args.remove))
        if on
    ]
    if len(edits) > 1:
        raise usage(f"{' and '.join(edits)} do not go together.", "bmaya clip NAME --add 0:30")
    if args.keys and not args.remove:
        raise usage("--keys goes with --remove.", "bmaya clip NAME --remove --keys")
    if (args.node or args.gap) and not args.add:
        raise usage("--node and --gap go with --add.", "bmaya clip NAME --add 30 --gap 20")
    if edits and not args.name:
        raise usage("Name the clip.", f"bmaya clip walk {edits[0]} ...")
    if not edits:
        return forward(args, "get_clips", {"name": args.name, "limit": args.limit})
    params = {
        "name": args.name,
        "add": args.add,
        "set": args.set,
        "remove": args.remove,
        "keys": args.keys,
        "node": args.node,
        "gap": args.gap,
    }
    return forward(args, "edit_clip", params)


def cmd_mirror(args: argparse.Namespace) -> int:
    params = {"name": args.name, "axis": args.axis, "new_name": args.new_name}
    return forward(args, "mirror_node", params)


def cmd_wrap(args: argparse.Namespace) -> int:
    if args.same_size and (args.in_place or args.scale or args.flip):
        raise usage(
            "--same-size only moves TARGET: it goes without --in-place, --scale and --flip.",
            f"bmaya wrap {args.base} {args.target} --same-size",
        )
    if (args.views or args.size) and not args.output:
        raise usage(
            "--views and --size go with -o.", f"bmaya wrap {args.base} {args.target} -o wrap.png"
        )
    edits = (args.add, args.set, args.line, args.remove, args.accept)
    edits += (args.mirror, args.propose)
    if args.points or any(edits) or args.show or args.only:
        return wrap_points(args)
    params = {
        "base": args.base,
        "target": args.target,
        "keep": args.keep,
        "on_target": args.on_target,
        "name": args.name,
        "scale": args.scale,
        "flip": args.flip,
        "in_place": args.in_place,
        "same_size": args.same_size,
        "morph": args.morph,
        "onto": args.onto,
        "region": args.region,
        "hold": args.hold,
        "free": args.free,
        "symmetry": args.symmetry,
        "feather": args.feather,
        "image": bool(args.output),
        "views": args.views,
        "max_size": args.size,
    }
    if args.feather is not None and not (args.region or args.hold):
        raise usage("--feather goes with --region or --hold.", "bmaya wrap --help")
    if args.on_target and args.keep != "mesh":
        raise usage(
            "--on-target goes with --keep mesh: a blend shape target stays on BASE.",
            f"bmaya wrap {args.base} {args.target} --on-target",
        )
    if args.output and args.keep == "none":
        raise usage(
            "--keep none gives numbers only; -o goes with --keep mesh or --keep shape.",
            f"bmaya wrap {args.base} {args.target} --keep shape -o wrap.png",
        )
    return forward_image(args, "wrap_mesh", params)


def wrap_points(args: argparse.Namespace) -> int:
    pair = f"bmaya wrap {args.base} {args.target}"
    wrap_only = (
        args.name,
        args.on_target,
        args.views,
        args.region,
        args.hold,
        args.morph,
        args.free,
        args.symmetry,
        args.feather is not None,
    )
    if args.keep != "mesh" or any(wrap_only):
        raise usage(
            "--keep, --on-target, --name, --views, --region, --hold, --free, --morph, --symmetry "
            "and --feather go with a wrap, not with the point options.",
            f"{pair} --points -o pairs.png",
        )
    if (args.show or args.only) and not args.output:
        raise usage("--show and --only go with -o.", f"{pair} --points --show overview -o o.png")
    params = {
        "base": args.base,
        "target": args.target,
        "add": args.add,
        "set": args.set,
        "line": args.line,
        "remove": ",".join(args.remove),
        "accept": ",".join(args.accept),
        "mirror": args.mirror,
        "propose": args.propose,
        "show": args.show,
        "only": args.only,
        "scale": args.scale,
        "flip": args.flip,
        "in_place": args.in_place,
        "same_size": args.same_size,
        "onto": args.onto,
        "image": bool(args.output),
        "max_size": args.size,
    }
    return forward_image(args, "wrap_points", params)


def cmd_transfer(args: argparse.Namespace) -> int:
    params = {
        "name": args.source,
        "to": args.target,
        "targets": args.targets,
        "follow": args.follow,
    }
    return forward(args, "transfer_shapes", params)


def cmd_file(args: argparse.Namespace) -> int:
    if args.action == "status":
        if args.path or args.force or args.discard:
            raise usage("status takes no path, --force or --discard.", "bmaya file status")
        return forward(args, "scene_status", {})
    if args.namespace and args.action != "import":
        raise usage("--namespace goes with import.", "bmaya file import FILE.fbx --namespace src")
    suffix = Path(args.path).suffix.lower()
    mesh_data = args.action == "import" and suffix == ".json"
    if args.onto and not mesh_data:
        raise usage(
            "--onto goes with the import of a .json mesh file.",
            "bmaya file import FILE.json --onto MESH",
        )
    params = {
        "action": args.action,
        "path": absolute(args.path) if args.path else "",
        "force": args.force,
        "discard": args.discard,
        "namespace": args.namespace,
    }
    if mesh_data:
        if args.namespace:
            raise usage(
                "A mesh file is imported without a namespace.",
                "--namespace works for .ma, .mb, .fbx and .obj.",
            )
        return forward(args, "import_mesh", {"path": params["path"], "onto": args.onto})
    if args.action == "import" and suffix in (".glb", ".gltf"):
        if args.namespace:
            raise usage(
                "A glTF import keeps the names of the file, without a namespace.",
                "--namespace works for .ma, .mb, .fbx and .obj.",
            )
        return forward(args, "import_gltf", {"path": params["path"]})
    return forward(args, "scene_file", params)


def cmd_undo(args: argparse.Namespace) -> int:
    return forward(args, "undo", {"steps": args.steps, "force": args.force})


def cmd_wait(args: argparse.Namespace) -> int:
    manager = manager_for(args, autostart=False)
    session, result = manager.call_session("late_result", {})
    picture = manager.late_picture(session)
    if picture is None or "path" not in result:
        emit(result)
        return EXIT_OK
    deliver_png(argparse.Namespace(**picture), session, result)
    manager.drop_picture(session)
    return EXIT_OK


def cmd_sessions(args: argparse.Namespace) -> int:
    manager = manager_for(args, autostart=False)
    listing = manager.list_sessions()
    listing["client"] = manager.label
    emit(listing)
    return EXIT_OK


def cmd_status(args: argparse.Namespace) -> int:
    manager = manager_for(args, autostart=False)
    listing = manager.list_sessions()
    listing["client"] = manager.label
    alive = {entry["id"]: entry for entry in listing["sessions"]}
    only = next(iter(alive)) if len(alive) == 1 else ""
    picked = manager.override or manager.current or only
    if not alive and not picked:
        listing["note"] = "no Maya runs; the next command that needs one starts it"
    elif not picked:
        listing["note"] = "several Mayas run: pick one with `bmaya use ID` or --session ID"
    elif alive.get(picked, {}).get("busy"):
        listing["note"] = f"session {picked} is running a command; `bmaya wait` prints its result"
    else:
        listing["scene"] = manager.call("scene_status", {})
    emit(listing)
    return EXIT_OK


def cmd_use(args: argparse.Namespace) -> int:
    session = manager_for(args, autostart=False).use_session(args.id)
    emit(session.to_dict(current=True))
    return EXIT_OK


def cmd_start(args: argparse.Namespace) -> int:
    scene = ""
    if args.scene:
        scene = absolute(args.scene)
        if not Path(scene).is_file():
            raise CommandFailed(
                f"Scene file not found: {scene}", logged="the --scene file was not found"
            )
    home = bmaya_home()
    label = label_of(args)
    launcher = Launcher(home, GUI if args.gui else HEADLESS, scene=scene)
    manager = SessionManager(home, label, launcher=launcher, store=StateStore(home, label))
    session = manager.start(START_WAIT)
    emit(session.to_dict(current=True))
    return EXIT_OK


def cmd_stop(args: argparse.Namespace) -> int:
    manager = manager_for(args, autostart=False)
    if args.id:
        manager.override = args.id.strip()
    if args.kill:
        if args.discard:
            raise usage(
                "--kill loses unsaved work by itself and takes no --discard.",
                "bmaya stop --discard",
            )
        emit(manager.kill(args.force, STOP_WAIT))
        return EXIT_OK
    session, reply = manager.call_session("stop", {"force": args.force, "discard": args.discard})
    deadline = time.monotonic() + (STOP_WAIT if session.headless else WINDOW_STOP_WAIT)
    pid = int(session.id)
    while pid_alive(pid) and time.monotonic() < deadline:
        time.sleep(STOP_POLL)
    manager.forget(session.id)
    emit({**reply, "stopped": session.id, "exited": not pid_alive(pid)})
    return EXIT_OK


def cmd_guide(args: argparse.Namespace) -> int:
    from bmaya_cli.cli import TOPICS
    from bmaya_cli.pages import note_guide

    note_guide(args.topic, args.client)
    folder = Path(__file__).with_name("guide")
    names = {"": ["core"], "all": ["core", *TOPICS]}.get(args.topic, [args.topic])
    texts = [(folder / f"{name}.md").read_text(encoding="utf-8") for name in names]
    sys.stdout.write("\n".join(texts))
    return EXIT_OK
