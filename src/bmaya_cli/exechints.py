"""The ready command for what an `exec` script did by hand. Only the literal notes leave this
module: nothing of the code is printed or stored."""

import ast
import re
from collections.abc import Iterator
from dataclasses import dataclass

# kind: its notes, the fitting one first. The kinds stand in the order they are told.
NOTES: dict[str, dict[str, str]] = {
    "file open": {
        "open": "`bmaya file open PATH` opens a scene and keeps unsaved changes from being lost: "
        "it refuses where cmds.file with force drops them.",
    },
    "weights": {
        "copy": "`bmaya skin MESH --copy-from BODY` takes the weights of the skin under the "
        "mesh; `bmaya skin MESH --mirror +x` copies one half onto the other.",
        "bind": "`bmaya skin MESH --bind ROOT` binds with weights that follow the inside of the "
        "body.",
        "write": "`bmaya skin MESH --fix ZONE` gives a bad place new weights and checks it in "
        "extreme poses; `bmaya skin MESH --load FILE` sets weights from a file.",
    },
    "unwrap": {
        "unwrap": "`bmaya uv MESH --unwrap` makes a new UV layout and reports it; "
        "`bmaya uv MESH --pack` packs the shells that are there.",
    },
    "camera": {
        "camera": '`bmaya shot --camera "at=X,Y,Z to=X,Y,Z fov=DEG"` shoots from a place with no '
        "camera left in the scene; `bmaya shot --fit NAME` frames a node.",
    },
}

UNWRAP_COMMANDS = frozenset(
    {
        "u3dAutoSeam",
        "u3dLayout",
        "u3dOptimize",
        "u3dUnfold",
        "polyAutoProjection",
        "polyLayoutUV",
        "polyMultiLayoutUV",
        "polyUnfold",
        "unfold",
    }
)
QUERY = frozenset({"q", "query"})
EDIT = frozenset({"e", "edit"})
WEIGHT_PLUG = re.compile(r"weightList|\.wl\[|\.weights\[")

MEL_MASK = re.compile(r'"(?:\\.|[^"\\\n])*"|//[^\n]*|/\*.*?\*/', re.DOTALL)
MEL_STATEMENT = re.compile(r"[^;{}`]+")
MEL_FLAG = re.compile(r"(?<=\s)-([A-Za-z]\w*)")


@dataclass
class Call:
    """One Maya command a script runs: its name, the flags it sets and the text it names."""

    name: str
    flags: frozenset[str]
    text: str


def hints(code: str) -> list[tuple[str, str]]:
    """(kind, note) for each kind of hand work in the script, the most important first."""
    try:
        tree = ast.parse(code)
    except (SyntaxError, ValueError, RecursionError):
        return []
    # A weightList belongs to any deformer, setWeights to more than skins.
    about_skin = "skin" in code.lower()
    found = {hit for call in _calls(tree) if (hit := _hand_work(call, about_skin))}
    result = []
    for kind, notes in NOTES.items():
        note = next((text for key, text in notes.items() if (kind, key) in found), None)
        if note:
            result.append((kind, note))
    return result


def _hand_work(call: Call, about_skin: bool) -> tuple[str, str] | None:
    reads = call.flags & QUERY
    creates = not call.flags & (QUERY | EDIT)
    if call.name == "file":
        if call.flags & {"o", "open"} and call.flags & {"f", "force"}:
            return "file open", "open"
    elif call.name == "copySkinWeights":
        return "weights", "copy"
    elif call.name == "skinCluster":
        if creates:
            return "weights", "bind"
    elif call.name == "skinPercent":
        if call.flags & {"tv", "transformValue"} and not reads:
            return "weights", "write"
    elif call.name == "setWeights":
        if about_skin:
            return "weights", "write"
    elif call.name == "setAttr":
        if about_skin and WEIGHT_PLUG.search(call.text):
            return "weights", "write"
    elif call.name in UNWRAP_COMMANDS:
        if not reads:
            return "unwrap", "unwrap"
    elif call.name == "camera":
        if creates:
            return "camera", "camera"
    elif call.name in ("viewFit", "viewPlace", "lookThru"):
        if not reads:
            return "camera", "camera"
    return None


def _calls(tree: ast.Module) -> Iterator[Call]:
    cmds = {"cmds", "mc", "maya.cmds"}
    mel = {"mel", "maya.mel"}
    named: dict[str, str] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.asname and alias.name == "maya.cmds":
                    cmds.add(alias.asname)
                if alias.asname and alias.name == "maya.mel":
                    mel.add(alias.asname)
        elif isinstance(node, ast.ImportFrom) and node.module == "maya":
            for alias in node.names:
                if alias.name == "cmds":
                    cmds.add(alias.asname or alias.name)
                if alias.name == "mel":
                    mel.add(alias.asname or alias.name)
        elif isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name):
                    named[target.id] = _text(node.value, {})

    for node in ast.walk(tree):
        if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute):
            continue
        base = _dotted(node.func.value)
        name = node.func.attr
        first = _text(node.args[0], named) if node.args else ""
        if base in cmds:
            flags = frozenset(
                keyword.arg for keyword in node.keywords if keyword.arg and _is_set(keyword.value)
            )
            yield Call(name, flags, first)
        elif base in mel and name == "eval":
            yield from _mel_calls(first)
        elif name == "setWeights":
            yield Call(name, frozenset(), "")


def _mel_calls(script: str) -> Iterator[Call]:
    def blank(match: re.Match[str]) -> str:
        filler = "_" if match[0].startswith('"') else " "
        return filler * len(match[0])

    # Same length as the script, so that a statement found here can be cut from the original.
    masked = MEL_MASK.sub(blank, script)
    for statement in MEL_STATEMENT.finditer(masked):
        words = statement[0].split(maxsplit=1)
        if words:
            flags = frozenset(MEL_FLAG.findall(statement[0]))
            yield Call(words[0], flags, script[statement.start() : statement.end()])


def _is_set(value: ast.expr) -> bool:
    return not isinstance(value, ast.Constant) or bool(value.value)


def _dotted(node: ast.expr) -> str:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return f"{_dotted(node.value)}.{node.attr}"
    return ""


def _text(node: ast.AST, named: dict[str, str]) -> str:
    """The string an expression builds, as far as the script itself spells it."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.Name):
        return named.get(node.id, " _ ")
    children = [child for child in ast.iter_child_nodes(node) if isinstance(child, ast.expr)]
    if not children:
        return " _ "
    return "".join(_text(child, named) for child in children)
