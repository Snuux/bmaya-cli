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

```bash
bmaya exec <<'PY'
s = bm.skin("body")
shown = bm.points("body")
fixed = shown + offsets            # an edit worked out in the pose
bm.set_points("body_target", s.unpose(fixed))
PY
```

Use them instead of writing your own skinning math, `MItMeshEdge` loops or matrix-to-rotate conversions. `bm.skin` refuses dual quaternion skinning, and its `bind` leaves out blend shape offsets in front of the skin.

## Earlier calls

The journal keeps the code of every `bmaya exec`: `bmaya logs --session PID --code 1` prints the latest one whole (2 the one before), even when its file is gone.

## Components and lists

Components are `crate.f[1]`, `crate.e[0:3]`, `crate.vtx[0]`. Flatten ranges with `cmds.ls(sel, flatten=True)`. Most `cmds` calls return lists, not strings. A short name that matches several nodes is an error: use long paths.
