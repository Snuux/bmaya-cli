# Modeling

Building geometry is plain `bmaya exec`. You cannot see the model, so check it in numbers and in pictures after every step that changes its shape:

1. Before building: `bmaya scene` for the unit and up axis. Decide the real size first and build to it.
2. Build in small steps, one `exec` each, with Maya's tools (recipes below), not vertex by vertex: booleans, mirror, bevel, extrude, bridge, and `remesh`, `reduce`, `cleanup` for whole-mesh work.
3. After each step:
   - `bmaya views NAME -o views.png` and open it.
   - `bmaya audit NAME`: counts, size, and what is wrong for a game (n-gons, non-manifold, inward normals, UVs, history, stray or instanced shapes, the opposite flag). Its `next` names the command for each issue that has one.
   - `bmaya diff NAME` when the step edited an existing mesh (`bmaya diff NAME --mark` before it).
4. Before export: `bmaya cleanup NAME` if the audit lists geometry issues, freeze transforms, delete history, `bmaya audit` again (`bmaya guide export`).

## Retopology, and improving a shape somebody made

The shape belongs to the user: new loops go onto it, it does not bend toward your loops, nor toward usual anatomy. `SRC` below is the very first source, kept untouched to the end.

1. Write down what stays: flat facets, sharp forms, parts that cut into each other on purpose, the silhouette, the style. Do not smooth the source first: forms lost there come back only as fakes. If an `audit` issue can be mended only by cutting the shape, leave the issue and tell the user.
2. Choose the way. Good topology of a similar model exists: `bmaya wrap BASE SRC` (`bmaya guide wrap`). Even quads will do (a prop, a statue): `bmaya remesh COPY --to quads`. An animated body or a face with neither: a rough cage with your loops, built in `exec` limb by limb within a few centimetres of the surface, then `bmaya wrap CAGE SRC --in-place --on-target --symmetry --name NEW -o laid.png` lays it onto the shape and keeps your topology (leave out `--symmetry` when the two sides differ). Do not snap the points yourself.
3. Find the places of the loops on the shape: `bmaya views SRC --style clay --fit ZONE` and `bmaya topo` show where a knee, an elbow or a knuckle is thinnest and where it folds. The joints of a rig are only a second opinion, they are often beside the form. Three loops or more where it bends, closed rings around limbs, fingers, eyes and the mouth.
4. Show a rough draft of the whole beside the source early, before the small forms: `bmaya views NEW --compare SRC -o draft.png`.
5. Every version, the last one too, goes through the same four checks against `SRC`, not against the version before:
   - `bmaya views NEW --compare SRC --style clay -o both.png`: the silhouette, and what became softer.
   - `bmaya diff NEW --against SRC -o off.png`: how far the surface is off. Go to the largest place, the mean hides a wrist 3 mm too deep.
   - `bmaya views NEW --compare SRC --style zebra -o zebra.png`: `breaks` are the places `SRC` does not have. Close up with `--fit`: fingers, armpits, groin, eyelids, ears. Loops can look even and still shade badly.
   - `bmaya audit NEW`: quads where quads were meant, no folded or inside-out faces, soft and hard edges as asked.
6. An animated body: test the loops with a throwaway skeleton on a copy, `bmaya skin COPY --check ROOT`, then `--bind ROOT`, then `--bend`. Delete the copy and the joints, save neither.
7. Bad loops at the eyes, the mouth or a joint are laid again, not nudged. After the second "not that" about one place ask for a reference picture.

## Reading a `views` sheet

Front, right, top and a three-quarter view on one sheet, a color per mesh, edges on top, width and height written on the straight-on views.

- `parts` in the result says which name has which color. Parts that should be one mesh, or that float apart, show here.
- A dark face is seen from behind: its normal points away. On a closed model that means reversed normals; `bmaya cleanup` turns them out.
- `front` looks from +Z in a Y-up scene, `right` from +X, `top` from above. Sizes are in scene units: compare them with the size you meant.
- `--views all` adds back, left, bottom and a three-quarter view from behind. `--views front,right` gives bigger tiles.
- `--style materials` colors by material, not by mesh: the sheet for a location with hundreds of meshes. `parts` in the result lists the materials with how many meshes wear each.
- `--style silhouette` shows the outline alone: the fastest check of proportions. `--style xray` shows hidden edges too, so parts inside parts show.
- `--style clay` draws the form in plain grey under a soft light, without edges; `--style wire` draws the edges alone, without a fill, to judge how the loops run.
- `--style zebra` draws reflection stripes, which show the bad shading a grey picture hides. Make it on every version of a shape or a retopology, hands and armor as much as faces, the last version before you show it too, and after making or editing blend shapes (add `--shapes`): `bmaya views head --style zebra -o zebra.png`. Stripes that flow evenly mean a smooth surface; a kink, a step or a pinched knot is a dent or a crease to fix. They crowd where the surface curves fast and widen where it is flat. A jump exactly on an edge is a hard edge. They follow the mesh's normals, locked ones too, as the game does, but not normal maps. How to mend what it finds is under Bad shading below.
- `--style checker` shows how a texture will lie, without a material: squares on the UVs, a color per UV island, red seams (`bmaya guide uv`).
- `--section x` (or `y`, `z`, `x=12.5`) cuts the model and looks at the cut: wall thickness, what is inside, what pokes through. The cut line is red.
- `--section y=3 --views top` is a floor plan of a building cut at height 3. `bmaya audit GROUP` checks every mesh under a group in about a second: run it on a whole location.
- The legend under the sheet names the first 12 meshes and `total` says how many there are; name a smaller group to see the rest.
- `--style shaded --light soft` is Maya's own render, for materials and textures. It hides the other geometry while it draws, so it shows only the meshes you name (or the selection), like every style.
- Past about 10000 triangles per 400 px tile the edges are left out and `note` says so. Name fewer meshes or views.
- Past 3 million triangles times views (750000 triangles in the default four) `bmaya views NAME` draws `shaded` by itself: read `style` and `note`. A style you name is refused there instead.

## Bad shading

`bmaya views head --style zebra -o zebra.png` also names the places where the stripes break, the ones that stand out most first. `--shapes` checks every blend shape of the mesh too: all weights at 0, then each one alone at 1.

- An item of `breaks`: `n` is the number of its red ring (drawn only in the views that see the place), `vertex` the one to move, `verts` where the shading shows it (mostly the neighbours), `off` how many degrees the shading is off, `around` the same for the surface nearby, `row` the state or the shape.
- `shapes.broken` lists the shapes that add breaks to the base form, the worst first. `not_drawn` are broken shapes the sheet had no row for, `unchecked` those it could not check, with the reason. Time ran out? Check the rest with `--row face.smile=1`, up to 8 rows a call.
- `total: 0` means no vertex stands out from the surface around it. A wide, soft dent is not listed: look at the stripes.
- On a coarse mesh (about 1500 vertices) sharp forms like ears, nostrils and lips are listed too. Look at the ring first and leave what is meant.

The loop: look at the picture, mend the first places, run the same command again until only meant ones are left. A vertex of a plain mesh goes back between its neighbours with

```python
cmds.polyAverageVertex("head.vtx[912]", iterations=6, ch=False)
```

A broken blend shape is mended on its target, not on the head: give the vertex the movement its neighbours have. Leave out the first and the last line, and name the target mesh, when that mesh is still in the scene. `target` is the number of the weight (`cmds.aliasAttr("face", query=True)`).

```python
mesh = cmds.sculptTarget("face", edit=True, regenerate=True, target=0)[0]
rest, shape = bm.points("head", bind=True), bm.points(mesh)
near = bm.neighbors(mesh)[702]
shape[702] = rest[702] + (shape[near] - rest[near]).mean(axis=0)
bm.set_points(mesh, shape)
cmds.delete(mesh)
```

## Commands

- `bmaya audit NAME --symmetry x` checks that every vertex has a twin across the plane through the mesh's pivot and gives a few that have none. Run it after editing one side of a mirrored model.
- `bmaya audit NAME --inside --with JOINT.rz=80` finds parts of one mesh that have gone into each other: a fingertip in the palm, a forearm in the ribs, a shirt under the skin. Pictures hide it. `worst` has the two parts, the depth and the vertex, `at_rest` what was so before the pose; `next` has the cut that shows it. Skin that passes into itself at a bend (armpit, groin, behind a knee) is no fault and is only counted, in `folds`: never bend less or take volume away for it.
- `bmaya diff NAME --mark` remembers a mesh; `bmaya diff NAME` after the edit gives counts, size, area and volume before and after, and for an unchanged topology how many vertices moved, how far, the box they are in, and `uv_changed`. `--against OTHER` compares two meshes; when their faces differ, a retopology and its source, it measures the surfaces: `bmaya diff NEW --against SRC -o off.png` gives the usual and the largest distance both ways and names the `worst` places, inside or outside, even one small dent on a mesh that fits everywhere else. `bmaya diff crate -o moved.png` colors each vertex by how far it moved, blue none to red most: look at it after an edit meant to stay local. `--zone` (`bmaya guide look`) counts moves outside a part.
- `bmaya views NAME --compare OTHER -o both.png` draws a mesh beside another in each view, with a third tile of both silhouettes over each other (grey both, blue only NAME, orange only OTHER) and `compare.differ`, the share of pixels where they disagree. `--compare mark` compares with the `diff --mark` of the mesh: before and after an edit. `--style clay` shows both forms in grey, `--style zebra` both in stripes and lists only the breaks NAME adds; `--fit` frames one place of NAME on both.
- `bmaya topo NAME` reads the edge flow: closed loops around tubes (fingers, arms) with centres and radii, the tubes they make, and joint places, the middle loop of each run of three or more close loops. `-o loops.png` draws them, `--tubes 0,3` frames a close-up. Use it instead of writing a loop walker.
- `bmaya remesh NAME --to tris --edge 0.5` rebuilds the mesh as even triangles; `--to quads --faces 800` runs Retopologize. UVs and skin weights are lost: remesh before unwrapping and skinning, or remesh a copy and `bmaya skin COPY --copy-from OLD`.
- `bmaya reduce NAME --tris 5000` (or `--percent 50`) lowers the triangle count and keeps the shape; `--keep-uvs`, `--keep-borders`, `--keep-hard-edges`, `--keep-quads` pin what matters.
- `bmaya lod NAME` checks LODs against their source (levels named `NAME_lod1`, `NAME_LOD2` are found; else `bmaya lod NAME A,B`): per level `switch_px`, the size on a 1080 screen from which its outline is off by at most 1 px (`--limit`), and `screen`, that size as a share of the screen for the engine's LOD group; `share` of triangles, engine `verts`, `materials`, `px_per_tri` at the switch (under 10 means more triangles than can be seen), `surface` gap, and `issues` down the chain. The sheet (`-o lods.png`) shows each level's outline over the source's from seven sides: red lost, blue added.
- `bmaya lod NAME --make` makes `NAME_LOD1` and on from one mesh and checks them in the same reply: by default 50, 25 and 12.5% of the triangles; `--tris 4000,1500` counts; `--screens 0.2,0.1,0.05` the fewest triangles that hold from that share of the screen, the way engines switch. Materials and skin weights come along (`--bones 4,2,1` caps joints per vertex), blend shapes do not (`bmaya transfer`). Taken names are refused, `--replace` remakes them. Read `kept`, `audit` and `issues` per level, then `bmaya undo` or keep them.
- `bmaya cleanup NAME` merges vertices on one spot, removes zero-length edges, deletes one face of a lamina pair, makes the faces wind one way, turns normals outward, and clears the opposite flag a negative-scale freeze leaves (Maya draws such a mesh right, a game gets it inside out). `--ngons` triangulates faces with 5+ sides. A double-sided card stays unwelded. It does not fix non-manifold geometry: delete or detach those faces yourself.
- `bmaya ao NAME ...` bakes ambient occlusion into the color set `ao`: rays from every vertex, 1 meter reach (`--reach`), every visible mesh blocks them (`--by A,B` for fewer). Use it instead of writing a ray tracer. `issues` warns when faces are too large for vertex colors to show the occlusion; it does not subdivide.

`remesh`, `reduce` and `cleanup` work on one mesh, are one undo step each, answer with `before`, `after` and the audit `issues` left, and mark the mesh first. On exit code 3 do not resend: `bmaya wait` prints the result, `bmaya diff NAME` shows what changed.

## Recipes

Each block is one `bmaya exec` call, tested in Maya 2027.

The points `om.MFnMesh.create` takes are centimetres whatever the scene unit: in a metre scene multiply by 100. A mesh made with it has every edge smooth, a `cmds.polyCube` has hard ones: after building from points run `cmds.polySoftEdge(mesh, angle=0, constructionHistory=False)` to make it faceted (`bmaya audit` shows `hard_edges`).

```python
# create, place, freeze, clean
crate = cmds.polyCube(name="crate", width=100, height=100, depth=100)[0]
cmds.xform(crate, translation=(0, 50, 0))
cmds.makeIdentity(crate, apply=True, translate=True, rotate=True, scale=True)
cmds.delete(crate, constructionHistory=True)
result = cmds.ls(crate, long=True)
```

```python
# extrude a face, bevel edges, move vertices
cmds.polyExtrudeFacet("crate.f[1]", localTranslateZ=5, localScale=(0.5, 0.5, 1))
cmds.polyBevel3("crate.e[0:3]", fraction=0.3, segments=2, chamfer=True)
cmds.move(0, 2, 0, "crate.vtx[0:3]", relative=True)
cmds.delete("crate", constructionHistory=True)
```

```python
# boolean: 1 union, 2 difference, 3 intersection
wall = cmds.polyCube(name="wall", width=4, height=3, depth=0.4)[0]
hole = cmds.polyCylinder(name="hole", radius=0.6, height=2, axis=(0, 0, 1))[0]
cut = cmds.polyCBoolOp(wall, hole, operation=2, name="wall_cut")[0]
cmds.delete(cut, constructionHistory=True)
```

```python
# mirror: model the +X half with the middle open, then mirror across X and weld the seam
cmds.delete("half.f[5]")  # the face on the mirror plane
cmds.polyMirrorFace("half", axis=0, axisDirection=1, mirrorAxis=2, mergeMode=1,
                    mergeThreshold=0.001)
cmds.delete("half", constructionHistory=True)
# then: bmaya audit half --symmetry x
```

```python
# edge loop, fill a hole, bridge two border edges, weld close vertices
ring = cmds.polySelect("box", edgeRing=4, noSelection=True, asSelectString=True)  # the whole ring: one edge cuts nothing
cmds.polySplitRing(ring, splitType=1, weight=0.5)
cmds.polyCloseBorder("box")
cmds.polyBridgeEdge("strips.e[3]", "strips.e[6]", divisions=0)
cmds.polyMergeVertex("box", distance=0.001)
```

```python
# smooth, soften or harden edges by angle, make all faces wind one way
cmds.polySmooth("rock", divisions=1)
cmds.polySoftEdge("rock", angle=30)  # 0 hardens every edge, 180 softens every edge
cmds.polyNormal("rock", normalMode=2, userNormalMode=0)  # 0 reverses, 2 conforms
```

```python
# sit a prop on the ground and put its pivot at the base
low = cmds.exactWorldBoundingBox("prop")
cmds.move(0, -low[1], 0, "prop", relative=True)
center = cmds.objectCenter("prop")
cmds.xform("prop", worldSpace=True, pivots=(center[0], 0, center[2]))
```

```python
# material
mat = cmds.shadingNode("lambert", asShader=True, name="crate_mat")
sg = cmds.sets(renderable=True, noSurfaceShader=True, empty=True, name="crate_matSG")
cmds.connectAttr(mat + ".outColor", sg + ".surfaceShader", force=True)
cmds.setAttr(mat + ".color", 0.8, 0.2, 0.1, type="double3")
cmds.sets("crate", edit=True, forceElement=sg)
```

```python
# triangle check (bmaya audit also reports tris)
before = cmds.polyEvaluate("crate", face=True), cmds.polyEvaluate("crate", triangle=True)
cmds.polyTriangulate("crate", constructionHistory=False)
result = before
```
