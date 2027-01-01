import re
import shlex

import pytest

from bmaya_cli.cli import build_parser
from bmaya_cli.exechints import NOTES, hints

OPEN = ("file open", NOTES["file open"]["open"])
COPY = ("weights", NOTES["weights"]["copy"])
BIND = ("weights", NOTES["weights"]["bind"])
WRITE = ("weights", NOTES["weights"]["write"])
UNWRAP = ("unwrap", NOTES["unwrap"]["unwrap"])
CAMERA = ("camera", NOTES["camera"]["camera"])


@pytest.mark.parametrize(
    ("code", "expected"),
    [
        ("cmds.file('a.ma', open=True, force=True)", [OPEN]),
        ("cmds.file(\n    os.path.join(root, name('x')),\n    o=1,\n    f=True,\n)", [OPEN]),
        ("import maya.cmds as c\nc.file(path, o=True, f=flag)", [OPEN]),
        ("from maya import cmds as m\nm.file(path, o=True, f=True)", [OPEN]),
        ("maya.cmds.file(path, o=True, f=True)", [OPEN]),
        ("mel.eval('file -f -o \"C:/a;b.ma\"')", [OPEN]),
        ("mel.eval('file -options \"v=0;\" -ignoreVersion -open -force \"' + p + '\"')", [OPEN]),
        ("command = f'file -f -o \"{path}\"'\nmel.eval(command)", [OPEN]),
        ("cmds.skinCluster(joints, 'body', toSelectedBones=True)", [BIND]),
        ("import maya.cmds as mc\nmc.skinCluster(*joints, mesh, tsb=True)", [BIND]),
        ("sc = cmds.skinCluster(j, m)[0]\ncmds.skinPercent(sc, v, tv=[(j, 1)])", [BIND]),
        ("cmds.skinCluster(j, m)\ncmds.copySkinWeights(ss=a, ds=b, noMirror=True)", [COPY]),
        ("mel.eval('copySkinWeights -mirrorMode YZ;')", [COPY]),
        (
            "cmds.skinPercent(\n    sc,\n    f'{m}.vtx[{i}]',\n    transformValue=[(j, w)],\n)",
            [WRITE],
        ),
        ("fn = oma.MFnSkinCluster(node)\nfn.setWeights(path, comp, ids, values)", [WRITE]),
        ("cmds.setAttr(f'{skin}.weightList[{i}].weights[{j}]', w)", [WRITE]),
        ("plug = skin + '.wl[%d].w[0]' % i\ncmds.setAttr(plug, 1.0)", [WRITE]),
        ("mel.eval('setAttr skinCluster1.weightList[0].weights[1] 1;')", [WRITE]),
        ("cmds.polyAutoProjection('a.f[*]')", [UNWRAP]),
        ("cmds.u3dLayout('a', res=1024)", [UNWRAP]),
        ("mel.eval('u3dUnfold -ite 1 -p 0 a;')", [UNWRAP]),
        ("cam = cmds.camera()[0]\ncmds.xform(cam, t=(1, 2, 3))", [CAMERA]),
        ("cmds.viewFit('persp', all=True)", [CAMERA]),
        ("cmds.viewPlace('persp', eye=(1, 2, 3), look=(0, 0, 0))", [CAMERA]),
        ("cmds.lookThru('side')", [CAMERA]),
        (
            "cmds.viewFit()\ncmds.u3dUnfold(m)\ncmds.skinCluster(j, m)\ncmds.file(p, o=1, f=1)",
            [OPEN, BIND, UNWRAP, CAMERA],
        ),
    ],
)
def test_hand_work_gets_the_note_of_its_command(code: str, expected: list) -> None:
    assert hints(code) == expected


@pytest.mark.parametrize(
    "code",
    [
        "# cmds.file(p, open=True, force=True)\nresult = 1",
        "result = 'cmds.skinCluster(a, b)'",
        '"""cmds.viewFit()"""',
        "cmds.file(p, open=True)",
        "cmds.file(new=True, force=True)",
        "cmds.file(p, i=True, force=True)",
        "cmds.file(p, o=True, force=False)",
        "mel.eval('file -f -new;')",
        "mel.eval('file -o \"a -f b.ma\";')",
        "mel.eval('// file -f -o a\\nfile -q -sn;')",
        "mel.eval('print \"file -f -o\";')",
        "cmds.skinCluster(sc, query=True, influence=True)",
        "cmds.skinCluster(sc, e=True, addInfluence=j, weight=0)",
        "w = cmds.skinPercent(sc, v, query=True, value=True)",
        "w = cmds.getAttr(sc + '.weightList[0].weights[0]')",
        "fn = oma.MFnSkinCluster(node)\nw = fn.getWeights(path, comp)",
        "cmds.setAttr('cluster1.weightList[0].weights[3]', 0.5)",
        "cmds.setAttr('skin_blendShape.weight[0]', 1)",
        "cmds.camera('persp', query=True, focalLength=True)",
        "cmds.camera('persp', edit=True, focalLength=50)",
        "cmds.lookThru(query=True)",
        "cmds.polyEditUV('a.map[0]', q=True)",
        "other.file(p, o=True, f=True)",
        "cmds.file(",
    ],
)
def test_reading_comments_and_strings_get_no_note(code: str) -> None:
    assert hints(code) == []


def test_every_command_a_note_names_parses() -> None:
    parser = build_parser()
    named = [
        line
        for notes in NOTES.values()
        for text in notes.values()
        for line in re.findall(r"`(bmaya [^`]+)`", text)
    ]
    assert len(named) >= 9
    for line in named:
        parser.parse_args(shlex.split(line.replace("--size N", ""))[1:])
