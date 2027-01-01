# Looking without changing the scene

## Hold values for one command

`object`, `shot`, `views`, `audit`, `diff`, `lod`, `topo`, `uv` and `skin` take `--at FRAME` and `--with NODE.ATTR=VALUE` (repeat it; rotations in degrees, `bmaya rig` or `bmaya bones` shows which axis bends a joint). The command runs with those values and puts every one back afterwards, keyed channels included, with nothing on the undo queue. `state` in the result says what each value was and what it was held at. With `--frames` or `--clip` the values are held on every frame, keyed channels too; `playblast` and `motion` take `--with` the same way.

```bash
bmaya views body --with thigh_l.rx=90 --with body_blendShape.leg_up_l=1 -o leg_up.png
bmaya diff body --mark                             # the shape at rest
bmaya diff body --with knee_l.rz=120 -o knee.png   # what bending the knee moves
bmaya topo body --with foot_l.rx=60                # loop radii in the pose: a thin ankle shows
bmaya shot --at 14 --camera side -o f14.png
```

`--with` holds any attribute for one picture, not only poses: `--style shaded --light soft --with wall.visibility=off` hides a wall, `--with meshShape.displayColors=on --with meshShape.materialBlend=3` shows the vertex colors (off by default) and `--with hardwareRenderingGlobals.ssaoEnable=on` adds screen-space occlusion in `shaded` views and `shot`. Pictures draw transparency with Depth Peeling, so crossing cards of one mesh blend in depth order; `--with hardwareRenderingGlobals.transparencyAlgorithm=1` gives Maya's default Object Sorting. A vector takes commas: `hips.t=0,10,0`. `*` and `?` in a node name set every match (a shape whose transform matches too is left out), and `state.set` gives one row with `matched`: `--with "mall_roof_*.visibility=off"`. `shot --only hero,crate` hides all other geometry for the picture (lights stay).

Use these instead of posing in `exec` and setting the values back. A value set with `exec` on a keyed channel lasts only until the frame is set again, and `shot`, `views --frames`, `motion` and `playblast` set it: the picture then shows the keyed pose, not yours. A channel that something other than keys drives (a constraint, a driven key, a node network) is refused: set what drives it (`bmaya object NAME` names it).

## Many nodes

`bmaya object A B "wall_*"` gives a line per node in `nodes`, so do not loop over them in `exec`: `verts` and `tris` of the meshes in or under it (`meshes` when more than one), `bbox` as lowest and highest x y z, `visible: false` (its own `visibility`) and `hidden_by` (a parent, a display layer, a drawing override, its shape). Neither field: it is drawn. Names that match nothing are in `missing`; `--limit` (50) with `shown` and `total`. One node, named or matched, gives the full reply.

## Several states on one sheet

`bmaya views NAME --row "" --row "thigh_l.rx=90" --row "thigh_l.rx=90 knee_l.rz=120"` draws a row of views per state (values separated by spaces, `""` is the scene as it is), all framed alike so they compare. `--frames 0,14,22` or `--clip NAME` gives a row per frame instead. Never duplicate posed meshes or glue shots together yourself.

## Zones

A zone names part of a mesh the same way everywhere: `views --fit ZONE` frames it, `diff --zone ZONE` splits the moves into the zone and `outside`, `bm.zone(mesh, ZONE)` gives its vertex ids.

- `thigh_l`: the vertices thigh_l and the joints below it move by half or more; `thigh_l=0.2` for another share.
- `vtx:0:20,45`: vertex numbers, ranges with both ends.
- `near:knee_l:5`: within 5 scene units of the node. `near:0,90,4:5`: the same around a point of the world.
- `a+b`: both.

`--fit NODE` on a node that is not a joint frames it and what is under it; `--fit SET` frames a set's vertices, faces or objects. The place fills the tile however small it is, so look at fingers, eyelids and armpits this way instead of cropping a big picture. After an edit meant for one part, `bmaya diff body --zone breast_l+breast_r` says how many vertices moved elsewhere and how far: `outside.moved` should be 0.

## Shots

- `bmaya shot -o shot.png` renders the viewport. `--camera NAME` gives a fixed view; `--fit NAME` (nodes, sets or a zone) frames them on every frame through a temporary copy of the camera, so a character that walks away stays in view and the camera is not moved. Prefer it to `viewFit`.
- `--camera "at=95,70,95 to=0,8,0 fov=50"` shoots from a place without making a camera: `fov` is the horizontal angle, `width=40` instead gives an orthographic view. Near and far take in the whole scene. `shot` and `playblast` take it. The reply's `camera` holds `position`, `rotation`, `target`, `fov` or `width`, `near` and `far` of the camera that took the picture. Every bmaya PNG keeps how it was taken (no folders): `bmaya inspect old.png` prints it, and `shot --camera old.png` shoots again from that camera, so a before/after pair needs no camera node.
- `--frames 1,6,12,18,24` puts up to 12 frames on one contact sheet; a range `0:32` (both ends) or `0:32:4` is thinned evenly to 12 tiles; `--clip NAME` takes a clip's frames. Use it to review animation instead of many single shots.
- `--aspect 1:1 --light unlit` sets the frame shape and lighting for that one shot and puts everything back; `--size 1280x720` gives the longest side and the shape at once. `unlit` shows texture and base colors as they are, `soft` adds an even studio light, `day` replaces the scene's lights with a sun that casts shadows and a fill (for locations: what stands on what, how high), `scene` uses the scene's lights. The `soft` and `day` lights follow the camera, so shadows read in every picture; for a sun fixed in the scene, make a light with depth-map shadows (`useDepthMapShadows`) and use `--light scene`. A depth map treats glass as opaque, so inside a closed building `day` puts everything in the roof's shadow: it is for outdoor and aerial views; inside, hide the roof for the shot (`--with "roof_*.visibility=off"`) or use `soft`. Use these instead of building lights, swapping materials or changing color management.
- The result's `view` names the view transform the picture went through, `none` when color management is off. Pixels are after it: a lambert color of 0.5 reads about 187 under `Un-tone-mapped (sRGB)`, not 128.
- `--trail hand_r,foot_l` draws the world path of up to 4 nodes (`bmaya guide anim`).
- A Maya without a window renders offscreen from `persp` or `--camera`, in the shape of the render resolution. Frame with `--fit NAME` or `--camera "at=X,Y,Z to=X,Y,Z"`, not `cmds.viewFit` in `exec`. UI commands (`modelPanel`, `playblast`, `getPanel`) fail there.
- Shots draw geometry only: a bare skeleton shows nothing. Give it proxy meshes or look at it through `--trail`.
