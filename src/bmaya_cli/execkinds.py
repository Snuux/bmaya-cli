"""What an `exec` script does, as fixed tags: nothing of the code itself leaves this module."""

import re

CMDS = r"\b(?:cmds|mc)\."
OTHER = "attributes and names"


def _calls(*names: str) -> str:
    return rf"\b(?:{'|'.join(names)})\s*\("


# kind: the pattern of its calls and the bmaya command for that kind of work, or "".
KINDS: dict[str, tuple[re.Pattern[str], str]] = {
    kind: (re.compile(pattern), command)
    for kind, pattern, command in (
        (
            "uv",
            _calls(
                r"poly\w*Projection",
                r"polyEditUV\w*",
                r"polyUV\w*",
                r"poly\w*UVs?",
                r"polyMap(?:Cut|Del|Sew\w*)",
                r"u3d[A-Z]\w*",
                r"(?:get|set|assign|create)UVs?",
            ),
            "uv",
        ),
        (
            "materials",
            _calls("shadingNode", "hyperShade", r"bm\.material") + r"|\bforceElement\s*=",
            "scene --materials",
        ),
        (
            "skin",
            _calls("skinCluster", "skinPercent", "copySkinWeights", r"bm\.skin", "MFnSkinCluster"),
            "skin",
        ),
        ("blend shapes", _calls("blendShape", "sculptTarget"), "transfer"),
        ("joints", _calls("joint", "insertJoint", "mirrorJoint", "orientJoint"), "bones"),
        (
            "keys",
            _calls(
                "setKeyframe",
                "setDrivenKeyframe",
                "keyframe",
                "keyTangent",
                "cutKey",
                "copyKey",
                "pasteKey",
                "setInfinity",
                "bakeResults",
                "MFnAnimCurve",
            ),
            "anim",
        ),
        (
            "mesh edits",
            _calls(
                r"poly(?:Extrude|Bevel|Merge|Split|Cut|Del|Unite|Separate|Smooth|Reduce|Remesh"
                r"|Retopo|Triangulate|Quad|Normal|SoftEdge|Bridge|CloseBorder|Chipoff|Collapse"
                r"|Move|C?Bool|Connect|Duplicate|Mirror|Append|FlipEdge|Subdivide|Poke)"
                r"(?![A-Za-z]*UV)\w*",
                r"bm\.set_points",
                r"setPoints?",
            ),
            "",
        ),
        (
            "build mesh",
            _calls(
                r"poly(?:Cube|Sphere|Cylinder|Plane|Cone|Torus|Pipe|Disc|Pyramid|Prism"
                r"|Primitive|CreateFacet)",
                r"MFnMesh\s*\(\s*\)\s*\.\s*create",
            ),
            "",
        ),
        (
            "files",
            CMDS + r"file\s*\(|" + _calls("exportSelected", r"FBX\w+", r"gameFbxExporter"),
            "file",
        ),
        ("pictures", _calls("playblast", "ogsRender", CMDS + "render"), "shot"),
        (
            "mesh reading",
            r"\bMItMesh\w+|"
            + _calls(
                "polyEvaluate",
                "polyInfo",
                "pointPosition",
                r"get(?:Points?|Normals?|Vertices|Polygon\w+|Triangle\w*|\w*Normals?)",
                r"bm\.(?:points|edges|triangles|neighbors|closest)",
            ),
            "audit",
        ),
        (OTHER, CMDS + _calls("getAttr", "setAttr", "ls", "xform", "rename"), "object"),
    )
}


def kinds(code: str) -> list[str]:
    found = [kind for kind, (pattern, _) in KINDS.items() if pattern.search(code)]
    if found == [OTHER]:
        return found
    return [kind for kind in found if kind != OTHER]
