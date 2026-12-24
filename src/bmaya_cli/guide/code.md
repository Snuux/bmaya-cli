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

## Earlier calls

The journal keeps the code of every `bmaya exec`: `bmaya logs --session PID --code 1` prints the latest one whole (2 the one before), even when its file is gone.

## Components and lists

Components are `crate.f[1]`, `crate.e[0:3]`, `crate.vtx[0]`. Flatten ranges with `cmds.ls(sel, flatten=True)`. Most `cmds` calls return lists, not strings. A short name that matches several nodes is an error: use long paths.
