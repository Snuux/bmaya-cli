# Modeling

An agent builds geometry with `bmaya exec` and `maya.cmds` like any other change. What it cannot do is look at the model from all sides, so bmaya gives it the model in pictures and numbers it can read, and Maya's whole-mesh tools as single commands.

## View sheets

`bmaya views [NAMES] -o views.png` draws the named meshes (or the selection, or every visible mesh) from several sides in one PNG. Each tile is labelled with its view.

| View | Looks from, in a Y-up scene |
|---|---|
| `front`, `back` | +Z, -Z |
| `right`, `left` | +X, -X |
| `top`, `bottom` | +Y, -Y |
| `persp`, `persp-back` | three-quarter from the front right, and from behind |

The default is `front,right,top,persp`; `--views all` draws all eight. In a Z-up scene the views turn with the up axis. The straight-on views are orthographic and carry the width and height of what they show, in scene units. `--size` sets the longest side of the sheet (default 1600), so fewer views mean bigger tiles. Lines of tiles are cut to the height of what is in them, so the sheet of a low, wide model is shorter; its scale stays. With `--row` or `--frames` all lines are cut alike.

| Style | Shows |
|---|---|
| `parts` (default) | A color per mesh, edges on top, hollows a little darker. `parts` in the result maps names to colors. A face seen from behind is dark, so reversed normals stand out. |
| `silhouette` | The outline alone, black on light. |
| `xray` | Pale surfaces and every edge, hidden ones too. |
| `materials` | A color per material (the surface shader's name), edges on top; a mesh with several materials is cut into one part per material. `parts` in the result lists materials with `meshes`, `shown` and `total` count materials. |
| `weights` | One joint's skin weights (`--joint J`), blue for none to red for all. See [skin weights](skin.md). |
| `influence` | A color per joint, blended where joints share a vertex. |
| `wire` (or `wireframe`) | The edges alone, without a fill, in the color of their mesh. Edges behind a surface are hidden; `xray` shows them too. |
| `clay` (or `plain`) | Plain grey under one soft light from the upper left, without edges: the form alone, smooth or faceted as the mesh's normals make it. |
| `zebra` | Reflection stripes, to see how a surface catches a highlight. See [below](#zebra-stripes). |
| `checker` | Squares on the UVs, to see how a texture will lie. See [below](#uv-checker). |
| `shaded` | Maya's own render with materials and textures; `--light unlit\|soft\|day\|scene` as in `bmaya shot`. |

All styles but `shaded` are drawn by bmaya itself with a depth buffer, from the mesh data. They look the same in a Maya with or without a window, need no GPU, and leave the scene untouched. They draw only the named meshes. `shaded` goes through the viewport renderer: it hides every other mesh, curve and surface while it draws (`hidden` in the result counts them; one whose visibility is locked or driven stays), framed on the named nodes. Lights stay as they are. With no names and no selection it draws the scene as it is.

Edges are left out when they would merge into a blob: past about 10000 triangles for a 400 px tile, 40000 for an 800 px one. The result then has `wire: false` and a `note`. `--no-wire` leaves them out on purpose. Above 3 million triangles times views a call without `--style` draws `shaded` by itself: `style` in the result says so and `note` names what is not in the picture. A style you name is refused there. Drawing stops with an error after 30 seconds; `shaded` has no such limits.

`--section x`, `y` or `z` cuts the model with a plane across that world axis, through the middle of the model or at a position (`--section y=12.5`), and adds a tile that looks at the cut from the plus side. The cut line is red. In `shaded` the cut is the camera's near clip plane.

A mesh with no geometry (a skinned mesh whose Orig shape was deleted) is left out with a `note`; when nothing else is named, the error says so.

### Zebra stripes

`--style zebra` shows a surface as if it were polished and stood among dark and light stripes, the way car modellers check a body. A bad highlight that a grey picture hides stands out:

| In the picture | On the surface |
|---|---|
| Stripes flow evenly | Smooth. |
| A kink, a step or a pinched knot | A dent, a crease or a bad normal. |
| Stripes crowd | It curves fast. |
| Stripes widen | It is close to flat. A flat face in a straight-on view is one even tone. |
| A jump exactly on an edge | A hard edge. |

The stripes follow the normal of every face corner, so hard edges and locked normals show as they do in a game. Normal maps are not in the picture. A face seen from behind is dark, as in `parts`. Edges are not drawn, and `--section` and `--light` are refused. `--row`, `--with`, `--at`, `--frames` and `--clip` draw the shape and the normals of the pose:

```bash
bmaya views head --style zebra --views front,right,persp -o zebra.png
bmaya views head --style zebra --row "" --row face.smile=1 --views front,persp -o smile.png
bmaya views head --style zebra --shapes -o shapes.png
```

#### Where the stripes break

Every zebra result has `breaks`: the places where the shading does not fit the surface around it, the ones that stand out most first, at most 12 of `total`. The picture marks them with a thin red ring and the same number, in the views where the place faces the viewer and nothing covers it.

| Field | Meaning |
|---|---|
| `n` | The number beside the ring. |
| `mesh`, `row` | Which mesh, and which row or blend shape. |
| `vertex`, `at` | The vertex to move and where it is, in scene units. |
| `verts` | The vertices whose shading shows it, the worst first, 10 at most (`count` says how many there are). |
| `off` | How many degrees the shading is away from what the neighbours predict. |
| `around` | The same for the surface nearby. |

A place is listed when it is off by 2 degrees or more and by 3 times what is usual around it. Even curves, soft and hard edges and open borders are not. Neither is a wide, soft dent, which only the picture shows. On a coarse mesh, about 1500 vertices, sharp forms like ears and nostrils are listed as well: compare with the picture before moving anything.

`--shapes` checks every blend shape of the meshes. It holds all weights at 0, then each one alone at 1, and lists only what a shape adds to the base form (off by twice what is around it is enough there). The skin and the pose stay as they are, or as `--at` and `--with` hold them. The sheet has a row for the base form and one for each of the worst broken shapes, 8 rows at most. In the result, `shapes` has:

- `checked`: how many shapes were checked;
- `broken`: `shape`, how many `breaks`, and the largest `off`, the worst first;
- `not_drawn`: broken shapes that got no row;
- `unchecked`: `shape` and `why`: the weight is locked or driven, moves no vertex, or the 25 seconds for checking ran out.

`bmaya guide model` has the code to mend a vertex on a mesh and on a blend shape target.

### UV checker

`--style checker` draws a checkerboard on the current UV set of every mesh, so you see how a texture will lie before there is one. Materials and the scene are not touched.

| In the picture | On the texture |
|---|---|
| Squares, all alike | An even texture. |
| Long or slanted cells | The texture is stretched there. |
| Bigger cells | Fewer texture pixels for the same surface. |
| A color | One UV island. Islands beside each other differ. |
| An F | Its top points along +V. It reads backwards where the UVs are mirrored. |
| A red line | A seam: the faces on its two sides have other UVs there. Borders of the mesh are not seams. |
| Even grey | No UVs. |
| An island in one tone | All its UVs lie in a point or a line, as for a palette of plain colors. |

```bash
bmaya views crate --style checker -o checker.png
bmaya views body --style checker --row "" --row elbow_l.rz=90 --fit elbow_l -o elbow.png
```

The whole texture is split into `cells` by `cells` squares, one count for all meshes on the sheet, so a mesh with less texture for its size shows at once. The count is a power of two from 1, the whole texture in a cell, to 256 that makes the usual cell about 1/14 of the model's longest side. The legend and `checker` in the result say what a cell is:

| Field | Meaning |
|---|---|
| `cells`, `px` | Cells across the texture, and the pixels of one on a 1024 texture. |
| `cell` | The side of the usual cell on the model, in scene units. |
| `from`, `to` | The same at the 5% of the surface with the smallest cells and the 5% with the biggest. |
| `islands`, `seams` | How many UV islands there are, and how many edges are seams. |

`no_uv` lists the meshes without UVs, with a count of `faces` when only some lack them, and `flipped` the meshes with mirrored islands; a negative scale mirrors the texture too. Both are there only when they are not empty. UVs that are cut but still meet count as joined, and a mirrored part is an island of its own, so `islands` can differ from the shells `bmaya uv` counts. `--section`, `--compare` and `--light` are refused, and edges are not drawn.

## Comparing shapes

### Rows of states

`--row STATE`, repeated, draws a row of the same views for each state: STATE is `--with` values separated by spaces (`"thigh_l.rx=90 knee_l.rz=120"`), and `""` is the scene as it is. `--frames SPEC` or `--clip NAME` draws a row per frame instead, thinned evenly to 8. Every row is framed on the box around all of them, so a pose that sticks out shows as sticking out; the measures on each tile are that row's own size. Tiles are labelled `STATE | view`, and `rows` in the result lists each row with what it held. Values and the time go back afterwards. Up to 8 rows; their tiles count toward the drawing limits.

`--fit A,B` frames the views on part of the model, on a set (its vertices, faces or objects, nested sets too) or on a zone (`vtx:0:20`, `near:knee_l:5`, `thigh_l=0.2`, see commands.md). `shot` and `playblast` take the same; there `vtx:` numbers need a scene that shows one mesh. A joint frames the vertices it and the joints below it move by half or more (on every row); a node that moves no vertex, or any other node, frames its own box and everything under it. The place fills most of the tile however small it is, so an eyelid or a fingertip can be looked at up close; a place without a size (one vertex, an end joint) is shown with a tenth of the model around it. What stands in front of the place in a view still hides it: pick another side with `--views`. The tiles carry no measures, which would describe the frame rather than the model.

```bash
bmaya views body --row "" --row "foot_l.rx=60" --row "foot_l.rx=82" --views right,back --fit leg_stretch_l -o pointe.png
bmaya views body --clip walk --views right --style silhouette -o walk.png
```

`bmaya views NAME --compare OTHER -o both.png` draws, for each view, NAME, then OTHER, then both silhouettes over each other: grey where both cover, blue where only NAME does, orange where only OTHER does, the colors of their own tiles. When the two already lie on each other (half of NAME's points within 0.5% of OTHER's diagonal from its surface) nothing is moved and there is no `compare.moved`. Else OTHER is moved so the centers of the two boxes meet, and `compare.moved` says how far, in scene units. Edges are left out mesh by mesh, where one is too dense to read; a tile is 300 px or more, and past 4 views a line holds two views. `compare.differ` is, per view, the share of covered pixels where the two disagree: 0 for the same outline. Styles `parts`, `xray`, `silhouette`, `clay` and `zebra`; no `--section`, `--light`, `--row`, `--frames` or `--shapes`.

With `--style zebra` the reply's `breaks` and the rings on the tiles of NAME are only the places NAME has and OTHER, moved as in the picture, does not: no vertex of an OTHER break lies within 2% of OTHER's longest side. `compare.breaks.both` counts the places of NAME that OTHER has too.

`--fit ZONE` frames a place of NAME, and OTHER and the overlay are drawn in the same frame, so `differ` is for what is in it. A silhouette close-up inside the outline of both reads 0.

`--compare mark` compares one mesh with its `bmaya diff --mark`, with the normals it had: the shape before and after an edit, from the same sides, each where it was (nothing is moved).

## Numbers

`bmaya object NAME` gives the bounding box, the `size` along each axis and the world `pivot`.

`bmaya audit [NAMES]` reports per mesh the vertex and triangle counts, faces by kind (`tris`, `quads`, `ngons`), the size, and these issues:

| Issue | Means |
|---|---|
| `N n-gons`, `non-manifold edges`, `non-manifold verts`, `lamina faces`, `zero-area faces`, `zero-length edges` | Geometry an engine or a later tool chokes on. |
| `N faces with flipped winding` | Faces wound against their neighbours: they light and cull the wrong way. |
| `normals point inward` | A closed shell is inside out. With several shells it says how many. |
| `no UVs`, `N faces without UVs`, `UVs overlap: N%`, `N UV sets` | UV problems. The overlap is the number `bmaya uv` gives (`overlap` in the mesh's entry); it is fine when intended: mirrored or stacked islands, atlas cards. |
| `no material`, `default material only`, `N materials` | Material assignment. |
| `construction history`, `unfrozen transform`, `negative scale`, `pivot not at origin` | Not ready for export. |
| `namespace in name`, `default name`, `non-ASCII name` | Naming. |
| `SHAPE has no faces` | An empty mesh: the exported file has nothing to show. `bmaya export` refuses it. |
| `SHAPE has the opposite flag over inside-out faces` | Left by freezing a negative scale. Maya draws the mesh the right way, the exported file gets it inside out. `bmaya cleanup NAME` clears the flag and turns the faces out; `bmaya export` refuses the mesh until then. |
| `SHAPE has the opposite flag` | The faces are stored the right way, but Maya draws them flipped. |
| `SHAPE is instanced under N transforms`, `N visible shapes on one transform` | One shape in several places, or several meshes under one node: engines may duplicate or merge them. |
| `N unused intermediate shapes, left from earlier versions` | Hidden shapes no deformer reads, often carried along by `duplicate`. Delete them. |
| `N verts without a mirror twin across x` | With `--symmetry x`: the mesh is not mirrored across the plane through its pivot. `symmetry.sample` gives a few of those vertices. |

When a command handles an issue, the reply has `next`: one entry per kind of fix, separated by `;`, with the mesh named, or `NAME` and the meshes to run it on. `bmaya cleanup` for zero-length edges, lamina faces, flipped winding, inward normals and the opposite flag, with `--ngons` when there are n-gons; `bmaya skin` for influence and weight problems; `bmaya uv` for overlaps and several UV sets; `bmaya scene --materials` for several materials; `bmaya exec` lines for construction history, transforms, pivots and unused shapes. History and transforms get no advice on a skinned or otherwise deformed mesh, transforms also not when they are keyed, connected, locked or have child transforms. Issues without a safe command, such as non-manifold geometry and names, get none.

`locked_normals`, `uvs_outside_01`, `flipped_uv_faces` and `color_sets` are reported but are not issues: tiling textures, custom normals and mirrored UV shells are normal on game assets.

### Parts inside each other

A fist can look right in every picture while a fingertip sits in the palm. `bmaya audit --inside` finds it:

```
bmaya audit body --inside --with index_01_l.rz=80 --with index_02_l.rz=90
```

Each mesh is held against itself: a finger in the palm, an arm in the ribs, a lip in a lip, clothes that are part of the mesh. For a shirt that is a mesh of its own use `bmaya skin SHIRT --bend --over BODY`. The mesh's entry gets `inside`:

| Field | Meaning |
|---|---|
| `worst` | The deepest place of every two parts, the deepest first. `parts`: the joints that move the two sides, on a mesh without a skin its pieces. `depth`: how far it is to the surface it went under. `vertex` and `at`: the deepest vertex and its place. `under` and `out`: the vertex and the place on the other part where it would be out again. `verts`: vertices that are inside. |
| `whole` | In a row: a piece of its own that is inside all over. |
| `at_least` | In a row: cloth goes through cloth and nothing shows how far, so the depth may be more. |
| `at_rest` | What was inside before the pose. It is not counted in `ok`. |
| `ok` | The pose brought nothing in. On a mesh without a deformer: no surface goes through itself; pieces stuck into each other are listed, since they are often meant. |
| `folds` | At so many pairs of joints the skin passes into itself because it bends there: an armpit, a groin, the back of a knee, a finger on its own bones. That is how a bend looks, and no fault: volume counts there. They are not in `worst` and not counted in `ok`. Two thighs, a calf on the buttock, a fingertip in the palm or a hand in the hip are no folds. |
| `touch` | Less deep than this counts as a touch and is not named: 1 mm on a person. |

`next` gives the `bmaya views --section` call that shows the deepest place cut open, and the joints to turn less. Open pieces (cloth, hair cards) have no inside: it is told where they go through something, not what lies under them. 40,000 vertices take 4 to 8 seconds, 150,000 about half a minute.

`bmaya diff NAME --mark` remembers a mesh. After an edit, `bmaya diff NAME` gives the counts, size, surface area and volume before and after. When the topology is the same it adds `moved`, `max_move`, `mean_move` and `moved_box`, the box around the vertices that moved. `--against OTHER` compares two meshes as they are. A mark belongs to one client and lives in that Maya until it stops.

`-o moved.png` (with `--views` and `--size` as in `views`) draws the mesh with each vertex colored by how far it moved: blue for not at all, through green and yellow, to red for the longest move. The colors follow the square root of each move's share of `max_move`, so small moves still show beside a big one; the legend gives the moves at 1/25, 1/4 and all of `max_move`, in scene units. When the picture cannot be drawn in time, the numbers come back with a `note`.

### Meshes with other faces

After `reduce` or `remesh`, or for a retopology and its source, vertices do not pair up. `bmaya diff` then measures how far the two surfaces are from each other, both ways, at vertices and also inside big faces, so a coarse face that cuts through a dense mesh is seen.

```
bmaya diff retopo --against scan -o off.png
```

| Field | Meaning |
|---|---|
| `surface` | `to_other`: from the points of the mesh to the other surface. `from_other`: back. Each has the `median`, the distance `p95` that 95 of 100 points are under, and the `max`, in scene units. |
| `worst` | Separate places, largest first (`--limit N`, default 5): `distance`, `side`, `at` (the point of the mesh you named where that distance is measured, often inside a face), `other_at` (the point on the other mesh), `vertex` (the nearest vertex of the mesh you named) and `vertex_off` (how far `at` is from it), `face` and `face_long` when `at` is far inside a big face (which one and how long), `span` (how wide the spot is: the surface joined to its worst point that is at least half as far off, on the mesh named in `from`), `near` (the joint, on a skinned mesh) and `from`, the mesh whose point is that far off. `side` is where your mesh is: `inside` or `outside` the other one, or `beside` when one goes past an open edge of the other. |
| `issues` | Places that stand out: over a thousandth of the size of the mesh and over three times `p95`, or over half a percent of its size. A small dent is named even when the median is about zero. Meshes that stand apart are told as such, without distances. |

`-o` draws the mesh in the colors of the distance with the places ringed and numbered, then the two worst places close up, both meshes from one camera. The meshes are compared where they stand. Two meshes of 220,000 triangles take about 12 seconds, 25 with the picture; over 1,500,000 triangles together only the counts come back, with a `note`.

## Whole-mesh edits

| Command | Does |
|---|---|
| `bmaya remesh NAME --to tris [--edge L]` | Even triangles with edges near `L` scene units (default: an edge that keeps about the triangle count). Maya's `polyRemesh`. An edge that would make more than 500000 triangles is refused, with the shortest edge that fits. |
| `bmaya remesh NAME --to quads [--faces N] [--keep-hard-edges]` | A quad mesh of about `N` faces (default: half the triangle count). Maya's Retopologize, `polyRetopo`. Up to 200000 triangles in; reduce a denser mesh first. |
| `bmaya reduce NAME --tris N` or `--percent P` | Fewer triangles, same shape. `--percent 50` keeps half. `--keep-borders`, `--keep-uvs`, `--keep-hard-edges`, `--keep-quads` pin what matters. Maya's `polyReduce`. |
| `bmaya cleanup NAME [--merge DIST] [--ngons]` | Merges vertices on the same spot (UV seams stay), removes zero-length edges, deletes one face of a lamina pair, makes the faces wind one way and turns the normals outward. It clears the opposite flag a mirrored freeze leaves (`opposite_cleared`). `--ngons` also triangulates faces with five or more sides. Two faces lying on each other with their own vertices, like the sides of a double-sided card, are not welded into a lamina pair (`double_sided` counts them). It does not split non-manifold geometry, and a zero-area face whose corners are apart stays: deleting it would leave a hole. |

Each works on one mesh, is one undo step (`bmaya undo`), and answers with `before`, `after` and the audit `issues` that are left. Each marks the mesh before it runs, so `bmaya diff NAME` shows the change even when the reply was lost: exit code 3 means Maya is still working, and the command must not be sent again.

Remeshing replaces the topology, so UVs, vertex colors and skin weights do not survive it. Remesh first, unwrap and skin after.

## Wrapping a base mesh

`bmaya wrap BASE TARGET -o check.png` puts a mesh with good topology onto a scan, a sculpt or a generated body. The base keeps its vertex order and UVs, both originals stay as they are, and the result is a new mesh or, with `--keep shape`, a blend shape target on the base. The sheet draws the edges, colours the faces that got skewed, uneven or stayed off the target, and shows the changed part close up. The target stands under the result in the same views. When folds of the target are finer than the faces of the base, the reply says how many times finer to cut them; then deep pleats go onto the base too. A part of a model, a head or a hand, finds its own place, turn and size on the target, also when the target is a whole figure; `--onto` names the faces of the target to wrap onto, and when two places fit alike (two hands) the reply lists both and asks which. Named points (`--points`) pin the wrap where the poses differ, and a line through points (`--line`) puts a whole row of edges in place, so a shut mouth opens and an open lid closes; `--region`, `--hold` and `--free` limit what changes. The faces keep their shape as far as the target allows: a belly or a chest that grows a lot gets bigger faces, not longer ones. Eyeballs, brows and teeth are separate parts: they go onto the target's own, or ride with the skin around them and keep their shape. `bmaya guide wrap` has the whole loop.

It needs scipy, which `bmaya install` brings. Without it the command says so and changes nothing.

## Checking LODs

`bmaya lod SOURCE [LEVELS]` says from what size on screen each LOD can stand in for its source, and what it saves. Levels named after the source are found by themselves: `bmaya lod rock` or `bmaya lod rock_lod0` finds `rock_lod1`, `rock_LOD2`, `rock__lod3`. A group `rock` that holds `rock_LOD0` to `rock_LOD3`, as engines import LODs, stands for `rock_LOD0`. Other names go after the source, nearest first: `bmaya lod rock rock_low,rock_far`. Each is a mesh or a group of meshes.

The source and each level are drawn as filled outlines from seven sides: front, right, top, and the four upper corners looking down at 35 degrees. Back, left and bottom are left out because an orthographic outline from the back is the front one mirrored. The source spans 1024 px. Per view, `shift` is how far the level's outline strays from the source's in those pixels: the farthest pixel that only one of them covers, measured to the other's outline. A lost thin part, a horn or a finger, counts in full even though it is few pixels. Shifts over 16 px are measured on blocks of 4 x 4 pixels.

The worst view gives `switch_px`: a model drawn that many pixels across (its bounding sphere) on a 1080 screen shows the level's outline off by at most `--limit` pixels (1 by default), so the level can replace the source from that size down. `screen` is the same size as a share of the screen height, the number engines set LOD switches by. A level whose bounding box center lies more than a quarter of the source's radius from the source's is taken to stand apart, side by side in the scene: it is compared at the source's place, moved by the difference of the roots' translations or else of the box centers, and `note` says so.

| Field | Means |
|---|---|
| `tris`, `share` | triangles, and their share of the source's |
| `verts` | vertices as an engine counts them: one splits where normals or UVs split |
| `materials` | shading groups, a draw call each |
| `bones` | the most joints on one vertex, for a skinned mesh |
| `shift`, `worst` | per view, pixels at 1024; the worst view |
| `switch_px`, `screen` | the size on a 1080 screen from which the level can stand in |
| `lost`, `added` | the share of the source's outline area that only the source covers, or only the level, averaged over the views |
| `surface` | how far the surfaces lie apart in 3D, in scene units: `p95` and `max`, sampled from both sides |
| `px_per_tri` | screen pixels per triangle facing the camera at the switch size: under 10, the level has more triangles than can be seen there |

`issues` goes down the chain, each level against the one before it: no fewer triangles, over 70% of them kept, a switch at 24 px or less (the level only stands in for a speck), a switch over 80% of the one before (one of the two does little), an outline that lost thin parts (1% or more lost and over twice what was added), under 10 px per triangle, and a farthest level with several materials.

The PNG has a row per level and a tile per view: grey where both cover, red what the level lost, blue what it added, each tile labelled with its shift and the worst view framed in red. `--views front,right,top` checks fewer sides, `--with` (`bmaya guide look`) a pose or a blend shape of a skinned chain.

## Making LODs

`bmaya lod NAME --make` builds the levels of one mesh and checks them in the same call: the reply and the sheet are the ones above. Say how far each level goes with one list:

| Option | Each level gets |
|---|---|
| `--percent 50,25,12.5` (the default) | that share of the source's triangles |
| `--tris 4000,1500,600` | about that many triangles |
| `--screens 0.2,0.1,0.05` | the fewest triangles whose outline stays within `--limit` px from that share of a 1080 screen down |

`--screens` tries copies with 90% of the triangles, then 80% of that and on, until the farthest level's size is passed, and gives each level the leanest copy that still holds there. A share whose outline would have to stay within 2 px at 1024 px is refused: finer than the check measures; `--limit 2` allows twice the screen.

Each level is reduced twice: once keeping borders, UV seams and hard edges, once keeping only material borders. Kept seams and hard edges spend the triangles a far level needs for its outline (a skinned shirt at 12.5%: switch at 14 px against 36), but dropping them can fold UVs along a seam. The copy whose outline lies closer wins unless the audit finds something in it that the source does not have; then the other one. `kept` in each row says which way won; `audit` lists what the audit found new in the level.

The levels are named `NAME_LOD1` and on (`rock_lod0` gives `rock_lod1`), stand in place beside the source under the same parent, and keep its materials. A skinned mesh must stand at its bind pose; each level is bound to the same joints with weights copied from the source and capped at `--bones` joints per vertex (one value per level, the last goes on; by default as many as the source uses). Blend shapes are not carried: `note` says so and `bmaya transfer SOURCE LEVEL` does it. A non-manifold vertex is split in the levels, since Maya does not reduce a mesh with one.

Names already taken beside the source are refused; `--replace` makes those levels anew and leaves the others. The same name in another hierarchy is left alone; one on a material or another node outside the outliner is refused. `skipped` lists levels that were not made and why (a budget over the source's triangles, a screen no copy holds), and the whole command is one undo step. A group with several meshes is refused: make the levels of each mesh, or combine them first.

Time grows with the source: three levels of a 2500-triangle head take about 6 s, of a 39000-triangle sphere about 40 s, and `--screens` there about 90 s, since it measures a copy at every step of the ladder. Past `--wait` the command answers with exit code 3; `bmaya wait` gives the result.

## Ambient occlusion in vertex colors

`bmaya ao [NAME ...]` casts `--rays` rays (16 by default, spread around the normal and weighted toward it) from every vertex and writes the share that gets `--reach` away (1 meter by default, in scene units with `--reach`) into the color set `ao` (`--set`), which becomes current. 1 is open, 0 closed in. A vertex on a hard edge gets one value per side, so a floor meeting a wall at a hard edge is half dark along it. Without names it bakes the selection, or every mesh. Every visible mesh blocks rays, or the meshes `--by` names.

The reach does not depend on which meshes are named, so a location baked in parts matches at the seams. The reply has `min`, `mean` and `max` over every value, `seconds`, and per mesh (`--limit`, with `shown` and `total`) its `samples`, `min`, `mean` and `longest_edge`. The value exists only at vertices: when a mesh's edges are longer than half the reach, `issues` says the occlusion will show as gradients across its faces. Add edges there or bake with a longer reach; `ao` does not subdivide. It is one undo step; on a mesh with history or a skin the colors go into a `polyColorPerVertex` node, so they stay through evaluation and a save. 50000 vertices take about 15 seconds; past 50 seconds the command answers with exit code 3 and `bmaya wait` gives the result.
