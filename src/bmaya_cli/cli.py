import argparse
import difflib
import importlib
import itertools
import re
import sys
import time
from collections.abc import Callable, Iterable, Sequence
from pathlib import Path
from typing import IO, NoReturn

from bmaya_cli import __version__

LOG_TAIL = 20
STATS_DAYS = 14
# Under the two minutes an agent's tool call gets by default.
WAIT = 100.0

DESCRIPTION = """\
bmaya drives Autodesk Maya from the command line, for AI agents and scripts.

Each command talks to a running Maya, prints one line of JSON on stdout and exits.
Errors go to stderr as "error: ..." and "hint: ..." lines. With no Maya running,
the first command starts one without a window and says so in a "note: ..." line
on stderr; that Maya stays up until `bmaya stop`.
"""

EPILOG = """\
exit codes:
  0  done
  1  the command failed; stderr says why and what to do next
  2  bad arguments
  3  not ready: Maya is still starting, or still runs a command that was sent and
     outlasted --wait (default 100 s). Do not resend that command: `bmaya wait`
     prints its result when it ends.

a typical loop:
  bmaya scene                               # what is in the scene
  bmaya exec "cmds.polyCube(name='crate')"  # change it with maya.cmds
  bmaya shot -o shot.png                    # look at the result
  bmaya undo                                # take your last step back
  bmaya stop                                # end a Maya you started, after saving

`bmaya COMMAND --help` explains one command. `bmaya guide` prints the short manual
for agents; `bmaya guide TOPIC` explains one group (topics in brackets above).
"""

GROUPS = (
    ("look at the scene", "look", ("scene", "object", "shot", "views", "inspect")),
    ("change it", "code", ("exec", "batch", "undo", "file")),
    (
        "modeling",
        "model",
        ("audit", "diff", "topo", "remesh", "reduce", "cleanup", "lod", "uv", "ao", "wrap"),
    ),
    ("skin and skeleton", "skin, bones", ("skin", "transfer", "bones", "mirror")),
    ("animation", "anim", ("anim", "clip", "rig", "motion", "playblast")),
    ("export", "export", ("export",)),
    ("sessions", "sessions", ("status", "wait", "sessions", "use", "start", "stop")),
    ("tool", "", ("guide", "install", "uninstall", "doctor", "logs")),
)

TOPICS = (
    "look",
    "code",
    "model",
    "uv",
    "wrap",
    "skin",
    "bones",
    "anim",
    "export",
    "sessions",
    "blender",
)

COMMAND_TOPICS = {
    "uv": "uv",
    "skin": "skin",
    "transfer": "skin",
    "bones": "bones",
    "mirror": "bones",
    "views": "model",
    "wrap": "wrap",
    "inspect": "export",
}

Runner = Callable[[argparse.Namespace], int]


def topic_for(command: str) -> str:
    """The page of the manual that explains a command; some groups name two, for their title."""
    group = next((topic for _, topic, names in GROUPS if command in names), "")
    return COMMAND_TOPICS.get(command, group)


def lazy(module: str, name: str) -> Runner:
    """Commands load their module on use, so `bmaya scene` does not pay for `bmaya install`."""

    def run(args: argparse.Namespace) -> int:
        return getattr(importlib.import_module(f"bmaya_cli.{module}"), name)(args)

    return run


# Names agents try for a command: guessed in their sessions, or gone since.
GUESSED_COMMANDS = {
    "py": ("exec",),
    "python": ("exec",),
    "ps": ("status", "sessions"),
    "textures": ("scene --textures",),
    "pose": ("bones --bind",),
}

# Pages of the manual that were taken for commands, with what does the work they describe.
PAGE_COMMANDS = {
    "look": "`bmaya shot` and `bmaya views` take pictures",
    "code": "`bmaya exec` runs Python",
}

# Options asked of the wrong command; "" stands for a word too many.
ELSEWHERE = {
    ("shot", "--style"): "styles are drawn by `bmaya views NAME --style STYLE`; "
    "`shot` renders the scene as it is, with --light and --camera.",
    ("diff", ""): "two meshes: `bmaya diff A --against B`.",
}

# Other names of the styles of `views`, taken as they are.
STYLE_NAMES = {"wireframe": "wire", "plain": "clay"}

# Words for a look that is a style under a name of its own.
GUESSED_STYLES = {
    **dict.fromkeys(("edges", "mesh", "topology"), "wire"),
    **dict.fromkeys(("gray", "grey", "solid", "smooth", "matcap", "lambert", "sculpt"), "clay"),
    **dict.fromkeys(("textured", "texture", "render", "lit", "beauty"), "shaded"),
    **dict.fromkeys(("reflection", "normals", "curvature"), "zebra"),
    **dict.fromkeys(("outline", "mask", "black"), "silhouette"),
    **dict.fromkeys(("uv", "uvs", "grid"), "checker"),
    **dict.fromkeys(("skin", "heat", "heatmap"), "weights"),
    **dict.fromkeys(("transparent", "ghost"), "xray"),
}

# argparse takes `-10:5` for an option, and `--frames -10:5` fails; it does not take `-10`.
NEGATIVE_FRAMES = re.compile(r"-\.?\d")


def nearest(word: str, names: Iterable[str]) -> str:
    found = difflib.get_close_matches(word, list(names), n=1, cutoff=0.75)
    return found[0] if found else ""


class Parser(argparse.ArgumentParser):
    """Usage errors as `error:` and `hint:` lines that name the nearest command or option."""

    # What the whole command line was; a subcommand parser only sees its own part.
    argv: Sequence[str] = ()

    def __init__(self, *args: object, **kwargs: object) -> None:
        super().__init__(*args, **kwargs)  # type: ignore[arg-type]
        self.commands: dict[str, Parser] = {}
        self._negative_number_matcher = NEGATIVE_FRAMES

    def parse_args(  # type: ignore[override]
        self, args: Sequence[str] | None = None, namespace: argparse.Namespace | None = None
    ) -> argparse.Namespace:
        Parser.argv = sys.argv[1:] if args is None else list(args)
        parsed, extra = self.parse_known_args(args, namespace)
        if extra:
            command = self.commands.get(getattr(parsed, "command", None) or "", self)
            options = [name for action in command._actions for name in action.option_strings]
            flags = [word for word in extra if word.startswith("-")]
            flag = flags[0].partition("=")[0] if flags else ""
            near = nearest(flag, options) if flag else ""
            from bmaya_cli.refusals import note_unrecognized

            note_unrecognized(command.prog, extra, Parser.argv)
            hint = ELSEWHERE.get((getattr(parsed, "command", None) or "", flag), "")
            if near and not hint:
                hint = f"did you mean `{near}`?"
            command.fail(f"unrecognized arguments: {' '.join(extra)}", hint)
        name = getattr(parsed, "command", None)
        if name in self.commands:
            from bmaya_cli.uses import uses_of

            parsed.uses = uses_of(self.commands[name], name, Parser.argv)
        return parsed

    def error(self, message: str) -> NoReturn:
        from bmaya_cli.refusals import note_usage

        note_usage(self.prog, message, Parser.argv)
        wrong = re.search(r"invalid choice: '([^']*)' \(choose from (.*)\)", message)
        hint = ""
        if wrong and self.commands:
            hint = self.meant(wrong[1])
        elif wrong:
            styles = GUESSED_STYLES if message.startswith("argument --style:") else {}
            choices = wrong[2].replace("'", "").split(", ")
            near = styles.get(wrong[1]) or nearest(wrong[1], choices)
            hint = f"did you mean `{near}`?" if near else ""
        elif message == "argument --compare: expected one argument":
            hint = compare_call(Parser.argv)
        self.fail(message, hint)

    def meant(self, word: str) -> str:
        """What to call instead of a word that is no command."""
        if word in TOPICS:
            page = f"`{word}` is a page of the manual: `{self.prog} guide {word}`."
            does = PAGE_COMMANDS.get(word)
            return f"{page} {does}." if does else page
        names = GUESSED_COMMANDS.get(word) or (nearest(word, self.commands),)
        near = " or ".join(f"`{self.prog} {name}`" for name in names if name)
        return f"did you mean {near}?" if near else ""

    def print_help(self, file: IO[str] | None = None) -> None:  # type: ignore[override]
        from bmaya_cli.pages import note_help

        note_help(self.prog, Parser.argv)
        super().print_help(file)

    def fail(self, message: str, hint: str) -> NoReturn:
        listed = "the commands" if self.commands else "its options, with examples"
        help_line = f"`{self.prog} --help` lists {listed}."
        self.exit(2, f"error: {message}\nhint: {f'{hint} {help_line}'.strip()}\n")


def compare_call(argv: Sequence[str]) -> str:
    """The call that was meant by `views A B --compare`: the other mesh follows the option."""
    after = list(argv)[list(argv).index("views") + 1 :]
    names = list(itertools.takewhile(lambda word: not word.startswith("-"), after))
    if len(names) < 2:
        return "--compare takes the other mesh or `mark`: `bmaya views NAME --compare OTHER`."
    return f"--compare takes the second mesh: `bmaya views {names[0]} --compare {names[1]}`."


class CodeOnce(argparse.Action):
    """`exec CODE` and `exec -c CODE` fill the same value; giving it twice is a usage error."""

    def __call__(
        self,
        parser: argparse.ArgumentParser,
        namespace: argparse.Namespace,
        values: object,
        option_string: str | None = None,
    ) -> None:
        if not values:
            return
        if getattr(namespace, self.dest):
            parser.error("pass the code once: as CODE or after -c")
        setattr(namespace, self.dest, values)


def examples(*lines: str) -> str:
    return "examples:\n" + "\n".join(f"  {line}" for line in lines)


def frame_size(text: str) -> tuple[int, str]:
    """--size 1280, or 1280x720: the longest side, and the frame shape as an aspect."""
    width, cross, height = text.lower().partition("x")
    try:
        sides = [int(width), int(height)] if cross else [int(width)]
    except ValueError:
        sides = [0]
    if min(sides) <= 0:
        raise argparse.ArgumentTypeError(
            f"'{text}' is no size: give the longest side, like 1280, or 1280x720"
        )
    return max(sides), f"{width}:{height}" if cross else ""


def style_name(text: str) -> str:
    return STYLE_NAMES.get(text.lower(), text.lower())


def day_count(text: str) -> int:
    if not text.isdecimal() or not int(text):
        raise argparse.ArgumentTypeError(f"'{text}' is no number of days: give 1 or more")
    return int(text)


def add_frames(command: argparse.ArgumentParser, what: str) -> None:
    group = command.add_mutually_exclusive_group()
    group.add_argument(
        "--frames",
        default="",
        metavar="SPEC",
        help=f"{what}: 1,12,24 or a range 0:30, -10:20 or 0:30:2 (both ends included)",
    )
    group.add_argument(
        "--clip",
        default="",
        metavar="NAME",
        help="the frames of a Game Exporter clip or time slider bookmark (`bmaya anim` lists them)",
    )


def add_state(command: argparse.ArgumentParser, at: bool = True) -> None:
    group = command.add_argument_group(
        "scene state for this command only",
        "Look at or measure a pose, a blend shape or a switch without changing the scene:\n"
        "the values go back afterwards, keyed channels too, and nothing goes on the undo\n"
        "queue. `state` in the result lists each value as it was and as it was held.",
    )
    if at:
        group.add_argument(
            "--at",
            default="",
            metavar="FRAME",
            help="run at this frame, then go back to the current one",
        )
    group.add_argument(
        "--with",
        dest="with_values",
        action="append",
        default=[],
        metavar="NODE.ATTR=VALUE",
        help="hold this value while the command runs: thigh_l.rx=90, hips.t=0,10,0, "
        "body_blendShape.arm_up=1, an enum by name, roof_*.visibility=off for every match; "
        "repeat for more",
    )


def add_target(group: argparse._ArgumentGroup, top_level: bool) -> None:
    default = "" if top_level else argparse.SUPPRESS
    group.add_argument(
        "--session",
        default=default,
        metavar="ID",
        help="Maya session to talk to for this one command (see `bmaya sessions`)",
    )
    group.add_argument(
        "--client",
        default=default,
        metavar="LABEL",
        help="name this caller; by default it is derived from the agent that runs the command "
        "(env BMAYA_CLIENT sets it too)",
    )
    group.add_argument(
        "--wait",
        type=float,
        default=WAIT if top_level else argparse.SUPPRESS,
        metavar="SECONDS",
        help=f"how long this call waits for the command before exit code 3 (default {WAIT:g}); "
        "the command goes on in Maya and `bmaya wait` prints its result",
    )


def build_parser() -> argparse.ArgumentParser:
    parser = Parser(
        prog="bmaya",
        description=DESCRIPTION,
        epilog=EPILOG,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--version", action="version", version=f"bmaya {__version__}")
    commands = parser.add_subparsers(
        dest="command", metavar="COMMAND", title="commands", help="one of the commands below"
    )
    parser.commands = commands.choices
    summaries: dict[str, str] = {}

    # Accepted before and after the command name. The copy on a command has no default, so
    # it does not wipe a value given before the name.
    add_target(parser.add_argument_group("which Maya, and who is asking"), top_level=True)
    maya = Parser(add_help=False)
    add_target(maya.add_argument_group("which Maya, and who is asking"), top_level=False)

    def add(
        name: str,
        runner: str,
        summary: str,
        details: str = "",
        epilog: str = "",
        module: str = "commands",
        for_maya: bool = True,
        counted: bool = True,
    ) -> argparse.ArgumentParser:
        summaries[name] = summary
        command = commands.add_parser(
            name,
            description=details or summary,
            epilog=epilog,
            parents=[maya] if for_maya else [],
            formatter_class=argparse.RawDescriptionHelpFormatter,
        )
        # A command that sends a Maya nothing to journal cannot be counted as used.
        command.set_defaults(run=lazy(module, runner), counted=for_maya and counted)
        return command

    scene = add(
        "scene",
        "cmd_scene",
        "list the scene: file, units, fps, selection, nodes; materials; texture paths",
        "Prints the scene file, unit, up axis, fps, frame range, the selection and the nodes.\n"
        "Without filters the nodes are the top-level ones. `shown` and `total` say how many\n"
        "matched. `sets` lists the object sets somebody made: how many members, of what, on\n"
        "which nodes.\n\n"
        "--materials lists the materials instead: type, colour as it looks on screen and as\n"
        "stored in the rendering space (`space`), texture file and whether it is found, the\n"
        "nodes it is on (`faces` when only on some faces), and how many are on nothing\n"
        "(`unused`). Maya's default materials are left out while nothing uses them.\n\n"
        "--textures lists the file texture nodes, all or the named ones: path, whether the\n"
        "image is on disk (`found`) and its colour space. `missing` counts the ones not on\n"
        "disk. --from OLD --to NEW changes the paths that lie in the folder OLD, or are the\n"
        "file OLD, and keeps the rest of each path. --textures NODE --to FILE gives the named\n"
        "nodes one file. Every new image must be on disk, or nothing changes. Colour spaces\n"
        "stay as they were. It is one undo step. For one picture with another texture use\n"
        "`shot --with NODE.fileTextureName=FILE`.",
        examples(
            "bmaya scene",
            "bmaya scene --query barrel            # names containing 'barrel'; * and ? work",
            "bmaya scene --type joint --limit 200  # every joint",
            "bmaya scene --materials               # colours, textures, where each is assigned",
            "bmaya scene --textures --missing      # images that are not on disk",
            "bmaya scene --textures --from D:/old/tex --to D:/new/tex",
            'bmaya scene --textures "wall_*" --from D:/old --to D:/new   # only these nodes',
            "bmaya scene --textures crate_file --to tex/crate_v2.png",
        ),
    )
    scene.add_argument("-q", "--query", default="", help="name filter, substring or wildcard")
    kind = scene.add_mutually_exclusive_group()
    kind.add_argument("-t", "--type", default="", help="Maya node type: mesh, joint, camera, ...")
    kind.add_argument("--materials", action="store_true", help="list the materials instead")
    kind.add_argument(
        "--textures",
        nargs="*",
        metavar="NODE",
        help="list the file textures instead: all, or these nodes (* and ? work)",
    )
    scene.add_argument(
        "--missing", action="store_true", help="with --textures: only images not on disk"
    )
    scene.add_argument(
        "--from",
        dest="old",
        default="",
        metavar="OLD",
        help="with --textures: the folder or file to replace",
    )
    scene.add_argument(
        "--to",
        dest="new",
        default="",
        metavar="NEW",
        help="with --textures: the new folder or file",
    )
    scene.add_argument("-n", "--limit", type=int, default=0, help="most to list (default 50)")

    obj = add(
        "object",
        "cmd_object",
        "describe nodes: transform, bbox, mesh counts, materials, keys",
        "One node: the world transform, bounding box, shape, vertex and triangle counts, UV\n"
        "sets, materials, construction history and animated attributes.\n\n"
        "`drivers` lists what sets its attributes besides its own keys: a constraint and its\n"
        "targets, a driven key and the attribute driving it, a direct connection, or a network\n"
        "of utility nodes with the node types it passes and the attributes it reads. A mesh\n"
        "adds `deformers` in the order they run, with each blend shape target's weight and\n"
        "what drives it. Read it before setting a value something else controls.\n\n"
        "Several names, names with commas, or a wildcard (* and ?, quoted) give a short entry\n"
        "per node in `nodes` instead, so no `exec` loop is needed: name, type, `verts` and\n"
        "`tris` of the meshes in or under it (`meshes` says how many when more than one) and\n"
        "`bbox` (lowest x y z, highest x y z, world, scene unit). `visible: false` means its\n"
        "own `visibility` is off; `hidden_by` that a parent, a display layer, a drawing\n"
        "override or its shape hides it. Neither field: it is drawn. A wildcard that matches\n"
        "one node gives the full reply; names that match nothing are in `missing`. A wildcard\n"
        "does not reach into namespaces: write 'ns:*'.",
        examples(
            "bmaya object crate",
            'bmaya object "|props|crate"   # a full path when names clash',
            "bmaya object body             # its deformers, blend shapes and their drivers",
            'bmaya object crate barrel "wall_*"    # a line of counts, box, visibility each',
            'bmaya object "*_geo" --limit 200',
        ),
    )
    obj.add_argument("names", nargs="+", metavar="name", help="node names, paths or wildcards")
    obj.add_argument(
        "-n", "--limit", type=int, default=0, help="most entries of several nodes (default 50)"
    )

    execute = add(
        "exec",
        "cmd_exec",
        "run Python inside Maya (cmds, mel, om, np, math and the bm helpers are preloaded)",
        "Runs Python on Maya's main thread as one undo step. `cmds`, `mel`, `om`\n"
        "(OpenMaya 2), `np` (numpy) and `math` are already imported. Assign to a variable\n"
        "named `result` to get a value back; what the code prints comes back as `stdout`.\n"
        "Each call starts with a fresh namespace: names from an earlier call are gone, but\n"
        "imported modules stay loaded (importlib.reload one you edited).\n\n"
        "The code comes from the argument, from -f FILE, or from stdin. Use stdin or a file for\n"
        "anything with quotes or several lines, so the shell does not mangle it.\n\n"
        "`bm` holds helpers that return numpy arrays in the scene unit: bm.points(mesh),\n"
        "bm.points(mesh, bind=True), bm.set_points (one undo step), bm.matrix, bm.turn,\n"
        "bm.aim, bm.twist, bm.edges, bm.neighbors, bm.triangles, bm.mirror, bm.closest and\n"
        "bm.skin(mesh) with .weights, .pose() and .unpose(), and bm.material(name, '#c82828'),\n"
        "a lambert from a colour as it looks on screen. print(bm.__doc__) lists them.",
        examples(
            'bmaya exec "result = cmds.ls(selection=True)"',
            "bmaya exec -f build_barrel.py",
            "bmaya exec <<'PY'                         # bash, zsh",
            'cube = cmds.polyCube(name="crate")[0]',
            "result = cmds.ls(cube, long=True)",
            "PY",
            "Get-Content build.py -Raw | bmaya exec     # PowerShell",
            "bmaya exec \"result = bm.points('body').max(axis=0).tolist()\"",
        ),
    )
    execute.add_argument(
        "code",
        nargs="?",
        default="",
        action=CodeOnce,
        help="Python source; '-' or nothing reads stdin",
    )
    execute.add_argument(
        "-c", dest="code", metavar="CODE", action=CodeOnce, help="the same as CODE, as in python -c"
    )
    execute.add_argument("-f", "--file", default="", help="read the code from this file")

    batch = add(
        "batch",
        "cmd_batch",
        "run several bmaya commands in order in one call",
        "Runs one bmaya command per line, in order, in this one process: build, export and\n"
        "pictures in one call. Each prints the line of JSON it prints alone, as soon as it\n"
        "ends, and does what it does alone (a picture goes to -o, an export is read back).\n"
        "The word `bmaya` at the start of a line is optional; blank lines and lines starting\n"
        "with # are skipped. Quote like a shell; a backslash stays a backslash.\n\n"
        "Every line is checked first: one that does not parse exits with code 2 and nothing\n"
        "runs. The first command that fails stops the batch with its own exit code, and\n"
        "stderr names that line and the lines not run. --session, --client and --wait carry\n"
        "to every line; --wait is the time for the whole batch. Code for exec comes from an\n"
        "argument or -f, since the steps are what stdin holds.",
        examples(
            "bmaya batch -f steps.txt",
            "bmaya batch --wait 580 -f steps.txt   # a long build, with a 10-minute tool call",
            "bmaya batch <<'EOF'                   # bash, zsh",
            "exec -f build.py",
            "export out/level.glb",
            "shot --camera cam_r01 --with roof.visibility=off -o r01.png",
            "EOF",
        ),
        module="batch",
        counted=False,
    )
    batch.add_argument("-f", "--file", default="", help="read the steps from this file")

    shot = add(
        "shot",
        "cmd_shot",
        "save a viewport screenshot (or a contact sheet of frames) as PNG",
        "Writes a PNG of the viewport and prints its path, width and height. Open that file to\n"
        "look at the scene. With --frames the frames are laid out in one contact sheet, which\n"
        "is the cheap way to review an animation. A range takes both ends (0:30 is 31\n"
        "frames) and is thinned evenly to the 12 tiles of a sheet.\n\n"
        "A Maya without a window renders offscreen from `persp` or the camera you name, in\n"
        "the shape of the render resolution; frame the subject with --fit NAME or shoot\n"
        'from a place with --camera "at=.. to=..".\n\n'
        "--light changes the lighting for this shot only:\n"
        "unlit shows texture and base colors as they are, soft adds an even studio light,\n"
        "day replaces the scene's lights with a sun that casts shadows and a fill, scene uses\n"
        "the scene's lights. The soft and day lights follow the camera, so shadows read in\n"
        "every picture; for a sun fixed in the scene, make a light with depth-map shadows and\n"
        "use --light scene. A depth map treats glass as opaque: inside a closed building day\n"
        "puts everything in the roof's shadow.\n\n"
        "--trail draws the world path of up to 4 nodes over the frames (or the playback\n"
        "range for one frame): a dot per frame, so spacing shows, a bigger dot with its\n"
        "number on each key, and a ring where the node is on each tile.\n\n"
        "--fit frames the named nodes on every frame of the shot with a temporary copy of\n"
        "the camera, which keeps its direction; the camera itself is not touched. A set\n"
        "frames its members (vertices, faces, objects); a zone as in `views --fit`\n"
        "(near:knee_l:5 around a node, near:0,90,4:5 around a point; vtx:ids only in a scene\n"
        "that shows one mesh).\n\n"
        '--camera "at=X,Y,Z to=X,Y,Z fov=DEG" shoots from a place instead of a camera node:\n'
        "where it stands, the point it looks at, and the horizontal angle (default about 54)\n"
        "or width=SIZE for an orthographic view. It is upright in the scene's up axis; looking\n"
        "straight down, the screen's top is where Maya's top camera has it. Near and far take\n"
        "in the whole scene. No camera is left in the scene.\n\n"
        "`camera` in the reply is the camera that took the picture (the fitted copy with\n"
        "--fit, at the first frame of a sheet): position, XYZ rotation, target, fov (the\n"
        "picture's horizontal angle) or width, near and far, in the scene unit (`unit`, `up`).\n"
        "The PNG keeps it too, with the scene file name, light and --with items (no folders):\n"
        "`bmaya inspect PICTURE.png` prints them and --camera PICTURE.png shoots from there.\n\n"
        "--only A,B hides every mesh, curve and surface not under these nodes for this shot;\n"
        "lights stay as they are. --with takes * and ? in node names, so\n"
        "--with roof_*.visibility=off hides a set by name.",
        examples(
            "bmaya shot -o shot.png",
            "bmaya shot --camera front --size 1200 -o front.png",
            'bmaya shot --camera "at=95,70,95 to=0,8,0 fov=50" -o hall.png',
            'bmaya shot --camera "at=0,100,0 to=0,0,0 width=40" -o plan.png',
            "bmaya shot --camera hall.png -o hall_after.png   # the camera of an older shot",
            "bmaya shot --only hero,crate --fit hero -o hero.png",
            'bmaya shot --with "roof_*.visibility=off" -o inside.png',
            "bmaya shot --camera front --aspect 1:1 --light unlit -o front.png",
            "bmaya shot --camera cam_aerial --light day -o location.png",
            "bmaya shot --frames 1,6,12,18,24 -o walk.png",
            "bmaya shot --frames 0:32 -o walk.png        # 12 evenly spaced frames of 0..32",
            "bmaya shot --clip zombie_walk -o walk.png   # a clip from `bmaya anim`",
            "bmaya shot --clip zombie_walk --trail hand_r,foot_l -o arcs.png",
            "bmaya shot --clip zombie_walk --camera side --fit zombie -o walk_side.png",
        ),
    )
    shot.add_argument("-o", "--output", default="", metavar="FILE", help="where to write the PNG")
    shot.add_argument(
        "--camera",
        default="",
        metavar="NAME|PLACE",
        help='camera to look through, a place "at=X,Y,Z to=X,Y,Z fov=DEG|width=SIZE", or a '
        "bmaya shot PNG to shoot from its camera (default: the view)",
    )
    add_frames(shot, "frames for a contact sheet")
    shot.add_argument(
        "--size",
        type=frame_size,
        default=(0, ""),
        metavar="N|WxH",
        help="longest side in pixels (default 800); 1280x720 also sets --aspect, which wins when "
        "given too",
    )
    shot.add_argument(
        "--aspect",
        default="",
        metavar="W:H",
        help="frame shape like 1:1 or 16:9, or 'render' for the render resolution "
        "(default: the viewport, or the render resolution without a window)",
    )
    shot.add_argument(
        "--fit",
        default="",
        metavar="A,B|ZONE",
        help="frame nodes, sets or a zone on every frame, looking the camera's way",
    )
    shot.add_argument(
        "--only",
        default="",
        metavar="A,B",
        help="show only the geometry under these nodes (lights stay as they are)",
    )
    shot.add_argument(
        "--trail",
        default="",
        metavar="A,B",
        help="draw the paths of these nodes (up to 4) over the frames",
    )
    shot.add_argument(
        "--light",
        default="",
        choices=("unlit", "soft", "day", "scene"),
        help="lighting for this shot (default: as the viewport has it)",
    )

    views = add(
        "views",
        "cmd_views",
        "draw a model from several sides in one PNG: parts, edges, sizes",
        "Writes one PNG with the model seen from several sides, each tile labelled, and\n"
        "prints its path. This is the way to check modeling work: proportions, how parts\n"
        "meet, topology. With no names it draws the selection, or every visible mesh.\n\n"
        "Views: front, back, left, right, top, bottom, persp and persp-back (three-quarter\n"
        "from the front and from behind), or all. The default is front,right,top,persp.\n"
        "Straight-on views carry the width and height of what they show, in scene units.\n\n"
        "Styles:\n"
        "  parts       a color per mesh (`parts` in the result names them), edges on top.\n"
        "              A face seen from behind is dark: reversed normals show at once\n"
        "  silhouette  the outline alone, to judge the shape\n"
        "  xray        pale surfaces with every edge, hidden ones too: what is inside\n"
        "  materials   a color per material, a mesh with several materials cut into\n"
        "              parts; `parts` in the result names them with their mesh counts\n"
        "  weights     one joint's skin weights (--joint J), blue for none to red for all;\n"
        "              unskinned meshes are grey\n"
        "  influence   a color per joint, blended where joints share a vertex\n"
        "  wire        the edges alone, without a fill; those behind a surface are hidden\n"
        "  clay        plain grey under one soft light, without edges: the form alone\n"
        "  zebra       reflection stripes, to see how a surface catches a highlight\n"
        "  checker     squares on the UVs, to see how a texture will lie: a color per UV\n"
        "              island, red lines on the seams\n"
        "  shaded      Maya's own render with materials and textures; takes --light.\n"
        "              Other geometry is hidden while it draws (`hidden` counts it)\n"
        "All but shaded are drawn by bmaya itself, so they look the same with or without\n"
        "a Maya window and change nothing in the scene. Past about 10000 triangles per\n"
        "400 px tile the edges are left out and `note` says so. Past 3 million triangles\n"
        "times views the default changes to shaded, with a `note`; a style you name is\n"
        "refused instead.\n\n"
        "Zebra stripes flow evenly over a smooth surface. A kink, a step or a pinched knot in\n"
        "them is a dent or a crease. They crowd where the surface curves fast and widen where\n"
        "it is flat; a jump exactly on an edge is a hard edge. They follow the normal of every\n"
        "face corner, locked normals too, so they show what a game shades, except for normal\n"
        "maps. Edges are not drawn over them, and they take no --section.\n"
        "`breaks` in the result lists where they break, the ones that stand out most first,\n"
        "and a red ring with the same number marks each in the views that see it. `vertex` is\n"
        "the one to move, `off` the degrees its shading is off, `around` the same for the\n"
        "surface nearby. On a coarse mesh (about 1500 vertices) sharp forms like ears and\n"
        "nostrils are listed too: look before you move anything.\n\n"
        "--shapes with --style zebra checks every blend shape of the meshes: all weights at 0,\n"
        "then each one alone at 1, where only the breaks it adds count. The sheet has a row\n"
        "for the base form and one for each of the worst shapes. `shapes` names the broken\n"
        "ones, those without a row (`not_drawn`) and those it could not check, with the\n"
        "reason (`unchecked`). The weights go back afterwards.\n\n"
        "The checker follows the current UV set of each mesh and needs no material. Even squares\n"
        "mean an even texture: long ones are stretched, bigger ones get fewer pixels. The F\n"
        "stands up along +V and reads backwards where the UVs are mirrored. `checker` in the\n"
        "result has `cells` (how many cross the texture, picked for the size of the model), what\n"
        "one is in pixels of a 1024 texture (`px`) and on the model (`cell`, most of them\n"
        "`from` - `to`), `islands` and `seams`. Faces without UVs are grey and listed in `no_uv`,\n"
        "meshes with mirrored islands in `flipped`. It takes no --section or --compare.\n\n"
        "--section cuts the model with a plane across a world axis and adds a tile that\n"
        "looks at the cut: wall thickness, parts hidden inside, what pokes through.\n\n"
        "--compare OTHER draws the meshes beside OTHER (a mesh or group) in each view, and a\n"
        "third tile with both silhouettes over each other: grey where both cover, blue for the\n"
        "first only, orange for OTHER only. Two that already lie on each other stay where they\n"
        "are; else OTHER is moved so the middles of the two boxes meet, and `compare.moved`\n"
        "says how far. Past 4 views the sheet holds two in a line. `compare.differ` is\n"
        "the share of covered pixels where they disagree, per view. `--compare mark` compares\n"
        "one mesh with its `bmaya diff --mark`, both where they are: what an edit changed.\n"
        "Styles parts, xray, silhouette, clay and zebra. With zebra, `breaks` and the rings\n"
        "are only the places NAME has and OTHER does not (`compare.breaks.both` counts the\n"
        "shared ones). --fit frames a place of NAME on both sides, and `differ` is then for\n"
        "what is in the frame.\n\n"
        "Rows put several states on one sheet, a row each with the same views and the same\n"
        'framing, so they compare at a glance: --row "thigh_l.rx=90 knee_l.rz=120" holds\n'
        'those values for one row (spaces between them; an empty --row "" is the scene as\n'
        "it is; up to 8), --frames or --clip gives a row per frame (thinned to 8). The scene\n"
        "goes back afterwards. --fit frames the views on nodes and everything under them,\n"
        "on a set (its vertices, faces or objects) or on a zone, and the place fills most of\n"
        "the tile however small it is: a joint frames the vertices it and its children move\n"
        "(thigh_l=0.2 for another share),\n"
        "vtx:0:20,45 vertex numbers, near:knee_l:5 a ball around a node (near:0,90,4:5 around a\n"
        "point); join zones with +.",
        examples(
            "bmaya views crate -o crate.png",
            "bmaya views hand --views all -o hand.png",
            "bmaya views hand --views front,persp --style silhouette -o shape.png",
            "bmaya views engine --style xray --section x -o inside.png",
            "bmaya views engine --section y=12.5 -o cut.png",
            "bmaya views level --style materials -o materials.png",
            "bmaya views hero --style shaded --light soft -o look.png",
            "bmaya views hand_r --style weights --joint index_01_r -o weights.png",
            "bmaya views hand_r --style influence --views front,persp -o joints.png",
            "bmaya views hand --style wire --views front,persp -o wire.png",
            "bmaya views hand --style clay --views front,persp -o clay.png",
            "bmaya views head --style zebra --views front,right,persp -o zebra.png",
            "bmaya views head --style zebra --shapes -o shapes.png   # every blend shape",
            "bmaya views crate --style checker -o checker.png   # how a texture will lie",
            "bmaya views crate --compare crate_old --style silhouette -o both.png",
            "bmaya views hand --compare mark --views front,right -o edit.png",
            "bmaya views hand_new --compare hand_src --style clay -o clay.png",
            "bmaya views hand_new --compare hand_src --style zebra --fit vtx:0:40 -o new.png",
            'bmaya views body --row "" --row thigh_l.rx=90 --row "thigh_l.rx=90 knee_l.rz=120"',
            "    --views front,right --fit thigh_l -o leg.png   # one command",
            "bmaya views body --clip walk --views right -o walk.png   # a row per frame",
        ),
    )
    views.add_argument("names", nargs="*", help="mesh or group names")
    views.add_argument("-o", "--output", default="", metavar="FILE", help="where to write the PNG")
    views.add_argument(
        "--views", default="", metavar="A,B", help="views to draw, or all (default 4 views)"
    )
    views.add_argument(
        "--style",
        default="",
        choices=(
            "parts",
            "silhouette",
            "xray",
            "materials",
            "weights",
            "influence",
            "wire",
            "clay",
            "zebra",
            "checker",
            "shaded",
        ),
        type=style_name,
        help="how to draw (default parts; shaded for very dense meshes); wireframe is wire, "
        "plain is clay",
    )
    views.add_argument(
        "--joint", default="", metavar="J", help="the joint whose weights --style weights shows"
    )
    views.add_argument("--no-wire", action="store_true", help="leave the edges out")
    views.add_argument(
        "--section",
        default="",
        metavar="AXIS[=POS]",
        help="add a cut across x, y or z, at POS or through the middle",
    )
    views.add_argument(
        "--light",
        default="",
        choices=("unlit", "soft", "day", "scene"),
        help="lighting for --style shaded",
    )
    views.add_argument(
        "--size",
        type=frame_size,
        default=(0, ""),
        metavar="N|WxH",
        help="longest side of the views in pixels (default 1600; 1280x720 takes 1280); "
        "the legend adds a strip below, a low model makes the sheet shorter",
    )
    views.add_argument(
        "--compare",
        default="",
        metavar="OTHER|mark",
        help="draw beside another mesh, or the mark, with an overlay of both",
    )
    views.add_argument(
        "--row",
        action="append",
        default=[],
        metavar="STATE",
        help='a row of views with these values held: "thigh_l.rx=90 knee_l.rz=120"; repeat',
    )
    add_frames(views, "a row of views per frame (thinned to 8)")
    views.add_argument(
        "--shapes",
        action="store_true",
        help="with --style zebra: check every blend shape, a row per broken one",
    )
    views.add_argument(
        "--fit",
        default="",
        metavar="A,B|ZONE",
        help="frame the views on these nodes, sets or a zone",
    )

    playblast = add(
        "playblast",
        "cmd_playblast",
        "render frames into a GIF, an MP4 or a folder of PNGs",
        "Renders every frame of a range or clip and joins them with ffmpeg when it is on\n"
        "PATH: a GIF with its own palette, or an H.264 MP4, at the scene's frame rate (divided\n"
        "by the step). Without ffmpeg the PNG frames stay in a folder next to OUT; a folder\n"
        "name as OUT always gives PNGs. Frames go to Maya in chunks small enough to answer in\n"
        "time, so a long range never times out. A frame takes about 0.2-0.4 s, so run long\n"
        "ranges in the background. --camera, --size, --aspect, --light, --trail, --fit and\n"
        "--only work as in `bmaya shot`.\n\n"
        "A preview is for people. To judge motion yourself read it: `bmaya motion NAME -o\n"
        "motion.png` draws the angles of the joints, the steps and every pop, slide and bad\n"
        "seam at its frame on one sheet, and `bmaya shot --frames` shows the poses. The\n"
        "reply's `next` holds the call for the same frames.",
        examples(
            "bmaya playblast walk.gif --clip zombie_walk --camera side --fit zombie",
            "bmaya playblast out/attack.mp4 --frames 3380:3416 --light soft --size 960",
            "bmaya playblast frames/walk --clip zombie_walk   # PNG frames only",
        ),
        module="playblast",
    )
    playblast.add_argument("output", metavar="OUT", help="walk.gif, walk.mp4, or a folder")
    add_frames(playblast, "frames to render (default: the playback range)")
    playblast.add_argument(
        "--camera",
        default="",
        metavar="NAME|PLACE",
        help='camera to look through, or a place "at=X,Y,Z to=X,Y,Z fov=DEG"',
    )
    playblast.add_argument(
        "--size",
        type=frame_size,
        default=(0, ""),
        metavar="N|WxH",
        help="longest side in pixels (default 640); 1280x720 also sets --aspect, which wins when "
        "given too",
    )
    playblast.add_argument("--aspect", default="", metavar="W:H", help="frame shape like 16:9")
    playblast.add_argument(
        "--light",
        default="",
        choices=("unlit", "soft", "day", "scene"),
        help="lighting for the frames",
    )
    playblast.add_argument("--trail", default="", metavar="A,B", help="draw these nodes' paths")
    playblast.add_argument(
        "--fit",
        default="",
        metavar="A,B|ZONE",
        help="keep these nodes, sets or a zone in view on every frame",
    )
    playblast.add_argument(
        "--only",
        default="",
        metavar="A,B",
        help="show only the geometry under these nodes (lights stay as they are)",
    )

    audit = add(
        "audit",
        "cmd_audit",
        "check meshes for game export: n-gons, history, transforms, UVs",
        "Reports per mesh the vertex and triangle counts, faces by kind, the size in scene\n"
        "units, and the issues that matter for a game asset: n-gons, non-manifold geometry,\n"
        "faces wound against their neighbours, normals pointing inward, unfrozen transforms,\n"
        "construction history, missing or overlapping UVs. Locked normals, UVs outside 0-1\n"
        "and mirrored UV faces are counted but are not issues: assets have them on purpose.\n"
        "With no names it audits the selection, or every mesh when nothing is selected.\n\n"
        "--symmetry checks that every vertex has a twin mirrored across the plane through\n"
        "the mesh's pivot, and lists a few vertices that have none.\n\n"
        "--inside finds parts of one mesh that have gone into each other: a fingertip in the\n"
        "palm, an arm in the ribs, a lip in a lip, a shirt under the skin. Pictures hide it.\n"
        "Hold the pose with --with or --at. `inside.worst` of a mesh has the deepest place of\n"
        "every two parts: `parts` (joints, or pieces of the mesh), `depth`, the deepest\n"
        "`vertex`, `at` and `out`, where it is and the nearest place where it would be out\n"
        "again. What was inside before the pose stands apart in `at_rest`; parts that only\n"
        "touch (1 mm on a person, `touch`) are not named. Skin may pass into itself at a bend,\n"
        "in an armpit, a groin, behind a knee: that is no fault, `folds` only counts such\n"
        "places. Each mesh is held against itself only: `skin SHIRT --bend --over BODY` is for\n"
        "two.\n\n"
        "The reply's `next` names the command for each issue that has one, like\n"
        "`bmaya cleanup NAME`.",
        examples(
            "bmaya audit",
            "bmaya audit barrel_geo crate",
            "bmaya audit hero --symmetry x",
            "bmaya audit body --inside --with index_01_l.rz=80 --with index_02_l.rz=90",
        ),
    )
    audit.add_argument("names", nargs="*", help="mesh or group names")
    audit.add_argument(
        "--symmetry",
        default="",
        choices=("x", "y", "z"),
        help="check mirror symmetry across this world axis",
    )
    audit.add_argument(
        "--inside",
        action="store_true",
        help="find parts of a mesh that have gone into each other, in the pose --with holds",
    )

    diff = add(
        "diff",
        "cmd_diff",
        "what an edit changed in a mesh, or in the skin of a whole scene (--save)",
        "Compares a mesh with how it was at `bmaya diff NAME --mark`: vertex, triangle and\n"
        "face counts, size, surface area and volume before and after. When the topology is\n"
        "the same it also says how many vertices moved, how far, and the box they are in,\n"
        "so an edit that touched more than it should shows up. `remesh`, `reduce` and\n"
        "`cleanup` mark the mesh themselves before they run.\n\n"
        "A mark is yours alone and lives in that Maya until it stops. --against compares\n"
        "two meshes as they are now, like a copy made before the edit.\n\n"
        "-o draws the mesh from several sides like `bmaya views`, each vertex colored by how\n"
        "far it moved: blue for not at all, through green and yellow, to red for the longest\n"
        "move. Use it to see that an edit stayed where it should.\n\n"
        "Other faces (a retopology against its source, a mesh after `reduce`): vertices do not\n"
        "pair up, so the two surfaces are measured, also in the middle of faces. `surface` has\n"
        "the usual and the largest distance from NAME to OTHER and back. `worst` lists separate\n"
        "places, largest first: the distance, the vertex, how wide the place is and whether NAME\n"
        "is `inside` or `outside` OTHER there (`beside`: past an open edge). `issues` names a\n"
        "small place that stands out even when the rest fits. -o colors NAME by the distance and\n"
        "draws the two worst places of both meshes from one camera.\n\n"
        "--zone ZONE adds `zone`: the moves inside a part of the mesh and, under `outside`,\n"
        "the moves everywhere else, so an edit meant for one part that reached the rest shows\n"
        "as a count. A zone is a joint (the vertices it and the joints below it move by half or\n"
        "more; thigh_l=0.2 for another share), vertex numbers (vtx:0:20,45), a ball around a node\n"
        "(near:knee_l:5, or a point near:0,90,4:5; radius in scene units), or several joined\n"
        "with +.\n\n"
        "Two scenes: --save FILE.npz writes where the skin is in this scene, over the frames of\n"
        "--clip A,B or --frames and in every held pose of --row, for the meshes named or all\n"
        "visible ones. In the other scene --against FILE.npz takes the same frames and poses and\n"
        "compares every mesh with the one of the same name: vertex by vertex, or surface to\n"
        "surface when the faces differ. `worst` lists the places that are off, worst first:\n"
        "the mesh, the pose, the distance, the vertex, the joint that moves it most (`near`) and\n"
        "its `parent` when that changed. `clips` says when a clip stands on other frames here.\n"
        "-o draws the worst places in both scenes from one camera. Use it after a rig\n"
        "edit: joints that match do not mean that the skin does.",
        examples(
            "bmaya diff crate --mark        # before the edit",
            "bmaya diff crate               # after it",
            "bmaya diff crate -o moved.png --views front,top",
            "bmaya diff crate --against crate_backup",
            "bmaya diff retopo --against scan -o off.png    # where the new mesh leaves its source",
            "bmaya diff body --zone breast_l+breast_r   # did the edit stay on the chest?",
            "bmaya diff --clip walk,run --save before.npz    # in the scene before the rig edit",
            "bmaya diff --against before.npz -o worst.png    # in the scene after it",
            'bmaya diff body --row "leg_l_ctrl.ty=40" --row "leg_l_ctrl.tz=60" --save poses.npz',
        ),
    )
    diff.add_argument(
        "name",
        nargs="?",
        default="",
        help="the mesh; with a file of poses also A,B or none for all visible ones",
    )
    diff.add_argument("--mark", action="store_true", help="remember the mesh as it is now")
    diff.add_argument(
        "--against",
        default="",
        metavar="OTHER",
        help="compare with this mesh instead of the mark, or with a FILE.npz of --save",
    )
    diff.add_argument(
        "--save",
        default="",
        metavar="FILE.npz",
        help="write the skin over the poses, to compare another scene with",
    )
    add_frames(diff, "with --save: these frames")
    diff.add_argument(
        "--row",
        action="append",
        default=[],
        metavar="POSE",
        help='with --save: a pose with these values held, "leg_l_ctrl.ty=40 cog.ty=-10"; repeat',
    )
    diff.add_argument(
        "--limit",
        type=int,
        default=0,
        help="places to list in `worst` (default 5, with a FILE.npz 10)",
    )
    diff.add_argument(
        "-o", "--output", default="", metavar="FILE", help="draw the moves into this PNG"
    )
    diff.add_argument("--views", default="", metavar="A,B", help="views for -o, as in bmaya views")
    diff.add_argument("--size", type=int, default=0, help="longest side of the -o sheet")
    diff.add_argument(
        "--zone",
        default="",
        metavar="ZONE",
        help="split the moves into this zone and the rest: thigh_l, thigh_l=0.2, vtx:0:20,45, "
        "near:knee_l:5, a+b",
    )

    topo = add(
        "topo",
        "cmd_topo",
        "find edge loops around tubes, the tubes, and where joints go in them",
        "Reads one mesh's topology: vertex, face and edge counts, shells, open edges, and how\n"
        "many vertices have each number of edges (`valence`). Then the closed edge loops that\n"
        "go around a tube, like the loops of a finger or an arm: each with its center, mean\n"
        "radius and plane normal. Loops of a size that sit closer than their radius make a\n"
        "tube, listed from its thick end to its thin end with the gaps between loops and its\n"
        "`axis`. A run is a stretch of loops spaced alike (gaps within --gap times the closest\n"
        "of them, 1.2 by default) and tighter than the gaps on both sides of it; the middle loop\n"
        "of every run of three or more is where a joint goes (`joints`), as a modeler places a\n"
        "knuckle in the middle of the loops around it.\n\n"
        "Loops are walked across vertices with four edges: they need quads, and a seam whose\n"
        "vertices were never merged cuts them. When there is none, `note` says why. --ids adds\n"
        "each loop's vertex numbers. -o draws the mesh from several sides like `bmaya views`,\n"
        "each tube's loops in its color, the joint places as black dots; --tubes 0,3 draws\n"
        "only those tubes and frames on them.",
        examples(
            "bmaya topo hand_r",
            "bmaya topo hand_r -o loops.png --views front,top",
            "bmaya topo hand_r -o fingers.png --tubes 0,1,2,3   # close up on four tubes",
            "bmaya topo hand_r --ids --limit 200",
            "bmaya topo arm --gap 1.5           # join looser loops into one run",
        ),
    )
    topo.add_argument("name", help="the mesh")
    topo.add_argument("-o", "--output", default="", metavar="FILE", help="draw the loops to a PNG")
    topo.add_argument("--ids", action="store_true", help="add each loop's vertex numbers")
    topo.add_argument(
        "--gap",
        type=float,
        default=0,
        metavar="G",
        help="gaps within G times the closest of them make a run (default 1.2)",
    )
    topo.add_argument("--limit", type=int, default=0, metavar="N", help="loops listed (default 60)")
    topo.add_argument(
        "--views", default="", metavar="A,B", help="with -o: views to draw (default 4 views)"
    )
    topo.add_argument(
        "--size", type=int, default=0, help="with -o: longest side of the sheet (default 1600)"
    )
    topo.add_argument(
        "--tubes",
        default="",
        metavar="A,B",
        help="with -o: draw only these tubes and frame the views on them",
    )

    lod = add(
        "lod",
        "cmd_lod",
        "check LODs against their source, or make them: outline off, switch size, savings",
        "Compares each LOD with its source and says from what size on screen it can stand\n"
        "in. Both are drawn as outlines from seven sides (front, right, top and four corners\n"
        "from above; back, left and bottom are the same outlines mirrored), the source\n"
        "1024 px across. `shift` is how far, in those pixels, the level's outline strays\n"
        "from the source's per view. The worst view sets `switch_px`: drawn that many pixels\n"
        "across (its bounding sphere) on a 1080 screen or smaller, the model shows the level\n"
        "off by at most --limit pixels (1 by default). `screen` is that size as a share of\n"
        "the screen height, as engines set LOD switches. `lost` and `added` are the shares\n"
        "of the outline only the source or only the level covers; `surface` how far the\n"
        "surfaces lie apart in 3D (95th percentile and most).\n\n"
        "Savings: triangles and their `share` of the source, `verts` as an engine counts\n"
        "them, materials (a draw call each), the most `bones` on one vertex, and\n"
        "`px_per_tri` on screen at the switch size: under 10 the level still has more\n"
        "triangles than can be seen there. `issues` names levels that save little, switch\n"
        "almost where the one before does, only stand in for a speck, lose thin parts, or\n"
        "keep several materials far away.\n\n"
        "Levels named after the source (rock_lod1, rock_LOD2, rock__lod3) are found by\n"
        "themselves; else name them. A group `rock` that holds rock_LOD0 to rock_LOD3 stands\n"
        "for rock_LOD0. A level placed apart from the source, side by side, is compared at\n"
        "the source's place (`note` says so). The PNG has a row per level, a tile per view:\n"
        "grey where both cover, red what the level lost, blue what it added, the worst\n"
        "view framed in red.\n\n"
        "--make builds the levels of one mesh and checks them in the same call. By default\n"
        "each keeps half the triangles of the one before (--percent 50,25,12.5); --tris\n"
        "gives counts, --screens the share of a 1080 screen each level must hold from: the\n"
        "fewest triangles whose outline stays within --limit there. Each level is reduced\n"
        "twice, keeping borders, UV seams and hard edges, and keeping only material\n"
        "borders; the closer outline wins unless the audit finds something new in it, like\n"
        "folded UVs (`kept` says which). A skinned mesh, at its bind pose, gives each\n"
        "level its weights, at most --bones joints per vertex. The levels are named\n"
        "rock_LOD1 and on (rock_lod0 gives rock_lod1) and stand in place beside the\n"
        "source. Names already taken are refused unless --replace, which makes only those\n"
        "anew. One `bmaya undo` takes the levels back.",
        examples(
            "bmaya lod rock_lod0                     # finds rock_lod1, rock_lod2 ...",
            "bmaya lod rock rock_low,rock_far -o rock-lods.png",
            "bmaya lod tree_lod0 --limit 2          # allow 2 px off on screen",
            "bmaya lod head_lod0 --views front,right,top",
            "bmaya lod body_lod0 --with body_blendShape.smile=1",
            "bmaya lod rock --make                  # rock_LOD1-3: 50, 25, 12.5% of the tris",
            "bmaya lod head_lod0 --make --screens 0.2,0.1,0.05",
            "bmaya lod body --make --tris 4000,1500,600 --bones 4,2,1 --replace",
        ),
    )
    lod.add_argument("name", help="the source: a mesh or a group of meshes")
    lod.add_argument(
        "levels",
        nargs="*",
        help="the levels, nearest first (default: found by name)",
    )
    lod.add_argument("-o", "--output", default="", metavar="FILE", help="where to write the PNG")
    lod.add_argument(
        "--limit",
        type=float,
        default=0,
        metavar="PX",
        help="pixels the outline may be off on a 1080 screen (default 1)",
    )
    lod.add_argument(
        "--views", default="", metavar="A,B", help="views to compare (default all seven)"
    )
    lod.add_argument("--size", type=int, default=0, help="longest side of the sheet (default 1600)")
    making = lod.add_argument_group("making levels")
    making.add_argument("--make", action="store_true", help="make the levels, then check them")
    making.add_argument(
        "--percent",
        default="",
        metavar="A,B",
        help="share of the source's triangles per level (default 50,25,12.5)",
    )
    making.add_argument("--tris", default="", metavar="A,B", help="triangles per level")
    making.add_argument(
        "--screens",
        default="",
        metavar="A,B",
        help="share of a 1080 screen each level holds from, like 0.2,0.1,0.05",
    )
    making.add_argument(
        "--bones",
        default="",
        metavar="A,B",
        help="most joints per vertex per level (default as the source)",
    )
    making.add_argument(
        "--replace", action="store_true", help="make levels anew whose names are taken"
    )
    add_state(lod)

    uv = add(
        "uv",
        "cmd_uv",
        "check or make a UV layout: shells, overlaps, texture fit; unwrap; pack; bake maps",
        "Reports one mesh's UV layout (the current set, or --set): the shells with their UV\n"
        "and surface areas and texel density (texels per scene unit at --size, by default\n"
        "the size of the mesh's textures), how much of the texture is covered and how much\n"
        "is used twice (`overlap`), faces mirrored in UV (`flipped`), how unevenly faces get\n"
        "texture (`stretch`, 1 is the mesh's average), the narrowest gap between shells and\n"
        "to the texture's edge in texels (`padding`), and a `hash` of the layout that\n"
        "changes when any UV moves. `textures` lists the file textures of the mesh's\n"
        "materials with their slot, size and color space.\n\n"
        "`fit` says whether a texture was painted for this layout: painted textures change\n"
        "sharply along the outlines of the UV shells, so the strongest texture edges crowd\n"
        "near them (`lift`, 2.5 and up fits, 1.5 and below does not). It checks the color\n"
        "textures of the materials and any --texture you name. A texture painted for an\n"
        "older layout shows as `does not fit`. It is a heuristic: a texture with few sharp\n"
        "edges reads `unclear`.\n\n"
        "-o draws the layout over each texture: shells tinted, overlapping faces red,\n"
        "mirrored faces purple. --against compares with another mesh or a model file.\n\n"
        "--unwrap makes a new layout in the current set (or --set, made when missing) and\n"
        "reports it, with `unwrapped`: where the seams came from (`seams`), how many\n"
        "`edges`, how many were `added`, the `islands`. --seams says where to cut:\n"
        "  e:12,15,20-31  these edge numbers\n"
        "  hard           the mesh's hard edges\n"
        "  auto           seams Maya finds\n"
        "  FILE.json      a list of edge numbers or [vertex, vertex] pairs\n"
        "Without it: hard edges when they give a clean layout, else auto. Your seams stay\n"
        "as they are; the shortest cuts are added where a piece could not lie flat without\n"
        "tearing. A posed mesh is unfolded from its rest shape, and only the UV set\n"
        "changes. One `bmaya undo` brings the old layout back.\n\n"
        "--pack lays the shells that are there, of one or several meshes, into one 0-1\n"
        "square: one texel density for all, measured in the scene, no overlap, long\n"
        "straight edges along U or V. All meshes are written or none. `packed` has the\n"
        "density, the coverage and the padding it came to. With --pack or --unwrap:\n"
        "  --padding PX   the least gap in texels at --size (default 4)\n"
        "  --upright      the scene's up is up in every shell that has an up\n"
        "With --pack only, more or less texture for a part, as a factor on length:\n"
        "  --scale head=1.5   a mesh or a group\n"
        "  --scale 3=2        the shell with this `id` in the report\n"
        "  --scale head:3=2   that shell of one of several meshes\n\n"
        "--bake position,normal writes the object-space position and normal of every texel\n"
        "into float32 .npy files (row 0 is the top of the texture) and a mask PNG, at the\n"
        "bind pose of a skinned mesh unless --pose current.",
        examples(
            "bmaya uv hand_r",
            "bmaya uv hand_r -o layout.png",
            "bmaya uv hand_r --texture paint/hand_v2.png -o fit.png",
            "bmaya uv hand_r --against game/hand.fbx",
            "bmaya uv crate --unwrap -o layout.png",
            "bmaya uv mug --unwrap --seams e:12,15,20-31",
            "bmaya uv crate --unwrap --set lightmap",
            "bmaya uv head body --pack --scale head=1.5 -o layout.png",
            "bmaya uv house --pack --size 2048 --padding 8 --upright",
            "bmaya uv hand_r --bake position,normal --size 2048 -o maps",
        ),
    )
    uv.add_argument("names", nargs="+", metavar="NAME", help="the mesh; several with --pack")
    uv.add_argument(
        "-o",
        "--output",
        default="",
        metavar="PATH",
        help="PNG of the layout, or the folder for --bake",
    )
    uv.add_argument(
        "--set", dest="uv_set", default="", metavar="NAME", help="UV set (default current)"
    )
    uv.add_argument(
        "--texture", action="append", default=[], metavar="PNG", help="check this texture's fit too"
    )
    uv.add_argument(
        "--size",
        type=int,
        default=0,
        metavar="N",
        help="texture size in texels for density and padding",
    )
    uv.add_argument(
        "--against",
        default="",
        metavar="MESH|FILE",
        help="compare with another mesh or a model file",
    )
    uv.add_argument("--unwrap", action="store_true", help="make a new layout and report it")
    uv.add_argument(
        "--seams",
        default="",
        metavar="SPEC",
        help="with --unwrap: e:12,20-31, hard, auto or FILE.json",
    )
    uv.add_argument(
        "--pack", action="store_true", help="lay the shells of the meshes into one 0-1 square"
    )
    uv.add_argument(
        "--padding",
        type=float,
        default=None,
        metavar="PX",
        help="with --pack or --unwrap: the least gap in texels (default 4)",
    )
    uv.add_argument(
        "--scale",
        action="append",
        default=[],
        metavar="WHAT=N",
        help="with --pack: a mesh, a shell number or MESH:SHELL gets N times the length",
    )
    uv.add_argument(
        "--upright",
        action="store_true",
        help="with --pack or --unwrap: the model's top is the top of the shells",
    )
    uv.add_argument(
        "--bake", default="", metavar="MAPS", help="write position and/or normal maps to -o FOLDER"
    )
    uv.add_argument(
        "--pose",
        default="",
        choices=("bind", "current"),
        help="with --bake: which pose (default bind)",
    )

    remesh = add(
        "remesh",
        "cmd_remesh",
        "rebuild a mesh's topology: even triangles, or clean quads",
        "Replaces the topology of one mesh and keeps its shape. Use it instead of moving\n"
        "and merging vertices by hand.\n"
        "  --to tris   even triangles with edges near --edge (default: an edge that keeps\n"
        "              about the triangle count). Good before sculpting, booleans or a\n"
        "              retopology. At most 500000 triangles come out\n"
        "  --to quads  Maya's Retopologize: a quad mesh of about --faces faces (default:\n"
        "              half the triangle count). It can take a minute on a dense mesh\n"
        "UVs, vertex colors and skin weights do not survive: remesh first, unwrap and\n"
        "skin after. The result has `before`, `after` and the audit `issues` of the new\n"
        "mesh. It is one undo step.\n\n"
        "If the command exits with code 3, Maya is still working on it: do not send it\n"
        "again. Wait, then `bmaya diff NAME` shows the mesh before and after.",
        examples(
            "bmaya remesh rock --to tris --edge 0.5",
            "bmaya remesh rock --to quads --faces 800",
            "bmaya views rock -o rock.png     # look at the result",
        ),
    )
    remesh.add_argument("name", help="the mesh")
    remesh.add_argument(
        "--to", default="", choices=("tris", "quads"), help="what to build (default tris)"
    )
    remesh.add_argument(
        "--edge", type=float, default=0, metavar="LENGTH", help="edge length for --to tris"
    )
    remesh.add_argument(
        "--faces", type=int, default=0, metavar="N", help="face count for --to quads"
    )
    remesh.add_argument(
        "--keep-hard-edges", action="store_true", help="--to quads: keep hard edges in place"
    )

    reduce = add(
        "reduce",
        "cmd_reduce",
        "lower a mesh's triangle count and keep its shape",
        "Reduces one mesh to a triangle budget (--tris) or to a share of its triangles\n"
        "(--percent 50 keeps half). UVs and the silhouette are kept as well as the budget\n"
        "allows; the --keep flags pin borders, UV seams, hard edges or quads. The result\n"
        "has `before`, `after` and the audit `issues` of the new mesh. It is one undo step.",
        examples(
            "bmaya reduce statue --tris 5000",
            "bmaya reduce statue --percent 25 --keep-uvs --keep-borders",
        ),
    )
    reduce.add_argument("name", help="the mesh")
    reduce.add_argument("--tris", type=int, default=0, metavar="N", help="triangles to end with")
    reduce.add_argument(
        "--percent", type=float, default=0, metavar="P", help="share of triangles to keep"
    )
    reduce.add_argument("--keep-borders", action="store_true", help="do not move open borders")
    reduce.add_argument("--keep-uvs", action="store_true", help="do not move UV seams")
    reduce.add_argument("--keep-hard-edges", action="store_true", help="do not move hard edges")
    reduce.add_argument("--keep-quads", action="store_true", help="keep quads where possible")

    cleanup = add(
        "cleanup",
        "cmd_cleanup",
        "fix a mesh's geometry: merge vertices, drop bad faces, conform normals",
        "Fixes geometry `bmaya audit` complains about in one mesh: merges vertices that sit\n"
        "on the same spot, removes zero-length edges, deletes one face of a lamina pair,\n"
        "makes faces wind the same way, turns the normals outward and clears the opposite\n"
        "flag. Two faces lying on each other with their own vertices, like a double-sided\n"
        "card, are left unwelded (`double_sided`). Non-manifold geometry and zero-area faces\n"
        "with their corners apart are left as they are. UV seams are kept. The result has\n"
        "`before`, `after` and the audit `issues` that are left. It is one undo step.",
        examples(
            "bmaya cleanup crate",
            "bmaya cleanup scan --merge 0.01 --ngons   # also triangulate n-gons",
        ),
    )
    cleanup.add_argument("name", help="the mesh")
    cleanup.add_argument(
        "--merge",
        type=float,
        default=0,
        metavar="DIST",
        help="merge vertices closer than this (default: 0.001%% of the mesh's size)",
    )
    cleanup.add_argument("--ngons", action="store_true", help="triangulate faces with 5+ sides")

    ao = add(
        "ao",
        "cmd_ao",
        "bake ambient occlusion into a color set of meshes",
        "Casts rays from every vertex of the meshes over the half of space its normal faces\n"
        "and writes how many get away, from 0 (closed in) to 1 (open), into the color set\n"
        "`ao` (or --set), which becomes the current set. A vertex on a hard edge gets a\n"
        "value for each side, so a floor corner against a wall comes out half dark. With no\n"
        "names it bakes the selection, or every mesh when nothing is selected.\n\n"
        "Rays stop at --reach, 1 meter by default whatever meshes are named, so a scene\n"
        "baked in parts matches at the seams. Every visible mesh blocks them unless --by\n"
        "names the occluders. The value lives on vertices only: when a mesh's edges are\n"
        "longer than half the reach, `issues` says the occlusion shows as gradients across\n"
        "its faces. The reply has the values' `min`, `mean` and `max` and `seconds`. It is\n"
        "one undo step; 50000 vertices take about 15 seconds.",
        examples(
            "bmaya ao wall_01 column_02",
            "bmaya ao crate --by crate,floor --reach 0.5",
            "bmaya ao --rays 64 --set occlusion   # every mesh, smoother",
        ),
    )
    ao.add_argument("names", nargs="*", help="mesh or group names")
    ao.add_argument(
        "--by", default="", metavar="A,B", help="meshes that block rays (default every visible one)"
    )
    ao.add_argument(
        "--reach",
        type=float,
        default=0,
        metavar="LENGTH",
        help="how far rays look, in scene units (default 1 meter)",
    )
    ao.add_argument("--rays", type=int, default=0, metavar="N", help="rays per vertex (default 16)")
    ao.add_argument(
        "--set", dest="color_set", default="", metavar="NAME", help="color set (default ao)"
    )
    ao.add_argument("--limit", type=int, default=0, metavar="N", help="meshes listed (default 50)")

    anim = add(
        "anim",
        "cmd_anim",
        "report animation: curves, key ranges, fps, skeleton, skin",
        "Without a name it summarises the animation in the scene: clips (Game Exporter clips\n"
        "and time slider bookmarks), animated nodes, skeletons, skin clusters, blend shapes\n"
        "and layers. With a name it lists that node's curves, key ranges and tangents, and\n"
        "its skeleton and skin clusters.\n\n"
        "--plot draws the node's curves as a PNG, like the Graph Editor: one panel each for\n"
        "translate, rotate, scale and the rest, dots on keys, frame numbers, clips shaded,\n"
        "red ticks where a rotate curve jumps more than 180 between keys. Eases, overshoot,\n"
        "holds and a cycle that does not close are easy to see there.",
        examples(
            "bmaya anim",
            "bmaya anim root",
            "bmaya anim hand_r_ctrl --plot -o curves.png",
            "bmaya anim hips --plot --attrs translateY,rx --clip zombie_walk -o hips.png",
        ),
    )
    anim.add_argument("name", nargs="?", default="", help="node to describe")
    anim.add_argument("--plot", action="store_true", help="draw the node's curves as a PNG")
    anim.add_argument("-o", "--output", default="", metavar="FILE", help="where to write the PNG")
    anim.add_argument(
        "--attrs", default="", metavar="A,B", help="plot only these attributes (rx, translate, ik)"
    )
    add_frames(anim, "frames to plot (default: the keys' range)")
    anim.add_argument("--size", type=int, default=0, help="width in pixels (default 1000)")

    clip = add(
        "clip",
        "cmd_clip",
        "list, add, move or remove clips: Game Exporter rows and bookmarks",
        "Lists the scene's clips: the Game Exporter's animation rows and the time slider\n"
        "bookmarks, one entry per name with its range (both ends are frames of the clip),\n"
        "length, exporter row, bookmark and the keys inside. `issues` names what is off: a\n"
        "bookmark and a row of one name with different ranges, clips that overlap, rows with\n"
        "export off, bookmarks with no row (not exported), clips with no keys, keys far from\n"
        "every clip (left by a clip that was removed), bookmarks the scene opened without\n"
        "their plug-in. `outside` lists the spans of keys in no clip; spans next to a clip\n"
        "are the extra keys a loop keeps past its ends.\n\n"
        "--add makes a clip: a row in the scene's animation Game Exporter node (--node when\n"
        "there are several; with none, only a bookmark) and a bookmark. --add 0:90 puts it on\n"
        "frames 0 to 90 (--add=-30:0 for frames below 0); --add 90 makes it 90 frames long,\n"
        "--gap frames (20) after the last clip and past the keys its loop keeps, on a\n"
        "multiple of 10. --add on a clip that is only a bookmark gives it a row. --set moves\n"
        "the range of the rows and bookmarks of that name together (--set 120 keeps the\n"
        "start). --remove takes out the rows, moving the later rows down as the Game Exporter\n"
        "does, and the bookmarks; with --keys also the keys inside the range and those a loop\n"
        "keeps past its ends, but not frames another clip shares. The animation range grows\n"
        "to hold a clip. Each edit is one undo step.",
        examples(
            "bmaya clip                              # every clip and what is off",
            "bmaya clip fp_walk",
            "bmaya clip fp_kick --add 40             # 40 frames after the last clip",
            "bmaya clip zombie_bite --add 3200:3260 --node gameExporter_clips",
            "bmaya clip fp_walk --set 290:350",
            "bmaya clip fp_old --remove --keys",
        ),
    )
    clip.add_argument("name", nargs="?", default="", help="the clip")
    clip.add_argument(
        "--add", default="", metavar="A:B|N", help="make the clip on frames A to B, or N long"
    )
    clip.add_argument(
        "--set",
        default="",
        metavar="A:B|N",
        help="move the clip to frames A to B, or make it N long",
    )
    clip.add_argument("--remove", action="store_true", help="take the row and the bookmark out")
    clip.add_argument("--keys", action="store_true", help="with --remove: the keys inside too")
    clip.add_argument("--node", default="", help="the Game Exporter node for --add")
    clip.add_argument(
        "--gap", default="", metavar="G", help="frames between clips for --add N (default 20)"
    )
    clip.add_argument("--limit", type=int, default=0, help="clips to list (default 100)")

    rig = add(
        "rig",
        "cmd_rig",
        "list a rig's controls, or test every limb at the end of its reach (--limits)",
        "Lists what an animator would key: transforms with curve shapes and anything that\n"
        "already has keys, or the joints when there are no controls. For each control: its\n"
        "keyable attributes, `driven` ones (fed by a constraint, a connection or an IK\n"
        "handle, so keys on them do nothing), values that differ from the default, limits,\n"
        "rotate order and keys. Then IK handles with their pole and driver, constraints,\n"
        "switch attributes (like ik that drive ikBlend, visibility or constraint weights)\n"
        "and character sets.\n"
        "Without a root it looks at the whole scene. --limit N lists N of everything.\n"
        "`issues` comes first: the end of an IK chain that a constraint moves as well, and where\n"
        "left and right differ in what drives a joint or an IK handle or in what can be keyed.\n"
        "`handover` is what is left to do before somebody animates the rig:\n"
        "  master           the control that takes all others along; without one `no_master`\n"
        "                   lists those that stand side by side\n"
        "  not_at_zero      controls without keys that have a value on some channel\n"
        "  scaled           nodes with a scale other than 1\n"
        "  unlocked         on how many controls scale and visibility can be keyed\n"
        "  dead_attributes  added attributes that drive nothing\n"
        "  inside_the_mesh  controls whose curve is inside the skin all round\n"
        "\n"
        "--limits moves every control that bends a limb and measures the joints. An IK control\n"
        "goes 1.3 lengths of the limb along each world axis (`+y`) and to where the limb is well\n"
        "bent on each side of its top (`to +y`), a pole goes 150 degrees round the limb\n"
        "(`+around`), what turns a limb turns 120 degrees about each channel (`+rx`), all in\n"
        "steps, out and back.\n"
        "`worst` lists what fails, worst first:\n"
        "  pulled    the joint left its place on its parent by `size`; `share` is of the bone,\n"
        "            `from` where the control was when it began\n"
        "  jump      the joint moved by `size` while the control went one small `step`\n"
        "  not_back  on the way back the limb stood otherwise than on the way out\n"
        "`at` is how far the control went, `with` the values that put it there, `also` the other\n"
        "directions that fail. IK that only goes straight and a limb that stretches evenly\n"
        "(`stretch`) are right. Controls that move the whole body or less than two bones are\n"
        "`skipped`; --controls tests those too, and `limbs` names every limb such a control was\n"
        "measured on. `aside` counts helper joints moved a little by a bend, which is meant.\n"
        "`untested` names limbs that no tested control took along; with them, or\n"
        "with the end of an IK chain that a constraint moves as well, `ok` is false.\n"
        "The scene comes back as it was, keys included.",
        examples(
            "bmaya rig",
            "bmaya rig rig_ctrls --limit 200",
            'bmaya rig "|hunter"',
            "bmaya rig hunter --limits -o limits.png   # the worst places on one sheet",
            "bmaya rig hunter --limits --controls hand_l_ctrl,cog_ctrl",
            "bmaya rig hunter --limits --with arm_l_ctrl.ik=1   # with a switch held on",
        ),
    )
    rig.add_argument("root", nargs="?", default="", help="top node of the rig")
    rig.add_argument(
        "--limits", action="store_true", help="take the limbs to the end of their reach"
    )
    rig.add_argument(
        "--controls", default="", metavar="A,B", help="with --limits: test these controls only"
    )
    rig.add_argument(
        "--limit",
        type=int,
        default=0,
        help="entries to list of everything; with --limits: failures (default 10)",
    )
    rig.add_argument(
        "-o",
        "--output",
        default="",
        metavar="FILE",
        help="with --limits: draw the 6 worst states, or the furthest ones, into this PNG",
    )
    rig.add_argument("--size", type=int, default=0, help="longest side of the sheet (default 1600)")
    add_state(rig)

    skin = add(
        "skin",
        "cmd_skin",
        "check and bind a mesh to a skeleton, report, save, load, copy, mirror, prune weights",
        "Without an edit flag it reports the skin of each mesh: the skin cluster, its\n"
        "influences with how many vertices each moves, the most influences on one vertex,\n"
        "influences with no weight (`unused`), whether the skeleton stands at the bind pose,\n"
        "and the issues a game engine trips on: vertices over --max influences (default 4),\n"
        "weights that do not add up to 1, unweighted vertices, dual quaternion skinning,\n"
        "influences that are not joints. `sample` lists a few vertex numbers per issue;\n"
        "--verts 0:20 prints those vertices' weights. On a body `stray` lists skin that\n"
        "follows a joint of another part, like a hip that goes with the hand beside it: the\n"
        "`joint`, the one it is `near`, and the `fix` to run. With no names it reports the\n"
        "selection, or every skinned mesh.\n\n"
        "--check ROOT says before the bind what would spoil the skin and no weights mend:\n"
        "joints `outside` the body, in the `wrong finger` or `aside` of the middle of their\n"
        "limb, with the place `to` move each to; bends with fewer than three edge `loops`,\n"
        "with the `edges` to cut for one more; two joints in `one place`; reversed `normals`;\n"
        "`sides` that differ. `worst` lists them, the worst first (--limit, default 10).\n"
        "Knees and elbows may stand toward the front or back, tips outside. It changes\n"
        "nothing. -o FILE draws the worst places through the skin: a red dot where a joint\n"
        "stands, a green one where it goes. --skip and --role as below. --bind prints the\n"
        "worst of it in `issues` by itself.\n"
        "  --mend            moves every joint of `worst` that has a `to` there, in one undo\n"
        "                    step. What hangs below stays, and so do the joints' axes. A\n"
        "                    skeleton that moves a mesh already or has keys is refused\n\n"
        "--bind ROOT binds the mesh to the joints under ROOT as they stand now, with weights\n"
        "that follow the inside of the body: an arm against the ribs does not pull them. It\n"
        "works without a window, where Maya's heat map and geodesic voxel binds do not. ROOT\n"
        "is the top joint or a group; without it: the only skeleton of the scene. On a mesh\n"
        "that has a skin it makes the weights anew at the bind pose, by default on the same\n"
        "joints. --skip names joints that must hold no flesh (weapon_r,eye_l), --max the\n"
        "influences per vertex (default 4). The result names the joints `outside` the body,\n"
        "the `helpers` that stand on another joint or along its bone, the chain `ends`, the\n"
        "`face` joints (the skin stays with the head, a separate eyeball follows its eye),\n"
        "the `idle` ones that got no weight though they should, and the `unreached` vertices,\n"
        "which follow their neighbours. `stand_ins`: the skin has a helper that follows a\n"
        "joint, not the joint itself, and the helper holds the flesh. `helper_joints`: half\n"
        "and twist joints, of the rig or made by --helpers, that got their share of the skin.\n\n"
        "Weights go to and from a JSON file of one {joint: weight} object per vertex:\n"
        "  --save FILE       write the mesh's weights\n"
        '  --load FILE       set them from such a list, or from a file whose "weights"\n'
        '                    holds it; {"12": {...}} sets only the vertices it names\n'
        "  --copy-from SRC   the weights of the skin under the mesh, at SRC's bind pose: for\n"
        "                    clothes on a body and for a remeshed or edited copy. A vertex\n"
        "                    takes them where the skin is near and looks the same way, so a\n"
        "                    trouser leg takes none of the other leg and a sleeve none of\n"
        "                    the ribs; from there they go on along the cloth. The lining of\n"
        "                    thick cloth goes with its outer side\n"
        "  --hard WHICH      with --copy-from: pieces that move as one, buttons and buckles.\n"
        "                    auto (default) takes the small closed ones and lists them in\n"
        "                    `hard`; none, all, or vtx:12,300 for the pieces that hold these\n"
        "                    vertices and no others\n"
        "  --mirror AXIS     with --copy-from: take them from the mirror image of SRC (the\n"
        "                    left arm from the right one). Alone: copy one half of the mesh\n"
        "                    onto the other, +x onto -x with --mirror +x. Joints swap sides\n"
        "                    by name (hand_r/hand_l, L_hand, LeftHand). The plane goes\n"
        "                    through 0; +x=12.5 moves it\n"
        '  --rename MAP      joint names of the file or SRC: "{}_r" adds a suffix,\n'
        '                    "rig:{}" a namespace, arm=forearm_r maps one name. Quote\n'
        "                    the braces: PowerShell reads {} as code\n"
        "  --prune [MIN]     drop weights under MIN (default 0.01)\n"
        "  --normalize       make every vertex's weights add up to 1\n"
        "  --max N           with an edit: keep the N biggest weights per vertex\n"
        "A mesh with no skin is bound to the joints the weights name. Changed vertices are\n"
        "normalized. Each edit is one undo step; the result has `changed`, the counts that\n"
        "were pruned, capped or normalized, and the issues left.\n\n"
        "--rebind makes the skeleton's current pose the bind pose of these meshes. The mesh\n"
        "keeps the shape it shows now, so posing the joints and rebinding bakes that pose\n"
        "in; with --keep-shape it keeps the shape it was bound with instead, for joints\n"
        "moved to new places. One undo step; `mesh_moved` says how far the mesh moved.\n\n"
        "--bend puts a body into about 30 extreme poses by itself (arms, elbows, wrists,\n"
        "fists, legs, knees, feet, head, spine, rolls), measures the skin and puts the\n"
        "scene back. What counts is the volume a bend keeps; skin may go into itself there.\n"
        "`places` has the worst volume left (percent), bulge (percent of the\n"
        "limb's radius), crease (degrees) and stretch (times) of each part of the body, the\n"
        "worst first; score 1 is usual for hand-made skins, 2 twice as bad. `worst` names each\n"
        "trouble: thin, bulge, crease, tear, twist, its pose, vertices and the joints that\n"
        "pull them with their share of the weight. What is worse than usual has `advice` on\n"
        "what to do about it and `fix`, the command that does it, where one helps.\n"
        "  --role ROLE=JOINT  names a joint that was not recognised (`joints.missing`)\n"
        "  --save FILE        writes all of it: poses, vertices, every number\n"
        "  --against FILE     compares with such a file: what is worse than usual now, which\n"
        "                     troubles got better, and how many changes do not matter\n"
        "  -o sheet.png       draws it: the body in the poses that hurt most, bad skin in\n"
        "                     color, a close-up of each of the worst troubles with the bones\n"
        "                     that pull it, their shares and the advice, the list with the\n"
        "                     numbers `n` of `worst`, the table; with --against what it was.\n"
        "                     Of a skin with nothing over 1.5 it draws the deepest poses\n"
        "  --poses A,B,C,D    with -o: draws these poses (up to 4) and what each is hardest\n"
        "                     on, good or bad: arm_up, arm_front, elbow_140, fist, squat,\n"
        "                     knee_140, leg_side, head_turn, spine_front...; a wrong name\n"
        "                     lists them all\n"
        "  --over BODY        the mesh is clothes: where BODY comes through them in these\n"
        "                     poses. `worst` has the place, pose, depth and the vertices of\n"
        "                     both; what is through at rest is counted apart (`at_rest`).\n"
        "                     -o draws body and clothes in those poses, whole and close by\n\n"
        "--fix ZONE gives a bad place new weights, which go on smoothly from the skin round\n"
        "it. You say which joints may pull it; no other gets weight there, and nothing\n"
        "outside the zone changes. The reply compares the extreme poses before and after\n"
        "and says outright if one got worse. One undo step.\n"
        "  ZONE               a place of --bend with or without its side (shoulder_l:under is\n"
        "                     the armpit, hip_l:inner the groin), vtx:0:20,45, selection,\n"
        "                     near:JOINT:RADIUS; + adds them up\n"
        "  --bones J,J        the joints that may pull it. Without it the error lists who\n"
        "                     holds the skin round the zone\n"
        "  --grow D           widens the zone by D scene units along the surface. It has to\n"
        "                     take in all of the damage: `next` says when it did not\n"
        "  --pin ZONE         vertices of the zone that keep their weights\n"
        "  --mirror x         fixes the other side too, with the joints of that side\n\n"
        "--fold JOINT sets how the skin passes from one bone to the next at a knee, elbow,\n"
        "wrist, ankle or finger: how wide, and where the middle lies. Only the shares of the\n"
        "two bones change; their sum and every other joint stay. Alone it tells the passage\n"
        "the skin has now, as the options that make it. Lengths are in radii of the limb, so\n"
        "the same numbers suit a body of another size; `reach` has them in scene units.\n"
        "An elbow or a knee with a good passage still gets thin: --helpers, then --shape.\n"
        "  JOINT              the joint that bends (the shin for a knee), a place of --bend\n"
        "                     (knee_l), or several: index_02_l,index_03_l\n"
        "  --width UP,DOWN    how far the passage reaches up the one bone and down the other.\n"
        "                     Narrow keeps the volume and folds sharply, wide is soft and\n"
        "                     loses volume; start with 1,1\n"
        "  --inside UP,DOWN   the same for the inside of the bend, where the skin folds in\n"
        "  --shift N          moves the middle down the limb, up with -0.3; --shift=-0.1,0.3\n"
        "                     moves the outside and the inside apart\n"
        "  --mirror x         does the other side too\n\n"
        "--shape PLACE makes a corrective shape for what no weights mend: a flat elbow, a pointed\n"
        "knee, a sunken shoulder, a seat that thins out in a squat. It is a blend shape target\n"
        "before the skin, zero in the bind pose, that comes in smoothly with the angle of the\n"
        "joint, through nodes of Maya only: it plays with keys and IK, and an FBX or GLB with\n"
        "animation carries the shape and its curve. It goes toward the form elastic flesh would\n"
        "take and out until the limb is full again, as far as no pose of --bend gets worse; when\n"
        "none would do, it says which measure stands in the way and changes nothing.\n"
        "One undo step.\n"
        "  PLACE              a shoulder, elbow, wrist, hip, knee or ankle of --bend (knee_l) or\n"
        "                     its joint, in the pose that is worst there; hip_l=squat for a pose\n"
        "                     you name, elbow_l=110 for an angle: elbows and knees in degrees\n"
        "                     from a straight limb, wrists and ankles from the bind pose\n"
        "  --mirror x         makes the same shape for the other side\n"
        "Shapes come last: after the weights and helper joints are done. The report lists them as\n"
        "`shapes`; `stale` means that the weights there are others now, and the same call makes\n"
        "the shape anew. One that was sculpted by hand since is never replaced.\n\n"
        "Hand work stays. bmaya keeps with the skin the weights it gave last; a vertex that has\n"
        "others now was painted by the artist, and --bind, --fix, --fold and --helpers go round\n"
        "it. The skin beside runs into it without a step. `by_hand` in the replies and in the\n"
        "report says how many vertices and where; null: bmaya did not make this skin, and a\n"
        "new --bind replaces all of it. --load, --copy-from and --mirror put given weights in the\n"
        "place of hand work and say so.\n"
        "  --free ZONE        gives hand work back: alone, or with --bind, --fix, --fold,\n"
        "                     --helpers. ZONE as for --fix, a joint, or all\n"
        "  --replay [OLD]     does the steps of a skin again: the bind, the fixes, the folds,\n"
        "                     the helpers, shapes and edits, in the report as `steps`.\n"
        "                     With OLD on a changed mesh at the same place, with more loops\n"
        "                     say: it gets a skin from the steps of OLD, and the hand\n"
        "                     work of OLD at the same places of the surface. What finds no\n"
        "                     place or joint is named. One undo step\n\n"
        "--helpers adds joints for what weights alone cannot do: a folded elbow goes flat, a\n"
        "rolled wrist wrings. They follow the skeleton by themselves, with controls, IK or\n"
        "keys, and an export carries them with baked motion. Both sides at once, the mesh does\n"
        "not move in the bind pose, one undo step.\n"
        "  KINDS              elbow, knee: a joint that takes half the bend and shares the skin\n"
        "                     on its outer side; twist: two joints along each forearm, upper\n"
        "                     arm and thigh that share out the roll. Without a word these\n"
        "                     three. hip, shoulder: only when named, they gain little and can\n"
        "                     sharpen the crease. A bend that keeps all of its volume gets\n"
        "                     none (`skipped`). --bend says which kinds a body needs.\n"
        "                     finger: half joints on every bend of the fingers, when named.\n"
        "                     wrist: the twist joints of the forearms alone, for hands that\n"
        "                     turn over. elbow_l, wrist_r: one side alone\n"
        "  --helpers off      takes them out; the skin gets back the weights it had",
        examples(
            "bmaya skin",
            "bmaya skin body --check hips",
            "bmaya skin body --check hips -o joints.png",
            "bmaya skin body --check hips --mend      # the joints go to their places",
            "bmaya skin body --bind hips",
            "bmaya skin body --bind hips --skip weapon_r,eye_l,eye_r",
            "bmaya skin hand_r --verts 0:10",
            "bmaya skin hand_r --save hand_r_weights.json",
            'bmaya skin hand_r --load fit.json --rename "{}_r"',
            "bmaya skin hand_l --copy-from hand_r --mirror x",
            "bmaya skin body_new --copy-from body --prune --max 4",
            "bmaya skin jacket --copy-from body --hard vtx:812,1040",
            "bmaya skin jacket --bend --over body",
            "bmaya skin jacket --bend --over body -o over.png",
            "bmaya skin body --mirror +x",
            "bmaya skin hand_r --rebind               # this pose is the bind pose now",
            "bmaya skin body shirt --rebind --keep-shape",
            "bmaya skin body --bend --save before.json",
            "bmaya skin body --bend -o bends.png",
            "bmaya skin body --bend --poses squat,elbow_140,arm_up -o poses.png",
            "bmaya skin body --bend --against before.json -o bends.png",
            "bmaya skin body --bend --role forearm_l=joint12,hand_l=joint15",
            "bmaya skin body --fix shoulder_l:under --grow 6 --bones upperarm_l,spine_03",
            "bmaya skin body --fold knee_l            # the passage it has now",
            "bmaya skin body --fold knee_l --width 1.2,0.8 --inside 0.6,0.6 --mirror x",
            "bmaya skin body --shape elbow_l --mirror x",
            "bmaya skin body --shape hip_l=squat     # in this pose of --bend; or knee_l=110",
            "bmaya skin body --bind hips --free shoulder_l",
            "bmaya skin body_new --replay body       # the steps and hand work of body",
            "bmaya skin body --helpers",
            "bmaya skin body --helpers twist",
            "bmaya skin body --helpers wrist          # hands that turn over",
            "bmaya skin body --helpers off",
        ),
    )
    skin.add_argument("names", nargs="*", help="meshes; an edit takes one")
    skin.add_argument(
        "--max", type=int, default=0, metavar="N", help="influences allowed per vertex"
    )
    skin.add_argument("--verts", default="", metavar="SPEC", help="print these vertices' weights")
    skin.add_argument(
        "--limit",
        type=int,
        default=0,
        metavar="N",
        help="influences listed per mesh (default 30); troubles of --bend (5) and --check (10)",
    )
    source = skin.add_mutually_exclusive_group()
    source.add_argument("--save", default="", metavar="FILE", help="write the weights to a file")
    source.add_argument("--load", default="", metavar="FILE", help="set the weights from a file")
    source.add_argument(
        "--copy-from",
        default="",
        metavar="SRC",
        help="take the weights from the skin under the mesh: clothes, a remeshed copy",
    )
    skin.add_argument(
        "--hard",
        default="",
        metavar="WHICH",
        help="with --copy-from: pieces that move as one: auto, none, all, vtx:12,300",
    )
    skin.add_argument(
        "--mirror", default="", metavar="AXIS", help="mirror across x, y or z (+x, -x=2.5)"
    )
    source.add_argument(
        "--bind",
        nargs="?",
        const="auto",
        default="",
        metavar="ROOT",
        help="bind the mesh to the joints under ROOT, weights through the body's volume",
    )
    source.add_argument(
        "--check",
        nargs="?",
        const="auto",
        default="",
        metavar="ROOT",
        help="say what would spoil the skin before the bind: joints, loops, normals, sides",
    )
    skin.add_argument(
        "--mend", action="store_true", help="with --check: move the joints to their places"
    )
    source.add_argument(
        "--replay",
        nargs="?",
        const="auto",
        default="",
        metavar="OLD",
        help="do the steps of this skin, or of OLD, again and keep the hand work",
    )
    skin.add_argument(
        "--free",
        default="",
        metavar="ZONE",
        help="hand work that may change: a zone, or all; alone or with an edit",
    )
    skin.add_argument(
        "--skip",
        default="",
        metavar="JOINTS",
        help="with --bind, --check: joints that hold no flesh",
    )
    skin.add_argument("--rename", default="", metavar="MAP", help='map joint names: "{}_r", a=b')
    skin.add_argument(
        "--prune",
        nargs="?",
        const="0.01",
        default="",
        metavar="MIN",
        help="drop weights below MIN (default 0.01)",
    )
    skin.add_argument("--normalize", action="store_true", help="make weights add up to 1")
    skin.add_argument("--rebind", action="store_true", help="make the current pose the bind pose")
    skin.add_argument(
        "--keep-shape",
        action="store_true",
        help="with --rebind: keep the mesh's bound shape, not the posed one",
    )
    skin.add_argument(
        "--bend", action="store_true", help="measure the skin of a body in extreme poses"
    )
    skin.add_argument(
        "--role",
        default="",
        metavar="ROLE=JOINT",
        help="with --bend, --fix, --fold, --helpers, --shape and --check",
    )
    skin.add_argument(
        "--poses", default="", metavar="A,B", help="with --bend -o: draw these poses, up to 4"
    )
    skin.add_argument(
        "--against", default="", metavar="FILE", help="with --bend: compare with a saved result"
    )
    skin.add_argument(
        "--over", default="", metavar="BODY", help="with --bend: where BODY comes through"
    )
    skin.add_argument(
        "-o",
        "--output",
        default="",
        metavar="FILE",
        help="with --bend: a sheet of the worst troubles, with --over where the body comes "
        "through; with --check: the worst joint",
    )
    skin.add_argument(
        "--size",
        type=int,
        default=0,
        metavar="N",
        help="with -o: width of the sheet (default 1920)",
    )
    skin.add_argument(
        "--helpers",
        nargs="?",
        const="elbow,knee,twist",
        default="",
        metavar="KINDS",
        help="add joints: elbow, knee, twist (the default), wrist, finger, hip, shoulder; or off",
    )
    skin.add_argument(
        "--fix", default="", metavar="ZONE", help="new weights for a place: shoulder_l:under"
    )
    skin.add_argument(
        "--bones", default="", metavar="J,J", help="with --fix: the joints that may pull it"
    )
    skin.add_argument(
        "--grow", default="", metavar="D", help="with --fix: widen the zone by D scene units"
    )
    skin.add_argument(
        "--pin", default="", metavar="ZONE", help="with --fix: vertices that keep their weights"
    )
    skin.add_argument(
        "--fold", default="", metavar="JOINT", help="the width of the bend at a joint: knee_l"
    )
    skin.add_argument(
        "--width",
        default="",
        metavar="UP,DOWN",
        help="with --fold: how far it reaches along the two bones, in radii of the limb",
    )
    skin.add_argument(
        "--inside",
        default="",
        metavar="UP,DOWN",
        help="with --fold: another width on the inside of the bend",
    )
    skin.add_argument(
        "--shift", default="", metavar="N", help="with --fold: the middle, N radii down the limb"
    )
    skin.add_argument(
        "--shape",
        default="",
        metavar="PLACE",
        help="a corrective blend shape for a joint that bends: elbow_l, hip_l=squat, knee_l=110",
    )

    bones = add(
        "bones",
        "cmd_bones",
        "describe a skeleton, compare it with a file, orient it, put it at its bind pose",
        "Lists each joint with its parent, world position and bone length at the bind pose\n"
        "(`from: bind`; a skeleton that skins nothing is read as it stands), jointOrient,\n"
        "rotate when not 0, which of its own axes points at its child (`aim`, like +x or\n"
        "-z), its left/right `twin` by name, and how many vertices it moves. Then the twins:\n"
        "how many pair up, whether they mirror each other (behavior or orientation, like\n"
        "mirrorJoint) and which stand off their mirror image; joint names used twice; bad\n"
        "scales; joints with no weight; skins away from their bind pose. Name a joint for\n"
        "its chain, a group for every joint under it and the joints that skin its meshes,\n"
        "or a skinned mesh for its skeleton. Positions are in the scene's unit.\n\n"
        "--against FILE compares the skeleton with an .fbx, .glb or .gltf, read without\n"
        "Maya: names (map them with --rename), parents, positions in the scene's unit, axes\n"
        "and bone proportions. A skeleton that is the same but scaled, turned or moved shows\n"
        "as one `fit`; joints off after that are listed under `moved`.\n\n"
        "--orient changes the joints' axes and keeps every joint where it is: `keep` leaves\n"
        "the axes as they are and only moves a rest turn out of rotate into jointOrient (what\n"
        "freezing a skinned joint's rotation would do, which Maya refuses), `world` gives\n"
        "them the world's axes (no turn at rest, as some engines want), xy points +x at\n"
        "the child and +y toward --up, --orient=-zy points -z at the child (a minus needs\n"
        "the =). Rotate goes to 0 and the turn into jointOrient. Every skin on these joints\n"
        "is compensated, so the mesh does not move (`mesh_moved` says by how much). A joint\n"
        "with several children aims at the first one away from it (`aimed` names it); an\n"
        "end joint takes its parent's axes. Refused for joints whose rotations have keys.\n"
        "One undo step.\n\n"
        "--bind stands every joint that skins a mesh where it stood when the mesh was bound,\n"
        "read from the skin itself; the other joints follow their parents. Joints an IK\n"
        "handle, a constraint or a lock holds are skipped and listed. A joint with keys\n"
        "keeps the pose only until the frame changes, and `bmaya shot`, `playblast` and\n"
        "`motion` change it: key the pose, or do what needs it right away. One undo step.",
        examples(
            "bmaya bones",
            "bmaya bones hand_r --axes",
            "bmaya bones hand --against game/assets/models/zombie_hand/zombie_hand.fbx",
            'bmaya bones hand_r --against hands.glb --rename "{}_r"',
            "bmaya bones fp_zombie_arm_r          # the joints that skin this mesh",
            "bmaya bones hand --orient world",
            "bmaya bones root --orient keep      # rotate 0 at rest, axes unchanged",
            "bmaya bones arm_r --orient xy --up z",
            "bmaya bones i1 --orient=-zy          # -z down each finger bone, +y up",
            "bmaya bones fp_root --bind           # stand it where its meshes were bound",
        ),
    )
    bones.add_argument("names", nargs="*", help="joints, groups or skinned meshes")
    bones.add_argument("--axes", action="store_true", help="add the x, y, z axes of each joint")
    bones.add_argument(
        "--limit", type=int, default=0, metavar="N", help="joints listed (default 50)"
    )
    bones.add_argument(
        "--mirror",
        default="",
        metavar="AXIS",
        help="the plane twins should mirror across: x, y or z through 0, or x=12.5 (default x)",
    )
    bones.add_argument(
        "--against", default="", metavar="FILE", help="compare with the skeleton of this file"
    )
    bones.add_argument(
        "--rename", default="", metavar="MAP", help='map the file joint names: "{}_r", a=b'
    )
    bones.add_argument(
        "--orient",
        default="",
        metavar="AXES",
        help="new joint axes: keep, world, xy or =-zy (the axis at the child, the one up)",
    )
    bones.add_argument(
        "--up", default="", metavar="AXIS", help="with --orient: the world up, y (default) or z"
    )
    bones.add_argument(
        "--bind", action="store_true", help="put the skeleton in the pose its meshes were bound in"
    )

    mirror = add(
        "mirror",
        "cmd_mirror",
        "mirror a mesh with its skeleton and skin weights, or a joint chain",
        "Makes the other side of a mesh across a world plane (x through 0 by default): the\n"
        "copy is named after its twin (hand_r gives hand_l) or --name, its faces point out\n"
        "and the opposite flag is off, so a game gets it right side out. Vertex i of the\n"
        "copy is the mirror image of vertex i of the source.\n"
        "A skinned mesh brings its skeleton: twin joints that do not exist yet are made\n"
        "like mirrorJoint's behavior mode and named by side (hand_r/hand_l, L_hand,\n"
        "LeftHand), and the copy is bound to them with the source's weights, joints\n"
        "swapped. The source is mirrored at its bind pose, whatever pose it stands in.\n"
        "A joint name mirrors only joints: the one-sided chain it is in, from the joint below\n"
        "the middle of the body. One undo step; `issues` lists what the copy has wrong that\n"
        "the source has not.",
        examples(
            "bmaya mirror hand_r",
            "bmaya mirror fp_zombie_arm_r          # mesh, joints and weights",
            "bmaya mirror crate_r --axis x=12.5 --name crate_far",
            "bmaya mirror clavicle_r               # joints only",
        ),
    )
    mirror.add_argument("name", help="mesh or joint")
    mirror.add_argument(
        "--axis", default="", metavar="AXIS", help="x, y or z through 0, or x=12.5 (default x)"
    )
    mirror.add_argument(
        "--name", dest="new_name", default="", metavar="NAME", help="name of the mirrored mesh"
    )

    motion = add(
        "motion",
        "cmd_motion",
        "check motion, measure it and draw it on one sheet: joints, feet, issues",
        "Samples the world position and rotation of nodes on every frame, the way playback\n"
        "shows them (IK, constraints, expressions), and reports per node the path length,\n"
        "height range and peak speed, plus problems with their measurements:\n"
        "  pop, flip       a jump in one frame, far above the motion around it\n"
        "  loop_pose/speed with --loop: the last frame does not repeat the first\n"
        "  bone_length     a joint slides on its parent, so the bone goes from `min` to `max`;\n"
        "                  `why` says what moves it. Limbs that stretch as a whole, hips, props\n"
        "                  and twist joints are left out\n"
        "  foot_slide      with --contacts: a foot slips while its sole is on the ground; `slide`\n"
        "                  is how far\n"
        "  below_ground    with --contacts: a node under --ground (default 0)\n"
        "  euler_jump      a rotate curve jumps more than 180 between keys\n"
        "  clip_edge       a channel has no key on a clip's first or last frame\n"
        "  subframe_keys, stray_keys  keys between frames, or outside every clip\n"
        "It measures the motion too:\n"
        "  joints    how far each joint bends against its parent: smallest and largest angle,\n"
        "            peak speed in degrees per second and its frame. 0 is the rest pose, bending\n"
        "            is positive: knee, elbow, thigh and arm forward, toes up, back forward.\n"
        "            Against `ground`: the tilt of a contact, heel up positive. By default the\n"
        "            legs of the --contacts, else the 8 that turn most; --joints picks others.\n"
        "            `rest` says where 0 comes from: bind (the skin), zero (rotate values at 0)\n"
        "            or built (the rig has no rest pose: limbs straight down, feet flat)\n"
        "  contacts  the frames a foot stands from heel to toe, their share of the time, and\n"
        "            how far it slipped in one stance\n"
        "  cycle     with --loop: frames, seconds, stride, leg length and stride_to_leg\n"
        "Thresholds scale with the size of what is checked; `size` and `limits` say what\n"
        "was used. Distances are scene units, speeds scene units per second, turns degrees.\n"
        "Name what you check: a group stands for everything under it, a skeleton's top\n"
        "joint, or a locator or control above it, for the whole skeleton. Without names it\n"
        "checks the selection, else every joint and animated object, which mixes in other\n"
        "characters.\n\n"
        "--values adds the world position of each node per frame; --attrs lists those\n"
        "attributes instead. Both keep to 3000 numbers by taking every Nth frame.\n"
        "--save FILE.json writes the whole report, FILE.csv one row per frame, for work\n"
        "outside Maya; the reply stays short.\n"
        "-o FILE.png draws the same numbers on one sheet: the angle of each joint over the\n"
        "frames (the phase of the cycle with --loop), when each foot stands, angular speed,\n"
        "the path of the legs, a table, and the issues numbered on the charts at their\n"
        "frames. It draws 8 joints; --joints picks which. In the middle stands the character\n"
        "with its bones, a line from each chart to its joint with the angle there, at one\n"
        "frame that is marked on the charts too: --at FRAME, else where the first issue\n"
        "begins, else the first frame. `at` in the reply names it.\n"
        "-o FILE.mp4 (or .gif) plays the clip on that sheet, for people: the character moves,\n"
        "the frame runs over the charts, the angles count. Every frame, at the scene's rate,\n"
        "joined by ffmpeg; without it the PNG frames stay and `path` says where. You cannot\n"
        "watch it: read the PNG.\n"
        "--against NAME compares with another clip of the scene, or with a FILE.json that\n"
        "--save wrote, such as this clip before a change. `against` says per joint how far\n"
        "the clip is `off` where that is most, at which frame, and the numbers of the\n"
        "sample; -o draws the sample in blue. Several samples (A,B,C) give a range. Cycles\n"
        "go by phase, other clips by seconds from the start. On another skeleton the mean\n"
        "of each angle is lined up first and `shift` says by how much. Nothing is compared\n"
        "until you name a sample.",
        examples(
            "bmaya motion root --clip zombie_walk --loop --contacts foot_l,foot_r -o walk.png",
            "bmaya motion root --clip punch --joints upperarm_r,lowerarm_r -o hit.png --at 12",
            "bmaya motion root --clip zombie_walk --loop --contacts foot_l,foot_r -o walk.mp4",
            "bmaya motion root --clip punch --joints upperarm_r,lowerarm_r --save punch.csv",
            "bmaya motion root --clip walk --loop --contacts foot_l,foot_r --save before.json",
            "bmaya motion root --clip walk --loop --contacts foot_l,foot_r --against before.json",
            "bmaya motion hand_r spine_02 --frames 0:48",
            'bmaya motion "*_ctrl" --frames 20000:20960:2',
            "bmaya motion hand_r --clip zombie_walk --values",
            "bmaya motion hand_r_ik_ctrl --frames 0:30 --attrs translate,ik",
        ),
        module="motion",
    )
    motion.add_argument("names", nargs="*", help="nodes to check; * and ? work")
    motion.add_argument(
        "-o",
        "--output",
        default="",
        metavar="FILE",
        help="draw the motion on one sheet, a PNG, or play it there in an .mp4 or a .gif",
    )
    motion.add_argument(
        "--size", type=int, default=0, help="with -o: width of the sheet or film (default 1920)"
    )
    motion.add_argument(
        "--at",
        dest="shown_at",
        default="",
        metavar="FRAME",
        help="with -o FILE.png: the frame to show the character at (default: where the first issue "
        "begins, else the first one)",
    )
    add_frames(motion, "frames to sample (default: the playback range)")
    motion.add_argument(
        "--loop", action="store_true", help="the frames are a cycle: compare the first and last"
    )
    motion.add_argument(
        "--contacts",
        default="",
        metavar="A,B",
        help="nodes that touch the ground, like feet: check sliding and sinking",
    )
    motion.add_argument(
        "--ground", default="", metavar="H", help="ground height in scene units (default 0)"
    )
    motion.add_argument(
        "--values", action="store_true", help="add the world position of each node per frame"
    )
    motion.add_argument(
        "--attrs", default="", metavar="A,B", help="list these attributes per frame instead"
    )
    motion.add_argument(
        "--joints",
        default="",
        metavar="A,B",
        help="measure the angles of these joints (default: the legs of the --contacts, else "
        "those that turn most)",
    )
    motion.add_argument(
        "--save",
        default="",
        metavar="FILE",
        help="write the measurements to FILE.json (all of it) or FILE.csv (a row per frame)",
    )
    motion.add_argument(
        "--against",
        default="",
        metavar="A,B",
        help="compare with these clips of the scene or files written by --save FILE.json",
    )

    export = add(
        "export",
        "cmd_export",
        "export FBX with a Unity, Unreal or Godot preset, or glTF, then check the written file",
        "Writes an FBX file. Units are not converted: the scene unit is what the importer\n"
        "sees. The unreal preset triangulates and writes smoothing groups. --animation bakes\n"
        "the playback range, or --start/--end, or the frames of --clip (which implies\n"
        "--animation), into one take named after the clip or the file. NAMEs right after\n"
        "FILE export those nodes with their children instead of the whole scene; --with\n"
        "holds a value only while the file is written, a prop moved to the origin say.\n"
        "FILE.glb or FILE.gltf writes glTF through maya-glb-io (`bmaya install --gltf`): Y-up,\n"
        "metres, textures embedded in .glb and copied next to .gltf, every moving node sampled\n"
        "each frame (keys, constraints, IK). --clips writes every clip of the scene as its own\n"
        "animation in the one file. --preset does not apply.\n"
        "Before writing, the meshes are checked: a mesh with no faces, or one whose opposite\n"
        "flag hides inside-out faces, stops the export (--ignore-checks writes it anyway).\n"
        "After writing, the file is read back: `written` says what it holds, and `issues`\n"
        "lists what is missing or wrong in it, like a mesh that came out empty or with other\n"
        "triangles, flat shading, materials or vertex colours than the scene has, joints that\n"
        "are not there, a take with the wrong frames or keys baked at another frame rate.\n"
        "FILE.json writes the named meshes (all without names) as data that plain Python\n"
        "reads: points, faces, UV sets, hard edges, materials and blend shapes, with vertex\n"
        "numbers as in Maya; a deformed mesh is saved as it is under its deformers, and skin\n"
        "weights stay out (`bmaya skin --save`). `bmaya file import` reads it back.\n"
        "--game-exporter exports the way the scene's Game Exporter nodes are set up, like\n"
        "their Export button: their paths, sets and presets, a file per clip with one take\n"
        "each. Without a NODE it runs every node in the scene; --clip NAME runs one clip.\n"
        "--copy-textures copies the model's textures next to its FBX and points the file at\n"
        "the copies, for engines that look for them there.",
        examples(
            "bmaya export hero.fbx",
            "bmaya export work/body.json body                  # one mesh as data",
            "bmaya export out/bush.glb bush_a --with bush_a.t=0,0,0   # at the origin",
            "bmaya export out/walk.fbx --preset unreal --selection --animation --start 0 --end 24",
            "bmaya export out/walk.fbx --preset godot --selection --clip zombie_walk",
            "bmaya export out/zombie.glb --clips               # every clip, one file",
            "bmaya export --game-exporter                     # every Game Exporter node",
            "bmaya export --game-exporter gameExporter_fp --clip fp_eat",
            "bmaya export --game-exporter gameExporter_model --copy-textures",
        ),
        module="exporting",
    )
    export.add_argument(
        "path",
        metavar="FILE",
        nargs="?",
        default="",
        help="target .fbx, .glb, .gltf, or .json (mesh data)",
    )
    export.add_argument(
        "names", metavar="NAME", nargs="*", help="nodes to export, right after FILE"
    )
    export.add_argument("--preset", default="", help="unity (default), unreal or godot")
    export.add_argument("--selection", action="store_true", help="export only the selection")
    export.add_argument("--animation", action="store_true", help="bake and export animation")
    export.add_argument("--start", default="", help="first frame (default: playback range)")
    export.add_argument("--end", default="", help="last frame (default: playback range)")
    export.add_argument(
        "--clip",
        default="",
        metavar="NAME",
        help="bake the frames of this clip (`bmaya anim` lists them)",
    )
    export.add_argument(
        "--clips",
        action="store_true",
        help="glTF: every clip of the scene as its own animation (`bmaya clip` lists them)",
    )
    export.add_argument(
        "--ignore-checks",
        action="store_true",
        help="write the file even when the checks before export find a mesh that would come out "
        "broken",
    )
    export.add_argument(
        "--game-exporter",
        nargs="?",
        const="*",
        default="",
        metavar="NODE",
        help="export as the Game Exporter nodes are set up (one node, or all of them)",
    )
    export.add_argument(
        "--copy-textures",
        action="store_true",
        help="with --game-exporter: copy model textures next to the FBX and point the file at them",
    )

    inspect = add(
        "inspect",
        "cmd_inspect",
        "describe an FBX, GLB or glTF file without Maya: meshes, skeleton, takes, textures",
        "Reads a model file directly; no Maya is started or needed. Prints the unit, up axis\n"
        "and fps the file declares, every mesh with its vertex, face and triangle counts, UV\n"
        "sets, materials and skin, the skeleton with world positions at bind time (`from`\n"
        "says where they came from), the takes with their frame ranges and curve counts, and\n"
        "the textures with whether each file is found. Per mesh, `distinct` counts the\n"
        "vertices an engine makes (corners differing in position, normal, UVs or colours),\n"
        "`flat` the triangles whose corners share one normal (hard edges shade them so),\n"
        "`normals: false` a mesh without normals, `color_sets` its vertex colours.\n"
        "`issues` lists empty meshes, unweighted vertices, glTF vertices repeated instead of\n"
        "shared, joint names used twice and missing textures.\n"
        "Reads binary .fbx (7.1 and newer), .glb and .gltf. Positions are in the file's unit;\n"
        "`unit_scale` is that unit in centimetres (100 for a glTF, which is in metres).\n"
        "A .json mesh file of `bmaya export` lists its meshes with their counts, UV sets,\n"
        "materials and blend shape targets.\n\n"
        "A .png that bmaya wrote prints its width and height and what it remembers of how it\n"
        "was taken: the bmaya version, the command, the scene file name, frames, unit, up axis,\n"
        "camera, light, view transform and --with items. `bmaya shot --camera PICTURE.png`\n"
        "shoots again from that camera; pass the same --aspect and --size for the same frame.",
        examples(
            "bmaya inspect hero.fbx",
            "bmaya inspect game/assets/hands.glb --axes   # joint axes too",
            "bmaya inspect walk.fbx --limit 200",
            "bmaya inspect hall.png                       # how a bmaya picture was taken",
        ),
        module="modelfile",
        for_maya=False,
    )
    inspect.add_argument(
        "path", metavar="FILE", help=".fbx, .glb, .gltf, or a bmaya .png or mesh .json"
    )
    inspect.add_argument(
        "--axes", action="store_true", help="add the x, y and z axis of every joint"
    )
    inspect.add_argument(
        "--limit", type=int, default=0, help="longest listing (default 50, at most 1000)"
    )

    file = add(
        "file",
        "cmd_file",
        "new, open, save or import a scene file; status says what changed since the save",
        "new and open replace the scene. They are refused when the scene has unsaved changes,\n"
        "and when another client used this Maya in the last 10 minutes. --discard drops the\n"
        "unsaved changes of a scene only you worked in: it works in a Maya without a window\n"
        "where no other client ran a command since the scene was opened, made new or saved,\n"
        "and `discarded` in the result says what went. --force overrides every refusal; use\n"
        "it only when the user asked for it. In a Maya without a window, a scene only flagged\n"
        "modified (nothing `file status` compares changed) is not refused, and `note` in the\n"
        "result says so.\n"
        "save without a path saves the current file; with a path it saves as .ma or .mb.\n"
        "import adds a .ma, .mb, .fbx or .obj file to the scene and lists its top nodes in\n"
        "`imported`. --namespace NS puts every node it brings under NS: (NS1 when the scene\n"
        "has NS already; `namespace` in the result is the one used), so names cannot clash\n"
        "and an FBX is added beside nodes of the same name instead of merged into them.\n"
        "Maya cannot undo such an import and forgets the steps before it.\n"
        ".glb and .gltf go through maya-glb-io (`bmaya install --gltf`), with the file's\n"
        "transforms kept as they are and each animation as a clip (a bookmark), laid out one\n"
        "after another when they overlap; `bmaya undo` takes a glTF import back.\n"
        ".json is a mesh data file (`bmaya export FILE.json MESH`): its meshes are made at\n"
        "their places, with UVs, hard edges, materials and blend shapes, in this scene's unit\n"
        "and up axis. --onto MESH writes its points and UVs into MESH instead, which needs the\n"
        "same faces; a deformed mesh takes them in its rest shape and keeps its skin,\n"
        "materials and history. The whole file is checked first; `bmaya undo` takes it back.\n\n"
        "status says what changed since the scene was last opened, created or saved, in this\n"
        "Maya or by the user in its window: nodes `added`, `deleted` and `renamed`, and\n"
        "`changed` nodes with what changed (points, uvs, materials, translate, keys, path,\n"
        "weights...), changed scene `settings`, and the bmaya `commands` other than reads that\n"
        "ran since, with their client. `same` is true when nothing it compares differs; then\n"
        "a set `modified` flag comes from a value set back, a selection, an export, or an\n"
        "edit of a kind it does not compare (docs/scene.md lists them).",
        examples(
            "bmaya file status                 # what changed since the last save",
            "bmaya file save",
            "bmaya file save scenes/barrel.ma",
            "bmaya file open scenes/barrel.ma",
            "bmaya file import props/crate.fbx",
            "bmaya file import downloads/hero.fbx --namespace src",
            "bmaya file import downloads/robot.glb",
            "bmaya file import work/body.json                  # new meshes from data",
            "bmaya file import work/body.json --onto body      # same topology, keeps the skin",
            "bmaya file new",
            "bmaya file new --discard          # drop your own unsaved scene",
        ),
    )
    file.add_argument("action", choices=["new", "open", "save", "import", "status"])
    file.add_argument("path", nargs="?", default="", help="scene or model file")
    unsaved = file.add_mutually_exclusive_group()
    unsaved.add_argument(
        "--discard",
        action="store_true",
        help="new, open: drop the unsaved changes of a scene only you worked in",
    )
    unsaved.add_argument(
        "--force",
        action="store_true",
        help="new, open: discard unsaved changes and ignore other clients (ask the user first)",
    )
    file.add_argument(
        "--namespace", default="", metavar="NS", help="import: put the new nodes under NS:"
    )
    file.add_argument(
        "--onto",
        default="",
        metavar="MESH",
        help="import FILE.json: update this mesh's points and UVs, same topology",
    )

    undo = add(
        "undo",
        "cmd_undo",
        "undo your own last steps, never someone else's",
        "Undoes your last steps, one per `bmaya exec`, `remesh`, `reduce` or `cleanup`\n"
        "call. It stops at a change made by\n"
        "another client or by the user in the Maya window: the result then carries\n"
        "`blocked_by`, and with nothing undone it is an error. `top` names the step now on top\n"
        "of the queue. Ask the user before going on. --force also undoes changes the user made\n"
        "in the Maya window on top of your step; it never touches another client's steps.\n"
        "Maya cannot undo `bmaya file import` of a .ma, .mb, .fbx or .obj, and forgets the\n"
        "steps before it.",
        examples("bmaya undo", "bmaya undo 3"),
    )
    undo.add_argument("steps", nargs="?", type=int, default=1, help="how many steps (default 1)")
    undo.add_argument("--force", action="store_true", help="also undo the user's UI changes")

    wrap = add(
        "wrap",
        "cmd_wrap",
        "wrap a mesh onto another shape, keeping its topology",
        "Bends BASE onto the surface of TARGET, like ZWrap: BASE keeps its vertex order, UVs\n"
        "and topology; TARGET can be any mesh, a triangle soup from a generator included.\n"
        "TARGET is first turned upright, sized to the height of BASE (times --scale) and stood\n"
        "on its floor; --in-place takes it where it stands, --same-size only moves it (a pose\n"
        "that is lower than BASE would be sized up). A BASE that is a part of a model (a\n"
        "head, a hand) finds its own place, turn and size on TARGET instead, also when TARGET\n"
        "is a whole figure; cut off at the same end as TARGET, it only moves TARGET there.\n"
        "fit.how says which it was (standing, part, aside, points, given). --onto names the\n"
        "part of TARGET to wrap onto: the rest takes no part at all. When BASE fits several\n"
        "places alike (two hands), fit.candidates lists them and the hint asks for --onto or\n"
        "a point. The result is a copy of BASE (--keep mesh), a target on BASE's blend shape in\n"
        "front of its skin (--keep shape), or numbers only (--keep none). It reports the fit,\n"
        "the distance to TARGET in percent of BASE's size, flipped and stretched spots, and what\n"
        "to look at; -o draws BASE wrapped, colored by distance, with the spots numbered, over\n"
        "TARGET from the same sides.\n"
        "`fixes` in the reply says what to do about each kind of problem. The new mesh\n"
        "stands at BASE, in BASE's size; --on-target puts it onto TARGET. One undo step\n"
        "(bmaya guide wrap).\n\n"
        "Wrap without points first, and add them where the sheet shows a wrong place. Points\n"
        "pin the wrap where the shapes differ in pose (arms down, a fist). --points,\n"
        "or any point option, edits the pairs instead of wrapping: --add puts a point on BASE,\n"
        "a wrap proposes where it lands on TARGET with a confidence, --set moves that landing,\n"
        "--accept keeps a proposal. Only set points pin the wrap. A SPEC is VIEW:U,V on the\n"
        "overview sheet (front, back, left, right, top, bottom; U left to right, V top to\n"
        "bottom, 0-1), crop:U,V inside the point's crop on the pairs sheet, vtx:ID (a vertex\n"
        "of BASE for --add, of TARGET as numbered in the scene for --set), or X,Y,Z in BASE's\n"
        "object space. -o draws the pairs (or --show overview). The pairs\n"
        "are kept on both meshes in the scene.\n\n"
        "--add body and --add hands find the points from the shape, on both meshes: crown,\n"
        "wrist_l, elbow_l, shoulder_l, hip_l, knee_l, ankle_l, heel_l, toe_l; thumb_tip_l,\n"
        "index_tip_l, the skin between fingers as index_web_l, wrist_thumb_l (a hand alone has\n"
        "no _l; fingers modeled as one are fingers_tip_l). Fingertips and crown are sure,\n"
        "joints and feet come in to_check. Fingers that TARGET has grown together are named\n"
        "in `fused` and get no landing. When BASE and TARGET are each a hand alone, a wrap\n"
        "with no set points is led by the fingertips it finds and names them in `found`; so\n"
        "is a face, by its nose, corners, lids and lips.\n\n"
        "--add face finds nose_tip, nose_root, chin, ear_top_l, ear_lobe_l, and where the mesh\n"
        "has the opening eye_inner_l, eye_outer_l, lid_top_l, lid_bottom_l, mouth_l (a corner),\n"
        "lip_top, lip_bottom, with the lines lid_upper_l, lid_lower_l, lip_upper, lip_lower.\n"
        "An eye is found as a hole, a pocket behind the lids or an eyeball of its own between\n"
        "them; a sculpted eye and a shut mouth have no rim to find: `no_opening`. Places\n"
        "TARGET does not show come in `unseen` and get no landing. A pair whose two faces\n"
        "differ (an eye open on one, shut on the other) comes in to_check.\n\n"
        "A line pins a whole row of edges, where a few points are not enough: the lips, the\n"
        "lids. --line NAME=A,B,C goes along the edges of BASE through points A, B and C; on\n"
        "TARGET it is the smooth curve through their landings, and the vertices between them\n"
        "keep their spacing. It works once all its points are set.\n\n"
        "Masks: --region names the only part of BASE that changes, --hold a part that stays\n"
        "(vertices, edges, faces, a set of them, or a mesh; commas between them, or repeat the\n"
        "option). Held vertices come back exactly and are drawn grey. Where TARGET stands off the\n"
        "border of the held part, the skin beside it goes over in a smooth passage about seven\n"
        "times as wide as that step, and does not lie on TARGET there; `passage` in the reply\n"
        "gives the step, the width it used and the one it wanted. --feather sets the width, in\n"
        "percent of BASE's diagonal.\n"
        "--free names a part of BASE that is not pulled to TARGET: it follows the surface\n"
        "around it, so TARGET's own detail there is not pressed into it (an ear, a nostril).\n\n"
        "The faces keep their shape as far as TARGET allows: a part that grows a lot (a belly, a\n"
        "chest) gets bigger faces, not longer ones. An open border of BASE (a neck cut, a hem)\n"
        "goes onto the border of TARGET that matches it, corner onto corner, also in folds.\n\n"
        "A symmetric BASE on a symmetric TARGET comes out symmetric by itself. --symmetry asks\n"
        "for it on any TARGET: left and right change as one;\n"
        "BASE and the masks must be symmetric about BASE's own X axis (BASE to within a\n"
        "quarter of an edge), and a set point with a side needs its twin set, or it fails\n"
        "and says what is not.",
        examples(
            "bmaya wrap body tripo_heavy -o check.png",
            "bmaya wrap body tripo_heavy --keep shape --name heavy",
            "bmaya wrap body scan --in-place",
            "bmaya wrap hand scan -o hand.png                # a part finds its place on a figure",
            'bmaya wrap hand scan --onto "scan.f[2000:5200]"   # only these faces of the target',
            "bmaya wrap body scan --on-target                # the result stands where scan does",
            "bmaya wrap body tripo_tall --scale 1.1          # 10% taller than the base",
            "bmaya wrap body tripo --points --show overview -o overview.png",
            "bmaya wrap body tripo --add wrist_l=front:0.86,0.48 --mirror -o pairs.png",
            "bmaya wrap hand scan_hand --add hands -o pairs.png   # the points found by shape",
            "bmaya wrap head scan_head --add face -o pairs.png   # eyes, lips, nose, ears, lines",
            "bmaya wrap body tripo --set wrist_r=crop:0.4,0.6 --accept all -o pairs.png",
            "bmaya wrap head scan --line lid_l=inner_l,top_l,outer_l --mirror -o lids.png",
            "bmaya wrap body bust --in-place --region chest_faces --keep shape --name bust",
            "bmaya wrap body body_fat --in-place --morph --keep shape --name fat",
            'bmaya wrap body scan --free "body.f[10:40],body.f[52]" --free nostril_faces',
            "bmaya wrap body scan --symmetry --keep shape --name scan_sym",
        ),
    )
    wrap.add_argument("base", help="the mesh whose topology is kept")
    wrap.add_argument("target", help="the shape to wrap onto")
    wrap.add_argument(
        "--keep", default="mesh", choices=["mesh", "shape", "none"], help="what to keep"
    )
    wrap.add_argument(
        "--on-target",
        action="store_true",
        help="the new mesh stands where TARGET does, in its size",
    )
    wrap.add_argument("--name", default="", help="name of the new mesh or blend shape target")
    wrap.add_argument(
        "--scale", type=float, default=0.0, help="TARGET height as a share of BASE's (default 1)"
    )
    wrap.add_argument("--flip", action="store_true", help="take the other facing")
    wrap.add_argument("--in-place", action="store_true", help="do not move TARGET")
    wrap.add_argument(
        "--same-size",
        action="store_true",
        help="TARGET is as big as BASE and only stands elsewhere: move it, no sizing or turning",
    )
    wrap.add_argument(
        "--morph", action="store_true", help="TARGET is BASE with a few spots changed"
    )
    wrap.add_argument(
        "--onto",
        action="append",
        default=[],
        metavar="A,B",
        help="the only part of TARGET that counts",
    )
    wrap.add_argument(
        "--region", action="append", default=[], metavar="A,B", help="only this changes"
    )
    wrap.add_argument("--hold", action="append", default=[], metavar="A,B", help="this stays")
    wrap.add_argument(
        "--free",
        action="append",
        default=[],
        metavar="A,B",
        help="this is not pulled to TARGET and rides along",
    )
    wrap.add_argument(
        "--symmetry", action="store_true", help="left and right move as one; BASE must be symmetric"
    )
    wrap.add_argument(
        "--feather",
        type=float,
        default=None,
        metavar="PCT",
        help="width of the passage, percent of BASE",
    )
    wrap.add_argument("-o", "--output", default="", metavar="FILE", help="draw the result")
    wrap.add_argument("--views", default="", metavar="A,B", help="views for -o, as in bmaya views")
    wrap.add_argument("--size", type=int, default=0, help="longest side of the -o sheet")
    wrap.add_argument("--points", action="store_true", help="list and draw the point pairs")
    wrap.add_argument(
        "--add",
        action="append",
        default=[],
        metavar="NAME=SPEC",
        help="a point on BASE, or body, hands (repeat)",
    )
    wrap.add_argument(
        "--set", action="append", default=[], metavar="NAME=SPEC", help="where NAME lands (repeat)"
    )
    wrap.add_argument(
        "--line",
        action="append",
        default=[],
        metavar="NAME=A,B,C",
        help="a row of edges through points of BASE (repeat)",
    )
    wrap.add_argument(
        "--remove", action="append", default=[], metavar="A,B", help="points and lines to delete"
    )
    wrap.add_argument(
        "--accept", action="append", default=[], metavar="A,B", help="proposals to keep, or all"
    )
    wrap.add_argument(
        "--mirror", action="store_true", help="add the _l/_r twin of each point and line"
    )
    wrap.add_argument("--propose", action="store_true", help="propose every unset point again")
    wrap.add_argument(
        "--show", default="", choices=["", "pairs", "overview"], help="what -o draws with points"
    )
    wrap.add_argument("--only", default="", metavar="A,B", help="pairs and lines to draw")

    transfer = add(
        "transfer",
        "cmd_transfer",
        "carry blend shape targets to another mesh, of any topology",
        "Copies the blend shape targets of SOURCE to TARGET by closest point: each vertex of\n"
        "TARGET, as it is before its deformers, takes the offsets of the nearest point on\n"
        "SOURCE's base surface, blended across that triangle. Use it for clothes that must\n"
        "follow body shapes, or after a retopology or an added loop. The meshes must overlap\n"
        "in world space; `far` counts vertices farther than 5% of SOURCE's size from it.\n\n"
        "The targets go into TARGET's first blend shape, or a new one in front of its other\n"
        "deformers, under the same names, at weight 0; a name TARGET already has is skipped.\n"
        "--follow connects each new weight to SOURCE's, so TARGET follows whatever drives the\n"
        "source. In-between targets are left out and counted. One undo step.",
        examples(
            "bmaya transfer body shirt",
            "bmaya transfer body shirt --targets breast,hips --follow",
            "bmaya transfer body_old body_new        # after adding loops",
        ),
    )
    transfer.add_argument("source", help="the mesh whose blend shape has the targets")
    transfer.add_argument("target", help="the mesh that receives them")
    transfer.add_argument("--targets", default="", metavar="A,B", help="only these targets")
    transfer.add_argument(
        "--follow", action="store_true", help="drive the new weights by the source's"
    )

    wait = add(
        "wait",
        "cmd_wait",
        "print the result of your command that outran its reply",
        "A command still running after --wait seconds (default 100) answers with exit code 3:\n"
        "it keeps running in Maya and must not be sent again. `bmaya wait` waits for it to end\n"
        "and prints its result, or its error, as that command would have, with the same exit\n"
        "codes; still running after --wait seconds gives exit code 3 again, so repeat it.\n"
        "Only your last such command is kept, until a `bmaya wait` has printed it. A picture\n"
        "it made lands where -o of that command asked. A film (`playblast`, `motion -o\n"
        "FILE.mp4`) is not put together by it: run that command again once Maya is idle.",
        examples(
            "bmaya wait",
            "bmaya wait --wait 580    # when your tool call may run 10 minutes",
        ),
        counted=False,
    )
    wait.add_argument(
        "--seconds", dest="wait", type=float, default=argparse.SUPPRESS, help=argparse.SUPPRESS
    )

    add(
        "status",
        "cmd_status",
        "the running Mayas, and what changed in the scene of yours",
        "Prints what `bmaya sessions` prints and, under `scene`, what `bmaya file status`\n"
        "prints for the Maya your commands talk to. It never starts a Maya. `scene` is left\n"
        "out and `note` says why when none or several run and none is picked, or when that\n"
        "Maya is busy with a command.",
        examples("bmaya status", "bmaya status --session 12345"),
        counted=False,
    )

    add(
        "sessions",
        "cmd_sessions",
        "list running Mayas: id, scene, busy, clients",
        "Lists every running Maya with the bridge. `clients` counts the callers that ran a\n"
        "command there in the last 10 minutes: more than one means you share that Maya.\n"
        "`busy` is true while a command runs. `client` is the name you act under.",
        examples("bmaya sessions"),
        counted=False,
    )

    use = add(
        "use",
        "cmd_use",
        "pick the Maya that your next commands talk to",
        "Needed only when several Mayas run. The choice is remembered for this caller.",
        examples("bmaya use 12345"),
        counted=False,
    )
    use.add_argument("id", help="session id from `bmaya sessions`")

    start = add(
        "start",
        "cmd_start",
        "start a Maya (without a window unless --gui) and wait for it",
        "Starts one more Maya, waits until it answers and makes it your current session. It\n"
        "keeps running after this command returns, with no timer: stop it with `bmaya stop`.\n"
        "You rarely need this: with no Maya running, any command starts one by itself.\n\n"
        "Every call starts a Maya of its own, also two at the same moment. So after exit\n"
        "code 3 do not run it again: `bmaya sessions` shows that Maya once it is up, and\n"
        "`bmaya use ID` makes it yours. `bmaya stop` also closes the one you started with\n"
        "--gui, until the user works in it.",
        examples("bmaya start", "bmaya start --scene scenes/barrel.ma", "bmaya start --gui"),
        counted=False,
    )
    start.add_argument("--gui", action="store_true", help="start Maya with its window")
    start.add_argument("--scene", default="", metavar="FILE", help="scene file to open")

    stop = add(
        "stop",
        "cmd_stop",
        "stop a Maya without a window, or the one you started with --gui",
        "Ends a Maya that runs without a window. It is refused when the scene has unsaved\n"
        "changes, which the refusal names, or another client used that Maya in the last 10\n"
        "minutes. Save first, or pass --discard to drop the changes of a scene only you worked\n"
        "in: no other client ran a command since it was opened, made new or saved, and\n"
        "`discarded` in the result says what went. --force overrides both refusals; use it\n"
        "only when the user asked for it. Another client name of your own agent session is\n"
        "you. A scene only flagged modified (nothing `bmaya file status` compares changed) is\n"
        "not refused, and `note` in the result says so.\n\n"
        "A Maya with a window is closed only for the agent that started it with `bmaya start\n"
        "--gui`, by the same rules, except that the modified flag alone refuses too. It is the\n"
        "user's, and stays with every option, when they opened it or worked in it since: a\n"
        "change, an undo, a selection or a scene opened by hand. While a dialog is open there\n"
        "`stop` is refused and names it.\n\n"
        "`stop` waits its turn behind the command Maya is running. When that command hangs,\n"
        "--kill ends the process at once: unsaved work is lost, `interrupted` names the\n"
        "command that ran and `scene` the file that was open. It is refused when another\n"
        "client used that Maya in the last 10 minutes, or no command is running (`bmaya stop`\n"
        "is enough then), unless --force. --kill never ends a Maya with a window.",
        examples(
            "bmaya file save scenes/barrel.ma",
            "bmaya stop",
            "bmaya stop --discard                       # drop your own unsaved scene",
            "bmaya stop 12345 --force                   # only when the user asked",
            "bmaya stop --kill                          # its command hangs",
        ),
    )
    stop.add_argument("id", nargs="?", default="", help="session id (default: your current Maya)")
    unsaved = stop.add_mutually_exclusive_group()
    unsaved.add_argument(
        "--discard",
        action="store_true",
        help="drop the unsaved changes of a scene only you worked in",
    )
    unsaved.add_argument(
        "--force",
        action="store_true",
        help="discard unsaved changes, and stop although another client worked there "
        "(ask the user first)",
    )
    stop.add_argument(
        "--kill", action="store_true", help="end the process now, without waiting for its command"
    )
    stop.set_defaults(uncounted_options=("--kill",))

    add(
        "guide",
        "cmd_guide",
        "print the manual for agents, or one topic of it (plain text, not JSON)",
        "Without a topic: the short manual, enough for the usual work. A topic explains one\n"
        "area in full, with recipes: " + ", ".join(TOPICS) + ". `all` prints everything.",
        examples("bmaya guide", "bmaya guide skin", "bmaya guide all"),
        for_maya=False,
    ).add_argument("topic", nargs="?", default="", choices=("", *TOPICS, "all"), metavar="TOPIC")

    install = add(
        "install",
        "cmd_install",
        "install the Maya module, or with --agents the skills for AI agents",
        "Copies the bmaya module into the Maya user folder, so a Maya you open has the bridge.\n"
        "It also puts scipy there for `wrap` and `skin --bind` (Maya 2027 on Windows): the\n"
        "first time it downloads about 35 MB from PyPI. Without it the module is still\n"
        "installed.\n\n"
        "--agents instead tells the AI agents on this machine about bmaya: it writes two\n"
        "skills (SKILL.md, agentskills.io), bmaya (the tool) and bmaya-craft (the order of work\n"
        "in modelling, rigs and skins), into ~/.agents/skills, which Codex, Cursor, Gemini\n"
        "CLI, Copilot, OpenCode and most others read, and into the folder of every agent found\n"
        "here that reads only its own, like Claude Code. Name a skills folder for any other\n"
        "agent, or for one project. Later a plain `bmaya install` updates these copies along\n"
        "with the module. A copy you changed by hand is not lost: a plain install leaves it\n"
        "alone, --agents renames it to SKILL.md.old.\n\n"
        "--gltf instead downloads maya-glb-io, the library behind .glb and .gltf export and\n"
        "import, at the release this bmaya pins (checked by its checksum), and installs it as\n"
        "its own Maya module. bmaya works without it; only glTF needs it.\n"
        "--draco does the same and adds the Draco decoder (the DracoPy wheel, from PyPI, with\n"
        "Maya's own pip) inside that module: importing a Draco-compressed .glb needs it.",
        examples(
            "bmaya install",
            "bmaya install --agents                  # every agent on this machine",
            "bmaya install --agents .claude/skills   # one project",
            "bmaya install --gltf",
            "bmaya install --draco",
        ),
        module="admin",
        for_maya=False,
    )
    install.add_argument("--maya-app-dir", type=Path, help="Maya user folder (MAYA_APP_DIR)")
    install.add_argument(
        "--gltf", action="store_true", help="download and install maya-glb-io for glTF instead"
    )
    install.add_argument(
        "--draco",
        action="store_true",
        help="--gltf plus the Draco decoder, for importing Draco-compressed files",
    )
    install.add_argument(
        "--agents",
        nargs="*",
        type=Path,
        metavar="FOLDER",
        help="install the bmaya skills for AI agents instead: all found, or these skills folders",
    )

    uninstall = add(
        "uninstall",
        "cmd_uninstall",
        "remove the Maya module, or with --agents the skills for AI agents",
        "Removes the bmaya module and the scipy that `bmaya install` added.\n"
        "A Maya that has used `wrap` or `skin --bind` holds that scipy: close it first\n"
        "(`bmaya stop`).",
        module="admin",
        for_maya=False,
    )
    uninstall.add_argument("--maya-app-dir", type=Path, help="Maya user folder (MAYA_APP_DIR)")
    uninstall.add_argument("--gltf", action="store_true", help="remove maya-glb-io instead")
    uninstall.add_argument(
        "--agents",
        nargs="*",
        type=Path,
        metavar="FOLDER",
        help="remove the skills for AI agents instead, from all or from these skills folders",
    )

    doctor = add(
        "doctor",
        "cmd_doctor",
        "check the install and the running Mayas (plain text)",
        "Says what is installed (module, scipy, glTF library, agent skills), which\n"
        "Maya would be started and which run.",
        module="admin",
        for_maya=False,
    )
    doctor.add_argument("--maya-app-dir", type=Path, help="Maya user folder (MAYA_APP_DIR)")

    logs = add(
        "logs",
        "cmd_logs",
        "show what was sent to a Maya, what it crashed on, what bmaya refused (plain text)",
        module="admin",
        for_maya=False,
    )
    logs.add_argument(
        "--session",
        type=int,
        default=argparse.SUPPRESS,
        help="pid of the Maya session (default: newest)",
    )
    logs.add_argument("--tail", type=int, default=LOG_TAIL, help="records to show (default 20)")
    logs.add_argument("--crashes", action="store_true", help="list crashed sessions instead")
    logs.add_argument(
        "--code",
        type=int,
        metavar="N",
        help="print the whole code of an exec: 1 the latest, 2 before",
    )
    logs.add_argument(
        "--stats",
        action="store_true",
        help="what gets in the way: commands that fail often or are slow, what was never used, "
        "then counts by command and day, exec by kind, errors and refusals",
    )
    logs.add_argument(
        "--days",
        type=day_count,
        default=STATS_DAYS,
        metavar="N",
        help=f"with --stats: count the last N days, today included (default {STATS_DAYS})",
    )
    logs.add_argument(
        "--refused",
        action="store_true",
        help="list the calls refused before they reached a Maya (--tail N of them)",
    )

    for reader in (obj, shot, views, audit, diff, topo, uv, skin):
        add_state(reader)
    for sampler in (playblast, motion, export):
        add_state(sampler, at=False)
    lines = []
    for title, topic, names in GROUPS:
        lines.append(f"{title} [bmaya guide {topic}]:" if topic else f"{title}:")
        lines.extend(f"    {name:<10} {summaries[name]}" for name in names)
        for name in names:
            more = topic_for(name)
            command = commands.choices[name]
            if more and command.epilog:
                command.epilog += f"\n\nmore: bmaya guide {more}"
    parser.epilog = "\n".join(lines) + "\n\n" + EPILOG
    return parser


def use_utf8() -> None:
    """The Windows code page would otherwise mangle node names and piped code."""
    for stream in (sys.stdin, sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is None:
            continue
        try:
            reconfigure(encoding="utf-8", errors="replace")
        except (ValueError, OSError):
            continue


def main(argv: list[str] | None = None) -> int:
    started = time.monotonic()
    use_utf8()
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command is None:
        parser.print_help()
        return 0
    args.started = started
    try:
        return args.run(args)
    except KeyboardInterrupt:
        return 130
    except Exception as error:
        from bmaya_cli.commands import report_failure

        code = report_failure(error, args)
        if code is None:
            raise
        return code
