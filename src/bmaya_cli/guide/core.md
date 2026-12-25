# Driving Maya with bmaya

You control Autodesk Maya by running `bmaya` commands in a shell. This is Maya, not Blender: use `maya.cmds`, never `bpy`.

- Every command prints one line of JSON on stdout (`bmaya batch` one per line it ran). An error goes to stderr as `error: ...` and `hint: ...`: follow the hint.
- Exit codes: `0` done, `1` failed, `2` bad arguments, `3` not ready. Code 3 means Maya is still starting, or still runs a command you sent. Never send that command again: `bmaya wait` prints its result when it ends. A call takes at most `--wait` seconds (default 100, under a two-minute tool limit); repeat `bmaya wait` while it exits with 3, or pass `--wait 580` when your tool call may run 10 minutes.
- With no Maya running, the first command starts one without a window and says so in a `note:` line. It has no UI and fewer plug-ins (`bmaya guide sessions`). That Maya is yours: when the work is done, `bmaya file save PATH`, then `bmaya stop`. A Maya with a window is the user's.
- `bmaya COMMAND --help` gives the flags with examples. `bmaya guide TOPIC` explains one area (list at the end): read it before you work in that area.

## Working loop

1. `bmaya scene`: unit, up axis, fps, nodes (`--query NAME`, `--type joint`). `bmaya object NAME` for one node.
2. Act: a dedicated command if the table below has one, otherwise `bmaya exec`.
3. Check in numbers and in pictures: `bmaya audit NAME`, `bmaya views NAME -o views.png`, `bmaya shot -o shot.png`. Open the PNG it names. You cannot see the scene any other way.
4. `bmaya undo` takes back your last step.

## Sending code

`bmaya exec` runs Python on Maya's main thread, one undo step per call. `cmds`, `mel`, `om` (OpenMaya 2), `np` (numpy), `math` and `bm` (helpers, `bmaya guide code`) are preloaded. Assign data to `result`; printed text comes back as `stdout`, cut at about 8000 characters.

Every `exec` starts with a fresh namespace: variables of the previous call are gone, so each call imports what it uses. Modules stay loaded. For your project's own modules, `import sys; sys.path.insert(0, "C:/proj/scripts")`, then `import tools`; after editing `tools.py`, `importlib.reload(tools)`, or Maya keeps running the old one.

```bash
bmaya exec "result = cmds.ls(selection=True)"
bmaya exec <<'PY'
crate = cmds.polyCube(name="crate", width=100, height=100, depth=100)[0]
cmds.xform(crate, translation=(0, 50, 0))
result = cmds.ls(crate, long=True)
PY
```

Code with quotes or several lines goes through stdin or a file, never as an argument. In PowerShell: `bmaya exec -f build.py`.

Several steps in one call: one bmaya command per line in a file, `bmaya batch -f steps.txt`. Each line prints its JSON as it ends; a line that does not parse stops the batch before anything runs, and the first failure stops it with that line's exit code. `--wait` covers the whole batch.

```text
exec -f build.py
export out/level.glb
shot --camera cam_r01 --with roof.visibility=off -o r01.png
```

## Which command

Use these instead of writing the same in `bmaya exec`.

| To | Run | Topic |
|---|---|---|
| see a model's sides, shading, blend shapes | `views NAME [--style zebra]` | model |
| look at the viewport, or frames on one sheet | `shot -o s.png`, `shot --frames 0:24` | look |
| see or measure a pose without changing the scene | `--at FRAME`, `--with NODE.ATTR=V`, `views --row` | look |
| check meshes for a game | `audit [NAME]` | model |
| see what an edit moved | `diff NAME --mark`, edit, `diff NAME` | model |
| rebuild, reduce or clean a whole mesh (remesh loses UVs and skin) | `remesh`, `reduce`, `cleanup` | model |
| find edge loops, tubes, joint places | `topo NAME` | model |
| make or check LODs | `lod NAME [--make]` | model |
| unwrap, check UVs, texture fit, bake maps | `uv NAME` | uv |
| make a material from a screen colour, list materials, fix texture paths | `bm.material`, `scene --materials`, `scene --textures` | code |
| report, set, copy or mirror skin weights | `skin [NAME]` | skin |
| carry blend shapes to another mesh | `transfer BODY SHIRT` | skin |
| put good topology on a scan or another body | `wrap BASE TARGET` | wrap |
| read or fix a skeleton, compare with a game file | `bones [ROOT]` | bones |
| bind pose, build the other side | `bones ROOT --bind`, `mirror NAME_r` | bones |
| keys, curves, skeletons | `anim [NAME]`, `anim NAME --plot` | anim |
| judge a motion: angles, steps, pops on one sheet | `motion ROOT --clip NAME -o sheet.png` | anim |
| clips, rig controls, a video for people | `clip`, `rig`, `playblast` | anim |
| write FBX or glTF for an engine | `export FILE.fbx --preset unity`, `export FILE.glb --clips` | export |
| read a model file without Maya | `inspect FILE.fbx` | export |
| what changed since the scene was saved | `file status` | |
| new, open, save, import a scene (not `cmds.file`) | `file new\|open\|save\|import [PATH]` | |
| size, bounding box, counts, keys of one node; what drives it | `object NAME` | |
| which Mayas run, what changed in yours | `status` | sessions |
| several Mayas or several agents | `sessions`, `use`, `start`, `stop` | sessions |

## Rules

- `--discard` (`stop`, `file new|open`) drops your own unsaved scene; `--force` only if the user asked. `undo` reports `blocked_by`: not your step, ask.
- Run `bmaya file status` before saving over the user's file and when `modified` is set for a reason you do not know.
- Keep each `exec` to one logical step. A call that raises is not rolled back: look at the scene before retrying.
- Use long DAG paths (`|group|crate`) when a name might clash. Return counts and names through `result`, not point lists.
- Look with `views` after every change to a shape: a right count says nothing about a part that points the wrong way.
- Keep the user's unit and up axis; Maya works in centimetres and degrees by default.
- A value set with `exec` on a keyed channel is lost once a command sets the frame: hold it with `--with`.
- Never set skin weights with `skinPercent` per vertex: `bmaya skin NAME --load weights.json`.
- Never call `cmds.ogs(reset=True)`: it can crash a Maya without a window.
- Relative paths start at the directory you run `bmaya` in.

## Topics

`bmaya guide TOPIC`, or `bmaya guide all` for everything:

- `look`: hold values for one command, several poses on one sheet, zones, shot options
- `code`: the `bm` helpers in `exec` (points, skin math, joints, materials by colour), the code of earlier calls
- `model`: modeling loop, reading a `views` sheet, audit, diff, topo, remesh, reduce, cleanup, lod, recipes
- `uv`: unwrapping, checks, texture fit, baking
- `skin`: binding, weights, copy and mirror, transfer of blend shapes
- `wrap`: a base mesh onto a scan or another body, points, masks
- `bones`: skeletons, joint axes, bind pose, mirroring a side
- `anim`: animation loop, clips, rigs, motion checks, curves, playblast, recipes
- `export`: FBX presets, Game Exporter, glTF, reading model files
- `sessions`: several Mayas, sharing one with other agents, undo between clients
- `blender`: Blender terms and their Maya equivalents
