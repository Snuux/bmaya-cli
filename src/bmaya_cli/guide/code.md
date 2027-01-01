# Helpers in exec

## The `bm` helpers

`bm` is preloaded in `bmaya exec` next to `cmds`: helpers for what scripts keep writing by hand. Positions are numpy arrays in the scene unit, world space, one row per vertex. `print(bm.__doc__)` lists them.

| Helper | Gives |
|---|---|
| `bm.points(mesh)` | vertices as shown, deformers applied |
| `bm.points(mesh, bind=True)` | vertices before any deformer (the Orig mesh) |
| `bm.set_points(mesh, xyz, bind=False)` | writes vertices as one undo step; a deformed mesh takes only `bind=True` |
| `bm.matrix(node)` | 4x4 world matrix, rows x, y, z, position |
| `bm.turn(node, "y", 30)` | turn around a world axis through the pivot |
| `bm.aim(joint, "z", 45)` | swing a bone toward a world direction (all the way without degrees) |
| `bm.twist(joint, 20)` | turn a joint around its bone |
| `bm.edges`, `bm.neighbors`, `bm.triangles` | topology as index arrays |
| `bm.mirror(mesh, "x", at=0)` | each vertex's twin across the plane and how far off it is |
| `bm.closest(mesh, xyz)` | nearest surface points and their face ids |
| `bm.zone(mesh, "thigh_l")` | vertex ids of a zone (`bmaya guide look`) |
| `bm.skin(mesh)` | `.names`, `.weights` (N, J), `.bind`, `.pose(bind_xyz)` (linear skinning with the joints as they stand), `.unpose(shown_xyz)` (an edit made in a pose, carried back before the skin) |
| `bm.material(name, "#c82828")` | a lambert `name` and its shading group `nameSG`; `texture="C:/t/crate.png"` instead of a colour |

```bash
bmaya exec <<'PY'
s = bm.skin("body")
shown = bm.points("body")
fixed = shown + offsets            # an edit worked out in the pose
bm.set_points("body_target", s.unpose(fixed))
PY
```

Use them instead of writing your own skinning math, `MItMeshEdge` loops or matrix-to-rotate conversions. `bm.skin` refuses dual quaternion skinning, and its `bind` leaves out blend shape offsets in front of the skin.

## A mesh as data

Do not read a mesh point by point in `exec` to work on it in Python, and do not rebuild it by hand. `bmaya export body.json body` writes it as plain JSON; `bmaya file import body.json --onto body` puts changed points and UVs back (same faces; a skinned mesh keeps its skin), `bmaya file import body.json` makes new meshes. Vertex and face numbers are Maya's.

```bash
bmaya export body.json body
python - <<'PY'
import json
data = json.load(open("body.json"))
mesh = data["meshes"][0]            # points are object space in data["unit"], data["up"] up
mesh["points"] = [[x * 1.1, y, z * 1.1] for x, y, z in mesh["points"]]
json.dump(data, open("body_wide.json", "w"))
PY
bmaya file import body_wide.json --onto body
```

A mesh has `matrix` (world = `[x y z 1] @ matrix`, 4x4 row by row), `faces` (vertex lists), `uv_sets` (`name`, `uvs`, per face the UV ids of its corners, empty for none) and `uv_current`, `hard_edges` (vertex pairs), `materials` (`name`, `color` on screen or `texture`) with `face_materials`, and `blend_shapes` (per node `targets` with `name`, `weight`, `verts`, `offsets`). With `rest` true the points are those under the deformers. Skin weights are not in it (`bmaya skin NAME --save`).

## Colours

A material colour is stored in the scene's rendering space (ACEScg by default), not as it looks: a lambert colour of 0.5 shows as 187, not 128, in `shot --light unlit`. `bm.material` takes the colour as it looks on screen, `"#c82828"` or `(r, g, b)` from 0 to 1, and stores what shows that colour. Running the same build again returns the material when the name already has that colour or texture; a different one raises. `bmaya scene --materials` reports every material's colour both ways, its texture and where it is assigned.

```bash
bmaya exec <<'PY'
red = bm.material("crate_red", "#c82828")
cmds.sets("crate", edit=True, forceElement=red + "SG")
PY
```

## Texture paths

`bmaya scene --textures` lists every file texture node with its path and whether the image is on disk. `bmaya scene --textures --from D:/old/tex --to D:/new/tex` changes the folder on every node at once, `bmaya scene --textures NODE --to FILE` one node. To look at another texture without changing the scene, hold it for the picture: `bmaya shot --with NODE.fileTextureName=FILE`.

## Many copies of one mesh

`cmds.instance` is quick. A `cmds.parent` for each instance is not: every call takes longer the more instances the shape has, so 600 copies take 100 s. Make the instances first, then parent them all with one call (1 s):

```bash
bmaya exec <<'PY'
copies = [cmds.instance("column")[0] for _ in range(600)]
for index, copy in enumerate(copies):
    cmds.xform(copy, translation=(index * 4.0, 0, 0))
cmds.parent(copies, "columns", relative=True)
PY
```

## Ready commands

A script that opens a scene with force, writes skin weights, unwraps UVs or places a camera gets one `note:` line on stderr with the command for that work, once per kind in a Maya session. The script has run as written.

## Earlier calls

The journal keeps the code of every `bmaya exec`: `bmaya logs --session PID --code 1` prints the latest one whole (2 the one before), even when its file is gone.

## Components and lists

Components are `crate.f[1]`, `crate.e[0:3]`, `crate.vtx[0]`. Flatten ranges with `cmds.ls(sel, flatten=True)`. Most `cmds` calls return lists, not strings. A short name that matches several nodes is an error: use long paths.
